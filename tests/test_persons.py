import sqlite3

from app import db, persons
from tests.conftest import ANNA, MONDAY, PAUL, seed_garment, upload


def test_configured_persons_exist(client):
    body = client.get("/api/persons").json()
    assert [p["name"] for p in body["persons"]] == ["Paul", "Anna"]
    assert body["suggested"] is None


def test_requests_need_a_person(client):
    assert client.get("/api/garments", headers={"X-Person": ""}).status_code == 400
    assert client.get("/api/garments", headers={"X-Person": "99"}).status_code == 400
    assert client.get("/api/garments", headers={"X-Person": "abc"}).status_code == 400


def test_remote_user_selects_the_person(client):
    client.patch(f"/api/persons/{ANNA}", json={"remote_user": "anna"})
    seed_garment(owner_id=ANNA, subcategory="her shirt")
    body = client.get("/api/garments", headers={"X-Person": "", "Remote-User": "anna"}).json()
    assert [g["subcategory"] for g in body["items"]] == ["her shirt"]
    assert client.get("/api/persons", headers={"Remote-User": "anna"}).json()["suggested"] \
        == ANNA


def test_wardrobes_are_separate(client):
    mine = upload(client)
    hers = upload(client, person=ANNA)
    seed_garment(owner_id=ANNA, confirmed_at=None)

    def ids(person):
        return [g["id"] for g in client.get(
            "/api/garments", headers={"X-Person": str(person)}).json()["items"]]

    assert ids(PAUL) == [mine]
    assert hers in ids(ANNA) and mine not in ids(ANNA)
    assert client.get("/api/garments", headers={"X-Person": str(ANNA)}).json()["unreviewed"] == 1


def test_moving_a_garment_to_the_other_person(client):
    garment_id = seed_garment()
    assert client.patch(f"/api/garments/{garment_id}",
                        json={"owner_id": ANNA}).json()["owner_id"] == ANNA
    assert client.patch(f"/api/garments/{garment_id}", json={"owner_id": 99}).status_code == 422


def test_dress_code_and_suggestions_are_per_person(client):
    for owner in (PAUL, ANNA):
        for category in ("top", "bottom", "shoes", "outer"):
            seed_garment(category=category, warmth=3, formality=4, owner_id=owner,
                         subcategory=f"{owner}-{category}")
    client.patch("/api/context", json={"date": MONDAY, "chosen_formality": 3},
                 headers={"X-Person": str(ANNA)})
    paul = client.get(f"/api/context?date={MONDAY}").json()
    anna = client.get(f"/api/context?date={MONDAY}", headers={"X-Person": str(ANNA)}).json()
    assert (paul["chosen_formality"], anna["chosen_formality"]) == (4, 3)

    body = client.post("/api/suggestions", json={"date": MONDAY}).json()
    names = {i["subcategory"] for o in body["outfits"] for i in o["items"]}
    assert names and all(name.startswith(f"{PAUL}-") for name in names)


def test_feedback_and_history_are_per_person(client):
    ids = [seed_garment(category=c, warmth=3, formality=4) for c in ("top", "bottom", "shoes")]
    client.post("/api/suggestions/feedback", json={
        "date": MONDAY, "garment_ids": ids, "decision": "rejected", "comment": "no"})
    from app.outfits import recent_decisions
    assert recent_decisions(persons.get_person(PAUL))
    assert recent_decisions(persons.get_person(ANNA)) == []


def test_add_and_edit_persons(client):
    created = client.post("/api/persons", json={"name": "Gast"}).json()
    assert created["name"] == "Gast" and created["color"].startswith("#")
    assert client.post("/api/persons", json={"name": "Gast"}).status_code == 409

    patched = client.patch(f"/api/persons/{created['id']}", json={
        "temp_offset": 2, "morning_at": "07:15", "rest_days": 3, "lang": "en"}).json()
    assert (patched["temp_offset"], patched["morning_at"], patched["rest_days"]) == (2, "07:15", 3)
    assert client.patch(f"/api/persons/{created['id']}",
                        json={"morning_at": "25:00"}).status_code == 422
    assert client.patch(f"/api/persons/{created['id']}",
                        json={"name": "Paul"}).status_code == 409
    assert client.patch("/api/persons/99", json={"name": "x"}).status_code == 404


def test_temperature_offset_comes_from_the_person(client):
    # 8–14 °C average 11; Anna feels it as 6 °C, where a warmth-2 jacket is too light.
    client.patch(f"/api/persons/{ANNA}", json={"temp_offset": 5})
    for owner in (PAUL, ANNA):
        for category in ("top", "bottom", "shoes"):
            seed_garment(category=category, warmth=3, formality=4, owner_id=owner)
        seed_garment(category="outer", warmth=2, formality=4, owner_id=owner)
    paul = client.post("/api/suggestions", json={"date": MONDAY}).json()
    anna = client.post("/api/suggestions", json={"date": MONDAY},
                          headers={"X-Person": str(ANNA)}).json()
    outer = [i for i in paul["outfits"][0]["items"] if i["role"] == "outer"][0]
    assert not outer.get("stopgap")
    # For Anna the light jacket is only a stopgap.
    outer = [i for i in anna["outfits"][0]["items"] if i["role"] == "outer"][0]
    assert outer["stopgap"] is True


def test_existing_data_is_adopted_by_the_first_name(isolated_settings):
    """A database from before profiles: everything goes to the first person."""
    isolated_settings.data_dir.mkdir(parents=True)
    path = isolated_settings.db_path
    with sqlite3.connect(path) as conn:
        for number, migration in db.migrations():
            if number >= 8:
                break
            conn.executescript(migration.read_text())
        conn.execute(f"PRAGMA user_version = {number - 1}")
        conn.execute("INSERT INTO garment (category, extract_state) VALUES ('top', 'done')")
        conn.execute("INSERT INTO day_context (date, weather_json, derived_formality,"
                     " chosen_formality) VALUES ('2026-11-20', '{\"temp_min\": 1}', 3, 2)")
        conn.execute("INSERT INTO suggestion (date, outfit_key, garment_ids, decision)"
                     " VALUES ('2026-11-20', '1', '[1]', 'worn')")

    db.init()
    persons.ensure_persons(["Paul", "Anna"])
    with db.connect() as conn:
        assert [r["name"] for r in conn.execute("SELECT name FROM person ORDER BY id")] == \
            ["Paul", "Anna"]
        assert conn.execute("SELECT owner_id FROM garment").fetchone()[0] == 1
        assert tuple(conn.execute(
            "SELECT person_id, chosen_formality FROM day_context").fetchone()) == (1, 2)
        assert conn.execute("SELECT data FROM weather").fetchone()[0] == '{"temp_min": 1}'
        assert conn.execute("SELECT person_id FROM suggestion").fetchone()[0] == 1


def test_without_configured_names_a_placeholder_is_created(isolated_settings):
    db.init()
    persons.ensure_persons([])
    assert [p["name"] for p in persons.all_persons()] == ["Me"]


def test_profile_colours_come_from_the_muted_palette(client):
    colors = client.get("/api/persons").json()["colors"]
    paul = client.get("/api/persons").json()["persons"][0]
    assert paul["color"] in colors
    assert client.patch(f"/api/persons/{PAUL}", json={"color": colors[2]}).status_code == 200
    assert client.patch(f"/api/persons/{PAUL}", json={"color": "#ff00ff"}).status_code == 422
