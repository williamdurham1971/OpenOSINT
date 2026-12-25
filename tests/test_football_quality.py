"""Network-free tests for football_agent.quality and football_agent.providers."""

from __future__ import annotations

import argparse
import dataclasses
import json
import shutil
from datetime import date

import pytest

from football_agent.providers import ProviderError, ProviderNotConfigured
from football_agent.providers.opta import OptaProvider
from football_agent.providers.refresh import propose_update
from football_agent.providers.statsbomb_api import StatsbombApiProvider
from football_agent.providers.statsbomb_open import BASE_URL, StatsBombOpenProvider
from football_agent.providers.wyscout import WyscoutProvider
from football_agent.quality import cli_hooks
from football_agent.quality import conflicts as cf
from football_agent.quality.staleness import classify_age, player_completeness, report

EXPECTED_OPEN = {
    "gjivai_zechiel__feyenoord", "troy_parrott__real_betis", "gabriel_martinelli__arsenal",
    "oleksandr_zinchenko__arsenal", "mohamed_bayo__lille", "freddie_potts__club_brugge",
}


@pytest.fixture
def registry(tmp_path, monkeypatch):
    dst = tmp_path / "conflicts.json"
    shutil.copy(cf.DATA_DIR / "conflicts.json", dst)
    monkeypatch.setattr(cf, "CONFLICTS_PATH", dst)
    return dst


# ---------------------------------------------------------------- staleness
def test_classify_age_bands():
    t = date(2026, 12, 7)
    assert classify_age("2026-12-01", t) == (6, "fresh")
    assert classify_age("2026-10-01", t)[1] == "aging"
    assert classify_age("2026-09-01", t)[1] == "stale"
    assert classify_age(None, t) == (None, "unknown")


def test_player_completeness_counts_nulls():
    p = {"stats_2025_26": {"apps": 3, "goals": 0}, "contract_until": 2028}
    c = player_completeness(p)
    assert c["contract_fee_pct"] == 20.0
    assert c["stats_pct"] == round(200 / 14, 1)


def test_report_on_real_dataset():
    rep = report(date(2026, 12, 7))
    assert rep["players"]["count"] >= 1000 and rep["clubs"]["count"] >= 36
    assert sum(rep["players"]["freshness"].values()) == rep["players"]["count"]


# ---------------------------------------------------------------- conflicts
def test_detector_finds_known_conflicts():
    found = {c["id"]: c for c in cf.detect()}
    assert EXPECTED_OPEN <= {k for k, v in found.items() if v["status"] == "open"}
    # Bayo's dossier loan note expired before the dossier as_of -> stays open, with evidence
    assert any("ended 2026-06-30" in e for e in found["mohamed_bayo__lille"]["evidence"])
    # Club-name strictness: Inter Miami / Barcelona SC are not pilot clubs
    assert not any(c["club_id"] == "inter" and "Miami" in str(c["player_file_says"])
                   for c in found.values())


def test_loan_in_dossier_is_not_a_conflict():
    clubs = [{"club_id": "x", "name": "X FC", "as_of": "2026-09-01",
              "squad": [{"name": "Jöhn Döe", "note": "on loan at Y until 30 June 2027"}]}]
    players = [{"player_id": "john_doe", "name": "John Doe", "current_club": "Y"}]
    (c,) = cf.detect(players, clubs)
    assert c["status"] == "loan_ok"


def test_seeded_registry_matches_detector():
    reg = cf.load_registry()
    ids = {c["id"] for c in reg["conflicts"]}
    assert EXPECTED_OPEN <= ids
    for c in reg["conflicts"]:
        assert set(c) >= {"id", "player_id", "club_id", "player_file_says", "dossier_says",
                          "status", "evidence", "opened", "resolved_at", "resolution"}
        assert c["status"] in cf.STATUSES


def test_resolve_records_audit_and_does_not_touch_data(registry):
    before = (cf.DATA_DIR / "players" / "troy_parrott.json").read_bytes()
    with pytest.raises(cf.ConflictError):
        cf.resolve("troy_parrott__real_betis", by="", reason="x")
    c = cf.resolve("troy_parrott__real_betis", by="analyst", reason="Betis signing confirmed",
                   evidence=["https://example.org/x"])
    assert c["status"] == "resolved" and c["resolution"]["by"] == "analyst" and c["resolved_at"]
    assert json.loads(registry.read_text())["conflicts"]
    assert (cf.DATA_DIR / "players" / "troy_parrott.json").read_bytes() == before
    with pytest.raises(KeyError):
        cf.resolve("nope", by="a", reason="b")


