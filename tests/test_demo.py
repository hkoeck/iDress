from tests.conftest import KERSTIN, seed_garment


def test_demo_sets_are_bundled(client):
    status = client.get("/api/demo").json()
    assert {s["key"]: s["count"] for s in status["sets"]} == {"men": 49, "women": 49}
    assert status["loaded"] == 0


def test_load_and_remove_a_demo_wardrobe(client, isolated_settings):
    own = seed_garment(subcategory="mein Hemd")
    response = client.post("/api/demo/women", headers={"X-Person": str(KERSTIN)})
    assert response.status_code == 201 and response.json() == {"loaded": 49}

    items = client.get("/api/garments", headers={"X-Person": str(KERSTIN)}).json()
    assert len(items["items"]) == 49 and items["unreviewed"] == 0
    first = items["items"][0]
    assert first["demo"] == 1 and first["extract_state"] == "done"
    assert (isolated_settings.photo_dir / first["photo_path"]).is_file()
    assert client.get("/api/demo", headers={"X-Person": str(KERSTIN)}).json()["loaded"] == 49

    # Loading twice is refused; another person is unaffected.
    assert client.post("/api/demo/women", headers={"X-Person": str(KERSTIN)}).status_code == 409
    assert client.get("/api/demo").json()["loaded"] == 0

    assert client.request("DELETE", "/api/demo",
                          headers={"X-Person": str(KERSTIN)}).status_code == 204
    assert client.get("/api/garments", headers={"X-Person": str(KERSTIN)}).json()["items"] == []
    assert not (isolated_settings.photo_dir / first["photo_path"]).exists()
    assert client.get(f"/api/garments/{own}").status_code == 200


def test_demo_wardrobe_gives_outfits(client):
    client.post("/api/demo/men")
    body = client.post("/api/suggestions", json={"date": "2026-11-23", "lang": "de"}).json()
    assert len(body["outfits"]) == 3


def test_unknown_demo_set(client):
    assert client.post("/api/demo/kids").status_code == 404


def test_health_reports_the_version(client):
    assert client.get("/api/health").json()["version"] == "0.1.0b1"
