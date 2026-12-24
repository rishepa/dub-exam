"""Тесты HTML/PDF-отчёта и вспомогательного форматирования."""

from __future__ import annotations

import os
import tempfile
import unittest

from accessminer import charts, icon, pdf, report


def sample_analysis() -> dict:
    return {
        "summary": {
            "num_employees": 10,
            "num_systems": 2,
            "num_roles": 5,
            "num_entitlements": 4,
            "num_assignments": 7,
            "num_total_assignments": 7,
            "num_dead_assignments": 3,
            "dead_access_rate": 3 / 7,
        },
        "dead_access": {"total": 7, "dead": 3, "rate": 3 / 7},
        "usage_gap": [
            {
                "entitlement": "Право <script>alert(1)</script>",
                "system": "AD",
                "account_login": "ivanov_1",
                "user_name": "Иванов И.",
                "department": "ИТ",
                "criticality": "high",
                "last_used_at": None,
                "months_used": 0,
                "status": "dead",
            }
        ],
        "usage_trends": {
            "months": 12,
            "counts": {"dead": 3, "dormant": 1, "fading": 2, "declining": 1, "active": 4},
        },
        "dead_by_department": [
            {"department": "ИТ", "total": 7, "dead": 3, "rate": 3 / 7},
            {"department": "Финансы", "total": 4, "dead": 1, "rate": 0.25},
        ],
        "departments": [
            {
                "department": "ИТ",
                "headcount": 10,
                "active": 9,
                "terminated": 1,
                "titles": [
                    {"title": "Инженер", "count": 6},
                    {"title": "Руководитель отдела", "count": 1},
                ],
                "branches": [{"branch": "Москва", "count": 7}, {"branch": "СПб", "count": 3}],
                "managers": [
                    {"user_id": 2, "name": "Петров П.", "title": "Руководитель отдела", "reports": 7}
                ],
                "without_manager": 3,
                "hire_period": {"min": "2015", "max": "2025"},
                "assignments_total": 7,
                "dead_assignments": 3,
                "dead_rate": 3 / 7,
                "dead_high_criticality": 2,
                "terminated_active_accounts": 1,
                "peer_outliers": [
                    {
                        "user_name": "Иванов И.",
                        "title": "Инженер",
                        "rights": 31,
                        "group_median": 12,
                        "deviation": 19,
                        "z_score": 4.1,
                        "group_size": 6,
                    }
                ],
                "sod_conflicts": [
                    {
                        "user_name": "Иванов И.",
                        "entitlement_a": "A",
                        "entitlement_b": "B",
                        "severity": "high",
                    }
                ],
                "top_risks": [
                    {
                        "user_name": "Иванов И.",
                        "entitlement": "Право A",
                        "system": "AD",
                        "score": 12,
                        "criticality": "high",
                        "reasons": ["нет событий использования"],
                    }
                ],
            },
            {
                "department": "Финансы",
                "headcount": 4,
                "active": 4,
                "terminated": 0,
                "titles": [{"title": "Экономист", "count": 4}],
                "branches": [{"branch": "Москва", "count": 4}],
                "managers": [],
                "without_manager": 4,
                "hire_period": {"min": "2018", "max": "2022"},
                "assignments_total": 4,
                "dead_assignments": 1,
                "dead_rate": 0.25,
                "dead_high_criticality": 0,
                "terminated_active_accounts": 0,
                "peer_outliers": [],
                "sod_conflicts": [],
                "top_risks": [],
            },
        ],
        "what_if": {
            "remaining_assignments": 4,
            "affected_users": 3,
            "users_losing_all_access": 1,
            "accounts_becoming_empty": 1,
            "dead_high_criticality": 2,
        },
        "sod_candidates": [
            {
                "entitlement_a": "Право X",
                "entitlement_b": "Право Y",
                "system_a": "SAP",
                "system_b": "Банк-клиент",
                "users": 7,
                "lift": 2.5,
                "severity": "high",
            }
        ],
        "peers": [
            {
                "user_id": 1,
                "user_name": "Иванов И.",
                "department": "ИТ",
                "title": "Инженер",
                "rights": 10,
                "group_median": 2,
                "deviation": 8,
                "z_score": 2.5,
                "is_outlier": True,
                "group_size": 5,
            }
        ],
        "sod": [
            {
                "user_name": "Иванов И.",
                "department": "ИТ",
                "entitlement_a": "A",
                "entitlement_b": "B",
                "severity": "high",
            }
        ],
        "quality": [
            {
                "check": "missing_user_attrs",
                "level": "info",
                "message": "Пользователи без отдела",
                "count": 0,
            }
        ],
        "account_hygiene": {
            "accounts_total": 10,
            "accounts_without_assignments": 1,
            "dormant_accounts": 2,
            "terminated_active_accounts": 1,
        },
        "exception_hygiene": {
            "total": 3,
            "expired": 1,
            "without_owner": 1,
            "on_unused": 2,
        },
        "legacy_roles": {
            "total_roles": 5,
            "assigned_roles": 2,
            "unused_roles": 3,
            "unused_share": 0.6,
            "twin_roles": 2,
        },
        "risk_top": [
            {
                "user_name": "Иванов И.",
                "entitlement": "Право A",
                "system": "AD",
                "score": 12,
                "reasons": ["нет событий использования", "высокая критичность"],
            }
        ],
        "roles_model": {
            "metrics": {
                "coverage": 0.75,
                "excess": 0.1,
                "role_count": 3,
                "exception_count": 2,
                "mdl_score": 20,
                "dead_access_rate": 3 / 7,
            },
            "hierarchy": {"edges": 2, "roots": 1, "redundant_roles": 0},
        },
        "campaign": {
            "period": "2026-Q4",
            "summary": {
                "to_revoke": 3,
                "to_confirm": 2,
                "sod_conflicts": 1,
                "total_items": 6,
            },
            "confirm_top": [
                {
                    "user_name": "Иванов И.",
                    "department": "ИТ",
                    "entitlement": "Право A",
                    "system": "AD",
                    "owner": None,
                    "expires_in_days": 90,
                    "expired": False,
                },
                {
                    "user_name": "Петров П.",
                    "department": "ИТ",
                    "entitlement": "Право B",
                    "system": "SAP",
                    "owner": "Сидоров С.",
                    "expires_in_days": -68,
                    "expired": True,
                },
            ],
            "sod": [
                {
                    "user_name": "Иванов И.",
                    "department": "ИТ",
                    "entitlement_a": "A",
                    "entitlement_b": "B",
                    "severity": "high",
                }
            ],
        },
        "savings": {
            "cost_per_entitlement": 1000.0,
            "dead_assignments": 3,
            "annual_savings": 3000.0,
        },
        "dataset_hash": "abc123",
    }


