"""m-25389196: «Editar video» of a made Clip — its state, its address, saving, and when its
button and its screen show. Offline: `.fn` handlers on standalone states, the outside faked."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import pickle
import re
import time
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
import reflex as rx
from qualify_api.creative.clip_ai_parts import AiPartVideo
from qualify_api.creative.clip_avatar import AVATAR_EFFECT_TEXT
from qualify_creative.schemas import ClipLogo, EffectUse

from . import clip_editor_vm, clip_joins_vm, clip_logo_vm, clip_texts_vm
from . import clip_made_editor_logo as logo_side
from . import clip_made_editor_rows_vm as rows_vm
from . import clip_made_editor_save as save
from . import clip_made_editor_state as editor
from . import clip_made_editor_view as view
from . import clip_made_editor_vm as vm
from .clip_joins_vm import FIND_HINT
from .clip_made_editor_provider import MadeClipRead
from .clip_made_editor_save import DAY_SPENT, FILES_MISSING, MOVED, OTHER, SaveOutcome
from .clip_made_editor_state import ClipMadeEditorState
from .creative_provider import ClipTextLook
from .test_clip_made_editor_vm import AVATAR, BRAND, OWN, PART, _full, _two_texts

_TENANT, _USER = UUID(int=101), UUID(int=103)
_LOGO = f"t/{_TENANT}/brand/{BRAND}/logo.png"
_LOGO_2 = f"t/{_TENANT}/brand/{BRAND}/logo-2.png"
_CLIP, _OTHER = str(UUID(int=7)), str(UUID(int=9))
S = ClipMadeEditorState


def _clip() -> vm.MadeClip:
    """`_full` as the server takes it: no effects."""
    full = _full()
    media = full.brief.media.model_copy(update={"effects": ()})
    parts = {PART: vm.PartFile(full.blocks[2].part_id, _part_video())}
    return vm.load(
        full.brief.model_copy(update={"media": media, "brand_id": BRAND}),
        parts=parts,
        avatar_keys={AVATAR},
    )


def _part_video() -> AiPartVideo:
    return AiPartVideo(
        asset_id=UUID(int=5),
        object_key=PART,
        seconds=5.0,
        params={"part": {"made_seconds": 5.0}},
    )


class _World:
    def __init__(self) -> None:
        self.clip: vm.MadeClip = _clip()
        self.read: MadeClipRead | None = MadeClipRead("", 3, self.clip)
        self.reads: list[tuple[UUID, UUID]] = []
        self.saves: list[tuple[Any, ...]] = []
        self.outcome = SaveOutcome()
        self.path, self.query = f"/drafts/{_CLIP}", {"editar": "video"}
        self.renewed: list[Any] = []
        self.on_save: Any = None
        self.spent = ""
        #: The state `_to` moves around.
        self.state: Any = None
        #: The brand's files as `brand_media` lists them; None = they cannot be read.
        self.brand: list[dict[str, str]] | None = [_brand_row(_LOGO), _brand_row(_LOGO_2)]
        self.session = (str(_TENANT), "login-1")
        #: `CreativeState`: «Editar texto» open over this piece.
        self.creative = SimpleNamespace(edit_mode=False, draft=None, _edit_kept=False)

    def read_clip(self, tenant_id: UUID, clip_id: UUID) -> MadeClipRead | None:
        self.reads.append((tenant_id, clip_id))
        return self.read

    def save(self, *args: Any) -> SaveOutcome:
        self.saves.append(args)
        if self.on_save is not None:
            self.on_save()
        return self.outcome

    def paths(self, _tenant: UUID, files: Any, renew: Any = ()) -> dict[str, str]:
        self.renewed.extend(renew)
        return {key: f"/m/{key}" for key, _kind in files}


def _brand_row(key: str, kind: str = "logo") -> dict[str, str]:
    return {"key": key, "label": "", "view": f"/m/{key}", "kind": kind, "usage": ""}


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> _World:
    box = _World()
    monkeypatch.setattr(clip_editor_vm, "CLIP_EDITOR_ON", True)
    monkeypatch.setattr(clip_joins_vm, "joins_enabled", lambda: True)
    monkeypatch.setenv("QUALIFY_CLIP_BLOCK_TRANSITIONS", "on")
    monkeypatch.delenv("QUALIFY_DEPLOY_ENV", raising=False)

    async def get_state(self: Any, cls: type) -> Any:
        if cls.__name__ == "CreativeState":
            return box.creative
        tenant, login = box.session
        return SimpleNamespace(session_tenant_id=tenant, _session_user_id=login, draft=None)

    monkeypatch.setattr(S, "get_state", get_state)
    monkeypatch.setattr(
        S,
        "router",
        property(
            lambda _s: SimpleNamespace(
                url=SimpleNamespace(path=box.path, query_parameters=box.query)
            )
        ),
    )
    monkeypatch.setattr(editor, "read_made_clip", box.read_clip)
    monkeypatch.setattr(editor, "file_paths", box.paths)
    monkeypatch.setattr(editor, "preview_look", lambda *_a: ClipTextLook())
    monkeypatch.setattr(editor, "business_rubro", lambda *_a: "comida")
    monkeypatch.setattr(editor, "day_spent_text", lambda _tenant: box.spent)
    monkeypatch.setattr(editor, "read_strips", lambda *_a: SimpleNamespace(strips={}))
    monkeypatch.setattr(editor, "acting_user_id", lambda _tenant: _USER)
    monkeypatch.setattr(editor, "save_made_clip", box.save)

    def brand_media(_tenant: UUID, _brand: UUID) -> list[dict[str, str]]:
        if box.brand is None:
            raise RuntimeError("no database")
        return box.brand

    monkeypatch.setattr(logo_side, "brand_media", brand_media)
    monkeypatch.setattr(logo_side, "only_svg_logos", lambda *_a: True)
    return box


async def _all(events: Any) -> list[Any]:
    return [event async for event in events]


async def _all_none(work: Any) -> None:
    await work


def _sync(state: ClipMadeEditorState) -> list[Any]:
    """It waits for nothing here, so it also runs inside another event."""
    running = S.sync_url.fn(state)
    try:
        running.send(None)
    except StopIteration as ended:
        return ended.value
    raise AssertionError("sync_url waited for something")


def _open(world: _World) -> ClipMadeEditorState:
    state = S()
    assert len(_sync(state)) == 1
    asyncio.run(_all(S.read.fn(state)))
    return state


def _save(state: ClipMadeEditorState) -> list[str]:
    return [str(event) for event in asyncio.run(_all(S.save.fn(state)))]


def _order(state: ClipMadeEditorState) -> list[str]:
    return [row["id"] for row in state.media_rows]


# -- opening -------------------------------------------------------------------------------


def test_the_address_opens_the_editor_for_the_business_and_piece(world: _World) -> None:
    state = _open(world)

    assert world.reads == [(_TENANT, UUID(_CLIP))]
    assert state.ready and not state.loading and not state.changed
    assert _order(state) == [f"block-{n}" for n in range(1, 6)]
    assert state.has_ai and state.help_lines[0] == editor.HINT_AI
    assert state.seq_json and state.problem == ""


@pytest.mark.parametrize("off", ["editor", "production"])
def test_where_it_is_off_the_address_goes_back_to_the_piece(
    world: _World, monkeypatch: pytest.MonkeyPatch, off: str
) -> None:
    if off == "editor":
        monkeypatch.setattr(clip_editor_vm, "CLIP_EDITOR_ON", False)
    else:  # with the button off for everybody
        monkeypatch.setattr(editor, "BUTTON_ON", False)
        monkeypatch.setenv("QUALIFY_DEPLOY_ENV", "production")
    state = S()
    (event,) = _sync(state)

    assert f"/drafts/{_CLIP}" in str(event) and "editar" not in str(event)
    assert state.piece_id == "" and world.reads == []


@pytest.mark.parametrize("reason", ["character_scenes", "approved", "purged", "queue_off", None])
def test_a_video_that_cannot_be_edited_says_why(world: _World, reason: str | None) -> None:
    world.read = None if reason is None else MadeClipRead(reason, 3)
    state = _open(world)

    assert state.closed and not state.ready
    assert reason is None or reason not in state.closed


def test_a_failed_read_offers_to_try_again(world: _World, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_a: Any) -> None:
        raise RuntimeError("sin base")

    monkeypatch.setattr(editor, "read_made_clip", broken)
    state = _open(world)

    assert state.closed and state.closed_retry
    assert "sin base" not in state.closed


def test_a_late_read_of_another_piece_is_dropped(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = S()
    _sync(state)

    def moves(*_a: Any) -> MadeClipRead:
        state._reset(_OTHER)
        return MadeClipRead("", 3, _full())

    monkeypatch.setattr(editor, "read_made_clip", moves)
    asyncio.run(_all(S.read.fn(state)))

    assert state.piece_id == _OTHER and not state.ready and state._clip is None


def test_the_state_can_be_stored(world: _World) -> None:
    state = _open(world)
    assert pickle.loads(pickle.dumps(state._made())) == world.clip


# -- changing ------------------------------------------------------------------------------


def test_a_block_moves_by_drag_and_by_keyboard(world: _World) -> None:
    state = _open(world)
    S.drop_block.fn(state, "block-2", "move", 0)
    assert _order(state)[:2] == ["block-2", "block-1"]
    assert state.changed and state.notice

    S.block_key.fn(state, "block-2", "", "ArrowRight")
    assert _order(state) == [f"block-{n}" for n in range(1, 6)]
    assert not state.changed  # back as it was: nothing to save


def test_removing_leaves_the_focus_beside_and_never_an_empty_video(world: _World) -> None:
    state = _open(world)
    for block in ("block-1", "block-2", "block-3", "block-4"):
        S.select.fn(state, block)
        assert "focusAfter" in str(S.bar_action.fn(state, clip_editor_vm.REMOVE))
        assert state.selected == "" and "uitaste" in state.notice
    S.select.fn(state, "block-5")

    assert S.bar_action.fn(state, clip_editor_vm.REMOVE) is None
    assert _order(state) == ["block-5"]
    assert "sin nada que mostrar" in state.block_problem


def test_a_day_with_no_changes_left_is_said_on_opening(world: _World) -> None:
    world.spent = save.DAY_SPENT_TEXT
    state = _open(world)
    assert state.reason == "Hoy ya no quedan cambios. Mañana podrás editar este video."
    S.select.fn(state, "block-1")
    S.bar_action.fn(state, clip_editor_vm.REMOVE)
    assert state.changed and state.save_off and state.reason == save.DAY_SPENT_TEXT

    world.spent = ""  # the next day, after a reload
    asyncio.run(_all_none(S.renew_paths.fn(state)))
    assert not state.save_off


def test_only_what_helps_now_is_said_under_the_tracks(world: _World) -> None:
    state = _open(world)
    assert state.help_lines == [editor.HINT_AI, editor.HINT_MOVE, FIND_HINT]
    assert editor.HINT_MOVE == "Mantén pulsado un bloque y arrástralo para moverlo."

    S.select.fn(state, "block-1")
    assert state.help_lines == []  # only the live line: what just happened
    S.open_join.fn(state, state.joins[0]["id"])
    state.sum_line = "Tus partes suman 11 s."
    assert state.help_lines == ["Tus partes suman 11 s."]
    state.sum_line = ""
    assert state.help_lines == []
    S.close_join.fn(state)

    S.open_join.fn(state, state.joins[0]["id"])
    state.sum_line, state.side_note = "Dura 11 s.", "«Hola» ahora dura menos."
    assert state.help_lines == ["«Hola» ahora dura menos.", "Dura 11 s."]
    S.close_join.fn(state)
    S.select.fn(state, "block-1")
    assert state.side_note == ""
    S.done.fn(state)

    for block in ("block-1", "block-2", "block-3", "block-4"):
        S.select.fn(state, block)
        S.bar_action.fn(state, clip_editor_vm.REMOVE)
    assert "uitaste" in state.notice and state.help_lines == [editor.HINT]  # one block left


def test_a_chosen_block_brings_its_panel_into_view(world: _World) -> None:
    state = _open(world)
    assert "reveal" in str(S.select.fn(state, "block-1")) and state.selected == "block-1"
    assert S.select.fn(state, "block-1") is None and state.selected == ""


def test_a_page_drawn_after_the_read_takes_the_focus(world: _World) -> None:
    state = S()
    _sync(state)
    assert S.page_shown.fn(state) is None  # still reading: the read focuses it
    asyncio.run(_all(S.read.fn(state)))
    assert editor.TITLE_ID in str(S.page_shown.fn(state))


def test_an_avatar_is_never_trimmed(world: _World) -> None:
    state = _open(world)
    for edge in ("start", "end"):
        S.drop_block.fn(state, "block-4", edge, 1.0)
        S.block_key.fn(state, "block-4", edge, "ArrowLeft")
    assert not state.changed


def test_a_photo_shows_its_picture(world: _World) -> None:
    state = _open(world)
    shown = {row["kind"]: row["thumb"] for row in state.media_rows}
    photo = next(b for b in state._made().blocks if b.kind == "photo")
    assert shown["photo"] == f"/m/{photo.segment.key}" and shown["video"] == ""


def test_an_own_video_and_a_photo_are_trimmed(world: _World) -> None:
    state = _open(world)
    S.drop_block.fn(state, "block-5", "end", 6.5)
    S.drop_block.fn(state, "block-1", "end", 1.5)
    segments = vm.save_args(state._made())["segments"]

    assert (segments[4].start_s, segments[4].end_s) == (4, 6.5)
    assert segments[0].end_s == 1.5
    assert segments[1] is world.clip.brief.media.segments[1]  # untouched, as it was read


def test_an_ai_part_is_trimmed_with_its_buttons_and_escape_gives_it_back(world: _World) -> None:
    state = _open(world)
    S.select.fn(state, "block-3")
    assert state.trim["label"] and state.trim["free"] == ""  # saving says what it costs
    S.drop_block.fn(state, "block-3", "trim-end", 4.5)
    segment = vm.save_args(state._made())["segments"][2]
    assert segment.end_s - segment.start_s == 4.5
    S.drop_block.fn(state, "block-3", "undo", 0)
    assert not state.changed


def test_a_part_with_no_known_length_says_why_it_is_not_trimmed(world: _World) -> None:
    clip = _full()
    part = dataclasses.replace(clip.blocks[2], made=None, trim_code="trim_unknown_length")
    clip = dataclasses.replace(clip, blocks=(*clip.blocks[:2], part, *clip.blocks[3:]))
    world.read = MadeClipRead("", 3, clip)
    state = _open(world)
    S.select.fn(state, "block-3")

    assert state.trim == {} and state.block_problem


def test_a_join_changes_kind_and_seconds_and_goes(world: _World) -> None:
    state = _open(world)
    S.open_join.fn(state, "block-3")
    assert state.join_chosen["kind"] == clip_joins_vm.FADE
    S.set_join_seconds.fn(state, [0.3])
    use = vm.save_args(state._made())["segments"][2].transition_in
    assert dict(use.params)["duration_s"] == 0.3
    S.set_join.fn(state, clip_joins_vm.CUT)
    assert vm.save_args(state._made())["segments"][2].transition_in is None
    assert float(state.total) == 16

    S.open_join.fn(state, "block-4")
    S.set_join.fn(state, clip_joins_vm.FADE)  # beside the avatar: not offered
    assert vm.save_args(state._made())["segments"][3].transition_in is None


# -- texts and effects ---------------------------------------------------------------------


def _text(state: ClipMadeEditorState, text_id: str) -> Any:
    return next(t.value for t in state._made().texts if t.id == text_id)


def _effects(state: ClipMadeEditorState) -> list[tuple[Any, ...]]:
    found = vm.save_args(state._made())["effects"]
    return [(e.effect_id, e.version, e.start_s, e.end_s) for e in found]


def test_a_text_changes_words_look_and_time_and_nothing_else(world: _World) -> None:
    state = _open(world)
    before = vm.save_args(state._made())
    S.select.fn(state, "text-2")
    assert state.text_row["id"] == "text-2" and state.text_row["text"] == "Parte"

    for words in ("Part", "Par", "Para ti "):
        S.type_text.fn(state, "text-2", words)
    assert state.text_row["text"] == "Para ti "  # as he types it
    S.typed.fn(state, "text-2", "Para ti ")
    assert state.notice == clip_editor_vm.TEXT_CHANGED_LINE
    S.set_text_place.fn(state, "text-2", ["middle"])
    S.set_text_fade.fn(state, "text-2", [0.8])
    S.set_text_layout.fn(state, "text-2", "band")
    S.set_text_size.fn(state, "text-2", "small")
    S.set_text_motion_in.fn(state, "text-2", "slide")
    S.drop_block.fn(state, "text-2", "time", 5.2)
    S.block_key.fn(state, "text-2", "end", "ArrowRight")

    value = _text(state, "text-2")
    assert (value.text, value.place, value.fade_s) == ("Para ti", "middle", 0.8)
    assert (value.layout_id, value.text_size, value.motion_in) == ("band", "small", "slide")
    assert (value.start_s, value.end_s) == (5.0, 7.5)
    after = vm.save_args(state._made())
    assert after["segments"] == before["segments"]
    assert after["text_layers"][::2] == before["text_layers"][::2]


def test_a_new_text_is_not_in_the_video_until_it_says_something(world: _World) -> None:
    state = _open(world)
    S.select.fn(state, "text-1")
    S.bar_action.fn(state, clip_editor_vm.REMOVE)
    S.hear_time.fn(state, 9.0, "pause")
    said = " ".join(str(event) for event in S.add.fn(state, "text"))
    new = state.selected
    assert "clip-text-field" in said and state.text_row["id"] == new
    assert state.text_row["added_line"].startswith("Pusiste un texto de 0:09")
    assert len(vm.save_args(state._made())["text_layers"]) == 2

    S.type_text.fn(state, new, "Hola")
    S.typed.fn(state, new, "Hola")
    assert state.notice == clip_editor_vm.TEXT_PUT_LINE
    assert vm.save_args(state._made())["text_layers"][-1].text == "Hola"
    assert state.texts_full and state.add_note == clip_texts_vm.TEXTS_FULL
    S.done.fn(state)
    assert S.add.fn(state, "text") == [] and len(state.text_rows) == 3


def test_a_text_left_empty_is_not_kept(world: _World) -> None:
    state = _open(world)
    S.select.fn(state, "text-2")
    S.type_text.fn(state, "text-2", " ")
    assert state.text_open and [r["id"] for r in state.text_rows] == ["text-1", "text-3"]
    assert state.chosen_label == clip_texts_vm.TITLE
    S.done.fn(state)
    assert state.notice == clip_texts_vm.TEXT_REMOVED_LINE
    assert [row["id"] for row in state.text_rows] == ["text-1", "text-3"]

    S.add.fn(state, "text")
    S.done.fn(state)
    assert state.notice == "" and len(state.text_rows) == 2


def test_two_texts_in_one_place_say_so_in_the_panel_and_stop_the_save(world: _World) -> None:
    state = _open(world)
    S.select.fn(state, "text-2")
    S.set_text_place.fn(state, "text-2", "top")
    assert state.text_warning == state.problem == clip_texts_vm.clash_line("top")
    assert state.save_off
    S.set_text_place.fn(state, "text-2", "bottom")
    assert state.text_warning == "" and not state.changed


def test_effects_go_on_the_parts_marked_and_never_over_the_avatar(world: _World) -> None:
    state = _open(world)
    S.add.fn(state, "effect")
    assert state.effects_open and state.effect_avatar_note == rows_vm.NOT_OVER_AVATAR
    parts = [row["id"] for row in state.effect_part_rows]
    assert parts == ["block-1", "block-2", "block-3", "block-5"] == state.effect_parts
    S.toggle_effect_part.fn(state, "block-4")
    S.toggle_effect_part.fn(state, "block-1")
    S.toggle_effect_part.fn(state, "block-2")
    choice = state.effect_choices[0]["id"]
    S.add_effect.fn(state, choice)

    assert not state.effects_open and state.chosen_kind == "effect"
    assert [span[2:] for span in _effects(state)] == [(3.5, 8.5), (11.5, 15.5)]
    assert "en 2 partes" in state.notice and state.problem == ""

    S.drop_block.fn(state, state.selected, "time@1", 9)  # the avatar is there
    assert state.block_problem == state.notice == AVATAR_EFFECT_TEXT
    S.drop_block.fn(state, state.selected, "end", 6)
    assert _effects(state)[0][2:] == (3.5, 6.0)
    S.add.fn(state, "effect")
    S.add_effect.fn(state, choice)
    assert state.effect_error and len(_effects(state)) == 2


def test_an_effect_moved_keeps_what_it_is(world: _World) -> None:
    use = EffectUse(effect_id="humo_capa", version=1, params={"intensity": 0.3}, start_s=1, end_s=3)
    clip = _clip()
    media = clip.brief.media.model_copy(update={"effects": (use,)})
    world.read = MadeClipRead(
        "", 3, vm.load(clip.brief.model_copy(update={"media": media}), avatar_keys={AVATAR})
    )
    state = _open(world)
    S.block_key.fn(state, "effect-1", "", "ArrowRight")
    moved = vm.save_args(state._made())["effects"][0]
    assert moved == use.model_copy(update={"start_s": 1.5, "end_s": 3.5})
    S.block_key.fn(state, "effect-1", "", "ArrowLeft")
    assert not state.changed


# -- «Deshacer» ----------------------------------------------------------------------------


@pytest.mark.parametrize("gone", ["block-1", "block-3", "text-2"])
def test_undo_gives_back_exactly_what_the_last_remove_took(world: _World, gone: str) -> None:
    state = _open(world)
    before = state._made()
    S.select.fn(state, gone)
    S.bar_action.fn(state, clip_editor_vm.REMOVE)
    said = state.notice
    assert state.can_undo and state.changed and "uitaste" in said
    S.select.fn(state, "block-2")  # looking at another block is not a change
    assert state.can_undo and state.notice == said

    assert f'focusAfter("{gone}")' in _script(S.undo.fn(state))
    assert state._made() is before and not state.can_undo
    assert not state.changed and state.save_off
    assert state.notice.startswith("Devolvimos ")
    assert S.undo.fn(state) is None


def _script(event: Any) -> str:
    return str(event).replace("\\", "")


@pytest.mark.parametrize("what", ["change", "save", "leave", "retry"])
def test_undo_is_only_for_the_last_remove(world: _World, what: str) -> None:
    state = _open(world)
    S.select.fn(state, "block-1")
    S.bar_action.fn(state, clip_editor_vm.REMOVE)
    if what == "change":
        S.drop_block.fn(state, "block-2", "end", 2)
    elif what == "save":
        world.outcome = SaveOutcome("No pudimos guardar tus cambios.", OTHER)
        _save(state)
    elif what == "leave":
        S.discard.fn(state)
    else:
        S.retry.fn(state)
    assert not state.can_undo and state._undo is None


def test_undo_brings_back_a_block_whose_file_is_gone_still_marked(world: _World) -> None:
    state = _changed(world)
    world.outcome = SaveOutcome("Ya no encontramos Foto 2.", FILES_MISSING, ("block-1",))
    _save(state)
    S.bar_action.fn(state, clip_editor_vm.REMOVE)
    assert state.problem == ""
    S.undo.fn(state)
    assert state._missing == ["block-1"] and state.save_off


def test_texts_left_on_top_of_each_other_stay_named_until_they_part(world: _World) -> None:
    world.read = MadeClipRead("", 3, _two_texts((3, 4), (4, 5)))
    state = _open(world)
    S.drop_block.fn(state, "block-1", "end", 4)
    first = state.problem
    S.drop_block.fn(state, "block-2", "end", 8)

    assert first and state.problem == first and state.save_off
    assert [row["warn"] for row in state.text_rows] == ["1", "1"]
    S.drop_block.fn(state, "block-1", "end", 5)
    assert [row["warn"] for row in state.text_rows] == ["", ""]
    assert state.problem == "" and not state.save_off


# -- saving --------------------------------------------------------------------------------


def _changed(world: _World) -> ClipMadeEditorState:
    state = _open(world)
    S.drop_block.fn(state, "block-2", "move", 0)
    return state


def test_it_saves_once_over_the_version_read_and_goes_back_to_the_piece(world: _World) -> None:
    state = _changed(world)
    kept = state._made()
    twice: list[list[str]] = []
    world.on_save = lambda: None

    async def both() -> None:
        async def one() -> None:
            twice.append([str(e) for e in await _all(S.save.fn(state))])

        await asyncio.gather(one(), one())

    asyncio.run(both())

    assert world.saves == [(_TENANT, _USER, UUID(_CLIP), kept, 3)]
    said = " ".join(sum(twice, []))
    assert "load_draft" in said and "refresh_now" in said
    assert state.piece_id == "" and state.saved_piece == _CLIP and state._in_flight == {}


def test_nothing_changed_is_not_saved(world: _World) -> None:
    state = _open(world)
    assert _save(state) == [] and world.saves == []
    assert state.reason == editor.NO_CHANGES


def test_after_a_failed_save_his_changes_stay_over_the_new_revision(world: _World) -> None:
    state = _changed(world)
    kept = state._made()
    world.outcome = SaveOutcome("No pudimos guardar tus cambios.", OTHER)
    world.read = MadeClipRead("", 4, _full_as(world.clip))
    said = _save(state)

    assert state.error == world.outcome.text and editor.ERROR_ID in " ".join(said)
    assert state._made() is kept and state.changed and not state.saving
    assert state._revision == 4
    world.outcome = SaveOutcome()
    _save(state)
    assert world.saves[-1][-1] == 4


def _full_as(clip: vm.MadeClip) -> vm.MadeClip:
    """The same recipe, read again."""
    return dataclasses.replace(clip)


def test_after_a_failed_save_another_recipe_is_never_written_over(world: _World) -> None:
    state = _changed(world)
    world.outcome = SaveOutcome("No pudimos guardar tus cambios.", OTHER)
    world.read = MadeClipRead("", 4, _two_texts((0, 1), (2, 3)))
    _save(state)

    assert state._revision == 3  # the next save is refused as moved


def test_another_version_offers_to_open_it(world: _World) -> None:
    state = _changed(world)
    world.outcome = SaveOutcome("Tu video cambió mientras tanto.", MOVED)
    _save(state)

    assert state.moved and state.save_off and state.reason == ""
    assert S.retry.fn(state) is not None
    assert not state.moved and state.loading and not state.changed


def test_a_missing_file_marks_its_block_until_it_is_removed(world: _World) -> None:
    state = _changed(world)
    world.outcome = SaveOutcome("Ya no encontramos Foto 2.", FILES_MISSING, ("block-1",))
    _save(state)
    warned = [row["id"] for row in state.media_rows if row["warn"]]
    assert warned == ["block-1"] and state.save_off

    S.bar_action.fn(state, clip_editor_vm.REMOVE)
    assert not any(row["warn"] for row in state.media_rows)
    assert not state.save_off and state.error == ""


def test_a_missing_file_leaves_its_block_chosen_and_says_it_in_its_name(world: _World) -> None:
    state = _changed(world)
    world.outcome = SaveOutcome("Ya no encontramos Foto 2.", FILES_MISSING, ("block-1",))
    said = _save(state)

    assert state.selected == "block-1" and editor.ERROR_ID in " ".join(said)
    assert state.chosen["name"].endswith("Ya no encontramos Foto 2.")


def test_a_refusal_is_not_followed_by_the_free_line(world: _World) -> None:
    state = _changed(world)
    assert state.reason == editor.SAVE_NOTE
    world.outcome = SaveOutcome("No pudimos guardar tus cambios.", OTHER)
    _save(state)
    assert state.reason == "" and not state.save_off


def test_with_the_days_changes_spent_saving_stays_off(world: _World) -> None:
    state = _changed(world)
    world.outcome = SaveOutcome("Ya usaste los 10 cambios de hoy.", DAY_SPENT)
    _save(state)
    assert state.save_off and state.reason == ""  # the refusal on screen says it
    S.drop_block.fn(state, "block-2", "move", 1)
    S.drop_block.fn(state, "block-2", "end", 2)
    assert state.save_off and state.reason == world.outcome.text
    _save(state)
    assert len(world.saves) == 1


def _goes_to(world: _World, state: ClipMadeEditorState, piece: str) -> None:
    """The owner opens another piece's editor while the save is on its way."""
    world.path = f"/drafts/{piece}"
    _sync(state)


