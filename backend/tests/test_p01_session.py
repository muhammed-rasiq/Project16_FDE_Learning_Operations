"""P01 identity boundary: synthetic dev sign-in, server-side session, CSRF and per-request recheck."""
import logging
import unittest

from sqlalchemy import text

from app.db import engine
from app.identity import CSRF_COOKIE, SESSION_COOKIE
from tests.support import Client, DataFactory

logging.getLogger("alembic").setLevel(logging.WARNING)
logging.getLogger("operations").setLevel(logging.WARNING)  # keep request logs out of test output


class SessionTest(unittest.TestCase):
    def setUp(self):
        self.data = DataFactory()
        self.alpha, self.alpha_key = self.data.org("alpha")
        self.beta, self.beta_key = self.data.org("beta")
        self.admin, self.admin_subject = self.data.principal("a1")
        self.learner, self.learner_subject = self.data.principal("l1")
        self.data.member(self.alpha, self.admin)
        self.learner_membership = self.data.member(self.alpha, self.learner)
        self.data.org_admin(self.alpha, self.admin)

    def tearDown(self):
        self.data.cleanup()

    def test_sign_in_sets_httponly_session_and_returns_capabilities(self):
        client = Client()
        status, body, headers = client.sign_in(self.learner_subject, self.alpha_key)
        self.assertEqual(status, 200)
        self.assertEqual(body["organization"]["key"], self.alpha_key)
        set_cookie = " ".join(headers.get_all("Set-Cookie"))
        self.assertIn("HttpOnly", set_cookie.split(f"{SESSION_COOKIE}=")[1].split(f"{CSRF_COOKIE}=")[0])
        self.assertEqual(client.cookie(CSRF_COOKIE).value, body["csrf_token"])
        with engine.connect() as c:
            stored = c.execute(text("SELECT token_hash FROM app_session WHERE principal_id=:p"),
                               {"p": self.learner}).scalar_one()
        self.assertNotEqual(stored, client.cookie(SESSION_COOKIE).value)  # only the hash is stored

        status, caps, _ = client.request("GET", "/api/v1/session/capabilities")
        self.assertEqual(status, 200)
        self.assertEqual(caps["capabilities"], ["projects.view_authorized", "session.read"])
        self.assertEqual(caps["roles"], [])

    def test_admin_capabilities_come_from_role_grant(self):
        client = Client()
        client.sign_in(self.admin_subject, self.alpha_key)
        _, caps, _ = client.request("GET", "/api/v1/session/capabilities")
        self.assertIn("members.manage", caps["capabilities"])
        self.assertIn("audit.read", caps["capabilities"])
        self.assertEqual([r["role"] for r in caps["roles"]], ["org_admin"])

    def test_failed_sign_in_reveals_nothing(self):
        cases = [("nobody-at-all", self.alpha_key),          # unknown person
                 (self.learner_subject, self.beta_key),       # real person, other org
                 (self.learner_subject, "no-such-org")]       # unknown org
        bodies = set()
        for subject, org_key in cases:
            status, body, _ = Client().sign_in(subject, org_key)
            self.assertEqual(status, 401)
            bodies.add(str(body))
        self.assertEqual(bodies, {"{'error': {'code': 'SIGN_IN_FAILED'}}"})

    def test_inactive_membership_cannot_sign_in(self):
        self.data.run("UPDATE membership SET status='invited' WHERE id=:m", m=self.learner_membership)
        status, _, _ = Client().sign_in(self.learner_subject, self.alpha_key)
        self.assertEqual(status, 401)

    def test_requests_without_session_are_denied(self):
        status, body, _ = Client().request("GET", "/api/v1/session/capabilities")
        self.assertEqual((status, body), (401, {"error": {"code": "AUTHENTICATION_REQUIRED"}}))

    def test_writes_require_matching_csrf_token(self):
        client = Client()
        client.sign_in(self.learner_subject, self.alpha_key)
        status, body, _ = client.request("POST", "/api/v1/session/sign-out", csrf=False)
        self.assertEqual((status, body), (403, {"error": {"code": "CSRF_REJECTED"}}))
        status, _, _ = client.request("POST", "/api/v1/session/sign-out", csrf=False,
                                      headers={"X-CSRF-Token": "forged-value"})
        self.assertEqual(status, 403)
        status, _, _ = client.request("POST", "/api/v1/session/sign-out")
        self.assertEqual(status, 204)
        status, _, _ = client.request("GET", "/api/v1/session/capabilities")
        self.assertEqual(status, 401)

    def test_suspended_membership_blocks_next_request(self):
        client = Client()
        client.sign_in(self.learner_subject, self.alpha_key)
        self.assertEqual(client.request("GET", "/api/v1/session/capabilities")[0], 200)
        self.data.run("UPDATE membership SET status='suspended', version=version+1 WHERE id=:m",
                      m=self.learner_membership)
        self.assertEqual(client.request("GET", "/api/v1/session/capabilities")[0], 401)

    def test_revoked_role_disappears_on_next_request(self):
        client = Client()
        client.sign_in(self.admin_subject, self.alpha_key)
        self.assertIn("members.manage", client.request("GET", "/api/v1/session/capabilities")[1]["capabilities"])
        self.data.run("UPDATE role_grant SET valid_until=now(), version=version+1 "
                      "WHERE org_id=:o AND principal_id=:p", o=self.alpha, p=self.admin)
        caps = client.request("GET", "/api/v1/session/capabilities")[1]
        self.assertNotIn("members.manage", caps["capabilities"])
        self.assertEqual(caps["roles"], [])

    def test_expired_session_is_denied(self):
        client = Client()
        client.sign_in(self.learner_subject, self.alpha_key)
        self.data.run("UPDATE app_session SET created_at=now()-interval '9 hours', "
                      "expires_at=now()-interval '1 hour' WHERE principal_id=:p", p=self.learner)
        self.assertEqual(client.request("GET", "/api/v1/session/capabilities")[0], 401)

    def test_sign_in_is_audited_with_response_correlation_id(self):
        _, _, headers = Client().sign_in(self.learner_subject, self.alpha_key)
        with engine.connect() as c:
            row = c.execute(text("SELECT action, result, correlation_id::text AS cid FROM audit_event "
                                 "WHERE org_id=:o AND actor_principal_id=:p"),
                            {"o": self.alpha, "p": self.learner}).mappings().one()
        self.assertEqual((row["action"], row["result"]), ("session.sign_in", "success"))
        self.assertEqual(row["cid"], headers["X-Correlation-ID"])


if __name__ == "__main__":
    unittest.main()
