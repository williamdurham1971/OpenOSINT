"""Follow a real match through API-Football, inside a fixed request budget.

One request per poll (``/fixtures?id=`` carries events, line-ups and statistics together), at least a
minute apart. Any API error ends the run at once: no retries, because repeated calls once got the
account suspended."""

from __future__ import annotations

import logging
import threading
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
HOLD_S = 300  # a block missing from an answer is filled from an earlier one of at most this age
KEEP, KEEP_KNOCKOUT = 4, 16  # requests held back for half-time and the end; a knock-out match may last much longer
EXTRAS = 5  # requests for season goals and player history
DEFAULT_BUDGET = 80
PAST_MATCHES = 5
LEAGUE_AVG = 1.3  # goals per team and match, the reference used in the fit
NO_STRENGTH = "Takım gücü hesaba katılmadı: veri paketi bunu kapsamıyor."
NO_HISTORY = "Oyuncu geçmişi hesaba katılmadı: veri paketi bunu kapsamıyor."
NEITHER = "Takım gücü ve oyuncu geçmişi hesaba katılmadı: veri paketi bunları kapsamıyor."
log = logging.getLogger(__name__)
OVER = {"FT", "AET", "PEN", "PST", "CANC", "ABD", "AWD", "WO"}


class BudgetSpent(ProviderError):
    pass


class NoSuchFixture(ProviderError):
    """The feed does not know this id. Nothing is wrong with the account."""


