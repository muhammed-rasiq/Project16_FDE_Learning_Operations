"""S2-P03 fixture: loads on top of S2, is repeatable, and adds only the P03 people, grants and circle.

Runs inside a transaction that is rolled back, so the shared test database keeps the plain S1/S2 facts
that the P01 and P02 fixture tests read."""
import unittest

from sqlalchemy import text

from app.db import engine
from app.fixtures import load_s2_p03


class S2P03FixtureTest(unittest.TestCase):
    def test_loads_repeatably_and_adds_the_p03_world(self):
        with engine.connect() as connection:
            outer = connection.begin()
            try:
                load_s2_p03(connection)
                again = load_s2_p03(connection)
                self.assertEqual(sum(again.values()), 0, again)
                zone = connection.execute(text(
                    "SELECT c.timezone FROM circle c JOIN organization o ON o.id = c.org_id "
                    "WHERE o.key = 'alpha' AND c.key = 'c3'")).scalar_one()
                self.assertEqual(zone, "Europe/London")
                roles = connection.execute(text("""
                    SELECT p.subject, g.role, c.key FROM role_grant g JOIN principal p ON p.id = g.principal_id
                    JOIN circle c ON c.id = g.circle_id JOIN organization o ON o.id = g.org_id
                    WHERE o.key = 'alpha' AND g.valid_until IS NULL ORDER BY 1, 2, 3""")).all()
                self.assertTrue({("f1", "facilitator", "c1"), ("f2", "facilitator", "c1"), ("m1", "mentor", "c1"),
                                 ("f1", "facilitator", "c3")} <= {tuple(r) for r in roles})
                f2_grants = connection.execute(text(
                    "SELECT count(*) FROM project_grant g JOIN principal p ON p.id = g.principal_id "
                    "WHERE p.subject = 'f2'")).scalar_one()
                self.assertEqual(f2_grants, 0)              # the facilitator with fewer grants
            finally:
                outer.rollback()
