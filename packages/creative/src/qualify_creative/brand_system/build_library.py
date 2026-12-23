"""Writes ``recipe_library.vN.json``, the team's geometry (ADR 52 §2.2).

The nine v1 layouts come from the AI proposals drawn in spike m-25042530 (SISVIS-001), already
normalized: colours are roles, tag text is ``{{tag}}`` (filled from the proposal's tone), prices
and every other fact are slots. No business data lives here.

v2 (m-25382003) keeps the nine ids, so a proposal written for v1 is valid for v2, and moves what
came out wrong when real proposals were drawn: no title or label on the logo or the product, the
photo of ``story.full_photo`` in sight, stories inside the safe zone, no text under 30 px. It also
carries the drawing rules (``legibility``) and the limits of the render gate (``layout``).

v3 (m-25382506) keeps the nine ids too. A photo that is not a cut-out is drawn whole
(``whole_photo``), the label of a product is written for it instead of being the same on every
piece, and the layouts bring ``companions``: the formats and topics v2 did not draw (a product in
1:1 and in a story with its price, an idea with no product in 4:5 and 1:1). Nobody chooses those:
they follow the layouts a proposal already chose.

A published file is never rewritten: a change is a new version.

    PYTHONPATH=packages/creative/src python -m qualify_creative.brand_system.build_library
"""

from __future__ import annotations

import json
from pathlib import Path

from qualify_creative.brand_system.library import LIBRARY_VERSION

HERE = Path(__file__).parent


def _b(kind: str, box: tuple[float, float, float, float], z: int, **extra: object) -> dict:
    return {"type": kind, "box": list(box), "z": z, **extra}


def _i(kind: str, **extra: object) -> dict:
    return {"type": kind, **extra}


def _veil(*stops: tuple[str, float, int]) -> list[dict]:
    return [{"color": color, "alpha": alpha, "at": at} for color, alpha, at in stops]


_PHOTOS = ("product", "story.photo", "idea.photo")


def _requires(blocks: list[dict]) -> list[str]:
    """Hard requirements only (a photo must exist); missing text is just skipped."""
    return sorted({b["slot"] for b in blocks if b.get("slot") in _PHOTOS})


def _variant(variant_id: str, fmt: str, blocks: list[dict]) -> dict:
    return {
        "id": variant_id,
        "piece": variant_id.split(".")[0],
        "format": fmt,
        "summary": ", ".join(dict.fromkeys(b["type"] for b in blocks)),
        "requires": _requires(blocks),
        "recipe": {"format": fmt, "background": None, "blocks": blocks},
    }


def _companion(companion_id: str, fmt: str, blocks: list[dict]) -> dict:
    made = _variant(companion_id, fmt, blocks)
    follows = "story" if companion_id.startswith("idea_photo") else "product_hero"
    return {"id": made.pop("id"), "piece": made.pop("piece"), "follows": follows, **made}


