"""Outfit suggestions, stage 1 and the rule-based composer behind `fake`.

Stage 1 (plan §7) filters the wardrobe with hard rules in Python: weather,
dress-code level, status. Stage 2 composes outfits from the candidates: Gemini
in production. The rule-based composer here serves the `fake` composer (tests,
development, preview) and tells whether a complete outfit is possible at all;
its outfits are never shown in place of Gemini's.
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
# Bare legs are too cold below MID_WANTED_BELOW, or when the coldest waking hour is
# below this, however warm the afternoon gets.
BARE_LEGS_COLDEST = 8
# Skirts and dresses leave the legs bare; trousers and jumpsuits do not. Known
# from the garment type, German or English, since there is no field for it.
BARE_LEGS = re.compile(r"rock|skirt|jupe|kleid|dress|gown|robe|shorts|kostüm", re.I)
# These come with their own jacket.
SUIT = re.compile(r"kostüm|anzug\b|\bsuit|pantsuit", re.I)


def bare_legs(garment: dict) -> bool:
    if garment["category"] in ("dress", "skirt"):
        return True
    return (garment["category"] in ("bottom", "onepiece")
            and bool(BARE_LEGS.search(garment.get("subcategory") or "")))


# A blazer has category outer but is worn indoors like a cardigan. Outside it is
# enough only from MID_WANTED_BELOW up; without an outer layer it is optional.
BLAZER = re.compile(r"blazer|sakko|jackett\b|suit jacket|anzugjacke", re.I)
SMART = 3


def is_blazer(garment: dict) -> bool:
    return garment["category"] == "outer" and bool(BLAZER.search(garment.get("subcategory") or ""))


# Rubber boots are for real rain only, and cold in snow. Suede, mesh and cloth
# shoes stay at home when the ground is wet or white.
RAIN_BOOTS = re.compile(r"(rain|rubber) ?boot|wellington|wellies|gummistiefel|regenstiefel", re.I)
DELICATE = re.compile(r"suede|velours|wildleder|rauleder|nubu[ck]|mesh|canvas|segeltuch"
                      r"|leinen|textil|satin", re.I)


# From this temperature on boots are too warm, unless it rains.
BOOTS_BELOW = 20
BOOTS = re.compile(r"boots?\b|booties|stiefel", re.I)


def shoes_fit_day(garment: dict, cond: Conditions) -> bool:
    if role_of(garment) != "shoes":
        return True
    if RAIN_BOOTS.search(garment.get("subcategory") or ""):
        return cond.soaked
    if (cond.temperature >= BOOTS_BELOW and not cond.wet
            and BOOTS.search(garment.get("subcategory") or "")):
        return False
    if not (cond.wet or cond.snow):
        return True
    texts = [garment.get("subcategory") or "", *(garment.get("materials") or [])]
    return garment["warmth"] > 1 and not DELICATE.search(" ".join(texts))


# Worn items of these roles rest for a few days; coats, shoes and belts are
# often worn several days in a row.
RESTING_ROLES = {"top", "bottom", "onepiece"}

# Lounge means staying at home: no shoes and no outer layer needed.
LOUNGE = 1
# From business up, shoes and dresses are chosen for the occasion, not the
# cold: pumps and evening dresses are worn under a coat in winter too, so only
# the upper end of their warmth window applies.
DRESSY_FROM = 4
FORMAL = 5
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
# From this score on (see `disliked` in app/outfits.py) a piece comes after the
# others: one objection counts 2, being swapped out of a look counts 1.
DISLIKED_FROM = 2
# Below this temperature the model takes warm clothes, so light bottoms and
# one-pieces (below WARM_FROM) come after the warmer ones in the preselection.
# Tops are not affected: a light top is the base layer under a warm one.
COLD_BELOW = 3
WARM_FROM = 3
WARM_ROLES = {"bottom", "onepiece"}

# Layers (#25). The base top is worn indoors all day, so it also takes the
# indoor warmths below HOT_FROM, whatever the weather outside. Below MID_BELOW
# an optional mid layer goes over it: a layerable top of warmth MID_FROM or
# more, or a layerable jacket of category outer up to MID_OUTER_MAX_WARMTH
# (blazer, gilet, fleece). Below MID_WANTED_BELOW at least one look has one.
HOT_FROM = 24
INDOOR_TOP = {1, 2, 3}
MID_BELOW = 17
MID_WANTED_BELOW = 10
MID_FROM = 3
MID_OUTER_MAX_WARMTH = 3
# Below this an outer layer belongs to a complete outfit; in rain always.
OUTER_BELOW = 17
# Rain jackets are worn in warm rain too, as long as they are not warm themselves.
RAIN_OUTER_MAX_WARMTH = 3
# But at most this many warmth steps lighter than the day's outer layer, and in
# the cold (below MID_WANTED_BELOW) only over a mid layer: no windbreaker in winter.
RAIN_OUTER_MAX_STEPS = 1
# From this much rain (mm) in the waking hours, shoes must be waterproof.
SOAKED_FROM = 3.0
# From this much fresh snow (cm) it is a snow day, which is not a wet one: a wool
# coat is fine in snow.
SNOW_FROM = 1.0
SNOW_CM_PER_MM = 0.7  # Open-Meteo: 7 cm of snow are 10 mm of water
# Below MID_WANTED_BELOW an outer layer lighter than the day (a rain jacket, or
# a lighter fallback) must at least be this warm and goes over a mid layer.
COLD_OUTER_MIN_WARMTH = 3
# A coat goes over everything, so it may be this much more formal than the day:
# the wool coat is worn with jeans too. Other pieces stay within one level.
COAT_LEVELS_ABOVE = 2


@dataclass(frozen=True)
class Conditions:
    temperature: float  # effective: feels-like average, after the personal offset
    wet: bool
    level: int  # chosen dress-code level
    season: str
    swing: float = 0.0  # feels-like spread over the day
    soaked: bool = False  # so much rain that shoes must be waterproof
    snow: bool = False
    coldest: float | None = None  # feels-like minimum of the waking hours, after the offset

    @property
    def cold_morning(self) -> bool:
        """A mild day with a cold hour in it: the way to work is colder than the mean."""
        return self.coldest is not None and self.coldest < MID_WANTED_BELOW <= self.temperature

    @property
    def cold_for_legs(self) -> bool:
        return (self.temperature < MID_WANTED_BELOW
                or (self.coldest is not None and self.coldest < BARE_LEGS_COLDEST))

    @property
    def bare_legs_cold(self) -> bool:
        """Too cold to leave the house in a skirt or a dress without tights.

        Not on formal occasions: an evening dress is worn under the coat in winter too.
        """
        return self.tights_wanted and self.level < FORMAL

    @property
    def tights_wanted(self) -> bool:
        """Leaving the house in a skirt or a dress, tights belong under it if there are any."""
        return self.level > LOUNGE and self.cold_for_legs

    @property
    def freezing(self) -> bool:
        """Too cold to leave the house with a thin top right under the coat."""
        return self.level > LOUNGE and self.temperature < COLD_BELOW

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

    @property
    def mid_allowed(self) -> bool:
        return self.temperature < MID_BELOW

    @property
    def mid_wanted(self) -> bool:
        return self.temperature < MID_WANTED_BELOW

    @property
    def blazer_indoors(self) -> bool:
        """Without an outer layer a blazer may still complete the look."""
        return self.level >= SMART and (self.temperature < HOT_FROM or self.level >= DRESSY_FROM)


def conditions(ctx: dict, temp_offset: float = 0.0) -> Conditions:
    """Weather and dress code of a day context.

    `temp_offset` > 0 means "I get cold easily": the day is treated as that
    many degrees colder.
    """
    weather = ctx["weather_json"]
    # Feels-like when the forecast has it (older stored days do not).
    low = weather.get("feels_min", weather["temp_min"])
    high = weather.get("feels_max", weather["temp_max"])
    snowfall = weather.get("snowfall") or 0
    snow = snowfall >= SNOW_FROM
    rain = weather["precipitation"] - snowfall / SNOW_CM_PER_MM
    return Conditions(
        temperature=weather.get("feels_mean", (low + high) / 2) - temp_offset,
        wet=rain >= 1.0 or (weather["precip_probability"] >= 40 and not snow),
        soaked=rain >= SOAKED_FROM,
        snow=snow,
        level=ctx["chosen_formality"],
        season=ctx["season"],
        swing=high - low,
        coldest=low - temp_offset,
    )


def warmth_windows(temperature: float) -> dict[str, set[int]]:
    for lower, windows in BANDS:
        if temperature >= lower:
            return windows
    raise AssertionError("the last band has no lower bound")


def base_window(temperature: float) -> set[int]:
    """Warmths of a base top: the day's top window plus the indoor ones."""
    window = warmth_windows(temperature)["top"]
    return window | INDOOR_TOP if temperature < HOT_FROM else window


