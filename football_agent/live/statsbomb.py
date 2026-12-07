"""StatsBomb OPEN DATA adapter: real recorded matches as a drop-in feed for the
live coach panel.

Data: https://github.com/statsbomb/open-data (free, non-commercial; the licence
requires attribution — see ``ATTRIBUTION``). Files are fetched from
``raw.githubusercontent.com`` and cached under ``$FOOTBALL_AGENT_CACHE``
(default ``~/.cache/football_agent``)/statsbomb/.

Mapping StatsBomb events onto our ``Event`` schema (``live/models.py``)
--------------------------------------------------------------------
Coordinates: StatsBomb pitch is 120x80 and every event is recorded in the
*acting team's* attacking direction (left→right), y=0 at the attacker's left
touchline. Our schema is 0..100 in the same frame, so x*100/120, y*100/80.

Direct (1:1) mappings
* Pass (start location; success = no ``pass.outcome``) → ``pass``
* Pass with ``pass.cross`` → additionally a ``cross`` (same location)
* Pass with ``pass.type`` Corner → additionally a ``corner``
* Shot → ``shot`` (``xg`` = ``statsbomb_xg``) or ``goal`` when outcome is Goal;
  ``meta.set_piece`` = play pattern From Corner / From Free Kick / From Throw In
  or shot type Free Kick / Corner; ``meta.penalty`` for penalties
* Own Goal For → ``goal`` with xg 0 and ``meta.own_goal`` (MatchState counts it
  as a shot too — a small, documented distortion of shot totals)
* Pressure → ``pressure``; Interception → ``interception``; Clearance → ``clearance``
* Duel / Tackle → ``tackle`` (success = Won / Success In Play / Success Out)
* Carry → ``carry`` located at its END location (so a carry into the final
  third counts as an attack in that lane)
* Foul Committed → ``foul``; card on Foul Committed / Bad Behaviour → ``card``
* Substitution → ``substitution`` (off = player, on = replacement; the incoming
  player's position is his first position in the lineups file, else the
  outgoing player's position)

Proxies / gaps (StatsBomb event data has NO tracking)
* Aerial duels: only ``Duel`` type "Aerial Lost" is emitted, as a ``duel`` with
  ``meta.aerial`` and success False for the loser; MatchState credits the win to
  the opponent. Aerial wins recorded without a paired loser are dropped.
* Sprints: event data contains no sprint counts. With ``sprint_proxy=True``
  (default) we emit a ``sprint`` for each Pressure and each Carry that moves the
  ball >= 10 m forward. This is a HIGH-INTENSITY-ACTION proxy, not a sprint count;
  the ``fatigue`` rule therefore measures decline in pressing/carrying volume,
  which also depends on tactics and game state. ``sprint_proxy=False`` disables it
  (the fatigue rule then never fires).
* Ball Recovery, Block, Dribble, 50/50, Miscontrol, Goal Keeper, Tactical Shift
  are not mapped (no equivalent in the analyzer's state). Position changes via
  Tactical Shift are ignored, so positions are the starting/entry positions.
* Clock: ``Event.minute`` is CONTINUOUS ELAPSED match time (period 2 starts
  where period 1 actually ended, incl. stoppage), so 15-minute windows are real
  15-minute windows. The broadcast clock is kept in ``meta.clock``.
"""

from __future__ import annotations

import json
import os
import re
import time
import unicodedata
import urllib.request
from pathlib import Path
from typing import Any, Iterable, Optional

from ..models import Club
from .models import Event, MatchState

BASE_URL = "https://raw.githubusercontent.com/statsbomb/open-data/master/data"
ATTRIBUTION = (
    "Veri: StatsBomb Open Data (https://github.com/statsbomb/open-data) — "
    "Data provided by StatsBomb (Hudl). Ücretsiz açık veri, atıf zorunlu."
)

