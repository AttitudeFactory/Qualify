"""m-25407368 — the Chats screen of a disconnected number, and the chat switched mid-send.

Offline: a real `WhatsAppChatsState` over the real gateway and `ChatService` with the memory
repositories (`test_whatsapp_chats_provider.World`). Nothing reaches Meta, R2 or Postgres.
"""

from __future__ import annotations

import dataclasses
from datetime import UTC, timedelta
from typing import Any
from uuid import UUID

import pytest
from qualify_api.whatsapp.chats import AccountDisconnected

from . import whatsapp_chats_state as state_module
from . import whatsapp_tab_chats
from .connection_copy import RECONNECT_ACTION, WHATSAPP_SUPPORT_ACTION
from .test_conversations_templates_state import _drain
from .test_whatsapp_chats_provider import NOW, NUMBER, TENANT, USER, World
from .whatsapp_chats_state import WhatsAppChatsState, pick_send_error
from .whatsapp_chats_vm import (
    ACCOUNT_BLOCKED_NOTICE,
    ACCOUNT_DISCONNECTED_LABEL,
    EMPTY_THREAD,
    PAYMENT_PAID_DISCONNECTED_TOAST,
    UNSENT_DISCONNECTED,
    UnsentItem,
    build_thread_row,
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


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Ana", "Tu mensaje a Ana no se envió. Vuelve a ese chat y mándalo otra vez."),
        ("", "Tu mensaje no se envió. Vuelve al chat y mándalo otra vez."),
    ],
)
async def test_a_send_refused_after_a_chat_switch_says_so_in_a_toast(
    monkeypatch: pytest.MonkeyPatch,
    chats: tuple[World, WhatsAppChatsState, UUID, UUID],
    title: str,
    expected: str,
) -> None:
    world, state, _first, second = chats
    original = WhatsAppChatsState._send_once

    async def switching(self: WhatsAppChatsState, *args: Any, **kwargs: Any) -> Any:
        _open(self, second)
        async for event in original(self, *args, **kwargs):
            yield event

    monkeypatch.setattr(WhatsAppChatsState, "_send_once", switching)
    world.repo.inactive_connections.add(NUMBER)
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
    assert WHATSAPP_SUPPORT_ACTION in rendered and "/connections" in rendered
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
    assert state.thread_row.window_line == ""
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

    await _drain(WhatsAppChatsState.send_message.fn(state))

    assert world.outbox.rows == {}
    assert (state.banner, state.banner_tone) == (ACCOUNT_BLOCKED_NOTICE, "warn")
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
    assert state.pay_window_closed and state.pay_error == ACCOUNT_BLOCKED_NOTICE
    events = await _drain(WhatsAppChatsState.mark_paid_silent.fn(state))

    assert marked == [thread]
    assert PAYMENT_PAID_DISCONNECTED_TOAST in str(events)
    assert state.thread_row == row  # the window was not marked closed
