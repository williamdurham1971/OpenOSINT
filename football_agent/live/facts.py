"""What happened in real matches in the same situation, and two small player models for the live page.

* counts: how teams ended from a given minute and score, how many changes they had made, what a red card did
* ``off_before_end``: chance that a player is taken off before full time (what coaches do, not what works)
* ``scorer_shares``: if this team scores, how likely is each player on the pitch to be the scorer

Everything is counted or fitted by ``run`` below (``uv run --with numpy python -m football_agent live-facts``)
from the compact match timelines; ``data/live_facts.json`` holds the numbers, ``reports/live_facts.json`` the
tests. Player models are tested on tournaments they were not fitted on. Regulation time only."""

from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Optional

from .goals import (
    LiveInput,
    TeamLive,
    bin_of,
    can_change,
    forecast,
    if_goal,
    less_time,
    load_model,
    sub_features,
)

DATA = Path(__file__).resolve().parent.parent / "data" / "live_facts.json"
REPORT = Path(__file__).resolve().parent.parent / "reports" / "live_facts.json"
MARKS = tuple(range(5, 95, 5))
PLAYER_MARKS = tuple(range(45, 90, 5))
USUAL_SHOTS = {"D": 0.6, "M": 1.2, "F": 2.5}  # rough shots per 90 minutes by line, only scales the ratio


@lru_cache(maxsize=2)
def load_facts(path: str = str(DATA)) -> dict[str, Any]:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


# ------------------------------------------------------------------ live use (no numpy)
def off_before_end(minute: float, line: str, yellow: bool, entered: bool, lead: int, used: int,
                   past: tuple[int, int] = (0, 0), facts: Optional[dict[str, Any]] = None) -> Optional[float]:
    """Chance that the coach takes such a player off before full time (second half only; injuries aside)."""
    if minute < 45 or line not in ("D", "M", "F"):
        return None
    coef = (facts or load_facts())["players"]["off"]["coef"]
    z = sum(a * b for a, b in zip(coef, sub_features(bin_of(2, minute), line, yellow, entered, lead, used, past)))
    return round(less_time(1 / (1 + math.exp(-z)), minute, load_model()), 4)


def scorer_shares(players: Iterable[tuple[Any, str, Optional[int], float]], facts: Optional[dict[str, Any]] = None) -> dict[Any, float]:
    """(id, line, shots so far or None if unknown, minutes on the pitch) of the outfield players -> share of the
    team's next goal."""
    m = (facts or load_facts())["players"]["scorer"]
    w = {pid: math.exp(m["line"][ln] + m["shots"] * _shot_ratio(ln, shots, on))
         for pid, ln, shots, on in players if ln in USUAL_SHOTS}
    total = sum(w.values())
    return {k: v / total for k, v in w.items()} if total else {}


def _shot_ratio(line: str, shots: Optional[float], on: float) -> float:
    if shots is None:
        return 0.0
    return math.log((shots + 1) / (max(1.0, on) / 90 * USUAL_SHOTS[line] + 1))


def goal_before_end(expected_goals: float, share: float, off: Optional[float]) -> float:
    """Chance to score before full time. A player who may be taken off gets half of the lost minutes back."""
    return round(1 - math.exp(-expected_goals * share * (1 - 0.5 * (off or 0.0))), 4)


# ------------------------------------------------------------------ counting
def _before(row: list[Any], minute: float) -> bool:
    """Did this row happen before the scoreboard minute (45 and later = second half)?"""
    return row[1] < minute if row[0] == 1 and minute < 45 else row[0] == 1 or (minute >= 45 and row[1] < minute)


def score_at(m: dict[str, Any], minute: float) -> list[int]:
    g = [0, 0]
    for r in m["rows"]:
        if r[3] in ("goal", "own_goal") and _before(r, minute):
            g[r[2]] += 1
    return g


