"""Image processing for uploaded garment photos."""

import io
import logging
import re
import secrets
from pathlib import Path

from PIL import Image, ImageCms, ImageOps

try:
    import pillow_heif

    pillow_heif.register_heif_opener()
    HEIF_AVAILABLE = True
except ImportError:  # pragma: no cover
    HEIF_AVAILABLE = False

log = logging.getLogger(__name__)

FULL_EDGE = 1600
THUMB_EDGE = 400
SRGB = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))


def to_srgb(image: Image.Image) -> Image.Image:
    """The image in sRGB (or grey), ready to be stored without a colour profile.

    iPhone photos are in Display P3: without the conversion the same numbers read
    as sRGB look duller than the garment.
    """
    icc = image.info.get("icc_profile")
    if image.mode not in ("RGB", "L", "CMYK"):
        image = image.convert("RGB")
    if icc:
        try:
            profile = ImageCms.ImageCmsProfile(io.BytesIO(icc))
            return ImageCms.profileToProfile(image, profile, SRGB, outputMode="RGB")
        except (ImageCms.PyCMSError, OSError, ValueError) as exc:
            log.warning("colour profile ignored: %s", exc)
    return image if image.mode in ("RGB", "L") else image.convert("RGB")


def process_upload(raw: bytes, photo_dir: Path) -> tuple[str, str]:
    """Normalise an uploaded image and store the full image and a thumbnail.

    Returns the file names (not paths).
    """
    image = Image.open(io.BytesIO(raw))

    # iPhone photos carry an EXIF orientation instead of rotated pixels. Without
    # exif_transpose they end up sideways. The EXIF data is dropped afterwards,
    # which also removes the GPS coordinates.
    image = ImageOps.exif_transpose(image)

    return save_pair(to_srgb(image), photo_dir)


def save_pair(image: Image.Image, photo_dir: Path) -> tuple[str, str]:
    """Store full image and thumbnail under new names (new names bust caches)."""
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


def transform(full_path: Path, photo_dir: Path, rotate: int = 0,
              crop: tuple[float, float, float, float] | None = None) -> tuple[str, str]:
    """Rotate (clockwise degrees) and/or crop (x, y, w, h as fractions) a stored photo.

    Works on the stored full image; returns the new file names.
    """
    image = Image.open(full_path).convert("RGB")
    if rotate:
        image = image.rotate(-rotate, expand=True)
    if crop:
        x, y, w, h = crop
        width, height = image.size
        box = (round(x * width), round(y * height),
               round((x + w) * width), round((y + h) * height))
        if box[2] - box[0] < 16 or box[3] - box[1] < 16:
            raise ValueError("crop area too small")
        image = image.crop(box)
    return save_pair(image, photo_dir)


# The colours of the wardrobe's colour filter (COLOR_SWATCHES in static/js/settings.js).
SWATCH_HEX = {
    "white": "#f4f3ef", "light_gray": "#cfcdc8", "gray": "#85837e", "black": "#1e1d1c",
    "navy": "#22304a", "blue": "#46709f", "teal": "#3b7c78", "green": "#56784f",
    "yellow": "#d9bd55", "orange": "#cf8a4a", "red": "#a9443a", "pink": "#dc9ab8",
    "violet": "#77619a", "brown": "#73553c",
}

# Drawings for garments without a photo; basics (app/basics.py) are filled with their colour.
DRAWINGS = {
    None: "M150 110 L200 135 L250 110 L310 150 L285 195 L260 182 L260 300 L140 300 L140 182"
          " L115 195 L90 150 Z",
    "tights": "M150 90 L250 90 L262 290 L300 312 L292 330 L230 318 L204 170 L196 170 L170 318"
              " L108 330 L100 312 L138 290 Z",
    "scarf": "M130 100 Q200 150 270 100 L285 140 Q250 170 225 172 L240 320 L190 320 L180 172"
             " Q145 165 115 140 Z",
    "hat": "M110 250 Q110 120 200 120 Q290 120 290 250 L305 250 L305 300 L95 300 L95 250 Z"
           " M200 120 m-22 -14 a22 22 0 1 1 44 0 a22 22 0 1 1 -44 0",
    "gloves": "M140 320 L140 230 L100 190 Q92 168 116 168 L150 196 L150 110 Q162 92 174 110"
              " L180 100 Q192 82 204 100 L210 104 Q222 88 234 108 L238 124 Q250 112 258 130"
              " L258 240 L240 320 Z",
}


def placeholder(kind: str | None, color: str | None = None) -> str:
    fill = color if kind and re.fullmatch(r"#[0-9a-fA-F]{3,6}", color or "") else "none"
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 400">'
            '<rect width="400" height="400" fill="#ece7e1"/>'
            f'<path d="{DRAWINGS[kind]}" fill="{fill}" stroke="#b8aca0" stroke-width="10"'
            ' stroke-linejoin="round"/></svg>')


def dominant_colors(path: Path, count: int = 2) -> list[dict]:
    """The most prominent colours of an image, for the fake extractor."""
    image = Image.open(path).convert("RGB")
    image.thumbnail((80, 80))
    quantized = image.quantize(colors=8, method=Image.MEDIANCUT)
    palette = quantized.getpalette() or []
    counts = sorted(quantized.getcolors() or [], key=lambda c: -c[0])

    results = []
    for _, index in counts[: count + 2]:
        r, g, b = palette[index * 3 : index * 3 + 3]
        # Near-white and near-black are usually background or shadow; skip them
        # only while alternatives are left.
        brightness = (r + g + b) / 3
        if (brightness > 243 or brightness < 12) and len(counts) > count:
            continue
        key = _color_name(r, g, b)
        # Quantisation often yields several palette slots of the same colour;
        # "blue" twice is not a secondary colour.
        if any(entry["name"] == key for entry in results):
            continue
        results.append({"hex": f"#{r:02x}{g:02x}{b:02x}", "name": key})
        if len(results) == count:
            break
    return results or [{"hex": "#808080", "name": "gray"}]


def color_key(hex_value: str) -> str:
    """Language-neutral colour key of a hex colour (#rgb or #rrggbb)."""
    value = (hex_value or "#808080").lstrip("#")
    if len(value) == 3:
        value = "".join(char * 2 for char in value)
    try:
        r, g, b = (int(value[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return "gray"
    return _color_name(r, g, b)


def _color_name(r: int, g: int, b: int) -> str:
    """Language-neutral colour key; the display translates it (i18n.js)."""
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
            # Dark orange is brown and dark blue is navy: both are colour words
            # of their own, not shades.
            if key == "orange" and value < 0.6:
                return "brown"
            if key == "blue" and value < 0.35:
                return "navy"
            return key
    return "multi"
