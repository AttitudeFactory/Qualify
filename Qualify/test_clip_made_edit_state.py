"""m-25367033: «Recortar partes» of a made Clip from its detail — its state and when its
button shows. Offline: `.fn` handlers on standalone states, the provider faked."""

from __future__ import annotations

import asyncio
import re
import shutil
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from qualify_api.creative.video_pipeline import ai_parts as contract_ai

from . import clip_editor_vm, creative_provider
from . import clip_made_edit_state as made
from . import clip_made_edit_view as view
from .clip_made_edit_state import ClipMadeEditState
from .creative_provider import ClipAiPartRead, TrimOutcome
from .creative_state import CreativeState
from .pending_state import PendingState
from .test_draft_detail_parts import _evaluate

_TENANT, _USER = UUID(int=101), UUID(int=103)
_CLIP, _OTHER = UUID(int=7), UUID(int=9)
_A, _B, _C = (str(UUID(int=n)) for n in (21, 22, 23))


def _reads(*, made_s: float = 6.0) -> tuple[ClipAiPartRead, ...]:
    return tuple(
        ClipAiPartRead(part, slot, "to_review", made_s, 0.0, 5.0, (slot,))
        for slot, part in enumerate((_A, _B, _C))
    )


class _World:
    """What the state asks of the outside, and what it is told."""

    def __init__(self) -> None:
        self.reads: tuple[ClipAiPartRead, ...] = _reads()
        self.read_calls: list[tuple[UUID, UUID]] = []
        self.trims: list[tuple[Any, ...]] = []
        self.outcome = TrimOutcome()
        self.text_edit = False
        self.on_trim: Any = None

    def read(self, tenant_id: UUID, clip_id: UUID) -> tuple[ClipAiPartRead, ...]:
        self.read_calls.append((tenant_id, clip_id))
        return self.reads if clip_id == _CLIP else ()

    def trim(self, *args: Any) -> TrimOutcome:
        self.trims.append(args)
        if self.on_trim is not None:
            self.on_trim()
        return self.outcome


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> _World:
    box = _World()
    monkeypatch.setattr(clip_editor_vm, "CLIP_EDITOR_ON", True)
    monkeypatch.setenv(contract_ai.CLIP_AI_PARTS_SWITCH, "on")

    async def get_state(self: Any, cls: type) -> Any:
        if cls is CreativeState:
            return SimpleNamespace(edit_mode=box.text_edit)
        return SimpleNamespace(session_tenant_id=str(_TENANT))

    monkeypatch.setattr(ClipMadeEditState, "get_state", get_state)
    monkeypatch.setattr(made, "clip_add_part_read", lambda *_a: None)
    monkeypatch.setattr(made, "clip_ai_parts_read", box.read)
    monkeypatch.setattr(made, "clip_made_parts_read", lambda *_a: None)
    monkeypatch.setattr(made, "trim_clip_ai_parts", box.trim)
    monkeypatch.setattr(made, "acting_user_id", lambda _tenant: _USER)
    return box


def _loaded(clip: UUID = _CLIP) -> ClipMadeEditState:
    state = ClipMadeEditState()
    asyncio.run(ClipMadeEditState.load_for.fn(state, str(clip)))
    return state


def _editing() -> ClipMadeEditState:
    state = _loaded()
    ClipMadeEditState.open_edit.fn(state)
    return state


def _nudge(state: ClipMadeEditState, part: str, action: str) -> None:
    state.open_part = part
    ClipMadeEditState.nudge.fn(state, action)


def _save(state: ClipMadeEditState) -> list[Any]:
    async def run() -> list[Any]:
        return [event async for event in ClipMadeEditState.save.fn(state)]

    return asyncio.run(run())


def _stretches(state: ClipMadeEditState) -> list[tuple[float, float]]:
    return [(p["start"], p["end"]) for p in state.parts]


def _spec(event: Any) -> Any:
    """`load_draft(piece)` as its handler; every other event as it is."""
    return event.handler if "CreativeState.load_draft" in str(event) else event


def _names(events: list[Any]) -> list[str]:
    return [str(getattr(getattr(_spec(e), "fn", e), "__qualname__", e)) for e in events]


# -- what is read and when the button shows -------------------------------------------------