_V1: list[dict] = [
    _variant(
        "product_hero.side",
        "4:5",
        [
            _b("glow", (0.38, 0.27, 0.76, 0.6), 1, colors=["accent"]),
            _b("product", (0.46, 0.33, 0.6, 0.48), 3, slot="product"),
            _b("logo", (0.07, 0.035, 0.16, 0.128), 6, slot="brand.logo"),
            _b(
                "text_stack",
                (0.07, 0.19, 0.62, 0.28),
                6,
                align="left",
                valign="top",
                items=[
                    _i("tag", text="{{tag}}"),
                    _i("headline", slot="product.title", size=150, space_before=14),
                ],
            ),
            _b("stamp", (0.815, 0.29, 0.17, 0.136), 7, slot="product.stamp", rotate_deg=10),
            _b(
                "text_stack",
                (0.07, 0.5, 0.37, 0.37),
                6,
                align="left",
                valign="top",
                items=[
                    _i("body", slot="product.description", size=38),
                    _i("price", slot="product.price", size=104, space_before=30),
                ],
            ),
            _b("sparkle", (0.9, 0.2, 0.05, 0.04), 5),
            _b("sparkle", (0.37, 0.83, 0.06, 0.048), 5),
            _b("ticker", (0, 0.905, 1, 0.062), 8, slot="ticker"),
        ],
    ),
    _variant(
        "product_hero.center",
        "4:5",
        [
            _b("logo", (0.43, 0.03, 0.14, 0.112), 5, slot="brand.logo"),
            _b("product", (0.26, 0.155, 0.48, 0.42), 2, slot="product"),
            _b("stamp", (0.655, 0.44, 0.18, 0.144), 4, slot="product.stamp", rotate_deg=-8),
            _b(
                "text_stack",
                (0.1, 0.6, 0.8, 0.37),
                5,
                align="center",
                valign="top",
                items=[
                    _i("headline", slot="product.title", size=104),
                    _i("body", slot="product.description", size=36, space_before=18),
                    _i("price", slot="product.price", size=84, space_before=26),
                ],
            ),
        ],
    ),
    _variant(
        "product_hero.title_top",
        "4:5",
        [
            _b("logo", (0.05, 0.03, 0.14, 0.112), 6, slot="brand.logo", rotate_deg=-6),
            _b(
                "text_stack",
                (0.1, 0.04, 0.8, 0.26),
                6,
                align="center",
                valign="top",
                items=[
                    _i("tag", text="{{tag}}"),
                    _i("headline", slot="product.title", size=130, space_before=14),
                ],
            ),
            _b("product", (0.24, 0.29, 0.52, 0.416), 2, slot="product"),
            _b("stamp", (0.69, 0.3, 0.19, 0.152), 5, slot="product.stamp", rotate_deg=12),
            _b("sparkle", (0.12, 0.42, 0.06, 0.048), 4),
            _b("sparkle", (0.84, 0.6, 0.07, 0.056), 4),
            _b(
                "text_stack",
                (0.08, 0.72, 0.84, 0.19),
                6,
                align="center",
                valign="top",
                items=[
                    _i("body", slot="product.description", size=34),
                    _i("price", slot="product.price", size=88, space_before=18),
                ],
            ),
            _b("ticker", (0, 0.925, 1, 0.06), 8, slot="ticker"),
        ],
    ),
    _variant(
        "hours.icon_corner",
        "4:5",
        [
            _b("logo", (0.07, 0.04, 0.17, 0.136), 6, slot="brand.logo"),
            _b("icon_feature", (0.7, 0.07, 0.22, 0.176), 4, icon="clock", rotate_deg=8),
            _b(
                "text_stack",
                (0.07, 0.23, 0.86, 0.62),
                6,
                align="left",
                valign="top",
                items=[
                    _i("tag", slot="hours.days"),
                    _i("headline", slot="hours.title", size=170, space_before=16),
                    _i(
                        "flag",
                        slot="hours.range",
                        size=96,
                        shape="double",
                        space_before=40,
                        small_em=0.5,
                    ),
                    _i("body", slot="hours.address", size=42, space_before=44, line_height=1.3),
                ],
            ),
            _b("sparkle", (0.82, 0.6, 0.08, 0.064), 5),
            _b("ticker", (0, 0.905, 1, 0.062), 8, slot="hours.ticker"),
        ],
    ),
    _variant(
        "hours.sun_corner",
        "4:5",
        [
            _b("sun", (0.66, 0.66, 0.46, 0.368), 0, colors=["pop", "pop"]),
            _b("logo", (0.08, 0.05, 0.16, 0.128), 5, slot="brand.logo"),
            _b("icon_feature", (0.72, 0.06, 0.2, 0.16), 4, icon="pin"),
            _b(
                "text_stack",
                (0.08, 0.22, 0.84, 0.62),
                5,
                align="left",
                valign="top",
                items=[
                    _i("tag", slot="hours.days"),
                    _i("headline", slot="hours.title", size=150, space_before=18),
                    _i(
                        "flag",
                        slot="hours.range",
                        size=84,
                        shape="rect",
                        space_before=36,
                        small_em=0.5,
                    ),
                    _i("body", slot="hours.address", size=42, space_before=40, line_height=1.35),
                ],
            ),
            _b("ticker", (0, 0.91, 1, 0.06), 8, slot="hours.ticker"),
        ],
    ),
    _variant(
        "hours.twin_icons",
        "4:5",
        [
            _b("logo", (0.41, 0.035, 0.18, 0.144), 5, slot="brand.logo"),
            _b("icon_feature", (0.07, 0.08, 0.17, 0.136), 4, icon="clock", rotate_deg=-10),
            _b("icon_feature", (0.76, 0.08, 0.17, 0.136), 4, icon="pin", rotate_deg=10),
            _b(
                "text_stack",
                (0.08, 0.21, 0.84, 0.29),
                6,
                align="center",
                valign="top",
                items=[
                    _i("tag", slot="hours.days"),
                    _i("headline", slot="hours.title", size=140, space_before=14),
                ],
            ),
            _b(
                "text_stack",
                (0.08, 0.52, 0.84, 0.33),
                6,
                align="center",
                valign="top",
                items=[
                    _i("flag", slot="hours.range", size=90, shape="pennant", small_em=0.5),
                    _i("body", slot="hours.address", size=42, space_before=40, line_height=1.35),
                ],
            ),
            _b("sparkle", (0.1, 0.56, 0.06, 0.048), 4),
            _b("ticker", (-0.05, 0.885, 1.1, 0.062), 8, slot="hours.ticker", rotate_deg=-3),
        ],
    ),
    _variant(
        "story.full_photo",
        "9:16",
        [
            _b(
                "photo",
                (0, 0, 1, 1),
                1,
                slot="story.photo",
                focus=[0.5, 0.42],
                saturate=1.1,
                veil=_veil(
                    ("shadow", 0.6, 0),
                    ("shadow", 0, 22),
                    ("background", 0, 34),
                    ("background", 0.82, 48),
                    ("background", 0.97, 76),
                    ("background", 1, 100),
                ),
            ),
            _b("ticker", (0, 0.135, 1, 0.04), 6, slot="story.ticker"),
            _b("logo", (0.07, 0.195, 0.17, 0.096), 6, slot="brand.logo"),
            _b(
                "text_stack",
                (0.07, 0.48, 0.86, 0.358),
                5,
                align="left",
                valign="bottom",
                items=[
                    _i("tag", slot="story.kicker"),
                    _i("headline", slot="story.title", size=160, space_before=14),
                    _i(
                        "flag",
                        slot="story.hours",
                        size=92,
                        shape="double",
                        space_before=34,
                        small_em=0.5,
                    ),
                    _i("note", slot="story.place", size=40, space_before=26),
                ],
            ),
        ],
    ),
    _variant(
        "story.half_photo",
        "9:16",
        [
            _b(
                "photo",
                (0, 0, 1, 0.6),
                1,
                slot="story.photo",
                focus=[0.5, 0.35],
                veil=_veil(
                    ("background", 0, 0),
                    ("background", 0, 36),
                    ("background", 0.9, 54),
                    ("background", 1, 60),
                    ("background", 1, 100),
                ),
            ),
            _b("sun", (0.25, 0.875, 0.5, 0.28), 2, colors=["pop", "pop"]),
            _b("logo", (0.07, 0.14, 0.17, 0.096), 5, slot="brand.logo"),
            _b(
                "text_stack",
                (0.1, 0.53, 0.8, 0.31),
                4,
                align="center",
                valign="center",
                items=[
                    _i("tag", slot="story.kicker"),
                    _i("headline", slot="story.title", size=136, space_before=14),
                    _i(
                        "flag",
                        slot="story.hours",
                        size=78,
                        shape="rect",
                        space_before=30,
                        small_em=0.5,
                    ),
                    _i("note", slot="story.place", size=38, space_before=24),
                ],
            ),
        ],
    ),
    _variant(
        "story.framed_photo",
        "9:16",
        [
            _b("logo", (0.42, 0.135, 0.16, 0.09), 6, slot="brand.logo"),
            _b(
                "photo",
                (0.17, 0.275, 0.66, 0.32),
                2,
                slot="story.photo",
                focus=[0.5, 0.38],
                framed=True,
                rotate_deg=-4,
            ),
            _b(
                "text_stack",
                (0.1, 0.228, 0.5, 0.04),
                5,
                align="left",
                valign="center",
                rotate_deg=-6,
                items=[_i("tag", slot="story.kicker")],
            ),
            _b("sparkle", (0.83, 0.27, 0.07, 0.04), 4),
            _b("sparkle", (0.08, 0.54, 0.06, 0.034), 4),
            _b(
                "text_stack",
                (0.08, 0.6, 0.84, 0.24),
                6,
                align="center",
                valign="center",
                items=[
                    _i("headline", slot="story.title", size=124),
                    _i(
                        "flag",
                        slot="story.hours",
                        size=78,
                        shape="pennant",
                        space_before=24,
                        small_em=0.5,
                    ),
                    _i("note", slot="story.place", size=38, space_before=16),
                ],
            ),
        ],
    ),
]


#: When a contour alone is still a title: calibrated by drawing one at 90-150 px with contrasts
#: 3-12 and looking at it 375 and 165 px wide (m-25382003). The one threshold of the template and
#: of the render gate; anything below it is drawn filled.
OUTLINE_MIN_PX = 120
OUTLINE_MIN_CONTRAST = 7.0

#: The longest price of the catalog (``numeric(12, 2)``): «9.999.999.999,99».
_WHOLE_PRICE = 16

#: 9:16 safe zone in px, the same as ``layer_still``'s; the boxes below keep inside it.
_SAFE_Y = (270, 1536)