# ---------------------------------------------------------------- providers
@pytest.mark.parametrize("cls", [WyscoutProvider, StatsbombApiProvider, OptaProvider])
def test_licensed_providers_require_credentials(cls):
    with pytest.raises(ProviderNotConfigured) as ei:
        cls(env={})
    assert ei.value.missing
    prov = cls(env={v: "k" for v in cls.env_vars})
    with pytest.raises(ProviderError):  # no placeholder data even when configured
        prov.fetch_player_season_stats("x", "2025/2026")


FAKE = {
    "competitions.json": [{"competition_id": 1, "season_id": 2, "season_name": "2025/2026",
                           "competition_name": "Test"}],
    "matches/1/2.json": [{"match_id": 9, "home_team": {"home_team_name": "A"},
                          "away_team": {"away_team_name": "B"}}],
    "lineups/9.json": [{"team_name": "A", "lineup": [
        {"player_id": 5, "player_name": "Troy Parrott", "jersey_number": 9,
         "country": {"name": "Ireland"}, "positions": [{"start_reason": "Starting XI"}]},
        {"player_id": 6, "player_name": "Bench Guy", "positions": []}]}],
}


def _fake_fetch(calls):
    def f(url):
        calls.append(url)
        return json.dumps(FAKE[url[len(BASE_URL) + 1:]]).encode()
    return f


def test_statsbomb_open_with_cache(tmp_path):
    calls = []
    p = StatsBombOpenProvider(fetch=_fake_fetch(calls), cache=tmp_path)
    squad = p.fetch_squad("A", "2025/2026")
    assert [r["name"] for r in squad] == ["Bench Guy", "Troy Parrott"]
    n = len(calls)
    StatsBombOpenProvider(fetch=_fake_fetch(calls), cache=tmp_path).fetch_squad("A", "2025/2026")
    assert len(calls) == n  # served from cache
    st = p.fetch_player_season_stats("Troy Parrott", "2025/2026")
    assert st["fields"] == {"apps": 1, "starts": 1}
    with pytest.raises(ProviderError):
        p.fetch_transfers("A", "2025/2026")


def test_refresh_proposes_without_writing(tmp_path):
    src = cf.DATA_DIR / "players" / "troy_parrott.json"
    shutil.copy(src, tmp_path / "troy_parrott.json")
    p = StatsBombOpenProvider(fetch=_fake_fetch([]), cache=tmp_path / "c")
    before = (tmp_path / "troy_parrott.json").read_text()
    diff = propose_update("troy_parrott", p, "2025/2026", players_dir=tmp_path)
    assert not diff["applied"] and diff["changes"]
    assert all(ch["source"].startswith(BASE_URL) for ch in diff["changes"])
    assert (tmp_path / "troy_parrott.json").read_text() == before
    diff = propose_update("troy_parrott", p, "2025/2026", players_dir=tmp_path, apply=True)
    data = json.loads((tmp_path / "troy_parrott.json").read_text())
    assert diff["applied"] and data["stats_2025_26"]["apps"] == 1
    assert diff["source"] in data["sources"]


# ---------------------------------------------------------------- cli + api
def test_cli_hooks(registry, capsys):
    parser = argparse.ArgumentParser()
    register_sub = parser.add_subparsers()
    cli_hooks.register(register_sub)
    args = parser.parse_args(["quality", "--today", "2026-12-07"])
    assert args.fn(args) == 0
    args = parser.parse_args(["conflicts", "list", "--status", "open"])
    assert args.fn(args) == 0 and "troy_parrott" in capsys.readouterr().out
    args = parser.parse_args(["conflicts", "resolve", "freddie_potts__club_brugge",
                              "--by", "me", "--reason", "loan confirmed", "--as", "loan_ok"])
    assert args.fn(args) == 0
    assert "freddie_potts__club_brugge" in {c["id"] for c in cf.list_conflicts("loan_ok")}


