"""m-25434835, m-25434836: connecting, adding and removing steps of a draft by id. The draft may
be half written."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

from qualify_api.whatsapp.menus.edit import (
    FINAL,
    KINDS,
    Action,
    AddStep,
    Connect,
    Disconnect,
    Pointing,
    Refusal,
    RemoveStep,
    SetStart,
    apply_actions,
    cuts,
    exit_slots,
    pointing_at,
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


# -- adding and removing (m-25434836) ---------------------------------------------------


def _exits(step: dict[str, Any]) -> list[Any]:
    return [holder[key] for _id, holder, key in exit_slots(step)]


def test_the_kinds_are_the_ones_of_the_menu() -> None:
    from typing import get_args

    from qualify_api.whatsapp.menus import schema

    union = get_args(get_args(schema.Node)[0])
    assert KINDS == {get_args(node.model_fields["kind"].annotation)[0] for node in union}


@pytest.mark.parametrize("kind", sorted(KINDS))
def test_a_step_added_by_itself_leads_nowhere_and_touches_nothing(kind: str) -> None:
    draft = _draft()
    edited = apply_actions(draft, [AddStep(kind, "Mi paso")])
    [new] = edited.added
    assert edited.ok and new.startswith("mi-paso-") and draft == _draft()
    step = edited.draft["nodes"].pop(new)
    assert edited.draft == draft
    assert (step["kind"], step["title"]) == (kind, "Mi paso")
    assert not any(_exits(step))


@pytest.mark.parametrize(
    ("kind", "leads"),
    [
        ("text", ["persona"]),
        ("collect", ["persona"]),
        ("products", ["persona"]),
        ("buttons", ["persona"]),
        ("list", ["persona"]),
        ("order_summary", ["persona", "", ""]),  # the first one keeps it, the rest to choose
        ("handoff", []),
        ("flow", []),
    ],
)
def test_a_step_on_a_connection_goes_on_to_where_it_led(kind: str, leads: list[str]) -> None:
    draft = _draft()
    action = AddStep(kind, "Nuevo", ("resumen", "confirm_next"))
    edited = apply_actions(draft, [action])
    [new] = edited.added
    assert _exits(edited.draft["nodes"][new]) == leads
    before, after = _destinations(draft), _destinations(edited.draft)
    assert after["resumen", "confirm_next"] == new
    assert {k for k in before if after[k] != before[k]} == {("resumen", "confirm_next")}
    assert all(e for e, _, _ in exit_slots(edited.draft["nodes"][new]))
    assert cuts(draft, action) == ("persona" if kind in FINAL else "")


@pytest.mark.parametrize("after", [("hola", "ver"), ("hola", "hora"), ("texto", "next")])
def test_from_an_exit_that_led_nowhere_there_is_nothing_to_keep(after: tuple[str, str]) -> None:
    """Empty, to a step that is gone, or the end of a text."""
    for kind in KINDS:
        action = AddStep(kind, "Nuevo", after)
        edited = apply_actions(_draft(), [action])
        [new] = edited.added
        assert _destinations(edited.draft)[after] == new
        assert not any(_exits(edited.draft["nodes"][new]))
        assert cuts(_draft(), action) == ""


def test_a_new_id_is_none_that_the_menu_names(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nor one of a step that is gone and something still names: it would lead to the new one."""
    from qualify_api.whatsapp.menus import ids

    monkeypatch.setattr(ids.new_node_id, "__kwdefaults__", {"token": lambda: "00"})
    draft = _draft()
    draft["nodes"]["nuevo-00"] = {"kind": "text", "next": "nuevo-002"}
    draft["entry"] = {"keywords": {"menu": "nuevo-003"}, "commands": [None, {"node": "nuevo-004"}]}
    edited = apply_actions(draft, [AddStep("text", "Nuevo")] * 2, taken=["nuevo-005"])
    assert edited.added == ("nuevo-006", "nuevo-007")


