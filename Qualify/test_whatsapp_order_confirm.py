"""m-25379654: «Confirmar pedido» on the order card: what the owner reads before the tap, and
the tap itself over a fake gateway (nothing is sent)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from qualify_api.whatsapp.order_confirm import OrderChanged, StockCheck
from qualify_api.whatsapp.orders import read_order

from . import whatsapp_chats_state as state_module
from .whatsapp_chats_state import WhatsAppChatsState
from .whatsapp_chats_vm import (
    CONFIRM_ORDER_CHANGED,
    ORDER_TITLE_CART,
    ORDER_TITLE_FLOW,
    ORDER_TITLE_MENU,
    OrderCardVM,
    build_order_card,
)
from .whatsapp_tab_chats import _confirm_order_block

NOW = datetime(2026, 12, 22, 15, 0, tzinfo=UTC)
TENANT = UUID("a0000000-0000-4000-8000-000025379654")
USER = UUID("e0000000-0000-4000-8000-000025379654")
CONN = "d0000000-0000-4000-8000-000025379654"
THREAD = "f0000000-0000-4000-8000-000025379654"
TRACKED = StockCheck(tracked=True)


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
    }
    return read_order({"_order": record | overrides})


def _card(order: Any, stock: StockCheck | None = TRACKED) -> OrderCardVM:
    return build_order_card(order, now=NOW, zone=ZoneInfo("UTC"), stock=stock)


def test_a_live_order_waits_for_the_owner() -> None:
    card = _card(_order())
    assert (card.title, card.total_label) == (ORDER_TITLE_FLOW, "COP 18.000")
    assert card.confirm_key and card.confirm_notices == [] and card.price_notice == ""
    assert card.confirm_hint == (
        "Al confirmar, restamos este pedido de tus disponibles. "
        "A tu cliente no le llega ningún mensaje."
    )
    assert card.confirmed_label.startswith("Llegó")
    untracked = _card(_order(), StockCheck())
    assert untracked.confirm_hint == "A tu cliente no le llega ningún mensaje."


@pytest.mark.parametrize(
    ("left", "text"),
    [
        (2, "No alcanza: quedan 2 de Arepa."),
        (1, "No alcanza: queda 1 de Arepa."),
        (0, "No alcanza: no quedan unidades de Arepa."),
    ],
)
def test_short_stock_is_said_before_confirming(left: int, text: str) -> None:
    card = _card(_order(), StockCheck(tracked=True, short=(("Arepa", left),)))
    assert card.confirm_notices == [text] and card.confirm_key
    assert "Si confirmas igual, quedarás con 0 disponibles de Arepa." in card.confirm_hint


def test_a_changed_price_and_a_deleted_product_are_said_before_confirming() -> None:
    changed = {"price_mismatch": True, "gallery_unit_price": "7000", "gallery_currency": "COP"}
    card = _card(_order(changed), StockCheck(missing=("Arepa",)))
    assert card.price_notice == (
        "El precio de Arepa cambió desde que tu cliente abrió el formulario. "
        "Revísalo antes de confirmar."
    )
    assert card.lines[0].price_note == "En tu Galería: COP 7.000 cada uno"
    assert card.confirm_notices == ["Arepa ya no está en tu Galería: no hay nada que restar."]


def test_a_confirmed_order_shows_it_and_nothing_to_tap() -> None:
    order = _order({"price_mismatch": True}, owner_confirmed={"at": NOW.isoformat()})
    card = _card(order, None)
    assert card.confirm_key == card.price_notice == ""
    assert card.owner_confirmed_label.startswith("Pedido confirmado · ")


def test_a_cart_is_confirmed_too_and_menu_and_fixed_form_orders_stay_as_they_were() -> None:
    cart = _card(_order(source="cart"))
    assert cart.title == ORDER_TITLE_CART and cart.confirm_key
    for order in (_order(source=None), _order({"linked": False, "unit_price": None}, total="0")):
        card = _card(order, None)
        assert (card.title, card.confirm_key) == (ORDER_TITLE_MENU, "")
        assert card.confirmed_label.startswith("Confirmado")


def test_the_block_renders() -> None:
    assert "Confirmar pedido" in str(_confirm_order_block())


class FakeGateway:
    def __init__(self) -> None:
        self.calls: list[Any] = []
        self.fail: Exception | None = None

    def confirm_order(self, *args: Any) -> bool:
        self.calls.append(args)
        if self.fail is not None:
            raise self.fail
        return True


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
    state._order_raw, state._stock_check = _order(), TRACKED
    state._render_conversation()
    return state


async def _tap(state: Any, key: str) -> str:
    return str([e async for e in WhatsAppChatsState.confirm_order.fn(state, key)])


async def test_the_tap_confirms_what_was_on_screen(gw: FakeGateway) -> None:
    state = _state()
    events = await _tap(state, state.order.confirm_key)
    assert gw.calls == [(TENANT, UUID(CONN), UUID(THREAD), USER, "wamid.flow", TRACKED)]
    assert "Pedido confirmado." in events and state.acting == ""


async def test_a_card_that_changed_is_not_confirmed(gw: FakeGateway) -> None:
    state = _state()
    old = state.order.confirm_key
    state._stock_check = StockCheck(tracked=True, short=(("Arepa", 1),))
    state._render_conversation()
    await _tap(state, old)
    assert gw.calls == [] and state.banner == CONFIRM_ORDER_CHANGED

    gw.fail = OrderChanged()  # it changed after the last read
    events = await _tap(state, state.order.confirm_key)
    assert state.banner == CONFIRM_ORDER_CHANGED and "Pedido confirmado." not in events
    assert state.acting == ""
