"""Deterministic outcome labels for the backtest.

Labels (all computed from the record's ``outcome`` block; nothing is imputed):

* ``minutes_share`` (secondary, continuous) = season-1 league minutes / (league games x 90).
  null when league minutes are null or the league length for that season is not in the table.
* ``season1_success`` (primary, binary) = minutes_share >= 0.50 AND NOT loaned out within 12m.
  A record loaned out within 12 months is a failure even when minutes are unknown. Otherwise it
  is null unless both minutes_share and ``loaned_out_within_12m`` are known.
* ``early_exit`` (tertiary, binary) = ``left_within_24m`` as recorded (null stays null).
* ``apps_share`` (exploratory only) = league apps / league games. Appearances include
  substitute cameos, so it is a looser proxy; it is reported separately and never used for the
  primary label.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from .snapshot import season_start

SUCCESS_THRESHOLD = 0.50

# League games per club per season. Keyed by (league, season start year); "*" = all seasons
# in scope (2021/22-2023/24). Ligue 1 went from 20 to 18 clubs in 2023/24. Süper Lig 2022/23
# is left unknown on purpose: two clubs withdrew after the February 2023 earthquake and the
# schedule was irregular, so a single "available minutes" number would be invented.
LEAGUE_GAMES: dict[tuple[str, Any], Optional[int]] = {
    ("premier league", "*"): 38,
    ("la liga", "*"): 38,
    ("serie a", "*"): 38,
    ("bundesliga", "*"): 34,
    ("ligue 1", 2021): 38,
    ("ligue 1", 2022): 38,
    ("ligue 1", 2023): 34,
    ("eredivisie", "*"): 34,
    ("primeira liga", "*"): 34,
    ("süper lig", 2021): 38,
    ("süper lig", 2022): None,
    ("süper lig", 2023): 38,
}


def league_games(league: Optional[str], season: Optional[str]) -> Optional[int]:
    lg = (league or "").strip().lower().replace("super lig", "süper lig")
    start = season_start(season)
    if (lg, start) in LEAGUE_GAMES:
        return LEAGUE_GAMES[(lg, start)]
    return LEAGUE_GAMES.get((lg, "*"))


@dataclass
class Outcome:
    transfer_id: str
    league_games: Optional[int]
    minutes_share: Optional[float]
    apps_share: Optional[float]
    season1_success: Optional[bool]
    early_exit: Optional[bool]
    loaned_out_within_12m: Optional[bool]


def label(rec: dict[str, Any]) -> Outcome:
    out = rec.get("outcome") or {}
    s1 = out.get("season1") or {}
    games = league_games(rec.get("to_league"), s1.get("season"))
    mins = s1.get("league_minutes")
    apps = s1.get("league_apps")
    share = round(min(1.0, mins / (games * 90)), 4) if games and isinstance(mins, int) else None
    apps_share = round(min(1.0, apps / games), 4) if games and isinstance(apps, int) else None
    loaned = out.get("loaned_out_within_12m")
    if loaned is True:
        success: Optional[bool] = False
    elif share is not None and loaned is False:
        success = share >= SUCCESS_THRESHOLD
    else:
        success = None
    left = out.get("left_within_24m")
    return Outcome(
        transfer_id=rec.get("transfer_id", "?"),
        league_games=games,
        minutes_share=share,
        apps_share=apps_share,
        season1_success=success,
        early_exit=left if isinstance(left, bool) else None,
        loaned_out_within_12m=loaned if isinstance(loaned, bool) else None,
    )


def league_table_rows() -> list[dict[str, Any]]:
    return [
        {"league": lg, "season": "all (2021-2023)" if s == "*" else f"{s}/{(s + 1) % 100:02d}",
         "games": g, "available_minutes": g * 90 if g else None}
        for (lg, s), g in LEAGUE_GAMES.items()
    ]
