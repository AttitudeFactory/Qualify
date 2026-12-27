"""One icon size and one radius per button, decided in the CSS (CONS-7, m-25418610).

`rx.icon_button` rewrites its glyph's size by Radix size, so only these rules hold it. Pure
text: no Reflex import.
"""

from __future__ import annotations

import re
from pathlib import Path

_ASSETS = Path(__file__).resolve().parent.parent / "assets"

_SKIN = ".radix-themes :is(.rt-Button, .rt-IconButton)"
_SMALL = ".radix-themes .rt-Button.rt-r-size-1"
_CHIP = ".radix-themes .rt-Button[aria-pressed]"
_BUSY = ' > span[style*="display: contents"]'


def _rules(name: str) -> list[tuple[list[str], str]]:
    """Every innermost rule as (selectors, body), comments dropped."""
    text = re.sub(r"/\*.*?\*/", "", (_ASSETS / name).read_text(encoding="utf-8"), flags=re.S)
    return [
        ([" ".join(s.split()) for s in re.split(r",(?![^()]*\))", head)], body)
        for head, body in re.findall(r"([^{};]+)\{([^{}]*)\}", text)
    ]


def _measures(selector: str, prop: str) -> list[str]:
    return [
        value
        for selectors, body in _rules("qualify.css")
        if selector in selectors
        for value in re.findall(rf"(?<![\w-]){prop}:\s*([^;]+);", body)
    ]


def test_button_glyphs_keep_their_size() -> None:
    wanted = {
        f"{_SKIN} > svg.lucide": "18px",
        f"{_SKIN}{_BUSY} > svg.lucide": "18px",
        f"{_SMALL} > svg.lucide": "14px",
        f"{_SMALL}{_BUSY} > svg.lucide": "14px",
        f"{_CHIP} > svg.lucide-check": "14px",
        f"{_CHIP}{_BUSY} > svg.lucide-check": "14px",
    }
    for selector, size in wanted.items():
        for prop in ("width", "height"):
            assert _measures(selector, prop) == [size], (selector, prop)


def test_a_long_label_does_not_squeeze_the_glyph() -> None:
    assert _measures(f"{_SKIN} > svg.lucide", "flex-shrink") == ["0"]


def test_button_radius_is_14_and_10_in_size_1() -> None:
    assert _measures(_SKIN, "border-radius") == ["14px"]
    assert _measures(f"{_SKIN}.rt-r-size-1", "border-radius") == ["10px"]


def test_no_other_rule_changes_a_button_radius_but_the_known_two() -> None:
    """The trend list's flat row and the round orbit trigger are the exceptions."""
    others = {
        selector
        for path in _ASSETS.glob("*.css")
        for selectors, body in _rules(path.name)
        if "radius" in body
        for selector in selectors
        if re.search(r"rt-(Base|Icon)?Button(?![\w-])", selector)
    }
    assert others == {
        _SKIN,
        f"{_SKIN}.rt-r-size-1",
        ".radix-themes .rt-Button.q-trend-row",
        ".rt-IconButton.q-orbit-trigger",
    }
