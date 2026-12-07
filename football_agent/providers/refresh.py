"""Propose (and optionally apply) a sourced update to a player file."""

from __future__ import annotations

import json
from pathlib import Path

from .base import DataProvider

PLAYERS_DIR = Path(__file__).resolve().parent.parent / "data" / "players"


def propose_update(player_id: str, provider: DataProvider, season: str, *,
                   player_ref: str | None = None, apply: bool = False,
                   players_dir: Path = PLAYERS_DIR) -> dict:
    """Diff provider stats against ``stats_2025_26``. Writes only if ``apply=True``.

    Only fields the provider actually returned are compared; nothing is nulled or guessed.
    Applying also appends the provider source and bumps ``as_of``.
    """
    path = players_dir / f"{player_id}.json"
    player = json.loads(path.read_text(encoding="utf-8"))
    got = provider.fetch_player_season_stats(player_ref or player["name"], season)
    fields, source = got.get("fields") or {}, got.get("source")
    if not source:
        raise ValueError("provider result has no source URL; refusing to propose an unsourced update")
    stats = player.get("stats_2025_26") or {}
    changes = [{"field": f"stats_2025_26.{k}", "old": stats.get(k), "new": v, "source": source}
               for k, v in sorted(fields.items()) if v is not None and stats.get(k) != v]
    diff = {"player_id": player_id, "provider": getattr(provider, "name", "?"), "season": season,
            "source": source, "evidence": got.get("evidence", []), "as_of": got.get("as_of"),
            "changes": changes, "applied": False}
    if apply and changes:
        for ch in changes:
            stats[ch["field"].split(".", 1)[1]] = ch["new"]
        player["stats_2025_26"] = stats
        player["sources"] = list(dict.fromkeys([*(player.get("sources") or []), source]))
        if got.get("as_of"):
            player["as_of"] = got["as_of"]
        path.write_text(json.dumps(player, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        diff["applied"] = True
    return diff
