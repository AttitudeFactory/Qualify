"""m-25205615 (D9, «antes de crear»): the seconds handles of an AI part not created yet —
the math of `assets/timeline-drag-core.js` (`secondsValue`, `secondsKeyDelta`, `joinsFit`,
`joinsKept`, `secondsBalloon`) and what `assets/timeline-drag.js` tells the
screen: released, a key, Escape, the focus leaving. Run by `node` (the drag over the fake
DOM of `test_timeline_drag_text_pointer_js`). Skipped where `node` is not installed."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from .test_timeline_drag_text_pointer_js import _HARNESS

_ASSETS = Path(__file__).resolve().parent.parent / "assets"
_NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(_NODE is None, reason="node is not installed")


def _run(body: str) -> object:
    script = (
        f"const core = require({json.dumps(str(_ASSETS / 'timeline-drag-core.js'))});\n"
        f"console.log(JSON.stringify((() => {{ {body} }})()));\n"
    )
    out = subprocess.run(
        [_NODE, "-e", script], capture_output=True, text=True, timeout=30, check=True
    )
    return json.loads(out.stdout)


# -- the math -------------------------------------------------------------------------------


def test_the_handles_move_one_whole_second_at_a_time() -> None:
    # 44 px a second: 50 px is 1.13 s -> 1 s more; 22 px is half a second -> rounds up
    got = _run(
        "return [50, 22, 21, 0, -50].map(dx => core.secondsValue("
        "{edge: 'end', value: 5, dx: dx, px: 44, min: 1, max: 10}).value);"
    )
    assert got == [6, 6, 5, 5, 4]


def test_the_start_handle_dragged_left_makes_the_part_longer() -> None:
    got = _run(
        "return [-88, 88].map(dx => core.secondsValue("
        "{edge: 'start', value: 5, dx: dx, px: 44, min: 1, max: 10}).value);"
    )
    assert got == [7, 3]


def test_the_seconds_stop_at_1_and_10_and_say_why() -> None:
    got = _run(
        "const f = dx => core.secondsValue({edge: 'end', value: 5, dx: dx, px: 44, min: 1,"
        " max: 10}); return [f(1000), f(-1000), f(4 * 44), f(-4 * 44)];"
    )
    assert got == [
        {"value": 10, "hit": "ten"},
        {"value": 1, "hit": "min"},
        {"value": 9, "hit": ""},
        {"value": 1, "hit": ""},
    ]


def test_the_videos_60_s_stop_it_sooner_than_10() -> None:
    # the video leaves room for 7 s only (`aria-valuemax`)
    got = _run(
        "return core.secondsValue({edge: 'end', value: 5, dx: 1000, px: 44, min: 1, max: 7});"
    )
    assert got == {"value": 7, "hit": "room"}


def test_the_keys_change_one_second_and_home_end_go_to_the_bounds() -> None:
    got = _run(
        "return ['ArrowRight', 'ArrowUp', 'ArrowLeft', 'ArrowDown', 'Home', 'End', 'a']"
        ".map(core.secondsKeyDelta);"
    )
    assert got == [1, 1, -1, -1, -99, 99, 0]
    # Home / End land on the bounds through the same step
    last = _run(
        "return [core.secondsKeyDelta('End'), core.secondsKeyDelta('Home')]"
        ".map(d => core.secondsValue({edge: 'end', value: 5, dx: d * 44, px: 44, min: 1, max: 8})"
        ".value);"
    )
    assert last == [8, 1]


def test_joins_fit_by_the_servers_rule_with_the_blocks_own_frames() -> None:
    # `block_transition_room_problems`: eaten + 9 free frames > frames = does not fit; a part
    # of 1 s at 30 fps is 30 frames. Equal fits (the signed «si son iguales, cabe»).
    got = _run(
        "const f = (before, after, length) => core.joinsFit("
        "{before: before, after: after, length: length, fps: 30, free: 9});"
        "return [f(15, 6, 1), f(15, 7, 1), f(15, 15, 1), f(15, 15, 2), f(0, 0, 1)];"
    )
    # 15+6+9 = 30 = 30 fits; 31 does not; 39 does not in 1 s but does in 2 s; no joins fit
    assert got == [True, False, False, True, True]
    # without the blocks' own frames the signed rule is eaten <= frames
    assert _run("return core.joinsFit({before: 15, after: 15, length: 1, fps: 30});") is True


def test_a_join_that_no_longer_fits_goes_to_cut_on_the_side_that_moved() -> None:
    got = _run(
        "const k = side => core.joinsKept({before: 15, after: 15, length: 1, fps: 30,"
        " free: 9, side: side}); return [k('start'), k('end'), core.joinsKept({before: 15,"
        " after: 15, length: 3, fps: 30, free: 9, side: 'end'})];"
    )
    assert got == [
        {"before": 0, "after": 15, "cut": ["before"]},
        {"before": 15, "after": 0, "cut": ["after"]},
        {"before": 15, "after": 15, "cut": []},
    ]


def test_the_balloon_and_the_dots_use_the_screens_words() -> None:
    words = {
        "bubble": "{n} s · {desde} a {hasta}",
        "short": " · se crea de 4 s",
        "below": 4,
        "ten": "10 s · lo más que dura una parte",
        "room": "Tu video llegó a 60 s",
        "min": "1 s · lo mínimo",
    }
    got = _run(
        f"const w = {json.dumps(words)}; const b = o => core.secondsBalloon(Object.assign("
        "{words: w, start: 4}, o)); return [b({value: 5}), b({value: 3}), b({value: 10,"
        " hit: 'ten'}), b({value: 6, hit: 'room'}), b({value: 1, hit: 'min'})];"
    )
    assert got[0] == "5 s · 0:04 a 0:09"  # type: ignore[index]
    assert got[1] == "3 s · 0:04 a 0:07 · se crea de 4 s"  # type: ignore[index]
    assert got[2:] == [words["ten"], words["room"], words["min"]]  # type: ignore[index]
    assert _run("return typeof core.secondsDots;") == "undefined"  # the dots row is gone


# -- what the screen hears --------------------------------------------------------------------

_PART = r"""
// «Parte con IA 1»: 5 s at 100 px a second, its two seconds handles
var aiItem = lane.append(new El(["q-tl__item"], {},
  { rect: { left: 500, top: 180, width: 500, height: 40 } }));
