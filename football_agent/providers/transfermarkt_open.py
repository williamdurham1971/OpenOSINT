"""transfermarkt-datasets (https://github.com/dcaribou/transfermarkt-datasets) provider.

An open snapshot of Transfermarkt data, FROZEN at 2026-07-06 (upstream updates are paused):
good for complete past seasons, useless for current squads. Raw files are downloaded to a local
cache and never committed. The underlying data was collected from Transfermarkt; clear the
rights before any commercial use.

Season totals are plain sums of the dataset's per-match ``appearances`` rows for ONE league and
season; ``starts`` counts ``starting_lineup`` rows. Only leagues whose fixture list is complete
in the snapshot are used (``COMPLETE_GAMES``), so a truncated season is never written as a full
one. Transfermarkt's assist definition is broader than Opta's.
"""

from __future__ import annotations

import csv
import gzip
import os
import re
import shutil
import sqlite3
import unicodedata
import urllib.request
from pathlib import Path
from typing import Any, Iterable, Optional

from .base import ProviderError, ProviderNotConfigured

BASE_URL = "https://pub-e682421888d945d684bcae8890b0ec20.r2.dev/data"
DATASET_URL = "https://github.com/dcaribou/transfermarkt-datasets"
SNAPSHOT = "2026-07-06"
TABLES = ("players", "clubs", "games", "appearances", "game_lineups", "player_valuations")
FIRST_SEASON = 2020
DEFAULT_CACHE = Path.home() / ".cache" / "football_agent" / "transfermarkt"

# our league label (normalised) -> Transfermarkt competition id
LEAGUES = {
    "premier league": "GB1", "la liga": "ES1", "laliga": "ES1", "serie a": "IT1",
    "bundesliga": "L1", "ligue 1": "FR1", "eredivisie": "NL1", "liga portugal": "PO1",
    "primeira liga": "PO1", "super lig": "TR1", "russian premier league": "RU1",
    "ukrainian premier league": "UKR1",
}
# Fixtures in a full season. Leagues absent here are missing or truncated in the snapshot (EFL,
# MLS, Liga MX, Belgium, Scotland, Denmark, Greece, calendar-year leagues) or have fixtures but no
# player appearances (Poland, Saudi Arabia, Switzerland, Austria, Croatia).
COMPLETE_GAMES = {"GB1": 380, "ES1": 380, "IT1": 380, "L1": 306, "FR1": 306, "NL1": 306,
                  "PO1": 306, "TR1": 306, "RU1": 240, "UKR1": 240}
_CLUB_NOISE = {"fc", "cf", "afc", "sc", "ac", "as", "ss", "ssc", "sv", "vfl", "vfb", "tsg", "rb",
               "sl", "cd", "rc", "ud", "us", "club", "de", "football", "calcio", "sad", "spa",
               "futbol", "the", "and", "1", "04", "05", "09", "1899", "1846", "1907", "1909"}


def norm(text: Optional[str]) -> str:
    text = (text or "").translate(str.maketrans("øØłŁđĐıßæÆ", "oOlLdDisaA"))
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def name_key(text: Optional[str]) -> str:
    """Word-order independent, so "Kim Min-jae" equals "Min-jae Kim"."""
    return " ".join(sorted(norm(text).split()))


def club_match(a: Optional[str], b: Optional[str]) -> bool:
    """True when one club name's distinctive words are contained in the other's."""
    ta, tb = ({t for t in norm(x).split() if t not in _CLUB_NOISE} for x in (a, b))
    return bool(ta and tb) and (ta <= tb or tb <= ta)


def league_id(label: Optional[str]) -> Optional[str]:
    return LEAGUES.get(norm(label))


def cache_dir() -> Path:
    return Path(os.environ.get("TRANSFERMARKT_DATA_DIR") or DEFAULT_CACHE)


def download(target: Optional[Path] = None, tables: Iterable[str] = TABLES) -> list[Path]:
    target = Path(target or cache_dir())
    target.mkdir(parents=True, exist_ok=True)
    out = []
    for t in tables:
        path = target / f"{t}.csv.gz"
        if not path.exists():
            tmp = path.with_suffix(".part")
            with urllib.request.urlopen(f"{BASE_URL}/{t}.csv.gz", timeout=300) as r, open(tmp, "wb") as f:
                shutil.copyfileobj(r, f)
            tmp.replace(path)
        out.append(path)
    return out


