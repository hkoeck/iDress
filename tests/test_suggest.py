import pytest

from app.suggest import Conditions, candidate_filter, compose_heuristic, conditions

_next_id = iter(range(1, 10_000))


def garment(category, warmth=3, formality=3, **extra):
    return {
        "id": next(_next_id), "category": category, "warmth": warmth, "formality": formality,
        "status": "active", "extract_state": "done", "water_resistant": False,
        "season_tags": [], "wear_count": 0, **extra,
    }


def cond(temperature=12.0, wet=False, level=3, season="autumn"):
    return Conditions(temperature=temperature, wet=wet, level=level, season=season)


def passes(item, **kwargs) -> bool:
    """Whether the strict rules let the item through (stopgaps do not count)."""
    return any(not g.get("_relaxed") for g in candidate_filter([item], cond(**kwargs)))


@pytest.mark.parametrize(("category", "warmth", "temperature", "expected"), [
    # A light shirt works under a coat in the cold, a t-shirt alone in heat. The
    # base top is worn indoors, so a light top suits any day below 24 °C.
    ("top", 2, 5, True),
    ("top", 2, 28, True),
    ("top", 4, 28, False),
    ("top", 1, 12, True),
    ("top", 1, -5, True),
    ("top", 3, 28, False),
    # Shorts only when warm.
    ("bottom", 1, 26, True),
    ("bottom", 1, 12, False),
    # Outer layers follow the temperature closely.
    ("outer", 5, 0, True),
    ("outer", 5, 12, False),
    ("outer", 2, 12, True),
    ("outer", 4, 5, True),
    ("outer", 2, 5, False),
    ("outer", 2, 26, False),
    # Shoes: boots in the cold, sandals in the heat.
    ("shoes", 4, 0, True),
    ("shoes", 2, 0, False),
    ("shoes", 1, 26, True),
    ("shoes", 1, 12, False),
    # Accessories: belts always, beanies only in the cold.
    ("accessory", 2, 26, True),
    ("accessory", 5, 1, True),
    ("accessory", 5, 12, False),
])
def test_warmth_windows(category, warmth, temperature, expected):
    assert passes(garment(category, warmth=warmth), temperature=temperature) is expected


@pytest.mark.parametrize(("formality", "level", "expected"), [
    (3, 3, True), (2, 3, True), (4, 3, True), (1, 3, False), (5, 3, False),
    (5, 4, True), (2, 4, False),
])
def test_formality_window(formality, level, expected):
    assert passes(garment("top", formality=formality), level=level) is expected


def test_inactive_and_unanalysed_items_are_skipped():
    assert not passes(garment("top", status="laundry"))
    assert not passes(garment("top", extract_state="pending"))


def test_rain_prefers_water_resistant_outer_and_shoes():
    items = [
        garment("outer", warmth=3), garment("outer", warmth=3, water_resistant=True),
        garment("shoes", warmth=3), garment("shoes", warmth=3, water_resistant=True),
        garment("shoes", warmth=1, water_resistant=True),
    ]
    soaked = Conditions(temperature=12, wet=True, soaked=True, level=3, season="autumn")
    result = candidate_filter(items, soaked)
    assert [(g["category"], g["water_resistant"], g["warmth"]) for g in result] == [
        ("outer", True, 3), ("shoes", True, 3),
    ]


def test_rain_keeps_ordinary_items_when_nothing_is_water_resistant():
    items = [garment("outer", warmth=3), garment("shoes", warmth=3)]
    assert len(candidate_filter(items, cond(temperature=12, wet=True))) == 2


def test_rain_jacket_is_allowed_in_warm_rain():
    jacket = garment("outer", warmth=2, water_resistant=True)
    assert passes(jacket, temperature=26, wet=True)
    assert not passes(jacket, temperature=26, wet=False)


def test_season_is_only_a_hint():
    [item] = candidate_filter([garment("top", season_tags=["summer"])], cond(season="winter"))
    assert item["_season_fit"] is False


