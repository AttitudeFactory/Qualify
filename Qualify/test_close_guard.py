"""m-25434822: the warning before closing the tab with unsaved menu or order form.

The dirty flags after save, publish and discard are covered by the menu's and form's own
tests; here, what the guard listens to and what it runs.
"""

from __future__ import annotations

import reflex as rx
from reflex_components_core.core.cond import Cond

from .close_guard import MENU_GUARD, PUBLISH_GUARD, guard_scripts
from .publishing_state import _GUARD_OFF, _GUARD_ON
from .whatsapp_tab_menu import menu_tab


def _guard(node: rx.Component, condition: str = "") -> tuple[str, rx.Component] | None:
    """The WhatsApp guard's box and the condition that mounts it."""
    if isinstance(node, Cond):
        condition = str(node.cond)
    if "__qWaGuard" in str(node.event_triggers.get("on_mount", "")):
        return condition, node
    return next((hit for child in node.children if (hit := _guard(child, condition))), None)


def test_either_unsaved_menu_or_unsaved_form_arms_the_one_guard() -> None:
    condition, _ = _guard(menu_tab())
    assert condition.startswith("pyOr(") and "pyAnd" not in condition
    assert "whats_app_menu_state.unkept" in condition
    assert "whats_app_form_state.dirty" in condition


def test_it_disarms_when_it_becomes_clean_or_leaves_the_screen() -> None:
    _, box = _guard(menu_tab())
    assert "removeEventListener" in str(box.event_triggers["on_unmount"])


def test_the_exact_scripts_of_the_two_guards() -> None:
    for name in (PUBLISH_GUARD, MENU_GUARD):
        assert guard_scripts(name) == (
            f"window.{name} = window.{name} || function (e) {{ e.preventDefault(); "
            "e.returnValue = ''; return ''; }; "
            f"window.addEventListener('beforeunload', window.{name});",
            f"if (window.{name}) {{ window.removeEventListener('beforeunload', window.{name}); }}",
        )
    assert (PUBLISH_GUARD, MENU_GUARD) == ("__qPubGuard", "__qWaGuard")
    assert (_GUARD_ON, _GUARD_OFF) == guard_scripts(PUBLISH_GUARD)
