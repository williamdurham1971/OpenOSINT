import argparse
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from football_agent.commission import quote
from football_agent.compliance import (
    check_bonus_plan,
    check_commission,
    check_representation,
    load_rules,
    run_all,
)
from football_agent.compliance.api import router
from football_agent.compliance.cli_hooks import register
from football_agent.compliance.rules import RESEARCH_FILE, Rule


def _sev(fs):
    return [f.severity for f in fs]


def test_rules_load_typed_and_sourced():
    rules = load_rules()
    assert len(rules) == len(json.loads(RESEARCH_FILE.read_text()))
    for r in rules.values():
        assert isinstance(r, Rule) and r.sources and r.as_of
        assert r.status in {"in_force", "suspended", "unknown"}
    assert rules["FFAR-15-fee-cap"].status == "suspended"
    assert not rules["FFAR-benefit-to-client"].verified


def test_rule_without_sources_rejected():
    with pytest.raises(ValueError):
        Rule.from_dict({"rule_id": "x", "status": "in_force", "confidence": "high", "as_of": "2026-01-01"})


def test_commission_salary_only_ok_and_caps_suspended():
    fs = check_commission(quote(0.0, 5.0, 4))
    assert "block" not in _sev(fs)
    assert fs[0].rule_status == "suspended" and fs[0].sources


def test_commission_large_fee_exceeds_suspended_cap_warns_not_blocks():
    fs = check_commission(quote(50.0, 5.0, 4))  # 2% of 70 = 1.4 on 20 salary = 7%
    hit = [f for f in fs if f.basis == "arithmetic" and f.severity == "warn"]
    assert hit and hit[0].details["effective_pct_of_remuneration_if_player_pays_all"] == pytest.approx(7.0)
    assert "block" not in _sev(fs)


def test_commission_releasing_club_payer_warns_dual_rep_suspended():
    # FFAR Art. 12(8)-(10) is suspended (Circular 1873) -> warn + legal review, not block.
    fs = check_commission(quote(30.0, 3.0, 4), payer_of_transfer_component="releasing_club")
    assert "block" not in _sev(fs)
    assert any(f.rule_id == "FFAR-12-dual-rep" and f.severity == "warn" and f.legal_review_required for f in fs)


def test_bonus_plan_never_cleared():
    for mode in ("bonus", "fee_rebate"):
        res = check_bonus_plan({"mode": mode}, {"age": 25})
        assert res["cleared"] is False and res["verdict"] == "warn"
        f = res["findings"][0]
        assert f["legal_review_required"] and f["rule_text"].startswith("UNVERIFIED") and f["sources"]
    assert res["alternatives"][0]["rule_id"] == "FFAR-14-payment"


def test_bonus_plan_minor_blocks_as_precaution():
    res = check_bonus_plan({"mode": "bonus"}, {"age": 17})
    assert res["verdict"] == "block"
    assert any(f["basis"] == "project_precaution" for f in res["findings"])


def test_representation_rules():
    ok = check_representation({"age": 24}, {"represents": ["player"], "agent": {"licensed": True}})
    assert set(_sev(ok)) == {"ok"}
    assert "block" in _sev(check_representation({"age": 24}, {"represents": ["player"], "agent": {"licensed": False}}))
    assert "block" not in _sev(check_representation({"age": 24}, {"represents": ["player", "releasing_club"]}))
    dual = {"represents": ["player", "engaging_club"], "agent": {"licensed": True}}
    assert "warn" in _sev(check_representation({"age": 24}, dual))
    dual["written_consent"] = {"player": True, "engaging_club": True}
    assert "block" not in _sev(check_representation({"age": 24}, dual))
    minor = check_representation({"age": 15}, {"represents": ["player"], "agent": {"licensed": True}, "country": "TUR"})
    assert "warn" in _sev(minor) and any(f.rule_id == "TFF-agents" for f in minor)


def test_run_all_global_model():
    res = run_all()
    assert "Not legal advice" in res["disclaimer"]
    ratios = {f["details"]["cap_pct"]: f["details"]["breakeven_fee_to_salary_ratio"] for f in res["global_model"]}
    assert ratios[3] == pytest.approx(0.5) and ratios[5] == pytest.approx(1.5)
    assert res["overall"] == "warn"


def test_api_router():
    app = FastAPI()
    app.include_router(router)
    c = TestClient(app)
    assert len(c.get("/compliance/rules").json()) == 7
    r = c.post("/compliance/commission", json={"transfer_fee_eur_m": 10, "gross_annual_salary_eur_m": 2,
                                               "payer_of_transfer_component": "releasing_club"})
    assert r.json()["overall"] == "warn"
    assert c.post("/compliance/bonus", json={"mode": "bonus", "client": {"age": 30}}).json()["cleared"] is False
    assert c.post("/compliance/representation", json={"client": {"age": 30}}).status_code == 200


def test_cli_register_and_run(capsys):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers()
    register(sub)
    args = p.parse_args(["compliance", "--json"])
    assert args.fn(args) == 0
    assert json.loads(capsys.readouterr().out)["overall"] in {"ok", "warn", "block"}
    args = p.parse_args(["compliance", "--player", "aaron_zehnter", "--club", "arsenal", "--salary", "1.0"])
    assert args.fn(args) == 0
    assert "NOT LEGAL ADVICE" in capsys.readouterr().out
