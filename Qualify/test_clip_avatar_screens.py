"""The avatar wait on the screens of ONE Clip (m-25112921): «Crear publicación»'s result
and `/drafts/{id}`. The same watch as the list, one notice per landing, no time-out while
it waits for its avatars."""

from __future__ import annotations

import asyncio
import json
import re
import time
from contextlib import contextmanager
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
import reflex as rx
from qualify_api.creative.service import KEPT_PREVIOUS_PREFIX
from sqlalchemy.exc import SQLAlchemyError

from . import clip_avatar_vm as vm
from . import clip_parts_wait_vm as parts_vm
from . import clip_wait_state as wait_module
from . import creative_provider as provider
from . import creative_state as creative_module
from .clip_parts_wait_state import ClipPartsWaitState
from .clip_wait_state import ClipWaitState
from .clip_wait_ui import (
    AVATAR_WAITING,
    avatar_waiting,
    clip_wait_box,
    clip_wait_one_watcher,
    clip_wait_or,
)
from .creative_state import CreativeState
from .gallery_state import GalleryState
from .planner_vm import VIEW_POSTS
from .test_clip_avatar_editor import _BRAND, _TENANT, _USER, _failed_row, _wait
from .test_generator_campaign import _Proxy

_CLIP = str(uuid4())


