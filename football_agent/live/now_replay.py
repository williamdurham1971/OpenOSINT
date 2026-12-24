"""Recorded StatsBomb matches as ``MatchNow`` minute by minute: the live report on real games."""

from __future__ import annotations

import json
from collections import Counter
from typing import Any, Iterator, Optional

from . import statsbomb as sb
from .advise import Advisor
from .goal_data import _path, season
from .now import LINE_OF, MatchNow, PlayerNow, TeamNow, _substitute, remember, report

_COUNT = ("shots", "on_target", "corners", "fouls", "yellow", "red")


def usual_positions(meta: dict[str, Any], exclude: int) -> dict[int, str]:
    """player id -> most common first position in the competition's *other* cached matches."""
    seen: dict[int, Counter] = {}
    for m in sb.matches(meta["competition"]["competition_id"], meta["season"]["season_id"]):
        path = sb.cache_dir() / f"lineups/{m['match_id']}.json"
        if m["match_id"] == exclude or not path.exists():
            continue
        for team in json.loads(path.read_text(encoding="utf-8")):
            for p in team["lineup"]:
                pos = sb._primary_position(p)
                if pos != "?":
                    seen.setdefault(p["player_id"], Counter())[pos] += 1
    return {k: c.most_common(1)[0][0] for k, c in seen.items()}


def load(match_id: int, offline: bool = False) -> dict[str, Any]:
    match = sb.load_match(match_id, offline=offline, meta=sb.find_match_meta(match_id, offline=offline))
    return {**match, "usual": usual_positions(match["meta"], match_id), "past": earlier_starts(match["meta"], match_id)}


def earlier_starts(meta: dict[str, Any], match_id: int) -> dict[int, tuple[int, int]]:
    """player id -> (starts before this match in the competition, taken off in how many)."""
    ids = (meta["competition"]["competition_id"], meta["season"]["season_id"])
    if not _path(*ids).exists():  # needs the compact season; without it the history is simply unknown
        return {}
    from .goal_fit import past_starts

    ms = season(*ids)
    i = next(i for i, m in enumerate(ms) if m["id"] == match_id)
    return past_starts(ms)[i]


def start(match: dict[str, Any]) -> MatchNow:
    raw, meta, usual = match["raw"], match["meta"], match.get("usual") or {}
    names = sb.player_names(match["lineups"])
    past = match.get("past") or {}
    sides = []
    for s in ("home", "away"):
        tname = meta[f"{s}_team"][f"{s}_team_name"]
        coach = ((meta[f"{s}_team"].get("managers") or [{}])[0]).get("name")
        t = TeamNow(meta[f"{s}_team"].get(f"{s}_team_id"), tname, coach=coach, formation=sb._formation(raw, tname), stats={k: 0.0 for k in (*_COUNT, "xg")})
        for e in raw:
            if e["type"]["name"] == "Starting XI" and e["team"]["name"] == tname:
                for r in e["tactics"]["lineup"]:
                    pid, pos = r["player"]["id"], sb.POSITION_MAP.get(r["position"]["name"])
                    t.players[pid] = PlayerNow(pid, names.get(pid, r["player"]["name"]), LINE_OF.get(pos), pos, True, True, 0.0, shots=0, fouls=0,
                                                past=past.get(pid, (0, 0)))
        for team in match["lineups"]:
            if team["team_name"] == tname:
                for p in team["lineup"]:
                    # a substitute's position in this match would reveal the future: use his other matches
                    pos = usual.get(p["player_id"])
                    t.players.setdefault(p["player_id"], PlayerNow(p["player_id"], names[p["player_id"]], LINE_OF.get(pos), pos, shots=0, fouls=0))
        sides.append(t)
    return MatchNow(match["match_id"], "1H", 0, None, *sides,
                    league=f"{meta['competition']['competition_name']} {meta['season']['season_name']}",
                    kickoff=meta["match_date"], neutral=True)


def apply(m: MatchNow, e: dict[str, Any]) -> None:
    t = next((x for x in (m.home, m.away) if x.name == (e.get("team") or {}).get("name")), None)
    if t is None:
        return
    typ, mn = e["type"]["name"], e["minute"]
    p = t.players.get((e.get("player") or {}).get("id"))
    ev: Optional[dict[str, Any]] = None
    if typ == "Shot":
        out = e["shot"]["outcome"]["name"]
        t.stats["shots"] += 1
        t.stats["on_target"] += out in ("Goal", "Saved", "Saved To Post")
        t.stats["xg"] = round(t.stats["xg"] + (e["shot"].get("statsbomb_xg") or 0), 3)
        p.shots += 1
        if out == "Goal":
            t.goals += 1
            ev = {"type": "goal", "player": p.name}
    elif typ == "Own Goal For":
        t.goals += 1
        ev = {"type": "goal", "player": None, "detail": "Own Goal"}
    elif typ == "Pass" and (e["pass"].get("type") or {}).get("name") == "Corner":
        t.stats["corners"] += 1
    elif typ in ("Foul Committed", "Bad Behaviour"):
        blk = e.get("foul_committed" if typ == "Foul Committed" else "bad_behaviour") or {}
        if typ == "Foul Committed":
            t.stats["fouls"] += 1
            p.fouls += 1
        card = (blk.get("card") or {}).get("name")
        if card == "Yellow Card":
            t.stats["yellow"] += 1
            p.yellow = True
        elif card:
            t.stats["red"] += 1
            t.red += 1
            p.red, p.on = True, False
        if card:
            ev = {"type": "yellow" if card == "Yellow Card" else "red", "player": p.name}
    elif typ == "Substitution":
        on = t.players.get(e["substitution"]["replacement"]["id"])
        _substitute(t, p, on, e["period"], mn)
        ev = {"type": "sub", "off": p and p.name, "on": on and on.name}
    if ev:
        m.events.append({"minute": mn, "half": e["period"], "team": t.name, **ev})


def frames(match: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """The live report once per minute of regulation time, each built only from what had happened."""
    m, history, coach = start(match), [], Advisor()

    def now() -> dict[str, Any]:
        r = report(m, history=history)
        return {**r, "advice": coach.step(m, r)}

    evs = [e for e in sorted(match["raw"], key=lambda r: r["index"]) if e["period"] <= 2]
    last = {p: max((e["minute"] for e in evs if e["period"] == p), default=0) for p in (1, 2)}
    i = 0
    for per, begin in ((1, 0), (2, 45)):
        if not last[per]:
            return
        if per == 2:
            m.status, m.minute, m.extra = "HT", 45, None
            yield now()
            m.status = "2H"
        full = 45 * per
        for minute in range(begin + 1, last[per] + 2):
            while i < len(evs) and (evs[i]["period"], evs[i]["minute"]) < (per, minute):
                apply(m, evs[i])
                i += 1
            m.minute, m.extra = min(minute, full), (minute - full if minute > full else None)
            remember(m, history)
            yield now()
    m.status, m.minute, m.extra = "FT", 90, None
    yield now()
