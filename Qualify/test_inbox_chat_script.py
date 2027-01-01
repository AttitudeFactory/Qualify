"""m-25453527: `assets/inbox-chat.js`, run in node over a list that answers like a real one
(the browser tests do not run in CI): the list shows the open chat's row once, never moves
under an owner who has scrolled it, marks itself while there are chats below, and the reply
tool reached by keyboard comes into sight.

Every stub answers only to the selector or name the app really draws, so a typo in the
script fails here."""

from __future__ import annotations

import json
from pathlib import Path

from .inbox_list_state import LIST_DOM_ID
from .test_route_history import _node
from .ui.window_focus import _HEADING

_SCRIPT = (Path(__file__).parents[1] / "assets" / "inbox-chat.js").read_text(encoding="utf-8")

#: A list 200 px tall holding ten 50 px rows (`rows[i]`): `current` is the row marked as the
#: open chat (-1: none), `chat` the id on the chat's header, `open` whether a chat is open.
#: `frame_` is one frame in the browser's order: `scroll` events, then the ResizeObserver.
_HARNESS = (
    f"const LIST_ID = {json.dumps(LIST_DOM_ID)}, HEADING = {json.dumps(_HEADING)};"
    + r"""
const heard = {};
let frame = null, resized = null, mutated = null, watched = [];
const media = {matches: true};
const window = {
  matchMedia: (q) => (q === '(min-width: 1024px)' ? media : {matches: false}),
  requestAnimationFrame(fn) { frame = fn; return 1; },
};
class ResizeObserver { constructor(fn) { resized = fn; } observe() {} unobserve() {} }
class MutationObserver {
  constructor(fn) { mutated = fn; }
  observe(target, options) { watched = options.attributeFilter; }
}
let current = -1, chat = '', open = true, drawn = true, more = false;
let top = 0, queued = false, height = 200, seenHeight = 200;
const list = {
  get scrollTop() { return top; },
  set scrollTop(value) {
    const to = Math.max(0, Math.min(value, this.scrollHeight - height));
    if (to !== top) { top = to; queued = true; }
  },
  get clientHeight() { return height; },
  scrollHeight: 500,
  getBoundingClientRect: () => ({top: 0, bottom: height}),
  toggleAttribute(name, on) { if (name === 'data-more') more = on; },
  querySelector: (sel) => (sel === '[aria-current="true"]' && current >= 0 ? rows[current] : null),
};
const rows = Array.from({length: 10}, (_, i) => ({
  get nextElementSibling() { return i < 9 ? rows[i + 1] : null; },
  getBoundingClientRect: () => ({top: i * 50 - top, bottom: i * 50 + 50 - top}),
}));
const header = {getAttribute: (name) => (name === HEADING ? chat : null)};
const view = {querySelector: (sel) => (sel === `[${HEADING}]` && chat ? header : null)};
const document = {
  documentElement: {},
  getElementById: (id) => (id === LIST_ID && drawn ? list : null),
  querySelector: (sel) => (sel === '.q-wa-chats--open' && open ? view : null),
  addEventListener(type, fn) { heard[type] = fn; },
};
const draw = () => { mutated(); if (frame) { const run = frame; frame = null; run(); } };
const frame_ = () => {
  if (queued) { queued = false; heard.scroll({target: list}); }
  if (height !== seenHeight) { seenHeight = height; resized(); }
};
const scroll = (to) => { list.scrollTop = to; frame_(); };
const resize = (to) => { height = to; frame_(); };
const openChat = (i) => { current = i; chat = 'chat-' + i; draw(); frame_(); };
const closeChat = () => { open = false; current = -1; chat = ''; draw(); open = true; };
const seen = [];
const look = (step) => seen.push([step, top, more]);
"""
)


def _run(steps: str) -> list[list]:
    return _node(_HARNESS + _SCRIPT + steps + "\nconsole.log(JSON.stringify(seen));")


def test_the_list_follows_the_open_chat() -> None:
    seen = _run(
        r"""
openChat(6); look('opened');              // brought above the 32 px fade
draw(); look('refresh');                  // a redraw of the same chat moves nothing
resize(120); look('shorter');             // not scrolled by the owner: still in sight
openChat(9); look('last');                // the last row ends the list: no fade
closeChat(); resize(200); scroll(0); openChat(9); look('reopened');
media.matches = false; openChat(0); look('phone');
"""
    )
    assert seen == [
        ["opened", 182, True],
        ["refresh", 182, True],
        ["shorter", 262, True],
        ["last", 380, False],
        ["reopened", 300, False],
        ["phone", 300, False],
    ]


def test_the_list_never_moves_under_an_owner_who_scrolled_it() -> None:
    seen = _run(
        r"""
openChat(6); scroll(0); look('owner away');
resize(180); look('resized');
draw(); frame_(); look('refresh');
scroll(182); resize(120); look('came back by hand');
"""
    )
    assert seen == [
        ["owner away", 0, True],
        ["resized", 0, True],
        ["refresh", 0, True],
        ["came back by hand", 182, True],
    ]


def test_a_scroll_of_its_own_or_of_a_new_height_is_not_the_owners() -> None:
    seen = _run(
        r"""
current = 6; chat = 'chat-6'; draw();     // the write's `scroll` has not arrived yet
resize(120); look('shrank in between');   // and the list is shorter when it does
height = 450; top = 50; queued = true; frame_();   // grew: the browser clamps and says so
resize(120); look('after a clamp');
"""
    )
    assert seen == [
        ["shrank in between", 262, True],
        ["after a clamp", 262, True],
    ]


def test_a_row_that_shows_up_later_does_not_pull_the_list() -> None:
    """A chat opened by its address whose row is not among those loaded («Ver más», the
    15 s refresh or another filter brings it later)."""
    seen = _run(
        r"""
chat = 'chat-6'; draw(); frame_();        // the list is drawn, without the row
current = 6; draw(); frame_(); look('row arrives later');
resize(120); look('then a resize');
drawn = false; draw(); drawn = true; draw(); frame_(); look('the list drawn again');
"""
    )
    assert seen == [
        ["row arrives later", 0, True],
        ["then a resize", 0, True],
        ["the list drawn again", 0, True],
    ]


def test_a_chat_opened_by_address_is_shown_when_the_list_first_arrives() -> None:
    seen = _run(
        r"""
drawn = false; chat = 'chat-6'; draw();   // the chat answers before the list
drawn = true; current = 6; draw(); frame_(); look('the list arrives');
"""
    )
    assert seen == [["the list arrives", 182, True]]


def test_it_hears_the_attributes_that_mark_a_chat() -> None:
    watched = _node(_HARNESS + _SCRIPT + "\nconsole.log(JSON.stringify(watched));")
    assert set(watched) == {"aria-current", "class", _HEADING}


def test_the_tool_reached_by_keyboard_comes_whole_into_sight() -> None:
    result = _node(
        _HARNESS
        + _SCRIPT
        + r"""
const row = {scrollLeft: 0, getBoundingClientRect: () => ({left: 0, right: 400})};
const tool = (keyboard) => ({
  closest: (sel) => (sel === '.q-wa-chats--open .q-reply-tools' ? row : null),
  matches: (sel) => sel === ':focus-visible' && keyboard,
  getBoundingClientRect: () => ({left: 360 - row.scrollLeft, right: 480 - row.scrollLeft}),
});
heard.focusin({target: tool(false)});
const pressed = row.scrollLeft;
heard.focusin({target: tool(true)});
console.log(JSON.stringify({pressed, tabbed: row.scrollLeft}));
"""
    )
    assert result == {"pressed": 0, "tabbed": 112}
