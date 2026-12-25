"""m-25407367: «Enviar» pressed again after an error queues each message once, offline.

The failure reproduced: the outbox row is committed, THEN the call raises (a lost
connection), the screen keeps the text and says to try again, and the person does. The
real path runs end to end — state, gateway, dispatcher / service, in-memory outbox — with
the outbox's `enqueue` wrapped to store the row and then raise once.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest

from . import whatsapp_chats_state as wa_module
from .conversations_state import ConversationsState
from .test_conversations_provider import CONNECTION, TENANT, World
from .test_conversations_templates_state import _drain, _install, _open_state
from .test_whatsapp_chats_provider import NUMBER
from .test_whatsapp_chats_provider import TENANT as WA_TENANT
from .test_whatsapp_chats_provider import USER as WA_USER
from .test_whatsapp_chats_provider import World as WaWorld
from .whatsapp_chats_state import WhatsAppChatsState
from .whatsapp_chats_vm import COMPOSE_BUTTONS
from .whatsapp_chats_vm import EMPTY_THREAD as WA_EMPTY_THREAD

LONG_TEXT = "\n\n".join(["a" * 900, "b" * 900, "c" * 900])  # three parts


def _fail_after_storing(monkeypatch: pytest.MonkeyPatch, outbox: Any, call: int = 1) -> None:
    """The `call`-th `enqueue` stores its row and then raises; every other one is real."""
    real: Callable[..., UUID] = outbox.enqueue
    seen = {"n": 0}

    def enqueue(**kwargs: Any) -> UUID:
        item_id = real(**kwargs)
        seen["n"] += 1
        if seen["n"] == call:
            raise RuntimeError("connection lost after commit")
        return item_id

    monkeypatch.setattr(outbox, "enqueue", enqueue)


# --- WhatsApp -------------------------------------------------------------------------


@pytest.fixture
def wa(monkeypatch: pytest.MonkeyPatch) -> tuple[WaWorld, WhatsAppChatsState]:
    world = WaWorld()
    thread = world.thread(inbound_ago=timedelta(hours=1))

    async def tenant(self: object) -> UUID:
        return WA_TENANT

    async def login(self: object) -> None:
        return None

    async def user(self: object, tenant_id: UUID) -> UUID:
        return WA_USER

    monkeypatch.setattr(wa_module, "gateway", lambda: world.gateway)
    monkeypatch.setattr(WhatsAppChatsState, "_tenant", tenant)
    monkeypatch.setattr(WhatsAppChatsState, "_login", login)
    monkeypatch.setattr(WhatsAppChatsState, "_acting_user", user)
    state = WhatsAppChatsState()
    state._connection_id = str(NUMBER)
    state.thread_row = dataclasses.replace(WA_EMPTY_THREAD, thread_id=str(thread), window_open=True)
    state.open_thread_id = str(thread)
    return world, state


async def _wa_send(state: WhatsAppChatsState) -> None:
    await _drain(WhatsAppChatsState.send_message.fn(state))


def _wa_rows(world: WaWorld) -> list[str]:
    return [r.payload["type"] for r in world.outbox.rows.values()]


async def test_a_whatsapp_text_retried_after_an_error_is_queued_once(
    monkeypatch: pytest.MonkeyPatch, wa: tuple[WaWorld, WhatsAppChatsState]
) -> None:
    world, state = wa
    _fail_after_storing(monkeypatch, world.outbox)
    state.draft_text = "Ya va en camino"
    await _wa_send(state)
    assert state.banner == wa_module._ACTION_FAILED and state.draft_text == "Ya va en camino"
    await _wa_send(state)
    assert _wa_rows(world) == ["text"]
    assert state.draft_text == "" and state.banner == ""


async def test_whatsapp_buttons_retried_after_an_error_are_queued_once(
    monkeypatch: pytest.MonkeyPatch, wa: tuple[WaWorld, WhatsAppChatsState]
) -> None:
    world, state = wa
    _fail_after_storing(monkeypatch, world.outbox)
    state.compose_mode = COMPOSE_BUTTONS
    state.draft_text = "¿Cómo lo quieres?"
    state.button_1 = "Domicilio"
    await _wa_send(state)
    assert state.button_1 == "Domicilio"
    await _wa_send(state)
    assert _wa_rows(world) == ["interactive"]


# --- Instagram ------------------------------------------------------------------------


@pytest.fixture
def ig(monkeypatch: pytest.MonkeyPatch) -> tuple[World, ConversationsState, UUID]:
    world = _install(monkeypatch, World())
    state, thread = _open_state(world)
    return world, state, thread


async def _ig_send(state: ConversationsState) -> None:
    await _drain(ConversationsState.send_reply.fn(state))


def _ig_rows(world: World) -> list[str]:
    """What each queued row carries, in order: the media type, else the text."""
    return [
        r.media.media_type if r.media else r.payload["message"]["text"]
        for r in sorted(world.outbox.rows.values(), key=lambda r: r.seq)
    ]


def _attach(world: World, state: ConversationsState) -> None:
    state.attachment = world.gateway.stage_attachment(
        TENANT, CONNECTION, name="foto.jpg", content_type="image/jpeg",
        media_type="image", data=b"jpg",
    )  # fmt: skip


async def test_an_instagram_text_retried_after_an_error_is_queued_once(
    monkeypatch: pytest.MonkeyPatch, ig: tuple[World, ConversationsState, UUID]
) -> None:
    world, state, _thread = ig
    _fail_after_storing(monkeypatch, world.outbox)
    state.draft_text = "Ya va en camino"
    await _ig_send(state)
    assert state.draft_text == "Ya va en camino" and state.banner != ""
    await _ig_send(state)
    assert _ig_rows(world) == ["Ya va en camino"]
    assert state.draft_text == ""


async def test_a_long_instagram_text_failing_midway_queues_each_part_once(
    monkeypatch: pytest.MonkeyPatch, ig: tuple[World, ConversationsState, UUID]
) -> None:
    world, state, _thread = ig
    _fail_after_storing(monkeypatch, world.outbox)
    state.draft_text = LONG_TEXT
    await _ig_send(state)
    assert _ig_rows(world) == ["a" * 900]
    await _ig_send(state)
    assert _ig_rows(world) == ["a" * 900, "b" * 900, "c" * 900]


async def test_an_attachment_and_text_failing_on_the_text_queue_once_each(
    monkeypatch: pytest.MonkeyPatch, ig: tuple[World, ConversationsState, UUID]
) -> None:
    world, state, _thread = ig
    _fail_after_storing(monkeypatch, world.outbox, call=2)
    _attach(world, state)
    state.draft_text = "Mira la foto"
    await _ig_send(state)
    assert _ig_rows(world) == ["image", "Mira la foto"]
    await _ig_send(state)
    assert _ig_rows(world) == ["image", "Mira la foto"]


# --- when the key is kept and when it changes -------------------------------------------


async def test_the_same_text_sent_again_after_a_success_is_a_second_message(
    wa: tuple[WaWorld, WhatsAppChatsState], ig: tuple[World, ConversationsState, UUID]
) -> None:
    wa_world, wa_state = wa
    ig_world, ig_state, _thread = ig
    for _ in range(2):
        wa_state.draft_text = "Gracias"
        await _wa_send(wa_state)
        ig_state.draft_text = "Gracias"
        await _ig_send(ig_state)
    assert _wa_rows(wa_world) == ["text", "text"]
    assert _ig_rows(ig_world) == ["Gracias", "Gracias"]


async def test_an_error_keeps_the_key_and_a_changed_text_gets_a_new_one(
    monkeypatch: pytest.MonkeyPatch,
    wa: tuple[WaWorld, WhatsAppChatsState],
    ig: tuple[World, ConversationsState, UUID],
) -> None:
    wa_world, wa_state = wa
    ig_world, ig_state, _thread = ig
    for state, send, outbox in (
        (wa_state, _wa_send, wa_world.outbox),
        (ig_state, _ig_send, ig_world.outbox),
    ):
        _fail_after_storing(monkeypatch, outbox)
        state.draft_text = "Son 20"
        await send(state)
        key = state._send_key
        assert key
        state.draft_text = "Son 25"
        await send(state)
        assert len(outbox.rows) == 2
        assert len({r.request_key for r in outbox.rows.values()}) == 2
        assert state._send_key == ""  # the success clears it


async def test_changed_button_titles_get_a_new_key(
    monkeypatch: pytest.MonkeyPatch, wa: tuple[WaWorld, WhatsAppChatsState]
) -> None:
    world, state = wa
    _fail_after_storing(monkeypatch, world.outbox)
    state.compose_mode = COMPOSE_BUTTONS
    state.draft_text = "¿Cómo lo quieres?"
    state.button_1 = "Domicilio"
    await _wa_send(state)
    state.button_1 = "Recoger"
    await _wa_send(state)
    assert _wa_rows(world) == ["interactive", "interactive"]


async def test_another_chat_gets_a_new_key(
    monkeypatch: pytest.MonkeyPatch,
    wa: tuple[WaWorld, WhatsAppChatsState],
    ig: tuple[World, ConversationsState, UUID],
) -> None:
    wa_world, wa_state = wa
    _fail_after_storing(monkeypatch, wa_world.outbox)
    wa_state.draft_text = "Hola"
    await _wa_send(wa_state)
    other = wa_world.thread(inbound_ago=timedelta(hours=2))
    wa_state.open_thread_id = str(other)
    wa_state.thread_row = dataclasses.replace(wa_state.thread_row, thread_id=str(other))
    await _wa_send(wa_state)
    assert len(wa_world.outbox.rows) == 2

    ig_world, ig_state, _thread = ig
    _fail_after_storing(monkeypatch, ig_world.outbox)
    ig_state.draft_text = "Hola"
    await _ig_send(ig_state)
    second = ig_world.inbound(counterpart="igsid-bob")
    ig_state.rows = [
        *ig_state.rows,
        dataclasses.replace(ig_state.rows[0], thread_id=str(second)),
    ]
    ig_state.open_thread_id = str(second)
    await _ig_send(ig_state)
    assert len(ig_world.outbox.rows) == 2


async def test_editing_the_text_after_a_refusal_does_not_queue_the_attachment_again(
    monkeypatch: pytest.MonkeyPatch, ig: tuple[World, ConversationsState, UUID]
) -> None:
    world, state, _thread = ig
    real = world.outbox.enqueue
    refused = {"done": False}

    def refuse_the_text_once(**kwargs: Any) -> UUID:
        if kwargs.get("media") is None and not refused["done"]:
            refused["done"] = True
            raise ValueError("text refused")
        return real(**kwargs)

    monkeypatch.setattr(world.outbox, "enqueue", refuse_the_text_once)
    _attach(world, state)
    state.draft_text = "Mira la foto"
    await _ig_send(state)
    assert _ig_rows(world) == ["image"]
    state.draft_text = "Mira esta foto"
    await _ig_send(state)
    assert _ig_rows(world) == ["image", "Mira esta foto"]
    assert state.attachment.object_key == ""


# --- a stored row the worker no longer retries -------------------------------------------------


def _statuses(outbox: Any) -> list[str]:
    return [r.status for r in sorted(outbox.rows.values(), key=lambda r: r.seq)]


@pytest.mark.parametrize("status", ["failed", "dead"])
@pytest.mark.parametrize("buttons", [False, True])
async def test_a_whatsapp_retry_after_its_row_failed_queues_a_new_one(
    monkeypatch: pytest.MonkeyPatch,
    wa: tuple[WaWorld, WhatsAppChatsState],
    status: str,
    buttons: bool,
) -> None:
    world, state = wa
    _fail_after_storing(monkeypatch, world.outbox)
    if buttons:
        state.compose_mode, state.button_1 = COMPOSE_BUTTONS, "Domicilio"
    state.draft_text = "¿Cómo lo quieres?"
    await _wa_send(state)
    next(iter(world.outbox.rows.values())).status = status
    await _wa_send(state)
    assert _statuses(world.outbox) == [status, "pending"]
    assert state.draft_text == ""


@pytest.mark.parametrize("status", ["failed", "dead"])
async def test_an_instagram_retry_after_its_row_failed_queues_a_new_one(
    monkeypatch: pytest.MonkeyPatch, ig: tuple[World, ConversationsState, UUID], status: str
) -> None:
    world, state, _thread = ig
    _fail_after_storing(monkeypatch, world.outbox)
    state.draft_text = "Ya va en camino"
    await _ig_send(state)
    next(iter(world.outbox.rows.values())).status = status
    await _ig_send(state)
    assert _statuses(world.outbox) == [status, "pending"]
    assert state.draft_text == ""


async def test_a_long_instagram_text_requeues_only_the_failed_part(
    monkeypatch: pytest.MonkeyPatch, ig: tuple[World, ConversationsState, UUID]
) -> None:
    world, state, _thread = ig
    _fail_after_storing(monkeypatch, world.outbox, call=3)
    state.draft_text = LONG_TEXT
    await _ig_send(state)
    min(world.outbox.rows.values(), key=lambda r: r.seq).status = "failed"
    await _ig_send(state)
    assert _ig_rows(world) == ["a" * 900, "b" * 900, "c" * 900, "a" * 900]
    assert _statuses(world.outbox) == ["failed", "pending", "pending", "pending"]


# --- whitespace is not a new intent ------------------------------------------------------


@pytest.mark.parametrize("buttons", [False, True])
async def test_trailing_whitespace_after_an_error_keeps_the_whatsapp_key(
    monkeypatch: pytest.MonkeyPatch, wa: tuple[WaWorld, WhatsAppChatsState], buttons: bool
) -> None:
    world, state = wa
    _fail_after_storing(monkeypatch, world.outbox)
    if buttons:
        state.compose_mode, state.button_1 = COMPOSE_BUTTONS, "Domicilio"
    state.draft_text = "Son 20"
    await _wa_send(state)
    state.draft_text = "Son 20 \n"
    if buttons:
        state.button_1 = "Domicilio "
    await _wa_send(state)
    assert len(world.outbox.rows) == 1


# --- a chat switched while its send is in flight -----------------------------------------


def _during_enqueue(
    monkeypatch: pytest.MonkeyPatch, outbox: Any, action: Callable[[], None]
) -> None:
    """Run `action` once, while the first `enqueue` is still in flight."""
    real: Callable[..., UUID] = outbox.enqueue
    seen = {"done": False}

    def enqueue(**kwargs: Any) -> UUID:
        if not seen["done"]:
            seen["done"] = True
            action()
        return real(**kwargs)

    monkeypatch.setattr(outbox, "enqueue", enqueue)


async def test_a_whatsapp_chat_switched_mid_send_keeps_its_own_draft_and_key(
    monkeypatch: pytest.MonkeyPatch, wa: tuple[WaWorld, WhatsAppChatsState]
) -> None:
    world, state = wa
    other = str(world.thread(inbound_ago=timedelta(hours=2)))

    def switch() -> None:
        state._reset_conversation()
        state.open_thread_id = other
        state.thread_row = dataclasses.replace(WA_EMPTY_THREAD, thread_id=other, window_open=True)
        state.draft_text = "Hola"
        state._send_key = "new-chat-key"

    _during_enqueue(monkeypatch, world.outbox, switch)
    state.draft_text = "Hola"
    await _wa_send(state)
    assert state.draft_text == "Hola" and state._send_key == "new-chat-key"
    await _wa_send(state)
    rows = list(world.outbox.rows.values())
    assert len({r.thread_id for r in rows}) == 2
    assert len({r.request_key for r in rows}) == 2


async def test_an_instagram_chat_switched_mid_send_keeps_its_own_draft_and_key(
    monkeypatch: pytest.MonkeyPatch, ig: tuple[World, ConversationsState, UUID]
) -> None:
    world, state, _thread = ig
    second = str(world.inbound(counterpart="igsid-bob"))
    other = dataclasses.replace(state.rows[0], thread_id=second)

    def switch() -> None:
        state._reset_conversation()
        state.rows = [*state.rows, other]
        state.open_thread_id = second
        state.draft_text = "Hola"
        state._send_key = "new-chat-key"

    _during_enqueue(monkeypatch, world.outbox, switch)
    state.draft_text = "Hola"
    await _ig_send(state)
    assert state.draft_text == "Hola" and state._send_key == "new-chat-key"
    await _ig_send(state)
    rows = list(world.outbox.rows.values())
    assert len({r.thread_id for r in rows}) == 2
    assert len({r.request_key for r in rows}) == 2
