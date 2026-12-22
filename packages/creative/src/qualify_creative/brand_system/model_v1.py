"""Schema ``v1``: the CONSTRAINED proposal an AI may write (ADR 52 §2.2, spike SISVIS-002).

The team keeps everything that can break a piece:

- geometry is the versioned library (``recipe_library.vN.json``): a proposal picks ONE variant id
  per piece type;
- colours: hex only in the role palette; every component colour is a role;
- typography: a family from the closed list (``fonts.vN.json``) and one of its weights;
- background: one of the team's variants + bounded parameters;
- copy: a voice line, one short tag per piece type and up to 3 ticker phrases. Product names,
  prices, descriptions, hours, address and photos come from the business data at compose time.

This module is the shape only. What depends on a library version or on the brand's data (closed
font list, recipe ids and formats, contrast, facts in the copy) lives in ``validator``.
"""

from __future__ import annotations

from typing import Annotated, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, model_validator

from qualify_creative.brand_system.ported_v0 import AssetRef, ColorRole

Hex = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]
ShortCopy = Annotated[str, Field(min_length=2, max_length=26)]
Piece = Literal["product_hero", "product_alt", "hours", "story"]

#: piece -> (kind of library variant it takes, format it is drawn in).
PIECES: dict[str, tuple[str, str]] = {
    "product_hero": ("product_hero", "4:5"),
    "product_alt": ("product_hero", "4:5"),
    "hours": ("hours", "4:5"),
    "story": ("story", "9:16"),
}
#: ``hours`` is only drawn when the business stored its hours.
REQUIRED_PIECES = tuple(p for p in get_args(Piece) if p != "hours")

BackgroundVariant = Literal[
    "solid",
    "gradient",
    "rays",
    "rays_rings",
    "rings",
    "dots",
    "stripes",
    "grid",
    "waves",
    "blobs",
    "confetti",
    "pattern",
]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Colors(_Strict):
    background: Hex
    background_alt: Hex
    surface: Hex
    on_surface: Hex
    ink: Hex
    accent: Hex
    on_accent: Hex
    shadow: Hex
    pop: Hex


class Face(_Strict):
    family: str
    weight: int = Field(ge=100, le=900)
    letter_spacing_em: float = Field(default=0.0, ge=-0.08, le=0.2)
    uppercase: bool = False


class Typography(_Strict):
    display: Face
    body: Face
    label: Face


class BackgroundChoice(_Strict):
    variant: BackgroundVariant
    color: ColorRole = "pop"
    opacity: float = Field(default=0.25, ge=0.05, le=0.6)
    scale: float = Field(default=1.0, ge=0.5, le=2.0)
    angle_deg: float = Field(default=0.0, ge=-45, le=45)
    image: AssetRef | None = Field(
        default=None, description="pattern only: the brand's pattern; without it, dots."
    )


class Shapes(_Strict):
    radius_px: int = Field(default=24, ge=0, le=60)
    tilt_deg: float = Field(default=-2.0, ge=-6, le=6)
    shadow: Literal["hard", "soft", "none"] = "hard"
    shadow_offset_px: int = Field(default=8, ge=0, le=16)


class Tag(_Strict):
    variant: Literal["tilted_block", "pill", "outline", "underline", "plain"]
    fill: ColorRole = "accent"
    ink: ColorRole = "on_accent"


class Headline(_Strict):
    variant: Literal["two_tone_stacked", "single_color", "outline_second", "highlight_second"]
    split: Literal["first_word", "last_word", "none"] = "first_word"
    first_color: ColorRole = "ink"
    second_color: ColorRole = "accent"
    shadow: bool = True


class Price(_Strict):
    """How the catalog's price looks: the style's own component, or ``plain`` (a text line).

    There is no field for the value: it only ever arrives through the recipe's price slot.
    """

    variant: Literal["flag", "badge", "circle", "ticket", "plain"]
    fill: ColorRole = "accent"
    ink: ColorRole = "on_accent"
    show_code: bool = True


class Stamp(_Strict):
    variant: Literal["circle_ring", "starburst", "scallop", "none"]
    fill: ColorRole = "surface"
    ink: ColorRole = "background"
    ring: ColorRole = "accent"


class Ticker(_Strict):
    enabled: bool = True
    fill: ColorRole = "accent"
    ink: ColorRole = "background"


class ProductFrame(_Strict):
    variant: Literal["cutout_glow", "cutout_sun", "disc", "arch", "rounded", "blob"]
    ring: ColorRole = "surface"
    glow: ColorRole = "accent"


class Card(_Strict):
    variant: Literal["card", "chip", "outline", "plain"] = "chip"
    fill: ColorRole = "surface"
    ink: ColorRole = "on_surface"


class Logo(_Strict):
    variant: Literal["plain", "on_badge"] = "plain"
    badge: ColorRole = "surface"


class Sparkle(_Strict):
    enabled: bool = True
    color: ColorRole = "surface"


class Components(_Strict):
    tag: Tag
    headline: Headline
    price: Price
    stamp: Stamp
    ticker: Ticker
    product_frame: ProductFrame
    info_card: Card = Field(default_factory=Card)
    logo: Logo = Field(default_factory=Logo)
    sparkle: Sparkle = Field(default_factory=Sparkle)


class Tone(_Strict):
    voice: str = Field(min_length=10, max_length=160)
    tags: dict[Piece, ShortCopy]
    ticker: list[Annotated[str, Field(min_length=2, max_length=28)]] = Field(
        default_factory=list, max_length=3
    )


class ProposalV1(_Strict):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{2,50}$")
    name: str = Field(min_length=3, max_length=32)
    style_family: str = Field(min_length=3, max_length=60)
    rationale: str = Field(min_length=20, max_length=400)
    colors: Colors
    typography: Typography
    background: BackgroundChoice
    shapes: Shapes = Field(default_factory=Shapes)
    components: Components
    tone: Tone
    recipes: dict[Piece, str]

    @model_validator(mode="after")
    def _required_pieces(self) -> ProposalV1:
        missing = [p for p in REQUIRED_PIECES if p not in self.recipes]
        if missing:
            raise ValueError(f"recipes missing: {', '.join(missing)}")
        return self
