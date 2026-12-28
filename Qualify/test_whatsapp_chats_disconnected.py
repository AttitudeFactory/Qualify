"""m-25407368 — the Chats screen of a disconnected number, and the chat switched mid-send.

Offline: a real `WhatsAppChatsState` over the real gateway and `ChatService` with the memory
repositories (`test_whatsapp_chats_provider.World`). Nothing reaches Meta, R2 or Postgres.
"""

from __future__ import annotations

import asyncio
import dataclasses
import re
from datetime import UTC, timedelta
from typing import Any
from uuid import UUID

import pytest
from qualify_api.assisted.approval import ApprovalRequired
from qualify_api.whatsapp.chats import AccountDisconnected, WindowClosed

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
from .test_whatsapp_chats_provider import NOW, NUMBER, TENANT, USER, World
from .test_whatsapp_chats_templates_state import FOLLOWUP, _options
from .whatsapp_chats_state import (
    _ACTION_FAILED,
    _NEEDS_APPROVAL,
    _REJECTED,
    WhatsAppChatsState,
    pick_send_error,
)
from .whatsapp_chats_vm import (
    ACCOUNT_BLOCKED_NOTICE,
    ACCOUNT_DISCONNECTED_LABEL,
    DISCONNECTED_LINE,
    EMPTY_ORDER,
    EMPTY_THREAD,
    PAYMENT_DISCONNECTED_NOTICE,
    PAYMENT_PAID_DISCONNECTED_TOAST,
    PAYMENT_WINDOW_CLOSED,
    UNSENT_DISCONNECTED,
    WINDOW_CLOSED_NOTICE,
    UnsentItem,
    build_thread_row,
    failure_label,
    switched_chat_toast,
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
            _open(state, second)
        raise AccountDisconnected()

    monkeypatch.setattr(world.gateway, "send_template", refuse)

    events = await _drain(WhatsAppChatsState.send_template.fn(state))

    assert WhatsAppChatsState.refresh in events
    assert state.tpl_error == "" and not state.tpl_sending
    toast = "Tu mensaje a Ana no se envió: ese WhatsApp está desconectado."
    assert any(toast in str(event) for event in events) is switched
    if switched:
        assert state.thread_row.account_ok  # the other chat is left as it was
    else:
        assert state.tpl_open and state.account_blocked_notice == ACCOUNT_BLOCKED_NOTICE
        assert not state.can_send_template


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
