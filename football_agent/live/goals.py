"""In-play goal forecast: chance of a goal in the next minutes, result and final-score odds.

Each team scores as a Poisson process whose rate depends on the match clock, home advantage,
pre-match strength, the current score, red cards and the shooting so far. The coefficients are
fitted by ``goal_fit.py`` and stored in ``data/goal_model.json`` with their test results.
Inference is plain arithmetic: no third-party package, no randomness."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Optional

MODEL_PATH = Path(__file__).resolve().parent.parent / "data" / "goal_model.json"
BINS = 20  # 0-8: 0-45 by 5 min, 9: first-half stoppage, 10-18: 45-90, 19: second-half stoppage
HT, FT = 9, 19
NEAR_BINS = 3  # shooting so far is allowed a different weight for the next ~15 minutes
STEPS = 5
MAX_GOALS = 7


def bin_of(period: int, minute: float) -> int:
    if period == 1:
        return HT if minute >= 45 else int(minute // 5)
    return FT if minute >= 90 else 10 + max(0, int((minute - 45) // 5))


@dataclass
class TeamLive:
    goals: int = 0
    shots: Optional[int] = None
    on_target: Optional[int] = None
    xg: Optional[float] = None
    red: int = 0
    attack: float = 0.0  # log strength before the match, 0 = league average (see ``strength``)
    defence: float = 0.0  # log goals conceded relative to average; positive = concedes more


@dataclass
class LiveInput:
    period: int  # 1 or 2
    minute: float  # scoreboard minute; stoppage time counts on (45+2 -> 47 with period 1)
    home: TeamLive = field(default_factory=TeamLive)
    away: TeamLive = field(default_factory=TeamLive)
    neutral: bool = False
    stoppage: tuple[Optional[float], Optional[float]] = (None, None)  # announced minutes per half, if known


def strength(scored: float, conceded: float, matches: int, league_avg: float, k: float = 8.0) -> tuple[float, float]:
    """(attack, defence) from results before this match, pulled to the average by ``k`` matches."""
    base = (matches + k) * league_avg
    return (math.log((scored + k * league_avg) / base), math.log((conceded + k * league_avg) / base))


@lru_cache(maxsize=4)
def load_model(path: str = str(MODEL_PATH)) -> dict[str, Any]:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _variant(me: TeamLive, opp: TeamLive) -> str:
    """Shots first (better than xG in the league test), then xG, then score and clock only."""
    if None not in (me.shots, opp.shots, me.on_target, opp.on_target):
        return "shots"
    if None not in (me.xg, opp.xg):
        return "xg"
    return "base"


def form(me: TeamLive, model: dict[str, Any], variant: str, elapsed: float) -> list[float]:
    """Log ratio of the team's shooting so far to the average team at this point, shrunk to 0."""
    def lr(value: float, name: str) -> float:
        curve, k = model["expected"][name], model["shrink"][name]
        i = min(int(elapsed), BINS - 1)
        exp = curve[i] + (curve[i + 1] - curve[i]) * (elapsed - i)
        return math.log((value + k) / (exp + k))

    if variant == "xg":
        return [lr(me.xg, "xg")]
    if variant == "shots":
        return [lr(me.shots, "shots"), lr(me.on_target, "on_target")]
    return []


def minutes_left(half: int, played: float, model: dict[str, Any]) -> float:
    """Mean minutes still to come when a half is ``played`` minutes into added time and goes on."""
    row = model["stoppage"]["left"][half]
    i = min(int(played), len(row) - 1)
    return row[i] + (row[min(i + 1, len(row) - 1)] - row[i]) * (min(played, len(row) - 1) - i)


def stoppage(x: LiveInput, model: dict[str, Any]) -> dict[int, float]:
    """Expected stoppage minutes per half: announced if known, else the recent average. Once the clock is
    past 45 or 90, what is left is the average of matches that were still going at that moment."""
    out = {}
    for i, b in enumerate((HT, FT)):
        total = float(x.stoppage[i] or model["stoppage"]["expected"][i])
        played = x.minute - (45 if b == HT else 90)
        if x.period == i + 1 and played > 0:
            left = minutes_left(i, played, model)
            # an announced length still holds, but play runs on a little once it is over
            total = max(total, played + 0.6) if x.stoppage[i] else played + left
        out[b] = total
    return out


