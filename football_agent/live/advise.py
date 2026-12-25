"""Advice on the touchline, built from the live report: one line for this moment, and a log of what was said.

``Advisor.update`` returns both for every report:
``now``    = the answer to "what should I do at this minute?". It is never empty before full time.
``advice`` = new entries of the log: the exchange in ``now`` whenever it is a new one, a second name while the
first one stands, and ideas about the match. Each entry keeps the score it was given under. An idea stays on the
page only while it still fits the minute, with the numbers of that minute.

Substitutions come from what coaches usually do in the same situation plus the best fitting player on the
bench. Nothing here has been shown to win matches: no open data allows that test. ``reports/advice_check.json``
says how often real coaches did the same."""

from __future__ import annotations

import math
from typing import Any, Optional

from .facts import load_facts
from .goals import MAX_SUBS, load_model
from .now import MatchNow, TeamNow, just_changed

MIN_P = 0.25  # a coach takes off such a player within 15 minutes at least this often
MIN_P_BEHIND = 0.18  # the same when chasing the game from 60 minutes on
STRONG, STAYS_STRONG = 0.37, 0.30  # from about two coaches in five on we say "off", and go on until it falls below the second
GOAL_REST = 10  # minutes after his own goal in which nobody is told to go "off"
SAYS = 0.15  # a chance below this is "rarely"
DUE = 0.75  # when so many teams in this state soon changed somebody, a change is to be expected even without a name
HOLD = 0.05  # another name takes over only when it is this much more likely
KEEP = 0.07  # a name on screen stays until it falls this far below the limit
GAP_SECOND, GAP_IDEA = 8, 20
IDEA_SHOWN = 10  # minutes an idea without a condition of its own stays valid
REASONS = 2  # at most so many reasons before the number: a coach has two seconds