def test_a_save_refused_with_another_piece_open_keeps_his_changes(world: _World) -> None:
    state = _changed(world)
    order = _order(state)
    world.outcome = SaveOutcome("No pudimos guardar tus cambios.", OTHER)
    world.on_save = lambda: _goes_to(world, state, _OTHER)
    said = " ".join(_save(state))

    assert world.outcome.text in said  # the toast
    assert state.piece_id == _OTHER and state.error == "" and not state.changed

    world.read = MadeClipRead("", 5, world.clip)
    _goes_to(world, state, _CLIP)
    asyncio.run(_all(S.read.fn(state)))
    assert _order(state) == order and state.changed and state._revision == 5
    assert state.error == world.outcome.text and state._kept == {}


def test_refused_changes_never_come_back_over_a_newer_recipe(world: _World) -> None:
    state = _changed(world)
    world.outcome = SaveOutcome("No pudimos guardar tus cambios.", OTHER)
    world.on_save = lambda: _goes_to(world, state, _OTHER)
    _save(state)
    world.read = MadeClipRead("", 5, _two_texts((0, 1), (2, 3)))
    _goes_to(world, state, _CLIP)
    asyncio.run(_all(S.read.fn(state)))

    assert state.changed and state.moved and state.save_off


def test_a_save_accepted_with_another_piece_open_leaves_that_one_alone(world: _World) -> None:
    state = _changed(world)
    world.on_save = lambda: _goes_to(world, state, _OTHER)
    said = " ".join(_save(state))

    assert state.piece_id == _OTHER and state.saved_piece == _CLIP
    assert "history.back" not in said and state._kept == {} and state._in_flight == {}


