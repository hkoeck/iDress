"""Bare legs, the way to work in the morning, and the practical hints of a look."""

import re
from pathlib import Path

import pytest

from app import gaps
from app.compose import completed, validate_outfit
from app.notify import TEXTS, morning_notification
from app.suggest import Conditions, candidate_filter, conditions
from app.tips import look_tips
from tests.test_fit_the_day import BLAZER, COAT, LEATHER, RAIN_JACKET, RUBBER, TOP, TROUSERS

DRESS = {**TOP, "id": 20, "category": "dress", "subcategory": "denim dress"}
SKIRT = {**TOP, "id": 21, "category": "skirt", "subcategory": "midi skirt"}
TIGHTS = {**TOP, "id": 22, "category": "legwear", "subcategory": "Warme Strumpfhose", "warmth": 3}
CORDUROY = {**BLAZER, "id": 23, "subcategory": "corduroy jacket", "layerable": True}
WINDBREAKER = {**RAIN_JACKET, "id": 24, "subcategory": "windbreaker"}
WARDROBE = [TOP, TROUSERS, LEATHER, COAT, BLAZER, CORDUROY, DRESS, SKIRT]


def day(low, high, level=3, **extra):
    weather = {"temp_min": low, "temp_max": high, "precipitation": 0, "precip_probability": 5,
               "wind_max": 5, "source": "test", **extra}
    return conditions({"weather_json": weather, "chosen_formality": level,
                       "season": "spring"}), weather


def ids(garments, cond, **extra):
    return {g["id"] for g in candidate_filter(garments, cond, **extra)}


@pytest.mark.parametrize(("low", "high", "worn"), [
    (-3, 1, False),   # snow
    (7, 12, False),   # a cold, wet day
    (7, 21, False),   # mild on average, cold on the way to work
    (9, 21, True),
    (17, 26, True),
])
def test_no_bare_legs_in_the_cold(low, high, worn):
    cond, _ = day(low, high)
    assert ({20, 21} <= ids(WARDROBE, cond)) == worn
    assert {20, 21} <= ids([*WARDROBE, TIGHTS], cond) or not cond.bare_legs_cold


def test_at_home_bare_legs_are_fine():
    assert not day(-3, 1, level=1)[0].bare_legs_cold


def test_an_evening_dress_goes_under_the_coat():
    assert day(-3, 1, level=4)[0].bare_legs_cold and not day(-3, 1, level=5)[0].bare_legs_cold


def test_tights_the_model_forgot_are_added():
    cond, _ = day(-3, 1)
    shown = candidate_filter([*WARDROBE, {**TOP, "id": 25, "warmth": 4, "layerable": True},
                              TIGHTS], cond)
    chosen = completed([20, 25, 3, 5], shown, cond, {})
    assert 22 in chosen
    assert validate_outfit(chosen, {g["id"]: g for g in shown}, cond)
    assert 22 not in completed([1, 2, 3, 5], shown, cond, {})


def test_only_a_skirt_left_is_still_a_look():
    cond, _ = day(-3, 1)
    found = candidate_filter([TOP, SKIRT, LEATHER, COAT], cond)
    assert [g["id"] for g in found if g.get("_relaxed")] == [21]


def outside(garments, cond):
    return {g["id"] for g in candidate_filter(garments, cond)
            if g["category"] == "outer" and not g.get("_mid_only")}


def test_no_blazer_alone_on_a_cold_morning():
    cond, _ = day(7, 21)
    assert outside(WARDROBE, cond) == {23}
    assert outside(WARDROBE, day(11, 17)[0]) == {4, 23}
    # Nothing warmer: better the blazer than no jacket.
    assert outside([TOP, TROUSERS, LEATHER, BLAZER], cond) == {4}


def test_a_thin_rain_jacket_stays_in_the_rain():
    garments = [*WARDROBE, WINDBREAKER, {**RAIN_JACKET, "warmth": 3}]
    assert 24 not in outside(garments, day(7, 21)[0])
    assert 24 in outside(garments, day(7, 21, precipitation=2, precip_probability=90)[0])


