"""In-play goal forecast, live report and the API-Football watcher (no network).

The API-Football payloads below are SYNTHETIC: they follow the documented shape of ``/fixtures?id=`` but
were never compared with a real response. The StatsBomb part uses the real recorded fixture."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from football_agent.live import now_replay
from football_agent.live.advise import Advisor
from football_agent.live.goals import (
    LiveInput,
    TeamLive,
    bin_of,
    forecast,
    load_model,
    strength,
    sub_probability,
)
from football_agent.live.now import _windows, parse_fixture, report
from football_agent.live.watch import BudgetSpent, LiveWatch
from football_agent.providers.api_football import APIError

FIX = Path(__file__).parent / "fixtures" / "statsbomb"


# ------------------------------------------------------------------ model
def _fc(minute=60, h=0, a=0, period=2, **kw):
    return forecast(LiveInput(period, minute, TeamLive(goals=h, **kw.pop("home", {})), TeamLive(goals=a, **kw.pop("away", {})), **kw))


def test_probabilities_are_consistent():
    f = _fc(h=1, home={"shots": 8, "on_target": 3}, away={"shots": 5, "on_target": 1})
    assert f["variant"] == "shots"
    assert sum(f["result"].values()) == pytest.approx(1, abs=1e-3)
    n = f["goal_next"]
    assert max(n["home"], n["away"]) < n["any"] < n["home"] + n["away"]
    assert f["another_goal"] > n["any"]


def test_equal_teams_on_neutral_ground_are_symmetric():
    f = _fc(minute=0, period=1, neutral=True)
    assert f["variant"] == "base"
    assert f["result"]["home"] == pytest.approx(f["result"]["away"], abs=2e-3)
    assert _fc(minute=0, period=1)["result"]["home"] > f["result"]["home"]  # home advantage


def test_direction_of_effects():
    base = _fc(h=1)["result"]["home"]
    assert _fc(h=2)["result"]["home"] > base
    assert _fc(h=1, minute=80)["result"]["home"] > base  # a lead is worth more late
    assert _fc(h=1, home={"red": 1})["result"]["home"] < base
    assert _fc(h=1, away={"attack": 0.4})["result"]["home"] < base
    many, few = ({"shots": s, "on_target": 2} for s in (15, 3))
    assert _fc(home=many, away=few)["goal_next"]["home"] > _fc(home=few, away=few)["goal_next"]["home"]


def test_announced_stoppage_time_changes_late_risk():
    short, long = (_fc(minute=89, stoppage=(None, m))["another_goal"] for m in (2, 10))
    assert long > short * 1.8
    assert _fc(minute=99, h=1)["result"]["home"] > 0.97  # past the expected end, but never certain
    assert _fc(minute=99, h=1)["result"]["home"] < 1


def test_bins_and_strength():
    assert [bin_of(1, 0), bin_of(1, 44.9), bin_of(1, 47), bin_of(2, 45), bin_of(2, 89.9), bin_of(2, 93)] == [0, 8, 9, 10, 18, 19]
    assert strength(0, 0, 0, 1.3) == (0.0, 0.0)
    att, dfc = strength(40, 10, 20, 1.3)
    assert att > 0 > dfc


def test_model_file_states_its_limits():
    m = load_model()
    assert "1.2.2" in m["licence"] and sum(m["training"].values()) == 1517
    assert m["stoppage"]["expected"][1] > m["stoppage"]["trained"][1]


def test_sub_probability():
    kw = dict(entered=False, lead=0, used=1)
    assert sub_probability(30, "F", False, **kw) is None and sub_probability(60, "G", False, **kw) is None
    f, d = (sub_probability(65, x, False, **kw) for x in "FD")
    assert f > d > 0
    assert sub_probability(65, "M", True, **kw) > sub_probability(65, "M", False, **kw)
    assert sub_probability(65, "F", False, True, 0, 1) < f  # a substitute is rarely taken off again
    never, always = (sub_probability(65, "F", False, past=h, **kw) for h in ((5, 0), (5, 5)))
    assert never < f < always  # a player who always stays on is not a candidate just for his position


# ------------------------------------------------------------------ synthetic API-Football payload
def _payload(status="2H", elapsed=70, extra=None, goals=(0, 1), events=(), stats=True):
    def lineup(tid, base):
        pos = "G" + "D" * 4 + "M" * 3 + "F" * 3
        return {"team": {"id": tid, "name": f"T{tid}"}, "coach": {"name": f"C{tid}"}, "formation": "4-3-3",
                "startXI": [{"player": {"id": base + i, "name": f"P. Starter{base + i}", "pos": p}} for i, p in enumerate(pos)],
                "substitutes": [{"player": {"id": base + 50 + i, "name": f"S. Bench{base + i}", "pos": p}} for i, p in enumerate("GDMF")]}

    def st(tid, shots):
        return {"team": {"id": tid}, "statistics": [
            {"type": "Total Shots", "value": shots}, {"type": "Shots on Goal", "value": None},
            {"type": "Ball Possession", "value": "54%"}, {"type": "expected_goals", "value": None}, {"type": "Red Cards", "value": None}]}

    return {"fixture": {"id": 7, "date": "2026-12-26T15:00:00+00:00", "status": {"short": status, "elapsed": elapsed, "extra": extra}},
            "league": {"id": 39, "name": "L", "season": 2026}, "teams": {"home": {"id": 1, "name": "T1"}, "away": {"id": 2, "name": "T2"}},
            "goals": {"home": goals[0], "away": goals[1]}, "events": list(events), "lineups": [lineup(1, 100), lineup(2, 200)],
            "statistics": [st(1, 9), st(2, 4)] if stats else [], "players": []}


def _ev(kind, detail, player, assist=None, team=1, elapsed=60, extra=None):
    return {"time": {"elapsed": elapsed, "extra": extra}, "team": {"id": team}, "type": kind, "detail": detail,
            "player": {"id": player, "name": f"n{player}"}, "assist": {"id": assist, "name": f"n{assist}"}}


def test_parse_fixture():
    m = parse_fixture(_payload(events=[
        _ev("subst", "Substitution 1", 108, 153, elapsed=58),  # player going off named first
        _ev("subst", "Substitution 1", 252, 205, team=2, elapsed=59),  # player coming on named first
        _ev("Card", "Yellow Card", 101), _ev("Card", "Second Yellow card", 206, team=2, elapsed=66),
        _ev("Goal", "Missed Penalty", 209, team=2), _ev("Goal", "Normal Goal", 209, team=2, elapsed=45, extra=2)]))
    h, a = m.home, m.away
    assert not h.players[108].on and h.players[153].on and h.players[153].entered == 58
    assert not a.players[205].on and a.players[252].on
    assert h.players[101].yellow and a.players[206].red and not a.players[206].on and a.red == 1
    assert [e["minute"] for e in m.events if e["type"] == "goal"] == [47]
    assert h.stats["on_target"] == 0 and h.stats["xg"] is None and h.stats["possession"] == 54  # null count is 0, null xG unknown
    assert len(h.on_pitch()) == 11 and len(a.on_pitch()) == 10


def test_report_from_payload():
    r = report(parse_fixture(_payload()))
    assert r["forecast"]["variant"] == "shots"
    off = r["home"]["off"]
    assert len(off) == 3 and off[0]["p"] >= off[1]["p"] and all(o["line"] != "G" for o in off)
    firsts = [o["in"][0]["id"] for o in off if o["in"]]
    assert len(firsts) == len(set(firsts))  # one bench player is not the first choice twice
    assert r["away"]["last15"] is None  # no earlier poll, so nothing is claimed
    r = report(parse_fixture(_payload(stats=False)))
    assert r["forecast"]["variant"] == "base" and r["home"]["stats"] == {}
    for s in ("NS", "ET", "P", "FT"):
        r = report(parse_fixture(_payload(status=s)))
        assert r["forecast"] is None and r["why_no_forecast"] and r["home"]["off"] == []


def test_substitution_windows():
    assert _windows([(2, 45), (2, 60), (2, 61), (2, 75)]) == 2  # half-time is free, 60'/61' is one stoppage
    evs = [_ev("subst", "s", p, q, elapsed=e) for p, q, e in ((108, 153, 50), (107, 152, 60), (101, 151, 69))]
    r = report(parse_fixture(_payload(events=evs)))
    assert r["home"]["windows_used"] == 3 and r["home"]["subs_left"] == 0 and r["home"]["off"] == []


# ------------------------------------------------------------------ watcher
class FakeClient:
    daily_remaining = 90

    def __init__(self, status=("1H",), stats_error=None, error=None):
        self.calls, self.status, self.stats_error, self.error = [], list(status), stats_error, error

    def get(self, endpoint, params, use_cache=True):
        self.calls.append((endpoint, params))
        assert use_cache is False
        if self.error:
            raise APIError("u", self.error)
        if endpoint == "teams/statistics":
            if self.stats_error:
                raise APIError("u", self.stats_error)
            return {"response": {"fixtures": {"played": {"total": 10}}, "goals": {"for": {"total": {"total": 20}}, "against": {"total": {"total": 5}}}}}
        if "last" in params:
            return {"response": [{"fixture": {"id": params["team"] * 10 + i, "status": {"short": "FT"}}} for i in range(3)]}
        if "ids" in params:  # three earlier matches of T1: starter 110 came off in each of them
            return {"response": [_payload(status="FT", events=[_ev("subst", "s", 110, 153)]) for _ in range(3)]}
        s = self.status.pop(0) if len(self.status) > 1 else self.status[0]
        return {"response": [_payload(status=s, elapsed=30 if s == "1H" else 70)]}


def test_watch_never_polls_faster_than_a_minute():
    t = [1000.0]
    c = FakeClient(["1H", "2H"])
    w = LiveWatch(c, clock=lambda: t[0])
    assert w.poll(7)["status"] == "1H" and len(c.calls) == 6  # match, two season totals, three for player history
    t[0] += 30
    assert w.poll(7)["age_s"] == 30 and len(c.calls) == 6
    t[0] += 31
    assert w.poll(7)["status"] == "2H" and len(c.calls) == 7
    assert len(w.track(7)) == 2


def test_watch_stays_inside_the_budget():
    t = [0.0]
    c = FakeClient(["2H"])
    w = LiveWatch(c, budget=9, clock=lambda: t[0])
    waits = []

    def sleep(s):
        waits.append(s)
        t[0] += s

    t[0] = 1000.0
    assert "budget" in w.run(7, lambda r: None, sleep) and len(c.calls) == 9
    assert min(waits) >= 60
    with pytest.raises(BudgetSpent):
        w.fixtures()


def test_watch_stops_at_full_time_and_on_errors():
    seen = []
    c = FakeClient(["2H", "FT"])
    t = [1000.0]
    w = LiveWatch(c, clock=lambda: t.__setitem__(0, t[0] + 100) or t[0])
    assert w.run(7, seen.append, lambda s: None) == "match over" and seen[-1]["status"] == "FT"
    c = FakeClient(error={"access": "Your account is suspended"})
    with pytest.raises(APIError):
        LiveWatch(c).run(7, seen.append, lambda s: None)
    assert len(c.calls) == 1  # no retry


def test_plan_limit_on_season_totals_is_reported_not_fatal():
    r = LiveWatch(FakeClient(stats_error={"plan": "Free plans do not have access to this season"})).poll(7)
    assert r["strength_known"] is False and "Free plans" in r["note"] and r["forecast"]
    with pytest.raises(APIError):
        LiveWatch(FakeClient(stats_error={"access": "suspended"})).poll(7)


def test_player_history_reaches_the_advice():
    w = LiveWatch(FakeClient(["2H"]))
    off = {o["id"]: o for o in w.poll(7)["home"]["off"]}
    assert off[110]["past"] == [3, 3] and off[110]["p"] == max(o["p"] for o in off.values())
    ids = next(p["ids"] for e, p in w.client.calls if "ids" in p)
    assert ids == "10-11-12-20-21-22"  # one request for both teams


def test_server_stops_calling_after_an_error(monkeypatch):
    from fastapi.testclient import TestClient

    from football_agent.api import app
    from football_agent.live import api as live_api

    c = FakeClient(error={"access": "suspended"})
    monkeypatch.setattr(live_api, "_WATCH", {"w": LiveWatch(c)})
    http = TestClient(app)
    assert http.get("/live/now/7").status_code == 502
    assert http.get("/live/now/7").status_code == 503 and len(c.calls) == 1
    monkeypatch.setattr(live_api, "_WATCH", {"w": LiveWatch(FakeClient())})
    j = http.get("/live/now/7").json()
    assert j["now"]["forecast"] and len(j["frames"]) == 1
    page = http.get("/live/panel?fixture=7").text
    assert '"mode":"live","fixture":7' in page and "__DATA__" not in page


# ------------------------------------------------------------------ recorded real match
def _match(raw=None):
    def j(name):
        return json.loads((FIX / name).read_text(encoding="utf-8"))

    return {"match_id": 3869685, "meta": j("match_3869685.json"), "lineups": j("lineups_3869685.json"),
            "raw": raw or j("events_3869685_h1.json")}


def test_replay_of_a_real_first_half():
    fr = list(now_replay.frames(_match()))
    assert [fr[0]["home"]["name"], fr[0]["away"]["name"]] == ["Argentina", "France"]
    assert (fr[-1]["home"]["goals"], fr[-1]["away"]["goals"]) == (2, 0)
    assert fr[-1]["away"]["subs_used"] == 2 and fr[-1]["away"]["windows_used"] == 1  # 40' and 41'
    assert fr[-1]["forecast"]["result"]["home"] > 0.9 > fr[0]["forecast"]["result"]["home"]


def test_advice_from_the_first_half():
    fr = list(now_replay.frames(_match()))
    items = {s: [a for f in fr for a in f["advice"][s]] for s in ("home", "away")}
    assert items["home"][0]["title"] == "Baskıyı sürdürün" and items["away"][0]["title"].startswith("Topu daha çok tutun")
    assert all(a["kind"] == "idea" for v in items.values() for a in v)  # no substitutions before half-time


def _second_half(goals, minutes=range(46, 91), **kw):
    coach, out = Advisor(), {"home": [], "away": []}
    for mn in minutes:
        m = parse_fixture(_payload(elapsed=mn, goals=goals, **kw))
        for p in m.home.players.values():
            p.past = (4, 4) if p.line == "F" and p.starter else (4, 0)
        new = coach.step(m, report(m))
        for s in out:
            out[s] += new[s]
    return out


def test_substitution_advice_is_timed_and_not_repeated():
    subs = [a for a in _second_half((1, 0))["home"] if a["kind"] == "sub"]
    assert subs and len({a["out"] for a in subs}) == len(subs) <= 5
    assert all(b["at"] - a["at"] >= 8 for a, b in zip(subs, subs[1:]))
    assert "Öndesiniz" in subs[0]["why"] and "Önceki 4 maçının 4 tanesinde" in subs[0]["why"]
    late = [a for a in _second_half((0, 2))["home"] if a["kind"] == "sub"]
    assert "2 gol geridesiniz" in late[0]["why"]


def test_red_card_advice_once():
    ev = _ev("Card", "Red Card", 101, elapsed=50)
    got = _second_half((0, 0), events=[ev])
    assert [a["key"] for a in got["home"] if a["kind"] == "idea"].count("red") == 1
    assert any(a.get("key") == "opp_red" for a in got["away"])


def test_replay_never_uses_later_events():
    full = _match()
    cut = _match([e for e in full["raw"] if e["minute"] < 30])
    a, b = list(now_replay.frames(full)), list(now_replay.frames(cut))
    assert a[:30] == b[:30]
