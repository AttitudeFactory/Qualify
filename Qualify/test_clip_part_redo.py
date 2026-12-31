"""m-25026640 (ED-08b, delivery 2): «Rehacer esta parte» on a made Clip — the state on its
detail, the provider over faked reads and `ClipAiPartActions`, the photos the owner uploads,
and the late answers that must never land on another piece. Offline: no vendor, no database,
no storage."""

from __future__ import annotations

import asyncio
import dataclasses
import io
import json
import shutil
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
import reflex as rx
from qualify_api.creative import clip_ai_part_actions as server
from qualify_api.creative.clip_ai_parts import AiPartVideo, ClipAiPartsRefused
from qualify_api.creative.creations import NotEnoughCreations
from qualify_api.creative.local_cap import LocalDailyCapReached
from qualify_api.creative.queue_visibility import QueueStatus
from qualify_api.creative.service import KEPT_PREVIOUS_PREFIX
from qualify_api.creative.video_pipeline import ai_parts as contract_ai
from qualify_creative.schemas import PartRef, SourceSegment
from reflex_base.event import EventSpec
from reflex_base.utils import format

from . import clip_editor_vm, creative_provider, creative_state
from . import clip_made_edit_state as made
from . import clip_made_edit_view as view
from . import clip_part_panel_state as panel
from . import clip_parts_wait_state as waiting
from . import clip_parts_wait_view as wait_view
from . import clip_parts_wait_vm as vm
from .clip_made_edit_state import ClipMadeEditState
from .clip_parts_wait_state import ClipPartsWaitState
from .clip_parts_wait_view import change_fields
from .creative_provider import (
    ClipMadePart,
    ClipMadeParts,
    ClipPartFields,
    ClipPartsWait,
    ClipWaitPart,
)
from .creative_state import CreativeState
from .part_review_vm import DESCRIPTION_REQUIRED, PHOTO_REQUIRED
from .pending_state import PendingState
from .test_draft_detail_parts import PARENT, _creative, _drain, _parent

_TENANT, _USER = UUID(int=101), UUID(int=103)
_CLIP, _OTHER = UUID(int=7), UUID(int=9)
_A, _B = (str(UUID(int=n)) for n in (21, 22))
_PHOTO = f"t/{_TENANT}/uploads/a.jpg"
_PLACE = f"t/{_TENANT}/uploads/place.jpg"
_NEW = f"t/{_TENANT}/uploads/new.jpg"

_MODES = (
    {"mode": "edit", "label": "E", "help": "h", "reason": "No.", "chosen": ""},
    {"mode": "reference", "label": "N", "help": "h", "reason": "", "chosen": "1"},
    {"mode": "extend", "label": "S", "help": "h", "reason": "", "chosen": ""},
)


def _part(part_id: str = _A, n: int = 1, **over: Any) -> ClipMadePart:
    return dataclasses.replace(ClipMadePart(part_id, n, ("redo", "change_mode")), **over)


def _made(*parts: ClipMadePart, previews: tuple[int, int, str] | None = (10, 30, "")):
    return ClipMadeParts(parts or (_part(), _part(_B, 2)), previews)


class _World:
    def __init__(self) -> None:
        self.made: ClipMadeParts | None = _made()
        self.fields = ClipPartFields(
            description="Una mano acerca el vaso.",
            photos=((_PHOTO, "/r2media/a"),),
            chosen=(_PHOTO,),
            all_keys=(_PHOTO, _PLACE),
            modes=_MODES,
        )
        self.actions: list[tuple[str, dict[str, Any]]] = []
        self.refusal = ""
        self.on_action: Any = None
        self.on_read: Any = None
        self.text_edit = False


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> _World:
    box = _World()
    monkeypatch.setattr(clip_editor_vm, "CLIP_EDITOR_ON", True)
    monkeypatch.setenv(contract_ai.CLIP_AI_PARTS_SWITCH, "on")

    async def get_state(self: Any, cls: type) -> Any:
        if cls is CreativeState:
            return SimpleNamespace(edit_mode=box.text_edit)
        return SimpleNamespace(session_tenant_id=str(_TENANT))

    def read(_tenant: UUID, clip_id: UUID) -> ClipMadeParts | None:
        if box.on_read is not None:
            box.on_read()
        return box.made if clip_id == _CLIP else None

    def act(*args: Any, **kwargs: Any) -> str:
        box.actions.append((args[4], kwargs))
        if box.on_action is not None:
            box.on_action()
        return box.refusal

    monkeypatch.setattr(ClipMadeEditState, "get_state", get_state)
    monkeypatch.setattr(made, "clip_add_part_read", lambda *_a: None)
    monkeypatch.setattr(made, "clip_ai_parts_read", lambda *_a: ())
    monkeypatch.setattr(made, "clip_made_parts_read", read)
    monkeypatch.setattr(made, "clip_part_action", act)
    monkeypatch.setattr(made, "clip_part_fields", lambda *_a: box.fields)
    monkeypatch.setattr(made, "acting_user_id", lambda _tenant: _USER)
    return box


def _spec(event: Any) -> Any:
    """`load_draft(piece)` as its handler; every other event as it is."""
    return event.handler if "CreativeState.load_draft" in str(event) else event


def _events(handler: Any, state: Any, *args: Any) -> list[str]:
    async def run() -> list[Any]:
        return [event async for event in handler.fn(state, *args)]

    return [str(getattr(getattr(_spec(e), "fn", e), "__qualname__", e)) for e in asyncio.run(run())]


def _loaded(clip: UUID = _CLIP) -> ClipMadeEditState:
    state = ClipMadeEditState()
    asyncio.run(ClipMadeEditState.load_for.fn(state, str(clip)))
    return state


def _opened(part: str = _A) -> ClipMadeEditState:
    state = _loaded()
    _events(ClipMadeEditState.open_redo, state, part)
    return state


def _redo(state: ClipMadeEditState) -> list[str]:
    return _events(ClipMadeEditState.redo, state)


# -- what the list shows and what opening does ------------------------------------------------


def test_the_parts_are_listed_folded_and_opening_one_spends_nothing(world: _World) -> None:
    world.made = _made(_part(notice_text=server.FOLLOWS_OLD_VERSION_TEXT), previews=(3, 30, ""))
    state = _loaded()
    (row,) = state.redo_rows
    assert row["name"] == "Parte con IA 1"
    assert row["aria"] == "Rehacer esta parte: parte con IA 1"
    assert row["notice"] == server.FOLLOWS_OLD_VERSION_TEXT
    assert state.panel_part == ""
    _events(ClipMadeEditState.open_redo, state, _A)
    assert state.panel_part == _A and state.panel_kind == vm.CHANGE
    assert state.description == "Una mano acerca el vaso." and state.selected == [_PHOTO]
    assert state.cost_line == ("Usa 1 vista previa (te quedan 3) y 1 de tus 10 cambios de hoy.")
    assert state.submit_reason == "" and world.actions == []


