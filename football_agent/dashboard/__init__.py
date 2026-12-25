"""Build the self-contained HTML dashboard (data embedded, no server needed)."""

from __future__ import annotations

import json
from pathlib import Path

from ..commission import quote
from ..incentives import build_plan
from ..loader import DATA_DIR, dataset_status, load_clubs, load_players
from ..matching import MatchEngine

TEMPLATE = Path(__file__).parent / "template.html"
REPORTS_DIR = Path(__file__).resolve().parent.parent / "reports"


def _read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _backtest_block() -> dict | None:
    """Headline numbers from reports/backtest.json (per-row data left out)."""
    bt = _read_json(REPORTS_DIR / "backtest.json")
    if not bt:
        return None
    m = bt.get("metrics") or {}
    auc = (m.get("auc_season1_success") or {}).get("auc")
    lo, hi = ((m.get("auc_season1_success") or {}).get("ci95") or [None, None])[:2]
    if auc is None:
        verdict = "Geri test çalıştırılamadı: etiketli kayıt yok."
    elif lo is not None and lo > 0.5:
        verdict = (
            f"Zayıf ama anlamlı sinyal (AUC {auc:.2f}, GA alt sınırı 0,5 üstünde); "
            "ücrete göre seçilmiş örneklem, dikkatle yorumlayın."
        )
        nb = (m.get("sensitivity") or {}).get("naive_baseline_prior_minutes") or {}
        if nb.get("auc_prior_minutes") is not None:
            verdict += (
                f" Yalnızca geçen sezonun dakikasına bakan basit tahmin AUC {nb['auc_prior_minutes']:.2f}, "
                f"motor aynı {nb['n']} kayıtta {nb['auc_engine_same_rows']:.2f}: motorun buna değer "
                "kattığı gösterilemedi."
                if (nb.get("engine_minus_baseline_ci95") or [0])[0] <= 0 else ""
            )
    else:
        verdict = (
            f"Henüz kanıtlanmış öngörü gücü yok: AUC {auc:.2f}, %95 GA [{lo}, {hi}] 0,5'i içeriyor "
            "(N küçük, etiket ve seçim yanlılığı var)."
        )
    return {
        "generated": bt.get("generated"),
        "n_records": bt.get("n_records"),
        "n_scored": bt.get("n_scored"),
        "label_coverage": bt.get("label_coverage"),
        "metrics": m,
        "verdict": verdict,
    }


def _open_conflicts() -> list[dict]:
    from ..quality.conflicts import list_conflicts

    try:
        rows = list_conflicts("open")
    except (OSError, ValueError):
        return []
    keys = ("id", "player_id", "club_id", "player_file_says", "dossier_says", "evidence", "opened")
    return [{k: c.get(k) for k in keys} for c in rows]


def _freshness() -> tuple[dict, dict, dict]:
    """id -> [band, age_days, as_of] for players and clubs, from quality.staleness."""
    from ..quality.staleness import report

    rep = report(include_rows=True)
    pick = lambda rows: {r["id"]: [r["freshness"], r["age_days"], r["as_of"]] for r in rows}  # noqa: E731
    meta = {"today": rep["today"], "thresholds_days": rep["thresholds_days"],
            "players": rep["players"]["freshness"], "clubs": rep["clubs"]["freshness"]}
    return pick(rep["player_rows"]), pick(rep["club_rows"]), meta


def _compliance_block(sample_quotes: list) -> dict:
    from ..compliance.checks import ALTERNATIVES, UNSUPPORTED_IDEAS, check_commission, run_all
    from ..compliance.rules import load_rules

    res = run_all()
    rules = load_rules()
    return {
        "disclaimer": res["disclaimer"],
        "overall": res["overall"],
        "global_model": res["global_model"],
        "rules": [r.to_dict() for r in rules.values()],
        "commission_samples": [
            {"fee": q.transfer_fee_eur_m, "salary": q.gross_annual_salary_eur_m,
             "findings": [f.to_dict() for f in check_commission(q, None, rules=rules)]}
            for q in sample_quotes
        ],
        "alternatives": ALTERNATIVES,
        "unsupported_ideas": UNSUPPORTED_IDEAS,
    }


class _MsgTable:
    """Dedupe long finding messages across ~1000 players (keeps the build small)."""

    def __init__(self) -> None:
        self.items: list[dict] = []
        self._idx: dict[str, int] = {}

    def add(self, f: dict) -> int:
        key = json.dumps([f.get("severity"), f.get("rule_id"), f.get("message")], ensure_ascii=False)
        if key not in self._idx:
            self._idx[key] = len(self.items)
            self.items.append({k: f.get(k) for k in (
                "severity", "rule_id", "rule_status", "message", "sources", "basis")})
        return self._idx[key]


