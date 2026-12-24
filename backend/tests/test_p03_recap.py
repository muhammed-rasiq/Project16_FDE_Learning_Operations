"""P03 follow-ups, recaps, addenda, carry-forward and the catch-up brief (P03-I01, P03-U01, P03-S01, P03-H01).

Reuses the AgendaWorld from test_p03_agenda (circle C, BuildOne/BuildTwo, FA/FB facilitators, AU and ME
learners, MN mentor, AD admin, OT outsider, BM other organization).
"""
import logging
import uuid

from sqlalchemy import text

from app.db import engine
from tests.test_p03_agenda import FORBIDDEN, NOT_FOUND, AgendaWorld

logging.getLogger("operations").setLevel(logging.WARNING)


class RecapWorld(AgendaWorld):
    def move(self, action, sid=None, **extra):
        sid = sid or self.sid
        version = self.call("fa", "GET", f"/api/v1/sessions/{sid}/agenda", expect=200)["session"]["version"]
        return self.call("fa", "POST", f"/api/v1/sessions/{sid}/transitions",
                         {"action": action, "expected_version": version} | extra, 200)

    def followup(self, who="fa", expect=201, sid=None, **body):
        return self.call(who, "POST", f"/api/v1/sessions/{sid or self.sid}/follow-ups", body, expect)

    def recap(self, who="fa", expect=201, sid=None, key=None, **body):
        return self.call(who, "POST", f"/api/v1/sessions/{sid or self.sid}/recaps",
                         {"content": "We prioritised the staging blocker."} | body, expect, key=key)

    def brief(self, who, expect=200, sid=None):
        return self.call(who, "GET", f"/api/v1/sessions/{sid or self.sid}/brief", expect=expect)

    def addendum(self, who, expect=201, **body):
        return self.call(who, "POST", f"/api/v1/sessions/{self.sid}/addenda", body, expect)

    def hybrid_day(self):
        """S2: an async update and a live blocker; the blocker gets one committed owner; recap and publish."""
        async_item = self.add(source_checkin_id=self.build_one["id"])["items"][0]
        blocker = self.add(topic="Blocker: staging database is full", timebox_minutes=10)["items"][1]
        self.followup(owner_principal_id=str(self.p["me"]["id"]), title="Free space on staging",
                      due_on="2027-01-08", agenda_item_id=blocker["id"], decision="ME clears old snapshots.",
                      item_expected_version=1)
        self.move("open")
        self.move("close")
        return async_item, blocker


class FollowupsAndNotes(RecapWorld):
    def test_note_and_followup_commit_together(self):
        blocker = self.add(topic="Blocker")["items"][0]
        body = self.followup(owner_principal_id=str(self.p["me"]["id"]), title="Free space",
                             agenda_item_id=blocker["id"], decision="Clear old snapshots.", item_expected_version=1)
        item = body["items"][0]
        self.assertEqual((item["decision"], item["status"], item["version"]), ("Clear old snapshots.", "discussed", 2))
        self.assertEqual([(f["title"], f["owner"]["display_name"]) for f in body["followups"]], [("Free space", "ME")])
        stale = self.followup(expect=409, owner_principal_id=str(self.p["au"]["id"]), title="Second",
                              agenda_item_id=blocker["id"], decision="Other note", item_expected_version=1)
        self.assertEqual(stale["error"]["code"], "VERSION_CONFLICT")
        self.assertEqual(len(self.agenda("fa")["followups"]), 1)          # nothing half-saved
        self.assertEqual(self.agenda("fa")["items"][0]["decision"], "Clear old snapshots.")

    def test_followup_rules(self):
        owners = {o["display_name"] for o in self.agenda("fa")["owners"]}
        self.assertEqual(owners, {"FA", "FB", "AU", "ME", "MN"})           # circle participants only
        outsider = self.followup(expect=422, owner_principal_id=str(self.p["ot"]["id"]), title="x")
        self.assertEqual(outsider["error"]["fields"], ["owner_principal_id"])
        self.followup(expect=422, owner_principal_id=str(self.p["me"]["id"]), title="   ")
        self.followup(expect=422, owner_principal_id=str(self.p["me"]["id"]), title="x", decision="note only")
        self.followup("me", 403, owner_principal_id=str(self.p["me"]["id"]), title="x")
        self.followup("ad", 404, owner_principal_id=str(self.p["me"]["id"]), title="x")
        self.followup(expect=404, owner_principal_id=str(self.p["me"]["id"]), title="x",
                      agenda_item_id=str(uuid.uuid4()))

    def test_owner_marks_own_commitment(self):
        made = self.followup(owner_principal_id=str(self.p["me"]["id"]), title="Write the fixture guide")
        fid = made["followups"][0]["id"]
        path = f"/api/v1/sessions/{self.sid}/follow-ups/{fid}"
        self.call("mn", "PATCH", path, {"expected_version": 1, "state": "done"}, 403)
        done = self.call("me", "PATCH", path, {"expected_version": 1, "state": "done"}, 200)
        self.assertEqual((done["state"], done["owner"]["is_you"]), ("done", True))
        self.call("me", "PATCH", path, {"expected_version": 1, "state": "open"}, 409)
        self.call("fa", "PATCH", path, {"expected_version": 2, "state": "open"}, 200)