@pytest.fixture(autouse=True)
def _presenter(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(wait_module, "clip_avatar_kinds", lambda: {"presenter": True})
    monkeypatch.setattr(wait_module, "clip_avatar_day", lambda t: (0, 3))
    monkeypatch.setattr(wait_module, "clip_retry_previews", lambda t: None)
    monkeypatch.setattr(wait_module, "POLL_SECONDS", 0.0)


def _screen(
    monkeypatch: pytest.MonkeyPatch, *, path: str, gen_draft_id: str = _CLIP
) -> SimpleNamespace:
    creative = SimpleNamespace(gen_draft_id=gen_draft_id, generator_view="result", draft=_Piece())
    gallery = SimpleNamespace(view=VIEW_POSTS, visible=[SimpleNamespace(post_id=_CLIP)])
    creative.gallery = gallery

    async def get_state(_self: Any, cls: type) -> object:
        if cls is GalleryState:
            return gallery
        return creative if cls is CreativeState else SimpleNamespace(session_tenant_id=str(_TENANT))

    monkeypatch.setattr(ClipWaitState, "get_state", get_state)
    monkeypatch.setattr(ClipWaitState, "_path", lambda self: path)
    return creative


def _reads(monkeypatch: pytest.MonkeyPatch, *states: str) -> list[list[str]]:
    """One read per state, in order."""
    queue = list(states)
    seen: list[list[str]] = []

    def waits(tenant_id: UUID, ids: list[str]) -> dict[str, dict[str, Any]]:
        seen.append(list(ids))
        card = vm.wait_card(_wait(queue.pop(0)))
        return {ids[0]: {"card": card, "blocks": [_failed_row(ids[0], "b")]}}

    monkeypatch.setattr(wait_module, "clip_waits", waits)
    return seen


async def _watch(state: ClipWaitState, clip: str = _CLIP) -> list[Any]:
    return [e async for e in ClipWaitState.watch_clip.fn(_Proxy(state), clip)]  # type: ignore[arg-type]


@pytest.mark.parametrize("path", ["/create", f"/drafts/{_CLIP}"])
@pytest.mark.parametrize(
    ("states", "shown"),
    [
        (("waiting_blocks", "block_failed"), "block_failed"),
        (("assembling", "ready"), "ready"),
        (("block_failed",), "block_failed"),
        (("ready",), "ready"),
        (("failed",), "failed"),
    ],
)
async def test_the_watch_of_one_clip_follows_each_state(
    monkeypatch: pytest.MonkeyPatch, path: str, states: tuple[str, ...], shown: str
) -> None:
    _screen(monkeypatch, path=path)
    seen = _reads(monkeypatch, *states)
    state = ClipWaitState()
    events = [str(e) for e in await _watch(state)]
    assert seen == [[_CLIP]] * len(states)  # it stops by the list's own rule
    assert state.cards[_CLIP]["state"] == shown
    # ready / failed: no notice of its own (the piece's poll says it), only the wake
    toasts = [e for e in events if "toast" in e.lower()]
    assert len(toasts) == (1 if states == ("waiting_blocks", "block_failed") else 0)
    assert any("wake_clip_poll" in e for e in events) == (shown in ("ready", "failed"))
    assert not any("reload" in e for e in events)  # no grid on these screens


@pytest.mark.parametrize("raw", ["", "not-a-clip", "1 OR 1=1"])
async def test_an_id_that_is_not_a_uuid_reads_nothing(
    monkeypatch: pytest.MonkeyPatch, raw: str
) -> None:
    _screen(monkeypatch, path="/create")
    seen = _reads(monkeypatch)
    assert await _watch(ClipWaitState(), raw) == [] and seen == []


async def test_a_clip_the_screen_does_not_show_is_not_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _screen(monkeypatch, path="/create", gen_draft_id=str(uuid4()))
    seen = _reads(monkeypatch)
    state = ClipWaitState()
    assert await _watch(state) == [] and seen == [] and state.cards == {}


async def test_a_read_that_arrives_after_the_screen_moved_on_paints_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    creative = _screen(monkeypatch, path="/create")

    def waits(tenant_id: UUID, ids: list[str]) -> dict[str, dict[str, Any]]:
        creative.gen_draft_id = str(uuid4())  # «Crear una publicación nueva» meanwhile
        return {ids[0]: {"card": vm.wait_card(_wait("ready")), "blocks": []}}

    monkeypatch.setattr(wait_module, "clip_waits", waits)
    state = ClipWaitState()
    assert await _watch(state) == [] and state.cards == {}


async def test_switches_off_read_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    _screen(monkeypatch, path="/create")
    seen = _reads(monkeypatch)
    monkeypatch.setattr(wait_module, "clip_avatar_kinds", lambda: {"presenter": False})
    state = ClipWaitState()
    assert await _watch(state) == [] and seen == [] and state._token == ""


async def test_an_action_there_restarts_that_clips_watch_and_charges_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _screen(monkeypatch, path="/create")
    done: list[object] = []
    monkeypatch.setattr(wait_module, "acting_user_id", lambda tenant_id: _USER)
    monkeypatch.setattr(wait_module, "retry_clip_avatar", lambda *a: done.append(a))
    block = str(uuid4())
    state = ClipWaitState()
    state._target = _CLIP
    state.blocks = [_failed_row(_CLIP, block)]
    proxy = _Proxy(state)
    events = [
        str(e)
        async for e in ClipWaitState.retry.fn(proxy, _CLIP, block)  # type: ignore[arg-type]
    ]
    [e async for e in ClipWaitState.retry.fn(proxy, _CLIP, block)]  # type: ignore[arg-type]
    assert len(done) == 1
    assert any("watch_clip" in e for e in events) and any("wake_clip_poll" in e for e in events)


async def test_the_list_hands_a_landing_to_the_one_place_that_words_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _screen(monkeypatch, path="/drafts")

    async def ids(self: ClipWaitState) -> tuple[UUID | None, list[str]]:
        return _TENANT, [_CLIP]

    monkeypatch.setattr(ClipWaitState, "_ids", ids)
    _reads(monkeypatch, "ready")
    state = ClipWaitState()
    state._states = {_CLIP: "assembling"}
    events = [str(e) async for e in ClipWaitState.watch.fn(_Proxy(state))]  # type: ignore[arg-type]
    assert any("announce_landing" in e for e in events)
    assert not any("toast" in e.lower() for e in events)  # it never words it itself
    assert any("reload" in e for e in events)


def test_the_notice_is_one_per_version_of_the_clip() -> None:
    state = ClipWaitState()
    state._await_landing(_CLIP, 1)
    assert state._is_awaited(_CLIP, 1) and state._claim_landing(_CLIP, 1)
    state._await_landing(_CLIP, 1)  # a read from before it landed changes nothing
    assert not state._is_awaited(_CLIP, 1) and not state._claim_landing(_CLIP, 1)
    assert state._claim_landing(_CLIP, 2)  # made again: news


# -- the piece's own polls ----------------------------------------------------------------


@dataclass
class _Piece:
    draft_id: str = _CLIP
    kind: str = "clip"
    clip_avatars: bool = True
    is_drafting: bool = True
    is_failed: bool = False
    status: str = "drafting"
    clip_mixed: bool = False
    revision: int = 1
    failure_detail: str = ""
    can_finish_gallery: bool = False
    viewing_previous_version: bool = False
    long_design: bool = False
    failure: str = "se explica en la ficha"
    queue: Any = None

    def __post_init__(self) -> None:
        self.queue = self.queue or SimpleNamespace(queued=False, cancelled=False)


def _poller(monkeypatch: pytest.MonkeyPatch, waits: ClipWaitState) -> CreativeState:
    async def session_ids(self: object) -> tuple[UUID, UUID, UUID]:
        return _TENANT, _BRAND, _USER

    async def get_state(_self: Any, cls: type) -> object:
        return waits if cls is ClipWaitState else SimpleNamespace(shown=False, draft_id="")

    async def to_thread(fn: Any, *args: Any, **kw: Any) -> Any:
        return fn(*args, **kw)

    monkeypatch.setattr(CreativeState, "_session_ids", session_ids)
    monkeypatch.setattr(CreativeState, "get_state", get_state)
    monkeypatch.setattr(creative_module.asyncio, "to_thread", to_thread)
    monkeypatch.setattr(CreativeState, "_poll_on_screen", lambda self, clip: True)
    monkeypatch.setattr(creative_module, "_POLL_DELAYS", (0.0,))
    return CreativeState()


def _waiting_in(card_state: str) -> ClipWaitState:
    waits = ClipWaitState()
    if card_state:
        waits.cards = {_CLIP: vm.wait_card(_wait(card_state))}
    return waits


@pytest.mark.parametrize(
    ("card_state", "queued", "timed_out"),
    [
        ("waiting_blocks", False, False),
        ("block_failed", False, False),
        ("block_failed", True, False),  # queued for up to 72 h: the poll still lets go
        ("assembling", False, True),
        ("", False, True),
    ],
)
async def test_past_five_minutes_waiting_for_avatars_is_not_a_time_out(
    monkeypatch: pytest.MonkeyPatch, card_state: str, queued: bool, timed_out: bool
) -> None:
    state = _poller(monkeypatch, _waiting_in(card_state))
    state.draft = _Piece(queue=SimpleNamespace(queued=queued, cancelled=False))  # type: ignore[assignment]
    state._polling_draft_id = _CLIP
    monkeypatch.setattr(creative_module, "_POLL_BUDGET_SECONDS", 0.0)
    monkeypatch.setattr(creative_module, "draft_detail", lambda *a: pytest.fail("read"))
    [e async for e in CreativeState.poll_draft.fn(state)]
    assert state.poll_timed_out is timed_out
    assert state._polling_draft_id == ""


@pytest.mark.parametrize(
    ("card_state", "timed_out"),
    [("waiting_blocks", False), ("block_failed", False), ("assembling", True)],
)
async def test_the_generator_does_not_time_out_waiting_for_avatars(
    monkeypatch: pytest.MonkeyPatch, card_state: str, timed_out: bool
) -> None:
    state = _poller(monkeypatch, _waiting_in(card_state))
    state.gen_draft_id = _CLIP
    monkeypatch.setattr(creative_module, "_GEN_POLL_BUDGET_SECONDS", -1.0)
    monkeypatch.setattr(creative_module, "draft_detail", lambda *a: _Piece())
    [e async for e in CreativeState.poll_generator.fn(_Proxy(state))]  # type: ignore[arg-type]
    assert state.gen_timed_out is timed_out


@pytest.mark.parametrize("said_already", [True, False])
async def test_the_pieces_poll_says_a_landing_only_if_nobody_did(
    monkeypatch: pytest.MonkeyPatch, said_already: bool
) -> None:
    waits = _waiting_in("assembling")
    state = _poller(monkeypatch, waits)
    state.gen_draft_id = _CLIP
    landed = _Piece(is_drafting=False, status="generated")

    def detail(*a: object) -> _Piece:
        if said_already:
            waits._claim_landing(_CLIP, 1)  # someone else got there first
        return landed

    async def no_price(self: object, tenant_id: UUID, draft_id: str) -> list[Any]:
        return []

    monkeypatch.setattr(CreativeState, "_sync_catalog_price", no_price)
    monkeypatch.setattr(creative_module, "draft_detail", detail)
    events = [str(e) async for e in CreativeState.poll_generator.fn(_Proxy(state))]  # type: ignore[arg-type]
    assert any("toast" in e.lower() for e in events) is not said_already


def test_the_wake_starts_the_pieces_poll_only_while_it_is_still_being_made() -> None:
    state = CreativeState()
    state.gen_draft_id, state.generator_view, state.gen_timed_out = _CLIP, "result", True
    assert CreativeState.wake_clip_poll.fn(state, _CLIP) == CreativeState.poll_generator
    assert state.gen_timed_out is False
    assert CreativeState.wake_clip_poll.fn(state, str(uuid4())) is None


# -- what the screens mount ---------------------------------------------------------------


def test_the_box_takes_the_place_of_the_general_wait_never_beside_it() -> None:
    mixed = CreativeState.gen_draft.clip_mixed
    box = str(clip_wait_or(CreativeState.gen_draft_id, mixed, rx.text("usual wait"), rx.card))
    assert "usual wait" in box and "q-clip-wait" in box and "?" in box
    watcher = clip_wait_one_watcher(CreativeState.gen_draft_id, True)
    triggers = str(_triggers(watcher))
    assert "watch_clip" in triggers and "leave" in triggers


def _triggers(component: rx.Component) -> list[object]:
    found: list[object] = list(component.event_triggers.values())
    for child in component.children:
        found += _triggers(child)  # type: ignore[arg-type]
    return found


# -- the brief's two flags ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("avatars", "media", "source", "expected"),
    [
        (False, None, None, (False, False)),
        (True, {}, None, (False, False)),
        (True, {"clip_avatar_plan": [1]}, None, (True, False)),
        (True, {}, {"clip_avatar_plan": [1]}, (True, False)),  # the fitted brief
        (True, {"clip_avatar_plan": [1], "ai_parts": [1]}, None, (True, True)),
        (True, {"ai_parts": [1]}, None, (False, False)),
    ],
)
def test_the_detail_knows_a_clip_with_avatars_from_its_brief(
    monkeypatch: pytest.MonkeyPatch,
    avatars: bool,
    media: dict | None,
    source: dict | None,
    expected: tuple[bool, bool],
) -> None:
    asked: list[str] = []

    @contextmanager
    def session(_tenant: UUID):  # noqa: ANN202
        row = SimpleNamespace(intent="organic", ads_destination_url=None)
        if avatars:
            row.media, row.source_media = media, source

        def execute(query: object) -> object:
            asked.append(str(query))
            return SimpleNamespace(first=lambda: row)

        yield SimpleNamespace(execute=execute)

    monkeypatch.setattr(provider, "tenant_session", session)
    read = provider._brief_context(_TENANT, uuid4(), _BRAND, avatars=avatars)
    assert read[2:] == expected
    assert len(asked) == 1 and ("media" in asked[0]) is avatars


