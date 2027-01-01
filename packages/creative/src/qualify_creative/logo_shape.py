"""How a brand's logo sits on a piece (m-25042555, SISVIS-003 «lo que debe llevar el generador»).

A logo taken from a profile picture is an opaque square: drawn as it is, it looks like a sticker
stuck on the design. The network shows it in a circle, so nothing outside that circle was ever
seen by anybody, and that is the cut. An uploaded square is cut the same way only when there is
nothing outside the circle but its flat background; any other opaque logo is left whole, and the
style must put it on its badge.

The pixels are numpy's; Pillow only decodes and encodes, as in `product_cutout`.
"""

from __future__ import annotations

import io
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageOps

from qualify_creative.brand_system.proposals import LOGO_CIRCLE, LOGO_OPAQUE, LOGO_TRANSPARENT

#: The logo is drawn at some 280 px: this keeps it sharp and small.
LOGO_MAX_SIDE = 1024
#: The largest bitmap decoded (as `logo_palette.MAX_DECODE_PIXELS`).
MAX_PIXELS = 36_000_000
#: How far from square a picture may be and still be a profile picture.
_SQUARE = 0.03
#: How much a channel may move in a flat background (JPEG noise).
_FLAT = 14
#: A transparent logo has at least this share of see-through pixels.
_SEE_THROUGH = 0.02
#: Mean tone from which a transparent logo would vanish over white, and what goes behind it.
_LIGHT = 200
_DARK = 48


class ImageUnreadable(ValueError):
    """Not an image Pillow can read, or too large."""


@dataclass(frozen=True)
class PreparedLogo:
    """The logo as the pieces draw it."""

    data: bytes
    content_type: str
    #: `transparent`, `circle` or `opaque` (`brand_system.proposals`)
    shape: str


def decode_image(data: bytes, side: int) -> Image.Image:
    """The image upright, RGBA, at most `side` px a side."""
    try:
        with Image.open(io.BytesIO(data)) as image:
            image.draft("RGB", (side, side))  # a JPEG is read already reduced, never under `side`
            if image.width * image.height > MAX_PIXELS:
                raise ImageUnreadable(f"{image.width}x{image.height}")
            # in place, and converted only when it must be: no spare copy of the bitmap
            image.load()
            ImageOps.exif_transpose(image, in_place=True)
            if image.mode != "RGBA":
                image = image.convert("RGBA")
    except ImageUnreadable:
        raise
    except Exception as exc:  # noqa: BLE001 — anything Pillow cannot read (an SVG, a cut file)
        raise ImageUnreadable(type(exc).__name__) from exc
    image.thumbnail((side, side), Image.Resampling.LANCZOS)
    return image


def _png(rgba: np.ndarray) -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(buffer, format="PNG")
    return buffer.getvalue()


def _circle(side: int) -> np.ndarray:
    """The opacity of the inscribed circle, 0–1, one pixel of soft edge."""
    axis = np.arange(side) - (side - 1) / 2
    distance = np.hypot(axis[:, None], axis[None, :])
    return np.clip(side / 2 - distance, 0.0, 1.0)


def _nothing_outside(rgb: np.ndarray, inside: np.ndarray) -> bool:
    outside = rgb[inside < 0.5].astype(np.int16)
    corner = np.median(outside, axis=0)
    return bool((np.abs(outside - corner).max(axis=1) <= _FLAT).mean() >= 0.995)


def prepare_logo(data: bytes, *, from_profile: bool) -> PreparedLogo:
    """The logo ready for a piece. Raises `ImageUnreadable`."""
    image = decode_image(data, LOGO_MAX_SIDE)
    rgba = np.asarray(image, dtype=np.uint8)
    if float((rgba[..., 3] < 128).mean()) >= _SEE_THROUGH:
        return PreparedLogo(_png(rgba), "image/png", LOGO_TRANSPARENT)
    height, width = rgba.shape[:2]
    side = min(width, height)
    if abs(width - height) <= _SQUARE * side:
        top, left = (height - side) // 2, (width - side) // 2
        square = rgba[top : top + side, left : left + side].copy()
        inside = _circle(side)
        if from_profile or _nothing_outside(square[..., :3], inside):
            square[..., 3] = (inside * 255).round().astype(np.uint8)
            return PreparedLogo(_png(square), "image/png", LOGO_CIRCLE)
    return PreparedLogo(_png(rgba), "image/png", LOGO_OPAQUE)


def image_type(data: bytes) -> str | None:
    """The content type of an image the render reads as it is; None for any other."""
    try:
        with Image.open(io.BytesIO(data)) as image:
            return {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}.get(
                image.format or ""
            )
    except Exception:  # noqa: BLE001 — anything Pillow cannot read
        return None


def image_size(data: bytes) -> tuple[int, int]:
    """Width and height, upright. Raises `ImageUnreadable`."""
    try:
        with Image.open(io.BytesIO(data)) as image:
            turned = image.getexif().get(0x0112, 1) in (5, 6, 7, 8)
            return (image.height, image.width) if turned else image.size
    except Exception as exc:  # noqa: BLE001 — anything Pillow cannot read
        raise ImageUnreadable(type(exc).__name__) from exc


def small_jpeg(data: bytes, side: int) -> bytes:
    """An image to look at (the model, a preview): upright, at most `side` px a side,
    over white — or over dark grey when what is drawn is itself light (a white logo). Raises
    `ImageUnreadable`."""
    image = decode_image(data, side)
    rgba = np.asarray(image, dtype=np.float32)
    alpha = rgba[..., 3:] / 255
    drawn = rgba[..., :3][rgba[..., 3] >= 128]
    ground = _DARK if alpha.min() < 0.5 and drawn.size and drawn.mean() > _LIGHT else 255
    rgb = (rgba[..., :3] * alpha + ground * (1 - alpha)).round().astype(np.uint8)
    buffer = io.BytesIO()
    Image.fromarray(rgb, "RGB").save(buffer, format="JPEG", quality=88)
    return buffer.getvalue()
