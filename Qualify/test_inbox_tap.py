"""The browser's own answer to a tap on a row of the single list (`inbox_tap`). What it
looks like on screen, and that it always goes away: `tests/e2e/test_inbox_tap.py`."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import reflex as rx
import reflex_base

from . import conversations_page, inbox_list_page, inbox_tap
from .chat_row_vm import ChatRowVM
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
    assert '["tap"] : getClientState("inbox_tap").seq' in rendered


def test_the_mark_comes_first_and_ends_by_itself() -> None:
    rendered = _events()
    assert rendered.index("id: theRow, seq") < rendered.index("ReflexEvent(")
    assert "popstate" in rendered and f"}}, {inbox_tap.TAP_LIFE_MS})" in rendered
    # Only its own tap: the limit of an earlier one never takes a later one's mark.
    assert "?.seq === seq" in rendered


def test_the_scripts_go_through_the_store_and_import_what_they_call() -> None:
    """A script reads nothing that only a render defines: the value and its setter come
    from Reflex's client state store, imported where the script is compiled."""
    row = rx.Var(_js_expr="theRow", _var_type=str)
    scripts = [inbox_tap._mark(row), inbox_tap._forget_late(), inbox_tap._reveal_late()]
    scripts.append(inbox_tap.open_row_events(row)[1].args[1][1])
    for script in scripts:
        data = script._get_all_var_data()
        imported = {v.tag for _, imports in data.imports for v in imports}
        assert {"getClientState", "setClientState"} <= imported
        assert data.app_wraps  # the store's provider
        assert "refs" not in str(script)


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


