"""Colour profiles of uploaded photos."""

import io

import pytest
from PIL import Image, ImageCms

from app.images import process_upload

RED = (200, 40, 40)
# Display P3 as a matrix/TRC profile, D50-adapted like the one iPhones embed.
P3_PRIMARIES = ((0.51512, 0.24120, -0.00105), (0.29198, 0.69225, 0.04189),
                (0.15710, 0.06657, 0.78407))


def p3_profile() -> bytes:
    """A minimal Display P3 profile (ICC v2, gamma 2.2), so that no binary is in the repo."""
    def s15(value):
        return round(value * 65536).to_bytes(4, "big", signed=True)

    def xyz(values):
        return b"XYZ " + bytes(4) + b"".join(s15(v) for v in values)

    text = b"P3 test"
    desc = (b"desc" + bytes(4) + (len(text) + 1).to_bytes(4, "big") + text + b"\0"
            + bytes(4 + 4 + 2 + 1 + 67))
    curve = b"curv" + bytes(4) + (1).to_bytes(4, "big") + round(2.2 * 256).to_bytes(2, "big")
    tags = {b"desc": desc, b"cprt": b"text" + bytes(4) + b"none\0",
            b"wtpt": xyz((0.9642, 1.0, 0.8249)),
            b"rTRC": curve, b"gTRC": curve, b"bTRC": curve}
    tags |= {name: xyz(v) for name, v in zip((b"rXYZ", b"gXYZ", b"bXYZ"), P3_PRIMARIES,
                                             strict=True)}
    offset = 128 + 4 + 12 * len(tags)
    table, body = len(tags).to_bytes(4, "big"), b""
    for name, data in tags.items():
        table += name + (offset + len(body)).to_bytes(4, "big") + len(data).to_bytes(4, "big")
        body += data + bytes(-len(data) % 4)
    header = ((128 + len(table) + len(body)).to_bytes(4, "big") + bytes(4)
              + bytes((2, 0x40, 0, 0)) + b"mntrRGB XYZ " + bytes(12) + b"acsp" + bytes(28)
              + s15(0.9642) + s15(1.0) + s15(0.8249))
    return header.ljust(128, b"\0") + table + body


def encode(image, fmt, **options) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, fmt, quality=95, **options)
    return buffer.getvalue()


def stored(raw, folder):
    return [Image.open(folder / name) for name in process_upload(raw, folder)]


def close(pixel, wanted, tolerance=3):
    return all(abs(a - b) <= tolerance for a, b in zip(pixel, wanted, strict=True))


@pytest.mark.parametrize("fmt", ["JPEG", "HEIF"])
def test_a_wide_gamut_photo_keeps_its_colours(fmt, tmp_path):
    icc = p3_profile()
    p3 = ImageCms.ImageCmsProfile(io.BytesIO(icc))
    photo = ImageCms.profileToProfile(Image.new("RGB", (640, 480), RED),
                                      ImageCms.createProfile("sRGB"), p3)
    assert not close(photo.getpixel((9, 9)), RED, 10)  # the test would prove nothing otherwise
    for image in stored(encode(photo, fmt, icc_profile=icc), tmp_path):
        assert close(image.getpixel((100, 100)), RED)
        assert not image.info.get("icc_profile")


@pytest.mark.parametrize("options", [{}, {"icc_profile": b"broken"}])
def test_colours_stay_without_a_usable_profile(options, tmp_path):
    for image in stored(encode(Image.new("RGB", (640, 480), RED), "JPEG", **options), tmp_path):
        assert close(image.getpixel((100, 100)), RED)


@pytest.mark.parametrize("mode", ["L", "CMYK"])
def test_other_modes_are_still_stored(mode, tmp_path):
    full, thumb = stored(encode(Image.new(mode, (640, 480)), "JPEG"), tmp_path)
    assert full.mode in ("RGB", "L") and thumb.size == (400, 300)
