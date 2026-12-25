"""In-play goal forecast, live report and the API-Football watcher (no network).

The API-Football payloads below are SYNTHETIC: they follow the documented shape of ``/fixtures?id=`` but
were never compared with a real response. The StatsBomb part uses the real recorded fixture."""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest

from football_agent.live import now_panel, now_replay
from football_agent.live.advise import Advisor, how_often, part
from football_agent.live.facts import goal_before_end, load_facts, off_before_end, scorer_shares
from football_agent.live.goals import (
    LiveInput,
    TeamLive,
    bin_of,
    can_change,
    forecast,
    if_goal,
    load_model,
    minutes_left,
    strength,
    sub_probability,
    windows,
)
from football_agent.live.now import (
    minute_label,
    on_candidates,
    parse_fixture,
    recent,
    remember,
    report,
)
from football_agent.live.watch import BudgetSpent, LiveWatch, NoSuchFixture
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


def test_minutes_left_once_the_board_is_reached():
    m = load_model()
    left = [minutes_left(1, k, m) for k in (0, 1, 2.5, 6, 30)]
    assert left[0] == pytest.approx(m["stoppage"]["expected"][1], abs=0.01)
    assert left[0] > left[1] > left[2] > 1 and left[4] > 1  # a match that goes on is never "over"
    more = [_fc(minute=90 + k)["another_goal"] for k in (0, 2, 4, 6)]
    assert more == sorted(more, reverse=True) and more[-1] > 0.05
    assert 1 < m["stoppage"]["late_goals"] < 1.5


def test_what_one_goal_would_change():
    x = LiveInput(2, 65, TeamLive(2, 9, 5), TeamLive(0, 1, 0), neutral=True)
    now, after = list(forecast(x)["result"].values()), if_goal(x)
    assert after["home"][0] > now[0] > after["away"][0] and sum(after["away"]) == pytest.approx(1, abs=1e-3)
    f = forecast(x)
    assert sum(p for *_, p in f["grid"]) == pytest.approx(1, abs=0.01) and min(h for h, *_ in f["grid"]) == 2
    assert f["another_goal"] < f["scores_again"]["home"] + f["scores_again"]["away"] < 2 * f["another_goal"]


def test_counts_from_real_matches():
    f = load_facts()
    assert f["matches"]["league_2015_16"] == 1517 and "1.2.2" in f["licence"]
    for table in ("state", "state_home"):
        assert all(n == w + d + lost for n, w, d, lost in f[table].values())
    n, won, _, _ = f["state"]["65:2"]
    assert n > 300 and won / n > 0.9
    assert f["changes"]["65:-1"][1] > f["changes"]["65:1"][1]  # sides that trail change earlier
    assert f["red"]["level"][3] > 3 * f["red"]["level"][1]


def test_player_chances():
    kw = dict(entered=False, lead=0, used=1)
    assert off_before_end(30, "F", False, **kw) is None and off_before_end(60, "G", False, **kw) is None
    assert off_before_end(60, "F", False, **kw) > off_before_end(60, "D", False, **kw)
    assert off_before_end(60, "F", False, past=(5, 5), **kw) > off_before_end(60, "F", False, past=(5, 0), **kw)
    share = scorer_shares([("g", "G", 0, 60), ("d", "D", 0, 60), ("f", "F", 0, 60), ("f3", "F", 3, 60)])
    assert "g" not in share and sum(share.values()) == pytest.approx(1)
    assert share["f3"] > share["f"] > share["d"]
    assert goal_before_end(1.0, 0.3, 0.8) < goal_before_end(1.0, 0.3, 0.0) < 0.3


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


