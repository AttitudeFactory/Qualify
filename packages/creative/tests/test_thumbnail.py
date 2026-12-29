"""The grid thumbnail (ADR 28e amendment): pure render, offline."""

from __future__ import annotations

import io

import pytest
from PIL import Image

from qualify_creative.photo import thumbnail
from qualify_creative.photo.normalize import PhotoDimensionsExceeded


def _bytes(image: Image.Image, fmt: str, **options: object) -> bytes:
    out = io.BytesIO()
    image.save(out, format=fmt, **options)
    return out.getvalue()


def _render(data: bytes) -> Image.Image:
    image = Image.open(io.BytesIO(thumbnail.render_thumbnail(data)))
    image.load()
    return image


def test_the_long_side_is_480_in_webp() -> None:
    small = _render(_bytes(Image.new("RGB", (1600, 800), "red"), "JPEG"))
    assert small.format == "WEBP" and small.size == (480, 240)


def test_a_small_picture_is_never_upscaled() -> None:
    assert _render(_bytes(Image.new("RGB", (100, 60)), "PNG")).size == (100, 60)


def test_exif_orientation_is_baked_in_and_metadata_dropped() -> None:
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90°
    exif[0x010F] = "Camera maker"
    small = _render(_bytes(Image.new("RGB", (800, 400)), "JPEG", exif=exif))
    assert small.size == (240, 480)
    assert not small.getexif() and "icc_profile" not in small.info


def test_transparency_is_kept() -> None:
    source = Image.new("RGBA", (600, 600), (0, 0, 0, 0))
    source.paste((255, 0, 0, 255), (0, 0, 300, 600))
    small = _render(_bytes(source, "PNG"))
    assert small.mode == "RGBA"
    assert small.getpixel((10, 10))[3] == 255 and small.getpixel((470, 10))[3] == 0


@pytest.mark.parametrize(("fmt", "cap"), [("JPEG", "MAX_JPEG_PIXELS"), ("PNG", "MAX_OTHER_PIXELS")])
def test_over_the_pixel_limit_is_refused(
    monkeypatch: pytest.MonkeyPatch, fmt: str, cap: str
) -> None:
    monkeypatch.setattr(thumbnail, cap, 100)
    with pytest.raises(PhotoDimensionsExceeded):
        thumbnail.render_thumbnail(_bytes(Image.new("RGB", (20, 20)), fmt))