def at_ninety(m: dict[str, Any]) -> list[int]:
    """Score after regulation time. ``ft`` is not used: in cup matches it includes extra time."""
    g = [0, 0]
    for r in m["rows"]:
        if r[3] in ("goal", "own_goal"):
            g[r[2]] += 1
    return g


def team_states(m: dict[str, Any], when: tuple[int, float]) -> list[TeamLive]:
    """Both teams just before (period, minute)."""
    t = [TeamLive(0, 0, 0, 0.0), TeamLive(0, 0, 0, 0.0)]
    for r in m["rows"]:
        if (r[0], r[1]) >= when:
            break
        s = t[r[2]]
        if r[3] in ("goal", "own_goal"):
            s.goals += 1
        if r[3] in ("goal", "shot"):
            s.shots, s.on_target, s.xg = s.shots + 1, s.on_target + r[5], s.xg + r[4]
        if r[3] == "red":
            s.red += 1
    return t


def _sign(v: float) -> int:
    return (v > 0) - (v < 0)


def count_states(leagues: list[dict], cups: list[dict]) -> dict[str, Any]:
    neutral, home, red = {}, {}, {k: [0, 0, 0, 0] for k in ("behind", "level", "ahead")}
    for mn in MARKS:
        for m in leagues + cups:
            g, last = score_at(m, mn), at_ninety(m)
            d, end = g[0] - g[1], _sign(last[0] - last[1])
            side = _sign(d) or 1
            row = neutral.setdefault(f"{mn}:{min(3, abs(d))}", [0, 0, 0, 0])
            row[0] += 1
            row[{1: 1, 0: 2, -1: 3}[end * side]] += 1
        for m in leagues:
            g, last = score_at(m, mn), at_ninety(m)
            end = _sign(last[0] - last[1])
            row = home.setdefault(f"{mn}:{max(-3, min(3, g[0] - g[1]))}", [0, 0, 0, 0])
            row[0] += 1
            row[{1: 1, 0: 2, -1: 3}[end]] += 1
    for m in leagues + cups:
        first = next((r for r in m["rows"] if r[3] == "red"), None)
        if first is None:
            continue
        t = team_states(m, (first[0], first[1]))
        s, last = first[2], at_ninety(m)
        d, end = t[s].goals - t[1 - s].goals, _sign(last[s] - last[1 - s])
        if abs(d) <= 1:
            row = red["behind" if d < 0 else "ahead" if d > 0 else "level"]
            row[0] += 1
            row[{1: 1, 0: 2, -1: 3}[end]] += 1
    return {"state": neutral, "state_home": home, "red": red}


def count_half_time_shots(matches: list[dict]) -> dict[str, list[float]]:
    """Did the side with more shots at half-time score after the break? [sides, share] by shot difference."""
    got: dict[str, list[bool]] = {"level": [], "ahead_4": []}
    for m in matches:
        t = team_states(m, (2, 45))
        for s in (0, 1):
            d = t[s].shots - t[1 - s].shots
            key = "level" if abs(d) <= 3 else "ahead_4" if d >= 4 else None
            if key:
                got[key].append(any(r[0] == 2 and r[2] == s and r[3] in ("goal", "own_goal") for r in m["rows"]))
    return {k: [len(v), round(sum(v) / len(v), 3)] for k, v in got.items()}


def count_changes(five: list[dict]) -> dict[str, Any]:
    """minute:state of the team (-1 behind, 0 level, 1 ahead) -> [teams, mean number of changes made]."""
    out = {}
    for mn in range(45, 95, 5):
        got = defaultdict(list)
        for m in five:
            g = score_at(m, mn)
            for s in (0, 1):
                used = sum(1 for r in m["rows"] if r[3] == "sub" and r[2] == s and _before(r, mn))
                got[_sign(g[s] - g[1 - s])].append(used)
        out.update({f"{mn}:{k}": [len(v), round(sum(v) / len(v), 1)] for k, v in sorted(got.items())})
    return out


def _side_subs(m: dict[str, Any], side: int) -> list[tuple[int, float]]:
    return [(r[0], r[1]) for r in m["rows"] if r[3] == "sub" and r[2] == side]


