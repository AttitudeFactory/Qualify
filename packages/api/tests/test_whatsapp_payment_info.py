"""m-25389784 — «Formas de pago» in the menu gives a method's data and QR with no order,
offline: opt-in per menu version, one card per tap, nothing recorded as a payment, and the
receipt that follows reaches a person. The ids are written out on purpose (they are what a
customer's phone sends back)."""

from __future__ import annotations

import dataclasses
import json
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from packages.api.tests.test_whatsapp_flow_payment import (
    BREB,
    CASH,
    MOVIL,
    QR,
    ZELLE,
    Shop,
    _body,
    _ids,
)
from packages.api.tests.test_whatsapp_flow_reply import NOW, RESOLVED, WA_ID

from qualify_api.whatsapp.handler import PublishedMenu, whatsapp_messages_handler
from qualify_api.whatsapp.menus.engine import (
    CTX_LAST_ADDED,
    CTX_ORDER,
    CTX_ORDER_CONFIRMED,
    PAYMENT_NODE_ID,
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
from qualify_api.whatsapp.menus.phrases import says_paid
from qualify_api.whatsapp.menus.schema import MenuDefinition
from qualify_api.whatsapp.menus.starter import StarterFacts, build_starter_menu, payment_answer
from qualify_api.whatsapp.payments import MAX_INSTRUCTIONS_CHARS

GOLDEN = Path(__file__).parent / "fixtures" / "whatsapp_payment_info_golden_old_menu.json"
STARTER = build_starter_menu(StarterFacts(business_name="Bianki"))


def _menu(**entry: Any) -> MenuDefinition:
    """The starter with the option on: no new menu turns it on yet."""
    data = STARTER.model_dump(mode="json")
    data["nodes"]["pagos"]["offers_payment_data"] = True
    data["entry"].update(entry)
    return MenuDefinition.model_validate(data)


MENU = _menu()
#: Same steps, but typing «menú» opens nothing.
NO_WORD_MENU = _menu(keywords={"pagos": "pagos"}, commands=[])


def _custom_menu() -> MenuDefinition:
    """An owner's own menu: no «persona» step, a question of its own, no «menú» word."""
    return MenuDefinition.model_validate(
        {
            "entry": {"keywords": {}, "fallback_node": None},
            "start_node": "hola",
            "nodes": {
                "hola": {
                    "kind": "buttons",
                    "title": "Hola",
                    "body": "¿Qué necesitas?",
                    "options": [
                        {"id": "a", "label": "Pagos", "next": "pagos"},
                        {"id": "b", "label": "Mi nombre", "next": "nombre"},
                    ],
                },
                "nombre": {
                    "kind": "collect",
                    "title": "Nombre",
                    "prompt": "¿Cómo te llamas?",
                    "field": "nombre",
                    "validation": "text",
                    "next": "listo",
                },
                "listo": {"kind": "text", "title": "Listo", "body": "Gracias."},
                "pagos": {
                    "kind": "text",
                    "title": "Formas de pago",
                    "body": "Pregúntanos cómo pagar.",
                    "offers_payment_data": True,
                },
            },
        }
    )


PIZZA = CatalogItem("p1", "Pizza", None, None, "Comida")
CART = [{"product_id": "p1", "name": "Pizza", "qty": 2, "price": "9", "currency": "USD"}]
PLAIN_CLOSING = (
    "Si aún no sabes cuánto pagar, no pagues todavía: escribe *hablar con alguien*. Cuando "
    "pagues, envíanos el comprobante o el número de referencia por aquí. Una persona del "
    "equipo lo revisa."
)
SHORT_CLOSING = (
    "Si no sabes cuánto pagar, escribe *hablar con alguien*. Luego envíanos el comprobante por "
    "aquí."
)
CLOSING = f"{PLAIN_CLOSING} Para pedir, escribe *menú*."
#: What the handler keeps in the context after a card.
MARK = {"payment_info": NOW.isoformat()}
PROOF_ANSWER = "Gracias, lo recibimos. Una persona del equipo lo revisa y te responde por aquí."


def _go(
    state: ThreadMenuState,
    inbound: Inbound,
    *methods: PaymentOption,
    menu: MenuDefinition = MENU,
) -> Any:
    return step(menu, state, inbound, catalog=(PIZZA,), payment_methods=methods)


def _tap(picked: str) -> Inbound:
    return Inbound.button_reply(f"ipay:{picked}")


def _cart_at(node: str, **extra: Any) -> ThreadMenuState:
    return ThreadMenuState(node_id=node, context={CTX_ORDER: [dict(CART[0])], **extra})


def _paying() -> ThreadMenuState:
    state = _cart_at("direccion", **{CTX_ORDER_CONFIRMED: True})
    asked = _go(state, Inbound.text("Calle 5 #12"), MOVIL, ZELLE)
    assert asked.state.node_id == PAYMENT_NODE_ID
    return asked.state


# --- a menu published before this ---------------------------------------------------------

OLD_CASES: dict[str, tuple[ThreadMenuState, Inbound, tuple[PaymentOption, ...]]] = {
    "answer": (ThreadMenuState("mas_preguntas"), Inbound.list_reply("pagos"), (MOVIL, CASH)),
    "answer_no_methods": (ThreadMenuState("mas_preguntas"), Inbound.list_reply("pagos"), ()),
    "typed": (_cart_at("agregado"), Inbound.text("datos de pago"), (MOVIL,)),
    "typed_no_methods": (ThreadMenuState("inicio"), Inbound.text("datos de pago"), ()),
    "foreign_tap": (ThreadMenuState("inicio"), _tap("m1"), (MOVIL,)),
    "photo": (ThreadMenuState("inicio"), Inbound.unsupported("image"), (MOVIL,)),
    "photo_idle": (ThreadMenuState(), Inbound.unsupported("image"), (MOVIL,)),
    "digits": (_cart_at("agregado"), Inbound.text("ref 00987654"), (MOVIL,)),
}


def _old_output(stored: dict[str, Any]) -> dict[str, Any]:
    menu = MenuDefinition.model_validate(stored)
    out: dict[str, Any] = {}
    for name, (state, inbound, methods) in OLD_CASES.items():
        result = _go(state, inbound, *methods, menu=menu)
        actions = [{"type": type(a).__name__, **dataclasses.asdict(a)} for a in result.actions]
        out[name] = {
            "actions": actions,
            "state": dataclasses.asdict(result.state),
            "handed_off": result.handed_off,
        }
    return json.loads(json.dumps(out, default=str))


def test_a_menu_published_before_this_answers_exactly_the_same() -> None:
    """The fixture holds the starter menu as `origin/main` (87c01272) stored it and what
    that engine answered: `{"stored": …, "output": _old_output(stored)}`, dumped by running
    this module on `git archive 87c01272 packages`."""
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert _old_output(golden["stored"]) == golden["output"]
    # …and re-saving it stores the same JSON: no new key, whatever version reads it.
    assert (
        MenuDefinition.model_validate(golden["stored"]).model_dump(mode="json") == golden["stored"]
    )


def test_a_new_menu_does_not_turn_it_on_yet() -> None:
    """The release before this one rejects the key: a menu published now must be readable
    by it until every server runs this one."""
    assert "offers_payment_data" not in json.dumps(STARTER.model_dump(mode="json"))


# --- the answer ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("methods", "ids"),
    [
        ((MOVIL,), ["ipay:m1", "ipay:other"]),
        ((MOVIL, CASH, ZELLE), ["ipay:m1", "ipay:m2", "ipay:m3"]),
        ((MOVIL, CASH, ZELLE, BREB), ["ipay:m1", "ipay:m2", "ipay:m3", "ipay:m4", "ipay:other"]),
    ],
)
def test_the_answer_lists_the_methods_to_pick(methods: tuple, ids: list[str]) -> None:
    result = _go(ThreadMenuState("mas_preguntas"), Inbound.list_reply("pagos"), *methods)
    (question,) = result.actions
    assert question.body.startswith("Aceptamos Pago móvil (en bolívares)")
    assert question.body.endswith(". Elige una opción y te pasamos los datos.")
    assert "al terminar tu pedido" not in question.body
    if len(methods) > 3:
        assert isinstance(question, SendList) and [r.id for r in question.rows] == ids
    else:
        assert isinstance(question, SendButtons) and [b.id for b in question.buttons] == ids
    live = payment_answer(MENU, methods)
    assert live is not None and live.text == question.body  # the editor shows the same


