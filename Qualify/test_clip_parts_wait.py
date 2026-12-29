"""m-25026640 (ED-08b, delivery 1): a Clip waiting for its AI parts — the words
(`clip_parts_wait_vm`), the state (`ClipPartsWaitState`, `.fn` handlers on standalone
states, the provider faked) and the provider over faked reads and `ClipAiPartActions`.
Offline: no vendor, no database."""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import shutil
from datetime import datetime
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from qualify_api.creative import clip_ai_part_actions as server
from qualify_api.creative import service as content_service
from qualify_api.creative.clip_ai_parts import ClipAiPartsRefused
from qualify_api.creative.creations import NotEnoughCreations
from qualify_api.creative.part_actions import PART_NEXT_BEING_MADE_TEXT, PART_SAME_PHOTOS_TEXT
from qualify_api.creative.parts import (
    PART_SCHEDULED_TEXT,
    PartChangeRefused,
    PartsExtendUnavailable,
    PartsOverBudget,
)
from qualify_api.creative.service import PostgresContentRepository, UnknownDraft
from qualify_api.creative.video_pipeline import ai_parts as contract_ai
from qualify_api.creative.video_pipeline.recipe import RecipeRefused
from qualify_creative.schemas import (
    ContentKind,
    PartRef,
    SourceSegment,
    VideoPartPlan,
    ai_part_key,
)

from . import clip_parts_wait_state as st
from . import clip_parts_wait_view as view
from . import clip_parts_wait_vm as vm
from . import creative_provider as provider
from . import creative_state as creative_state_module
from .clip_parts_wait_state import ClipPartsWaitState
from .creative_provider import ClipPartFields, ClipPartsWait, ClipWaitPart
from .creative_state import CreativeState
from .part_progress_state import (
    GENERIC_ERROR_TEXT,
    POLL_MAX_SECONDS,
    POLL_SECONDS,
    POLL_SLOW_SECONDS,
)
from .test_draft_detail_parts import PARENT, _creative, _drain

_TENANT, _USER = UUID(int=101), UUID(int=103)
_CLIP, _OTHER = UUID(int=7), UUID(int=9)
_A, _B, _C = (str(UUID(int=n)) for n in (21, 22, 23))

#: what `parts_view` offers on a part that failed for the vendor
_FAILED = ("retry", "change", "change_mode", "remove")
#: …when the «Sigue a la anterior» after it is being made
_HELD_BEHIND = ("retry", "change", "change_mode")
#: …when its photos were refused
_PHOTOS = ("change", "change_mode", "remove")


def _part(
    part_id: str = _A,
    slot: int = 1,
    state: str = "failed",
    *,
    mode: str = "reference",
    actions: tuple[str, ...] | None = None,
    queued: bool = False,
    own_video: bool = False,
    open_modes: tuple[str, ...] = ("extend",),
) -> ClipWaitPart:
    if actions is None:
        actions = _FAILED if state == "failed" else ()
    return ClipWaitPart(
        part_id,
        slot,
        mode,
        state,
        queued=queued,
        owner_text="No salió por algo." if state == "failed" else "",
        actions=actions,
        own_video=own_video,
        open_modes=open_modes,
    )


def _wait(
    *parts: ClipWaitPart,
    status: str = "drafting",
    waiting: bool = True,
    previews: tuple[int, int, str] | None = (10, 30, "1 de enero"),
    avatar_pending: bool = False,
) -> ClipPartsWait:
    return ClipPartsWait(
        status,
        waiting,
        parts or (_part(), _part(_B, 2, "creating")),
        until=datetime(2026, 12, 26, 15, 40),
        previews=previews,
        avatar_pending=avatar_pending,
    )


# -- the words ------------------------------------------------------------------------------


def test_each_state_has_its_word_and_parts_are_numbered_without_a_gap() -> None:
    rows = vm.rows(
        [
            _part(_C, 4, "ready"),
            _part(_A, 1, "removed"),
            _part(_B, 2, "failed"),
            _part(str(UUID(int=24)), 5, "creating", queued=True),
            _part(str(UUID(int=25)), 6, "creating"),
        ]
    )
    assert [(r.n, r.state, r.word) for r in rows] == [
        (1, "failed", "No salió"),
        (2, "ready", "Lista"),
        (3, "queued", "En fila"),
        (4, "creating", "Creándose"),
    ]
    assert rows[0].name == "Parte con IA 1"
    assert rows[0].detail == "No salió por algo."


def test_the_servers_generic_failure_reads_in_this_screens_words() -> None:
    generic = dataclasses.replace(_part(), owner_text=server.PART_FAILED_TEXT)
    (row,) = vm.rows([generic])
    assert row.detail == "Esta parte no salió. Elige qué hacer con ella."
    (row,) = vm.rows([_part()])
    assert row.detail == "No salió por algo."  # a concrete reason stays


@pytest.mark.parametrize(
    ("pending", "line"),
    [
        (False, "Estamos armando tu video."),
        (True, "Falta un avatar para armar tu video."),
    ],
)
def test_with_the_only_part_removed_the_status_line_is_not_empty(pending: bool, line: str) -> None:
    rows = vm.rows([_part(state="removed")])
    assert rows == [] and vm.status_line(rows, avatar_pending=pending) == line


def test_the_pill_says_it_waits_exactly_when_the_status_line_does(world: _World) -> None:
    world.reads = [_wait(_part(), _part(_B, 2, "creating"))]
    state, _ = _loaded(world)
    assert state.deciding and state.status_line.startswith("Falta que decidas")
    for read in (
        _wait(_part(state="creating")),
        _wait(_part(state="ready")),
        _wait(_part(state="removed")),
        _wait(_part(actions=()), _part(_B, 2, "creating")),  # no longer waited for
    ):
        world.reads = [read]
        state, _ = _loaded(world)
        assert not state.deciding and state.status_line
        assert not state.status_line.startswith("Falta que decidas")


def test_the_pill_is_only_the_listed_clips() -> None:
    from . import creative_pages

    pill = str(creative_pages._detail_status().render())
    # anything but a Clip, and a Clip the list is not shown for (the switch off: the read
    # is None, so `shown` stays False), keeps the piece's own pill
    assert '"clip"' in pill and "shown" in pill and "is_drafting" in pill
    # the warning pill, without the generation spinner of its own
    assert "Espera tu decisi" in pill and "deciding" in pill


