"""Back-test the rule-based live analyzer on REAL matches (StatsBomb open data).

For every match we replay the real event stream minute by minute (no
look-ahead: the state at minute t contains only events with minute <= t), run
``analyze`` for BOTH teams, de-duplicate firings exactly like the coach panel
does (same key re-fires only after 10 min), and compare each firing with what
actually happened in the following window.

Ground truth per insight (H = horizon; "base" = same outcome measured at every
eligible (team, minute) sample of the same matches, minute >= 10 and t+H <= end):

* flank_overload (lane L)  : opponent takes >= 1 non-penalty shot from lane L in (t, t+10]
* press_collapse            : opponent pass share in (t, t+10] exceeds its share in [0, t]
* fatigue (player P)        : P is substituted off in (t, t+15]  (base: on-pitch outfield
                              players with >= 55 min played)
* aerial_risk               : opponent takes >= 1 set-piece shot in (t, t+10]
* momentum_against          : opponent xG > our xG in (t, t+10]
* momentum_for              : our xG > opponent xG in (t, t+10]
* lane_working (lane L)     : we take >= 1 non-penalty shot from lane L in (t, t+10]
* striker_isolated (P)      : P is substituted off in (t, t+15]  (base: on-pitch STs >= 25')

Substitution agreement: for recommendation-bearing firings (watch/act, kind
weakness/fatigue/risk, position set) — did the team make a real substitution
within 15 min whose incoming player plays the recommended position (exact /
neighbour)? We deliberately do NOT score "was the real incoming player in our
top-3": StatsBomb lineups only give positions to substitutes who actually came
on, so any such score leaks the future (a first run showed ~88% agreement among
firings followed by a sub — an artefact of that leak, not skill).

Caveats are written into the report: overlapping windows, within-match
correlation, the sprint proxy, and that a coach's actual decision is not a
ground truth of what was right.
"""

from __future__ import annotations

import json
import math
import random
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from ..models import POSITION_NEIGHBOURS
from . import statsbomb as sb
from .analyzer import analyze

REPORTS = Path(__file__).resolve().parent.parent / "reports"
DEFAULT_COMPETITIONS = [(43, 106), (55, 282)]  # FIFA World Cup 2022, UEFA Euro 2024
H_SHORT, H_SUB = 10.0, 15.0
BUCKET_MIN = 5.0  # time-matching bucket for base rates
BOOTSTRAP_ITERS = 2000
SUB_KINDS = ("weakness", "fatigue", "risk")


@dataclass
class Outcomes:
    """Real outcomes of one match, indexed for window queries."""

    end: float
    shots: list[tuple[float, str, str, float, bool, bool]] = field(default_factory=list)
    # (minute, team, lane, xg, set_piece, penalty)
    passes: list[tuple[float, str]] = field(default_factory=list)
    subs: list[tuple[float, str, str, str, str]] = field(default_factory=list)
    # (minute, team, off, on, on_position)

    @classmethod
    def from_events(cls, events) -> "Outcomes":
        o = cls(end=events[-1].minute if events else 0.0)
        for e in events:
            if e.type in ("shot", "goal") and not e.meta.get("own_goal"):
                o.shots.append(
                    (e.minute, e.team, e.lane, e.xg, bool(e.meta.get("set_piece")), bool(e.meta.get("penalty")))
                )
            elif e.type == "pass":
                o.passes.append((e.minute, e.team))
            elif e.type == "substitution":
                o.subs.append(
                    (e.minute, e.team, e.meta.get("off"), e.meta.get("on"), e.meta.get("position", "?"))
                )
        return o

    def shots_in(self, team: str, a: float, b: float) -> list[tuple]:
        return [s for s in self.shots if s[1] == team and a < s[0] <= b]

    def xg(self, team: str, a: float, b: float) -> float:
        return sum(s[3] for s in self.shots_in(team, a, b))

    def pass_share(self, team: str, a: float, b: float) -> Optional[float]:
        n = [p for p in self.passes if a < p[0] <= b]
        if not n:
            return None
        return sum(1 for p in n if p[1] == team) / len(n)

    def subbed_off(self, team: str, player: str, a: float, b: float) -> bool:
        return any(s[1] == team and s[2] == player and a < s[0] <= b for s in self.subs)

    def subs_in(self, team: str, a: float, b: float) -> list[tuple]:
        return [s for s in self.subs if s[1] == team and a < s[0] <= b]


def _lane_shot(o: Outcomes, team: str, lane: str, t: float) -> bool:
    return any(s[2] == lane and not s[5] for s in o.shots_in(team, t, t + H_SHORT))