def test_the_parts_to_trim_are_read_for_the_business_and_piece(world: _World) -> None:
    state = _loaded()
    assert world.read_calls == [(_TENANT, _CLIP)]
    assert [p["id"] for p in state.parts] == [_A, _B, _C]
    assert state.has_parts
    assert not state.editing


@pytest.mark.parametrize("off", ["ai_parts", "editor"])
def test_with_a_switch_off_nothing_is_read(
    world: _World, monkeypatch: pytest.MonkeyPatch, off: str
) -> None:
    if off == "editor":
        monkeypatch.setattr(clip_editor_vm, "CLIP_EDITOR_ON", False)
    else:
        monkeypatch.delenv(contract_ai.CLIP_AI_PARTS_SWITCH)
    state = _loaded()
    assert world.read_calls == []
    assert not state.has_parts
    assert ClipMadeEditState.open_edit.fn(state) is None
    assert not state.editing


def test_a_clip_of_another_business_offers_nothing(world: _World) -> None:
    state = _loaded(_OTHER)  # RLS: the read gives nothing
    assert not state.has_parts


@pytest.mark.parametrize(
    "read",
    [
        ClipAiPartRead(_A, 0, "creating"),
        ClipAiPartRead(_A, 0, "ready", 6.0, 0.0, 5.0),
        ClipAiPartRead(_A, 0, "to_review"),  # file length unknown
        ClipAiPartRead(_A, 0, "to_review", 0.5, 0.0, 0.5),
    ],
)
def test_a_part_that_cannot_be_trimmed_offers_nothing(world: _World, read: ClipAiPartRead) -> None:
    world.reads = (read,)
    assert not _loaded().has_parts


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is not installed")
@pytest.mark.parametrize(
    ("change", "shown"),
    [
        ({}, True),
        ({"kind": "static_flyer"}, False),
        ({"status": "approved"}, False),
        ({"status": "rejected"}, False),
        ({"viewing_previous_version": True}, False),
        ({"draft_id": "another"}, False),
    ],
)
def test_the_button_shows_only_on_a_made_clip_waiting_for_approval(
    change: dict[str, Any], shown: bool
) -> None:
    draft = {
        "kind": "clip",
        "status": "generated",
        "viewing_previous_version": False,
        "draft_id": str(_CLIP),
        **change,
    }
    var = view._shown()
    expr = str(var)
    for name, value in (("draft_id_rx_state_", str(_CLIP)), ("has_parts_rx_state_", True)):
        full = f"{ClipMadeEditState.get_full_name().replace('.', '__')}.{name}"
        assert full in expr
        expr = expr.replace(full, "true" if value is True else f'"{value}"')
    assert _evaluate(var._replace(_js_expr=expr), {"draft": draft}) is shown


# -- editing ----------------------------------------------------------------------------------


def test_one_part_is_open_at_a_time(world: _World) -> None:
    state = _editing()
    assert state.open_part == _A
    ClipMadeEditState.toggle.fn(state, _B)
    assert state.open_part == _B
    assert state.open_panel["end_value"]
    ClipMadeEditState.toggle.fn(state, _B)
    assert state.open_panel == {}


def test_several_changed_parts_are_one_call_with_only_those(world: _World) -> None:
    state = _editing()
    _nudge(state, _A, "end_less")
    _nudge(state, _C, "start_more")
    assert world.trims == []
    events = _save(state)
    assert world.trims == [(_TENANT, _USER, _CLIP, [(UUID(_A), 0.0, 4.5), (UUID(_C), 0.5, 5.0)])]
    assert not state.editing and not state.saving
    assert _names(events[1:]) == [  # the focus first (its own test)
        CreativeState.load_draft.fn.__qualname__,
        PendingState.refresh_now.fn.__qualname__,
    ]


def test_without_changes_nothing_is_asked(world: _World) -> None:
    state = _editing()
    assert not state.changed
    _nudge(state, _A, "end_less")
    _nudge(state, _A, "end_more")  # back to what the server has
    assert _save(state) == []
    assert world.trims == []


def test_a_part_of_3_8_s_is_no_change_until_touched_and_never_asks_for_4(
    world: _World,
) -> None:
    world.reads = (ClipAiPartRead(_A, 0, "to_review", 3.8, 0.0, 3.8, (0,)),)
    state = _editing()
    assert not state.changed
    assert _save(state) == [] and world.trims == []
    _nudge(state, _A, "start_more")
    _save(state)
    assert world.trims == [(_TENANT, _USER, _CLIP, [(UUID(_A), 0.5, 3.5)])]


