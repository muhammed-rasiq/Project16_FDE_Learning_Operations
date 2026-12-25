"""P03 sessions: occurrence times in IANA zones (P03-F02), lifecycle, access and replay safety."""
import json
import logging
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import text

from app import occurrence
from app.db import engine
from tests.support import Client, DataFactory

logging.getLogger("operations").setLevel(logging.WARNING)
UTC = timezone.utc
LONDON, KOLKATA = ZoneInfo("Europe/London"), ZoneInfo("Asia/Kolkata")
WEEKLY_WED = {"frequency": "weekly", "weekday": 2, "local_time": "10:00"}
NOT_FOUND = {"error": {"code": "NOT_FOUND"}}
FORBIDDEN = {"error": {"code": "FORBIDDEN"}}


class OccurrenceMath(unittest.TestCase):
    """Pure calculation; the container must carry IANA zone data for these to pass."""

    def test_weekly_local_time_in_kolkata(self):
        after = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)                    # Thursday
        first, second = occurrence.candidates(WEEKLY_WED, "Asia/Kolkata", after, limit=2)
        self.assertEqual(first, datetime(2026, 12, 30, 4, 30, tzinfo=UTC))    # Wed 10:00 IST
        self.assertEqual((second - first).days, 7)

    def test_same_local_time_across_spring_and_autumn_changes(self):
        sunday = {"frequency": "weekly", "weekday": 6, "local_time": "10:00"}
        spring = occurrence.candidates(sunday, "Europe/London", datetime(2027, 3, 20, tzinfo=UTC), limit=2)
        self.assertEqual(spring, [datetime(2027, 3, 21, 10, 0, tzinfo=UTC),   # GMT
                                  datetime(2027, 3, 28, 9, 0, tzinfo=UTC)])   # BST: 10:00 local is 09:00 UTC
        autumn = occurrence.candidates(sunday, "Europe/London", datetime(2027, 10, 24, 12, tzinfo=UTC), limit=1)
        self.assertEqual(autumn, [datetime(2027, 10, 31, 10, 0, tzinfo=UTC)])  # back on GMT
        for instant in spring + autumn:
            self.assertEqual(instant.astimezone(LONDON).time(), time(10, 0))

    def test_gap_and_repeated_hour(self):
        self.assertFalse(occurrence.exists(date(2027, 3, 28), time(1, 30), LONDON))   # does not exist
        self.assertTrue(occurrence.exists(date(2027, 3, 28), time(2, 30), LONDON))
        early = {"frequency": "weekly", "weekday": 6, "local_time": "01:30"}
        found = occurrence.candidates(early, "Europe/London", datetime(2027, 3, 22, tzinfo=UTC), limit=2)
        self.assertEqual([d.astimezone(LONDON).date() for d in found], [date(2027, 4, 4), date(2027, 4, 11)])
        repeated = occurrence.to_utc(date(2027, 10, 31), time(1, 30), LONDON)        # happens twice locally
        self.assertEqual(repeated, datetime(2027, 10, 31, 0, 30, tzinfo=UTC))        # first (BST) occurrence

    def test_monthly_and_fortnightly(self):
        monthly = {"frequency": "monthly", "weekday": 2, "local_time": "10:00"}
        days = [d.astimezone(KOLKATA).date() for d in
                occurrence.candidates(monthly, "Asia/Kolkata", datetime(2026, 12, 24, tzinfo=UTC), limit=3)]
        self.assertEqual(days, [date(2027, 1, 6), date(2027, 2, 3), date(2027, 3, 3)])   # first Wednesdays
        fortnightly = {"frequency": "fortnightly", "weekday": 2, "local_time": "10:00"}
        days = [d.astimezone(KOLKATA).date() for d in occurrence.candidates(
            fortnightly, "Asia/Kolkata", datetime(2026, 12, 24, tzinfo=UTC), anchor=date(2026, 12, 23), limit=2)]
        self.assertEqual(days, [date(2027, 1, 6), date(2027, 1, 20)])

    def test_local_view(self):
        view = occurrence.local_view(datetime(2027, 3, 28, 9, 0, tzinfo=UTC), "Europe/London")
        self.assertEqual(view, {"local_start": "2027-03-28T10:00", "utc_offset": "+01:00", "zone_abbreviation": "BST"})


