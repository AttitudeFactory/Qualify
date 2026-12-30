"""m-25434835, m-25434836, m-25434965: connecting, adding, removing and writing the steps of a
draft by id. The draft may be half written."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

from qualify_api.whatsapp.menus.edit import (
    FINAL,
    KINDS,
    Action,
    AddOption,
    AddStep,
    Connect,
    Disconnect,
    Pointing,
    Refusal,
    RemoveOption,
    RemoveStep,
    SetOptionLabel,
    SetStart,
    SetText,
    SetWelcome,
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


# -- what the steps say, and their options (m-25434965) ----------------------------------


@pytest.mark.parametrize(
    ("step", "field", "text"),
    [
        ("hola", "body", "¡Hola!"),
        ("lista", "body", "Elige"),
        ("texto", "body", "Abrimos a las 8"),
        ("pregunta", "prompt", "¿Tu nombre?"),
        ("productos", "body", "Mira"),
        ("resumen", "body", "Son {total}"),
        ("persona", "message", "Ya te atienden"),
        ("formulario", "body", "Llena esto"),
    ],
)
def test_writing_a_step_changes_what_it_says_and_nothing_else(
    step: str, field: str, text: str
) -> None:
    draft = _draft()
    edited = apply_actions(draft, [SetText(step, f" {text}\n")])
    assert edited.ok and draft == _draft()
    assert edited.draft["nodes"][step][field] == text
    draft["nodes"][step][field] = text
    assert edited.draft == draft


def test_the_welcome_is_written_and_removed() -> None:
    edited = apply_actions({"nodes": {}}, [SetWelcome(" Hola ")])
    assert edited.draft["entry"] == {"welcome": "Hola"}
    assert apply_actions(edited.draft, [SetWelcome(" ")]).draft["entry"] == {"welcome": None}
    assert apply_actions({}, [SetWelcome("a" * 1025)]).refusal == Refusal.TEXT_TOO_LONG


def test_an_option_is_renamed_where_it_is() -> None:
    edited = apply_actions(
        _draft(),
        [
            SetOptionLabel("hola", "ver", " Ver carta "),
            SetOptionLabel("lista", "dos", "Domicilios"),
            SetOptionLabel("resumen", "cancel_next", "No, gracias"),
        ],
    )
    expected = _draft()
    expected["nodes"]["hola"]["options"][0]["label"] = "Ver carta"
    expected["nodes"]["lista"]["sections"][1]["rows"][0]["title"] = "Domicilios"
    expected["nodes"]["resumen"]["cancel_label"] = "No, gracias"
    assert edited.ok and edited.draft == expected
    # Its own words again are not another option's.
    assert apply_actions(edited.draft, [SetOptionLabel("hola", "ver", "ver carta")]).ok


def test_an_option_is_added_last_and_removed() -> None:
    edited = apply_actions(
        _draft(), [AddOption("hola", "Domicilios", "texto"), AddOption("lista", "Otra", "texto")]
    )
    *before, button = edited.draft["nodes"]["hola"]["options"]
    row = edited.draft["nodes"]["lista"]["sections"][1]["rows"][1]
    assert before == _draft()["nodes"]["hola"]["options"]
    assert (button["label"], button["next"]) == ("Domicilios", "texto")
    assert (row["title"], row["next"]) == ("Otra", "texto")
    undone = apply_actions(
        edited.draft, [RemoveOption("hola", button["id"]), RemoveOption("lista", row["id"])]
    )
    assert undone.draft == _draft()


def test_a_section_goes_with_its_last_row() -> None:
    edited = apply_actions(_draft(), [RemoveOption("lista", "uno")])
    assert [s["title"] for s in edited.draft["nodes"]["lista"]["sections"]] == ["B"]
    assert apply_actions(edited.draft, [RemoveOption("lista", "dos")]).refusal == (
        Refusal.LAST_OPTION
    )


@pytest.mark.parametrize(
    ("action", "refusal"),
    [
        (SetText("no", "a"), Refusal.STEP_GONE),
        (SetText("texto", " "), Refusal.TEXT_EMPTY),
        (SetText("texto", "a" * 1025), Refusal.TEXT_TOO_LONG),
        (SetText("resumen", "Tu pedido"), Refusal.TOTAL_NEEDED),
        (SetOptionLabel("hola", "no", "a"), Refusal.EXIT_GONE),
        (SetOptionLabel("doble", "x", "a"), Refusal.EXIT_REPEATED),
        (SetOptionLabel("texto", "next", "a"), Refusal.NO_OPTIONS),
        (SetOptionLabel("hola", "hora", " VER "), Refusal.LABEL_REPEATED),
        (SetOptionLabel("hola", "hora", ""), Refusal.TEXT_EMPTY),
        (SetOptionLabel("hola", "hora", "a" * 21), Refusal.TEXT_TOO_LONG),
        (SetOptionLabel("lista", "uno", "a" * 25), Refusal.TEXT_TOO_LONG),
        (SetOptionLabel("resumen", "confirm_next", "a" * 21), Refusal.TEXT_TOO_LONG),
        (AddOption("texto", "a", "hola"), Refusal.NO_OPTIONS),
        (AddOption("resumen", "a", "hola"), Refusal.NO_OPTIONS),
        (AddOption("hola", "a", "no"), Refusal.TARGET_GONE),
        (AddOption("hola", "a", ""), Refusal.TARGET_GONE),
        (AddOption("hola", "Vér", "texto"), Refusal.LABEL_REPEATED),
        (RemoveOption("hola", "no"), Refusal.EXIT_GONE),
        (RemoveOption("sin_id", ""), Refusal.EXIT_GONE),
        (RemoveOption("resumen", "cancel_next"), Refusal.NO_OPTIONS),
        (AddStep("text", text="a" * 1025), Refusal.TEXT_TOO_LONG),
        (AddStep("order_summary", text="Listo"), Refusal.TOTAL_NEEDED),
    ],
)
def test_what_cannot_be_written(action: Action, refusal: Refusal) -> None:
    draft = _draft()
    edited = apply_actions(draft, [SetWelcome("Hola"), action])
    assert (edited.refusal, edited.refused_at, edited.done) == (refusal, 1, ())
    assert edited.draft == draft == _draft()


def test_a_step_without_a_kind_says_nothing() -> None:
    draft = {"nodes": {"a": {"kind": None}, "b": {}}}
    for step in ("a", "b"):
        assert apply_actions(draft, [SetText(step, "x")]).refusal == Refusal.KIND_UNKNOWN
        assert apply_actions(draft, [AddOption(step, "x", "a")]).refusal == Refusal.NO_OPTIONS


@pytest.mark.parametrize(("step", "limit"), [("hola", 3), ("lista", 10)])
def test_a_full_step_takes_no_more(step: str, limit: int) -> None:
    more = [AddOption(step, f"Nueva {n}", "texto") for n in range(limit - 1)]
    edited = apply_actions(_draft(), more)
    assert (edited.refusal, edited.refused_at) == (Refusal.OPTIONS_FULL, limit - 2)


def test_a_later_action_names_a_new_step_by_its_ref() -> None:
    draft = _draft()
    edited = apply_actions(
        draft,
        [
            AddStep("text", "Domicilios", text="Llevamos a todo el barrio", ref="n1"),
            AddStep("handoff", "Persona", ("n1", "next"), text="Ya te atienden", ref="n2"),
            AddOption("hola", "Domicilios", "n1"),
            SetText("n1", "Llevamos cerca"),
            Connect("hola", "ver", "n2"),
        ],
    )
    first, second = edited.added
    nodes = edited.draft["nodes"]
    assert edited.ok and draft == _draft()
    assert nodes[first] == {
        "kind": "text",
        "title": "Domicilios",
        "next": second,
        "body": "Llevamos cerca",
    }
    assert nodes[second]["message"] == "Ya te atienden" and nodes[second]["reason"]
    assert (nodes["hola"]["options"][2]["next"], nodes["hola"]["options"][0]["next"]) == (
        first,
        second,
    )
    assert edited.done[2:] == (
        AddOption("hola", "Domicilios", first),
        SetText(first, "Llevamos cerca"),
        Connect("hola", "ver", second),
    )


@pytest.mark.parametrize(
    ("actions", "refusal", "at"),
    [
        ([Connect("texto", "next", "n1"), AddStep("text", ref="n1")], Refusal.TARGET_GONE, 0),
        ([AddStep("text", ref="n1"), AddStep("text", ref="n1")], Refusal.REF_REPEATED, 1),
        ([AddStep("text", ref="hola")], Refusal.REF_REPEATED, 0),
        ([AddStep("text", ref="ya_no_existe")], Refusal.REF_REPEATED, 0),
    ],
)
def test_a_ref_names_one_new_step_from_then_on(
    actions: list[Action], refusal: Refusal, at: int
) -> None:
    edited = apply_actions(_draft(), actions)
    assert (edited.refusal, edited.refused_at) == (refusal, at)


def test_a_list_and_buttons_written_from_nothing_are_a_menu() -> None:
    edited = apply_actions(
        {},
        [
            AddStep("handoff", "Persona", text="Ya te atienden", ref="p"),
            AddStep("list", "Más", text="Elige", ref="l"),
            AddOption("l", "Hablar", "p"),
            AddStep("buttons", "Inicio", text="Hola", ref="b"),
            AddOption("b", "Más", "l"),
            SetStart("b"),
        ],
    )
    assert edited.ok
    MenuDefinition.model_validate(edited.draft)
