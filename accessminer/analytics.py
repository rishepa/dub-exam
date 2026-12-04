"""Аналитика: usage gap, dead access rate, peer group, SoD.

Реализуй функции по контракту из SPEC.md. Все функции принимают `db_path: str`
и возвращают только JSON-сериализуемые dict/list (НЕ sqlite3.Row). Ошибки БД — пусть
прокидываются. Числовые значения приводи к int/float/str явно.
"""

from __future__ import annotations

from typing import Any


def summary_numbers(db_path: str) -> dict[str, Any]:
    """Ключевые цифры для Акта 1: сотрудники, системы, роли, выдач, доля «никогда не
    использованных». Пример ключей:
      num_employees, num_active_employees, num_terminated_employees,
      num_systems, num_roles, num_entitlements, num_assignments,
      dead_access_rate (float), num_dead_assignments, num_total_assignments.
    """
    raise NotImplementedError


def dead_access_rate(db_path: str) -> dict[str, Any]:
    """Доля назначений без единого usage event. Возвращает
    {"total": int, "dead": int, "rate": float}.
    """
    raise NotImplementedError


def usage_gap_report(db_path: str, top_n: int = 50) -> list[dict[str, Any]]:
    """Список назначений, отсортированный по «стоимости»/риску (dead в первую очередь,
    далее по criticality, затем по давности last_used_at). Каждый элемент:
      {entitlement, system, account_login, user_name, department, criticality,
       last_used_at (str или None), months_used (int), status ("dead"|"used")}.
    """
    raise NotImplementedError


def peer_group_deviations(db_path: str, top_n: int = 20) -> list[dict[str, Any]]:
    """Отклонения от медианы группы (department,title) по числу прав.
    Каждый элемент: {user_name, department, title, rights (int), group_median (int),
    deviation (int), group_size (int)}. Сортировать по убыванию deviation.
    """
    raise NotImplementedError


def sod_violations(db_path: str) -> list[dict[str, Any]]:
    """Пользователи, держащие ОБА entitlement из пары sod_rule.
    Каждый элемент: {user_name, department, entitlement_a, entitlement_b, severity}.
    """
    raise NotImplementedError