def test_temperature_offset_makes_the_day_colder():
    ctx = {"weather_json": {"temp_min": 10, "temp_max": 16, "precipitation": 0,
                            "precip_probability": 0},
           "chosen_formality": 3, "season": "autumn"}
    assert conditions(ctx).temperature == 13
    assert conditions(ctx, temp_offset=3).temperature == 10
    assert not conditions(ctx).wet
    wet_ctx = {**ctx, "weather_json": {**ctx["weather_json"], "precip_probability": 60}}
    assert conditions(wet_ctx).wet


def test_heuristic_builds_complete_distinct_outfits():
    items = [garment("top"), garment("top"), garment("bottom"), garment("shoes"),
             garment("outer"), garment("outer")]
    candidates = candidate_filter(items, cond(temperature=12))
    outfits = compose_heuristic(candidates, cond(temperature=12))
    assert len(outfits) == 2
    for outfit in outfits:
        assert [item["role"] for item in outfit["items"]] == ["top", "bottom", "shoes", "outer"]
    assert len({tuple(i["id"] for i in o["items"]) for o in outfits}) == 2


def test_heuristic_needs_shoes_and_an_outer_layer_when_cold():
    no_shoes = [garment("top"), garment("bottom"), garment("outer")]
    assert compose_heuristic(candidate_filter(no_shoes, cond()), cond()) == []
    no_outer = [garment("top"), garment("bottom"), garment("shoes")]
    assert compose_heuristic(candidate_filter(no_outer, cond()), cond()) == []
    warm = [garment("top", warmth=2), garment("bottom", warmth=2), garment("shoes", warmth=2)]
    assert len(compose_heuristic(candidate_filter(warm, cond(temperature=20)),
                                 cond(temperature=20))) == 1


def test_heuristic_uses_one_pieces():
    items = [garment("onepiece", formality=4), garment("shoes", formality=4)]
    outfits = compose_heuristic(candidate_filter(items, cond(temperature=20, level=4)),
                                cond(temperature=20, level=4))
    assert [item["role"] for item in outfits[0]["items"]] == ["onepiece", "shoes"]


def test_dress_gets_tights_when_cold():
    items = [garment("onepiece", subcategory="Strickkleid"), garment("shoes"),
             garment("outer", warmth=4), garment("legwear", subcategory="Strumpfhose")]
    cold = cond(temperature=5)
    outfits = compose_heuristic(candidate_filter(items, cold), cold)
    assert [i["role"] for i in outfits[0]["items"]] == ["onepiece", "shoes", "outer", "legwear"]


def test_no_tights_with_trousers_or_when_warm():
    trousers = [garment("top"), garment("bottom", subcategory="Chino"), garment("shoes"),
                garment("outer", warmth=4), garment("legwear", warmth=3, subcategory="tights")]
    cold = cond(temperature=5)
    outfit = compose_heuristic(candidate_filter(trousers, cold), cold)[0]
    roles = [i["role"] for i in outfit["items"]]
    assert "legwear" not in roles

    skirt = [garment("top", warmth=2), garment("bottom", warmth=2, subcategory="pleated skirt"),
             garment("shoes", warmth=2), garment("legwear", warmth=2, subcategory="tights")]
    warm = cond(temperature=20)
    roles = [i["role"] for i in compose_heuristic(candidate_filter(skirt, warm), warm)[0]["items"]]
    assert "legwear" not in roles


def test_bare_legs():
    from app.suggest import bare_legs
    assert bare_legs({"category": "bottom", "subcategory": "Jeansrock"})
    assert bare_legs({"category": "onepiece", "subcategory": "wrap dress"})
    assert not bare_legs({"category": "onepiece", "subcategory": "Overall"})
    assert not bare_legs({"category": "bottom", "subcategory": "Jeans"})


