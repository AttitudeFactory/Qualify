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

from qualify_api.webhooks import processor
from qualify_api.webhooks.repository import MAX_ATTEMPTS, ClaimedEvent
from qualify_api.whatsapp.flow_builder import parse_spec
from qualify_api.whatsapp.flow_token import SECRET_ENV, sign_flow_token
from qualify_api.whatsapp.flow_trial import TEST_RECEIVED
from qualify_api.whatsapp.flows import load_flow_spec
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
    MAX_RAW_TEXT_CHARS,
    PARTIAL_TOTAL_LABEL,
    SOURCE_FLOW,
    CartProduct,
    flow_order_from_response,
    flow_raw_text,
    order_ready_text,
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
    def __init__(self, specs: dict[UUID, Any] | None = None) -> None:
        #: flow_id → stored (spec, spec_hash) of TENANT; a missing one reads as NULL.
        self.specs = specs or {}
        self.spec_reads: list[tuple[UUID, UUID]] = []
        self.repo = MemoryWhatsAppInboxRepository()
        self.menu_calls = 0
        #: The receiving brand's Galería, by id; the ids asked for.
        self.products: dict[str, CartProduct] = {}
        self.product_reads: list[Any] = []

        def product_loader(phone_row_id: UUID, ids: Any) -> dict[str, CartProduct]:
            assert phone_row_id == PHONE_ROW
            self.product_reads.append(tuple(ids))
            return {str(i): self.products[str(i)] for i in ids if str(i) in self.products}

        def menu_loader(phone_row_id: UUID) -> PublishedMenu:
            self.menu_calls += 1
            return PublishedMenu(BIANKI_DEMO_MENU, version_id=None)

        def spec_loader(tenant_id: UUID, flow_id: UUID) -> Any:
            self.spec_reads.append((tenant_id, flow_id))
            return self.specs.get(flow_id) if tenant_id == TENANT else None

        self.handle = whatsapp_messages_handler(
            resolve=lambda pn: RESOLVED,
            repo=self.repo,
            menu_loader=menu_loader,
            flow_spec_loader=spec_loader,
            cart_product_loader=product_loader,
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


async def _world_with_thread(
    specs: dict[UUID, Any] | None = None,
) -> tuple[World, UUID]:
    """A world where the customer already has a thread (a plain text first), so a token
    for it can be signed before the Flow reply arrives."""
    world = World(specs)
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


def _token(thread_id: UUID, *, tenant_id: UUID = TENANT, flow_id: UUID = FLOW) -> str:
    return sign_flow_token(tenant_id=tenant_id, flow_id=flow_id, thread_id=thread_id)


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


@pytest.mark.parametrize(
    "extra, shown",
    [({"direccion": "Calle 5"}, " · Dirección de envío: Calle 5"), ({}, "")],
)
async def test_a_bad_token_still_shows_the_address(extra: dict[str, str], shown: str) -> None:
    world, _ = await _world_with_thread()
    response = {"producto": "Arepa", "cantidad": "2", "entrega": "envio", "notas": ""} | extra

    await world.deliver(_value(token=PLACEHOLDER, response=response))

    text = world.repo.messages[(CONN, WAMID)]["text"]
    assert text == "Pedido: 2 × Arepa · Envío a domicilio" + shown
    assert world.order_record() is None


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
    text = world.repo.messages[(CONN, WAMID)]["text"]
    assert text.startswith("Respuesta del formulario: ") and "flow_token" not in text
    state = world.state()
    assert state.paused_at is not None
    assert state.context[CTX_HANDOFF]["reason"] == FLOW_HANDOFF_REASON
    assert state.context[CTX_HANDOFF]["summary"]["order_recorded"] is False
    assert world.repo.outbox == []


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
        "¡Tu pedido está listo!\n\n2 x Arepa — $10\u00a0USD\n\n"
        "Total: $10\u00a0USD\nGracias por tu pedido."
    )


