"""Day context: weather, events, derived dress-code level.

No calendar is connected yet (CalDAV is deferred, see ROADMAP.md); the level
starts from each person's usual workday or weekend level. Weather comes from
Open-Meteo, with mock values as a fallback when there is no network.

Nothing in this module returns display texts: reasons are keys plus
parameters, weather codes stay codes. The frontend translates (static/i18n.js).
"""

import datetime as dt

import httpx

from .config import get_settings

FORMALITY_LEVELS = [1, 2, 3, 4, 5]

# Keyword -> minimum level, German and English. Coarse on purpose: a correction
# costs one tap and records itself (plan §6.1).
KEYWORDS = {
    5: ["hochzeit", "gala", "premiere", "taufe", "begräbnis", "oper",
        "wedding", "funeral", "ceremony", "opera"],
    4: ["kunde", "kundentermin", "präsentation", "vorstand", "interview",
        "notar", "bank", "beirat", "audit", "pitch",
        "client", "board", "presentation", "notary"],
    3: ["meeting", "jour fixe", "workshop", "schulung", "standup", "review",
        "training session", "sync", "1:1"],
    2: ["urlaub", "frei", "einkaufen", "kino", "spaziergang",
        "holiday", "vacation", "groceries", "cinema", "walk"],
    1: ["home office", "homeoffice", "remote", "wfh"],
}

WORK_CALENDARS = {"arbeit", "work", "büro", "office", "business"}

# Open-Meteo weather code -> icon id in the SVG sprite. The frontend derives the
# label from the code.
WEATHER_ICONS = {
    0: "sun", 1: "sun", 2: "cloud-sun", 3: "cloud",
    45: "fog", 48: "fog",
    51: "drizzle", 53: "drizzle", 55: "drizzle",
    61: "rain", 63: "rain", 65: "rain",
    71: "snow", 73: "snow", 75: "snow",
    80: "rain", 81: "rain", 82: "rain",
    95: "thunder", 96: "thunder", 99: "thunder",
}


# Shown when Open-Meteo is unreachable and nothing is stored yet. Never stored.
MOCK_WEATHER = {
    "temp_min": 8.0, "temp_max": 16.0, "precipitation": 1.2,
    "precip_probability": 55, "wind_max": 18.0, "weather_code": 61,
    "source": "mock",
}


def fetch_weather(date: dt.date) -> dict:
    """Daily forecast from Open-Meteo. Raises httpx.HTTPError when unreachable."""
    params = {
        "latitude": get_settings().lat,
        "longitude": get_settings().lon,
        "daily": "temperature_2m_min,temperature_2m_max,apparent_temperature_min,"
                 "apparent_temperature_max,precipitation_sum,"
                 "precipitation_probability_max,wind_speed_10m_max,weather_code",
        "timezone": "auto",
        "start_date": date.isoformat(),
        "end_date": date.isoformat(),
    }
    response = httpx.get("https://api.open-meteo.com/v1/forecast", params=params, timeout=10)
    response.raise_for_status()
    daily = response.json()["daily"]
    return {
        "temp_min": daily["temperature_2m_min"][0],
        "temp_max": daily["temperature_2m_max"][0],
        # Feels-like (wind and humidity included): what the rules dress for.
        "feels_min": daily["apparent_temperature_min"][0],
        "feels_max": daily["apparent_temperature_max"][0],
        "precipitation": daily["precipitation_sum"][0],
        "precip_probability": daily["precipitation_probability_max"][0],
        "wind_max": daily["wind_speed_10m_max"][0],
        "weather_code": daily["weather_code"][0],
        "source": "open-meteo",
    }


def weather_icon(code: int) -> str:
    return WEATHER_ICONS.get(code, "cloud")


def season_for(date: dt.date) -> str:
    return {12: "winter", 1: "winter", 2: "winter",
            3: "spring", 4: "spring", 5: "spring",
            6: "summer", 7: "summer", 8: "summer",
            9: "autumn", 10: "autumn", 11: "autumn"}[date.month]


def derive_formality(date: dt.date, events: list[dict], weekday_level: int = 3,
                     weekend_level: int = 2) -> tuple[int, str, dict]:
    """Rule-based dress-code level.

    Starts from the person's usual level for workdays or weekends; calendar
    events can only raise it. Returns the level, a reason key and its
    parameters rather than a finished sentence, so the UI can phrase it in any
    language.
    """
    is_weekend = date.weekday() >= 5
    level = weekend_level if is_weekend else weekday_level
    reason_key = "reason.weekend" if is_weekend else "reason.weekday"
    reason_args: dict = {}

    for event in events:
        title = event.get("title", "").lower()
        calendar = event.get("calendar", "")

        if calendar.lower() in WORK_CALENDARS and level < 3:
            level = 3
            reason_key = "reason.work_calendar"
            reason_args = {"calendar": calendar, "time": event["start"]}

        if event.get("external") and level < 4:
            level = 4
            reason_key = "reason.external"
            reason_args = {"time": event["start"]}

        for keyword_level, words in KEYWORDS.items():
            if keyword_level > level and any(word in title for word in words):
                level = keyword_level
                reason_key = "reason.keyword"
                reason_args = {"time": event["start"]}

    return level, reason_key, reason_args
