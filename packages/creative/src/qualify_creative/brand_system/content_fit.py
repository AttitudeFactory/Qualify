"""What does not fit in a recipe, known before anything is paid (m-25382003).

A recipe that cannot take the business's texts must not be offered: once drawn, the render gate
would refuse the piece, already paid. ``content_problems`` answers for one recipe and
``fitting_recipes`` for every recipe of the piece, so the caller picks one that does fit.

Prices and seals have a limit in the recipe itself (``max_chars``, ``max_ref_chars``), proven by
drawing the longest ones with every family. Titles, tags, opening hours, notes and handles are
measured with the letters of the style's own faces (``font_widths.vN.json``), at the smallest size
the template draws them (``BrandStill.tsx``: ``Headline``, ``Tag``, ``bannerWidth``,
``widestWord``).

A title with a least size (``legibility.min_title_px``, library v3) takes up to ``title_lines``
lines, so its height counts too: it is added to what the rest of its stack needs.

A style with no least sizes at all (library v1, a ported one) has one measure: each line of its
title, which the template shrinks to ``_LEAST_SHARE`` of its size and no further.

NOT covered, only the render gate knows: the texts of a ``body`` item (a product's description,
which a model writes to a length of its own, and the address of the hours recipes), a font file of
the brand and, up to v2, a stack that is too tall although each of its lines fits.
"""

from __future__ import annotations

import json
import math
import re
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from functools import lru_cache
from typing import Any

from qualify_creative.brand_system.compile import fill_tags
from qualify_creative.brand_system.library import FONTS_VERSION, HERE, LIBRARY_VERSION, load_library

#: The slot a stamp reads when its block names none (as ``BrandStill.tsx``).
_STAMP_SLOT = "product.stamp"
_CANVAS = 1080
_HEIGHT = {"4:5": 1350, "1:1": 1080, "9:16": 1920}
#: The template's ``MIN_STACK_SCALE``: a text is drawn this much larger than the least size.
_STACK_SCALE = 0.85
#: Kerning and rounding, which the width of each letter does not know.
_MARGIN = 1.02
#: What a title without a least size keeps of its own (``Headline``: ``size * 0.4``).
_LEAST_SHARE = 0.4
#: Default sizes of the items measured here (``DEFAULT_SIZE``) and gaps (``DEFAULT_GAP``).
_SIZE = {"headline": 112, "tag": 30, "note": 30, "body": 38, "price": 96, "flag": 84}
#: The template's text and plain advance (``fit.ts``, ``readsAs``).
_READ = "la crema de queso con pollo dorado y papas recien hechas"
_PLAIN = 0.48
_GAP = {"headline": 24, "body": 20, "price": 40, "flag": 40, "note": 30}
#: Height of an item, in sizes of its text, and of each more line of a tag.
_TALL = {"tag": 2.2, "price": 1.45, "flag": 1.5}
_TAG_LINE = 1.12
#: A second price (``PriceItem``): the share of its size the first one keeps before the other goes
#: under it, what the second takes beside its letters, its height in its own size, and its gap.
_CODE_BELOW = 0.75
_REF_AROUND, _REF_TALL, _REF_GAP = 81, 1.9, 18
#: Letters of both prices that share a line in every typeface (``ONE_LINE_PRICES``).
_ONE_LINE_PRICES = 22
#: Letters of a price, and of a second one, that every typeface draws whole in a column beside the
#: photo (``COLUMN_PRICE``).
_COLUMN_PRICE = (9, 10)
#: What a title takes over its lines, px: the air a tail or an accent asks of the next line
#: (``LINE_AIR``), the band behind its last line, and what moves it away from the label above.
_LINE_AIR, _BAND, _LABEL_AIR = 12, 20, 16
#: Faces whose capitals hang under their line, and what a line of theirs takes, em.
_DEEP_FACES, _DEEP = frozenset({"Pacifico", "Peralta"}), 1.3
_TAG_PADDING = 1.9
#: What a seal of the longest words grows in the widest faces.
_WIDE_SEAL = 1.2
#: Letter spacing of a note whose longest word needs the room (``TIGHT_NOTE``).
_TIGHT_NOTE = 0.02
#: The one it has when there is room (``NOTE_SPACING``).
_NOTE_SPACING = 0.16
#: A banner (``FLAG_PAD``, both sides, and the share of its tips past the box), its letter spacing.
_BANNER = {"pennant": (1.15, 0.04), "double": (1.8, 0.08), "arrow": (1.3, 0.04), "rect": (1.0, 0)}
_BANNER_SPACING = -0.04


