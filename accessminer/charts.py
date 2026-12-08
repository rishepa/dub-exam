"""Векторные графики для HTML-отчёта: чистый inline-SVG, без внешних ресурсов.

Каждая функция возвращает готовый HTML-фрагмент (`<figure>` со `<svg>` и
подписью) либо пустую строку, если данных нет. Всё детерминировано: один и
тот же `analysis` даёт побайтово одинаковый отчёт.

Графики не используют JavaScript, картинок и шрифтов из сети — отчёт остаётся
самодостаточным файлом, который можно отправить почтой или распечатать.
"""

from __future__ import annotations

import html
import math
from collections.abc import Sequence
from typing import Any

# Палитра отчёта: те же цвета, что в CSS (_STYLE в report.py).
INK = "#1d2939"
MUTED = "#667085"
GRID = "#e4e7ec"
TRACK = "#eef1f5"
ACCENT = "#b42318"
AMBER = "#b54708"
GREEN = "#027a48"
SKY = "#175cd3"
VIOLET = "#6941c6"
CARD = "#ffffff"

_MONTHS_SHORT = (
    "янв", "фев", "мар", "апр", "май", "июн",
    "июл", "авг", "сен", "окт", "ноя", "дек",
)


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def _fit_text(value: Any, max_chars: int) -> str:
    """Обрезать текст до примерно `max_chars` символов (SVG не умеет измерять)."""
    text = "" if value is None else str(value)
    if len(text) <= max_chars:
        return html.escape(text)
    return html.escape(text[: max_chars - 1].rstrip() + "…")


def _num(value: Any, digits: int = 1) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    if number != number or number in (float("inf"), float("-inf")):
        return 0.0
    return round(number, digits)


def _fmt_num(value: float) -> str:
    """Целое с разделением разрядов, как в остальном отчёте."""
    return f"{int(round(value)):,}".replace(",", " ")


def month_label(month: Any) -> str:
    """'2025-03' -> 'мар 25'; нестандартную строку не трогаем."""
    text = str(month or "")
    parts = text.split("-")
    if len(parts) >= 2 and parts[1].isdigit() and 1 <= int(parts[1]) <= 12:
        year = parts[0][2:] if len(parts[0]) == 4 else parts[0]
        return f"{_MONTHS_SHORT[int(parts[1]) - 1]} {year}"
    return text


def nice_max(value: float) -> float:
    """Подобрать круглый верхний предел оси: 1, 2, 2.5, 5, 10 · 10^n."""
    if value <= 0:
        return 1.0
    exponent = math.floor(math.log10(value))
    base = 10.0 ** exponent
    for multiplier in (1.0, 2.0, 2.5, 5.0, 10.0):
        if value <= multiplier * base:
            return multiplier * base
    return 10.0 * base


def _figure(
    inner: str,
    caption: str,
    *,
    width: int,
    height: int,
    legend: str = "",
    label: str = "",
    wide: bool = False,
) -> str:
    aria = _esc(label or caption)
    css = "chart chart-wide" if wide else "chart"
    return (
        f'<figure class="{css}">'
        f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="{aria}" '
        'preserveAspectRatio="xMidYMid meet">'
        f"<title>{_esc(caption)}</title>"
        f"{inner}</svg>"
        f"{legend}"
        f"<figcaption>{_esc(caption)}</figcaption>"
        "</figure>"
    )


def _legend(items: Sequence[dict[str, Any]]) -> str:
    if not items:
        return ""
    parts = []
    for item in items:
        color = _esc(item.get("color") or MUTED)
        label = _esc(item.get("label"))
        value = _esc(item.get("text") or "")
        parts.append(
            '<li><span class="legend-dot" style="background:'
            f'{color}"></span><span class="legend-label">{label}</span>'
            f'<span class="legend-value">{value}</span></li>'
        )
    return '<ul class="legend">' + "".join(parts) + "</ul>"


def empty_note(text: str = "Нет данных для графика.") -> str:
    return f'<p class="empty">{_esc(text)}</p>'


# --- горизонтальные полоски ---------------------------------------------------

