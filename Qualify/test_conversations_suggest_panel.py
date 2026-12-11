"""m-25249767: Instagram's «Sugerir respuesta» lands in «Qualify te sugiere», offline.

Same harness as `test_conversations_templates_state.py`. Pins:
1. A suggestion is an offer in the panel: the box keeps what the person wrote.
2. «Usar esta respuesta» puts it in the box (and it is then the box's suggestion, decided
   `accepted` / `edited` on «Enviar» as before).
3. Answering with one's own words sets an unused offer aside (`discarded`).
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from qualify_api.conversations.drafts import DraftStatus

from .conversations_state import ConversationsState
from .conversations_vm import EMPTY_DRAFT
from .test_conversations_provider import World
from .test_conversations_templates_state import _drain, _install, _open_state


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

    state.use_suggestion()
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