def test_a_made_clip_without_parts_shows_nothing_new(world: _World) -> None:
    world.made = None  # the switch off, no AI part, or another state
    state = _loaded()
    assert state.redo_rows == [] and state.panel_part == ""


def test_with_the_switch_off_the_provider_reads_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(contract_ai.CLIP_AI_PARTS_SWITCH, raising=False)
    monkeypatch.setattr(
        creative_provider, "clip_ai_part_reader", lambda *_a: pytest.fail("read with it off")
    )
    assert creative_provider.clip_made_parts_read(_TENANT, _CLIP) is None


@pytest.mark.parametrize(
    ("actions", "modes", "kind", "can_mode"),
    [
        (("redo", "change_mode"), _MODES, vm.CHANGE, True),
        (("redo", "change_mode"), _MODES[:2], vm.CHANGE, False),  # no other way to offer
        (("change_mode",), _MODES[:2], vm.CHANGE_MODE, True),  # nothing else remakes it
    ],
)
def test_how_we_make_it_only_with_another_way(
    world: _World, actions: tuple[str, ...], modes: Any, kind: str, can_mode: bool
) -> None:
    world.made = _made(_part(actions=actions))
    world.fields = dataclasses.replace(world.fields, modes=modes)
    state = _opened()
    assert state.panel_kind == kind and state.panel_can_mode is can_mode


def test_a_saved_trim_is_said_before_the_tap(world: _World) -> None:
    world.made = _made(_part(trimmed=True), _part(_B, 2))
    assert _opened().panel_trim_note == vm.REDO_TRIM_NOTE
    assert _opened(_B).panel_trim_note == ""


# -- one tap, one action, one charge ----------------------------------------------------------


def test_an_untouched_panel_is_another_attempt_as_it_is(world: _World) -> None:
    state = _opened()
    events = _redo(state)
    assert world.actions == [("redo", {"description": None, "photo_keys": None})]
    assert state.panel_part == "" and state.redo_rows == [] and not state.saving
    assert any("load_draft" in e for e in events)
    assert any(PendingState.refresh_now.fn.__qualname__ in e for e in events)


def test_new_words_and_photos_are_one_redo(world: _World) -> None:
    state = _opened()
    ClipMadeEditState.set_description.fn(state, "Otra escena")
    _redo(state)
    assert world.actions == [("redo", {"description": "Otra escena", "photo_keys": None})]


def test_another_way_is_one_change_of_mode_and_never_also_a_redo(world: _World) -> None:
    state = _opened()
    ClipMadeEditState.set_description.fn(state, "Se queda sin usar")
    ClipMadeEditState.show_kind.fn(state, vm.CHANGE_MODE)
    assert state.submit_reason == vm.MODE_NEEDS_CHOICE
    ClipMadeEditState.choose_mode.fn(state, "extend")
    _redo(state)
    assert world.actions == [("change_mode", {"mode": "extend"})]


def test_a_second_tap_while_one_runs_does_nothing(world: _World) -> None:
    state = _opened()
    again: list[list[str]] = []
    world.on_action = lambda: again.append(_redo(state))
    _redo(state)
    assert len(world.actions) == 1 and again == [[]]


def test_a_second_tap_after_coming_back_to_the_piece_does_nothing(world: _World) -> None:
    state = _opened()

    def back() -> None:
        world.on_action = None
        asyncio.run(ClipMadeEditState.load_for.fn(state, str(_CLIP)))
        assert state.saving  # still on its way
        _events(ClipMadeEditState.open_redo, state, _A)
        assert state.panel_part == ""

    world.on_action = back
    _redo(state)
    assert len(world.actions) == 1 and not state.saving


def test_nothing_is_spent_with_no_previews_left(world: _World) -> None:
    world.made = _made(_part(), previews=(0, 30, "1 de enero"))
    state = _opened()
    assert state.submit_reason == state.cost_line and "1 de enero" in state.submit_reason
    assert _redo(state) == [] and world.actions == []


@pytest.mark.parametrize("open_elsewhere", ["text", "trim"])
def test_never_while_the_text_or_the_trim_is_open(world: _World, open_elsewhere: str) -> None:
    state = _opened()
    if open_elsewhere == "text":
        world.text_edit = True
    else:
        state.editing = True
    assert _redo(state) == [] and world.actions == []


def test_the_trim_does_not_open_over_an_open_panel(world: _World) -> None:
    state = _opened()
    state.parts = [{"id": _A, "n": 1, "made": 6.0, "start": 0.0, "end": 5.0}]
    assert ClipMadeEditState.open_edit.fn(state) is None and not state.editing
    ClipMadeEditState.close_redo.fn(state)
    assert ClipMadeEditState.open_edit.fn(state) is not None and state.editing
    _events(ClipMadeEditState.open_redo, state, _A)
    assert state.panel_part == ""  # nor a panel over the trim


def test_a_part_without_the_action_is_never_sent(world: _World) -> None:
    world.made = _made(_part(actions=("change_mode",)))
    state = _opened()
    state.panel_kind = vm.CHANGE  # a stale screen
    assert _redo(state) == [] and world.actions == []


def test_a_refusal_is_focused_on_its_part_and_the_panel_stays(world: _World) -> None:
    world.refusal = server.CLIP_MOVED_TEXT
    state = _opened()
    events = _redo(state)
    assert state.redo_errors == {_A: server.CLIP_MOVED_TEXT} and state.panel_part == _A
    assert not state.saving and any("q-made-redo-error-" in e for e in events)
    assert not any("toast" in e.lower() for e in events)


def test_a_refusal_of_a_video_that_moved_is_a_notice_and_the_detail_is_read(
    world: _World,
) -> None:
    world.refusal = server.CLIP_BUSY_TEXT
    state = _opened()

    def moved() -> None:
        world.made = None

    world.on_action = moved
    events = _redo(state)
    assert state.redo_errors == {} and state.panel_part == ""
    assert any("load_draft" in e for e in events)


# -- late answers ------------------------------------------------------------------------------


def test_a_late_action_never_writes_on_another_piece(world: _World) -> None:
    world.refusal = "No."
    state = _opened()
    world.on_action = lambda: asyncio.run(ClipMadeEditState.load_for.fn(state, str(_OTHER)))
    events = _redo(state)
    assert state.draft_id == str(_OTHER) and state.redo_errors == {} and state.redo_rows == []
    assert events == [] and not state.saving


def test_a_late_panel_never_opens_on_another_piece(world: _World) -> None:
    state = _loaded()

    def move() -> None:
        world.on_read = None
        asyncio.run(ClipMadeEditState.load_for.fn(state, str(_OTHER)))

    world.on_read = move
    _events(ClipMadeEditState.open_redo, state, _A)
    assert state.draft_id == str(_OTHER) and state.panel_part == "" and state.description == ""


