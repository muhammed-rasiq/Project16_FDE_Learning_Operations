"""P02 schema guarantees for check-ins, immutable revisions and scoped evidence references.

Runs against the migrated local-synthetic database inside a rolled-back transaction,
like the P01 schema tests. Constraint violations run inside savepoints.
"""
import unittest

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.db import engine
from app.schema import ALEMBIC_INI, expected_revision
from tests.support import DataFactory
from tests.test_p01_schema import SchemaScenario

DAY = "2026-12-21"


class P02SchemaTest(unittest.TestCase):
    def setUp(self):
        self.connection = engine.connect()
        self.transaction = self.connection.begin()
        self.s = SchemaScenario(self.connection)

    def tearDown(self):
        self.transaction.rollback()
        self.connection.close()

    # ---- helpers -------------------------------------------------------------
    def row(self, sql, **params):
        return self.connection.execute(text(sql + " RETURNING id"), params).scalar_one()

    def checkin(self, org=None, circle=None, author=None, project=None, day=DAY, status="draft"):
        return self.row("INSERT INTO checkin(org_id,circle_id,project_ref_id,author_principal_id,window_key,status) "
                        "VALUES (:o,:c,:p,:a,:d,:s)",
                        o=org or self.s.alpha, c=circle or self.s.c1, p=project, a=author or self.s.l1,
                        d=day, s=status)

    def revision(self, checkin, number=1, previous=None, summary="Shared a learning", org=None,
                 detail=None, intent=None, visibility="circle"):
        return self.row("INSERT INTO checkin_revision(org_id,checkin_id,previous_revision_id,revision_number,"
                        "summary,detail,intent,visibility,submitted_at) "
                        "VALUES (:o,:k,:prev,:n,:s,:d,:i,:v,now())",
                        o=org or self.s.alpha, k=checkin, prev=previous, n=number, s=summary, d=detail,
                        i=intent, v=visibility)

    def evidence(self, revision, link, org=None, classification="restricted"):
        return self.row("INSERT INTO scoped_evidence_ref(org_id,revision_id,opaque_reference,classification) "
                        "VALUES (:o,:r,:l,:c)", o=org or self.s.alpha, r=revision, l=link, c=classification)

    def assertRejected(self, fn, *args, **kwargs):
        savepoint = self.connection.begin_nested()
        with self.assertRaises(IntegrityError):
            fn(*args, **kwargs)
        savepoint.rollback()

    def execute(self, sql, **params):
        self.connection.execute(text(sql), params)

    # ---- tests ---------------------------------------------------------------
    def test_database_is_at_p02_head(self):
        revision = self.connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        self.assertEqual(revision, expected_revision())
        # P02's migration must stay in the applied history as later phases add revisions.
        scripts = ScriptDirectory.from_config(Config(str(ALEMBIC_INI)))
        self.assertIn("0003_p02_checkins", {script.revision for script in scripts.walk_revisions()})

    def test_checkin_with_linear_revision_chain(self):
        k = self.checkin(project=self.s.p_alpha)
        r1 = self.revision(k, intent=None)  # unlabelled is valid
        r2 = self.revision(k, 2, r1, summary="Corrected wording", intent="learning")
        self.execute("UPDATE checkin SET latest_revision_id=:r, status='corrected', version=version+1 WHERE id=:k",
                     r=r2, k=k)
        latest = self.connection.execute(text("SELECT latest_revision_id FROM checkin WHERE id=:k"),
                                         {"k": k}).scalar_one()
        self.assertEqual(latest, r2)

    def test_revision_chain_rules(self):
        k = self.checkin()
        r1 = self.revision(k)
        self.assertRejected(self.revision, k, 2, None)        # later revision must point at previous
        self.assertRejected(self.revision, k, 1, r1)          # first revision has no previous
        self.revision(k, 2, r1)
        self.assertRejected(self.revision, k, 3, r1)          # two edits from the same base: one wins
        self.assertRejected(self.revision, k, 2, None)        # duplicate revision number

    def test_content_validation(self):
        k = self.checkin()
        self.assertRejected(self.revision, k, summary="")
        self.assertRejected(self.revision, k, summary="   \t ")
        self.assertRejected(self.revision, k, summary="x" * 281)
        self.assertRejected(self.revision, k, detail="x" * 4001)
        self.assertRejected(self.revision, k, intent="status")
        self.assertRejected(self.revision, k, visibility="org")
        self.revision(k, summary="x" * 280, detail="x" * 4000, intent="help", visibility="private")

    def test_revisions_are_immutable(self):
        r = self.revision(self.checkin())
        self.assertRejected(self.execute, "UPDATE checkin_revision SET summary='changed' WHERE id=:r", r=r)
        self.assertRejected(self.execute, "UPDATE checkin_revision SET visibility='private' WHERE id=:r", r=r)
        self.assertRejected(self.execute, "DELETE FROM checkin_revision WHERE id=:r", r=r)

    def test_revision_links_stay_within_one_checkin(self):
        a, b = self.checkin(), self.checkin(project=self.s.p_alpha)
        ra, rb = self.revision(a), self.revision(b)
        self.assertRejected(self.revision, a, 2, rb)                       # previous from another check-in
        self.assertRejected(self.execute, "UPDATE checkin SET latest_revision_id=:r WHERE id=:k", r=rb, k=a)
        self.execute("UPDATE checkin SET latest_revision_id=:r WHERE id=:k", r=ra, k=a)
        self.revision(a, 2, ra)                                            # own chain is accepted

    def test_one_live_checkin_per_author_circle_project_window(self):
        self.checkin()
        self.assertRejected(self.checkin)                                  # same general window
        self.checkin(project=self.s.p_alpha)                               # project context is separate
        self.assertRejected(self.checkin, project=self.s.p_alpha)
        other = self.s.project(self.s.alpha, "OPS-2")
        self.checkin(project=other)                                        # different project
        self.checkin(day="2026-12-22")                                     # next window
        l3 = self.connection.execute(text("INSERT INTO principal(issuer,subject,display_name) "
                                          "VALUES ('test',gen_random_uuid()::text,'l3') RETURNING id")).scalar_one()
        self.s.member(self.s.alpha, l3)
        self.checkin(author=l3)                                            # different author

    def test_withdrawn_checkin_frees_window_and_needs_timestamp(self):
        k = self.checkin()
        self.assertRejected(self.execute, "UPDATE checkin SET status='withdrawn' WHERE id=:k", k=k)
        self.execute("UPDATE checkin SET status='withdrawn', withdrawn_at=now() WHERE id=:k", k=k)
        self.checkin()                                                     # window is free again
        self.assertRejected(self.checkin, status="archived")

    def test_cross_org_links_rejected(self):
        a, b = self.s.alpha, self.s.beta
        self.assertRejected(self.checkin, org=a, circle=self.s.c_beta)                 # other org's circle
        self.assertRejected(self.checkin, org=a, project=self.s.p_beta)                # other org's OPS-1
        self.assertRejected(self.checkin, org=a, author=self.s.l2)                     # not a member of alpha
        k_alpha = self.checkin()
        self.assertRejected(self.revision, k_alpha, org=b)                             # revision in other org
        k_beta = self.checkin(org=b, circle=self.s.c_beta, author=self.s.l2, project=self.s.p_beta)
        r_beta = self.revision(k_beta, org=b)
        self.assertRejected(self.execute, "UPDATE checkin SET latest_revision_id=:r WHERE id=:k",
                            r=r_beta, k=k_alpha)                                       # latest from other org
        r_alpha = self.revision(k_alpha)
        self.assertRejected(self.revision, k_alpha, 2, r_beta)                         # previous from other org
        self.assertRejected(self.evidence, r_beta, "https://git.example.test/b", org=a)
        self.evidence(r_alpha, "https://git.example.test/alpha/build-one/commit/abc123")

    def test_evidence_reference_validation_and_immutability(self):
        r = self.revision(self.checkin(project=self.s.p_alpha))
        for bad in ("http://git.example.test/repo",               # not https
                    "https://user:pw@git.example.test/repo",  # embedded credentials
                    "https://token@git.example.test/repo",
                    "https://git.example.test/a b",               # whitespace
                    "javascript:alert(1)",
                    "file:///etc/passwd",
                    "https://",
                    "https://git.example.test/" + "x" * 2048):
            self.assertRejected(self.evidence, r, bad)
        self.assertRejected(self.evidence, r, "https://git.example.test/repo", classification="public")
        e = self.evidence(r, "https://git.example.test/alpha/build-one/pull/7", classification="confidential")
        self.assertRejected(self.execute, "UPDATE scoped_evidence_ref SET opaque_reference='https://x.test' "
                                          "WHERE id=:e", e=e)
        self.assertRejected(self.execute, "DELETE FROM scoped_evidence_ref WHERE id=:e", e=e)

    def test_purge_requires_explicit_session_setting(self):
        k = self.checkin()
        r = self.revision(k)
        self.execute("SELECT set_config('fde.allow_purge', 'on', true)")
        self.execute("UPDATE checkin SET latest_revision_id=NULL WHERE id=:k", k=k)
        self.execute("DELETE FROM checkin_revision WHERE id=:r", r=r)
        self.execute("SELECT set_config('fde.allow_purge', 'off', true)")
        r2 = self.revision(k)
        self.assertRejected(self.execute, "DELETE FROM checkin_revision WHERE id=:r", r=r2)


