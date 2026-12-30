"""m-25407368 — the Chats screen of a disconnected number, and the chat switched mid-send.

Offline: a real `WhatsAppChatsState` over the real gateway and `ChatService` with the memory
repositories (`test_whatsapp_chats_provider.World`). Nothing reaches Meta, R2 or Postgres.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import re
from datetime import UTC, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
import reflex as rx
from qualify_api.assisted.approval import ApprovalRequired
from qualify_api.whatsapp.attachments import AttachmentRefused
from qualify_api.whatsapp.chats import AccountDisconnected, WindowClosed
from qualify_api.whatsapp.payment_status import NoPendingPayment
from qualify_api.whatsapp.template_reply import (
    MissingValues,
    NoPermission,
    PromotionNeedsConsent,
    TemplateNotAvailable,
)
from reflex.istate.data import RouterData

from . import whatsapp_chats_state as state_module
from . import whatsapp_tab_chats
from .connection_copy import RECONNECT_ACTION
from .conversations_state import ConversationsState
from .conversations_vm import EMPTY_ACCOUNT
from .conversations_vm import EMPTY_THREAD as IG_THREAD
from .conversations_vm import UnsentItem as IgUnsentItem
from .conversations_vm import build_conversation as build_instagram_conversation
from .reply_box_vm import UNCONFIRMED_NOTICE
from .test_conversations_templates_state import _drain
from .test_whatsapp_chats_provider import (
    NOW,
    NUMBER,
    TENANT,
    USER,
    World,
    _template_world,
)
from .test_whatsapp_chats_templates_state import FOLLOWUP, _options
from .whatsapp_chats_state import (
    _ACTION_FAILED,
    _NEEDS_APPROVAL,
    _REJECTED,
    _TOAST_MS,
    PICK_MENU,
    PICK_PRODUCTS,
    PickSend,
    WhatsAppChatsState,
    pick_about,
    pick_send_error,
)
from .whatsapp_chats_vm import (
    ACCOUNT_BLOCKED_NOTICE,
    ACCOUNT_DISCONNECTED_LABEL,
    ALREADY_QUEUED_NOTICE,
    DISCONNECTED_LINE,
    EMPTY_ORDER,
    EMPTY_THREAD,
    PAYMENT_DISCONNECTED_NOTICE,
    PAYMENT_PAID_DISCONNECTED_TOAST,
    PAYMENT_UNCONFIRMED,
    PAYMENT_WINDOW_CLOSED,
    RETRY_LABEL,
    UNSENT_DISCONNECTED,
    WINDOW_CLOSED_NOTICE,
    UnsentItem,
    build_thread_row,
    failure_label,
    switched_chat_toast,
    unsent_payment_toast,
)


@pytest.fixture
def chats(monkeypatch: pytest.MonkeyPatch) -> tuple[World, WhatsAppChatsState, UUID, UUID]:
    world = World()
    first = world.thread(inbound_ago=timedelta(hours=1))
    second = world.thread(inbound_ago=timedelta(hours=1))

    async def tenant(self: object) -> UUID:
        return TENANT

    async def login(self: object) -> None:
        return None

    async def user(self: object, tenant_id: UUID) -> UUID:
        return USER

    monkeypatch.setattr(state_module, "gateway", lambda: world.gateway)
    monkeypatch.setattr(WhatsAppChatsState, "_tenant", tenant)
    monkeypatch.setattr(WhatsAppChatsState, "_login", login)
    monkeypatch.setattr(WhatsAppChatsState, "_acting_user", user)
    state = WhatsAppChatsState()
    state._connection_id = str(NUMBER)
    _open(state, first)
    return world, state, first, second


def _open(state: WhatsAppChatsState, thread: UUID) -> None:
    state.thread_row = dataclasses.replace(EMPTY_THREAD, thread_id=str(thread), window_open=True)
    state.open_thread_id = str(thread)


# --- the chat switched while a send is on its way ---------------------------------------


async def test_a_chat_switched_mid_send_still_sends_to_the_chat_it_was_written_in(
    monkeypatch: pytest.MonkeyPatch, chats: tuple[World, WhatsAppChatsState, UUID, UUID]
) -> None:
    world, state, first, second = chats
    original = WhatsAppChatsState._send_once

    async def switching(self: WhatsAppChatsState, *args: Any, **kwargs: Any) -> Any:
        _open(self, second)  # the person opens another chat between the two locks
        self.draft_text = "borrador del otro chat"
        async for event in original(self, *args, **kwargs):
            yield event

    monkeypatch.setattr(WhatsAppChatsState, "_send_once", switching)
    state.draft_text = "Para el primero"

    await _drain(WhatsAppChatsState.send_message.fn(state))

    assert [r.thread_id for r in world.outbox.rows.values()] == [first]
    assert state.draft_text == "borrador del otro chat"
    assert state.banner == "" and not state.sending


_KEPT = " no se envió. El texto sigue en "


@pytest.mark.parametrize(
    ("title", "error", "expected"),
    [
        (
            "Ana",
            AccountDisconnected(),
            "Tu mensaje a Ana no se envió: ese WhatsApp está desconectado.",
        ),
        ("", AccountDisconnected(), "Tu mensaje no se envió: ese WhatsApp está desconectado."),
        (
            "Ana",
            WindowClosed(None),
            "Tu mensaje a Ana no se envió: pasaron más de 24 horas desde su último mensaje.",
        ),
        (
            "Ana",
            PermissionError("x"),
            "No pudimos confirmar tu mensaje a Ana. Revisa ese chat antes de enviarlo de nuevo.",
        ),
        (
            "",
            RuntimeError("x"),
            "No pudimos confirmar tu mensaje. Revisa el chat antes de enviarlo de nuevo.",
        ),
        (
            "Ana",
            ApprovalRequired("x"),
            f"Tu mensaje a Ana{_KEPT}ese chat: puedes enviarlo desde ahí.",
        ),
    ],
)
async def test_a_send_that_fails_after_a_chat_switch_says_so_in_a_toast(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    title: str,
    error: Exception,
    expected: str,
) -> None:
    world, state, _first, second = chats
    original = WhatsAppChatsState._send_once

    def refuse(*args: object, **kwargs: object) -> None:
        raise error

    monkeypatch.setattr(world.gateway, "send_text", refuse)

    async def switching(self: WhatsAppChatsState, *args: Any, **kwargs: Any) -> Any:
        _open(self, second)
        async for event in original(self, *args, **kwargs):
            yield event

    monkeypatch.setattr(WhatsAppChatsState, "_send_once", switching)
    state.thread_row = dataclasses.replace(state.thread_row, title=title)
    state.draft_text = "Ya va"

    events = await _drain(WhatsAppChatsState.send_message.fn(state))

    assert any(expected in str(event) for event in events)
    assert state.banner == "" and not state.sending
    assert not world.outbox.rows


# --- the chat hidden while a send is on its way (m-25421892) ----------------------------

_HIDE = {
    "section": lambda state: state.leave_screen(),
    "tab": lambda state: state.follow_address({"tab": "comentarios"}),
}


def _refused_after(
    monkeypatch: pytest.MonkeyPatch, world: World, method: str, error: Exception, meanwhile: Any
) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        meanwhile()
        raise error

    monkeypatch.setattr(world.gateway, method, refuse)


@pytest.mark.parametrize("hide", _HIDE)
@pytest.mark.parametrize(
    ("error", "expected", "banner"),
    [
        (
            AccountDisconnected(),
            "Tu mensaje a Ana no se envió: ese WhatsApp está desconectado.",
            "",
        ),
        (
            WindowClosed(None),
            "Tu mensaje a Ana no se envió: pasaron más de 24 horas desde su último mensaje.",
            WINDOW_CLOSED_NOTICE,
        ),
        (
            ApprovalRequired("x"),
            f"Tu mensaje a Ana{_KEPT}ese chat: puedes enviarlo desde ahí.",
            _NEEDS_APPROVAL,
        ),
        (
            RuntimeError("x"),
            "No pudimos confirmar tu mensaje a Ana. Revisa ese chat antes de enviarlo de nuevo.",
            UNCONFIRMED_NOTICE,
        ),
    ],
    ids=["disconnected", "window", "approval", "unknown"],
)
async def test_a_send_that_fails_with_its_chat_hidden_says_so_in_a_toast(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    hide: str,
    error: Exception,
    expected: str,
    banner: str,
) -> None:
    world, state, _first, _ = chats
    _refused_after(monkeypatch, world, "send_text", error, lambda: _HIDE[hide](state))
    state.thread_row = dataclasses.replace(state.thread_row, title="Ana")
    state.draft_text = "Ya va"

    events = await _drain(WhatsAppChatsState.send_message.fn(state))

    said = [str(event) for event in events if "sonner" in str(event) or "toast" in str(event)]
    assert any(expected in line for line in said)
    if isinstance(error, RuntimeError):
        assert not any("no se envió" in line for line in said)
    assert state.banner == banner and not state.sending  # waiting in the hidden chat
    assert state.draft_text == "Ya va"
    assert not world.outbox.rows


async def test_a_send_that_fails_with_its_chat_on_screen_keeps_the_banner(
    monkeypatch: pytest.MonkeyPatch, chats: tuple[World, WhatsAppChatsState, UUID, UUID]
) -> None:
    world, state, _first, _ = chats
    _refused_after(monkeypatch, world, "send_text", WindowClosed(None), lambda: None)
    state.draft_text = "Ya va"

    events = await _drain(WhatsAppChatsState.send_message.fn(state))

    assert state.banner == WINDOW_CLOSED_NOTICE
    assert not any("no se envió" in str(event) for event in events)


async def _back_by_address(
    monkeypatch: pytest.MonkeyPatch, state: WhatsAppChatsState, way: str
) -> None:
    params = {"cuenta": str(NUMBER), "chat": state.open_thread_id}
    if way == "follow_address":
        state.follow_address(params)
        return
    url = type("Url", (), {"query_parameters": params})()
    router = type("Router", (), {"url": url})()
    monkeypatch.setattr(WhatsAppChatsState, "router", property(lambda self: router))
    state._acted = False
    await WhatsAppChatsState.restore_inbox_address.fn(state)


@pytest.mark.parametrize("kind", ["text", "buttons"])
@pytest.mark.parametrize("still_sending", [False, True])
@pytest.mark.parametrize("way", ["follow_address", "restore_inbox_address"])
async def test_a_hidden_unconfirmed_send_warns_when_its_chat_is_back(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    way: str,
    still_sending: bool,
    kind: str,
) -> None:
    world, state, _first, _ = chats
    method = f"send_{kind}"
    working = getattr(world.gateway, method)
    _refused_after(monkeypatch, world, method, RuntimeError("x"), state.leave_screen)
    state.draft_text = "Elige"
    if kind == "buttons":
        state.compose_mode, state.button_1 = "buttons", "Sí"
    await _drain(WhatsAppChatsState.send_message.fn(state))
    assert state.banner == UNCONFIRMED_NOTICE  # waiting in the hidden chat
    if still_sending:  # another try of the same chat is on its way (it clears the banner)
        state.sending, state._sending_chat = True, state.draft_chat
        state.banner = ""

    await _back_by_address(monkeypatch, state, way)

    assert state.has_open_thread
    assert state.banner == ("" if still_sending else UNCONFIRMED_NOTICE)
    assert state.draft_text == "Elige"

    state.sending, state._sending_chat = False, ""
    monkeypatch.setattr(world.gateway, method, working)
    await _drain(WhatsAppChatsState.send_message.fn(state))

    assert world.outbox.rows
    assert state.banner == "" and not state._unconfirmed


async def test_a_text_in_doubt_with_its_chat_on_screen_is_not_marked(
    monkeypatch: pytest.MonkeyPatch, chats: tuple[World, WhatsAppChatsState, UUID, UUID]
) -> None:
    world, state, _first, _ = chats
    _refused_after(monkeypatch, world, "send_text", RuntimeError("x"), lambda: None)
    state.draft_text = "Ya va"

    await _drain(WhatsAppChatsState.send_message.fn(state))

    assert state.banner == _ACTION_FAILED and not state._unconfirmed


def _address(monkeypatch: pytest.MonkeyPatch, params: dict[str, str]) -> None:
    url = type("Url", (), {"query_parameters": params})()
    router = type("Router", (), {"url": url})()
    monkeypatch.setattr(WhatsAppChatsState, "router", property(lambda self: router))


def _close_by_address(state: WhatsAppChatsState) -> None:
    """«Atrás» from a hidden chat to the list: it closes (`_address` says where)."""
    state.follow_address({})
    asyncio.run(WhatsAppChatsState.restore_inbox_address.fn(state))


async def _reopen(state: WhatsAppChatsState, thread: UUID) -> None:
    state._open_here(str(NUMBER), str(thread))
    await _drain(WhatsAppChatsState.load_conversation.fn(state))
    assert state.conv_ready


@pytest.mark.parametrize("lands", ["before_the_close", "after_the_close"])
async def test_a_text_in_doubt_warns_after_its_hidden_chat_was_closed(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    lands: str,
) -> None:
    world, state, first, _ = chats
    _address(monkeypatch, {})

    def meanwhile() -> None:
        state.leave_screen()
        if lands == "after_the_close":
            _close_by_address(state)

    _refused_after(monkeypatch, world, "send_text", RuntimeError("x"), meanwhile)
    state.draft_text = "Ya va"
    await _drain(WhatsAppChatsState.send_message.fn(state))
    if lands == "before_the_close":
        await asyncio.to_thread(_close_by_address, state)
    assert not state.open_thread_id and state.banner == ""

    await _reopen(state, first)

    assert state.banner == UNCONFIRMED_NOTICE
    assert state.draft_text == "Ya va"


async def test_a_text_in_doubt_with_another_chat_open_warns_on_its_own_chat_only(
    monkeypatch: pytest.MonkeyPatch, chats: tuple[World, WhatsAppChatsState, UUID, UUID]
) -> None:
    world, state, first, second = chats

    def meanwhile() -> None:
        state._change_chat(str(NUMBER), str(second))
        _open(state, second)

    _refused_after(monkeypatch, world, "send_text", RuntimeError("x"), meanwhile)
    state.draft_text = "Ya va"

    await _drain(WhatsAppChatsState.send_message.fn(state))
    assert state.banner == ""
    await _reopen(state, second)
    assert state.banner == ""

    await _reopen(state, first)
    assert state.banner == UNCONFIRMED_NOTICE
    assert state.draft_text == "Ya va"


async def test_a_definite_refusal_waits_in_its_hidden_chat(
    monkeypatch: pytest.MonkeyPatch, chats: tuple[World, WhatsAppChatsState, UUID, UUID]
) -> None:
    world, state, first, _ = chats
    _refused_after(monkeypatch, world, "send_text", ValueError("x"), state.leave_screen)
    state.draft_text = "Ya va"
    await _drain(WhatsAppChatsState.send_message.fn(state))

    await _reopen(state, first)

    assert state.banner == _REJECTED and not state._unconfirmed


@pytest.mark.parametrize("way", ["follow_address", "tap"])
async def test_a_hidden_order_ready_in_doubt_never_says_it_did_not_go(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    way: str,
) -> None:
    world, state, first, _ = chats
    _refused_after(monkeypatch, world, "send_order_ready", RuntimeError("x"), state.leave_screen)
    state.order = dataclasses.replace(EMPTY_ORDER, present=True)

    events = await _drain(WhatsAppChatsState.send_order_ready.fn(state))
    if way == "tap":
        await _reopen(state, first)
    else:
        await _back_by_address(monkeypatch, state, way)

    assert state.has_open_thread
    assert state.banner == (
        "No pudimos confirmar el aviso de pedido listo. Revisa el chat antes de enviarlo de nuevo."
    )
    assert state.banner_tone == "warn" and not state._unconfirmed
    assert any("No pudimos confirmar el aviso de pedido listo" in str(e) for e in events)


# --- the drawers' sends failing off screen: template, «+» pick, payment (m-25422579) ----

_KINDS = ["template", "pick", "payment"]
_ERROR_FIELD = {"template": "tpl_error", "pick": "pick_send_error", "payment": "pay_error"}
_DRAWER_OPEN = {"template": "tpl_open", "pick": "pick_open", "payment": "pay_confirm_open"}


_KEY = {"template": "tpl", "pick": "pick", "payment": "pay"}


def _switch(state: WhatsAppChatsState, thread: UUID) -> None:
    """Another chat opened by the real path: the drawers and the box are reset."""
    state._change_chat(str(NUMBER), str(thread))
    state.thread_row = dataclasses.replace(
        EMPTY_THREAD, thread_id=str(thread), title="Beto", window_open=True
    )


async def _ready_drawer(
    world: World, state: WhatsAppChatsState, kind: str, error: str
) -> tuple[str, Any, Exception]:
    """A chat with Ana and the kind's drawer one tap from «Enviar»: the gateway method it
    calls, the handler, and the error to raise."""
    if kind == "template":
        add = _template_world(world)
        template = add("seguimiento_pedido", "utility", "Hola {{1}}, ¿seguimos con tu pedido?")
        _open(state, world.thread(inbound_ago=timedelta(days=2)))
        state.thread_row = dataclasses.replace(state.thread_row, window_open=False)
    state.thread_row = dataclasses.replace(state.thread_row, title="Ana")
    if kind == "template":
        state.open_templates()
        await WhatsAppChatsState.load_templates.fn(state)
        state.choose_template(str(template))
        assert state.can_send_template
        method, handler = "send_template", WhatsAppChatsState.send_template.fn
        known: Exception = ValueError("x")
    elif kind == "pick":
        state.open_pick(PICK_MENU)
        state.pick_menu = dataclasses.replace(state.pick_menu, present=True, empty=False)
        assert state.pick_can_send
        method, handler = "send_menu_list", WhatsAppChatsState.send_pick.fn
        known = WindowClosed(None)
    else:
        state.payment = dataclasses.replace(state.payment, can_confirm=True)
        state.open_payment_confirm()
        assert state.pay_confirm_open
        method, handler = "confirm_payment", WhatsAppChatsState.confirm_payment.fn
        known = WindowClosed(None)
    return method, handler, known if error == "known" else RuntimeError("x")


def _toasts(events: list[Any]) -> list[str]:
    return [str(event) for event in events if "sonner" in str(event) or "toast" in str(event)]


@pytest.mark.parametrize("error", ["known", "unknown"])
@pytest.mark.parametrize("situation", ["section", "tab", "other"])
@pytest.mark.parametrize("kind", _KINDS)
async def test_a_drawer_send_that_fails_off_screen_says_so_in_a_toast(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    kind: str,
    situation: str,
    error: str,
) -> None:
    world, state, _first, second = chats
    method, handler, raised = await _ready_drawer(world, state, kind, error)
    sending_from = state.open_thread_id
    at_failure: list[tuple[bool, str]] = []

    def meanwhile() -> None:
        if situation == "other":
            _switch(state, second)
        else:
            _HIDE[situation](state)
        at_failure.append((state._away, state.open_thread_id))

    _refused_after(monkeypatch, world, method, raised, meanwhile)

    events = await _drain(handler(state))

    off = (False, str(second)) if situation == "other" else (True, sending_from)
    assert at_failure == [off]  # the gateway was called, and the chat was off screen
    if situation == "other":
        landed = (state.banner, getattr(state, _ERROR_FIELD[kind]), state.thread_row.window_open)
        assert landed == ("", "", True), "the failure landed on the other chat"
    said = _toasts(events)
    assert any("Ana" in line for line in said), f"no toast names Ana: {said}"
    if error == "unknown":
        assert not any("no se envió" in line for line in said)


@pytest.mark.parametrize("error", ["known", "unknown"])
@pytest.mark.parametrize("kind", _KINDS)
async def test_a_drawer_send_that_fails_on_screen_keeps_the_error_in_its_drawer(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    kind: str,
    error: str,
) -> None:
    world, state, _first, _ = chats
    method, handler, raised = await _ready_drawer(world, state, kind, error)
    called: list[bool] = []
    _refused_after(monkeypatch, world, method, raised, lambda: called.append(True))

    events = await _drain(handler(state))

    assert called == [True]
    assert getattr(state, _ERROR_FIELD[kind]) and getattr(state, _DRAWER_OPEN[kind])
    assert not _toasts(events)


def _numbers(monkeypatch: pytest.MonkeyPatch) -> None:
    number = SimpleNamespace(connection_id=str(NUMBER))
    monkeypatch.setattr(state_module, "numbers_for", lambda tenant: [number])


async def _tap_again(state: WhatsAppChatsState, thread: str) -> None:
    """The chat tapped on the list: the number check, `_open_here`, then its read."""
    state.open_from_inbox(str(NUMBER), thread)
    await _drain(WhatsAppChatsState.open_pending.fn(state))
    await _drain(WhatsAppChatsState.load_conversation.fn(state))
    assert state.open_thread_id == thread and state.conv_ready and not state._away


@pytest.mark.parametrize("situation", ["section", "tab", "other"])
@pytest.mark.parametrize("kind", _KINDS)
async def test_an_unconfirmed_drawer_send_warns_once_when_its_chat_is_back(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    kind: str,
    situation: str,
) -> None:
    world, state, _first, second = chats
    _numbers(monkeypatch)
    method, handler, raised = await _ready_drawer(world, state, kind, "unknown")
    thread = state.open_thread_id

    def leave() -> None:
        _switch(state, second) if situation == "other" else _HIDE[situation](state)

    _refused_after(monkeypatch, world, method, raised, leave)
    await _drain(handler(state))

    await _tap_again(state, thread)
    state.set_payment_confirm_open(False)  # an open payment sheet says it instead of the chat
    assert state.banner == UNCONFIRMED_NOTICE and not state._unconfirmed_drawers

    _switch(state, second)
    await _tap_again(state, thread)
    assert state.banner == ""


@pytest.mark.parametrize("banner", ["", UNCONFIRMED_NOTICE])
async def test_the_drawer_warning_comes_back_by_address_and_is_not_kept(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    banner: str,
) -> None:
    world, state, _first, _ = chats
    method, handler, raised = await _ready_drawer(world, state, "payment", "unknown")
    _refused_after(monkeypatch, world, method, raised, state.leave_screen)
    await _drain(handler(state))
    assert state.pay_error == PAYMENT_UNCONFIRMED
    state.banner = banner  # the hidden chat may already hold it

    await _back_by_address(monkeypatch, state, "follow_address")
    state.set_payment_confirm_open(False)

    assert state.banner == UNCONFIRMED_NOTICE and not state._unconfirmed_drawers


@pytest.mark.parametrize(
    ("kind", "error", "banner"),
    [
        ("pick", RuntimeError("x"), UNCONFIRMED_NOTICE),
        (
            "pick",
            WindowClosed(None),
            "Tu mensaje a Ana no se envió: pasaron más de 24 horas desde su último mensaje. "
            "Envíale un mensaje aprobado desde su chat.",
        ),
        (
            "template",
            ValueError("x"),
            "El mensaje aprobado a Ana no se envió: "
            "WhatsApp no acepta ese mensaje tal como estaba.",
        ),
    ],
)
async def test_a_drawer_closed_mid_send_says_it_in_the_banner(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    kind: str,
    error: Exception,
    banner: str,
) -> None:
    world, state, _first, _ = chats
    method, handler, _ = await _ready_drawer(world, state, kind, "known")

    def close() -> None:
        state.set_templates_open(False) if kind == "template" else state.close_picker()

    _refused_after(monkeypatch, world, method, error, close)

    events = await _drain(handler(state))

    assert state.banner == banner and not _toasts(events)
    assert not getattr(state, _ERROR_FIELD[kind]) and not state.tpl_sending
    assert not state._unconfirmed_drawers


@pytest.mark.parametrize("fails", [True, False])
async def test_a_template_send_leaves_the_other_chats_open_drawer_alone(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    fails: bool,
) -> None:
    world, state, _first, second = chats
    method, handler, _ = await _ready_drawer(world, state, "template", "known")

    def meanwhile() -> None:
        _switch(state, second)
        state.tpl_open, state.tpl_selected, state._tpl_request_key = True, "otro", "otra"

    working = getattr(world.gateway, method)

    def send(*args: Any, **kwargs: Any) -> Any:
        meanwhile()
        if fails:
            raise ValueError("x")
        return working(*args, **kwargs)

    monkeypatch.setattr(world.gateway, method, send)

    await _drain(handler(state))

    drawer = (state.tpl_open, state.tpl_selected, state._tpl_request_key, state.tpl_error)
    assert drawer == (True, "otro", "otra", "")
    assert bool(world.outbox.rows) is not fails


async def test_a_template_that_went_with_its_drawer_closed_is_not_left_chosen(
    monkeypatch: pytest.MonkeyPatch, chats: tuple[World, WhatsAppChatsState, UUID, UUID]
) -> None:
    world, state, _first, _ = chats
    await _ready_drawer(world, state, "template", "known")
    working = world.gateway.send_template

    def send(*args: Any) -> Any:
        state.set_templates_open(False)
        return working(*args)

    monkeypatch.setattr(world.gateway, "send_template", send)

    await _drain(WhatsAppChatsState.send_template.fn(state))

    assert world.outbox.rows
    assert not state.tpl_selected and not state._tpl_request_key and not state.tpl_sending


async def test_an_already_marked_payment_left_mid_send_never_says_the_notice_did_not_go(
    monkeypatch: pytest.MonkeyPatch, chats: tuple[World, WhatsAppChatsState, UUID, UUID]
) -> None:
    world, state, _first, _ = chats
    method, handler, _ = await _ready_drawer(world, state, "payment", "known")

    def leave_and_return() -> None:
        state.leave_screen()
        state._away = False
        state.pay_confirm_open = False  # the sheet is no longer this send's

    _refused_after(monkeypatch, world, method, NoPendingPayment("x"), leave_and_return)

    await _drain(handler(state))

    assert state.banner == "El pago de Ana ya estaba marcado como recibido."


def _fail_once(
    monkeypatch: pytest.MonkeyPatch, world: World, method: str, meanwhile: Any
) -> list[str]:
    """The first call fails unknown; the next ones go through (only the template's real
    method queues). Returns the request key of each call."""
    working = getattr(world.gateway, method)
    calls: list[str] = []

    def send(*args: Any, **kwargs: Any) -> Any:
        calls.append(kwargs.get("request_key") or args[-1])
        if len(calls) == 1:
            meanwhile()
            raise RuntimeError("x")
        return working(*args, **kwargs) if method == "send_template" else UUID(int=1)

    monkeypatch.setattr(world.gateway, method, send)
    return calls


@pytest.mark.parametrize("shown", [True, False])
@pytest.mark.parametrize("kind", _KINDS)
async def test_a_retry_that_goes_through_clears_the_drawer_doubt(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    kind: str,
    shown: bool,
) -> None:
    world, state, _first, _ = chats
    method, handler, _ = await _ready_drawer(world, state, kind, "unknown")
    calls = _fail_once(monkeypatch, world, method, state.leave_screen)
    await _drain(handler(state))
    if not shown:
        state.banner = "otro aviso"  # it holds the warning back
    await _back_by_address(monkeypatch, state, "follow_address")
    in_sheet = kind == "payment"  # its sheet is still open and says it itself
    assert state.banner == ("otro aviso" if not shown else "" if in_sheet else UNCONFIRMED_NOTICE)

    await _drain(handler(state))  # the drawer is still there: the same request key

    assert len(calls) == 2 and calls[0] == calls[1]
    assert state.banner == ("" if shown else "otro aviso")
    assert not state._unconfirmed_drawers and not state._drawer_doubts
    assert len(world.outbox.rows) == (1 if kind == "template" else 0)
    state.banner = ""
    state.leave_screen()
    await _back_by_address(monkeypatch, state, "follow_address")
    assert state.banner == ""


@pytest.mark.parametrize("composer_doubt", [True, False])
@pytest.mark.parametrize("kind", _KINDS)
async def test_the_doubt_stays_after_another_send_or_with_the_composers_own(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    kind: str,
    composer_doubt: bool,
) -> None:
    world, state, _first, _ = chats
    method, handler, _ = await _ready_drawer(world, state, kind, "unknown")
    _fail_once(monkeypatch, world, method, state.leave_screen)
    await _drain(handler(state))
    if composer_doubt:
        state._unconfirmed = {state.draft_chat}
    await _back_by_address(monkeypatch, state, "follow_address")
    if not composer_doubt:  # a new intent of the same drawer: another key
        setattr(state, f"_{_KEY[kind]}_request_key", "another")
        # and other content: the same content would keep the doubted key (m-25453522)
        if kind == "template":
            state.set_template_value(state.tpl_fields[0].id, "otra cosa")
        elif kind == "pick":
            state.pick_caption = "otra cosa"

    await _drain(handler(state))
    state.set_payment_confirm_open(False)

    assert state.banner == UNCONFIRMED_NOTICE
    assert bool(state._drawer_doubts) is not composer_doubt


async def test_an_open_payment_sheet_says_the_doubt_instead_of_the_chat(
    monkeypatch: pytest.MonkeyPatch, chats: tuple[World, WhatsAppChatsState, UUID, UUID]
) -> None:
    world, state, _first, second = chats
    _numbers(monkeypatch)
    method, handler, raised = await _ready_drawer(world, state, "payment", "unknown")
    thread = state.open_thread_id
    _refused_after(monkeypatch, world, method, raised, state.leave_screen)
    await _drain(handler(state))

    await _back_by_address(monkeypatch, state, "follow_address")
    assert state.pay_confirm_open and state.pay_error == PAYMENT_UNCONFIRMED
    assert state.banner == ""

    state.set_payment_confirm_open(False)
    assert state.banner == UNCONFIRMED_NOTICE and not state._unconfirmed_drawers

    _switch(state, second)
    await _tap_again(state, thread)
    assert state.banner == ""


_LAPSED = "pasaron más de 24 horas desde su último mensaje."
_DOWN = "ese WhatsApp está desconectado."
_WINDOW = f"no se envió: {_LAPSED} Envíale un mensaje aprobado desde su chat."
_PICK_DOWN = f"no se envió: {_DOWN} Avisa al equipo de Qualify desde Tus redes."
_UNPAID = "El aviso de pago a Ana no se envió y el pago sigue sin marcar:"


@pytest.mark.parametrize(
    ("kind", "error", "expected"),
    [
        (
            "template",
            NoPermission("x"),
            "El mensaje aprobado a Ana no se envió: esa persona todavía no te ha escrito "
            "ni aceptó recibir tus mensajes.",
        ),
        (
            "template",
            PromotionNeedsConsent("x"),
            "El mensaje aprobado a Ana no se envió: para enviarle promociones, esa persona "
            "tiene que aceptar recibirlas.",
        ),
        (
            "template",
            TemplateNotAvailable("x"),
            "El mensaje aprobado a Ana no se envió: ese mensaje ya no está aprobado. Elige otro.",
        ),
        ("pick", WindowClosed(None), f"Tu mensaje a Ana {_WINDOW}"),
        ("pick", AccountDisconnected(), f"Tu mensaje a Ana {_PICK_DOWN}"),
        (
            "pick",
            AttachmentRefused("empty_menu"),
            "Tu mensaje a Ana no se envió: tu menú está vacío. Agrega productos para "
            "poder enviarlo.",
        ),
        (
            "template",
            MissingValues(["body_1"]),
            "El mensaje aprobado a Ana no se envió: faltan datos del mensaje. Complétalos "
            "desde su chat.",
        ),
        (
            "pick",
            AttachmentRefused("no_brand"),
            "Tu mensaje a Ana no se envió: ese número no tiene una marca con productos. "
            "Agrégalos en la Galería.",
        ),
        ("payment", WindowClosed(None), f"{_UNPAID} {_LAPSED} Márcalo desde su chat."),
        ("payment", AccountDisconnected(), f"{_UNPAID} {_DOWN} Márcalo desde su chat."),
        (
            "payment",
            NoPendingPayment("x"),
            "El pago de Ana ya estaba marcado como recibido.",
        ),
        (
            "payment",
            RuntimeError("x"),
            "No pudimos confirmar el aviso de pago a Ana. Revisa ese chat antes de enviarlo "
            "de nuevo.",
        ),
    ],
)
async def test_a_drawer_send_says_why_when_its_chat_is_hidden(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    kind: str,
    error: Exception,
    expected: str,
) -> None:
    world, state, _first, _ = chats
    method, handler, _ = await _ready_drawer(world, state, kind, "known")
    _refused_after(monkeypatch, world, method, error, state.leave_screen)

    events = await _drain(handler(state))

    assert any(expected in line for line in _toasts(events)), _toasts(events)


@pytest.mark.parametrize("kind", _KINDS)
async def test_a_hidden_drawer_send_with_no_user_says_who_can_fix_it(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    kind: str,
) -> None:
    world, state, _first, _ = chats
    _, handler, _ = await _ready_drawer(world, state, kind, "known")

    async def nobody(self: WhatsAppChatsState, tenant_id: UUID) -> None:
        state.leave_screen()

    monkeypatch.setattr(WhatsAppChatsState, "_acting_user", nobody)

    events = await _drain(handler(state))

    reason = "no encontramos tu usuario en este negocio. Pide al equipo de Qualify que lo revise."
    assert any(reason in line for line in _toasts(events)), _toasts(events)
    assert not any("sigue sin marcar" in line for line in _toasts(events))


@pytest.mark.parametrize(
    ("chat", "expected"),
    [("Ana", "El aviso de pago a Ana no"), ("", "El aviso de pago no")],
)
def test_the_unsent_payment_words(chat: str, expected: str) -> None:
    said = f"{expected} se envió y el pago sigue sin marcar: x. Márcalo desde su chat."
    assert unsent_payment_toast(chat, "x.") == said


def _then(
    monkeypatch: pytest.MonkeyPatch, world: World, method: str, *steps: tuple[Any, Any]
) -> None:
    """One (meanwhile, error) per call of the gateway method, in order."""
    left = list(steps)

    def send(*args: object, **kwargs: object) -> UUID:
        meanwhile, error = left.pop(0)
        meanwhile()
        raise error

    monkeypatch.setattr(world.gateway, method, send)


_PROVED = [WindowClosed(None), AccountDisconnected()]


@pytest.mark.parametrize("error", _PROVED)
@pytest.mark.parametrize("kind", ["pick", "payment"])
async def test_a_retry_that_proves_nothing_went_drops_the_doubt(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    kind: str,
    error: Exception,
) -> None:
    world, state, _first, _ = chats
    method, handler, raised = await _ready_drawer(world, state, kind, "unknown")
    _then(monkeypatch, world, method, (state.leave_screen, raised), (lambda: None, error))
    await _drain(handler(state))
    await _back_by_address(monkeypatch, state, "follow_address")

    await _drain(handler(state))  # the same request key

    assert state.banner == ""
    assert not state._unconfirmed_drawers and not state._drawer_doubts
    if kind == "payment":
        monkeypatch.setattr(world.gateway, "mark_paid_without_message", lambda *a: None)
        await _drain(WhatsAppChatsState.mark_paid_silent.fn(state))
        assert not state.pay_confirm_open and state.banner == ""


async def test_another_drawers_doubt_is_said_once_the_payment_is_marked(
    monkeypatch: pytest.MonkeyPatch, chats: tuple[World, WhatsAppChatsState, UUID, UUID]
) -> None:
    world, state, _first, _ = chats
    await _ready_drawer(world, state, "payment", "known")
    state.pay_window_closed = True
    state._drawer_doubts = {state.draft_chat: {"the picker's": True}}
    state._unconfirmed_drawers = {state.draft_chat}
    monkeypatch.setattr(world.gateway, "mark_paid_without_message", lambda *a: None)

    events = await _drain(WhatsAppChatsState.mark_paid_silent.fn(state))

    assert _toasts(events)
    assert state.banner == UNCONFIRMED_NOTICE and not state._unconfirmed_drawers


def _nobody(monkeypatch: pytest.MonkeyPatch, meanwhile: Any) -> None:
    async def nobody(self: WhatsAppChatsState, tenant_id: UUID) -> None:
        meanwhile()

    monkeypatch.setattr(WhatsAppChatsState, "_acting_user", nobody)


@pytest.mark.parametrize("kind", _KINDS)
async def test_a_refused_retry_off_screen_does_not_speak_for_the_first_try(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    kind: str,
) -> None:
    world, state, _first, _ = chats
    method, handler, raised = await _ready_drawer(world, state, kind, "unknown")
    _refused_after(monkeypatch, world, method, raised, lambda: None)
    events = await _drain(handler(state))  # in doubt with its drawer on screen
    assert not _toasts(events) and state.banner == "" and not state._unconfirmed_drawers

    _nobody(monkeypatch, state.leave_screen)
    events = await _drain(handler(state))

    said = " ".join(_toasts(events))
    assert "No pudimos confirmar" in said and "no encontramos" not in said, said
    await _back_by_address(monkeypatch, state, "follow_address")
    state.set_payment_confirm_open(False)
    assert state.banner == UNCONFIRMED_NOTICE


@pytest.mark.parametrize("kind", ["template", "pick"])
async def test_a_refused_retry_with_its_drawer_closed_keeps_the_doubt(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    kind: str,
) -> None:
    world, state, _first, _ = chats
    method, handler, raised = await _ready_drawer(world, state, kind, "unknown")
    _refused_after(monkeypatch, world, method, raised, lambda: None)
    await _drain(handler(state))  # in doubt with its drawer on screen

    def close() -> None:
        state.close_picker() if kind == "pick" else state.set_templates_open(False)

    _nobody(monkeypatch, close)
    events = await _drain(handler(state))

    assert not _toasts(events)
    assert state.banner == UNCONFIRMED_NOTICE


@pytest.mark.parametrize("kind", _KINDS)
async def test_a_doubt_kept_on_screen_changes_nothing_there(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    kind: str,
) -> None:
    world, state, _first, _ = chats
    method, handler, _ = await _ready_drawer(world, state, kind, "unknown")
    _fail_once(monkeypatch, world, method, lambda: None)
    await _drain(handler(state))
    state.banner = UNCONFIRMED_NOTICE  # someone else's (an action that failed)

    await _drain(handler(state))

    assert state.banner == UNCONFIRMED_NOTICE and not state._drawer_doubts


@pytest.mark.parametrize(
    ("situation", "error", "expected"),
    [
        ("section", RuntimeError("x"), "No pudimos marcar el pago de Ana. Revisa ese chat."),
        ("other", RuntimeError("x"), "No pudimos marcar el pago de Ana. Revisa ese chat."),
        ("other", NoPendingPayment("x"), "El pago de Ana ya estaba marcado como recibido."),
    ],
)
async def test_marking_paid_silently_off_screen_never_speaks_of_a_message(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    situation: str,
    error: Exception,
    expected: str,
) -> None:
    world, state, _first, second = chats
    await _ready_drawer(world, state, "payment", "known")
    state.pay_window_closed = True

    def leave() -> None:
        _switch(state, second) if situation == "other" else _HIDE[situation](state)

    _refused_after(monkeypatch, world, "mark_paid_without_message", error, leave)

    events = await _drain(WhatsAppChatsState.mark_paid_silent.fn(state))

    said = _toasts(events)
    assert any(expected in line for line in said), said
    assert not any("envi" in line for line in said)
    assert not state._unconfirmed_drawers and state.banner == ""


@pytest.mark.parametrize("kind", _KINDS)
async def test_a_drawer_failure_does_not_end_a_composer_send_in_flight(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    kind: str,
) -> None:
    world, state, _first, second = chats
    method, handler, raised = await _ready_drawer(world, state, kind, "unknown")

    def meanwhile() -> None:
        _switch(state, second)
        state.sending, state._sending_chat = True, state.draft_chat

    _refused_after(monkeypatch, world, method, raised, meanwhile)

    await _drain(handler(state))

    assert state.sending


# --- a disconnected number ------------------------------------------------------------


def test_the_notice_says_the_team_fixes_it_and_links_to_the_card() -> None:
    assert ACCOUNT_BLOCKED_NOTICE == (
        "Este WhatsApp está desconectado y no puedes responder. "
        "Este arreglo lo hace el equipo de Qualify."
    )
    rendered = str(whatsapp_tab_chats._account_blocked())
    assert "Ir a Tus redes para avisar al equipo" in rendered and "/connections" in rendered
    assert RECONNECT_ACTION not in rendered


async def _refresh(state: WhatsAppChatsState, world: World, thread: UUID) -> None:
    """What the 15 s refresh does to the screen: the row and the bubbles, read again."""
    conv = world.gateway.conversation(TENANT, NUMBER, thread)
    state.thread_row = build_thread_row(conv.summary, now=NOW, zone=UTC)
    state._unsent = conv.unsent
    state._render_conversation()


async def test_the_refresh_closes_the_composer_of_a_disconnected_number(
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
) -> None:
    world, state, first, _ = chats
    await _refresh(state, world, first)
    assert state.can_compose and state.account_blocked_notice == ""

    world.repo.inactive_connections.add(NUMBER)
    world.store.unsent_rows[first] = [
        UnsentItem(id="o1", status="pending", text="Ya va", created_at=NOW),
        UnsentItem(
            id="o2",
            status="failed",
            text="Ayer",
            created_at=NOW,
            error_code="account_disconnected",
        ),
    ]
    await _refresh(state, world, first)

    assert not state.can_compose and state.account_blocked_notice == ACCOUNT_BLOCKED_NOTICE
    assert (state.thread_row.window_line, state.thread_row.window_line_tone) == (
        "WhatsApp desconectado: por ahora no puedes escribirle",
        "warn",
    )
    errors = {m.message_id: m.error_label for m in state.messages if m.is_outbound}
    assert errors == {
        "outbox-o1": UNSENT_DISCONNECTED,
        "outbox-o2": ACCOUNT_DISCONNECTED_LABEL,
    }


async def test_a_send_refused_as_disconnected_keeps_the_text(
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
) -> None:
    world, state, _first, _ = chats
    world.repo.inactive_connections.add(NUMBER)  # the screen has not refreshed yet
    state.draft_text = "Ya va"

    events = await _drain(WhatsAppChatsState.send_message.fn(state))

    assert WhatsAppChatsState.refresh in events
    assert world.outbox.rows == {}
    assert state.banner == ""  # the notice above the box says it, once
    assert state.draft_text == "Ya va" and not state.sending


def test_the_picker_words_it_without_the_approved_template_way_out() -> None:
    plan: Any = None
    assert pick_send_error(AccountDisconnected(), plan) == ACCOUNT_BLOCKED_NOTICE


@pytest.mark.parametrize("window", [timedelta(hours=1), timedelta(hours=30)])
async def test_payment_offers_only_marking_without_a_message(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    window: timedelta,
) -> None:
    world, state, _, _ = chats
    thread = world.thread(inbound_ago=window)
    world.repo.inactive_connections.add(NUMBER)
    _open(state, thread)
    await _refresh(state, world, thread)
    state.payment = dataclasses.replace(state.payment, can_confirm=True)
    marked: list[UUID] = []
    monkeypatch.setattr(
        world.gateway,
        "mark_paid_without_message",
        lambda tenant, number, chat, user: marked.append(chat),
    )
    row = state.thread_row

    state.open_payment_confirm()
    assert state.pay_window_closed and state.pay_error == PAYMENT_DISCONNECTED_NOTICE
    events = await _drain(WhatsAppChatsState.mark_paid_silent.fn(state))

    assert marked == [thread]
    assert PAYMENT_PAID_DISCONNECTED_TOAST in str(events)
    assert state.thread_row == row  # the window was not marked closed


@pytest.mark.parametrize(
    ("error", "notice"),
    [
        (
            AccountDisconnected(),
            "Este WhatsApp está desconectado: tu cliente no recibirá el aviso. "
            "Puedes marcar el pago igual.",
        ),
        (WindowClosed(None), PAYMENT_WINDOW_CLOSED),
    ],
)
async def test_a_refused_payment_message_refreshes_the_screen(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    error: Exception,
    notice: str,
) -> None:
    world, state, _first, _ = chats
    state.payment = dataclasses.replace(state.payment, can_confirm=True)
    state.open_payment_confirm()

    def refuse(*args: object, **kwargs: object) -> None:
        raise error  # it dropped (or closed) with the dialog open

    monkeypatch.setattr(world.gateway, "confirm_payment", refuse)

    events = await _drain(WhatsAppChatsState.confirm_payment.fn(state))

    assert WhatsAppChatsState.refresh in events
    assert state.pay_window_closed and state.pay_error == notice
    assert state.pay_confirm_open and not state.pay_busy
    assert not any("pagado" in str(event) for event in events)


def test_order_ready_lost_on_a_chat_switch_never_says_a_text_was_lost() -> None:
    assert switched_chat_toast("Ana", typed=False) == (
        "El aviso de pedido listo a Ana no se envió. Vuelve a ese chat y envíalo de nuevo."
    )
    assert "escribir" not in switched_chat_toast("", typed=False, unconfirmed=True)


def test_an_ambiguous_whatsapp_send_asks_to_check_before_resending() -> None:
    assert failure_label("send_ambiguous") == (
        "WhatsApp no confirmó este envío a tiempo. Puede haber salido: revisa la "
        "conversación antes de reenviarlo."
    )


@pytest.mark.parametrize(("account_ok", "label"), [(True, ""), (False, UNSENT_DISCONNECTED)])
def test_instagram_queued_bubble_says_when_the_account_is_down(
    account_ok: bool, label: str
) -> None:
    queued = IgUnsentItem(id="o1", status="pending", text="Ya va", created_at=NOW)
    [bubble] = build_instagram_conversation([], [queued], now=NOW, zone=UTC, account_ok=account_ok)
    assert bubble.error_label == label
    assert (bubble.tick_label == UNSENT_DISCONNECTED) is not account_ok


@pytest.mark.parametrize(
    ("status", "can_manage", "line"),
    [
        ("active", True, "Puedes escribirle hasta las 5:47 p. m."),
        ("active", False, "Puedes escribirle hasta las 5:47 p. m."),  # missing permission
        ("degraded", True, ""),
        ("revoked", False, ""),
    ],
)
def test_instagram_header_never_invites_to_write_on_a_disconnected_account(
    status: str, can_manage: bool, line: str
) -> None:
    state = ConversationsState()
    state.accounts = [
        dataclasses.replace(
            EMPTY_ACCOUNT, connection_id="c1", status=status, can_manage_dms=can_manage
        )
    ]
    state.selected_connection_id = "c1"
    state.rows = [
        dataclasses.replace(
            IG_THREAD, thread_id="t1", window_line="Puedes escribirle hasta las 5:47 p. m."
        )
    ]
    state.open_thread_id = "t1"

    assert state.open_thread.window_line == line


@pytest.mark.parametrize("path", ["send_message", "confirm_payment"])
async def test_a_refusal_shows_the_notice_even_if_the_refresh_is_skipped(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    path: str,
) -> None:
    world, state, _first, _ = chats
    state.payment = dataclasses.replace(state.payment, can_confirm=True)
    state.open_payment_confirm()
    state.draft_text = "Ya va"
    state._refreshing = True  # a heartbeat in flight: the refresh that follows does nothing

    def refuse(*args: object, **kwargs: object) -> None:
        raise AccountDisconnected()

    monkeypatch.setattr(world.gateway, "send_text", refuse)
    monkeypatch.setattr(world.gateway, "confirm_payment", refuse)

    await _drain(getattr(WhatsAppChatsState, path).fn(state))

    assert state.account_blocked_notice == ACCOUNT_BLOCKED_NOTICE and not state.can_compose
    assert (state.thread_row.window_line, state.thread_row.window_line_tone) == (
        DISCONNECTED_LINE,
        "warn",
    )


# --- the approved message of an expired chat (m-25418735) -----------------------------


def _expired_with_choice(state: WhatsAppChatsState) -> None:
    """An expired chat with the panel open on step 2, everything filled."""
    state.thread_row = dataclasses.replace(state.thread_row, window_open=False)
    state._apply_template_options(_options(with_ask=False))
    state._choose(str(FOLLOWUP))
    state.tpl_open = True


async def test_an_approved_message_that_went_takes_the_panels_address_with_it(
    monkeypatch: pytest.MonkeyPatch, chats: tuple[World, WhatsAppChatsState, UUID, UUID]
) -> None:
    """Left in the address, a reload reopened the panel ready to send it a second time."""
    world, state, _first, _ = chats
    _expired_with_choice(state)
    monkeypatch.setattr(world.gateway, "send_template", lambda *args: None)

    events = await _drain(WhatsAppChatsState.send_template.fn(state))

    assert not state.tpl_open
    assert any("mensaje-chat" in str(event) and "history.go" in str(event) for event in events)


@pytest.mark.parametrize("reopened", [False, True], ids=["switched", "other chat's panel"])
async def test_a_message_that_went_after_a_chat_switch_leaves_the_panel_of_now_alone(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    reopened: bool,
) -> None:
    world, state, _first, second = chats
    _expired_with_choice(state)

    def switching(*args: object) -> None:
        state._reset_templates()
        _open(state, second)
        if reopened:
            _expired_with_choice(state)

    monkeypatch.setattr(world.gateway, "send_template", switching)

    events = await _drain(WhatsAppChatsState.send_template.fn(state))

    assert state.tpl_open is reopened
    assert state.tpl_selected == (str(FOLLOWUP) if reopened else "")
    assert not any("history.go" in str(event) for event in events)


@pytest.mark.parametrize("asked", [False, True])
def test_an_address_without_the_panel_closes_it_in_the_same_update(
    chats: tuple[World, WhatsAppChatsState, UUID, UUID], asked: bool
) -> None:
    """Left to the chained restore, its step marker wrote the panel back on «atrás»."""
    _world, state, _first, _ = chats
    _expired_with_choice(state)
    state.flow_ready = True
    params = {"cuenta": str(NUMBER), "chat": state.open_thread_id}
    if asked:
        params |= {"flujo": "mensaje-chat", "paso": "1"}

    state.follow_address(params)

    assert state.tpl_open is state.flow_ready is asked


def _at(state: WhatsAppChatsState, thread: UUID, flow: str = "") -> None:
    """The tab's address: this chat, with `flow`'s panel at its first step when given."""
    path = f"/responder?tab=mensajes&cuenta={NUMBER}&chat={thread}"
    if flow:
        path += f"&flujo={flow}&paso=1"
    state.router = RouterData.from_router_data({"asPath": path, "pathname": "/responder"})


@pytest.mark.parametrize("switched", [False, True])
async def test_an_address_never_reopens_the_panel_of_a_message_that_went(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    switched: bool,
) -> None:
    """The browser's «adelante» (and a reload) brought it back, ready to send it again."""
    world, state, first, second = chats
    _expired_with_choice(state)

    def send(*args: object) -> None:
        if switched:
            state._reset_templates()
            _open(state, second)

    monkeypatch.setattr(world.gateway, "send_template", send)
    await _drain(WhatsAppChatsState.send_template.fn(state))
    _open(state, first)
    state.thread_row = dataclasses.replace(state.thread_row, window_open=False)
    state._apply_template_options(_options(with_ask=False))
    _at(state, first, "mensaje-chat")

    event = state.restore_flow()
    state._apply_flow_step()  # a list that finishes loading opens nothing either

    assert not state.tpl_open and not state.flow_ready
    assert "history.go" in str(event)

    state.open_templates()  # asked for with the button: the address may follow again
    state.tpl_open = state.flow_ready = False
    state.restore_flow()

    assert state.tpl_open and state.flow_ready


