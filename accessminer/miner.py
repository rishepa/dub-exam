"""Role mining: частые наборы прав (Apriori) → жадный отбор ролей по MDL.

Реализуй по контракту из docstrings и SPEC.md. Только stdlib. Детерминированно:
одинаковый вход -> одинаковый выход (никакого случайного выбора, строгая сортировка).
"""

from __future__ import annotations

import sqlite3
from typing import Any


def effective_access(db_path: str) -> dict[int, frozenset[int]]:
    """Пользовательский доступ: user_id -> frozenset(entitlement_id).

    Это union по ВСЕМ учёткам пользователя (accounts) и ВСЕМ его назначениям
    (assignments), без фильтрации по статусу: «кто чем реально обладает».
    Пользователи без доступа не включаются.
    """
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(
            """
            SELECT a.user_id AS user_id, x.entitlement_id AS entitlement_id
            FROM accounts a
            JOIN assignments x ON x.account_id = a.id
            """
        ).fetchall()
    finally:
        conn.close()

    access: dict[int, set[int]] = {}
    for user_id, entitlement_id in rows:
        access.setdefault(int(user_id), set()).add(int(entitlement_id))
    return {
        user_id: frozenset(entitlements)
        for user_id, entitlements in access.items()
        if entitlements
    }


def apriori(
    transactions: dict[int, frozenset[int]], min_support: int
) -> list[dict[str, Any]]:
    """Частые наборы прав размером >= 2 (классический Apriori по уровням).

    min_support — минимальное ЧИСЛО пользователей (абсолютное), чей набор содержит
    набор целиком. Возвращает список dict:
      {"items": frozenset[int], "support": int, "users": list[int] (отсортирован)}
    Отсортирован по (support убыв., размер убыв., items по возрастанию).
    """
    if min_support <= 0:
        min_support = 1

    # item -> множество пользователей, у которых есть этот item.
    users_by_item: dict[int, set[int]] = {}
    for user_id, items in transactions.items():
        for item in items:
            users_by_item.setdefault(item, set()).add(user_id)

    # Уровень 1: частые отдельные items (нужны для генерации уровня 2).
    frequent_items = [
        item
        for item, users in users_by_item.items()
        if len(users) >= min_support
    ]
    current: list[tuple[int, ...]] = [(item,) for item in sorted(frequent_items)]
    current_set: set[tuple[int, ...]] = set(current)

    result: list[dict[str, Any]] = []

    k = 2
    while current:
        # Генерация кандидатов: объединяем частые (k-1)-наборы с общим префиксом
        # длиной k-2. current отсортирован, поэтому пары также детерминированы.
        groups: dict[tuple[int, ...], list[tuple[int, ...]]] = {}
        for itemset in current:
            groups.setdefault(itemset[: k - 2], []).append(itemset)

        candidates: list[tuple[int, ...]] = []
        for prefix in sorted(groups):
            group = groups[prefix]
            for i in range(len(group)):
                for j in range(i + 1, len(group)):
                    candidate = group[i] + (group[j][-1],)
                    # Apriori-отсечение: все (k-1)-подмножества должны быть частыми.
                    if k > 2:
                        if any(
                            candidate[:idx] + candidate[idx + 1 :] not in current_set
                            for idx in range(k)
                        ):
                            continue
                    candidates.append(candidate)

        next_frequent: list[tuple[int, ...]] = []
        for candidate in candidates:
            users = set(users_by_item[candidate[0]])
            for item in candidate[1:]:
                users &= users_by_item[item]
                if len(users) < min_support:
                    break
            support = len(users)
            if support < min_support:
                continue
            next_frequent.append(candidate)
            result.append(
                {
                    "items": frozenset(candidate),
                    "support": support,
                    "users": sorted(users),
                }
            )

        current = sorted(next_frequent)
        current_set = set(current)
        k += 1

    result.sort(
        key=lambda entry: (
            -entry["support"],
            -len(entry["items"]),
            tuple(sorted(entry["items"])),
        )
    )
    return result