def _node(script: str) -> object:
    done = subprocess.run(
        [str(_NODE), "-e", script], capture_output=True, text=True, timeout=30, check=False
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.mark.skipif(_NODE is None, reason="needs node")
@pytest.mark.parametrize("late", [False, True])
def test_the_mark_needs_a_tap_not_answered_or_still_fetched_and_not_on_screen(
    late: bool,
) -> None:
    """The compiled expressions themselves, run on every case: a swapped `&` / `|` or a
    lost `~` changes at least one of them. A late tap moves from the mark to the notice,
    under the same conditions."""
    expressions = [str(inbox_tap.opening_id()), str(inbox_tap.late_id())]
    names = {
        "tapped": inbox_tap._TAP.value["id"].to(str),
        "seq": inbox_tap._TAP.value["seq"].to(int),
        "late": inbox_tap._TAP.value["late"].to(bool),
        "ack": InboxListState.tap_ack,
        "ig_fetching": ConversationsState.opening_thread_id,
        "wa_fetching": WhatsAppChatsState.opening_thread_id,
        "ig_open": ConversationsState.open_thread_id,
        "wa_open": WhatsAppChatsState.open_thread_id,
        "ig_shown": ConversationsState.has_open_thread,
        "wa_shown": WhatsAppChatsState.has_open_thread,
    }
    for name, var in names.items():
        for index, js in enumerate(expressions):
            assert str(var) in js, name
            expressions[index] = js.replace(str(var), name)
    base = dict.fromkeys(names, "") | {"tapped": "A", "seq": _SEQ, "ack": _SEQ}
    base |= {"late": late, "ig_shown": True, "wa_shown": True}
    cases = [base | values for values, _marked in _CASES.values()]
    functions = ", ".join(f"({{{', '.join(names)}}}) => {js}" for js in expressions)
    opening, notice = _node(
        f"{_PY_LOGIC}console.log(JSON.stringify("
        f"[{functions}].map((f) => {json.dumps(cases)}.map(f))));"
    )
    expected = ["A" if marked else "" for _, marked in _CASES.values()]
    nothing = [""] * len(_CASES)
    assert dict(zip(_CASES, opening, strict=True)) == dict(
        zip(_CASES, nothing if late else expected, strict=True)
    )
    assert dict(zip(_CASES, notice, strict=True)) == dict(
        zip(_CASES, expected if late else nothing, strict=True)
    )


#: Reflex's own client state store, as the installed version ships it to the browser
#: (without its React imports): the scripts run against its real read and write.
_STORE_JS = re.sub(
    r"^import \{.*?\} from \"react\";$|^export (?=const |function )",
    "",
    (Path(reflex_base.__file__).parent / ".templates/web/utils/client_state.js").read_text("utf-8"),
    flags=re.MULTILINE | re.DOTALL,
)

#: A browser for the scripts: that store with the tap declared, timers and `popstate` by hand.
_FAKE_BROWSER = (
    """
const document = {};
const createContext = () => ({});
"""
    + _STORE_JS
    + """
getClientStore().root.own("inbox_tap", { id: "", seq: 0, late: false });
const timers = [];
const setTimeout = (fn, ms) => timers.push({ fn, ms });
let listeners = [];
const window = {
  innerHeight: 800,
  addEventListener: (type, fn, options) => listeners.push({ type, fn, once: options?.once }),
  removeEventListener: (type, fn) => {
    listeners = listeners.filter((l) => !(l.type === type && l.fn === fn));
  },
};
const back = () => {
  const heard = listeners.filter((l) => l.type === "popstate");
  listeners = listeners.filter((l) => !(l.type === "popstate" && l.once));
  heard.forEach((l) => l.fn());
};
const now = () => {
  const { id, late } = getClientState("inbox_tap");
  return [id, late];
};
const seen = [];
"""
)


def _browser(steps: str) -> list[list[object]]:
    mark = str(inbox_tap._mark(rx.Var(_js_expr="id", _var_type=str)))
    return _node(
        f"{_FAKE_BROWSER}const tap = (id) => {mark}();"
        f"const mount = () => {inbox_tap._forget_late()!s}();"
        f"const reveal = (notice) => {inbox_tap._reveal_late()!s}(notice);"
        f"{steps}console.log(JSON.stringify(seen));"
    )


@pytest.mark.skipif(_NODE is None, reason="needs node")
def test_a_tap_turns_late_at_its_limit_and_back_drops_it_before_or_after() -> None:
    assert _browser(
        'tap("A"); seen.push(now(), [timers[0].ms, false]); timers[0].fn(); seen.push(now());'
        "back(); seen.push(now());"
    ) == [["A", False], [inbox_tap.TAP_LIFE_MS, False], ["A", True], ["", False]]
    # «Atrás» first: the limit that fires afterwards brings nothing back.
    assert _browser('tap("A"); back(); seen.push(now()); timers[0].fn(); seen.push(now()[0]);') == [
        ["", False],
        "",
    ]


@pytest.mark.skipif(_NODE is None, reason="needs node")
def test_an_older_tap_never_touches_a_newer_one() -> None:
    assert _browser(
        'tap("A"); tap("B"); timers[0].fn(); seen.push(now()); timers[1].fn(); seen.push(now());'
        'tap("C"); seen.push(now()); timers[1].fn(); seen.push(now());'
        # One «atrás» listener however many taps, the last one's, and it acts once.
        "seen.push([listeners.length, false]);"
        "back(); seen.push(now(), [listeners.length, false]);"
    ) == [
        ["B", False],
        ["B", True],
        ["C", False],
        ["C", False],
        [1, False],
        ["", False],
        [0, False],
    ]


#: The list, 100–700 px of an 800 px window; the row is wherever each case puts it.
_FAKE_LIST = """
let top = 0, bottom = 0;
const moves = [];
const row = {
  getBoundingClientRect: () => ({ top, bottom }),
  parentElement: { getBoundingClientRect: () => ({ top: 100, bottom: 700 }) },
};
const notice = { previousElementSibling: row, scrollIntoView: (o) => moves.push(o) };
const late = (t, b) => {
  [top, bottom] = [t, b]; moves.length = 0;
  tap("A"); timers.at(-1).fn(); reveal(notice); seen.push([...moves]);
};
"""


@pytest.mark.skipif(_NODE is None, reason="needs node")
def test_the_notice_is_brought_into_view_once_and_only_while_its_row_is_in_view() -> None:
    move = {"block": "nearest", "behavior": "instant"}
    assert _browser(
        f"{_FAKE_LIST}late(600, 690); late(680, 770); late(20, 90); late(710, 800);"
        # The same tap again (a render, the list mounted again): nothing moves.
        "late(600, 690); moves.length = 0; reveal(notice); reveal(null); seen.push([...moves]);"
    ) == [[move], [move], [], [], [move], []]  # in view; partly; above; below


def test_the_notice_carries_its_ref_into_the_list() -> None:
    """Drawn inside the `foreach`: a `ref` on the element runs when it appears."""
    notice = str(inbox_tap.late_notice(rx.Var(_js_expr="id", _var_type=str)))
    assert "scrollIntoView" in notice and "ref" in notice


def test_the_notice_is_below_its_row_and_outside_its_name() -> None:
    drawn = inbox_list_page._row(rx.Var(_js_expr="row", _var_type=ChatRowVM).guess_type())
    row, notice = drawn.children
    assert 'role:"button"' in str(row) and "q-conv-late" not in str(row)
    assert "q-conv-late" in str(notice) and 'role:"button"' not in str(notice)
    assert "role:" not in str(notice)  # the list's one region announces it
    css = (Path(__file__).parents[1] / "assets" / "qualify-inbox.css").read_text("utf-8")
    rule = css.split(".q-conv-late {", 1)[1].split("}", 1)[0]
    assert "var(--q-bottom-bar-h" in rule.split("scroll-margin-bottom:", 1)[1]


def test_the_status_region_is_always_in_the_list_pane() -> None:
    """A child of the pane itself, under no condition, and it cleans up when it mounts."""
    pane = inbox_list_page.inbox_list_pane()
    regions = [c for c in pane.children if "q-inbox-tap-status" in str(c.class_name)]
    assert len(regions) == 1
    assert 'role:"status"' in str(regions[0]) and "on_mount" in regions[0].event_triggers
    assert json.dumps(inbox_tap.TAP_OPENING_TEXT) in str(regions[0])
    assert json.dumps(inbox_tap.TAP_LATE_TEXT) in str(regions[0])


def test_the_list_and_the_pane_read_the_same_mark() -> None:
    value = str(inbox_tap._TAP.value)
    assert value in str(inbox_list_page.inbox_list_pane())
    pane = str(conversations_page._conversation_pane())
    assert value in pane and "RadixThemesSkeleton" in pane
