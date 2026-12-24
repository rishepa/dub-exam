"""Аналитика: usage gap, dead access rate, peer group, SoD.

Реализуй функции по контракту из SPEC.md. Все функции принимают `db_path: str`
и возвращают только JSON-сериализуемые dict/list (НЕ sqlite3.Row). Ошибки БД — пусть
прокидываются. Числовые значения приводи к int/float/str явно.
"""

from __future__ import annotations

import datetime as _dt
import math
import sqlite3
import statistics
from typing import Any

# Веса для риск-скоринга выдач (см. risk_ranking).
CRITICALITY_WEIGHT = {"high": 3, "medium": 2, "low": 1}
RISK_WEIGHTS = {"base": 2, "dead": 4, "dormant": 2, "sod": 4, "peer": 1}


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


def usage_gap_report(db_path: str, top_n: int | None = 50) -> list[dict[str, Any]]:
    """Список назначений, отсортированный по «стоимости»/риску (dead в первую очередь,
    далее по criticality, затем по давности last_used_at). Каждый элемент:
      {entitlement, system, account_login, user_name, department, criticality,
       last_used_at (str или None), months_used (int), status}.

    status: "dead" — нет ни одного события; "dormant" — события есть, но ни одного
    месяца с count > 0; "used" — право реально использовалось.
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
    status_rank = {"dead": 0, "dormant": 1, "used": 2}
    items: list[dict[str, Any]] = []
    for row in rows:
        event_count = int(row["event_count"] or 0)
        months_used = int(row["months_used"] or 0)
        if event_count == 0:
            status = "dead"
        elif months_used == 0:
            status = "dormant"
        else:
            status = "used"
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
                "months_used": months_used,
                "status": status,
            }
        )

    def sort_key(item: dict[str, Any]) -> tuple:
        crit = (item["criticality"] or "").lower()
        crit_rank = criticality_rank.get(crit, 3)
        # None/пусто — раньше (право никогда не использовалось), затем по возрастанию даты.
        last_used = item["last_used_at"] or ""
        return (
            status_rank.get(item["status"], 3),
            crit_rank,
            last_used,
            item["user_name"],
            item["entitlement"],
        )

    items.sort(key=sort_key)
    if top_n is None:
        return items
    return items[: max(int(top_n), 0)]


def peer_group_deviations(db_path: str, top_n: int | None = 20) -> list[dict[str, Any]]:
    """Отклонения от медианы группы (department,title) по числу прав.
    Каждый элемент: {user_id, user_name, department, title, rights, group_median,
    group_mean, group_std, deviation, z_score, is_outlier, group_size}.
    Сортировать по убыванию deviation.

    is_outlier = группа не меньше 5 человек и |z_score| >= 2.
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
                "user_id": int(row["user_id"]),
                "user_name": str(row["user_name"]),
                "department": department,
                "title": title,
                "rights": rights,
            }
        )
        groups.setdefault((department, title), []).append(rights)

    # Медиана, среднее и стандартное отклонение по каждой группе.
    group_stats: dict[tuple[str, str], tuple[float, float, float, int]] = {}
    for key, values in groups.items():
        median = float(statistics.median(values)) if values else 0.0
        mean = float(statistics.fmean(values)) if values else 0.0
        std = float(statistics.pstdev(values)) if len(values) > 1 else 0.0
        group_stats[key] = (median, mean, std, len(values))

    result: list[dict[str, Any]] = []
    for user in users:
        key = (user["department"], user["title"])
        median, mean, std, group_size = group_stats.get(key, (0.0, 0.0, 0.0, 0))
        deviation = float(user["rights"]) - median
        z_score = (float(user["rights"]) - mean) / std if std > 0 else 0.0
        result.append(
            {
                "user_id": int(user["user_id"]),
                "user_name": user["user_name"],
                "department": user["department"],
                "title": user["title"],
                "rights": int(user["rights"]),
                "group_median": _number(median),
                "group_mean": round(mean, 2),
                "group_std": round(std, 2),
                "deviation": _number(deviation),
                "z_score": round(z_score, 2),
                "is_outlier": bool(group_size >= 5 and abs(z_score) >= 2.0),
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


def account_hygiene(db_path: str) -> dict[str, Any]:
    """Гигиена учётных записей: активные учётки уволенных, спящие и пустые учётки."""
    conn = _connect(db_path)
    try:
        return {
            "accounts_total": _count(conn, "SELECT COUNT(*) FROM accounts"),
            "accounts_active": _count(
                conn, "SELECT COUNT(*) FROM accounts WHERE status = 'active'"
            ),
            "accounts_disabled": _count(
                conn, "SELECT COUNT(*) FROM accounts WHERE status = 'disabled'"
            ),
            "accounts_without_assignments": _count(
                conn,
                """
                SELECT COUNT(*) FROM accounts a
                WHERE NOT EXISTS (SELECT 1 FROM assignments x WHERE x.account_id = a.id)
                """,
            ),
            "dormant_accounts": _count(
                conn,
                """
                SELECT COUNT(*) FROM accounts a
                WHERE EXISTS (SELECT 1 FROM assignments x WHERE x.account_id = a.id)
                  AND NOT EXISTS (
                      SELECT 1 FROM usage_events ue
                      WHERE ue.account_id = a.id AND ue.count > 0
                  )
                """,
            ),
            "terminated_active_accounts": _count(
                conn,
                """
                SELECT COUNT(*) FROM accounts a
                JOIN users u ON u.id = a.user_id
                WHERE a.status = 'active' AND u.status = 'terminated'
                """,
            ),
            "terminated_users_with_active_accounts": _count(
                conn,
                """
                SELECT COUNT(DISTINCT u.id) FROM accounts a
                JOIN users u ON u.id = a.user_id
                WHERE a.status = 'active' AND u.status = 'terminated'
                """,
            ),
        }
    finally:
        conn.close()


def parse_date(value: Any) -> _dt.date | None:
    """Разобрать дату из распространённых форматов (ISO и русский)."""
    if value is None or value == "":
        return None
    text = str(value).strip()[:10]
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%Y/%m/%d"):
        try:
            return _dt.datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def exception_hygiene(db_path: str, as_of: str | None = None) -> dict[str, Any]:
    """Гигиена исключений: просроченные, без владельца, у уволенного владельца,
    выданные на право, которым пользователь ни разу не воспользовался."""
    reference = as_of or _dt.date.today().isoformat()
    reference_date = parse_date(reference)
    if reference_date is None:
        raise ValueError(f"as_of должен быть датой: {reference}")
    conn = _connect(db_path)
    try:
        rows = conn.execute(
            """
            SELECT e.id AS id, e.user_id AS user_id, e.entitlement_id AS entitlement_id,
                   e.owner_id AS owner_id, e.expires_at AS expires_at,
                   u.name AS user_name, o.name AS owner_name, o.status AS owner_status,
                   en.name AS entitlement, s.name AS system
            FROM exceptions e
            JOIN users u ON u.id = e.user_id
            JOIN entitlements en ON en.id = e.entitlement_id
            JOIN systems s ON s.id = en.system_id
            LEFT JOIN users o ON o.id = e.owner_id
            ORDER BY e.id
            """
        ).fetchall()
        used_pairs = {
            (int(r[0]), int(r[1]))
            for r in conn.execute(
                """
                SELECT DISTINCT a.user_id, ue.entitlement_id
                FROM usage_events ue
                JOIN accounts a ON a.id = ue.account_id
                WHERE ue.count > 0
                """
            )
        }
    finally:
        conn.close()

    expired = without_owner = owner_terminated = on_unused = unparsed = 0
    expired_top: list[dict[str, Any]] = []
    for row in rows:
        expires_at = row["expires_at"]
        expires_date = parse_date(expires_at)
        if expires_at and expires_date is None:
            unparsed += 1
        elif expires_date is not None and expires_date < reference_date:
            expired += 1
            if len(expired_top) < 10:
                expired_top.append(
                    {
                        "user_name": str(row["user_name"]),
                        "entitlement": str(row["entitlement"]),
                        "system": str(row["system"]),
                        "owner_name": str(row["owner_name"]) if row["owner_name"] else None,
                        "expires_at": str(expires_at),
                    }
                )
        if row["owner_id"] is None:
            without_owner += 1
        if row["owner_status"] == "terminated":
            owner_terminated += 1
        if (int(row["user_id"]), int(row["entitlement_id"])) not in used_pairs:
            on_unused += 1

    return {
        "as_of": reference_date.isoformat(),
        "total": len(rows),
        "expired": expired,
        "without_owner": without_owner,
        "owner_terminated": owner_terminated,
        "on_unused": on_unused,
        "unparsed_expiry": unparsed,
        "expired_top": expired_top,
    }


def legacy_roles_report(db_path: str) -> dict[str, Any]:
    """Что происходит с 2800 легаси-ролями: сколько реально назначено и используется."""
    conn = _connect(db_path)
    try:
        total = _count(conn, "SELECT COUNT(*) FROM roles")
        assigned = _count(conn, "SELECT COUNT(DISTINCT role_id) FROM role_assignments")
        assignments = _count(conn, "SELECT COUNT(*) FROM role_assignments")
        users = _count(conn, "SELECT COUNT(DISTINCT user_id) FROM role_assignments")
        multi = _count(
            conn,
            """
            SELECT COUNT(*) FROM (
                SELECT user_id FROM role_assignments
                GROUP BY user_id HAVING COUNT(DISTINCT role_id) > 1
            )
            """,
        )
        twins = _count(conn, "SELECT COUNT(*) FROM roles WHERE name LIKE 'ROLE_%_BASE_%'")
        tmp = _count(conn, "SELECT COUNT(*) FROM roles WHERE name LIKE '%TMP%'")
        duplicate_names = _count(
            conn,
            """
            SELECT COUNT(*) FROM (
                SELECT name FROM roles GROUP BY name HAVING COUNT(*) > 1
            )
            """,
        )
    finally:
        conn.close()

    unused = total - assigned
    return {
        "total_roles": total,
        "assigned_roles": assigned,
        "unused_roles": unused,
        "unused_share": (float(unused) / float(total)) if total else 0.0,
        "role_assignments": assignments,
        "users_with_roles": users,
        "users_with_multiple_roles": multi,
        "avg_roles_per_user": (float(assignments) / float(users)) if users else 0.0,
        "twin_roles": twins,
        "tmp_roles": tmp,
        "duplicate_role_names": duplicate_names,
    }


def risk_ranking(db_path: str, top_n: int | None = 10) -> list[dict[str, Any]]:
    """Топ выдач по риск-оценке.

    score = base * вес(критичность) + штраф за отсутствие использования
            + штраф за SoD + штраф за отклонение от группы.
    Веса заданы в RISK_WEIGHTS, их легко обосновать и изменить.
    """
    conn = _connect(db_path)
    try:
        rows = conn.execute(
            """
            SELECT
                a.user_id AS user_id, u.name AS user_name, u.department AS department,
                e.id AS entitlement_id, e.name AS entitlement, s.name AS system,
                e.criticality AS criticality,
                COALESCE(ue.event_count, 0) AS event_count,
                COALESCE(ue.months_used, 0) AS months_used
            FROM assignments x
            JOIN accounts a ON a.id = x.account_id
            JOIN users u ON u.id = a.user_id
            JOIN entitlements e ON e.id = x.entitlement_id
            JOIN systems s ON s.id = e.system_id
            LEFT JOIN (
                SELECT
                    account_id, entitlement_id, COUNT(*) AS event_count,
                    COUNT(DISTINCT CASE WHEN count > 0 THEN window_start END) AS months_used
                FROM usage_events
                GROUP BY account_id, entitlement_id
            ) ue
              ON ue.account_id = x.account_id
             AND ue.entitlement_id = x.entitlement_id
            """
        ).fetchall()

        holders: dict[int, set[int]] = {}
        for user_id, entitlement_id in conn.execute(
            """
            SELECT DISTINCT a.user_id, x.entitlement_id
            FROM accounts a JOIN assignments x ON x.account_id = a.id
            """
        ):
            holders.setdefault(int(entitlement_id), set()).add(int(user_id))
        rules = [
            (int(row[0]), int(row[1]))
            for row in conn.execute("SELECT entitlement_a, entitlement_b FROM sod_rules")
        ]
    finally:
        conn.close()

    # Права, которые держат оба конца SoD-пары.
    sod_flags: set[tuple[int, int]] = set()
    for a_id, b_id in rules:
        for user_id in holders.get(a_id, set()) & holders.get(b_id, set()):
            sod_flags.add((user_id, a_id))
            sod_flags.add((user_id, b_id))

    outlier_users = {
        int(item["user_id"])
        for item in peer_group_deviations(db_path, top_n=None)
        if item.get("is_outlier") and item.get("user_id") is not None
    }

    ranked: list[dict[str, Any]] = []
    for row in rows:
        user_id = int(row["user_id"])
        entitlement_id = int(row["entitlement_id"])
        event_count = int(row["event_count"] or 0)
        months_used = int(row["months_used"] or 0)
        if event_count == 0:
            status = "dead"
        elif months_used == 0:
            status = "dormant"
        else:
            status = "used"

        criticality = (row["criticality"] or "").lower()
        crit_weight = CRITICALITY_WEIGHT.get(criticality, 1)
        score = RISK_WEIGHTS["base"] * crit_weight
        reasons: list[str] = []

        if status == "dead":
            score += RISK_WEIGHTS["dead"]
            reasons.append("нет событий использования")
        elif status == "dormant":
            score += RISK_WEIGHTS["dormant"]
            reasons.append("нет фактического использования")

        if (user_id, entitlement_id) in sod_flags:
            score += RISK_WEIGHTS["sod"]
            reasons.append("участвует в SoD-конфликте")
        if user_id in outlier_users:
            score += RISK_WEIGHTS["peer"]
            reasons.append("прав больше медианы группы")
        if crit_weight >= 3:
            reasons.append("высокая критичность")

        ranked.append(
            {
                "user_id": user_id,
                "entitlement_id": entitlement_id,
                "user_name": str(row["user_name"]),
                "department": str(row["department"]),
                "entitlement": str(row["entitlement"]),
                "system": str(row["system"]),
                "criticality": (
                    str(row["criticality"]) if row["criticality"] is not None else None
                ),
                "status": status,
                "score": int(score),
                "reasons": reasons,
            }
        )

    ranked.sort(key=lambda item: (-int(item["score"]), item["user_name"], item["entitlement"]))

    # Одно право у одного человека могло прийти через разные учётки — схлопываем.
    # Ключ по id, а не по ФИО: тёзки — это разные люди.
    unique: list[dict[str, Any]] = []
    seen: set[tuple[int, int]] = set()
    for item in ranked:
        key = (int(item["user_id"]), int(item["entitlement_id"]))
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)

    if top_n is None:
        return unique
    return unique[: max(int(top_n), 0)]


def savings_estimate(db_path: str, cost_per_entitlement: float) -> dict[str, Any]:
    """Оценка годовой экономии, если отозвать все неиспользуемые выдачи.

    Стоимость задаёт пользователь (--cost-per-entitlement), ничего не выдумываем.
    """
    cost = float(cost_per_entitlement)
    if not math.isfinite(cost):
        raise ValueError("cost_per_entitlement должен быть конечным числом")
    if cost < 0:
        raise ValueError("cost_per_entitlement не может быть отрицательным")
    conn = _connect(db_path)
    try:
        dead = _dead_access(conn)
    finally:
        conn.close()
    annual_savings = float(dead["dead"]) * cost
    if not math.isfinite(annual_savings):
        raise ValueError(
            "стоимость слишком велика: оценка экономии не помещается "
            "в число с плавающей точкой"
        )
    return {
        "cost_per_entitlement": cost,
        "dead_assignments": int(dead["dead"]),
        "annual_savings": annual_savings,
    }


def dead_access_by_department(db_path: str) -> list[dict[str, Any]]:
    """Доля неиспользуемых выдач по отделам (для графика в отчёте)."""
    conn = _connect(db_path)
    try:
        rows = conn.execute(
            """
            SELECT
                u.department AS department,
                COUNT(*) AS total,
                SUM(CASE WHEN ue.account_id IS NULL THEN 1 ELSE 0 END) AS dead
            FROM assignments x
            JOIN accounts a ON a.id = x.account_id
            JOIN users u ON u.id = a.user_id
            LEFT JOIN (
                SELECT DISTINCT account_id, entitlement_id FROM usage_events
            ) ue
              ON ue.account_id = x.account_id
             AND ue.entitlement_id = x.entitlement_id
            GROUP BY u.department
            ORDER BY dead DESC, u.department
            """
        ).fetchall()
    finally:
        conn.close()

    result: list[dict[str, Any]] = []
    for row in rows:
        total = int(row["total"] or 0)
        dead = int(row["dead"] or 0)
        result.append(
            {
                "department": str(row["department"]),
                "total": total,
                "dead": dead,
                "rate": (float(dead) / float(total)) if total else 0.0,
            }
        )
    return result


def department_profiles(db_path: str) -> list[dict[str, Any]]:
    """Сводка по отделам: организационная структура и сильные аномалии.

    Для каждого отдела собирает численность и состав (должности, филиалы,
    руководители, годы приёма), неиспользуемые выдачи, выбросы относительно
    группы, SoD-конфликты, активные учётки уволенных и топ рисковых выдач.
    """
    conn = _connect(db_path)
    try:
        user_rows = conn.execute(
            """
            SELECT id, name, department, title, branch, manager_id, status, hire_date
            FROM users
            ORDER BY department, id
            """
        ).fetchall()
        dead_rows = conn.execute(
            """
            SELECT
                u.department AS department,
                COUNT(*) AS total,
                SUM(CASE WHEN ue.account_id IS NULL THEN 1 ELSE 0 END) AS dead,
                SUM(
                    CASE WHEN ue.account_id IS NULL
                              AND LOWER(COALESCE(e.criticality, '')) = 'high'
                         THEN 1 ELSE 0 END
                ) AS dead_high
            FROM assignments x
            JOIN accounts a ON a.id = x.account_id
            JOIN users u ON u.id = a.user_id
            JOIN entitlements e ON e.id = x.entitlement_id
            LEFT JOIN (
                SELECT DISTINCT account_id, entitlement_id FROM usage_events
            ) ue
              ON ue.account_id = x.account_id
             AND ue.entitlement_id = x.entitlement_id
            GROUP BY u.department
            """
        ).fetchall()
        terminated_rows = conn.execute(
            """
            SELECT u.department AS department, COUNT(*) AS cnt
            FROM accounts a
            JOIN users u ON u.id = a.user_id
            WHERE u.status = 'terminated' AND a.status = 'active'
            GROUP BY u.department
            """
        ).fetchall()
    finally:
        conn.close()

    users_by_id: dict[int, sqlite3.Row] = {
        int(row["id"]): row for row in user_rows
    }
    profiles: dict[str, dict[str, Any]] = {}

    def ensure(department: str) -> dict[str, Any]:
        profile = profiles.get(department)
        if profile is None:
            profile = {
                "department": department,
                "headcount": 0,
                "active": 0,
                "terminated": 0,
                "titles": [],
                "branches": [],
                "managers": [],
                "without_manager": 0,
                "hire_period": None,
                "assignments_total": 0,
                "dead_assignments": 0,
                "dead_rate": 0.0,
                "dead_high_criticality": 0,
                "terminated_active_accounts": 0,
                "peer_outliers": [],
                "sod_conflicts": [],
                "top_risks": [],
            }
            profiles[department] = profile
        return profile

    title_counts: dict[str, dict[str, int]] = {}
    branch_counts: dict[str, dict[str, int]] = {}
    manager_reports: dict[str, dict[int, int]] = {}
    hire_years: dict[str, list[str]] = {}

    for row in user_rows:
        department = str(row["department"])
        profile = ensure(department)
        profile["headcount"] += 1
        status = str(row["status"] or "")
        if status == "active":
            profile["active"] += 1
        elif status == "terminated":
            profile["terminated"] += 1

        title = str(row["title"] or "")
        if title:
            per_dept = title_counts.setdefault(department, {})
            per_dept[title] = per_dept.get(title, 0) + 1
        branch = str(row["branch"] or "")
        if branch:
            per_dept = branch_counts.setdefault(department, {})
            per_dept[branch] = per_dept.get(branch, 0) + 1
        hire_date = row["hire_date"]
        if hire_date:
            year = str(hire_date)[:4]
            if len(year) == 4 and year.isdigit():
                hire_years.setdefault(department, []).append(year)

        manager_id = row["manager_id"]
        if manager_id is None:
            profile["without_manager"] += 1
        else:
            manager_counts = manager_reports.setdefault(department, {})
            mid = int(manager_id)
            manager_counts[mid] = manager_counts.get(mid, 0) + 1

    for row in dead_rows:
        department = str(row["department"])
        profile = ensure(department)
        total = int(row["total"] or 0)
        dead = int(row["dead"] or 0)
        profile["assignments_total"] = total
        profile["dead_assignments"] = dead
        profile["dead_rate"] = (float(dead) / float(total)) if total else 0.0
        profile["dead_high_criticality"] = int(row["dead_high"] or 0)

    for row in terminated_rows:
        department = str(row["department"])
        profile = ensure(department)
        profile["terminated_active_accounts"] = int(row["cnt"] or 0)

    for department, profile in profiles.items():
        profile["titles"] = [
            {"title": title, "count": count}
            for title, count in sorted(
                title_counts.get(department, {}).items(),
                key=lambda pair: (-pair[1], pair[0]),
            )
        ]
        profile["branches"] = [
            {"branch": branch, "count": count}
            for branch, count in sorted(
                branch_counts.get(department, {}).items(),
                key=lambda pair: (-pair[1], pair[0]),
            )
        ]
        managers: list[dict[str, Any]] = []
        for manager_id, reports in sorted(
            manager_reports.get(department, {}).items(),
            key=lambda pair: (-pair[1], pair[0]),
        ):
            manager = users_by_id.get(manager_id)
            if manager is None:
                continue
            managers.append(
                {
                    "user_id": manager_id,
                    "name": str(manager["name"]),
                    "title": str(manager["title"] or ""),
                    "reports": int(reports),
                }
            )
        profile["managers"] = managers
        years = hire_years.get(department, [])
        if years:
            profile["hire_period"] = {"min": min(years), "max": max(years)}

    for item in peer_group_deviations(db_path, top_n=None):
        if not item.get("is_outlier"):
            continue
        department = str(item.get("department") or "")
        dept_profile = profiles.get(department)
        if dept_profile is None:
            continue
        dept_profile["peer_outliers"].append(
            {
                "user_name": str(item.get("user_name") or ""),
                "title": str(item.get("title") or ""),
                "rights": int(item.get("rights") or 0),
                "group_median": item.get("group_median"),
                "deviation": item.get("deviation"),
                "z_score": item.get("z_score"),
                "group_size": int(item.get("group_size") or 0),
            }
        )

    for item in sod_violations(db_path):
        department = str(item.get("department") or "")
        dept_profile = profiles.get(department)
        if dept_profile is None:
            continue
        dept_profile["sod_conflicts"].append(
            {
                "user_name": str(item.get("user_name") or ""),
                "entitlement_a": str(item.get("entitlement_a") or ""),
                "entitlement_b": str(item.get("entitlement_b") or ""),
                "severity": (
                    str(item.get("severity")) if item.get("severity") is not None else None
                ),
            }
        )

    for item in risk_ranking(db_path, top_n=None):
        department = str(item.get("department") or "")
        dept_profile = profiles.get(department)
        if dept_profile is None or len(dept_profile["top_risks"]) >= 5:
            continue
        dept_profile["top_risks"].append(
            {
                "user_name": str(item.get("user_name") or ""),
                "entitlement": str(item.get("entitlement") or ""),
                "system": str(item.get("system") or ""),
                "score": int(item.get("score") or 0),
                "criticality": item.get("criticality"),
                "reasons": [str(reason) for reason in (item.get("reasons") or [])],
            }
        )

    result = list(profiles.values())
    result.sort(
        key=lambda profile: (
            -float(profile["dead_rate"]),
            -int(profile["headcount"]),
            str(profile["department"]),
        )
    )
    return result


def usage_trends(db_path: str, top_n: int = 20) -> dict[str, Any]:
    """Динамика использования за окно наблюдения.

    Сравниваем сумму count в первой и второй половине окна:
      dead     — нет ни одного события;
      dormant  — события есть, но ни одного месяца с count > 0;
      fading   — во второй половине использований не было вовсе;
      declining — вторая половина меньше половины первой;
      active   — остальные.

    Возвращает {"months": int, "counts": {...}, "fading_top": [...]}.
    """
    empty = {
        "months": 0,
        "counts": {"dead": 0, "dormant": 0, "fading": 0, "declining": 0, "active": 0},
        "fading_top": [],
    }
    conn = _connect(db_path)
    try:
        months = [
            str(row[0])
            for row in conn.execute(
                "SELECT DISTINCT window_start FROM usage_events ORDER BY window_start"
            )
        ]
        if not months:
            return empty
        mid = months[len(months) // 2 - 1] if len(months) >= 2 else months[0]
        rows = conn.execute(
            """
            SELECT
                u.name AS user_name, u.department AS department,
                e.name AS entitlement, s.name AS system, e.criticality AS criticality,
                COUNT(ue.id) AS event_rows,
                SUM(CASE WHEN ue.count > 0 THEN 1 ELSE 0 END) AS months_used,
                COALESCE(SUM(ue.count), 0) AS total_count,
                MAX(CASE WHEN ue.count > 0 THEN ue.window_start END) AS last_used_month,
                COALESCE(SUM(CASE WHEN ue.window_start <= ? THEN ue.count ELSE 0 END), 0) AS first_half,
                COALESCE(SUM(CASE WHEN ue.window_start > ? THEN ue.count ELSE 0 END), 0) AS second_half
            FROM assignments x
            JOIN accounts a ON a.id = x.account_id
            JOIN users u ON u.id = a.user_id
            JOIN entitlements e ON e.id = x.entitlement_id
            JOIN systems s ON s.id = e.system_id
            LEFT JOIN usage_events ue
              ON ue.account_id = x.account_id
             AND ue.entitlement_id = x.entitlement_id
            GROUP BY x.id
            """,
            (mid, mid),
        ).fetchall()
    finally:
        conn.close()

    criticality_rank = {"high": 0, "medium": 1, "low": 2}
    month_index = {month: index for index, month in enumerate(months)}
    max_index = len(months) - 1
    counts = {"dead": 0, "dormant": 0, "fading": 0, "declining": 0, "active": 0}
    fading: list[dict[str, Any]] = []

    for row in rows:
        event_rows = int(row["event_rows"] or 0)
        months_used = int(row["months_used"] or 0)
        first = int(row["first_half"] or 0)
        second = int(row["second_half"] or 0)

        if event_rows == 0:
            status = "dead"
        elif months_used == 0:
            status = "dormant"
        elif second == 0 and first > 0:
            status = "fading"
        elif first > 0 and second * 2 < first:
            status = "declining"
        else:
            status = "active"
        counts[status] += 1

        if status in ("fading", "declining"):
            last_month = row["last_used_month"]
            months_since = (
                max_index - month_index.get(str(last_month), max_index)
                if last_month
                else max_index
            )
            criticality = str(row["criticality"] or "")
            fading.append(
                {
                    "user_name": str(row["user_name"]),
                    "department": str(row["department"]),
                    "entitlement": str(row["entitlement"]),
                    "system": str(row["system"]),
                    "criticality": criticality or None,
                    "months_used": months_used,
                    "months_since_last_use": months_since,
                    "first_half": first,
                    "second_half": second,
                    "status": status,
                }
            )

    fading.sort(
        key=lambda item: (
            -int(item["months_since_last_use"]),
            criticality_rank.get((item["criticality"] or "").lower(), 3),
            item["user_name"],
            item["entitlement"],
        )
    )
    return {"months": len(months), "counts": counts, "fading_top": fading[:top_n]}


def monthly_activity(db_path: str) -> list[dict[str, Any]]:
    """Активность по месяцам окна наблюдения.

    Возвращает список {"month", "events", "used_assignments", "accounts"}:
    суммарное число событий использования, сколько выдач хоть раз использовалось
    в этом месяце и сколько разных учётных записей было активно. Нужен для
    графика динамики в отчёте; порядок — по возрастанию месяца.
    """
    conn = _connect(db_path)
    try:
        rows = conn.execute(
            """
            SELECT
                window_start AS month,
                COALESCE(SUM(count), 0) AS events,
                SUM(CASE WHEN count > 0 THEN 1 ELSE 0 END) AS used_assignments,
                COUNT(DISTINCT CASE WHEN count > 0 THEN account_id END) AS accounts
            FROM usage_events
            GROUP BY window_start
            ORDER BY window_start
            """
        ).fetchall()
    finally:
        conn.close()
    return [
        {
            "month": str(row["month"]),
            "events": int(row["events"] or 0),
            "used_assignments": int(row["used_assignments"] or 0),
            "accounts": int(row["accounts"] or 0),
        }
        for row in rows
    ]


def what_if_revoke_dead(db_path: str) -> dict[str, Any]:
    """Что изменится, если отозвать все неиспользуемые выдачи (без реального отзыва)."""
    not_used = """
        NOT EXISTS (
            SELECT 1 FROM usage_events ue
            WHERE ue.account_id = x.account_id
              AND ue.entitlement_id = x.entitlement_id
        )
    """
    conn = _connect(db_path)
    try:
        total = _count(conn, "SELECT COUNT(*) FROM assignments")
        dead = _count(conn, f"SELECT COUNT(*) FROM assignments x WHERE {not_used}")
        dead_high = _count(
            conn,
            f"""
            SELECT COUNT(*) FROM assignments x
            JOIN entitlements e ON e.id = x.entitlement_id
            WHERE e.criticality = 'high' AND {not_used}
            """,
        )
        affected_users = _count(
            conn,
            f"""
            SELECT COUNT(DISTINCT a.user_id)
            FROM assignments x JOIN accounts a ON a.id = x.account_id
            WHERE {not_used}
            """,
        )
        users_with_assignments = _count(
            conn,
            "SELECT COUNT(DISTINCT a.user_id) FROM assignments x JOIN accounts a ON a.id = x.account_id",
        )
        users_with_used = _count(
            conn,
            """
            SELECT COUNT(*) FROM (
                SELECT a.user_id
                FROM assignments x JOIN accounts a ON a.id = x.account_id
                WHERE EXISTS (
                    SELECT 1 FROM usage_events ue
                    WHERE ue.account_id = x.account_id
                      AND ue.entitlement_id = x.entitlement_id
                )
                GROUP BY a.user_id
            )
            """,
        )
        accounts_with_assignments = _count(
            conn,
            "SELECT COUNT(DISTINCT account_id) FROM assignments",
        )
        accounts_with_used = _count(
            conn,
            """
            SELECT COUNT(*) FROM (
                SELECT x.account_id
                FROM assignments x
                WHERE EXISTS (
                    SELECT 1 FROM usage_events ue
                    WHERE ue.account_id = x.account_id
                      AND ue.entitlement_id = x.entitlement_id
                )
                GROUP BY x.account_id
            )
            """,
        )
    finally:
        conn.close()

    return {
        "total_assignments": total,
        "dead_assignments": dead,
        "remaining_assignments": total - dead,
        "dead_high_criticality": dead_high,
        "affected_users": affected_users,
        "users_losing_all_access": users_with_assignments - users_with_used,
        "accounts_becoming_empty": accounts_with_assignments - accounts_with_used,
    }


def sod_candidates(
    db_path: str, min_users: int = 5, top_n: int = 10
) -> list[dict[str, Any]]:
    """Пары критичных прав, которые часто встречаются вместе, но не описаны правилом SoD.

    lift = фактическая совместная встречаемость / ожидаемая при независимости.
    """
    conn = _connect(db_path)
    try:
        entitlements = conn.execute(
            """
            SELECT e.id AS id, e.name AS name, s.name AS system, e.criticality AS criticality
            FROM entitlements e JOIN systems s ON s.id = e.system_id
            WHERE e.criticality IN ('high', 'critical')
            ORDER BY e.id
            """
        ).fetchall()
        holders: dict[int, set[int]] = {}
        for user_id, entitlement_id in conn.execute(
            """
            SELECT DISTINCT a.user_id, x.entitlement_id
            FROM accounts a JOIN assignments x ON x.account_id = a.id
            """
        ):
            holders.setdefault(int(entitlement_id), set()).add(int(user_id))
        rules = {
            (min(int(a), int(b)), max(int(a), int(b)))
            for a, b in conn.execute("SELECT entitlement_a, entitlement_b FROM sod_rules")
        }
    finally:
        conn.close()

    info = {
        int(row["id"]): (
            str(row["name"]),
            str(row["system"]),
            str(row["criticality"] or ""),
        )
        for row in entitlements
    }
    ids = sorted(info)
    total_users = len({user for users in holders.values() for user in users})

    candidates: list[dict[str, Any]] = []
    for i, a_id in enumerate(ids):
        for b_id in ids[i + 1 :]:
            if (a_id, b_id) in rules:
                continue
            both = holders.get(a_id, set()) & holders.get(b_id, set())
            if len(both) < min_users:
                continue
            expected = (
                float(len(holders.get(a_id, set())))
                * float(len(holders.get(b_id, set())))
                / float(total_users)
                if total_users
                else 0.0
            )
            lift = float(len(both)) / expected if expected > 0 else 0.0
            candidates.append(
                {
                    "entitlement_a": info[a_id][0],
                    "entitlement_b": info[b_id][0],
                    "system_a": info[a_id][1],
                    "system_b": info[b_id][1],
                    "users": len(both),
                    "lift": round(lift, 2),
                    "severity": (
                        "high"
                        if "high" in (info[a_id][2], info[b_id][2])
                        else "medium"
                    ),
                }
            )

    candidates.sort(
        key=lambda item: (
            -float(item["lift"]),
            -int(item["users"]),
            item["entitlement_a"],
            item["entitlement_b"],
        )
    )
    return candidates[: max(int(top_n), 0)]
