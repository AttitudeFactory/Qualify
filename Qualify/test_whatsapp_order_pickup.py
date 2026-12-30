"""m-25192038: the owner's order card says «Retira en el local» near the top when the
customer picks the order up, and shows the customer's note on a menu order."""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest
from qualify_api.whatsapp.menus import engine
from qualify_api.whatsapp.orders import read_order

from .whatsapp_chats_vm import (
    DELIVERY_FIELD,
    DELIVERY_PICKUP,
    PICKUP_LABEL,
    build_order_card,
)

NOW = datetime(2026, 12, 1, 18, 0, tzinfo=UTC)
ZONE = ZoneInfo("America/Caracas")


def _record(collected: dict[str, str], note: str | None = None) -> dict[str, object]:
    record: dict[str, object] = {
        "items": [
            {"product_id": "p1", "name": "Shawarma", "qty": 1, "unit_price": "7",
             "currency": "USD"},
        ],
        "total": "7",
        "currency": "USD",
        "confirmed_at": NOW.isoformat(),
        "collected": collected,
    }  # fmt: skip
    if note:
        record["note"] = note
    return {"_order": record}


def test_the_vm_constants_are_the_engines() -> None:
    assert (DELIVERY_FIELD, DELIVERY_PICKUP) == (engine.DELIVERY_FIELD, engine.DELIVERY_PICKUP)


def test_a_pickup_order_says_so_at_the_top_and_not_twice() -> None:
    card = build_order_card(read_order(_record({"entrega": DELIVERY_PICKUP})), now=NOW, zone=ZONE)
    assert card.pickup_label == PICKUP_LABEL == "Retira en el local"
    assert all(f.value != DELIVERY_PICKUP for f in card.collected)


def test_a_delivery_order_has_no_pickup_label() -> None:
    card = build_order_card(
        read_order(_record({"direccion": "Calle 5", "entrega": "A domicilio"})), now=NOW, zone=ZONE
    )
    assert card.pickup_label == ""
    assert any(f.value == "Calle 5" for f in card.collected)


def test_a_menu_order_shows_the_customers_note() -> None:
    card = build_order_card(read_order(_record({}, note="Sin cebolla")), now=NOW, zone=ZONE)
    assert card.note == "Sin cebolla"


def test_a_flow_order_card_has_no_zero_total_and_says_pickup() -> None:
    record = {
        "items": [{"product_id": "Arepa", "name": "Arepa", "qty": 2, "linked": False}],
        "total": "0",
        "confirmed_at": NOW.isoformat(),
        "collected": {"entrega": "Pasa a buscarlo"},
        "note": "sin queso",
        "source": "flow",
    }
    card = build_order_card(read_order({"_order": record}), now=NOW, zone=ZONE)
    assert [line.label for line in card.lines] == ["2 × Arepa"]
    assert card.total_label == ""
    assert card.pickup_label == PICKUP_LABEL and card.note == "sin queso"


def test_an_unpriced_flow_order_has_no_total_in_its_summary_and_a_plain_ready_hint() -> None:
    from .whatsapp_chats_vm import READY_HINT_PRICED, READY_HINT_UNPRICED, order_summary_label

    flow = read_order(
        {
            "_order": {
                "items": [{"product_id": "Arepa", "name": "Arepa", "qty": 1, "linked": False}],
                "total": "0",
                "confirmed_at": NOW.isoformat(),
            }
        }
    )
    assert flow is not None
    assert order_summary_label(flow) == "1 producto"
    assert build_order_card(flow, now=NOW, zone=ZONE).ready_hint == READY_HINT_UNPRICED
    priced = read_order(_record({}))
    assert priced is not None
    assert order_summary_label(priced) == "1 producto · $7\u00a0USD"
    assert build_order_card(priced, now=NOW, zone=ZONE).ready_hint == READY_HINT_PRICED


def test_a_flow_field_shows_the_owners_label() -> None:
    record = {
        "items": [{"product_id": "Arepa", "name": "Arepa", "qty": 2, "linked": False}],
        "collected": {
            "extra_1": {"key": "extra_1", "label": "Sabor de la salsa", "value": "Ajo"},
            "direccion": {"key": "direccion", "label": "¿Dónde?", "value": "Calle 5"},
        },
    }
    card = build_order_card(read_order({"_order": record}), now=NOW, zone=ZONE)
    assert [(f.label, f.value) for f in card.collected] == [
        ("¿Dónde?", "Calle 5"),  # the address still goes first
        ("Sabor de la salsa", "Ajo"),
    ]


@pytest.mark.parametrize("value", [DELIVERY_PICKUP, "A domicilio"])
def test_a_delivery_with_the_owners_label(value: str) -> None:
    entrega = {"key": "entrega", "label": "¿Cómo te llega?", "value": value}
    card = build_order_card(read_order(_record({"entrega": entrega})), now=NOW, zone=ZONE)
    rows = [(f.label, f.value) for f in card.collected]
    if value == DELIVERY_PICKUP:  # said once, at the top
        assert (card.pickup_label, rows) == (PICKUP_LABEL, [])
    else:
        assert (card.pickup_label, rows) == ("", [("¿Cómo te llega?", value)])
