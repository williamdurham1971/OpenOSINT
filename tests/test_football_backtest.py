"""Tests for football_agent.backtest. Fixtures under tests/fixtures/backtest/ are
SYNTHETIC-FOR-TESTS (invented); they never live under football_agent/data/."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest

from football_agent.backtest import outcomes, run, snapshot
from football_agent.matching.weights import DEFAULT_WEIGHTS, Weights

FIX = Path(__file__).parent / "fixtures" / "backtest"


def _load(name: str) -> dict:
    return json.loads((FIX / f"{name}.json").read_text(encoding="utf-8"))


def test_fixtures_are_marked_synthetic():
    for f in FIX.glob("*.json"):
        d = json.loads(f.read_text(encoding="utf-8"))
        assert "SYNTHETIC-FOR-TESTS" in d["data_quality"]["notes"]
        assert d["data_quality"]["confidence"] == "synthetic"


def test_snapshot_maps_pre_transfer_only():
    s = snapshot.build_snapshot(_load("synthetic_test_a"))
    assert s.player.stats.minutes == 2900 and s.player.age == 24
    assert s.club.need_for("ST").budget_eur_m == 40.0
    assert s.club.need_for("ST").priority == "high"  # sourced need evidence present
    assert s.club.squad == [] and s.club.position_benchmarks == {}
    assert s.player.mental == {k: None for k in s.player.mental}
    assert not s.lookahead_violation


def test_lookahead_guard_drops_stats():
    s = snapshot.build_snapshot(_load("synthetic_test_c"))
    assert s.lookahead_violation
    assert s.player.stats.minutes is None


def test_bad_position_rejected():
    rec = _load("synthetic_test_a")
    rec["position"] = "XX"
    with pytest.raises(snapshot.SnapshotError):
        snapshot.build_snapshot(rec)


def test_outcome_labels():
    a = outcomes.label(_load("synthetic_test_a"))
    assert a.minutes_share == round(2800 / (38 * 90), 4) and a.season1_success is True
    b = outcomes.label(_load("synthetic_test_b"))
    assert b.league_games == 34 and b.season1_success is False and b.early_exit is True
    c = outcomes.label(_load("synthetic_test_c"))  # loaned out -> failure without minutes
    assert c.minutes_share is None and c.season1_success is False
    d = outcomes.label(_load("synthetic_test_d"))  # Süper Lig 2022/23 length unknown
    assert d.league_games is None and d.minutes_share is None and d.season1_success is None
    assert d.early_exit is None


def test_league_games_table():
    assert outcomes.league_games("Ligue 1", "2023/24") == 34
    assert outcomes.league_games("Ligue 1", "2021/22") == 38
    assert outcomes.league_games("Bundesliga", "2022/23") == 34
    assert outcomes.league_games("Unknown League", "2022/23") is None


def test_stats_helpers():
    assert run.spearman([1, 2, 3, 4], [10, 20, 30, 40]) == pytest.approx(1.0)
    assert run.spearman([1, 1, 1], [1, 2, 3]) is None
    assert run.auc([0.9, 0.8, 0.1], [True, True, False]) == 1.0
    assert run.auc([0.5, 0.5], [True, False]) == 0.5
    assert run.auc([1, 2], [True, True]) is None
    ci = run.bootstrap_ci(run.spearman, list(range(20)), list(range(20)))
    assert ci == run.bootstrap_ci(run.spearman, list(range(20)), list(range(20)))  # seeded


def test_evaluate_and_reports(tmp_path):
    res = run.main(FIX, tmp_path)
    assert res["n_records"] == 4 and res["n_scored"] == 4
    assert res["lookahead_violations"] == 1
    assert res["label_coverage"]["season1_success"] == 3
    assert res["per_dimension"]["mental_chemistry"]["neutral_default_count"] == 4
    assert "skipped" in res["reweighting"]  # N too small: no fitting
    md = (tmp_path / "backtest.md").read_text(encoding="utf-8")
    assert md.splitlines()[2].startswith("## Yönetici özeti")
    assert "OVERFITTING WARNING" in md and "Limitations" in md
    assert json.loads((tmp_path / "backtest.json").read_text())["seed"] == run.SEED


def test_weights_untouched():
    assert DEFAULT_WEIGHTS == Weights()
    assert DEFAULT_WEIGHTS.need_fit == 0.20 and DEFAULT_WEIGHTS.statistical_fit == 0.20


def test_reweighting_runs_on_separable_rows():
    rows = []
    for i in range(12):
        dims = {d: 50.0 for d in run.DIMS}
        dims["statistical_fit"] = float(i * 5)
        rows.append({"dims": dims, "total": float(i), "season1_success": i >= 6})
    rw = run.reweighting(rows)
    assert rw["data_preferred_weights"]["statistical_fit"] == 1.0
    assert "need_fit" in rw["dropped_constant_dimensions"]
    assert rw["loo_auc_reweighted"] is not None


def test_cli_hook(tmp_path, capsys):
    from football_agent.backtest import cli_hooks

    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd")
    cli_hooks.register(sub)
    args = p.parse_args(["backtest", "--data", str(FIX), "--out", str(tmp_path), "--json"])
    assert args.fn(args) == 0
    assert json.loads(capsys.readouterr().out)["n_records"] == 4


def test_api_router(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from football_agent.backtest import api

    app = FastAPI()
    app.include_router(api.router)
    c = TestClient(app)
    monkeypatch.setattr(run, "REPORT_DIR", tmp_path)
    assert c.get("/backtest/summary").status_code == 404
    run.main(FIX, tmp_path)
    r = c.get("/backtest/summary")
    assert r.status_code == 200 and "rows" not in r.json()
    assert "rows" in c.get("/backtest/summary?rows=true").json()


def test_real_dataset_runs():
    if not any(run.DATA_DIR.glob("*.json")):
        pytest.skip("no historical records")
    res = run.evaluate(run.load_records())
    assert res["n_scored"] + len(res["skipped"]) == res["n_records"]
    assert res["lookahead_violations"] == 0