def test_a_late_read_of_the_list_never_lands_on_another_piece(world: _World) -> None:
    state = ClipMadeEditState()

    def move() -> None:
        world.on_read = None
        asyncio.run(ClipMadeEditState.load_for.fn(state, str(_OTHER)))

    world.on_read = move
    asyncio.run(ClipMadeEditState.load_for.fn(state, str(_CLIP)))
    assert state.draft_id == str(_OTHER) and state.redo_rows == []


@pytest.mark.parametrize(
    "load",
    ["_load_regen_creations", "_load_approval_videos", "_load_recreate_note", "_load_finish_note"],
)
def test_a_late_cost_of_one_piece_is_not_written_over_another(
    monkeypatch: pytest.MonkeyPatch, load: str
) -> None:
    monkeypatch.setattr(creative_state, "regeneration_creations", lambda *_a: None)
    monkeypatch.setattr(creative_state, "approval_videos", lambda *_a: (10, 30, 40, "1"))
    monkeypatch.setattr(creative_state, "recreate_note", lambda *_a: "Nota de A")

    class _State:
        finish_gallery_note = regen_creations_text = approve_videos_text = recreate_note = "B"
        regen_creations_short = approve_videos_short = False

        async def __aenter__(self) -> Any:
            return self

        async def __aexit__(self, *_a: object) -> None:
            return None

        def _moved_on(self, draft_id: UUID) -> bool:
            return draft_id != _OTHER  # the screen is on B

    state = _State()
    args = {
        "_load_regen_creations": (_TENANT, _TENANT, _CLIP),
        "_load_approval_videos": (_TENANT, _CLIP),
        "_load_recreate_note": (_TENANT, _TENANT, _CLIP, True),
        "_load_finish_note": (_TENANT, _TENANT, _CLIP),
    }[load]
    asyncio.run(getattr(CreativeState, load)(state, *args))  # type: ignore[arg-type]
    assert state.finish_gallery_note == state.regen_creations_text == "B"
    assert state.approve_videos_text == state.recreate_note == "B"


_NOTE = f"{KEPT_PREVIOUS_PREFIX} algo falló. Se mantiene la versión anterior."
_OLD_NOTE = f"{KEPT_PREVIOUS_PREFIX} de antes. Se mantiene la versión anterior."
#: m-25389576: what a screen shows of a note with a technical word
_TECHNICAL_NOTE = f"{KEPT_PREVIOUS_PREFIX} ArkAPIError: HTTP 500."
_CLEAN_NOTE = f"{KEPT_PREVIOUS_PREFIX} algo falló de nuestro lado. Se mantiene la versión anterior."
_BEFORE = datetime(2026, 12, 20, 10, 0, tzinfo=UTC)  # the previous version of the Clip


def _clip_versions(
    monkeypatch: pytest.MonkeyPatch, *rows: Any, revisions: tuple[int, ...] = (1, 2, 3)
) -> None:
    """A made Clip at revision 3, its versions an hour apart (the last one is its own)."""
    versions = [
        SimpleNamespace(revision=r, created_at=_BEFORE + timedelta(hours=r - 2)) for r in revisions
    ]
    # each part's own versions: the last one is when its note was written
    by_draft = {row.id: [SimpleNamespace(created_at=row.failed_at)] for row in rows}
    repo = SimpleNamespace(
        get_draft=lambda **_k: SimpleNamespace(revision=3),
        versions_for=lambda draft_id, **_k: by_draft.get(draft_id, versions),
    )
    monkeypatch.setenv(contract_ai.CLIP_AI_PARTS_SWITCH, "on")
    monkeypatch.setattr(creative_provider, "_plain_repository", lambda: repo)
    monkeypatch.setattr(
        creative_provider, "_plain_parts", lambda: SimpleNamespace(parts_of=lambda **_k: rows)
    )


def _moved(
    note: str | None, after_hours: float, removed: bool = False, final_hours: float | None = None
) -> Any:
    """A part whose last version is `after_hours` from the Clip's previous one; `final_hours`:
    its 1080p final ended then, which moves only its `changed_at`."""
    failed_at = _BEFORE + timedelta(hours=after_hours)
    changed_at = failed_at if final_hours is None else _BEFORE + timedelta(hours=final_hours)
    return SimpleNamespace(
        id=object(),
        failure_detail=note,
        failed_at=failed_at,
        changed_at=changed_at,
        removed=removed,
    )


@pytest.mark.parametrize(
    ("rows", "revisions", "said"),
    [
        ((_moved(_NOTE, 0.5),), (1, 2, 3), _NOTE),  # failed this time, however early
        ((_moved(_OLD_NOTE, -0.5),), (1, 2, 3), ""),  # an old note on another part
        # its 1080p final ended since, and another change came out: the note is still old
        ((_moved(_OLD_NOTE, -0.5, final_hours=0.5), _moved(None, 0.7)), (1, 2, 3), ""),
        ((_moved(_OLD_NOTE, -0.5), _moved(_NOTE, 0.5)), (1, 2, 3), _NOTE),
        ((_moved("otra cosa", 0.5), _moved(None, 0.5)), (1, 2, 3), ""),
        ((_moved(_NOTE, 0.5, removed=True),), (1, 2, 3), ""),
        ((_moved(_NOTE, 0.5),), (3,), ""),  # a first video
        ((_moved(_TECHNICAL_NOTE, 0.5),), (1, 2, 3), _CLEAN_NOTE),  # m-25389576
    ],
)
def test_a_parts_note_is_from_this_time_when_it_moved_after_the_previous_version(
    monkeypatch: pytest.MonkeyPatch, rows: tuple[Any, ...], revisions: tuple[int, ...], said: str
) -> None:
    _clip_versions(monkeypatch, *rows, revisions=revisions)
    assert creative_provider.clip_part_new_failure(_TENANT, _CLIP) == said


def test_with_the_switch_off_no_note_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(contract_ai.CLIP_AI_PARTS_SWITCH, raising=False)
    monkeypatch.setattr(
        creative_provider, "_plain_repository", lambda: pytest.fail("read with it off")
    )
    assert creative_provider.clip_part_new_failure(_TENANT, _CLIP) == ""


@pytest.mark.parametrize("fails", [True, False])
async def test_a_part_that_did_not_come_out_is_not_announced_as_a_new_version(
    monkeypatch: pytest.MonkeyPatch, fails: bool
) -> None:
    """The Clip is assembled with the previous one and lands `generated`, without a note
    of its own: the part's says it — read once, also by a poll that starts after it
    failed (a reload half way)."""
    _clip_versions(monkeypatch, _moved(_NOTE if fails else _OLD_NOTE, 0.5 if fails else -0.5))
    state = _creative(monkeypatch, PARENT)
    state._polling_draft_id = str(PARENT)
    said: list[tuple[str, str]] = []
    monkeypatch.setattr(creative_state, "_POLL_DELAYS", (0.0,))
    made = dataclasses.replace(_parent("generated"), kind="clip")
    monkeypatch.setattr(creative_state, "draft_detail", lambda *_a: made)
    monkeypatch.setattr(creative_state, "approval_videos", lambda *_a: (1, 40, 40, "1"))

    async def not_from_the_editor(_self: Any, _clip: str) -> bool:
        return False

    monkeypatch.setattr(CreativeState, "_saved_in_editor", not_from_the_editor)
    monkeypatch.setattr(
        creative_state,
        "_generation_done_events",
        lambda outcome, source="generator", says="", **_: said.append((outcome, says)) or [],
    )
    await _drain(CreativeState.poll_draft.fn(state))
    assert said == [("failed", _NOTE) if fails else ("ready", "")]


