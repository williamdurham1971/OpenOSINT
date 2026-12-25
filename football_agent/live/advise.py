"""Advice on the touchline, built from the live report: one line for this moment, and a log of what was said.

``Advisor.update`` returns both for every report:
``now``    = the answer to "what should I do at this minute?". It is never empty before full time.
``advice`` = new entries of the log: the exchange in ``now`` whenever it is a new one, a second name while the
first one stands, and ideas about the match. Each entry keeps the score it was given under.

Substitutions come from what coaches usually do in the same situation plus the best fitting player on the
bench. Nothing here has been shown to win matches: no open data allows that test. ``reports/advice_check.json``
says how often real coaches did the same."""

from __future__ import annotations

import math
from typing import Any, Optional

from .facts import load_facts
from .goals import load_model
from .now import MAX_SUBS, MAX_WINDOWS, MatchNow, TeamNow, share_out

MIN_P = 0.25  # a coach takes off such a player within 15 minutes at least this often
MIN_P_BEHIND = 0.18  # the same when chasing the game from 60 minutes on
STRONG = 0.37  # from about two coaches in five on we say "off"; below that he is only the first candidate
HOLD = 0.05  # another name takes over only when it is this much more likely
KEEP = 0.07  # a name on screen stays until it falls this far below the limit
GAP_SECOND, GAP_IDEA = 8, 20
IDEA_SHOWN = 10  # minutes an idea stays valid
JUST_NOW = 2  # minutes after a change that may still belong to the same stoppage


def how_often(p: float) -> str:
    """A chance in words a coach uses: "3 hocadan 1’i"."""
    for limit, text in ((0.22, "5 hocadan 1’i"), (0.29, "4 hocadan 1’i"), (0.37, "3 hocadan 1’i"), (0.45, "5 hocadan 2’si"),
                        (0.55, "hocaların yarısı")):
        if p < limit:
            return text
    return "hocaların yarısından fazlası"  # the test says no more: at 65% on average 53% happened