def test_minutes_as_broadcasts_write_them():
    assert [minute_label(1, 23), minute_label(1, 52), minute_label(2, 90), minute_label(2, 94)] == ["23′", "45+7′", "90′", "90+4′"]
    m = parse_fixture(_payload(events=[_ev("Goal", "Normal Goal", 209, team=2, elapsed=45, extra=2), _ev("Card", "Yellow Card", 101, elapsed=61)]))
    assert [(e["label"], e["at"]) for e in m.events] == [("45+2′", 47), ("61′", 61)]


def test_knockout_and_extra_time():
    p = _payload(status="PEN", goals=(1, 1))
    assert parse_fixture(p).knockout is False
    p["league"]["round"], p["score"] = "Quarter-finals", {"fulltime": {"home": 0, "away": 0}, "penalty": {"home": 4, "away": 3}}
    m = parse_fixture(p)
    assert m.knockout and m.after == {"score": [1, 1], "pens": [4, 3], "ninety": [0, 0]}
    p["score"]["penalty"] = {"home": None, "away": None}
    assert parse_fixture(p).after["pens"] is None  # no result yet is not 0-0


def test_extra_time_and_shoot_out_events():
    kick = {**_ev("Goal", "Penalty", 109, elapsed=120, extra=1), "comments": "Penalty Shootout"}
    m = parse_fixture(_payload(status="PEN", elapsed=120, goals=(1, 1), events=[
        _ev("subst", "s", 108, 153, elapsed=70), _ev("subst", "s", 107, 152, elapsed=102), _ev("Goal", "Normal Goal", 109, elapsed=108), kick]))
    assert [e["label"] for e in m.events if e["type"] == "goal"] == ["108′"]  # kicks of the shoot-out are no goals
    assert [bool(e.get("et")) for e in m.events] == [False, True, True]
    assert len(m.home.sub_minutes) == 1 and m.home.players[152].on  # changes in extra time have their own allowance


def test_neutral_ground():
    p = _payload()
    assert parse_fixture(p).neutral is False
    p["league"]["round"] = "Final"
    assert parse_fixture(p).neutral
    p["league"] = {**p["league"], "name": "World Cup", "round": "Group A - 2"}
    assert parse_fixture(p).neutral


def test_report_from_payload():
    r = report(parse_fixture(_payload()))
    assert r["forecast"]["variant"] == "shots"
    off = r["home"]["off"]
    assert len(off) == 5 and off[0]["p"] >= off[1]["p"] and all(o["line"] != "G" for o in off)
    firsts = [o["in"][0]["id"] for o in off if o["in"]]
    assert firsts and len(firsts) == len(set(firsts))  # one bench player is not the first choice twice
    assert r["away"]["last15"] is None  # no earlier poll, so nothing is claimed
    r = report(parse_fixture(_payload(stats=False)))
    assert r["forecast"]["variant"] == "base" and r["home"]["stats"] == {}
    for s in ("NS", "ET", "P", "FT"):
        r = report(parse_fixture(_payload(status=s)))
        assert r["forecast"] is None and r["why_no_forecast"] and r["home"]["off"] == []


def test_substitution_windows():
    assert windows([(2, 45), (2, 60), (2, 61), (2, 75)]) == 2  # half-time is free, 60'/61' is one stoppage
    evs = [_ev("subst", "s", p, q, elapsed=e) for p, q, e in ((108, 153, 50), (107, 152, 60), (101, 151, 69))]
    r = report(parse_fixture(_payload(events=evs)))
    assert r["home"]["windows_used"] == 3 and r["home"]["subs_left"] == 0 and r["home"]["off"] == []
    # just after the last stoppage more men may still go off with the others: neither a chance nor a zero is true
    assert {p["off"] for p in r["home"]["squad"] if "off" in p} == {None}
    # later nobody can be taken off any more, so the page must not print a chance for it
    r = report(parse_fixture(_payload(elapsed=80, events=evs)))
    assert {p["off"] for p in r["home"]["squad"] if "off" in p} == {0.0}