@pytest.mark.parametrize("order", ["in turns", "stacked"])
def test_the_hand_over_renames_the_address_and_survives_a_double_entry(
    chats: tuple[World, WhatsAppChatsState, UUID, UUID], order: str
) -> None:
    """One pop entered the page twice and the second entry closed the panel: no pop now."""
    _world, state, first, _ = chats
    params = {"cuenta": str(NUMBER), "chat": str(first), "flujo": "mensaje-chat", "paso": "1"}
    _at(state, first, "enviar")
    state.pick_window_closed, state._pick_thread = True, str(first)

    script = str(state.pick_to_templates()[0])
    state.tpl_open = state.flow_ready = True  # `open_templates`

    assert "replaceState" in script and "history.go" not in script

    _at(state, first, "mensaje-chat")
    if order == "in turns":
        for _ in range(2):
            state.follow_address(params)
            state.restore_flow()
    else:
        state.follow_address(params)
        state.follow_address(params)
        state.restore_flow()
        state.restore_flow()
    assert state.tpl_open

    _at(state, first)
    state.follow_address({"cuenta": str(NUMBER), "chat": str(first)})
    assert not state.tpl_open and not state.flow_ready


def test_a_disconnected_number_turns_the_approved_message_off_and_back_on(
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
) -> None:
    _world, state, first, _ = chats
    _expired_with_choice(state)
    assert state.can_send_template

    state._mark_disconnected(str(first))
    state.tpl_open = False

    assert not state.can_send_template and state.tpl_hint == ""
    assert state.open_templates() is None and not state.tpl_open
    state.back_to_templates()
    assert state.tpl_hint == ""  # the notice alone says why, on step 1 too

    state.thread_row = dataclasses.replace(state.thread_row, account_ok=True)
    state._choose(str(FOLLOWUP))
    assert state.can_send_template
    assert state.open_templates() is not None and state.tpl_open