var aiBlock = aiItem.append(new El(["q-tl__block"], {
  "data-tl-block": "ai", "data-tl-id": "ai:p1", "data-tl-start": "5", "data-tl-len": "5",
}, { rect: { left: 500, top: 180, width: 500, height: 40 } }));
function handle(edge) {
  return aiItem.append(new El(["q-tl__handle"], {
    "data-tl-handle": edge, "data-tl-id": "ai:p1", "aria-valuenow": "5", "aria-valuemin": "1",
    "aria-valuemax": "10", "data-tl-secs": '{"before":15,"after":15,"fps":30,"free":9}',
  }, { rect: { left: edge === "end" ? 990 : 500, top: 180, width: 10, height: 40 } }));
}
var endHandle = handle("end");
var startHandle = handle("start");
"""


def _heard(steps: str, before: str = "") -> list[dict]:
    """Load both scripts (after `before`), run `steps` and list, in order, what the screen
    heard (each click of the hidden trigger reports `window.__qTimelineDrop`)."""
    script = (
        _HARNESS
        + _PART
        + "document.documentElement = { clientWidth: 1000 };\nglobal.innerWidth = 1000;\n"
        + "[endHandle, startHandle, aiItem, aiBlock].forEach(function (el) {\n"
        + "  el.style.setProperty = function (n, v) { el.style[n] = v; };\n"
        + "  el.style.removeProperty = function (n) { delete el.style[n]; };\n});\n"
        + before
        + "var heard = [];\ntrigger.click = function () { heard.push(window.__qTimelineDrop); };\n"
        + f"require({json.dumps(str(_ASSETS / 'timeline-drag-core.js'))});\n"
        + f"require({json.dumps(str(_ASSETS / 'timeline-drag.js'))});\n"
        + steps
        + "\nsetTimeout(function () { console.log(JSON.stringify(heard)); process.exit(0); },"
        " 1000);\n"  # the keys' pause is 300 ms: room for it and for the timers after it
    )
    out = subprocess.run([_NODE, "-e", script], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr[-1500:]
    return json.loads(out.stdout)


def test_the_end_handle_released_two_seconds_longer_is_heard_once_at_the_drop() -> None:
    heard = _heard(
        r"""
