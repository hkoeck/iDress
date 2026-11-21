import sqlite3

from app import db, persons
from tests.conftest import HERWIG, KERSTIN, MONDAY, seed_garment, upload


def test_configured_persons_exist(client):
    body = client.get("/api/persons").json()
    assert [p["name"] for p in body["persons"]] == ["Herwig", "Kerstin"]
    assert body["suggested"] is None


def test_requests_need_a_person(client):
    assert client.get("/api/garments", headers={"X-Person": ""}).status_code == 400
    assert client.get("/api/garments", headers={"X-Person": "99"}).status_code == 400
    assert client.get("/api/garments", headers={"X-Person": "abc"}).status_code == 400


def test_remote_user_selects_the_person(client):
    client.patch(f"/api/persons/{KERSTIN}", json={"remote_user": "kerstin"})
    seed_garment(owner_id=KERSTIN, subcategory="her shirt")
    body = client.get("/api/garments", headers={"X-Person": "", "Remote-User": "kerstin"}).json()
    assert [g["subcategory"] for g in body["items"]] == ["her shirt"]
    assert client.get("/api/persons", headers={"Remote-User": "kerstin"}).json()["suggested"] \
        == KERSTIN


def test_wardrobes_are_separate(client):
    mine = upload(client)
    hers = upload(client, person=KERSTIN)
    seed_garment(owner_id=KERSTIN, confirmed_at=None)

    def ids(person):
        return [g["id"] for g in client.get(
            "/api/garments", headers={"X-Person": str(person)}).json()["items"]]

    assert ids(HERWIG) == [mine]
    assert hers in ids(KERSTIN) and mine not in ids(KERSTIN)
    assert client.get("/api/garments", headers={"X-Person": str(KERSTIN)}).json()["unreviewed"] == 1


def test_moving_a_garment_to_the_other_person(client):
    garment_id = seed_garment()
    assert client.patch(f"/api/garments/{garment_id}",
                        json={"owner_id": KERSTIN}).json()["owner_id"] == KERSTIN
    assert client.patch(f"/api/garments/{garment_id}", json={"owner_id": 99}).status_code == 422


def test_dress_code_and_suggestions_are_per_person(client):
    for owner in (HERWIG, KERSTIN):
        for category in ("top", "bottom", "shoes", "outer"):
            seed_garment(category=category, warmth=3, formality=4, owner_id=owner,
                         subcategory=f"{owner}-{category}")
    client.patch("/api/context", json={"date": MONDAY, "chosen_formality": 3},
                 headers={"X-Person": str(KERSTIN)})
    herwig = client.get(f"/api/context?date={MONDAY}").json()
    kerstin = client.get(f"/api/context?date={MONDAY}", headers={"X-Person": str(KERSTIN)}).json()
    assert (herwig["chosen_formality"], kerstin["chosen_formality"]) == (4, 3)

    body = client.post("/api/suggestions", json={"date": MONDAY}).json()
    names = {i["subcategory"] for o in body["outfits"] for i in o["items"]}
    assert names and all(name.startswith(f"{HERWIG}-") for name in names)


def test_feedback_and_history_are_per_person(client):
    ids = [seed_garment(category=c, warmth=3, formality=4) for c in ("top", "bottom", "shoes")]
    client.post("/api/suggestions/feedback", json={
        "date": MONDAY, "garment_ids": ids, "decision": "rejected", "comment": "no"})
    from app.outfits import recent_decisions
    assert recent_decisions(persons.get_person(HERWIG))
    assert recent_decisions(persons.get_person(KERSTIN)) == []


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
                        json={"name": "Herwig"}).status_code == 409
    assert client.patch("/api/persons/99", json={"name": "x"}).status_code == 404


def test_temperature_offset_comes_from_the_person(client):
    # 8–14 °C average 11; Kerstin feels it as 6 °C, where a warmth-2 jacket is too light.
    client.patch(f"/api/persons/{KERSTIN}", json={"temp_offset": 5})
    for owner in (HERWIG, KERSTIN):
        for category in ("top", "bottom", "shoes"):
            seed_garment(category=category, warmth=3, formality=4, owner_id=owner)
        seed_garment(category="outer", warmth=2, formality=4, owner_id=owner)
    herwig = client.post("/api/suggestions", json={"date": MONDAY}).json()
    kerstin = client.post("/api/suggestions", json={"date": MONDAY},
                          headers={"X-Person": str(KERSTIN)}).json()
    outer = [i for i in herwig["outfits"][0]["items"] if i["role"] == "outer"][0]
    assert not outer.get("stopgap")
    # For Kerstin the light jacket is only a stopgap.
    outer = [i for i in kerstin["outfits"][0]["items"] if i["role"] == "outer"][0]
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
    persons.ensure_persons(["Herwig", "Kerstin"])
    with db.connect() as conn:
        assert [r["name"] for r in conn.execute("SELECT name FROM person ORDER BY id")] == \
            ["Herwig", "Kerstin"]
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
    herwig = client.get("/api/persons").json()["persons"][0]
    assert herwig["color"] in colors
    assert client.patch(f"/api/persons/{HERWIG}", json={"color": colors[2]}).status_code == 200
    assert client.patch(f"/api/persons/{HERWIG}", json={"color": "#ff00ff"}).status_code == 422
