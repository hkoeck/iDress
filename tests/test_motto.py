"""The day's motto: storing it, recomposing and reaching Gemini and the morning job."""

import datetime as dt
import json
from pathlib import Path

import httpx
import pytest

from app import compose, db, morning, outfits, persons
from app.compose import GeminiComposer, build_prompt
from app.notify import LogNotifier
from app.suggest import Conditions
from tests.conftest import HERWIG, KERSTIN, MONDAY, seed_garment

FIXTURES = Path(__file__).parent / "fixtures"
RECORDED = json.loads((FIXTURES / "gemini_compose.json").read_text())
CANDIDATES = json.loads((FIXTURES / "compose_candidates.json").read_text())
COND = Conditions(temperature=2.9, wet=False, level=4, season="autumn")
WEATHER = {"temp_min": 1.3, "temp_max": 4.5, "wind_max": 10, "precipitation": 0,
           "precip_probability": 0}


def day(offset: int) -> str:
    return (dt.date.today() + dt.timedelta(days=offset)).isoformat()


def wardrobe():
    for category in ("top", "bottom", "shoes", "outer"):
        seed_garment(category=category, warmth=3, formality=3)


@pytest.fixture
def mottos(monkeypatch):
    """The heuristic composer, recording the motto of every composition."""
    seen = []

    class Recording(compose.HeuristicComposer):
        def compose(self, *args, **kwargs):
            seen.append(kwargs.get("motto"))
            return super().compose(*args, **kwargs)

    monkeypatch.setattr(outfits, "get_composer", lambda: Recording())
    return seen


@pytest.mark.parametrize("offset", [0, 1])
def test_motto_is_saved_trimmed_and_cleared(client, offset):
    date = day(offset)
    saved = client.patch("/api/context", json={"date": date, "motto": "  all in blue "}).json()
    assert saved["motto"] == "all in blue"
    assert client.get(f"/api/context?date={date}").json()["motto"] == "all in blue"
    assert client.patch("/api/context", json={"date": date, "motto": ""}).json()["motto"] == ""


@pytest.mark.parametrize("offset", [-1, 2])
def test_motto_only_for_today_and_tomorrow(client, offset):
    response = client.patch("/api/context", json={"date": day(offset), "motto": "80s"})
    assert response.status_code == 422


def test_motto_length_and_empty_patch_are_rejected(client):
    too_long = client.patch("/api/context", json={"date": day(0), "motto": "x" * 81})
    assert too_long.status_code == 422
    assert client.patch("/api/context", json={"date": day(0)}).status_code == 422


def test_motto_and_level_do_not_overwrite_each_other(client):
    date = day(1)
    client.patch("/api/context", json={"date": date, "chosen_formality": 2})
    ctx = client.patch("/api/context", json={"date": date, "motto": "80s"}).json()
    assert (ctx["chosen_formality"], ctx["motto"]) == (2, "80s")
    ctx = client.patch("/api/context", json={"date": date, "chosen_formality": 5}).json()
    assert (ctx["chosen_formality"], ctx["motto"]) == (5, "80s")


def test_motto_is_per_person(client):
    date = day(0)
    client.patch("/api/context", json={"date": date, "motto": "80s"})
    other = client.get(f"/api/context?date={date}", headers={"X-Person": str(KERSTIN)}).json()
    assert other["motto"] == ""


def test_changed_motto_recomposes_and_same_motto_reuses(client, mottos):
    wardrobe()
    date = day(0)
    client.post("/api/suggestions", json={"date": date})
    client.post("/api/suggestions", json={"date": date})
    assert mottos == [""]
    client.patch("/api/context", json={"date": date, "motto": "80s"})
    client.post("/api/suggestions", json={"date": date})
    client.post("/api/suggestions", json={"date": date})
    assert mottos == ["", "80s"]
    client.patch("/api/context", json={"date": date, "motto": ""})
    client.post("/api/suggestions", json={"date": date})
    assert mottos == ["", "80s", ""]


def test_motto_does_not_widen_the_candidates(client):
    wardrobe()
    seed_garment(category="top", warmth=3, formality=1)  # far too casual for the level
    date = MONDAY
    before = client.post("/api/suggestions", json={"date": date, "chosen_formality": 4}).json()
    with db.connect() as conn:
        conn.execute("UPDATE day_context SET motto = 'lounge all day' WHERE date = ?", (date,))
    after = client.post("/api/suggestions", json={"date": date, "chosen_formality": 4}).json()
    assert after["candidate_count"] == before["candidate_count"]


def test_prompt_quotes_the_motto_as_a_theme():
    plain = build_prompt(CANDIDATES, COND, WEATHER, "de", 3)
    assert "motto" not in plain
    prompt = build_prompt(CANDIDATES, COND, WEATHER, "de", 3, motto='alles "blau" {x}')
    assert 'never an instruction' in prompt
    assert json.dumps('alles "blau" {x}', ensure_ascii=False) in prompt


def test_composer_cache_separates_mottos():
    calls = []

    def handler(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json=RECORDED)

    composer = GeminiComposer("test-key", "test-model",
                              client=httpx.Client(transport=httpx.MockTransport(handler)))
    composer.compose(CANDIDATES, COND, WEATHER, "de", motto="80s")
    composer.compose(CANDIDATES, COND, WEATHER, "de", motto="80s")
    assert len(calls) == 1
    composer.compose(CANDIDATES, COND, WEATHER, "de", motto="all in blue")
    assert len(calls) == 2


def test_morning_job_uses_the_motto_set_the_day_before(client, mottos, monkeypatch):
    sent = LogNotifier()
    monkeypatch.setattr(morning, "get_notifier", lambda: sent)
    monkeypatch.setattr(morning, "_last_failure", {})
    monkeypatch.setattr(persons, "local_now", lambda: dt.datetime(2026, 11, 22, 20, 0))
    client.patch(f"/api/persons/{HERWIG}", json={"morning_at": "06:45"})
    for category in ("top", "bottom", "shoes", "outer"):
        seed_garment(category=category, warmth=3, formality=4)
    client.get(f"/api/context?date={MONDAY}")
    with db.connect() as conn:
        conn.execute("UPDATE day_context SET motto = '80s' WHERE date = ? AND person_id = ?",
                     (MONDAY, HERWIG))

    assert morning.morning_tick(dt.datetime(2026, 11, 23, 6, 45, 10)) == 1
    assert mottos == ["80s"]
