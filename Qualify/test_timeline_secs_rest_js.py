"""m-25205615, review of the drag's speed-up (PR #944): what the live layer must give back.

While a seconds handle is held the glass under the chosen block follows by a `translateX`
and the timeline's own watchers stay quiet (`live`). These cases run the REAL `timeline.js`
(its `placeLens`, `fit`, `live`, `fitLive`) next to `timeline-drag.js` over the fake DOM of the
other secs tests, and check that the glass, the watchers and the keys' event are right when:

- a second grab comes before the first one's answer;
- another part's answer arrives in the middle of a drag, or the nodes the cache holds are
  replaced;
- the handle is let go, given up, or the screen never answers: no transform and no transition
  left on the glass, the watchers awake, one `fit` before `live(false)`;
- the keys wait for their pause and the timeline leaves the page meanwhile.

Skipped where `node` is not installed."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from .test_timeline_secs_fit_js import _FRAMES, _NODE, _scene_with

_ASSETS = Path(__file__).resolve().parent.parent / "assets"

pytestmark = pytest.mark.skipif(_NODE is None, reason="node is not installed")

# The real timeline.js, attached to the scene's root (its own watchers are the first ones the
# scene's `MutationObserver` double hears about: `tlWatchers`).
_REAL = (
    r"""
(function () {
  var g = global.getComputedStyle;
  global.getComputedStyle = function (el, pseudo) {
    var r = g(el, pseudo);
    return { getPropertyValue: r.getPropertyValue, transform: "", transition: "" };
  };
})();
var out = {};
canvas.clientTop = 0;
canvas.getBoundingClientRect = function () { return boxAt(0, W); };
rows.forEach(function (r) { r.block.cls.add("q-tl__block"); });
// `placeLens` looks for «chosen item  block»: the fake DOM learns one descendant selector
(function () {
  var all = El.prototype.querySelectorAll;
  El.prototype.querySelectorAll = function (sel) {
    if (sel.indexOf(" ") < 0 || sel.indexOf(",") >= 0 || sel.indexOf(":scope") === 0) {
      return all.call(this, sel);
    }
    var bits = sel.split(" "), found = [];
    all.call(this, bits[0]).forEach(function (a) {
      a.querySelectorAll(bits.slice(1).join(" ")).forEach(function (b) {
        if (found.indexOf(b) < 0) found.push(b);
      });
    });
    return found;
  };
  El.prototype.querySelector = function (sel) { return this.querySelectorAll(sel)[0] || null; };
})();
document.querySelectorAll = function (sel) { return sel === "[data-q-timeline]" ? [root] : []; };
var lens = canvas.append(new El(["q-glass-blob"], {}));
rows[1].item.attrs["data-tl-chosen"] = "true";
var PAD = 3;
delete window.__qTimeline;   // the scene's spy of `fit`: the real one comes now
require("""
    + json.dumps(str(_ASSETS / "timeline-drag-core.js"))
    + r""");
require("""
    + json.dumps(str(_ASSETS / "timeline.js"))
    + r""");
var tlWatchers = watchers.slice();
var calls = [];
(function () {
  var t = window.__qTimeline, fit = t.fit, live = t.live;
  t.fit = function (r) {
    calls.push("fit:" + [lens.style.transform || "", lens.style.transition || "",
      lens.__qLive ? "live" : "rest"].join("|"));
    return fit(r);
  };
  t.live = function (r, on) { calls.push(on ? "live" : "unlive"); return live(r, on); };
})();
function glassLeft() {
  var m = /-?[\d.]+/.exec(lens.style.transform || "");
  return parseFloat(lens.style.left) + (m ? parseFloat(m[0]) : 0);
}
function glassOk(tag) {
  var b = placed(rows[1].item);
  var w = parseFloat(lens.style.width);
  var offL = Math.abs(glassLeft() - (b.left - PAD));
  var offW = Math.abs(w - (b.width + 2 * PAD));
  if (!(offL <= 0.05) || !(offW <= 0.05)) {
    viol.push(tag + ": the glass is at " + glassLeft() + "+" + w + ", the block at "
      + (b.left - PAD) + "+" + (b.width + 2 * PAD));
  }
}
function glassBare(tag) {
  if (lens.style.transform || lens.style.transition || lens.__qLive) {
    viol.push(tag + ": the glass keeps '" + lens.style.transform + "' '" + lens.style.transition
      + "' live=" + lens.__qLive);
  }
}
var px = W / 15;
// the glass first placed by the timeline over the block as drawn
window.__qTimeline.fit(root);
calls.length = 0;
"""
)


def _run(steps: str) -> dict[str, object]:
    got = _scene_with(_FRAMES + _REAL, steps)
    assert got["viol"] == [], "\n".join(got["viol"])  # type: ignore[arg-type]
    return got["out"] or {}  # type: ignore[return-value]


@pytest.mark.parametrize("between", ["flush();", ""], ids=["rested-between", "no-rest-between"])
def test_a_second_grab_before_the_first_ones_answer_goes_on_from_the_glass_it_has(
    between: str,
) -> None:
    _run(
        r"""
