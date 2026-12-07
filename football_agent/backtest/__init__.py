"""Retrospective backtest of the MatchEngine against sourced historical transfers.

* ``snapshot``  - historical record -> (Player, Club) holding ONLY pre-transfer knowledge
* ``outcomes``  - deterministic success labels (documented, league-length aware)
* ``run``       - metrics (Spearman, AUC, buckets, per-dimension, LOO reweighting, bootstrap)
* ``cli_hooks`` - ``backtest`` CLI command; ``api`` - ``GET /backtest/summary``

Nothing here changes engine weights; the reweighting is reported, never applied.
"""