def _rows(path: Path) -> Iterable[dict[str, str]]:
    with gzip.open(path, "rt", encoding="utf-8", newline="") as f:
        yield from csv.DictReader(f)


def build_index(src: Path, db: Path) -> None:
    """Load the needed columns into sqlite (temporary file, then atomic rename)."""
    tmp = db.with_suffix(".building")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)

    def load(table: str, cols: list[str], keep=lambda r: True) -> None:
        con.execute(f"create table {table} ({', '.join(cols)})")
        con.executemany(f"insert into {table} values ({', '.join('?' * len(cols))})",
                        ([r[c] or None for c in cols] for r in _rows(src / f"{table}.csv.gz") if keep(r)))

    load("players", ["player_id", "name", "last_season", "date_of_birth", "foot", "height_in_cm",
                     "contract_expiration_date", "current_club_name", "url", "position"])
    load("clubs", ["club_id", "name"])
    load("games", ["game_id", "competition_id", "season", "home_club_id", "away_club_id"],
         lambda r: int(r["season"]) >= FIRST_SEASON and r["competition_id"] in COMPLETE_GAMES)
    ids = {r[0] for r in con.execute("select game_id from games")}
    load("appearances", ["game_id", "player_id", "player_club_id", "goals", "assists", "minutes_played"],
         lambda r: r["game_id"] in ids)
    load("game_lineups", ["game_id", "player_id"],
         lambda r: r["type"] == "starting_lineup" and r["game_id"] in ids)
    load("player_valuations", ["player_id", "date", "market_value_in_eur"], lambda r: r["date"] >= "2020")
    for i, on in enumerate(("games(game_id)", "appearances(player_id)", "appearances(game_id)",
                            "game_lineups(player_id, game_id)", "player_valuations(player_id)")):
        con.execute(f"create index i{i} on {on}")
    con.commit()
    con.close()
    tmp.replace(db)


