"""m-25362555: a completed WhatsApp Flow («Hacer pedido») reaches the chat as a structured
order — offline, against the in-memory repository, with the fixture built from Meta's
documented `nfm_reply` envelope whose `response_json` is the real m-25362552 capture
(`whatsapp_nfm_reply_doc.json`).

Pins: the order is recorded only for a token this installation signed for THIS tenant and
THIS thread; the message always lands, as readable text; a duplicate delivery changes
nothing; no menu step and no outbox row, ever.
"""

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest

from qualify_api.webhooks.repository import ClaimedEvent
from qualify_api.whatsapp.flow_token import SECRET_ENV, sign_flow_token
from qualify_api.whatsapp.handler import (
    CTX_HANDOFF,
    FLOW_HANDOFF_REASON,
    PublishedMenu,
    whatsapp_messages_handler,
)
from qualify_api.whatsapp.menus.examples import BIANKI_DEMO_MENU
from qualify_api.whatsapp.orders import (
    CTX_ORDER_RECORD,
    FLOW_ENGINE_VERSION,
    SOURCE_FLOW,
    read_order,
)
from qualify_api.whatsapp.repository import MemoryWhatsAppInboxRepository, StoredThreadState
from qualify_api.whatsapp.resolve import PhoneResolution, PhoneResolutionOutcome

FIXTURE = (
    Path(__file__).resolve().parents[2]
    / "shared"
    / "tests"
    / "fixtures"
    / "whatsapp_nfm_reply_doc.json"
)
NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
TENANT = UUID("a0000000-0000-4000-8000-000025362555")
OTHER_TENANT = UUID("a1000000-0000-4000-8000-000025362555")
CONN = UUID("b0000000-0000-4000-8000-000025362555")
PHONE_ROW = UUID("c0000000-0000-4000-8000-000025362555")
FLOW = UUID("d0000000-0000-4000-8000-000025362555")
WAMID = "wamid.HBgLMTY1MDM4Nzk0MzkVAgASGBQzQUFERjg0NDEzNDdFODU3MUMxMBB="
WA_ID = "16505551234"
PLACEHOLDER = "FLOW_TOKEN_PLACEHOLDER"

RESOLVED = PhoneResolution(
    outcome=PhoneResolutionOutcome.RESOLVED,
    tenant_id=TENANT,
    connection_id=CONN,
    phone_row_id=PHONE_ROW,
)


@pytest.fixture(autouse=True)
def _secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SECRET_ENV, "x" * 48)


class World:
    def __init__(self) -> None:
        self.repo = MemoryWhatsAppInboxRepository()
        self.menu_calls = 0

        def menu_loader(phone_row_id: UUID) -> PublishedMenu:
            self.menu_calls += 1
            return PublishedMenu(BIANKI_DEMO_MENU, version_id=None)

        self.handle = whatsapp_messages_handler(
            resolve=lambda pn: RESOLVED,
            repo=self.repo,
            menu_loader=menu_loader,
            clock=lambda: NOW,
        )

    def thread_id(self) -> UUID:
        """The thread of the fixture's customer, created by the first delivery."""
        return self.repo.threads[(CONN, "whatsapp", WA_ID)]["id"]

    def state(self) -> StoredThreadState:
        state = self.repo.get_thread_state(self.thread_id())
        assert state is not None
        return state

    def order_record(self) -> Any:
        return self.state().context.get(CTX_ORDER_RECORD)

    async def deliver(self, value: dict[str, Any]) -> str:
        outcome = await self.handle(
            ClaimedEvent(
                id=uuid4(),
                delivery_id=uuid4(),
                object="whatsapp_business_account",
                entry_id="102290129340398",
                field="messages",
                value=value,
                attempts=1,
            )
        )
        return outcome.status


