"""Lazy, paginated v2 API for the served web app (``/app``).

Mount with ``app.include_router(football_agent.api_v2.router)``. The dataset is loaded
once per process and reloaded automatically when the newest JSON file mtime under
``data/clubs`` or ``data/players`` changes. Match rankings are computed on demand by the
deterministic MatchEngine and cached per (dataset mtime, player, limit).
Nothing here invents data: rows only echo fields from the sourced JSON files (or null).
"""

from __future__ import annotations

import os
import threading
import unicodedata
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Query

from .incentives import build_plan
from .loader import CLUBS_DIR, PLAYERS_DIR, load_clubs, load_players
from .matching import MatchEngine
from .models import Club, Player

router = APIRouter(prefix="/api/v2", tags=["v2"])


def fold(text: Optional[str]) -> str:
    """Accent- and case-insensitive key: 'Köse' -> 'kose', 'Ødegaard' -> 'odegaard'."""
    if not text:
        return ""
    text = text.translate(
        str.maketrans(
            {
                "ø": "o",
                "Ø": "O",
                "ı": "i",
                "ß": "ss",
                "æ": "ae",
                "Æ": "AE",
                "đ": "d",
                "Đ": "D",
                "ł": "l",
                "Ł": "L",
            }
        )
    )
    norm = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in norm if not unicodedata.combining(ch)).casefold()


# ----------------------------------------------------------------- dataset state
class _State:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.mtime: float = -1.0
        self.engine: Optional[MatchEngine] = None
        self.match_cache: dict[tuple, list[dict]] = {}
        self.search_keys: dict[str, str] = {}


_STATE = _State()


def _dirs() -> list[Path]:
    return [CLUBS_DIR, PLAYERS_DIR]


def dataset_mtime() -> float:
    m = 0.0
    for d in _dirs():
        try:
            m = max(m, d.stat().st_mtime)
            for p in d.glob("*.json"):
                m = max(m, p.stat().st_mtime)
        except FileNotFoundError:
            continue
    return m


def get_engine() -> MatchEngine:
    m = dataset_mtime()
    with _STATE.lock:
        if _STATE.engine is None or m != _STATE.mtime:
            include_demo = os.environ.get("FOOTBALL_AGENT_INCLUDE_DEMO", "0") == "1"
            eng = MatchEngine(load_clubs(), load_players(include_demo=include_demo))
            _STATE.engine = eng
            _STATE.mtime = m
            _STATE.match_cache = {}
            _STATE.search_keys = {
                pid: fold(f"{p.name} {p.current_club or ''}") for pid, p in eng.players.items()
            }
        return _STATE.engine


# ----------------------------------------------------------------- serialisers
def compact_player(p: Player) -> dict:
    return {
        "id": p.player_id,
        "name": p.name,
        "age": p.age,
        "position": p.position,
        "secondary_positions": p.secondary_positions,
        "nationality": p.nationality,
        "club": p.current_club,
        "league": p.current_club_league,
        "contract_until": p.contract_until,
        "market_value_eur_m": p.market_value_eur_m,
        "estimated_fee_eur_m": p.estimated_fee_eur_m,
        "availability": p.availability,
        "happiness_status": p.happiness_status,
        "confidence": p.confidence,
        "as_of": p.as_of,
    }


def full_player(p: Player) -> dict:
    out = compact_player(p)
    out.update(
        {
            "happiness": {"status": p.happiness_status, "notes": p.happiness_notes},
            "wishlist": p.preferred_clubs,
            "statements": p.public_statements,
            "off_pitch_notes": p.off_pitch_notes,
            "sources": p.sources,
            "data_notes": p.data_notes,
            "raw": p.raw,
        }
    )
    return out


def compact_club(c: Club) -> dict:
    return {
        "id": c.club_id,
        "name": c.name,
        "short_name": c.short_name,
        "country": c.country,
        "league": c.league,
        "pot": c.pot,
        "tier": c.spending_tier(),
        "in_ucl": c.in_ucl,
        "coach": c.coach_name,
        "formation": c.formation,
        "confidence": c.confidence,
    }


def _fee(p: Player) -> Optional[float]:
    return p.estimated_fee_eur_m if p.estimated_fee_eur_m is not None else p.market_value_eur_m


