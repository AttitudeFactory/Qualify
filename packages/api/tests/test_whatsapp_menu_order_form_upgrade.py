"""m-25396782 — an existing menu, taking orders through the form, offline: which answers
lead to the order list (`find_doors`), what `upgrade` moves and leaves alone, and a chat
that finishes an order in both modes. Then the other half: an open order survives the
publish of another version (`engine.keeps_step`, `engine.start_over`), and an open order
and the form never lose each other."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from packages.api.tests.test_whatsapp_flow_reply import CONN, NOW, RESOLVED, TENANT, WA_ID, _value

from qualify_api.webhooks.repository import ClaimedEvent
from qualify_api.whatsapp.flow_token import SECRET_ENV
from qualify_api.whatsapp.flows import OrderFlowRef
from qualify_api.whatsapp.handler import (
    CTX_HANDOFF,
    flow_payment_prefix,
    whatsapp_messages_handler,
)
from qualify_api.whatsapp.menus.engine import (
    PAYMENT_NODE_ID,
    CatalogItem,
    Inbound,
    PaymentOption,
    ThreadMenuState,
    step,
)
from qualify_api.whatsapp.menus.examples import BIANKI_DEMO_MENU
from qualify_api.whatsapp.menus.order_form_upgrade import Door, find_doors, upgrade
from qualify_api.whatsapp.menus.schema import MenuDefinition
from qualify_api.whatsapp.menus.starter import (
    PAYMENT_ANSWER_NODE_ID,
    StarterFacts,
    build_starter_menu,
    reachable_nodes,
)
from qualify_api.whatsapp.orders import CTX_ORDER_RECORD, read_order
from qualify_api.whatsapp.repository import MemoryWhatsAppInboxRepository, StoredThreadState

FORM = "formulario-de-pedido-1"
CHOICE = "como-pedir-1"


def _old_starter() -> dict[str, Any]:
    """The starter as businesses published it: no payment data yet."""
    data = build_starter_menu(StarterFacts(business_name="La Esquina")).model_dump(mode="json")
    del data["nodes"]["pagos"]["offers_payment_data"]
    return data


def _menu(change: Callable[[dict[str, Any]], None] | None = None) -> MenuDefinition:
    data = _old_starter()
    if change is not None:
        change(data)
    return MenuDefinition.model_validate(data)


STARTER = _menu()


def _answer(step_id: str, key: str, label: str, target: str, title: str = "Saludo") -> Door:
    return Door("answer", target, step_id, title, key, label)


VER_MENU = _answer("inicio", "ver_menu", "Ver menú y pedir", "productos")


# --- recognition ----------------------------------------------------------------------------


def test_the_starter_menu_is_recognised_with_its_keywords() -> None:
    found = find_doors(STARTER)
    assert not found.uses_form and found.order_lists == ("productos",)
    assert found.recognised == found.doors
    assert found.doors[0] == VER_MENU
    # «Agregar más» and the summary's own arrows are not doors.
    assert [(d.kind, d.key) for d in found.doors[1:]] == [
        ("keyword", "menu"),
        ("keyword", "pedido"),
        ("keyword", "pedir"),
    ]


def _second_answer(data: dict[str, Any]) -> None:
    data["nodes"]["inicio"]["options"][1] = {"id": "pedir", "label": "Pedir", "next": "productos"}


def _only_shortcuts(data: dict[str, Any]) -> None:
    data["nodes"]["inicio"]["options"].pop(0)


def _starts_there(data: dict[str, Any]) -> None:
    data["start_node"] = "productos"


def _straight_to_summary(data: dict[str, Any]) -> None:
    data["entry"]["keywords"]["mi pedido"] = "resumen"


def _two_lists(data: dict[str, Any]) -> None:
    data["nodes"]["postres"] = {**data["nodes"]["productos"], "title": "Postres"}
    data["nodes"]["inicio"]["options"][1] = {"id": "dulce", "label": "Postres", "next": "postres"}


@pytest.mark.parametrize(
    ("change", "asked"),
    [
        (_second_answer, [("answer", "ver_menu"), ("answer", "pedir")]),
        (_only_shortcuts, []),
        (_starts_there, [("answer", "ver_menu"), ("start", "")]),
        (_straight_to_summary, [("answer", "ver_menu"), ("keyword", "mi pedido")]),
        (_two_lists, [("answer", "ver_menu"), ("answer", "dulce")]),
    ],
)
def test_the_owner_is_asked_when_it_is_not_clear(
    change: Callable[[dict[str, Any]], None], asked: list[tuple[str, str]]
) -> None:
    found = find_doors(_menu(change))
    assert found.recognised == ()
    known = {("keyword", "menu"), ("keyword", "pedido"), ("keyword", "pedir")}
    listed = [(d.kind, d.key) for d in found.doors]
    assert known <= set(listed)
    assert [d for d in listed if d not in known] == asked


def test_each_order_list_is_named_by_its_doors() -> None:
    found = find_doors(_menu(_two_lists))
    assert found.order_lists == ("productos", "postres")
    assert {d.label: d.target for d in found.doors if d.kind == "answer"} == {
        "Ver menú y pedir": "productos",
        "Postres": "postres",
    }


def _person_menu() -> MenuDefinition:
    return MenuDefinition.model_validate(
        {
            "start_node": "inicio",
            "entry": {"keywords": {"ayuda": "persona"}},
            "nodes": {
                "inicio": {
                    "kind": "buttons",
                    "body": "¿En qué te ayudamos?",
                    "options": [
                        {"id": "pedir", "label": "Pedir", "next": "persona"},
                        {"id": "horario", "label": "Horario", "next": "horario"},
                    ],
                },
                "horario": {"kind": "text", "body": "Abrimos de 9 a 5."},
                "persona": {"kind": "handoff", "message": "Ya te escriben.", "reason": "pedido"},
            },
        }
    )


def test_a_menu_with_no_order_list_offers_every_answer() -> None:
    menu = _person_menu()
    found = find_doors(menu)
    assert found.order_lists == () and found.recognised == ()
    assert [d.label for d in found.doors] == ["Pedir", "Horario"]
    result, changes = upgrade(menu, "replace", found.doors[:1])
    assert result.nodes["inicio"].options[0].next == "formulario-de-pedido-1"
    # «ayuda» asks for a person, not for the form: it does not follow the answer.
    assert result.entry.keywords == {"ayuda": "persona"}
    assert changes.payment_data == "not_found"
    with pytest.raises(ValueError, match="no order list"):
        upgrade(menu, "both", found.doors[:1])


def test_a_text_that_leads_on_to_the_list_is_a_door() -> None:
    def change(data: dict[str, Any]) -> None:
        data["nodes"]["antes"] = {"kind": "text", "body": "Ahí va.", "next": "productos"}
        data["nodes"]["inicio"]["options"][0]["next"] = "antes"
        data["entry"]["keywords"] = {}

    menu = _menu(change)
    (door,) = find_doors(menu).recognised
    assert (door.kind, door.step) == ("next", "antes")
    result, _ = upgrade(menu, "replace", [door])
    assert result.nodes["antes"].next == FORM


# --- the upgrade ----------------------------------------------------------------------------


def test_replace_moves_the_answer_and_its_shortcuts_and_nothing_else() -> None:
    def shortcuts(data: dict[str, Any]) -> None:
        data["entry"]["commands"] = [
            {"name": "pedir", "hint": "Haz tu pedido", "node": "productos"},
            {"name": "horario", "hint": "A qué hora abrimos", "node": "horario"},
        ]
        data["entry"]["ice_breakers"] = [{"text": "Quiero pedir", "node": "productos"}]

    menu = _menu(shortcuts)
    before = menu.model_copy(deep=True)
    result, changes = upgrade(menu, "replace", [VER_MENU])  # the answer alone: they follow it
    assert menu == before

    assert result.nodes[FORM].kind == "flow"
    assert result.entry.keywords == {
        **menu.entry.keywords,
        "menu": FORM,
        "pedido": FORM,
        "pedir": FORM,
    }
    assert [c.node for c in result.entry.commands] == [FORM, "horario"]
    assert [i.node for i in result.entry.ice_breakers] == [FORM]
    assert [(c.door.kind, c.door.key, c.before, c.after) for c in changes.doors] == [
        ("answer", "ver_menu", "productos", FORM),
        ("keyword", "menu", "productos", FORM),
        ("keyword", "pedido", "productos", FORM),
        ("keyword", "pedir", "productos", FORM),
        ("command", "pedir", "productos", FORM),
        ("ice_breaker", "Quiero pedir", "productos", FORM),
    ]
    assert (changes.doors[0].door.label, changes.doors[0].door.step_title) == (
        "Ver menú y pedir",
        "Saludo",
    )
    assert changes.payment_data == "turned_on"

    # Undoing the moved arrow and the payment option gives back the very same steps.
    data = result.model_dump(mode="json")
    del data["nodes"][FORM]
    data["nodes"]["inicio"]["options"][0]["next"] = "productos"
    del data["nodes"]["pagos"]["offers_payment_data"]
    assert data["nodes"] == menu.model_dump(mode="json")["nodes"]


def test_both_asks_how_to_order_and_keeps_the_list() -> None:
    result, changes = upgrade(STARTER, "both", find_doors(STARTER).recognised)
    choice = result.nodes[CHOICE]
    assert [(o.label, o.next) for o in choice.options] == [
        ("Llenar formulario", FORM),
        ("Elegir de la lista", "productos"),
    ]
    assert {c.after for c in changes.doors} == {CHOICE}
    assert {"productos", "resumen", FORM} <= set(reachable_nodes(result))


def test_both_with_two_lists_leads_back_to_each_one() -> None:
    menu = _menu(_two_lists)
    result, _ = upgrade(menu, "both", find_doors(menu).doors)
    first, second = (result.nodes[o.next] for o in result.nodes["inicio"].options[:2])
    assert (first.options[1].next, second.options[1].next) == ("productos", "postres")
    ids = [o.id for n in (first, second) for o in n.options]
    assert len(set(ids)) == 4  # an old tap is never ambiguous


def test_both_from_the_summary_offers_the_list() -> None:
    menu = _menu(_straight_to_summary)
    result, _ = upgrade(menu, "both", find_doors(menu).doors)
    assert result.entry.keywords["mi pedido"] == CHOICE
    assert result.nodes[CHOICE].options[1].next == "productos"


def test_the_start_step_can_be_the_form() -> None:
    menu = _menu(_starts_there)
    start = [d for d in find_doors(menu).doors if d.kind == "start"]
    result, changes = upgrade(menu, "replace", start)
    assert result.start_node == FORM
    assert [c.door.kind for c in changes.doors] == ["start"]  # only what was chosen


def test_shortcuts_stay_while_another_answer_still_opens_the_list() -> None:
    menu = _menu(_second_answer)
    pedir = next(d for d in find_doors(menu).doors if d.label == "Pedir")
    result, changes = upgrade(menu, "replace", [pedir])
    assert [c.door for c in changes.doors] == [pedir]
    assert result.entry.keywords == menu.entry.keywords
    assert [o.next for o in result.nodes["inicio"].options[:2]] == ["productos", FORM]


def _full_list(data: dict[str, Any]) -> None:
    rows = data["nodes"]["mas_preguntas"]["sections"][0]["rows"]
    rows += [{"id": f"r{n}", "title": f"Pregunta {n}", "next": "horario"} for n in range(4)]
    rows.append({"id": "pedir", "title": "Pedir", "next": "productos"})
    data["nodes"]["inicio"]["options"][0]["next"] = "horario"


@pytest.mark.parametrize("mode", ["replace", "both"])
@pytest.mark.parametrize("change", [None, _full_list], ids=["3 buttons", "10 rows"])
def test_a_full_step_keeps_its_answers(change: Any, mode: Any) -> None:
    menu = _menu(change)
    result, _ = upgrade(menu, mode, find_doors(menu).recognised)

    def labels(definition: MenuDefinition) -> list[Any]:
        rows = definition.nodes["mas_preguntas"].sections[0].rows
        return [
            [(o.id, o.label) for o in definition.nodes["inicio"].options],
            [(r.id, r.title) for r in rows],
        ]

    assert labels(result) == labels(menu)
    assert len(labels(menu)[0]) == 3 and len(labels(menu)[1]) == (10 if change else 5)
    moved = [r.next for r in result.nodes["mas_preguntas"].sections[0].rows if r.id == "pedir"]
    assert moved == ([] if change is None else [FORM if mode == "replace" else CHOICE])


@pytest.mark.parametrize("mode", ["replace", "both"])
def test_twice_equals_once(mode: Any) -> None:
    doors = find_doors(STARTER).recognised
    once, _ = upgrade(STARTER, mode, doors)
    assert upgrade(STARTER, mode, doors)[0] == once  # and the same input, the same output
    assert find_doors(once).uses_form and find_doors(once).doors == ()
    twice, changes = upgrade(once, mode, doors)
    assert twice == once
    assert (changes.doors, changes.payment_data) == ((), "already_on")


def test_an_unused_form_step_is_reused() -> None:
    def change(data: dict[str, Any]) -> None:
        data["nodes"]["mi-form"] = {"kind": "flow", "body": "Pide aquí.", "cta": "Pedir"}

    menu = _menu(change)
    result, _ = upgrade(menu, "replace", find_doors(menu).recognised)
    assert result.nodes["inicio"].options[0].next == "mi-form"
    assert set(result.nodes) == set(menu.nodes)


@pytest.mark.parametrize(
    "doors",
    [
        [],
        [_answer("inicio", "horario", "Horario", "horario")],  # an answer, not a door
        [VER_MENU, _answer("inicio", "otra", "Otra", "productos")],
    ],
)
def test_only_doors_of_this_menu_are_accepted(doors: list[Door]) -> None:
    with pytest.raises(ValueError, match="door"):
        upgrade(STARTER, "replace", doors)
    with pytest.raises(ValueError, match="mode"):
        upgrade(STARTER, "otro", [VER_MENU])  # type: ignore[arg-type]


# --- a chat, before and after the publish ------------------------------------------------------


FLOW = OrderFlowRef(id=uuid4(), tenant_id=TENANT, meta_flow_id="1234567890")
MOVIL = PaymentOption(id="m1", name="Pago móvil", currency="VES", instructions="Banco 0102")
PIZZA = CatalogItem("p1", "Pizza", Decimal("9"), "USD", "Comida")
JUICE = CatalogItem("p2", "Jugo", Decimal("3"), "USD", "Bebidas")
NOTICE = "Actualizamos el menú y tu pedido sigue guardado. Revísalo antes de confirmar."
OPEN_ORDER = "Ya tienes un pedido empezado. Confírmalo o cancélalo para hacer otro."
LINE = {"product_id": "p1", "name": "Pizza", "qty": 1, "price": "9", "currency": "USD"}


@pytest.fixture(autouse=True)
def _secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SECRET_ENV, "x" * 48)


class MemoryOptOuts:
    def revoke(self, **_: Any) -> bool:
        return True


class Chat:
    """One customer and the number's versions; `publish` puts another one live."""

    def __init__(self, menu: MenuDefinition, *methods: PaymentOption) -> None:
        self.repo = MemoryWhatsAppInboxRepository()
        self.versions: dict[UUID, MenuDefinition] = {}
        self.reads: list[UUID] = []
        self.publish(menu)
        self.sent = 0
        self.now = NOW
        self.catalog = (PIZZA, JUICE)

        def version_loader(version_id: UUID) -> MenuDefinition | None:
            self.reads.append(version_id)
            return self.versions.get(version_id)

        self.handle = whatsapp_messages_handler(
            resolve=lambda _: RESOLVED,
            repo=self.repo,
            menu_loader=lambda _: (self.versions[self.live], self.live),
            menu_version_loader=version_loader,
            catalog_loader=lambda _: self.catalog,
            payment_loader=lambda _: methods,
            flow_loader=lambda _: FLOW,
            clock=lambda: self.now,
            opt_outs=MemoryOptOuts(),
        )

    def publish(self, menu: MenuDefinition) -> None:
        self.live = uuid4()
        self.versions[self.live] = menu

    async def deliver(self, **message: Any) -> list[dict[str, Any]]:
        self.sent += 1
        value = _value()
        value["messages"][0] = {
            "from": WA_ID,
            "id": f"wamid.{self.sent}",
            "timestamp": "1750096300",
            **message,
        }
        before = len(self.repo.outbox)
        event = ClaimedEvent(
            id=uuid4(),
            delivery_id=uuid4(),
            object="whatsapp_business_account",
            entry_id="102290129340398",
            field="messages",
            value=value,
            attempts=1,
        )
        assert (await self.handle(event)).status == "processed"
        return [row["payload"] for row in self.repo.outbox[before:]]

    async def says(self, body: str) -> list[dict[str, Any]]:
        return await self.deliver(type="text", text={"body": body})

    async def taps(self, reply_id: str, kind: str = "button_reply") -> list[dict[str, Any]]:
        reply = {"type": kind, kind: {"id": reply_id, "title": "x"}}
        return await self.deliver(type="interactive", interactive=reply)

    @property
    def state(self) -> StoredThreadState:
        thread = self.repo.threads[(CONN, "whatsapp", WA_ID)]["id"]
        state = self.repo.get_thread_state(thread)
        assert state is not None
        return state

    @property
    def cart(self) -> list[tuple[str, int]]:
        return [(ln["name"], ln["qty"]) for ln in self.state.context.get("order", [])]

    @property
    def order(self) -> Any:
        return self.state.context.get(CTX_ORDER_RECORD)

    async def adds_a_pizza(self) -> None:
        await self.says("hola")
        await self.taps("ver_menu")
        await self.taps("prod:p1", "list_reply")
        assert self.state.node_id == "agregado"

    async def confirms(self) -> None:
        await self.adds_a_pizza()
        await self.taps("ver_pedido")
        await self.taps("confirm")
        assert self.state.node_id == "direccion"


