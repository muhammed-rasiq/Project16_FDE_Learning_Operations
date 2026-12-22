"""P02 correction: an idempotent replay must re-check authorization and must never disclose revoked
project or circle information, restore withdrawn visibility or repeat a mutation.

Each test sends a command with a fixed Idempotency-Key, changes the caller's access, then sends the
identical request again (same key, same body).
"""
import logging
import uuid

from sqlalchemy import text

from app.db import engine
from tests.test_p02_api import LINK, NOT_FOUND, P02World

logging.getLogger("operations").setLevel(logging.WARNING)
SECRETS = ("BuildOne", "OPS-1", "git.example.test")


class ReplayAfterRevocation(P02World):
    def send(self, method, path, body, key, who="au"):
        return self.as_(who).request(method, path, body, key=key)

    def count(self, sql, **params):
        with engine.connect() as connection:
            return connection.execute(text(sql), params).scalar_one()

    def revisions(self, checkin_id):
        return self.count("SELECT count(*) FROM checkin_revision WHERE checkin_id = :k", k=checkin_id)

    def assertNoSecrets(self, body):
        for secret in SECRETS:
            self.assertNotIn(secret, str(body))

    def test_project_submission_replay_after_grant_revocation(self):
        body = {"circle_id": str(self.c1), "project_ref_id": str(self.build_one), "summary": "Project note",
                "evidence_links": [LINK]}
        key = f"replay-create-{uuid.uuid4().hex}"
        s1, first, _ = self.send("POST", "/api/v1/check-ins", body, key)
        self.assertEqual(s1, 201)
        self.assertEqual(first["project"]["title"], "BuildOne")
        self.d.run("UPDATE project_grant SET valid_until = now() WHERE id = :g", g=self.au_grant)
        s2, again, headers = self.send("POST", "/api/v1/check-ins", body, key)
        self.assertEqual((s2, again), (404, NOT_FOUND))                  # same answer as a fresh request now
        self.assertIsNone(headers.get("Idempotent-Replay"))
        self.assertNoSecrets(again)
        self.assertEqual(self.count("SELECT count(*) FROM checkin WHERE author_principal_id = :a",
                                    a=self.p["au"]["id"]), 1)            # no duplicate mutation

    def test_revision_replay_after_grant_revocation(self):
        k = self.create(project_ref_id=str(self.build_one), evidence_links=[LINK])
        body = {"expected_revision": 1, "summary": "Project note", "detail": "More", "evidence_links": [LINK]}
        key = f"replay-revise-{uuid.uuid4().hex}"
        path = f"/api/v1/check-ins/{k['id']}/revisions"
        self.assertEqual(self.send("POST", path, body, key)[0], 201)
        self.d.run("UPDATE project_grant SET valid_until = now() WHERE id = :g", g=self.au_grant)
        s, again, _ = self.send("POST", path, body, key)
        self.assertEqual((s, again), (404, NOT_FOUND))
        self.assertNoSecrets(again)
        self.assertEqual(self.revisions(k["id"]), 2)

    def test_circle_revocation_then_replay(self):
        body = {"circle_id": str(self.c2), "summary": "Circle Two note"}
        key = f"replay-circle-{uuid.uuid4().hex}"
        s1, first, _ = self.send("POST", "/api/v1/check-ins", body, key)
        self.assertEqual((s1, first["circle"]["name"]), (201, "C2"))
        self.d.run("UPDATE circle_member SET left_at = now() WHERE circle_id = :c AND principal_id = :p",
                   c=self.c2, p=self.p["au"]["id"])
        s2, again, _ = self.send("POST", "/api/v1/check-ins", body, key)
        self.assertEqual((s2, again), (404, NOT_FOUND))
        self.assertNotIn("C2", str(again))
        self.assertEqual(self.count("SELECT count(*) FROM checkin WHERE circle_id = :c", c=self.c2), 1)

    def test_withdrawal_after_scope_revocation_discloses_nothing(self):
        k = self.create(project_ref_id=str(self.build_one), evidence_links=[LINK])
        self.d.run("UPDATE project_grant SET valid_until = now() WHERE id = :g", g=self.au_grant)
        self.d.run("UPDATE circle_member SET left_at = now() WHERE circle_id = :c AND principal_id = :p",
                   c=self.c1, p=self.p["au"]["id"])
        key = f"replay-withdraw-{uuid.uuid4().hex}"
        path = f"/api/v1/check-ins/{k['id']}/withdraw"
        s1, first, _ = self.send("POST", path, {"expected_revision": 1}, key)
        self.assertEqual((s1, first["status"]), (200, "withdrawn"))       # ownership-based exception (GAP-009)
        self.assertIsNone(first["project"])
        self.assertTrue(first["project_hidden"])
        self.assertNoSecrets(first)
        s2, again, headers = self.send("POST", path, {"expected_revision": 1}, key)
        self.assertEqual((s2, headers.get("Idempotent-Replay")), (200, "true"))
        self.assertNoSecrets(again)
        self.assertEqual(self.count("SELECT count(*) FROM audit_event WHERE target_id = :k AND action = "
                                    "'checkin.withdraw'", k=k["id"]), 1)  # replayed, not repeated
        self.assertEqual(self.revise(k["id"], 1, expect=404), NOT_FOUND)  # withdrawal grants no editing

    def test_replay_never_restores_withdrawn_state(self):
        body = {"circle_id": str(self.c1), "summary": "Shared then withdrawn"}
        key = f"replay-restore-{uuid.uuid4().hex}"
        s, created, _ = self.send("POST", "/api/v1/check-ins", body, key)
        self.assertEqual(s, 201)
        self.as_("au").request("POST", f"/api/v1/check-ins/{created['id']}/withdraw", {"expected_revision": 1})
        s2, again, headers = self.send("POST", "/api/v1/check-ins", body, key)
        self.assertEqual((s2, headers.get("Idempotent-Replay")), (201, "true"))
        self.assertEqual((again["id"], again["status"]), (created["id"], "withdrawn"))   # current state, not stale
        self.history(created["id"], "pv", 404)

    def test_still_authorized_replay_and_changed_intent(self):
        body = {"circle_id": str(self.c1), "project_ref_id": str(self.build_one), "summary": "Kept"}
        key = f"replay-ok-{uuid.uuid4().hex}"
        s1, first, _ = self.send("POST", "/api/v1/check-ins", body, key)
        s2, again, headers = self.send("POST", "/api/v1/check-ins", body, key)
        self.assertEqual((s1, s2, headers.get("Idempotent-Replay")), (201, 201, "true"))
        self.assertEqual((again["id"], again["project"]["title"]), (first["id"], "BuildOne"))
        s3, changed, _ = self.send("POST", "/api/v1/check-ins", body | {"summary": "Different"}, key)
        self.assertEqual((s3, changed), (409, {"error": {"code": "IDEMPOTENCY_KEY_REUSED"}}))
