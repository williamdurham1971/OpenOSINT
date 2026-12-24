"""Merge transfermarkt-datasets totals into player files and backtest records.

Rules (see ``merge_line``): our sourced value and the dataset are compared on the strongest shared
field. Equal -> only nulls are filled. Ours lower -> ours was a mid-season snapshot, the whole line
is replaced by the final totals and the old values go into the notes (players only). Ours higher ->
different scope or an error somewhere: nothing is written, the case is reported.
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any, Optional

from ..models import age_on
from .transfermarkt_open import (
    COMPLETE_GAMES,
    DATASET_URL,
    SNAPSHOT,
    TransfermarktOpenProvider,
    club_match,
    league_id,
    name_key,
)

DATA = Path(__file__).resolve().parent.parent / "data"
LINE = ("apps", "starts", "minutes", "goals", "assists")
LABELS = {"GB1": "Premier League", "ES1": "La Liga", "IT1": "Serie A", "L1": "Bundesliga",
          "FR1": "Ligue 1", "NL1": "Eredivisie", "PO1": "Liga Portugal", "TR1": "Süper Lig",
          "RU1": "Russian Premier League", "UKR1": "Ukrainian Premier League"}
VALUATION_CUTOFF = "2026-07-06"


def merge_line(ours: dict[str, Any], tm: dict[str, int]) -> tuple[str, dict[str, int]]:
    """Return (verdict, new values); verdict is fill | same | replace | conflict."""
    def tol(k: str) -> int:  # sources round stoppage/substitution minutes differently
        return max(15, round(tm[k] * 0.02)) if k == "minutes" else 0

    known = [k for k in LINE if isinstance(ours.get(k), int)]
    solid = [k for k in known if k != "assists"]  # assist definitions differ between sources
    if any(ours[k] > tm[k] + tol(k) for k in solid):
        return "conflict", {}
    if any(ours[k] < tm[k] - tol(k) for k in solid):
        return "replace", {k: tm[k] for k in LINE if ours.get(k) != tm[k]}
    new = {k: tm[k] for k in LINE if ours.get(k) is None}
    return ("fill" if new else "same"), new


def _note(rec: dict[str, Any], text: str, *urls: str) -> None:
    dq = rec.get("data_quality") or {}
    dq["notes"] = f"{dq['notes']} {text}" if dq.get("notes") else text
    rec["data_quality"] = dq
    rec["sources"] = list(dict.fromkeys([*(rec.get("sources") or []), *urls]))


def _write(path: Path, rec: dict[str, Any]) -> None:
    path.write_text(json.dumps(rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def update_player(p: dict[str, Any], prov: TransfermarktOpenProvider,
                  moved: frozenset[str] = frozenset()) -> dict[str, Any]:
    """Mutate ``p`` in place and return what happened. ``as_of`` is NOT bumped: the snapshot is
    older than most files, so it must not make a file look fresher than it is. ``moved`` holds
    players another club's dossier claims: their snapshot contract may be obsolete, so skip it."""
    out: dict[str, Any] = {"id": p["player_id"], "status": "unmatched"}
    row, how = prov.find_player(p["name"], p.get("date_of_birth"), [p.get("current_club")])
    out["match"] = how
    if row is None:
        if how == "dob mismatch":
            out["dataset_dobs"] = sorted({(r["date_of_birth"] or "?")[:10]
                                          for r in prov.by_name[name_key(p["name"])]})
            out["our_dob"] = p["date_of_birth"]
        return out
    dob = (row["date_of_birth"] or "")[:10]
    if how == "name+club" and dob and isinstance(p.get("age"), int):
        if abs(2026 - int(dob[:4]) - p["age"]) > 1:
            return {**out, "match": "name+club but age differs"}
    st = dict(p.get("stats_2025_26") or {})
    comp, label = league_id(st.get("competition")), None
    if not st.get("competition") and all(st.get(k) is None for k in LINE):
        comps = {x["comp"] for x in prov.league_lines(row["player_id"], 2025)}
        if len(comps) == 1:
            comp = comps.pop()
            label = LABELS[comp]
    tm = prov.season_totals(row["player_id"], 2025, comp) if comp else None
    verdict, new = merge_line(st, tm) if tm else ("no complete league line", {})
    out["status"], out["ours"], out["dataset"] = verdict, {k: st.get(k) for k in LINE}, tm
    old = {k: st[k] for k in new if st.get(k) is not None}
    if new:
        p["stats_2025_26"] = {**st, **({"competition": label} if label else {}), **new}
    top: dict[str, Any] = {}
    if p.get("date_of_birth") is None and dob:
        top["date_of_birth"] = dob
        if p.get("as_of"):
            p["age"] = age_on(dob, date.fromisoformat(p["as_of"][:10]))
    if p.get("preferred_foot") is None and row["foot"] in ("left", "right", "both"):
        top["preferred_foot"] = row["foot"]
    if p.get("height_cm") is None and row["height_in_cm"]:
        top["height_cm"] = int(float(row["height_in_cm"]))
    mv = prov.market_value(row["player_id"], VALUATION_CUTOFF)
    if p.get("market_value_eur_m") is None and mv and mv[1] >= "2025-12":
        top["market_value_eur_m"] = mv[0]
    end = (row["contract_expiration_date"] or "")[:4]
    if (p.get("contract_until") is None and end > "2026" and p["player_id"] not in moved
            and club_match(p.get("current_club"), row["current_club_name"])):
        top["contract_until"] = int(end)
    p.update(top)
    out["filled"] = sorted(new) + sorted(top)
    if new or top:
        bits = [f"TRANSFERMARKT-DATASETS (snapshot {SNAPSHOT}, matched by {how}):"]
        if new:
            bits.append(f"2025/26 {LABELS[comp]} totals summed from per-match rows set {', '.join(new)}"
                        + (f"; replaced mid-season values {json.dumps(old)}." if old else "."))
        if top:
            bits.append(f"Filled {', '.join(top)}"
                        + (f" (value dated {mv[1]})" if "market_value_eur_m" in top else "") + ".")
        _note(p, " ".join(bits), row["url"], DATASET_URL)
    return out