def _bodies(sent: list[dict[str, Any]]) -> list[str]:
    return [p["text"]["body"] if "text" in p else p["interactive"]["body"]["text"] for p in sent]


def _asked_to_review(chat: Chat, sent: list[dict[str, Any]]) -> None:
    """One message: the notice over the summary, the order open and not confirmed."""
    (body,) = _bodies(sent)
    assert body.startswith(f"{NOTICE}\n\n1 x Pizza — $9\u00a0USD\n\nTotal: $9\u00a0USD")
    assert chat.state.node_id == "resumen" and chat.state.paused_at is None
    assert chat.cart == [("Pizza", 1)] and "order_confirmed" not in chat.state.context
    assert chat.order is None and "collected" not in chat.state.context


async def _fills_the_form(chat: Chat, sent: list[dict[str, Any]]) -> None:
    (form,) = sent
    token = form["interactive"]["action"]["parameters"]["flow_token"]
    await chat.deliver(**{**copy.deepcopy(_value(token=token)["messages"][0]), "id": "wamid.form"})


@pytest.mark.parametrize("door", ["ver_menu", "pedir"])
async def test_replace_takes_the_order_with_the_form(door: str) -> None:
    chat = Chat(upgrade(STARTER, "replace", find_doors(STARTER).recognised)[0])
    await chat.says("hola")
    sent = await (chat.taps(door) if door == "ver_menu" else chat.says(door))
    await _fills_the_form(chat, sent)
    assert chat.order["source"] == "flow" and chat.state.paused_at is not None


