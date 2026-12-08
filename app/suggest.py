"""Outfit suggestions, stage 1 and the heuristic composer.

Stage 1 (plan §7) filters the wardrobe with hard rules in Python: weather,
dress-code level, status. Stage 2 composes outfits from the candidates; the
heuristic here is the fallback for the Gemini composer.
"""

import datetime as dt
import re
from dataclasses import dataclass

# Warmth windows per role, by effective temperature (°C, lower bound of the
# band). A shirt under a coat is fine at 5 °C, so each role has its own window
# instead of one window for everything.
BANDS: list[tuple[float, dict[str, set[int]]]] = [
    (24, {"top": {1, 2}, "bottom": {1, 2}, "onepiece": {1, 2}, "shoes": {1, 2, 3},
          "outer": set(), "accessory": {1, 2}, "legwear": set()}),
    (17, {"top": {1, 2, 3}, "bottom": {1, 2, 3}, "onepiece": {1, 2, 3}, "shoes": {1, 2, 3},
          "outer": {1, 2}, "accessory": {1, 2}, "legwear": {1, 2}}),
    (10, {"top": {2, 3, 4}, "bottom": {2, 3}, "onepiece": {2, 3, 4}, "shoes": {2, 3, 4},
          "outer": {2, 3}, "accessory": {1, 2, 3}, "legwear": {2, 3}}),
    (3, {"top": {2, 3, 4}, "bottom": {2, 3, 4}, "onepiece": {2, 3, 4}, "shoes": {2, 3, 4},
         "outer": {3, 4}, "accessory": {1, 2, 3, 4}, "legwear": {3, 4}}),
    (float("-inf"), {"top": {2, 3, 4, 5}, "bottom": {2, 3, 4, 5}, "onepiece": {2, 3, 4, 5},
                     "shoes": {3, 4, 5}, "outer": {4, 5}, "accessory": {1, 2, 3, 4, 5},
                     "legwear": {3, 4, 5}}),
]

# A bag has no thermal effect, so the weather never rules one out.
for _, windows in BANDS:
    windows["bag"] = {1, 2, 3, 4, 5}

# The place a category takes in an outfit, where it is not the category itself:
# a dress replaces top and bottom, a skirt is a bottom, a coat is an outer layer.
# The warmth windows and all outfit rules work on these roles.
ROLE_OF_CATEGORY = {"dress": "onepiece", "skirt": "bottom", "coat": "outer"}


def role_of(garment: dict) -> str:
    return ROLE_OF_CATEGORY.get(garment["category"], garment["category"])


# Below this, skirts and dresses get tights when the wardrobe has some.
LEGWEAR_BELOW = 15
# Skirts and dresses leave the legs bare; trousers and jumpsuits do not. Known
# from the garment type, German or English, since there is no field for it.
BARE_LEGS = re.compile(r"rock|skirt|jupe|kleid|dress|gown|robe|shorts", re.I)


def bare_legs(garment: dict) -> bool:
    if garment["category"] in ("dress", "skirt"):
        return True
    return (garment["category"] in ("bottom", "onepiece")
            and bool(BARE_LEGS.search(garment.get("subcategory") or "")))

# Worn items of these roles rest for a few days; coats, shoes and belts are
# often worn several days in a row.
RESTING_ROLES = {"top", "bottom", "onepiece"}

# Lounge means staying at home: no shoes and no outer layer needed.
LOUNGE = 1
# From business up, shoes and dresses are chosen for the occasion, not the
# cold: pumps and evening dresses are worn under a coat in winter too, so only
# the upper end of their warmth window applies.
DRESSY_FROM = 4
DRESSY_ROLES = {"shoes", "onepiece"}

# From this spread (°C) over the day, layerable pieces are preferred (wardrowbe
# uses the same threshold).
SWING_FOR_LAYERS = 8
# When the rules leave a needed role empty, this many of the best-fitting
# pieces of that role come back, so a day is never without an outfit just
# because nothing fits perfectly (wardrowbe keeps 4 per essential role).
FALLBACK_PER_ROLE = 2
# A needed role with only one fitting piece would put it into every outfit, so
# pieces one warmth step lighter join until there are this many.
MIN_CHOICES = 3
# The model sees at most this many pieces per category, the longest unseen
# first; with the whole wardrobe it keeps reaching for the same ones.
PRESELECT_PER_CATEGORY = 8
# Below this temperature the model takes warm clothes, so light tops, bottoms
# and one-pieces (below WARM_FROM) come after the warmer ones in the
# preselection. Otherwise the rotation fills the slots with T-shirts it never uses.
COLD_BELOW = 3
WARM_FROM = 3
WARM_ROLES = {"top", "bottom", "onepiece"}
# One look of the day uses one of these when the weather and dress code allow.
DRESS_CATEGORIES = ("dress", "skirt")