class LiveWatch:
    def __init__(self, client: Optional[APIFootballClient] = None, *, budget: int = DEFAULT_BUDGET,
                 clubs: Optional[dict[str, Any]] = None, clock: Callable[[], float] = time.time):
        self.client = client or APIFootballClient()
        self.budget, self.spent = budget, 0
        self.clubs = clubs or {}
        self._resolver = ClubResolver((c.club_id, (c.name, c.short_name)) for c in self.clubs.values())
        self._clock = clock
        self._state: dict[Any, dict[str, Any]] = {}
        self._list: Optional[tuple[float, list[dict[str, Any]]]] = None
        self._day: Any = None
        self._lock = threading.Lock()  # the server answers pages in parallel; the feed must see one request at a time

    def _left(self) -> int:
        """Requests we may still send today: never more than our own budget, nor than the account has left."""
        day = datetime.fromtimestamp(self._clock(), timezone.utc).date()
        if day != self._day:  # the daily allowance has started again
            if self._day is not None:
                self.spent, self.client.daily_remaining = 0, None
            self._day = day
        left, account = self.budget - self.spent, self.client.daily_remaining
        return max(0, left if account is None else min(left, account - getattr(self.client, "daily_reserve", 0)))

    def _get(self, endpoint: str, params: dict[str, Any]) -> Any:
        if not self._left():
            raise BudgetSpent(f"request budget of the day spent ({self.spent} of {self.budget})")
        self.spent += 1
        return self.client.get(endpoint, params, use_cache=False).get("response")

    def fixtures(self) -> list[dict[str, Any]]:
        """Matches in play now (one request, at most one a minute)."""
        with self._lock:
            if self._list is None or self._clock() - self._list[0] >= MIN_POLL_S:
                rows = self._get("fixtures", {"live": "all"}) or []
                self._list = (self._clock(), [
                    {"fixture": f["fixture"]["id"], "league": f["league"]["name"], "country": f["league"].get("country"),
                     "minute": f["fixture"]["status"].get("elapsed"), "home": f["teams"]["home"]["name"],
                     "away": f["teams"]["away"]["name"], "score": [f["goals"]["home"], f["goals"]["away"]]} for f in rows])
            return self._list[1]

    def _optional(self, endpoint: str, params: dict[str, Any]) -> tuple[Any, Optional[str]]:
        """Extra data we can do without: a plan limit is reported, every other error still stops the run."""
        try:
            return self._get(endpoint, params), None
        except APIError as exc:
            if isinstance(exc.errors, dict) and "plan" in exc.errors:
                log.warning("%s: %s", endpoint, exc.errors["plan"])
                return None, str(exc.errors["plan"])
            raise

    def _past_starts(self, item: dict[str, Any]) -> tuple[dict[Any, tuple[int, int, int]], Optional[str]]:
        """player id -> (recent starts, taken off in how many, came on in how many), from each team's last
        matches (three requests)."""
        ids: list[int] = []
        for side in ("home", "away"):
            rows, note = self._optional("fixtures", {"team": item["teams"][side]["id"], "last": PAST_MATCHES + 1})
            if note:
                return {}, NO_HISTORY
            done = [f["fixture"]["id"] for f in rows or [] if f["fixture"]["status"].get("short") in ("FT", "AET", "PEN")]
            ids += [i for i in done if i != item["fixture"]["id"]][:PAST_MATCHES]
        if not ids:
            return {}, "Oyuncu geçmişi hesaba katılmadı: önceki maç bulunamadı."
        rows, note = self._optional("fixtures", {"ids": "-".join(str(i) for i in dict.fromkeys(ids))})
        if note:
            return {}, NO_HISTORY
        out: dict[Any, list[int]] = {}
        for f in rows or []:
            m = parse_fixture(f)
            for p in (*m.home.players.values(), *m.away.players.values()):
                h = out.setdefault(p.id, [0, 0, 0])
                if p.starter:
                    h[0] += 1
                    h[1] += p.left is not None  # the feed does not say whether it was an injury
                else:
                    h[2] += p.entered is not None
        return {k: (a, b, c) for k, (a, b, c) in out.items()}, None

    def _strengths(self, item: dict[str, Any]) -> tuple[Optional[dict[str, tuple[float, float]]], Optional[str]]:
        """Season goals of both teams (two requests, once per match)."""
        out, lg = {}, item.get("league") or {}
        for side in ("home", "away"):
            r, note = self._optional("teams/statistics", {"league": lg.get("id"), "season": lg.get("season"),
                                                          "team": item["teams"][side]["id"]})
            if note:
                return None, NO_STRENGTH
            r = r or {}
            try:
                n = r["fixtures"]["played"]["total"]
                gf, ga = r["goals"]["for"]["total"]["total"], r["goals"]["against"]["total"]["total"]
            except (KeyError, TypeError):
                return None, "Takım gücü hesaba katılmadı: sezon istatistiği boş."
            out[side] = strength(gf or 0, ga or 0, n or 0, LEAGUE_AVG)
        return out, None

    def poll(self, fixture: int) -> dict[str, Any]:
        """Newest report. Asks the API at most once a minute per match, however often it is called. The first
        answer comes after one request; season goals and player history follow with the second call."""
        with self._lock:
            return self._poll(fixture)

    def _poll(self, fixture: int) -> dict[str, Any]:
        st = self._state.setdefault(fixture, {"at": 0.0, "history": [], "track": [], "coach": Advisor(), "strengths": None, "past": {},
                                              "note": None, "report": None, "pending": True, "blocks": {}, "moved": None, "since": None})
        rep = st["report"]
        if rep and st["pending"] and rep["status"] not in OVER:
            return self._extras(st)
        if rep and (self._clock() - st["at"] < MIN_POLL_S or rep["status"] in OVER or not self._left()):
            return self._view(st)
        items = self._get("fixtures", {"id": fixture}) or []
        if not items:
            if rep:  # one empty answer about a match we already follow
                st["at"] = self._clock()
                return self._view(st)
            self._state.pop(fixture, None)
            raise NoSuchFixture(f"api_football: fixture {fixture} not found")
        return self._take(st, self._whole(st, items[0]), self._clock())

    def _whole(self, st: dict[str, Any], item: dict[str, Any]) -> dict[str, Any]:
        """The feed sometimes leaves a block out of one answer: take it from the last one that had it."""
        for key, hold in (("lineups", None), ("events", HOLD_S), ("statistics", HOLD_S), ("players", HOLD_S)):
            old = st["blocks"].get(key)
            if item.get(key):
                st["blocks"][key] = (self._clock(), item[key])
            elif old and (hold is None or self._clock() - old[0] <= hold):
                item = {**item, key: old[1]}
        return item

    def _extras(self, st: dict[str, Any]) -> dict[str, Any]:
        """Season goals and player history, once per match. The client leaves seven seconds between requests, so
        they come after the first answer; the report then starts again with them."""
        st["pending"] = False
        if self._left() < 2 * EXTRAS:
            st["note"] = "Takım gücü ve oyuncu geçmişi hesaba katılmadı: bugünkü istek hakkı az kaldı."
            return self._view(st)
        st["strengths"], a = self._strengths(st["item"])
        st["past"], b = self._past_starts(st["item"])
        st["note"] = NEITHER if (a, b) == (NO_STRENGTH, NO_HISTORY) else " ".join(x for x in (a, b) if x) or None
        st.update(history=[], track=[], coach=Advisor())
        return self._take(st, st["item"], st["at"])

    def _take(self, st: dict[str, Any], item: dict[str, Any], at: float) -> dict[str, Any]:
        """One answer of the feed -> the stored report."""
        m = parse_fixture(item)
        for t in (m.home, m.away):
            add_dossier(t, self.clubs.get(self._resolver.resolve(t.name) or ""))
            for p in t.players.values():
                starts, taken, p.came_on = st["past"].get(p.id, (0, 0, 0))
                p.past = (starts, taken)
        if m.period:
            remember(m, st["history"])
        rep = report(m, strengths=st["strengths"], history=st["history"])
        rep.update(st["coach"].update(m, rep))
        clock, status = (m.status, m.minute, m.extra), m.status
        if st["moved"] is None or st["moved"][0] != clock:
            st["moved"] = (clock, at)
        if st["since"] is None or st["since"][0] != status:
            st["since"] = (status, at, st["since"] is not None)  # do we know when it began?
        st.update(at=at, report=rep, match=m, item=item)
        if rep["forecast"]:
            st["track"].append(rep)
        return self._view(st)

    def _view(self, st: dict[str, Any]) -> dict[str, Any]:
        rep, left, note = st["report"], self._left(), st["note"]
        if not left and rep["status"] not in OVER:
            note = " ".join(x for x in ("Bugünkü istek hakkı bitti, veri artık yenilenmiyor.", note) if x)
        # the clock of a running match should move at every poll; at 45 and 90 many feeds let it stand
        still = self._clock() - st["moved"][1] if rep["status"] in ("1H", "2H") and rep["minute"] not in (45, 90) else 0
        return {**rep, "age_s": round(self._clock() - st["at"]), "note": note, "pending": st["pending"] and rep["status"] not in OVER,
                "still_min": round(still / 60) if still >= HOLD_S else None,
                "requests": {"spent": self.spent, "budget": self.budget, "day_left": self.client.daily_remaining},
                "next_s": self.wait_s(st["match"], st)}

    def track(self, fixture: int) -> list[dict[str, Any]]:
        return self._state.get(fixture, {}).get("track", [])

    def wait_s(self, m: MatchNow, st: Optional[dict[str, Any]] = None) -> Optional[float]:
        """Seconds to the next poll so that today's budget lasts to the end of the match; None = stop."""
        if m.status in OVER or not self._left():
            return None
        if st and st["pending"]:
            return 1.0
        if m.status == "HT":  # the break lasts about 15 minutes; if we came in the middle of it, look more often
            _, at, known = (st and st["since"]) or (None, self._clock(), True)
            return 75.0 if self._clock() - at >= 600 else 300.0 if known else 120.0
        if m.status in ("NS", "TBD"):
            try:
                to_go = datetime.fromisoformat(str(m.kickoff)).timestamp() - self._clock()
            except ValueError:
                to_go = 600.0
            return min(max(to_go, 60.0), 1800.0)
        if m.status in ("SUSP", "INT"):
            return 300.0
        if m.period is None:  # extra time and shoot-out
            return max(120.0, max(5.0, 135 - m.clock) * 60 / max(1, self._left() - 1))
        played = m.clock if m.period == 1 else m.clock + 5
        left = self._left()
        left = max(1, left - min(KEEP_KNOCKOUT if m.knockout else KEEP, left // 2))
        return max(float(MIN_POLL_S), max(5.0, 105 - played) * 60 / left)

    def run(self, fixture: int, sink: Callable[[dict[str, Any]], None], sleep: Callable[[float], None] = time.sleep) -> str:
        """Poll until full time or until the budget is spent. API errors propagate (no retry)."""
        while True:
            try:
                sink(self.poll(fixture))
            except BudgetSpent as exc:
                return str(exc)
            st = self._state[fixture]
            wait = self.wait_s(st["match"], st)
            if wait is None:
                return "match over" if st["report"]["status"] in OVER else "request budget of the day spent"
            sleep(wait)