def test_with_no_active_method_the_answer_is_todays() -> None:
    result = _go(ThreadMenuState("mas_preguntas"), Inbound.list_reply("pagos"))
    assert result.actions == [
        SendText("Al terminar tu pedido, una persona del equipo te dice cómo pagar.")
    ]
    assert _go(ThreadMenuState("inicio"), Inbound.text("datos de pago")).handed_off


def test_a_typed_request_offers_the_same_choice_and_keeps_the_place() -> None:
    state = _cart_at("direccion", **{CTX_ORDER_CONFIRMED: True})
    result = _go(state, Inbound.text("los datos de pago"), MOVIL)
    assert [b.id for b in result.actions[0].buttons] == ["ipay:m1", "ipay:other"]
    assert result.state == state


# --- the card -----------------------------------------------------------------------------


@pytest.mark.parametrize("node", [None, "inicio", "productos", "agregado", "resumen", "direccion"])
def test_a_tap_sends_the_card_and_moves_nothing(node: str | None) -> None:
    state = _cart_at(node, **{CTX_LAST_ADDED: "p1"} if node == "agregado" else {})
    result = _go(state, _tap("m1"), MOVIL, ZELLE)
    card = result.actions[0]
    assert card.method_id == "m1" and card.qr_media_key == QR
    assert card.caption == f"Banco X\n\n{CLOSING}"
    assert not result.handed_off and result.state.node_id == node
    kept = {k: v for k, v in result.state.context.items() if k != "payment_info"}
    assert kept == state.context