def update_transfer(rec: dict[str, Any], prov: TransfermarktOpenProvider) -> dict[str, Any]:
    """Fill nulls of a backtest record; sourced values are never overwritten here."""
    out: dict[str, Any] = {"id": rec["transfer_id"], "filled": []}
    s1, pre = rec["outcome"]["season1"], rec["pre_transfer"]

    def start(label: Optional[str]) -> Optional[int]:
        return int(label[:4]) if label and "/" in label else None  # calendar-year seasons: skip

    y1, l1 = start(s1.get("season")), league_id(rec.get("to_league"))
    y0, l0 = start(pre.get("season")), league_id(rec.get("from_league"))
    row, how = prov.find_player(rec["player_name"], rec.get("date_of_birth"))
    if row is None and not rec.get("date_of_birth"):
        for y, lg, club in ((y1, l1, rec["to_club"]), (y0, l0, rec["from_club"])):
            if row is None and y and lg:
                row, how = prov.find_by_season_club(rec["player_name"], y, lg, club)
    out["match"] = how
    if row is None:
        return out
    for tag, block, y, lg, club, names in (
            ("season1", s1, y1, l1, rec["to_club"],
             {"apps": "league_apps", "starts": "league_starts", "minutes": "league_minutes"}),
            ("pre_transfer", pre, y0, l0, rec["from_club"], {})):
        tm = prov.season_totals(row["player_id"], y, lg, club) if y and lg else None
        if tm is None:
            out[tag] = "no complete league line"
            continue
        ours = {k: block.get(names.get(k, k)) for k in LINE}
        verdict, new = merge_line(ours, tm)
        out[tag] = verdict
        if verdict in ("replace", "conflict"):
            out[f"{tag}_diff"] = {"ours": ours, "dataset": tm}
            continue
        for k, v in new.items():
            block[names.get(k, k)] = v
            out["filled"].append(f"{tag}.{names.get(k, k)}")
    if pre.get("market_value_eur_m") is None:
        mv = prov.market_value(row["player_id"], f"{rec['window'][:4]}-06-30")
        if mv:
            pre["market_value_eur_m"], pre["market_value_date"] = mv
            out["filled"].append("pre_transfer.market_value_eur_m")
    if out["filled"]:
        _note(rec, f"TRANSFERMARKT-DATASETS (snapshot {SNAPSHOT}, matched by {how}): filled "
                   f"{', '.join(out['filled'])}; league totals summed from per-match rows for the "
                   "named club only.", row["url"], DATASET_URL)
    return out


def _claimed_elsewhere(data: Path) -> frozenset[str]:
    path = data / "conflicts.json"
    if not path.exists():
        return frozenset()
    return frozenset(c["player_id"] for c in json.loads(path.read_text(encoding="utf-8"))["conflicts"]
                     if c["status"] == "open" and "listed in" in str(c["dossier_says"]))


def run(kind: str, prov: TransfermarktOpenProvider, *, apply: bool = False,
        data: Path = DATA) -> dict[str, Any]:
    folder = data / ("players" if kind == "players" else "backtest/transfers")
    moved = _claimed_elsewhere(data)
    rows, changed = [], 0
    for path in sorted(folder.glob("*.json")):
        rec = json.loads(path.read_text(encoding="utf-8"))
        if rec.get("demo") or DATASET_URL in (rec.get("sources") or []):
            continue  # already imported: running twice changes nothing
        res = update_player(rec, prov, moved) if kind == "players" else update_transfer(rec, prov)
        rows.append(res)
        if res.get("filled"):
            changed += 1
            if apply:
                _write(path, rec)
    filled = Counter(f for r in rows for f in r.get("filled", []))
    return {"kind": kind, "applied": apply, "snapshot": SNAPSHOT, "dataset": DATASET_URL,
            "leagues": sorted(COMPLETE_GAMES), "records": len(rows), "changed": changed,
            "match": dict(Counter(r["match"] for r in rows)),
            "verdicts": dict(Counter(r.get("status", r.get("season1", "unmatched")) for r in rows)),
            "filled_fields": dict(filled.most_common()), "rows": rows}
