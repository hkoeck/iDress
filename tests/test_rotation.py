import datetime as dt

import pytest

from app import db
from app.compose import build_prompt
from app.notify import morning_notification
from app.suggest import Conditions, compose_heuristic, preselect
from tests.conftest import seed_garment

COND = Conditions(temperature=12.0, wet=False, level=3, season="autumn")


def piece(garment_id, category, **extra):
    return {"id": garment_id, "category": category, "warmth": 3, "formality": 3, "wear_count": 0,
            "_season_fit": True, **extra}


def test_preselect_rotates_and_keeps_favourites_and_the_anchor():
    tops = [piece(i, "top", favorite=i == 1) for i in range(1, 13)]
    seen = {i: "2026-11-20" for i in range(1, 5)}
    ids = {g["id"] for g in preselect(tops, COND, seen, anchor=2)}
    assert ids == {1, 2, *range(5, 13)}  # unseen ones, plus favourite and anchor


def test_preselect_rotates_past_an_avoided_pattern():
    # 8 avoided pieces never shown, 4 others shown yesterday: rotation wins (#22).
    tops = [piece(i, "top", pattern="solid" if i <= 8 else "printed") for i in range(1, 13)]
    seen = {i: "2026-12-07" for i in range(9, 13)}
    style = {"patterns_avoid": ["solid"]}
    assert {g["id"] for g in preselect(tops, COND, seen, style)} == set(range(1, 9))


def test_preselect_keeps_light_and_warm_tops_on_cold_days():
    cold = Conditions(temperature=-5.0, wet=False, level=3, season="winter")
    light = [piece(i, "top", warmth=2) for i in range(1, 9)]  # never shown
    warm = [piece(i, "top", warmth=3) for i in range(9, 19)]
    seen = {g["id"]: "2026-12-07" for g in warm}
    ids = {g["id"] for g in preselect(light + warm, cold, seen)}
    # Base tops and pieces to layer over them, half the slots each.
    assert len(ids & {g["id"] for g in light}) == 4
    assert len(ids & {g["id"] for g in warm}) == 4
    # Without a wanted mid layer the tops rotate as one group.
    assert {g["id"] for g in preselect(light + warm, COND, seen)} == set(range(1, 9))


def test_preselect_keeps_warm_bottoms_first_on_cold_days():
    cold = Conditions(temperature=-5.0, wet=False, level=3, season="winter")
    light = [piece(i, "bottom", warmth=2) for i in range(1, 9)]  # never shown
    warm = [piece(i, "bottom", warmth=3) for i in range(9, 19)]
    seen = {g["id"]: "2026-12-07" for g in warm}
    ids = {g["id"] for g in preselect(light + warm, cold, seen)}
    assert ids <= {g["id"] for g in warm} and len(ids) == 8


def test_preselect_puts_slightly_light_pieces_last():
    shoes = [piece(i, "shoes") for i in range(1, 9)] + [piece(9, "shoes", _lighter=True)]
    seen = {i: "2026-12-07" for i in range(1, 9)}
    assert 9 not in {g["id"] for g in preselect(shoes, COND, seen)}


def test_the_prompt_asks_for_a_dress_or_skirt_look():
    described = {"subcategory": "x", "pattern": "solid", "colors": []}
    wardrobe = [piece(1, "top", **described), piece(2, "bottom", **described),
                piece(3, "shoes", **described), piece(4, "outer", **described),
                piece(5, "skirt", **described)]
    weather = {"temp_min": 8, "temp_max": 14, "wind_max": 10}
    ask = "At least one outfit uses a garment of category dress or skirt"
    assert ask in build_prompt(wardrobe, COND, weather, "en", 3)
    assert ask not in build_prompt(wardrobe[:4], COND, weather, "en", 3)
    assert ask not in build_prompt(wardrobe, COND, weather, "en", 3, motto="all black")


@pytest.mark.parametrize("category", ["top", "bottom", "dress", "skirt", "shoes", "coat",
                                      "bag", "accessory", "legwear"])
def test_every_look_contains_the_anchor(category):
    wardrobe = [piece(1, "top"), piece(2, "bottom"), piece(3, "shoes"), piece(4, "outer"),
                piece(5, "skirt", subcategory="skirt"), piece(9, category, subcategory=category)]
    looks = compose_heuristic(wardrobe, COND, anchor=9)
    assert looks
    assert all(9 in {item["id"] for item in look["items"]} for look in looks)


def test_outfit_around_a_garment_comes_first_and_stays(client):
    ids = [seed_garment(category=c, warmth=3, formality=3)
           for c in ("top", "top", "bottom", "shoes", "outer")]
    today = dt.date.today().isoformat()
    level = client.get(f"/api/context?date={today}").json()["chosen_formality"]
    with db.connect() as conn:
        conn.execute("UPDATE garment SET formality = ?", (level,))
        # Far outside the dress code: only the anchor keeps it in the look.
        conn.execute("UPDATE garment SET formality = ? WHERE id = ?",
                     (1 if level > 2 else 5, ids[1]))
    response = client.post("/api/suggestions/around", json={"garment_id": ids[1]})
    assert response.status_code == 200, response.text
    for _ in range(2):
        outfits = client.post("/api/suggestions", json={"date": today, "lang": "de"}).json()
        assert ids[1] in [item["id"] for item in outfits["outfits"][0]["items"]]
    assert client.post("/api/suggestions/around", json={"garment_id": 999}).status_code == 404


def test_stale_and_colour_filters(client):
    fresh = seed_garment(category="top")
    old = seed_garment(category="top")
    never = seed_garment(category="top")
    today = dt.date.today()
    with db.connect() as conn:
        for garment_id, age in ((fresh, 2), (old, 45)):
            conn.execute("UPDATE garment SET last_worn_at = ?, wear_count = 1 WHERE id = ?",
                         ((today - dt.timedelta(days=age)).isoformat(), garment_id))
        conn.execute("UPDATE garment SET colors = ? WHERE id = ?",
                     (db.dumps([{"name": "Rot", "hex": "#d01010"}]), never))
    listed = client.get("/api/garments?stale=true").json()["items"]
    assert {g["id"] for g in listed} == {old, never}
    assert [g["id"] for g in client.get("/api/garments?color=red").json()["items"]] == [never]


def test_morning_notification_carries_the_look_to_mark_as_worn():
    suggestions = {"chosen_formality": 3, "person_id": 2, "date": "2026-11-23",
                   "outfits": [{"items": [
                       {"id": 4, "subcategory": "Jeans", "category": "bottom"}]}]}
    weather = {"temp_min": 1, "temp_max": 5, "precip_probability": 0, "precipitation": 0}
    note = morning_notification(suggestions, weather, "de", None)
    assert note.worn == {"person_id": 2, "date": "2026-11-23", "garment_ids": [4]}
    assert note.worn_label == "Getragen"
