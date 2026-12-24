"""Advice on the touchline: a short, timed list of "do this now", built from the live report.

Every item names an action and the numbers behind it. Substitutions come from what coaches usually do in
the same situation plus the best fitting player on the bench. Nothing here has been shown to win matches:
no open data allows that test. ``reports/advice_check.json`` says how often real coaches did the same."""

from __future__ import annotations

import math
from typing import Any, Optional

from .goals import load_model
from .now import MatchNow

MIN_P = 0.25  # a coach takes off such a player within 15 minutes at least this often
GAP_SUB, GAP_IDEA = 8, 20


def _pct(v: float) -> str:
    return "<%1" if v < 0.005 else ">%99" if v > 0.995 else f"%{round(v * 100)}"


class Advisor:
    """Keeps what was already said, so an item appears once, at the minute it became true."""

    def __init__(self) -> None:
        self.said: dict[str, list[dict[str, Any]]] = {"home": [], "away": []}

    def step(self, m: MatchNow, rep: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
        """New items at this moment for each team."""
        out: dict[str, list[dict[str, Any]]] = {"home": [], "away": []}
        if m.period is None or not rep["forecast"]:
            return out
        for side, other in (("home", "away"), ("away", "home")):
            for item in (self._idea(m, rep, side, other), self._sub(m, rep, side, other)):
                if item:
                    item.update(minute=m.minute, extra=m.extra, half=m.status, at=self._at(m))
                    self.said[side].append(item)
                    out[side].append(item)
        return out

    @staticmethod
    def _at(m: MatchNow) -> float:
        return m.clock + (100 if m.period == 2 else 0)

    def _since(self, side: str, m: MatchNow, kinds: tuple[str, ...]) -> float:
        times = [i["at"] for i in self.said[side] if i["kind"] in kinds]
        return self._at(m) - max(times) if times else math.inf

    # -------------------------------------------------------------- substitutions
    def _sub(self, m: MatchNow, rep: dict[str, Any], side: str, other: str) -> Optional[dict[str, Any]]:
        t, d = rep[side], rep[side]["goals"] - rep[other]["goals"]
        if m.period != 2 or not t["off"] or self._since(side, m, ("sub",)) < GAP_SUB:
            return None
        told = {i["out"] for i in self.said[side] if i["kind"] == "sub"}
        waiting = sum(1 for i in self.said[side] if i["kind"] == "sub" and self._still_on(m, side, i["out_id"]))
        if waiting >= t["subs_left"]:
            return None
        need = MIN_P - 0.07 if d < 0 and m.clock >= 60 else MIN_P
        pick = next((o for o in t["off"] if o["name"] not in told and o["in"] and o["p"] >= need), None)
        if pick is None:
            return None
        on, res = pick["in"][0], rep["forecast"]["result"]
        why = []
        if d < 0:
            why.append(f"{-d} gol geridesiniz, puan alma olasılığınız {_pct(res['draw'] + res[side])}.")
        elif d > 0:
            why.append(f"Öndesiniz, kazanma olasılığınız {_pct(res[side])}.")
        else:
            why.append(f"Skor eşit, kazanma olasılığınız {_pct(res[side])}.")
        if on["line"] != pick["line"]:
            why.append(f"{on['name']} bir hat {'ileride' if d < 0 else 'geride'} oynuyor: "
                       + ("hücuma bir kişi eklersiniz." if d < 0 else "skoru korumaya bir kişi eklersiniz."))
        if pick["yellow"]:
            why.append(f"{pick['name']} sarı kartlı" + (f" ve {pick['fouls']} faul yaptı." if (pick["fouls"] or 0) >= 2 else "."))
        starts, taken = pick["past"]
        if starts >= 2 and taken * 2 >= starts:
            why.append(f"Önceki {starts} maçının {taken} tanesinde oyundan alındı.")
        why.append(f"Teknik direktörler böyle bir oyuncuyu 15 dakika içinde {_pct(pick['p'])} oranında değiştiriyor.")
        return {"kind": "sub", "title": f"{pick['name']} çıksın, {on['name']} girsin", "out": pick["name"], "out_id": pick["id"],
                "in": on["name"], "or": [c["name"] for c in pick["in"][1:]], "why": " ".join(why)}

    @staticmethod
    def _still_on(m: MatchNow, side: str, pid: Any) -> bool:
        p = getattr(m, side).players.get(pid)
        return bool(p and p.on)

    # -------------------------------------------------------------- ideas
    def _idea(self, m: MatchNow, rep: dict[str, Any], side: str, other: str) -> Optional[dict[str, Any]]:
        t, o, res = rep[side], rep[other], rep["forecast"]["result"]
        keys = {i["key"] for i in self.said[side] if i["kind"] == "idea"}
        co = load_model()["variants"]["shots"]["coef"]

        def idea(key: str, title: str, why: str) -> dict[str, Any]:
            return {"kind": "idea", "key": key, "title": title, "why": why}

        if t["red"] > o["red"] and "red" not in keys:
            return idea("red", "Bir hücumcuyu savunma ağırlıklı bir oyuncuyla değiştirin",
                        f"Bir kişi eksiksiniz. Kayıtlarda eksik takımın gol hızı yaklaşık %{round((1 - math.exp(co['red_own'])) * 100)} "
                        f"düşüyor, rakibinki %{round((math.exp(co['red_opp']) - 1) * 100)} artıyor.")
        if o["red"] > t["red"] and "opp_red" not in keys:
            return idea("opp_red", "Tempoyu artırın, rakip bir kişi eksik",
                        f"Kayıtlarda bu durumda gol hızınız yaklaşık %{round((math.exp(co['red_opp']) - 1) * 100)} artıyor. "
                        f"Kazanma olasılığınız {_pct(res[side])}.")
        ms, os_ = t["stats"].get("shots"), o["stats"].get("shots")
        if ms is None or os_ is None:
            return None
        score = f"Şutlar {ms:.0f}–{os_:.0f}, isabetli {t['stats'].get('on_target') or 0:.0f}–{o['stats'].get('on_target') or 0:.0f}."
        if m.status == "HT" and "ht" not in keys:
            chance = f"Kazanma olasılığınız {_pct(res[side])}, beraberlik {_pct(res['draw'])}."
            if os_ - ms >= 4:
                return idea("ht", "Devre arasında orta sahayı güçlendirin", f"{score} Rakip oyunu kaleniz önünde kurdu. {chance}")
            if ms - os_ >= 4:
                return idea("ht", "Aynı oyunla devam edin", f"{score} Üstünlük sizde. {chance}")
            return idea("ht", "Planınızı koruyun, oyun dengede", f"{score} {chance}")
        if self._since(side, m, ("idea",)) < GAP_IDEA or m.status == "HT":
            return None
        mine, theirs = t["last15"], o["last15"]
        if m.period == 1 and m.minute >= 20 and "early" not in keys:
            if os_ - ms >= 4:
                return idea("early", "Topu daha çok tutun, rakip baskın", f"{score} Bu fark sürerse gol yeme riskiniz ortalamanın üstünde kalır.")
            if ms - os_ >= 4:
                return idea("early", "Baskıyı sürdürün", f"{score} Oyun sizde.")
            if m.minute >= 25:
                return idea("early", "Şimdilik planı değiştirmeyin", f"{score} Belirgin bir üstünlük yok.")
        if m.period == 2 and mine and theirs:
            if theirs["shots"] >= 4 and theirs["shots"] >= 2 * max(1, mine["shots"]) and "press" not in keys:
                return idea("press", "Orta sahaya taze oyuncu alın, baskı altındasınız",
                            f"Son 15 dakikada rakip {theirs['shots']:.0f}, siz {mine['shots']:.0f} şut çektiniz.")
            if mine["shots"] >= 4 and mine["shots"] >= 2 * max(1, theirs["shots"]) and t["goals"] <= o["goals"] and "push" not in keys:
                return idea("push", "Sistemi bozmayın, baskı sizde",
                            f"Son 15 dakikada {mine['shots']:.0f} şut çektiniz, rakip {theirs['shots']:.0f}. Değişikliği mevki mevkiye yapın.")
        return None