def formality_fits(garment: dict, cond: Conditions) -> bool:
    if garment["formality"] is None:
        return False
    above = garment["formality"] - cond.level
    # The same tights go with a casual skirt and with an evening dress.
    if garment["category"] == "legwear" and cond.level > LOUNGE and garment["formality"] >= SMART:
        return True
    if garment["category"] == "coat" and cond.level > LOUNGE and 0 <= above <= COAT_LEVELS_ABOVE:
        return True
    return abs(above) <= 1


def wrong_season(garment: dict, cond: Conditions) -> bool:
    """On a cold day, a piece tagged only for other, warmer seasons.

    A winter tag always fits the cold, also on a cold day in spring. Jackets and
    coats are exempt: rain and warmth decide about them, and there are few.
    """
    tags = garment.get("season_tags") or []
    return (cond.temperature < MID_WANTED_BELOW and role_of(garment) != "outer"
            and bool(tags) and not {cond.season, "winter"} & set(tags))


def off_season(garment: dict, cond: Conditions) -> bool:
    """A candidate tagged for other seasons; rain gear in rain is never one."""
    return (not garment.get("_season_fit", True)
            and not (cond.wet and bool(garment.get("water_resistant"))))


def rain_gear_when_dry(garment: dict, cond: Conditions) -> bool:
    """A light rain jacket on a dry day: other outer layers come first."""
    return (not cond.wet and garment["category"] == "outer"
            and bool(garment.get("water_resistant"))
            and garment["warmth"] <= RAIN_OUTER_MAX_WARMTH)


