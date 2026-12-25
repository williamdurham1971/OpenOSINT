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
from .facts import goal_before_end, off_before_end, scorer_shares
from .goals import (
    MAX_SUBS,
    LiveInput,
    TeamLive,
    can_change,
    forecast,
    if_goal,
    load_model,
    sub_probability,
    windows,
)

LINE_OF = {"GK": "G", "CB": "D", "LB": "D", "RB": "D", "DM": "M", "CM": "M", "AM": "M",
           "LW": "F", "RW": "F", "ST": "F"}
LINE_TR = {"G": "kaleci", "D": "savunma", "M": "orta saha", "F": "hücum"}
RECENT_MIN = 15
JUST_NOW = 2  # minutes after a change that may still belong to the same stoppage


COUNTS = ("passes", "key_passes", "shots", "on_target", "goals", "assists", "dribbles", "tackles", "interceptions",
          "fouls", "fouled")


def minute_label(half: int, at: float) -> str:
    """Scoreboard minute as broadcasts write it: 45+7′, not 52′."""
    full = 45 * half
    return f"{full}+{at - full:.0f}′" if at > full else f"{at:.0f}′"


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
    past: tuple[int, int] = (0, 0)  # recent starts, taken off in how many of them (injuries aside where known)
    past_out: Optional[int] = None  # the same with injuries, for the sentence on the page
    before: tuple[int, int] = (0, 0)  # as ``past``, over every earlier match we know of him
    assumed: bool = False  # his line is only a guess: like the man he replaced
    came_on: int = 0  # recent matches he entered as a substitute
    count: dict[str, float] = field(default_factory=dict)  # his own numbers in this match, see COUNTS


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

    def subs_left(self, half_time: bool = False) -> int:
        """Changes still possible. A change at half-time needs no stoppage of its own."""
        return MAX_SUBS - len(self.sub_minutes) if can_change(self.sub_minutes, half_time) else 0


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
    knockout: bool = False  # level after 90 minutes means extra time
    after: Optional[dict[str, Any]] = None  # extra time and shoot-out result, once 90 minutes did not decide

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


_PLAYER = {"passes": ("passes", "total"), "key_passes": ("passes", "key"), "shots": ("shots", "total"), "on_target": ("shots", "on"),
           "goals": ("goals", "total"), "assists": ("goals", "assists"), "dribbles": ("dribbles", "success"),
           "tackles": ("tackles", "total"), "interceptions": ("tackles", "interceptions"),
           "fouls": ("fouls", "committed"), "fouled": ("fouls", "drawn")}
_KNOCKOUT = ("final", "round of", "knockout", "1/8", "play-off", "3rd place")
# national-team tournaments have no home side (names as the feed writes them, from its documentation)
_TOURNAMENTS = {"world cup", "euro championship", "copa america", "africa cup of nations", "asian cup", "concacaf gold cup"}


def _neutral(league: dict[str, Any]) -> bool:
    return str(league.get("name") or "").lower() in _TOURNAMENTS or str(league.get("round") or "").lower() == "final"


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
                    p.count = {k: v for k, v in ((k, _num((s0.get(a) or {}).get(b))) for k, (a, b) in _PLAYER.items()) if v is not None}
        sides.append(t)
    m = MatchNow(fx["id"], st.get("short") or "?", float(st.get("elapsed") or 0), st.get("extra"), *sides,
                 league=(item.get("league") or {}).get("name"), kickoff=fx.get("date"),
                 neutral=_neutral(item.get("league") or {}),
                 knockout=any(k in str((item.get("league") or {}).get("round") or "").lower() for k in _KNOCKOUT))
    score = item.get("score") or {}
    pens, ninety = score.get("penalty") or {}, score.get("fulltime") or {}
    if m.status in ("ET", "BT", "P", "AET", "PEN"):
        shot = m.status in ("P", "PEN") and pens.get("home") is not None and pens.get("away") is not None
        m.after = {"score": [goals.get("home"), goals.get("away")],
                   "pens": [pens["home"], pens["away"]] if shot else None,
                   "ninety": [ninety.get("home"), ninety.get("away")] if ninety.get("home") is not None else None}
    carded = set()  # teams with a sending-off among the events
    for e in item.get("events") or []:
        t = next((x for x in sides if x.id == (e.get("team") or {}).get("id")), None)
        if t is None:
            continue
        el, ex = (e.get("time") or {}).get("elapsed") or 0, (e.get("time") or {}).get("extra") or 0
        kind, detail = str(e.get("type") or "").lower(), str(e.get("detail") or "")
        if "shootout" in str(e.get("comments") or "").lower().replace("-", ""):
            continue  # kicks after extra time are not goals of the match
        minute, half, label = el + ex, 1 if el <= 45 else 2, f"{el}+{ex}′" if ex else f"{el}′"
        if kind == "subst" and not ex and el in (45, 46):  # made during the break, whichever way it is written
            minute, half, label = 45, 2, "Devre"
        when = {"minute": minute, "half": half, "at": minute, "label": label, "team": t.name, **({"et": True} if el > 90 else {})}
        a, b = (e.get("player") or {}), (e.get("assist") or {})
        if kind == "subst":
            pa, pb = t.players.get(a.get("id")), t.players.get(b.get("id"))
            # which of the two fields holds the player coming on is not documented clearly: use the pitch
            a_off = pa.on if pa else not pb.on if pb else None
            off, on, x, y = (pa, pb, a, b) if a_off else (pb, pa, b, a)
            _substitute(t, off, on, half, minute, counts=el <= 90)
            sub = {**when, "type": "sub", "off": off.name if off else x.get("name"), "on": on.name if on else y.get("name"),
                   "off_id": x.get("id"), "on_id": y.get("id")}
            if a_off is None:  # no line-up: we have two names, but not who came on
                sub.update(off=None, on=None, off_id=None, on_id=None, names=[n for n in (a.get("name"), b.get("name")) if n])
            m.events.append(sub)
        elif kind == "card":
            p = t.players.get(a.get("id"))
            is_red = "red" in detail.lower() or "second yellow" in detail.lower()
            # a card for the coach or a man on the bench leaves nobody short; without line-ups we cannot tell
            short = is_red and (p.on if p else not t.players)
            if p:
                p.yellow, p.red = p.yellow or not is_red, p.red or is_red
                p.on = p.on and not is_red
            t.red += short
            if is_red:
                carded.add(t.id)
            m.events.append({**when, "type": "red" if is_red else "yellow", "player": a.get("name"), "pid": a.get("id"),
                             **({"bench": True} if is_red and not short else {})})
        elif kind == "goal" and "missed" not in detail.lower():
            m.events.append({**when, "type": "goal", "player": a.get("name"), "pid": a.get("id"), "detail": detail})
        elif kind == "var" and "goal" in detail.lower() and ("cancel" in detail.lower() or "disallow" in detail.lower()):
            m.events.append({**when, "type": "var", "player": a.get("name"), "pid": a.get("id"), "detail": detail})
    for t in sides:  # a sending-off that has no event row yet still counts
        if t.id not in carded:
            t.red = max(t.red, int(t.stats.get("red") or 0))
    return m