async def test_both_takes_the_order_either_way() -> None:
    menu, _ = upgrade(STARTER, "both", find_doors(STARTER).recognised)
    form, order_list = (o.id for o in menu.nodes[CHOICE].options)

    by_form = Chat(menu)
    await by_form.says("pedir")
    await _fills_the_form(by_form, await by_form.taps(form))
    assert by_form.order["source"] == "flow"

    by_list = Chat(menu)
    await by_list.says("hola")
    for tap in ("ver_menu", order_list, "prod:p1", "ver_pedido", "confirm"):
        await by_list.taps(tap)
    await by_list.says("Calle 5 #12")
    assert by_list.order["items"][0]["name"] == "Pizza"
    assert by_list.order["collected"]["direccion"] == "Calle 5 #12"


@pytest.mark.parametrize("mode", ["replace", "both"])
async def test_an_order_waiting_for_its_address_survives_the_publish(mode: Any) -> None:
    chat = Chat(STARTER)
    await chat.confirms()
    chat.publish(upgrade(STARTER, mode, find_doors(STARTER).recognised)[0])
    await chat.says("Calle 5 #12")
    assert chat.order["items"][0]["name"] == "Pizza"
    assert chat.order["collected"]["direccion"] == "Calle 5 #12"
    assert chat.state.menu_version_id == chat.live


