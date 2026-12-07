"""Freshness (age of ``as_of``), field completeness and confidence distribution."""

from __future__ import annotations

import json
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Iterable

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
FRESH_DAYS = 30
STALE_DAYS = 90

PLAYER_STAT_FIELDS = (
    "apps", "starts", "minutes", "goals", "assists", "xg", "xa", "shots_p90",
    "key_passes_p90", "dribbles_p90", "tackles_interceptions_p90",
    "pass_completion_pct", "aerials_won_pct", "progressive_carries_p90",
)
PLAYER_CONTRACT_FEE_FIELDS = (
    "contract_until", "market_value_eur_m", "estimated_fee_eur_m",
    "wage_eur_m_net", "release_clause_eur_m",
)
CLUB_SQUAD_FIELDS = ("age", "contract_until", "shirt_no")
CLUB_SQUAD_STAT_FIELDS = ("apps", "starts", "minutes", "goals", "assists")


def classify_age(as_of: str | None, today: date) -> tuple[int | None, str]:
    """Return (age_days, 'fresh'|'aging'|'stale'|'unknown')."""
    try:
        d = date.fromisoformat(str(as_of)[:10])
    except (TypeError, ValueError):
        return None, "unknown"
    age = (today - d).days
    if age < FRESH_DAYS:
        return age, "fresh"
    if age <= STALE_DAYS:
        return age, "aging"
    return age, "stale"


def _pct(filled: int, total: int) -> float | None:
    return round(100.0 * filled / total, 1) if total else None


def player_completeness(p: dict) -> dict:
    stats = p.get("stats_2025_26") or {}
    s_fill = sum(stats.get(k) is not None for k in PLAYER_STAT_FIELDS)
    c_fill = sum(p.get(k) is not None for k in PLAYER_CONTRACT_FEE_FIELDS)
    tot = len(PLAYER_STAT_FIELDS) + len(PLAYER_CONTRACT_FEE_FIELDS)
    return {
        "stats_pct": _pct(s_fill, len(PLAYER_STAT_FIELDS)),
        "contract_fee_pct": _pct(c_fill, len(PLAYER_CONTRACT_FEE_FIELDS)),
        "overall_pct": _pct(s_fill + c_fill, tot),
    }


def club_completeness(c: dict) -> dict:
    squad = c.get("squad") or []
    s_tot = len(squad) * len(CLUB_SQUAD_STAT_FIELDS)
    s_fill = sum((sp.get("stats_2025_26") or {}).get(k) is not None
                 for sp in squad for k in CLUB_SQUAD_STAT_FIELDS)
    k_tot = len(squad) * len(CLUB_SQUAD_FIELDS)
    k_fill = sum(sp.get(k) is not None for sp in squad for k in CLUB_SQUAD_FIELDS)
    moves = [m for side in ("arrivals", "departures")
             for m in ((c.get("summer_2026_window") or {}).get(side) or [])]
    f_fill = sum(m.get("fee_eur_m") is not None for m in moves)
    return {
        "squad_stats_pct": _pct(s_fill, s_tot),
        "squad_contract_pct": _pct(k_fill, k_tot),
        "transfer_fee_pct": _pct(f_fill, len(moves)),
        "overall_pct": _pct(s_fill + k_fill + f_fill, s_tot + k_tot + len(moves)),
    }


def _confidence(rec: dict) -> str:
    return str((rec.get("data_quality") or {}).get("confidence") or "unknown")


def assess_player(p: dict, today: date) -> dict:
    age, band = classify_age(p.get("as_of"), today)
    return {"id": p.get("player_id"), "kind": "player", "as_of": p.get("as_of"),
            "age_days": age, "freshness": band, "confidence": _confidence(p),
            "sources": len(p.get("sources") or []), **player_completeness(p)}


def assess_club(c: dict, today: date) -> dict:
    age, band = classify_age(c.get("as_of"), today)
    return {"id": c.get("club_id"), "kind": "club", "as_of": c.get("as_of"),
            "age_days": age, "freshness": band, "confidence": _confidence(c),
            "sources": len(c.get("sources") or []), **club_completeness(c)}


def _load(path: Path) -> list[dict]:
    return [json.loads(f.read_text(encoding="utf-8")) for f in sorted(path.glob("*.json"))]


def _summ(rows: list[dict]) -> dict:
    overall = [r["overall_pct"] for r in rows if r["overall_pct"] is not None]
    ages = [r["age_days"] for r in rows if r["age_days"] is not None]
    return {
        "count": len(rows),
        "freshness": dict(Counter(r["freshness"] for r in rows)),
        "confidence": dict(Counter(r["confidence"] for r in rows)),
        "mean_completeness_pct": round(sum(overall) / len(overall), 1) if overall else None,
        "median_age_days": sorted(ages)[len(ages) // 2] if ages else None,
        "no_sources": sum(1 for r in rows if r["sources"] == 0),
    }


def report(today: date | None = None, players: Iterable[dict] | None = None,
           clubs: Iterable[dict] | None = None, include_rows: bool = False) -> dict:
    today = today or date.today()
    players = list(players) if players is not None else _load(DATA_DIR / "players")
    clubs = list(clubs) if clubs is not None else _load(DATA_DIR / "clubs")
    prow = [assess_player(p, today) for p in players]
    crow = [assess_club(c, today) for c in clubs]
    out = {
        "today": today.isoformat(),
        "thresholds_days": {"fresh_lt": FRESH_DAYS, "stale_gt": STALE_DAYS},
        "players": _summ(prow),
        "clubs": _summ(crow),
    }
    if include_rows:
        out["player_rows"], out["club_rows"] = prow, crow
    return out
