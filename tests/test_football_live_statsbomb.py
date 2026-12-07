"""StatsBomb open-data adapter + evaluation, on a small REAL fixture (offline).

Fixture: FIFA World Cup 2022 final (match 3869685), first half, from
https://github.com/statsbomb/open-data — data provided by StatsBomb (Hudl).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest

from football_agent.live import evaluate as ev
from football_agent.live import statsbomb as sb
from football_agent.live.analyzer import analyze
from football_agent.live.cli_hooks import register
from football_agent.live.models import EVENT_TYPES

FIX = Path(__file__).parent / "fixtures" / "statsbomb"
MID = 3869685


@pytest.fixture(scope="module")
def raw():
    return json.loads((FIX / f"events_{MID}_h1.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def lineups():
    return json.loads((FIX / f"lineups_{MID}.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def match(raw, lineups):
    meta = json.loads((FIX / f"match_{MID}.json").read_text(encoding="utf-8"))
    return {"match_id": MID, "meta": meta, "raw": raw, "lineups": lineups,
            "home": "Argentina", "away": "France", "events": sb.convert_events(raw, lineups)}


def test_cache_dir_env(monkeypatch, tmp_path):
    monkeypatch.setenv("FOOTBALL_AGENT_CACHE", str(tmp_path))
    assert sb.cache_dir() == tmp_path / "statsbomb"
    with pytest.raises(FileNotFoundError):
        sb.fetch_json("competitions.json", offline=True)
    (tmp_path / "statsbomb").mkdir()
    (tmp_path / "statsbomb" / "competitions.json").write_text("[1]")
    assert sb.fetch_json("competitions.json", offline=True) == [1]


def test_convert_schema_and_frame(match):
    evs = match["events"]
    assert evs and all(e.type in EVENT_TYPES for e in evs)
    assert [e.minute for e in evs] == sorted(e.minute for e in evs)
    assert {e.team for e in evs} == {"argentina", "france"}
    for e in evs:
        if e.x is not None:
            assert 0 <= e.x <= 100 and 0 <= e.y <= 100


def test_real_facts_survive(match):
    """Known facts of the 2022 final first half: Messi pen (23'), Di María (36'),
    Dembélé → Kolo Muani at 40'."""
    goals = [e for e in match["events"] if e.type == "goal"]
    assert len(goals) == 2 and {g.team for g in goals} == {"argentina"}
    assert any(g.meta.get("penalty") for g in goals)
    assert all(0 < g.xg < 1 for g in goals)
    subs = [e for e in match["events"] if e.type == "substitution" and e.team == "france"]
    assert subs and subs[0].meta["off"] == "Ousmane Dembélé"
    assert subs[0].meta["on"].startswith("Randal Kolo")  # StatsBomb nickname
    assert 40 <= subs[0].minute < 41
    # sprint proxy present and labelled, can be disabled
    sprints = [e for e in match["events"] if e.type == "sprint"]
    assert sprints and all(e.meta.get("proxy") for e in sprints)
    no = sb.convert_events(match["raw"], match["lineups"], sprint_proxy=False)
    assert not [e for e in no if e.type == "sprint"]


def test_lineups_and_club(match):
    xi = sb.starting_lineups(match["raw"], match["lineups"])
    assert len(xi["argentina"]) == 11 and len(xi["france"]) == 11
    assert ("Lionel Messi", "RW") in xi["argentina"]
    club = sb.build_club("France", match["raw"], match["lineups"], bench_positions=False)
    starters = [p for p in club.squad if p.role == "starter"]
    assert len(starters) == 11
    assert all(p.position == "?" for p in club.squad if p.role != "starter")  # leak-free
    assert all(p.age is None for p in club.squad)  # not fabricated


def test_replay_no_lookahead(match):
    for t, state in sb.replay_states(match):
        if t == 30:
            assert state.score == {"argentina": 1, "france": 0}
            break
    assert analyze(state, "argentina") is not None


def test_timeline_and_dashboard(match, tmp_path, monkeypatch):
    tl = sb.build_timeline_from_statsbomb(match)
    assert tl["simulated"] is False and "StatsBomb" in tl["note"]
    assert tl["frames"][-1]["score"]["argentina"] == 2
    assert any(f["insights"] for f in tl["frames"])
    monkeypatch.setattr(sb, "load_match", lambda *a, **k: match)
    monkeypatch.setattr(sb, "find_match_meta", lambda *a, **k: match["meta"])
    out = sb.build_dashboard_from_statsbomb(MID, tmp_path / "panel.html")
    html = out.read_text(encoding="utf-8")
    assert "__DATA__" not in html and "StatsBomb" in html


def test_evaluate_match_and_report(match):
    res = ev.evaluate_match(match)
    assert res["base"] and isinstance(res["firings"], list)
    for f in res["firings"]:
        assert f["hit"] in (True, False, None)
        if "sub" in f:
            assert "rec_player_used" not in f["sub"]
    agg = ev.aggregate([res])
    rep = {"generated_at": "x", "source": {"attribution": sb.ATTRIBUTION}, "competitions": ["t"],
           "match_ids": [MID], "failed": [], "runtime_s": 0, **agg}
    md = ev.render_markdown(rep)
    assert "StatsBomb" in md and "Sınırlamalar" in md


def test_outcomes_windows():
    from football_agent.live.models import Event

    evs = [Event(5, "a", "shot", "x", 90, 10, False, 0.2),
           Event(12, "b", "pass", "y", 50, 50, True),
           Event(20, "a", "substitution", meta={"off": "x", "on": "z", "position": "ST"})]
    o = ev.Outcomes.from_events(evs)
    assert o.xg("a", 0, 10) == pytest.approx(0.2)
    assert o.subbed_off("a", "x", 10, 25) and not o.subbed_off("a", "x", 0, 15)
    assert ev.wilson(5, 10)[0] < 0.5 < ev.wilson(5, 10)[1]


def test_cli_register():
    p = argparse.ArgumentParser()
    register(p.add_subparsers(dest="cmd"))
    a = p.parse_args(["live-real", "play", "3869685", "--focus", "france"])
    assert a.match_id == MID and callable(a.fn)
    a = p.parse_args(["live-eval", "--limit", "5", "--comp", "43:106"])
    assert a.limit == 5 and a.comp == ["43:106"]


def test_eval_review_time_matched_base_and_cluster_ci():
    """Review fix: base rates are matched to the firing's 5-minute bucket; CI resamples matches."""
    from football_agent.live import evaluate as ev

    # outcome is time-dependent: always true late, never early
    base = [{"team": "a", "t": float(t), "kind": "fatigue_base", "hit": t >= 60} for t in range(10, 90)]
    firings = [{"match_id": i, "team": "a", "t": 70.0, "key": "fatigue", "severity": "act", "position": "CM",
                "lane": None, "player": "x", "hit": i % 2 == 0, "cont": None, "opp_xg10": None}
               for i in range(10)]
    agg = ev.aggregate([{"match_id": 1, "firings": firings, "base": base, "n_subs": 0}])
    row = agg["insights"]["fatigue"]
    assert row["base_rate"] == 1.0          # time-matched: bucket 70-75 is all hits
    assert row["base_rate_unmatched"] < 0.5  # unmatched base would flatter the rule
    lo, hi = row["precision_ci95_match_bootstrap"]
    assert lo <= 0.5 <= hi
    assert ev.cluster_ci([{"match_id": 1, "hit": True}]) is None