def test_the_expired_chat_button_and_the_panel_show_the_disconnection() -> None:
    button = str(whatsapp_tab_chats._expired_composer())
    assert re.search(r"disabled:[^,}]*account_blocked_notice", button)
    footer = str(whatsapp_tab_chats._templates_footer())
    assert "account_blocked_notice" in footer and "/connections" in footer


_TEMPLATE_DOWN_TOAST = str(
    rx.toast.error(
        "El mensaje aprobado a Ana no se envió: ese WhatsApp está desconectado. "
        "Avisa al equipo de Qualify desde Tus redes.",
        duration=_TOAST_MS * 2,
    ).args
)


def _toast_args(events: list[Any]) -> list[str]:
    """What each toast says and for how long (the event's own repr carries addresses)."""
    return [str(event.args) for event in events if "toast" in str(event)]


@pytest.mark.parametrize("switched", [False, True])
async def test_an_approved_message_refused_as_disconnected(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    switched: bool,
) -> None:
    world, state, first, second = chats
    _expired_with_choice(state)
    state.thread_row = dataclasses.replace(state.thread_row, title="Ana")

    def refuse(*args: object, **kwargs: object) -> None:
        if switched:
            _switch(state, second)  # as the screen does: the drawers are reset
        raise AccountDisconnected()

    monkeypatch.setattr(world.gateway, "send_template", refuse)

    events = await _drain(WhatsAppChatsState.send_template.fn(state))

    assert WhatsAppChatsState.refresh in events
    assert state.tpl_error == "" and not state.tpl_sending
    assert bool(_toasts(events)) is switched
    assert state.banner == ""
    if switched:
        assert _toast_args(events) == [_TEMPLATE_DOWN_TOAST]
        assert state.thread_row.account_ok  # the other chat is left as it was
    else:
        assert state.tpl_open and state.account_blocked_notice == ACCOUNT_BLOCKED_NOTICE
        assert not state.can_send_template


