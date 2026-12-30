"""Bianki, 2026-11-30 (m-25192036): three live bugs of the WhatsApp ordering menu.

1. Amounts in different currencies were added up («USD 58.007» was $58.000 COP + $7 USD).
2. «Cancelar pedido» from «Producto agregado» said «cancelé» but kept the cart.
3. A cart lived forever with the price it was added at.

Plus the customer-facing product price («$» for both pesos and dollars)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest

from qualify_api.whatsapp.attachments import product_price_label
from qualify_api.whatsapp.menus.engine import (
    CART_IDLE_TTL,
    CTX_ORDER,
    CTX_ORDER_CONFIRMED,
    CTX_ORDER_EXPIRED,
    CTX_ORDER_NOTE,
    CTX_ORDER_NOTICE,
    CTX_ORDER_TOUCHED_AT,
    ORDER_EXPIRED_NOTICE,
    CatalogItem,
    Handoff,
    Inbound,
    PaymentOption,
    SendButtons,
    SendText,
    StepResult,
    ThreadMenuState,
    expire_stale_order,
    order_total,
    order_total_label,
    order_totals,
    payment_card_caption,
    step,
    touch_order,
)
from qualify_api.whatsapp.menus.examples import BIANKI_DEMO_MENU
from qualify_api.whatsapp.menus.schema import MenuDefinition
from qualify_api.whatsapp.orders import (
    CTX_ORDER_RECORD,
    order_ready_text,
    order_record_from_handoff,
    read_order,
)

NOW = datetime(2026, 11, 30, 18, 0, tzinfo=UTC)

SHAWARMA = CatalogItem("p-shawarma", "Shawarma de pollo", Decimal("7"), "USD", "Shawarmas")
COMBO = CatalogItem("p-combo", "Combo Pollo", Decimal("29000"), "COP", "Combos")
CATALOG = (SHAWARMA, COMBO)

# The production chat: one shawarma in USD, two combos in COP.
PROD_ORDER: list[dict[str, Any]] = [
    {"product_id": "p-shawarma", "name": "Shawarma de pollo", "qty": 1, "price": "7",
     "currency": "USD"},
    {"product_id": "p-combo", "name": "Combo Pollo", "qty": 2, "price": "29000",
     "currency": "COP"},
]  # fmt: skip


def _body(actions: list[Any]) -> str:
    return "\n".join(a.body for a in actions if isinstance(a, SendText | SendButtons))


def _at(node_id: str, order: list[dict[str, Any]] | None = None, **ctx: Any) -> ThreadMenuState:
    context: dict[str, Any] = dict(ctx)
    if order is not None:
        context[CTX_ORDER] = [dict(line) for line in order]
    return ThreadMenuState(node_id=node_id, context=context)


# --- 1. one total per currency ----------------------------------------------------------


def test_the_production_summary_never_adds_pesos_to_dollars() -> None:
    result = step(BIANKI_DEMO_MENU, _at("agregado", PROD_ORDER), Inbound.button_reply("ver_pedido"))
    body = _body(result.actions)
    assert "1 x Shawarma de pollo — $7\u00a0USD" in body
    assert "2 x Combo Pollo — $58.000\u00a0COP" in body
    assert "Total: $58.000\u00a0COP + $7\u00a0USD" in body
    assert "58.007" not in body


def test_order_totals_keep_one_amount_per_currency() -> None:
    assert order_totals(PROD_ORDER) == {"COP": Decimal("58000"), "USD": Decimal("7")}
    assert order_total_label(PROD_ORDER) == "$58.000\u00a0COP + $7\u00a0USD"
    assert order_total(PROD_ORDER) == (Decimal("0"), None)  # no single total exists
    assert order_total(PROD_ORDER[:1]) == (Decimal("7"), "USD")
    assert order_total_label([]) == "0"


def test_a_line_without_currency_never_borrows_another_lines() -> None:
    order = [*PROD_ORDER[:1], {"product_id": "x", "name": "Salsa", "qty": 1, "price": "2"}]
    result = step(BIANKI_DEMO_MENU, _at("agregado", order), Inbound.button_reply("ver_pedido"))
    body = _body(result.actions)
    assert "1 x Salsa — 2\n" in body
    assert "Total: 2 + $7\u00a0USD" in body


def test_the_confirmed_mixed_order_is_recorded_per_currency() -> None:
    state = _at("direccion", PROD_ORDER, **{CTX_ORDER_CONFIRMED: True})
    result = step(BIANKI_DEMO_MENU, state, Inbound.text("Calle 5 #12"))
    (handoff,) = [a for a in result.actions if isinstance(a, Handoff)]
    assert handoff.summary["total"] == "0" and handoff.summary["currency"] is None
    assert handoff.summary["totals"] == {"COP": "58000", "USD": "7"}

    record = order_record_from_handoff(handoff.summary, confirmed_at=NOW, source_message_id="w")
    assert record is not None
    assert (record["total"], record["currency"]) == ("0", None)
    assert record["totals"] == {"COP": "58000", "USD": "7"}
    order = read_order({CTX_ORDER_RECORD: record})
    assert order is not None and order.mixed_currency
    text = order_ready_text(order)
    assert "Total: $58.000\u00a0COP + $7\u00a0USD" in text and "58.007" not in text
    assert "1 x Shawarma de pollo — $7\u00a0USD" in text


def test_an_old_summed_record_reads_per_currency_without_being_rewritten() -> None:
    # What production stored before the fix: the sum labelled with the first currency.
    record = {
        "items": [
            {"product_id": "p-shawarma", "name": "Shawarma de pollo", "qty": 1,
             "unit_price": "7", "currency": "USD"},
            {"product_id": "p-combo", "name": "Combo Pollo", "qty": 2,
             "unit_price": "29000", "currency": "COP"},
        ],
        "total": "58007",
        "currency": "USD",
        "confirmed_at": NOW.isoformat(),
    }  # fmt: skip
    context = {CTX_ORDER_RECORD: record}
    order = read_order(context)
    assert order is not None
    assert order.totals_by_currency == {"COP": Decimal("58000"), "USD": Decimal("7")}
    assert "Total: $58.000\u00a0COP + $7\u00a0USD" in order_ready_text(order)
    assert context[CTX_ORDER_RECORD]["total"] == "58007"  # the stored record is untouched


PAGO_MOVIL = PaymentOption(id="m1", name="Pago móvil", currency="VES", instructions="Banco 0102")
ZELLE = PaymentOption(id="m2", name="Zelle", currency="USD", instructions="zelle@x.com")


def test_the_payment_question_and_card_show_every_currency() -> None:
    state = _at("direccion", PROD_ORDER, **{CTX_ORDER_CONFIRMED: True})
    asked = step(BIANKI_DEMO_MENU, state, Inbound.text("Calle 5"), payment_methods=(ZELLE,))
    assert "¿Cómo quieres pagar? Total: $58.000\u00a0COP + $7\u00a0USD" in _body(asked.actions)

    picked = step(BIANKI_DEMO_MENU, asked.state, Inbound.button_reply("pay:m2"),
                  payment_methods=(ZELLE,))  # fmt: skip
    (card,) = [a for a in picked.actions if type(a).__name__ == "SendPaymentCard"]
    assert "Total: $58.000\u00a0COP + $7\u00a0USD" in card.caption
    # One method cannot take two currencies: a person confirms the amount, never converted.
    assert card.caption.endswith(
        "Antes de pagar, espera un momento: una persona del equipo te confirma cuánto pagar "
        "en dólares."
    )
    assert "Te confirmamos" not in card.caption


def test_a_mixed_card_without_method_currency_names_the_chosen_one() -> None:
    method = PaymentOption(id="m3", name="Efectivo", instructions="En el local")
    caption = payment_card_caption(method, totals={"COP": Decimal("5"), "USD": Decimal("1")})
    assert caption.endswith("cuánto pagar en la moneda que elegiste.")
    on_delivery = PaymentOption(id="m4", name="Al recibir", pay_on_delivery=True)
    assert "Antes de pagar" in payment_card_caption(
        on_delivery, totals={"COP": Decimal("5"), "USD": Decimal("1")}
    )
    long = PaymentOption(id="m5", name="X", currency="USD", instructions="a" * 2000)
    mixed = payment_card_caption(long, totals={"COP": Decimal("5"), "USD": Decimal("1")})
    assert len(mixed) <= 1024 and mixed.endswith("en dólares.")
    assert len(payment_card_caption(long, totals={"COP": Decimal("5")}, limit=1000)) <= 1000


def test_a_single_currency_card_is_unchanged() -> None:
    caption = payment_card_caption(ZELLE, total=Decimal("7"), order_currency="USD")
    assert "Total: $7\u00a0USD" in caption and "Te confirmamos" not in caption
    mixed = payment_card_caption(PAGO_MOVIL, totals={"COP": Decimal("5"), "USD": Decimal("1")})
    assert "Total: $5\u00a0COP + $1\u00a0USD" in mixed and "en bolívares" in mixed


# --- 2. «Cancelar pedido» empties the cart on every route --------------------------------


def test_cancel_from_producto_agregado_empties_the_cart_then_a_new_pick_is_alone() -> None:
    state = _at("agregado", PROD_ORDER[:1], **{CTX_ORDER_TOUCHED_AT: NOW.isoformat()})
    cancelled = step(BIANKI_DEMO_MENU, state, Inbound.button_reply("cancelar"))
    assert "cancelé el pedido" in _body(cancelled.actions)
    assert CTX_ORDER not in cancelled.state.context
    assert CTX_ORDER_TOUCHED_AT not in cancelled.state.context

    at_products = step(BIANKI_DEMO_MENU, cancelled.state, Inbound.text("menú"), catalog=CATALOG)
    products = replace_node(at_products.state, "productos")
    added = step(BIANKI_DEMO_MENU, products, Inbound.list_reply("prod:p-combo"), catalog=CATALOG)
    summary = step(BIANKI_DEMO_MENU, added.state, Inbound.button_reply("ver_pedido"))
    body = _body(summary.actions)
    assert "Shawarma" not in body
    assert "1 x Combo Pollo — $29.000\u00a0COP" in body and "Total: $29.000\u00a0COP" in body


def replace_node(state: ThreadMenuState, node_id: str) -> ThreadMenuState:
    return ThreadMenuState(node_id=node_id, context=dict(state.context))


def test_cancel_also_drops_a_confirmed_flag() -> None:
    state = _at("agregado", PROD_ORDER, **{CTX_ORDER_CONFIRMED: True})
    result = step(BIANKI_DEMO_MENU, state, Inbound.text("Cancelar pedido"))  # typed
    assert CTX_ORDER not in result.state.context
    assert CTX_ORDER_CONFIRMED not in result.state.context


def _customized() -> MenuDefinition:
    """An owner's edit: the option has a generated id and leads to a renamed node that
    is the order summary's «Cancelar» target."""
    data = BIANKI_DEMO_MENU.model_dump(mode="json")
    data["nodes"]["chao"] = {"kind": "text", "title": "Chao", "body": "Listo, sin pedido."}
    data["nodes"]["resumen"]["cancel_next"] = "chao"
    for option in data["nodes"]["agregado"]["options"]:
        if option["id"] == "cancelar":
            option.update(id="opt_7f3a", label="No quiero nada", next="chao")
    return MenuDefinition.model_validate(data)


