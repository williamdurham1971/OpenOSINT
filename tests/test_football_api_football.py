"""API-Football provider tests.

All fixtures below are DOC-DERIVED SHAPES: they mirror the response envelope/field names of the
API-Football v3 documentation examples. The numbers are synthetic test values, NOT real player data.
"""

from __future__ import annotations

import json

import pytest

from football_agent.providers import api_football as af
from football_agent.providers.base import ProviderNotConfigured
from football_agent.providers.refresh import propose_update


def envelope(response, errors=None, paging=(1, 1), get="players"):
    return {"get": get, "parameters": {}, "errors": errors or [], "results": len(response) if isinstance(response, list) else 1,
            "paging": {"current": paging[0], "total": paging[1]}, "response": response}


class FakeTransport:
    def __init__(self, routes, headers=None):
        self.routes, self.calls, self.headers = routes, [], headers or {}

    def __call__(self, url, headers):
        self.calls.append((url, headers))
        for frag, body in self.routes:
            if frag in url:
                h = self.headers(url) if callable(self.headers) else self.headers
                return 200, h, json.dumps(body).encode()
        raise AssertionError(f"unexpected url {url}")


def stat(league_id, league, team, apps, starts, minutes, goals, assists, shots=None, key=None,
         acc=None, drib=None, tack=None, inter=None):
    # field names as documented (incl. the API's "appearences" spelling)
    return {"team": {"id": 1, "name": team}, "league": {"id": league_id, "name": league, "season": 2026},
            "games": {"appearences": apps, "lineups": starts, "minutes": minutes},
            "goals": {"total": goals, "assists": assists}, "shots": {"total": shots, "on": None},
            "passes": {"total": None, "key": key, "accuracy": acc}, "dribbles": {"success": drib},
            "tackles": {"total": tack, "interceptions": inter}, "duels": {"total": None, "won": None}}


def client(tmp_path, routes, headers=None, **kw):
    return af.APIFootballClient({"API_FOOTBALL_KEY": "k"}, transport=FakeTransport(routes, headers),
                                cache=tmp_path / "cache", sleep=kw.pop("sleep", lambda s: None), **kw)


def test_not_configured_and_proxy_mode(tmp_path):
    with pytest.raises(ProviderNotConfigured):
        af.APIFootballClient({})
    t = FakeTransport([("status", envelope({}))])
    c = af.APIFootballClient({"API_FOOTBALL_KEY_VIA_PROXY": "1"}, transport=t, cache=tmp_path)
    c.get("status")
    assert t.calls[0][1][af.KEY_HEADER] == "proxy-injected"
    assert "proxy-injected" not in t.calls[0][0]  # key never in URL


def test_key_not_in_url_or_cache(tmp_path):
    c = client(tmp_path, [("teams", envelope([], get="teams"))])
    c.get("teams", {"search": "Porto"})
    for f in (tmp_path / "cache").rglob("*"):
        if f.is_file():
            assert '"k"' not in f.read_text() and "apisports-key" not in f.read_text()


def test_errors_field_is_failure(tmp_path):
    body = envelope([], errors={"plan": "Free plans do not have access to this season"})
    c = client(tmp_path, [("players", body)])
    with pytest.raises(af.APIError):
        c.get("players", {"id": 1, "season": 2026})


def test_cache_hit_and_paging(tmp_path):
    def h(url):
        return {"x-ratelimit-requests-remaining": "90"}
    routes = [("page=2", envelope([{"n": 2}], paging=(2, 2))), ("players", envelope([{"n": 1}], paging=(1, 2)))]
    c = client(tmp_path, routes, h)
    assert [r["n"] for r in c.get_all("players", {"league": 94, "season": 2026})] == [1, 2]
    n = c.requests_made
    c.get_all("players", {"league": 94, "season": 2026})
    assert c.requests_made == n  # served from cache


def test_rate_limit_stop_and_minute_sleep(tmp_path):
    slept = []
    c = client(tmp_path, [("a", envelope([])), ("b", envelope([]))],
               {"x-ratelimit-requests-remaining": "2", "X-RateLimit-Remaining": "0"}, sleep=slept.append)
    c.get("a")
    with pytest.raises(af.QuotaExhausted):
        c.get("b")
    c.daily_remaining = 50
    c.get("b")
    assert 60 in slept  # the per-minute wait; shorter entries are the inter-request floor
    assert all(w <= 60 for w in slept)


def test_season_conversion():
    assert af.season_to_api("2026/27") == 2026
    assert af.season_to_api("2025-26") == 2025
    assert af.season_to_api(2024) == 2024
    assert af.season_label(2026) == "2026/27"
    with pytest.raises(ValueError):
        af.season_to_api("next year")