def light_dress(garment: dict, cond: Conditions) -> bool:
    """A dress or one-piece too thin for a cold day without a layer over it.

    From business up a dress is worn as it is, under the coat.
    """
    return (cond.mid_wanted and cond.level < DRESSY_FROM
            and role_of(garment) == "onepiece" and garment["warmth"] < MID_FROM)


def dress_needs_layer(items: list[dict], candidates: list[dict], cond: Conditions) -> bool:
    """A light dress on a cold day without a mid layer, though a top could be one."""
    return (any(light_dress(i, cond) for i in items)
            and all(i["role"] != "mid" for i in items)
            and any(g["category"] == "top" and can_be_mid(g, cond) for g in candidates))


def can_be_mid(garment: dict, cond: Conditions) -> bool:
    """Whether the garment can be today's mid layer over a base top."""
    if is_blazer(garment):
        return (garment["warmth"] <= MID_OUTER_MAX_WARMTH
                and (cond.mid_allowed or cond.blazer_indoors))
    if not cond.mid_allowed or not garment.get("layerable"):
        return False
    if garment["category"] == "top":
        return garment["warmth"] >= MID_FROM and garment["warmth"] in warmth_windows(
            cond.temperature)["top"]
    # A rain jacket belongs outside, never under another jacket.
    return (garment["category"] == "outer" and garment["warmth"] <= MID_OUTER_MAX_WARMTH
            and not garment.get("water_resistant"))


def warm_underneath(items: list[dict]) -> bool:
    """Whether a light outer layer has something warm under it: a mid layer,
    or a base top or dress that is warm on its own."""
    return any(item["role"] == "mid"
               or (item["role"] in ("top", "onepiece") and item["warmth"] >= MID_FROM)
               for item in items)


def lacks_warm_layer(items: list[dict], cond: Conditions) -> bool:
    """A thin top, or below business a thin dress, straight under the coat in frost."""
    dressed_up = cond.level >= DRESSY_FROM and any(i["role"] == "onepiece" for i in items)
    return cond.freezing and not dressed_up and not warm_underneath(items)


# Jackets for outside: under a coat they do, under a second jacket they do not fit.
STREET_JACKET = re.compile(r"leather|leder|denim|jeans|corduroy|cord(jacke|sakko)|bomber|biker"
                           r"|parka|puffer|daunen|stepp|quilted", re.I)


