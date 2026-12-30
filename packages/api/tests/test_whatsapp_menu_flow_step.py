"""m-25362556: the menu's «Formulario de pedido» step — offline.

Pins: the `flow` node's limits; the engine emits `SendFlow` and waits there (typed text
sends the form again, then a person); the handler turns it into the number's published
Flow with a token for THIS tenant, Flow and thread, and that very token's reply becomes
the order and goes to a person (the step's one, fixed edge); no sendable Flow → a person;
a menu with the step is not published while the business has no Flow.
"""

from __future__ import annotations

import copy
import json
from typing import Any
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from qualify_api.webhooks.repository import ClaimedEvent
from qualify_api.whatsapp import flow_endpoint
from qualify_api.whatsapp.flow_token import SECRET_ENV, verify_flow_token
from qualify_api.whatsapp.flows import OrderFlowRef
from qualify_api.whatsapp.handler import (
    CTX_HANDOFF,
    FLOW_HANDOFF_REASON,
    FLOW_UNAVAILABLE_MESSAGE,
    FLOW_UNAVAILABLE_REASON,
    LIVE_CHOICE_BODY,
    LIVE_FORM_BODY,
    PublishedMenu,
    whatsapp_messages_handler,
)
from qualify_api.whatsapp.menus import MemoryMenuRepository, MenuNeedsOrderFlow
from qualify_api.whatsapp.menus.engine import (
    FLOW_HELP_LINE,
    Handoff,
    Inbound,
    SendFlow,
    ThreadMenuState,
    render_node,
    step,
)
from qualify_api.whatsapp.menus.order_form_upgrade import CHOICE_BODY, FORM_BODY
from qualify_api.whatsapp.menus.schema import MenuDefinition
from qualify_api.whatsapp.orders import CTX_ORDER_RECORD
from qualify_api.whatsapp.repository import MemoryWhatsAppInboxRepository

from .test_whatsapp_flow_reply import (
    CONN,
    NOW,
    RESOLVED,
    TENANT,
    WA_ID,
    _value,
)

FLOW_ROW = UUID("d0000000-0000-4000-8000-000025362556")
META_FLOW_ID = "1234567890"


def _definition(**flow: Any) -> dict[str, Any]:
    node = {"kind": "flow", "body": "Llena tu pedido aquí.", "cta": "Hacer pedido", **flow}
    return {
        "entry": {"keywords": {"menu": "inicio"}},
        "nodes": {
            "inicio": {
                "kind": "buttons",
                "body": "¿Qué quieres hacer?",
                "options": [{"id": "pedir", "label": "Hacer un pedido", "next": "pedido"}],
            },
            "pedido": node,
        },
        "start_node": "inicio",
    }


MENU = MenuDefinition.model_validate(_definition())


# --- schema ---------------------------------------------------------------------------------


def test_a_flow_node_validates_and_marks_the_menu() -> None:
    assert MENU.uses_order_flow()
    assert not MenuDefinition.model_validate(
        {"nodes": {"hi": {"kind": "text", "body": "Hola"}}, "start_node": "hi"}
    ).uses_order_flow()


