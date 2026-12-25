"""Did real coaches do what the advice said? World Cup 2022 and Euro 2024, minute by minute.

This measures agreement with professional coaches, not whether a change helped. The substitution model was
fitted on these tournaments among others, so read the result next to the left-out test in goal_model.json."""

from __future__ import annotations

import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from . import statsbomb as sb
from .now_replay import _names, frames, load

REPORT = Path(__file__).resolve().parent.parent / "reports" / "advice_check.json"
SETS = {"World Cup 2022": (43, 106), "Euro 2024": (55, 282)}
WINDOW = 15


def one(match_id: int) -> dict[str, Any]:
    match = load(match_id)
    fr = list(frames(match))
    ids = {match["home"]: "home", match["away"]: "away"}
    off: dict[str, dict[Any, tuple[float, Any]]] = {"home": {}, "away": {}}
    for e in match["raw"]:
        if e["type"]["name"] == "Substitution" and e["period"] <= 2:
            off[ids[e["team"]["name"]]][e["player"]["id"]] = (
                e["minute"] + (100 if e["period"] == 2 else 0), e["substitution"]["replacement"]["id"])
    names = _names(match)
    subs, ideas, empty, back = [], 0, 0, 0
    for side in ("home", "away"):
        items = [a for f in fr for a in f["advice"][side]]
        ideas += sum(a["kind"] == "idea" for a in items)
        empty += not items
        # a name that leaves the screen for "nothing stands out" and then returns
        shown = [(f["now"][side].get("out_id"), f["now"][side]["kind"]) for f in fr if f["now"]]
        runs = [x for i, x in enumerate(shown) if i == 0 or x != shown[i - 1]]
        back += sum(a[0] is not None and a[0] == c[0] and b[1] == "wait" for a, b, c in zip(runs, runs[1:], runs[2:]))
        for a in items:
            if a["kind"] != "sub":
                continue
            t0 = a["at"]
            real = off[side].get(a["out_id"])
            hit = bool(real and t0 <= real[0] < t0 + WINDOW)
            # everyone in the outfield at that minute, for comparison: 10 minus sendings-off
            taken = sum(1 for when, _ in off[side].values() if t0 <= when < t0 + WINDOW)
            subs.append({"who": (match_id, a["out_id"]), "hit": hit, "later": bool(real), "random": taken / 10, "first": a["first"],
                         "in_named": hit and names.get(real[1]) in a["named"],
                         "in_listed": hit and names.get(real[1]) in [*a["named"], *a["or"]]})
    return {"subs": subs, "ideas": ideas, "empty": empty, "back": back}


def run(write: bool = True, workers: int = 4) -> dict[str, Any]:
    out: dict[str, Any] = {"source": sb.ATTRIBUTION, "window_min": WINDOW, "sets": {}}
    for name, ids in SETS.items():
        with ProcessPoolExecutor(workers) as ex:
            res = list(ex.map(one, [m["match_id"] for m in sb.matches(*ids)]))
        subs = [s for r in res for s in r["subs"]]
        hits, first = [s for s in subs if s["hit"]], [s for s in subs if s["first"]]

        def share(key: str, rows: list[dict[str, Any]]) -> float:
            return round(sum(r[key] for r in rows) / max(1, len(rows)), 3)

        out["sets"][name] = {
            "matches": len(res), "teams_without_any_advice": sum(r["empty"] for r in res),
            "ideas_per_team": round(sum(r["ideas"] for r in res) / len(res) / 2, 1),
            "subs_per_team": round(len(subs) / len(res) / 2, 1), "sub_advice": len(subs), "men": len({s["who"] for s in subs}),
            "taken_off_within_15": share("hit", subs), "random_player_within_15": share("random", subs),
            "taken_off_before_90": share("later", subs),
            "on_screen": len(first), "on_screen_within_15": share("hit", first), "on_screen_random": share("random", first),
            "names_that_left_and_came_back": sum(r["back"] for r in res),
            "taken_off_as_said": len(hits), "replacement_named": share("in_named", hits), "replacement_in_list": share("in_listed", hits)}
    if write:
        REPORT.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return out