def test_an_owner_customized_cancel_route_is_recognised_by_its_target() -> None:
    result = step(_customized(), _at("agregado", PROD_ORDER), Inbound.button_reply("opt_7f3a"))
    assert CTX_ORDER not in result.state.context


def test_cancel_pointing_at_the_products_list_does_not_empty_the_cart_on_agregar_mas() -> None:
    # Review A, reproduced: the editor lets «Cancelar» lead to the products list.
    data = BIANKI_DEMO_MENU.model_dump(mode="json")
    data["nodes"]["resumen"]["cancel_next"] = "productos"
    definition = MenuDefinition.model_validate(data)
    state = _at("agregado", PROD_ORDER)
    result = step(definition, state, Inbound.button_reply("agregar_mas"), catalog=CATALOG)
    assert result.state.context[CTX_ORDER] == PROD_ORDER
    # The summary's own «Cancelar» still empties it.
    summary = step(definition, _at("resumen", PROD_ORDER), Inbound.button_reply("cancel"),
                   catalog=CATALOG)  # fmt: skip
    assert CTX_ORDER not in summary.state.context


def test_other_buttons_keep_the_cart() -> None:
    state = _at("agregado", PROD_ORDER)
    result = step(BIANKI_DEMO_MENU, state, Inbound.button_reply("agregar_mas"), catalog=CATALOG)
    assert result.state.context[CTX_ORDER] == PROD_ORDER


