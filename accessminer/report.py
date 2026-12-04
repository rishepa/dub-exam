"""Отрисовка отчёта: HTML + экспорт в PDF.

Три «экрана» + приложение:
  1) «Удар» — одно число + таблица неиспользуемых доступов (usage_gap_report).
  2) «Почему так вышло» — peer group отклонения.
  3) «Разделение обязанностей» — SoD-нарушения.
  Приложение — технические метрики (summary_numbers) + quality_report.

HTML должен быть автономным (инлайн-стили), читаемым, экспортируемым в PDF.
"""

from __future__ import annotations

from typing import Any

from . import pdf


def build_html_report(analysis: dict[str, Any], db_path: str) -> str:
    """Вернуть готовую HTML-строку отчёта.

    `analysis` — dict, содержащий ключи:
      summary (результат analytics.summary_numbers),
      usage_gap (список из usage_gap_report),
      peers (список из peer_group_deviations),
      sod (список из sod_violations),
      quality (список из ingest.quality_report).
    """
    raise NotImplementedError


def write_report(output_dir: str, analysis: dict[str, Any], db_path: str) -> dict[str, str]:
    """Собрать отчёт, записать HTML и PDF в `output_dir`.
    Вернуть {"html": путь, "pdf": путь}.
    """
    raise NotImplementedError
