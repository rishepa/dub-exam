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
import traceback
import webbrowser
import tkinter as tk
from tkinter import ttk, scrolledtext
from typing import Any, Callable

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
    from . import analytics, miner, report, review
    from .db import connect
    from .generator import dataset_hash, generate
    from .ingest import ingest, quality_report

    os.makedirs(data_dir, exist_ok=True)
    os.makedirs(out_dir, exist_ok=True)

    progress("1/6 · Генерация синтетического датасета…")
    gen = generate(data_dir, seed=seed, num_users=num_users)
    progress(
        f"    сотрудников {gen.get('num_users')}, систем {gen.get('num_systems')}, "
        f"прав {gen.get('num_entitlements')}, выдач {gen.get('num_assignments')}"
    )

    progress("2/6 · Загрузка CSV в SQLite…")
    ing = ingest(data_dir, db_path)
    total_rows = sum(int(v) for v in ing["counts"].values())
    progress(f"    загружено таблиц {len(ing['counts'])}, строк {total_rows}")

    progress("3/6 · Аналитика: dead access, peer groups, SoD…")
    summary = analytics.summary_numbers(db_path)
    dead = analytics.dead_access_rate(db_path)
    usage_gap = analytics.usage_gap_report(db_path)
    peers = analytics.peer_group_deviations(db_path)
    sod = analytics.sod_violations(db_path)

    conn = connect(db_path)
    try:
        quality = quality_report(conn)
    finally:
        conn.close()

    progress("4/6 · Role mining (Apriori + MDL)…")
    roles_model = miner.mine_roles(db_path)

    progress("5/6 · Кампания подтверждения доступов…")
    campaign = review.build_campaign(db_path, roles_model)

    analysis = {
        "summary": summary,
        "dead_access": dead,
        "usage_gap": usage_gap,
        "peers": peers,
        "sod": sod,
        "quality": quality,
        "roles_model": roles_model,
        "campaign": campaign,
        "generation": gen,
        "dataset_hash": dataset_hash(data_dir),
    }

    progress("6/6 · Сборка отчёта (HTML + PDF)…")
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

class AccessMinerApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.queue: "queue.Queue[tuple[str, Any]]" = queue.Queue()
        self.running = False
        self.paths: dict[str, str] | None = None

        root.title("AccessMiner — учёт прав доступа")
        root.geometry("980x720")
        root.minsize(860, 620)

        self._build_style()
        self._build_widgets()

        # Поллинг очереди из фонового потока.
        self.root.after(100, self._poll)

    # --- стиль -----------------------------------------------------------------

    def _build_style(self) -> None:
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("TFrame", background="#f2f4f7")
        style.configure("TLabel", background="#f2f4f7", foreground="#1d2939")
        style.configure("Panel.TFrame", background="#ffffff", relief="flat")
        style.configure(
            "Panel.TLabel", background="#ffffff", foreground="#1d2939"
        )
        style.configure(
            "Title.TLabel",
            background="#f2f4f7",
            foreground="#1d2939",
            font=("TkDefaultFont", 18, "bold"),
        )
        style.configure(
            "Subtitle.TLabel", background="#f2f4f7", foreground="#667085"
        )
        style.configure(
            "Hero.TLabel",
            background="#ffffff",
            foreground="#b42318",
            font=("TkDefaultFont", 46, "bold"),
        )
        style.configure(
            "HeroCaption.TLabel", background="#ffffff", foreground="#344054"
        )
        style.configure(
            "MetricName.TLabel", background="#ffffff", foreground="#667085"
        )
        style.configure(
            "MetricValue.TLabel",
            background="#ffffff",
            foreground="#1d2939",
            font=("TkDefaultFont", 11, "bold"),
        )
        style.configure(
            "Accent.TButton",
            background="#b42318",
            foreground="#ffffff",
            font=("TkDefaultFont", 11, "bold"),
            padding=(18, 8),
        )
        style.map("Accent.TButton", background=[("active", "#912018")])
        style.configure("TButton", padding=(12, 6))
        style.configure(
            "Field.TLabel", background="#ffffff", foreground="#344054"
        )

    # --- виджеты ---------------------------------------------------------------

    def _build_widgets(self) -> None:
        root = self.root
        pad = {"padx": 20, "pady": 14}

        header = ttk.Frame(root, style="TFrame")
        header.pack(fill="x", **pad)
        ttk.Label(header, text="AccessMiner", style="Title.TLabel").pack(
            anchor="w"
        )
        ttk.Label(
            header,
            text="Учёт прав доступа · роль-майнинг и реинжиниринг доступа",
            style="Subtitle.TLabel",
        ).pack(anchor="w")

        params = ttk.Frame(root, style="Panel.TFrame")
        params.pack(fill="x", padx=20)
        params.columnconfigure(1, weight=1)
        params.columnconfigure(3, weight=1)
        params.columnconfigure(5, weight=1)

        self.seed_var = tk.StringVar(value=str(DEFAULT_SEED))
        self.users_var = tk.StringVar(value=str(DEFAULT_USERS))
        self.data_var = tk.StringVar(value="data")
        self.db_var = tk.StringVar(value="demo.db")
        self.out_var = tk.StringVar(value="reports")

        fields = [
            ("Seed", self.seed_var, 0),
            ("Сотрудников", self.users_var, 1),
            ("Каталог данных", self.data_var, 2),
            ("Файл БД", self.db_var, 3),
            ("Каталог отчётов", self.out_var, 4),
        ]
        for label, var, idx in fields:
            row = idx // 3
            col = (idx % 3) * 2
            ttk.Label(
                params, text=label, style="Field.TLabel"
            ).grid(row=row, column=col, sticky="w", padx=10, pady=6)
            ttk.Entry(params, textvariable=var).grid(
                row=row,
                column=col + 1,
                sticky="ew",
                padx=(0, 10),
                pady=6,
            )

        actions = ttk.Frame(params, style="Panel.TFrame")
        actions.grid(row=2, column=0, columnspan=6, sticky="w", padx=10, pady=10)
        self.run_btn = ttk.Button(
            actions,
            text="▶  Запустить анализ",
            style="Accent.TButton",
            command=self._start,
        )
        self.run_btn.pack(side="left")
        self.status_var = tk.StringVar(value="Готов к запуску.")
        ttk.Label(
            actions, textvariable=self.status_var, style="Subtitle.TLabel"
        ).pack(side="left", padx=14)

        body = ttk.Frame(root, style="TFrame")
        body.pack(fill="both", expand=True, padx=20, pady=(0, 14))
        body.columnconfigure(0, weight=1)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        # Левая колонка — журнал выполнения.
        left = ttk.Frame(body, style="Panel.TFrame")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        ttk.Label(left, text="Журнал", style="Field.TLabel").pack(
            anchor="w", padx=12, pady=(12, 4)
        )
        self.log = scrolledtext.ScrolledText(
            left,
            height=18,
            wrap="word",
            font=("TkFixedFont", 9),
            relief="flat",
            background="#f9fafb",
            foreground="#1d2939",
            state="disabled",
        )
        self.log.pack(fill="both", expand=True, padx=12, pady=(0, 12))

        # Правая колонка — результаты.
        right = ttk.Frame(body, style="Panel.TFrame")
        right.grid(row=0, column=1, sticky="nsew", padx=(8, 0))

        ttk.Label(right, text="Результат", style="Field.TLabel").pack(
            anchor="w", padx=12, pady=(12, 4)
        )

        self.results = ttk.Frame(right, style="Panel.TFrame")
        self.results.pack(fill="both", expand=True, padx=12, pady=(0, 8))

        self.hero_value = ttk.Label(
            self.results, text="—", style="Hero.TLabel"
        )
        self.hero_caption = ttk.Label(
            self.results,
            text="Запустите анализ, чтобы увидеть долю неиспользуемых выдач.",
            style="HeroCaption.TLabel",
            wraplength=380,
            justify="left",
        )

        self.open_btns = ttk.Frame(right, style="Panel.TFrame")
        self.open_btns.pack(fill="x", padx=12, pady=(0, 14))
        self.html_btn = ttk.Button(
            self.open_btns, text="Открыть HTML-отчёт", state="disabled",
            command=lambda: self._open("html"),
        )
        self.html_btn.pack(side="left")
        self.pdf_btn = ttk.Button(
            self.open_btns, text="Открыть PDF", state="disabled",
            command=lambda: self._open("pdf"),
        )
        self.pdf_btn.pack(side="left", padx=8)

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

    # --- завершение --------------------------------------------------------------

    def _on_done(self, payload: tuple[dict[str, Any], dict[str, str]]) -> None:
        analysis, paths = payload
        self.paths = paths
        self._show_results(analysis)
        self._log("Готово.")
        self._log(f"HTML: {paths['html']}")
        self._log(f"PDF:  {paths['pdf']}")
        self.running = False
        self.run_btn.configure(state="normal")
        self.status_var.set("Готово.")
        self.html_btn.configure(state="normal")
        self.pdf_btn.configure(state="normal")

    def _on_error(self, tb: str) -> None:
        self._log("Ошибка:\n" + tb)
        self.running = False
        self.run_btn.configure(state="normal")
        self.status_var.set("Ошибка (см. журнал).")

    def _clear_results(self) -> None:
        for child in self.results.winfo_children():
            child.destroy()
        self.html_btn.configure(state="disabled")
        self.pdf_btn.configure(state="disabled")
        self.paths = None

    # --- вывод результатов --------------------------------------------------------

    def _metric_row(
        self, parent: ttk.Frame, row: int, name: str, value: str
    ) -> None:
        ttk.Label(parent, text=name, style="MetricName.TLabel").grid(
            row=row, column=0, sticky="w", pady=2
        )
        ttk.Label(parent, text=value, style="MetricValue.TLabel").grid(
            row=row, column=1, sticky="e", pady=2
        )

    def _show_results(self, analysis: dict[str, Any]) -> None:
        dead = analysis.get("dead_access") or {}
        rm = (analysis.get("roles_model") or {}).get("metrics") or {}
        campaign = (analysis.get("campaign") or {}).get("summary") or {}

        rate = dead.get("rate")
        self.hero_value = ttk.Label(
            self.results, text=_fmt_pct(rate), style="Hero.TLabel"
        )
        self.hero_value.pack(anchor="w")
        dead_count = dead.get("dead")
        total = dead.get("total")
        caption = (
            f"{_fmt_int(dead_count)} из {_fmt_int(total)} выдач не использовались "
            "ни разу за 12 месяцев."
        )
        ttk.Label(
            self.results,
            text=caption,
            style="HeroCaption.TLabel",
            wraplength=380,
            justify="left",
        ).pack(anchor="w", pady=(6, 10))

        grid = ttk.Frame(self.results, style="Panel.TFrame")
        grid.pack(fill="x")
        grid.columnconfigure(0, weight=1)
        grid.columnconfigure(1, weight=0)

        rows = [
            ("Покрытие модели ролей", _fmt_pct(rm.get("coverage"))),
            ("Найдено ролей", _fmt_int(rm.get("role_count"))),
            ("Исключений вне ролей", _fmt_int(rm.get("exception_count"))),
            ("MDL score", _fmt_int(rm.get("mdl_score"))),
            ("К отзыву (dead access)", _fmt_int(campaign.get("to_revoke"))),
            ("Подтвердить у владельца", _fmt_int(campaign.get("to_confirm"))),
            ("SoD-конфликтов", _fmt_int(campaign.get("sod_conflicts"))),
        ]
        for i, (name, value) in enumerate(rows):
            self._metric_row(grid, i, name, value)

    # --- открытие отчёта -----------------------------------------------------------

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
