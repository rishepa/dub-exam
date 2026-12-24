"""Приёмочный тест полного прогона демо.

Проверяет сюжеты из SPEC.md на сгенерированном датасете. Запускать:
  python3 -m unittest tests.test_end_to_end -v
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import sqlite3
import tempfile
import unittest

from accessminer import analytics
from accessminer.generator import dataset_hash, generate
from accessminer.ingest import ingest, quality_report

SEED = 20261204


class EndToEndTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="accessminer_")
        cls.data_dir = os.path.join(cls.tmp, "data")
        cls.db_path = os.path.join(cls.tmp, "demo.db")
        cls.gen = generate(cls.data_dir, seed=SEED, num_users=2500)
        ingest(cls.data_dir, cls.db_path)

    def q(self, sql, params=()):
        conn = sqlite3.connect(self.db_path)
        try:
            rows = list(conn.execute(sql, params))
        finally:
            conn.close()
        return rows

    def test_scale(self):
        self.assertEqual(self.gen["num_users"], 2500)
        self.assertEqual(self.gen["num_systems"], 12)
        self.assertGreaterEqual(self.gen["num_assignments"], 10000)
        self.assertEqual(self.gen["num_roles"], 2800)

    def test_unique_user_names(self):
        with open(os.path.join(self.data_dir, "users.csv"), encoding="utf-8") as fh:
            next(fh)
            names = [line.split(",")[1] for line in fh if line.strip()]
        self.assertEqual(len(names), len(set(names)))

    def test_negative_users_rejected(self):
        with self.assertRaises(ValueError):
            generate(os.path.join(self.tmp, "neg"), seed=SEED, num_users=-5)

    def test_determinism(self):
        d2 = os.path.join(self.tmp, "data2")
        generate(d2, seed=SEED, num_users=2500)
        self.assertEqual(dataset_hash(self.data_dir), dataset_hash(d2))

    def test_dataset_hash_json_input(self):
        json_dir = os.path.join(self.tmp, "json-data")
        os.makedirs(json_dir)
        for name in os.listdir(self.data_dir):
            if not name.endswith(".csv"):
                continue
            with open(
                os.path.join(self.data_dir, name), newline="", encoding="utf-8"
            ) as fh:
                rows = list(csv.DictReader(fh))
            with open(
                os.path.join(json_dir, name[:-4] + ".json"), "w", encoding="utf-8"
            ) as fh:
                json.dump(rows, fh, ensure_ascii=False)
        hashed = dataset_hash(json_dir)
        self.assertNotEqual(hashed, hashlib.sha256(b"").hexdigest())
        self.assertEqual(hashed, dataset_hash(json_dir))

    def test_dead_access_rate(self):
        r = analytics.dead_access_rate(self.db_path)
        self.assertGreaterEqual(r["total"], 1)
        # ~40%, допуск для честного шума
        self.assertGreaterEqual(r["rate"], 0.30)
        self.assertLessEqual(r["rate"], 0.50)

    def test_outlier(self):
        # Отдел Бухгалтерия: 31 человек по 12 прав, 2 по 13, один 31
        rows = self.q(
            """
            SELECT u.id, COUNT(DISTINCT x.entitlement_id) AS rights
            FROM users u
            JOIN accounts a ON a.user_id = u.id
            JOIN assignments x ON x.account_id = a.id
            WHERE u.department = 'Бухгалтерия'
            GROUP BY u.id
            """
        )
        rights = sorted(r[1] for r in rows)
        self.assertEqual(len(rows), 34)
        self.assertEqual(rights.count(12), 31)
        self.assertEqual(rights.count(13), 2)
        self.assertEqual(rights.count(31), 1)

    def test_sod_violations(self):
        violations = analytics.sod_violations(self.db_path)
        self.assertGreaterEqual(len(violations), 3)

    def test_role_tmp(self):
        n = self.q("SELECT COUNT(*) FROM roles WHERE name='ROLE_TMP_2_OLD'")[0][0]
        self.assertEqual(n, 1)

    def test_terminated_active_accounts(self):
        n = self.q(
            """
            SELECT COUNT(*) FROM accounts a
            JOIN users u ON u.id = a.user_id
            WHERE a.status='active' AND u.status='terminated'
            """
        )[0][0]
        self.assertGreaterEqual(n, 8)
        self.assertLessEqual(n, 15)

    def test_twin_roles(self):
        # 8 близнецов у базовой роли
        n = self.q("SELECT COUNT(*) FROM roles WHERE name LIKE 'ROLE_%_BASE_%'")[0][0]
        self.assertGreaterEqual(n, 8)

    def test_summary_numbers(self):
        s = analytics.summary_numbers(self.db_path)
        for key in ("num_employees", "num_systems", "num_roles", "num_assignments", "dead_access_rate"):
            self.assertIn(key, s)

    def test_quality_report(self):
        conn = sqlite3.connect(self.db_path)
        try:
            checks = quality_report(conn)
        finally:
            conn.close()
        self.assertTrue(isinstance(checks, list))
        self.assertTrue(all("check" in c for c in checks))

    def test_department_profiles(self):
        profiles = analytics.department_profiles(self.db_path)
        self.assertEqual(sum(p["headcount"] for p in profiles), 2500)
        accounting = next(p for p in profiles if p["department"] == "Бухгалтерия")
        self.assertEqual(accounting["headcount"], 34)
        self.assertTrue(accounting["titles"])
        self.assertTrue(accounting["branches"])
        self.assertTrue(any(p["managers"] for p in profiles))
        self.assertTrue(any(p["sod_conflicts"] for p in profiles))
        self.assertTrue(any(p["peer_outliers"] for p in profiles))
        self.assertGreaterEqual(profiles[0]["dead_rate"], profiles[-1]["dead_rate"])


if __name__ == "__main__":
    unittest.main()