def test_each_panel_says_what_it_leaves_out_of_the_other(world: _World) -> None:
    state = _opened()
    show = ClipMadeEditState.show_kind.fn
    assert state.panel_kind == vm.CHANGE and state.left_out_note == ""  # nothing chosen
    show(state, vm.CHANGE_MODE)
    own = next(m["mode"] for m in state.modes if m["chosen"])
    ClipMadeEditState.choose_mode.fn(state, own)  # the part's own way is no choice
    show(state, vm.CHANGE)
    assert state.left_out_note == ""
    other = next(m["mode"] for m in state.modes if not m["chosen"] and not m["reason"])
    ClipMadeEditState.set_description.fn(state, "Otra escena")
    show(state, vm.CHANGE_MODE)
    ClipMadeEditState.choose_mode.fn(state, other)
    show(state, vm.CHANGE)
    # both panels have something pending: only the one of the panel on screen is said
    assert state.left_out_note == (
        "Lo que elegiste en «¿Cómo la hacemos?» no se incluye. Son dos cambios y se hacen "
        "por separado."
    )
    show(state, vm.CHANGE_MODE)
    assert state.left_out_note == vm.REDO_MODE_DROPS
    assert state.chosen_mode == other  # still marked on the way back
    ClipMadeEditState.close_redo.fn(state)
    assert state.chosen_mode == ""


def test_a_chosen_way_is_not_sent_from_description_and_photos(world: _World) -> None:
    state = _opened()
    ClipMadeEditState.show_kind.fn(state, vm.CHANGE_MODE)
    other = next(m["mode"] for m in state.modes if not m["chosen"] and not m["reason"])
    ClipMadeEditState.choose_mode.fn(state, other)
    ClipMadeEditState.show_kind.fn(state, vm.CHANGE)
    ClipMadeEditState.set_description.fn(state, "Otra escena")
    _redo(state)
    ((action, sent),) = world.actions
    assert action == "redo" and sent["description"] == "Otra escena" and "mode" not in sent


def test_a_photo_on_its_way_is_said_to_be_left_out_of_a_new_way(world: _World) -> None:
    state = _uploading()
    ClipMadeEditState.show_kind.fn(state, vm.CHANGE_MODE)
    assert state.left_out_note == vm.REDO_MODE_DROPS


def test_reading_a_piece_aborts_an_upload_a_reset_forgot(world: _World) -> None:
    state = _uploading()
    state.reset()  # another business, a logout: `uploading` is already off
    assert _aborts(_sent(ClipMadeEditState.load_for, state, str(_CLIP))) == [True]


def test_the_failed_notice_says_the_servers_words() -> None:
    events = creative_state._generation_done_events("failed", source="draft", says="Motivo")
    assert "Motivo" in str(events[0])


def test_how_we_make_it_says_what_happens_to_the_other_panels_changes(world: _World) -> None:
    state = _opened()
    assert state.mode_note == (
        "Solo cambia la forma. La descripción y las fotos quedan como estaban."
    )
    ClipMadeEditState.set_description.fn(state, "Otra escena")
    assert state.mode_note == (
        "Lo que cambiaste en «Descripción y fotos» no se incluye. Son dos cambios y se hacen "
        "por separado."
    )


@pytest.mark.parametrize(
    ("previews", "line"),
    [
        ((1, 30, ""), "Usa 1 vista previa (te queda 1) y 1 de tus 10 cambios de hoy."),
        (None, "Usa 1 vista previa y 1 de tus 10 cambios de hoy."),
    ],
)
def test_the_cost_is_one_line(previews: Any, line: str) -> None:
    assert vm.redo_cost_line(previews, cap=10) == (line, False)


def test_after_a_logout_an_earlier_remaking_never_writes_on_the_new_screen(
    world: _World, storage: list[str]
) -> None:
    """`reset()` rewinds every var: the screen and panel identities are never counters."""
    world.refusal = "No."
    state = _opened()
    _begin(state)

    def logout_and_back() -> None:
        world.on_action = None
        state.reset()
        asyncio.run(ClipMadeEditState.load_for.fn(state, str(_CLIP)))
        _events(ClipMadeEditState.open_redo, state, _A)

    state.uploading = False
    old_upload = state._upload_for
    world.on_action = logout_and_back
    events = _redo(state)
    assert events == [] and state.redo_errors == {} and state.panel_part == _A
    state._upload_for = old_upload  # the earlier panel's photo arrives now
    _arrive(state)
    assert storage == [] and state.selected == [_PHOTO]


def test_the_screen_moved_on_is_read_from_the_route() -> None:
    state = SimpleNamespace(_route_draft_id=lambda: _OTHER)
    assert CreativeState._moved_on(state, _CLIP)  # type: ignore[arg-type]
    assert not CreativeState._moved_on(state, _OTHER)  # type: ignore[arg-type]
    state = SimpleNamespace(_route_draft_id=lambda: None)  # not a piece's page
    assert not CreativeState._moved_on(state, _CLIP)  # type: ignore[arg-type]


# -- photos ------------------------------------------------------------------------------------


def _upload(name: str = "nueva.jpg") -> Any:
    return SimpleNamespace(name=name, size=10, file=io.BytesIO(b"x"))


