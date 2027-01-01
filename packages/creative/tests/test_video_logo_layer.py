"""m-25454614: where and how a Brand Kit logo is drawn over a Clip (`video.logo_layer`), and
the brief's `clip_logo`. Offline."""

from __future__ import annotations

import io
import math
from uuid import uuid4

import pytest
from PIL import Image, ImageDraw, ImageOps
from pydantic import ValidationError

from qualify_creative.logo_shape import ImageUnreadable, decode_image
from qualify_creative.schemas import (
    CLIP_LOGO_WIDTH_MAX,
    CLIP_LOGO_WIDTH_MIN,
    ClipLogo,
    MediaInputs,
)
from qualify_creative.video.logo_layer import (
    CANVAS,
    LOGO_MAX_PIXELS,
    SAFE_ZONE,
    draw_logo,
    logo_box,
)

SHAPES = {"wide": (800, 200), "tall": (100, 400), "square": (300, 300)}


def _file(img: Image.Image, fmt: str = "PNG", **save: object) -> bytes:
    out = io.BytesIO()
    img.save(out, format=fmt, **save)
    return out.getvalue()


def _inside(box: tuple[int, int, int, int]) -> bool:
    left, top, w, h = box
    x0, y0, x1, y1 = SAFE_ZONE
    return left >= x0 and top >= y0 and left + w <= x1 and top + h <= y1


def _layer(data: bytes, x: float = 0.5, y: float = 0.5, width: float = 0.3) -> Image.Image:
    return Image.open(io.BytesIO(draw_logo(data, x, y, width).png))


def test_the_safe_zone_is_the_renders() -> None:
    free_still = pytest.importorskip("qualify_creative.render.free_still")
    assert SAFE_ZONE == tuple(free_still.SAFE_ZONE["9:16"])


@pytest.mark.parametrize("shape", sorted(SHAPES))
@pytest.mark.parametrize("x", [0.0, 0.5, 1.0])
@pytest.mark.parametrize("y", [0.0, 0.5, 1.0])
@pytest.mark.parametrize("width", [CLIP_LOGO_WIDTH_MIN, CLIP_LOGO_WIDTH_MAX])
def test_the_box_is_always_whole_inside_the_safe_zone(
    shape: str, x: float, y: float, width: float
) -> None:
    w, h = SHAPES[shape]
    box = logo_box((w, h), x, y, width)
    assert _inside(box)
    # its proportion, to the pixel of whichever side rounds finer
    assert min(abs(box[3] - box[2] * h / w), abs(box[2] - box[3] * w / h)) <= 1


def test_a_logo_too_tall_shrinks_whole_and_a_small_one_keeps_its_width() -> None:
    assert logo_box((100, 400), 0.5, 0.5, 0.88)[3] == SAFE_ZONE[3] - SAFE_ZONE[1]
    assert logo_box((300, 300), 0.5, 0.5, 0.25) == (405, 825, 270, 270)
    assert logo_box((10000, 1), 0.5, 0.5, 0.08)[3] == 1  # never nothing