class ReportTest(unittest.TestCase):
    def test_html_sections_and_escaping(self) -> None:
        html = report.build_html_report(sample_analysis(), ":memory:")
        for marker in (
            "Раздел 1",
            "Раздел 2",
            "Раздел 3",
            "Раздел 4",
            "Раздел 5",
            "Приложение",
            "Содержание",
            "Z-оценка",
            "Топ рисковых выдач",
            "Неиспользуемые выдачи по отделам",
            "Кандидаты в SoD-правила",
            "Затухающих выдач",
            "Потенциальная экономия",
            "просрочено",
            "Сводка по отделам",
            "Организационная структура",
            "Наиболее выраженные аномалии",
            "Аналитическая система учёта и контроля прав доступа",
        ):
            self.assertIn(marker, html)
        self.assertIn("<details class=\"department\">", html)
        self.assertIn("SoD-конфликт", html)
        self.assertIn("Выбивается из группы", html)
        self.assertIn("31 право против медианы 12", html)
        self.assertNotIn("AccessMiner", html)
        self.assertNotIn("<script>alert", html)
        self.assertIn("&lt;script&gt;", html)

    def test_html_department_fallback_without_profiles(self) -> None:
        analysis = sample_analysis()
        analysis.pop("departments")
        html = report.build_html_report(analysis, ":memory:")
        self.assertIn("Сводка по отделам", html)
        self.assertIn("Финансы", html)
        self.assertIn("В анализе нет данных об организационной структуре", html)
        self.assertIn("SoD-конфликт", html)

    def test_pdf_table_edge_cases(self) -> None:
        out_dir = tempfile.mkdtemp(prefix="accessminer_pdf_")
        path = os.path.join(out_dir, "edges.pdf")
        pdf.render_pdf(
            [
                {"type": "table", "headers": ["A"], "rows": [["1", "2", "3"]]},
                {"type": "table", "headers": [], "rows": [["1", "2"]]},
                {"type": "table", "headers": ["A", "B"], "rows": [["1", "2"]], "widths": [0, 0]},
            ],
            path,
        )
        with open(path, "rb") as fh:
            self.assertTrue(fh.read().startswith(b"%PDF-1.4"))

    def test_write_report_files_and_pdf_structure(self) -> None:
        out_dir = tempfile.mkdtemp(prefix="accessminer_report_")
        paths = report.write_report(out_dir, sample_analysis(), ":memory:")
        self.assertTrue(os.path.exists(paths["html"]))
        self.assertTrue(os.path.exists(paths["pdf"]))
        self.assertTrue(os.path.exists(paths["campaign_csv"]))

        with open(paths["campaign_csv"], encoding="utf-8-sig") as fh:
            campaign_csv = fh.read()
        self.assertIn("действие;", campaign_csv)
        self.assertIn("подтвердить", campaign_csv)
        self.assertIn("устранить SoD", campaign_csv)

        with open(paths["pdf"], "rb") as fh:
            data = fh.read()
        self.assertTrue(data.startswith(b"%PDF-1.4"))
        self.assertIn(b"%%EOF", data[-16:])

        # startxref должен указывать ровно на таблицу xref.
        index = data.rfind(b"startxref")
        self.assertGreater(index, 0)
        offset = int(data[index + len(b"startxref") :].split()[0])
        self.assertEqual(data[offset : offset + 4], b"xref")

    def test_formatting_helpers(self) -> None:
        self.assertEqual(report._fmt_pct(0.401), "40,1%")
        self.assertEqual(report._fmt_pct(40.1), "40,1%")
        self.assertEqual(report._plural(21, "роль", "роли", "ролей"), "роль")
        self.assertEqual(report._plural(12, "роль", "роли", "ролей"), "ролей")
        self.assertEqual(report._fmt_date("2026-12-04"), "04.12.2026")
        self.assertEqual(report._fmt_date(None), "никогда")
        self.assertEqual(report._fmt_signed(3), "+3")
        self.assertEqual(report._fmt_signed(-2.5), "-2,5")

    def test_department_anomaly_ordering(self) -> None:
        profile = sample_analysis()["departments"][0]
        anomalies = report._department_anomalies(profile, company_rate=0.25)
        self.assertTrue(anomalies)
        self.assertTrue(anomalies[0].startswith("SoD-конфликт"))
        self.assertTrue(any("выше средней по компании" in item for item in anomalies))


