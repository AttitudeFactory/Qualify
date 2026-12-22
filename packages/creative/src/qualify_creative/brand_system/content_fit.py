"""What does not fit in a recipe, known before anything is paid (m-25382003).

A recipe of the library says how long a price and a stamp it draws whole with ANY font of the
closed list, at a size that is still read (``max_chars``, ``max_ref_chars``; proven by drawing the
longest ones with every family). A recipe that cannot take the business's value must not be
offered: once drawn, the render gate would refuse the piece.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

#: The slot a stamp reads when its block names none (as ``BrandStill.tsx``).
_STAMP_SLOT = "product.stamp"


def _at(content: Mapping[str, Any], path: str) -> Any:
    node: Any = content
    for key in path.split("."):
        node = node.get(key) if isinstance(node, Mapping) else None
    return node


def _text(value: Any) -> str:
    return str(value).strip() if isinstance(value, str | int) else ""


def content_problems(
    document: Mapping[str, Any], recipe: str, content: Mapping[str, Any]
) -> list[str]:
    """Why ``recipe`` of a compiled style cannot draw ``content``; empty = its values fit.

    A recipe without limits (a ported style, library v1) has nothing to say.
    """
    problems = []

    def check(slot: str, value: Any, most: int | None) -> None:
        if most is not None and len(_text(value)) > most:
            problems.append(f"{recipe}: {slot} has {len(_text(value))} characters > {most}")

    for block in document["recipes"][recipe]["blocks"]:
        if block["type"] == "stamp" and block.get("max_chars"):
            if document["components"]["stamp"]["variant"] == "none":
                continue
            slot = block.get("slot") or _STAMP_SLOT
            for part, most in zip(("big", "small"), block["max_chars"], strict=True):
                check(f"{slot}.{part}", _at(content, f"{slot}.{part}"), most)
        for item in block.get("items") or []:
            if item["type"] != "price" or not item.get("slot"):
                continue
            slot = item["slot"]
            value = _at(content, slot)
            amount = value.get("amount") if isinstance(value, Mapping) else value
            check(slot, amount, item.get("max_chars"))
            if amount:  # the second price is only drawn next to the first
                check(f"{slot}_ref", _at(content, f"{slot}_ref"), item.get("max_ref_chars"))
    return problems
