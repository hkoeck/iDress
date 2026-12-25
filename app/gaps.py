"""What the wardrobe lacks for the current season.

The suggestion rules run over a few typical days of the season, at the dress-code
levels of the person's profile. What they cannot fill is a gap. No model is asked:
the same rules decide what can be worn, so a hint always matches the looks.
"""

import datetime as dt
import json

from fastapi import APIRouter
from pydantic import BaseModel, Field

from . import context, db
from .outfits import person_garments
from .persons import Person
from .suggest import LOUNGE, Conditions, candidate_filter, role_of

# Typical feels-like temperatures of a day in Vienna, dry; the first is the coldest.
DRY_DAYS = {
    "winter": {"frost": -3, "cold": 5},
    "spring": {"cold": 7, "mild": 14},
    "summer": {"warm": 21, "hot": 28},
    "autumn": {"cold": 7, "mild": 14},
}
RAINY_DAY = {"winter": 5, "spring": 10, "summer": 18, "autumn": 10}
# With fewer pieces the wardrobe is not photographed yet, and everything is "missing".
MIN_GARMENTS = 10
# One lone skirt is no reason to buy tights.
MIN_BARE_LEGS = 2
MAX_GAPS = 3

router = APIRouter(prefix="/api/gaps", tags=["gaps"])


def _choices(garments: list[dict], role: str) -> list[dict]:
    """What the rules offer for a role, without stopgaps and mere mid layers."""
    return [g for g in garments
            if role_of(g) == role and not g.get("_relaxed") and not g.get("_mid_only")]


def find_gaps(garments: list[dict], season: str, levels: set[int],
              temp_offset: float = 0.0) -> list[dict]:
    """The gaps of a season, the most important first, each with a stable `key`."""
    # Washing does not make a piece disappear.
    owned = [{**g, "status": "active"} for g in garments
             if g["status"] != "retired" and g["extract_state"] == "done"]
    if len(owned) < MIN_GARMENTS:
        return []
    # Everybody leaves the house now and then, also with a lounge profile.
    levels = sorted({max(level, LOUNGE + 1) for level in levels})

    def candidates(temperature: float, level: int, rain: bool = False,
                   bare_legs_ok: bool = False) -> list[dict]:
        return candidate_filter(owned, Conditions(
            temperature=temperature - temp_offset, wet=rain, soaked=rain, level=level,
            season=season), bare_legs_ok=bare_legs_ok)

    days = {day: {level: candidates(temperature, level) for level in levels}
            for day, temperature in DRY_DAYS[season].items()}
    rainy = [candidates(RAINY_DAY[season], level, rain=True) for level in levels]
    # Without tights the looks have no skirts and dresses in the cold; here they count.
    cold = [[g for level in levels for g in candidates(DRY_DAYS[season][day], level,
                                                       bare_legs_ok=True)]
            for day in ("frost", "cold") if day in DRY_DAYS[season]]
    missing = _missing(days, season, temp_offset)
    reported = {gap["role"] for gap in missing}
    return [*missing, *_legwear(cold), *_rain(rainy, season, reported),
            *_single(days, season, temp_offset, reported)]


def _needed(temperature: float, level: int, found: list[dict]) -> list[str]:
    cond = Conditions(temperature=temperature, wet=False, level=level, season="")
    roles = ["outer"] if cond.needs_outer else []
    roles.append("shoes")
    # A dress does for top and trousers.
    return roles if _choices(found, "onepiece") else [*roles, "bottom", "top"]


def _missing(days: dict, season: str, temp_offset: float) -> list[dict]:
    """Roles for which nothing fits; one hint per role, for the first such day."""
    gaps: dict[str, dict] = {}
    for day, by_level in days.items():
        temperature = DRY_DAYS[season][day] - temp_offset
        empty: dict[str, list[int]] = {}
        for level, found in by_level.items():
            for role in _needed(temperature, level, found):
                if not _choices(found, role):
                    empty.setdefault(role, []).append(level)
        for role, levels in empty.items():
            # The level matters only if another one of the profile has something.
            level = levels[0] if len(levels) < len(by_level) else None
            gaps.setdefault(role, {
                "key": f"{season}.missing.{role}", "kind": "missing", "role": role, "day": day,
                "level": level})
    return [gaps[role] for role in ("outer", "shoes", "bottom", "top") if role in gaps]


def _legwear(cold: list[list[dict]]) -> list[dict]:
    """Skirts and dresses for cold days that stay in the wardrobe without tights."""
    for found in cold:
        bare = {g["id"] for g in found
                if g["category"] in ("dress", "skirt") and not g.get("_relaxed")}
        if len(bare) >= MIN_BARE_LEGS and not _choices(found, "legwear"):
            return [{"key": "legwear", "kind": "legwear", "role": "legwear", "count": len(bare)}]
    return []


def _rain(rainy: list[list[dict]], season: str, reported: set[str]) -> list[dict]:
    """Nothing water-resistant for a rainy day, at none of the levels.

    Shoes that get wet in summer dry again; nobody buys boots for that.
    """
    roles = ("outer",) if season == "summer" else ("shoes", "outer")
    return [{"key": f"rain.{role}", "kind": "rain", "role": role}
            for role in roles
            if role not in reported
            and not any(g["water_resistant"] for found in rainy for g in _choices(found, role))]


def _single(days: dict, season: str, temp_offset: float, reported: set[str]) -> list[dict]:
    """The one coat or pair of shoes that has to do for every cold day."""
    day, by_level = next(iter(days.items()))
    temperature = DRY_DAYS[season][day] - temp_offset
    gaps = []
    for role in ("outer", "shoes"):
        if role in reported or not all(role in _needed(temperature, level, found)
                                       for level, found in by_level.items()):
            continue
        # A lighter jacket over a sweater helps out, but it is no second coat.
        warm = {g["id"]: g for found in by_level.values() for g in _choices(found, role)
                if not g.get("_lighter") and not g.get("_needs_mid")}
        if len(warm) == 1:
            piece = next(iter(warm.values()))
            gaps.append({"key": f"{season}.single.{role}", "kind": "single", "role": role,
                         "day": day, "piece": {k: piece[k] for k in ("id", "category",
                                                                     "subcategory")}})
    return gaps


@router.get("")
def wardrobe_gaps(person: Person) -> dict:
    """The current season's hints; hidden ones do not take a place of the others."""
    season = context.season_for(dt.date.today())
    gaps = find_gaps(person_garments(person), season,
                     {person["weekday_level"], person["weekend_level"]}, person["temp_offset"])
    hidden = set(person["hidden_gaps"])
    return {"season": season,
            "gaps": [g for g in gaps if g["key"] not in hidden][:MAX_GAPS],
            "hidden": [g for g in gaps if g["key"] in hidden]}


class HiddenGap(BaseModel):
    key: str = Field(min_length=1, max_length=60)
    hidden: bool


@router.put("/hidden")
def hide_gap(person: Person, change: HiddenGap) -> dict:
    keys = {*person["hidden_gaps"], change.key} if change.hidden else (
        {*person["hidden_gaps"]} - {change.key})
    with db.connect() as conn:
        conn.execute("UPDATE person SET hidden_gaps = ? WHERE id = ?",
                     (json.dumps(sorted(keys)), person["id"]))
    return wardrobe_gaps({**person, "hidden_gaps": sorted(keys)})