# -- the notice when it lands --------------------------------------------------------------


def _announcer(
    monkeypatch: pytest.MonkeyPatch, piece: _Piece, *, path: str, part: str = ""
) -> tuple[CreativeState, ClipWaitState]:
    waits = ClipWaitState()
    state = _poller(monkeypatch, waits)
    monkeypatch.setattr(creative_module, "draft_detail", lambda *a: piece)
    monkeypatch.setattr(creative_module, "clip_part_new_failure", lambda *a: part)
    monkeypatch.setattr(
        CreativeState, "router", SimpleNamespace(url=SimpleNamespace(path=path)), raising=False
    )
    monkeypatch.setattr(CreativeState, "_shows_why_on_screen", lambda self, clip: False)
    return state, waits


async def _announce(state: CreativeState) -> list[str]:
    proxy = _Proxy(state)
    return [str(e) async for e in CreativeState.announce_landing.fn(proxy, _CLIP)]  # type: ignore[arg-type]


def _toasts(events: list[str]) -> list[str]:
    return [e for e in events if "toast" in e.lower()]


def _landed_piece(**kw: Any) -> _Piece:
    return _Piece(is_drafting=False, status="generated", **kw)


@pytest.mark.parametrize(
    ("piece", "part", "words"),
    [
        (_landed_piece(), "", vm.LANDED_READY),
        (_Piece(is_drafting=False, is_failed=True, status="failed"), "", vm.LANDED_FAILED),
        (
            _landed_piece(failure_detail=f"{KEPT_PREVIOUS_PREFIX} x"),
            "",
            creative_module._DRAFT_FAILED_TOAST,
        ),
        (_landed_piece(), "Una parte no salio.", "Una parte no salio."),
    ],
    ids=["ready", "failed", "kept-previous", "a part kept"],
)
async def test_the_list_notice_says_how_it_really_ended(
    monkeypatch: pytest.MonkeyPatch, piece: _Piece, part: str, words: str
) -> None:
    state, _ = _announcer(monkeypatch, piece, path="/drafts", part=part)
    events = await _announce(state)
    said = _toasts(events)
    # the event shows the JS literal (escaped), inside a repr
    assert len(said) == 1 and json.dumps(words)[1:-1].replace("\\", "\\\\") in said[0]
    assert _toasts(await _announce(state)) == []  # once


@pytest.mark.parametrize("slot", ["_polling_draft_id", "_gen_polling_id"])
async def test_a_live_poll_of_the_piece_speaks_instead(
    monkeypatch: pytest.MonkeyPatch, slot: str
) -> None:
    state, waits = _announcer(monkeypatch, _landed_piece(), path="/drafts")
    setattr(state, slot, _CLIP)
    state._draft_poll_process = state._gen_poll_process = creative_module.PROCESS
    assert await _announce(state) == [] and waits._said == []


@pytest.mark.parametrize(
    "piece",
    [_Piece(), _landed_piece(queue=SimpleNamespace(queued=False, cancelled=True))],
    ids=["still being made", "cancelled"],
)
async def test_nothing_is_said_of_a_piece_that_did_not_land(
    monkeypatch: pytest.MonkeyPatch, piece: _Piece
) -> None:
    state, _ = _announcer(monkeypatch, piece, path="/drafts")
    assert await _announce(state) == []


