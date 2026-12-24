"""Test helpers: a live API server, a cookie-aware HTTP client and committed test data.

Uses only the standard library and already-locked packages (uvicorn), so no new
dependency is introduced. Each DataFactory uses unique keys and deletes its rows.
"""
import json
import socket
import threading
import time
import urllib.error
import urllib.request
import uuid
from http.cookiejar import CookieJar

import uvicorn
from sqlalchemy import text

from app.db import engine
from app.identity import CSRF_COOKIE, CSRF_HEADER, DEV_ISSUER

_server_lock = threading.Lock()
_server_url = None


def live_server_url() -> str:
    """Start the API once per test process on a free loopback port."""
    global _server_url
    with _server_lock:
        if _server_url is None:
            sock = socket.socket()
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
            sock.close()
            config = uvicorn.Config("app.main:app", host="127.0.0.1", port=port, log_level="warning")
            server = uvicorn.Server(config)
            threading.Thread(target=server.run, daemon=True).start()
            deadline = time.time() + 15
            while not server.started:
                if time.time() > deadline:
                    raise RuntimeError("API test server did not start")
                time.sleep(0.05)
            _server_url = f"http://127.0.0.1:{port}"
        return _server_url


class Client:
    """Browser-like client: keeps cookies, sends the CSRF header on writes when asked."""

    def __init__(self):
        self.base = live_server_url()
        self.jar = CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def cookie(self, name):
        return next((c for c in self.jar if c.name == name), None)

    def request(self, method, path, body=None, csrf=True, headers=None, key=None):
        """Writes get a fresh Idempotency-Key unless one is given (or key=False to omit it)."""
        data = None if body is None else json.dumps(body, default=str).encode()
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("Content-Type", "application/json")
        if csrf and method != "GET" and self.cookie(CSRF_COOKIE):
            req.add_header(CSRF_HEADER, self.cookie(CSRF_COOKIE).value)
        if method != "GET" and key is not False and "/session/" not in path:
            req.add_header("Idempotency-Key", key or f"test-{uuid.uuid4().hex}")
        for key, value in (headers or {}).items():
            req.add_header(key, value)
        try:
            with self.opener.open(req, timeout=10) as res:
                raw = res.read()
                return res.status, (json.loads(raw) if raw else None), res.headers
        except urllib.error.HTTPError as err:
            raw = err.read()
            return err.code, (json.loads(raw) if raw else None), err.headers

    def sign_in(self, subject, org_key):
        return self.request("POST", "/api/v1/session/dev-sign-in", {"subject": subject, "org_key": org_key})


