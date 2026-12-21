"""m-25205615 (D9), Deivid's 3140 on PR #944 (round 9): stretching the handles of an AI part not
created yet on a DESKTOP track. The glass frame with its handles was drawn in px at the scale of
the moment the handle was taken (`track width / total`), while the block, the ruler and the
parts after it are drawn in seconds over the CURRENT total — and the total only changed at the
release. So the frame grew past the block, the parts after it slid by a stale amount and left
the track, and a shrunk part left seconds over.

`assets/timeline-drag.js` run by `node` over the fake DOM of the other secs tests, plus a tiny
layout engine: every element's box is worked out from what the stylesheet would resolve (the
optimistic layer wins over the screen's own `--b-start` / `--b-len` / `--tl-total`) over a track
1000 px wide. After EVERY frame of the drag and after the release it checks that:
(a) the frame sits exactly on its block (same left and width), its handles ride the block;
(b) nothing — block, row of references, frame — leaves the track [0, 1000];
(c) the ruler's total equals the sum of the parts, the clock's `max` and the marks agree;
(d) nothing overlaps and nothing starts before 0.
Skipped where `node` is not installed."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from .test_timeline_drag_text_pointer_js import _HARNESS
from .test_timeline_secs_react_js import _SCENE
from .test_timeline_secs_release_js import _CLOCK

_ASSETS = Path(__file__).resolve().parent.parent / "assets"
_NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(_NODE is None, reason="node is not installed")

_LAYOUT = r"""
// the fake DOM keeps `cls` apart from `className`: the script sets the latter on what it creates
Object.defineProperty(El.prototype, "className", {
  set: function (v) { this.cls = new Set(String(v).split(/\s+/).filter(Boolean)); },
  get: function () { return Array.from(this.cls).join(" "); },
});
El.prototype.remove = function () {
  var p = this.parentElement;
  if (p) p.children = p.children.filter(function (x) { return x !== this; }, this);
  this.parentElement = null;
};
// a computed custom property reads the cascade: the optimistic layer first (`!important`)
global.getComputedStyle = function (el) {
  return { getPropertyValue: function (n) {
    if (el === root && n === "--tl-total" && "data-tl-opt-total" in el.attrs) {
      return el.style.getPropertyValue("--o-total");
    }
    return el.style.getPropertyValue(n) || (el && el.css && el.css[n]) || "";
  } };
};
var W = 1000;
function shownOf(el, n, a, o) {
  // the cascade: the layer's marked value, else the screen's (inline, or from a class)
  if (a in el.attrs) return parseFloat(el.style.getPropertyValue(o));
  var own = el.style.getPropertyValue(n);
  return parseFloat(own !== "" ? own : (el.css && el.css[n]) || "");
}
function totalNow() { return shownOf(root, "--tl-total", "data-tl-opt-total", "--o-total"); }
function boxAt(left, width) {
  return { left: left, width: width, right: left + width, top: 240, bottom: 280, height: 40 };
}
function placed(el) {
  var s = shownOf(el, "--b-start", "data-tl-opt-start", "--o-start");
  var l = shownOf(el, "--b-len", "data-tl-opt-len", "--o-len");
  var T = totalNow();
  return { left: W * s / T, width: W * l / T };
}
function boxOf(el) {
  return function () {
    var b = placed(el);
    return boxAt(b.left, b.width);
  };
}
rows.forEach(function (r) {
  r.item.getBoundingClientRect = boxOf(r.item);
  r.block.getBoundingClientRect = r.item.getBoundingClientRect;
  r.fold.getBoundingClientRect = boxOf(r.fold);
  r.end.getBoundingClientRect = function () {
    var b = placed(r.item);
    return boxAt(b.left + b.width, 10);
  };
  r.start.getBoundingClientRect = function () {
    var b = placed(r.item);
    return boxAt(b.left - 10, 10);
  };
});
// the frame (`.q-tl__trim`, a child of the item): px or % of the item's own box
function frameBox(item) {
  var f = item.children.filter(function (c) { return c.cls.has("q-tl__trim"); })[0];
  if (!f) return null;
  var host = item.getBoundingClientRect();
  var w = f.style.width || "0px", l = f.style.left || "0px";
  var width = /%$/.test(w) ? host.width * parseFloat(w) / 100 : parseFloat(w);
  return boxAt(host.left + parseFloat(l), width);
}
var fits = [];
window.__qTimeline = { fit: function (r) { fits.push(r); } };
function frame(tag) {
  var EPS = 0.51;
  function bad(msg) { viol.push(tag + ": " + msg); }
  rows.forEach(function (r, i) {
    var it = r.item.getBoundingClientRect(), f = frameBox(r.item);
    var n = "part " + (i + 1);
    if (f && (Math.abs(f.left - it.left) > EPS || Math.abs(f.width - it.width) > EPS)) {
      bad("the frame of " + n + " is at " + f.left.toFixed(1) + "+" + f.width.toFixed(1)
        + ", its block at " + it.left.toFixed(1) + "+" + it.width.toFixed(1));
    }
    if (it.right > W + EPS || it.left < -EPS) {
      bad(n + " leaves the track: " + it.left + ".." + it.right);
    }
    var fo = r.fold.getBoundingClientRect();
    if (fo.right > W + EPS) bad("the row of " + n + " leaves the track: " + fo.right);
    [r.end, r.start].forEach(function (h) {
      if (h.style.transform) bad("a handle of " + n + " wears a transform: " + h.style.transform);
    });
    if (r.item.style.transform) bad(n + " wears a px transform: " + r.item.style.transform);
  });
  check(tag, false);
}
function press(i, edge) {
  var r = rows[i], b = r.item.getBoundingClientRect();
  var x = edge === "start" ? b.left - 5 : b.right + 5;
  fire("pointerdown", { target: edge === "start" ? r.start : r.end, clientX: x, clientY: 260 });
  return x;
}
// a drag that goes `path` seconds from where it was taken (66.7 px a second at 15 s), frame
// by frame
function stretch(i, edge, path) {
  var x0 = press(i, edge), px = W / 15, h = edge === "start" ? rows[i].start : rows[i].end;
  var sign = edge === "start" ? -1 : 1;
  frame("down");
  path.forEach(function (s, k) {
    fire("pointermove", { target: h, clientX: x0 + sign * s * px, clientY: 260 });
    frame("move " + (k + 1) + " (" + s + " s)");
  });
  var last = path[path.length - 1];
  fire("pointerup", { target: h, clientX: x0 + sign * last * px, clientY: 260 });
  frame("released");
}
"""


def _scene(steps: str) -> dict[str, object]:
    script = (
        _HARNESS
        + _CLOCK
        + _SCENE
        + _LAYOUT
        + f"require({json.dumps(str(_ASSETS / 'timeline-drag-core.js'))});\n"
        + f"require({json.dumps(str(_ASSETS / 'timeline-drag.js'))});\n"
        + steps
        + "\nconsole.log(JSON.stringify({ viol: viol, model: model, fits: fits.length }));"
        + "\nprocess.exit(0);\n"
    )
    run = subprocess.run([_NODE, "-e", script], capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, run.stderr[-1500:]
    return json.loads(run.stdout)


def _clean(got: dict[str, object]) -> None:
    assert got["viol"] == [], "\n".join(got["viol"])  # type: ignore[arg-type]


def test_the_frame_stays_on_its_block_while_an_end_handle_is_stretched() -> None:
    # part 2 from 5 s to 7, then 9, then back to 6: at 5 / 7 / 9 / 6 s the total is 15 / 17 /
    # 19 / 16, so the scale (track width / total) changes with every step
    got = _scene('stretch(1, "end", [1, 2, 4, 1]);')
    _clean(got)


def test_the_frame_stays_on_its_block_while_a_part_is_shrunk() -> None:
    # Deivid's second capture: part 2 down to 2 s; what comes after slides left with it
    got = _scene('stretch(1, "end", [-1, -2, -3]);')
    _clean(got)


def test_the_last_part_stretched_never_leaves_the_track() -> None:
    got = _scene('stretch(2, "end", [2, 5]);')
    _clean(got)


def test_the_start_handle_stretches_the_same_part_and_the_frame_follows() -> None:
    got = _scene('stretch(1, "start", [1, 3, 2]);')
    _clean(got)


def test_after_the_release_and_the_screens_answer_the_track_is_still_exact() -> None:
    got = _scene(
        r"""
