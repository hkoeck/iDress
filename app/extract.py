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
import json
from pathlib import Path

import httpx

from .config import get_settings
from .images import dominant_colors
from .models import Category, GarmentAttributes, gemini_schema

CATEGORIES = [category.value for category in Category]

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

PROMPT = """You analyse a photo for a wardrobe app. Describe the ONE main garment in it.

What to ignore:
- people, faces, mannequins, hangers, packaging, price tags, labels, background,
  lighting and creases. If someone wears the garment, describe only the garment
  that is the clear subject of the photo.
- A pair of shoes is one garment.

category:
- top: t-shirts, shirts, polos, sweaters, sweatshirts, hoodies, cardigans
- bottom: trousers, jeans, chinos, shorts, skirts
- outer: worn over other layers: jackets, blazers, coats, rain jackets, down
  jackets, gilets and vests
- shoes: all footwear
- accessory: scarves, hats, beanies, belts, gloves, ties, bags
- onepiece: dresses, jumpsuits, and suits shown as a set

subcategory: the specific garment type in a few words, e.g. "oxford shirt",
"chinos", "down jacket", "chelsea boots".

warmth (1..5), how warm it keeps you; anchors:
1 shorts, linen shirt, sandals · 2 t-shirt, light shirt, sneakers, chinos ·
3 sweater, jeans, hoodie, light jacket, leather shoes · 4 wool coat, heavy knit,
boots, fleece · 5 down parka, thick wool scarf, winter beanie.
Items without a thermal effect (belts, ties) get 2.

formality (1..5); anchors:
1 lounge: sweatpants, gym wear, flip-flops · 2 casual: t-shirts, jeans,
hoodies, sneakers, down jackets, beanies · 3 smart casual: chinos, polos,
oxford shirts, knit sweaters, loafers, chelsea boots · 4 business: dress
shirts, suit trousers, blazers, overcoats, leather dress shoes · 5 formal:
tuxedo, evening dress, patent shoes.

pattern: solid (also heathered or mottled single-colour fabric), striped,
checked (also plaid and tartan), printed (logos, graphics or prints that
cover a notable part of the garment).

colors: one or two, most prominent first; hex sampled from the garment
itself, never from the background.

water_resistant: only for clearly waterproof items (rain jackets, Gore-Tex,
rubber boots). layerable: can be worn under or over other items.
season_tags: the seasons in which the item is typically worn.

Answer only in the given JSON schema."""

# subcategory, colour names and materials are free text and should come in the
# UI language; all other fields are enums or numbers.
LANG_SUFFIX = {
    "de": (
        "\n\nWrite subcategory, the colour names and materials in German, each "
        "capitalised like a noun (e.g. \"Dunkelblau\", \"Baumwolle\", \"Chelsea-Boots\")."
    ),
    "en": "\n\nWrite subcategory, the colour names and materials in English.",
}

API_BASE = "https://generativelanguage.googleapis.com/v1beta"


class ExtractionError(RuntimeError):
    """The model answered, but not with usable content."""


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

    def __init__(self, api_key: str, model: str, client: httpx.Client | None = None):
        self.api_key = api_key
        self.model = model
        self.client = client or httpx.Client(timeout=60)

    def request_body(self, raw: bytes, lang: str) -> dict:
        return {
            "contents": [{
                "role": "user",
                "parts": [
                    {"text": PROMPT + LANG_SUFFIX.get(lang, LANG_SUFFIX["en"])},
                    {"inline_data": {"mime_type": "image/jpeg",
                                     "data": base64.b64encode(raw).decode()}},
                ],
            }],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseSchema": gemini_schema(GarmentAttributes, all_required=True),
                "temperature": 0.2,
            },
        }

    def extract(self, _photo_path: Path, raw: bytes, lang: str = "de") -> dict:
        response = self.client.post(
            f"{API_BASE}/models/{self.model}:generateContent",
            json=self.request_body(raw, lang),
            headers={"x-goog-api-key": self.api_key},
        )
        response.raise_for_status()
        result = json.loads(response_text(response.json()))
        result["_provider"] = f"gemini:{self.model}"
        return result


def response_text(payload: dict) -> str:
    """The answer text of a generateContent response, without thought parts."""
    candidates = payload.get("candidates") or []
    if not candidates:
        reason = payload.get("promptFeedback", {}).get("blockReason", "no candidates")
        raise ExtractionError(f"Gemini returned no answer ({reason})")
    candidate = candidates[0]
    parts = candidate.get("content", {}).get("parts", [])
    text = "".join(part["text"] for part in parts if "text" in part and not part.get("thought"))
    if not text:
        raise ExtractionError(
            f"Gemini returned no text (finishReason {candidate.get('finishReason')})"
        )
    return text


def get_extractor():
    settings = get_settings()
    if settings.extractor == "gemini":
        key = settings.gemini_api_key
        if not key:
            raise RuntimeError("IDRESS_EXTRACTOR=gemini but GEMINI_API_KEY is not set")
        return GeminiExtractor(key, settings.gemini_model)
    return FakeExtractor()
