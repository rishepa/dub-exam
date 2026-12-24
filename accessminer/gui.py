"""Графический интерфейс аналитической системы учёта и контроля прав доступа (tkinter).

Запуск:

    python -m accessminer gui

GUI — тонкая обёртка над той же цепочкой, что и CLI. Два режима:
демо-данные (`run_pipeline`, как `run_demo`) и своя выгрузка CSV/JSON
(`run_analysis`, как `analyze`). Вся тяжёлая работа идёт в фоновом потоке,
чтобы окно не зависало; прогресс и результат возвращаются в основной поток
через очередь.

Оформление: Catppuccin Latte, скруглённые карточки и кнопки. Pillow
используется для сглаживания, если установлен; без него интерфейс
остаётся рабочим.
"""

from __future__ import annotations

import os
import queue
import threading
import time
import tkinter as tk
import traceback
import webbrowser
from collections.abc import Callable
from tkinter import filedialog, scrolledtext, ttk
from typing import Any

from . import PRODUCT_NAME, __version__, theme
from . import icon as app_icon
from .cli import DEFAULT_SEED, DEFAULT_USERS, has_input_files, load_mapping
from .generator import SCENARIOS
from .theme import (
    BASE,
    BG,
    CARD,
    CRUST,
    MANTLE,
    MAROON,
    MAUVE,
    OVERLAY1,
    PEACH,
    RED,
    SKY,
    SUBTEXT0,
    SUBTEXT1,
    SURFACE0,
    SURFACE1,
    TEAL,
    TEXT,
    YELLOW,
    Card,
    PillButton,
    ScrollFrame,
    add_memphis,
)

FAST_USERS = 300

DEMO_MODE = "demo"
IMPORT_MODE = "import"
INPUT_FORMATS = ("auto", "csv", "json")

# Короткие подписи для кнопок выбора сценария; полные названия и описания
# берутся из SCENARIOS, чтобы не расходиться с генератором.
SCENARIO_SHORT = {
    "demo": "Полный",
    "clean": "Чистый",
    "dead": "Мёртвые права",
    "sod": "SoD",
}

# --- пайплайн с прогрессом ----------------------------------------------------

ProgressFn = Callable[[str], None]


def run_pipeline(
    data_dir: str,
    db_path: str,
    out_dir: str,
    seed: int,
    num_users: int,
    progress: ProgressFn,
    *,
    scenario: str = "demo",
) -> tuple[dict[str, Any], dict[str, str]]:
    """Та же цепочка, что cli.run_demo, но с сообщениями о ходе выполнения."""
    from . import report
    from .cli import collect_analysis
    from .generator import generate
    from .ingest import ingest

    os.makedirs(data_dir, exist_ok=True)
    os.makedirs(out_dir, exist_ok=True)

    progress("Шаг 1 из 4. Генерация данных")
    gen = generate(data_dir, seed=seed, num_users=num_users, scenario=scenario)
    progress(
        f"    сотрудников {gen.get('num_users')}, систем {gen.get('num_systems')}, "
        f"прав {gen.get('num_entitlements')}, выдач {gen.get('num_assignments')}"
    )

    progress("Шаг 2 из 4. Загрузка в SQLite")
    ing = ingest(data_dir, db_path)
    total_rows = sum(int(value) for value in ing["counts"].values())
    progress(f"    таблиц {len(ing['counts'])}, строк {total_rows}")

    progress("Шаг 3 из 4. Аналитика, роли и кампания подтверждения")
    analysis = collect_analysis(
        db_path,
        generation=gen,
        data_dir=data_dir,
        progress=progress,
    )

    progress("Шаг 4 из 4. Сборка отчёта")
    paths = report.write_report(out_dir, analysis, db_path)

    return analysis, paths


def run_analysis(
    data_dir: str,
    db_path: str,
    out_dir: str,
    *,
    mapping_path: str | None,
    input_format: str,
    progress: ProgressFn,
) -> tuple[dict[str, Any], dict[str, str]]:
    """Анализ собственной выгрузки: ingest -> analyze -> mine -> report."""
    from . import report
    from .cli import collect_analysis
    from .ingest import ingest

    os.makedirs(out_dir, exist_ok=True)
    column_map = load_mapping(mapping_path) if mapping_path else None
    if column_map:
        progress(f"Маппинг колонок: {mapping_path}")

    progress("Шаг 1 из 3. Загрузка выгрузки в SQLite")
    ing = ingest(
        data_dir,
        db_path,
        column_map=column_map,
        input_format=input_format,
    )
    total_rows = sum(int(value) for value in ing["counts"].values())
    filled = sum(1 for value in ing["counts"].values() if int(value) > 0)
    progress(f"    таблиц с данными {filled}, строк {total_rows}")
    if ing["foreign_key_violations"]:
        progress(
            "    предупреждение: нарушений внешних ключей "
            f"{ing['foreign_key_violations']}"
        )

    progress("Шаг 2 из 3. Аналитика, роли и кампания подтверждения")
    analysis = collect_analysis(
        db_path,
        data_dir=data_dir,
        progress=progress,
    )

    progress("Шаг 3 из 3. Сборка отчёта")
    paths = report.write_report(out_dir, analysis, db_path)
    return analysis, paths


# --- форматирование ------------------------------------------------------------

def _fmt_int(value: Any) -> str:
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        return "—"
    return f"{number:,}".replace(",", " ")


