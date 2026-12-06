"""Работа с SQLite: подключение, создание схемы, загрузка CSV.

Полностью на стандартной библиотеке. Никаких внешних зависимостей.
"""

from __future__ import annotations

import csv
import os
import sqlite3

from .model import CSV_FILES, SCHEMA_SQL, TABLES, UNIQUE_KEYS


def connect(db_path: str) -> sqlite3.Connection:
    """Открыть (создать при необходимости) БД. Включаем FK и row_factory."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    """Создать все таблицы по SCHEMA_SQL."""
    conn.executescript(SCHEMA_SQL)
    conn.commit()


def create_database(db_path: str) -> sqlite3.Connection:
    """Создать новую БД со схемой и вернуть подключение."""
    conn = connect(db_path)
    init_schema(conn)
    return conn


def _null_if_empty(value: str) -> str | None:
    v = value.strip()
    if v == "":
        return None
    return v


def _check_duplicates(
    table: str, columns: list[str], rows: list[tuple], csv_path: str
) -> None:
    """Явно проверить PK и бизнес-ключи до вставки: INSERT не должен молча всё затирать."""
    id_index = columns.index("id")
    ids = [row[id_index] for row in rows]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{csv_path}: повторяющиеся значения id в таблице {table}")

    unique = UNIQUE_KEYS.get(table)
    if not unique:
        return
    indexes = [columns.index(column) for column in unique]
    seen: set[tuple] = set()
    for row in rows:
        key = tuple(row[index] for index in indexes)
        if key in seen:
            raise ValueError(
                f"{csv_path}: повторяется ключ {unique} = {key} в таблице {table}"
            )
        seen.add(key)


def load_csv_file(conn: sqlite3.Connection, table: str, csv_path: str) -> int:
    """Загрузить один CSV-файл в таблицу. Возвращает число вставленных строк.

    Ошибка при неполном заголовке или дублях ключей — лучше упасть, чем молча
    потерять строки.
    """
    columns = TABLES[table]
    # utf-8-sig терпит BOM, который часто добавляет Excel при экспорте в UTF-8.
    with open(csv_path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        header = reader.fieldnames or []
        missing = [column for column in columns if column not in header]
        if missing:
            raise ValueError(f"{csv_path}: отсутствуют колонки {missing}")
        # Терпимо к порядку колонок: берём по имени.
        rows = [
            tuple(_null_if_empty(str(row.get(c, ""))) for c in columns)
            for row in reader
        ]

    _check_duplicates(table, columns, rows, csv_path)

    placeholders = ",".join("?" for _ in columns)
    sql = f'INSERT INTO {table} ({",".join(columns)}) VALUES ({placeholders})'
    conn.executemany(sql, rows)
    conn.commit()
    return len(rows)


def load_directory(conn: sqlite3.Connection, csv_dir: str) -> dict[str, int]:
    """Загрузить все CSV из каталога. Возвращает {таблица: число строк}."""
    counts: dict[str, int] = {}
    for table, filename in CSV_FILES.items():
        path = os.path.join(csv_dir, filename)
        if os.path.exists(path):
            counts[table] = load_csv_file(conn, table, path)
        else:
            counts[table] = 0
    return counts


def query_all(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    return list(conn.execute(sql, params))


def count(conn: sqlite3.Connection, table: str) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