def test_chances_to_go_off_never_add_up_to_more_than_the_changes_left():
    evs = [_ev("subst", "s", p, q, elapsed=e) for p, q, e in ((108, 153, 50), (107, 152, 50), (101, 151, 50), (102, 150, 50))]
    r = report(parse_fixture(_payload(elapsed=60, events=evs)))
    chances = [p["off"] for p in r["home"]["squad"] if p.get("off")]
    assert r["home"]["subs_left"] == 1 and 0 < sum(chances) <= 1.001


def test_changes_at_half_time_cost_no_stoppage():
    m = parse_fixture(_payload(events=[_ev("subst", "s", 108, 153, elapsed=46), _ev("subst", "s", 208, 253, team=2, elapsed=45)]))
    assert [(e["label"], e["half"], e["at"]) for e in m.events] == [("Devre", 2, 45), ("Devre", 2, 45)]
    r = report(m)
    assert [r[s]["windows_used"] for s in ("home", "away")] == [0, 0] and r["home"]["subs_left"] == 4
    # a goal in the 45th minute belongs to the first half
    assert parse_fixture(_payload(events=[_ev("Goal", "Normal Goal", 109, elapsed=45)])).events[0]["half"] == 1


def test_a_red_card_on_the_bench_leaves_nobody_short():
    p = _payload(events=[_ev("Card", "Red Card", 153, elapsed=60)])
    p["statistics"][0]["statistics"][-1]["value"] = 1  # the team total counts the card all the same
    m = parse_fixture(p)
    assert m.home.red == 0 and len(m.home.on_pitch()) == 11 and m.events[0]["bench"] and 153 not in [q.id for q in m.home.bench()]
    p["events"] = []
    assert parse_fixture(p).home.red == 1  # no event row yet: believe the total
    out = _second_half((0, 0), events=[_ev("Card", "Red Card", 153, elapsed=50)])
    assert not [a for s in out.values() for a in s if a.get("key") in ("red", "opp_red")]


def test_names_when_the_line_up_is_missing():
    p = _payload(events=[_ev("subst", "s", 108, 153, elapsed=60), _ev("Var", "Goal cancelled", 109, elapsed=66)])
    p["lineups"] = []
    m = parse_fixture(p)
    assert m.events[0]["names"] == ["n108", "n153"] and m.events[0]["on"] is None  # we cannot tell who came on
    assert m.events[1]["type"] == "var" and m.events[1]["player"] == "n109"
    r = report(m)
    assert Advisor().update(m, r)["now"]["home"]["title"] == "İsim öneremiyoruz"


def test_equally_good_replacements_are_not_ranked_by_name():
    m = parse_fixture(_payload())
    off = {"line": "D", "position": None}
    extra = m.home.players[150 + 2]  # the midfielder of the bench becomes a second defender
    extra.line, extra.came_on = "D", 2
    got = on_candidates(m.home, off)
    assert [c["tied"] for c in got] == [True, True] and got[0]["id"] == extra.id  # came on more often lately


def test_unknown_counts_are_not_zeros():
    hist, m = [], parse_fixture(_payload(elapsed=60, stats=False))
    remember(m, hist)
    assert recent(parse_fixture(_payload(elapsed=76)), hist) is None  # nothing known from 16 minutes ago
    remember(parse_fixture(_payload(elapsed=61)), hist)
    assert recent(parse_fixture(_payload(elapsed=77)), hist)["home"]["shots"] == 0
    assert recent(parse_fixture(_payload(elapsed=77, stats=False)), hist) is None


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
    first = w.poll(7)
    assert first["status"] == "1H" and first["pending"] and len(c.calls) == 1  # the page need not wait for the rest
    second = w.poll(7)  # two season totals, three for player history, but the match itself is not asked for again
    assert not second["pending"] and second["strength_known"] and len(c.calls) == 6
    t[0] += 30
    assert w.poll(7)["age_s"] == 30 and len(c.calls) == 6
    t[0] += 31
    assert w.poll(7)["status"] == "2H" and len(c.calls) == 7
    assert len(w.track(7)) == 2 and all(r["strength_known"] for r in w.track(7))
    assert w.fixtures() is w.fixtures() and len(c.calls) == 8  # the list too is kept for a minute


