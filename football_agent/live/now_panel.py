"""Self-contained "Canlı Maç" page: replays recorded matches, or follows a live one from our server."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable, Optional

from .advice_check import REPORT as CHECK
from .goal_fit import REPORT
from .now_replay import frames, load

TEMPLATE = Path(__file__).with_name("now.html")


def _slim(f: dict[str, Any]) -> dict[str, Any]:
    f = {k: v for k, v in f.items() if k not in ("kickoff", "why_no_forecast", "strength_known")}
    if f["forecast"]:
        f["forecast"] = {k: v for k, v in f["forecast"].items() if k not in ("variant", "horizon_min")}
    for s in ("home", "away"):
        f[s] = {k: v for k, v in f[s].items() if k not in ("off", "facts", "coach", "formation")}
    f["advice"] = {s: [{k: v for k, v in a.items() if k not in ("out_id", "at", "key")} for a in f["advice"][s]] for s in ("home", "away")}
    return f


def evidence() -> Optional[dict[str, Any]]:
    if not REPORT.exists():
        return None
    r = json.loads(REPORT.read_text(encoding="utf-8"))
    t, s = r["tournaments_2018_2024"], r["substitution"]
    m = t["models"]["shots"]
    return {"matches": t["matches"], "trained": sum(r["training"].values()), "auc_goal": m["auc_next_any"],
            "auc_team": m["auc_next_team"], "ht_hit": m["result_hit_at_ht"], "goal_rate": t["goal_next_rate"],
            "cal": m["calibration_home_win"], "gain_result": m["gain_result"], "sub_auc": s["auc"],
            "sub_top3": s["top3_hit_rate"], "sub_random": s["random_player_rate"], "sub_matches": sum(s["tournaments"].values()),
            "added": r["stoppage"]["expected"][1], "advice": _advice_evidence()}


def _advice_evidence() -> Optional[dict[str, Any]]:
    if not CHECK.exists():
        return None
    sets = json.loads(CHECK.read_text(encoding="utf-8"))["sets"].values()
    n = sum(s["sub_advice"] for s in sets)
    mean = lambda k: round(sum(s[k] * s["sub_advice"] for s in sets) / n, 3)  # noqa: E731
    return {"matches": sum(s["matches"] for s in sets), "n": n, "hit": mean("taken_off_within_15"),
            "random": mean("random_player_within_15"), "later": mean("taken_off_before_90")}


def page(data: dict[str, Any]) -> str:
    blob = json.dumps({**data, "evidence": evidence()}, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return TEMPLATE.read_text(encoding="utf-8").replace("__DATA__", blob)


def build_replay(match_ids: Iterable[int], out: Path, offline: bool = False) -> Path:
    games = []
    for mid in match_ids:
        match = load(mid, offline=offline)
        fr = [_slim(f) for f in frames(match)]
        games.append({"id": mid, "date": match["meta"]["match_date"], "league": fr[0]["league"], "frames": fr})
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page({"mode": "replay", "games": games}), encoding="utf-8")
    return out
