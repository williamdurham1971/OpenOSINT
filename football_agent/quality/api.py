"""FastAPI router. Mount with ``app.include_router(quality.api.router)``."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from . import conflicts as cf
from .staleness import report

router = APIRouter(prefix="/quality", tags=["quality"])


class ResolveBody(BaseModel):
    by: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    status: str = "resolved"
    evidence: list[str] = []


@router.get("/summary")
def summary(today: str | None = None, rows: bool = False) -> dict:
    try:
        ref = date.fromisoformat(today) if today else date.today()
    except ValueError as exc:
        raise HTTPException(422, "today must be YYYY-MM-DD") from exc
    rep = report(ref, include_rows=rows)
    items = cf.list_conflicts()
    rep["conflicts"] = {s: sum(c["status"] == s for c in items) for s in cf.STATUSES}
    return rep


@router.get("/conflicts")
def conflicts(status: str | None = None) -> list[dict]:
    if status and status not in cf.STATUSES:
        raise HTTPException(422, f"status must be one of {cf.STATUSES}")
    return cf.list_conflicts(status)


@router.post("/conflicts/{conflict_id}/resolve")
def resolve(conflict_id: str, body: ResolveBody) -> dict:
    try:
        return cf.resolve(conflict_id, by=body.by, reason=body.reason,
                          status=body.status, evidence=body.evidence)
    except KeyError as exc:
        raise HTTPException(404, f"unknown conflict {conflict_id}") from exc
    except cf.ConflictError as exc:
        raise HTTPException(422, str(exc)) from exc
