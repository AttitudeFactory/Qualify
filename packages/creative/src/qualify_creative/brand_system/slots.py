"""What each recipe of a style asks for (ADR 52 §2.6, m-25042550): its slots, who fills each one
and how much text fits in it.

A recipe is geometry plus dotted slot paths (``product.title``, ``story.kicker``…). Reading them
gives a closed list of slots of three kinds:

- WRITTEN: words a model may write (label, headline, body, seal, ribbon);
- FACTS: data of the business (price, hours, address, payment methods, contact) that only the
  server fills, decided by the last segment of the path, whatever element draws it;
- MEDIA: photos and the logo, also the server's.

A slot that fits none of them is ``unknown`` and its recipe must not be offered: guessing could
let a model write a datum. The rules depend on names and geometry only, so they hold for the
team's library and for a ported style with its own boxes.

**Lengths are estimates** from the box, the type size and an average glyph width. The text of an
idea is measured with the letters of its face (``tip_room``): it carries the owner's tip, which is
never cut. The render gate (``render_gate``) stays the last word on what really fitted.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from qualify_creative.brand_system import content_fit
from qualify_creative.brand_system.ported_v0 import (
    Block,
    BrandVisualSystem,
    Recipe,
    StackItem,
    TypeFace,
)

CANVAS_WIDTH = 1080
CANVAS_HEIGHT = {"4:5": 1350, "1:1": 1080, "9:16": 1920}


class SlotKind(StrEnum):
    # written by the model
    LABEL = "label"
    HEADLINE = "headline"
    BODY = "body"
    SEAL = "seal"
    RIBBON = "ribbon"
    # facts, filled by the server
    PRICE = "price"
    PRICE_REF = "price_ref"
    HOURS = "hours"
    DAYS = "days"
    LOCATION = "location"
    PAYMENT = "payment"
    CONTACT = "contact"
    SIGNATURE = "signature"
    # media, filled by the server
    PRODUCT = "product"
    PHOTO = "photo"
    LOGO = "logo"


WRITTEN = frozenset(
    {SlotKind.LABEL, SlotKind.HEADLINE, SlotKind.BODY, SlotKind.SEAL, SlotKind.RIBBON}
)
MEDIA = frozenset({SlotKind.PRODUCT, SlotKind.PHOTO, SlotKind.LOGO})

#: Last segment of a slot path -> the fact it is. It wins over the element that draws it: a tag
#: over ``hours.days`` prints a datum, not a label.
_FACT_NAMES = {
    "price": SlotKind.PRICE,
    "price_ref": SlotKind.PRICE_REF,
    "hours": SlotKind.HOURS,
    "range": SlotKind.HOURS,
    "days": SlotKind.DAYS,
    "address": SlotKind.LOCATION,
    "location": SlotKind.LOCATION,
    "place": SlotKind.LOCATION,
    "payment": SlotKind.PAYMENT,
    "payments": SlotKind.PAYMENT,
    "contact": SlotKind.CONTACT,
    "phone": SlotKind.CONTACT,
    "whatsapp": SlotKind.CONTACT,
    "signature": SlotKind.SIGNATURE,
}
#: Element -> (kind, last segments it may be written under; ``None`` = any).
_WRITTEN_ITEMS: dict[str, tuple[SlotKind, frozenset[str]]] = {
    "tag": (SlotKind.LABEL, frozenset({"kicker", "tag", "label"})),
    "headline": (SlotKind.HEADLINE, frozenset({"title", "headline"})),
    "body": (SlotKind.BODY, frozenset({"description", "text", "body"})),
    "note": (SlotKind.BODY, frozenset({"description", "text", "body", "note"})),
}
#: The slot a block reads when the recipe names none (as ``BrandStill.tsx``).
_BLOCK_SLOTS: dict[str, tuple[str, SlotKind]] = {
    "product": ("product", SlotKind.PRODUCT),
    "photo": ("photo", SlotKind.PHOTO),
    "logo": ("brand.logo", SlotKind.LOGO),
    "stamp": ("product.stamp", SlotKind.SEAL),
    "ticker": ("ticker", SlotKind.RIBBON),
    "info_list": ("payments", SlotKind.PAYMENT),
}

#: Average glyph width in em; uppercase is wider. By eye [H], see the module docstring.
_GLYPH_EM = 0.55
_UPPERCASE_EM = 0.08
_FAMILY_EM = {
    **dict.fromkeys(("Unbounded", "Syne", "Dela Gothic One", "Bungee"), 0.72),
    **dict.fromkeys(("Archivo Black", "Paytone One", "Titan One"), 0.62),
    **dict.fromkeys(("Bebas Neue", "Anton", "Oswald", "Barlow Condensed"), 0.44),
}
#: The template draws a note with this spacing whatever its face says.
_NOTE_SPACING_EM = 0.16
#: The template's own defaults (``DEFAULT_SIZE`` / ``DEFAULT_GAP`` in ``BrandStill.tsx``).
_DEFAULT_SIZE = {
    "tag": 30,
    "headline": 112,
    "body": 38,
    "price": 96,
    "flag": 84,
    "note": 30,
    "chips": 46,
}
_DEFAULT_GAP = {
    "tag": 0,
    "headline": 24,
    "body": 20,
    "price": 40,
    "flag": 40,
    "note": 30,
    "chips": 30,
}
#: The template shrinks a line down to 0.4 (headline) or 0.5 (tag) of its size; past half its
#: size a line is no longer what the style drew.
_MIN_LINE_SCALE = 0.5
_IDEAL_LINE_SCALE = 0.8
_MAX_HEADLINE_LINE = 24
_MAX_LABEL = 30
_MAX_BODY_LINES = 4
_MAX_BODY = 110
#: Where an idea says the owner's tip whole, and the most characters it may have there.
TIP_SLOTS = frozenset({"idea.text", "story.text"})
TIP_MAX = 120
_TIP_LINES = 5
#: The share of its size that a title keeps beside a tip: the template shrinks it down to
#: ``min_title_px`` before it touches the text. And what a stack fills of its box (``TITLE_FIRST``).
_TITLE_BESIDE_A_TIP = 0.6
_FILLED = 0.95
#: Everyday Spanish, to know how wide a letter of a face is on average.
_PROSE = "Cuando algo se usa cada semana conviene guardarlo limpio, en su lugar y lejos del sol."
#: The seal is a circle with a big line and a small one; the ribbon repeats short phrases.
SEAL_LIMITS = (6, 10)
RIBBON_PHRASES = 3
RIBBON_PHRASE_MAX = 28
#: ``info_list`` and ``chips`` do not shrink: more entries would run out of the box.
MAX_LIST_ITEMS = 12


#: What each text is for, in the words the writer reads. In an idea there is no product, price nor
#: other datum to lean on, so every slot asks for something the others do not say: the same fact
#: told three times, and a title that promises what is not there, were both refused in the first
#: paid round (m-25382506). None may ask for something the data may lack without saying what to
#: write then: the writer would make it up.
SLOT_ABOUT = {
    "idea.kicker": "de qué trata, en una a tres palabras («Consejo», «En tu casa»); ni el título "
    "ni una parte de él",
    "idea.title": "el asunto de la pieza. No anuncies una lista, una cantidad, un secreto ni una "
    "respuesta que el texto no da",
    "idea.text": "el consejo o la advertencia del dueño, copiado entero. Si no escribió ninguno, "
    "lo que el título no dice, solo si está en los datos, o una invitación sencilla que no afirme "
    "nada. Nunca el título con otras palabras",
    "idea.note": "lo que la persona puede hacer ahora, como contarte algo o guardar la "
    "publicación, sin prometerle nada; no repite el título, el texto ni la cinta",
    "product.kicker": "algo propio de este producto, como su uso o su momento, solo si está en "
    "los datos. Nada que sirva para cualquiera, como «Para ti»: si no hay, vacía",
}
#: What a recipe of ``Library.companions`` is for, in the same words.
RECIPE_ABOUT = {
    "product_square": "un producto solo, en una imagen cuadrada",
    "product_story": "historia vertical de un producto",
    **dict.fromkeys(("idea", "idea_square"), "una idea o un consejo sin producto ni foto"),
    **dict.fromkeys(
        ("idea_photo", "idea_photo_square"), "una idea o un consejo sin producto, con su foto"
    ),
}
#: The recipes that tell an idea: no product nor price is drawn on them.
IDEA_RECIPES = frozenset(name for name in RECIPE_ABOUT if name.startswith("idea"))


@dataclass(frozen=True)
class Slot:
    path: str
    kind: SlotKind
    #: what draws it: a block type or a stacked item type
    element: str
    #: characters it should have, and at most (a headline: per line; a ribbon: per phrase)
    ideal: int = 0
    maximum: int = 0

    @property
    def about(self) -> str:
        """What to write in it; empty when its kind says it all."""
        return SLOT_ABOUT.get(self.path, "")


@dataclass(frozen=True)
class RecipeSlots:
    recipe: str
    format: str
    slots: tuple[Slot, ...]
    #: slot paths nobody may fill: the recipe must not be offered
    unknown: tuple[str, ...]
    #: words the style draws by itself on this recipe
    fixed_texts: tuple[str, ...]

    @property
    def about(self) -> str:
        """What the recipe is for; empty for the ones that are not in ``RECIPE_ABOUT``."""
        return RECIPE_ABOUT.get(self.recipe, "")

    def of(self, *kinds: SlotKind) -> tuple[Slot, ...]:
        return tuple(s for s in self.slots if s.kind in kinds)

    @property
    def written(self) -> tuple[Slot, ...]:
        return tuple(s for s in self.slots if s.kind in WRITTEN)


def _kind_of(element: str, path: str) -> SlotKind | None:
    """Who fills a stacked item's slot; None = nobody knows."""
    last = path.rsplit(".", 1)[-1]
    if last in _FACT_NAMES:
        return _FACT_NAMES[last]
    kind, names = _WRITTEN_ITEMS.get(element, (None, frozenset()))
    if last in names or last.rsplit("_", 1)[-1] in names:
        return kind
    return None


