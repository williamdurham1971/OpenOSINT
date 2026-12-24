"""Run the backtest: score every historical snapshot with the CURRENT engine weights and
compare against the deterministic outcome labels. Pure python (no numpy).

Every metric reports its own N. Metrics are null when they are undefined (e.g. a constant
feature, a label with a single class). Bootstrap CIs are seeded and therefore reproducible.
"""

from __future__ import annotations

import json
import math
import random
from datetime import date
from pathlib import Path
from typing import Any, Optional, Sequence

from ..matching import MatchEngine
from ..matching.weights import DEFAULT_WEIGHTS
from .outcomes import SUCCESS_THRESHOLD, label, league_table_rows
from .snapshot import MISSING_INPUTS, SnapshotError, build_snapshot

PKG = Path(__file__).resolve().parent.parent
DATA_DIR = PKG / "data" / "backtest" / "transfers"
REPORT_DIR = PKG / "reports"
SEED = 20261207
N_BOOT = 1000
DIMS = list(DEFAULT_WEIGHTS.as_dict().keys())


# ------------------------------------------------------------------ statistics
def _ranks(xs: Sequence[float]) -> list[float]:
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    ranks = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        avg = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    return ranks


def pearson(x: Sequence[float], y: Sequence[float]) -> Optional[float]:
    n = len(x)
    if n < 3:
        return None
    mx, my = sum(x) / n, sum(y) / n
    sxy = sum((a - mx) * (b - my) for a, b in zip(x, y))
    sxx = sum((a - mx) ** 2 for a in x)
    syy = sum((b - my) ** 2 for b in y)
    if sxx <= 0 or syy <= 0:
        return None
    return sxy / math.sqrt(sxx * syy)


def spearman(x: Sequence[float], y: Sequence[float]) -> Optional[float]:
    return pearson(_ranks(x), _ranks(y)) if len(x) >= 3 else None


def auc(scores: Sequence[float], labels: Sequence[bool]) -> Optional[float]:
    """Mann-Whitney AUC; ties count 0.5."""
    pos = [s for s, lab in zip(scores, labels) if lab]
    neg = [s for s, lab in zip(scores, labels) if not lab]
    if not pos or not neg:
        return None
    wins = sum(1.0 if p > q else 0.5 if p == q else 0.0 for p in pos for q in neg)
    return wins / (len(pos) * len(neg))


def bootstrap_ci(fn, *cols: Sequence[Any], n_boot: int = N_BOOT, seed: int = SEED):
    n = len(cols[0])
    if n < 3:
        return None
    rng = random.Random(seed)
    vals = []
    for _ in range(n_boot):
        idx = [rng.randrange(n) for _ in range(n)]
        v = fn(*[[c[i] for i in idx] for c in cols])
        if v is not None:
            vals.append(v)
    if len(vals) < n_boot * 0.5:
        return None
    vals.sort()
    return [round(vals[int(0.025 * len(vals))], 3), round(vals[int(0.975 * len(vals)) - 1], 3)]


def _r(v: Optional[float], nd: int = 3) -> Optional[float]:
    return None if v is None else round(v, nd)


# ------------------------------------------------------- logistic reweighting
def _fit_logistic(X: list[list[float]], y: list[int], l2: float = 1.0, iters: int = 3000,
                  lr: float = 0.1) -> list[float]:
    """L2-regularised logistic regression by batch gradient descent. Returns [b0, b1..]."""
    k = len(X[0]) if X else 0
    w = [0.0] * (k + 1)
    n = len(X)
    for _ in range(iters):
        g = [0.0] * (k + 1)
        for xi, yi in zip(X, y):
            z = w[0] + sum(a * b for a, b in zip(w[1:], xi))
            p = 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, z))))
            err = p - yi
            g[0] += err
            for j in range(k):
                g[j + 1] += err * xi[j]
        for j in range(k + 1):
            reg = l2 * w[j] if j else 0.0
            w[j] -= lr * (g[j] + reg) / n
    return w


def _standardise(cols: dict[str, list[float]]):
    stats = {}
    for k, v in cols.items():
        m = sum(v) / len(v)
        sd = math.sqrt(sum((a - m) ** 2 for a in v) / len(v))
        stats[k] = (m, sd)
    return stats


