"""Print-ready HTML dossiers (browser Print -> PDF, A4) with Turkish labels.

Only sourced data from ``data/players`` / ``data/clubs`` plus consented CRM
self-reports are rendered. Missing values are shown as "bilinmiyor" (unknown),
never filled in.
"""

from __future__ import annotations

import json
import re
from datetime import date
from html import escape
from typing import Any, Optional

from ..loader import PLAYERS_DIR
from ..models import current_age
from .store import CrmStore

CSS = """
@page { size: A4; margin: 16mm 14mm 18mm 14mm; }
* { box-sizing: border-box; }
body { font: 10.5pt/1.45 "Helvetica Neue", Arial, sans-serif; color: #1a1a1a; background: #fff; margin: 0 auto; max-width: 182mm; padding: 8mm 0; }
h1 { font-size: 19pt; margin: 0 0 2mm; } h2 { font-size: 12.5pt; border-bottom: 1.5px solid #1f3a5f; color: #1f3a5f; margin: 7mm 0 2mm; padding-bottom: 1mm; }
.meta { color: #555; font-size: 9pt; } .muted { color: #777; } .warn { background: #fff4e0; border-left: 3px solid #d98b00; padding: 2mm 3mm; }
table { width: 100%; border-collapse: collapse; font-size: 9.5pt; } th, td { text-align: left; padding: 1.2mm 2mm; border-bottom: 0.5px solid #ccc; vertical-align: top; }
th { background: #eef2f7; } section { page-break-inside: avoid; } .pb { page-break-before: always; }
ol.src { font-size: 8.5pt; word-break: break-all; } .badge { display: inline-block; padding: 0 2mm; border-radius: 2mm; background: #eef2f7; font-size: 8.5pt; }
@media print { .noprint { display: none; } a { color: inherit; text-decoration: none; } }
"""

UNKNOWN = '<span class="muted">bilinmiyor</span>'

VERDICT_TR = {"strong match": "güçlü uyum", "good match": "iyi uyum", "possible": "olası",
              "weak": "zayıf", "no fit": "uyumsuz"}
STATUS_TR = {"prospect": "aday", "contacted": "iletişime geçildi", "consent_pending": "onay bekleniyor",
             "represented": "temsil ediliyor", "ended": "sona erdi"}
STAGE_TR = {"identified": "tespit", "contacted": "iletişim", "interested": "ilgi", "offer": "teklif",
            "negotiating": "müzakere", "signed": "imza", "lost": "kaybedildi"}


def _v(x: Any, suffix: str = "") -> str:
    if x is None or x == "" or x == []:
        return UNKNOWN
    if isinstance(x, list):
        x = ", ".join(str(i) for i in x)
    return escape(f"{x}{suffix}")


def _page(title: str, body: str) -> str:
    return (f'<!doctype html><html lang="tr"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>{escape(title)}</title><style>{CSS}</style></head><body>"
            f'<p class="noprint warn">Yazdır → PDF olarak kaydet (A4) ile dışa aktarın.</p>{body}'
            f'<p class="meta">Oluşturulma: {date.today().isoformat()} · Gizli — yalnızca ajans içi kullanım.</p>'
            "</body></html>")


_ID_RE = re.compile(r"^[a-z0-9_-]{1,120}$")


def _raw_player(player_id: str) -> dict:
    if not isinstance(player_id, str) or not _ID_RE.match(player_id):
        raise KeyError(f"unknown player_id {player_id!r}")
    path = PLAYERS_DIR / f"{player_id}.json"
    if not path.exists():
        raise KeyError(f"unknown player_id {player_id!r}")
    return json.loads(path.read_text(encoding="utf-8"))


def _rows(pairs: list[tuple[str, str]]) -> str:
    return "<table>" + "".join(f"<tr><th>{escape(k)}</th><td>{v}</td></tr>" for k, v in pairs) + "</table>"


def _safe_url(u: Any) -> bool:
    return isinstance(u, str) and u.lower().startswith(("http://", "https://"))


def _sources(urls: list[str]) -> str:
    if not urls:
        return f"<p>{UNKNOWN}</p>"
    return '<ol class="src">' + "".join(
        (f'<li><a href="{escape(u)}">{escape(u)}</a></li>' if _safe_url(u) else f"<li>{escape(str(u))}</li>")
        for u in urls) + "</ol>"


def _engine():
    from ..loader import load_clubs, load_players
    from ..matching.engine import MatchEngine

    return MatchEngine(clubs=load_clubs(), players=load_players())