@lru_cache
def _widths(version: int = FONTS_VERSION) -> dict[str, dict[str, int]]:
    data = json.loads((HERE / f"font_widths.v{version}.json").read_text("utf-8"))
    return {k: dict(zip(data["letters"], row, strict=True)) for k, row in data["faces"].items()}


def _measure(face: Mapping[str, Any], weight: int, spacing: float, *, upper: bool) -> Any:
    """``text, size -> px`` in a face, or ``None`` for a font that is not in the closed list."""
    mine = {}
    for name, row in _widths().items():
        family, _, drawn = name.rpartition(" ")
        if family == face["family"]:
            mine[int(drawn)] = row
    if face.get("src") or not mine:
        return None
    row = mine[min(mine, key=lambda w: (abs(w - weight), w))]
    widest = max(row.values())

    def width(text: str, size: float) -> float:
        shown = text.upper() if upper else text
        return size * _MARGIN * sum(row.get(c, widest) / 1000 + spacing for c in shown)

    return width


def width_of(face: Mapping[str, Any], weight: int) -> Callable[[str, float], float] | None:
    """How wide a text is in a face, as written; ``None`` for a font that is not in the list."""
    return _measure(face, weight, face.get("letter_spacing_em") or 0, upper=False)


def least_title(min_title_px: int) -> int:
    """The least size of a title inside its stack, which may still shrink as a whole."""
    return math.ceil(min_title_px / _STACK_SCALE)


def title_height(face: Mapping[str, Any], size: float, lines: int) -> float:
    """The most px that a title takes, with the air of its accents, its band and its label."""
    line = _DEEP if face["family"] in _DEEP_FACES else face.get("line_height") or 0.98
    return (lines * line * size + (lines - 1) * _LINE_AIR + _BAND + _LABEL_AIR) * _MARGIN


def _at(content: Mapping[str, Any], path: str) -> Any:
    node: Any = content
    for key in path.split("."):
        node = node.get(key) if isinstance(node, Mapping) else None
    return node


def _text(value: Any) -> str:
    return str(value).strip() if isinstance(value, str | int) else ""


def _in_two_lines(text: str) -> list[list[str]]:
    words = text.split()
    pairs = [[" ".join(words[:i]), " ".join(words[i:])] for i in range(1, len(words))]
    return pairs or [[" ".join(words)]]


def _lines_of(width: Callable[[str, float], float], text: str, room: float, size: float) -> int:
    """The fewest lines a text takes; a word wider than the room counts as one."""
    lines, line = 1, ""
    for word in text.split():
        longer = f"{line} {word}".strip()
        if line and width(longer, size) > room:
            lines, line = lines + 1, word
        else:
            line = longer
    return lines


def _tall_title_fits(
    width: Callable[[str, float], float],
    room: float,
    size: float,
    most: int,
    tall: Callable[[str, int], float],
    height: float,
) -> Any:
    """A title that takes up to ``most`` lines before it shrinks under its least size."""

    def fits(text: str) -> bool:
        words = " ".join(text.replace("|", " ").split())
        if any(width(word, size) > room for word in words.split()):
            return False
        lines = _lines_of(width, words, room, size)
        return lines <= most and tall(words, max(2, lines)) <= height

    return fits


def _title_fits(width: Callable[[str, float], float], room: float, size: float) -> Any:
    def fits(text: str) -> bool:
        halves = [h.strip() for h in text.split("|")]
        ways = [halves] if len(halves) == 2 else _in_two_lines(text)
        return any(all(width(line, size) <= room for line in way) for way in ways)

    return fits


def _split_title(text: str, how: str) -> list[str]:
    """The lines of a title as the template splits it (``splitTitle``)."""
    halves = [h.strip() for h in text.split("|")]
    words = text.split()
    if len(halves) != 2:
        at = {"none": len(words), "last_word": max(1, len(words) - 1)}.get(how, 1)
        halves = [" ".join(words[:at]), " ".join(words[at:])]
    return [line for line in halves if line]


def _shrunk_title_fits(
    item: Mapping[str, Any], block: Mapping[str, Any], document: Mapping[str, Any]
) -> Callable[[str], bool] | None:
    """Whether each line of a title fits in a style that asks for no least size.

    Without ``_MARGIN``: the letters of a line draw a little closer than their widths add up to,
    and refusing a title that is drawn well is worse than drawing one the gate refuses.
    """
    face = document["typography"]["display"]
    spacing = face.get("letter_spacing_em") or 0
    width = _measure(face, face["weight"], spacing, upper=bool(face.get("uppercase")))
    if width is None:
        return None
    size = _LEAST_SHARE * (item.get("size") or _SIZE["headline"])
    room = block["box"][2] * _CANVAS * _MARGIN
    how = ((document.get("components") or {}).get("headline") or {}).get("split") or "first_word"
    return lambda text: all(width(line, size) <= room for line in _split_title(text, how))


