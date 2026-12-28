"""m-25367364: the state of «Mejorar con IA», with `suggest_clip_text` faked. Offline: no
vendor, no database — the server's real service is replaced by one that fails the test."""

from __future__ import annotations

import asyncio
import json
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

    def _write(self, slot: str, text: str) -> Any:
        return Harness.set_field(text)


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
            prompt_version="clip-v3",
            model_id="claude-haiku-5-5",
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


def _choose(state: Harness, index: int, text: str | None = None) -> Any:
    """A tap on «Usar esta versión»; `text` is the field's live value."""
    live = state.cards[SLOT].current if text is None else text
    return Harness.choose.fn(state, SLOT, index, live)


def _undo(state: Harness, text: str | None = None) -> Any:
    return Harness.undo.fn(state, SLOT, state.cards[SLOT].current if text is None else text)


def _close(state: Harness) -> Any:
    return Harness.close.fn(state, SLOT, "f")


def test_the_versions_arrive_and_nothing_fills_the_field(world: World) -> None:
    state = Harness()
    _ask(state)
    card = state.cards[SLOT]
    assert [v.text for v in card.versions] == list(world.texts)
    assert card.current == TEXT and not card.used and not card.busy
    assert card.left_text == "Puedes pedir versiones 9 veces más hoy para este video."
    assert card.announcement == vm.ready_line(2)
    ids, asked = world.calls[0]
    assert ids == (_TENANT, _BRAND, _USER)
    assert asked["target"] == "caption" and asked["draft_id"] == _DRAFT
    assert asked["text"] == TEXT and asked["product_id"] is None


def test_choose_edit_restore_and_the_free_warning(world: World) -> None:
    state = Harness()
    _ask(state)
    _choose(state, 1)
    card = state.cards[SLOT]
    assert card.used and card.current == world.texts[1]
    assert card.original == TEXT
    assert card.missing == ["No incluye tu precio: $5."]
    Harness.sync.fn(state, SLOT, "Ven por tus arepas a $5.")
    assert state.cards[SLOT].missing == []
    _undo(state)
    card = state.cards[SLOT]
    assert card.current == TEXT and not card.used and card.missing == []
    assert card.versions  # another one can still be chosen
    assert len(world.calls) == 1  # all of it was free


def test_more_versions_ask_again_from_the_owners_text(world: World) -> None:
    state = Harness()
    _ask(state)
    _choose(state, 0)
    _ask(state, text=world.texts[0])
    assert world.calls[1][1]["text"] == TEXT
    assert world.calls[1][1]["request_key"] != world.calls[0][1]["request_key"]
    assert world.calls[1][1]["subject_key"] == world.calls[0][1]["subject_key"]


def test_before_any_version_an_edited_field_is_the_new_original(world: World) -> None:
    state = Harness()
    _ask(state)
    _ask(state, text="Otra cosa")
    assert state.cards[SLOT].original == "Otra cosa"


def test_retouching_a_version_never_replaces_the_first_text(world: World) -> None:
    state = Harness()
    _ask(state)
    _choose(state, 0)
    retouched = "Arepas ricas a $5. Ven."
    Harness.sync.fn(state, SLOT, retouched)
    _ask(state, text=retouched)
    _choose(state, 1)
    _undo(state)
    assert state.cards[SLOT].current == TEXT


def test_the_facts_are_read_again_from_what_the_owner_left_written(world: World) -> None:
    state = Harness()
    _ask(state)
    _choose(state, 0)
    retouched = "Arepas ricas a $6. Hoy 2x1."
    Harness.sync.fn(state, SLOT, retouched)
    world.texts = ("Arepas a $6.", "Ven por tus arepas.")
    _ask(state, text=retouched)
    assert world.calls[1][1]["text"] == retouched
    first, second = state.cards[SLOT].versions
    assert first.missing == ["No incluye tu promoción: «2x1»."]
    assert not any("$5" in line for line in first.missing + second.missing)
    # asked again with a version in the field: what goes to improve is still the owner's
    _choose(state, 1)
    _ask(state, text=world.texts[1])
    assert world.calls[2][1]["text"] == retouched


def test_what_the_video_is_about_is_checked_beside_the_fields_text(world: World) -> None:
    state = Harness()
    _ask(state, about="Promo 2x1, a $5")
    assert world.calls[0][1]["about"] == "Promo 2x1, a $5"
    assert state.cards[SLOT].versions[0].missing == ["No incluye tu promoción: «2x1»."]


