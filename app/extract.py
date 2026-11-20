"""Attribute extraction from a garment photo.

Two providers behind a common protocol:

* ``fake``   — no API key; derives plausible values from the image. Colours are
               real (from the pixels), the other fields are deterministically
               rolled from the file name. Meant for UI work and tests.
* ``gemini`` — real call, structured output via ``responseSchema``.

Switch with ``IDRESS_EXTRACTOR=fake|gemini``.
"""

import base64
import hashlib
from pathlib import Path

import httpx

from .config import get_settings
from .images import dominant_colors

CATEGORIES = ["top", "bottom", "outer", "shoes", "accessory", "onepiece"]

# Canonical keys, not display texts: the frontend translates them (i18n.js).
# Gemini returns free text in the requested language instead; the display then
# falls back to the raw value.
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
    ["cotton"], ["cotton", "elastane"], ["wool"], ["linen"],
    ["polyester"], ["wool", "cashmere"], ["leather"],
]

SEASON_SETS = [["spring", "autumn"], ["summer"], ["winter"], ["spring", "summer", "autumn"]]

PATTERNS = ["solid", "solid", "solid", "striped", "checked", "printed"]

# JSON schema for the Gemini call. Maintained twice (here and in SQLite) until
# it is generated from a Pydantic model (roadmap step 1.4).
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

PROMPT = """You analyse a photo of a single garment for a wardrobe app.

Ignore background, hangers, lighting and creases;
describe only the garment itself.

Fields:
- warmth: 1 = suitable for heat, 5 = for hard frost
- formality: 1 = lounge/loungewear, 2 = casual, 3 = smart casual, 4 = business, 5 = formal
- layerable: can be worn under or over other items
- season_tags: only the seasons in which the item is typically worn
- colors: at most two, most prominent first, hex as #rrggbb

Answer only in the given JSON schema."""

# subcategory and the colour names are free text and should come in the UI
# language; all other fields are enums or numbers.
LANG_SUFFIX = {
    "de": "\n\nWrite subcategory and the colour names in German.",
    "en": "\n\nWrite subcategory and the colour names in English.",
}


class FakeExtractor:
    """Plausible attributes without an API key."""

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
            "season_tags": SEASON_SETS[(seed >> 23) % len(SEASON_SETS)],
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
    settings = get_settings()
    if settings.extractor == "gemini":
        key = settings.gemini_api_key
        if not key:
            raise RuntimeError("IDRESS_EXTRACTOR=gemini but GEMINI_API_KEY is not set")
        return GeminiExtractor(key, settings.gemini_model)
    return FakeExtractor()
