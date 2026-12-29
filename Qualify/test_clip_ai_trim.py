"""m-25205615 (D9, PR 2): trimming an AI part already created — the words and rules
(`ai_block_vm`), the screen's state (`CreativeState`: the block lasts what it plays, the bars,
the panel's buttons, saving when the owner leaves the part) and the provider's wrapper over
`ClipAiPartActions.trim_part`. Offline: `.fn` handlers on a standalone state, the provider
mocked, nothing is read from a database or paid."""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from qualify_api.creative.clip_ai_parts import ClipAiPartsRefused
from qualify_api.creative.local_cap import LocalDailyCapReached
from qualify_api.creative.parts import PartChangeRefused
from qualify_api.creative.service import UnknownDraft
from qualify_api.creative.video_pipeline import ai_parts as contract_ai

from . import ai_block_vm as vm
from . import clip_editor_view, clip_editor_vm, creative_provider, creative_state
from . import clip_joins_vm as joins
from .creative_provider import ClipAiPartRead
from .creative_state import CreativeState
from .test_clip_ai_parts_state import _TENANT, _add, _state

_CLIP = UUID("d0000000-0000-4000-8000-0000000000c1")
_PART = UUID("e0000000-0000-4000-8000-0000000000a1")
_USER = UUID("f0000000-0000-4000-8000-0000000000b1")


@pytest.fixture
def trim_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clip_editor_vm, "CLIP_EDITOR_ON", True)
    monkeypatch.setenv(contract_ai.CLIP_AI_PARTS_SWITCH, "on")
    monkeypatch.setenv(joins.JOINS_SWITCH, "on")


def _made(
    made: float = 6.0, start: float = 0.0, end: float = 5.0, state: str = "to_review"
) -> tuple[ClipAiPartRead, ...]:
    return (ClipAiPartRead(str(_PART), 0, state, made, start, end),)


def _created(*, made: float = 6.0, start: float = 0.0, end: float = 5.0) -> CreativeState:
    """A Clip of two photos and one AI part that was made 6 s long, 5 s of it played."""
    state = _state()
    block = _add(state)
    state._clip_ai_apply_made(str(_CLIP), _made(made, start, end))
    state.clip_edit_block = block
    return state


def _block(state: CreativeState) -> str:
    return vm.token(str(state.clip_ai_parts[0]["uid"]))


def _stretch(state: CreativeState) -> tuple[float, float]:
    part = state.clip_ai_parts[0]
    return float(part["trim_start"]), float(part["trim_end"])


# -- reading what was made ----------------------------------------------------------------


@pytest.mark.usefixtures("trim_on")
def test_a_created_part_lasts_what_it_plays_not_what_was_planned() -> None:
    state = _created(start=1.0, end=3.5)
    (item,) = [i for i in state._clip_tl_media() if i["kind"] == "ai"]
    assert float(item["src_end"]) == 2.5  # type: ignore[arg-type]
    assert vm.trim_data(state.clip_ai_parts[0]) == (1.0, 3.5, 6.0)


@pytest.mark.usefixtures("trim_on")
def test_a_part_not_measured_or_not_created_is_not_trimmable() -> None:
    state = _state()
    _add(state)
    state._clip_ai_apply_made(str(_CLIP), (ClipAiPartRead(str(_PART), 0, "creating"),))
    assert state._clip_ai_trim(_block(state)) is None
    state._clip_ai_apply_made(str(_CLIP), _made(made=0.0))  # file length unknown
    assert state._clip_ai_trim(_block(state)) is None


def test_switch_off_nothing_is_read_or_applied(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clip_editor_vm, "CLIP_EDITOR_ON", True)
    monkeypatch.delenv(contract_ai.CLIP_AI_PARTS_SWITCH, raising=False)
    state = _state()
    before = [dict(p) for p in state.clip_ai_parts]
    state._clip_ai_apply_made(str(_CLIP), _made())
    assert state.clip_ai_parts == before
    assert state._clip_ai_trim_events() == []

    def never(*_a: Any) -> Any:
        raise AssertionError("nothing is read with the switch off")

    monkeypatch.setattr(creative_state, "clip_ai_parts_read", never)
    asyncio.run(CreativeState.load_clip_ai_made.fn(state, str(_CLIP)))


