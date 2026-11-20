import json

import httpx
import pytest

from app.config import get_settings
from app.notify import (
    LogNotifier,
    Notification,
    NtfyNotifier,
    get_notifier,
    morning_notification,
)

WEATHER = {"temp_min": 4.6, "temp_max": 11.2, "precipitation": 3.0, "precip_probability": 90}
SUGGESTIONS = {"chosen_formality": 2, "outfits": [{
    "items": [{"category": "top", "subcategory": "Kapuzenpullover"},
              {"category": "bottom", "subcategory": "Jeans"},
              {"category": "shoes", "subcategory": None}],
    "rationale": "Hält dich trocken.",
}]}


def test_ntfy_publishes_json_with_auth():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json={"id": "x"})

    notifier = NtfyNotifier("https://ntfy.example/", "idress", "pub", "secret",
                            client=httpx.Client(transport=httpx.MockTransport(handler)))
    notifier.send(Notification("Heute: Casual", "Mütze, Schal", "https://i.example/#today",
                               ("shirt",)))

    request = requests[0]
    assert str(request.url) == "https://ntfy.example"
    assert request.headers["authorization"].startswith("Basic ")
    body = json.loads(request.content)
    assert body == {"topic": "idress", "title": "Heute: Casual", "message": "Mütze, Schal",
                    "tags": ["shirt"], "click": "https://i.example/#today"}


def test_ntfy_errors_raise():
    notifier = NtfyNotifier("https://ntfy.example", "t", client=httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(403))))
    with pytest.raises(httpx.HTTPStatusError):
        notifier.send(Notification("a", "b"))


def test_log_notifier_records():
    notifier = LogNotifier()
    notifier.send(Notification("a", "b"))
    assert notifier.sent == [Notification("a", "b")]


def test_get_notifier(monkeypatch):
    assert get_notifier().name == "log"
    monkeypatch.setenv("IDRESS_NOTIFIER", "ntfy")
    get_settings.cache_clear()
    with pytest.raises(RuntimeError, match="NTFY_URL"):
        get_notifier()
    monkeypatch.setenv("NTFY_URL", "https://ntfy.example")
    monkeypatch.setenv("NTFY_TOPIC", "idress")
    get_settings.cache_clear()
    assert get_notifier().name == "ntfy"


def test_morning_notification_text():
    n = morning_notification(SUGGESTIONS, WEATHER, "de", "https://i.example/")
    assert n.title == "Heute: Casual"
    assert n.message.splitlines() == [
        "5–11 °C, Regen", "Kapuzenpullover, Jeans, shoes", "Hält dich trocken.",
    ]
    assert n.click == "https://i.example/#today"


def test_morning_notification_without_outfit():
    n = morning_notification({"chosen_formality": 4, "outfits": []},
                             {**WEATHER, "precip_probability": 0, "precipitation": 0}, "en", None)
    assert n.title == "Today: Business"
    assert "dry" in n.message and "missing items" in n.message
    assert n.click is None