async def test_a_remade_version_is_said_by_the_poll_on_its_first_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state, waits = _announcer(monkeypatch, _landed_piece(revision=2), path="/drafts")
    waits._claim_landing(_CLIP, 1)
    state._polling_draft_id = _CLIP
    monkeypatch.setattr(CreativeState, "_poll_on_screen", lambda self, clip: False)
    monkeypatch.setattr(wait_module, "clip_avatar_kinds", lambda: {"presenter": True})
    monkeypatch.setattr(creative_module, "clip_avatar_kinds", lambda: {"presenter": True})
    events = [str(e) async for e in CreativeState.poll_draft.fn(_Proxy(state))]  # type: ignore[arg-type]
    assert len(_toasts(events)) == 1


async def test_the_detail_reload_that_finds_it_done_says_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A mixed Clip past five minutes: its parts' list reloads the page at the end."""
    piece = _Piece(clip_mixed=True)
    state, waits = _announcer(monkeypatch, piece, path=f"/drafts/{_CLIP}")

    async def context(self: object) -> tuple[str, str, str]:
        return "", "", ""

    async def nothing(self: object, *a: object) -> None:
        return None

    monkeypatch.setattr(CreativeState, "_route_draft_id", lambda self: UUID(_CLIP))
    monkeypatch.setattr(CreativeState, "_edit_login_context", context)
    monkeypatch.setattr(CreativeState, "_apply_detail", lambda self, v: True)
    monkeypatch.setattr(CreativeState, "_starts_final_poll", lambda self, v: False)
    for name in ("_load_regen_creations", "_load_approval_videos", "_load_recreate_note"):
        monkeypatch.setattr(CreativeState, name, nothing)
    piece.video_draft = SimpleNamespace(expired=False)  # type: ignore[attr-defined]

    async def load() -> list[str]:
        proxy = _Proxy(state)
        return [str(e) async for e in CreativeState.load_draft.fn(proxy)]  # type: ignore[arg-type]

    assert not any("announce_landing" in e for e in await load())  # being made: noted
    assert waits._is_awaited(_CLIP, 1)
    piece.is_drafting, piece.status = False, "drafting-done"
    state._polling_draft_id = ""
    assert any("announce_landing" in e for e in await load())
    assert len(_toasts(await _announce(state))) == 1
    assert not any("announce_landing" in e for e in await load())  # said: silent after


def test_a_wake_that_finds_it_already_read_says_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        CreativeState,
        "router",
        SimpleNamespace(url=SimpleNamespace(path=f"/drafts/{_CLIP}")),
        raising=False,
    )
    state = CreativeState()
    state.draft = _landed_piece()  # type: ignore[assignment]
    assert "announce_landing" in str(CreativeState.wake_clip_poll.fn(state, _CLIP))


# -- the watch and the polls ---------------------------------------------------------------


class _Locked(_Proxy):
    """A proxy with a real lock, shared by the tasks of one test."""

    def __init__(self, state: Any, lock: asyncio.Lock) -> None:
        super().__init__(state)
        object.__setattr__(self, "_lock", lock)

    async def __aenter__(self) -> _Locked:
        await object.__getattribute__(self, "_lock").acquire()
        return self

    async def __aexit__(self, *exc: object) -> None:
        object.__getattribute__(self, "_lock").release()


async def test_two_taps_at_once_charge_once(monkeypatch: pytest.MonkeyPatch) -> None:
    _screen(monkeypatch, path="/create")
    done: list[object] = []
    monkeypatch.setattr(wait_module, "acting_user_id", lambda tenant_id: _USER)
    monkeypatch.setattr(wait_module, "retry_clip_avatar", lambda *a: done.append(a))
    real = asyncio.to_thread

    async def slow(fn: Any, *args: Any) -> Any:
        await asyncio.sleep(0.02)
        return await real(fn, *args)

    monkeypatch.setattr(wait_module.asyncio, "to_thread", slow)
    block = str(uuid4())
    state = ClipWaitState()
    state.blocks = [_failed_row(_CLIP, block)]
    lock = asyncio.Lock()

    async def tap() -> None:
        proxy = _Locked(state, lock)
        [e async for e in ClipWaitState.retry.fn(proxy, _CLIP, block)]  # type: ignore[arg-type]

    await asyncio.gather(tap(), tap())
    assert len(done) == 1 and state.busy_block == ""


async def _act_on(
    monkeypatch: pytest.MonkeyPatch, *, retry: bool, refused: bool, path: str = "/create"
) -> tuple[ClipWaitState, str, list[str]]:
    _screen(monkeypatch, path=path)
    monkeypatch.setattr(wait_module, "acting_user_id", lambda tenant_id: _USER)

    def act(*a: object) -> None:
        if refused:
            raise RuntimeError("no")

    monkeypatch.setattr(wait_module, "retry_clip_avatar", act)
    monkeypatch.setattr(wait_module, "remove_clip_avatar", act)
    block = str(uuid4())
    state = ClipWaitState()
    state._target, state._token = _CLIP, "the old watch"
    state.blocks = [_failed_row(_CLIP, block)]
    handler = ClipWaitState.retry if retry else ClipWaitState.remove
    events = [str(e) async for e in handler.fn(_Proxy(state), _CLIP, block)]  # type: ignore[arg-type]
    return state, block, events


@pytest.mark.parametrize("retry", [True, False])
async def test_a_refusal_gives_the_focus_back_to_the_tapped_button_and_is_said_once(
    monkeypatch: pytest.MonkeyPatch, retry: bool
) -> None:
    state, block, events = await _act_on(monkeypatch, retry=retry, refused=True)
    tapped = f"q-{'retry' if retry else 'remove'}-{block}"
    focus = [e for e in events if "getElementById" in e]
    assert len(focus) == 1 and tapped in focus[0]
    assert focus[0].index(tapped) < focus[0].index("q-clip-wait-state-")
    assert len(_toasts(events)) == 1 and state.announcement == ""