def test_watch_stays_inside_the_budget():
    t = [1000.0]
    c = FakeClient(["2H"])
    w = LiveWatch(c, budget=9, clock=lambda: t[0])
    waits = []

    def sleep(s):
        waits.append(s)
        t[0] += s

    assert "budget" in w.run(7, lambda r: None, sleep) and len(c.calls) == 9
    assert waits[0] == 1 and min(waits[1:]) >= 60  # only the first answer is followed at once by the extras
    with pytest.raises(BudgetSpent):
        w.fixtures()
    r = w.poll(7)  # the last report stays on the page and says why it is old
    assert r["next_s"] is None and "istek hakkı bitti" in r["note"]
    t[0] += 24 * 3600
    assert w.fixtures() and w.spent == 1  # a new day


def test_watch_plans_for_the_rest_of_the_day_and_for_extra_time():
    t = [1000.0]
    w = LiveWatch(FakeClient(["2H"]), clock=lambda: t[0])
    m = parse_fixture(_payload(elapsed=50))
    assert w.wait_s(m) == 60
    w.spent = 45
    calm = w.wait_s(m)
    assert calm > 60
    m.knockout = True
    assert w.wait_s(m) > calm  # requests are kept back for extra time
    assert w.wait_s(parse_fixture(_payload(status="ET", elapsed=95))) >= 120
    w.client.daily_remaining = 1
    assert w.wait_s(parse_fixture(_payload(elapsed=50))) == pytest.approx(50 * 60)  # what the account has left counts too


def test_half_time_is_not_missed():
    t = [1000.0]
    w = LiveWatch(FakeClient(["1H", "HT"]), clock=lambda: t[0])
    w.poll(7), w.poll(7)
    t[0] += 100
    assert w.poll(7)["next_s"] == 300
    t[0] += 660
    assert w.poll(7)["next_s"] == 75  # the restart is near: look more often


def test_a_missing_block_and_a_standing_clock():
    t = [1000.0]
    c = FakeClient(["2H"])
    w = LiveWatch(c, clock=lambda: t[0])
    w.poll(7), w.poll(7)
    whole = c.get
    c.get = lambda e, p, use_cache=True: {"response": [{**x, "lineups": [], "statistics": []} for x in whole(e, p, use_cache)["response"]]} if "id" in p else whole(e, p, use_cache)
    t[0] += 100
    r = w.poll(7)
    assert len(r["home"]["squad"]) == 15 and r["home"]["stats"]["shots"] == 9 and r["still_min"] is None
    t[0] += 301
    r = w.poll(7)
    assert len(r["home"]["squad"]) == 15 and r["home"]["stats"] == {}  # counts are kept for five minutes only
    assert r["still_min"] == 7  # the minute has not moved since the first answer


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
    w = LiveWatch(FakeClient(stats_error={"plan": "Free plans do not have access to this season"}))
    r = [w.poll(7), w.poll(7)][-1]
    assert r["strength_known"] is False and r["note"].startswith("Takım gücü hesaba katılmadı") and r["forecast"]
    w = LiveWatch(FakeClient(stats_error={"access": "suspended"}))
    w.poll(7)
    with pytest.raises(APIError):
        w.poll(7)