def test_a_double_tap_is_one_call(world: _World) -> None:
    state = _editing()
    _nudge(state, _A, "end_less")
    state.saving = True  # the first tap is in flight
    assert _save(state) == []
    _nudge(state, _A, "end_less")  # nor do the buttons move meanwhile
    assert world.trims == [] and _stretches(state)[0] == (0.0, 4.5)


def test_cancel_saves_nothing_and_gives_the_stretches_back(world: _World) -> None:
    state = _editing()
    _nudge(state, _A, "end_less")
    ClipMadeEditState.cancel.fn(state)
    assert world.trims == [] and not state.editing
    assert _stretches(state) == [(0.0, 5.0)] * 3


@pytest.mark.parametrize(
    "outcome",
    [
        TrimOutcome("No se pudo.", creative_provider.TRIM_OTHER),
        TrimOutcome(creative_provider.TRIMS_CAP_TEXT.format(cap=10), creative_provider.TRIM_CAP),
    ],
)
def test_a_refusal_keeps_what_he_chose(world: _World, outcome: TrimOutcome) -> None:
    world.outcome = outcome
    state = _editing()
    _nudge(state, _A, "end_less")
    assert len(_save(state)) == 1  # the focus on the reason
    assert state.editing and not state.saving
    assert state.error == outcome.text
    assert _stretches(state)[0] == (0.0, 4.5)


def test_a_clip_that_moved_is_read_again_keeping_what_he_chose(world: _World) -> None:
    world.outcome = TrimOutcome("Cambió.", creative_provider.TRIM_MOVED)
    state = _editing()
    _nudge(state, _A, "end_less")
    events = _save(state)
    assert len(world.read_calls) == 2
    assert state.editing and state.error == "Cambió."
    assert _stretches(state) == [(0.0, 4.5), (0.0, 5.0), (0.0, 5.0)]
    assert events[0].handler.fn.__qualname__ == CreativeState.view_version.fn.__qualname__
    assert made.ERROR_ID in str(events[1])


def test_a_clip_that_moved_with_nothing_left_reloads_and_says_so(world: _World) -> None:
    world.outcome = TrimOutcome("Cambió.", creative_provider.TRIM_MOVED)
    state = _editing()
    _nudge(state, _A, "end_less")
    world.on_trim = lambda: setattr(world, "reads", ())
    events = _save(state)
    assert not state.editing and not state.has_parts
    assert "Cambió." in str(events[0])
    assert _names(events[2:]) == [CreativeState.load_draft.fn.__qualname__]


def test_with_the_text_being_edited_it_does_not_save(world: _World) -> None:
    world.text_edit = True
    state = _editing()
    _nudge(state, _A, "end_less")
    assert _save(state) == []
    assert world.trims == [] and state.editing


def test_another_piece_starts_over(world: _World) -> None:
    state = _editing()
    _nudge(state, _A, "end_less")
    asyncio.run(ClipMadeEditState.load_for.fn(state, str(_OTHER)))
    assert state.draft_id == str(_OTHER)
    assert not state.editing and not state.has_parts and state.open_part == ""
    ClipMadeEditState.leave.fn(state)
    assert state.draft_id == ""


def test_a_save_that_answers_after_he_left_touches_nothing(world: _World) -> None:
    state = _editing()
    _nudge(state, _A, "end_less")
    world.on_trim = lambda: ClipMadeEditState.leave.fn(state)
    events = _save(state)
    assert _names(events) == [PendingState.refresh_now.fn.__qualname__]
    assert state.draft_id == "" and not state.has_parts


def _back_to_the_same_piece(state: ClipMadeEditState, seen: list[Any]) -> None:
    """He leaves and opens the piece again while the save is in flight, then tries to save."""
    ClipMadeEditState.leave.fn(state)
    asyncio.run(ClipMadeEditState.load_for.fn(state, str(_CLIP)))
    ClipMadeEditState.open_edit.fn(state)
    _nudge(state, _B, "end_less")
    seen.append((state.saving, _save(state)))


