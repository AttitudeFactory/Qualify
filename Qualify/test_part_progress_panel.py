"""UI-7 (m-24921082): the «Creando tus partes» panel renders with the design system —
one `aria-live="polite"` region, the bar's `aria-valuetext`, no spinner, mount/unmount
hooks — and the provider runs a service only when a FRESH read still offers the action."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
import reflex as rx
from qualify_api.creative.part_progress import (
    PartAction,
    PartProgress,
    PartProgressRow,
    PartState,
)

from . import part_progress_provider as provider
from .final_video_card_state import FinalVideoState
from .part_progress_panel import _said_by_card, part_progress_panel
from .part_progress_state import PartProgressState, PartRowView


@pytest.fixture
def js() -> str:
    return str(part_progress_panel("parent").render())


def test_one_polite_live_region(js: str) -> None:
    assert js.count("aria-live") == 1
    assert '"polite"' in js
    assert "announce" in js


def test_the_purged_notice_is_not_a_live_region(js: str) -> None:
    assert 'role:"note"' in js
    assert 'role:"status"' not in js  # no callout with an implicit polite role


def test_one_status_line_no_bar_no_big_title(js: str) -> None:
    """m-25016656 (Deivid, «En los dos»): /create and /drafts alike — the panel is one
    line of state, never the bar nor the big title."""
    assert "status_line" in js
    assert "aria-valuetext" not in js and "progressbar" not in js
    assert "q-progress" not in js
    assert "comment_steps" not in js and "part_progress_state.title" not in js
    assert "RadixThemesHeading" not in js


def test_no_spinner_and_busy_keeps_the_focus(js: str) -> None:
    assert "Spinner" not in js and "spinner" not in js
    assert "loading" not in js
    assert "aria-disabled" in js or "ariaDisabled" in js


def test_mount_and_unmount_drive_the_poll(js: str) -> None:
    triggers = part_progress_panel("parent").event_triggers
    assert "watch" in str(triggers["on_mount"])
    assert "leave" in str(triggers["on_unmount"])
    assert "has_progress" in js  # nothing renders without parts
    # the session/read error shows even without rows: outside the has_progress branch
    assert js.index("top_error") < js.index("has_progress")


def test_rows_are_a_list_with_their_names(js: str) -> None:
    assert '"list"' in js and '"listitem"' in js
    assert "aria_label" in js
    assert '"Partes por decidir"' in js


def test_only_the_parts_waiting_for_a_decision_are_drawn(js: str) -> None:
    assert "decision_rows" in js
    # every part's row is never looped over on screen (it stays in the state for the
    # tiles of «Tus partes»); only counted, for an approved video's «Tus N partes»
    every = js.count("part_progress_state.rows_rx_state_")
    assert every == js.count("part_progress_state.rows_rx_state_.length")


def test_the_panel_stays_mounted_without_rows() -> None:
    """The one poll and the one live region live outside the rows: a panel with no row
    on screen keeps both (and the players' script and renew button)."""
    panel = part_progress_panel("parent")
    top = [str(child.render()) for child in panel.children]
    assert any("aria-live" in c and "has_progress" not in c for c in top)
    assert any("renew_previews" in c and "has_progress" not in c for c in top)
    assert "watch" in str(panel.event_triggers["on_mount"])


def test_an_expired_row_leaves_the_sentence_to_the_card_only_when_it_is_there(js: str) -> None:
    """m-25420003: without «Tu video completo» (a failed video) the row says it itself."""
    assert "expired_numbers" not in js
    with_card = str(part_progress_panel("parent", with_card=True).render())
    assert "expired_numbers" in with_card
    assert "loaded" in with_card and "missing" in with_card


def test_every_screen_with_the_card_says_so() -> None:
    here = Path(__file__).parent
    pages = (here / "creative_pages.py").read_text(encoding="utf-8")
    assert "part_progress_panel(draft.draft_id, with_card=True)" in pages
    assert "part_progress_panel(CreativeState.draft.draft_id)," in pages  # failed: no card
    generator = (here / "content_generator.py").read_text(encoding="utf-8")
    assert "part_progress_panel(CreativeState.gen_draft_id, with_card=True)" in generator


def _holds(var: Any, card: dict[str, Any], row: dict[str, Any]) -> bool:
    """`_said_by_card`'s expression evaluated for a card state and a row."""
    js = str(var)
    for name, value in card.items():
        if name != "rows_parent_id":
            js = js.replace(f"{_CARD}.{name}_rx_state_", json.dumps(value))
    js = js.replace(str(PartProgressState.rows_parent_id), json.dumps(card["rows_parent_id"]))
    program = f"""
const pyOr=(a,f)=>a||f(); const pyAnd=(a,f)=>a&&f();
const isTrue=(a)=>Array.isArray(a)?a.length>0:!!a;
const row={json.dumps(row)};
console.log(Boolean({js}));
"""
    out = subprocess.run(["node", "-e", program], capture_output=True, text=True, check=True)
    return out.stdout.strip() == "true"


_CARD = str(FinalVideoState.parent_id).removesuffix(".parent_id_rx_state_")
_ROW = {"state": "expired", "shown": 2, "buttons": [{"action": "recreate"}]}
_LOADED = {
    "parent_id": "parent",
    "loaded": True,
    "loading": False,
    "missing": False,
    "busy": "",
    "error": "",
    "recreated": False,
    "card": {"expired_numbers": [2]},
    "rows_parent_id": "parent",  # the panel's, not the card's: the rows' video
}
#: page on `parent`, rows and card still of the video before it
_BEFORE = {**_LOADED, "parent_id": "before", "rows_parent_id": "before"}
_UNREAD = {**_LOADED, "loaded": False, "card": {"expired_numbers": []}}
_REREAD = {**_LOADED, "card": {"expired_numbers": []}}


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node to run the expression")
@pytest.mark.parametrize(
    ("card", "row", "said"),
    [
        (_LOADED, _ROW, True),
        (_UNREAD, _ROW, True),  # first read on its way
        ({**_UNREAD, "loading": True}, _ROW, True),
        ({**_UNREAD, "error": "x"}, _ROW, False),  # first read failed
        ({**_LOADED, "parent_id": "other"}, _ROW, False),
        ({**_LOADED, "parent_id": "other", "loading": True}, _ROW, True),
        (_BEFORE, _ROW, True),  # rows of the video before: about to be replaced
        ({**_UNREAD, "rows_parent_id": "before"}, _ROW, True),  # …the card already reset
        ({**_BEFORE, "parent_id": "parent", "error": "x"}, _ROW, True),
        ({**_REREAD, "busy": "recreate"}, _ROW, True),
        ({**_REREAD, "recreated": True}, _ROW, True),  # rows not read yet
        (_REREAD, _ROW, False),
        ({**_LOADED, "missing": True}, _ROW, False),
        (_UNREAD, {**_ROW, "buttons": []}, False),  # approved before: its own sentence
    ],
)
def test_when_an_expired_row_leaves_its_sentence_to_the_card(
    card: dict[str, Any], row: dict[str, Any], said: bool
) -> None:
    var = _said_by_card(rx.Var("row", _var_type=PartRowView).guess_type(), "parent")
    assert _holds(var, card, row) is said


# -- the provider -----------------------------------------------------------------------

PARENT = uuid4()


def fresh(state: PartState, *actions: PartAction) -> PartProgress:
    return PartProgress(
        parent_id=PARENT,
        parts=(
            PartProgressRow(
                index=3,
                total=3,
                draft_id=uuid4(),
                mode="reference",
                seconds=4,
                state=state,
                actions=tuple(actions),
            ),
        ),
    )


@pytest.fixture
def services(monkeypatch: pytest.MonkeyPatch) -> Any:
    calls: list[str] = []
    reads: dict[str, PartProgress | None] = {"now": None}

    class Recovery:
        def __init__(self, parts: Any) -> None:
            pass

        def retry_part(self, **kw: Any) -> UUID:
            calls.append("retry_part")
            return uuid4()

        def make_part_new(self, **kw: Any) -> UUID:
            calls.append("make_part_new")
            return uuid4()

        def recreate_part(self, **kw: Any) -> UUID:
            calls.append("recreate_part")
            return uuid4()

        def remove_part(self, **kw: Any) -> bool:
            calls.append("remove_part")
            return True

    monkeypatch.setattr(provider, "PartRecovery", Recovery)
    monkeypatch.setattr(provider, "_parts", lambda: None)
    monkeypatch.setattr(provider, "read_part_progress", lambda **_kw: reads["now"])
    return calls, reads


IDS = {"tenant_id": uuid4(), "parent_id": PARENT, "part_index": 3, "user_id": uuid4()}


@pytest.mark.parametrize(
    ("action", "row", "service"),
    [
        ("retry", fresh(PartState.FAILED, PartAction.RETRY), "retry_part"),
        ("make_new", fresh(PartState.ORIGINAL_REFUSED, PartAction.MAKE_NEW), "make_part_new"),
        ("recreate", fresh(PartState.REDO, PartAction.RECREATE), "recreate_part"),
        ("recreate", fresh(PartState.EXPIRED, PartAction.RECREATE), "recreate_part"),
        ("remove", fresh(PartState.FAILED, PartAction.REMOVE), "remove_part"),
    ],
)
def test_each_action_runs_its_service(services: Any, action: str, row: Any, service: str) -> None:
    calls, reads = services
    reads["now"] = row
    provider.run_action(action, **IDS)
    assert calls == [service]


@pytest.mark.parametrize(
    "now",
    [
        # a recreate that a fresh read no longer allows: it would charge a vista previa
        fresh(PartState.TO_REVIEW),
        fresh(PartState.READY),
        fresh(PartState.TO_REVIEW, PartAction.RECREATE),  # offered, but not redo/expired
        None,  # not a video by parts of this business (any more)
    ],
)
def test_a_stale_recreate_never_regenerates(services: Any, now: Any) -> None:
    calls, reads = services
    reads["now"] = now
    with pytest.raises(provider.StaleAction):
        provider.run_action("recreate", **IDS)
    assert calls == []


def test_a_retry_on_a_part_already_queued_never_retries(services: Any) -> None:
    calls, reads = services
    reads["now"] = fresh(PartState.QUEUED)
    with pytest.raises(provider.StaleAction):
        provider.run_action("retry", **IDS)
    assert calls == []


def test_unserved_actions_raise_before_any_read(services: Any) -> None:
    calls, _ = services
    for action in ("change", "nonsense"):
        with pytest.raises(provider.UnservedAction):
            provider.run_action(action, **IDS)
    assert calls == []


def test_a_stale_remove_never_removes(services: Any) -> None:
    calls, reads = services
    for now in (fresh(PartState.QUEUED), fresh(PartState.TO_REVIEW), None):
        reads["now"] = now
        with pytest.raises(provider.StaleAction):
            provider.run_action("remove", **IDS)
    assert calls == []


def test_remove_asks_in_the_row_and_says_it_without_a_second_live_region(js: str) -> None:
    assert "Dejarla" in js and "removed_text" in js
    assert '"group"' in js
    assert js.count("aria-live") == 1


def test_there_is_no_fold(js: str) -> None:
    """m-25016656: no «Ver las N partes»."""
    assert "Ver las" not in js and "Ocultar" not in js
    assert "aria-expanded" not in js and "ariaExpanded" not in js
    assert "rows_open" not in js and '"part-rows"' not in js
