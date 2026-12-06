"""Тесты загрузчика: атомарность и сохранение старой БД при ошибке."""

from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest

from accessminer.generator import generate
from accessminer.ingest import ingest


class IngestTest(unittest.TestCase):
    def test_failed_load_keeps_existing_db(self) -> None:
        tmp = tempfile.mkdtemp(prefix="accessminer_ingest_")
        data_dir = os.path.join(tmp, "data")
        db_path = os.path.join(tmp, "company.db")
        generate(data_dir, seed=1, num_users=50)
        ingest(data_dir, db_path)

        conn = sqlite3.connect(db_path)
        try:
            before = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(before, 50)

        # Портим users.csv: загрузка должна упасть, а старая БД — остаться.
        with open(os.path.join(data_dir, "users.csv"), "w", encoding="utf-8", newline="") as fh:
            fh.write("id,name\n1,Битый Пользователь\n")
        with self.assertRaises(ValueError):
            ingest(data_dir, db_path)

        conn = sqlite3.connect(db_path)
        try:
            after = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(after, before)
        self.assertFalse(os.path.exists(db_path + ".tmp"))


if __name__ == "__main__":
    unittest.main()
