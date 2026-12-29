"""m-25419940: «sigue en camino» is only said while something keeps reading. Every screen
reads once a minute, stops when it is left or at the limit, and then drops the notice.
State only; no database, no vendor."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from qualify_api.creative.part_progress import PartAction, PartState

from . import (
    clip_parts_wait_vm,
    clip_wait_state,
    content_generator,
    creative_pages,
    creative_provider,
    generation_state,
)
from . import creative_state as creative_module
from . import part_progress_state as parts_module
from .creative_state import _POLL_TIMEOUT, CreativeState
from .test_clip_avatar_screens import _CLIP, _failed_row, _screen, _wait, _watch
from .test_draft_detail_parts import PARENT, _creative, _drain, _parent
from .test_generator_campaign import _Proxy
from .test_part_progress_state import backend, mounted, poll, progress  # noqa: F401
from .test_preview_recovery_ui import PIECE, _row

MINUTE = creative_provider.PREVIEW_POLL_SECONDS
LIMIT = 3 * MINUTE


class _Clock:
    """A clock that only moves when a poll sleeps; `on_sleep` runs while it does."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, module: Any) -> None:
        self.now = 1000.0
        self.slept: list[float] = []
        self.on_sleep: Callable[[], None] = lambda: None
        clock = SimpleNamespace(monotonic=lambda: self.now, time=lambda: self.now)
        monkeypatch.setattr(module, "time", clock)
        monkeypatch.setattr(module.asyncio, "sleep", self.sleep)
        monkeypatch.setattr(module, "PREVIEW_POLL_MAX_SECONDS", LIMIT)

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds
        assert len(self.slept) < 50, "the poll never stopped"
        self.on_sleep()


def test_the_screens_give_up_when_the_finals_do() -> None:
    assert creative_provider.PREVIEW_POLL_SECONDS == 60
    assert (
        creative_provider.PREVIEW_POLL_MAX_SECONDS
        == creative_provider.FINAL_RECOVERY_POLL_WINDOW_SECONDS
    )


# -- the publication and «Crear publicación» ---------------------------------------------


def _video(status: str = "drafting", *, recovering: bool = False) -> Any:
    return replace(_parent(status), kind="post", recovering=recovering)


def _page(
    monkeypatch: pytest.MonkeyPatch, path: str, *reads: Any
) -> tuple[CreativeState, _Clock, SimpleNamespace, list[Any]]:
    state = _creative(monkeypatch, PARENT)
    url = SimpleNamespace(path=path, query_parameters={})
    monkeypatch.setattr(CreativeState, "router", SimpleNamespace(url=url), raising=False)
    clock = _Clock(monkeypatch, creative_module)
    queue, seen = list(reads), []

    def detail(tenant: Any, draft: Any) -> Any:
        seen.append(draft)
        return queue.pop(0) if len(queue) > 1 else queue[0]

    async def nothing(self: Any, *args: Any) -> list[Any]:
        return []

    monkeypatch.setattr(creative_module, "draft_detail", detail)
    monkeypatch.setattr(creative_module, "_generation_done_events", lambda *a, **k: [])
    monkeypatch.setattr(CreativeState, "_sync_catalog_price", nothing)
    return state, clock, url, seen


async def _detail_poll(
    monkeypatch: pytest.MonkeyPatch, *reads: Any
) -> tuple[CreativeState, _Clock, SimpleNamespace, list[Any]]:
    state, clock, url, seen = _page(monkeypatch, f"/drafts/{PARENT}", *reads)
    state.draft = _video(recovering=True)
    state._take_draft_poll(str(PARENT))
    clock.on_sleep = lambda: setattr(state, "_final_seen_at", clock.now)  # the tab is open
    return state, clock, url, seen


