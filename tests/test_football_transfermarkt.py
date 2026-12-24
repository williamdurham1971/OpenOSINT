"""transfermarkt-datasets provider/import, on a tiny synthetic fixture (no network)."""

import csv
import gzip
import json

import pytest

from football_agent.providers import transfermarkt_open as tmo
from football_agent.providers.base import ProviderError, ProviderNotConfigured
from football_agent.providers.transfermarkt_import import merge_line, run, update_player

TM = {"apps": 30, "starts": 20, "minutes": 1800, "goals": 5, "assists": 4}


def _csv(d, name, rows):
    with gzip.open(d / f"{name}.csv.gz", "wt", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]))
        w.writeheader()
        w.writerows(rows)


@pytest.fixture
def prov(tmp_path, monkeypatch):
    monkeypatch.setattr(tmo, "COMPLETE_GAMES", {"GB1": 2, "ES1": 2})
    base = {"last_season": "2025", "foot": "left", "height_in_cm": "180", "position": "Attack",
            "contract_expiration_date": "2029-06-30 00:00:00", "current_club_name": "Alpha FC", "url": "https://tm/1"}
    _csv(tmp_path, "players", [
        {**base, "player_id": "1", "name": "Jóhn Test", "date_of_birth": "2000-01-02 00:00:00"},
        {**base, "player_id": "2", "name": "Same Name", "date_of_birth": "1999-01-01 00:00:00"},
        {**base, "player_id": "3", "name": "Same Name", "date_of_birth": "1998-01-01 00:00:00"}])
    _csv(tmp_path, "clubs", [{"club_id": c, "name": n} for c, n in
                             (("a", "Alpha FC"), ("b", "Beta"), ("c", "Gamma"))])
    g = {"season": "2025", "home_club_id": "a", "away_club_id": "b"}
    _csv(tmp_path, "games", [{**g, "game_id": "g1", "competition_id": "GB1"},
                             {**g, "game_id": "g2", "competition_id": "GB1"},
                             {**g, "game_id": "g3", "competition_id": "ES1"}])  # ES1 truncated: 1 of 2
    ap = {"player_id": "1", "player_club_id": "a", "goals": "1", "assists": "0"}
    _csv(tmp_path, "appearances", [{**ap, "game_id": "g1", "minutes_played": "90"},
                                   {**ap, "game_id": "g2", "minutes_played": "20"},
                                   {**ap, "game_id": "g3", "minutes_played": "90"}])
    _csv(tmp_path, "game_lineups", [{"game_id": "g1", "player_id": "1", "type": "starting_lineup"},
                                    {"game_id": "g2", "player_id": "1", "type": "substitutes"}])
    _csv(tmp_path, "player_valuations", [
        {"player_id": "1", "date": "2025-06-01", "market_value_in_eur": "1000000"},
        {"player_id": "1", "date": "2026-06-01", "market_value_in_eur": "2500000"}])
    return tmo.TransfermarktOpenProvider(tmp_path)


def _player(**kw):
    return {"player_id": "john", "name": "John Test", "date_of_birth": "2000-01-02", "current_club": "Alpha",
            "contract_until": None, "market_value_eur_m": None, "preferred_foot": None, "height_cm": None,
            "stats_2025_26": {"competition": "Premier League", "apps": None}, "sources": ["https://x"],
            "as_of": "2026-09-01", "data_quality": {"notes": "old"}, **kw}


def test_not_configured(tmp_path):
    with pytest.raises(ProviderNotConfigured):
        tmo.TransfermarktOpenProvider(tmp_path / "none")


def test_totals_and_truncated_league(prov):
    assert prov.season_totals("1", 2025, "GB1") == {
        "apps": 2, "starts": 1, "minutes": 110, "goals": 2, "assists": 0}
    assert prov.season_totals("1", 2025, "ES1") is None  # incomplete fixture list
    assert prov.season_totals("1", 2025, "GB1", "Gamma") is None


def test_identity_is_never_guessed(prov):
    assert prov.find_player("Test John", "2000-01-02")[0]["player_id"] == "1"
    assert prov.find_player("John Test", "2000-02-01") == (None, "dob mismatch")
    assert prov.find_player("Same Name", None, ["Alpha"])[0] is None
    assert prov.find_player("John Test", None, ["Gamma"])[0] is None


def test_market_value_has_no_lookahead(prov):
    assert prov.market_value("1", "2025-12-31") == (1.0, "2025-06-01")
    assert prov.market_value("1", "2020-01-01") is None


def test_no_current_squads(prov):
    with pytest.raises(ProviderError):
        prov.fetch_squad("Alpha", "2026/27")


@pytest.mark.parametrize("ours,verdict,new", [
    ({}, "fill", TM),
    ({"apps": 30, "minutes": 1803, "assists": 6}, "fill", {"starts": 20, "goals": 5}),
    (dict(TM), "same", {}),
    ({"apps": 12, "goals": 5}, "replace", {"apps": 30, "starts": 20, "minutes": 1800, "assists": 4}),
    ({"apps": 35}, "conflict", {}),
    ({"apps": 12, "goals": 6}, "conflict", {}),
])
def test_merge_line(ours, verdict, new):
    assert merge_line(ours, TM) == (verdict, new)


def test_update_player_keeps_as_of_and_records_provenance(prov):
    p = _player(stats_2025_26={"competition": "Premier League", "apps": 1, "goals": 1})
    res = update_player(p, prov)
    assert res["status"] == "replace" and p["stats_2025_26"]["apps"] == 2
    assert p["as_of"] == "2026-09-01"
    assert (p["market_value_eur_m"], p["contract_until"], p["preferred_foot"]) == (2.5, 2029, "left")
    assert '"apps": 1' in p["data_quality"]["notes"] and tmo.DATASET_URL in p["sources"]


def test_contract_not_taken_after_a_move(prov):
    p = _player(current_club="Gamma")
    update_player(p, prov)
    assert p["contract_until"] is None


def test_contract_not_taken_when_another_dossier_claims_the_player(prov):
    p = _player()
    update_player(p, prov, frozenset({"john"}))
    assert p["contract_until"] is None and p["market_value_eur_m"] == 2.5


def test_run_dry_then_apply_is_idempotent(prov, tmp_path):
    d = tmp_path / "data" / "players"
    d.mkdir(parents=True)
    f = d / "john.json"
    f.write_text(json.dumps(_player()))
    before = f.read_text()
    assert run("players", prov, data=tmp_path / "data")["changed"] == 1 and f.read_text() == before
    run("players", prov, apply=True, data=tmp_path / "data")
    assert json.loads(f.read_text())["stats_2025_26"]["minutes"] == 110
    assert run("players", prov, apply=True, data=tmp_path / "data")["records"] == 0