async def test_an_order_waiting_for_its_payment_survives_the_publish() -> None:
    chat = Chat(STARTER, MOVIL)
    await chat.confirms()
    await chat.says("Calle 5 #12")
    assert chat.state.node_id == PAYMENT_NODE_ID and chat.order is None
    # Even to a menu without the step the order was going to end at.
    chat.publish(_person_menu())
    await chat.taps("pay:m1")
    assert chat.order["items"][0]["name"] == "Pizza"
    assert chat.reads == []  # the payment step is the engine's: nothing to compare


async def test_a_summary_waiting_for_confirmar_is_confirmed_by_that_tap_only() -> None:
    chat = Chat(STARTER)
    await chat.adds_a_pizza()
    await chat.taps("ver_pedido")
    chat.publish(upgrade(STARTER, "replace", find_doors(STARTER).recognised)[0])
    await chat.taps("confirm")
    assert chat.state.node_id == "direccion" and chat.state.context["order_confirmed"] is True


def _asks_a_phone(data: dict[str, Any]) -> None:
    data["nodes"]["direccion"].update(field="telefono", prompt="¿Cuál es tu teléfono?")


def _no_address(data: dict[str, Any]) -> None:
    del data["nodes"]["direccion"]
    data["nodes"]["resumen"]["confirm_next"] = "pedido_confirmado"


