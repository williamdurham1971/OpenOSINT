"""FastAPI router for the CRM (mount with ``app.include_router(router)``)."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from .store import ConsentError, CrmStore

router = APIRouter(prefix="/crm", tags=["crm"])


def get_store() -> CrmStore:
    return CrmStore()


class ClientIn(BaseModel):
    representation_status: Optional[str] = None
    consent_signed_at: Optional[str] = None
    consent_scope: Optional[list[str]] = None
    consent_document_ref: Optional[str] = None
    fifa_licensed_agent_name: Optional[str] = None
    notes: Optional[str] = None


class StageIn(BaseModel):
    stage: str
    club_id: Optional[str] = None
    note: Optional[str] = None
    actor: Optional[str] = None


class ReportIn(BaseModel):
    happiness: Optional[int] = Field(None, ge=1, le=5)
    text: Optional[str] = None
    preferred_clubs: list[str] = []


class ShortlistIn(BaseModel):
    club_id: str
    name: str


class ItemIn(BaseModel):
    player_id: str
    position: Optional[str] = None
    note: Optional[str] = None
    rank: Optional[int] = None


def _call(fn, *a, **kw):
    s = get_store()
    try:
        return fn(s, *a, **kw)
    except ConsentError as e:
        raise HTTPException(403, str(e))
    except KeyError as e:
        raise HTTPException(404, str(e).strip("'\""))
    except ValueError as e:
        raise HTTPException(422, str(e))
    finally:
        s.close()


@router.get("/clients")
def list_clients(status: Optional[str] = None):
    return _call(lambda s: s.list_clients(status))


@router.get("/clients/{player_id}")
def get_client(player_id: str):
    c = _call(lambda s: s.get_client(player_id))
    if c is None:
        raise HTTPException(404, "not a client")
    return c


@router.put("/clients/{player_id}")
def put_client(player_id: str, body: ClientIn):
    return _call(lambda s: s.upsert_client(player_id, **body.model_dump()))


@router.post("/clients/{player_id}/events")
def add_event(player_id: str, body: StageIn):
    return _call(lambda s: s.add_event(player_id, **body.model_dump()))


@router.get("/clients/{player_id}/events")
def history(player_id: str):
    return _call(lambda s: s.history(player_id))


@router.post("/clients/{player_id}/self-reports")
def add_report(player_id: str, body: ReportIn):
    return _call(lambda s: s.add_self_report(player_id, **body.model_dump()))


@router.get("/clients/{player_id}/self-reports")
def reports(player_id: str):
    return _call(lambda s: s.self_reports(player_id))


@router.get("/clients/{player_id}/export")
def export(player_id: str):
    return _call(lambda s: s.export_player_data(player_id))


@router.delete("/clients/{player_id}")
def erase(player_id: str):
    return _call(lambda s: s.erase_player_data(player_id))


@router.get("/shortlists")
def shortlists(club_id: Optional[str] = None):
    return _call(lambda s: s.list_shortlists(club_id))


@router.post("/shortlists")
def create_shortlist(body: ShortlistIn):
    return _call(lambda s: s.create_shortlist(body.club_id, body.name))


@router.post("/shortlists/{shortlist_id}/items")
def add_item(shortlist_id: int, body: ItemIn):
    return _call(lambda s: s.add_to_shortlist(shortlist_id, **body.model_dump()))


@router.get("/shortlists/{shortlist_id}")
def get_shortlist(shortlist_id: int):
    sl = _call(lambda s: s.get_shortlist(shortlist_id))
    if sl is None:
        raise HTTPException(404, "no shortlist")
    return sl


@router.get("/dossier/player/{player_id}", response_class=HTMLResponse)
def player_dossier(player_id: str):
    from .dossier import player_dossier_html

    return HTMLResponse(_call(lambda s: player_dossier_html(player_id, store=s)))


@router.get("/dossier/shortlist/{shortlist_id}", response_class=HTMLResponse)
def shortlist_dossier(shortlist_id: int):
    from .dossier import shortlist_dossier_html

    return HTMLResponse(_call(lambda s: shortlist_dossier_html(s, shortlist_id)))
