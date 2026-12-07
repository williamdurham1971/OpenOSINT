"""FastAPI router. Mount with ``app.include_router(football_agent.backtest.api.router)``.

Serves the last generated ``reports/backtest.json`` (run ``backtest`` to regenerate)."""

from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException

from . import run

router = APIRouter(prefix="/backtest", tags=["backtest"])


@router.get("/summary")
def summary(rows: bool = False) -> dict:
    path = run.REPORT_DIR / "backtest.json"
    if not path.exists():
        raise HTTPException(404, "backtest.json not generated yet; run the backtest command")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not rows:
        data.pop("rows", None)
    return data
