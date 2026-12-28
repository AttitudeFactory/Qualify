"""m-25434822: the warning before closing the tab with unsaved menu or order form.

The dirty flags after save, publish and discard are covered by the menu's and form's own
tests; here, what the guard listens to and what it runs.
"""

from __future__ import annotations

import reflex as rx
from reflex_components_core.core.cond import Cond

from .close_guard import guard_scripts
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
    assert "whats_app_menu_state.dirty" in condition
    assert "whats_app_form_state.dirty" in condition


def test_it_disarms_when_it_becomes_clean_or_leaves_the_screen() -> None:
    _, box = _guard(menu_tab())
    assert "removeEventListener" in str(box.event_triggers["on_unmount"])


def test_each_name_is_its_own_listener() -> None:
    arm, disarm = guard_scripts("__qWaGuard")
    assert "addEventListener('beforeunload', window.__qWaGuard)" in arm
    assert "removeEventListener('beforeunload', window.__qWaGuard)" in disarm
    assert "__qPubGuard" not in arm + disarm
    assert "__qPubGuard" in _GUARD_ON and "__qPubGuard" in _GUARD_OFF
