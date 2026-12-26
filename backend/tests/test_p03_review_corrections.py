"""P03 completion review corrections (2026-12-26).

Finding A: historical recap revisions follow their own visibility; a broader successor never opens up its
predecessor (content, correction reason, date or version number).
Finding B: ownership alone never discloses a follow-up raised from an item the owner can no longer see;
current authorization applies to every follow-up projection, the owner's open commitments included.
"""
import json
import logging

from sqlalchemy import text

from app.db import engine
from tests.test_p03_recap import RecapWorld

logging.getLogger("operations").setLevel(logging.WARNING)

SECRET = "FACILITATOR-ONLY: vendor escalation"
REASON = "RESTRICTED REASON: removed the vendor escalation"


class HistoricalRecapVisibility(RecapWorld):
    def publish_with(self, *versions):
        """Close and publish; versions are (visibility, content, reason) applied in order."""
        self.add(topic="Live topic")
        self.move("open")
        self.move("close")
        latest = None
        for n, (visibility, content, reason) in enumerate(versions):
            body = {"content": content, "visibility": visibility}
            if latest:
                body |= {"supersedes_id": latest, "correction_reason": reason}
            self.recap(**body)
            latest = self.brief("fa")["recap"]["id"]
            if n == 0:
                self.move("publish")
        return latest

    def test_restricted_original_is_not_disclosed_by_a_circle_successor(self):
        self.publish_with(("facilitators", SECRET, None), ("circle", "Circle recap for everyone.", REASON))
        for who in ("me", "au", "mn"):
            brief = self.brief(who)
            self.assertEqual(brief["recap"]["content"], "Circle recap for everyone.")
            self.assertEqual((brief["recap"]["content_version"], brief["recap"]["correction_reason"]), (1, None))
            self.assertIsNone(brief["original_recap"])
            self.assertEqual(len(brief["revisions"]), 1)
            self.assertNotIn("FACILITATOR-ONLY", json.dumps(brief))
            self.assertNotIn("RESTRICTED REASON", json.dumps(brief))
        lead = self.brief("fb")                                                   # facilitators keep history
        self.assertEqual((lead["recap"]["content_version"], lead["recap"]["correction_reason"]), (2, REASON))
        self.assertEqual(lead["original_recap"]["content"], SECRET)
        self.assertEqual([r["content_version"] for r in lead["revisions"]], [1, 2])
        with engine.connect() as connection:                                      # stored history unchanged
            stored = connection.execute(text("SELECT content_version, content, visibility FROM recap_revision "
                                             "WHERE session_id = :s ORDER BY content_version"), {"s": self.sid}).all()
        self.assertEqual([tuple(r) for r in stored],
                         [(1, SECRET, "facilitators"), (2, "Circle recap for everyone.", "circle")])

    def test_hidden_middle_version_leaves_no_trace(self):
        self.publish_with(("circle", "First circle recap.", None), ("facilitators", SECRET, REASON),
                          ("circle", "Second circle recap.", "Shared again with the circle."))
        brief = self.brief("me")
        self.assertEqual(brief["recap"]["content"], "Second circle recap.")
        self.assertEqual(brief["recap"]["content_version"], 2)                  # 1..n within what ME can read
        self.assertIsNone(brief["recap"]["correction_reason"])                  # it corrects a hidden version
        self.assertEqual(brief["original_recap"]["content"], "First circle recap.")
        self.assertEqual([r["content_version"] for r in brief["revisions"]], [1, 2])
        self.assertNotIn("FACILITATOR-ONLY", json.dumps(brief))
        self.assertNotIn("RESTRICTED REASON", json.dumps(brief))
        self.assertEqual([r["content_version"] for r in self.brief("fa")["revisions"]], [1, 2, 3])

    def test_addendum_does_not_reveal_a_hidden_version(self):
        latest = self.publish_with(("circle", "First circle recap.", None), ("facilitators", SECRET, REASON))
        self.addendum("fa", content="Added while the facilitators-only version was current.")
        self.recap(content="Back to the circle.", visibility="circle", supersedes_id=latest,
                   correction_reason="Shared again with the circle.")
        member = self.brief("me")
        self.assertEqual([a["recap_version_at_time"] for a in member["addenda"]], [None])
        self.assertEqual([a["recap_version_at_time"] for a in self.brief("fa")["addenda"]], [2])

    def test_unchanged_when_all_versions_are_circle_visible(self):
        self.publish_with(("circle", "First circle recap.", None), ("circle", "Corrected.", "Named the owner."))
        brief = self.brief("me")
        self.assertEqual((brief["recap"]["content_version"], brief["recap"]["correction_reason"]),
                         (2, "Named the owner."))
        self.assertEqual(brief["original_recap"]["content"], "First circle recap.")


