"""Compact per-match timelines from StatsBomb open data, for the in-play goal model.

Only the quantities a live score feed also reports are kept (goals, shots, shots on target, xG,
corners, passes, cards, substitutions), so what the model learns here can be computed live.
The raw event files (about 3 MB each) are read once and not kept."""

from __future__ import annotations

import gzip
import json
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Iterable, Optional

from . import statsbomb as sb

# Whole seasons only: the other league seasons in the open data hold one club's matches
# (e.g. Bundesliga 2015/16, 34 matches) and would bias the rates.
LEAGUES_2015_16 = {"Premier League": (2, 27), "La Liga": (11, 27), "Serie A": (12, 27), "Ligue 1": (7, 27)}
TOURNAMENTS = {"World Cup 2018": (43, 3), "Euro 2020": (55, 43), "World Cup 2022": (43, 106),
               "AFCON 2023": (1267, 107), "Euro 2024": (55, 282), "Copa America 2024": (223, 282)}
_ON_TARGET = {"Goal", "Saved", "Saved to Post"}
_LINE = {"GK": "G", "CB": "D", "LB": "D", "RB": "D", "DM": "M", "CM": "M", "AM": "M",
         "LW": "F", "RW": "F", "ST": "F"}


def compact(raw: list[dict[str, Any]], meta: dict[str, Any]) -> dict[str, Any]:
    """[period, minute, side, kind, ...] rows; ``minute`` is the scoreboard minute (45+2 -> 47, period 1)."""
    sides = {meta["home_team"]["home_team_id"]: 0, meta["away_team"]["away_team_id"]: 1}
    rows: list[list[Any]] = []
    passes = {}
    xi: list[list[Any]] = []
    end = {1: 45.0, 2: 90.0}
    for e in sorted(raw, key=lambda r: r["index"]):
        per = e.get("period", 1)
        side = sides.get((e.get("team") or {}).get("id"))
        typ = e["type"]["name"]
        if typ == "Starting XI":
            for r in e["tactics"]["lineup"]:
                pos = sb.POSITION_MAP.get(r["position"]["name"], "?")
                xi.append([side, r["player"]["id"], _LINE.get(pos, "?")])
            continue
        if per > 2 or side is None:  # regulation time only
            continue
        m = round(e["minute"] + e["second"] / 60, 2)
        end[per] = max(end[per], m)
        pid = (e.get("player") or {}).get("id")
        if typ == "Shot":
            s = e["shot"]
            out = s["outcome"]["name"]
            pen = (s.get("type") or {}).get("name") == "Penalty"
            rows.append([per, m, side, "goal" if out == "Goal" else "shot",
                         round(float(s.get("statsbomb_xg") or 0), 4), int(out in _ON_TARGET), int(pen), pid])
        elif typ == "Own Goal For":
            rows.append([per, m, side, "own_goal"])
        elif typ == "Pass":
            passes[(per, int(m // 5), side)] = passes.get((per, int(m // 5), side), 0) + 1
            if (e["pass"].get("type") or {}).get("name") == "Corner":
                rows.append([per, m, side, "corner"])
        elif typ in ("Foul Committed", "Bad Behaviour"):
            blk = e.get("foul_committed" if typ == "Foul Committed" else "bad_behaviour") or {}
            card = (blk.get("card") or {}).get("name")
            if card:
                rows.append([per, m, side, "yellow" if card == "Yellow Card" else "red", pid])
        elif typ == "Substitution":
            pos = sb.POSITION_MAP.get((e.get("position") or {}).get("name", ""), "?")
            rows.append([per, m, side, "sub", pid, e["substitution"]["replacement"]["id"],
                         _LINE.get(pos, "?"), (e["substitution"].get("outcome") or {}).get("name")])
    return {"id": meta["match_id"], "date": meta["match_date"], "comp": meta["competition"]["competition_name"],
            "season": meta["season"]["season_name"], "home": meta["home_team"]["home_team_name"],
            "away": meta["away_team"]["away_team_name"], "ft": [meta["home_score"], meta["away_score"]],
            "end": [round(end[1], 2), round(end[2], 2)], "xi": xi, "rows": rows,
            "passes": [[*k, v] for k, v in sorted(passes.items())]}


def on_pitch_reds(m: dict[str, Any]) -> dict[str, Any]:
    """Drop red cards shown to people who were not on the pitch: their team still has eleven men."""
    on, rows = {pid for _, pid, _ in m["xi"]}, []
    for r in m["rows"]:
        if r[3] == "sub":
            on.discard(r[4])
            on.add(r[5])
        elif r[3] == "red":
            if r[4] not in on:
                continue
            on.discard(r[4])
        rows.append(r)
    return {**m, "rows": rows}


def _path(comp: int, season: int) -> Path:
    return sb.cache_dir().parent / "goal_model" / f"{comp}_{season}.json.gz"


def _fetch(match_id: int) -> list[dict[str, Any]]:
    cached = sb.cache_dir() / f"events/{match_id}.json"
    if cached.exists():
        return json.loads(cached.read_text(encoding="utf-8"))
    req = urllib.request.Request(f"{sb.BASE_URL}/events/{match_id}.json",
                                 headers={"Accept-Encoding": "gzip", "User-Agent": "football-agent-research"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                body = r.read()
                return json.loads(gzip.decompress(body) if r.headers.get("Content-Encoding") == "gzip" else body)
        except Exception:
            if attempt == 3:
                raise
    raise RuntimeError("unreachable")


def season(comp: int, season_id: int, workers: int = 4, limit: Optional[int] = None) -> list[dict[str, Any]]:
    """All matches of a season as compact timelines (cached on disk)."""
    path = _path(comp, season_id)
    if path.exists():
        return [on_pitch_reds(m) for m in json.loads(gzip.decompress(path.read_bytes()))]
    metas = sorted(sb.matches(comp, season_id), key=lambda m: (m["match_date"], m["match_id"]))[:limit]
    with ThreadPoolExecutor(workers) as ex:
        out = list(ex.map(lambda m: compact(_fetch(m["match_id"]), m), metas))
    if limit is None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".part")
        tmp.write_bytes(gzip.compress(json.dumps(out).encode()))
        tmp.replace(path)
    return [on_pitch_reds(m) for m in out]


def load(groups: Iterable[dict[str, tuple[int, int]]]) -> dict[str, list[dict[str, Any]]]:
    return {name: season(*ids) for g in groups for name, ids in g.items()}