# --- 3. stale carts ----------------------------------------------------------------------


def test_a_cart_idle_for_longer_than_the_limit_is_dropped() -> None:
    assert timedelta(hours=6) == CART_IDLE_TTL
    old = (NOW - CART_IDLE_TTL - timedelta(minutes=1)).isoformat()
    state = _at("agregado", PROD_ORDER, **{CTX_ORDER_TOUCHED_AT: old, "collected": {"a": 1}})
    expired = expire_stale_order(state, now=NOW)
    assert expired.node_id is None
    assert CTX_ORDER not in expired.context and CTX_ORDER_TOUCHED_AT not in expired.context
    assert expired.context["collected"] == {"a": 1}

    recent = (NOW - CART_IDLE_TTL + timedelta(minutes=1)).isoformat()
    kept = _at("agregado", PROD_ORDER, **{CTX_ORDER_TOUCHED_AT: recent})
    assert expire_stale_order(kept, now=NOW) is kept


def test_a_confirmed_cart_whose_address_never_came_expires_but_not_the_recorded_order() -> None:
    record = {"items": [], "total": "7", "currency": "USD"}
    state = _at("direccion", PROD_ORDER, **{CTX_ORDER_CONFIRMED: True, CTX_ORDER_RECORD: record})
    expired = expire_stale_order(state, now=NOW, last_activity=NOW - timedelta(days=25))
    assert CTX_ORDER not in expired.context and CTX_ORDER_CONFIRMED not in expired.context
    assert expired.context[CTX_ORDER_RECORD] == record


