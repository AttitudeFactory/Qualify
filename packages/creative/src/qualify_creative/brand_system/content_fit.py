"""What does not fit in a recipe, known before anything is paid (m-25382003).

A recipe that cannot take the business's texts must not be offered: once drawn, the render gate
would refuse the piece, already paid. ``content_problems`` answers for one recipe and
``fitting_recipes`` for every recipe of the piece, so the caller picks one that does fit.

Prices and seals have a limit in the recipe itself (``max_chars``, ``max_ref_chars``), proven by
drawing the longest ones with every family. Titles, tags, opening hours, notes and handles are
measured with the letters of the style's own faces (``font_widths.vN.json``), at the smallest size
the template draws them (``BrandStill.tsx``: ``Headline``, ``Tag``, ``bannerWidth``,
``widestWord``).

NOT covered, only the render gate knows: the texts of a ``body`` item (a product's description,
which a model writes to a length of its own, and the address of the hours recipes), a font file of
the brand, and a stack that is too tall although each of its lines fits.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable, Mapping
from functools import lru_cache
from typing import Any

from qualify_creative.brand_system.compile import fill_tags
from qualify_creative.brand_system.library import FONTS_VERSION, HERE, LIBRARY_VERSION, load_library

#: The slot a stamp reads when its block names none (as ``BrandStill.tsx``).
_STAMP_SLOT = "product.stamp"
_CANVAS = 1080
#: The template's ``MIN_STACK_SCALE``: a text is drawn this much larger than the least size.
_STACK_SCALE = 0.85
#: Kerning and rounding, which the width of each letter does not know.
_MARGIN = 1.02
#: Default sizes of the items measured here (``DEFAULT_SIZE``).
_SIZE = {"tag": 30, "note": 30, "body": 38}
_TAG_PADDING = 1.9
#: Letter spacing of a note whose longest word needs the room (``TIGHT_NOTE``).
_TIGHT_NOTE = 0.02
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


def _title_fits(width: Callable[[str, float], float], room: float, size: float) -> Any:
    def fits(text: str) -> bool:
        halves = [h.strip() for h in text.split("|")]
        ways = [halves] if len(halves) == 2 else _in_two_lines(text)
        return any(all(width(line, size) <= room for line in way) for way in ways)

    return fits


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


def _fit_of(
    item: Mapping[str, Any], block: Mapping[str, Any], document: Mapping[str, Any]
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
        return width and _title_fits(width, room, least)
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


def content_problems(
    document: Mapping[str, Any], recipe: str, content: Mapping[str, Any]
) -> list[str]:
    """Why ``recipe`` of a compiled style cannot draw ``content``; empty = its values fit.

    Each reason says how many characters do fit. A recipe without limits (a ported style, library
    v1) has nothing to say.
    """
    problems = []

    def refuse(slot: str, value: str, most: int) -> None:
        problems.append(f"{recipe}: {slot} has {len(_shown(value))} characters > {most}")

    def check(slot: str, value: Any, most: int | None) -> None:
        if most is not None and len(_text(value)) > most:
            refuse(slot, _text(value), most)

    for block in document["recipes"][recipe]["blocks"]:
        if block["type"] == "stamp" and block.get("max_chars"):
            if document["components"]["stamp"]["variant"] == "none":
                continue
            slot = block.get("slot") or _STAMP_SLOT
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
                fits = _fit_of(item, block, document) if text else None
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