class SessionWorld(unittest.TestCase):
    """FA facilitates C (Kolkata) and L (London); ME member and MN mentor of C; AD org admin only;
    OT member of the org outside C; BM in another organization."""

    def setUp(self):
        d = self.d = DataFactory()
        self.org, self.org_key = d.org("p03")
        self.beta, self.beta_key = d.org("p03beta")
        self.p = {}
        for name, org in [("fa", self.org), ("me", self.org), ("mn", self.org), ("ad", self.org), ("ot", self.org),
                          ("bm", self.beta)]:
            pid, subject = d.principal(name)
            d.member(org, pid)
            self.p[name] = {"id": pid, "subject": subject}
        d.org_admin(self.org, self.p["ad"]["id"])
        self.c = d.circle(self.org, "c")
        self.london = d.circle(self.org, "l")
        d.run("UPDATE circle SET cadence = CAST(:c AS jsonb) WHERE id = :i", c=json.dumps(WEEKLY_WED), i=self.c)
        d.run("UPDATE circle SET timezone = 'Europe/London', cadence = CAST(:c AS jsonb) WHERE id = :i",
              c=json.dumps({"frequency": "weekly", "weekday": 6, "local_time": "10:00"}), i=self.london)
        self.fa_c = d.circle_role(self.org, self.c, self.p["fa"]["id"], "facilitator")
        d.circle_role(self.org, self.london, self.p["fa"]["id"], "facilitator")
        d.circle_role(self.org, self.c, self.p["mn"]["id"], "mentor")
        d.join(self.org, self.c, self.p["me"]["id"])
        self.clients = {}

    def tearDown(self):
        self.d.cleanup()

    def as_(self, name):
        if name not in self.clients:
            client = Client()
            status, _, _ = client.sign_in(self.p[name]["subject"], self.beta_key if name == "bm" else self.org_key)
            self.assertEqual(status, 200)
            self.clients[name] = client
        return self.clients[name]

    def plan(self, who="fa", expect=201, circle=None, key=None, **body):
        status, data, headers = self.as_(who).request("POST", "/api/v1/sessions",
                                                      {"circle_id": str(circle or self.c)} | body, key=key)
        self.assertEqual(status, expect, data)
        return data

    def move(self, sid, action, version, who="fa", expect=200, **extra):
        status, data, _ = self.as_(who).request("POST", f"/api/v1/sessions/{sid}/transitions",
                                                {"action": action, "expected_version": version} | extra)
        self.assertEqual(status, expect, data)
        return data

    def audit(self, sid):
        with engine.connect() as connection:
            return connection.execute(text("SELECT action, result, details FROM audit_event WHERE target_id = :s "
                                           "ORDER BY created_at, id"), {"s": sid}).all()

    def denied(self, action):
        with engine.connect() as connection:
            return connection.execute(text("SELECT count(*) FROM audit_event WHERE org_id = :o AND action = :a "
                                           "AND result = 'denied'"), {"o": self.org, "a": action}).scalar_one()