POSITION_MAP = {
    "Goalkeeper": "GK",
    "Right Back": "RB",
    "Right Wing Back": "RB",
    "Left Back": "LB",
    "Left Wing Back": "LB",
    "Right Center Back": "CB",
    "Center Back": "CB",
    "Left Center Back": "CB",
    "Right Defensive Midfield": "DM",
    "Center Defensive Midfield": "DM",
    "Left Defensive Midfield": "DM",
    "Right Center Midfield": "CM",
    "Center Midfield": "CM",
    "Left Center Midfield": "CM",
    "Right Midfield": "RW",
    "Left Midfield": "LW",
    "Right Attacking Midfield": "AM",
    "Center Attacking Midfield": "AM",
    "Left Attacking Midfield": "AM",
    "Right Wing": "RW",
    "Left Wing": "LW",
    "Right Center Forward": "ST",
    "Striker": "ST",
    "Center Forward": "ST",
    "Left Center Forward": "ST",
    "Secondary Striker": "ST",
}
SET_PIECE_PATTERNS = {"From Corner", "From Free Kick", "From Throw In"}
_DUEL_WIN = {"Won", "Success In Play", "Success Out", "Success"}
_PERIOD_START = {1: 0, 2: 45, 3: 90, 4: 105, 5: 120}


# ---------------------------------------------------------------- download
def cache_dir() -> Path:
    root = os.environ.get("FOOTBALL_AGENT_CACHE") or str(Path.home() / ".cache" / "football_agent")
    return Path(root) / "statsbomb"


def fetch_json(rel: str, offline: bool = False, retries: int = 3) -> Any:
    """GET ``<BASE_URL>/<rel>`` with an on-disk cache. ``offline`` = cache only."""
    path = cache_dir() / rel
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    if offline:
        raise FileNotFoundError(f"not cached: {path}")
    err: Optional[Exception] = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(
                f"{BASE_URL}/{rel}", headers={"User-Agent": "football-agent-research"}
            )
            with urllib.request.urlopen(req, timeout=60) as r:
                raw = r.read()
            data = json.loads(raw)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
            return data
        except Exception as exc:  # network / proxy hiccup
            err = exc
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"could not fetch {rel}: {err}")


def competitions(offline: bool = False) -> list[dict[str, Any]]:
    return fetch_json("competitions.json", offline)


def matches(competition_id: int, season_id: int, offline: bool = False) -> list[dict[str, Any]]:
    return fetch_json(f"matches/{competition_id}/{season_id}.json", offline)


def events_raw(match_id: int, offline: bool = False) -> list[dict[str, Any]]:
    return fetch_json(f"events/{match_id}.json", offline)


def lineups_raw(match_id: int, offline: bool = False) -> list[dict[str, Any]]:
    return fetch_json(f"lineups/{match_id}.json", offline)


