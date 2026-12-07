"""Independent checks of backtest statistics (adversarial review)."""

import random

from football_agent.backtest.run import auc, spearman


def _ranks(v):
    return [sum(b < a for b in v) + (sum(b == a for b in v) + 1) / 2 for a in v]


def _pearson(a, b):
    n = len(a)
    ma, mb = sum(a) / n, sum(b) / n
    num = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    den = (sum((x - ma) ** 2 for x in a) * sum((y - mb) ** 2 for y in b)) ** 0.5
    return num / den


def test_spearman_matches_bruteforce_with_ties():
    rng = random.Random(1)
    for _ in range(50):
        x = [rng.randint(0, 5) for _ in range(15)]
        y = [rng.random() for _ in range(15)]
        if len(set(x)) < 2:
            continue
        assert abs(spearman(x, y) - _pearson(_ranks(x), _ranks(y))) < 1e-9


def test_auc_matches_rank_sum_formula():
    rng = random.Random(2)
    for _ in range(50):
        s = [rng.randint(0, 6) for _ in range(20)]
        lab = [rng.random() < 0.4 for _ in range(20)]
        n1 = sum(lab)
        n0 = len(lab) - n1
        if not n1 or not n0:
            continue
        r = _ranks(s)
        u = sum(r[i] for i in range(20) if lab[i]) - n1 * (n1 + 1) / 2
        assert abs(auc(s, lab) - u / (n1 * n0)) < 1e-9
