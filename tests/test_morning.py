import datetime as dt
import json

import pytest
import requests
from pywebpush import WebPushException

from app import context, db, morning, persons, webpush
from app.config import get_settings
from app.notify import LogNotifier
from tests.conftest import HERWIG, KERSTIN, seed_garment

MONDAY_MORNING = dt.datetime(2026, 11, 23, 6, 45, 10)
BEFORE_MONDAY = dt.datetime(2026, 11, 22, 12, 0)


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
    monkeypatch.setattr(morning, "_compose_failure", {})
    monkeypatch.setattr(persons, "local_now", lambda: BEFORE_MONDAY)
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


@pytest.mark.parametrize(("now", "slot"), [
    (dt.datetime(2026, 11, 22, 23, 29), None),
    (dt.datetime(2026, 11, 22, 23, 30), dt.datetime(2026, 11, 23, 0, 30)),
    (dt.datetime(2026, 11, 23, 3, 29), dt.datetime(2026, 11, 23, 0, 30)),
    (dt.datetime(2026, 11, 23, 3, 30), None),
])
def test_the_prepare_window_starts_an_hour_early_across_midnight(now, slot):
    assert morning.morning_slot(now, "00:30", morning.PREPARE_LEAD) == slot


@pytest.fixture
def gemini(notifier, monkeypatch):
    """Gemini behind a mock transport: `replies` is popped per request, `calls` counts them."""
    import httpx

    from app import compose
    from tests.test_compose import answer

    with db.connect() as conn:
        ids = [row["id"] for row in conn.execute(
            "SELECT id FROM garment WHERE owner_id = ? ORDER BY id", (HERWIG,))]
    good = answer([{"garment_ids": ids, "headline": "Navy Monday",
                    "rationale": "Gemini picked this."}])
    state = {"calls": 0, "replies": []}

    def handler(request):
        state["calls"] += 1
        return state["replies"].pop(0) if state["replies"] else good

    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setenv("IDRESS_COMPOSER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    get_settings.cache_clear()
    monkeypatch.setattr(compose, "_composer",
                        compose.GeminiComposer("k", "m", client=client, retry_delay=0))
    return state


def overloaded(times):
    import httpx

    return [httpx.Response(503, json={}) for _ in range(times)]


def test_prepare_retries_after_five_minutes_then_pushes_gemini_look(gemini, notifier):
    hour_before = MONDAY_MORNING - dt.timedelta(hours=1)
    gemini["replies"] = overloaded(2)  # the first attempt and its immediate retry (#23)
    assert morning.morning_tick(hour_before) == 0
    assert gemini["calls"] == 2
    assert morning.morning_tick(hour_before + dt.timedelta(minutes=5)) == 0
    assert gemini["calls"] == 3  # Gemini answers now; the set is stored, no push yet
    assert notifier.sent == []

    assert morning.morning_tick(MONDAY_MORNING) == 1
    assert gemini["calls"] == 3  # the push only reads the stored set
    assert "Gemini picked this." in notifier.sent[0].message


def test_a_prepared_set_is_pushed_without_asking_gemini(gemini, notifier):
    morning.morning_tick(MONDAY_MORNING - dt.timedelta(minutes=30))
    calls = gemini["calls"]
    assert calls == 1
    assert morning.morning_tick(MONDAY_MORNING) == 1
    assert gemini["calls"] == calls


def test_gemini_failing_means_one_attempt_per_five_minutes_and_no_push(gemini, notifier, caplog):
    gemini["replies"] = overloaded(10)
    assert morning.morning_tick(MONDAY_MORNING) == 0
    assert morning.morning_tick(MONDAY_MORNING + dt.timedelta(minutes=2)) == 0
    assert gemini["calls"] == 2  # one attempt, retried once inside (#23)
    assert notifier.sent == []
    assert "no morning suggestions for Herwig yet" in caplog.text
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM suggestion_set").fetchone()[0] == 0
    assert morning.morning_tick(MONDAY_MORNING + dt.timedelta(minutes=5)) == 0
    assert gemini["calls"] == 4


@pytest.fixture
def weather_down(monkeypatch):
    """Open-Meteo without an answer until `state["down"]` is False."""
    state = {"down": True}
    working = context.fetch_weather

    def fetch(date):
        if state["down"]:
            raise OSError("open-meteo down")
        return working(date)

    monkeypatch.setattr(context, "fetch_weather", fetch)
    return state


def test_the_look_waits_for_the_weather(gemini, notifier, weather_down):
    hour_before = MONDAY_MORNING - dt.timedelta(hours=1)
    morning.morning_tick(hour_before)
    assert gemini["calls"] == 0
    weather_down["down"] = False
    morning.morning_tick(hour_before + dt.timedelta(minutes=5))
    assert gemini["calls"] == 1
    assert morning.morning_tick(MONDAY_MORNING) == 1
    assert notifier.sent[0].message.startswith("8–14 °C, trocken")


def test_a_push_without_weather_says_so(gemini, notifier, weather_down):
    morning.morning_tick(MONDAY_MORNING - dt.timedelta(minutes=30))
    assert gemini["calls"] == 0
    assert morning.morning_tick(MONDAY_MORNING) == 1
    message = notifier.sent[0].message
    assert message.startswith("Wetter nicht verfügbar\nmy top")
    assert "°C" not in message and "Gemini picked this." not in message


def test_a_look_for_placeholder_weather_is_composed_again(gemini, notifier, weather_down, client):
    client.post("/api/suggestions", json={"date": "2026-11-23"})  # opened in the outage
    assert gemini["calls"] == 1
    weather_down["down"] = False
    morning.morning_tick(MONDAY_MORNING - dt.timedelta(minutes=30))
    assert gemini["calls"] == 2
    with db.connect() as conn:
        sources = [json.loads(row["weather"])["source"] for row in conn.execute(
            "SELECT weather FROM suggestion_log WHERE event = 'composed' ORDER BY id")]
    assert sources == ["mock", "test"]
    assert morning.morning_tick(MONDAY_MORNING) == 1
    assert gemini["calls"] == 2  # once is enough
    message = notifier.sent[0].message
    assert message.startswith("8–14 °C, trocken") and "Gemini picked this." in message


def test_the_old_look_is_not_pushed_while_gemini_fails(gemini, notifier, weather_down, client):
    client.post("/api/suggestions", json={"date": "2026-11-23"})
    weather_down["down"] = False
    gemini["replies"] = overloaded(2)
    assert morning.morning_tick(MONDAY_MORNING) == 0
    assert notifier.sent == []
    assert morning.morning_tick(MONDAY_MORNING + dt.timedelta(minutes=5)) == 1


def test_a_look_for_placeholder_weather_stays_during_the_outage(
        gemini, notifier, weather_down, client):
    client.post("/api/suggestions", json={"date": "2026-11-23"})
    client.post("/api/suggestions", json={"date": "2026-11-23"})
    assert morning.morning_tick(MONDAY_MORNING) == 1
    assert gemini["calls"] == 1
    assert notifier.sent[0].message.startswith("Wetter nicht verfügbar\nmy top")


def test_stored_weather_is_used_while_open_meteo_is_down(gemini, notifier, weather_down, client):
    weather_down["down"] = False
    client.get("/api/context?date=2026-11-23")
    with db.connect() as conn:
        conn.execute("UPDATE weather SET fetched_at = datetime('now', '-1 day')")
    weather_down["down"] = True
    morning.morning_tick(MONDAY_MORNING - dt.timedelta(minutes=30))
    assert gemini["calls"] == 1
    assert morning.morning_tick(MONDAY_MORNING) == 1
    assert notifier.sent[0].message.startswith("8–14 °C, trocken")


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


# ---------------------------------------------------------- per-device delivery

def add_device(name, person=HERWIG):
    webpush.save_subscription(f"https://push.example/{name}", "p256dh", "auth", None, person)


class FakePush:
    """Records pushes per device; `failing` maps a device to the exception it raises."""

    def __init__(self):
        self.calls = []
        self.failing = {}

    def __call__(self, **kwargs):
        device = kwargs["subscription_info"]["endpoint"].rsplit("/", 1)[1]
        self.calls.append(device)
        if device in self.failing:
            raise self.failing[device]


@pytest.fixture
def push(notifier, monkeypatch):
    fake = FakePush()
    monkeypatch.setattr(morning, "get_notifier", lambda: webpush.WebPushNotifier(fake))
    return fake


class ServerError:
    status_code = 500
    text = ""


def test_a_device_added_later_still_gets_the_day(push):
    assert morning.morning_tick(MONDAY_MORNING) == 0  # no device yet: not counted as sent
    add_device("late")
    assert morning.morning_tick(MONDAY_MORNING + dt.timedelta(minutes=30)) == 1
    assert push.calls == ["late"]
    assert morning.morning_tick(MONDAY_MORNING + dt.timedelta(minutes=31)) == 0
    assert push.calls == ["late"]


def test_one_persons_failure_blocks_nobody_else(push, client, monkeypatch):
    client.patch(f"/api/persons/{KERSTIN}", json={"morning_at": "06:45"})
    add_device("his")
    add_device("hers", KERSTIN)
    for category in ("top", "bottom", "shoes", "outer"):
        seed_garment(category=category, warmth=3, formality=4, owner_id=KERSTIN)
    real = morning.load_context

    def broken_for_herwig(day, person):
        if person["id"] == HERWIG:
            raise RuntimeError("weather down")
        return real(day, person)

    monkeypatch.setattr(morning, "load_context", broken_for_herwig)
    assert morning.morning_tick(MONDAY_MORNING) == 1
    assert push.calls == ["hers"]


def test_a_stop_during_sending_does_not_lose_the_day(push):
    add_device("phone")
    push.failing["phone"] = SystemExit()
    with pytest.raises(SystemExit):
        morning.morning_tick(MONDAY_MORNING)
    push.failing.clear()
    assert morning.morning_tick(MONDAY_MORNING + dt.timedelta(minutes=1)) == 1


def test_grace_window_crosses_midnight(push, client):
    client.patch(f"/api/persons/{HERWIG}", json={"morning_at": "23:30"})
    add_device("phone")
    assert morning.morning_due(dt.datetime(2026, 11, 24, 0, 10), "23:30") is True
    assert morning.morning_due(dt.datetime(2026, 11, 24, 2, 30), "23:30") is False
    assert morning.morning_tick(dt.datetime(2026, 11, 24, 0, 10)) == 1
    with db.connect() as conn:
        row = conn.execute("SELECT date FROM push_delivery").fetchone()
    assert row["date"] == "2026-11-23"


def test_a_network_error_does_not_resend_to_served_devices(push, caplog):
    add_device("a")
    add_device("b")
    push.failing["b"] = requests.ConnectionError("no route")
    assert morning.morning_tick(MONDAY_MORNING) == 1
    assert "push.example" in caplog.text
    push.failing.clear()
    assert morning.morning_tick(MONDAY_MORNING + dt.timedelta(minutes=1)) == 0  # waits
    assert morning.morning_tick(MONDAY_MORNING + dt.timedelta(minutes=6)) == 1
    assert sorted(push.calls) == ["a", "b", "b"]
    assert morning.morning_tick(MONDAY_MORNING + dt.timedelta(minutes=12)) == 0
    assert sorted(push.calls) == ["a", "b", "b"]


def test_a_partial_http_failure_is_retried(push):
    add_device("a")
    add_device("b")
    push.failing["b"] = WebPushException("server error", response=ServerError())
    assert morning.morning_tick(MONDAY_MORNING) == 1
    push.failing.clear()
    assert morning.morning_tick(MONDAY_MORNING + dt.timedelta(minutes=6)) == 1
    assert push.calls.count("a") == 1 and push.calls.count("b") == 2


def test_a_time_saved_after_its_slot_waits_for_the_next_day(push, client, monkeypatch):
    add_device("phone")
    saved_at = MONDAY_MORNING.replace(hour=9, minute=30)
    monkeypatch.setattr(persons, "local_now", lambda: saved_at)
    client.patch(f"/api/persons/{HERWIG}", json={"morning_at": "08:00"})
    assert morning.morning_tick(saved_at + dt.timedelta(seconds=30)) == 0
    tomorrow = dt.datetime(2026, 11, 24, 8, 0, 5)
    assert morning.morning_tick(tomorrow) == 1


def test_saving_the_same_time_keeps_the_catch_up(push, client, monkeypatch):
    add_device("phone")
    saved_at = MONDAY_MORNING.replace(hour=8)
    monkeypatch.setattr(persons, "local_now", lambda: saved_at)
    client.patch(f"/api/persons/{HERWIG}", json={"morning_at": "06:45"})  # unchanged
    assert morning.morning_tick(saved_at + dt.timedelta(minutes=1)) == 1


def test_catch_up_after_downtime_still_works(push):
    add_device("phone")
    assert morning.morning_tick(MONDAY_MORNING.replace(hour=9, minute=0)) == 1
