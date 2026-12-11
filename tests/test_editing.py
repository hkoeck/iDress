import io

from PIL import Image

from tests.conftest import KERSTIN, MONDAY, jpeg_bytes, seed_garment, upload

ATTRS = {"category": "top", "subcategory": "Leinenhemd",
         "colors": [{"name": "Weiß", "hex": "#ffffff"}], "pattern": "solid",
         "warmth": 1, "formality": 3}


def image_size(client, garment_id, size="full"):
    garment = client.get(f"/api/garments/{garment_id}").json()
    response = client.get(f"/api/garments/{garment_id}/photo?size={size}&v={garment['thumb_path']}")
    return Image.open(io.BytesIO(response.content)).size


def test_every_attribute_can_be_edited(client):
    garment_id = seed_garment()
    body = {
        "colors": [{"name": "Dunkelblau", "hex": "#1a2b4c"}, {"name": "Weiß", "hex": "#fff"}],
        "materials": ["Wolle", "Kaschmir"], "season_tags": ["autumn", "winter"],
        "status": "retired", "owner_id": KERSTIN, "category": "outer", "pattern": "checked",
        "subcategory": "Mantel", "warmth": 5, "formality": 4, "water_resistant": True,
        "layerable": False, "user_notes": "vom Schneider",
    }
    garment = client.patch(f"/api/garments/{garment_id}", json=body).json()
    for field, value in body.items():
        if field == "colors":
            assert garment["colors"][0]["name"] == "Dunkelblau"
        else:
            assert garment[field] == value, field


def test_retired_items_are_never_suggested(client):
    ids = [seed_garment(category=c, warmth=3, formality=4) for c in ("top", "bottom", "shoes",
                                                                       "outer")]
    client.patch(f"/api/garments/{ids[0]}", json={"status": "retired"})
    assert client.post("/api/suggestions", json={"date": MONDAY}).json()["outfits"] == []


def test_rotate_and_crop(client, isolated_settings):
    garment_id = upload(client)  # 64 x 48
    old = client.get(f"/api/garments/{garment_id}").json()
    assert image_size(client, garment_id) == (64, 48)

    rotated = client.post(f"/api/garments/{garment_id}/photo/edit", json={"rotate": 90}).json()
    assert image_size(client, garment_id) == (48, 64)
    assert rotated["thumb_path"] != old["thumb_path"]
    assert not (isolated_settings.photo_dir / old["photo_path"]).exists()

    client.post(f"/api/garments/{garment_id}/photo/edit", json={"crop": [0, 0, 0.5, 0.5]})
    assert image_size(client, garment_id) == (24, 32)

    for bad in ({"crop": [0, 0, 1.5, 1]}, {"crop": [0, 0, 0.01, 0.01]}, {"rotate": 45}):
        assert client.post(f"/api/garments/{garment_id}/photo/edit", json=bad).status_code == 422


def test_replace_photo_keeps_attributes_unless_asked(client):
    garment_id = upload(client)
    from app.jobs import process_pending_jobs
    process_pending_jobs()
    before = client.get(f"/api/garments/{garment_id}").json()
    files = {"photo": ("new.jpg", jpeg_bytes((200, 20, 20), (80, 80)), "image/jpeg")}
    after = client.put(f"/api/garments/{garment_id}/photo", files=files).json()
    assert after["category"] == before["category"]
    assert after["photo_path"] != before["photo_path"]
    assert image_size(client, garment_id) == (80, 80)

    files = {"photo": ("again.jpg", jpeg_bytes(), "image/jpeg")}
    again = client.put(f"/api/garments/{garment_id}/photo?reprocess=true", files=files).json()
    assert again["extract_state"] == "pending"


def test_manual_garment_without_photo(client):
    created = client.post("/api/garments/manual", json=ATTRS)
    assert created.status_code == 201
    garment = created.json()
    assert garment["photo_path"] is None and garment["confirmed_at"] is not None
    photo = client.get(f"/api/garments/{garment['id']}/photo")
    assert photo.headers["content-type"].startswith("image/svg+xml")
    assert client.post("/api/garments/manual", json={**ATTRS, "warmth": 9}).status_code == 422
    assert client.post(f"/api/garments/{garment['id']}/photo/edit",
                       json={"rotate": 90}).status_code == 409