# Below this an outer layer belongs to a complete outfit; in rain always.
OUTER_BELOW = 17
# Rain jackets are worn in warm rain too, as long as they are not warm themselves.
RAIN_OUTER_MAX_WARMTH = 3


@dataclass(frozen=True)
class Conditions:
    temperature: float  # effective: feels-like average, after the personal offset
    wet: bool
    level: int  # chosen dress-code level
    season: str
    swing: float = 0.0  # feels-like spread over the day

    @property
    def layered(self) -> bool:
        """A day that starts cold and gets warm: removable layers pay off."""
        return self.swing >= SWING_FOR_LAYERS

    @property
    def needs_outer(self) -> bool:
        return self.level > LOUNGE and (self.temperature < OUTER_BELOW or self.wet)

    @property
    def needs_shoes(self) -> bool:
        return self.level > LOUNGE


def conditions(ctx: dict, temp_offset: float = 0.0) -> Conditions:
    """Weather and dress code of a day context.

    `temp_offset` > 0 means "I get cold easily": the day is treated as that
    many degrees colder.
    """
    weather = ctx["weather_json"]
    # Feels-like when the forecast has it (older stored days do not).
    low = weather.get("feels_min", weather["temp_min"])
    high = weather.get("feels_max", weather["temp_max"])
    return Conditions(
        temperature=(low + high) / 2 - temp_offset,
        wet=weather["precip_probability"] >= 40 or weather["precipitation"] >= 1.0,
        level=ctx["chosen_formality"],
        season=ctx["season"],
        swing=high - low,
    )


def warmth_windows(temperature: float) -> dict[str, set[int]]:
    for lower, windows in BANDS:
        if temperature >= lower:
            return windows
    raise AssertionError("the last band has no lower bound")


def resting(garment: dict, date: str | None, rest_days: int) -> bool:
    """Worn within `rest_days` before `date` (ISO dates compare as strings)."""
    worn = garment.get("last_worn_at")
    if not date or not worn or rest_days <= 0 or role_of(garment) not in RESTING_ROLES:
        return False
    earliest = (dt.date.fromisoformat(date) - dt.timedelta(days=rest_days)).isoformat()
    return earliest <= worn < date


def candidate_filter(garments: list[dict], cond: Conditions, date: str | None = None,
                     rest_days: int = 0) -> list[dict]:
    """Stage 1: everything that may be worn on `date`, with `_season_fit` set."""
    windows = warmth_windows(cond.temperature)
    out = []
    for garment in garments:
        if garment["status"] != "active" or garment["extract_state"] != "done":
            continue
        if resting(garment, date, rest_days):
            continue
        role, warmth = role_of(garment), garment["warmth"]
        if garment["formality"] is None or abs(garment["formality"] - cond.level) > 1:
            continue
        rain_jacket = (cond.wet and role == "outer" and garment["water_resistant"]
                       and warmth <= RAIN_OUTER_MAX_WARMTH)
        window = windows.get(role, set())
        if cond.level >= DRESSY_FROM and role in DRESSY_ROLES and window:
            window = set(range(1, max(window) + 1))
        if warmth not in window and not rain_jacket:
            continue
        if cond.wet and role == "shoes" and warmth == 1:
            continue  # sandals and the like
        # Season is a soft hint (plan §7): it only lowers the ranking.
        tags = garment["season_tags"] or []
        out.append({**garment, "_season_fit": (not tags) or (cond.season in tags)})

    if cond.wet:
        out = _prefer_water_resistant(out, "outer")
        out = _prefer_water_resistant(out, "shoes")
    out = _widen_single_choices(out, garments, cond, date, rest_days)
    return _fill_empty_roles(out, garments, cond, date, rest_days)


