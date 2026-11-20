"""Web Push: VAPID keys, subscriptions and the notifier.

The VAPID key pair is created on first use and kept in the data directory
(mode 600), so it survives restarts and is part of the backup; subscriptions
are bound to it.
"""

import json
import logging
import os

from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from py_vapid import Vapid, b64urlencode
from pywebpush import WebPushException, webpush

from . import db
from .config import get_settings
from .notify import Notification

log = logging.getLogger(__name__)


def vapid() -> Vapid:
    path = get_settings().data_dir / "vapid_private.pem"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        key = Vapid()
        key.generate_keys()
        key.save_key(str(path))
        os.chmod(path, 0o600)
    return Vapid.from_file(str(path))


def public_key() -> str:
    """The application server key the browser needs to subscribe."""
    raw = vapid().public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return b64urlencode(raw)


def save_subscription(endpoint: str, p256dh: str, auth: str, user_agent: str | None) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO push_subscription (endpoint, p256dh, auth, user_agent)"
            " VALUES (?, ?, ?, ?) ON CONFLICT (endpoint) DO UPDATE SET"
            " p256dh = excluded.p256dh, auth = excluded.auth, user_agent = excluded.user_agent",
            (endpoint, p256dh, auth, user_agent),
        )


def delete_subscription(endpoint: str) -> bool:
    with db.connect() as conn:
        return conn.execute(
            "DELETE FROM push_subscription WHERE endpoint = ?", (endpoint,)
        ).rowcount > 0


def subscriptions() -> list[dict]:
    with db.connect() as conn:
        return [dict(row) for row in conn.execute("SELECT * FROM push_subscription")]


class WebPushNotifier:
    name = "webpush"

    def __init__(self, sender=webpush):
        self.sender = sender  # replaced in tests

    def send(self, notification: Notification) -> int:
        """Push to every subscription; returns how many accepted it.

        Expired subscriptions (404/410) are removed. Raises if every
        delivery failed for another reason, so the morning job retries.
        """
        settings = get_settings()
        payload = json.dumps({"title": notification.title, "body": notification.message,
                              "url": notification.click or "/#today"})
        subject = settings.vapid_subject or (settings.public_url or "mailto:idress@example.com")
        targets = subscriptions()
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
                            vapid_claims={"sub": subject}, ttl=4 * 3600)
                sent += 1
            except WebPushException as exc:
                status = exc.response.status_code if exc.response is not None else None
                if status in (404, 410):
                    delete_subscription(sub["endpoint"])
                    log.warning("web push: removed expired subscription")
                else:
                    errors.append(f"{status}: {exc}")
        if errors and not sent:
            raise RuntimeError("web push failed: " + "; ".join(errors))
        return sent
