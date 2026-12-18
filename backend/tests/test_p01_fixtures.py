"""S1 fixture: repeatable load and the scenario facts it promises, checked through the real API."""
import logging
import unittest

from app.db import engine
from app.fixtures import load_s1
from tests.support import Client

logging.getLogger("operations").setLevel(logging.WARNING)


class S1FixtureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with engine.begin() as connection:
            load_s1(connection)  # first load, or no-op if already present

    def test_second_load_creates_nothing(self):
        with engine.begin() as connection:
            created = load_s1(connection)
        self.assertEqual(sum(created.values()), 0, created)

    def refs(self, subject, org):
        client = Client()
        self.assertEqual(client.sign_in(subject, org)[0], 200, subject)
        return client, {f"{r['external_key']}:{r['title']}" for r in
                        client.request("GET", "/api/v1/project-references")[1]["items"]}

    def test_dual_scope_facts(self):
        _, l1 = self.refs("l1", "alpha")
        _, l2 = self.refs("l2", "alpha")
        _, l3 = self.refs("l3", "alpha")
        _, bl1 = self.refs("bl1", "beta")
        self.assertEqual(l1, {"OPS-1:BuildOne"})
        self.assertEqual(l2, {"OPS-2:BuildTwo"})
        self.assertEqual(l3, {"OPS-1:BuildOne"})          # in C1 and C2, still BuildOne only
        self.assertEqual(bl1, {"OPS-1:Beta Operations"})  # same external key, different org

    def test_admin_has_no_coaching_rights(self):
        client, _ = self.refs("a1", "alpha")
        caps = client.request("GET", "/api/v1/session/capabilities")[1]
        self.assertEqual([r["role"] for r in caps["roles"]], ["org_admin"])
        self.assertFalse([c for c in caps["capabilities"] if "coach" in c])


if __name__ == "__main__":
    unittest.main()
