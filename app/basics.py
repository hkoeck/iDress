"""Basics nobody photographs: tights, scarf, hat and gloves.

They are normal garments without a photo, so every rule treats them like any other piece.
This module knows which garment is one of them and which attributes a new one gets.
"""

import re
from typing import Annotated, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from . import db
from .images import SWATCH_HEX
from .models import GarmentAttributes, Level
from .persons import Person

Kind = Literal["tights", "scarf", "hat", "gloves"]
KINDS: tuple[Kind, ...] = ("tights", "scarf", "hat", "gloves")
ACCESSORY_KINDS = {
    "scarf": re.compile(r"scarf|scarves|schal|halstuch|snood|loop", re.I),
    "hat": re.compile(r"\bhat\b|beanie|mütze|haube|\bhut\b", re.I),
    "gloves": re.compile(r"glove|mitten|handschuh|fäustling", re.I),
}
NAMES = {
    "de": {"tights": {2: "Dünne Strumpfhose", 3: "Warme Strumpfhose",
                      4: "Sehr warme Strumpfhose"},
           "scarf": "Schal", "hat": "Mütze", "gloves": "Handschuhe"},
    "en": {"tights": {2: "Thin tights", 3: "Warm tights", 4: "Very warm tights"},
           "scarf": "Scarf", "hat": "Hat", "gloves": "Gloves"},
}
# Two more colours than the colour filter has, because tights often come in them.
COLOR_HEX = {**SWATCH_HEX, "burgundy": "#5e1f2d", "beige": "#c9a98a"}
# Scarf, hat and gloves are for the cold only.
ACCESSORY_WARMTH = 4

router = APIRouter(prefix="/api/basics", tags=["basics"])


def kind_of(garment: dict) -> str | None:
    if garment["category"] == "legwear":
        return "tights"
    if garment["category"] != "accessory":
        return None
    name = garment.get("subcategory") or ""
    return next((kind for kind, words in ACCESSORY_KINDS.items() if words.search(name)), None)


def insert_manual(person: dict, attrs: GarmentAttributes) -> int:
    """Store a garment without a photo and return its id."""
    values = attrs.model_dump(mode="json")
    with db.connect() as conn:
        return conn.execute(
            "INSERT INTO garment (owner_id, category, subcategory, colors, pattern, materials,"
            " warmth, formality, water_resistant, layerable, season_tags, extract_state,"
            " confirmed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'done', datetime('now'))",
            (person["id"], values["category"], values["subcategory"], db.dumps(values["colors"]),
             values["pattern"], db.dumps(values["materials"]), values["warmth"],
             values["formality"], int(values["water_resistant"]), int(values["layerable"]),
             db.dumps(values["season_tags"])),
        ).lastrowid


@router.get("")
def list_basics(person: Person) -> dict:
    """The person's basics by kind, with and without a photo, retired ones too."""
    found: dict[str, list[dict]] = {kind: [] for kind in KINDS}
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM garment WHERE owner_id = ? ORDER BY id",
                            (person["id"],)).fetchall()
    for garment in map(db.row_to_dict, rows):
        if garment["extract_state"] == "done" and (kind := kind_of(garment)):
            found[kind].append({k: garment[k] for k in (
                "id", "category", "subcategory", "colors", "warmth", "status", "thumb_path")})
    return found


class NewBasics(BaseModel):
    kind: Kind
    # One garment per colour.
    colors: list[Literal[*COLOR_HEX]] = Field(min_length=1, max_length=len(COLOR_HEX))
    warmth: Annotated[Level, Field(ge=2, le=4)] = 3
    lang: Literal["de", "en"] = "de"


@router.post("", status_code=201)
def add_basics(person: Person, new: NewBasics) -> dict:
    tights = new.kind == "tights"
    name = NAMES[new.lang][new.kind]
    ids = [insert_manual(person, GarmentAttributes(
        category="legwear" if tights else "accessory",
        subcategory=name[new.warmth] if tights else name,
        colors=[{"name": color, "hex": COLOR_HEX[color]}], pattern="solid",
        warmth=new.warmth if tights else ACCESSORY_WARMTH, formality=3))
        for color in dict.fromkeys(new.colors)]
    return {"ids": ids}
