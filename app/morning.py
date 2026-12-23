"""The morning suggestion: once a day per person, at the person's own time.

Two steps per person in the same loop. Prepare composes the day's set from an
hour before the morning time, retrying every few minutes while Gemini fails. While
there is no weather it waits for it too, until the morning time.
Push sends the notification from the morning time on, once a set is stored;
it only reads that set and never composes. Without a set there is no push.
"""

import datetime as dt
import logging
import threading
import time

from . import db
from .compose import ComposeError
from .config import get_settings
from .context import MOCK_WEATHER
from .day import load_context, load_weather
from .notify import get_notifier, morning_notification
from .outfits import build_suggestions
from .persons import all_persons

log = logging.getLogger(__name__)

# Still sent this long after the person's time, e.g. when the app was down;
# later it is skipped for the day.
MORNING_GRACE = dt.timedelta(hours=3)
MORNING_RETRY = dt.timedelta(minutes=5)
# The day's set is composed this long before the person's time.
PREPARE_LEAD = dt.timedelta(minutes=60)
_last_failure: dict[int, dt.datetime] = {}  # push
_compose_failure: dict[int, dt.datetime] = {}  # prepare
_tick_lock = threading.Lock()  # one round of sends at a time


def morning_slot(now: dt.datetime, morning_at: str,
                 lead: dt.timedelta = dt.timedelta(0)) -> dt.datetime | None:
    """Start of the slot whose window (from `lead` before it to the end of the grace)
    holds `now`, also when the window crosses midnight."""
    hour, minute = (int(part) for part in morning_at.split(":"))
    start = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    for candidate in (start + dt.timedelta(days=1), start, start - dt.timedelta(days=1)):
        if candidate - lead <= now < candidate + MORNING_GRACE:
            return candidate
    return None


def morning_due(now: dt.datetime, morning_at: str) -> bool:
    return morning_slot(now, morning_at) is not None


def current_slot(person: dict, now: dt.datetime,
                 lead: dt.timedelta = dt.timedelta(0)) -> dt.datetime | None:
    """The person's due slot. A time saved after its slot takes effect next time."""
    if not person["morning_at"]:
        return None
    slot = morning_slot(now, person["morning_at"], lead)
    changed = person.get("morning_changed_at")
    if slot and changed and slot < dt.datetime.fromisoformat(changed):
        return None
    return slot


def already_notified(day: dt.date, person: dict) -> bool:
    with db.connect() as conn:
        row = conn.execute("SELECT notified_at FROM day_context WHERE date = ? AND person_id = ?",
                           (day.isoformat(), person["id"])).fetchone()
    return bool(row and row["notified_at"])


def still_due(notifier, person: dict, day: dt.date) -> bool:
    """Not yet delivered: to every device for per-device notifiers, at all otherwise."""
    if hasattr(notifier, "pending"):
        return bool(notifier.pending(person, day))
    return not already_notified(day, person)


def prepare_for(person: dict, now: dt.datetime) -> None:
    """Compose the day's set ahead of the push; retried after a pause while Gemini fails."""
    slot = current_slot(person, now, PREPARE_LEAD)
    if slot is None:
        return
    failed = _compose_failure.get(person["id"])
    if failed and now - failed < MORNING_RETRY:
        return
    day = slot.date()
    try:
        if not still_due(get_notifier(), person, day):
            return
        if now < slot and load_weather(day)["source"] == MOCK_WEATHER["source"]:
            _compose_failure[person["id"]] = now
            log.warning("no weather for %s's morning suggestions yet, retrying in %d min",
                        person["name"], MORNING_RETRY.seconds // 60)
            return
        # Reuses a valid stored set without asking Gemini.
        build_suggestions(day, person, person["lang"])
    except Exception as exc:  # noqa: BLE001 - try again in a few minutes
        _compose_failure[person["id"]] = now
        reason = f"Gemini: {exc}" if isinstance(exc, ComposeError) else exc
        log.warning("no morning suggestions for %s yet, retrying in %d min: %s",
                    person["name"], MORNING_RETRY.seconds // 60, reason)
        return
    _compose_failure.pop(person["id"], None)


def send_for(person: dict, now: dt.datetime) -> bool:
    """Send the due suggestion to one person; True if a delivery was accepted.

    A day counts as notified only after a delivery. Notifiers with per-device
    tracking (`pending`) are retried for the devices still missing. Only a set
    that prepare stored is sent; this never composes.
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
        result = build_suggestions(day, person, person["lang"], compose=False)
        if result is None:
            return False  # not prepared yet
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
                prepare_for(person, now)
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
