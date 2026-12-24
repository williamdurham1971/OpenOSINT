"""Propose (and optionally apply) a sourced update to a player file."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from ..models import age_on
from .base import DataProvider

PLAYERS_DIR = Path(__file__).resolve().parent.parent / "data" / "players"


def propose_update(player_id: str, provider: DataProvider, season: str, *,
                   player_ref: str | None = None, apply: bool = False,
                   players_dir: Path = PLAYERS_DIR) -> dict:
    """Diff provider stats against ``stats_2025_26``. Writes only if ``apply=True``.

    Only fields the provider actually returned are compared; nothing is nulled or guessed.
    Applying also appends the provider source and bumps ``as_of``.
    """
    # stats are stored per season key; never write one season's numbers into another season's field
    y = int(str(season).split("/")[0])
    stats_key = f"stats_{y}_{(y + 1) % 100:02d}"
    if apply and stats_key != "stats_2025_26":
        raise ValueError(f"season {season} maps to {stats_key}, which the player schema does not have; "
                         "refusing to write it into stats_2025_26 (dry run only)")
    path = players_dir / f"{player_id}.json"
    player = json.loads(path.read_text(encoding="utf-8"))
    if getattr(provider, "name", None) == "api_football":
        got = provider.fetch_player_season_stats(player_ref or player_id, season,
                                                 league_hint=player.get("current_club_league"))
    else:
        got = provider.fetch_player_season_stats(player_ref or player["name"], season)
    fields, source = got.get("fields") or {}, got.get("source")
    if not source:
        raise ValueError("provider result has no source URL; refusing to propose an unsourced update")
    stats = player.get("stats_2025_26") or {}
    changes = [{"field": f"stats_2025_26.{k}", "old": stats.get(k), "new": v, "source": source}
               for k, v in sorted(fields.items()) if v is not None and stats.get(k) != v]
    # optional top-level fields (current_club, contract_until) - only when the provider returned them
    for k, v in sorted((got.get("top_level") or {}).items()):
        if v is not None and player.get(k) != v:
            changes.append({"field": k, "old": player.get(k), "new": v, "source": source})
    diff = {"player_id": player_id, "provider": getattr(provider, "name", "?"), "season": season,
            "source": source, "evidence": got.get("evidence", []), "as_of": got.get("as_of"),
            "changes": changes, "applied": False}
    if apply and changes:
        for ch in changes:
            if ch["field"].startswith("stats_2025_26."):
                stats[ch["field"].split(".", 1)[1]] = ch["new"]
            else:
                player[ch["field"]] = ch["new"]
        player["stats_2025_26"] = stats
        player["sources"] = list(dict.fromkeys([*(player.get("sources") or []), source]))
        if got.get("as_of"):
            player["as_of"] = got["as_of"]
            age = age_on(player.get("date_of_birth"), date.fromisoformat(got["as_of"][:10]))
            if age is not None:
                player["age"] = age  # stored age always refers to as_of
        dq = player.get("data_quality") or {}
        note = (f"REFRESHED {got.get('as_of')} via {diff['provider']} ({season}): "
                f"{', '.join(c['field'] for c in changes)} from {source}.")
        dq["notes"] = f"{dq['notes']} {note}" if dq.get("notes") else note
        player["data_quality"] = dq
        path.write_text(json.dumps(player, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        diff["applied"] = True
    return diff
