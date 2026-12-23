"""Render control before the owner sees a proposal (ADR 52 §2.3.3): a candidate whose render
lost a price, shrank a text block below the library minimum, or came out with a text on the logo
or on the product is discarded, with the reason.

``PieceReport`` is what the render service has to say about each piece it drew; ``layout`` is what
it MEASURED on the drawn page (``packages/render`` ``brand_still/layout.ts``), not the boxes the
recipe declares. Anything missing counts against the candidate.

The limits belong to the recipe library (``LayoutLimits``), so a style is judged with the version
it was written with. A ported style has no library: it repeats what the business already
publishes, crossings included, and only the price and the text scale are checked.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from qualify_creative.brand_system.library import (
    LIBRARY_VERSION,
    LayoutLimits,
    Library,
    load_library,
)

#: The least text scale of a ported style (the render manifest's ``min_text_scale``).
PORTED_MIN_TEXT_SCALE = 0.85
#: Large display type: the same split the validator makes (``TITLE_CONTRAST``).
_LARGE = {"headline", "price", "flag"}

Box = tuple[int, int, int, int]


class _Report(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OutlineLayout(_Report):
    """A line drawn only with its contour."""

    px: float = Field(gt=0)
    contrast: float = Field(description="Of the contour, with the worst tone behind it.")


class TextLayout(_Report):
    """One text item as drawn. Shares are 0-1 of what each description names."""

    item: str
    box: Box = Field(description="x, y, w, h in px.")
    px: float = Field(gt=0, description="Its smallest font size, at 1080 px wide.")
    on_logo: float = Field(ge=0, le=1, description="Of the logo, covered by this text.")
    on_product: float = Field(ge=0, le=1, description="Of the product, covered by this text.")
    crossed: float = Field(ge=0, le=1, description="Of this text, lying on the product.")
    contrast: float | None = Field(
        default=None, description="Over a text_over photo: the least it can be."
    )
    outline: OutlineLayout | None = None
    cut: float = Field(
        ge=0, le=1, description="Of its letters, outside their own banner or seal, or the canvas."
    )


class OverlapLayout(_Report):
    """Two texts whose ink meets: accents, tails and the shape behind each of them included."""

    text: str
    over: str
    px: float = Field(gt=0, description="How deep.")


class OrnamentLayout(_Report):
    """An ornament still drawn: one that touches a text or the logo is left out."""

    box: Box
    touches: list[str]


class CutoutLayout(_Report):
    """A cut-out product as drawn."""

    box: Box
    hidden: float = Field(
        ge=0, le=1, description="Of it, off the canvas, out of its window or under the seal."
    )


class PhotoLayout(_Report):
    box: Box
    clear: float = Field(ge=0, le=1, description="Of the photo, with no text and a thin veil.")


class ReadingLayout(_Report):
    """How large a description (`text`) or a currency code (`code`) reads."""

    item: Literal["text", "code"]
    px: float = Field(gt=0, description="Of a plain face, at 1080 px wide.")


class PieceLayout(_Report):
    logo: Box | None
    product: Box | None = Field(description="Product, or a photo that carries no text.")
    cutout: CutoutLayout | None
    photo: PhotoLayout | None = Field(description="Only a photo that carries texts on purpose.")
    smallest_text_px: float | None
    reading: list[ReadingLayout] = Field(
        default_factory=list, description="Only of a style that asks for a least one."
    )
    texts: list[TextLayout]
    overlaps: list[OverlapLayout]
    ornaments: list[OrnamentLayout]


class PieceReport(_Report):
    piece: str
    price_drawn: bool
    smallest_text_scale: float = Field(
        gt=0, le=1, description="1 = no block shrunk to fit its box."
    )
    format: str | None = None
    layout: PieceLayout | None = Field(
        default=None, description="None = not measured: refused by a library with limits."
    )


def _layout_reasons(report: PieceReport, library: Library, limits: LayoutLimits) -> Iterator[str]:
    layout = report.layout
    if layout is None:
        yield "the drawn layout was not measured"
        return
    minimum = library.legibility.min_text_px if library.legibility else 0
    if layout.smallest_text_px is not None and layout.smallest_text_px < minimum:
        yield f"a text of {layout.smallest_text_px:g} px < {minimum}"
    least_title = library.legibility.min_title_px if library.legibility else 0
    for text in layout.texts:
        if text.item == "headline" and text.px < least_title:
            yield f"a title of {text.px:g} px < {least_title}"
    if library.legibility:
        read = {
            "text": ("description", library.legibility.min_body_px),
            "code": ("currency", library.legibility.min_code_px),
        }
        for reading in layout.reading:
            name, least = read[reading.item]
            if reading.px < least:
                yield f"a {name} that reads as {reading.px:g} px < {least}"
        # a text the page did not measure is not a text that passes
        if library.legibility.min_body_px and not any(r.item == "text" for r in layout.reading):
            if any(text.item == "body" for text in layout.texts):
                yield "how large the description reads was not measured"
    top, bottom = limits.story_safe_y
    story = report.format == "9:16"
    if story and layout.logo and not _inside(layout.logo, top, bottom):
        yield "the logo leaves the safe zone of a story"
    for text in layout.texts:
        if text.on_logo > limits.text_on_logo:
            yield f"the {text.item} covers {text.on_logo:.1%} of the logo"
        if text.item == "stamp":
            if text.on_product > limits.stamp_on_product:
                yield f"the stamp covers {text.on_product:.1%} of the product"
        elif text.on_product > limits.text_on_product or text.crossed > limits.crossed_text:
            yield (
                f"the {text.item} crosses the product "
                f"({text.on_product:.1%} of it, {text.crossed:.1%} of the text)"
            )
        needed = limits.title_contrast if text.item in _LARGE else limits.text_contrast
        if text.contrast is not None and text.contrast < needed:
            yield f"the {text.item} has contrast {text.contrast:.2f} < {needed} over the photo"
        rules = library.legibility
        if text.outline and rules:
            if text.outline.px < rules.outline_min_px:
                yield f"an outline of {text.outline.px:g} px < {rules.outline_min_px}"
            if text.outline.contrast < rules.outline_min_contrast:
                yield (
                    f"an outline has contrast {text.outline.contrast:.2f} "
                    f"< {rules.outline_min_contrast:g}"
                )
        if text.cut > 0:
            yield f"{text.cut:.1%} of the letters of the {text.item} are cut"
        if story and not _inside(text.box, top, bottom):
            yield f"the {text.item} leaves the safe zone of a story"
    if layout.cutout and layout.cutout.hidden > limits.hidden_cutout:
        yield f"{layout.cutout.hidden:.1%} of the product is not seen"
    for pair in layout.overlaps:
        yield f"the {pair.text} and the {pair.over} meet by {pair.px:g} px"
    for ornament in layout.ornaments:
        if ornament.touches:
            yield f"an ornament touches the {', '.join(ornament.touches)}"
    if layout.photo is not None and layout.photo.clear < limits.clear_photo:
        yield f"only {layout.photo.clear:.0%} of the photo is in sight < {limits.clear_photo:.0%}"


def _inside(box: Box, top: int, bottom: int) -> bool:
    return box[1] >= top and box[1] + box[3] <= bottom


def check_render(
    reports: Sequence[PieceReport],
    priced: Mapping[str, bool],
    *,
    library_version: int | None = LIBRARY_VERSION,
) -> list[str]:
    """Why the candidate is discarded; empty = it passes.

    ``priced``: every piece that was sent to the render -> whether its data carried a price.
    ``library_version``: the one the style is compiled with; ``None`` = a ported style.
    """
    library = None if library_version is None else load_library(library_version)
    minimum = library.min_text_scale if library else PORTED_MIN_TEXT_SCALE
    by_piece: dict[str, list[PieceReport]] = {}
    for report in reports:
        by_piece.setdefault(report.piece, []).append(report)
    if not priced:
        return ["render: no piece was drawn"]
    reasons = []
    for piece, has_price in priced.items():
        if piece not in by_piece:
            reasons.append(f"render: {piece}: no report")
        for report in by_piece.get(piece, []):
            if has_price and not report.price_drawn:
                reasons.append(f"render: {piece}: the price was not drawn")
            if report.smallest_text_scale < minimum:
                reasons.append(
                    f"render: {piece}: a text block shrank to "
                    f"{report.smallest_text_scale:.2f} < {minimum}"
                )
            if library and library.layout:
                reasons += [
                    f"render: {piece}: {reason}"
                    for reason in _layout_reasons(report, library, library.layout)
                ]
    return reasons
