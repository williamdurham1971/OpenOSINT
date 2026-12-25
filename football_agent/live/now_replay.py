"""Recorded StatsBomb matches as ``MatchNow`` minute by minute: the live report on real games."""

from __future__ import annotations

import json
from collections import Counter
from functools import lru_cache
from typing import Any, Iterator, Optional

from ..providers import transfermarkt_open as tm
from . import statsbomb as sb
from .advise import Advisor
from .goal_data import TOURNAMENTS, _path, season
from .now import LINE_OF, MatchNow, PlayerNow, TeamNow, _substitute, minute_label, remember, report

_COUNT = ("shots", "on_target", "corners", "fouls", "yellow", "red", "passes")
_ON_TARGET = ("Goal", "Saved", "Saved to Post")
# how the players write their own names, where the open data drops or changes letters
_NAMES = {"Kenan Yildiz": "Kenan Yıldız", "Ferdi Kadioglu": "Ferdi Kadıoğlu", "Kerem Aktürkoglu": "Kerem Aktürkoğlu", "Zeki Celik": "Zeki Çelik",
          "Samet Akaydin": "Samet Akaydın", "Dayotchanculle Upamecano": "Dayot Upamecano", "Alexis MacAllister": "Alexis Mac Allister",
          "Randal Kolo": "Randal Kolo Muani", "Enzo Fernandez": "Enzo Fernández", "Daniel Olmo": "Dani Olmo", "Daniel Carvajal": "Dani Carvajal",
          "Yahia Attiyat allah": "Yahia Attiyat Allah", "Martin Hongla Yma II": "Martin Hongla", "Otávio Edmilson da Silva Monteiro": "Otávio",
          "Marco Asensio Willemsen": "Marco Asensio", "Andrei Burcă Andonie": "Andrei Burcă", "Cristian Roldán León": "Cristian Roldán",
          "Keysher Fuller Spence": "Keysher Fuller", "Warren Zaire Emery": "Warren Zaïre-Emery"}


# A substitute seen for less than this elsewhere in the competition tells little: he is listed in the place of the man
# he replaced, sometimes for seconds. Of 41 such men whom the player file knows, it named the right line for 30.
SEEN_ENOUGH, SEEN_AT_ALL = 20 * 60, 5 * 60
_FILE_POSITION = {"Goalkeeper": "GK", "Centre-Back": "CB", "Left-Back": "LB", "Right-Back": "RB", "Defensive Midfield": "DM",
                  "Central Midfield": "CM", "Attacking Midfield": "AM", "Left Midfield": "LW", "Right Midfield": "RW",
                  "Left Winger": "LW", "Right Winger": "RW", "Second Striker": "ST", "Centre-Forward": "ST"}
_FILE_COUNTRY = {"South Korea": "Korea, South", "Turkey": "Türkiye"}
# three men whose minutes elsewhere in the competition were in a place that is not theirs, set by hand
_BY_HAND = {"Yahya Jabrane": "CM", "Diogo Jota": "LW", "Mattéo Guendouzi": "CM"}


def _names(match: dict[str, Any]) -> dict[int, str]:
    return {k: _NAMES.get(v, v) for k, v in sb.player_names(match["lineups"]).items()}


def _held(p: dict[str, Any]) -> Counter:
    """Seconds a player spent in each position of one match. The first entry alone misleads: a substitute is
    first listed in the place of the man he replaced, sometimes for a few seconds only."""
    def sec(clock: str) -> int:
        a, b = clock.split(":")
        return int(a) * 60 + int(b)

    out: Counter = Counter()
    for q in p.get("positions") or []:
        pos = sb.POSITION_MAP.get(q.get("position") or "")
        if pos:
            begin = sec(q["from"])
            out[pos] += max(1, (sec(q["to"]) if q.get("to") else max(begin, 90 * 60)) - begin)
    return out