def test_api_router(registry):
    pytest.importorskip("fastapi")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from football_agent.quality import api as qapi

    app = FastAPI()
    app.include_router(qapi.router)
    cl = TestClient(app)
    s = cl.get("/quality/summary", params={"today": "2026-12-07"}).json()
    assert s["clubs"]["count"] >= 36 and s["conflicts"]["open"] >= 6
    assert len(cl.get("/quality/conflicts", params={"status": "open"}).json()) >= 6
    r = cl.post("/quality/conflicts/gabriel_martinelli__arsenal/resolve",
                json={"by": "ops", "reason": "Al Hilal move confirmed"})
    assert r.status_code == 200 and r.json()["status"] == "resolved"
    assert cl.post("/quality/conflicts/zzz/resolve", json={"by": "a", "reason": "b"}).status_code == 404
    assert cl.post("/quality/conflicts/troy_parrott__real_betis/resolve",
                   json={"by": "a", "reason": "b", "status": "bogus"}).status_code == 422


# ------------------------------------------------------------------ own club / retired / league country
def _engine_with(**player_over):
    from football_agent.loader import load_clubs, load_players
    from football_agent.matching.engine import MatchEngine

    clubs = load_clubs()
    p = dataclasses.replace(next(iter(load_players().values())), **player_over)
    return MatchEngine(clubs, {p.player_id: p}), p


@pytest.mark.parametrize("text,ids", [
    ("Leeds United", ["leeds_united"]),
    ("SL Benfica", ["benfica"]),
    ("SC Braga", ["braga"]),
    ("Athletic Club (Bilbao)", ["athletic_club"]),
    ("Juventus (on loan from Tottenham Hotspur)", ["juventus", "tottenham_hotspur"]),
    ("Real Sociedad (loan from Chelsea)", ["real_sociedad", "chelsea"]),
    ("Juventus FC (on loan at Atlético Madrid, 2026/27)", ["juventus", "atletico_madrid"]),
    ("Sporting CP B (on loan from CD Leganés)", ["sporting_cp"]),
    ("Barcelona SC", []), ("Liverpool FC (Montevideo)", []), ("Inter Miami CF", []),
    ("Racing Club", []), (None, []),
])
def test_player_is_never_recommended_to_a_club_that_holds_him(text, ids):
    eng, p = _engine_with(current_club=text)
    assert eng.own_club_ids(p) == ids
    ranked = {r.club_id for r in eng.rank_clubs_for_player(p.player_id, limit=500)}
    assert ranked == set(eng.clubs) - set(ids)
    for cid in ids:
        assert eng.rank_players_for_club(cid) == []


def test_retired_player_is_not_recommended():
    eng, p = _engine_with(availability="retired", current_club=None)
    assert eng.rank_clubs_for_player(p.player_id) == []
    assert eng.rank_players_for_club("arsenal") == []
    assert "Player has retired." in eng.score(p, eng.clubs["arsenal"]).red_flags


@pytest.mark.parametrize("league,country", [
    ("Premier League", "ENG"), ("Egyptian Premier League", "EGY"), ("Kenyan Premier League", "KEN"),
    ("Ukrainian Premier League", "UKR"), ("Ligue 1", "FRA"), ("Ligue 1 (Ivory Coast)", "CIV"),
    ("Algerian Ligue 1", "ALG"), ("Serie A", "ITA"), ("Ecuadorian Serie A", "ECU"),
    ("Brasileirão Série A", "BRA"), ("Belgian Pro League", "BEL"), ("UAE Pro League", "UAE"),
    ("Scottish Championship", "SCO"), ("Austrian Bundesliga", "AUT"), (None, None),
])
def test_league_country_reads_the_qualifier_first(league, country):
    from football_agent.culture import league_country

    assert league_country(league) == country


def test_pool_players_are_not_called_our_clients():
    """Nobody in the pool is marked as our client, so no page may say that we represent him."""
    from pathlib import Path

    from football_agent import dashboard
    from football_agent.live.bench import _traits_for
    from football_agent.loader import load_players
    from football_agent.models import SquadPlayer

    pool = load_players()
    p = next(x for x in pool.values() if x.style_tags)
    sp = SquadPlayer(name=p.name, position=p.position)
    assert _traits_for(sp, pool) == (p.style_tags, False)
    mine = {p.player_id: dataclasses.replace(p, agent_status="represented_by_us")}
    assert _traits_for(sp, mine) == (p.style_tags, True)
    html = Path(dashboard.__file__).with_name("template.html").read_text(encoding="utf-8")
    assert html.count("Temsil ettiğimiz oyuncu") == 1 and "p.ours?'Temsil ettiğimiz oyuncu" in html