def test_an_old_shape_cart_is_dated_by_the_rows_last_save() -> None:
    state = _at("agregado", PROD_ORDER)  # stored before the stamp existed
    assert (
        CTX_ORDER
        not in expire_stale_order(state, now=NOW, last_activity=NOW - timedelta(days=25)).context
    )
    assert expire_stale_order(state, now=NOW, last_activity=NOW - timedelta(hours=1)) is state
    assert expire_stale_order(state, now=NOW) is state  # undatable: kept


def test_touch_stamps_only_a_cart() -> None:
    context: dict[str, Any] = {CTX_ORDER: PROD_ORDER}
    touch_order(context, NOW)
    assert context[CTX_ORDER_TOUCHED_AT] == NOW.isoformat()
    empty: dict[str, Any] = {CTX_ORDER_TOUCHED_AT: "x"}
    touch_order(empty, NOW)
    assert empty == {}


def test_the_summary_reads_live_prices_and_says_what_changed() -> None:
    # The production line: added 25 days ago at $7 USD, the product is now $22.000 COP.
    repriced = CatalogItem("p-shawarma", "Shawarma de pollo", Decimal("22000"), "COP")
    state = _at("agregado", PROD_ORDER)
    result = step(BIANKI_DEMO_MENU, state, Inbound.button_reply("ver_pedido"),
                  catalog=(repriced,), live_catalog=True)  # fmt: skip
    body = _body(result.actions)
    assert "1 x Shawarma de pollo — $22.000\u00a0COP" in body
    assert "USD" not in body
    assert "Quitamos de tu pedido «Combo Pollo» porque ya no está disponible." in body
    assert "El precio de «Shawarma de pollo» cambió. Abajo va el precio de hoy." in body
    assert body.index("Quitamos") < body.index("1 x Shawarma")
    assert "Total: $22.000\u00a0COP" in body
    assert CTX_ORDER_NOTICE not in result.state.context  # told once

    again = step(
        BIANKI_DEMO_MENU,
        replace_node(result.state, "agregado"),
        Inbound.button_reply("ver_pedido"),
        catalog=(repriced,),
        live_catalog=True,
    )
    assert "Quitamos" not in _body(again.actions)


def test_an_unchanged_cart_is_left_as_stored() -> None:
    state = _at("agregado", PROD_ORDER)
    result = step(BIANKI_DEMO_MENU, state, Inbound.button_reply("agregar_mas"),
                  catalog=CATALOG, live_catalog=True)  # fmt: skip
    assert result.state.context[CTX_ORDER] == PROD_ORDER
    assert CTX_ORDER_NOTICE not in result.state.context


CHEAPER = CatalogItem("p-combo", "Combo Pollo", Decimal("25000"), "COP")