def player_dossier_html(player_id: str, store: Optional[CrmStore] = None, top_n: int = 5, engine: Any = None) -> str:
    d = _raw_player(player_id)
    stats = d.get("stats_2025_26") or {}
    op = d.get("off_pitch") or {}
    dq = d.get("data_quality") or {}
    parts = [f"<h1>{escape(d.get('name') or player_id)}</h1>",
             f'<p class="meta">Oyuncu dosyası · veri tarihi (as_of): {_v(d.get("as_of"))} · '
             f'güven: <span class="badge">{_v(dq.get("confidence"))}</span></p>']

    parts.append("<section><h2>Profil</h2>" + _rows([
        ("Yaş", _v(current_age(d))), ("Doğum tarihi", _v(d.get("date_of_birth"))),
        ("Uyruk", _v(d.get("nationality"))), ("Mevki", _v(d.get("position"))),
        ("Yan mevkiler", _v(d.get("secondary_positions"))), ("Tercih edilen ayak", _v(d.get("preferred_foot"))),
        ("Boy", _v(d.get("height_cm"), " cm")), ("Mevcut kulüp", _v(d.get("current_club"))),
        ("Lig", _v(d.get("current_club_league"))), ("Sözleşme bitişi", _v(d.get("contract_until"))),
        ("Piyasa değeri", _v(d.get("market_value_eur_m"), " M€")),
        ("Net maaş", _v(d.get("wage_eur_m_net"), " M€")), ("Durum", _v(d.get("availability"))),
    ]) + "</section>")

    parts.append("<section><h2>Kaynaklı veriler — 2025/26 sezonu</h2>" + _rows([
        ("Organizasyon", _v(stats.get("competition"))), ("Maç / ilk 11", f"{_v(stats.get('apps'))} / {_v(stats.get('starts'))}"),
        ("Dakika", _v(stats.get("minutes"))), ("Gol", _v(stats.get("goals"))), ("Asist", _v(stats.get("assists"))),
        ("xG / xA", f"{_v(stats.get('xg'))} / {_v(stats.get('xa'))}"),
    ]) + "</section>")

    inj = d.get("injury_history") or []
    if inj:
        parts.append("<section><h2>Sakatlık geçmişi</h2><table><tr><th>Tür</th><th>Sezon</th><th>Gün</th></tr>"
                     + "".join(f"<tr><td>{_v(i.get('type'))}</td><td>{_v(i.get('season'))}</td><td>{_v(i.get('days_out'))}</td></tr>" for i in inj)
                     + "</table></section>")

    # engine
    try:
        eng = engine or _engine()
        matches = eng.rank_clubs_for_player(player_id, limit=top_n)
    except Exception as e:  # pragma: no cover - defensive
        eng, matches = None, []
        parts.append(f'<p class="warn">Eşleştirme motoru çalıştırılamadı: {escape(str(e))}</p>')
    if matches:
        parts.append("<section><h2>En iyi kulüp eşleşmeleri (MatchEngine)</h2><table><tr><th>#</th><th>Kulüp</th>"
                     "<th>Mevki</th><th>Puan</th><th>Karar</th><th>Güven</th></tr>"
                     + "".join(f"<tr><td>{i}</td><td>{escape(m.club_name)}</td><td>{escape(m.position)}</td>"
                               f"<td>{m.total:.1f}</td><td>{escape(VERDICT_TR.get(m.verdict, m.verdict))}</td>"
                               f"<td>{escape(m.confidence)}</td></tr>" for i, m in enumerate(matches, 1))
                     + "</table><p class='meta'>Puanlar deterministik 8 boyutlu modelden gelir; tahmin değil, karar desteğidir.</p>")
        flags = [f for f in matches[0].red_flags] + [f for f in matches[0].human_review]
        if flags:
            parts.append("<p><b>Uyarılar (1. eşleşme):</b></p><ul>" + "".join(f"<li>{escape(f)}</li>" for f in flags) + "</ul>")
        parts.append("</section>")
        # bonus plan for top match
        try:
            from ..incentives import build_plan

            top = matches[0]
            plan = build_plan(top, eng.players[player_id], eng.clubs[top.club_id])
            pd = plan.to_dict()
            parts.append(f"<section><h2>Bonus planı — {escape(top.club_name)}</h2>" + _rows([
                ("Brüt maaş (varsayım)", _v(pd.get("gross_salary_eur_m"), " M€")),
                ("Bonus oranı", _v(pd.get("bonus_rate"))), ("Bonus havuzu", _v(pd.get("pool_eur_m"), " M€")),
            ]) + "<table><tr><th>KPI</th><th>Hedef</th><th>Pay</th></tr>"
                + "".join(f"<tr><td>{_v(k.get('title'))}</td><td>{_v(k.get('target'))}</td><td>{_v(k.get('share'))}</td></tr>" for k in pd.get("kpis", []))
                + "</table>" + "".join(f"<p class='meta'>{escape(str(n))}</p>" for n in pd.get("notes", [])) + "</section>")
        except Exception as e:
            parts.append(f'<section><h2>Bonus planı</h2><p class="warn">Plan oluşturulamadı: {escape(str(e))}</p></section>')

    # CRM
    if store is not None:
        c = store.get_client(player_id)
        if c:
            parts.append("<section><h2>Temsil durumu</h2>" + _rows([
                ("Durum", _v(STATUS_TR.get(c["representation_status"], c["representation_status"]))),
                ("Lisanslı FIFA menajeri", _v(c.get("fifa_licensed_agent_name"))),
                ("Onay tarihi", _v(c.get("consent_signed_at"))), ("Onay kapsamı", _v(c.get("consent_scope"))),
            ]) + "</section>")
        hist = store.history(player_id)
        if hist:
            parts.append("<section><h2>Süreç geçmişi</h2><table><tr><th>Tarih</th><th>Kulüp</th><th>Aşama</th><th>Not</th></tr>"
                         + "".join(f"<tr><td>{_v(e['ts'][:10])}</td><td>{_v(e['club_id'])}</td><td>{_v(STAGE_TR.get(e['stage']))}</td><td>{_v(e['note'])}</td></tr>" for e in hist)
                         + "</table></section>")
        sr = store.latest_self_report(player_id)
        if sr:
            parts.append("<section><h2>Oyuncunun kendi beyanı (onaylı)</h2>" + _rows([
                ("Memnuniyet (1-5)", _v(sr.get("happiness"))), ("Açıklama", _v(sr.get("text"))),
                ("Tercih ettiği kulüpler", _v(sr.get("preferred_clubs"))), ("Beyan tarihi", _v(sr["ts"][:10])),
            ]) + "<p class='meta'>Kaynak: oyuncu beyanı. Basın kaynaklı verilerin önüne geçer.</p></section>")
        else:
            parts.append("<section><h2>Oyuncunun kendi beyanı</h2><p class='muted'>Onaylı beyan yok — "
                         "aşağıdaki basın kaynaklı veriler gösterilir.</p></section>")
    if op.get("happiness_status") or op.get("preferred_clubs"):
        parts.append("<section><h2>Basın kaynaklı tercih sinyalleri</h2>" + _rows([
            ("Memnuniyet", _v(op.get("happiness_status"))), ("Kanıt", _v(op.get("happiness_notes"))),
            ("Kulüp tercihleri", _v([f"{p.get('club')} ({p.get('source')})" for p in op.get("preferred_clubs") or []])),
        ]) + "</section>")

    parts.append(f"<section><h2>Veri kalitesi notları</h2><p>{_v(dq.get('notes'))}</p>"
                 "<p class='meta'>'bilinmiyor' alanlar doğrulanamamıştır ve tahminle doldurulmamıştır.</p></section>")
    parts.append(f"<section><h2>Kaynaklar</h2>{_sources(d.get('sources') or [])}</section>")
    return _page(f"{d.get('name', player_id)} — Oyuncu Dosyası", "".join(parts))