def test_undo_worn_restores_counts(client):
    ids = [seed_garment(category=c, warmth=3, formality=4) for c in ("top", "bottom", "shoes",
                                                                       "outer")]
    for date in ("2026-11-20", MONDAY):
        client.post("/api/suggestions/feedback",
                    json={"date": date, "garment_ids": ids, "decision": "worn"})
    top = client.get(f"/api/garments/{ids[0]}").json()
    assert (top["wear_count"], top["last_worn_at"]) == (2, MONDAY)
    history = client.get(f"/api/garments/{ids[0]}/history").json()["worn"]
    assert [h["date"] for h in history] == [MONDAY, "2026-11-20"]

    undo = client.request("DELETE", "/api/suggestions/feedback",
                          json={"date": MONDAY, "garment_ids": ids})
    assert undo.status_code == 204
    top = client.get(f"/api/garments/{ids[0]}").json()
    assert (top["wear_count"], top["last_worn_at"]) == (1, "2026-11-20")
    assert client.request("DELETE", "/api/suggestions/feedback",
                          json={"date": MONDAY, "garment_ids": ids}).status_code == 404


def test_changing_worn_to_liked_also_restores_counts(client):
    ids = [seed_garment(category=c, warmth=3, formality=4) for c in ("top", "bottom", "shoes")]
    client.post("/api/suggestions/feedback",
                json={"date": MONDAY, "garment_ids": ids, "decision": "worn"})
    client.post("/api/suggestions/feedback",
                json={"date": MONDAY, "garment_ids": ids, "decision": "accepted"})
    assert client.get(f"/api/garments/{ids[0]}").json()["wear_count"] == 0


def test_swap_a_piece_of_an_outfit(client):
    top, bottom, shoes, outer = (seed_garment(category=c, warmth=3, formality=4)
                                 for c in ("top", "bottom", "shoes", "outer"))
    other_top = seed_garment(category="top", warmth=3, formality=4, subcategory="other")
    scarf = seed_garment(category="accessory", warmth=3, formality=4)
    body = client.post("/api/suggestions", json={"date": MONDAY, "lang": "de"}).json()
    shown = [i["id"] for i in body["outfits"][0]["items"]]

    alternatives = client.get(f"/api/suggestions/alternatives?role=top&date={MONDAY}").json()
    assert {i["id"] for i in alternatives["items"]} == {top, other_top}

    swapped = [other_top if i in (top, other_top) else i for i in shown] + [scarf]
    edit = {"date": MONDAY, "lang": "de", "chosen_formality": 4, "old_ids": shown,
            "garment_ids": swapped}
    response = client.put("/api/suggestions/outfit", json=edit)
    assert response.status_code == 200, response.text
    assert response.json()["rationale_key"] == "outfit.edited_rationale"

    again = client.post("/api/suggestions", json={"date": MONDAY, "lang": "de"}).json()
    assert sorted(i["id"] for i in again["outfits"][0]["items"]) == sorted(swapped)

    # Two tops break the rules; an unknown old outfit is a 404.
    broken = {**edit, "old_ids": swapped, "garment_ids": [top, other_top, bottom, shoes, outer]}
    assert client.put("/api/suggestions/outfit", json=broken).status_code == 422
    assert client.put("/api/suggestions/outfit",
                      json={**edit, "old_ids": [999]}).status_code == 404


def test_a_mid_layer_keeps_its_role_when_stored_and_swapped(client):
    # 11 °C (the test weather): a mid layer is allowed, not yet wanted.
    base = seed_garment(category="top", warmth=2, formality=4)
    bottom, shoes, coat = (seed_garment(category=c, warmth=3, formality=4)
                           for c in ("bottom", "shoes", "coat"))
    cardigan = seed_garment(category="top", warmth=3, formality=4, layerable=1)
    sweater = seed_garment(category="top", warmth=4, formality=4, layerable=1)
    body = client.post("/api/suggestions", json={"date": MONDAY, "lang": "de"}).json()
    shown = [i["id"] for i in body["outfits"][0]["items"]]
    assert base in shown

    mids = client.get(f"/api/suggestions/alternatives?role=mid&date={MONDAY}").json()
    assert {i["id"] for i in mids["items"]} == {cardigan, sweater}

    edit = {"date": MONDAY, "lang": "de", "chosen_formality": 4, "old_ids": shown,
            "garment_ids": [*shown, cardigan]}
    response = client.put("/api/suggestions/outfit", json=edit)
    assert response.status_code == 200, response.text
    assert {i["id"]: i["role"] for i in response.json()["items"]}[cardigan] == "mid"

    loaded = client.post("/api/suggestions", json={"date": MONDAY, "lang": "de"}).json()
    roles = {i["id"]: i["role"] for i in loaded["outfits"][0]["items"]}
    assert (roles[base], roles[cardigan], roles[coat]) == ("top", "mid", "outer")

    swapped = [sweater if i == cardigan else i for i in edit["garment_ids"]]
    swap = {**edit, "old_ids": edit["garment_ids"], "garment_ids": swapped}
    assert client.put("/api/suggestions/outfit", json=swap).status_code == 200
    again = client.post("/api/suggestions", json={"date": MONDAY, "lang": "de"}).json()
    assert {i["id"]: i["role"] for i in again["outfits"][0]["items"]}[sweater] == "mid"
