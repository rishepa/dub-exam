"""CLI: демо, анализ готовых данных и GUI.

  python -m accessminer demo      # generate -> ingest -> analyze -> report
  python -m accessminer analyze   # ingest -> analyze -> report (готовые CSV/JSON)
  python -m accessminer generate  # только синтетический датасет
  python -m accessminer gui       # графический интерфейс
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sqlite3
import sys
from collections.abc import Callable
from typing import Any

from . import PRODUCT_NAME, __version__, analytics, miner, report, review
from .db import connect, json_path_for
from .generator import SCENARIOS, dataset_hash, generate
from .ingest import ingest, quality_report
from .model import CSV_FILES

DEFAULT_SEED = 20261204
DEFAULT_USERS = 2500
DEFAULT_MIN_SUPPORT = 15
DEFAULT_MIN_ROLE_SIZE = 2
DEFAULT_MIN_USERS = 10


def collect_analysis(
    db_path: str,
    *,
    generation: dict[str, Any] | None = None,
    data_dir: str | None = None,
    cost_per_entitlement: float = 0.0,
    progress: Callable[[str], None] | None = None,
    min_support: int = DEFAULT_MIN_SUPPORT,
    min_role_size: int = DEFAULT_MIN_ROLE_SIZE,
    min_users: int = DEFAULT_MIN_USERS,
) -> dict[str, Any]:
    """Собрать все разделы анализа из готовой SQLite-базы."""
    notify = progress or (lambda _message: None)

    notify("Аналитика: неиспользуемые права, группы, SoD, динамика…")
    conn = connect(db_path)
    try:
        quality = quality_report(conn)
    finally:
        conn.close()

    analysis: dict[str, Any] = {
        "summary": analytics.summary_numbers(db_path),
        "dead_access": analytics.dead_access_rate(db_path),
        "usage_gap": analytics.usage_gap_report(db_path),
        "usage_trends": analytics.usage_trends(db_path),
        "monthly_activity": analytics.monthly_activity(db_path),
        "dead_by_department": analytics.dead_access_by_department(db_path),
        "departments": analytics.department_profiles(db_path),
        "peers": analytics.peer_group_deviations(db_path),
        "sod": analytics.sod_violations(db_path),
        "sod_candidates": analytics.sod_candidates(db_path),
        "quality": quality,
        "account_hygiene": analytics.account_hygiene(db_path),
        "exception_hygiene": analytics.exception_hygiene(db_path),
        "legacy_roles": analytics.legacy_roles_report(db_path),
        "risk_top": analytics.risk_ranking(db_path),
        "what_if": analytics.what_if_revoke_dead(db_path),
    }

    notify("Поиск ролей (Apriori и MDL)…")
    roles_model = miner.mine_roles(
        db_path,
        min_support=min_support,
        min_role_size=min_role_size,
        min_users=min_users,
    )

    notify("Кампания подтверждения доступов…")
    analysis["roles_model"] = roles_model
    analysis["campaign"] = review.build_campaign(db_path, roles_model)

    if cost_per_entitlement > 0:
        analysis["savings"] = analytics.savings_estimate(db_path, cost_per_entitlement)
    if generation is not None:
        analysis["generation"] = generation
    if data_dir is not None:
        analysis["dataset_hash"] = dataset_hash(data_dir)
    return analysis


def _write_report(analysis: dict[str, Any], out_dir: str, db_path: str) -> dict[str, Any]:
    os.makedirs(out_dir, exist_ok=True)
    paths = report.write_report(out_dir, analysis, db_path)
    return {"analysis": analysis, "paths": paths}


def run_demo(
    data_dir: str,
    db_path: str,
    out_dir: str,
    seed: int,
    num_users: int,
    *,
    scenario: str = "demo",
    cost_per_entitlement: float = 0.0,
    min_support: int = DEFAULT_MIN_SUPPORT,
    min_role_size: int = DEFAULT_MIN_ROLE_SIZE,
    min_users: int = DEFAULT_MIN_USERS,
) -> dict[str, Any]:
    os.makedirs(data_dir, exist_ok=True)
    gen = generate(data_dir, seed=seed, num_users=num_users, scenario=scenario)
    ingest(data_dir, db_path)
    analysis = collect_analysis(
        db_path,
        generation=gen,
        data_dir=data_dir,
        cost_per_entitlement=cost_per_entitlement,
        min_support=min_support,
        min_role_size=min_role_size,
        min_users=min_users,
    )
    return _write_report(analysis, out_dir, db_path)


def run_analyze(
    data_dir: str,
    db_path: str,
    out_dir: str,
    *,
    cost_per_entitlement: float = 0.0,
    column_map: dict[str, dict[str, str]] | None = None,
    input_format: str = "auto",
    min_support: int = DEFAULT_MIN_SUPPORT,
    min_role_size: int = DEFAULT_MIN_ROLE_SIZE,
    min_users: int = DEFAULT_MIN_USERS,
) -> dict[str, Any]:
    """Анализ уже готовых данных (CSV или JSON): без генерации синтетики."""
    if not os.path.isdir(data_dir):
        raise FileNotFoundError(f"каталог с данными не найден: {data_dir}")
    if not has_input_files(data_dir, input_format):
        raise FileNotFoundError(
            f"в каталоге {data_dir} нет файлов аналитической системы "
            f"(формат: {input_format})"
        )
    ingest(
        data_dir,
        db_path,
        column_map=column_map,
        input_format=input_format,
    )
    analysis = collect_analysis(
        db_path,
        data_dir=data_dir,
        cost_per_entitlement=cost_per_entitlement,
        min_support=min_support,
        min_role_size=min_role_size,
        min_users=min_users,
    )
    return _write_report(analysis, out_dir, db_path)


def has_input_files(data_dir: str, input_format: str) -> bool:
    """Есть ли в каталоге хотя бы один файл аналитической системы нужного формата."""
    for filename in CSV_FILES.values():
        if input_format in ("auto", "csv"):
            if os.path.exists(os.path.join(data_dir, filename)):
                return True
        if input_format in ("auto", "json"):
            if os.path.exists(os.path.join(data_dir, json_path_for(filename))):
                return True
    return False


def load_mapping(path: str) -> dict[str, dict[str, str]]:
    """Прочитать маппинг колонок: {таблица: {наша колонка: колонка в файле}}."""
    with open(path, encoding="utf-8-sig") as fh:
        payload = json.load(fh)
    if not isinstance(payload, dict):
        raise ValueError(
            "mapping: ожидался объект {таблица: {наша колонка: колонка в файле}}"
        )
    result: dict[str, dict[str, str]] = {}
    for table, mapping in payload.items():
        if not isinstance(mapping, dict):
            raise ValueError(f"mapping: для таблицы {table} ожидался объект")
        result[str(table)] = {str(key): str(value) for key, value in mapping.items()}
    return result


def _json_view(analysis: dict[str, Any]) -> dict[str, Any]:
    """Компактная машиночитаемая сводка (без тяжёлых списков)."""
    roles = analysis.get("roles_model") or {}
    campaign = analysis.get("campaign") or {}
    trends = analysis.get("usage_trends") or {}
    view: dict[str, Any] = {
        "summary": analysis.get("summary"),
        "dead_access": analysis.get("dead_access"),
        "roles_model": roles.get("metrics"),
        "role_hierarchy": roles.get("hierarchy"),
        "campaign": campaign.get("summary"),
        "account_hygiene": analysis.get("account_hygiene"),
        "exception_hygiene": analysis.get("exception_hygiene"),
        "legacy_roles": analysis.get("legacy_roles"),
        "usage_trends": trends.get("counts"),
        "what_if": analysis.get("what_if"),
        "sod_candidates": len(analysis.get("sod_candidates") or []),
    }
    if analysis.get("savings"):
        view["savings"] = analysis["savings"]
    if analysis.get("dataset_hash"):
        view["dataset_hash"] = analysis["dataset_hash"]
    return view


def _add_report_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--db", default="demo.db")
    parser.add_argument("--out-dir", default="reports")
    parser.add_argument("--json", action="store_true", help="Печать сводки в JSON")
    parser.add_argument(
        "--cost-per-entitlement",
        type=float,
        default=0.0,
        metavar="RUB",
        help="Годовая стоимость одной выдачи для оценки потенциальной экономии",
    )
    _add_mining_options(parser)


def _add_mining_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--min-support",
        type=int,
        default=DEFAULT_MIN_SUPPORT,
        help="Минимальная поддержка набора прав (число пользователей)",
    )
    parser.add_argument(
        "--min-role-size",
        type=int,
        default=DEFAULT_MIN_ROLE_SIZE,
        help="Минимальный размер роли (число прав)",
    )
    parser.add_argument(
        "--min-users",
        type=int,
        default=DEFAULT_MIN_USERS,
        help="Минимальное число пользователей роли",
    )


def _safe_console() -> None:
    """Не падать, если консоль не умеет кодировать русский текст (cp1252 и т.п.)."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(errors="replace")
        except (ValueError, OSError):
            pass


