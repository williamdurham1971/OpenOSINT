"""Did real coaches do what the advice said? World Cup 2022 and Euro 2024, minute by minute.

This measures agreement with professional coaches, not whether a change helped. The substitution model was
fitted on these tournaments among others, so read the result next to the left-out test in goal_model.json."""

from __future__ import annotations

import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from . import statsbomb as sb
from .now_replay import frames, load

REPORT = Path(__file__).resolve().parent.parent / "reports" / "advice_check.json"
SETS = {"World Cup 2022": (43, 106), "Euro 2024": (55, 282)}
WINDOW = 15


def _t(half: str, minute: float) -> float:
    return minute + (100 if half in ("2H", "HT") else 0)


def one(match_id: int) -> dict[str, Any]:
    match = load(match_id)
    fr = list(frames(match))
    ids = {match["home"]: "home", match["away"]: "away"}
    off: dict[str, dict[Any, tuple[float, Any]]] = {"home": {}, "away": {}}
    for e in match["raw"]:
        if e["type"]["name"] == "Substitution" and e["period"] <= 2:
            off[ids[e["team"]["name"]]][e["player"]["id"]] = (
                e["minute"] + (100 if e["period"] == 2 else 0), e["substitution"]["replacement"]["id"])
    names = sb.player_names(match["lineups"])
    subs, ideas, empty = [], 0, 0
    for side in ("home", "away"):
        items = [a for f in fr for a in f["advice"][side]]
        ideas += sum(a["kind"] == "idea" for a in items)
        empty += not items
        for a in items:
            if a["kind"] != "sub":
                continue
            t0 = a["at"]
            real = off[side].get(a["out_id"])
            hit = bool(real and t0 <= real[0] < t0 + WINDOW)
            # everyone in the outfield at that minute, for comparison: 10 minus sendings-off
            taken = sum(1 for when, _ in off[side].values() if t0 <= when < t0 + WINDOW)
            subs.append({"hit": hit, "later": bool(real), "random": taken / 10,
                         "in_first": hit and names.get(real[1]) == a["in"],
                         "in_listed": hit and names.get(real[1]) in [a["in"], *a["or"]]})
    return {"subs": subs, "ideas": ideas, "empty": empty}


def run(write: bool = True, workers: int = 4) -> dict[str, Any]:
    out: dict[str, Any] = {"source": sb.ATTRIBUTION, "window_min": WINDOW, "sets": {}}
    for name, ids in SETS.items():
        with ProcessPoolExecutor(workers) as ex:
            res = list(ex.map(one, [m["match_id"] for m in sb.matches(*ids)]))
        subs = [s for r in res for s in r["subs"]]
        hits = [s for s in subs if s["hit"]]

        def share(key: str, rows: list[dict[str, Any]]) -> float:
            return round(sum(r[key] for r in rows) / max(1, len(rows)), 3)

        out["sets"][name] = {
            "matches": len(res), "teams_without_any_advice": sum(r["empty"] for r in res),
            "ideas_per_team": round(sum(r["ideas"] for r in res) / len(res) / 2, 1),
            "subs_per_team": round(len(subs) / len(res) / 2, 1), "sub_advice": len(subs),
            "taken_off_within_15": share("hit", subs), "random_player_within_15": share("random", subs),
            "taken_off_before_90": share("later", subs),
            "replacement_first_choice": share("in_first", hits), "replacement_in_list": share("in_listed", hits)}
    if write:
        REPORT.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return out