_V2: list[dict] = [
    _variant(
        "product_hero.side",
        "4:5",
        [
            _b("glow", (0.38, 0.27, 0.76, 0.6), 1, colors=["accent"]),
            _b("product", (0.47, 0.335, 0.6, 0.48), 3, slot="product"),
            _b(
                "logo",
                (0.81, 0.035, 0.13, 0.104),
                6,
                slot="brand.logo",
                wide_logo_box=[0.06, 0.022, 0.5, 0.045],
                tall_logo_box=[0.81, 0.035, 0.13, 0.2],
            ),
            _b(
                "text_stack",
                (0.06, 0.05, 0.73, 0.26),
                6,
                wide_logo_box=[0.06, 0.09, 0.73, 0.235],
                align="left",
                valign="top",
                items=[
                    _i("tag", text="{{tag}}", size=36),
                    _i("headline", slot="product.title", size=128, space_before=14),
                ],
            ),
            _b(
                "stamp",
                (0.79, 0.742, 0.19, 0.152),
                7,
                slot="product.stamp",
                rotate_deg=10,
                max_chars=[6, 10],
            ),
            _b(
                "text_stack",
                (0.06, 0.35, 0.38, 0.53),
                6,
                align="left",
                valign="top",
                items=[
                    _i("body", slot="product.description", size=40),
                    _i(
                        "price",
                        slot="product.price",
                        size=92,
                        space_before=30,
                        ref_below=True,
                        max_chars=9,
                        max_ref_chars=10,
                    ),
                ],
            ),
            _b("sparkle", (0.33, 0.7, 0.05, 0.04), 5),
            _b("sparkle", (0.37, 0.84, 0.06, 0.048), 5),
            _b("ticker", (0, 0.905, 1, 0.062), 8, slot="ticker"),
        ],
    ),
    _variant(
        "product_hero.center",
        "4:5",
        [
            _b(
                "logo",
                (0.43, 0.03, 0.14, 0.112),
                5,
                slot="brand.logo",
                wide_logo_box=[0.25, 0.04, 0.5, 0.055],
                tall_logo_box=[0.43, 0.018, 0.14, 0.142],
            ),
            _b("product", (0.21, 0.17, 0.58, 0.43), 2, slot="product"),
            _b(
                "stamp",
                (0.7, 0.45, 0.19, 0.152),
                4,
                slot="product.stamp",
                rotate_deg=-8,
                max_chars=[6, 10],
            ),
            _b(
                "text_stack",
                (0.1, 0.632, 0.8, 0.353),
                5,
                align="center",
                valign="top",
                items=[
                    _i("headline", slot="product.title", size=96),
                    _i("body", slot="product.description", size=38, space_before=18),
                    _i(
                        "price",
                        slot="product.price",
                        size=72,
                        space_before=22,
                        max_chars=_WHOLE_PRICE,
                        max_ref_chars=14,
                    ),
                ],
            ),
        ],
    ),
    _variant(
        "product_hero.title_top",
        "4:5",
        [
            _b(
                "logo",
                (0.055, 0.045, 0.13, 0.104),
                6,
                slot="brand.logo",
                rotate_deg=-6,
                wide_logo_box=[0.06, 0.02, 0.5, 0.045],
                tall_logo_box=[0.06, 0.045, 0.12, 0.2],
            ),
            _b(
                "text_stack",
                (0.225, 0.04, 0.73, 0.255),
                6,
                wide_logo_box=[0.06, 0.085, 0.88, 0.215],
                align="left",
                valign="top",
                items=[
                    _i("tag", text="{{tag}}", size=36),
                    _i("headline", slot="product.title", size=116, space_before=14),
                ],
            ),
            _b("product", (0.23, 0.31, 0.54, 0.345), 2, slot="product"),
            _b(
                "stamp",
                (0.71, 0.51, 0.19, 0.152),
                5,
                slot="product.stamp",
                rotate_deg=12,
                max_chars=[6, 10],
            ),
            _b("sparkle", (0.1, 0.42, 0.06, 0.048), 4),
            _b("sparkle", (0.84, 0.4, 0.07, 0.056), 4),
            _b(
                "text_stack",
                (0.08, 0.68, 0.84, 0.242),
                6,
                align="center",
                valign="top",
                items=[
                    _i("body", slot="product.description", size=36),
                    _i(
                        "price",
                        slot="product.price",
                        size=72,
                        space_before=16,
                        max_chars=_WHOLE_PRICE,
                        max_ref_chars=14,
                    ),
                ],
            ),
            _b("ticker", (0, 0.925, 1, 0.06), 8, slot="ticker"),
        ],
    ),
    _variant(
        "hours.icon_corner",
        "4:5",
        [
            _b(
                "logo",
                (0.07, 0.04, 0.17, 0.136),
                6,
                slot="brand.logo",
                wide_logo_box=[0.07, 0.07, 0.5, 0.075],
                tall_logo_box=[0.07, 0.025, 0.17, 0.185],
            ),
            _b("icon_feature", (0.7, 0.07, 0.22, 0.176), 4, icon="clock", rotate_deg=8),
            _b(
                "text_stack",
                (0.07, 0.23, 0.86, 0.62),
                6,
                align="left",
                valign="top",
                items=[
                    _i("tag", slot="hours.days", size=36),
                    _i("headline", slot="hours.title", size=170, space_before=16),
                    _i(
                        "flag",
                        slot="hours.range",
                        size=96,
                        shape="double",
                        space_before=40,
                        small_em=0.5,
                    ),
                    _i("body", slot="hours.address", size=42, space_before=44, line_height=1.3),
                ],
            ),
            _b("sparkle", (0.82, 0.74, 0.08, 0.064), 5),
            _b("ticker", (0, 0.905, 1, 0.062), 8, slot="hours.ticker"),
        ],
    ),
    _variant(
        "hours.sun_corner",
        "4:5",
        [
            _b("sun", (0.66, 0.66, 0.46, 0.368), 0, colors=["pop", "pop"]),
            _b(
                "logo",
                (0.08, 0.05, 0.16, 0.128),
                5,
                slot="brand.logo",
                wide_logo_box=[0.08, 0.07, 0.5, 0.075],
                tall_logo_box=[0.08, 0.025, 0.16, 0.175],
            ),
            _b("icon_feature", (0.72, 0.06, 0.2, 0.16), 4, icon="pin"),
            _b(
                "text_stack",
                (0.08, 0.22, 0.84, 0.62),
                5,
                align="left",
                valign="top",
                items=[
                    _i("tag", slot="hours.days", size=36),
                    _i("headline", slot="hours.title", size=150, space_before=18),
                    _i(
                        "flag",
                        slot="hours.range",
                        size=84,
                        shape="rect",
                        space_before=36,
                        small_em=0.5,
                    ),
                    _i("body", slot="hours.address", size=42, space_before=40, line_height=1.35),
                ],
            ),
            _b("ticker", (0, 0.91, 1, 0.06), 8, slot="hours.ticker"),
        ],
    ),
    _variant(
        "hours.twin_icons",
        "4:5",
        [
            _b(
                "logo",
                (0.41, 0.035, 0.18, 0.144),
                5,
                slot="brand.logo",
                wide_logo_box=[0.285, 0.075, 0.43, 0.07],
                tall_logo_box=[0.41, 0.02, 0.18, 0.185],
            ),
            _b("icon_feature", (0.07, 0.08, 0.17, 0.136), 4, icon="clock", rotate_deg=-10),
            _b("icon_feature", (0.76, 0.08, 0.17, 0.136), 4, icon="pin", rotate_deg=10),
            _b(
                "text_stack",
                (0.08, 0.225, 0.84, 0.275),
                6,
                align="center",
                valign="top",
                items=[
                    _i("tag", slot="hours.days", size=36),
                    _i("headline", slot="hours.title", size=136, space_before=14),
                ],
            ),
            _b(
                "text_stack",
                (0.08, 0.52, 0.84, 0.33),
                6,
                align="center",
                valign="top",
                items=[
                    _i("flag", slot="hours.range", size=90, shape="pennant", small_em=0.5),
                    _i("body", slot="hours.address", size=42, space_before=40, line_height=1.35),
                ],
            ),
            _b("sparkle", (0.1, 0.56, 0.06, 0.048), 4),
            _b("ticker", (-0.05, 0.885, 1.1, 0.062), 8, slot="hours.ticker", rotate_deg=-3),
        ],
    ),
    _variant(
        "story.full_photo",
        "9:16",
        [
            # the photo ends at 72 %, so its subject (the middle) falls above the texts
            _b(
                "photo",
                (0, 0, 1, 0.72),
                1,
                slot="story.photo",
                focus=[0.5, 0.42],
                saturate=1.1,
                text_over=True,
                veil=_veil(
                    ("shadow", 0.45, 0),
                    ("shadow", 0, 12),
                    ("background", 0, 40),
                    ("background", 0.92, 55),
                    ("background", 1, 64),
                    ("background", 1, 100),
                ),
            ),
            _b("ticker", (0, 0.146, 1, 0.036), 6, slot="story.ticker"),
            _b(
                "logo",
                (0.07, 0.197, 0.17, 0.096),
                6,
                slot="brand.logo",
                wide_logo_box=[0.07, 0.2, 0.5, 0.055],
                tall_logo_box=[0.07, 0.197, 0.17, 0.14],
            ),
            _b(
                "text_stack",
                (0.07, 0.55, 0.86, 0.243),
                5,
                align="left",
                valign="bottom",
                items=[
                    _i("tag", slot="story.kicker", size=36),
                    _i("headline", slot="story.title", size=108, space_before=12),
                    _i(
                        "flag",
                        slot="story.hours",
                        size=64,
                        shape="double",
                        space_before=22,
                        small_em=0.55,
                    ),
                    _i("note", slot="story.place", size=38, space_before=16),
                ],
            ),
        ],
    ),
    _variant(
        "story.half_photo",
        "9:16",
        [
            _b(
                "photo",
                (0, 0, 1, 0.6),
                1,
                slot="story.photo",
                focus=[0.5, 0.35],
                text_over=True,
                veil=_veil(
                    ("background", 0, 0),
                    ("background", 0, 36),
                    ("background", 0.92, 54),
                    ("background", 1, 60),
                    ("background", 1, 100),
                ),
            ),
            _b("sun", (0.25, 0.875, 0.5, 0.28), 2, colors=["pop", "pop"]),
            _b(
                "logo",
                (0.07, 0.146, 0.17, 0.096),
                5,
                slot="brand.logo",
                wide_logo_box=[0.07, 0.15, 0.5, 0.055],
                tall_logo_box=[0.07, 0.146, 0.17, 0.14],
            ),
            _b(
                "text_stack",
                (0.1, 0.547, 0.8, 0.246),
                4,
                align="center",
                valign="center",
                items=[
                    _i("tag", slot="story.kicker", size=36),
                    _i("headline", slot="story.title", size=116, space_before=12),
                    _i(
                        "flag",
                        slot="story.hours",
                        size=70,
                        shape="rect",
                        space_before=22,
                        small_em=0.55,
                    ),
                    _i("note", slot="story.place", size=38, space_before=16),
                ],
            ),
        ],
    ),
    _variant(
        "story.framed_photo",
        "9:16",
        [
            _b(
                "logo",
                (0.435, 0.146, 0.13, 0.073),
                6,
                slot="brand.logo",
                wide_logo_box=[0.25, 0.148, 0.5, 0.05],
                tall_logo_box=[0.8, 0.146, 0.13, 0.12],
            ),
            _b(
                "photo",
                (0.15, 0.292, 0.7, 0.262),
                2,
                slot="story.photo",
                focus=[0.5, 0.38],
                framed=True,
                rotate_deg=-4,
            ),
            _b(
                "text_stack",
                (0.08, 0.226, 0.84, 0.062),
                5,
                tall_logo_box=[0.08, 0.2, 0.68, 0.075],
                align="left",
                valign="center",
                rotate_deg=-3,
                items=[_i("tag", slot="story.kicker", size=36)],
            ),
            _b("sparkle", (0.87, 0.27, 0.07, 0.04), 4),
            _b("sparkle", (0.07, 0.54, 0.06, 0.034), 4),
            _b(
                "text_stack",
                (0.08, 0.577, 0.84, 0.216),
                6,
                align="center",
                valign="center",
                items=[
                    _i(
                        "headline",
                        slot="story.title",
                        size=116,
                        size_with={"slot": "story.hours", "size": 96},
                    ),
                    _i(
                        "flag",
                        slot="story.hours",
                        size=62,
                        shape="pennant",
                        space_before=30,
                        small_em=0.55,
                    ),
                    _i("note", slot="story.place", size=38, space_before=32),
                ],
            ),
        ],
    ),
]


