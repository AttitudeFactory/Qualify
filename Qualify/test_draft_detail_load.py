"""m-25434909: `/drafts/<id>` never draws another piece, and every failed first read ends."""

import asyncio
import re
from pathlib import Path
from types import SimpleNamespace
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


def _signed_out(monkeypatch: pytest.MonkeyPatch) -> None:
    async def signed_out(self: CreativeState) -> bool:
        return False

    monkeypatch.setattr(CreativeState, "_signed_in", signed_out)


async def test_without_a_brand_or_user_there_is_no_button(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _open(monkeypatch, PARENT)

    async def no_brand(self: CreativeState) -> None:
        return None

    monkeypatch.setattr(CreativeState, "_session_ids", no_brand)
    await _drain(CreativeState.load_draft.fn(state))
    assert state.detail_error == state_module._NO_SESSION and state.detail_way_out == ""


async def test_no_session_offers_to_log_in(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _open(monkeypatch, PARENT)
    _signed_out(monkeypatch)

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


@pytest.mark.parametrize("b_still_read", [False, True], ids=["B read", "B being read"])
async def test_a_chained_read_of_the_piece_left_touches_nothing(
    monkeypatch: pytest.MonkeyPatch, b_still_read: bool
) -> None:
    """A's editor chains a read after B was opened; the server's address is A's again."""
    state = _open(monkeypatch, PARENT, _raise(AssertionError("no read expected")))
    state.detail_for, state.detail_loading = OTHER.hex, b_still_read
    state.draft, mark = None, state._detail_load
    await _drain(CreativeState.load_draft.fn(state, str(PARENT)))
    assert state.detail_for == OTHER.hex and state._detail_load == mark
    assert state.detail_loading is b_still_read and state.draft is None
    assert state.detail_error == ""


async def test_a_chained_read_of_the_piece_on_screen_reads_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    read: list[UUID] = []
    state = _open(monkeypatch, OTHER, lambda tenant, draft: read.append(draft))
    state.detail_for = PARENT.hex
    await _drain(CreativeState.load_draft.fn(state, str(PARENT)))
    assert read == [PARENT]  # the one it names, not the server's address


def test_on_load_still_reads_without_naming_a_piece() -> None:
    from reflex_base.event import Event  # noqa: PLC0415

    from .Qualify import app  # noqa: PLC0415

    loads = Event.from_event_type(app.get_load_events("/drafts/[draft_id]"))
    [load] = [e for e in loads if e.name.endswith(".load_draft")]
    assert load.payload == {}


@pytest.mark.parametrize("moved", [False, True])
async def test_the_end_of_an_action_never_takes_another_pieces_reason(
    monkeypatch: pytest.MonkeyPatch, moved: bool
) -> None:
    """A's action ends well after B's page wrote its own reason: B keeps it. One that
    fails after the move writes nothing."""
    state = _open(monkeypatch, PARENT)
    state.detail_for = PARENT.hex

    async def succeeds(tab: CreativeState) -> None:
        tab.detail_for = OTHER.hex
        state_module._ACTION_PIECE.set(None)  # B's action is another task's
        tab.action_error = "De B."

    async def fails(tab: CreativeState) -> None:
        tab.detail_for = OTHER.hex if moved else PARENT.hex
        tab.action_error = "De A."

    if moved:
        assert await state_module._shows_action_error(succeeds)(state)
        assert state.action_error == "De B."
    state.action_error, state.detail_for = "", PARENT.hex
    said = await state_module._shows_action_error(fails)(state)
    assert state.action_error == ("" if moved else "De A.")
    assert bool(said) is not moved


def test_every_chained_read_names_its_piece() -> None:
    for name in ("clip_made_edit_state.py", "clip_parts_wait_state.py"):
        source = (Path(__file__).parent / name).read_text(encoding="utf-8")
        chained = re.findall(r"yield CreativeState\.load_draft\b(\(piece\))?", source)
        assert chained and all(chained), name


@pytest.mark.parametrize(
    ("query", "kept", "draws", "still"),
    [
        ({"editar": "video"}, False, False, False),
        ({"editar": "video"}, True, False, True),  # `sync_url` ran first: not used up
        ({}, True, False, False),
        ({}, False, True, False),
    ],
)
async def test_an_open_text_edit_survives_editar_videos_address_and_the_way_back(
    monkeypatch: pytest.MonkeyPatch, query: dict[str, str], kept: bool, draws: bool, still: bool
) -> None:
    """m-25389196: opened over an open text edit the page is not read again, nor when
    `sync_url` brings him back; reading the piece again for any other reason closes it."""
    reads: list[UUID] = []
    state = _open(monkeypatch, PARENT, lambda _tenant, draft: reads.append(draft))
    url = SimpleNamespace(path=f"/drafts/{PARENT}", query_parameters=query)
    monkeypatch.setattr(CreativeState, "router", SimpleNamespace(url=url), raising=False)
    state.edit_mode, state._edit_kept = True, kept
    await _drain(CreativeState.load_draft.fn(state))
    assert (bool(reads), state.edit_mode, state._edit_kept) == (draws, not draws, still)


@pytest.mark.parametrize("sync_first", [True, False])
async def test_the_text_is_kept_whichever_of_the_two_reads_the_address_first(
    monkeypatch: pytest.MonkeyPatch, sync_first: bool
) -> None:
    from . import clip_editor_vm
    from .clip_made_editor_state import ClipMadeEditorState

    reads: list[UUID] = []
    state = _open(monkeypatch, PARENT, lambda _tenant, draft: reads.append(draft))
    url = SimpleNamespace(path=f"/drafts/{PARENT}", query_parameters={"editar": "video"})
    router = SimpleNamespace(url=url)
    monkeypatch.setattr(CreativeState, "router", router, raising=False)
    monkeypatch.setattr(ClipMadeEditorState, "router", router, raising=False)
    monkeypatch.setattr(clip_editor_vm, "CLIP_EDITOR_ON", True)

    async def creative(_self: Any, _cls: type) -> CreativeState:
        return state

    editor = ClipMadeEditorState()
    monkeypatch.setattr(ClipMadeEditorState, "get_state", creative)
    state.edit_mode, state.edit_hook = True, "Hoy sale del horno"

    async def load() -> None:
        await _drain(CreativeState.load_draft.fn(state))

    async def sync() -> None:
        await ClipMadeEditorState.sync_url.fn(editor)

    for step in (sync, load) if sync_first else (load, sync):
        await step()
    url.query_parameters = {}  # `sync_url` turned him round
    await load()
    assert reads == [] and state.edit_mode and state.edit_hook == "Hoy sale del horno"
    assert not state._edit_kept
