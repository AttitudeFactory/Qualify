"""m-25389303: after the order form the customer is asked how to pay and gets the chosen
method's card — offline, against the in-memory repository."""

from __future__ import annotations

import copy
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from packages.api.tests.test_whatsapp_flow_reply import (
    AREPA,
    LIVE,
    NOW,
    RESOLVED,
    WA_ID,
    WAMID,
    World,
    _token,
    _value,
)

from qualify_api.inbox.awaiting import (
    AutomationSend,
    MessageFact,
    ThreadSnapshot,
    awaits_reply,
)
from qualify_api.webhooks.repository import MAX_ATTEMPTS, ClaimedEvent
from qualify_api.whatsapp.attachments import ChatAttachmentService
from qualify_api.whatsapp.catalog import still_payable
from qualify_api.whatsapp.flow_token import SECRET_ENV
from qualify_api.whatsapp.handler import (
    CTX_HANDOFF,
    CTX_PAYMENT_PENDING,
    FLOW_HANDOFF_REASON,
    FLOW_ON_DELIVERY_CONFIRM_CLOSING,
    FLOW_PAYMENT_OTHER_MESSAGE,
    FLOW_PAYMENT_QUESTION,
    PublishedMenu,
    flow_payment_prefix,
    whatsapp_messages_handler,
)
from qualify_api.whatsapp.menus.engine import PAYMENT_ON_DELIVERY_CLOSING, PaymentOption
from qualify_api.whatsapp.menus.examples import BIANKI_DEMO_MENU
from qualify_api.whatsapp.orders import (
    SOURCE_CART,
    SOURCE_FLOW,
    CartProduct,
    OrderLine,
    OrderSummary,
)
from qualify_api.whatsapp.payment_status import payment_record, read_payment

QR = "t/x/whatsapp/payments/b/qr.png"
MOVIL = PaymentOption(
    id="m1", name="Pago móvil", currency="VES", instructions="Banco X", qr_media_key=QR
)
CASH = PaymentOption(id="m2", name="Efectivo", pay_on_delivery=True)
ZELLE = PaymentOption(id="m3", name="Zelle", currency="USD", instructions="z@x.co")
BREB = PaymentOption(id="m4", name="Bre-B", currency="COP", instructions="Llave")


@pytest.fixture(autouse=True)
def _secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SECRET_ENV, "x" * 48)


class Shop(World):
    def __init__(self, *methods: PaymentOption, payable: bool = True, menu: bool = True) -> None:
        super().__init__()
        self.methods = list(methods)
        self.payable = payable
        self.products[AREPA] = CartProduct(AREPA, "Arepa", Decimal("6000"), "COP")

        def product_loader(phone_row_id: UUID, ids: Any) -> dict[str, CartProduct]:
            return {str(i): self.products[str(i)] for i in ids if str(i) in self.products}

        self.handle = whatsapp_messages_handler(
            resolve=lambda pn: RESOLVED,
            repo=self.repo,
            menu_loader=lambda row: (
                PublishedMenu(BIANKI_DEMO_MENU, version_id=None) if menu else None
            ),
            cart_product_loader=product_loader,
            payment_loader=lambda row: tuple(self.methods),
            order_payable=lambda tenant, row, order: self.payable,
            clock=lambda: NOW,
        )

    async def send(self, wamid: str, body: dict[str, Any], *, attempts: int = 1) -> None:
        value = _value()
        value["messages"][0] = {"from": WA_ID, "id": wamid, "timestamp": "1750096400", **body}
        await self.handle(
            ClaimedEvent(
                id=UUID(int=1),
                delivery_id=UUID(int=2),
                object="whatsapp_business_account",
                entry_id="1",
                field="messages",
                value=value,
                attempts=attempts,
            )
        )

    async def order(self, wamid: str = WAMID, response: dict[str, Any] | None = None) -> None:
        if not self.repo.threads:
            await self.send("wamid.first", {"type": "text", "text": {"body": "hola"}})
            self.repo.outbox.clear()
        value = _value(token=_token(self.thread_id()), response=LIVE | (response or {}))
        value["messages"][0]["id"] = wamid
        await self.deliver(value)

    async def tap(self, picked: str, wamid: str = "wamid.tap", order: str = WAMID) -> None:
        reply = {"id": flow_payment_prefix(order) + picked, "title": "x"}
        kind = "list_reply" if len(self.methods) > 3 else "button_reply"
        await self.send(
            wamid,
            {"type": "interactive", "interactive": {"type": kind, kind: reply}},
        )

    @property
    def rows(self) -> list[dict[str, Any]]:
        return self.repo.outbox

    def context(self) -> dict[str, Any]:
        return self.state().context


