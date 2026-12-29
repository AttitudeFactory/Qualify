"""m-25434928: a `<p>` admits no block. Walks the compiled tree of «Por responder» (chats
included) and «Tus redes»; the browser check is `tests/e2e/test_html_nesting.py`."""

from __future__ import annotations

import re
from typing import Any

import pytest

from Qualify.Qualify import connections_index, responder_index

#: Tag each component draws when it has no `as` prop (only the ones that can matter here).
_TAGS = {
    "RadixThemesBox": "div",
    "RadixThemesFlex": "div",
    "RadixThemesGrid": "div",
    "RadixThemesCard": "div",
    "RadixThemesText": "p",
    "RadixThemesHeading": "h1",
    "RadixThemesCallout.Root": "div",
    "RadixThemesCallout.Text": "p",
}
_BLOCKS = frozenset("div p h1 h2 h3 h4 h5 h6 ul ol li table form section".split())
_PORTALS = frozenset(
    f"RadixThemes{name}.Content" for name in ("Dialog", "AlertDialog", "Popover", "DropdownMenu")
)
_AS = re.compile(r'"?as"?:"(\w+)"')


def _blocks_in_paragraphs(node: Any, inside: bool = False) -> list[str]:
    if isinstance(node, list):
        return [found for child in node for found in _blocks_in_paragraphs(child, inside)]
    if not isinstance(node, dict):
        return []
    name = str(node.get("name", ""))
    tag = name.strip('"') if name.startswith('"') else _TAGS.get(name)
    for prop in node.get("props", []):
        if tag and (match := _AS.search(prop)):
            tag = match[1]
    if name in _PORTALS:
        inside = False
    found = [f"<{tag}> {name}"] if inside and tag in _BLOCKS else []
    inside = inside or tag == "p"
    # Every other key holds children: `cond`, `match` and `foreach` branches included.
    for key, value in node.items():
        if key != "props":
            found += _blocks_in_paragraphs(value, inside)
    return found


@pytest.mark.parametrize("page", [responder_index, connections_index])
def test_no_block_inside_a_paragraph(page: Any) -> None:
    assert _blocks_in_paragraphs(page().render()) == []