def test_after_confirmar_the_cart_is_frozen() -> None:
    # Review B: what the customer confirmed is what is recorded and charged.
    state = _at("direccion", PROD_ORDER[1:], **{CTX_ORDER_CONFIRMED: True})
    asked = step(BIANKI_DEMO_MENU, state, Inbound.text("Calle 5"), catalog=(CHEAPER,),
                 payment_methods=(PAGO_MOVIL,), live_catalog=True)  # fmt: skip
    body = _body(asked.actions)
    assert "cambió" not in body and "Total: $58.000\u00a0COP" in body
    assert asked.state.context[CTX_ORDER] == PROD_ORDER[1:]
    assert CTX_ORDER_NOTICE not in asked.state.context

    handed = step(BIANKI_DEMO_MENU, state, Inbound.text("Calle 5"), catalog=(CHEAPER,),
                  live_catalog=True)  # fmt: skip
    (handoff,) = [a for a in handed.actions if isinstance(a, Handoff)]
    assert handoff.summary["order"] == PROD_ORDER[1:] and handoff.summary["total"] == "58000"


def test_the_confirmar_tap_itself_freezes_what_the_customer_saw() -> None:
    state = _at("resumen", PROD_ORDER[1:])
    result = step(BIANKI_DEMO_MENU, state, Inbound.button_reply("confirm"), catalog=(CHEAPER,),
                  live_catalog=True)  # fmt: skip
    assert result.state.context[CTX_ORDER] == PROD_ORDER[1:]
    assert CTX_ORDER_NOTICE not in result.state.context


def _summary_after_pick() -> MenuDefinition:
    data = BIANKI_DEMO_MENU.model_dump(mode="json")
    data["nodes"]["productos"]["next_after_pick"] = "resumen"
    data["nodes"]["form"] = {"kind": "flow", "body": "Llena tu pedido.", "cta": "Pedir"}
    data["entry"]["keywords"]["formulario"] = "form"
    return MenuDefinition.model_validate(data)


def _reopened(
    node: str, inbound: Inbound, catalog: tuple[CatalogItem, ...], live: bool = True
) -> StepResult:
    state = _at(node, PROD_ORDER, last_added="p-shawarma", **{CTX_ORDER_CONFIRMED: True})
    return step(_summary_after_pick(), state, inbound, catalog=catalog, live_catalog=live)


@pytest.mark.parametrize(
    ("node", "inbound", "shawarmas"),
    [
        (
            "productos",
            Inbound.list_reply("prod:p-shawarma"),
            "2 x Shawarma de pollo — $14\u00a0USD",
        ),
        ("resumen", Inbound.text("sin cebolla"), "1 x Shawarma de pollo — $7\u00a0USD"),
        ("resumen", Inbound.text("3"), "3 x Shawarma de pollo — $21\u00a0USD"),
    ],
)
def test_changing_a_confirmed_cart_shows_todays_price_in_that_step(
    node: str, inbound: Inbound, shawarmas: str
) -> None:
    result = _reopened(node, inbound, (SHAWARMA, CHEAPER))
    body = _body(result.actions)
    assert "El precio de «Combo Pollo» cambió." in body
    assert shawarmas in body and "2 x Combo Pollo — $50.000\u00a0COP" in body
    assert CTX_ORDER_CONFIRMED not in result.state.context


def test_a_reopened_cart_drops_what_is_no_longer_offered() -> None:
    result = _reopened("resumen", Inbound.text("sin cebolla"), (SHAWARMA,))
    assert "Quitamos de tu pedido «Combo Pollo»" in _body(result.actions)
    assert result.state.context[CTX_ORDER] == PROD_ORDER[:1]


def test_the_form_over_a_repriced_confirmed_cart_is_not_the_customers_change() -> None:
    result = _reopened("direccion", Inbound.text("formulario"), (SHAWARMA, CHEAPER))
    body = _body(result.actions)
    assert "2 x Combo Pollo — $50.000\u00a0COP" in body
    assert "Cambiaste tu pedido" not in body


def test_a_reopened_cart_keeps_stored_prices_without_a_live_catalog() -> None:
    result = _reopened("resumen", Inbound.text("sin cebolla"), (SHAWARMA, CHEAPER), live=False)
    assert result.state.context[CTX_ORDER] == PROD_ORDER