def doubled_jacket(items: list[dict], cond: Conditions) -> dict | None:
    """The jacket worn under a second jacket where one of them is enough.

    A coat goes over any jacket, and a fleece or a gilet is made for under a jacket. A
    blazer goes there in the cold, in rain and from business up, but not together with a
    sweater; a street jacket only in frost.
    """
    outer = next((i for i in items if i["role"] == "outer"), None)
    under = next((i for i in items if i["role"] == "mid" and i["category"] == "outer"), None)
    suit = any(i["role"] == "onepiece" and SUIT.search(i.get("subcategory") or "") for i in items)
    if under and suit and is_blazer(under):
        return under
    if not outer or not under or outer["category"] == "coat":
        return None
    if is_blazer(under):
        fine = ((cond.wet or cond.mid_wanted or cond.level >= DRESSY_FROM)
                and all(i["role"] != "mid" or i is under for i in items))
    else:
        fine = (cond.temperature < COLD_BELOW
                or not STREET_JACKET.search(under.get("subcategory") or ""))
    return None if fine else under


def rain_jacket(garment: dict, cond: Conditions) -> bool:
    """Whether a jacket lighter than the day's outer window may still go outside."""
    window = warmth_windows(cond.temperature)["outer"]
    return (cond.wet and role_of(garment) == "outer" and garment["water_resistant"]
            and garment["warmth"] <= RAIN_OUTER_MAX_WARMTH
            and (not window or garment["warmth"] >= min(window) - RAIN_OUTER_MAX_STEPS)
            and (cond.temperature >= MID_WANTED_BELOW
                 or garment["warmth"] >= COLD_OUTER_MIN_WARMTH))


def assign_roles(garments: list[dict], cond: Conditions | None = None) -> list[dict]:
    """The garments of one outfit with their layer roles.

    The category fixes the role (`role_of`) except for layers. Of two tops the
    warmer one is the mid layer, and a single top over a dress is one. A jacket
    of category outer is the mid layer under a coat or under a second jacket:
    the one that may only be a mid layer, else a blazer, else the lighter one,
    else the one that is not water-resistant. A blazer on a day that needs no
    outer layer (`cond`) is a mid layer too. Two tops, or two jackets, without
    such an order raise ValueError.
    """
    items = [{**g, "role": role_of(g)} for g in garments]
    tops = [i for i in items if i["role"] == "top"]
    if len(tops) == 2:
        tops.sort(key=lambda i: i["warmth"])
        if tops[0]["warmth"] == tops[1]["warmth"]:
            raise ValueError("two tops of the same warmth")
        tops[1]["role"] = "mid"
    elif len(tops) == 1 and any(i["role"] == "onepiece" for i in items):
        tops[0]["role"] = "mid"
    jackets = [i for i in items if i["category"] == "outer"]
    if len(jackets) == 1 and (any(i["category"] == "coat" for i in items)
                              or (cond and not cond.needs_outer and is_blazer(jackets[0]))):
        jackets[0]["role"] = "mid"
    elif len(jackets) == 2 and not any(i["category"] == "coat" for i in items):
        # The one that may only be a mid layer goes under, then a blazer, then the lighter one;
        # at the same warmth the water-resistant one goes outside.
        jackets.sort(key=lambda i: (not i.get("_mid_only"), not is_blazer(i), i["warmth"],
                                    bool(i.get("water_resistant"))))
        first, second = jackets
        if (not first.get("_mid_only") and is_blazer(first) == is_blazer(second)
                and first["warmth"] == second["warmth"]
                and bool(first.get("water_resistant")) == bool(second.get("water_resistant"))):
            raise ValueError("two jackets of the same warmth")
        first["role"] = "mid"
    return items


def resting(garment: dict, date: str | None, rest_days: int) -> bool:
    """Worn within `rest_days` before `date` (ISO dates compare as strings)."""
    worn = garment.get("last_worn_at")
    if not date or not worn or rest_days <= 0 or role_of(garment) not in RESTING_ROLES:
        return False
    earliest = (dt.date.fromisoformat(date) - dt.timedelta(days=rest_days)).isoformat()
    return earliest <= worn < date