stretch(0, "end", [1, 3]);
settleAll("answered");
frame("after the answer");
"""
    )
    _clean(got)


def test_the_drag_draws_the_clock_and_the_ruler_by_steps_and_fits_once_at_the_end() -> None:
    # the clock and the ruler's step are drawn from numbers at each new total (`fitLive`); the
    # glass and the joins' points are put right ONCE, when the layer ends (`fit`)
    got = _scene(
        r"""
var live = [];
window.__qTimeline.fitLive = function (r, o) { live.push(o.px); };
var x0 = press(1, "end"), h = rows[1].end;
[1, 2, 3].forEach(function (s) {
  fire("pointermove", { target: h, clientX: x0 + s * (W / 15), clientY: 260 });
});
if (fits.length) viol.push("a step fitted the whole timeline: " + fits.length);
if (live.length < 3) viol.push("the clock and ruler step were not drawn by steps: " + live.length);
fire("pointerup", { target: h, clientX: x0 + 3 * (W / 15), clientY: 260 });
settleAll("answered");
if (fits.length < 1) viol.push("nothing put the glass and the joins right at the end");
"""
    )
    _clean(got)


def test_a_drag_given_up_with_escape_leaves_nothing_of_the_live_layer() -> None:
    got = _scene(
        r"""
var x0 = press(1, "end");
fire("pointermove", { target: rows[1].end, clientX: x0 + 3 * (W / 15), clientY: 260 });
frame("moving");
fire("keydown", { target: rows[1].end, key: "Escape" });
check("given up", true);
frame("given up");
"""
    )
    _clean(got)


# -- round 10 (review of the first fix) --------------------------------------------------------

# a phone: 44 px a second, the tracks slide inside a 375 px scroller, a 12 px margin before the
# first block and the rest of the box after the last; the browser clamps `scrollLeft` when the
# canvas shrinks (the `fit` spy stands for that)
_PHONE = r"""
root.children[0].css["--tl-mode"] = "phone";
root.css["--tl-px"] = "44";
var scr = scroller;
scr.clientWidth = 375;
scr.scrollLeft = 0;
Object.defineProperty(scr, "scrollWidth", {
  get: function () { return 12 + totalNow() * 44 + 363; },
});
scr.getBoundingClientRect = function () { return boxAt(0, 375); };
canvas.getBoundingClientRect = function () { return boxAt(-scr.scrollLeft, 1000); };
function placed(el) {
  var s = shownOf(el, "--b-start", "data-tl-opt-start", "--o-start");
  var l = shownOf(el, "--b-len", "data-tl-opt-len", "--o-len");
  return { left: 12 + 44 * s, width: 44 * l };
}
window.__qTimeline = { fit: function (r) {
  fits.push(r);
  var m = scr.scrollWidth - scr.clientWidth;
  if (scr.scrollLeft > m) scr.scrollLeft = m;
} };
"""

# the page's frames are the test's to run
_FRAMES = r"""
var rafs = [];
global.requestAnimationFrame = function (fn) { rafs.push(fn); return rafs.length; };
global.cancelAnimationFrame = function () {};
function flush() { var run = rafs; rafs = []; run.forEach(function (fn) { fn(); }); }
"""


# round 11: the numbers the page shows, read part by part after every pointer event. The
# expectations are computed in Python from the model (five parts of 5 s, one dragged), never
# from the script's own formula or the stylesheet's.
_TRACE = r"""
var PXS = W / 15;
var trace = [];
function startOf(el) { return shownOf(el, "--b-start", "data-tl-opt-start", "--o-start"); }
function lenOf(el) { return shownOf(el, "--b-len", "data-tl-opt-len", "--o-len"); }
function snap(tag) {
  return {
    tag: tag,
    starts: rows.map(function (r) { return startOf(r.item); }),
    lens: rows.map(function (r) { return lenOf(r.item); }),
    foldStarts: rows.map(function (r) { return startOf(r.fold); }),
    foldLens: rows.map(function (r) { return lenOf(r.fold); }),
    total: totalNow(),
  };
}
// the handle taken, moved through `path` (seconds more, in the direction that makes the part
// longer), then let go; the page is read after each step
function walk(i, edge, path) {
  var x0 = press(i, edge), h = edge === "start" ? rows[i].start : rows[i].end;
  var sign = edge === "start" ? -1 : 1;
  path.forEach(function (s) {
    fire("pointermove", { target: h, clientX: x0 + sign * s * PXS, clientY: 260 });
    trace.push(snap("move " + s));
  });
  fire("pointerup", { target: h, clientX: x0 + sign * path[path.length - 1] * PXS, clientY: 260 });
  trace.push(snap("released"));
}
"""


def _walk(before: str, steps: str) -> list[dict[str, object]]:
    script = (
        _HARNESS
        + _CLOCK
        + _SCENE
        + _LAYOUT
        + _TRACE
        + before
        + f"require({json.dumps(str(_ASSETS / 'timeline-drag-core.js'))});\n"
        + f"require({json.dumps(str(_ASSETS / 'timeline-drag.js'))});\n"
        + steps
        + "\nconsole.log(JSON.stringify(trace));\nprocess.exit(0);\n"
    )
    run = subprocess.run([_NODE, "-e", script], capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, run.stderr[-1500:]
    return json.loads(run.stdout)


def _expect(frame: dict[str, object], part: int, value: int) -> None:
    """Three parts of 5 s, part `part` (0-based) of `value` s: each starts where the one before
    ends, the rows under them do too, the total is their sum."""
    lens = [5] * 3
    lens[part] = value
    starts = [sum(lens[:k]) for k in range(3)]
    tag = frame["tag"]
    assert frame["lens"] == lens, tag
    assert frame["starts"] == starts, tag
    assert frame["foldStarts"] == starts, tag
    assert frame["foldLens"] == lens, tag
    assert frame["total"] == sum(lens), tag


def _scene_with(before: str, steps: str) -> dict[str, object]:
    script = (
        _HARNESS
        + _CLOCK
        + _SCENE
        + _LAYOUT
        + before
        + f"require({json.dumps(str(_ASSETS / 'timeline-drag-core.js'))});\n"
        + f"require({json.dumps(str(_ASSETS / 'timeline-drag.js'))});\n"
        + steps
        + "\nconsole.log(JSON.stringify({ viol: viol, asked: asked,"
        + " out: typeof out === 'undefined' ? null : out }));\nprocess.exit(0);\n"
    )
    run = subprocess.run([_NODE, "-e", script], capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, run.stderr[-1500:]
    return json.loads(run.stdout)


def test_on_a_phone_a_shortened_part_at_the_end_of_the_tracks_keeps_its_value_still() -> None:
    # scrolled to the end, part 3 shortened by 1 s: the canvas shrinks and the browser takes
    # `scrollLeft` down with it — the value must not fall while the finger does not move
    got = _scene_with(
        _PHONE,
        r"""