# --- the spec of the answered Flow (m-25379646) ----------------------------------------


def _spec(*extra: dict[str, Any]) -> dict[str, Any]:
    fields = [
        {"key": "producto", "kind": "product", "label": "Producto", "required": True},
        {"key": "cantidad", "kind": "quantity", "label": "Cantidad", "required": True},
        *extra,
    ]
    return {
        "spec_version": 1,
        "screens": [{"id": "PASO_A", "title": "Hacer pedido", "fields": fields}],
    }


SALSA = {
    "key": "extra_1",
    "kind": "choice",
    "label": "Sabor de la salsa",
    "required": True,
    "options": ["Ajo", "Picante"],
}
ALL_KINDS = _spec(
    {"key": "direccion", "kind": "address", "label": "¿Dónde?", "required": True},
    {"key": "fecha", "kind": "datetime", "label": "Para cuándo", "required": True},
    {"key": "nombre", "kind": "name", "label": "A nombre de", "required": True},
    {"key": "telefono", "kind": "phone", "label": "Celular", "required": False},
    {"key": "extra_2", "kind": "checkbox", "label": "Con cubiertos", "required": False},
)


async def test_an_owner_field_reaches_the_order_with_its_label_and_provenance() -> None:
    world, thread_id = await _world_with_thread({FLOW: (_spec(SALSA), "h" * 64)})
    value = _value(token=_token(thread_id), response={"extra_1": "Ajo", "sobra": "x"})

    await world.deliver(value)

    assert world.repo.messages[(CONN, WAMID)]["text"] == (
        "Pedido: 6 × Arepa · Sabor de la salsa: Ajo"
    )
    record = world.order_record()
    assert record["collected"] == {
        "extra_1": {"key": "extra_1", "label": "Sabor de la salsa", "value": "Ajo"}
    }
    assert (record["spec_version"], record["spec_hash"]) == (1, "h" * 64)
    assert world.spec_reads == [(TENANT, FLOW)]


async def test_an_old_flow_is_read_with_its_own_spec() -> None:
    newer = uuid4()
    color = {**SALSA, "label": "Color", "options": ["Rojo"]}
    specs = {FLOW: (_spec(SALSA), "old"), newer: (_spec(color), "new")}
    world, thread_id = await _world_with_thread(specs)

    await world.deliver(_value(token=_token(thread_id), response={"extra_1": "Picante"}))

    assert world.order_record()["spec_hash"] == "old"
    assert world.order_record()["collected"]["extra_1"]["label"] == "Sabor de la salsa"


async def test_the_new_kinds_are_readable() -> None:
    world, thread_id = await _world_with_thread({FLOW: (ALL_KINDS, None)})
    response = {
        "direccion": "Calle 5",
        "fecha": "2026-12-24",
        "nombre": "Ana",
        "telefono": "3001234567",
        "extra_2": True,
    }

    await world.deliver(_value(token=_token(thread_id), response=response))

    assert world.repo.messages[(CONN, WAMID)]["text"] == (
        "Pedido: 6 × Arepa · ¿Dónde? Calle 5 · Para cuándo: 24/12/2026 · A nombre de: Ana"
        " · Celular: 3001234567 · Con cubiertos: Sí"
    )
    assert len(world.order_record()["spec_hash"]) == 64  # computed when none is stored


@pytest.mark.parametrize(
    "spec, response",
    [
        (_spec(SALSA), {}),  # a required field is missing
        (_spec(SALSA), {"extra_1": "Mostaza"}),  # not one of the options
        (_spec(SALSA), {"extra_1": ["Ajo"]}),  # wrong type
        (ALL_KINDS, {"direccion": "x", "fecha": "mañana", "nombre": "Ana"}),
        ({"spec_version": 99}, {}),  # a stored spec nobody can read
    ],
)
async def test_a_response_that_breaks_its_spec_goes_to_a_person(
    spec: dict[str, Any], response: dict[str, Any]
) -> None:
    world, thread_id = await _world_with_thread({FLOW: (spec, "h")})

    assert await world.deliver(_value(token=_token(thread_id), response=response)) == "processed"

    assert "Arepa" in world.repo.messages[(CONN, WAMID)]["text"]
    assert world.order_record() is None
    assert world.state().paused_at is not None