def candidate_filter(garments: list[dict], cond: Conditions, date: str | None = None,
                     rest_days: int = 0, bare_legs_ok: bool = False) -> list[dict]:
    """Stage 1: everything that may be worn on `date`, with `_season_fit` set.

    `bare_legs_ok` keeps the skirts and dresses that lack tights in the cold: the
    wardrobe hints count them.
    """
    windows = warmth_windows(cond.temperature)
    out = []
    for garment in garments:
        if garment["status"] != "active" or garment["extract_state"] != "done":
            continue
        if resting(garment, date, rest_days):
            continue
        role, warmth = role_of(garment), garment["warmth"]
        if not formality_fits(garment, cond) or wrong_season(garment, cond):
            continue
        rain = rain_jacket(garment, cond)
        window = base_window(cond.temperature) if role == "top" else windows.get(role, set())
        if cond.level >= DRESSY_FROM and role in DRESSY_ROLES and window:
            window = set(range(1, max(window) + 1))
        if warmth not in window and not rain and not can_be_mid(garment, cond):
            continue
        if not shoes_fit_day(garment, cond):
            continue
        # On milder days the season is a soft hint: it only lowers the ranking.
        tags = garment["season_tags"] or []
        # A jacket too light for the outer layer may still go under one.
        mid_only = role == "outer" and warmth not in window and not rain
        # So is a blazer in the cold, and where no outer layer is needed.
        if is_blazer(garment) and can_be_mid(garment, cond):
            mid_only = mid_only or cond.mid_wanted or not cond.needs_outer
        # A rain jacket lighter than a cold day asks for a warm layer under it.
        needs_mid = (role == "outer" and warmth not in window and rain
                     and cond.temperature < MID_WANTED_BELOW)
        out.append({**garment, "_season_fit": (not tags) or (cond.season in tags),
                    **({"_mid_only": True} if mid_only else {}),
                    **({"_needs_mid": True} if needs_mid else {})})

    if cond.wet:
        out = _prefer_water_resistant(out, "outer", cond)
    if cond.soaked or cond.snow:
        out = _prefer_water_resistant(out, "shoes", cond)
    out = _widen_single_choices(out, garments, cond, date, rest_days)
    if cond.cold_morning:
        out = _warm_enough_for_the_morning(out, cond)
    if cond.needs_outer:
        out = _without_useless_jackets(out, cond)
    if cond.bare_legs_cold and not bare_legs_ok and all(role_of(g) != "legwear" for g in out):
        out = [g for g in out if not bare_legs(g)]
    return _fill_empty_roles(out, garments, cond, date, rest_days)


def _warm_enough_for_the_morning(out: list[dict], cond: Conditions) -> list[dict]:
    """On a mild day with a cold hour no blazer or thin jacket as the only jacket.

    They stay as mid layers. Without a warmer jacket everything stays as it is, and
    in rain a water-resistant one always does.
    """
    def warm(garment: dict) -> bool:
        return garment["warmth"] >= COLD_OUTER_MIN_WARMTH and not is_blazer(garment)

    outside = [g for g in out if role_of(g) == "outer" and not g.get("_mid_only")]
    if not any(warm(g) for g in outside):
        return out
    kept = []
    for garment in out:
        if (role_of(garment) != "outer" or garment.get("_mid_only") or warm(garment)
                or (cond.wet and garment["water_resistant"])):
            kept.append(garment)
        elif can_be_mid(garment, cond):
            kept.append({**garment, "_mid_only": True})
    return kept


def _without_useless_jackets(out: list[dict], cond: Conditions) -> list[dict]:
    """Drop the jackets that may only go under another one, but fit under none of today's.

    The model puts them there all the same, whatever the prompt says.
    """
    outside = [{**g, "role": "outer"} for g in out
               if role_of(g) == "outer" and not g.get("_mid_only")]
    return [g for g in out if not g.get("_mid_only") or not outside
            or any(not doubled_jacket([o, {**g, "role": "mid"}], cond) for o in outside)]