def test_with_the_switch_off_the_pill_and_the_screen_stay_as_they_were(
    world: _World,
) -> None:
    world.reads = [None]  # what the provider reads with the switch off
    state, _ = _loaded(world)
    assert not state.shown and not state.deciding


def test_the_buttons_are_the_servers_actions_with_their_names() -> None:
    (row,) = vm.rows([_part(actions=("retry", "make_new", "change_mode", "remove"))])
    assert [(b.action, b.spends) for b in row.buttons] == [
        ("retry", True),
        ("make_new", True),
        ("change_mode", False),
        ("remove", False),
    ]
    assert [b.aria_label for b in row.buttons] == [
        "Intentar de nuevo la parte con IA 1",
        "Hacerla nueva: parte con IA 1",
        "¿Cómo la hacemos? Parte con IA 1",
        "Quitar la parte con IA 1",
    ]


@pytest.mark.parametrize(
    ("actions", "open_modes", "offered"),
    [
        (_FAILED, ("extend",), True),
        (_FAILED, (), False),
        (("make_new", "change_mode", "remove"), ("reference",), False),  # «Hacerla nueva»
        (("make_new", "change_mode", "remove"), ("reference", "extend"), True),
        (("change_mode", "remove"), (), True),  # the own video: nothing else remakes it
    ],
)
def test_how_we_make_it_only_with_another_way_to_offer(
    actions: tuple[str, ...], open_modes: tuple[str, ...], offered: bool
) -> None:
    (row,) = vm.rows([_part(actions=actions, open_modes=open_modes)])
    assert ("change_mode" in [b.action for b in row.buttons]) is offered


def test_a_part_that_follows_waits_and_is_held_behind_a_failed_one() -> None:
    rows = vm.rows(
        [_part(state="creating"), _part(_B, 2, "creating", mode="extend")],
    )
    assert (rows[1].state, rows[1].detail) == ("queued", "Se crea cuando esté la parte con IA 1.")
    rows = vm.rows(
        [
            _part(actions=_HELD_BEHIND),
            _part(_B, 2, "creating", mode="extend"),
            _part(_C, 3, "creating", mode="extend"),
        ]
    )
    held = "Espera a que decidas qué hacer con la parte con IA 1."
    assert [(r.word, r.detail) for r in rows[1:]] == [("En espera", held)] * 2
    assert not vm.making(rows) and vm.waits_for_owner(rows, avatar_pending=False)
    assert rows[0].remove_note == (
        "No puedes quitarla porque la parte con IA 2 empieza donde termina esta."
    )


def test_a_part_that_continues_the_own_video_does_not_follow_the_one_before() -> None:
    rows = vm.rows(
        [
            _part(actions=_HELD_BEHIND),
            _part(_B, 2, "creating", mode="extend", own_video=True),
        ]
    )
    assert (rows[1].word, rows[1].detail) == ("Creándose", "")
    assert vm.making(rows) and not vm.waits_for_owner(rows, avatar_pending=False)
    assert rows[0].remove_note == ""  # it would not be true
    (first, _) = vm.rows([_part(), _part(_B, 2, "ready", mode="extend", own_video=True)])
    assert first.remove_confirm == ""


_ASKS = {
    "creating": (
        "¿Quitar la parte con IA 1? La parte con IA 2 iba a continuarla. Si quitas esta, la "
        "crearemos por separado, así que puede notarse el cambio entre escenas. No usa otra "
        "vista previa.",
        "Quitaste la parte con IA 1. Estamos creando la siguiente.",
    ),
    "failed": (
        "¿Quitar la parte con IA 1? La parte con IA 2 tampoco salió. Si quitas esta, podrás "
        "crearla por separado; usa 1 vista previa.",
        "Quitaste la parte con IA 1. Tu video sigue sin ella.",
    ),
    "ready": ("", "Quitaste la parte con IA 1. Tu video sigue sin ella."),
}


@pytest.mark.parametrize("follower", ["creating", "failed", "ready"])
def test_the_question_before_removing_depends_on_the_next_part(follower: str) -> None:
    first = vm.rows([_part(), _part(_B, 2, follower, mode="extend")])[0]
    assert (first.remove_confirm, first.removed_says) == _ASKS[follower]
    assert first.remove_note == ""  # «Quitar» is offered
    # nothing that continues it: no question
    for other in (
        _part(_B, 2, follower),
        _part(_B, 2, follower, mode="extend", own_video=True),
    ):
        row = vm.rows([_part(), other])[0]
        assert (row.remove_confirm, row.removed_says) == ("", _ASKS["ready"][1])


def test_a_failed_part_the_clip_no_longer_waits_for_is_not_a_decision() -> None:
    rows = vm.rows([_part(actions=()), _part(_B, 2, "creating")])
    assert [(r.n, r.part_id) for r in rows] == [(1, _B)]
    assert vm.status_line(rows) == "Creando tus partes con IA: van 0 de 1"
    assert not vm.waits_for_owner(rows, avatar_pending=False)


def test_the_status_line() -> None:
    ready = [_part(_A, 1, "ready"), _part(_B, 2, "ready")]
    assert vm.status_line(vm.rows([_part(), _part(_B, 2, "ready")])) == (
        "Falta que decidas qué hacer con una parte con IA"
    )
    assert vm.status_line(vm.rows([_part(), _part(_B, 2)])) == (
        "Falta que decidas qué hacer con 2 partes con IA"
    )
    creating = vm.rows([*ready, _part(_C, 3, "creating"), _part(str(UUID(int=24)), 4, "creating")])
    assert vm.status_line(creating) == "Creando tus partes con IA: van 2 de 4"
    assert vm.status_line(vm.rows(ready[:1])) == (
        "Tu parte con IA está creada. Estamos armando tu video."
    )
    assert vm.status_line(vm.rows(ready)) == (
        "Tus 2 partes con IA están creadas. Estamos armando tu video."
    )
    pending = vm.status_line(vm.rows(ready), avatar_pending=True)
    assert "Falta un avatar" in pending and "armando" not in pending


def test_announcement_is_silent_at_first_then_says_the_change() -> None:
    before = vm.rows([_part(state="creating"), _part(_B, 2, "creating")])
    assert vm.announcement({}, before) == ""
    states = {r.part_id: r.state for r in before}
    after = vm.rows([_part(), _part(_B, 2, "creating")])
    assert vm.announcement(states, after) == "La parte con IA 1 no salió."
    done = vm.rows([_part(state="ready"), _part(_B, 2, "ready")])
    assert vm.announcement(states, done) == "Las 2 partes con IA están creadas."
    assert "avatar" in vm.announcement(states, done, avatar_pending=True)


