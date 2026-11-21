import datetime as dt

import httpx

from app import context
from tests.conftest import MONDAY, WEATHER, seed_garment


def test_context_is_created_once_per_day(client, weather_calls):
    first = client.get(f"/api/context?date={MONDAY}").json()
    second = client.get(f"/api/context?date={MONDAY}").json()

    assert len(weather_calls) == 1
    assert first["date"] == second["date"] == MONDAY
    assert first["weather_json"]["source"] == "test"
    assert first["weather_json"]["icon"] == "cloud-sun"
    assert first["season"] == "autumn"
    assert first["formality_levels"] == [1, 2, 3, 4, 5]


def test_weekday_uses_the_persons_workday_level(client):
    ctx = client.get(f"/api/context?date={MONDAY}").json()
    assert ctx["derived_formality"] == 4
    assert ctx["chosen_formality"] == 4
    assert ctx["derived_reason"] == "reason.weekday"
    assert ctx["overridden_at"] is None
    assert ctx["events"] == []


def test_changing_the_profile_level_updates_upcoming_days(client):
    import datetime as dt
    tomorrow = (dt.date.today() + dt.timedelta(days=1))
    while tomorrow.weekday() >= 5:
        tomorrow += dt.timedelta(days=1)
    assert client.get(f"/api/context?date={tomorrow}").json()["chosen_formality"] == 4
    client.patch("/api/persons/1", json={"weekday_level": 2})
    assert client.get(f"/api/context?date={tomorrow}").json()["chosen_formality"] == 2


def test_past_days_keep_their_derived_level(client):
    client.get("/api/context?date=2026-01-05")  # a past Monday
    client.patch("/api/persons/1", json={"weekday_level": 1})
    assert client.get("/api/context?date=2026-01-05").json()["derived_formality"] == 4


def test_override_keeps_derived_level(client):
    client.get(f"/api/context?date={MONDAY}")
    ctx = client.patch("/api/context", json={"date": MONDAY, "chosen_formality": 2}).json()
    assert ctx["chosen_formality"] == 2
    assert ctx["derived_formality"] == 4
    assert ctx["overridden_at"] is not None

    # Choosing the derived level again clears the override.
    ctx = client.patch("/api/context", json={"date": MONDAY, "chosen_formality": 4}).json()
    assert ctx["overridden_at"] is None


def test_override_rejects_levels_outside_the_scale(client):
    for level in (0, 6):
        response = client.patch("/api/context", json={"date": MONDAY, "chosen_formality": level})
        assert response.status_code == 422


def test_derive_formality_defaults_and_events():
    monday = dt.date.fromisoformat(MONDAY)
    saturday = dt.date.fromisoformat("2026-11-21")
    assert context.derive_formality(monday, [], 3, 2) == (3, "reason.weekday", {})
    assert context.derive_formality(saturday, [], 3, 2) == (2, "reason.weekend", {})

    # Events (for a future calendar) can only raise the level.
    events = [{"calendar": "Private", "title": "Wedding of Anna", "start": "14:00"}]
    assert context.derive_formality(saturday, events, 3, 2) == \
        (5, "reason.keyword", {"time": "14:00"})
    events = [{"calendar": "Work", "title": "Client pitch", "start": "09:00", "external": True}]
    assert context.derive_formality(monday, events, 3, 2)[0] == 4
    assert context.derive_formality(monday, events, 5, 2)[0] == 5


def test_suggestions_with_an_empty_wardrobe(client):
    body = client.post("/api/suggestions", json={"date": MONDAY}).json()
    assert body["wardrobe_size"] == 0
    assert body["outfits"] == []


