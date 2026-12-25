"""Fit and test the in-play goal model (needs numpy: ``uv run --with numpy python -m football_agent goal-fit``).

* Training: four complete 2015/16 league seasons.
* Test 1: each league predicted by a model fitted on the other three.
* Test 2: six tournaments 2018-2024, never used for fitting or for any choice.
Both are compared with simpler models, so the value of each ingredient is visible."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

from .goal_data import LEAGUES_2015_16, TOURNAMENTS, load
from .goals import (
    BINS,
    FT,
    HT,
    MAX_GOALS,
    MODEL_PATH,
    NEAR_BINS,
    STEPS,
    LiveInput,
    TeamLive,
    bin_of,
    can_change,
    forecast,
    strength,
    sub_features,
)

REPORT = Path(__file__).resolve().parent.parent / "reports" / "goal_model.json"
SHRINK = {"xg": 0.5, "shots": 4.0, "on_target": 1.5}
VARIANTS = {"clock": [], "base": [], "shots": ["shots", "on_target"], "xg": ["xg"]}
LEADS = (-2, -1, 1, 2)
RIDGE = 5.0
LEAGUE_AVG = 1.3


def table(matches: list[dict[str, Any]], league: bool):
    """Per match arrays [bin][side]: goals in the bin, and the state at the bin's start."""
    import numpy as np

    n = len(matches)
    ev = {k: np.zeros((n, BINS, 2)) for k in ("goal", "shots", "on_target", "xg", "red")}
    pri = np.zeros((n, 2, 2))
    hist: dict[str, list[float]] = {}
    pending: list[tuple[str, tuple[int, int]]] = []
    day = None
    for i, m in enumerate(matches):
        if league:
            if m["date"] != day:  # only results from earlier days are known
                for t, (f, a) in pending:
                    h = hist.setdefault(t, [0, 0, 0])
                    h[0] += f
                    h[1] += a
                    h[2] += 1
                pending, day = [], m["date"]
            for s, t in enumerate((m["home"], m["away"])):
                pri[i, s] = strength(*hist.get(t, (0, 0, 0)), LEAGUE_AVG)
                pending.append((t, (m["ft"][s], m["ft"][1 - s])))
        for r in m["rows"]:
            b, s, k = bin_of(r[0], r[1]), r[2], r[3]
            if k in ("goal", "own_goal"):
                ev["goal"][i, b, s] += 1
            if k in ("goal", "shot"):
                ev["shots"][i, b, s] += 1
                ev["on_target"][i, b, s] += r[5]
                ev["xg"][i, b, s] += r[4]
            if k == "red":
                ev["red"][i, b, s] += 1
    before = {k: np.concatenate([np.zeros((n, 1, 2)), np.cumsum(v, 1)[:, :-1]], 1) for k, v in ev.items()}
    ft = np.array([m["ft"] for m in matches])
    assert (ev["goal"].sum(1) == ft).all() or not league
    added = np.array([[m["end"][0] - 45, m["end"][1] - 90] for m in matches])
    return {"goal": ev["goal"], "before": before, "prior": pri, "home": 1.0 if league else 0.0, "n": n,
            "added": added}


def mean_added(tabs) -> list[float]:
    import numpy as np

    return [round(float(v), 3) for v in np.concatenate([t["added"] for t in tabs]).mean(0)]


def left_in_added_time(tabs, least: int = 30) -> list[list[float]]:
    """Per half: mean minutes still to come k minutes into added time, among matches still being played."""
    import numpy as np

    added = np.concatenate([t["added"] for t in tabs])
    out = []
    for half in (0, 1):
        row = []
        for k in range(20):
            rest = added[added[:, half] > k, half] - k
            if len(rest) < least:
                break
            row.append(round(float(rest.mean()), 3))
        out.append(row)
    return out


LATE_PRIOR = 50.0  # goals: pulls the late-goal factor about half way back to 1


