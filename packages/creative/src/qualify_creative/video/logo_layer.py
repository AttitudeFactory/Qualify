"""A brand's logo over an assembled Clip (m-25454614): a transparent full-canvas PNG, laid by
the same single pass as the texts (`text_overlay.TimedLayer`).

The logo is drawn AS IT IS in the Brand Kit, so a preview that shows the same file is the same
picture: upright (EXIF), its margins kept, no circle cut, no background, an animation's first
frame.

`logo_box` is the whole arithmetic (the editor's preview repeats it), all in canvas pixels,
rounding halves up (`floor(v + 0.5)`, as JavaScript's `Math.round`):

1. `w = width * 1080`, `h = w * file_height / file_width`;
2. both shrink by one factor, at most 1, until the box fits the safe zone;
3. each side is rounded, 1 px at least;
4. the box is centred on `(x * 1080, y * 1920)`, rounded, and then moved just enough to be
   WHOLE inside the safe zone.

Pure: no pydantic; Pillow is imported when a logo is drawn.
"""

from __future__ import annotations

import io
import math
from dataclasses import dataclass

#: The version of this drawing: bumped with any change that moves a pixel. Provenance.
LOGO_LAYER_VERSION = "clip-logo-v1"
CANVAS = (1080, 1920)
#: `render.free_still.SAFE_ZONE["9:16"]`, copied: this package does not import the render
#: (`test_the_safe_zone_is_the_renders` pins that they agree).
SAFE_ZONE = (64, 270, 1016, 1536)
#: The largest file drawn (5000x5000): decoding it must fit the worker's memory.
LOGO_MAX_PIXELS = 25_000_000


@dataclass(frozen=True)
class DrawnLogo:
    #: RGBA PNG of the whole canvas, transparent outside the logo
    png: bytes
    #: left, top, width, height on the canvas, px
    box: tuple[int, int, int, int]
    #: the file's width and height, upright
    source_size: tuple[int, int]


def _px(value: float) -> int:
    return math.floor(value + 0.5)


def logo_box(size: tuple[int, int], x: float, y: float, width: float) -> tuple[int, int, int, int]:
    """Where a logo file of `size` (upright) goes: left, top, width, height (see the module)."""
    left_edge, top_edge, right_edge, bottom_edge = SAFE_ZONE
    zone_w, zone_h = right_edge - left_edge, bottom_edge - top_edge
    wide = width * CANVAS[0]
    tall = wide * size[1] / size[0]
    scale = min(1.0, zone_w / wide, zone_h / tall)
    w = max(1, min(zone_w, _px(wide * scale)))
    h = max(1, min(zone_h, _px(tall * scale)))
    left = max(left_edge, min(right_edge - w, _px(x * CANVAS[0] - w / 2)))
    top = max(top_edge, min(bottom_edge - h, _px(y * CANVAS[1] - h / 2)))
    return left, top, w, h


def draw_logo(data: bytes, x: float, y: float, width: float) -> DrawnLogo:
    """The logo file `data` drawn on the canvas. Raises `logo_shape.ImageUnreadable` for what
    Pillow cannot read (an SVG, a cut file), what is too large (`LOGO_MAX_PIXELS`, measured
    before decoding) and what has nothing to see. Running out of memory is `MemoryError`: the
    machine's failure, not the file's."""
    from PIL import Image  # noqa: PLC0415

    from qualify_creative.logo_shape import (  # noqa: PLC0415 — numpy and Pillow
        ImageUnreadable,
        decode_image,
        image_size,
    )

    try:
        source_size = image_size(data)
        if source_size[0] * source_size[1] > LOGO_MAX_PIXELS:
            raise ImageUnreadable(f"{source_size[0]}x{source_size[1]}")
        image = decode_image(data, CANVAS[1])  # never smaller than the largest box
    except ImageUnreadable as exc:
        if isinstance(exc.__cause__, MemoryError):
            raise exc.__cause__ from None
        raise
    if image.getchannel("A").getbbox() is None:
        raise ImageUnreadable("nothing visible")
    left, top, w, h = box = logo_box(source_size, x, y, width)
    canvas = Image.new("RGBA", CANVAS, (0, 0, 0, 0))
    # Pillow resizes RGBA premultiplied: no halo from the colour of see-through pixels
    canvas.paste(image.resize((w, h), Image.Resampling.LANCZOS), (left, top))
    out = io.BytesIO()
    canvas.save(out, format="PNG")
    return DrawnLogo(png=out.getvalue(), box=box, source_size=source_size)
