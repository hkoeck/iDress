"""The morning suggestion: once a day per person, at the person's own time."""

import datetime as dt
import logging
import threading
import time

from . import db
from .config import get_settings
from .day import load_context
from .notify import get_notifier, morning_notification
from .outfits import build_suggestions
from .persons import all_persons

log = logging.getLogger(__name__)

# Still sent this long after the person's time, e.g. when the app was down;
# later it is skipped for the day.
MORNING_GRACE = dt.timedelta(hours=3)
MORNING_RETRY = dt.timedelta(minutes=5)
_last_failure: dict[int, dt.datetime] = {}
_tick_lock = threading.Lock()  # one round of sends at a time


def morning_slot(now: dt.datetime, morning_at: str) -> dt.datetime | None:
    """Start of the slot `now` falls into, also when the grace window crosses midnight."""
    hour, minute = (int(part) for part in morning_at.split(":"))
    start = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if start > now:
        start -= dt.timedelta(days=1)
    return start if now < start + MORNING_GRACE else None


def morning_due(now: dt.datetime, morning_at: str) -> bool:
    return morning_slot(now, morning_at) is not None


def current_slot(person: dict, now: dt.datetime) -> dt.datetime | None:
    """The person's due slot. A time saved after its slot takes effect next time."""
    if not person["morning_at"]:
        return None
    slot = morning_slot(now, person["morning_at"])
    changed = person.get("morning_changed_at")
    if slot and changed and slot < dt.datetime.fromisoformat(changed):
        return None
    return slot


def already_notified(day: dt.date, person: dict) -> bool:
    with db.connect() as conn:
        row = conn.execute("SELECT notified_at FROM day_context WHERE date = ? AND person_id = ?",
                           (day.isoformat(), person["id"])).fetchone()
    return bool(row and row["notified_at"])


def send_for(person: dict, now: dt.datetime) -> bool:
    """Send the due suggestion to one person; True if a delivery was accepted.

    A day counts as notified only after a delivery. Notifiers with per-device
    tracking (`pending`) are retried for the devices still missing.
    """
    slot = current_slot(person, now)
    if slot is None:
        return False
    failed = _last_failure.get(person["id"])
    if failed and now - failed < MORNING_RETRY:
        return False

    day = slot.date()
    try:
        notifier = get_notifier()
        per_device = hasattr(notifier, "pending")
        if not notifier.pending(person, day) if per_device else already_notified(day, person):
            return False
        load_context(day, person)  # makes sure the row exists
        result = build_suggestions(day, person, person["lang"])
        notification = morning_notification(result, result["weather"], person["lang"],
                                            get_settings().public_url)
        if per_device:
            accepted = notifier.send(notification, person, day=day)
        else:
            notifier.send(notification, person)
            accepted = 1
        missing = notifier.pending(person, day) if per_device else 0
    except Exception as exc:  # noqa: BLE001 - retry later instead of losing the day
        _last_failure[person["id"]] = now
        log.warning("morning notification for %s failed, retrying later: %s",
                    person["name"], exc)
        return False

    if accepted:
        with db.connect() as conn:
            conn.execute(
                "UPDATE day_context SET notified_at = datetime('now')"
                " WHERE date = ? AND person_id = ? AND notified_at IS NULL",
                (day.isoformat(), person["id"]),
            )
    if missing:
        _last_failure[person["id"]] = now
    else:
        _last_failure.pop(person["id"], None)
    return bool(accepted)


def morning_tick(now: dt.datetime | None = None) -> int:
    """Check every person; returns how many were notified. One failure blocks nobody else."""
    now = now or dt.datetime.now()
    if not _tick_lock.acquire(blocking=False):
        return 0
    try:
        sent = 0
        for person in all_persons():
            try:
                sent += send_for(person, now)
            except Exception:  # noqa: BLE001 - isolate each person
                log.exception("morning notification for %s", person["name"])
        return sent
    finally:
        _tick_lock.release()


def morning_loop() -> None:
    while True:
        try:
            morning_tick()
        except Exception:  # noqa: BLE001 - the loop must never die
            log.exception("morning loop")
        time.sleep(30)