def test_lounge_needs_neither_shoes_nor_outer_layer():
    items = [garment("top", warmth=3, formality=1), garment("bottom", warmth=3, formality=1)]
    cold_lounge = cond(temperature=2, level=1)
    outfit = compose_heuristic(candidate_filter(items, cold_lounge), cold_lounge)[0]
    assert [i["role"] for i in outfit["items"]] == ["top", "bottom"]


def test_dressy_shoes_and_dresses_are_worn_in_the_cold():
    pumps = garment("shoes", warmth=1, formality=5)
    gown = garment("onepiece", warmth=1, formality=5, subcategory="Abendkleid")
    assert passes(pumps, temperature=2, level=5) and passes(gown, temperature=2, level=5)
    # but not for casual days, and never warmer than the weather allows
    assert not passes(garment("shoes", warmth=1, formality=2), temperature=2, level=2)
    assert not passes(garment("onepiece", warmth=4, formality=5), temperature=26, level=5)
    # the outer layer still has to be warm
    assert not passes(garment("outer", warmth=2, formality=5), temperature=2, level=5)


def test_an_empty_role_gets_the_closest_pieces_as_stopgap():
    items = [garment("top"), garment("bottom"), garment("shoes"),
             garment("outer", warmth=2), garment("outer", warmth=1)]
    cold = cond(temperature=2)  # outer window {4, 5}
    result = candidate_filter(items, cold)
    outers = [g for g in result if g["category"] == "outer"]
    assert [g["warmth"] for g in outers] == [2, 1] and all(g["_relaxed"] for g in outers)
    outfit = compose_heuristic(result, cold)[0]
    assert [i["role"] for i in outfit["items"]] == ["top", "bottom", "shoes", "outer"]


def test_stopgaps_rank_after_real_candidates():
    items = [garment("top", warmth=3, id=100), garment("top", warmth=5, id=1),
             garment("bottom"), garment("shoes"), garment("outer")]
    result = candidate_filter(items, cond(temperature=12))
    assert not any(g.get("_relaxed") for g in result)  # top role is not empty


def test_feels_like_and_swing():
    ctx = {"weather_json": {"temp_min": 4, "temp_max": 16, "feels_min": 1, "feels_max": 13,
                            "precipitation": 0, "precip_probability": 0},
           "chosen_formality": 3, "season": "autumn"}
    c = conditions(ctx)
    assert (c.temperature, c.swing, c.layered) == (7, 12, True)
    old = {**ctx, "weather_json": {k: v for k, v in ctx["weather_json"].items()
                                   if not k.startswith("feels")}}
    assert conditions(old).temperature == 10


def test_layerable_pieces_first_on_swinging_days():
    from app.suggest import layer_rank
    swing = Conditions(temperature=12, wet=False, level=3, season="autumn", swing=10)
    flat = Conditions(temperature=12, wet=False, level=3, season="autumn", swing=3)
    cardigan = {**garment("top"), "layerable": True}
    assert layer_rank(cardigan, swing) == -1 and layer_rank(cardigan, flat) == 0


def test_dress_skirt_and_coat_take_their_role_in_an_outfit():
    from app.suggest import bare_legs
    items = [garment("top"), garment("skirt", subcategory="A-line"),
             garment("dress", subcategory="sheath"), garment("shoes"), garment("coat")]
    outfits = compose_heuristic(candidate_filter(items, cond()), cond())
    assert sorted([i["category"] for i in o["items"]] for o in outfits) == [
        ["dress", "shoes", "coat"], ["top", "skirt", "shoes", "coat"]]
    assert {i["role"] for o in outfits for i in o["items"]} == {
        "top", "bottom", "onepiece", "shoes", "outer"}
    # the category alone says that the legs are bare
    assert bare_legs(items[1]) and bare_legs(items[2])