def test_a_save_refused_on_another_page_says_so_and_keeps_the_editor(world: _World) -> None:
    state = _changed(world)
    world.outcome = SaveOutcome("No pudimos guardar tus cambios.", OTHER)
    world.on_save = lambda: S.page_left.fn(state)
    said = " ".join(_save(state))

    assert "toast" in said and world.outcome.text in said
    assert state.changed and state.error == world.outcome.text


def test_coming_back_with_the_save_on_its_way_waits_and_gets_his_changes(world: _World) -> None:
    state = _changed(world)
    order = _order(state)
    world.outcome = SaveOutcome("No pudimos guardar tus cambios.", OTHER)

    def out_and_back() -> None:
        _goes_to(world, state, _OTHER)
        _goes_to(world, state, _CLIP)
        assert state.saving

    world.on_save = out_and_back
    _save(state)
    assert not state.saving and state.loading
    asyncio.run(_all(S.read.fn(state)))
    assert _order(state) == order and state.changed


def test_the_browsers_back_waits_for_a_save_on_its_way(world: _World) -> None:
    state = _changed(world)
    state.saving, state._in_flight = True, {_CLIP: time.time()}
    world.query = {}
    (event,) = _sync(state)
    assert "editar=video" in str(event) and state.saving and not state.leave_open