def test_the_provider_reads_nothing_with_the_switch_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(contract_ai.CLIP_AI_PARTS_SWITCH, raising=False)
    assert creative_provider.clip_ai_parts_read(_TENANT, _CLIP) == ()


# -- the bars and the buttons -----------------------------------------------------------------


@pytest.mark.usefixtures("trim_on")
def test_a_bar_moves_half_a_second_and_never_past_what_was_made() -> None:
    state = _created()
    block = _block(state)
    state._clip_ai_handle(block, "end", 5.5)
    assert _stretch(state) == (0.0, 5.5)
    state._clip_ai_handle(block, "end", 9.0)
    assert _stretch(state) == (0.0, 6.0)
    state._clip_ai_handle(block, "end", 0.2)  # never under 1 s
    assert _stretch(state) == (0.0, 1.0)
    state._clip_ai_handle(block, "start", 3.5)  # the start bar: 3.5 s played, ends at 1.0 -> 1 s
    assert state._clip_ai_trim(block) == (0.0, 1.0, 6.0)


@pytest.mark.usefixtures("trim_on")
def test_the_panels_buttons_move_the_stretch_and_the_notice_says_it_is_free() -> None:
    state = _created(start=1.0, end=4.0)
    CreativeState.nudge_clip_ai_trim.fn(state, "slide_forward")
    assert _stretch(state) == (1.5, 4.5)
    CreativeState.nudge_clip_ai_trim.fn(state, "slide_back")
    CreativeState.nudge_clip_ai_trim.fn(state, "slide_back")
    assert _stretch(state) == (0.5, 3.5)
    CreativeState.nudge_clip_ai_trim.fn(state, "start_more")  # begins ½ s later
    assert _stretch(state) == (1.0, 3.5)
    CreativeState.nudge_clip_ai_trim.fn(state, "end_more")
    assert _stretch(state) == (1.0, 4.0)
    panel = state.clip_ai_trim_panel
    assert panel["label"] == vm.TRIM_LABEL
    assert panel["free"] == vm.trim_free(10)
    assert "Recortar es gratis" in panel["free"] and "1 de tus 10 cambios de hoy" in panel["free"]
    # the number is the server's cap, not a fixed 10
    assert "1 de tus 7 cambios de hoy" in vm.trim_free(7)
    assert panel["use"] == "Usas 3 s de los 6 s que se crearon"
    assert panel["hatch"] == "Lo rayado no se usa"
    # the value beside each pair of buttons
    assert panel["slide_value"].startswith("De ")
    assert (panel["start_value"], panel["end_value"]) == ("0:01", "0:04")


@pytest.mark.usefixtures("trim_on")
def test_a_button_at_its_limit_is_off_with_its_reason_and_does_nothing() -> None:
    state = _created(start=0.0, end=6.0)
    panel = state.clip_ai_trim_panel
    assert panel["slide_back_off"] == vm.TRIM_START_OFF
    assert panel["slide_forward_off"] == vm.TRIM_END_OFF
    # the bars' own limit words, the ones the signed design asks for
    assert vm.TRIM_START_LIMIT == "Aquí empieza lo que se creó"
    assert vm.TRIM_END_LIMIT == "Hasta aquí llega lo que se creó"
    assert panel["end_more_off"] == vm.TRIM_END_OFF
    CreativeState.nudge_clip_ai_trim.fn(state, "slide_back")
    CreativeState.nudge_clip_ai_trim.fn(state, "end_more")
    assert _stretch(state) == (0.0, 6.0)


@pytest.mark.usefixtures("trim_on")
def test_the_minimum_is_one_second() -> None:
    state = _created(start=0.0, end=1.0)
    assert state.clip_ai_trim_panel["end_less_off"] == vm.TRIM_MIN_OFF
    CreativeState.nudge_clip_ai_trim.fn(state, "end_less")
    assert _stretch(state) == (0.0, 1.0)


@pytest.mark.usefixtures("trim_on")
def test_a_part_not_created_keeps_its_old_panel() -> None:
    state = _state()
    _add(state)
    assert state.clip_ai_trim_panel == {} or state.clip_ai_trim_panel["label"] == ""


