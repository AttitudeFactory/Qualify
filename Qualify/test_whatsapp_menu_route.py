"""The route of a menu draft (m-25434824): what each step says, and that it says what the
engine does. No Reflex state, no database, no network."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

import pytest
from qualify_api.whatsapp.menus.engine import (
    CTX_ORDER,
    PAYMENT_NODE_ID,
    PICKUP_ID,
    CatalogItem,
    Handoff,
    Inbound,
    PaymentOption,
    SendButtons,
    SendFlow,
    SendList,
    SetContext,
    ThreadMenuState,
    global_route,
    render_node,
    step,
)
from qualify_api.whatsapp.menus.examples import BIANKI_DEMO_MENU
from qualify_api.whatsapp.menus.schema import YES_ID, MenuDefinition
from qualify_api.whatsapp.menus.starter import StarterFacts, build_starter_menu

from . import whatsapp_menu_route as r
from .whatsapp_menu_vm import (
    KIND_BUTTONS,
    KIND_COLLECT,
    KIND_FLOW,
    KIND_HANDOFF,
    KIND_KEYS,
    KIND_LIST,
    KIND_ORDER_SUMMARY,
    KIND_PRODUCTS,
    KIND_TEXT,
    NONE_VALUE,
    CommandForm,
    IceBreakerForm,
    KeywordForm,
    MenuForm,
    NodeForm,
    OptionForm,
    definition_to_form,
    form_to_payload,
    new_node,
    validate_form,
)


def _form(*nodes: NodeForm, **entry: object) -> MenuForm:
    base = MenuForm(
        welcome="",
        on_first_message=True,
        start_node=nodes[0].node_id if nodes else "",
        fallback_node=NONE_VALUE,
        keywords=[],
        ice_breakers=[],
        commands=[],
        nodes=list(nodes),
    )
    return replace(base, **entry)


def _node(kind: str, node_id: str, **fields: object) -> NodeForm:
    return replace(new_node(kind, node_id), **fields)


def _opt(option_id: str, target: str, label: str = "", section: str = "") -> OptionForm:
    return OptionForm(option_id, label or option_id, "", target, section)


END = _node(KIND_HANDOFF, "fin")


def _catalog(count: int, categories: int = 1) -> list[CatalogItem]:
    return [
        CatalogItem(f"p{i}", f"Producto {i}", Decimal("5"), "USD", f"Cat {i % categories}")
        for i in range(count)
    ]


def form_to_definition(form: MenuForm) -> MenuDefinition:
    return MenuDefinition.model_validate(form_to_payload(form))


def _exits(step_: r.RouteStep) -> list[tuple[str, str, str | None]]:
    return [(e.key, e.label, e.target) for e in step_.exits]


# --- one per row of the table -------------------------------------------------------------


def test_text_has_one_exit_or_ends_here() -> None:
    route = r.menu_route(
        _form(_node(KIND_TEXT, "a", next="b"), _node(KIND_TEXT, "b", next=NONE_VALUE))
    )
    assert _exits(route.steps["a"]) == [("next", "Después", "b")]
    assert route.steps["a"].ending == ""
    assert route.steps["b"].exits == ()
    assert route.steps["b"].ending == "Termina aquí"


def test_buttons_have_one_exit_per_button() -> None:
    node = _node(KIND_BUTTONS, "a", options=[_opt("x", "fin", "Uno"), _opt("y", "a", "Dos")])
    assert _exits(r.menu_route(_form(node, END)).steps["a"]) == [
        ("x", "Uno", "fin"),
        ("y", "Dos", "a"),
    ]


def test_list_has_one_exit_per_row_with_its_section() -> None:
    node = _node(KIND_LIST, "a", options=[_opt("x", "fin", "Uno", "Comida")])
    (exit_,) = r.menu_route(_form(node, END)).steps["a"].exits
    assert (exit_.label, exit_.section, exit_.target) == ("Uno", "Comida", "fin")


def test_products_exit_and_empty_catalog_note() -> None:
    found = r.menu_route(
        _form(_node(KIND_PRODUCTS, "a", next_after_pick="fin"), END),
        catalog=_catalog(3, 3),
    ).steps["a"]
    assert _exits(found) == [("next_after_pick", "Al elegir un producto", "fin")]
    assert found.notes == ("Si no hay productos, el menú termina aquí.",)


@pytest.mark.parametrize(
    ("count", "categories", "expected"), [(11, 2, True), (10, 2, False), (11, 1, False)]
)
def test_many_products_choose_the_category_first(
    count: int, categories: int, expected: bool
) -> None:
    form = _form(_node(KIND_PRODUCTS, "a", next_after_pick="fin"), END)
    notes = r.menu_route(form, catalog=_catalog(count, categories)).steps["a"].notes
    assert (r.NOTE_CATEGORIES_FIRST in notes) is expected


def test_order_summary_has_the_owners_three_buttons() -> None:
    node = _node(
        KIND_ORDER_SUMMARY,
        "a",
        confirm_label="Va",
        add_more_label="Más",
        cancel_label="No",
        confirm_next="fin",
        add_more_next="a",
        cancel_next="fin",
    )
    found = r.menu_route(_form(node, END)).steps["a"]
    assert _exits(found) == [
        ("confirm", "Va", "fin"),
        ("add_more", "Más", "a"),
        ("cancel", "No", "fin"),
    ]
    assert [e.note for e in found.exits] == ["", "", "Cancela el pedido abierto."]


def test_question_has_one_exit_and_yes_no_note() -> None:
    node = _node(KIND_COLLECT, "a", validation="yes_no", field_name="direccion", next="fin")
    found = r.menu_route(_form(node, END)).steps["a"]
    assert _exits(found) == [("next", "Después", "fin")]
    assert found.notes == ("Las dos respuestas llevan al mismo paso.",)


@pytest.mark.parametrize(("validation", "expected"), [("text", True), ("phone", False)])
def test_address_question_adds_pickup(validation: str, expected: bool) -> None:
    node = _node(KIND_COLLECT, "a", validation=validation, field_name="direccion", next="fin")
    notes = r.menu_route(_form(node, END)).steps["a"].notes
    assert notes == (("Agregamos el botón «Paso a buscarlo».",) if expected else ())


def test_handoff_ends_with_a_person() -> None:
    found = r.menu_route(_form(END)).steps["fin"]
    assert (found.exits, found.ending) == ((), "Sigue una persona")


def test_order_form_ending_and_open_order_note() -> None:
    flow = _node(KIND_FLOW, "a")
    alone = r.menu_route(_form(flow)).steps["a"]
    assert (alone.exits, alone.ending, alone.notes) == ((), "Te llega el pedido al chat", ())
    with_summary = r.menu_route(_form(flow, _node(KIND_ORDER_SUMMARY, "s")))
    assert with_summary.steps["a"].notes == (
        "Si tu cliente ya tiene un pedido abierto, primero ve el resumen.",
    )


@pytest.mark.parametrize("offers_data", [True, False])
def test_payment_answer_composed_when_sent(offers_data: bool) -> None:
    node = _node(KIND_TEXT, "pagos", next=NONE_VALUE, offers_payment_data=offers_data)
    notes = r.menu_route(_form(node), payments_offered=True).steps["pagos"].notes
    expected = (r.NOTE_PAYMENT_METHODS, r.NOTE_PAYMENT_DATA)
    assert notes == (expected if offers_data else expected[:1])
    assert r.menu_route(_form(node)).steps["pagos"].notes == ()


def test_options_that_cancel_follow_the_engine_rule() -> None:
    menu = _node(
        KIND_BUTTONS,
        "a",
        options=[
            _opt("cancelar_pedido", "fin"),  # by its id
            _opt("salir", "chao"),  # where the summary's «Cancelar» leads
            _opt("otro", "fin"),
        ],
    )
    summary = _node(
        KIND_ORDER_SUMMARY, "s", confirm_next="fin", add_more_next="a", cancel_next="chao"
    )
    chao = _node(KIND_TEXT, "chao", next=NONE_VALUE)
    notes = [e.note for e in r.menu_route(_form(menu, summary, chao, END)).steps["a"].exits]
    assert notes == [r.NOTE_CANCELS, r.NOTE_CANCELS, ""]


@pytest.mark.parametrize("target", ["", NONE_VALUE, "borrado"])
def test_empty_or_missing_target_is_a_cut_exit(target: str) -> None:
    node = _node(KIND_COLLECT, "a", next=target)
    route = r.menu_route(_form(node, start_node=target))
    (exit_,) = route.steps["a"].exits
    assert (exit_.target, exit_.broken) == (None, True)
    start = route.entries[0]
    assert (start.target, start.broken) == (None, True)


def test_going_back_is_a_return_not_an_error() -> None:
    a = _node(KIND_BUTTONS, "a", options=[_opt("x", "b")])
    b = _node(KIND_BUTTONS, "b", options=[_opt("volver", "a"), _opt("seguir", "fin")])
    route = r.menu_route(_form(a, b, END))
    assert [(e.is_return, e.broken) for e in route.steps["b"].exits] == [
        (True, False),
        (False, False),
    ]
    assert not route.steps["a"].exits[0].is_return


def test_person_step_note_and_never_loose() -> None:
    start = _node(KIND_TEXT, "a", next=NONE_VALUE)
    found = r.menu_route(_form(start, _node(KIND_HANDOFF, "persona"))).steps["persona"]
    assert found.notes == ("También llega aquí quien pide hablar con una persona.",)
    assert not found.is_loose
    other = r.menu_route(_form(start, _node(KIND_TEXT, "persona", next=NONE_VALUE)))
    assert other.steps["persona"].is_loose
    assert other.steps["persona"].notes == ()


# --- entries -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("entry", "kind", "label"),
    [
        ({}, r.ENTRY_START, "Cuando te escriben"),
        ({"keywords": [KeywordForm("pedido", "b")]}, r.ENTRY_KEYWORD, "palabra clave «pedido»"),
        (
            {"ice_breakers": [IceBreakerForm("Horario", "b")]},
            r.ENTRY_ICE_BREAKER,
            "pregunta inicial «Horario»",
        ),
        ({"commands": [CommandForm("menu", "Ver", "b")]}, r.ENTRY_COMMAND, "comando «/menu»"),
        ({"fallback_node": "b"}, r.ENTRY_FALLBACK, "si seguimos sin entender"),
    ],
)
def test_each_entry_labels_its_step_and_adds_no_exit(
    entry: dict[str, object], kind: str, label: str
) -> None:
    start = "b" if kind == r.ENTRY_START else "a"
    route = r.menu_route(
        _form(_node(KIND_TEXT, "a", next=NONE_VALUE), _node(KIND_HANDOFF, "b"), **entry)
        if start == "a"
        else _form(_node(KIND_HANDOFF, "b"), _node(KIND_TEXT, "a", next=NONE_VALUE))
    )
    assert [(e.kind, e.label) for e in route.steps["b"].from_entries] == [(kind, label)]
    assert not route.steps["b"].is_loose
    assert route.steps["a"].exits == ()


def test_welcome_and_first_message_notes() -> None:
    node = _node(KIND_TEXT, "a", next=NONE_VALUE)
    assert r.menu_route(_form(node)).entries[0].notes == ()
    greeted = r.menu_route(_form(node, welcome="Hola"))
    assert greeted.entries[0].notes == (
        "En su primer mensaje, cada cliente recibe antes tu bienvenida.",
    )
    silent = r.menu_route(_form(node, welcome="Hola", on_first_message=False))
    assert silent.entries[0].notes == (
        "Al primer mensaje, el menú solo contesta si reconoce lo que pide tu cliente.",
    )


def test_fallback_left_to_the_engine_or_broken() -> None:
    node = _node(KIND_TEXT, "a", next=NONE_VALUE)
    unset = r.menu_route(_form(node)).entries[-1]
    assert (unset.label, unset.target, unset.broken) == (r.FALLBACK_UNSET, None, False)
    gone = r.menu_route(_form(node, fallback_node="x")).entries[-1]
    assert gone.broken


# --- drafts ------------------------------------------------------------------------------


def test_every_editor_kind_is_known_and_an_unknown_one_raises() -> None:
    for kind in KIND_KEYS:
        r.menu_route(_form(_node(kind, "a")))
    with pytest.raises(ValueError, match="encuesta"):
        r.menu_route(_form(NodeForm(node_id="a", kind="encuesta")))


@pytest.mark.parametrize("kind", sorted(KIND_KEYS))
def test_destinations_of_a_previous_kind_do_not_count(kind: str) -> None:
    stale = _node(
        KIND_TEXT,
        "a",
        next="viejo",
        next_after_pick="viejo",
        confirm_next="viejo",
        add_more_next="viejo",
        cancel_next="viejo",
        options=[_opt("x", "viejo")],
    )
    own = {
        KIND_TEXT: {"next": NONE_VALUE},
        KIND_COLLECT: {"next": "a"},
        KIND_PRODUCTS: {"next_after_pick": "a"},
        KIND_ORDER_SUMMARY: {"confirm_next": "a", "add_more_next": "a", "cancel_next": "a"},
        KIND_BUTTONS: {"options": [_opt("x", "a")]},
        KIND_LIST: {"options": [_opt("x", "a")]},
    }.get(kind, {})
    node = replace(stale, kind=kind, **own)
    route = r.menu_route(_form(node, _node(KIND_TEXT, "viejo", next=NONE_VALUE)))
    assert route.steps["viejo"].is_loose
    assert route.steps["viejo"].from_steps == ()
    assert all(e.target != "viejo" for e in route.steps["a"].exits)


def test_broken_duplicate_and_startless_drafts_do_not_raise() -> None:
    form = _form(
        _node(KIND_BUTTONS, "a", options=[_opt("x", "nada"), _opt("x", "")]),
        _node(KIND_TEXT, "a", next="a"),
        _node(KIND_TEXT, ""),
        start_node="",
        keywords=[KeywordForm("", "a"), KeywordForm("Sí", "a"), KeywordForm("si", "a")],
    )
    route = r.menu_route(form)
    assert list(route.steps) == ["a"]
    assert [e.broken for e in route.steps["a"].exits] == [True, True]
    assert [e.kind for e in route.entries] == [r.ENTRY_START, r.ENTRY_KEYWORD, r.ENTRY_FALLBACK]
    assert r.menu_route(_form()).steps == {}


def test_two_steps_pointing_only_at_each_other_are_loose() -> None:
    route = r.menu_route(
        _form(
            _node(KIND_TEXT, "a", next=NONE_VALUE),
            _node(KIND_COLLECT, "b", next="c"),
            _node(KIND_COLLECT, "c", next="b"),
        )
    )
    assert [s.is_loose for s in route.steps.values()] == [False, True, True]
    assert route.steps["b"].from_steps == ("c",)


def test_the_same_draft_gives_the_same_route_in_any_list_order() -> None:
    form = definition_to_form(BIANKI_DEMO_MENU)
    catalog = _catalog(3)
    first = r.menu_route(form, catalog=catalog)
    assert r.menu_route(form, catalog=catalog) == first
    assert r.menu_route(replace(form, nodes=form.nodes[::-1]), catalog=catalog) == first
    assert not any(s.is_loose for s in first.steps.values())


def test_shared_literals() -> None:
    assert r.BROKEN_TARGET == "Falta elegir a dónde lleva"
    assert r.RETURN_TO == "Vuelve a {step}"
    assert r.GLOBAL_ENTRIES_LEGEND == (
        "Funcionan en cualquier momento, mientras no esté atendiendo una persona."
    )
    assert r.FALLBACK_UNSET == (
        "Después de dos ayudas, si seguimos sin entender, el chat pasa a una persona."
    )


def test_fallback_sentence_is_its_note() -> None:
    node = _node(KIND_TEXT, "a", next=NONE_VALUE)
    entry = r.menu_route(_form(node, END, fallback_node="fin")).entries[-1]
    assert entry.notes == ("Llega aquí si, después de dos ayudas, seguimos sin entender.",)


def test_empty_shortcuts_are_still_entries() -> None:
    form = _form(
        END,
        keywords=[KeywordForm(" ", "fin")],
        ice_breakers=[IceBreakerForm("", "fin")],
        commands=[CommandForm(" ", "", "fin")],
    )
    assert [e.label for e in r.menu_route(form).steps["fin"].from_entries] == [
        "Cuando te escriben",
        "pregunta inicial sin texto",
        "comando sin nombre",
    ]


def test_a_shortcut_an_earlier_rule_takes_is_not_an_entry() -> None:
    form = _form(
        _node(KIND_TEXT, "a", body="x", next=NONE_VALUE),
        _node(KIND_HANDOFF, "b", body="x", reason="customer_request"),
        _node(KIND_HANDOFF, "c", body="x", reason="customer_request"),
        keywords=[KeywordForm("HORARIO", "b"), KeywordForm("/menu ya", "b")],
        ice_breakers=[IceBreakerForm("Horário", "c"), IceBreakerForm("/Menu", "b")],
        commands=[CommandForm("menu", "Ver", "c")],
    )
    route = r.menu_route(form)
    assert [e.label for e in route.entries[1:-1]] == [
        "pregunta inicial «Horário»",
        "comando «/menu»",
    ]
    assert route.steps["b"].is_loose
    real = form_to_definition(form)
    for typed, target in (("horario", "c"), ("/menu ya", "c")):
        assert global_route(real, Inbound.text(typed)) == target


@pytest.mark.parametrize("size", ["²", "abc", ""])
def test_a_page_size_that_is_not_a_number_does_not_raise(size: str) -> None:
    form = _form(_node(KIND_PRODUCTS, "a", page_size=size, next_after_pick="fin"), END)
    r.menu_route(form, catalog=_catalog(11, 2))
    validate_form(form)


def test_person_request_note_follows_the_engine_choice() -> None:
    start = _node(KIND_TEXT, "a", next=NONE_VALUE)
    other = _node(KIND_HANDOFF, "otro")
    by_fallback = r.menu_route(_form(start, other, fallback_node="otro")).steps["otro"]
    assert r.NOTE_ASKS_PERSON in by_fallback.notes
    persona = _node(KIND_HANDOFF, "persona")
    both = r.menu_route(_form(start, other, persona, fallback_node="otro"))
    assert r.NOTE_ASKS_PERSON not in both.steps["otro"].notes
    assert both.steps["persona"].notes == (r.NOTE_ASKS_PERSON,)
    none = r.menu_route(_form(start, other)).steps["otro"]
    assert none.notes == () and none.is_loose


# --- against the real engine -------------------------------------------------------------


def _with_form_step(definition: MenuDefinition) -> MenuDefinition:
    data = definition.model_dump(mode="json")
    data["nodes"]["formulario"] = {"kind": "flow", "body": "Pide aquí", "cta": "Hacer pedido"}
    data["nodes"]["agregado"]["options"][0]["next"] = "formulario"
    return MenuDefinition.model_validate(data)


def _jump_only_menu() -> MenuDefinition:
    """No arrow leads to the summary: a customer sees it only through the form."""
    data = BIANKI_DEMO_MENU.model_dump(mode="json")
    data["nodes"]["formulario"] = {"kind": "flow", "body": "Pide aquí", "cta": "Hacer pedido"}
    data["nodes"]["agregado"]["options"] = [
        {"id": "agregar_mas", "label": "Agregar más", "next": "productos"},
        {"id": "terminar", "label": "Terminar", "next": "formulario"},
    ]
    return MenuDefinition.model_validate(data)


_STARTER = build_starter_menu(StarterFacts(business_name="Bianki"))
_MENUS = {
    "bianki": BIANKI_DEMO_MENU,
    "starter": _STARTER,
    "formulario": _with_form_step(_STARTER),
}
_ITEMS = _catalog(3)
_METHODS = [PaymentOption(id="m1", name="Efectivo", currency="USD", instructions="Caja")]
_LINE = {"product_id": "p0", "name": "Producto 0", "price": "5", "currency": "USD", "qty": 1}


def _assert_exits_are_what_is_sent(
    definition: MenuDefinition, route: r.MenuRoute, node_id: str, methods: list[PaymentOption]
) -> None:
    """The exits, in order, are the buttons and rows the engine sends at that step."""
    kind = definition.nodes[node_id].kind
    state = ThreadMenuState(node_id=None, context={})
    sent = render_node(definition, node_id, state, _ITEMS, payment_methods=methods)
    offered: list[tuple[str, str, str]] = []
    # A `text` step chains into the next one: only its first message is its own.
    first = sent.actions[0]
    if isinstance(first, SendButtons):
        offered = [(b.id, b.title, "") for b in first.buttons]
    elif isinstance(first, SendList):
        offered = [(row.id, row.title, s.title) for s in first.sections for row in s.rows]
    exits = [(e.key, e.label, e.section) for e in route.steps[node_id].exits]
    if kind == KIND_BUTTONS or kind == KIND_LIST or kind == KIND_ORDER_SUMMARY:
        assert offered == exits, node_id
    elif kind == KIND_PRODUCTS:
        # Engine-added rows: one per product (this catalog fits one list).
        assert [key for key, *_ in offered] == [f"prod:{i.product_id}" for i in _ITEMS]
        assert exits == [("next_after_pick", "Al elegir un producto", "")]
    elif kind == KIND_COLLECT:
        # Engine-added buttons: yes/no, or picking the order up.
        assert {key for key, *_ in offered} <= {YES_ID, "no", PICKUP_ID}
        assert exits == [("next", "Después", "")]
    elif kind == KIND_TEXT:
        # Engine-added buttons: the payment methods of «Formas de pago».
        assert all(key.startswith("ipay:") for key, *_ in offered), node_id
        assert exits == ([("next", "Después", "")] if definition.nodes[node_id].next else [])
    else:
        assert offered == [] and exits == [], node_id


def _answers(node: NodeForm, key: str) -> list[Inbound]:
    if node.kind == KIND_LIST:
        return [Inbound.list_reply(key)]
    if node.kind == KIND_PRODUCTS:
        return [Inbound.list_reply("prod:p1")]
    if node.kind == KIND_COLLECT:
        if node.validation == "yes_no":
            return [Inbound.button_reply(YES_ID)]
        return [Inbound.text("Calle 1 con 2"), Inbound.button_reply(PICKUP_ID)]
    return [Inbound.button_reply(key)]


@pytest.mark.parametrize("methods", [[], _METHODS], ids=["sin_pagos", "con_pagos"])
@pytest.mark.parametrize("cart", ["sin_pedido", "con_pedido", "confirmado"])
@pytest.mark.parametrize("name", list(_MENUS))
def test_each_exit_answers_like_the_engine(
    name: str, cart: str, methods: list[PaymentOption]
) -> None:
    definition = _MENUS[name]
    form = definition_to_form(definition)
    route = r.menu_route(form, catalog=_ITEMS, payments_offered=bool(methods))
    nodes = {n.node_id: n for n in form.nodes}
    compared = 0
    held: set[tuple[str, str]] = set()
    assert set(route.steps) == set(definition.nodes)
    for node_id, found in route.steps.items():
        _assert_exits_are_what_is_sent(definition, route, node_id, methods)
        for exit_ in found.exits:
            for inbound in _answers(nodes[node_id], exit_.key):
                context: dict = {} if cart == "sin_pedido" else {CTX_ORDER: [dict(_LINE)]}
                if cart == "confirmado":
                    context["order_confirmed"] = True
                state = ThreadMenuState(node_id=node_id, context=context)
                real = step(definition, state, inbound, catalog=_ITEMS, payment_methods=methods)
                if cart == "con_pedido":
                    lost = not real.state.context.get(CTX_ORDER)
                    assert lost is (exit_.note == r.NOTE_CANCELS), (node_id, exit_.key)
                if real.state.node_id == PAYMENT_NODE_ID:
                    # Exception (payment): the engine asks how to pay before the handoff.
                    held.add((node_id, exit_.key))
                    continue
                assert exit_.target is not None
                # The context `step` ends with: the pick, the cancellation, the
                # confirmation and the answer it recorded on the way.
                expected = render_node(
                    definition,
                    exit_.target,
                    replace(real.state, node_id=node_id, paused=False),
                    _ITEMS,
                    payment_methods=methods,
                    adding_more=exit_.key == "add_more",
                )
                # `SetContext` only tells the handler what to store; nobody reads it.
                said = [a for a in real.actions if not isinstance(a, SetContext)]
                if cart == "confirmado" and nodes[node_id].kind == KIND_PRODUCTS:
                    # Exception (open order): changing a confirmed order says so first.
                    assert said[0].body.startswith("Cambiaste tu pedido.")
                    assert said[0].body.endswith(expected.actions[0].body)
                else:
                    assert said == expected.actions, (node_id, exit_.key)
                if expected.state.node_id is not None:
                    assert real.state.node_id == expected.state.node_id
                if any(isinstance(a, Handoff) for a in expected.actions):
                    assert said[-1].summary["node_id"] == exit_.target
                compared += 1
    assert compared >= 10
    # Exception (payment): with a confirmed order and payment methods, every exit to a
    # handoff asks how to pay first.
    to_person = {
        (node_id, exit_.key)
        for node_id, found in route.steps.items()
        for exit_ in found.exits
        if nodes[exit_.target].kind == KIND_HANDOFF
    }
    assert ("direccion", "next") in to_person
    assert held == (to_person if cart == "confirmado" and methods else set())


@pytest.mark.parametrize("name", ["formulario", "solo_por_formulario"])
def test_a_form_with_an_open_order_shows_the_summary(name: str) -> None:
    definition = {**_MENUS, "solo_por_formulario": _jump_only_menu()}[name]
    route = r.menu_route(definition_to_form(definition))
    empty = ThreadMenuState(node_id=None, context={})
    assert isinstance(render_node(definition, "formulario", empty, _ITEMS).actions[0], SendFlow)
    ordering = ThreadMenuState(node_id=None, context={CTX_ORDER: [dict(_LINE)]})
    shown = render_node(definition, "formulario", ordering, _ITEMS)
    assert shown.state.node_id == "resumen"
    assert [b.id for b in shown.actions[0].buttons] == [e.key for e in route.steps["resumen"].exits]
    assert "formulario" in route.steps["resumen"].from_steps


def test_a_summary_reached_only_through_the_form_is_not_loose() -> None:
    definition = _jump_only_menu()
    route = r.menu_route(definition_to_form(definition))
    state = ThreadMenuState(node_id=None, context={})
    walked = []
    for inbound in (
        Inbound.text("hola", first_message=True),
        Inbound.button_reply("ver_menu"),
        Inbound.list_reply("prod:p1"),
        Inbound.button_reply("terminar"),
        Inbound.button_reply("confirm"),
        Inbound.text("Calle 1 con 2"),
    ):
        state = step(definition, state, inbound, catalog=_ITEMS).state
        walked.append(state.node_id)
    assert walked == ["inicio", "productos", "agregado", "resumen", "direccion", None]
    assert state.paused
    for node_id in ("resumen", "direccion", "pedido_confirmado", "cancelado"):
        assert not route.steps[node_id].is_loose, node_id
    assert route.steps["resumen"].from_steps == ("formulario",)
    assert [e.is_return for e in route.steps["resumen"].exits] == [False, False, False]


@pytest.mark.parametrize("missing", [KIND_PRODUCTS, KIND_FLOW])
def test_without_an_order_or_a_form_the_summary_stays_loose(missing: str) -> None:
    nodes = [
        _node(KIND_BUTTONS, "a", options=[_opt("x", "p"), _opt("y", "f")]),
        _node(KIND_PRODUCTS, "p", next_after_pick="a"),
        _node(KIND_FLOW, "f"),
        _node(KIND_ORDER_SUMMARY, "s", confirm_next="fin", add_more_next="p", cancel_next="a"),
        END,
    ]
    route = r.menu_route(_form(*(n for n in nodes if n.kind != missing)))
    assert route.steps["s"].is_loose
    assert route.steps["s"].from_steps == ()


@pytest.mark.parametrize(
    ("add_more", "cancel", "sources"),
    [
        ("f", "a", ()),
        ("p", "f", ()),
        ("b", "a", ()),  # the accepted loss: «Agregar más» → buttons → form
        ("p", "a", ("f",)),
    ],
    ids=["agregar_mas", "cancelar", "agregar_mas_botones", "original"],
)
def test_a_form_only_after_add_more_or_cancel_is_not_a_source(
    add_more: str, cancel: str, sources: tuple[str, ...]
) -> None:
    # In the original case the picked product leads to the form.
    picked = "f" if add_more == "p" and cancel == "a" else "s"
    route = r.menu_route(
        _form(
            _node(KIND_BUTTONS, "a", options=[_opt("x", "p")]),
            _node(KIND_PRODUCTS, "p", next_after_pick=picked),
            _node(
                KIND_ORDER_SUMMARY,
                "s",
                confirm_next="fin",
                add_more_next=add_more,
                cancel_next=cancel,
            ),
            _node(KIND_BUTTONS, "b", options=[_opt("y", "f")]),
            _node(KIND_FLOW, "f"),
            END,
        )
    )
    assert tuple(i for i in route.steps["s"].from_steps if i == "f") == sources
    assert not route.steps["s"].is_loose


def test_a_repeated_command_is_not_an_entry() -> None:
    commands = [
        CommandForm("menu", "Ver", "fin"),
        CommandForm("Menú", "Otra", "b"),
        CommandForm("", "", "b"),
    ]
    route = r.menu_route(_form(END, _node(KIND_HANDOFF, "b"), commands=commands))
    assert [e.label for e in route.steps["b"].from_entries] == ["comando sin nombre"]
    assert [e.label for e in route.entries[1:-1]] == ["comando «/menu»", "comando sin nombre"]