def count_soon(five: list[dict]) -> dict[str, Any]:
    """Teams that can still change somebody -> [teams, how many did]. ``soon``: within 15 minutes of a minute of the
    second half (45 = just after the break), by the state of the team; ``half_time_changes``: at the break;
    ``added_time_changes``: from 90+k on, k = 0, 1, ..."""
    soon, brk, added = {}, {"behind": [0, 0], "level": [0, 0], "ahead": [0, 0]}, []
    for mn in range(45, 90, 5):
        for m in five:
            g = score_at(m, mn)
            for s in (0, 1):
                d, subs, when = _sign(g[s] - g[1 - s]), _side_subs(m, s), (2, mn if mn > 45 else 45.01)
                if can_change([x for x in subs if x < when]):
                    row = soon.setdefault(f"{mn}:{d}", [0, 0])
                    row[0] += 1
                    row[1] += any(when <= x < (2, mn + 15) for x in subs)
                if mn == 45 and can_change([x for x in subs if x[0] == 1], True):
                    row = brk[("level", "ahead", "behind")[d]]
                    row[0] += 1
                    row[1] += any(x[0] == 2 and x[1] <= 45 for x in subs)
    for k in range(10):
        open_ = [_side_subs(m, s) for m in five if m["end"][1] > 90 + k for s in (0, 1)]
        open_ = [subs for subs in open_ if can_change([x for x in subs if x < (2, 90 + k)])]
        if len(open_) < 30:
            break
        added.append([len(open_), sum(any(x >= (2, 90 + k) for x in subs) for subs in open_)])
    return {"soon": soon, "half_time_changes": brk, "added_time_changes": added}


def count_chase(five: list[dict]) -> list[int]:
    """Men taken off from 75' on by teams that were behind (injuries aside) -> [men, how many were defenders]."""
    n = [0, 0]
    for m in five:
        p = _Pitch(m, {})
        for r in m["rows"]:
            if r[3] == "sub" and r[0] == 2 and r[1] >= 75 and r[7] != "Injury" and r[4] in p.on:
                g = score_at(m, r[1])
                if g[r[2]] < g[1 - r[2]] and p.on[r[4]][1] in USUAL_SHOTS:
                    n[0] += 1
                    n[1] += p.on[r[4]][1] == "D"
            p.feed(r)
    return n


# ------------------------------------------------------------------ player rows
def _usual_lines(matches: list[dict]) -> list[dict[Any, str]]:
    """For each match: line of the players in it, as they started most often in earlier matches."""
    seen: dict[Any, Counter] = defaultdict(Counter)
    out = []
    for m in matches:
        ids = [pid for _, pid, _ in m["xi"]] + [r[5] for r in m["rows"] if r[3] == "sub"]
        out.append({pid: seen[pid].most_common(1)[0][0] for pid in ids if seen.get(pid)})
        for _, pid, ln in m["xi"]:
            if ln != "?":
                seen[pid][ln] += 1
    return out


class _Pitch:
    """Who is on the pitch, replayed from the compact rows. Second-half times get 3 minutes for stoppage."""

    def __init__(self, m: dict[str, Any], usual: dict[Any, str]):
        self.usual = usual
        self.on = {pid: (s, ln, 0.0, False) for s, pid, ln in m["xi"]}
        self.shots: Counter = Counter()
        self.yellow: set = set()
        self.used = [0, 0]

    @staticmethod
    def time(period: int, minute: float) -> float:
        return minute + (3 if period == 2 else 0)

    def feed(self, r: list[Any]) -> None:
        if r[3] in ("goal", "shot"):
            self.shots[r[7]] += 1
        elif r[3] == "sub":
            old = self.on.pop(r[4], None)
            like = old[1] if old else r[6]
            ln = self.usual.get(r[5], like)
            self.on[r[5]] = (r[2], ln if ln in USUAL_SHOTS or ln == "G" else like, self.time(r[0], r[1]), True)
            self.used[r[2]] += 1
        elif r[3] == "yellow":
            self.yellow.add(r[4])
        elif r[3] == "red":
            self.on.pop(r[4], None)

    def outfield(self, side: int) -> list[tuple[Any, tuple]]:
        return [(p, v) for p, v in self.on.items() if v[0] == side and v[1] in USUAL_SHOTS]