def _main_position(held: Counter) -> str:
    """The position held longest inside the line he played in longest."""
    lines: Counter = Counter()
    for pos, s in held.items():
        lines[LINE_OF[pos]] += s
    line = lines.most_common(1)[0][0]
    return max((pos for pos in held if LINE_OF[pos] == line), key=lambda pos: (held[pos], pos))


@lru_cache(maxsize=1)
def _player_file() -> dict[str, set[tuple[str, str]]]:
    """name -> {(country, position)} from the open player snapshot of ``tm-download``; empty without it."""
    out: dict[str, set[tuple[str, str]]] = {}
    path = tm.cache_dir() / "players.csv.gz"
    for r in tm._rows(path) if path.exists() else ():
        if r["sub_position"] in _FILE_POSITION:
            out.setdefault(tm.name_key(r["name"]), set()).add((r["country_of_citizenship"], _FILE_POSITION[r["sub_position"]]))
    return out


def _filed_position(p: dict[str, Any], team: str) -> Optional[str]:
    """His position in the player file; None when it does not know him, or knows namesakes in different lines."""
    country = _FILE_COUNTRY.get(team, team)
    for name in (p.get("player_nickname"), p["player_name"]):
        hits = {pos for c, pos in _player_file().get(tm.name_key(name), ()) if c in (country, "")} if name else set()
        if hits:
            return min(hits) if len({LINE_OF[pos] for pos in hits}) == 1 else None
    return None


def usual_positions(meta: dict[str, Any], exclude: int, lineups: list[dict[str, Any]] = ()) -> dict[int, str]:
    """player id -> usual position: where he played in the competition's *other* cached matches (earlier and later
    ones) if that was for 20 minutes or more, else what the player file says, else what little was seen of him."""
    seen: dict[int, Counter] = {}
    for m in sb.matches(meta["competition"]["competition_id"], meta["season"]["season_id"]):
        path = sb.cache_dir() / f"lineups/{m['match_id']}.json"
        if m["match_id"] == exclude or not path.exists():
            continue
        for team in json.loads(path.read_text(encoding="utf-8")):
            for p in team["lineup"]:
                held = _held(p)
                if held:
                    seen.setdefault(p["player_id"], Counter()).update(held)
    out = {k: _main_position(c) for k, c in seen.items() if sum(c.values()) >= SEEN_AT_ALL or "GK" in c}
    for team in lineups:
        for p in team["lineup"]:
            held, hand = seen.get(p["player_id"], Counter()), _BY_HAND.get(p.get("player_nickname") or p["player_name"])
            if hand:
                out[p["player_id"]] = hand
            elif sum(held.values()) < SEEN_ENOUGH and "GK" not in held:
                pos = _filed_position(p, team["team_name"])
                if pos:
                    out[p["player_id"]] = pos
    return out


def load(match_id: int, offline: bool = False) -> dict[str, Any]:
    match = sb.load_match(match_id, offline=offline, meta=sb.find_match_meta(match_id, offline=offline))
    return {**match, "usual": usual_positions(match["meta"], match_id, match["lineups"]), **earlier_matches(match["meta"], match_id)}


_season = lru_cache(maxsize=None)(season)


@lru_cache(maxsize=1)
def _all_starts() -> dict[int, list[tuple[str, bool]]]:
    """player id -> (date, taken off, injuries aside) of every start in the tournaments on disk, oldest first."""
    out: dict[int, list[tuple[str, bool]]] = {}
    for m in sorted((m for ids in TOURNAMENTS.values() if _path(*ids).exists() for m in _season(*ids)), key=lambda m: m["date"]):
        off = {r[4] for r in m["rows"] if r[3] == "sub" and r[7] != "Injury"}
        for _, pid, _ in m["xi"]:
            out.setdefault(pid, []).append((m["date"], pid in off))
    return out