fire("pointerdown", { target: endHandle, clientX: 995, clientY: 200 });
fire("pointermove", { target: endHandle, clientX: 1100, clientY: 200 });
fire("pointermove", { target: endHandle, clientX: 1195, clientY: 200 });
fire("pointerup", { target: endHandle, clientX: 1195, clientY: 200 });
"""
    )
    # nothing is said while it moves: only the drop counts
    assert heard == [{"id": "ai:p1", "what": "end", "value": 7}]


def test_the_start_handle_released_says_start_and_the_new_seconds() -> None:
    heard = _heard(
        r"""
fire("pointerdown", { target: startHandle, clientX: 505, clientY: 200 });
fire("pointermove", { target: startHandle, clientX: 520, clientY: 200 });
fire("pointermove", { target: startHandle, clientX: 705, clientY: 200 });
fire("pointerup", { target: startHandle, clientX: 705, clientY: 200 });
"""
    )
    assert heard == [{"id": "ai:p1", "what": "start", "value": 3}]


def test_keys_step_at_once_and_the_focus_leaving_settles_the_joins() -> None:
    heard = _heard(
        r"""
fire("keydown", { target: endHandle, key: "ArrowRight" });
fire("keydown", { target: endHandle, key: "ArrowRight" });
fire("focusout", { target: endHandle, relatedTarget: startHandle });  // same part: not left
fire("focusout", { target: endHandle, relatedTarget: null });
fire("focusout", { target: endHandle, relatedTarget: null });  // nothing left to settle
"""
    )
    # two keys in a row are ONE event with the final place (5 -> 6 -> 7: «7»), never how far to
    # step; the focus leaving sends what was waiting, then settles the joins
    assert heard == [
        {"id": "ai:p1", "what": "step", "value": 7},
        {"id": "ai:p1", "what": "settle-end", "value": 0},
    ]


def test_five_arrows_in_a_row_are_one_event_with_the_last_value_after_a_pause() -> None:
    heard = _heard(
        r"""
for (var i = 0; i < 5; i++) fire("keydown", { target: endHandle, key: "ArrowRight" });
heard.push({ before: heard.length });   // nothing left yet: the keys have not paused
"""
    )
    assert heard[0] == {"before": 0}
    assert heard[1:] == [{"id": "ai:p1", "what": "step", "value": 10}]  # 5 + 5 = 10


def test_enter_sends_the_waiting_keys_at_once_and_blur_does_too() -> None:
    heard = _heard(
        r"""
fire("keydown", { target: endHandle, key: "ArrowRight" });
fire("keydown", { target: endHandle, key: "ArrowRight" });
fire("keydown", { target: endHandle, key: "Enter" });
heard.push({ afterEnter: heard.length });
fire("keydown", { target: endHandle, key: "ArrowLeft" });
fire("focusout", { target: endHandle, relatedTarget: null });
"""
    )
    assert heard == [
        {"id": "ai:p1", "what": "step", "value": 7},
        {"afterEnter": 1},
        {"id": "ai:p1", "what": "step", "value": 6},
        {"id": "ai:p1", "what": "settle-end", "value": 0},
    ]


def test_a_key_moves_the_end_handle_one_whole_second_whatever_the_screen_is_slow_to_say() -> None:
    # 2x ← from 5 s is 3 s (not 1 s), 4x → from 3 s is 7 s (not 10 s): the handle still shows
    # 5 while the keys go, as when the screen has not answered yet
    heard = _heard(
        r"""
