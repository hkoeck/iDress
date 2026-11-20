import datetime as dt

import pytest

from app import main
from app.config import get_settings
from app.notify import LogNotifier
from tests.conftest import seed_garment

MONDAY_MORNING = dt.datetime(2026, 11, 23, 6, 45, 10)


@pytest.fixture
def notifier(client, monkeypatch):
    sent = LogNotifier()
    monkeypatch.setattr(main, "get_notifier", lambda: sent)
    monkeypatch.setattr(main, "_last_morning_failure", None)
    monkeypatch.setenv("IDRESS_MORNING_AT", "06:45")
    monkeypatch.setenv("IDRESS_PUBLIC_URL", "https://idress.example")
    get_settings.cache_clear()
    for category in ("top", "bottom", "shoes", "outer"):
        seed_garment(category=category, warmth=3, formality=4, subcategory=f"my {category}")
    return sent


@pytest.mark.parametrize(("time", "due"), [
    ("06:44", False), ("06:45", True), ("09:44", True), ("09:45", False),
])
def test_morning_due(time, due):
    hour, minute = map(int, time.split(":"))
    assert main.morning_due(dt.datetime(2026, 11, 23, hour, minute), "06:45") is due


def test_sends_exactly_once_per_day(notifier):
    assert main.morning_tick(MONDAY_MORNING) is True
    assert main.morning_tick(MONDAY_MORNING + dt.timedelta(minutes=1)) is False
    assert len(notifier.sent) == 1
    note = notifier.sent[0]
    assert note.title == "Heute: Business"
    assert "my top, my bottom, my shoes, my outer" in note.message
    assert note.click == "https://idress.example/#today"


def test_a_restart_does_not_send_again(notifier, monkeypatch):
    main.morning_tick(MONDAY_MORNING)
    # A new process has no memory; the claim in the database decides.
    monkeypatch.setattr(main, "_last_morning_failure", None)
    assert main.morning_tick(MONDAY_MORNING + dt.timedelta(hours=1)) is False
    assert len(notifier.sent) == 1


def test_not_due_before_the_time_or_without_a_time(notifier, monkeypatch):
    assert main.morning_tick(MONDAY_MORNING - dt.timedelta(minutes=5)) is False
    monkeypatch.delenv("IDRESS_MORNING_AT")
    get_settings.cache_clear()
    assert main.morning_tick(MONDAY_MORNING) is False
    assert notifier.sent == []


def test_a_failed_send_is_retried_later(notifier, monkeypatch):
    calls = []

    class Flaky:
        def send(self, notification):
            calls.append(notification)
            if len(calls) == 1:
                raise RuntimeError("ntfy down")

    monkeypatch.setattr(main, "get_notifier", lambda: Flaky())
    assert main.morning_tick(MONDAY_MORNING) is False
    assert main.morning_tick(MONDAY_MORNING + dt.timedelta(minutes=1)) is False  # waits
    assert main.morning_tick(MONDAY_MORNING + dt.timedelta(minutes=6)) is True
    assert len(calls) == 2


def test_the_app_shows_what_was_notified(notifier, client):
    main.morning_tick(MONDAY_MORNING)
    body = client.post("/api/suggestions", json={"date": "2026-11-23", "lang": "de"}).json()
    names = ", ".join(item["subcategory"] for item in body["outfits"][0]["items"])
    assert names in notifier.sent[0].message