def earlier_matches(meta: dict[str, Any], match_id: int) -> dict[str, dict[int, Any]]:
    """What was known of each player before this match. ``past``: (starts, taken off in how many) in this competition,
    ``past_out``: came off in how many of them, injuries included, ``came_on``: how often he came on as a substitute,
    ``before``: (starts, taken off) over all tournaments on disk."""
    ids = (meta["competition"]["competition_id"], meta["season"]["season_id"])
    if not _path(*ids).exists():  # needs the compact season; without it the history is simply unknown
        return {}
    from .goal_fit import past_starts

    ms = _season(*ids)
    i = next(i for i, m in enumerate(ms) if m["id"] == match_id)
    out = Counter()
    for m in ms[:i]:
        gone = {r[4] for r in m["rows"] if r[3] == "sub"}
        out.update(pid for _, pid, _ in m["xi"] if pid in gone)
    before = {}
    for pid, starts in _all_starts().items():
        known = [off for day, off in starts if day < ms[i]["date"]]
        if known:
            before[pid] = (len(known), sum(known))
    return {"past": past_starts(ms)[i], "past_out": out, "before": before,
            "came_on": Counter(r[5] for m in ms[:i] for r in m["rows"] if r[3] == "sub")}


def start(match: dict[str, Any]) -> MatchNow:
    raw, meta, usual = match["raw"], match["meta"], match.get("usual") or {}
    names = _names(match)
    past, came_on, out, before = (match.get(k) or {} for k in ("past", "came_on", "past_out", "before"))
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
                                                past=past.get(pid, (0, 0)), past_out=out.get(pid, 0), before=before.get(pid, (0, 0)))
        for team in match["lineups"]:
            if team["team_name"] == tname:
                for p in team["lineup"]:
                    # a substitute's position in this match would reveal the future: see usual_positions
                    pos = usual.get(p["player_id"])
                    t.players.setdefault(p["player_id"], PlayerNow(p["player_id"], names[p["player_id"]], LINE_OF.get(pos), pos, shots=0, fouls=0,
                                                                          came_on=came_on.get(p["player_id"], 0),
                                                                          before=before.get(p["player_id"], (0, 0))))
        sides.append(t)
    return MatchNow(match["match_id"], "1H", 0, None, *sides,
                    league=f"{meta['competition']['competition_name']} {meta['season']['season_name']}",
                    kickoff=meta["match_date"], neutral=True,
                    knockout=(meta.get("competition_stage") or {}).get("name", "Group Stage") != "Group Stage")


def apply(m: MatchNow, e: dict[str, Any]) -> None:
    t = next((x for x in (m.home, m.away) if x.name == (e.get("team") or {}).get("name")), None)
    if t is None:
        return
    typ, mn = e["type"]["name"], e["minute"]
    p = t.players.get((e.get("player") or {}).get("id"))
    ev: Optional[dict[str, Any]] = None
    for key in _own_numbers(e):
        if p:
            p.count[key] = p.count.get(key, 0) + 1
    if typ == "Pass":
        t.stats["passes"] += 1
    if typ == "Shot":
        out = e["shot"]["outcome"]["name"]
        t.stats["shots"] += 1
        t.stats["on_target"] += out in _ON_TARGET
        t.stats["xg"] += e["shot"].get("statsbomb_xg") or 0
        p.shots += 1
        if out == "Goal":
            t.goals += 1
            ev = {"type": "goal", "player": p.name, "pid": p.id}
    elif typ == "Own Goal For":
        t.goals += 1
        ev = {"type": "goal", "player": None, "pid": None, "detail": "Own Goal"}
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
            short = p.on  # a man on the bench can be sent off too: his team still has eleven
            t.red += short
            p.red, p.on = True, False
        if card:
            ev = {"type": "yellow" if card == "Yellow Card" else "red", "player": p.name, "pid": p.id,
                  **({"bench": True} if card != "Yellow Card" and not short else {})}
    elif typ == "Substitution":
        on = t.players.get(e["substitution"]["replacement"]["id"])
        _substitute(t, p, on, e["period"], mn)
        ev = {"type": "sub", "off": p and p.name, "on": on and on.name, "off_id": p and p.id, "on_id": on and on.id}
    if ev:
        # StatsBomb counts minutes from 0; everyone else calls the first minute 1
        half, at = e["period"], mn + 1
        break_ = typ == "Substitution" and (half, mn, e["second"]) == (2, 45, 0)
        m.events.append({"minute": mn, "half": half, "at": 45 if break_ else at,
                         "label": "Devre" if break_ else minute_label(half, at), "team": t.name, **ev})