def _logo(box: tuple, wide: list, tall: list, *, turn: int = 0) -> dict:
    turned = {"rotate_deg": turn} if turn else {}
    rooms = {"wide_logo_box": wide, "tall_logo_box": tall}
    return _b("logo", box, 6, slot="brand.logo", **turned, **rooms)


def _titled(box: tuple, wide: list, size: int) -> dict:
    """A product's title under a label that says something of THAT product, or is not there: v2
    drew the proposal's one tag on every product piece."""
    items = [
        _i("tag", slot="product.kicker", size=36),
        _i("headline", slot="product.title", size=size, space_before=14),
    ]
    return _b("text_stack", box, 6, align="left", valign="top", items=items, wide_logo_box=wide)


def _price(size: int, gap: int, *, with_ref: int = 0, grow_to: int = 0) -> dict:
    """A price with room for the catalog's longest one: a companion is the only layout of its
    format, so there is no other to go to. ``with_ref``: its size over a second price;
    ``grow_to``: the one of a short amount, which must stand out."""
    room: dict = {"max_chars": _WHOLE_PRICE, "max_ref_chars": 14}
    if grow_to:
        room["grow_to"] = grow_to
    if with_ref:
        room["size_with"] = {"slot": "product.price_ref", "size": with_ref}
    return _i("price", slot="product.price", size=size, space_before=gap, **room)


def _seal(box: tuple, turn: int, **moved: list) -> dict:
    return _b("stamp", box, 7, slot="product.stamp", rotate_deg=turn, max_chars=[6, 10], **moved)


def _either(box: list) -> dict[str, list]:
    """The same box without a price as without a description."""
    return {"no_price_box": box, "no_text_box": box}


def _idea(title: int, text: int, gap: int) -> list[dict]:
    """An idea has no tag, nor has a story led by a photo: only a piece that shows a product by its
    name does. «Tu almuerzo para llevar» over «Un consejo para tu casa» misleads (m-25042555)."""
    return [
        _i("headline", slot="idea.title", size=title),
        _i("body", slot="idea.text", size=text, space_before=gap),
    ]


_NOTE = _i("note", slot="idea.note", size=32, max_chars=30)

#: Focal point of a photo taller than its frame: heads and tall products are near its top.
_KEEP_TOP = [0.5, 0.2]

#: Just under the size from which a second line is drawn as an outline: over a tip it reads less.
_STORY_TITLE = OUTLINE_MIN_PX - 2

#: The owner's tip, whole: up to 120 characters. A story has no price, so ``no_price_box`` is the
#: box of a stack with a tip: without one, the story is laid out as if there was no place for it.
_TIP = _i("body", slot="story.text", size=40, space_before=16)

