"""m-25367364: the state of «Mejorar con IA», with `suggest_clip_text` faked. Offline: no
vendor, no database — the server's real service is replaced by one that fails the test."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
import reflex as rx
from qualify_api.creative import clip_text_ai as server

from . import clip_text_ai_state as st
from . import clip_text_ai_vm as vm

_TENANT, _BRAND, _USER = UUID(int=101), UUID(int=102), UUID(int=103)
_DRAFT = UUID(int=7)
SLOT = vm.slot_of(str(_DRAFT), vm.CAPTION, "caption")
TEXT = "Arepas a $5"


class Harness(st.ClipTextAiMixin, rx.State):
    """The state a screen will compose."""

    field: str = ""

    @rx.event
    def set_field(self, value: str) -> None:
        self.field = value


class World:
    def __init__(self) -> None:
        self.calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
        self.raises: Exception | None = None
        self.texts = ("Arepas ricas a $5.", "Ven por tus arepas.")
        self.left = 9
        self.subject = False
        self.meanwhile: Callable[[], None] | None = None

    def suggest(self, *ids: Any, **asked: Any) -> Any:
        self.calls.append((ids, asked))
        if self.meanwhile is not None:
            self.meanwhile()
        if self.raises is not None:
            raise self.raises
        return SimpleNamespace(
            texts=self.texts,
            approaches=("directa", "cercana"),
            left_today=self.left,
            subject_cap_binds=self.subject,
            left_today_text=server.left_today_text(self.left, subject=self.subject),
        )


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> World:
    box = World()

    def never(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("a test reached the paid service")

    async def get_state(_self: Any, _cls: type) -> Any:
        return SimpleNamespace(session_tenant_id=str(_TENANT))

    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(server, "production_clip_text_service", never)
    monkeypatch.setattr(Harness, "get_state", get_state)
    monkeypatch.setattr(st, "suggest_clip_text", box.suggest)
    monkeypatch.setattr(st, "default_brand_id", lambda _t: _BRAND)
    monkeypatch.setattr(st, "acting_user_id", lambda _t: _USER)
    monkeypatch.setattr(st, "clip_text_on", lambda: True)
    return box


def _ask(state: Harness, text: str = TEXT, slot: str = SLOT, **kw: Any) -> list[Any]:
    target = kw.pop("target", vm.CAPTION)

    async def run() -> list[Any]:
        return [
            event
            async for event in Harness.ask.fn(
                state, slot, "f", target, text, draft_id=str(_DRAFT), **kw
            )
        ]

    return asyncio.run(run())


def test_the_versions_arrive_and_nothing_fills_the_field(world: World) -> None:
    state = Harness()
    _ask(state)
    card = state.cards[SLOT]
    assert [v.text for v in card.versions] == list(world.texts)
    assert card.current == TEXT and not card.used and not card.busy
    assert card.left_text == "Te quedan 9 sugerencias hoy."
    assert card.announcement == vm.PICK_TITLE
    ids, asked = world.calls[0]
    assert ids == (_TENANT, _BRAND, _USER)
    assert asked["target"] == "caption" and asked["draft_id"] == _DRAFT
    assert asked["text"] == TEXT and asked["product_id"] is None


def test_choose_edit_restore_and_the_free_warning(world: World) -> None:
    state = Harness()
    _ask(state)
    Harness.choose.fn(state, SLOT, 1)
    card = state.cards[SLOT]
    assert card.used and card.holds_version and card.current == world.texts[1]
    assert card.original == TEXT
    assert card.missing == ["No incluye tu precio: $5."]
    Harness.sync.fn(state, SLOT, "Ven por tus arepas a $5.")
    assert state.cards[SLOT].missing == [] and not state.cards[SLOT].holds_version
    Harness.undo.fn(state, SLOT)
    card = state.cards[SLOT]
    assert card.current == TEXT and not card.used and card.missing == []
    assert card.versions  # another one can still be chosen
    assert len(world.calls) == 1  # all of it was free


def test_more_versions_ask_again_from_the_owners_text(world: World) -> None:
    state = Harness()
    _ask(state)
    Harness.choose.fn(state, SLOT, 0)
    _ask(state, text=world.texts[0])
    assert world.calls[1][1]["text"] == TEXT
    assert world.calls[1][1]["request_key"] != world.calls[0][1]["request_key"]
    assert world.calls[1][1]["subject_key"] == world.calls[0][1]["subject_key"]


def test_an_edited_field_is_the_new_original(world: World) -> None:
    state = Harness()
    _ask(state)
    Harness.choose.fn(state, SLOT, 0)
    _ask(state, text="Otra cosa")
    assert world.calls[1][1]["text"] == "Otra cosa"
    assert state.cards[SLOT].original == "Otra cosa"


@pytest.mark.parametrize("chosen", [True, False])
def test_discard_leaves_the_owners_text(world: World, chosen: bool) -> None:
    state = Harness()
    _ask(state)
    if chosen:
        Harness.choose.fn(state, SLOT, 0)
    Harness.discard.fn(state, SLOT, "f")
    card = state.cards[SLOT]
    assert card.versions == [] and card.current == TEXT and card.missing == []


def test_a_late_answer_never_wins_over_what_was_typed(world: World) -> None:
    state = Harness()
    world.meanwhile = lambda: Harness.sync.fn(state, SLOT, "Lo que escribí mientras")
    _ask(state)
    card = state.cards[SLOT]
    assert card.versions == [] and card.current == "Lo que escribí mientras"
    assert card.error == vm.STALE_TEXT.format(button="Mejorar con IA")
    assert not card.busy


def test_a_double_tap_is_one_request(world: World) -> None:
    state = Harness()

    def second_tap() -> None:
        world.meanwhile = None
        _ask(state)

    world.meanwhile = second_tap
    _ask(state)
    assert len(world.calls) == 1


def test_an_answer_after_forget_writes_nothing(world: World) -> None:
    state = Harness()
    world.meanwhile = lambda: Harness.forget.fn(state)
    assert _ask(state) == []
    assert state.cards == {} and state.business_block == ""


def test_another_session_asks_with_another_key(world: World) -> None:
    state = Harness()
    slot = vm.slot_of("editor", vm.ON_SCREEN, "t1")
    _ask(state, slot=slot, target=vm.ON_SCREEN)
    Harness.forget.fn(state)
    _ask(state, slot=slot, target=vm.ON_SCREEN)
    assert world.calls[0][1]["subject_key"] != world.calls[1][1]["subject_key"]


def test_the_caption_has_one_key_a_clip_so_a_reload_keeps_its_cap(world: World) -> None:
    _ask(Harness())
    _ask(Harness(), slot=vm.slot_of(str(_DRAFT), vm.CAPTION, "another-variant"))
    assert world.calls[0][1]["subject_key"] == world.calls[1][1]["subject_key"]


@pytest.mark.parametrize("cap", ["business", "text"])
def test_a_new_day_lifts_the_caps(world: World, cap: str, monkeypatch: pytest.MonkeyPatch) -> None:
    now = [1_800_000_000.0]
    monkeypatch.setattr(st.time, "time", lambda: now[0])
    monkeypatch.setattr(st.vm, "next_midnight", lambda _now, _zone: now[0] + 60)
    code = server.TEXT_BUSINESS_DAILY_CAP if cap == "business" else server.TEXT_DAILY_CAP
    world.raises = server.ClipTextRefused(code)
    state = Harness()
    _ask(state)
    Harness.load.fn(state)  # same day: still closed
    assert state.business_block or state.cards[SLOT].capped

    now[0] += 61
    Harness.load.fn(state)

    assert state.business_block == ""
    assert not state.cards[SLOT].capped and state.cards[SLOT].error == ""
    world.raises = None
    _ask(state)
    assert state.cards[SLOT].versions


def test_the_texts_cap_closes_only_that_text(world: World) -> None:
    state = Harness()
    world.raises = server.ClipTextRefused(server.TEXT_DAILY_CAP)
    _ask(state)
    card = state.cards[SLOT]
    assert card.capped and card.error == server.REFUSAL_TEXT[server.TEXT_DAILY_CAP]
    assert state.business_block == ""


@pytest.mark.parametrize("code", [server.TEXT_BUSINESS_DAILY_CAP, server.TEXT_BUDGET_CAP])
def test_the_business_cap_closes_every_text(world: World, code: str) -> None:
    state = Harness()
    world.raises = server.ClipTextRefused(code)
    _ask(state)
    assert state.business_block == server.REFUSAL_TEXT[code]
    world.raises = None
    _ask(state, slot=vm.slot_of("c", vm.ON_SCREEN, "t1"), target=vm.ON_SCREEN)
    assert len(world.calls) == 1


def test_the_last_suggestion_closes_the_button(world: World) -> None:
    state = Harness()
    world.left, world.subject = 0, True
    _ask(state)
    assert state.cards[SLOT].capped and state.cards[SLOT].versions


def test_a_failure_says_what_to_do_and_keeps_the_versions(world: World) -> None:
    state = Harness()
    _ask(state)
    world.raises = RuntimeError("boom")
    _ask(state)
    card = state.cards[SLOT]
    assert card.error == server.REFUSAL_TEXT[server.TEXT_SUGGESTION_UNAVAILABLE]
    assert card.versions and not card.busy


def test_the_avatar_asks_for_up_to_fifteen_seconds(world: World) -> None:
    state = Harness()
    slot = vm.slot_of("c", vm.AVATAR_SCRIPT, "a1")
    _ask(state, slot=slot, target=vm.AVATAR_SCRIPT)
    assert world.calls[0][1]["seconds"] == 15
    _ask(state, slot=slot, target=vm.AVATAR_SCRIPT, seconds=8)
    assert world.calls[1][1]["seconds"] == 8


def test_switched_off_nothing_is_asked(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(st, "clip_text_on", lambda: False)
    state = Harness()
    Harness.load.fn(state)
    _ask(state)
    assert not state.enabled and world.calls == [] and state.cards == {}


def test_discard_after_more_versions_still_gives_the_owners_text_back(world: World) -> None:
    state = Harness()
    _ask(state)
    Harness.choose.fn(state, SLOT, 0)
    chosen = world.texts[0]
    world.texts = ("Otra a $5.", "Una más a $5.")
    _ask(state, text=chosen)
    assert state.cards[SLOT].holds_version
    Harness.discard.fn(state, SLOT, "f")
    assert state.cards[SLOT].current == TEXT


def test_a_request_nobody_will_answer_does_not_lock_the_button(world: World) -> None:
    state = Harness()
    state.cards = {SLOT: vm.Card(busy=True, token="from-another-process")}
    Harness.load.fn(state)
    assert not state.cards[SLOT].busy