def main(argv: list[str] | None = None) -> int:
    _safe_console()
    parser = argparse.ArgumentParser(
        prog="accessminer", description=PRODUCT_NAME
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    sub = parser.add_subparsers(dest="cmd")

    p_demo = sub.add_parser(
        "demo", help="Полный прогон: генерация, загрузка, аналитика, отчёт"
    )
    _add_report_options(p_demo)
    p_demo.add_argument("--seed", type=int, default=DEFAULT_SEED)
    p_demo.add_argument(
        "--scenario",
        choices=tuple(SCENARIOS),
        default="demo",
        help="Набор данных: demo, clean, dead, sod",
    )
    p_demo.add_argument(
        "--users",
        type=int,
        default=None,
        help="Число сотрудников (по умолчанию из сценария)",
    )

    p_gen = sub.add_parser("generate", help="Только генерация датасета")
    p_gen.add_argument("--data-dir", default="data")
    p_gen.add_argument("--seed", type=int, default=DEFAULT_SEED)
    p_gen.add_argument(
        "--scenario",
        choices=tuple(SCENARIOS),
        default="demo",
        help="Набор данных: demo, clean, dead, sod",
    )
    p_gen.add_argument(
        "--users",
        type=int,
        default=None,
        help="Число сотрудников (по умолчанию из сценария)",
    )

    p_an = sub.add_parser(
        "analyze", help="Анализ готовых CSV/JSON (без генерации синтетики)"
    )
    _add_report_options(p_an)
    p_an.add_argument(
        "--mapping",
        metavar="FILE",
        help="JSON-маппинг колонок: {таблица: {наша колонка: колонка в файле}}",
    )
    p_an.add_argument(
        "--input-format",
        choices=("auto", "csv", "json"),
        default="auto",
        help="Формат входных файлов (auto: CSV приоритетнее JSON)",
    )

    sub.add_parser("gui", help="Графический интерфейс (tkinter)")

    args = parser.parse_args(argv)

    if args.cmd is None:
        parser.print_help()
        return 2

    cost = getattr(args, "cost_per_entitlement", 0.0)
    if not math.isfinite(cost):
        print(
            "accessminer: --cost-per-entitlement должен быть конечным числом",
            file=sys.stderr,
        )
        return 2
    if cost < 0:
        print(
            "accessminer: --cost-per-entitlement не может быть отрицательным",
            file=sys.stderr,
        )
        return 2
    if getattr(args, "min_support", 1) < 1:
        print("accessminer: --min-support должен быть >= 1", file=sys.stderr)
        return 2
    if getattr(args, "min_role_size", 1) < 1:
        print("accessminer: --min-role-size должен быть >= 1", file=sys.stderr)
        return 2
    if getattr(args, "min_users", 0) < 0:
        print("accessminer: --min-users не может быть отрицательным", file=sys.stderr)
        return 2

    try:
        if args.cmd == "generate":
            scenario = args.scenario
            num_users = (
                args.users
                if args.users is not None
                else int(SCENARIOS[scenario]["users"])
            )
            gen = generate(
                args.data_dir,
                seed=args.seed,
                num_users=num_users,
                scenario=scenario,
            )
            print(json.dumps(gen, ensure_ascii=False, indent=2))
            return 0

        if args.cmd == "gui":
            from .gui import main as gui_main

            return gui_main()

        if args.cmd == "demo":
            scenario = args.scenario
            num_users = (
                args.users
                if args.users is not None
                else int(SCENARIOS[scenario]["users"])
            )
            result = run_demo(
                args.data_dir,
                args.db,
                args.out_dir,
                args.seed,
                num_users,
                scenario=scenario,
                cost_per_entitlement=args.cost_per_entitlement,
                min_support=args.min_support,
                min_role_size=args.min_role_size,
                min_users=args.min_users,
            )
        else:
            column_map = load_mapping(args.mapping) if args.mapping else None
            result = run_analyze(
                args.data_dir,
                args.db,
                args.out_dir,
                cost_per_entitlement=args.cost_per_entitlement,
                column_map=column_map,
                input_format=args.input_format,
                min_support=args.min_support,
                min_role_size=args.min_role_size,
                min_users=args.min_users,
            )
    except (ValueError, OSError, sqlite3.IntegrityError) as exc:
        print(f"accessminer: ошибка: {exc}", file=sys.stderr)
        return 1

    analysis = result["analysis"]
    if args.json:
        print(json.dumps(_json_view(analysis), ensure_ascii=False, indent=2))
    else:
        print(
            json.dumps(
                {"summary": analysis.get("summary"), "paths": result["paths"]},
                ensure_ascii=False,
                indent=2,
            )
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