@pytest.mark.parametrize(
    "flow",
    [
        {"cta": "x" * 31},  # Meta's flow_cta limit is 30
        {"cta": "Pedir 🍔"},
        {"cta": ""},
        {"body": "x" * 1025},
        {"footer": "x" * 61},
        {"next": "inicio"},  # terminal: no edge to declare
    ],
)
def test_flow_node_limits(flow: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        MenuDefinition.model_validate(_definition(**flow))


def test_a_cta_of_exactly_30_is_accepted() -> None:
    MenuDefinition.model_validate(_definition(cta="x" * 30))


# --- engine ---------------------------------------------------------------------------------


def test_reaching_the_step_sends_the_form_and_waits_there() -> None:
    result = step(MENU, ThreadMenuState(node_id="inicio"), Inbound.button_reply("pedir"))
    assert result.actions == [SendFlow(body="Llena tu pedido aquí.", cta="Hacer pedido")]
    assert result.state.node_id == "pedido" and not result.handed_off


def test_typed_text_at_the_step_sends_the_form_again_then_a_person() -> None:
    state = ThreadMenuState(node_id="pedido")
    first = step(MENU, state, Inbound.text("quiero dos arepas"))
    (send,) = first.actions
    assert isinstance(send, SendFlow)
    assert send.body == f"{FLOW_HELP_LINE}\n\nLlena tu pedido aquí." and send.cta == "Hacer pedido"
    assert first.state.node_id == "pedido" and first.state.attempts == 1
    second = step(MENU, first.state, Inbound.text("hola?"))
    third = step(MENU, second.state, Inbound.text("???"))
    assert third.handed_off and any(isinstance(a, Handoff) for a in third.actions)


@pytest.mark.parametrize(
    "told", [flow_endpoint.FORM_CLOSED, flow_endpoint._NO_PRODUCTS], ids=["closed", "empty"]
)
def test_the_words_the_form_names_reach_a_person_from_the_step(told: str) -> None:
    # m-25397971: this menu declares no «persona» keyword.
    words = told.split("«")[1].split("»")[0]
    result = step(MENU, ThreadMenuState(node_id="pedido"), Inbound.text(words))
    assert result.handed_off and result.state.paused


def test_a_keyword_still_leaves_the_step() -> None:
    result = step(MENU, ThreadMenuState(node_id="pedido"), Inbound.text("menu"))
    assert result.state.node_id == "inicio"


def test_the_preview_renders_the_form() -> None:
    result = render_node(MENU, "pedido", ThreadMenuState())
    assert result.actions == [SendFlow(body="Llena tu pedido aquí.", cta="Hacer pedido")]


# --- handler --------------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SECRET_ENV, "x" * 48)


class _World:
    def __init__(self, flow: OrderFlowRef | None, menu: MenuDefinition = MENU) -> None:
        self.repo = MemoryWhatsAppInboxRepository()
        self.flow_calls = 0

        def flow_loader(phone_row_id: UUID) -> OrderFlowRef | None:
            self.flow_calls += 1
            return flow

        self.handle = whatsapp_messages_handler(
            resolve=lambda pn: RESOLVED,
            repo=self.repo,
            menu_loader=lambda _: PublishedMenu(menu, version_id=None),
            flow_loader=flow_loader,
            clock=lambda: NOW,
        )

    async def deliver(self, message: dict[str, Any]) -> None:
        value = _value()
        value["messages"][0] = message
        await self.handle(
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

    def thread_id(self) -> UUID:
        return self.repo.threads[(CONN, "whatsapp", WA_ID)]["id"]

    def context(self) -> dict[str, Any]:
        state = self.repo.get_thread_state(self.thread_id())
        assert state is not None
        return state.context


def _text(body: str, wamid: str) -> dict[str, Any]:
    return {
        "from": WA_ID,
        "id": wamid,
        "timestamp": "1750096300",
        "type": "text",
        "text": {"body": body},
    }


def _tap(reply_id: str, wamid: str) -> dict[str, Any]:
    return {
        "from": WA_ID,
        "id": wamid,
        "timestamp": "1750096301",
        "type": "interactive",
        "interactive": {"type": "button_reply", "button_reply": {"id": reply_id, "title": "x"}},
    }


async def _at_the_form(world: _World) -> dict[str, Any]:
    await world.deliver(_text("hola", "wamid.1"))
    world.repo.outbox.clear()
    await world.deliver(_tap("pedir", "wamid.2"))
    (row,) = world.repo.outbox
    return row


async def test_the_step_sends_the_published_flow_with_a_token_for_this_chat() -> None:
    world = _World(OrderFlowRef(id=FLOW_ROW, tenant_id=TENANT, meta_flow_id=META_FLOW_ID))
    row = await _at_the_form(world)

    assert row["kind"] == "automation"
    interactive = row["payload"]["interactive"]
    assert interactive["type"] == "flow"
    assert interactive["body"] == {"text": "Llena tu pedido aquí."}
    params = interactive["action"]["parameters"]
    assert (params["flow_id"], params["flow_cta"], params["mode"]) == (
        META_FLOW_ID,
        "Hacer pedido",
        "published",
    )
    claims = verify_flow_token(params["flow_token"])
    assert claims is not None
    assert (claims.tenant_id, claims.flow_id, claims.thread_id) == (
        TENANT,
        FLOW_ROW,
        world.thread_id(),
    )
    assert world.flow_calls == 1  # read only when the form is sent
    state = world.repo.get_thread_state(world.thread_id())
    assert state is not None and state.node_id == "pedido" and state.paused_at is None

    # The step's one edge: the form's answer, with that token, is the order and a person.
    reply = copy.deepcopy(_value(token=params["flow_token"])["messages"][0])
    world.repo.outbox.clear()
    await world.deliver(reply)
    assert world.context()[CTX_HANDOFF]["reason"] == FLOW_HANDOFF_REASON
    assert world.context()[CTX_ORDER_RECORD]["flow_id"] == str(FLOW_ROW)
    assert world.repo.outbox == []


@pytest.mark.parametrize(("live", "action"), [(False, "navigate"), (True, "data_exchange")])
async def test_a_live_form_opens_through_its_endpoint(live: bool, action: str) -> None:
    world = _World(OrderFlowRef(FLOW_ROW, TENANT, META_FLOW_ID, live=live))
    row = await _at_the_form(world)
    params = row["payload"]["interactive"]["action"]["parameters"]
    assert params["flow_action"] == action and "flow_action_payload" not in params


def _ours(choice: str, form: str) -> MenuDefinition:
    data = _definition(body=form)
    data["nodes"]["inicio"]["body"] = choice
    return MenuDefinition.model_validate(data)


@pytest.mark.parametrize("live", [False, True])
async def test_only_a_live_form_changes_our_own_texts(live: bool) -> None:
    flow = OrderFlowRef(FLOW_ROW, TENANT, META_FLOW_ID, live=live)
    world = _World(flow, _ours(CHOICE_BODY, FORM_BODY))
    await world.deliver(_text("hola", "wamid.1"))
    await world.deliver(_tap("pedir", "wamid.2"))
    await world.deliver(_text("dos arepas", "wamid.3"))  # the form again, behind a help line

    choice, form, again = (r["payload"]["interactive"]["body"]["text"] for r in world.repo.outbox)
    assert choice == (LIVE_CHOICE_BODY if live else CHOICE_BODY)
    assert form == (LIVE_FORM_BODY if live else FORM_BODY)
    assert again == f"{FLOW_HELP_LINE}\n\n{form}"


async def test_an_owners_own_texts_are_left_alone_and_read_no_flow() -> None:
    flow = OrderFlowRef(FLOW_ROW, TENANT, META_FLOW_ID, live=True)
    world = _World(flow, _ours("¿Qué se te antoja?", "Llena tu pedido aquí."))
    await world.deliver(_text("hola", "wamid.1"))
    assert world.flow_calls == 0
    await world.deliver(_tap("pedir", "wamid.2"))

    bodies = [r["payload"]["interactive"]["body"]["text"] for r in world.repo.outbox]
    assert bodies == ["¿Qué se te antoja?", "Llena tu pedido aquí."]


async def test_no_sendable_flow_hands_the_chat_to_a_person() -> None:
    world = _World(None)
    row = await _at_the_form(world)

    assert row["payload"]["text"]["body"] == FLOW_UNAVAILABLE_MESSAGE
    state = world.repo.get_thread_state(world.thread_id())
    assert state is not None and state.paused_at is not None and state.node_id is None
    assert state.context[CTX_HANDOFF]["reason"] == FLOW_UNAVAILABLE_REASON
    json.dumps(state.context)  # still storable as jsonb


async def test_no_signing_secret_hands_the_chat_to_a_person(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(SECRET_ENV)
    world = _World(OrderFlowRef(id=FLOW_ROW, tenant_id=TENANT, meta_flow_id=META_FLOW_ID))
    row = await _at_the_form(world)
    assert row["payload"]["text"]["body"] == FLOW_UNAVAILABLE_MESSAGE


# --- publish guard --------------------------------------------------------------------------


def test_a_menu_with_the_step_is_not_published_without_a_flow() -> None:
    phone = uuid4()
    repo = MemoryMenuRepository()
    menu = repo.create_menu(tenant_id=TENANT, phone_number_row_id=phone, name="Principal")
    version = repo.save_version(
        tenant_id=TENANT, menu_id=menu.id, definition=MENU, expected_latest=None
    )

    with pytest.raises(MenuNeedsOrderFlow) as refused:
        repo.publish_version(tenant_id=TENANT, menu_id=menu.id, version_id=version.id, user_id=None)
    assert refused.value.message == (
        "Para publicar este menú, tu formulario de pedido tiene que estar funcionando. Abre el "
        "paso «Formulario de pedido» para ver qué falta, o quita ese paso."
    )
    assert repo.get_menu(tenant_id=TENANT, menu_id=menu.id).published_version_id is None

    ready = MemoryMenuRepository(order_flow=lambda phone_row_id: phone_row_id == phone)
    menu = ready.create_menu(tenant_id=TENANT, phone_number_row_id=phone, name="Principal")
    version = ready.save_version(
        tenant_id=TENANT, menu_id=menu.id, definition=MENU, expected_latest=None
    )
    published = ready.publish_version(
        tenant_id=TENANT, menu_id=menu.id, version_id=version.id, user_id=None
    )
    assert published.published_version_id == version.id