async def test_a_foreign_token_never_reads_a_spec() -> None:
    world, thread_id = await _world_with_thread({FLOW: (_spec(SALSA), "h")})

    await world.deliver(_value(token=_token(thread_id, tenant_id=OTHER_TENANT)))

    assert world.spec_reads == []
    assert world.order_record() is None


async def test_hostile_text_is_cleaned_and_bounded() -> None:
    world, thread_id = await _world_with_thread()
    value = _value(
        token=_token(thread_id),
        response={"producto": "a\x00\ud800" + "b" * 500, "cantidad": "1"},
    )

    await world.deliver(value)

    name = world.order_record()["items"][0]["name"]
    assert name == "a" + "b" * 199


def test_blank_optional_answers_are_empty_not_invalid() -> None:
    spec = parse_spec(_spec({**SALSA, "required": False}))
    order = flow_order_from_response({"producto": "Arepa", "cantidad": "1", "extra_1": "  "}, spec)
    assert order is not None and order.fields == ()


@pytest.mark.parametrize("qty", ["1e99999", "NaN", "Infinity", "-Infinity", float("inf")])
def test_a_monstrous_quantity_is_rejected_without_converting_it(qty: Any) -> None:
    assert flow_order_from_response({"producto": "Arepa", "cantidad": qty}) is None


def test_raw_text_reads_like_a_person_wrote_it() -> None:
    data = {
        "extra_9": True,
        "fecha": "2026-12-25",
        "entrega": "retiro",
        "producto": "Arepa",
        "flow_token": "secret",
    }
    assert flow_raw_text(data) == (
        "Respuesta del formulario: Producto: Arepa · Entrega: Paso a recogerlo"
        " · Fecha: 25/12/2026 · Otro dato: Sí"
    )
    asks = parse_spec(
        _spec({"key": "extra_1", "kind": "text", "label": "¿A qué mesa?", "required": False})
    )
    assert flow_raw_text({"extra_1": "4"}, asks) == "Respuesta del formulario: ¿A qué mesa? 4"


def test_raw_text_keeps_product_and_address_and_marks_the_cut() -> None:
    data = {f"extra_{n}": "n" * 3000 for n in range(6)}
    data |= {"direccion": "Calle 5", "producto": "Arepa", "cantidad": "2"}

    text = flow_raw_text(data)

    assert text is not None and len(text) == MAX_RAW_TEXT_CHARS and text.endswith("…")
    assert "Producto: Arepa · Cantidad: 2 · Dirección: Calle 5" in text


async def test_a_stored_spec_stays_readable_past_todays_limits() -> None:
    long = {**SALSA, "label": "Sabor " * 20, "options": [f"o{n}" for n in range(40)]}
    world, thread_id = await _world_with_thread({FLOW: (_spec(long), "h")})

    await world.deliver(_value(token=_token(thread_id), response={"extra_1": "o39"}))

    assert world.order_record()["collected"]["extra_1"]["value"] == "o39"