def late_goals(matches, model: dict[str, Any], neutral: bool = True) -> tuple[int, float]:
    """(goals after 90 minutes, how many the model expects there for the minutes really added)."""
    from .facts import team_states

    seen, exp = 0, 0.0
    for m in matches:
        extra = m["end"][1] - 90
        if extra > 0:
            seen += sum(r[3] in ("goal", "own_goal") and r[0] == 2 and r[1] >= 90 for r in m["rows"])
            x = LiveInput(2, 90.0, *team_states(m, (2, 90)), neutral=neutral, stoppage=(None, extra))
            exp += sum(forecast(x, model)["expected_more_goals"].values())
    return seen, exp


def late_factor(pairs) -> float:
    pairs = list(pairs)
    return round((sum(a for a, _ in pairs) + LATE_PRIOR) / (sum(b for _, b in pairs) + LATE_PRIOR), 3)


def expected_curves(tabs) -> dict[str, list[float]]:
    import numpy as np

    out = {}
    for k in SHRINK:
        cum = np.concatenate([t["before"][k].mean(2) for t in tabs]).mean(0)
        end = np.concatenate([(t["before"][k][:, -1] + 0).mean(1) for t in tabs]).mean()
        out[k] = [round(float(v), 4) for v in cum] + [round(float(end * 1.06), 4)]
    return out


def design(t, variant: str, curves, c_idx=None):
    """Rows for (match, checkpoint c, future bin b >= c, side). Returns X, y, index arrays."""
    import numpy as np

    n = t["n"]
    pairs = [(c, b) for c in range(BINS) for b in range(c, BINS)]
    c, b = (np.array(v) for v in zip(*pairs))
    m = np.repeat(np.arange(n), len(pairs) * 2)
    c, b = (np.tile(np.repeat(v, 2), n) for v in (c, b))
    s = np.tile([0, 1], n * len(pairs))
    y = t["goal"][m, b, s]
    cols = [(b == i).astype(np.float32) for i in range(BINS)]
    cols.append((s == 0) * t["home"])
    if variant != "clock":
        cols += [t["prior"][m, s, 0], t["prior"][m, 1 - s, 1]]
        d = np.clip(t["before"]["goal"][m, b, s] - t["before"]["goal"][m, b, 1 - s], -2, 2)
        cols += [(d == v).astype(np.float32) for v in LEADS]
        cols += [np.minimum(t["before"]["red"][m, b, s], 2), np.minimum(t["before"]["red"][m, b, 1 - s], 2)]
        near = (b - c < NEAR_BINS).astype(np.float32)
        for k in VARIANTS[variant]:
            e = np.array(curves[k][:BINS])[c]
            own = np.log((t["before"][k][m, c, s] + SHRINK[k]) / (e + SHRINK[k]))
            opp = np.log((t["before"][k][m, c, 1 - s] + SHRINK[k]) / (e + SHRINK[k]))
            cols += [own * near, own * (1 - near), opp * near, opp * (1 - near)]
    return np.stack([np.asarray(v, np.float32) for v in cols], 1), y


def fit(tabs, variant: str, curves):
    """Ridge-penalised Poisson regression by iteratively reweighted least squares."""
    import numpy as np

    XY = [design(t, variant, curves) for t in tabs]
    X = np.concatenate([x for x, _ in XY]).astype(np.float64)
    y = np.concatenate([v for _, v in XY])
    beta = np.zeros(X.shape[1])
    beta[:BINS] = np.log(y.mean())
    pen = np.full(X.shape[1], RIDGE)
    pen[:BINS] = 1e-3
    for _ in range(12):
        mu = np.exp(X @ beta)
        step = np.linalg.solve((X * mu[:, None]).T @ X + np.diag(pen), X.T @ (y - mu) - pen * beta)
        beta += step
        if abs(step).max() < 1e-6:
            break
    return beta