# -- saving when the owner leaves the part -------------------------------------------------


_REAL_SAVE = CreativeState.save_clip_ai_trims
_MARK = "save_clip_ai_trims-event"


class _Saves:
    """What the screen asked the server for (`calls`, one per `trim_part`) and what its events
    carried (`sent`, the list each `save_clip_ai_trims` was given)."""

    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []
        self.sent: list[list[dict[str, Any]]] = []
        self.outcome: Any = creative_provider.TrimOutcome()
        self.error: Exception | None = None

    def run(self, state: CreativeState) -> Any:
        """The last event the screen sent, run as the background worker would."""
        return asyncio.run(_REAL_SAVE.fn(state, self.sent[-1]))


@pytest.fixture
def saved(monkeypatch: pytest.MonkeyPatch) -> _Saves:
    box = _Saves()

    def trim(*args: Any) -> Any:
        box.calls.append(args)
        if box.error is not None:
            raise box.error
        return box.outcome

    def send(saves: list[dict[str, Any]]) -> str:
        box.sent.append(saves)
        return _MARK

    monkeypatch.setattr(CreativeState, "_session_ids", lambda self: _ids())
    monkeypatch.setattr(CreativeState, "save_clip_ai_trims", send)
    monkeypatch.setattr(creative_state, "trim_clip_ai_part", trim)
    return box


async def _ids() -> tuple[UUID, UUID, UUID]:
    return _TENANT, UUID(int=3), _USER


@pytest.mark.usefixtures("trim_on")
def test_several_adjustments_are_one_call_when_the_owner_leaves_the_part(
    saved: _Saves,
) -> None:
    state = _created()
    for action in ("slide_forward", "start_more", "end_less", "end_less"):
        CreativeState.nudge_clip_ai_trim.fn(state, action)
    assert saved.calls == []  # nothing is asked of the server at each step
    assert state._clip_ai_trim_events() == [_MARK]
    saved.run(state)
    assert len(saved.calls) == 1
    tenant, user, clip, part, start, end = saved.calls[0]
    assert (tenant, user, clip, part) == (_TENANT, _USER, _CLIP, _PART)
    assert (start, end) == _stretch(state) == (1.0, 4.5)
    # saved: leaving again asks nothing
    assert state._clip_ai_trim_events() == []
    assert state._clip_ai_trim_saving == []


@pytest.mark.usefixtures("trim_on")
def test_two_exits_in_a_row_make_one_call(saved: _Saves) -> None:
    state = _created()
    CreativeState.nudge_clip_ai_trim.fn(state, "end_less")
    # «Siguiente» and then the editor's «‹» before the first save ran: the part is in flight
    assert state._clip_ai_trim_events() == [_MARK]
    assert state._clip_ai_trim_events() == []
    assert len(saved.sent) == 1
    saved.run(state)
    assert len(saved.calls) == 1
    assert state._clip_ai_trim_saving == []  # the way is open again


@pytest.mark.usefixtures("trim_on")
def test_a_stretch_given_back_to_the_served_one_saves_nothing(saved: _Saves) -> None:
    state = _created()
    CreativeState.nudge_clip_ai_trim.fn(state, "slide_forward")
    CreativeState.nudge_clip_ai_trim.fn(state, "slide_back")
    assert state._clip_ai_trim_events() == []
    assert saved.sent == [] and saved.calls == []


@pytest.mark.usefixtures("trim_on")
def test_leaving_by_choosing_another_block_saves_it(saved: _Saves) -> None:
    state = _created()
    CreativeState.nudge_clip_ai_trim.fn(state, "end_less")
    other = [str(i["id"]) for i in state._clip_tl_media() if i["kind"] != "ai"][0]
    assert _MARK in list(state._clip_choose(other))
    assert len(saved.sent) == 1