def _widen_single_choices(out: list[dict], garments: list[dict], cond: Conditions,
                          date: str | None, rest_days: int) -> list[dict]:
    """Add slightly lighter pieces to a needed role that has a single candidate.

    They keep the dress code and are marked `_lighter`. In rain, a role with a
    water-resistant piece only gains water-resistant ones. Below MID_WANTED_BELOW
    a lighter outer layer needs COLD_OUTER_MIN_WARMTH and a mid layer.
    """
    needed = ["shoes"] if cond.needs_shoes else []
    if cond.needs_outer:
        needed.append("outer")
    windows = warmth_windows(cond.temperature)
    for role in needed:
        present = [g for g in out if role_of(g) == role and not g.get("_mid_only")]
        if len(present) != 1 or not windows.get(role):
            continue
        lighter = min(windows[role]) - 1
        # On a cold day a lighter outer layer is worn only over a mid layer.
        cold_outer = role == "outer" and cond.temperature < MID_WANTED_BELOW
        pool = [g for g in garments
                if role_of(g) == role and g["id"] != present[0]["id"]
                and g["status"] == "active" and g["extract_state"] == "done"
                and g["warmth"] == lighter and formality_fits(g, cond)
                and not wrong_season(g, cond)
                and (not ((cond.soaked or cond.snow if role == "shoes" else cond.wet)
                          and present[0]["water_resistant"]) or g["water_resistant"])
                and shoes_fit_day(g, cond)
                and not (cold_outer and is_blazer(g))
                and (not cold_outer or g["warmth"] >= COLD_OUTER_MIN_WARMTH)
                and not resting(g, date, rest_days)]
        pool.sort(key=lambda g: (abs(g["formality"] - cond.level), g["wear_count"], g["id"]))
        out = out + [{**g, "_season_fit": cond.season in (g["season_tags"] or [cond.season]),
                      "_lighter": True, **({"_needs_mid": True} if cold_outer else {})}
                     for g in pool[:MIN_CHOICES - 1]]
    return out


def _fill_empty_roles(out: list[dict], garments: list[dict], cond: Conditions,
                      date: str | None, rest_days: int) -> list[dict]:
    """Bring back the closest pieces for a needed role that ended up empty.

    They are marked `_relaxed`, rank last and go to the model as such.
    """
    present = {role_of(g) for g in out if not g.get("_mid_only")}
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
            not shoes_fit_day(g, cond), cond.mid_wanted and is_blazer(g),
            role == "shoes" and (cond.soaked or cond.snow) and not g["water_resistant"],
            cond.bare_legs_cold and bare_legs(g),
            wrong_season(g, cond), min(abs(g["warmth"] - w) for w in window),
            abs(g["formality"] - cond.level), g["wear_count"], g["id"],
        ))
        if role == "shoes" and (cond.snow or cond.freezing):
            # Loafers are no second choice next to boots that suit the winter.
            pool = [g for g in pool if wrong_season(g, cond) == wrong_season(pool[0], cond)]
        out += [{**g, "_season_fit": False, "_relaxed": True} for g in pool[:FALLBACK_PER_ROLE]]
    return out


def _prefer_water_resistant(garments: list[dict], role: str, cond: Conditions) -> list[dict]:
    """In rain, drop the non-water-resistant items of a role if any are left.

    Only a water-resistant item that is warm enough for the day on its own
    counts: a rain jacket that needs a mid layer does not push out the warm
    coat. A jacket that can be the mid layer stays, but only for that place.
    """
    if not any(role_of(g) == role and g["water_resistant"] and not g.get("_needs_mid")
               for g in garments):
        return garments
    kept = []
    for garment in garments:
        if role_of(garment) != role or garment["water_resistant"]:
            kept.append(garment)
        elif role == "outer" and can_be_mid(garment, cond):
            kept.append({**garment, "_mid_only": True})
    return kept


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
              style: dict | None = None, anchor: int | None = None,
              disliked: dict[int, int] | None = None) -> list[dict]:
    """Rotate the wardrobe: per category the pieces not suggested for longest.

    Rotation runs among the pieces that suit the day: stopgaps, slightly light
    pieces and, on cold days, light bottoms and one-pieces come last. So do pieces
    the wearer objected to, pieces tagged for other seasons and, on dry days, rain
    jackets. On days that want a mid layer, light and warm tops rotate separately, half the
    slots each, so there are base tops and pieces to layer over them. The style
    is a soft preference, so an avoided colour or pattern only loses ties.
    Favourites and the anchor always stay. `last_seen` maps ids to ISO dates.
    """
    def too_light(garment: dict) -> bool:
        return (cond.temperature < COLD_BELOW and role_of(garment) in WARM_ROLES
                and garment["warmth"] < WARM_FROM)

    def group(garment: dict) -> str:
        if garment["category"] == "top" and cond.mid_wanted:
            return "top-warm" if garment["warmth"] >= MID_FROM else "top-light"
        return garment["category"]

    groups: dict[str, list[dict]] = {}
    for garment in candidates:
        groups.setdefault(group(garment), []).append(garment)
    keep = set()
    for name, items in groups.items():
        items = sorted(items, key=lambda g: (
            g.get("_relaxed", False), g.get("_lighter", False), too_light(g),
            off_season(g, cond), rain_gear_when_dry(g, cond),
            (disliked or {}).get(g["id"], 0) >= DISLIKED_FROM,
            last_seen.get(g["id"], ""), max(style_rank(g, style), 0),
            abs(g["formality"] - cond.level), g["wear_count"], g["id"]))
        slots = PRESELECT_PER_CATEGORY // 2 if name.startswith("top-") else PRESELECT_PER_CATEGORY
        keep.update(g["id"] for g in items[:slots])
        keep.update(g["id"] for g in items if g.get("favorite") or g["id"] == anchor)
    return [g for g in candidates if g["id"] in keep]