def test_cost_and_balance() -> None:
    assert vm.cost_line((10, 30, "")) == ("Usa 1 vista previa. Te quedan 10.", False)
    assert vm.cost_line((1, 30, "")) == ("Usa 1 vista previa. Te queda 1.", False)
    text, out = vm.cost_line((0, 30, "1 de enero"))
    assert out and "1 de enero" in text
    assert vm.cost_line(None) == ("Usa 1 vista previa. Las demás partes no cambian.", False)


def test_until_line_says_what_happens_then() -> None:
    when = datetime(2026, 12, 26, 15, 40)
    assert vm.until_line(when, added=False) == (
        "Elige antes del sábado 26 de diciembre a las 3:40 p. m. Si no, este video se "
        "descarta y te devolvemos sus vistas previas."
    )
    assert vm.until_line(when, added=True).endswith(
        "Si no, tu video queda como estaba, sin esa parte."
    )
    assert vm.until_line(None, added=False) == ""


def _reason(selected: list[str], initial: list[str], **over: Any) -> str:
    given: dict[str, Any] = {
        "choices": ["a", "b"],
        "all_keys": initial,
        "retry_offered": False,
        "remove_offered": True,
    } | over
    return vm.change_reason("x", selected, initial, **given)


def test_change_needs_other_photos_when_retry_is_not_offered() -> None:
    assert _reason(["a"], ["a"]) == PART_SAME_PHOTOS_TEXT
    assert _reason(["b"], ["a"]) == ""
    assert _reason(["a"], ["a"], retry_offered=True) == ""
    # a text-only part can add a photo, but has to
    assert _reason([], [], all_keys=[]) == PART_SAME_PHOTOS_TEXT
    assert _reason(["a"], [], all_keys=[]) == ""


@pytest.mark.parametrize(
    ("initial", "all_keys", "choices"),
    [
        (["a"], ["a"], ["a"]),  # the only photo of the product
        ([], ["place"], ["a"]),  # the refused photo is not of the product
    ],
)
def test_a_refused_photo_with_no_other_to_choose_says_what_to_do(
    initial: list[str], all_keys: list[str], choices: list[str]
) -> None:
    given = {"all_keys": all_keys, "choices": choices}
    # the only product photo is solved by uploading another one; a photo that is not of
    # the product is not
    said = (
        "Con esta foto no saldría. Sube otra foto, o quita esta parte para seguir con tu video."
        if initial
        else "Esta parte no salió por una foto que no es de tu producto, y aquí no puedes "
        "cambiarla. Quita la parte para seguir con tu video."
    )
    assert _reason(initial, initial, **given) == said
    assert _reason(initial, initial, remove_offered=False, **given).endswith(
        "crea el video de nuevo."
    )
    assert _reason([*initial, "new"], initial, **given) == ("" if initial else said)


# -- the state ------------------------------------------------------------------------------