def _truth(key: str, o: Outcomes, team: str, opp: str, t: float, ins: dict[str, Any]) -> Optional[bool]:
    if key == "flank_overload":
        return _lane_shot(o, opp, ins["lane"], t)
    if key == "lane_working":
        return _lane_shot(o, team, ins["lane"], t)
    if key == "press_collapse":
        nxt, before = o.pass_share(opp, t, t + H_SHORT), o.pass_share(opp, 0, t)
        return None if nxt is None or before is None else nxt > before
    if key in ("fatigue", "striker_isolated"):
        return o.subbed_off(team, ins["player"], t, t + H_SUB)
    if key == "aerial_risk":
        return any(s[4] for s in o.shots_in(opp, t, t + H_SHORT))
    if key == "momentum_against":
        return o.xg(opp, t, t + H_SHORT) > o.xg(team, t, t + H_SHORT)
    if key == "momentum_for":
        return o.xg(team, t, t + H_SHORT) > o.xg(opp, t, t + H_SHORT)
    return None


def _continuous(key: str, o: Outcomes, team: str, opp: str, t: float, ins: dict[str, Any]) -> Optional[float]:
    """Secondary continuous outcome (reported as mean vs base mean)."""
    if key == "flank_overload":
        return sum(s[3] for s in o.shots_in(opp, t, t + H_SHORT) if s[2] == ins["lane"] and not s[5])
    if key == "lane_working":
        return sum(s[3] for s in o.shots_in(team, t, t + H_SHORT) if s[2] == ins["lane"] and not s[5])
    if key == "press_collapse":
        v = o.pass_share(opp, t, t + H_SHORT)
        return None if v is None else v * 100
    if key == "aerial_risk":
        return sum(s[3] for s in o.shots_in(opp, t, t + H_SHORT) if s[4])
    if key == "momentum_against":
        return o.xg(opp, t, t + H_SHORT)
    if key == "momentum_for":
        return o.xg(team, t, t + H_SHORT)
    return None


CONT_LABEL = {
    "flank_overload": "opp. xG from that lane, next 10'",
    "lane_working": "our xG from that lane, next 10'",
    "press_collapse": "opp. pass share %, next 10'",
    "aerial_risk": "opp. set-piece xG, next 10'",
    "momentum_against": "opp. xG, next 10'",
    "momentum_for": "our xG, next 10'",
}
TRUTH_LABEL = {
    "flank_overload": "opp. non-penalty shot from that lane in next 10'",
    "lane_working": "our non-penalty shot from that lane in next 10'",
    "press_collapse": "opp. pass share next 10' > its share so far",
    "fatigue": "that player substituted off in next 15'",
    "striker_isolated": "that striker substituted off in next 15'",
    "aerial_risk": "opp. set-piece shot in next 10'",
    "momentum_against": "opp. xG > our xG in next 10'",
    "momentum_for": "our xG > opp. xG in next 10'",
}


def _dedupe_key(ins) -> str:
    return ins.key + ":" + ",".join(ins.players) + ":" + str(ins.metrics.get("lane", ""))


