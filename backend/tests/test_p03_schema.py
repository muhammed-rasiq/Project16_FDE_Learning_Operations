"""P03 schema guarantees: sessions, one agenda queue, follow-ups, append-only recaps and addenda.

Runs inside a rolled-back transaction, like the P01/P02 schema tests; violations run in savepoints.
"""
import unittest

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.db import engine
from app.schema import expected_revision
from tests.test_p01_schema import SchemaScenario

START = "2026-12-28 04:30:00+00"   # 10:00 in Asia/Kolkata


class P03SchemaTest(unittest.TestCase):
    def setUp(self):
        self.connection = engine.connect()
        self.transaction = self.connection.begin()
        self.s = SchemaScenario(self.connection)

    def tearDown(self):
        self.transaction.rollback()
        self.connection.close()

    # ---- helpers ---------------------------------------------------------------
    def row(self, sql, **params):
        return self.connection.execute(text(sql + " RETURNING id"), params).scalar_one()

    def run_sql(self, sql, **params):
        self.connection.execute(text(sql), params)

    def assertRejected(self, fn, *args, **kwargs):
        savepoint = self.connection.begin_nested()
        with self.assertRaises(IntegrityError):
            fn(*args, **kwargs)
        savepoint.rollback()

    def session(self, org=None, circle=None, start=START, state="planned", by=None, **extra):
        cols = {"org_id": org or self.s.alpha, "circle_id": circle or self.s.c1, "mode": "hybrid",
                "starts_at": start, "timezone": "Asia/Kolkata", "cadence_version": 1, "state": state,
                "created_by": by or self.s.l1} | extra
        names = ",".join(cols)
        return self.row(f"INSERT INTO session({names}) VALUES ({','.join(':' + c for c in cols)})", **cols)

    def update(self, org=None, circle=None, author=None, day="2026-12-28"):
        k = self.row("INSERT INTO checkin(org_id,circle_id,author_principal_id,window_key,status) "
                     "VALUES (:o,:c,:a,:d,'submitted')", o=org or self.s.alpha, c=circle or self.s.c1,
                     a=author or self.s.l1, d=day)
        r = self.row("INSERT INTO checkin_revision(org_id,checkin_id,revision_number,summary,submitted_at) "
                     "VALUES (:o,:k,1,'Shared',now())", o=org or self.s.alpha, k=k)
        return k, r

    def agenda(self, session, position=1, origin="live", topic="Topic", checkin=None, revision=None,
               followup=None, org=None, **extra):
        cols = {"org_id": org or self.s.alpha, "session_id": session, "position": position, "origin": origin,
                "topic": topic, "source_checkin_id": checkin, "source_revision_id": revision,
                "carried_followup_id": followup, "added_by": self.s.l1} | extra
        return self.row(f"INSERT INTO agenda_item({','.join(cols)}) VALUES ({','.join(':' + c for c in cols)})",
                        **cols)

    def followup(self, session, item=None, owner=None, org=None, state="open", closed=False):
        return self.row("INSERT INTO followup_item(org_id,session_id,agenda_item_id,owner_principal_id,title,"
                        "state,closed_at,created_by) VALUES (:o,:s,:i,:w,'Pair on the flaky test',:st,"
                        "CASE WHEN :c THEN now() END,:b)", o=org or self.s.alpha, s=session, i=item,
                        w=owner or self.s.l1, st=state, c=closed, b=self.s.l1)

    def recap(self, session, number=1, supersedes=None, reason=None, org=None, content="We discussed X."):
        return self.row("INSERT INTO recap_revision(org_id,session_id,content_version,content,supersedes_id,"
                        "correction_reason,created_by) VALUES (:o,:s,:n,:t,:sup,:r,:b)",
                        o=org or self.s.alpha, s=session, n=number, t=content, sup=supersedes, r=reason,
                        b=self.s.l1)

    def addendum(self, session, recap, content="Late detail", org=None, scope="circle"):
        return self.row("INSERT INTO session_addendum(org_id,session_id,recap_id,author_principal_id,content,scope)"
                        " VALUES (:o,:s,:r,:a,:t,:sc)", o=org or self.s.alpha, s=session, r=recap,
                        a=self.s.l1, t=content, sc=scope)

    # ---- tests -----------------------------------------------------------------
    def test_database_is_at_p03_head(self):
        revision = self.connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        self.assertEqual(revision, expected_revision())
        self.assertEqual(revision, "0004_p03_sessions")

    def test_session_values_and_lifecycle_consistency(self):
        for bad in ({"mode": "video"}, {"state": "archived"}, {"timezone": ""}, {"duration_minutes": 2},
                    {"cadence_version": 0}):
            self.assertRejected(self.session, **bad)
        self.assertRejected(self.session, state="cancelled")                                  # needs a reason
        self.assertRejected(self.session, state="cancelled", cancel_reason="   ", cancelled_at="2026-12-27")
        self.assertRejected(self.session, state="published")                                  # needs times
        self.assertRejected(self.session, state="closed", opened_at="2026-12-28 04:30+00")
        self.session(state="closed", opened_at="2026-12-28 04:30+00", closed_at="2026-12-28 05:30+00")

    def test_one_live_session_per_circle_and_start(self):
        first = self.session()
        self.assertRejected(self.session)
        self.run_sql("UPDATE session SET state='cancelled', cancel_reason='Holiday', cancelled_at=now() "
                     "WHERE id=:i", i=first)
        self.session()                                                                       # slot freed
        self.session(start="2027-01-04 04:30:00+00")

    def test_cross_org_links_rejected(self):
        self.assertRejected(self.session, circle=self.s.c_beta)          # other org's circle
        self.assertRejected(self.session, by=self.s.l2)                  # creator not an Alpha member
        alpha_session = self.session()
        self.assertRejected(self.agenda, alpha_session, org=self.s.beta)
        self.assertRejected(self.followup, alpha_session, owner=self.s.l2)

    def test_agenda_origins_and_pinned_revisions(self):
        s = self.session()
        k1, r1 = self.update()
        k2, r2 = self.update(day="2026-12-27")
        self.agenda(s, 1, "async", None, k1, r1)
        self.assertRejected(self.agenda, s, 2, "async", None, k2, r1)    # revision of another check-in
        self.assertRejected(self.agenda, s, 2, "async", None, k1, r1)    # same update twice in a session
        self.assertRejected(self.agenda, s, 2, "async", None, k2, None)  # async needs its pinned revision
        self.assertRejected(self.agenda, s, 2, "live", None)              # live needs a topic
        self.assertRejected(self.agenda, s, 2, "live", "  ")
        self.assertRejected(self.agenda, s, 2, "carried", "Carry")         # carried needs a follow-up
        self.assertRejected(self.agenda, s, 2, "live", "x", status="done")
        self.assertRejected(self.agenda, s, 2, "live", "x", timebox_minutes=0)
        self.agenda(s, 2, "live", "Blocker on BuildOne", early=True, timebox_minutes=10)

        def duplicate_position_checked_now():
            # position uniqueness is deferred (so a reorder can swap positions); a commit checks it
            self.run_sql("SET CONSTRAINTS uq_agenda_item_position IMMEDIATE")
            self.agenda(s, 2, "live", "Same position")
        self.assertRejected(duplicate_position_checked_now)

    def test_agenda_reorder_in_one_transaction(self):
        s = self.session()
        a, b = self.agenda(s, 1, topic="First"), self.agenda(s, 2, topic="Early speaker")
        self.run_sql("UPDATE agenda_item SET position = CASE id WHEN :a THEN 2 ELSE 1 END WHERE id IN (:a,:b)",
                     a=a, b=b)                                            # positions swap (deferred unique)
        order = self.connection.execute(text("SELECT topic FROM agenda_item WHERE session_id=:s ORDER BY position"),
                                        {"s": s}).scalars().all()
        self.assertEqual(order, ["Early speaker", "First"])

    def test_followups_and_carry_forward_without_duplicates(self):
        s1 = self.session()
        item = self.agenda(s1, 1, topic="Flaky test")
        f = self.followup(s1, item)
        s2 = self.session(start="2027-01-04 04:30:00+00")
        self.assertRejected(self.followup, s2, item)                      # agenda item of another session
        self.assertRejected(self.followup, s1, state="done")              # closed state needs closed_at
        self.followup(s1, state="done", closed=True)
        self.agenda(s2, 1, "carried", "Carry: pair on the flaky test", followup=f)
        self.assertRejected(self.agenda, s2, 2, "carried", "Carried again", followup=f)   # no duplicate commitment
        s3 = self.session(start="2027-01-11 04:30:00+00")
        self.agenda(s3, 1, "carried", "Still open", followup=f)           # a later session may carry it again

    def test_recaps_are_append_only_with_linear_corrections(self):
        s, other = self.session(), self.session(start="2027-01-04 04:30:00+00")
        r1 = self.recap(s)
        self.assertRejected(self.recap, s, 2)                             # correction needs predecessor
        self.assertRejected(self.recap, s, 2, r1)                         # ...and a reason
        self.assertRejected(self.recap, s, 1, None, None)                 # duplicate version
        self.assertRejected(self.recap, other, 2, r1, "Wrong session")    # predecessor of another session
        self.assertRejected(self.recap, s, content="   ")
        r2 = self.recap(s, 2, r1, "Owner corrected")
        self.assertRejected(self.recap, s, 3, r1, "Second branch")         # single linear chain
        self.recap(s, 3, r2, "Typo")
        for sql in ("UPDATE recap_revision SET content='changed' WHERE id=:r", "DELETE FROM recap_revision WHERE id=:r"):
            self.assertRejected(self.run_sql, sql, r=r1)

    def test_addenda_are_separate_and_append_only(self):
        s, other = self.session(), self.session(start="2027-01-04 04:30:00+00")
        r = self.recap(s)
        a = self.addendum(s, r)
        self.assertRejected(self.addendum, other, r)                       # recap of another session
        self.assertRejected(self.addendum, s, r, "  ")
        self.assertRejected(self.addendum, s, r, scope="public")
        for sql in ("UPDATE session_addendum SET content='x' WHERE id=:a", "DELETE FROM session_addendum WHERE id=:a"):
            self.assertRejected(self.run_sql, sql, a=a)

    def test_no_attendance_is_stored(self):
        columns = self.connection.execute(text(
            "SELECT column_name FROM information_schema.columns WHERE table_name IN "
            "('session','agenda_item','followup_item','recap_revision','session_addendum')")).scalars().all()
        self.assertFalse([c for c in columns if any(w in c for w in ("attend", "present", "absent", "score"))])


if __name__ == "__main__":
    unittest.main()
