"""Identity boundary for P01 (ADR A02).

Only the synthetic development adapter exists. It is refused outside
local-synthetic mode; a live identity provider is deferred under CQ-005.

Sessions are server-side: the browser holds an opaque HttpOnly token and a
CSRF token (double-submit). The database stores only SHA-256 hashes of both.
Every request re-resolves the session against the current membership, so a
suspended or removed membership stops access on the very next call.
"""
import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import timedelta

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.db import engine, settings
from app.errors import ApiError

DEV_ISSUER = "synthetic-dev"
SESSION_COOKIE = "fde_session"
CSRF_COOKIE = "fde_csrf"
CSRF_HEADER = "X-CSRF-Token"
SESSION_TTL = timedelta(hours=8)
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

router = APIRouter(prefix="/api/v1/session", tags=["session"])


def token_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def correlation_id(request: Request) -> uuid.UUID:
    return getattr(request.state, "correlation_id", None) or uuid.uuid4()


@dataclass(frozen=True)
class SessionContext:
    session_id: uuid.UUID
    principal_id: uuid.UUID
    display_name: str
    org_id: uuid.UUID
    org_key: str
    org_name: str
    csrf_hash: str


SESSION_SQL = text("""
    SELECT s.id AS session_id, s.principal_id, s.csrf_hash, p.display_name,
           o.id AS org_id, o.key AS org_key, o.name AS org_name
    FROM app_session s
    JOIN principal p ON p.id = s.principal_id
    JOIN organization o ON o.id = s.active_org_id
    JOIN membership m ON m.org_id = s.active_org_id AND m.principal_id = s.principal_id
    WHERE s.token_hash = :token_hash
      AND s.revoked_at IS NULL
      AND s.expires_at > now()
      AND m.status = 'active'
""")


def require_session(request: Request) -> SessionContext:
    token = request.cookies.get(SESSION_COOKIE)
    if not token or len(token) > 256:
        raise ApiError(401, "AUTHENTICATION_REQUIRED")
    with engine.connect() as connection:
        row = connection.execute(SESSION_SQL, {"token_hash": token_hash(token)}).mappings().one_or_none()
    if row is None:
        raise ApiError(401, "AUTHENTICATION_REQUIRED")
    context = SessionContext(**row)
    if request.method in UNSAFE_METHODS:
        _check_csrf(request, context)
    return context


def _check_csrf(request: Request, context: SessionContext) -> None:
    header = request.headers.get(CSRF_HEADER, "")
    cookie = request.cookies.get(CSRF_COOKIE, "")
    if not header or not hmac.compare_digest(header, cookie) \
            or not hmac.compare_digest(token_hash(header), context.csrf_hash):
        raise ApiError(403, "CSRF_REJECTED")


class DevSignIn(BaseModel):
    subject: str = Field(min_length=1, max_length=128)
    org_key: str = Field(min_length=2, max_length=63)


@router.post("/dev-sign-in")
def dev_sign_in(body: DevSignIn, request: Request, response: Response):
    if settings.mode != "local-synthetic":
        raise ApiError(404, "NOT_FOUND")
    session_token = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(32)
    with engine.begin() as connection:
        found = connection.execute(text("""
            SELECT p.id AS principal_id, p.display_name, o.id AS org_id, o.key AS org_key, o.name AS org_name
            FROM principal p
            JOIN membership m ON m.principal_id = p.id AND m.status = 'active'
            JOIN organization o ON o.id = m.org_id
            WHERE p.issuer = :issuer AND p.subject = :subject AND o.key = :org_key
        """), {"issuer": DEV_ISSUER, "subject": body.subject, "org_key": body.org_key}).mappings().one_or_none()
        if found is None:
            # Same answer for unknown person, unknown org and inactive membership.
            raise ApiError(401, "SIGN_IN_FAILED")
        expires_at = connection.execute(text("""
            INSERT INTO app_session(token_hash, csrf_hash, principal_id, active_org_id, expires_at)
            VALUES (:t, :c, :p, :o, now() + :ttl) RETURNING expires_at
        """), {"t": token_hash(session_token), "c": token_hash(csrf_token), "p": found["principal_id"],
               "o": found["org_id"], "ttl": SESSION_TTL}).scalar_one()
        connection.execute(text("""
            INSERT INTO audit_event(org_id, actor_principal_id, action, target_type, target_id, result,
                                    correlation_id)
            VALUES (:o, :p, 'session.sign_in', 'principal', :p, 'success', :cid)
        """), {"o": found["org_id"], "p": found["principal_id"], "cid": correlation_id(request)})
    max_age = int(SESSION_TTL.total_seconds())
    response.set_cookie(SESSION_COOKIE, session_token, max_age=max_age, httponly=True, samesite="lax", path="/")
    response.set_cookie(CSRF_COOKIE, csrf_token, max_age=max_age, httponly=False, samesite="lax", path="/")
    return {
        "principal": {"display_name": found["display_name"]},
        "organization": {"key": found["org_key"], "name": found["org_name"]},
        "csrf_token": csrf_token,
        "expires_at": expires_at.isoformat(),
    }


@router.post("/sign-out", status_code=204)
def sign_out(request: Request, response: Response, session: SessionContext = Depends(require_session)):
    with engine.begin() as connection:
        connection.execute(text("UPDATE app_session SET revoked_at = now() WHERE id = :id"),
                           {"id": session.session_id})
        connection.execute(text("""
            INSERT INTO audit_event(org_id, actor_principal_id, action, target_type, target_id, result,
                                    correlation_id)
            VALUES (:o, :p, 'session.sign_out', 'principal', :p, 'success', :cid)
        """), {"o": session.org_id, "p": session.principal_id, "cid": correlation_id(request)})
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")
    response.status_code = 204
    return response


ADMIN_CAPABILITIES = ["members.manage", "grants.manage", "circles.manage", "projects.manage", "audit.read"]


@router.get("/capabilities")
def capabilities(session: SessionContext = Depends(require_session)):
    with engine.connect() as connection:
        roles = connection.execute(text("""
            SELECT role, scope_type, scope_id FROM role_grant
            WHERE org_id = :o AND principal_id = :p
              AND valid_from <= now() AND (valid_until IS NULL OR valid_until > now())
            ORDER BY role, scope_type, scope_id
        """), {"o": session.org_id, "p": session.principal_id}).mappings().all()
        circles = connection.execute(text("""
            SELECT c.id, c.key, c.name, cm.role FROM circle_member cm
            JOIN circle c ON c.org_id = cm.org_id AND c.id = cm.circle_id
            WHERE cm.org_id = :o AND cm.principal_id = :p AND cm.left_at IS NULL AND c.status = 'active'
            ORDER BY c.key
        """), {"o": session.org_id, "p": session.principal_id}).mappings().all()
    role_names = {row["role"] for row in roles}
    granted = ["session.read", "projects.view_authorized"]
    if "org_admin" in role_names:
        granted += ADMIN_CAPABILITIES
    if role_names & {"facilitator", "mentor"}:
        granted.append("circles.view_assigned")
    if "project_owner" in role_names:
        granted.append("projects.manage_assigned")
    return {
        "principal": {"display_name": session.display_name},
        "organization": {"id": str(session.org_id), "key": session.org_key, "name": session.org_name},
        "roles": [{"role": r["role"], "scope_type": r["scope_type"], "scope_id": str(r["scope_id"])}
                  for r in roles],
        "circles": [{"id": str(c["id"]), "key": c["key"], "name": c["name"], "role": c["role"]} for c in circles],
        "capabilities": sorted(set(granted)),
    }