class PlanSessions(SessionWorld):
    def test_next_occurrences_from_cadence(self):
        first = self.plan(mode="hybrid")
        self.assertEqual((first["state"], first["version"], first["mode"]), ("planned", 1, "hybrid"))
        self.assertTrue(first["local_start"].endswith("T10:00"))
        self.assertEqual((first["utc_offset"], first["timezone"]), ("+05:30", "Asia/Kolkata"))
        self.assertEqual(datetime.fromisoformat(first["local_start"]).weekday(), 2)
        second = self.plan(mode="async")                                     # next free week
        gap = datetime.fromisoformat(second["starts_at"]) - datetime.fromisoformat(first["starts_at"])
        self.assertEqual(gap.days, 7)
        self.assertTrue(first["can_facilitate"])

    def test_explicit_local_times_and_daylight_saving(self):
        before = self.plan(circle=self.london, local_start="2027-03-21T10:00")
        after = self.plan(circle=self.london, local_start="2027-03-28T10:00")
        self.assertEqual((before["starts_at"][11:16], before["utc_offset"]), ("10:00", "+00:00"))
        self.assertEqual((after["starts_at"][11:16], after["utc_offset"], after["zone_abbreviation"]),
                         ("09:00", "+01:00", "BST"))                         # same local time, UTC moved
        gap = self.plan(circle=self.london, expect=422, local_start="2027-03-28T01:30")
        self.assertEqual(gap["error"]["fields"], ["local_start"])           # does not exist locally
        self.assertEqual(self.plan(expect=422, local_start="2020-01-01T10:00")["error"]["fields"], ["local_start"])
        dup = self.plan(circle=self.london, expect=409, local_start="2027-03-21T10:00")
        self.assertEqual(dup["error"], {"code": "SESSION_EXISTS", "session_id": before["id"]})
        self.plan(expect=422, local_start="2027-13-01T10:00")
        self.plan(expect=422, mode="video")

    def test_who_may_plan(self):
        self.assertEqual(self.plan("me", 403), FORBIDDEN)                  # member
        self.assertEqual(self.plan("mn", 403), FORBIDDEN)                  # mentor
        self.assertEqual(self.plan("ad", 403), FORBIDDEN)                  # org admin without circle role
        self.assertEqual(self.plan("ot", 404), NOT_FOUND)                  # circle not visible
        self.assertEqual(self.plan("bm", 404), NOT_FOUND)                  # other organization
        self.assertEqual(self.denied("session.create"), 3)

    def test_who_may_read(self):
        planned = self.plan()
        for who in ("fa", "me", "mn"):
            status, body, _ = self.as_(who).request("GET", f"/api/v1/sessions?circle_id={self.c}")
            self.assertEqual((status, [s["id"] for s in body["items"]]), (200, [planned["id"]]))
            self.assertEqual(body["can_plan"], who == "fa")
        self.assertEqual(self.as_("ad").request("GET", f"/api/v1/sessions?circle_id={self.c}")[0], 403)
        self.assertEqual(self.as_("ot").request("GET", f"/api/v1/sessions?circle_id={self.c}")[0], 404)
        self.assertEqual(self.as_("bm").request("GET", f"/api/v1/sessions?circle_id={self.c}")[0], 404)

    def test_list_is_cursor_paginated(self):
        ids = [self.plan()["id"] for _ in range(3)]
        client = self.as_("me")
        _, p1, _ = client.request("GET", f"/api/v1/sessions?circle_id={self.c}&limit=2")
        _, p2, _ = client.request("GET", f"/api/v1/sessions?circle_id={self.c}&limit=2&cursor={p1['next_cursor']}")
        self.assertEqual([s["id"] for s in p1["items"] + p2["items"]], list(reversed(ids)))   # newest start first
        self.assertIsNone(p2["next_cursor"])
        self.assertEqual(client.request("GET", f"/api/v1/sessions?circle_id={self.c}&cursor=bad")[0], 422)