@pytest.mark.usefixtures("trim_on")
def test_leaving_the_editor_or_the_step_saves_what_was_taken_when_he_left(
    saved: _Saves,
) -> None:
    # the editor's «‹»
    state = _created()
    CreativeState.nudge_clip_ai_trim.fn(state, "end_less")
    events = CreativeState.exit_create.fn(state)
    assert _MARK in (events if isinstance(events, list) else [events])
    # the screen is somewhere else when the save runs: the Clip, part and stretch were taken
    # in the event that left, never read afterwards
    (item,) = saved.sent[-1]
    assert (item["clip_id"], item["part_id"]) == (str(_CLIP), str(_PART))
    assert (item["start"], item["end"]) == (0.0, 4.5)
    state.clip_ai_parts = []
    state._clip_ai_made_clip = ""
    saved.run(state)
    assert saved.calls == [(_TENANT, _USER, _CLIP, _PART, 0.0, 4.5)]

    # the step changes («Siguiente» / «Atrás» / the step bar)
    other = _created()
    CreativeState.nudge_clip_ai_trim.fn(other, "slide_forward")
    moved = other._clip_general_leave_step("next-step", old=0)
    assert _MARK in moved and "next-step" in moved
    assert len(saved.sent) == 2


@pytest.mark.usefixtures("trim_on")
def test_a_failure_nobody_expected_gives_the_stretch_back_and_says_so(saved: _Saves) -> None:
    saved.error = RuntimeError("the database went away")
    state = _created()
    block = _block(state)
    CreativeState.nudge_clip_ai_trim.fn(state, "end_less")
    state._clip_ai_trim_events()
    toasts = saved.run(state)
    assert _stretch(state) == (0.0, 5.0)  # what the server has
    text = creative_provider.TRIM_UNSAVED_TEXT
    assert state.clip_ai_trim_says[block] == text
    assert state.clip_ai_trim_alert == f"Parte con IA 1: {text}"
    assert toasts and len(toasts) == 1  # said where he is, whatever step it is
    assert state._clip_ai_trim_saving == []  # and the way is open again


@pytest.mark.usefixtures("trim_on")
def test_a_clip_that_moved_meanwhile_is_read_again_instead_of_given_back(
    saved: _Saves, monkeypatch: pytest.MonkeyPatch
) -> None:
    saved.outcome = creative_provider.TrimOutcome("Tu video cambió mientras tanto.", "clip_moved")
    reads: list[Any] = []

    def again(tenant: UUID, clip: UUID) -> Any:
        reads.append((tenant, clip))
        return _made(start=1.0, end=3.0)

    monkeypatch.setattr(creative_state, "clip_ai_parts_read", again)
    state = _created()
    CreativeState.nudge_clip_ai_trim.fn(state, "end_less")
    state._clip_ai_trim_events()
    saved.run(state)
    assert reads == [(_TENANT, _CLIP)]
    assert _stretch(state) == (1.0, 3.0)  # what the server has now, not our guess
    assert state.clip_ai_trim_alert == "Parte con IA 1: Tu video cambió mientras tanto."


@pytest.mark.usefixtures("trim_on")
def test_the_days_changes_spent_turn_the_buttons_off_and_say_so_naming_the_part(
    saved: _Saves,
) -> None:
    saved.outcome = creative_provider.TrimOutcome(
        creative_provider.TRIM_CAP_TEXT.format(cap=10), creative_provider.TRIM_CAP
    )
    state = _created()
    CreativeState.nudge_clip_ai_trim.fn(state, "end_less")
    state._clip_ai_trim_events()
    saved.run(state)
    assert state.clip_ai_trim_alert.startswith("Parte con IA 1: Ya usaste los 10 cambios de hoy")
    assert "la parte volvió a como estaba" in state.clip_ai_trim_alert
    panel = state.clip_ai_trim_panel
    off = [k for k in panel if k.endswith("_off")]
    assert len(off) == 6 and all(panel[k] == vm.TRIM_SPENT_OFF for k in off)
    before = _stretch(state)
    CreativeState.nudge_clip_ai_trim.fn(state, "slide_forward")  # off: does nothing
    assert _stretch(state) == before


