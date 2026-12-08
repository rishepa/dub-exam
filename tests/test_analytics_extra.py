"""Тесты расширенной аналитики: статусы использования, z-оценка, гигиена,
легаси-роли, риск-ранжирование и пустая база."""

from __future__ import annotations

import os
import tempfile
import unittest

from accessminer import analytics, db


class AnalyticsExtraTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="accessminer_extra_")
        self.db_path = os.path.join(self.tmp, "t.db")
        self.conn = db.create_database(self.db_path)
        self.addCleanup(self.conn.close)

    def seed_base(self, users: int = 1) -> None:
        c = self.conn
        c.execute("INSERT INTO systems (id,name,kind) VALUES (1,'Система','test')")
        for uid in range(1, users + 1):
            c.execute(
                "INSERT INTO users VALUES (?,?,?,?,?,?,?,?)",
                (uid, f"Сотрудник {uid}", "ИТ", "Инженер", "Москва", None, "active", "2020-01-01"),
            )
            c.execute(
                "INSERT INTO accounts VALUES (?,?,?,?,?)",
                (uid, 1, uid, f"user{uid}", "active"),
            )
        for eid in range(1, 11):
            c.execute(
                "INSERT INTO entitlements VALUES (?,?,?,?,?,?)",
                (eid, 1, f"E{eid}", f"Право {eid}", "permission", "high"),
            )
        c.commit()

    def assign(self, next_id: int, user_id: int, entitlement_id: int) -> int:
        self.conn.execute(
            "INSERT INTO assignments VALUES (?,?,?,?,?)",
            (next_id, user_id, entitlement_id, "2026-01-01", "direct"),
        )
        return next_id + 1

    def test_savings_rejects_non_finite_cost(self) -> None:
        for cost in (float("inf"), float("nan")):
            with self.assertRaises(ValueError):
                analytics.savings_estimate(self.db_path, cost)

    def test_usage_statuses(self) -> None:
        self.seed_base()
        next_id = 1
        for entitlement_id in (1, 2, 3):
            next_id = self.assign(next_id, 1, entitlement_id)
        self.conn.execute(
            "INSERT INTO usage_events VALUES (1,1,2,'2026-01-01',0,NULL)"
        )
        self.conn.execute(
            "INSERT INTO usage_events VALUES (2,1,3,'2026-01-01',5,'2026-01-01')"
        )
        self.conn.commit()

        by_name = {
            item["entitlement"]: item["status"]
            for item in analytics.usage_gap_report(self.db_path)
        }
        self.assertEqual(by_name["Право 1"], "dead")
        self.assertEqual(by_name["Право 2"], "dormant")
        self.assertEqual(by_name["Право 3"], "used")

        dead = analytics.dead_access_rate(self.db_path)
        self.assertEqual((dead["total"], dead["dead"]), (3, 1))
        savings = analytics.savings_estimate(self.db_path, 1000)
        self.assertEqual(savings["annual_savings"], 1000.0)

    def test_peer_z_score(self) -> None:
        self.seed_base(users=5)
        next_id = 1
        for uid in range(1, 5):
            for entitlement_id in (1, 2):
                next_id = self.assign(next_id, uid, entitlement_id)
        for entitlement_id in range(1, 11):
            next_id = self.assign(next_id, 5, entitlement_id)
        self.conn.commit()

        peers = {item["user_id"]: item for item in analytics.peer_group_deviations(self.db_path, top_n=None)}
        self.assertEqual(peers[5]["rights"], 10)
        self.assertEqual(peers[5]["group_size"], 5)
        self.assertGreaterEqual(peers[5]["z_score"], 2)
        self.assertTrue(peers[5]["is_outlier"])
        self.assertFalse(peers[1]["is_outlier"])

    def test_exception_hygiene(self) -> None:
        self.seed_base()
        self.conn.execute(
            "INSERT INTO exceptions VALUES (1,1,1,1,'причина','2026-01-01')"
        )
        self.conn.execute(
            "INSERT INTO exceptions VALUES (2,1,1,NULL,'причина','2030-01-01')"
        )
        self.conn.commit()

        hygiene = analytics.exception_hygiene(self.db_path, as_of="2026-12-06")
        self.assertEqual(hygiene["total"], 2)
        self.assertEqual(hygiene["expired"], 1)
        self.assertEqual(hygiene["without_owner"], 1)
        self.assertEqual(hygiene["on_unused"], 2)
        self.assertEqual(len(hygiene["expired_top"]), 1)

    def test_exception_hygiene_parses_russian_dates(self) -> None:
        self.seed_base()
        self.conn.execute("INSERT INTO exceptions VALUES (1,1,1,1,'x','31.12.2025')")
        self.conn.execute("INSERT INTO exceptions VALUES (2,1,1,1,'x','не дата')")
        self.conn.commit()

        hygiene = analytics.exception_hygiene(self.db_path, as_of="2026-12-06")
        self.assertEqual(hygiene["expired"], 1)
        self.assertEqual(hygiene["unparsed_expiry"], 1)

    def test_risk_ranking_keeps_namesakes(self) -> None:
        self.seed_base(users=2)
        self.conn.execute("UPDATE users SET name = 'Иванов И.'")
        next_id = self.assign(1, 1, 1)
        self.assign(next_id, 2, 1)
        self.conn.commit()

        risks = analytics.risk_ranking(self.db_path, top_n=None)
        self.assertEqual(len(risks), 2)
        self.assertEqual({item["user_id"] for item in risks}, {1, 2})

    def test_savings_rejects_negative_cost(self) -> None:
        with self.assertRaises(ValueError):
            analytics.savings_estimate(self.db_path, -1)

    def test_usage_trends(self) -> None:
        self.seed_base()
        next_id = 1
        for entitlement_id in range(1, 6):
            next_id = self.assign(next_id, 1, entitlement_id)
        self.conn.executemany(
            "INSERT INTO usage_events VALUES (?,?,?,?,?,?)",
            [
                (1, 1, 1, "2026-01-01", 5, "2026-01-01"),   # затухает
                (2, 1, 2, "2026-01-01", 10, "2026-10-01"),  # снижается
                (3, 1, 2, "2026-10-01", 1, "2026-10-01"),
                (4, 1, 3, "2026-01-01", 5, "2026-10-01"),   # активно
                (5, 1, 3, "2026-06-01", 1, "2026-10-01"),
                (6, 1, 3, "2026-10-01", 5, "2026-10-01"),
                (7, 1, 5, "2026-01-01", 0, None),           # спит
                # право 4 без событий -> dead
            ],
        )
        self.conn.commit()

        trends = analytics.usage_trends(self.db_path)
        self.assertEqual(trends["months"], 3)
        self.assertEqual(trends["counts"]["dead"], 1)
        self.assertEqual(trends["counts"]["dormant"], 1)
        self.assertEqual(trends["counts"]["fading"], 1)
        self.assertEqual(trends["counts"]["declining"], 1)
        self.assertEqual(trends["counts"]["active"], 1)
        self.assertEqual(trends["fading_top"][0]["entitlement"], "Право 1")
        self.assertEqual(trends["fading_top"][0]["months_since_last_use"], 2)

    def test_dead_access_by_department(self) -> None:
        self.seed_base(users=2)
        self.assign(1, 1, 1)
        self.assign(2, 2, 2)
        self.conn.execute(
            "INSERT INTO usage_events VALUES (1,2,2,'2026-01-01',3,'2026-01-01')"
        )
        self.conn.commit()

        rows = analytics.dead_access_by_department(self.db_path)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["department"], "ИТ")
        self.assertEqual(rows[0]["total"], 2)
        self.assertEqual(rows[0]["dead"], 1)
        self.assertEqual(rows[0]["rate"], 0.5)

    def test_what_if_revoke_dead(self) -> None:
        self.seed_base(users=2)
        next_id = self.assign(1, 1, 1)  # мёртвое
        self.assign(next_id, 2, 2)      # используемое
        self.conn.execute(
            "INSERT INTO usage_events VALUES (1,2,2,'2026-01-01',3,'2026-01-01')"
        )
        self.conn.commit()

        result = analytics.what_if_revoke_dead(self.db_path)
        self.assertEqual(result["total_assignments"], 2)
        self.assertEqual(result["dead_assignments"], 1)
        self.assertEqual(result["remaining_assignments"], 1)
        self.assertEqual(result["affected_users"], 1)
        self.assertEqual(result["users_losing_all_access"], 1)
        self.assertEqual(result["accounts_becoming_empty"], 1)
        self.assertEqual(result["dead_high_criticality"], 1)

    def test_sod_candidates(self) -> None:
        self.seed_base(users=5)
        next_id = 1
        for uid in range(1, 6):
            next_id = self.assign(next_id, uid, 1)
            next_id = self.assign(next_id, uid, 2)
        self.conn.commit()

        candidates = analytics.sod_candidates(self.db_path, min_users=3)
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["users"], 5)
        self.assertIn(
            "Право 1",
            (candidates[0]["entitlement_a"], candidates[0]["entitlement_b"]),
        )

        self.conn.execute("INSERT INTO sod_rules VALUES (1,1,2,'high')")
        self.conn.commit()
        self.assertEqual(analytics.sod_candidates(self.db_path, min_users=3), [])

    def test_legacy_roles_report(self) -> None:
        self.seed_base()
        c = self.conn
        c.execute("INSERT INTO roles VALUES (1,'ROLE_IT_BASE','base',1)")
        c.execute("INSERT INTO roles VALUES (2,'ROLE_IT_BASE_2','twin',1)")
        c.execute("INSERT INTO roles VALUES (3,'ROLE_TMP_2_OLD','tmp',1)")
        c.execute("INSERT INTO role_assignments VALUES (1,1,1,'2026-01-01')")
        c.commit()

        roles = analytics.legacy_roles_report(self.db_path)
        self.assertEqual(roles["total_roles"], 3)
        self.assertEqual(roles["assigned_roles"], 1)
        self.assertEqual(roles["unused_roles"], 2)
        self.assertEqual(roles["twin_roles"], 1)
        self.assertEqual(roles["tmp_roles"], 1)

    def test_risk_ranking_is_deterministic(self) -> None:
        self.seed_base(users=5)
        next_id = 1
        for uid in range(1, 6):
            for entitlement_id in range(1, 6):
                next_id = self.assign(next_id, uid, entitlement_id)
        self.conn.commit()

        first = analytics.risk_ranking(self.db_path, top_n=5)
        second = analytics.risk_ranking(self.db_path, top_n=5)
        self.assertEqual(first, second)
        self.assertTrue(first)
        for item in first:
            self.assertIn("score", item)
            self.assertIn("reasons", item)

    def test_monthly_activity(self) -> None:
        self.seed_base()
        next_id = 1
        for entitlement_id in (1, 2):
            next_id = self.assign(next_id, 1, entitlement_id)
        self.conn.executemany(
            "INSERT INTO usage_events VALUES (?,?,?,?,?,?)",
            [
                (1, 1, 1, "2026-01-01", 2, "2026-01-01"),
                (2, 1, 2, "2026-01-01", 1, "2026-01-01"),
                (3, 1, 2, "2026-03-01", 4, "2026-03-01"),
            ],
        )
        self.conn.commit()

        rows = analytics.monthly_activity(self.db_path)
        self.assertEqual([row["month"] for row in rows], ["2026-01-01", "2026-03-01"])
        self.assertEqual([row["events"] for row in rows], [3, 4])
        self.assertEqual(rows[0]["used_assignments"], 2)
        self.assertEqual(rows[0]["accounts"], 1)

    def test_empty_database(self) -> None:
        self.assertEqual(analytics.summary_numbers(self.db_path)["num_employees"], 0)
        self.assertEqual(
            analytics.dead_access_rate(self.db_path),
            {"total": 0, "dead": 0, "rate": 0.0},
        )
        self.assertEqual(analytics.usage_gap_report(self.db_path), [])
        self.assertEqual(analytics.peer_group_deviations(self.db_path), [])
        self.assertEqual(analytics.sod_violations(self.db_path), [])
        self.assertEqual(analytics.risk_ranking(self.db_path), [])

        hygiene = analytics.account_hygiene(self.db_path)
        self.assertEqual(hygiene["accounts_total"], 0)
        self.assertEqual(hygiene["dormant_accounts"], 0)

        exceptions = analytics.exception_hygiene(self.db_path, as_of="2026-12-06")
        self.assertEqual(exceptions["total"], 0)

        roles = analytics.legacy_roles_report(self.db_path)
        self.assertEqual(roles["total_roles"], 0)
        self.assertEqual(roles["unused_share"], 0.0)

        self.assertEqual(
            analytics.savings_estimate(self.db_path, 100),
            {"cost_per_entitlement": 100.0, "dead_assignments": 0, "annual_savings": 0.0},
        )


if __name__ == "__main__":
    unittest.main()