@pytest.fixture
def storage(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    stored: list[str] = []

    async def normalize(_file: Any, name: str) -> Any:
        return SimpleNamespace(data=b"jpg", name=name)

    async def save(tenant_id: UUID, _data: bytes, name: str) -> str:
        assert tenant_id == _TENANT
        stored.append(name)
        return f"t/{tenant_id}/uploads/{len(stored)}-{name}"

    monkeypatch.setattr(panel, "normalize_photo_when_free", normalize)
    monkeypatch.setattr(panel, "save_upload_bytes", save)
    monkeypatch.setattr(panel, "clip_part_photo_url", lambda _t, key: f"/m/{key}")
    return stored


def _picked(*files: Any) -> list[dict[str, Any]]:
    """What `picked_files()` sends for these files."""
    return [{"name": f.name, "size": f.size} for f in files]


def _begin(state: Any, *files: Any) -> None:
    type(state).begin_upload.fn(state, _picked(*(files or (_upload(),))))


def _arrive(state: Any, *files: Any) -> None:
    """The request of an upload reaches its handler."""
    files = files or (_upload(),)
    asyncio.run(type(state).upload_photos.fn(state, list(files), _picked(*files)))


def _send(state: ClipMadeEditState, *files: Any) -> None:
    _begin(state, *files)
    _arrive(state, *files)


def test_a_refused_file_leaves_the_accepted_ones_going_up(
    world: _World, storage: list[str]
) -> None:
    state = _opened()
    _begin(state, _upload("buena.jpg"))
    ClipMadeEditState.reject_photos.fn(
        state, [{"file": {"name": "mala.gif"}, "errors": [{"code": "file-invalid-type"}]}]
    )
    assert state.uploading and state.submit_reason == vm.UPLOAD_WAIT
    assert _redo(state) == [] and world.actions == []
    _arrive(state, _upload("buena.jpg"))
    assert len(state.selected) == 2 and not state.uploading
    assert "mala.gif" in state.rejected_note and state.photo_error == ""
    _begin(state)  # a new choice: the old note goes
    assert state.rejected_note == ""


def test_a_choice_refused_whole_uploads_nothing(world: _World) -> None:
    state = _opened()
    ClipMadeEditState.begin_upload.fn(state, [])
    assert not state.uploading and state.photo_status == ""


def test_the_same_photo_picked_twice_is_added_once(world: _World, storage: list[str]) -> None:
    state = _opened()
    _begin(state, _upload("a.jpg"))
    _begin(state, _upload("a.jpg"))
    _arrive(state, _upload("a.jpg"))
    assert not state.uploading
    _arrive(state, _upload("a.jpg"))
    assert storage == ["a.jpg"] and len(state.selected) == 2 and not state.uploading
    assert state.photo_status == vm.PHOTO_ADDED


def test_a_choice_made_while_one_goes_up_does_not_replace_it(
    world: _World, storage: list[str]
) -> None:
    state = _opened()
    _begin(state, _upload("a.jpg"))
    _begin(state, _upload("b.jpg"))  # the browser discards it: nothing of it ever arrives
    ClipMadeEditState.begin_upload.fn(state, [])
    assert state.uploading and state.submit_reason == vm.UPLOAD_WAIT
    _arrive(state, _upload("a.jpg"))
    assert not state.uploading and storage == ["a.jpg"]


def test_after_stopping_another_choice_goes_up(world: _World, storage: list[str]) -> None:
    state = _opened()
    _begin(state, _upload("a.jpg"))
    ClipMadeEditState.stop_upload.fn(state)
    _begin(state, _upload("b.jpg"))
    _arrive(state, _upload("a.jpg"))
    assert state.uploading and storage == []
    _arrive(state, _upload("b.jpg"))
    assert not state.uploading and storage == ["b.jpg"]


def test_an_uploaded_photo_is_chosen_and_nothing_is_made(world: _World, storage: list[str]) -> None:
    state = _opened()
    _send(state, _upload())
    key = f"t/{_TENANT}/uploads/1-nueva.jpg"
    assert state.selected == [_PHOTO, key] and not state.uploading
    assert state.photos[-1]["label"] == "Foto 2 de tu producto"
    assert world.actions == []
    _redo(state)
    ((action, sent),) = world.actions
    assert action == "redo" and sent["photo_keys"] == (_PHOTO, _PLACE, key)


def test_an_uploaded_photo_taken_out_is_not_sent(world: _World, storage: list[str]) -> None:
    state = _opened()
    _send(state, _upload())
    ClipMadeEditState.toggle_photo.fn(state, state.selected[-1])
    _redo(state)
    assert world.actions == [("redo", {"description": None, "photo_keys": None})]


def test_a_photo_that_is_not_the_parts_cannot_be_chosen(world: _World) -> None:
    state = _opened()
    ClipMadeEditState.toggle_photo.fn(state, f"t/{_OTHER}/uploads/ajena.jpg")
    assert state.selected == [_PHOTO]


def test_taking_the_last_photo_out_says_why_the_button_is_off(world: _World) -> None:
    state = _opened()
    ClipMadeEditState.toggle_photo.fn(state, _PHOTO)
    assert state.submit_reason == PHOTO_REQUIRED
    assert _redo(state) == [] and world.actions == []
    ClipMadeEditState.toggle_photo.fn(state, _PHOTO)
    ClipMadeEditState.set_description.fn(state, "  ")
    assert state.submit_reason == DESCRIPTION_REQUIRED


def test_nine_photos_is_the_most_a_part_takes(world: _World, storage: list[str]) -> None:
    state = _opened()  # one product photo and one of the place
    _send(state, *[_upload(f"{n}.jpg") for n in range(10)])
    assert len(state.selected) == 8 and len(storage) == 7
    assert state.photo_error == (
        "Agregamos 7 de tus 10 fotos; no caben más. Para usar otra, quita una."
    )
    assert state.photo_status == "Foto agregada."
    _send(state, _upload())
    assert len(storage) == 7 and not state.uploading
    assert state.photo_error == ("No caben más fotos en esta parte. Quita una para agregar otra.")


def test_a_file_that_is_not_a_photo_is_refused(world: _World, storage: list[str]) -> None:
    state = _opened()
    _send(state, _upload("menu.pdf"))
    assert storage == [] and state.selected == [_PHOTO] and not state.uploading
    assert "menu.pdf" in state.photo_error and vm.NONE_ADDED not in state.photo_error


def test_one_bad_file_the_server_refuses_adds_none_and_says_so(
    world: _World, storage: list[str]
) -> None:
    state = _opened()
    _send(state, _upload("buena.jpg"), _upload("mala.gif"))
    assert storage == [] and state.selected == [_PHOTO] and not state.uploading
    assert "mala.gif" in state.photo_error
    assert state.photo_error.endswith("No agregamos ninguna. Quita esa y vuelve a elegirlas.")
    assert state.photo_status == ""


def test_while_a_photo_goes_up_the_button_waits(world: _World) -> None:
    state = _opened()
    _begin(state)
    assert state.submit_reason == vm.UPLOAD_WAIT
    assert state.photo_status == "Subiendo tu foto…"
    assert _redo(state) == [] and world.actions == []


def test_stopping_an_upload_keeps_what_was_written_and_drops_its_photo(
    world: _World, storage: list[str]
) -> None:
    state = _opened()
    ClipMadeEditState.set_description.fn(state, "Otra escena")
    _begin(state)
    ClipMadeEditState.stop_upload.fn(state)
    assert not state.uploading and state.photo_status == ""
    _arrive(state)  # arrived anyway
    assert storage == [] and state.selected == [_PHOTO]
    assert state.description == "Otra escena" and state.submit_reason == ""
    _send(state, _upload())  # and another can be picked
    assert len(state.selected) == 2


def test_a_photo_picked_for_one_panel_never_lands_on_another(
    world: _World, storage: list[str]
) -> None:
    state = _opened()
    _begin(state)
    ClipMadeEditState.close_redo.fn(state)
    _events(ClipMadeEditState.open_redo, state, _B)
    _arrive(state)
    assert state.selected == [_PHOTO] and storage == []


def test_a_new_photo_unsticks_a_part_whose_only_photo_was_refused() -> None:
    reason = vm.change_reason
    args: dict[str, Any] = {"all_keys": ["a"], "retry_offered": False, "remove_offered": True}
    assert reason("x", ["a"], ["a"], choices=["a"], **args) == vm.STUCK_REMOVE
    assert reason("x", ["a", "n"], ["a"], choices=["a", "n"], **args) == ""


def test_the_waiting_clips_panel_uploads_too(
    monkeypatch: pytest.MonkeyPatch, storage: list[str]
) -> None:
    async def get_state(_self: Any, _cls: type) -> Any:
        return SimpleNamespace(session_tenant_id=str(_TENANT))

    monkeypatch.setattr(ClipPartsWaitState, "get_state", get_state)
    state = ClipPartsWaitState()
    state.draft_id = str(_CLIP)
    state._fill_panel(_A, vm.CHANGE, ClipPartFields("x", ((_PHOTO, ""),), (_PHOTO,), (_PHOTO,), ()))
    _begin(state)
    assert state.submit_reason == vm.UPLOAD_WAIT
    _arrive(state)
    assert len(state.selected) == 2 and state.submit_reason != vm.UPLOAD_WAIT


# -- the list while a part is made again ----------------------------------------------------


def _redoing(state_a: str = "creating", redoing: bool = True) -> ClipPartsWait:
    parts = (
        ClipWaitPart(_A, 1, "reference", "ready"),
        ClipWaitPart(_B, 2, "reference", state_a),
    )
    return ClipPartsWait("drafting", False, parts, redoing=redoing)


def test_a_made_clip_with_a_part_being_made_again_lists_its_parts() -> None:
    state = ClipPartsWaitState()
    assert state._apply(_redoing()) == waiting.POLL_SECONDS
    assert state.shown and state.redoing
    assert state.status_line == "Estamos creando otra versión de la parte con IA 2."
    assert [r.word for r in state.rows] == ["Lista", "Creándose"]
    # the part is done and the video is being put together: the list stays
    state._apply(_redoing("ready", redoing=False))
    assert state.shown and not state.redoing and "armando" in state.status_line


def test_a_made_clip_assembled_for_something_else_keeps_the_usual_wait() -> None:
    state = ClipPartsWaitState()
    assert state._apply(_redoing("ready", redoing=False)) is None and not state.shown


@pytest.mark.parametrize(("state_b", "expected"), [("creating", True), ("ready", False)])
def test_the_provider_says_when_a_part_is_made_again(
    monkeypatch: pytest.MonkeyPatch, state_b: str, expected: bool
) -> None:
    parts = (server.AiPartView(UUID(_B), 1, "reference", state_b),)
    seen = server.ClipAiPartsView(_CLIP, "drafting", False, parts)
    monkeypatch.setenv(contract_ai.CLIP_AI_PARTS_SWITCH, "on")
    monkeypatch.setattr(creative_provider, "clip_ai_part_reader", lambda *_a: seen)
    clip = SimpleNamespace(brief_id=_CLIP, active_version_id=UUID(int=5), brand_id=_TENANT)
    repo = SimpleNamespace(get_draft=lambda **_k: clip, get_brief=lambda **_k: None)
    monkeypatch.setattr(creative_provider, "_plain_repository", lambda: repo)
    monkeypatch.setattr(creative_provider, "_plain_parts", lambda: None)
    monkeypatch.setattr(creative_provider, "draft_queued", lambda *_a: False)
    read = creative_provider.clip_parts_wait_read(_TENANT, _CLIP)
    assert read is not None and read.redoing is expected


# -- the provider -----------------------------------------------------------------------------


class _Actions:
    def __init__(self, raises: Exception | None = None) -> None:
        self.raises = raises
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def __getattr__(self, name: str) -> Any:
        def call(**kwargs: Any) -> None:
            self.calls.append((name, kwargs))
            if self.raises is not None:
                raise self.raises

        return call


def _act(
    monkeypatch: pytest.MonkeyPatch,
    actions: _Actions,
    action: str,
    status: str = "generated",
    **kwargs: Any,
) -> str:
    monkeypatch.setattr(creative_provider, "clip_ai_part_actions", lambda: actions)
    part = SimpleNamespace(get_draft=lambda **_k: SimpleNamespace(status=status))
    monkeypatch.setattr(creative_provider, "_plain_repository", lambda: part)
    return creative_provider.clip_part_action(_TENANT, _USER, _CLIP, UUID(_A), action, **kwargs)


def test_redo_is_one_call_with_or_without_changes(monkeypatch: pytest.MonkeyPatch) -> None:
    actions = _Actions()
    assert _act(monkeypatch, actions, "redo", description=None) == ""
    assert _act(monkeypatch, actions, "redo", description="x") == ""
    (first, plain), (second, changed) = actions.calls
    assert first == second == "redo_part"
    assert plain["changes"] is None and changed["changes"].description == "x"
    assert changed["changes"].photo_keys is None


def test_changes_to_a_part_already_being_made_are_said_not_applied(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    actions = _Actions()
    said = _act(monkeypatch, actions, "redo", status="drafting", description="x")
    assert said == vm.CHANGE_NOT_APPLIED_TEXT and actions.calls == []


def test_the_refusals_of_a_redo(monkeypatch: pytest.MonkeyPatch) -> None:
    spent = LocalDailyCapReached(used=10, cap=10)
    assert _act(monkeypatch, _Actions(spent), "redo", description=None) == (
        "Ya usaste los 10 cambios de hoy. Mañana podrás rehacer esta parte."
    )
    refused = ClipAiPartsRefused("x", server.PART_NOT_READY_TEXT)
    assert _act(monkeypatch, _Actions(refused), "redo") == server.PART_NOT_READY_TEXT
    short = NotEnoughCreations(previews=1, previews_left=0)
    assert "vistas previas" in _act(monkeypatch, _Actions(short), "redo", description=None)


# -- what the made Clip's read says -----------------------------------------------------------


def _video(**part: Any) -> AiPartVideo:
    meta = {"mode": "reference", "seconds": 5, "generation_seconds": 5} | part
    return AiPartVideo(UUID(int=1), "t/x.mp4", 5.0, {"part": meta})


def _stretch(start: float, end: float) -> SourceSegment:
    return SourceSegment(key="t/x.mp4", start_s=start, end_s=end)


def test_a_part_is_trimmed_when_it_plays_less_than_its_file() -> None:
    trimmed = creative_provider._trimmed
    assert not trimmed([_stretch(0, 5)], _video())
    assert trimmed([_stretch(1, 5)], _video(trim_start_s=1.0, trim_end_s=5.0))
    # a new version has no saved trim, and the video still plays the cut
    assert trimmed([_stretch(0, 4)], _video())
    assert trimmed([_stretch(0, 2), _stretch(3, 5)], _video())


def test_a_cut_a_short_file_forced_is_not_the_owners() -> None:
    """m-25400156."""
    trimmed = creative_provider._trimmed
    short = _video(made_seconds=4.7)
    # a Clip assembled before the fix plays past the end of its file
    assert not trimmed([_stretch(0, 5)], short)
    wish = {"trim": [None, None], "cuts": [[0.0, 4.7, 0.0, 5.0]]}
    assert not trimmed([_stretch(0, 4.7)], _video(made_seconds=5.0, cut_wish=wish))
    # the owner's own cut since: no longer the one the wish fitted
    assert trimmed([_stretch(0, 3)], _video(made_seconds=4.7, cut_wish=wish))
    by_hand = _video(made_seconds=4.7, cut_wish=wish, trim_start_s=0.0, trim_end_s=4.7)
    assert trimmed([_stretch(1, 4.7)], by_hand)
    # longer than planned is still the owner's
    assert trimmed([_stretch(0, 4)], _video(seconds=2, made_seconds=5.0))


def test_a_split_part_a_short_file_forced_is_not_the_owners_cut() -> None:
    """m-25400156: split in two by its owner, it now wins its length back."""
    trimmed = creative_provider._trimmed
    halves = [_stretch(0, 2.35), _stretch(2.35, 4.7)]
    wish = {"trim": [None, None], "cuts": [[0.0, 2.35, 0.0, 2.5], [2.35, 4.7, 2.5, 2.5]]}
    assert not trimmed(halves, _video(made_seconds=4.7, cut_wish=wish))
    assert trimmed(halves, _video(made_seconds=4.7))


def test_the_read_numbers_the_parts_and_tells_a_version_that_did_not_come_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    note = f"{KEPT_PREVIOUS_PREFIX} algo falló. Se mantiene la versión anterior."
    a, b = UUID(_A), UUID(_B)
    parts = (
        server.AiPartView(a, 1, "reference", "ready", actions=("redo", "change_mode")),
        server.AiPartView(b, 2, "reference", "ready", actions=("redo",)),
    )
    seen = server.ClipAiPartsView(_CLIP, "generated", False, parts)
    videos = {
        a: dataclasses.replace(_video(), object_key="t/a.mp4"),
        b: dataclasses.replace(_video(), object_key="t/b.mp4"),
    }
    segments = [
        SourceSegment(key="t/b.mp4", start_s=0, end_s=5),
        SourceSegment(key="t/a.mp4", start_s=0, end_s=4),
    ]
    store = SimpleNamespace(
        part_video=lambda *, tenant_id, part_id: videos[part_id],
        parts_of=lambda **_k: (
            SimpleNamespace(id=a, failure_detail=note),
            SimpleNamespace(id=b, failure_detail="otra nota"),
        ),
    )
    clip = SimpleNamespace(brief_id=_CLIP, brand_id=_TENANT)
    monkeypatch.setenv(contract_ai.CLIP_AI_PARTS_SWITCH, "on")
    monkeypatch.setattr(creative_provider, "clip_ai_part_reader", lambda *_a: seen)
    monkeypatch.setattr(
        creative_provider,
        "_plain_repository",
        lambda: SimpleNamespace(get_draft=lambda **_k: clip),
    )
    monkeypatch.setattr(creative_provider, "_plain_parts", lambda: store)
    monkeypatch.setattr(creative_provider, "_video_segments", lambda *_a: segments)
    monkeypatch.setattr(creative_provider, "_previews_left", lambda *_a: (4, 30, ""))
    read = creative_provider.clip_made_parts_read(_TENANT, _CLIP)
    assert read is not None and read.previews == (4, 30, "")
    assert [(p.part_id, p.n, p.note, p.trimmed) for p in read.parts] == [
        (_B, 1, "", False),
        (_A, 2, note, True),
    ]
    # m-25389576: the stored note is read as the owner may read it
    store.parts_of = lambda **_k: (SimpleNamespace(id=a, failure_detail=_TECHNICAL_NOTE),)
    again = creative_provider.clip_made_parts_read(_TENANT, _CLIP)
    assert again is not None and [p.note for p in again.parts if p.part_id == _A] == [_CLEAN_NOTE]
    # another state of the Clip offers nothing
    other = dataclasses.replace(seen, clip_status="approved")
    monkeypatch.setattr(creative_provider, "clip_ai_part_reader", lambda *_a: other)
    assert creative_provider.clip_made_parts_read(_TENANT, _CLIP) is None


def test_a_made_clips_modes_follow_only_the_part_right_before(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(creative_provider, "extend_available", lambda: True)
    a, b = UUID(_A), UUID(_B)
    analysis = UUID(int=50)
    briefs = {
        a: SimpleNamespace(
            media=SimpleNamespace(
                part=PartRef(index=1, mode="reference", seconds=5, description="a"),
                clip_image_keys=(),
                clip_image_roles=(),
            )
        ),
        b: SimpleNamespace(
            media=SimpleNamespace(
                part=PartRef(
                    index=2,
                    mode="reference",
                    seconds=5,
                    description="b",
                    original_mode="extend",
                    analysis_id=analysis,
                    shot_indexes=(1,),
                ),
                clip_image_keys=(),
                clip_image_roles=(),
            )
        ),
    }
    rows = (
        SimpleNamespace(id=a, slot=1, removed=False),
        SimpleNamespace(id=b, slot=2, removed=False),
    )
    segments = (
        SourceSegment(key="t/a.mp4", start_s=0, end_s=5),
        SourceSegment(key="t/b.mp4", start_s=0, end_s=5),
    )
    brief = SimpleNamespace(media=SimpleNamespace(segments=segments, ai_parts=()))
    options = creative_provider._made_mode_options(
        brief, rows, briefs, b, {"t/a.mp4": a, "t/b.mp4": b}
    )
    assert [o["mode"] for o in options] == ["edit", "reference", "extend"]
    assert options[1]["chosen"] and options[0]["reason"]
    assert options[2]["reason"] == server.EXTEND_NOT_SAME_MOMENT_TEXT
    first = creative_provider._made_mode_options(
        brief, rows, briefs, a, {"t/a.mp4": a, "t/b.mp4": b}
    )
    assert first[2]["reason"] == server.EXTEND_NEEDS_PART_TEXT


# -- the screen -------------------------------------------------------------------------------


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_the_section_has_the_folded_parts_and_the_upload() -> None:
    js = str(view.made_trim_section().render())
    for piece in (
        vm.REDO_LABEL,
        vm.REDO_SUBMIT,
        vm.REDO_ONLY_THIS,
        vm.REDO_QUESTION,
        vm.REDO_SAME_WORDS,
        vm.UPLOAD_LABEL,
        vm.UPLOAD_STOP,
        vm.LIST_LABEL,
        "q-made-redo-upload",
    ):
        # a word inside a condition is rendered with its accents escaped
        assert piece in js or json.dumps(piece)[1:-1].replace("\\", "\\\\") in js, piece
    assert "TEXT_MUTED" not in js


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_the_decision_and_the_text_wait_while_a_panel_is_open() -> None:
    from . import creative_pages

    assert "panel_part" in str(creative_pages._single_piece_detail().render())
    assert "panel_part" in str(creative_pages._edit_actions().render())


# -- what the screen compiles to, and «Cancelar» ----------------------------------------------


def _zone(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """What «Subir fotos» of a made Clip's part gives its dropzone."""
    seen: dict[str, Any] = {}

    def dropzone(*_children: Any, **kwargs: Any) -> Any:
        seen.update(kwargs)
        return rx.fragment()

    monkeypatch.setattr(wait_view, "dropzone", dropzone)
    change_fields(ClipMadeEditState, "q-made-redo-upload")
    return seen


def test_the_picker_and_the_drop_are_off_while_a_photo_goes_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    zone = _zone(monkeypatch)
    assert "uploading" in str(zone["disabled"])
    begin, upload = zone["on_drop"]
    assert begin.handler.fn.__name__ == "begin_upload"
    assert upload.client_handler_name == "uploadFiles"


def _js(event: Any) -> str:
    # a bare handler (read again, poll) carries no script
    return str(format.format_event(event)) if isinstance(event, EventSpec) else ""


def _aborts(events: list[Any]) -> list[bool]:
    """Of what a handler sent, which events abort the browser's upload."""
    return ["__upload_controllers_q-made-redo-upload" in _js(e) for e in events]


def _sent(handler: Any, state: Any, *args: Any) -> list[Any]:
    """The events a handler sends, whatever its shape."""
    result = handler.fn(state, *args)
    if hasattr(result, "__aiter__"):

        async def run() -> list[Any]:
            return [event async for event in result]

        return asyncio.run(run())
    if asyncio.iscoroutine(result):
        result = asyncio.run(result)
    if result is None:
        return []
    return list(result) if isinstance(result, list) else [result]


def _uploading() -> ClipMadeEditState:
    state = _opened()
    _begin(state, _upload("a.jpg"))
    return state


@pytest.mark.parametrize(
    "path",
    [
        lambda state: _sent(ClipMadeEditState.close_redo, state),
        lambda state: _sent(ClipMadeEditState.open_redo, state, _B),
        lambda state: _sent(ClipMadeEditState.leave, state),
        lambda state: _sent(ClipMadeEditState.load_for, state, str(_OTHER)),
    ],
    ids=["cancel", "another part", "leaves the page", "another piece"],
)
def test_every_way_out_of_the_panel_aborts_its_upload(world: _World, path: Any) -> None:
    state = _uploading()
    assert _aborts(path(state)).count(True) == 1
    assert not state.uploading and state._upload_for == ""
    assert not any(_aborts(_sent(ClipMadeEditState.leave, state)))  # once


def test_closing_without_an_upload_aborts_nothing(world: _World) -> None:
    assert _aborts(_sent(ClipMadeEditState.close_redo, _opened())) == [False]


def test_a_new_way_does_not_wait_for_the_photo_and_drops_it(world: _World) -> None:
    state = _uploading()
    assert state.submit_reason == vm.UPLOAD_WAIT  # «Descripción y fotos» does wait
    state.panel_kind = vm.CHANGE_MODE
    other = next(m["mode"] for m in state.modes if not m["chosen"] and not m["reason"])
    ClipMadeEditState.choose_mode.fn(state, other)
    assert state.submit_reason == ""
    events = _sent(ClipMadeEditState.redo, state)
    assert _aborts(events)[0] and _aborts(events).count(True) == 1
    assert world.actions[0][0] == "change_mode" and not state.uploading


def test_a_refresh_that_closes_the_panel_leaves_the_abort_to_send(world: _World) -> None:
    state = _uploading()
    state._apply_made(None)  # the part is no longer offered
    assert state.panel_part == "" and _aborts([state._abort()]) == [True]


@pytest.mark.parametrize("end", ["stopped", "done"])
def test_the_end_of_an_upload_gives_the_focus_back(
    world: _World, storage: list[str], end: str
) -> None:
    state = _uploading()
    if end == "stopped":
        sent = _sent(ClipMadeEditState.stop_upload, state)
    else:
        files = [_upload("a.jpg")]
        sent = _sent(ClipMadeEditState.upload_photos, state, files, _picked(*files))
    (focus,) = sent
    assert "q-made-redo-upload-pick" in _js(focus) and "el.disabled" in _js(focus)


def test_stopping_stays_on() -> None:
    js = str(change_fields(ClipMadeEditState, "q-made-redo-upload"))
    stop = js.index(json.dumps(vm.UPLOAD_STOP))
    button = js[js.rindex("jsx(RadixThemesButton", 0, stop) : stop]
    assert "disabled" not in button and "stop_upload" in button


def test_a_refused_file_sends_its_name_and_codes_only(monkeypatch: pytest.MonkeyPatch) -> None:
    sent = str(format.format_event(_zone(monkeypatch)["on_drop_rejected"]))
    assert "r.file?.name ?? r.file?.path" in sent and "({code: e.code})" in sent


def test_only_refused_files_still_say_why(world: _World) -> None:
    state = _opened()
    ClipMadeEditState.begin_upload.fn(state, [])
    ClipMadeEditState.reject_photos.fn(
        state, [{"file": {"name": "mala.gif"}, "errors": [{"code": "file-invalid-type"}]}]
    )
    assert "mala.gif" in state.rejected_note and not state.uploading


def test_what_the_new_way_leaves_out_is_said_above_the_buttons_and_read_with_them() -> None:
    js = str(view._redo_panel())
    box = js.index('id:"q-made-redo-cost"')
    note = js.index("left_out_note", box)
    submit = js.index(json.dumps(vm.REDO_SUBMIT))
    assert js.index(json.dumps(vm.REDO_MODE_ONLY)) < box < note < submit
    assert "q-made-redo-cost" in js[js.index('"aria-describedby"', note) :]


@pytest.mark.parametrize("offered", [True, False])
def test_cancel_is_offered_as_the_queue_says(
    monkeypatch: pytest.MonkeyPatch, offered: bool
) -> None:
    """m-25400724: a Clip with AI parts is cancelled with them; the one rule is
    `queue_status`, the screen adds nothing."""
    monkeypatch.setenv("QUALIFY_CREATIVE_DISPATCHER", "queue")
    queued = QueueStatus(queued=True, can_cancel=offered)
    monkeypatch.setattr(creative_provider, "queue_status", lambda **_k: queued)
    assert creative_provider.draft_queue(_TENANT, _CLIP).can_cancel is offered