def bars(
    items: Sequence[dict[str, Any]],
    *,
    caption: str,
    max_value: float = 100.0,
    color: str = ACCENT,
    value_suffix: str = "%",
    show_grid: bool = True,
    label_width: int = 196,
) -> str:
    """Столбики по категориям: подпись слева, значение справа.

    `items` — список {"label": str, "value": float, "text": str (необязательно),
    "color": str (необязательно)}. Цвет элемента важнее общего `color`.
    """
    rows = [item for item in items if isinstance(item, dict)]
    if not rows:
        return ""

    label_w = max(label_width, 80)
    value_w = 96
    width = 760
    row_h = 27
    bar_h = 13
    top = 12
    bottom = 8
    track_x = label_w + 12
    track_w = width - track_x - value_w - 8
    height = top + row_h * len(rows) + bottom
    limit = max(max_value, 1.0)

    parts: list[str] = []
    if show_grid:
        for step in range(0, 5):
            x = track_x + track_w * step / 4.0
            parts.append(
                f'<line x1="{x:.1f}" y1="{top - 4}" x2="{x:.1f}" '
                f'y2="{height - bottom}" stroke="{GRID}" stroke-width="1"/>'
            )
    for index, item in enumerate(rows):
        value = max(0.0, min(limit, _num(item.get("value"))))
        y = top + index * row_h
        bar_w = track_w * value / limit
        text = item.get("text")
        if text in (None, ""):
            text = f"{_num(value):.1f}".replace(".", ",") + value_suffix
        label = _fit_text(item.get("label"), int(label_w / 6.6))
        parts.append(
            f'<text x="0" y="{y + bar_h - 1:.1f}" font-size="12.5" '
            f'fill="{INK}">{label}</text>'
        )
        parts.append(
            f'<rect x="{track_x}" y="{y + 1:.1f}" width="{track_w}" height="{bar_h}" '
            f'rx="4" fill="{TRACK}"/>'
        )
        if bar_w > 0:
            fill = item.get("color") or color
            parts.append(
                f'<rect x="{track_x}" y="{y + 1:.1f}" width="{bar_w:.1f}" '
                f'height="{bar_h}" rx="4" fill="{_esc(fill)}">'
                f"<title>{_esc(item.get('label'))}: {_esc(text)}</title></rect>"
            )
        parts.append(
            f'<text x="{width}" y="{y + bar_h - 1:.1f}" font-size="12" '
            f'text-anchor="end" fill="{MUTED}">{_esc(text)}</text>'
        )
    return _figure(
        "".join(parts), caption, width=width, height=height, label=caption
    )


# --- динамика по месяцам ------------------------------------------------------

def area_series(
    values: Sequence[Any],
    labels: Sequence[Any],
    *,
    caption: str,
    color: str = SKY,
    unit: str = "",
) -> str:
    """Площадной график по месяцам: линия, заливка, сетка и точки с подсказками."""
    points = [_num(v) for v in values]
    if not points:
        return ""
    names = [month_label(label) for label in labels]
    if len(names) != len(points):
        names = [str(index + 1) for index in range(len(points))]

    width = 760
    height = 270
    left, right, top, bottom = 56, 26, 18, 40
    plot_w = width - left - right
    plot_h = height - top - bottom
    peak = nice_max(max(points + [0.0]))
    step_x = plot_w / max(len(points) - 1, 1)

    def px(index: int) -> float:
        return left + step_x * index

    def py(value: float) -> float:
        return top + plot_h - plot_h * (value / peak)

    parts: list[str] = []
    for line_index in range(5):
        value = peak * line_index / 4.0
        y = py(value)
        parts.append(
            f'<line x1="{left}" y1="{y:.1f}" x2="{width - right}" y2="{y:.1f}" '
            f'stroke="{GRID}" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{left - 8}" y="{y + 4:.1f}" font-size="10.5" '
            f'text-anchor="end" fill="{MUTED}">{_esc(_fmt_num(value))}</text>'
        )

    line = " ".join(f"{px(i):.1f},{py(v):.1f}" for i, v in enumerate(points))
    area = (
        f"{left},{py(0):.1f} " + line + f" {px(len(points) - 1):.1f},{py(0):.1f}"
    )
    parts.append(
        f'<polygon points="{area}" fill="{color}" fill-opacity="0.12" '
        f'stroke="none"/>'
    )
    parts.append(
        f'<polyline points="{line}" fill="none" stroke="{color}" '
        'stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round"/>'
    )

    label_every = 1 if len(points) <= 13 else 2
    for index, value in enumerate(points):
        title = f"{names[index]}: {_fmt_num(value)}"
        if unit:
            title += f" {unit}"
        parts.append(
            f'<circle cx="{px(index):.1f}" cy="{py(value):.1f}" r="3.6" '
            f'fill="{CARD}" stroke="{color}" stroke-width="2">'
            f"<title>{_esc(title)}</title></circle>"
        )
        if index % label_every == 0 or index == len(points) - 1:
            anchor = "middle"
            if index == 0:
                anchor = "start"
            elif index == len(points) - 1:
                anchor = "end"
            parts.append(
                f'<text x="{px(index):.1f}" y="{height - 14}" font-size="10.5" '
                f'text-anchor="{anchor}" fill="{MUTED}">{_esc(names[index])}</text>'
            )
    parts.append(
        f'<line x1="{left}" y1="{py(0):.1f}" x2="{width - right}" '
        f'y2="{py(0):.1f}" stroke="{MUTED}" stroke-width="1"/>'
    )
    return _figure("".join(parts), caption, width=width, height=height, label=caption)