def reweighting(rows: list[dict[str, Any]]) -> dict[str, Any]:
    data = [r for r in rows if r["season1_success"] is not None]
    n = len(data)
    y = [int(r["season1_success"]) for r in data]
    out: dict[str, Any] = {
        "n": n,
        "method": (
            "L2-regularised (lambda=1) logistic regression on standardised dimension scores, "
            "pure-python gradient descent. Constant dimensions are dropped. Data-preferred "
            "weights = positive coefficients rescaled to raw score units and normalised to "
            "sum 1 (negative coefficients -> 0)."
        ),
        "warning": (
            f"OVERFITTING WARNING: N={n} labelled transfers for up to {len(DIMS)} features. "
            "These weights are descriptive only, have very wide uncertainty and must NOT be "
            "copied into matching/weights.py."
        ),
    }
    if n < 8 or len(set(y)) < 2:
        out["skipped"] = "too few labelled records or a single outcome class"
        return out
    cols = {d: [r["dims"][d] for r in data] for d in DIMS}
    st = _standardise(cols)
    used = [d for d in DIMS if st[d][1] > 1e-9]
    out["dropped_constant_dimensions"] = [d for d in DIMS if d not in used]
    if not used:
        out["skipped"] = "every dimension is constant on the labelled set"
        return out

    def mat(idx):
        return [[(cols[d][i] - st[d][0]) / st[d][1] for d in used] for i in idx]

    w = _fit_logistic(mat(range(n)), y)
    raw = {d: max(0.0, w[j + 1] / st[d][1]) for j, d in enumerate(used)}
    tot = sum(raw.values())
    out["coefficients_standardised"] = {d: round(w[j + 1], 3) for j, d in enumerate(used)}
    out["data_preferred_weights"] = (
        {d: round(raw.get(d, 0.0) / tot, 3) for d in DIMS} if tot > 0 else None
    )
    out["current_weights"] = DEFAULT_WEIGHTS.as_dict()
    # leave-one-out predictions (standardisation uses the full set; documented small leak)
    loo = []
    for i in range(n):
        tr = [j for j in range(n) if j != i]
        wi = _fit_logistic(mat(tr), [y[j] for j in tr], iters=1500)
        xi = mat([i])[0]
        loo.append(wi[0] + sum(a * b for a, b in zip(wi[1:], xi)))
    out["loo_auc_reweighted"] = _r(auc(loo, [bool(v) for v in y]))
    out["auc_current_engine_same_rows"] = _r(auc([r["total"] for r in data], [bool(v) for v in y]))
    out["loo_note"] = (
        "Feature standardisation is computed on all rows before LOO (a minor leak that slightly "
        "flatters the LOO AUC)."
    )
    return out


# ------------------------------------------------------------------- pipeline
def load_records(data_dir: Path = DATA_DIR) -> list[dict[str, Any]]:
    recs = []
    for f in sorted(Path(data_dir).glob("*.json")):
        recs.append(json.loads(f.read_text(encoding="utf-8")))
    return recs