@pytest.mark.parametrize("retry", [True, False])
async def test_after_an_action_the_focus_waits_for_the_next_read(
    monkeypatch: pytest.MonkeyPatch, retry: bool
) -> None:
    state, _, events = await _act_on(monkeypatch, retry=retry, refused=False)
    assert not any("getElementById" in e for e in events) and _toasts(events) == []
    assert state.announcement == (vm.RETRIED_LINE if retry else vm.WAIT_REMOVED_LINE)
    assert (state._focus_after, state._focus_old) == (_CLIP, "the old watch")
    _reads(monkeypatch, "waiting_blocks" if retry else "assembling")
    monkeypatch.setattr(wait_module, "POLL_MAX_SECONDS", -1)
    watched = [str(e) for e in await _watch(state)]
    focus = [e for e in watched if "getElementById" in e]
    assert len(focus) == 1 and f"q-clip-wait-state-{_CLIP}" in focus[0]
    assert state._focus_after == "" and state.cards[_CLIP]["state"] != "block_failed"


@pytest.mark.parametrize(("path", "asks"), [(f"/drafts/{_CLIP}", True), ("/create", False)])
async def test_an_action_on_the_detail_reads_the_parts_list_again(
    monkeypatch: pytest.MonkeyPatch, path: str, asks: bool
) -> None:
    _, _, events = await _act_on(monkeypatch, retry=False, refused=False, path=path)
    assert any("ClipPartsWaitState.resume" in e for e in events) is asks


async def test_an_action_finishing_on_another_screen_restarts_that_screens_watch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _screen(monkeypatch, path="/create")
    monkeypatch.setattr(wait_module, "acting_user_id", lambda tenant_id: _USER)
    state = ClipWaitState()
    state._target = _CLIP
    block = str(uuid4())
    state.blocks = [_failed_row(_CLIP, block)]

    def act(*a: object) -> None:
        state._target = ""  # the list's watch started meanwhile
        monkeypatch.setattr(ClipWaitState, "_path", lambda self: "/drafts")

    monkeypatch.setattr(wait_module, "retry_clip_avatar", act)
    proxy = _Proxy(state)
    events = [str(e) async for e in ClipWaitState.retry.fn(proxy, _CLIP, block)]  # type: ignore[arg-type]
    assert not any("watch_clip" in e for e in events)
    assert any("ClipWaitState.watch at" in e for e in events)
    # a late `watch_clip` for a Clip no longer on screen never takes the list's turn
    state._token = "the list's"
    assert await _watch(state) == [] and state._token == "the list's"


