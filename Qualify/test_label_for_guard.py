"""m-25463541: a label keeps its ``for``.

``rx.text(..., as_="label", html_for=x)`` sends ``htmlFor`` to the style props, so the page
gets a ``<label>`` with no ``for``: the control has no accessible name and a tap on the words
does nothing. Only ``rx.el.label`` renders it, so no other ``rx.*`` call may take
``html_for``. Helpers of ours that accept it (``form_field``) build an ``rx.el.label``.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Callable
from pathlib import Path

import pytest
import reflex as rx

from . import (
    ad_results_page,
    monthly_post_ui,
    settings_page,
    whatsapp_menu_map_ui,
    whatsapp_tab_menu,
)

_APP_ROOT = Path(__file__).resolve().parent


def _lost_for(source: str) -> list[int]:
    """Lines of the ``rx.*`` calls, other than ``rx.el.label``, that pass ``html_for``."""
    return [
        node.lineno
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
        and any(keyword.arg == "html_for" for keyword in node.keywords)
        and (name := ast.unparse(node.func)).startswith("rx.")
        and name != "rx.el.label"
    ]


def test_html_for_only_goes_to_a_real_label() -> None:
    offences = [
        f"{path.relative_to(_APP_ROOT)}:{line}"
        for path in sorted(_APP_ROOT.rglob("*.py"))
        if not path.name.startswith("test_")
        for line in _lost_for(path.read_text("utf-8"))
    ]
    assert not offences, f"use rx.el.label, these drop `for`: {offences}"


def test_why_only_rx_el_label() -> None:
    lost = rx.text("t", as_="label", html_for="field").render()
    kept = rx.el.label("t", html_for="field").render()
    assert 'htmlFor:"field"' not in lost["props"]
    assert 'htmlFor:"field"' in kept["props"]
    assert _lost_for('rx.text("t", as_="label", html_for="field")') == [1]


@pytest.mark.parametrize(
    ("component", "fields"),
    [
        (monthly_post_ui.monthly_post_card, ("monthly-post-switch", "monthly-post-kind")),
        (ad_results_page._edit_confirmation,
         ("ad-edit-budget", "ad-edit-budget-down", "ad-edit-end")),
        (settings_page.settings_index, ("morning-mail-preference",)),
        (whatsapp_menu_map_ui._choose, (whatsapp_menu_map_ui.CHOOSE_ID,)),
        (whatsapp_tab_menu._answering_switch, (whatsapp_tab_menu.ANSWERING_SWITCH_ID,)),
    ],
)  # fmt: skip
def test_each_label_points_at_its_control(
    component: Callable[[], rx.Component], fields: tuple[str, ...]
) -> None:
    rendered = str(component())
    labelled = set(re.findall(r'htmlFor:"([^"]+)"', rendered))
    ids = set(re.findall(r'(?<![\w-])id:"([^"]+)"', rendered))
    assert set(fields) <= labelled, "a label lost its `for`"
    assert set(fields) <= ids, "a label points at an id nothing has"
