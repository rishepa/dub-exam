"""Тесты кампании подтверждения доступов."""

from __future__ import annotations

import os
import tempfile
import unittest

from accessminer import db, miner, review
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

    def test_confirm_top_has_term(self):
        # Если в exceptions нет даты, срок всё равно должен быть заполнен.
        self.assertTrue(self.campaign["confirm_top"])
        for item in self.campaign["confirm_top"]:
            self.assertTrue(item.get("expires_at"))

    def test_determinism(self):
        again = review.build_campaign(self.db_path, self.roles_model)
        self.assertEqual(self.campaign["summary"], again["summary"])

    def test_expired_exception_is_marked(self):
        tmp = tempfile.mkdtemp(prefix="accessminer_review_exp_")
        db_path = os.path.join(tmp, "t.db")
        conn = db.create_database(db_path)
        conn.execute("INSERT INTO systems (id,name,kind) VALUES (1,'S','x')")
        conn.execute(
            "INSERT INTO users VALUES (1,'Иванов И.','ИТ','Инженер','Москва',NULL,'active','2020-01-01')"
        )
        conn.execute("INSERT INTO accounts VALUES (1,1,1,'ivanov_1','active')")
        conn.execute("INSERT INTO entitlements VALUES (1,1,'E1','Право 1','permission','high')")
        conn.execute("INSERT INTO assignments VALUES (1,1,1,'2026-01-01','direct')")
        conn.execute("INSERT INTO exceptions VALUES (1,1,1,1,'причина','2026-01-01')")
        conn.commit()
        conn.close()

        campaign = review.build_campaign(
            db_path, {"exceptions": [[1, 1]]}, as_of="2026-12-06"
        )
        item = campaign["confirm_top"][0]
        self.assertTrue(item["expired"])
        self.assertLess(item["expires_in_days"], 0)
        self.assertEqual(item["expires_at"], "2026-01-01")


if __name__ == "__main__":
    unittest.main()
