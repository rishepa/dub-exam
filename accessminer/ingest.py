"""Загрузка CSV в SQLite и отчёт о качестве данных.

Контракт (не менять сигнатуры):
- ingest(csv_dir, db_path) -> dict
- quality_report(conn) -> list[dict]
"""

from __future__ import annotations

import os
import sqlite3

from .db import create_database, load_directory


def ingest(
    csv_dir: str,
    db_path: str,
    *,
    column_map: dict[str, dict[str, str]] | None = None,
    input_format: str = "auto",
) -> dict:
    """Создать БД, загрузить все таблицы из каталога (CSV или JSON).

    Загрузка идёт во временный файл: при любой ошибке старая БД остаётся целой.
    Возвращает {"counts": {таблица: число строк}, "path": db_path,
    "foreign_key_violations": int}.
    """
    tmp_path = f"{db_path}.tmp"
    if os.path.isdir(db_path):
        raise OSError(f"путь базы данных указывает на каталог: {db_path}")
    parent = os.path.dirname(os.path.abspath(db_path))
    if not os.path.isdir(parent):
        raise OSError(f"каталог для базы данных не найден: {parent}")
    if os.path.exists(tmp_path):
        os.remove(tmp_path)

    conn = create_database(tmp_path)
    try:
        counts = load_directory(
            conn, csv_dir, column_map=column_map, input_format=input_format
        )
        fk_violations = len(conn.execute("PRAGMA foreign_key_check").fetchall())
    except Exception:
        conn.close()
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise
    conn.close()

    os.replace(tmp_path, db_path)
    return {
        "counts": counts,
        "path": db_path,
        "foreign_key_violations": fk_violations,
    }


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

    n = _one(conn, "SELECT COUNT(*) FROM (SELECT account_id, entitlement_id FROM assignments GROUP BY account_id, entitlement_id HAVING COUNT(*) > 1)")
    checks.append({"check": "duplicate_assignments", "level": "error", "message": "Дубли назначений (учётка × право)", "count": n})

    n = _one(conn, """
        SELECT COUNT(*) FROM assignments x
        JOIN accounts a ON a.id = x.account_id
        JOIN entitlements e ON e.id = x.entitlement_id
        WHERE a.system_id != e.system_id
    """)
    checks.append({"check": "cross_system_assignments", "level": "error", "message": "Право из другой системы выдано на учётку", "count": n})

    n = _one(conn, """
        SELECT COUNT(*) FROM usage_events u
        WHERE NOT EXISTS (
            SELECT 1 FROM assignments x
            WHERE x.account_id = u.account_id AND x.entitlement_id = u.entitlement_id
        )
    """)
    checks.append({"check": "usage_without_assignment", "level": "warning", "message": "События использования без назначения", "count": n})

    n = _one(conn, "SELECT COUNT(*) FROM usage_events WHERE count < 0")
    checks.append({"check": "negative_usage_count", "level": "error", "message": "Отрицательные счётчики использования", "count": n})

    n = _one(conn, """
        SELECT COUNT(*) FROM assignments x
        JOIN accounts a ON a.id = x.account_id
        JOIN users u ON u.id = a.user_id
        WHERE u.status = 'terminated'
    """)
    checks.append({"check": "assignments_of_terminated_users", "level": "warning", "message": "Выдачи у уволенных сотрудников", "count": n})

    n = len(conn.execute("PRAGMA foreign_key_check").fetchall())
    checks.append({"check": "foreign_key_violations", "level": "error" if n else "info", "message": "Нарушения ссылочной целостности", "count": n})

    return checks
