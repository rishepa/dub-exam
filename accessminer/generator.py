"""Генератор детерминированного синтетического датасета.

Реализуй функции по контракту из SPEC.md. Только stdlib, только `random.Random(seed)`.
Пишет CSV (имена из `model.CSV_FILES`) в заданный каталог. Все id — явные, сквозные.
"""

from __future__ import annotations

import hashlib
import os
from typing import Any


def generate(directory: str, seed: int = 20261204, num_users: int = 2500) -> dict[str, Any]:
    """Сгенерировать полный датасет в `directory` и вернуть summary.

    Summary должен содержать как минимум ключи:
      counts: dict таблица->число строк
      num_users, num_systems, num_entitlements, num_assignments, num_roles,
      dead_access_rate (float 0..1), outlier (dict с информацией о выбивающемся сотруднике).

    Заложенные сюжеты и целевые числа — в SPEC.md. Реализовать ВСЕ.
    """
    raise NotImplementedError


def dataset_hash(directory: str) -> str:
    """SHA-256 от канонического дампа CSV (сортировка строк внутри файла), hex-digest.

    Нужен, чтобы доказать детерминизм: одинаковый seed -> одинаковый hash.
    """
    raise NotImplementedError
