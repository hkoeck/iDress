"""Bildaufbereitung für hochgeladene Kleidungsfotos."""

import io
import secrets
from pathlib import Path

from PIL import Image, ImageOps

try:
    import pillow_heif

    pillow_heif.register_heif_opener()
    HEIF_AVAILABLE = True
except ImportError:  # pragma: no cover
    HEIF_AVAILABLE = False

FULL_EDGE = 1600
THUMB_EDGE = 400


def process_upload(raw: bytes, photo_dir: Path) -> tuple[str, str]:
    """Normalisiert ein Upload-Bild und legt Vollbild + Thumbnail ab.

    Gibt die Dateinamen (nicht Pfade) zurück.
    """
    image = Image.open(io.BytesIO(raw))

    # iPhone-Fotos kommen mit EXIF-Orientierung statt gedrehter Pixel. Ohne
    # exif_transpose landen sie quer — und das EXIF wird danach verworfen,
    # was gleichzeitig die GPS-Koordinaten entfernt.
    image = ImageOps.exif_transpose(image)

    if image.mode not in ("RGB", "L"):
        image = image.convert("RGB")

    token = secrets.token_hex(8)
    full_name = f"{token}.jpg"
    thumb_name = f"{token}_thumb.jpg"

    full = image.copy()
    full.thumbnail((FULL_EDGE, FULL_EDGE), Image.LANCZOS)
    full.save(photo_dir / full_name, "JPEG", quality=88, optimize=True)

    thumb = image.copy()
    thumb.thumbnail((THUMB_EDGE, THUMB_EDGE), Image.LANCZOS)
    thumb.save(photo_dir / thumb_name, "JPEG", quality=82, optimize=True)

    return full_name, thumb_name


def dominant_colors(path: Path, count: int = 2) -> list[dict]:
    """Die kräftigsten Farben eines Bildes, für den Fake-Extractor."""
    image = Image.open(path).convert("RGB")
    image.thumbnail((80, 80))
    quantized = image.quantize(colors=8, method=Image.MEDIANCUT)
    palette = quantized.getpalette() or []
    counts = sorted(quantized.getcolors() or [], key=lambda c: -c[0])

    results = []
    for _, index in counts[: count + 2]:
        r, g, b = palette[index * 3 : index * 3 + 3]
        # Nahezu-Weiß und Nahezu-Schwarz sind meist Hintergrund oder Schatten;
        # nur überspringen solange noch Alternativen übrig sind.
        brightness = (r + g + b) / 3
        if (brightness > 243 or brightness < 12) and len(counts) > count:
            continue
        key = _color_name(r, g, b)
        # Die Quantisierung liefert oft mehrere Palettenplätze derselben Farbe —
        # zweimal „Blau" ist keine Zweitfarbe.
        if any(entry["name"] == key for entry in results):
            continue
        results.append({"hex": f"#{r:02x}{g:02x}{b:02x}", "name": key})
        if len(results) == count:
            break
    return results or [{"hex": "#808080", "name": "gray"}]


def _color_name(r: int, g: int, b: int) -> str:
    """Sprachneutraler Farbschlüssel — die Anzeige übersetzt ihn (i18n.js)."""
    mx, mn = max(r, g, b), min(r, g, b)
    value = mx / 255
    saturation = 0 if mx == 0 else (mx - mn) / mx

    if saturation < 0.15:
        if value > 0.85:
            return "white"
        if value > 0.55:
            return "light_gray"
        if value > 0.25:
            return "gray"
        return "black"

    if mx == r:
        hue = 60 * (((g - b) / (mx - mn)) % 6)
    elif mx == g:
        hue = 60 * (((b - r) / (mx - mn)) + 2)
    else:
        hue = 60 * (((r - g) / (mx - mn)) + 4)

    for upper, key in (
        (15, "red"), (40, "orange"), (70, "yellow"), (160, "green"),
        (200, "teal"), (255, "blue"), (290, "violet"), (340, "pink"), (360, "red"),
    ):
        if hue < upper:
            # Dunkles Orange ist Braun, dunkles Blau ist Marine — beides sind
            # eigene Farbwörter, keine Helligkeitsstufen.
            if key == "orange" and value < 0.6:
                return "brown"
            if key == "blue" and value < 0.35:
                return "navy"
            return key
    return "multi"