def test_a_save_lost_in_a_restart_does_not_lock_him_in(world: _World) -> None:
    state = _changed(world)
    state.saving = True
    state._in_flight = {_CLIP: time.time() - editor.SAVE_HOLD_S - 1}
    assert S.check_saving.fn(state) is not None
    assert not state.saving and state._in_flight == {} and state.error and not state.save_off

    state = _open(world)
    state.saving = True  # and one with nothing in flight at all
    world.query = {}
    assert _sync(state) == [] and state.piece_id == ""


def test_the_heartbeat_leaves_a_live_save_alone(world: _World) -> None:
    state = _changed(world)
    state.saving, state._in_flight = True, {_CLIP: time.time()}
    assert S.check_saving.fn(state) is None and state.saving


def test_the_saved_wait_is_forgotten_once_the_piece_is_made(world: _World) -> None:
    state = _changed(world)
    _save(state)
    S.forget_saved.fn(state, _CLIP, 3)  # the detail still shows the version saved over
    S.forget_saved.fn(state, _OTHER, 9)
    assert (state.saved_piece, state.saved_revision) == (_CLIP, 3)
    S.forget_saved.fn(state, _CLIP, 4)  # made, even if its wait was never on screen
    assert state.saved_piece == ""


@pytest.mark.parametrize("who", [("", ""), (str(UUID(int=102)), "login-1"), None])
@pytest.mark.parametrize("text", ["", "No pudimos guardar tus cambios."])
def test_a_save_that_ends_in_another_session_leaves_no_trace(
    world: _World, text: str, who: tuple[str, str] | None
) -> None:
    """After a logout, in another business, or with another person in the same one."""
    state = _changed(world)
    world.outcome = SaveOutcome(text, OTHER if text else "")

    def another_session() -> None:
        world.session = who or (str(_TENANT), "login-2")
        state._reset()
        state._in_flight = {}

    world.on_save = another_session
    assert _save(state) == []
    assert state.saved_piece == "" and state._kept == {} and state._in_flight == {}
    assert state.piece_id == "" and state.error == "" and not state.changed


