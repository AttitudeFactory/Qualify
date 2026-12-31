"""m-24848535 — the expired chat's approved-message picker in `WhatsAppChatsState`.

The synchronous parts (applying the service's options, picking, typing values,
«Pedirle que acepte») and, with the tenant and login stubbed, a lost «Enviar»
(m-25453522) over the real gateway and `TemplateReplyService` with the memory
repositories. The service rules themselves are pinned offline in
`packages/api/tests/test_whatsapp_template_reply.py`.
"""

from __future__ import annotations

import asyncio
import dataclasses
import threading
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_api.whatsapp.template_reply import (
    Permission,
    TemplateOption,
    TemplateReplyOptions,
    TemplateVariable,
)
from reflex.istate.data import RouterData

from . import whatsapp_chats_state as state_module
from .reply_box_vm import UNCONFIRMED_NOTICE
from .test_conversations_templates_state import _drain
from .test_whatsapp_chats_provider import NUMBER, TENANT, USER, World, _template_world
from .whatsapp_chats_state import WhatsAppChatsState
from .whatsapp_chats_vm import (
    ALREADY_QUEUED_NOTICE,
    EMPTY_THREAD,
    SEND_AGAIN_LABEL,
    SEND_LABEL,
    TEMPLATE_FILL_HINT,
    TEMPLATE_PICK_HINT,
)

FOLLOWUP = uuid4()
ASK = uuid4()


def _option(template_id: UUID, name: str, *, consent: bool = False) -> TemplateOption:
    variables = [TemplateVariable("body", "1", False)]
    return TemplateOption(
        template_id=template_id,
        name=name,
        language="es",
        category="utility",
        preview="Hola Ana",
        variables=variables,
        prefill={"body:1": "Ana"},
        is_consent_request=consent,
        components=[{"type": "BODY", "text": "Hola {{1}}"}],
    )


def _options(*, with_ask: bool) -> TemplateReplyOptions:
    followup = _option(FOLLOWUP, "seguimiento_pedido")
    ask = _option(ASK, "pedir_permiso_promos", consent=True)
    listed = [followup, ask] if with_ask else [followup]
    return TemplateReplyOptions(
        thread_id=uuid4(),
        permission=Permission.CHAT,
        options=listed,
        promotions_blocked=True,
        consent_request=ask if with_ask else None,
        has_followups=True,
    )


def test_options_render_choices_and_the_consent_button_only_when_it_exists() -> None:
    state = WhatsAppChatsState()
    state._apply_template_options(_options(with_ask=False))
    assert [c.title for c in state.tpl_choices] == ["Seguimiento pedido"]
    assert state.tpl_promotions_blocked is True
    assert state.tpl_consent_id == ""  # no approved message to ask: no button

    state._apply_template_options(_options(with_ask=True))
    assert state.tpl_consent_id == str(ASK)


def test_picking_prefills_and_typing_rerenders_the_preview() -> None:
    state = WhatsAppChatsState()
    state._apply_template_options(_options(with_ask=False))
    assert state.tpl_hint == TEMPLATE_PICK_HINT

    state._choose(str(FOLLOWUP))
    assert state.tpl_selected == str(FOLLOWUP)
    assert state.tpl_preview == "Hola Ana"
    assert state._tpl_request_key != ""
    assert state.can_send_template is True

    state._tpl_values = {"body:1": ""}
    state._render_template_choice()
    assert state.can_send_template is False
    assert state.tpl_hint == TEMPLATE_FILL_HINT
    assert state.tpl_preview == "Hola [Dato 1 del mensaje]"


def test_an_id_the_list_does_not_hold_is_ignored() -> None:
    state = WhatsAppChatsState()
    state._apply_template_options(_options(with_ask=False))
    state._choose(str(uuid4()))
    assert state.tpl_selected == ""
    assert state.can_send_template is False


def test_a_new_pick_is_a_new_send_intent() -> None:
    state = WhatsAppChatsState()
    state._apply_template_options(_options(with_ask=True))
    state._choose(str(FOLLOWUP))
    first_key = state._tpl_request_key
    state._choose(str(ASK))  # «Pedirle que acepte» picks it; «Enviar» still sends it
    assert state.tpl_selected == str(ASK)
    assert state._tpl_request_key not in ("", first_key)


