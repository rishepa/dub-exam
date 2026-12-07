"""Графический интерфейс AccessMiner (tkinter, только stdlib).

Запуск:

    python -m accessminer gui

GUI — тонкая обёртка над той же цепочкой, что и CLI (`run_demo`):
generate -> ingest -> analyze -> mine -> campaign -> report. Вся тяжёлая
работа идёт в фоновом потоке, чтобы окно не зависало; прогресс и результат
возвращаются в основной поток через очередь.
"""

from __future__ import annotations

import os
import queue
import threading
import tkinter as tk
import tkinter.font as tkfont
import traceback
import webbrowser
from collections.abc import Callable
from tkinter import scrolledtext, ttk
from typing import Any

from . import __version__
from . import icon as app_icon
from .cli import DEFAULT_SEED, DEFAULT_USERS

# --- пайплайн с прогрессом ----------------------------------------------------

ProgressFn = Callable[[str], None]


def run_pipeline(
    data_dir: str,
    db_path: str,
    out_dir: str,
    seed: int,
    num_users: int,
    progress: ProgressFn,
) -> tuple[dict[str, Any], dict[str, str]]:
    """Та же цепочка, что cli.run_demo, но с сообщениями о ходе выполнения."""
    from . import report
    from .cli import collect_analysis
    from .generator import generate
    from .ingest import ingest

    os.makedirs(data_dir, exist_ok=True)
    os.makedirs(out_dir, exist_ok=True)

    progress("1/4. Генерация синтетического датасета…")
    gen = generate(data_dir, seed=seed, num_users=num_users)
    progress(
        f"    сотрудников {gen.get('num_users')}, систем {gen.get('num_systems')}, "
        f"прав {gen.get('num_entitlements')}, выдач {gen.get('num_assignments')}"
    )

    progress("2/4. Загрузка CSV в SQLite…")
    ing = ingest(data_dir, db_path)
    total_rows = sum(int(v) for v in ing["counts"].values())
    progress(f"    загружено таблиц {len(ing['counts'])}, строк {total_rows}")

    progress("3/4. Аналитика, поиск ролей и кампания подтверждения…")
    analysis = collect_analysis(
        db_path,
        generation=gen,
        data_dir=data_dir,
        progress=progress,
    )

    progress("4/4. Сборка отчёта (HTML и PDF)…")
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


# --- палитра -------------------------------------------------------------------

BG = "#f2f4f7"
CARD = "#ffffff"
INK = "#1d2939"
MUTED = "#667085"
LINE = "#d0d5dd"
ACCENT = "#b42318"
SKY = "#175cd3"
VIOLET = "#6941c6"
AMBER = "#b54708"
GREEN = "#027a48"
TRACK = "#eaecf0"


# --- приложение ----------------------------------------------------------------

class AccessMinerApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.running = False
        self.paths: dict[str, str] | None = None
        self.departments: list[dict[str, Any]] = []
        self._logo_source: tk.PhotoImage | None = None

        root.title("AccessMiner: учёт прав доступа")
        root.geometry("1040x780")
        root.minsize(900, 680)
        root.configure(background=BG)

        self._set_icon()
        self._build_style()
        self._build_widgets()

        # Поллинг очереди из фонового потока.
        self.root.after(100, self._poll)

    # --- иконка и шрифты --------------------------------------------------------

    def _set_icon(self) -> None:
        """Иконка окна: PNG вшит в код, внешних файлов не нужно."""
        try:
            self._logo_source = tk.PhotoImage(data=app_icon.PNG_BASE64)
            self.root.iconphoto(True, self._logo_source)
        except tk.TclError:
            self._logo_source = None

    def _family(self) -> str:
        return tkfont.nametofont("TkDefaultFont").actual("family")

    # --- стиль -----------------------------------------------------------------

    def _build_style(self) -> None:
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        family = self._family()
        style.configure("TFrame", background=BG)
        style.configure("TLabel", background=BG, foreground=INK)
        style.configure("Card.TFrame", background=CARD)
        style.configure("Card.TLabel", background=CARD, foreground=INK)
        style.configure(
            "Title.TLabel",
            background=INK,
            foreground="#ffffff",
            font=(family, 20, "bold"),
        )
        style.configure(
            "Subtitle.TLabel", background=INK, foreground="#c3cbd8", font=(family, 10)
        )
        style.configure(
            "Band.TLabel", background=INK, foreground="#c3cbd8", font=(family, 9)
        )
        style.configure("Section.TLabel", background=CARD, foreground=MUTED,
                        font=(family, 9, "bold"))
        style.configure(
            "Hero.TLabel",
            background=CARD,
            foreground=ACCENT,
            font=(family, 46, "bold"),
        )
        style.configure(
            "HeroCaption.TLabel", background=CARD, foreground="#344054",
            font=(family, 11),
        )
        style.configure("KpiLabel.TLabel", background=CARD, foreground=MUTED,
                        font=(family, 8, "bold"))
        style.configure(
            "KpiValue.TLabel", background=CARD, foreground=INK, font=(family, 16, "bold")
        )
        style.configure("KpiNote.TLabel", background=CARD, foreground=MUTED,
                        font=(family, 8))
        style.configure(
            "Accent.TButton",
            background=ACCENT,
            foreground="#ffffff",
            font=(family, 11, "bold"),
            padding=(20, 9),
            borderwidth=0,
        )
        style.map(
            "Accent.TButton",
            background=[("active", "#912018"), ("disabled", "#d9a19c")],
        )
        style.configure("TButton", padding=(14, 7), font=(family, 10))
        style.configure(
            "FieldLabel.TLabel", background=CARD, foreground=MUTED, font=(family, 8, "bold")
        )
        style.configure("Hint.TLabel", background=BG, foreground=MUTED, font=(family, 9))
        self.style = style

    # --- виджеты ---------------------------------------------------------------

    def _build_widgets(self) -> None:
        family = self._family()

        # Шапка: тёмная полоса с логотипом и версией.
        band = tk.Frame(self.root, background=INK)
        band.pack(fill="x")
        band_inner = tk.Frame(band, background=INK)
        band_inner.pack(fill="x", padx=20, pady=14)

        if self._logo_source is not None:
            logo = self._logo_source.subsample(2, 2)
            logo_label = tk.Label(band_inner, image=logo, background=INK, borderwidth=0)
            logo_label.image = logo  # type: ignore[attr-defined]  # ссылка, иначе Tk соберёт картинку
            logo_label.pack(side="left", padx=(0, 14))

        titles = tk.Frame(band_inner, background=INK)
        titles.pack(side="left")
        ttk.Label(titles, text="AccessMiner", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            titles,
            text="Учёт прав доступа: неиспользуемые права, роли и SoD",
            style="Subtitle.TLabel",
        ).pack(anchor="w")

        ttk.Label(
            band_inner, text=f"версия {__version__}", style="Band.TLabel"
        ).pack(side="right")

        # Параметры запуска.
        params = ttk.Frame(self.root, style="Card.TFrame")
        params.pack(fill="x", padx=20, pady=(16, 10))
        for column in range(6):
            params.columnconfigure(column, weight=1 if column % 2 else 0)

        self.seed_var = tk.StringVar(value=str(DEFAULT_SEED))
        self.users_var = tk.StringVar(value=str(DEFAULT_USERS))
        self.data_var = tk.StringVar(value="data")
        self.db_var = tk.StringVar(value="demo.db")
        self.out_var = tk.StringVar(value="reports")

        fields = [
            ("SEED", self.seed_var),
            ("СОТРУДНИКОВ", self.users_var),
            ("КАТАЛОГ ДАННЫХ", self.data_var),
            ("ФАЙЛ БД", self.db_var),
            ("КАТАЛОГ ОТЧЁТОВ", self.out_var),
        ]
        for index, (label, var) in enumerate(fields):
            row = (index // 3) * 2
            column = (index % 3) * 2
            ttk.Label(
                params, text=label, style="FieldLabel.TLabel"
            ).grid(row=row, column=column, sticky="w", padx=12, pady=(10, 0))
            ttk.Entry(params, textvariable=var).grid(
                row=row + 1,
                column=column,
                columnspan=2,
                sticky="ew",
                padx=(12, 12),
                pady=(2, 6),
            )

        actions = ttk.Frame(params, style="Card.TFrame")
        actions.grid(row=4, column=0, columnspan=6, sticky="ew", padx=12, pady=(4, 12))
        self.run_btn = ttk.Button(
            actions,
            text="Запустить анализ",
            style="Accent.TButton",
            command=self._start,
        )
        self.run_btn.pack(side="left")

        self.progress = ttk.Progressbar(
            actions, mode="indeterminate", length=170, maximum=100
        )
        self.status_var = tk.StringVar(value="Готов к запуску.")
        ttk.Label(actions, textvariable=self.status_var, style="Hint.TLabel").pack(
            side="left", padx=14
        )

        self.html_btn = ttk.Button(
            actions,
            text="Открыть HTML-отчёт",
            state="disabled",
            command=lambda: self._open("html"),
        )
        self.pdf_btn = ttk.Button(
            actions, text="Открыть PDF", state="disabled", command=lambda: self._open("pdf")
        )
        self.pdf_btn.pack(side="right")
        self.html_btn.pack(side="right", padx=8)

        body = ttk.Frame(self.root)
        body.pack(fill="both", expand=True, padx=20, pady=(0, 12))
        body.columnconfigure(0, weight=3)
        body.columnconfigure(1, weight=2)
        body.rowconfigure(0, weight=1)

        # Левая колонка — журнал выполнения.
        left = ttk.Frame(body, style="Card.TFrame")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        ttk.Label(left, text="ЖУРНАЛ", style="Section.TLabel").pack(
            anchor="w", padx=14, pady=(12, 6)
        )
        self.log = scrolledtext.ScrolledText(
            left,
            height=18,
            wrap="word",
            font=(family, 9),
            relief="flat",
            highlightthickness=0,
            borderwidth=0,
            background="#f9fafb",
            foreground=INK,
            insertbackground=INK,
            state="disabled",
            padx=8,
            pady=6,
        )
        self.log.pack(fill="both", expand=True, padx=14, pady=(0, 14))

        # Правая колонка — результаты.
        right = ttk.Frame(body, style="Card.TFrame")
        right.grid(row=0, column=1, sticky="nsew")
        self.results = right

        footer = ttk.Frame(self.root)
        footer.pack(fill="x", padx=20, pady=(0, 10))
        self._render_placeholder()

    def _render_placeholder(self) -> None:
        for child in self.results.winfo_children():
            child.destroy()
        ttk.Label(self.results, text="РЕЗУЛЬТАТ", style="Section.TLabel").pack(
            anchor="w", padx=14, pady=(12, 6)
        )
        ttk.Label(
            self.results,
            text="Запустите анализ: здесь появятся доля неиспользуемых выдач, "
            "покрытие модели ролей, кампания и график по отделам.",
            style="HeroCaption.TLabel",
            wraplength=380,
            justify="left",
        ).pack(anchor="w", padx=14, pady=(6, 12))

    # --- логирование -----------------------------------------------------------

    def _log(self, text: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    # --- запуск -----------------------------------------------------------------

    def _read_int(self, var: tk.StringVar, default: int) -> int:
        try:
            return int(str(var.get()).strip())
        except ValueError:
            return default

    def _start(self) -> None:
        if self.running:
            return
        self.running = True
        self.run_btn.configure(state="disabled")
        self.status_var.set("Выполняется…")
        self.progress.pack(side="left", padx=14)
        self.progress.start(12)
        self._clear_results()

        seed = self._read_int(self.seed_var, DEFAULT_SEED)
        users = self._read_int(self.users_var, DEFAULT_USERS)
        data_dir = str(self.data_var.get()).strip() or "data"
        db_path = str(self.db_var.get()).strip() or "demo.db"
        out_dir = str(self.out_var.get()).strip() or "reports"

        def worker() -> None:
            try:
                analysis, paths = run_pipeline(
                    data_dir, db_path, out_dir, seed, users,
                    progress=lambda s: self.queue.put(("log", s)),
                )
                self.queue.put(("done", (analysis, paths)))
            except Exception:  # noqa: BLE001 — показать пользователю в журнале
                self.queue.put(("error", traceback.format_exc()))

        threading.Thread(target=worker, daemon=True).start()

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

    # --- завершение -------------------------------------------------------------

    def _stop_progress(self) -> None:
        self.progress.stop()
        self.progress.pack_forget()

    def _on_done(self, payload: tuple[dict[str, Any], dict[str, str]]) -> None:
        analysis, paths = payload
        self.paths = paths
        self._show_results(analysis)
        self._log("Готово.")
        self._log(f"HTML: {paths['html']}")
        self._log(f"PDF:  {paths['pdf']}")
        self.running = False
        self._stop_progress()
        self.run_btn.configure(state="normal")
        self.status_var.set("Готово.")
        self.html_btn.configure(state="normal")
        self.pdf_btn.configure(state="normal")

    def _on_error(self, tb: str) -> None:
        self._log("Ошибка:\n" + tb)
        self.running = False
        self._stop_progress()
        self.run_btn.configure(state="normal")
        self.status_var.set("Ошибка (см. журнал).")

    def _clear_results(self) -> None:
        for child in self.results.winfo_children():
            child.destroy()
        self.html_btn.configure(state="disabled")
        self.pdf_btn.configure(state="disabled")
        self.paths = None
        self.departments = []

    # --- вывод результатов ------------------------------------------------------

    def _kpi_card(
        self, parent: tk.Frame, column: int, row: int, label: str, value: str,
        note: str, color: str,
    ) -> None:
        card = tk.Frame(parent, background=CARD, highlightthickness=1,
                        highlightbackground="#e4e7ec")
        card.grid(row=row, column=column, sticky="nsew", padx=4, pady=4)
        strip = tk.Frame(card, background=color, width=4)
        strip.pack(side="left", fill="y")
        inner = tk.Frame(card, background=CARD)
        inner.pack(side="left", fill="both", expand=True, padx=8, pady=6)
        tk.Label(inner, text=label, background=CARD, foreground=MUTED,
                 font=(self._family(), 8, "bold")).pack(anchor="w")
        tk.Label(inner, text=value, background=CARD, foreground=INK,
                 font=(self._family(), 15, "bold")).pack(anchor="w")
        if note:
            tk.Label(inner, text=note, background=CARD, foreground=MUTED,
                     font=(self._family(), 8), wraplength=190,
                     justify="left").pack(anchor="w")

    def _show_results(self, analysis: dict[str, Any]) -> None:
        dead = analysis.get("dead_access") or {}
        rm = (analysis.get("roles_model") or {}).get("metrics") or {}
        campaign = (analysis.get("campaign") or {}).get("summary") or {}
        sod = analysis.get("sod") or []

        self._render_placeholder()
        ttk.Label(self.results, text="РЕЗУЛЬТАТ", style="Section.TLabel").pack(
            anchor="w", padx=14, pady=(12, 0)
        )
        ttk.Label(
            self.results, text=_fmt_pct(dead.get("rate")), style="Hero.TLabel"
        ).pack(anchor="w", padx=14)
        ttk.Label(
            self.results,
            text=f"{_fmt_int(dead.get('dead'))} из {_fmt_int(dead.get('total'))} "
            "выдач не использовались ни разу за 12 месяцев.",
            style="HeroCaption.TLabel",
            wraplength=380,
            justify="left",
        ).pack(anchor="w", padx=14, pady=(0, 10))

        cards = tk.Frame(self.results, background=CARD)
        cards.pack(fill="x", padx=10)
        cards.columnconfigure(0, weight=1, uniform="kpi")
        cards.columnconfigure(1, weight=1, uniform="kpi")

        critical = sum(
            1
            for item in sod
            if isinstance(item, dict) and str(item.get("severity", "")).lower() == "high"
        )
        values = [
            ("ПОКРЫТИЕ МОДЕЛИ РОЛЕЙ", _fmt_pct(rm.get("coverage")),
             f"{_fmt_int(rm.get('role_count'))} ролей", SKY),
            ("ИСКЛЮЧЕНИЯ ВНЕ РОЛЕЙ", _fmt_int(rm.get("exception_count")),
             f"MDL-оценка {_fmt_int(rm.get('mdl_score'))}", AMBER),
            ("К ОТЗЫВУ", _fmt_int(campaign.get("to_revoke")),
             "не используются", ACCENT),
            ("ПОДТВЕРДИТЬ У ВЛАДЕЛЬЦА", _fmt_int(campaign.get("to_confirm")),
             "исключения вне ролей", VIOLET),
            ("SoD-КОНФЛИКТЫ", _fmt_int(len(sod)),
             f"критичных: {_fmt_int(critical)}", ACCENT),
            ("РЕШЕНИЙ В КАМПАНИИ", _fmt_int(campaign.get("total_items")),
             "отзыв, подтверждение, SoD", GREEN),
        ]
        for index, (label, value, note, color) in enumerate(values):
            self._kpi_card(cards, index % 2, index // 2, label, value, note, color)

        ttk.Label(
            self.results,
            text="НЕИСПОЛЬЗУЕМЫЕ ВЫДАЧИ ПО ОТДЕЛАМ",
            style="Section.TLabel",
        ).pack(anchor="w", padx=14, pady=(12, 2))
        self.departments = [
            item
            for item in analysis.get("dead_by_department") or []
            if isinstance(item, dict)
        ]
        self.chart = tk.Canvas(
            self.results,
            height=190,
            background=CARD,
            highlightthickness=0,
            borderwidth=0,
        )
        self.chart.pack(fill="x", expand=True, padx=14, pady=(0, 12))
        self.chart.bind("<Configure>", lambda _event: self._draw_chart())

    def _draw_chart(self) -> None:
        canvas = getattr(self, "chart", None)
        if canvas is None or not canvas.winfo_exists():
            return
        canvas.delete("all")
        items = self.departments[:8]
        if not items:
            canvas.create_text(
                8, 12, anchor="nw", fill=MUTED,
                text="Нет данных по отделам.", font=(self._family(), 9),
            )
            return

        width = max(canvas.winfo_width(), 320)
        label_w = 116
        value_w = 78
        row_h = max(18, min(24, int((canvas.winfo_height() - 10) / max(len(items), 1))))
        track_x = label_w + 6
        track_w = max(width - track_x - value_w - 10, 40)
        family = self._family()

        for index, item in enumerate(items):
            try:
                rate = float(item.get("rate") or 0.0)
            except (TypeError, ValueError):
                rate = 0.0
            rate = max(0.0, min(1.0, rate))
            y = 6 + index * row_h
            department = str(item.get("department") or "—")
            if len(department) > 16:
                department = department[:15] + "…"
            canvas.create_text(
                0, y + row_h / 2, anchor="w", text=department, fill=INK,
                font=(family, 9),
            )
            canvas.create_rectangle(
                track_x, y + row_h / 2 - 4, track_x + track_w, y + row_h / 2 + 4,
                fill=TRACK, outline="",
            )
            bar_w = track_w * rate
            if bar_w > 0.5:
                canvas.create_rectangle(
                    track_x, y + row_h / 2 - 4, track_x + bar_w, y + row_h / 2 + 4,
                    fill=ACCENT, outline="",
                )
            canvas.create_text(
                width - 2, y + row_h / 2, anchor="e",
                text=f"{rate * 100:.1f}%".replace(".", ","), fill=MUTED,
                font=(family, 8),
            )

    # --- открытие отчёта ---------------------------------------------------------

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
    AccessMinerApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
