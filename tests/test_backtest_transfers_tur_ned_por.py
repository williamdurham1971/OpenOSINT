"""Schema checks for the Süper Lig / Eredivisie / Primeira Liga + small-league-export backtest slice."""

import json
import re
from pathlib import Path

import pytest

DIR = Path(__file__).resolve().parent.parent / "football_agent" / "data" / "backtest" / "transfers"

IDS = [
    "2021_kim_min_jae_fenerbahce", "2021_manuel_ugarte_sporting_cp", "2021_pepe_fc_porto",
    "2021_roman_yaremchuk_sl_benfica", "2021_soualiho_meite_sl_benfica", "2021_steven_berghuis_afc_ajax",
    "2022_alexander_bah_sl_benfica", "2022_brenden_aaronson_leeds_united", "2022_brian_brobbey_afc_ajax",
    "2022_calvin_bassey_afc_ajax", "2022_danilo_feyenoord", "2022_david_carmo_fc_porto",
    "2022_david_neres_sl_benfica", "2022_enzo_fernandez_sl_benfica", "2022_guus_til_psv_eindhoven",
    "2022_hidemasa_morita_sporting_cp", "2022_julian_alvarez_manchester_city",
    "2022_kristian_thorstvedt_us_sassuolo", "2022_lucas_torreira_galatasaray", "2022_owen_wijndal_afc_ajax",
    "2022_rasmus_kristensen_leeds_united", "2022_santiago_gimenez_feyenoord", "2022_steven_bergwijn_afc_ajax",
    "2023_anatoliy_trubin_sl_benfica", "2023_arthur_cabral_sl_benfica", "2023_benjamin_sesko_rb_leipzig",
    "2023_carlos_forbs_afc_ajax", "2023_chuba_akpom_afc_ajax", "2023_davinson_sanchez_galatasaray",
    "2023_ernest_nuamah_olympique_lyonnais", "2023_fred_fenerbahce", "2023_jerdy_schouten_psv_eindhoven",
    "2023_mauro_icardi_galatasaray", "2023_morten_hjulmand_sporting_cp", "2023_noa_lang_psv_eindhoven",
    "2023_noah_okafor_ac_milan", "2023_orkun_kokcu_sl_benfica", "2023_sebastian_szymanski_fenerbahce",
    "2023_viktor_gyokeres_sporting_cp",
]
POSITIONS = {"GK", "CB", "LB", "RB", "DM", "CM", "AM", "LW", "RW", "ST"}
TOP = {"transfer_id", "window", "player_name", "date_of_birth", "age_at_transfer", "nationality",
       "position", "secondary_positions", "from_club", "from_league", "from_country", "to_club",
       "to_league", "to_country", "fee_eur_m", "loan", "contract_years", "wage_eur_m_net",
       "pre_transfer", "destination_context", "outcome", "sources", "as_of", "data_quality"}
PRE = {"season", "competition", "apps", "starts", "minutes", "goals", "assists",
       "injury_days_prev_2_seasons", "intl_caps", "style_tags", "languages"}
DEST = {"coach", "formation", "style_keywords", "league_position_prev_season", "replacing_player",
        "position_need_evidence"}
S1 = {"season", "league_apps", "league_starts", "league_minutes", "goals", "assists"}
OUT = {"season1", "loaned_out_within_12m", "left_within_24m", "exit_fee_eur_m", "still_at_club_as_of", "notes"}


def _load(tid):
    return json.loads((DIR / f"{tid}.json").read_text(encoding="utf-8"))


def test_slice_size_and_unique():
    assert 35 <= len(IDS) <= 50
    assert len(set(IDS)) == len(IDS)


@pytest.mark.parametrize("tid", IDS)
def test_record_schema(tid):
    r = _load(tid)
    assert set(r) == TOP
    assert r["transfer_id"] == tid
    assert re.fullmatch(r"20(21|22|23)-summer", r["window"])
    assert tid.startswith(r["window"][:4] + "_")
    assert r["position"] in POSITIONS
    assert all(p in POSITIONS for p in r["secondary_positions"])
    assert all(re.fullmatch(r"[A-Z]{3}", n) for n in r["nationality"])
    for k in ("from_country", "to_country"):
        assert re.fullmatch(r"[A-Z]{3}", r[k])
    assert isinstance(r["loan"], bool)
    assert r["fee_eur_m"] is None or r["fee_eur_m"] >= 0
    assert r["wage_eur_m_net"] is None  # never researched -> must stay null, not guessed
    if r["date_of_birth"]:
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", r["date_of_birth"])
        assert 16 <= r["age_at_transfer"] <= 40
    extra = set(r["pre_transfer"]) - PRE  # optional pair added by `tm-import backtest`
    assert PRE <= set(r["pre_transfer"]) and extra in (set(), {"market_value_eur_m", "market_value_date"})
    if extra:
        assert r["pre_transfer"]["market_value_date"] <= f"{r['window'][:4]}-06-30"  # no look-ahead
    assert set(r["destination_context"]) == DEST
    assert set(r["outcome"]) == OUT
    assert set(r["outcome"]["season1"]) == S1
    assert r["sources"] and all(s.startswith("https://") for s in r["sources"])
    assert r["as_of"] == "2026-12-07"
    assert r["data_quality"]["confidence"] in {"low", "medium", "high"}
    assert r["data_quality"]["notes"]


@pytest.mark.parametrize("tid", IDS)
def test_no_look_ahead_in_pre_transfer(tid):
    r = _load(tid)
    yr = int(r["window"][:4])
    season = r["pre_transfer"]["season"]
    start = int(season[:4])
    if "/" in season:
        assert start < yr, "pre_transfer season must end before the transfer window"
    else:  # calendar-year leagues (e.g. CSL 2021): only matches played before the window
        assert start <= yr
    s1 = r["outcome"]["season1"]["season"]
    assert int(s1[:4]) == yr
