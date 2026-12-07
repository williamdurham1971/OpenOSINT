"""Conflict registry + detector: player-pool ``current_club`` vs club-dossier squads.

The detector never edits player or club files. It only reports disagreements.
Resolving a conflict records *who/when/why* in ``data/conflicts.json``; fixing
the underlying data is a separate, sourced, human edit.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Iterable

from ._names import club_tokens, norm

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
CONFLICTS_PATH = DATA_DIR / "conflicts.json"
STATUSES = ("open", "resolved", "loan_ok")

_LOAN_RE = re.compile(r"\bloan", re.IGNORECASE)


# Hand-curated spellings seen in the player pool that do not token-match a dossier name.
CLUB_ALIASES = {
    "inter milan": "inter",
    "fc inter": "inter",
    "paris saint germain": "psg",
    "atletico madrid": "atletico_madrid",
    "bayern munich": "bayern_munich",
    "sporting lisbon": "sporting_cp",
}


class ConflictError(ValueError):
    pass


# --------------------------------------------------------------------------- io
def _load_dir(path: Path) -> list[dict]:
    out = []
    for f in sorted(path.glob("*.json")):
        with f.open(encoding="utf-8") as fh:
            out.append(json.load(fh))
    return out


def load_registry(path: Path | None = None) -> dict:
    path = path or CONFLICTS_PATH
    if not path.exists():
        return {"version": 1, "conflicts": []}
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def save_registry(reg: dict, path: Path | None = None) -> None:
    path = path or CONFLICTS_PATH
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(reg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


# --------------------------------------------------------------------- matching
@dataclass
class _ClubIndex:
    clubs: list[dict]

    def resolve(self, club_name: str | None) -> str | None:
        """Map a free-text club name to a pilot club_id, or None (non-pilot club).

        Exact token-set match only (after accent folding, dropping generic tokens
        like FC/SC and any parenthetical). Deliberately strict: 'Inter Miami CF'
        must not map to Inter, nor 'Barcelona SC' to FC Barcelona."""
        cleaned = re.sub(r"\((?:on )?loan[^)]*\)", " ", club_name or "", flags=re.I)
        toks = club_tokens(cleaned)
        if not toks:
            return None
        alias = CLUB_ALIASES.get(norm(cleaned))
        if alias:
            return alias
        for c in self.clubs:
            for cand in (c.get("name"), c.get("short_name"), c["club_id"].replace("_", " ")):
                if club_tokens(cand) == toks:
                    return c["club_id"]
        return None


def _squad_names(club: dict) -> set[str]:
    return {norm(p.get("name")) for p in club.get("squad", []) if p.get("name")}


_MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"], 1)}


def loan_end_date(text: str) -> date | None:
    """Parse a loan end date ('through 30.06.2026', 'until 30 June 2026', ISO)."""
    m = re.search(r"(?:through|until|till|to)\s+(\d{1,2})[./](\d{1,2})[./](\d{4})", text, re.I)
    if m:
        return date(int(m[3]), int(m[2]), int(m[1]))
    m = re.search(r"(?:through|until|till|to)\s+(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})", text, re.I)
    if m and m[2].lower() in _MONTHS:
        return date(int(m[3]), _MONTHS[m[2].lower()], int(m[1]))
    m = re.search(r"(?:through|until|till|to)\s+(\d{4})-(\d{2})-(\d{2})", text, re.I)
    if m:
        return date(int(m[1]), int(m[2]), int(m[3]))
    return None


def _loan_evidence(club: dict, player_name: str) -> list[str]:
    """Snippets in the dossier that mention the player together with 'loan'."""
    key = norm(player_name)
    surname = key.split()[-1] if key else ""
    hits = []
    for sp in club.get("squad") or []:
        if norm(sp.get("name")) == key and _LOAN_RE.search(str(sp.get("note") or "")):
            hits.append(f"squad note: {sp['note']}")
    window = club.get("summer_2026_window") or {}
    for side in ("arrivals", "departures"):
        for mv in window.get(side) or []:
            if norm(mv.get("name")) == key:
                txt = " ".join(str(mv.get(k) or "") for k in ("from", "to"))
                if _LOAN_RE.search(txt):
                    hits.append(f"summer_2026_window.{side}: {mv.get('name')} - {txt.strip()}")
    notes = str((club.get("data_quality") or {}).get("notes") or "")
    # Only the clause that starts at the player's name counts, so that
    # "Talisca (contract expiry) and Diego Carlos (loan ...)" is NOT loan evidence for Talisca.
    folded = norm(notes)
    for needle in {key, surname} - {""}:
        for m in re.finditer(rf"\b{re.escape(needle)}\b", folded):
            clause = re.split(r"\b(?:and)\b", folded[m.start():m.start() + 160])[0]
            if "loan" in clause:
                hits.append(f"data_quality.notes: ...{clause.strip()}...")
                break
        if hits and hits[-1].startswith("data_quality"):
            break
    return hits


def detect(players: Iterable[dict] | None = None, clubs: Iterable[dict] | None = None) -> list[dict]:
    """Return conflict candidates (not persisted). Deterministic order."""
    players = list(players) if players is not None else _load_dir(DATA_DIR / "players")
    clubs = list(clubs) if clubs is not None else _load_dir(DATA_DIR / "clubs")
    idx = _ClubIndex(clubs)
    by_id = {c["club_id"]: c for c in clubs}
    squads = {cid: _squad_names(c) for cid, c in by_id.items()}
    found: dict[tuple[str, str], dict] = {}

    for p in players:
        pid, name = p.get("player_id"), p.get("name") or ""
        nname = norm(name)
        says_id = idx.resolve(p.get("current_club"))
        listed_in = sorted(cid for cid, names in squads.items() if nname in names)

        # (1) pool says pilot club X, X's dossier squad does not list him
        if says_id and says_id not in listed_in:
            found[(pid, says_id)] = _candidate(
                p, by_id[says_id], "not in this club's dossier squad"
                + (f" (listed in: {', '.join(listed_in)})" if listed_in else ""))
        # (2) dossier of club Y lists him, pool says something else
        for cid in listed_in:
            if cid != says_id and (pid, cid) not in found:
                found[(pid, cid)] = _candidate(p, by_id[cid], "listed in this club's dossier squad")
    return [found[k] for k in sorted(found)]


def _candidate(p: dict, club: dict, dossier_says: str) -> dict:
    loan = _loan_evidence(club, p.get("name") or "")
    status = "loan_ok" if loan else "open"
    extra = []
    try:
        ref = date.fromisoformat(str(club.get("as_of")))
    except ValueError:
        ref = None
    for ev in loan:
        end = loan_end_date(ev)
        if end and ref and end < ref:
            status = "open"
            extra.append(f"loan noted in dossier ended {end.isoformat()}, before dossier "
                         f"as_of {ref.isoformat()}: post-loan club unverified")
    return {
        "id": f"{p['player_id']}__{club['club_id']}",
        "player_id": p["player_id"],
        "club_id": club["club_id"],
        "player_file_says": p.get("current_club"),
        "dossier_says": dossier_says,
        "status": status,
        "evidence": [
            f"players/{p['player_id']}.json current_club={p.get('current_club')!r} (as_of {p.get('as_of')})",
            f"clubs/{club['club_id']}.json as_of {club.get('as_of')}",
            *loan,
            *extra,
        ],
    }


# --------------------------------------------------------------------- registry
def sync(registry: dict | None = None, *, today: date | None = None,
         path: Path | None = None, write: bool = False, **detect_kw) -> dict:
    """Add newly detected conflicts to the registry. Existing entries are never
    overwritten (their resolution history is preserved)."""
    reg = registry if registry is not None else load_registry(path)
    today_s = (today or date.today()).isoformat()
    known = {c["id"] for c in reg["conflicts"]}
    for cand in detect(**detect_kw):
        if cand["id"] in known:
            continue
        reg["conflicts"].append({**cand, "opened": today_s, "resolved_at": None, "resolution": None})
    reg["conflicts"].sort(key=lambda c: c["id"])
    if write:
        save_registry(reg, path)
    return reg


def list_conflicts(status: str | None = None, path: Path | None = None) -> list[dict]:
    items = load_registry(path)["conflicts"]
    return [c for c in items if status is None or c["status"] == status]


def resolve(conflict_id: str, *, by: str, reason: str, status: str = "resolved",
            evidence: list[str] | None = None, path: Path | None = None,
            now: datetime | None = None) -> dict:
    """Mark a conflict resolved (or loan_ok). Records who/when/why. Does NOT edit
    player or club data: the fix itself must be a separate sourced edit."""
    if status not in ("resolved", "loan_ok"):
        raise ConflictError(f"status must be 'resolved' or 'loan_ok', got {status!r}")
    if not by or not by.strip():
        raise ConflictError("'by' (who resolved it) is required")
    if not reason or not reason.strip():
        raise ConflictError("'reason' is required")
    reg = load_registry(path)
    for c in reg["conflicts"]:
        if c["id"] == conflict_id:
            ts = (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")
            c["status"] = status
            c["resolved_at"] = ts
            c["resolution"] = {"by": by.strip(), "reason": reason.strip(), "at": ts,
                               "evidence": list(evidence or [])}
            save_registry(reg, path)
            return c
    raise KeyError(conflict_id)