def how_often(p: float) -> str:
    """A chance in words a coach uses: "3 hocadan 1’i"."""
    for limit, text in ((0.15, "10 hocadan 1’i"), (0.25, "5 hocadan 1’i"), (0.29, "4 hocadan 1’i"), (0.37, "3 hocadan 1’i"), (0.45, "5 hocadan 2’si"),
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
    """Started at least three times and was taken off in fewer than half of them. Every earlier match we know counts:
    before the first match of a tournament the stars would have no history at all."""
    starts, taken = o["before"] if o["before"][0] else o["past"]
    return starts >= 3 and taken * 2 < starts


def _sign(v: float) -> int:
    return (v > 0) - (v < 0)


def _on_bench(team: TeamNow, line: str) -> str:
    """"Yedekteki orta sahalar: A, B." or nothing."""
    names = [p.name for p in sorted(team.bench(), key=lambda p: (-p.came_on, -p.before[0], str(p.id))) if p.line == line]
    word = {"D": "savunmacılar", "M": "orta sahalar", "F": "hücumcular"}[line]
    return f" Yedekteki {word}: {', '.join(names[:4])}{' ve diğerleri' if len(names) > 4 else ''}." if names else ""


class Advisor:
    """Keeps what was already said, so an item appears once, at the minute it became true."""

    def __init__(self) -> None:
        self.said: dict[str, list[dict[str, Any]]] = {"home": [], "away": []}
        self.held: dict[str, tuple[Any, int]] = {}  # name on screen, goal difference
        self.held_in: dict[tuple[str, Any], Any] = {}
        self.on_card: dict[str, tuple[Any, float]] = {}  # name on the card without a break, since when
        self.firm: set[tuple[str, Any]] = set()  # men of whom we say "off", not only "may go off"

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
            if now[side]["kind"] != "sub":
                self.on_card.pop(side, None)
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
            self.held[side] = (picks[0]["id"], d)
        taken, out = set(), []  # a man named for one place is not named for the next
        for o in picks:
            free = [c for c in o["fits"] if c["id"] not in taken][:3]
            if not free:
                continue
            o = self._steady(side, {**o, "firm": self._is_firm(m, side, o), "goals": len(self._goals(m, o["id"])),
                                    "in": [{**c, "tied": c["score"] == free[0]["score"]} for c in free]})
            taken.update(c["id"] for c in o["in"][:2] if c["tied"])
            out.append(o)
        return out

    @staticmethod
    def _goals(m: MatchNow, pid: Any) -> list[dict[str, Any]]:
        return [e for e in m.events if e["type"] == "goal" and e.get("pid") == pid and "own" not in str(e.get("detail") or "").lower()]

    def _is_firm(self, m: MatchNow, side: str, o: dict[str, Any]) -> bool:
        """"Off" or only "may go off". The word does not flip with every small move of the number, and it does not get
        harder just after he scored."""
        key = (side, o["id"])
        firm = o["p"] >= (STAYS_STRONG if key in self.firm else STRONG)
        if firm and key not in self.firm:
            firm = not any(e["half"] == m.period and 0 <= m.clock - e["at"] < GOAL_REST for e in self._goals(m, o["id"]))
        (self.firm.add if firm else self.firm.discard)(key)
        return firm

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

    def _title(self, m: MatchNow, o: dict[str, Any]) -> str:
        on, when = either(self._named(o)), "Devrede " if m.status == "HT" else ""
        return f"{when}{o['name']} çıksın, {on} girsin" if o["firm"] else f"{when}{o['name']} çıkabilir, yerine {on}"

    def _reasons(self, m: MatchNow, o: dict[str, Any]) -> list[str]:
        why, on = [], [c for c in o["in"] if c["tied"]][:2]
        if all(c["line"] != o["line"] for c in on) and len({c["line"] for c in on}) == 1:
            ahead = "DMF".index(on[0]["line"]) > "DMF".index(o["line"])
            where = {"D": "savunmada", "M": "orta sahada", "F": "hücumda"}[on[0]["line"]]
            why.append(f"{either([c['name'] for c in on])} daha {'ileride' if ahead else 'geride'} oynar: {where} bir kişi artar.")
        if o["goals"]:
            why.append(f"{o['name']} bu maçta {o['goals']} gol attı.")
        if o["yellow"]:
            why.append(f"{o['name']} sarı kartlı" + (f" ve {o['fouls']:.0f} faul yaptı." if (o["fouls"] or 0) >= 2 else "."))
        starts, taken = o["past"]
        if starts >= 2 and taken * 2 >= starts:
            out = taken if o["past_out"] is None else o["past_out"]
            why.append(f"İlk 11’de başladığı son {starts} maçın {'tamamında' if out == starts else _in_part(out)} normal süre bitmeden çıktı.")
        return why[:REASONS] + [self._often(m, o)]

    def _often(self, m: MatchNow, o: dict[str, Any]) -> str:
        """The number in words. From 80 minutes on it is the chance of the players table, which looks at the same time."""
        p = o["p_end"] if m.clock >= 80 and o.get("p_end") is not None else o["p"]
        return f"Bu durumda {how_often(p)} böyle bir oyuncuyu {self._window(m)} oyundan alıyor."

    @staticmethod
    def _window(m: MatchNow) -> str:
        return "15 dakika içinde" if m.clock < 80 else "normal süre bitmeden" if m.knockout else "maç bitmeden"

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
            return {"kind": "sub", "title": self._title(m, o), "out": o["name"], "out_id": o["id"], "in": o["in"][0]["name"],
                    "in_id": o["in"][0]["id"], "named": named, "or": [c["name"] for c in o["in"] if c["name"] not in named],
                    "first": key == "_first", "why": " ".join(self._reasons(m, o))}
        return None

    @staticmethod
    def _still_on(m: MatchNow, side: str, pid: Any) -> bool:
        p = getattr(m, side).players.get(pid)
        return bool(p and p.on)

    # -------------------------------------------------------------- ideas with a counted number behind them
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
        """A new idea, if this minute brings one."""
        team = getattr(m, side)
        keys = {i["key"] for i in self.said[side] if i["kind"] == "idea"}
        keeper = self._keeper(team, rep[side]["subs_left"])
        if keeper:
            return {"kind": "idea", "key": "keeper", "title": keeper[0], "why": keeper[1]} if "keeper" not in keys else None
        for key in ("red", "opp_red", "ht", "chase", "press"):
            if key in keys if key != "press" else self._since(side, m, "idea") < GAP_IDEA:
                continue
            text = self._text(key, m, rep, side, other, first=True)
            if text:
                return {"kind": "idea", "key": key, "title": text[0], "why": text[1]}
        return None

    def _standing(self, m: MatchNow, rep: dict[str, Any], side: str, other: str) -> Optional[dict[str, Any]]:
        """The newest idea with the numbers of this minute, as long as it still fits: a change of the team itself
        answers it, whatever the change was."""
        idea = next((i for i in reversed(self.said[side]) if i["kind"] == "idea" and i["key"] != "keeper"), None)
        if idea is None or (idea["key"] in ("ht", "opp_red") and self._at(m) - idea["at"] > IDEA_SHOWN):
            return None
        changed = any(mn + (100 if per == 2 else 0) >= idea["at"] for per, mn in getattr(m, side).sub_minutes)
        text = None if changed and idea["key"] != "opp_red" else self._text(idea["key"], m, rep, side, other)
        return {**idea, "title": text[0], "why": text[1]} if text else None

    def _text(self, key: str, m: MatchNow, rep: dict[str, Any], side: str, other: str, first: bool = False) -> Optional[tuple[str, str]]:
        """Title and sentence of an idea, or None when it does not fit this minute. ``first``: is it time to bring it up?"""
        t, o, team, rival = rep[side], rep[other], getattr(m, side), getattr(m, other)
        d, left, co = t["goals"] - o["goals"], t["subs_left"], load_model()["variants"]["shots"]["coef"]
        less, more = round((1 - math.exp(co["red_own"])) * 100), round((math.exp(co["red_opp"]) - 1) * 100)
        if key == "opp_red":
            return ("Rakip bir kişi eksik, tempo artsın", f"Geçmiş maçlarda aynı skor ve şut sayısında rakibi eksik kalan takım yaklaşık %{more} "
                    "daha çok gol attı.") if o["red"] > t["red"] and d <= 0 and rival.red else None
        if not left:
            return None  # everything below needs a change
        if key == "red":
            pid = next((e.get("pid") for e in reversed(m.events) if e["type"] == "red" and e["team"] == team.name and not e.get("bench")), None)
            gone = team.players[pid].line if pid in team.players else None
            return ("Bir hücumcu çıkıp savunmacı girebilir", "Takım bir kişi eksik. Geçmiş maçlarda aynı skor ve şut sayısında eksik kalan takım "
                    f"yaklaşık %{less} daha az, rakibi %{more} daha çok gol attı.{_on_bench(team, 'D')}") \
                if t["red"] > o["red"] and gone in ("D", "M") else None
        ms, os_ = t["stats"].get("shots"), o["stats"].get("shots")
        if key == "ht":
            if ms is None or os_ is None or os_ - ms < 4 or (first and m.status != "HT"):
                return None
            seen = load_facts()["half_time_shots"]
            then = f"İlk yarıda ş{self._shots(rep)[1:]}" if m.status == "HT" else self._shots(rep)
            return "Orta saha güçlensin", (f"{then} Geçmiş maçlarda devreye en az 4 şut önde giren takım ikinci yarıda "
                                           f"%{round(seen['ahead_4'][1] * 100)} oranında gol attı, şutlar dengeliyse bu oran %{round(seen['level'][1] * 100)}."
                                           f"{_on_bench(team, 'M')}")
        if key == "chase":
            if m.status != "2H" or m.clock < 75 or not -2 <= d < 0 or not _on_bench(team, "F") or not any(p.line == "D" for p in team.on_pitch()):
                return None
            n, k = load_facts()["chase"]
            return "Bir savunmacı çıkıp hücumcu girebilir", (f"Geride olan takımların 75. dakikadan sonra çıkardığı {n} oyuncunun {part(k)} savunmacıydı."
                                                             f"{_on_bench(team, 'F')}")
        mine, theirs = t["last15"], o["last15"]
        if m.status != "2H" or abs(d) >= 3 or not mine or not theirs or theirs["shots"] < 4 or theirs["shots"] < 2 * max(1, mine["shots"]):
            return None
        return "Rakip baskı kuruyor", f"Son 15 dakikada rakip {theirs['shots']:.0f}, bu takım {mine['shots']:.0f} şut çekti.{_on_bench(team, 'M')}"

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
        free = " Devre arasında yapılan değişiklik 3 seferden sayılmaz." if ht else ""

        def line(kind: str, title: str, why: str, **more: Any) -> dict[str, Any]:
            return {"kind": kind, "title": title, "why": (fresh + why + (free if kind in ("sub", "wait") else "")).strip(), **more}

        keeper = self._keeper(team, left)
        if keeper:
            return line("idea", *keeper)
        idea = self._standing(m, rep, side, other)
        if m.period == 1:
            if idea:
                return line("idea", idea["title"], idea["why"])
            if t["red"]:
                return line("wait", f"Takım {'bir' if t['red'] == 1 else t['red']} kişi eksik",
                            f"{self._shots(rep)} Devre arasında yapılan değişiklik 3 seferden sayılmaz.".strip())
            n, share = load_facts()["first_half_changes"]
            return line("wait", "Değişiklik için erken", " ".join(x for x in (self._shots(rep), (
                f"Geçmiş maçlardaki {n:,} değişikliğin yalnızca %{part(round(share * 100))} ilk yarıda yapıldı.").replace(",", ".")) if x))
        if not team.players:
            return line("idea", idea["title"], idea["why"]) if idea else line("none", "İsim öneremiyoruz", "Veri kaynağı kadro bilgisi göndermiyor.")
        if left == 0:
            return line("idea", idea["title"], idea["why"]) if idea else line("done", *self._no_change_left(m, team, t["subs_used"]))
        picks = self._picks(m, rep, side, d)
        if picks:
            first, second = picks[0], picks[1] if len(picks) > 1 and left >= 2 else None
            why = self._reasons(m, first)
            if self.on_card.get(side, (None,))[0] != first["id"]:
                self.on_card[side] = (first["id"], self._at(m))
            stood = int((self._at(m) - self.on_card[side][1]) // 5 * 5)
            if stood >= 15:
                why.insert(0, f"{stood} dakikadır ilk aday.")
            also = {"title": f"{second['name']}, yerine {either(self._named(second))}", "out_id": second["id"], "named": self._named(second)} if second else None
            return line("sub", self._title(m, first), " ".join(why), out_id=first["id"], in_id=first["in"][0]["id"], named=self._named(first),
                        second=also, **({"tip": idea["title"]} if idea else {}), _first=first, _second=second)
        if idea:
            return line("idea", idea["title"], idea["why"])
        if not ht and m.clock >= 90:
            if m.knockout and d == 0:
                return line("wait", "Maç uzayabilir", f"{left} değişiklik hakkı duruyor, uzatmada da kullanılabilir.")
            k, rows = int(m.clock - 90), load_facts()["added_time_changes"]
            seen = f" Geçmiş maçlarda {f'90+{k}' if k else '90'}. dakikada hakkı kalan {rows[k][0]} takımın {part(rows[k][1])} daha sonra değişiklik yaptı." \
                if k < len(rows) else ""
            return line("wait", "Kalan süre kısa", f"{left} değişiklik hakkı duruyor.{seen}")
        top = t["off"][0] if t["off"] else None
        near = next((o for o in t["off"] if not _usually_stays(o)), None)
        if near and not near["fits"] and near["p"] >= self._limit(m, d):
            unknown = sum(p.line is None for p in team.bench())
            if unknown:
                return line("wait", "İsim öneremiyoruz", f"Çıkması en olası oyuncu {near['name']}. {unknown} yedeğin mevkisini bilmiyoruz.")
            return line("wait", "Yedekte uygun isim yok", f"Çıkması en olası oyuncu {near['name']}, ama yedeklerde yerine uygun biri görünmüyor.")
        share, teams = self._teams(m, d)
        return line("wait", "Devrede öne çıkan bir isim yok" if ht else "Değişiklik beklenir, çıkacak isim belirsiz" if share >= DUE
                    else "Şu an öne çıkan bir isim yok",
                    self._quiet(m, top, near) + teams + (_on_bench(team, "F") if d < 0 and m.clock >= 60 else ""))

    def _quiet(self, m: MatchNow, top: Optional[dict[str, Any]], near: Optional[dict[str, Any]]) -> str:
        """Why nobody is named."""
        if top and top["p"] >= SAYS and _usually_stays(top):
            starts, taken = top["before"] if top["before"][0] else top["past"]
            return f"Çıkması en olası oyuncu {top['name']}, ama ilk 11’de başladığı {starts} maçın " \
                   f"{_in_part(starts - taken) if taken else 'hiçbirinde'} oyundan alınmadı."
        if near and near["p"] >= SAYS:
            return f"En yakın aday {near['name']}. {self._often(m, near)}"
        return f"Benzer oyuncular {self._window(m)} nadiren oyundan alınıyor."

    @staticmethod
    def _teams(m: MatchNow, d: int) -> tuple[float, str]:
        """What whole teams did from here, as a share and in words: the model above only knows single men."""
        f = load_facts()
        if m.status == "HT":
            n, k = f["half_time_changes"][("level", "ahead", "behind")[_sign(d)]]
            return k / n, f" Geçmiş maçlarda devreye {('berabere', 'önde', 'geride')[_sign(d)]} giren {n} takımın {part(k)} devrede değişiklik yaptı."
        mn = int(min(m.clock, 85) // 5 * 5)
        n, k = f["soon"].get(f"{mn}:{_sign(d)}") or (0, 0)
        if n < 30:
            return 0.0, ""
        return k / n, f" Geçmiş maçlarda {f'{mn}. dakikada' if mn > 45 else 'ikinci yarıya başlarken'} {('berabere', 'önde', 'geride')[_sign(d)]} " \
                      f"olan ve hakkı kalan {n} takımın {part(k)} {'15 dakika içinde' if mn < 80 else 'maç bitmeden'} değişiklik yaptı."

    @staticmethod
    def _no_change_left(m: MatchNow, team: TeamNow, used: int) -> tuple[str, str]:
        unused = MAX_SUBS - used
        # one more man may come on in extra time; which cups allow it the feed does not say, the tournaments do
        extra = f" Maç uzarsa {unused + 1} değişiklik {'daha ' if used else ''}yapılabilir." if m.knockout and m.neutral else \
            f" Maç uzarsa kalan {unused} değişiklik yapılabilir." if m.knockout and unused > 0 else ""
        if unused <= 0:
            return "Değişiklik hakkı bitti", f"{used} değişiklik de yapıldı.{extra}"
        if just_changed(m, team):
            return "3 değişiklik seferi de kullanıldı", f"Oyun yeniden başladıysa kalan {unused} hak {'normal sürede ' if m.knockout else ''}kullanılamaz.{extra}"
        return ("Normal sürede değişiklik hakkı bitti" if m.knockout else "Değişiklik hakkı bitti",
                f"3 sefer de kullanılmış görünüyor, kalan {unused} hak {'normal sürede ' if m.knockout else ''}kullanılamaz.{extra}")
