"""The second look: duplicates, proposals for the warmth, and what the wearer keeps."""

import json

import httpx
import pytest

from app import check, db
from tests.conftest import ANNA, PAUL, jpeg_bytes, seed_garment, upload


def photo(name: str, color=(30, 60, 160)) -> str:
    db.photo_dir().mkdir(parents=True, exist_ok=True)
    (db.photo_dir() / name).write_bytes(jpeg_bytes(color))
    return name


def garment(name, color=(30, 60, 160), **fields):
    file = photo(f"{name}.jpg", color)
    return seed_garment(**{"category": "outer", "subcategory": name, "warmth": 3,
                           "photo_path": file, "thumb_path": file, **fields})


def post(client, color, **params):
    return client.post("/api/garments", params=params,
                       files={"photo": ("a.jpg", jpeg_bytes(color), "image/jpeg")})


def test_the_same_photo_is_not_added_twice(client):
    first = upload(client)
    files = len(list(db.photo_dir().iterdir()))
    answer = post(client, (30, 60, 160))
    assert answer.status_code == 200 and answer.json()["id"] is None
    assert answer.json()["duplicate_of"]["id"] == first
    assert len(list(db.photo_dir().iterdir())) == files
    assert post(client, (200, 60, 160)).status_code == 202


def test_a_photo_can_be_added_again_on_purpose(client):
    upload(client)
    second = post(client, (30, 60, 160), again=True)
    assert second.status_code == 202
    with db.connect() as conn:
        conn.execute("UPDATE garment SET extract_state = 'done'")
    assert client.get("/api/check").json()["duplicates"] == []


def test_another_person_or_a_retired_piece_is_no_duplicate(client):
    first = upload(client)
    upload(client, person=ANNA)
    client.patch(f"/api/garments/{first}", json={"status": "retired"})
    upload(client)


def test_duplicates_keep_the_worn_piece_first(client):
    garment("a")
    worn = garment("b", wear_count=2)
    garment("c", color=(1, 2, 3))
    group, = client.get("/api/check").json()["duplicates"]
    assert group[0]["id"] == worn and len(group) == 2
    body = {"garment_ids": [g["id"] for g in group], "duplicate": True}
    assert client.put("/api/check/kept", json=body).status_code == 204
    assert client.get("/api/check").json()["duplicates"] == []


def test_similar_pieces_go_into_one_question(client):
    for n in range(check.PER_CALL + 2):
        garment(f"shirt{n}", (n, 0, 0), category="top")
    garment("coat", (90, 0, 0), category="coat")
    garment("jacket", (91, 0, 0))
    garment("lone boots", (92, 0, 0), category="shoes")
    garment("bag", (93, 0, 0), category="bag")
    garment("bag2", (94, 0, 0), category="bag")
    assert client.get("/api/check").json()["parts"] == ["outer", "top", "top"]


def proposals(client, **params):
    return client.post("/api/check/warmth", params={"part": 0, **params}).json()["proposals"]


def test_a_proposal_can_be_accepted_or_declined(client):
    thin = garment("rain jacket", water_resistant=1)
    garment("coat", (9, 9, 9), category="coat", warmth=4)
    found, = proposals(client, lang="en")
    assert (found["id"], found["warmth"], found["proposed"]) == (thin, 3, 2)
    assert found["reason"] == "thin, unlined fabric"

    client.put("/api/check/kept", json={"garment_ids": [thin], "warmth": 2})
    assert proposals(client) == []
    # A different proposal for the same piece is a new question.
    row = client.get(f"/api/garments/{thin}").json()
    assert check.open_question(row, 1)


def test_a_warmth_the_wearer_set_is_not_questioned(client):
    garment("rain jacket", water_resistant=1, gemini_raw=json.dumps({"warmth": 2}))
    garment("coat", (9, 9, 9), category="coat", warmth=4)
    assert proposals(client) == []


def test_only_the_own_pieces_can_be_kept(client):
    other = garment("rain jacket", owner_id=ANNA)
    client.put("/api/check/kept", json={"garment_ids": [other], "warmth": 2})
    assert client.get(f"/api/garments/{other}").json()["kept"] == {}


@pytest.fixture
def gemini(client, monkeypatch):
    """The real path with Gemini's answers made up; the list records the requests."""
    settings = type("S", (), {"extractor": "gemini", "gemini_model": "m"})
    monkeypatch.setattr(check, "get_settings", lambda: settings)
    monkeypatch.setattr(check.gemini_key, "current", lambda: "k")
    monkeypatch.setattr(check, "RETRY_DELAY_S", 0)
    calls, answers = [], []

    def handler(request):
        calls.append(json.loads(request.content))
        return answers.pop(0)

    monkeypatch.setattr(check, "_client",
                        lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    return calls, answers


def reply(*garments):
    text = json.dumps({"garments": list(garments)})
    return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": text}]}}]})


def test_gemini_sees_the_pieces_side_by_side(client, gemini):
    calls, answers = gemini
    a, b = garment("jacket"), garment("coat", (9, 9, 9), category="coat", warmth=4)
    c = garment("parka", (8, 8, 8), category="coat", warmth=4)
    answers += [httpx.Response(503), reply(
        {"id": a, "warmth": 2, "reason_de": "dünn", "reason_en": "thin"},
        {"id": b, "warmth": 4, "reason_de": "", "reason_en": ""},
        {"id": c, "warmth": 5, "reason_de": " ", "reason_en": ""},
        {"id": 999, "warmth": 1, "reason_de": "?", "reason_en": "?"})]
    found, = proposals(client)
    assert (found["id"], found["proposed"], found["reason"]) == (a, 2, "dünn")
    parts = calls[-1]["contents"][0]["parts"]
    assert len(calls) == 2 and sum("inline_data" in p for p in parts) == 3


def test_gemini_down_is_said_and_changes_nothing(client, gemini):
    gemini[1].extend([httpx.Response(429), httpx.Response(429)])
    a = garment("jacket")
    garment("coat", (9, 9, 9), category="coat")
    answer = client.post("/api/check/warmth", params={"part": 0})
    assert answer.status_code == 503 and answer.json()["detail"]["compose_error"] == "HTTP 429"
    assert client.get(f"/api/garments/{a}").json()["warmth"] == 3
    assert client.get(f"/api/garments/{a}").json()["owner_id"] == PAUL
