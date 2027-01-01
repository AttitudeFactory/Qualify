"""`quantity_stepper` (§5.6): names, limits, the announced number; and its use in the
planner's «Durante N semanas»."""

from __future__ import annotations

import json

import reflex as rx

from .planner_drawer import _repeat
from .planner_state import PlannerState
from .ui import quantity_stepper


def _rendered(component: rx.Component) -> str:
    # the repr of the render tree doubles the backslash of an escaped accent
    return str(component.render()).replace("\\\\", "\\")


def _js(text: str) -> str:
    """The text as the compiled page writes it (accents escaped)."""
    return json.dumps(text)[1:-1]


def test_the_buttons_and_the_group_are_named_by_the_caller() -> None:
    drawn = _rendered(
        quantity_stepper(
            5,
            min_value=1,
            max_value=12,
            label="Cuántas semanas",
            decrement_label="Una semana menos",
            increment_label="Una semana más",
            unit="semanas",
        )
    )
    for name in ("Cuántas semanas", "Una semana menos", "Una semana más", "semanas"):
        assert name in drawn or _js(name) in drawn
    assert 'role:"group"' in drawn
    assert '"aria-live":"polite"' in drawn and '"aria-atomic":"true"' in drawn


def test_at_a_limit_the_button_says_so_and_stays_focusable() -> None:
    drawn = _rendered(
        quantity_stepper(
            1,
            min_value=1,
            max_value=12,
            label="Semanas",
            decrement_label="menos",
            increment_label="más",
        )
    )
    assert drawn.count('"aria-disabled"') == 2
    assert drawn.count('? "q-button-off" : ""') == 2
    assert "<= 1" in drawn and ">= 12" in drawn


def test_the_planner_writes_the_week_in_singular_and_plural() -> None:
    row = rx.Var.create(PlannerState.plan_rows)[0]
    drawn = _rendered(_repeat(row))
    assert '"semana" : "semanas"' in drawn
    for name in ("Una semana menos", "Una semana más"):
        assert name in drawn or _js(name) in drawn
    assert "step_item_repeat_count" in drawn
    group = drawn[drawn.index("Cu\\u00e1ntas semanas se repite") :][:200]
    assert "title" in group  # several pieces: each group names its own
    assert 'role:"status"' in drawn  # the series notice is announced