@pytest.mark.parametrize(
    "outcome", [TrimOutcome(), TrimOutcome("No se pudo.", creative_provider.TRIM_OTHER)]
)
def test_an_old_save_never_lands_on_the_piece_opened_again(
    world: _World, outcome: TrimOutcome
) -> None:
    world.outcome = outcome
    state = _editing()
    _nudge(state, _A, "end_less")
    seen: list[Any] = []
    world.on_trim = lambda: _back_to_the_same_piece(state, seen)
    events = _save(state)
    assert seen == [(True, [])] and len(world.trims) == 1  # no second save meanwhile
    assert not state.saving and state.editing and state.error == ""
    assert _stretches(state)[:2] == [(0.0, 5.0), (0.0, 5.0)]
    expected = [PendingState.refresh_now.fn.__qualname__]
    if not outcome.text:  # it was kept: the detail is read again
        expected.insert(0, CreativeState.load_draft.fn.__qualname__)
    else:
        expected = []
    assert _names(events) == expected


def test_a_clip_busy_elsewhere_says_so_and_reads_the_detail_again(world: _World) -> None:
    world.outcome = TrimOutcome("Se está creando.", creative_provider.TRIM_BUSY)
    state = _editing()
    _nudge(state, _A, "end_less")
    events = _save(state)
    assert not state.editing
    assert "Se está creando." in str(events[0])
    assert made.DETAIL_TITLE_ID in str(events[1])
    assert _names(events[2:]) == [CreativeState.load_draft.fn.__qualname__]


def test_the_focus_is_not_lost_after_saving(world: _World) -> None:
    state = _editing()
    _nudge(state, _A, "end_less")
    events = _save(state)
    assert made.DETAIL_TITLE_ID in str(events[0])

    from . import creative_pages

    assert made.DETAIL_TITLE_ID in str(creative_pages.draft_detail_index().render())


def test_the_focus_goes_to_the_reason_after_a_refusal(world: _World) -> None:
    world.outcome = TrimOutcome("No se pudo.", creative_provider.TRIM_OTHER)
    state = _editing()
    _nudge(state, _A, "end_less")
    (event,) = _save(state)
    assert made.ERROR_ID in str(event)
    assert made.ERROR_ID in str(view._save_bar().render())


def test_the_action_has_one_name() -> None:
    assert made.EDIT_LABEL == "Recortar partes"
    # but for the other action's name: where to make room in a video of 60 s
    said = str(view.made_trim_section().render())
    assert not re.search(r"Editar(?! video(»|\\+u00bb))", said)


def test_after_an_undone_trim_the_servers_notice_shows_and_the_action_is_back(
    world: _World,
) -> None:
    """A trim that did not come out is undone by the server, which leaves the Clip
    `generated` with its own notice (`failure_detail`): shown as it comes, above the action."""
    from . import creative_pages

    rendered = str(creative_pages._single_piece_detail().render())
    assert rendered.index("failure_detail") < rendered.index("q-made-trim")
    state = _loaded()  # mounted again once the draft landed: the parts are read afresh
    assert state.has_parts and not state.editing


def test_the_text_cannot_be_edited_while_the_trim_is_open() -> None:
    from . import creative_pages

    rendered = str(creative_pages._edit_actions().render())
    words_open = creative_pages.CreativeState.image_text_position >= 0
    waits = view.editing_open() | view.saving_here() | view.redo_open() | words_open
    assert f"disabled:{waits!s}" in rendered


def test_coming_back_to_a_piece_being_saved_still_counts_as_saving(world: _World) -> None:
    """«Editar texto» stays off there (what he typed would be lost), and only there."""
    state = _editing()
    _nudge(state, _A, "end_less")
    seen: list[tuple[str, bool]] = []

    def around() -> None:
        for piece in (str(_OTHER), str(_CLIP)):
            ClipMadeEditState.leave.fn(state)
            asyncio.run(ClipMadeEditState.load_for.fn(state, piece))
            seen.append((state.draft_id, state.saving))

    world.on_trim = around
    _save(state)
    assert seen == [(str(_OTHER), False), (str(_CLIP), True)]
    assert not state.saving


def test_the_decision_bar_waits_while_the_trim_is_open() -> None:
    from . import creative_pages

    rendered = str(creative_pages._single_piece_detail().render())
    assert str(view.editing_open()) in rendered
    # the trim comes before the decision card; its buttons are the foot's (m-25418622)
    assert rendered.index("q-made-trim") < rendered.index("pasa al aprobar")
    assert str(view.editing_open()) in str(creative_pages._decision_foot().render())
