import datetime as dt

import pytest

from app import morning
from app.config import get_settings
from app.notify import LogNotifier
from tests.conftest import HERWIG, KERSTIN, seed_garment

MONDAY_MORNING = dt.datetime(2026, 11, 23, 6, 45, 10)


@pytest.fixture
def notifier(client, monkeypatch):
    sent = LogNotifier()
    sent.people = []
    original = sent.send

    def send(notification, person=None):
        sent.people.append(person["name"] if person else None)
        original(notification, person)

    sent.send = send
    monkeypatch.setattr(morning, "get_notifier", lambda: sent)
    monkeypatch.setattr(morning, "_last_failure", {})
    monkeypatch.setenv("IDRESS_PUBLIC_URL", "https://idress.example")
    get_settings.cache_clear()
    client.patch(f"/api/persons/{HERWIG}", json={"morning_at": "06:45"})
    for category in ("top", "bottom", "shoes", "outer"):
        seed_garment(category=category, warmth=3, formality=4, subcategory=f"my {category}")
    return sent


@pytest.mark.parametrize(("time", "due"), [
    ("06:44", False), ("06:45", True), ("09:44", True), ("09:45", False),
])
def test_morning_due(time, due):
    hour, minute = map(int, time.split(":"))
    assert morning.morning_due(dt.datetime(2026, 11, 23, hour, minute), "06:45") is due


def test_sends_exactly_once_per_day(notifier):
    assert morning.morning_tick(MONDAY_MORNING) == 1
    assert morning.morning_tick(MONDAY_MORNING + dt.timedelta(minutes=1)) == 0
    assert len(notifier.sent) == 1
    note = notifier.sent[0]
    assert note.title == "Heute: Business"
    assert "my top, my bottom, my shoes, my outer" in note.message
    assert note.click == "https://idress.example/#today"


def test_a_restart_does_not_send_again(notifier, monkeypatch):
    morning.morning_tick(MONDAY_MORNING)
    # A new process has no memory; the claim in the database decides.
    monkeypatch.setattr(morning, "_last_failure", {})
    assert morning.morning_tick(MONDAY_MORNING + dt.timedelta(hours=1)) == 0
    assert len(notifier.sent) == 1


def test_nobody_without_a_time(notifier, client):
    assert morning.morning_tick(MONDAY_MORNING - dt.timedelta(minutes=5)) == 0
    # Kerstin has no time set: never notified.
    assert notifier.people == []


def test_each_person_at_their_own_time(notifier, client):
    client.patch(f"/api/persons/{KERSTIN}", json={"morning_at": "07:30", "lang": "en"})
    for category in ("top", "bottom", "shoes", "outer"):
        seed_garment(category=category, warmth=3, formality=4, owner_id=KERSTIN,
                     subcategory=f"her {category}")

    assert morning.morning_tick(MONDAY_MORNING) == 1
    assert morning.morning_tick(MONDAY_MORNING.replace(hour=7, minute=31)) == 1
    assert morning.morning_tick(MONDAY_MORNING.replace(hour=8)) == 0
    assert notifier.people == ["Herwig", "Kerstin"]
    assert notifier.sent[1].title == "Today: Business"
    assert "her top" in notifier.sent[1].message and "my top" not in notifier.sent[1].message


def test_a_failed_send_is_retried_later(notifier, monkeypatch):
    calls = []

    class Flaky:
        def send(self, notification, person=None):
            calls.append(notification)
            if len(calls) == 1:
                raise RuntimeError("push down")

    monkeypatch.setattr(morning, "get_notifier", lambda: Flaky())
    assert morning.morning_tick(MONDAY_MORNING) == 0
    assert morning.morning_tick(MONDAY_MORNING + dt.timedelta(minutes=1)) == 0  # waits
    assert morning.morning_tick(MONDAY_MORNING + dt.timedelta(minutes=6)) == 1
    assert len(calls) == 2


def test_the_app_shows_what_was_notified(notifier, client):
    morning.morning_tick(MONDAY_MORNING)
    body = client.post("/api/suggestions", json={"date": "2026-11-23", "lang": "de"}).json()
    names = ", ".join(item["subcategory"] for item in body["outfits"][0]["items"])
    assert names in notifier.sent[0].message
