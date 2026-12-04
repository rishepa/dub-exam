"""Метрики качества модели ролей — всегда считаются вместе (см. SPEC.md).

Реализуй по docstrings. Только stdlib. Значения — JSON-сериализуемые (int/float/str/None).
"""

from __future__ import annotations

import sqlite3
from typing import Any

from .analytics import dead_access_rate


def usage_set(db_path: str) -> dict[int, frozenset[int]]:
    """user_id -> frozenset(entitlement_id), которые пользователь РЕАЛЬНО использовал
    (есть usage_event с count > 0, через его учётки)."""
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(
            """
            SELECT DISTINCT a.user_id AS user_id, ue.entitlement_id AS entitlement_id
            FROM usage_events ue
            JOIN accounts a ON a.id = ue.account_id
            WHERE ue.count > 0
            """
        ).fetchall()
    finally:
        conn.close()

    used: dict[int, set[int]] = {}
    for user_id, entitlement_id in rows:
        used.setdefault(int(user_id), set()).add(int(entitlement_id))
    return {
        user_id: frozenset(entitlements)
        for user_id, entitlements in used.items()
        if entitlements
    }


def role_model_metrics(
    db_path: str, roles: list[dict[str, Any]], exceptions: list[list[int]]
) -> dict[str, Any]:
    """Метрики качества модели ролей.

    roles: список {"items": [ent_id...], "users": [user_id...]}.
    exceptions: список [user_id, ent_id] — доступ вне ролей (нуждается в обосновании).

    Расчёт (точные формулы):
      - total_pairs    = число пар (user,ent) фактического доступа (effective_access).
      - covered_pairs  = пары, покрытые хотя бы одной ролью.
      - coverage       = covered_pairs / total_pairs (0..1; 0.0 если total==0).
      - role_count     = len(roles).
      - exception_count = len(exceptions).
      - total_role_perm_edges = sum(len(r["items"]) for r in roles).
      - excess_edges   = число рёбер (role, perm), где НИ один пользователь роли
                         не использовал это право (по usage_set).
      - excess         = excess_edges / total_role_perm_edges (0..1; 0.0 если 0).
      - mdl_score      = sum(len(r["users"]) + len(r["items"]) for r in roles)
                         + exception_count  (меньше = лучше).
      - dead_access_rate = из analytics.dead_access_rate(db_path)["rate"].

    Возвращает dict с ключами: coverage, excess, role_count, exception_count,
    mdl_score, dead_access_rate, total_pairs, covered_pairs, total_role_perm_edges,
    excess_edges.
    """
    from .miner import effective_access

    access = effective_access(db_path)
    used = usage_set(db_path)

    total_pairs = sum(len(entitlements) for entitlements in access.values())

    covered: set[tuple[int, int]] = set()
    for role in roles:
        role_users = role["users"]
        role_items = role["items"]
        for user_id in role_users:
            for entitlement_id in role_items:
                covered.add((int(user_id), int(entitlement_id)))
    # Учитываем только реально существующие пары фактического доступа, чтобы
    # coverage гарантированно оставалась в [0, 1].
    covered_pairs = sum(
        1
        for user_id, entitlement_id in covered
        if entitlement_id in access.get(user_id, frozenset())
    )

    coverage = float(covered_pairs) / float(total_pairs) if total_pairs else 0.0
    role_count = len(roles)
    exception_count = len(exceptions)

    total_role_perm_edges = sum(len(role["items"]) for role in roles)
    excess_edges = 0
    for role in roles:
        role_users = role["users"]
        for entitlement_id in role["items"]:
            entitlement_id = int(entitlement_id)
            if not any(
                entitlement_id in used.get(int(user_id), frozenset())
                for user_id in role_users
            ):
                excess_edges += 1

    excess = (
        float(excess_edges) / float(total_role_perm_edges)
        if total_role_perm_edges
        else 0.0
    )
    mdl_score = (
        sum(len(role["users"]) + len(role["items"]) for role in roles)
        + exception_count
    )
    dead_rate = float(dead_access_rate(db_path)["rate"])

    return {
        "coverage": coverage,
        "excess": excess,
        "role_count": int(role_count),
        "exception_count": int(exception_count),
        "mdl_score": int(mdl_score),
        "dead_access_rate": dead_rate,
        "total_pairs": int(total_pairs),
        "covered_pairs": int(covered_pairs),
        "total_role_perm_edges": int(total_role_perm_edges),
        "excess_edges": int(excess_edges),
    }