def test_one_bag_when_leaving_the_house():
    items = [garment("top"), garment("bottom"), garment("shoes"), garment("outer"),
             garment("bag", warmth=2), garment("bag", warmth=2)]
    for outfit in compose_heuristic(candidate_filter(items, cond()), cond()):
        assert [i["role"] for i in outfit["items"]].count("bag") == 1
    lounge = cond(level=1)
    at_home = [garment("top", formality=1), garment("bottom", formality=1),
               garment("bag", warmth=2, formality=1)]
    outfit = compose_heuristic(candidate_filter(at_home, lounge), lounge)[0]
    assert "bag" not in [i["role"] for i in outfit["items"]]


def test_validate_outfit_allows_at_most_one_bag():
    from app.compose import validate_outfit
    by_id = {g["id"]: g for g in [garment("top"), garment("bottom"), garment("shoes"),
                                  garment("outer"), garment("bag"), garment("bag")]}
    ids = list(by_id)
    assert [i["role"] for i in validate_outfit(ids[:5], by_id, cond())][-1] == "bag"
    with pytest.raises(ValueError):
        validate_outfit(ids, by_id, cond())


def test_recently_suggested_pieces_move_back():
    items = [garment("top"), garment("top"), garment("bottom"), garment("shoes"),
             garment("outer")]
    first = compose_heuristic(items_ok := candidate_filter(items, cond()), cond())[0]
    assert first["items"][0]["id"] == items[0]["id"]
    again = compose_heuristic(items_ok, cond(), recent={items[0]["id"]: 1})[0]
    assert again["items"][0]["id"] == items[1]["id"]


def test_a_single_coat_gets_lighter_company():
    coat = garment("coat", warmth=4)
    jackets = [garment("outer"), garment("outer"), garment("outer")]
    thin = garment("outer", warmth=2)
    formal = garment("outer", formality=5)
    frost = cond(temperature=-4)
    found = candidate_filter([coat, *jackets, thin, formal], frost)
    assert [g["id"] for g in found] == [coat["id"], jackets[0]["id"], jackets[1]["id"]]
    assert not any(g.get("_relaxed") for g in found)
    # the warm piece still comes first
    items = [garment("top"), garment("bottom"), garment("shoes"), coat, *jackets]
    first = compose_heuristic(candidate_filter(items, frost), frost)[0]
    assert first["items"][-1]["id"] == coat["id"]
    # two fitting pieces are already a choice
    assert len(candidate_filter([coat, garment("coat", warmth=4), *jackets], frost)) == 2


def test_a_light_jacket_passes_only_as_mid_layer_in_the_cold():
    blazer = garment("outer", warmth=2, layerable=True)
    plain = garment("outer", warmth=2)
    result = candidate_filter([blazer, plain], cond(temperature=5))
    assert [(g["id"], g.get("_mid_only")) for g in result if not g.get("_relaxed")] == [
        (blazer["id"], True)]


def test_rain_keeps_a_blazer_for_the_mid_layer_only():
    blazer = garment("outer", warmth=3, layerable=True)
    rain = garment("outer", warmth=3, water_resistant=True)
    result = candidate_filter([blazer, rain], cond(temperature=12, wet=True))
    assert {g["id"]: g.get("_mid_only", False) for g in result} == {
        blazer["id"]: True, rain["id"]: False}


def layered_wardrobe():
    return [
        garment("top", warmth=2, layerable=True), garment("top", warmth=2, layerable=True),
        garment("top", warmth=3, layerable=True), garment("top", warmth=4, layerable=True),
        garment("bottom", warmth=3), garment("bottom", warmth=3),
        garment("shoes", warmth=3), garment("coat", warmth=4),
    ]


def roles_of(outfit):
    return {item["role"]: item for item in outfit["items"]}


def test_a_cold_day_layers_a_light_top_under_a_warmer_one():
    day = cond(temperature=5)
    looks = compose_heuristic(candidate_filter(layered_wardrobe(), day), day)
    layered = [roles_of(look) for look in looks if "mid" in roles_of(look)]
    assert layered
    for look in layered:
        assert look["mid"]["warmth"] > look["top"]["warmth"]
        assert look["outer"]["category"] == "coat"


