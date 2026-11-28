import datetime as dt

from app import db
from tests.conftest import MONDAY, seed_garment, upload


def names(client):
    return [p["name"] for p in client.get("/api/persons").json()["persons"]]


def test_demo_is_off_by_default(client):
    assert client.get("/api/demo").json() == {"active": False}
    assert client.get("/api/health").json()["demo"] is False
    assert names(client) == ["Herwig", "Kerstin"]


def test_demo_mode_switches_to_a_separate_world(client, isolated_settings, monkeypatch):
    # The seeded wear history must end before the day asked for below, on any date.
    monkeypatch.setattr("app.demo._today", lambda: dt.date.fromisoformat(MONDAY))
    own = seed_garment(subcategory="mein Hemd")
    response = client.post("/api/demo/on")
    assert response.json() == {"active": True}
    assert "idress_demo=1" in response.headers["set-cookie"]

    # Every request now works on the demo data set, sync endpoints included.
    assert client.get("/api/health").json()["demo"] is True
    assert names(client) == ["Max", "Lena"]
    max_items = client.get("/api/garments").json()["items"]
    lena_items = client.get("/api/garments", headers={"X-Person": "2"}).json()["items"]
    assert len(max_items) == len(lena_items) == 49
    assert all(g["extract_state"] == "done" and g["confirmed_at"] for g in max_items)
    assert (isolated_settings.data_dir / "demo" / "idress.db").is_file()
    photo = client.get(f"/api/garments/{max_items[0]['id']}/photo?size=full")
    assert photo.status_code == 200 and photo.headers["content-type"] == "image/jpeg"

    # History and style make the demo look lived in.
    assert sum(g["wear_count"] for g in max_items) > 0
    assert client.get("/api/persons").json()["persons"][0]["style"]["styles"] == \
        ["classic", "minimal"]
    body = client.post("/api/suggestions", json={"date": MONDAY, "lang": "de"}).json()
    assert len(body["outfits"]) == 3

    # The real data is untouched, and comes back when demo mode is off.
    client.post("/api/demo/off")
    assert names(client) == ["Herwig", "Kerstin"]
    assert [g["id"] for g in client.get("/api/garments").json()["items"]] == [own]


def test_changes_in_the_demo_stay_there_until_reset(client):
    client.post("/api/demo/on")
    first = client.get("/api/garments").json()["items"][0]["id"]
    assert client.delete(f"/api/garments/{first}").status_code == 204
    assert len(client.get("/api/garments").json()["items"]) == 48

    assert client.post("/api/demo/reset").json() == {"active": True}
    assert len(client.get("/api/garments").json()["items"]) == 49

    client.post("/api/demo/off")
    assert client.post("/api/demo/reset").status_code == 409


def test_uploads_in_the_demo_are_extracted_there(client):
    from app.jobs import process_pending_jobs

    client.post("/api/demo/on")
    garment_id = upload(client)
    with db.use_dataset("demo"):
        assert process_pending_jobs() == 1
    assert client.get(f"/api/garments/{garment_id}").json()["extract_state"] == "done"
    client.post("/api/demo/off")
    with db.use_dataset("main"):
        assert process_pending_jobs() == 0
