"""Работа с SQLite: подключение, создание схемы, загрузка CSV и JSON.

Полностью на стандартной библиотеке. Никаких внешних зависимостей.
"""

from __future__ import annotations

import csv
import json
import os
import sqlite3
from typing import Any

from .model import CSV_FILES, SCHEMA_SQL, TABLES, UNIQUE_KEYS

INPUT_FORMATS = ("auto", "csv", "json")
ColumnMap = dict[str, dict[str, str]] | None


def connect(db_path: str) -> sqlite3.Connection:
    """Открыть (создать при необходимости) БД. Включаем FK и row_factory."""
    try:
        conn = sqlite3.connect(db_path)
    except sqlite3.OperationalError as exc:
        # sqlite не называет путь в сообщении, а пользователю важно видеть,
        # какой именно файл/каталог он указал.
        raise OSError(f"не удалось открыть базу данных {db_path}: {exc}") from exc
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


def _to_cell(value: Any) -> str | None:
    """Значение из CSV/JSON -> строка или NULL."""
    if value is None:
        return None
    text = str(value).strip()
    return text if text else None


def _source_columns(
    columns: list[str], column_map: dict[str, str] | None
) -> dict[str, str]:
    """Наша колонка -> колонка во входном файле."""
    mapping = column_map or {}
    return {column: mapping.get(column, column) for column in columns}


def _check_duplicates(
    table: str, columns: list[str], rows: list[tuple], source: str
) -> None:
    """Явно проверить PK и бизнес-ключи до вставки: INSERT не должен молча всё затирать."""
    id_index = columns.index("id")
    ids = [row[id_index] for row in rows]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{source}: повторяющиеся значения id в таблице {table}")

    unique = UNIQUE_KEYS.get(table)
    if not unique:
        return
    indexes = [columns.index(column) for column in unique]
    seen: set[tuple] = set()
    for row in rows:
        key = tuple(row[index] for index in indexes)
        if key in seen:
            raise ValueError(
                f"{source}: повторяется ключ {unique} = {key} в таблице {table}"
            )
        seen.add(key)


def _insert_rows(
    conn: sqlite3.Connection,
    table: str,
    columns: list[str],
    rows: list[tuple],
    source: str,
) -> int:
    _check_duplicates(table, columns, rows, source)
    placeholders = ",".join("?" for _ in columns)
    sql = f'INSERT INTO {table} ({",".join(columns)}) VALUES ({placeholders})'
    try:
        conn.executemany(sql, rows)
    except sqlite3.IntegrityError as exc:
        # sqlite пишет только «FOREIGN KEY constraint failed» — добавляем файл.
        raise sqlite3.IntegrityError(f"{source}: {exc}") from exc
    conn.commit()
    return len(rows)


def load_csv_file(
    conn: sqlite3.Connection,
    table: str,
    csv_path: str,
    column_map: dict[str, str] | None = None,
) -> int:
    """Загрузить один CSV-файл в таблицу. Возвращает число вставленных строк.

    column_map: {наша колонка: колонка в файле}. Ошибка при неполном заголовке
    или дублях ключей — лучше упасть, чем молча потерять строки.
    """
    columns = TABLES[table]
    source_for = _source_columns(columns, column_map)
    # utf-8-sig терпит BOM, который часто добавляет Excel при экспорте в UTF-8.
    with open(csv_path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        header = reader.fieldnames or []
        missing = [source for source in source_for.values() if source not in header]
        if missing:
            raise ValueError(f"{csv_path}: отсутствуют колонки {missing}")
        # Терпимо к порядку колонок: берём по имени.
        rows = [
            tuple(_to_cell(row.get(source_for[column])) for column in columns)
            for row in reader
        ]
    return _insert_rows(conn, table, columns, rows, csv_path)


def load_json_file(
    conn: sqlite3.Connection,
    table: str,
    json_path: str,
    column_map: dict[str, str] | None = None,
) -> int:
    """Загрузить таблицу из JSON: список объектов или {"rows": [...]}."""
    columns = TABLES[table]
    source_for = _source_columns(columns, column_map)
    with open(json_path, encoding="utf-8-sig") as fh:
        payload = json.load(fh)
    if isinstance(payload, dict):
        payload = payload.get("rows", [])
    if not isinstance(payload, list):
        raise ValueError(f"{json_path}: ожидался список объектов")

    rows: list[tuple] = []
    for index, item in enumerate(payload, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"{json_path}: строка {index} не является объектом")
        rows.append(
            tuple(_to_cell(item.get(source_for[column])) for column in columns)
        )
    return _insert_rows(conn, table, columns, rows, json_path)


def json_path_for(csv_path: str) -> str:
    """Путь к JSON-версии таблицы: users.csv -> users.json."""
    return os.path.splitext(csv_path)[0] + ".json"


def load_directory(
    conn: sqlite3.Connection,
    data_dir: str,
    *,
    column_map: ColumnMap = None,
    input_format: str = "auto",
) -> dict[str, int]:
    """Загрузить все таблицы из каталога.

    input_format: auto (CSV приоритетнее JSON), csv или json.
    Возвращает {таблица: число строк}; отсутствующий файл даёт 0.
    """
    if input_format not in INPUT_FORMATS:
        raise ValueError(
            f"неизвестный формат входа: {input_format}; допустимо {INPUT_FORMATS}"
        )

    counts: dict[str, int] = {}
    for table, filename in CSV_FILES.items():
        csv_path = os.path.join(data_dir, filename)
        json_path = json_path_for(csv_path)
        table_map = (column_map or {}).get(table) or {}

        if input_format in ("auto", "csv") and os.path.exists(csv_path):
            counts[table] = load_csv_file(conn, table, csv_path, table_map)
        elif input_format in ("auto", "json") and os.path.exists(json_path):
            counts[table] = load_json_file(conn, table, json_path, table_map)
        else:
            counts[table] = 0
    return counts


def query_all(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    return list(conn.execute(sql, params))


def count(conn: sqlite3.Connection, table: str) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
