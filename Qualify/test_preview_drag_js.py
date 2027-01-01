"""m-25454613 / m-25454614: `assets/preview-drag.js` run by `node` over a tiny fake DOM (the
one of `test_timeline_drag_text_pointer_js.py`): a frame 270 × 480 px (1 px = 4 of the
video's), with a text and the logo. What the screen hears, and where things are left when
a gesture is called off. Skipped where `node` is not installed."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from . import clip_texts_vm
from .test_timeline_drag_text_pointer_js import _HARNESS

_ASSETS = Path(__file__).resolve().parent.parent / "assets"
_NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(_NODE is None, reason="node is not installed")

#: The fake DOM only: its timeline starts at this comment.
_DOM = _HARNESS.split("// A desktop timeline")[0]

# The layout is a stub with the real contract (`hold` puts the element at a position, kept
# inside the safe zone; `drop` puts back what it had): the real one needs a browser.
_STAGE = r"""
global.requestAnimationFrame = function (fn) { fn(); return 0; };
global.addEventListener = function (type, fn) { listeners.push({ type: type, fn: fn }); };
global.__qVideoTextLayout = { SAFE_ZONE: [64, 270, 1016, 1536] };
function inside(v, low, high, size) {
  return Math.min(Math.max(v, low + size / 2), high - size / 2);
}
function lay(el) {
  var at = el.__qHold ? el.__qHold.at : el.saved;
  var band = el.getAttribute("data-layout") === "band";
  var cx = band ? 540 : inside(at.x * 1080, 64, 1016, el.w);
  var cy = inside(at.y * 1920, 270, 1536, el.h);
  el.__qLaid = { box: { x: cx - el.w / 2, y: cy - el.h / 2, w: el.w, h: el.h }, backdrop: null };
}
global.__qPreviewLayout = {
  hold: function (el, at, live) { el.__qHold = { at: at, live: live }; lay(el); },
  drop: function (el, before) { el.__qHold = before || null; lay(el); },
  elementOf: function (host, handle) { return handle.thing; },
  repaint: function () { repainted += 1; },
};
var repainted = 0;
var paused = 0;
global.__qEditPreview = { seq: { pause: function () { paused += 1; } } };

var host = new El([], {
  "data-edit-seq-host": "", "data-vt-chosen": "", "data-edit-state": "playing" });
var frame = host.append(new El(["q-edit-preview__frame"], {}));
frame.clientWidth = 270;
var picture = frame.append(new El(["picture"], {}));
var play = frame.append(new El(["play"], {}));
play.matches = function (sel) { return sel === "button" || El.prototype.matches.call(play, sel); };
function thing(id, w, h, x, y, attrs) {
  var el = frame.append(new El([], attrs));
  el.saved = { x: x, y: y }; el.w = w; el.h = h; lay(el);
  var handle = frame.append(new El([], { "data-vt-handle": id, "aria-label": id }));
  handle.thing = el;
  return handle;
}
var logo = thing("logo", 200, 200, 0.25, 0.25, { "data-vt-logo": "" });
var text = thing("text", 400, 120, 0.5, 0.7, { "data-layout": "box" });
var band = thing("band", 700, 120, 0.5, 0.7, { "data-layout": "band" });
var wide = thing("wide", 940, 120, 0.5, 0.4, { "data-layout": "box" });
var trigger = host.append(new El([], { "data-vt-trigger": "" }));
var why = host.append(new El([], {
  "data-vt-why": "", "data-band": "BAND", "data-wide": "WIDE", "data-logo": "LOGO" }));
var said = host.append(new El([], { "data-vt-said": "", "data-words": WORDS }));
var heard = [];
trigger.click = function () { heard.push(Object.assign({}, window.__qPreviewMove)); };
document.querySelectorAll = function (sel) { return sel === "[data-edit-seq-host]" ? [host] : []; };

