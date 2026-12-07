"""Checks that the adversarially verified research corrections (2026-12-07) drive the verdicts."""

from football_agent.compliance.checks import (
    check_bonus_plan,
    check_commission,
    check_representation,
)
from football_agent.compliance.rules import load_rules


def test_corrected_statuses():
    r = load_rules()
    assert r["FFAR-12-dual-rep"].status == "suspended"
    assert r["FFAR-15-fee-cap"].status == "suspended"
    assert r["FFAR-14-payment"].status == "suspended"
    assert r["FFAR-13-minors"].status == "in_force"
    assert "16th birthday" not in r["FFAR-13-minors"].statement.replace("NOT 'six months before the 16th birthday'", "")
    assert r["FFAR-benefit-to-client"].status == "unknown" and r["FFAR-benefit-to-client"].confidence == "low"
    assert all(x.sources and x.as_of for x in r.values())


def test_dual_rep_never_blocks_while_suspended():
    for parties in (["player", "releasing_club"], ["player", "engaging_club"]):
        fs = check_representation({"age": 25}, {"represents": parties, "agent": {"licensed": True}})
        assert all(f.severity != "block" for f in fs)
        assert any(f.rule_id == "FFAR-12-dual-rep" and f.legal_review_required for f in fs)


def test_dual_rep_would_block_if_reinstated():
    rules = load_rules()
    from dataclasses import replace
    rules["FFAR-12-dual-rep"] = replace(rules["FFAR-12-dual-rep"], status="in_force")
    fs = check_commission({"transfer_fee_eur_m": 10, "gross_annual_salary_eur_m": 2, "contract_years": 4},
                          payer_of_transfer_component="releasing_club", rules=rules)
    assert any(f.rule_id == "FFAR-12-dual-rep" and f.severity == "block" for f in fs)


def test_minor_messages_use_first_pro_contract_age():
    fs = check_representation({"age": 15}, {"represents": ["player"], "agent": {"licensed": True}})
    text = " ".join(f.message for f in fs)
    assert "first professional contract" in text and "16th birthday" not in text


def test_licence_still_blocks_and_bonus_not_cleared():
    fs = check_representation({"age": 25}, {"represents": ["player"], "agent": {"licensed": False}})
    assert any(f.severity == "block" and f.rule_id == "FFAR-licence-exam" for f in fs)
    assert check_bonus_plan({"mode": "bonus"}, {"age": 25})["cleared"] is False
