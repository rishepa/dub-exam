"""Тесты профилей датасета: clean, dead и sod.

Проверяют, что сценарии действительно различаются сюжетами, а не только seed.
"""

from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest

from accessminer import analytics
from accessminer.generator import SCENARIOS, dataset_hash, generate
from accessminer.ingest import ingest

SEED = 20261204


class ScenarioTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.mkdtemp(prefix="accessminer_scenario_")
        cls.gen: dict[str, dict] = {}
        cls.data: dict[str, str] = {}
        cls.db: dict[str, str] = {}
        for name in ("clean", "dead", "sod"):
            data_dir = os.path.join(cls.tmp, name)
            db_path = os.path.join(cls.tmp, f"{name}.db")
            cls.data[name] = data_dir
            cls.db[name] = db_path
            cls.gen[name] = generate(data_dir, seed=SEED, scenario=name)
            ingest(data_dir, db_path)

    def query(self, scenario: str, sql: str) -> int:
        conn = sqlite3.connect(self.db[scenario])
        try:
            return int(conn.execute(sql).fetchone()[0])
        finally:
            conn.close()

    def test_profile_defaults(self) -> None:
        expected = {"clean": (120, 25), "dead": (300, 1500), "sod": (200, 800)}
        for name, (users, roles) in expected.items():
            with self.subTest(scenario=name):
                self.assertEqual(self.gen[name]["scenario"], name)
                self.assertEqual(self.gen[name]["num_users"], users)
                self.assertEqual(self.gen[name]["num_roles"], roles)
                self.assertIn(SCENARIOS[name]["label"], self.gen[name]["scenario_label"])

    def test_scenarios_exist(self) -> None:
        self.assertEqual(set(SCENARIOS), {"demo", "clean", "dead", "sod"})
        for name in ("clean", "dead", "sod"):
            with self.subTest(scenario=name):
                self.assertTrue(os.path.exists(os.path.join(self.data[name], "assignments.csv")))

    def test_clean_has_no_findings(self) -> None:
        self.assertEqual(self.query("clean", "SELECT COUNT(*) FROM users WHERE status='terminated'"), 0)
        self.assertEqual(
            self.query(
                "clean",
                "SELECT COUNT(*) FROM accounts a JOIN users u ON u.id=a.user_id "
                "WHERE a.status='active' AND u.status='terminated'",
            ),
            0,
        )
        self.assertEqual(analytics.dead_access_rate(self.db["clean"])["rate"], 0.0)
        self.assertEqual(len(analytics.sod_violations(self.db["clean"])), 0)
        self.assertEqual(self.gen["clean"]["outlier"], None)

        peers = analytics.peer_group_deviations(self.db["clean"], top_n=None)
        self.assertFalse(any(item["is_outlier"] for item in peers))

        self.assertEqual(
            self.query(
                "clean",
                "SELECT COUNT(*) FROM exceptions WHERE owner_id IS NULL OR expires_at < '2027-01-01'",
            ),
            0,
        )

    def test_dead_is_dominated_by_unused_access(self) -> None:
        report = analytics.dead_access_rate(self.db["dead"])
        self.assertGreaterEqual(report["rate"], 0.80)
        self.assertLessEqual(report["rate"], 0.90)
        self.assertEqual(
            self.query("dead", "SELECT COUNT(*) FROM users WHERE status='terminated'"),
            80,
        )
        self.assertEqual(
            self.query(
                "dead",
                "SELECT COUNT(*) FROM accounts a JOIN users u ON u.id=a.user_id "
                "WHERE a.status='active' AND u.status='terminated'",
            ),
            25,
        )

    def test_sod_has_nine_violations(self) -> None:
        violations = analytics.sod_violations(self.db["sod"])
        self.assertEqual(len(violations), 9)
        self.assertEqual(
            len({(item["entitlement_a"], item["entitlement_b"]) for item in violations}),
            3,
        )
        self.assertEqual(self.gen["sod"]["outlier"]["rights"], 41)
        self.assertGreaterEqual(analytics.dead_access_rate(self.db["sod"])["rate"], 0.20)
        self.assertLessEqual(analytics.dead_access_rate(self.db["sod"])["rate"], 0.30)

    def test_determinism_and_difference(self) -> None:
        hashes = {name: dataset_hash(path) for name, path in self.data.items()}
        self.assertEqual(len(set(hashes.values())), 3)

        repeat = os.path.join(self.tmp, "clean-repeat")
        generate(repeat, seed=SEED, scenario="clean")
        self.assertEqual(hashes["clean"], dataset_hash(repeat))

    def test_unknown_scenario_rejected(self) -> None:
        with self.assertRaises(ValueError):
            generate(os.path.join(self.tmp, "bad"), scenario="unknown")


if __name__ == "__main__":
    unittest.main()