@pytest.mark.parametrize(
    ("refusal", "text", "code"),
    [
        (
            ClipAiPartsRefused("clip_busy", "Tu video se está creando."),
            "Tu video se está creando.",
            "other",
        ),
        (
            ClipAiPartsRefused("clip_moved", "Tu video cambió mientras tanto."),
            "Tu video cambió mientras tanto.",
            "clip_moved",
        ),
        (
            PartChangeRefused("Esta parte se está creando: espera a que termine."),
            "Esta parte se está creando: espera a que termine.",
            "other",
        ),
        (
            LocalDailyCapReached(used=10, cap=10),
            "Ya usaste los 10 cambios de hoy: la parte volvió a como estaba. "
            "Mañana podrás recortar de nuevo.",
            "cap",
        ),
        (UnknownDraft("x"), creative_provider.TRIM_UNSAVED_TEXT, "other"),
    ],
    ids=["clip-busy", "clip-moved", "part-being-made", "ten-changes-used", "unknown"],
)
def test_the_provider_gives_each_refusal_in_the_owners_words(
    monkeypatch: pytest.MonkeyPatch, refusal: Exception, text: str, code: str
) -> None:
    class Actions:
        def trim_part(self, **_kw: Any) -> None:
            raise refusal

    monkeypatch.setattr(creative_provider, "clip_ai_part_actions", lambda: Actions())
    said = creative_provider.trim_clip_ai_part(_TENANT, _USER, _CLIP, _PART, 0.0, 4.0)
    assert (said.text, said.code) == (text, code)
    assert "la parte volvió a como estaba" in creative_provider.TRIM_UNSAVED_TEXT