class PersonalCommitmentsFollowReadership(RecapWorld):
    def setUp(self):
        super().setUp()
        self.item = self.add(source_checkin_id=self.build_one["id"])["items"][0]
        self.followup(owner_principal_id=str(self.p["me"]["id"]), title="Try the BuildOne checklist on branches",
                      agenda_item_id=self.item["id"], decision="Tag after build.", item_expected_version=1)
        self.followup(owner_principal_id=str(self.p["me"]["id"]), title="Write the fixture guide")
        self.move("open")
        self.move("close")
        self.recap()
        self.move("publish")
        self.restricted = next(f for f in self.agenda("fa")["followups"] if "BuildOne" in f["title"])

    def titles(self, who):
        brief, agenda = self.brief(who), self.agenda(who)
        return ([f["title"] for f in brief["my_open_followups"]], [f["title"] for f in brief["followups"]],
                [f["title"] for f in agenda["followups"]])

    def revoke(self):
        self.d.run("DELETE FROM project_grant WHERE project_ref_id = :r AND principal_id = :p",
                   r=self.p1, p=self.p["me"]["id"])

    def test_owner_loses_restricted_commitment_with_the_grant(self):
        before = self.titles("me")
        self.assertTrue(all("Try the BuildOne checklist on branches" in t for t in before))
        self.revoke()
        mine, listed, agenda = self.titles("me")
        for titles in (mine, listed, agenda):
            self.assertEqual(titles, ["Write the fixture guide"])               # unrestricted one kept
        self.assertNotIn("BuildOne", json.dumps(self.brief("me")))
        self.assertNotIn("BuildOne", json.dumps(self.agenda("me")))

    def test_hidden_commitment_cannot_be_changed_and_its_state_is_kept(self):
        self.revoke()
        path = f"/api/v1/sessions/{self.sid}/follow-ups/{self.restricted['id']}"
        body = self.call("me", "PATCH", path, {"expected_version": 1, "state": "done"}, 404)
        self.assertNotIn("BuildOne", json.dumps(body))
        with engine.connect() as connection:
            state, version = connection.execute(text("SELECT state, version FROM followup_item WHERE id = :f"),
                                                {"f": self.restricted["id"]}).one()
        self.assertEqual((state, version), ("open", 1))
        self.d.project_grant(self.org, self.p1, self.p["me"]["id"], "view")       # access restored
        mine = self.brief("me")["my_open_followups"]
        self.assertIn(("Try the BuildOne checklist on branches", 1), [(f["title"], f["version"]) for f in mine])

    def test_carried_restricted_commitment_stays_hidden(self):
        nxt = self.call("fa", "POST", "/api/v1/sessions", {"circle_id": str(self.c)}, 201)["id"]
        self.call("fa", "POST", f"/api/v1/sessions/{nxt}/agenda", {"carried_followup_id": self.restricted["id"]}, 201)
        self.revoke()
        agenda = self.call("me", "GET", f"/api/v1/sessions/{nxt}/agenda", expect=200)
        self.assertEqual(agenda["items"], [])
        self.assertNotIn("BuildOne", json.dumps(agenda))
