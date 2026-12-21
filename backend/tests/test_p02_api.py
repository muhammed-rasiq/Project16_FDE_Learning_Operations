"""P02 check-in API behaviour, organised by the runbook checks (F01, F02, I01, S01, H01, H02 API side).

World (unique keys per test run):
  Org Alpha: circles C1 and C2 (Asia/Kolkata); projects OPS-1 "BuildOne" and OPS-2 "BuildTwo".
    AU  author: learner in C1 and C2; BuildOne contribute, BuildTwo view.
    PV  peer:   learner in C1; BuildOne view.
    PN  peer:   learner in C1; no project grant.
    OT  other:  learner in C2 only; BuildOne view.
    FA  facilitator of C1 (role grant only); no project grant.
    ME  mentor of C1 (role grant only); BuildOne view.
    AD  org admin; no circle role.
  Org Beta: BM member of Beta C1; Beta OPS-1 (same external key as Alpha's).
"""
import logging
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import text

from app.db import engine
from tests.support import Client, DataFactory

logging.getLogger("operations").setLevel(logging.WARNING)
NOT_FOUND = {"error": {"code": "NOT_FOUND"}}
FORBIDDEN = {"error": {"code": "FORBIDDEN"}}
LINK = "https://git.example.test/alpha/build-one/pull/7"


class P02World(unittest.TestCase):
    def setUp(self):
        d = self.d = DataFactory()
        self.alpha, self.alpha_key = d.org("alpha")
        self.beta, self.beta_key = d.org("beta")
        self.p = {}
        for name, org in [("au", self.alpha), ("pv", self.alpha), ("pn", self.alpha), ("ot", self.alpha),
                          ("fa", self.alpha), ("me", self.alpha), ("ad", self.alpha), ("bm", self.beta)]:
            pid, subject = d.principal(name)
            d.member(org, pid)
            self.p[name] = {"id": pid, "subject": subject}
        d.org_admin(self.alpha, self.p["ad"]["id"])
        self.c1 = d.circle(self.alpha, "c1")
        self.c2 = d.circle(self.alpha, "c2")
        self.beta_c1 = d.circle(self.beta, "c1")
        self.build_one = d.project(self.alpha, "OPS-1", "BuildOne")
        self.build_two = d.project(self.alpha, "OPS-2", "BuildTwo", "confidential")
        self.beta_ops1 = d.project(self.beta, "OPS-1", "Beta secret build")
        for name, circle in [("au", self.c1), ("au", self.c2), ("pv", self.c1), ("pn", self.c1), ("ot", self.c2)]:
            d.join(self.alpha, circle, self.p[name]["id"])
        d.join(self.beta, self.beta_c1, self.p["bm"]["id"])
        d.circle_role(self.alpha, self.c1, self.p["fa"]["id"], "facilitator")
        d.circle_role(self.alpha, self.c1, self.p["me"]["id"], "mentor")
        self.au_grant = d.project_grant(self.alpha, self.build_one, self.p["au"]["id"], "contribute")
        d.project_grant(self.alpha, self.build_two, self.p["au"]["id"], "view")
        self.pv_grant = d.project_grant(self.alpha, self.build_one, self.p["pv"]["id"], "view")
        d.project_grant(self.alpha, self.build_one, self.p["ot"]["id"], "view")
        d.project_grant(self.alpha, self.build_one, self.p["me"]["id"], "view")
        self.clients = {}

    def tearDown(self):
        self.d.cleanup()

    def as_(self, name):
        if name not in self.clients:
            client = Client()
            status, _, _ = client.sign_in(self.p[name]["subject"], self.beta_key if name == "bm" else self.alpha_key)
            self.assertEqual(status, 200, f"sign-in {name}")
            self.clients[name] = client
        return self.clients[name]

    def create(self, who="au", expect=201, **body):
        payload = {"circle_id": str(self.c1), "summary": "Found a faster fixture loader"} | body
        status, data, _ = self.as_(who).request("POST", "/api/v1/check-ins", payload)
        self.assertEqual(status, expect, data)
        return data

    def revise(self, checkin_id, expected, who="au", expect=201, **body):
        payload = {"expected_revision": expected, "summary": "Found a faster fixture loader"} | body
        status, data, _ = self.as_(who).request("POST", f"/api/v1/check-ins/{checkin_id}/revisions", payload)
        self.assertEqual(status, expect, data)
        return data

    def history(self, checkin_id, who, expect=200, query=""):
        status, data, _ = self.as_(who).request("GET", f"/api/v1/check-ins/{checkin_id}/history{query}")
        self.assertEqual(status, expect, (who, data))
        return data

    def audit_rows(self, checkin_id):
        with engine.connect() as connection:
            return connection.execute(text(
                "SELECT action, result, target_version, details, correlation_id FROM audit_event "
                "WHERE target_id = :k ORDER BY created_at, id"), {"k": checkin_id}).all()

    def denied_count(self, action):
        with engine.connect() as connection:
            return connection.execute(text(
                "SELECT count(*) FROM audit_event WHERE org_id = :o AND action = :a AND result = 'denied'"),
                {"o": self.alpha, "a": action}).scalar_one()