class P02CleanupTest(unittest.TestCase):
    """Committed P02 rows (used by API tests) are removable only through explicit test cleanup."""

    def test_data_factory_purges_checkin_chains(self):
        data = DataFactory()
        try:
            org, _ = data.org("cleanup")
            person, _ = data.principal("author")
            data.member(org, person)
            circle = data.circle(org, "c1")
            project = data.project(org, "OPS-1", "Build")
            k = data.scalar("INSERT INTO checkin(org_id,circle_id,project_ref_id,author_principal_id,window_key) "
                            "VALUES (:o,:c,:p,:a,:d) RETURNING id", o=org, c=circle, p=project, a=person, d=DAY)
            r1 = data.scalar("INSERT INTO checkin_revision(org_id,checkin_id,revision_number,summary) "
                             "VALUES (:o,:k,1,'First') RETURNING id", o=org, k=k)
            r2 = data.scalar("INSERT INTO checkin_revision(org_id,checkin_id,previous_revision_id,revision_number,"
                             "summary) VALUES (:o,:k,:r,2,'Second') RETURNING id", o=org, k=k, r=r1)
            data.scalar("INSERT INTO scoped_evidence_ref(org_id,revision_id,opaque_reference) "
                        "VALUES (:o,:r,'https://git.example.test/build') RETURNING id", o=org, r=r2)
            data.run("UPDATE checkin SET latest_revision_id=:r WHERE id=:k", r=r2, k=k)
            with self.assertRaises(IntegrityError):
                data.run("DELETE FROM checkin_revision WHERE org_id=:o", o=org)
        finally:
            data.cleanup()
        with engine.connect() as connection:
            left = connection.execute(text("SELECT (SELECT count(*) FROM checkin WHERE org_id=:o) + "
                                           "(SELECT count(*) FROM checkin_revision WHERE org_id=:o) + "
                                           "(SELECT count(*) FROM organization WHERE id=:o)"), {"o": org}).scalar_one()
        self.assertEqual(left, 0)


if __name__ == "__main__":
    unittest.main()