def test_player_history_reaches_the_advice():
    w = LiveWatch(FakeClient(["2H"]))
    w.poll(7)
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
    refused = http.get("/live/now/7")
    assert refused.status_code == 502 and refused.json()["detail"] == "API-Football hesabı askıda. İstekler durduruldu."
    assert http.get("/live/now/7").status_code == 503 and len(c.calls) == 1
    monkeypatch.setattr(live_api, "_WATCH", {"w": LiveWatch(FakeClient())})
    j = http.get("/live/now/7").json()
    assert j["now"]["forecast"] and len(j["game"]["frames"]) == 1 and j["now"]["pending"]
    assert http.get("/live/now/7").json()["now"]["next_s"] >= 60
    page = http.get("/live/panel?fixture=7").text
    assert '"mode":"live","fixture":7' in page and "__DATA__" not in page and page.startswith("<!doctype html>")


def test_a_wrong_number_or_a_spent_budget_stops_nothing_else(monkeypatch):
    from fastapi.testclient import TestClient

    from football_agent.api import app
    from football_agent.live import api as live_api

    c = FakeClient()
    good = c.get
    c.get = lambda e, p, use_cache=True: {"response": []} if p.get("id") == 999 else good(e, p, use_cache)
    w = LiveWatch(c)
    with pytest.raises(NoSuchFixture):
        w.poll(999)
    monkeypatch.setattr(live_api, "_WATCH", {"w": w})
    http = TestClient(app)
    assert http.get("/live/now/999").status_code == 404 and http.get("/live/now/7").status_code == 200
    w.spent = w.budget
    assert http.get("/live/now").status_code == 503 and "stopped" not in live_api._WATCH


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


def test_replay_minutes_match_the_official_ones():
    e = list(now_replay.frames(_match()))[-1]["events"]
    goals = [(x["label"], x["player"]) for x in e if x["type"] == "goal"]
    assert goals == [("23′", "Lionel Messi"), ("36′", "Ángel Di María")]
    assert [x["label"] for x in e if x["type"] == "sub"] == ["41′", "42′"]


def test_no_change_is_advised_in_the_first_half():
    fr = list(now_replay.frames(_match()))
    assert [f["minute"] for f in fr[:3]] == [0, 1, 2]  # kick-off first, so that a goal in the first minute has a "before"
    assert not any(f["advice"][s] for f in fr for s in ("home", "away"))
    assert fr[30]["now"]["home"]["title"] == "Değişiklik için erken" and "2.171" in fr[30]["now"]["home"]["why"]
    assert fr[23]["now"]["away"]["why"].startswith("Skor 1–0 oldu.") and not fr[30]["now"]["away"]["why"].startswith("Skor")


def test_page_data_adds_up_again():
    fr = list(now_replay.frames(_match()))
    g = now_panel.game(fr)
    total: dict = {}
    for _, side, i, k, n in g["acts"]:
        key = (side, i, g["counts"][k])
        total[key] = total.get(key, 0) + n
    for side, s in enumerate(("home", "away")):
        for i, p in enumerate(fr[-1][s]["squad"]):
            assert g["squad"][s][i][:2] == [p["id"], p["name"]]
            assert all(total.get((side, i, k), 0) == v for k, v in p["count"].items())
        assert sum(v for (sd, _, k), v in total.items() if sd == side and k == "shots") == fr[-1][s]["stats"]["shots"]
    last = g["frames"][-1]
    assert g["counted"] == {"home": True, "away": True}
    assert last["ev"] == len(g["events"]) and g["texts"][last["now"][0]] == fr[-1]["now"]["home"]
    assert len(json.dumps(g, ensure_ascii=False)) < 120_000