# --- кольцевая диаграмма ------------------------------------------------------

def donut(
    segments: Sequence[dict[str, Any]],
    *,
    caption: str,
    center_value: str = "",
    center_label: str = "",
) -> str:
    """Кольцо по долям: {"label", "value", "color"}.

    Сегменты рисуются явными дугами (`path` + `A`), а не штриховой обводкой:
    так одинаково выглядят во всех браузерах и в печати.
    """
    data: list[dict[str, Any]] = []
    for item in segments:
        if not isinstance(item, dict):
            continue
        value = max(0.0, _num(item.get("value")))
        if value <= 0:
            continue
        data.append({**item, "value": value})
    total = sum(item["value"] for item in data)
    if not data or total <= 0:
        return ""

    size = 220
    center = size / 2.0
    radius = 82.0
    band = 30.0
    r_out = radius + band / 2.0
    r_in = radius - band / 2.0

    def point(r: float, degrees: float) -> tuple[float, float]:
        angle = math.radians(degrees)
        return center + r * math.sin(angle), center - r * math.cos(angle)

    def xy(r: float, degrees: float) -> str:
        x, y = point(r, degrees)
        return f"{x:.2f} {y:.2f}"

    parts: list[str] = [
        f'<circle cx="{center}" cy="{center}" r="{radius}" fill="none" '
        f'stroke="{TRACK}" stroke-width="{band}"/>'
    ]
    legend_items: list[dict[str, Any]] = []
    start = 0.0
    for item in data:
        share = item["value"] / total
        end = start + 360.0 * share
        color = _esc(item.get("color") or ACCENT)
        title = (
            f'<title>{_esc(item.get("label"))}: {_fmt_num(item["value"])} '
            f'({share * 100:.1f}%)</title>'
        )
        if end - start >= 359.99:
            # Дуга с совпадающими началом и концом в SVG не рисуется, поэтому
            # полное кольцо (единственный сегмент 100 %) делаем окружностью
            # с толстой обводкой.
            parts.append(
                f'<circle cx="{center}" cy="{center}" r="{radius}" fill="none" '
                f'stroke="{color}" stroke-width="{band}">{title}</circle>'
            )
        else:
            large = 1 if (end - start) > 180.0 else 0
            d = (
                f"M {xy(r_out, start)} "
                f"A {r_out:.2f} {r_out:.2f} 0 {large} 1 {xy(r_out, end)} "
                f"L {xy(r_in, end)} "
                f"A {r_in:.2f} {r_in:.2f} 0 {large} 0 {xy(r_in, start)} Z"
            )
            parts.append(
                f'<path d="{d}" fill="{color}" '
                'stroke="#ffffff" stroke-width="1.5" stroke-linejoin="round">'
                f"{title}</path>"
            )
        start = end
        legend_items.append(
            {
                "label": item.get("label"),
                "color": item.get("color") or ACCENT,
                "text": f"{_fmt_num(item['value'])} · {share * 100:.1f}%".replace(
                    ".", ","
                ),
            }
        )

    if center_value:
        parts.append(
            f'<text x="{center}" y="{center + 2}" text-anchor="middle" '
            f'font-size="30" font-weight="700" fill="{INK}">'
            f"{_esc(center_value)}</text>"
        )
    if center_label:
        parts.append(
            f'<text x="{center}" y="{center + 24}" text-anchor="middle" '
            f'font-size="11" fill="{MUTED}">{_esc(center_label)}</text>'
        )
    return _figure(
        "".join(parts),
        caption,
        width=size,
        height=size,
        legend=_legend(legend_items),
        label=caption,
    )


