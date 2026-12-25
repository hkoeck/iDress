"""What the wardrobe lacks: checked against typical days of the season."""

import datetime as dt

import pytest

from app import gaps
from app.gaps import find_gaps
from tests.conftest import KERSTIN, seed_garment

BASE = {"status": "active", "extract_state": "done", "water_resistant": False, "colors": [],
        "pattern": "solid", "season_tags": [], "wear_count": 0, "formality": 3, "materials": [],
        "layerable": False, "last_worn_at": None}


def piece(category, name, warmth, count=1, **extra):
    return [{**BASE, "category": category, "subcategory": name, "warmth": warmth, **extra}
            for _ in range(count)]


def wardrobe(*groups, without=()):
    """A winter wardrobe without gaps, minus `without`, plus the groups."""
    full = [
        *piece("top", "sweater", 4, 3), *piece("top", "shirt", 2, 3),
        *piece("bottom", "wool trousers", 3, 2), *piece("coat", "wool coat", 4, 2),
        *piece("outer", "rain jacket", 3, water_resistant=True),
        *piece("shoes", "boots", 4, 2, materials=["leather"], water_resistant=True),
    ]
    kept = [g for g in full if g["subcategory"] not in without]
    return [{**g, "id": n} for n, g in enumerate([*kept, *sum(groups, [])], 1)]


def keys(garments, season="winter", levels=(3,), offset=0.0):
    return [g["key"] for g in find_gaps(garments, season, set(levels), offset)]


def test_a_full_wardrobe_has_no_gaps():
    assert keys(wardrobe()) == []


def test_a_wardrobe_that_is_not_photographed_yet_gets_no_hints():
    assert keys(wardrobe()[:gaps.MIN_GARMENTS - 1]) == []


def test_no_winter_coat():
    assert keys(wardrobe(without=["wool coat"])) == ["winter.missing.outer"]


def test_a_blazer_is_no_winter_coat():
    assert "winter.missing.outer" in keys(
        wardrobe(piece("outer", "Blazer", 3, 2), without=["wool coat"]))


def test_the_only_coat_is_named():
    one = wardrobe(piece("coat", "Wollmantel", 4), without=["wool coat"])
    gap, = find_gaps(one, "winter", {3})
    assert (gap["key"], gap["piece"]["subcategory"]) == ("winter.single.outer", "Wollmantel")


@pytest.mark.parametrize("status", ["laundry", "retired"])
def test_the_laundry_is_no_gap_but_retired_pieces_are_gone(status):
    garments = wardrobe(piece("coat", "Wollmantel", 4, 2, status=status), without=["wool coat"])
    assert ("winter.missing.outer" in keys(garments)) == (status == "retired")


def test_dresses_without_warm_tights():
    dresses = piece("dress", "Strickkleid", 4, 3)
    sheer = piece("legwear", "Feinstrumpfhose", 1)
    warm = piece("legwear", "Wollstrumpfhose", 4)
    gap, = find_gaps(wardrobe(dresses, sheer), "winter", {3})
    assert (gap["key"], gap["count"]) == ("legwear", 3)
    assert keys(wardrobe(dresses, warm)) == []
    assert "legwear" not in keys(wardrobe(dresses), season="summer")
    assert keys(wardrobe(piece("dress", "Strickkleid", 4))) == []


def test_nothing_for_the_rain():
    assert keys(wardrobe(without=["rain jacket", "boots"]) + [
        {**g, "id": 90 + n} for n, g in enumerate(piece("shoes", "ankle boots", 4, 2))
    ]) == ["rain.shoes", "rain.outer"]


def test_a_gap_at_one_level_only_names_the_level():
    casual = wardrobe(piece("shoes", "Winterstiefel", 4, 2, formality=2, water_resistant=True),
                      without=["boots"])
    gap = next(g for g in find_gaps(casual, "winter", {2, 4}) if g["role"] == "shoes")
    assert (gap["key"], gap["level"]) == ("winter.missing.shoes", 4)


def test_someone_who_gets_cold_needs_warmer_things():
    light = wardrobe(piece("coat", "Übergangsmantel", 3, 2), without=["wool coat"])
    assert "spring.missing.outer" not in keys(light, season="spring")
    assert "spring.missing.outer" in keys(light, season="spring", offset=5)


def test_a_lounge_profile_still_leaves_the_house():
    assert "winter.missing.shoes" in keys(wardrobe(without=["boots"]), levels=(1,))


def test_hiding_a_hint(client, monkeypatch):
    class December(dt.date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 25)

    monkeypatch.setattr(gaps.dt, "date", December)
    for garment in wardrobe(without=["wool coat"]):
        seed_garment(**{k: v for k, v in garment.items() if k != "id"})

    def ask():
        body = client.get("/api/gaps").json()
        return [g["key"] for g in body["gaps"]], [g["key"] for g in body["hidden"]]

    key = "winter.missing.outer"
    assert ask() == ([key], [])
    answer = client.put("/api/gaps/hidden", json={"key": key, "hidden": True}).json()
    assert [g["key"] for g in answer["hidden"]] == [key] and answer["gaps"] == []
    assert ask() == ([], [key])
    # Only for this person, and it can be taken back.
    others = client.get("/api/persons").json()["persons"]
    assert next(p for p in others if p["id"] == KERSTIN)["hidden_gaps"] == []
    client.put("/api/gaps/hidden", json={"key": key, "hidden": False})
    assert ask() == ([key], [])


def test_no_boots_for_a_summer_shower():
    summer = wardrobe(piece("shoes", "Sneaker", 2, 2, materials=["leather"]),
                      piece("top", "T-Shirt", 1, 2), piece("bottom", "Leinenhose", 1, 2),
                      without=["boots", "rain jacket"])
    assert keys(summer, season="summer") == ["rain.outer"]