_V3_CHOSEN: list[dict] = [
    _variant(
        "product_hero.center",
        "4:5",
        [
            _b(
                "logo",
                (0.43, 0.03, 0.14, 0.112),
                5,
                slot="brand.logo",
                wide_logo_box=[0.25, 0.04, 0.5, 0.055],
                tall_logo_box=[0.43, 0.018, 0.14, 0.142],
            ),
            _b(
                "product",
                (0.21, 0.17, 0.58, 0.43),
                2,
                slot="product",
                fill=True,
                alone_box=[0.1, 0.165, 0.8, 0.62],
                **_either([0.14, 0.165, 0.72, 0.535]),
            ),
            _b(
                "stamp",
                (0.7, 0.45, 0.19, 0.152),
                4,
                slot="product.stamp",
                rotate_deg=-8,
                max_chars=[6, 10],
                alone_box=[0.77, 0.62, 0.19, 0.152],
                **_either([0.77, 0.53, 0.19, 0.152]),
            ),
            _b(
                "text_stack",
                (0.1, 0.632, 0.8, 0.353),
                5,
                align="center",
                valign="top",
                alone_box=[0.1, 0.8, 0.8, 0.185],
                **_either([0.1, 0.715, 0.8, 0.27]),
                items=[
                    _i("headline", slot="product.title", size=96),
                    _i("body", slot="product.description", size=40, space_before=18),
                    _i(
                        "price",
                        slot="product.price",
                        size=72,
                        space_before=22,
                        max_chars=_WHOLE_PRICE,
                        max_ref_chars=14,
                    ),
                ],
            ),
        ],
    ),
    _variant(
        "product_hero.side",
        "4:5",
        [
            _b(
                "glow",
                (0.38, 0.27, 0.76, 0.6),
                1,
                colors=["accent"],
                alone_box=[-0.1, 0.24, 1.2, 0.74],
                wide_photo_box=[-0.1, 0.45, 1.2, 0.6],
                **_either([0.36, 0.27, 0.74, 0.7]),
            ),
            _b(
                "product",
                (0.47, 0.335, 0.6, 0.46),
                3,
                slot="product",
                alone_box=[0.06, 0.325, 0.88, 0.555],
                wide_photo_box=[0.06, 0.575, 0.88, 0.31],  # beside its texts it came out small
                **_either([0.445, 0.335, 0.53, 0.53]),
            ),
            _logo((0.81, 0.035, 0.13, 0.104), [0.06, 0.022, 0.5, 0.045], [0.81, 0.035, 0.13, 0.2]),
            _titled((0.06, 0.05, 0.73, 0.26), [0.06, 0.09, 0.73, 0.235], 128),
            _seal(
                (0.79, 0.742, 0.19, 0.152),
                10,
                alone_box=[0.79, 0.735, 0.19, 0.152],
                wide_photo_box=[0.79, 0.735, 0.19, 0.152],
                **_either([0.1, 0.735, 0.19, 0.152]),
            ),
            _b(
                "text_stack",
                (0.06, 0.335, 0.38, 0.48),
                6,
                wide_photo_box=[0.06, 0.325, 0.88, 0.225],
                **_either([0.06, 0.335, 0.375, 0.38]),
                align="left",
                valign="center",
                items=[
                    _i("body", slot="product.description", size=40),
                    _i(
                        "price",
                        slot="product.price",
                        size=92,
                        space_before=30,
                        ref_below=True,
                        max_chars=9,
                        max_ref_chars=10,
                    ),
                ],
            ),
            _b(
                "sparkle",
                (0.33, 0.835, 0.05, 0.04),
                4,
                alone_box=[0.06, 0.33, 0.07, 0.056],
                wide_photo_box=[0.89, 0.5, 0.05, 0.04],
            ),
            _b("ticker", (0, 0.905, 1, 0.062), 8, slot="ticker"),
        ],
    ),
    _variant(
        "product_hero.title_top",
        "4:5",
        [
            _logo(
                (0.055, 0.045, 0.13, 0.104),
                [0.06, 0.02, 0.5, 0.045],
                [0.06, 0.045, 0.12, 0.2],
                turn=-6,
            ),
            _titled((0.225, 0.04, 0.73, 0.245), [0.06, 0.085, 0.88, 0.2], 112),
            _b(
                "product",
                (0.19, 0.292, 0.58, 0.362),
                2,
                slot="product",
                fill=True,
                alone_box=[0.08, 0.3, 0.84, 0.6],
                no_price_box=[0.14, 0.29, 0.72, 0.512],
                no_text_box=[0.14, 0.2885, 0.72, 0.5125],
            ),
            _seal(
                (0.765, 0.525, 0.19, 0.152),
                12,
                alone_box=[0.79, 0.76, 0.19, 0.152],
                no_price_box=[0.79, 0.65, 0.19, 0.152],
                no_text_box=[0.79, 0.643, 0.19, 0.152],
            ),
            _b(
                "sparkle",
                (0.08, 0.4, 0.06, 0.048),
                4,
                alone_box=[0.79, 0.25, 0.045, 0.036],
                **_either([0.05, 0.4, 0.06, 0.048]),
            ),
            _b(
                "sparkle",
                (0.86, 0.38, 0.07, 0.056),
                4,
                alone_box=[0.87, 0.2, 0.07, 0.056],
                **_either([0.88, 0.35, 0.07, 0.056]),
            ),
            _b(
                "text_stack",
                (0.08, 0.685, 0.84, 0.232),
                6,
                no_price_box=[0.05, 0.814, 0.9, 0.103],
                # a flag or a ticket tilts past this box, and the ribbon starts at 0.925
                no_text_box=[0.08, 0.8015, 0.84, 0.1155],
                align="center",
                valign="center",
                items=[
                    _i("body", slot="product.description", size=40, max_chars=80),
                    _price(72, 14, with_ref=56, grow_to=124),
                ],
            ),
            _b("ticker", (0, 0.925, 1, 0.06), 8, slot="ticker"),
        ],
    ),
    _variant(
        "story.full_photo",
        "9:16",
        [
            _b(
                "photo",
                (0, 0.485, 1, 0.515),
                1,
                slot="story.photo",
                focus=_KEEP_TOP,
                saturate=1.1,
                text_over=True,
                veil=_veil(
                    ("background", 0, 0),
                    ("background", 0, 38),
                    ("background", 1, 48.5),
                    ("background", 0.92, 49.5),
                    ("background", 0, 54),
                    ("background", 0, 100),
                ),
            ),
            _logo((0.07, 0.146, 0.17, 0.096), [0.07, 0.15, 0.5, 0.055], [0.07, 0.146, 0.14, 0.105]),
            _b(
                "text_stack",
                (0.07, 0.25, 0.86, 0.23),
                6,
                align="left",
                valign="center",
                no_price_box=[0.07, 0.25, 0.86, 0.228],  # the ribbon starts at 0.505
                items=[
                    _i("headline", slot="story.title", size=_STORY_TITLE),
                    _TIP,
                    _i(
                        "flag",
                        slot="story.hours",
                        size=64,
                        shape="double",
                        space_before=22,
                        small_em=0.55,
                    ),
                    _i("note", slot="story.place", size=38, space_before=18),
                ],
            ),
            _b("ticker", (0, 0.505, 1, 0.036), 6, slot="story.ticker"),
        ],
    ),
    _variant(
        "story.half_photo",
        "9:16",
        [
            _b("photo", (0, 0.515, 1, 0.485), 1, slot="story.photo", focus=_KEEP_TOP),
            _logo(
                (0.415, 0.146, 0.17, 0.096), [0.25, 0.15, 0.5, 0.055], [0.43, 0.146, 0.14, 0.105]
            ),
            _b(
                "text_stack",
                (0.08, 0.256, 0.84, 0.244),
                6,
                align="center",
                valign="center",
                no_price_box=[0.08, 0.252, 0.84, 0.24],
                items=[
                    _i("headline", slot="story.title", size=_STORY_TITLE),
                    _TIP,
                    _i(
                        "flag",
                        slot="story.hours",
                        size=70,
                        shape="rect",
                        space_before=22,
                        small_em=0.55,
                    ),
                    _i("note", slot="story.place", size=38, space_before=18),
                ],
            ),
        ],
    ),
    _variant(
        "story.framed_photo",
        "9:16",
        [
            _logo((0.435, 0.146, 0.13, 0.073), [0.25, 0.148, 0.5, 0.05], [0.43, 0.146, 0.14, 0.09]),
            _b(
                "text_stack",
                (0.08, 0.24, 0.84, 0.25),
                6,
                align="center",
                valign="center",
                no_price_box=[0.08, 0.24, 0.84, 0.246],
                items=[
                    _i("headline", slot="story.title", size=_STORY_TITLE),
                    _TIP,
                    _i(
                        "flag",
                        slot="story.hours",
                        size=62,
                        shape="pennant",
                        space_before=22,
                        small_em=0.55,
                    ),
                    _i("note", slot="story.place", size=38, space_before=18),
                ],
            ),
            _b(
                "photo",
                (0.1, 0.52, 0.8, 0.385),
                2,
                slot="story.photo",
                focus=_KEEP_TOP,
                framed=True,
                rotate_deg=-3,
            ),
            _b("sparkle", (0.88, 0.485, 0.07, 0.04), 4),
            _b("sparkle", (0.05, 0.9, 0.07, 0.04), 4),
        ],
    ),
]
_V3: list[dict] = [{v["id"]: v for v in _V3_CHOSEN}.get(v["id"], v) for v in _V2]

