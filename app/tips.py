"""What to do about the day's weather with a look: one or two practical hints.

Fixed rules, not Gemini: its sentences praised a cardigan for keeping bare legs warm in
the snow. A hint is a key plus parameters; static/i18n.js and app/notify.py have the texts.
"""

from .context import MOCK_WEATHER
from .suggest import RAIN_BOOTS, Conditions, bare_legs

MAX_TIPS = 2
# From this feels-like maximum on, the jacket comes off on a day with a big swing.
JACKET_OFF_FROM = 17


def look_tips(items: list[dict], cond: Conditions, weather: dict) -> list[dict]:
    """The hints for one look, the most important first; none for a day at home."""
    if not cond.needs_shoes or weather.get("source") == MOCK_WEATHER["source"]:
        return []
    low = round(weather.get("feels_min", weather["temp_min"]))
    high = round(weather.get("feels_max", weather["temp_max"]))
    outer = next((i for i in items if i["role"] == "outer"), None)
    tips = []
    # An evening dress, or a skirt the wearer picked or that is all there is.
    if (cond.cold_for_legs and any(bare_legs(i) for i in items)
            and all(i["role"] != "legwear" for i in items)):
        tips.append({"key": "tip.tights", "args": {"low": low}})
    if any(i["role"] == "shoes" and RAIN_BOOTS.search(i.get("subcategory") or "")
           for i in items):
        tips.append({"key": "tip.rain_boots", "args": {"mm": round(weather["precipitation"])}})
    if cond.wet and not (outer and outer.get("water_resistant")):
        tips.append({"key": "tip.umbrella", "args": {}})
    if low < 0:
        tips.append({"key": "tip.frost", "args": {"low": low}})
    if cond.layered and outer and high >= JACKET_OFF_FROM:
        tips.append({"key": "tip.layers", "args": {"low": low, "high": high}})
    return tips[:MAX_TIPS]
