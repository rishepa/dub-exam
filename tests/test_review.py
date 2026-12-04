"""Тесты кампании подтверждения доступов."""

from __future__ import annotations

import os
import tempfile
import unittest

from accessminer import miner, review
from accessminer.generator import generate
from accessminer.ingest import ingest

SEED = 20261204


class ReviewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="accessminer_review_")
        cls.csv_dir = os.path.join(cls.tmp, "data")
        cls.db_path = os.path.join(cls.tmp, "demo.db")
        generate(cls.csv_dir, seed=SEED, num_users=2500)
        ingest(cls.csv_dir, cls.db_path)
        cls.roles_model = miner.mine_roles(cls.db_path)
        cls.campaign = review.build_campaign(cls.db_path, cls.roles_model)

    def test_summary(self):
        s = self.campaign["summary"]
        self.assertIn("to_revoke", s)
        self.assertIn("to_confirm", s)
        self.assertIn("sod_conflicts", s)
        self.assertGreaterEqual(s["sod_conflicts"], 3)
        self.assertEqual(
            s["total_items"],
            s["to_revoke"] + s["to_confirm"] + s["sod_conflicts"],
        )

    def test_revoke_top_only_dead(self):
        items = self.campaign["revoke_top"]
        self.assertTrue(items)
        self.assertTrue(all(i.get("status") == "dead" for i in items))

    def test_confirm_top_shape(self):
        for item in self.campaign["confirm_top"]:
            self.assertIn("user_name", item)
            self.assertIn("entitlement", item)
            self.assertIn("owner", item)

    def test_determinism(self):
        again = review.build_campaign(self.db_path, self.roles_model)
        self.assertEqual(self.campaign["summary"], again["summary"])


if __name__ == "__main__":
    unittest.main()
