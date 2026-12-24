# MatchEngine backtest (retrospective, historical transfers)

## Yönetici özeti (Türkçe)

- 162 gerçek, kaynaklı tarihi transfer kaydı motorla puanlandı (162 puanlandı). Motor ağırlıkları DEĞİŞTİRİLMEDİ.
- İlk sezon lig dakikası 154 kayıtta var; 'ilk sezon başarısı' etiketi 117 kayıtta belirlenebildi.
- Motor toplam puanı ile dakika payı arasındaki Spearman korelasyonu: 0.153 (N=154, %95 GA [0.001, 0.297]).
- 'İlk sezon başarısı' için AUC: 0.607 (N=117, %95 GA [0.508, 0.713]). 0.5 = yazı-tura.
- Güven aralığının altı 0.5'in üstünde: zayıf bir sinyal var, güçlü öngörü değil. Örneklem ücrete göre seçilmiş büyük transferlerdir; genellenemez.
- Basit kıyas: yalnızca geçen sezonun lig dakikasıyla tahmin AUC 0.628, motor aynı kayıtlarda 0.602 (N=83, fark %95 GA [-0.121, 0.066]). Motor bu kıyası açıkça geçmedikçe karmaşıklığının değer kattığı söylenemez.
- Tarihsel kayıtlarda olmayan girdiler yüzünden bazı boyutlar sabit/nötr kaldı: tactical_fit, injury_risk, mental_chemistry. Mental profil hiçbir kayıtta yok.
- Veriden öğrenilen 'tercih edilen ağırlıklar' sadece bilgi amaçlıdır; küçük N nedeniyle aşırı uyum (overfitting) riski yüksektir, uygulanmamalıdır.

## Methodology

1. Each sourced record in `data/backtest/transfers/` is converted by `backtest/snapshot.py` into a `Player` + `Club` that holds only pre-transfer knowledge. The destination club gets one positional need at the player's position with budget = actual fee (priority high only with sourced need evidence).
2. The unchanged engine (current weights) scores each snapshot at that position.
3. `backtest/outcomes.py` labels outcomes deterministically: `season1_success` = season-1 league minutes >= 50% of available league minutes AND not loaned out within 12 months (loaned out => failure); `minutes_share` = continuous; `early_exit` = left within 24 months. Nothing is imputed.
4. Spearman, Mann-Whitney AUC, buckets, per-dimension metrics; bootstrap 95% percentile CIs (1000 resamples, seed 20261207).

### League length table (available minutes = games x 90)

| league | season | games | minutes |
|---|---|---|---|
| premier league | all (2021-2023) | 38 | 3420 |
| la liga | all (2021-2023) | 38 | 3420 |
| serie a | all (2021-2023) | 38 | 3420 |
| bundesliga | all (2021-2023) | 34 | 3060 |
| ligue 1 | 2021/22 | 38 | 3420 |
| ligue 1 | 2022/23 | 38 | 3420 |
| ligue 1 | 2023/24 | 34 | 3060 |
| eredivisie | all (2021-2023) | 34 | 3060 |
| primeira liga | all (2021-2023) | 34 | 3060 |
| süper lig | 2021/22 | 38 | 3420 |
| süper lig | 2022/23 | n/a | n/a |
| süper lig | 2023/24 | 38 | 3420 |

## Data coverage

- records: 162, scored: 162, skipped: 0, look-ahead guard triggered: 0
- with minutes_share: 154; with apps_share: 160; with season1_success: 117; with early_exit: 131

## Results

| metric | N | value | 95% CI |
|---|---|---|---|
| Spearman(total, minutes share) | 154 | 0.153 | [0.001, 0.297] |
| Spearman(total, apps share) [exploratory] | 160 | -0.008 | [-0.159, 0.147] |
| AUC season1_success | 117 | 0.607 | [0.508, 0.713] |
| AUC early_exit | 131 | 0.377 | [0.277, 0.484] |

### Sensitivity (adversarial review)

