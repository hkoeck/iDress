"""GeminiExtractor against recorded responses; no real API calls."""

import json
from pathlib import Path

import httpx
import pytest

from app import db, main
from app.config import get_settings
from app.extract import ExtractionError, GeminiExtractor, get_extractor
from app.main import process_pending_jobs
from tests.conftest import upload

FIXTURES = Path(__file__).parent / "fixtures"
RECORDED = json.loads((FIXTURES / "gemini_extract_blazer.json").read_text())


def extractor(handler) -> GeminiExtractor:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return GeminiExtractor("test-key", "test-model", client=client)


def test_parses_a_recorded_response(tmp_path):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json=RECORDED)

    result = extractor(handler).extract(tmp_path / "x.jpg", b"\xff\xd8jpeg", "de")
    assert result["category"] == "outer"
    assert result["formality"] == 4
    assert result["_provider"] == "gemini:test-model"

    request = requests[0]
    assert request.url.path.endswith("/models/test-model:generateContent")
    assert request.headers["x-goog-api-key"] == "test-key"
    assert "key=" not in str(request.url)
    body = json.loads(request.content)
    assert "in German" in body["contents"][0]["parts"][0]["text"]
    schema = body["generationConfig"]["responseSchema"]
    assert set(schema["required"]) == set(schema["properties"])


def test_thought_parts_are_skipped(tmp_path):
    payload = {"candidates": [{"content": {"parts": [
        {"text": "thinking...", "thought": True},
        {"text": RECORDED["candidates"][0]["content"]["parts"][0]["text"]},
    ]}}]}
    result = extractor(lambda r: httpx.Response(200, json=payload)).extract(tmp_path, b"", "en")
    assert result["subcategory"] == "blazer"


@pytest.mark.parametrize("payload", [
    {"promptFeedback": {"blockReason": "SAFETY"}},
    {"candidates": [{"content": {"parts": []}, "finishReason": "MAX_TOKENS"}]},
])
def test_unusable_answers_raise(tmp_path, payload):
    with pytest.raises(ExtractionError):
        extractor(lambda r: httpx.Response(200, json=payload)).extract(tmp_path, b"", "en")


def test_get_extractor_requires_a_key(monkeypatch):
    monkeypatch.setenv("IDRESS_EXTRACTOR", "gemini")
    get_settings.cache_clear()
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        get_extractor()
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    get_settings.cache_clear()
    assert get_extractor().model == "gemini-flash-lite-latest"


def test_rate_limit_is_retried_later(client, monkeypatch):
    monkeypatch.setenv("IDRESS_RETRY_BASE_S", "60")
    get_settings.cache_clear()
    monkeypatch.setattr(main, "get_extractor", lambda: extractor(
        lambda r: httpx.Response(429, json={"error": {"message": "quota"}})))

    garment_id = upload(client)
    assert process_pending_jobs() == 1  # the retry waits, so only one run
    with db.connect() as conn:
        job = conn.execute(
            "SELECT status, attempts, run_after > datetime('now') AS later FROM job"
        ).fetchone()
    # Rate limiting does not use up an attempt.
    assert (job["status"], job["attempts"], job["later"]) == ("queued", 0, 1)
    assert client.get(f"/api/garments/{garment_id}").json()["extract_state"] == "pending"


def test_client_errors_fail_without_retry(client, monkeypatch):
    monkeypatch.setattr(main, "get_extractor", lambda: extractor(
        lambda r: httpx.Response(403, json={"error": {"message": "bad key"}})))

    garment_id = upload(client)
    assert process_pending_jobs() == 1
    assert client.get(f"/api/garments/{garment_id}").json()["extract_state"] == "error"


def test_recorded_answer_end_to_end(client, monkeypatch):
    monkeypatch.setattr(main, "get_extractor", lambda: extractor(
        lambda r: httpx.Response(200, json=RECORDED)))
    garment_id = upload(client)
    process_pending_jobs()
    garment = client.get(f"/api/garments/{garment_id}").json()
    assert garment["extract_state"] == "done"
    assert (garment["category"], garment["subcategory"]) == ("outer", "blazer")
    assert garment["gemini_raw"]["_provider"] == "gemini:test-model"


def test_rate_limit_never_exhausts_the_attempts(client, monkeypatch):
    calls = []

    def handler(request):
        calls.append(1)
        if len(calls) <= 5:
            return httpx.Response(429, json={"error": {"message": "quota"}})
        return httpx.Response(200, json=RECORDED)

    monkeypatch.setattr(main, "get_extractor", lambda: extractor(handler))
    garment_id = upload(client)
    process_pending_jobs()  # retry delay is 0 in tests, so all runs happen now
    assert len(calls) == 6
    assert client.get(f"/api/garments/{garment_id}").json()["extract_state"] == "done"