def test_a_warm_day_has_no_mid_layer():
    day = cond(temperature=20)
    wardrobe = [*layered_wardrobe(), garment("shoes", warmth=2), garment("outer", warmth=2)]
    looks = compose_heuristic(candidate_filter(wardrobe, day), day)
    assert looks and all("mid" not in roles_of(look) for look in looks)


@pytest.mark.parametrize(("warmth", "temperature", "expected"), [
    # A windbreaker belongs to mild rain, not to winter rain.
    (1, 20, True),
    (1, 12, True),
    (1, 5, False),
    (2, 5, False),
    (2, 12, True),
    (2, 0, False),
    (3, 0, True),
])
def test_a_rain_jacket_is_at_most_one_step_lighter_than_the_day(warmth, temperature, expected):
    rain = garment("outer", warmth=warmth, water_resistant=True, layerable=True)
    result = [g for g in candidate_filter([rain], cond(temperature=temperature, wet=True))
              if not g.get("_relaxed")]
    assert bool(result) == expected
    # It never sneaks back in as a mid layer: a rain jacket belongs outside.
    assert not any(g.get("_mid_only") for g in result)


def test_rain_keeps_a_warm_jacket_when_the_rain_jacket_is_too_light():
    windbreaker = garment("outer", warmth=1, water_resistant=True)
    down = garment("outer", warmth=4)
    result = candidate_filter([windbreaker, down], cond(temperature=5, wet=True))
    assert [g["id"] for g in result if not g.get("_relaxed")] == [down["id"]]


def test_a_light_rain_jacket_on_a_cold_day_comes_only_over_a_warm_layer():
    rain = garment("outer", warmth=3, water_resistant=True)
    wardrobe = [*layered_wardrobe()[:-1], rain]
    day = cond(temperature=1, wet=True)
    candidates = candidate_filter(wardrobe, day)
    assert next(g for g in candidates if g["id"] == rain["id"]).get("_needs_mid")
    looks = compose_heuristic(candidates, day)
    assert looks
    for look in looks:
        roles = roles_of(look)
        assert roles["outer"]["id"] == rain["id"]
        assert "mid" in roles or roles["top"]["warmth"] >= 3


def test_rain_keeps_the_warm_coat_when_the_rain_jacket_needs_a_mid_layer():
    coat = garment("coat", warmth=4)
    rain = garment("outer", warmth=3, water_resistant=True)
    result = candidate_filter([coat, rain], cond(temperature=1, wet=True))
    assert {g["id"] for g in result if not g.get("_relaxed")} == {coat["id"], rain["id"]}


def test_rain_still_prefers_a_rain_jacket_that_is_warm_enough():
    coat = garment("coat", warmth=3)
    rain = garment("outer", warmth=3, water_resistant=True)
    result = candidate_filter([coat, rain], cond(temperature=12, wet=True))
    assert [g["id"] for g in result if not g.get("_relaxed")] == [rain["id"]]


def test_no_windbreaker_as_the_lighter_fallback_on_a_cold_rainy_day():
    rain = garment("outer", warmth=3, water_resistant=True)
    windbreaker = garment("outer", warmth=2, water_resistant=True)
    result = candidate_filter([rain, windbreaker], cond(temperature=5, wet=True))
    assert [g["id"] for g in result if not g.get("_relaxed")] == [rain["id"]]


def test_a_lighter_fallback_jacket_on_a_cold_day_needs_a_mid_layer():
    coat = garment("coat", warmth=4)
    jacket = garment("outer", warmth=3)
    result = candidate_filter([coat, jacket], cond(temperature=1))
    light = next(g for g in result if g["id"] == jacket["id"])
    assert light.get("_lighter") and light.get("_needs_mid")
