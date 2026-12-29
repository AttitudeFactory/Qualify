"""m-25367033: «Recortar partes» of an APPROVED Clip, saved as a new video. Offline: `.fn`
handlers on standalone states, the provider faked."""

from __future__ import annotations

import asyncio
import shutil
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from qualify_api.creative.clip_ai_parts import ClipAiPartsRefused
from qualify_api.creative.clip_approved_edit import (
    COPY_FAILED_TEXT,
    DEFECT_TEXT,
    FINAL_GONE_TEXT,
    ApprovedEditView,
    ApprovedTrim,
    PartTrimRead,
)
from qualify_api.creative.local_cap import LocalDailyCapReached
from qualify_api.creative.video_pipeline import ai_parts as contract_ai

from . import clip_editor_vm, creative_provider, planner_provider
from . import clip_made_edit_state as made
from . import clip_made_edit_view as view
from .clip_made_edit_state import ClipMadeEditState
from .creative_provider import ApprovedSave, ClipAiPartRead, TrimOutcome
from .creative_state import CreativeState
from .pending_state import PendingState
from .test_draft_detail_parts import _evaluate

_TENANT, _USER = UUID(int=101), UUID(int=103)
_CLIP, _OTHER, _COPY = UUID(int=7), UUID(int=9), UUID(int=11)
_A, _B = (str(UUID(int=n)) for n in (21, 22))
_CAP = "Ya usaste los 10 cambios de hoy. Mañana podrás editar este video."


def _view(**changes: Any) -> ApprovedEditView:
    fields: dict[str, Any] = {
        "can_edit": True,
        "parts": (PartTrimRead(UUID(_A), 6.0), PartTrimRead(UUID(_B), None, "x", "no")),
    }
    return ApprovedEditView(**{**fields, **changes})


class _World:
    def __init__(self) -> None:
        self.status = "approved"
        self.kind = "clip"
        self.text_edit = False
        self.tenant = str(_TENANT)
        self.view: ApprovedEditView | None = _view()
        self.views: list[tuple[UUID, UUID]] = []
        self.saves: list[tuple[Any, ...]] = []
        self.outcome: Any = ApprovedSave("created", str(_COPY))
        self.on_save: Any = None
        self.href = ""
        self.dates: list[tuple[UUID, UUID]] = []

    def date_href(self, tenant_id: UUID, draft_id: UUID) -> str:
        self.dates.append((tenant_id, draft_id))
        if self.href == "broken":
            raise RuntimeError("down")
        return self.href

    def read_view(self, tenant_id: UUID, clip_id: UUID) -> ApprovedEditView | None:
        self.views.append((tenant_id, clip_id))
        return self.view if clip_id == _CLIP else None

    def read_parts(
        self, tenant_id: UUID, clip_id: UUID, *, approved: bool = False
    ) -> tuple[ClipAiPartRead, ...]:
        made_s = 6.0 if approved else 0.0
        state = "to_review" if approved else "ready"
        return (
            ClipAiPartRead(_A, 0, state, made_s, 0.0, 5.0, (0,)),
            ClipAiPartRead(_B, 1, state, made_s, 0.0, 5.0, (1,)),
        )

    def save(self, *args: Any) -> ApprovedSave:
        self.saves.append(args)
        if self.on_save is not None:
            self.on_save()
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> _World:
    box = _World()
    monkeypatch.setattr(clip_editor_vm, "CLIP_EDITOR_ON", True)
    monkeypatch.setenv(contract_ai.CLIP_AI_PARTS_SWITCH, "on")

    async def get_state(self: Any, cls: type) -> Any:
        if cls is CreativeState:
            draft = SimpleNamespace(draft_id=str(_CLIP), kind=box.kind, status=box.status)
            return SimpleNamespace(edit_mode=box.text_edit, draft=draft)
        return SimpleNamespace(session_tenant_id=box.tenant)

    monkeypatch.setattr(ClipMadeEditState, "get_state", get_state)
    monkeypatch.setattr(made, "clip_add_part_read", lambda *_a: None)
    monkeypatch.setattr(made, "clip_made_parts_read", lambda *_a: None)
    monkeypatch.setattr(made, "clip_ai_parts_read", box.read_parts)
    monkeypatch.setattr(made, "clip_approved_edit_read", box.read_view)
    monkeypatch.setattr(made, "trim_approved_clip", box.save)
    monkeypatch.setattr(made, "cancellable_date_href", box.date_href)
    monkeypatch.setattr(made, "acting_user_id", lambda _tenant: _USER)
    return box


