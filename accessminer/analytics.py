"""Аналитика: usage gap, dead access rate, peer group, SoD.

Реализуй функции по контракту из SPEC.md. Все функции принимают `db_path: str`
и возвращают только JSON-сериализуемые dict/list (НЕ sqlite3.Row). Ошибки БД — пусть
прокидываются. Числовые значения приводи к int/float/str явно.
"""

from __future__ import annotations

import sqlite3
import statistics
from typing import Any


def _connect(db_path: str) -> sqlite3.Connection:
    """Открыть БД с row_factory, чтобы обращаться к колонкам по имени."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def _count(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> int:
    row = conn.execute(sql, params).fetchone()
    return int(row[0]) if row is not None else 0


def _number(value: Any) -> int | float:
    """Нормализовать число: целочисленные float -> int, иначе float."""
    if isinstance(value, int):
        return value
    value = float(value)
    return int(value) if value.is_integer() else value


def _dead_access(conn: sqlite3.Connection) -> dict[str, Any]:
    total = _count(conn, "SELECT COUNT(*) FROM assignments")
    dead = _count(
        conn,
        """
        SELECT COUNT(*)
        FROM assignments x
        LEFT JOIN (
            SELECT DISTINCT account_id, entitlement_id
            FROM usage_events
        ) ue
          ON ue.account_id = x.account_id
         AND ue.entitlement_id = x.entitlement_id
        WHERE ue.account_id IS NULL
        """,
    )
    rate = float(dead) / float(total) if total else 0.0
    return {"total": int(total), "dead": int(dead), "rate": rate}


def summary_numbers(db_path: str) -> dict[str, Any]:
    """Ключевые цифры для раздела 1: сотрудники, системы, роли, выдач, доля «никогда не
    использованных». Пример ключей:
      num_employees, num_active_employees, num_terminated_employees,
      num_systems, num_roles, num_entitlements, num_assignments,
      dead_access_rate (float), num_dead_assignments, num_total_assignments.
    """
    conn = _connect(db_path)
    try:
        dead = _dead_access(conn)
        return {
            "num_employees": _count(conn, "SELECT COUNT(*) FROM users"),
            "num_active_employees": _count(
                conn, "SELECT COUNT(*) FROM users WHERE status = 'active'"
            ),
            "num_terminated_employees": _count(
                conn, "SELECT COUNT(*) FROM users WHERE status = 'terminated'"
            ),
            "num_systems": _count(conn, "SELECT COUNT(*) FROM systems"),
            "num_roles": _count(conn, "SELECT COUNT(*) FROM roles"),
            "num_entitlements": _count(conn, "SELECT COUNT(*) FROM entitlements"),
            "num_assignments": int(dead["total"]),
            "num_total_assignments": int(dead["total"]),
            "num_dead_assignments": int(dead["dead"]),
            "dead_access_rate": float(dead["rate"]),
        }
    finally:
        conn.close()


def dead_access_rate(db_path: str) -> dict[str, Any]:
    """Доля назначений без единого usage event. Возвращает
    {"total": int, "dead": int, "rate": float}.
    """
    conn = _connect(db_path)
    try:
        return _dead_access(conn)
    finally:
        conn.close()


def usage_gap_report(db_path: str, top_n: int = 50) -> list[dict[str, Any]]:
    """Список назначений, отсортированный по «стоимости»/риску (dead в первую очередь,
    далее по criticality, затем по давности last_used_at). Каждый элемент:
      {entitlement, system, account_login, user_name, department, criticality,
       last_used_at (str или None), months_used (int), status ("dead"|"used")}.
    """
    conn = _connect(db_path)
    try:
        rows = conn.execute(
            """
            SELECT
                e.name AS entitlement,
                s.name AS system,
                a.login AS account_login,
                u.name AS user_name,
                u.department AS department,
                e.criticality AS criticality,
                ue.last_used_at AS last_used_at,
                COALESCE(ue.months_used, 0) AS months_used,
                COALESCE(ue.event_count, 0) AS event_count
            FROM assignments x
            JOIN accounts a ON a.id = x.account_id
            JOIN users u ON u.id = a.user_id
            JOIN entitlements e ON e.id = x.entitlement_id
            JOIN systems s ON s.id = e.system_id
            LEFT JOIN (
                SELECT
                    account_id,
                    entitlement_id,
                    COUNT(*) AS event_count,
                    COUNT(DISTINCT CASE WHEN count > 0 THEN window_start END) AS months_used,
                    MAX(last_used_at) AS last_used_at
                FROM usage_events
                GROUP BY account_id, entitlement_id
            ) ue
              ON ue.account_id = x.account_id
             AND ue.entitlement_id = x.entitlement_id
            """
        ).fetchall()
    finally:
        conn.close()

    criticality_rank = {"high": 0, "medium": 1, "low": 2}
    items: list[dict[str, Any]] = []
    for row in rows:
        event_count = int(row["event_count"] or 0)
        status = "dead" if event_count == 0 else "used"
        last_used_at = row["last_used_at"]
        criticality = row["criticality"]
        items.append(
            {
                "entitlement": str(row["entitlement"]),
                "system": str(row["system"]),
                "account_login": str(row["account_login"]),
                "user_name": str(row["user_name"]),
                "department": str(row["department"]),
                "criticality": str(criticality) if criticality is not None else None,
                "last_used_at": str(last_used_at) if last_used_at is not None else None,
                "months_used": int(row["months_used"] or 0),
                "status": status,
            }
        )

    def sort_key(item: dict[str, Any]) -> tuple:
        dead_rank = 0 if item["status"] == "dead" else 1
        crit = (item["criticality"] or "").lower()
        crit_rank = criticality_rank.get(crit, 3)
        # None/пусто — раньше (право никогда не использовалось), затем по возрастанию даты.
        last_used = item["last_used_at"] or ""
        return (dead_rank, crit_rank, last_used, item["user_name"], item["entitlement"])

    items.sort(key=sort_key)
    if top_n is None:
        return items
    return items[: max(int(top_n), 0)]


def peer_group_deviations(db_path: str, top_n: int = 20) -> list[dict[str, Any]]:
    """Отклонения от медианы группы (department,title) по числу прав.
    Каждый элемент: {user_name, department, title, rights (int), group_median (int),
    deviation (int), group_size (int)}. Сортировать по убыванию deviation.
    """
    conn = _connect(db_path)
    try:
        rows = conn.execute(
            """
            SELECT
                u.id AS user_id,
                u.name AS user_name,
                u.department AS department,
                u.title AS title,
                COUNT(DISTINCT x.entitlement_id) AS rights
            FROM users u
            LEFT JOIN accounts a ON a.user_id = u.id
            LEFT JOIN assignments x ON x.account_id = a.id
            GROUP BY u.id
            """
        ).fetchall()
    finally:
        conn.close()

    users: list[dict[str, Any]] = []
    groups: dict[tuple[str, str], list[int]] = {}
    for row in rows:
        rights = int(row["rights"] or 0)
        department = str(row["department"])
        title = str(row["title"])
        users.append(
            {
                "user_name": str(row["user_name"]),
                "department": department,
                "title": title,
                "rights": rights,
            }
        )
        groups.setdefault((department, title), []).append(rights)

    medians = {
        key: (statistics.median(values) if values else 0)
        for key, values in groups.items()
    }

    result: list[dict[str, Any]] = []
    for user in users:
        key = (user["department"], user["title"])
        median = medians.get(key, 0)
        group_size = len(groups.get(key, []))
        result.append(
            {
                "user_name": user["user_name"],
                "department": user["department"],
                "title": user["title"],
                "rights": int(user["rights"]),
                "group_median": _number(median),
                "deviation": _number(int(user["rights"]) - median),
                "group_size": int(group_size),
            }
        )

    result.sort(
        key=lambda item: (
            -float(item["deviation"]),
            -int(item["rights"]),
            item["user_name"],
        )
    )
    if top_n is None:
        return result
    return result[: max(int(top_n), 0)]


def sod_violations(db_path: str) -> list[dict[str, Any]]:
    """Пользователи, держащие ОБА entitlement из пары sod_rule.
    Каждый элемент: {user_name, department, entitlement_a, entitlement_b, severity}.
    """
    conn = _connect(db_path)
    try:
        rules = conn.execute(
            """
            SELECT
                r.id AS rule_id,
                r.entitlement_a AS entitlement_a_id,
                r.entitlement_b AS entitlement_b_id,
                ea.name AS entitlement_a,
                eb.name AS entitlement_b,
                r.severity AS severity
            FROM sod_rules r
            JOIN entitlements ea ON ea.id = r.entitlement_a
            JOIN entitlements eb ON eb.id = r.entitlement_b
            ORDER BY r.id
            """
        ).fetchall()
        holders = conn.execute(
            """
            SELECT DISTINCT a.user_id AS user_id, x.entitlement_id AS entitlement_id
            FROM accounts a
            JOIN assignments x ON x.account_id = a.id
            """
        ).fetchall()
        users = conn.execute(
            "SELECT id AS user_id, name AS user_name, department FROM users"
        ).fetchall()
    finally:
        conn.close()

    users_by_id = {
        int(row["user_id"]): (str(row["user_name"]), str(row["department"]))
        for row in users
    }
    holders_by_entitlement: dict[int, set[int]] = {}
    for row in holders:
        holders_by_entitlement.setdefault(int(row["entitlement_id"]), set()).add(
            int(row["user_id"])
        )

    seen: set[tuple[int, int, int]] = set()
    result: list[dict[str, Any]] = []
    for rule in rules:
        a_id = int(rule["entitlement_a_id"])
        b_id = int(rule["entitlement_b_id"])
        paired = holders_by_entitlement.get(a_id, set()) & holders_by_entitlement.get(
            b_id, set()
        )
        for user_id in sorted(paired):
            # Уникальность user + пара entitlement (без учёта порядка пары).
            key = (user_id, min(a_id, b_id), max(a_id, b_id))
            if key in seen:
                continue
            seen.add(key)
            user_name, department = users_by_id.get(user_id, ("", ""))
            severity = rule["severity"]
            result.append(
                {
                    "user_name": user_name,
                    "department": department,
                    "entitlement_a": str(rule["entitlement_a"]),
                    "entitlement_b": str(rule["entitlement_b"]),
                    "severity": str(severity) if severity is not None else None,
                }
            )
    return result