def coef(beta, variant: str) -> dict[str, Any]:
    r = [round(float(v), 5) for v in beta]
    out: dict[str, Any] = {"clock": r[:BINS], "home": r[BINS], "attack": 0.0, "defence": 0.0, "lead": {},
                           "red_own": 0.0, "red_opp": 0.0, "form_own_near": [], "form_own_far": [],
                           "form_opp_near": [], "form_opp_far": []}
    if variant != "clock":
        i = BINS + 1
        out.update(attack=r[i], defence=r[i + 1], lead={str(v): r[i + 2 + j] for j, v in enumerate(LEADS)},
                   red_own=r[i + 6], red_opp=r[i + 7])
        for j in range(len(VARIANTS[variant])):
            for q, name in enumerate(("form_own_near", "form_own_far", "form_opp_near", "form_opp_far")):
                out[name].append(r[i + 8 + 4 * j + q])
    return out


def predict(t, variant: str, co: dict[str, Any], curves, longer=(1.0, 1.0)):
    """Vectorised twin of ``goals.forecast`` at every bin start: P(goal in next 2 bins), P(H/D/A).
    ``longer`` = expected stoppage minutes per half relative to the training seasons."""
    import numpy as np

    n = t["n"]
    lead = np.array([co["lead"].get(str(v), 0.0) for v in range(-2, 3)])
    clock = np.array(co["clock"])
    clock[[HT, FT]] += np.log(longer)
    out_next, out_res = np.zeros((n, BINS, 3)), np.zeros((n, BINS, 3))
    g = MAX_GOALS + 1
    hh, aa = np.meshgrid(np.arange(g), np.arange(g), indexing="ij")
    for c in range(BINS):
        near, far = np.zeros((n, 2)), np.zeros((n, 2))
        for s in (0, 1):
            base = co["home"] * (t["home"] if s == 0 else 0.0) + co["attack"] * t["prior"][:, s, 0] \
                + co["defence"] * t["prior"][:, 1 - s, 1] \
                + co["red_own"] * np.minimum(t["before"]["red"][:, c, s], 2) \
                + co["red_opp"] * np.minimum(t["before"]["red"][:, c, 1 - s], 2)
            near[:, s] = far[:, s] = base
            for j, k in enumerate(VARIANTS[variant]):
                f = [np.log((t["before"][k][:, c, x] + SHRINK[k]) / (curves[k][c] + SHRINK[k])) for x in (s, 1 - s)]
                near[:, s] += co["form_own_near"][j] * f[0] + co["form_opp_near"][j] * f[1]
                far[:, s] += co["form_own_far"][j] * f[0] + co["form_opp_far"][j] * f[1]
        d0 = (t["before"]["goal"][:, c, 0] - t["before"]["goal"][:, c, 1]).astype(int)
        dg = d0[:, None, None] + hh - aa
        li = [lead[np.clip(dg, -2, 2) + 2], lead[np.clip(-dg, -2, 2) + 2]]
        l0 = [lead[np.clip(d0, -2, 2) + 2], lead[np.clip(-d0, -2, 2) + 2]]
        grid = np.zeros((n, g, g))
        grid[:, 0, 0] = 1
        haz = np.zeros((n, 2))
        for b in range(c, BINS):
            st = near if b - c < NEAR_BINS else far
            lam = [np.exp(clock[b] + li[s] + st[:, s][:, None, None]) / STEPS for s in (0, 1)]
            if b < c + 2:
                haz += np.stack([np.exp(clock[b] + l0[s] + st[:, s]) for s in (0, 1)], 1)
            ph, pa = 1 - np.exp(-lam[0]), 1 - np.exp(-lam[1])
            for _ in range(STEPS):
                up, right = grid * ph * (1 - pa / 2), grid * pa * (1 - ph / 2)
                new = grid * (1 - ph) * (1 - pa)
                new[:, 1:, :] += up[:, :-1, :]
                new[:, -1, :] += up[:, -1, :]
                new[:, :, 1:] += right[:, :, :-1]
                new[:, :, -1] += right[:, :, -1]
                grid = new
        out_next[:, c, :2] = 1 - np.exp(-haz)
        out_next[:, c, 2] = 1 - np.exp(-haz.sum(1))
        for q, mask in enumerate((dg > 0, dg == 0, dg < 0)):
            out_res[:, c, q] = (grid * mask).sum((1, 2))
    return out_next, out_res