def _chars(width: float, size: float, face: TypeFace, spacing: float | None = None) -> int:
    em = _FAMILY_EM.get(face.family, _GLYPH_EM) + (_UPPERCASE_EM if face.uppercase else 0)
    em += face.letter_spacing_em if spacing is None else spacing
    return max(0, int(width / (size * max(em, 0.3))))


def _size(item: StackItem) -> int:
    return item.size or _DEFAULT_SIZE[item.type]


def _read_size(system: BrandVisualSystem, item: StackItem) -> float:
    """The size a description is drawn at: a face that reads small is enlarged (``readSize``)."""
    face = system.typography.body.model_dump()
    if not (system.legibility and system.legibility.min_body_px):
        return _size(item)
    return content_fit.read_size(face, _size(item))


def _height(system: BrandVisualSystem, item: StackItem) -> float:
    """Pixels an item other than a paragraph takes: a headline, its two lines at full size."""
    size = _size(item)
    if item.type == "headline":
        return 2 * size * system.typography.display.line_height
    return size * {"tag": 2.0, "price": 1.4, "flag": 1.5, "chips": 2.5}.get(item.type, 0)


def _paragraph(
    system: BrandVisualSystem, item: StackItem, block: Block, width: float, height: float
) -> int:
    """The characters a paragraph can take in what its stack leaves free."""
    paragraphs = [i for i in block.items if i.type in ("body", "note")]
    used = 0.0
    for index, other in enumerate(block.items):
        used += _height(system, other)
        if index:
            gap = other.space_before
            used += gap if gap >= 0 else _DEFAULT_GAP[other.type]
    face = system.typography.label if item.type == "note" else system.typography.body
    line_height = item.line_height or (1.5 if item.type == "note" else face.line_height)
    size = _size(item)
    lines = math.floor((height - used) / len(paragraphs) / (size * line_height))
    lines = max(0, min(_MAX_BODY_LINES, lines))
    # 0.9: a paragraph never fills its lines to the edge
    spacing = _NOTE_SPACING_EM if item.type == "note" else None
    return min(_MAX_BODY, int(lines * _chars(width, size, face, spacing) * 0.9))