async def test_a_spec_that_never_loads_keeps_every_answer_and_goes_to_a_person() -> None:
    world, thread_id = await _world_with_thread()

    def broken(tenant_id: UUID, flow_id: UUID) -> Any:
        raise RuntimeError("db down")

    handle = whatsapp_messages_handler(
        resolve=lambda pn: RESOLVED, repo=world.repo, flow_spec_loader=broken, clock=lambda: NOW
    )
    value = _value(token=_token(thread_id), response={"direccion": "Calle 5", "nombre": "Ana"})
    event = ClaimedEvent(
        id=uuid4(),
        delivery_id=uuid4(),
        object="whatsapp_business_account",
        entry_id="102290129340398",
        field="messages",
        value=value,
        attempts=MAX_ATTEMPTS,
    )

    await handle(event)

    text = world.repo.messages[(CONN, WAMID)]["text"]
    assert "Dirección: Calle 5" in text and "Nombre: Ana" in text and "flow_token" not in text
    assert world.state().paused_at is not None
    assert world.order_record() is None


def test_production_reads_the_spec_of_the_answered_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    wired: dict[str, Any] = {}

    def spy(**kwargs: Any) -> Any:
        wired.update(kwargs)
        return whatsapp_messages_handler(**kwargs)

    monkeypatch.setattr("qualify_api.whatsapp.handler.whatsapp_messages_handler", spy)

    processor.production_processor(worker_id="test")

    assert wired["flow_spec_loader"] is load_flow_spec


# --- the live form: a linked order (m-25379654) ----------------------------------------

AREPA = "e0000000-0000-4000-8000-000025379654"
LIVE = {"cantidad": "2", "product_id": AREPA, "unit_price": "6000.00", "currency": "COP"}


async def _live_order(response: dict[str, Any], *, price: str | None = "6000") -> Any:
    world, thread_id = await _world_with_thread()
    amount = None if price is None else Decimal(price)
    world.products[AREPA] = CartProduct(AREPA, "Arepa rellena", amount, "COP")
    await world.deliver(_value(token=_token(thread_id), response=LIVE | response))
    assert world.repo.outbox == []
    order = read_order(world.state().context)
    assert order is not None
    return order


async def test_a_live_order_carries_product_price_and_total() -> None:
    order = await _live_order({})
    (line,) = order.lines
    assert (line.product_id, line.name, line.qty) == (AREPA, "Arepa rellena", 2)
    assert (line.unit_price, line.currency) == (Decimal("6000.00"), "COP")
    assert line.linked and not line.price_mismatch
    assert (order.total, order.currency) == (Decimal("12000.00"), "COP")
    assert order.confirmable and order.owner_confirmed_at is None


@pytest.mark.parametrize(
    ("response", "price", "seen"),
    [
        ({}, "7000", Decimal("6000.00")),  # changed after the customer opened the form
        ({"unit_price": "1"}, "6000", Decimal("1.00")),  # tampered
        ({"currency": "USD"}, "6000", Decimal("6000.00")),
        ({}, None, Decimal("6000.00")),  # the price was removed
        ({"unit_price": "-5"}, "6000", None),
        ({"unit_price": "1E-9"}, "6000", None),
        ({"unit_price": "NaN"}, "6000", None),
        ({"unit_price": {"a": 1}}, "6000", None),
        ({"unit_price": None}, "6000", None),  # it had no price then
    ],
)
async def test_a_price_that_is_not_the_catalogues_is_flagged(
    response: dict, price: str | None, seen: Decimal | None
) -> None:
    (line,) = (await _live_order(response, price=price)).lines
    assert line.linked and line.price_mismatch and line.unit_price == seen
    assert line.gallery_unit_price == (None if price is None else Decimal(price))


async def test_a_product_without_a_price_is_not_a_mismatch() -> None:
    order = await _live_order({"unit_price": None, "currency": None}, price=None)
    assert order.confirmable and not order.lines[0].price_mismatch and not order.has_prices


@pytest.mark.parametrize("product_id", [str(UUID(int=14)), "1; DROP TABLE", "", 7, None, ["x"]])
async def test_an_unknown_product_leaves_a_readable_unlinked_order(product_id: Any) -> None:
    order = await _live_order({"product_id": product_id})
    (line,) = order.lines
    assert (line.name, line.qty, line.linked, line.unit_price) == ("Arepa", 2, False, None)
    assert order.total == Decimal("0") and not order.confirmable


