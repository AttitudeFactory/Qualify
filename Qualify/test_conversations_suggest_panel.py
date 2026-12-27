"""m-25249767: Instagram's «Sugerir respuesta» lands in «Qualify te sugiere», offline.

Same harness as `test_conversations_templates_state.py`. Pins:
1. A suggestion is an offer in the panel: the box keeps what the person wrote.
2. «Usar esta respuesta» puts it in the box (and it is then the box's suggestion, decided
   `accepted` / `edited` on «Enviar» as before).
3. Answering with one's own words sets an unused offer aside (`discarded`).
4. Whatever sets the box's suggestion aside (a template, the chip's «Descartar») takes the
   offer with it, so «Usar» never brings back a discarded draft.
5. A pending draft comes back as the offer; a late suggestion for another chat is dropped.
"""

from __future__ import annotations

import dataclasses
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from qualify_api.conversations.drafts import DraftStatus

from .conversations_state import ConversationsState
from .conversations_vm import EMPTY_DRAFT
from .test_conversations_provider import World
from .test_conversations_templates_state import _drain, _install, _loaded, _open_state


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> World:
    return _install(monkeypatch, World())


def _fake_suggest(monkeypatch: pytest.MonkeyPatch, world: World) -> list[Any]:
    """The model's draft, and the verdicts recorded on it (no model call offline)."""
    draft = SimpleNamespace(
        id=uuid4(), generated_text="¡Hola! Sí, tenemos envíos.", needs_review=False, grounding={}
    )
    decided: list[Any] = []
    monkeypatch.setattr(world.gateway, "suggest", lambda *_a: draft, raising=False)
    monkeypatch.setattr(
        world.gateway,
        "decide_draft",
        lambda _t, draft_id, **kw: decided.append((draft_id, kw["status"])),
        raising=False,
    )
    return decided


async def test_a_suggestion_waits_in_the_panel_and_usar_fills_the_box(
    monkeypatch: pytest.MonkeyPatch, world: World
) -> None:
    decided = _fake_suggest(monkeypatch, world)
    state, _thread = _open_state(world)
    state.draft_text = "Hola"
    await _drain(ConversationsState.suggest_reply.fn(state))
    assert state.has_offer and not state.offer_in_box
    assert state.draft_text == "Hola" and state.suggestion == EMPTY_DRAFT

    shown = state.use_suggestion()
    assert "q-reply-send" in str(shown)  # m-25418728: a phone scrolls to «Enviar»
    assert state.draft_text == "¡Hola! Sí, tenemos envíos."
    assert state.offer_in_box and state.has_suggestion

    await _drain(ConversationsState.send_reply.fn(state))
    assert [status for _id, status in decided] == [DraftStatus.ACCEPTED]
    assert state.offer == EMPTY_DRAFT


async def test_answering_in_ones_own_words_sets_the_offer_aside(
    monkeypatch: pytest.MonkeyPatch, world: World
) -> None:
    decided = _fake_suggest(monkeypatch, world)
    state, _thread = _open_state(world)
    await _drain(ConversationsState.suggest_reply.fn(state))
    state.draft_text = "Te escribo en un rato."
    await _drain(ConversationsState.send_reply.fn(state))
    assert [status for _id, status in decided] == [DraftStatus.DISCARDED]
    assert state.offer == EMPTY_DRAFT and state.draft_text == ""


async def test_a_template_takes_the_used_offer_with_it(
    monkeypatch: pytest.MonkeyPatch, world: World
) -> None:
    decided = _fake_suggest(monkeypatch, world)
    state, _thread = await _loaded(world)
    await _drain(ConversationsState.suggest_reply.fn(state))
    state.use_suggestion()
    await _drain(ConversationsState.apply_template.fn(state, state.templates[0].template_id))
    assert state.offer == EMPTY_DRAFT and state.suggestion == EMPTY_DRAFT
    assert [status for _id, status in decided] == [DraftStatus.DISCARDED]
    state.use_suggestion()  # nothing to use: the box keeps the template's text
    assert state.suggestion == EMPTY_DRAFT


async def test_descartar_on_the_chip_takes_the_offer_with_it(
    monkeypatch: pytest.MonkeyPatch, world: World
) -> None:
    decided = _fake_suggest(monkeypatch, world)
    state, _thread = _open_state(world)
    await _drain(ConversationsState.suggest_reply.fn(state))
    state.use_suggestion()
    await _drain(ConversationsState.discard_suggestion.fn(state))
    assert state.offer == EMPTY_DRAFT and state.draft_text == ""
    assert [status for _id, status in decided] == [DraftStatus.DISCARDED]


async def test_a_pending_draft_comes_back_as_the_offer(
    monkeypatch: pytest.MonkeyPatch, world: World
) -> None:
    pending = SimpleNamespace(
        id=uuid4(), generated_text="Te esperamos.", needs_review=False, grounding={}
    )
    read = world.gateway.conversation
    monkeypatch.setattr(
        world.gateway,
        "conversation",
        lambda *a: dataclasses.replace(read(*a), pending_draft=pending),
        raising=False,
    )
    state, _thread = _open_state(world)
    await state._read_conversation(silent=False, mark_read=True)
    assert state.offer.text == "Te esperamos." and not state.offer_in_box
    assert state.draft_text == ""


async def test_a_late_suggestion_for_another_chat_is_dropped(
    monkeypatch: pytest.MonkeyPatch, world: World
) -> None:
    _fake_suggest(monkeypatch, world)
    state, _thread = _open_state(world)
    suggest = world.gateway.suggest

    def switch_then_answer(*a: Any) -> Any:
        state.open_thread_id = str(uuid4())  # the owner opened chat B meanwhile
        return suggest(*a)

    monkeypatch.setattr(world.gateway, "suggest", switch_then_answer, raising=False)
    await _drain(ConversationsState.suggest_reply.fn(state))
    assert state.offer == EMPTY_DRAFT and not state.suggesting