# ----------------------------------------------------------------- endpoints
@router.get("/players")
def players(
    q: Optional[str] = None,
    pos: Optional[str] = None,
    league: Optional[str] = None,
    min_age: Optional[int] = None,
    max_age: Optional[int] = None,
    confidence: Optional[str] = None,
    sort: Literal["name", "age", "fee"] = "name",
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> dict:
    e = get_engine()
    keys = _STATE.search_keys
    needle = fold(q).strip() if q else ""
    posu = pos.upper() if pos else None
    lg = fold(league) if league else None
    rows = []
    for pid, p in e.players.items():
        if needle and needle not in keys.get(pid, ""):
            continue
        if posu and posu not in p.all_positions:
            continue
        if lg and fold(p.current_club_league) != lg:
            continue
        if min_age is not None and (p.age is None or p.age < min_age):
            continue
        if max_age is not None and (p.age is None or p.age > max_age):
            continue
        if confidence and p.confidence != confidence:
            continue
        rows.append(p)
    if sort == "age":
        rows.sort(key=lambda p: (p.age is None, p.age or 0, fold(p.name)))
    elif sort == "fee":  # highest first; unknown (null) fees last
        rows.sort(key=lambda p: (_fee(p) is None, -(_fee(p) or 0), fold(p.name)))
    else:
        rows.sort(key=lambda p: fold(p.name))
    return {
        "total": len(rows),
        "offset": offset,
        "limit": limit,
        "items": [compact_player(p) for p in rows[offset : offset + limit]],
    }


def _player_or_404(pid: str) -> Player:
    p = get_engine().players.get(pid)
    if not p:
        raise HTTPException(404, f"unknown player {pid}")
    return p


@router.get("/players/{player_id}")
def player(player_id: str) -> dict:
    return full_player(_player_or_404(player_id))


@router.get("/players/{player_id}/matches")
def player_matches(player_id: str, limit: int = Query(6, ge=1, le=36)) -> dict:
    _player_or_404(player_id)
    e = get_engine()
    key = (_STATE.mtime, player_id, limit)
    cached = _STATE.match_cache.get(key)
    if cached is None:
        cached = [r.to_dict() for r in e.rank_clubs_for_player(player_id, limit=limit)]
        if len(_STATE.match_cache) > 2048:
            _STATE.match_cache.clear()
        _STATE.match_cache[key] = cached
    return {"player_id": player_id, "items": cached}


@router.get("/players/{player_id}/bonus-plan/{club_id}")
def player_bonus_plan(
    player_id: str,
    club_id: str,
    gross_salary_eur_m: Optional[float] = None,
    bonus_rate: float = 0.05,
    mode: Literal["bonus", "fee_rebate"] = "bonus",
    contract_years: int = Query(4, ge=1, le=7),
) -> dict:
    p = _player_or_404(player_id)
    e = get_engine()
    c = e.clubs.get(club_id)
    if not c:
        raise HTTPException(404, f"unknown club {club_id}")
    r = e.score(p, c)
    plan = build_plan(
        r,
        p,
        c,
        gross_salary_eur_m=gross_salary_eur_m,
        bonus_rate=bonus_rate,
        mode=mode,
        contract_years=contract_years,
    )
    return {"match": r.to_dict(), "plan": plan.to_dict()}


@router.get("/clubs")
def clubs() -> dict:
    e = get_engine()
    items = sorted((compact_club(c) for c in e.clubs.values()), key=lambda c: fold(c["name"]))
    return {"total": len(items), "items": items}


@router.get("/clubs/{club_id}")
def club(club_id: str) -> dict:
    c = get_engine().clubs.get(club_id)
    if not c:
        raise HTTPException(404, f"unknown club {club_id}")
    out = compact_club(c)
    out["raw"] = c.raw
    return out


@router.get("/facets")
def facets() -> dict:
    e = get_engine()
    leagues: dict[str, int] = {}
    positions: dict[str, int] = {}
    conf: dict[str, int] = {}
    for p in e.players.values():
        lg = p.current_club_league or "(bilinmiyor)"
        leagues[lg] = leagues.get(lg, 0) + 1
        positions[p.position] = positions.get(p.position, 0) + 1
        conf[p.confidence] = conf.get(p.confidence, 0) + 1
    return {
        "players": len(e.players),
        "clubs": len(e.clubs),
        "leagues": sorted(
            ({"name": k, "count": v} for k, v in leagues.items()), key=lambda x: -x["count"]
        ),
        "positions": sorted(
            ({"name": k, "count": v} for k, v in positions.items()), key=lambda x: -x["count"]
        ),
        "confidence": conf,
        "dataset_mtime": _STATE.mtime,
    }
