"""Attributextraktion aus einem Kleidungsfoto.

Zwei Provider hinter einem gemeinsamen Protokoll:

* ``fake``   — ohne API-Key, leitet plausible Werte aus dem Bild ab. Farben sind
               echt (aus den Bildpixeln), die übrigen Felder deterministisch
               aus dem Dateinamen gewürfelt. Gedacht für UI-Arbeit und Tests.
* ``gemini`` — echter Aufruf, strukturierte Ausgabe über ``response_schema``.

Umschalten über ``IDRESS_EXTRACTOR=fake|gemini``.
"""

import base64
import hashlib
import os
from pathlib import Path

import httpx

from .images import dominant_colors

CATEGORIES = ["top", "bottom", "outer", "shoes", "accessory", "onepiece"]

# Kanonische Keys, keine Anzeigetexte: das Frontend übersetzt sie (i18n.js).
# Gemini liefert stattdessen Freitext in der angefragten Sprache — die Anzeige
# fällt dann auf den Rohwert zurück.
SUBCATEGORIES = {
    "top": ["tshirt", "oxford_shirt", "polo", "sweater", "cardigan", "hoodie"],
    "bottom": ["chinos", "jeans", "suit_trousers", "shorts", "corduroys"],
    "outer": ["blazer", "puffer_jacket", "rain_jacket", "coat", "fleece"],
    "shoes": ["sneakers", "chelsea_boots", "loafers", "running_shoes", "derby"],
    "accessory": ["scarf", "belt", "beanie", "pocket_square"],
    "onepiece": ["suit", "jumpsuit"],
}

WARMTH_POOLS = {
    "top": [1, 2, 3], "bottom": [2, 3], "outer": [3, 4, 5],
    "shoes": [2, 3], "accessory": [2, 4], "onepiece": [3],
}

FORMALITY_POOLS = {
    "top": [2, 2, 3, 4], "bottom": [2, 3, 4], "outer": [2, 3, 4],
    "shoes": [2, 3, 4], "accessory": [2, 3], "onepiece": [4, 5],
}

MATERIALS = [
    ["Baumwolle"], ["Baumwolle", "Elastan"], ["Wolle"], ["Leinen"],
    ["Polyester"], ["Wolle", "Kaschmir"], ["Leder"],
]

PATTERNS = ["solid", "solid", "solid", "striped", "checked", "printed"]

# JSON-Schema für den Gemini-Aufruf. Doppelt gepflegt zum SQLite-Schema — im
# Produktivcode kommt das laut Plan aus einem Pydantic-Modell.
RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "category": {"type": "string", "enum": CATEGORIES},
        "subcategory": {"type": "string"},
        "colors": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"name": {"type": "string"}, "hex": {"type": "string"}},
                "required": ["name", "hex"],
            },
        },
        "pattern": {"type": "string", "enum": ["solid", "striped", "checked", "printed"]},
        "materials": {"type": "array", "items": {"type": "string"}},
        "warmth": {"type": "integer"},
        "formality": {"type": "integer"},
        "water_resistant": {"type": "boolean"},
        "layerable": {"type": "boolean"},
        "season_tags": {
            "type": "array",
            "items": {"type": "string", "enum": ["spring", "summer", "autumn", "winter"]},
        },
    },
    "required": ["category", "subcategory", "colors", "pattern", "warmth", "formality"],
}

PROMPT = """Du analysierst ein Foto eines einzelnen Kleidungsstücks für eine Garderoben-App.

Ignoriere Hintergrund, Kleiderbügel, Beleuchtung und Falten — beschreibe nur das Kleidungsstück selbst.

Felder:
- warmth: 1 = für Hitze geeignet, 5 = für strengen Frost
- formality: 1 = Lounge/Hausanzug, 2 = Casual, 3 = Smart Casual, 4 = Business, 5 = Festlich
- layerable: kann unter oder über anderen Teilen getragen werden
- season_tags: nur Jahreszeiten, in denen das Teil typischerweise getragen wird
- colors: höchstens zwei, kräftigste zuerst, hex als #rrggbb

Antworte ausschließlich im vorgegebenen JSON-Schema."""

# subcategory und die Farbnamen sind Freitext und sollen in der Sprache der
# App-Oberfläche kommen; alle übrigen Felder sind Enums oder Zahlen.
LANG_SUFFIX = {
    "de": "\n\nFormuliere subcategory und die Farbnamen auf Deutsch.",
    "en": "\n\nWrite subcategory and the colour names in English.",
}


class FakeExtractor:
    """Plausible Attribute ohne API-Key."""

    name = "fake"

    def extract(self, photo_path: Path, _raw: bytes, lang: str = "de") -> dict:
        seed = int(hashlib.sha256(photo_path.name.encode()).hexdigest()[:8], 16)
        category = CATEGORIES[seed % len(CATEGORIES)]
        subcategory = SUBCATEGORIES[category][(seed >> 3) % len(SUBCATEGORIES[category])]

        warmth_pool = WARMTH_POOLS[category]
        warmth = warmth_pool[(seed >> 7) % len(warmth_pool)]

        formality_pool = FORMALITY_POOLS[category]

        return {
            "category": category,
            "subcategory": subcategory,
            "colors": dominant_colors(photo_path),
            "pattern": PATTERNS[(seed >> 11) % len(PATTERNS)],
            "materials": MATERIALS[(seed >> 13) % len(MATERIALS)],
            "warmth": warmth,
            "formality": formality_pool[(seed >> 17) % len(formality_pool)],
            "water_resistant": category == "outer" and bool((seed >> 19) & 1),
            "layerable": category in ("top", "outer"),
            "season_tags": [["spring", "autumn"], ["summer"], ["winter"], ["spring", "summer", "autumn"]][
                (seed >> 23) % 4
            ],
            "_provider": "fake",
        }


class GeminiExtractor:
    name = "gemini"

    def __init__(self, api_key: str, model: str):
        self.api_key = api_key
        self.model = model

    def extract(self, _photo_path: Path, raw: bytes, lang: str = "de") -> dict:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model}:generateContent"
        )
        body = {
            "contents": [
                {
                    "parts": [
                        {"text": PROMPT + LANG_SUFFIX[lang]},
                        {
                            "inline_data": {
                                "mime_type": "image/jpeg",
                                "data": base64.b64encode(raw).decode(),
                            }
                        },
                    ]
                }
            ],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseSchema": RESPONSE_SCHEMA,
            },
        }
        response = httpx.post(
            url, json=body, headers={"x-goog-api-key": self.api_key}, timeout=60
        )
        response.raise_for_status()
        payload = response.json()
        text = payload["candidates"][0]["content"]["parts"][0]["text"]

        import json

        result = json.loads(text)
        result["_provider"] = f"gemini:{self.model}"
        return result


def get_extractor():
    choice = os.environ.get("IDRESS_EXTRACTOR", "fake").lower()
    if choice == "gemini":
        key = os.environ.get("GEMINI_API_KEY")
        if not key:
            raise RuntimeError("IDRESS_EXTRACTOR=gemini, aber GEMINI_API_KEY fehlt")
        # Model-ID bewusst über ENV: die hier hinterlegte Vorgabe ist nicht
        # verifiziert und muss gegen die aktuelle Google-Doku geprüft werden.
        return GeminiExtractor(key, os.environ.get("GEMINI_MODEL", "gemini-2.5-flash"))
    return FakeExtractor()
