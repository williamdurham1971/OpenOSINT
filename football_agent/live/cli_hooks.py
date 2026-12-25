"""CLI commands for real-match replay (StatsBomb open data).

Integration: in cli.py, ``from .live.cli_hooks import register; register(sub)``.

* ``live-real list [--competition 43 --season 106]`` — open-data competitions / matches
* ``live-real play <match_id> [--focus TEAM] [--html out.html]`` — replay through the analyzer
* ``live-eval [--limit N] [--comp 43:106 ...]`` — back-test → reports/live_eval.{md,json}
"""

from __future__ import annotations

import json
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


def _line(r) -> str:
    h, a, fc = r["home"], r["away"], r["forecast"]
    clock = f"{r['minute']:.0f}" + (f"+{r['extra']:.0f}" if r["extra"] else "") + "'"
    head = f"{clock:>6} {r['status']:3} {h['name']} {h['goals']}-{a['goals']} {a['name']}"
    if not fc:
        return head + f"  ({r['why_no_forecast']})"
    p, n = fc["result"], fc["goal_next"]
    out = [head + f"  | 1 %{p['home'] * 100:.0f}  X %{p['draw'] * 100:.0f}  2 %{p['away'] * 100:.0f}"
           f"  | 10 dk içinde gol %{n['any'] * 100:.0f} (ev %{n['home'] * 100:.0f}, dep %{n['away'] * 100:.0f})"]
    for t in (h, a):
        out += [f"         {t['name']}: {x['title']}. {x['text']}" for x in t["facts"]]
        for o in t["off"][:2]:
            on = ", ".join(c["name"] for c in o["in"][:2]) or "uygun yedek yok"
            out.append(f"         {t['name']}: {o['name']} ({', '.join(o['why'])}; benzer durumda çıkma oranı %{o['p'] * 100:.0f}) → {on}")
    return "\n".join(out)


def cmd_live_now(args) -> int:
    from ..providers.base import ProviderError
    from .watch import LiveWatch

    if args.action == "panel":
        from .now_panel import build_replay

        out = build_replay(args.match or DEMO_MATCHES, Path(args.out))
        print(f"wrote {out} ({out.stat().st_size // 1024} KB)\n{sb.ATTRIBUTION}")
        return 0
    if args.action == "replay":
        from .now_replay import frames, load

        for i, r in enumerate(frames(load((args.match or DEMO_MATCHES)[0]))):
            if i % args.every == 0 or r["status"] in ("HT", "FT"):
                print(_line(r))
        print(sb.ATTRIBUTION)
        return 0
    try:
        from ..loader import load_clubs

        w = LiveWatch(budget=args.budget, clubs=load_clubs())
        if args.action == "list":
            for f in w.fixtures():
                print(f"{f['fixture']:>9}  {f['minute'] or 0:>3}'  {f['home']} {f['score'][0]}-{f['score'][1]} {f['away']}  ({f['country']}, {f['league']})")
        elif args.fixture is None:
            print("--fixture is required (see: live-now list)")
            return 2
        else:
            print("stopped:", w.run(args.fixture, lambda r: print(_line(r), flush=True)))
        print(f"requests used: {w.spent}, left today: {w.client.daily_remaining}")
    except ProviderError as exc:
        print(f"stopped, not retrying: {exc}")
        return 1
    return 0


def cmd_goal_fit(args) -> int:
    from .goal_fit import run

    r = run(write=not args.no_write)
    for k in ("leave_one_league_out", "tournaments_2018_2024"):
        print(k, r[k]["matches"], "matches")
        for v, m in r[k]["models"].items():
            print(f"  {v:6} next goal {m['next_any']} (AUC {m['auc_next_any']})  team {m['next_team']}  result {m['result']}")
    return 0


def cmd_advice_check(args) -> int:
    from .advice_check import run

    print(json.dumps(run(write=not args.no_write), ensure_ascii=False, indent=1))
    return 0


def cmd_live_facts(args) -> int:
    from .facts import run

    print(json.dumps(run(write=not args.no_write), ensure_ascii=False, indent=1))
    return 0


# World Cup 2022 final, Euro 2024 final, Euro 2024 Austria-Türkiye. The goal model was fitted on league matches only;
# the average team, the added time and the substitution model do include these three
DEMO_MATCHES = [3869685, 3943043, 3941022]


def register(subparsers) -> None:
    s = subparsers.add_parser("live-now", help="live goal forecast and substitution candidates")
    s.add_argument("action", choices=["list", "watch", "replay", "panel"],
                   help="list/watch: API-Football (needs a key); replay/panel: recorded StatsBomb matches")
    s.add_argument("--fixture", type=int, help="API-Football fixture id (watch)")
    s.add_argument("--budget", type=int, default=80, help="most requests this run may use")
    s.add_argument("--match", type=int, action="append", help="StatsBomb match id (replay, panel; repeatable)")
    s.add_argument("--every", type=int, default=5, help="replay: print every N minutes")
    s.add_argument("--out", default="football_agent/reports/live_match.html")
    s.set_defaults(fn=cmd_live_now)
    s = subparsers.add_parser("advice-check", help="how often real coaches did what the advice says (115 matches)")
    s.add_argument("--no-write", action="store_true")
    s.set_defaults(fn=cmd_advice_check)
    s = subparsers.add_parser("goal-fit", help="refit and test the goal model (run with: uv run --with numpy)")
    s.add_argument("--no-write", action="store_true")
    s.set_defaults(fn=cmd_goal_fit)
    s = subparsers.add_parser("live-facts", help="recount what happened in the same situations, refit the player models (uv run --with numpy)")
    s.add_argument("--no-write", action="store_true")
    s.set_defaults(fn=cmd_live_facts)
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