def _goal_cases(groups: dict[str, list[dict]]) -> list[tuple[Any, list[list[float]], int]]:
    """Per goal: features of the scorer's team-mates on the pitch and which of them scored."""
    out = []
    for ms in groups.values():
        for m, usual in zip(ms, _usual_lines(ms)):
            p = _Pitch(m, usual)
            for r in m["rows"]:
                if r[3] == "goal":
                    mates = p.outfield(r[2])
                    who = [i for i, (pid, _) in enumerate(mates) if pid == r[7]]
                    if who:
                        now = p.time(r[0], r[1])
                        out.append((m["id"], [[float(v[1] == "M"), float(v[1] == "F"), _shot_ratio(v[1], p.shots[pid], now - v[2])]
                                              for pid, v in mates], who[0]))
                p.feed(r)
    return out


def _conditional_logit(cases):
    import numpy as np

    Z = [(np.array(X), y) for _, X, y in cases]
    w = np.zeros(3)
    for _ in range(25):
        g, H = -1e-3 * w, 1e-3 * np.eye(3)
        for X, y in Z:
            p = np.exp(X @ w)
            p /= p.sum()
            mu = p @ X
            g += X[y] - mu
            H += (X * p[:, None]).T @ X - np.outer(mu, mu)
        step = np.linalg.solve(H, g)
        w += step
        if abs(step).max() < 1e-8:
            break
    return w


def _boot(values, clusters, seed: int = 5, n: int = 2000) -> list[float]:
    """95% interval of a mean, resampling whole matches."""
    import numpy as np

    rng = np.random.default_rng(seed)
    _, inv = np.unique(clusters, return_inverse=True)
    k = inv.max() + 1
    s, c = np.bincount(inv, values, k), np.bincount(inv, minlength=k).astype(float)
    b = rng.integers(0, k, (n, k))
    r = s[b].sum(1) / c[b].sum(1)
    return [round(float(v), 4) for v in np.percentile(r, [2.5, 97.5])]


def _player_rows(name: str, ms: list[dict], shares_model: dict[str, Any]) -> list[tuple]:
    from .goal_fit import past_starts

    usual, history, out = _usual_lines(ms), past_starts(ms), []
    for i, m in enumerate(ms):
        for mn in PLAYER_MARKS:
            p = _Pitch(m, usual[i])
            for r in m["rows"]:
                if _before(r, mn):
                    p.feed(r)
            rest = [r for r in m["rows"] if not _before(r, mn)]
            off = {r[4] for r in rest if r[3] == "sub" and r[7] != "Injury"}
            hurt = {r[4] for r in rest if r[3] == "sub" and r[7] == "Injury"}
            scored = {r[7] for r in rest if r[3] == "goal"}
            t = team_states(m, (2, mn))
            more = forecast(LiveInput(2, mn, *t, neutral=True))["expected_more_goals"]
            for s, key in ((0, "home"), (1, "away")):
                if not can_change([x for x in _side_subs(m, s) if x < (2, mn)], mn == 45):
                    continue  # nobody can be taken off any more; the page prints 0 then
                mates = p.outfield(s)
                share = scorer_shares([(pid, v[1], p.shots[pid], mn + 3 - v[2]) for pid, v in mates], shares_model)
                for pid, v in mates:
                    if pid in hurt:
                        continue
                    x = sub_features(bin_of(2, mn), v[1], pid in p.yellow, v[3], t[s].goals - t[1 - s].goals, p.used[s],
                                     history[i].get(pid, (0, 0)))
                    out.append((m["id"], x, pid in off, share[pid], more[key], pid in scored, (m["id"], mn, s)))
    return out