def _body(row: dict[str, Any]) -> str:
    payload = row["payload"]
    if payload["type"] == "text":
        return payload["text"]["body"]
    if payload["type"] == "image":
        return payload["image"]["caption"]
    return payload["interactive"]["body"]["text"]


def _ids(row: dict[str, Any]) -> list[str]:
    action = row["payload"]["interactive"]["action"]
    if "buttons" in action:
        return [b["reply"]["id"] for b in action["buttons"]]
    return [r["id"] for s in action["sections"] for r in s["rows"]]


@pytest.mark.parametrize("menu", [True, False])
@pytest.mark.parametrize("methods", [(MOVIL,), (MOVIL, CASH, ZELLE), (MOVIL, CASH, ZELLE, BREB)])
async def test_the_order_is_kept_and_the_customer_is_asked(methods: tuple, menu: bool) -> None:
    shop = Shop(*methods, menu=menu)

    await shop.order()

    (row,) = shop.rows
    assert _body(row) == "Recibimos tu pedido. Total: $12.000\u00a0COP. ¿Cómo quieres pagar?"
    prefix = flow_payment_prefix(WAMID)
    expected = [prefix + m.id for m in methods] + ([prefix + "other"] if len(methods) != 3 else [])
    assert _ids(row) == expected
    assert all(len(i) <= 200 for i in _ids(row))
    assert row["payload"]["interactive"]["type"] == ("list" if len(methods) > 3 else "button")
    state = shop.state()
    assert state.paused_at is not None and state.node_id is None
    assert state.context[CTX_PAYMENT_PENDING]["source_message_id"] == WAMID
    assert "_payment" not in state.context


async def test_without_an_exact_total_the_question_names_none() -> None:
    shop = Shop(MOVIL, payable=False)

    await shop.order()

    assert _body(shop.rows[0]) == FLOW_PAYMENT_QUESTION


async def test_no_method_means_nothing_new() -> None:
    shop = Shop()

    await shop.order()

    assert shop.rows == [] and CTX_PAYMENT_PENDING not in shop.context()
    assert shop.order_record() is not None
    assert shop.state().paused_at is not None  # the order still goes to a person


async def test_an_unreadable_form_and_a_failing_loader_never_ask_or_lose_the_order() -> None:
    shop = Shop(MOVIL)
    await shop.order(response={"cantidad": "0"})
    assert shop.rows == []

    def broken(tenant: UUID, row: UUID, order: Any) -> bool:
        raise RuntimeError("db down")

    handle = whatsapp_messages_handler(
        resolve=lambda pn: RESOLVED,
        repo=shop.repo,
        payment_loader=lambda row: (MOVIL,),
        order_payable=broken,
        clock=lambda: NOW,
    )
    value = _value(token=_token(shop.thread_id()))
    value["messages"][0]["id"] = "wamid.second"
    shop.handle = handle
    await shop.deliver(value)

    assert shop.order_record()["source_message_id"] == "wamid.second"
    assert shop.rows == [] and CTX_PAYMENT_PENDING not in shop.context()


async def test_the_card_goes_with_its_qr_and_total() -> None:
    shop = Shop(MOVIL, CASH)
    await shop.order()

    await shop.tap("m1")

    card = shop.rows[1]
    assert card["attachment"]["object_key"] == QR and card["attachment"]["method_id"] == "m1"
    assert "Total: $12.000\u00a0COP\nTe confirmamos el monto en bolívares." in _body(card)
    payment = read_payment(shop.context())
    assert (payment.status, payment.method_name) == ("awaiting", "Pago móvil")
    assert shop.context()["_payment"]["order_message_id"] == WAMID
    assert shop.context()["_payment"]["source"] == "flow"
    assert CTX_PAYMENT_PENDING not in shop.context()
    assert shop.state().paused_at is not None
    # A second tap, a redelivered tap and a redelivered form send nothing more.
    before = copy.deepcopy(shop.context())
    await shop.tap("m2", "wamid.tap2")
    await shop.tap("m1")
    await shop.order()
    assert len(shop.rows) == 2 and shop.context() == before


async def test_the_question_is_not_sent_twice() -> None:
    shop = Shop(MOVIL)
    await shop.order()
    await shop.order()
    assert len(shop.rows) == 1


@pytest.mark.parametrize("payable", [True, False])
async def test_pay_on_delivery_never_invents_a_total(payable: bool) -> None:
    shop = Shop(CASH, payable=payable)
    await shop.order()

    await shop.tap("m2")

    caption = _body(shop.rows[1])
    assert ("Total: $12.000\u00a0COP" in caption) is payable
    assert "Total: 0" not in caption
    assert caption.endswith(
        PAYMENT_ON_DELIVERY_CLOSING if payable else FLOW_ON_DELIVERY_CONFIRM_CLOSING
    )
    assert read_payment(shop.context()).status == "on_delivery"


