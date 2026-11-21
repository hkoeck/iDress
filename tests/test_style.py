import json

import httpx
import pytest

from app import style as style_module
from app.compose import build_prompt
from app.config import get_settings
from app.suggest import Conditions, compose_heuristic, style_rank
from tests.conftest import HERWIG, KERSTIN, MONDAY, seed_garment

STYLE = {"styles": ["classic", "minimal"], "colors_like": ["navy"], "colors_avoid": ["pink"],
         "patterns_avoid": ["printed"], "notes": "kein Sakko ohne Anlass"}
COND = Conditions(temperature=12, wet=False, level=3, season="autumn")


def test_style_is_saved_per_person(client):
    saved = client.patch(f"/api/persons/{HERWIG}", json={"style": STYLE}).json()
    assert saved["style"] == STYLE
    kerstin = client.get("/api/persons").json()["persons"][1]
    assert kerstin["style"]["styles"] == []


@pytest.mark.parametrize("bad", [
    {"styles": ["goth"]}, {"colors_like": ["beige"]}, {"patterns_avoid": ["dotted"]},
    {"notes": "x" * 501}, {"styles": ["classic", "minimal", "casual", "sporty", "elegant"]},
])
def test_style_values_are_validated(client, bad):
    assert client.patch(f"/api/persons/{HERWIG}", json={"style": bad}).status_code == 422


def test_favourite_flag(client):
    garment_id = seed_garment()
    saved = client.patch(f"/api/garments/{garment_id}", json={"favorite": True}).json()
    assert saved["favorite"] is True


def garment(gid, category, hex_color, pattern="solid", favorite=False):
    return {"id": gid, "category": category, "colors": [{"name": "x", "hex": hex_color}],
            "pattern": pattern, "favorite": favorite, "formality": 3, "warmth": 3,
            "wear_count": 0, "_season_fit": True}


def test_style_rank():
    assert style_rank(garment(1, "top", "#1a2b4c"), STYLE) < 0           # liked navy
    assert style_rank(garment(2, "top", "#ff69b4"), STYLE) > 0           # avoided pink
    assert style_rank(garment(3, "top", "#808080", "printed"), STYLE) > 0
    assert style_rank(garment(4, "top", "#808080", favorite=True), None) < 0


def test_heuristic_prefers_favourites_and_liked_colours():
    tops = [garment(1, "top", "#ff69b4"), garment(2, "top", "#1a2b4c"),
            garment(3, "top", "#808080", favorite=True)]
    rest = [garment(10, "bottom", "#808080"), garment(11, "shoes", "#000000"),
            garment(12, "outer", "#000000")]
    first = compose_heuristic(tops + rest, COND, 3, STYLE)[0]
    assert first["items"][0]["id"] == 3
    order = [o["items"][0]["id"] for o in compose_heuristic(tops + rest, COND, 3, STYLE)]
    assert order == [3, 2, 1]


def test_style_goes_into_the_prompt():
    candidates = [{**garment(1, "top", "#1a2b4c", favorite=True), "subcategory": "Hemd",
                   "materials": []}]
    prompt = build_prompt(candidates, COND, {"temp_min": 8, "temp_max": 14}, "de", 3,
                          style=STYLE)
    assert "classic, minimal" in prompt and "avoid the colours: pink" in prompt
    assert "kein Sakko ohne Anlass" in prompt
    assert '"favorite": true' in prompt
    assert "own style" not in build_prompt(candidates, COND, {"temp_min": 8, "temp_max": 14},
                                           "de", 3, style={"styles": []})


def test_style_suggestion_from_feedback(client, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    get_settings.cache_clear()
    assert client.post(f"/api/persons/{HERWIG}/style/suggest").status_code == 409  # no feedback

    ids = [seed_garment(category=c, subcategory=f"my {c}") for c in ("top", "bottom", "shoes")]
    client.post("/api/suggestions/feedback", json={
        "date": MONDAY, "garment_ids": ids, "decision": "rejected", "comment": "zu bunt"})
    prompts = []
    answer = {"styles": ["minimal"], "colors_like": [], "colors_avoid": [],
              "patterns_avoid": ["printed"], "notes": "nichts Buntes"}

    def fake_post(url, json=None, headers=None, timeout=None):
        prompts.append(json["contents"][0]["parts"][0]["text"])
        text = __import__("json").dumps(answer)
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"candidates": [{"content": {"parts": [{"text": text}]}}]})

    monkeypatch.setattr(style_module.httpx, "post", fake_post)
    proposal = client.post(f"/api/persons/{HERWIG}/style/suggest").json()
    assert proposal == answer
    assert '"zu bunt"' in prompts[0] and "my top" in prompts[0]
    # Only a proposal: nothing is saved.
    assert client.get("/api/persons").json()["persons"][0]["style"]["styles"] == []

    # Empty fields of a proposal keep what the person already set.
    client.patch(f"/api/persons/{HERWIG}", json={"style": {"colors_like": ["navy"], "notes": "x"}})
    answer.update(notes="", colors_like=[])
    merged = client.post(f"/api/persons/{HERWIG}/style/suggest").json()
    assert merged["colors_like"] == ["navy"] and merged["notes"] == "x"
    assert merged["styles"] == ["minimal"]


def test_style_suggestion_needs_a_key(client):
    assert client.post(f"/api/persons/{KERSTIN}/style/suggest").status_code == 409
    assert client.post("/api/persons/99/style/suggest").status_code == 404


def test_api_suggestions_use_the_style(client):
    for category in ("top", "bottom", "shoes", "outer"):
        seed_garment(category=category, warmth=3, formality=4)
    pink = seed_garment(category="top", warmth=3, formality=4,
                        colors=[{"name": "pink", "hex": "#ff69b4"}])
    fav = seed_garment(category="top", warmth=3, formality=4, favorite=1)
    client.patch(f"/api/persons/{HERWIG}", json={"style": STYLE})
    body = client.post("/api/suggestions", json={"date": MONDAY}).json()
    tops = [i["id"] for o in body["outfits"] for i in o["items"] if i["role"] == "top"]
    assert tops[0] == fav and tops[-1] == pink
    assert json.dumps(body)  # serialisable