def parity(t, variant: str, model: dict[str, Any], every: int = 97) -> float:
    """Largest difference between this vectorised code and the plain ``forecast`` used live."""
    longer = [e / b for e, b in zip(model["stoppage"]["expected"], model["stoppage"]["trained"])]
    if not t["home"]:  # tournaments only, as in ``forecast``
        longer[1] *= model["stoppage"]["late_goals"]
    _, res = predict(t, variant, model["variants"][variant]["coef"], model["expected"], longer)
    worst = 0.0
    for q in range(0, t["n"] * BINS, every):
        i, c = divmod(q, BINS)
        teams = []
        for s in (0, 1):
            b = {k: float(v[i, c, s]) for k, v in t["before"].items()}
            teams.append(TeamLive(int(b["goal"]), b["shots"], b["on_target"], b["xg"], int(b["red"]), *t["prior"][i, s]))
        start = c * 5 if c < HT else 45 if c == HT else 45 + (c - 10) * 5
        got = forecast(LiveInput(1 if c <= HT else 2, start, *teams, neutral=not t["home"]), model)
        if got["variant"] == variant:
            worst = max(worst, *(abs(got["result"][k] - res[i, c, j]) for j, k in enumerate(("home", "draw", "away"))))
    return worst


def truth(t):
    import numpy as np

    g = t["goal"]
    nxt = g + np.concatenate([g[:, 1:], np.zeros_like(g[:, :1])], 1)
    fin = g.sum(1)
    d = np.sign(fin[:, 0] - fin[:, 1])
    return np.concatenate([nxt > 0, (nxt.sum(2) > 0)[:, :, None]], 2).astype(float), \
        np.stack([d > 0, d == 0, d < 0], 1).astype(float)


def auc(p, y) -> float:
    import numpy as np

    _, inv, cnt = np.unique(p, return_inverse=True, return_counts=True)
    rank = (np.cumsum(cnt) - (cnt - 1) / 2)[inv]
    pos = y > 0
    return float((rank[pos].sum() - pos.sum() * (pos.sum() + 1) / 2) / (pos.sum() * (~pos).sum()))


def per_match(t, pn, pr):
    """Per match and checkpoint losses (so whole matches can be resampled)."""
    import numpy as np

    yn, yr = truth(t)
    clip = lambda p: np.clip(p, 1e-6, 1 - 1e-6)  # noqa: E731
    q = clip(pn[:, :, 2])
    team = clip(pn[:, :, :2])
    return {"next_any": -(yn[:, :, 2] * np.log(q) + (1 - yn[:, :, 2]) * np.log(1 - q)),
            "next_team": -(yn[:, :, :2] * np.log(team) + (1 - yn[:, :, :2]) * np.log(1 - team)).mean(2),
            "result": -(yr[:, None] * np.log(clip(pr))).sum(2)}


def calibration(p, y, edges) -> list[dict[str, Any]]:

    out = []
    for lo, hi in zip(edges, edges[1:]):
        k = (p >= lo) & (p < hi)
        if k.sum() >= 50:
            out.append({"from": lo, "to": hi, "n": int(k.sum()), "predicted": round(float(p[k].mean()), 3),
                        "observed": round(float(y[k].mean()), 3)})
    return out