def test_page_data_when_the_feed_corrects_itself():
    def rep(minute, events, goals, players=()):
        p = _payload(elapsed=minute, goals=goals, events=events)
        p["players"] = [{"team": {"id": 1}, "players": [{"player": {"id": 109}, "statistics": [{"goals": {"total": n}, "shots": {"total": 1}}]} for n in players]}]
        m = parse_fixture(p)
        r = report(m)
        return {**r, **Advisor().update(m, r)}

    goal, card = _ev("Goal", "Normal Goal", 109, elapsed=50), _ev("Card", "Yellow Card", 101, elapsed=48)
    a, b, c = rep(51, [goal], (1, 0), [1]), rep(52, [], (0, 0), [None]), rep(53, [card], (0, 0), [None])
    c["home"]["squad"] = [p for p in c["home"]["squad"] if p["id"] != 100]  # a corrected line-up drops a player
    g = now_panel.game([a, b, c])
    assert [f["ev"] for f in g["frames"]] == [1, 0, [1]] and [e["type"] for e in g["events"]] == ["goal", "yellow"]
    i = [p[0] for p in g["squad"]["home"]].index(109)
    assert sum(n for _, s, j, k, n in g["acts"] if (s, j, g["counts"][k]) == (0, i, "goals")) == 0  # the goal was taken back
    assert 100 in [p[0] for p in g["squad"]["home"]] and g["counted"] == {"home": True, "away": False}


def _second_half(goals, minutes=range(46, 91), **kw):
    coach, out = Advisor(), {"home": [], "away": []}
    for mn in minutes:
        m = parse_fixture(_payload(elapsed=mn, goals=goals, **kw))
        for p in m.home.players.values():
            p.past = (4, 4) if p.line == "F" and p.starter else (4, 0)
        new = coach.update(m, report(m))["advice"]
        for s in out:
            out[s] += new[s]
    return out


def test_substitution_advice_is_timed_and_not_repeated():
    subs = [a for a in _second_half((1, 0))["home"] if a["kind"] == "sub"]
    pairs = [(a["out_id"], a["in_id"]) for a in subs]
    assert subs and len(set(pairs)) == len(pairs) and len({p for p, _ in pairs}) <= 5
    second = [a["at"] for a in subs if not a["first"]]  # a second name comes only while the first one stands
    assert all(any(a["first"] and a["at"] <= t for a in subs) for t in second)
    assert "İlk 11’de başladığı son 4 maçın tamamında" in subs[0]["why"] and subs[0]["score"] == [1, 0]
    # players who were left on in their last four starts are not proposed
    assert not any(a["out_id"] in (101, 102, 105, 106) for a in subs)


def test_the_name_on_screen_does_not_jump():
    coach, names = Advisor(), []
    for mn in range(60, 80):
        m = parse_fixture(_payload(elapsed=mn, goals=(0, 1)))
        for i, p in enumerate(q for q in m.home.players.values() if q.starter and q.line == "F"):
            p.past = (5, 5) if i == mn % 3 else (4, 4)  # the ranking changes a little every minute
        names.append(coach.update(m, report(m))["now"]["home"].get("out_id"))
    assert len(set(names)) == 1


def test_how_often_in_words():
    assert [how_often(p) for p in (0.1, 0.19, 0.25, 0.33, 0.4, 0.5, 0.7)] == [
        "10 hocadan 1’i", "5 hocadan 1’i", "4 hocadan 1’i", "3 hocadan 1’i", "5 hocadan 2’si", "hocaların yarısı", "hocaların yarısından fazlası"]
    assert [part(n) for n in (1, 2, 3, 6, 9, 10, 20, 30, 40, 65, 100)] == [
        "1’i", "2’si", "3’ü", "6’sı", "9’u", "10’u", "20’si", "30’u", "40’ı", "65’i", "100’ü"]


def _now(side="home", **kw):
    coach, m = Advisor(), parse_fixture(_payload(**kw))
    for p in m.home.players.values():
        p.past = (4, 4) if p.line == "F" and p.starter else (4, 0)
    return coach.update(m, report(m))["now"][side]


