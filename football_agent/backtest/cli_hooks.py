"""CLI hook: ``football_agent backtest [--data DIR] [--out DIR] [--json]``.

Register with ``backtest.cli_hooks.register(subparsers)`` in cli.py."""

from __future__ import annotations

import json
from pathlib import Path

from . import run


def cmd_backtest(args) -> int:
    data = Path(args.data) if getattr(args, "data", None) else run.DATA_DIR
    out = Path(args.out) if getattr(args, "out", None) else run.REPORT_DIR
    res = run.main(data, out)
    if getattr(args, "json", False):
        print(json.dumps({k: v for k, v in res.items() if k != "rows"}, indent=2,
                         ensure_ascii=False))
        return 0
    m = res["metrics"]
    sp, au = m["spearman_total_vs_minutes_share"], m["auc_season1_success"]
    print(f"records {res['n_records']} scored {res['n_scored']} "
          f"labelled(success) {au['n']} minutes {sp['n']}")
    print(f"Spearman(total, minutes share) = {sp['spearman']} CI {sp['ci95']}")
    print(f"AUC season1_success = {au['auc']} CI {au['ci95']}")
    print(f"reports written to {out}/backtest.md and backtest.json")
    return 0


def register(subparsers) -> None:
    s = subparsers.add_parser("backtest", help="backtest the MatchEngine on historical transfers")
    s.add_argument("--data", help="directory of transfer JSON records")
    s.add_argument("--out", help="output directory for backtest.md/json")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_backtest)
