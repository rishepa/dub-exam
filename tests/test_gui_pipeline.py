"""Тесты фоновой цепочки GUI для собственной выгрузки."""

from __future__ import annotations

import csv
import os
import shutil
import tempfile
import unittest

from accessminer import gui
from accessminer.generator import generate


class GuiAnalysisPipelineTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="accessminer_gui_")
        self.data_dir = os.path.join(self.tmp, "выгрузка")
        generate(self.data_dir, seed=7, num_users=80)

    def test_run_analysis_reads_own_csv(self) -> None:
        messages: list[str] = []
        analysis, paths = gui.run_analysis(
            self.data_dir,
            os.path.join(self.tmp, "company.db"),
            os.path.join(self.tmp, "reports"),
            mapping_path=None,
            input_format="auto",
            progress=messages.append,
        )

        self.assertEqual(analysis["summary"]["num_employees"], 80)
        self.assertTrue(os.path.exists(paths["html"]))
        self.assertTrue(os.path.exists(paths["pdf"]))
        self.assertTrue(os.path.exists(paths["campaign_csv"]))
        self.assertEqual(messages[0], "Шаг 1 из 3. Загрузка выгрузки в SQLite")
        self.assertEqual(messages[-1], "Шаг 3 из 3. Сборка отчёта")
        self.assertTrue(any("таблиц с данными" in message for message in messages))

    def test_run_analysis_with_column_mapping(self) -> None:
        renamed = os.path.join(self.tmp, "свои_колонки")
        shutil.copytree(self.data_dir, renamed)
        users_path = os.path.join(renamed, "users.csv")
        with open(users_path, newline="", encoding="utf-8") as fh:
            rows = list(csv.reader(fh))
        rows[0][rows[0].index("department")] = "dept"
        with open(users_path, "w", newline="", encoding="utf-8") as fh:
            csv.writer(fh).writerows(rows)

        mapping_path = os.path.join(self.tmp, "mapping.json")
        with open(mapping_path, "w", encoding="utf-8") as fh:
            fh.write('{"users": {"department": "dept"}}')

        analysis, paths = gui.run_analysis(
            renamed,
            os.path.join(self.tmp, "company.db"),
            os.path.join(self.tmp, "reports"),
            mapping_path=mapping_path,
            input_format="csv",
            progress=lambda _message: None,
        )

        self.assertEqual(analysis["summary"]["num_employees"], 80)
        self.assertTrue(os.path.exists(paths["html"]))

    def test_run_pipeline_honours_scenario(self) -> None:
        analysis, paths = gui.run_pipeline(
            os.path.join(self.tmp, "сценарий"),
            os.path.join(self.tmp, "сценарий.db"),
            os.path.join(self.tmp, "сценарий-отчёты"),
            7,
            60,
            lambda _message: None,
            scenario="clean",
        )

        self.assertEqual(analysis["summary"]["num_employees"], 60)
        self.assertLess(float(analysis["summary"]["dead_access_rate"]), 0.1)
        self.assertTrue(os.path.exists(paths["html"]))
        self.assertTrue(os.path.exists(paths["pdf"]))

    def test_input_format_detection(self) -> None:
        self.assertTrue(gui.has_input_files(self.data_dir, "auto"))
        self.assertTrue(gui.has_input_files(self.data_dir, "csv"))
        self.assertFalse(gui.has_input_files(self.data_dir, "json"))
        self.assertFalse(gui.has_input_files(os.path.join(self.tmp, "нет"), "auto"))


if __name__ == "__main__":
    unittest.main()