class PublishAndCatchUp(RecapWorld):
    def test_publish_review_then_brief(self):
        async_item, blocker = self.hybrid_day()
        preview = self.brief("fa")
        self.assertEqual((preview["status"], preview["recap"]), ("preview", None))
        self.assertEqual(self.brief("me", 409)["error"]["code"], "BRIEF_NOT_PUBLISHED")
        self.call("fa", "POST", f"/api/v1/sessions/{self.sid}/transitions",
                  {"action": "publish", "expected_version": preview["session"]["version"]}, 409)   # needs a recap
        reviewed = self.recap(milestone_item_ids=[async_item["id"]])
        self.assertEqual((reviewed["status"], reviewed["recap"]["content_version"]), ("preview", 1))
        self.move("publish")
        brief = self.brief("me")
        self.assertEqual((brief["status"], brief["recap"]["content"]),
                         ("published", "We prioritised the staging blocker."))
        self.assertEqual([i["origin"] for i in brief["items"]], ["async", "live"])          # both, one flow
        self.assertEqual(brief["items"][0]["source"]["window_key"], self.build_one["window_key"])   # origin date
        self.assertEqual([m["source"]["pinned"]["summary"] for m in brief["milestones"]],
                         ["BuildOne release checklist automated"])
        self.assertEqual([(f["title"], f["owner"]["is_you"]) for f in brief["followups"]],
                         [("Free space on staging", True)])
        self.assertEqual([f["title"] for f in brief["my_open_followups"]], ["Free space on staging"])   # U01
        self.assertEqual(brief["attendance"], "not recorded")
        self.assertNotIn("score", str(brief).lower())

    def test_late_addendum_and_correction_keep_the_original(self):
        """P03-I01: original snapshot stable; addendum visible."""
        self.hybrid_day()
        first = self.recap()["recap"]
        self.move("publish")
        self.addendum("au", content="Late detail: the checklist also covers rollbacks.",
                      source_checkin_id=self.general["id"])
        self.addendum("me", content="I missed the call; I'll clear the snapshots on Monday.")
        corrected = self.recap(content="We prioritised the staging blocker (owner confirmed).",
                               supersedes_id=first["id"], correction_reason="Owner name confirmed")
        self.assertEqual(corrected["recap"]["content_version"], 2)
        brief = self.brief("mn")
        self.assertEqual(brief["original_recap"]["content"], "We prioritised the staging blocker.")
        self.assertEqual(brief["recap"]["correction_reason"], "Owner name confirmed")
        self.assertEqual([a["recap_version_at_time"] for a in brief["addenda"]], [1, 1])
        self.assertEqual(brief["addenda"][0]["attached_update"]["summary"], self.general["current"]["summary"])
        with engine.connect() as connection:
            v1 = connection.execute(text("SELECT content, snapshot FROM recap_revision WHERE id = :r"),
                                    {"r": first["id"]}).first()
        self.assertEqual(v1.content, "We prioritised the staging blocker.")             # unchanged in storage
        self.assertEqual(len(v1.snapshot["items"]), 2)

    def test_recap_rules(self):
        async_item, blocker = self.hybrid_day()
        self.recap(expect=422, supersedes_id=str(uuid.uuid4()), correction_reason="x")   # nothing to supersede
        self.recap(expect=422, milestone_item_ids=[blocker["id"]])                     # live topics are not milestones
        self.recap(expect=422, content="   ")
        self.recap("me", 403)
        first = self.recap()["recap"]
        conflict = self.recap(expect=409)
        self.assertEqual(conflict["error"], {"code": "RECAP_CONFLICT", "current_recap_id": first["id"],
                                             "current_version": 1})
        self.recap(expect=422, supersedes_id=first["id"])                                # reason required
        other = self.call("fa", "POST", "/api/v1/sessions", {"circle_id": str(self.c)}, 201)
        self.recap(expect=409, sid=other["id"])                                          # planned: locked
        with engine.connect() as connection:
            audit = connection.execute(text("SELECT details FROM audit_event WHERE action = 'recap.create' "
                                            "AND org_id = :o"), {"o": self.org}).all()
        self.assertNotIn("staging", str([tuple(a) for a in audit]))