def test_suggestions_compose_outfits_from_candidates(client):
    # Weather: 8–14 °C (11 effective), dry; level 4 on Monday.
    seed_garment(category="top", warmth=2, formality=4)
    seed_garment(category="top", warmth=3, formality=5)
    seed_garment(category="bottom", warmth=3, formality=4)
    seed_garment(category="shoes", warmth=3, formality=4)
    seed_garment(category="outer", warmth=3, formality=4)
    seed_garment(category="outer", warmth=5, formality=4)  # too warm for 11 °C
    seed_garment(category="bottom", warmth=3, formality=2)  # too casual for level 4
    seed_garment(category="bottom", warmth=3, formality=4, status="laundry")

    body = client.post("/api/suggestions", json={"date": MONDAY}).json()
    assert body["chosen_formality"] == 4
    assert body["wardrobe_size"] == 8
    assert body["candidate_count"] == 5
    assert len(body["outfits"]) == 2
    roles = [item["role"] for item in body["outfits"][0]["items"]]
    assert roles == ["top", "bottom", "shoes", "outer"]

def test_offline_first_call_does_not_store_mock_weather(client, monkeypatch):
    from app import db

    def offline(date):
        raise httpx.ConnectError("no network")

    monkeypatch.setattr(context, "fetch_weather", offline)
    ctx = client.get(f"/api/context?date={MONDAY}").json()
    assert ctx["weather_json"]["source"] == "mock"
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM weather").fetchone()[0] == 0

    monkeypatch.setattr(context, "fetch_weather", lambda date: dict(WEATHER))
    ctx = client.get(f"/api/context?date={MONDAY}").json()
    assert ctx["weather_json"]["source"] == "test"
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM weather").fetchone()[0] == 1


def test_stale_weather_is_refreshed_for_upcoming_days(client, weather_calls):
    from app import db

    tomorrow = (dt.date.today() + dt.timedelta(days=1)).isoformat()
    client.get(f"/api/context?date={tomorrow}")
    client.get(f"/api/context?date={tomorrow}")
    assert len(weather_calls) == 1

    with db.connect() as conn:
        conn.execute("UPDATE weather SET fetched_at = datetime('now', '-2 hours')")
    client.get(f"/api/context?date={tomorrow}")
    assert len(weather_calls) == 2


def test_past_days_keep_their_weather_snapshot(client, weather_calls):
    from app import db

    client.get("/api/context?date=2026-01-05")
    with db.connect() as conn:
        conn.execute("UPDATE weather SET fetched_at = datetime('now', '-2 days')")
    client.get("/api/context?date=2026-01-05")
    assert len(weather_calls) == 1


def test_stale_weather_survives_an_offline_refresh(client, monkeypatch):
    from app import db

    tomorrow = (dt.date.today() + dt.timedelta(days=1)).isoformat()
    client.get(f"/api/context?date={tomorrow}")
    with db.connect() as conn:
        conn.execute("UPDATE weather SET fetched_at = datetime('now', '-2 hours')")

    def offline(date):
        raise httpx.ConnectError("no network")

    monkeypatch.setattr(context, "fetch_weather", offline)
    assert client.get(f"/api/context?date={tomorrow}").json()["weather_json"]["source"] == "test"


def test_service_worker_caches_every_shell_module():
    from pathlib import Path

    sw = Path("static/sw.js").read_text()
    for name in ("i18n.js", "app.css"):
        assert f"/static/{name}" in sw
    # Every ES module of the app is part of the shell.
    for module in Path("static/js").glob("*.js"):
        assert f"/static/js/{module.name}" in sw, module.name


def test_suggestions_accept_the_level_being_saved(client):
    for category in ("top", "bottom", "shoes", "outer"):
        seed_garment(category=category, warmth=3, formality=2)
    # Monday is derived as business (4): the casual items only fill in as stopgaps ...
    business = client.post("/api/suggestions", json={"date": MONDAY}).json()
    assert all(i.get("stopgap") for i in business["outfits"][0]["items"])
    # ... unless the UI says casual is being chosen.
    body = client.post("/api/suggestions", json={"date": MONDAY, "chosen_formality": 2}).json()
    assert body["chosen_formality"] == 2
    assert len(body["outfits"]) == 1
    assert not any(i.get("stopgap") for i in body["outfits"][0]["items"])
