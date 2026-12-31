"""The Gemini key entered in the app; Google's answers are made up."""

import json
import logging
import stat
from pathlib import Path

import httpx
import pytest

from app import compose, extract, gemini_key
from app.config import get_settings
from app.jobs import process_pending_jobs
from tests.conftest import MONDAY, upload

RECORDED = json.loads(
    (Path(__file__).parent / "fixtures" / "gemini_extract_blazer.json").read_text())
GOOD = "good-key-123"


@pytest.fixture
def google(monkeypatch):
    """Gemini is switched on without a key; Google knows only GOOD."""
    monkeypatch.setenv("IDRESS_EXTRACTOR", "gemini")
    monkeypatch.setenv("IDRESS_COMPOSER", "gemini")
    get_settings.cache_clear()
    monkeypatch.setattr(compose, "_composer", None)
    answer = {"status": None}

    def handler(request):
        if answer["status"]:
            return httpx.Response(answer["status"])
        if request.headers["x-goog-api-key"] != GOOD:
            return httpx.Response(400, json={"error": {"status": "INVALID_ARGUMENT"}})
        return httpx.Response(200, json=RECORDED if request.method == "POST" else {})

    def client(**_kwargs):
        return httpx.Client(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(gemini_key, "_client", client)
    monkeypatch.setattr(extract, "_gemini_extractor",
                        lambda key, model: extract.GeminiExtractor(key, model, client()))
    return answer


def key_file():
    return get_settings().data_dir / "gemini_key"


def save(client, key):
    return client.put("/api/gemini-key", json={"key": key})


def status(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    return response.json()["gemini_key"]


def test_photos_wait_for_the_key_and_continue_without_a_restart(google, client):
    assert status(client) == "missing"
    garment_id = upload(client)
    assert process_pending_jobs() == 0
    assert client.get(f"/api/garments/{garment_id}").json()["extract_state"] == "pending"

    assert save(client, f" {GOOD}\n").json() == {"gemini_key": "app"}
    assert status(client) == "app"
    assert process_pending_jobs() == 1
    assert client.get(f"/api/garments/{garment_id}").json()["extract_state"] == "done"


def test_the_key_is_private(google, client, caplog):
    caplog.set_level(logging.DEBUG)
    answers = [save(client, GOOD).text, client.get("/api/health").text]
    assert stat.S_IMODE(key_file().stat().st_mode) == 0o600
    assert all(GOOD not in text for text in [*answers, caplog.text])


@pytest.mark.parametrize("key", ["wrong", "", "with space", "schlüssel", "x" * 201])
def test_an_invalid_key_is_refused_and_not_stored(google, client, key):
    response = save(client, key)
    assert (response.status_code, response.json()["detail"]) == (400, "invalid Gemini key")
    assert status(client) == "missing"
    assert [path.name for path in key_file().parent.glob("*gemini*")] == []


def test_a_key_that_cannot_be_checked_keeps_the_old_one(google, client):
    save(client, GOOD)
    google["status"] = 503
    assert save(client, "other-key").status_code == 503
    assert key_file().read_text() == GOOD


def test_the_environment_wins(google, client, monkeypatch):
    save(client, GOOD)
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    get_settings.cache_clear()
    assert status(client) == "env"
    assert gemini_key.current() == "k"
    assert save(client, GOOD).status_code == 409
    assert client.delete("/api/gemini-key").status_code == 409


def test_without_gemini_there_is_nothing_to_set(client):
    assert status(client) == "unused"
    assert save(client, GOOD).status_code == 409


def test_a_new_key_reaches_the_composer_and_a_removed_one_is_gone(google, client):
    save(client, GOOD)
    first = compose.get_composer()
    assert first.api_key == GOOD and compose.get_composer() is first
    key_file().write_text(GOOD[::-1])
    assert compose.get_composer().api_key == GOOD[::-1]
    assert client.delete("/api/gemini-key").status_code == 200
    assert status(client) == "missing"
    with pytest.raises(gemini_key.MissingKey):
        compose.get_composer()


def test_looks_without_a_key_say_why(google, client):
    response = client.post("/api/suggestions", json={"date": MONDAY, "lang": "en"})
    assert (response.status_code, response.json()["detail"]) == (409, "needs a Gemini key")
    assert client.post("/api/persons/1/style/suggest").status_code == 409


def test_the_demo_works_without_a_key_and_cannot_change_it(google, client):
    client.post("/api/demo/on")
    body = client.post("/api/suggestions", json={"date": MONDAY, "lang": "en"}).json()
    assert body["source"] == "fake" and body["outfits"]
    assert save(client, GOOD).status_code == 409
    client.post("/api/demo/off")
    assert status(client) == "missing"
