"""The loader that shows before the app's JavaScript and stylesheet (`ui/boot_loader.py`)."""

from __future__ import annotations

import re
from pathlib import Path

from .ui.boot_loader import SPINNER_CSS, boot_loader

_SHEET = (Path(__file__).resolve().parents[1] / "assets" / "qualify.css").read_text("utf-8")


def _flat(css: str) -> str:
    return re.sub(r"\s+", "", re.sub(r"/\*.*?\*/", "", css, flags=re.S))


def test_the_spinner_rules_are_the_ones_of_the_design_system() -> None:
    sheet = _flat(_SHEET)
    keyframes = SPINNER_CSS.split("@keyframes")[1:]
    assert len(keyframes) == 2
    for name in keyframes:
        assert _flat(f"@keyframes{name}") in sheet

    for selector, body in re.findall(r"(\.q-spinner[^{]*)\{([^}]*)\}", SPINNER_CSS):
        rule = re.search(re.escape(_flat(selector)) + r"\{([^}]*)\}", sheet)
        assert rule, selector
        ours, theirs = set(_flat(body).split(";")), set(rule[1].split(";"))
        assert ours <= theirs | {""}, selector


def test_it_says_it_is_loading_once_and_only_to_screen_readers() -> None:
    rendered = str(boot_loader())

    assert rendered.count('role:"status"') == 1
    assert rendered.count("Cargando") == 1
    assert '"aria-hidden":"true"' in rendered


def test_its_css_survives_being_prerendered() -> None:
    css = re.search(r'"style",\{[^}]*\},(".*?[^\\]")', str(boot_loader()), flags=re.S)
    assert css
    assert not set("<>&'") & set(css[1])
    assert "prefers-reduced-motion" in css[1]