@pytest.mark.parametrize("hide", _HIDE)
async def test_an_approved_message_refused_as_disconnected_in_a_hidden_chat(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    hide: str,
) -> None:
    world, state, _first, _ = chats
    method, handler, _ = await _ready_drawer(world, state, "template", "known")
    _refused_after(monkeypatch, world, method, AccountDisconnected(), lambda: _HIDE[hide](state))

    events = await _drain(handler(state))

    assert _toast_args(events) == [_TEMPLATE_DOWN_TOAST]
    assert state.banner == "" and state.tpl_error == "" and not state.tpl_sending


@pytest.mark.parametrize("gone", ["closed", "reopened"])
async def test_an_approved_message_refused_as_disconnected_after_its_drawer_is_gone(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    gone: str,
) -> None:
    world, state, _first, second = chats
    method, handler, _ = await _ready_drawer(world, state, "template", "known")
    chat = UUID(state.open_thread_id)

    def meanwhile() -> None:
        if gone == "closed":
            state.tpl_open = False
            return
        _switch(state, second)
        _switch(state, chat)

    _refused_after(monkeypatch, world, method, AccountDisconnected(), meanwhile)

    events = await _drain(handler(state))

    assert not _toasts(events)
    assert state.banner == (
        "El mensaje aprobado a Ana no se envió: ese WhatsApp está desconectado. "
        "Avisa al equipo de Qualify desde Tus redes."
    )
    assert state.banner_tone == "warn" and state.tpl_error == "" and not state.tpl_sending


