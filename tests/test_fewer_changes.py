"""Looks to put on without a change: shoes, a warm layer in frost, one jacket."""

import json

import httpx
import pytest

from app.compose import GeminiComposer, build_prompt, completed
from app.suggest import (
    candidate_filter,
    compose_heuristic,
    doubled_jacket,
    lacks_warm_layer,
    shoes_fit_day,
)
from tests.test_cold_morning import (
    COAT,
    CORDUROY,
    DRESS,
    LEATHER,
    TIGHTS,
    TOP,
    TROUSERS,
    day,
    ids,
)
from tests.test_fit_the_day import BLAZER, RAIN_JACKET

PROOF = {**LEATHER, "id": 40, "subcategory": "combat boots", "water_resistant": True}
FLATS = {**LEATHER, "id": 41, "subcategory": "ballet flats", "warmth": 2}
SWEATER = {**TOP, "id": 42, "subcategory": "sweater", "warmth": 4, "layerable": True}
CARDIGAN = {**SWEATER, "id": 43, "subcategory": "cardigan", "warmth": 3}
FLEECE = {**CORDUROY, "id": 44, "subcategory": "fleece jacket"}
LEATHER_JACKET = {**CORDUROY, "id": 45, "subcategory": "leather jacket"}


def test_waterproof_shoes_in_snow():
    snow, _ = day(-3, 1, precipitation=6, snowfall=4)
    assert snow.snow
    assert ids([LEATHER, PROOF], snow) == {40}
    assert ids([LEATHER], snow) == {3}  # nothing better there
    assert ids([LEATHER, PROOF], day(-3, 1)[0]) == {3, 40}


@pytest.mark.parametrize(("name", "worn"), [
    ("chelsea boots", False), ("Stiefeletten", False), ("Chelsea-Boots", False),
    ("Bootsschuhe", True), ("ballet flats", True)])
def test_no_boots_on_a_warm_day(name, worn):
    shoes = {**LEATHER, "subcategory": name}
    assert shoes_fit_day(shoes, day(17, 26)[0]) == worn
    assert shoes_fit_day(shoes, day(12, 20)[0])
    assert shoes_fit_day(shoes, day(17, 26, precipitation=2)[0])


def test_boots_come_back_when_there_is_nothing_else():
    cond, _ = day(17, 26)
    [boots] = candidate_filter([LEATHER], cond)
    assert boots["_relaxed"]


def look(*garments):
    return [{**g, "role": role} for role, g in garments]


@pytest.mark.parametrize(("items", "level", "missing"), [
    (look(("top", TOP), ("outer", COAT)), 3, True),
    (look(("top", TOP), ("mid", CARDIGAN), ("outer", COAT)), 3, False),
    (look(("top", SWEATER), ("outer", COAT)), 3, False),
    (look(("onepiece", DRESS), ("outer", COAT)), 3, True),
    (look(("onepiece", DRESS), ("outer", COAT)), 4, False),
])
def test_a_warm_layer_in_frost(items, level, missing):
    assert lacks_warm_layer(items, day(-6, 0, level=level)[0]) == missing
    assert not lacks_warm_layer(items, day(1, 8, level=level)[0])


def test_a_forgotten_sweater_is_added_and_an_unused_one_first():
    cond, _ = day(-6, 0)
    shown = candidate_filter([TOP, TROUSERS, LEATHER, COAT, SWEATER, CARDIGAN], cond)
    chosen = [1, 2, 3, 5]
    assert completed(chosen, shown, cond, {}) == [*chosen, 42]
    assert completed(chosen, shown, cond, {}, frozenset({42})) == [*chosen, 43]
    assert completed([42, 2, 3, 5], shown, cond, {}) == [42, 2, 3, 5]
    # Without any sweater the look stays as it is.
    assert completed(chosen, [g for g in shown if g["id"] < 40], cond, {}) == chosen


def test_the_rules_alone_layer_every_look_in_frost():
    cond, _ = day(-6, 0)
    garments = [TOP, {**TOP, "id": 50}, {**TOP, "id": 51}, TROUSERS, {**TROUSERS, "id": 52},
                LEATHER, COAT, SWEATER, CARDIGAN]
    looks = compose_heuristic(candidate_filter(garments, cond), cond)
    assert looks and not any(lacks_warm_layer(o["items"], cond) for o in looks)


@pytest.mark.parametrize(("under", "outer", "low", "high", "extra", "doubled"), [
    (BLAZER, LEATHER_JACKET, 7, 21, {}, True),
    (BLAZER, LEATHER_JACKET, 7, 21, {"level": 4}, False),
    (BLAZER, RAIN_JACKET, 12, 18, {"precipitation": 5}, False),
    (LEATHER_JACKET, RAIN_JACKET, 7, 12, {"precipitation": 9}, True),
    (LEATHER_JACKET, RAIN_JACKET, -6, 0, {}, False),
    (LEATHER_JACKET, COAT, 1, 5, {}, False),
    (FLEECE, RAIN_JACKET, 7, 12, {"precipitation": 9}, False),
])
def test_one_jacket_is_enough(under, outer, low, high, extra, doubled):
    items = look(("mid", under), ("outer", outer))
    assert (doubled_jacket(items, day(low, high, **extra)[0]) is not None) == doubled


