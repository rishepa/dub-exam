"""Кампания подтверждения доступов (review workflow).

Собирает находки аналитики в единую квартальную кампанию: что отозвать,
что подтвердить у владельца, где устранить SoD-конфликт. Только чтение —
рекомендации, а не автоматический отзыв (см. non-goals в .set.md).
"""

from __future__ import annotations

from typing import Any

from . import analytics
from .db import connect


def build_campaign(
    db_path: str,
    roles_model: dict[str, Any],
    period: str = "2026-Q4",
    top_n: int = 30,
) -> dict[str, Any]:
    """Сформировать кампанию подтверждения.

    roles_model — результат miner.mine_roles (нужен ключ "exceptions").
    Возвращает:
      {
        "period": str,
        "summary": {to_revoke, to_confirm, sod_conflicts, total_items},
        "revoke_top": [...],   # топ назначений на отзыв (dead access)
        "confirm_top": [...],  # исключения вне ролей с назначенным владельцем
        "sod": [...],          # SoD-конфликты
      }
    """
    dead = analytics.dead_access_rate(db_path)
    sod = analytics.sod_violations(db_path)
    exceptions = roles_model.get("exceptions") or []

    confirm_top: list[dict[str, Any]] = []
    if exceptions:
        confirm_top = _exceptions_with_owners(db_path, exceptions, top_n)

    revoke_top = analytics.usage_gap_report(db_path, top_n)
    # Только dead-назначения — кандидаты на отзыв.
    revoke_top = [item for item in revoke_top if item.get("status") == "dead"]

    total = int(dead["dead"]) + len(exceptions) + len(sod)
    return {
        "period": period,
        "summary": {
            "to_revoke": int(dead["dead"]),
            "to_confirm": len(exceptions),
            "sod_conflicts": len(sod),
            "total_items": total,
        },
        "revoke_top": revoke_top,
        "confirm_top": confirm_top,
        "sod": sod,
    }


def _exceptions_with_owners(
    db_path: str, exceptions: list[Any], top_n: int
) -> list[dict[str, Any]]:
    """Превратить исключения (user_id, ent_id) в строки с владельцем и сроком.

    Владелец = руководитель пользователя (users.manager_id); если руководителя
    нет — пометка «нет владельца». Срок по умолчанию — +90 дней.
    """
    conn = connect(db_path)
    try:
        out: list[dict[str, Any]] = []
        for user_id, ent_id in exceptions[: max(top_n, 0)]:
            row = conn.execute(
                """
                SELECT
                    u.name AS user_name, u.department AS department,
                    m.name AS owner_name,
                    e.name AS entitlement, s.name AS system
                FROM users u
                LEFT JOIN users m ON m.id = u.manager_id
                JOIN entitlements e ON e.id = ?
                JOIN systems s ON s.id = e.system_id
                WHERE u.id = ?
                """,
                (ent_id, user_id),
            ).fetchone()
            if row is None:
                continue
            owner = row["owner_name"]
            out.append(
                {
                    "user_name": str(row["user_name"]),
                    "department": str(row["department"]),
                    "entitlement": str(row["entitlement"]),
                    "system": str(row["system"]),
                    "owner": str(owner) if owner else None,
                    "expires_in_days": 90,
                }
            )
        return out
    finally:
        conn.close()