def _own_numbers(e: dict[str, Any]) -> list[str]:
    """Which of the player's own counters this event raises."""
    typ = e["type"]["name"]
    if typ == "Pass":
        q = e["pass"]
        return ["passes"] + ["key_passes"] * bool(q.get("shot_assist") or q.get("goal_assist")) + ["assists"] * bool(q.get("goal_assist"))
    if typ == "Shot":
        out = e["shot"]["outcome"]["name"]
        return ["shots"] + ["on_target"] * (out in _ON_TARGET) + ["goals"] * (out == "Goal")
    if typ == "Dribble" and e["dribble"]["outcome"]["name"] == "Complete":
        return ["dribbles"]
    if typ == "Duel" and (e["duel"].get("type") or {}).get("name") == "Tackle" and \
            (e["duel"].get("outcome") or {}).get("name") in ("Won", "Success In Play", "Success Out", "Success"):
        return ["tackles"]
    return {"Interception": ["interceptions"], "Foul Committed": ["fouls"], "Foul Won": ["fouled"]}.get(typ, [])


def shots(match: dict[str, Any]) -> list[list[Any]]:
    """[half, minute, side, x, y, xG, 0 off target / 1 on target / 2 goal, player, penalty] in regulation time.
    x and y are StatsBomb's 120 x 80 pitch, the shooting side always attacking towards x = 120."""
    names, home = _names(match), match["meta"]["home_team"]["home_team_name"]
    out = []
    for e in sorted(match["raw"], key=lambda r: r["index"]):
        if e["type"]["name"] == "Shot" and e["period"] <= 2:
            q, res = e["shot"], e["shot"]["outcome"]["name"]
            out.append([e["period"], e["minute"] + 1, int(e["team"]["name"] != home), *(round(v, 1) for v in e["location"][:2]),
                        round(q.get("statsbomb_xg") or 0, 5), 2 if res == "Goal" else int(res in _ON_TARGET),
                        names.get(e["player"]["id"], e["player"]["name"]), int((q.get("type") or {}).get("name") == "Penalty")])
    return out


def after_ninety(match: dict[str, Any]) -> Optional[dict[str, Any]]:
    """Result after extra time and penalties, if the match went on."""
    raw, meta = match["raw"], match["meta"]
    if max(e["period"] for e in raw) < 3:
        return None
    kicks = [e for e in raw if e["period"] == 5 and e["type"]["name"] == "Shot" and e["shot"]["outcome"]["name"] == "Goal"]
    count = [sum(e["team"]["name"] == meta[f"{s}_team"][f"{s}_team_name"] for e in kicks) for s in ("home", "away")]
    return {"score": [meta["home_score"], meta["away_score"]], "pens": count if kicks else None, "ninety": None}


def frames(match: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """The live report at kick-off and once per minute of regulation time, each built only from what had happened."""
    m, history, coach = start(match), [], Advisor()

    def now() -> dict[str, Any]:
        r = report(m, history=history)
        return {**r, **coach.update(m, r)}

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
        else:
            remember(m, history)
            yield now()
        full = 45 * per
        for minute in range(begin + 1, last[per] + 2):
            while i < len(evs) and (evs[i]["period"], evs[i]["minute"]) < (per, minute):
                apply(m, evs[i])
                i += 1
            m.minute, m.extra = min(minute, full), (minute - full if minute > full else None)
            remember(m, history)
            yield now()
    m.status, m.minute, m.extra, m.after = "FT", 90, None, after_ninety(match)
    yield now()