class DataFactory:
    """Creates committed rows under unique keys and removes them afterwards."""

    def __init__(self):
        self.tag = uuid.uuid4().hex[:10]
        self.orgs, self.principals = [], []

    def run(self, sql, **params):
        with engine.begin() as connection:
            return connection.execute(text(sql), params)

    def org(self, name):
        key = f"t-{name}-{self.tag}"
        org_id = self.run("INSERT INTO organization(key,name) VALUES (:k,:n) RETURNING id",
                          k=key, n=name.title()).scalar_one()
        self.orgs.append(org_id)
        return org_id, key

    def principal(self, name):
        subject = f"{name}-{self.tag}"
        principal_id = self.run("INSERT INTO principal(issuer,subject,display_name) VALUES (:i,:s,:n) RETURNING id",
                                i=DEV_ISSUER, s=subject, n=name.upper()).scalar_one()
        self.principals.append(principal_id)
        return principal_id, subject

    def member(self, org_id, principal_id, status="active"):
        return self.run("INSERT INTO membership(org_id,principal_id,status) VALUES (:o,:p,:s) RETURNING id",
                        o=org_id, p=principal_id, s=status).scalar_one()

    def org_admin(self, org_id, principal_id):
        return self.run("INSERT INTO role_grant(org_id,principal_id,role,scope_type,scope_id) "
                        "VALUES (:o,:p,'org_admin','organization',:o) RETURNING id",
                        o=org_id, p=principal_id).scalar_one()

    def circle(self, org_id, key):
        return self.run("INSERT INTO circle(org_id,key,name,timezone) VALUES (:o,:k,:n,'Asia/Kolkata') RETURNING id",
                        o=org_id, k=key, n=key.upper()).scalar_one()

    def project(self, org_id, external_key, title, classification="restricted"):
        return self.run("INSERT INTO project_ref(org_id,source_kind,external_key,title,classification) "
                        "VALUES (:o,'synthetic',:k,:t,:c) RETURNING id",
                        o=org_id, k=external_key, t=title, c=classification).scalar_one()

    def join(self, org_id, circle_id, principal_id, role="learner"):
        return self.run("INSERT INTO circle_member(org_id,circle_id,principal_id,role) VALUES (:o,:c,:p,:r) "
                        "RETURNING id", o=org_id, c=circle_id, p=principal_id, r=role).scalar_one()

    def project_grant(self, org_id, ref_id, principal_id, rights="view"):
        return self.run("INSERT INTO project_grant(org_id,project_ref_id,principal_id,rights) VALUES (:o,:r,:p,:g) "
                        "RETURNING id", o=org_id, r=ref_id, p=principal_id, g=rights).scalar_one()

    def circle_role(self, org_id, circle_id, principal_id, role):
        return self.run("INSERT INTO role_grant(org_id,principal_id,role,scope_type,scope_id,circle_id) "
                        "VALUES (:o,:p,:r,'circle',:c,:c) RETURNING id",
                        o=org_id, p=principal_id, r=role, c=circle_id).scalar_one()

    def scalar(self, sql, **params):
        return self.run(sql, **params).scalar_one()

    def cleanup(self):
        tables_by_org = ["audit_event", "idempotency_record", "project_grant", "role_grant", "circle_member",
                         "project_ref", "circle"]
        with engine.begin() as connection:
            if self.orgs:  # P02 append-only rows may be purged only by explicit test cleanup
                connection.execute(text("SELECT set_config('fde.allow_purge', 'on', true)"))
                # P03 rows first: they point at P02 revisions and at each other.
                for sql in ("DELETE FROM session_addendum WHERE org_id = ANY(:o)",
                            "DELETE FROM recap_revision WHERE org_id = ANY(:o)",
                            "UPDATE followup_item SET agenda_item_id = NULL WHERE org_id = ANY(:o)",
                            "DELETE FROM agenda_item WHERE org_id = ANY(:o) AND origin = 'carried'",
                            "DELETE FROM followup_item WHERE org_id = ANY(:o)",
                            "DELETE FROM agenda_item WHERE org_id = ANY(:o)",
                            "DELETE FROM session WHERE org_id = ANY(:o)"):
                    connection.execute(text(sql), {"o": self.orgs})
                connection.execute(text("UPDATE checkin SET latest_revision_id = NULL WHERE org_id = ANY(:o)"),
                                   {"o": self.orgs})
                for table in ("scoped_evidence_ref", "checkin_revision", "checkin"):
                    connection.execute(text(f"DELETE FROM {table} WHERE org_id = ANY(:o)"), {"o": self.orgs})
            if self.principals:
                connection.execute(text("DELETE FROM app_session WHERE principal_id = ANY(:p)"),
                                   {"p": self.principals})
            for table in tables_by_org:
                if self.orgs:
                    connection.execute(text(f"DELETE FROM {table} WHERE org_id = ANY(:o)"), {"o": self.orgs})
            if self.orgs:
                connection.execute(text("DELETE FROM membership WHERE org_id = ANY(:o)"), {"o": self.orgs})
                connection.execute(text("DELETE FROM organization WHERE id = ANY(:o)"), {"o": self.orgs})
            if self.principals:
                connection.execute(text("DELETE FROM principal WHERE id = ANY(:p)"), {"p": self.principals})