def position(x: LiveInput, added: dict[int, float]) -> tuple[int, float]:
    """(current bin, share of it already played)."""
    b = bin_of(x.period, x.minute)
    if b in added:
        return b, max(0.0, x.minute - (45 if b == HT else 90)) / added[b]
    start = (b * 5) if b < HT else 45 + (b - 10) * 5
    return b, max(0.0, min(1.0, (x.minute - start) / 5))


def _static(x: LiveInput, side: int, co: dict[str, Any], model: dict[str, Any], variant: str,
            elapsed: float) -> tuple[float, float]:
    """Log-rate parts that do not change until full time: (next 15 minutes, later)."""
    me, opp = (x.home, x.away) if side == 0 else (x.away, x.home)
    s = co["home"] * (0.0 if x.neutral else (1.0 if side == 0 else 0.0))
    s += co["attack"] * me.attack + co["defence"] * opp.defence
    s += co["red_own"] * min(me.red, 2) + co["red_opp"] * min(opp.red, 2)
    near = far = s
    for i, (a, b) in enumerate(zip(form(me, model, variant, elapsed), form(opp, model, variant, elapsed))):
        near += co["form_own_near"][i] * a + co["form_opp_near"][i] * b
        far += co["form_own_far"][i] * a + co["form_opp_far"][i] * b
    return near, far


def forecast(x: LiveInput, model: Optional[dict[str, Any]] = None, horizon: float = 10.0) -> dict[str, Any]:
    """Probabilities from the current state. ``horizon`` = minutes for the next-goal part."""
    model = model or load_model()
    variant = _variant(x.home, x.away)
    co = model["variants"][variant]["coef"]
    added = stoppage(x, model)
    trained = dict(zip((HT, FT), model["stoppage"]["trained"]))
    longer = {b: math.log(added[b] / trained[b]) for b in added}  # more added time, more goals
    if x.neutral:  # and in tournaments they come faster after 90 minutes; the league seasons show no such thing
        longer[FT] += math.log(model["stoppage"].get("late_goals", 1.0))
    cur, done = position(x, added)
    st = [_static(x, s, co, model, variant, cur + done) for s in (0, 1)]
    lead = {int(k): v for k, v in co["lead"].items()}
    d0 = x.home.goals - x.away.goals

    def rate(side: int, b: int, diff: int, near: bool) -> float:
        d = max(-2, min(2, diff if side == 0 else -diff))
        return math.exp(co["clock"][b] + longer.get(b, 0.0) + lead.get(d, 0.0) + st[side][0 if near else 1])

    # grid of extra goals (home, away) -> probability, advanced in one-minute steps
    grid = {(0, 0): 1.0}
    left_h = horizon
    no_home = no_away = 1.0
    exp_goals = [0.0, 0.0]
    for b in range(cur, BINS):
        share = 1.0 - (done if b == cur else 0.0)
        length = added.get(b, 5.0) * share
        near = b - cur < NEAR_BINS
        for _ in range(STEPS):
            new: dict[tuple[int, int], float] = {}
            for (h, a), p in grid.items():
                lh = rate(0, b, d0 + h - a, near) * share / STEPS
                la = rate(1, b, d0 + h - a, near) * share / STEPS
                ph, pa = 1 - math.exp(-lh), 1 - math.exp(-la)
                exp_goals[0] += p * ph
                exp_goals[1] += p * pa
                for key, q in (((min(h + 1, MAX_GOALS), a), ph * (1 - pa / 2)),
                               ((h, min(a + 1, MAX_GOALS)), pa * (1 - ph / 2)),
                               ((h, a), (1 - ph) * (1 - pa))):
                    new[key] = new.get(key, 0.0) + p * q
            if left_h > 1e-9:  # next-goal window, at the current score
                f = min(1.0, left_h / (length / STEPS))
                lh, la = (rate(s, b, d0, near) * share / STEPS * f for s in (0, 1))
                no_home *= math.exp(-lh)
                no_away *= math.exp(-la)
                left_h -= length / STEPS
            grid = new
    res = {"home": 0.0, "draw": 0.0, "away": 0.0}
    finals: dict[str, float] = {}
    for (h, a), p in grid.items():
        d = d0 + h - a
        res["home" if d > 0 else "away" if d < 0 else "draw"] += p
        finals[f"{x.home.goals + h}-{x.away.goals + a}"] = p
    r = lambda v: round(v, 4)  # noqa: E731
    return {
        "variant": variant,
        "horizon_min": horizon,
        "goal_next": {"any": r(1 - no_home * no_away), "home": r(1 - no_home), "away": r(1 - no_away)},
        "result": {k: r(v) for k, v in res.items()},
        "another_goal": r(1 - grid[(0, 0)]),
        "scores_again": {"home": r(1 - sum(p for (h, _), p in grid.items() if not h)),
                         "away": r(1 - sum(p for (_, a), p in grid.items() if not a))},
        "expected_more_goals": {"home": r(exp_goals[0]), "away": r(exp_goals[1])},
        "final_scores": [{"score": k, "p": r(v)} for k, v in sorted(finals.items(), key=lambda t: -t[1])[:5]],
        "grid": [[x.home.goals + h, x.away.goals + a, r(p)] for (h, a), p in sorted(grid.items()) if p >= 0.0005],
    }