def _substitute(t: TeamNow, off: Optional[PlayerNow], on: Optional[PlayerNow], period: int, minute: float, counts: bool = True) -> None:
    if off:
        off.on, off.left = False, minute
    if on:
        on.on, on.entered = True, minute
        if on.line is None and off:  # nothing known about him: assume like for like, as the fit does
            on.line, on.assumed = off.line, True
    if counts:  # changes in extra time have an allowance of their own
        t.sub_minutes.append((period, minute))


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


def off_candidates(m: MatchNow, t: TeamNow, opp: TeamNow, limit: int = 5) -> list[dict[str, Any]]:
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
                    "yellow": p.yellow, "fouls": p.fouls, "past": list(p.past), "past_out": p.past_out, "before": list(p.before)})
    return sorted(out, key=lambda r: (-r["p"], r["name"]))[:limit]


def on_candidates(t: TeamNow, off: dict[str, Any], shift: int = 0, limit: int = 3) -> list[dict[str, Any]]:
    """Bench players who fit the outgoing player's place. ``shift`` = +1 also looks one line further
    forward (chasing the game), -1 one line further back (protecting a lead). ``tied`` marks everybody who
    fits as well as the first: we cannot tell them apart, only that one of them came on more often lately."""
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
        out.append({"id": p.id, "name": p.name, "line": p.line, "position": p.position, "score": score, "why": why,
                    "came_on": p.came_on, "starts": p.before[0]})
    out = sorted(out, key=lambda r: (-r["score"], -r["came_on"], -r["starts"], str(r["id"])))[:limit]
    return [{**r, "tied": r["score"] == out[0]["score"]} for r in out]


def share_out(off: list[dict[str, Any]]) -> None:
    """Who comes on for whom, in the order of the list: a name proposed for one man is not proposed for the next."""
    taken: set[Any] = set()
    for o in off:
        free = [c for c in o["fits"] if c["id"] not in taken][:3]
        o["in"] = [{**c, "tied": c["score"] == free[0]["score"]} for c in free]
        taken.update(c["id"] for c in o["in"][:2] if c["tied"])


def recent(m: MatchNow, history: Iterable[dict[str, Any]]) -> Optional[dict[str, dict[str, float]]]:
    """Shots, shots on target and corners since about 15 minutes ago, from our own earlier polls. Nothing when a
    count was missing then or is missing now: an unknown count is not a zero."""
    history = list(history)
    first = max((h["clock"] for h in history if h["period"] == 1), default=0)
    added = first - 45 if first > 45 else 3  # how long the first half really ran over; 3 minutes when we did not see it

    def minute(period: Optional[int], clock: float) -> float:
        return clock + (added if period == 2 else 0)

    key, base = minute(m.period, m.clock), None
    for h in history:
        if key - minute(h["period"], h["clock"]) >= RECENT_MIN and all(h["stats"][s].get("shots") is not None for s in ("home", "away")):
            base = h
    if base is None or key - minute(base["period"], base["clock"]) > RECENT_MIN + 5 or any(t.stats.get("shots") is None for t in (m.home, m.away)):
        return None
    out = {}
    for s, t in (("home", m.home), ("away", m.away)):
        out[s] = {k: max(0.0, (t.stats.get(k) or 0) - (base["stats"][s].get(k) or 0)) for k in ("shots", "on_target", "corners")}
    return out


