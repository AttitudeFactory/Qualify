"""The style validator (ADR 52 §2.3.1). Deterministic, offline, and strict: a style that breaks
any rule is discarded with every reason, never trimmed or repaired.

Both schemas go through the same checks over the drawable document (a ``v1`` proposal is compiled
first): closed font list and Spanish glyphs, contrast of each text/background pair the recipes
draw, ``asset://`` references of this brand only, prices only through slots and no business facts
in the style's own words. ``v1`` adds the library rules (recipe exists, right format).

Contrast is checked between colour roles; it cannot see text over a photo or over the decorative
background layers.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Collection, Iterator, Mapping
from dataclasses import dataclass, field

from pydantic import ValidationError

from qualify_creative.brand_system.compile import compile_to_v0
from qualify_creative.brand_system.library import (
    LIBRARY_VERSION,
    REQUIRED_GLYPHS,
    Library,
    load_fonts,
    load_library,
)
from qualify_creative.brand_system.model_v1 import PIECES, ProposalV1
from qualify_creative.brand_system.ported_v0 import (
    ASSET_PREFIX,
    BrandVisualSystem,
    Recipe,
    StackItem,
)
from qualify_creative.text_colors import contrast

#: Stored with every style version that passed.
VALIDATOR_VERSION = "brand-style-1"
SMALL_TEXT_CONTRAST = 4.5
#: Headlines, price and banners: large display type.
TITLE_CONTRAST = 3.0

_URL = re.compile(r"(?i)\b(?:https?|ftp|file|blob):|\bdata:[a-z]+/|^//")
#: In an AI proposal's words any number or currency is a fact it must not write.
_AI_FIGURE = re.compile(r"(?i)\d|[$€]|\b(?:cop|usd|ves|uyu)\b")
#: A hand-ported design may say «300 gramos», never an amount of money.
_MONEY = re.compile(
    r"(?i)[$€]|\b(?:cop|usd|ves|uyu|bs|ref)\b\.?\s*\d|\d\s*(?:cop|usd|ves|uyu|bs)\b"
    r"|\d{1,3}(?:[.,]\d{3})+"
)


@dataclass(frozen=True)
class BrandContext:
    """What the validator needs to know about the brand the style is for."""

    business_name: str
    product_names: Collection[str]
    places: Collection[str]
    #: True when a product carries a second reference price the recipes would draw.
    has_second_price: bool
    #: Ids the style may reference as ``asset://<id>``.
    asset_ids: Collection[str] = frozenset()
    #: Font asset id -> characters its file covers (checked when the file was loaded).
    font_glyphs: Mapping[str, str] = field(default_factory=dict)


def validate_v1(
    raw: object, brand: BrandContext, *, library_version: int = LIBRARY_VERSION
) -> tuple[ProposalV1 | None, list[str]]:
    try:
        proposal = ProposalV1.model_validate(raw)
    except ValidationError as error:
        return None, _schema_problems(error)
    library = load_library(library_version)
    problems = _recipe_problems(proposal, library)
    problems += _copy_problems(proposal, brand)
    if not any(p.startswith("recipe:") for p in problems):
        system = BrandVisualSystem.model_validate(
            compile_to_v0(
                proposal,
                library_version=library_version,
                brand=brand.business_name,
                model="validation",
                prompt_version="validation",
                created_at="validation",
            )
        )
        problems += _document_problems(system, brand, library.fonts_version)
    return (None, problems) if problems else (proposal, [])


def validate_ported_v0(
    raw: object, brand: BrandContext
) -> tuple[BrandVisualSystem | None, list[str]]:
    try:
        system = BrandVisualSystem.model_validate(raw)
    except ValidationError as error:
        return None, _schema_problems(error)
    problems = _document_problems(system, brand, load_library().fonts_version)
    for where, text in _literal_texts(system):
        if _MONEY.search(text):
            problems.append(f"price: {where} writes an amount; prices only come through a slot")
        problems += _fact_problems(where, text, brand)
    return (None, problems) if problems else (system, [])


def _schema_problems(error: ValidationError) -> list[str]:
    return [f"schema: {'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors()]


def _recipe_problems(proposal: ProposalV1, library: Library) -> list[str]:
    problems = []
    for piece, variant_id in proposal.recipes.items():
        kind, fmt = PIECES[piece]
        variant = library.variant(variant_id)
        if variant is None:
            problems.append(f"recipe: {piece}: unknown variant {variant_id!r}")
        elif variant.piece != kind or variant.format != fmt:
            problems.append(
                f"recipe: {piece}: {variant_id} is a {variant.piece} {variant.format}, "
                f"needs {kind} {fmt}"
            )
    return problems


# ------------------------------------------------------------------ words
def _words(text: str) -> list[str]:
    plain = unicodedata.normalize("NFKD", text.casefold())
    return re.findall(r"[a-z0-9]+", "".join(c for c in plain if not unicodedata.combining(c)))


def _mentions(text: str, fact: str) -> bool:
    words, wanted = _words(text), _words(fact)
    if not wanted:
        return False
    size = len(wanted)
    in_a_row = any(words[i : i + size] == wanted for i in range(len(words) - size + 1))
    return in_a_row or "".join(wanted) in words  # «#NombreJunto»


def _fact_problems(where: str, text: str, brand: BrandContext) -> list[str]:
    groups = (
        ("the business name", [brand.business_name]),
        ("a product", brand.product_names),
        ("a place", brand.places),
    )
    return [
        f"copy: {where} contains {what}"
        for what, facts in groups
        if any(_mentions(text, fact) for fact in facts)
    ]


def _copy_problems(proposal: ProposalV1, brand: BrandContext) -> list[str]:
    """The tags and ticker phrases: the only words of a proposal that are drawn on a piece."""
    drawn = [(f"tone.tags.{k}", v) for k, v in proposal.tone.tags.items()]
    drawn += [(f"tone.ticker.{i}", v) for i, v in enumerate(proposal.tone.ticker)]
    problems = []
    for where, text in drawn:
        if _AI_FIGURE.search(text):
            problems.append(f"price: {where} writes a figure; facts only come through a slot")
        problems += _fact_problems(where, text, brand)
    return problems


def _literal_texts(system: BrandVisualSystem) -> Iterator[tuple[str, str]]:
    """The words a ported document draws by itself (not through a slot)."""
    for recipe_id, recipe in system.recipes.items():
        for block in recipe.blocks:
            if block.text:
                yield f"recipes.{recipe_id}.{block.type}", block.text
            for item in block.items:
                if item.text:
                    yield f"recipes.{recipe_id}.{item.type}", item.text
    yield "components.ticker.separator", system.components.ticker.separator
    yield "components.sparkle.glyph", system.components.sparkle.glyph


# ------------------------------------------------------------------ the drawable document
def _document_problems(
    system: BrandVisualSystem, brand: BrandContext, fonts_version: int
) -> list[str]:
    return (
        _font_problems(system, brand, fonts_version)
        + _reference_problems(system.model_dump(), brand)
        + _price_slot_problems(system)
        + _contrast_problems(system, brand)
    )


def _font_problems(system: BrandVisualSystem, brand: BrandContext, fonts_version: int) -> list[str]:
    families = load_fonts(fonts_version).families
    required = set(REQUIRED_GLYPHS)
    problems = []
    for role in ("display", "body", "label"):
        face = getattr(system.typography, role)
        if face.src is not None:
            covered = brand.font_glyphs.get(face.src.removeprefix(ASSET_PREFIX), "")
            if not required <= set(covered):
                problems.append(f"font: {role}: the brand font lacks Spanish glyphs")
            continue
        family = families.get(face.family)
        if family is None:
            problems.append(f"font: {role}: family {face.family!r} not in the closed list")
        elif face.weight not in family.weights:
            problems.append(f"font: {role}: {face.family} has no weight {face.weight}")
        elif not required <= set(family.glyphs):
            problems.append(f"font: {role}: {face.family} lacks Spanish glyphs")
    return problems


def _strings(node: object) -> Iterator[str]:
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for value in node.values():
            yield from _strings(value)
    elif isinstance(node, list | tuple):
        for value in node:
            yield from _strings(value)


def _reference_problems(document: dict, brand: BrandContext) -> list[str]:
    owned = set(brand.asset_ids) | set(brand.font_glyphs)
    problems = []
    for text in _strings(document):
        if text.startswith(ASSET_PREFIX):
            if text.removeprefix(ASSET_PREFIX) not in owned:
                problems.append(f"asset: {text} is not an asset of this brand")
        elif _URL.search(text):
            problems.append(f"asset: external reference {text!r}; only asset://<id>")
    return problems


def _price_slot_problems(system: BrandVisualSystem) -> list[str]:
    return [
        f"price: recipes.{recipe_id}: a price is only drawn from a catalog price slot"
        for recipe_id, recipe in system.recipes.items()
        for block in recipe.blocks
        for item in block.items
        if item.type == "price"
        and (item.text is not None or not (item.slot or "").endswith(".price"))
    ]


# ------------------------------------------------------------------ contrast
#: (element, ink colour ref, ground colour ref or None for the canvas, minimum).
_Pair = tuple[str, str, str | None, float]


def _item_pairs(system: BrandVisualSystem, item: StackItem, brand: BrandContext) -> Iterator[_Pair]:
    """What `brand_still` paints for one stacked text item."""
    parts = system.components
    small, title = SMALL_TEXT_CONTRAST, TITLE_CONTRAST
    if item.type == "tag":
        if parts.tag.variant in ("tilted_block", "pill"):
            yield "tag", parts.tag.ink, parts.tag.fill, small
        else:
            yield "tag", parts.tag.fill, None, small
    elif item.type == "headline":
        headline = parts.headline
        yield "headline", headline.first_color, None, title
        if headline.variant == "highlight_second":
            yield "headline second line", parts.tag.ink, headline.second_color, title
        elif headline.variant != "single_color":
            yield "headline second line", headline.second_color, None, title
    elif item.type in ("body", "note"):
        yield item.type, "ink", None, small
        yield f"{item.type} strong words", parts.body.strong_color, None, small
        yield f"{item.type} chip", parts.body.chip_ink, parts.body.chip_fill, small
    elif item.type == "price":
        if parts.price.variant == "plain":
            yield "price", parts.price.fill, None, title
        else:
            yield "price", parts.price.ink, parts.price.fill, title
        if brand.has_second_price:
            yield "second price", "background", "surface", small
    elif item.type == "flag":
        yield "banner", parts.price.ink, parts.price.fill, title
    elif item.type == "chips":
        yield "chips", parts.info_card.ink, parts.info_card.fill, small


def _recipe_pairs(
    system: BrandVisualSystem, recipe: Recipe, brand: BrandContext
) -> Iterator[_Pair]:
    parts = system.components
    for block in recipe.blocks:
        if block.type == "text_stack":
            for item in block.items:
                yield from _item_pairs(system, item, brand)
        elif block.type == "ticker" and parts.ticker.enabled:
            yield "ticker", parts.ticker.ink, parts.ticker.fill, SMALL_TEXT_CONTRAST
        elif block.type == "stamp" and parts.stamp.variant != "none":
            yield "stamp", parts.stamp.ink, parts.stamp.fill, SMALL_TEXT_CONTRAST
        elif block.type == "info_list":
            card = parts.info_card
            yield "list heading", "accent", None, TITLE_CONTRAST
            if card.variant == "outline":
                yield "list", card.fill, None, SMALL_TEXT_CONTRAST
            elif card.variant == "plain":
                yield "list", "ink", None, SMALL_TEXT_CONTRAST
            else:
                yield "list", card.ink, card.fill, SMALL_TEXT_CONTRAST


def _canvas(system: BrandVisualSystem, recipe: Recipe) -> list[str]:
    """Every base tone that can end up behind a text drawn straight on the background."""
    background = recipe.background or system.background
    if background.base == "solid":
        return ["background"]
    edge = ["background_edge"] if system.colors.background_edge else []
    return ["background", "background_alt", *edge]


def _over(color: str, under: str) -> str:
    """``#RRGGBB`` of a colour that may carry alpha, painted over ``under``."""
    if len(color) == 7:
        return color
    alpha = int(color[7:], 16) / 255
    mixed = (
        round(int(color[i : i + 2], 16) * alpha + int(under[i : i + 2], 16) * (1 - alpha))
        for i in (1, 3, 5)
    )
    return "#" + "".join(f"{c:02x}" for c in mixed)


def _hex(system: BrandVisualSystem, ref: str) -> str:
    return ref if ref.startswith("#") else getattr(system.colors, ref)


def _contrast_problems(system: BrandVisualSystem, brand: BrandContext) -> list[str]:
    problems: dict[str, None] = {}  # ordered, one line per failing pair
    for recipe in system.recipes.values():
        for element, ink, ground, minimum in _recipe_pairs(system, recipe, brand):
            for behind in [ground] if ground else _canvas(system, recipe):
                under = _over(_hex(system, behind), system.colors.background)
                ratio = contrast(_over(_hex(system, ink), under), under)
                if ratio < minimum:
                    problems[
                        f"contrast: {element}: {ink} on {behind} = {ratio:.2f} < {minimum}"
                    ] = None
    return list(problems)
