"""The style validator (ADR 52 §2.3.1). Deterministic, offline, and strict: a style that breaks
any rule is discarded with every reason, never trimmed or repaired.

Both schemas go through the same checks over the drawable document (a ``v1`` proposal is compiled
first): closed font list and Spanish glyphs, contrast of each text/background pair the recipes
draw, ``asset://`` references of this brand only, prices only through slots and no business facts
in the style's own words. ``v1`` adds the library rules (recipe exists, right format).

Contrast is strict for every style except one ported by hand (the owner's existing design), where
failing pairs are warnings (``contrast_warnings``). Only the caller can say a style is hand
ported (``hand_ported``): nothing inside a document is read for it.

Contrast is checked between colour roles. Text over a ``photo`` block is checked against its veil
colour at that height and rejected where the veil is under 50 %. It cannot see the decorative
background layers, nor text over a ``product`` block.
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
    Block,
    BrandVisualSystem,
    Recipe,
    StackItem,
)
from qualify_creative.text_colors import contrast

#: Stored with every style version that passed.
VALIDATOR_VERSION = "brand-style-4"
SMALL_TEXT_CONTRAST = 4.5
#: Headlines, price and banners: large display type.
TITLE_CONTRAST = 3.0
#: Below this opacity a photo's veil cannot carry text.
MIN_VEIL = 0.5
#: Last segment of the catalog price slots; ``price_ref`` is the second currency's own slot.
_SECOND_PRICE_SLOT = "price_ref"
_PRICE_SLOT_NAMES = {"price", _SECOND_PRICE_SLOT}

_URL = re.compile(r"(?i)\b(?:https?|ftp|file|blob):|\bdata:[a-z]+/|^//")
_NUMBER = (
    r"(?:\d+|un|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|once|doce|trece|catorce|quince"
    r"|dieci\w+|veint\w+|treinta|cuarenta|cincuenta|sesenta|setenta|ochenta|noventa|cien(?:to)?"
    r"|\w*cientos|quinientos)"
)
#: An amount or a price claim, in figures or words. Matched against text without accents.
_MONEY = re.compile(
    r"[$€]|\bs/\.?\s*\d|\b(?:cop|usd|ves|uyu|bs|ref)\b\.?\s*\d|\d\s*(?:cop|usd|ves|uyu|bs)\b"
    r"|\b(?:pesos|dolar(?:es)?|bolivares|gratis)\b|\b(?:\d+|un)\s+(?:peso|bolivar)\b"
    rf"|\b{_NUMBER}\s+(?:mil|millon(?:es)?)\b|\b(?:solo|a|por|desde)\s+mil\b"
    r"|\d{4,}|\d{1,3}(?:[.,]\d{3})+"
)
#: In an AI proposal's words any number or currency code is also a fact it must not write.
#: «ves» is left out: it is a common verb, and next to a digit ``\d`` already rejects it.
_AI_FIGURE = re.compile(r"\d|\b(?:cop|usd|uyu)\b")


@dataclass(frozen=True)
class BrandContext:
    """What the validator needs to know about the brand the style is for."""

    business_name: str
    product_names: Collection[str]
    places: Collection[str]
    #: True when a product carries a second reference price the recipes would draw.
    has_second_price: bool
    #: Image asset ids the style may use as a pattern (``asset://<id>``).
    image_ids: Collection[str] = frozenset()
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
        problems += contrast_warnings(system, brand)
    return (None, problems) if problems else (proposal, [])


def validate_ported_v0(
    raw: object, brand: BrandContext, *, hand_ported: bool = False
) -> tuple[BrandVisualSystem | None, list[str]]:
    """``hand_ported`` exempts from the contrast rule only. Set it from the server's own record
    of where the style came from, never from the document."""
    try:
        system = BrandVisualSystem.model_validate(raw)
    except ValidationError as error:
        return None, _schema_problems(error)
    problems = _document_problems(system, brand, load_library().fonts_version)
    if not hand_ported:
        problems += contrast_warnings(system, brand)
    for where, text in _literal_texts(system):
        if _MONEY.search(_plain(text)):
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
def _plain(text: str) -> str:
    """Lowercase without accents."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", _plain(text))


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
    return [problem for where, text in drawn for problem in phrase_facts(where, text, brand)]


def phrase_facts(where: str, text: str, brand: BrandContext) -> list[str]:
    """Why a tag or a ticker phrase cannot be drawn: it writes a figure or a fact of the brand."""
    plain, problems = _plain(text), []
    if _MONEY.search(plain) or _AI_FIGURE.search(plain):
        problems.append(f"price: {where} writes a figure; facts only come through a slot")
    return problems + _fact_problems(where, text, brand)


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


def _fields(node: object, key: str = "") -> Iterator[tuple[str, str]]:
    """(field name, value) of every string in a document."""
    if isinstance(node, str):
        yield key, node
    elif isinstance(node, dict):
        for name, value in node.items():
            yield from _fields(value, name)
    elif isinstance(node, list | tuple):
        for value in node:
            yield from _fields(value, key)


def _strings(node: object) -> Iterator[str]:
    return (value for _, value in _fields(node))


def _reference_problems(document: dict, brand: BrandContext) -> list[str]:
    #: Field that may hold a reference -> the ids of that kind. Anywhere else there is none.
    owned = {"image": set(brand.image_ids), "src": set(brand.font_glyphs)}
    problems = []
    for name, text in _fields(document):
        if text.startswith(ASSET_PREFIX):
            if text.removeprefix(ASSET_PREFIX) not in owned.get(name, set()):
                problems.append(f"asset: {name}: {text} is not an asset of this brand and kind")
        elif _URL.search(text):
            problems.append(f"asset: external reference {text!r}; only asset://<id>")
    return problems