async def test_a_total_that_no_longer_holds_sends_no_payment_data() -> None:
    shop = Shop(MOVIL)
    await shop.order()
    shop.payable = False  # price or stock changed between the question and the tap

    await shop.tap("m1")

    row = shop.rows[1]
    assert row["attachment"] is None and row["payload"]["type"] == "text"
    assert _body(row) == (
        "Listo, anotamos que quieres pagar con Pago móvil. Una persona del equipo te confirma "
        "el total y te manda los datos para pagar."
    )
    payment = read_payment(shop.context())
    assert (payment.status, payment.method_name) == (None, "Pago móvil")
    # A photo now is not a payment proof: no data was sent.
    await shop.send("wamid.photo", {"type": "image", "image": {"id": "1", "mime_type": "a/b"}})
    assert read_payment(shop.context()).status is None


async def test_other_way_of_paying() -> None:
    shop = Shop(MOVIL)
    await shop.order()

    await shop.tap("other")

    assert _body(shop.rows[1]) == FLOW_PAYMENT_OTHER_MESSAGE
    assert read_payment(shop.context()).choice == "other"


async def test_typing_or_a_photo_after_the_question_is_for_the_person() -> None:
    shop = Shop(MOVIL)
    await shop.order()

    await shop.send("wamid.t", {"type": "text", "text": {"body": "Pago móvil"}})
    await shop.send("wamid.p", {"type": "image", "image": {"id": "1", "mime_type": "a/b"}})

    assert len(shop.rows) == 1 and "_payment" not in shop.context()


@pytest.mark.parametrize("picked", ["m1-of-another-business", "m9"])
async def test_a_method_that_is_not_this_businesss_sends_nothing(picked: str) -> None:
    shop = Shop(MOVIL)
    await shop.order()

    await shop.tap(picked)

    assert len(shop.rows) == 1 and "_payment" not in shop.context()


async def test_a_method_turned_off_sends_nothing_and_another_still_works() -> None:
    shop = Shop(MOVIL, ZELLE)
    await shop.order()
    shop.methods.remove(MOVIL)

    await shop.tap("m1")
    assert len(shop.rows) == 1
    await shop.tap("m3", "wamid.tap2")

    assert read_payment(shop.context()).method_name == "Zelle"


async def test_an_old_questions_button_never_answers_a_newer_order() -> None:
    shop = Shop(MOVIL)
    await shop.order()
    await shop.order("wamid.second")

    await shop.tap("m1")  # the first order's button

    assert len(shop.rows) == 2 and "_payment" not in shop.context()
    await shop.tap("m1", "wamid.tap2", order="wamid.second")
    assert shop.context()["_payment"]["order_message_id"] == "wamid.second"


async def test_a_persons_record_wins() -> None:
    shop = Shop(MOVIL)
    await shop.order()
    by_person = payment_record(
        {"choice": "method", "method_id": "m1", "name": "Pago móvil"},
        order_message_id=WAMID,
        at=NOW,
        source="chat",
    )
    shop.repo.states[shop.thread_id()][1].context["_payment"] = by_person

    await shop.tap("m1")

    assert len(shop.rows) == 1 and shop.context()["_payment"] == by_person


async def test_a_record_written_between_the_read_and_the_write_wins() -> None:
    shop = Shop(MOVIL)
    await shop.order()
    by_person = {"order_message_id": WAMID, "status": "received"}

    def payable(tenant: UUID, row: UUID, order: Any) -> bool:
        shop.repo.states[shop.thread_id()][1].context["_payment"] = by_person
        return True

    shop.handle = whatsapp_messages_handler(
        resolve=lambda pn: RESOLVED,
        repo=shop.repo,
        payment_loader=lambda row: (MOVIL,),
        order_payable=payable,
        clock=lambda: NOW,
    )

    await shop.tap("m1")

    assert len(shop.rows) == 1 and shop.context()["_payment"] == by_person


async def test_a_tap_that_failed_for_good_is_only_stored() -> None:
    shop = Shop(MOVIL)
    await shop.order()

    def broken(tenant: UUID, row: UUID, order: Any) -> bool:
        raise RuntimeError("db down")

    shop.handle = whatsapp_messages_handler(
        resolve=lambda pn: RESOLVED,
        repo=shop.repo,
        payment_loader=lambda row: (MOVIL,),
        order_payable=broken,
        clock=lambda: NOW,
    )
    reply = {"id": flow_payment_prefix(WAMID) + "m1", "title": "x"}
    await shop.send(
        "wamid.tap",
        {"type": "interactive", "interactive": {"type": "button_reply", "button_reply": reply}},
        attempts=MAX_ATTEMPTS,
    )

    assert len(shop.rows) == 1 and "_payment" not in shop.context()