def test_on_delivery_asks_for_no_receipt() -> None:
    result = _go(ThreadMenuState("inicio"), _tap("m2"), CASH)
    assert result.actions[0].caption == "Pagas al recibir tu pedido. Para pedir, escribe *menú*."
    after = _go(result.state, Inbound.unsupported("image"), CASH)
    assert not after.handed_off


@pytest.mark.parametrize(
    ("method", "length", "closing"),
    [
        (MOVIL, 1024 - 2 - len(CLOSING), CLOSING),
        (MOVIL, 1024 - 1 - len(CLOSING), PLAIN_CLOSING),  # only the «menú» hint goes
        (MOVIL, 1024 - 2 - len(PLAIN_CLOSING), PLAIN_CLOSING),
        (MOVIL, 1024 - 1 - len(PLAIN_CLOSING), SHORT_CLOSING),
        (MOVIL, MAX_INSTRUCTIONS_CHARS, SHORT_CLOSING),
        (CASH, MAX_INSTRUCTIONS_CHARS, "Pagas al recibir tu pedido. Para pedir, escribe *menú*."),
    ],
)
def test_the_owners_instructions_always_arrive_whole(
    method: PaymentOption, length: int, closing: str
) -> None:
    instructions = "Cuenta 0102-0000-11-2233445566".rjust(length, "x")
    long = replace(method, instructions=instructions)
    caption = _go(ThreadMenuState(), _tap(method.id), long).actions[0].caption
    assert caption == f"{instructions}\n\n{closing}" and len(caption) <= 1024


def test_the_card_names_the_word_menu_only_where_it_opens_the_menu() -> None:
    assert not _go(ThreadMenuState(), Inbound.text("menú"), menu=MENU).handed_off
    for picked, closing in (("m1", PLAIN_CLOSING), ("m2", "Pagas al recibir tu pedido.")):
        card = _go(ThreadMenuState(), _tap(picked), MOVIL, CASH, menu=NO_WORD_MENU).actions[0]
        assert card.caption.endswith(closing)


@pytest.mark.parametrize("menu", [MENU, NO_WORD_MENU, _custom_menu()])
def test_the_words_the_card_gives_reach_a_person_from_every_step(menu: MenuDefinition) -> None:
    for node in [None, PAYMENT_NODE_ID, *menu.nodes]:
        state = _paying() if node == PAYMENT_NODE_ID else _cart_at(node)
        asked = _go(state, _tap("m1"), MOVIL, menu=menu)
        result = _go(asked.state, Inbound.text("hablar con alguien"), MOVIL, menu=menu)
        assert result.handed_off and result.state.paused, node
        (handoff,) = [a for a in result.actions if isinstance(a, Handoff)]
        assert handoff.reason == "customer_request", node