@pytest.mark.parametrize(
    ("tap", "button"),
    [(_choose, vm.USE_LABEL), (_undo, vm.RESTORE_LABEL)],
)
def test_a_tap_never_writes_over_what_was_just_typed(
    world: World, tap: Callable[..., Any], button: str
) -> None:
    state = Harness()
    _ask(state)
    _choose(state, 0)
    typed = "Recién escrito"
    args = (state, 1, typed) if tap is _choose else (state, typed)

    assert tap(*args) is None

    card = state.cards[SLOT]
    assert card.current == typed and card.versions
    assert card.error == vm.STALE_TEXT.format(button=button)
    again = (state, 1) if tap is _choose else (state,)
    tap(*again)  # the card has read it now
    assert state.cards[SLOT].error == ""


def test_a_browsers_line_ends_are_not_typing(world: World) -> None:
    state = Harness()
    _ask(state, text="Arepas\r\na $5")
    assert _choose(state, 0, "Arepas\na $5") is not None


def test_each_tap_hands_its_text_to_the_field(world: World) -> None:
    state = Harness()
    _ask(state)
    assert f'"{world.texts[1]}"' in str(_choose(state, 1))
    assert f'"{TEXT}"' in str(_undo(state))


def test_a_failed_tap_leaves_no_old_number(world: World) -> None:
    state = Harness()
    _ask(state)
    world.raises = RuntimeError("boom")
    _ask(state)
    assert state.cards[SLOT].left_text == ""


def test_a_late_answer_beside_versions_names_their_button(world: World) -> None:
    state = Harness()
    _ask(state)
    world.meanwhile = lambda: Harness.sync.fn(state, SLOT, "Lo que escribí mientras")
    _ask(state)
    assert state.cards[SLOT].error == (
        "Cambiaste el texto mientras tanto. Toca «Otras versiones» de nuevo."
    )


