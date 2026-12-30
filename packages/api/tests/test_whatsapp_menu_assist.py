"""m-25192038 / m-25192040: what Bianki's customers did on 2026-11-30, offline.

Taps on an earlier message, «2» after a product, «Sin cebolla», «No, yo lo paso
buscando», «Puedo hablar con alguien», «Me puede enviar los datos de pago móvil», and the
greeting arriving after the menu. Deterministic rules only (`menus.phrases`)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest

from qualify_api.whatsapp.menus.engine import (
    CTX_LAST_ADDED,
    CTX_ORDER,
    CTX_ORDER_CONFIRMED,
    CTX_ORDER_NOTE,
    PAYMENT_NODE_ID,
    PICKUP_ID,
    CatalogItem,
    Handoff,
    Inbound,
    PaymentOption,
    SendButtons,
    SendList,
    SendText,
    ThreadMenuState,
    step,
)
from qualify_api.whatsapp.menus.examples import BIANKI_DEMO_MENU
from qualify_api.whatsapp.menus.phrases import (
    MAX_LINE_QTY,
    asks_for_payment,
    asks_for_person,
    note_text,
    picks_up,
    quantity,
)
from qualify_api.whatsapp.menus.starter import StarterFacts, build_starter_menu
from qualify_api.whatsapp.orders import CTX_ORDER_RECORD, order_record_from_handoff, read_order

MENU = BIANKI_DEMO_MENU
SHAWARMA = CatalogItem("p1", "Shawarma de pollo", Decimal("7"), "USD", "Shawarmas")
COMBO = CatalogItem("p2", "Combo Pollo", Decimal("29000"), "COP", "Combos")
CATALOG = (SHAWARMA, COMBO)
PAGO_MOVIL = PaymentOption(id="m1", name="Pago móvil", currency="VES", instructions="0102")


def _bodies(actions: list[Any]) -> str:
    return "\n".join(a.body for a in actions if isinstance(a, SendText | SendButtons | SendList))


def _line(product: CatalogItem, qty: int = 1) -> dict[str, Any]:
    return {
        "product_id": product.product_id,
        "name": product.name,
        "qty": qty,
        "price": str(product.price_amount),
        "currency": product.price_currency,
    }


def _added(*products: CatalogItem) -> ThreadMenuState:
    """At «Producto agregado», right after picking the last of `products`."""
    return ThreadMenuState(
        node_id="agregado",
        context={
            CTX_ORDER: [_line(p) for p in products],
            CTX_LAST_ADDED: products[-1].product_id,
        },
    )


# --- phrases ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Puedo hablar con alguien",
        "¿Puedo hablar con ALGUIEN?",
        "quiero hablar con una persona por favor",
        "Me atienda alguien",
        "Necesito atención humana",
    ],
)
def test_person_requests(text: str) -> None:
    assert asks_for_person(text)


@pytest.mark.parametrize(
    "text",
    [
        "Me puede enviar los datos de pago móvil",
        "¿Cómo pago?",
        "DATOS BANCARIOS",
        "cuales son las formas de pago",
    ],
)
def test_payment_requests(text: str) -> None:
    assert asks_for_payment(text)


def test_where_free_text_is_expected_only_a_short_request_counts() -> None:
    address = "Calle 5 con carrera 3, al lado de donde hacen pago móvil, casa azul de dos pisos"
    assert not asks_for_payment(address, free_text_expected=True)
    assert asks_for_payment("los datos de pago móvil", free_text_expected=True)
    assert not asks_for_person("Hola", free_text_expected=True)


@pytest.mark.parametrize(
    ("text", "qty"), [("2", 2), ("x3", 3), ("3 unidades", 3), ("dos", 2), ("2!", 2)]
)
def test_quantities(text: str, qty: int) -> None:
    assert quantity(text) == qty


@pytest.mark.parametrize("text", ["hola", "Ver mi pedido", "2 shawarmas y un combo", ""])
def test_not_quantities(text: str) -> None:
    assert quantity(text) is None


def test_notes() -> None:
    assert note_text("Sin cebolla") == "Sin cebolla"
    assert note_text("  bien   tostado ") == "bien tostado"
    for small_talk in (
        "hola",
        "Gracias",
        "Gracias, quedo atenta",
        "quedo atento",
        "ok",
        "¿y el domicilio?",
        "12",
        "🙂",
    ):
        assert note_text(small_talk) is None


def test_pickup_phrases() -> None:
    for text in ("No, yo lo paso buscando", "Paso a buscarlo", "lo RETIRO", "para llevar"):
        assert picks_up(text), text
    assert not picks_up("Calle 10 # 5-20, Centro")


# --- 1. a tap on an earlier message ---------------------------------------------------


def test_a_second_product_tapped_from_the_same_list_is_added() -> None:
    # Production: the customer tapped two products of one list quickly; the second tap
    # arrived when the chat was already at «Producto agregado» and got «No entendí».
    result = step(MENU, _added(SHAWARMA), Inbound.list_reply("prod:p2"), catalog=CATALOG)
    order = result.state.context[CTX_ORDER]
    assert [line["product_id"] for line in order] == ["p1", "p2"]
    assert result.state.node_id == "agregado" and result.state.attempts == 0
    assert "No entendí" not in _bodies(result.actions)


def test_a_menu_button_of_an_earlier_message_still_leads_where_it_leads() -> None:
    state = ThreadMenuState(node_id="agregado", context={CTX_ORDER: [_line(SHAWARMA)]})
    result = step(MENU, state, Inbound.button_reply("ver_menu"), catalog=CATALOG)
    assert result.state.node_id == "productos"
    assert result.state.context[CTX_ORDER] == [_line(SHAWARMA)]


def test_a_category_of_an_earlier_list_opens() -> None:
    big = tuple(CatalogItem(f"p{i}", f"P{i}", Decimal(i), "COP", f"C{i % 2}") for i in range(12))
    state = ThreadMenuState(node_id="agregado", context={CTX_ORDER: [_line(SHAWARMA)]})
    result = step(MENU, state, Inbound.list_reply("cat:c1"), catalog=big)
    assert result.state.node_id == "productos"
    assert isinstance(result.actions[0], SendList)
    assert result.actions[0].body.startswith("C1:")


def test_an_unknown_old_id_is_still_unknown() -> None:
    result = step(MENU, _added(SHAWARMA), Inbound.button_reply("nope"), catalog=CATALOG)
    assert result.state.attempts == 1


# --- 2. a quantity right after the pick -------------------------------------------------


def test_a_number_after_a_pick_sets_its_quantity_and_says_so() -> None:
    # Production: «2» after picking a product was ignored.
    result = step(MENU, _added(SHAWARMA), Inbound.text("2"), catalog=CATALOG)
    assert result.state.context[CTX_ORDER] == [_line(SHAWARMA, 2)]
    (buttons,) = [a for a in result.actions if isinstance(a, SendButtons)]
    assert buttons.body == "Listo, ahora tienes 2 x Shawarma de pollo en tu pedido."
    assert result.state.node_id == "agregado"
    summary = step(MENU, result.state, Inbound.button_reply("ver_pedido"))
    assert "2 x Shawarma de pollo — $14\u00a0USD" in _bodies(summary.actions)


def test_a_quantity_out_of_range_changes_nothing() -> None:
    result = step(MENU, _added(SHAWARMA), Inbound.text(str(MAX_LINE_QTY + 1)), catalog=CATALOG)
    assert result.state.context[CTX_ORDER] == [_line(SHAWARMA)]
    assert f"de 1 a {MAX_LINE_QTY}" in _bodies(result.actions)


def test_a_number_elsewhere_keeps_meaning_an_option() -> None:
    added = step(MENU, _added(SHAWARMA), Inbound.button_reply("agregar_mas"), catalog=CATALOG)
    assert CTX_LAST_ADDED not in added.state.context  # moved on: no longer a quantity
    at_start = ThreadMenuState(node_id="inicio")
    assert step(MENU, at_start, Inbound.text("2"), catalog=CATALOG).state.node_id == "info"


# --- 3. a note on the order ------------------------------------------------------------


def test_a_note_is_kept_shown_and_recorded_for_the_owner() -> None:
    # Production: «Sin cebolla» was lost.
    noted = step(MENU, _added(SHAWARMA), Inbound.text("Sin cebolla"), catalog=CATALOG)
    assert noted.state.context[CTX_ORDER_NOTE] == "Sin cebolla"
    assert (
        "Anoté esta nota para tu pedido: «Sin cebolla». Para sumar productos, toca «Agregar más»."
        in _bodies(noted.actions)
    )

    summary = step(MENU, noted.state, Inbound.button_reply("ver_pedido"))
    assert "Nota: Sin cebolla" in _bodies(summary.actions)
    more = step(MENU, summary.state, Inbound.text("bien tostado"))
    assert more.state.context[CTX_ORDER_NOTE] == "Sin cebolla; bien tostado"

    confirmed = step(MENU, more.state, Inbound.button_reply("confirm"))
    handed = step(MENU, confirmed.state, Inbound.text("Calle 5 #12"))
    (handoff,) = [a for a in handed.actions if isinstance(a, Handoff)]
    assert handoff.summary["note"] == "Sin cebolla; bien tostado"
    from datetime import UTC, datetime

    record = order_record_from_handoff(handoff.summary, confirmed_at=datetime.now(UTC))
    order = read_order({CTX_ORDER_RECORD: record})
    assert order is not None and order.note == "Sin cebolla; bien tostado"


def test_small_talk_and_questions_are_not_notes() -> None:
    for text in ("gracias", "¿tienen delivery?"):
        result = step(MENU, _added(SHAWARMA), Inbound.text(text), catalog=CATALOG)
        assert CTX_ORDER_NOTE not in result.state.context, text


def test_cancel_drops_the_note() -> None:
    noted = step(MENU, _added(SHAWARMA), Inbound.text("Sin cebolla"), catalog=CATALOG)
    cancelled = step(MENU, noted.state, Inbound.button_reply("cancelar"))
    assert CTX_ORDER_NOTE not in cancelled.state.context


# --- 4. pickup or delivery --------------------------------------------------------------


def _at_address() -> ThreadMenuState:
    return ThreadMenuState(
        node_id="direccion",
        context={CTX_ORDER: [_line(SHAWARMA)], CTX_ORDER_CONFIRMED: True},
    )


def test_the_address_step_offers_picking_it_up() -> None:
    state = ThreadMenuState(node_id="resumen", context={CTX_ORDER: [_line(SHAWARMA)]})
    result = step(MENU, state, Inbound.button_reply("confirm"))
    (prompt,) = [a for a in result.actions if isinstance(a, SendButtons)]
    assert [(b.id, b.title) for b in prompt.buttons] == [(PICKUP_ID, "Paso a buscarlo")]


@pytest.mark.parametrize(
    "inbound", [Inbound.button_reply(PICKUP_ID), Inbound.text("No, yo lo paso buscando")]
)
def test_pickup_skips_the_address(inbound: Inbound) -> None:
    # Production: «No, yo lo paso buscando» was saved as the address.
    result = step(MENU, _at_address(), inbound)
    (handoff,) = [a for a in result.actions if isinstance(a, Handoff)]
    assert handoff.summary["collected"] == {"entrega": "Pasa a buscarlo"}


def test_a_typed_address_is_delivery() -> None:
    result = step(MENU, _at_address(), Inbound.text("Calle 10 # 5-20, Centro"))
    (handoff,) = [a for a in result.actions if isinstance(a, Handoff)]
    assert handoff.summary["collected"] == {
        "direccion": "Calle 10 # 5-20, Centro",
        "entrega": "A domicilio",
    }


def test_the_starter_menu_offers_pickup_without_republishing() -> None:
    menu = build_starter_menu(StarterFacts(business_name="Bianki"))
    state = ThreadMenuState(node_id="resumen", context={CTX_ORDER: [_line(SHAWARMA)]})
    result = step(menu, state, Inbound.button_reply("confirm"))
    assert any(isinstance(a, SendButtons) and a.buttons[0].id == PICKUP_ID for a in result.actions)


# --- 5. the greeting before the menu ---------------------------------------------------


def test_the_greeting_is_the_start_of_the_first_message() -> None:
    result = step(MENU, ThreadMenuState(), Inbound.text("Buenas", first_message=True))
    sends = [a for a in result.actions if isinstance(a, SendText | SendButtons | SendList)]
    assert len(sends) == 1  # one message: the greeting cannot arrive after the question
    first = result.actions[0]
    assert isinstance(first, SendButtons)
    assert first.body.startswith(MENU.entry.welcome)
    assert first.body.endswith(MENU.nodes["inicio"].body)  # type: ignore[union-attr]


# --- m-25192040: a person, the payment data ---------------------------------------------


@pytest.mark.parametrize("node", ["inicio", "agregado", "resumen"])
def test_asking_for_a_person_hands_over_from_any_step(node: str) -> None:
    state = ThreadMenuState(node_id=node, context={CTX_ORDER: [_line(SHAWARMA)]})
    result = step(MENU, state, Inbound.text("Puedo hablar con alguien"), catalog=CATALOG)
    assert result.handed_off and result.state.paused
    (handoff,) = [a for a in result.actions if isinstance(a, Handoff)]
    assert handoff.reason == "customer_request"


def test_a_person_request_with_a_confirmed_order_is_not_held_for_payment() -> None:
    result = step(
        MENU,
        _at_address(),
        Inbound.text("quiero hablar con una persona"),
        payment_methods=(PAGO_MOVIL,),
    )
    assert result.handed_off and result.state.node_id != PAYMENT_NODE_ID


def test_a_long_address_mentioning_a_person_is_an_address() -> None:
    text = "Calle 8 entre 5 y 6, pregunten por mi mamá, ella puede hablar con alguien del local"
    result = step(MENU, _at_address(), Inbound.text(text))
    (handoff,) = [a for a in result.actions if isinstance(a, Handoff)]
    assert handoff.reason == "order_confirmed"
    assert handoff.summary["collected"]["direccion"] == text


def test_asking_for_the_payment_data_lists_the_methods_and_keeps_the_place() -> None:
    state = _added(SHAWARMA)
    result = step(
        MENU,
        state,
        Inbound.text("Me puede enviar los datos de pago móvil"),
        catalog=CATALOG,
        payment_methods=(PAGO_MOVIL,),
    )
    assert not result.handed_off
    assert "Pago móvil" in _bodies(result.actions)
    assert result.state.node_id == "agregado"
    assert result.state.context[CTX_ORDER] == state.context[CTX_ORDER]


def test_asking_for_the_payment_data_with_no_method_hands_over() -> None:
    result = step(MENU, ThreadMenuState(node_id="inicio"), Inbound.text("¿Cómo pago?"))
    assert result.handed_off and result.state.paused


def test_at_the_payment_question_a_method_name_is_a_pick_not_a_request() -> None:
    asked = step(MENU, _at_address(), Inbound.text("Calle 5"), payment_methods=(PAGO_MOVIL,))
    assert asked.state.node_id == PAYMENT_NODE_ID
    picked = step(MENU, asked.state, Inbound.text("Pago móvil"), payment_methods=(PAGO_MOVIL,))
    assert any(type(a).__name__ == "SendPaymentCard" for a in picked.actions)


# --- review of m-25192038 / m-25192040 ---------------------------------------------------

#: Venezuelan / Colombian addresses that use the request words as landmarks or courier
#: instructions. Each must stay the ADDRESS (when in doubt, it is the address).
ADVERSARIAL_ADDRESSES = (
    "Av principal, paso por el puente, casa 4",
    "Calle 5 #10, que me llame al llegar",
    "Calle 5, al lado del pago movil",
    "Barrio Obrero, frente al banco, que me llamen al llegar",
    "Pueblo Nuevo, donde hay alguien vendiendo empanadas",
    "Carrera 19 con calle 14, edificio Pago Movil, piso 2",
    "La Concordia, por donde pago la luz",
    "Urb. Las Lomas, paso a buscar la vía, quinta azul",
    "Al lado de la panadería, el señor me puede llamar",
    "Cra 7 # 45-12 apto 301, si no estoy hablar con el portero",
    "Sector La Guayana, vereda 3, para llevar a la casa del fondo",
    "Calle 10 # 5-20, lo recojo yo en la puerta",
)


@pytest.mark.parametrize("address", ADVERSARIAL_ADDRESSES)
def test_an_address_full_of_request_words_stays_the_address(address: str) -> None:
    result = step(MENU, _at_address(), Inbound.text(address), payment_methods=(PAGO_MOVIL,))
    assert not any(type(a).__name__ == "SendPaymentCard" for a in result.actions)
    assert result.state.node_id == PAYMENT_NODE_ID  # moved on as an address, to payment
    assert result.state.context["collected"] == {"direccion": address, "entrega": "A domicilio"}


def test_a_clear_short_request_at_the_address_still_counts() -> None:
    assert step(MENU, _at_address(), Inbound.text("quiero hablar con alguien")).handed_off
    asked = step(
        MENU, _at_address(), Inbound.text("los datos de pago"), payment_methods=(PAGO_MOVIL,)
    )
    assert "Pago móvil" in _bodies(asked.actions) and asked.state.node_id == "direccion"
    assert picks_up("No, yo lo paso buscando")


@pytest.mark.parametrize(
    "text",
    [
        "eso seria todo",
        "ok gracias",
        "listo gracias",
        "si porfa",
        "jaja",
        "jajajaja",
        "confirmo",
        "cuanto es el delivery",
        "tienen delivery",
        "Listo, eso es todo. Gracias!",
    ],
)
def test_more_small_talk_is_not_a_note(text: str) -> None:
    assert note_text(text) is None
    result = step(MENU, _added(SHAWARMA), Inbound.text(text), catalog=CATALOG)
    assert CTX_ORDER_NOTE not in result.state.context


def test_real_notes_still_are() -> None:
    for text in (
        "sin cebolla",
        "sin cebolla, gracias",
        "con extra salsa de ajo",
        "la ensalada sin tomate por favor",
    ):
        assert note_text(text) == text


@pytest.mark.parametrize(
    "text",
    ["kiero ablar con alguien", "hay alguien ahi?", "Hay alguien ahí", "q me llamen porfa"],
)
def test_misspelled_or_loose_person_requests_at_a_menu_step(text: str) -> None:
    assert asks_for_person(text)
    result = step(MENU, ThreadMenuState(node_id="inicio"), Inbound.text(text))
    assert result.handed_off


@pytest.mark.parametrize("text", ["me pasas los datos pa pagar", "a que cuenta transfiero"])
def test_more_payment_requests(text: str) -> None:
    assert asks_for_payment(text)
    result = step(
        MENU, ThreadMenuState(node_id="inicio"), Inbound.text(text), payment_methods=(PAGO_MOVIL,)
    )
    assert "Pago móvil" in _bodies(result.actions)


@pytest.mark.parametrize(
    "inbound",
    [
        Inbound.list_reply("prod:p2"),  # an old product list
        Inbound.button_reply("agregar_mas"),  # an old «Agregar más»
        Inbound.button_reply("ver_menu"),
        Inbound.button_reply("add_more"),
        Inbound.button_reply("confirm"),
    ],
)
def test_after_confirmar_old_taps_change_nothing(inbound: Inbound) -> None:
    # Review blocker 1: the order the customer confirmed is frozen.
    state = _at_address()
    result = step(MENU, state, inbound, catalog=CATALOG)
    assert result.state.context[CTX_ORDER] == state.context[CTX_ORDER]
    assert result.state.context[CTX_ORDER_CONFIRMED] is True
    assert result.state.node_id == "direccion"


@pytest.mark.parametrize("cancel", ["cancelar", "cancel"])
def test_after_confirmar_an_old_cancel_still_cancels(cancel: str) -> None:
    result = step(MENU, _at_address(), Inbound.button_reply(cancel), catalog=CATALOG)
    assert CTX_ORDER not in result.state.context
    assert CTX_ORDER_CONFIRMED not in result.state.context


def test_the_quantity_message_says_the_new_total_not_an_addition() -> None:
    state = _added(SHAWARMA)
    state.context[CTX_ORDER][0]["qty"] = 3  # it already had 3
    result = step(MENU, state, Inbound.text("2"), catalog=CATALOG)
    assert result.state.context[CTX_ORDER][0]["qty"] == 2
    assert result.actions[0].body == "Listo, ahora tienes 2 x Shawarma de pollo en tu pedido."
    assert [b.title for b in result.actions[0].buttons][0] == "Agregar más"  # type: ignore[union-attr]


def test_the_starter_text_after_a_pick_tells_what_can_be_typed() -> None:
    from qualify_api.whatsapp.menus.starter import ADDED_BODY, ADDED_BODY_V1

    picked = step(
        MENU,
        ThreadMenuState(node_id="productos"),
        Inbound.list_reply("prod:p1"),
        catalog=CATALOG,
    )
    assert MENU.nodes["agregado"].body == ADDED_BODY_V1  # type: ignore[union-attr]
    assert picked.actions[0].body == ADDED_BODY  # a published old default: new text
    assert len(ADDED_BODY) <= 1024

    data = MENU.model_dump(mode="json")
    data["nodes"]["agregado"]["body"] = "¡Anotado! ¿Algo más?"
    own = type(MENU).model_validate(data)
    again = step(own, ThreadMenuState(node_id="productos"), Inbound.list_reply("prod:p1"),
                 catalog=CATALOG)  # fmt: skip
    assert again.actions[0].body == "¡Anotado! ¿Algo más?"  # the owner's text is kept


def test_a_note_names_the_add_more_button_the_owner_chose() -> None:
    data = MENU.model_dump(mode="json")
    for option in data["nodes"]["agregado"]["options"]:
        if option["id"] == "agregar_mas":
            option["label"] = "Pedir otra cosa"
    own = type(MENU).model_validate(data)
    noted = step(own, _added(SHAWARMA), Inbound.text("sin cebolla"), catalog=CATALOG)
    body = noted.actions[0].body
    assert body.endswith("Para sumar productos, toca «Pedir otra cosa».")
    assert "Pedir otra cosa" in [b.title for b in noted.actions[0].buttons]  # type: ignore[union-attr]


def test_a_pickup_order_ends_with_the_pickup_closing() -> None:
    result = step(MENU, _at_address(), Inbound.button_reply(PICKUP_ID))
    assert result.actions[0].body == (
        "¡Gracias! Una persona del equipo te confirma a qué hora puedes pasar a buscarlo."
    )
    delivered = step(MENU, _at_address(), Inbound.text("Calle 5 #12"))
    assert "tiempo de entrega" in delivered.actions[0].body
