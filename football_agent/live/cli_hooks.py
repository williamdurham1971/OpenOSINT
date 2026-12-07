"""CLI commands for real-match replay (StatsBomb open data).

Integration: in cli.py, ``from .live.cli_hooks import register; register(sub)``.

* ``live-real list [--competition 43 --season 106]`` — open-data competitions / matches
* ``live-real play <match_id> [--focus TEAM] [--html out.html]`` — replay through the analyzer
* ``live-eval [--limit N] [--comp 43:106 ...]`` — back-test → reports/live_eval.{md,json}
"""

from __future__ import annotations

from pathlib import Path

from . import statsbomb as sb


def cmd_live_real(args) -> int:
    if args.action == "list":
        if args.competition is None:
            for c in sb.competitions():
                print(f"{c['competition_id']:>5} {c['season_id']:>4}  {c['competition_gender']:6} "
                      f"{c['competition_name']} {c['season_name']}")
            return 0
        if args.season is None:
            print("--season is required with --competition")
            return 2
        for m in sb.matches(args.competition, args.season):
            print(f"{m['match_id']}  {m['match_date']}  {m['home_team']['home_team_name']} "
                  f"{m['home_score']}-{m['away_score']} {m['away_team']['away_team_name']}")
        return 0
    if args.match_id is None:
        print("match_id is required for play")
        return 2
    if args.html:
        out = sb.build_dashboard_from_statsbomb(args.match_id, Path(args.html), focus=args.focus)
        print(f"coach panel (real match replay) written to {out}")
        return 0
    match = sb.load_match(args.match_id, meta=sb.find_match_meta(args.match_id))
    tl = sb.build_timeline_from_statsbomb(match, focus=args.focus)
    print(f"{match['home']} vs {match['away']} — focus {tl['focus']} (StatsBomb {args.match_id})")
    for f in tl["frames"]:
        for ins in f["insights"]:
            if ins["severity"] == "info" and not args.all:
                continue
            subs = ", ".join(f"{s['player']} ({s['position']})" for s in ins.get("subs", [])[:2])
            print(f"  {f['minute']:5.0f}' [{ins['severity']:5}] {ins['title']}"
                  + (f"  → {subs}" if subs else ""))
    print(f"final score: {tl['frames'][-1]['score']}")
    print(sb.ATTRIBUTION)
    return 0


def cmd_live_eval(args) -> int:
    from .evaluate import DEFAULT_COMPETITIONS, run

    comps = DEFAULT_COMPETITIONS
    if args.comp:
        comps = [tuple(int(x) for x in c.split(":")) for c in args.comp]
    rep = run(limit=args.limit, comps=comps, write=not args.no_write, verbose=True)
    print(f"{rep['matches']} matches, {rep['team_minute_samples']} team-minutes")
    for key, r in rep["insights"].items():
        print(f"  {key:18} n={r['evaluable']:<4} precision={r['precision']} base={r['base_rate']} lift={r['lift']}")
    if not args.no_write:
        print("written: football_agent/reports/live_eval.md, live_eval.json")
    return 0


def register(subparsers) -> None:
    s = subparsers.add_parser("live-real", help="replay a real StatsBomb open-data match through the coach panel")
    s.add_argument("action", choices=["list", "play"])
    s.add_argument("match_id", nargs="?", type=int)
    s.add_argument("--competition", type=int)
    s.add_argument("--season", type=int)
    s.add_argument("--focus", help="team slug to coach (default: home)")
    s.add_argument("--html", help="write the coach panel HTML here instead of printing")
    s.add_argument("--all", action="store_true", help="also print info-level insights")
    s.set_defaults(fn=cmd_live_real)
    s = subparsers.add_parser("live-eval", help="back-test live insights on real matches (StatsBomb)")
    s.add_argument("--limit", type=int, help="max matches (default: all in the chosen competitions)")
    s.add_argument("--comp", action="append", help="competition_id:season_id (repeatable)")
    s.add_argument("--no-write", action="store_true")
    s.set_defaults(fn=cmd_live_eval)
