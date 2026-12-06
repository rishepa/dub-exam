"""Тесты CLI: справка, генерация, demo и analyze."""

from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest

from accessminer import cli


class CliTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="accessminer_cli_")

    def run_cli(self, argv: list[str]) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(argv)
        return code, out.getvalue()

    def test_no_command_prints_help(self) -> None:
        code, output = self.run_cli([])
        self.assertEqual(code, 2)
        self.assertIn("usage:", output)

    def test_generate_respects_users(self) -> None:
        data_dir = os.path.join(self.tmp, "data")
        code, output = self.run_cli(
            ["generate", "--users", "60", "--seed", "5", "--data-dir", data_dir]
        )
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output)["num_users"], 60)

        with open(os.path.join(data_dir, "users.csv"), encoding="utf-8") as fh:
            self.assertEqual(sum(1 for _ in fh) - 1, 60)

    def test_demo_respects_seed_and_users(self) -> None:
        data_dir = os.path.join(self.tmp, "data")
        code, output = self.run_cli(
            [
                "demo",
                "--users",
                "120",
                "--seed",
                "7",
                "--data-dir",
                data_dir,
                "--db",
                os.path.join(self.tmp, "demo.db"),
                "--out-dir",
                os.path.join(self.tmp, "reports"),
            ]
        )
        self.assertEqual(code, 0)
        payload = json.loads(output)
        self.assertEqual(payload["summary"]["num_employees"], 120)
        self.assertTrue(os.path.exists(payload["paths"]["html"]))
        self.assertTrue(os.path.exists(payload["paths"]["pdf"]))

    def test_analyze_on_existing_csv(self) -> None:
        data_dir = os.path.join(self.tmp, "data")
        self.run_cli(["generate", "--users", "60", "--data-dir", data_dir])
        code, output = self.run_cli(
            [
                "analyze",
                "--data-dir",
                data_dir,
                "--db",
                os.path.join(self.tmp, "demo.db"),
                "--out-dir",
                os.path.join(self.tmp, "reports"),
                "--json",
                "--cost-per-entitlement",
                "1000",
            ]
        )
        self.assertEqual(code, 0)
        payload = json.loads(output)
        self.assertIn("summary", payload)
        self.assertIn("savings", payload)
        self.assertEqual(payload["savings"]["cost_per_entitlement"], 1000.0)


if __name__ == "__main__":
    unittest.main()