def _widen_single_choices(out: list[dict], garments: list[dict], cond: Conditions,
                          date: str | None, rest_days: int) -> list[dict]:
    """Add slightly lighter pieces to a needed role that has a single candidate.

    They keep the dress code and are marked `_lighter`. In rain, a role with a
    water-resistant piece only gains water-resistant ones.
    """
    needed = ["shoes"] if cond.needs_shoes else []
    if cond.needs_outer:
        needed.append("outer")
    windows = warmth_windows(cond.temperature)
    for role in needed:
        present = [g for g in out if role_of(g) == role]
        if len(present) != 1 or not windows.get(role):
            continue
        lighter = min(windows[role]) - 1
        pool = [g for g in garments
                if role_of(g) == role and g["id"] != present[0]["id"]
                and g["status"] == "active" and g["extract_state"] == "done"
                and g["warmth"] == lighter and g["formality"] is not None
                and abs(g["formality"] - cond.level) <= 1
                and (not (cond.wet and present[0]["water_resistant"]) or g["water_resistant"])
                and not (cond.wet and role == "shoes" and g["warmth"] == 1)
                and not resting(g, date, rest_days)]
        pool.sort(key=lambda g: (abs(g["formality"] - cond.level), g["wear_count"], g["id"]))
        out = out + [{**g, "_season_fit": cond.season in (g["season_tags"] or [cond.season]),
                      "_lighter": True} for g in pool[:MIN_CHOICES - 1]]
    return out


def _fill_empty_roles(out: list[dict], garments: list[dict], cond: Conditions,
                      date: str | None, rest_days: int) -> list[dict]:
    """Bring back the closest pieces for a needed role that ended up empty.

    They are marked `_relaxed`, rank last and go to the model as such.
    """
    present = {role_of(g) for g in out}
    needed = []
    if not ({"top", "bottom"} <= present or "onepiece" in present):
        needed += [r for r in ("top", "bottom") if r not in present]
    if cond.needs_shoes and "shoes" not in present:
        needed.append("shoes")
    if cond.needs_outer and "outer" not in present:
        needed.append("outer")
    if not needed:
        return out
    windows = warmth_windows(cond.temperature)
    for role in needed:
        window = windows.get(role) or {3}
        pool = [g for g in garments
                if role_of(g) == role and g["status"] == "active"
                and g["extract_state"] == "done" and g["formality"] is not None
                and not resting(g, date, rest_days)]
        pool.sort(key=lambda g: (
            min(abs(g["warmth"] - w) for w in window), abs(g["formality"] - cond.level),
            g["wear_count"], g["id"],
        ))
        out += [{**g, "_season_fit": False, "_relaxed": True} for g in pool[:FALLBACK_PER_ROLE]]
    return out


def _prefer_water_resistant(garments: list[dict], role: str) -> list[dict]:
    """In rain, drop the non-water-resistant items of a role if any are left."""
    if not any(role_of(g) == role and g["water_resistant"] for g in garments):
        return garments
    return [g for g in garments if role_of(g) != role or g["water_resistant"]]


def outfit_roles(cond: Conditions, onepiece: bool) -> list[str]:
    roles = ["onepiece"] if onepiece else ["top", "bottom"]
    if cond.needs_shoes:
        roles.append("shoes")
    if cond.needs_outer:
        roles.append("outer")
    return roles


def style_rank(garment: dict, style: dict | None) -> int:
    """Lower is better: favourites first, avoided colours and patterns last."""
    from .images import color_key

    if not style:
        return -2 if garment.get("favorite") else 0
    colors = [color_key(c.get("hex", "")) for c in garment.get("colors") or []]
    rank = 0
    if garment.get("favorite"):
        rank -= 2
    if colors and colors[0] in style.get("colors_like", []):
        rank -= 1
    if any(c in style.get("colors_avoid", []) for c in colors):
        rank += 2
    if garment.get("pattern") in style.get("patterns_avoid", []):
        rank += 2
    return rank


def layer_rank(garment: dict, cond: Conditions) -> int:
    """On days with a big swing, layerable tops and outer layers come first."""
    if cond.layered and role_of(garment) in ("top", "outer") and garment.get("layerable"):
        return -1
    return 0