def _tag_fits(width: Callable[[str, float], float], room: float, size: float) -> Any:
    def fits(text: str) -> bool:
        ways = [[text], *_in_two_lines(text)]
        return any(all(width(line, size) <= room for line in way) for way in ways)

    return fits


def _words_fit(width: Callable[[str, float], float], room: float, size: float) -> Any:
    def fits(text: str) -> bool:
        plain = re.sub(r"\*\*|\[\[|\]\]", "", text)
        # what is between «__» never breaks
        words = [w for part in plain.split("__")[::2] for w in part.split()]
        return all(width(w, size) <= room for w in words + plain.split("__")[1::2])

    return fits


def _hours_fit(
    big: Callable[[str, float], float],
    small: Callable[[str, float], float],
    room: float,
    size: float,
    item: Mapping[str, Any],
) -> Any:
    """One line in a banner, «8 AM <<a>> 5 PM»: its padding, where its tips are, holds no text.

    At the least size of a banner the small word is as large as the rest.
    """
    padding, tips = _BANNER[item.get("shape") or "double"]

    def fits(text: str) -> bool:
        wide = padding * size
        parts = [p for p in re.split(r"(<<.+?>>)", text) if p.strip()]
        for i, part in enumerate(parts):
            if part.startswith("<<"):
                wide += small(part[2:-2], size) + (0.5 * size if i else 0)
            else:
                wide += big(part.strip(), size)
            wide += 0.1 * size if i else 0
        return (wide + 12) * (1 - tips) <= room

    return fits


def _shown(text: str) -> str:
    """Without the marks of the small words, which are not drawn."""
    return re.sub(r"<<|>>", "", text)


def _longest(text: str, fits: Callable[[str], bool]) -> int:
    """How many characters of ``text`` would fit, by whole words; by letters for a single one."""
    words = text.split()
    for n in range(len(words) - 1, 0, -1):
        if fits(" ".join(words[:n])):
            return len(_shown(" ".join(words[:n])))
    return next((n for n in range(len(words[0]) - 1, 0, -1) if fits(words[0][:n])), 0)


def _reads_as(width: Callable[[str, float], float]) -> float:
    """How large a face reads next to a plain one, never more than 1: the template also looks at how
    tall its letters are, which this table does not know."""
    return min(1.0, math.sqrt(width(_READ, 1) / len(_READ) / _PLAIN))


def read_size(face: Mapping[str, Any], size: float) -> float:
    """What the template draws a description of ``size`` at (``readSize``), for a style that asks for
    a least one (``legibility.min_body_px``); a font that is not in the list keeps its size."""
    width = width_of(face, face["weight"])
    return size / _reads_as(width) if width else size


def _second_price(
    item: Mapping[str, Any],
    size: float,
    document: Mapping[str, Any],
    content: Mapping[str, Any],
    room: float,
) -> float:
    """Px a second price adds: none beside the first one, a line of its own when it goes under."""
    second = _text(_at(content, f"{item['slot']}_ref"))
    face = document["typography"]["display"]
    width = _measure(face, face["weight"], -0.02, upper=False)
    if not second or width is None:
        return 0
    own = math.ceil(document["legibility"]["min_text_px"] / _STACK_SCALE)
    value = _at(content, item["slot"])
    amount = _text(value.get("amount")) if isinstance(value, Mapping) else _text(value)
    first = (_CODE_BELOW + 1) * size + width(amount, _CODE_BELOW * size)
    beside = first + width(second, own) + _REF_AROUND <= room
    return 0 if beside and not item.get("ref_below") else _REF_TALL * own + _REF_GAP


