"""GeminiComposer against a recorded response; no real API calls."""

import datetime as dt
import json
from pathlib import Path

import httpx
import pytest

from app import compose, db
from app.compose import ComposeError, GeminiComposer, build_prompt, validate_outfit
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


def both_languages(outfit):
    """A proposal with its texts in the two languages the model is asked for."""
    texts = {f"{key}_{lang}": f"{outfit[key]} ({lang})"
             for key in ("headline", "rationale") if key in outfit for lang in ("de", "en")}
    return {**{k: v for k, v in outfit.items() if k not in ("headline", "rationale")}, **texts}


def answer(outfits):
    text = json.dumps({"outfits": [both_languages(o) for o in outfits]})
    return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": text}]}}]})


def test_recorded_answer_gives_three_valid_outfits():
    outfits, source = composer(lambda r: httpx.Response(200, json=RECORDED)).compose(
        CANDIDATES, COND, WEATHER)
    assert source == "gemini"
    assert len(outfits) == 3
    for outfit in outfits:
        roles = [item["role"] for item in outfit["items"]]
        assert ("onepiece" in roles) or ("top" in roles and "bottom" in roles)
        assert "shoes" in roles and "outer" in roles
        assert outfit["rationale"]


def test_prompt_has_context_but_no_event_titles():
    prompt = build_prompt(CANDIDATES, COND, WEATHER, 3)
    assert "business" in prompt and "headline_de" in prompt and "outer layer" in prompt
    assert "Client meeting" not in prompt and "Miller" not in prompt
    assert '"photo_path"' not in prompt


RECORDED_OUTFITS = json.loads(RECORDED["candidates"][0]["content"]["parts"][0]["text"])["outfits"]


def test_no_valid_outfit_is_no_result():
    with pytest.raises(ComposeError, match="passed the rules"):
        composer(lambda r: answer([
            {"garment_ids": [99999, 1], "headline": "x", "rationale": "x"},
        ])).compose(CANDIDATES, COND, WEATHER)


def test_a_short_answer_is_kept_as_it_is():
    # #26: 2 valid of 3 asked for are stored as they are, nothing is added.
    broken = {"garment_ids": [99999], "headline": "x", "rationale": "x"}
    outfits, source = composer(lambda r: answer([*RECORDED_OUTFITS[:2], broken])).compose(
        CANDIDATES, COND, WEATHER)
    assert (source, len(outfits)) == ("gemini", 2)
    assert all(o["rationale"] and "rationale_key" not in o for o in outfits)


@pytest.mark.parametrize(("response", "reason"), [
    (httpx.Response(500, json={}), "HTTP 500"),
    (httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "not json"}]}}]}),
     "invalid answer"),
    (httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}}), "invalid answer"),
])
def test_failures_raise(response, reason):
    with pytest.raises(ComposeError, match=reason):
        composer(lambda r: response).compose(CANDIDATES, COND, WEATHER)


def test_a_timeout_raises():
    def timeout(request):
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(ComposeError, match="timeout"):
        composer(timeout).compose(CANDIDATES, COND, WEATHER)


def test_an_overloaded_model_is_asked_once_more():
    calls, replies = [], [httpx.Response(503, json={}), httpx.Response(200, json=RECORDED)]
    _, source = composer(lambda r: replies.pop(0), calls).compose(CANDIDATES, COND, WEATHER)
    assert (source, len(calls)) == ("gemini", 2)


@pytest.mark.parametrize("status, requests", [(503, 2), (429, 2), (400, 1)])
def test_retry_only_for_overload_and_quota(status, requests):
    calls = []
    with pytest.raises(ComposeError, match=f"HTTP {status}"):
        composer(lambda r: httpx.Response(status, json={}), calls).compose(
            CANDIDATES, COND, WEATHER)
    assert len(calls) == requests


def test_answers_are_cached_until_refresh():
    calls = []
    c = composer(lambda r: httpx.Response(200, json=RECORDED), calls)
    c.compose(CANDIDATES, COND, WEATHER)
    c.compose(CANDIDATES, COND, WEATHER)
    assert len(calls) == 1
    c.compose(CANDIDATES, COND, WEATHER, refresh=True)
    assert len(calls) == 2


def test_no_call_when_no_outfit_is_possible():
    calls = []
    only_tops = [c for c in CANDIDATES if c["category"] == "top"]
    outfits, source = composer(lambda r: answer([]), calls).compose(
        only_tops, COND, WEATHER)
    assert (outfits, source, calls) == ([], "gemini", [])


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
        {"id": 1, "category": "top", "warmth": 2}, {"id": 2, "category": "bottom"},
        {"id": 3, "category": "shoes"}, {"id": 4, "category": "outer"},
        {"id": 5, "category": "top", "warmth": 2}, {"id": 6, "category": "accessory"},
    ]}
    items = validate_outfit([4, 3, 2, 1, 6], by_id, COND)
    assert [i["role"] for i in items] == ["top", "bottom", "shoes", "outer", "accessory"]
    with pytest.raises(ValueError, match="same warmth"):
        validate_outfit([1, 5, 2, 3, 4], by_id, COND)
    with pytest.raises(ValueError, match="exactly one outer"):
        validate_outfit([1, 2, 3], by_id, COND)


