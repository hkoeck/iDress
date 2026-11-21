import base64
import stat
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from pywebpush import WebPushException

from app import webpush
from app.config import get_settings
from app.notify import Notification, get_notifier

SUB = {"endpoint": "https://push.example/abc",
       "keys": {"p256dh": "BOrpG_key", "auth": "authsecret"}}


class FakeResponse:
    def __init__(self, status_code):
        self.status_code = status_code
        self.text = ""


def test_vapid_key_is_created_once_and_private(client, isolated_settings):
    key = client.get("/api/push/key").json()["public_key"]
    raw = base64.urlsafe_b64decode(key + "=" * (-len(key) % 4))
    assert len(raw) == 65 and raw[0] == 4  # uncompressed P-256 point
    assert client.get("/api/push/key").json()["public_key"] == key
    path = isolated_settings.data_dir / "vapid_private.pem"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def key_after(barrier):
    barrier.wait()
    return webpush.public_key()


def test_parallel_first_calls_get_one_key(client, isolated_settings):
    for _ in range(20):
        path = isolated_settings.data_dir / "vapid_private.pem"
        path.unlink(missing_ok=True)
        barrier = threading.Barrier(4)
        with ThreadPoolExecutor(4) as pool:
            keys = set(pool.map(key_after, [barrier] * 4))
        assert keys == {webpush.public_key()}
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert not list(isolated_settings.data_dir.glob(".vapid-*"))


def test_subscribe_and_unsubscribe(client):
    assert client.post("/api/push/subscriptions", json=SUB).json() == {"subscriptions": 1}
    assert client.post("/api/push/subscriptions", json=SUB).json() == {"subscriptions": 1}
    assert webpush.subscriptions()[0]["auth"] == "authsecret"
    assert client.request("DELETE", "/api/push/subscriptions",
                          json={"endpoint": SUB["endpoint"]}).status_code == 204
    assert webpush.subscriptions() == []


@pytest.mark.parametrize("body", [
    {**SUB, "endpoint": "http://insecure.example"},
    {**SUB, "keys": {"auth": "x"}},
])
def test_subscribe_rejects_invalid(client, body):
    assert client.post("/api/push/subscriptions", json=body).status_code == 422


def test_notifier_sends_to_every_subscription(client, monkeypatch):
    monkeypatch.setenv("IDRESS_PUBLIC_URL", "https://idress.example")
    get_settings.cache_clear()
    client.post("/api/push/subscriptions", json=SUB)
    client.post("/api/push/subscriptions", json={**SUB, "endpoint": "https://push.example/2"})
    calls = []

    def sender(**kwargs):
        calls.append(kwargs)

    sent = webpush.WebPushNotifier(sender).send(
        Notification("Heute: Casual", "Mütze", "https://idress.example/#today"))
    assert sent == 2
    assert calls[0]["vapid_claims"] == {"sub": "https://idress.example"}
    assert '"title": "Heute: Casual"' in calls[0]["data"]
    assert "Mütze" in calls[0]["data"] or "M\\u00fctze" in calls[0]["data"]


def test_expired_subscriptions_are_removed(client):
    client.post("/api/push/subscriptions", json=SUB)

    def sender(**kwargs):
        raise WebPushException("gone", response=FakeResponse(410))

    assert webpush.WebPushNotifier(sender).send(Notification("a", "b")) == 0
    assert webpush.subscriptions() == []


def test_other_failures_raise_for_a_retry(client):
    client.post("/api/push/subscriptions", json=SUB)

    def sender(**kwargs):
        raise WebPushException("bad jwt", response=FakeResponse(403))

    with pytest.raises(RuntimeError, match="403"):
        webpush.WebPushNotifier(sender).send(Notification("a", "b"))
    assert len(webpush.subscriptions()) == 1


def test_no_subscriptions_is_not_an_error(client):
    assert webpush.WebPushNotifier(lambda **k: None).send(Notification("a", "b")) == 0
    assert client.post("/api/push/test", json={"lang": "en"}).json() == {"sent": 0}


def test_webpush_is_a_notifier_option(monkeypatch):
    monkeypatch.setenv("IDRESS_NOTIFIER", "webpush")
    get_settings.cache_clear()
    assert get_notifier().name == "webpush"


def test_every_push_has_a_timeout_and_urgency(client):
    client.post("/api/push/subscriptions", json=SUB)
    calls = []
    webpush.WebPushNotifier(lambda **kwargs: calls.append(kwargs)).send(Notification("a", "b"))
    assert calls[0]["timeout"] == webpush.PUSH_TIMEOUT_S
    assert calls[0]["headers"] == {"Urgency": "high"}


def test_service_worker_alerts_and_always_lands_on_today():
    source = (Path(__file__).resolve().parent.parent / "static" / "sw.js").read_text()
    assert "renotify: true" in source
    assert "client.navigate(target.href).catch" in source
    assert source.index("client.navigate") < source.index("self.clients.openWindow")


def test_demo_mode_cannot_change_push_devices(client):
    client.post("/api/push/subscriptions", json=SUB)
    assert client.post("/api/demo/on").status_code < 300
    assert client.post("/api/push/subscriptions", json=SUB).status_code == 409
    assert client.request("DELETE", "/api/push/subscriptions",
                          json={"endpoint": SUB["endpoint"]}).status_code == 409
    assert client.post("/api/push/test", json={}).status_code == 409
    assert client.post("/api/demo/off").status_code < 300
    assert len(webpush.subscriptions()) == 1