def compose_heuristic(candidates: list[dict], cond: Conditions, count: int = 3,
                      style: dict | None = None,
                      recent: dict[int, int] | None = None,
                      anchor: int | None = None) -> list[dict]:
    """Up to `count` complete outfits, rotating through the best-ranked items.

    On days that want a mid layer, the first and every second look layer a
    light base top under one where the candidates allow.
    """
    by_role: dict[str, list[dict]] = {}
    for garment in candidates:
        if not garment.get("_mid_only"):
            by_role.setdefault(role_of(garment), []).append(garment)
    by_role["mid"] = [g for g in candidates if can_be_mid(g, cond)]
    for items in by_role.values():
        items.sort(key=lambda g: (
            # Each recent day a piece was suggested counts against it.
            g.get("_relaxed", False), style_rank(g, style) + (recent or {}).get(g["id"], 0),
            g.get("_lighter", False), rain_gear_when_dry(g, cond), layer_rank(g, cond),
            off_season(g, cond), abs(g["formality"] - cond.level), g["wear_count"], g["id"],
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
        needs_mid = any(item.get("_needs_mid") for item in items)
        if (needs_mid or dress_needs_layer(items, candidates, cond)
                or lacks_warm_layer(items, cond)
                or (cond.mid_wanted and len(outfits) % 2 == 0)):
            items = _layered(items, by_role, rank, fixed_role, cond)
        if needs_mid and not warm_underneath(items):
            continue
        # One bag when leaving the house, if the wardrobe has one.
        if cond.needs_shoes and by_role.get("bag"):
            bags = by_role["bag"]
            items.append({"role": "bag", **bags[rank % len(bags)]})
        if ((cond.temperature < LEGWEAR_BELOW or cond.tights_wanted or fixed_role == "legwear")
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


def _layered(items: list[dict], by_role: dict[str, list[dict]], rank: int,
             fixed_role: str | None, cond: Conditions) -> list[dict]:
    """The look with a light base top and a mid layer over it, if one fits."""
    if fixed_role != "top":
        light = [g for g in by_role.get("top", []) if g["warmth"] < MID_FROM]
        items = [{"role": "top", **light[rank % len(light)]}
                 if item["role"] == "top" and light else item for item in items]
    base = next((i for i in items if i["role"] in ("top", "onepiece")), None)
    outer = next((i for i in items if i["role"] == "outer"), None)
    ids = {item["id"] for item in items}

    def fits(garment: dict) -> bool:
        if garment["id"] in ids or base is None:
            return False
        if garment["category"] == "top":
            return base["role"] == "onepiece" or garment["warmth"] > base["warmth"]
        # A jacket is the mid layer only under a coat or a warmer jacket.
        return (outer is not None and (outer["category"] == "coat"
                                       or garment["warmth"] < outer["warmth"])
                and not doubled_jacket([base, outer, {**garment, "role": "mid"}], cond))

    mids = [g for g in by_role.get("mid", []) if fits(g)]
    if not mids:
        return items
    return [*items, {"role": "mid", **mids[rank % len(mids)]}]
