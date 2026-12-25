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
