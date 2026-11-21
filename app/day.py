"""The day: household weather and each person's dress code."""

import datetime as dt
import json

from fastapi import APIRouter, HTTPException

from . import context, db
from .models import ContextPatch
from .persons import Person

WEATHER_MAX_AGE = "-1 hour"

router = APIRouter(prefix="/api/context", tags=["day"])


def load_weather(date: dt.date) -> dict:
    """Stored weather, refreshed when stale for today and later days.

    Past days keep their snapshot. A failed fetch stores nothing; without any
    stored weather the mock is shown (never stored).
    """
    with db.connect() as conn:
        row = conn.execute(
            "SELECT data, fetched_at < datetime('now', ?) AS stale FROM weather WHERE date = ?",
            (WEATHER_MAX_AGE, date.isoformat()),
        ).fetchone()
    needs_fetch = row is None or (row["stale"] and date >= dt.date.today())
    if needs_fetch:
        try:
            weather = context.fetch_weather(date)
        except Exception:  # noqa: BLE001 - offline: keep what is stored, if anything
            weather = None
        if weather is not None:
            with db.connect() as conn:
                conn.execute(
                    "INSERT INTO weather (date, data) VALUES (?, ?) ON CONFLICT (date)"
                    " DO UPDATE SET data = excluded.data, fetched_at = datetime('now')",
                    (date.isoformat(), db.dumps(weather)),
                )
            return weather
    if row is not None:
        return json.loads(row["data"])
    return dict(context.MOCK_WEATHER)


def load_context(date: dt.date, person: dict) -> dict:
    events: list[dict] = []  # no calendar connected yet
    derived, reason_key, reason_args = context.derive_formality(
        date, events, person["weekday_level"], person["weekend_level"])

    with db.connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO day_context (date, person_id, derived_formality,"
            " derived_reason, derived_reason_args, chosen_formality) VALUES (?, ?, ?, ?, ?, ?)",
            (date.isoformat(), person["id"], derived, reason_key, db.dumps(reason_args), derived),
        )
        if date >= dt.date.today():
            # Today and later follow the current rules and profile; an override
            # stays. Past days keep their snapshot: the difference between
            # derived and chosen is the learning signal.
            conn.execute(
                "UPDATE day_context SET derived_formality = ?, derived_reason = ?,"
                " derived_reason_args = ?, chosen_formality = CASE WHEN overridden_at IS NULL"
                " THEN ? ELSE chosen_formality END WHERE date = ? AND person_id = ?",
                (derived, reason_key, db.dumps(reason_args), derived, date.isoformat(),
                 person["id"]),
            )
        row = conn.execute(
            "SELECT * FROM day_context WHERE date = ? AND person_id = ?",
            (date.isoformat(), person["id"]),
        ).fetchone()

    stored = db.row_to_dict(row)
    weather = dict(load_weather(date))
    weather["icon"] = context.weather_icon(weather["weather_code"])
    stored["weather_json"] = weather
    stored.pop("notified_at", None)
    stored["season"] = context.season_for(date)
    stored["events"] = events
    stored["formality_levels"] = context.FORMALITY_LEVELS
    return stored


@router.get("")
def get_context(person: Person, date: str | None = None) -> dict:
    target = dt.date.fromisoformat(date) if date else dt.date.today()
    return load_context(target, person)


@router.patch("")
def override_context(person: Person, patch: ContextPatch) -> dict:
    today = dt.date.today()
    target = patch.date or today
    if patch.motto is not None and target not in (today, today + dt.timedelta(days=1)):
        raise HTTPException(422, "A motto can only be set for today or tomorrow")
    level = patch.chosen_formality
    load_context(target, person)  # makes sure the row exists
    with db.connect() as conn:
        if level is not None:
            # derived_formality stays untouched: the difference to
            # chosen_formality is the learning signal (plan §6.1).
            conn.execute(
                "UPDATE day_context SET chosen_formality = ?,"
                " overridden_at = CASE WHEN ? = derived_formality THEN NULL"
                " ELSE datetime('now') END WHERE date = ? AND person_id = ?",
                (level, level, target.isoformat(), person["id"]),
            )
        if patch.motto is not None:
            conn.execute(
                "UPDATE day_context SET motto = ? WHERE date = ? AND person_id = ?",
                (patch.motto, target.isoformat(), person["id"]),
            )
    return load_context(target, person)
