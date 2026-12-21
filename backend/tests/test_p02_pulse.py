"""P02 pulse (BR-008): scope before counting, private/draft/withdrawn suppression, S2 fixture facts.

API tests reuse the P02World from test_p02_api. S2 tests run inside a transaction that is rolled back,
so the shared database keeps only S1 and the P02 validation script still starts from a fresh world.
"""
import logging
import unittest
from datetime import date, timedelta

from sqlalchemy import text

from app.api_p02 import collect_pulse
from app.db import engine
from app.fixtures import load_s2
from tests.test_p02_api import LINK, NOT_FOUND, P02World

logging.getLogger("operations").setLevel(logging.WARNING)


class PulseApi(P02World):
    def pulse(self, who, circle=None, expect=200, query=""):
        status, data, _ = self.as_(who).request("GET", f"/api/v1/pulse?circle_id={circle or self.c1}{query}")
        self.assertEqual(status, expect, (who, data))
        return data

    def share_mixture(self):
        """C1: general, BuildOne with link, private reflection, draft, withdrawn; C2: BuildTwo-free general."""
        general = self.create(summary="General discovery")
        project = self.create(project_ref_id=str(self.build_one), evidence_links=[LINK],
                              summary="BuildOne achievement", intent="achievement")
        private = self.create(who="pv", visibility="private", summary="Private reflection PV")
        self.create(who="pn", submit=False, summary="Draft by PN")
        gone = self.create(who="fa", summary="Withdrawn by FA")
        self.as_("fa").request("POST", f"/api/v1/check-ins/{gone['id']}/withdraw", {"expected_revision": 1})
        return general, project, private

    def test_scope_applies_before_counting(self):
        general, project, _ = self.share_mixture()
        expected = {"au": 2, "pv": 2, "me": 2, "pn": 1, "fa": 1}
        for who, count in expected.items():
            body = self.pulse(who)
            self.assertEqual(body["coverage"]["visible_contributions"], count, who)
            self.assertEqual(len(body["items"]), count, who)
            self.assertEqual(body["coverage"]["general"], 1, who)
            text_seen = str(body)
            for hidden in ("Private reflection", "Draft by PN", "Withdrawn by FA"):
                self.assertNotIn(hidden, text_seen, who)                 # H02: not in cards, pulse or counts
            if count == 1:                                                # no BuildOne grant
                self.assertEqual(body["coverage"]["projects"], [])
                for hidden in ("BuildOne", "OPS-1", "git.example.test", project["id"]):
                    self.assertNotIn(hidden, text_seen, who)
            else:
                self.assertEqual([(p["external_key"], p["visible_contributions"])
                                  for p in body["coverage"]["projects"]], [("OPS-1", 1)])
                card = next(i for i in body["items"] if i["id"] == project["id"])
                self.assertEqual(card["evidence_links"][0]["url"], LINK)
                self.assertEqual(card["intent"], "achievement")
        mine = self.pulse("au")["items"]
        self.assertTrue(all(i["author"]["is_you"] for i in mine))
        self.assertEqual(self.pulse("pv")["coverage"]["visible_contributions"], 2)   # own private not counted

    def test_who_may_read_the_pulse(self):
        self.share_mixture()
        self.assertEqual(self.pulse("ad", expect=403), {"error": {"code": "FORBIDDEN"}})  # admin, no circle role
        self.assertEqual(self.denied_count("pulse.read"), 1)
        self.assertEqual(self.pulse("ot", expect=404), NOT_FOUND)         # not in C1
        self.assertEqual(self.pulse("bm", expect=404), NOT_FOUND)         # other org
        self.pulse("au", circle="not-a-uuid", expect=404)
        other = self.pulse("ot", circle=self.c2)                          # C2 has nothing shared
        self.assertEqual((other["coverage"]["visible_contributions"], other["items"]), (0, []))
        self.assertIn("not who attended", other["coverage"]["note"])

    def test_revoked_grant_changes_pulse_immediately(self):
        self.share_mixture()
        self.assertEqual(self.pulse("pv")["coverage"]["visible_contributions"], 2)
        self.d.run("UPDATE project_grant SET valid_until = now() WHERE id = :g", g=self.pv_grant)
        body = self.pulse("pv")
        self.assertEqual(body["coverage"]["visible_contributions"], 1)
        self.assertNotIn("BuildOne", str(body))

    def test_window_and_stale_state(self):
        self.share_mixture()
        today = date.fromisoformat(self.pulse("au")["window"]["today"])
        current = self.pulse("au", query=f"&as_of={today}&days=1")
        self.assertEqual((current["window"]["from"], current["window"]["stale"]), (today.isoformat(), False))
        self.assertEqual(len(current["items"]), 2)
        earlier = self.pulse("au", query=f"&as_of={today - timedelta(days=1)}")
        self.assertTrue(earlier["window"]["stale"])
        self.assertEqual(earlier["coverage"]["visible_contributions"], 0)
        bad = self.pulse("au", expect=422, query=f"&as_of={today + timedelta(days=1)}")
        self.assertEqual(bad["error"]["fields"], ["as_of"])
        self.pulse("au", expect=422, query="&days=0")
        self.pulse("au", expect=422, query="&cursor=garbage")

    def test_corrected_and_late_cards_and_pagination(self):
        self.share_mixture()
        k = self.create(who="pv", circle_id=str(self.c1), project_ref_id=str(self.build_one),
                        summary="PV project note", expect=403)            # PV has view rights only
        self.assertEqual(k, {"error": {"code": "FORBIDDEN"}})
        first = self.pulse("au", query="&limit=1")
        self.assertEqual(len(first["items"]), 1)
        second = self.pulse("au", query=f"&limit=1&cursor={first['next_cursor']}")
        self.assertEqual(len(second["items"]), 1)
        self.assertIsNone(second["next_cursor"])
        self.assertNotEqual(first["items"][0]["id"], second["items"][0]["id"])
        self.assertEqual(first["coverage"], second["coverage"])           # counts do not depend on the page
        target = second["items"][0]
        self.revise(target["id"], 1, detail="Expanded later")
        card = next(i for i in self.pulse("pv")["items"] if i["id"] == target["id"])
        self.assertEqual((card["corrected"], card["has_detail"]), (True, True))