def tip_room(system: BrandVisualSystem, item: StackItem, block: Block, fmt: str) -> int:
    """The characters of a tip that fit whole at their full size, with a title of two lines; 0 when
    the style does not shrink its titles first (before library v3) or its font is the brand's own.
    What the server may add (hours, address) is not counted: it goes on few ideas, and the piece
    is measured again with everything in it."""
    least = system.legibility.min_title_px if system.legibility else 0
    faces = system.typography
    measured = content_fit.width_of(faces.body.model_dump(), faces.body.weight)
    if not least or measured is None:
        return 0
    # where the template draws a text without a price (``placed``)
    box = block.no_price_box or block.box
    width, height = box[2] * CANVAS_WIDTH, box[3] * CANVAS_HEIGHT[fmt]
    used = 0.0
    for index, other in enumerate(block.items):
        size = _size(other)
        if other.slot and _kind_of(other.type, other.slot) not in WRITTEN:
            continue
        if other.type == "headline":
            title = max(size * _TITLE_BESIDE_A_TIP, content_fit.least_title(least))
            used += content_fit.title_height(faces.display.model_dump(), title, 2)
        elif other is not item:
            used += size * {"tag": 2.2, "note": 1.5}.get(other.type, 0)
        if index:
            gap = other.space_before
            used += gap if gap >= 0 else _DEFAULT_GAP[other.type]
    size = _read_size(system, item)
    tall = size * (item.line_height or faces.body.line_height)
    lines = max(0, min(_TIP_LINES, math.floor((height * _FILLED - used) / tall)))
    letters = width / (measured(_PROSE, size) / len(_PROSE))
    return min(TIP_MAX, int(lines * letters * 0.9))