def _fmt_pct(value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    if abs(number) <= 1.0:
        number *= 100.0
    return f"{number:.1f}%".replace(".", ",")


# --- приложение ----------------------------------------------------------------

class AccessControlApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.running = False
        self.paths: dict[str, str] | None = None
        self.departments: list[dict[str, Any]] = []
        self.chart: tk.Canvas | None = None
        self._logo_source: tk.PhotoImage | None = None
        self._about_window: tk.Toplevel | None = None
        self._started_at = 0.0
        self._preset_guard = False
        self._advanced_open = False
        self._mode = DEMO_MODE
        self._preset_key: str | None = "full"
        self._scenario_key = "demo"
        self._scenario_buttons: dict[str, PillButton] = {}
        self._auto_opened_advanced = False

        root.title(PRODUCT_NAME)
        root.geometry("1120x800")
        root.minsize(980, 700)
        root.configure(background=BG)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(1, weight=1)

        self.family = theme.pick_family(root)
        self.mono = theme.pick_mono(root)

        self.seed_var = tk.StringVar(value=str(DEFAULT_SEED))
        self.users_var = tk.StringVar(value=str(DEFAULT_USERS))
        self.data_var = tk.StringVar(value="data")
        self.db_var = tk.StringVar(value="demo.db")
        self.out_var = tk.StringVar(value="reports")
        self.mapping_var = tk.StringVar(value="")
        self.format_var = tk.StringVar(value="auto")

        self._set_icon()
        self._build_style()
        self._build_header()
        self._build_content()
        self._build_footer()
        self._bind_keys()

        self.users_var.trace_add("write", self._on_users_changed)
        self._set_mode(DEMO_MODE)

        self.root.after(100, self._poll)

    # --- иконка и стиль --------------------------------------------------------

    def _set_icon(self) -> None:
        """Иконка окна: PNG вшит в код, внешних файлов не нужно."""
        try:
            self._logo_source = tk.PhotoImage(data=app_icon.PNG_BASE64)
            self.root.iconphoto(True, self._logo_source)
        except tk.TclError:
            self._logo_source = None

    def _build_style(self) -> None:
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(
            "Cat.Horizontal.TProgressbar",
            troughcolor=SURFACE0,
            background=MAUVE,
            bordercolor=SURFACE0,
            lightcolor=MAUVE,
            darkcolor=MAUVE,
            thickness=8,
        )
        self.style = style
        style.configure(
            "Cat.TCombobox",
            fieldbackground=CRUST,
            background=SURFACE1,
            foreground=TEXT,
            arrowcolor=TEXT,
            bordercolor=SURFACE1,
            lightcolor=SURFACE1,
            darkcolor=SURFACE1,
            padding=6,
        )
        style.map(
            "Cat.TCombobox",
            fieldbackground=[("readonly", CRUST)],
            foreground=[("readonly", TEXT)],
            selectbackground=[("readonly", CRUST)],
            selectforeground=[("readonly", TEXT)],
            bordercolor=[("focus", MAUVE)],
        )

    # --- шапка -----------------------------------------------------------------

    def _build_header(self) -> None:
        header = tk.Frame(self.root, background=BASE)
        header.grid(row=0, column=0, sticky="ew")

        inner = tk.Frame(header, background=BASE)
        inner.pack(fill="x", padx=24, pady=(12, 10))

        actions = tk.Frame(inner, background=BASE)
        actions.pack(side="right")
        tk.Label(
            actions,
            text=f"версия {__version__}",
            background=BASE,
            foreground=OVERLAY1,
            font=(self.family, 9),
        ).pack(side="left", padx=(0, 14))
        PillButton(
            actions,
            "О программе",
            self._show_about,
            variant="ghost",
            height=34,
            padx=14,
            font_size=9,
        ).pack(side="left")

        deco = add_memphis(inner, 210, 74)
        deco.pack(side="right", padx=(12, 6))

        brand = tk.Frame(inner, background=BASE)
        brand.pack(side="left", fill="y")

        if self._logo_source is not None:
            logo = self._logo_source.subsample(2, 2)
            logo_label = tk.Label(
                brand, image=logo, background=BASE, borderwidth=0
            )
            logo_label.image = logo  # type: ignore[attr-defined]
            logo_label.pack(side="left", padx=(0, 14))

        titles = tk.Frame(brand, background=BASE)
        titles.pack(side="left")
        tk.Label(
            titles,
            text=PRODUCT_NAME,
            background=BASE,
            foreground=TEXT,
            font=(self.family, 14, "bold"),
            wraplength=560,
            justify="left",
        ).pack(anchor="w")
        tk.Label(
            titles,
            text="Неиспользуемые права, роли и разделение обязанностей",
            background=BASE,
            foreground=SUBTEXT1,
            font=(self.family, 10),
        ).pack(anchor="w")

        stripe = tk.Frame(header, background=BASE)
        stripe.pack(fill="x")
        for color in (MAUVE, PEACH, TEAL, SKY):
            tk.Frame(stripe, background=color, height=3).pack(
                side="left", fill="x", expand=True
            )

    # --- основная часть --------------------------------------------------------

    def _build_content(self) -> None:
        content = tk.Frame(self.root, background=BG)
        content.grid(row=1, column=0, sticky="nsew", padx=24, pady=15)
        content.columnconfigure(0, weight=1)
        content.rowconfigure(1, weight=1)

        self.params_card = Card(content, autosize=True, padding=16)
        self.params_card.grid(row=0, column=0, sticky="ew")
        self._build_params(self.params_card.inner)

        body = tk.Frame(content, background=BG)
        body.grid(row=1, column=0, sticky="nsew", pady=(10, 0))
        body.columnconfigure(0, weight=2)
        body.columnconfigure(1, weight=3)
        body.rowconfigure(0, weight=1)

        self._build_log(body)
        self._build_results(body)

    def _build_params(self, parent: tk.Frame) -> None:
        head = tk.Frame(parent, background=CARD)
        head.pack(fill="x")

        tk.Label(
            head,
            text="Параметры запуска",
            background=CARD,
            foreground=TEXT,
            font=(self.family, 13, "bold"),
        ).pack(side="left")

        self.advanced_btn = PillButton(
            head,
            "Дополнительно",
            self._toggle_advanced,
            variant="ghost",
            height=32,
            padx=14,
            font_size=9,
        )
        self.advanced_btn.pack(side="right")

        self.preset_hint = tk.Label(
            parent,
            text="",
            background=CARD,
            foreground=SUBTEXT0,
            font=(self.family, 9),
            anchor="w",
        )
        self.preset_hint.pack(fill="x", pady=(6, 12))

        action = tk.Frame(parent, background=CARD)
        action.pack(fill="x")
        self.run_btn = PillButton(
            action,
            "Запустить анализ",
            self._start,
            variant="primary",
            height=42,
            padx=24,
            font_size=11,
        )
        self.run_btn.pack(side="left")

        self.status_var = tk.StringVar(value="Готов к запуску")
        tk.Label(
            action,
            textvariable=self.status_var,
            background=CARD,
            foreground=SUBTEXT0,
            font=(self.family, 9),
        ).pack(side="left", padx=14)

        self.progress = ttk.Progressbar(
            action,
            style="Cat.Horizontal.TProgressbar",
            mode="determinate",
            maximum=100,
            length=210,
        )

        self.advanced = tk.Frame(parent, background=CARD)
        self._build_advanced(self.advanced)

    def _build_advanced(self, parent: tk.Frame) -> None:
        self.demo_fields = tk.Frame(parent, background=CARD)
        self.import_fields = tk.Frame(parent, background=CARD)

        modes = tk.Frame(parent, background=CARD)
        modes.pack(fill="x", pady=(0, 10))
        tk.Label(
            modes,
            text="Режим данных",
            background=CARD,
            foreground=SUBTEXT0,
            font=(self.family, 9, "bold"),
        ).pack(side="left", padx=(0, 10))
        self.mode_demo_btn = PillButton(
            modes,
            "Демо-данные",
            lambda: self._set_mode(DEMO_MODE),
            variant="selected",
            height=30,
            padx=13,
            font_size=9,
        )
        self.mode_demo_btn.pack(side="left", padx=(0, 6))
        self.mode_import_btn = PillButton(
            modes,
            "Своя выгрузка",
            lambda: self._set_mode(IMPORT_MODE),
            variant="secondary",
            height=30,
            padx=13,
            font_size=9,
        )
        self.mode_import_btn.pack(side="left")

        self._build_test_controls(self.demo_fields)

        demo_grid = tk.Frame(self.demo_fields, background=CARD)
        demo_grid.pack(fill="x")
        for column in range(3):
            demo_grid.columnconfigure(column, weight=1, uniform="params")
            self.import_fields.columnconfigure(column, weight=1, uniform="params")

        self._field_cell(demo_grid, "Seed", self.seed_var, 0, 0)
        self._field_cell(demo_grid, "Сотрудников", self.users_var, 0, 1)
        self._field_cell(
            demo_grid,
            "Каталог данных",
            self.data_var,
            0,
            2,
            browse=lambda: self._browse_dir(self.data_var, "Каталог данных"),
        )
        self._field_cell(demo_grid, "Файл базы", self.db_var, 1, 0)
        self._field_cell(
            demo_grid,
            "Каталог отчётов",
            self.out_var,
            1,
            1,
            browse=lambda: self._browse_dir(self.out_var, "Каталог отчётов"),
        )

        self._field_cell(
            self.import_fields,
            "Каталог с выгрузкой",
            self.data_var,
            0,
            0,
            browse=lambda: self._browse_dir(
                self.data_var, "Каталог с выгрузкой"
            ),
        )
        self._field_cell(self.import_fields, "Файл базы", self.db_var, 0, 1)
        self._field_cell(
            self.import_fields,
            "Каталог отчётов",
            self.out_var,
            0,
            2,
            browse=lambda: self._browse_dir(self.out_var, "Каталог отчётов"),
        )
        self._field_cell(
            self.import_fields,
            "Маппинг колонок (JSON)",
            self.mapping_var,
            1,
            0,
            browse=self._browse_mapping,
        )
        self._format_cell(self.import_fields, 1, 1)

        self.demo_fields.pack(fill="x")

    def _build_test_controls(self, parent: tk.Frame) -> None:
        """Пресеты и выбор сценария для тестового прогона."""
        row = tk.Frame(parent, background=CARD)
        row.pack(fill="x", pady=(0, 10))

        tk.Label(
            row,
            text="Тестовый прогон",
            background=CARD,
            foreground=SUBTEXT0,
            font=(self.family, 9, "bold"),
        ).pack(side="left", padx=(0, 10))

        self.presets = tk.Frame(row, background=CARD)
        self.presets.pack(side="left")
        self.preset_fast = PillButton(
            self.presets,
            "Быстрый тест",
            lambda: self._apply_preset(FAST_USERS, "fast"),
            variant="secondary",
            height=30,
            padx=12,
            font_size=9,
        )
        self.preset_fast.pack(side="left", padx=(0, 6))
        self.preset_full = PillButton(
            self.presets,
            "Полный прогон",
            lambda: self._apply_preset(DEFAULT_USERS, "full"),
            variant="secondary",
            height=30,
            padx=12,
            font_size=9,
        )
        self.preset_full.pack(side="left")

        tk.Frame(row, background=SURFACE1, width=1, height=22).pack(
            side="left", padx=12
        )
        tk.Label(
            row,
            text="Сценарий",
            background=CARD,
            foreground=SUBTEXT0,
            font=(self.family, 9, "bold"),
        ).pack(side="left", padx=(0, 8))

        for key in SCENARIOS:
            label = SCENARIO_SHORT.get(key, str(SCENARIOS[key]["label"]))
            button = PillButton(
                row,
                label,
                lambda key=key: self._apply_scenario(key),
                variant="selected" if key == "demo" else "secondary",
                height=30,
                padx=10,
                font_size=8,
            )
            button.pack(side="left", padx=(0, 6))
            self._scenario_buttons[key] = button

    def _cell_shell(
        self, parent: tk.Frame, label: str, row: int, column: int
    ) -> tk.Frame:
        cell = tk.Frame(parent, background=CARD)
        cell.grid(
            row=row,
            column=column,
            sticky="ew",
            padx=(0 if column == 0 else 14, 0),
            pady=(0, 10),
        )
        tk.Label(
            cell,
            text=label,
            background=CARD,
            foreground=SUBTEXT0,
            font=(self.family, 9, "bold"),
        ).pack(anchor="w", pady=(0, 4))
        line = tk.Frame(cell, background=CARD)
        line.pack(fill="x")
        return line

    def _field_cell(
        self,
        parent: tk.Frame,
        label: str,
        var: tk.StringVar,
        row: int,
        column: int,
        *,
        browse: Callable[[], None] | None = None,
    ) -> None:
        line = self._cell_shell(parent, label, row, column)
        entry = tk.Entry(
            line,
            textvariable=var,
            background=CRUST,
            foreground=TEXT,
            insertbackground=TEXT,
            disabledbackground=CRUST,
            relief="flat",
            borderwidth=0,
            highlightthickness=1,
            highlightbackground=SURFACE1,
            highlightcolor=MAUVE,
            font=(self.family, 10),
        )
        entry.pack(side="left", fill="x", expand=True, ipady=6, ipadx=8)
        if browse is not None:
            PillButton(
                line,
                "Обзор",
                browse,
                variant="ghost",
                height=30,
                padx=8,
                font_size=8,
            ).pack(side="left", padx=(6, 0))

    def _format_cell(self, parent: tk.Frame, row: int, column: int) -> None:
        line = self._cell_shell(parent, "Формат входа", row, column)
        combo = ttk.Combobox(
            line,
            textvariable=self.format_var,
            values=INPUT_FORMATS,
            state="readonly",
            style="Cat.TCombobox",
            font=(self.family, 10),
        )
        combo.pack(side="left", fill="x", expand=True)

    def _browse_dir(self, var: tk.StringVar, title: str) -> None:
        initial = str(var.get()).strip()
        if not os.path.isdir(initial):
            initial = os.getcwd()
        path = filedialog.askdirectory(
            parent=self.root,
            title=title,
            initialdir=initial,
            mustexist=False,
        )
        if path:
            var.set(path)

    def _browse_mapping(self) -> None:
        initial = str(self.mapping_var.get()).strip()
        path = filedialog.askopenfilename(
            parent=self.root,
            title="Файл маппинга колонок",
            initialdir=os.path.dirname(initial) if initial else os.getcwd(),
            filetypes=[("JSON", "*.json"), ("Все файлы", "*")],
        )
        if path:
            self.mapping_var.set(path)

    def _build_log(self, body: tk.Frame) -> None:
        card = Card(body, padding=16)
        card.grid(row=0, column=0, sticky="nsew", padx=(0, 14))

        head = tk.Frame(card.inner, background=CARD)
        head.pack(fill="x")
        tk.Label(
            head,
            text="Ход выполнения",
            background=CARD,
            foreground=TEXT,
            font=(self.family, 11, "bold"),
        ).pack(side="left")

        self.log = scrolledtext.ScrolledText(
            card.inner,
            height=8,
            wrap="word",
            font=(self.mono, 9),
            relief="flat",
            highlightthickness=1,
            highlightbackground=SURFACE0,
            borderwidth=0,
            background=MANTLE,
            foreground=TEXT,
            insertbackground=TEXT,
            state="disabled",
            padx=12,
            pady=10,
        )
        self.log.pack(fill="both", expand=True, pady=(10, 0))
        try:
            self.log.vbar.configure(
                background=SURFACE1,
                troughcolor=MANTLE,
                activebackground=OVERLAY1,
                relief="flat",
                borderwidth=0,
                highlightthickness=0,
                width=10,
            )
        except tk.TclError:  # pragma: no cover
            pass
        self.log.tag_configure("hint", foreground=OVERLAY1)
        self.log.configure(state="normal")
        self.log.insert("end", "Здесь появятся шаги анализа.", "hint")
        self.log.configure(state="disabled")

    def _build_results(self, body: tk.Frame) -> None:
        card = Card(body, padding=16)
        card.grid(row=0, column=1, sticky="nsew")

        head = tk.Frame(card.inner, background=CARD)
        head.pack(fill="x")
        tk.Label(
            head,
            text="Результаты",
            background=CARD,
            foreground=TEXT,
            font=(self.family, 11, "bold"),
        ).pack(side="left")

        self.pdf_btn = PillButton(
            head,
            "PDF",
            lambda: self._open("pdf"),
            variant="ghost",
            height=30,
            padx=12,
            font_size=9,
        )
        self.pdf_btn.pack(side="right")
        self.html_btn = PillButton(
            head,
            "HTML-отчёт",
            lambda: self._open("html"),
            variant="ghost",
            height=30,
            padx=12,
            font_size=9,
        )
        self.html_btn.pack(side="right", padx=(0, 8))
        self.pdf_btn.set_state("disabled")
        self.html_btn.set_state("disabled")

        self.results_scroll = ScrollFrame(card.inner, background=CARD)
        self.results_scroll.pack(fill="both", expand=True, pady=(10, 0))
        self.results_body = self.results_scroll.body
        self._render_placeholder()
        self.results_scroll.bind_wheel()

    def _build_footer(self) -> None:
        footer = tk.Frame(self.root, background=BG)
        footer.grid(row=2, column=0, sticky="ew", padx=24, pady=(0, 12))
        self.footer_hint = tk.Label(
            footer,
            text="Работает офлайн, без внешних сервисов.",
            background=BG,
            foreground=OVERLAY1,
            font=(self.family, 9),
        )
        self.footer_hint.pack(side="left")
        tk.Label(
            footer,
            text="Ctrl+Enter: запуск, F1: справка",
            background=BG,
            foreground=OVERLAY1,
            font=(self.family, 9),
        ).pack(side="right")

    def _bind_keys(self) -> None:
        self.root.bind("<Control-Return>", self._on_run_key)
        self.root.bind("<F1>", self._on_help_key)

    def _on_run_key(self, _event: tk.Event) -> str:
        self._start()
        return "break"

    def _on_help_key(self, _event: tk.Event) -> str:
        self._show_about()
        return "break"

    # --- параметры и пресеты ----------------------------------------------------

    def _on_users_changed(self, *_args: Any) -> None:
        if self._preset_guard:
            return
        self._select_preset(None)

    def _apply_preset(self, users: int, key: str) -> None:
        self._preset_guard = True
        self.users_var.set(str(users))
        self._preset_guard = False
        self._select_preset(key)

    def _apply_scenario(self, key: str) -> None:
        if key not in SCENARIOS:
            return
        self._scenario_key = key
        for name, button in self._scenario_buttons.items():
            button.set_variant("selected" if name == key else "secondary")
        self._preset_guard = True
        self.users_var.set(str(SCENARIOS[key]["users"]))
        self._preset_guard = False
        self._select_preset(None)

    def _select_preset(self, key: str | None) -> None:
        self._preset_key = key
        if key == "fast":
            self.preset_fast.set_variant("selected")
            self.preset_full.set_variant("secondary")
        elif key == "full":
            self.preset_fast.set_variant("secondary")
            self.preset_full.set_variant("selected")
        else:
            self.preset_fast.set_variant("secondary")
            self.preset_full.set_variant("secondary")
        self._refresh_hint()

    def _refresh_hint(self) -> None:
        if self._mode == IMPORT_MODE:
            self.preset_hint.configure(
                text="Читает CSV или JSON из выбранного каталога. Маппинг "
                "нужен, если колонки названы иначе."
            )
            return
        if self._scenario_key != "demo":
            profile = SCENARIOS[self._scenario_key]
            self.preset_hint.configure(
                text=f"Сценарий «{profile['label']}»: {profile['description']} "
                f"Сотрудников: {self.users_var.get()}."
            )
            return
        hints = {
            "fast": "300 сотрудников. Небольшой набор для быстрой проверки.",
            "full": "2 500 сотрудников, 12 систем. Полный набор данных и отчётов.",
            None: "Ручные параметры. Значения заданы в блоке «Дополнительно».",
        }
        self.preset_hint.configure(text=hints[self._preset_key])

    def _set_mode(self, mode: str) -> None:
        if mode not in (DEMO_MODE, IMPORT_MODE):
            return
        if self.running and mode != self._mode:
            return
        self._mode = mode

        if mode == DEMO_MODE:
            self.mode_demo_btn.set_variant("selected")
            self.mode_import_btn.set_variant("secondary")
            self.demo_fields.pack(fill="x")
            self.import_fields.pack_forget()
            self._auto_opened_advanced = False
            if str(self.db_var.get()).strip() == "company.db":
                self.db_var.set("demo.db")
            self.footer_hint.configure(
                text="Работает офлайн, без внешних сервисов."
            )
            self._select_preset(self._preset_key)
        else:
            self.mode_demo_btn.set_variant("secondary")
            self.mode_import_btn.set_variant("selected")
            self.demo_fields.pack_forget()
            self.import_fields.pack(fill="x")
            if str(self.db_var.get()).strip() == "demo.db":
                self.db_var.set("company.db")
            self._refresh_hint()
            self.footer_hint.configure(
                text="Своя выгрузка. Программа только читает файлы."
            )
            if not self._advanced_open:
                self._toggle_advanced()
                self._auto_opened_advanced = True

        if not self.running:
            self.status_var.set("Готов к запуску")

    def _toggle_advanced(self) -> None:
        self._advanced_open = not self._advanced_open
        self._auto_opened_advanced = False
        if self._advanced_open:
            self.advanced.pack(fill="x", pady=(14, 0))
            self.advanced_btn.set_text("Свернуть параметры")
        else:
            self.advanced.pack_forget()
            self.advanced_btn.set_text("Дополнительно")

    # --- журнал ----------------------------------------------------------------

    def _log(self, text: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    # --- запуск ----------------------------------------------------------------

    def _read_int(self, var: tk.StringVar, default: int) -> int:
        try:
            return int(str(var.get()).strip())
        except ValueError:
            return default

    def _start(self) -> None:
        if self.running:
            return

        seed = self._read_int(self.seed_var, DEFAULT_SEED)
        users = self._read_int(self.users_var, DEFAULT_USERS)
        data_dir = str(self.data_var.get()).strip() or "data"
        db_path = str(self.db_var.get()).strip() or "demo.db"
        out_dir = str(self.out_var.get()).strip() or "reports"
        mapping = str(self.mapping_var.get()).strip()
        input_format = str(self.format_var.get()).strip() or "auto"
        mode = self._mode
        scenario = self._scenario_key

        if mode == IMPORT_MODE:
            if not os.path.isdir(data_dir):
                self._refuse(f"Каталог с выгрузкой не найден: {data_dir}")
                return
            if not has_input_files(data_dir, input_format):
                self._refuse(
                    f"В каталоге {data_dir} нет файлов аналитической системы "
                    f"(формат: {input_format})."
                )
                return
            if mapping and not os.path.isfile(mapping):
                self._refuse(f"Файл маппинга не найден: {mapping}")
                return
            if mapping:
                try:
                    load_mapping(mapping)
                except (OSError, ValueError) as exc:
                    self._refuse(f"Не удалось прочитать маппинг: {exc}")
                    return
        elif users < 0:
            self._refuse("Число сотрудников не может быть отрицательным.")
            return

        self.running = True
        self._started_at = time.monotonic()
        self.run_btn.set_state("disabled")
        self.run_btn.set_text("Идёт анализ")
        self.mode_demo_btn.set_state("disabled")
        self.mode_import_btn.set_state("disabled")
        self.status_var.set("Идёт анализ")
        if not self.progress.winfo_ismapped():
            self.progress.pack(side="right")
        self.progress.configure(mode="indeterminate", value=0)
        self.progress.start(14)
        self._clear_results()
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")
        self.pdf_btn.set_state("disabled")
        self.html_btn.set_state("disabled")

        if mode == DEMO_MODE:
            self._log(
                f"Сценарий: {SCENARIOS[scenario]['label']}. "
                f"Seed {seed}, сотрудников {users}."
            )
            self._log(
                f"Данные: {data_dir}, база: {db_path}, отчёты: {out_dir}."
            )
        else:
            self._log(f"Своя выгрузка: {data_dir}. Формат: {input_format}.")
            self._log(
                f"Маппинг: {mapping or 'не задан'}. База: {db_path}, "
                f"отчёты: {out_dir}."
            )

        def worker() -> None:
            try:
                if mode == DEMO_MODE:
                    analysis, paths = run_pipeline(
                        data_dir,
                        db_path,
                        out_dir,
                        seed,
                        users,
                        progress=lambda text: self.queue.put(("log", text)),
                        scenario=scenario,
                    )
                else:
                    analysis, paths = run_analysis(
                        data_dir,
                        db_path,
                        out_dir,
                        mapping_path=mapping or None,
                        input_format=input_format,
                        progress=lambda text: self.queue.put(("log", text)),
                    )
                self.queue.put(("done", (analysis, paths)))
            except Exception:  # noqa: BLE001 — показать пользователю в журнале
                self.queue.put(("error", traceback.format_exc()))

        threading.Thread(target=worker, daemon=True).start()

    def _refuse(self, message: str) -> None:
        """Понятная ошибка до запуска: без трассировки."""
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")
        self._log("Ошибка: " + message)
        self.status_var.set("Проверьте параметры запуска")
        self.pdf_btn.set_state("disabled")
        self.html_btn.set_state("disabled")

    def _poll(self) -> None:
        try:
            while True:
                kind, payload = self.queue.get_nowait()
                if kind == "log":
                    self._log(payload)
                elif kind == "done":
                    self._on_done(payload)
                elif kind == "error":
                    self._on_error(payload)
        except queue.Empty:
            pass
        self.root.after(100, self._poll)

    def _on_done(self, payload: tuple[dict[str, Any], dict[str, str]]) -> None:
        analysis, paths = payload
        self.paths = paths
        self._show_results(analysis)
        elapsed = max(0.0, time.monotonic() - self._started_at)
        seconds = f"{elapsed:.0f} с"
        self._log(f"Готово за {seconds}.")
        self._log(f"HTML: {paths['html']}")
        self._log(f"PDF:  {paths['pdf']}")
        self.running = False
        self.progress.stop()
        self.progress.configure(mode="determinate", value=100)
        self.run_btn.set_state("normal")
        self.run_btn.set_text("Запустить анализ")
        self.mode_demo_btn.set_state("normal")
        self.mode_import_btn.set_state("normal")
        self.status_var.set(f"Готово за {seconds}")
        self.html_btn.set_state("normal")
        self.pdf_btn.set_state("normal")
        if self._auto_opened_advanced and self._advanced_open:
            self._toggle_advanced()
            self.root.after_idle(self.results_scroll.refresh)

    def _on_error(self, tb: str) -> None:
        self._log("Ошибка:\n" + tb)
        self.running = False
        self.progress.stop()
        self.progress.configure(mode="determinate", value=0)
        self.progress.pack_forget()
        self.run_btn.set_state("normal")
        self.run_btn.set_text("Запустить анализ")
        self.mode_demo_btn.set_state("normal")
        self.mode_import_btn.set_state("normal")
        self.status_var.set("Ошибка. Подробности в журнале.")
        self.pdf_btn.set_state("disabled")
        self.html_btn.set_state("disabled")

    def _clear_results(self) -> None:
        for child in self.results_body.winfo_children():
            child.destroy()
        self.html_btn.set_state("disabled")
        self.pdf_btn.set_state("disabled")
        self.paths = None
        self.departments = []
        self.chart = None
        self.results_body.update_idletasks()
        self.results_scroll.refresh()

    # --- результаты ------------------------------------------------------------

    def _render_placeholder(self) -> None:
        for child in self.results_body.winfo_children():
            child.destroy()

        wrap = tk.Frame(self.results_body, background=CARD)
        wrap.pack(expand=True)

        art = tk.Canvas(
            wrap,
            width=132,
            height=106,
            background=CARD,
            highlightthickness=0,
            borderwidth=0,
        )
        art.pack(pady=(0, 12))
        art.create_oval(
            18, 8, 114, 104, outline=theme.blend(MAUVE, BASE, 0.45), width=3
        )
        art.create_line(
            42, 74, 42, 48, width=10, capstyle="round", fill=PEACH
        )
        art.create_line(
            64, 74, 64, 30, width=10, capstyle="round", fill=MAUVE
        )
        art.create_line(
            86, 74, 86, 58, width=10, capstyle="round", fill=TEAL
        )
        art.create_oval(28, 22, 38, 32, fill=YELLOW, outline="")

        tk.Label(
            wrap,
            text="Здесь появятся результаты",
            background=CARD,
            foreground=TEXT,
            font=(self.family, 13, "bold"),
        ).pack()
        tk.Label(
            wrap,
            text="Запустите анализ: появятся доля неиспользуемых выдач, "
            "покрытие модели ролей, кампания и график по отделам.",
            background=CARD,
            foreground=SUBTEXT0,
            font=(self.family, 9),
            wraplength=360,
            justify="center",
        ).pack(pady=(4, 0))

    def _kpi_tile(
        self,
        parent: tk.Frame,
        column: int,
        row: int,
        label: str,
        value: str,
        color: str,
    ) -> None:
        tile = tk.Frame(
            parent,
            background=MANTLE,
            highlightthickness=1,
            highlightbackground=SURFACE0,
        )
        tile.grid(row=row, column=column, sticky="nsew", padx=4, pady=3)

        inner = tk.Frame(tile, background=MANTLE)
        inner.pack(fill="both", expand=True, padx=11, pady=5)

        top = tk.Frame(inner, background=MANTLE)
        top.pack(fill="x")
        dot = tk.Canvas(
            top,
            width=10,
            height=10,
            background=MANTLE,
            highlightthickness=0,
            borderwidth=0,
        )
        dot.pack(side="left")
        dot.create_oval(1, 1, 9, 9, fill=color, outline="")
        tk.Label(
            top,
            text=label,
            background=MANTLE,
            foreground=SUBTEXT0,
            font=(self.family, 8, "bold"),
        ).pack(side="left", padx=(6, 0))

        bottom = tk.Frame(inner, background=MANTLE)
        bottom.pack(fill="x", pady=(1, 0))
        tk.Label(
            bottom,
            text=value,
            background=MANTLE,
            foreground=TEXT,
            font=(self.family, 15, "bold"),
        ).pack(side="left")

    def _show_results(self, analysis: dict[str, Any]) -> None:
        dead = analysis.get("dead_access") or {}
        roles = (analysis.get("roles_model") or {}).get("metrics") or {}
        campaign = (analysis.get("campaign") or {}).get("summary") or {}
        sod = analysis.get("sod") or []

        for child in self.results_body.winfo_children():
            child.destroy()

        hero = tk.Frame(self.results_body, background=CARD)
        hero.pack(fill="x", pady=(0, 6))
        hero.columnconfigure(1, weight=1)
        tk.Label(
            hero,
            text=_fmt_pct(dead.get("rate")),
            background=CARD,
            foreground=RED,
            font=(self.family, 32, "bold"),
        ).grid(row=0, column=0, sticky="w")

        hero_text = tk.Frame(hero, background=CARD)
        hero_text.grid(row=0, column=1, sticky="w", padx=(14, 0), pady=(6, 0))
        tk.Label(
            hero_text,
            text="Доля неиспользуемых выдач",
            background=CARD,
            foreground=SUBTEXT0,
            font=(self.family, 9, "bold"),
        ).pack(anchor="w")
        tk.Label(
            hero_text,
            text=f"{_fmt_int(dead.get('dead'))} из {_fmt_int(dead.get('total'))} "
            "выдач не использовались за 12 месяцев.",
            background=CARD,
            foreground=SUBTEXT1,
            font=(self.family, 9),
            wraplength=300,
            justify="left",
        ).pack(anchor="w", pady=(2, 0))

        cards = tk.Frame(self.results_body, background=CARD)
        cards.pack(fill="x")
        for column in range(3):
            cards.columnconfigure(column, weight=1, uniform="kpi")

        critical = sum(
            1
            for item in sod
            if isinstance(item, dict)
            and str(item.get("severity", "")).lower() == "high"
        )
        values = [
            ("Покрытие ролей", _fmt_pct(roles.get("coverage")), SKY),
            ("Исключения", _fmt_int(roles.get("exception_count")), PEACH),
            ("К отзыву", _fmt_int(campaign.get("to_revoke")), RED),
            ("Подтвердить", _fmt_int(campaign.get("to_confirm")), MAUVE),
            ("Конфликты SoD", _fmt_int(len(sod)), MAROON),
            ("Решений", _fmt_int(campaign.get("total_items")), TEAL),
        ]
        for index, (label, value, color) in enumerate(values):
            self._kpi_tile(cards, index % 3, index // 3, label, value, color)

        details = [
            f"Ролей в модели: {_fmt_int(roles.get('role_count'))}",
            f"MDL: {_fmt_int(roles.get('mdl_score'))}",
            f"Критичных конфликтов SoD: {_fmt_int(critical)}",
        ]
        tk.Label(
            self.results_body,
            text=". ".join(details) + ".",
            background=CARD,
            foreground=SUBTEXT0,
            font=(self.family, 8),
        ).pack(anchor="w", pady=(2, 0))

        tk.Label(
            self.results_body,
            text="Неиспользуемые выдачи по отделам",
            background=CARD,
            foreground=SUBTEXT0,
            font=(self.family, 9, "bold"),
        ).pack(anchor="w", pady=(6, 2))
        self.departments = [
            item
            for item in analysis.get("dead_by_department") or []
            if isinstance(item, dict)
        ]
        self.chart = tk.Canvas(
            self.results_body,
            height=135,
            background=CARD,
            highlightthickness=0,
            borderwidth=0,
        )
        self.chart.pack(fill="x")
        self.chart.bind("<Configure>", lambda _event: self._draw_chart())
        self.results_scroll.bind_wheel()
        self.results_body.update_idletasks()
        self.results_scroll.refresh()
        self.root.after_idle(self._draw_chart)
        self.root.after_idle(self.results_scroll.refresh)

    def _draw_chart(self) -> None:
        canvas = getattr(self, "chart", None)
        if canvas is None or not canvas.winfo_exists():
            return
        canvas.delete("all")
        items = self.departments[:8]
        if not items:
            canvas.create_text(
                8,
                12,
                anchor="nw",
                fill=SUBTEXT0,
                text="Нет данных по отделам.",
                font=(self.family, 9),
            )
            return

        width = max(canvas.winfo_width(), 320)
        height = max(canvas.winfo_height(), 120)
        label_w = 108
        value_w = 56
        row_h = max(16, min(23, int((height - 10) / max(len(items), 1))))
        track_x = label_w + 8
        track_w = max(width - track_x - value_w - 8, 40)

        for index, item in enumerate(items):
            try:
                rate = float(item.get("rate") or 0.0)
            except (TypeError, ValueError):
                rate = 0.0
            rate = max(0.0, min(1.0, rate))
            y = 8 + index * row_h
            department = str(item.get("department") or "—")
            if len(department) > 15:
                department = department[:14] + "…"
            canvas.create_text(
                0,
                y,
                anchor="w",
                text=department,
                fill=TEXT,
                font=(self.family, 9),
            )
            canvas.create_line(
                track_x,
                y,
                track_x + track_w,
                y,
                width=8,
                capstyle="round",
                fill=SURFACE1,
            )
            bar_w = track_w * rate
            if bar_w > 1:
                canvas.create_line(
                    track_x,
                    y,
                    track_x + bar_w,
                    y,
                    width=8,
                    capstyle="round",
                    fill=PEACH,
                )
            canvas.create_text(
                width - 2,
                y,
                anchor="e",
                text=f"{rate * 100:.1f}%".replace(".", ","),
                fill=SUBTEXT0,
                font=(self.family, 8),
            )

    # --- окно «О программе» -----------------------------------------------------

    def _show_about(self) -> None:
        if self._about_window is not None and self._about_window.winfo_exists():
            self._about_window.lift()
            self._about_window.focus_force()
            return

        win = tk.Toplevel(self.root)
        self._about_window = win
        win.title("О программе")
        win.configure(background=BG)
        win.resizable(False, False)
        win.transient(self.root)

        width = 620
        height = min(680, max(win.winfo_screenheight() - 48, 600))
        screen_w = win.winfo_screenwidth()
        screen_h = win.winfo_screenheight()
        x = max((screen_w - width) // 2, 24)
        y = max((screen_h - height) // 2, 24)
        win.geometry(f"{width}x{height}+{x}+{y}")
        win.protocol("WM_DELETE_WINDOW", self._close_about)
        win.bind("<Escape>", lambda _event: self._close_about())

        head = tk.Frame(win, background=CARD)
        head.pack(fill="x")
        head_inner = tk.Frame(head, background=CARD)
        head_inner.pack(fill="x", padx=26, pady=20)

        deco = add_memphis(head_inner, 190, 70)
        deco.pack(side="right", padx=(10, 0))

        brand = tk.Frame(head_inner, background=CARD)
        brand.pack(side="left")
        if self._logo_source is not None:
            logo = self._logo_source.subsample(2, 2)
            logo_label = tk.Label(
                brand, image=logo, background=CARD, borderwidth=0
            )
            logo_label.image = logo  # type: ignore[attr-defined]
            logo_label.pack(side="left", padx=(0, 12))
        titles = tk.Frame(brand, background=CARD)
        titles.pack(side="left")
        tk.Label(
            titles,
            text=PRODUCT_NAME,
            background=CARD,
            foreground=TEXT,
            font=(self.family, 15, "bold"),
            wraplength=330,
            justify="left",
        ).pack(anchor="w")
        tk.Label(
            titles,
            text=f"версия {__version__}",
            background=CARD,
            foreground=SUBTEXT1,
            font=(self.family, 10),
        ).pack(anchor="w")

        stripe = tk.Frame(head, background=CARD)
        stripe.pack(fill="x")
        for color in (MAUVE, PEACH, TEAL, SKY):
            tk.Frame(stripe, background=color, height=3).pack(
                side="left", fill="x", expand=True
            )

        body = tk.Frame(win, background=BG)
        body.pack(fill="both", expand=True, padx=26, pady=(18, 0))

        self._about_section(
            body,
            "Что делает",
            "Читает выгрузки из учётных систем и показывает, какие права "
            "не используются, где нарушено разделение обязанностей и кто "
            "получает больше прав, чем коллеги на той же должности.",
        )

        tk.Label(
            body,
            text="Как работает",
            background=BG,
            foreground=MAUVE,
            font=(self.family, 10, "bold"),
        ).pack(anchor="w", pady=(0, 6))
        steps = [
            (MAUVE, "Загрузка выгрузки из учётных систем в SQLite."),
            (PEACH, "Аналитика: неиспользуемые выдачи, отклонения от группы, SoD."),
            (TEAL, "Поиск ролей, метрики модели и кампания подтверждения."),
            (SKY, "Отчёт в HTML и PDF. Программа только читает данные."),
        ]
        for number, (color, text) in enumerate(steps, start=1):
            row = tk.Frame(body, background=BG)
            row.pack(anchor="w", fill="x", pady=2)
            badge = tk.Canvas(
                row,
                width=20,
                height=20,
                background=BG,
                highlightthickness=0,
                borderwidth=0,
            )
            badge.pack(side="left")
            badge.create_oval(1, 1, 19, 19, fill=color, outline="")
            badge.create_text(
                10,
                10,
                text=str(number),
                fill=BASE,
                font=(self.family, 8, "bold"),
            )
            tk.Label(
                row,
                text=text,
                background=BG,
                foreground=TEXT,
                font=(self.family, 10),
                anchor="w",
            ).pack(side="left", padx=(8, 0))

        pillow_note = (
            "Pillow установлен, формы сглажены."
            if theme.HAS_PILLOW
            else "Pillow не найден, формы рисуются средствами tkinter."
        )
        self._about_section(
            body,
            "Стек",
            "Python 3.11 или новее, SQLite, tkinter, Catppuccin Latte. "
            + pillow_note
            + " Отчёты собираются офлайн, без внешних ресурсов.",
            pady_top=14,
        )

        tk.Label(
            body,
            text="Горячие клавиши",
            background=BG,
            foreground=MAUVE,
            font=(self.family, 10, "bold"),
        ).pack(anchor="w", pady=(0, 6))
        for keys, description in (
            ("Ctrl+Enter", "запустить анализ"),
            ("F1", "открыть эту справку"),
            ("Esc", "закрыть окно"),
        ):
            row = tk.Frame(body, background=BG)
            row.pack(anchor="w", fill="x", pady=2)
            tk.Label(
                row,
                text=keys,
                background=CRUST,
                foreground=TEXT,
                font=(self.mono, 9),
                padx=8,
                pady=3,
            ).pack(side="left")
            tk.Label(
                row,
                text=description,
                background=BG,
                foreground=TEXT,
                font=(self.family, 10),
            ).pack(side="left", padx=(10, 0))

        foot = tk.Frame(win, background=BG)
        foot.pack(fill="x", padx=26, pady=16)
        PillButton(
            foot,
            "Закрыть",
            self._close_about,
            variant="primary",
            height=36,
            padx=20,
        ).pack(side="right")

        win.grab_set()
        win.focus_force()

    def _about_section(
        self, parent: tk.Frame, title: str, text: str, pady_top: int = 0
    ) -> None:
        tk.Label(
            parent,
            text=title,
            background=BG,
            foreground=MAUVE,
            font=(self.family, 10, "bold"),
        ).pack(anchor="w", pady=(pady_top, 4))
        tk.Label(
            parent,
            text=text,
            background=BG,
            foreground=TEXT,
            font=(self.family, 10),
            justify="left",
            wraplength=552,
        ).pack(anchor="w", pady=(0, 14))

    def _close_about(self) -> None:
        win = self._about_window
        if win is None:
            return
        try:
            win.grab_release()
        except tk.TclError:  # pragma: no cover
            pass
        win.destroy()
        self._about_window = None

    # --- открытие отчёта --------------------------------------------------------

    def _open(self, kind: str) -> None:
        if not self.paths:
            return
        path = self.paths.get(kind)
        if path and os.path.exists(path):
            webbrowser.open("file://" + os.path.abspath(path))
            self._log(f"Открываю {path}")


def main(argv: list[str] | None = None) -> int:
    """Точка входа `python -m accessminer gui`."""
    root = tk.Tk()
    AccessControlApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