var x0 = press(1, "end"), h = rows[1].end;
fire("pointermove", { target: h, clientX: x0 + 3 * px, clientY: 260 });
glassOk("first drag");
fire("pointerup", { target: h, clientX: x0 + 3 * px, clientY: 260 });
"""
        + between
        + r"""
x0 = press(1, "end");     // the screen has not answered the first one
fire("pointermove", { target: h, clientX: x0 + 1 * px, clientY: 260 });
glassOk("second drag");
fire("pointermove", { target: h, clientX: x0 - 2 * px, clientY: 260 });
glassOk("second drag, back");
fire("pointerup", { target: h, clientX: x0 - 2 * px, clientY: 260 });
flush();
glassOk("rested");
glassBare("rested");
"""
    )


def test_another_parts_answer_in_the_middle_of_a_drag_keeps_the_glass_on_its_block() -> None:
    _run(
        r"""
var a = press(0, "end"), h0 = rows[0].end;
fire("pointermove", { target: h0, clientX: a + 1 * px, clientY: 260 });
fire("pointerup", { target: h0, clientX: a + 1 * px, clientY: 260 });
flush();                                   // part 1 waits for its answer
var x1 = press(1, "end"), h1 = rows[1].end;
fire("pointermove", { target: h1, clientX: x1 + 2 * px, clientY: 260 });
glassOk("before the answer");
deliver(function () { glassOk("answer of the other part"); });
fire("pointermove", { target: h1, clientX: x1 + 3 * px, clientY: 260 });
glassOk("after the answer");
fire("pointerup", { target: h1, clientX: x1 + 3 * px, clientY: 260 });
flush();
settleAll("answered");
flush();
glassOk("rested");
glassBare("rested");
"""
    )


def test_the_chosen_block_drawn_again_as_a_new_node_mid_drag_keeps_the_glass() -> None:
    _run(
        r"""
var x0 = press(1, "end"), h = rows[1].end;
fire("pointermove", { target: h, clientX: x0 + 2 * px, clientY: 260 });
glassOk("before");
// the screen draws the chosen part's item again, as a new node (the glass is the same node)
var old = rows[1].item, lane = old.parentElement;
var fresh = new El(["q-tl__item"], { "data-tl-chosen": "true" });
fresh.style.setProperty("--b-start", "5");
fresh.style.setProperty("--b-len", "5");
var fb = fresh.append(new El(["q-tl__block"], { "data-tl-block": "ai", "data-tl-id": "ai:p2",
  "data-tl-len": "5" }));
fresh.getBoundingClientRect = boxOf(fresh);
fb.getBoundingClientRect = fresh.getBoundingClientRect;
lane.children[lane.children.indexOf(old)] = fresh;
fresh.parentElement = lane;
old.isConnected = false;
rows[1].block.isConnected = false;
rows[1].item = fresh;
rows[1].block = fb;
fire("pointermove", { target: h, clientX: x0 + 3 * px, clientY: 260 });
glassOk("after the new node");
fire("pointermove", { target: h, clientX: x0 + 1 * px, clientY: 260 });
glassOk("after the new node, back");
fire("pointerup", { target: h, clientX: x0 + 1 * px, clientY: 260 });
flush();
glassOk("rested");
glassBare("rested");
"""
    )


def test_regression_a_chosen_block_that_vanishes_mid_drag_gives_the_glass_back() -> None:
    """Regression test: the glass goes back to its place (no transform, no transition) and the
    steps after the one read of the page do not read it again."""
    out = _run(
        r"""