def test_there_is_always_one_line_for_this_moment():
    subs = [_ev("subst", "s", p, q, elapsed=e) for p, q, e in ((108, 153, 50), (107, 152, 60), (101, 151, 69))]
    lead = _now(elapsed=70, goals=(0, 1))
    assert lead["kind"] == "sub" and lead["out_id"] in (108, 109, 110) and lead["in_id"] == 153 and "S. Bench103" in lead["title"]
    just = _now(elapsed=70, events=subs)  # one minute after the third stoppage: play may or may not have gone on
    assert just["title"] == "3 değişiklik seferi de kullanıldı" and just["why"].startswith("Oyun yeniden başladıysa kalan 2 hak")
    done = _now(elapsed=75, events=subs)
    assert done["kind"] == "done" and done["title"] == "Değişiklik hakkı bitti" and "kalan 2 hak kullanılamaz" in done["why"]
    ht = _now(status="HT", elapsed=45, goals=(0, 1))
    assert ht["title"].startswith("Devrede") and "3 seferden sayılmaz" in ht["why"]
    assert _now(status="1H", elapsed=20)["title"] == "Değişiklik için erken"
    assert _now(status="HT", elapsed=45, side="away")["title"] == "Orta saha güçlensin"  # the idea is not contradicted
    m = parse_fixture(_payload(status="FT"))
    assert Advisor().update(m, report(m))["now"] is None


def test_the_goalkeeper_is_gone():
    red = _ev("Card", "Red Card", 100, elapsed=60)
    assert _now(events=[red])["title"] == "Kalede kimse yok, S. Bench100 girsin"
    subs = [_ev("subst", "s", p, q, elapsed=e) for p, q, e in ((108, 153, 50), (107, 152, 55), (101, 151, 58))]
    assert _now(events=[*subs, red])["title"] == "Kaleye bir saha oyuncusu geçmeli"


def test_chances_shrink_in_the_last_minutes():
    kw = dict(entered=False, lead=0, used=1)
    late = [sub_probability(mn, "F", False, **kw) for mn in (84, 88, 91, 94)]
    assert late == sorted(late, reverse=True) and late[-1] < late[0] / 3


def test_half_time_advice_when_outshot():
    m = parse_fixture(_payload(status="HT", elapsed=45))  # shots 9-4
    got = Advisor().update(m, report(m))["advice"]
    assert [a["key"] for a in got["away"] if a["kind"] == "idea"] == ["ht"] and not [a for a in got["home"] if a["kind"] == "idea"]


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


# ------------------------------------------------------------------ rules added after the second review
def _coach(minutes, goals=(0, 1), before=None, **kw):
    """The page's line for the home side at each minute, with one coach following the match."""
    coach, out = Advisor(), {}
    for mn in minutes:
        m = parse_fixture(_payload(elapsed=mn, goals=goals, **{k: v(mn) if callable(v) else v for k, v in kw.items()}))
        for p in m.home.players.values():
            p.past = (4, 4) if p.line == "F" and p.starter else (4, 0)
            p.before = (before or {}).get(p.id, (0, 0))
        out[mn] = coach.update(m, report(m))["now"]["home"]
    return out, coach


def test_a_team_without_a_stoppage_left_cannot_change():
    assert can_change([(2, 50), (2, 60)]) and not can_change([(2, 50), (2, 60), (2, 70)])
    assert can_change([(1, 20), (1, 30), (1, 40)], half_time=True) and not can_change([(2, 50)] * 5)


def test_an_idea_ends_when_the_team_changes_somebody():
    red = _ev("Card", "Red Card", 101, elapsed=50)
    sub = _ev("subst", "s", 108, 151, elapsed=56)
    lines, coach = _coach(range(51, 62), goals=(0, 0), events=lambda mn: [red, sub] if mn > 56 else [red])
    idea = "Bir hücumcu çıkıp savunmacı girebilir"
    shown = [mn for mn, n in lines.items() if idea in (n["title"], n.get("tip"))]
    assert shown == list(range(51, 57)) and [i["key"] for i in coach.said["home"] if i["kind"] == "idea"] == ["red"]
    assert "Yedekteki savunmacılar: S. Bench101." in next(i["why"] for i in coach.said["home"] if i["kind"] == "idea")


