"""Season tags, coats, rain gear and dresses on cold days; one set for all languages."""

import json
import sqlite3
import subprocess
import sys

import pytest

from app import db
from app.compose import ComposeError, build_prompt, candidate_summary
from app.suggest import Conditions, candidate_filter, compose_heuristic, preselect
from tests.conftest import MONDAY
from tests.test_compose import answer, composer, seed_outfit, use_gemini
from tests.test_suggest import garment

WEATHER = {"temp_min": 6, "temp_max": 8, "wind_max": 10}


def day(temperature=4.5, wet=False, level=3, season="winter"):
    return Conditions(temperature=temperature, wet=wet, level=level, season=season)


def described(category, **extra):
    return garment(category, subcategory=category, pattern="solid", colors=[], **extra)


@pytest.mark.parametrize(("category", "tags", "conditions", "expected"), [
    ("dress", ["summer"], day(), False),
    ("top", ["spring", "summer"], day(), False),
    ("dress", ["spring", "summer", "autumn"], day(), False),
    ("top", ["autumn", "winter"], day(), True),
    ("top", [], day(), True),
    # Knitwear for winter also suits a cold day in spring.
    ("top", ["autumn", "winter"], day(season="spring"), True),
    # Jackets follow warmth and rain; on milder days the season is only a hint.
    ("outer", ["spring", "autumn"], day(), True),
    ("top", ["summer"], day(temperature=12, season="autumn"), True),
])
def test_cold_days_exclude_pieces_for_warmer_seasons(category, tags, conditions, expected):
    item = garment(category, season_tags=tags)
    out = [g for g in candidate_filter([item], conditions) if not g.get("_relaxed")]
    assert bool(out) is expected


def test_a_needed_role_is_filled_in_season_first():
    summer = garment("shoes", warmth=3, season_tags=["summer"])
    winter = garment("shoes", warmth=2, formality=5, season_tags=["winter"])
    shoes = [g for g in candidate_filter([summer, winter], day()) if g["category"] == "shoes"]
    assert [g["id"] for g in shoes] == [winter["id"], summer["id"]]
    assert all(g["_relaxed"] for g in shoes)


@pytest.mark.parametrize(("formality", "level", "expected"),
                         [(4, 2, True), (5, 2, False), (4, 1, False), (2, 4, False)])
def test_a_coat_may_be_two_levels_more_formal(formality, level, expected):
    coat = garment("coat", warmth=4, formality=formality)
    out = [g for g in candidate_filter([coat], day(level=level)) if not g.get("_relaxed")]
    assert bool(out) is expected


def test_off_season_pieces_and_dry_rain_jackets_come_last():
    mild = day(temperature=14, season="autumn")
    tops = [garment("top", season_tags=["summer"]) for _ in range(8)]
    fitting = [garment("top", season_tags=["autumn"]) for _ in range(8)]
    out = candidate_filter(tops + fitting, mild)
    seen = {g["id"]: "2026-11-20" for g in fitting}  # the summer tops were never shown
    assert {g["id"] for g in preselect(out, mild, seen)} == {g["id"] for g in fitting}
    assert candidate_summary(described("top") | {"_season_fit": False}, cond=mild)["off_season"]
    jacket = described("outer", water_resistant=True)
    assert candidate_summary(jacket, cond=mild)["rain_gear"]
    rainy = day(temperature=14, wet=True)
    assert "rain_gear" not in candidate_summary(jacket, cond=rainy)
    assert "off_season" not in candidate_summary(jacket | {"_season_fit": False}, cond=rainy)


def test_a_dress_look_is_asked_for_in_the_cold_only_with_tights():
    wardrobe = [described(c) for c in ("top", "bottom", "shoes", "outer", "dress")]
    ask = "At least one outfit uses a garment of category dress or skirt"
    assert ask not in build_prompt(wardrobe, day(), WEATHER, 3)
    assert ask in build_prompt([*wardrobe, described("legwear")], day(), WEATHER, 3)


def test_a_light_dress_needs_a_warm_layer_in_the_cold():
    dress = described("dress", warmth=2)
    sweater = described("top", layerable=True)
    wardrobe = [dress, sweater, described("shoes"), described("outer")]
    bare = {"garment_ids": [g["id"] for g in wardrobe if g is not sweater],
            "headline": "x"}
    layered = {**bare, "garment_ids": [g["id"] for g in wardrobe]}
    report = {}
    outfits, _ = composer(lambda r: answer([bare, layered])).compose(
        wardrobe, day(), WEATHER, report=report)
    assert [len(o["items"]) for o in outfits] == [4]
    assert [d["reason"] for d in report["dropped"]] == ["a light dress needs a mid layer today"]
    with pytest.raises(ComposeError):
        composer(lambda r: answer([bare])).compose(wardrobe, day(), WEATHER)
    assert candidate_summary(dress, cond=day())["only_with_mid_layer"]
    assert "only_with_mid_layer" not in candidate_summary(dress, cond=day(level=4))
    # Nothing to put over it, or an evening dress: worn as it is.
    composer(lambda r: answer([bare])).compose(
        [g for g in wardrobe if g is not sweater], day(), WEATHER)
    composer(lambda r: answer([bare])).compose(wardrobe, day(level=4), WEATHER)
    for look in compose_heuristic(wardrobe, day()):
        assert "mid" in [i["role"] for i in look["items"]]