class QuickShareAndExpand(P02World):
    """P02-F01 / P02-H01: short share first, detail later, same update, correct projection."""

    def test_quick_share_then_add_detail(self):
        k = self.create(intent=None)
        self.assertEqual(k["status"], "submitted")
        self.assertEqual(k["current"]["revision"], 1)
        self.assertIsNone(k["current"]["intent"])                       # unlabelled is valid, nothing inferred
        self.assertEqual(k["audience"]["kind"], "circle")
        self.assertIn("C1", k["audience"]["description"])
        with engine.connect() as connection:
            today = connection.execute(text("SELECT (now() AT TIME ZONE 'Asia/Kolkata')::date")).scalar_one()
        self.assertEqual(k["window_key"], today.isoformat())

        k2 = self.revise(k["id"], 1, detail="Swapped to COPY; setup is now 4x faster.", intent="achievement")
        self.assertEqual(k2["id"], k["id"])
        self.assertEqual((k2["status"], k2["current"]["revision"], k2["version"]), ("corrected", 2, 2))
        self.assertEqual(k2["current"]["detail"], "Swapped to COPY; setup is now 4x faster.")

        mine = self.history(k["id"], "au")
        self.assertEqual([i["revision"] for i in mine["items"]], [1, 2])
        self.assertIsNone(mine["items"][0]["detail"])

        peer = self.history(k["id"], "pv")
        self.assertEqual(len(peer["items"]), 2)
        self.assertNotIn("revision", peer["items"][0])                  # no numbers for non-authors
        self.assertNotIn("version", peer["checkin"])
        self.assertNotIn("audience", peer["checkin"])
        self.assertEqual(peer["checkin"]["current"]["detail"], k2["current"]["detail"])
        self.assertEqual(peer["checkin"]["author"], {"display_name": "AU", "is_you": False})

    def test_draft_is_author_only_and_draft_revisions_never_shared(self):
        k = self.create(submit=False, summary="Half-formed idea")
        self.assertEqual(k["status"], "draft")
        self.assertIsNone(k["current"]["submitted_at"])
        self.history(k["id"], "pv", 404)
        k = self.revise(k["id"], 1, submit=False, summary="Still drafting")
        self.assertEqual(k["status"], "draft")
        k = self.revise(k["id"], 2, summary="Shared idea")
        self.assertEqual(k["status"], "submitted")
        peer = self.history(k["id"], "pv")
        self.assertEqual([i["summary"] for i in peer["items"]], ["Shared idea"])
        self.revise(k["id"], 3, submit=False, expect=409)                # cannot un-submit

    def test_audit_records_actions_without_narrative(self):
        k = self.create(project_ref_id=str(self.build_one), summary="Secret narrative text", evidence_links=[LINK])
        self.revise(k["id"], 1, project_ref_id=None, expect=422)          # aggregate identity is fixed
        self.revise(k["id"], 1, detail="More secret narrative", evidence_links=[LINK])
        rows = self.audit_rows(uuid.UUID(k["id"]))
        self.assertEqual([(r.action, r.result, r.target_version) for r in rows],
                         [("checkin.create", "success", 1), ("checkin.revise", "success", 2)])
        for r in rows:
            self.assertEqual(set(r.details), {"revision", "status"})
            self.assertIsNotNone(r.correlation_id)
        dumped = str([tuple(r) for r in rows])
        for secret in ("Secret narrative", "More secret", "git.example.test", "BuildOne"):
            self.assertNotIn(secret, dumped)

    def test_late_revision_is_flagged(self):
        k = self.create()
        self.assertFalse(k["current"]["late"])
        with engine.begin() as connection:  # the update belongs to yesterday's window
            connection.execute(text("UPDATE checkin SET window_key = window_key - 1 WHERE id = :k"), {"k": k["id"]})
        k2 = self.revise(k["id"], 1, detail="Added the next morning")
        self.assertTrue(k2["current"]["late"])


