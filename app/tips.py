"""What to do about the day's weather: practical hints for the day and for single looks.

Fixed rules, not Gemini: its sentences praised a cardigan for keeping bare legs warm in
the snow. A hint is a key plus parameters; static/i18n.js and app/notify.py have the texts.
What is true of the whole day is said once above the looks, not again with every look.
"""

from .basics import kind_of
from .context import MOCK_WEATHER
from .suggest import RAIN_BOOTS, Conditions, bare_legs

MAX_TIPS = 2
# From this feels-like maximum on, the jacket comes off on a day with a big swing.
JACKET_OFF_FROM = 17
WARM_ACCESSORIES = ("scarf", "hat", "gloves")
UMBRELLA = {"key": "tip.umbrella", "args": {}}


def _applies(cond: Conditions, weather: dict) -> bool:
    """No hints for a day at home or for placeholder weather."""
    return cond.needs_shoes and weather.get("source") != MOCK_WEATHER["source"]


def _low(weather: dict) -> int:
    return round(weather.get("feels_min", weather["temp_min"]))


def look_tips(items: list[dict], cond: Conditions, weather: dict) -> list[dict]:
    """The hints for one look, the most important first."""
    if not _applies(cond, weather):
        return []
    outer = next((i for i in items if i["role"] == "outer"), None)
    tips = []
    # An evening dress, or a skirt the wearer picked or that is all there is.
    if (cond.cold_for_legs and any(bare_legs(i) for i in items)
            and all(i["role"] != "legwear" for i in items)):
        tips.append({"key": "tip.tights", "args": {"low": _low(weather)}})
    if any(i["role"] == "shoes" and RAIN_BOOTS.search(i.get("subcategory") or "")
           for i in items):
        tips.append({"key": "tip.rain_boots", "args": {"mm": round(weather["precipitation"])}})
    if cond.wet and not (outer and outer.get("water_resistant")):
        tips.append(UMBRELLA)
    return tips[:MAX_TIPS]


def day_tips(garments: list[dict], cond: Conditions, weather: dict) -> list[dict]:
    """The hints that hold for every look of the day.

    In frost they name the scarf, hat and gloves the wearer has entered.
    """
    if not _applies(cond, weather):
        return []
    low, high = _low(weather), round(weather.get("feels_max", weather["temp_max"]))
    tips = []
    if low < 0:
        owned = {kind_of(g) for g in garments if g["status"] == "active"}
        pieces = [kind for kind in WARM_ACCESSORIES if kind in owned]
        tips.append({"key": "tip.frost_with", "args": {"low": low, "pieces": pieces}} if pieces
                    else {"key": "tip.frost", "args": {"low": low}})
    if cond.layered and cond.needs_outer and high >= JACKET_OFF_FROM:
        tips.append({"key": "tip.layers", "args": {"low": low, "high": high}})
    return tips


def share_umbrella(day: list[dict], looks: list[dict]) -> list[dict]:
    """Move the umbrella from the looks to the day when every look asks for it."""
    if len(looks) < 2 or any(UMBRELLA not in look["tips"] for look in looks):
        return day
    for look in looks:
        look["tips"] = [tip for tip in look["tips"] if tip != UMBRELLA]
    return [*day, UMBRELLA]