class S2Fixture(unittest.TestCase):
    """S2 loads repeatably and every viewer's pulse matches the scenario's promises."""

    def setUp(self):
        self.connection = engine.connect()
        self.transaction = self.connection.begin()
        self.created = load_s2(self.connection)

    def tearDown(self):
        self.transaction.rollback()
        self.connection.close()

    def ids(self, sql, **params):
        return self.connection.execute(text(sql), params).scalar_one()

    def view(self, subject, circle_key):
        alpha = self.ids("SELECT id FROM organization WHERE key='alpha'")
        person = self.ids("SELECT id FROM principal WHERE issuer='synthetic-dev' AND subject=:s", s=subject)
        circle = self.ids("SELECT id FROM circle WHERE org_id=:o AND key=:k", o=alpha, k=circle_key)
        today = self.ids("SELECT (now() AT TIME ZONE 'Asia/Kolkata')::date")
        return collect_pulse(self.connection, alpha, person, circle, today - timedelta(days=6), today, limit=50)

    def test_second_load_creates_nothing(self):
        if self.created["checkin"] == 0:
            self.skipTest("S2 already present in this database")
        self.assertEqual((self.created["checkin"], self.created["checkin_revision"],
                          self.created["scoped_evidence_ref"]), (7, 8, 4))
        again = load_s2(self.connection)
        self.assertEqual(sum(again.values()), 0, again)

    def test_unequal_grants_give_different_pulses(self):
        expected = {  # (subject, circle): (visible count, project keys shown)
            ("l1", "c1"): (2, ["OPS-1"]), ("l3", "c1"): (2, ["OPS-1"]), ("l4", "c1"): (2, ["OPS-1"]),
            ("f1", "c1"): (1, []),
            ("l2", "c2"): (2, ["OPS-2"]), ("l4", "c2"): (2, ["OPS-2"]),
            ("l3", "c2"): (0, []), ("m1", "c2"): (0, []),
        }
        for (subject, circle), (count, keys) in expected.items():
            body = self.view(subject, circle)
            self.assertEqual(body["coverage"]["visible_contributions"], count, (subject, circle))
            self.assertEqual([p["external_key"] for p in body["coverage"]["projects"]], keys, (subject, circle))
            seen = str(body)
            for hidden in ("Private reflection", "Draft: an idea", "wrong circle"):
                self.assertNotIn(hidden, seen, (subject, circle))
            if "OPS-2" not in keys:
                self.assertNotIn("build-two", seen, (subject, circle))
                self.assertNotIn("BuildTwo", seen, (subject, circle))
            if "OPS-1" not in keys:
                self.assertNotIn("build-one", seen, (subject, circle))

    def test_order_and_expanded_card(self):
        c1 = self.view("l4", "c1")["items"]
        self.assertEqual([i["author"]["display_name"] for i in c1], ["L4 Learner", "L1 Learner"])  # newest first
        expanded = c1[0]
        self.assertEqual((expanded["corrected"], expanded["has_detail"], expanded["intent"]),
                         (True, True, "achievement"))
        self.assertEqual(expanded["evidence_links"], [{"url": "https://git.example.test/alpha/build-one/pull/7",
                                                       "classification": "restricted"}])
        c2 = self.view("l2", "c2")["items"]
        link = next(i for i in c2 if i["author"]["display_name"] == "L2 Learner")["evidence_links"][0]
        self.assertEqual(link["classification"], "confidential")


if __name__ == "__main__":
    unittest.main()