COLD = Conditions(temperature=5.0, wet=False, level=3, season="winter")
LAYERS = {g["id"]: g for g in [
    {"id": 1, "category": "top", "warmth": 2},
    {"id": 2, "category": "top", "warmth": 3, "layerable": True},
    {"id": 3, "category": "bottom", "warmth": 3},
    {"id": 4, "category": "shoes", "warmth": 3},
    {"id": 5, "category": "coat", "warmth": 4},
    {"id": 6, "category": "outer", "warmth": 2, "layerable": True},
    {"id": 7, "category": "top", "warmth": 2, "layerable": True},
    {"id": 8, "category": "top", "warmth": 1},
]}


def test_a_mid_layer_goes_between_base_top_and_coat():
    items = validate_outfit([5, 4, 3, 2, 1], LAYERS, COLD)
    assert [(i["id"], i["role"]) for i in items] == [
        (1, "top"), (2, "mid"), (3, "bottom"), (4, "shoes"), (5, "outer")]


def test_shirt_blazer_and_coat_pass_on_a_cold_business_day():
    business = Conditions(temperature=5.0, wet=False, level=4, season="winter")
    items = validate_outfit([1, 6, 5, 3, 4], LAYERS, business)
    assert {i["id"]: i["role"] for i in items}[6] == "mid"


def test_mid_layer_rules():
    with pytest.raises(ValueError, match="not a mid layer for today"):
        validate_outfit([1, 2, 3, 4], LAYERS, Conditions(temperature=20.0, wet=False, level=3,
                                                         season="summer"))
    with pytest.raises(ValueError, match="not a mid layer"):
        validate_outfit([8, 7, 3, 4, 5], LAYERS, COLD)  # warmth 2 is too light for a mid layer
    # A mid top and a mid jacket together are fine: shirt, sweater, blazer, coat.
    roles = {i["id"]: i["role"] for i in validate_outfit([1, 2, 6, 3, 4, 5], LAYERS, COLD)}
    assert roles[2] == roles[6] == "mid"
    two_jackets = {**LAYERS, 9: {"id": 9, "category": "outer", "warmth": 3, "layerable": True}}
    with pytest.raises(ValueError):
        validate_outfit([1, 6, 9, 3, 4, 5], two_jackets, COLD)  # two mid jackets
    too_light = {**LAYERS, 6: {**LAYERS[6], "_mid_only": True}}
    with pytest.raises(ValueError, match="too light for the outer layer"):
        validate_outfit([1, 3, 4, 6], too_light, COLD)


