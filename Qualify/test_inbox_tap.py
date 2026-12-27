"""The browser's own answer to a tap on a row of the single list (`inbox_tap`). What it
looks like on screen, and that it always goes away: `tests/e2e/test_inbox_tap.py`."""

from __future__ import annotations

import json
import shutil
import subprocess

import pytest
import reflex as rx

from . import conversations_page, inbox_list_page, inbox_tap
from .conversations_state import ConversationsState
from .inbox_list_state import SCROLL_JS, InboxListState
from .whatsapp_chats_state import WhatsAppChatsState


def _events() -> str:
    row = rx.Var(_js_expr="theRow", _var_type=str)
    return str(rx.box(on_click=inbox_tap.open_row_events(row)))


def test_one_event_carries_the_row_the_tap_and_the_scroll() -> None:
    rendered = _events()
    assert rendered.count("ReflexEvent(") == 1 and "open_row" in rendered
    assert "_call_script" not in rendered  # no round trip to ask for the scroll
    assert f'["scroll"] : {SCROLL_JS}' in rendered
    assert "main.q-panel" in SCROLL_JS and "scrollY" not in SCROLL_JS
    assert '["tap"] : refs[' in rendered


def test_the_mark_comes_first_and_ends_by_itself() -> None:
    rendered = _events()
    assert rendered.index("id: theRow, seq") < rendered.index("ReflexEvent(")
    assert "popstate" in rendered and f"setTimeout(forget, {inbox_tap.TAP_LIFE_MS})" in rendered
    # Only its own tap: the limit of an earlier one never takes a later one's mark.
    assert "?.seq === seq" in rendered


def test_the_names_the_browser_reads_are_the_ones_reflex_declares() -> None:
    """`_NOW_JS` is written by hand (Reflex has no public name for it): if an upgrade
    renames it, this fails instead of the taps."""
    hooks = " ".join(inbox_tap._TAP._get_all_var_data().hooks)
    assert f"{inbox_tap._NOW_JS} ??=" in hooks
    assert str(inbox_tap._TAP.set) in hooks


#: Reflex's own `&` and `|` (`.web/utils/state.js`): Python's truth, second side lazy.
_PY_LOGIC = """
const isTrue = (v) => Array.isArray(v) ? v.length > 0
  : (v !== null && typeof v === "object") ? Object.keys(v).length > 0 : Boolean(v);
const pyOr = (a, b) => isTrue(a) ? a : b();
const pyAnd = (a, b) => isTrue(a) ? b() : a;
"""

_NODE = shutil.which("node")
_SEQ, _BEFORE = 7, 6  # the tap's number, and the one before it

#: what the browser and the server say → is the tapped row («A») marked?
_CASES = {
    "nothing tapped, a chat being fetched": (dict(tapped="", ig_fetching="A"), False),
    "nothing tapped, nothing fetched": (dict(tapped="", ack=_BEFORE), False),
    "tapped, no answer yet": (dict(ack=_BEFORE), True),
    "tapped, no answer yet, another chat open": (dict(ack=_BEFORE, ig_open="B"), True),
    "answered, its Instagram chat being fetched": (dict(ig_fetching="A"), True),
    "answered, its WhatsApp chat being fetched": (dict(wa_fetching="A"), True),
    "answered and nothing being fetched": (dict(), False),
    "answered, another chat being fetched": (dict(ig_fetching="B", wa_fetching="B"), False),
    "on screen, Instagram": (dict(ig_open="A"), False),
    "on screen, WhatsApp": (dict(wa_open="A"), False),
    "on screen already, no answer yet": (dict(ack=_BEFORE, ig_open="A"), False),
    "on screen already, WhatsApp, no answer yet": (dict(ack=_BEFORE, wa_open="A"), False),
    "hidden Instagram chat tapped": (dict(ack=_BEFORE, ig_open="A", ig_shown=False), True),
    "hidden WhatsApp chat tapped": (dict(ack=_BEFORE, wa_open="A", wa_shown=False), True),
    "hidden WhatsApp chat, its number being checked": (
        dict(wa_open="A", wa_shown=False, wa_fetching="A"),
        True,
    ),
}


@pytest.mark.skipif(_NODE is None, reason="needs node")
def test_the_mark_needs_a_tap_not_answered_or_still_fetched_and_not_on_screen() -> None:
    """The compiled expression itself, run on every case: a swapped `&` / `|` or a lost
    `~` in `opening_id` changes at least one of them."""
    js = str(inbox_tap.opening_id())
    names = {
        "tapped": inbox_tap._TAP.value["id"].to(str),
        "seq": inbox_tap._TAP.value["seq"].to(int),
        "ack": InboxListState.tap_ack,
        "ig_fetching": ConversationsState.opening_thread_id,
        "wa_fetching": WhatsAppChatsState.opening_thread_id,
        "ig_open": ConversationsState.open_thread_id,
        "wa_open": WhatsAppChatsState.open_thread_id,
        "ig_shown": ConversationsState.has_open_thread,
        "wa_shown": WhatsAppChatsState.has_open_thread,
    }
    for name, var in names.items():
        assert str(var) in js, name
        js = js.replace(str(var), name)
    base = dict.fromkeys(names, "") | {"tapped": "A", "seq": _SEQ, "ack": _SEQ}
    base |= {"ig_shown": True, "wa_shown": True}
    cases = [base | values for values, _marked in _CASES.values()]
    script = (
        f"{_PY_LOGIC}const f = ({{{', '.join(names)}}}) => {js};"
        f"console.log(JSON.stringify({json.dumps(cases)}.map(f)));"
    )
    done = subprocess.run(
        [str(_NODE), "-e", script], capture_output=True, text=True, timeout=30, check=False
    )
    assert done.returncode == 0, done.stderr
    marked = dict(zip(_CASES, json.loads(done.stdout), strict=True))
    assert marked == {case: "A" if expected else "" for case, (_, expected) in _CASES.items()}


def test_the_list_and_the_pane_read_the_same_mark() -> None:
    dict_ref = f"_client_state_dict_{inbox_tap._NAME}"
    assert dict_ref in str(inbox_list_page.inbox_list_pane())
    pane = str(conversations_page._conversation_pane())
    assert dict_ref in pane and "RadixThemesSkeleton" in pane
