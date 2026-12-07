"""CLI commands: ``quality`` (freshness/completeness report) and ``conflicts``.

Integration: in cli.py, ``from .quality.cli_hooks import register; register(sub)``.
Handlers follow the cli.py convention ``set_defaults(fn=...)`` and return an int.
"""

from __future__ import annotations

import json
from datetime import date

from . import conflicts as cf
from .staleness import report


def cmd_quality(args) -> int:
    today = date.fromisoformat(args.today) if args.today else date.today()
    rep = report(today, include_rows=args.rows)
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0
    print(f"Data quality as of {rep['today']} (fresh <{rep['thresholds_days']['fresh_lt']}d, "
          f"stale >{rep['thresholds_days']['stale_gt']}d)")
    for kind in ("players", "clubs"):
        s = rep[kind]
        print(f"  {kind:8} n={s['count']:<5} freshness={s['freshness']} confidence={s['confidence']} "
              f"completeness={s['mean_completeness_pct']}% median_age={s['median_age_days']}d")
    openc = cf.list_conflicts("open")
    print(f"  open conflicts: {len(openc)} (see `conflicts list`)")
    return 0


def cmd_conflicts(args) -> int:
    if args.action == "list":
        items = cf.list_conflicts(args.status)
        if args.json:
            print(json.dumps(items, ensure_ascii=False, indent=2))
        for c in items if not args.json else []:
            print(f"[{c['status']:7}] {c['id']}: file says {c['player_file_says']!r}; "
                  f"{c['club_id']} dossier: {c['dossier_says']}")
        return 0
    if args.action == "detect":
        reg = cf.sync(write=args.write)
        print(f"{len(reg['conflicts'])} conflicts in registry" + ("" if args.write else " (dry run)"))
        return 0
    if args.action == "resolve":
        try:
            c = cf.resolve(args.id, by=args.by, reason=args.reason, status=args.status_to,
                           evidence=args.evidence or [])
        except KeyError:
            print(f"unknown conflict id: {args.id}")
            return 1
        except cf.ConflictError as exc:
            print(str(exc))
            return 2
        print(f"{c['id']} -> {c['status']} by {c['resolution']['by']} at {c['resolved_at']}")
        print("Note: player/club files were NOT changed; make the sourced data edit separately.")
        return 0
    return 2


def register(subparsers) -> None:
    s = subparsers.add_parser("quality", help="data freshness / completeness / confidence report")
    s.add_argument("--today", help="reference date YYYY-MM-DD (default: today)")
    s.add_argument("--json", action="store_true")
    s.add_argument("--rows", action="store_true", help="include per-record rows (with --json)")
    s.set_defaults(fn=cmd_quality)

    s = subparsers.add_parser("conflicts", help="player-pool vs club-dossier conflict queue")
    s.add_argument("action", choices=["list", "detect", "resolve"])
    s.add_argument("id", nargs="?", help="conflict id (for resolve)")
    s.add_argument("--status", choices=list(cf.STATUSES), help="filter for list")
    s.add_argument("--json", action="store_true")
    s.add_argument("--write", action="store_true", help="detect: persist new conflicts")
    s.add_argument("--by", help="resolve: who")
    s.add_argument("--reason", help="resolve: why")
    s.add_argument("--as", dest="status_to", default="resolved", choices=["resolved", "loan_ok"])
    s.add_argument("--evidence", action="append", help="resolve: source URL (repeatable)")
    s.set_defaults(fn=cmd_conflicts)