def test_the_provider_says_nothing_when_it_saved(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    class Actions:
        def trim_part(self, **kw: Any) -> None:
            seen.update(kw)

    monkeypatch.setattr(creative_provider, "clip_ai_part_actions", lambda: Actions())
    said = creative_provider.trim_clip_ai_part(_TENANT, _USER, _CLIP, _PART, 0.5, 4.0)
    assert (said.text, said.code) == ("", "")
    assert (seen["start_s"], seen["end_s"], seen["part_id"]) == (0.5, 4.0, _PART)


@pytest.mark.usefixtures("trim_on")
@pytest.mark.parametrize(
    "why", ["Tu video se está creando.", "Esta parte se está creando.", "Otro motivo."]
)
def test_a_refusal_gives_back_the_served_stretch_and_says_why(saved: _Saves, why: str) -> None:
    saved.outcome = creative_provider.TrimOutcome(why, "other")
    state = _created()
    block = _block(state)
    CreativeState.nudge_clip_ai_trim.fn(state, "end_less")
    CreativeState.nudge_clip_ai_trim.fn(state, "slide_forward")
    assert _stretch(state) != (0.0, 5.0)
    state._clip_ai_trim_events()
    saved.run(state)
    assert _stretch(state) == (0.0, 5.0)  # what the server has
    assert state.clip_ai_trim_says[block] == why
    assert state.clip_ai_trim_panel["says"] == why
    assert state.clip_edit_notice == state.clip_ai_trim_alert == f"Parte con IA 1: {why}"
    # the block lasts what it plays again
    (item,) = [i for i in state._clip_tl_media() if i["kind"] == "ai"]
    assert float(item["src_end"]) == 5.0  # type: ignore[arg-type]


def _saves(events: Any) -> list[Any]:
    return [e for e in events if e == _MARK]


@pytest.mark.usefixtures("trim_on")
@pytest.mark.parametrize("route", ["listo", "escape", "address"])
def test_closing_the_panel_saves_the_trim_once_and_only_if_it_changed(
    route: str, saved: _Saves
) -> None:
    def close(state: CreativeState) -> list[Any]:
        if route == "listo":
            return list(CreativeState.done_clip_block.fn(state))
        if route == "escape":
            block = state.clip_edit_block
            return list(CreativeState.clip_block_key.fn(state, block, "", "Escape"))
        # «atrás»: the address comes back without `?bloque=`
        return list(CreativeState.reconcile_reel_editor_route.fn(state, ""))

    unchanged = _created()
    assert _saves(close(unchanged)) == []
    assert unchanged.clip_edit_block == ""

    state = _created()
    for action in ("slide_forward", "end_less", "end_less"):
        CreativeState.nudge_clip_ai_trim.fn(state, action)
    assert len(_saves(close(state))) == 1  # one call, however many adjustments
    assert state.clip_edit_block == ""


@pytest.mark.usefixtures("trim_on")
def test_a_clip_that_moved_drops_the_rest_of_the_queue_and_never_undoes_the_new_state(
    saved: _Saves, monkeypatch: pytest.MonkeyPatch
) -> None:
    saved.outcome = creative_provider.TrimOutcome("Tu video cambió mientras tanto.", "clip_moved")
    state = _state()
    first, second = _add(state), _add(state, 2.0)
    parts = (
        ClipAiPartRead(str(_PART), 0, "to_review", 6.0, 0.0, 5.0),
        ClipAiPartRead(str(UUID(int=9)), 1, "to_review", 6.0, 0.0, 5.0),
    )
    state._clip_ai_apply_made(str(_CLIP), parts)
    # the server's new state, as read again: the second part now plays 1.0 to 4.0
    newer = (parts[0], ClipAiPartRead(str(UUID(int=9)), 1, "to_review", 6.0, 1.0, 4.0))
    monkeypatch.setattr(creative_state, "clip_ai_parts_read", lambda *_a: newer)
    for block in (first, second):
        state.clip_edit_block = block
        CreativeState.nudge_clip_ai_trim.fn(state, "end_less")
    assert len(state._clip_ai_trim_events()) == 1 and len(saved.sent[-1]) == 2
    saved.run(state)
    assert len(saved.calls) == 1  # the first answered `clip_moved`: the second is not asked
    assert [(p["trim_start"], p["trim_end"]) for p in state.clip_ai_parts] == [
        (0.0, 5.0),
        (1.0, 4.0),
    ]
    assert [(p["served_start"], p["served_end"]) for p in state.clip_ai_parts] == [
        (0.0, 5.0),
        (1.0, 4.0),
    ]
    assert state._clip_ai_trim_events() == []  # nothing dirty: no change of the day is spent
    assert state._clip_ai_trim_saving == []


@pytest.mark.usefixtures("trim_on")
def test_with_the_days_changes_spent_exits_ask_nothing_until_the_parts_are_read_again(
    saved: _Saves,
) -> None:
    saved.outcome = creative_provider.TrimOutcome(
        creative_provider.TRIM_CAP_TEXT.format(cap=10), creative_provider.TRIM_CAP
    )
    state = _created()
    CreativeState.nudge_clip_ai_trim.fn(state, "end_less")
    state._clip_ai_trim_events()
    saved.run(state)
    assert state._clip_ai_trim_spent and state.clip_ai_trim_alert
    # he trims again on the track: the old refusal goes, and leaving asks nothing
    state._clip_ai_handle(_block(state), "end", 4.0)
    assert state.clip_ai_trim_alert == ""
    assert state._clip_ai_trim_events() == []
    assert len(saved.sent) == 1
    # the parts read again (a new day): the buttons come back
    state._clip_ai_apply_made(str(_CLIP), _made())
    assert not state._clip_ai_trim_spent
    assert state.clip_ai_trim_panel["end_less_off"] == ""


# -- reading is only reading ----------------------------------------------------------------


def test_reading_the_parts_of_a_clip_never_locks_or_writes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With the switch on, the Clip is read through the tenant's own session, plainly:
    `get_draft` takes a row lock (and may write a snapshot) and is never used for a read."""
    from qualify_api.creative import clip_ai_parts as store_module

    monkeypatch.setenv(contract_ai.CLIP_AI_PARTS_SWITCH, "on")
    seen: dict[str, Any] = {}

    class Clip:
        status = "generated"
        parent_draft_id = None
        brief_id = None  # m-25367033: the read also looks up where each part plays

    class Session:
        def get(self, model: Any, key: Any, **kw: Any) -> Any:
            seen.update(model=model, key=key, kw=kw)
            return Clip()

    class Door:
        def __init__(self, tenant: UUID) -> None:
            seen["tenant"] = tenant

        def __enter__(self) -> Session:
            return Session()

        def __exit__(self, *_a: Any) -> None:
            return None

    class Store:
        def parts_of(self, **_kw: Any) -> list[Any]:
            return []

    def never() -> Any:
        raise AssertionError("the content service (get_draft locks the row) is not a read")

    monkeypatch.setattr(creative_provider, "tenant_session", Door)
    monkeypatch.setattr(creative_provider, "production_content_service", never)
    monkeypatch.setattr(store_module, "PostgresAiPartsStore", Store)
    assert creative_provider.clip_ai_parts_read(_TENANT, _CLIP) == ()
    assert seen["tenant"] == _TENANT and seen["key"] == _CLIP
    assert seen["kw"] == {}  # no `with_for_update`


@pytest.mark.usefixtures("trim_on")
def test_a_new_clip_forgets_the_made_one() -> None:
    state = _created()
    assert state._clip_ai_made_clip == str(_CLIP)
    state._reset_clip_editor()
    assert state._clip_ai_made_clip == "" and state.clip_ai_parts == []
    assert state._clip_ai_trim_events() == []


# -- what the bars say to a screen reader ---------------------------------------------------


def test_the_bars_of_a_created_part_sit_at_a_second_of_what_was_made() -> None:
    fields = vm.trim_handle_fields(2, 1.0, 3.0, 6.0, clip_seconds=5.0)
    # the end bar: now the second it ends at, between 1 s after the start and what was made
    assert (fields["end_now"], fields["end_min"], fields["end_max"]) == ("3", "2", "6")
    # the start bar: the second it begins at, between the start of what was made and 1 s
    # before the end
    assert (fields["start_now"], fields["start_min"], fields["start_max"]) == ("1", "0", "2")
    assert fields["start_value"] == "Empieza en 0:01 de lo creado"
    assert fields["end_value"] == "Termina en 0:03 de lo creado"
    data = json.loads(fields["secs_data"])
    # what the script moves is how long the part plays, between 1 s and the most each allows
    assert data["len"]["end"] == {"now": 2.0, "min": 1.0, "max": 5.0}
    assert data["len"]["start"] == {"now": 2.0, "min": 1.0, "max": 3.0}
    assert fields["start_handle"] == "Dónde empieza lo que usas de la parte con IA 2"


def _chooser(node: Any) -> str:
    """The condition, in the panel's render tree, that picks the trim over the seconds."""
    if isinstance(node, dict):
        if "cond_state" in node:
            yes, no = str(node["true_value"]), str(node["false_value"])
            if "data-ai-trim" in yes and "data-ai-trim" not in no and "step_clip_ai_seconds" in no:
                return str(node["cond_state"])
        node = list(node.values())
    if isinstance(node, list):
        return next((found for found in map(_chooser, node) if found), "")
    return ""


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_a_part_not_created_shows_its_seconds_and_no_trim_in_the_browser() -> None:
    """The panel of a part not created is {}: what the browser makes of the condition."""
    condition = _chooser(clip_editor_view._ai_part().render())
    read = re.sub(r"\breflex___[\w.]+clip_ai_trim_panel_rx_state_", "panel", condition)
    assert "panel" in read
    script = (
        "const isTrue = (v) => !!v; const shown = (panel) => !!(" + read + ");"
        "console.log(JSON.stringify([shown({}), shown({label: ''}), shown({label: 'x'})]));"
    )
    out = subprocess.run(
        [shutil.which("node"), "-e", script], capture_output=True, text=True, timeout=30, check=True
    )
    assert json.loads(out.stdout) == [False, False, True]


def test_the_panel_rows_keep_their_buttons_inside_a_narrow_panel() -> None:
    """m-25026640: the CSS shared by every «Correr» / «Empieza» / «Termina» and «Desde» row."""
    css = (Path(__file__).parent.parent / "assets" / "qualify-creative.css").read_text("utf-8")
    rule = css.split(".q-tl-panel__row {", 1)[1].split("}", 1)[0]
    # narrow first: two equal columns that may shrink, so a button never pushes past the panel
    assert "display: grid" in rule and "repeat(2, minmax(0, 1fr))" in rule
    assert "@container q-tl-panel (min-width: 24rem)" in css
    assert "container: q-tl-panel / inline-size" in css
    assert ".q-tl-panel__label { min-width" not in css
    assert ".q-made-trim .q-tl-panel__row" not in css