def test_choice_cards_show_label_gaps_not_placeholders() -> None:
    option = TemplateOption(
        template_id=FOLLOWUP,
        name="seguimiento_pedido",
        language="es",
        category="utility",
        preview="Hola {{1}}, tu {{2}}",
        variables=[TemplateVariable("body", "1", False), TemplateVariable("body", "2", False)],
        prefill={"body:1": "Ana"},
        is_consent_request=False,
        components=[
            {
                "type": "BODY",
                "text": "Hola {{1}}, tu {{2}}",
                "example": {"body_text": [["Pablo", "pedido 12"]]},
            }
        ],
    )
    state = WhatsAppChatsState()
    state._apply_template_options(
        TemplateReplyOptions(
            thread_id=uuid4(),
            permission=Permission.CHAT,
            options=[option],
            promotions_blocked=True,
            consent_request=None,
            has_followups=True,
        )
    )
    assert state.tpl_choices[0].preview == "Hola Ana, tu [Dato 2 del mensaje]"
    state._choose(str(FOLLOWUP))
    assert "{{" not in state.tpl_preview
    assert [f.example for f in state.tpl_fields] == ["Ejemplo: Pablo", "Ejemplo: pedido 12"]


def test_two_steps_back_keeps_the_choice_and_the_values() -> None:
    state = WhatsAppChatsState()
    state._apply_template_options(_options(with_ask=False))
    assert state.tpl_reviewing is False
    state._choose(str(FOLLOWUP))  # picking moves to step 2 on its own
    assert state.tpl_reviewing is True
    state.set_template_value("body:1", "Luisa")
    key = state._tpl_request_key

    state.back_to_templates()
    assert state.tpl_reviewing is False
    assert state.can_send_template is False  # «Enviar» lives in step 2 only
    assert state.tpl_hint == TEMPLATE_PICK_HINT

    state._choose(str(FOLLOWUP))  # the same message again: values and key intact
    assert state.tpl_reviewing is True
    assert state._tpl_values == {"body:1": "Luisa"}
    assert state._tpl_request_key == key


def test_ask_consent_goes_straight_to_step_two() -> None:
    state = WhatsAppChatsState()
    state._apply_template_options(_options(with_ask=True))
    state.ask_consent()
    assert (state.tpl_selected, state.tpl_reviewing) == (str(ASK), True)


def test_no_permission_hides_the_hint() -> None:
    state = WhatsAppChatsState()
    state._apply_template_options(
        TemplateReplyOptions(
            thread_id=uuid4(),
            permission=Permission.NONE,
            options=[],
            promotions_blocked=False,
            consent_request=None,
            has_followups=False,
        )
    )
    assert state.tpl_no_permission is True
    assert state.tpl_hint == ""
    assert state.can_send_template is False


# --- m-25453522: a lost answer never sends the approved message twice -----------------