@pytest.mark.parametrize("picked", ["m1", "9f1c-of-another-business"])
def test_a_method_not_offered_gives_no_data_but_the_current_choice(picked: str) -> None:
    state = _cart_at("agregado")
    (question,) = _go(state, _tap(picked), ZELLE).actions
    assert question.body.startswith("Esa forma de pago ya no está disponible.\n\nAceptamos Zelle")
    assert [b.id for b in question.buttons] == ["ipay:m3", "ipay:other"]
    assert _go(state, _tap(picked)).handed_off  # none offered any more: a person


def test_another_way_is_for_a_person() -> None:
    result = _go(_cart_at("agregado"), _tap("other"), MOVIL)
    assert result.handed_off and result.state.context[CTX_ORDER] == CART


# --- the order's own payment step ----------------------------------------------------------


def test_the_orders_payment_step_is_not_answered_by_an_info_tap() -> None:
    waiting = _paying()
    card = _go(waiting, _tap("m1"), MOVIL, ZELLE)
    assert "Total" not in card.actions[0].caption and not card.handed_off
    assert card.state.node_id == PAYMENT_NODE_ID and card.state.attempts == waiting.attempts
    for picked in ("other", "gone"):
        again = _go(waiting, _tap(picked), MOVIL, ZELLE)
        assert [b.id for b in again.actions[0].buttons] == ["pay:m1", "pay:m3", "pay:other"]
        assert again.state == waiting
    # The order is still paid as always, and the mark does not outlive it.
    paid = _go(card.state, Inbound.button_reply("pay:m1"), MOVIL, ZELLE)
    assert "Total: USD 18" in paid.actions[0].caption and paid.handed_off
    assert paid.state.context["payment"]["method_id"] == "m1"
    assert "payment_info" not in paid.state.context


# --- the receipt --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "inbound",
    [
        Inbound.unsupported("image"),
        Inbound.unsupported("document"),
        Inbound.text("ref 00987654"),
        Inbound.text("ya hice el pago móvil, ref 00987654"),
        Inbound.text("00987654"),
        Inbound.text("Ya pagué"),
        Inbound.text("ya hice el pago"),
        Inbound.text("Listo, transferí"),
    ],
)
@pytest.mark.parametrize(
    "node", [None, "inicio", "productos", "agregado", "resumen", "direccion", "__payment__"]
)
def test_the_receipt_goes_to_a_person_from_any_step(node: str | None, inbound: Inbound) -> None:
    before = _paying() if node == PAYMENT_NODE_ID else _cart_at(node)
    asked = _go(before, _tap("m1"), MOVIL, ZELLE)
    result = _go(asked.state, inbound, MOVIL, ZELLE)
    assert result.actions[0] == SendText(PROOF_ANSWER)
    (handoff,) = [a for a in result.actions if isinstance(a, Handoff)]
    assert handoff.reason == "payment_proof" and "payment" not in handoff.summary
    assert result.state.paused and result.state.context[CTX_ORDER] == before.context[CTX_ORDER]
    assert "payment_info" not in result.state.context


def test_what_the_menu_expects_is_not_taken_for_a_receipt() -> None:
    picking = ThreadMenuState("inicio", dict(MARK))
    assert not _go(picking, Inbound.text("horario"), MOVIL).handed_off
    assert not _go(picking, Inbound.unsupported("sticker"), MOVIL).handed_off
    qty = _cart_at("agregado", **MARK, **{CTX_LAST_ADDED: "p1"})
    assert _go(qty, Inbound.text("3"), MOVIL).state.context[CTX_ORDER][0]["qty"] == 3


