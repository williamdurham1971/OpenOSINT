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


# ---- data providers (API-Football) --------------------------------------------------------
def _data_dir():
    from pathlib import Path
    return Path(__file__).resolve().parent.parent / "data"


def _load_rec(kind: str, rid: str) -> dict:
    return json.loads((_data_dir() / kind / f"{rid}.json").read_text(encoding="utf-8"))


def _api_provider():
    from ..providers.api_football import APIFootballProvider
    return APIFootballProvider()


def cmd_provider_status(args) -> int:
    import os

    from ..providers.base import ProviderError
    print("statsbomb_open: available (public, no key)")
    from ..providers.transfermarkt_open import SNAPSHOT, cache_dir
    have = any((cache_dir() / f).exists() for f in ("index.sqlite3", "appearances.csv.gz"))
    print(f"transfermarkt_open: {'downloaded' if have else 'not downloaded (run tm-download)'}; "
          f"frozen snapshot {SNAPSHOT}, no 2026/27 squads")
    from ..providers.opta import OptaProvider
    from ..providers.statsbomb_api import StatsbombApiProvider
    from ..providers.wyscout import WyscoutProvider
    for cls in (StatsbombApiProvider, OptaProvider, WyscoutProvider):
        name, envs = cls.name, cls.env_vars
        print(f"{name}: {'env set' if all(os.environ.get(e) for e in envs) else 'not configured'}")
    try:
        prov = _api_provider()
    except ProviderError as exc:
        print(f"api_football: {exc}")
        return 0
    via = "via proxy" if not os.environ.get("API_FOOTBALL_KEY") else "key in env"
    try:
        st = prov.status()
        print(f"api_football: configured ({via}); plan={st['plan']} used_today={st['requests_today']} "
              f"limit_day={st['limit_day']} remaining={st['remaining_today']}")
    except ProviderError as exc:
        print(f"api_football: configured ({via}) but /status failed: {exc}")
        return 1
    return 0


def _print_link(res: dict) -> int:
    if res["status"] == "linked":
        print(f"linked -> api id {res['api_id']} ({res['confidence']}; {res['how']})")
        return 0
    print(f"{res['status']}: not auto-accepted. Candidates (pin with --accept API_ID):")
    for c in res.get("candidates", []):
        print("  " + json.dumps(c, ensure_ascii=False))
    return 3


def cmd_provider_link(args) -> int:
    from ..providers.api_football import load_id_map
    from ..providers.base import ProviderError
    try:
        prov = _api_provider()
        if args.club:
            return _print_link(prov.link_club(_load_rec("clubs", args.club), accept=args.accept))
        player = _load_rec("players", args.player)
        if args.accept is not None:
            return _print_link(prov.link_player(player, args.season, accept=args.accept))
        team = None
        for path in (_data_dir() / "clubs").glob("*.json"):
            club = json.loads(path.read_text(encoding="utf-8"))
            if player.get("current_club") in (club.get("name"), club.get("short_name")):
                entry = load_id_map(prov.id_map_path)["clubs"].get(club["club_id"])
                team = entry and entry["api_id"]
        league = None
        if not team and player.get("current_club_league"):
            lg = prov.league_id(player["current_club_league"])
            if lg["status"] != "linked":
                print("league not resolvable automatically; link the club first (provider-link --club)")
                return _print_link(lg)
            league = lg["api_id"]
        return _print_link(prov.link_player(player, args.season, team_api_id=team, league_api_id=league))
    except ProviderError as exc:
        print(str(exc))
        return 2


def _refresh_player(prov, pid: str, season: str, apply: bool) -> dict:
    from ..providers.refresh import propose_update
    return propose_update(pid, prov, season, apply=apply)


def cmd_refresh(args) -> int:
    from ..providers.api_football import QuotaExhausted, load_id_map, squad_diff
    from ..providers.base import ProviderError
    try:
        prov = _api_provider()
        if args.club:
            club = _load_rec("clubs", args.club)
            diff = squad_diff(club.get("squad") or [], prov.fetch_squad(args.club, args.season))
            print(json.dumps({"club_id": args.club, "squad_diff": diff, "applied": False,
                              "note": "squad changes are review-only; edit the dossier with sources"},
                             ensure_ascii=False, indent=2))
            return 0
        if args.player:
            print(json.dumps(_refresh_player(prov, args.player, args.season, args.apply), ensure_ascii=False, indent=2))
            return 0
        if args.stale:
            linked = load_id_map(prov.id_map_path)["players"]
            recs = sorted(((_load_rec("players", pid).get("as_of") or "", pid) for pid in linked
                           if (_data_dir() / "players" / f"{pid}.json").exists()))
            for _, pid in recs[: args.limit]:
                try:
                    d = _refresh_player(prov, pid, args.season, args.apply)
                except QuotaExhausted as exc:
                    print(f"stopping: {exc}")
                    return 4
                print(f"{pid}: {len(d['changes'])} change(s){' applied' if d['applied'] else ' (dry run)'}")
            return 0
        print("give --player, --club or --stale")
        return 2
    except ProviderError as exc:
        print(str(exc))
        return 2


def cmd_tm_download(args) -> int:
    from ..providers.transfermarkt_open import SNAPSHOT, cache_dir, download
    for path in download():
        print(path)
    print(f"snapshot {SNAPSHOT}; cache: {cache_dir()} (never commit these files)")
    return 0


def cmd_tm_import(args) -> int:
    from ..providers.base import ProviderError
    from ..providers.transfermarkt_import import run
    from ..providers.transfermarkt_open import TransfermarktOpenProvider
    try:
        res = run(args.kind, TransfermarktOpenProvider(), apply=args.apply)
    except ProviderError as exc:
        print(str(exc))
        return 2
    if args.report:
        from pathlib import Path
        Path(args.report).write_text(json.dumps(res, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in res.items() if k != "rows"}, ensure_ascii=False, indent=2))
    return 0


def register(subparsers) -> None:
    s = subparsers.add_parser("tm-download", help="download the open transfermarkt-datasets snapshot (~190 MB)")
    s.set_defaults(fn=cmd_tm_download)

    s = subparsers.add_parser("tm-import", help="fill gaps from the transfermarkt-datasets snapshot")
    s.add_argument("kind", choices=["players", "backtest"])
    s.add_argument("--apply", action="store_true", help="write changes (default: dry run)")
    s.add_argument("--report", help="write the per-record result to this JSON file")
    s.set_defaults(fn=cmd_tm_import)

    s = subparsers.add_parser("provider-status", help="which data providers are configured (+ API-Football quota)")
    s.set_defaults(fn=cmd_provider_status)

    s = subparsers.add_parser("provider-link", help="find/store API-Football ids for a player or club")
    g = s.add_mutually_exclusive_group(required=True)
    g.add_argument("--player")
    g.add_argument("--club")
    s.add_argument("--season", default="2026/27")
    s.add_argument("--accept", type=int, help="pin this API id")
    s.set_defaults(fn=cmd_provider_link)

    s = subparsers.add_parser("refresh", help="propose (or --apply) a sourced refresh from API-Football")
    g = s.add_mutually_exclusive_group(required=True)
    g.add_argument("--player")
    g.add_argument("--club")
    g.add_argument("--stale", action="store_true")
    s.add_argument("--season", default="2025/26",
                   help="must be 2025/26 for --apply (player files only have stats_2025_26)")
    s.add_argument("--limit", type=int, default=5)
    s.add_argument("--apply", action="store_true", help="write changes (default: dry run)")
    s.set_defaults(fn=cmd_refresh)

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