class OneLiveUpdatePerWindow(P02World):
    def test_duplicate_window_returns_existing_id(self):
        k = self.create()
        dup = self.create(expect=409)
        self.assertEqual(dup["error"], {"code": "CHECKIN_EXISTS", "checkin_id": k["id"]})
        self.create(project_ref_id=str(self.build_one))                    # project context is its own slot
        self.create(circle_id=str(self.c2))                                # other circle
        self.create(who="pv")                                              # other author


class ConcurrentEdit(P02World):
    """P02-I01: two tabs edit the same revision; one wins, the other gets 409 and reloads."""

    def test_second_edit_from_same_revision_conflicts(self):
        k = self.create()
        self.revise(k["id"], 1, detail="Tab A")
        conflict = self.revise(k["id"], 1, detail="Tab B", expect=409)
        self.assertEqual(conflict["error"], {"code": "REVISION_CONFLICT", "current_revision": 2})
        reloaded = self.history(k["id"], "au")
        self.assertEqual(reloaded["checkin"]["current"]["detail"], "Tab A")
        self.revise(k["id"], 2, detail="Tab B after reload")

    def test_truly_concurrent_edits_and_creates(self):
        k = self.create()
        clients = [Client() for _ in range(5)]
        for client in clients:
            client.sign_in(self.p["au"]["subject"], self.alpha_key)

        def race(method, path, bodies):
            with ThreadPoolExecutor(len(clients)) as pool:
                return list(pool.map(lambda pair: pair[0].request(method, path, pair[1])[:2], zip(clients, bodies)))

        edits = race("POST", f"/api/v1/check-ins/{k['id']}/revisions",
                     [{"expected_revision": 1, "summary": f"Tab {n}"} for n in range(5)])
        self.assertEqual(sorted(status for status, _ in edits), [201, 409, 409, 409, 409])
        self.assertTrue(all(b["error"]["code"] == "REVISION_CONFLICT" for s, b in edits if s == 409))
        creates = race("POST", "/api/v1/check-ins",
                       [{"circle_id": str(self.c2), "summary": f"Same window {n}"} for n in range(5)])
        self.assertEqual(sorted(status for status, _ in creates), [201, 409, 409, 409, 409])
        self.assertTrue(all(b["error"]["code"] == "CHECKIN_EXISTS" for s, b in creates if s == 409))

    def test_idempotent_replay_and_key_reuse(self):
        client = self.as_("au")
        body = {"circle_id": str(self.c1), "summary": "Once only"}
        s1, b1, _ = client.request("POST", "/api/v1/check-ins", body, key="p02-idem-key-1")
        s2, b2, h2 = client.request("POST", "/api/v1/check-ins", body, key="p02-idem-key-1")
        self.assertEqual((s1, s2), (201, 201))
        self.assertEqual(b1["id"], b2["id"])
        self.assertEqual(h2.get("Idempotent-Replay"), "true")
        s3, b3, _ = client.request("POST", "/api/v1/check-ins", body | {"summary": "Changed"}, key="p02-idem-key-1")
        self.assertEqual((s3, b3), (409, {"error": {"code": "IDEMPOTENCY_KEY_REUSED"}}))