var reads = 0;
var gcs = global.getComputedStyle;
global.getComputedStyle = function (el, p) { reads += 1; return gcs(el, p); };
[rows[0].item, rows[1].item, rows[2].item, canvas, root, lens].forEach(function (el) {
  var b = el.getBoundingClientRect;
  el.getBoundingClientRect = function () { reads += 1; return b.call(this); };
});
var x0 = press(1, "end"), h = rows[1].end;
fire("pointermove", { target: h, clientX: x0 + 2 * px, clientY: 260 });
// the screen draws the chosen item again WITHOUT being chosen (or another part chosen)
var old = rows[1].item, lane = old.parentElement;
var fresh = new El(["q-tl__item"], {});
fresh.style.setProperty("--b-start", "5");
fresh.style.setProperty("--b-len", "5");
var fb = fresh.append(new El(["q-tl__block"], { "data-tl-block": "ai", "data-tl-id": "ai:p2",
  "data-tl-len": "5" }));
fresh.getBoundingClientRect = boxOf(fresh);
fb.getBoundingClientRect = fresh.getBoundingClientRect;
lane.children[lane.children.indexOf(old)] = fresh;
fresh.parentElement = lane;
old.isConnected = false;
rows[1].block.isConnected = false;
rows[1].item = fresh;
rows[1].block = fb;
reads = 0;
fire("pointermove", { target: h, clientX: x0 + 3 * px, clientY: 260 });   // one read of the page
out.first = reads;
reads = 0;
[4, 5, 6, 3].forEach(function (s) {
  fire("pointermove", { target: h, clientX: x0 + s * px, clientY: 260 });
});
out.next = reads;                                                          // then none
out.bare = [lens.style.transform || "", lens.style.transition || ""];
fire("pointerup", { target: h, clientX: x0 + 3 * px, clientY: 260 });
flush();
glassBare("released");
"""
    )
    assert out["first"] > 0  # the cache is read again once
    assert out["next"] == 0
    assert out["bare"] == ["", ""]


def test_a_glass_that_appears_after_the_cache_was_read_is_followed_too() -> None:
    _run(
        r"""
lens.cls.delete("is-on");                  // nothing shown under the chosen block yet
var x0 = press(1, "end"), h = rows[1].end;
fire("pointermove", { target: h, clientX: x0 + 1 * px, clientY: 260 });
window.__qTimeline.fit(root);              // the timeline shows it now, over the block as drawn
glassOk("shown");
fire("pointermove", { target: h, clientX: x0 + 3 * px, clientY: 260 });
glassOk("followed");
fire("pointerup", { target: h, clientX: x0 + 3 * px, clientY: 260 });
flush();
glassOk("rested");
glassBare("rested");
"""
    )


def test_the_ruler_or_the_clock_replaced_in_the_middle_of_a_drag_are_drawn_again() -> None:
    out = _run(
        r"""
var x0 = press(1, "end"), h = rows[1].end;
fire("pointermove", { target: h, clientX: x0 + 2 * px, clientY: 260 });
// React draws the clock and the ruler again as new nodes
function leave(el) {
  el.isConnected = false;
  el.parentElement.children = el.parentElement.children.filter(function (c) { return c !== el; });
}
leave(scrub);
var newScrub = root.append(new El(["q-tl__scrub"], { max: "15" }));
leave(ruler);
var newRuler = canvas.append(new El(["q-tl__ruler"], {}));
for (var s = 0; s <= 15; s++) {
  var tk = newRuler.append(new El(["q-tl__tick"], {}));
  tk.style.setProperty("--b-start", String(s));
}
fire("pointermove", { target: h, clientX: x0 + 4 * px, clientY: 260 });
out.max = newScrub.attrs.max;
out.marks = newRuler.children.filter(function (c) { return !("hidden" in c.attrs); }).length;
out.oldMax = scrub.attrs.max;
glassOk("after the nodes changed");
"""
    )
    # 5 + 4 s on the 15 s track: the clock's max 19 and a mark at each second, on the NEW nodes
    assert out["max"] == "19"
    assert out["marks"] == 20
    assert out["oldMax"] != "19"


def test_the_glass_and_the_watchers_go_back_to_the_timeline_when_the_handle_is_let_go() -> None:
    out = _run(
        r"""