def _limits(system: BrandVisualSystem, item: StackItem, block: Block, fmt: str) -> tuple[int, int]:
    width = block.box[2] * CANVAS_WIDTH
    height = block.box[3] * CANVAS_HEIGHT[fmt]
    size, faces = _size(item), system.typography
    if item.type in ("body", "note"):
        most = min(_paragraph(system, item, block, width, height), item.max_chars or _MAX_BODY)
        ideal = most * 2 // 3
        if item.slot in TIP_SLOTS and not item.max_chars:
            most = max(most, tip_room(system, item, block, fmt))
            # a story also keeps lines for the hours and the address, which few have: counted, no
            # line is left, and «comfortable 0» asks for no text at all
            ideal = ideal or most * 3 // 5
        return ideal, most
    face = faces.label if item.type == "tag" else faces.display
    if item.type == "tag":
        width -= 1.9 * size  # its own padding
    elif item.type in ("flag", "price"):
        width -= 1.15 * size * _MIN_LINE_SCALE  # the banner's padding
    cap = {"headline": _MAX_HEADLINE_LINE, "tag": _MAX_LABEL}.get(item.type, _MAX_BODY)
    most = min(cap, _chars(width, size * _MIN_LINE_SCALE, face))
    return min(most, _chars(width, size * _IDEAL_LINE_SCALE, face)), most


def read_recipe(system: BrandVisualSystem, recipe_id: str) -> RecipeSlots:
    recipe: Recipe = system.recipes[recipe_id]
    found: dict[str, Slot] = {}
    unknown: dict[str, None] = {}
    fixed: list[str] = []

    def add(slot: Slot) -> None:
        """One slot per path; read twice, it must fit in both places."""
        prior = found.get(slot.path)
        if prior is None:
            found[slot.path] = slot
        elif prior.kind is not slot.kind:
            unknown[slot.path] = None
        elif slot.maximum < prior.maximum:
            found[slot.path] = slot

    for block in recipe.blocks:
        if block.type == "text_stack":
            for item in block.items:
                if item.slot:
                    kind = _kind_of(item.type, item.slot)
                    if kind is None:
                        unknown[item.slot] = None
                        continue
                    add(
                        Slot(
                            item.slot, kind, item.type, *_limits(system, item, block, recipe.format)
                        )
                    )
                elif item.text:
                    fixed.append(item.text)
            continue
        if block.type not in _BLOCK_SLOTS:
            continue  # decoration
        default, kind = _BLOCK_SLOTS[block.type]
        if kind is SlotKind.SEAL and system.components.stamp.variant == "none":
            continue
        if kind is SlotKind.RIBBON and not system.components.ticker.enabled:
            continue
        path = block.slot or default
        if block.type == "info_list" and _FACT_NAMES.get(path.rsplit(".", 1)[-1]) is not kind:
            unknown[path] = None
            continue
        limit = {SlotKind.RIBBON: RIBBON_PHRASE_MAX, SlotKind.SEAL: SEAL_LIMITS[0]}.get(kind, 0)
        add(Slot(path, kind, block.type, limit * 2 // 3, limit))
    return RecipeSlots(
        recipe=recipe_id,
        format=recipe.format,
        slots=tuple(found.values()),
        unknown=tuple(unknown),
        fixed_texts=tuple(fixed),
    )


def read_recipes(system: BrandVisualSystem) -> Mapping[str, RecipeSlots]:
    """Every recipe of the style, in a stable order (``jsonb`` keeps none)."""
    return {name: read_recipe(system, name) for name in sorted(system.recipes)}
