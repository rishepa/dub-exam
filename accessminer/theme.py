"""Оформление GUI: палитра Catppuccin Latte и небольшие виджеты.

Pillow используется только для сглаженных скруглений и декоративных фигур.
Если его нет, те же элементы рисуются средствами tkinter, поэтому программа
остаётся работоспособной в офлайн-окружении без дополнительных пакетов.
"""

from __future__ import annotations

import os
import tkinter as tk
import tkinter.font as tkfont
from typing import Any

try:  # Pillow не обязателен.
    if os.environ.get("ACCESSMINER_NO_PILLOW") == "1":
        raise ImportError
    from PIL import Image, ImageDraw, ImageTk

    HAS_PILLOW = True
except ImportError:  # pragma: no cover - зависит от окружения
    Image = None  # type: ignore[assignment]
    ImageDraw = None  # type: ignore[assignment]
    ImageTk = None  # type: ignore[assignment]
    HAS_PILLOW = False


# --- палитра Catppuccin Latte --------------------------------------------------

ROSEWATER = "#dc8a78"
FLAMINGO = "#dd7878"
PINK = "#ea76cb"
MAUVE = "#8839ef"
RED = "#d20f39"
MAROON = "#e64553"
PEACH = "#fe640b"
YELLOW = "#df8e1d"
GREEN = "#40a02b"
TEAL = "#179299"
SKY = "#04a5e5"
SAPPHIRE = "#209fb5"
BLUE = "#1e66f5"
LAVENDER = "#7287fd"
TEXT = "#4c4f69"
SUBTEXT1 = "#5c5f77"
SUBTEXT0 = "#6c6f85"
OVERLAY2 = "#7c7f93"
OVERLAY1 = "#8c8fa1"
OVERLAY0 = "#9ca0b0"
SURFACE2 = "#acb0be"
SURFACE1 = "#bcc0cc"
SURFACE0 = "#ccd0da"
BASE = "#eff1f5"
MANTLE = "#e6e9ef"
CRUST = "#dce0e8"

BG = MANTLE
CARD = BASE


def _rgb(color: str) -> tuple[int, int, int]:
    color = color.lstrip("#")
    return int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16)


def blend(first: str, second: str, ratio: float) -> str:
    """Смешать два цвета: ratio=0 даёт first, ratio=1 даёт second."""
    ratio = max(0.0, min(1.0, ratio))
    a = _rgb(first)
    b = _rgb(second)
    mixed = tuple(round(x + (y - x) * ratio) for x, y in zip(a, b, strict=True))
    return "#{:02x}{:02x}{:02x}".format(*mixed)


def shade(color: str, factor: float) -> str:
    """Затемнить цвет умножением каналов."""
    r, g, b = _rgb(color)
    values = tuple(max(0, min(255, round(value * factor))) for value in (r, g, b))
    return "#{:02x}{:02x}{:02x}".format(*values)


# --- шрифты --------------------------------------------------------------------

_DISPLAY_FONTS = (
    "Inter",
    "Manrope",
    "Segoe UI",
    "SF Pro Display",
    "Helvetica Neue",
    "Noto Sans",
    "DejaVu Sans",
)
_MONO_FONTS = (
    "JetBrains Mono",
    "Cascadia Mono",
    "Consolas",
    "Noto Sans Mono",
    "DejaVu Sans Mono",
    "Liberation Mono",
)


def _pick(root: tk.Misc, preferred: tuple[str, ...], fallback: str) -> str:
    try:
        families = set(tkfont.families(root))
    except tk.TclError:  # pragma: no cover
        return fallback
    for name in preferred:
        if name in families:
            return name
    return fallback


def pick_family(root: tk.Misc) -> str:
    default = tkfont.nametofont("TkDefaultFont").actual("family")
    return _pick(root, _DISPLAY_FONTS, default)


def pick_mono(root: tk.Misc) -> str:
    default = tkfont.nametofont("TkFixedFont").actual("family")
    return _pick(root, _MONO_FONTS, default)


