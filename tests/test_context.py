import datetime as dt

from app import context
from tests.conftest import MONDAY, seed_garment


def test_context_is_created_once_per_day(client, weather_calls):
    first = client.get(f"/api/context?date={MONDAY}").json()
    second = client.get(f"/api/context?date={MONDAY}").json()

    assert len(weather_calls) == 1
    assert first["date"] == second["date"] == MONDAY
    assert first["weather_json"]["source"] == "test"
    assert first["weather_json"]["icon"] == "cloud-sun"
    assert first["season"] == "autumn"
    assert first["formality_levels"] == [1, 2, 3, 4, 5]


def test_weekday_with_external_client_meeting_is_business(client):
    ctx = client.get(f"/api/context?date={MONDAY}").json()
    assert ctx["derived_formality"] == 4
    assert ctx["chosen_formality"] == 4
    assert ctx["derived_reason"] == "reason.external"
    assert ctx["overridden_at"] is None


def test_weekend_is_casual(client):
    ctx = client.get("/api/context?date=2026-11-21").json()
    assert ctx["derived_formality"] == 2
    assert ctx["derived_reason"] == "reason.weekend"
    assert ctx["events"] == []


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


def test_derive_formality_keywords():
    monday = dt.date.fromisoformat(MONDAY)
    events = [{"calendar": "Private", "title": "Wedding of Anna", "start": "14:00"}]
    level, reason, args = context.derive_formality(monday, events)
    assert (level, reason, args) == (5, "reason.keyword", {"time": "14:00"})

    events = [{"calendar": "Work", "title": "Focus time", "start": "09:00"}]
    level, reason, args = context.derive_formality(monday, events)
    assert (level, reason) == (3, "reason.work_calendar")
    assert args == {"calendar": "Work", "time": "09:00"}

    assert context.derive_formality(monday, []) == (2, "reason.no_events", {})


def test_suggestions_with_an_empty_wardrobe(client):
    body = client.post("/api/suggestions", json={"date": MONDAY}).json()
    assert body["wardrobe_size"] == 0
    assert body["outfits"] == []


def test_suggestions_compose_outfits_from_candidates(client):
    # Weather: 8–14 °C (average 11) -> warmth window {2, 3, 4}; level 4 on Monday.
    seed_garment(category="top", warmth=3, formality=4)
    seed_garment(category="top", warmth=2, formality=5)
    seed_garment(category="bottom", warmth=3, formality=4)
    seed_garment(category="shoes", warmth=3, formality=4)
    seed_garment(category="top", warmth=5, formality=4)  # too warm
    seed_garment(category="bottom", warmth=3, formality=2)  # too casual
    seed_garment(category="bottom", warmth=3, formality=4, status="laundry")

    body = client.post("/api/suggestions", json={"date": MONDAY}).json()
    assert body["chosen_formality"] == 4
    assert body["wardrobe_size"] == 7
    assert body["candidate_count"] == 4
    assert len(body["outfits"]) == 2
    roles = [item["role"] for item in body["outfits"][0]["items"]]
    assert roles == ["top", "bottom", "shoes"]