def score_set(tabs, preds, seed: int = 7) -> dict[str, Any]:
    """``preds[variant]`` = list of (next, result) per table. Match-level bootstrap for differences."""
    import numpy as np

    rng = np.random.default_rng(seed)
    y = [truth(t) for t in tabs]
    yn, yr = np.concatenate([a for a, _ in y]), np.concatenate([b for _, b in y])
    loss = {v: {k: np.concatenate([per_match(t, *p)[k] for t, p in zip(tabs, ps)]) for k in
                ("next_any", "next_team", "result")} for v, ps in preds.items()}
    n = len(yn)
    boot = rng.integers(0, n, (2000, n))
    out: dict[str, Any] = {"matches": n, "goal_next_rate": round(float(yn[:, :, 2].mean()), 4), "models": {}}
    for v, ps in preds.items():
        pn, pr = np.concatenate([a for a, _ in ps]), np.concatenate([b for _, b in ps])
        row: dict[str, Any] = {k: round(float(x.mean()), 5) for k, x in loss[v].items()}
        row["auc_next_any"] = round(auc(pn[:, :, 2].ravel(), yn[:, :, 2].ravel()), 4)
        row["auc_next_team"] = round(auc(pn[:, :, :2].ravel(), yn[:, :, :2].ravel()), 4)
        row["result_hit_at_ht"] = round(float((pr[:, 10].argmax(1) == yr.argmax(1)).mean()), 4)
        if v != "clock":
            ref = "clock" if v == "base" else "base"
            row["vs"] = ref
            for k in ("next_any", "next_team", "result"):
                d = (loss[ref][k] - loss[v][k]).mean(1)
                bs = d[boot].mean(1)
                row[f"gain_{k}"] = [round(float(q), 5) for q in (d.mean(), *np.percentile(bs, [2.5, 97.5]))]
        row["calibration_next_any"] = calibration(pn[:, :, 2].ravel(), yn[:, :, 2].ravel(),
                                                  [0, .1, .15, .2, .25, .3, .35, .4, .5, .7])
        tenths = [round(i / 10, 1) for i in range(10)] + [1.001]
        row["calibration_home_win"] = calibration(pr[:, :, 0].ravel(), np.repeat(yr[:, 0], BINS), tenths)
        row["calibration_win"] = calibration(pr[:, :, [0, 2]].ravel(), np.repeat(yr[:, None, [0, 2]], BINS, 1).ravel(), tenths)  # either side
        out["models"][v] = row
    return out


def reliability(tabs, preds, steps=(0.6, 0.7, 0.8, 0.9, 0.95)) -> list[dict[str, Any]]:
    """One case per side and match: the first 5-minute mark at which the model gives a side this chance to win."""
    import numpy as np

    out = []
    for lo in steps:
        said, won = [], []
        for t, (_, pr) in zip(tabs, preds):
            _, yr = truth(t)
            for q in (0, 2):
                hit = pr[:, :, q] >= lo
                for i in np.flatnonzero(hit.any(1)):
                    said.append(pr[i, hit[i].argmax(), q])
                    won.append(yr[i, q])
        out.append({"from": lo, "cases": len(said), "said": round(float(np.mean(said)), 3), "won": int(sum(won))})
    return out


# ------------------------------------------------------------------ who coaches take off
FIVE_SUBS = ("Euro 2020", "World Cup 2022", "AFCON 2023", "Euro 2024", "Copa America 2024")
SUB_POINTS = tuple(range(10, 19))  # half-time, 50', ... 85'
SUB_WINDOW = 3  # bins: 15 minutes


def past_starts(matches) -> list[dict[int, tuple[int, int]]]:
    """For each match: starter -> (earlier starts in this competition, taken off in how many; injuries aside)."""
    seen: dict[int, list[int]] = {}
    out = []
    for m in matches:
        out.append({pid: tuple(seen.get(pid, (0, 0))) for _, pid, _ in m["xi"]})
        off = {r[4] for r in m["rows"] if r[3] == "sub" and r[7] != "Injury"}
        for _, pid, _ in m["xi"]:
            h = seen.setdefault(pid, [0, 0])
            h[0] += 1
            h[1] += pid in off
    return out


