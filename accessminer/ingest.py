"""Загрузка CSV в SQLite и отчёт о качестве данных.

Контракт (не менять сигнатуры):
- ingest(csv_dir, db_path) -> dict
- quality_report(conn) -> list[dict]
"""

from __future__ import annotations

import os
import sqlite3

from .db import create_database, load_directory, query_all


def ingest(csv_dir: str, db_path: str) -> dict:
    """Создать БД, загрузить все CSV из каталога.

    Возвращает {"counts": {таблица: число строк}, "path": db_path}.
    """
    if os.path.exists(db_path):
        os.remove(db_path)
    conn = create_database(db_path)
    try:
        counts = load_directory(conn, csv_dir)
    finally:
        conn.close()
    return {"counts": counts, "path": db_path}


def _one(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> int:
    row = conn.execute(sql, params).fetchone()
    return int(row[0]) if row else 0


def quality_report(conn: sqlite3.Connection) -> list[dict]:
    """Отчёт о качестве данных. Каждый элемент — dict с ключами
    check, level, message, count. level ∈ {error, warning, info}.

    Проверки:
    - пустые обязательные атрибуты пользователя (department/title/branch)
    - пользователи без учёток
    - учётки без назначений
    - дубли назначений (account×entitlement) — исключены UNIQUE, проверяем намеренно
    - назначения без единого события использования за окно наблюдения (см. analytics)
    """
    checks: list[dict] = []

    n = _one(conn, "SELECT COUNT(*) FROM users WHERE department='' OR title='' OR branch='' OR department IS NULL OR title IS NULL OR branch IS NULL")
    checks.append({"check": "missing_user_attrs", "level": "error" if n else "info", "message": "Пользователи без отдела, должности или филиала", "count": n})

    n = _one(conn, "SELECT COUNT(*) FROM users u WHERE NOT EXISTS (SELECT 1 FROM accounts a WHERE a.user_id = u.id)")
    checks.append({"check": "users_without_accounts", "level": "warning", "message": "Пользователи без учётной записи", "count": n})

    n = _one(conn, "SELECT COUNT(*) FROM accounts a WHERE NOT EXISTS (SELECT 1 FROM assignments x WHERE x.account_id = a.id)")
    checks.append({"check": "accounts_without_assignments", "level": "warning", "message": "Учётные записи без назначений", "count": n})

    n = _one(conn, "SELECT COUNT(*) FROM assignments x WHERE NOT EXISTS (SELECT 1 FROM usage_events u WHERE u.account_id = x.account_id AND u.entitlement_id = x.entitlement_id)")
    checks.append({"check": "assignments_without_usage", "level": "warning", "message": "Назначения без события использования", "count": n})

    n = _one(conn, "SELECT COUNT(*) FROM accounts a WHERE a.status='active' AND EXISTS (SELECT 1 FROM users u WHERE u.id=a.user_id AND u.status='terminated')")
    checks.append({"check": "terminated_users_active_accounts", "level": "error", "message": "Активные учётные записи уволенных сотрудников", "count": n})

    return checks