class _Chat:
    """A chat with its 24 h window closed, two approved messages, and a gateway whose
    answer to «Enviar» can be lost after it queued."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.world = World()
        add = _template_world(self.world)
        self.plain = str(add("seguimiento_pedido", "utility", "Hola, ¿seguimos con tu pedido?"))
        self.named = str(add("saludo_pedido", "utility", "Hola {{1}}, ¿seguimos?"))
        self.thread = self.world.thread(inbound_ago=timedelta(days=2))
        self.other = self.world.thread(inbound_ago=timedelta(days=2))
        self.lose = False
        queue = self.world.gateway.send_template

        def send(*args: Any) -> UUID:
            item = queue(*args)
            if self.lose:
                self.lose = False
                raise RuntimeError("the answer was lost")
            return item

        monkeypatch.setattr(self.world.gateway, "send_template", send)

        async def tenant(state: object) -> UUID:
            return TENANT

        async def login(state: object) -> None:
            return None

        async def user(state: object, tenant_id: UUID) -> UUID:
            return USER

        monkeypatch.setattr(state_module, "gateway", lambda: self.world.gateway)
        monkeypatch.setattr(WhatsAppChatsState, "_tenant", tenant)
        monkeypatch.setattr(WhatsAppChatsState, "_login", login)
        monkeypatch.setattr(WhatsAppChatsState, "_acting_user", user)
        self.state = WhatsAppChatsState()
        self.state._connection_id = str(NUMBER)
        self.state.thread_row = self._row(self.thread)
        self.state.open_thread_id = str(self.thread)

    def _row(self, thread: UUID) -> Any:
        return dataclasses.replace(
            EMPTY_THREAD, thread_id=str(thread), title="Ana", window_open=False
        )

    def go_to(self, thread: UUID) -> None:
        self.state._change_chat(str(NUMBER), str(thread))
        self.state.thread_row = self._row(thread)

    async def open(self) -> None:
        self.state.open_templates()
        await WhatsAppChatsState.load_templates.fn(self.state)

    async def choose(self, template_id: str) -> None:
        await self.open()
        self.state.choose_template(template_id)

    async def send(self) -> list[Any]:
        assert self.state.can_send_template
        return await _drain(WhatsAppChatsState.send_template.fn(self.state))

    async def lose_one(self, template_id: str) -> None:
        await self.choose(template_id)
        self.lose = True
        await self.send()
        assert len(self.rows) == 1 and self.state.tpl_error

    @property
    def rows(self) -> list[Any]:
        return list(self.world.outbox.rows.values())


@pytest.fixture
def chat(monkeypatch: pytest.MonkeyPatch) -> _Chat:
    return _Chat(monkeypatch)


async def test_closing_and_reopening_after_a_lost_answer_queues_once(chat: _Chat) -> None:
    await chat.lose_one(chat.plain)
    chat.state.set_templates_open(False)
    await chat.open()
    assert chat.state.tpl_error == UNCONFIRMED_NOTICE  # the reopened panel says so
    events = await chat.send()  # it had been queued: nothing goes, and no success is said
    assert len(chat.rows) == 1 and chat.state._send_doubts == {}
    assert chat.state.tpl_error == ALREADY_QUEUED_NOTICE and chat.state.tpl_open
    assert chat.state.tpl_send_label == SEND_AGAIN_LABEL
    assert WhatsAppChatsState.refresh in events
    assert not any("success" in str(event) for event in events)

    await chat.send()  # «Enviar» again: on purpose, a new message
    assert len(chat.rows) == 2 and not chat.state.tpl_open


async def test_choosing_another_message_and_coming_back_queues_once(chat: _Chat) -> None:
    await chat.lose_one(chat.plain)
    chat.state.back_to_templates()
    chat.state.choose_template(chat.named)
    assert chat.state.tpl_error == ""
    chat.state.back_to_templates()
    chat.state.choose_template(chat.plain)
    assert chat.state.tpl_error == UNCONFIRMED_NOTICE
    await chat.send()
    assert len(chat.rows) == 1 and chat.state.tpl_error == ALREADY_QUEUED_NOTICE


async def test_changing_chat_and_coming_back_queues_once(chat: _Chat) -> None:
    await chat.lose_one(chat.plain)
    chat.go_to(chat.other)
    await chat.choose(chat.plain)
    assert chat.state.tpl_error == ""  # the doubt belongs to its chat
    await chat.send()
    assert len(chat.rows) == 2

    chat.go_to(chat.thread)
    await chat.choose(chat.plain)
    assert chat.state.tpl_error == UNCONFIRMED_NOTICE
    await chat.send()
    assert len(chat.rows) == 2 and chat.state.tpl_error == ALREADY_QUEUED_NOTICE


async def test_the_same_message_with_other_data_is_another_message(chat: _Chat) -> None:
    await chat.lose_one(chat.named)
    chat.state.set_template_value(chat.state.tpl_fields[0].id, "Luisa")
    await chat.send()  # «Enviar» again, the data changed: it goes
    assert len(chat.rows) == 2


@pytest.mark.parametrize("status", ["failed", "dead"])
async def test_an_approved_message_that_will_never_go_is_queued_anew(
    chat: _Chat, status: str
) -> None:
    await chat.lose_one(chat.plain)
    chat.rows[0].status = status
    chat.state.set_templates_open(False)
    await chat.open()
    await chat.send()
    assert [row.status for row in chat.rows] == [status, "pending"]


async def test_a_day_old_doubt_does_not_hold_the_message(
    chat: _Chat, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = [datetime(2026, 12, 30, 9, 0, tzinfo=UTC)]
    monkeypatch.setattr(WhatsAppChatsState, "_now", lambda self: at[0])
    await chat.lose_one(chat.plain)
    at[0] += timedelta(hours=25)
    chat.go_to(chat.other)
    chat.go_to(chat.thread)
    await chat.choose(chat.plain)
    await chat.send()
    assert len(chat.rows) == 2


async def test_an_unknown_outcome_refreshes_the_chat(chat: _Chat) -> None:
    await chat.choose(chat.plain)
    chat.lose = True
    events = await chat.send()
    assert WhatsAppChatsState.refresh in events


async def test_an_approved_message_that_cannot_be_checked_does_not_go(
    chat: _Chat, monkeypatch: pytest.MonkeyPatch
) -> None:
    def down(tenant_id: UUID, request_key: str) -> str:
        raise RuntimeError("db down")

    await chat.lose_one(chat.plain)
    chat.state.set_templates_open(False)
    monkeypatch.setattr(chat.world.gateway, "request_key_state", down)
    await chat.open()
    await chat.send()
    assert len(chat.rows) == 1 and chat.state._send_doubts
    assert chat.state.tpl_error not in ("", ALREADY_QUEUED_NOTICE)


@pytest.mark.parametrize("lost", [True, False])
@pytest.mark.parametrize("queued_first", [True, False])
async def test_an_approved_message_reopened_in_flight_is_queued_once(
    chat: _Chat, monkeypatch: pytest.MonkeyPatch, queued_first: bool, lost: bool
) -> None:
    entered, gate = threading.Event(), threading.Event()
    send, calls = chat.world.gateway.send_template, []

    def held(*args: Any) -> UUID:
        calls.append(args)
        if len(calls) > 1:
            return send(*args)
        item = send(*args) if queued_first else None
        entered.set()
        assert gate.wait(5)
        item = item or send(*args)
        if lost:
            raise RuntimeError("the answer was lost")
        return item

    monkeypatch.setattr(chat.world.gateway, "send_template", held)
    await chat.choose(chat.plain)
    first = asyncio.create_task(chat.send())
    assert await asyncio.to_thread(entered.wait, 5)
    chat.go_to(chat.other)  # closing the panel alone leaves «Enviar» busy; this frees it
    chat.go_to(chat.thread)
    await chat.choose(chat.plain)
    assert chat.state.tpl_error == ""  # still in flight: nothing unconfirmed to say
    await chat.send()
    assert len(chat.rows) == 1
    assert chat.state.tpl_error == (ALREADY_QUEUED_NOTICE if queued_first else "")
    gate.set()
    events = await first
    assert len(chat.rows) == 1
    assert not any("No pudimos confirmar" in str(event) for event in events)
    assert chat.state._send_doubts == {} and chat.state.banner == ""
    assert chat.state._queued_keys == frozenset()  # read once, by the earlier try

    if not chat.state.tpl_open:
        await chat.choose(chat.plain)
    await chat.send()  # on purpose: a new message
    assert len(chat.rows) == 2


@pytest.mark.parametrize("lose_again", [False, True])
async def test_closing_during_the_check_never_reuses_the_used_key(
    chat: _Chat, monkeypatch: pytest.MonkeyPatch, lose_again: bool
) -> None:
    await chat.lose_one(chat.plain)
    chat.state.set_templates_open(False)
    await chat.open()
    entered, gate = threading.Event(), threading.Event()
    read = chat.world.gateway.request_key_state

    def held(*args: Any) -> str:
        found = read(*args)
        entered.set()
        assert gate.wait(5)
        return found

    monkeypatch.setattr(chat.world.gateway, "request_key_state", held)
    check = asyncio.create_task(chat.send())
    assert await asyncio.to_thread(entered.wait, 5)
    chat.state.set_templates_open(False)
    gate.set()
    events = await check
    assert len(chat.rows) == 1
    assert any("El mensaje aprobado a Ana ya estaba en camino" in str(e) for e in events)

    await chat.open()
    assert chat.state.tpl_error == "" and chat.state.tpl_send_label == SEND_LABEL
    chat.lose = lose_again
    await chat.send()  # a new message, with a key of its own
    assert len({row.request_key for row in chat.rows}) == len(chat.rows) == 2
    assert not chat.state.tpl_sending
    assert chat.state.tpl_open is lose_again and bool(chat.state.tpl_error) is lose_again


async def test_a_lost_answer_already_told_stays_quiet_and_frees_the_button(
    chat: _Chat, monkeypatch: pytest.MonkeyPatch
) -> None:
    def told_then_lost(*args: Any) -> UUID:
        chat.state._queued_keys = frozenset({args[-1]})  # a second try saw it queued
        raise RuntimeError("the answer was lost")

    monkeypatch.setattr(chat.world.gateway, "send_template", told_then_lost)
    await chat.choose(chat.plain)
    events = await chat.send()
    assert not chat.state.tpl_sending and chat.state.tpl_error == ""
    assert chat.state._queued_keys == frozenset()
    assert not any("toast" in str(event) for event in events)


@pytest.mark.parametrize("by", ["button", "phone"])
async def test_back_to_the_list_says_an_approved_message_may_have_gone(
    chat: _Chat, by: str
) -> None:
    await chat.lose_one(chat.plain)
    if by == "button":
        chat.state.back_to_templates()
    else:
        path = "/responder?flujo=mensaje-chat&paso=1"
        chat.state.router = RouterData.from_router_data({"asPath": path, "pathname": path})
        chat.state.restore_flow()
    assert not chat.state.tpl_reviewing and chat.state.tpl_error == UNCONFIRMED_NOTICE
    chat.state.choose_template(chat.named)
    assert chat.state.tpl_error == ""  # not about this one
    chat.state.back_to_templates()
    chat.state.choose_template(chat.named)  # the same again, after «Atrás»
    assert chat.state.tpl_error == ""
    chat.state.back_to_templates()
    chat.state.choose_template(chat.plain)
    assert chat.state.tpl_error == UNCONFIRMED_NOTICE
    chat.state.back_to_templates()
    chat.state.choose_template(chat.plain)  # the same again: still about this one
    assert chat.state.tpl_reviewing and chat.state.tpl_error == UNCONFIRMED_NOTICE