def sub_rows(matches):
    """One row per outfield player on the pitch at each point; y = taken off (not injured) in 15 minutes."""
    import numpy as np

    X, y, grp = [], [], []
    history = past_starts(matches)
    for mi, m in enumerate(matches):
        rows = [(bin_of(r[0], r[1]), r) for r in m["rows"]]
        for side in (0, 1):
            line = {pid: ln for s, pid, ln in m["xi"] if s == side}
            for c in SUB_POINTS:
                past = [r for b, r in rows if b < c]
                if not can_change([(r[0], r[1]) for r in past if r[3] == "sub" and r[2] == side], c == HT):
                    continue  # nobody can be taken off any more: the page does not ask the model then
                on, entered, yellow = dict(line), set(), set()
                goals, used = [0, 0], 0
                for r in past:
                    if r[3] in ("goal", "own_goal"):
                        goals[r[2]] += 1
                    if r[2] != side:
                        continue
                    if r[3] == "sub":
                        ln = on.pop(r[4], r[6])
                        on[r[5]] = ln  # the feed gives no line for a substitute: assume like for like
                        entered.add(r[5])
                        used += 1
                    elif r[3] == "yellow":
                        yellow.add(r[4])
                    elif r[3] == "red":
                        on.pop(r[4], None)
                nxt = {r[4]: r[7] for b, r in rows if c <= b < c + SUB_WINDOW and r[3] == "sub" and r[2] == side}
                d = goals[side] - goals[1 - side]
                for pid, ln in on.items():
                    if ln not in "DMF" or nxt.get(pid) == "Injury":
                        continue
                    X.append(sub_features(c, ln, pid in yellow, pid in entered, d, used, history[mi].get(pid, (0, 0))))
                    y.append(pid in nxt)
                    grp.append((mi, side, c))
    return np.array(X, float), np.array(y, float), grp


def _logit(X, y, ridge: float = 2.0):
    import numpy as np

    w = np.zeros(X.shape[1])
    for _ in range(25):
        p = 1 / (1 + np.exp(-X @ w))
        step = np.linalg.solve((X * (p * (1 - p))[:, None]).T @ X + ridge * np.eye(len(w)), X.T @ (y - p) - ridge * w)
        w += step
        if abs(step).max() < 1e-7:
            break
    return w


def late_changes(matches, until: int = 14) -> list[float]:
    """Changes still to come per team that has one left at 85', 86', ..., relative to 85', in matches still going."""
    teams = [(m["end"][1], [(r[0], r[1], r[7]) for r in m["rows"] if r[3] == "sub" and r[2] == s]) for m in matches for s in (0, 1)]

    def to_come(t: int, until_end: float) -> float:
        rows = [sum((p, v) >= (2, t) and why != "Injury" for p, v, why in subs) for end, subs in teams
                if end > until_end and can_change([(p, v) for p, v, _ in subs if (p, v) < (2, t)])]
        return sum(rows) / len(rows)

    out = []
    for t in range(85, 85 + until):
        if sum(end > t for end, _ in teams) < 60:
            break
        out.append(round(to_come(t, t) / to_come(85, t), 3))
    return [min(out[: i + 1]) for i in range(len(out))]