var x0 = press(1, "end"), h = rows[1].end;
fire("pointermove", { target: h, clientX: x0 + 3 * px, clientY: 260 });
out.during = calls.slice();
out.duringLive = !!root.__qTlLive;
fire("pointerup", { target: h, clientX: x0 + 3 * px, clientY: 260 });
out.beforeFrame = calls.slice();       // nothing is fitted until the frame after the release
flush();
out.calls = calls.slice();
out.after = !!root.__qTlLive;          // the screen has NOT answered: the watchers are awake
glassBare("released");
glassOk("released");
"""
    )
    assert out["during"] == ["live"]
    assert out["duringLive"] is True
    assert out["beforeFrame"] == ["live"]
    # one fit, with the glass already bare, THEN the watchers awake
    assert out["calls"] == ["live", "fit:||rest", "unlive"]
    assert out["after"] is False


def test_the_joins_points_are_marked_once_when_the_handle_is_let_go_not_at_each_step() -> None:
    out = _run(
        r"""
El.prototype.toggleAttribute = function (n, on) {
  if (on) this.attrs[n] = ""; else delete this.attrs[n];
};
var x0 = press(1, "end"), h = rows[1].end;
// a join point that always sits under the handle: «near» wherever it is measured
var join = canvas.append(new El([], { "data-join-id": "j" }));
join.getBoundingClientRect = h.getBoundingClientRect;
rows[1].item.attrs["data-tl-chosen"] = "true";
[1, 2, 3].forEach(function (s) {
  fire("pointermove", { target: h, clientX: x0 + s * px, clientY: 260 });
});
out.during = "data-join-near" in join.attrs;
fire("pointerup", { target: h, clientX: x0 + 3 * px, clientY: 260 });
out.beforeFrame = "data-join-near" in join.attrs;
flush();
out.after = "data-join-near" in join.attrs;
"""
    )
    assert (out["during"], out["beforeFrame"], out["after"]) == (False, False, True)


def test_a_drag_given_up_leaves_the_glass_and_the_watchers_as_they_were() -> None:
    out = _run(
        r"""
var x0 = press(1, "end"), h = rows[1].end;
fire("pointermove", { target: h, clientX: x0 + 3 * px, clientY: 260 });
fire("pointercancel", { target: h, clientX: x0 + 3 * px, clientY: 260 });
flush();
out.calls = calls.slice();
out.after = !!root.__qTlLive;
glassBare("given up");
glassOk("given up");
"""
    )
    assert out["calls"] == ["live", "fit:||rest", "unlive"]
    assert out["after"] is False


def test_a_drag_given_up_while_another_part_waits_is_fitted_and_awake_too() -> None:
    out = _run(
        r"""
var a = press(0, "end"), h0 = rows[0].end;
fire("pointermove", { target: h0, clientX: a + 1 * px, clientY: 260 });
fire("pointerup", { target: h0, clientX: a + 1 * px, clientY: 260 });
flush();                                   // part 1 waits (its layer stays)
calls.length = 0;
var x1 = press(1, "end"), h1 = rows[1].end;
fire("pointermove", { target: h1, clientX: x1 + 2 * px, clientY: 260 });
fire("pointercancel", { target: h1, clientX: x1 + 2 * px, clientY: 260 });
flush();
out.calls = calls.slice();
out.after = !!root.__qTlLive;
glassBare("given up");
glassOk("given up");
"""
    )
    assert out["calls"] == ["live", "fit:||rest", "unlive"]
    assert out["after"] is False


def test_with_no_answer_ever_the_watchers_were_awake_long_before_the_wait_ends() -> None:
    out = _run(
        r"""
var x0 = press(1, "end"), h = rows[1].end;
fire("pointermove", { target: h, clientX: x0 + 2 * px, clientY: 260 });
fire("pointerup", { target: h, clientX: x0 + 2 * px, clientY: 260 });
flush();
out.awake = !root.__qTlLive;
advance(10000);                            // the screen never says
flush();
out.end = calls.slice();
glassBare("the wait ended");
glassOk("the wait ended");
"""
    )
    assert out["awake"] is True
    assert out["end"][0] == "live" and out["end"][-2:] == ["fit:||rest", "unlive"]  # type: ignore[index]


def test_the_clock_and_the_ruler_by_numbers_read_nothing_and_the_watchers_obey_live() -> None:
    out = _run(
        r"""
