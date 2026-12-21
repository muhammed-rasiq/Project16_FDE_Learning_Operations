"""P01 schema guarantees, run against a migrated local-synthetic PostgreSQL database.

Each test works inside a transaction that is rolled back, so the shared database
is left unchanged. Constraint violations run inside savepoints.
"""
import logging
import unittest
import uuid

from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.db import engine
from app.models import Base
from app.schema import ALEMBIC_INI, expected_revision

logging.getLogger("alembic").setLevel(logging.WARNING)  # silence autogenerate comparison logging


class SchemaScenario:
    """Minimal S1-shaped data: two orgs sharing external key OPS-1."""

    def __init__(self, connection):
        self.c = connection
        self.alpha = self._org("alpha")
        self.beta = self._org("beta")
        self.l1 = self._principal("l1")
        self.l2 = self._principal("l2")
        self.member(self.alpha, self.l1)
        self.member(self.beta, self.l2)
        self.c1 = self._row("INSERT INTO circle(org_id,key,name,timezone) VALUES (:o,'c1','C1','Asia/Kolkata')",
                            o=self.alpha)
        self.c_beta = self._row("INSERT INTO circle(org_id,key,name,timezone) VALUES (:o,'c1','Beta C1','UTC')",
                                o=self.beta)
        self.p_alpha = self.project(self.alpha, "OPS-1")
        self.p_beta = self.project(self.beta, "OPS-1")

    def _row(self, sql, **params):
        return self.c.execute(text(sql + " RETURNING id"), params).scalar_one()

    def _org(self, name):
        return self._row("INSERT INTO organization(key,name) VALUES (:k,:n)",
                         k=f"t-{name}-{uuid.uuid4().hex[:8]}", n=name)

    def _principal(self, name):
        return self._row("INSERT INTO principal(issuer,subject,display_name) VALUES ('test',:s,:n)",
                         s=f"{name}-{uuid.uuid4().hex}", n=name)

    def member(self, org, principal):
        return self._row("INSERT INTO membership(org_id,principal_id,status) VALUES (:o,:p,'active')",
                         o=org, p=principal)

    def project(self, org, key):
        return self._row("INSERT INTO project_ref(org_id,source_kind,external_key,title) "
                         "VALUES (:o,'synthetic',:k,'Build')", o=org, k=key)


class P01SchemaTest(unittest.TestCase):
    def setUp(self):
        self.connection = engine.connect()
        self.transaction = self.connection.begin()
        self.s = SchemaScenario(self.connection)

    def tearDown(self):
        self.transaction.rollback()
        self.connection.close()

    def assertRejected(self, sql, **params):
        savepoint = self.connection.begin_nested()
        with self.assertRaises(IntegrityError):
            self.connection.execute(text(sql), params)
        savepoint.rollback()

    def test_database_is_at_expected_head(self):
        revision = self.connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        self.assertEqual(revision, expected_revision())
        # P01's migration must stay in the applied history as later phases add revisions.
        scripts = ScriptDirectory.from_config(Config(str(ALEMBIC_INI)))
        history = {script.revision for script in scripts.walk_revisions()}
        self.assertIn("0002_p01_org_scope", history)

    def test_models_match_migrated_schema(self):
        diff = compare_metadata(MigrationContext.configure(self.connection), Base.metadata)
        p00_tables = {"foundation_sample", "probe_job", "worker_heartbeat"}
        relevant = [d for d in diff if not (d[0] == "remove_table" and d[1].name in p00_tables)]
        self.assertEqual(relevant, [])

    def test_colliding_external_keys_are_separate_per_org(self):
        self.assertNotEqual(self.s.p_alpha, self.s.p_beta)
        self.assertRejected("INSERT INTO project_ref(org_id,source_kind,external_key,title) "
                            "VALUES (:o,'synthetic','OPS-1','Dup')", o=self.s.alpha)

    def test_cross_org_circle_membership_rejected(self):
        # l1 is a member of Alpha only; Beta's circle must not accept them, under either org id.
        self.assertRejected("INSERT INTO circle_member(org_id,circle_id,principal_id) VALUES (:o,:c,:p)",
                            o=self.s.alpha, c=self.s.c_beta, p=self.s.l1)
        self.assertRejected("INSERT INTO circle_member(org_id,circle_id,principal_id) VALUES (:o,:c,:p)",
                            o=self.s.beta, c=self.s.c_beta, p=self.s.l1)

    def test_cross_org_project_grant_rejected(self):
        self.assertRejected("INSERT INTO project_grant(org_id,project_ref_id,principal_id) VALUES (:o,:r,:p)",
                            o=self.s.alpha, r=self.s.p_beta, p=self.s.l1)

    def test_role_grant_scope_must_match_its_object(self):
        grant = ("INSERT INTO role_grant(org_id,principal_id,role,scope_type,scope_id,circle_id) "
                 "VALUES (:o,:p,:r,'circle',:s,:c)")
        self.assertRejected(grant, o=self.s.alpha, p=self.s.l1, r="facilitator", s=self.s.c_beta, c=self.s.c_beta)
        self.assertRejected(grant, o=self.s.alpha, p=self.s.l1, r="facilitator", s=uuid.uuid4(), c=self.s.c1)
        self.assertRejected(grant, o=self.s.alpha, p=self.s.l1, r="org_admin", s=self.s.c1, c=self.s.c1)
        self.assertRejected("INSERT INTO role_grant(org_id,principal_id,role,scope_type,scope_id) "
                            "VALUES (:o,:p,'org_admin','organization',:s)",
                            o=self.s.alpha, p=self.s.l1, s=self.s.beta)

    def test_one_active_role_per_scope_with_history(self):
        grant = ("INSERT INTO role_grant(org_id,principal_id,role,scope_type,scope_id,circle_id) "
                 "VALUES (:o,:p,'facilitator','circle',:c,:c) RETURNING id")
        first = self.connection.execute(text(grant), {"o": self.s.alpha, "p": self.s.l1, "c": self.s.c1}).scalar_one()
        self.assertRejected(grant, o=self.s.alpha, p=self.s.l1, c=self.s.c1)
        self.connection.execute(text("UPDATE role_grant SET valid_until=now() WHERE id=:id"), {"id": first})
        self.connection.execute(text(grant), {"o": self.s.alpha, "p": self.s.l1, "c": self.s.c1})
        count = self.connection.execute(text("SELECT count(*) FROM role_grant WHERE circle_id=:c"),
                                        {"c": self.s.c1}).scalar_one()
        self.assertEqual(count, 2)

    def test_one_active_circle_membership_per_person(self):
        join = "INSERT INTO circle_member(org_id,circle_id,principal_id) VALUES (:o,:c,:p) RETURNING id"
        first = self.connection.execute(text(join), {"o": self.s.alpha, "c": self.s.c1, "p": self.s.l1}).scalar_one()
        self.assertRejected(join, o=self.s.alpha, c=self.s.c1, p=self.s.l1)
        self.connection.execute(text("UPDATE circle_member SET left_at=now() WHERE id=:id"), {"id": first})
        self.connection.execute(text(join), {"o": self.s.alpha, "c": self.s.c1, "p": self.s.l1})

    def test_invalid_enumerations_rejected(self):
        self.assertRejected("UPDATE membership SET status='owner' WHERE org_id=:o", o=self.s.alpha)
        self.assertRejected("UPDATE project_ref SET classification='public' WHERE id=:r", r=self.s.p_alpha)
        self.assertRejected("INSERT INTO organization(key,name) VALUES ('Bad Key','x')")


if __name__ == "__main__":
    unittest.main()