class ChartsTest(unittest.TestCase):
    def test_svg_charts_and_escaping(self) -> None:
        bars = charts.bars(
            [{"label": "<b>ИТ</b>", "value": 3, "color": charts.ACCENT}],
            caption="Отделы",
            max_value=5,
        )
        self.assertIn("<svg", bars)
        self.assertIn("&lt;b&gt;ИТ&lt;/b&gt;", bars)
        self.assertIn("figure", bars)

        area = charts.area_series(
            [1, 5, 2], ["2026-01", "2026-02", "2026-03"], caption="События"
        )
        self.assertIn("янв", area)

        donut = charts.donut(
            [
                {"label": "Покрыто", "value": 3, "color": charts.SKY},
                {"label": "Вне ролей", "value": 1, "color": charts.AMBER},
            ],
            caption="Покрытие",
            center_value="75,0%",
        )
        self.assertIn("<path", donut)
        self.assertIn("75,0%", donut)

        stack = charts.stacked(
            [
                {"label": "Активные", "value": 2, "color": charts.GREEN},
                {"label": "Спящие", "value": 1, "color": charts.VIOLET},
            ],
            caption="Статусы",
        )
        self.assertIn("<svg", stack)

        tiles = charts.kpi_tiles(
            [
                {
                    "label": "Риск",
                    "value": "12",
                    "color": charts.ACCENT,
                    "note": "баллов",
                    "spark": charts.sparkline([1, 4, 2, 5]),
                }
            ]
        )
        self.assertIn("kpi-row", tiles)
        self.assertIn("<svg", tiles)

    def test_svg_charts_without_data_are_empty(self) -> None:
        self.assertEqual(charts.bars([], caption="x"), "")
        self.assertEqual(charts.area_series([], [], caption="x"), "")
        self.assertEqual(charts.donut([], caption="x"), "")
        self.assertEqual(charts.stacked([], caption="x"), "")
        self.assertEqual(charts.kpi_tiles([]), "")
        self.assertEqual(charts.sparkline([]), "")

    def test_icon_is_png(self) -> None:
        data = icon.png_bytes()
        self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertTrue(icon.data_uri().startswith("data:image/png;base64,"))

    def test_pdf_with_charts_is_valid(self) -> None:
        out_dir = tempfile.mkdtemp(prefix="accessminer_charts_")
        path = os.path.join(out_dir, "charts.pdf")
        pdf.render_pdf(
            [
                {"type": "title", "text": "Графики"},
                {
                    "type": "kpi",
                    "tiles": [
                        {"label": "A", "value": "1", "note": "n", "color": "#b42318"},
                        {"label": "B", "value": "2", "note": "n", "color": "#175cd3"},
                    ],
                },
                {
                    "type": "chart_bars",
                    "items": [{"label": "Отдел", "value": 4, "color": "#175cd3"}],
                    "caption": "Выдачи",
                    "max": 10,
                },
                {
                    "type": "chart_area",
                    "values": [1, 3, 2],
                    "labels": ["янв", "фев", "мар"],
                    "caption": "События",
                },
                {
                    "type": "chart_donut",
                    "segments": [{"label": "A", "value": 3, "color": "#175cd3"}],
                    "caption": "Доли",
                    "center_value": "75%",
                },
                {
                    "type": "chart_stack",
                    "segments": [{"label": "A", "value": 1, "color": "#027a48"}],
                    "caption": "Статусы",
                },
            ],
            path,
        )
        with open(path, "rb") as fh:
            data = fh.read()
        self.assertTrue(data.startswith(b"%PDF-1.4"))
        self.assertIn(b"%%EOF", data[-16:])
        self.assertGreater(len(data), 1000)

    def test_pdf_charts_without_data_do_not_break(self) -> None:
        out_dir = tempfile.mkdtemp(prefix="accessminer_charts_empty_")
        path = os.path.join(out_dir, "empty.pdf")
        pdf.render_pdf(
            [
                {"type": "chart_bars", "items": []},
                {"type": "chart_area", "values": []},
                {"type": "chart_donut", "segments": []},
                {"type": "chart_stack", "segments": []},
                {"type": "kpi", "tiles": []},
            ],
            path,
        )
        with open(path, "rb") as fh:
            self.assertTrue(fh.read().startswith(b"%PDF-1.4"))


if __name__ == "__main__":
    unittest.main()