def _another_kind(data: dict[str, Any]) -> None:
    _no_address(data)
    data["nodes"]["direccion"] = {
        "kind": "buttons",
        "body": "¿Cómo lo recibes?",
        "options": [{"id": "calle", "label": "Calle 5 #12", "next": "cancelado"}],
    }


def _another_prompt(data: dict[str, Any]) -> None:
    data["nodes"]["direccion"]["prompt"] = "¿A nombre de quién va el pedido?"


def _address_before(leads_to: str) -> Callable[[dict[str, Any]], None]:
    """The same question, now asked before the list: after it nothing is handed over."""

    def change(data: dict[str, Any]) -> None:
        data["nodes"]["resumen"]["confirm_next"] = "pedido_confirmado"
        data["nodes"]["direccion"]["next"] = leads_to
        data["nodes"]["inicio"]["options"][0]["next"] = "direccion"

    return change


@pytest.mark.parametrize(
    "change",
    [
        _asks_a_phone,
        _no_address,
        _another_kind,
        _another_prompt,
        _address_before("productos"),
        _address_before("horario"),
    ],
)
async def test_a_question_that_changed_shows_the_order_for_review(change: Any) -> None:
    chat = Chat(STARTER)
    await chat.confirms()
    chat.publish(_menu(change))
    _asked_to_review(chat, await chat.says("Calle 5 #12"))
    # …once: from here on the new menu goes on as always, up to the recorded order.
    sent = await chat.taps("confirm")
    assert NOTICE not in "".join(_bodies(sent))
    if chat.state.node_id == "direccion":
        await chat.says("0414 1234567")
    assert [i["name"] for i in chat.order["items"]] == ["Pizza"]


