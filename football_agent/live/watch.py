"""Follow a real match through API-Football, inside a fixed request budget.

One request per poll (``/fixtures?id=`` carries events, line-ups and statistics together), at least a
minute apart. Any API error ends the run at once: no retries, because repeated calls once got the
account suspended."""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from ..providers.api_football import APIError, APIFootballClient
from ..providers.base import ProviderError
from ..quality._names import ClubResolver
from .advise import Advisor
from .goals import strength
from .now import MatchNow, add_dossier, parse_fixture, remember, report

MIN_POLL_S = 60
DEFAULT_BUDGET = 80
PAST_MATCHES = 5
LEAGUE_AVG = 1.3  # goals per team and match, the reference used in the fit
OVER = {"FT", "AET", "PEN", "PST", "CANC", "ABD", "AWD", "WO"}


class BudgetSpent(ProviderError):
    pass


class LiveWatch:
    def __init__(self, client: Optional[APIFootballClient] = None, *, budget: int = DEFAULT_BUDGET,
                 clubs: Optional[dict[str, Any]] = None, clock: Callable[[], float] = time.time):
        self.client = client or APIFootballClient()
        self.budget, self.spent = budget, 0
        self.clubs = clubs or {}
        self._resolver = ClubResolver((c.club_id, (c.name, c.short_name)) for c in self.clubs.values())
        self._clock = clock
        self._state: dict[Any, dict[str, Any]] = {}

    def _get(self, endpoint: str, params: dict[str, Any]) -> Any:
        if self.spent >= self.budget:
            raise BudgetSpent(f"request budget spent ({self.budget})")
        self.spent += 1
        return self.client.get(endpoint, params, use_cache=False).get("response")

    def fixtures(self) -> list[dict[str, Any]]:
        """Matches in play now (one request)."""
        return [{"fixture": f["fixture"]["id"], "league": f["league"]["name"], "country": f["league"].get("country"),
                 "minute": f["fixture"]["status"].get("elapsed"), "home": f["teams"]["home"]["name"],
                 "away": f["teams"]["away"]["name"], "score": [f["goals"]["home"], f["goals"]["away"]]}
                for f in self._get("fixtures", {"live": "all"}) or []]

    def _optional(self, endpoint: str, params: dict[str, Any]) -> tuple[Any, Optional[str]]:
        """Extra data we can do without: a plan limit is reported, every other error still stops the run."""
        try:
            return self._get(endpoint, params), None
        except APIError as exc:
            if isinstance(exc.errors, dict) and "plan" in exc.errors:
                return None, str(exc.errors["plan"])
            raise

    def _past_starts(self, item: dict[str, Any]) -> tuple[dict[Any, tuple[int, int]], Optional[str]]:
        """player id -> (recent starts, taken off in how many), from each team's last matches (three requests)."""
        ids: list[int] = []
        for side in ("home", "away"):
            rows, note = self._optional("fixtures", {"team": item["teams"][side]["id"], "last": PAST_MATCHES + 1})
            if note:
                return {}, f"oyuncu geçmişi yok: {note}"
            done = [f["fixture"]["id"] for f in rows or [] if f["fixture"]["status"].get("short") in ("FT", "AET", "PEN")]
            ids += [i for i in done if i != item["fixture"]["id"]][:PAST_MATCHES]
        if not ids:
            return {}, "oyuncu geçmişi yok: önceki maç bulunamadı"
        rows, note = self._optional("fixtures", {"ids": "-".join(str(i) for i in dict.fromkeys(ids))})
        if note:
            return {}, f"oyuncu geçmişi yok: {note}"
        out: dict[Any, list[int]] = {}
        for f in rows or []:
            m = parse_fixture(f)
            for p in (*m.home.players.values(), *m.away.players.values()):
                if p.starter:
                    h = out.setdefault(p.id, [0, 0])
                    h[0] += 1
                    h[1] += p.left is not None  # the feed does not say whether it was an injury
        return {k: (a, b) for k, (a, b) in out.items()}, None

    def _strengths(self, item: dict[str, Any]) -> tuple[Optional[dict[str, tuple[float, float]]], Optional[str]]:
        """Season goals of both teams (two requests, once per match)."""
        out, lg = {}, item.get("league") or {}
        for side in ("home", "away"):
            r, note = self._optional("teams/statistics", {"league": lg.get("id"), "season": lg.get("season"),
                                                          "team": item["teams"][side]["id"]})
            if note:
                return None, f"takım gücü yok: {note}"
            r = r or {}
            try:
                n = r["fixtures"]["played"]["total"]
                gf, ga = r["goals"]["for"]["total"]["total"], r["goals"]["against"]["total"]["total"]
            except (KeyError, TypeError):
                return None, "takım gücü yok: sezon istatistiği boş"
            out[side] = strength(gf or 0, ga or 0, n or 0, LEAGUE_AVG)
        return out, None

    def poll(self, fixture: int) -> dict[str, Any]:
        """Newest report. Asks the API at most once a minute per match, however often it is called."""
        st = self._state.setdefault(fixture, {"at": 0.0, "history": [], "track": [], "coach": Advisor(), "strengths": None, "past": {}, "note": None, "report": None})
        if st["report"] and (self._clock() - st["at"] < MIN_POLL_S or st["report"]["status"] in OVER):
            return self._view(st)
        items = self._get("fixtures", {"id": fixture}) or []
        if not items:
            raise ProviderError(f"api_football: fixture {fixture} not found")
        item = items[0]
        m = parse_fixture(item)
        for t in (m.home, m.away):
            add_dossier(t, self.clubs.get(self._resolver.resolve(t.name) or ""))
        if st["report"] is None and m.status not in OVER:
            st["strengths"], a = self._strengths(item)
            st["past"], b = self._past_starts(item)
            st["note"] = ". ".join(x for x in (a, b) if x) or None
        for t in (m.home, m.away):
            for p in t.players.values():
                p.past = st["past"].get(p.id, (0, 0))
        if m.period:
            remember(m, st["history"])
        rep = report(m, strengths=st["strengths"], history=st["history"])
        rep["advice"] = st["coach"].step(m, rep)
        st.update(at=self._clock(), report=rep, match=m)
        if rep["forecast"]:
            st["track"].append(rep)
        return self._view(st)

    def _view(self, st: dict[str, Any]) -> dict[str, Any]:
        return {**st["report"], "age_s": round(self._clock() - st["at"]), "note": st["note"],
                "requests": {"spent": self.spent, "budget": self.budget, "day_left": self.client.daily_remaining}}

    def track(self, fixture: int) -> list[dict[str, Any]]:
        return self._state.get(fixture, {}).get("track", [])

    def wait_s(self, m: MatchNow) -> Optional[float]:
        """Seconds to the next poll so that the budget lasts to full time; None = stop."""
        if m.status in OVER:
            return None
        if m.status == "HT":
            return 300
        if m.period is None and m.status in ("NS", "TBD"):
            try:
                to_go = datetime.fromisoformat(str(m.kickoff)).timestamp() - datetime.now(timezone.utc).timestamp()
            except ValueError:
                to_go = 600.0
            return min(max(to_go, 60.0), 1800.0)
        played = m.clock if m.period == 1 else m.clock + 5
        left = max(1, self.budget - self.spent - 4)  # keep a few for half-time and the final whistle
        return max(float(MIN_POLL_S), max(5.0, 105 - played) * 60 / left)

    def run(self, fixture: int, sink: Callable[[dict[str, Any]], None], sleep: Callable[[float], None] = time.sleep) -> str:
        """Poll until full time or until the budget is spent. API errors propagate (no retry)."""
        while True:
            try:
                sink(self.poll(fixture))
            except BudgetSpent as exc:
                return str(exc)
            wait = self.wait_s(self._state[fixture]["match"])
            if wait is None:
                return "match over"
            sleep(wait)