def test_it_is_drawn_as_it_is_with_no_circle_background_or_halo() -> None:
    img = Image.new("RGBA", (200, 200), (0, 255, 0, 0))  # see-through pixels are green
    ImageDraw.Draw(img).ellipse((40, 40, 160, 160), fill=(255, 0, 0, 255))
    layer = _layer(_file(img))
    assert layer.size == CANVAS and layer.mode == "RGBA"
    left, top, w, h = logo_box((200, 200), 0.5, 0.5, 0.3)
    assert layer.getpixel((left, top))[3] == 0  # its margins: nothing painted behind
    assert layer.getpixel((left + w // 2, top + h // 2)) == (255, 0, 0, 255)
    assert layer.getpixel((0, 0))[3] == 0
    pixels = [p for p in layer.crop((left, top, left + w, top + h)).getdata() if p[3] > 8]
    assert max(p[1] for p in pixels) <= 8  # no green fringe: resized premultiplied


def test_a_file_with_a_background_keeps_it() -> None:
    layer = _layer(_file(Image.new("RGB", (100, 100), (10, 20, 200)), "JPEG"))
    left, top, _, _ = logo_box((100, 100), 0.5, 0.5, 0.3)
    pixel = layer.getpixel((left + 2, top + 2))
    assert pixel[3] == 255 and pixel[2] > 180


def test_an_exif_turned_file_is_drawn_upright() -> None:
    img = Image.new("RGB", (400, 100), (200, 0, 0))
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90 to read it
    drawn = draw_logo(_file(img, "JPEG", exif=exif.tobytes()), 0.5, 0.5, 0.2)
    assert drawn.source_size == (100, 400)
    assert drawn.box[3] > drawn.box[2]


@pytest.mark.parametrize(
    "data",
    [
        b'<svg xmlns="http://www.w3.org/2000/svg"/>',
        _file(Image.new("RGB", (300, 300), (1, 2, 3)))[:60],
        _file(Image.new("RGBA", (50, 50), (255, 0, 0, 0))),
    ],
    ids=["svg", "cut", "see_through"],
)
def test_what_cannot_be_drawn_is_unreadable(data: bytes) -> None:
    with pytest.raises(ImageUnreadable):
        draw_logo(data, 0.5, 0.5, 0.3)


def test_the_briefs_logo_is_rounded_and_bounded() -> None:
    logo = ClipLogo(x=0.123456, y=1, width=0.200049)
    assert (logo.x, logo.y, logo.width) == (0.1235, 1.0, 0.2)
    assert ClipLogo.model_validate(logo.model_dump()) == logo
    for bad in (
        {"x": -0.1},
        {"y": 1.1},
        {"x": math.nan},
        {"width": 0.07},
        {"width": 0.9},
        {"width": math.inf},
        {"extra": 1},
    ):
        with pytest.raises(ValidationError):
            ClipLogo.model_validate({"x": 0.5, "y": 0.5, "width": 0.3, **bad})


def test_a_brief_without_clip_logo_dumps_as_before() -> None:
    key = f"t/{uuid4()}/brand/{uuid4()}/logo.png"
    media = MediaInputs(brand_logo_key=key)
    dump = media.model_dump(mode="json")
    assert "clip_logo" not in dump and dump["brand_logo_key"] == key
    with_logo = MediaInputs(brand_logo_key=key, clip_logo=ClipLogo(x=0.5, y=0.2, width=0.3))
    stored = with_logo.model_dump(mode="json")
    assert stored.pop("clip_logo") == {"x": 0.5, "y": 0.2, "width": 0.3}
    assert stored == dump
    assert MediaInputs.model_validate(with_logo.model_dump(mode="json")) == with_logo


def _decoded_with_copies(data: bytes, side: int) -> Image.Image:
    """`decode_image` as it was before it stopped copying the bitmap."""
    with Image.open(io.BytesIO(data)) as image:
        image.draft("RGB", (side, side))
        image = ImageOps.exif_transpose(image).convert("RGBA")
    image.thumbnail((side, side), Image.Resampling.LANCZOS)
    return image


def _noise(mode: str, size: tuple[int, int] = (600, 300)) -> Image.Image:
    bands = [Image.effect_noise(size, 40 + 20 * i) for i in range(4)]
    return Image.merge("RGBA", bands).convert(mode)


def _turned_jpeg() -> bytes:
    exif = Image.Exif()
    exif[0x0112] = 6
    return _file(_noise("RGB"), "JPEG", exif=exif.tobytes())


@pytest.mark.parametrize(
    "data",
    [
        _file(_noise("RGBA")),
        _file(_noise("RGB")),
        _file(_noise("P")),
        _turned_jpeg(),
        _file(_noise("RGBA"), "WEBP"),
    ],
    ids=["rgba", "rgb", "palette", "jpeg_exif_6", "webp"],
)
@pytest.mark.parametrize("side", [128, 1024])
def test_decoding_without_copies_gives_the_same_bytes(data: bytes, side: int) -> None:
    now, before = decode_image(data, side), _decoded_with_copies(data, side)
    assert (now.mode, now.size) == (before.mode, before.size)
    assert now.tobytes() == before.tobytes()


@pytest.mark.parametrize("fmt", ["PNG", "JPEG"])
def test_a_file_too_large_is_refused_before_it_is_decoded(
    fmt: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from qualify_creative import logo_shape

    assert LOGO_MAX_PIXELS == 5000 * 5000
    data = _file(Image.new("L", (5001, 5000)), fmt)
    monkeypatch.setattr(logo_shape, "decode_image", lambda *_: pytest.fail("decoded"))
    with pytest.raises(ImageUnreadable):
        draw_logo(data, 0.5, 0.5, 0.3)


def test_running_out_of_memory_is_not_an_unreadable_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from qualify_creative import logo_shape

    def no_memory(*_: object, **__: object) -> None:
        raise MemoryError

    monkeypatch.setattr(logo_shape.ImageOps, "exif_transpose", no_memory)
    data = _file(Image.new("RGB", (10, 10)))
    with pytest.raises(MemoryError):
        draw_logo(data, 0.5, 0.5, 0.3)
    with pytest.raises(ImageUnreadable):  # the other users of `decode_image`: as before
        decode_image(data, 64)
