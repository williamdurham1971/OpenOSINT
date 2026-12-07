"""CLI: ``compliance`` command.

Integration: in cli.py, ``from .compliance.cli_hooks import register; register(sub)``.

* ``compliance`` — rule table + data-free check of the global 2% model
* ``compliance --player ID --club ID [--fee F --salary S --years N --mode bonus|fee_rebate
  --payer player|engaging_club|releasing_club --licensed yes|no --json]``
"""

from __future__ import annotations

import json
from typing import Any, Optional

from .checks import run_all


def _pair_inputs(args) -> tuple[Any, Any, dict, dict, list[str]]:
    from ..commission import quote
    from ..incentives import build_plan
    from ..loader import load_clubs, load_players
    from ..matching import MatchEngine

    notes: list[str] = []
    e = MatchEngine(load_clubs(), load_players())
    if args.player not in e.players or args.club not in e.clubs:
        raise KeyError("unknown player or club")
    p, c = e.players[args.player], e.clubs[args.club]
    plan = build_plan(e.score(p, c), p, c, gross_salary_eur_m=args.salary, mode=args.mode,
                      transfer_fee_eur_m=args.fee, contract_years=args.years)
    notes.extend(plan.notes)
    fee = args.fee if args.fee is not None else p.estimated_fee_eur_m
    if fee is None:
        fee = 0.0
        notes.append("Player has no sourced fee estimate; transfer fee treated as 0 — pass --fee.")
    q = quote(fee, plan.gross_salary_eur_m, args.years)
    client = {"age": p.age, "player_id": p.player_id}
    licensed: Optional[bool] = {"yes": True, "no": False}.get(args.licensed or "")
    deal = {"represents": ["player"], "agent": {"licensed": licensed}, "country": c.country}
    return q, plan, client, deal, notes


def cmd_compliance(args) -> int:
    notes: list[str] = []
    if args.player or args.club:
        if not (args.player and args.club):
            print("--player and --club go together")
            return 2
        try:
            q, plan, client, deal, notes = _pair_inputs(args)
        except KeyError as exc:
            print(exc)
            return 2
        res = run_all(q, plan, client, deal, args.payer)
    else:
        q = None
        if args.salary is not None:
            from ..commission import quote

            q = quote(args.fee or 0.0, args.salary, args.years)
        res = run_all(quote=q, payer_of_transfer_component=args.payer)
    res["input_notes"] = notes
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0
    print("!! NOT LEGAL ADVICE — verify with a licensed lawyer. Hukuki tavsiye değildir.")
    for r in res["rules"]:
        print(f"  {r['rule_id']:24} {r['status']:10} conf={r['confidence']}")
    sections = [(k, res.get(k)) for k in ("global_model", "commission", "representation")]
    if "bonus_plan" in res:
        sections.append(("bonus_plan", res["bonus_plan"]["findings"]))
    for name, items in sections:
        if not items:
            continue
        print(f"[{name}]")
        for f in items:
            print(f"  {f['severity'].upper():5} {f['rule_id'] or '-':24} {f['message']}")
    if "bonus_plan" in res:
        for a in res["bonus_plan"]["alternatives"]:
            print(f"  alternative ({a['support']} support, {a['rule_id']}): {a['alternative']}")
    for n in notes:
        print(f"  note: {n}")
    print(f"overall: {res['overall'].upper()}")
    return 0


def register(subparsers) -> None:
    s = subparsers.add_parser("compliance", help="FIFA/TFF agent-rule checks (not legal advice)")
    s.add_argument("--player")
    s.add_argument("--club")
    s.add_argument("--fee", type=float, default=None, help="transfer fee, M€")
    s.add_argument("--salary", type=float, default=None, help="gross annual salary, M€")
    s.add_argument("--years", type=int, default=4)
    s.add_argument("--mode", choices=["bonus", "fee_rebate"], default="bonus")
    s.add_argument("--payer", choices=["player", "engaging_club", "releasing_club"], default=None)
    s.add_argument("--licensed", choices=["yes", "no"], default=None)
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_compliance, func=cmd_compliance)