def _saves_again(
    world: _World, state: ClipMadeEditorState, retry: Any, ends: SaveOutcome | None = None
) -> list[str]:
    """A save given up for lost that ends well after `retry`, another save, has ended. What
    both of them said."""
    said: list[str] = []

    async def both() -> None:
        lost = S.save.fn(state)
        calls = 0

        async def lost_call(call: Any, *args: Any) -> Any:
            nonlocal calls
            if call is editor.save_made_clip and not calls:
                calls = 1
                state._in_flight = {_CLIP: time.time() - editor.SAVE_HOLD_S - 1}
                S.check_saving.fn(state)
                assert not state.saving and state.error
                await retry(said)
                world.outcome = ends or SaveOutcome()
            return call(*args)

        editor.asyncio.to_thread = lost_call
        said.extend([str(event) for event in await _all(lost)])

    real = asyncio.to_thread
    try:
        asyncio.run(both())
    finally:
        editor.asyncio.to_thread = real
    return said


def test_a_lost_save_that_ended_well_forgets_the_retry_it_refused(world: _World) -> None:
    state = _changed(world)

    async def refused_elsewhere(said: list[str]) -> None:
        world.outcome = SaveOutcome("Tu video cambió mientras tanto.", MOVED)
        world.on_save = lambda: _goes_to(world, state, _OTHER)
        said.extend([str(event) for event in await _all(S.save.fn(state))])
        assert _CLIP in state._kept

    _saves_again(world, state, refused_elsewhere)

    assert state._kept == {} and state.saved_piece == _CLIP
    assert state.piece_id == _OTHER and state.error == ""


def test_a_retry_refused_after_the_lost_save_ended_well_says_nothing(world: _World) -> None:
    state = _changed(world)
    kept = state._made()

    def first_ends_well() -> None:
        state.saved_piece, state.saved_revision = _CLIP, 3
        state._saved_recipe = vm.save_args(kept)
        state._reset()

    world.outcome = SaveOutcome("Tu video cambió mientras tanto.", MOVED)
    world.on_save = first_ends_well

    assert _save(state) == []
    assert state._kept == {} and state._in_flight == {} and state.saved_piece == _CLIP


def test_other_changes_made_after_a_lost_save_are_told_there_is_a_newer_version(
    world: _World,
) -> None:
    state = _changed(world)

    async def goes_on(_said: list[str]) -> None:
        S.drop_block.fn(state, "block-3", "move", 0)

    said = " ".join(_saves_again(world, state, goes_on))

    assert state.error == editor.SAVE_MOVED_TEXT and state.moved and state.save_off
    assert _order(state)[0] == "block-3" and state.changed and state.saved_piece == _CLIP
    assert "load_draft" in said and "history.back" not in said


def test_the_same_changes_after_a_lost_save_just_close(world: _World) -> None:
    state = _changed(world)

    async def nothing(_said: list[str]) -> None:
        return None

    _saves_again(world, state, nothing)
    assert state.piece_id == "" and state.saved_piece == _CLIP and state.error == ""


def _lost_then_left(world: _World, state: ClipMadeEditorState) -> Any:
    """What he does while a save given up for lost is still on its way: goes on, and leaves."""

    async def goes_on_and_leaves(_said: list[str]) -> None:
        S.drop_block.fn(state, "block-3", "move", 0)
        _to(world, _OTHER)
        assert _CLIP in state._kept

    return goes_on_and_leaves


@pytest.mark.parametrize("text", ["", "No pudimos guardar tus cambios."], ids=["saved", "refused"])
def test_a_lost_saves_late_answer_keeps_what_he_changed_after(world: _World, text: str) -> None:
    state = world.state = _changed(world)
    go = _lost_then_left(world, state)
    _saves_again(world, state, go, SaveOutcome(text, OTHER if text else ""))

    assert vm.save_args(state._kept[_CLIP][0])["segments"] != vm.save_args(world.clip)["segments"]
    assert _order_of(state._kept[_CLIP][0])[0] == "block-3"


def _order_of(clip: Any) -> list[str]:
    return [block.id for block in clip.blocks]


def test_after_a_late_success_the_kept_changes_come_back_as_a_newer_version(
    world: _World,
) -> None:
    state = world.state = _changed(world)
    _saves_again(world, state, _lost_then_left(world, state))

    media = world.clip.brief.media.model_copy(update={"text_layers": ()})
    brief = world.clip.brief.model_copy(update={"media": media})
    world.read = MadeClipRead("", 4, dataclasses.replace(world.clip, brief=brief))
    _to(world, _CLIP)
    asyncio.run(_all(S.read.fn(state)))

    assert state.moved and state.error == editor.SAVE_MOVED_TEXT
    assert _order(state)[0] == "block-3"


def test_leaving_while_it_saves_keeps_nothing_aside(world: _World) -> None:
    state = world.state = _changed(world)
    state.saving, state._in_flight = True, {_CLIP: time.time()}

    _to(world, _OTHER)

    assert state._kept == {}


# -- leaving -------------------------------------------------------------------------------


def test_leaving_with_changes_asks_first(world: _World) -> None:
    state = _changed(world)
    assert S.request_close.fn(state) == [] and state.leave_open
    S.stay.fn(state)
    assert state.changed and not state.leave_open
    events = " ".join(str(e) for e in S.discard.fn(state))
    assert f"/drafts/{_CLIP}" in events and state.piece_id == ""
    assert world.saves == []


def test_the_browsers_back_with_changes_asks_and_keeps_the_address(world: _World) -> None:
    state = _changed(world)
    world.query = {}
    (event,) = _sync(state)
    assert state.leave_open and "editar=video" in str(event)
    world.query = {"editar": "video"}
    (event,) = _sync(state)
    assert state.changed and "renew_paths" in repr(event)  # and a reload keeps his changes
    asyncio.run(_all_none(S.renew_paths.fn(state)))
    assert set(world.renewed) == {b.segment.key for b in state._made().blocks} and state.changed


def test_a_reload_without_changes_reads_the_clip_again(world: _World) -> None:
    state = _open(world)
    world.read = MadeClipRead("", 8, world.clip)
    assert len(_sync(state)) == 1 and state.loading
    asyncio.run(_all(S.read.fn(state)))
    assert state._revision == 8 and len(world.reads) == 2


def test_back_without_changes_closes_and_another_piece_never_inherits(world: _World) -> None:
    state = _open(world)
    world.query = {}
    assert _sync(state) == [] and state.piece_id == ""

    state = _changed(world) if world.query.update({"editar": "video"}) is None else state
    world.path = f"/drafts/{_OTHER}"
    _sync(state)
    assert state.piece_id == _OTHER and not state.changed and state._clip is None


def test_opened_from_the_detail_it_leaves_with_the_browsers_back(world: _World) -> None:
    state = S()
    assert "editar=video" in str(asyncio.run(S.open_editor.fn(state, _CLIP)))
    _sync(state)
    asyncio.run(_all(S.read.fn(state)))
    assert "history.back" in " ".join(str(e) for e in S.request_close.fn(state))


# -- the preview's files -------------------------------------------------------------------


def test_a_video_that_does_not_load_gets_a_new_address_once(world: _World) -> None:
    state = _open(world)
    again = S.report_media.fn(state, OWN, -1)
    assert again is not None
    asyncio.run(S.renew_path.fn(state, OWN))
    assert world.renewed == [OWN]
    assert S.report_media.fn(state, OWN, -1) is None
    assert state._paths[OWN] == "" and state._paths[PART]
    assert S.report_media.fn(state, "de-otro", 5) is None