def test_no_blazer_over_a_sweater_under_a_jacket():
    cond, _ = day(7, 12, precipitation=9)
    items = look(("mid", CARDIGAN), ("mid", BLAZER), ("outer", RAIN_JACKET))
    assert doubled_jacket(items, cond)["id"] == BLAZER["id"]


def test_jackets_that_fit_under_nothing_are_not_offered():
    garments = [TOP, TROUSERS, LEATHER, BLAZER, LEATHER_JACKET]
    assert ids(garments, day(7, 21)[0]) == {1, 2, 3, 45}
    assert BLAZER["id"] in ids([*garments, {**COAT, "warmth": 3}], day(7, 21)[0])
    # Without a warmer jacket the blazer is the jacket.
    assert BLAZER["id"] in ids(garments[:4], day(7, 21)[0])


def test_a_second_jacket_is_taken_out_together_with_the_text_about_it():
    cond, weather = day(7, 21)
    garments = [TOP, TROUSERS, LEATHER, BLAZER, LEATHER_JACKET]
    # Not from the filter, which would leave the blazer out.
    shown = [{**g, "_season_fit": True} for g in garments]
    text = {"headline_de": "Blazer", "headline_en": "Blazer", "rationale_de": "Der Blazer passt.",
            "rationale_en": "The blazer fits."}
    answer = {"outfits": [{"garment_ids": [1, 2, 3, 4, 45], **text}]}
    transport = httpx.MockTransport(lambda _request: httpx.Response(200, json={
        "candidates": [{"content": {"parts": [{"text": json.dumps(answer)}]}}]}))
    composer = GeminiComposer("key", "model", httpx.Client(transport=transport))
    [outfit], _ = composer.compose(shown, cond, weather)
    assert {i["id"] for i in outfit["items"]} == {1, 2, 3, 45}
    assert "rationale" not in outfit and "headline" not in outfit and outfit["rationale_key"]


def test_the_prompt_says_so():
    cold, weather = day(-6, 0)
    assert "freezing" in build_prompt([], cold, weather, 3)
    mild, weather = day(7, 21)
    text = build_prompt([], mild, weather, 3)
    assert "nor for a blazer" in text and "freezing" not in text


SKIRT_SUIT = {**DRESS, "id": 60, "category": "onepiece", "subcategory": "Kostüm", "warmth": 3,
              "formality": 4}


def test_a_skirt_suit_leaves_the_legs_bare_and_has_its_own_jacket():
    cond, _ = day(-6, 0, level=4)
    shown = candidate_filter([SKIRT_SUIT, LEATHER, COAT, BLAZER, TIGHTS], cond)
    assert SKIRT_SUIT["id"] not in ids([SKIRT_SUIT, TOP, TROUSERS, LEATHER, COAT], cond)
    assert TIGHTS["id"] in completed([60, 3, 5], shown, cond, {})
    [first, *_] = compose_heuristic(shown, cond)
    assert BLAZER["id"] not in {i["id"] for i in first["items"]}
    worn = look(("onepiece", SKIRT_SUIT), ("mid", BLAZER), ("outer", COAT))
    assert doubled_jacket(worn, cond)["id"] == BLAZER["id"]
    jumpsuit = {**SKIRT_SUIT, "subcategory": "jumpsuit"}
    assert not doubled_jacket(look(("onepiece", jumpsuit), ("mid", BLAZER), ("outer", COAT)), cond)


def test_a_stopgap_in_snow_is_waterproof_if_there_is_one():
    snow, _ = day(-3, 1, level=5, precipitation=6, snowfall=4)
    loafers = {**LEATHER, "id": 61, "subcategory": "loafers", "formality": 3}
    casual = [{**LEATHER, "id": n, "formality": 3} for n in (62, 63)]
    assert 40 in ids([loafers, *casual, PROOF], snow)


def test_loafers_are_no_stopgap_next_to_winter_boots():
    snow, _ = day(-3, 1, level=5, precipitation=6, snowfall=4)
    boots = {**LEATHER, "id": 64, "subcategory": "Chelsea boots", "formality": 3, "warmth": 3,
             "season_tags": ["autumn", "winter"]}
    loafers = {**boots, "id": 65, "subcategory": "loafers", "season_tags": ["summer", "autumn"]}
    assert ids([boots, loafers], snow) == {64}
    assert ids([loafers], snow) == {65}
