"""Tageskontext: Wetter, Termine, abgeleitete Dresscode-Stufe.

Der Kalender ist im Draft gemockt — CalDAV gegen iCloud ist Spike S1 im Plan
und noch nicht verifiziert. Das Wetter kommt echt von Open-Meteo, mit Fallback
auf Mock-Werte wenn kein Netz da ist.

Nichts in diesem Modul gibt Anzeigetexte zurück: Begründungen sind
Schlüssel plus Parameter, Wettercodes bleiben Codes. Übersetzt wird im
Frontend (static/i18n.js).
"""

import datetime as dt
import os

import httpx

# Platzhalter bis der Standort geklärt ist (offener Punkt §10 im Plan).
LAT = float(os.environ.get("IDRESS_LAT", "48.21"))
LON = float(os.environ.get("IDRESS_LON", "16.37"))

FORMALITY_LEVELS = [1, 2, 3, 4, 5]

# Stichwort -> Mindeststufe, deutsch und englisch. Grob mit Absicht: die
# Korrektur kostet einen Tap und protokolliert sich selbst (§6.1 im Plan).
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

MOCK_EVENTS = [
    {"calendar": "Arbeit", "title": "Jour fixe Team", "start": "09:00",
     "end": "09:30", "external": False},
    {"calendar": "Arbeit", "title": "Kundentermin Müller GmbH", "start": "11:00",
     "end": "12:30", "external": True},
    {"calendar": "Privat", "title": "Laufrunde", "start": "18:30",
     "end": "19:30", "external": False},
]

# Open-Meteo-Wettercode -> Icon-Id im SVG-Sprite. Die Beschriftung macht das
# Frontend anhand des Codes.
WEATHER_ICONS = {
    0: "sun", 1: "sun", 2: "cloud-sun", 3: "cloud",
    45: "fog", 48: "fog",
    51: "drizzle", 53: "drizzle", 55: "drizzle",
    61: "rain", 63: "rain", 65: "rain",
    71: "snow", 73: "snow", 75: "snow",
    80: "rain", 81: "rain", 82: "rain",
    95: "thunder", 96: "thunder", 99: "thunder",
}


def fetch_weather(date: dt.date) -> dict:
    params = {
        "latitude": LAT,
        "longitude": LON,
        "daily": "temperature_2m_min,temperature_2m_max,precipitation_sum,"
                 "precipitation_probability_max,wind_speed_10m_max,weather_code",
        "timezone": "auto",
        "start_date": date.isoformat(),
        "end_date": date.isoformat(),
    }
    try:
        response = httpx.get(
            "https://api.open-meteo.com/v1/forecast", params=params, timeout=10
        )
        response.raise_for_status()
        daily = response.json()["daily"]
        return {
            "temp_min": daily["temperature_2m_min"][0],
            "temp_max": daily["temperature_2m_max"][0],
            "precipitation": daily["precipitation_sum"][0],
            "precip_probability": daily["precipitation_probability_max"][0],
            "wind_max": daily["wind_speed_10m_max"][0],
            "weather_code": daily["weather_code"][0],
            "source": "open-meteo",
        }
    except Exception as exc:  # noqa: BLE001 - Draft: offline muss funktionieren
        return {
            "temp_min": 8.0, "temp_max": 16.0, "precipitation": 1.2,
            "precip_probability": 55, "wind_max": 18.0, "weather_code": 61,
            "source": f"mock ({type(exc).__name__})",
        }


def weather_icon(code: int) -> str:
    return WEATHER_ICONS.get(code, "cloud")


def season_for(date: dt.date) -> str:
    return {12: "winter", 1: "winter", 2: "winter",
            3: "spring", 4: "spring", 5: "spring",
            6: "summer", 7: "summer", 8: "summer",
            9: "autumn", 10: "autumn", 11: "autumn"}[date.month]


def derive_formality(date: dt.date, events: list[dict]) -> tuple[int, str, dict]:
    """Regelbasierte Dresscode-Stufe.

    Gibt Stufe, Begründungs-Schlüssel und dessen Parameter zurück — kein
    fertiger Satz, damit die Oberfläche ihn in jeder Sprache bilden kann.
    """
    is_weekend = date.weekday() >= 5
    level = 2
    reason_key = "reason.weekend" if is_weekend else "reason.no_events"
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