def test_a_late_new_address_is_not_for_the_next_piece(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _open(world)

    def late(*_a: Any, **_k: Any) -> dict[str, str]:
        state._reset(_OTHER)
        return {OWN: "/tarde"}

    monkeypatch.setattr(editor, "file_paths", late)
    asyncio.run(S.renew_path.fn(state, OWN))
    assert state._paths == {}


def test_a_measured_video_can_be_made_longer_than_its_cut(world: _World) -> None:
    state = _open(world)
    S.report_media.fn(state, OWN, 20.0)
    S.drop_block.fn(state, "block-5", "end", 9)
    assert vm.save_args(state._made())["segments"][4].end_s == 9


# -- the button and the screen -------------------------------------------------------------


def test_the_button_needs_the_editors_own_switch(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert editor.BUTTON_ON is True
    monkeypatch.setattr(clip_editor_vm, "CLIP_EDITOR_ON", False)
    state = S()
    asyncio.run(S.load_entry.fn(state, _CLIP))
    assert world.reads == [] and state.entry_piece == ""


def test_with_the_button_off_nothing_is_offered_nor_read(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(editor, "BUTTON_ON", False)
    assert editor.EDIT_VIDEO not in str(view.edit_video_entry())
    state = S()
    asyncio.run(S.load_entry.fn(state, _CLIP))
    assert world.reads == [] and state.entry_piece == ""


@pytest.mark.parametrize(
    ("reason", "offered", "off"),
    [("", True, False), ("character_scenes", True, True), ("approved", False, False)],
)
def test_once_on_the_button_shows_only_where_it_leads_somewhere_or_says_why(
    world: _World, monkeypatch: pytest.MonkeyPatch, reason: str, offered: bool, off: bool
) -> None:
    monkeypatch.setattr(editor, "BUTTON_ON", True)
    world.read = MadeClipRead(reason, 3)
    state = S()
    asyncio.run(S.load_entry.fn(state, _CLIP))

    assert (state.entry_piece == _CLIP, bool(state.entry_note)) == (offered, off)


def test_a_late_entry_is_not_offered_on_the_next_piece(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(editor, "BUTTON_ON", True)
    state = S()
    asked: list[UUID] = []

    async def both() -> None:
        def slow(_tenant: UUID, clip: UUID) -> MadeClipRead:
            asked.append(clip)
            if str(clip) == _CLIP:  # its answer lands after the next piece asked
                time.sleep(0.2)
                return MadeClipRead("character_scenes", 3)
            return MadeClipRead("", 3)

        monkeypatch.setattr(editor, "read_made_clip", slow)
        first = asyncio.create_task(S.load_entry.fn(state, _CLIP))
        await asyncio.sleep(0.05)
        await S.load_entry.fn(state, _OTHER)
        await first

    asyncio.run(both())
    assert len(asked) == 2 and (state.entry_piece, state.entry_note) == (_OTHER, "")


def _said(component: Any) -> str:
    """The compiled words, accents included."""
    return re.sub(r"\\u([0-9a-f]{4})", lambda m: chr(int(m[1], 16)), str(component))


def test_the_screen_carries_the_approved_words() -> None:
    page = _said(view.editor_page())
    entry = _said(view.edit_video_entry(True))
    # he may leave once the save was accepted, not while it is on its way
    assert editor.WAIT_NOTE not in page
    assert editor.WAIT_NOTE in _said(view.saved_wait(rx.fragment()))

    for text in (editor.EDIT_VIDEO, editor.LEAVE_UNSAVED):
        assert text in page
    assert editor.BACK_TO_PIECE in page and editor.OPEN_NEW_VERSION in page
    assert editor.EDIT_NOTE in entry and editor.OLD_VERSION in entry


# -- leaving through a link, and how a save ended ------------------------------------------


def test_a_link_of_the_app_asks_before_losing_changes(world: _World) -> None:
    state = _open(world)
    assert "/planner" in str(S.ask_leave_to.fn(state, "/planner"))  # nothing to lose
    S.select.fn(state, "block-1")
    S.bar_action.fn(state, clip_editor_vm.REMOVE)

    assert S.ask_leave_to.fn(state, "/drafts/otra?x=1") is None
    assert state.leave_open and state.changed
    S.stay.fn(state)
    assert not state.leave_open and state.changed

    S.ask_leave_to.fn(state, "/drafts/otra?x=1")
    (event,) = S.discard.fn(state)
    assert "/drafts/otra?x=1" in str(event) and not state.changed and state.piece_id == ""


def test_cancel_after_staying_does_not_follow_the_old_link(world: _World) -> None:
    state = _open(world)
    S.select.fn(state, "block-1")
    S.bar_action.fn(state, clip_editor_vm.REMOVE)
    S.ask_leave_to.fn(state, "/planner")
    S.set_leave_open.fn(state, False)  # Esc
    S.request_close.fn(state)
    assert "/planner" not in str(S.discard.fn(state))


@pytest.mark.parametrize(
    "path", ["//otro.com", "https://otro.com", "/\\otro.com", "", None, "/a b"]
)
def test_only_an_address_of_the_app_is_followed(world: _World, path: Any) -> None:
    state = _open(world)
    assert S.ask_leave_to.fn(state, path) is None and not state.leave_open


def test_a_shorter_video_takes_the_line_to_the_block_in_focus(world: _World) -> None:
    state = _open(world)
    total = vm.total_seconds(state._made())
    state._playhead = total - 0.5
    S.select.fn(state, "block-5")
    events = str(S.bar_action.fn(state, clip_editor_vm.REMOVE))
    start, _end = vm.block_spans(state._made())["block-4"]
    assert "block-4" in events and state._playhead == start

    assert "block-5" in str(S.undo.fn(state))
    assert state._playhead == vm.block_spans(state._made())["block-5"][0]


def test_how_a_save_ended_is_not_a_notice_over_its_own_page(world: _World) -> None:
    from .creative_state import _generation_done_events

    quiet = _generation_done_events("ready", source="draft", edited=_CLIP)
    loud = _generation_done_events("ready", source="draft")
    assert "say_landed" in str(quiet[0]) and "toast" in str(loud[0])
    assert len(quiet) == len(loud)  # the browser's own notice and the menu's ring stay

    state = S()
    S.say_landed.fn(state, _CLIP, "Lista")
    assert (state.landed_piece, state.landed) == (_CLIP, "Lista")


# -- what the detail says where «Editar video» can be used ---------------------------------


def test_the_detail_names_editar_video_where_it_can_be_used() -> None:
    from . import clip_made_edit_view, clip_parts_wait_vm, contact_sheet_vm, creative_pages

    assert contact_sheet_vm.FIX_EDIT == ("Si algo se ve mal, toca «Editar video» antes de aprobar.")
    assert clip_parts_wait_vm.ADD_FULL_EDIT_TEXT == (
        "Tu video ya dura 60 s, el máximo. Acorta una parte en «Editar video» para agregar otra."
    )
    here = str(view.edited_here())
    assert "entry_piece" in here and "viewing_previous_version" in here

    def drawn(words: str) -> str:
        return json.dumps(words)[1:-1]

    assert drawn(contact_sheet_vm.FIX_EDIT) in str(creative_pages._contact_sheet())
    words = str(clip_made_edit_view._full_words(rx.Var.create("x")))
    assert drawn(clip_parts_wait_vm.ADD_FULL_EDIT_TEXT) in words
    assert "entry_piece" in str(clip_made_edit_view.made_trim_section())


def test_undo_says_what_came_back_as_the_remove_named_it(world: _World) -> None:
    state = _open(world)
    said = {}
    for gone in (*(f"block-{n}" for n in range(1, 6)), "text-1"):
        S.select.fn(state, gone)
        S.bar_action.fn(state, clip_editor_vm.REMOVE)
        removed = state.notice.partition(". ")[0].rstrip(".")
        S.undo.fn(state)
        said[gone] = state.notice
        if gone != "text-1":
            assert state.notice == removed.replace("Quitaste", "Devolvimos") + "."
    assert said["text-1"].startswith("Devolvimos «") and said["text-1"].endswith("».")
    smoke = EffectUse(effect_id="humo_capa", version=1, start_s=0, end_s=1)
    clip = vm.add_effect(state._made(), smoke).clip
    assert rows_vm.returned_line(clip, state._items(), clip.effects[-1].id) == "Devolvimos Humo."
    assert any("la foto" in line for line in said.values())
    assert any("el video" in line for line in said.values())


def test_a_texts_panel_says_where_its_times_are_changed_here(world: _World) -> None:
    state = _open(world)
    S.select.fn(state, "text-1")
    line = state.text_row["time_line"]
    assert line.startswith("Se ve de ")
    assert line.endswith(". Para cambiarlo, arrastra las puntas de su bloque.")
    assert clip_texts_vm.time_line(0, 1).endswith("de su bloque, abajo.")  # «Crear» as it was


def test_the_words_deleted_before_taking_a_text_out_come_back(world: _World) -> None:
    state = _open(world)
    words = state._made().texts[0].words
    S.select.fn(state, "text-1")
    for left in range(len(words) - 1, -1, -1):  # letter by letter
        S.type_text.fn(state, "text-1", words[:left])
    S.typed.fn(state, "text-1", "")
    S.bar_action.fn(state, clip_editor_vm.REMOVE)
    S.undo.fn(state)

    (back, *_) = state._made().texts
    assert (back.id, back.words, back.blank) == ("text-1", words, False)
    assert words in str(state.text_rows[0]) and words in state.notice
    assert not state.changed  # as it was saved


def test_a_text_just_written_and_deleted_does_not_come_back_as_another(world: _World) -> None:
    state = _open(world)
    S.select.fn(state, "text-2")
    S.type_text.fn(state, "text-2", "Ven mañana")
    S.typed.fn(state, "text-2", "")
    S.type_text.fn(state, "text-2", "Ven")  # what he leaves is what counts
    S.typed.fn(state, "text-2", "")
    S.type_text.fn(state, "text-2", "")
    S.bar_action.fn(state, clip_editor_vm.REMOVE)
    S.undo.fn(state)
    assert next(t for t in state._made().texts if t.id == "text-2").words == "Ven"


def test_a_text_left_empty_takes_no_place(world: _World) -> None:
    state = _open(world)
    clip = vm.remove_text(state._made(), "text-2").clip
    look = clip.texts[0].value
    for _ in range(2):
        clip = vm.add_text(clip, look, blank=True).clip
    state._clip = clip
    state._draw()
    assert not state.texts_full
    S.add.fn(state, clip_editor_vm.FLOW_TEXT)
    assert [t.blank for t in state._made().texts] == [False, False, True]


def test_a_reload_forgets_the_undo_and_keeps_the_changes(world: _World) -> None:
    state = _open(world)
    S.select.fn(state, "block-1")
    S.bar_action.fn(state, clip_editor_vm.REMOVE)
    assert state.can_undo
    _sync(state)
    assert not state.can_undo and state._undo is None and state.notice == ""
    assert state.changed and "block-1" not in _order(state)


def test_an_open_text_edit_is_not_lost_by_editing_the_video(world: _World) -> None:
    world.creative.edit_mode = True
    world.creative.draft = SimpleNamespace(draft_id=_CLIP)
    state = S()
    assert asyncio.run(S.open_editor.fn(state, _CLIP)) is None

    (event,) = _sync(state)
    assert f"/drafts/{_CLIP}" in str(event) and "editar" not in str(event)
    assert world.creative._edit_kept and world.reads == [] and state.piece_id == ""

    world.creative.draft = SimpleNamespace(draft_id=_OTHER)  # another piece's: not in the way
    assert len(_sync(state)) == 1 and state.piece_id == _CLIP


def test_the_button_waits_for_the_open_text_edit() -> None:
    from .clip_made_edit_state import TEXT_EDIT_OPEN

    entry = _said(view.edit_video_entry(True))
    assert TEXT_EDIT_OPEN in entry and "edit_mode" in entry


def test_the_buttons_place_is_kept_only_while_it_is_read(world: _World) -> None:
    state = S()
    world.read = MadeClipRead("not_made", 3)  # not offered: the place goes
    asyncio.run(S.load_entry.fn(state, _CLIP))
    assert state.entry_on and (state.entry_read, state.entry_piece) == (_CLIP, "")


def test_trimming_apart_is_offered_only_without_editar_video() -> None:
    """`~edited_here()`, not `edited_here()`: read from the condition of its button."""
    from . import clip_made_edit_view as made_view

    shown = str(made_view.trim_offered())
    assert f"!({view.edited_here()!s})" in shown.replace(" ", "") or (
        str(~view.edited_here()) in shown
    )
    assert str(made_view.trim_offered()) in str(made_view.made_trim_section())


def test_the_button_stays_while_its_piece_is_read_again(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = S()
    asyncio.run(S.load_entry.fn(state, _CLIP))
    shown: list[str] = []

    def again(_tenant: UUID, _clip: UUID) -> MadeClipRead:
        shown.append(state.entry_piece)
        return MadeClipRead("not_made", 4)

    monkeypatch.setattr(editor, "read_made_clip", again)
    asyncio.run(S.load_entry.fn(state, _CLIP))
    assert shown == [_CLIP] and state.entry_piece == ""  # no longer offered


@pytest.mark.parametrize("seconds", [0, 6])
def test_a_save_that_gave_seconds_back_says_so_once(
    world: _World, monkeypatch: pytest.MonkeyPatch, seconds: int
) -> None:
    state = _changed(world)
    done = editor.SaveOutcome(seconds_back=seconds)
    monkeypatch.setattr(editor, "save_made_clip", lambda *_a: done)
    said = [event for event in _save(state) if "Te devolvimos" in event]
    assert len(said) == (1 if seconds else 0)
    assert all("8000" in event for event in said)


# -- the logo and the preview (m-25454613, m-25454614) -----------------------------------------


def _logo(state: ClipMadeEditorState) -> dict[str, Any]:
    return dict(state._made().logo)


def _position(state: ClipMadeEditorState, at: int = 0) -> Any:
    return vm.save_args(state._made())["text_layers"][at].position


def test_the_logo_is_put_changed_sized_removed_and_given_back(world: _World) -> None:
    state = _open(world)
    assert not state.logo_on and [row["key"] for row in state.logo_choices] == [_LOGO, _LOGO_2]

    assert state.add(clip_editor_vm.FLOW_LOGO)
    assert state.selected == "logo" and state.chosen["panel"] == clip_logo_vm.TITLE
    assert state.chosen_label == clip_logo_vm.TITLE and state.help_lines == []

    S.choose_logo.fn(state, "t/another/tenant.png")
    assert not state.logo_on and not state.changed
    S.choose_logo.fn(state, _LOGO)
    assert state.notice == clip_logo_vm.ADDED_LINE and state.changed
    assert state.seq_logo["view"] == f"/m/{_LOGO}" and state.preview_picked == "logo"

    S.resize_logo.fn(state, [40])
    S.move_on_preview.fn(state, "logo", "move", 0.7, 0.8)
    S.choose_logo.fn(state, _LOGO_2)
    assert state.notice == clip_logo_vm.CHANGED_LINE
    before = _logo(state)
    assert before == {"key": _LOGO_2, "x": 0.7, "y": 0.8, "width": 0.4}

    assert S.remove_logo.fn(state) is not None
    assert state.selected == "" and not state.logo_on and state.can_undo
    assert state.notice == clip_logo_vm.REMOVED_LINE

    S.undo.fn(state)
    assert _logo(state) == before and state.notice == clip_logo_vm.RETURNED_LINE


def test_done_and_escape_leave_the_logo(world: _World) -> None:
    state = _open(world)

    state.add(clip_editor_vm.FLOW_LOGO)
    assert 'focusAfter("")' in _script(S.done.fn(state)) and state.selected == ""
    state.add(clip_editor_vm.FLOW_LOGO)
    assert S.block_key.fn(state, "logo", "", "Escape") is not None and state.selected == ""


def test_done_with_the_logo_on_the_video_shows_it_on_the_preview(world: _World) -> None:
    state = _open(world)
    state.add(clip_editor_vm.FLOW_LOGO)
    S.choose_logo.fn(state, _LOGO)

    script = _script(S.done.fn(state))

    assert state.selected == ""
    assert "scrollIntoView" in script and "prefers-reduced-motion" in script
    assert 'data-vt-handle="logo"' in script and "focusAfter" not in script


def test_the_logo_panel_pins_done_and_can_read_the_logos_again() -> None:
    panel = str(view._logo_panel())

    assert "q-text-panel__done" in panel and "retry_logos" in panel
    assert clip_logo_vm.RETRY in panel


def test_reading_the_logos_again_offers_them_without_touching_the_video(world: _World) -> None:
    world.brand = None
    state = _changed(world)
    kept = state._made()
    assert state.logo_unread and state.logo_choices == []

    asyncio.run(_all_none(S.retry_logos.fn(state)))
    assert state.logo_unread  # still not readable

    world.brand = [_brand_row(_LOGO)]
    asyncio.run(_all_none(S.retry_logos.fn(state)))
    asyncio.run(_all_none(S.retry_logos.fn(state)))

    assert not state.logo_unread and state._made() == kept
    assert [row["key"] for row in state.logo_choices] == [_LOGO]
    assert state.logo_choices[0]["view"]


def _retry(state: ClipMadeEditorState) -> str:
    """What «Reintentar» answers with, its words included."""
    event = asyncio.run(S.retry_logos.fn(state))
    return f"{event} {getattr(event, 'args', '')}"


def test_reading_the_logos_again_says_when_it_still_cannot(world: _World) -> None:
    world.brand = None
    state = _open(world)

    assert clip_logo_vm.STILL_UNREAD in _retry(state)


def test_a_brand_with_only_svg_logos_hears_so_after_reading_again(world: _World) -> None:
    world.brand = None
    state = _open(world)
    world.brand = []

    assert "check_logo" in _retry(state)
    world.brand = [_brand_row(_LOGO)]
    assert "check_logo" not in _retry(state)


@pytest.mark.parametrize("readable", [True, False])
def test_logos_read_for_a_screen_already_gone_are_dropped(
    world: _World, monkeypatch: pytest.MonkeyPatch, readable: bool
) -> None:
    world.brand = None
    state = _open(world)

    def gone(_tenant: UUID, _brand: UUID) -> list[dict[str, str]]:
        state._reset()
        if not readable:
            raise OSError("down")
        return [_brand_row(_LOGO)]

    monkeypatch.setattr(logo_side, "brand_media", gone)

    assert _retry(state) == "None "
    assert state.logo_choices == [] and state._brand_logos == []


def test_what_is_dragged_on_the_preview_is_chosen_and_moved(world: _World) -> None:
    state = _open(world)

    S.move_on_preview.fn(state, "text-1", "choose", 0, 0)
    assert state.selected == "text-1" and not state.changed
    S.move_on_preview.fn(state, "text-1", "move", 0.25, 0.75)
    at = _position(state)
    assert (at.x, at.y) == (0.25, 0.75) and state.changed
    S.set_text_place.fn(state, "text-1", "top")
    assert _position(state) is None

    S.move_on_preview.fn(state, "text-2", "release", 0, 0)
    assert state.selected == "text-1"  # not the chosen one
    S.move_on_preview.fn(state, "text-1", "release", 0, 0)
    assert state.selected == ""


def test_a_band_only_goes_up_and_down(world: _World) -> None:
    state = _open(world)
    S.select.fn(state, "text-1")
    S.set_text_layout.fn(state, "text-1", "band")

    S.move_on_preview.fn(state, "text-1", "move", 0.9, 0.3)

    at = _position(state)
    assert (at.x, at.y) == (0.5, 0.3)


def test_the_preview_ignores_what_is_not_there_and_while_busy(world: _World) -> None:
    state = _open(world)
    for block in ("text-99", "logo", "block-1", ""):
        S.move_on_preview.fn(state, block, "move", 0.5, 0.5)
    assert state.selected == "" and not state.changed

    state.saving = True
    S.move_on_preview.fn(state, "text-1", "move", 0.2, 0.2)
    S.choose_logo.fn(state, _LOGO)
    assert state.selected == "" and not state.changed and not state.logo_on


def test_a_logo_the_brand_lost_is_said_only_when_the_brand_was_read(world: _World) -> None:
    media = world.clip.brief.media.model_copy(
        update={"brand_logo_key": _LOGO, "clip_logo": ClipLogo(x=0.3, y=0.4, width=0.25)}
    )
    brief = world.clip.brief.model_copy(update={"media": media})
    world.clip = dataclasses.replace(world.clip, brief=brief, logo=clip_logo_vm.of_brief(media))
    world.read = MadeClipRead("", 3, world.clip)

    world.brand = []
    assert _open(world).logo_missing

    world.brand = None
    state = _open(world)
    assert state.ready and state.logo_unread and not state.logo_missing
    assert state.seq_logo["view"] == f"/m/{_LOGO}" and not state.changed


def test_the_logo_address_is_asked_again_only_every_so_often(world: _World) -> None:
    state = _open(world)
    S.choose_logo.fn(state, _LOGO)

    asyncio.run(_all_none(S.renew_logo.fn(state)))
    asyncio.run(_all_none(S.renew_logo.fn(state)))
    assert world.renewed == [_LOGO]

    state._logo_asked = {_LOGO: time.time() - logo_side.RENEW_EVERY_S - 1}
    asyncio.run(_all_none(S.renew_logo.fn(state)))
    assert world.renewed == [_LOGO, _LOGO]


def test_the_panel_knows_the_way_back_the_parts_with_a_logo_and_the_svg_case(
    world: _World,
) -> None:
    world.brand = []
    state = _open(world)
    assert state.logo_upload_url == (
        f"/brand/kit?seccion=brandboard&volver=/drafts/{_CLIP}%3Feditar%3Dvideo"
    )
    assert state.logo_painted_line == "" and not state.logo_svg_only
    asyncio.run(_all_none(S.check_logo.fn(state)))
    assert state.logo_svg_only

    blocks = tuple(
        dataclasses.replace(b, logo_painted=b.kind == "ai_part") for b in world.clip.blocks
    )
    world.read = MadeClipRead("", 3, dataclasses.replace(world.clip, blocks=blocks))
    state = _open(world)
    assert state.logo_painted_line == ""  # no logo to put and none on the video
    world.brand = [_brand_row(_LOGO)]
    state = _open(world)
    assert state.logo_painted_line == clip_logo_vm.PAINTED
    S.choose_logo.fn(state, _LOGO)
    assert state.logo_painted_line == clip_logo_vm.PAINTED_ON
    S.select.fn(state, next(b.id for b in blocks if b.logo_painted))
    S.bar_action.fn(state, clip_editor_vm.REMOVE)
    assert state.logo_painted_line == ""  # the part is no longer in the video


# -- left without being asked («Subir logo»), and the brand's addresses ------------------------


def _to(world: _World, piece: str, *, editing: bool = True) -> list[Any]:
    world.path, world.query = f"/drafts/{piece}", {"editar": "video"} if editing else {}
    return _sync(world.state)


def _gone_and_back(world: _World, *, editing: bool = True) -> ClipMadeEditorState:
    state = world.state = _changed(world)
    _to(world, _OTHER, editing=editing)
    assert len(_to(world, _CLIP)) == 1
    asyncio.run(_all(S.read.fn(state)))
    return state


@pytest.mark.parametrize("editing", [True, False], ids=["its editor", "its detail"])
def test_changes_left_for_another_publication_come_back(world: _World, editing: bool) -> None:
    state = _gone_and_back(world, editing=editing)

    assert state.changed and _order(state)[0] == "block-2"  # as he left them
    assert state.notice == editor.UNSAVED_BACK
    assert state.error == "" and not state.moved and not state.can_undo


def test_changes_left_behind_never_go_over_a_newer_version(world: _World) -> None:
    state = world.state = _changed(world)
    _to(world, _OTHER)
    media = world.clip.brief.media.model_copy(update={"text_layers": ()})
    brief = world.clip.brief.model_copy(update={"media": media})
    world.read = MadeClipRead("", 4, dataclasses.replace(world.clip, brief=brief))
    _to(world, _CLIP)
    asyncio.run(_all(S.read.fn(state)))

    assert state.moved and state.error == editor.SAVE_MOVED_TEXT
    assert state.notice != editor.UNSAVED_BACK


def test_leaving_without_saving_brings_nothing_back(world: _World) -> None:
    state = world.state = _changed(world)
    S.discard.fn(state)
    _to(world, _OTHER)
    _to(world, _CLIP)
    asyncio.run(_all(S.read.fn(state)))

    assert not state.changed and _order(state)[0] == "block-1" and state.notice == ""


def test_logos_that_cannot_be_read_again_are_not_said_to_be_none(world: _World) -> None:
    world.brand = []
    state = _changed(world)
    world.brand = None

    asyncio.run(_all_none(S.renew_paths.fn(state)))

    assert state.logo_unread


def test_a_logo_uploaded_meanwhile_is_offered_on_the_way_back(world: _World) -> None:
    world.brand = []
    state = _changed(world)
    assert state.logo_choices == []

    world.brand = [_brand_row(_LOGO)]
    (event,) = _sync(state)
    assert event is S.renew_paths
    asyncio.run(_all_none(S.renew_paths.fn(state)))

    assert [row["key"] for row in state.logo_choices] == [_LOGO]


@pytest.mark.parametrize("again", [False, True], ids=["read", "renew_paths"])
def test_an_empty_file_address_leaves_the_brands_logo_one(
    world: _World, monkeypatch: pytest.MonkeyPatch, again: bool
) -> None:
    def paths(_tenant: UUID, files: Any, renew: Any = ()) -> dict[str, str]:
        return {key: "" if key == _LOGO else f"/m/{key}" for key, _kind in files}

    monkeypatch.setattr(editor, "file_paths", paths)
    media = world.clip.brief.media.model_copy(
        update={"brand_logo_key": _LOGO, "clip_logo": ClipLogo(x=0.3, y=0.4, width=0.25)}
    )
    brief = world.clip.brief.model_copy(update={"media": media})
    clip = dataclasses.replace(world.clip, brief=brief, logo=clip_logo_vm.of_brief(media))
    world.read = MadeClipRead("", 3, clip)

    state = _open(world)
    if again:
        state._paths = {**state._paths, _LOGO: ""}
        asyncio.run(_all_none(S.renew_paths.fn(state)))

    assert state.seq_logo["view"] == f"/m/{_LOGO}"
