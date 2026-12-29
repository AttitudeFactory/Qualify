"""m-25434920: the parts of the focus rules a browser is not needed for. The walk with the
keyboard lives in tests/e2e/test_focus_return.py."""

from __future__ import annotations

import re
from pathlib import Path

import reflex as rx

from Qualify.ui.window_focus import WINDOW_FOCUS, chat_heading, opens_chat

_ROOT = Path(__file__).resolve().parents[1]
_SHEETS = sorted((_ROOT / "assets").glob("*.css"))
_RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")


def _rules() -> list[tuple[str, str, str]]:
    found = []
    for sheet in _SHEETS:
        css = re.sub(r"/\*.*?\*/", "", sheet.read_text(encoding="utf-8"), flags=re.S)
        found += [(sheet.name, one.strip(), body) for one, body in _RULE.findall(css)]
    return found


def test_the_script_is_in_the_head_of_every_page() -> None:
    from Qualify.Qualify import app

    assert sum("__qWindowFocus" in str(part) for part in app.head_components) == 1
    # a second copy of the page's head must not listen twice
    assert WINDOW_FOCUS.lstrip().startswith("if (!window.__qWindowFocus)")


def test_every_focus_border_uses_the_one_variable() -> None:
    drawn = re.compile(r"outline(?:-color)?:\s*([^;]+)")
    wrong = [
        f"{sheet}: {selector} → {value}"
        for sheet, selector, body in _rules()
        if ":focus" in selector
        for value in drawn.findall(body)
        if value.strip() != "none" and "var(--q-focus-ring)" not in value
    ]
    assert not wrong, "\n".join(wrong)


def test_the_variable_is_an_existing_token() -> None:
    values = [
        value.strip()
        for _, _, body in _rules()
        for value in re.findall(r"--q-focus-ring:\s*([^;]+)", body)
    ]
    assert values == ["var(--accent-11)"]


def test_the_chat_marks_carry_the_chat() -> None:
    row = str(rx.el.button("Laura", custom_attrs=opens_chat(rx.Var("chat"))))
    title = str(rx.el.h2("Laura", custom_attrs=chat_heading(rx.Var("chat"))))
    assert re.search(r'"data-opens-chat"\s*:\s*chat', row), row
    assert re.search(r'"data-chat-heading"\s*:\s*chat', title), title
    assert "data-opens-chat" in WINDOW_FOCUS and "data-chat-heading" in WINDOW_FOCUS


def test_a_final_slash_is_the_same_page() -> None:
    """Production opens «/catalog/» and the app moves to «/catalog»."""
    assert WINDOW_FOCUS.count("window.location.pathname") == 1
    assert r"window.location.pathname.replace(/\/+$/, '')" in WINDOW_FOCUS