class _World:
    def __init__(self) -> None:
        self.reads: list[ClipPartsWait | None] = [_wait(_part(), _part(_B, 2, "ready"))]
        self.read_calls: list[tuple[UUID, UUID]] = []
        self.actions: list[tuple[Any, ...]] = []
        self.refusal = ""
        self.on_action: Any = None
        self.on_read: Any = None
        self.draft: Any = SimpleNamespace(draft_id=str(_CLIP), is_drafting=True)
        self.fields = ClipPartFields(
            description="Una mano acerca el vaso.",
            photos=(("t/a.jpg", "/r2media/a"), ("t/b.jpg", "")),
            chosen=("t/a.jpg",),
            all_keys=("t/a.jpg", "t/place.jpg"),
            modes=(
                {"mode": "edit", "label": "E", "help": "h", "reason": "No.", "chosen": ""},
                {"mode": "reference", "label": "N", "help": "h", "reason": "", "chosen": "1"},
                {"mode": "extend", "label": "S", "help": "h", "reason": "", "chosen": ""},
            ),
        )
        self.field_calls: list[tuple[UUID, UUID, UUID]] = []
        self.slept: list[float] = []
        #: the owner leaves after 5 sleeps, so a poll with no end stops
        self.stop_after_5 = True

    def read(self, tenant_id: UUID, clip_id: UUID) -> ClipPartsWait | None:
        self.read_calls.append((tenant_id, clip_id))
        if self.on_read is not None:
            self.on_read()
        return self.reads[0] if len(self.reads) == 1 else self.reads.pop(0)

    def act(self, *args: Any, **kwargs: Any) -> str:
        self.actions.append((*args[3:], kwargs))
        if self.on_action is not None:
            self.on_action()
        return self.refusal

    def open(self, tenant_id: UUID, clip_id: UUID, part_id: UUID) -> ClipPartFields:
        self.field_calls.append((tenant_id, clip_id, part_id))
        return self.fields


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> _World:
    """A clock that only moves when the poll sleeps; after 5 sleeps the screen is left."""
    box = _World()
    now = [0.0]
    screens: list[ClipPartsWaitState] = []

    async def get_state(self: Any, cls: type) -> Any:
        screens.append(self)
        if cls is CreativeState:
            return SimpleNamespace(draft=box.draft)
        return SimpleNamespace(session_tenant_id=str(_TENANT))

    async def sleep(seconds: float) -> None:
        box.slept.append(seconds)
        now[0] += seconds
        assert len(box.slept) < 2000, "the poll never ended"
        if len(box.slept) == 5 and box.stop_after_5:
            ClipPartsWaitState.leave.fn(screens[-1])

    monkeypatch.setattr(ClipPartsWaitState, "get_state", get_state)
    monkeypatch.setattr(st, "clip_parts_wait_read", box.read)
    monkeypatch.setattr(st, "clip_part_action", box.act)
    monkeypatch.setattr(st, "clip_part_fields", box.open)
    monkeypatch.setattr(st, "acting_user_id", lambda _tenant: _USER)
    monkeypatch.setattr(st, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(st.asyncio, "sleep", sleep)
    return box


def _run(handler: Any, state: ClipPartsWaitState, *args: Any) -> list[str]:
    async def run() -> list[Any]:
        return [event async for event in handler.fn(state, *args)]

    return [str(getattr(getattr(e, "fn", e), "__qualname__", e)) for e in asyncio.run(run())]


def _loaded(world: _World) -> tuple[ClipPartsWaitState, list[str]]:
    """Loaded and read once: the screen is then open, with its poll set aside."""
    state = ClipPartsWaitState()

    async def left(_seconds: float) -> None:
        state._token = "set aside"

    sleep, st.asyncio.sleep = st.asyncio.sleep, left
    try:
        events = _run(ClipPartsWaitState.load_for, state, str(_CLIP))
    finally:
        st.asyncio.sleep = sleep
    return state, events


def _polled(world: _World) -> ClipPartsWaitState:
    state = ClipPartsWaitState()
    _run(ClipPartsWaitState.load_for, state, str(_CLIP))
    return state


@pytest.mark.parametrize(
    ("read", "seconds"),
    [
        (_wait(_part(), _part(_B, 2, "ready")), POLL_SLOW_SECONDS),
        (_wait(_part(_A, 1, "ready"), avatar_pending=True), POLL_SLOW_SECONDS),
        (_wait(_part(), _part(_B, 2, "creating")), POLL_SECONDS),
        (
            _wait(
                _part(actions=_HELD_BEHIND),
                _part(_B, 2, "creating", mode="extend", own_video=True),
            ),
            POLL_SECONDS,
        ),
        (_wait(_part(state="ready"), waiting=True), POLL_SECONDS),
    ],
    ids=["decide", "avatar", "one_making", "own_video_making", "assembling"],
)
def test_the_poll_is_slower_while_only_the_owner_can_move_it(
    world: _World, read: ClipPartsWait, seconds: float
) -> None:
    world.reads = [read]
    _polled(world)
    assert world.slept == [seconds] * 5


def test_after_two_hours_the_screen_says_it_stopped_reading(world: _World) -> None:
    world.stop_after_5 = False
    state = _polled(world)
    assert sum(world.slept) > POLL_MAX_SECONDS
    assert state.top_error == vm.STOPPED_READING_TEXT and state.rows


def test_a_recovered_part_is_read_each_minute_up_to_its_limit(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """m-25419940: longer than the usual two hours, and never a fixed notice with no read
    behind: at the limit it is dropped and the reload notice is back."""
    limit = 2 * POLL_MAX_SECONDS
    monkeypatch.setattr(st, "PREVIEW_POLL_MAX_SECONDS", limit)
    world.stop_after_5 = False
    world.reads = [_wait(dataclasses.replace(_part(state="creating"), recovering=True))]
    state = _polled(world)
    assert set(world.slept) == {st.PREVIEW_POLL_SECONDS}
    assert sum(world.slept) > limit
    assert state.top_error == vm.STOPPED_READING_TEXT
    assert state.rows and not state.rows[0].recovering and state.rows[0].detail == ""


def test_an_expired_deadline_reaches_the_detail(world: _World) -> None:
    world.reads = [_wait(_part()), _wait(status="failed", waiting=False)]
    _state, events = _loaded_and_followed(world)
    assert [e for e in events if "load_draft" in e]


def _loaded_and_followed(world: _World) -> tuple[ClipPartsWaitState, list[str]]:
    state = ClipPartsWaitState()
    return state, _followed(_run(ClipPartsWaitState.load_for, state, str(_CLIP)))


def _followed(events: list[str]) -> list[str]:
    """What `load_for` sent after the abort it always starts with."""
    assert "__upload_controllers_q-clip-parts-upload" in events[0]
    return events[1:]


def test_the_poll_goes_on_while_making_and_reads_the_made_video(world: _World) -> None:
    creating = _wait(_part(state="creating"))
    ready = _wait(_part(state="ready"))
    assembling = _wait(_part(state="ready"), waiting=False)
    world.reads = [creating, ready, assembling, _wait(status="generated", waiting=False)]
    state, events = _loaded_and_followed(world)
    assert len(world.read_calls) == 4
    assert [e for e in events if "load_draft" in e]
    assert state.status_line == "Tu parte con IA está creada. Estamos armando tu video."


def test_the_detail_is_not_read_again_if_it_already_moved(world: _World) -> None:
    world.draft = SimpleNamespace(draft_id=str(_CLIP), is_drafting=False)
    world.reads = [_wait(_part(state="creating")), _wait(status="generated", waiting=False)]
    _state, events = _loaded_and_followed(world)
    assert events == []


@pytest.mark.parametrize(
    "read", [None, _wait(_part(state="ready"), waiting=False)], ids=["no_parts", "not_waiting"]
)
def test_a_clip_that_does_not_wait_shows_nothing(world: _World, read: ClipPartsWait | None) -> None:
    world.reads = [read]
    state, events = _loaded_and_followed(world)
    assert not state.shown and state.rows == [] and events == []
    assert len(world.read_calls) == 1


def test_leaving_stops_the_poll_and_nothing_is_written(world: _World) -> None:
    world.reads = [_wait(_part(state="creating"))]
    state = ClipPartsWaitState()
    world.on_read = lambda: ClipPartsWaitState.leave.fn(state)
    assert _followed(_run(ClipPartsWaitState.load_for, state, str(_CLIP))) == []
    assert len(world.read_calls) == 1
    assert not state.shown and state.draft_id == ""


def test_a_late_read_never_lands_on_another_piece(world: _World) -> None:
    state = ClipPartsWaitState()
    world.on_read = lambda: state._reset_screen(str(_OTHER))
    _run(ClipPartsWaitState.load_for, state, str(_CLIP))
    assert state.draft_id == str(_OTHER) and state.rows == []


def test_a_late_action_never_lands_on_another_piece(world: _World) -> None:
    state, _ = _loaded(world)
    world.on_action = lambda: state._reset_screen(str(_OTHER))
    assert _run(ClipPartsWaitState.tap, state, _A, "retry") == []
    assert state.draft_id == str(_OTHER)
    assert state.rows == [] and state.errors == {} and state.busy_part == ""


def _is_reset(state: ClipPartsWaitState) -> bool:
    """As `reset()` left it: nothing of the business, nothing written since."""
    return (state.draft_id, state.rows, state._screen, state._token) == ("", [], "", "")


@pytest.mark.parametrize("during", ["read", "sleep"])
def test_a_reset_stops_the_running_poll(
    world: _World, monkeypatch: pytest.MonkeyPatch, during: str
) -> None:
    """A logout or a business switch resets the state under a poll in flight."""
    world.reads = [_wait(_part(state="creating"))]
    state = ClipPartsWaitState()

    async def reset_while_asleep(_seconds: float) -> None:
        state.reset()

    if during == "read":
        world.on_read = state.reset
    else:
        monkeypatch.setattr(st.asyncio, "sleep", reset_while_asleep)
    assert _followed(_run(ClipPartsWaitState.load_for, state, str(_CLIP))) == []
    assert len(world.read_calls) == 1
    assert _is_reset(state)


def test_a_watch_queued_before_a_reset_reads_and_writes_nothing(world: _World) -> None:
    state, _ = _loaded(world)
    reads = len(world.read_calls)
    state.reset()
    assert _run(ClipPartsWaitState.resume, state) == []
    assert len(world.read_calls) == reads
    assert _is_reset(state)


def test_an_action_from_before_a_reset_never_lands_on_the_same_piece_again(
    world: _World,
) -> None:
    state, _ = _loaded(world)

    def reset_and_open_again() -> None:
        state.reset()
        state._reset_screen(str(_CLIP))

    world.on_action = reset_and_open_again
    assert _run(ClipPartsWaitState.tap, state, _A, "retry") == []
    assert state.draft_id == str(_CLIP)
    assert state.rows == [] and state.busy_part == ""


def test_retry_shows_it_is_working_then_focuses_and_watches_again(world: _World) -> None:
    state, _ = _loaded(world)
    world.reads = [_wait(_part(state="creating"))]
    busy: list[tuple[str, str]] = []
    world.on_action = lambda: busy.append((state.busy_part, state.busy_action))
    events = _run(ClipPartsWaitState.tap, state, _A, "retry")
    assert busy == [(_A, "retry")]
    assert world.actions == [(UUID(_A), "retry", {})]
    assert any("resume" in e for e in events)
    assert any("q-clip-part-" in e for e in events)
    assert state.busy_part == state.busy_action == ""
    assert state.rows[0].state == "creating"
    # the part no longer offers it: a late tap does nothing
    assert _run(ClipPartsWaitState.tap, state, _A, "retry") == []
    assert len(world.actions) == 1


def test_a_second_tap_while_one_runs_does_nothing(world: _World) -> None:
    state, _ = _loaded(world)
    state.busy_part = _A
    assert _run(ClipPartsWaitState.tap, state, _A, "retry") == []
    assert world.actions == []


def test_an_action_the_part_does_not_offer_is_never_run(world: _World) -> None:
    state, _ = _loaded(world)
    assert _run(ClipPartsWaitState.tap, state, _A, "make_new") == []
    assert _run(ClipPartsWaitState.tap, state, _B, "retry") == []
    assert world.actions == []


def test_with_no_previews_left_nothing_is_spent_but_remove_works(world: _World) -> None:
    world.reads = [_wait(_part(), _part(_B, 2, "ready"), previews=(0, 30, "1 de enero"))]
    state, _ = _loaded(world)
    assert state.no_previews and "1 de enero" in state.cost_line
    _run(ClipPartsWaitState.tap, state, _A, "retry")
    assert world.actions == []
    _run(ClipPartsWaitState.tap, state, _A, "change")
    assert state.submit_reason == state.cost_line
    assert _run(ClipPartsWaitState.submit, state) == []
    state.panel_part = ""
    _run(ClipPartsWaitState.tap, state, _A, "remove")
    assert [a[1] for a in world.actions] == ["remove"]


def test_opening_a_panel_spends_nothing_and_change_sends_the_words_and_photos(
    world: _World,
) -> None:
    state, _ = _loaded(world)
    _run(ClipPartsWaitState.tap, state, _A, "change")
    assert world.actions == [] and world.field_calls == [(_TENANT, _CLIP, UUID(_A))]
    assert state.panel_kind == "change" and state.selected == ["t/a.jpg"]
    assert state.photos[0]["label"] == "Foto 1 de tu producto"
    ClipPartsWaitState.set_description.fn(state, "Otra cosa")
    ClipPartsWaitState.toggle_photo.fn(state, "t/b.jpg")
    ClipPartsWaitState.toggle_photo.fn(state, "t/foreign.jpg")
    _run(ClipPartsWaitState.submit, state)
    ((_part_id, action, sent),) = world.actions
    assert action == "change" and sent["description"] == "Otra cosa"
    assert sent["photo_keys"] == ("t/a.jpg", "t/place.jpg", "t/b.jpg")
    assert state.panel_part == ""


def test_the_mode_panel_only_takes_a_way_with_nothing_against_it(world: _World) -> None:
    state, _ = _loaded(world)
    _run(ClipPartsWaitState.tap, state, _A, "change_mode")
    assert state.submit_reason == vm.MODE_NEEDS_CHOICE
    for refused in ("edit", "reference"):
        ClipPartsWaitState.choose_mode.fn(state, refused)
        assert state.chosen_mode == ""
    assert _run(ClipPartsWaitState.submit, state) == []
    ClipPartsWaitState.choose_mode.fn(state, "extend")
    _run(ClipPartsWaitState.submit, state)
    assert world.actions == [(UUID(_A), "change_mode", {"mode": "extend"})]


def test_remove_asks_first_when_the_next_part_follows(world: _World) -> None:
    world.reads = [_wait(_part(), _part(_B, 2, "failed", mode="extend"))]
    state, _ = _loaded(world)
    assert state.free_remove == "Quitar una parte no cuesta nada."
    _run(ClipPartsWaitState.tap, state, _A, "remove")
    assert state.confirming == _A and world.actions == []
    ClipPartsWaitState.cancel_remove.fn(state)
    assert state.confirming == ""
    _run(ClipPartsWaitState.tap, state, _A, "remove")
    world.reads = [_wait(_part(_B, 2, "ready"))]
    events = _run(ClipPartsWaitState.confirm_remove, state)
    assert [a[1] for a in world.actions] == ["remove"]
    assert state.removed_text == "Quitaste la parte con IA 1. Tu video sigue sin ella."
    assert state.announcement == state.removed_text
    assert state.free_remove == ""
    assert any(st.STATUS_ID in e for e in events)


_ABORT = "__upload_controllers_q-clip-parts-upload"


def _uploading(world: _World) -> ClipPartsWaitState:
    """Part 1's panel open with a photo on its way up."""
    world.reads = [_wait(_part(), _part(_B, 2, "failed"))]
    state, _ = _loaded(world)
    _run(ClipPartsWaitState.tap, state, _A, "change")
    ClipPartsWaitState.begin_upload.fn(state, [{"name": "a.jpg", "size": 1}])
    assert state.uploading
    return state


def _aborted(events: list[str]) -> int:
    return sum(_ABORT in event for event in events)


@pytest.mark.parametrize(
    ("handler", "args"),
    [
        (ClipPartsWaitState.tap, (_B, "change")),
        (ClipPartsWaitState.tap, (_A, "retry")),
        (ClipPartsWaitState.tap, (_A, "remove")),
        (ClipPartsWaitState.load_for, (str(_OTHER),)),
    ],
    ids=["another part", "an action that goes through", "remove", "another piece"],
)
def test_a_way_out_of_the_panel_aborts_its_upload(
    world: _World, handler: Any, args: tuple[str, ...]
) -> None:
    state = _uploading(world)
    assert _aborted(_run(handler, state, *args)) == 1
    assert not state.uploading and state._upload_for == ""


def test_cancel_and_leaving_the_page_abort_the_upload(world: _World) -> None:
    state = _uploading(world)
    abort, _focus = ClipPartsWaitState.close_panel.fn(state)
    assert _ABORT in str(abort) and not state.uploading
    state = _uploading(world)
    assert _ABORT in str(ClipPartsWaitState.leave.fn(state))
    assert ClipPartsWaitState.leave.fn(state) is None  # once


def test_reading_a_piece_aborts_an_upload_a_reset_forgot(world: _World) -> None:
    state = _uploading(world)
    state.reset()  # another business, a logout: `uploading` is already off
    assert _aborted(_run(ClipPartsWaitState.load_for, state, str(_CLIP))) == 1


def test_a_read_that_closes_the_panel_aborts_its_upload(world: _World) -> None:
    state = _uploading(world)
    world.reads = [_wait(_part(state="creating"), _part(_B, 2, "failed"))]
    events = _run(ClipPartsWaitState.resume, state)
    assert state.panel_part == "" and _aborted(events) == 1


def test_removing_with_the_next_part_waiting_says_it_is_being_made(world: _World) -> None:
    """m-25389771: the server offers «Quitar» with the one that continues it not made."""
    world.reads = [_wait(_part(), _part(_B, 2, "creating", mode="extend"))]
    state, _ = _loaded(world)
    _run(ClipPartsWaitState.tap, state, _A, "remove")
    assert state.confirming == _A and world.actions == []
    world.reads = [_wait(_part(_B, 2, "creating"))]
    _run(ClipPartsWaitState.confirm_remove, state)
    assert [a[1] for a in world.actions] == ["remove"]
    assert state.removed_text == "Quitaste la parte con IA 1. Estamos creando la siguiente."
    assert state.announcement == state.removed_text


def test_a_refusal_is_focused_in_line_and_not_announced_too(world: _World) -> None:
    state, _ = _loaded(world)
    world.refusal = server.CLIP_MOVED_TEXT
    reads = len(world.read_calls)
    events = _run(ClipPartsWaitState.tap, state, _A, "retry")
    assert state.errors == {_A: server.CLIP_MOVED_TEXT}
    assert state.announcement == ""
    assert len(world.read_calls) == reads + 1
    assert any(st.ERROR_ID_PREFIX in e for e in events)


def test_a_refusal_of_a_piece_that_moved_is_a_notice_and_the_detail_is_read(
    world: _World,
) -> None:
    state, _ = _loaded(world)
    world.refusal = server.CLIP_NOT_WAITING_TEXT
    world.reads = [_wait(status="generated", waiting=False)]
    events = _run(ClipPartsWaitState.tap, state, _A, "retry")
    assert state.errors == {}
    assert any("toast" in e.lower() for e in events)
    assert any("load_draft" in e for e in events)


def test_repeated_read_failures_end_the_poll(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    state, _ = _loaded(world)

    def broken(_tenant: UUID, _clip: UUID) -> None:
        raise RuntimeError("down")

    monkeypatch.setattr(st, "clip_parts_wait_read", broken)
    assert _run(ClipPartsWaitState.resume, state) == []
    assert state.top_error == st.READ_FAILED_TEXT and state.rows


# -- the provider ---------------------------------------------------------------------------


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
    status: str = "failed",
    **kwargs: Any,
) -> str:
    monkeypatch.setattr(provider, "clip_ai_part_actions", lambda: actions)
    part = SimpleNamespace(get_draft=lambda **_k: SimpleNamespace(status=status))
    monkeypatch.setattr(provider, "_plain_repository", lambda: part)
    return provider.clip_part_action(_TENANT, _USER, _CLIP, UUID(_A), action, **kwargs)


@pytest.mark.parametrize(
    ("action", "called"),
    [
        ("retry", "retry_part"),
        ("change", "retry_part"),
        ("make_new", "make_part_new"),
        ("change_mode", "change_part_mode"),
        ("remove", "remove_part"),
    ],
)
def test_each_action_calls_its_server_method(
    monkeypatch: pytest.MonkeyPatch, action: str, called: str
) -> None:
    actions = _Actions()
    assert _act(monkeypatch, actions, action, mode="extend", description="x") == ""
    ((name, sent),) = actions.calls
    assert name == called and sent["part_id"] == UUID(_A) and sent["clip_id"] == _CLIP
    assert ("changes" in sent) is (action == "change")


@pytest.mark.parametrize("action", ["change", "change_mode"])
def test_a_change_to_a_part_already_being_made_says_it_was_not_applied(
    monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    actions = _Actions()
    said = _act(monkeypatch, actions, action, status="drafting", mode="extend")
    assert said == vm.CHANGE_NOT_APPLIED_TEXT and actions.calls == []
    assert _act(monkeypatch, actions, "retry", status="drafting") == ""  # a double tap


def test_every_refusal_of_the_server_keeps_its_words(monkeypatch: pytest.MonkeyPatch) -> None:
    server_texts = [
        server.SWITCHED_OFF_TEXT,
        server.CLIP_NOT_WAITING_TEXT,
        server.CLIP_BUSY_TEXT,
        server.CLIP_FAILED_TEXT,
        server.CLIP_MOVED_TEXT,
        server.PART_NOT_FAILED_TEXT,
        server.PART_BEING_MADE_TEXT,
        server.PART_NOT_IN_VIDEO_TEXT,
        server.LAST_BLOCK_TEXT,
        server.MODE_UNCHANGED_TEXT,
        server.EDIT_UNAVAILABLE_TEXT,
        server.EXTEND_NEEDS_PART_TEXT,
        server.EXTEND_NOT_SAME_MOMENT_TEXT,
        server.PHOTO_NOT_OWNED_TEXT,
    ]
    for text in server_texts:
        assert _act(monkeypatch, _Actions(ClipAiPartsRefused("x", text)), "retry") == text
    for error, text in (
        (PartChangeRefused(PART_SCHEDULED_TEXT), PART_SCHEDULED_TEXT),
        (PartChangeRefused(PART_NEXT_BEING_MADE_TEXT), PART_NEXT_BEING_MADE_TEXT),
        (PartsExtendUnavailable(), PartsExtendUnavailable().text),
    ):
        assert _act(monkeypatch, _Actions(error), "retry") == text
    for error in (
        PartsOverBudget(estimated_usd=1, remaining_usd=0),  # type: ignore[arg-type]
        NotEnoughCreations(previews=1, previews_left=0),
        UnknownDraft("x"),
        RuntimeError("boom"),
    ):
        said = _act(monkeypatch, _Actions(error), "retry")
        assert said and "boom" not in said


def test_remove_has_its_own_words_when_it_cannot(monkeypatch: pytest.MonkeyPatch) -> None:
    refused = RecipeRefused([SimpleNamespace(code="local_length_out_of_range")])  # type: ignore[list-item]
    assert _act(monkeypatch, _Actions(refused), "remove") == vm.REMOVE_RECIPE_TEXT
    # …and every other action the part's own generic line, not the one of texts and effects
    for action in ("retry", "change", "make_new", "change_mode"):
        assert _act(monkeypatch, _Actions(refused), action, mode="extend") == GENERIC_ERROR_TEXT
    assert _act(monkeypatch, _Actions(RuntimeError("boom")), "remove") == vm.REMOVE_FAILED_TEXT


def test_with_the_switch_off_nothing_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(contract_ai.CLIP_AI_PARTS_SWITCH, raising=False)
    monkeypatch.setattr(
        provider, "clip_ai_part_reader", lambda *_a: pytest.fail("read with the switch off")
    )
    assert provider.clip_parts_wait_read(_TENANT, _CLIP) is None


def test_a_clip_without_ai_parts_reads_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(contract_ai.CLIP_AI_PARTS_SWITCH, "on")
    monkeypatch.setattr(provider, "clip_ai_part_reader", lambda *_a: None)
    assert provider.clip_parts_wait_read(_TENANT, _CLIP) is None


def test_the_reading_repository_neither_locks_nor_writes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    @contextlib.contextmanager
    def session(tenant_id: UUID) -> Any:
        assert tenant_id == _TENANT
        yield SimpleNamespace(get=lambda *a, **k: asked.append((a, k)))

    monkeypatch.setattr(provider, "tenant_session", session)
    repo = provider._plain_repository()
    assert isinstance(repo, PostgresContentRepository)
    for _ in range(2):  # asked once per read
        assert repo.get_draft(tenant_id=_TENANT, draft_id=_CLIP) is None
    ((args, kwargs),) = asked
    assert args[1] == _CLIP and kwargs == {}


def test_the_parts_briefs_are_one_query_without_the_removed_ones(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    queries: list[str] = []
    with_part = SimpleNamespace(media=SimpleNamespace(part=object()))
    without = SimpleNamespace(media=SimpleNamespace(part=None))  # an avatar block
    found = [(UUID(_A), with_part), (UUID(_B), with_part), (UUID(_C), without)]

    @contextlib.contextmanager
    def session(tenant_id: UUID) -> Any:
        assert tenant_id == _TENANT

        def execute(query: Any) -> Any:
            queries.append(str(query))
            return SimpleNamespace(all=lambda: found)

        yield SimpleNamespace(execute=execute)

    monkeypatch.setattr(provider, "tenant_session", session)
    monkeypatch.setattr(content_service, "brief_from_row", lambda row: row)
    rows = [
        SimpleNamespace(id=UUID(_A), removed=False),
        SimpleNamespace(id=UUID(_B), removed=True),
        SimpleNamespace(id=UUID(_C), removed=False),
    ]
    assert provider._part_briefs(_TENANT, _CLIP, rows) == {UUID(_A): with_part}
    (query,) = queries
    assert "JOIN content_briefs" in query and "parent_draft_id" in query


class _Clip:
    """A waiting Clip with two AI parts, as the provider reads it: A failed, B after it."""

    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        *,
        own_video: bool = False,
        avatars: tuple[str, ...] = (),
        actions: tuple[str, ...] = _HELD_BEHIND,
    ) -> None:
        segments = tuple(
            SourceSegment(kind="ai_part", key=ai_part_key(n), start_s=0, end_s=5) for n in (0, 1)
        )
        plans = tuple(
            VideoPartPlan(mode=m, seconds=5, description="Una arepa") for m in ("reference",) * 2
        )
        clip_media = SimpleNamespace(
            part=None,
            segments=segments,
            ai_parts=plans,
            derived_from_brief_id=None,
            clip_avatar_plan=avatars,
            clip_image_keys=("t/a.jpg", "t/b.jpg"),
            clip_image_roles=("product", "product"),
        )
        own = SourceSegment(key="t/own.mp4", start_s=0, end_s=5) if own_video else None
        children = {
            UUID(_A): PartRef(index=1, mode="reference", seconds=5, description="La arepa"),
            UUID(_B): PartRef(
                index=2, mode="extend", seconds=5, description="Sigue", extend_own=own
            ),
        }
        briefs = {_CLIP: SimpleNamespace(kind=ContentKind.CLIP, media=clip_media)}
        for part_id, ref in children.items():
            briefs[part_id] = SimpleNamespace(
                media=SimpleNamespace(
                    part=ref,
                    clip_image_keys=("t/a.jpg", "t/place.jpg"),
                    clip_image_roles=("product", "place"),
                )
            )

        def draft(*, tenant_id: UUID, draft_id: UUID) -> Any:
            if draft_id not in briefs:
                return None
            return SimpleNamespace(
                brief_id=draft_id,
                brand_id=UUID(int=2),
                active_version_id=None,
                parent_draft_id=None if draft_id == _CLIP else _CLIP,
                status="failed",
            )

        repo = SimpleNamespace(
            get_draft=draft, get_brief=lambda *, tenant_id, brief_id: briefs[brief_id]
        )
        rows = (
            SimpleNamespace(id=UUID(_A), slot=1, removed=False),
            SimpleNamespace(id=UUID(_B), slot=2, removed=False),
        )
        parts = (
            server.AiPartView(UUID(_A), 1, "reference", "failed", "No salió.", actions),
            server.AiPartView(UUID(_B), 2, "extend", "creating"),
        )
        seen = server.ClipAiPartsView(
            _CLIP, "drafting", True, parts, datetime(2026, 12, 26, 20, 40), True
        )
        monkeypatch.setenv(contract_ai.CLIP_AI_PARTS_SWITCH, "on")
        monkeypatch.setattr(provider, "clip_ai_part_reader", lambda *_a: seen)
        monkeypatch.setattr(
            provider, "production_content_service", lambda: pytest.fail("a locked read")
        )
        monkeypatch.setattr(provider, "_plain_repository", lambda: repo)
        monkeypatch.setattr(
            provider, "_plain_parts", lambda: SimpleNamespace(parts_of=lambda **_k: rows)
        )
        self.briefs_asked: list[UUID] = []

        def part_briefs(_tenant: UUID, clip_id: UUID, _rows: Any) -> dict[UUID, Any]:
            self.briefs_asked.append(clip_id)
            return {key: brief for key, brief in briefs.items() if key != _CLIP}

        monkeypatch.setattr(provider, "_part_briefs", part_briefs)
        monkeypatch.setattr(provider, "extend_available", lambda: True)
        monkeypatch.setattr(provider, "draft_queued", lambda *_a: True)
        monkeypatch.setattr(provider, "_business_time", lambda _t, when: when)
        monkeypatch.setattr(
            provider, "creations_balance", lambda *_a: (0, 0, "1 de enero", 0, 0, 4, 30, ())
        )
        from . import part_review_provider

        monkeypatch.setattr(part_review_provider, "_view", lambda _t, key, _k: f"/m/{key}")


def test_the_read_adds_the_line_the_deadline_the_previews_and_the_ways(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _Clip(monkeypatch)
    read = provider.clip_parts_wait_read(_TENANT, _CLIP)
    assert read is not None and read.waiting and not read.added and not read.avatar_pending
    assert [p.queued for p in read.parts] == [False, True]
    assert [p.own_video for p in read.parts] == [False, False]
    assert read.previews == (4, 30, "1 de enero")
    assert read.until == datetime(2026, 12, 26, 20, 40)
    # no way besides its own: nothing before it to follow, no reel to copy
    assert read.parts[0].open_modes == ()


def test_the_read_says_which_part_continues_the_own_video(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _Clip(monkeypatch, own_video=True)
    read = provider.clip_parts_wait_read(_TENANT, _CLIP)
    assert read is not None and [p.own_video for p in read.parts] == [False, True]


@pytest.mark.parametrize(
    ("blocks", "pending"),
    [(("creating",), True), (("failed",), True), (("ready",), False), (None, False)],
)
def test_with_its_parts_made_a_missing_avatar_is_read(
    monkeypatch: pytest.MonkeyPatch, blocks: tuple[str, ...] | None, pending: bool
) -> None:
    clip = _Clip(monkeypatch, avatars=("one",))
    ready = tuple(server.AiPartView(UUID(i), 1, "reference", "ready") for i in (_A, _B))
    seen = server.ClipAiPartsView(_CLIP, "drafting", True, ready)
    monkeypatch.setattr(provider, "clip_ai_part_reader", lambda *_a: seen)
    wait = None
    if blocks is not None:
        wait = SimpleNamespace(blocks=[SimpleNamespace(state=s) for s in blocks])
    monkeypatch.setattr(
        provider,
        "clip_avatar_service",
        lambda: SimpleNamespace(clip_wait=lambda **_k: wait),
    )
    read = provider.clip_parts_wait_read(_TENANT, _CLIP)
    assert read is not None and read.avatar_pending is pending
    assert clip.briefs_asked == []  # nothing failed or follows: no briefs to ask for


def test_a_failed_parts_panel_opens_with_its_words_photos_and_ways(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _Clip(monkeypatch)
    fields = provider.clip_part_fields(_TENANT, _CLIP, UUID(_B))
    assert fields is not None
    assert fields.description == "Sigue"
    assert fields.photos == (("t/a.jpg", "/m/t/a.jpg"), ("t/b.jpg", "/m/t/b.jpg"))
    assert fields.chosen == ("t/a.jpg",)
    assert fields.all_keys == ("t/a.jpg", "t/place.jpg")
    assert [(m["mode"], bool(m["chosen"]), bool(m["reason"])) for m in fields.modes] == [
        ("edit", False, True),
        ("reference", False, False),
        ("extend", True, False),
    ]
    assert provider.clip_part_fields(_TENANT, _OTHER, UUID(_B)) is None


@pytest.mark.parametrize("shown", [True, False])
async def test_past_five_minutes_a_clip_waiting_for_its_owner_is_not_a_time_out(
    monkeypatch: pytest.MonkeyPatch, shown: bool
) -> None:
    state = _creative(monkeypatch, PARENT)
    state.draft = SimpleNamespace(
        draft_id=str(PARENT),
        kind="clip",
        long_design=False,
        queue=SimpleNamespace(queued=False),
    )
    state._polling_draft_id = str(PARENT)

    async def get_state(_self: Any, _cls: type) -> Any:
        return SimpleNamespace(shown=shown, draft_id=str(PARENT))

    monkeypatch.setattr(CreativeState, "get_state", get_state)
    monkeypatch.setattr(creative_state_module, "_POLL_BUDGET_SECONDS", 0)
    await _drain(CreativeState.poll_draft.fn(state))
    assert state.poll_timed_out is not shown


# -- the screen -----------------------------------------------------------------------------


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_the_screen_has_one_live_region_its_headings_and_drives_the_poll() -> None:
    import reflex as rx

    section = view.clip_parts_wait_section(rx.text("usual wait"))
    js = str(section.render())
    assert js.count("aria-live") == 1
    assert "usual wait" in js
    assert vm.LIST_LABEL in js
    assert "load_for" in str(section.event_triggers["on_mount"])
    assert "leave" in str(section.event_triggers["on_unmount"])