class ScopeAndProjectContext(P02World):
    """P02-S01 API side: circle and project scope both apply before anything is returned."""

    def test_project_checkin_visible_only_with_circle_and_project_scope(self):
        k = self.create(project_ref_id=str(self.build_one), evidence_links=[LINK], intent="learning")
        self.assertEqual(k["project"]["title"], "BuildOne")
        self.assertEqual(k["current"]["evidence_links"], [{"url": LINK, "classification": "restricted"}])
        self.assertIn("OPS-1 BuildOne", k["audience"]["description"])
        for who in ("pv", "me"):                                           # C1 + BuildOne
            seen = self.history(k["id"], who)
            self.assertEqual(seen["checkin"]["project"]["title"], "BuildOne")
            self.assertEqual(seen["items"][0]["evidence_links"][0]["url"], LINK)
        for who in ("pn", "fa", "ot", "ad", "bm"):                         # missing circle or project scope
            self.assertEqual(self.history(k["id"], who, 404), NOT_FOUND)

    def test_general_checkin_visible_to_circle_participants_only(self):
        k = self.create()
        for who in ("pv", "pn", "fa", "me"):
            self.history(k["id"], who)
        for who in ("ot", "ad", "bm"):
            self.history(k["id"], who, 404)

    def test_write_scope(self):
        self.assertEqual(self.create(project_ref_id=str(self.build_two), expect=403), FORBIDDEN)  # view only
        self.assertEqual(self.denied_count("checkin.create"), 1)
        self.assertEqual(self.create(project_ref_id=str(self.beta_ops1), expect=404), NOT_FOUND)  # other org
        self.assertEqual(self.create(project_ref_id=str(uuid.uuid4()), expect=404), NOT_FOUND)
        self.assertEqual(self.create(who="pv", circle_id=str(self.c2), expect=404), NOT_FOUND)    # not in C2
        self.assertEqual(self.create(who="ad", expect=403), FORBIDDEN)     # visible circle, no participation
        self.assertEqual(self.create(who="bm", expect=404), NOT_FOUND)     # other org's circle
        self.assertEqual(self.create(circle_id="not-a-uuid", expect=422)["error"]["fields"], ["circle_id"])
        self.create(who="fa")                                              # facilitators may share too

    def test_revoked_grants_take_effect_on_next_request(self):
        k = self.create(project_ref_id=str(self.build_one), evidence_links=[LINK])
        self.history(k["id"], "pv")
        self.d.run("UPDATE project_grant SET valid_until = now() WHERE id = :g", g=self.pv_grant)
        self.history(k["id"], "pv", 404)
        self.d.run("UPDATE project_grant SET valid_until = now() WHERE id = :g", g=self.au_grant)
        _, mine, _ = self.as_("au").request("GET", "/api/v1/check-ins/mine")
        own = next(i for i in mine["items"] if i["id"] == k["id"])
        self.assertIsNone(own["project"])
        self.assertTrue(own["project_hidden"])
        self.assertEqual(own["current"]["evidence_links"], [])
        self.assertNotIn("BuildOne", str(own))
        self.assertNotIn("OPS-1", str(own))
        self.revise(k["id"], 1, expect=404)                                # project no longer visible to author
        status, _, _ = self.as_("au").request("POST", f"/api/v1/check-ins/{k['id']}/withdraw",
                                              {"expected_revision": 1})
        self.assertEqual(status, 200)                                      # withdrawal stays possible

    def test_cross_org_and_malformed_ids(self):
        k = self.create()
        self.history(k["id"], "bm", 404)
        self.history("not-a-uuid", "au", 404)
        self.history(str(uuid.uuid4()), "au", 404)
        status, _, _ = self.as_("bm").request("POST", f"/api/v1/check-ins/{k['id']}/revisions",
                                              {"expected_revision": 1, "summary": "x"})
        self.assertEqual(status, 404)

    def test_non_author_writes(self):
        k = self.create()
        self.assertEqual(self.revise(k["id"], 1, who="pv", expect=403), FORBIDDEN)   # visible, not theirs
        self.assertEqual(self.revise(k["id"], 1, who="ot", expect=404), NOT_FOUND)   # not visible
        status, _, _ = self.as_("pv").request("POST", f"/api/v1/check-ins/{k['id']}/withdraw",
                                              {"expected_revision": 1})
        self.assertEqual(status, 403)
        self.assertEqual(self.denied_count("checkin.revise"), 1)
        self.assertEqual(self.denied_count("checkin.withdraw"), 1)


class PrivateReflection(P02World):
    """P02-H02 API side: a private revision never reaches other people, directly or by gaps."""

    def test_private_current_revision_hides_checkin(self):
        k = self.create(visibility="private", summary="Private reflection: felt stuck")
        self.assertEqual(k["audience"], {"kind": "private", "description": "Only you"})
        self.history(k["id"], "pv", 404)
        self.revise(k["id"], 1, summary="Shared: unblocked by pairing")    # circle again
        peer = self.history(k["id"], "pv")
        self.assertEqual([i["summary"] for i in peer["items"]], ["Shared: unblocked by pairing"])
        self.assertNotIn("felt stuck", str(peer))
        self.revise(k["id"], 2, visibility="private", summary="Private again")
        self.assertEqual(self.history(k["id"], "pv", 404), NOT_FOUND)     # older shared revision not shown
        self.assertEqual(len(self.history(k["id"], "au")["items"]), 3)    # author keeps everything