def test_per90_and_multi_team_aggregation():
    stats = [stat(94, "Primeira Liga", "Team A", 10, 8, 900, 3, 2, shots=18, key=9, acc=80, drib=4, tack=5, inter=4),
             stat(94, "Primeira Liga", "Team B", 5, 2, 300, 1, 0, shots=6, key=3, acc=90, drib=2, tack=1, inter=2),
             stat(3, "UEFA Europa League", "Team A", 6, 6, 1500, 9, 9, shots=40)]
    agg = af.aggregate_statistics(stats, league_hint="Primeira Liga")
    assert agg["competition"] == "Primeira Liga"
    assert (agg["apps"], agg["starts"], agg["minutes"], agg["goals"], agg["assists"]) == (15, 10, 1200, 4, 2)
    assert agg["shots_p90"] == round(24 * 90 / 1200, 2)
    assert agg["tackles_interceptions_p90"] == round(12 * 90 / 1200, 2)
    assert agg["pass_completion_pct"] is None  # passes.accuracy semantics unverified; never mapped
    # no hint -> group with most minutes
    assert af.aggregate_statistics(stats)["competition"] == "UEFA Europa League"
    zero = af.aggregate_statistics([stat(1, "L", "T", 1, 0, 0, 0, 0, shots=2)])
    assert zero["shots_p90"] is None  # never divides by zero / invents


def _player_resp(pid, name, first, last, dob, team="Team A"):
    return {"player": {"id": pid, "name": name, "firstname": first, "lastname": last, "birth": {"date": dob}},
            "statistics": [stat(94, "Primeira Liga", team, 1, 1, 90, 0, 0)]}


def test_ambiguous_match_not_accepted(tmp_path):
    idp = tmp_path / "ids.json"
    resp = [_player_resp(1, "R. Mora", "Rodrigo", "Mora", "2000-01-01"),
            _player_resp(2, "R. Mora", "Rodrigo", "Mora", "2001-01-01")]
    prov = af.APIFootballProvider(client(tmp_path, [("players", envelope(resp))]), id_map_path=idp)
    res = prov.link_player({"player_id": "x", "name": "Rodrigo Mora", "date_of_birth": "1999-09-09"},
                           "2026/27", team_api_id=212)
    assert res["status"] == "ambiguous" and len(res["candidates"]) == 2
    assert af.load_id_map(idp)["players"] == {}
    res = prov.link_player({"player_id": "x", "name": "Rodrigo Mora", "date_of_birth": "2000-01-01"},
                           "2026/27", team_api_id=212)
    assert res["status"] == "ambiguous"  # DOB matches one, but two name hits -> still manual
    pinned = prov.link_player({"player_id": "x", "name": "Rodrigo Mora"}, "2026/27", accept=1)
    assert pinned["status"] == "linked" and af.load_id_map(idp)["players"]["x"]["api_id"] == 1


def test_unique_match_linked(tmp_path):
    idp = tmp_path / "ids.json"
    resp = [_player_resp(7, "R. Mora", "Rodrigo", "Mora", "2000-01-01")]
    t = FakeTransport([("players", envelope(resp))])
    prov = af.APIFootballProvider(af.APIFootballClient({"API_FOOTBALL_KEY": "k"}, transport=t, cache=tmp_path),
                                  id_map_path=idp)
    res = prov.link_player({"player_id": "x", "name": "Rodrigo Mora", "date_of_birth": "2000-01-01"},
                           "2026/27", team_api_id=212)
    assert res["status"] == "linked" and res["confidence"] == "high"
    assert "search=mora" in t.calls[0][0] and "season=2026" in t.calls[0][0]


def _player_file(tmp_path):
    d = tmp_path / "players"
    d.mkdir()
    rec = {"player_id": "p1", "name": "Test Player", "current_club": "Old FC", "current_club_league": "Primeira Liga",
           "stats_2025_26": {"competition": "Primeira Liga", "apps": 3, "goals": None},
           "sources": ["https://example.org/a"], "as_of": "2026-01-01",
           "data_quality": {"confidence": "low", "notes": "orig."}}
    (d / "p1.json").write_text(json.dumps(rec))
    return d


def test_refresh_diff_and_apply(tmp_path):
    d = _player_file(tmp_path)
    idp = tmp_path / "ids.json"
    af.save_id_map({"players": {"p1": {"api_id": 9}}}, idp)
    body = envelope([{"player": {"id": 9}, "statistics": [stat(94, "Primeira Liga", "New FC", 12, 10, 900, 4, 1, shots=20)]}])
    prov = af.APIFootballProvider(client(tmp_path, [("players", body)]), id_map_path=idp)
    diff = propose_update("p1", prov, "2025/26", players_dir=d)
    assert not diff["applied"] and diff["source"] == f"{af.BASE_URL}/players?id=9&season=2025"
    fields = {c["field"]: c["new"] for c in diff["changes"]}
    assert fields["stats_2025_26.apps"] == 12 and fields["current_club"] == "New FC"
    assert fields["stats_2025_26.shots_p90"] == 2.0
    assert json.loads((d / "p1.json").read_text())["stats_2025_26"]["apps"] == 3  # untouched
    with pytest.raises(ValueError):  # 2026/27 numbers must never land in stats_2025_26
        propose_update("p1", prov, "2026/27", players_dir=d, apply=True)
    diff = propose_update("p1", prov, "2025/26", players_dir=d, apply=True)
    rec = json.loads((d / "p1.json").read_text())
    assert diff["applied"] and rec["stats_2025_26"]["apps"] == 12 and rec["current_club"] == "New FC"
    assert diff["source"] in rec["sources"] and rec["as_of"] == diff["as_of"]
    assert "REFRESHED" in rec["data_quality"]["notes"] and rec["data_quality"]["notes"].startswith("orig.")