def test_ten_men_who_are_behind_get_the_idea_too():
    lines, _ = _coach([42], goals=(0, 2), status="1H", events=[_ev("Card", "Red Card", 101, elapsed=41)])
    assert lines[42]["title"] == "Bir hücumcu çıkıp savunmacı girebilir"  # and not "too early for a change"


def test_a_side_that_is_behind_late_is_reminded_of_an_attacker():
    lines, coach = _coach(range(74, 77))
    said = [i for i in coach.said["home"] if i["kind"] == "idea"]
    assert [(i["key"], i["minute"]) for i in said] == [("chase", 75)] and "savunmacıydı" in said[0]["why"]
    assert lines[75]["kind"] == "sub" and lines[75]["tip"] == said[0]["title"]


def test_only_a_lead_of_one_goal_brings_a_man_further_back():
    def lines_on(goals):
        m = parse_fixture(_payload(elapsed=80, goals=goals))
        return {(o["line"], c["line"]) for o in report(m)["home"]["off"] for c in o["fits"]}

    assert ("M", "D") in lines_on((1, 0)) and ("M", "D") not in lines_on((2, 0))


def test_a_star_is_not_proposed_because_the_tournament_just_began():
    lines, _ = _coach([70], before={108: (9, 1), 109: (9, 1), 110: (9, 1)})
    assert lines[70].get("out_id") not in (108, 109, 110)


def test_no_harder_word_just_after_his_goal():
    goal = _ev("Goal", "Normal Goal", 108, elapsed=66)
    before, after = (_coach([68], goals=(1, 1), events=ev)[0][68] for ev in ([], [goal]))
    assert before["out_id"] == after["out_id"] == 108 and "çıksın" in before["title"] and "çıkabilir" in after["title"]
    assert "bu maçta 1 gol attı" in after["why"]


def test_the_last_quarter_of_an_hour_counts_real_added_time():
    hist: list = []
    for mn, extra, shots in ((45, 2, 3), (45, 11, 9)):
        m = parse_fixture(_payload(status="1H", elapsed=mn, extra=extra))
        m.home.stats["shots"] = float(shots)
        remember(m, hist)
    m = parse_fixture(_payload(elapsed=51))
    m.home.stats["shots"] = 10.0
    assert recent(m, hist)["home"]["shots"] == 7  # since 45+2, not since 45+11


def test_position_of_a_man_hardly_seen(tmp_path, monkeypatch):
    rows = [("Cho Yu-min", "Korea, South", "Centre-Back"), ("Same Name", "Japan", "Centre-Back"), ("Same Name", "Japan", "Left Winger")]
    with gzip.open(tmp_path / "players.csv.gz", "wt", encoding="utf-8") as fh:
        fh.write("name,country_of_citizenship,sub_position\n" + "".join(f'"{n}","{c}","{p}"\n' for n, c, p in rows))
    monkeypatch.setenv("TRANSFERMARKT_DATA_DIR", str(tmp_path))
    now_replay._player_file.cache_clear()
    try:
        assert now_replay._filed_position({"player_name": "Yu-Min Cho", "player_nickname": None}, "South Korea") == "CB"
        assert now_replay._filed_position({"player_name": "Same Name", "player_nickname": None}, "Japan") is None  # two men, two lines
        assert now_replay._filed_position({"player_name": "Yu-Min Cho", "player_nickname": None}, "Japan") is None
    finally:
        now_replay._player_file.cache_clear()


def test_an_assumed_line_is_not_shown_as_known():
    p = _payload(events=[_ev("subst", "s", 108, 153, elapsed=60)])
    p["lineups"][0]["substitutes"][3]["player"]["pos"] = None
    m = parse_fixture(p)
    r = report(m)
    g = now_panel.game([{**r, **Advisor().update(m, r)}])
    assert m.home.players[153].line == "F" and next(q for q in g["squad"]["home"] if q[0] == 153)[2] is None