#: What comes with each choice (m-25382506): the formats and topics no proposal names.
_V3_COMPANIONS: list[dict] = [
    _companion(
        "product_square.side",
        "1:1",
        [
            _b(
                "glow",
                (0.4, 0.26, 0.76, 0.6),
                1,
                colors=["accent"],
                alone_box=[-0.05, 0.25, 1.1, 0.75],
                **_either([0.36, 0.26, 0.76, 0.74]),
            ),
            _b(
                "product",
                (0.46, 0.335, 0.56, 0.38),
                3,
                slot="product",
                alone_box=[0.06, 0.345, 0.88, 0.545],
                **_either([0.445, 0.34, 0.53, 0.56]),
            ),
            _logo((0.81, 0.04, 0.13, 0.13), [0.06, 0.028, 0.5, 0.056], [0.81, 0.04, 0.13, 0.25]),
            _titled((0.06, 0.045, 0.73, 0.29), [0.06, 0.098, 0.73, 0.237], 94),
            _b(
                "text_stack",
                (0.06, 0.34, 0.38, 0.178),
                6,
                no_price_box=[0.06, 0.34, 0.375, 0.34],
                align="left",
                valign="center",
                items=[_i("body", slot="product.description", size=40)],
            ),
            _seal(
                (0.1, 0.536, 0.19, 0.19),
                -8,
                alone_box=[0.05, 0.69, 0.19, 0.19],
                **_either([0.1, 0.7, 0.19, 0.19]),
            ),
            _b(
                "text_stack",
                (0.06, 0.735, 0.88, 0.17),
                6,
                no_text_box=[0.06, 0.34, 0.375, 0.34],
                align="left",
                valign="center",
                items=[_price(74, 0, with_ref=50, grow_to=116)],
            ),
            _b("ticker", (0, 0.915, 1, 0.065), 8, slot="ticker"),
        ],
    ),
    _companion(
        "product_square.center",
        "1:1",
        [
            _logo((0.43, 0.025, 0.14, 0.14), [0.25, 0.05, 0.5, 0.062], [0.43, 0.012, 0.14, 0.16]),
            _b(
                "product",
                (0.2, 0.18, 0.6, 0.385),
                2,
                slot="product",
                fill=True,
                alone_box=[0.1, 0.182, 0.8, 0.62],
                **_either([0.14, 0.182, 0.72, 0.525]),
            ),
            _seal(
                (0.74, 0.368, 0.19, 0.19),
                -8,
                alone_box=[0.77, 0.6, 0.19, 0.19],
                **_either([0.77, 0.51, 0.19, 0.19]),
            ),
            _b(
                "sparkle",
                (0.1, 0.26, 0.07, 0.07),
                4,
                alone_box=[0.04, 0.26, 0.07, 0.07],
                **_either([0.05, 0.26, 0.07, 0.07]),
            ),
            _b(
                "sparkle",
                (0.86, 0.2, 0.06, 0.06),
                4,
                alone_box=[0.91, 0.2, 0.06, 0.06],
                **_either([0.89, 0.2, 0.06, 0.06]),
            ),
            _b(
                "text_stack",
                (0.08, 0.574, 0.84, 0.411),
                6,
                alone_box=[0.08, 0.82, 0.84, 0.165],
                **_either([0.08, 0.72, 0.84, 0.265]),
                align="center",
                valign="center",
                items=[
                    _i("headline", slot="product.title", size=80),
                    _i("body", slot="product.description", size=40, max_chars=80, space_before=20),
                    _price(68, 16),
                ],
            ),
        ],
    ),
    _companion(
        "product_square.title_top",
        "1:1",
        [
            _logo(
                (0.055, 0.05, 0.13, 0.13),
                [0.06, 0.024, 0.5, 0.054],
                [0.06, 0.05, 0.12, 0.24],
                turn=-6,
            ),
            _titled((0.225, 0.045, 0.73, 0.265), [0.06, 0.095, 0.88, 0.225], 96),
            _b(
                "product",
                (0.205, 0.325, 0.53, 0.35),
                2,
                slot="product",
                fill=True,
                alone_box=[0.08, 0.33, 0.84, 0.63],
                no_price_box=[0.14, 0.33, 0.72, 0.51],
                no_text_box=[0.14, 0.33, 0.72, 0.5],
            ),
            _seal(
                (0.8, 0.505, 0.19, 0.19),
                12,
                alone_box=[0.79, 0.78, 0.19, 0.19],
                **_either([0.79, 0.64, 0.19, 0.19]),
            ),
            _b(
                "sparkle",
                (0.09, 0.42, 0.07, 0.07),
                4,
                alone_box=[0.79, 0.27, 0.045, 0.045],
                **_either([0.05, 0.42, 0.07, 0.07]),
            ),
            _b(
                "sparkle",
                (0.85, 0.38, 0.07, 0.07),
                4,
                alone_box=[0.87, 0.21, 0.07, 0.07],
                **_either([0.88, 0.38, 0.07, 0.07]),
            ),
            _b(
                "text_stack",
                (0.08, 0.698, 0.84, 0.285),
                6,
                no_price_box=[0.05, 0.858, 0.9, 0.127],
                no_text_box=[0.08, 0.838, 0.84, 0.147],
                align="center",
                valign="center",
                items=[
                    _i("body", slot="product.description", size=40, max_chars=72),
                    _price(68, 14, with_ref=52, grow_to=116),
                ],
            ),
        ],
    ),
    _companion(
        "product_story.side",
        "9:16",
        [
            _b(
                "glow",
                (0.1, 0.42, 1.1, 0.55),
                1,
                colors=["accent"],
                alone_box=[-0.15, 0.3, 1.3, 0.65],
            ),
            _b(
                "product",
                (0.17, 0.54, 0.88, 0.365),
                3,
                slot="product",
                fill=True,
                alone_box=[0.06, 0.345, 0.88, 0.56],
            ),
            _logo((0.78, 0.15, 0.15, 0.084), [0.07, 0.15, 0.5, 0.045], [0.79, 0.15, 0.14, 0.105]),
            _titled((0.07, 0.156, 0.69, 0.172), [0.07, 0.2, 0.86, 0.128], 108),
            _b(
                "text_stack",
                (0.07, 0.333, 0.86, 0.18),
                6,
                align="left",
                valign="center",
                rise=True,
                items=[
                    _i("body", slot="product.description", size=40, max_chars=72),
                    _price(80, 18, with_ref=54, grow_to=124),
                ],
            ),
            _seal((0.04, 0.525, 0.19, 0.107), -10, alone_box=[0.05, 0.66, 0.19, 0.107]),
            _b("sparkle", (0.07, 0.86, 0.08, 0.045), 4, alone_box=[0.84, 0.295, 0.08, 0.045]),
        ],
    ),
    _companion(
        "product_story.center",
        "9:16",
        [
            _logo((0.43, 0.146, 0.14, 0.079), [0.25, 0.16, 0.5, 0.05], [0.43, 0.143, 0.14, 0.105]),
            _b(
                "text_stack",
                (0.08, 0.255, 0.84, 0.235),
                6,
                align="center",
                valign="center",
                items=[
                    _i("headline", slot="product.title", size=92),
                    _i("body", slot="product.description", size=40, max_chars=80, space_before=22),
                    _price(76, 20),
                ],
            ),
            _b("product", (0.08, 0.515, 0.84, 0.39), 2, slot="product", fill=True),
            _seal((0.78, 0.505, 0.19, 0.107), -8),
            _b("sparkle", (0.05, 0.5, 0.07, 0.04), 4),
            _b("sparkle", (0.87, 0.9, 0.07, 0.04), 4),
        ],
    ),
    _companion(
        "product_story.title_top",
        "9:16",
        [
            _logo(
                (0.07, 0.152, 0.15, 0.084),
                [0.07, 0.15, 0.5, 0.045],
                [0.07, 0.15, 0.14, 0.105],
                turn=-6,
            ),
            _titled((0.25, 0.156, 0.68, 0.17), [0.07, 0.197, 0.86, 0.129], 102),
            _b(
                "text_stack",
                (0.08, 0.33, 0.84, 0.197),
                6,
                align="center",
                valign="center",
                rise=True,
                items=[
                    _i("body", slot="product.description", size=40, max_chars=72),
                    _price(76, 16, with_ref=50, grow_to=124),
                ],
            ),
            _b(
                "product",
                (0.08, 0.543, 0.84, 0.362),
                2,
                slot="product",
                fill=True,
                alone_box=[0.08, 0.345, 0.84, 0.56],
            ),
            _seal((0.78, 0.529, 0.19, 0.107), 12, alone_box=[0.78, 0.66, 0.19, 0.107]),
            _b("sparkle", (0.05, 0.525, 0.07, 0.04), 4, alone_box=[0.79, 0.3, 0.045, 0.025]),
            _b("sparkle", (0.87, 0.9, 0.07, 0.04), 4, alone_box=[0.87, 0.265, 0.07, 0.04]),
        ],
    ),
    _companion(
        "idea.side",
        "4:5",
        [
            _b("sun", (0.64, 0.775, 0.62, 0.496), 0, colors=["pop", "pop"]),
            _logo((0.08, 0.05, 0.17, 0.136), [0.08, 0.07, 0.5, 0.075], [0.08, 0.025, 0.16, 0.175]),
            _b("sparkle", (0.83, 0.07, 0.09, 0.072), 4),
            _b(
                "text_stack",
                (0.08, 0.225, 0.84, 0.53),
                6,
                align="left",
                valign="center",
                items=_idea(160, 46, 34),
            ),
            _b(
                "text_stack",
                (0.08, 0.765, 0.55, 0.14),
                6,
                align="left",
                valign="center",
                items=[_NOTE],
            ),
            _b("ticker", (0, 0.913, 1, 0.06), 8, slot="ticker"),
        ],
    ),
    _companion(
        "idea.center",
        "4:5",
        [
            _b("sun", (0.74, -0.13, 0.44, 0.352), 0, colors=["pop", "pop"]),
            _b("sun", (-0.18, 0.79, 0.44, 0.352), 0, colors=["pop", "pop"]),
            _logo((0.41, 0.045, 0.18, 0.144), [0.23, 0.08, 0.48, 0.07], [0.42, 0.02, 0.16, 0.18]),
            _b("sparkle", (0.1, 0.12, 0.08, 0.064), 4),
            _b("sparkle", (0.82, 0.84, 0.08, 0.064), 4),
            _b(
                "text_stack",
                (0.08, 0.225, 0.84, 0.55),
                6,
                align="center",
                valign="center",
                items=_idea(150, 46, 34),
            ),
            _b(
                "text_stack",
                (0.27, 0.81, 0.52, 0.14),
                6,
                align="center",
                valign="center",
                items=[_NOTE],
            ),
        ],
    ),
    _companion(
        "idea.title_top",
        "4:5",
        [
            _logo(
                (0.07, 0.045, 0.15, 0.12),
                [0.07, 0.06, 0.5, 0.07],
                [0.07, 0.025, 0.15, 0.165],
                turn=-6,
            ),
            _b("sparkle", (0.84, 0.06, 0.09, 0.072), 4),
            _b(
                "text_stack",
                (0.07, 0.205, 0.86, 0.59),
                6,
                align="left",
                valign="center",
                items=[*_idea(164, 46, 30), {**_NOTE, "space_before": 30}],
            ),
            _b("ticker", (-0.05, 0.865, 1.1, 0.064), 8, slot="ticker", rotate_deg=-3),
        ],
    ),
    _companion(
        "idea_square.side",
        "1:1",
        [
            _b("sun", (0.66, 0.775, 0.56, 0.56), 0, colors=["pop", "pop"]),
            _logo((0.07, 0.045, 0.14, 0.14), [0.07, 0.07, 0.5, 0.08], [0.07, 0.025, 0.13, 0.18]),
            _b("sparkle", (0.85, 0.06, 0.08, 0.08), 4),
            _b(
                "text_stack",
                (0.07, 0.21, 0.86, 0.535),
                6,
                align="left",
                valign="center",
                items=_idea(130, 42, 26),
            ),
            _b(
                "text_stack",
                (0.07, 0.755, 0.57, 0.15),
                6,
                align="left",
                valign="center",
                items=[_NOTE],
            ),
            _b("ticker", (0, 0.915, 1, 0.065), 8, slot="ticker"),
        ],
    ),
    _companion(
        "idea_square.center",
        "1:1",
        [
            _b("sun", (0.78, -0.16, 0.4, 0.4), 0, colors=["pop", "pop"]),
            _b("sun", (-0.18, 0.79, 0.4, 0.4), 0, colors=["pop", "pop"]),
            _logo((0.425, 0.04, 0.15, 0.15), [0.25, 0.08, 0.5, 0.08], [0.43, 0.02, 0.14, 0.18]),
            _b("sparkle", (0.1, 0.1, 0.08, 0.08), 4),
            _b("sparkle", (0.84, 0.84, 0.07, 0.07), 4),
            _b(
                "text_stack",
                (0.08, 0.215, 0.84, 0.56),
                6,
                align="center",
                valign="center",
                items=_idea(126, 42, 28),
            ),
            _b(
                "text_stack",
                (0.235, 0.805, 0.55, 0.16),
                6,
                align="center",
                valign="center",
                items=[_NOTE],
            ),
        ],
    ),
    _companion(
        "idea_square.title_top",
        "1:1",
        [
            _logo(
                (0.07, 0.045, 0.13, 0.13),
                [0.07, 0.06, 0.5, 0.08],
                [0.07, 0.025, 0.13, 0.165],
                turn=-6,
            ),
            _b("sparkle", (0.85, 0.06, 0.08, 0.08), 4),
            _b(
                "text_stack",
                (0.07, 0.2, 0.86, 0.6),
                6,
                align="left",
                valign="center",
                items=[*_idea(124, 40, 22), {**_NOTE, "space_before": 22}],
            ),
            _b("ticker", (-0.05, 0.865, 1.1, 0.068), 8, slot="ticker", rotate_deg=-3),
        ],
    ),
    _companion(
        "idea_photo.full_photo",
        "4:5",
        [
            _b(
                "photo",
                (0, 0, 1, 0.72),
                1,
                slot="idea.photo",
                focus=_KEEP_TOP,
                text_over=True,
                veil=_veil(
                    ("shadow", 0.45, 0),
                    ("shadow", 0, 14),
                    ("background", 0, 38),
                    ("background", 0.92, 54),
                    ("background", 1, 64),
                    ("background", 1, 100),
                ),
            ),
            _logo((0.06, 0.045, 0.16, 0.128), [0.06, 0.05, 0.5, 0.065], [0.06, 0.04, 0.14, 0.19]),
            _b(
                "text_stack",
                (0.06, 0.555, 0.88, 0.395),
                6,
                align="left",
                valign="center",
                items=_idea(108, 42, 24),
            ),
        ],
    ),
    _companion(
        "idea_photo.half_photo",
        "4:5",
        [
            _b(
                "photo",
                (0, 0, 1, 0.58),
                1,
                slot="idea.photo",
                focus=_KEEP_TOP,
                text_over=True,
                veil=_veil(
                    ("background", 0, 0),
                    ("background", 0, 40),
                    ("background", 0.92, 54),
                    ("background", 1, 58),
                    ("background", 1, 100),
                ),
            ),
            _logo((0.06, 0.045, 0.16, 0.128), [0.06, 0.05, 0.5, 0.065], [0.06, 0.04, 0.14, 0.19]),
            _b(
                "text_stack",
                (0.08, 0.55, 0.84, 0.405),
                6,
                align="center",
                valign="center",
                items=_idea(110, 42, 26),
            ),
        ],
    ),
    _companion(
        "idea_photo.framed_photo",
        "4:5",
        [
            _logo((0.43, 0.025, 0.14, 0.112), [0.25, 0.045, 0.5, 0.065], [0.44, 0.015, 0.12, 0.13]),
            _b(
                "photo",
                (0.16, 0.165, 0.68, 0.395),
                2,
                slot="idea.photo",
                focus=_KEEP_TOP,
                framed=True,
                rotate_deg=-3,
            ),
            _b("sparkle", (0.88, 0.13, 0.07, 0.056), 4),
            _b("sparkle", (0.06, 0.515, 0.07, 0.056), 4),
            _b(
                "text_stack",
                (0.08, 0.6, 0.84, 0.365),
                6,
                align="center",
                valign="center",
                items=_idea(108, 42, 24),
            ),
        ],
    ),
    _companion(
        "idea_photo_square.full_photo",
        "1:1",
        [
            _b(
                "photo",
                (0, 0, 1, 0.67),
                1,
                slot="idea.photo",
                focus=_KEEP_TOP,
                text_over=True,
                veil=_veil(
                    ("shadow", 0.45, 0),
                    ("shadow", 0, 14),
                    ("background", 0, 36),
                    ("background", 0.92, 52),
                    ("background", 1, 60),
                    ("background", 1, 100),
                ),
            ),
            _logo((0.055, 0.05, 0.14, 0.14), [0.055, 0.05, 0.48, 0.075], [0.055, 0.045, 0.12, 0.2]),
            _b(
                "text_stack",
                (0.055, 0.53, 0.89, 0.43),
                6,
                align="left",
                valign="center",
                items=_idea(92, 40, 18),
            ),
        ],
    ),
    _companion(
        "idea_photo_square.half_photo",
        "1:1",
        [
            _b(
                "photo",
                (0, 0, 1, 0.54),
                1,
                slot="idea.photo",
                focus=_KEEP_TOP,
                text_over=True,
                veil=_veil(
                    ("background", 0, 0),
                    ("background", 0, 34),
                    ("background", 0.92, 50),
                    ("background", 1, 54),
                    ("background", 1, 100),
                ),
            ),
            _logo((0.055, 0.05, 0.14, 0.14), [0.055, 0.05, 0.48, 0.075], [0.055, 0.045, 0.12, 0.2]),
            _b(
                "text_stack",
                (0.07, 0.51, 0.86, 0.45),
                6,
                align="center",
                valign="center",
                items=_idea(94, 40, 20),
            ),
        ],
    ),
    _companion(
        "idea_photo_square.framed_photo",
        "1:1",
        [
            _logo((0.045, 0.045, 0.14, 0.14), [0.25, 0.035, 0.5, 0.075], [0.045, 0.045, 0.11, 0.2]),
            _b(
                "photo",
                (0.215, 0.06, 0.73, 0.425),
                2,
                slot="idea.photo",
                focus=_KEEP_TOP,
                framed=True,
                rotate_deg=-3,
                wide_logo_box=[0.1, 0.15, 0.8, 0.34],
            ),
            _b("sparkle", (0.07, 0.4, 0.08, 0.08), 4),
            _b(
                "text_stack",
                (0.07, 0.545, 0.86, 0.425),
                6,
                align="center",
                valign="center",
                items=_idea(90, 40, 20),
            ),
        ],
    ),
]