def remember(m: MatchNow, history: list[dict[str, Any]]) -> None:
    history.append({"period": m.period, "clock": m.clock, "stats": {"home": dict(m.home.stats), "away": dict(m.away.stats)}})


def just_changed(m: MatchNow, t: TeamNow) -> bool:
    """The team's last change is so fresh that play may not have gone on yet."""
    per, minute = max(t.sub_minutes, default=(0, 0))
    return per == m.period and m.clock - minute <= JUST_NOW


def squad(m: MatchNow, t: TeamNow, opp: TeamNow, more: Optional[float]) -> list[dict[str, Any]]:
    """Every player of the match-day squad. From half-time on also the two tested chances for those on the
    pitch: ``off`` = is taken off before full time, ``goal`` = scores before full time."""
    second = m.period == 2 and more is not None
    now = m.clock + (3 if m.period == 2 else 0)
    counted = any(p.count for p in t.players.values())  # a feed without player totals says nothing about shots
    left = t.subs_left(m.status == "HT")
    off = {p.id: off_before_end(m.clock, p.line or "", p.yellow, not p.starter, t.goals - opp.goals, len(t.sub_minutes), p.past)
           for p in t.on_pitch()} if second and left else {}
    many = sum(v for v in off.values() if v)
    if many > left:  # each chance looks at one man alone; together they cannot be more than the changes left
        off = {k: v and round(v * left / many, 4) for k, v in off.items()}
    # in the stoppage of the last change more men may go off: neither a chance nor a zero would be true
    open_end = not left and len(t.sub_minutes) < MAX_SUBS and just_changed(m, t)
    on_for = {p.id: now - ((p.entered or 0) + (3 if (p.entered or 0) >= 45 else 0)) for p in t.on_pitch()}
    share = scorer_shares([(p.id, p.line or "", (p.shots or 0) if counted else None, on_for[p.id]) for p in t.on_pitch()]) if second else {}
    out = []
    for p in t.players.values():
        row = {"id": p.id, "name": p.name, "line": p.line, "starter": p.starter, "on": p.on, "entered": p.entered,
               "left": p.left, "yellow": p.yellow, "red": p.red, "rating": p.rating, "count": dict(p.count)}
        if p.on and p.id in share:
            row["off"] = off.get(p.id) if left else None if open_end else 0.0
            row["goal"] = goal_before_end(more, share[p.id], row["off"])
        if p.assumed:
            row["assumed"] = True
        out.append(row)
    return out


def report(m: MatchNow, *, strengths: Optional[dict[str, tuple[float, float]]] = None,
           history: Optional[list[dict[str, Any]]] = None) -> dict[str, Any]:
    x = live_input(m, strengths)
    fc = forecast(x) if x else None
    if fc:
        fc["if_goal"] = if_goal(x)
    last = recent(m, history or []) if x else None
    sides = {}
    for key, t, opp in (("home", m.home, m.away), ("away", m.away, m.home)):
        d = t.goals - opp.goals
        # a goal down from the hour on coaches look one line forward; protecting a lead one line back, but only a
        # lead of one goal (from 75' on in 30% of such changes, at two goals in 10%)
        shift = 0 if m.period != 2 else 1 if d < 0 and m.clock >= 60 else -1 if d == 1 and m.clock >= 75 else 0
        off = off_candidates(m, t, opp)
        left = t.subs_left(m.status == "HT")
        men = squad(m, t, opp, fc and fc["expected_more_goals"][key])
        to_end = {p["id"]: p.get("off") for p in men}
        for o in off:
            o["p_end"] = to_end.get(o["id"])
            # nobody on the bench for his line: the next line forward, then back
            o["fits"] = next((f for f in (on_candidates(t, o, s, limit=9) for s in dict.fromkeys((shift, 1, -1))) if f), [])
        share_out(off)
        sides[key] = {
            "name": t.name, "goals": t.goals, "coach": t.coach, "formation": t.formation, "red": t.red,
            "stats": {k: v for k, v in t.stats.items()}, "last15": last and last[key],
            "subs_used": len(t.sub_minutes), "windows_used": windows(t.sub_minutes), "subs_left": left,
            "off": off if left else [], "facts": facts(m, t, opp, last and last[key], last and last["away" if key == "home" else "home"]),
            "squad": men,
        }
    return {
        "fixture": m.fixture, "league": m.league, "kickoff": m.kickoff, "status": m.status,
        "minute": m.minute, "extra": m.extra, "home": sides["home"], "away": sides["away"], "forecast": fc,
        "knockout": m.knockout, "neutral": m.neutral, "after": m.after, "strength_known": bool(strengths), "events": list(m.events),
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