# --- скруглённые формы ---------------------------------------------------------

def _smooth_rect(
    canvas: tk.Canvas,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    radius: float,
    fill: str,
    outline: str | None = None,
    width: int = 1,
    tags: str | tuple[str, ...] = (),
) -> None:
    """Скруглённый прямоугольник без Pillow: сглаженный многоугольник."""
    radius = min(radius, (x2 - x1) / 2, (y2 - y1) / 2)
    r = radius
    points = [
        x1 + r, y1,
        x2 - r, y1,
        x2, y1,
        x2, y1 + r,
        x2, y2 - r,
        x2, y2,
        x2 - r, y2,
        x1 + r, y2,
        x1, y2,
        x1, y2 - r,
        x1, y1 + r,
        x1, y1,
    ]
    canvas.create_polygon(
        points,
        smooth=True,
        splinesteps=24,
        fill=fill,
        outline=outline or fill,
        width=width,
        tags=tags,
    )


def rounded_photo(
    width: int,
    height: int,
    radius: int,
    fill: str,
    outline: str | None = None,
    outline_width: int = 1,
) -> Any:
    """Сглаженное скруглённое изображение средствами Pillow."""
    if not HAS_PILLOW:  # pragma: no cover
        return None
    scale = 2
    image = Image.new(
        "RGBA", (max(width, 1) * scale, max(height, 1) * scale), (0, 0, 0, 0)
    )
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle(
        (0, 0, max(width, 1) * scale - 1, max(height, 1) * scale - 1),
        radius=radius * scale,
        fill=fill,
        outline=outline,
        width=outline_width * scale if outline else 0,
    )
    image = image.resize((max(width, 1), max(height, 1)), Image.Resampling.LANCZOS)
    return ImageTk.PhotoImage(image)


class Card(tk.Canvas):
    """Карточка со скруглёнными углами и внутренним фреймом."""

    def __init__(
        self,
        master: tk.Misc,
        *,
        fill: str = CARD,
        radius: int = 18,
        padding: int = 16,
        autosize: bool = False,
        **kwargs: Any,
    ) -> None:
        background = BG
        try:
            background = str(master.cget("background"))
        except tk.TclError:  # pragma: no cover
            pass
        super().__init__(
            master,
            background=background,
            highlightthickness=0,
            borderwidth=0,
            **kwargs,
        )
        self.fill = fill
        self.radius = radius
        self.padding = padding
        self.autosize = autosize
        self.inner = tk.Frame(self, background=fill)
        self._photo: Any = None
        self._size = (0, 0)
        self._window = self.create_window(
            padding, padding, anchor="nw", window=self.inner
        )
        self.bind("<Configure>", self._on_configure)
        if autosize:
            self.inner.bind("<Configure>", self._on_inner_configure)

    def _on_inner_configure(self, _event: tk.Event) -> None:
        want = self.inner.winfo_reqheight() + 2 * self.padding
        try:
            current = int(self.cget("height"))
        except (tk.TclError, ValueError):  # pragma: no cover
            current = 0
        if abs(current - want) > 1:
            self.configure(height=want)

    def _on_configure(self, event: tk.Event) -> None:
        width = max(event.width, 2)
        height = max(event.height, 2)
        if self.autosize:
            want = self.inner.winfo_reqheight() + 2 * self.padding
            if abs(height - want) > 1:
                self.configure(height=want)
                return
        if (width, height) == self._size:
            return
        self._size = (width, height)
        self._draw_background(width, height)

    def _draw_background(self, width: int, height: int) -> None:
        self.delete("card-bg")
        self._photo = None
        if HAS_PILLOW:
            photo = rounded_photo(
                width,
                height,
                self.radius,
                self.fill,
                outline=SURFACE0,
            )
            if photo is not None:
                self._photo = photo
                self.create_image(0, 0, anchor="nw", image=photo, tags="card-bg")
        if self._photo is None:
            _smooth_rect(
                self,
                0.5,
                0.5,
                width - 0.5,
                height - 0.5,
                self.radius,
                self.fill,
                outline=SURFACE0,
                tags="card-bg",
            )
        self.tag_lower("card-bg")
        self.itemconfigure(
            self._window,
            width=max(width - 2 * self.padding, 1),
            height=0 if self.autosize else max(height - 2 * self.padding, 1),
        )


