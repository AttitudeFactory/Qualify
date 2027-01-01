"""m-25460500: the menu engine while the business is closed — pure."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from typing import Any

import pytest

from qualify_api.whatsapp.closed_texts import ClosedNow, fill_opening
from qualify_api.whatsapp.menus.engine import (
    CTX_MENU_CHANGED,
    CTX_ORDER,
    CTX_ORDER_CONFIRMED,
    ORDER_ADD_MORE_ID,
    ORDER_CANCEL_ID,
    ORDER_CONFIRM_ID,
    PAYMENT_CLOSING,
    PAYMENT_ON_DELIVERY_CLOSING,
    PRODUCT_ROW_PREFIX,
    CatalogItem,
    Handoff,
    Inbound,
    PaymentOption,
    SendText,
    StepResult,
    ThreadMenuState,
    payment_card,
    step,
)
from qualify_api.whatsapp.menus.examples import BIANKI_DEMO_MENU as MENU
from qualify_api.whatsapp.menus.schema import MenuDefinition
from qualify_api.whatsapp.menus.starter import CONFIRMED_MESSAGE, PERSON_TEXT

OPENING = "hoy a las 4 p. m."
TAKES = ClosedNow(OPENING)
REFUSES = ClosedNow(OPENING, takes_orders=False)
CATALOG = [CatalogItem("p1", "Arepa", Decimal("1000"), "COP", "Arepas")]


def _tap(option: str) -> Inbound:
    return Inbound(kind="button_reply", value=option)


def _say(text: str) -> Inbound:
    return Inbound(kind="text", value=text)


def _step(
    state: ThreadMenuState, inbound: Inbound, closed: ClosedNow | None, menu: MenuDefinition = MENU
) -> StepResult:
    return step(menu, state, inbound, catalog=CATALOG, live_catalog=True, closed=closed)


def _texts(result: StepResult) -> list[str]:
    return [a.body for a in result.actions if isinstance(a, SendText)]


@pytest.fixture
def cart() -> ThreadMenuState:
    """One arepa in the order, at «Producto agregado»."""
    picked = _step(ThreadMenuState(node_id="productos"), _tap(f"{PRODUCT_ROW_PREFIX}p1"), None)
    assert picked.state.node_id == "agregado" and picked.state.context[CTX_ORDER]
    return picked.state


def _menu(**nodes: dict[str, Any]) -> MenuDefinition:
    data = MENU.model_dump(mode="json")
    for node_id, changes in nodes.items():
        data["nodes"][node_id].update(changes)
    return MenuDefinition.model_validate(data)


@pytest.mark.parametrize(
    "inbound", [_say("menú"), _say("/menu"), _say("Hacer pedido"), _tap("ver_menu")]
)
def test_no_way_in_starts_an_order(inbound: Inbound) -> None:
    result = _step(ThreadMenuState(node_id="inicio"), inbound, REFUSES)

    assert _texts(result) == [REFUSES.no_orders]
    assert not result.state.context.get(CTX_ORDER)
    assert result.state.node_id == "inicio" and not result.state.paused


@pytest.mark.parametrize(
    ("node_id", "inbound"),
    [
        ("agregado", _tap("agregar_mas")),
        ("agregado", _tap("ver_pedido")),
        ("agregado", _say("3")),  # a quantity, never the third button («Cancelar pedido»)
        ("agregado", _say("sin cebolla")),
        ("resumen", _tap(ORDER_CONFIRM_ID)),
        ("resumen", _tap(ORDER_ADD_MORE_ID)),
        ("resumen", _say("sin cebolla")),
        ("productos", _tap(f"{PRODUCT_ROW_PREFIX}p1")),
        ("inicio", _tap(f"{PRODUCT_ROW_PREFIX}p1")),  # old buttons, from anywhere
        ("inicio", _tap(ORDER_CONFIRM_ID)),
        (None, _tap(ORDER_CONFIRM_ID)),
        (None, _tap(f"{PRODUCT_ROW_PREFIX}p1")),
    ],
)
def test_an_open_order_is_neither_extended_nor_confirmed_nor_lost(
    cart: ThreadMenuState, node_id: str | None, inbound: Inbound
) -> None:
    result = _step(replace(cart, node_id=node_id), inbound, REFUSES)

    assert _texts(result) == [REFUSES.no_orders]
    assert result.state.context[CTX_ORDER] == cart.context[CTX_ORDER]
    assert not result.state.context.get(CTX_ORDER_CONFIRMED)
    assert not result.state.paused


def test_the_order_goes_on_when_it_opens(cart: ThreadMenuState) -> None:
    refused = _step(replace(cart, node_id="resumen"), _tap(ORDER_CONFIRM_ID), REFUSES)

    shown = _step(refused.state, _tap(ORDER_CONFIRM_ID), None)  # an old button: seen again
    opened = _step(shown.state, _tap(ORDER_CONFIRM_ID), None)

    assert shown.state.node_id == "resumen"
    assert opened.state.context[CTX_ORDER_CONFIRMED]
    assert opened.state.node_id == "direccion"


@pytest.mark.parametrize(
    ("node_id", "inbound"), [("agregado", _tap("cancelar")), ("resumen", _tap(ORDER_CANCEL_ID))]
)
def test_cancelling_still_works(cart: ThreadMenuState, node_id: str, inbound: Inbound) -> None:
    result = _step(replace(cart, node_id=node_id), inbound, REFUSES)

    assert not result.state.context.get(CTX_ORDER)
    assert _texts(result) == [MENU.nodes["cancelado"].body]


def test_questions_and_a_person_still_work(cart: ThreadMenuState) -> None:
    hours = _step(cart, _say("horario"), REFUSES)
    person = _step(cart, _say("persona"), REFUSES)

    assert _texts(hours) == [MENU.nodes["horario"].body]
    assert any(isinstance(a, Handoff) for a in person.actions) and person.state.paused


def test_a_changed_menu_waits_for_the_opening_to_show_the_order(cart: ThreadMenuState) -> None:
    changed = replace(cart, context={**cart.context, CTX_MENU_CHANGED: True})

    closed = _step(changed, _say("horario"), REFUSES)
    assert closed.state.context[CTX_MENU_CHANGED]

    opened = _step(closed.state, _say("hola"), None)
    assert CTX_MENU_CHANGED not in opened.state.context


@pytest.mark.parametrize(
    "inbound", [_say("menú"), _say("3"), _tap("ver_pedido"), _tap("agregar_mas")]
)
def test_taking_orders_is_exactly_todays_menu(cart: ThreadMenuState, inbound: Inbound) -> None:
    assert _step(cart, inbound, TAKES) == _step(cart, inbound, None)


def test_our_texts_promise_no_answer_soon_and_the_owners_are_untouched() -> None:
    ours = _menu(persona={"message": PERSON_TEXT})
    state = ThreadMenuState(node_id="inicio")

    (said,) = _texts(_step(state, _tap("persona"), TAKES, ours))
    own = _menu(persona={"message": "Ya te atiende Rosa, en un momento."})
    (owners,) = _texts(_step(state, _tap("persona"), TAKES, own))

    assert "momento" not in said and OPENING in said
    assert owners == "Ya te atiende Rosa, en un momento."
    assert _texts(_step(state, _tap("persona"), None, ours)) == [PERSON_TEXT]


def test_an_order_confirmed_before_closing_reaches_a_person(cart: ThreadMenuState) -> None:
    ours = _menu(pedido_confirmado={"message": CONFIRMED_MESSAGE})
    confirmed = _step(replace(cart, node_id="resumen"), _tap(ORDER_CONFIRM_ID), None, ours)

    done = _step(confirmed.state, _say("Calle 1 # 2-3, Centro"), REFUSES, ours)

    assert done.state.paused and any(isinstance(a, Handoff) for a in done.actions)
    (said,) = _texts(done)
    assert "momento" not in said and OPENING in said


def test_a_payment_card_promises_no_answer_soon() -> None:
    cash = PaymentOption(id="m", name="Efectivo", pay_on_delivery=True)
    totals = {"COP": Decimal("1000")}
    both = {**totals, "USD": Decimal("2")}

    assert PAYMENT_ON_DELIVERY_CLOSING in payment_card(cash, totals=totals).caption
    assert OPENING in payment_card(cash, totals=totals, closed=TAKES).caption
    mixed = payment_card(PaymentOption(id="n", name="Zelle", currency="USD"), totals=both)
    later = payment_card(
        PaymentOption(id="n", name="Zelle", currency="USD"), totals=both, closed=TAKES
    )
    assert OPENING not in mixed.caption and OPENING in later.caption
    assert "{" not in later.caption
    other = PaymentOption(id="n", name="Zelle", currency="COP")
    assert PAYMENT_CLOSING in payment_card(other, totals=totals, closed=TAKES).caption


def test_the_opening_does_not_double_the_point() -> None:
    assert fill_opening("Abrimos {apertura}. Chao.", "hoy a las 4 p. m.") == (
        "Abrimos hoy a las 4 p. m. Chao."
    )
    assert fill_opening("Abrimos {apertura}.", "hoy a las 16:00") == "Abrimos hoy a las 16:00."