def log_rows():
    with db.connect() as conn:
        return [dict(row) for row in conn.execute("SELECT * FROM suggestion_log ORDER BY id")]


def test_every_language_shows_the_same_set(client, monkeypatch):
    calls, reply = [], seed_outfit()
    use_gemini(monkeypatch, lambda r: calls.append(1) or reply)
    german, english = (client.post("/api/suggestions", json={"date": MONDAY, "lang": lang}).json()
                       for lang in ("de", "en"))
    assert len(calls) == 1
    assert german["outfits"][0]["items"] == english["outfits"][0]["items"]
    assert (german["outfits"][0]["headline"], english["outfits"][0]["headline"]) == (
        "Look (de)", "Look (en)")


def test_the_log_keeps_replaced_and_edited_looks(client, monkeypatch):
    reply = seed_outfit()
    use_gemini(monkeypatch, lambda r: reply)
    body = client.post("/api/suggestions", json={"date": MONDAY}).json()
    client.post("/api/suggestions", json={"date": MONDAY, "refresh": True})
    ids = [i["id"] for i in body["outfits"][0]["items"]]
    edit = {"date": MONDAY, "chosen_formality": body["chosen_formality"], "old_ids": ids,
            "garment_ids": ids}
    assert client.put("/api/suggestions/outfit", json=edit).status_code == 200
    rows = log_rows()
    assert [row["event"] for row in rows] == ["composed", "composed", "edited"]
    assert [i["id"] for i in json.loads(rows[0]["outfits"])[0]["items"]] == ids
    assert json.loads(rows[0]["conditions"])["level"] == rows[0]["level"]
    assert sorted(json.loads(rows[0]["shown"])) == sorted(ids)


def test_an_answer_without_a_valid_look_is_logged(client, monkeypatch):
    seed_outfit()
    use_gemini(monkeypatch, lambda r: answer(
        [{"garment_ids": [999], "headline": "x"}]))
    assert client.post("/api/suggestions", json={"date": MONDAY}).status_code == 503
    [row] = log_rows()
    assert json.loads(row["outfits"]) == []
    assert json.loads(row["dropped"])[0]["garment_ids"] == [999]


def test_migration_merges_languages_and_keeps_all_sets_in_the_log(isolated_settings, monkeypatch):
    before = [m for m in db.migrations() if m[0] < 17]
    monkeypatch.setattr(db, "migrations", lambda: before)
    db.init()
    with db.connect() as conn:
        conn.execute("INSERT INTO person (id, name, color, lang) VALUES (9, 'X', '#000000', 'en')")
        for lang, at in (("de", "2026-12-02 09:00:00"), ("en", "2026-12-02 06:00:00")):
            conn.execute(
                "INSERT INTO suggestion_set (person_id, date, level, lang, source, outfits,"
                " created_at) VALUES (9, '2026-12-02', 3, ?, 'gemini', ?, ?)",
                (lang, db.dumps([{"garment_ids": [1], "headline": lang}]), at))
    monkeypatch.undo()
    monkeypatch.setenv("IDRESS_DATA_DIR", str(isolated_settings.data_dir))
    db.init()
    with db.connect() as conn:
        [kept] = conn.execute("SELECT outfits FROM suggestion_set").fetchall()
        logged = conn.execute("SELECT event, date FROM suggestion_log").fetchall()
    assert json.loads(kept["outfits"])[0]["headline"] == "en"
    assert [tuple(row) for row in logged] == [("imported", "2026-12-02")] * 2


def test_the_quality_check_reads_the_log(client, monkeypatch, isolated_settings):
    reply = seed_outfit()
    use_gemini(monkeypatch, lambda r: reply)
    client.post("/api/suggestions", json={"date": MONDAY})
    with sqlite3.connect(isolated_settings.db_path) as conn:
        outfits = json.loads(conn.execute("SELECT outfits FROM suggestion_log").fetchone()[0])
        outfits[0]["items"][0]["season_tags"] = ["summer"]
        outfits[0]["rationale"] = {"de": "Der Mantel hält dich schön warm.", "en": "x"}
        conn.execute("UPDATE suggestion_log SET outfits = ?", (json.dumps(outfits),))
    result = subprocess.run(
        [sys.executable, "scripts/eval_suggestions.py", "--db", str(isolated_settings.db_path),
         "--list"], capture_output=True, text=True, check=True)
    assert "2026-W48" in result.stdout and "[off_season, stock_reason]" in result.stdout


def test_a_sentence_from_an_older_set_is_not_shown(client, monkeypatch, isolated_settings):
    reply = seed_outfit()
    use_gemini(monkeypatch, lambda r: reply)
    client.post("/api/suggestions", json={"date": MONDAY})
    with sqlite3.connect(isolated_settings.db_path) as conn:
        outfits = json.loads(conn.execute("SELECT outfits FROM suggestion_set").fetchone()[0])
        outfits[0]["rationale"] = {"de": "Passt perfekt.", "en": "Perfect."}
        conn.execute("UPDATE suggestion_set SET outfits = ?", (json.dumps(outfits),))
    [look] = client.post("/api/suggestions", json={"date": MONDAY}).json()["outfits"]
    assert look["headline"] and "rationale" not in look