class ScrollFrame(tk.Frame):
    """Прокручиваемая область: Canvas, необязательная полоса и внутренний фрейм."""

    def __init__(self, master: tk.Misc, *, background: str = CARD, **kwargs: Any) -> None:
        super().__init__(master, background=background, **kwargs)
        self._bg = background
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)

        self.canvas = tk.Canvas(
            self,
            background=background,
            highlightthickness=0,
            borderwidth=0,
        )
        self.canvas.grid(row=0, column=0, sticky="nsew")

        self.scrollbar = tk.Scrollbar(
            self,
            orient="vertical",
            command=self.canvas.yview,
            background=SURFACE1,
            troughcolor=background,
            activebackground=OVERLAY1,
            relief="flat",
            borderwidth=0,
            highlightthickness=0,
            width=9,
        )
        self.scrollbar.grid(row=0, column=1, sticky="ns")
        self.scrollbar.grid_remove()

        self.body = tk.Frame(self.canvas, background=background)
        self._window = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.canvas.configure(yscrollcommand=self._on_scroll)
        self.canvas.bind("<Configure>", self._on_canvas)
        self.body.bind("<Configure>", self._on_body)
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.canvas.bind(sequence, self._on_wheel)

    def _on_scroll(self, first: float, last: float) -> None:
        self.scrollbar.set(first, last)

    def _on_canvas(self, event: tk.Event) -> None:
        self._sync(event.width, event.height)
        self.refresh()

    def _on_body(self, _event: tk.Event) -> None:
        self._sync(self.canvas.winfo_width(), self.canvas.winfo_height())
        self.refresh()

    def _sync(self, width: int, height: int) -> None:
        """Тело заполняет видимую область, но растёт под содержимое."""
        target_w = max(width, 1)
        target_h = max(self.body.winfo_reqheight(), height, 1)
        current = self.canvas.itemcget(self._window, "height")
        try:
            current_h = int(float(current))
        except (TypeError, ValueError):
            current_h = 0
        if abs(current_h - target_h) > 1:
            self.canvas.itemconfigure(self._window, height=target_h)
        self.canvas.itemconfigure(self._window, width=target_w)

    def refresh(self) -> None:
        self._sync(self.canvas.winfo_width(), self.canvas.winfo_height())
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        needed = self.body.winfo_reqheight() > self.canvas.winfo_height() + 1
        if needed:
            self.scrollbar.grid()
        else:
            self.scrollbar.grid_remove()
            self.canvas.yview_moveto(0)

    def bind_wheel(self) -> None:
        for widget in self._walk(self):
            for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                widget.bind(sequence, self._on_wheel)

    def _walk(self, widget: tk.Misc) -> Any:
        yield widget
        for child in widget.winfo_children():
            yield from self._walk(child)

    def _on_wheel(self, event: tk.Event) -> str:
        if getattr(event, "num", None) == 4:
            step = -2
        elif getattr(event, "num", None) == 5:
            step = 2
        else:
            step = -2 if getattr(event, "delta", 0) > 0 else 2
        self.canvas.yview_scroll(step, "units")
        return "break"


# --- кнопки --------------------------------------------------------------------