async def test_a_disconnected_refusal_leaves_the_other_chats_send_alone(
    monkeypatch: pytest.MonkeyPatch, chats: tuple[World, WhatsAppChatsState, UUID, UUID]
) -> None:
    world, state, _first, second = chats
    method, handler, _ = await _ready_drawer(world, state, "template", "known")

    def meanwhile() -> None:
        _switch(state, second)
        state.tpl_sending = True  # the other chat's own send

    _refused_after(monkeypatch, world, method, AccountDisconnected(), meanwhile)

    await _drain(handler(state))

    assert state.tpl_sending


async def test_a_disconnected_retry_drops_the_approved_messages_earlier_doubt(
    monkeypatch: pytest.MonkeyPatch, chats: tuple[World, WhatsAppChatsState, UUID, UUID]
) -> None:
    world, state, _first, _ = chats
    method, handler, raised = await _ready_drawer(world, state, "template", "unknown")
    _then(
        monkeypatch,
        world,
        method,
        (state.leave_screen, raised),
        (lambda: None, AccountDisconnected()),
    )
    await _drain(handler(state))
    assert state._drawer_doubts and state._unconfirmed_drawers

    await _drain(handler(state))  # the same request key

    assert not state._drawer_doubts and not state._unconfirmed_drawers


async def _templates_drawer_ready(world: World, state: WhatsAppChatsState) -> str:
    """The approved-message drawer open on step 2, writing its history step."""
    await _ready_drawer(world, state, "template", "known")
    state.tpl_reviewing = True
    state.flow_ready = True
    return state.tpl_selected