def role_hierarchy(roles: list[dict[str, Any]]) -> dict[str, Any]:
    """Иерархия найденных ролей по включению наборов прав.

    Для каждой роли ищется минимальная роль-надмножество. Роль считается
    избыточной, если её пользователи и права уже покрыты родителем.
    Возвращает {"edges", "roots", "redundant_roles", "redundant_indexes", "parents"}.
    """
    items = [set(role["items"]) for role in roles]
    users = [set(role["users"]) for role in roles]

    parents: list[int | None] = []
    for i, own in enumerate(items):
        best: int | None = None
        best_size: int | None = None
        for j, other in enumerate(items):
            if i == j or not own < other:
                continue
            size = len(other)
            if best_size is None or size < best_size or (size == best_size and best is not None and j < best):
                best, best_size = j, size
        parents.append(best)

    redundant = [
        index
        for index, parent in enumerate(parents)
        if parent is not None and users[index] <= users[parent]
    ]
    return {
        "edges": sum(1 for parent in parents if parent is not None),
        "roots": sum(1 for parent in parents if parent is None),
        "redundant_roles": len(redundant),
        "redundant_indexes": redundant,
        "parents": parents,
    }


def mine_roles(
    db_path: str,
    min_support: int = 15,
    min_role_size: int = 2,
    min_users: int = 10,
) -> dict[str, Any]:
    """Жадный отбор ролей по MDL-критерию (минимизация стоимости описания).

    Алгоритм:
      1) trans = effective_access(db_path).
      2) itemsets = apriori(trans, min_support), отфильтровать size >= min_role_size.
      3) Отсортировать itemsets по (support убыв., size убыв., items по возр.).
      4) covered = set(); roles = []. Для каждого itemset в этом порядке:
           users = [u for u in trans if itemset <= trans[u]]  (>= min_users, иначе пропуск)
           new = {(u, p) for u in users for p in itemset} - covered
           if not new: пропустить (роль избыточна)
           cost_delta = (len(users) + len(itemset)) - len(new)
           if cost_delta < 0: добавить роль {items, users, support}, covered |= new
         (роль выгодна, если экономия на непокрытых парах больше стоимости её описания).
      5) total_pairs = {(u,p) for u,items in trans.items() for p in items}.
         exceptions = sorted(total_pairs - covered)  -> список [user_id, ent_id].
      6) metrics = role_model_metrics(db_path, roles, exceptions) (из metrics.py).

    Возвращает:
      {
        "roles": [{"items": [int] (sorted), "users": [int] (sorted), "support": int}, ...],
        "exceptions": [[user_id, ent_id], ...],
        "metrics": {...}  # из metrics.role_model_metrics
      }
    """
    from .metrics import role_model_metrics

    transactions = effective_access(db_path)

    itemsets = [
        entry
        for entry in apriori(transactions, min_support)
        if len(entry["items"]) >= min_role_size
    ]
    itemsets.sort(
        key=lambda entry: (
            -entry["support"],
            -len(entry["items"]),
            tuple(sorted(entry["items"])),
        )
    )

    covered: set[tuple[int, int]] = set()
    roles: list[dict[str, Any]] = []

    for entry in itemsets:
        items = entry["items"]
        users = sorted(
            user_id
            for user_id, user_items in transactions.items()
            if items <= user_items
        )
        if len(users) < min_users:
            continue

        new = {(user_id, perm) for user_id in users for perm in items} - covered
        if not new:
            continue

        cost_delta = (len(users) + len(items)) - len(new)
        if cost_delta < 0:
            roles.append(
                {
                    "items": sorted(items),
                    "users": users,
                    "support": int(entry["support"]),
                }
            )
            covered |= new

    total_pairs = {
        (user_id, perm)
        for user_id, user_items in transactions.items()
        for perm in user_items
    }
    exceptions = [list(pair) for pair in sorted(total_pairs - covered)]

    metrics = role_model_metrics(db_path, roles, exceptions)
    hierarchy = role_hierarchy(roles)
    return {
        "roles": roles,
        "exceptions": exceptions,
        "metrics": metrics,
        "hierarchy": hierarchy,
    }
