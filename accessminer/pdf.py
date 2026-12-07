"""Минимальный PDF-рендер на чистом Python (без внешних библиотек).

Встраивает TrueType-шрифт с кириллицей (ищется на системе) как CIDFontType2 /
Identity-H и рисует текст. Если шрифт не найден — деградирует до Helvetica (latin-1,
не-latin символы заменяются на '?'). Детерминирован: один вход -> один выход.

Поддерживаемые блоки (см. render_pdf):
  {"type": "title", "text": str}
  {"type": "heading", "text": str}
  {"type": "paragraph", "text": str}
  {"type": "table", "headers": [str], "rows": [[str, ...]], "widths": [float]}
  {"type": "spacer", "height": float}
  {"type": "kpi", "tiles": [{"label", "value", "note", "color"}]}
  {"type": "chart_bars", "items": [{"label", "value", "text", "color"}],
   "caption": str, "max": float}
  {"type": "chart_area", "values": [float], "labels": [str], "caption": str,
   "color": str, "height": float}
  {"type": "chart_donut", "segments": [{"label", "value", "color"}],
   "caption": str, "center_value": str, "center_label": str}
  {"type": "chart_stack", "segments": [...], "caption": str}
"""

from __future__ import annotations

import math
import os
import struct
from typing import Any

from .charts import nice_max

PAGE_W = 595.276  # A4 в пунктах
PAGE_H = 841.89
MARGIN = 42.0

_BODY = 9.5
_HEADING = 13.0
_TITLE = 18.0
_LEADING = 1.35

# Палитра графиков (совпадает с HTML-отчётом и иконкой).
INK = "#1d2939"
MUTED = "#667085"
GRID = "#e4e7ec"
TRACK = "#eef1f5"
ACCENT = "#b42318"
AMBER = "#b54708"
GREEN = "#027a48"
SKY = "#175cd3"
VIOLET = "#6941c6"


# --- разбор TrueType (только нужные таблицы) ---------------------------------

def _u16(b: bytes, o: int) -> int:
    return struct.unpack_from(">H", b, o)[0]


def _u32(b: bytes, o: int) -> int:
    return struct.unpack_from(">I", b, o)[0]


def _s16(b: bytes, o: int) -> int:
    return struct.unpack_from(">h", b, o)[0]


def _cmap4(data: bytes, off: int) -> dict[int, int]:
    seg_count = _u16(data, off + 6) // 2
    end_codes = [_u16(data, off + 14 + 2 * i) for i in range(seg_count)]
    start_codes = [_u16(data, off + 16 + 2 * seg_count + 2 * i) for i in range(seg_count)]
    id_delta = [_s16(data, off + 16 + 4 * seg_count + 2 * i) for i in range(seg_count)]
    id_range_off_pos = off + 16 + 6 * seg_count
    id_range_off = [_u16(data, id_range_off_pos + 2 * i) for i in range(seg_count)]
    mapping: dict[int, int] = {}
    for i in range(seg_count):
        start, end = start_codes[i], end_codes[i]
        if start == 0xFFFF and end == 0xFFFF:
            continue
        for c in range(start, end + 1):
            if id_range_off[i] == 0:
                gid = (c + id_delta[i]) & 0xFFFF
            else:
                addr = id_range_off_pos + 2 * i + id_range_off[i] + 2 * (c - start)
                gid = _u16(data, addr)
                if gid != 0:
                    gid = (gid + id_delta[i]) & 0xFFFF
            if gid != 0:
                mapping[c] = gid
    return mapping


def _cmap12(data: bytes, off: int) -> dict[int, int]:
    n_groups = _u32(data, off + 12)
    mapping: dict[int, int] = {}
    for g in range(n_groups):
        p = off + 16 + 12 * g
        start = _u32(data, p)
        end = _u32(data, p + 4)
        start_gid = _u32(data, p + 8)
        for c in range(start, end + 1):
            mapping[c] = start_gid + (c - start)
    return mapping