# --- составная полоса ---------------------------------------------------------

def stacked(
    segments: Sequence[dict[str, Any]],
    *,
    caption: str,
    total: float | None = None,
    unit: str = "",
) -> str:
    """Одна полоса, поделённая на доли: покрытие, статусы кампании и т.п."""
    data: list[dict[str, Any]] = []
    for item in segments:
        if not isinstance(item, dict):
            continue
        value = max(0.0, _num(item.get("value")))
        if value <= 0:
            continue
        data.append({**item, "value": value})
    if not data:
        return ""
    base = float(total) if total and total > 0 else sum(i["value"] for i in data)
    base = max(base, sum(i["value"] for i in data))

    width = 760
    height = 54
    bar_y = 12
    bar_h = 26
    parts = [
        f'<rect x="0" y="{bar_y}" width="{width}" height="{bar_h}" rx="6" '
        f'fill="{TRACK}"/>'
    ]
    x = 0.0
    legend_items: list[dict[str, Any]] = []
    for item in data:
        seg_w = width * item["value"] / base
        if seg_w > 0:
            parts.append(
                f'<rect x="{x:.1f}" y="{bar_y}" width="{max(seg_w - 2, 1.0):.1f}" '
                f'height="{bar_h}" rx="5" fill="{_esc(item.get("color") or ACCENT)}">'
                f'<title>{_esc(item.get("label"))}: {_fmt_num(item["value"])}'
                f"{_esc(unit)}</title></rect>"
            )
        share = item["value"] / base * 100.0
        legend_items.append(
            {
                "label": item.get("label"),
                "color": item.get("color") or ACCENT,
                "text": f"{_fmt_num(item['value'])} · {share:.0f}%",
            }
        )
        x += seg_w
    return _figure(
        "".join(parts),
        caption,
        width=width,
        height=height,
        legend=_legend(legend_items),
        label=caption,
        wide=True,
    )


# --- спарклайн для плиток KPI -------------------------------------------------

def sparkline(
    values: Sequence[Any], *, color: str = SKY, width: int = 120, height: int = 34
) -> str:
    points = [_num(v) for v in values]
    if len(points) < 2:
        return ""
    peak = max(points + [0.0]) or 1.0
    step = width / (len(points) - 1)
    coords = " ".join(
        f"{step * i:.1f},{height - 3 - (height - 8) * (v / peak):.1f}"
        for i, v in enumerate(points)
    )
    return (
        f'<svg class="spark" viewBox="0 0 {width} {height}" aria-hidden="true" '
        'preserveAspectRatio="none">'
        f'<polyline points="{coords}" fill="none" stroke="{color}" '
        'stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>'
        "</svg>"
    )


# --- плитки KPI ---------------------------------------------------------------

def kpi_tiles(tiles: Sequence[dict[str, Any]]) -> str:
    """Ряд карточек с ключевыми числами: {"label", "value", "note", "color"}."""
    items = [tile for tile in tiles if isinstance(tile, dict)]
    if not items:
        return ""
    parts = []
    for tile in items:
        color = _esc(tile.get("color") or ACCENT)
        note = tile.get("note")
        spark = tile.get("spark") or ""
        parts.append(
            f'<div class="kpi" style="--kpi-accent:{color}">'
            f'<div class="kpi-label">{_esc(tile.get("label"))}</div>'
            f'<div class="kpi-value">{_esc(tile.get("value"))}</div>'
            + (f'<div class="kpi-spark">{spark}</div>' if spark else "")
            + (f'<div class="kpi-note">{_esc(note)}</div>' if note else "")
            + "</div>"
        )
    return '<div class="kpi-row">' + "".join(parts) + "</div>"
