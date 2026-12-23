"""m-25026640 (ED-08b, delivery 1): a Clip waiting for its AI parts — the words
(`clip_parts_wait_vm`), the state (`ClipPartsWaitState`, `.fn` handlers on standalone
states, the provider faked) and the provider over a faked `ClipAiPartActions`. Offline:
no vendor, no database."""

from __future__ import annotations

import asyncio
import shutil
from datetime import datetime
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from qualify_api.creative import clip_ai_part_actions as server
from qualify_api.creative.clip_ai_parts import ClipAiPartsRefused
from qualify_api.creative.creations import NotEnoughCreations
from qualify_api.creative.part_actions import PART_NEXT_BEING_MADE_TEXT, PART_SAME_PHOTOS_TEXT
from qualify_api.creative.parts import (
    PART_SCHEDULED_TEXT,
    PartChangeRefused,
    PartsExtendUnavailable,
    PartsOverBudget,
)
from qualify_api.creative.service import UnknownDraft
from qualify_api.creative.video_pipeline import ai_parts as contract_ai

from . import clip_parts_wait_state as st
from . import clip_parts_wait_view as view
from . import clip_parts_wait_vm as vm
from . import creative_provider as provider
from .clip_parts_wait_state import ClipPartsWaitState
from .creative_provider import ClipPartFields, ClipPartsWait, ClipWaitPart
from .creative_state import CreativeState

_TENANT, _USER = UUID(int=101), UUID(int=103)
_CLIP, _OTHER = UUID(int=7), UUID(int=9)
_A, _B, _C = (str(UUID(int=n)) for n in (21, 22, 23))

_FAILED = ("retry", "change", "change_mode", "remove")


def _part(
    part_id: str = _A,
    slot: int = 1,
    state: str = "failed",
    *,
    mode: str = "reference",
    actions: tuple[str, ...] | None = None,
    queued: bool = False,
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
    )