@pytest.mark.parametrize("number", ["1", "2", "3"])
@pytest.mark.parametrize("confirmed", [True, False])
@pytest.mark.parametrize(
    ("definition", "node"), [(_summary_after_pick(), "resumen"), (BIANKI_DEMO_MENU, "agregado")]
)
def test_a_number_for_a_withdrawn_product_shows_the_summary(
    definition: MenuDefinition, node: str, confirmed: bool, number: str
) -> None:
    ctx = {"last_added": "p-combo", **({CTX_ORDER_CONFIRMED: True} if confirmed else {})}
    result = step(definition, _at(node, PROD_ORDER, **ctx), Inbound.text(number),
                  catalog=(SHAWARMA,), live_catalog=True)  # fmt: skip
    assert "Quitamos de tu pedido «Combo Pollo»" in _body(result.actions)
    assert result.state.context[CTX_ORDER] == PROD_ORDER[:1]
    assert CTX_ORDER_CONFIRMED not in result.state.context


def test_a_typed_one_after_a_pick_is_not_the_confirmar_button() -> None:
    state = _at("resumen", PROD_ORDER, last_added="p-shawarma")
    result = step(_summary_after_pick(), state, Inbound.text("1"),
                  catalog=(SHAWARMA, CHEAPER), live_catalog=True)  # fmt: skip
    assert "2 x Combo Pollo — $50.000\u00a0COP" in _body(result.actions)
    assert CTX_ORDER_CONFIRMED not in result.state.context


def test_a_note_on_a_cart_that_emptied_is_not_kept() -> None:
    result = _reopened("resumen", Inbound.text("sin cebolla"), ())
    assert "Anoté" not in _body(result.actions)
    assert CTX_ORDER_NOTE not in result.state.context


def test_plural_notices() -> None:
    state = _at("agregado", PROD_ORDER)
    gone = step(BIANKI_DEMO_MENU, state, Inbound.button_reply("ver_pedido"), catalog=(),
                live_catalog=True)  # fmt: skip
    assert (
        "Quitamos de tu pedido «Shawarma de pollo» y «Combo Pollo» porque ya no están "
        "disponibles." in _body(gone.actions)
    )
    both = (
        CatalogItem("p-shawarma", "Shawarma de pollo", Decimal("8"), "USD"),
        CHEAPER,
    )
    repriced = step(BIANKI_DEMO_MENU, state, Inbound.button_reply("ver_pedido"), catalog=both,
                    live_catalog=True)  # fmt: skip
    body = _body(repriced.actions)
    assert "Los precios de «Shawarma de pollo» y «Combo Pollo» cambiaron." in body
    assert "Abajo van los precios de hoy." in body


def test_no_price_pointer_when_nothing_below_has_a_price() -> None:
    unpriced = CatalogItem("p-combo", "Combo Pollo")
    state = _at("agregado", PROD_ORDER[1:])
    result = step(BIANKI_DEMO_MENU, state, Inbound.button_reply("ver_pedido"),
                  catalog=(unpriced,), live_catalog=True)  # fmt: skip
    body = _body(result.actions)
    assert "El precio de «Combo Pollo» cambió." in body and "Abajo" not in body


def test_the_first_message_after_expiry_says_so_once() -> None:
    old = (NOW - CART_IDLE_TTL - timedelta(minutes=1)).isoformat()
    state = expire_stale_order(_at("agregado", PROD_ORDER, **{CTX_ORDER_TOUCHED_AT: old}), now=NOW)
    result = step(BIANKI_DEMO_MENU, state, Inbound.text("hola"), catalog=CATALOG)
    first = result.actions[0]
    assert isinstance(first, SendText) and first.body == ORDER_EXPIRED_NOTICE
    assert CTX_ORDER_EXPIRED not in result.state.context
    again = step(BIANKI_DEMO_MENU, result.state, Inbound.text("hola"), catalog=CATALOG)
    assert ORDER_EXPIRED_NOTICE not in _body(again.actions)


# --- 4. a product's price as the customer reads it --------------------------------------


def test_product_prices_say_which_currency() -> None:
    assert product_price_label(Decimal("22000"), "COP") == "$22.000\u00a0COP"
    assert product_price_label(Decimal("7"), "usd") == "$7\u00a0USD"
    assert product_price_label(Decimal("1.5"), "USD") == "$1,50\u00a0USD"
    assert product_price_label(Decimal("5"), None) == "5"
    assert product_price_label(None, "COP") == ""