def shortlist_dossier_html(store: CrmStore, shortlist_id: int, engine: Any = None) -> str:
    sl = store.get_shortlist(shortlist_id)
    if sl is None:
        raise KeyError(f"no shortlist {shortlist_id}")
    eng = engine or _engine()
    club = eng.clubs.get(sl["club_id"])
    rows, srcs = [], []
    for i, it in enumerate(sl["items"], 1):
        p = eng.players.get(it["player_id"])
        if p is None:
            rows.append(f"<tr><td>{i}</td><td>{escape(it['player_id'])}</td><td colspan='6' class='muted'>veri yok</td></tr>")
            continue
        raw = _raw_player(it["player_id"])
        srcs.extend(raw.get("sources") or [])
        m = eng.score(p, club, position=it.get("position")) if club else None
        rows.append(
            f"<tr><td>{_v(it.get('rank') or i)}</td><td>{escape(p.name)}</td><td>{_v(p.age)}</td>"
            f"<td>{_v(it.get('position') or raw.get('position'))}</td><td>{_v(raw.get('current_club'))}</td>"
            f"<td>{_v(raw.get('market_value_eur_m'), ' M€')}</td>"
            f"<td>{f'{m.total:.1f} ({escape(VERDICT_TR.get(m.verdict, m.verdict))})' if m else UNKNOWN}</td>"
            f"<td>{_v(it.get('note'))}</td></tr>")
    title = club.name if club else sl["club_id"]
    body = (f"<h1>{escape(sl['name'])}</h1><p class='meta'>Kulüp: {escape(title)} · Oluşturulma: {escape(sl['created'][:10])}</p>"
            "<section><h2>Kısa liste</h2><table><tr><th>Sıra</th><th>Oyuncu</th><th>Yaş</th><th>Mevki</th>"
            "<th>Kulüp</th><th>Piyasa değeri</th><th>Uyum puanı</th><th>Not</th></tr>" + "".join(rows) + "</table></section>"
            "<section><h2>Veri kalitesi notları</h2><p class='meta'>Uyum puanları MatchEngine'den; eksik veriler 'bilinmiyor' olarak bırakılmıştır.</p></section>"
            f"<section><h2>Kaynaklar</h2>{_sources(sorted(set(srcs)))}</section>")
    return _page(f"{sl['name']} — Kısa Liste", body)
