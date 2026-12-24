"""One live match as a score feed reports it, and what we can honestly say about it.

``MatchNow`` holds only what API-Football's ``/fixtures?id=`` returns (score, clock, events, line-ups,
team and player totals). ``report`` turns it into a forecast (``goals.py``), facts worth a look and
substitution candidates. The same report is built from recorded StatsBomb matches (``now_replay.py``),
so the live path can be checked on real games without a feed."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

from ..models import POSITION_NEIGHBOURS, Club
from ..providers.api_football import norm
from .goals import LiveInput, TeamLive, forecast, load_model, sub_probability

LINE_OF = {"GK": "G", "CB": "D", "LB": "D", "RB": "D", "DM": "M", "CM": "M", "AM": "M",
           "LW": "F", "RW": "F", "ST": "F"}
LINE_TR = {"G": "kaleci", "D": "savunma", "M": "orta saha", "F": "hücum"}
MAX_SUBS, MAX_WINDOWS = 5, 3
RECENT_MIN = 15


@dataclass
class PlayerNow:
    id: Any
    name: str
    line: Optional[str] = None  # G, D, M, F
    position: Optional[str] = None  # detailed position when a dossier or recording has it
    on: bool = False
    starter: bool = False
    entered: Optional[float] = None
    left: Optional[float] = None
    yellow: bool = False
    red: bool = False
    rating: Optional[float] = None
    shots: Optional[int] = None
    fouls: Optional[int] = None
    role: Optional[str] = None
    past: tuple[int, int] = (0, 0)  # recent starts, taken off in how many of them


@dataclass
class TeamNow:
    id: Any
    name: str
    goals: int = 0
    coach: Optional[str] = None
    formation: Optional[str] = None
    stats: dict[str, Optional[float]] = field(default_factory=dict)
    players: dict[Any, PlayerNow] = field(default_factory=dict)
    red: int = 0
    sub_minutes: list[tuple[int, float]] = field(default_factory=list)  # (period, minute)

    def on_pitch(self) -> list[PlayerNow]:
        return [p for p in self.players.values() if p.on]

    def bench(self) -> list[PlayerNow]:
        return [p for p in self.players.values() if not p.on and p.left is None and not p.red]


@dataclass
class MatchNow:
    fixture: Any
    status: str  # API-Football short code: NS 1H HT 2H ET BT P FT ...
    minute: float
    extra: Optional[float]
    home: TeamNow
    away: TeamNow
    league: Optional[str] = None
    kickoff: Optional[str] = None
    events: list[dict[str, Any]] = field(default_factory=list)
    neutral: bool = False

    @property
    def period(self) -> Optional[int]:
        return {"1H": 1, "HT": 2, "2H": 2}.get(self.status)

    @property
    def clock(self) -> float:
        return 45.0 if self.status == "HT" else self.minute + (self.extra or 0)


# ------------------------------------------------------------------ API-Football payload
_STATS = {"Total Shots": "shots", "Shots on Goal": "on_target", "expected_goals": "xg", "Corner Kicks": "corners",
          "Ball Possession": "possession", "Fouls": "fouls", "Total passes": "passes", "Passes %": "pass_pct",
          "Shots insidebox": "shots_in_box", "Yellow Cards": "yellow", "Red Cards": "red"}


def _num(v: Any) -> Optional[float]:
    if v is None:
        return None
    try:
        return float(str(v).rstrip("% "))
    except ValueError:
        return None


def parse_fixture(item: dict[str, Any]) -> MatchNow:
    """One element of ``/fixtures?id=X`` -> ``response``. Missing blocks stay empty, never guessed."""
    fx, teams, goals = item["fixture"], item["teams"], item.get("goals") or {}
    st = fx.get("status") or {}
    sides = []
    for s in ("home", "away"):
        t = TeamNow(teams[s]["id"], teams[s]["name"], goals=int(goals.get(s) or 0))
        for block in item.get("statistics") or []:
            if (block.get("team") or {}).get("id") == t.id:
                got = {_STATS[r["type"]]: _num(r.get("value")) for r in block.get("statistics") or [] if r.get("type") in _STATS}
                # once the block exists, a null count means "none so far"; xG and shares stay unknown
                t.stats = {k: 0.0 if v is None and k in ("shots", "on_target", "corners", "fouls", "yellow", "red") else v
                           for k, v in got.items()}
        for lu in item.get("lineups") or []:
            if (lu.get("team") or {}).get("id") != t.id:
                continue
            t.formation, t.coach = lu.get("formation"), (lu.get("coach") or {}).get("name")
            for key, start in (("startXI", True), ("substitutes", False)):
                for row in lu.get(key) or []:
                    p = row["player"]
                    t.players[p["id"]] = PlayerNow(p["id"], p["name"], p.get("pos"), on=start, starter=start,
                                                   entered=0.0 if start else None)
        for block in item.get("players") or []:
            if (block.get("team") or {}).get("id") != t.id:
                continue
            for row in block.get("players") or []:
                p, s0 = t.players.get(row["player"]["id"]), (row.get("statistics") or [{}])[0]
                if p:
                    p.rating = _num((s0.get("games") or {}).get("rating"))
                    p.shots = (s0.get("shots") or {}).get("total")
                    p.fouls = (s0.get("fouls") or {}).get("committed")
        sides.append(t)
    m = MatchNow(fx["id"], st.get("short") or "?", float(st.get("elapsed") or 0), st.get("extra"), *sides,
                 league=(item.get("league") or {}).get("name"), kickoff=fx.get("date"))
    for e in item.get("events") or []:
        t = next((x for x in sides if x.id == (e.get("team") or {}).get("id")), None)
        if t is None:
            continue
        el, ex = (e.get("time") or {}).get("elapsed") or 0, (e.get("time") or {}).get("extra") or 0
        minute, half = el + ex, 1 if el < 45 or (el == 45 and ex) else 2
        a, b = (e.get("player") or {}), (e.get("assist") or {})
        kind, detail = str(e.get("type") or "").lower(), str(e.get("detail") or "")
        if kind == "subst":
            pa, pb = t.players.get(a.get("id")), t.players.get(b.get("id"))
            # which of the two fields holds the player coming on is not documented clearly: use the pitch
            off, on = (pa, pb) if pa is None or pa.on else (pb, pa)
            _substitute(t, off, on, half, minute)
            m.events.append({"minute": minute, "half": half, "type": "sub", "team": t.name, "off": off and off.name, "on": on and on.name})
        elif kind == "card":
            p = t.players.get(a.get("id"))
            is_red = "red" in detail.lower() or "second yellow" in detail.lower()
            if p:
                p.yellow, p.red = p.yellow or not is_red, p.red or is_red
                p.on = p.on and not is_red
            t.red += is_red
            m.events.append({"minute": minute, "half": half, "type": "red" if is_red else "yellow", "team": t.name, "player": a.get("name")})
        elif kind == "goal" and "missed" not in detail.lower():
            m.events.append({"minute": minute, "half": half, "type": "goal", "team": t.name, "player": a.get("name"), "detail": detail})
    for t in sides:  # a sending-off without an event row still counts
        t.red = max(t.red, int(t.stats.get("red") or 0))
    return m


def _substitute(t: TeamNow, off: Optional[PlayerNow], on: Optional[PlayerNow], period: int, minute: float) -> None:
    if off:
        off.on, off.left = False, minute
    if on:
        on.on, on.entered = True, minute
    t.sub_minutes.append((period, minute))


def _windows(subs: list[tuple[int, float]]) -> int:
    """Stoppages used for substitutions. Half-time is free; changes a minute apart are one stoppage."""
    n, prev = 0, None
    for per, mn in sorted(subs):
        if per == 2 and mn <= 45:
            continue
        if prev is None or prev[0] != per or mn - prev[1] > 1:
            n += 1
        prev = (per, mn)
    return n


# ------------------------------------------------------------------ dossier positions
def add_dossier(team: TeamNow, club: Optional[Club]) -> None:
    """Detailed position and squad role from our dossier, only where the name match is unique."""
    if club is None:
        return
    keys: dict[tuple[str, str], list[Any]] = {}
    for sp in club.squad:
        w = norm(sp.name).split()
        if w:
            keys.setdefault((w[0][0], w[-1]), []).append(sp)
    for p in team.players.values():
        w = norm(p.name).split()
        hit = keys.get((w[0][0], w[-1])) if w else None
        if hit and len(hit) == 1 and (p.line is None or LINE_OF.get(hit[0].position) in (p.line, None)):
            p.position, p.role = p.position or hit[0].position, hit[0].role


# ------------------------------------------------------------------ report
def live_input(m: MatchNow, strengths: Optional[dict[str, tuple[float, float]]] = None) -> Optional[LiveInput]:
    if m.period is None:
        return None
    sides = []
    for key, t in (("home", m.home), ("away", m.away)):
        a, d = (strengths or {}).get(key, (0.0, 0.0))
        sh, ot = t.stats.get("shots"), t.stats.get("on_target")
        sides.append(TeamLive(goals=t.goals, shots=sh, on_target=ot, xg=t.stats.get("xg"), red=t.red, attack=a, defence=d))
    return LiveInput(m.period, m.clock, *sides, neutral=m.neutral)


def off_candidates(m: MatchNow, t: TeamNow, opp: TeamNow, limit: int = 3) -> list[dict[str, Any]]:
    if m.period != 2:
        return []
    out = []
    for p in t.on_pitch():
        pr = sub_probability(m.clock, p.line or "", p.yellow, not p.starter, t.goals - opp.goals, len(t.sub_minutes), p.past)
        if pr is None:
            continue
        why = [LINE_TR[p.line]]
        if p.yellow:
            why.append("sarı kartlı")
        if p.rating is not None:
            why.append(f"canlı not {p.rating:.1f}")
        if p.fouls and p.fouls >= 2:
            why.append(f"{p.fouls} faul")
        out.append({"id": p.id, "name": p.name, "line": p.line, "position": p.position, "p": pr, "why": why,
                    "yellow": p.yellow, "fouls": p.fouls, "past": list(p.past)})
    return sorted(out, key=lambda r: (-r["p"], r["name"]))[:limit]


def on_candidates(t: TeamNow, off: dict[str, Any], shift: int = 0, limit: int = 3) -> list[dict[str, Any]]:
    """Bench players who fit the outgoing player's place. ``shift`` = +1 also looks one line further
    forward (chasing the game), -1 one line further back (protecting a lead)."""
    i = "DMF".index(off["line"]) + shift
    want = {off["line"], "DMF"[i] if 0 <= i <= 2 else off["line"]}
    out = []
    for p in t.bench():
        if p.line not in want or (shift < 0 and p.line != off["line"] and p.position == "AM"):
            continue  # an attacking midfielder does not protect a lead
        score, why = 0.0, []
        if off.get("position") and p.position:
            if p.position == off["position"]:
                score, why = 3.0, [f"aynı mevki ({p.position})"]
            elif p.position in POSITION_NEIGHBOURS.get(off["position"], set()):
                score, why = 2.0, [f"yakın mevki ({p.position})"]
        if not why:
            score, why = 1.0, [f"aynı hat ({LINE_TR[p.line]})"] if p.line == off["line"] else [
                f"bir hat {'ileri' if shift > 0 else 'geri'} ({LINE_TR[p.line]})"]
        if shift and p.line != off["line"]:
            score += 1.5
        if p.role == "starter":
            score += 0.5
            why.append("dosyada ilk 11 oyuncusu")
        out.append({"id": p.id, "name": p.name, "line": p.line, "position": p.position, "score": score, "why": why})
    return sorted(out, key=lambda r: (-r["score"], r["name"]))[:limit]


def recent(m: MatchNow, history: Iterable[dict[str, Any]]) -> Optional[dict[str, dict[str, float]]]:
    """Shots, shots on target and corners since about 15 minutes ago, from our own earlier polls."""
    key = _abs_minute(m)
    base = None
    for h in history:
        if key - h["at"] >= RECENT_MIN - 1:
            base = h
    if base is None or key - base["at"] > RECENT_MIN + 5:
        return None
    out = {}
    for s, t in (("home", m.home), ("away", m.away)):
        out[s] = {k: max(0.0, (t.stats.get(k) or 0) - (base["stats"][s].get(k) or 0)) for k in ("shots", "on_target", "corners")}
    return out


def _abs_minute(m: MatchNow) -> float:
    return m.clock + (3 if m.period == 2 else 0)


def remember(m: MatchNow, history: list[dict[str, Any]]) -> None:
    history.append({"at": _abs_minute(m), "stats": {"home": dict(m.home.stats), "away": dict(m.away.stats)}})


def report(m: MatchNow, *, strengths: Optional[dict[str, tuple[float, float]]] = None,
           history: Optional[list[dict[str, Any]]] = None) -> dict[str, Any]:
    x = live_input(m, strengths)
    fc = forecast(x) if x else None
    last = recent(m, history or []) if x else None
    sides = {}
    for key, t, opp in (("home", m.home, m.away), ("away", m.away, m.home)):
        d = t.goals - opp.goals
        shift = 0 if m.period != 2 else 1 if d < 0 and m.clock >= 60 else -1 if d > 0 and m.clock >= 75 else 0
        windows = _windows(t.sub_minutes)
        off = off_candidates(m, t, opp)
        left = max(0, MAX_SUBS - len(t.sub_minutes)) if windows < MAX_WINDOWS else 0
        taken: set[Any] = set()
        for o in off:
            o["in"] = [c for c in on_candidates(t, o, shift) if c["id"] not in taken]
            taken.update(c["id"] for c in o["in"][:1])
        sides[key] = {
            "name": t.name, "goals": t.goals, "coach": t.coach, "formation": t.formation, "red": t.red,
            "stats": {k: v for k, v in t.stats.items()}, "last15": last and last[key],
            "subs_used": len(t.sub_minutes), "windows_used": windows, "subs_left": left,
            "off": off if left else [], "facts": facts(m, t, opp, last and last[key], last and last["away" if key == "home" else "home"]),
        }
    return {
        "fixture": m.fixture, "league": m.league, "kickoff": m.kickoff, "status": m.status,
        "minute": m.minute, "extra": m.extra, "home": sides["home"], "away": sides["away"], "forecast": fc,
        "strength_known": bool(strengths), "events": list(m.events),
        "why_no_forecast": None if fc else "Model yalnızca normal süre için kuruldu (1. ve 2. yarı).",
    }


def facts(m: MatchNow, t: TeamNow, opp: TeamNow, mine: Optional[dict], theirs: Optional[dict]) -> list[dict[str, str]]:
    """Plain observations. They describe the match; the tests gave them no forecasting value."""
    out = []
    if mine and theirs and theirs["shots"] >= 4 and theirs["shots"] >= 2 * max(1, mine["shots"]):
        out.append({"title": "Rakip baskıyı artırdı",
                    "text": f"Son 15 dakikada {opp.name} {theirs['shots']:.0f} şut çekti ({theirs['on_target']:.0f} isabetli), siz {mine['shots']:.0f}."})
    booked = [p for p in t.on_pitch() if p.yellow and p.line in ("D", "M")]
    if booked and m.period == 2:
        out.append({"title": "İkinci sarı riski", "text": "Sarı kartlı savunma ve orta saha: " + ", ".join(p.name for p in booked) + "."})
    if t.red > opp.red:
        out.append({"title": "Bir eksik oynuyorsunuz", "text": "Eğitim verisinde eksik kalan takımın gol hızı yaklaşık "
                    f"%{round((1 - 2.718281828 ** load_model()['variants']['shots']['coef']['red_own']) * 100)} düşüyor."})
    return out