def part(n: int) -> str:
    """"65’i", "3’ü", "6’sı": so many of them."""
    if n % 10:
        s = ("", "i", "si", "ü", "ü", "i", "sı", "si", "i", "u")[n % 10]
    elif n % 100:
        s = ("", "u", "si", "u", "ı", "si", "ı", "i", "i", "ı")[n % 100 // 10]
    else:
        s = "ü" if n % 1000 else "i" if n else "ı"
    return f"{n}’{s}"


def _in_part(n: int) -> str:
    """"2’sinde": in so many of them."""
    s = part(n)
    return s + ("nda" if s[-1] in "ıu" else "nde")


def either(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " ya da " + names[-1]


def _usually_stays(o: dict[str, Any]) -> bool:
    """Started at least three times and was taken off in fewer than half of them."""
    starts, taken = o["past"]
    return starts >= 3 and taken * 2 < starts


class Advisor:
    """Keeps what was already said, so an item appears once, at the minute it became true."""

    def __init__(self) -> None:
        self.said: dict[str, list[dict[str, Any]]] = {"home": [], "away": []}
        self.held: dict[str, tuple[Any, int, float]] = {}  # name on screen, goal difference, since when
        self.held_in: dict[tuple[str, Any], Any] = {}

    def update(self, m: MatchNow, rep: dict[str, Any]) -> dict[str, Any]:
        """New log entries and the line for this moment, for both teams."""
        new: dict[str, list[dict[str, Any]]] = {"home": [], "away": []}
        if m.period is None or not rep["forecast"]:
            return {"advice": new, "now": None}
        now = {}
        for side, other in (("home", "away"), ("away", "home")):
            idea = self._idea(m, rep, side, other)
            if idea:
                new[side].append(self._say(m, rep, side, idea))
            now[side] = self._now(m, rep, side, other)
            sub = self._exchange(m, rep, side, now[side])
            if sub:
                new[side].append(self._say(m, rep, side, sub))
        return {"advice": new, "now": now}

    def _say(self, m: MatchNow, rep: dict[str, Any], side: str, item: dict[str, Any]) -> dict[str, Any]:
        item = {**item, "minute": m.minute, "extra": m.extra, "half": m.status, "at": self._at(m),
                "score": [rep["home"]["goals"], rep["away"]["goals"]]}
        self.said[side].append(item)
        return item

    @staticmethod
    def _at(m: MatchNow) -> float:
        return m.clock + (100 if m.period == 2 else 0)

    def _since(self, side: str, m: MatchNow, kind: str) -> float:
        times = [i["at"] for i in self.said[side] if i["kind"] == kind]
        return self._at(m) - max(times) if times else math.inf

    # -------------------------------------------------------------- who goes off, who comes on
    @staticmethod
    def _limit(m: MatchNow, d: int) -> float:
        return MIN_P_BEHIND if d < 0 and m.status == "2H" and m.clock >= 60 else MIN_P

    def _picks(self, m: MatchNow, rep: dict[str, Any], side: str, d: int) -> list[dict[str, Any]]:
        """Candidates in order. The name on screen stays while the score is the same, he is still a fair
        candidate and nobody else is clearly more likely: a coach cannot use a line that changes every minute."""
        limit = self._limit(m, d)
        able = [dict(o) for o in rep[side]["off"] if o["fits"] and not _usually_stays(o)]
        picks, keep = [o for o in able if o["p"] >= limit], self.held.get(side)
        if keep and keep[1] == d:
            old = next((o for o in able if o["id"] == keep[0] and o["p"] >= limit - KEEP), None)
            if old and (not picks or picks[0]["p"] < old["p"] + HOLD):
                picks = [old] + [o for o in picks if o is not old]
        if picks:
            since = keep[2] if keep and keep[0] == picks[0]["id"] else self._at(m)
            self.held[side] = (picks[0]["id"], d, since)
        share_out(picks)  # again, because the name we hold on to chooses first
        return [self._steady(side, o) for o in picks if o["in"]]

    def _steady(self, side: str, o: dict[str, Any]) -> dict[str, Any]:
        """Among equally good replacements keep naming the one named before."""
        key, on = (side, o["id"]), o["in"]
        was = next((c for c in on if c["id"] == self.held_in.get(key) and c["tied"]), None)
        if was:
            on = [was] + [c for c in on if c is not was]
        self.held_in[key] = on[0]["id"]
        return {**o, "in": on}

    @staticmethod
    def _named(o: dict[str, Any]) -> list[str]:
        """At most two names: everybody who fits equally well counts as named."""
        return [c["name"] for c in o["in"] if c["tied"]][:2]

    def _title(self, m: MatchNow, o: dict[str, Any], rank: str = "ilk") -> str:
        on, ht = either(self._named(o)), m.status == "HT"
        if o["p"] >= STRONG:
            return f"{'Devrede ' if ht else ''}{o['name']} çıksın, {on} girsin"
        return f"{'Devrede ' + rank if ht else {'ilk': 'İlk', 'ikinci': 'İkinci'}[rank]} aday {o['name']}, yerine {on}"

    def _reasons(self, m: MatchNow, o: dict[str, Any], scorer: Any = None) -> list[str]:
        why, on = [], [c for c in o["in"] if c["tied"]][:2]
        if all(c["line"] != o["line"] for c in on) and len({c["line"] for c in on}) == 1:
            ahead = "DMF".index(on[0]["line"]) > "DMF".index(o["line"])
            where = {"D": "savunmada", "M": "orta sahada", "F": "hücumda"}[on[0]["line"]]
            why.append(f"{either([c['name'] for c in on])} daha {'ileride' if ahead else 'geride'} oynar: {where} bir kişi artar.")
        if scorer is not None and scorer == o["id"]:
            why.append("Golü o attı, öneri bunu hesaba katmaz.")
        if o["yellow"]:
            why.append(f"{o['name']} sarı kartlı" + (f" ve {o['fouls']:.0f} faul yaptı." if (o["fouls"] or 0) >= 2 else "."))
        starts, taken = o["past"]
        if starts >= 2 and taken * 2 >= starts:
            why.append(f"İlk 11’de başladığı son {starts} maçın {'tamamında' if taken == starts else _in_part(taken)} 90 dakika dolmadan çıktı.")
        why.append(f"Bu durumda {how_often(o['p'])} böyle bir oyuncuyu {self._window(m)} oyundan alıyor.")
        return why

    @staticmethod
    def _window(m: MatchNow) -> str:
        return "15 dakika içinde" if m.clock < 80 else "maç bitmeden"

    def _exchange(self, m: MatchNow, rep: dict[str, Any], side: str, line: dict[str, Any]) -> Optional[dict[str, Any]]:
        """The log entry for this minute: the exchange on screen if it is new, else now and then the second name."""
        told = [i for i in self.said[side] if i["kind"] == "sub"]
        for key in ("_first", "_second"):
            o = line.pop(key, None)
            if o is None:
                continue
            if key == "_first" and any((i["out_id"], i["in_id"]) == (o["id"], o["in"][0]["id"]) for i in told):
                continue
            if key == "_second":
                waiting = sum(self._still_on(m, side, i) for i in {i["out_id"] for i in told})
                if self._since(side, m, "sub") < GAP_SECOND or o["id"] in {i["out_id"] for i in told} or waiting >= rep[side]["subs_left"]:
                    continue
            line.pop("_second", None)
            named = self._named(o)
            return {"kind": "sub", "title": self._title(m, o, "ilk" if key == "_first" else "ikinci"), "out": o["name"], "out_id": o["id"], "in": o["in"][0]["name"],
                    "in_id": o["in"][0]["id"], "named": named, "or": [c["name"] for c in o["in"] if c["name"] not in named],
                    "first": key == "_first", "why": " ".join(self._reasons(m, o))}
        return None

    @staticmethod
    def _still_on(m: MatchNow, side: str, pid: Any) -> bool:
        p = getattr(m, side).players.get(pid)
        return bool(p and p.on)

    # -------------------------------------------------------------- ideas with a tested number behind them
    @staticmethod
    def _keeper(team: TeamNow, left: int) -> Optional[tuple[str, str]]:
        """The goalkeeper is gone and nobody replaced him."""
        gone = any(p.line == "G" and not p.on and (p.red or p.left is not None) for p in team.players.values())
        if not gone or any(p.line == "G" for p in team.on_pitch()):
            return None
        spare = next((p for p in team.bench() if p.line == "G"), None)
        if left and spare:
            return f"Kalede kimse yok, {spare.name} girsin", "Kaleci oyun dışında kaldı. Bir saha oyuncusu çıkıp yerini yedek kaleciye bırakmalı."
        return "Kaleye bir saha oyuncusu geçmeli", "Kaleci oyun dışında kaldı ve yedek kaleciyi sokma imkânı yok."

    def _idea(self, m: MatchNow, rep: dict[str, Any], side: str, other: str) -> Optional[dict[str, Any]]:
        t, o, team, rival = rep[side], rep[other], getattr(m, side), getattr(m, other)
        d, left = t["goals"] - o["goals"], t["subs_left"]
        keys = {i["key"] for i in self.said[side] if i["kind"] == "idea"}
        co = load_model()["variants"]["shots"]["coef"]

        def idea(key: str, title: str, why: str) -> dict[str, Any]:
            return {"kind": "idea", "key": key, "title": title, "why": why}

        def last_off(x: TeamNow) -> Optional[str]:
            pid = next((e.get("pid") for e in reversed(m.events) if e["type"] == "red" and e["team"] == x.name and not e.get("bench")), None)
            return x.players[pid].line if pid in x.players else None

        keeper = self._keeper(team, left)
        if keeper:
            return idea("keeper", *keeper) if "keeper" not in keys else None
        less, more = round((1 - math.exp(co["red_own"])) * 100), round((math.exp(co["red_opp"]) - 1) * 100)
        if t["red"] > o["red"] and "red" not in keys and d >= 0 and left and last_off(team) in ("D", "M"):
            return idea("red", "Bir hücumcu çıksın, savunma ağırlıklı bir oyuncu girsin",
                        f"Takım bir kişi eksik. Geçmiş maçlarda eksik kalan takım yaklaşık %{less} daha az, rakibi %{more} daha çok gol attı.")
        if o["red"] > t["red"] and "opp_red" not in keys and d <= 0 and rival.red:
            return idea("opp_red", "Rakip bir kişi eksik, tempo artsın",
                        f"Geçmiş maçlarda rakibi eksik kalan takım yaklaşık %{more} daha çok gol attı.")
        ms, os_ = t["stats"].get("shots"), o["stats"].get("shots")
        if ms is None or os_ is None or not left:
            return None
        if m.status == "HT":
            if os_ - ms >= 4 and "ht" not in keys:
                seen = load_facts()["half_time_shots"]
                return idea("ht", "Orta saha güçlensin",
                            f"{self._shots(rep)} Geçmiş maçlarda devreye en az 4 şut önde giren takım ikinci yarıda %{round(seen['ahead_4'][1] * 100)} "
                            f"oranında gol attı. Şutlar dengeliyse bu oran %{round(seen['level'][1] * 100)}.")
            return None
        mine, theirs = t["last15"], o["last15"]
        if m.period == 2 and mine and theirs and self._since(side, m, "idea") >= GAP_IDEA \
                and theirs["shots"] >= 4 and theirs["shots"] >= 2 * max(1, mine["shots"]):
            return idea("press", "Rakip baskı kuruyor, orta sahaya taze oyuncu girsin",
                        f"Son 15 dakikada rakip {theirs['shots']:.0f}, bu takım {mine['shots']:.0f} şut çekti.")
        return None

    @staticmethod
    def _shots(rep: dict[str, Any]) -> str:
        """In the order of the scoreboard, like the score beside it."""
        h, a = (rep[s]["stats"].get("shots") for s in ("home", "away"))
        return f"Şutlar {h:.0f}–{a:.0f}." if h is not None and a is not None else ""

    # -------------------------------------------------------------- one line for this moment
    def _now(self, m: MatchNow, rep: dict[str, Any], side: str, other: str) -> dict[str, Any]:
        t, team = rep[side], getattr(m, side)
        d, left, ht = t["goals"] - rep[other]["goals"], t["subs_left"], m.status == "HT"
        goal = next((e for e in reversed(m.events) if e["type"] == "goal"), None)
        if goal and (ht or goal["half"] != m.period or not 0 <= m.clock - goal["at"] <= 3):
            goal = None
        fresh = f"Skor {rep['home']['goals']}–{rep['away']['goals']} oldu. " if goal else ""

        def line(kind: str, title: str, why: str, **more: Any) -> dict[str, Any]:
            return {"kind": kind, "title": title, "why": (fresh + why).strip(), **more}

        idea = next((i for i in reversed(self.said[side]) if i["kind"] == "idea" and self._at(m) - i["at"] <= IDEA_SHOWN), None)
        keeper = self._keeper(team, left)
        if keeper:
            return line("idea", *keeper)
        if m.period == 1:
            if idea:
                return line("idea", idea["title"], idea["why"])
            n, share = load_facts()["first_half_changes"]
            return line("wait", "Değişiklik için erken", " ".join(x for x in (self._shots(rep), (
                f"Geçmiş maçlardaki {n:,} değişikliğin yalnızca %{part(round(share * 100))} ilk yarıda yapıldı.").replace(",", ".")) if x))
        if not team.players:
            return line("idea", idea["title"], idea["why"]) if idea else line("none", "İsim öneremiyoruz", "Yayında kadro bilgisi yok.")
        if left == 0:
            return line("done", *self._no_change_left(m, team, t["subs_used"]))
        picks = self._picks(m, rep, side, d)
        free = " Devre arasında yapılan değişiklik 3 seferden sayılmaz."
        if picks:
            first, second = picks[0], picks[1] if len(picks) > 1 and left >= 2 else None
            why = self._reasons(m, first, goal and goal.get("pid"))
            stood = int((self._at(m) - self.held[side][2]) // 5 * 5)
            if stood >= 15:
                why.insert(0, f"{stood} dakikadır ilk aday.")
            if not ht and MAX_WINDOWS - t["windows_used"] == 1 and left >= 2 and m.clock >= 60 and not (m.knockout and d == 0 and m.clock >= 80):
                why.insert(0, f"Tek sefer kaldı: kalan {left} değişiklik ancak birlikte yapılabilir.")
            also = {"title": f"{second['name']}, yerine {either(self._named(second))}", "out_id": second["id"]} if second else None
            return line("sub", self._title(m, first), " ".join(why) + (free if ht else ""), out_id=first["id"], in_id=first["in"][0]["id"],
                        second=also, _first=first, _second=second)
        if idea:
            return line("idea", idea["title"], idea["why"])
        if not ht and m.clock >= 90:
            n, k = load_facts()["added_time_changes"]
            return line("wait", "Kalan süre kısa", f"{left} değişiklik hakkı duruyor. Geçmiş maçlarda bu anda hakkı kalan {n} takımın "
                        f"{part(k)} uzatma dakikalarında değişiklik yaptı.")
        near = next((o for o in t["off"] if not _usually_stays(o)), None)
        if near and not near["fits"] and near["p"] >= self._limit(m, d):
            return line("wait", "Yedekte uygun isim yok", f"Çıkması en olası oyuncu {near['name']}, ama yedeklerde yerine uygun biri görünmüyor.")
        why = f"En yakın aday {near['name']}: {how_often(near['p'])} böyle bir oyuncuyu {self._window(m)} oyundan alıyor." \
            if near and near["p"] >= 0.15 else "Bu dakikada ve bu skorda benzer oyuncular nadiren oyundan alınıyor."
        if ht and d < 0:
            n, k = load_facts()["half_time_changes"]["behind"]
            why += f" Yine de devreye geride giren {n} takımın {part(k)} devrede değişiklik yaptı."
        return line("wait", ("Devrede" if ht else "Şu an") + " öne çıkan bir değişiklik yok", why + (free if ht else ""))

    @staticmethod
    def _no_change_left(m: MatchNow, team: TeamNow, used: int) -> tuple[str, str]:
        unused = MAX_SUBS - used
        if unused <= 0:
            return "Değişiklik hakkı bitti", f"{used} değişiklik de yapıldı."
        per, minute = max(team.sub_minutes)
        if per == m.period and m.clock - minute <= JUST_NOW:
            return "Son değişiklik seferi kullanılıyor", f"Oyun başlamadan {unused} değişiklik daha yapılabilir, sonra hak kalmıyor."
        if m.knockout:
            return "Normal sürede değişiklik hakkı bitti", f"3 sefer de kullanıldı. Maç uzarsa kalan {unused} değişiklik o zaman yapılabilir."
        return "Değişiklik hakkı bitti", f"3 sefer de kullanıldı, {unused} değişiklik hakkı boşa gitti."
