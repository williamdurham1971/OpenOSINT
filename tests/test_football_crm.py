import json
import sqlite3

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from football_agent.crm import api as crm_api
from football_agent.crm import cli_hooks
from football_agent.crm.dossier import player_dossier_html, shortlist_dossier_html
from football_agent.crm.store import ConsentError, CrmStore, default_db_path

PID = "aaron_zehnter"
PID2 = "abakar_sylla"
CLUB = "aek_athens"


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = tmp_path / "crm.sqlite3"
    monkeypatch.setenv("FOOTBALL_AGENT_DB", str(p))
    return p


@pytest.fixture
def store(db):
    s = CrmStore(db)
    yield s
    s.close()


def test_default_path_env_and_repo_guard(db, tmp_path):
    assert default_db_path() == db
    with pytest.raises(ValueError):
        CrmStore(__file__ + ".sqlite3")


def test_migrations_idempotent(db):
    s = CrmStore(db)
    assert s.schema_version == 1
    s.close()
    assert CrmStore(db).schema_version == 1


def test_client_and_unknown_player(store):
    c = store.upsert_client(PID, notes="x")
    assert c["representation_status"] == "prospect"
    assert store.set_status(PID, "contacted")["representation_status"] == "contacted"
    with pytest.raises(KeyError):
        store.upsert_client("not_a_real_player_xyz")
    with pytest.raises(ValueError):
        store.set_status(PID, "bogus")
    with pytest.raises(ConsentError):
        store.upsert_client(PID, consent_scope=["self_report"])


def test_pipeline_append_only(store):
    store.add_event(PID, "identified", club_id=CLUB)
    store.add_event(PID, "contacted", club_id=CLUB, actor="me")
    assert [e["stage"] for e in store.history(PID)] == ["identified", "contacted"]
    assert store.current_stages(PID)[CLUB] == "contacted"
    with pytest.raises(sqlite3.DatabaseError):
        store.conn.execute("UPDATE pipeline_events SET stage='signed'")
    with pytest.raises(ValueError):
        store.add_event(PID, "nope")


def test_self_report_requires_consent(store):
    store.upsert_client(PID)
    with pytest.raises(ConsentError):
        store.add_self_report(PID, happiness=3)
    store.upsert_client(PID, consent_signed_at="2026-12-01", consent_scope=["preferences"])
    with pytest.raises(ConsentError):
        store.add_self_report(PID, happiness=3)
    store.upsert_client(PID, consent_scope=["self_report"], representation_status="represented")
    r = store.add_self_report(PID, happiness=4, text="ok", preferred_clubs=["AEK"])
    assert r["preferred_clubs"] == ["AEK"]
    with pytest.raises(ValueError):
        store.add_self_report(PID, happiness=9)
    store.revoke_consent(PID)
    assert store.self_reports(PID) == []
    assert store.export_player_data(PID)["self_reports"] == []


def test_export_and_erase(store):
    store.upsert_client(PID, consent_signed_at="2026-12-01", consent_scope=["self_report"])
    store.add_self_report(PID, happiness=2)
    store.add_event(PID, "identified")
    sl = store.create_shortlist(CLUB, "Kış")
    store.add_to_shortlist(sl["id"], PID, rank=1)
    ex = store.export_player_data(PID)
    assert ex["client"] and len(ex["self_reports"]) == 1 and len(ex["shortlist_items"]) == 1
    json.dumps(ex)
    counts = store.erase_player_data(PID)
    assert counts["clients"] == 1
    ex = store.export_player_data(PID)
    assert ex["client"] is None and not ex["pipeline_events"] and not ex["shortlist_items"]


def test_dossiers(store):
    store.upsert_client(PID, consent_signed_at="2026-12-01", consent_scope=["self_report"])
    store.add_self_report(PID, happiness=5, text="<script>x</script>")
    html = player_dossier_html(PID, store=store, top_n=3)
    assert "@page" in html and "A4" in html and "Kaynaklar" in html
    assert "Oyuncunun kendi beyanı (onaylı)" in html
    assert "<script>x" not in html
    sl = store.create_shortlist(CLUB, "Stoper")
    store.add_to_shortlist(sl["id"], PID, rank=2)
    store.add_to_shortlist(sl["id"], PID2, rank=1)
    h2 = shortlist_dossier_html(store, sl["id"])
    assert h2.index("Abakar") < h2.index("Aaron") if "Abakar" in h2 else True
    assert "Kısa liste" in h2


def test_cli(db, tmp_path, capsys):
    run = cli_hooks.main
    assert run(["crm-client", "add", PID, "--status", "contacted"]) == 0
    assert run(["crm-stage", PID, "interested", "--club", CLUB]) == 0
    with pytest.raises(ConsentError):
        run(["crm-report", PID, "--happiness", "3"])
    assert run(["crm-shortlist", "create", "--club", CLUB, "--name", "A"]) == 0
    assert run(["crm-shortlist", "add", "--id", "1", "--player-id", PID]) == 0
    out = tmp_path / "d.html"
    assert run(["crm-dossier", "--shortlist", "1", "--out", str(out)]) == 0
    assert out.read_text().startswith("<!doctype html>")


def test_api(db):
    app = FastAPI()
    app.include_router(crm_api.router)
    c = TestClient(app)
    assert c.put(f"/crm/clients/{PID}", json={"representation_status": "contacted"}).status_code == 200
    assert c.put("/crm/clients/zzz_nobody", json={}).status_code == 404
    assert c.post(f"/crm/clients/{PID}/self-reports", json={"happiness": 3}).status_code == 403
    assert c.post(f"/crm/clients/{PID}/events", json={"stage": "offer", "club_id": CLUB}).status_code == 200
    assert len(c.get(f"/crm/clients/{PID}/events").json()) == 1
    sl = c.post("/crm/shortlists", json={"club_id": CLUB, "name": "x"}).json()
    assert c.post(f"/crm/shortlists/{sl['id']}/items", json={"player_id": PID}).status_code == 200
    r = c.get(f"/crm/dossier/shortlist/{sl['id']}")
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]
    assert c.delete(f"/crm/clients/{PID}").json()["clients"] == 1