scr.scrollLeft = scr.scrollWidth - scr.clientWidth;
fire("pointerdown", { target: rows[2].end, clientX: 300, clientY: 260 });
fire("pointermove", { target: rows[2].end, clientX: 256, clientY: 260 });
for (var k = 0; k < 3; k++) {
  fire("pointermove", { target: rows[2].end, clientX: 256, clientY: 260 });
}
var out = { total: totalNow() };
fire("pointerup", { target: rows[2].end, clientX: 256, clientY: 260 });
""",
    )
    assert got["asked"] == [{"id": "ai:p3", "what": "end", "value": 4}]
    assert got["out"]["total"] == 14  # type: ignore[index]


def test_on_a_phone_the_auto_scroll_limit_is_measured_at_each_frame() -> None:
    script = (_ASSETS / "timeline-drag.js").read_text(encoding="utf-8")
    loop = script[script.index("function trimLoop") :]
    assert "scrollWidth - t.scroller.clientWidth" in loop[: loop.index("function trimClear")]


def test_a_handle_that_loses_its_capture_gives_up_and_leaves_nothing_of_the_layer() -> None:
    got = _scene(
        r"""
var x0 = press(1, "end");
fire("pointermove", { target: rows[1].end, clientX: x0 + 3 * (W / 15), clientY: 260 });
frame("moving");
fire("lostpointercapture", { target: rows[1].end });
check("capture lost", true);
if ("data-tl-trimming" in root.attrs) viol.push("still trimming");
"""
    )
    _clean(got)


def test_nodes_replaced_by_the_screen_mid_drag_get_the_layer_again() -> None:
    got = _scene_with(
        _FRAMES,
        r"""