async def test_the_poll_frees_its_slot_as_it_decides_to_go(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _poller(monkeypatch, _waiting_in("block_failed"))
    state.draft = _Piece()  # type: ignore[assignment]
    state._polling_draft_id = _CLIP
    monkeypatch.setattr(creative_module, "_POLL_BUDGET_SECONDS", 0.0)
    slots: list[tuple[str, str]] = []
    async for event in CreativeState.poll_draft.fn(state):
        slots.append((str(event), state._polling_draft_id))
        if "announce_landing" in str(event):
            state._polling_draft_id = _CLIP  # a wake starts the next poll meanwhile
    assert state._polling_draft_id == _CLIP  # the old one leaves its slot alone
    assert [slot for event, slot in slots if "announce_landing" in event] == [""]


@pytest.mark.parametrize("screen", ["detail", "generator"])
async def test_the_time_starts_again_when_the_video_starts_being_put_together(
    monkeypatch: pytest.MonkeyPatch, screen: str
) -> None:
    waits = _waiting_in("waiting_blocks")
    state = _poller(monkeypatch, waits)
    clock = [0.0]
    monkeypatch.setattr(
        creative_module, "time", SimpleNamespace(monotonic=lambda: clock[0], time=time.time)
    )
    reads: list[int] = []

    def detail(*a: object) -> _Piece:
        reads.append(1)
        if len(reads) == 1:
            return _Piece()
        if len(reads) == 2:  # over the budget, and the avatars are made
            clock[0] += 5000
            waits.cards = {_CLIP: vm.wait_card(_wait("assembling"))}
            return _Piece()
        return _landed_piece()

    async def no_price(self: object, tenant_id: UUID, draft_id: str) -> list[Any]:
        return []

    monkeypatch.setattr(creative_module, "draft_detail", detail)
    monkeypatch.setattr(creative_module, "_GEN_POLL_SECONDS", 0.0)
    monkeypatch.setattr(CreativeState, "_sync_catalog_price", no_price)
    monkeypatch.setattr(CreativeState, "_shows_why_on_screen", lambda self, clip: False)

    async def nothing(self: object, *a: object) -> None:
        return None

    for name in ("_load_regen_creations", "_load_approval_videos", "_load_recreate_note"):
        monkeypatch.setattr(CreativeState, name, nothing)
    if screen == "detail":
        state._polling_draft_id = _CLIP
        piece = _Piece()
        piece.video_draft = SimpleNamespace(expired=False)  # type: ignore[attr-defined]
        monkeypatch.setattr(CreativeState, "_apply_detail", lambda self, v: True)
        monkeypatch.setattr(_Piece, "video_draft", SimpleNamespace(expired=False), raising=False)
        [e async for e in CreativeState.poll_draft.fn(_Proxy(state))]  # type: ignore[arg-type]
    else:
        state.gen_draft_id = _CLIP
        [e async for e in CreativeState.poll_generator.fn(_Proxy(state))]  # type: ignore[arg-type]
    assert len(reads) == 3  # it read on instead of giving up
    assert not state.poll_timed_out and not state.gen_timed_out


async def test_a_newer_generator_poll_takes_over(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _poller(monkeypatch, ClipWaitState())
    state.gen_draft_id = _CLIP
    monkeypatch.setattr(creative_module, "_GEN_POLL_SECONDS", 0.0)
    reads: list[str] = []

    def detail(*a: object) -> _Piece:
        reads.append(state._gen_poll_token)
        if len(reads) == 1:
            state._gen_poll_token = "newer"  # what a second `poll_generator` writes
            state._gen_polling_id = _CLIP
        return _landed_piece()

    monkeypatch.setattr(creative_module, "draft_detail", detail)
    events = [str(e) async for e in CreativeState.poll_generator.fn(_Proxy(state))]  # type: ignore[arg-type]
    assert len(reads) == 1 and state.gen_draft is None and _toasts(events) == []
    assert state._gen_polling_id == _CLIP  # the newer one is still live


async def test_a_generator_poll_leaving_the_piece_hands_its_end_over(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _poller(monkeypatch, ClipWaitState())
    state.gen_draft_id = _CLIP
    monkeypatch.setattr(creative_module, "_GEN_POLL_SECONDS", 0.0)
    reads: list[int] = []

    def detail(*a: object) -> _Piece:
        reads.append(1)
        if len(reads) == 2:
            state.gen_draft_id = ""  # back to the form
        return _Piece()

    monkeypatch.setattr(creative_module, "draft_detail", detail)
    events = [str(e) async for e in CreativeState.poll_generator.fn(_Proxy(state))]  # type: ignore[arg-type]
    assert any("announce_landing" in e for e in events)
    assert state._gen_polling_id == ""


# -- the screen ----------------------------------------------------------------------------


def test_a_refusal_is_read_once_and_the_state_takes_the_focus() -> None:
    box = str(clip_wait_box(CreativeState.gen_draft_id))
    assert "alert" not in box.replace("triangle-alert", "").replace("TriangleAlert", "")
    assert "q-clip-wait-state-" in box and "tabIndex:-1" in box


def test_the_queue_is_not_announced_beside_the_box() -> None:
    from . import creative_pages as pages

    badge = str(pages._detail_status())
    assert vm.ATTENTION in badge or json.dumps(vm.ATTENTION)[1:-1] in badge


# -- the words and the box the founder approved --------------------------------------------


def _said(events: list[Any]) -> str:
    """The events as the browser gets them, with the accents readable."""
    text = " ".join(str(e) for e in events)
    return re.sub(r"\\+u([0-9a-f]{4})", lambda m: chr(int(m[1], 16)), text)


def _split(events: list[Any]) -> tuple[str, str]:
    """(the toast, the browser's notification)."""
    return _said(events[:1]), _said(events[1:2])


@pytest.mark.parametrize("buttons", [True, False])
async def test_a_failed_avatar_says_what_to_tap_only_beside_its_buttons(
    monkeypatch: pytest.MonkeyPatch, buttons: bool
) -> None:
    _screen(monkeypatch, path="/drafts")

    async def ids(self: ClipWaitState) -> tuple[UUID | None, list[str]]:
        return _TENANT, [_CLIP]

    monkeypatch.setattr(ClipWaitState, "_ids", ids)
    row = _failed_row(_CLIP, str(uuid4()))
    if not buttons:
        row |= {"retry": "", "remove": ""}
    state = ClipWaitState()

    def show(self: ClipWaitState, read: object) -> list[str]:
        self.blocks = [row]
        self._states = {_CLIP: "block_failed"}
        return [_CLIP]

    monkeypatch.setattr(ClipWaitState, "_show", show)
    _reads(monkeypatch, "block_failed")
    events = [e async for e in ClipWaitState.watch.fn(_Proxy(state))]  # type: ignore[arg-type]
    toast, away = _split(events)
    words = vm.LANDED_BLOCK_FAILED_HERE if buttons else vm.LANDED_BLOCK_FAILED
    # said once: the toast is a polite live region, the watch's own one stays quiet
    assert words in toast and state.announcement == ""
    assert len(_toasts([str(e) for e in events])) == 1
    assert vm.LANDED_BLOCK_FAILED in away


@pytest.mark.parametrize(
    ("piece", "outcome", "here", "words", "away"),
    [
        (_landed_piece(), "ready", False, vm.LANDED_READY_HERE, vm.LANDED_READY),
        (
            _Piece(is_drafting=False, is_failed=True, status="failed"),
            "failed",
            True,
            vm.LANDED_FAILED_HERE,
            vm.LANDED_FAILED,
        ),
        (
            _Piece(is_drafting=False, is_failed=True, status="failed"),
            "failed",
            False,
            vm.LANDED_FAILED,
            vm.LANDED_FAILED,
        ),
    ],
    ids=["ready", "failed, explained here", "failed, not explained"],
)
def test_the_first_video_has_its_own_words_on_its_page(
    piece: _Piece, outcome: str, here: bool, words: str, away: str
) -> None:
    toast, notice = _split(
        creative_module.landing_events("detail", outcome, "", piece, detail_above=here)  # type: ignore[arg-type]
    )
    assert words in toast and away in notice


@pytest.mark.parametrize("outcome", ["ready", "failed"])
def test_a_new_version_of_a_made_video_keeps_its_words(outcome: str) -> None:
    piece = _landed_piece(is_failed=outcome == "failed")
    piece.versions = (
        SimpleNamespace(available=True, current=False),
        SimpleNamespace(available=True, current=True),
    )  # type: ignore[attr-defined]
    toast, _ = _split(creative_module.landing_events("detail", outcome, "", piece))  # type: ignore[arg-type]
    words = (
        creative_module._DRAFT_READY_TOAST
        if outcome == "ready"
        else creative_module._DRAFT_FAILED_TOAST
    )
    assert words in toast


def test_a_mixed_clip_waiting_for_an_avatar_has_its_box_over_the_parts() -> None:
    from . import creative_pages as pages

    screen = str(pages._clip_being_made())
    box, parts = screen.index("q-clip-wait-state-"), screen.index("q-clip-parts-status")
    assert box < parts
    # one condition shows the box, takes the link away and hushes «en fila»
    for clip in (CreativeState.draft.draft_id, ClipPartsWaitState.draft_id):
        assert str(avatar_waiting(clip)) in screen
    assert str(avatar_waiting(CreativeState.draft.draft_id)) in str(pages._single_piece_detail())


@pytest.mark.parametrize(
    ("server", "box", "line"),
    [
        ("waiting_blocks", True, parts_vm.STATUS_AVATAR_ONE),  # from the start / retried
        ("block_failed", True, parts_vm.STATUS_AVATAR_ONE),
        ("assembling", False, parts_vm.STATUS_READY_ONE),  # removed, or made
    ],
)
def test_the_box_of_a_mixed_clip_follows_the_avatars_wait(
    server: str, box: bool, line: str
) -> None:
    card = vm.wait_card(_wait(server))
    assert (card["state"] in AVATAR_WAITING) is box
    if server == "waiting_blocks":
        assert card["text"] == vm.LEARNING_LINE
    made = [SimpleNamespace(state=parts_vm.READY)]
    assert parts_vm.status_line(made, avatar_pending=box) == line  # type: ignore[arg-type]


def test_with_parts_still_to_make_and_the_avatar_made_the_box_leaves() -> None:
    card = vm.wait_card(_wait("assembling"))  # the server's state once the avatar is made
    assert card["state"] not in AVATAR_WAITING
    rows = [SimpleNamespace(state=parts_vm.CREATING)]
    assert parts_vm.status_line(rows) == parts_vm.STATUS_CREATING.format(done=0, total=1)  # type: ignore[arg-type]


# -- the second review ---------------------------------------------------------------------


@pytest.mark.parametrize("failed", [False, True])
async def test_the_create_poll_words_the_screen_the_owner_is_on(
    monkeypatch: pytest.MonkeyPatch, failed: bool
) -> None:
    piece = _Piece(is_drafting=False, is_failed=failed, status="failed" if failed else "generated")
    state, _ = _announcer(monkeypatch, piece, path=f"/drafts/{_CLIP}")
    state.gen_draft_id = _CLIP

    async def no_price(self: object, tenant_id: UUID, draft_id: str) -> list[Any]:
        return []

    monkeypatch.setattr(CreativeState, "_sync_catalog_price", no_price)
    monkeypatch.setattr(
        CreativeState, "_apply_detail", lambda self, v: setattr(self, "draft", v) or True
    )
    # the page's own words: it is shown the piece this poll read
    monkeypatch.setattr(
        CreativeState,
        "_shows_why_on_screen",
        lambda self, clip: self.draft is not None and self.draft.is_failed,
    )
    events = [e async for e in CreativeState.poll_generator.fn(_Proxy(state))]  # type: ignore[arg-type]
    said = _said([e for e in events if "toast" in str(e).lower()])
    assert (vm.LANDED_FAILED_HERE if failed else vm.LANDED_READY_HERE) in said
    assert creative_module._GEN_READY_TOAST not in said


def _version(*, available: bool, current: bool) -> SimpleNamespace:
    return SimpleNamespace(available=available, current=current)


@pytest.mark.parametrize(
    ("outcome", "versions"),
    [
        ("failed", (_version(available=False, current=False),)),
        (
            "ready",
            (_version(available=False, current=False), _version(available=True, current=True)),
        ),
    ],
    ids=["the first one fails", "the first fails, the second comes out"],
)
def test_a_failed_attempt_is_not_an_earlier_video(
    outcome: str, versions: tuple[SimpleNamespace, ...]
) -> None:
    piece = _landed_piece(is_failed=outcome == "failed")
    piece.versions = versions  # type: ignore[attr-defined]
    toast, _ = _split(
        creative_module.landing_events("detail", outcome, "", piece, detail_above=True)  # type: ignore[arg-type]
    )
    assert (vm.LANDED_FAILED_HERE if outcome == "failed" else vm.LANDED_READY_HERE) in _said(
        [toast]
    )


@pytest.mark.parametrize("failures", [2, 3])
async def test_a_database_blip_does_not_lose_the_notice(
    monkeypatch: pytest.MonkeyPatch, failures: int
) -> None:
    state, _ = _announcer(monkeypatch, _landed_piece(), path="/drafts")
    monkeypatch.setattr(creative_module, "_LANDING_READ_PAUSE_SECONDS", 0.0)
    reads: list[int] = []

    def detail(*a: object) -> _Piece:
        reads.append(1)
        if len(reads) <= failures:
            raise SQLAlchemyError("blip")
        return _landed_piece()

    monkeypatch.setattr(creative_module, "draft_detail", detail)
    said = _toasts(await _announce(state))
    assert len(said) == (1 if failures == 2 else 0) and len(reads) == 3


@pytest.mark.parametrize("slot", ["_polling_draft_id", "_gen_polling_id"])
async def test_a_poll_saved_by_another_process_does_not_keep_it_quiet(
    monkeypatch: pytest.MonkeyPatch, slot: str
) -> None:
    state, _ = _announcer(monkeypatch, _landed_piece(), path="/drafts")
    setattr(state, slot, _CLIP)
    stamp = "_gen_poll_process" if slot == "_gen_polling_id" else "_draft_poll_process"
    setattr(state, stamp, "a process that is gone")
    assert len(_toasts(await _announce(state))) == 1


async def test_a_rebuilt_clip_is_still_an_avatar_clip(monkeypatch: pytest.MonkeyPatch) -> None:
    """Its brief no longer says so: what was seen in the session does."""
    waits = ClipWaitState()
    state = _poller(monkeypatch, waits)
    monkeypatch.setattr(creative_module, "clip_avatar_kinds", lambda: {"presenter": True})
    rebuilt = _landed_piece(clip_avatars=False)
    assert not await state._is_avatar_clip(_CLIP, rebuilt)  # type: ignore[arg-type]
    waits._await_landing(_CLIP, 1)
    assert await state._is_avatar_clip(_CLIP, rebuilt)  # type: ignore[arg-type]


async def test_a_poll_that_lets_go_of_a_rebuilt_clip_hands_its_end_over(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    waits = ClipWaitState()
    waits._await_landing(_CLIP, 1)
    state = _poller(monkeypatch, waits)
    monkeypatch.setattr(creative_module, "clip_avatar_kinds", lambda: {"presenter": True})
    state.draft = _Piece(clip_avatars=False)  # type: ignore[assignment]
    state._polling_draft_id = _CLIP
    monkeypatch.setattr(creative_module, "_POLL_BUDGET_SECONDS", 0.0)
    events = [str(e) async for e in CreativeState.poll_draft.fn(state)]
    assert any("announce_landing" in e for e in events)


def test_a_wake_on_create_with_the_piece_already_done_says_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        CreativeState,
        "router",
        SimpleNamespace(url=SimpleNamespace(path="/create")),
        raising=False,
    )
    state = CreativeState()
    state.gen_draft_id = _CLIP
    state.gen_draft = _landed_piece()  # type: ignore[assignment]
    state.generator_view = "result"
    assert "announce_landing" in str(CreativeState.wake_clip_poll.fn(state, _CLIP))


def test_the_queue_notice_hides_beside_the_box_on_both_screens() -> None:
    from . import content_generator, creative_pages
    from .queue_notice import queue_notice

    for piece, making, screen in (
        (
            CreativeState.draft,
            CreativeState.draft.is_drafting,
            creative_pages._single_piece_detail(),
        ),
        (
            CreativeState.gen_draft,
            CreativeState.gen_is_drafting,
            content_generator._result_view(),
        ),
    ):
        clip = piece.draft_id if piece is CreativeState.draft else CreativeState.gen_draft_id
        hidden = rx.cond(
            making & avatar_waiting(clip),
            rx.fragment(),
            queue_notice(piece.queue, piece.draft_id),
        )
        assert str(hidden) in str(screen)


@pytest.mark.parametrize(
    ("path", "tab", "cards", "seen"),
    [
        ("/drafts", VIEW_POSTS, [_CLIP], True),
        ("/drafts", VIEW_POSTS, [], False),  # a filter hides the card
        ("/drafts", "stickers", [_CLIP], False),
        ("/create", VIEW_POSTS, [_CLIP], False),  # the list's watch outliving its screen
    ],
    ids=["on screen", "filtered out", "other tab", "other screen"],
)
async def test_the_box_counts_only_when_the_state_knows_it_is_on_screen(
    monkeypatch: pytest.MonkeyPatch, path: str, tab: str, cards: list[str], seen: bool
) -> None:
    gallery = _screen(monkeypatch, path=path).gallery
    gallery.view, gallery.visible = tab, [SimpleNamespace(post_id=c) for c in cards]
    assert await ClipWaitState()._in_view("", [_CLIP]) == ([_CLIP] if seen else [])


@pytest.mark.parametrize(
    ("view", "seen"), [("result", True), ("topic", False)], ids=["result", "the form"]
)
async def test_the_create_box_is_on_screen_only_on_the_result(
    monkeypatch: pytest.MonkeyPatch, view: str, seen: bool
) -> None:
    _screen(monkeypatch, path="/create").generator_view = view
    assert await ClipWaitState()._in_view(_CLIP, [_CLIP]) == ([_CLIP] if seen else [])


# -- the short review ----------------------------------------------------------------------


@pytest.mark.parametrize(("process", "starts"), [("gone", True), (None, False)])
def test_a_wake_restarts_the_poll_only_over_a_dead_one(
    monkeypatch: pytest.MonkeyPatch, process: str | None, starts: bool
) -> None:
    monkeypatch.setattr(
        CreativeState,
        "router",
        SimpleNamespace(url=SimpleNamespace(path=f"/drafts/{_CLIP}")),
        raising=False,
    )
    state = CreativeState()
    state.draft = _Piece()  # type: ignore[assignment]
    state._polling_draft_id = _CLIP
    state._draft_poll_process = process or creative_module.PROCESS
    assert (CreativeState.wake_clip_poll.fn(state, _CLIP) is not None) is starts
    assert state._draft_poll_process == creative_module.PROCESS


@pytest.mark.parametrize(("process", "starts"), [("gone", True), (None, False)])
async def test_opening_the_piece_restarts_the_poll_only_over_a_dead_one(
    monkeypatch: pytest.MonkeyPatch, process: str | None, starts: bool
) -> None:
    state, _ = _announcer(monkeypatch, _Piece(), path=f"/drafts/{_CLIP}")

    async def context(self: object) -> tuple[str, str, str]:
        return "", "", ""

    async def nothing(self: object, *a: object) -> None:
        return None

    monkeypatch.setattr(CreativeState, "_route_draft_id", lambda self: UUID(_CLIP))
    monkeypatch.setattr(CreativeState, "_edit_login_context", context)
    monkeypatch.setattr(CreativeState, "_apply_detail", lambda self, v: True)
    monkeypatch.setattr(CreativeState, "_starts_final_poll", lambda self, v: False)
    for name in ("_load_regen_creations", "_load_approval_videos", "_load_recreate_note"):
        monkeypatch.setattr(CreativeState, name, nothing)
    piece = _Piece()
    piece.video_draft = SimpleNamespace(expired=False)  # type: ignore[attr-defined]
    monkeypatch.setattr(creative_module, "draft_detail", lambda *a: piece)
    state._polling_draft_id = _CLIP
    state._draft_poll_process = process or creative_module.PROCESS
    events = [str(e) async for e in CreativeState.load_draft.fn(_Proxy(state))]  # type: ignore[arg-type]
    assert any("poll_draft" in e for e in events) is starts


@pytest.mark.parametrize(
    ("path", "before", "after", "asks"),
    [
        (f"/drafts/{_CLIP}", "waiting_blocks", "assembling", True),
        (f"/drafts/{_CLIP}", "block_failed", "assembling", True),
        (f"/drafts/{_CLIP}", "waiting_blocks", "block_failed", False),
        (f"/drafts/{_CLIP}", "assembling", "assembling", False),
        ("/create", "waiting_blocks", "assembling", False),
    ],
)
async def test_the_parts_list_is_read_again_as_the_avatar_is_made(
    monkeypatch: pytest.MonkeyPatch, path: str, before: str, after: str, asks: bool
) -> None:
    _screen(monkeypatch, path=path)
    _reads(monkeypatch, after)
    monkeypatch.setattr(wait_module, "POLL_MAX_SECONDS", -1)
    state = ClipWaitState()
    state._states = {_CLIP: before}
    proxy = _Proxy(state)
    events = [str(e) async for e in ClipWaitState.watch_clip.fn(proxy, _CLIP)]  # type: ignore[arg-type]
    assert any("ClipPartsWaitState.resume" in e for e in events) is asks


async def test_no_focus_is_kept_for_a_clip_no_longer_on_screen(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _screen(monkeypatch, path="/create")
    monkeypatch.setattr(wait_module, "acting_user_id", lambda tenant_id: _USER)
    block = str(uuid4())
    state = ClipWaitState()
    state._target = _CLIP
    state.blocks = [_failed_row(_CLIP, block)]

    def act(*a: object) -> None:
        monkeypatch.setattr(ClipWaitState, "_path", lambda self: "/brand")

    monkeypatch.setattr(wait_module, "retry_clip_avatar", act)
    [e async for e in ClipWaitState.retry.fn(_Proxy(state), _CLIP, block)]  # type: ignore[arg-type]
    assert state._focus_after == ""


def test_the_focus_never_takes_what_the_owner_holds() -> None:
    script = str(wait_module._focus_state(_CLIP))
    assert "!held || held === document.body" in script and "had" not in script