def test_a_load_while_the_answer_lands_does_not_drop_it(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    enter = Harness.__aenter__

    async def loaded_first(self: Harness) -> Any:
        if world.calls:  # just before the lock that writes the answer
            Harness.load.fn(self)
        return await enter(self)

    monkeypatch.setattr(Harness, "__aenter__", loaded_first)
    state = Harness()
    _ask(state)
    assert state.cards[SLOT].versions and not state.cards[SLOT].busy


@pytest.mark.parametrize("chosen", [True, False])
@pytest.mark.parametrize("first", [TEXT, ""])
def test_closing_the_versions_never_touches_the_field(
    world: World, chosen: bool, first: str
) -> None:
    state = Harness()
    _ask(state, text=first)
    if chosen:
        _choose(state, 0)
    before = state.cards[SLOT]

    events = str(_close(state))

    card = state.cards[SLOT]
    assert card.versions == [] and card.current == before.current and card.used == chosen
    assert card.missing == before.missing
    assert "set_field" not in events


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
    assert state.business_block or state.capped_videos

    now[0] += 61
    Harness.load.fn(state)

    assert state.business_block == ""
    assert state.capped_videos == [] and state.cards[SLOT].error == ""
    world.raises = None
    _ask(state)
    assert state.cards[SLOT].versions


@pytest.mark.parametrize("code", [server.TEXT_BUSINESS_DAILY_CAP, server.TEXT_BUDGET_CAP])
def test_the_business_cap_closes_every_text(world: World, code: str) -> None:
    state = Harness()
    world.raises = server.ClipTextRefused(code)
    _ask(state)
    assert state.business_block == server.REFUSAL_TEXT[code]
    world.raises = None
    _ask(state, slot=vm.slot_of("c", vm.ON_SCREEN, "t1"), target=vm.ON_SCREEN)
    assert len(world.calls) == 1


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


def test_the_first_text_comes_back_after_trying_and_editing_several(world: World) -> None:
    state = Harness()
    _ask(state)
    _choose(state, 0)
    Harness.sync.fn(state, SLOT, "Retocada a $5")
    _ask(state, text="Retocada a $5")
    _choose(state, 1)
    _close(state)
    _ask(state, text=world.texts[1])
    _choose(state, 0)
    assert f'"{TEXT}"' in str(_undo(state))
    # back on their own text, what they edit now is their text
    Harness.sync.fn(state, SLOT, "Mi texto nuevo")
    _ask(state, text="Mi texto nuevo")
    _choose(state, 0)
    _undo(state)
    assert state.cards[SLOT].current == "Mi texto nuevo"


def test_from_an_empty_field_the_way_back_is_empty(world: World) -> None:
    state = Harness()
    _ask(state, text="", about="Promo 2x1")
    _choose(state, 0)
    _undo(state)
    assert state.cards[SLOT].current == ""


def test_choosing_says_it_is_not_saved_yet(world: World) -> None:
    state = Harness()
    _ask(state)
    Harness.choose.fn(state, SLOT, 0, TEXT, "lo guardado")
    card = state.cards[SLOT]
    assert card.saved == "lo guardado"
    assert card.announcement == vm.UNSAVED_LINE


def test_going_back_takes_the_announcement_away_until_another_is_chosen(world: World) -> None:
    state = Harness()
    _ask(state)
    _choose(state, 0)
    _undo(state)
    assert state.cards[SLOT].announcement == ""
    _choose(state, 0)
    assert state.cards[SLOT].announcement == vm.UNSAVED_LINE


@pytest.mark.parametrize(
    ("count", "line"),
    [(1, "Lista: 1 versión para elegir"), (2, "Listo: 2 versiones para elegir")],
)
def test_the_arrival_is_announced_with_its_number(world: World, count: int, line: str) -> None:
    world.texts = world.texts[:count]
    state = Harness()
    _ask(state)
    assert state.cards[SLOT].announcement == line


@pytest.mark.parametrize(
    ("left", "line"),
    [
        (1, "Puedes pedir versiones 1 vez más hoy para este video."),
        (7, "Puedes pedir versiones 7 veces más hoy para este video."),
    ],
)
def test_the_publication_counts_the_times_left(world: World, left: int, line: str) -> None:
    world.left = left
    state = Harness()
    _ask(state)
    assert state.cards[SLOT].left_text == line


@pytest.mark.parametrize("refused", [True, False])
def test_the_videos_cap_closes_every_variant(world: World, refused: bool) -> None:
    state = Harness()
    if refused:
        world.raises = server.ClipTextRefused(server.TEXT_DAILY_CAP)
    else:
        world.left, world.subject = 0, True
    _ask(state)

    card = state.cards[SLOT]
    assert state.capped_videos == [str(_DRAFT)] and state.business_block == ""
    assert card.error == "" and card.left_text == ""
    if refused:
        assert card.announcement == (
            "Ya usaste las 10 sugerencias de hoy para este video. Escríbelo tú o pide más mañana."
        )
    other = vm.slot_of(str(_DRAFT), vm.CAPTION, "another-variant")
    _ask(state, slot=other)
    assert len(world.calls) == 1 and other not in state.cards
    Harness.forget.fn(state)
    assert state.capped_videos == []


def test_an_editor_text_keeps_its_own_cap_and_words(world: World) -> None:
    world.left, world.subject = 0, True
    state = Harness()
    slot = vm.slot_of("c", vm.ON_SCREEN, "t1")
    _ask(state, slot=slot, target=vm.ON_SCREEN)
    card = state.cards[slot]
    assert card.capped and state.capped_videos == []
    assert card.left_text == server.left_today_text(0, subject=True)


@pytest.mark.parametrize(("target", "own"), [(vm.CAPTION, True), (vm.ON_SCREEN, False)])
def test_with_nothing_to_use_the_publication_points_above(
    world: World, target: str, own: bool
) -> None:
    world.raises = server.ClipTextRefused(server.TEXT_NOTHING_TO_USE)
    state = Harness()
    _ask(state, text="", target=target)
    said = state.cards[SLOT].error
    assert said == (
        "Escribe arriba, en una frase, de qué trata tu video y te proponemos el texto."
        if own
        else server.REFUSAL_TEXT[server.TEXT_NOTHING_TO_USE]
    )


def test_a_request_nobody_will_answer_does_not_lock_the_button(world: World) -> None:
    state = Harness()
    state.cards = {SLOT: vm.Card(busy=True, token="from-another-process")}
    Harness.load.fn(state)
    assert not state.cards[SLOT].busy


@pytest.mark.parametrize(
    ("first", "datum"),
    [
        ("Arepas a $5", "$5"),
        ("Arepas en promo 2x1", "2x1"),
        ("Arepas el 15 de agosto", "15 de agosto"),
        ("Abrimos a las seis y media", "seis y media"),
    ],
)
def test_retouching_a_version_keeps_the_data_it_says_nothing_about(
    world: World, first: str, datum: str
) -> None:
    world.texts = ("Ven por tus arepas.", "Las arepas de la casa.")
    state = Harness()
    _ask(state, text=first)
    _choose(state, 0)
    retouched = "Ven por tus arepas. Hoy"
    Harness.sync.fn(state, SLOT, retouched)
    assert any(datum in line for line in state.cards[SLOT].missing)

    _ask(state, text=retouched)

    assert world.calls[1][1]["text"] == retouched  # the kept data is for the lines only
    assert any(datum in line for line in state.cards[SLOT].versions[0].missing)


def test_a_new_value_of_the_same_kind_replaces_the_old_one(world: World) -> None:
    state = Harness()
    _ask(state, text="Arepas a $5 el 15 de agosto")
    _choose(state, 0)
    retouched = "Arepas ricas a $6."
    Harness.sync.fn(state, SLOT, retouched)
    assert not any("$5" in line for line in state.cards[SLOT].missing)
    assert any("15 de agosto" in line for line in state.cards[SLOT].missing)
    _ask(state, text=retouched)
    assert world.calls[1][1]["text"] == retouched
    lines = state.cards[SLOT].versions[0].missing
    assert any("15 de agosto" in line for line in lines) and not any("$5" in x for x in lines)


def test_a_price_taken_out_never_travels_and_is_still_pointed_out(world: World) -> None:
    world.texts = ("Ven por tus arepas.", "Las arepas de la casa.")
    state = Harness()
    _ask(state, text="Arepas a $5")
    _choose(state, 0)
    without = "Ven por tus arepas. Hoy"
    Harness.sync.fn(state, SLOT, without)
    _ask(state, text=without)
    _choose(state, 1)  # one as it came
    _ask(state, text=world.texts[1])

    assert [call[1]["text"] for call in world.calls[1:]] == [without, without]
    card = state.cards[SLOT]
    for lines in (card.missing, *(version.missing for version in card.versions)):
        assert "No incluye tu precio: $5." in lines


@pytest.mark.parametrize("how", ["typing", "asking"])
def test_an_emptied_field_starts_from_nothing(world: World, how: str) -> None:
    state = Harness()
    _ask(state)
    _choose(state, 0)
    if how == "typing":
        Harness.sync.fn(state, SLOT, "")
        card = state.cards[SLOT]
        assert not card.used and card.chosen == "" and card.missing == []
    else:  # the tap arrives before the state heard the field was emptied
        _ask(state, text="")
        assert not state.cards[SLOT].used and state.cards[SLOT].chosen == ""
    typed = "Jugos a $2"
    Harness.sync.fn(state, SLOT, typed)
    _ask(state, text=typed)
    assert world.calls[-1][1]["text"] == typed
    _choose(state, 0)
    _undo(state)
    assert state.cards[SLOT].current == typed


@pytest.mark.parametrize("tap", ["use", "back"])
def test_a_second_tap_before_the_write_lands_is_silent(world: World, tap: str) -> None:
    state = Harness()
    _ask(state)
    if tap == "back":
        _choose(state, 0)
    live = state.cards[SLOT].current  # the field, not written yet

    def press() -> Any:
        return _choose(state, 0, live) if tap == "use" else _undo(state, live)

    assert press() is not None
    written = state.cards[SLOT]
    assert press() is None
    assert state.cards[SLOT] == written and written.error == ""
    # typing of the owner's own still warns
    assert _choose(state, 1, "otra cosa") is None
    assert state.cards[SLOT].error != ""


@pytest.mark.parametrize("tap", ["choose", "undo"])
def test_the_real_state_writes_the_publications_text(tap: str) -> None:
    variant = "variant-1"
    slot = vm.slot_of(str(_DRAFT), vm.CAPTION, variant)
    state = st.ClipTextAiState()
    state.cards = {
        slot: vm.Card(
            versions=[vm.Version(text="Versión nueva")],
            current="Lo mío",
            original="Lo mío",
            used=tap == "undo",
        )
    }
    if tap == "choose":
        spec = st.ClipTextAiState.choose.fn(state, slot, 0, "Lo mío")
        expected = "Versión nueva"
    else:
        spec = st.ClipTextAiState.undo.fn(state, slot, "Lo mío")
        expected = "Lo mío"
    args = {str(name): json.loads(str(value)) for name, value in spec.args}
    review = SimpleNamespace(
        edit_mode=True,
        draft=SimpleNamespace(draft_id=str(_DRAFT)),
        selected_variant_id=variant,
        edit_caption="antes",
    )
    assert spec.handler.fn.__name__ == "use_suggested_caption"
    spec.handler.fn(review, **args)
    assert review.edit_caption == expected


@pytest.mark.parametrize("where", [1, 2, 3])
def test_a_cancelled_request_never_stays_running(
    world: World, monkeypatch: pytest.MonkeyPatch, where: int
) -> None:
    """Cancelled leaving the first lock, or waiting for a later one."""
    enter, leave = Harness.__aenter__, Harness.__aexit__
    seen: list[int] = []
    before = set(st._RUNNING)

    async def entered(self: Harness) -> Any:
        seen.append(1)
        if where > 1 and len(seen) == where:
            raise asyncio.CancelledError
        return await enter(self)

    async def left(self: Harness, *exc: Any) -> Any:
        if where == 1:
            raise asyncio.CancelledError
        return await leave(self, *exc)

    monkeypatch.setattr(Harness, "__aenter__", entered)
    monkeypatch.setattr(Harness, "__aexit__", left)
    with pytest.raises(asyncio.CancelledError):
        _ask(Harness())
    assert st._RUNNING == before