@pytest.mark.parametrize("hide", _HIDE)
async def test_a_hidden_chats_drawer_stops_writing_its_history_step(
    chats: tuple[World, WhatsAppChatsState, UUID, UUID], hide: str
) -> None:
    world, state, _first, _ = chats
    await _templates_drawer_ready(world, state)

    _HIDE[hide](state)

    # Leaving the page keeps the drawer; an address without it (the other tab) closes it.
    assert not state.flow_ready and state.tpl_open is (hide == "section")


@pytest.mark.parametrize("with_step", [False, True])
async def test_back_on_the_chat_the_address_decides_the_drawer(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    with_step: bool,
) -> None:
    world, state, _first, _ = chats
    chosen = await _templates_drawer_ready(world, state)
    state.leave_screen()
    params = {"cuenta": str(NUMBER), "chat": state.open_thread_id}
    if with_step:
        params |= {"flujo": "mensaje-chat", "paso": "2", "objeto": chosen}
    url = type("Url", (), {"query_parameters": params})()
    router = type("Router", (), {"url": url})()
    monkeypatch.setattr(WhatsAppChatsState, "router", property(lambda self: router))

    state.follow_address(params)
    events = await WhatsAppChatsState.restore_inbox_address.fn(state)
    assert WhatsAppChatsState.restore_flow in events
    state.restore_flow()

    assert (state.tpl_open, state.flow_ready) == (with_step, with_step)
    if with_step:
        assert state.tpl_selected == chosen and state.tpl_reviewing


async def test_a_chat_never_hidden_keeps_its_drawer_ready(
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
) -> None:
    world, state, _first, _ = chats
    await _templates_drawer_ready(world, state)

    step = {"flujo": "mensaje-chat", "paso": "2"}  # what an open drawer writes
    state.follow_address({"cuenta": str(NUMBER), "chat": state.open_thread_id} | step)

    assert state.flow_ready and state.tpl_open


def test_the_send_panel_cannot_lead_to_the_approved_message_while_disconnected(
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
) -> None:
    _world, state, first, _ = chats
    state.pick_open = True
    state.pick_window_closed = True
    state._mark_disconnected(str(first))

    assert state.pick_to_templates() is None
    assert state.pick_open and state.pick_window_closed  # the reason stays on screen
    footer = str(whatsapp_tab_chats._pick_footer())
    assert re.search(r"disabled:[^,}]*account_blocked_notice", footer)
    assert "/connections" in footer


# --- a certain refusal never takes down the doubt; a stale one goes with the retry ---------

_DISCONNECTED_TEMPLATE = (
    "El mensaje aprobado a Ana no se envió: ese WhatsApp está desconectado. "
    "Avisa al equipo de Qualify desde Tus redes."
)
_CERTAIN = [
    ("template", ValueError("x")),
    ("template", AccountDisconnected()),
    ("pick", WindowClosed(None)),
    ("payment", WindowClosed(None)),
]


def _drop_drawer(state: WhatsAppChatsState, kind: str) -> None:
    if kind == "template":
        state.set_templates_open(False)
    elif kind == "pick":
        state.close_picker()
    else:
        state._reset_payment_confirm()  # a busy sheet has no way out by the screen


@pytest.mark.parametrize("showing", [UNCONFIRMED_NOTICE, "Otro aviso"])
@pytest.mark.parametrize(("kind", "error"), _CERTAIN)
async def test_a_certain_refusal_never_takes_down_the_unconfirmed_notice(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    kind: str,
    error: Exception,
    showing: str,
) -> None:
    world, state, _first, _ = chats
    method, handler, _ = await _ready_drawer(world, state, kind, "known")

    def meanwhile() -> None:
        _drop_drawer(state, kind)
        state.banner = showing

    _refused_after(monkeypatch, world, method, error, meanwhile)

    events = await _drain(handler(state))

    if showing == UNCONFIRMED_NOTICE:
        assert state.banner == UNCONFIRMED_NOTICE
        said = _toast_args(events)
        assert len(said) == 1 and "Ana" in said[0] and "8000" in said[0]
    else:
        assert "Ana" in state.banner and not _toasts(events)
    assert not state._unconfirmed_drawers and not state._drawer_doubts


@pytest.mark.parametrize(
    ("kind", "error"),
    [("template", AccountDisconnected()), *_CERTAIN[2:]],
)
async def test_a_retry_that_settles_its_own_doubt_says_so_in_the_banner(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    kind: str,
    error: Exception,
) -> None:
    world, state, _first, _ = chats
    method, handler, raised = await _ready_drawer(world, state, kind, "unknown")

    def meanwhile() -> None:
        _drop_drawer(state, kind)
        state.banner = UNCONFIRMED_NOTICE

    _then(monkeypatch, world, method, (state.leave_screen, raised), (meanwhile, error))
    await _drain(handler(state))
    await _back_by_address(monkeypatch, state, "follow_address")

    events = await _drain(handler(state))  # the same request key

    assert "no se envió" in state.banner or "se envió y el pago" in state.banner
    assert not _toasts(events) and not state._drawer_doubts


async def _refused_banner(
    monkeypatch: pytest.MonkeyPatch, world: World, state: WhatsAppChatsState, kind: str
) -> tuple[str, Any]:
    """A send refused with its drawer closed: the chat's banner says it. Returns the
    gateway method, now working again, and the handler."""
    method, handler, known = await _ready_drawer(world, state, kind, "known")
    _refused_after(monkeypatch, world, method, known, lambda: _drop_drawer(state, kind))
    await _drain(handler(state))
    assert "no se envió" in state.banner
    monkeypatch.setattr(world.gateway, method, lambda *args, **kwargs: uuid4())
    state.thread_row = dataclasses.replace(state.thread_row, window_open=kind == "pick")
    return method, handler


def _open_again(state: WhatsAppChatsState, kind: str, template_id: str = "") -> None:
    if kind == "pick":
        state.open_pick(PICK_MENU)
        state.pick_menu = dataclasses.replace(state.pick_menu, present=True, empty=False)
    else:
        state.open_templates()
        state.choose_template(template_id)


