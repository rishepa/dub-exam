"""Тесты загрузки CSV в SQLite (db.py)."""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import unittest

from accessminer import db


class DbTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="accessminer_db_")
        self.db_path = os.path.join(self.tmp, "test.db")
        self.conn = db.create_database(self.db_path)
        self.addCleanup(self.conn.close)

    def write_csv(self, name: str, header: str, rows: list[str]) -> str:
        path = os.path.join(self.tmp, name)
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(header + "\n")
            for row in rows:
                fh.write(row + "\n")
        return path

    def test_roundtrip(self) -> None:
        path = self.write_csv("systems.csv", "id,name,kind", ["1,AD,directory", "2,SAP,erp"])
        inserted = db.load_csv_file(self.conn, "systems", path)
        self.assertEqual(inserted, 2)
        self.assertEqual(db.count(self.conn, "systems"), 2)

    def test_utf8_bom(self) -> None:
        # Excel сохраняет CSV в UTF-8 с BOM.
        path = os.path.join(self.tmp, "systems_bom.csv")
        with open(path, "w", encoding="utf-8-sig", newline="") as fh:
            fh.write("id,name,kind\n1,AD,directory\n")
        inserted = db.load_csv_file(self.conn, "systems", path)
        self.assertEqual(inserted, 1)

    def test_column_mapping(self) -> None:
        path = os.path.join(self.tmp, "systems_foreign.csv")
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write("system_id,system_name,system_kind\n1,AD,directory\n")
        inserted = db.load_csv_file(
            self.conn,
            "systems",
            path,
            {"id": "system_id", "name": "system_name", "kind": "system_kind"},
        )
        self.assertEqual(inserted, 1)
        row = self.conn.execute("SELECT id, name, kind FROM systems").fetchone()
        self.assertEqual(tuple(row), (1, "AD", "directory"))

    def test_json_input(self) -> None:
        path = os.path.join(self.tmp, "systems.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"rows": [{"id": 1, "name": "AD", "kind": "directory"}]}, fh)
        inserted = db.load_json_file(self.conn, "systems", path)
        self.assertEqual(inserted, 1)
        self.assertEqual(db.count(self.conn, "systems"), 1)

    def test_missing_column(self) -> None:
        path = self.write_csv("systems.csv", "id,name", ["1,AD"])
        with self.assertRaises(ValueError) as ctx:
            db.load_csv_file(self.conn, "systems", path)
        self.assertIn("kind", str(ctx.exception))

    def test_duplicate_id(self) -> None:
        path = self.write_csv("systems.csv", "id,name,kind", ["1,AD,directory", "1,SAP,erp"])
        with self.assertRaises(ValueError):
            db.load_csv_file(self.conn, "systems", path)

    def test_duplicate_business_key(self) -> None:
        systems = self.write_csv("systems.csv", "id,name,kind", ["1,AD,directory"])
        db.load_csv_file(self.conn, "systems", systems)
        path = self.write_csv(
            "entitlements.csv",
            "id,system_id,code,name,type,criticality",
            ["1,1,CODE,Право 1,permission,high", "2,1,CODE,Право 2,permission,low"],
        )
        with self.assertRaises(ValueError) as ctx:
            db.load_csv_file(self.conn, "entitlements", path)
        self.assertIn("system_id", str(ctx.exception))

    def test_foreign_key_is_enforced(self) -> None:
        path = self.write_csv(
            "assignments.csv",
            "id,account_id,entitlement_id,granted_at,source",
            ["1,999,999,2026-01-01,direct"],
        )
        with self.assertRaises(sqlite3.IntegrityError):
            db.load_csv_file(self.conn, "assignments", path)

    def test_foreign_key_error_names_file(self) -> None:
        path = self.write_csv(
            "assignments.csv",
            "id,account_id,entitlement_id,granted_at,source",
            ["1,999,999,2026-01-01,direct"],
        )
        with self.assertRaises(sqlite3.IntegrityError) as ctx:
            db.load_csv_file(self.conn, "assignments", path)
        self.assertIn("assignments.csv", str(ctx.exception))

    def test_connect_error_names_path(self) -> None:
        bad_path = os.path.join(self.tmp, "no-such-dir", "x.db")
        with self.assertRaises(OSError) as ctx:
            db.connect(bad_path)
        self.assertIn(bad_path, str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
