"""Отрисовка отчёта: HTML и экспорт в PDF.

Разделы:
  1) неиспользуемые права (usage_gap_report);
  2) отклонения от группы (peer_group_deviations);
  3) разделение обязанностей (sod_violations);
  4) модель ролей (miner.mine_roles);
  5) кампания подтверждения (review.build_campaign);
  приложение: технические метрики и качество данных.

HTML автономный (инлайн-стили), без внешних ресурсов и JavaScript.
"""

from __future__ import annotations

import csv
import html
import os
from typing import Any

from . import PRODUCT_NAME, charts, pdf
from . import icon as app_icon

# --- форматирование -----------------------------------------------------------

_DASH = "—"


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _text(value: Any, default: str = _DASH) -> str:
    if value is None or value == "":
        return default
    return str(value)


def _fmt_int(value: Any) -> str:
    if value is None or value == "":
        return _DASH
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        return str(value)
    return f"{number:,}".replace(",", " ")


def _plural(count: Any, one: str, few: str, many: str) -> str:
    """Русская форма существительного после числительного."""
    try:
        number = abs(int(count))
    except (TypeError, ValueError):
        return many
    tail = number % 100
    if 11 <= tail <= 19:
        return many
    tail %= 10
    if tail == 1:
        return one
    if 2 <= tail <= 4:
        return few
    return many


def _fmt_number(value: Any) -> str:
    """Целое — с пробелами между разрядами, дробное — с одним знаком после запятой."""
    if value is None or value == "":
        return _DASH
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if number.is_integer():
        return _fmt_int(number)
    return f"{number:.1f}".replace(".", ",")


def _fmt_signed(value: Any) -> str:
    if value is None or value == "":
        return _DASH
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if number.is_integer():
        return f"{int(number):+d}"
    return f"{number:+.1f}".replace(".", ",")


def _fmt_pct(value: Any) -> str:
    """Доля 0..1 -> «40,1 %». Если значение уже в процентах, не умножаем повторно."""
    if value is None or value == "":
        return _DASH
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if abs(number) <= 1.0:
        number *= 100.0
    return f"{number:.1f}".replace(".", ",") + "%"