function tap(key) {  // a key, then Enter: the screen is told at once
  fire("keydown", { target: endHandle, key: key });
  fire("keydown", { target: endHandle, key: "Enter" });
}
for (var i = 0; i < 2; i++) tap("ArrowLeft");
for (var j = 0; j < 4; j++) tap("ArrowRight");
"""
    )
    assert [h["value"] for h in heard] == [4, 3, 4, 5, 6, 7]


def test_a_key_after_the_screen_answered_starts_from_what_the_handle_shows_now() -> None:
    heard = _heard(
        r"""
function tap(key) {
  fire("keydown", { target: endHandle, key: key });
  fire("keydown", { target: endHandle, key: "Enter" });
}
tap("ArrowLeft");                                            // asks for 4
endHandle.setAttribute("aria-valuenow", "4");                // the screen answered
tap("ArrowLeft");                                            // 4 -> 3
endHandle.setAttribute("aria-valuenow", "10");               // redrawn by something else
tap("End");
tap("Home");
"""
    )
    assert [h["value"] for h in heard] == [4, 3, 10, 1]


def test_the_keys_stop_at_the_bounds_the_handle_says() -> None:
    got = _run(
        "const t = (key, value) => core.secondsKeyTarget({key, value, min: 1, max: 7});"
        "return [t('ArrowRight', 7), t('ArrowLeft', 1), t('End', 3), t('Home', 3),"
        " t('ArrowUp', 2), t('ArrowDown', 2.6), core.secondsKeyTarget({key: 'End', value: 5})];"
    )
    assert got == [7, 1, 7, 1, 3, 2, 10]


def test_escape_gives_back_what_the_keys_changed_and_only_then() -> None:
    heard = _heard(
        r"""
var untouched = fire("keydown", { target: endHandle, key: "Escape" });
fire("keydown", { target: startHandle, key: "ArrowLeft" });
fire("keydown", { target: startHandle, key: "Enter" });      // the screen was told
var undone = fire("keydown", { target: startHandle, key: "Escape" });
heard.push({ untouchedPrevented: untouched.defaultPrevented,
  undonePrevented: undone.defaultPrevented });
"""
    )
    assert heard == [
        {"id": "ai:p1", "what": "step", "value": 4},
        {"id": "ai:p1", "what": "undo", "value": 0},
        {"untouchedPrevented": False, "undonePrevented": True},
    ]


def test_escape_over_keys_the_screen_was_not_told_about_yet_just_takes_them_back() -> None:
    heard = _heard(
        r"""
fire("keydown", { target: startHandle, key: "ArrowLeft" });
var undone = fire("keydown", { target: startHandle, key: "Escape" });
heard.push({ undonePrevented: undone.defaultPrevented });
"""
    )
    # nothing was sent, nothing is given back (and the pause that follows sends nothing)
    assert heard == [{"undonePrevented": True}]


def test_a_handle_that_leaves_the_page_settles_too() -> None:
    # the block was changed: the screen redrew and the handle's node is gone, no focusout
    heard = _heard(
        r"""
fire("keydown", { target: endHandle, key: "ArrowRight" });
endHandle.isConnected = false;
watchers.forEach(function (w) { if (w.fn) w.fn(); });
watchers.forEach(function (w) { if (w.fn) w.fn(); });  // once only
fire("focusout", { target: endHandle, relatedTarget: null });  // and not again
""",
        before=(
            "var watchers = [];\n"
            "global.MutationObserver = class {\n"
            "  constructor(fn) { this.fn = fn; watchers.push(this); }\n"
            "  observe() {}\n"
            "  disconnect() { this.fn = null; }\n"
            "};\n"
        ),
    )
    assert heard == [
        {"id": "ai:p1", "what": "step", "value": 6},
        {"id": "ai:p1", "what": "settle-end", "value": 0},
    ]
