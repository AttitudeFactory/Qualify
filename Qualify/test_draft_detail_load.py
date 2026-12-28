"""m-25434909: `/drafts/<id>` never draws another piece, and every failed first read ends."""

import asyncio
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy.exc import SQLAlchemyError

from . import creative_pages as cp
from . import creative_state as state_module
from .clip_made_edit_state import DETAIL_TITLE_ID
from .creative_state import CreativeState
from .test_draft_detail_parts import PARENT, _creative, _drain, _parent

OTHER = uuid4()


def _raise(error: BaseException) -> Any:
    def fail(*args: Any) -> None:
        raise error

    return fail


def _open(monkeypatch: pytest.MonkeyPatch, route: UUID, detail: Any = None) -> CreativeState:
    """/drafts/<route> with `PARENT`, already made, still on screen."""
    state = _creative(monkeypatch, route)
    state.draft = _parent("generated", "Listo para revisar")
    monkeypatch.setattr(state_module, "draft_detail", detail or (lambda tenant, draft: None))
    return state


async def test_a_deleted_piece_after_another_shows_only_why(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _open(monkeypatch, OTHER)
    await _drain(CreativeState.load_draft.fn(state))
    assert state.draft is None and not state.detail_loading
    assert state.detail_error == state_module._DRAFT_GONE


async def test_the_same_piece_gone_is_dropped_too(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _open(monkeypatch, PARENT)
    await _drain(CreativeState.load_draft.fn(state))
    assert state.draft is None and state.detail_error == state_module._DRAFT_GONE


async def test_without_a_session_nothing_is_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _open(monkeypatch, PARENT)

    async def nobody(self: CreativeState) -> None:
        return None

    monkeypatch.setattr(CreativeState, "_session_ids", nobody)
    await _drain(CreativeState.load_draft.fn(state))
    assert state.draft is None and state.detail_error == state_module._NO_SESSION


async def test_the_next_piece_never_shows_the_previous_one_while_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[tuple[object, bool]] = []

    def detail(tenant: UUID, draft: UUID) -> None:
        seen.append((state.draft, state.detail_loading))

    state = _open(monkeypatch, OTHER, detail)
    await _drain(CreativeState.load_draft.fn(state))
    assert seen == [(None, True)]


async def test_a_reload_of_the_same_piece_keeps_it_while_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[str] = []

    def detail(tenant: UUID, draft: UUID) -> None:
        seen.append(state.draft.draft_id)
        raise SQLAlchemyError("x")

    state = _open(monkeypatch, PARENT, detail)
    await _drain(CreativeState.load_draft.fn(state))
    assert seen == [str(PARENT)] and state.draft is not None
    assert state.detail_error == state_module._DB_ERROR and not state.detail_loading


@pytest.mark.parametrize("error", [SQLAlchemyError("x"), RuntimeError("x")])
@pytest.mark.parametrize("where", ["_session_ids", "draft_detail"])
@pytest.mark.parametrize("route", [PARENT, OTHER], ids=["same piece", "another"])
async def test_every_failed_first_read_ends(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    error: Exception,
    where: str,
    route: UUID,
) -> None:
    state = _open(monkeypatch, route)

    async def broken_session(self: CreativeState) -> None:
        raise error

    if where == "_session_ids":
        monkeypatch.setattr(CreativeState, "_session_ids", broken_session)
    else:
        monkeypatch.setattr(state_module, "draft_detail", _raise(error))
    await _drain(CreativeState.load_draft.fn(state))
    assert not state.detail_loading and state.detail_error == state_module._DB_ERROR
    assert (state.draft is not None) == (route == PARENT)
    assert f"draft load failed: {type(error).__name__}" in caplog.text


async def test_a_cancelled_read_is_not_swallowed(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _open(monkeypatch, PARENT, _raise(asyncio.CancelledError()))
    with pytest.raises(asyncio.CancelledError):
        await _drain(CreativeState.load_draft.fn(state))


@pytest.mark.parametrize("newer", ["another piece", "the same piece again"])
async def test_a_read_that_fails_late_leaves_the_newer_one_alone(
    monkeypatch: pytest.MonkeyPatch, newer: str
) -> None:
    def detail(tenant: UUID, draft: UUID) -> None:
        # a second `load_draft` began while this read was out
        if newer == "another piece":
            monkeypatch.setattr(CreativeState, "_route_draft_id", lambda self: OTHER)
        state._detail_load += 1
        raise SQLAlchemyError("x")

    state = _open(monkeypatch, PARENT, detail)
    await _drain(CreativeState.load_draft.fn(state))
    assert state.detail_loading and state.detail_error == ""


async def test_a_lagging_address_does_not_leave_the_skeleton(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only the mark says a load is stale: the server's address may be an older screen's."""

    def detail(tenant: UUID, draft: UUID) -> None:
        monkeypatch.setattr(CreativeState, "_route_draft_id", lambda self: OTHER)
        raise SQLAlchemyError("x")

    state = _open(monkeypatch, PARENT, detail)
    await _drain(CreativeState.load_draft.fn(state))
    assert not state.detail_loading and state.detail_error == state_module._DB_ERROR


async def test_a_read_for_another_login_keeps_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    def detail(tenant: UUID, draft: UUID) -> Any:
        async def context(self: CreativeState) -> tuple[str, str, str]:
            return "b", "b", "b"

        monkeypatch.setattr(CreativeState, "_edit_login_context", context)
        return _parent("generated")

    state = _open(monkeypatch, PARENT, detail)
    await _drain(CreativeState.load_draft.fn(state))
    assert state.draft is None and not state.detail_loading
    assert state.detail_error == state_module._NO_SESSION


def test_a_late_answer_about_another_piece_is_not_painted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An approval or a retry of A that answers once B's page is open."""
    state = _open(monkeypatch, OTHER)
    state.draft = None
    state.detail_for = OTHER.hex  # B's page read it
    state._apply_detail(_parent("approved", "Aprobado"))
    assert state.draft is None


async def test_only_a_failed_read_offers_to_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _open(monkeypatch, PARENT, _raise(SQLAlchemyError("x")))
    await _drain(CreativeState.load_draft.fn(state))
    assert state.detail_way_out == "retry"
    monkeypatch.setattr(state_module, "draft_detail", lambda tenant, draft: None)
    await _drain(CreativeState.load_draft.fn(state))  # the piece is gone: nothing to retry
    assert state.detail_error == state_module._DRAFT_GONE and state.detail_way_out == ""


async def test_no_session_offers_to_log_in(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _open(monkeypatch, PARENT)

    async def nobody(self: CreativeState) -> None:
        return None

    monkeypatch.setattr(CreativeState, "_session_ids", nobody)
    await _drain(CreativeState.load_draft.fn(state))
    assert state.detail_way_out == "login"
    assert CreativeState.retry_draft.fn(state) is None  # not a retry


async def test_a_wait_that_ran_long_offers_no_button(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _open(monkeypatch, PARENT)
    state.detail_way_out = "retry"  # an earlier re-read failed
    state.draft = _parent()
    state._polling_draft_id = str(PARENT)
    monkeypatch.setattr(state_module, "_POLL_BUDGET_SECONDS", 0.0)
    await _drain(CreativeState.poll_draft.fn(state))
    assert state.detail_error == state_module._POLL_TIMEOUT and state.detail_way_out == ""


@pytest.mark.parametrize("fails_again", [False, True])
async def test_retrying_reads_again_once_and_focuses_the_title(
    monkeypatch: pytest.MonkeyPatch, fails_again: bool
) -> None:
    state = _open(monkeypatch, PARENT, _raise(SQLAlchemyError("x")))
    await _drain(CreativeState.load_draft.fn(state))
    events = CreativeState.retry_draft.fn(state)
    focus, again = events
    assert DETAIL_TITLE_ID in str(focus) and again.fn is CreativeState.load_draft.fn
    assert state.detail_error == state.detail_way_out == "" and state.detail_loading
    assert CreativeState.retry_draft.fn(state) is None  # the second tap

    if not fails_again:
        monkeypatch.setattr(
            state_module, "draft_detail", lambda tenant, draft: _parent("generated")
        )

        async def nothing(self: CreativeState, *args: Any) -> None:
            return None

        async def no_history(*args: Any) -> tuple[str, str]:
            return "", ""

        for name in ("_load_recreate_note", "_load_approval_videos", "_load_regen_creations"):
            monkeypatch.setattr(CreativeState, name, nothing)
        monkeypatch.setattr(state_module, "_history_texts", no_history)
    await _drain(CreativeState.load_draft.fn(state))
    assert not state.detail_loading
    assert state.detail_error == (state_module._DB_ERROR if fails_again else "")
    assert state.detail_way_out == ("retry" if fails_again else "")


def test_the_page_offers_the_houses_retry() -> None:
    error = str(cp._detail_error())
    assert "retry_draft" in error and "Reintentar" in error and "/login" in error
    assert "detail_way_out" in str(cp.draft_detail_index())