async def test_a_fixed_form_order_reads_no_product_and_is_not_confirmable() -> None:
    world, thread_id = await _world_with_thread()
    await world.deliver(_value(token=_token(thread_id)))
    order = read_order(world.state().context)
    assert order is not None and not order.confirmable
    assert world.product_reads == []


async def test_a_form_answer_without_a_number_goes_through() -> None:
    """m-25418365."""
    user_id = "CO.13491208655302741918"
    value = _value()
    del value["messages"][0]["from"]
    value["messages"][0]["from_user_id"] = user_id
    value["contacts"] = []
    repo = MemoryWhatsAppInboxRepository()

    outcome = await whatsapp_messages_handler(
        resolve=lambda _: RESOLVED, repo=repo, clock=lambda: NOW
    )(
        ClaimedEvent(
            id=uuid4(),
            delivery_id=uuid4(),
            object="whatsapp_business_account",
            entry_id="1",
            field="messages",
            value=value,
            attempts=1,
        )
    )

    assert outcome.status == "processed"
    assert [k[2] for k in repo.threads] == [user_id]
    assert len(repo.messages) == 1


async def test_a_form_of_another_chat_without_a_number_goes_to_a_person() -> None:
    """m-25418365."""
    world, _ = await _world_with_thread()
    value = _value(token=_token(uuid4()))
    del value["messages"][0]["from"]
    value["messages"][0]["from_user_id"] = "CO.13491208655302741918"

    await world.deliver(value)

    thread = world.repo.threads[(CONN, "whatsapp", "CO.13491208655302741918")]
    state = world.repo.get_thread_state(thread["id"])
    assert state is not None and state.paused_at is not None
    assert CTX_HANDOFF in state.context


async def test_a_form_sent_to_the_id_chat_and_answered_in_the_phone_chat_goes_to_a_person() -> None:
    """m-25418365: the customer has two chats; the answer resolves to the phone one."""
    world, thread_id = await _world_with_thread()
    value = _value(token=_token(uuid4()))
    value["messages"][0]["from_user_id"] = "CO.13491208655302741918"

    await world.deliver(value)

    state = world.repo.get_thread_state(thread_id)
    assert state is not None and state.paused_at is not None
    assert CTX_HANDOFF in state.context


async def test_a_live_form_tried_by_the_owner_is_never_an_order() -> None:
    world, thread_id = await _world_with_thread()
    token = sign_flow_token(tenant_id=TENANT, flow_id=FLOW, thread_id=thread_id, test=True)
    value = _value(
        token=token,
        response={"product_id": str(uuid4()), "unit_price": "6000", "currency": "COP"},
    )

    assert await world.deliver(value) == "processed"

    assert world.order_record() is None and world.state().paused_at is None
    (row,) = world.repo.outbox
    assert TEST_RECEIVED in str(row)


# --- several products (m-25379653, `wa-flow-live-0.2.0`) --------------------------------

JUGO = "e1000000-0000-4000-8000-000025379654"


def _several(**more: Any) -> dict[str, Any]:
    """What the live form sends for two products: no bare `producto`/`cantidad`."""
    lines = {
        "producto_1": "Arepa",
        "product_id_1": AREPA,
        "cantidad_1": "2",
        "unit_price_1": "6000.00",
        "currency_1": "COP",
        "producto_2": "Jugo",
        "product_id_2": JUGO,
        "cantidad_2": "1",
        "unit_price_2": "5000.00",
        "currency_2": "COP",
    }
    return lines | more