def _price_slot_problems(system: BrandVisualSystem) -> list[str]:
    """A price item draws a catalog price slot and nothing else draws one."""
    problems = []
    for recipe_id, recipe in system.recipes.items():
        for block in recipe.blocks:
            for element in (block, *block.items):
                path = (element.slot or "").split(".")
                if element.type == "price":
                    if element.text is not None or path[-1] not in _PRICE_SLOT_NAMES:
                        problems.append(
                            f"price: recipes.{recipe_id}: a price is only drawn from a "
                            "catalog price slot"
                        )
                elif _PRICE_SLOT_NAMES & set(path):
                    problems.append(
                        f"price: recipes.{recipe_id}: {element.type} reads {element.slot}; "
                        "only a price item draws a price slot"
                    )
    return problems


# ------------------------------------------------------------------ contrast
#: (element, ink colour ref, ground colour ref or None for the canvas, minimum).
_Pair = tuple[str, str, str | None, float]


def _item_pairs(system: BrandVisualSystem, item: StackItem, brand: BrandContext) -> Iterator[_Pair]:
    """What `brand_still` paints for one stacked text item."""
    parts = system.components
    small, title = SMALL_TEXT_CONTRAST, TITLE_CONTRAST
    if item.type == "tag" and item.slot is None and not item.text:
        return  # the style has no tag for this piece: nothing is painted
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
        elif headline.variant == "outline_second":
            # a contour is a thin line: it needs what small text does, whatever its size
            yield "headline outline", headline.second_color, None, small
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
        if brand.has_second_price or (item.slot or "").endswith(f".{_SECOND_PRICE_SLOT}"):
            yield "second price", "background", "surface", small
    elif item.type == "flag":
        yield "banner", parts.price.ink, parts.price.fill, title
    elif item.type == "chips":
        yield "chips", parts.info_card.ink, parts.info_card.fill, small


def _block_pairs(system: BrandVisualSystem, block: Block, brand: BrandContext) -> Iterator[_Pair]:
    parts = system.components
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


def _layer(block: Block, index: int) -> tuple[int, int]:
    """Paint order, as the template stacks blocks: ``z`` (the position when unset), then order."""
    return (block.z if "z" in block.model_fields_set else index + 1, index)


def _photo_under(recipe: Recipe, index: int) -> Block | None:
    """The topmost photo painted below block ``index`` and overlapping it."""
    text = recipe.blocks[index]
    x, y, w, h = text.box
    under = [
        (_layer(photo, i), photo)
        for i, photo in enumerate(recipe.blocks)
        if photo.type == "photo"
        and _layer(photo, i) < _layer(text, index)
        and x < photo.box[0] + photo.box[2]
        and photo.box[0] < x + w
        and y < photo.box[1] + photo.box[3]
        and photo.box[1] < y + h
    ]
    return max(under, key=lambda entry: entry[0])[1] if under else None


def _veil_under(system: BrandVisualSystem, photo: Block, text: Block) -> tuple[float, list[str]]:
    """(lowest veil opacity, veil colours) over the height the text shares with the photo."""
    _, top, _, height = photo.box
    if photo.veil:  # painted over the whole canvas, stops in percent of its height
        stops = [(s.at / 100, _hex(system, s.color)[:7], s.alpha) for s in photo.veil]
    elif photo.fade == "bottom":
        background = system.colors.background
        stops = [(top + 0.4 * height, background, 0.0), (top + height, background, 1.0)]
    else:
        return 0.0, []
    stops.sort(key=lambda stop: stop[0])
    low = max(top, text.box[1])
    high = min(top + height, text.box[1] + text.box[3])
    opacities, colors = [], []
    for at in (low, high, *(s[0] for s in stops if low < s[0] < high)):
        before = next((s for s in reversed(stops) if s[0] <= at), stops[0])
        after = next((s for s in stops if s[0] >= at), stops[-1])
        share = 0.0 if after[0] == before[0] else (at - before[0]) / (after[0] - before[0])
        opacities.append(before[2] + (after[2] - before[2]) * share)
        colors.append(_over(f"{after[1]}{round(share * 255):02x}", before[1]))
    return min(opacities), colors


def contrast_warnings(system: BrandVisualSystem, brand: BrandContext) -> list[str]:
    """One line per text/background pair the recipes draw below the minimum contrast."""
    problems: dict[str, None] = {}  # ordered, one line per failing pair

    def check(element: str, ink: str, behind: str, under: str, minimum: float) -> None:
        ratio = contrast(_over(_hex(system, ink), under), under)
        if ratio < minimum:
            problems[f"contrast: {element}: {ink} on {behind} = {ratio:.2f} < {minimum}"] = None

    for recipe_id, recipe in system.recipes.items():
        for index, block in enumerate(recipe.blocks):
            photo = _photo_under(recipe, index)
            for element, ink, ground, minimum in _block_pairs(system, block, brand):
                for behind in [ground] if ground else _canvas(system, recipe):
                    under = _over(_hex(system, behind), system.colors.background)
                    check(element, ink, behind, under, minimum)
                if ground is None and photo is not None:  # drawn straight over the photo
                    opacity, colors = _veil_under(system, photo, block)
                    if opacity < MIN_VEIL:
                        problems[
                            f"contrast: {element}: recipes.{recipe_id} puts text over a photo "
                            f"under a {opacity:.0%} veil"
                        ] = None
                        continue
                    for color in colors:
                        check(element, ink, f"the veil of recipes.{recipe_id}", color, minimum)
    return list(problems)
