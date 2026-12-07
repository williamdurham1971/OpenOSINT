"""Schema checks for the La Liga / Serie A historical-transfer backtest slice."""

import json
import re
from pathlib import Path

import pytest

DIR = Path(__file__).resolve().parent.parent / "football_agent" / "data" / "backtest" / "transfers"

IDS = [
    "2021_arnaut_danjuma_villarreal_cf", "2021_eduardo_camavinga_real_madrid",
    "2021_eldor_shomurodov_as_roma", "2021_emerson_royal_fc_barcelona",
    "2021_joaquin_correa_inter_milan", "2021_manuel_locatelli_juventus",
    "2021_matheus_cunha_atletico_madrid", "2021_mike_maignan_ac_milan",
    "2021_rafa_mir_sevilla_fc", "2021_rodrigo_de_paul_atletico_madrid",
    "2021_tammy_abraham_as_roma", "2022_aurelien_tchouameni_real_madrid",
    "2022_charles_de_ketelaere_ac_milan", "2022_filip_kostic_juventus",
    "2022_giacomo_raspadori_ssc_napoli", "2022_gleison_bremer_juventus",
    "2022_isco_sevilla_fc", "2022_jules_kounde_fc_barcelona",
    "2022_khvicha_kvaratskhelia_ssc_napoli", "2022_kim_min_jae_ssc_napoli",
    "2022_nahuel_molina_atletico_madrid", "2022_raphinha_fc_barcelona",
    "2022_robert_lewandowski_fc_barcelona", "2022_takefusa_kubo_real_sociedad",
    "2023_alexander_sorloth_villarreal_cf", "2023_arda_guler_real_madrid",
    "2023_artem_dovbyk_girona_fc", "2023_caglar_soyuncu_atletico_madrid",
    "2023_christian_pulisic_ac_milan", "2023_fran_garcia_real_madrid",
    "2023_gianluca_scamacca_atalanta", "2023_houssem_aouar_as_roma",
    "2023_jesper_lindstrom_ssc_napoli", "2023_jude_bellingham_real_madrid",
    "2023_natan_ssc_napoli", "2023_oriol_romeu_fc_barcelona",
    "2023_ruben_loftus_cheek_ac_milan", "2023_tijjani_reijnders_ac_milan",
    "2023_valentin_castellanos_ss_lazio",
]
POSITIONS = {"GK", "CB", "LB", "RB", "DM", "CM", "AM", "LW", "RW", "ST"}
TOP = {"transfer_id", "window", "player_name", "date_of_birth", "age_at_transfer", "nationality",
       "position", "secondary_positions", "from_club", "from_league", "from_country", "to_club",
       "to_league", "to_country", "fee_eur_m", "loan", "contract_years", "wage_eur_m_net",
       "pre_transfer", "destination_context", "outcome", "sources", "as_of", "data_quality"}


def _load(tid):
    return json.loads((DIR / f"{tid}.json").read_text(encoding="utf-8"))


def test_slice_size_and_balance():
    assert 35 <= len(IDS) <= 50
    leagues = [_load(t)["to_league"] for t in IDS]
    assert leagues.count("La Liga") >= 15 and leagues.count("Serie A") >= 15
    for w in ("2021", "2022", "2023"):
        assert sum(t.startswith(w) for t in IDS) >= 8


@pytest.mark.parametrize("tid", IDS)
def test_record_schema(tid):
    d = _load(tid)
    assert set(d) == TOP
    assert d["transfer_id"] == tid
    year = int(tid[:4])
    assert d["window"] == f"{year}-summer"
    assert d["position"] in POSITIONS
    assert set(d["secondary_positions"]) <= POSITIONS
    assert all(re.fullmatch(r"[A-Z]{3}", c) for c in d["nationality"] + [d["from_country"], d["to_country"]])
    assert d["to_league"] in {"La Liga", "Serie A"}
    assert d["fee_eur_m"] is None or d["fee_eur_m"] >= 0
    if d["date_of_birth"]:
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", d["date_of_birth"])
        if d["age_at_transfer"] is not None:
            assert abs((year - int(d["date_of_birth"][:4])) - d["age_at_transfer"]) <= 1
    pre = d["pre_transfer"]
    assert pre["season"] == f"{year - 1}/{str(year)[2:]}"
    s1 = d["outcome"]["season1"]
    assert s1["season"] == f"{year}/{str(year + 1)[2:]}"
    # season-1 outcome must carry at least one verified number
    assert any(s1[k] is not None for k in ("league_apps", "goals"))
    if s1["league_starts"] is not None and s1["league_apps"] is not None:
        assert s1["league_starts"] <= s1["league_apps"]
    assert d["sources"] and all(u.startswith("https://") for u in d["sources"])
    assert d["as_of"] == "2026-12-07"
    assert d["data_quality"]["confidence"] in {"low", "medium", "high"}
    assert d["data_quality"]["notes"].strip()