def test_who_gets_cold_easily_has_a_colder_morning():
    weather = {"temp_min": 10, "temp_max": 24, "precipitation": 0, "precip_probability": 0}
    ctx = {"weather_json": weather, "chosen_formality": 3, "season": "spring"}
    assert not conditions(ctx).bare_legs_cold
    assert conditions(ctx, 3).bare_legs_cold


def tips(items, low, high, level=3, **extra):
    cond, weather = day(low, high, level, **extra)
    return [t["key"] for t in look_tips(items, cond, weather)]


JACKET = {**CORDUROY, "role": "outer"}
WATERPROOF = {**RAIN_JACKET, "role": "outer"}


@pytest.mark.parametrize(("items", "low", "high", "extra", "expected"), [
    ([{**RUBBER, "role": "shoes"}, WATERPROOF], 7, 12,
     {"precipitation": 9, "precip_probability": 90}, ["tip.rain_boots"]),
    ([JACKET], 7, 12, {"precipitation": 2, "precip_probability": 90}, ["tip.umbrella"]),
    ([JACKET], -6, 0, {}, ["tip.frost"]),
    ([JACKET], 7, 21, {}, ["tip.layers"]),
    ([{**DRESS, "role": "onepiece"}], 0, 4, {}, ["tip.tights"]),
    ([{**DRESS, "role": "onepiece"}, {**TIGHTS, "role": "legwear"}], 0, 4, {}, []),
    ([], 7, 21, {}, []),
    ([JACKET], 11, 15, {}, []),
    ([JACKET], -6, 0, {"source": "mock"}, []),
])
def test_hints(items, low, high, extra, expected):
    assert tips(items, low, high, **extra) == expected


def test_no_hints_at_home():
    assert tips([], -6, 0, level=1) == []


def test_every_hint_has_a_text_in_the_app_and_in_the_notification():
    root = Path(__file__).resolve().parent.parent
    used = set(re.findall(r'"(tip\.\w+)"', (root / "app" / "tips.py").read_text()))
    app = (root / "static" / "i18n.js").read_text()
    assert used
    for key in used:
        assert app.count(f'"{key}":') == 2 and all(key in texts for texts in TEXTS.values())


def test_the_notification_has_the_hint_instead_of_the_rationale():
    look = {"items": [{"category": "coat", "subcategory": "Mantel"}], "rationale": "Schön.",
            "tips": [{"key": "tip.frost", "args": {"low": -6}}]}
    text = morning_notification({"chosen_formality": 3, "outfits": [look]},
                                day(-6, 0)[1], "de", None).message
    assert "Gefühlt bis -6 °C" in text and "Schön" not in text


def test_the_button_in_the_wardrobe_closes_the_gap(client, monkeypatch):
    monkeypatch.setattr(gaps.context, "season_for", lambda _date: "winter")
    for garment in [*[{**TOP, "warmth": 4}] * 6, TROUSERS, LEATHER, COAT, DRESS, SKIRT]:
        from tests.conftest import seed_garment
        seed_garment(**{k: v for k, v in garment.items() if k != "id"})

    def ask():
        return [g["key"] for g in client.get("/api/gaps").json()["gaps"]]

    assert "legwear" in ask()
    # The body the button sends (static/js/wardrobe.js).
    answer = client.post("/api/garments/manual", json={
        "category": "legwear", "subcategory": "Warme Strumpfhose", "pattern": "solid",
        "colors": [{"name": "Schwarz", "hex": "#1c1c1e"}], "materials": [], "season_tags": [],
        "warmth": 3, "formality": 3, "water_resistant": False, "layerable": False})
    assert answer.status_code == 201
    assert "legwear" not in ask()
    photo = client.get(f"/api/garments/{answer.json()['id']}/photo")
    assert photo.headers["content-type"].startswith("image/svg")


def test_conditions_without_a_morning_behave_as_before():
    assert not Conditions(temperature=14, wet=False, level=3, season="spring").cold_morning
