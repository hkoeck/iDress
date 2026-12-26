"""Pieces nobody photographs, and the hints that hold for the whole day."""

import pytest

from app import context
from app.basics import kind_of
from app.compose import completed, validate_outfit
from app.images import SWATCH_HEX, color_key
from app.notify import morning_notification
from app.suggest import candidate_filter
from app.tips import day_tips, share_umbrella
from tests.conftest import WEATHER, seed_garment, upload
from tests.test_cold_morning import COAT, DRESS, LEATHER, TIGHTS, TOP, TROUSERS, WARDROBE, day


@pytest.mark.parametrize(("category", "name", "kind"), [
    ("legwear", "wool tights", "tights"), ("accessory", "Strickschal", "scarf"),
    ("accessory", "beanie", "hat"), ("accessory", "Mütze", "hat"),
    ("accessory", "Lederhandschuhe", "gloves"), ("accessory", "belt", None),
    ("accessory", None, None), ("top", "scarf-neck blouse", None),
])
def test_kinds(category, name, kind):
    assert kind_of({"category": category, "subcategory": name}) == kind


def add(client, **new):
    response = client.post("/api/basics", json={"kind": "tights", "colors": ["black"], **new})
    assert response.status_code == 201, response.text
    return response.json()["ids"]


def test_one_piece_per_colour_with_a_drawing_in_that_colour(client):
    black, red = add(client, colors=["black", "red", "black"], warmth=4)
    piece = client.get(f"/api/garments/{red}").json()
    assert (piece["category"], piece["subcategory"], piece["warmth"]) == (
        "legwear", "Sehr warme Strumpfhose", 4)
    assert piece["colors"] == [{"name": "red", "hex": SWATCH_HEX["red"]}]
    assert piece["confirmed_at"]  # nothing to review
    photo = client.get(f"/api/garments/{red}/photo")
    assert photo.headers["content-type"].startswith("image/svg")
    assert SWATCH_HEX["red"] in photo.text
    assert [g["id"] for g in client.get("/api/basics").json()["tights"]] == [black, red]


def test_accessories_are_for_the_cold(client):
    [scarf] = add(client, kind="scarf", lang="en", warmth=2)
    piece = client.get(f"/api/garments/{scarf}").json()
    assert (piece["category"], piece["subcategory"], piece["warmth"]) == ("accessory", "Scarf", 4)


@pytest.mark.parametrize("wrong", [
    {"colors": []}, {"colors": ["multi"]}, {"warmth": 5}, {"kind": "belt"}])
def test_wrong_input_is_refused(client, wrong):
    body = {"kind": "tights", "colors": ["black"], **wrong}
    assert client.post("/api/basics", json=body).status_code == 422


def test_retired_pieces_are_offered_again_and_only_the_own_ones(client):
    [mine] = add(client)
    client.patch(f"/api/garments/{mine}", json={"status": "retired"})
    [found] = client.get("/api/basics").json()["tights"]
    assert (found["id"], found["status"]) == (mine, "retired")
    assert client.get("/api/basics", headers={"X-Person": "2"}).json()["tights"] == []


def test_the_swatches_are_named_like_the_colour_filter():
    source = (context.__file__.rsplit("/", 2)[0] + "/static/js/settings.js")
    with open(source) as file:
        text = file.read()
    for name, value in SWATCH_HEX.items():
        assert f'{name}: "{value}"' in text
        assert color_key(value) == name, name


def test_a_colour_without_a_name_gets_one(client):
    piece = upload(client)
    saved = client.patch(f"/api/garments/{piece}", json={
        "colors": [{"name": "", "hex": "#a9443a"}, {"name": "Taubenblau", "hex": "#46709f"}]})
    assert [c["name"] for c in saved.json()["colors"]] == ["red", "Taubenblau"]


def test_tights_go_with_an_evening_dress():
    cond, _ = day(0, 4, level=5)
    evening = {**DRESS, "formality": 5}
    shown = candidate_filter([evening, {**LEATHER, "formality": 5}, COAT, TIGHTS], cond)
    assert TIGHTS["id"] in {g["id"] for g in shown}
    chosen = completed([evening["id"], LEATHER["id"], COAT["id"]], shown, cond, {})
    assert TIGHTS["id"] in chosen
    assert validate_outfit(chosen, {g["id"]: g for g in shown}, cond)


SCARF = {**TOP, "id": 30, "category": "accessory", "subcategory": "Schal"}
GLOVES = {**SCARF, "id": 31, "subcategory": "Handschuhe"}


def keys(garments, low, high, **extra):
    cond, weather = day(low, high, **extra)
    return [tip["key"] for tip in day_tips(garments, cond, weather)]


def test_the_frost_hint_names_what_the_wearer_has():
    cond, weather = day(-6, 0)
    assert day_tips(WARDROBE, cond, weather) == [{"key": "tip.frost", "args": {"low": -6}}]
    [tip] = day_tips([GLOVES, SCARF, {**SCARF, "subcategory": "Mütze", "status": "retired"}],
                     cond, weather)
    assert tip["args"]["pieces"] == ["scarf", "gloves"]
    text = morning_notification({"chosen_formality": 3, "outfits": [{"items": [SCARF]}],
                                 "tips": [tip]}, weather, "de", None).message
    assert text.endswith("Gefühlt bis -6 °C: Schal und Handschuhe dazu.")


def test_hints_of_the_day():
    assert keys([], 7, 21) == ["tip.layers"]
    assert keys([], 11, 15) == [] and keys([], -6, 0, level=1) == []
    assert keys([], -6, 0, source="mock") == []


def test_the_umbrella_is_mentioned_once():
    umbrella, boots = {"key": "tip.umbrella", "args": {}}, {"key": "tip.rain_boots", "args": {}}
    looks = [{"tips": [boots, umbrella]}, {"tips": [umbrella]}]
    assert share_umbrella([], looks) == [umbrella]
    assert looks == [{"tips": [boots]}, {"tips": []}]
    looks = [{"tips": [umbrella]}, {"tips": []}]
    assert share_umbrella([], looks) == [] and looks[0]["tips"] == [umbrella]


def test_the_api_says_it_once_a_day(client, monkeypatch):
    frost = {**WEATHER, "temp_min": -6.0, "temp_max": 0.0}
    monkeypatch.setattr(context, "fetch_weather", lambda _date: dict(frost))
    for garment in [{**TOP, "warmth": 4}, {**TOP, "warmth": 3}, TROUSERS, LEATHER, COAT]:
        seed_garment(**{k: v for k, v in garment.items() if k != "id"})
    body = client.post("/api/suggestions", json={"chosen_formality": 3}).json()
    assert [t["key"] for t in body["tips"]] == ["tip.frost"]
    assert body["outfits"] and all(look["tips"] == [] for look in body["outfits"])


def test_retiring_a_piece_puts_new_looks_together(client):
    for garment in [TOP, {**TOP, "warmth": 3}, TROUSERS, LEATHER, COAT]:
        seed_garment(**{k: v for k, v in garment.items() if k != "id"})
    ask = {"chosen_formality": 3}
    before = client.post("/api/suggestions", json=ask).json()["outfits"]
    gone = next(i["id"] for i in before[0]["items"] if i["role"] == "top")
    client.patch(f"/api/garments/{gone}", json={"status": "retired"})
    after = client.post("/api/suggestions", json=ask).json()["outfits"]
    assert after and all(i["id"] != gone for look in after for i in look["items"])