_VARIANTS: dict[str, dict[str, Any]] = {
    "primary": {
        "fill": MAUVE,
        "text": BASE,
        "hover": shade(MAUVE, 0.88),
        "disabled_fill": SURFACE0,
        "disabled_text": OVERLAY1,
        "outline": None,
    },
    "secondary": {
        "fill": SURFACE0,
        "text": TEXT,
        "hover": SURFACE1,
        "disabled_fill": SURFACE0,
        "disabled_text": OVERLAY1,
        "outline": None,
    },
    "selected": {
        "fill": MAUVE,
        "text": BASE,
        "hover": shade(MAUVE, 0.88),
        "disabled_fill": SURFACE0,
        "disabled_text": OVERLAY1,
        "outline": None,
    },
    "ghost": {
        "fill": CARD,
        "text": SUBTEXT1,
        "hover": MANTLE,
        "disabled_fill": CARD,
        "disabled_text": OVERLAY0,
        "outline": SURFACE1,
    },
    "quiet": {
        "fill": CARD,
        "text": MAUVE,
        "hover": MANTLE,
        "disabled_fill": CARD,
        "disabled_text": OVERLAY0,
        "outline": None,
    },
}


class PillButton(tk.Canvas):
    """Кнопка со скруглёнными краями вместо стандартного ttk.Button."""

    def __init__(
        self,
        master: tk.Misc,
        text: str,
        command: Any = None,
        *,
        variant: str = "secondary",
        height: int = 36,
        padx: int = 18,
        font_size: int = 10,
        bold: bool | None = None,
        **kwargs: Any,
    ) -> None:
        try:
            background = str(master.cget("background"))
        except tk.TclError:  # pragma: no cover
            background = CARD
        super().__init__(
            master,
            background=background,
            highlightthickness=0,
            borderwidth=0,
            height=height,
            takefocus=1,
            cursor="hand2",
            **kwargs,
        )
        self._text = text
        self._command = command
        self._variant = _VARIANTS.get(variant, _VARIANTS["secondary"]).copy()
        if variant == "ghost":
            self._variant["fill"] = background
            self._variant["hover"] = blend(background, TEXT, 0.06)
        self._height = height
        self._padx = padx
        self._state = "normal"
        self._hover = False
        self._bold = bold if bold is not None else variant == "primary"
        self._font = tkfont.Font(
            family=pick_family(master),
            size=font_size,
            weight="bold" if self._bold else "normal",
        )
        self._photo: Any = None
        self._width = self._measure()
        self.configure(width=self._width)
        self.bind("<Button-1>", self._on_click)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Return>", self._on_click)
        self.bind("<space>", self._on_click)
        self.bind("<FocusIn>", lambda _e: self._redraw())
        self.bind("<FocusOut>", lambda _e: self._redraw())
        self._redraw()

    def _measure(self) -> int:
        return self._font.measure(self._text) + 2 * self._padx

    def _redraw(self) -> None:
        self.delete("all")
        width = max(self._width, 8)
        height = self._height
        if self._state == "disabled":
            fill = self._variant["disabled_fill"]
            color = self._variant["disabled_text"]
            cursor = "arrow"
        else:
            fill = self._variant["hover"] if self._hover else self._variant["fill"]
            color = self._variant["text"]
            cursor = "hand2"
        self.configure(cursor=cursor)
        outline = self._variant.get("outline")
        if outline and self._state == "disabled":
            outline = SURFACE0
        self._photo = None
        if HAS_PILLOW:
            photo = rounded_photo(width, height, height // 2, fill, outline=outline)
            if photo is not None:
                self._photo = photo
                self.create_image(0, 0, anchor="nw", image=photo)
        if self._photo is None:
            _smooth_rect(
                self,
                0.5,
                0.5,
                width - 0.5,
                height - 0.5,
                height / 2,
                fill,
                outline=outline or fill,
            )
        self.create_text(
            width / 2,
            height / 2,
            text=self._text,
            fill=color,
            font=self._font,
        )
        if self.focus_get() is self:
            _smooth_rect(
                self,
                1.5,
                1.5,
                width - 1.5,
                height - 1.5,
                (height - 3) / 2,
                fill="",
                outline=LAVENDER,
                width=2,
            )

    def set_text(self, text: str) -> None:
        self._text = text
        self._width = self._measure()
        self.configure(width=self._width)
        self._redraw()

    def set_variant(self, variant: str) -> None:
        self._variant = _VARIANTS.get(variant, _VARIANTS["secondary"]).copy()
        if variant == "ghost":
            background = str(self.cget("background"))
            self._variant["fill"] = background
            self._variant["hover"] = blend(background, TEXT, 0.06)
        self._bold = variant in ("primary", "selected")
        self._font.configure(weight="bold" if self._bold else "normal")
        self._width = self._measure()
        self.configure(width=self._width)
        self._redraw()

    def set_state(self, state: str) -> None:
        self._state = state
        self._redraw()

    def _on_enter(self, _event: tk.Event) -> None:
        self._hover = True
        self._redraw()

    def _on_leave(self, _event: tk.Event) -> None:
        self._hover = False
        self._redraw()

    def _on_click(self, _event: tk.Event | None = None) -> None:
        if self._state == "disabled":
            return
        if callable(self._command):
            self._command()


# --- декоративные фигуры -------------------------------------------------------

def _pastel(color: str, ratio: float) -> str:
    return blend(color, BASE, ratio)


def memphis_image(width: int = 220, height: int = 84) -> Any:
    """Абстрактная композиция из кругов, дуг и капсул."""
    if not HAS_PILLOW:  # pragma: no cover
        return None
    scale = 2
    image = Image.new("RGBA", (width * scale, height * scale), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    def box(values: tuple[float, float, float, float]) -> tuple[int, ...]:
        return tuple(round(value * scale) for value in values)

    draw.ellipse(box((150, 38, 232, 120)), fill=_pastel(MAUVE, 0.20))
    draw.pieslice(box((10, 8, 96, 94)), 180, 270, fill=_pastel(PEACH, 0.42))
    draw.ellipse(
        box((112, 5, 170, 63)), outline=TEAL, width=4 * scale
    )
    draw.rounded_rectangle(
        box((62, 64, 134, 80)), radius=8 * scale, fill=_pastel(YELLOW, 0.55)
    )
    draw.ellipse(box((190, 10, 204, 24)), fill=SKY)
    draw.ellipse(box((102, 34, 112, 44)), fill=MAUVE)
    draw.rectangle(box((28, 70, 52, 74)), fill=_pastel(TEAL, 0.65))
    image = image.resize((width, height), Image.Resampling.LANCZOS)
    return ImageTk.PhotoImage(image)


def draw_memphis(canvas: tk.Canvas, width: int, height: int) -> None:
    """Нарисовать композицию на Canvas, если Pillow недоступен."""
    canvas.delete("memphis")
    canvas.create_oval(
        150, 38, 232, 120, fill=_pastel(MAUVE, 0.20), outline="", tags="memphis"
    )
    canvas.create_arc(
        10, 8, 96, 94,
        start=180, extent=90,
        fill=_pastel(PEACH, 0.42), outline="", style="pieslice", tags="memphis",
    )
    canvas.create_oval(
        112, 5, 170, 63, outline=TEAL, width=4, tags="memphis"
    )
    canvas.create_line(
        70, 72, 126, 72, width=16, capstyle="round",
        fill=_pastel(YELLOW, 0.55), tags="memphis",
    )
    canvas.create_oval(190, 10, 204, 24, fill=SKY, outline="", tags="memphis")
    canvas.create_oval(102, 34, 112, 44, fill=MAUVE, outline="", tags="memphis")
    canvas.create_line(
        28, 72, 52, 72, width=4, fill=_pastel(TEAL, 0.65), tags="memphis"
    )


def add_memphis(parent: tk.Misc, width: int = 220, height: int = 84) -> tk.Canvas:
    """Вставить декоративную композицию и вернуть её Canvas."""
    canvas = tk.Canvas(
        parent,
        width=width,
        height=height,
        background=str(parent.cget("background")),
        highlightthickness=0,
        borderwidth=0,
    )
    photo = memphis_image(width, height)
    if photo is not None:
        canvas.create_image(0, 0, anchor="nw", image=photo, tags="memphis")
        canvas.image = photo  # type: ignore[attr-defined]
    else:
        draw_memphis(canvas, width, height)
    return canvas