def _yes_no(prompt: str, yes: str, no: str) -> Callable[[dict[str, Any]], None]:
    def change(data: dict[str, Any]) -> None:
        data["nodes"]["direccion"].update(
            field="domicilio", validation="yes_no", prompt=prompt, yes_label=yes, no_label=no
        )

    return change


@pytest.mark.parametrize(
    "after",
    [("¿Pasas a buscarlo?", "Sí", "No"), ("¿Te lo llevamos?", "No, paso yo", "Sí, tráelo")],
    ids=["another question", "swapped labels"],
)
async def test_a_yes_never_answers_another_question(after: tuple[str, str, str]) -> None:
    chat = Chat(_menu(_yes_no("¿Te lo llevamos?", "Sí", "No")))
    await chat.confirms()
    chat.publish(_menu(_yes_no(*after)))
    _asked_to_review(chat, await chat.taps("yes"))


async def test_what_is_added_after_the_publish_is_not_recorded_until_confirmed() -> None:
    chat = Chat(STARTER)
    await chat.confirms()
    chat.publish(_menu(_no_address))
    await chat.says("Calle 5 #12")
    await chat.taps("add_more")
    await chat.taps("prod:p2", "list_reply")
    await chat.says("quiero hablar con una persona")
    assert chat.state.paused_at is not None and chat.order is None
    assert chat.cart == [("Pizza", 1), ("Jugo", 1)]


@pytest.mark.parametrize("how", ["quiero hablar con una persona", "ayuda", "tap"])
async def test_asking_for_a_person_wins_over_the_review(how: str) -> None:
    chat = Chat(STARTER)
    await chat.confirms()
    chat.publish(_menu(_asks_a_phone))
    sent = await (chat.taps("persona", "list_reply") if how == "tap" else chat.says(how))
    assert NOTICE not in "".join(_bodies(sent))
    assert chat.state.paused_at is not None and chat.order is None
    summary = chat.state.context[CTX_HANDOFF]["summary"]
    assert summary["order_confirmed"] is False and summary["order"][0]["name"] == "Pizza"
    assert "menu_changed" not in chat.state.context


async def test_an_opt_out_and_a_payment_tap_win_and_the_review_comes_next() -> None:
    chat = Chat(STARTER, MOVIL)
    await chat.confirms()

    def change(data: dict[str, Any]) -> None:
        _asks_a_phone(data)
        data["nodes"]["pagos"]["offers_payment_data"] = True

    chat.publish(_menu(change))
    assert await chat.says("BAJA") == []
    (card,) = await chat.taps("ipay:m1")
    assert card["text"]["body"].startswith("Banco 0102")
    _asked_to_review(chat, await chat.says("Calle 5 #12"))


async def test_an_expired_order_gets_its_own_notice_only() -> None:
    chat = Chat(STARTER)
    await chat.confirms()
    chat.publish(_menu(_asks_a_phone))
    chat.now += timedelta(hours=7)
    text = "\n".join(_bodies(await chat.says("Calle 5 #12")))
    assert "Tu pedido anterior se cerró" in text and "Actualizamos el menú" not in text
    assert chat.state.node_id == "inicio" and chat.cart == []


async def test_an_order_the_catalog_emptied_gets_no_review() -> None:
    chat = Chat(STARTER)
    await chat.confirms()
    chat.publish(_menu(_asks_a_phone))
    chat.catalog = (JUICE,)
    text = "\n".join(_bodies(await chat.says("Calle 5 #12")))
    assert "Actualizamos el menú" not in text
    assert chat.state.node_id == "inicio" and "menu_changed" not in chat.state.context


async def test_a_menu_with_no_summary_hands_the_order_to_a_person() -> None:
    chat = Chat(STARTER)
    await chat.confirms()
    chat.publish(_person_menu())
    (body,) = _bodies(await chat.says("Calle 5 #12"))
    assert body == (
        "Actualizamos el menú y tu pedido sigue guardado:\n"
        "1 x Pizza — $9\u00a0USD\n\nYa te escriben."
    )
    assert chat.state.paused_at is not None and chat.order is None
    summary = chat.state.context[CTX_HANDOFF]["summary"]
    assert summary["order_confirmed"] is False and summary["order"][0]["name"] == "Pizza"


async def test_a_typed_number_never_picks_an_option_the_customer_did_not_see() -> None:
    def cancel_first(data: dict[str, Any]) -> None:
        data["nodes"]["inicio"]["options"].reverse()
        data["nodes"]["agregado"]["options"].reverse()

    chat = Chat(STARTER)
    await chat.adds_a_pizza()
    await chat.says("hola")  # the cart is open and the greeting's buttons are on screen
    chat.publish(_menu(cancel_first))
    _asked_to_review(chat, await chat.says("1"))


