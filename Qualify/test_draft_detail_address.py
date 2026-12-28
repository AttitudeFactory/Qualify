"""m-25434909: moving from one piece to another never draws the one left behind.

The page asks `detail_behind`, a computed var that flips with the address itself: these run it
on the app's real state tree and router, so its declared dependency is what is tested."""

from uuid import uuid4

import pytest
import reflex as rx

from . import creative_pages as cp
from . import creative_state as state_module
from .creative_state import CreativeState
from .test_draft_detail_parts import PARENT, _creative, _evaluate, _parent, needs_node

A, B = str(PARENT), str(uuid4())


@pytest.fixture(scope="module", autouse=True)
def _app() -> None:
    from . import Qualify  # noqa: F401, PLC0415 — `add_page` installs the `draft_id` route arg


def _go(root: rx.State, path: str, query: dict[str, str] | None = None, **params: str) -> None:
    """The address the next event of the tab carries."""
    data = {"pathname": path, "asPath": path, "query": {**(query or {}), **params}}
    root.router_data = root._update_router_vars(data, root.router_data)


def _tab() -> tuple[rx.State, CreativeState]:
    root = rx.State(_reflex_internal_init=True)  # type: ignore[call-arg]
    creative = root.get_substate(CreativeState.get_full_name().split("."))
    return root, creative  # type: ignore[return-value]


def _on_a() -> tuple[rx.State, CreativeState]:
    """/drafts/A read: what `load_draft` leaves behind."""
    root, creative = _tab()
    _go(root, "/drafts/[draft_id]", draft_id=A)
    creative.draft = _parent("generated")
    creative._detail_for = A
    assert creative.detail_behind is False
    root._clean()
    return root, creative


def _sent(root: rx.State) -> object:
    """`detail_behind` in the delta the browser gets, or None if it is not in it."""
    for name, changes in root.get_delta().items():
        if name == CreativeState.get_full_name():
            return next((v for k, v in changes.items() if k.startswith("detail_behind")), None)
    return None


def test_through_the_list_the_next_piece_mounts_behind() -> None:
    root, creative = _on_a()
    _go(root, "/drafts")
    assert _sent(root) is True  # already said on the list, before B is opened
    root._clean()
    _go(root, "/drafts/[draft_id]", draft_id=B)
    assert creative.detail_behind is True
    assert creative.draft is not None  # not taken from whoever is still acting on it


def test_straight_to_another_piece_it_is_said_with_the_first_answer() -> None:
    root, _ = _on_a()
    _go(root, "/drafts/[draft_id]", draft_id=B)
    assert _sent(root) is True


def test_a_reload_on_another_piece_says_it_in_the_first_snapshot() -> None:
    """A full load: the browser is sent the kept state whole, before any `on_load`."""
    root, _ = _on_a()
    _go(root, "/drafts/[draft_id]", draft_id=B)
    snapshot = root.dict()[CreativeState.get_full_name()]
    assert next(v for k, v in snapshot.items() if k.startswith("detail_behind")) is True


@pytest.mark.parametrize(
    ("piece", "query"), [(A, {"parte": "2"}), (A.upper(), None)], ids=["query", "capitals"]
)
def test_the_same_piece_never_falls_behind(piece: str, query: dict[str, str] | None) -> None:
    root, creative = _on_a()
    _go(root, "/drafts/[draft_id]", query, draft_id=piece)
    assert creative.detail_behind is False


async def test_load_draft_catches_up_with_the_address(monkeypatch: pytest.MonkeyPatch) -> None:
    other = uuid4()
    state = _creative(monkeypatch, other)
    state._detail_for = A
    assert state.detail_behind is True
    monkeypatch.setattr(state_module, "draft_detail", lambda tenant, draft: None)
    [_ async for _ in CreativeState.load_draft.fn(state)]
    assert state.detail_behind is False and state.detail_error


@needs_node
@pytest.mark.parametrize(
    ("loading", "behind", "reading"),
    [(False, False, False), (True, False, True), (False, True, True)],
)
def test_the_page_waits_for_both(loading: bool, behind: bool, reading: bool) -> None:
    seen = {"detail_loading": loading, "detail_behind": behind}
    assert _evaluate(cp._detail_reading(), seen) is reading


def test_every_part_of_the_page_asks_whether_it_is_behind() -> None:
    page = str(cp.draft_detail_index())
    # two badges, the body, the error, the action's error and the decision foot
    assert page.count(".detail_behind_rx_state_") >= 6
    assert ".detail_behind_rx_state_" in str(cp._assist_shown())
