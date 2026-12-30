"""m-25434835: connecting steps of a draft by id. The draft may be half written."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

from qualify_api.whatsapp.menus.edit import (
    Action,
    Connect,
    Disconnect,
    Refusal,
    SetStart,
    apply_actions,
    exit_slots,
)
from qualify_api.whatsapp.menus.examples import BIANKI_DEMO_MENU
from qualify_api.whatsapp.menus.schema import MenuDefinition


def _draft() -> dict[str, Any]:
    """Every kind of step, with an empty destination, one that is gone and a repeated id."""
    return {
        "start_node": "hola",
        "entry": {"welcome": "a medio escr"},
        "nodes": {
            "hola": {
                "kind": "buttons",
                "body": "",
                "options": [
                    {"id": "ver", "label": "Ver", "next": ""},
                    {"id": "hora", "label": "", "next": "ya_no_existe"},
                ],
            },
            "lista": {
                "kind": "list",
                "sections": [
                    {"title": "A", "rows": [{"id": "uno", "next": "hola"}]},
                    {"title": "B", "rows": [{"id": "dos", "next": "hola"}]},
                ],
            },
            "texto": {"kind": "text", "body": "Hola", "next": None},
            "pregunta": {"kind": "collect", "next": "hola"},
            "productos": {"kind": "products", "next_after_pick": ""},
            "resumen": {
                "kind": "order_summary",
                "confirm_next": "persona",
                "add_more_next": "productos",
                "cancel_next": "hola",
            },
            "doble": {"kind": "buttons", "options": [{"id": "x", "next": ""}] * 2},
            "sin_id": {"kind": "buttons", "options": [{"id": "", "next": ""}]},
            "persona": {"kind": "handoff"},
            "formulario": {"kind": "flow"},
        },
    }


def _destinations(draft: dict[str, Any]) -> dict[tuple[str, str], Any]:
    return {
        (step_id, exit_id): holder[key]
        for step_id, step in draft["nodes"].items()
        for exit_id, holder, key in exit_slots(step)
    }


@pytest.mark.parametrize(
    ("step", "exit_id"),
    [
        ("hola", "ver"),
        ("hola", "hora"),
        ("lista", "dos"),
        ("texto", "next"),
        ("pregunta", "next"),
        ("productos", "next_after_pick"),
        ("resumen", "confirm_next"),
        ("resumen", "add_more_next"),
        ("resumen", "cancel_next"),
    ],
)
def test_connecting_changes_that_destination_and_nothing_else(step: str, exit_id: str) -> None:
    draft = _draft()
    edited = apply_actions(draft, [Connect(step, exit_id, "formulario")])
    assert edited.ok and draft == _draft()
    before, after = _destinations(draft), _destinations(edited.draft)
    assert {k for k in after if after[k] != before[k]} == {(step, exit_id)}
    assert after[step, exit_id] == "formulario"
    # The rest of the draft, half written, is as it was.
    for _id, holder, key in exit_slots(edited.draft["nodes"][step]):
        if _id == exit_id:
            holder[key] = before[step, exit_id]
    assert edited.draft == draft


@pytest.mark.parametrize(
    ("action", "refusal"),
    [
        (Connect("no", "ver", "texto"), Refusal.STEP_GONE),
        (Connect("hola", "no", "texto"), Refusal.EXIT_GONE),
        (Connect("hola", "next", "texto"), Refusal.EXIT_GONE),
        (Connect("sin_id", "", "texto"), Refusal.EXIT_GONE),
        (Connect("persona", "next", "texto"), Refusal.EXIT_GONE),
        (Connect("formulario", "next", "texto"), Refusal.EXIT_GONE),
        (Connect("doble", "x", "texto"), Refusal.EXIT_REPEATED),
        (Connect("hola", "ver", "no"), Refusal.TARGET_GONE),
        (Connect("hola", "ver", ""), Refusal.TARGET_GONE),
        (Disconnect("no", "next"), Refusal.STEP_GONE),
        (Disconnect("hola", "ver"), Refusal.EXIT_NEEDED),
        (Disconnect("pregunta", "next"), Refusal.EXIT_NEEDED),
        (Disconnect("resumen", "confirm_next"), Refusal.EXIT_NEEDED),
        (SetStart("no"), Refusal.STEP_GONE),
    ],
)
def test_what_cannot_be_done_changes_nothing_and_says_why(action: Action, refusal: Refusal) -> None:
    draft = _draft()
    edited = apply_actions(draft, [action])
    assert (edited.refusal, edited.refused_at, edited.ok) == (refusal, 0, False)
    assert edited.draft == draft == _draft()


def test_a_text_may_end_and_any_step_may_start() -> None:
    joined = apply_actions(_draft(), [Connect("texto", "next", "hola"), SetStart("texto")])
    assert joined.draft["nodes"]["texto"]["next"] == "hola"
    assert joined.draft["start_node"] == "texto"
    ended = apply_actions(joined.draft, [Disconnect("texto", "next")])
    assert ended.draft["nodes"]["texto"]["next"] is None
    assert joined.draft["nodes"]["texto"]["next"] == "hola"


def test_a_list_of_actions_is_all_or_nothing() -> None:
    draft = _draft()
    good, bad = Connect("hola", "ver", "texto"), Connect("hola", "hora", "no")
    edited = apply_actions(draft, [good, SetStart("lista"), bad])
    assert (edited.refusal, edited.refused_at) == (Refusal.TARGET_GONE, 2)
    assert edited.draft == draft == _draft()


def test_going_back_and_closing_a_loop_are_for_the_validation_to_judge() -> None:
    """A loop is an error on its step, shown by who validates: the change itself is done."""
    edited = apply_actions(
        _draft(), [Connect("texto", "next", "texto"), Connect("resumen", "confirm_next", "hola")]
    )
    assert edited.ok


def test_every_exit_of_a_saved_menu_can_be_named() -> None:
    saved = MenuDefinition.model_validate(deepcopy(BIANKI_DEMO_MENU)).model_dump(mode="json")
    exits = _destinations(saved)
    assert exits
    for step_id, exit_id in exits:
        edited = apply_actions(saved, [Connect(step_id, exit_id, saved["start_node"])])
        assert _destinations(edited.draft)[step_id, exit_id] == saved["start_node"]


@pytest.mark.parametrize(
    ("step", "refusal"),
    [
        (None, Refusal.STEP_GONE),
        ({"kind": None}, Refusal.EXIT_GONE),
        ({"kind": "buttons", "options": None}, Refusal.EXIT_GONE),
        ({"kind": "buttons", "options": [None, {"id": None}]}, Refusal.EXIT_GONE),
        ({"kind": "list", "sections": None}, Refusal.EXIT_GONE),
        ({"kind": "list", "sections": [None, {"rows": None}]}, Refusal.EXIT_GONE),
    ],
)
def test_a_null_is_as_nothing_there(step: Any, refusal: Refusal) -> None:
    """A draft written by a model says `null` where an editor leaves the key out."""
    draft = {"nodes": {"a": step, "b": {"kind": "text", "next": None}}}
    assert apply_actions(draft, [Connect("a", "o", "b")]).refusal == refusal
    assert apply_actions(draft, [Connect("b", "next", "b")]).ok


@pytest.mark.parametrize("draft", [{}, {"nodes": None}])
def test_a_draft_without_steps_has_none(draft: dict[str, Any]) -> None:
    for action in (Connect("a", "o", "b"), Disconnect("a", "o"), SetStart("a")):
        assert apply_actions(draft, [action]).refusal == Refusal.STEP_GONE


def test_a_step_that_is_null_leads_nowhere() -> None:
    draft = {"nodes": {"a": None, "b": {"kind": "text", "next": None}}}
    assert apply_actions(draft, [Connect("b", "next", "a")]).refusal == Refusal.TARGET_GONE
