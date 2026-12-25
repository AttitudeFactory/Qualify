"""Schema ``ported_v0``: a whole drawable style, its own geometry included (ADR 52 §2.2).

Two producers: a style ported by hand (loaded by an admin command) and ``compile_to_v0``, which
turns an AI proposal plus the recipe library into this shape. It is what ``brand_still`` draws,
so ``ported_v0.schema.json`` (see ``schema``) is what the render service validates its props
against. Every asset is an ``asset://<id>`` of the brand; there are no paths or URLs.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

HEX = r"^#[0-9a-fA-F]{6}$"
Hex = Annotated[str, Field(pattern=HEX)]
ColorRole = Literal[
    "background",
    "background_alt",
    "surface",
    "on_surface",
    "ink",
    "accent",
    "on_accent",
    "shadow",
    "pop",
]
Format = Literal["4:5", "1:1", "9:16"]
ASSET_PREFIX = "asset://"
AssetRef = Annotated[str, Field(pattern=r"^asset://[A-Za-z0-9][A-Za-z0-9_-]*$")]
# A colour is a role of the system or, where a ported brand uses a one-off tone, a literal hex.
ColorRef = ColorRole | Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?$")]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Colors(_Strict):
    """Colour ROLES, not a palette: every component paints with a role."""

    background: Hex = Field(description="Main canvas colour.")
    background_alt: Hex = Field(description="Second background tone (glow centre, gradient end).")
    surface: Hex = Field(description="Cards, stamps, chips.")
    on_surface: Hex = Field(description="Text on surface.")
    ink: Hex = Field(description="Text directly on the background.")
    accent: Hex = Field(description="Highlight: second headline line, price flag, tag.")
    on_accent: Hex = Field(description="Text on accent.")
    shadow: Hex = Field(description="Hard/soft shadow colour.")
    pop: Hex = Field(description="Secondary colour for decorations (rays, dots, sun).")
    background_edge: Hex | None = Field(default=None, description="Third stop of a radial base.")
    shadow_deep: Hex | None = Field(
        default=None, description="Blurred shadows (defaults to shadow)."
    )


class TypeFace(_Strict):
    family: str = Field(description="Google Fonts family name, exactly as in the catalogue.")
    weight: int = Field(ge=100, le=900)
    letter_spacing_em: float = Field(default=0.0, ge=-0.12, le=0.3)
    line_height: float = Field(default=1.0, ge=0.8, le=1.6)
    uppercase: bool = False
    src: AssetRef | None = Field(
        default=None, description="Brand font file used instead of the closed list."
    )


class Typography(_Strict):
    display: TypeFace = Field(description="Headlines and prices.")
    body: TypeFace = Field(description="Descriptions, addresses.")
    label: TypeFace = Field(description="Tags, small caps labels, ticker.")


BackgroundKind = Literal[
    "rays",
    "rings",
    "dots",
    "stripes",
    "grid",
    "waves",
    "pattern_image",
    "blobs",
    "grain",
    "confetti",
]


class BackgroundLayer(_Strict):
    kind: BackgroundKind
    color: ColorRef = "pop"
    opacity: float = Field(default=0.3, ge=0.0, le=1.0)
    scale: float = Field(default=1.0, ge=0.2, le=5.0, description="Size multiplier of the motif.")
    angle_deg: float = Field(default=0.0, ge=-180, le=180)
    center: tuple[float, float] = Field(
        default=(0.5, 0.42), description="rays/rings/blobs centre, canvas fractions."
    )
    image: AssetRef | None = Field(default=None, description="pattern_image only.")


class Background(_Strict):
    base: Literal["solid", "radial", "linear"] = "radial"
    layers: list[BackgroundLayer] = Field(default_factory=list, max_length=4)


class Shapes(_Strict):
    radius_px: int = Field(default=24, ge=0, le=80, description="Corner radius at 1080 px wide.")
    tilt_deg: float = Field(
        default=0.0, ge=-8, le=8, description="Default tilt of tags/flags/cards."
    )
    shadow: Literal["hard", "soft", "none"] = "hard"
    shadow_offset_px: int = Field(default=10, ge=0, le=30)
    stroke_px: int = Field(default=0, ge=0, le=12, description="Outline of cards/chips (0 = none).")


class TagSpec(_Strict):
    variant: Literal["tilted_block", "pill", "outline", "underline", "plain"] = "tilted_block"
    fill: ColorRef = "accent"
    ink: ColorRef = "on_accent"


class HeadlineSpec(_Strict):
    variant: Literal["two_tone_stacked", "single_color", "outline_second", "highlight_second"] = (
        "two_tone_stacked"
    )
    split: Literal["first_word", "last_word", "none"] = Field(
        default="first_word",
        description="first_word: «Pan|artesanal»; last_word: «¡Abrimos|hoy!»; none: one group.",
    )
    first_color: ColorRef = "ink"
    second_color: ColorRef = "accent"
    shadow: bool = True


class PriceSpec(_Strict):
    variant: Literal["flag", "badge", "circle", "ticket", "plain"] = "flag"
    fill: ColorRef = "accent"
    ink: ColorRef = "on_accent"
    show_code: bool = Field(default=True, description="Print the currency code (COP, USD) small.")


class StampSpec(_Strict):
    variant: Literal["circle_ring", "starburst", "scallop", "none"] = "circle_ring"
    fill: ColorRef = "surface"
    ink: ColorRef = "background"
    ring: ColorRef = "accent"


class TickerSpec(_Strict):
    enabled: bool = True
    fill: ColorRef = "accent"
    ink: ColorRef = "background"
    separator: str = Field(default="✦", max_length=3)


class ProductFrameSpec(_Strict):
    variant: Literal["cutout_glow", "cutout_sun", "disc", "arch", "rounded", "blob"] = "cutout_glow"
    ring: ColorRef = "surface"
    glow: ColorRef = "accent"


class CardSpec(_Strict):
    variant: Literal["card", "chip", "outline", "plain"] = "card"
    fill: ColorRef = "surface"
    ink: ColorRef = "on_surface"


class LogoSpec(_Strict):
    variant: Literal["plain", "on_badge"] = "plain"
    badge: ColorRef = "surface"


class SparkleSpec(_Strict):
    enabled: bool = True
    glyph: str = Field(default="✦", max_length=2)
    color: ColorRef = "surface"


class BodySpec(_Strict):
    strong_color: ColorRef = "accent"
    strong_uppercase: bool = True
    chip_fill: ColorRef = "surface"
    chip_ink: ColorRef = "background"


class Components(_Strict):
    body: BodySpec = Field(default_factory=BodySpec)
    tag: TagSpec = Field(default_factory=TagSpec)
    headline: HeadlineSpec = Field(default_factory=HeadlineSpec)
    price: PriceSpec = Field(default_factory=PriceSpec)
    stamp: StampSpec = Field(default_factory=StampSpec)
    ticker: TickerSpec = Field(default_factory=TickerSpec)
    product_frame: ProductFrameSpec = Field(default_factory=ProductFrameSpec)
    info_card: CardSpec = Field(default_factory=CardSpec)
    logo: LogoSpec = Field(default_factory=LogoSpec)
    sparkle: SparkleSpec = Field(default_factory=SparkleSpec)


class Tone(_Strict):
    voice: str = Field(max_length=200, description="One line, Spanish: how this brand talks.")
    exclamations: bool = True


StackItemType = Literal["tag", "headline", "body", "price", "flag", "note", "chips"]
FlagShape = Literal["pennant", "double", "arrow", "rect"]


class SizeWith(_Strict):
    """A smaller size for a stack that carries one more item."""

    slot: str = Field(description="When this slot has data, ``size`` replaces the item's own.")
    size: int = Field(ge=1, le=220)


class StackItem(_Strict):
    type: StackItemType
    slot: str | None = Field(default=None, description="Dotted path into the slot data.")
    text: str | None = Field(default=None, max_length=60, description="Literal short text (a tag).")
    size: int = Field(default=0, ge=0, le=220, description="Max font size at 1080 px; 0 = default.")
    size_with: SizeWith | None = None
    max_chars: int | None = Field(
        default=None,
        ge=1,
        description="price: the longest amount drawn whole with any font of the closed list. "
        "body/note: the longest text to write for its box.",
    )
    max_ref_chars: int | None = Field(
        default=None, ge=1, description="price: the same for the second price."
    )
    grow_to: int | None = Field(
        default=None,
        ge=1,
        le=220,
        description="price: drawn up to this size while its amount and the texts of its stack "
        "leave room; `size` is the one it always has.",
    )
    space_before: int = Field(default=-1, ge=-1, le=200, description="px above; -1 = default gap.")
    shape: FlagShape | None = Field(default=None, description="flag/price: outline of the banner.")
    line_height: float | None = Field(
        default=None, ge=0.8, le=1.8, description="body/note override."
    )
    ref_below: bool = Field(
        default=False, description="price: the second price goes under the first, not beside it."
    )
    small_em: float = Field(
        default=0.45, ge=0.2, le=1.0, description="flag: size of <<small>> parts."
    )


class VeilStop(_Strict):
    color: ColorRef
    alpha: float = Field(ge=0, le=1)
    at: float = Field(ge=0, le=100, description="Percent from the top of the canvas.")


BlockType = Literal[
    "photo",
    "logo",
    "product",
    "stamp",
    "text_stack",
    "ticker",
    "info_list",
    "icon_feature",
    "sparkle",
    "glow",
    "sun",
]
IconName = Literal["clock", "pin", "card", "chat", "bag", "star", "heart"]


class Block(_Strict):
    type: BlockType
    box: tuple[float, float, float, float] = Field(
        description="x, y, w, h in canvas fractions; may bleed outside [0,1]."
    )
    wide_logo_box: tuple[float, float, float, float] | None = Field(
        default=None,
        description="The box when the logo is much wider than tall: the logo's own, or that of a "
        "block that makes room for it.",
    )
    tall_logo_box: tuple[float, float, float, float] | None = Field(
        default=None, description="The same when the logo is much taller than wide."
    )
    alone_box: tuple[float, float, float, float] | None = Field(
        default=None,
        description="The box when the piece says only its title: no price nor description to draw.",
    )
    no_price_box: tuple[float, float, float, float] | None = Field(
        default=None, description="The box when there is a description and no price."
    )
    no_text_box: tuple[float, float, float, float] | None = Field(
        default=None,
        description="The box with a price and no description; one too long for it keeps its own.",
    )
    wide_photo_box: tuple[float, float, float, float] | None = Field(
        default=None,
        description="The box when the product comes in a photo much wider than tall, seen whole, "
        "with a price or a description: these leave the side of the photo and go over it. Here the "
        "photo fills, the text rises and a second price sits beside the first.",
    )
    align: Literal["left", "center", "right"] = "left"
    valign: Literal["top", "center", "bottom"] = "top"
    rotate_deg: float = Field(default=0.0, ge=-30, le=30)
    z: int = Field(default=0, ge=0, le=20)
    slot: str | None = None
    text: str | None = Field(default=None, max_length=60)
    items: list[StackItem] = Field(default_factory=list, max_length=8)
    icon: IconName | None = None
    fade: Literal["none", "bottom", "full"] = Field(default="none", description="photo: veil.")
    mirror: bool = False
    focus: tuple[float, float] = Field(default=(0.5, 0.5), description="photo: focal point.")
    zoom: float | None = Field(
        default=None, ge=0.5, le=4, description="photo: image height / box height (None = cover)."
    )
    veil: list[VeilStop] = Field(
        default_factory=list, max_length=8, description="photo: gradient over the whole canvas."
    )
    saturate: float = Field(default=1.0, ge=0.5, le=1.6)
    contrast: float = Field(default=1.0, ge=0.5, le=1.6)
    framed: bool = Field(default=False, description="photo: card with border, radius and tilt.")
    text_over: bool = Field(
        default=False,
        description="photo: texts sit on it on purpose. The render measures their contrast and how "
        "much of the photo stays clear, instead of refusing the crossing.",
    )
    rise: bool = Field(
        default=False, description="text_stack: it goes up to the text over it, as drawn."
    )
    fill: bool = Field(
        default=False,
        description="product: the photo grows into the height its texts left free; not with a "
        "stamp, which sits beside it.",
    )
    max_chars: tuple[int, int] | None = Field(
        default=None,
        description="stamp: the longest big and small lines drawn whole with any font of the "
        "closed list.",
    )
    colors: list[ColorRef] = Field(
        default_factory=list, max_length=3, description="glow/sun/sparkle: colour overrides."
    )


class Recipe(_Strict):
    format: Format
    background: Background | None = Field(default=None, description="Overrides the system one.")
    blocks: list[Block] = Field(min_length=1, max_length=14)


RecipeId = Literal[
    "product_hero",
    "product_alt",
    "combo",
    "hours",
    "payments",
    "contact",
    "story",
    # drawn by a style compiled with library v3 or newer (`Library.companions`)
    "product_square",
    "product_story",
    "idea",
    "idea_square",
    "idea_photo",
    "idea_photo_square",
    # a data template's recipe (`data_recipes.v1.json`, m-25042561): never in a saved style
    "location",
]


class Provenance(_Strict):
    source: Literal["transcribed", "ai_proposal", "owner_edit"]
    model: str | None = None
    prompt_version: str | None = None
    created_at: str = Field(description="ISO 8601.")
    notes: str | None = None


class Legibility(_Strict):
    """Drawing rules a style opts into. ``compile_to_v0`` writes them from the library version; a
    ported style leaves them out and keeps every pixel of what the business already publishes."""

    min_text_px: int = Field(
        default=0, ge=0, le=60, description="No text is drawn smaller, at 1080 px wide. 0 = off."
    )
    logo_backing: bool = Field(
        default=False, description="info_list: each logo sits on a colour it contrasts with."
    )
    contain_cutout: bool = Field(
        default=False, description="product: a cut-out never grows out of its box."
    )
    whole_photo: bool = Field(
        default=False,
        description="product: a photo that is not a cut-out is seen whole, on the canvas: its "
        "frame takes the shape of the photo.",
    )
    contain_logo: bool = Field(
        default=False, description="logo: whole inside its box, whatever its proportions."
    )
    balance_title: bool = Field(
        default=False,
        description="headline: a title that would shrink below 60 % of its size to keep its split, "
        "or would leave one line under 40 % of the other, breaks where its two lines come out most "
        "even. body/note: lines of even length.",
    )
    title_lines: int = Field(
        default=2,
        ge=2,
        le=4,
        description="headline: a title that two lines would draw small takes up to these before "
        "it shrinks.",
    )
    min_title_px: int = Field(
        default=0,
        ge=0,
        le=120,
        description="headline: no title is drawn smaller, at 1080 px wide. 0 = off.",
    )
    clean_title_shadow: bool = Field(
        default=False,
        description="headline: a small title casts a small shadow, and letters as dark as their "
        "shadow cast none.",
    )
    flat_dark_text: bool = Field(
        default=False, description="body/note: no shadow under text darker than the background."
    )
    outline_min_px: int = Field(
        default=0,
        ge=0,
        le=220,
        description="headline outline_second: below this drawn size the second line is filled with "
        "second_color instead. 0 = off.",
    )
    outline_min_contrast: float = Field(
        default=0,
        ge=0,
        le=21,
        description="The same below this contrast with any tone of the background. 0 = off.",
    )
    min_body_px: int = Field(
        default=0,
        ge=0,
        le=60,
        description="body: no description reads smaller than a plain face at this size, at 1080 px "
        "wide: a condensed one is drawn larger, by the same share as every size of the recipe. "
        "0 = off.",
    )
    min_code_px: int = Field(
        default=0, ge=0, le=60, description="price: the same for the currency code. 0 = off."
    )
    digit_air: float = Field(
        default=0,
        ge=0,
        le=0.2,
        description="price/flag: least air between the ink of two figures side by side, em: the "
        "letter spacing opens as much as the face needs. 0 = off.",
    )
    clean_ground: bool = Field(
        default=False,
        description="background: the light of `background_alt` in the middle is not drawn when it "
        "reads as a smudge: darker and greyer than the background, or a grey where the two meet.",
    )
    quiet_dots: bool = Field(
        default=False, description="background: no dot is drawn behind a text."
    )
    logo_ink: bool = Field(
        default=False,
        description="logo: it is measured by what it draws, without the empty margin of its file, "
        "and fills its box, or the circle of its badge, up to a margin of ours. The badge takes "
        "the flat ground an opaque file has around it.",
    )
    clean_price: bool = Field(
        default=False,
        description="price: a tilted ticket shows no dashes under its corners, and an amount keeps "
        "air to the edge of its circle.",
    )
    clean_frame: bool = Field(
        default=False, description="sparkle: none is drawn on the frame of the product's photo."
    )


class BrandVisualSystem(_Strict):
    schema_version: Literal[0] = 0
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{2,60}$", description="Stable across versions.")
    version: int = Field(ge=1)
    parent_version: int | None = None
    brand: str
    name: str = Field(max_length=40, description="Spanish, shown to the owner («Azul horno»).")
    style_family: str = Field(max_length=60)
    rationale: str = Field(max_length=600, description="Spanish: why this fits the brand.")
    provenance: Provenance
    colors: Colors
    typography: Typography
    background: Background
    shapes: Shapes = Field(default_factory=Shapes)
    components: Components = Field(default_factory=Components)
    tone: Tone
    legibility: Legibility | None = Field(
        default=None, description="Absent = drawn exactly as before these rules existed."
    )
    recipes: dict[RecipeId, Recipe]
