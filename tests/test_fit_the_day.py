"""Clothes for the waking hours: daytime weather, blazers and shoes."""

import pytest

from app.compose import build_prompt, completed, validate_outfit
from app.context import day_weather
from app.notify import morning_notification
from app.suggest import Conditions, assign_roles, candidate_filter, conditions

BASE = {"status": "active", "extract_state": "done", "water_resistant": False, "colors": [],
        "pattern": "solid", "season_tags": [], "wear_count": 0, "formality": 3, "materials": []}
TOP = {**BASE, "id": 1, "category": "top", "subcategory": "shirt", "warmth": 2}
TROUSERS = {**BASE, "id": 2, "category": "bottom", "subcategory": "chinos", "warmth": 2}
LEATHER = {**BASE, "id": 3, "category": "shoes", "subcategory": "boots", "warmth": 3,
           "materials": ["leather"]}
BLAZER = {**BASE, "id": 4, "category": "outer", "subcategory": "Blazer", "warmth": 3}
COAT = {**BASE, "id": 5, "category": "coat", "subcategory": "wool coat", "warmth": 4}
SUEDE = {**LEATHER, "id": 6, "materials": ["Wildleder"]}
RUBBER = {**LEATHER, "id": 7, "subcategory": "rain boots", "materials": ["rubber"],
          "water_resistant": True}
RAIN_JACKET = {**BASE, "id": 8, "category": "outer", "subcategory": "rain jacket", "warmth": 2,
               "water_resistant": True}
WARDROBE = [TOP, TROUSERS, LEATHER, BLAZER, COAT, SUEDE, RUBBER]


def day(temperature, level=3, **extra):
    return Conditions(**{"temperature": temperature, "wet": False, "level": level,
                         "season": "spring", **extra})


def hourly(**at):
    """24 mild, dry hours; `key={hour: value}` changes single ones."""
    base = {"temperature_2m": 15.0, "apparent_temperature": 14.0, "precipitation": 0.0,
            "snowfall": 0.0, "precipitation_probability": 5, "wind_speed_10m": 8.0,
            "weather_code": 1}
    return {key: [at.get(key, {}).get(h, value) for h in range(24)] for key, value in base.items()}


def weather(**at):
    return conditions({"weather_json": day_weather(hourly(**at)), "chosen_formality": 3,
                       "season": "spring"})


def test_frost_and_rain_of_the_night_do_not_count():
    night = {h: 4.0 for h in range(5)}
    data = day_weather(hourly(temperature_2m={4: -3.0}, precipitation=night,
                              precipitation_probability={2: 95}, weather_code={2: 63}))
    assert (data["temp_min"], data["precipitation"], data["precip_probability"]) == (15.0, 0, 5)
    assert data["weather_code"] == 1
    cond = weather(precipitation=night, precipitation_probability={2: 95})
    assert not cond.wet and not cond.soaked


def test_missing_hours_are_skipped():
    assert day_weather(hourly(precipitation={9: None}))["precipitation"] == 0


def test_the_temperature_is_the_mean_of_the_day():
    assert weather(apparent_temperature={7: 0.0}).temperature == 13.0


@pytest.mark.parametrize(("rain", "wet", "soaked"), [(0.5, False, False), (1.5, True, False),
                                                      (3.0, True, True)])
def test_how_wet_a_day_is(rain, wet, soaked):
    cond = weather(precipitation={12: rain})
    assert (cond.wet, cond.soaked) == (wet, soaked)


def test_snow_is_not_rain():
    cond = weather(precipitation={9: 5.0}, snowfall={9: 3.5}, precipitation_probability={9: 95})
    assert cond.snow and not cond.wet and not cond.soaked


def shoes(cond):
    return {g["id"] for g in candidate_filter(WARDROBE, cond) if g["category"] == "shoes"}


@pytest.mark.parametrize(("cond", "expected"), [
    (day(8), {3, 6}),
    (day(8, wet=True), {3}),
    (day(8, wet=True, soaked=True), {7}),
    (day(-4, snow=True), {3}),
])
def test_shoes_follow_the_ground(cond, expected):
    assert shoes(cond) == expected