def _late_test(cups, coefs, late) -> list[dict[str, Any]]:
    """After 85': chance said for each player on the pitch against what happened, with both the coefficients
    and the shares taken from the other tournaments."""
    import numpy as np

    from .goals import less_time

    out = []
    for t in (87, 89, 90, 91, 93):
        said, seen = [], []
        for name in FIVE_SUBS:
            ms, history = cups[name], past_starts(cups[name])
            for mi, m in enumerate(ms):
                if m["end"][1] <= t:
                    continue
                for side in (0, 1):
                    on, entered, yellow = {pid: ln for s, pid, ln in m["xi"] if s == side}, set(), set()
                    goals, used = [0, 0], 0
                    for r in m["rows"]:
                        if (r[0], r[1]) >= (2, t):
                            break
                        if r[3] in ("goal", "own_goal"):
                            goals[r[2]] += 1
                        if r[2] != side:
                            continue
                        if r[3] == "sub":
                            on[r[5]] = on.pop(r[4], r[6])
                            entered.add(r[5])
                            used += 1
                        elif r[3] == "yellow":
                            yellow.add(r[4])
                        elif r[3] == "red":
                            on.pop(r[4], None)
                    after = {r[4] for r in m["rows"] if r[3] == "sub" and (r[0], r[1]) >= (2, t) and r[7] != "Injury"}
                    if not can_change([(r[0], r[1]) for r in m["rows"] if r[3] == "sub" and r[2] == side and (r[0], r[1]) < (2, t)]):
                        continue  # nothing to predict
                    for pid, ln in on.items():
                        if ln in "DMF":
                            z = np.dot(coefs[name], sub_features(18, ln, pid in yellow, pid in entered, goals[side] - goals[1 - side], used,
                                                                 history[mi].get(pid, (0, 0))))
                            said.append(less_time(float(1 / (1 + np.exp(-z))), t, {"substitution": {"late": late[name]}}))
                            seen.append(pid in after)
        out.append({"minute": t, "n": len(said), "said": round(float(np.mean(said)), 3), "happened": round(float(np.mean(seen)), 3)})
    return out


def fit_substitutions(cups) -> dict[str, Any]:
    """What coaches do, not what works: probability that a player is taken off within 15 minutes."""
    import numpy as np

    data = {k: sub_rows(cups[k]) for k in FIVE_SUBS}
    simple = len(SUB_POINTS) + 2  # first columns: time of match and line of the player
    ps, bs, ys, top, rnd = [], [], [], [], []
    coefs, late = {}, {}
    for name, (X, y, grp) in data.items():
        rest = [v for k, v in data.items() if k != name]
        RX, ry = np.concatenate([v[0] for v in rest]), np.concatenate([v[1] for v in rest])
        coefs[name] = _logit(RX, ry)
        late[name] = late_changes([m for k in FIVE_SUBS if k != name for m in cups[k]])
        p = 1 / (1 + np.exp(-X @ coefs[name]))
        b = 1 / (1 + np.exp(-X[:, :simple] @ _logit(RX[:, :simple], ry)))
        ps, bs, ys = ps + [p], bs + [b], ys + [y]
        by: dict[tuple, list[int]] = {}
        for i, g in enumerate(grp):
            by.setdefault(g, []).append(i)
        for ix in by.values():
            best = sorted(ix, key=lambda i: -p[i])[:3]
            top.append(y[best].mean())
            rnd.append(y[ix].mean())
    p, b, y = (np.concatenate(v) for v in (ps, bs, ys))
    X, Y = np.concatenate([v[0] for v in data.values()]), np.concatenate([v[1] for v in data.values()])
    return {
        "model": {"coef": [round(float(v), 4) for v in _logit(X, Y)], "window_min": 15,
                  "late": late_changes([m for k in FIVE_SUBS for m in cups[k]]),
                  "fitted_on": {k: len(cups[k]) for k in FIVE_SUBS}},
        "tournaments": {k: len(cups[k]) for k in FIVE_SUBS}, "player_moments": len(y),
        "base_rate": round(float(y.mean()), 4), "auc": round(auc(p, y), 4), "auc_time_and_line_only": round(auc(b, y), 4),
        "top3_hit_rate": round(float(np.mean(top)), 4), "random_player_rate": round(float(np.mean(rnd)), 4),
        "calibration": calibration(p, y, [0, .05, .1, .15, .2, .25, .3, .4, .6, 1.0]),
        "after_85": _late_test(cups, coefs, late),
    }