def _awaiting(shop: Shop) -> bool:
    """«Por responder» after the tap and the automatic reply have gone."""
    later = NOW + timedelta(minutes=1)
    snapshot = ThreadSnapshot(
        status="open",
        channel="whatsapp",
        last_inbound_at=NOW,
        messages=(
            MessageFact("inbound", NOW),
            MessageFact("outbound", later, automatic=True),
        ),
        automation_sends=(AutomationSend("sent", later),),
        handed_to_person=shop.state().paused_at is not None,
    )
    return awaits_reply(snapshot, later)


def _resume(shop: Shop) -> None:
    tenant, state = shop.repo.states[shop.thread_id()]
    context = {k: v for k, v in state.context.items() if k != CTX_HANDOFF}
    shop.repo.states[shop.thread_id()] = (tenant, replace(state, paused_at=None, context=context))


@pytest.mark.parametrize(
    "picked, method, payable",
    [("m1", MOVIL, False), ("other", MOVIL, True), ("m2", CASH, True), ("m1", MOVIL, True)],
)
async def test_a_tap_on_a_resumed_chat_gives_it_back_to_a_person(
    picked: str, method: PaymentOption, payable: bool
) -> None:
    shop = Shop(method)
    await shop.order()
    _resume(shop)
    shop.payable = payable

    await shop.tap(picked)

    assert len(shop.rows) == 2
    assert shop.state().paused_at == NOW
    assert shop.context()[CTX_HANDOFF]["reason"] == FLOW_HANDOFF_REASON
    assert _awaiting(shop)


async def test_a_tap_keeps_a_paused_chats_pause_and_handoff() -> None:
    shop = Shop(MOVIL)
    await shop.order()
    tenant, state = shop.repo.states[shop.thread_id()]
    before = NOW - timedelta(hours=1)
    context = state.context | {CTX_HANDOFF: {"reason": "takeover"}}
    shop.repo.states[shop.thread_id()] = (
        tenant,
        replace(state, paused_at=before, context=context),
    )

    await shop.tap("m1")

    assert shop.state().paused_at == before
    assert shop.context()[CTX_HANDOFF] == {"reason": "takeover"}


# --- what «the total still holds» means -------------------------------------------------


@dataclass(frozen=True)
class Sold:
    price_amount: Decimal | None = Decimal("6000.00")
    price_currency: str | None = "COP"
    stock_qty: int | None = None


LINE = OrderLine("p", "Arepa", 2, Decimal("6000"), "COP")
ORDER = OrderSummary(lines=(LINE,), total=Decimal("12000"), currency="COP")


@pytest.mark.parametrize(
    "line, sold, expected",
    [
        (LINE, Sold(), True),
        (LINE, Sold(stock_qty=2), True),
        (LINE, Sold(stock_qty=1), False),
        (LINE, Sold(price_amount=Decimal("7000")), False),
        (LINE, Sold(price_currency="USD"), False),
        (LINE, Sold(price_amount=None), False),
        (LINE, None, False),  # not this brand's, or deleted
        (replace(LINE, linked=False), Sold(), False),
        (replace(LINE, price_mismatch=True), Sold(), False),
        (replace(LINE, unit_price=None), Sold(), False),
    ],
)
def test_still_payable(line: OrderLine, sold: Sold | None, expected: bool) -> None:
    order = replace(ORDER, lines=(line,))
    assert still_payable(order, {} if sold is None else {"p": sold}) is expected


def test_a_confirmed_order_already_took_its_stock() -> None:
    confirmed = replace(ORDER, owner_confirmed_at=NOW)
    assert still_payable(confirmed, {"p": Sold(stock_qty=0)})
    assert not still_payable(confirmed, {"p": Sold(price_amount=Decimal("1"), stock_qty=0)})
    assert not still_payable(confirmed, {})
    assert not still_payable(
        replace(confirmed, lines=(replace(LINE, linked=False),)), {"p": Sold()}
    )


@pytest.mark.parametrize("confirmed", [None, NOW])
def test_the_owners_card_shows_no_total_when_a_line_has_no_price(
    confirmed: datetime | None,
) -> None:
    """A sum of only some lines must never look like the full total."""
    reads = SimpleNamespace(
        product=lambda *_: SimpleNamespace(
            is_active=True, price_amount=Decimal("6000"), price_currency="COP"
        )
    )
    service = SimpleNamespace(_reads=reads)
    linked = replace(LINE, product_id=str(uuid4()))
    full = replace(ORDER, lines=(linked,), source=SOURCE_FLOW, owner_confirmed_at=confirmed)
    partial = replace(full, lines=(linked, replace(linked, unit_price=None)))
    moved = ChatAttachmentService._price_moved
    assert moved(service, uuid4(), full) is False
    assert moved(service, uuid4(), partial) is True
    assert moved(service, uuid4(), replace(partial, source=SOURCE_CART)) is False
