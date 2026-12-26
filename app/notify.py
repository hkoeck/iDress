"""Notifications: `log` locally, `ntfy` on the homeserver.

ntfy is published to with JSON (POST to the server root) rather than headers,
because headers cannot carry umlauts and the message is German by default.
"""

import logging
from dataclasses import dataclass

import httpx

from .config import get_settings
from .context import MOCK_WEATHER
from .suggest import SNOW_FROM

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Notification:
    title: str
    message: str
    click: str | None = None  # URL opened when the notification is tapped
    tags: tuple[str, ...] = ()
    # The suggested look, so a notification button can mark it as worn.
    worn: dict | None = None
    worn_label: str | None = None


class LogNotifier:
    name = "log"

    def __init__(self):
        self.sent: list[Notification] = []

    def send(self, notification: Notification, person: dict | None = None) -> None:
        self.sent.append(notification)
        log.warning("notification for %s: %s — %s (%s)",
                    person["name"] if person else "everyone", notification.title,
                    notification.message.replace("\n", " / "), notification.click)


class NtfyNotifier:
    name = "ntfy"

    def __init__(self, url: str, topic: str, user: str | None = None,
                 password: str | None = None, client: httpx.Client | None = None):
        self.url = url.rstrip("/")
        self.topic = topic
        self.auth = (user, password) if user and password else None
        self.client = client or httpx.Client(timeout=15)

    def send(self, notification: Notification, person: dict | None = None) -> None:
        # One topic for the household: the title says whom it is for.
        title = f"{person['name']} · {notification.title}" if person else notification.title
        body = {"topic": self.topic, "title": title,
                "message": notification.message, "tags": list(notification.tags)}
        if notification.click:
            body["click"] = notification.click
        response = self.client.post(self.url, json=body, auth=self.auth)
        response.raise_for_status()


def get_notifier():
    settings = get_settings()
    if settings.notifier == "webpush":
        from .webpush import WebPushNotifier

        return WebPushNotifier()
    if settings.notifier == "ntfy":
        if not settings.ntfy_url or not settings.ntfy_topic:
            raise RuntimeError("IDRESS_NOTIFIER=ntfy needs NTFY_URL and NTFY_TOPIC")
        return NtfyNotifier(settings.ntfy_url, settings.ntfy_topic,
                            settings.ntfy_user, settings.ntfy_password)
    return LogNotifier()


# The notification is the one server-side text the user reads; like the UI
# strings in static/i18n.js, the German texts are locale data.
TEXTS = {
    "de": {"title": "Heute: {level}", "worn": "Getragen", "rain": "Regen", "snow": "Schnee",
           "dry": "trocken",
           "no_weather": "Wetter nicht verfügbar",
           "tip.tights": "Gefühlt bis {low} °C: Strumpfhose dazu.",
           "tip.rain_boots": "{mm} mm Regen: Schuhe zum Wechseln einpacken.",
           "tip.umbrella": "Regen: Schirm mitnehmen.",
           "tip.frost": "Gefühlt bis {low} °C: Kopf, Hals und Hände warm einpacken.",
           "tip.frost_with": "Gefühlt bis {low} °C: {pieces} dazu.",
           "pieces": {"scarf": "Schal", "hat": "Mütze", "gloves": "Handschuhe"}, "and": "und",
           "tip.layers": "{low} bis {high} °C: Die Jacke kannst du zwischendurch ausziehen.",
           "levels": {1: "Lounge", 2: "Casual", 3: "Smart Casual", 4: "Business", 5: "Festlich"},
           "empty": "Kein passendes Outfit — für heute fehlen Teile in der Garderobe."},
    "en": {"title": "Today: {level}", "worn": "Worn it", "rain": "rain", "snow": "snow",
           "dry": "dry",
           "no_weather": "Weather not available",
           "tip.tights": "Feels like {low} °C at the coldest: wear tights with it.",
           "tip.rain_boots": "{mm} mm of rain: pack shoes to change into.",
           "tip.umbrella": "Rain: take an umbrella.",
           "tip.frost": "Feels like {low} °C at the coldest: cover your head, neck and hands.",
           "tip.frost_with": "Feels like {low} °C at the coldest: add your {pieces}.",
           "pieces": {"scarf": "scarf", "hat": "hat", "gloves": "gloves"}, "and": "and",
           "tip.layers": "{low} to {high} °C: you can take the jacket off in between.",
           "levels": {1: "Lounge", 2: "Casual", 3: "Smart casual", 4: "Business", 5: "Formal"},
           "empty": "No matching outfit — the wardrobe is missing items for today."},
}


def tip_text(tip: dict, texts: dict) -> str:
    args = dict(tip["args"])
    if "pieces" in args:
        *first, last = [texts["pieces"][kind] for kind in args["pieces"]]
        args["pieces"] = f"{', '.join(first)} {texts['and']} {last}" if first else last
    return texts[tip["key"]].format(**args)


def morning_notification(suggestions: dict, weather: dict, lang: str,
                         public_url: str | None) -> Notification:
    """Title with the dress code, weather line, the first outfit and its practical hint,
    else the day's, or its rationale when there is none.

    Placeholder weather is not stated: neither its numbers nor the rationale, which
    may refer to them.
    """
    texts = TEXTS.get(lang, TEXTS["en"])
    level = texts["levels"][suggestions["chosen_formality"]]
    wet = weather["precip_probability"] >= 40 or weather["precipitation"] >= 1.0
    sky = "snow" if (weather.get("snowfall") or 0) >= SNOW_FROM else "rain" if wet else "dry"
    known = weather.get("source") != MOCK_WEATHER["source"]
    lines = [f"{weather['temp_min']:.0f}–{weather['temp_max']:.0f} °C, "
             f"{texts[sky]}" if known else texts["no_weather"]]
    worn = None
    if suggestions["outfits"]:
        first = suggestions["outfits"][0]["items"]
        if "person_id" in suggestions and all("id" in item for item in first):
            worn = {"person_id": suggestions["person_id"], "date": suggestions["date"],
                    "garment_ids": [item["id"] for item in first]}
        outfit = suggestions["outfits"][0]
        lines.append(", ".join(item["subcategory"] or item["category"]
                               for item in outfit["items"]))
        tips = [*outfit.get("tips", []), *suggestions.get("tips", [])]
        if known and tips:
            lines.append(tip_text(tips[0], texts))
        elif known and outfit.get("rationale"):
            lines.append(outfit["rationale"])
    else:
        lines.append(texts["empty"])
    click = f"{public_url.rstrip('/')}/#today" if public_url else None
    return Notification(title=texts["title"].format(level=level), message="\n".join(lines),
                        click=click, tags=("shirt",), worn=worn, worn_label=texts["worn"])