async def test_a_removed_option_is_never_followed() -> None:
    def no_summary_button(data: dict[str, Any]) -> None:
        data["nodes"]["agregado"]["options"].pop(1)

    chat = Chat(STARTER)
    await chat.adds_a_pizza()
    chat.publish(_menu(no_summary_button))
    _asked_to_review(chat, await chat.taps("ver_pedido"))


async def test_the_quantity_typed_after_a_pick_survives_the_publish() -> None:
    chat = Chat(STARTER)
    await chat.adds_a_pizza()
    chat.publish(upgrade(STARTER, "replace", find_doors(STARTER).recognised)[0])
    await chat.says("3")
    assert chat.state.node_id == "agregado"
    assert chat.state.context["order"][0]["qty"] == 3


async def test_without_an_order_a_publish_starts_over_as_before() -> None:
    chat = Chat(STARTER)
    await chat.says("hola")
    await chat.taps("mas_preguntas")
    assert chat.state.node_id == "mas_preguntas"
    chat.publish(STARTER)
    await chat.says("no sé")
    assert chat.state.node_id == "inicio" and chat.state.attempts == 0
    assert chat.reads == []


async def test_a_version_that_cannot_be_read_starts_over() -> None:
    chat = Chat(STARTER)
    await chat.confirms()
    chat.versions.clear()
    chat.publish(STARTER)
    _asked_to_review(chat, await chat.says("Calle 5 #12"))


# --- an open order and the form ----------------------------------------------------------------


@pytest.mark.parametrize("mode", ["replace", "both"])
@pytest.mark.parametrize("way", ["button", "keyword", "command", "ice_breaker"])
async def test_the_form_waits_for_the_open_order(mode: Any, way: str) -> None:
    def shortcuts(data: dict[str, Any]) -> None:
        data["entry"]["commands"] = [{"name": "orden", "hint": "Pide", "node": "productos"}]
        data["entry"]["ice_breakers"] = [{"text": "Quiero pedir", "node": "productos"}]

    menu = _menu(shortcuts)
    chat = Chat(upgrade(menu, mode, find_doors(menu).recognised)[0])

    async def to_the_form() -> list[dict[str, Any]]:
        if way == "button":
            await chat.says("hola")
            sent = await chat.taps("ver_menu")
        else:
            words = {"keyword": "pedir", "command": "/orden", "ice_breaker": "Quiero pedir"}
            sent = await chat.says(words[way])
        return sent if mode == "replace" else await chat.taps("llenar-formulario-1")

    await chat.says("hola")
    await chat.taps("prod:p1", "list_reply")  # from the list of an earlier message
    (body,) = _bodies(await to_the_form())
    assert body.startswith(f"{OPEN_ORDER}\n\n1 x Pizza") and chat.state.node_id == "resumen"

    # «Agregar más» still leads to the list, and back to the summary: no loop.
    await chat.taps("add_more")
    assert chat.state.node_id == "productos"
    await chat.taps("prod:p2", "list_reply")
    await chat.taps("ver_pedido")
    assert chat.state.node_id == "resumen" and chat.cart == [("Pizza", 1), ("Jugo", 1)]

    await chat.taps("cancel")
    assert chat.cart == []
    (form,) = await to_the_form()
    assert form["interactive"]["type"] == "flow"


async def test_add_more_through_the_greeting_leads_to_the_list_after_the_upgrade() -> None:
    def change(data: dict[str, Any]) -> None:
        data["nodes"]["resumen"]["add_more_next"] = "inicio"

    menu = _menu(change)
    result, changes = upgrade(menu, "replace", find_doors(menu).recognised)
    assert result.nodes["resumen"].add_more_next == "productos"
    moved = changes.doors[-1]
    assert (moved.door.kind, moved.door.step, moved.door.label, moved.before, moved.after) == (
        "add_more",
        "resumen",
        "Agregar más",
        "inicio",
        "productos",
    )
    assert upgrade(result, "replace", ())[0] == result
    both, changes = upgrade(menu, "both", find_doors(menu).recognised)
    assert both.nodes["resumen"].add_more_next == "inicio"  # the question offers the list
    assert "add_more" not in {c.door.kind for c in changes.doors}

    chat = Chat(result)
    await chat.says("hola")
    await chat.taps("prod:p1", "list_reply")
    await chat.says("pedir")
    await chat.taps("add_more")
    assert chat.state.node_id == "productos"


async def test_one_notice_when_the_open_order_changed_price() -> None:
    chat = Chat(upgrade(STARTER, "replace", find_doors(STARTER).recognised)[0])
    await chat.says("hola")
    await chat.taps("prod:p1", "list_reply")
    chat.catalog = (replace(PIZZA, price_amount=Decimal("10")), JUICE)
    (body,) = _bodies(await chat.says("pedir"))
    assert "«Pizza»" in body and OPEN_ORDER not in body


