"""The small picture a grid shows: a WebP of at most `MAX_SIDE` px on its long side. Pure."""

from __future__ import annotations

import io

from PIL import Image

from qualify_creative.photo.normalize import load_normalized

MAX_SIDE = 480
QUALITY = 80
#: Decode limits: a JPEG is drafted down before its pixels are allocated, others are not.
MAX_JPEG_PIXELS = 25_000_000
MAX_OTHER_PIXELS = 8_000_000
CONTENT_TYPE = "image/webp"


def render_thumbnail(data: bytes) -> bytes:
    """Upright sRGB WebP, never upscaled, transparency kept, no metadata. Raises for what
    is not a picture or is over the pixel limits."""
    image = load_normalized(
        data,
        max_pixels=MAX_JPEG_PIXELS,
        max_non_jpeg_pixels=MAX_OTHER_PIXELS,
        decode_width=MAX_SIDE,
        keep_alpha=True,
    )
    image.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
    image.info.clear()
    buffer = io.BytesIO()
    image.save(buffer, format="WEBP", quality=QUALITY)
    return buffer.getvalue()