_V2_LIBRARY: dict = {
    "fonts_version": 1,
    "min_text_scale": 0.85,
    "legibility": {
        "min_text_px": 30,
        "logo_backing": True,
        "contain_cutout": True,
        "contain_logo": True,
        "balance_title": True,
        "flat_dark_text": True,
        "outline_min_px": OUTLINE_MIN_PX,
        "outline_min_contrast": OUTLINE_MIN_CONTRAST,
    },
    "layout": {
        "text_on_logo": 0.005,
        "text_on_product": 0.003,
        "crossed_text": 0.005,
        "stamp_on_product": 0.08,
        "hidden_cutout": 0.01,
        "clear_photo": 0.45,
        "title_contrast": 3.0,
        "text_contrast": 4.5,
        "story_safe_y": list(_SAFE_Y),
    },
    "variants": _V2,
}

#: Everything of a version but its number and its geometry.
_LIBRARIES: dict[int, dict] = {
    1: {"fonts_version": 1, "min_text_scale": 0.85, "variants": _V1},
    2: _V2_LIBRARY,
    3: {
        **_V2_LIBRARY,
        "legibility": {
            **_V2_LIBRARY["legibility"],
            "whole_photo": True,
            "title_lines": 4,
            "min_title_px": 44,
            "clean_title_shadow": True,
            "min_body_px": 38,
            "min_code_px": 34,
            "digit_air": 0.03,
            "clean_ground": True,
            "quiet_dots": True,
            "logo_ink": True,
            "clean_price": True,
            "clean_frame": True,
        },
        "variants": _V3,
        "companions": _V3_COMPANIONS,
    },
}


def build(version: int = LIBRARY_VERSION) -> str:
    """The exact text of the library file for ``version``."""
    if version not in _LIBRARIES:
        raise ValueError(f"unknown library version {version}")
    library = {"library_version": version, **_LIBRARIES[version]}
    return json.dumps(library, ensure_ascii=False, indent=1) + "\n"


def write(version: int = LIBRARY_VERSION, folder: Path = HERE) -> Path:
    path = folder / f"recipe_library.v{version}.json"
    text = build(version)
    if path.exists() and path.read_text(encoding="utf-8") != text:
        raise FileExistsError(f"{path.name} is published: add a new version instead")
    path.write_text(text, encoding="utf-8")
    return path


if __name__ == "__main__":  # pragma: no cover
    print(f"wrote {write()}")
