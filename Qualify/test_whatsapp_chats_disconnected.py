"""m-25407368 — the Chats screen of a disconnected number, and the chat switched mid-send.

Offline: a real `WhatsAppChatsState` over the real gateway and `ChatService` with the memory
repositories (`test_whatsapp_chats_provider.World`). Nothing reaches Meta, R2 or Postgres.
"""

from __future__ import annotations

import dataclasses
import re
from datetime import UTC, timedelta
from typing import Any
from uuid import UUID

import pytest
from qualify_api.assisted.approval import ApprovalRequired
from qualify_api.whatsapp.chats import AccountDisconnected, WindowClosed
from reflex.istate.data import RouterData

from . import whatsapp_chats_state as state_module
from . import whatsapp_tab_chats
from .connection_copy import RECONNECT_ACTION
from .conversations_state import ConversationsState
from .conversations_vm import EMPTY_ACCOUNT
from .conversations_vm import EMPTY_THREAD as IG_THREAD
from .conversations_vm import UnsentItem as IgUnsentItem
from .conversations_vm import build_conversation as build_instagram_conversation
from .test_conversations_templates_state import _drain
from .test_whatsapp_chats_provider import NOW, NUMBER, TENANT, USER, World
from .test_whatsapp_chats_templates_state import FOLLOWUP, _options
from .whatsapp_chats_state import WhatsAppChatsState, pick_send_error
from .whatsapp_chats_vm import (
    ACCOUNT_BLOCKED_NOTICE,
    ACCOUNT_DISCONNECTED_LABEL,
    DISCONNECTED_LINE,
    EMPTY_THREAD,
    PAYMENT_DISCONNECTED_NOTICE,
    PAYMENT_PAID_DISCONNECTED_TOAST,
    PAYMENT_WINDOW_CLOSED,
    UNSENT_DISCONNECTED,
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


@pytest.mark.parametrize("flow", ["", "enviar"])
def test_the_hand_over_is_only_armed_when_there_is_a_send_panel_to_pop(
    chats: tuple[World, WhatsAppChatsState, UUID, UUID], flow: str
) -> None:
    _world, state, first, _ = chats
    _at(state, first, flow)
    state.pick_window_closed, state._pick_thread = True, str(first)

    assert state.pick_to_templates()

    assert state._tpl_handoff is bool(flow)


def test_the_closing_of_the_send_panel_does_not_close_the_one_it_hands_over_to(
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
) -> None:
    _world, state, first, _ = chats
    params = {"cuenta": str(NUMBER), "chat": str(first)}
    _at(state, first, "enviar")
    state.pick_window_closed, state._pick_thread = True, str(first)
    assert state.pick_to_templates()
    state.tpl_open = state.flow_ready = True  # `open_templates`

    state.follow_address(params)  # the pop of the «+» panel's closing
    _at(state, first)
    state.restore_flow()

    assert state.tpl_open and state.flow_ready
    state.follow_address(params)  # «atrás» from the approved message panel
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
