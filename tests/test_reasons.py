"""Reasons for a rejected look, disliked pieces and swaps."""

import datetime as dt

import pytest

from app import db
from app.compose import build_prompt
from app.outfits import disliked, recent_decisions, swapped_out
from app.suggest import Conditions, preselect
from tests.conftest import MONDAY, seed_garment
from tests.test_feedback import outfit_ids
from tests.test_rotation import piece

COND = Conditions(temperature=12.0, wet=False, level=3, season="autumn")
PERSON = {"id": 1}


def reject(client, ids, date=MONDAY, **extra):
    return client.post("/api/suggestions/feedback", json={
        "date": date, "garment_ids": ids, "decision": "rejected", **extra})


def test_reasons_are_stored_shown_and_told_to_the_model(client):
    outfit_ids()
    ids = [i["id"] for i in client.post("/api/suggestions", json={"date": MONDAY}).json()[
        "outfits"][0]["items"]]
    assert reject(client, ids, reasons=["colors", "piece"], piece_id=ids[0]).status_code == 200
    look = client.post("/api/suggestions", json={"date": MONDAY}).json()["outfits"][0]
    assert (look["reasons"], look["piece_id"]) == (["colors", "piece"], ids[0])
    [entry] = recent_decisions(PERSON)
    assert "colours or patterns" in entry["summary"] and "does not work" in entry["summary"]
    assert disliked(PERSON, MONDAY) == {ids[0]: 2}
    # Another decision takes the reasons back.
    client.post("/api/suggestions/feedback", json={
        "date": MONDAY, "garment_ids": ids, "decision": "accepted", "reasons": ["colors"]})
    assert disliked(PERSON, MONDAY) == {}
    look = client.post("/api/suggestions", json={"date": MONDAY}).json()["outfits"][0]
    assert (look["reasons"], look["piece_id"]) == ([], None)


def test_reasons_are_checked(client):
    ids = outfit_ids()
    assert reject(client, ids, reasons=["ugly"]).status_code == 422
    assert reject(client, ids, reasons=["piece"], piece_id=999).status_code == 422


def test_every_third_cold_look_points_to_the_temperature_setting(client):
    ids, today = outfit_ids(), dt.date.today()
    hints = [reject(client, ids, (today - dt.timedelta(days=n)).isoformat(),
                    reasons=["too_cold"]).json()["hint"] for n in range(4)]
    assert hints == [None, None, "too_cold", None]
    # Another reason on a look that already counted does not repeat the hint.
    assert reject(client, ids, (today - dt.timedelta(days=3)).isoformat(),
                  reasons=["too_cold", "style"]).json()["hint"] is None


def test_a_swapped_out_piece_counts_less_than_an_objection(client):
    outfit_ids()
    body = client.post("/api/suggestions", json={"date": MONDAY}).json()
    items = body["outfits"][0]["items"]
    old = next(i["id"] for i in items if i["role"] == "bottom")
    new = seed_garment(category="bottom", formality=4)
    ids = [i["id"] for i in items]
    assert client.put("/api/suggestions/outfit", json={
        "date": MONDAY, "chosen_formality": body["chosen_formality"], "old_ids": ids,
        "garment_ids": [new if i == old else i for i in ids]}).status_code == 200
    assert disliked(PERSON, MONDAY) == {old: 1}
    later = (dt.date.fromisoformat(MONDAY) + dt.timedelta(days=90)).isoformat()
    assert disliked(PERSON, later) == {}


def test_a_removed_piece_is_not_a_swap():
    old = [{"id": 1, "role": "top"}, {"id": 2, "role": "bag"}]
    assert swapped_out(old, [{"id": 3, "role": "top"}]) == [1]


@pytest.mark.parametrize(("score", "kept"), [(1, True), (2, False)])
def test_disliked_pieces_come_last(score, kept):
    tops = [piece(i, "top") for i in range(1, 10)]
    seen = {i: "2026-11-20" for i in range(2, 10)}  # piece 1 is next in the rotation
    ids = {g["id"] for g in preselect(tops, COND, seen, disliked={1: score})}
    assert (1 in ids) is kept
    prompt = build_prompt([piece(1, "top", subcategory="x", colors=[], pattern="solid")], COND,
                          {"temp_min": 8, "temp_max": 14}, 3, disliked={1: score})
    assert f'"disliked": {score}' in prompt


def test_the_columns_exist(client):
    with db.connect() as conn:
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(suggestion)")}
    assert {"reasons", "piece_id"} <= columns
