"""Pydantic models: the single source for garment attributes.

The same model validates extractor output, generates the Gemini response
schema and checks user corrections, so the allowed values live in one place.
"""

import datetime as dt
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator


class Category(StrEnum):
    top = "top"
    bottom = "bottom"
    outer = "outer"
    shoes = "shoes"
    accessory = "accessory"
    onepiece = "onepiece"
    legwear = "legwear"
    dress = "dress"
    skirt = "skirt"
    coat = "coat"
    bag = "bag"


class Pattern(StrEnum):
    solid = "solid"
    striped = "striped"
    checked = "checked"
    printed = "printed"


class Season(StrEnum):
    spring = "spring"
    summer = "summer"
    autumn = "autumn"
    winter = "winter"


Level = Annotated[int, Field(ge=1, le=5)]
Status = Literal["active", "laundry", "retired"]


class Color(BaseModel):
    name: str = Field(description="Colour name")
    hex: str = Field(pattern=r"^#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})$", description="#rrggbb")


class GarmentAttributes(BaseModel):
    """What the extractor has to deliver for one garment."""

    model_config = ConfigDict(extra="ignore")

    category: Category
    subcategory: str = Field(description="Specific garment type, e.g. oxford shirt, chinos")
    colors: list[Color] = Field(
        min_length=1, max_length=3, description="At most two or three, most prominent first"
    )
    pattern: Pattern
    materials: list[str] = Field(default_factory=list)
    warmth: Level = Field(description="1 = for heat … 5 = for hard frost")
    formality: Level = Field(
        description="1 lounge, 2 casual, 3 smart casual, 4 business, 5 formal"
    )
    water_resistant: bool = False
    layerable: bool = False
    season_tags: list[Season] = Field(default_factory=list)


class GarmentPatch(BaseModel):
    """User corrections. Unknown fields are ignored; `confirm` sets confirmed_at."""

    model_config = ConfigDict(extra="ignore")

    category: Category | None = None
    subcategory: str | None = None
    colors: list[Color] | None = None
    pattern: Pattern | None = None
    materials: list[str] | None = None
    warmth: Level | None = None
    formality: Level | None = None
    water_resistant: bool | None = None
    layerable: bool | None = None
    season_tags: list[Season] | None = None
    status: Status | None = None
    user_notes: str | None = None
    owner_id: int | None = None
    favorite: bool | None = None
    confirm: bool = False


# Why a look was rejected -> what the model reads. The keys are the UI's chips.
REJECT_REASONS = {
    "too_cold": "too cold",
    "too_warm": "too warm",
    "colors": "colours or patterns do not go together",
    "occasion": "does not suit the occasion",
    "style": "not their style",
    "piece": "one piece does not work",
}


class Feedback(BaseModel):
    date: dt.date
    garment_ids: list[int] = Field(min_length=1)
    decision: Literal["accepted", "rejected", "worn"]
    rationale: str | None = None
    source: str | None = None
    comment: str | None = None
    # Only kept for a rejected look.
    reasons: list[Literal[*REJECT_REASONS]] = Field(default_factory=list)
    piece_id: int | None = None  # the garment meant by the reason "piece"


STYLE_KEYS = ["classic", "minimal", "casual", "sporty", "elegant", "scandinavian", "preppy",
              "streetwear", "boho", "romantic"]
COLOR_KEYS = ["white", "light_gray", "gray", "black", "navy", "blue", "teal", "green", "yellow",
              "orange", "red", "pink", "violet", "brown", "multi"]


class StyleProfile(BaseModel):
    """A person's taste. Soft preferences: they steer the ranking and the model,
    they never empty a day of suggestions."""

    model_config = ConfigDict(extra="ignore")

    styles: list[Literal[*STYLE_KEYS]] = Field(default_factory=list, max_length=4)
    colors_like: list[Literal[*COLOR_KEYS]] = Field(default_factory=list)
    colors_avoid: list[Literal[*COLOR_KEYS]] = Field(default_factory=list)
    patterns_avoid: list[Pattern] = Field(default_factory=list)
    notes: str = Field(default="", max_length=500,
                       description="own rules in plain words, e.g. no blazer without occasion")


class ContextPatch(BaseModel):
    date: dt.date | None = None
    chosen_formality: Level | None = None
    # An empty string clears the motto; None leaves it alone.
    motto: Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)] | None = None

    @model_validator(mode="after")
    def has_a_change(self) -> ContextPatch:
        if self.chosen_formality is None and self.motto is None:
            raise ValueError("chosen_formality or motto is required")
        return self


# Keys the Gemini response schema (an OpenAPI subset) understands.
_GEMINI_KEYS = {"type", "enum", "items", "properties", "required", "description",
                "minimum", "maximum", "minItems", "maxItems"}


def gemini_schema(model: type[BaseModel], all_required: bool = False) -> dict[str, Any]:
    """The model's JSON schema with references inlined and unsupported keys removed.

    `all_required` marks every top-level field as required, so the model fills
    the ones that have defaults too.
    """
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})

    def clean(node: Any) -> Any:
        if isinstance(node, list):
            return [clean(item) for item in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            resolved = clean(defs[node["$ref"].rsplit("/", 1)[-1]])
            if "description" in node:
                resolved = {**resolved, "description": node["description"]}
            return resolved
        out = {}
        for key, value in node.items():
            if key == "properties":
                out[key] = {name: clean(prop) for name, prop in value.items()}
            elif key in _GEMINI_KEYS:
                out[key] = clean(value)
        return out

    cleaned = clean(schema)
    if all_required:
        cleaned["required"] = list(cleaned["properties"])
    return cleaned