- Naive baseline (last season's league minutes only): AUC 0.628 vs engine 0.602 on the same 83 rows; difference 95% CI [-0.121, 0.066].
- AUC season1_success on minutes-known rows only (loan-outs with unknown minutes excluded): 0.607 (N=117, positives=63, 95% CI [0.508, 0.713]). If this differs from the headline AUC, the headline depends on label construction.
- AUC early_exit with the financial term removed: 0.415 (N=131). The headline early-exit AUC is driven largely by the fee-disclosed flag and cultural_fit, so it should not be read as the engine predicting retention.

### Success rate by engine-score bucket (labelled rows only)

| bucket | score range | N | successes | rate |
|---|---|---|---|---|
| 1/5 | 55.5-65.0 | 23 | 8 | 0.348 |
| 2/5 | 65.2-68.2 | 23 | 13 | 0.565 |
| 3/5 | 68.8-72.1 | 24 | 12 | 0.5 |
| 4/5 | 72.5-74.8 | 23 | 14 | 0.609 |
| 5/5 | 75.1-80.8 | 24 | 16 | 0.667 |

### Per dimension

| dimension | weight | neutral defaults | distinct values | mean coverage | Spearman vs minutes (N) | AUC success (N) |
|---|---|---|---|---|---|---|
| need_fit | 0.2 | 0/162 | 2 | 0.9 | -0.053 (154) | 0.492 (117) |
| statistical_fit | 0.2 | 49/162 | 81 | 0.343 | 0.259 (154) | 0.621 (117) |
| tactical_fit | 0.15 | 115/162 | 1 | 0.167 | n/a (154) | 0.5 (117) |
| financial | 0.15 | 13/162 | 3 | 0.552 | -0.076 (154) | 0.473 (117) |
| age_contract | 0.05 | 41/162 | 3 | 0.373 | 0.018 (154) | 0.537 (117) |
| injury_risk | 0.08 | 0/162 | 1 | 0.693 | n/a (154) | 0.5 (117) |
| mental_chemistry | 0.1 | 162/162 | 1 | 0.0 | n/a (154) | 0.5 (117) |
| cultural_fit | 0.07 | 1/162 | 53 | 0.662 | -0.192 (154) | 0.466 (117) |

### Data-preferred weights (NOT applied)

> OVERFITTING WARNING: N=117 labelled transfers for up to 8 features. These weights are descriptive only, have very wide uncertainty and must NOT be copied into matching/weights.py.

L2-regularised (lambda=1) logistic regression on standardised dimension scores, pure-python gradient descent. Constant dimensions are dropped. Data-preferred weights = positive coefficients rescaled to raw score units and normalised to sum 1 (negative coefficients -> 0).

| dimension | current | data-preferred |
|---|---|---|
| need_fit | 0.2 | 0.0 |
| statistical_fit | 0.2 | 0.461 |
| tactical_fit | 0.15 | 0.0 |
| financial | 0.15 | 0.0 |
| age_contract | 0.05 | 0.539 |
| injury_risk | 0.08 | 0.0 |
| mental_chemistry | 0.1 | 0.0 |
| cultural_fit | 0.07 | 0.0 |

- dropped constant dimensions: tactical_fit, injury_risk, mental_chemistry
- LOO AUC (reweighted): 0.54 vs current engine AUC on same rows: 0.607 (N=117)
- Feature standardisation is computed on all rows before LOO (a minor leak that slightly flatters the LOO AUC).

## Engine inputs missing historically and how each dimension degrades

- **club.position_benchmarks**: statistical_fit cannot compare to club per-90 benchmarks; attackers/creative mids fall back to a generic positional G+A/90 anchor, defenders/GK to a minutes proxy.
- **club.squad (incumbents)**: no incumbent comparison in statistical_fit; need_fit cannot inspect depth.
- **club.playing_style / principles / club_character**: tactical_fit only sees coach style_keywords + formation (null in most records); mental_chemistry has no club environment signal.
- **club.ucl pot (spending tier)**: spending_tier() falls back to 4; no weaker-league stat discount is applied.
- **club.transfer_policy / injury_management_reputation / languages**: age_contract uses the generic prime-age curve; injury_risk has no club modifier.
- **player.mental_profile**: mental_chemistry is ALWAYS the neutral 55 (coverage 0).
- **player.contract_until (with the seller)**: age_contract and financial lose the contract-leverage term.
- **player.injury_history (itemised)**: only an aggregate days figure where sourced; otherwise 'no documented injuries' = 80.
- **player.wage_eur_m_net**: null in almost every record; financial uses the fee only.
- **need.budget_eur_m**: set to the ACTUAL fee paid (the only budget evidence). This makes financial nearly degenerate: fee known -> 85, fee unknown -> neutral 50. It measures fee-disclosure, not affordability.

## Limitations

- **Small N.** Few records carry season-1 league minutes; CIs are wide and most results are compatible with no signal at all.
- **Selection bias.** Records are well-known, mostly big-fee moves chosen by research agents, not a random sample of transfers; failures that never made headlines are under-represented, and minutes are more often reported for successes.
- **Retrospective destination context.** Coach, formation and need evidence were researched years later; some fields may be coloured by hindsight even though `replacing_player` is deliberately ignored.
- **Look-ahead risk.** Pre-transfer stats are guarded by season order, but fee and style tags may still be described with knowledge of later events.
- **Degenerate dimensions.** Financial uses budget = actual fee, mental is always neutral; see `distinct_values` above: dimensions with 1-2 distinct values carry no ranking signal. In practice the variance of the total comes mostly from cultural_fit, financial (fee disclosed or not) and age_contract, not from tactical/need/stats.
- **Need is tautological.** Every snapshot gets a need at the player's own position with budget = fee, because the transfer happened. There are no counterfactual (not-bought) pairs, so the backtest cannot test whether the engine picks the right player for a club, only whether it ranks completed moves by outcome.
- **Look-ahead guard is narrow.** 'look-ahead guard triggered: 0' only checks season order of pre-transfer stats; it does not audit hindsight in style tags, coach or need evidence.
- **Label asymmetry.** A loan-out counts as failure even when minutes are unknown, but a success needs known minutes. See the sensitivity block: the success AUC moves a lot depending on which failures are included.
- **Outcome definition.** Minutes share ignores injuries suffered after the move and cup/European minutes; a 50% threshold is a convention, not a law.