class CarryForward(RecapWorld):
    def test_carry_one_item_without_duplicate_commitment(self):
        self.hybrid_day()
        self.recap()
        self.move("publish")
        fid = self.brief("me")["followups"][0]["id"]
        nxt = self.call("fa", "POST", "/api/v1/sessions", {"circle_id": str(self.c)}, 201)
        path = f"/api/v1/sessions/{nxt['id']}/agenda"
        offered = self.call("fa", "GET", path, expect=200)["carry_candidates"]
        self.assertEqual([f["id"] for f in offered], [fid])
        carried = self.call("fa", "POST", path, {"carried_followup_id": fid}, 201)["items"][0]
        self.assertEqual((carried["origin"], carried["followup"]["title"]), ("carried", "Free space on staging"))
        self.assertEqual(self.call("fa", "POST", path, {"carried_followup_id": fid}, 409)["error"]["code"],
                         "ALREADY_ON_AGENDA")
        self.assertEqual(self.call("fa", "GET", path, expect=200)["carry_candidates"], [])
        with engine.connect() as connection:
            count = connection.execute(text("SELECT count(*) FROM followup_item WHERE org_id = :o"), {"o": self.org})
            self.assertEqual(count.scalar_one(), 1)                                      # still one commitment
        self.call("me", "PATCH", f"/api/v1/sessions/{self.sid}/follow-ups/{fid}",
                  {"expected_version": 1, "state": "done"}, 200)
        third = self.call("fa", "POST", "/api/v1/sessions", {"circle_id": str(self.c)}, 201)
        closed = self.call("fa", "POST", f"/api/v1/sessions/{third['id']}/agenda", {"carried_followup_id": fid}, 409)
        self.assertEqual(closed["error"]["code"], "FOLLOWUP_NOT_OPEN")


class BriefScope(RecapWorld):
    """P03-S01: publication and recap reads outside scope are denied or redacted before results and counts."""

    def test_outsiders_and_admin_get_nothing(self):
        self.hybrid_day()
        self.recap()
        self.move("publish")
        for who in ("ad", "ot", "bm"):
            self.assertEqual(self.brief(who, 404), NOT_FOUND)
        self.assertEqual(self.recap("me", 403), FORBIDDEN)
        self.assertEqual(self.recap("ad", 404), NOT_FOUND)
        self.addendum("ot", 404, content="x")

    def test_restricted_items_redacted_before_counts(self):
        async_item, _ = self.hybrid_day()
        self.recap(milestone_item_ids=[async_item["id"]])
        self.move("publish")
        mn = self.brief("mn")                                                          # no BuildOne grant
        self.assertEqual(([i["number"] for i in mn["items"]], mn["milestones"]), ([1], []))
        self.assertNotIn("BuildOne", str(mn))
        self.call("au", "POST", f"/api/v1/check-ins/{self.build_one['id']}/withdraw", {"expected_revision": 1}, 200)
        me = self.brief("me")                                                          # withdrawn after publishing
        self.assertEqual((len(me["items"]), me["milestones"]), (1, []))
        self.assertNotIn("BuildOne", str(me))

    def test_facilitator_only_recap_and_addenda(self):
        self.hybrid_day()
        self.recap(visibility="facilitators")
        self.move("publish")
        self.assertEqual(self.brief("me", 404), NOT_FOUND)
        self.brief("fb")
        recap = self.brief("fa")["recap"]
        self.recap(supersedes_id=recap["id"], correction_reason="Share with the circle")      # now circle-wide
        self.addendum("fb", content="Facilitator note", scope="facilitators")
        self.addendum("me", content="My note for facilitators", scope="facilitators")
        self.assertEqual([a["content"] for a in self.brief("me")["addenda"]], ["My note for facilitators"])
        self.assertEqual(len(self.brief("fa")["addenda"]), 2)
        self.assertEqual(self.brief("mn")["addenda"], [])

    def test_followup_from_hidden_item_is_hidden(self):
        async_item, _ = self.hybrid_day()
        self.call("fa", "PATCH", f"/api/v1/sessions/{self.sid}/agenda/{async_item['id']}",
                  {"expected_version": 1, "status": "discussed"}, 200)
        self.followup(owner_principal_id=str(self.p["au"]["id"]), title="BuildOne: document the tag step",
                      agenda_item_id=async_item["id"])
        self.recap()
        self.move("publish")
        self.assertEqual([f["title"] for f in self.brief("mn")["followups"]], ["Free space on staging"])
        self.assertEqual(len(self.brief("au")["followups"]), 2)                         # owner sees own

    def test_recap_replay_after_role_revocation(self):
        self.hybrid_day()
        key = f"recap-{uuid.uuid4().hex}"
        self.recap(key=key)
        self.d.run("UPDATE role_grant SET valid_until = now() WHERE id = :g", g=self.fa_role)
        self.assertEqual(self.recap(expect=404, key=key), NOT_FOUND)
