"""Schema checks for the Bundesliga / Ligue 1 slice of the historical transfer backtest dataset."""

import json
from pathlib import Path

import pytest

DIR = Path(__file__).resolve().parents[1] / "football_agent" / "data" / "backtest" / "transfers"
IDS = ['2021_achraf_hakimi_paris_saint_germain', '2021_andre_silva_rb_leipzig', '2021_dayot_upamecano_bayern_munich', '2021_donyell_malen_borussia_dortmund', '2021_gaetan_laborde_stade_rennais', '2021_gerson_olympique_de_marseille', '2021_josko_gvardiol_rb_leipzig', '2021_loic_bade_stade_rennais', '2021_marcel_sabitzer_bayern_munich', '2021_mohamed_simakan_rb_leipzig', '2021_myron_boadu_as_monaco', '2021_taiwo_awoniyi_union_berlin', '2022_arnaud_kalimuendo_stade_rennais', '2022_arthur_theate_stade_rennais', '2022_david_raum_rb_leipzig', '2022_fabian_ruiz_paris_saint_germain', '2022_jordan_siebatcheu_union_berlin', '2022_karim_adeyemi_borussia_dortmund', '2022_matthijs_de_ligt_bayern_munich', '2022_nico_schlotterbeck_borussia_dortmund', '2022_renato_sanches_paris_saint_germain', '2022_ryan_gravenberch_bayern_munich', '2022_sadio_mane_bayern_munich', '2022_sebastien_haller_borussia_dortmund', '2022_sofiane_diop_ogc_nice', '2022_takumi_minamino_as_monaco', '2022_vitinha_paris_saint_germain', '2023_bradley_barcola_paris_saint_germain', '2023_granit_xhaka_bayer_leverkusen', '2023_harry_kane_bayern_munich', '2023_iliman_ndiaye_olympique_de_marseille', '2023_kim_min_jae_bayern_munich', '2023_lee_kang_in_paris_saint_germain', '2023_lois_openda_rb_leipzig', '2023_lucas_hernandez_paris_saint_germain', '2023_manuel_ugarte_paris_saint_germain', '2023_marcel_sabitzer_borussia_dortmund', '2023_niclas_fullkrug_borussia_dortmund', '2023_ousmane_dembele_paris_saint_germain', '2023_randal_kolo_muani_paris_saint_germain', '2023_victor_boniface_bayer_leverkusen']
POS = {"GK", "CB", "LB", "RB", "DM", "CM", "AM", "LW", "RW", "ST"}
TOP = {
    "transfer_id", "window", "player_name", "date_of_birth", "age_at_transfer", "nationality", "position",
    "secondary_positions", "from_club", "from_league", "from_country", "to_club", "to_league", "to_country",
    "fee_eur_m", "loan", "contract_years", "wage_eur_m_net", "pre_transfer", "destination_context", "outcome",
    "sources", "as_of", "data_quality",
}


def test_slice_size():
    assert 35 <= len(IDS) <= 50
    assert len(set(IDS)) == len(IDS)


@pytest.mark.parametrize("tid", IDS)
def test_record(tid):
    d = json.loads((DIR / f"{tid}.json").read_text())
    assert set(d) == TOP
    assert d["transfer_id"] == tid
    season = int(tid[:4])
    assert d["window"] == f"{season}-summer"
    assert d["to_league"] in {"Bundesliga", "Ligue 1"}
    assert d["position"] in POS
    assert all(p in POS for p in d["secondary_positions"])
    assert all(len(c) == 3 for c in d["nationality"] + [d["from_country"], d["to_country"]])
    assert d["fee_eur_m"] is None or d["fee_eur_m"] >= 0
    assert d["pre_transfer"]["season"] == f"{season - 1}/{str(season)[2:]}"
    assert d["outcome"]["season1"]["season"] == f"{season}/{str(season + 1)[2:]}"
    assert d["sources"] and all(s.startswith("https://") for s in d["sources"])
    assert d["as_of"] == "2026-12-07"
    assert d["data_quality"]["confidence"] in {"low", "medium", "high"}
    assert d["data_quality"]["notes"]
    for k in ("apps", "starts", "minutes", "goals", "assists"):
        v = d["pre_transfer"][k]
        assert v is None or (isinstance(v, int) and v >= 0)
    for k in ("league_apps", "league_starts", "league_minutes", "goals", "assists"):
        v = d["outcome"]["season1"][k]
        assert v is None or (isinstance(v, int) and v >= 0)