@pytest.mark.parametrize(
    "text",
    [
        "Calle 5 # 12-3456",
        "Calle 5 #1234, al lado del pago móvil",
        "Av 3 casa 1234, punto de referencia la farmacia",
        "Ref: frente al parque, casa 1234",
        "Edificio 2020 apto 1501, donde pagué la luz",
    ],
)
def test_an_address_with_numbers_stays_the_address(text: str) -> None:
    at_address = _cart_at("direccion", **MARK, **{CTX_ORDER_CONFIRMED: True})
    moved = _go(at_address, Inbound.text(text), MOVIL)
    assert moved.state.node_id == PAYMENT_NODE_ID
    assert moved.state.context["collected"]["direccion"] == text


@pytest.mark.parametrize(
    "text",
    ["llamar al 3001234567", "Calle 5 #1234", "1500 gramos", "les aviso cuando pague", "no pagué"],
)
@pytest.mark.parametrize("node", ["agregado", "resumen"])
def test_a_note_with_numbers_stays_a_note(node: str, text: str) -> None:
    state = _cart_at(node, **MARK)
    result = _go(state, Inbound.text(text), MOVIL)
    assert not result.handed_off
    assert result == _go(state, Inbound.text(text), MOVIL, menu=STARTER)
    assert text in json.dumps(result.state.context, ensure_ascii=False)


@pytest.mark.parametrize("typed", ["123456", "12345678901234567890"])
def test_a_number_a_phone_question_refuses_gets_that_questions_error(typed: str) -> None:
    data = MENU.model_dump(mode="json")
    data["nodes"]["direccion"].update(
        field="telefono", validation="phone", error_message="Escribe un teléfono válido."
    )
    menu = MenuDefinition.model_validate(data)
    state = _cart_at("direccion", **MARK)
    result = _go(state, Inbound.text(typed), MOVIL, menu=menu)
    assert not result.handed_off and result.state.node_id == "direccion"
    assert "Escribe un teléfono válido." in str(result.actions[0])
    assert _go(state, Inbound.text(f"ref {typed}"), MOVIL, menu=menu).handed_off


@pytest.mark.parametrize(
    ("text", "paid"),
    [
        ("nunca pagué", False),
        ("nunca les pagué", False),
        ("no pagué", False),
        ("ya pagué", True),
        ("ref00987654", True),
        ("Ref.00987654", True),
        ("ref 00987654", True),
        ("refresco 2000", False),
    ],
)
def test_what_reads_as_a_payment_done(text: str, paid: bool) -> None:
    assert says_paid(text) is paid


def test_another_questions_number_is_its_answer() -> None:
    data = MENU.model_dump(mode="json")
    data["nodes"]["direccion"].update(field="cedula")
    menu = MenuDefinition.model_validate(data)
    state = _cart_at("direccion", **MARK)
    answered = _go(state, Inbound.text("12345678"), MOVIL, menu=menu)
    assert answered.state.context["collected"]["cedula"] == "12345678"


@pytest.mark.parametrize("node", [None, "inicio", "agregado", "resumen", "direccion"])
def test_without_a_card_before_it_a_typed_payment_is_read_as_always(node: str | None) -> None:
    for text in ("ya pagué", "ref 00987654", "00987654"):
        result = _go(_cart_at(node), Inbound.text(text), MOVIL)
        assert SendText(PROOF_ANSWER) not in result.actions
        assert result == _go(_cart_at(node), Inbound.text(text), MOVIL, menu=STARTER)


# --- through the webhook handler ------------------------------------------------------------


class MenuShop(Shop):
    """The same shop with the new starter menu published."""

    def __init__(self, *methods: PaymentOption) -> None:
        super().__init__(*methods)
        self.now = NOW
        self.menu = MENU
        self.handle = whatsapp_messages_handler(
            resolve=lambda pn: RESOLVED,
            repo=self.repo,
            menu_loader=lambda row: PublishedMenu(self.menu, version_id=None),
            catalog_loader=lambda row: (PIZZA,),
            payment_loader=lambda row: tuple(self.methods),
            clock=lambda: self.now,
        )

    async def say(self, wamid: str, body: str) -> None:
        await self.send(wamid, {"type": "text", "text": {"body": body}})

    async def pick(self, wamid: str, picked: str) -> None:
        reply = {"id": f"ipay:{picked}", "title": "x"}
        await self.send(
            wamid,
            {"type": "interactive", "interactive": {"type": "button_reply", "button_reply": reply}},
        )

    async def photo(self, wamid: str) -> None:
        await self.send(wamid, {"type": "image", "image": {"id": "9", "mime_type": "image/jpeg"}})

    def later(self, by: timedelta) -> None:
        self.now = self.now + by