class Withdrawal(P02World):
    """P02-F02: withdrawal suppresses the projection; history stays audited for the author."""

    def test_withdraw(self):
        k = self.create(project_ref_id=str(self.build_one), evidence_links=[LINK])
        self.history(k["id"], "pv")
        client = self.as_("au")
        status, body, _ = client.request("POST", f"/api/v1/check-ins/{k['id']}/withdraw", {"expected_revision": 2})
        self.assertEqual((status, body["error"]["code"]), (409, "REVISION_CONFLICT"))
        status, body, _ = client.request("POST", f"/api/v1/check-ins/{k['id']}/withdraw", {"expected_revision": 1})
        self.assertEqual((status, body["status"]), (200, "withdrawn"))
        self.assertIsNotNone(body["withdrawn_at"])
        self.assertEqual(self.history(k["id"], "pv", 404), NOT_FOUND)     # old reference suppressed
        self.assertEqual(self.history(k["id"], "au")["checkin"]["status"], "withdrawn")
        self.assertEqual(self.revise(k["id"], 1, expect=409)["error"]["code"], "CHECKIN_WITHDRAWN")
        status, body, _ = client.request("POST", f"/api/v1/check-ins/{k['id']}/withdraw", {"expected_revision": 1})
        self.assertEqual((status, body["error"]["code"]), (409, "CHECKIN_WITHDRAWN"))
        self.assertEqual([r.action for r in self.audit_rows(uuid.UUID(k["id"]))],
                         ["checkin.create", "checkin.withdraw"])
        again = self.create(project_ref_id=str(self.build_one))           # window is free again
        self.assertNotEqual(again["id"], k["id"])


class Validation(P02World):
    def assertInvalid(self, fields, **body):
        data = self.create(expect=422, **body)
        self.assertEqual(data["error"], {"code": "INVALID_REQUEST", "fields": fields})
        return data

    def test_invalid_content_reports_fields_without_echo(self):
        self.assertInvalid(["summary"], summary="   ")
        self.assertInvalid(["summary"], summary="x" * 281)
        self.assertInvalid(["detail"], detail="x" * 4001)
        self.assertInvalid(["intent"], intent="status-report")
        self.assertInvalid(["visibility"], visibility="organization")
        self.assertInvalid(["mood"], mood="tired")                         # unknown fields are rejected
        self.assertInvalid(["evidence_links"], evidence_links=[LINK])      # links need project context
        pid = str(self.build_one)
        for bad in ("http://git.example.test/repo", "https://user:pw@git.example.test/repo",
                    "https://git.example.test/repo?access_token=abc123", "javascript:alert(1)",
                    "https://git.example.test/a b", "https:///nohost"):
            data = self.assertInvalid(["evidence_links"], project_ref_id=pid, evidence_links=[bad])
            self.assertNotIn(bad, str(data))
        self.assertInvalid(["evidence_links"], project_ref_id=pid, evidence_links=[LINK] * 4)
        self.assertInvalid(["evidence_links"], project_ref_id=pid, evidence_links=[LINK, LINK])
        k = self.create(summary="  Padded  ", detail="   ")
        self.assertEqual((k["current"]["summary"], k["current"]["detail"]), ("Padded", None))
        self.create(circle_id=str(self.c2), project_ref_id=pid,
                    evidence_links=["https://git.example.test/alpha/build-one/blob/main/a.py?plain=1#L10"])


class Pagination(P02World):
    def test_mine_is_cursor_paginated_and_scoped_to_author(self):
        ids = {self.create()["id"], self.create(project_ref_id=str(self.build_one))["id"],
               self.create(circle_id=str(self.c2))["id"]}
        self.create(who="pv")
        client = self.as_("au")
        _, page1, _ = client.request("GET", "/api/v1/check-ins/mine?limit=2")
        self.assertEqual(len(page1["items"]), 2)
        self.assertIsNotNone(page1["next_cursor"])
        _, page2, _ = client.request("GET", f"/api/v1/check-ins/mine?limit=2&cursor={page1['next_cursor']}")
        self.assertEqual(len(page2["items"]), 1)
        self.assertIsNone(page2["next_cursor"])
        self.assertEqual({i["id"] for i in page1["items"] + page2["items"]}, ids)
        _, c2_only, _ = client.request("GET", f"/api/v1/check-ins/mine?circle_id={self.c2}")
        self.assertEqual(len(c2_only["items"]), 1)
        status, body, _ = client.request("GET", "/api/v1/check-ins/mine?cursor=garbage")
        self.assertEqual((status, body["error"]["fields"]), (422, ["cursor"]))

    def test_history_is_cursor_paginated(self):
        k = self.create()
        for n in range(1, 4):
            self.revise(k["id"], n, detail=f"Step {n}")
        page1 = self.history(k["id"], "pv", query="?limit=3")
        page2 = self.history(k["id"], "pv", query=f"?limit=3&cursor={page1['next_cursor']}")
        self.assertEqual([i["detail"] for i in page1["items"] + page2["items"]], [None, "Step 1", "Step 2", "Step 3"])
        self.assertIsNone(page2["next_cursor"])


if __name__ == "__main__":
    unittest.main()