def _around(
    title: Mapping[str, Any],
    block: Mapping[str, Any],
    document: Mapping[str, Any],
    content: Mapping[str, Any],
    room: float,
) -> float:
    """Px the other items of a title's stack take, with their gaps; the title's own included."""
    used = 0.0
    for index, item in enumerate(block["items"]):
        kind = item["type"]
        value = _at(content, item["slot"]) if item.get("slot") else item.get("text")
        if not value:
            continue
        gap = item.get("space_before", -1)
        used += (gap if gap >= 0 else _GAP.get(kind, 0)) if index else 0
        if item is title:
            continue
        other = item.get("size_with")
        with_other = other and _at(content, other["slot"])
        size = other["size"] if with_other else item.get("size") or _SIZE.get(kind, 0)
        used += _TALL.get(kind, 0) * size
        if kind == "price":
            used += _second_price(item, size, document, content, room)
        if kind not in ("tag", "body", "note"):
            continue
        face = document["typography"]["body" if kind == "body" else "label"]
        spacing = _NOTE_SPACING if kind == "note" else face.get("letter_spacing_em") or 0
        upper = kind != "body" and bool(face.get("uppercase"))
        weight = face["weight"] if kind == "body" else 900
        width = _measure(face, weight, spacing, upper=upper)
        if width is None:
            continue
        if kind == "body" and document["legibility"].get("min_body_px"):
            size /= _reads_as(width)
        if kind == "tag":
            wide = width(_text(value), size) > room - _TAG_PADDING * size
            used += _TAG_LINE * size if wide else 0
        else:
            line = item.get("line_height") or (1.5 if kind == "note" else face["line_height"])
            used += _lines_of(width, _text(value), room, size) * line * size
    return used


def _fit_of(
    item: Mapping[str, Any],
    block: Mapping[str, Any],
    document: Mapping[str, Any],
    content: Mapping[str, Any],
    fmt: str,
) -> Callable[[str], bool] | None:
    """Whether a text fits this item, as the template draws it; ``None`` = not measured."""
    least = math.ceil(document["legibility"]["min_text_px"] / _STACK_SCALE)
    boxes = [block["box"], block.get("wide_logo_box"), block.get("tall_logo_box")]
    room = min(box[2] for box in boxes if box) * _CANVAS  # the logo is not known here
    faces = document["typography"]
    kind = item["type"]
    if kind == "headline":
        face = faces["display"]
        spacing = face.get("letter_spacing_em") or 0
        width = _measure(face, face["weight"], spacing, upper=bool(face.get("uppercase")))
        least_title = document["legibility"].get("min_title_px")
        if width is None or not least_title:
            return width and _title_fits(width, room, least)
        size = math.ceil(least_title / _STACK_SCALE)

        upper = bool(face.get("uppercase"))
        band = document["components"]["headline"].get("variant") == "highlight_second"

        def tall(text: str, lines: int) -> float:
            reach = sum(bool(unicodedata.decomposition(c)) for c in text) if upper else 0
            reach += 0 if upper else sum(c in "gjpqy" for c in text)
            air = min(reach, lines - 1) * _LINE_AIR + (_BAND if band else 0) + _LABEL_AIR
            line = _DEEP if face["family"] in _DEEP_FACES else face.get("line_height") or 0.98
            return (lines * line * size + air) * _MARGIN

        most = document["legibility"].get("title_lines", 2)

        def in_box(box: Sequence[float]) -> Callable[[str], bool]:
            across = box[2] * _CANVAS
            height = box[3] * _HEIGHT[fmt] / _STACK_SCALE
            height -= _around(item, block, document, content, across)
            return _tall_title_fits(width, across, size, most, tall, height)

        ways = [in_box(box) for box in boxes if box]
        return lambda text: all(fits(text) for fits in ways)
    size = item.get("size") or _SIZE.get(kind, 0)
    if kind == "tag":
        face = faces["label"]
        spacing = face.get("letter_spacing_em") or 0
        width = _measure(face, 900, spacing, upper=bool(face.get("uppercase")))
        return width and _tag_fits(
            width, room - _TAG_PADDING * size, max(size * 0.5, min(size, least))
        )
    if kind == "flag":
        face, side = faces["display"], faces["body"]
        big = _measure(face, face["weight"], _BANNER_SPACING, upper=bool(face.get("uppercase")))
        small = _measure(side, 900, 0, upper=False)
        return big and small and _hours_fit(big, small, room, least, item)
    if kind == "note":
        face = faces["label"]
        width = _measure(face, 900, _TIGHT_NOTE, upper=bool(face.get("uppercase")))
        return width and _words_fit(width, room, document["legibility"]["min_text_px"])
    return None


def _placed(
    blocks: Sequence[Mapping[str, Any]], content: Mapping[str, Any]
) -> list[Mapping[str, Any]]:
    """The blocks as the template places them (``placed``) without a price or a description."""

    def says(kind: str) -> bool:
        slots = [i.get("slot") for b in blocks for i in b.get("items") or [] if i["type"] == kind]
        values = [_at(content, slot) for slot in slots if slot]
        return any(_text(v.get("amount") if isinstance(v, Mapping) else v) for v in values)

    def long(block: Mapping[str, Any], item: Mapping[str, Any]) -> bool:
        value, second = _at(content, item["slot"]), _text(_at(content, f"{item['slot']}_ref"))
        amount = _text(value.get("amount") if isinstance(value, Mapping) else value)
        column = (block.get("no_text_box") or [0, 0, 1])[2] < 0.5
        if column and (len(amount) > _COLUMN_PRICE[0] or len(second) > _COLUMN_PRICE[1]):
            return True
        return bool(second) and len(amount + second) > _ONE_LINE_PRICES

    price, text = says("price"), says("body")
    prices = [(b, i) for b in blocks for i in b.get("items") or [] if i["type"] == "price"]
    if price and (text or any(long(b, i) for b, i in prices if i.get("slot"))):
        # two long prices take two lines, and a long one the whole width: the room of the text
        return list(blocks)
    key = "no_text_box" if price else "no_price_box" if text else "alone_box"
    return [{**b, "box": b[key]} if b.get(key) else b for b in blocks]


