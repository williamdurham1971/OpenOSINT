"""argparse hooks for CRM commands. Call ``register(subparsers)`` from cli.py."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .store import CONSENT_SCOPES, PIPELINE_STAGES, REPRESENTATION_STATUSES, CrmStore


def _out(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))


def _store(args) -> CrmStore:
    return CrmStore(getattr(args, "db", None))


def cmd_client(args) -> int:
    with _store(args) as s:
        if args.action == "add":
            _out(s.upsert_client(args.player_id, representation_status=args.status,
                                 consent_signed_at=args.consent_signed_at,
                                 consent_scope=args.scope.split(",") if args.scope else None,
                                 consent_document_ref=args.consent_doc,
                                 fifa_licensed_agent_name=args.agent, notes=args.notes))
        elif args.action == "status":
            if args.status:
                _out(s.set_status(args.player_id, args.status))
            else:
                _out(s.get_client(args.player_id))
        elif args.action == "export":
            _out(s.export_player_data(args.player_id))
        elif args.action == "erase":
            _out(s.erase_player_data(args.player_id))
    return 0


def cmd_stage(args) -> int:
    with _store(args) as s:
        _out(s.add_event(args.player_id, args.stage, club_id=args.club, note=args.note, actor=args.actor))
    return 0


def cmd_report(args) -> int:
    with _store(args) as s:
        clubs = [c.strip() for c in args.preferred.split(",")] if args.preferred else []
        _out(s.add_self_report(args.player_id, happiness=args.happiness, text=args.text, preferred_clubs=clubs))
    return 0


def cmd_shortlist(args) -> int:
    with _store(args) as s:
        if args.action == "create":
            _out(s.create_shortlist(args.club, args.name))
        elif args.action == "add":
            _out(s.add_to_shortlist(args.id, args.player_id, position=args.position, note=args.note, rank=args.rank))
        elif args.action == "show":
            _out(s.get_shortlist(args.id))
        else:
            _out(s.list_shortlists(args.club))
    return 0


def cmd_dossier(args) -> int:
    from .dossier import player_dossier_html, shortlist_dossier_html

    with _store(args) as s:
        html = (player_dossier_html(args.player, store=s) if args.player
                else shortlist_dossier_html(s, args.shortlist))
    Path(args.out).write_text(html, encoding="utf-8")
    print(f"dossier written: {args.out} (open in browser, Print -> PDF, A4)")
    return 0


def register(subparsers) -> None:
    def add(name, help_, fn):
        p = subparsers.add_parser(name, help=help_)
        p.add_argument("--db", help="SQLite path (default $FOOTBALL_AGENT_DB)")
        p.set_defaults(func=fn)
        return p

    p = add("crm-client", "CRM client: add / status / export / erase", cmd_client)
    p.add_argument("action", choices=["add", "status", "export", "erase"])
    p.add_argument("player_id")
    p.add_argument("--status", choices=REPRESENTATION_STATUSES)
    p.add_argument("--consent-signed-at")
    p.add_argument("--scope", help=f"comma list of {','.join(CONSENT_SCOPES)}")
    p.add_argument("--consent-doc")
    p.add_argument("--agent", help="FIFA-licensed agent name")
    p.add_argument("--notes")

    p = add("crm-stage", "append a pipeline event", cmd_stage)
    p.add_argument("player_id")
    p.add_argument("stage", choices=PIPELINE_STAGES)
    p.add_argument("--club")
    p.add_argument("--note")
    p.add_argument("--actor")

    p = add("crm-report", "store a consented player self-report", cmd_report)
    p.add_argument("player_id")
    p.add_argument("--happiness", type=int, choices=range(1, 6))
    p.add_argument("--text")
    p.add_argument("--preferred", help="comma-separated club list")

    p = add("crm-shortlist", "club shortlists: create / add / show / list", cmd_shortlist)
    p.add_argument("action", choices=["create", "add", "show", "list"])
    p.add_argument("--club")
    p.add_argument("--name")
    p.add_argument("--id", type=int)
    p.add_argument("--player-id")
    p.add_argument("--position")
    p.add_argument("--note")
    p.add_argument("--rank", type=int)

    p = add("crm-dossier", "render print-ready HTML dossier", cmd_dossier)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--player")
    g.add_argument("--shortlist", type=int)
    p.add_argument("--out", required=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="football_agent.crm")
    register(ap.add_subparsers(dest="cmd", required=True))
    args = ap.parse_args(argv)
    return args.func(args)