def export_data(include_demo: bool = False) -> dict:
    st = dataset_status()
    clubs, players = load_clubs(), load_players(include_demo=include_demo)
    e = MatchEngine(clubs, players)
    usable = st["clubs_usable_for_matching"]
    out: dict = {
        "status": st["clubs"],
        "usable": usable,
        "clubs": {},
        "players": {},
        "mutual": [r.to_dict() for r in e.mutual_matches(min_total=60)],
        "hofstede": json.loads((DATA_DIR / "hofstede.json").read_text(encoding="utf-8")),
        "commission": [quote(f, s, 4).to_dict() for f, s in ((35, 4), (18, 1.5), (70, 8))],
    }
    from ..compliance.checks import check_bonus_plan

    p_fresh, c_fresh, fresh_meta = _freshness()
    msgs = _MsgTable()
    out["freshness_meta"] = fresh_meta
    out["backtest"] = _backtest_block()
    out["conflicts_open"] = _open_conflicts()
    out["compliance"] = _compliance_block([quote(f, s, 4) for f, s in ((35, 4), (18, 1.5), (70, 8))])
    out["live_eval"] = _live_eval_summary()
    for cid, c in clubs.items():
        out["clubs"][cid] = {
            "usable": cid in usable,
            "name": c.name,
            "short": c.short_name,
            "country": c.country,
            "league": c.league,
            "pot": c.pot,
            "tier": c.spending_tier(),
            "ucl": c.in_ucl,
            "coach": c.coach_name,
            "formation": c.formation,
            "style": c.style_keywords,
            "confidence": c.confidence,
            "notes": c.data_notes,
            "playing_style": c.playing_style,
            "principles": c.principles,
            "character": c.club_character,
            "last": c.last_season,
            "strengths": c.strengths,
            "weaknesses": c.weaknesses,
            "window": c.summer_window,
            "opp_home": c.ucl.get("opponents_home"),
            "opp_away": c.ucl.get("opponents_away"),
            "squad": [
                {
                    "name": p.name,
                    "pos": p.position,
                    "age": p.age,
                    "nat": p.nationality,
                    "contract": p.contract_until,
                    "role": p.role,
                    "apps": p.stats.apps,
                    "g": p.stats.goals,
                    "a": p.stats.assists,
                    "inj": p.injury_flag,
                }
                for p in c.squad
            ],
            "needs": [
                {
                    "position": n.position,
                    "priority": n.priority,
                    "profile": n.profile,
                    "reason": n.reason,
                    "budget": n.budget_eur_m,
                    "wage": n.wage_ceiling_eur_m_net,
                }
                for n in c.positional_needs
            ],
            "recs": {
                pos: [r.to_dict() for r in rs]
                for pos, rs in e.club_recommendations(cid, per_need=3).items()
            },
            "sources": c.sources,
            "fresh": c_fresh.get(cid),
        }
    for pid, p in players.items():
        out["players"][pid] = {
            "name": p.name,
            "age": p.age,
            "pos": p.position,
            "sec": p.secondary_positions,
            "club": p.current_club,
            "own": e.own_club_ids(p),
            "ours": p.agent_status == "represented_by_us",
            "league": p.current_club_league,
            "contract": p.contract_until,
            "fee": p.estimated_fee_eur_m,
            "wage": p.wage_eur_m_net,
            "avail": p.availability,
            "confidence": p.confidence,
            "nat": p.nationality,
            "notes": p.data_notes,
            "stats": {
                "comp": p.stats.competition,
                "apps": p.stats.apps,
                "min": p.stats.minutes,
                "g": p.stats.goals,
                "a": p.stats.assists,
            },
            "tags": p.style_tags,
            "mental": p.mental,
            "inj": p.injury_history,
            "langs": p.languages,
            "statements": p.public_statements,
            "happiness": p.happiness_status,
            "happiness_notes": p.happiness_notes,
            "wishlist": p.preferred_clubs,
            "sources": p.sources,
            "clubs": [r.to_dict() for r in e.rank_clubs_for_player(pid, limit=3)],
            "bonus": {
                r.club_id: build_plan(r, p, clubs[r.club_id]).to_dict()
                for r in e.rank_clubs_for_player(pid, limit=1)
            },
            "fresh": p_fresh.get(pid),
        }
        for plan in out["players"][pid]["bonus"].values():
            chk = check_bonus_plan(plan, {"age": p.age})
            plan["compliance"] = {
                "verdict": chk["verdict"],
                "cleared": chk["cleared"],
                "f": [msgs.add(f) for f in chk["findings"]],
            }
    out["compliance"]["bonus_messages"] = msgs.items
    return out


def _live_eval_summary() -> dict | None:
    ev = _read_json(REPORTS_DIR / "live_eval.json")
    if not ev:
        return None
    return {
        "source": ev.get("source"),
        "matches": ev.get("matches"),
        "competitions": ev.get("competitions"),
        "insights": {
            k: {x: v.get(x) for x in ("precision", "precision_ci95", "lift", "firings", "base_rate")}
            for k, v in (ev.get("insights") or {}).items()
        },
    }


def _compact_for_static(d: dict) -> dict:
    """Shrink the embedded payload of the static build (artifact size cap).

    The same match result appears both under a club's recommendations and a
    player's top clubs; store each once in ``D.m`` and reference it by index
    (the template re-hydrates the references). Repeated dimension explanation
    strings are interned in ``D.x`` the same way. Nothing is dropped.
    """
    table: list[dict] = []
    index: dict[str, int] = {}
    strings: list[str] = []
    sidx: dict[str, int] = {}

    def intern_str(t: str) -> int:
        if t not in sidx:
            sidx[t] = len(strings)
            strings.append(t)
        return sidx[t]

    def ref(r: dict) -> int:
        key = f"{r['player_id']}|{r['club_id']}|{r['position']}"
        if key not in index:
            r = dict(r)
            r["dimensions"] = [
                {**dim, "explanation": intern_str(dim.get("explanation") or "")}
                for dim in r.get("dimensions") or []
            ]
            index[key] = len(table)
            table.append(r)
        return index[key]

    for c in d["clubs"].values():
        c["recs"] = {pos: [ref(r) for r in rs] for pos, rs in c["recs"].items()}
    for p in d["players"].values():
        p["clubs"] = [ref(r) for r in p["clubs"]]
    d["mutual"] = [ref(r) for r in d["mutual"]]
    d["m"] = table
    d["x"] = strings
    return d


def build(out_path: Path, include_demo: bool = False) -> Path:
    data = json.dumps(_compact_for_static(export_data(include_demo)), ensure_ascii=False, default=str).replace(
        "</", "<\\/"
    )
    html = TEMPLATE.read_text(encoding="utf-8").replace("__DATA__", data)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html, encoding="utf-8")
    return out_path