def test_only_suede_shoes_still_give_a_look_in_rain():
    found = candidate_filter([TOP, TROUSERS, SUEDE, COAT], day(8, wet=True))
    assert [g["id"] for g in found if g["category"] == "shoes" and g["_relaxed"]] == [6]


def look(ids, cond, wardrobe=WARDROBE):
    by_id = {g["id"]: g for g in candidate_filter(wardrobe, cond)}
    return {i["id"]: i["role"] for i in validate_outfit(ids, by_id, cond)}


def test_a_blazer_is_no_winter_jacket():
    with pytest.raises(ValueError, match="too light"):
        look([1, 2, 3, 4], day(6))
    assert look([1, 2, 3, 4, 5], day(6))[4] == "mid"


def test_a_blazer_is_the_jacket_on_a_mild_day():
    assert look([1, 2, 3, 4], day(13))[4] == "outer"


@pytest.mark.parametrize(("temperature", "level"), [(20, 3), (22, 4), (29, 5)])
def test_a_blazer_is_welcome_on_a_warm_day(temperature, level):
    wardrobe = [{**g, "formality": level} for g in WARDROBE]
    cond = day(temperature, level)
    assert look([1, 2, 3, 4], cond, wardrobe)[4] == "mid"
    assert look([1, 2, 3], cond, wardrobe)


def test_no_blazer_in_the_heat_below_business():
    assert 4 not in {g["id"] for g in candidate_filter(WARDROBE, day(29))}


def test_a_blazer_goes_under_the_rain_jacket():
    roles = {i["id"]: i["role"] for i in assign_roles([BLAZER, RAIN_JACKET])}
    assert roles == {4: "mid", 8: "outer"}


def test_the_prompt_names_snow_and_the_blazer():
    data = day_weather(hourly())
    warm = build_prompt(WARDROBE, day(22, 4), data, 3)
    assert "Optionally add one blazer" in warm and "add a blazer to a look" in warm
    assert "fresh snow" in build_prompt(WARDROBE, day(-4, snow=True), data, 3)


def test_the_notification_says_snow():
    data = day_weather(hourly(snowfall={9: 3.5}, precipitation={9: 5.0}))
    text = morning_notification({"chosen_formality": 3, "outfits": []}, data, "de", None).message
    assert "Schnee" in text and "Regen" not in text


def complete(ids, cond, wardrobe=WARDROBE, last_seen=None):
    return completed(ids, candidate_filter(wardrobe, cond), cond, last_seen or {})


def test_a_forgotten_coat_is_added():
    assert complete([1, 2, 3, 4], day(6)) == [1, 2, 3, 4, 5]
    assert complete([1, 2, 3], day(6)) == [1, 2, 3, 5]


def test_a_look_with_a_coat_or_without_need_for_one_stays():
    assert complete([1, 2, 3, 5], day(6)) == [1, 2, 3, 5]
    assert complete([1, 2, 3], day(20)) == [1, 2, 3]
    assert complete([1, 2, 3, 4], day(13)) == [1, 2, 3, 4]


def test_the_coat_not_shown_for_longest_is_added():
    second = {**COAT, "id": 9}
    assert complete([1, 2, 3], day(6), [*WARDROBE, second], {5: "2026-12-20"})[-1] == 9


def test_the_added_coat_is_dressy_enough():
    vest = {**COAT, "id": 9, "category": "outer", "subcategory": "down vest", "formality": 2}
    winter_coat = {**COAT, "season_tags": ["winter"], "formality": 4}
    wardrobe = [vest, winter_coat, TOP, TROUSERS, LEATHER]
    assert complete([1, 2, 3], day(8), wardrobe)[-1] == 5


def test_forgotten_trousers_and_shoes_are_added():
    assert complete([1, 5], day(6)) == [1, 5, 2, 3]


def test_a_missing_top_is_not_made_up():
    assert complete([2, 3, 5], day(6)) == [2, 3, 5]


def test_without_any_winter_jacket_the_blazer_is_a_named_stopgap():
    wardrobe = [g for g in WARDROBE if g is not COAT]
    ids = complete([1, 2, 3], day(6), wardrobe)
    by_id = {g["id"]: g for g in candidate_filter(wardrobe, day(6))}
    assert ids == [1, 2, 3, 4] and by_id[4]["_relaxed"]
