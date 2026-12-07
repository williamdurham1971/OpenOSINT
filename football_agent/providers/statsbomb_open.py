"""StatsBomb Open Data (free, public GitHub repo) - competitions, matches, lineups.

Coverage is limited to the competitions StatsBomb chose to release; it generally
does NOT include the current 2025/26 club seasons, so ``fetch_player_season_stats``
only aggregates what lineups actually contain (appearances, not goals/xG).
"""

from __future__ import annotations

import json
import os
import urllib.request
from datetime import date
from pathlib import Path
from typing import Any, Callable

from .base import ProviderError

BASE_URL = "https://raw.githubusercontent.com/statsbomb/open-data/master/data"


def cache_dir() -> Path:
    return Path(os.environ.get("FOOTBALL_AGENT_CACHE") or Path.home() / ".cache" / "football_agent")


def _http_get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "football-agent/0.1"})
    with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 (fixed https host)
        return resp.read()


class StatsBombOpenProvider:
    name = "statsbomb_open"

    def __init__(self, fetch: Callable[[str], bytes] | None = None, cache: Path | None = None):
        self._fetch = fetch or _http_get
        self.cache = (cache or cache_dir()) / "statsbomb_open"

    def _get(self, rel: str) -> Any:
        path = self.cache / rel
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        url = f"{BASE_URL}/{rel}"
        try:
            raw = self._fetch(url)
        except Exception as exc:  # network errors surface as ProviderError
            raise ProviderError(f"statsbomb_open: failed to fetch {url}: {exc}") from exc
        data = json.loads(raw)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        return data

    @staticmethod
    def source_url(rel: str) -> str:
        return f"{BASE_URL}/{rel}"

    def competitions(self) -> list[dict]:
        return self._get("competitions.json")

    def matches(self, competition_id: int, season_id: int) -> list[dict]:
        return self._get(f"matches/{competition_id}/{season_id}.json")

    def lineups(self, match_id: int) -> list[dict]:
        return self._get(f"lineups/{match_id}.json")

    def _find_season(self, season_name: str, competition_id: int | None = None) -> list[dict]:
        return [c for c in self.competitions()
                if c.get("season_name") == season_name
                and (competition_id is None or c.get("competition_id") == competition_id)]

    # ---- DataProvider protocol ------------------------------------------------
    def fetch_squad(self, team_ref: str, season: str, competition_id: int | None = None) -> list[dict]:
        """Players who appeared in a lineup for ``team_ref`` in that season."""
        seen: dict[int, dict] = {}
        for comp in self._find_season(season, competition_id):
            for m in self.matches(comp["competition_id"], comp["season_id"]):
                teams = {m["home_team"]["home_team_name"], m["away_team"]["away_team_name"]}
                if team_ref not in teams:
                    continue
                for team in self.lineups(m["match_id"]):
                    if team.get("team_name") != team_ref:
                        continue
                    for pl in team.get("lineup", []):
                        seen.setdefault(pl["player_id"], {
                            "name": pl.get("player_name"),
                            "statsbomb_player_id": pl["player_id"],
                            "nationality": (pl.get("country") or {}).get("name"),
                            "shirt_no": pl.get("jersey_number"),
                        })
        return sorted(seen.values(), key=lambda r: r["name"] or "")

    def fetch_player_season_stats(self, player_ref: str, season: str,
                                  competition_id: int | None = None) -> dict:
        """Count lineup appearances only. Other stat fields are left out (not null-filled)."""
        comps = self._find_season(season, competition_id)
        if not comps:
            raise ProviderError(f"statsbomb_open: no open-data coverage for season {season!r}")
        apps, starts, srcs = 0, 0, []
        for comp in comps:
            rel_m = f"matches/{comp['competition_id']}/{comp['season_id']}.json"
            for m in self.matches(comp["competition_id"], comp["season_id"]):
                rel = f"lineups/{m['match_id']}.json"
                for team in self.lineups(m["match_id"]):
                    for pl in team.get("lineup", []):
                        if pl.get("player_name") != player_ref and pl.get("player_nickname") != player_ref:
                            continue
                        pos = pl.get("positions") or []
                        if not pos:
                            continue  # unused substitute
                        apps += 1
                        starts += any(p.get("start_reason") == "Starting XI" for p in pos)
                        srcs.append(self.source_url(rel))
            srcs.append(self.source_url(rel_m))
        if apps == 0:
            raise ProviderError(f"statsbomb_open: {player_ref!r} not found in {season} open data")
        return {"fields": {"apps": apps, "starts": starts},
                "source": self.source_url("competitions.json"),
                "evidence": sorted(set(srcs)), "as_of": date.today().isoformat()}

    def fetch_transfers(self, team_ref: str, season: str) -> list[dict]:
        raise ProviderError("statsbomb_open has no transfer data")