def _events(handler: Any, state: ClipMadeEditState, *args: Any) -> list[Any]:
    async def run() -> list[Any]:
        return [event async for event in handler.fn(state, *args)]

    return asyncio.run(run())


def _loaded(clip: UUID = _CLIP) -> ClipMadeEditState:
    state = ClipMadeEditState()
    asyncio.run(ClipMadeEditState.load_for.fn(state, str(clip)))
    return state


def _opened() -> ClipMadeEditState:
    state = _loaded()
    _events(ClipMadeEditState.open_copy_edit, state)
    return state


def _changed_and_saved(state: ClipMadeEditState) -> list[Any]:
    if not state.changed:
        ClipMadeEditState.nudge.fn(state, "end_less")
    return _events(ClipMadeEditState.save_copy, state)


def _said(events: list[Any]) -> str:
    return " ".join(str(event) for event in events)


# -- when the button shows --------------------------------------------------------------------


def test_an_approved_clip_with_a_part_to_trim_offers_it(world: _World) -> None:
    state = _loaded()
    assert state.copy_offered and not state.editing and not state.has_parts


@pytest.mark.parametrize("status", ["approved", "staged", "published"])
def test_every_approved_status_offers_it(world: _World, status: str) -> None:
    world.status = status
    assert _loaded().copy_offered


