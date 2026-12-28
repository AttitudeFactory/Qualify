"""CONS-12 (m-25418614, docs/design-system.md §12.8): one reading column — 45 rem, on the
left — asked of the shell pieces, never written by a screen."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
import reflex as rx

from .ui import layout, steps
from .ui import tokens as T

_APP = Path(__file__).resolve().parent
_CSS = (_APP.parent / "assets" / "qualify.css").read_text()

#: page module -> how many `page_body` / `step_frame` calls ask for the reading column
_SCREENS = {
    "ad_forms_page.py": 1,
    "brand_answers.py": 1,
    "brand_minimal.py": 5,
    "business_info_page.py": 6,
    "create_gallery_page.py": 1,
    "creative_wizard_pages.py": 4,
    "data_post_page.py": 4,
    "investment_profile_page.py": 4,
    "promotion_page.py": 1,
    "publishing_page.py": 1,
    "settings_page.py": 1,
    "brand_style_choice_page.py": 1,
    "whatsapp_page.py": 1,
}
#: screens whose page column was written by hand
_HAND_WRITTEN = (
    "brand_answers.py",
    "brand_kit_editor.py",
    "brand_minimal.py",
    "brand_proposal.py",
    "brand_style_choice_page.py",
    "business_info_page.py",
    "content_generator.py",
    "create_gallery_page.py",
    "creative_wizard_pages.py",
    "data_post_page.py",
    "investment_profile_page.py",
    "settings_page.py",
)


def _body() -> rx.Component:
    return layout.page_body(rx.text("x"), width="read")


def _frame(**kwargs: object) -> str:
    return str(steps.step_frame(rx.text("x"), head=rx.box(), foot=rx.box(), step=1, **kwargs))


def test_page_body_reads_only_when_asked() -> None:
    assert "q-body-read" in str(_body())
    assert "q-body-read" not in str(layout.page_body(rx.text("x")))


def test_step_frame_passes_the_width() -> None:
    assert "q-body-read" in _frame(width="read")
    assert "q-body-read" not in _frame()


def test_the_width_may_be_a_var() -> None:
    width = rx.cond(rx.Var.create(True), "full", "read")
    assert "q-body-read" in str(layout.page_body(width=width))
    assert "q-body-read" in _frame(width=width)


def test_an_unknown_width_is_refused() -> None:
    with pytest.raises(ValueError):
        layout.page_body(width="narrow")


def test_the_css_holds_the_one_measure() -> None:
    assert "--q-read-max: 45rem;" in _CSS
    assert ".q-body-read > * { max-width: var(--q-read-max); }" in _CSS
    assert ".q-body-read ~ .q-step-slot" in _CSS
    assert T.READ_MAX == "var(--q-read-max)"


def _tree(name: str) -> ast.Module:
    return ast.parse((_APP / name).read_text())


def _asks_for_read(call: ast.Call) -> bool:
    """`width=` that is, or may be, "read" — or a parameter handed down."""
    name = getattr(call.func, "id", "")
    if name not in {"page_body", "step_frame"}:
        return False
    return any(
        keyword.arg == "width"
        and (
            "'read'" in ast.dump(keyword.value)
            or (isinstance(keyword.value, ast.Name) and keyword.value.id == "width")
        )
        for keyword in call.keywords
    )


@pytest.mark.parametrize("name", sorted(_SCREENS))
def test_the_screen_uses_the_option(name: str) -> None:
    calls = [node for node in ast.walk(_tree(name)) if isinstance(node, ast.Call)]
    assert sum(map(_asks_for_read, calls)) == _SCREENS[name]


@pytest.mark.parametrize("name", _HAND_WRITTEN)
def test_the_screen_writes_no_column_of_its_own(name: str) -> None:
    for node in ast.walk(_tree(name)):
        if isinstance(node, ast.Constant):
            assert node.value not in ("32rem", "34rem", "40rem", "46rem"), node.lineno
        if isinstance(node, ast.keyword) and node.arg == "margin_x":
            assert not (isinstance(node.value, ast.Constant) and node.value.value == "auto")