def _parse_ttf(data: bytes) -> dict[str, Any]:
    num_tables = _u16(data, 4)
    tables: dict[str, tuple[int, int]] = {}
    for i in range(num_tables):
        rec = 12 + 16 * i
        tag = data[rec:rec + 4].decode("latin1")
        tables[tag] = (_u32(data, rec + 8), _u32(data, rec + 12))

    def get(tag: str) -> bytes:
        off, length = tables[tag]
        return data[off:off + length]

    head = get("head")
    units_per_em = _u16(head, 18)
    bbox = (_s16(head, 36), _s16(head, 38), _s16(head, 40), _s16(head, 42))
    hhea = get("hhea")
    ascender = _s16(hhea, 4)
    descender = _s16(hhea, 6)
    num_hmetrics = _u16(hhea, 34)
    num_glyphs = _u16(get("maxp"), 4)

    hmtx = get("hmtx")
    advances = []
    for g in range(num_glyphs):
        adv = _u16(hmtx, (g if g < num_hmetrics else num_hmetrics - 1) * 4)
        advances.append(adv)

    cmap_data = get("cmap")
    n_sub = _u16(cmap_data, 2)
    subs = [
        (_u16(cmap_data, 4 + 8 * i), _u16(cmap_data, 6 + 8 * i), _u32(cmap_data, 8 + 8 * i))
        for i in range(n_sub)
    ]

    mapping: dict[int, int] = {}
    for _pid, _eid, off in subs:  # формат 12 (полный Unicode)
        if _u16(cmap_data, off) == 12:
            mapping = _cmap12(cmap_data, off)
            break
    else:
        for _pid, _eid, off in subs:  # формат 4 (BMP)
            if _u16(cmap_data, off) == 4:
                mapping = _cmap4(cmap_data, off)
                break

    reverse: dict[int, int] = {}
    for c, gid in mapping.items():
        reverse.setdefault(gid, c)

    cap_height, stem_v = 700, 80
    os2 = tables.get("OS/2")
    if os2 is not None:
        off, _ = os2
        cap_height = _s16(data, off + 88) or 700
        stem_v = _s16(data, off + 84) or 80

    return {
        "units_per_em": units_per_em,
        "bbox": bbox,
        "ascender": ascender,
        "descender": descender,
        "num_glyphs": num_glyphs,
        "advances": advances,
        "mapping": mapping,
        "reverse": reverse,
        "cap_height": cap_height,
        "stem_v": stem_v,
    }


