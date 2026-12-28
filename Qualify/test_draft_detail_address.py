"""m-25434909: moving from one piece to another never draws the one left behind.

The page compares `detail_for` (the piece the server read) with the browser's own address,
because the server's can lag: an event chained from a poll carries the address of the screen
it started on. These run on the app's real state tree and router, and the page's condition in
node."""

import json
import re
import subprocess
from uuid import UUID, uuid4

import pytest
import reflex as rx

from . import creative_pages as cp
from . import creative_state as state_module
from .creative_state import CreativeState
from .test_draft_detail_parts import (
    _CREATIVE,
    _NODE,
    PARENT,
    _creative,
    _parent,
    _runtime,
    needs_node,
)

A, B = str(PARENT), str(uuid4())


@pytest.fixture(scope="module", autouse=True)
def _app() -> None:
    from . import Qualify  # noqa: F401, PLC0415 — `add_page` installs the `draft_id` route arg


def _go(root: rx.State, piece: str) -> None:
    """The address an event carries, as the event processor stores it."""
    data = {"pathname": "/drafts/[draft_id]", "asPath": f"/drafts/{piece}"}
    data["query"] = {"draft_id": piece} if piece else {}
    root.router_data = root._update_router_vars(data, root.router_data)


def _tab() -> tuple[rx.State, CreativeState]:
    root = rx.State(_reflex_internal_init=True)  # type: ignore[call-arg]
    creative = root.get_substate(CreativeState.get_full_name().split("."))
    return root, creative  # type: ignore[return-value]


def _behind(creative: CreativeState, browser: str | None, loading: bool = False) -> bool:
    """Whether the page shows its skeleton for lack of its own piece, with `browser` as the
    route arg: Reflex's `isTrue` / `pyOr` over the compiled condition."""
    expr = str(cp._detail_reading()).replace(f"{_CREATIVE}.", "S.").replace("_rx_state_", "")
    params = {} if browser is None else {"draft_id": browser}
    script = (
        f"{_runtime()}const draftRoute = {json.dumps(params)};\n"
        f"const S = {json.dumps({'detail_loading': loading, 'detail_for': creative.detail_for})};\n"
        f"console.log(JSON.stringify(isTrue({expr})));"
    )
    assert _NODE is not None
    out = subprocess.run(
        [_NODE, "-e", script], capture_output=True, text=True, check=True, timeout=30
    )
    return json.loads(out.stdout)


def _read(root: rx.State, creative: CreativeState, piece: str) -> None:
    """`load_draft` having read the piece of this address."""
    _go(root, piece)
    creative.detail_for = UUID(piece).hex
    creative.draft = _parent("generated")
    creative.draft.__dict__["draft_id"] = piece


@needs_node
def test_a_chained_event_with_the_old_address_leaves_the_piece_in_sight() -> None:
    """A's poll ends while B is on screen and chains an event: the server now believes it is
    on A. B, already read, stays — and so does its bar, which asks the same question."""
    root, creative = _tab()
    _read(root, creative, B)
    _go(root, A)
    assert creative._route_draft_id() == PARENT  # the server's address lags
    assert _behind(creative, B) is False


@needs_node
@pytest.mark.parametrize(
    ("browser", "behind"),
    [
        (A, False),
        (A.upper(), False),
        (A.replace("-", ""), False),
        (B, True),
        ("junk", True),
        (None, True),
    ],
    ids=["same", "capitals", "no hyphens", "another", "junk", "prerender"],
)
def test_the_browsers_address_decides(browser: str | None, behind: bool) -> None:
    root, creative = _tab()
    _read(root, creative, A)
    assert _behind(creative, browser) is behind


@needs_node
def test_nothing_read_yet_and_a_junk_address() -> None:
    root, creative = _tab()
    assert _behind(creative, A) is True
    creative.detail_for = "-"  # `load_draft` on a junk id: its reason is shown
    assert _behind(creative, "junk") is False and _behind(creative, A) is True


@needs_node
async def test_a_chained_event_while_the_next_piece_is_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The same event while B's read is out: B still arrives and the skeleton goes."""
    other = UUID(B)
    state = _creative(monkeypatch, other)

    def detail(tenant: UUID, draft: UUID) -> object:
        monkeypatch.setattr(CreativeState, "_route_draft_id", lambda self: PARENT)
        made = _parent("generated")
        made.__dict__["draft_id"] = B
        return made

    async def nothing(self: CreativeState, *args: object) -> None:
        return None

    async def no_history(*args: object) -> tuple[str, str]:
        return "", ""

    monkeypatch.setattr(state_module, "draft_detail", detail)
    monkeypatch.setattr(CreativeState, "_load_recreate_note", nothing)
    monkeypatch.setattr(CreativeState, "_load_approval_videos", nothing)
    monkeypatch.setattr(CreativeState, "_load_regen_creations", nothing)
    monkeypatch.setattr(state_module, "_history_texts", no_history)
    [_ async for _ in CreativeState.load_draft.fn(state)]
    assert state.draft.draft_id == B and not state.detail_loading
    assert _behind(state, B, state.detail_loading) is False


@pytest.mark.parametrize("handler", ["single", "stream"])
async def test_a_reason_for_the_piece_left_behind_is_not_written(handler: str) -> None:
    """Approving A fails after B was opened: B says nothing of it."""

    class Tab:
        detail_for, action_error, _action_failures = "a", "", 0

        async def __aenter__(self) -> "Tab":
            return self

        async def __aexit__(self, *_: object) -> None:
            return None

        def fail(self, moved: bool) -> None:
            self.detail_for = "b" if moved else "a"
            self.action_error, self._action_failures = "No.", self._action_failures + 1

    async def single(tab: Tab, moved: bool) -> None:
        tab.fail(moved)

    async def stream(tab: Tab, moved: bool):
        tab.fail(moved)
        yield "toast"

    async def run(moved: bool) -> tuple[str, int]:
        tab = Tab()
        wrapped = state_module._shows_action_error({"single": single, "stream": stream}[handler])
        if handler == "single":
            events = await wrapped(tab, moved) or []
        else:
            events = [e async for e in wrapped(tab, moved) if e != "toast"]
        return tab.action_error, len(events)

    assert await run(moved=True) == ("", 0)
    said, scrolls = await run(moved=False)
    assert said == "No." and scrolls > 0


def test_a_late_approval_of_the_piece_left_behind_writes_nothing() -> None:
    root, creative = _tab()
    _read(root, creative, B)
    assert creative._apply_detail(_parent("approved", "Aprobado")) is False
    assert creative.draft.draft_id == B and creative.draft.status == "generated"


def test_every_part_of_the_page_asks_the_browsers_address() -> None:
    page = str(cp.draft_detail_index())
    # two badges, the body, the error, the action's error and the decision foot
    assert len(re.findall(r"draftRoute\[", page)) >= 6
    assert "draftRoute[" in str(cp._assist_shown())
    hooks = cp._detail_behind()._get_all_var_data()
    assert any("useParams()" in hook for hook in hooks.hooks)