var x0 = press(1, "end");
fire("pointermove", { target: rows[1].end, clientX: x0 + 2 * (W / 15), clientY: 260 });
// React draws part 3 again as new nodes (the old ones leave the page)
var old = rows[2].item, lane = old.parentElement;
var fresh = new El(["q-tl__item"], {});
fresh.style.setProperty("--b-start", "10");
fresh.style.setProperty("--b-len", "5");
fresh.append(new El(["q-tl__block"], { "data-tl-block": "ai", "data-tl-id": "ai:p3",
  "data-tl-len": "5" }));
lane.children[lane.children.indexOf(old)] = fresh;
fresh.parentElement = lane;
old.isConnected = false;
answer([{ addedNodes: [fresh] }]);
flush();
var out = { mark: "data-tl-opt-start" in fresh.attrs, start: fresh.style["--o-start"] };
""",
    )
    assert got["out"] == {"mark": True, "start": "12"}


# -- round 11: what follows slides live, and the start handle stretches both ways ---------------

# Reflex gives a component's `style` to emotion: a CLASS carries `--b-start` / `--b-len` /
# `--tl-total`, never the element's own `style` attribute. The script has to read them from the
# computed style (`getComputedStyle`), which is what the fake DOM does here: they sit in `css`.
_EMOTION = r"""
allNodes.concat(ruler.children, [rows[0].item.parentElement]).forEach(function (el) {
  Object.keys(el.style).forEach(function (n) {
    if (n.indexOf("--") !== 0) return;
    el.css = el.css || {};
    el.css[n] = el.style[n];
    delete el.style[n];
  });
});
"""
_DESKTOP = ""
_PHONE_PX = _PHONE + "PXS = 44;\n"
_MODE = pytest.mark.parametrize(
    "before",
    [_DESKTOP, _PHONE_PX, _EMOTION, _PHONE_PX + _EMOTION],
    ids=["desktop", "phone", "desktop-class", "phone-class"],
)


@_MODE
@pytest.mark.parametrize("part", [0, 1])
def test_the_parts_after_a_stretched_end_handle_slide_with_it_frame_by_frame(
    before: str, part: int
) -> None:
    # to the right (+2 s, +5 s: stops at 10) and back to the left (-3 s, then -4 s: stops at 1)
    path = [2, 5, -3, -4]
    trace = _walk(before, f"walk({part}, 'end', {path});")
    wanted = [7, 10, 2, 1]  # 5 + path, kept to 1…10
    assert len(trace) == len(path) + 1
    for frame, value in zip(trace, wanted, strict=False):
        _expect(frame, part, value)
    _expect(trace[-1], part, wanted[-1])  # and at the release


@_MODE
@pytest.mark.parametrize("part", [0, 1, 2])
def test_the_start_handle_stretches_and_shrinks_the_part_in_place(before: str, part: int) -> None:
    # dragged left it makes the part longer, right shorter; 1…10 s; the part does not move
    path = [2, 5, -3, -4]
    trace = _walk(before, f"walk({part}, 'start', {path});")
    wanted = [7, 10, 2, 1]
    for frame, value in zip(trace, wanted, strict=False):
        _expect(frame, part, value)
        assert frame["starts"][part] == 5 * part, frame["tag"]  # type: ignore[index]
    _expect(trace[-1], part, wanted[-1])


# -- round 12: the references' row never shows a strip past the track ---------------------------


def test_the_references_row_stays_inside_the_track_from_the_drag_to_the_servers_answer() -> None:
    # stretch -> release -> the answer is slow -> it comes (kept to the cap) -> settled
    got = _scene(
        r"""
stretch(1, "end", [2, 5]);
frame("released");
advance(3000);
frame("waiting");
deliver(function () { frame("answered"); });
advance(10000);
frame("settled");
"""
    )
    _clean(got)


def test_the_references_row_clips_for_as_long_as_the_layer_has_a_mark_on_the_page() -> None:
    # the trim mark goes at the release but the guess lives until the answer: the clip has to
    # follow the layer's own marks, or the strip comes back while the server is answering
    css = (_ASSETS / "qualify-creative.css").read_text(encoding="utf-8")
    rule = (
        "[data-q-timeline]:has([data-tl-opt-start], [data-tl-opt-len], [data-tl-opt-total])"
        " .q-tl__refs { overflow-x: clip; }"
    )
    assert rule in css
    assert "[data-q-timeline][data-tl-secs-trim] .q-tl__refs { overflow-x: clip; }" in css
