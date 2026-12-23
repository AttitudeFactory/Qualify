"""m-25396782 — an existing menu, taking orders through the form, offline: which answers
lead to the order list (`find_doors`), what `upgrade` moves and leaves alone, and a chat
that finishes an order in both modes. Then the other half: an open order survives the
publish of another version (`engine.keeps_step`)."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from packages.api.tests.test_whatsapp_flow_reply import CONN, NOW, RESOLVED, TENANT, WA_ID, _value

from qualify_api.webhooks.repository import ClaimedEvent
from qualify_api.whatsapp.flow_token import SECRET_ENV
from qualify_api.whatsapp.flows import OrderFlowRef
from qualify_api.whatsapp.handler import whatsapp_messages_handler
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
from qualify_api.whatsapp.orders import CTX_ORDER_RECORD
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
        ("Elegir del menú", "productos"),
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
LINE = {"product_id": "p1", "name": "Pizza", "qty": 1, "price": "9", "currency": "USD"}


@pytest.fixture(autouse=True)
def _secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SECRET_ENV, "x" * 48)


class Chat:
    """One customer and the number's versions; `publish` puts another one live."""

    def __init__(self, menu: MenuDefinition, *methods: PaymentOption) -> None:
        self.repo = MemoryWhatsAppInboxRepository()
        self.versions: dict[UUID, MenuDefinition] = {}
        self.reads: list[UUID] = []
        self.publish(menu)
        self.sent = 0

        def version_loader(version_id: UUID) -> MenuDefinition | None:
            self.reads.append(version_id)
            return self.versions.get(version_id)

        self.handle = whatsapp_messages_handler(
            resolve=lambda _: RESOLVED,
            repo=self.repo,
            menu_loader=lambda _: (self.versions[self.live], self.live),
            menu_version_loader=version_loader,
            catalog_loader=lambda _: (PIZZA,),
            payment_loader=lambda _: methods,
            flow_loader=lambda _: FLOW,
            clock=lambda: NOW,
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


@pytest.mark.parametrize("change", [_asks_a_phone, _no_address, _another_kind])
async def test_a_question_that_changed_starts_over_with_the_order_kept(change: Any) -> None:
    chat = Chat(STARTER)
    await chat.confirms()
    chat.publish(_menu(change))
    await chat.says("Calle 5 #12")
    assert chat.state.node_id == "inicio" and chat.state.paused_at is None
    assert chat.order is None and "collected" not in chat.state.context  # nothing misfiled
    assert [ln["name"] for ln in chat.state.context["order"]] == ["Pizza"]


async def test_a_typed_number_never_picks_an_option_the_customer_did_not_see() -> None:
    def cancel_first(data: dict[str, Any]) -> None:
        data["nodes"]["inicio"]["options"].reverse()
        data["nodes"]["agregado"]["options"].reverse()

    chat = Chat(STARTER)
    await chat.adds_a_pizza()
    await chat.says("hola")  # the cart is open and the greeting's buttons are on screen
    chat.publish(_menu(cancel_first))
    await chat.says("1")
    assert chat.state.node_id == "inicio"
    assert [ln["name"] for ln in chat.state.context["order"]] == ["Pizza"]


async def test_a_removed_option_is_never_followed() -> None:
    def no_summary_button(data: dict[str, Any]) -> None:
        data["nodes"]["agregado"]["options"].pop(1)

    chat = Chat(STARTER)
    await chat.adds_a_pizza()
    chat.publish(_menu(no_summary_button))
    await chat.taps("ver_pedido")
    assert chat.state.node_id == "inicio" and chat.order is None
    assert [ln["name"] for ln in chat.state.context["order"]] == ["Pizza"]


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
    await chat.says("Calle 5 #12")
    assert chat.state.node_id == "inicio" and chat.order is None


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
