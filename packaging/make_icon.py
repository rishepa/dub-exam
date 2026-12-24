"""Сборка иконки аналитической системы учёта и контроля прав доступа: PNG и ICO.

Скрипт запускается вручную при изменении логотипа (Pillow нужен только здесь,
в рантайме программа обходится стандартной библиотекой)::

    python -m pip install pillow
    python packaging/make_icon.py

Результат:
  packaging/accessminer.png   — 512×512 RGBA (источник)
  packaging/accessminer.ico   — многоразмерный ICO для Windows-сборки
  accessminer/icon.py         — base64-PNG 128×128 для HTML-отчёта и tkinter
"""

from __future__ import annotations

import base64
import io
import math
import os

from PIL import Image, ImageDraw

SIZE = 512
SCALE = 4  # рисуем крупнее и уменьшаем — так края гладкие

NAVY_TOP = (36, 52, 74)
NAVY_BOTTOM = (17, 24, 34)
SHIELD = (47, 66, 92)
SHIELD_EDGE = (94, 118, 148)
BAR_GRAY = (152, 162, 179)
BAR_AMBER = (247, 144, 9)
BAR_RED = (240, 68, 56)
BADGE = (18, 183, 106)
WHITE = (255, 255, 255)


def _rounded_mask(size: int, radius: float) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    draw = ImageDraw.Draw(mask)
    draw.rounded_rectangle((0, 0, size - 1, size - 1), radius=radius, fill=255)
    return mask


def _gradient(size: int, top: tuple[int, int, int], bottom: tuple[int, int, int]) -> Image.Image:
    grad = Image.new("RGB", (1, size))
    pixels = grad.load()
    for y in range(size):
        t = y / max(size - 1, 1)
        pixels[0, y] = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
    return grad.resize((size, size))


def _shield_points(size: int) -> list[tuple[float, float]]:
    """Контур щита: арка сверху, плавные бока и скругление к нижнему острию."""
    w = size * 0.44
    cx = size / 2
    right = cx + w / 2
    top = size * 0.24
    shoulder = size * 0.05
    waist = size * 0.60
    tip = size * 0.80
    inset = w * 0.06

    points: list[tuple[float, float]] = []
    # Верхняя арка: от левого края через центр к правому.
    for step in range(24):
        angle = math.pi - math.pi * step / 23
        points.append((cx + (w / 2) * math.cos(angle), top - shoulder * math.sin(angle)))
    # Правый бок с лёгким сужением к «талии».
    for step in range(1, 12):
        t = step / 11
        points.append((right - inset * t, top + (waist - top) * t))
    # Скругление от талии к острию (квадратичная кривая Безье).
    p0 = (right - inset, waist)
    p1 = (right - inset, tip - (tip - waist) * 0.35)
    p2 = (cx, tip)
    for step in range(1, 17):
        t = step / 16
        x = (1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t * t * p2[0]
        y = (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t * t * p2[1]
        points.append((x, y))
    # Левая половина — зеркальное отражение правой.
    mirrored = [(size - x, y) for x, y in reversed(points)]
    return points + mirrored


def _bar(
    draw: ImageDraw.ImageDraw,
    x: float,
    base_y: float,
    width: float,
    height: float,
    color: tuple[int, int, int],
    radius: float,
) -> None:
    draw.rounded_rectangle(
        (x, base_y - height, x + width, base_y), radius=radius, fill=color
    )


def build(size: int = SIZE) -> Image.Image:
    big = size * SCALE
    image = Image.new("RGBA", (big, big), (0, 0, 0, 0))

    tile = _gradient(big, NAVY_TOP, NAVY_BOTTOM).convert("RGBA")
    tile.putalpha(_rounded_mask(big, big * (96 / 512)))
    image.alpha_composite(tile)

    draw = ImageDraw.Draw(image)

    # Щит: заливка и мягкая обводка.
    shield = _shield_points(big)
    draw.polygon(shield, fill=SHIELD)
    draw.line(shield + [shield[0]], fill=SHIELD_EDGE, width=max(2, int(big * 0.008)))

    # Три столбика: чем правее, тем «рисковее» цвет.
    base = big * 0.615
    bar_w = big * 0.072
    gap = big * 0.045
    total_w = bar_w * 3 + gap * 2
    start = big / 2 - total_w / 2
    _bar(draw, start, base, bar_w, big * 0.105, BAR_GRAY, bar_w * 0.28)
    _bar(draw, start + bar_w + gap, base, bar_w, big * 0.165, BAR_AMBER, bar_w * 0.28)
    _bar(
        draw,
        start + (bar_w + gap) * 2,
        base,
        bar_w,
        big * 0.225,
        BAR_RED,
        bar_w * 0.28,
    )

    # Значок «проверено» в правом нижнем углу: белое кольцо, зелёный круг, галочка.
    cx, cy = big * 0.745, big * 0.745
    ring_r = big * 0.125
    draw.ellipse(
        (cx - ring_r, cy - ring_r, cx + ring_r, cy + ring_r), fill=WHITE
    )
    badge_r = big * 0.108
    draw.ellipse(
        (cx - badge_r, cy - badge_r, cx + badge_r, cy + badge_r), fill=BADGE
    )
    check = [
        (cx - badge_r * 0.46, cy + badge_r * 0.02),
        (cx - badge_r * 0.10, cy + badge_r * 0.38),
        (cx + badge_r * 0.50, cy - badge_r * 0.34),
    ]
    draw.line(check, fill=WHITE, width=int(big * 0.026), joint="curve")

    return image.resize((size, size), Image.LANCZOS)


def main() -> None:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    png_path = os.path.join(root, "packaging", "accessminer.png")
    ico_path = os.path.join(root, "packaging", "accessminer.ico")
    module_path = os.path.join(root, "accessminer", "icon.py")

    icon = build(SIZE)
    icon.save(png_path)

    sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    icon.save(ico_path, format="ICO", sizes=sizes)

    small = icon.resize((128, 128), Image.LANCZOS)
    buffer = io.BytesIO()
    small.save(buffer, format="PNG", optimize=True)
    payload = base64.b64encode(buffer.getvalue()).decode("ascii")
    chunks = [payload[i : i + 88] for i in range(0, len(payload), 88)]
    body = "\n".join(f'    "{chunk}"' for chunk in chunks)
    with open(module_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(
            '"""Иконка приложения (base64-PNG 128×128), сгенерирована make_icon.py.\n\n'
            "Файл нужен, чтобы HTML-отчёт и окно tkinter не зависели от внешних\n"
            "ресурсов: иконка вшита в код.\n"
            '"""\n\n'
            "from __future__ import annotations\n\n"
            "import base64\n\n"
            "PNG_BASE64 = (\n"
            f"{body}\n"
            ")\n\n\n"
            'def png_bytes() -> bytes:\n'
            '    """Вернуть PNG-иконку как bytes."""\n'
            "    return base64.b64decode(PNG_BASE64)\n\n\n"
            'def data_uri() -> str:\n'
            '    """Вернуть data-URI для HTML (<img src>) и favicon."""\n'
            '    return "data:image/png;base64," + PNG_BASE64\n'
        )

    print(f"PNG: {png_path}")
    print(f"ICO: {ico_path}")
    print(f"Модуль: {module_path} ({len(payload)} символов base64)")


if __name__ == "__main__":
    main()