def use_gemini(monkeypatch, handler, calls=None):
    monkeypatch.setenv("IDRESS_COMPOSER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    get_settings.cache_clear()
    monkeypatch.setattr(compose, "_composer", composer(handler, calls))


def seed_outfit():
    ids = [seed_garment(category=category, warmth=3, formality=4)
           for category in ("top", "bottom", "shoes", "outer")]
    return answer([{"garment_ids": ids, "headline": "Look", "rationale": "Works."}])


def stored_sets():
    with db.connect() as conn:
        return [dict(row) for row in conn.execute("SELECT source, outfits FROM suggestion_set")]


def test_api_uses_the_configured_composer(client, monkeypatch):
    reply = seed_outfit()
    use_gemini(monkeypatch, lambda r: reply)
    body = client.post("/api/suggestions", json={"date": MONDAY, "lang": "en"}).json()
    assert body["source"] == "gemini"
    assert len(body["outfits"]) == 1
    assert "gemini_raw" not in body["outfits"][0]["items"][0]


def test_no_set_and_gemini_failing_stores_nothing(client, monkeypatch):
    seed_outfit()
    use_gemini(monkeypatch, lambda r: httpx.Response(503, json={}))
    response = client.post("/api/suggestions", json={"date": MONDAY, "lang": "en"})
    assert response.status_code == 503
    assert response.json()["detail"] == {"compose_error": "HTTP 503"}
    assert stored_sets() == []


def test_a_failed_refresh_keeps_the_stored_set(client, monkeypatch):
    replies = [seed_outfit()]
    use_gemini(monkeypatch, lambda r: replies[0])
    first = client.post("/api/suggestions", json={"date": MONDAY, "lang": "en"}).json()
    replies[0] = httpx.Response(503, json={})
    response = client.post("/api/suggestions",
                           json={"date": MONDAY, "lang": "en", "refresh": True})
    assert response.status_code == 503
    again = client.post("/api/suggestions", json={"date": MONDAY, "lang": "en"}).json()
    assert again["outfits"] == first["outfits"]
    assert [row["source"] for row in stored_sets()] == ["gemini"]


@pytest.mark.parametrize("source", ["heuristic", "mixed", "fake"])
def test_sets_from_other_engines_are_composed_again(client, monkeypatch, source):
    reply = seed_outfit()
    use_gemini(monkeypatch, lambda r: reply)
    client.post("/api/suggestions", json={"date": MONDAY, "lang": "en"})
    with db.connect() as conn:
        conn.execute("UPDATE suggestion_set SET source = ?", (source,))
    body = client.post("/api/suggestions", json={"date": MONDAY, "lang": "en"}).json()
    assert body["source"] == "gemini"
    assert [row["source"] for row in stored_sets()] == ["gemini"]


def test_unknown_composer_is_refused(client, monkeypatch):
    monkeypatch.setenv("IDRESS_COMPOSER", "heuristic")
    get_settings.cache_clear()
    with pytest.raises(RuntimeError, match="use gemini or fake"):
        compose.get_composer()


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


def test_a_failed_look_around_a_garment_keeps_the_set(client, monkeypatch):
    replies = [seed_outfit()]
    use_gemini(monkeypatch, lambda r: replies[0])
    today = dt.date.today().isoformat()
    first = client.post("/api/suggestions", json={"date": today, "lang": "en"}).json()
    replies[0] = httpx.Response(429, json={})
    garment = first["outfits"][0]["items"][0]["id"]
    response = client.post("/api/suggestions/around", json={"garment_id": garment, "lang": "en"})
    assert response.status_code == 503
    assert response.json()["detail"] == {"compose_error": "HTTP 429"}
    again = client.post("/api/suggestions", json={"date": today, "lang": "en"}).json()
    assert again["outfits"] == first["outfits"]


def test_two_jackets_of_the_same_warmth_layer_by_rain_and_mid_only():
    from app.suggest import assign_roles
    blazer = {"id": 1, "category": "outer", "warmth": 3, "layerable": True}
    rain = {"id": 2, "category": "outer", "warmth": 3, "water_resistant": True}
    assert {i["id"]: i["role"] for i in assign_roles([rain, blazer])} == {1: "mid", 2: "outer"}
    only_mid = {**blazer, "warmth": 4, "_mid_only": True}
    assert {i["id"]: i["role"] for i in assign_roles([rain, only_mid])} == {1: "mid", 2: "outer"}
    with pytest.raises(ValueError, match="same warmth"):
        assign_roles([blazer, {**blazer, "id": 3}])


def test_a_light_rain_jacket_needs_a_mid_layer_on_a_cold_day():
    from app.compose import validate_outfit
    from app.suggest import Conditions
    day = Conditions(temperature=1, wet=True, level=3, season="winter")
    base = {"id": 1, "category": "top", "warmth": 2, "layerable": True, "formality": 3}
    sweater = {"id": 2, "category": "top", "warmth": 4, "layerable": True, "formality": 3}
    bottom = {"id": 3, "category": "bottom", "warmth": 3, "formality": 3}
    shoes = {"id": 4, "category": "shoes", "warmth": 3, "formality": 3}
    rain = {"id": 5, "category": "outer", "warmth": 3, "water_resistant": True,
            "formality": 3, "_needs_mid": True}
    by_id = {g["id"]: g for g in (base, sweater, bottom, shoes, rain)}
    with pytest.raises(ValueError, match="needs a warm layer"):
        validate_outfit([1, 3, 4, 5], by_id, day)
    roles = {i["id"]: i["role"] for i in validate_outfit([1, 2, 3, 4, 5], by_id, day)}
    assert roles == {1: "top", 2: "mid", 3: "bottom", 4: "shoes", 5: "outer"}
    # A warm sweater on its own is warm enough under the rain jacket.
    assert validate_outfit([2, 3, 4, 5], by_id, day)


def test_a_mid_top_and_a_mid_jacket_together_under_a_rain_jacket():
    from app.compose import validate_outfit
    from app.suggest import Conditions
    day = Conditions(temperature=1, wet=True, level=2, season="winter")
    garments = [
        {"id": 1, "category": "top", "warmth": 2, "layerable": True, "formality": 2},
        {"id": 2, "category": "top", "warmth": 3, "layerable": True, "formality": 2},
        {"id": 3, "category": "outer", "warmth": 3, "layerable": True, "formality": 2,
         "_mid_only": True},
        {"id": 4, "category": "outer", "warmth": 3, "water_resistant": True, "formality": 2,
         "_needs_mid": True},
        {"id": 5, "category": "bottom", "warmth": 3, "formality": 2},
        {"id": 6, "category": "shoes", "warmth": 3, "formality": 2},
        {"id": 7, "category": "top", "warmth": 4, "layerable": True, "formality": 2},
    ]
    by_id = {g["id"]: g for g in garments}
    roles = {i["id"]: i["role"] for i in validate_outfit([1, 2, 3, 4, 5, 6], by_id, day)}
    assert roles == {1: "top", 2: "mid", 3: "mid", 4: "outer", 5: "bottom", 6: "shoes"}
    with pytest.raises(ValueError):
        validate_outfit([1, 2, 7, 4, 5, 6], by_id, day)  # three tops
