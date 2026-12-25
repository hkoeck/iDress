"""Profiles: who is using the app right now.

No accounts and no permissions: the UI sends the chosen person with every
request (`X-Person`). On the homeserver, Authelia's `Remote-User` header
selects the matching person when the UI has not chosen one yet.
"""

import datetime as dt
import json
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from . import db
from .config import get_settings
from .models import StyleProfile

PLACEHOLDER = "Me"
# Muted tones only; the profile picker offers exactly these.
COLORS = ["#4a4440", "#7a6f66", "#5e6a65", "#6a6470", "#8a7d6e", "#4b5560"]

Name = Annotated[str, Field(min_length=1, max_length=40)]
Time = Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
Color = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]


class PersonCreate(BaseModel):
    name: Name
    color: Literal[*COLORS] | None = None


class PersonPatch(BaseModel):
    name: Name | None = None
    color: Literal[*COLORS] | None = None
    temp_offset: Annotated[float, Field(ge=-5, le=5)] | None = None
    morning_at: Time | None = None
    rest_days: Annotated[int, Field(ge=0, le=14)] | None = None
    lang: Literal["de", "en"] | None = None
    remote_user: str | None = None
    style: StyleProfile | None = None
    weekday_level: Annotated[int, Field(ge=1, le=5)] | None = None
    weekend_level: Annotated[int, Field(ge=1, le=5)] | None = None


def _person(row) -> dict | None:
    if row is None:
        return None
    person = dict(row)
    person["style"] = StyleProfile.model_validate(json.loads(person.get("style") or "{}")
                                                  ).model_dump(mode="json")
    person["hidden_gaps"] = json.loads(person["hidden_gaps"])
    return person


def all_persons() -> list[dict]:
    with db.connect() as conn:
        return [_person(row) for row in conn.execute("SELECT * FROM person ORDER BY id")]


def get_person(person_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM person WHERE id = ?", (person_id,)).fetchone()
    return _person(row)


def create_person(name: str, color: str | None = None) -> dict:
    with db.connect() as conn:
        count = conn.execute("SELECT COUNT(*) FROM person").fetchone()[0]
        try:
            person_id = conn.execute(
                "INSERT INTO person (name, color) VALUES (?, ?)",
                (name, color or COLORS[count % len(COLORS)]),
            ).lastrowid
        except db.IntegrityError as exc:
            raise HTTPException(409, f"a person named {name!r} exists") from exc
    return get_person(person_id)


def ensure_persons(names: list[str]) -> None:
    """Startup: make sure the configured profiles exist.

    The placeholder created by migration 008 for existing data takes the
    first name. Nothing is ever deleted here.
    """
    existing = all_persons()
    if not names:
        if not existing:
            create_person(PLACEHOLDER)
        return
    by_name = {p["name"] for p in existing}
    if len(existing) == 1 and existing[0]["name"] == PLACEHOLDER and names[0] not in by_name:
        with db.connect() as conn:
            conn.execute("UPDATE person SET name = ? WHERE id = ?", (names[0], existing[0]["id"]))
        by_name = {names[0]}
    for name in names:
        if name not in by_name:
            create_person(name)


def current_person(
    x_person: Annotated[str | None, Header()] = None,
    remote_user: Annotated[str | None, Header()] = None,
) -> dict:
    """FastAPI dependency: the person a request is made for."""
    person = None
    if x_person:
        person = get_person(int(x_person)) if x_person.isdigit() else None
        if person is None:
            raise HTTPException(400, f"unknown person {x_person!r}")
    elif remote_user:
        with db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM person WHERE remote_user = ?", (remote_user,)
            ).fetchone()
        person = _person(row)
    if person is None:
        raise HTTPException(400, "no person selected (X-Person header)")
    return person


Person = Annotated[dict, Depends(current_person)]

router = APIRouter(prefix="/api/persons", tags=["persons"])


@router.get("")
def list_persons(
    remote_user: Annotated[str | None, Header()] = None,
) -> dict:
    """All profiles, plus which one Authelia's user maps to (if any)."""
    persons = all_persons()
    suggested = next((p["id"] for p in persons if remote_user and p["remote_user"] == remote_user),
                     None)
    return {"persons": persons, "suggested": suggested, "colors": COLORS}


@router.post("", status_code=201)
def add_person(body: PersonCreate) -> dict:
    return create_person(body.name, body.color)


def local_now() -> dt.datetime:
    return dt.datetime.now()


@router.patch("/{person_id}")
def update_person(person_id: int, patch: PersonPatch) -> dict:
    values = patch.model_dump(mode="json", exclude_unset=True)
    if "style" in values:
        values["style"] = json.dumps(values["style"] or {}, ensure_ascii=False)
    if not values:
        raise HTTPException(400, "nothing to change")
    current = get_person(person_id)
    if current is None:
        raise HTTPException(404, "unknown person")
    if "morning_at" in values and values["morning_at"] != current["morning_at"]:
        values["morning_changed_at"] = local_now().isoformat(timespec="seconds")
    assignments = ", ".join(f"{field} = ?" for field in values)
    with db.connect() as conn:
        try:
            conn.execute(f"UPDATE person SET {assignments} WHERE id = ?",
                         [*values.values(), person_id])
        except db.IntegrityError as exc:
            raise HTTPException(409, "name or Authelia user already taken") from exc
    return get_person(person_id)


def configured_names() -> list[str]:
    return get_settings().persons