# ---------------------------------------------------------------- helpers
def slug(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_") or "team"


def _xy(loc: Optional[list[float]]) -> tuple[Optional[float], Optional[float]]:
    if not loc or len(loc) < 2:
        return None, None
    return round(loc[0] * 100 / 120, 1), round(loc[1] * 100 / 80, 1)


def _name(e: dict[str, Any], names: dict[int, str], key: str = "player") -> Optional[str]:
    p = e.get(key)
    if not p:
        return None
    return names.get(p.get("id"), p.get("name"))


def player_names(lineups: Optional[list[dict[str, Any]]]) -> dict[int, str]:
    """player_id → display name (nickname when StatsBomb has one)."""
    out: dict[int, str] = {}
    for team in lineups or []:
        for p in team.get("lineup", []):
            out[p["player_id"]] = p.get("player_nickname") or p["player_name"]
    return out


def match_clock(raw: list[dict[str, Any]]) -> dict[int, float]:
    """Elapsed-time offset (minutes) for each period, from actual period lengths."""
    length: dict[int, float] = {}
    for e in raw:
        p = e.get("period", 1)
        if p > 4:  # penalty shoot-out is not open play
            continue
        t = e["minute"] + e["second"] / 60 - _PERIOD_START.get(p, 0)
        length[p] = max(length.get(p, 0.0), t)
    offsets, acc = {}, 0.0
    for p in sorted(length):
        offsets[p] = acc
        acc += length[p]
    return offsets


# ---------------------------------------------------------------- conversion
def convert_events(
    raw: list[dict[str, Any]],
    lineups: Optional[list[dict[str, Any]]] = None,
    sprint_proxy: bool = True,
) -> list[Event]:
    """StatsBomb events → our ``Event`` stream (sorted, shoot-out excluded)."""
    names = player_names(lineups)
    entry_pos = {
        p["player_id"]: _primary_position(p)
        for team in lineups or []
        for p in team.get("lineup", [])
        if p.get("positions")
    }
    offsets = match_clock(raw)
    out: list[Event] = []
    for e in sorted(raw, key=lambda r: r.get("index", 0)):
        period = e.get("period", 1)
        if period not in offsets:
            continue
        team_name = (e.get("team") or {}).get("name")
        if not team_name:
            continue
        team = slug(team_name)
        minute = round(
            offsets[period] + e["minute"] + e["second"] / 60 - _PERIOD_START.get(period, 0), 3
        )
        clock = f"{e['minute']}:{e['second']:02d}"
        typ = e["type"]["name"]
        player = _name(e, names)
        x, y = _xy(e.get("location"))
        meta: dict[str, Any] = {"clock": clock, "period": period}

        def emit(t: str, **kw: Any) -> None:
            kw.setdefault("x", x)
            kw.setdefault("y", y)
            kw.setdefault("meta", dict(meta))
            out.append(Event(minute, team, t, kw.pop("player", player), **kw))

        if typ == "Pass":
            p = e.get("pass", {})
            emit("pass", success=p.get("outcome") is None)
            if p.get("cross"):
                emit("cross", success=p.get("outcome") is None)
            if (p.get("type") or {}).get("name") == "Corner":
                emit("corner", player=None)
        elif typ == "Shot":
            s = e.get("shot", {})
            stype = (s.get("type") or {}).get("name")
            pattern = (e.get("play_pattern") or {}).get("name")
            m = dict(meta)
            m["set_piece"] = pattern in SET_PIECE_PATTERNS or stype in ("Free Kick", "Corner")
            m["penalty"] = stype == "Penalty"
            m["play_pattern"] = pattern
            goal = (s.get("outcome") or {}).get("name") == "Goal"
            emit("goal" if goal else "shot", success=goal, xg=float(s.get("statsbomb_xg") or 0.0), meta=m)
        elif typ == "Own Goal For":
            m = dict(meta, own_goal=True)
            emit("goal", player=None, success=True, xg=0.0, meta=m)
        elif typ == "Pressure":
            emit("pressure")
            if sprint_proxy and player:
                emit("sprint", meta=dict(meta, proxy="pressure"))
        elif typ == "Interception":
            outcome = ((e.get("interception") or {}).get("outcome") or {}).get("name", "")
            emit("interception", success=outcome.startswith("Success") or outcome == "Won")
        elif typ == "Clearance":
            emit("clearance", success=True)
        elif typ == "Duel":
            d = e.get("duel", {})
            dtype = (d.get("type") or {}).get("name")
            if dtype == "Aerial Lost":
                emit("duel", success=False, meta=dict(meta, aerial=True))
            elif dtype == "Tackle":
                emit("tackle", success=(d.get("outcome") or {}).get("name") in _DUEL_WIN)
        elif typ == "Carry":
            c = e.get("carry", {})
            ex, ey = _xy(c.get("end_location"))
            emit("carry", x=ex if ex is not None else x, y=ey if ey is not None else y, success=True)
            if sprint_proxy and player and ex is not None and x is not None:
                if (ex - x) * 1.2 >= 10:  # 1 unit of our x = 1.2 m on a 120 m pitch
                    emit("sprint", meta=dict(meta, proxy="carry>=10m"))
        elif typ in ("Foul Committed", "Bad Behaviour"):
            block = e.get("foul_committed" if typ == "Foul Committed" else "bad_behaviour") or {}
            if typ == "Foul Committed":
                emit("foul")
            card = (block.get("card") or {}).get("name")
            if card:
                colour = "red" if card in ("Red Card", "Second Yellow") else "yellow"
                emit("card", meta=dict(meta, card=colour, statsbomb_card=card))
        elif typ == "Substitution":
            rep = (e.get("substitution") or {}).get("replacement") or {}
            # incoming player's real first position (lineups); fallback: the outgoing player's
            pos = entry_pos.get(rep.get("id")) or POSITION_MAP.get(
                (e.get("position") or {}).get("name", ""), "?"
            )
            on = _name(e.get("substitution", {}), names, "replacement")
            emit("substitution", x=None, y=None, meta=dict(meta, off=player, on=on, position=pos))
    out.sort(key=lambda ev: ev.minute)  # stable: keeps StatsBomb index order within a minute
    return out


def starting_lineups(raw: list[dict[str, Any]], lineups: Optional[list[dict[str, Any]]] = None):
    """team_slug → [(name, position)] from the Starting XI events (real XI)."""
    names = player_names(lineups)
    out: dict[str, list[tuple[str, str]]] = {}
    for e in raw:
        if e["type"]["name"] != "Starting XI":
            continue
        team = slug(e["team"]["name"])
        xi = []
        for row in (e.get("tactics") or {}).get("lineup", []):
            pid = row["player"]["id"]
            xi.append(
                (names.get(pid, row["player"]["name"]), POSITION_MAP.get(row["position"]["name"], "?"))
            )
        out[team] = xi
    return out


def _formation(raw: list[dict[str, Any]], team_name: str) -> Optional[str]:
    for e in raw:
        if e["type"]["name"] == "Starting XI" and e["team"]["name"] == team_name:
            f = (e.get("tactics") or {}).get("formation")
            return "-".join(str(f)) if f else None
    return None


def _primary_position(p: dict[str, Any]) -> str:
    for pos in p.get("positions") or []:
        return POSITION_MAP.get(pos.get("position", ""), "?")
    return "?"


def build_club(
    team_name: str,
    raw: list[dict[str, Any]],
    lineups: Optional[list[dict[str, Any]]],
    bench_positions: bool = True,
) -> Club:
    """A minimal ``Club`` for the bench recommender: the real matchday squad only.

    Starters get role ``starter``; unused/used substitutes ``rotation`` with the
    first position StatsBomb recorded for them (``?`` if they never played).
    Ages are not in StatsBomb lineups and are left None (no fabrication).

    LOOK-AHEAD WARNING: StatsBomb only records a position for substitutes who
    actually came on, so a bench position reveals the future. ``bench_positions=False``
    sets every substitute to ``?`` (leak-free; used by the evaluation)."""
    xi = starting_lineups(raw, lineups).get(slug(team_name), [])
    xi_names = {n for n, _ in xi}
    squad = [{"name": n, "position": pos, "role": "starter"} for n, pos in xi]
    for team in lineups or []:
        if team["team_name"] != team_name:
            continue
        for p in team["lineup"]:
            nm = p.get("player_nickname") or p["player_name"]
            if nm not in xi_names:
                squad.append({"name": nm, "position": _primary_position(p) if bench_positions else "?",
                              "role": "rotation"})
    return Club.from_dict(
        {
            "club_id": slug(team_name),
            "name": team_name,
            "short_name": team_name,
            "head_coach": {"name": None, "preferred_formation": _formation(raw, team_name)},
            "squad": squad,
            "sources": [BASE_URL],
            "data_quality": {"confidence": "high", "notes": ATTRIBUTION},
        }
    )


def _teams(raw: list[dict[str, Any]], meta: Optional[dict[str, Any]]) -> tuple[str, str]:
    if meta:
        return meta["home_team"]["home_team_name"], meta["away_team"]["away_team_name"]
    seen: list[str] = []
    for e in raw:
        if e["type"]["name"] == "Starting XI":
            seen.append(e["team"]["name"])
    return seen[0], seen[1]


def find_match_meta(match_id: int, offline: bool = False) -> Optional[dict[str, Any]]:
    """Look the match up in the cached/downloaded season files (None if not found)."""
    try:
        comps = competitions(offline)
    except (FileNotFoundError, RuntimeError):
        return None
    for c in comps:
        try:
            for m in matches(c["competition_id"], c["season_id"], offline=True):
                if m["match_id"] == match_id:
                    return m
        except FileNotFoundError:
            continue
    return None


def load_match(
    match_id: int,
    offline: bool = False,
    sprint_proxy: bool = True,
    meta: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    raw = events_raw(match_id, offline)
    lu = lineups_raw(match_id, offline)
    home, away = _teams(raw, meta)
    return {
        "match_id": match_id,
        "meta": meta,
        "raw": raw,
        "lineups": lu,
        "home": home,
        "away": away,
        "events": convert_events(raw, lu, sprint_proxy),
    }


# ---------------------------------------------------------------- replay
def replay_states(
    match: dict[str, Any], step: float = 1.0
) -> Iterable[tuple[float, MatchState]]:
    """Yield (minute, state) after applying all events up to each tick (no look-ahead)."""
    home, away = slug(match["home"]), slug(match["away"])
    state = MatchState(home, away)
    for team, xi in starting_lineups(match["raw"], match["lineups"]).items():
        for name, pos in xi:
            state.player(team, name, pos)
    evs = match["events"]
    i, tick = 0, step
    end = evs[-1].minute if evs else 0
    while tick <= end + step:
        while i < len(evs) and evs[i].minute <= tick:
            state.apply(evs[i])
            i += 1
        state.minute = tick
        yield tick, state
        tick = round(tick + step, 6)


def build_timeline_from_statsbomb(
    match: dict[str, Any], focus: Optional[str] = None, step: float = 1.0
) -> dict[str, Any]:
    """Same structure as ``timeline.build_timeline`` but on a real StatsBomb match."""
    from .timeline import _frame

    home_c = build_club(match["home"], match["raw"], match["lineups"])
    away_c = build_club(match["away"], match["raw"], match["lineups"])
    focus = focus or home_c.club_id
    focus_club = home_c if focus == home_c.club_id else away_c
    frames: list[dict[str, Any]] = []
    seen: dict[str, float] = {}
    for _, state in replay_states(match, step):
        frames.append(_frame(state, focus, focus_club, None, seen))
    xi = starting_lineups(match["raw"], match["lineups"])
    m = match.get("meta") or {}
    label = ""
    if m:
        label = f"{m['competition']['competition_name']} {m['season']['season_name']}, {m['match_date']}"

    def side(c: Club) -> dict[str, Any]:
        return {"id": c.club_id, "name": c.short_name, "formation": c.formation, "coach": None}

    return {
        "home": side(home_c),
        "away": side(away_c),
        "focus": focus,
        "xi": {t: [{"name": n, "pos": p, "age": None} for n, p in rows] for t, rows in xi.items()},
        "bench": {
            c.club_id: [
                {"name": p.name, "pos": p.position, "age": None, "role": p.role}
                for p in c.squad
                if p.role != "starter"
            ]
            for c in (home_c, away_c)
        },
        "frames": frames,
        "events_sample": [e.to_dict() for e in match["events"][:50]],
        "simulated": False,
        "source": {"provider": "StatsBomb Open Data", "match_id": match["match_id"], "url": BASE_URL},
        "note": (
            f"GERÇEK MAÇ (kayıttan oynatma): StatsBomb açık event verisi, maç {match['match_id']}"
            + (f" — {label}" if label else "")
            + ". Yedek oyuncu pozisyonları yalnızca oyuna giren yedekler için kayıtlıdır (kayıttan oynatmada geleceği sızdırır; öneri listesi bu yüzden iyimserdir). Sprint sayısı event verisinde YOK; yorgunluk kuralı pres + ≥10 m taşıma vekilini kullanır. "
            "Dakika = kesintisiz geçen süre (2. yarı, 1. yarının gerçek bitişinden başlar). " + ATTRIBUTION
        ),
    }


def build_dashboard_from_statsbomb(
    match_id: int, out: Path, focus: Optional[str] = None, offline: bool = False
) -> Path:
    """Self-contained coach panel replaying a real StatsBomb match (reuses live/dashboard.py's template)."""
    from .dashboard import TEMPLATE

    match = load_match(match_id, offline=offline, meta=find_match_meta(match_id, offline=offline))
    tl = build_timeline_from_statsbomb(match, focus=focus)
    data = json.dumps(tl, ensure_ascii=False, default=str).replace("</", "<\\/")
    html = TEMPLATE.read_text(encoding="utf-8").replace("__DATA__", data)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    return out
