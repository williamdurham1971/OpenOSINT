"""API-Football v3 (api-sports.io) provider - stdlib only.

Facts this module relies on (API-Football v3 docs, https://www.api-football.com/documentation-v3;
NOTE: the docs host was not reachable from the build sandbox, so these come from prior
knowledge of the published docs and must be re-checked against the live page):

* base URL ``https://v3.football.api-sports.io``; auth header ``x-apisports-key``; GET only.
* every response is an envelope ``{get, parameters, errors, results, paging{current,total}, response}``;
  errors come back with HTTP 200 and a non-empty ``errors`` (list or dict) -> treated as failure.
* rate-limit headers: ``x-ratelimit-requests-limit`` / ``x-ratelimit-requests-remaining`` (daily)
  and ``X-RateLimit-Limit`` / ``X-RateLimit-Remaining`` (per minute).
* ``/players`` is paginated (``page`` param, 20 items/page); ``search`` needs >= 4 chars and a
  ``league`` or ``team``; the season is the starting year (2026 for 2026/27).
* free plan: 100 requests/day, ~10/minute, and only a limited window of seasons (historically
  older seasons only) - a request for an inaccessible season returns an ``errors`` entry
  (e.g. ``{"plan": "Free plans do not have access to this season..."}``), which we surface.

Owner's rule: nothing is invented. Values the API does not return stay ``None``; every value
carries the endpoint URL (without key - the key only travels in a header) and an ``as_of`` date.
The API key is never logged, cached or written anywhere.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path
from typing import Any, Callable

from .base import ProviderError, ProviderNotConfigured
from .statsbomb_open import cache_dir

BASE_URL = "https://v3.football.api-sports.io"
KEY_HEADER = "x-apisports-key"
MIN_INTERVAL_S = 7.0
PROXY_PLACEHOLDER = "proxy-injected"
DATA_DIR = Path(__file__).resolve().parent.parent / "data"
ID_MAP_PATH = DATA_DIR / "provider_ids" / "api_football.json"
DEFAULT_TTL_S = 12 * 3600
DAILY_RESERVE = 2  # stop before the last requests of the day are spent

# ISO-3 codes used in our club files -> API-Football country names (only what we can map surely).
COUNTRY_NAMES = {
    "ENG": "England", "ESP": "Spain", "ITA": "Italy", "GER": "Germany", "FRA": "France",
    "POR": "Portugal", "NED": "Netherlands", "BEL": "Belgium", "TUR": "Turkey", "SCO": "Scotland",
    "AUT": "Austria", "SUI": "Switzerland", "GRE": "Greece", "CZE": "Czech-Republic",
    "DEN": "Denmark", "NOR": "Norway", "CYP": "Cyprus", "CRO": "Croatia", "SRB": "Serbia",
    "UKR": "Ukraine", "POL": "Poland", "KAZ": "Kazakhstan", "AZE": "Azerbaijan",
}


class QuotaExhausted(ProviderError):
    pass


class APIError(ProviderError):
    def __init__(self, url: str, errors: Any):
        self.url, self.errors = url, errors
        super().__init__(f"api_football: API returned errors for {url}: {errors}")


def season_to_api(season: str | int) -> int:
    """'2026/27' -> 2026, '2026-27' -> 2026, 2026 -> 2026."""
    if isinstance(season, int):
        return season
    m = re.fullmatch(r"\s*(\d{4})(?:\s*[/-]\s*(\d{2}|\d{4}))?\s*", str(season))
    if not m:
        raise ValueError(f"unrecognised season {season!r}; expected e.g. '2026/27'")
    return int(m.group(1))


def season_label(year: int) -> str:
    return f"{year}/{str(year + 1)[-2:]}"


_FOLD = str.maketrans({"ı": "i", "ø": "o", "Ø": "O", "ß": "ss", "æ": "ae", "Æ": "AE", "đ": "d", "Đ": "D",
                       "ł": "l", "Ł": "L", "þ": "th", "œ": "oe"})


def norm(s: str | None) -> str:
    # dotless i / ø / ß etc. have no NFKD decomposition and would otherwise be dropped ('Aydın' -> 'aydn')
    s = (s or "").translate(_FOLD)
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", s.lower()).split())


def _default_transport(url: str, headers: dict[str, str]) -> tuple[int, dict[str, str], bytes]:
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 (fixed https host)
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, {k.lower(): v for k, v in (exc.headers or {}).items()}, exc.read() or b""


class APIFootballClient:
    def __init__(self, env: dict[str, str] | None = None, *,
                 transport: Callable[[str, dict[str, str]], tuple[int, dict, bytes]] | None = None,
                 cache: Path | None = None, ttl_s: int | None = None,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.time,
                 daily_reserve: int = DAILY_RESERVE):
        env = os.environ if env is None else env
        key = env.get("API_FOOTBALL_KEY")
        if not key:
            if env.get("API_FOOTBALL_KEY_VIA_PROXY") == "1":
                key = PROXY_PLACEHOLDER
            else:
                raise ProviderNotConfigured("api_football", ["API_FOOTBALL_KEY"])
        self._key = key  # never logged / persisted
        self._transport = transport or _default_transport
        self.cache = (cache or cache_dir()) / "api_football"
        self.ttl_s = ttl_s if ttl_s is not None else int(env.get("API_FOOTBALL_CACHE_TTL") or DEFAULT_TTL_S)
        self._sleep, self._clock = sleep, clock
        self.daily_reserve = daily_reserve
        self.daily_remaining: int | None = None
        self.minute_remaining: int | None = None
        self.requests_made = 0
        # Hard floor between live requests, shared across processes via a stamp file: back-to-back
        # CLI calls once tripped the per-minute limit and got the account suspended.
        self.min_interval_s = float(env.get("API_FOOTBALL_MIN_INTERVAL") or MIN_INTERVAL_S)

    def _throttle(self) -> None:
        stamp = self.cache / ".last_request"
        try:
            wait = self.min_interval_s - (self._clock() - float(stamp.read_text()))
        except (OSError, ValueError):
            wait = 0
        if wait > 0:
            self._sleep(wait)
        self.cache.mkdir(parents=True, exist_ok=True)
        stamp.write_text(str(self._clock()))

    def __repr__(self) -> str:  # keep the key out of reprs/tracebacks
        return f"APIFootballClient(cache={self.cache}, daily_remaining={self.daily_remaining})"

    @staticmethod
    def url(endpoint: str, params: dict | None = None) -> str:
        q = urllib.parse.urlencode(sorted((k, v) for k, v in (params or {}).items() if v is not None))
        return f"{BASE_URL}/{endpoint.strip('/')}" + (f"?{q}" if q else "")

    def _cache_path(self, url: str) -> Path:
        return self.cache / (hashlib.sha256(url.encode()).hexdigest()[:32] + ".json")

    def get(self, endpoint: str, params: dict | None = None, *, use_cache: bool = True) -> dict:
        url = self.url(endpoint, params)
        path = self._cache_path(url)
        if use_cache and path.exists() and self._clock() - path.stat().st_mtime < self.ttl_s:
            return json.loads(path.read_text(encoding="utf-8"))["body"]
        if self.daily_remaining is not None and self.daily_remaining <= self.daily_reserve:
            raise QuotaExhausted(
                f"api_football: daily quota nearly exhausted ({self.daily_remaining} left, reserve "
                f"{self.daily_reserve}); stopping before {url}")
        if self.minute_remaining is not None and self.minute_remaining <= 0:
            self._sleep(60)
            self.minute_remaining = None
        self._throttle()
        try:
            status, headers, raw = self._transport(url, {KEY_HEADER: self._key,
                                                        "User-Agent": "football-agent/0.1"})
        except Exception as exc:
            raise ProviderError(f"api_football: request to {url} failed: {type(exc).__name__}") from None
        self.requests_made += 1
        h = {k.lower(): v for k, v in (headers or {}).items()}
        # header names are case-insensitive, and daily/minute differ only in the "requests-" part
        if h.get("x-ratelimit-requests-remaining") is not None:
            self.daily_remaining = int(h["x-ratelimit-requests-remaining"])
        if h.get("x-ratelimit-remaining") is not None:
            self.minute_remaining = int(h["x-ratelimit-remaining"])
        if status == 429:
            raise QuotaExhausted(f"api_football: HTTP 429 rate limited on {url}")
        if status != 200:
            raise ProviderError(f"api_football: HTTP {status} for {url}")
        try:
            body = json.loads(raw)
        except ValueError:
            raise ProviderError(f"api_football: non-JSON response for {url}") from None
        if body.get("errors"):
            raise APIError(url, body["errors"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"url": url, "fetched_on": date.today().isoformat(), "body": body}),
                        encoding="utf-8")
        return body

    def get_all(self, endpoint: str, params: dict | None = None, max_pages: int = 20) -> list:
        """Follow ``paging`` (page=1..total)."""
        params = dict(params or {})
        out: list = []
        page = 1
        while True:
            body = self.get(endpoint, {**params, "page": page} if page > 1 else params)
            out.extend(body.get("response") or [])
            total = (body.get("paging") or {}).get("total") or 1
            if page >= total:
                return out
            if page >= max_pages:
                # a truncated candidate list could make a non-unique match look unique
                raise ProviderError(f"api_football: {endpoint} has {total} pages, more than max_pages={max_pages}")
            page += 1


# ---- id map ----------------------------------------------------------------------------------
def load_id_map(path: Path = ID_MAP_PATH) -> dict:
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
    else:
        data = {}
    for k in ("players", "clubs", "leagues"):
        data.setdefault(k, {})
    return data


def save_id_map(data: dict, path: Path = ID_MAP_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _p90(v: Any, minutes: int | None) -> float | None:
    if v is None or not minutes or minutes <= 0:
        return None
    return round(v * 90 / minutes, 2)


def _sum(vals: list) -> int | None:
    # any missing entry makes the total unknown: a partial sum would be a fabricated number
    if not vals or any(v is None for v in vals):
        return None
    return sum(vals)


def aggregate_statistics(stats: list[dict], league_hint: str | None = None) -> dict:
    """Map an API ``statistics`` list onto our ``stats_2025_26`` keys.

    Rule: entries are grouped by competition (league id). Entries in the same league are SUMMED
    (covers a mid-season move between two clubs of the same league). The chosen group is the one
    whose league name matches ``league_hint`` (our ``current_club_league``) if any, else the group
    with the most minutes. Cups/European games are not mixed into league numbers.
    """
    groups: dict[Any, list[dict]] = {}
    for s in stats:
        groups.setdefault((s.get("league") or {}).get("id"), []).append(s)
    if not groups:
        return {}

    def mins(g):
        return sum(((e.get("games") or {}).get("minutes") or 0) for e in g)

    chosen = None
    if league_hint:
        chosen = next((g for g in groups.values()
                       if norm((g[0].get("league") or {}).get("name")) == norm(league_hint)), None)
    chosen = chosen or max(groups.values(), key=mins)

    def f(e, a, b):
        return (e.get(a) or {}).get(b)

    minutes = _sum([f(e, "games", "minutes") for e in chosen])
    tackles = _sum([f(e, "tackles", "total") for e in chosen])
    inter = _sum([f(e, "tackles", "interceptions") for e in chosen])
    ti = None if tackles is None or inter is None else tackles + inter
    # passes.accuracy: weighted by minutes, only if every value is a plausible percentage.
    # passes.accuracy in the /players season block is not reliably a completion percentage (it is
    # widely reported as an average count of accurate passes per game), and the official docs could
    # not be checked; a 0-100 range test cannot tell the two apart, so it is not mapped.
    pct = None
    duels_t, duels_w = _sum([f(e, "duels", "total") for e in chosen]), _sum([f(e, "duels", "won") for e in chosen])
    return {
        "competition": (chosen[0].get("league") or {}).get("name"),
        "apps": _sum([f(e, "games", "appearences") for e in chosen]),  # [sic] API spelling
        "starts": _sum([f(e, "games", "lineups") for e in chosen]),
        "minutes": minutes,
        "goals": _sum([f(e, "goals", "total") for e in chosen]),
        "assists": _sum([f(e, "goals", "assists") for e in chosen]),
        "shots_p90": _p90(_sum([f(e, "shots", "total") for e in chosen]), minutes),
        "key_passes_p90": _p90(_sum([f(e, "passes", "key") for e in chosen]), minutes),
        "dribbles_p90": _p90(_sum([f(e, "dribbles", "success") for e in chosen]), minutes),
        "tackles_interceptions_p90": _p90(ti, minutes),
        "pass_completion_pct": pct,
        "duels_won_pct": round(100 * duels_w / duels_t, 1) if duels_t and duels_w is not None else None,
        "_teams": sorted({(e.get("team") or {}).get("name") for e in stats if e.get("team")}),
    }


class APIFootballProvider:
    name = "api_football"

    def __init__(self, client: APIFootballClient | None = None, *, id_map_path: Path = ID_MAP_PATH,
                 env: dict[str, str] | None = None, today: date | None = None):
        self.client = client or APIFootballClient(env)
        self.id_map_path = id_map_path
        self.today = today or date.today()

    # ---- resolution ------------------------------------------------------------------------
    def _api_id(self, kind: str, ref: str) -> int:
        if str(ref).startswith("api:"):
            return int(str(ref)[4:])
        if str(ref).isdigit():
            return int(ref)
        entry = load_id_map(self.id_map_path)[kind].get(ref)
        if not entry:
            raise ProviderError(f"api_football: {kind[:-1]} {ref!r} is not linked; run "
                                f"`provider-link --{'player' if kind == 'players' else 'club'} {ref}`")
        return int(entry["api_id"])

    def league_id(self, league_name: str, country_code: str | None = None) -> dict:
        """Resolve our league name -> API league id (cached in the id map)."""
        idmap = load_id_map(self.id_map_path)
        key = f"{country_code or ''}:{league_name}"
        if key in idmap["leagues"]:
            return {"status": "linked", **idmap["leagues"][key]}
        params = {"search": league_name}
        if country_code in COUNTRY_NAMES:
            params["country"] = COUNTRY_NAMES[country_code]
        resp = self.client.get("leagues", params).get("response") or []
        cands = [{"api_id": r["league"]["id"], "name": r["league"]["name"], "type": r["league"].get("type"),
                  "country": (r.get("country") or {}).get("name")} for r in resp]
        leagues = [c for c in cands if c["type"] == "League"]
        exact = [c for c in leagues if norm(c["name"]) == norm(league_name)]
        if len(leagues) > 1 and len(exact) == 1:
            leagues = exact
        if len(leagues) == 1:
            entry = {**leagues[0], "confidence": "medium", "how": f"/leagues search {league_name!r}: single League hit"}
            idmap["leagues"][key] = entry
            save_id_map(idmap, self.id_map_path)
            return {"status": "linked", **entry}
        return {"status": "ambiguous" if cands else "not_found", "candidates": cands}

    def link_club(self, club: dict, accept: int | None = None) -> dict:
        idmap = load_id_map(self.id_map_path)
        cid = club["club_id"]
        if accept is not None:
            idmap["clubs"][cid] = {"api_id": int(accept), "confidence": "high", "how": "pinned manually (--accept)",
                                   "linked_on": self.today.isoformat()}
            save_id_map(idmap, self.id_map_path)
            return {"status": "linked", **idmap["clubs"][cid]}
        name = club.get("short_name") or club["name"]
        # The live API rejects `country` combined with `search` on /teams, so filter by country here.
        params = {"search": name}
        resp = self.client.get("teams", params).get("response") or []
        cands = [{"api_id": r["team"]["id"], "name": r["team"]["name"], "country": r["team"].get("country"),
                  "founded": r["team"].get("founded")} for r in resp]
        want_country = COUNTRY_NAMES.get(club.get("country"))
        if want_country:
            cands = [c for c in cands if c["country"] == want_country]
        wanted = {norm(club.get("name")), norm(club.get("short_name"))} - {""}
        exact = [c for c in cands if norm(c["name"]) in wanted]
        if len(exact) == 1:
            idmap["clubs"][cid] = {"api_id": exact[0]["api_id"], "confidence": "high",
                                   "how": f"/teams search {name!r} (country filtered client-side): unique exact name match",
                                   "linked_on": self.today.isoformat()}
            save_id_map(idmap, self.id_map_path)
            return {"status": "linked", **idmap["clubs"][cid]}
        return {"status": "ambiguous" if cands else "not_found", "candidates": cands,
                "source": self.client.url("teams", params)}

    def link_player(self, player: dict, season: str, *, team_api_id: int | None = None,
                    league_api_id: int | None = None, accept: int | None = None) -> dict:
        idmap = load_id_map(self.id_map_path)
        pid = player["player_id"]
        if accept is not None:
            idmap["players"][pid] = {"api_id": int(accept), "confidence": "high", "how": "pinned manually (--accept)",
                                     "linked_on": self.today.isoformat()}
            save_id_map(idmap, self.id_map_path)
            return {"status": "linked", **idmap["players"][pid]}
        if not team_api_id and not league_api_id:
            raise ProviderError("api_football: player search needs a linked team or league id")
        parts = [p for p in norm(player["name"]).split() if len(p) >= 4]
        term = parts[-1] if parts else None
        if not term:
            return {"status": "not_found", "candidates": [], "reason": "search term must be >= 4 characters"}
        params = {"search": term, "season": season_to_api(season)}
        params["team" if team_api_id else "league"] = team_api_id or league_api_id
        resp = self.client.get_all("players", params)
        cands = [{"api_id": r["player"]["id"], "name": r["player"].get("name"),
                  "firstname": r["player"].get("firstname"), "lastname": r["player"].get("lastname"),
                  "birth_date": (r["player"].get("birth") or {}).get("date"),
                  "teams": sorted({(s.get("team") or {}).get("name") for s in r.get("statistics") or []} - {None})}
                 for r in resp]
        target = norm(player["name"])
        named = [c for c in cands if target in (norm(c["name"]), norm(f"{c['firstname']} {c['lastname']}"))
                 or set(target.split()) <= set(norm(f"{c['firstname']} {c['lastname']}").split())]
        dob = player.get("date_of_birth")
        strong = [c for c in named if dob and c["birth_date"] == dob]
        if len(strong) == 1 and len(named) == 1:
            idmap["players"][pid] = {"api_id": strong[0]["api_id"], "confidence": "high",
                                     "how": f"/players search {term!r} season {params['season']}: unique name + DOB match",
                                     "linked_on": self.today.isoformat()}
            save_id_map(idmap, self.id_map_path)
            return {"status": "linked", **idmap["players"][pid]}
        # name-only or multiple hits are never auto-accepted
        return {"status": "ambiguous" if cands else "not_found", "candidates": named or cands,
                "source": self.client.url("players", params)}

    # ---- DataProvider ------------------------------------------------------------------------
    def fetch_player_season_stats(self, player_ref: str, season: str, *, league_hint: str | None = None) -> dict:
        api_id, year = self._api_id("players", player_ref), season_to_api(season)
        params = {"id": api_id, "season": year}
        body = self.client.get("players", params)
        resp = body.get("response") or []
        source = self.client.url("players", params)
        if not resp:
            return {"fields": {}, "top_level": {}, "source": source, "as_of": self.today.isoformat(),
                    "evidence": [f"no statistics returned for season {season_label(year)}"]}
        agg = aggregate_statistics(resp[0].get("statistics") or [], league_hint)
        teams = agg.pop("_teams", [])
        agg.pop("duels_won_pct", None)  # not in our schema; kept out rather than renamed
        top = {}
        # current_club only when unambiguous: one team across all competitions in that season
        if len(teams) == 1:
            top["current_club"] = teams[0]
        evidence = [f"API-Football player {api_id}, season {season_label(year)}; competition rule: league "
                    f"group matching current_club_league else most minutes; same-league entries summed",
                    f"teams in season: {teams}"]
        return {"fields": agg, "top_level": top, "source": source, "as_of": self.today.isoformat(),
                "evidence": evidence}

    def fetch_squad(self, team_ref: str, season: str | None = None) -> list[dict]:
        """``/players/squads`` returns the CURRENT squad (no season param per docs)."""
        params = {"team": self._api_id("clubs", team_ref)}
        resp = self.client.get("players/squads", params).get("response") or []
        src = self.client.url("players/squads", params)
        return [{"api_id": p.get("id"), "name": p.get("name"), "age": p.get("age"), "shirt_no": p.get("number"),
                 "position": p.get("position"), "source": src, "as_of": self.today.isoformat()}
                for r in resp for p in r.get("players") or []]

    def fetch_transfers(self, team_ref: str, season: str) -> list[dict]:
        """``/transfers?team=`` (all-time list); filtered to 1 Jul YEAR - 30 Jun YEAR+1."""
        params = {"team": self._api_id("clubs", team_ref)}
        year = season_to_api(season)
        lo, hi = f"{year}-07-01", f"{year + 1}-06-30"
        src = self.client.url("transfers", params)
        out = []
        for r in self.client.get("transfers", params).get("response") or []:
            for t in r.get("transfers") or []:
                if t.get("date") and lo <= t["date"] <= hi:
                    teams = t.get("teams") or {}
                    out.append({"name": (r.get("player") or {}).get("name"), "date": t["date"], "type": t.get("type"),
                                "from": (teams.get("out") or {}).get("name"), "to": (teams.get("in") or {}).get("name"),
                                "source": src, "as_of": self.today.isoformat()})
        return out

    def fetch_injuries(self, player_ref: str, season: str) -> list[dict]:
        params = {"player": self._api_id("players", player_ref), "season": season_to_api(season)}
        src = self.client.url("injuries", params)
        return [{"type": (r.get("player") or {}).get("type"), "reason": (r.get("player") or {}).get("reason"),
                 "date": (r.get("fixture") or {}).get("date"), "source": src, "as_of": self.today.isoformat()}
                for r in self.client.get("injuries", params).get("response") or []]

    def status(self) -> dict:
        resp = self.client.get("status", use_cache=False).get("response") or {}
        if isinstance(resp, list):
            resp = resp[0] if resp else {}
        req = resp.get("requests") or {}
        return {"plan": (resp.get("subscription") or {}).get("plan"), "active": (resp.get("subscription") or {}).get("active"),
                "requests_today": req.get("current"), "limit_day": req.get("limit_day"),
                "remaining_today": (req["limit_day"] - req["current"]) if req.get("limit_day") is not None
                and req.get("current") is not None else None}


def _name_parts(name: str | None) -> tuple[str, str]:
    """(first initial, surname) from an accent-folded name; ('', '') if empty."""
    toks = norm(name).split()
    if not toks:
        return "", ""
    return (toks[0][0] if len(toks) > 1 else ""), toks[-1]


def squad_diff(dossier_squad: list[dict], api_squad: list[dict]) -> dict:
    """Compare dossier vs API current squad.

    Tiers: ``matched`` = identical accent-folded full name; ``strong`` = same surname + same first
    initial (handles 'E. Aydin' vs 'Eyüp Aydın'); ``weak`` = same surname only, and that surname is
    unique on both sides. Unmatched names are listed for review (never auto-applied).
    """
    ours = [p.get("name") for p in dossier_squad or [] if p.get("name")]
    theirs = [p.get("name") for p in api_squad or [] if p.get("name")]
    free_o, free_t = list(range(len(ours))), list(range(len(theirs)))
    matches: list[dict] = []

    def take(tier, key_fn, unique=False):
        idx_t: dict = {}
        for j in free_t:
            k = key_fn(theirs[j])
            if k:
                idx_t.setdefault(k, []).append(j)
        cnt_o: dict = {}
        for i in free_o:
            k = key_fn(ours[i])
            if k:
                cnt_o[k] = cnt_o.get(k, 0) + 1
        for i in list(free_o):
            k = key_fn(ours[i])
            cands = idx_t.get(k) or []
            if not cands or (unique and (len(cands) > 1 or cnt_o[k] > 1)):
                continue
            j = cands.pop(0)
            free_o.remove(i)
            free_t.remove(j)
            matches.append({"dossier": ours[i], "api": theirs[j], "tier": tier})

    take("matched", lambda n: norm(n))
    take("strong", lambda n: _name_parts(n) if _name_parts(n)[0] else None, unique=True)
    take("weak", lambda n: _name_parts(n)[1] or None, unique=True)
    return {"in_api_not_dossier": sorted(theirs[j] for j in free_t),
            "in_dossier_not_api": sorted(ours[i] for i in free_o),
            "matches": matches,
            "counts": {t: sum(m["tier"] == t for m in matches) for t in ("matched", "strong", "weak")}}