async def test_the_publication_reads_each_minute_until_the_video_arrives(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    waiting = _video(recovering=True)
    state, clock, _, _ = await _detail_poll(monkeypatch, waiting, _video("generated"))
    monkeypatch.setattr(creative_module, "_POLL_BUDGET_SECONDS", 1.0)
    await _drain(CreativeState.poll_draft.fn(_Proxy(state)))
    assert clock.slept == [MINUTE, MINUTE]
    assert state.draft.status == "generated" and not state.poll_timed_out


async def test_at_the_limit_the_publication_says_the_usual_thing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state, clock, _, _ = await _detail_poll(monkeypatch, _video(recovering=True))
    await _drain(CreativeState.poll_draft.fn(_Proxy(state)))
    assert clock.slept == [MINUTE] * 3
    assert not state.draft.recovering and state.poll_timed_out
    assert state.detail_error == _POLL_TIMEOUT and state._polling_draft_id == ""


async def test_leaving_the_publication_ends_its_slow_poll(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state, clock, url, seen = await _detail_poll(monkeypatch, _video(recovering=True))
    clock.on_sleep = lambda: setattr(url, "path", "/drafts")
    await _drain(CreativeState.poll_draft.fn(_Proxy(state)))
    assert clock.slept == [MINUTE] and seen == [] and state._polling_draft_id == ""


async def test_a_newer_poll_takes_the_slot_from_the_slow_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state, clock, _, seen = await _detail_poll(monkeypatch, _video(recovering=True))
    clock.on_sleep = lambda: state._take_draft_poll(str(PARENT))
    await _drain(CreativeState.poll_draft.fn(_Proxy(state)))
    assert clock.slept == [MINUTE] and seen == []
    assert state._polling_draft_id == str(PARENT)


def _create(
    monkeypatch: pytest.MonkeyPatch, *reads: Any
) -> tuple[CreativeState, _Clock, SimpleNamespace, list[Any]]:
    state, clock, url, seen = _page(monkeypatch, "/create", *reads)
    state.gen_draft_id = str(PARENT)
    state.generator_view = "result"
    clock.on_sleep = lambda: setattr(state, "_final_seen_at", clock.now)  # the tab is open
    return state, clock, url, seen


async def _generator(state: CreativeState) -> None:
    await _drain(CreativeState.poll_generator.fn(_Proxy(state)))


async def test_crear_reads_each_minute_and_paints_the_lost_video(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lost = replace(_video("failed"), is_failed=True)
    state, clock, _, _ = _create(monkeypatch, _video(recovering=True), lost)
    await _generator(state)
    assert clock.slept == [MINUTE]
    assert state.gen_draft is not None and state.gen_draft.is_failed


async def test_at_the_limit_crear_says_the_usual_thing(monkeypatch: pytest.MonkeyPatch) -> None:
    state, clock, _, _ = _create(monkeypatch, _video(recovering=True))
    await _generator(state)
    assert clock.slept == [MINUTE] * 3
    assert state.gen_draft is not None and not state.gen_draft.recovering
    assert state.gen_timed_out and state._gen_polling_id == ""


async def test_leaving_crear_ends_the_poll_and_coming_back_starts_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state, clock, url, seen = _create(monkeypatch, _video(recovering=True))
    clock.on_sleep = lambda: setattr(url, "path", "/drafts")
    await _generator(state)
    assert clock.slept == [MINUTE] and len(seen) == 2 and state._gen_polling_id == ""
    resume = CreativeState.resume_recovery_poll.fn
    assert resume(state) == CreativeState.poll_generator
    state._gen_polling_id = str(PARENT)
    state._gen_poll_process = creative_module.PROCESS
    assert resume(state) is None  # one poll per screen
    state._gen_polling_id = ""
    state.gen_draft = _video()
    assert resume(state) is None


async def test_leaving_crear_drops_a_pending_price_and_says_it_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state, clock, url, _ = _create(monkeypatch, _video(recovering=True))
    monkeypatch.setattr(creative_module, "price_kept_text", lambda before: f"KEPT {before}")
    state._price_pending = {"draft_id": str(PARENT), "before": "10"}
    clock.on_sleep = lambda: setattr(url, "path", "/drafts")
    first = await _drain(CreativeState.poll_generator.fn(_Proxy(state)))
    assert sum("KEPT 10" in str(event) for event in first) == 1  # one toast
    assert state._price_pending == {}
    url.path = "/create"
    assert CreativeState.resume_recovery_poll.fn(state) == CreativeState.poll_generator
    again = await _drain(CreativeState.poll_generator.fn(_Proxy(state)))
    assert "KEPT" not in str(again)


async def test_a_closed_tab_ends_the_slow_polls_and_a_heartbeat_starts_them_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state, clock, _, seen = await _detail_poll(monkeypatch, _video(recovering=True))
    clock.on_sleep = lambda: None  # no heartbeat
    await _drain(CreativeState.poll_draft.fn(_Proxy(state)))
    # it read before giving up: a background tab that beats late is not left without reads
    assert clock.slept == [MINUTE] and len(seen) == 1 and state._polling_draft_id == ""
    beat = CreativeState.final_wait_heartbeat.fn
    assert beat(state) == [CreativeState.poll_draft]
    assert beat(state) == []  # one poll per screen

    state, clock, _, seen = _create(monkeypatch, _video(recovering=True))
    state._final_seen_at = 0.0
    clock.on_sleep = lambda: None
    await _generator(state)
    assert clock.slept == [MINUTE] and len(seen) == 2 and state._gen_polling_id == ""
    assert beat(state) == [CreativeState.resume_recovery_poll]
    for screen in (content_generator._waiting(), creative_pages.draft_detail_index()):
        assert "final_wait_heartbeat" in str(screen)


# -- the avatar card and the parts ---------------------------------------------------------


async def test_the_avatar_card_reads_each_minute_and_stops_saying_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _screen(monkeypatch, path="/create")
    monkeypatch.setattr(clip_wait_state, "clip_avatar_kinds", lambda: {"presenter": True})
    monkeypatch.setattr(clip_wait_state, "clip_avatar_day", lambda tenant: (0, 3))
    monkeypatch.setattr(clip_wait_state, "clip_retry_previews", lambda tenant: None)
    clock = _Clock(monkeypatch, clip_wait_state)

    def waits(tenant_id: Any, ids: list[str]) -> dict[str, dict[str, Any]]:
        card = clip_wait_state.clip_avatar_vm.wait_card(_wait("waiting_blocks"), recovering=True)
        return {ids[0]: {"card": card, "blocks": [_failed_row(ids[0], "b")]}}

    monkeypatch.setattr(clip_wait_state, "clip_waits", waits)
    state = clip_wait_state.ClipWaitState()
    await _watch(state)
    assert clock.slept == [MINUTE] * 4
    assert state.cards[_CLIP]["text"] == clip_wait_state.clip_avatar_vm.LEARNING_LINE


async def test_the_parts_read_each_minute_and_stop_saying_it(
    backend: SimpleNamespace,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = _Clock(monkeypatch, parts_module)
    backend.reads = [progress(_row(PartState.CREATING, recovering=True))]
    state = mounted()
    await poll(state)
    assert clock.slept == [MINUTE] * 4
    assert state.recovering_line == ""
    assert PIECE not in [row.detail for row in state.rows]


# -- what suppresses it, and the menu's loop -----------------------------------------------


def _ai(state: str, **extra: Any) -> creative_provider.ClipWaitPart:
    return creative_provider.ClipWaitPart(
        str(uuid4()), extra.pop("slot", 1), "reference", state, **extra
    )


def test_an_ai_part_says_it_only_when_nothing_waits_for_the_owner() -> None:
    coming = _ai("creating", recovering=True)
    failed = _ai("failed", slot=2, actions=("retry",))
    for rows in (
        clip_parts_wait_vm.rows([coming, failed]),
        clip_parts_wait_vm.rows([coming], avatar_failed=True),
    ):
        assert not rows[0].recovering and rows[0].detail == ""
    assert clip_parts_wait_vm.rows([coming])[0].detail == PIECE


@pytest.mark.parametrize(
    ("actions", "said"), [((PartAction.CREATE,), False), ((), True)], ids=["waits", "not_yet"]
)
def test_a_part_not_made_that_waits_for_the_owner_silences_the_line(
    actions: tuple[PartAction, ...], said: bool
) -> None:
    state = mounted()
    state._apply(
        progress(
            _row(PartState.CREATING, recovering=True),
            _row(PartState.UNMADE, actions=actions),
        )
    )
    assert state.recovering_line == (PIECE if said else "")


def test_the_slow_loop_of_the_menu_is_not_taken_for_dead() -> None:
    beat = 1000.0
    later = beat + generation_state.RECOVERY_POLL_S + 1
    assert generation_state.loop_alive(beat, later, generation_state.RECOVERY_POLL_S)
    assert not generation_state.loop_alive(beat, later, generation_state.POLL_S)


@pytest.mark.parametrize(("block", "failed"), [("failed", True), ("creating", False)])
def test_a_failed_avatar_of_the_clip_is_something_the_owner_must_answer(
    monkeypatch: pytest.MonkeyPatch, block: str, failed: bool
) -> None:
    wait = SimpleNamespace(blocks=(SimpleNamespace(state=block),))
    service = SimpleNamespace(clip_wait=lambda *, tenant_id, clip_id: wait)
    monkeypatch.setattr(creative_provider, "clip_avatar_service", lambda: service)
    assert creative_provider._avatar_failed(uuid4(), uuid4()) is failed
