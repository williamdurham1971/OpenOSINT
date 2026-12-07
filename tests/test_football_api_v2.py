from fastapi import FastAPI
from fastapi.testclient import TestClient

from football_agent.api_v2 import fold, router
from football_agent.web import mount

app = FastAPI()
app.include_router(router)
mount(app)
client = TestClient(app)


def test_fold():
    assert fold("Kılıçsoy") == "kilicsoy"
    assert fold("Köse") == "kose"
    assert fold("Ødegaard") == "odegaard"


def test_pagination_consistent():
    a = client.get("/api/v2/players", params={"limit": 10, "offset": 0}).json()
    b = client.get("/api/v2/players", params={"limit": 10, "offset": 10}).json()
    assert a["total"] >= 1000 and a["total"] == b["total"]
    assert len(a["items"]) == 10 and len(b["items"]) == 10
    assert not {r["id"] for r in a["items"]} & {r["id"] for r in b["items"]}
    assert client.get("/api/v2/players", params={"limit": 201}).status_code == 422


def test_accent_insensitive_search():
    plain = client.get("/api/v2/players", params={"q": "kilicsoy"}).json()
    accented = client.get("/api/v2/players", params={"q": "KILIÇSOY"}).json()
    assert plain["total"] >= 1
    assert [r["id"] for r in plain["items"]] == [r["id"] for r in accented["items"]]
    assert client.get("/api/v2/players", params={"q": "goncalves"}).json()["total"] >= 1


def test_filters_and_sort():
    d = client.get(
        "/api/v2/players", params={"pos": "cb", "min_age": 20, "max_age": 24, "limit": 200}
    ).json()
    assert d["total"] > 0
    for r in d["items"]:
        assert "CB" in [r["position"], *r["secondary_positions"]]
        assert 20 <= r["age"] <= 24
    ages = client.get("/api/v2/players", params={"sort": "age", "limit": 200}).json()["items"]
    known = [r["age"] for r in ages if r["age"] is not None]
    assert known == sorted(known)
    lg = client.get("/api/v2/facets").json()["leagues"][0]
    d = client.get("/api/v2/players", params={"league": lg["name"], "limit": 1}).json()
    assert d["total"] == lg["count"]


def test_profile_matches_bonus_and_404():
    pid = client.get("/api/v2/players", params={"limit": 1}).json()["items"][0]["id"]
    p = client.get(f"/api/v2/players/{pid}").json()
    assert {"happiness", "wishlist", "statements", "sources"} <= set(p)
    m = client.get(f"/api/v2/players/{pid}/matches", params={"limit": 3}).json()["items"]
    assert 1 <= len(m) <= 3 and m[0]["total"] >= m[-1]["total"]
    assert client.get(f"/api/v2/players/{pid}/matches", params={"limit": 3}).json()["items"] == m
    b = client.get(f"/api/v2/players/{pid}/bonus-plan/{m[0]['club_id']}")
    assert b.status_code == 200 and "plan" in b.json()
    assert client.get("/api/v2/players/nope_nobody").status_code == 404
    assert client.get("/api/v2/players/nope_nobody/matches").status_code == 404
    assert client.get(f"/api/v2/players/{pid}/bonus-plan/nope").status_code == 404
    assert client.get("/api/v2/clubs/nope").status_code == 404


def test_clubs_facets_app():
    cl = client.get("/api/v2/clubs").json()
    assert cl["total"] >= 36
    one = client.get(f"/api/v2/clubs/{cl['items'][0]['id']}").json()
    assert one["raw"]["club_id"] == cl["items"][0]["id"]
    f = client.get("/api/v2/facets").json()
    assert sum(x["count"] for x in f["positions"]) == f["players"]
    r = client.get("/app")
    assert r.status_code == 200 and "Menajer Motoru" in r.text