class Lifecycle(SessionWorld):
    def test_open_close_publish(self):
        s = self.plan()
        opened = self.move(s["id"], "open", 1)
        self.assertEqual((opened["state"], opened["version"]), ("open", 2))
        self.assertEqual(self.move(s["id"], "close", 1, expect=409)["error"],
                         {"code": "VERSION_CONFLICT", "current_version": 2})
        closed = self.move(s["id"], "close", 2)
        self.assertEqual(self.move(s["id"], "publish", 3, expect=409)["error"]["code"], "RECAP_REQUIRED")
        self.d.run("INSERT INTO recap_revision(org_id,session_id,content_version,content,created_by) "
                   "VALUES (:o,:s,1,'Recap',:b)", o=self.org, s=s["id"], b=self.p["fa"]["id"])
        published = self.move(s["id"], "publish", closed["version"])
        self.assertEqual(published["state"], "published")
        self.assertIsNotNone(published["published_at"])
        self.assertEqual(self.move(s["id"], "cancel", 4, expect=409, reason="Too late")["error"],
                         {"code": "INVALID_TRANSITION", "state": "published"})
        rows = self.audit(uuid.UUID(s["id"]))
        self.assertEqual([(r.action, r.details.get("to")) for r in rows if r.action == "session.transition"],
                         [("session.transition", "open"), ("session.transition", "closed"),
                          ("session.transition", "published")])

    def test_cancellation_needs_reason_and_frees_the_slot(self):
        s = self.plan(local_start="2027-01-13T10:00")
        self.assertEqual(self.move(s["id"], "cancel", 1, expect=422)["error"]["fields"], ["reason"])
        self.assertEqual(self.move(s["id"], "cancel", 1, expect=422, reason="   ")["error"]["fields"], ["reason"])
        self.assertEqual(self.move(s["id"], "open", 1, expect=422, reason="x")["error"]["fields"], ["reason"])
        cancelled = self.move(s["id"], "cancel", 1, reason="Public holiday in the circle's city")
        self.assertEqual((cancelled["state"], cancelled["cancel_reason"]),
                         ("cancelled", "Public holiday in the circle's city"))
        self.assertEqual(self.move(s["id"], "open", 2, expect=409)["error"]["code"], "INVALID_TRANSITION")
        self.plan(local_start="2027-01-13T10:00")                           # slot free again
        details = str([tuple(r) for r in self.audit(uuid.UUID(s["id"]))])
        self.assertNotIn("holiday", details)                                # reason text is not audited
        opened = self.plan(local_start="2027-01-20T10:00")
        self.move(opened["id"], "open", 1)
        self.assertEqual(self.move(opened["id"], "cancel", 2, reason="Facilitator unwell")["state"], "cancelled")

    def test_only_facilitators_move_sessions(self):
        s = self.plan()
        self.assertEqual(self.move(s["id"], "open", 1, who="me", expect=403), FORBIDDEN)
        self.assertEqual(self.move(s["id"], "open", 1, who="ad", expect=404), NOT_FOUND)   # not visible to admin
        self.assertEqual(self.move(s["id"], "open", 1, who="bm", expect=404), NOT_FOUND)
        self.assertEqual(self.denied("session.transition"), 1)

    def test_concurrent_transitions_and_plans(self):
        s = self.plan()
        clients = [Client() for _ in range(4)]
        for client in clients:
            client.sign_in(self.p["fa"]["subject"], self.org_key)
        with ThreadPoolExecutor(4) as pool:
            moves = list(pool.map(lambda c: c.request("POST", f"/api/v1/sessions/{s['id']}/transitions",
                                                      {"action": "open", "expected_version": 1})[0], clients))
        self.assertEqual(sorted(moves), [200, 409, 409, 409])
        with ThreadPoolExecutor(4) as pool:
            plans = list(pool.map(lambda c: c.request("POST", "/api/v1/sessions", {"circle_id": str(self.c)}), clients))
        self.assertEqual(sorted(p[0] for p in plans), [201, 201, 201, 201])
        starts = {p[1]["starts_at"] for p in plans}
        self.assertEqual(len(starts), 4)                                    # each took its own week


class ReplaySafety(SessionWorld):
    def test_replay_after_role_revocation_discloses_nothing(self):
        key = f"p03-plan-{uuid.uuid4().hex}"
        first = self.plan(key=key)
        status, again, headers = self.as_("fa").request("POST", "/api/v1/sessions", {"circle_id": str(self.c)}, key=key)
        self.assertEqual((status, again["id"], headers.get("Idempotent-Replay")), (201, first["id"], "true"))
        self.d.run("UPDATE role_grant SET valid_until = now() WHERE id = :g", g=self.fa_c)
        status, body, headers = self.as_("fa").request("POST", "/api/v1/sessions", {"circle_id": str(self.c)}, key=key)
        self.assertEqual((status, body, headers.get("Idempotent-Replay")), (404, NOT_FOUND, None))
        with engine.connect() as connection:
            count = connection.execute(text("SELECT count(*) FROM session WHERE circle_id = :c"), {"c": self.c})
            self.assertEqual(count.scalar_one(), 1)

    def test_transition_replay_after_revocation(self):
        s = self.plan()
        key = f"p03-open-{uuid.uuid4().hex}"
        body = {"action": "open", "expected_version": 1}
        path = f"/api/v1/sessions/{s['id']}/transitions"
        self.assertEqual(self.as_("fa").request("POST", path, body, key=key)[0], 200)
        self.d.run("UPDATE role_grant SET valid_until = now() WHERE id = :g", g=self.fa_c)
        status, data, _ = self.as_("fa").request("POST", path, body, key=key)
        self.assertEqual((status, data), (404, NOT_FOUND))


