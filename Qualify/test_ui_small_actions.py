"""`copy_button` and `help_popover` (m-25464049), and the screens that use them. Pure
component construction: no page, no server, so it runs in the offline gate."""

from __future__ import annotations

from typing import Any

import reflex as rx

from Qualify import content_generator, leads_page
from Qualify.ui import tokens as T
from Qualify.ui.small_actions import copy_button, help_popover


class _Words(rx.State):
    text: str = "hola"
    label: str = "Copiar"


def _find(component: Any, tag: str) -> list[Any]:
    """Every component drawn with the HTML or React tag ``tag``, looking inside conds."""
    found = []
    if getattr(component, "tag", None) == tag:
        found.append(component)
    for child in getattr(component, "children", []):
        found += _find(child, tag)
    return found


def _one(component: Any, tag: str) -> Any:
    (found,) = _find(component, tag)
    return found


def _words(text: str) -> str:
    """`text` as it reads inside a rendered tree turned into a string."""
    return repr(str(rx.Var.create(text)))[1:-1]


def test_copy_button_copies_and_says_so() -> None:
    button = copy_button(_Words.text, "Copiar", "Texto copiado")
    click = str(button.render())
    assert "writeText" in click and "Texto copiado" in click
    assert str(button.type) == '"button"'
    assert str(button.variant) == '"soft"' and str(button.size) == '"2"'
    assert T.TAP in str(button.style)
    assert f"'size:{T.ICON_SM}'" in click  # the icon


def test_copy_button_takes_overrides_and_a_var_label() -> None:
    button = copy_button(
        "x", _Words.label, "Copiado", variant="solid", size="3", color_scheme="gray"
    )
    assert str(button.variant) == '"solid"' and str(button.size) == '"3"'
    assert str(button.color_scheme) == '"gray"'
    assert "label" in str(button.render())
    assert "'size:16'" in str(button.render())


def test_help_popover_is_named_titled_and_exactly_the_tap_target() -> None:
    popover = help_popover("Alcance", "Personas que lo vieron")
    button = _one(popover, "IconButton")
    assert button.custom_attrs["aria-label"] == "Qué quiere decir Alcance"
    assert _words("¿Cómo lo contamos?") in str(popover.render())
    assert str(button.style["minWidth"]) == str(button.style["minHeight"]) == f'"{T.TAP}"'
    override = button.style["&&"]
    assert str(override["boxSizing"]) == '"border-box"' and str(override["margin"]) == '"0"'


def test_help_popover_takes_a_title_and_a_var_label() -> None:
    popover = help_popover(_Words.label, _Words.text, title="De dónde sale")
    assert _words("De dónde sale") in str(popover.render())
    assert "label" in str(_one(popover, "IconButton").custom_attrs["aria-label"])


def test_the_generator_copies_confirm_and_are_44px() -> None:
    for block in (
        content_generator._post_text(),
        content_generator._copy_block("Etiquetas", _Words.text, "Etiquetas copiadas"),
    ):
        button = _one(block, "Button")
        assert T.TAP in str(button.style)
        assert str(button.size) == '"2"' and str(button.variant) == '"soft"'
    assert "Texto copiado" in str(content_generator._post_text().render())
    script = str(content_generator._script_result().render())
    assert "Guion copiado" in script


def test_the_form_link_copy_stays_filled_and_big() -> None:
    button = _one(leads_page._form_link_action(), "Button")
    assert str(button.variant) == '"solid"' and str(button.size) == '"3"'
    assert T.TAP in str(button.style)