var gets = 0, gcs = global.getComputedStyle;
global.getComputedStyle = function (el, p) { gets += 1; return gcs(el, p); };
var tl = window.__qTimeline, lensWatch = tlWatchers[0], maxWatch = tlWatchers[1];
scrub.value = "3"; scrub.attrs.max = "12";
tl.fitLive(root, { px: 66 });
out.reads = gets;                          // from numbers: nothing read of the page
out.step = root.attrs["data-tl-tick-step"];
// watchers: awake -> they work; live -> they are quiet
var tick = ruler.children[0] || ruler.append(new El(["q-tl__tick"], {}));
var before = rafs.length;
lensWatch.fn([{ target: tick }]);
out.rulerAwake = rafs.length - before;     // a change in an awake timeline's ruler is looked at
flush();
tl.live(root, true);
before = rafs.length;
lensWatch.fn([{ target: tick }]);
lensWatch.fn([{ target: rows[0].item }]);
out.quietRafs = rafs.length - before;
tl.live(root, false);
before = rafs.length;
lensWatch.fn([{ target: rows[0].item }]);
out.awakeRafs = rafs.length - before;
"""
    )
    assert out["reads"] == 0
    assert out["step"]
    assert out["rulerAwake"] == 1  # a change in the ruler of an awake timeline is looked at
    assert out["quietRafs"] == 0
    assert out["awakeRafs"] == 1


def test_a_phone_puts_the_tracks_back_under_the_playhead_when_the_layer_ends() -> None:
    out = _run(
        r"""
root.children[0].css["--tl-mode"] = "phone";   // (the scene's first child is its frame)
root.css["--tl-px"] = "44";
scroller.scrollLeft = 900;                 // past the (shorter) track's end
scrub.value = "7";
window.__qTimeline.fit(root);
out.left = scroller.scrollLeft;
"""
    )
    assert out["left"] == 308  # 7 s at 44 px a second


# -- the keys, with the timeline leaving the page while they wait ---------------------------

_KEYS = r"""
var root2 = new El(["q-tl"], { "data-q-timeline": "" });
var trigger2 = root2.append(new El([], { "data-tl-drag-trigger": "" }));
var heard2 = [];
trigger2.click = function () { heard2.push(window.__qTimelineDrop); };
document.querySelector = function (sel) { return sel === "[data-q-timeline]" ? root2 : null; };
function gone() { root.isConnected = false; }
"""


def test_keys_waiting_when_the_timeline_leaves_are_told_to_the_one_on_the_page() -> None:
    out = _run(
        _KEYS
        + r"""
fire("keydown", { target: rows[1].end, key: "ArrowRight" });
fire("keydown", { target: rows[1].end, key: "ArrowRight" });
gone();
advance(300);
out.heard2 = heard2;
out.asked = asked.length;
"""
    )
    assert out["heard2"] == [{"id": "ai:p2", "what": "step", "value": 7}]
    assert out["asked"] == 0


def test_the_unmount_sends_the_waiting_keys_at_once_without_waiting_for_the_pause() -> None:
    out = _run(
        _KEYS
        + r"""
fire("keydown", { target: rows[1].end, key: "ArrowRight" });
gone();
watchers.forEach(function (w) { if (w.fn) w.fn([]); });   // the watcher of the keys' handle
out.heard2 = heard2;
advance(300);
out.later = heard2.length;                 // the timer has nothing left to send
"""
    )
    assert [h["what"] for h in out["heard2"]] == ["step", "settle-end"]  # type: ignore[index]
    assert out["later"] == 2


def test_with_no_timeline_left_the_waiting_keys_are_dropped_without_a_trace() -> None:
    out = _run(
        r"""
fire("keydown", { target: rows[1].end, key: "ArrowRight" });
root.isConnected = false;
document.querySelector = function () { return null; };
advance(300);
out.asked = asked.length;
"""
    )
    assert out["asked"] == 0
