"""Compliance checks for the agency's features.

Severity policy (applied uniformly):
* ``block`` — only when the rule is ``in_force`` with high/medium confidence and the
  input clearly contradicts it, or a project-precaution case the research itself
  flags as "much higher risk" (minors + payments to the player). Precaution blocks
  say so explicitly; they are not a legal conclusion.
* ``warn`` — any rule whose status is ``unknown`` or whose confidence is ``low``,
  any suspended rule the feature would breach if reinstated, and any missing input.
  Every warn on an uncertain rule carries ``legal_review_required=True``.
* ``ok`` — the input is consistent with a rule (or the rule is suspended and no
  action is needed); still carries the citation.

Inputs are plain dicts (CRM-like) or the project's dataclasses; no CRM imports.
NOT LEGAL ADVICE.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Optional

from .rules import Rule, load_rules

SEVERITIES = ("ok", "warn", "block")
LEGAL_REVIEW = "legal review required"


@dataclass
class Finding:
    check: str
    severity: str
    rule_id: Optional[str]
    message: str
    rule_text: Optional[str] = None
    rule_status: Optional[str] = None
    confidence: Optional[str] = None
    sources: list[str] = field(default_factory=list)
    as_of: Optional[str] = None
    legal_review_required: bool = False
    basis: str = "rule"  # rule | project_precaution | arithmetic | missing_input
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _f(check: str, severity: str, rule: Optional[Rule], message: str, **kw: Any) -> Finding:
    assert severity in SEVERITIES
    review = kw.pop("legal_review_required", None)
    if review is None:
        review = rule is not None and not rule.verified
    if review and LEGAL_REVIEW not in message:
        message = f"{message} — {LEGAL_REVIEW}."
    return Finding(
        check=check,
        severity=severity,
        rule_id=rule.rule_id if rule else None,
        message=message,
        rule_text=rule.statement if rule else None,
        rule_status=rule.status if rule else None,
        confidence=rule.confidence if rule else None,
        sources=list(rule.sources) if rule else [],
        as_of=rule.as_of if rule else None,
        legal_review_required=bool(review),
        **kw,
    )


def worst(findings: list[Finding]) -> str:
    return max((f.severity for f in findings), key=SEVERITIES.index, default="ok")


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _dual_sev(dual: Optional[Rule]) -> str:
    """block only if the multiple-representation prohibition is in force with medium/high confidence."""
    return "block" if dual is not None and dual.status == "in_force" and dual.verified else "warn"


# --------------------------------------------------------------------- commission
def _tff_finding(check: str, rules: dict[str, Rule]) -> Finding:
    tff = rules.get("TFF-agents")
    return _f(
        check,
        "warn",
        tff,
        "Turkish (TFF) agent rules: content of the 'Futbol Menajerleri Talimatı' was not read; "
        "domestic caps/payment/minors rules are unknown",
    )


def check_commission(
    quote: Any,
    payer_of_transfer_component: Optional[str] = None,
    usd_per_eur: Optional[float] = None,
    rules: Optional[dict[str, Rule]] = None,
) -> list[Finding]:
    """Compare the 2% model (commission.CommissionQuote or its to_dict()) with the caps.

    ``payer_of_transfer_component``: who pays the part of our fee computed on the
    transfer fee — 'player' | 'engaging_club' | 'releasing_club' | None (unspecified,
    which is the current state of commission.py).
    ``usd_per_eur``: FX rate to place the salary against the USD 200k threshold. The
    research file carries no FX rate, so without it the stricter (higher-salary) cap
    is used and the assumption is stated.
    """
    rules = rules if rules is not None else load_rules()
    cap = rules.get("FFAR-15-fee-cap")
    pay = rules.get("FFAR-14-payment")
    dual = rules.get("FFAR-12-dual-rep")
    out: list[Finding] = []

    fee = float(_get(quote, "transfer_fee_eur_m", 0.0) or 0.0)
    salary = float(_get(quote, "gross_annual_salary_eur_m", 0.0) or 0.0)
    years = int(_get(quote, "contract_years", 1) or 1)
    rate = float(_get(quote, "our_rate", 0.02))
    salary_base = salary * years
    our_fee = (fee + salary_base) * rate

    if cap is None:
        out.append(_f("commission", "warn", None, "fee-cap rule missing from research file",
                      legal_review_required=True, basis="missing_input"))
        return out

    caps_in_force = cap.status == "in_force"
    out.append(
        _f(
            "commission",
            "warn" if cap.status == "unknown" else "ok",
            cap,
            f"FFAR fee caps status per research: {cap.status} (confidence {cap.confidence}). "
            + ("No FIFA cap is currently enforced on the fee level." if cap.status == "suspended" else ""),
            legal_review_required=cap.confidence != "high",
        )
    )

    n = cap.numbers
    thr = n.get("threshold_usd")
    if usd_per_eur is not None and thr is not None:
        high = salary * 1e6 * usd_per_eur > thr
        band_note = f"salary {salary} M€ × {usd_per_eur} USD/EUR vs USD {thr:,}"
    else:
        high = True
        band_note = "no FX rate given; stricter above-threshold cap assumed"
    ind_cap = n.get("cap_individual_high_pct" if high else "cap_individual_low_pct")
    dual_cap = n.get("cap_dual_high_pct" if high else "cap_dual_low_pct")
    rel_cap = n.get("cap_releasing_entity_pct")

    if salary_base > 0 and ind_cap is not None:
        eff_whole = our_fee / salary_base * 100
        eff_salary_only = rate * 100
        details = {
            "our_fee_eur_m": round(our_fee, 4),
            "salary_base_eur_m": round(salary_base, 4),
            "effective_pct_of_remuneration_if_player_pays_all": round(eff_whole, 3),
            "effective_pct_of_remuneration_salary_component": round(eff_salary_only, 3),
            "cap_individual_pct": ind_cap,
            "cap_dual_pct": dual_cap,
            "threshold_band": band_note,
            "cap_numbers_note": "percentages flagged in research notes as recalled, not quoted verbatim",
        }
        breach_whole = eff_whole > ind_cap
        if payer_of_transfer_component in (None, "player") and breach_whole:
            sev = "block" if caps_in_force else "warn"
            out.append(
                _f(
                    "commission",
                    sev,
                    cap,
                    f"If the player pays the whole fee, it equals {eff_whole:.2f}% of his remuneration, above the "
                    f"{ind_cap}% individual cap"
                    + (" (cap SUSPENDED: no breach today, but breach if reinstated)" if not caps_in_force else "")
                    + ". The claim in commission.py that '2% is inside every cap' does not hold when the "
                    "transfer fee exceeds half the contract's total salary",
                    basis="arithmetic",
                    details=details,
                    legal_review_required=True,
                )
            )
        else:
            out.append(
                _f(
                    "commission",
                    "ok",
                    cap,
                    f"Salary component {eff_salary_only:.2f}% of remuneration vs {ind_cap}% individual cap "
                    f"({'in force' if caps_in_force else 'suspended'})",
                    basis="arithmetic",
                    details=details,
                    legal_review_required=cap.confidence != "high",
                )
            )
    elif salary_base <= 0:
        out.append(_f("commission", "warn", cap, "no salary given; cap comparison impossible",
                      basis="missing_input", legal_review_required=False))

    if fee > 0:
        if payer_of_transfer_component is None:
            out.append(
                _f(
                    "commission",
                    "warn",
                    dual,
                    "The model charges 2% on the transfer fee but does not say who pays it. If the releasing "
                    "club pays while we act for the player, that is prohibited multiple representation "
                    "(FFAR-12); if the engaging club pays, it is dual representation needing written consent "
                    "of both parties",
                    basis="missing_input",
                    legal_review_required=True,
                )
            )
        elif payer_of_transfer_component == "releasing_club":
            out.append(
                _f(
                    "commission",
                    _dual_sev(dual),
                    dual,
                    "Fee component paid by the releasing club while representing the player = acting for the "
                    "releasing entity and another party. FFAR Art. 12(8)-(10) prohibits this, but research "
                    f"status is {dual.status if dual else 'missing'}; conflict of interest remains, "
                    "obtain written consent of all parties and national-rule review",
                    legal_review_required=True,
                )
            )
            if rel_cap is not None:
                out.append(
                    _f("commission", "ok", cap,
                       f"For reference only: {rate * 100:.1f}% of transfer fee vs {rel_cap}% releasing-entity cap "
                       f"({cap.status})", basis="arithmetic")
                )
        elif payer_of_transfer_component == "engaging_club":
            out.append(
                _f(
                    "commission",
                    "warn",
                    dual,
                    "Engaging club pays part of the fee: permitted dual representation only with prior explicit "
                    "written consent of player and club (FFAR-12, research status: "
                    f"{dual.status if dual else 'missing'}). The dual cap "
                    f"({dual_cap}%) is suspended per research",
                )
            )
            if pay is not None:
                out.append(
                    _f("commission", "warn", pay,
                       "Club paying on the player's behalf: FFAR Art. 14 payment rules suspended; national rules "
                       "apply and were not verified for Turkey", legal_review_required=True)
                )
    out.append(_tff_finding("commission", rules))
    return out


# ---------------------------------------------------------------------- bonus plan
ALTERNATIVES = [
    {
        "alternative": "Reduce our own service fee up front in the representation agreement (fixed lower rate, "
        "agreed before the deal) instead of paying the player afterwards.",
        "support": "partial",
        "rule_id": "FFAR-14-payment",
        "why": "Research FFAR-14: while Art. 14 is suspended, the fee is paid by the client as agreed in the "
        "representation agreement. The research also notes a post-deal rebate could be characterised as a "
        "disguised fee rebate, so agree it up front.",
    },
]
UNSUPPORTED_IDEAS = [
    {
        "idea": "Performance bonuses paid by the club in the player's employment contract, negotiated by the agent.",
        "support": "none",
        "why": "Not covered by any rule in the research file; listed only as an idea for counsel to assess.",
    }
]


def check_bonus_plan(
    plan: Any, client: Optional[dict[str, Any]] = None, rules: Optional[dict[str, Rule]] = None
) -> dict[str, Any]:
    """Evaluate an incentives.BonusPlan (or its to_dict()) against the agent-benefit rule."""
    rules = rules if rules is not None else load_rules()
    benefit = rules.get("FFAR-benefit-to-client")
    minors = rules.get("FFAR-13-minors")
    mode = _get(plan, "mode", "bonus")
    findings: list[Finding] = []

    if mode == "bonus":
        findings.append(
            _f(
                "bonus_plan",
                "warn",
                benefit,
                "Mode 'bonus' (agency pays cash to the player): no FFAR text found that allows or prohibits it. "
                "Risk per research: inducement to sign, or disguised rebate of the agent fee. Research verdict: "
                "treat as NOT CLEARED; disable or flag until FFAR Arts. 13/16 and the TFF instruction are read",
                legal_review_required=True,
                details={"cleared": False},
            )
        )
    elif mode == "fee_rebate":
        findings.append(
            _f(
                "bonus_plan",
                "warn",
                benefit,
                "Mode 'fee_rebate' (discount on our commission after success): the research notes it could be "
                "characterised as a disguised fee rebate; not confirmed either way",
                legal_review_required=True,
                details={"cleared": False},
            )
        )
    else:
        findings.append(_f("bonus_plan", "warn", None, f"unknown mode {mode!r}", basis="missing_input",
                           legal_review_required=True))

    age = _get(client, "age") if client else None
    if age is None and client is not None:
        age = _get(client, "player_age")
    if age is not None and age < 18:
        findings.append(
            _f(
                "bonus_plan",
                "block",
                minors,
                f"Client is a minor (age {age}). Research: risk of a payment/benefit to a minor is 'much higher' "
                "; no FFAR rule on benefits to minors was found (Art. 13 covers approach/consent/training). Blocked as a "
                "project precaution, not as a confirmed legal prohibition",
                basis="project_precaution",
                legal_review_required=True,
            )
        )
    elif age is None:
        findings.append(_f("bonus_plan", "warn", minors, "client age unknown: cannot exclude the minors case",
                           basis="missing_input", legal_review_required=True))

    econ = _get(plan, "economics", {}) or {}
    share = econ.get("max_bonus_share_of_fee_pct")
    if share is not None and share > 100:
        findings.append(
            _f("bonus_plan", "warn", None,
               f"At full success the bonus is {share}% of our fee: the agency would pay the player more than it "
               "earns, which strengthens the 'inducement' reading", basis="arithmetic",
               legal_review_required=True, details={"max_bonus_share_of_fee_pct": share})
        )
    findings.append(_tff_finding("bonus_plan", rules))
    return {
        "mode": mode,
        "verdict": worst(findings),
        "cleared": False,
        "summary": "Not cleared — legal review required. Not legal advice.",
        "findings": [f.to_dict() for f in findings],
        "alternatives": ALTERNATIVES,
        "unsupported_ideas": UNSUPPORTED_IDEAS,
    }


# ----------------------------------------------------------------- representation
def check_representation(
    client: dict[str, Any], deal: dict[str, Any], rules: Optional[dict[str, Rule]] = None
) -> list[Finding]:
    """client: {age, guardian_written_consent}. deal: {represents: [...], written_consent: {party: bool},
    agent: {licensed, minors_training}, country}."""
    rules = rules if rules is not None else load_rules()
    lic = rules.get("FFAR-licence-exam")
    dual = rules.get("FFAR-12-dual-rep")
    minors = rules.get("FFAR-13-minors")
    out: list[Finding] = []
    agent = deal.get("agent") or {}

    licensed = agent.get("licensed")
    if licensed is True:
        out.append(_f("representation", "ok", lic, "agent holds a FIFA licence (as recorded)"))
    elif licensed is False:
        out.append(_f("representation", "block", lic, "agent has no FIFA football agent licence; licensing is in force"))
    else:
        out.append(_f("representation", "warn", lic, "agent licence status not recorded", basis="missing_input"))

    parties = set(deal.get("represents") or [])
    consent = deal.get("written_consent") or {}
    if not parties:
        out.append(_f("representation", "warn", dual, "represented parties not recorded", basis="missing_input"))
    elif "releasing_club" in parties and len(parties) > 1:
        out.append(_f("representation", _dual_sev(dual), dual,
                      "acting for the releasing club together with another party: prohibited by FFAR Art. 12(8)-(10) "
                      f"(research status: {dual.status if dual else 'missing'})", legal_review_required=True))
    elif parties == {"player", "engaging_club"}:
        if consent.get("player") is True and consent.get("engaging_club") is True:
            out.append(_f("representation", "ok", dual,
                          "permitted dual representation with written consent of player and engaging club"))
        else:
            out.append(_f("representation", _dual_sev(dual), dual,
                          "dual representation without recorded prior written consent of both player and engaging club "
                          f"(FFAR-12 research status: {dual.status if dual else 'missing'})", legal_review_required=True))
    elif len(parties) == 1:
        out.append(_f("representation", "ok", dual, f"single-party representation ({next(iter(parties))})"))
    else:
        out.append(_f("representation", "warn", dual, f"unusual party combination {sorted(parties)}",
                      legal_review_required=True))

    age = client.get("age")
    if age is None:
        out.append(_f("representation", "warn", minors, "client age unknown", basis="missing_input"))
    elif age < 18:
        missing = []
        if client.get("guardian_written_consent") is not True:
            missing.append("written guardian consent")
        if agent.get("minors_training") is not True:
            missing.append("agent minors training")
        msg = (f"minor client (age {age}); " + (f"missing: {', '.join(missing)}" if missing else "consent and training recorded")
               + ". FFAR Art. 13 (research): approach no earlier than 6 months before the age at which the minor "
               "may sign a first professional contract under the applicable national law")
        out.append(_f("representation", "warn", minors, msg, legal_review_required=True))
        out.append(_f("representation", "warn", minors,
                      "check the national minimum age for a first professional contract (not in research data): "
                      "approach is barred earlier than 6 months before it", legal_review_required=True))
    else:
        out.append(_f("representation", "ok", minors, f"client is an adult (age {age}); minors rules not triggered",
                      legal_review_required=False))

    if (deal.get("country") or "").upper() in {"TUR", "TR", "TURKEY", "TÜRKIYE", "TÜRKİYE"}:
        out.append(_tff_finding("representation", rules))
    return out


# --------------------------------------------------------------------- run all
def global_model_findings(rate: float = 0.02, rules: Optional[dict[str, Rule]] = None) -> list[Finding]:
    """Data-free structural check of the fee formula: fee = rate × (transfer fee + total salary).
    As a share of remuneration it is rate × (1 + T/S); it crosses a cap c when T/S > c/rate − 1."""
    rules = rules if rules is not None else load_rules()
    cap = rules.get("FFAR-15-fee-cap")
    out: list[Finding] = []
    if cap is None:
        return out
    for key in ("cap_individual_high_pct", "cap_individual_low_pct"):
        c = cap.numbers.get(key)
        if c is None:
            continue
        ratio = c / (rate * 100) - 1
        out.append(
            _f("global_model", "warn" if cap.status != "in_force" else "block", cap,
               f"If the player pays the whole 2% fee, it exceeds the {c}% cap ({key}, {cap.status}) whenever "
               f"transfer fee > {ratio:.2f} × total contract salary",
               basis="arithmetic", legal_review_required=True,
               details={"cap_pct": c, "breakeven_fee_to_salary_ratio": round(ratio, 3)})
        )
    return out


def run_all(
    quote: Any = None,
    plan: Any = None,
    client: Optional[dict[str, Any]] = None,
    deal: Optional[dict[str, Any]] = None,
    payer_of_transfer_component: Optional[str] = None,
    rules: Optional[dict[str, Rule]] = None,
) -> dict[str, Any]:
    rules = rules if rules is not None else load_rules()
    res: dict[str, Any] = {
        "disclaimer": "Not legal advice — verify with a licensed lawyer. Rules come from web-search summaries; "
        "no primary regulation text was read.",
        "rules": [r.citation() for r in rules.values()],
        "global_model": [f.to_dict() for f in global_model_findings(rules=rules)],
    }
    if quote is not None:
        res["commission"] = [f.to_dict() for f in check_commission(quote, payer_of_transfer_component, rules=rules)]
    if plan is not None:
        res["bonus_plan"] = check_bonus_plan(plan, client, rules=rules)
    if client is not None:
        res["representation"] = [f.to_dict() for f in check_representation(client, deal or {}, rules=rules)]
    sev = [f["severity"] for k in ("global_model", "commission", "representation") for f in res.get(k, [])]
    if "bonus_plan" in res:
        sev.append(res["bonus_plan"]["verdict"])
    res["overall"] = max(sev, key=SEVERITIES.index, default="ok")
    return res
