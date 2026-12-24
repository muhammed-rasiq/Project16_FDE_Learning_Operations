"""P03 agenda: one queue for async and live items, pinned P02 revisions, readership on every request (P03-F01,
P03-S01 agenda side, P03-H01 agenda side).

World: circle C (Asia/Kolkata); projects BuildOne (P1) and BuildTwo (P2).
  FA facilitator of C, BuildOne view.      FB second facilitator of C, no project grants.
  AU learner in C, contributes to P1 and P2.   ME learner in C, BuildOne view.   MN mentor of C, no grants.
  AD org admin only.   OT org member outside C.   BM another organization.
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
LINK = "https://git.example.test/p03/build-one/pull/3"


class AgendaWorld(unittest.TestCase):
    def setUp(self):
        d = self.d = DataFactory()
        self.org, self.org_key = d.org("agenda")
        self.beta, self.beta_key = d.org("agendabeta")
        self.p = {}
        for name, org in [("fa", self.org), ("fb", self.org), ("au", self.org), ("me", self.org),
                          ("mn", self.org), ("ad", self.org), ("ot", self.org), ("bm", self.beta)]:
            pid, subject = d.principal(name)
            d.member(org, pid)
            self.p[name] = {"id": pid, "subject": subject}
        d.org_admin(self.org, self.p["ad"]["id"])
        self.c = d.circle(self.org, "c")
        self.p1 = d.project(self.org, "OPS-1", "BuildOne")
        self.p2 = d.project(self.org, "OPS-2", "BuildTwo", "confidential")
        self.fa_role = d.circle_role(self.org, self.c, self.p["fa"]["id"], "facilitator")
        d.circle_role(self.org, self.c, self.p["fb"]["id"], "facilitator")
        d.circle_role(self.org, self.c, self.p["mn"]["id"], "mentor")
        for name in ("au", "me"):
            d.join(self.org, self.c, self.p[name]["id"])
        d.project_grant(self.org, self.p1, self.p["fa"]["id"], "view")
        d.project_grant(self.org, self.p1, self.p["me"]["id"], "view")
        d.project_grant(self.org, self.p1, self.p["au"]["id"], "contribute")
        d.project_grant(self.org, self.p2, self.p["au"]["id"], "contribute")
        self.clients = {}
        # AU's updates today: general, BuildOne (link), BuildTwo, private reflection; ME general
        self.general = self.share("au", summary="Async discovery: fixture loader reuses one connection")
        self.build_one = self.share("au", project_ref_id=str(self.p1), summary="BuildOne release checklist automated",
                                    detail="Tag step moved after the build.", intent="achievement",
                                    evidence_links=[LINK])
        self.build_two = self.share("au", project_ref_id=str(self.p2), summary="BuildTwo retry experiment")
        self.me_general = self.share("me", summary="Question: how do you keep fixtures small?", intent="help")
        self.session = self.call("fa", "POST", "/api/v1/sessions", {"circle_id": str(self.c)}, 201)

    def tearDown(self):
        self.d.cleanup()

    def as_(self, name):
        if name not in self.clients:
            client = Client()
            status, _, _ = client.sign_in(self.p[name]["subject"], self.beta_key if name == "bm" else self.org_key)
            self.assertEqual(status, 200)
            self.clients[name] = client
        return self.clients[name]

    def call(self, who, method, path, body=None, expect=None, key=None):
        status, data, _ = self.as_(who).request(method, path, body, key=key)
        if expect is not None:
            self.assertEqual(status, expect, (who, path, data))
        return data

    def share(self, who, **body):
        return self.call(who, "POST", "/api/v1/check-ins", {"circle_id": str(self.c)} | body, 201)

    @property
    def sid(self):
        return self.session["id"]

    def agenda(self, who, expect=200):
        return self.call(who, "GET", f"/api/v1/sessions/{self.sid}/agenda", expect=expect)

    def add(self, who="fa", expect=201, key=None, **body):
        return self.call(who, "POST", f"/api/v1/sessions/{self.sid}/agenda", body, expect, key=key)

    def version(self):
        return self.agenda("fa")["session"]["version"]

    def summaries(self, who):
        return [i["source"]["pinned"]["summary"] if i["origin"] == "async" else i["topic"]
                for i in self.agenda(who)["items"]]


class Candidates(AgendaWorld):
    def test_candidates_respect_the_facilitators_scope(self):
        fa = {c["summary"] for c in self.agenda("fa")["candidates"]}
        self.assertEqual(fa, {self.general["current"]["summary"], self.build_one["current"]["summary"],
                              self.me_general["current"]["summary"]})                 # no BuildTwo
        fb = {c["summary"] for c in self.agenda("fb")["candidates"]}
        self.assertEqual(fb, {self.general["current"]["summary"], self.me_general["current"]["summary"]})
        self.assertNotIn("candidates", self.agenda("me"))                             # facilitators only

    def test_private_draft_and_withdrawn_never_eligible(self):
        self.call("me", "POST", f"/api/v1/check-ins/{self.me_general['id']}/revisions",
                  {"expected_revision": 1, "summary": "Private now", "visibility": "private"}, 201)
        self.call("au", "POST", f"/api/v1/check-ins/{self.general['id']}/withdraw", {"expected_revision": 1}, 200)
        draft = self.call("fb", "POST", "/api/v1/check-ins", {"circle_id": str(self.c), "summary": "Draft idea",
                                                               "submit": False}, 201)
        seen = {c["checkin_id"] for c in self.agenda("fa")["candidates"]}
        self.assertEqual(seen, {self.build_one["id"]})
        for hidden in (self.me_general, self.general, draft, self.build_two):
            self.assertEqual(self.add(source_checkin_id=hidden["id"], expect=404), NOT_FOUND)
        self.assertEqual(self.add(source_checkin_id=str(uuid.uuid4()), expect=404), NOT_FOUND)


class AddAndRead(AgendaWorld):
    def test_one_queue_with_pinned_async_and_live_items(self):
        self.add(source_checkin_id=self.build_one["id"])
        self.add(topic="Blocker: staging database is full", timebox_minutes=10)
        body = self.add(source_checkin_id=self.general["id"])
        items = body["items"]
        self.assertEqual([(i["number"], i["origin"]) for i in items], [(1, "async"), (2, "live"), (3, "async")])
        pinned = items[0]["source"]["pinned"]
        self.assertEqual((pinned["summary"], pinned["detail"], pinned["intent"]),
                         ("BuildOne release checklist automated", "Tag step moved after the build.", "achievement"))
        self.assertEqual(pinned["evidence_links"], [{"url": LINK, "classification": "restricted"}])
        self.assertEqual(items[1]["timebox_minutes"], 10)
        self.assertEqual(self.add(source_checkin_id=self.build_one["id"], expect=409)["error"]["code"],
                         "ALREADY_ON_AGENDA")
        self.assertEqual(self.add(expect=422)["error"]["fields"], ["source_checkin_id", "topic"])
        self.assertEqual(self.add(topic="  ", expect=422)["error"]["fields"], ["source_checkin_id", "topic"])
        self.assertEqual(self.add(topic="x", source_checkin_id=self.general["id"], expect=422)["error"]["code"],
                         "INVALID_REQUEST")
        self.assertEqual(body["session"]["version"], 4)                               # 3 additions

    def test_readership_applies_before_anything_is_returned(self):
        self.add(source_checkin_id=self.build_one["id"])
        self.add(topic="Live topic")
        self.assertEqual(self.summaries("me"), ["BuildOne release checklist automated", "Live topic"])
        mn = self.agenda("mn")["items"]                                               # no BuildOne grant
        self.assertEqual([(i["number"], i["topic"]) for i in mn], [(1, "Live topic")])  # no gap, no count
        self.assertNotIn("BuildOne", str(self.agenda("mn")))
        self.assertNotIn("BuildOne", str(self.agenda("fb")))
        for who in ("ad", "ot", "bm"):
            self.assertEqual(self.agenda(who, 404), NOT_FOUND)

    def test_pinned_revision_survives_later_edits(self):
        self.add(source_checkin_id=self.build_one["id"])
        self.call("au", "POST", f"/api/v1/check-ins/{self.build_one['id']}/revisions",
                  {"expected_revision": 1, "summary": "BuildOne checklist automated (edited)",
                   "evidence_links": [LINK]}, 201)
        item = self.agenda("me")["items"][0]
        self.assertEqual(item["source"]["pinned"]["summary"], "BuildOne release checklist automated")
        self.assertTrue(item["source"]["newer_version_available"])
        self.assertNotIn("revision", item["source"]["pinned"])                       # numbers: author only
        self.assertEqual(self.agenda("au")["items"][0]["source"]["pinned"]["revision"], 1)

    def test_later_restriction_or_withdrawal_hides_the_item(self):
        self.add(source_checkin_id=self.build_one["id"])
        self.add(source_checkin_id=self.general["id"])
        self.call("au", "POST", f"/api/v1/check-ins/{self.build_one['id']}/revisions",
                  {"expected_revision": 1, "summary": "Private second thoughts", "visibility": "private",
                   "evidence_links": [LINK]}, 201)
        self.call("au", "POST", f"/api/v1/check-ins/{self.general['id']}/withdraw", {"expected_revision": 1}, 200)
        for who in ("fa", "me", "mn"):
            self.assertEqual(self.agenda(who)["items"], [])                           # nothing, not even a count
        own = self.agenda("au")["items"]
        self.assertEqual(len(own), 2)
        self.assertTrue(next(i for i in own if i["source"]["checkin_id"] == self.general["id"])["source"]["withdrawn"])
        self.assertNotIn("Private second thoughts", str(self.agenda("au")))           # pinned text only

    def test_who_may_add(self):
        for who, code in (("me", 403), ("mn", 403), ("au", 403), ("ad", 404), ("ot", 404), ("bm", 404)):
            self.add(who, code, topic="Not allowed")
        self.add("fb", topic="Second facilitator topic")


class OrderAndFacilitation(AgendaWorld):
    def test_move_early_speaker_ahead(self):
        """P03-F01: the live sequence changes with audit, and the async detail stays accessible."""
        self.add(source_checkin_id=self.build_one["id"])
        self.add(topic="Blocker: staging database is full")
        early = self.add(source_checkin_id=self.me_general["id"])["items"][2]
        ids = [i["id"] for i in self.agenda("fa")["items"]]
        body = self.call("fa", "PUT", f"/api/v1/sessions/{self.sid}/agenda-order",
                         {"expected_version": self.version(), "item_ids": [ids[2], ids[0], ids[1]]}, 200)
        self.assertEqual([i["id"] for i in body["items"]], [early["id"], ids[0], ids[1]])
        self.call("fa", "PATCH", f"/api/v1/sessions/{self.sid}/agenda/{early['id']}",
                  {"expected_version": 1, "early": True, "status": "discussing"}, 200)
        me_view = self.agenda("me")["items"]
        self.assertEqual((me_view[0]["early"], me_view[0]["status"], me_view[0]["number"]), (True, "discussing", 1))
        self.assertEqual(me_view[1]["source"]["pinned"]["detail"], "Tag step moved after the build.")
        self.call("me", "GET", f"/api/v1/check-ins/{self.build_one['id']}/history", expect=200)   # full detail
        with engine.connect() as connection:
            actions = connection.execute(text("SELECT action, details FROM audit_event WHERE org_id = :o AND "
                                              "action LIKE 'agenda.%' ORDER BY created_at, id"), {"o": self.org}).all()
        self.assertEqual([a.action for a in actions], ["agenda.add"] * 3 + ["agenda.reorder", "agenda.update"])
        self.assertNotIn("Blocker", str([tuple(a) for a in actions]))                # no topic text audited

    def test_reorder_rules(self):
        self.add(source_checkin_id=self.build_one["id"])
        self.add(topic="Live")
        ids = [i["id"] for i in self.agenda("fa")["items"]]
        stale = self.call("fa", "PUT", f"/api/v1/sessions/{self.sid}/agenda-order",
                          {"expected_version": 1, "item_ids": ids}, 409)
        self.assertEqual(stale["error"]["code"], "VERSION_CONFLICT")
        bad = self.call("fa", "PUT", f"/api/v1/sessions/{self.sid}/agenda-order",
                        {"expected_version": self.version(), "item_ids": ids[:1]}, 422)
        self.assertEqual(bad["error"]["fields"], ["item_ids"])
        self.call("me", "PUT", f"/api/v1/sessions/{self.sid}/agenda-order",
                  {"expected_version": self.version(), "item_ids": ids}, 403)

    def test_facilitator_with_fewer_grants_cannot_disturb_hidden_items(self):
        self.add(topic="A")
        self.add(source_checkin_id=self.build_one["id"])       # FB cannot see this one
        self.add(topic="B")
        fb_ids = [i["id"] for i in self.agenda("fb")["items"]]
        self.assertEqual(len(fb_ids), 2)
        every = [i["id"] for i in self.agenda("fa")["items"]]
        wrong = self.call("fb", "PUT", f"/api/v1/sessions/{self.sid}/agenda-order",
                          {"expected_version": self.version(), "item_ids": every}, 422)
        self.assertEqual(wrong["error"]["fields"], ["item_ids"])                     # cannot name hidden items
        self.call("fb", "PUT", f"/api/v1/sessions/{self.sid}/agenda-order",
                  {"expected_version": self.version(), "item_ids": list(reversed(fb_ids))}, 200)
        self.assertEqual(self.summaries("fa"), ["B", "BuildOne release checklist automated", "A"])  # hidden kept slot

    def test_notes_status_and_locking(self):
        item = self.add(topic="Flaky test on BuildOne")["items"][0]
        path = f"/api/v1/sessions/{self.sid}/agenda/{item['id']}"
        self.call("fa", "PATCH", path, {"expected_version": 1, "status": "parked", "timebox_minutes": 5}, 200)
        self.assertEqual(self.call("fa", "PATCH", path, {"expected_version": 1, "status": "queued"}, 409)["error"],
                         {"code": "VERSION_CONFLICT", "current_version": 2})
        self.call("fa", "PATCH", path, {"expected_version": 2}, 422)                  # nothing to change
        self.call("fa", "PATCH", path, {"expected_version": 2, "status": "done"}, 422)
        self.call("me", "PATCH", path, {"expected_version": 2, "status": "queued"}, 403)
        self.call("fa", "PATCH", f"/api/v1/sessions/{self.sid}/agenda/{uuid.uuid4()}",
                  {"expected_version": 1, "status": "queued"}, 404)
        v = self.version()
        moves = f"/api/v1/sessions/{self.sid}/transitions"
        self.call("fa", "POST", moves, {"action": "open", "expected_version": v}, 200)
        self.call("fa", "POST", moves, {"action": "close", "expected_version": v + 1}, 200)
        noted = self.call("fa", "PATCH", path, {"expected_version": 2, "status": "discussed",
                                                "decision": "Pair on it Thursday."}, 200)
        self.assertEqual(noted["items"][0]["decision"], "Pair on it Thursday.")      # notes allowed after close
        self.assertEqual(self.add(topic="Too late", expect=409)["error"], {"code": "SESSION_LOCKED", "state": "closed"})


class ReplayAndShape(AgendaWorld):
    def test_replay_after_role_revocation(self):
        key = f"agenda-{uuid.uuid4().hex}"
        self.add(key=key, source_checkin_id=self.build_one["id"])
        self.d.run("UPDATE role_grant SET valid_until = now() WHERE id = :g", g=self.fa_role)
        again = self.add(expect=404, key=key, source_checkin_id=self.build_one["id"])
        self.assertEqual(again, NOT_FOUND)
        self.assertEqual(len(self.agenda("me")["items"]), 1)                          # no duplicate

    def test_concurrent_additions_get_distinct_positions(self):
        clients = [Client() for _ in range(5)]
        for client in clients:
            client.sign_in(self.p["fa"]["subject"], self.org_key)
        with ThreadPoolExecutor(5) as pool:
            codes = list(pool.map(lambda pair: pair[1].request("POST", f"/api/v1/sessions/{self.sid}/agenda",
                                                               {"topic": f"Topic {pair[0]}"})[0],
                                  enumerate(clients)))
        self.assertEqual(codes, [201] * 5)
        self.assertEqual([i["number"] for i in self.agenda("me")["items"]], [1, 2, 3, 4, 5])
        with engine.connect() as connection:
            positions = connection.execute(text("SELECT position FROM agenda_item WHERE session_id = :s"),
                                           {"s": self.sid}).scalars().all()
        self.assertEqual(sorted(positions), [1, 2, 3, 4, 5])

    def test_no_attendance_or_scoring_fields(self):
        self.add(source_checkin_id=self.build_one["id"])
        dumped = str(self.agenda("fa")).lower()
        for word in ("attend", "present", "absent", "score", "rank"):
            self.assertNotIn(word, dumped)


if __name__ == "__main__":
    unittest.main()
