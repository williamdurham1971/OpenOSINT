"""Turn a historical transfer record into engine inputs that hold ONLY what was knowable
before the transfer (no look-ahead).

Mapping (record -> engine):

* Player: name, age_at_transfer, nationality, position(s), from_club / from_league,
  fee_eur_m (as ``estimated_fee_eur_m``), wage_eur_m_net, ``pre_transfer`` season stats,
  pre-transfer style tags and languages. ``injury_days_prev_2_seasons`` (when sourced) becomes
  ONE aggregate injury entry - it is the sourced total, not an invented injury list.
* Club: to_club, to_league, to_country, destination_context coach / formation / style keywords,
  and a single positional need at the player's primary position with ``budget_eur_m = fee``.
  Need priority is "high" only when ``position_need_evidence`` is a sourced sentence, otherwise
  "medium". ``replacing_player`` is NOT used (it is frequently written with hindsight).

Engine inputs that do not exist historically are listed in ``MISSING_INPUTS`` and every
dimension's degradation is counted per record by ``run.py`` (coverage == 0 -> neutral default).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Optional

from ..models import POSITIONS, Club, Player

# Engine inputs that the historical records cannot provide, and what that does.
MISSING_INPUTS: dict[str, str] = {
    "club.position_benchmarks": (
        "statistical_fit cannot compare to club per-90 benchmarks; attackers/creative mids fall "
        "back to a generic positional G+A/90 anchor, defenders/GK to a minutes proxy."
    ),
    "club.squad (incumbents)": (
        "no incumbent comparison in statistical_fit; need_fit cannot inspect depth."
    ),
    "club.playing_style / principles / club_character": (
        "tactical_fit only sees coach style_keywords + formation (null in most records); "
        "mental_chemistry has no club environment signal."
    ),
    "club.ucl pot (spending tier)": (
        "spending_tier() falls back to 4; no weaker-league stat discount is applied."
    ),
    "club.transfer_policy / injury_management_reputation / languages": (
        "age_contract uses the generic prime-age curve; injury_risk has no club modifier."
    ),
    "player.mental_profile": "mental_chemistry is ALWAYS the neutral 55 (coverage 0).",
    "player.contract_until (with the seller)": (
        "age_contract and financial lose the contract-leverage term."
    ),
    "player.injury_history (itemised)": (
        "only an aggregate days figure where sourced; otherwise 'no documented injuries' = 80."
    ),
    "player.wage_eur_m_net": "null in almost every record; financial uses the fee only.",
    "need.budget_eur_m": (
        "set to the ACTUAL fee paid (the only budget evidence). This makes financial nearly "
        "degenerate: fee known -> 85, fee unknown -> neutral 50. It measures fee-disclosure, "
        "not affordability."
    ),
}


@dataclass
class Snapshot:
    transfer_id: str
    player: Player
    club: Club
    position: str
    lookahead_violation: bool = False
    notes: list[str] = field(default_factory=list)


class SnapshotError(ValueError):
    pass


_SEASON = re.compile(r"(\d{4})\s*/\s*(\d{2,4})")


def season_start(season: Optional[str]) -> Optional[int]:
    if not season:
        return None
    m = _SEASON.search(season)
    return int(m.group(1)) if m else None


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def build_snapshot(rec: dict[str, Any]) -> Snapshot:
    tid = rec.get("transfer_id")
    if not tid:
        raise SnapshotError("record has no transfer_id")
    pos = (rec.get("position") or "").upper()
    if pos not in POSITIONS:
        raise SnapshotError(f"{tid}: unknown position {pos!r}")
    notes: list[str] = []
    pre = dict(rec.get("pre_transfer") or {})
    outcome_season = ((rec.get("outcome") or {}).get("season1") or {}).get("season")
    pre_start, out_start = season_start(pre.get("season")), season_start(outcome_season)
    violation = pre_start is not None and out_start is not None and pre_start >= out_start
    if violation:
        notes.append(
            f"pre_transfer season {pre.get('season')} is not before season1 {outcome_season}: "
            "pre-transfer stats DROPPED (look-ahead guard)."
        )
        pre = {}
    stats = {k: pre.get(k) for k in ("competition", "apps", "starts", "minutes", "goals", "assists")}
    injury_days = pre.get("injury_days_prev_2_seasons")
    injuries: list[dict[str, Any]] = []
    if isinstance(injury_days, int) and injury_days > 0:
        injuries = [{"type": "aggregate (sourced total, prev 2 seasons)", "days_out": injury_days}]
    dq = rec.get("data_quality") or {}
    nat = rec.get("nationality") or []
    if isinstance(nat, str):
        nat = [nat]
    player = Player.from_dict(
        {
            "player_id": tid,
            "name": rec.get("player_name") or tid,
            "age": rec.get("age_at_transfer"),
            "nationality": nat,
            "position": pos,
            "secondary_positions": [
                p for p in (rec.get("secondary_positions") or []) if p.upper() in POSITIONS
            ],
            "current_club": rec.get("from_club"),
            "current_club_league": rec.get("from_league"),
            "estimated_fee_eur_m": rec.get("fee_eur_m"),
            "wage_eur_m_net": rec.get("wage_eur_m_net"),
            "stats_2025_26": stats,
            "style_profile": {"tags": pre.get("style_tags") or []},
            "injury_history": injuries,
            "off_pitch": {"languages": pre.get("languages") or []},
            "sources": rec.get("sources") or [],
            "as_of": rec.get("as_of"),
            "data_quality": {"confidence": dq.get("confidence") or "low"},
        }
    )
    dc = rec.get("destination_context") or {}
    evidence = dc.get("position_need_evidence")
    to_club = rec.get("to_club") or "?"
    club = Club.from_dict(
        {
            "club_id": _slug(to_club),
            "name": to_club,
            "country": rec.get("to_country"),
            "league": rec.get("to_league"),
            "head_coach": {
                "name": dc.get("coach"),
                "preferred_formation": dc.get("formation"),
                "style_keywords": dc.get("style_keywords") or [],
            },
            "positional_needs": [
                {
                    "position": pos,
                    "priority": "high" if evidence else "medium",
                    "reason": evidence or "",
                    "budget_eur_m": rec.get("fee_eur_m"),
                }
            ],
            "sources": rec.get("sources") or [],
            "as_of": rec.get("as_of"),
            "data_quality": {"confidence": dq.get("confidence") or "low"},
        }
    )
    return Snapshot(tid, player, club, pos, violation, notes)
