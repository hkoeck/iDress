"""The morning suggestion: once a day per person, at the person's own time."""

import datetime as dt
import logging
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


def morning_due(now: dt.datetime, morning_at: str) -> bool:
    hour, minute = (int(part) for part in morning_at.split(":"))
    start = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return start <= now < start + MORNING_GRACE


def send_for(person: dict, now: dt.datetime) -> bool:
    """Send today's suggestion to one person if due and not sent yet."""
    if not person["morning_at"] or not morning_due(now, person["morning_at"]):
        return False
    failed = _last_failure.get(person["id"])
    if failed and now - failed < MORNING_RETRY:
        return False

    today = now.date()
    load_context(today, person)  # makes sure the row exists
    with db.connect() as conn:
        claimed = conn.execute(
            "UPDATE day_context SET notified_at = datetime('now')"
            " WHERE date = ? AND person_id = ? AND notified_at IS NULL",
            (today.isoformat(), person["id"]),
        ).rowcount
    if not claimed:
        return False
    try:
        result = build_suggestions(today, person, person["lang"])
        get_notifier().send(
            morning_notification(result, result["weather"], person["lang"],
                                 get_settings().public_url),
            person,
        )
    except Exception as exc:  # noqa: BLE001 - retry later instead of losing the day
        _last_failure[person["id"]] = now
        log.warning("morning notification for %s failed, retrying later: %s",
                    person["name"], exc)
        with db.connect() as conn:
            conn.execute(
                "UPDATE day_context SET notified_at = NULL WHERE date = ? AND person_id = ?",
                (today.isoformat(), person["id"]),
            )
        return False
    _last_failure.pop(person["id"], None)
    return True


def morning_tick(now: dt.datetime | None = None) -> int:
    """Check every person; returns how many notifications went out."""
    now = now or dt.datetime.now()
    return sum(send_for(person, now) for person in all_persons())


def morning_loop() -> None:
    while True:
        try:
            morning_tick()
        except Exception:  # noqa: BLE001 - the loop must never die
            log.exception("morning loop")
        time.sleep(30)
