"""The small picture a grid shows: a WebP of `SHORT_SIDE` px on its short side, at most
`LONG_SIDE` on the long one. Pure."""

from __future__ import annotations

import io

from PIL import Image

from qualify_creative.photo.normalize import load_normalized

#: Grid cards crop to fill (`object-fit: cover`), so the short side decides how sharp one looks.
SHORT_SIDE = 640
#: Bounds a panorama, whose short side then ends up under `SHORT_SIDE`.
LONG_SIDE = 1280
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
        decode_width=SHORT_SIDE,  # the draft decode keeps the short side at least this
        keep_alpha=True,
    )
    scale = min(1.0, SHORT_SIDE / min(image.size), LONG_SIDE / max(image.size))
    if scale < 1.0:
        size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
        image = image.resize(size, Image.LANCZOS, reducing_gap=2.0)
    image.info.clear()
    buffer = io.BytesIO()
    image.save(buffer, format="WEBP", quality=QUALITY)
    return buffer.getvalue()
