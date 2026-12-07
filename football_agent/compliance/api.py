"""FastAPI router: compliance checks. Mount with ``app.include_router(router)``.
NOT LEGAL ADVICE."""

from __future__ import annotations

from typing import Any, Literal, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..commission import quote as make_quote
from .checks import check_bonus_plan, check_representation, run_all
from .rules import load_rules

router = APIRouter(prefix="/compliance", tags=["compliance"])

Payer = Optional[Literal["player", "engaging_club", "releasing_club"]]


class CommissionIn(BaseModel):
    transfer_fee_eur_m: float = 0.0
    gross_annual_salary_eur_m: float
    contract_years: int = 4
    payer_of_transfer_component: Payer = None


class BonusIn(BaseModel):
    mode: Literal["bonus", "fee_rebate"] = "bonus"
    economics: dict[str, Any] = {}
    client: Optional[dict[str, Any]] = None


class RepresentationIn(BaseModel):
    client: dict[str, Any]
    deal: dict[str, Any] = {}


@router.get("/rules")
def rules() -> list[dict]:
    return [r.to_dict() for r in load_rules().values()]


@router.get("/model")
def model() -> dict:
    return run_all()


@router.post("/commission")
def commission(body: CommissionIn) -> dict:
    try:
        q = make_quote(body.transfer_fee_eur_m, body.gross_annual_salary_eur_m, body.contract_years)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return run_all(quote=q, payer_of_transfer_component=body.payer_of_transfer_component)


@router.post("/bonus")
def bonus(body: BonusIn) -> dict:
    return check_bonus_plan({"mode": body.mode, "economics": body.economics}, body.client)


@router.post("/representation")
def representation(body: RepresentationIn) -> list[dict]:
    return [f.to_dict() for f in check_representation(body.client, body.deal)]