def _value(*, response: dict[str, Any] | str | None = None, token: str | None = None) -> dict:
    """The fixture's `value`, its `response_json` rebuilt: the placeholder token becomes
    `token`, or a real one for THIS chat (the thread id the first delivery will create is
    unknown, so a test that needs it passes `token`)."""
    body = json.loads(FIXTURE.read_text(encoding="utf-8"))
    value = copy.deepcopy(body["entry"][0]["changes"][0]["value"])
    reply = value["messages"][0]["interactive"]["nfm_reply"]
    if isinstance(response, str):
        reply["response_json"] = response
    else:
        form = json.loads(reply["response_json"])
        form["flow_token"] = token or PLACEHOLDER
        form.update(response or {})
        reply["response_json"] = json.dumps(form)
    return value


async def _world_with_thread() -> tuple[World, UUID]:
    """A world where the customer already has a thread (a plain text first), so a token
    for it can be signed before the Flow reply arrives."""
    world = World()
    value = _value()
    value["messages"][0] = {
        "from": WA_ID,
        "id": "wamid.first",
        "timestamp": "1750096300",
        "type": "text",
        "text": {"body": "hola"},
    }
    assert await world.deliver(value) == "processed"
    world.repo.outbox.clear()
    return world, world.thread_id()


def _token(thread_id: UUID, *, tenant_id: UUID = TENANT) -> str:
    return sign_flow_token(tenant_id=tenant_id, flow_id=FLOW, thread_id=thread_id)


async def test_the_doc_example_becomes_the_order_and_goes_to_a_person() -> None:
    world, thread_id = await _world_with_thread()

    assert await world.deliver(_value(token=_token(thread_id))) == "processed"

    message = world.repo.messages[(CONN, WAMID)]
    assert message["text"] == "Pedido: 6 × Arepa · Paso a recogerlo · Notas: Queso 6"
    assert "flow_token" not in message["text"]
    assert message["media_type"] == "interactive"
    state = world.state()
    order = read_order(state.context)
    assert order is not None
    (line,) = order.lines
    assert (line.name, line.qty, line.unit_price) == ("Arepa", 6, None)
    assert order.total == Decimal("0")
    assert order.collected == {"entrega": "Pasa a buscarlo"}
    assert order.note == "Queso 6"
    assert order.source_message_id == WAMID
    assert world.order_record()["source"] == SOURCE_FLOW
    assert world.order_record()["flow_id"] == str(FLOW)
    assert world.order_record()["engine_version"] == FLOW_ENGINE_VERSION
    handoff = state.context[CTX_HANDOFF]
    assert handoff["reason"] == FLOW_HANDOFF_REASON
    assert handoff["summary"]["order_recorded"] is True
    assert state.paused_at is not None
    assert world.repo.outbox == []  # nothing is sent to the customer
    assert world.menu_calls == 1  # only for the first text, never for the Flow reply


async def test_pickup_and_a_missing_note_and_a_numeric_quantity() -> None:
    world, thread_id = await _world_with_thread()
    value = _value(
        token=_token(thread_id), response={"entrega": "retiro", "notas": "", "cantidad": 3}
    )

    await world.deliver(value)

    assert world.repo.messages[(CONN, WAMID)]["text"] == "Pedido: 3 × Arepa · Paso a recogerlo"
    order = read_order(world.state().context)
    assert order is not None and order.note is None
    assert order.collected == {"entrega": "Pasa a buscarlo"}
    assert order.lines[0].qty == 3


async def test_home_delivery_keeps_its_labels() -> None:
    world, thread_id = await _world_with_thread()
    value = _value(
        token=_token(thread_id),
        response={"entrega": "envio", "notas": "sin queso", "cantidad": "2"},
    )

    await world.deliver(value)

    assert world.repo.messages[(CONN, WAMID)]["text"] == (
        "Pedido: 2 × Arepa · Envío a domicilio · Notas: sin queso"
    )
    order = read_order(world.state().context)
    assert order is not None and order.collected == {"entrega": "A domicilio"}


