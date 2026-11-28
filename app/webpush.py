"""Web Push: VAPID keys, subscriptions and the notifier.

The VAPID key pair is created on first use and kept in the data directory
(mode 600), so it survives restarts and is part of the backup; subscriptions
are bound to it.
"""

import contextlib
import datetime as dt
import json
import logging
import os
import tempfile
from urllib.parse import urlsplit

from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi import APIRouter, Body, HTTPException, Request
from py_vapid import Vapid, b64urlencode
from pydantic import BaseModel, Field
from pywebpush import WebPushException, webpush
from requests import RequestException

from . import db
from .config import get_settings
from .notify import Notification
from .persons import Person

log = logging.getLogger(__name__)

PUSH_TIMEOUT_S = 10  # a hanging push service must not block the morning loop
DELIVERY_KEEP_DAYS = 7


def vapid() -> Vapid:
    """The key pair; parallel first calls all end up with the same one."""
    path = get_settings().data_dir / "vapid_private.pem"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        # mkstemp creates the file with mode 600. link() fails if the target
        # exists, so exactly one complete key file wins.
        fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".vapid-")
        os.close(fd)
        try:
            key = Vapid()
            key.generate_keys()
            key.save_key(temp)
            with contextlib.suppress(FileExistsError):
                os.link(temp, path)
        finally:
            os.unlink(temp)
    return Vapid.from_file(str(path))


def public_key() -> str:
    """The application server key the browser needs to subscribe."""
    raw = vapid().public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return b64urlencode(raw)


def save_subscription(endpoint: str, p256dh: str, auth: str, user_agent: str | None,
                      person_id: int) -> None:
    """A device belongs to one person; subscribing again moves it."""
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO push_subscription (endpoint, p256dh, auth, user_agent, person_id)"
            " VALUES (?, ?, ?, ?, ?) ON CONFLICT (endpoint) DO UPDATE SET"
            " p256dh = excluded.p256dh, auth = excluded.auth, user_agent = excluded.user_agent,"
            " person_id = excluded.person_id",
            (endpoint, p256dh, auth, user_agent, person_id),
        )


def delete_subscription(endpoint: str) -> bool:
    with db.connect() as conn:
        return conn.execute(
            "DELETE FROM push_subscription WHERE endpoint = ?", (endpoint,)
        ).rowcount > 0


def subscriptions(person_id: int | None = None) -> list[dict]:
    with db.connect() as conn:
        if person_id is None:
            rows = conn.execute("SELECT * FROM push_subscription")
        else:
            rows = conn.execute("SELECT * FROM push_subscription WHERE person_id = ?",
                                (person_id,))
        return [dict(row) for row in rows]