# ------------------------------------------------------------------ tests of the goal model that need single minutes
def _test_goal_what_if(cups: list[dict]) -> dict[str, Any]:
    """Odds with one more goal, computed just before each real goal, against how the match ended."""
    said, won, drew_said, drew, clusters = [], [], [], [], []
    for m in cups:
        last = at_ninety(m)
        for r in m["rows"]:
            if r[3] not in ("goal", "own_goal"):
                continue
            s = r[2]
            o = if_goal(LiveInput(r[0], r[1], *team_states(m, (r[0], r[1])), neutral=True))["home" if s == 0 else "away"]
            said.append(o[0 if s == 0 else 2])
            drew_said.append(o[1])
            won.append(last[s] > last[1 - s])
            drew.append(last[0] == last[1])
            clusters.append(m["id"])
    n = len(said)
    return {"goals": n, "said_scorer_wins": round(sum(said) / n, 3), "happened": round(sum(won) / n, 3),
            "said_draw": round(sum(drew_said) / n, 3), "happened_draw": round(sum(drew) / n, 3),
            "difference_ci": _boot([a - b for a, b in zip(won, said)], clusters)}


def _test_added_time(cups: dict[str, list[dict]]) -> dict[str, Any]:
    """Every minute of second-half added time that was really played: this model against the earlier rule
    (a fixed length, a tenth of it kept open, no late-goal factor). Minutes left and the late-goal factor
    come from the other five tournaments."""
    from .goal_fit import late_factor, late_goals, left_in_added_time, mean_added, table

    model = load_model()
    plain = {**model, "stoppage": {**model["stoppage"], "late_goals": 1.0}}
    tabs, late = {k: table(v, False) for k, v in cups.items()}, {k: late_goals(v, plain) for k, v in cups.items()}
    rows = []
    for name, ms in cups.items():
        others = [t for k, t in tabs.items() if k != name]
        added = {**plain["stoppage"], "expected": mean_added(others), "left": left_in_added_time(others)}
        old = {**model, "stoppage": added}
        new = {**model, "stoppage": {**added, "late_goals": late_factor(v for k, v in late.items() if k != name)}}
        for m in ms:
            last = at_ninety(m)
            y = _sign(last[0] - last[1])
            for k in range(1, 12):
                if m["end"][1] <= 90 + k:
                    break
                t = team_states(m, (2, 90 + k))
                x = LiveInput(2, 90 + k, *t, neutral=True)
                length = new["stoppage"]["expected"][1]
                # the earlier rule, written as an announced length
                old_x = LiveInput(2, 90 + k, *t, neutral=True, stoppage=(None, k + max(0.1 * length, length - k)))
                more = any(r[3] in ("goal", "own_goal") and (r[0], r[1]) >= (2, 90 + k) for r in m["rows"])
                a, b = forecast(x, new), forecast(old_x, old)
                key = {1: "home", 0: "draw", -1: "away"}[y]
                rows.append((m["id"], -math.log(max(1e-6, a["result"][key])), -math.log(max(1e-6, b["result"][key])),
                             a["another_goal"], b["another_goal"], more))
    n = len(rows)
    mean = lambda i: round(sum(r[i] for r in rows) / n, 4)  # noqa: E731
    return {"minutes": n, "matches": len({r[0] for r in rows}), "result_loss": mean(1), "result_loss_earlier_rule": mean(2),
            "gain_ci": _boot([r[2] - r[1] for r in rows], [r[0] for r in rows]),
            "said_another_goal": mean(3), "said_another_goal_earlier_rule": mean(4), "happened": mean(5)}