def after_goal(x: LiveInput, side: str) -> LiveInput:
    """The same moment with one more goal for ``side`` ("home" or "away"), counted as a shot on target."""
    t = getattr(x, side)
    plus = {k: getattr(t, k) + 1 for k in ("goals", "shots", "on_target") if getattr(t, k) is not None}
    return replace(x, **{side: replace(t, **plus)})


def if_goal(x: LiveInput, model: Optional[dict[str, Any]] = None) -> dict[str, list[float]]:
    """Result odds [home, draw, away] right after a goal for either side. Tested on real goals: see
    ``goal_what_if`` in reports/live_facts.json."""
    return {s: list(forecast(after_goal(x, s), model)["result"].values()) for s in ("home", "away")}


# ------------------------------------------------------------------ who coaches take off
def sub_features(c: int, line: str, yellow: bool, entered: bool, lead: int, used: int,
                 past: tuple[int, int] = (0, 0)) -> list[float]:
    """Feature row shared by the fit and the live use. ``c`` = bin (10 = half-time ... 18 = 85').
    ``past`` = (recent starts, how often he was taken off in them)."""
    d = max(-1, min(1, lead))
    c = max(10, min(18, c))
    row = [1.0 if c == i else 0.0 for i in range(10, 19)] + [float(line == "D"), float(line == "M")]
    row += [float(yellow), float(entered), used / 5]
    row += [float(d == v and line == ln) for v in (-1, 1) for ln in "DMF"]
    row.append((past[1] + 1) / (past[0] + 2) - 0.5 if past[0] else 0.0)
    return row


MAX_SUBS, MAX_WINDOWS = 5, 3


def windows(subs: Iterable[tuple[int, float]]) -> int:
    """Stoppages used for substitutions. Half-time is free; changes a minute apart are one stoppage."""
    n, prev = 0, None
    for per, mn in sorted(subs):
        if per == 2 and mn <= 45:
            continue
        if prev is None or prev[0] != per or mn - prev[1] > 1:
            n += 1
        prev = (per, mn)
    return n


def can_change(subs: list[tuple[int, float]], half_time: bool = False) -> bool:
    """Has a team with these changes one left?"""
    return len(subs) < MAX_SUBS and (half_time or windows(subs) < MAX_WINDOWS)


def less_time(p: float, minute: float, model: dict[str, Any]) -> float:
    """The fit stops at 85 minutes. After that a change gets rarer every minute: scale the chance at 85 by the
    share of the changes after 85 that still came at this moment (1, then down towards 0)."""
    row, k = model["substitution"].get("late") or [1.0], max(0.0, minute - 85)
    i = min(int(k), len(row) - 1)
    share = row[i] + (row[min(i + 1, len(row) - 1)] - row[i]) * (min(k, len(row) - 1) - i)
    return 1 - (1 - p) ** share


def sub_probability(minute: float, line: str, yellow: bool, entered: bool, lead: int, used: int,
                    past: tuple[int, int] = (0, 0), model: Optional[dict[str, Any]] = None) -> Optional[float]:
    """How often coaches took off such a player within 15 minutes (second half only)."""
    model = model or load_model()
    if minute < 45 or line not in ("D", "M", "F"):
        return None
    z = sum(a * b for a, b in zip(model["substitution"]["coef"],
                                  sub_features(bin_of(2, minute), line, yellow, entered, lead, used, past)))
    return round(less_time(1 / (1 + math.exp(-z)), minute, model), 4)
