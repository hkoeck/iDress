"""GeminiComposer against a recorded response; no real API calls."""

import json
from pathlib import Path

import httpx
import pytest

from app import compose
from app.compose import GeminiComposer, build_prompt, validate_outfit
from app.config import get_settings
from app.suggest import Conditions
from tests.conftest import MONDAY, seed_garment

FIXTURES = Path(__file__).parent / "fixtures"
RECORDED = json.loads((FIXTURES / "gemini_compose.json").read_text())
CANDIDATES = json.loads((FIXTURES / "compose_candidates.json").read_text())
# The conditions the fixture was recorded with: 1–4.5 °C, dry, business.
COND = Conditions(temperature=2.9, wet=False, level=4, season="autumn")
WEATHER = {"temp_min": 1.3, "temp_max": 4.5, "wind_max": 10, "precipitation": 0,
           "precip_probability": 0}


def composer(handler, calls=None):
    def counting(request):
        if calls is not None:
            calls.append(json.loads(request.content))
        return handler(request)

    client = httpx.Client(transport=httpx.MockTransport(counting))
    return GeminiComposer("test-key", "test-model", client=client, retry_delay=0)


def answer(outfits):
    text = json.dumps({"outfits": outfits})
    return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": text}]}}]})


def test_recorded_answer_gives_three_valid_outfits():
    outfits, source = composer(lambda r: httpx.Response(200, json=RECORDED)).compose(
        CANDIDATES, COND, WEATHER, "de")
    assert source == "gemini"
    assert len(outfits) == 3
    for outfit in outfits:
        roles = [item["role"] for item in outfit["items"]]
        assert ("onepiece" in roles) or ("top" in roles and "bottom" in roles)
        assert "shoes" in roles and "outer" in roles
        assert outfit["rationale"]


def test_prompt_has_context_but_no_event_titles():
    prompt = build_prompt(CANDIDATES, COND, WEATHER, "de", 3)
    assert "business" in prompt and "German" in prompt and "outer layer" in prompt
    assert "Client meeting" not in prompt and "Miller" not in prompt
    assert '"photo_path"' not in prompt


def test_unknown_ids_fall_back_to_the_heuristic():
    outfits, source = composer(lambda r: answer([
        {"garment_ids": [99999, 1], "rationale": "x"},
    ])).compose(CANDIDATES, COND, WEATHER, "en")
    assert source == "heuristic"
    assert outfits and all("rationale_key" in o for o in outfits)


def test_a_short_answer_is_topped_up():
    first = json.loads(RECORDED["candidates"][0]["content"]["parts"][0]["text"])["outfits"][0]
    outfits, source = composer(lambda r: answer([first])).compose(
        CANDIDATES, COND, WEATHER, "en")
    assert source == "mixed"
    assert len(outfits) == 3
    assert "rationale" in outfits[0] and "rationale_key" in outfits[-1]


@pytest.mark.parametrize("response", [
    httpx.Response(500, json={}),
    httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "not json"}]}}]}),
    httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}}),
])
def test_failures_fall_back_to_the_heuristic(response):
    outfits, source = composer(lambda r: response).compose(CANDIDATES, COND, WEATHER, "en")
    assert source == "heuristic"
    assert outfits


def test_an_overloaded_model_is_asked_once_more():
    calls, replies = [], [httpx.Response(503, json={}), httpx.Response(200, json=RECORDED)]
    _, source = composer(lambda r: replies.pop(0), calls).compose(CANDIDATES, COND, WEATHER, "de")
    assert (source, len(calls)) == ("gemini", 2)


@pytest.mark.parametrize("status, requests", [(503, 2), (429, 2), (400, 1)])
def test_retry_only_for_overload_and_quota(status, requests):
    calls = []
    _, source = composer(lambda r: httpx.Response(status, json={}), calls).compose(
        CANDIDATES, COND, WEATHER, "de")
    assert (source, len(calls)) == ("heuristic", requests)


def test_answers_are_cached_until_refresh():
    calls = []
    c = composer(lambda r: httpx.Response(200, json=RECORDED), calls)
    c.compose(CANDIDATES, COND, WEATHER, "de")
    c.compose(CANDIDATES, COND, WEATHER, "de")
    assert len(calls) == 1
    c.compose(CANDIDATES, COND, WEATHER, "de", refresh=True)
    assert len(calls) == 2
    c.compose(CANDIDATES, COND, WEATHER, "en")  # another language is another answer
    assert len(calls) == 3


def test_no_call_when_no_outfit_is_possible():
    calls = []
    only_tops = [c for c in CANDIDATES if c["category"] == "top"]
    outfits, source = composer(lambda r: answer([]), calls).compose(
        only_tops, COND, WEATHER, "en")
    assert (outfits, source, calls) == ([], "heuristic", [])


@pytest.mark.parametrize(("ids", "error"), [
    ([1, 1], "twice"),
    ([999], "not a candidate"),
])
def test_validate_outfit_rejects(ids, error):
    by_id = {1: {"id": 1, "category": "top"}}
    with pytest.raises(ValueError, match=error):
        validate_outfit(ids, by_id, COND)


def test_validate_outfit_rule_checks():
    by_id = {g["id"]: g for g in [
        {"id": 1, "category": "top"}, {"id": 2, "category": "bottom"},
        {"id": 3, "category": "shoes"}, {"id": 4, "category": "outer"},
        {"id": 5, "category": "top"}, {"id": 6, "category": "accessory"},
    ]}
    items = validate_outfit([4, 3, 2, 1, 6], by_id, COND)
    assert [i["role"] for i in items] == ["top", "bottom", "shoes", "outer", "accessory"]
    with pytest.raises(ValueError, match="exactly one top"):
        validate_outfit([1, 5, 2, 3, 4], by_id, COND)
    with pytest.raises(ValueError, match="exactly one outer"):
        validate_outfit([1, 2, 3], by_id, COND)


def test_api_uses_the_configured_composer(client, monkeypatch):
    monkeypatch.setenv("IDRESS_COMPOSER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    get_settings.cache_clear()
    monkeypatch.setattr(compose, "_composer", composer(lambda r: answer([])))
    for category in ("top", "bottom", "shoes", "outer"):
        seed_garment(category=category, warmth=3, formality=4)
    body = client.post("/api/suggestions", json={"date": MONDAY, "lang": "en"}).json()
    assert body["source"] == "heuristic"  # the empty answer was topped up
    assert len(body["outfits"]) == 1
    assert "gemini_raw" not in body["outfits"][0]["items"][0]


def test_validate_outfit_legwear_rules():
    by_id = {g["id"]: g for g in [
        {"id": 1, "category": "onepiece", "subcategory": "Kleid"},
        {"id": 2, "category": "shoes"}, {"id": 3, "category": "outer"},
        {"id": 4, "category": "legwear", "subcategory": "Strumpfhose"},
        {"id": 5, "category": "legwear", "subcategory": "Leggings"},
        {"id": 6, "category": "top"}, {"id": 7, "category": "bottom", "subcategory": "Jeans"},
    ]}
    items = validate_outfit([4, 1, 3, 2], by_id, COND)
    assert [i["role"] for i in items] == ["onepiece", "shoes", "outer", "legwear"]
    with pytest.raises(ValueError, match="unexpected"):
        validate_outfit([1, 2, 3, 4, 5], by_id, COND)
    with pytest.raises(ValueError, match="without a skirt"):
        validate_outfit([6, 7, 2, 3, 4], by_id, COND)