async def test_the_card_is_one_message_and_records_no_payment(caplog: Any) -> None:
    caplog.set_level("DEBUG")
    shop = MenuShop(MOVIL, ZELLE)
    await shop.say("w1", "datos de pago")
    assert _ids(shop.rows[-1]) == ["ipay:m1", "ipay:m3", "ipay:other"]
    await shop.pick("w2", "m1")
    await shop.pick("w2", "m1")  # redelivered
    assert len(shop.rows) == 2
    card = shop.rows[-1]
    assert card["payload"]["type"] == "image" and _body(card) == f"Banco X\n\n{CLOSING}"
    assert card["attachment"]["object_key"] == QR and card["payload"]["to"] == WA_ID
    state = shop.state()
    assert state.paused_at is None and "_payment" not in state.context
    assert "_handoff" not in state.context
    await shop.pick("w3", "m3")  # another tap, another card
    assert len(shop.rows) == 3 and shop.rows[-1]["attachment"] is None
    assert not any(s in caplog.text for s in ("Banco X", "Pago móvil", WA_ID, QR))


async def test_the_photo_after_the_card_pauses_the_chat_for_a_person() -> None:
    shop = MenuShop(MOVIL)
    await shop.pick("w1", "m1")
    shop.later(timedelta(hours=23))
    await shop.photo("w2")
    assert _body(shop.rows[-1]) == PROOF_ANSWER
    state = shop.state()
    assert state.paused_at is not None and state.context["_handoff"]["reason"] == "payment_proof"
    assert "_payment" not in state.context and "_order" not in state.context
    sent = len(shop.rows)
    # Paused: a second photo and a late tap are only stored.
    await shop.photo("w3")
    await shop.pick("w4", "m1")
    assert len(shop.rows) == sent


async def test_a_photo_a_day_later_is_not_a_receipt() -> None:
    shop = MenuShop(MOVIL)
    await shop.pick("w1", "m1")
    assert shop.state().context["payment_info"] == NOW.isoformat()
    shop.later(timedelta(hours=23))
    await shop.say("w2", "hola")  # writing does not extend it: the card's time counts
    assert shop.state().context["payment_info"] == NOW.isoformat()
    shop.later(timedelta(hours=1))
    await shop.photo("w3")
    state = shop.state()
    assert state.paused_at is None and "payment_info" not in state.context
    # A new card counts from its own time.
    await shop.pick("w4", "m1")
    shop.later(timedelta(hours=23))
    await shop.photo("w5")
    assert shop.state().context["_handoff"]["reason"] == "payment_proof"


async def test_a_photo_at_the_address_step_records_the_order_without_an_address() -> None:
    shop = MenuShop(MOVIL)
    await shop.say("w0", "hola")
    tenant, stored = shop.repo.states[shop.thread_id()]
    shop.repo.states[shop.thread_id()] = (
        tenant,
        replace(stored, node_id="resumen", context={CTX_ORDER: [dict(CART[0])]}),
    )
    await shop.say("w1", "Confirmar")
    assert shop.state().node_id == "direccion"
    await shop.pick("w2", "m1")
    await shop.photo("w3")
    context = shop.state().context
    assert context["_handoff"]["reason"] == "payment_proof"
    assert context["_order"]["total"] == "18" and context["_order"]["collected"] == {}
    assert "_payment" not in context and CTX_ORDER not in context


async def test_a_receipt_at_the_payment_step_keeps_the_confirmed_order() -> None:
    shop = MenuShop(MOVIL)
    await shop.say("w0", "hola")
    tenant, stored = shop.repo.states[shop.thread_id()]
    waiting = _paying()
    shop.repo.states[shop.thread_id()] = (
        tenant,
        replace(stored, node_id=waiting.node_id, context=dict(waiting.context)),
    )
    await shop.pick("w1", "m1")
    await shop.photo("w2")
    context = shop.state().context
    assert context["_order"]["source_message_id"] == "w2" and "_payment" not in context
