"""CLI: одна команда запускает всю цепочку демо.

  python -m accessminer demo   # generate -> ingest -> analyze -> report

Без аргументов использует каталоги по умолчанию: data/, demo.db, reports/.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from . import analytics, miner, report, review
from .db import connect
from .generator import dataset_hash, generate
from .ingest import ingest, quality_report

DEFAULT_SEED = 20261204
DEFAULT_USERS = 2500


def run_demo(data_dir: str, db_path: str, out_dir: str, seed: int, num_users: int) -> dict:
    os.makedirs(data_dir, exist_ok=True)
    os.makedirs(out_dir, exist_ok=True)

    gen = generate(data_dir, seed=seed, num_users=num_users)
    ing = ingest(data_dir, db_path)

    conn = connect(db_path)
    try:
        quality = quality_report(conn)
    finally:
        conn.close()

    roles_model = miner.mine_roles(db_path)

    analysis = {
        "summary": analytics.summary_numbers(db_path),
        "dead_access": analytics.dead_access_rate(db_path),
        "usage_gap": analytics.usage_gap_report(db_path),
        "peers": analytics.peer_group_deviations(db_path),
        "sod": analytics.sod_violations(db_path),
        "quality": quality,
        "roles_model": roles_model,
        "campaign": review.build_campaign(db_path, roles_model),
        "generation": gen,
        "dataset_hash": dataset_hash(data_dir),
    }
    paths = report.write_report(out_dir, analysis, db_path)
    return {"analysis": analysis, "paths": paths}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="accessminer", description="AccessMiner — система учёта прав")
    sub = parser.add_subparsers(dest="cmd")

    p_demo = sub.add_parser("demo", help="Полный прогон: generate -> ingest -> analyze -> report")
    p_demo.add_argument("--data-dir", default="data")
    p_demo.add_argument("--db", default="demo.db")
    p_demo.add_argument("--out-dir", default="reports")
    p_demo.add_argument("--seed", type=int, default=DEFAULT_SEED)
    p_demo.add_argument("--users", type=int, default=DEFAULT_USERS)

    p_gen = sub.add_parser("generate", help="Только генерация датасета")
    p_gen.add_argument("--data-dir", default="data")
    p_gen.add_argument("--seed", type=int, default=DEFAULT_SEED)
    p_gen.add_argument("--users", type=int, default=DEFAULT_USERS)

    sub.add_parser("gui", help="Графический интерфейс (tkinter)")

    args = parser.parse_args(argv)

    if args.cmd == "generate":
        gen = generate(args.data_dir, seed=args.seed, num_users=args.users)
        print(json.dumps(gen, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "gui":
        from .gui import main as gui_main

        return gui_main()

    result = run_demo(args.data_dir, args.db, args.out_dir, DEFAULT_SEED, DEFAULT_USERS)
    print(json.dumps({"summary": result["analysis"]["summary"], "paths": result["paths"]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