function pointer(type, target, x, y, more) {
  return fire(type, Object.assign({ target: target, clientX: x, clientY: y }, more));
}
function press(target, x, y, more) { return pointer("pointerdown", target, x, y, more); }
function go(target, x, y, more) { return pointer("pointermove", target, x, y, more); }
function lift(target, x, y, more) { return pointer("pointerup", target, x, y, more); }
function tap(target) { return fire("click", { target: target }); }
function key(target, name, shift) {
  return fire("keydown", { target: target, key: name, shiftKey: !!shift });
}
var FINGER = { pointerType: "touch" };
function where(handle) { var b = handle.thing.__qLaid.box; return [b.x + b.w / 2, b.y + b.h / 2]; }
"""


def _play(steps: str, *, wait: int = 0, more: str = "null") -> dict:
    script = (
        _DOM
        + f"var WORDS = {json.dumps(json.dumps(clip_texts_vm.POSITION_WORDS))};\n"
        + _STAGE
        + f"require({json.dumps(str(_ASSETS / 'preview-drag.js'))});\n"
        + steps
        + "\nsetTimeout(function () { console.log(JSON.stringify({ heard: heard, more: "
        + more
        + ", live: host.hasAttribute('data-vt-live'), paused: paused, why: why.textContent || '',"
        + f" said: said.textContent || '' }})); process.exit(0); }}, {wait});\n"
    )
    out = subprocess.run(
        [_NODE], input=script, capture_output=True, encoding="utf-8", timeout=30, check=True
    )
    return json.loads(out.stdout)


def test_choosing_draws_the_video_again() -> None:
    """The chosen text shows whole while the video is paused, even as it is appearing."""
    got = _play("tap(text); var once = repainted; tap(text);", more="[once, repainted]")
    assert got["more"] == [1, 1]


def test_a_mouse_moves_the_logo_and_the_screen_hears_it_once() -> None:
    got = _play(
        "press(logo, 50, 50); go(logo, 60, 60); go(logo, 80, 90); go(logo, 90, 110);"
        " lift(logo, 90, 110); tap(logo);"
    )
    # 40 px right and 60 down of a 270 px frame = 160 and 240 of the video's
    assert got["heard"] == [{"id": "logo", "action": "move", "x": 0.3981, "y": 0.375}]
    assert got["live"] is False
    assert got["paused"] == 1
    assert got["said"].startswith("logo. ")


def test_a_press_without_movement_only_chooses() -> None:
    got = _play("press(text, 100, 300); go(text, 102, 301); lift(text, 102, 301); tap(text);")
    assert got["heard"] == [{"id": "text", "action": "choose", "x": 0, "y": 0}]
    assert got["paused"] == 0


def test_the_middle_pulls_and_says_so() -> None:
    got = _play(
        "press(logo, 50, 50); go(logo, 60, 60); go(logo, 114, 50);"
        " var snap = host.getAttribute('data-vt-snap'); lift(logo, 114, 50);",
        more="snap",
    )
    assert got["more"] == "x"
    assert got["heard"][0]["x"] == 0.5


def test_out_of_the_frame_it_stays_at_the_edge_of_the_safe_zone() -> None:
    got = _play("press(logo, 50, 50); go(logo, 60, 60); lift(logo, -900, 4000);")
    x, y = got["heard"][0]["x"], got["heard"][0]["y"]
    assert (x, y) == (round((64 + 100) / 1080, 4), round((1536 - 100) / 1920, 4))


def test_franja_only_goes_up_and_down_and_says_why() -> None:
    got = _play(
        "press(band, 100, 300); go(band, 110, 290); go(band, 160, 250); lift(band, 160, 250);"
    )
    assert got["heard"] == [{"id": "band", "action": "move", "x": 0.5, "y": 0.5958}]
    assert got["why"] == "BAND"


def test_a_text_as_wide_as_the_video_says_why_it_does_not_go_sideways() -> None:
    got = _play(
        "press(wide, 100, 200); go(wide, 110, 200); go(wide, 170, 200); lift(wide, 170, 200);"
    )
    assert got["why"] == "WIDE"


def test_a_finger_scrolls_the_page_until_the_thing_is_chosen() -> None:
    drag = "press(logo, 50, 50, FINGER); go(logo, 60, 90, FINGER); lift(logo, 60, 90, FINGER);"
    assert _play(drag)["heard"] == []
    got = _play("tap(logo); " + drag)
    assert [h["action"] for h in got["heard"]] == ["choose", "move"]


@pytest.mark.parametrize(
    "off",
    [
        "fire('pointercancel', { target: logo, pointerId: 1 });",
        "fire('lostpointercapture', { target: logo, pointerId: 1 });",
        "press(text, 200, 200, { pointerId: 2, pointerType: 'touch', isPrimary: false });",
        "fire('keydown', { target: logo, key: 'Escape' });",
        "fire('blur', {});",
    ],
)
def test_a_gesture_called_off_puts_it_back(off: str) -> None:
    got = _play(
        f"press(logo, 50, 50); go(logo, 60, 60); go(logo, 90, 110); {off}"
        " go(logo, 120, 120); lift(logo, 120, 120);",
        more="where(logo)",
    )
    assert got["heard"] == []
    assert got["live"] is False
    assert got["more"] == [270, 480]


def test_the_browser_does_not_drag_the_selection_while_something_is_moved() -> None:
    got = _play(
        "var idle = fire('dragstart', { target: logo }); press(logo, 50, 50);"
        " var held = fire('dragstart', { target: logo });",
        more="[!!idle.defaultPrevented, !!held.defaultPrevented]",
    )
    assert got["more"] == [False, True]


def test_after_one_called_off_the_next_drag_works() -> None:
    got = _play(
        "press(logo, 50, 50); go(logo, 90, 110);"
        " fire('pointercancel', { target: logo, pointerId: 1 });"
        " press(logo, 50, 50); go(logo, 60, 60); go(logo, 90, 50); lift(logo, 90, 50);"
    )
    assert [h["action"] for h in got["heard"]] == ["move"]


def test_arrows_in_a_row_are_one_move_and_the_page_stays() -> None:
    got = _play(
        "var e = key(logo, 'ArrowRight'); key(logo, 'ArrowRight'); key(logo, 'ArrowDown', true);",
        wait=700,
        more="e.defaultPrevented",
    )
    assert got["more"] is True
    assert got["heard"] == [{"id": "logo", "action": "move", "x": 0.27, "y": 0.3}]


def test_leaving_with_tab_sends_the_arrows_at_once() -> None:
    got = _play("key(logo, 'ArrowRight'); fire('focusout', { target: logo });")
    assert [h["x"] for h in got["heard"]] == [0.26]


def test_enter_chooses_and_escape_lets_go() -> None:
    got = _play("key(logo, 'Enter'); key(logo, 'Escape');")
    assert [h["action"] for h in got["heard"]] == ["choose", "release"]


def test_a_tap_outside_lets_go_and_the_play_button_does_not() -> None:
    assert [h["action"] for h in _play("tap(logo); tap(play);")["heard"]] == ["choose"]
    assert [h["action"] for h in _play("tap(logo); tap(picture);")["heard"]] == [
        "choose",
        "release",
    ]


def test_the_click_that_ends_a_drag_does_not_let_go() -> None:
    got = _play(
        "press(logo, 50, 50); go(logo, 60, 60); go(logo, 90, 110); lift(logo, 90, 110);"
        " tap(picture);"
    )
    assert [h["action"] for h in got["heard"]] == ["move"]


@pytest.mark.parametrize(
    ("change", "left"),
    [("", "WIDE"), ("wide.thing.saved.y = 0.7; lay(wide.thing);", "")],
)
def test_why_it_does_not_go_sideways_goes_once_the_thing_changes(change: str, left: str) -> None:
    got = _play(
        "press(wide, 100, 200); go(wide, 110, 200); go(wide, 170, 200); lift(wide, 170, 200);"
        f" wide.thing.__qHold = null; {change} window.__qPreviewDrag.sync(host);"
    )
    assert got["why"] == left