def _num(value: Any, digits: int = 1) -> float:
    """Безопасное число для графиков: нечисла и бесконечности превращаются в 0."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    if number != number or number in (float("inf"), float("-inf")):
        return 0.0
    return round(number, digits)


def _fmt_date(value: Any) -> str:
    """ISO-дата -> «ДД.ММ.ГГГГ»; отсутствие даты — «никогда»."""
    if value is None or value == "":
        return "никогда"
    text = str(value)
    date_part = text[:10]
    parts = date_part.split("-")
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        return f"{parts[2]}.{parts[1]}.{parts[0]}"
    return text


def _person(user_name: Any, account_login: Any) -> str:
    name = _text(user_name)
    login = _text(account_login)
    if name == _DASH and login == _DASH:
        return _DASH
    if name == _DASH:
        return login
    if login == _DASH:
        return name
    return f"{name} ({login})"


def _group_label(department: Any, title: Any) -> str:
    dept = _text(department)
    position = _text(title)
    if dept != _DASH and position != _DASH:
        return f"{dept} / {position}"
    return dept if dept != _DASH else position


_LEVEL_RU = {
    "error": "ошибка",
    "warning": "предупреждение",
    "info": "информация",
}


def _level_ru(value: Any) -> str:
    key = str(value).lower() if value is not None else ""
    return _LEVEL_RU.get(key, _text(value))


_CRITICALITY_RU = {
    "high": "высокая",
    "medium": "средняя",
    "low": "низкая",
    "critical": "критичная",
}

_SEVERITY_RU = {
    "high": "высокий",
    "medium": "средний",
    "low": "низкий",
    "critical": "критический",
}


def _translated(value: Any, mapping: dict[str, str]) -> str:
    if value is None or value == "":
        return _DASH
    text = str(value)
    return mapping.get(text.lower(), text)


# --- общие данные таблиц ------------------------------------------------------

_USAGE_HEADERS = [
    "Доступ",
    "Система",
    "Кому выдан",
    "Отдел",
    "Критичность",
    "Последнее использование",
]
_USAGE_WIDTHS = [2.5, 2.0, 2.1, 1.6, 1.6, 1.7]

_PEER_HEADERS = [
    "Сотрудник",
    "Отдел",
    "Должность",
    "Прав",
    "Медиана группы",
    "Отклонение",
    "Z-оценка",
]
_PEER_WIDTHS = [2.2, 1.6, 2.0, 0.8, 1.1, 1.1, 0.9]

_SOD_HEADERS = ["Сотрудник", "Отдел", "Право A", "Право B", "Уровень"]
_SOD_WIDTHS = [1.9, 1.45, 2.55, 2.55, 1.55]

_QUALITY_HEADERS = ["Код проверки", "Уровень", "Описание", "Кол-во"]
_QUALITY_WIDTHS = [2.7, 1.7, 3.4, 0.8]

_METRIC_HEADERS = ["Метрика", "Значение"]
_METRIC_WIDTHS = [3.6, 2.0]


def _usage_table(analysis: dict[str, Any]) -> list[list[str]]:
    rows: list[list[str]] = []
    for item in _as_list(analysis.get("usage_gap")):
        if not isinstance(item, dict):
            continue
        rows.append([
            _text(item.get("entitlement")),
            _text(item.get("system")),
            _person(item.get("user_name"), item.get("account_login")),
            _text(item.get("department")),
            _translated(item.get("criticality"), _CRITICALITY_RU),
            _fmt_date(item.get("last_used_at")),
        ])
    return rows


def _peer_table(analysis: dict[str, Any]) -> list[list[str]]:
    rows: list[list[str]] = []
    for item in _as_list(analysis.get("peers")):
        if not isinstance(item, dict):
            continue
        rows.append([
            _text(item.get("user_name")),
            _text(item.get("department")),
            _text(item.get("title")),
            _fmt_int(item.get("rights")),
            _fmt_number(item.get("group_median")),
            _fmt_signed(item.get("deviation")),
            _fmt_number(item.get("z_score")),
        ])
    return rows


def _sod_table(analysis: dict[str, Any]) -> list[list[str]]:
    rows: list[list[str]] = []
    for item in _as_list(analysis.get("sod")):
        if not isinstance(item, dict):
            continue
        rows.append([
            _text(item.get("user_name")),
            _text(item.get("department")),
            _text(item.get("entitlement_a")),
            _text(item.get("entitlement_b")),
            _translated(item.get("severity"), _SEVERITY_RU),
        ])
    return rows


def _quality_table(analysis: dict[str, Any]) -> list[list[str]]:
    rows: list[list[str]] = []
    for item in _as_list(analysis.get("quality")):
        if not isinstance(item, dict):
            continue
        rows.append([
            _text(item.get("check")),
            _level_ru(item.get("level")),
            _text(item.get("message")),
            _fmt_int(item.get("count")),
        ])
    return rows


def _metric_table(analysis: dict[str, Any]) -> list[list[str]]:
    summary = _as_dict(analysis.get("summary"))
    dead = _as_dict(analysis.get("dead_access"))

    known = [
        ("num_employees", "Сотрудников"),
        ("num_active_employees", "Активных сотрудников"),
        ("num_terminated_employees", "Уволенных сотрудников"),
        ("num_systems", "Систем"),
        ("num_roles", "Ролей"),
        ("num_entitlements", "Прав доступа"),
        ("num_assignments", "Выдач доступа"),
        ("num_total_assignments", "Всего выдач"),
        ("num_dead_assignments", "Выдач без использования"),
        ("dead_access_rate", "Доля неиспользуемых выдач"),
    ]

    # dead_access — первичный источник для этих трёх метрик.
    covered: set[str] = set()
    if dead.get("total") is not None:
        covered.add("num_total_assignments")
    if dead.get("dead") is not None:
        covered.add("num_dead_assignments")
    if dead.get("rate") is not None:
        covered.add("dead_access_rate")

    rows: list[list[str]] = []
    for key, label in known:
        if key in covered or key not in summary or summary[key] is None:
            continue
        value = summary[key]
        rows.append([label, _fmt_pct(value) if key.endswith("rate") else _fmt_int(value)])

    if dead:
        if dead.get("total") is not None:
            rows.append(["Проверено выдач", _fmt_int(dead.get("total"))])
        if dead.get("dead") is not None:
            rows.append(["Без единого использования", _fmt_int(dead.get("dead"))])
        if dead.get("rate") is not None:
            rows.append(["Доля неиспользуемых выдач", _fmt_pct(dead.get("rate"))])

    hygiene = _as_dict(analysis.get("account_hygiene"))
    for key, label in (
        ("accounts_total", "Учётных записей всего"),
        ("accounts_without_assignments", "Учёток без назначений"),
        ("dormant_accounts", "Спящих учёток"),
        ("terminated_active_accounts", "Активных учёток уволенных"),
    ):
        if hygiene.get(key) is not None:
            rows.append([label, _fmt_int(hygiene.get(key))])

    exceptions = _as_dict(analysis.get("exception_hygiene"))
    for key, label in (
        ("total", "Исключений всего"),
        ("expired", "Просроченных исключений"),
        ("without_owner", "Исключений без владельца"),
        ("on_unused", "Исключений на неиспользуемые права"),
    ):
        if exceptions.get(key) is not None:
            rows.append([label, _fmt_int(exceptions.get(key))])

    legacy = _as_dict(analysis.get("legacy_roles"))
    for key, label, is_pct in (
        ("total_roles", "Легаси-ролей", False),
        ("assigned_roles", "Ролей с назначениями", False),
        ("unused_roles", "Неиспользуемых ролей", False),
        ("unused_share", "Доля неиспользуемых ролей", True),
        ("twin_roles", "Ролей-близнецов", False),
    ):
        value = legacy.get(key)
        if value is None:
            continue
        rows.append([label, _fmt_pct(value) if is_pct else _fmt_int(value)])

    savings = _as_dict(analysis.get("savings"))
    if savings:
        rows.append(
            ["Стоимость одной выдачи, ₽/год", _fmt_number(savings.get("cost_per_entitlement"))]
        )
        rows.append(
            ["Потенциальная экономия, ₽/год", _fmt_number(savings.get("annual_savings"))]
        )

    trends = _as_dict(_as_dict(analysis.get("usage_trends")).get("counts"))
    for key, label in (
        ("fading", "Затухающих выдач"),
        ("declining", "Снижающих использование"),
        ("dormant", "Спящих выдач (события без использования)"),
    ):
        if trends.get(key) is not None:
            rows.append([label, _fmt_int(trends.get(key))])

    what_if = _as_dict(analysis.get("what_if"))
    for key, label in (
        ("remaining_assignments", "Останется выдач после отзыва лишних"),
        ("affected_users", "Затронуто сотрудников"),
        ("users_losing_all_access", "Потеряют доступ полностью"),
        ("accounts_becoming_empty", "Опустеет учётных записей"),
        ("dead_high_criticality", "Лишних выдач высокой критичности"),
    ):
        if what_if.get(key) is not None:
            rows.append([label, _fmt_int(what_if.get(key))])

    hierarchy = _as_dict(_as_dict(analysis.get("roles_model")).get("hierarchy"))
    for key, label in (
        ("edges", "Связей в иерархии ролей"),
        ("roots", "Корневых ролей"),
        ("redundant_roles", "Избыточных ролей"),
    ):
        if hierarchy.get(key) is not None:
            rows.append([label, _fmt_int(hierarchy.get(key))])

    sod_candidates = _as_list(analysis.get("sod_candidates"))
    if sod_candidates:
        rows.append(["Кандидатов в SoD-правила", _fmt_int(len(sod_candidates))])

    return rows


_ROLE_METRIC_LABELS = [
    ("coverage", "Покрытие доступа"),
    ("excess", "Избыточность"),
    ("role_count", "Число ролей"),
    ("exception_count", "Число исключений"),
    ("mdl_score", "MDL-оценка"),
    ("dead_access_rate", "Доля неиспользуемых выдач"),
]


def _role_model_rows(analysis: dict[str, Any]) -> list[list[str]]:
    """Строки «было/стало» для модели ролей (раздел 4 и приложение)."""
    rm = _as_dict(analysis.get("roles_model"))
    if not rm:
        return []
    metrics = _as_dict(rm.get("metrics"))
    legacy_roles = _as_dict(analysis.get("summary")).get("num_roles")

    rows: list[list[str]] = []
    if legacy_roles is not None:
        rows.append(["Было ролей (легаси)", _fmt_int(legacy_roles)])
    if metrics.get("role_count") is not None:
        rows.append(["Стало ролей", _fmt_int(metrics.get("role_count"))])
    for key, label in _ROLE_METRIC_LABELS:
        value = metrics.get(key)
        if value is None:
            continue
        if key in ("coverage", "excess", "dead_access_rate"):
            rows.append([label, _fmt_pct(value)])
        elif key == "mdl_score":
            rows.append([label, _fmt_int(value)])
        else:
            rows.append([label, _fmt_int(value)])
    return rows


def _act4_parts(analysis: dict[str, Any]) -> tuple[str, str] | None:
    """Возвращает (lead, callout) для Акта 4 или None, если модель не посчитана."""
    rm = _as_dict(analysis.get("roles_model"))
    if not rm:
        return None
    metrics = _as_dict(rm.get("metrics"))
    legacy_roles = _as_dict(analysis.get("summary")).get("num_roles")
    role_count = metrics.get("role_count")
    coverage = metrics.get("coverage")
    exception_count = metrics.get("exception_count")

    was = (
        f"Было: {_fmt_int(legacy_roles)} "
        f"{_plural(legacy_roles, 'роль', 'роли', 'ролей')}."
        if legacy_roles is not None
        else ""
    )
    became_bits = []
    if role_count is not None:
        became_bits.append(
            f"{_fmt_int(role_count)} "
            f"{_plural(role_count, 'роль', 'роли', 'ролей')}"
        )
    if coverage is not None:
        became_bits.append(f"покрытие {_fmt_pct(coverage)}")
    if exception_count is not None:
        became_bits.append(
            f"{_fmt_int(exception_count)} "
            f"{_plural(exception_count, 'исключение', 'исключения', 'исключений')}"
        )
    became = "Стало: " + ", ".join(became_bits) + "." if became_bits else ""

    lead = (was + " " + became).strip()
    callout = (
        "Найденные роли покрывают большую часть фактического доступа. "
        "Остальные пары (сотрудник и право) становятся исключениями. "
        "Исключение не скрывают: для него назначают владельца и срок."
    )
    return lead, callout


_CAMPAIGN_HEADERS = ["Сотрудник", "Отдел", "Право", "Система", "Владелец", "Срок"]


def _campaign_rows(analysis: dict[str, Any]) -> list[list[str]]:
    camp = _as_dict(analysis.get("campaign"))
    summary = _as_dict(camp.get("summary"))
    return [
        ["К отзыву (не используются)", _fmt_int(summary.get("to_revoke"))],
        ["Подтвердить у владельца (исключения)", _fmt_int(summary.get("to_confirm"))],
        ["SoD-конфликты", _fmt_int(summary.get("sod_conflicts"))],
        ["Всего решений в кампании", _fmt_int(summary.get("total_items"))],
    ]


def _fmt_term(value: Any, expired: Any = False) -> str:
    """Срок исключения: «90 дн.» или «просрочено на 12 дн.»."""
    if value is None or value == "":
        return _DASH
    try:
        days = int(value)
    except (TypeError, ValueError):
        return str(value)
    if expired:
        return f"просрочено на {_fmt_int(abs(days))} дн."
    return f"{_fmt_int(days)} дн."


def _confirm_table(analysis: dict[str, Any]) -> list[list[str]]:
    camp = _as_dict(analysis.get("campaign"))
    rows: list[list[str]] = []
    for item in _as_list(camp.get("confirm_top")):
        if not isinstance(item, dict):
            continue
        owner = item.get("owner")
        rows.append([
            _text(item.get("user_name")),
            _text(item.get("department")),
            _text(item.get("entitlement")),
            _text(item.get("system")),
            _text(owner) if owner else "нет владельца",
            _fmt_term(item.get("expires_in_days"), item.get("expired")),
        ])
    return rows


_RISK_HEADERS = ["Сотрудник", "Право", "Система", "Риск", "Причины"]
_RISK_WIDTHS = [1.7, 2.2, 1.3, 0.7, 2.8]


def _risk_table(analysis: dict[str, Any]) -> list[list[str]]:
    rows: list[list[str]] = []
    for item in _as_list(analysis.get("risk_top")):
        if not isinstance(item, dict):
            continue
        reasons = item.get("reasons") or []
        if isinstance(reasons, list):
            reasons_text = "; ".join(str(reason) for reason in reasons)
        else:
            reasons_text = str(reasons)
        rows.append(
            [
                _text(item.get("user_name")),
                _text(item.get("entitlement")),
                _text(item.get("system")),
                _fmt_int(item.get("score")),
                reasons_text or _DASH,
            ]
        )
    return rows


_SOD_CANDIDATE_HEADERS = ["Право A", "Право B", "Системы", "Пользователей", "Lift"]
_SOD_CANDIDATE_WIDTHS = [2.2, 2.2, 1.5, 0.9, 0.6]


def _sod_candidates_table(analysis: dict[str, Any]) -> list[list[str]]:
    rows: list[list[str]] = []
    for item in _as_list(analysis.get("sod_candidates")):
        if not isinstance(item, dict):
            continue
        systems = _text(item.get("system_a"))
        if item.get("system_b") and item.get("system_b") != item.get("system_a"):
            systems += " / " + _text(item.get("system_b"))
        rows.append(
            [
                _text(item.get("entitlement_a")),
                _text(item.get("entitlement_b")),
                systems,
                _fmt_int(item.get("users")),
                _fmt_number(item.get("lift")),
            ]
        )
    return rows


def _bar_items(analysis: dict[str, Any]) -> list[dict[str, Any]]:
    """Нормализованные данные для полоски-графика по отделам."""
    items: list[dict[str, Any]] = []
    for item in _as_list(analysis.get("dead_by_department")):
        if not isinstance(item, dict):
            continue
        try:
            rate = float(item.get("rate") or 0.0)
        except (TypeError, ValueError):
            rate = 0.0
        items.append(
            {
                "label": _text(item.get("department")),
                "value": max(0.0, min(100.0, rate * 100.0)),
                "text": f"{_fmt_pct(rate)} ({_fmt_int(item.get('dead'))}/{_fmt_int(item.get('total'))})",
            }
        )
    return items


def _bars_html(items: list[dict[str, Any]], caption: str = "Доля неиспользуемых выдач по отделам") -> str:
    """Полоски по отделам: оставлено для совместимости, рисует charts.bars."""
    if not items:
        return ""
    return charts.bars(items, caption=caption, max_value=100.0)


def _department_profiles(analysis: dict[str, Any]) -> list[dict[str, Any]]:
    """Профили отделов из анализа; для старых наборов собирает минимум по отделам."""
    profiles = [
        item
        for item in _as_list(analysis.get("departments"))
        if isinstance(item, dict) and item.get("department")
    ]
    if profiles:
        return profiles

    by_department: dict[str, dict[str, Any]] = {}

    def ensure(department: Any) -> dict[str, Any]:
        key = _text(department)
        profile = by_department.get(key)
        if profile is None:
            profile = {
                "department": key,
                "assignments_total": 0,
                "dead_assignments": 0,
                "dead_rate": 0.0,
                "peer_outliers": [],
                "sod_conflicts": [],
                "top_risks": [],
            }
            by_department[key] = profile
        return profile

    for item in _as_list(analysis.get("dead_by_department")):
        if not isinstance(item, dict):
            continue
        profile = ensure(item.get("department"))
        profile["assignments_total"] = int(item.get("total") or 0)
        profile["dead_assignments"] = int(item.get("dead") or 0)
        profile["dead_rate"] = _num(item.get("rate"))

    for item in _as_list(analysis.get("peers")):
        if isinstance(item, dict) and item.get("is_outlier"):
            ensure(item.get("department"))["peer_outliers"].append(item)
    for item in _as_list(analysis.get("sod")):
        if isinstance(item, dict):
            ensure(item.get("department"))["sod_conflicts"].append(item)
    for item in _as_list(analysis.get("risk_top")):
        if isinstance(item, dict):
            ensure(item.get("department"))["top_risks"].append(item)

    result = list(by_department.values())
    result.sort(
        key=lambda profile: (
            -float(profile.get("dead_rate") or 0.0),
            -int(profile.get("headcount") or 0),
            str(profile.get("department") or ""),
        )
    )
    return result


def _department_facts(profile: dict[str, Any]) -> list[tuple[str, str]]:
    """Факты об организационной структуре отдела для раскрывающегося блока."""
    facts: list[tuple[str, str]] = []

    headcount = profile.get("headcount")
    if headcount is not None:
        bits = [
            f"{_fmt_int(headcount)} "
            f"{_plural(headcount, 'сотрудник', 'сотрудника', 'сотрудников')}"
        ]
        active = profile.get("active")
        terminated = profile.get("terminated")
        if active is not None or terminated is not None:
            parts = []
            if active is not None:
                parts.append(f"активных — {_fmt_int(active)}")
            if terminated is not None:
                parts.append(f"уволенных — {_fmt_int(terminated)}")
            bits.append("(" + ", ".join(parts) + ")")
        facts.append(("Численность", " ".join(bits)))

    titles = [
        item
        for item in _as_list(profile.get("titles"))
        if isinstance(item, dict) and item.get("title")
    ]
    if titles:
        shown = titles[:6]
        text = ", ".join(
            f"{_text(item.get('title'))} — {_fmt_int(item.get('count'))}"
            for item in shown
        )
        if len(titles) > len(shown):
            text += f" и ещё {_fmt_int(len(titles) - len(shown))}"
        facts.append(("Должности", text))

    branches = [
        item
        for item in _as_list(profile.get("branches"))
        if isinstance(item, dict) and item.get("branch")
    ]
    if branches:
        shown = branches[:6]
        text = ", ".join(
            f"{_text(item.get('branch'))} — {_fmt_int(item.get('count'))}"
            for item in shown
        )
        if len(branches) > len(shown):
            text += f" и ещё {_fmt_int(len(branches) - len(shown))}"
        facts.append(("Филиалы", text))

    managers = [
        item
        for item in _as_list(profile.get("managers"))
        if isinstance(item, dict) and item.get("name")
    ]
    if managers:
        shown_managers = managers[:4]
        chunks = []
        for item in shown_managers:
            title = _text(item.get("title"), default="")
            reports = int(item.get("reports") or 0)
            suffix = (
                f" — {_fmt_int(reports)} "
                f"{_plural(reports, 'подчинённый', 'подчинённых', 'подчинённых')}"
            )
            label = _text(item.get("name"))
            if title:
                label += f" ({title})"
            chunks.append(label + suffix)
        text = "; ".join(chunks)
        if len(managers) > len(shown_managers):
            text += f" и ещё {_fmt_int(len(managers) - len(shown_managers))}"
        facts.append(("Руководители", text))

    without_manager = profile.get("without_manager")
    if without_manager is not None:
        facts.append(
            (
                "Без руководителя",
                f"{_fmt_int(without_manager)} "
                f"{_plural(without_manager, 'сотрудник', 'сотрудника', 'сотрудников')}",
            )
        )

    hire_period = _as_dict(profile.get("hire_period"))
    if hire_period.get("min") and hire_period.get("max"):
        low = _text(hire_period.get("min"))
        high = _text(hire_period.get("max"))
        facts.append(("Годы приёма", low if low == high else f"{low}–{high}"))
    return facts


def _department_anomalies(
    profile: dict[str, Any], company_rate: float | None
) -> list[str]:
    """Самые заметные аномалии отдела, отсортированные по силе проявления."""
    entries: list[tuple[float, str]] = []

    total = int(profile.get("assignments_total") or 0)
    dead = int(profile.get("dead_assignments") or 0)
    rate = profile.get("dead_rate")
    try:
        rate_value = float(rate) if rate is not None else (
            float(dead) / float(total) if total else 0.0
        )
    except (TypeError, ValueError):
        rate_value = 0.0
    if total:
        if company_rate is not None:
            delta = rate_value - company_rate
            if delta > 0.02:
                delta_pp = f"{abs(delta) * 100.0:.1f}".replace(".", ",")
                entries.append(
                    (
                        60.0 + delta * 100.0,
                        f"Доля неиспользуемых выдач — {_fmt_pct(rate_value)} "
                        f"({_fmt_int(dead)} из {_fmt_int(total)}), на "
                        f"{delta_pp} п.п. выше средней по компании "
                        f"({_fmt_pct(company_rate)}).",
                    )
                )
        elif rate_value > 0.2:
            entries.append(
                (
                    60.0 + rate_value * 100.0,
                    f"Доля неиспользуемых выдач — {_fmt_pct(rate_value)} "
                    f"({_fmt_int(dead)} из {_fmt_int(total)}).",
                )
            )

    dead_high = int(profile.get("dead_high_criticality") or 0)
    if dead_high > 0:
        entries.append(
            (
                70.0 + min(dead_high, 20),
                f"Неиспользуемые права высокой критичности: {_fmt_int(dead_high)}.",
            )
        )

    terminated_active = int(profile.get("terminated_active_accounts") or 0)
    if terminated_active > 0:
        entries.append(
            (
                85.0,
                "Активные учётные записи уволенных сотрудников: "
                f"{_fmt_int(terminated_active)}.",
            )
        )

    sod = [
        item for item in _as_list(profile.get("sod_conflicts")) if isinstance(item, dict)
    ]
    for item in sod[:3]:
        severity = str(item.get("severity") or "").lower()
        severity_text = _SEVERITY_RU.get(severity)
        text = (
            f"SoD-конфликт: {_text(item.get('user_name'))} одновременно держит "
            f"права «{_text(item.get('entitlement_a'))}» и "
            f"«{_text(item.get('entitlement_b'))}»"
        )
        if severity_text:
            text += f", уровень — {severity_text}"
        entries.append((120.0, text + "."))
    if len(sod) > 3:
        entries.append(
            (
                115.0,
                f"Всего в отделе {_fmt_int(len(sod))} "
                f"{_plural(len(sod), 'SoD-конфликт', 'SoD-конфликта', 'SoD-конфликтов')}.",
            )
        )

    outliers = [
        item
        for item in _as_list(profile.get("peer_outliers"))
        if isinstance(item, dict)
    ]
    for item in outliers[:3]:
        deviation = _num(item.get("deviation"))
        title = _text(item.get("title"), default="")
        who = _text(item.get("user_name")) + (f" ({title})" if title else "")
        rights = int(item.get("rights") or 0)
        entries.append(
            (
                90.0 + abs(deviation),
                f"Выбивается из группы: {who} — {_fmt_int(rights)} "
                f"{_plural(rights, 'право', 'права', 'прав')} "
                f"против медианы {_fmt_number(item.get('group_median'))} "
                f"(отклонение {_fmt_signed(deviation)}).",
            )
        )
    if len(outliers) > 3:
        entries.append(
            (
                88.0,
                f"Всего выбросов относительно группы: {_fmt_int(len(outliers))}.",
            )
        )

    risks = [
        item for item in _as_list(profile.get("top_risks")) if isinstance(item, dict)
    ]
    for item in risks[:2]:
        score = int(item.get("score") or 0)
        if score < 8:
            continue
        reasons = item.get("reasons") or []
        if isinstance(reasons, list):
            reasons_text = "; ".join(str(reason) for reason in reasons)
        else:
            reasons_text = str(reasons)
        text = (
            f"Высокий риск: {_text(item.get('user_name'))} — "
            f"«{_text(item.get('entitlement'))}» "
            f"({_text(item.get('system'))}), {_fmt_int(score)} "
            f"{_plural(score, 'балл', 'балла', 'баллов')}"
        )
        if reasons_text:
            text += f": {reasons_text}"
        entries.append((40.0 + score, text + "."))

    entries.sort(key=lambda pair: (-pair[0], pair[1]))
    return [text for _weight, text in entries]


def _departments_html(analysis: dict[str, Any]) -> str:
    """Раздел «Сводка по отделам» с нативными раскрывающимися блоками."""
    profiles = _department_profiles(analysis)
    if not profiles:
        return ""

    total_all = sum(int(profile.get("assignments_total") or 0) for profile in profiles)
    dead_all = sum(int(profile.get("dead_assignments") or 0) for profile in profiles)
    company_rate = (float(dead_all) / float(total_all)) if total_all else None

    blocks: list[str] = []
    for profile in profiles:
        department = _text(profile.get("department"))
        headcount = profile.get("headcount")
        total = int(profile.get("assignments_total") or 0)
        dead = int(profile.get("dead_assignments") or 0)
        rate = profile.get("dead_rate")
        try:
            rate_value = float(rate) if rate is not None else (
                float(dead) / float(total) if total else 0.0
            )
        except (TypeError, ValueError):
            rate_value = 0.0

        meta_parts: list[str] = []
        if headcount is not None:
            meta_parts.append(
                f"{_fmt_int(headcount)} "
                f"{_plural(headcount, 'сотрудник', 'сотрудника', 'сотрудников')}"
            )
        if total:
            meta_parts.append(f"неиспользуемых выдач {_fmt_pct(rate_value)}")

        flags: list[str] = []
        if total:
            above = company_rate is not None and (rate_value - company_rate) > 0.02
            css = "flag-red" if above else "flag-neutral"
            flags.append(
                f'<span class="flag {css}">Неисп. выдачи {_fmt_pct(rate_value)}</span>'
            )
        dead_high = int(profile.get("dead_high_criticality") or 0)
        if dead_high > 0:
            flags.append(
                f'<span class="flag flag-red">Высокая критичность: {_fmt_int(dead_high)}</span>'
            )
        terminated_active = int(profile.get("terminated_active_accounts") or 0)
        if terminated_active > 0:
            flags.append(
                '<span class="flag flag-amber">Уволенные с доступом: '
                f"{_fmt_int(terminated_active)}</span>"
            )
        sod_count = len(_as_list(profile.get("sod_conflicts")))
        if sod_count:
            flags.append(
                f'<span class="flag flag-red">SoD: {_fmt_int(sod_count)}</span>'
            )
        outlier_count = len(_as_list(profile.get("peer_outliers")))
        if outlier_count:
            flags.append(
                f'<span class="flag flag-amber">Отклонения: {_fmt_int(outlier_count)}</span>'
            )

        facts = _department_facts(profile)
        if facts:
            facts_html = (
                '<dl class="facts">'
                + "".join(
                    '<div class="fact">'
                    f"<dt>{html.escape(label)}</dt>"
                    f"<dd>{html.escape(value)}</dd>"
                    "</div>"
                    for label, value in facts
                )
                + "</dl>"
            )
        else:
            facts_html = (
                '<p class="empty">В анализе нет данных об организационной структуре отдела.</p>'
            )

        anomalies = _department_anomalies(profile, company_rate)
        if anomalies:
            anomalies_html = (
                '<ol class="anomalies">'
                + "".join(f"<li>{html.escape(text)}</li>" for text in anomalies)
                + "</ol>"
            )
        else:
            anomalies_html = (
                '<p class="empty">Существенных аномалий не выявлено.</p>'
            )

        meta = " · ".join(meta_parts)
        blocks.append(
            '<details class="department">'
            "<summary>"
            f'<span class="dept-name">{html.escape(department)}</span>'
            + (f'<span class="dept-meta">{html.escape(meta)}</span>' if meta else "")
            + (
                '<span class="dept-flags">' + "".join(flags) + "</span>"
                if flags
                else ""
            )
            + "</summary>"
            '<div class="dept-body">'
            '<div class="dept-grid">'
            '<div class="dept-card">'
            "<h3>Организационная структура</h3>"
            f"{facts_html}"
            "</div>"
            '<div class="dept-card">'
            "<h3>Наиболее выраженные аномалии</h3>"
            f"{anomalies_html}"
            "</div>"
            "</div>"
            "</div>"
            "</details>"
        )

    return (
        '<section class="act" id="departments">'
        '<h2><span class="act-num">Раздел 2.</span> Сводка по отделам</h2>'
        '<p class="lead">Нажмите на отдел, чтобы раскрыть организационную структуру '
        "и наиболее выраженные аномалии.</p>"
        '<p class="muted">Отделы отсортированы по доле неиспользуемых выдач; '
        "аномалии сравниваются со средними показателями по компании.</p>"
        '<div class="dept-list">'
        + "".join(blocks)
        + "</div></section>"
    )


def _department_pdf_rows(analysis: dict[str, Any]) -> list[list[str]]:
    """Короткая сводка по отделам для PDF-версии отчёта."""
    rows: list[list[str]] = []
    for profile in _department_profiles(analysis):
        department = _text(profile.get("department"))
        headcount = profile.get("headcount")
        total = int(profile.get("assignments_total") or 0)
        dead = int(profile.get("dead_assignments") or 0)
        rate = profile.get("dead_rate")
        try:
            rate_value = float(rate) if rate is not None else (
                float(dead) / float(total) if total else 0.0
            )
        except (TypeError, ValueError):
            rate_value = 0.0
        managers = [
            item
            for item in _as_list(profile.get("managers"))
            if isinstance(item, dict) and item.get("name")
        ]
        manager = _text(managers[0].get("name")) if managers else _DASH
        rows.append(
            [
                department,
                _fmt_int(headcount) if headcount is not None else _DASH,
                f"{_fmt_pct(rate_value)} ({_fmt_int(dead)}/{_fmt_int(total)})",
                _fmt_int(len(_as_list(profile.get("sod_conflicts")))),
                _fmt_int(len(_as_list(profile.get("peer_outliers")))),
                _fmt_int(int(profile.get("dead_high_criticality") or 0)),
                manager,
            ]
        )
    return rows


def _monthly_items(analysis: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        item
        for item in _as_list(analysis.get("monthly_activity"))
        if isinstance(item, dict)
    ]


def _monthly_chart(analysis: dict[str, Any]) -> str:
    items = _monthly_items(analysis)
    if len(items) < 2:
        return ""
    return charts.area_series(
        [item.get("events") for item in items],
        [item.get("month") for item in items],
        caption="События использования по месяцам",
        unit="событий",
    )


def _status_segments(analysis: dict[str, Any]) -> list[dict[str, Any]]:
    counts = _as_dict(_as_dict(analysis.get("usage_trends")).get("counts"))
    return [
        {"label": "Активные", "value": counts.get("active"), "color": charts.GREEN},
        {"label": "Снижающиеся", "value": counts.get("declining"), "color": charts.SKY},
        {"label": "Затухающие", "value": counts.get("fading"), "color": charts.AMBER},
        {"label": "Спящие", "value": counts.get("dormant"), "color": charts.VIOLET},
        {"label": "Без событий", "value": counts.get("dead"), "color": charts.ACCENT},
    ]


def _status_chart(analysis: dict[str, Any]) -> str:
    return charts.stacked(
        _status_segments(analysis),
        caption="Статусы выдач по динамике использования",
        unit=" выдач",
    )


def _coverage_data(
    analysis: dict[str, Any],
) -> tuple[list[dict[str, Any]], str, str] | None:
    metrics = _as_dict(_as_dict(analysis.get("roles_model")).get("metrics"))
    total = metrics.get("total_pairs")
    covered = metrics.get("covered_pairs")
    if not total or covered is None:
        return None
    total_int = max(int(total), 1)
    covered_int = max(0, min(int(covered), total_int))
    coverage = float(covered_int) / total_int
    segments = [
        {"label": "Покрыто моделью ролей", "value": covered_int, "color": charts.SKY},
        {
            "label": "Вне ролей (исключения)",
            "value": total_int - covered_int,
            "color": charts.AMBER,
        },
    ]
    return segments, _fmt_pct(coverage), "покрытие"


def _coverage_chart(analysis: dict[str, Any]) -> str:
    data = _coverage_data(analysis)
    if data is None:
        return ""
    segments, center_value, center_label = data
    return charts.donut(
        segments,
        caption="Покрытие фактического доступа моделью ролей",
        center_value=center_value,
        center_label=center_label,
    )


def _campaign_data(
    analysis: dict[str, Any],
) -> tuple[list[dict[str, Any]], str] | None:
    camp = _as_dict(_as_dict(analysis.get("campaign")).get("summary"))
    if not camp:
        return None
    segments = [
        {"label": "Отозвать", "value": camp.get("to_revoke"), "color": charts.ACCENT},
        {
            "label": "Подтвердить у владельца",
            "value": camp.get("to_confirm"),
            "color": charts.AMBER,
        },
        {
            "label": "SoD-конфликты",
            "value": camp.get("sod_conflicts"),
            "color": charts.VIOLET,
        },
    ]
    return segments, _fmt_int(camp.get("total_items"))


def _campaign_chart(analysis: dict[str, Any]) -> str:
    data = _campaign_data(analysis)
    if data is None:
        return ""
    segments, center_value = data
    return charts.donut(
        segments,
        caption="Решения кампании подтверждения",
        center_value=center_value,
        center_label="решений",
    )


def _risk_items(analysis: dict[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    colors = {"high": charts.ACCENT, "medium": charts.AMBER, "low": charts.MUTED}
    for item in _as_list(analysis.get("risk_top"))[:8]:
        if not isinstance(item, dict):
            continue
        label = f"{_text(item.get('entitlement'))} · {_text(item.get('user_name'))}"
        if len(label) > 34:
            label = label[:33] + "…"
        criticality = str(item.get("criticality") or "").lower()
        items.append(
            {
                "label": label,
                "value": item.get("score"),
                "color": colors.get(criticality, charts.ACCENT),
                "text": f"{_fmt_int(item.get('score'))} б.",
            }
        )
    return items


def _risk_chart(analysis: dict[str, Any]) -> str:
    items = _risk_items(analysis)
    if not items:
        return ""
    peak = max(_num(item.get("value")) for item in items)
    return charts.bars(
        items,
        caption="Риск-оценка выдач (красный — высокая критичность)",
        max_value=max(peak, 1.0),
        value_suffix="",
        label_width=250,
    )


def _kpi_tiles(analysis: dict[str, Any]) -> list[dict[str, Any]]:
    summary = _as_dict(analysis.get("summary"))
    dead = _as_dict(analysis.get("dead_access"))
    metrics = _as_dict(_as_dict(analysis.get("roles_model")).get("metrics"))
    campaign = _as_dict(_as_dict(analysis.get("campaign")).get("summary"))
    sod = _as_list(analysis.get("sod"))
    savings = _as_dict(analysis.get("savings"))
    monthly = _monthly_items(analysis)

    rate = dead.get("rate")
    if rate is None:
        rate = summary.get("dead_access_rate")

    tiles: list[dict[str, Any]] = []
    if rate is not None:
        dead_count = dead.get("dead", summary.get("num_dead_assignments"))
        total = dead.get("total", summary.get("num_total_assignments"))
        tiles.append(
            {
                "label": "Неиспользуемые выдачи",
                "value": _fmt_pct(rate),
                "color": charts.ACCENT,
                "note": f"{_fmt_int(dead_count)} из {_fmt_int(total)} выдач без применения",
            }
        )
    if metrics:
        tiles.append(
            {
                "label": "Модель ролей",
                "value": _fmt_pct(metrics.get("coverage")),
                "color": charts.SKY,
                "note": f"{_fmt_int(metrics.get('role_count'))} ролей, "
                f"{_fmt_int(metrics.get('exception_count'))} исключений",
            }
        )
    if sod:
        critical = sum(
            1
            for item in sod
            if isinstance(item, dict)
            and str(item.get("severity", "")).lower() == "high"
        )
        tiles.append(
            {
                "label": "SoD-конфликты",
                "value": _fmt_int(len(sod)),
                "color": charts.VIOLET,
                "note": f"из них критичных: {_fmt_int(critical)}",
            }
        )
    if campaign:
        tiles.append(
            {
                "label": "Кампания подтверждения",
                "value": _fmt_int(campaign.get("total_items")),
                "color": charts.AMBER,
                "note": f"отозвать {_fmt_int(campaign.get('to_revoke'))}, "
                f"подтвердить {_fmt_int(campaign.get('to_confirm'))}",
            }
        )
    if monthly:
        events = [item.get("events") for item in monthly]
        total_events = sum(_num(value) for value in events)
        tiles.append(
            {
                "label": "Активность за период",
                "value": _fmt_int(total_events),
                "color": charts.GREEN,
                "note": "событий использования, динамика по месяцам",
                "spark": charts.sparkline(events, color=charts.GREEN),
            }
        )
    if savings:
        tiles.append(
            {
                "label": "Потенциальная экономия",
                "value": f"{_fmt_int(savings.get('annual_savings'))} ₽",
                "color": charts.GREEN,
                "note": "в год, если отозвать неиспользуемые выдачи",
            }
        )
    return tiles


def _kpi_html(analysis: dict[str, Any]) -> str:
    return charts.kpi_tiles(_kpi_tiles(analysis))


def _campaign_parts(analysis: dict[str, Any]) -> tuple[str, str] | None:
    """Возвращает (lead, callout) кампании или None, если кампании нет."""
    camp = _as_dict(analysis.get("campaign"))
    if not camp:
        return None
    s = _as_dict(camp.get("summary"))
    period = _text(camp.get("period"))
    lead = (
        f"Кампания {period}. Всего решений: {_fmt_int(s.get('total_items'))}. "
        f"К отзыву: {_fmt_int(s.get('to_revoke'))}. "
        f"На подтверждение владельцу: {_fmt_int(s.get('to_confirm'))}. "
        f"SoD-конфликтов: {_fmt_int(s.get('sod_conflicts'))}."
    )
    callout = (
        "Программа ничего не отзывает сама. Это рекомендации. Каждый пункт "
        "уходит владельцу, отзыв выполняют вручную в существующих процессах."
    )
    return lead, callout


# --- текстовые выводы ---------------------------------------------------------

def _act1_parts(analysis: dict[str, Any]) -> tuple[Any, str, str, str]:
    summary = _as_dict(analysis.get("summary"))
    dead = _as_dict(analysis.get("dead_access"))

    rate = dead.get("rate")
    if rate is None:
        rate = summary.get("dead_access_rate")
    total = dead.get("total")
    if total is None:
        total = summary.get("num_total_assignments")
    dead_count = dead.get("dead")
    if dead_count is None:
        dead_count = summary.get("num_dead_assignments")

    if total is not None and dead_count is not None:
        lead = f"Не использовались {_fmt_int(dead_count)} из {_fmt_int(total)} выдач."
    elif rate is not None:
        lead = "Доля рассчитана по всем выдачам за 12 месяцев."
    else:
        lead = "Данных о неиспользуемых выдачах недостаточно."

    if rate is None:
        label = "нет данных о доле неиспользуемых выдач"
    else:
        label = "выдач не использовались за последние 12 месяцев"

    return rate, label, lead, _context_line(summary)


def _context_line(summary: dict[str, Any]) -> str:
    parts = [
        ("num_employees", ("сотрудник", "сотрудника", "сотрудников")),
        ("num_systems", ("система", "системы", "систем")),
        ("num_roles", ("роль", "роли", "ролей")),
        ("num_assignments", ("выдача", "выдачи", "выдач")),
    ]
    bits = []
    for key, forms in parts:
        value = summary.get(key)
        if value is not None:
            bits.append(f"{_fmt_int(value)} {_plural(value, *forms)}")
    if not bits:
        return ""
    return "В датасете: " + ", ".join(bits) + "."


def _peer_conclusion(peers: list[Any]) -> str:
    if not peers:
        return "Сравнивать не с чем: в данных нет групп с несколькими сотрудниками."
    top = peers[0] if isinstance(peers[0], dict) else {}
    name = _text(top.get("user_name"))
    group = _group_label(top.get("department"), top.get("title"))
    median = _fmt_number(top.get("group_median"))
    rights = _fmt_int(top.get("rights"))
    size = top.get("group_size")
    deviation = _fmt_signed(top.get("deviation"))

    prefix = f"В группе «{group}»"
    if size is not None:
        prefix += f" ({_fmt_int(size)} чел.)"
    sentence = (
        f"{prefix} медиана {median} прав. "
        f"У сотрудника «{name}» число прав {rights}. "
        "Нужно уточнить у владельца доступа, зачем столько прав."
    )
    if deviation != _DASH:
        sentence += f" Отклонение от медианы: {deviation}."
    return sentence


def _sod_conclusion(sod: list[Any]) -> str:
    if not sod:
        return "Нарушений разделения обязанностей не обнаружено."
    return (
        f"Найдено {len(sod)} {_plural(len(sod), 'нарушение', 'нарушения', 'нарушений')}. "
        "У этих сотрудников одновременно есть оба права из несовместимой пары. "
        "Это следует из данных выгрузки."
    )


# --- HTML ---------------------------------------------------------------------

_STYLE = """
:root {
  --ink: #1d2939;
  --muted: #667085;
  --line: #d0d5dd;
  --bg: #f2f4f7;
  --card: #ffffff;
  --accent: #b42318;
  --accent-bg: #fef3f2;
  --blue: #344054;
}
* { box-sizing: border-box; }
html { -webkit-text-size-adjust: 100%; }
body {
  margin: 0;
  background: var(--bg);
  color: var(--ink);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto,
    "Helvetica Neue", Arial, sans-serif;
  font-size: 15px;
  line-height: 1.55;
}
.report { max-width: 1040px; margin: 0 auto; padding: 36px 24px 64px; }
.masthead { margin-bottom: 28px; }
.eyebrow {
  color: var(--muted);
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}
h1 {
  margin: 8px 0 10px;
  font-size: 32px;
  line-height: 1.15;
  letter-spacing: -0.02em;
}
.subtitle { margin: 0; color: var(--muted); font-size: 15px; }
section.act {
  margin: 0 0 22px;
  padding: 28px 30px 30px;
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 10px;
}
section.act h2 {
  margin: 0 0 18px;
  font-size: 23px;
  line-height: 1.25;
  letter-spacing: -0.01em;
}
section.act h3 {
  margin: 24px 0 12px;
  font-size: 18px;
  line-height: 1.3;
}
.act-num {
  display: inline-block;
  margin-right: 10px;
  color: var(--muted);
  font-size: 13px;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  vertical-align: 3px;
}
.hero { margin: 4px 0 18px; }
.hero-value {
  color: var(--accent);
  font-size: 76px;
  font-weight: 800;
  line-height: 0.95;
  letter-spacing: -0.04em;
}
.hero-label { margin-top: 8px; color: var(--blue); font-size: 18px; font-weight: 600; }
p { margin: 0 0 12px; }
.lead { font-size: 17px; }
.muted { color: var(--muted); }
.callout {
  margin: 16px 0 20px;
  padding: 14px 16px;
  background: var(--accent-bg);
  border-left: 4px solid var(--accent);
  border-radius: 0 6px 6px 0;
  font-size: 16px;
}
.empty {
  margin: 14px 0 0;
  padding: 14px 16px;
  color: var(--muted);
  background: #f9fafb;
  border: 1px dashed var(--line);
  border-radius: 6px;
}
.table-wrap { margin-top: 16px; overflow-x: auto; }
table.data { width: 100%; border-collapse: collapse; font-size: 14px; }
table.data th {
  padding: 8px 10px;
  color: var(--muted);
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.05em;
  text-align: left;
  text-transform: uppercase;
  border-bottom: 2px solid var(--line);
  white-space: nowrap;
}
table.data td { padding: 9px 10px; border-bottom: 1px solid #eaecf0; vertical-align: top; }
table.data tbody tr:last-child td { border-bottom: none; }
table.data tbody tr:nth-child(even) { background: #fbfcfd; }
.metric-table td:last-child, .metric-table th:last-child { text-align: right; white-space: nowrap; }
.foot {
  margin-top: 26px;
  color: var(--muted);
  font-size: 12px;
  text-align: center;
}
code {
  padding: 1px 5px;
  background: #f2f4f7;
  border-radius: 4px;
  font-size: 12px;
  word-break: break-all;
}
.toc {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 18px;
  margin: 0 0 20px;
  padding: 12px 16px;
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 8px;
}
.toc a { color: var(--accent); font-size: 14px; text-decoration: none; }
.toc a:hover { text-decoration: underline; }
.bars { margin: 16px 0 4px; }
.bar-row {
  display: grid;
  grid-template-columns: 190px 1fr 110px;
  gap: 10px;
  align-items: center;
  margin: 6px 0;
  font-size: 13px;
}
.bar-track {
  display: block;
  height: 12px;
  overflow: hidden;
  background: #eaecf0;
  border-radius: 4px;
}
.bar-fill { display: block; height: 100%; background: var(--accent); }
.bar-value { color: var(--muted); text-align: right; white-space: nowrap; }

/* --- сводка по отделам --- */
.dept-list { display: grid; gap: 10px; margin-top: 16px; }
details.department {
  overflow: hidden;
  background: #fff;
  border: 1px solid var(--line);
  border-radius: 8px;
}
details.department > summary {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 12px;
  align-items: center;
  padding: 13px 16px;
  font-size: 15px;
  cursor: pointer;
  list-style: none;
}
details.department > summary::-webkit-details-marker { display: none; }
details.department > summary::before {
  content: "▸";
  color: var(--muted);
  font-size: 13px;
  transition: transform 0.15s ease;
}
details.department[open] > summary::before { transform: rotate(90deg); }
details.department > summary:hover { background: #f9fafb; }
details.department[open] > summary {
  background: #f9fafb;
  border-bottom: 1px solid var(--line);
}
.dept-name { font-weight: 700; }
.dept-meta { color: var(--muted); font-size: 13.5px; }
.dept-flags { display: flex; flex-wrap: wrap; gap: 6px; margin-left: auto; }
.flag {
  display: inline-block;
  padding: 2px 8px;
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
  border-radius: 999px;
}
.flag-red { color: #912018; background: #fee4e2; }
.flag-amber { color: #93370d; background: #fef0c7; }
.flag-neutral { color: #475467; background: #f2f4f7; }
.dept-body { padding: 16px; }
.dept-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 18px;
}
.dept-card h3 { margin: 0 0 10px; font-size: 15px; }
.facts { display: grid; gap: 8px; margin: 0; }
.fact {
  display: grid;
  grid-template-columns: 165px 1fr;
  gap: 10px;
  font-size: 14px;
}
.fact dt { color: var(--muted); }
.fact dd { margin: 0; }
.anomalies {
  display: grid;
  gap: 8px;
  margin: 0;
  padding-left: 20px;
  font-size: 14px;
}
.anomalies li::marker { color: var(--accent); font-weight: 700; }

/* --- карточки KPI и графики --- */
.masthead { display: flex; gap: 16px; align-items: center; }
.brand {
  width: 56px;
  height: 56px;
  flex: 0 0 56px;
  border-radius: 13px;
  box-shadow: 0 1px 2px rgba(16, 24, 40, 0.16), 0 6px 16px rgba(16, 24, 40, 0.12);
}
.kpi-row {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(184px, 1fr));
  gap: 14px;
  margin: 2px 0 22px;
}
.kpi {
  padding: 14px 16px 13px;
  background: var(--card);
  border: 1px solid var(--line);
  border-left: 4px solid var(--kpi-accent, var(--accent));
  border-radius: 10px;
}
.kpi-label {
  color: var(--muted);
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.07em;
  text-transform: uppercase;
}
.kpi-value {
  margin-top: 4px;
  color: var(--ink);
  font-size: 27px;
  font-weight: 800;
  line-height: 1.1;
  letter-spacing: -0.02em;
}
.kpi-note { margin-top: 3px; color: var(--muted); font-size: 12.5px; }
.kpi-spark svg.spark { display: block; width: 100%; height: 32px; margin-top: 4px; }
figure.chart { margin: 18px 0 22px; padding: 0; }
figure.chart svg { display: block; width: 100%; height: auto; }
figure.chart figcaption { margin-top: 8px; color: var(--muted); font-size: 12.5px; }
figure.chart-wide svg { max-height: 120px; }
ul.legend {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 20px;
  margin: 12px 0 0;
  padding: 0;
  font-size: 13px;
  list-style: none;
}
ul.legend li { display: flex; align-items: center; gap: 7px; }
.legend-dot { display: inline-block; width: 10px; height: 10px; border-radius: 3px; }
.legend-value { color: var(--muted); }
.chart-pair {
  display: grid;
  grid-template-columns: 240px 1fr;
  gap: 24px;
  align-items: center;
}
.chart-pair figure.chart { margin: 8px 0; }
@media (max-width: 640px) {
  .report { padding: 20px 14px 40px; }
  section.act { padding: 20px 18px 22px; }
  h1 { font-size: 26px; }
  .hero-value { font-size: 58px; }
  .dept-grid { grid-template-columns: 1fr; }
  .fact { grid-template-columns: 1fr; gap: 2px; }
  .dept-flags { margin-left: 0; }
}
@media print {
  @page { size: A4; margin: 14mm; }
  body { background: #fff; font-size: 10pt; }
  .report { max-width: none; padding: 0; }
  section.act {
    margin: 0 0 14pt;
    padding: 0 0 12pt;
    border: none;
    border-bottom: 1px solid var(--line);
    border-radius: 0;
    break-inside: auto;
  }
  section.act h2 { font-size: 16pt; }
  .hero-value { font-size: 44pt; }
  .kpi-row { grid-template-columns: repeat(3, 1fr); gap: 8pt; }
  .kpi { padding: 8pt 10pt; }
  .kpi-value { font-size: 15pt; }
  figure.chart { break-inside: avoid; }
  ul.legend { font-size: 8.5pt; }
  .table-wrap { overflow: visible; }
  table.data { font-size: 8.5pt; }
  table.data thead { display: table-header-group; }
  table.data tr { break-inside: avoid; }
  details.department { break-inside: avoid; }
  .dept-grid { grid-template-columns: 1fr 1fr; }
  .foot { margin-top: 12pt; }
}
"""


def _table_html(headers: list[str], rows: list[list[str]], css_class: str = "data") -> str:
    if not rows:
        return '<p class="empty">Нет данных.</p>'
    head = "".join(f"<th scope=\"col\">{html.escape(h)}</th>" for h in headers)
    body_lines = []
    for row in rows:
        cells = "".join(f"<td>{html.escape(cell)}</td>" for cell in row)
        body_lines.append(f"<tr>{cells}</tr>")
    return (
        '<div class="table-wrap">'
        f'<table class="{css_class}">'
        f"<thead><tr>{head}</tr></thead>"
        f"<tbody>{''.join(body_lines)}</tbody>"
        "</table></div>"
    )


def _metric_table_html(rows: list[list[str]]) -> str:
    if not rows:
        return '<p class="empty">Нет данных.</p>'
    head = "".join(f"<th scope=\"col\">{html.escape(h)}</th>" for h in _METRIC_HEADERS)
    body = "".join(
        f"<tr><td>{html.escape(row[0])}</td><td>{html.escape(row[1])}</td></tr>"
        for row in rows
    )
    return (
        '<div class="table-wrap">'
        '<table class="data metric-table">'
        f"<thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>"
    )


def build_html_report(analysis: dict[str, Any], db_path: str) -> str:
    """Вернуть готовую HTML-строку отчёта.

    `analysis` — dict, содержащий ключи:
      summary (результат analytics.summary_numbers),
      dead_access (результат analytics.dead_access_rate),
      usage_gap (список из usage_gap_report),
      peers (список из peer_group_deviations),
      sod (список из sod_violations),
      quality (список из ingest.quality_report).
    """
    analysis = _as_dict(analysis)
    peers = _as_list(analysis.get("peers"))
    sod = _as_list(analysis.get("sod"))

    rate, hero_label, act1_lead, act1_context = _act1_parts(analysis)

    usage_rows = _usage_table(analysis)
    peer_rows = _peer_table(analysis)
    sod_rows = _sod_table(analysis)
    quality_rows = _quality_table(analysis)
    metric_rows = _metric_table(analysis)
    role_model_rows = _role_model_rows(analysis)
    act4 = _act4_parts(analysis)
    campaign = _campaign_parts(analysis)
    campaign_rows = _campaign_rows(analysis)
    confirm_rows = _confirm_table(analysis)
    risk_rows = _risk_table(analysis)
    sod_candidate_rows = _sod_candidates_table(analysis)
    bar_items = _bar_items(analysis)

    peer_intro = (
        "Число прав сотрудника сравнивается с медианой по его отделу "
        "и должности."
    )
    if len(peer_rows) > 1:
        peer_intro += (
            f" Показаны {len(peer_rows)} сотрудников с наибольшим отклонением."
        )
    peer_conclusion = _peer_conclusion(peers)
    sod_conclusion = _sod_conclusion(sod)

    dataset_hash = _text(analysis.get("dataset_hash"), default="")
    hash_html = (
        f'<p class="muted">SHA-256 датасета: <code>{html.escape(dataset_hash)}</code></p>'
        if dataset_hash
        else ""
    )

    toc_links = [
        '<a href="#act-1">1. Неиспользуемые права</a>',
        '<a href="#departments">2. Сводка по отделам</a>',
        '<a href="#act-2">3. Отклонения от группы</a>',
        '<a href="#act-3">4. Разделение обязанностей</a>',
    ]
    if act4 is not None:
        toc_links.append('<a href="#act-4">5. Модель ролей</a>')
    if campaign is not None:
        toc_links.append('<a href="#campaign">6. Кампания подтверждения</a>')
    toc_links.append('<a href="#appendix">Приложение</a>')
    toc_html = (
        '<nav class="toc" aria-label="Содержание">' + "".join(toc_links) + "</nav>\n"
    )

    sections: list[str] = []

    monthly_chart = _monthly_chart(analysis)
    status_chart = _status_chart(analysis)
    coverage_chart = _coverage_chart(analysis)
    campaign_chart = _campaign_chart(analysis)
    risk_chart = _risk_chart(analysis)
    kpi_html = _kpi_html(analysis)

    sections.append(
        '<section class="act" id="act-1">'
        "<h2><span class=\"act-num\">Раздел 1.</span> Неиспользуемые права</h2>"
        '<div class="hero">'
        f'<div class="hero-value">{html.escape(_fmt_pct(rate))}</div>'
        f'<div class="hero-label">{html.escape(hero_label)}</div>'
        "</div>"
        f'<p class="lead">{html.escape(act1_lead)}</p>'
        + (f'<p class="muted">{html.escape(act1_context)}</p>' if act1_context else "")
        + (monthly_chart + "<h3>Динамика использования</h3>" if monthly_chart else "")
        + (status_chart if status_chart else "")
        + _table_html(_USAGE_HEADERS, usage_rows)
        + (
            "<h3>Неиспользуемые выдачи по отделам</h3>"
            + _bars_html(bar_items)
            if bar_items
            else ""
        )
        + "</section>"
    )

    departments_section = _departments_html(analysis)
    if departments_section:
        sections.append(departments_section)

    sections.append(
        '<section class="act" id="act-2">'
        "<h2><span class=\"act-num\">Раздел 3.</span> Отклонения от группы</h2>"
        f"<p>{html.escape(peer_intro)}</p>"
        f'<p class="callout">{html.escape(peer_conclusion)}</p>'
        + _table_html(_PEER_HEADERS, peer_rows)
        + "</section>"
    )

    sections.append(
        '<section class="act" id="act-3">'
        "<h2><span class=\"act-num\">Раздел 4.</span> Разделение обязанностей</h2>"
        f'<p class="callout">{html.escape(sod_conclusion)}</p>'
        + _table_html(_SOD_HEADERS, sod_rows)
        + "</section>"
    )

    if act4 is not None:
        act4_lead, act4_callout = act4
        sections.append(
            '<section class="act" id="act-4">'
            "<h2><span class=\"act-num\">Раздел 5.</span> Модель ролей</h2>"
            f'<p class="lead">{html.escape(act4_lead)}</p>'
            f'<p class="callout">{html.escape(act4_callout)}</p>'
            + (
                '<div class="chart-pair">'
                f"{coverage_chart}{_metric_table_html(role_model_rows)}"
                "</div>"
                if coverage_chart
                else _metric_table_html(role_model_rows)
            )
            + "</section>"
        )

    if campaign is not None:
        campaign_lead, campaign_callout = campaign
        sections.append(
            '<section class="act" id="campaign">'
            "<h2><span class=\"act-num\">Раздел 6.</span> Кампания подтверждения</h2>"
            f'<p class="lead">{html.escape(campaign_lead)}</p>'
            f'<p class="callout">{html.escape(campaign_callout)}</p>'
            + (
                '<div class="chart-pair">'
                f"{campaign_chart}{_metric_table_html(campaign_rows)}"
                "</div>"
                if campaign_chart
                else _metric_table_html(campaign_rows)
            )
            + "<h3>Исключения на подтверждение</h3>"
            + _table_html(_CAMPAIGN_HEADERS, confirm_rows)
            + "</section>"
        )

    appendix_extra = ""
    if role_model_rows:
        appendix_extra = "<h3>Модель ролей</h3>" + _metric_table_html(role_model_rows)

    sections.append(
        '<section class="act" id="appendix">'
        "<h2><span class=\"act-num\">Приложение.</span> Технические метрики</h2>"
        "<p>Все числа получены прямыми запросами к базе.</p>"
        + _metric_table_html(metric_rows)
        + appendix_extra
        + (risk_chart if risk_chart else "")
        + (
            "<h3>Топ рисковых выдач</h3>" + _table_html(_RISK_HEADERS, risk_rows)
            if risk_rows
            else ""
        )
        + (
            "<h3>Кандидаты в SoD-правила</h3>"
            + _table_html(_SOD_CANDIDATE_HEADERS, sod_candidate_rows)
            if sod_candidate_rows
            else ""
        )
        + "<h3>Качество данных</h3>"
        + _table_html(_QUALITY_HEADERS, quality_rows)
        + hash_html
        + "</section>"
    )

    return (
        "<!DOCTYPE html>\n"
        '<html lang="ru">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{html.escape(PRODUCT_NAME)} — отчёт о правах доступа</title>\n"
        f'<link rel="icon" type="image/png" href="{app_icon.data_uri()}">\n'
        f"<style>{_STYLE}</style>\n"
        "</head>\n"
        "<body>\n"
        '<main class="report">\n'
        "<header class=\"masthead\">\n"
        f'<img class="brand" src="{app_icon.data_uri()}" '
        f'alt="Логотип: {html.escape(PRODUCT_NAME)}">\n'
        "<div>\n"
        f'<div class="eyebrow">{html.escape(PRODUCT_NAME)}. Демонстрационный отчёт</div>\n'
        "<h1>Отчёт об использовании прав доступа</h1>\n"
        '<p class="subtitle">Данные синтетические и воспроизводятся по seed. '
        "Программа только читает данные и ничего не меняет.</p>\n"
        "</div>\n"
        "</header>\n"
        + (kpi_html + "\n" if kpi_html else "")
        + toc_html
        + "\n".join(sections)
        + "\n<footer class=\"foot\">Данные синтетические. "
        "Отчёт собран программой без внешних ресурсов.</footer>\n"
        "</main>\n"
        "</body>\n"
        "</html>\n"
    )


# --- PDF ----------------------------------------------------------------------

def _pdf_table(headers: list[str], rows: list[list[str]], widths: list[float]) -> dict[str, Any]:
    return {"type": "table", "headers": headers, "rows": rows, "widths": widths}


def _build_pdf_blocks(analysis: dict[str, Any]) -> list[dict[str, Any]]:
    analysis = _as_dict(analysis)
    peers = _as_list(analysis.get("peers"))
    sod = _as_list(analysis.get("sod"))

    rate, _hero_label, act1_lead, act1_context = _act1_parts(analysis)

    usage_rows = _usage_table(analysis)
    peer_rows = _peer_table(analysis)
    sod_rows = _sod_table(analysis)
    quality_rows = _quality_table(analysis)
    metric_rows = _metric_table(analysis)
    role_model_rows = _role_model_rows(analysis)
    act4 = _act4_parts(analysis)
    campaign = _campaign_parts(analysis)
    campaign_rows = _campaign_rows(analysis)
    confirm_rows = _confirm_table(analysis)
    risk_rows = _risk_table(analysis)
    sod_candidate_rows = _sod_candidates_table(analysis)
    department_rows = _department_pdf_rows(analysis)
    bar_items = _bar_items(analysis)

    peer_intro = (
        "Число прав сотрудника сравнивается с медианой по его отделу "
        "и должности."
    )
    if len(peer_rows) > 1:
        peer_intro += f" Показаны {len(peer_rows)} сотрудников с наибольшим отклонением."
    peer_conclusion = _peer_conclusion(peers)
    sod_conclusion = _sod_conclusion(sod)
    dataset_hash = _text(analysis.get("dataset_hash"), default="")

    blocks: list[dict[str, Any]] = [
        {"type": "title", "text": f"{PRODUCT_NAME}. Отчёт об использовании прав доступа"},
        {
            "type": "paragraph",
            "text": "Данные синтетические и воспроизводятся по seed. "
                    "Программа только читает данные и ничего не меняет.",
        },
    ]

    tiles = _kpi_tiles(analysis)
    if tiles:
        blocks.append({"type": "kpi", "tiles": tiles})

    # Раздел 1
    blocks.append({"type": "heading", "text": "Раздел 1. Неиспользуемые права"})
    act1_headline = (
        f"{_fmt_pct(rate)} выдач не использовались за последние 12 месяцев. "
        if rate is not None
        else ""
    )
    blocks.append({"type": "paragraph", "text": act1_headline + act1_lead})
    if act1_context:
        blocks.append({"type": "paragraph", "text": act1_context})
    monthly = _monthly_items(analysis)
    if len(monthly) >= 2:
        blocks.append(
            {
                "type": "chart_area",
                "values": [item.get("events") for item in monthly],
                "labels": [charts.month_label(item.get("month")) for item in monthly],
                "caption": "События использования по месяцам",
                "color": charts.SKY,
                "height": 105.0,
            }
        )
    if usage_rows:
        blocks.append(_pdf_table(_USAGE_HEADERS, usage_rows, _USAGE_WIDTHS))
    else:
        blocks.append({"type": "paragraph", "text": "Нет данных."})

    # Раздел 2
    blocks.append({"type": "heading", "text": "Раздел 2. Сводка по отделам"})
    blocks.append(
        {
            "type": "paragraph",
            "text": "Численность, неиспользуемые выдачи, SoD-конфликты, "
                    "выбросы относительно группы и руководитель отдела.",
        }
    )
    if department_rows:
        blocks.append(
            _pdf_table(
                [
                    "Отдел",
                    "Сотрудники",
                    "Неиспользуемые выдачи",
                    "SoD",
                    "Выбросы",
                    "Высокая критичность",
                    "Руководитель",
                ],
                department_rows,
                [1.5, 0.8, 1.8, 0.5, 0.7, 1.1, 1.6],
            )
        )
    else:
        blocks.append({"type": "paragraph", "text": "Нет данных."})

    # Раздел 3
    blocks.append({"type": "heading", "text": "Раздел 3. Отклонения от группы"})
    blocks.append({"type": "paragraph", "text": peer_intro})
    blocks.append({"type": "paragraph", "text": peer_conclusion})
    if peer_rows:
        blocks.append(_pdf_table(_PEER_HEADERS, peer_rows, _PEER_WIDTHS))
    else:
        blocks.append({"type": "paragraph", "text": "Нет данных."})

    # Раздел 4
    blocks.append({"type": "heading", "text": "Раздел 4. Разделение обязанностей"})
    blocks.append({"type": "paragraph", "text": sod_conclusion})
    if sod_rows:
        blocks.append(_pdf_table(_SOD_HEADERS, sod_rows, _SOD_WIDTHS))
    else:
        blocks.append({"type": "paragraph", "text": "Нет данных."})

    # Раздел 5
    if act4 is not None:
        act4_lead, act4_callout = act4
        blocks.append(
            {"type": "heading", "text": "Раздел 5. Модель ролей", "need": 150.0}
        )
        blocks.append({"type": "paragraph", "text": act4_lead})
        blocks.append({"type": "paragraph", "text": act4_callout})
        coverage = _coverage_data(analysis)
        if coverage is not None:
            segments, center_value, center_label = coverage
            blocks.append(
                {
                    "type": "chart_donut",
                    "segments": segments,
                    "caption": "Покрытие фактического доступа моделью ролей",
                    "center_value": center_value,
                    "center_label": center_label,
                }
            )
        if role_model_rows:
            blocks.append(_pdf_table(_METRIC_HEADERS, role_model_rows, _METRIC_WIDTHS))

    # Кампания подтверждения
    if campaign is not None:
        campaign_lead, campaign_callout = campaign
        blocks.append(
            {"type": "heading", "text": "Раздел 6. Кампания подтверждения", "need": 150.0}
        )
        blocks.append({"type": "paragraph", "text": campaign_lead})
        blocks.append({"type": "paragraph", "text": campaign_callout})
        campaign_data = _campaign_data(analysis)
        if campaign_data is not None:
            segments, center_value = campaign_data
            blocks.append(
                {
                    "type": "chart_donut",
                    "segments": segments,
                    "caption": "Решения кампании подтверждения",
                    "center_value": center_value,
                    "center_label": "решений",
                }
            )
        if campaign_rows:
            blocks.append(_pdf_table(_METRIC_HEADERS, campaign_rows, _METRIC_WIDTHS))
        blocks.append({"type": "heading", "text": "Исключения на подтверждение"})
        if confirm_rows:
            blocks.append(_pdf_table(_CAMPAIGN_HEADERS, confirm_rows, [2.0, 1.6, 2.2, 1.4, 2.0, 0.8]))
        else:
            blocks.append({"type": "paragraph", "text": "Нет данных."})

    # Приложение
    blocks.append({"type": "heading", "text": "Приложение. Технические метрики"})
    blocks.append({
        "type": "paragraph",
        "text": "Все числа получены прямыми запросами к базе.",
    })
    if metric_rows:
        blocks.append(_pdf_table(_METRIC_HEADERS, metric_rows, _METRIC_WIDTHS))
    else:
        blocks.append({"type": "paragraph", "text": "Нет данных."})

    if role_model_rows:
        blocks.append({"type": "heading", "text": "Модель ролей"})
        blocks.append(_pdf_table(_METRIC_HEADERS, role_model_rows, _METRIC_WIDTHS))

    if risk_rows:
        blocks.append({"type": "heading", "text": "Топ рисковых выдач"})
        blocks.append(_pdf_table(_RISK_HEADERS, risk_rows, _RISK_WIDTHS))

    if sod_candidate_rows:
        blocks.append({"type": "heading", "text": "Кандидаты в SoD-правила"})
        blocks.append(
            _pdf_table(
                _SOD_CANDIDATE_HEADERS,
                sod_candidate_rows,
                _SOD_CANDIDATE_WIDTHS,
            )
        )

    if bar_items:
        blocks.append(
            {
                "type": "heading",
                "text": "Неиспользуемые выдачи по отделам",
                "need": 14.0 * len(bar_items) + 30.0,
            }
        )
        blocks.append(
            {
                "type": "chart_bars",
                "items": bar_items,
                "caption": "Доля неиспользуемых выдач по отделам, %",
                "max": 100.0,
            }
        )

    status_segments = _status_segments(analysis)
    if any(_num(segment.get("value")) > 0 for segment in status_segments):
        blocks.append(
            {"type": "heading", "text": "Динамика использования выдач", "need": 90.0}
        )
        blocks.append(
            {
                "type": "chart_stack",
                "segments": status_segments,
                "caption": "Статусы выдач по динамике использования",
            }
        )

    risk_items = _risk_items(analysis)
    if risk_items:
        blocks.append(
            {
                "type": "heading",
                "text": "Риск-оценка выдач",
                "need": 14.0 * len(risk_items) + 30.0,
            }
        )
        blocks.append(
            {
                "type": "chart_bars",
                "items": risk_items,
                "caption": "Риск-оценка выдач, баллы (красный — высокая критичность)",
                "label_width": 210.0,
            }
        )

    blocks.append({"type": "heading", "text": "Качество данных"})
    if quality_rows:
        blocks.append(_pdf_table(_QUALITY_HEADERS, quality_rows, _QUALITY_WIDTHS))
    else:
        blocks.append({"type": "paragraph", "text": "Нет данных."})

    if dataset_hash:
        blocks.append({"type": "paragraph", "text": f"SHA-256 датасета: {dataset_hash}"})

    return blocks


def write_campaign_csv(output_dir: str, analysis: dict[str, Any]) -> str:
    """Выгрузить кампанию подтверждения в CSV для рассылки владельцам.

    Разделитель «;» и UTF-8 BOM — чтобы файл корректно открывался в Excel.
    """
    path = os.path.join(output_dir, "campaign.csv")

    def cell(value: Any) -> str:
        return "" if value is None else str(value)

    campaign = _as_dict(analysis.get("campaign"))
    rows: list[list[str]] = []

    for item in _as_list(campaign.get("revoke_top")):
        if not isinstance(item, dict):
            continue
        rows.append(
            [
                "отозвать", cell(item.get("user_name")), cell(item.get("department")),
                cell(item.get("system")), cell(item.get("entitlement")), "",
                "", "", "", "не использовалось за 12 месяцев",
            ]
        )
    for item in _as_list(campaign.get("confirm_top")):
        if not isinstance(item, dict):
            continue
        rows.append(
            [
                "подтвердить", cell(item.get("user_name")), cell(item.get("department")),
                cell(item.get("system")), cell(item.get("entitlement")), "",
                cell(item.get("owner")), cell(item.get("expires_at")), "",
                "исключение вне ролей",
            ]
        )
    for item in _as_list(campaign.get("sod")) or _as_list(analysis.get("sod")):
        if not isinstance(item, dict):
            continue
        rows.append(
            [
                "устранить SoD", cell(item.get("user_name")),
                cell(item.get("department")), "", cell(item.get("entitlement_a")),
                cell(item.get("entitlement_b")), "", "", cell(item.get("severity")),
                "конфликт разделения обязанностей",
            ]
        )

    headers = [
        "действие", "сотрудник", "отдел", "система", "право", "право_2",
        "владелец", "срок", "уровень", "комментарий",
    ]
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh, delimiter=";")
        writer.writerow(headers)
        writer.writerows(rows)
    return path


def write_report(output_dir: str, analysis: dict[str, Any], db_path: str) -> dict[str, str]:
    """Собрать отчёт, записать HTML, PDF и CSV кампании в `output_dir`.
    Вернуть {"html": путь, "pdf": путь, "campaign_csv": путь}.
    """
    os.makedirs(output_dir, exist_ok=True)
    output_dir = os.path.abspath(output_dir)

    html_path = os.path.join(output_dir, "отчет.html")
    pdf_path = os.path.join(output_dir, "отчет.pdf")

    html_report = build_html_report(analysis, db_path)
    with open(html_path, "w", encoding="utf-8") as fh:
        fh.write(html_report)

    pdf.render_pdf(_build_pdf_blocks(analysis), pdf_path)
    campaign_csv = write_campaign_csv(output_dir, analysis)

    return {"html": html_path, "pdf": pdf_path, "campaign_csv": campaign_csv}