def test_aggregation_never_defaults_missing_values():
    a = stat(94, "Primeira Liga", "A", 5, 5, 400, 1, 1)
    b = stat(94, "Primeira Liga", "B", 5, 5, 400, 1, 1)
    b["goals"]["total"] = None
    a["tackles"]["interceptions"] = None
    agg = af.aggregate_statistics([a, b])
    assert agg["goals"] is None and agg["tackles_interceptions_p90"] is None and agg["minutes"] == 800


def test_squad_transfers_injuries(tmp_path):
    idp = tmp_path / "ids.json"
    af.save_id_map({"clubs": {"c1": {"api_id": 212}}, "players": {"p": {"api_id": 9}}}, idp)
    routes = [
        ("players/squads", envelope([{"team": {"id": 212}, "players": [{"id": 1, "name": "A. Alpha", "age": 20, "number": 9, "position": "Attacker"}]}])),
        ("transfers", envelope([{"player": {"id": 1, "name": "A. Alpha"}, "transfers": [
            {"date": "2026-07-15", "type": "Loan", "teams": {"in": {"name": "X"}, "out": {"name": "Y"}}},
            {"date": "2020-07-15", "type": "N/A", "teams": {"in": {"name": "Y"}, "out": {"name": "Z"}}}]}])),
        ("injuries", envelope([{"player": {"id": 9, "type": "Missing Fixture", "reason": "Knee Injury"}, "fixture": {"date": "2026-10-01T18:00:00+00:00"}}])),
    ]
    prov = af.APIFootballProvider(client(tmp_path, routes), id_map_path=idp)
    sq = prov.fetch_squad("c1", "2026/27")
    assert sq[0]["shirt_no"] == 9 and sq[0]["source"].endswith("/players/squads?team=212")
    tr = prov.fetch_transfers("c1", "2026/27")
    assert len(tr) == 1 and tr[0]["to"] == "X"
    assert prov.fetch_injuries("p", "2026/27")[0]["reason"] == "Knee Injury"
    diff = af.squad_diff([{"name": "Bravo Beta"}], sq)
    assert diff["in_api_not_dossier"] == ["A. Alpha"] and diff["in_dossier_not_api"] == ["Bravo Beta"]


def test_unlinked_player_errors(tmp_path):
    prov = af.APIFootballProvider(client(tmp_path, []), id_map_path=tmp_path / "ids.json")
    with pytest.raises(af.ProviderError):
        prov.fetch_player_season_stats("nobody", "2026/27")


def test_squad_diff_tiers_synthetic_names():
    # SYNTHETIC names only (not real players): exercise accent folding, initials, surname-only.
    dossier = [{"name": "Zeki Örnekoğlu"}, {"name": "Ayşe Deneme"}, {"name": "Bora Tekyüz"},
               {"name": "Can Ikiz"}, {"name": "Cem Ikiz"}, {"name": "Yok Burada"}, {"name": "Işık Kırmızı"}]
    api = [{"name": "Zeki Ornekoglu"}, {"name": "A. Deneme"}, {"name": "Tekyuz"},
           {"name": "C. Ikiz"}, {"name": "Yeni Gelen"}, {"name": "I. Kirmizi"}]
    d = af.squad_diff(dossier, api)
    tiers = {m["dossier"]: m["tier"] for m in d["matches"]}
    assert tiers == {"Zeki Örnekoğlu": "matched", "Ayşe Deneme": "strong", "Bora Tekyüz": "weak",
                     "Işık Kırmızı": "strong"}  # dotless-ı folded
    # 'C. Ikiz' is ambiguous between two dossier players -> not matched at any tier
    assert d["in_api_not_dossier"] == ["C. Ikiz", "Yeni Gelen"]
    assert d["in_dossier_not_api"] == ["Can Ikiz", "Cem Ikiz", "Yok Burada"]
    assert d["counts"] == {"matched": 1, "strong": 2, "weak": 1}


def test_min_interval_between_live_requests(tmp_path):
    slept, now = [], [1000.0]
    c = client(tmp_path, [("a", envelope([])), ("b", envelope([]))], {}, sleep=slept.append)
    c._clock = lambda: now[0]
    c.get("a")
    c.get("b")  # same instant: must wait the full floor before the second live call
    assert slept == [af.MIN_INTERVAL_S]
