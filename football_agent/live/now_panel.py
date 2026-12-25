"""Self-contained "Canlı Maç" page: replays recorded matches, or follows a live one from our server."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable, Optional

from .advice_check import REPORT as CHECK
from .facts import REPORT as FACTS_REPORT
from .facts import load_facts
from .goal_fit import REPORT
from .goals import load_model
from .now import COUNTS
from .now_replay import frames, load, shots

TEMPLATE = Path(__file__).with_name("now.html")


def frame(r: dict[str, Any]) -> dict[str, Any]:
    """One report as the page needs it. Events and line-ups are stored once per match (see ``game``)."""
    fc = r["forecast"]
    return {
        "status": r["status"], "minute": r["minute"], "extra": r["extra"],
        **{s: {"name": r[s]["name"], "goals": r[s]["goals"], "red": r[s]["red"],
               "stats": {k: round(v, 6) if isinstance(v, float) else v for k, v in r[s]["stats"].items()},
               "subs": r[s]["subs_used"], "windows": r[s]["windows_used"], "left": r[s]["subs_left"]} for s in ("home", "away")},
        "forecast": fc and {"result": fc["result"], "any": fc["goal_next"]["any"], "more": fc["another_goal"],
                            "again": [fc["scores_again"][s] for s in ("home", "away")], "grid": fc["grid"], "if_goal": fc["if_goal"]},
        "pl": {s: [[p["id"], p["off"], p["goal"]] for p in r[s]["squad"] if "off" in p] for s in ("home", "away")},
        "advice": {s: [{k: a[k] for k in ("kind", "title", "why", "or", "out_id", "in", "in_id", "first", "score", "minute", "extra", "half", "named") if k in a}
                       for a in r["advice"][s]] for s in ("home", "away")},
        "now": r["now"],
    }


def _event_key(e: dict[str, Any]) -> str:
    return json.dumps([e.get(k) for k in ("type", "team", "half", "label", "player", "pid", "off_id", "on_id", "off", "on", "detail", "bench")])


def game(reports: list[dict[str, Any]], counts: bool = True) -> dict[str, Any]:
    """Reports of one match in time order -> frames plus what is stored only once. A live feed may correct a
    line-up, withdraw a goal or send an event late, so squads and events are collected from all reports; ``ev``
    is the number of events a frame has, or their places in the common list when it is not simply the first few."""
    last = reports[-1]
    squad: dict[str, dict[Any, dict[str, Any]]] = {"home": {}, "away": {}}
    events: dict[str, dict[str, Any]] = {}
    place: dict[str, int] = {}
    for r in reports:
        for s in ("home", "away"):
            for p in r[s]["squad"]:
                squad[s][p["id"]] = p  # keeps the first place in the list, with the newest details
        for e in r["events"]:
            events.setdefault(_event_key(e), e)
            place.setdefault(_event_key(e), len(place))
    index = {s: {pid: i for i, pid in enumerate(squad[s])} for s in ("home", "away")}
    frames_, texts, acts = [], {}, []
    seen: dict[tuple[str, Any, str], float] = {}
    for n, r in enumerate(reports):
        f = frame(r)
        ev = [place[_event_key(e)] for e in r["events"]]
        f["ev"] = len(ev) if ev == list(range(len(ev))) else ev
        for s in ("home", "away"):
            f["pl"][s] = [[index[s][pid], off, goal] for pid, off, goal in f["pl"][s]]
            if counts:  # the page adds these steps up again, so a player's numbers follow the slider
                for p in r[s]["squad"]:
                    for k in COUNTS if p["count"] else ():  # a count that vanished was taken back (a goal after VAR)
                        v = p["count"].get(k, 0)
                        step = v - seen.get((s, p["id"], k), 0)
                        if step:
                            acts.append([n, "ha".index(s[0]), index[s][p["id"]], COUNTS.index(k), step])
                            seen[(s, p["id"], k)] = v
        if f["now"]:  # the same line stays true for many minutes: store it once
            f["now"] = [texts.setdefault(json.dumps(f["now"][s], ensure_ascii=False), len(texts)) for s in ("home", "away")]
        frames_.append(f)
    return {
        "league": last["league"], "knockout": last["knockout"], "neutral": last["neutral"], "after": last["after"], "kickoff": last["kickoff"],
        "strength": last["strength_known"], "events": list(events.values()),
        # a line that is only assumed (he came on for somebody of that line) is not shown as known
        "squad": {s: [[p["id"], p["name"], None if p.get("assumed") else p["line"], p["starter"], p["rating"]] for p in squad[s].values()] for s in ("home", "away")},
        # does the feed send player totals at all? if not, a zero would be invented
        "counted": {s: any(p["count"] for p in squad[s].values()) for s in ("home", "away")},
        "counts": list(COUNTS), "acts": acts, "texts": [json.loads(t) for t in texts], "frames": frames_,
    }


def evidence() -> Optional[dict[str, Any]]:
    if not REPORT.exists():
        return None
    r = json.loads(REPORT.read_text(encoding="utf-8"))
    t, s = r["tournaments_2018_2024"], r["substitution"]
    m = t["models"]["shots"]
    return {"matches": t["matches"], "trained": sum(r["training"].values()), "auc_goal": m["auc_next_any"],
            "auc_team": m["auc_next_team"], "ht_hit": m["result_hit_at_ht"], "goal_rate": t["goal_next_rate"],
            "cal": m["calibration_win"], "gain_result": m["gain_result"], "sub_auc": s["auc"],
            "sub_top3": s["top3_hit_rate"], "sub_random": s["random_player_rate"], "sub_matches": sum(s["tournaments"].values()),
            "advice": _advice_evidence(), "players": _player_evidence()}


def _advice_evidence() -> Optional[dict[str, Any]]:
    if not CHECK.exists():
        return None
    sets = json.loads(CHECK.read_text(encoding="utf-8"))["sets"].values()
    n = sum(s["sub_advice"] for s in sets)
    mean = lambda k: round(sum(s[k] * s["sub_advice"] for s in sets) / n, 3)  # noqa: E731
    as_said = sum(s["taken_off_as_said"] for s in sets)
    return {"matches": sum(s["matches"] for s in sets), "n": n, "men": sum(s["men"] for s in sets), "hit": mean("taken_off_within_15"),
            "random": mean("random_player_within_15"), "later": mean("taken_off_before_90"),
            "named": round(sum(s["replacement_named"] * s["taken_off_as_said"] for s in sets) / max(1, as_said), 3)}


def _player_evidence() -> Optional[dict[str, Any]]:
    if not FACTS_REPORT.exists():
        return None
    r = json.loads(FACTS_REPORT.read_text(encoding="utf-8"))
    return {"matches": r["off_before_end"]["matches"], "first3": r["off_before_end"]["first_three_taken_off"],
            "mate": r["off_before_end"]["random_team_mate"], "goals": r["scorer"]["goals"], "scorer3": r["scorer"]["in_first_three"],
            "what_if": [r["goal_what_if"][k] for k in ("goals", "said_scorer_wins", "happened")]}


def constants() -> dict[str, Any]:
    """Averages and counts the page compares the match with."""
    m, f = load_model(), load_facts()
    return {"avg": m["expected"], "added": m["stoppage"]["expected"],
            "facts": {k: f[k] for k in ("state", "state_home", "changes", "red")}}


def page(data: dict[str, Any]) -> str:
    blob = json.dumps({**data, **constants(), "evidence": evidence()}, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    # without a doctype browsers fall back to old layout rules; the template itself has none, so that it can be embedded
    return "<!doctype html>\n" + TEMPLATE.read_text(encoding="utf-8").replace("__DATA__", blob)


def build_replay(match_ids: Iterable[int], out: Path, offline: bool = False) -> Path:
    games = []
    for mid in match_ids:
        match = load(mid, offline=offline)
        games.append({"id": mid, "date": match["meta"]["match_date"], **game(list(frames(match))), "shots": shots(match)})
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page({"mode": "replay", "games": games}), encoding="utf-8")
    return out