def _in_safe_zone(block: Mapping[str, Any]) -> bool:
    """Whether Instagram leaves this block of a story in sight, its turn included."""
    layout = load_library(LIBRARY_VERSION).layout
    top, bottom = layout.story_safe_y if layout else (0, _HEIGHT["9:16"])
    turn = math.radians(abs(block.get("rotate_deg") or 0))
    _, y, w, h = block["box"]
    tall = h * _HEIGHT["9:16"]
    turned = (tall * math.cos(turn) + w * _CANVAS * math.sin(turn)) * _WIDE_SEAL
    middle = y * _HEIGHT["9:16"] + tall / 2
    return top <= middle - turned / 2 and middle + turned / 2 <= bottom


def content_problems(
    document: Mapping[str, Any], recipe: str, content: Mapping[str, Any]
) -> list[str]:
    """Why ``recipe`` of a compiled style cannot draw ``content``; empty = its values fit.

    Each reason says how many characters do fit. A recipe without limits (a ported style, library
    v1) only speaks of its title.
    """
    problems = []

    def refuse(slot: str, value: str, most: int) -> None:
        problems.append(f"{recipe}: {slot} has {len(_shown(value))} characters > {most}")

    def check(slot: str, value: Any, most: int | None) -> None:
        if most is not None and len(_text(value)) > most:
            refuse(slot, _text(value), most)

    fmt = document["recipes"][recipe]["format"]
    for block in _placed(document["recipes"][recipe]["blocks"], content):
        if block["type"] == "stamp" and block.get("max_chars"):
            if document["components"]["stamp"]["variant"] == "none":
                continue
            slot = block.get("slot") or _STAMP_SLOT
            if fmt == "9:16" and _at(content, slot) and not _in_safe_zone(block):
                problems.append(f"{recipe}: {slot} leaves the safe zone of a story")
            for part, most in zip(("big", "small"), block["max_chars"], strict=True):
                check(f"{slot}.{part}", _at(content, f"{slot}.{part}"), most)
        for item in block.get("items") or []:
            slot = item.get("slot")
            if item["type"] == "price" and slot:
                value = _at(content, slot)
                amount = value.get("amount") if isinstance(value, Mapping) else value
                check(slot, amount, item.get("max_chars"))
                if amount:  # the second price is only drawn next to the first
                    check(f"{slot}_ref", _at(content, f"{slot}_ref"), item.get("max_ref_chars"))
            elif document.get("legibility"):
                if item["type"] == "note" and slot:
                    check(slot, _at(content, slot), item.get("max_chars"))
                text = _text(_at(content, slot) if slot else item.get("text"))
                fits = _fit_of(item, block, document, content, fmt) if text else None
                if fits and not fits(text):
                    refuse(slot or item["type"], text, _longest(text, fits))
            elif item["type"] == "headline":
                text = _text(_at(content, slot) if slot else item.get("text"))
                fits = _shrunk_title_fits(item, block, document) if text else None
                if fits and not fits(text):
                    refuse(slot or item["type"], text, _longest(text, fits))
    return problems


def fitting_recipes(
    document: Mapping[str, Any],
    piece: str,
    content: Mapping[str, Any],
    *,
    library_version: int = LIBRARY_VERSION,
) -> dict[str, list[str]]:
    """Every recipe of the library for ``piece`` -> why it cannot draw ``content``.

    The ones with an empty list fit: the caller offers those. When none is empty, each reason says
    how many characters that recipe takes.
    """
    own = document["recipes"].get(piece, {"blocks": []})
    items = [i for b in own["blocks"] for i in b.get("items") or [] if i["type"] == "tag"]
    tag = next((i["text"] for i in items if i.get("text")), "")
    library = load_library(library_version)
    return {
        v.id: content_problems(
            {**document, "recipes": {piece: fill_tags(v.recipe, tag)}}, piece, content
        )
        for v in (*library.variants, *library.companions)
        if v.piece == piece
    }