def preselect(candidates: list[dict], cond: Conditions, last_seen: dict[int, str],
              style: dict | None = None, anchor: int | None = None) -> list[dict]:
    """Rotate the wardrobe: per category the pieces not suggested for longest.

    Rotation runs among the pieces that suit the day: stopgaps, slightly light
    pieces and, on cold days, light clothes come last. The style is a soft
    preference, so an avoided colour or pattern only loses ties. Favourites and
    the anchor always stay. `last_seen` maps ids to ISO dates.
    """
    def too_light(garment: dict) -> bool:
        return (cond.temperature < COLD_BELOW and role_of(garment) in WARM_ROLES
                and garment["warmth"] < WARM_FROM)

    groups: dict[str, list[dict]] = {}
    for garment in candidates:
        groups.setdefault(garment["category"], []).append(garment)
    keep = set()
    for items in groups.values():
        items = sorted(items, key=lambda g: (
            g.get("_relaxed", False), g.get("_lighter", False), too_light(g),
            last_seen.get(g["id"], ""), max(style_rank(g, style), 0),
            abs(g["formality"] - cond.level), g["wear_count"], g["id"]))
        keep.update(g["id"] for g in items[:PRESELECT_PER_CATEGORY])
        keep.update(g["id"] for g in items if g.get("favorite") or g["id"] == anchor)
    return [g for g in candidates if g["id"] in keep]


def with_dress_look(outfits: list[dict], candidates: list[dict], cond: Conditions,
                    count: int, style: dict | None, recent: dict[int, int] | None) -> list[dict]:
    """Make sure one look uses a dress or skirt, if one fits the day."""
    fitting = [g for g in candidates
               if g["category"] in DRESS_CATEGORIES and not g.get("_relaxed")]
    if count < 2 or not outfits or not fitting or any(
            item["category"] in DRESS_CATEGORIES for o in outfits for item in o["items"]):
        return outfits
    fitting.sort(key=lambda g: (
        style_rank(g, style) + (recent or {}).get(g["id"], 0), g["wear_count"], g["id"]))
    for garment in fitting:
        look = compose_heuristic(candidates, cond, 1, style, recent, anchor=garment["id"])
        if look:
            return outfits[:count - 1] + look
    return outfits


def compose_heuristic(candidates: list[dict], cond: Conditions, count: int = 3,
                      style: dict | None = None,
                      recent: dict[int, int] | None = None,
                      anchor: int | None = None) -> list[dict]:
    """Up to `count` complete outfits, rotating through the best-ranked items."""
    by_role: dict[str, list[dict]] = {}
    for garment in candidates:
        by_role.setdefault(role_of(garment), []).append(garment)
    for items in by_role.values():
        items.sort(key=lambda g: (
            # Each recent day a piece was suggested counts against it.
            g.get("_relaxed", False), style_rank(g, style) + (recent or {}).get(g["id"], 0),
            g.get("_lighter", False), layer_rank(g, cond),
            not g["_season_fit"], abs(g["formality"] - cond.level), g["wear_count"], g["id"],
        ))

    # An anchor is the only choice of its role, and every look contains it.
    fixed = next((g for g in candidates if g["id"] == anchor), None)
    fixed_role = role_of(fixed) if fixed else None
    if fixed:
        by_role[fixed_role] = [fixed]
        if fixed_role == "legwear":
            for role in ("bottom", "onepiece"):
                by_role[role] = [g for g in by_role.get(role, []) if bare_legs(g)]

    shapes = []
    if by_role.get("top") and by_role.get("bottom") and fixed_role != "onepiece":
        shapes.append(outfit_roles(cond, onepiece=False))
    if by_role.get("onepiece") and fixed_role not in ("top", "bottom"):
        shapes.append(outfit_roles(cond, onepiece=True))

    outfits, seen = [], set()
    for index in range(count * 2):
        if len(outfits) == count or not shapes:
            break
        roles = shapes[index % len(shapes)]
        if not all(by_role.get(role) for role in roles):
            continue
        rank = index // len(shapes)
        items = [{"role": role, **by_role[role][rank % len(by_role[role])]} for role in roles]
        # One bag when leaving the house, if the wardrobe has one.
        if cond.needs_shoes and by_role.get("bag"):
            bags = by_role["bag"]
            items.append({"role": "bag", **bags[rank % len(bags)]})
        if ((cond.temperature < LEGWEAR_BELOW or fixed_role == "legwear")
                and by_role.get("legwear") and any(bare_legs(item) for item in items)):
            legwear = by_role["legwear"]
            items.append({"role": "legwear", **legwear[rank % len(legwear)]})
        if fixed and all(item["id"] != anchor for item in items):
            if fixed_role not in ("accessory", "bag"):
                continue
            items.append({"role": fixed_role, **fixed})
        key = tuple(sorted(item["id"] for item in items))
        if key in seen:
            continue
        seen.add(key)
        outfits.append({"items": items, "rationale_key": "outfit.heuristic_rationale"})
    return outfits