def undelivered(person_id: int, day: dt.date) -> list[dict]:
    """The person's devices that have not received this day's notification."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT s.* FROM push_subscription s WHERE s.person_id = ? AND NOT EXISTS ("
            " SELECT 1 FROM push_delivery d WHERE d.date = ? AND d.person_id = s.person_id"
            " AND d.endpoint = s.endpoint)",
            (person_id, day.isoformat()),
        )
        return [dict(row) for row in rows]


def mark_delivered(person_id: int, day: dt.date, endpoint: str) -> None:
    oldest = day - dt.timedelta(days=DELIVERY_KEEP_DAYS)
    with db.connect() as conn:
        conn.execute("INSERT OR IGNORE INTO push_delivery (date, person_id, endpoint)"
                     " VALUES (?, ?, ?)", (day.isoformat(), person_id, endpoint))
        conn.execute("DELETE FROM push_delivery WHERE date < ?", (oldest.isoformat(),))


class WebPushNotifier:
    name = "webpush"

    def __init__(self, sender=webpush):
        self.sender = sender  # replaced in tests

    def pending(self, person: dict, day: dt.date) -> int:
        return len(undelivered(person["id"], day))

    def send(self, notification: Notification, person: dict | None = None,
             day: dt.date | None = None) -> int:
        """Push to the person's devices (all devices without a person).

        With `day`, only devices still missing that day's notification are
        served and each delivery is recorded. Returns how many accepted it.

        Expired subscriptions (404/410) are removed. Every other failure is
        logged; raises if nothing was delivered, so the morning job retries.
        """
        settings = get_settings()
        payload = json.dumps({"title": notification.title, "body": notification.message,
                              "url": notification.click or "/#today",
                              **({"worn": notification.worn,
                                  "worn_label": notification.worn_label}
                                 if notification.worn else {})})
        subject = settings.vapid_subject or (settings.public_url or "mailto:idress@example.com")
        if day and person:
            targets = undelivered(person["id"], day)
        else:
            targets = subscriptions(person["id"] if person else None)
        if not targets:
            log.warning("web push: no subscriptions, nothing sent")
            return 0
        key = vapid()
        sent, errors = 0, []
        for sub in targets:
            info = {"endpoint": sub["endpoint"],
                    "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]}}
            try:
                self.sender(subscription_info=info, data=payload, vapid_private_key=key,
                            vapid_claims={"sub": subject}, ttl=4 * 3600,
                            timeout=PUSH_TIMEOUT_S, headers={"Urgency": "high"})
            except (WebPushException, RequestException) as exc:
                response = getattr(exc, "response", None)
                status = response.status_code if response is not None else None
                if status in (404, 410):
                    delete_subscription(sub["endpoint"])
                    log.warning("web push: removed expired subscription")
                else:
                    errors.append(f"{status}: {exc}")
                    log.warning("web push to %s failed (%s): %s",
                                urlsplit(sub["endpoint"]).hostname, status, type(exc).__name__)
                continue
            sent += 1
            if day and person:
                mark_delivered(person["id"], day, sub["endpoint"])
        if errors and not sent:
            raise RuntimeError("web push failed: " + "; ".join(errors))
        return sent


# ------------------------------------------------------------------ API

class Subscription(BaseModel):
    endpoint: str = Field(pattern=r"^https://")
    keys: dict[str, str]


router = APIRouter(prefix="/api/push", tags=["push"])


def reject_in_demo() -> None:
    """The morning job serves only the real data, so demo mode cannot manage devices."""
    if db.current_dataset() == "demo":
        raise HTTPException(409, "push is not available in demo mode")


@router.get("/key")
def push_key() -> dict:
    return {"public_key": public_key()}


@router.post("/subscriptions", status_code=201)
def push_subscribe(person: Person, subscription: Subscription, request: Request) -> dict:
    reject_in_demo()
    if not {"p256dh", "auth"} <= subscription.keys.keys():
        raise HTTPException(422, "subscription keys need p256dh and auth")
    save_subscription(subscription.endpoint, subscription.keys["p256dh"],
                      subscription.keys["auth"], request.headers.get("user-agent"), person["id"])
    return {"subscriptions": len(subscriptions(person["id"]))}


@router.post("/status")
def push_status(payload: dict = Body(...)) -> dict:
    """Whom this device's subscription belongs to (None if unknown to the server)."""
    with db.connect() as conn:
        row = conn.execute("SELECT person_id FROM push_subscription WHERE endpoint = ?",
                           (str(payload.get("endpoint", "")),)).fetchone()
    return {"person_id": row["person_id"] if row else None}


@router.delete("/subscriptions", status_code=204)
def push_unsubscribe(payload: dict = Body(...)) -> None:
    reject_in_demo()
    delete_subscription(str(payload.get("endpoint", "")))


@router.post("/test")
def push_test(person: Person) -> dict:
    reject_in_demo()
    text = {"de": ("iDress", f"Benachrichtigungen für {person['name']} funktionieren."),
            "en": ("iDress", f"Notifications for {person['name']} work.")}[person["lang"]]
    try:
        sent = WebPushNotifier().send(Notification(*text, click="/#today"), person)
    except RuntimeError as exc:
        raise HTTPException(502, str(exc)) from exc
    return {"sent": sent}
