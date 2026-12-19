"""m-25205615 (D9, PR 2): trimming an AI part already created — the words and rules
(`ai_block_vm`), the screen's state (`CreativeState`: the block lasts what it plays, the bars,
the panel's buttons, saving when the owner leaves the part) and the provider's wrapper over
`ClipAiPartActions.trim_part`. Offline: `.fn` handlers on a standalone state, the provider
mocked, nothing is read from a database or paid."""

from __future__ import annotations

import asyncio
from typing import Any
from uuid import UUID

import pytest
from qualify_api.creative.clip_ai_parts import ClipAiPartsRefused
from qualify_api.creative.local_cap import LocalDailyCapReached
from qualify_api.creative.parts import PartChangeRefused
from qualify_api.creative.service import UnknownDraft
from qualify_api.creative.video_pipeline import ai_parts as contract_ai

from . import ai_block_vm as vm
from . import clip_editor_vm, creative_provider, creative_state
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
    CreativeState.drop_clip_block.fn  # noqa: B018 — the drop's handler exists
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
    assert panel["free"] == vm.TRIM_FREE
    assert "Recortar es gratis" in panel["free"] and "1 de tus 10 cambios de hoy" in panel["free"]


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


@pytest.fixture
def saved(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, ...]]:
    calls: list[tuple[Any, ...]] = []
    monkeypatch.setattr(
        CreativeState,
        "_session_ids",
        lambda self: _ids(),
    )
    monkeypatch.setattr(creative_state, "trim_clip_ai_part", lambda *a: calls.append(a) or "")
    return calls


async def _ids() -> tuple[UUID, UUID, UUID]:
    return _TENANT, UUID(int=3), _USER


@pytest.mark.usefixtures("trim_on")
def test_several_adjustments_are_one_call_when_the_owner_leaves_the_part(
    saved: list[tuple[Any, ...]],
) -> None:
    state = _created()
    block = _block(state)
    for action in ("slide_forward", "start_more", "end_less", "end_less"):
        CreativeState.nudge_clip_ai_trim.fn(state, action)
    assert saved == []  # nothing is asked of the server at each step
    assert len(state._clip_ai_trim_events()) == 1
    asyncio.run(CreativeState.save_clip_ai_trim.fn(state, block))
    assert len(saved) == 1
    tenant, user, clip, part, start, end = saved[0]
    assert (tenant, user, clip, part) == (_TENANT, _USER, _CLIP, _PART)
    assert (start, end) == _stretch(state) == (1.0, 4.5)
    # saved: leaving again asks nothing
    assert state._clip_ai_trim_events() == []
    asyncio.run(CreativeState.save_clip_ai_trim.fn(state, block))
    assert len(saved) == 1


@pytest.mark.usefixtures("trim_on")
def test_a_stretch_given_back_to_the_served_one_saves_nothing(
    saved: list[tuple[Any, ...]],
) -> None:
    state = _created()
    CreativeState.nudge_clip_ai_trim.fn(state, "slide_forward")
    CreativeState.nudge_clip_ai_trim.fn(state, "slide_back")
    assert state._clip_ai_trim_events() == []
    asyncio.run(CreativeState.save_clip_ai_trim.fn(state, _block(state)))
    assert saved == []


@pytest.mark.usefixtures("trim_on")
def test_leaving_by_choosing_another_block_saves_it(saved: list[tuple[Any, ...]]) -> None:
    state = _created()
    CreativeState.nudge_clip_ai_trim.fn(state, "end_less")
    other = [str(i["id"]) for i in state._clip_tl_media() if i["kind"] != "ai"][0]
    events = list(state._clip_choose(other))
    assert any("save_clip_ai_trim" in str(e) for e in events)
    # the exit of the editor saves it too
    assert len(state._clip_ai_trim_events()) == 1


@pytest.mark.parametrize(
    ("refusal", "text"),
    [
        (
            ClipAiPartsRefused("clip_busy", "Tu video se está creando."),
            "Tu video se está creando.",
        ),
        (
            PartChangeRefused("Esta parte se está creando: espera a que termine."),
            "Esta parte se está creando: espera a que termine.",
        ),
        (LocalDailyCapReached(used=10, cap=10), None),
        (UnknownDraft("x"), creative_provider.TRIM_UNSAVED_TEXT),
    ],
    ids=["clip-busy", "part-being-made", "ten-changes-used", "unknown"],
)
def test_the_provider_gives_each_refusal_in_the_owners_words(
    monkeypatch: pytest.MonkeyPatch, refusal: Exception, text: str | None
) -> None:
    class Actions:
        def trim_part(self, **_kw: Any) -> None:
            raise refusal

    monkeypatch.setattr(creative_provider, "clip_ai_part_actions", lambda: Actions())
    said = creative_provider.trim_clip_ai_part(_TENANT, _USER, _CLIP, _PART, 0.0, 4.0)
    assert said == (text if text is not None else said)
    assert said
    if text is None:
        assert "10" in said and "cambios de hoy" in said


def test_the_provider_says_nothing_when_it_saved(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    class Actions:
        def trim_part(self, **kw: Any) -> None:
            seen.update(kw)

    monkeypatch.setattr(creative_provider, "clip_ai_part_actions", lambda: Actions())
    assert creative_provider.trim_clip_ai_part(_TENANT, _USER, _CLIP, _PART, 0.5, 4.0) == ""
    assert (seen["start_s"], seen["end_s"], seen["part_id"]) == (0.5, 4.0, _PART)


@pytest.mark.usefixtures("trim_on")
@pytest.mark.parametrize(
    "why", ["Tu video se está creando.", "Esta parte se está creando.", "Ya usaste los 10 cambios"]
)
def test_a_refusal_gives_back_the_served_stretch_and_says_why(
    monkeypatch: pytest.MonkeyPatch, why: str
) -> None:
    monkeypatch.setattr(CreativeState, "_session_ids", lambda self: _ids())
    monkeypatch.setattr(creative_state, "trim_clip_ai_part", lambda *a: why)
    state = _created()
    block = _block(state)
    CreativeState.nudge_clip_ai_trim.fn(state, "end_less")
    CreativeState.nudge_clip_ai_trim.fn(state, "slide_forward")
    assert _stretch(state) != (0.0, 5.0)
    asyncio.run(CreativeState.save_clip_ai_trim.fn(state, block))
    assert _stretch(state) == (0.0, 5.0)  # what the server has
    assert state.clip_ai_trim_says[block] == why
    assert state.clip_ai_trim_panel["says"] == why
    assert state.clip_edit_notice == why
    # the block lasts what it plays again
    (item,) = [i for i in state._clip_tl_media() if i["kind"] == "ai"]
    assert float(item["src_end"]) == 5.0  # type: ignore[arg-type]


def _saves(events: Any) -> list[Any]:
    return [e for e in events if "save_clip_ai_trim" in str(e)]


@pytest.mark.usefixtures("trim_on")
@pytest.mark.parametrize("route", ["listo", "escape", "address"])
def test_closing_the_panel_saves_the_trim_once_and_only_if_it_changed(route: str) -> None:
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