def run(write: bool = True) -> dict[str, Any]:
    leagues, cups = load([LEAGUES_2015_16]), load([TOURNAMENTS])
    L = {k: table(v, True) for k, v in leagues.items()}
    C = {k: table(v, False) for k, v in cups.items()}
    # test 1: leave one league out
    preds: dict[str, list] = {v: [] for v in VARIANTS}
    for name, t in L.items():
        rest = [x for k, x in L.items() if k != name]
        cur = expected_curves(rest)
        for v in VARIANTS:
            preds[v].append(predict(t, v, coef(fit(rest, v, cur), v), cur))
    t1 = score_set(list(L.values()), preds)
    # final model on all four leagues, test 2 on tournaments
    cur = expected_curves(list(L.values()))
    final = {v: coef(fit(list(L.values()), v, cur), v) for v in VARIANTS}
    trained = mean_added(L.values())

    model = {
        "fitted_on": str(date.today()),
        "source": "StatsBomb Open Data (https://github.com/statsbomb/open-data)",
        "licence": "Research only. The StatsBomb Public Data User Agreement, clause 1.2.2, forbids commercial "
                   "use of the data and of any analysis derived from it. Refit on licensed data before "
                   "any commercial use.",
        "training": {k: len(v) for k, v in leagues.items()},
        "stoppage": {"trained": trained, "expected": mean_added(C.values()), "left": left_in_added_time(C.values()),
                     "late_goals": 1.0,
                     "note": "minutes per half; expected = average of the six tournaments 2018-2024; left = mean "
                             "minutes still to come 0, 1, 2 ... minutes into added time, if play goes on; late_goals = "
                             "goals after 90 minutes against the model's expectation, pulled half way back to 1"},
        "expected": cur, "shrink": SHRINK,
        "variants": {v: {"coef": final[v]} for v in ("base", "shots", "xg")},
    }
    late = {k: late_goals(v, model) for k, v in cups.items()}
    league_late = late_goals([m for v in leagues.values() for m in v], model, neutral=False)
    model["stoppage"]["late_goals"] = late_factor(late.values())

    def cup_preds(v: str, corrected: bool):
        out = []
        for name, t in C.items():  # added time and late goals from the other tournaments, never from this one
            exp = mean_added(x for k, x in C.items() if k != name)
            longer = [e / b for e, b in zip(exp, trained)]
            longer[1] *= late_factor(x for k, x in late.items() if k != name)
            out.append(predict(t, v, final[v], cur, longer if corrected else (1.0, 1.0)))
        return out

    cups_now = {v: cup_preds(v, True) for v in VARIANTS}
    t2 = score_set(list(C.values()), cups_now)
    t2["reliability"] = reliability(list(C.values()), cups_now["shots"])
    t2_raw = score_set(list(C.values()), {v: cup_preds(v, False) for v in VARIANTS})
    gap = max(parity(t, "shots", model) for t in (*L.values(), *C.values()))
    assert gap < 1e-3, f"live forecast differs from the tested one by {gap}"
    subs = fit_substitutions(cups)
    model["substitution"] = subs.pop("model")
    rep = {"fitted_on": model["fitted_on"], "source": model["source"], "licence": model["licence"],
           "training": model["training"], "tournaments": {k: len(v) for k, v in cups.items()},
           "largest_gap_live_vs_tested": round(gap, 6), "leave_one_league_out": t1, "tournaments_2018_2024": t2,
           "tournaments_without_stoppage_correction": {v: {k: m[k] for k in ("next_any", "next_team", "result")}
                                                       for v, m in t2_raw["models"].items()},
           "stoppage": model["stoppage"], "substitution": subs,
           "late_goals": {"seen": sum(a for a, _ in late.values()), "expected": round(sum(b for _, b in late.values()), 1),
                          "used": model["stoppage"]["late_goals"], "used_in": "tournaments only",
                          "league_seen": league_late[0], "league_expected": round(league_late[1], 1)}}
    if write:
        MODEL_PATH.write_text(json.dumps(model, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        REPORT.write_text(json.dumps(rep, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return rep