async def test_the_same_wamid_twice_is_one_order() -> None:
    world, thread_id = await _world_with_thread()
    value = _value(token=_token(thread_id))

    await world.deliver(value)
    first = copy.deepcopy(world.state().context)
    await world.deliver(copy.deepcopy(value))

    assert world.state().context == first
    assert "_orders_previous" not in world.state().context
    assert len([k for k in world.repo.messages if k[1] == WAMID]) == 1


async def test_a_token_of_another_tenant_stores_the_message_and_no_order() -> None:
    world, thread_id = await _world_with_thread()

    status = await world.deliver(_value(token=_token(thread_id, tenant_id=OTHER_TENANT)))

    assert status == "processed"
    assert world.repo.messages[(CONN, WAMID)]["text"].startswith("Pedido: 6 × Arepa")
    assert world.order_record() is None
    assert world.state().paused_at is None
    assert world.repo.outbox == [] and world.menu_calls == 1


async def test_a_token_of_another_thread_makes_no_order() -> None:
    world, _ = await _world_with_thread()

    await world.deliver(_value(token=_token(uuid4())))

    assert world.order_record() is None


@pytest.mark.parametrize(
    "response",
    [
        "{not json",
        "[1, 2]",
        '"just a string"',
        json.dumps({"producto": "Arepa", "cantidad": "2"}),  # no token at all
        json.dumps({"flow_token": 7, "producto": "Arepa", "cantidad": "2"}),
    ],
)
async def test_malformed_responses_keep_the_message_and_make_no_order(response: str) -> None:
    world, _ = await _world_with_thread()

    assert await world.deliver(_value(response=response)) == "processed"

    assert (CONN, WAMID) in world.repo.messages
    assert world.order_record() is None
    assert world.repo.outbox == [] and world.menu_calls == 1


async def test_a_tampered_token_makes_no_order() -> None:
    world, thread_id = await _world_with_thread()
    token = _token(thread_id)
    tampered = token[:-2] + ("AA" if not token.endswith("AA") else "BB")

    await world.deliver(_value(token=tampered))
    await world.deliver(_value(token=PLACEHOLDER))

    assert world.order_record() is None


@pytest.mark.parametrize(
    "bad", [{"producto": ""}, {"cantidad": "0"}, {"cantidad": "dos"}, {"cantidad": 1.5}]
)
async def test_a_form_without_a_product_or_quantity_makes_no_order(bad: dict) -> None:
    world, thread_id = await _world_with_thread()

    await world.deliver(_value(token=_token(thread_id), response=bad))

    assert world.order_record() is None
    assert world.repo.messages[(CONN, WAMID)]["text"] is None


async def test_a_second_flow_order_archives_the_first() -> None:
    world, thread_id = await _world_with_thread()
    await world.deliver(_value(token=_token(thread_id)))
    again = _value(token=_token(thread_id), response={"producto": "Empanada"})
    again["messages"][0]["id"] = "wamid.second"

    await world.deliver(again)

    order = read_order(world.state().context)
    assert order is not None and order.lines[0].name == "Empanada"
    assert world.state().context["_orders_previous"][0]["order"]["source_message_id"] == WAMID


def test_order_ready_text_has_no_total_for_an_unpriced_flow_order() -> None:
    from qualify_api.whatsapp.orders import OrderLine, OrderSummary, order_ready_text

    flow = OrderSummary(lines=(OrderLine("Arepa", "Arepa", 2, linked=False),), total=Decimal("0"))
    assert not flow.has_prices
    assert order_ready_text(flow) == (
        "¡Tu pedido está listo!\n\n2 x Arepa\n\nGracias por tu pedido."
    )
    priced = OrderSummary(
        lines=(OrderLine("p", "Arepa", 2, Decimal("5"), "USD"),),
        total=Decimal("10"),
        currency="USD",
    )
    assert priced.has_prices
    assert order_ready_text(priced) == (
        "¡Tu pedido está listo!\n\n2 x Arepa — USD 10\n\nTotal: USD 10\nGracias por tu pedido."
    )
