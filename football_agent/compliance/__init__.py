"""Compliance checks against the agent-regulation research file.

NOT LEGAL ADVICE. Every rule comes from ``data/compliance/ffar_research.json``,
which was built from web-search summaries (no primary document was read).
Uncertain rules never produce an 'ok' verdict; they produce 'warn' + legal review.
"""

from .checks import Finding, check_bonus_plan, check_commission, check_representation, run_all
from .rules import Rule, get_rule, load_rules

__all__ = [
    "Finding",
    "Rule",
    "check_bonus_plan",
    "check_commission",
    "check_representation",
    "get_rule",
    "load_rules",
    "run_all",
]
