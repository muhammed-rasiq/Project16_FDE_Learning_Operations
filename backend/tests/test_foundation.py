"""Run against a migrated local-synthetic PostgreSQL database."""
import os
import unittest
from unittest.mock import patch

from sqlalchemy import text

from app.db import engine
from app.main import ready, summary
from app.schema import expected_revision
from app.seed import seed
from app.settings import Settings
from app.worker import tick


class SettingsTest(unittest.TestCase):
    def test_live_mode_or_remote_host_denied(self):
        for change in ({"FDE_MODE": "production"}, {"PGHOST": "example.invalid"}):
            with self.subTest(change=change), patch.dict(os.environ, change):
                with self.assertRaises(ValueError):
                    Settings.from_environment()

    def test_missing_credentials_denied(self):
        with patch.dict(os.environ, {"PGPASSWORD": ""}):
            with self.assertRaisesRegex(ValueError, "PGPASSWORD is required"):
                Settings.from_environment()


class FoundationTest(unittest.TestCase):
    def test_migration_and_seed_replay(self):
        self.assertEqual(ready()["schema_revision"], expected_revision())
        seed()
        seed()
        self.assertEqual([s["id"] for s in summary()["samples"]], ["brief", "help", "practice"])

    def test_duplicate_probe_attempt_preserves_completion(self):
        seed()
        tick()
        with engine.connect() as c:
            before = c.execute(text("SELECT completed_at FROM probe_job")).scalar_one()
        tick()
        seed()
        data = summary()
        self.assertEqual(data["probe"]["state"], "succeeded")
        self.assertEqual(data["worker"]["state"], "active")
        with engine.connect() as c:
            self.assertEqual(c.execute(text("SELECT completed_at FROM probe_job")).scalar_one(), before)
