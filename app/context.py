"""Day context: weather and derived dress-code level.

The level is each person's usual workday or weekend level. Weather comes from
Open-Meteo, with mock values as a fallback when there is no network.

Nothing in this module returns display texts: reasons are keys, weather codes
stay codes. The frontend translates (static/i18n.js).
"""

import datetime as dt

import httpx

from .config import get_settings

FORMALITY_LEVELS = [1, 2, 3, 4, 5]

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


# The hours clothes are chosen for, 7:00 to 21:00: the frost and the rain of the
# night do not count.
DAY_HOURS = range(7, 21)


def day_weather(hourly: dict) -> dict:
    """The weather of the waking hours from Open-Meteo's hourly values of one day."""
    def hours(key: str) -> list[float]:
        values = [hourly[key][h] for h in DAY_HOURS if h < len(hourly[key])]
        return [v for v in values if v is not None]

    temps, feels = hours("temperature_2m"), hours("apparent_temperature")
    return {
        "temp_min": min(temps), "temp_max": max(temps),
        # Feels-like (wind and humidity included): what the rules dress for.
        "feels_min": min(feels), "feels_max": max(feels),
        "feels_mean": round(sum(feels) / len(feels), 1),
        "precipitation": round(sum(hours("precipitation")), 1),
        "snowfall": round(sum(hours("snowfall")), 1),  # cm
        "precip_probability": max(hours("precipitation_probability"), default=0),
        "wind_max": max(hours("wind_speed_10m"), default=0),
        "weather_code": max(hours("weather_code"), default=3),  # the most severe one
        "source": "open-meteo",
    }


def fetch_weather(date: dt.date) -> dict:
    """The day's forecast from Open-Meteo. Raises httpx.HTTPError when unreachable."""
    params = {
        "latitude": get_settings().lat,
        "longitude": get_settings().lon,
        "hourly": "temperature_2m,apparent_temperature,precipitation,snowfall,"
                  "precipitation_probability,wind_speed_10m,weather_code",
        "timezone": "auto",
        "start_date": date.isoformat(),
        "end_date": date.isoformat(),
    }
    response = httpx.get("https://api.open-meteo.com/v1/forecast", params=params, timeout=10)
    response.raise_for_status()
    return day_weather(response.json()["hourly"])


def weather_icon(code: int) -> str:
    return WEATHER_ICONS.get(code, "cloud")


def season_for(date: dt.date) -> str:
    return {12: "winter", 1: "winter", 2: "winter",
            3: "spring", 4: "spring", 5: "spring",
            6: "summer", 7: "summer", 8: "summer",
            9: "autumn", 10: "autumn", 11: "autumn"}[date.month]


def derive_formality(date: dt.date, weekday_level: int = 3,
                     weekend_level: int = 2) -> tuple[int, str]:
    """The person's usual dress-code level for a workday or a weekend day.

    Returns the level and a reason key rather than a finished sentence, so the
    UI can phrase it in any language. A correction costs one tap and records itself.
    """
    if date.weekday() >= 5:
        return weekend_level, "reason.weekend"
    return weekday_level, "reason.weekday"