@pytest.mark.parametrize("showing", ["refused", "unconfirmed", "after_another_chat"])
@pytest.mark.parametrize("kind", ["template", "pick"])
async def test_the_same_thing_going_later_takes_the_refusal_down(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    kind: str,
    showing: str,
) -> None:
    world, state, _first, second = chats
    _, handler = await _refused_banner(monkeypatch, world, state, kind)
    refused, chat, row = state.banner, UUID(state.open_thread_id), state.thread_row
    template_id = str(state._tpl_options[0].template_id) if kind == "template" else ""
    options, choices = state._tpl_options, state.tpl_choices
    if showing == "unconfirmed":
        state.banner = UNCONFIRMED_NOTICE
    elif showing == "after_another_chat":
        _switch(state, second)
        _switch(state, chat)
        state.thread_row, state.banner = row, refused  # the same words, not remembered
        state._tpl_options, state.tpl_choices = options, choices
    _open_again(state, kind, template_id)

    await _drain(handler(state))

    expected = {"refused": "", "unconfirmed": UNCONFIRMED_NOTICE, "after_another_chat": refused}
    assert state.banner == expected[showing]


async def test_another_thing_going_leaves_the_refusal_up(
    monkeypatch: pytest.MonkeyPatch, chats: tuple[World, WhatsAppChatsState, UUID, UUID]
) -> None:
    world, state, _first, _ = chats
    _, handler = await _refused_banner(monkeypatch, world, state, "template")
    refused = state.banner
    other = dataclasses.replace(state._tpl_options[0], template_id=uuid4())
    state._tpl_options = [*state._tpl_options, other]
    _open_again(state, "template", str(other.template_id))

    await _drain(handler(state))

    assert state.banner == refused


async def test_an_approved_message_refused_as_disconnected_goes_down_on_the_retry(
    monkeypatch: pytest.MonkeyPatch, chats: tuple[World, WhatsAppChatsState, UUID, UUID]
) -> None:
    world, state, _first, _ = chats
    method, handler, _ = await _ready_drawer(world, state, "template", "known")
    template_id = state.tpl_selected
    close = lambda: state.set_templates_open(False)  # noqa: E731
    _refused_after(monkeypatch, world, method, AccountDisconnected(), close)
    await _drain(handler(state))
    assert state.banner == _DISCONNECTED_TEMPLATE

    monkeypatch.setattr(world.gateway, method, lambda *args, **kwargs: uuid4())
    state.thread_row = dataclasses.replace(state.thread_row, account_ok=True)
    _open_again(state, "template", template_id)
    await _drain(handler(state))

    assert state.banner == ""


def test_what_a_pick_is_about() -> None:
    def about(source: str, item: str = "", photo: str = "") -> str:
        plan = PickSend(1, source, "t", "c", "k", item_id=item, photo_hash=photo)
        return pick_about(plan)

    assert about("products", "1") == about("products", "1") != about("products", "2")
    assert about("products", "1") != about("pieces", "1")
    assert about("photo", photo="a") == about("photo", photo="a") != about("photo", photo="b")


@pytest.mark.parametrize("hide", _HIDE)
@pytest.mark.parametrize(("kind", "error"), _CERTAIN)
async def test_a_certain_refusal_keeps_the_notice_waiting_in_a_hidden_chat(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    kind: str,
    error: Exception,
    hide: str,
) -> None:
    world, state, _first, _ = chats
    method, handler, _ = await _ready_drawer(world, state, kind, "known")

    def meanwhile() -> None:
        _drop_drawer(state, kind)
        _HIDE[hide](state)
        state.banner = UNCONFIRMED_NOTICE

    _refused_after(monkeypatch, world, method, error, meanwhile)

    events = await _drain(handler(state))

    assert state.banner == UNCONFIRMED_NOTICE
    said = _toast_args(events)
    assert len(said) == 1 and "Ana" in said[0]


# --- the doubt still waiting, and several things under one refusal (m-25422579) ----------


async def test_a_refusal_after_another_picks_doubt_leaves_that_warning_to_come(
    monkeypatch: pytest.MonkeyPatch, chats: tuple[World, WhatsAppChatsState, UUID, UUID]
) -> None:
    world, state, _first, _ = chats
    method, handler, _ = await _ready_drawer(world, state, "pick", "known")
    second: list[Any] = []

    def first_in_flight() -> None:  # A: its panel closes, then B goes out
        state.close_picker()
        _open_again(state, "pick")
        second.extend(asyncio.run(_drain(handler(state))))

    hide = lambda: _HIDE["section"](state)  # noqa: E731
    _then(
        monkeypatch,
        world,
        method,
        (first_in_flight, WindowClosed(None)),
        (hide, RuntimeError("x")),
    )

    events = await _drain(handler(state))
    await _back_by_address(monkeypatch, state, "follow_address")

    assert len(_toast_args(second)) == 1 and len(_toast_args(events)) == 1
    assert state.banner == UNCONFIRMED_NOTICE


@pytest.mark.parametrize("waiting", ["_unconfirmed_drawers", "_unconfirmed"])
@pytest.mark.parametrize(("kind", "error"), _CERTAIN)
async def test_a_certain_refusal_is_only_a_toast_while_a_doubt_waits(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    kind: str,
    error: Exception,
    waiting: str,
) -> None:
    world, state, _first, _ = chats
    method, handler, _ = await _ready_drawer(world, state, kind, "known")

    def meanwhile() -> None:
        _drop_drawer(state, kind)
        setattr(state, waiting, {state.draft_chat})
        state.banner = "Otro aviso"

    _refused_after(monkeypatch, world, method, error, meanwhile)

    events = await _drain(handler(state))

    assert state.banner == "Otro aviso"
    said = _toast_args(events)
    assert len(said) == 1 and "Ana" in said[0]


def _product(
    monkeypatch: pytest.MonkeyPatch, state: WhatsAppChatsState, item: str, caption: str
) -> None:
    """The «+» panel on «Revisa y envía» for one product."""
    monkeypatch.setattr(WhatsAppChatsState, "pick_can_send", property(lambda self: True))
    state.open_pick(PICK_PRODUCTS)
    state.pick_selected, state.pick_caption = item, caption


async def _send_product(
    monkeypatch: pytest.MonkeyPatch,
    world: World,
    state: WhatsAppChatsState,
    item: str,
    caption: str = "",
    *,
    goes: bool,
) -> None:
    """One product sent: it goes, or is refused with its panel closed mid-send."""

    def send(*args: object, **kwargs: object) -> UUID:
        if goes:
            return uuid4()
        state.close_picker()
        raise AttachmentRefused("unreadable")

    monkeypatch.setattr(world.gateway, "send_product", send)
    _product(monkeypatch, state, item, caption)
    await _drain(WhatsAppChatsState.send_pick.fn(state))


async def test_the_refusal_stays_until_every_product_it_names_went(
    monkeypatch: pytest.MonkeyPatch, chats: tuple[World, WhatsAppChatsState, UUID, UUID]
) -> None:
    world, state, _first, _ = chats
    a, b = str(uuid4()), str(uuid4())
    await _send_product(monkeypatch, world, state, a, goes=False)
    refused = state.banner
    await _send_product(monkeypatch, world, state, b, goes=False)
    assert "no se envió" in refused and state.banner == refused

    await _send_product(monkeypatch, world, state, b, goes=True)
    assert state.banner == refused
    await _send_product(monkeypatch, world, state, a, goes=True)
    assert state.banner == ""


async def test_the_same_product_with_another_caption_leaves_the_refusal_up(
    monkeypatch: pytest.MonkeyPatch, chats: tuple[World, WhatsAppChatsState, UUID, UUID]
) -> None:
    world, state, _first, _ = chats
    item = str(uuid4())
    await _send_product(monkeypatch, world, state, item, "Hoy 2x1", goes=False)
    refused = state.banner

    await _send_product(monkeypatch, world, state, item, "Mañana", goes=True)

    assert "no se envió" in refused and state.banner == refused


async def test_an_unidentified_refusal_keeps_the_banner_from_clearing(
    monkeypatch: pytest.MonkeyPatch, chats: tuple[World, WhatsAppChatsState, UUID, UUID]
) -> None:
    world, state, _first, _ = chats
    item = str(uuid4())
    with monkeypatch.context() as unreadable:
        unreadable.setattr(state_module, "pick_about", lambda plan: "")
        await _send_product(monkeypatch, world, state, str(uuid4()), goes=False)
    refused = state.banner
    await _send_product(monkeypatch, world, state, item, goes=False)

    await _send_product(monkeypatch, world, state, item, goes=True)

    assert "no se envió" in refused and state.banner == refused


async def test_the_same_template_with_other_values_leaves_the_refusal_up(
    monkeypatch: pytest.MonkeyPatch, chats: tuple[World, WhatsAppChatsState, UUID, UUID]
) -> None:
    world, state, _first, _ = chats
    _, handler = await _refused_banner(monkeypatch, world, state, "template")
    refused = state.banner
    state.open_templates()
    state.choose_template(str(state._tpl_options[0].template_id))
    state.set_template_value(state.tpl_fields[0].id, "otra persona")

    await _drain(handler(state))

    assert state.banner == refused


# --- a waiting doubt behind a refusal's banner (m-25422579) -----------------------------


async def _refused_then_doubt(
    monkeypatch: pytest.MonkeyPatch,
    world: World,
    state: WhatsAppChatsState,
    way: str = "follow_address",
    hide: str = "section",
    banner: str = "",
) -> str:
    """Product A refused with its panel closed, product B unknown with the chat hidden, and
    back on the chat. `banner`: another notice up by then. Returns A's id."""
    a = str(uuid4())
    await _send_product(monkeypatch, world, state, a, goes=False)
    assert "no se envió" in state.banner

    def unknown() -> None:
        _HIDE[hide](state)
        state.banner = banner or state.banner

    _refused_after(monkeypatch, world, "send_product", RuntimeError("x"), unknown)
    _product(monkeypatch, state, str(uuid4()), "")
    await _drain(WhatsAppChatsState.send_pick.fn(state))
    await _back_by_address(monkeypatch, state, way)
    return a


@pytest.mark.parametrize("hide", _HIDE)
@pytest.mark.parametrize("way", ["follow_address", "restore_inbox_address"])
async def test_a_waiting_doubt_takes_the_place_of_a_refusal(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    way: str,
    hide: str,
) -> None:
    world, state, _first, _ = chats

    a = await _refused_then_doubt(monkeypatch, world, state, way, hide)

    assert state.banner == UNCONFIRMED_NOTICE and not state._unconfirmed_drawers
    await _send_product(monkeypatch, world, state, a, goes=True)
    assert state.banner == UNCONFIRMED_NOTICE  # A going says nothing about B
    state.dismiss_banner()
    assert state.banner == ""