def evaluate_match(match: dict[str, Any]) -> dict[str, Any]:
    events = match["events"]
    o = Outcomes.from_events(events)
    home, away = sb.slug(match["home"]), sb.slug(match["away"])
    firings: list[dict[str, Any]] = []
    base: list[dict[str, Any]] = []
    seen: dict[tuple[str, str], float] = {}
    for t, state in sb.replay_states(match):
        if t < 10:
            continue
        for team in (home, away):
            opp = away if team == home else home
            # ---- base samples (every eligible minute)
            if t + H_SHORT <= o.end:
                row: dict[str, Any] = {"team": team, "t": t}
                for lane in ("left", "centre", "right"):
                    row[f"opp_shot_{lane}"] = _lane_shot(o, opp, lane, t)
                    row[f"own_shot_{lane}"] = _lane_shot(o, team, lane, t)
                    row[f"opp_xg_{lane}"] = sum(
                        s[3] for s in o.shots_in(opp, t, t + H_SHORT) if s[2] == lane and not s[5]
                    )
                    row[f"own_xg_{lane}"] = sum(
                        s[3] for s in o.shots_in(team, t, t + H_SHORT) if s[2] == lane and not s[5]
                    )
                row["press_collapse"] = _truth("press_collapse", o, team, opp, t, {})
                row["press_collapse_c"] = _continuous("press_collapse", o, team, opp, t, {})
                for k in ("aerial_risk", "momentum_against", "momentum_for"):
                    row[k] = _truth(k, o, team, opp, t, {})
                    row[k + "_c"] = _continuous(k, o, team, opp, t, {})
                base.append(row)
            if t + H_SUB <= o.end:
                subs = o.subs_in(team, t, t + H_SUB)
                for p in state.on_pitch(team):
                    if p.position == "GK":
                        continue
                    if t - p.entered_at >= 55:
                        base.append(
                            {"team": team, "t": t, "kind": "fatigue_base",
                             "hit": o.subbed_off(team, p.name, t, t + H_SUB)}
                        )
                    if p.position == "ST" and t >= 25:
                        base.append(
                            {"team": team, "t": t, "kind": "striker_base",
                             "hit": o.subbed_off(team, p.name, t, t + H_SUB)}
                        )
                base.append(
                    {"team": team, "t": t, "kind": "sub_pos_base",
                     "positions": sorted({s[4] for s in subs})}
                )
            # ---- analyzer firings
            for ins in analyze(state, team):
                k = _dedupe_key(ins)
                last = seen.get((team, k))
                if not (
                    last is None
                    or t - last >= 10
                    or (ins.severity == "act" and t - last >= 5)
                ):
                    continue
                seen[(team, k)] = t
                horizon = H_SUB if ins.key in ("fatigue", "striker_isolated") else H_SHORT
                if t + horizon > o.end:
                    continue  # outcome window truncated by the final whistle
                info = {"lane": ins.metrics.get("lane"), "player": ins.players[0] if ins.players else None}
                f: dict[str, Any] = {
                    "match_id": match["match_id"],
                    "team": team,
                    "t": t,
                    "key": ins.key,
                    "severity": ins.severity,
                    "position": ins.position,
                    "lane": info["lane"],
                    "player": info["player"],
                    "hit": _truth(ins.key, o, team, opp, t, info),
                    "cont": _continuous(ins.key, o, team, opp, t, info),
                    "opp_xg10": o.xg(opp, t, t + H_SHORT) if t + H_SHORT <= o.end else None,
                }
                if (
                    ins.severity in ("act", "watch")
                    and ins.kind in SUB_KINDS
                    and ins.position
                    and t + H_SUB <= o.end
                ):
                    real = o.subs_in(team, t, t + H_SUB)
                    nb = POSITION_NEIGHBOURS.get(ins.position, set()) | {ins.position}
                    f["sub"] = {
                        "any_sub": bool(real),
                        "exact_pos": any(s[4] == ins.position for s in real),
                        "near_pos": any(s[4] in nb for s in real),
                        "real": [{"t": round(s[0], 1), "off": s[2], "on": s[3], "pos": s[4]} for s in real],
                    }
                firings.append(f)
    return {"match_id": match["match_id"], "home": match["home"], "away": match["away"],
            "end": round(o.end, 1), "firings": firings, "base": base,
            "n_subs": len(o.subs)}


# ---------------------------------------------------------------- aggregation
def wilson(k: int, n: int, z: float = 1.96) -> Optional[tuple[float, float]]:
    if n == 0:
        return None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return round(c - h, 3), round(c + h, 3)


def cluster_ci(valid: list[dict[str, Any]], iters: int = BOOTSTRAP_ITERS, seed: int = 7):
    """95% percentile CI of precision, resampling MATCHES (firings within a match are correlated)."""
    by_m: dict[Any, list[int]] = defaultdict(lambda: [0, 0])
    for f in valid:
        by_m[f["match_id"]][0] += 1 if f["hit"] else 0
        by_m[f["match_id"]][1] += 1
    groups = list(by_m.values())
    if len(groups) < 2:
        return None
    rng = random.Random(seed)
    stats = []
    for _ in range(iters):
        k = n = 0
        for _ in groups:
            g = groups[rng.randrange(len(groups))]
            k += g[0]
            n += g[1]
        stats.append(k / n if n else 0.0)
    stats.sort()
    return round(stats[int(0.025 * iters)], 3), round(stats[int(0.975 * iters) - 1], 3)


def _mean(xs: list[float]) -> Optional[float]:
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 4) if xs else None