def _wait(
    *parts: ClipWaitPart,
    status: str = "drafting",
    waiting: bool = True,
    previews: tuple[int, int, str] | None = (10, 30, "1 de enero"),
) -> ClipPartsWait:
    return ClipPartsWait(
        status,
        waiting,
        parts or (_part(), _part(_B, 2, "creating")),
        until=datetime(2026, 12, 26, 15, 40),
        previews=previews,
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


@pytest.mark.parametrize(
    "actions",
    [
        ("retry", "change", "change_mode", "remove"),
        ("make_new", "change_mode", "remove"),
        ("change", "change_mode", "remove"),
        ("change_mode", "remove"),
        ("retry", "change", "change_mode"),
        (),
    ],
)
def test_only_the_servers_actions_become_buttons(actions: tuple[str, ...]) -> None:
    (row,) = vm.rows([_part(actions=actions)])
    assert tuple(b.action for b in row.buttons) == actions
    assert [b.spends for b in row.buttons] == [a in ("retry", "make_new") for a in actions]
    assert all("parte con IA 1" in b.aria_label for b in row.buttons)


def test_a_follower_waits_in_line_and_nothing_is_made_behind_a_failed_part() -> None:
    rows = vm.rows([_part(), _part(_B, 2, "creating", mode="extend")])
    assert rows[1].state == "queued"
    assert rows[1].detail == "Se crea cuando esté la parte con IA 1."
    assert not vm.making(rows)
    assert not vm.keeps_reading(rows)
    rows = vm.rows([_part(state="creating"), _part(_B, 2, "creating", mode="extend")])
    assert vm.keeps_reading(rows)


def test_remove_asks_first_only_when_the_next_part_follows() -> None:
    plain = vm.rows([_part(), _part(_B, 2, "ready")])
    assert plain[0].remove_confirm == ""
    follows = vm.rows([_part(), _part(_B, 2, "creating", mode="extend")])
    assert follows[0].remove_confirm == (
        "Si quitas la parte 1, la parte 2 ya no seguirá a la anterior: se hará nueva, "
        "inspirada en el original."
    )


def test_cost_and_balance() -> None:
    assert vm.cost_line((10, 30, "")) == ("Usa 1 vista previa. Te quedan 10.", False)
    assert vm.cost_line((1, 30, "")) == ("Usa 1 vista previa. Te queda 1.", False)
    text, out = vm.cost_line((0, 30, "1 de enero"))
    assert out and "1 de enero" in text
    assert vm.cost_line(None) == ("Usa 1 vista previa. Las demás partes no cambian.", False)


def test_until_line_says_what_happens_then() -> None:
    when = datetime(2026, 12, 26, 15, 40)
    first = vm.until_line(when, added=False)
    assert "sábado 26 de diciembre a las 3:40 p. m." in first
    assert "no armamos este video" in first
    assert "sin esa parte" in vm.until_line(when, added=True)
    assert vm.until_line(None, added=False) == ""


def test_change_needs_a_description_and_other_photos_when_retry_is_not_offered() -> None:
    assert vm.change_reason("", ["a"], ["a"], retry_offered=True)
    assert vm.change_reason("x", [], ["a"], retry_offered=True)
    assert vm.change_reason("x", ["a"], ["a"], retry_offered=False) == PART_SAME_PHOTOS_TEXT
    assert vm.change_reason("x", ["b"], ["a"], retry_offered=False) == ""
    assert vm.change_reason("x", [], [], retry_offered=True) == ""


def test_announcement_is_silent_at_first_then_says_the_change() -> None:
    before = vm.rows([_part(state="creating"), _part(_B, 2, "creating")])
    assert vm.announcement({}, before) == ""
    states = {r.part_id: r.state for r in before}
    after = vm.rows([_part(), _part(_B, 2, "creating")])
    assert vm.announcement(states, after) == "La parte con IA 1 no salió."
    done = vm.rows([_part(state="ready"), _part(_B, 2, "ready")])
    assert vm.announcement(states, done) == "Las 2 partes están creadas."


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
    box = _World()

    async def get_state(self: Any, cls: type) -> Any:
        if cls is CreativeState:
            return SimpleNamespace(draft=box.draft)
        return SimpleNamespace(session_tenant_id=str(_TENANT))

    slept: list[float] = []

    async def no_sleep(seconds: float) -> None:
        slept.append(seconds)
        assert len(slept) < 20, "the poll never ended"

    monkeypatch.setattr(ClipPartsWaitState, "get_state", get_state)
    monkeypatch.setattr(st, "clip_parts_wait_read", box.read)
    monkeypatch.setattr(st, "clip_part_action", box.act)
    monkeypatch.setattr(st, "clip_part_fields", box.open)
    monkeypatch.setattr(st, "acting_user_id", lambda _tenant: _USER)
    monkeypatch.setattr(st.asyncio, "sleep", no_sleep)
    return box


def _run(handler: Any, state: ClipPartsWaitState, *args: Any) -> list[str]:
    async def run() -> list[Any]:
        return [event async for event in handler.fn(state, *args)]

    return [str(getattr(getattr(e, "fn", e), "__qualname__", e)) for e in asyncio.run(run())]


def _loaded() -> tuple[ClipPartsWaitState, list[str]]:
    state = ClipPartsWaitState()
    return state, _run(ClipPartsWaitState.load_for, state, str(_CLIP))


def test_a_failed_part_is_listed_and_the_poll_ends(world: _World) -> None:
    world.reads = [_wait(_part(), _part(_B, 2, "ready"))]
    state, events = _loaded()
    assert world.read_calls == [(_TENANT, _CLIP)]
    assert state.shown and events == []
    assert state.status_line == "Falta que decidas qué hacer con una parte"
    assert state.cost_line == "Usa 1 vista previa. Te quedan 10."
    assert "sábado 26 de diciembre" in state.until_line


def test_the_poll_goes_on_while_making_and_reads_the_made_video(world: _World) -> None:
    creating = _wait(_part(state="creating"))
    ready = _wait(_part(state="ready"))
    assembling = _wait(_part(state="ready"), waiting=False)
    world.reads = [creating, ready, assembling, _wait(status="generated", waiting=False)]
    state, events = _loaded()
    assert len(world.read_calls) == 4
    assert [e for e in events if "load_draft" in e]
    assert state.status_line == "Tu parte está creada"


def test_the_detail_is_not_read_again_if_it_already_moved(world: _World) -> None:
    world.draft = SimpleNamespace(draft_id=str(_CLIP), is_drafting=False)
    world.reads = [_wait(_part(state="creating")), _wait(status="generated", waiting=False)]
    _state, events = _loaded()
    assert events == []


@pytest.mark.parametrize(
    "read", [None, _wait(_part(state="ready"), waiting=False)], ids=["no_parts", "not_waiting"]
)
def test_a_clip_that_does_not_wait_shows_nothing(world: _World, read: ClipPartsWait | None) -> None:
    world.reads = [read]
    state, events = _loaded()
    assert not state.shown and state.rows == [] and events == []
    assert len(world.read_calls) == 1


def test_leaving_stops_the_poll_and_nothing_is_written(world: _World) -> None:
    world.reads = [_wait(_part(state="creating"))]
    state = ClipPartsWaitState()
    world.on_read = lambda: ClipPartsWaitState.leave.fn(state)
    assert _run(ClipPartsWaitState.load_for, state, str(_CLIP)) == []
    assert len(world.read_calls) == 1
    assert not state.shown and state.draft_id == ""


def test_a_late_read_never_lands_on_another_piece(world: _World) -> None:
    state = ClipPartsWaitState()
    world.on_read = lambda: state._reset_screen(str(_OTHER))
    _run(ClipPartsWaitState.load_for, state, str(_CLIP))
    assert state.draft_id == str(_OTHER) and state.rows == []


def test_a_late_action_never_lands_on_another_piece(world: _World) -> None:
    state, _ = _loaded()
    world.on_action = lambda: state._reset_screen(str(_OTHER))
    assert _run(ClipPartsWaitState.tap, state, _A, "retry") == []
    assert state.draft_id == str(_OTHER)
    assert state.rows == [] and state.errors == {} and state.busy_part == ""


def test_retry_runs_once_then_focuses_and_watches_again(world: _World) -> None:
    state, _ = _loaded()
    world.reads = [_wait(_part(state="creating"))]
    events = _run(ClipPartsWaitState.tap, state, _A, "retry")
    assert world.actions == [(UUID(_A), "retry", {})]
    assert any("resume" in e for e in events)
    assert any("q-clip-part-" in e for e in events)
    assert state.busy_part == "" and state.rows[0].state == "creating"
    # the part no longer offers it: a late tap does nothing
    assert _run(ClipPartsWaitState.tap, state, _A, "retry") == []
    assert len(world.actions) == 1


def test_a_second_tap_while_one_runs_does_nothing(world: _World) -> None:
    state, _ = _loaded()
    state.busy_part = _A
    assert _run(ClipPartsWaitState.tap, state, _A, "retry") == []
    assert world.actions == []


def test_an_action_the_part_does_not_offer_is_never_run(world: _World) -> None:
    state, _ = _loaded()
    assert _run(ClipPartsWaitState.tap, state, _A, "make_new") == []
    assert _run(ClipPartsWaitState.tap, state, _B, "retry") == []
    assert world.actions == []


def test_with_no_previews_left_nothing_is_spent_but_remove_works(world: _World) -> None:
    world.reads = [_wait(_part(), _part(_B, 2, "ready"), previews=(0, 30, "1 de enero"))]
    state, _ = _loaded()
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
    state, _ = _loaded()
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
    state, _ = _loaded()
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
    world.reads = [_wait(_part(), _part(_B, 2, "creating", mode="extend"))]
    state, _ = _loaded()
    _run(ClipPartsWaitState.tap, state, _A, "remove")
    assert state.confirming == _A and world.actions == []
    ClipPartsWaitState.cancel_remove.fn(state)
    assert state.confirming == ""
    _run(ClipPartsWaitState.tap, state, _A, "remove")
    world.reads = [_wait(_part(_B, 2, "creating"))]
    events = _run(ClipPartsWaitState.confirm_remove, state)
    assert [a[1] for a in world.actions] == ["remove"]
    assert state.removed_text == "Quitaste la parte 1. Tu video sigue con 1 parte."
    assert state.announcement == state.removed_text
    assert any(st.STATUS_ID in e for e in events)


def test_a_refusal_is_said_in_line_and_the_parts_are_read_again(world: _World) -> None:
    state, _ = _loaded()
    world.refusal = server.CLIP_MOVED_TEXT
    reads = len(world.read_calls)
    events = _run(ClipPartsWaitState.tap, state, _A, "retry")
    assert state.errors == {_A: server.CLIP_MOVED_TEXT}
    assert len(world.read_calls) == reads + 1
    assert any(st.ERROR_ID_PREFIX in e for e in events)


def test_a_refusal_of_a_piece_that_moved_is_a_notice_and_the_detail_is_read(
    world: _World,
) -> None:
    state, _ = _loaded()
    world.refusal = server.CLIP_NOT_WAITING_TEXT
    world.reads = [_wait(status="generated", waiting=False)]
    events = _run(ClipPartsWaitState.tap, state, _A, "retry")
    assert state.errors == {}
    assert any("toast" in e.lower() for e in events)
    assert any("load_draft" in e for e in events)


def test_repeated_read_failures_end_the_poll(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    state, _ = _loaded()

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


def _act(monkeypatch: pytest.MonkeyPatch, actions: _Actions, action: str, **kwargs: Any) -> str:
    monkeypatch.setattr(provider, "clip_ai_part_actions", lambda: actions)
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


def test_with_the_switch_off_nothing_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(contract_ai.CLIP_AI_PARTS_SWITCH, raising=False)
    monkeypatch.setattr(
        provider, "clip_ai_part_actions", lambda: pytest.fail("read with the switch off")
    )
    assert provider.clip_parts_wait_read(_TENANT, _CLIP) is None


def test_a_clip_without_ai_parts_reads_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(contract_ai.CLIP_AI_PARTS_SWITCH, "on")
    monkeypatch.setattr(
        provider,
        "clip_ai_part_actions",
        lambda: SimpleNamespace(parts_view=lambda **_k: None),
    )
    assert provider.clip_parts_wait_read(_TENANT, _CLIP) is None


def test_the_read_adds_the_line_the_deadline_and_the_months_previews(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(contract_ai.CLIP_AI_PARTS_SWITCH, "on")
    parts = (
        server.AiPartView(UUID(_A), 1, "reference", "failed", "No salió.", ("retry",)),
        server.AiPartView(UUID(_B), 2, "reference", "creating"),
    )
    seen = server.ClipAiPartsView(
        _CLIP, "drafting", True, parts, datetime(2026, 12, 26, 20, 40), True
    )
    monkeypatch.setattr(
        provider,
        "clip_ai_part_actions",
        lambda: SimpleNamespace(parts_view=lambda **_k: seen),
    )
    repo = SimpleNamespace(
        get_draft=lambda **_k: SimpleNamespace(
            brief_id=UUID(int=1), brand_id=UUID(int=2), active_version_id=None
        ),
        get_brief=lambda **_k: None,
    )
    monkeypatch.setattr(
        provider, "production_content_service", lambda: SimpleNamespace(repository=repo)
    )
    monkeypatch.setattr(provider, "draft_queue", lambda *_a: SimpleNamespace(queued=True))
    monkeypatch.setattr(provider, "_business_time", lambda _t, when: when)
    monkeypatch.setattr(
        provider, "creations_balance", lambda *_a: (0, 0, "1 de enero", 0, 0, 4, 30, ())
    )
    read = provider.clip_parts_wait_read(_TENANT, _CLIP)
    assert read is not None and read.waiting and not read.added
    assert [p.queued for p in read.parts] == [False, True]
    assert read.previews == (4, 30, "1 de enero")
    assert read.until == datetime(2026, 12, 26, 20, 40)


@pytest.mark.parametrize("shown", [True, False])
def test_a_clip_that_waits_for_its_owner_is_not_a_time_out(
    monkeypatch: pytest.MonkeyPatch, shown: bool
) -> None:
    async def get_state(_self: Any, _cls: type) -> Any:
        return SimpleNamespace(shown=shown, draft_id=str(_CLIP))

    monkeypatch.setattr(CreativeState, "get_state", get_state)
    creative = SimpleNamespace(draft=SimpleNamespace(kind="clip"), get_state=None)
    creative.get_state = lambda cls: get_state(None, cls)
    waits = asyncio.run(CreativeState._waits_for_parts(creative, str(_CLIP)))  # type: ignore[arg-type]
    assert waits is shown


# -- the screen -----------------------------------------------------------------------------


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_the_screen_has_one_live_region_and_drives_the_poll() -> None:
    import reflex as rx

    section = view.clip_parts_wait_section(rx.text("usual wait"))
    js = str(section.render())
    assert js.count("aria-live") == 1
    assert "usual wait" in js
    assert "load_for" in str(section.event_triggers["on_mount"])
    assert "leave" in str(section.event_triggers["on_unmount"])