async def test_another_notice_holds_the_doubt_until_it_is_dismissed(
    monkeypatch: pytest.MonkeyPatch, chats: tuple[World, WhatsAppChatsState, UUID, UUID]
) -> None:
    world, state, _first, _ = chats
    await _refused_then_doubt(monkeypatch, world, state, banner="Otro aviso")
    assert state.banner == "Otro aviso"

    state.dismiss_banner()

    assert state.banner == UNCONFIRMED_NOTICE and not state._unconfirmed_drawers


async def test_the_refused_thing_going_shows_the_doubt_held_back(
    monkeypatch: pytest.MonkeyPatch, chats: tuple[World, WhatsAppChatsState, UUID, UUID]
) -> None:
    world, state, _first, _ = chats
    a = str(uuid4())
    await _send_product(monkeypatch, world, state, a, goes=False)
    state._unconfirmed_drawers = {state.draft_chat}

    await _send_product(monkeypatch, world, state, a, goes=True)

    assert state.banner == UNCONFIRMED_NOTICE and not state._unconfirmed_drawers


def test_dismissing_the_unconfirmed_notice_does_not_bring_it_back(
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
) -> None:
    _world, state, _first, _ = chats
    state.banner = UNCONFIRMED_NOTICE
    state._unconfirmed_drawers = {state.draft_chat}

    state.dismiss_banner()

    assert state.banner == "" and not state._unconfirmed_drawers


async def test_dismissing_a_notice_leaves_the_payment_sheet_to_say_the_doubt(
    monkeypatch: pytest.MonkeyPatch, chats: tuple[World, WhatsAppChatsState, UUID, UUID]
) -> None:
    world, state, _first, _ = chats
    method, handler, raised = await _ready_drawer(world, state, "payment", "unknown")
    _refused_after(monkeypatch, world, method, raised, state.leave_screen)
    await _drain(handler(state))
    await _back_by_address(monkeypatch, state, "follow_address")
    assert state.pay_confirm_open and state.pay_error == PAYMENT_UNCONFIRMED
    state.banner = "Otro aviso"

    state.dismiss_banner()

    assert state.banner == ""
    state.set_payment_confirm_open(False)
    assert state.banner == UNCONFIRMED_NOTICE


@pytest.mark.parametrize("outcome", ["unconfirmed", "refused", "queued"])
async def test_a_panel_closed_mid_send_says_a_doubt_and_only_a_queued_send_stays_closed(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    outcome: str,
) -> None:
    world, state, _first, _ = chats
    await _templates_drawer_ready(world, state)
    error = {"unconfirmed": OSError("lost"), "refused": MissingValues("x"), "queued": None}

    def send(*_args: object) -> None:
        state.set_templates_open(False)  # ✕ while WhatsApp is still answering
        if error[outcome] is not None:
            raise error[outcome]

    monkeypatch.setattr(state_module.gateway(), "send_template", send)
    thread = state.open_thread_id

    await _drain(WhatsAppChatsState.send_template.fn(state))

    assert not state.tpl_open
    assert state.tpl_error == (UNCONFIRMED_NOTICE if outcome == "unconfirmed" else "")
    assert (thread in state._tpl_sent_threads) is (outcome == "queued")


@pytest.mark.parametrize("closed", ["✕", "tab"])
async def test_a_sent_message_is_not_left_chosen_in_a_panel_closed_mid_send(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    closed: str,
) -> None:
    world, state, _first, _ = chats
    await _templates_drawer_ready(world, state)

    def send(*_args: object) -> None:
        if closed == "✕":
            state.set_templates_open(False)
        else:
            state.follow_address({"tab": "comentarios"})

    monkeypatch.setattr(state_module.gateway(), "send_template", send)

    await _drain(WhatsAppChatsState.send_template.fn(state))

    assert (state.tpl_selected, state.tpl_reviewing, state._tpl_request_key) == ("", False, "")


async def test_another_message_chosen_mid_send_survives_and_keeps_its_steps(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
) -> None:
    world, state, _first, _ = chats
    await _templates_drawer_ready(world, state)
    other = dataclasses.replace(state._tpl_options[0], template_id=uuid4())
    state._tpl_options = [*state._tpl_options, other]

    def send(*_args: object) -> None:
        state.set_templates_open(False)
        state.open_templates()
        state.choose_template(str(other.template_id))

    monkeypatch.setattr(state_module.gateway(), "send_template", send)
    thread = state.open_thread_id

    await _drain(WhatsAppChatsState.send_template.fn(state))

    assert state.tpl_open and state.tpl_selected == str(other.template_id)
    assert state._tpl_request_key
    assert thread not in state._tpl_sent_threads  # «atrás» still shows this panel's step 1


async def test_an_unconfirmed_message_warns_in_the_chat_once_its_choice_is_dropped(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
) -> None:
    world, state, _first, _ = chats
    await _templates_drawer_ready(world, state)

    def send(*_args: object) -> None:
        raise OSError("lost")

    monkeypatch.setattr(state_module.gateway(), "send_template", send)
    connection, thread = state._connection_id, state.open_thread_id
    await _drain(WhatsAppChatsState.send_template.fn(state))
    assert state.tpl_error and state.banner == ""  # the open panel says it, nothing else

    state._close_here()  # «atrás» to the list
    state._change_chat(connection, thread)
    state._warn_drawer_doubt()  # what loading the chat does

    assert state.banner == UNCONFIRMED_NOTICE


async def _unconfirmed_in_the_open_panel(
    monkeypatch: pytest.MonkeyPatch, world: World, state: WhatsAppChatsState
) -> tuple[str, str]:
    """A fails unconfirmed in its open panel, which lists B too; «Atrás» to step 1."""
    first = await _templates_drawer_ready(world, state)
    other = dataclasses.replace(state._tpl_options[0], template_id=uuid4())
    state._tpl_options = [*state._tpl_options, other]

    def send(*_args: object) -> None:
        raise OSError("lost")

    monkeypatch.setattr(state_module.gateway(), "send_template", send)
    await _drain(WhatsAppChatsState.send_template.fn(state))
    state.back_to_templates()
    return first, str(other.template_id)


async def test_the_doubt_follows_its_message_through_another_choice(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
) -> None:
    world, state, _first, _ = chats
    first, other = await _unconfirmed_in_the_open_panel(monkeypatch, world, state)
    connection, thread = state._connection_id, state.open_thread_id

    state.choose_template(other)
    assert state.tpl_error == "" and state.banner == ""
    field = state.tpl_fields[0].id
    state.set_template_value(field, "Beto")
    state.back_to_templates()
    state.choose_template(other)
    assert state._tpl_values[field] == "Beto" and state.tpl_error == ""

    state.back_to_templates()
    state.choose_template(first)
    assert state.tpl_error == UNCONFIRMED_NOTICE and state.banner == ""
    state.back_to_templates()
    state.choose_template(first)  # the same one again
    assert state.tpl_error == UNCONFIRMED_NOTICE

    state._close_here()
    state._change_chat(connection, thread)
    state._warn_drawer_doubt()
    assert state.banner == UNCONFIRMED_NOTICE


async def test_a_doubtful_message_that_leaves_the_list_still_warns(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
) -> None:
    world, state, _first, _ = chats
    first, other = await _unconfirmed_in_the_open_panel(monkeypatch, world, state)
    left = [o for o in state._tpl_options if str(o.template_id) == other]

    state._apply_template_options(
        SimpleNamespace(
            options=left,
            promotions_blocked=False,
            consent_request=None,
            has_followups=True,
            permission=SimpleNamespace(value="x"),
        )
    )

    assert not state.tpl_selected
    assert state.draft_chat in state._unconfirmed_drawers


async def test_the_same_message_chosen_again_mid_send_is_marked_sent(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
) -> None:
    world, state, _first, _ = chats
    chosen = await _templates_drawer_ready(world, state)

    def send(*_args: object) -> None:
        state._clear_template_choice()  # left and came back: «adelante» picks it again
        state.choose_template(chosen)

    monkeypatch.setattr(state_module.gateway(), "send_template", send)
    thread = state.open_thread_id

    await _drain(WhatsAppChatsState.send_template.fn(state))

    assert thread in state._tpl_sent_threads


@pytest.mark.parametrize("then", ["reopened", "closed"])
async def test_a_doubt_is_said_on_the_same_message_chosen_again_mid_send(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    then: str,
) -> None:
    world, state, _first, _ = chats
    chosen = await _templates_drawer_ready(world, state)

    def send(*_args: object) -> None:
        state._clear_template_choice()
        state.choose_template(chosen)  # a new key, before anyone knows
        if then == "closed":
            state.set_templates_open(False)
        raise OSError("lost")

    monkeypatch.setattr(state_module.gateway(), "send_template", send)

    await _drain(WhatsAppChatsState.send_template.fn(state))

    assert state.tpl_error == UNCONFIRMED_NOTICE


async def test_a_message_that_went_while_the_panel_was_loading_is_marked_sent(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
) -> None:
    world, state, _first, _ = chats
    await _templates_drawer_ready(world, state)

    def send(*_args: object) -> None:
        state._clear_template_choice()
        state.open_templates()
        state.tpl_loading = True

    monkeypatch.setattr(state_module.gateway(), "send_template", send)
    thread = state.open_thread_id

    await _drain(WhatsAppChatsState.send_template.fn(state))

    assert thread in state._tpl_sent_threads


@pytest.mark.parametrize("values", ["prefill", "just sent", "typed"])
async def test_a_queued_message_chosen_again_mid_send_is_not_left_ready_to_send(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    values: str,
) -> None:
    world, state, _first, _ = chats
    chosen = await _templates_drawer_ready(world, state)
    field = state.tpl_fields[0].id
    state.set_template_value(field, "Ana María")

    def send(*_args: object) -> None:
        state._clear_template_choice()
        state.choose_template(chosen)
        if values != "prefill":
            state.set_template_value(field, "Ana María" if values == "just sent" else "Beto")

    monkeypatch.setattr(state_module.gateway(), "send_template", send)
    thread = state.open_thread_id

    events = await _drain(WhatsAppChatsState.send_template.fn(state))

    closed = values != "typed"
    assert state.tpl_open is not closed
    assert state.tpl_selected == ("" if closed else chosen)
    assert (thread in state._tpl_sent_threads) is closed
    assert any("mensaje-chat" in str(event) for event in events) is closed


@pytest.mark.parametrize("footer", ["_templates_footer", "_pick_footer"])
def test_a_doubt_warns_and_a_failure_is_an_error(footer: str) -> None:
    drawn = str(getattr(whatsapp_tab_chats, footer)())
    # The two notices are told apart to be drawn as warnings (the JSX escapes accents).
    assert all(
        json.dumps(notice) in drawn for notice in (UNCONFIRMED_NOTICE, ALREADY_QUEUED_NOTICE)
    )


def test_retry_is_only_offered_after_a_send_that_just_failed() -> None:
    drawn = str(whatsapp_tab_chats._pick_footer())
    assert "pick_send_failed_rx_state_" in drawn and RETRY_LABEL in drawn
