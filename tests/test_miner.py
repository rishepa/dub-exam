"""Тесты role mining и метрик модели ролей."""

from __future__ import annotations

import os
import tempfile
import unittest

from accessminer import metrics, miner
from accessminer.generator import generate
from accessminer.ingest import ingest

SEED = 20261204


class MinerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="accessminer_miner_")
        cls.csv_dir = os.path.join(cls.tmp, "data")
        cls.db_path = os.path.join(cls.tmp, "demo.db")
        generate(cls.csv_dir, seed=SEED, num_users=2500)
        ingest(cls.csv_dir, cls.db_path)
        cls.mined = miner.mine_roles(cls.db_path)

    def test_effective_access(self):
        ea = miner.effective_access(self.db_path)
        self.assertTrue(ea)
        for uid, items in ea.items():
            self.assertIsInstance(uid, int)
            self.assertIsInstance(items, frozenset)
            self.assertTrue(items)

    def test_apriori_known(self):
        tx = {
            1: frozenset({1, 2, 3}),
            2: frozenset({1, 2, 3}),
            3: frozenset({1, 2, 4}),
            4: frozenset({1, 2, 5}),
        }
        freq = miner.apriori(tx, min_support=2)
        pairs = {frozenset(f["items"]) for f in freq}
        self.assertIn(frozenset({1, 2}), pairs)  # поддержка 4
        self.assertIn(frozenset({1, 2, 3}), pairs)  # поддержка 2

    def test_metrics_keys(self):
        m = self.mined["metrics"]
        for key in (
            "coverage", "excess", "role_count", "exception_count",
            "mdl_score", "dead_access_rate", "total_pairs", "covered_pairs",
        ):
            self.assertIn(key, m)
        self.assertGreaterEqual(m["coverage"], 0.0)
        self.assertLessEqual(m["coverage"], 1.0)
        self.assertGreaterEqual(m["excess"], 0.0)
        self.assertLessEqual(m["excess"], 1.0)

    def test_role_count_far_below_legacy(self):
        # 2800 легаси-ролей -> сотни, не тысячи
        self.assertLess(self.mined["metrics"]["role_count"], 500)

    def test_determinism(self):
        again = miner.mine_roles(self.db_path)
        self.assertEqual(self.mined["metrics"], again["metrics"])
        self.assertEqual(self.mined["exceptions"], again["exceptions"])

    def test_metrics_module_roundtrip(self):
        roles = self.mined["roles"]
        exc = self.mined["exceptions"]
        m = metrics.role_model_metrics(self.db_path, roles, exc)
        self.assertEqual(m, self.mined["metrics"])

    def test_hierarchy_present(self):
        self.assertIn("hierarchy", self.mined)
        for key in ("edges", "roots", "redundant_roles", "parents"):
            self.assertIn(key, self.mined["hierarchy"])

    def test_role_hierarchy(self):
        roles = [
            {"items": [1, 2, 3], "users": [1, 2, 3]},
            {"items": [1, 2], "users": [1, 2]},
            {"items": [1, 2], "users": [1, 2, 4]},
        ]
        hierarchy = miner.role_hierarchy(roles)
        self.assertEqual(hierarchy["roots"], 1)
        self.assertEqual(hierarchy["edges"], 2)
        self.assertEqual(hierarchy["redundant_roles"], 1)
        self.assertEqual(hierarchy["redundant_indexes"], [1])
        self.assertEqual(hierarchy["parents"], [None, 0, 0])


if __name__ == "__main__":
    unittest.main()