def run(write: bool = True) -> dict[str, Any]:
    import numpy as np

    from .goal_data import LEAGUES_2015_16, TOURNAMENTS, load
    from .goal_fit import FIVE_SUBS, _logit, auc, calibration

    leagues, cups = load([LEAGUES_2015_16]), load([TOURNAMENTS])
    L, C = [m for v in leagues.values() for m in v], [m for v in cups.values() for m in v]
    five = [m for k in FIVE_SUBS for m in cups[k]]
    subs = [r for m in five for r in m["rows"] if r[3] == "sub"]
    facts: dict[str, Any] = {
        "built_on": str(date.today()), "source": load_model()["source"], "licence": load_model()["licence"],
        "matches": {"league_2015_16": len(L), "tournaments_2018_2024": len(C), "five_changes": len(five)},
        **count_states(L, C), "changes": count_changes(five),
        "half_time_shots": count_half_time_shots(L + C),
        "first_half_changes": [len(subs), round(sum(r[0] == 1 for r in subs) / len(subs), 3)],
        **count_soon(five), "chase": count_chase(five),
    }

    # who scores: fitted on the leagues, tested on the tournaments
    train, test = _goal_cases(leagues), _goal_cases(cups)
    w = _conditional_logit(train)
    scorer = {"line": {"D": 0.0, "M": round(float(w[0]), 3), "F": round(float(w[1]), 3)}, "shots": round(float(w[2]), 3)}
    top3, top1, rnd = [], [], []
    for _, X, y in test:
        order = np.argsort(-(np.array(X) @ w), kind="stable")
        top3.append(float(y in order[:3]))
        top1.append(float(y == order[0]))
        rnd.append(3 / len(X))
    partial = {"players": {"scorer": scorer}}

    # who is taken off before full time: each tournament predicted from the others
    data = {k: _player_rows(k, cups[k], partial) for k in FIVE_SUBS}
    arr = lambda rs: (np.array([r[1] for r in rs], float), np.array([r[2] for r in rs], float))  # noqa: E731
    P, R = [], []
    for name, rows in data.items():
        X, y = arr([r for k, v in data.items() if k != name for r in v])
        P.append(1 / (1 + np.exp(-arr(rows)[0] @ _logit(X, y))))
        R += rows
    p, y = np.concatenate(P), np.array([r[2] for r in R], float)
    by = defaultdict(list)
    for i, r in enumerate(R):
        by[r[6]].append(i)
    first3 = [float(y[sorted(ix, key=lambda i: -p[i])[:3]].mean()) for ix in by.values()]
    everyone = [float(y[ix].mean()) for ix in by.values()]
    goal = np.array([goal_before_end(r[4], r[3], q) for r, q in zip(R, p)])
    scored = np.array([r[5] for r in R], float)
    ids = np.array([r[0] for r in R])
    facts["players"] = {"off": {"coef": [round(float(v), 4) for v in _logit(*arr(R))]}, "scorer": scorer}
    tests = {
        "built_on": facts["built_on"], "source": facts["source"], "licence": facts["licence"], "matches": facts["matches"],
        "off_before_end": {"matches": len(five), "player_moments": len(y), "auc": round(auc(p, y), 4), "base_rate": round(float(y.mean()), 4),
                           "first_three_taken_off": round(float(np.mean(first3)), 3), "random_team_mate": round(float(np.mean(everyone)), 3),
                           "calibration": calibration(p, y, [0, .1, .2, .35, .5, .65, 1.01])},
        "scorer": {"goals": len(test), "in_first_three": round(float(np.mean(top3)), 3), "ci": _boot(top3, [c[0] for c in test]),
                   "random_three": round(float(np.mean(rnd)), 3), "first_name": round(float(np.mean(top1)), 3)},
        "scores_before_end": {"said": round(float(goal.mean()), 4), "happened": round(float(scored.mean()), 4),
                              "difference_ci": _boot(scored - goal, ids),
                              "calibration": calibration(goal, scored, [0, .01, .02, .04, .07, .1, .5])},
        "goal_what_if": _test_goal_what_if(C), "added_time": _test_added_time(cups),
    }
    if write:
        DATA.write_text(json.dumps(facts, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
        REPORT.write_text(json.dumps(tests, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        load_facts.cache_clear()
    return tests