class CadenceUpdates(SessionWorld):
    """GAP-005: versioned cadence on the existing circle; history of existing sessions unchanged."""

    def patch(self, who, version, expect, circle=None, **cadence):
        body = {"expected_cadence_version": version, "frequency": "weekly", "weekday": 4,
                "local_time": "16:00"} | cadence
        status, data, _ = self.as_(who).request("PATCH", f"/api/v1/circles/{circle or self.c}/cadence", body)
        self.assertEqual(status, expect, data)
        return data

    def test_update_keeps_existing_sessions_and_versions_new_ones(self):
        before = self.plan()
        updated = self.patch("fa", 1, 200)
        self.assertEqual((updated["cadence_version"], updated["cadence"]),
                         (2, {"frequency": "weekly", "weekday": 4, "local_time": "16:00"}))
        status, listing, _ = self.as_("me").request("GET", f"/api/v1/sessions?circle_id={self.c}")
        old = next(s for s in listing["items"] if s["id"] == before["id"])
        self.assertEqual((old["starts_at"], old["cadence_version"]), (before["starts_at"], 1))   # history unchanged
        after = self.plan()
        self.assertEqual(after["cadence_version"], 2)
        self.assertEqual((datetime.fromisoformat(after["local_start"]).weekday(), after["local_start"][11:]),
                         (4, "16:00"))
        self.assertEqual(self.patch("fa", 1, 409)["error"], {"code": "VERSION_CONFLICT", "current_version": 2})

    def test_who_may_update_and_admin_gains_nothing_else(self):
        s = self.plan()
        self.assertEqual(self.patch("me", 1, 403), FORBIDDEN)
        self.assertEqual(self.patch("mn", 1, 403), FORBIDDEN)
        self.assertEqual(self.patch("ot", 1, 404), NOT_FOUND)
        self.assertEqual(self.patch("bm", 1, 404), NOT_FOUND)
        self.assertEqual(self.patch("ad", 1, 200)["cadence_version"], 2)        # scheduling policy
        self.assertEqual(self.as_("ad").request("GET", f"/api/v1/sessions/{s['id']}/agenda")[0], 404)   # no content
        self.assertEqual(self.as_("ad").request("GET", f"/api/v1/sessions?circle_id={self.c}")[0], 403)
        self.patch("fa", 2, 422, weekday=7)
        self.patch("fa", 2, 422, local_time="25:00")
        self.patch("fa", 2, 422, frequency="daily")
        with engine.connect() as connection:
            audit = connection.execute(text("SELECT details FROM audit_event WHERE action = 'circle.cadence_update' "
                                            "AND result = 'success' AND org_id = :o"), {"o": self.org}).all()
        self.assertEqual([a.details for a in audit], [{"cadence_version": 2}])

    def test_replay_after_role_revocation(self):
        key = f"cadence-{uuid.uuid4().hex}"
        body = {"expected_cadence_version": 1, "frequency": "weekly", "weekday": 4, "local_time": "16:00"}
        self.assertEqual(self.as_("fa").request("PATCH", f"/api/v1/circles/{self.c}/cadence", body, key=key)[0], 200)
        self.d.run("UPDATE role_grant SET valid_until = now() WHERE id = :g", g=self.fa_c)
        status, data, _ = self.as_("fa").request("PATCH", f"/api/v1/circles/{self.c}/cadence", body, key=key)
        self.assertIn(status, (403, 404))
        self.assertNotIn("cadence", str(data))
