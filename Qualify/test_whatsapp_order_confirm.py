"""m-25379654: «Confirmar pedido» on the order card: what the owner reads before the tap, and
the tap itself over a fake gateway (nothing is sent)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from qualify_api.whatsapp.order_confirm import OrderChanged, StockCheck
from qualify_api.whatsapp.orders import PARTIAL_TOTAL_LABEL as ORDERS_PARTIAL_TOTAL_LABEL
from qualify_api.whatsapp.orders import PreviousOrder, order_ready_text, read_order

from . import whatsapp_chats_state as state_module
from .whatsapp_chats_state import WhatsAppChatsState
from .whatsapp_chats_vm import (
    CONFIRM_ORDER_CHANGED,
    ORDER_TITLE_CART,
    ORDER_TITLE_FLOW,
    ORDER_TITLE_MENU,
    PARTIAL_TOTAL_LABEL,
    OrderCardVM,
    build_order_card,
    build_previous_order,
    order_summary_label,
)
from .whatsapp_tab_chats import _confirm_order_block

NOW = datetime(2026, 12, 22, 15, 0, tzinfo=UTC)
TENANT = UUID("a0000000-0000-4000-8000-000025379654")
USER = UUID("e0000000-0000-4000-8000-000025379654")
CONN = "d0000000-0000-4000-8000-000025379654"
THREAD = "f0000000-0000-4000-8000-000025379654"
TRACKED = StockCheck(tracked=1)


def _order(line: dict[str, Any] | None = None, **overrides: Any) -> Any:
    item = {
        "product_id": "30000000-0000-4000-8000-000000000001",
        "name": "Arepa",
        "qty": 3,
        "unit_price": "6000",
        "currency": "COP",
        "linked": True,
    } | (line or {})
    record = {
        "items": [item],
        "total": "18000",
        "currency": "COP",
        "confirmed_at": NOW.isoformat(),
        "source_message_id": "wamid.flow",
        "source": "flow",
        "confirmable": True,
    }
    return read_order({"_order": record | overrides})


def _card(order: Any, stock: StockCheck | None = TRACKED) -> OrderCardVM:
    checks = {} if stock is None else {"wamid.flow": stock}
    return build_order_card(order, now=NOW, zone=ZoneInfo("UTC"), stock=checks)


_LOWERS = "Al confirmar, restamos estas unidades de «Disponibles» en tu Galería."
_SOME = (
    "Al confirmar, restamos de «Disponibles» en tu Galería las unidades de los productos "
    "que llevas contados."
)
_CLOSING = "No se puede deshacer desde aquí. A tu cliente no le llega ningún mensaje."
_SHORT = "Si confirmas igual, Arepa quedará en 0 disponibles."


def test_a_live_order_waits_for_the_owner() -> None:
    card = _card(_order())
    assert (card.title, card.total_label) == (ORDER_TITLE_FLOW, "$18.000\u00a0COP")
    assert card.confirm_key and card.confirm_notices == [] and card.price_notice == ""
    assert card.confirmed_label.startswith("Llegó")


@pytest.mark.parametrize(
    ("check", "hint"),
    [
        (StockCheck(tracked=1), f"{_LOWERS} {_CLOSING}"),
        (StockCheck(tracked=1, partial=True), f"{_SOME} {_CLOSING}"),
        (
            StockCheck(),
            "Queda marcado como confirmado para tu negocio. "
            "A tu cliente no le llega ningún mensaje.",
        ),
        (StockCheck(tracked=1, short=(("Arepa", 2),)), f"{_SHORT} {_CLOSING}"),
        (StockCheck(tracked=2, short=(("Arepa", 2),)), f"{_LOWERS} {_SHORT} {_CLOSING}"),
        (
            StockCheck(tracked=2, partial=True, short=(("Arepa", 2),)),
            f"{_SOME} {_SHORT} {_CLOSING}",
        ),
        (
            StockCheck(tracked=3, short=(("Arepa", 2), ("Jugo", 0), ("Café", 1))),
            f"Si confirmas igual, Arepa, Jugo y Café quedarán en 0 disponibles. {_CLOSING}",
        ),
    ],
)
def test_the_explanation_says_what_will_happen(check: StockCheck, hint: str) -> None:
    assert _card(_order(), check).confirm_hint == hint


@pytest.mark.parametrize(
    ("left", "text"),
    [
        (2, "No alcanza: quedan 2 de Arepa."),
        (1, "No alcanza: queda 1 de Arepa."),
        (0, "No alcanza: no quedan unidades de Arepa."),
    ],
)
def test_short_stock_is_said_before_confirming(left: int, text: str) -> None:
    card = _card(_order(), StockCheck(tracked=1, short=(("Arepa", left),)))
    assert card.confirm_notices == [text] and card.confirm_key


def test_a_deleted_product_is_said_before_confirming() -> None:
    gone = _card(_order(), StockCheck(missing=("Arepa",)))
    assert gone.confirm_notices == ["Arepa ya no está en tu Galería. Revisa si todavía lo vendes."]
    some = _card(_order(), StockCheck(tracked=1, partial=True, missing=("Arepa",)))
    assert some.confirm_notices == ["Arepa ya no está en tu Galería: no hay nada que restar."]


def test_a_changed_price_is_said_before_confirming() -> None:
    changed = {"price_mismatch": True, "gallery_unit_price": "7000", "gallery_currency": "COP"}
    said = (
        "El precio de Arepa cambió desde que tu cliente abrió el formulario. "
        "Revísalo antes de confirmar."
    )
    card = _card(_order(changed))
    assert card.price_notice == f"{said} El total usa el precio que vio tu cliente."
    assert card.lines[0].price_note == "En tu Galería: $7.000\u00a0COP cada uno"
    # The customer saw no price: there is no total to talk about.
    assert _card(_order(changed | {"unit_price": None}, total="0")).price_notice == said


def test_a_confirmed_order_shows_it_and_nothing_to_tap() -> None:
    card = _card(_order({"price_mismatch": True}, owner_confirmed={"at": NOW.isoformat()}), None)
    assert card.confirm_key == card.price_notice == ""
    assert card.owner_confirmed_label.startswith("Confirmado por tu negocio · 3:00")


def test_a_cart_is_confirmed_too_and_every_other_order_stays_as_it_was() -> None:
    cart = _card(_order(source="cart"))
    assert cart.title == ORDER_TITLE_CART and cart.confirm_key
    old_cart = _card(_order(source="cart", confirmable=None))  # stored before this version
    assert (old_cart.title, old_cart.confirm_key) == (ORDER_TITLE_CART, "")
    fixed = _order({"linked": False, "unit_price": None}, total="0", confirmable=False)
    for order in (_order(source=None, confirmable=None), fixed):
        card = _card(order, None)
        assert (card.title, card.confirm_key) == (ORDER_TITLE_MENU, "")
        assert card.confirmed_label.startswith("Confirmado")


def test_the_folded_card_says_it_waits() -> None:
    state = _state()
    assert state.order_strip_label == "Pedido · 3 productos · $18.000\u00a0COP · Por confirmar"
    state._order_raw = _order(owner_confirmed={"at": NOW.isoformat()})
    state._render_conversation()
    assert state.order_strip_label == "Pedido · 3 productos · $18.000\u00a0COP"


def test_previous_orders_say_whether_they_were_confirmed() -> None:
    def line(stock: StockCheck | None = None, **overrides: Any) -> tuple[str, str]:
        previous = PreviousOrder(order=_order(**overrides))
        vm = build_previous_order(previous, now=NOW, zone=ZoneInfo("UTC"), stock=stock)
        return vm.origin_label.split(" · ")[0], vm.confirm_line

    origin, confirmed = line(owner_confirmed={"at": NOW.isoformat()})
    assert origin == "Desde tu formulario"
    assert confirmed.startswith("Confirmado por tu negocio · 3:00")
    assert line(TRACKED)[1] == (
        "Sin confirmar: no restamos estas unidades. Si lo vendiste, corrige «Disponibles» "
        "en tu Galería."
    )
    assert line(StockCheck())[1] == ""
    assert line(TRACKED, source="cart", confirmable=None) == ("Desde tu catálogo", "")


def test_the_block_renders() -> None:
    block = str(_confirm_order_block())
    assert "Confirmar pedido" in block and "confirm_error" in block


class FakeGateway:
    def __init__(self) -> None:
        self.calls: list[Any] = []
        self.fail: Exception | None = None
        self.took = True

    def confirm_order(self, *args: Any) -> bool:
        self.calls.append(args)
        if self.fail is not None:
            raise self.fail
        return self.took


@pytest.fixture
def gw(monkeypatch: pytest.MonkeyPatch) -> FakeGateway:
    fake = FakeGateway()

    async def tenant(self: WhatsAppChatsState) -> UUID:
        return TENANT

    async def login(self: WhatsAppChatsState) -> None:
        return None

    async def acting(self: WhatsAppChatsState, tenant_id: UUID) -> UUID:
        return USER

    monkeypatch.setattr(state_module, "gateway", lambda: fake)
    monkeypatch.setattr(WhatsAppChatsState, "_tenant", tenant)
    monkeypatch.setattr(WhatsAppChatsState, "_login", login)
    monkeypatch.setattr(WhatsAppChatsState, "_acting_user", acting)
    return fake


def _state() -> Any:
    state = WhatsAppChatsState()
    state._connection_id, state.open_thread_id = CONN, THREAD
    state._order_raw, state._stock_checks = _order(), {"wamid.flow": TRACKED}
    state._render_conversation()
    return state


async def _tap(state: Any, key: str) -> str:
    return str([e async for e in WhatsAppChatsState.confirm_order.fn(state, key)])


async def test_the_tap_confirms_what_was_on_screen(gw: FakeGateway) -> None:
    state = _state()
    events = await _tap(state, state.order.confirm_key)
    assert gw.calls == [(TENANT, UUID(CONN), UUID(THREAD), USER, "wamid.flow", TRACKED)]
    assert "Pedido confirmado. Ya restamos tus disponibles." in events and state.acting == ""
    gw.took = False
    events = await _tap(state, state.order.confirm_key)
    assert "Pedido confirmado." in events and "Ya restamos" not in events


async def test_a_card_that_changed_is_not_confirmed(gw: FakeGateway) -> None:
    state = _state()
    old = state.order.confirm_key
    state._stock_checks = {"wamid.flow": StockCheck(tracked=1, short=(("Arepa", 1),))}
    state._render_conversation()
    await _tap(state, old)
    assert gw.calls == [] and state.banner == state.confirm_error == CONFIRM_ORDER_CHANGED

    gw.fail = OrderChanged()  # it changed after the last read
    events = await _tap(state, state.order.confirm_key)
    assert (
        state.banner == state.confirm_error == CONFIRM_ORDER_CHANGED
        and "Pedido confirmado." not in events
    )
    assert state.acting == ""

    state._render_conversation()  # a refresh that still finds this order waiting
    assert state.confirm_error == CONFIRM_ORDER_CHANGED

    gw.fail = None
    await _tap(state, state.order.confirm_key)
    assert state.confirm_error == ""


@pytest.mark.parametrize(
    "after",
    [
        {"source_message_id": "wamid.new"},  # another order took its place
        {"owner_confirmed": {"at": NOW.isoformat()}},  # someone else confirmed it
        {"source": None, "confirmable": None},
    ],
)
async def test_the_refusal_goes_with_its_order(gw: FakeGateway, after: dict[str, Any]) -> None:
    state = _state()
    gw.fail = OrderChanged()
    await _tap(state, state.order.confirm_key)
    assert state.confirm_error == CONFIRM_ORDER_CHANGED
    state._order_raw = _order(**after)
    state._stock_checks = {"wamid.new": TRACKED}
    state._render_conversation()
    assert state.confirm_error == ""


def test_a_total_that_leaves_a_line_out_says_so() -> None:
    order = _order()
    unpriced = replace(order.lines[0], unit_price=None, linked=False)
    partial = replace(order, lines=(*order.lines, unpriced))
    assert _card(order).total_caption == "Total"
    assert _card(partial).total_caption == PARTIAL_TOTAL_LABEL == ORDERS_PARTIAL_TOTAL_LABEL
    assert order_summary_label(partial).endswith(" + productos sin precio")
    card = _card(partial)
    assert (card.total_suffix, card.lines[-1].amount) == (" + productos sin precio", "Sin precio")
    assert "total" not in card.ready_hint
    assert "Falta sumar los productos sin precio." in order_ready_text(partial)
    assert "Falta sumar" not in order_ready_text(order)
    cart = _card(replace(partial, source="cart", confirmable=False))
    assert cart.lines[-1].amount == "" and cart.total_suffix == ""