async def test_add_more_that_leads_to_the_form_sends_it() -> None:
    def change(data: dict[str, Any]) -> None:
        data["nodes"][FORM] = {"kind": "flow", "body": "Pide aquí.", "cta": "Pedir"}
        data["nodes"]["resumen"]["add_more_next"] = FORM

    chat = Chat(_menu(change))
    await chat.adds_a_pizza()
    await chat.taps("ver_pedido")
    for _ in range(2):  # from the summary, then from the same summary left behind
        (form,) = await chat.taps("add_more")
        assert form["interactive"]["type"] == "flow" and chat.cart == [("Pizza", 1)]


async def test_a_menu_with_no_summary_sends_the_form() -> None:
    menu, _ = upgrade(_person_menu(), "replace", find_doors(_person_menu()).doors[:1])
    state = ThreadMenuState(node_id="inicio", context={"order": [LINE]})
    result = step(menu, state, Inbound.button_reply("pedir"))
    assert result.state.node_id == FORM


async def _form_with_a_cart(chat: Chat) -> None:
    """The form is already in the chat when the customer builds an order in the menu."""
    await chat.says("hola")
    sent = await chat.taps("ver_menu")
    await chat.taps("prod:p1", "list_reply")
    await chat.says("sin cebolla")
    await _fills_the_form(chat, sent)


async def test_a_form_sent_with_an_open_order_tells_the_person_about_it() -> None:
    chat = Chat(upgrade(STARTER, "replace", find_doors(STARTER).recognised)[0], MOVIL)
    await _form_with_a_cart(chat)
    order = read_order(chat.state.context)
    assert order is not None and order.is_flow
    assert "Pizza" not in [ln.name for ln in order.lines]  # never an item: no total counts it
    assert order.total == 0
    assert order.collected["carrito_sin_confirmar"] == {
        "key": "carrito_sin_confirmar",
        "label": "Pregúntale si también quiere esto, que dejó pendiente",
        "value": "1 × Pizza · Nota: sin cebolla",
    }
    handoff = chat.state.context[CTX_HANDOFF]["summary"]
    assert handoff["unfinished_cart"] == "1 × Pizza · Nota: sin cebolla"
    assert chat.cart == [] and "order_note" not in chat.state.context
    (card,) = await chat.taps(f"{flow_payment_prefix('wamid.form')}m1")
    assert "Pizza" not in json.dumps(card)


async def test_a_form_that_cannot_be_read_keeps_the_open_order() -> None:
    chat = Chat(upgrade(STARTER, "replace", find_doors(STARTER).recognised)[0])
    await chat.says("hola")
    (form,) = await chat.taps("ver_menu")
    token = form["interactive"]["action"]["parameters"]["flow_token"]
    await chat.taps("prod:p1", "list_reply")
    reply = {"flow_token": token, "notas": "hola"}
    nfm = {"name": "flow", "body": "Sent", "response_json": json.dumps(reply)}
    await chat.deliver(type="interactive", interactive={"type": "nfm_reply", "nfm_reply": nfm})
    assert chat.order is None and chat.state.paused_at is not None
    assert chat.cart == [("Pizza", 1)]
    assert chat.state.context[CTX_HANDOFF]["summary"]["unfinished_cart"] == "1 × Pizza"


async def test_an_expired_order_is_not_told_with_the_form() -> None:
    chat = Chat(upgrade(STARTER, "replace", find_doors(STARTER).recognised)[0])
    await chat.says("hola")
    sent = await chat.taps("ver_menu")
    await chat.taps("prod:p1", "list_reply")
    chat.now += timedelta(hours=7)
    await _fills_the_form(chat, sent)
    assert "carrito_sin_confirmar" not in chat.order["collected"] and chat.cart == []


def test_the_step_left_behind_still_answers_an_old_message() -> None:
    menu, _ = upgrade(STARTER, "replace", find_doors(STARTER).recognised)
    result = step(menu, ThreadMenuState(), Inbound.list_reply("prod:p1"), catalog=(PIZZA,))
    assert result.state.node_id == "agregado" and result.state.order == [LINE]


def test_the_example_menu_upgrades_too() -> None:
    """Another shape: a list as the first step's answer, ice breakers and commands."""
    found = find_doors(BIANKI_DEMO_MENU)
    result, changes = upgrade(BIANKI_DEMO_MENU, "replace", found.recognised or found.doors)
    assert "productos" not in reachable_nodes(result)
    assert {c.door for c in changes.doors} == set(found.doors)
    json.dumps(result.model_dump(mode="json"))
    assert PAYMENT_ANSWER_NODE_ID not in result.nodes and changes.payment_data == "not_found"