def score_records(records: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    engine = MatchEngine(clubs={}, players={})
    rows, skipped = [], []
    for rec in records:
        try:
            snap = build_snapshot(rec)
        except SnapshotError as exc:
            skipped.append(str(exc))
            continue
        res = engine.score(snap.player, snap.club, position=snap.position)
        oc = label(rec)
        rows.append(
            {
                "transfer_id": snap.transfer_id,
                "to_league": rec.get("to_league"),
                "total": res.total,
                "dims": {d.key: round(d.score, 2) for d in res.dimensions},
                "coverage": {d.key: round(d.data_coverage, 2) for d in res.dimensions},
                "lookahead_violation": snap.lookahead_violation,
                "minutes_share": oc.minutes_share,
                "apps_share": oc.apps_share,
                "season1_success": oc.season1_success,
                "early_exit": oc.early_exit,
                "prior_minutes": snap.player.stats.minutes,
                "record_confidence": (rec.get("data_quality") or {}).get("confidence"),
            }
        )
    return rows, skipped


def _buckets(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    lab = sorted((r for r in rows if r["season1_success"] is not None), key=lambda r: r["total"])
    n = len(lab)
    if n == 0:
        return []
    k = 5 if n >= 25 else 3
    out = []
    for b in range(k):
        part = lab[b * n // k:(b + 1) * n // k]
        if not part:
            continue
        s = sum(1 for r in part if r["season1_success"])
        out.append({"bucket": b + 1, "of": k, "score_min": part[0]["total"],
                    "score_max": part[-1]["total"], "n": len(part), "successes": s,
                    "success_rate": round(s / len(part), 3)})
    return out


def evaluate(records: list[dict[str, Any]]) -> dict[str, Any]:
    rows, skipped = score_records(records)
    ms = [r for r in rows if r["minutes_share"] is not None]
    ap = [r for r in rows if r["apps_share"] is not None]
    lab = [r for r in rows if r["season1_success"] is not None]
    ex = [r for r in rows if r["early_exit"] is not None]

    pm = [r for r in lab if r["prior_minutes"] is not None]

    def corr_block(sub, key):
        x = [r["total"] for r in sub]
        y = [r[key] for r in sub]
        return {"n": len(sub), "spearman": _r(spearman(x, y)),
                "ci95": bootstrap_ci(spearman, x, y)}

    def auc_block(sub, key):
        x = [r["total"] for r in sub]
        y = [bool(r[key]) for r in sub]
        return {"n": len(sub), "positives": sum(y), "auc": _r(auc(x, y)),
                "ci95": bootstrap_ci(auc, x, y)}

    per_dim = {}
    for d in DIMS:
        vals = [r["dims"][d] for r in rows]
        per_dim[d] = {
            "weight": getattr(DEFAULT_WEIGHTS, d),
            "neutral_default_count": sum(1 for r in rows if r["coverage"][d] == 0),
            "distinct_values": len(set(vals)),
            "mean_coverage": _r(sum(r["coverage"][d] for r in rows) / len(rows)) if rows else None,
            "spearman_vs_minutes_share": {
                "n": len(ms),
                "value": _r(spearman([r["dims"][d] for r in ms], [r["minutes_share"] for r in ms])),
            },
            "auc_season1_success": {
                "n": len(lab),
                "value": _r(auc([r["dims"][d] for r in lab], [r["season1_success"] for r in lab])),
            },
        }
    return {
        "generated": date.today().isoformat(),
        "seed": SEED,
        "n_bootstrap": N_BOOT,
        "n_records": len(records),
        "n_scored": len(rows),
        "skipped": skipped,
        "lookahead_violations": sum(1 for r in rows if r["lookahead_violation"]),
        "label_coverage": {
            "minutes_share": len(ms), "apps_share": len(ap),
            "season1_success": len(lab), "early_exit": len(ex),
        },
        "success_threshold": SUCCESS_THRESHOLD,
        "league_games_table": league_table_rows(),
        "missing_engine_inputs": MISSING_INPUTS,
        "current_weights": DEFAULT_WEIGHTS.as_dict(),
        "metrics": {
            "spearman_total_vs_minutes_share": corr_block(ms, "minutes_share"),
            "spearman_total_vs_apps_share_exploratory": corr_block(ap, "apps_share"),
            "auc_season1_success": auc_block(lab, "season1_success"),
            "auc_early_exit_inverse": {
                **auc_block(ex, "early_exit"),
                "note": "AUC of total for predicting early exit; <0.5 means higher scores exit less.",
            },
            "success_by_bucket": _buckets(rows),
            "sensitivity": {
                "auc_season1_success_minutes_known_only": auc_block(
                    [r for r in lab if r["minutes_share"] is not None], "season1_success"),
                "naive_baseline_prior_minutes": {
                    "n": len(pm),
                    "auc_prior_minutes": _r(auc([r["prior_minutes"] for r in pm],
                                                [r["season1_success"] for r in pm])),
                    "auc_engine_same_rows": _r(auc([r["total"] for r in pm],
                                                   [r["season1_success"] for r in pm])),
                    "engine_minus_baseline_ci95": bootstrap_ci(
                        lambda t, m, y: None if auc(t, y) is None else auc(t, y) - auc(m, y),
                        [r["total"] for r in pm], [r["prior_minutes"] for r in pm],
                        [r["season1_success"] for r in pm]),
                    "note": "Baseline = last season's league minutes alone. The engine adds value "
                            "only if it clearly beats this number.",
                },
                "auc_early_exit_total_without_financial": {
                    "n": len(ex),
                    "auc": _r(auc([r["total"] - DEFAULT_WEIGHTS.financial * r["dims"]["financial"]
                                   for r in ex], [bool(r["early_exit"]) for r in ex])),
                    "note": "Removes the fee-disclosure-driven financial term; if the early-exit "
                            "AUC moves toward 0.5 the 'signal' is a fee-disclosure confound.",
                },
            },
        },
        "per_dimension": per_dim,
        "reweighting": reweighting(rows),
        "rows": rows,
    }


# ------------------------------------------------------------------- reports
def _fmt(v: Any) -> str:
    return "n/a" if v is None else str(v)


def _tr_summary(res: dict[str, Any]) -> list[str]:
    m = res["metrics"]
    sp, au = m["spearman_total_vs_minutes_share"], m["auc_season1_success"]
    nb = m["sensitivity"]["naive_baseline_prior_minutes"]
    signal = bool(au["ci95"] and au["ci95"][0] > 0.5)
    deg = [d for d, v in res["per_dimension"].items() if v["distinct_values"] <= 1]
    return [
        "## Yönetici özeti (Türkçe)",
        "",
        f"- {res['n_records']} gerçek, kaynaklı tarihi transfer kaydı motorla puanlandı "
        f"({res['n_scored']} puanlandı). Motor ağırlıkları DEĞİŞTİRİLMEDİ.",
        f"- İlk sezon lig dakikası {res['label_coverage']['minutes_share']} kayıtta var; 'ilk sezon başarısı' etiketi "
        f"{au['n']} kayıtta belirlenebildi.",
        f"- Motor toplam puanı ile dakika payı arasındaki Spearman korelasyonu: "
        f"{_fmt(sp['spearman'])} (N={sp['n']}, %95 GA {_fmt(sp['ci95'])}).",
        f"- 'İlk sezon başarısı' için AUC: {_fmt(au['auc'])} (N={au['n']}, %95 GA "
        f"{_fmt(au['ci95'])}). 0.5 = yazı-tura.",
        ("- Güven aralığının altı 0.5'in üstünde: zayıf bir sinyal var, güçlü öngörü değil. "
         "Örneklem ücrete göre seçilmiş büyük transferlerdir; genellenemez." if signal else
         "- Güven aralığı 0.5'i içeriyor; bu veriyle motorun öngörü gücü KANITLANAMAZ ve ÇÜRÜTÜLEMEZ."),
        f"- Basit kıyas: yalnızca geçen sezonun lig dakikasıyla tahmin AUC {_fmt(nb['auc_prior_minutes'])}, "
        f"motor aynı kayıtlarda {_fmt(nb['auc_engine_same_rows'])} (N={nb['n']}, fark %95 GA "
        f"{_fmt(nb['engine_minus_baseline_ci95'])}). Motor bu kıyası açıkça geçmedikçe "
        "karmaşıklığının değer kattığı söylenemez.",
        f"- Tarihsel kayıtlarda olmayan girdiler yüzünden bazı boyutlar sabit/nötr kaldı: "
        f"{', '.join(deg) or 'yok'}. Mental profil hiçbir kayıtta yok.",
        "- Veriden öğrenilen 'tercih edilen ağırlıklar' sadece bilgi amaçlıdır; küçük N "
        "nedeniyle aşırı uyum (overfitting) riski yüksektir, uygulanmamalıdır.",
        "",
    ]


def to_markdown(res: dict[str, Any]) -> str:
    m = res["metrics"]
    L = ["# MatchEngine backtest (retrospective, historical transfers)", ""]
    L += _tr_summary(res)
    L += [
        "## Methodology",
        "",
        "1. Each sourced record in `data/backtest/transfers/` is converted by "
        "`backtest/snapshot.py` into a `Player` + `Club` that holds only pre-transfer "
        "knowledge. The destination club gets one positional need at the player's position "
        "with budget = actual fee (priority high only with sourced need evidence).",
        "2. The unchanged engine (current weights) scores each snapshot at that position.",
        "3. `backtest/outcomes.py` labels outcomes deterministically: `season1_success` = "
        f"season-1 league minutes >= {int(SUCCESS_THRESHOLD * 100)}% of available league "
        "minutes AND not loaned out within 12 months (loaned out => failure); "
        "`minutes_share` = continuous; `early_exit` = left within 24 months. Nothing is imputed.",
        f"4. Spearman, Mann-Whitney AUC, buckets, per-dimension metrics; bootstrap 95% "
        f"percentile CIs ({res['n_bootstrap']} resamples, seed {res['seed']}).",
        "",
        "### League length table (available minutes = games x 90)",
        "",
        "| league | season | games | minutes |",
        "|---|---|---|---|",
    ]
    for r in res["league_games_table"]:
        L.append(f"| {r['league']} | {r['season']} | {_fmt(r['games'])} | "
                 f"{_fmt(r['available_minutes'])} |")
    lc = res["label_coverage"]
    L += [
        "",
        "## Data coverage",
        "",
        f"- records: {res['n_records']}, scored: {res['n_scored']}, skipped: "
        f"{len(res['skipped'])}, look-ahead guard triggered: {res['lookahead_violations']}",
        f"- with minutes_share: {lc['minutes_share']}; with apps_share: {lc['apps_share']}; "
        f"with season1_success: {lc['season1_success']}; with early_exit: {lc['early_exit']}",
        "",
        "## Results",
        "",
        "| metric | N | value | 95% CI |",
        "|---|---|---|---|",
    ]
    for name, key, vk in [
        ("Spearman(total, minutes share)", "spearman_total_vs_minutes_share", "spearman"),
        ("Spearman(total, apps share) [exploratory]",
         "spearman_total_vs_apps_share_exploratory", "spearman"),
        ("AUC season1_success", "auc_season1_success", "auc"),
        ("AUC early_exit", "auc_early_exit_inverse", "auc"),
    ]:
        b = m[key]
        L.append(f"| {name} | {b['n']} | {_fmt(b[vk])} | {_fmt(b['ci95'])} |")
    sens = m.get("sensitivity") or {}
    if sens:
        mk = sens["auc_season1_success_minutes_known_only"]
        ef = sens["auc_early_exit_total_without_financial"]
        nb = sens["naive_baseline_prior_minutes"]
        L += ["", "### Sensitivity (adversarial review)", "",
              f"- Naive baseline (last season's league minutes only): AUC "
              f"{_fmt(nb['auc_prior_minutes'])} vs engine {_fmt(nb['auc_engine_same_rows'])} on the "
              f"same {nb['n']} rows; difference 95% CI {_fmt(nb['engine_minus_baseline_ci95'])}.",
              f"- AUC season1_success on minutes-known rows only (loan-outs with unknown "
              f"minutes excluded): {_fmt(mk['auc'])} (N={mk['n']}, positives={mk['positives']}, "
              f"95% CI {_fmt(mk['ci95'])}). If this differs from the headline "
              f"AUC, the headline depends on label construction.",
              f"- AUC early_exit with the financial term removed: {_fmt(ef['auc'])} "
              f"(N={ef['n']}). The headline early-exit AUC is driven largely by the "
              f"fee-disclosed flag and cultural_fit, so it should not be read as the engine "
              f"predicting retention."]
    L += ["", "### Success rate by engine-score bucket (labelled rows only)", "",
          "| bucket | score range | N | successes | rate |", "|---|---|---|---|---|"]
    for b in m["success_by_bucket"]:
        L.append(f"| {b['bucket']}/{b['of']} | {b['score_min']}-{b['score_max']} | {b['n']} | "
                 f"{b['successes']} | {b['success_rate']} |")
    L += ["", "### Per dimension", "",
          "| dimension | weight | neutral defaults | distinct values | mean coverage | "
          "Spearman vs minutes (N) | AUC success (N) |",
          "|---|---|---|---|---|---|---|"]
    for d, v in res["per_dimension"].items():
        s, a = v["spearman_vs_minutes_share"], v["auc_season1_success"]
        L.append(f"| {d} | {v['weight']} | {v['neutral_default_count']}/{res['n_scored']} | "
                 f"{v['distinct_values']} | {_fmt(v['mean_coverage'])} | {_fmt(s['value'])} "
                 f"({s['n']}) | {_fmt(a['value'])} ({a['n']}) |")
    rw = res["reweighting"]
    L += ["", "### Data-preferred weights (NOT applied)", "", f"> {rw['warning']}", "",
          rw["method"], ""]
    if "skipped" in rw:
        L.append(f"Skipped: {rw['skipped']}.")
    else:
        L += ["| dimension | current | data-preferred |", "|---|---|---|"]
        pref = rw.get("data_preferred_weights") or {}
        for d in DIMS:
            L.append(f"| {d} | {rw['current_weights'][d]} | {_fmt(pref.get(d))} |")
        L += ["", f"- dropped constant dimensions: {', '.join(rw['dropped_constant_dimensions']) or 'none'}",
              f"- LOO AUC (reweighted): {_fmt(rw['loo_auc_reweighted'])} vs current engine AUC on "
              f"same rows: {_fmt(rw['auc_current_engine_same_rows'])} (N={rw['n']})",
              f"- {rw['loo_note']}"]
    L += ["", "## Engine inputs missing historically and how each dimension degrades", ""]
    for k, v in res["missing_engine_inputs"].items():
        L.append(f"- **{k}**: {v}")
    L += [
        "",
        "## Limitations",
        "",
        "- **Small N.** Few records carry season-1 league minutes; CIs are wide and most "
        "results are compatible with no signal at all.",
        "- **Selection bias.** Records are well-known, mostly big-fee moves chosen by research "
        "agents, not a random sample of transfers; failures that never made headlines are "
        "under-represented, and minutes are more often reported for successes.",
        "- **Retrospective destination context.** Coach, formation and need evidence were "
        "researched years later; some fields may be coloured by hindsight even though "
        "`replacing_player` is deliberately ignored.",
        "- **Look-ahead risk.** Pre-transfer stats are guarded by season order, but fee and "
        "style tags may still be described with knowledge of later events.",
        "- **Degenerate dimensions.** Financial uses budget = actual fee, mental is always "
        "neutral; see `distinct_values` above: dimensions with 1-2 distinct values carry no "
        "ranking signal. In practice the variance of the total comes mostly from cultural_fit, "
        "financial (fee disclosed or not) and age_contract, not from tactical/need/stats.",
        "- **Need is tautological.** Every snapshot gets a need at the player's own position "
        "with budget = fee, because the transfer happened. There are no counterfactual "
        "(not-bought) pairs, so the backtest cannot test whether the engine picks the right "
        "player for a club, only whether it ranks completed moves by outcome.",
        "- **Look-ahead guard is narrow.** 'look-ahead guard triggered: 0' only checks season "
        "order of pre-transfer stats; it does not audit hindsight in style tags, coach or need "
        "evidence.",
        "- **Label asymmetry.** A loan-out counts as failure even when minutes are unknown, but "
        "a success needs known minutes. See the sensitivity block: the success AUC moves a lot "
        "depending on which failures are included.",
        "- **Outcome definition.** Minutes share ignores injuries suffered after the move and "
        "cup/European minutes; a 50% threshold is a convention, not a law.",
        "",
    ]
    return "\n".join(L)


def write_reports(res: dict[str, Any], out_dir: Path = REPORT_DIR) -> tuple[Path, Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    jp, mp = out_dir / "backtest.json", out_dir / "backtest.md"
    jp.write_text(json.dumps(res, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    mp.write_text(to_markdown(res), encoding="utf-8")
    return jp, mp


def main(data_dir: Path = DATA_DIR, out_dir: Path = REPORT_DIR) -> dict[str, Any]:
    res = evaluate(load_records(data_dir))
    write_reports(res, out_dir)
    return res


if __name__ == "__main__":  # pragma: no cover
    r = main()
    print(json.dumps(r["metrics"], indent=2))