def _find_font() -> str | None:
    windir = os.environ.get("WINDIR", r"C:\Windows")
    candidates = [
        os.environ.get("ACCESSMINER_FONT"),
        # Windows
        os.path.join(windir, "Fonts", "segoeui.ttf"),
        os.path.join(windir, "Fonts", "arial.ttf"),
        os.path.join(windir, "Fonts", "calibri.ttf"),
        os.path.join(windir, "Fonts", "tahoma.ttf"),
        os.path.join(windir, "Fonts", "times.ttf"),
        # macOS
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/Library/Fonts/Arial.ttf",
        # Linux
        "/usr/share/fonts/TTF/OpenSans-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/TTF/Vera.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ]
    for path in candidates:
        if path and os.path.exists(path):
            return path
    return None


# --- компоновка ---------------------------------------------------------------

def _escape_text(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


class _Font:
    def __init__(self, ttf: dict | None):
        self.ttf = ttf
        if ttf is None:
            return
        self.scale = 1000.0 / ttf["units_per_em"]
        self.adv = [max(0, round(a * self.scale)) for a in ttf["advances"]]
        self.mapping = ttf["mapping"]
        self.reverse = ttf["reverse"]

    def char_width(self, ch: str, size: float) -> float:
        if self.ttf is None:
            return 0.5 * size
        gid = self.mapping.get(ord(ch))
        if gid is None:
            return 0.5 * size
        return self.adv[gid] * size / 1000.0

    def text_width(self, s: str, size: float) -> float:
        return sum(self.char_width(c, size) for c in s)

    def encode(self, s: str) -> str:
        # Identity-H: CID = glyph id, 2 байта на символ (big-endian hex)
        if self.ttf is None:
            return "".join(f"{b:02X}" for b in s.encode("latin1", "replace"))
        out = []
        fallback = self.mapping.get(ord("?"), 0)
        for ch in s:
            gid = self.mapping.get(ord(ch), fallback)
            out.append(f"{gid:04X}")
        return "".join(out)


def _wrap(text: str, font: _Font, size: float, max_w: float) -> list[str]:
    words = text.split()
    if not words:
        return [""]
    lines: list[str] = []
    cur = ""
    for w in words:
        cand = w if not cur else cur + " " + w
        if font.text_width(cand, size) <= max_w or not cur:
            cur = cand
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


# --- графика: примитивы -------------------------------------------------------

def _rgb(color: str) -> tuple[float, float, float]:
    text = str(color or "").strip().lstrip("#")
    if len(text) == 3:
        text = "".join(ch * 2 for ch in text)
    if len(text) != 6:
        return (0.0, 0.0, 0.0)
    try:
        return (
            int(text[0:2], 16) / 255.0,
            int(text[2:4], 16) / 255.0,
            int(text[4:6], 16) / 255.0,
        )
    except ValueError:
        return (0.0, 0.0, 0.0)


def _fill(color: str) -> str:
    r, g, b = _rgb(color)
    return f"{r:.3f} {g:.3f} {b:.3f} rg"


def _stroke(color: str) -> str:
    r, g, b = _rgb(color)
    return f"{r:.3f} {g:.3f} {b:.3f} RG"


def _tint(color: str, amount: float = 0.86) -> str:
    """Смешать цвет с белым: светлая заливка площади под графиком."""
    r, g, b = _rgb(color)
    mixed = [round(255.0 * ((1.0 - amount) * c + amount)) for c in (r, g, b)]
    return "#{:02x}{:02x}{:02x}".format(*(max(0, min(255, int(v))) for v in mixed))


def _fmt_int(value: Any) -> str:
    try:
        return f"{int(round(float(value))):,}".replace(",", " ")
    except (TypeError, ValueError):
        return "0"


def _txt(
    font: _Font, x: float, y: float, text: str, size: float, color: str, align: str = "left"
) -> str:
    width = font.text_width(text, size)
    if align == "right":
        x -= width
    elif align == "center":
        x -= width / 2.0
    return (
        f"BT /F1 {size} Tf {_fill(color)} {x:.2f} {y:.2f} Td "
        f"<{font.encode(text)}> Tj ET"
    )


def _fit(font: _Font, text: str, size: float, max_w: float) -> str:
    """Обрезать строку с многоточием, чтобы она влезла в ширину."""
    if font.text_width(text, size) <= max_w:
        return text
    cut = text
    while cut and font.text_width(cut + "…", size) > max_w:
        cut = cut[:-1]
    return (cut.rstrip() + "…") if cut else ""


def _pt(cx: float, cy: float, r: float, degrees: float) -> tuple[float, float]:
    angle = math.radians(degrees)
    return cx + r * math.cos(angle), cy + r * math.sin(angle)


def _arc(
    cx: float, cy: float, r: float, a_start: float, a_end: float, clockwise: bool
) -> list[str]:
    """Дуга окружности кривыми Безье (по 90°), координаты — в точках PDF."""
    total = a_start - a_end if clockwise else a_end - a_start
    steps = max(1, int(math.ceil(abs(total) / 90.0)))
    step = total / steps
    ops: list[str] = []
    angle = a_start
    x, y = _pt(cx, cy, r, angle)
    ops.append(f"{x:.2f} {y:.2f} m")
    for _ in range(steps):
        nxt = angle - step if clockwise else angle + step
        alpha = 4.0 / 3.0 * math.tan(abs(math.radians(step)) / 4.0)
        x0, y0 = _pt(cx, cy, r, angle)
        x3, y3 = _pt(cx, cy, r, nxt)
        sign = 1.0 if clockwise else -1.0
        t0 = (sign * math.sin(math.radians(angle)), -sign * math.cos(math.radians(angle)))
        t1 = (sign * math.sin(math.radians(nxt)), -sign * math.cos(math.radians(nxt)))
        x1 = x0 + alpha * r * t0[0]
        y1 = y0 + alpha * r * t0[1]
        x2 = x3 - alpha * r * t1[0]
        y2 = y3 - alpha * r * t1[1]
        ops.append(f"{x1:.2f} {y1:.2f} {x2:.2f} {y2:.2f} {x3:.2f} {y3:.2f} c")
        angle = nxt
    return ops


def _circle_ops(cx: float, cy: float, r: float) -> str:
    ops = _arc(cx, cy, r, 90.0, -270.0, True)
    return " ".join(ops) + " h"


def _donut_segment(
    cx: float, cy: float, r_in: float, r_out: float, a_start: float, a_end: float
) -> str:
    parts = _arc(cx, cy, r_out, a_start, a_end, True)
    x_in, y_in = _pt(cx, cy, r_in, a_end)
    parts.append(f"{x_in:.2f} {y_in:.2f} l")
    inner = _arc(cx, cy, r_in, a_end, a_start, False)
    parts.append(inner[0][:-1] + "l")
    parts.extend(inner[1:])
    parts.append("h")
    return " ".join(parts)


# --- графика: блоки -----------------------------------------------------------

def _chart_kpi(font: _Font, block: dict[str, Any], width: float) -> tuple[list[str], float]:
    tiles = [tile for tile in block.get("tiles", []) if isinstance(tile, dict)]
    if not tiles:
        return [], 0.0
    per_row = 3
    gap = 7.0
    tile_w = (width - gap * (per_row - 1)) / per_row
    tile_h = 46.0
    rows = (len(tiles) + per_row - 1) // per_row
    total_h = rows * tile_h + (rows - 1) * 6.0
    ops: list[str] = []
    for index, tile in enumerate(tiles):
        col = index % per_row
        row = index // per_row
        x = col * (tile_w + gap)
        y = total_h - (row + 1) * tile_h - row * 6.0
        ops.append(f"{_fill('#f9fafb')} {x:.2f} {y:.2f} {tile_w:.2f} {tile_h:.2f} re f")
        ops.append(
            f"{_fill(str(tile.get('color') or ACCENT))} {x:.2f} {y:.2f} 2.4 {tile_h:.2f} re f"
        )
        label = str(tile.get("label", "")).upper()
        ops.append(_txt(font, x + 8, y + tile_h - 12, _fit(font, label, 6.2, tile_w - 14), 6.2, MUTED))
        ops.append(
            _txt(font, x + 8, y + tile_h - 27, _fit(font, str(tile.get("value", "")), 13, tile_w - 14), 13, INK)
        )
        note = str(tile.get("note", ""))
        if note:
            ops.append(_txt(font, x + 8, y + 8, _fit(font, note, 6.0, tile_w - 14), 6.0, MUTED))
    return ops, total_h


def _chart_bars(font: _Font, block: dict[str, Any], width: float) -> tuple[list[str], float]:
    items = [item for item in block.get("items", []) if isinstance(item, dict)]
    if not items:
        return [], 0.0
    label_w = float(block.get("label_width", 150.0))
    value_w = 78.0
    row_h = 14.0
    track_x = label_w + 6.0
    track_w = max(width - label_w - value_w - 10.0, 30.0)
    values = []
    for item in items:
        try:
            values.append(max(0.0, float(item.get("value") or 0.0)))
        except (TypeError, ValueError):
            values.append(0.0)
    limit = float(block.get("max") or max(values + [1.0])) or 1.0
    caption = str(block.get("caption", ""))
    total_h = row_h * len(items) + (12.0 if caption else 4.0)

    ops: list[str] = []
    y = total_h - row_h
    for item, value in zip(items, values, strict=True):
        label = _fit(font, str(item.get("label", "")), 7.6, label_w - 4)
        ops.append(_txt(font, 0.0, y + 2, label, 7.6, INK))
        ops.append(f"{_fill(TRACK)} {track_x:.2f} {y:.2f} {track_w:.2f} 5.5 re f")
        bar_w = track_w * min(1.0, value / limit)
        if bar_w > 0.2:
            color = str(item.get("color") or block.get("color") or ACCENT)
            ops.append(f"{_fill(color)} {track_x:.2f} {y:.2f} {bar_w:.2f} 5.5 re f")
        text = str(item.get("text") or _fmt_int(value))
        ops.append(_txt(font, width, y + 2, _fit(font, text, 7.0, value_w), 7.0, MUTED, "right"))
        y -= row_h
    if caption:
        ops.append(_txt(font, 0.0, 0.0, _fit(font, caption, 6.6, width), 6.6, MUTED))
    return ops, total_h


def _chart_area(font: _Font, block: dict[str, Any], width: float) -> tuple[list[str], float]:
    values: list[float] = []
    for value in block.get("values", []) or []:
        try:
            values.append(max(0.0, float(value)))
        except (TypeError, ValueError):
            values.append(0.0)
    if not values:
        return [], 0.0
    labels = [str(label) for label in block.get("labels", [])] or [
        str(i + 1) for i in range(len(values))
    ]
    caption = str(block.get("caption", ""))
    color = str(block.get("color") or SKY)
    chart_h = float(block.get("height", 120.0))
    total_h = chart_h + (14.0 if caption else 4.0)

    left, right = 34.0, width - 4.0
    bottom = (12.0 if caption else 0.0) + 10.0
    top = total_h - 6.0
    plot_w = right - left
    plot_h = top - bottom
    peak = nice_max(max(values + [0.0]))
    ops: list[str] = []

    for step in range(5):
        value = peak * step / 4.0
        y = bottom + plot_h * step / 4.0
        ops.append(f"{_stroke(GRID)} 0.5 w 0 {y:.2f} m {width:.2f} {y:.2f} l S")
        ops.append(_txt(font, left - 4, y - 2, _fmt_int(value), 6.2, MUTED, "right"))

    def px(index: int) -> float:
        return left + plot_w * (index / max(len(values) - 1, 1))

    def py(value: float) -> float:
        return bottom + plot_h * (value / peak)

    coords = [(px(i), py(v)) for i, v in enumerate(values)]
    area = (
        f"{left:.2f} {bottom:.2f} m "
        + " ".join(f"{x:.2f} {y:.2f} l" for x, y in coords)
        + f" {right:.2f} {bottom:.2f} l h f"
    )
    ops.append(f"{_fill(_tint(color))} {area}")
    line = f"{_stroke(color)} 1.5 w {coords[0][0]:.2f} {coords[0][1]:.2f} m " + " ".join(
        f"{x:.2f} {y:.2f} l" for x, y in coords[1:]
    ) + " S"
    ops.append(line)
    for x, y in coords:
        ops.append(f"{_fill('#ffffff')} {_circle_ops(x, y, 2.0)} f")
        ops.append(f"{_stroke(color)} 1.0 w {_circle_ops(x, y, 2.0)} S")

    step = max(1, len(values) // 6)
    for index in range(0, len(values), step):
        ops.append(
            _txt(font, px(index), bottom - 8, labels[index] if index < len(labels) else "", 6.0, MUTED, "center")
        )
    if caption:
        ops.append(_txt(font, 0.0, 0.0, _fit(font, caption, 6.6, width), 6.6, MUTED))
    return ops, total_h


def _chart_donut(font: _Font, block: dict[str, Any], width: float) -> tuple[list[str], float]:
    segments: list[dict[str, Any]] = []
    for item in block.get("segments", []) or []:
        if not isinstance(item, dict):
            continue
        try:
            value = max(0.0, float(item.get("value") or 0.0))
        except (TypeError, ValueError):
            value = 0.0
        if value > 0:
            segments.append({**item, "value": value})
    total = sum(item["value"] for item in segments)
    if not segments or total <= 0:
        return [], 0.0

    caption = str(block.get("caption", ""))
    size = 92.0
    total_h = size + (14.0 if caption else 4.0)
    cx = size / 2.0
    cy = (total_h if not caption else total_h - 4.0) - size / 2.0
    r_out = size / 2.0 - 1.0
    r_in = r_out * 0.62

    ops: list[str] = []
    angle = 90.0
    for item in segments:
        sweep = 360.0 * item["value"] / total
        end = angle - sweep
        path = _donut_segment(cx, cy, r_in, r_out, angle, end)
        ops.append(f"{_fill(str(item.get('color') or ACCENT))} {path} f")
        ops.append(f"{_stroke('#ffffff')} 1.2 w {path} S")
        angle = end

    center_value = str(block.get("center_value", ""))
    center_label = str(block.get("center_label", ""))
    if center_value:
        ops.append(_txt(font, cx, cy - 1, center_value, 11.5, INK, "center"))
    if center_label:
        ops.append(_txt(font, cx, cy - 12, _fit(font, center_label, 5.6, r_in * 1.7), 5.6, MUTED, "center"))

    legend_x = size + 16.0
    legend_w = width - legend_x
    legend_y = (total_h if not caption else total_h - 4.0) - 8.0
    for item in segments:
        share = item["value"] / total * 100.0
        ops.append(
            f"{_fill(str(item.get('color') or ACCENT))} {legend_x:.2f} {legend_y - 1:.2f} 6 6 re f"
        )
        label = _fit(font, str(item.get("label", "")), 7.4, legend_w - 12)
        ops.append(_txt(font, legend_x + 10, legend_y, label, 7.4, INK))
        value_text = f"{_fmt_int(item['value'])} · {share:.1f}%".replace(".", ",")
        ops.append(_txt(font, legend_x + 10, legend_y - 8, value_text, 6.4, MUTED))
        legend_y -= 18.0
    if caption:
        ops.append(_txt(font, 0.0, 0.0, _fit(font, caption, 6.6, width), 6.6, MUTED))
    return ops, total_h


def _chart_stack(font: _Font, block: dict[str, Any], width: float) -> tuple[list[str], float]:
    segments: list[dict[str, Any]] = []
    for item in block.get("segments", []) or []:
        if not isinstance(item, dict):
            continue
        try:
            value = max(0.0, float(item.get("value") or 0.0))
        except (TypeError, ValueError):
            value = 0.0
        if value > 0:
            segments.append({**item, "value": value})
    total = sum(item["value"] for item in segments)
    if not segments or total <= 0:
        return [], 0.0
    caption = str(block.get("caption", ""))
    caption_h = 12.0 if caption else 4.0
    bar_h = 16.0

    entries: list[tuple[str, str, float]] = []
    for item in segments:
        share = item["value"] / total * 100.0
        label = f"{item.get('label', '')} {_fmt_int(item['value'])} ({share:.0f}%)"
        label = _fit(font, label, 6.4, width - 10)
        entries.append((label, str(item.get("color") or ACCENT), font.text_width(label, 6.4) + 20.0))

    rows = 1
    cursor = 0.0
    for _, _, entry_w in entries:
        if cursor + entry_w > width and cursor > 0:
            rows += 1
            cursor = 0.0
        cursor += entry_w
    legend_h = rows * 10.0
    total_h = bar_h + 8.0 + legend_h + caption_h

    ops: list[str] = []
    top = total_h - caption_h
    x = 0.0
    for item in segments:
        seg_w = width * item["value"] / total
        ops.append(
            f"{_fill(str(item.get('color') or ACCENT))} {x:.2f} {top - bar_h:.2f} "
            f"{max(seg_w - 1.2, 0.6):.2f} {bar_h:.2f} re f"
        )
        x += seg_w

    legend_y = top - bar_h - 10.0
    cursor = 0.0
    for label, color, entry_w in entries:
        if cursor + entry_w > width and cursor > 0:
            cursor = 0.0
            legend_y -= 10.0
        ops.append(f"{_fill(color)} {cursor:.2f} {legend_y - 0.5:.2f} 5.5 5.5 re f")
        ops.append(_txt(font, cursor + 8, legend_y, label, 6.4, MUTED))
        cursor += entry_w
    if caption:
        ops.append(_txt(font, 0.0, 0.0, _fit(font, caption, 6.6, width), 6.6, MUTED))
    return ops, total_h


_CHART_BUILDERS = {
    "kpi": _chart_kpi,
    "chart_bars": _chart_bars,
    "chart_area": _chart_area,
    "chart_donut": _chart_donut,
    "chart_stack": _chart_stack,
}


def _layout(
    blocks: list[dict], font: _Font
) -> tuple[list[bytes], list[tuple[str, int]]]:
    pages: list[list[str]] = [[]]
    headings: list[tuple[str, int]] = []
    y = PAGE_H - MARGIN

    def newline(dy: float) -> None:
        nonlocal y, pages
        y -= dy
        if y < MARGIN:
            pages.append([])
            y = PAGE_H - MARGIN

    def emit(op: str) -> None:
        pages[-1].append(op)

    def draw_row(cells: list[str], widths: list[float]) -> None:
        lines = [
            _wrap(c, font, _BODY, max(widths[i] - 4, 1.0))
            for i, c in enumerate(cells)
        ]
        height = max(len(ls) for ls in lines)
        for ln in range(height):
            newline(_BODY * _LEADING)
            x = MARGIN
            for i, ls in enumerate(lines):
                cell = ls[ln] if ln < len(ls) else ""
                emit(f"BT /F1 {_BODY} Tf {x + 2} {y} Td <{font.encode(cell)}> Tj ET")
                x += widths[i]
        emit(f"{MARGIN} {y - 2} m {MARGIN + sum(widths)} {y - 2} l S")

    for block in blocks:
        btype = block.get("type")
        need = float(block.get("need") or 0.0)
        if need and y - need < MARGIN:
            # Не начинать раздел заголовком, под которым всё равно нет места.
            pages.append([])
            y = PAGE_H - MARGIN
        if btype == "title":
            text = str(block.get("text", ""))
            newline(_TITLE * _LEADING)
            emit(f"BT /F1 {_TITLE} Tf {MARGIN} {y} Td <{font.encode(text)}> Tj ET")
            newline(_TITLE * _LEADING + 6)
        elif btype == "heading":
            text = str(block.get("text", ""))
            newline(_HEADING * _LEADING)
            emit(f"BT /F1 {_HEADING} Tf {MARGIN} {y} Td <{font.encode(text)}> Tj ET")
            headings.append((text, len(pages) - 1))
            newline(_HEADING * _LEADING + 4)
        elif btype == "toc":
            items = block.get("items", [])
            newline(_HEADING * _LEADING)
            emit(
                f"BT /F1 {_HEADING} Tf {MARGIN} {y} Td "
                f"<{font.encode('Содержание')}> Tj ET"
            )
            newline(_HEADING * _LEADING + 4)
            for title, page in items:
                line = f"{title} — стр. {page}"
                for wrapped in _wrap(line, font, _BODY, PAGE_W - 2 * MARGIN):
                    newline(_BODY * _LEADING)
                    emit(
                        f"BT /F1 {_BODY} Tf {MARGIN} {y} Td "
                        f"<{font.encode(wrapped)}> Tj ET"
                    )
            newline(10)
        elif btype == "bars":
            items = block.get("items", [])
            values = [float(item.get("value") or 0.0) for item in items]
            max_value = max(values + [1.0])
            for item in items:
                label = str(item.get("label", ""))
                text = str(item.get("text", ""))
                value = float(item.get("value") or 0.0)
                width = (PAGE_W - 2 * MARGIN) * min(1.0, value / max_value)
                newline(_BODY * _LEADING)
                emit(
                    f"BT /F1 {_BODY} Tf {MARGIN} {y} Td "
                    f"<{font.encode(label)}> Tj ET"
                )
                newline(2)
                emit(f"{MARGIN} {y} {max(width, 1.0):.1f} 7 re S")
                emit(
                    f"BT /F1 8 Tf {MARGIN + max(width, 1.0) + 4:.1f} {y + 2} Td "
                    f"<{font.encode(text)}> Tj ET"
                )
                newline(8)
        elif btype in _CHART_BUILDERS:
            ops, height = _CHART_BUILDERS[btype](font, block, PAGE_W - 2 * MARGIN)
            if not ops or height <= 0:
                continue
            # Блок рисуется в локальных координатах: (0,0) — левый нижний угол.
            y -= height + 4
            if y < MARGIN:
                pages.append([])
                y = PAGE_H - MARGIN - height - 4
            emit(f"q 1 0 0 1 {MARGIN} {y:.2f} cm")
            for op in ops:
                emit(op)
            emit("Q")
            y -= 10
        elif btype == "paragraph":
            text = str(block.get("text", ""))
            for line in _wrap(text, font, _BODY, PAGE_W - 2 * MARGIN):
                newline(_BODY * _LEADING)
                emit(f"BT /F1 {_BODY} Tf {MARGIN} {y} Td <{font.encode(line)}> Tj ET")
            newline(4)
        elif btype == "spacer":
            newline(float(block.get("height", 8)))
        elif btype == "table":
            headers = [str(h) for h in block.get("headers", [])]
            rows = [[str(c) for c in row] for row in block.get("rows", [])]
            # Нормализуем таблицу: строки и заголовки одной длины, лишнее — в пустые ячейки.
            n = max([len(headers)] + [len(row) for row in rows])
            if n == 0:
                continue
            headers = (headers + [""] * n)[:n]
            rows = [(row + [""] * n)[:n] for row in rows]

            widths = block.get("widths")
            if widths is None or len(widths) != n:
                widths = [(PAGE_W - 2 * MARGIN) / n] * n
            else:
                total = sum(widths)
                if total <= 0:
                    widths = [(PAGE_W - 2 * MARGIN) / n] * n
                else:
                    widths = [(PAGE_W - 2 * MARGIN) * w / total for w in widths]

            if any(headers):
                draw_row(headers, widths)
            for row in rows:
                draw_row(row, widths)
            newline(6)

    total_pages = len(pages)
    for index, ops in enumerate(pages, start=1):
        ops.append(
            f"BT /F1 8 Tf {MARGIN} 18 Td "
            f"<{font.encode(f'стр. {index} из {total_pages}')}> Tj ET"
        )
    return ["\n".join(ops).encode("latin1") for ops in pages], headings


# --- сборка PDF ---------------------------------------------------------------

def _make_font_objects(font: _Font, font_path: str, start_id: int) -> tuple[dict[int, bytes], int]:
    objs: dict[int, bytes] = {}
    nxt = start_id
    ttf = font.ttf
    if ttf is None:
        raise ValueError("TTF-шрифт не разобран")

    with open(font_path, "rb") as fh:
        font_data = fh.read()

    def add(raw: bytes) -> int:
        nonlocal nxt
        nxt += 1
        objs[nxt] = raw
        return nxt

    fontfile_id = add(f"<</Length {len(font_data)}/Length1 {len(font_data)}>>\nstream\n".encode("latin1") + font_data + b"\nendstream")

    bbox = ttf["bbox"]
    desc = (
        f"<</Type/FontDescriptor/FontName/OpenSans/FontBBox[{bbox[0]} {bbox[1]} {bbox[2]} {bbox[3]}]"
        f"/ItalicAngle 0/Ascent {ttf['ascender']}/Descent {ttf['descender']}"
        f"/CapHeight {ttf['cap_height']}/StemV {ttf['stem_v']}"
        f"/Flags 32/FontFile2 {fontfile_id} 0 R>>"
    )
    desc_id = add(desc.encode("latin1"))

    w = " ".join(str(v) for v in font.adv)
    cidfont = (
        f"<</Type/Font/Subtype/CIDFontType2/BaseFont/OpenSans/CIDSystemInfo<</Registry(Adobe)/Ordering(Identity)/Supplement 0>>"
        f"/FontDescriptor {desc_id} 0 R/DW 1000/W[0[{w}]]>>"
    )
    cidfont_id = add(cidfont.encode("latin1"))

    bf = [f"<{gid:04X}> <{cp:04X}>" for gid, cp in sorted(font.reverse.items()) if cp <= 0xFFFF]
    tou = (
        "/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n"
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n"
        "/CMapName /Adobe-Identity-UCS def /CMapType 2 def\n"
        "1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange\n"
        f"{len(bf)} beginbfchar\n" + "\n".join(bf) + "\nendbfchar\n"
        "endcmap\nCMapName currentdict /CMap defineresource pop\nend\nend\n"
    )
    tou_id = add(f"<</Length {len(tou)}>>\nstream\n".encode("latin1") + tou.encode("latin1") + b"\nendstream")

    type0 = (
        f"<</Type/Font/Subtype/Type0/BaseFont/OpenSans/Encoding/Identity-H"
        f"/DescendantFonts[{cidfont_id} 0 R]/ToUnicode {tou_id} 0 R>>"
    )
    type0_id = add(type0.encode("latin1"))
    return objs, type0_id


def render_pdf(blocks: list[dict[str, Any]], path: str) -> str:
    """Собрать PDF из блоков и записать в `path`. Вернуть `path`."""
    font_path = _find_font()
    font_ttf = None
    if font_path:
        with open(font_path, "rb") as fh:
            font_ttf = _parse_ttf(fh.read())
    font = _Font(font_ttf)

    # Два-три прохода: оглавление сдвигает страницы, поэтому номера уточняются,
    # пока не перестанут меняться.
    base_blocks = list(blocks)
    toc_items: list[tuple[str, int]] = []
    streams: list[bytes] = []
    for _ in range(4):
        current = (
            [{"type": "toc", "items": toc_items}] if toc_items else []
        ) + base_blocks
        streams, headings = _layout(current, font)
        new_items = [(text, page + 1) for text, page in headings]
        if new_items == toc_items:
            break
        toc_items = new_items
    else:
        current = (
            [{"type": "toc", "items": toc_items}] if toc_items else []
        ) + base_blocks
        streams, _ = _layout(current, font)

    n_pages = len(streams)
    page_ids = [3 + i for i in range(n_pages)]
    pages_kids = " ".join(f"{pid} 0 R" for pid in page_ids)

    # Объекты: 1 Catalog, 2 Pages, 3.. страницы, далее потоки содержимого, далее шрифты.
    page_ids = [3 + i for i in range(n_pages)]
    content_ids = [3 + n_pages + i for i in range(n_pages)]
    font_start = 3 + 2 * n_pages

    type0_id: int | None = None
    font_objs: dict[int, bytes] = {}
    if font_path:
        font_objs, type0_id = _make_font_objects(font, font_path, start_id=font_start - 1)
        resources = f"<< /Font << /F1 {type0_id} 0 R >> >>"
    else:
        # Без TTF-шрифта PDF остаётся валидным: используем стандартный Helvetica.
        # Кириллица при этом не отобразится — нужен ACCESSMINER_FONT.
        font_objs = {
            font_start: b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/WinAnsiEncoding>>"
        }
        resources = f"<< /Font << /F1 {font_start} 0 R >> >>"

    objects: list[tuple[int, bytes]] = []
    objects.append((1, b"<</Type/Catalog/Pages 2 0 R>>"))
    objects.append((2, f"<</Type/Pages/Count {n_pages}/Kids[{pages_kids}]>>".encode("latin1")))
    for pid, cid in zip(page_ids, content_ids, strict=True):
        objects.append((pid, (
            f"<</Type/Page/Parent 2 0 R/MediaBox[0 0 {PAGE_W} {PAGE_H}]"
            f"/Resources {resources}/Contents {cid} 0 R>>".encode("latin1")
        )))
    for cid, content in zip(content_ids, streams, strict=True):
        objects.append((cid, f"<</Length {len(content)}>>\nstream\n".encode("latin1") + content + b"\nendstream"))
    for oid, body in sorted(font_objs.items()):
        objects.append((oid, body))

    buf = bytearray(b"%PDF-1.4\n")
    offsets: dict[int, int] = {}
    max_id = 0
    for oid, body in objects:
        max_id = max(max_id, oid)
        offsets[oid] = len(buf)
        buf += f"{oid} 0 obj\n".encode("latin1")
        buf += body
        buf += b"\nendobj\n"

    xref_pos = len(buf)
    n_entries = max_id + 1
    buf += b"xref\n0 %d\n" % n_entries
    buf += b"0000000000 65535 f \n"
    for oid in range(1, n_entries):
        if oid in offsets:
            buf += f"{offsets[oid]:010d} 00000 n \n".encode("latin1")
        else:
            buf += b"0000000000 65535 f \n"
    buf += b"trailer\n<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (n_entries, xref_pos)

    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(buf)
    return path