async def _deliver_several(
    response: dict[str, Any], *, sold: tuple[str, ...] = (AREPA, JUGO)
) -> tuple[World, dict[str, Any]]:
    """The fixture's bare product and quantity taken out, as the live form leaves them."""
    world, thread_id = await _world_with_thread()
    for product_id, name, price in ((AREPA, "Arepa", 6000), (JUGO, "Jugo", 5000)):
        if product_id in sold:
            world.products[product_id] = CartProduct(product_id, name, Decimal(price), "COP")
    value = _value(token=_token(thread_id), response=response)
    reply = value["messages"][0]["interactive"]["nfm_reply"]
    form = json.loads(reply["response_json"])
    del form["producto"], form["cantidad"]
    reply["response_json"] = json.dumps(form)
    assert await world.deliver(value) == "processed"
    return world, value


async def test_every_line_of_the_answer_is_in_the_order_and_a_replay_changes_nothing() -> None:
    world, value = await _deliver_several(_several())

    order = read_order(world.state().context)
    assert order is not None
    assert [(line.name, line.qty, line.linked) for line in order.lines] == [
        ("Arepa", 2, True),
        ("Jugo", 1, True),
    ]
    assert (order.total, order.currency) == (Decimal("17000.00"), "COP")
    assert order.confirmable and not order.partial_prices
    assert world.repo.messages[(CONN, WAMID)]["text"].startswith("Pedido: 2 × Arepa, 1 × Jugo · ")
    assert world.product_reads == [(UUID(AREPA), UUID(JUGO))]  # one query

    before = dict(world.state().context)
    assert await world.deliver(value) == "processed"
    assert world.state().context == before


async def test_a_line_gone_stays_by_name_and_its_total_is_never_called_the_total() -> None:
    world, _ = await _deliver_several(_several(), sold=(AREPA,))

    order = read_order(world.state().context)
    assert order is not None
    arepa, jugo = order.lines
    assert arepa.linked and (jugo.name, jugo.linked, jugo.unit_price) == ("Jugo", False, None)
    assert order.partial_prices and order.total == Decimal("12000.00")
    assert f"{PARTIAL_TOTAL_LABEL}: " in order_ready_text(order)


@pytest.mark.parametrize(
    "broken",
    [
        {"cantidad_2": "0"},
        {"cantidad_2": "dos"},
        {"producto_2": ""},
        {"producto_2": None},
        {"producto_4": "Otro", "cantidad_4": "1"},  # out of sequence
    ],
)
async def test_a_broken_line_leaves_the_whole_answer_for_a_person(broken: dict[str, Any]) -> None:
    world, _ = await _deliver_several(_several(**broken))

    assert world.order_record() is None
    text = world.repo.messages[(CONN, WAMID)]["text"]
    assert text.startswith("Respuesta del formulario: Producto 1: Arepa · Cantidad 1: 2")


@pytest.mark.parametrize(
    "mixed",
    [
        {"producto": "Arepa", "cantidad": "2", "producto_2": "Jugo", "cantidad_2": "1"},
        {"producto": "Arepa", "cantidad": "2", "product_id_3": JUGO, "unit_price_3": "1"},
        _several(product_id_3=JUGO, unit_price_3="1.00"),
    ],
)
def test_a_numbered_key_beside_bare_ones_or_without_its_line_is_no_order(
    mixed: dict[str, Any],
) -> None:
    assert flow_order_from_response(mixed) is None


def test_bare_prices_and_extra_questions_are_still_one_line() -> None:
    answer = {"producto": "Arepa", "cantidad": "2", "product_id": JUGO, "unit_price": "1"}
    order = flow_order_from_response(answer | {"extra_1": "x"})
    assert order is not None and (order.product, order.qty, order.more) == ("Arepa", 2, ())


async def test_a_test_reply_with_several_products_is_never_an_order() -> None:
    world, thread_id = await _world_with_thread()
    token = sign_flow_token(tenant_id=TENANT, flow_id=FLOW, thread_id=thread_id, test=True)

    assert await world.deliver(_value(token=token, response=_several())) == "processed"

    assert world.order_record() is None
    (row,) = world.repo.outbox
    assert TEST_RECEIVED in str(row)