def test_an_action_after_it_can_name_the_new_step() -> None:
    one = apply_actions(_draft(), [AddStep("text", "Nuevo", ("hola", "ver"))])
    two = apply_actions(one.draft, [Connect(one.added[0], "next", "lista"), SetStart(*one.added)])
    assert two.ok and two.draft["nodes"][one.added[0]]["next"] == "lista"


@pytest.mark.parametrize(
    ("action", "refusal"),
    [
        (AddStep("otro"), Refusal.KIND_UNKNOWN),
        (AddStep("text", "", ("no", "ver")), Refusal.STEP_GONE),
        (AddStep("text", "", ("hola", "no")), Refusal.EXIT_GONE),
        (AddStep("text", "", ("persona", "next")), Refusal.EXIT_GONE),
        (AddStep("text", "", ("doble", "x")), Refusal.EXIT_REPEATED),
        (RemoveStep("no"), Refusal.STEP_GONE),
    ],
)
def test_what_cannot_be_added_or_removed(action: Action, refusal: Refusal) -> None:
    draft = _draft()
    edited = apply_actions(draft, [AddStep("text"), action])
    assert (edited.refusal, edited.refused_at, edited.added) == (refusal, 1, ())
    assert edited.draft == draft == _draft()


def test_a_removed_step_leaves_what_led_to_it_asking_for_another() -> None:
    draft = _draft()
    draft["entry"] = {
        "keywords": {"menu": "hola", "hora": "texto"},
        "ice_breakers": [{"text": "¿Qué venden?", "node": "hola"}, None],
        "commands": [{"name": "inicio", "node": "hola"}, {"name": "x", "node": "texto"}],
        "fallback_node": "hola",
    }
    draft["nodes"]["hola"]["options"][0]["next"] = "hola"  # its own goes with it
    lost = pointing_at(draft, "hola")
    assert lost == Pointing(
        exits=(
            ("lista", "uno"),
            ("lista", "dos"),
            ("pregunta", "next"),
            ("resumen", "cancel_next"),
        ),
        start=True,
        keywords=("menu",),
        ice_breakers=("¿Qué venden?",),
        commands=("inicio",),
        fallback=True,
    )
    edited = apply_actions(draft, [RemoveStep("hola")])
    assert edited.ok and "hola" not in edited.draft["nodes"]
    left = deepcopy(draft)
    del left["nodes"]["hola"]
    assert edited.draft == left
    assert pointing_at(draft, "formulario") == Pointing()


def test_the_last_step_stays() -> None:
    draft = {"nodes": {"a": {"kind": "text"}, "b": None}}
    assert apply_actions(draft, [RemoveStep("a")]).refusal == Refusal.LAST_STEP
    both = {"nodes": {"a": {"kind": "text"}, "b": {"kind": "text"}}}
    edited = apply_actions(both, [RemoveStep("a"), RemoveStep("b")])
    assert (edited.refusal, edited.refused_at) == (Refusal.LAST_STEP, 1)


@pytest.mark.parametrize("draft", [{}, {"nodes": None}, {"nodes": {"a": None}, "entry": None}])
def test_a_step_is_added_to_a_draft_without_any(draft: dict[str, Any]) -> None:
    edited = apply_actions(draft, [AddStep("text", "Hola")])
    assert edited.ok and edited.draft["nodes"][edited.added[0]]["kind"] == "text"
    assert pointing_at(draft, "a") == Pointing()
    assert cuts(draft, AddStep("flow", "", ("a", "next"))) == ""


def test_half_written_tables_are_read() -> None:
    draft = {
        "nodes": {"a": {"kind": None}, "b": {"kind": "buttons", "options": [None]}},
        "entry": {"keywords": None, "ice_breakers": [None], "commands": [{"node": "a"}]},
    }
    assert pointing_at(draft, "a").commands == ("",)
    assert apply_actions(draft, [AddStep("list", "", None)]).ok