class TransfermarktOpenProvider:
    name = "transfermarkt_open"

    def __init__(self, data_dir: Optional[Path] = None):
        d = Path(data_dir or cache_dir())
        db = d / "index.sqlite3"
        if not db.exists():
            if any(not (d / f"{t}.csv.gz").exists() for t in TABLES):
                raise ProviderNotConfigured(self.name, ["TRANSFERMARKT_DATA_DIR (or run `tm-download`)"])
            build_index(d, db)
        self.con = sqlite3.connect(db)
        self.con.row_factory = sqlite3.Row
        self.by_name: dict[str, list[sqlite3.Row]] = {}
        self.by_dob: dict[str, list[sqlite3.Row]] = {}
        for r in self.con.execute("select * from players"):
            self.by_name.setdefault(name_key(r["name"]), []).append(r)
            if r["date_of_birth"]:
                self.by_dob.setdefault(r["date_of_birth"][:10], []).append(r)
        self._complete: dict[tuple[str, int], set[str]] = {}

    # ---------------------------------------------------------------- identity
    def find_player(self, name: str, dob: Optional[str] = None,
                    clubs: Iterable[Optional[str]] = ()) -> tuple[Optional[sqlite3.Row], str]:
        """Return (row, how). Ambiguity or weak evidence returns (None, reason), never a guess."""
        named = self.by_name.get(name_key(name), [])
        if dob and len(dob) >= 10:
            hit = [r for r in named if (r["date_of_birth"] or "")[:10] == dob[:10]]
            if len(hit) == 1:
                return hit[0], "name+dob"
            words = set(norm(name).split())
            near = [r for r in self.by_dob.get(dob[:10], [])
                    if words <= set(norm(r["name"]).split()) or set(norm(r["name"]).split()) <= words]
            if len(near) == 1:
                return near[0], "partial name+dob"
            if len(hit) > 1 or len(near) > 1:
                return None, "ambiguous name+dob"
            return None, "dob mismatch" if named else "not in dataset"
        hit = [r for r in named if any(club_match(c, r["current_club_name"]) for c in clubs if c)]
        if len(hit) == 1:
            return hit[0], "name+club"
        return None, "ambiguous name+club" if hit else ("no dob, club differs" if named else "not in dataset")

    def find_by_season_club(self, name: str, season: int, comp: str,
                            club: str) -> tuple[Optional[sqlite3.Row], str]:
        """No date of birth: accept only a single namesake who played for ``club`` that season."""
        hit = [r for r in self.by_name.get(name_key(name), [])
               if self.season_totals(r["player_id"], season, comp, club)]
        return (hit[0], "name+club+season") if len(hit) == 1 else (None, "no unique name+club+season")

    # ------------------------------------------------------------------- stats
    def season_complete(self, comp: str, season: int, club_id: str) -> bool:
        """Full fixture list, and player appearances for every game of this club."""
        key = (comp, season)
        if key not in self._complete:
            games = self.con.execute(
                "select home_club_id h, away_club_id a, exists(select 1 from appearances x where "
                "x.game_id=g.game_id) ok from games g where competition_id=? and season=?",
                (comp, str(season))).fetchall()
            need = COMPLETE_GAMES.get(comp)
            # a season may be longer than the current format (e.g. Ligue 1 with 20 clubs), not shorter
            full = bool(need and len(games) >= need)
            gaps = {c for g in games if not g["ok"] for c in (g["h"], g["a"])}
            self._complete[key] = {c for g in games for c in (g["h"], g["a"])} - gaps if full else set()
        return club_id in self._complete[key]

    def league_lines(self, tm_id: str, season: int) -> list[dict[str, Any]]:
        """Per league and club totals for one season (complete leagues only)."""
        rows = self.con.execute(
            "select g.competition_id comp, a.player_club_id club_id, c.name club, count(*) apps, "
            "sum(cast(a.minutes_played as int)) minutes, sum(cast(a.goals as int)) goals, "
            "sum(cast(a.assists as int)) assists, sum(exists(select 1 from game_lineups l where "
            "l.player_id=a.player_id and l.game_id=a.game_id)) starts "
            "from appearances a join games g on g.game_id=a.game_id "
            "left join clubs c on c.club_id=a.player_club_id "
            "where a.player_id=? and g.season=? group by 1, 2", (tm_id, str(season)))
        return [dict(r) for r in rows if self.season_complete(r["comp"], season, r["club_id"])]

    def season_totals(self, tm_id: str, season: int, comp: str,
                      club: Optional[str] = None) -> Optional[dict[str, int]]:
        lines = [x for x in self.league_lines(tm_id, season) if x["comp"] == comp
                 and (club is None or club_match(club, x["club"]))]
        if not lines:
            return None
        return {k: sum(x[k] for x in lines) for k in ("apps", "starts", "minutes", "goals", "assists")}

    def market_value(self, tm_id: str, before: str) -> Optional[tuple[float, str]]:
        r = self.con.execute("select market_value_in_eur v, date from player_valuations where "
                             "player_id=? and date<=? order by date desc limit 1", (tm_id, before)).fetchone()
        return (round(float(r["v"]) / 1e6, 3), r["date"][:10]) if r and r["v"] else None

    # ------------------------------------------------------- DataProvider protocol
    def fetch_player_season_stats(self, player_ref: str, season: str) -> dict[str, Any]:
        row, how = self.find_player(player_ref)
        if row is None and len(self.by_name.get(name_key(player_ref), [])) == 1:
            row, how = self.by_name[name_key(player_ref)][0], "unique name"
        if row is None:
            raise ProviderError(f"{self.name}: {player_ref!r} not matched ({how})")
        y = int(str(season).split("/")[0])
        comps = {x["comp"] for x in self.league_lines(row["player_id"], y)}
        if len(comps) != 1:
            raise ProviderError(f"{self.name}: {player_ref!r} has {len(comps)} complete league(s) in {season}")
        return {"fields": self.season_totals(row["player_id"], y, comps.pop()), "source": row["url"],
                "as_of": SNAPSHOT, "evidence": [how, DATASET_URL]}

    def fetch_squad(self, team_ref: str, season: str) -> list[dict[str, Any]]:
        raise ProviderError(f"{self.name}: snapshot ends {SNAPSHOT}; it has no 2026/27 squads")

    def fetch_transfers(self, team_ref: str, season: str) -> list[dict[str, Any]]:
        raise ProviderError(f"{self.name}: transfers are not used (no loan flag in the dataset)")
