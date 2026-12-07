"""Schema checks for the Premier League slice of the historical transfer backtest dataset."""

import json
import re
from pathlib import Path

import pytest

DIR = Path(__file__).resolve().parents[1] / "football_agent" / "data" / "backtest" / "transfers"
POSITIONS = {"GK", "CB", "LB", "RB", "DM", "CM", "AM", "LW", "RW", "ST"}
WINDOWS = {"2021-summer", "2022-summer", "2023-summer"}


def _epl_files():
    out = []
    for p in sorted(DIR.glob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        if d.get("to_league") == "Premier League":
            out.append((p, d))
    return out


FILES = _epl_files()


def test_slice_size():
    assert len(FILES) >= 35


@pytest.mark.parametrize("path,d", FILES, ids=[p.stem for p, _ in FILES])
def test_record(path, d):
    assert d["transfer_id"] == path.stem
    assert d["window"] in WINDOWS
    assert d["transfer_id"].startswith(d["window"].split("-")[0] + "_")
    assert d["position"] in POSITIONS
    assert set(d["secondary_positions"]) <= POSITIONS
    assert d["to_country"] == "ENG"
    assert isinstance(d["loan"], bool)
    for k in ("fee_eur_m", "wage_eur_m_net"):
        assert d[k] is None or isinstance(d[k], (int, float))
    if d["date_of_birth"] is not None:
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", d["date_of_birth"])
        assert 15 <= d["age_at_transfer"] <= 40
    y = int(d["window"][:4])
    # Calendar-year leagues (e.g. Argentina) label the pre-transfer season as just the year.
    assert d["pre_transfer"]["season"] in (f"{y - 1}/{str(y)[2:]}", str(y - 1))
    assert d["outcome"]["season1"]["season"] == f"{y}/{str(y + 1)[2:]}"
    for k in ("apps", "starts", "minutes", "goals", "assists"):
        v = d["pre_transfer"][k]
        assert v is None or (isinstance(v, int) and v >= 0)
    s1 = d["outcome"]["season1"]
    for k in ("league_apps", "league_starts", "league_minutes", "goals", "assists"):
        assert s1[k] is None or (isinstance(s1[k], int) and s1[k] >= 0)
    if s1["league_apps"] is not None and s1["league_starts"] is not None:
        assert s1["league_starts"] <= s1["league_apps"]
    assert d["sources"] and all(s.startswith("https://") for s in d["sources"])
    assert d["as_of"] == "2026-12-07"
    assert d["data_quality"]["confidence"] in {"low", "medium", "high"}
    assert d["data_quality"]["notes"]