def aggregate(results: list[dict[str, Any]]) -> dict[str, Any]:
    firings = [f for r in results for f in r["firings"]]
    base = [b for r in results for b in r["base"]]
    lane_rows = [b for b in base if "opp_shot_left" in b]
    per: dict[str, Any] = {}
    by_key: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for f in firings:
        by_key[f["key"]].append(f)
    def bucket(t: float) -> int:
        return int(t // BUCKET_MIN)

    lane_by_b: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for b in lane_rows:
        lane_by_b[bucket(b["t"])].append(b)
    kind_by_b: dict[tuple[str, int], list[bool]] = defaultdict(list)
    for b in base:
        if b.get("kind") in ("fatigue_base", "striker_base"):
            kind_by_b[(b["kind"], bucket(b["t"]))].append(bool(b["hit"]))

    def matched(f: dict[str, Any], vals_fn) -> Optional[float]:
        """Base value from rows in the SAME 5-minute bucket as the firing (time-matched)."""
        return _mean(vals_fn(lane_by_b.get(bucket(f["t"]), [])))

    for key, fs in sorted(by_key.items()):
        valid = [f for f in fs if f["hit"] is not None]
        k = sum(1 for f in valid if f["hit"])
        n = len(valid)
        # base rates: (a) unmatched = all eligible samples; (b) TIME-MATCHED = each
        # firing gets the base of its own 5-minute bucket, then averaged over firings.
        # Rules fire at specific phases (fatigue only after 55', momentum only late in a
        # window), and outcomes like substitutions are strongly time-dependent, so the
        # unmatched base inflates lift. Lift and verdict use the time-matched base.
        if key in ("flank_overload", "lane_working"):
            pref = "opp" if key == "flank_overload" else "own"
            base_rate_u = _mean([_mean([1.0 if b[f"{pref}_shot_{f['lane']}"] else 0.0 for b in lane_rows])
                                 for f in valid])
            base_rate = _mean([matched(f, lambda rows, f=f: [1.0 if b[f"{pref}_shot_{f['lane']}"] else 0.0
                                                              for b in rows]) for f in valid])
            base_c = _mean([matched(f, lambda rows, f=f: [b[f"{pref}_xg_{f['lane']}"] for b in rows])
                            for f in valid])
            base_n = len(lane_rows)
        elif key in ("fatigue", "striker_isolated"):
            kind = "fatigue_base" if key == "fatigue" else "striker_base"
            pop = [b["hit"] for b in base if b.get("kind") == kind]
            base_rate_u = _mean([1.0 if h else 0.0 for h in pop])
            base_rate = _mean([_mean([1.0 if h else 0.0 for h in kind_by_b.get((kind, bucket(f["t"])), [])])
                               for f in valid])
            base_c, base_n = None, len(pop)
        else:
            pop = [b for b in lane_rows if b.get(key) is not None]
            base_rate_u = _mean([1.0 if b[key] else 0.0 for b in pop])
            base_rate = _mean([matched(f, lambda rows: [1.0 if b[key] else 0.0 for b in rows
                                                        if b.get(key) is not None]) for f in valid])
            base_c = _mean([matched(f, lambda rows: [b.get(key + "_c") for b in rows]) for f in valid])
            base_n = len(pop)
        prec = round(k / n, 3) if n else None
        per[key] = {
            "ground_truth": TRUTH_LABEL.get(key),
            "firings": len(fs),
            "evaluable": n,
            "hits": k,
            "matches_with_firing": len({f["match_id"] for f in fs}),
            "precision": prec,
            "precision_ci95": wilson(k, n),
            "precision_ci95_match_bootstrap": cluster_ci(valid),
            "base_rate": base_rate,
            "base_rate_unmatched": base_rate_u,
            "base_samples": base_n,
            "lift": round(prec / base_rate, 2) if prec is not None and base_rate else None,
            "by_severity": {
                sev: {
                    "n": len([f for f in valid if f["severity"] == sev]),
                    "precision": _mean([1.0 if f["hit"] else 0.0 for f in valid if f["severity"] == sev]),
                }
                for sev in ("act", "watch", "info")
                if any(f["severity"] == sev for f in valid)
            },
            "opp_xg_next10": {"mean_after_firing": _mean([f.get("opp_xg10") for f in valid]),
                              "base_mean": _mean([matched(f, lambda rows: [b.get("momentum_against_c") for b in rows])
                                                  for f in valid]),
                              "base_mean_unmatched": _mean([b.get("momentum_against_c") for b in lane_rows])},
            "continuous": None
            if key not in CONT_LABEL
            else {"label": CONT_LABEL[key], "mean_after_firing": _mean([f["cont"] for f in valid]),
                  "base_mean": base_c},
        }
    # substitution agreement
    sf = [f for f in firings if "sub" in f]
    pos_base_rows = [b for b in base if b.get("kind") == "sub_pos_base"]

    pos_by_b: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for b in pos_base_rows:
        pos_by_b[bucket(b["t"])].append(b)

    def base_pos(pos: Optional[str], near: Optional[bool], t: Optional[float] = None) -> Optional[float]:
        """near=None -> any sub. t given -> only base rows in the same 5-minute bucket."""
        rows = pos_base_rows if t is None else pos_by_b.get(bucket(t), [])
        nb = POSITION_NEIGHBOURS.get(pos, set()) | {pos}
        hits = [
            1.0 if (bool(b["positions"]) if near is None
                    else any(p in nb for p in b["positions"]) if near else pos in b["positions"]) else 0.0
            for b in rows
        ]
        return sum(hits) / len(hits) if hits else None

    sub_block: dict[str, Any] = {"recommendation_firings": len(sf)}
    if sf:
        n = len(sf)
        any_sub = sum(f["sub"]["any_sub"] for f in sf)
        ex = sum(f["sub"]["exact_pos"] for f in sf)
        near = sum(f["sub"]["near_pos"] for f in sf)
        # time-matched bases (same 5-minute bucket as each firing); unmatched kept for reference
        b_any = _mean([base_pos(None, None, f["t"]) for f in sf])
        b_ex = _mean([base_pos(f["position"], False, f["t"]) for f in sf])
        b_near = _mean([base_pos(f["position"], True, f["t"]) for f in sf])
        b_any_u = _mean([1.0 if b["positions"] else 0.0 for b in pos_base_rows])
        b_ex_u = _mean([base_pos(f["position"], False) for f in sf])
        b_near_u = _mean([base_pos(f["position"], True) for f in sf])
        sub_block.update(
            {
                "any_sub_within_15": {"rate": round(any_sub / n, 3), "base": b_any, "base_unmatched": b_any_u,
                                      "lift": round(any_sub / n / b_any, 2) if b_any else None},
                "exact_position_within_15": {"rate": round(ex / n, 3), "base": b_ex,
                                             "base_unmatched": b_ex_u,
                                             "ci95": wilson(ex, n),
                                             "lift": round(ex / n / b_ex, 2) if b_ex else None},
                "neighbour_position_within_15": {"rate": round(near / n, 3), "base": b_near,
                                                 "base_unmatched": b_near_u,
                                                 "lift": round(near / n / b_near, 2) if b_near else None},
                "by_insight": {
                    key: {
                        "n": len(g),
                        "exact_position_rate": round(sum(f["sub"]["exact_pos"] for f in g) / len(g), 3),
                    }
                    for key, g in _group(sf).items()
                },
            }
        )
    return {
        "matches": len(results),
        "team_minute_samples": len(lane_rows),
        "real_substitutions": sum(r["n_subs"] for r in results),
        "insights": per,
        "substitution_agreement": sub_block,
    }


def _group(fs: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    g: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for f in fs:
        g[f["key"]].append(f)
    return dict(sorted(g.items()))


# ---------------------------------------------------------------- run + report
def select_matches(
    comps: list[tuple[int, int]] = DEFAULT_COMPETITIONS, limit: Optional[int] = None
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for cid, sid in comps:
        ms = sorted(sb.matches(cid, sid), key=lambda m: (m["match_date"], m["match_id"]))
        out.extend(ms)
    return out[:limit] if limit else out


def run(
    limit: Optional[int] = None,
    comps: list[tuple[int, int]] = DEFAULT_COMPETITIONS,
    write: bool = True,
    verbose: bool = False,
) -> dict[str, Any]:
    t0 = time.time()
    metas = select_matches(comps, limit)
    results, failed = [], []
    for m in metas:
        try:
            match = sb.load_match(m["match_id"], meta=m)
            results.append(evaluate_match(match))
            if verbose:
                print(f"  {m['match_id']} {m['home_team']['home_team_name']} - "
                      f"{m['away_team']['away_team_name']}: {len(results[-1]['firings'])} firings")
        except Exception as exc:  # keep going; record the failure honestly
            failed.append({"match_id": m["match_id"], "error": str(exc)[:200]})
    agg = aggregate(results)
    comp_names = sorted({f"{m['competition']['competition_name']} {m['season']['season_name']}" for m in metas})
    report = {
        "generated_at": time.strftime("%Y-%m-%d"),
        "source": {"provider": "StatsBomb Open Data", "url": "https://github.com/statsbomb/open-data",
                   "attribution": sb.ATTRIBUTION},
        "competitions": comp_names,
        "match_ids": [r["match_id"] for r in results],
        "failed": failed,
        "horizons_min": {"short": H_SHORT, "substitution": H_SUB},
        "runtime_s": round(time.time() - t0, 1),
        **agg,
        "firings_sample": [f for r in results for f in r["firings"]][:300],
    }
    if write:
        REPORTS.mkdir(parents=True, exist_ok=True)
        (REPORTS / "live_eval.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=1, default=str), encoding="utf-8"
        )
        (REPORTS / "live_eval.md").write_text(render_markdown(report), encoding="utf-8")
    return report


def _fmt(v: Any, pct: bool = False) -> str:
    if v is None:
        return "—"
    if pct:
        return f"{v * 100:.1f}%"
    return f"{v}"


def _verdict(row: dict[str, Any]) -> str:
    # match-clustered bootstrap CI (Wilson assumes independent firings, which they are not)
    n, lift, base = row["evaluable"], row["lift"], row["base_rate"]
    ci = row.get("precision_ci95_match_bootstrap") or row["precision_ci95"]
    if n < 20:
        return "too few firings to judge"
    if lift is None or ci is None or base is None:
        return "n/a"
    if ci[0] > base:
        return "better than time-matched base (match-bootstrap CI excludes it)"
    if ci[1] < base:
        return "WORSE than base rate"
    return "not distinguishable from base rate"


def render_markdown(rep: dict[str, Any]) -> str:
    L: list[str] = []
    L.append("# Saha Kenarı paneli — gerçek maç doğrulaması (StatsBomb açık verisi)\n")
    L.append(f"*Üretildi: {rep['generated_at']} · {rep['matches']} maç ({', '.join(rep['competitions'])}) · "
             f"{rep['team_minute_samples']} takım-dakika örneği · {rep['real_substitutions']} gerçek oyuncu değişikliği · "
             f"çalışma süresi {rep['runtime_s']} s*\n")
    L.append(f"> {rep['source']['attribution']}\n")
    if rep["failed"]:
        L.append(f"Yüklenemeyen maçlar: {len(rep['failed'])} ({', '.join(str(f['match_id']) for f in rep['failed'])}).\n")
    L.append("## Yöntem\n")
    L.append(
        "Her maç gerçek event akışıyla dakika dakika yeniden oynatıldı (dakika t'deki durum yalnızca t'ye kadarki "
        "olayları içerir — geleceğe bakış yok). `analyze` her dakika **her iki takım** için çalıştırıldı ve panelle "
        "aynı tekrar-bastırma kuralı uygulandı (aynı uyarı 10 dk içinde tekrar sayılmaz; 'act' için 5 dk). Her "
        "uyarı, takip eden pencerede gerçekte ne olduğuyla karşılaştırıldı. **Taban oran**, aynı sonucun aynı "
        "maçlardaki uygun takım-dakika örneklerinde (dk ≥ 10, pencere maç sonunu aşmıyor) görülme sıklığıdır ve "
        "**zamana eşlenmiştir**: her uyarı, kendi 5 dakikalık dilimindeki (ör. 60–65') örneklerin tabanıyla "
        "karşılaştırılır. Bu gerekli, çünkü kurallar maçın belli evrelerinde ateşlenir (`fatigue` yalnızca 55'+ "
        "oynamış oyuncuda) ve oyuncu değişikliği gibi sonuçlar güçlü biçimde zamana bağlıdır; eşlenmemiş taban "
        "lifti şişirir (tabloda karşılaştırma için 'eşlenmemiş' sütunu var). **lift = isabet / eşlenmiş taban**. "
        "Hüküm sütunu, **maç düzeyinde bootstrap** %95 GA'ya (maçlar yeniden örneklenir, 2000 tekrar) dayanır; "
        "Wilson GA bağımsızlık varsaydığı için yalnızca referans olarak verilmiştir. Pencere maç bitişini aşan "
        "uyarılar değerlendirme dışıdır. Uyarı t anında yalnızca ≤ t olaylarını görür; sonuç penceresi (t, t+H] "
        "açık-kapalıdır, yani tetikleyen dakikayla örtüşmez.\n"
    )
    L.append("## Uyarı tipine göre isabet\n")
    L.append("| Uyarı | Gerçek doğruluk tanımı | Uyarı (değerl.) | Maç | İsabet | %95 GA (maç bootstrap) | "
             "%95 GA (Wilson) | Taban (zaman eşl.) | Taban (eşlenmemiş) | Lift | Yorum |")
    L.append("|---|---|---:|---:|---:|---|---|---:|---:|---:|---|")

    def _ci(ci: Any) -> str:
        return f"{ci[0] * 100:.0f}–{ci[1] * 100:.0f}%" if ci else "—"

    for key, r in rep["insights"].items():
        L.append(
            f"| `{key}` | {r['ground_truth']} | {r['firings']} ({r['evaluable']}) | {r['matches_with_firing']} | "
            f"{_fmt(r['precision'], True)} | {_ci(r.get('precision_ci95_match_bootstrap'))} | "
            f"{_ci(r['precision_ci95'])} | {_fmt(r['base_rate'], True)} | "
            f"{_fmt(r.get('base_rate_unmatched'), True)} | {_fmt(r['lift'])} | {_verdict(r)} |"
        )
    L.append("")
    L.append("### İkincil (sürekli) sonuçlar\n")
    L.append("| Uyarı | Ölçü | Uyarı sonrası ort. | Taban ort. (zaman eşl.) |")
    L.append("|---|---|---:|---:|")
    for key, r in rep["insights"].items():
        c = r["continuous"]
        if c:
            L.append(f"| `{key}` | {c['label']} | {_fmt(c['mean_after_firing'])} | {_fmt(c['base_mean'])} |")
    L.append("")
    L.append("### Her uyarıdan sonra rakibin toplam xG'si (sonraki 10 dk, tüm koridorlar)\n")
    L.append("Koridor bazlı şut ölçüsü sert bir testtir: şutların çoğu ceza sahası içinden, yani y-koordinatına göre "
             "'merkez' koridordan gelir; kanattan yüklenme orta → merkezden şut olarak sonuçlanabilir. Bu yüzden toplam "
             "rakip xG'yi de veriyoruz.\n")
    L.append("| Uyarı | Uyarı sonrası rakip xG (10') | Taban (zaman eşl.) |")
    L.append("|---|---:|---:|")
    for key, r in rep["insights"].items():
        c = r["opp_xg_next10"]
        L.append(f"| `{key}` | {_fmt(c['mean_after_firing'])} | {_fmt(c['base_mean'])} |")
    L.append("")
    L.append("### Şiddet seviyesine göre\n")
    L.append("| Uyarı | Şiddet | n | İsabet |")
    L.append("|---|---|---:|---:|")
    for key, r in rep["insights"].items():
        for sev, s in r["by_severity"].items():
            L.append(f"| `{key}` | {sev} | {s['n']} | {_fmt(s['precision'], True)} |")
    L.append("")
    sa = rep["substitution_agreement"]
    L.append("## Önerilen pozisyon ↔ teknik direktörün gerçek değişikliği\n")
    L.append(f"Öneri taşıyan uyarı sayısı (watch/act, zayıflık/yorgunluk/risk, pozisyonlu): **{sa['recommendation_firings']}**.\n")
    if sa.get("exact_position_within_15"):
        e, nb, a = sa["exact_position_within_15"], sa["neighbour_position_within_15"], sa["any_sub_within_15"]
        L.append("| Ölçü (15 dk içinde) | Uyarı sonrası | Taban (zaman eşl.) | Taban (eşlenmemiş) | Lift |")
        L.append("|---|---:|---:|---:|---:|")
        for label, d in (("Herhangi bir değişiklik", a), ("Giren oyuncu önerilen pozisyonda", e),
                         ("Giren oyuncu önerilen ya da komşu pozisyonda", nb)):
            L.append(f"| {label} | {_fmt(d['rate'], True)} | {_fmt(d['base'], True)} | "
                     f"{_fmt(d.get('base_unmatched'), True)} | {_fmt(d.get('lift'))} |")
        L.append("")
        L.append("Not: aynı gerçek değişiklik, ondan önceki birden çok uyarıyla eşleşebilir (uyarılar bağımsız değil); "
                 "bu oranlar bir uyum ölçüsüdür, GA verilmemiştir.")
        L.append("")
        L.append("| Uyarı | n | Önerilen pozisyonda değişiklik |")
        L.append("|---|---:|---:|")
        for key, g in sa["by_insight"].items():
            L.append(f"| `{key}` | {g['n']} | {_fmt(g['exact_position_rate'], True)} |")
        L.append("")
    L.append(
        "*Bench oyuncu eşleşmesi (gerçek giren oyuncu bizim ilk-3 listemizde mi?) bilinçli olarak ölçülmedi: StatsBomb "
        "kadro dosyası yalnızca oyuna giren yedeklere pozisyon yazar; bu bilgi geleceği sızdırır. İlk denemede bu "
        "sızıntı ~%88 sahte bir uyum üretti — rapordan çıkarıldı.*\n"
    )
    L.append("## Dürüst yorum\n")
    better = [k for k, r in rep["insights"].items() if _verdict(r).startswith("better")]
    worse = [k for k, r in rep["insights"].items() if _verdict(r).startswith("WORSE")]
    lifts = [r["lift"] for r in rep["insights"].values() if r["lift"] is not None]
    L.append(
        f"**Özet:** {rep['matches']} gerçek maçta {len(rep['insights'])} uyarı tipinden "
        f"{len(rep['insights']) - len(better) - len(worse)} tanesi taban oranından ayırt edilemiyor; tabanı GA ile "
        f"geçenler: {', '.join(f'`{k}`' for k in better) or 'yok'}; tabanın altında kalanlar: "
        f"{', '.join(f'`{k}`' for k in worse) or 'yok'}. Lift aralığı "
        f"{min(lifts) if lifts else '—'}–{max(lifts) if lifts else '—'}. "
        "Lift 1.2 civarı bir sinyal zayıftır; `fatigue` için ayrıca 'pres/taşıma hacmi düşen oyuncu = zaten "
        "değiştirilmeye aday hücumcu' karışıklığı olabilir. 8 satırdan ikisi (`momentum_for`/`momentum_against`) "
        "aynı kuralın aynası olduğundan bağımsız kural sayısı 7'dir; 7 test yapıldığından 'anlamlı' görünen sonuçlar "
        "çoklu karşılaştırma düzeltmesi olmadan güçlü kanıt sayılmamalıdır. Tabanı geçen kurallar (`fatigue`, "
        "`striker_isolated` olduğunda) sonucu 'bu oyuncu oyundan alındı' olan kurallardır: bu, kuralın teknik "
        "direktörün zaten vereceği kararla **uyumunu** ölçer, taktik doğruluğunu değil; `striker_isolated` ayrıca "
        "yalnızca zamana eşlenmiş tabanla (eşlenmemişte değil) eşiği geçer, yani kırılgandır. Simüle akışta 'çalışan' panel, gerçek maçlarda şu an "
        "güvenilir bir erken uyarı sistemi DEĞİLDİR; eşikler gerçek veride yeniden kalibre edilmeli ve ayrı bir "
        "doğrulama kümesinde (ör. Bundesliga 2023/24) test edilmelidir.\n"
    )
    for key, r in rep["insights"].items():
        L.append(f"- **`{key}`** — {r['evaluable']} değerlendirilebilir uyarı, isabet {_fmt(r['precision'], True)} "
                 f"vs taban {_fmt(r['base_rate'], True)} (lift {_fmt(r['lift'])}): {_verdict(r)}.")
    L.append(
        "- Bu sonuçlar kuralların **hiçbir gerçek veriyle kalibre edilmediği** halleriyle ölçülmüştür (eşikler simüle "
        "senaryoya göre yazılmıştı). Lift ≈ 1 olan kurallar şu haliyle koça yeni bilgi vermiyor; lift > 1 ve GA tabanı "
        "dışlıyorsa sinyal var demektir ama nedensellik değil, öngörü gücüdür."
    )
    L.append(
        "- 'Teknik direktör önerilen pozisyonda değişiklik yaptı' oranı bir **uyum** ölçüsüdür, doğruluk ölçüsü değil: "
        "gerçek değişiklikler skor, sakatlık, kart ve önceden planlanmış rotasyonla da belirlenir; koçun kararı "
        "'doğru cevap' değildir."
    )
    L.append(
        "- `momentum_for` ve `momentum_against` aynı xG farkı kuralının iki yüzüdür (A takımı için 'aleyhte' olan an, "
        "B için 'lehte'): sayıları ve isabetleri bu yüzden ayna gibidir."
    )
    L.append("")
    L.append("## Sınırlamalar\n")
    L.append(
        "- **Sprint verisi yok.** StatsBomb event verisi takip (tracking) içermez. `fatigue` kuralı, oyuncu başına "
        "*pres + ≥10 m ileri top taşıma* sayısını sprint vekili olarak kullanır; bu, fiziksel yorgunluktan çok "
        "taktik rol ve oyun durumuna bağlıdır. Yorgunluk sonuçları bu vekilin sonucudur, gerçek sprint düşüşünün değil."
    )
    L.append(
        "- Hava topu: yalnızca 'Aerial Lost' düelloları işlenir (kazanan rakibe yazılır); eşleşmesiz kazanımlar düşer. "
        "Ball Recovery, Block, Dribble, 50/50 eşlenmedi; Tactical Shift ile pozisyon değişiklikleri izlenmez."
    )
    L.append(
        "- Dakika = kesintisiz geçen süre; 15 dk pencereler yayın saatine göre değil gerçek süreye göredir. Uzatma "
        "devreleri dahil, penaltı atışları hariç."
    )
    L.append(
        "- Örnekler bağımsız değildir: ardışık dakikalar ve aynı maçtaki uyarılar korelasyonludur; GA'lar (Wilson, uyarı "
        "başına bağımsızlık varsayar) bu yüzden **iyimser** (dar) kabul edilmelidir. Turnuva maçları (Dünya Kupası, EURO) "
        "kulüp liglerini temsil etmeyebilir."
    )
    L.append(
        "- Bench önerileri burada yalnızca maç kadrosundan (StatsBomb lineups) yapılır; yaş/stil etiketi yoktur "
        "(uydurulmadı), bu yüzden özellik uyumu pozisyon varsayımına dayanır."
    )
    L.append("")
    L.append(f"Ham sonuçlar: `football_agent/reports/live_eval.json`. Maç kimlikleri: {len(rep['match_ids'])} adet.\n")
    L.append(f"*{rep['source']['attribution']}*\n")
    return "\n".join(L)