@pytest.mark.parametrize("change", ["generated", "another_kind", "switch_off", "editor_off"])
def test_nothing_is_read_off_an_approved_clip(
    world: _World, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    if change == "generated":
        world.status = "generated"
    elif change == "another_kind":
        world.kind = "static_flyer"
    elif change == "editor_off":
        monkeypatch.setattr(clip_editor_vm, "CLIP_EDITOR_ON", False)
    else:
        monkeypatch.delenv(contract_ai.CLIP_AI_PARTS_SWITCH)
    assert not _loaded().copy_offered
    assert world.views == []


@pytest.mark.parametrize(
    "read",
    [
        None,  # another business, or no Clip
        _view(can_edit=False, code=""),
        _view(can_edit=False, code="no_parts", owner_message="x"),
        _view(can_edit=False, code="not_local_clip", owner_message="x"),
        _view(can_edit=False, code="legacy_files", owner_message="x"),
        _view(parts=(PartTrimRead(UUID(_A), None, "x", "no"),)),
    ],
)
def test_the_button_is_not_offered(world: _World, read: ApprovedEditView | None) -> None:
    world.view = read
    assert not _loaded().copy_offered


@pytest.mark.parametrize(
    "code",
    [
        "open_copy",
        "purged",
        "avatar",
        "character_scenes",
        "part_final_expired",
        "part_final_failed",
        "part_final_pending",
        "final_failed",
        "final_pending",
        "final_gone",
        "destination_clash",
        "queue_off",
    ],
)
def test_every_other_reason_is_said_on_the_tap(world: _World, code: str) -> None:
    words = FINAL_GONE_TEXT if code == "final_gone" else f"motivo {code}"
    waiting = _COPY if code == "open_copy" else None
    world.view = _view(can_edit=False, code=code, owner_message=words, open_copy_id=waiting)
    state = _loaded()
    assert state.copy_offered and state.copy_note == ""
    events = _events(ClipMadeEditState.open_copy_edit, state)
    assert state.copy_note == words and not state.editing
    assert state.copy_id == (str(_COPY) if waiting else "")
    assert made.COPY_NOTE_ID in _said(events)


def test_the_days_cap_is_said_in_the_approved_words(world: _World) -> None:
    world.view = _view(can_edit=False, code="local_daily_cap_reached", owner_message="otra")
    state = _opened()
    assert state.copy_note == _CAP


def test_open_leads_to_the_waiting_copy(world: _World) -> None:
    world.view = _view(can_edit=False, code="open_copy", owner_message="x", open_copy_id=_COPY)
    state = _opened()
    assert f"/drafts/{_COPY}" in str(ClipMadeEditState.open_made_copy.fn(state))


def test_the_tap_opens_only_the_usable_parts_numbered_as_in_the_video(world: _World) -> None:
    state = _opened()
    assert state.editing and state.as_copy and state.open_part == _A
    assert [(p["id"], p["n"], p["made"]) for p in state.parts] == [(_A, 1, 6.0)]


def test_a_tap_after_the_piece_changed_takes_the_button_away(world: _World) -> None:
    state = _loaded()
    world.view = _view(can_edit=False, code="")
    events = _events(ClipMadeEditState.open_copy_edit, state)
    assert not state.copy_offered and not state.editing
    assert CreativeState.load_draft.fn.__qualname__ in [
        getattr(e, "handler", e).fn.__qualname__ for e in events[1:]
    ]


def test_cancel_saves_nothing(world: _World) -> None:
    state = _opened()
    ClipMadeEditState.nudge.fn(state, "end_less")
    ClipMadeEditState.cancel.fn(state)
    assert not state.editing and not state.as_copy and world.saves == []


# -- saving -----------------------------------------------------------------------------------


def test_created_opens_the_new_video_with_its_notice(world: _World) -> None:
    state = _opened()
    events = _changed_and_saved(state)
    ((tenant, user, clip, trims, _key),) = world.saves
    assert (tenant, user, clip, trims) == (_TENANT, _USER, _CLIP, [(UUID(_A), 0.0, 4.5)])
    assert state.made_copy == str(_COPY) and not state.editing and not state.saving
    assert f"/drafts/{_COPY}" in str(events[0])
    assert events[-1].fn.__qualname__ == PendingState.refresh_now.fn.__qualname__
    # its section mounts once the video is made: the notice is over
    asyncio.run(ClipMadeEditState.load_for.fn(state, str(_COPY)))
    assert state.made_copy == ""


def test_a_waiting_copy_saves_nothing_and_offers_to_open_it(world: _World) -> None:
    world.outcome = ApprovedSave("open_copy", str(_COPY))
    state = _opened()
    events = _changed_and_saved(state)
    assert state.copy_note == made.COPY_WAITING_TEXT and state.copy_id == str(_COPY)
    assert not state.editing and state.made_copy == ""
    assert made.COPY_NOTE_ID in _said(events)


def test_unchanged_closes_the_trim(world: _World) -> None:
    world.outcome = ApprovedSave("unchanged")
    state = _opened()
    events = _changed_and_saved(state)
    assert not state.editing and state.made_copy == "" and state.copy_note == ""
    assert made.EDIT_BUTTON_ID in _said(events)


def test_without_changes_nothing_is_asked(world: _World) -> None:
    state = _opened()
    assert _events(ClipMadeEditState.save_copy, state) == []
    assert world.saves == []


def test_a_double_tap_is_one_video(world: _World) -> None:
    state = _opened()
    ClipMadeEditState.nudge.fn(state, "end_less")
    second: list[Any] = []
    world.on_save = lambda: second.extend(_events(ClipMadeEditState.save_copy, state))
    _events(ClipMadeEditState.save_copy, state)
    assert len(world.saves) == 1 and second == []


def test_with_the_text_being_edited_it_does_not_save(world: _World) -> None:
    state = _opened()
    world.text_edit = True
    assert _changed_and_saved(state) == []
    assert world.saves == [] and state.editing


def test_a_lost_answer_is_repeated_with_the_same_key(world: _World) -> None:
    world.outcome = RuntimeError("connection lost")
    state = _opened()
    _changed_and_saved(state)
    assert state.error == COPY_FAILED_TEXT and state.editing and not state.saving
    _events(ClipMadeEditState.save_copy, state)
    world.outcome = ApprovedSave("refused", text="No.")
    _events(ClipMadeEditState.save_copy, state)
    _events(ClipMadeEditState.save_copy, state)  # answered: a new attempt
    keys = [save[-1] for save in world.saves]
    assert keys[0] == keys[1] == keys[2] != keys[3]
    assert state.error == "No." and state.editing


def test_another_stretch_is_another_attempt(world: _World) -> None:
    world.outcome = RuntimeError("connection lost")
    state = _opened()
    _changed_and_saved(state)
    ClipMadeEditState.nudge.fn(state, "end_less")
    _events(ClipMadeEditState.save_copy, state)
    assert world.saves[0][-1] != world.saves[1][-1]


@pytest.mark.parametrize("meanwhile", ["another_piece", "left", "another_business"])
def test_a_late_answer_is_ignored(world: _World, meanwhile: str) -> None:
    state = _opened()

    def move() -> None:
        if meanwhile == "another_piece":
            asyncio.run(ClipMadeEditState.load_for.fn(state, str(_OTHER)))
        elif meanwhile == "left":
            ClipMadeEditState.leave.fn(state)
        else:
            world.tenant = str(UUID(int=999))

    world.on_save = move
    events = _changed_and_saved(state)
    assert [e.fn.__qualname__ for e in events] == [PendingState.refresh_now.fn.__qualname__]
    assert state.made_copy == "" and state.copy_note == ""


def test_a_late_read_is_ignored(world: _World, monkeypatch: pytest.MonkeyPatch) -> None:
    state = _loaded()

    def read(tenant_id: UUID, clip_id: UUID) -> ApprovedEditView | None:
        ClipMadeEditState.leave.fn(state)
        return world.read_view(tenant_id, clip_id)

    monkeypatch.setattr(made, "clip_approved_edit_read", read)
    assert _events(ClipMadeEditState.open_copy_edit, state) == []
    assert not state.editing and not state.parts


def test_opening_the_trim_again_forgets_a_lost_attempt(world: _World) -> None:
    world.outcome = RuntimeError("connection lost")
    state = _opened()
    _changed_and_saved(state)
    ClipMadeEditState.cancel.fn(state)
    _events(ClipMadeEditState.open_copy_edit, state)
    _changed_and_saved(state)
    assert world.saves[0][-1] != world.saves[1][-1]


@pytest.mark.parametrize("off", ["ai_parts", "editor"])
def test_a_switch_turned_off_stops_the_tap_and_the_save(
    world: _World, monkeypatch: pytest.MonkeyPatch, off: str
) -> None:
    def switch_off() -> None:
        if off == "editor":
            monkeypatch.setattr(clip_editor_vm, "CLIP_EDITOR_ON", False)
        else:
            monkeypatch.delenv(contract_ai.CLIP_AI_PARTS_SWITCH)

    opened, loaded = _opened(), _loaded()
    ClipMadeEditState.nudge.fn(opened, "end_less")
    switch_off()
    assert _events(ClipMadeEditState.save_copy, opened) == [] and world.saves == []
    assert _events(ClipMadeEditState.open_copy_edit, loaded) == [] and not loaded.editing


def test_a_lost_session_is_said_when_saving(world: _World) -> None:
    state = _opened()
    world.tenant = ""
    events = _changed_and_saved(state)
    assert state.error == made.NO_SESSION_TEXT and not state.saving and state.editing
    assert made.ERROR_ID in _said(events) and world.saves == []


def test_a_lost_session_is_said_by_the_save_of_por_aprobar(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.status = "generated"
    reads = (ClipAiPartRead(_A, 0, "to_review", 6.0, 0.0, 5.0, (0,)),)
    monkeypatch.setattr(made, "clip_ai_parts_read", lambda *_a: reads)
    state = _loaded()
    ClipMadeEditState.open_edit.fn(state)
    ClipMadeEditState.nudge.fn(state, "end_less")
    world.tenant = ""
    events = _events(ClipMadeEditState.save, state)
    assert state.error == made.NO_SESSION_TEXT and not state.saving
    assert made.ERROR_ID in _said(events)


def test_a_read_that_fails_on_the_tap_is_said(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _loaded()

    def broken(*_a: Any) -> None:
        raise RuntimeError("down")

    monkeypatch.setattr(made, "clip_approved_edit_read", broken)
    events = _events(ClipMadeEditState.open_copy_edit, state)
    assert state.copy_note == DEFECT_TEXT and not state.editing
    assert made.COPY_NOTE_ID in _said(events)


def test_an_approved_clip_reads_nothing_of_por_aprobar(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    def never(*_a: Any, **_kw: Any) -> None:
        raise AssertionError("read")

    for name in ("clip_ai_parts_read", "clip_made_parts_read", "clip_add_part_read"):
        monkeypatch.setattr(made, name, never)
    monkeypatch.setattr(made, "_copy_screen", lambda *_a: made.CopyScreen(True))
    assert _loaded().copy_offered


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is not installed")
@pytest.mark.parametrize(("drafting", "shown"), [(True, True), (False, False)])
def test_the_new_videos_notice_shows_only_while_it_is_assembled(
    drafting: bool, shown: bool
) -> None:
    var = view._made_copy_shown()
    full = f"{ClipMadeEditState.get_full_name().replace('.', '__')}.made_copy_rx_state_"
    expr = str(var)
    assert full in expr
    replaced = var._replace(_js_expr=expr.replace(full, f'"{_COPY}"'))
    draft = {"draft_id": str(_COPY), "is_drafting": drafting}
    assert _evaluate(replaced, {"draft": draft}) is shown


# -- the approved video still has a date ---------------------------------------------------------


_HREF = "/planner?semana=2026-12-28&ficha=abc"


def _saved_with(world: _World, href: str) -> ClipMadeEditState:
    world.href = href
    state = _opened()
    _changed_and_saved(state)
    return state


def _checked(state: ClipMadeEditState, draft: UUID = _COPY) -> None:
    asyncio.run(ClipMadeEditState.check_original.fn(state, str(draft)))


def test_the_new_video_says_the_approved_one_is_still_scheduled(world: _World) -> None:
    state = _saved_with(world, _HREF)
    assert state.scheduled_hrefs == {str(_COPY): _HREF}
    assert world.dates == [(_TENANT, _CLIP)]  # the ORIGINAL's dates
    # once the video is made its section mounts: the line stays
    asyncio.run(ClipMadeEditState.load_for.fn(state, str(_COPY)))
    _checked(state)
    assert state.made_copy == "" and state.scheduled_hrefs == {str(_COPY): _HREF}


@pytest.mark.parametrize("href", ["", "broken"])
def test_without_a_date_or_unread_there_is_no_line(world: _World, href: str) -> None:
    state = _saved_with(world, href)
    assert state.scheduled_hrefs == {} and state.made_copy == str(_COPY)


def test_it_is_read_again_on_each_load(world: _World) -> None:
    state = _saved_with(world, _HREF)
    world.href = ""  # he cancelled it
    _checked(state)
    assert state.scheduled_hrefs == {}


def test_a_video_not_made_here_reads_no_dates(world: _World) -> None:
    state = _saved_with(world, _HREF)
    world.dates.clear()
    _checked(state, _OTHER)
    assert world.dates == []


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is not installed")
@pytest.mark.parametrize(
    ("change", "shown"),
    [
        ({}, True),
        ({"status": "generated"}, True),
        ({"status": "approved"}, False),
        ({"status": "failed"}, False),
        ({"draft_id": "another"}, False),
    ],
)
def test_the_line_shows_while_the_new_video_waits(change: dict[str, Any], shown: bool) -> None:
    var = view._original_scheduled()
    full = f"{ClipMadeEditState.get_full_name().replace('.', '__')}.scheduled_hrefs_rx_state_"
    expr = str(var)
    assert full in expr
    replaced = var._replace(_js_expr=expr.replace(full, f'({{"{_COPY}": "{_HREF}"}})'))
    draft = {"draft_id": str(_COPY), "status": "drafting", **change}
    assert _evaluate(replaced, {"draft": draft}) is shown


def test_the_line_is_drawn_with_its_link_and_read_with_the_notice() -> None:
    box = view.made_copy_notice()
    drawn = str(box)
    assert made.COPY_SCHEDULED_ID in drawn and "Tu semana" in drawn
    assert "Cancelar publicaci" in drawn
    # an event is a hook of the component, not part of what it draws
    (mounted,) = box.event_triggers["on_mount"].events
    assert mounted.handler.fn.__name__ == "check_original"


def test_a_late_read_of_one_copy_never_lands_on_another(world: _World) -> None:
    state = _saved_with(world, _HREF)
    state._made_from = {**state._made_from, str(_OTHER): str(_CLIP)}
    world.href = ""
    _checked(state, _OTHER)
    assert state.scheduled_hrefs == {str(_COPY): _HREF}


@pytest.mark.parametrize("review", [False, True])
def test_a_final_still_to_be_confirmed_links_to_the_week_alone(
    monkeypatch: pytest.MonkeyPatch, review: bool
) -> None:
    post = SimpleNamespace(
        approval=SimpleNamespace(value="approved"),
        lifecycle_status="approved",
        unpublishable_reason=(
            planner_provider.REASON_TEXT[
                planner_provider.UnpublishableReason.MEDIA_FINAL_UNCONFIRMED
            ]
            if review
            else ""
        ),
        outputs=(),
    )
    planned = SimpleNamespace(
        event=SimpleNamespace(
            id=UUID(int=5), status="scheduled", scheduled_at=datetime(2026, 12, 30, 15, tzinfo=UTC)
        ),
        post=post,
        expired=False,
    )
    service = SimpleNamespace(events_of_post=lambda **_kw: [planned])
    monkeypatch.setattr(planner_provider, "production_planner_service", lambda: service)
    monkeypatch.setattr(planner_provider, "view_zone", lambda *_a: "America/Bogota")
    week = "/planner?semana=2026-12-28"
    expected = week if review else f"{week}&ficha={UUID(int=5)}"
    assert planner_provider.cancellable_date_href(_TENANT, _CLIP) == expected


@pytest.mark.parametrize("approved", [True, False])
def test_saving_is_on_while_the_call_runs(
    world: _World, monkeypatch: pytest.MonkeyPatch, approved: bool
) -> None:
    seen: list[bool] = []
    if approved:
        state = _opened()
        world.on_save = lambda: seen.append(state.saving)
        _changed_and_saved(state)
    else:
        world.status = "generated"
        reads = (ClipAiPartRead(_A, 0, "to_review", 6.0, 0.0, 5.0, (0,)),)
        monkeypatch.setattr(made, "clip_ai_parts_read", lambda *_a: reads)
        state = _loaded()

        def trim(*_a: Any) -> TrimOutcome:
            seen.append(state.saving)
            return TrimOutcome()

        monkeypatch.setattr(made, "trim_clip_ai_parts", trim)
        ClipMadeEditState.open_edit.fn(state)
        ClipMadeEditState.nudge.fn(state, "end_less")
        _events(ClipMadeEditState.save, state)
    assert seen == [True] and not state.saving


# -- the provider's words ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("result", "expected"),
    [
        (ApprovedTrim("created", _COPY), ApprovedSave("created", str(_COPY))),
        (ApprovedTrim("unchanged", None), ApprovedSave("unchanged")),
        (LocalDailyCapReached(used=10, cap=10), ApprovedSave("refused", text=_CAP)),
        (ClipAiPartsRefused("final_gone", FINAL_GONE_TEXT), None),
    ],
)
def test_the_provider_says_it_in_the_owners_words(
    monkeypatch: pytest.MonkeyPatch, result: Any, expected: ApprovedSave | None
) -> None:
    def trim_approved(**_kw: Any) -> ApprovedTrim:
        if isinstance(result, Exception):
            raise result
        return result

    fake = SimpleNamespace(trim_approved=trim_approved)
    monkeypatch.setattr(creative_provider, "clip_approved_edit", lambda: fake)
    got = creative_provider.trim_approved_clip(_TENANT, _USER, _CLIP, [], UUID(int=1))
    assert got == (expected or ApprovedSave("refused", text=FINAL_GONE_TEXT))


# -- the screen -------------------------------------------------------------------------------


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is not installed")
@pytest.mark.parametrize(
    ("change", "shown"),
    [
        ({}, True),
        ({"status": "published"}, True),
        ({"status": "generated"}, False),
        ({"kind": "static_flyer"}, False),
        ({"viewing_previous_version": True}, False),
        ({"draft_id": "another"}, False),
    ],
)
def test_the_approved_section_shows_only_on_an_approved_clip(
    change: dict[str, Any], shown: bool
) -> None:
    draft = {
        "kind": "clip",
        "status": "approved",
        "viewing_previous_version": False,
        "draft_id": str(_CLIP),
        **change,
    }
    var = view._approved()
    expr = str(var)
    for name, value in (("draft_id_rx_state_", f'"{_CLIP}"'), ("copy_offered_rx_state_", "true")):
        full = f"{ClipMadeEditState.get_full_name().replace('.', '__')}.{name}"
        assert full in expr
        expr = expr.replace(full, value)
    assert _evaluate(var._replace(_js_expr=expr), {"draft": draft}) is shown


def test_the_approved_words_are_on_the_screen() -> None:
    drawn = str(view._save_bar(copy=True))
    assert made.COPY_SAVE_LABEL == "Guardar como video nuevo" and made.COPY_SAVE_LABEL in drawn
    assert "save_copy" in drawn
    assert ClipMadeEditState().copy_save_note == (
        "Gratis. Usa 1 de tus 10 cambios de hoy. Creamos un video nuevo en «Por aprobar» y tu "
        "video aprobado no cambia."
    )
