"""Deivid's 3140 (6 AI parts, ~45 ruler marks, ~1190 nodes): dragging a seconds handle lost
110-250 ms to single frames — reads of the computed style and of boxes right after the writes,
the whole timeline fitted at each step, a loop of frames that ran for the whole drag. These
tests count what a step of the drag DOES on the fake page (reads of `getComputedStyle`, of
`getBoundingClientRect` and of `offsetWidth`; writes of attributes, properties and nodes):

- a step reads nothing at all after its first (the first one reads the page once, before its
  first write), and never reads after a write;
- the number of reads of a step does not grow with the marks or the blocks on the page;
- the glass and the joins' points are fitted once (at the end), the glass follows by numbers;
- the clock's `max` is written only when it changes;
- the frame loop of the auto-scroll runs only while the pointer is in its zone.

Offline: Node and the fake DOM of the other timeline tests."""

from __future__ import annotations

import pytest

from .test_timeline_secs_fit_js import _EMOTION, _FRAMES, _NODE, _PHONE, _scene_with

pytestmark = pytest.mark.skipif(_NODE is None, reason="node is not installed")

# Spies over the fake page: every read and write goes to `log` as "R" or "W".
_SPIES = r"""
var log = [];
function rd() { log.push("R"); }
function wr() { log.push("W"); }
var gcs = global.getComputedStyle;
global.getComputedStyle = function (el, pseudo) { rd(); return gcs(el, pseudo); };
Object.defineProperty(El.prototype, "offsetWidth", { get: function () { rd(); return 0; } });
["setAttribute", "removeAttribute", "appendChild", "removeChild"].forEach(function (name) {
  var f = El.prototype[name];
  El.prototype[name] = function () { wr(); return f.apply(this, arguments); };
});
var maxWrites = 0;
function spyEl(el) {
  if (el.__spied) return;
  el.__spied = true;
  var b = el.getBoundingClientRect;
  el.getBoundingClientRect = function () { rd(); return b.call(this); };
  var sp = el.style.setProperty, rp = el.style.removeProperty;
  el.style.setProperty = function (n, v) { wr(); return sp.call(this, n, v); };
  el.style.removeProperty = function (n) { wr(); return rp.call(this, n); };
}
allNodes.concat([canvas, ailane, scroller, ruler, refs]).forEach(spyEl);
var ce = document.createElement;
document.createElement = function () { var e = ce.apply(this, arguments); spyEl(e); return e; };
var setMax = scrub.setAttribute;
scrub.setAttribute = function (n, v) {
  if (n === "max") maxWrites += 1;
  return setMax.call(this, n, v);
};
var out = { steps: {}, fits: [] };
// the steps' bookkeeping: reads, writes, and whether any read came after a write
function seg(tag, f) {
  log.length = 0;
  f();
  var s = log.join("");
  out.steps[tag] = { r: (s.match(/R/g) || []).length, w: (s.match(/W/g) || []).length,
    readAfterWrite: /W.*R/.test(s) };
}
var fitsSeen = 0;
window.__qTimeline = { fit: function () { fitsSeen += 1; },
  fitLive: function () {}, live: function () {} };
var px = W / 15;
"""

_FILLER = r"""
// `extra` more blocks (with their rows) and ruler marks on the page, none of them touched
for (var i = 0; i < EXTRA; i++) {
  var fi = ailane.append(new El(["q-tl__item"], {}));
  fi.css["--b-start"] = String(16 + i);
  fi.css["--b-len"] = "1";
  fi.getBoundingClientRect = function () { return boxAt(0, 1); };
  allNodes.push(fi);
  var ft = ruler.append(new El(["q-tl__tick"], {}));
  ft.css["--b-start"] = String(20 + i);
  ft.getBoundingClientRect = function () { return boxAt(0, 1); };
  allNodes.push(ft);
}
"""


def _run(steps: str, extra: int = 0, before: str = "") -> dict[str, object]:
    setup = _FRAMES + _FILLER.replace("EXTRA", str(extra)) + before + _SPIES
    got = _scene_with(setup, steps)
    assert got["viol"] == [], "\n".join(got["viol"])  # type: ignore[arg-type]
    return got["out"]  # type: ignore[return-value]


_DRAG = r"""
var x0 = 0, h = rows[1].end;
seg("down", function () { x0 = press(1, "end"); });
[1, 2, 3].forEach(function (s) {
  seg("move " + s, function () {
    fire("pointermove", { target: h, clientX: x0 + s * px, clientY: 260 });
  });
});
seg("frame", function () { flush(); });   // the bubble, placed once the writes are in
out.fitsDuringDrag = fitsSeen;
seg("up", function () { fire("pointerup", { target: h, clientX: x0 + 3 * px, clientY: 260 }); });
seg("release frame", function () { flush(); });
out.fitsAfterRelease = fitsSeen;
out.maxWrites = maxWrites;
"""


@pytest.mark.parametrize(
    ("extra", "emotion"),
    [(0, False), (200, False), (200, True)],
    ids=["small", "many-blocks-and-marks", "many-and-styles-from-a-class"],
)
def test_a_step_of_the_drag_reads_nothing_and_never_reads_after_a_write(
    extra: int, emotion: bool
) -> None:
    # `emotion`: Reflex hands the custom properties to a CLASS, so every number of the screen
    # is a read of the computed style (the page of Deivid's 3140), not an inline value
    out = _run(_DRAG, extra, before=_EMOTION if emotion else "")
    steps = out["steps"]
    for tag in ("move 1", "move 2", "move 3", "up"):
        # the whole page was read at the grab: a step only writes
        assert steps[tag]["r"] == 0, (tag, steps[tag])  # type: ignore[index]
        assert steps[tag]["w"] > 0, tag  # type: ignore[index]
    for tag, rec in steps.items():  # type: ignore[union-attr]
        # the grab reads first and writes after; the frame reads first and writes its one number
        assert not rec["readAfterWrite"], (tag, rec)
    assert steps["down"]["r"] > 0  # type: ignore[index]
    # the bubble: reads in the frame (the handle's box, the bubble's width) and ONE write
    assert steps["frame"]["w"] == 1, steps["frame"]  # type: ignore[index]


def test_the_reads_of_the_grab_do_not_depend_on_what_a_step_does() -> None:
    # the page read once at the grab grows with the page (it is the one time), the steps stay at 0
    small = _run(_DRAG, 0)["steps"]
    big = _run(_DRAG, 200)["steps"]
    assert big["move 1"]["r"] == small["move 1"]["r"] == 0  # type: ignore[index]
    assert big["move 3"]["r"] == small["move 3"]["r"] == 0  # type: ignore[index]


def test_the_glass_and_the_joins_are_fitted_once_when_the_handle_is_let_go() -> None:
    out = _run(_DRAG)
    assert out["fitsDuringDrag"] == 0
    assert out["fitsAfterRelease"] == 1


def test_the_clocks_max_is_written_only_when_the_total_changes() -> None:
    out = _run(
        _DRAG
        + r"""
var before = maxWrites;
// the screen draws something unrelated: the layer paints again with the same numbers
answer([{ target: rows[0].block }]);
out.maxRepainted = maxWrites - before;
"""
    )
    # one write for each new total: the 3 moves go 5 -> 6 -> 7 -> 8 s (totals 16, 17, 18)
    assert out["maxWrites"] == 3
    assert out["maxRepainted"] == 0


_LENS = r"""
var lens = canvas.append(new El(["q-glass-blob", "is-on"], {}));
var PAD = 3;
rows[1].item.attrs["data-tl-chosen"] = "true";
var box0 = placed(rows[1].item);
lens.style.left = (box0.left - PAD) + "px";
lens.style.top = "0px";
lens.style.width = (box0.width + 2 * PAD) + "px";
lens.style.height = "46px";
"""


def test_the_glass_follows_the_block_by_numbers_and_keeps_left_top_and_height() -> None:
    out = _run(
        r"""
var x0 = press(1, "end"), h = rows[1].end;
var bad = [];
[1, 3, -2].forEach(function (s) {
  fire("pointermove", { target: h, clientX: x0 + s * px, clientY: 260 });
  var b = placed(rows[1].item);   // where the layer put the block (the fake layout engine)
  var left = parseFloat(lens.style.left) + parseFloat(/-?[\d.]+/.exec(lens.style.transform)[0]);
  if (Math.abs(left - (b.left - PAD)) > 0.05 || Math.abs(parseFloat(lens.style.width) -
      (b.width + 2 * PAD)) > 0.05) {
    bad.push(s + ": the glass is at " + left + "+" + lens.style.width + ", the block at "
      + b.left + "+" + b.width);
  }
});
out.bad = bad;
out.kept = [lens.style.top, lens.style.height];
""",
        before=_LENS,
    )
    assert out["bad"] == []
    assert out["kept"] == ["0px", "46px"]


def test_the_frame_loop_of_the_auto_scroll_runs_only_in_the_edge_zone() -> None:
    out = _run(
        r"""
var h = rows[2].end;
fire("pointerdown", { target: h, clientX: 200, clientY: 260 });        // the middle of the 375 px
flush(); flush();
out.afterGrab = rafs.length;                                             // no loop at the grab
fire("pointermove", { target: h, clientX: 215, clientY: 260 });
flush(); flush();
out.inside = rafs.length;                                                // nor in the middle
fire("pointermove", { target: h, clientX: 370, clientY: 260 });        // at the right edge
out.atEdge = rafs.length;                                                // the loop starts
flush();
out.keepsGoing = rafs.length;                                            // and goes on by itself
fire("pointermove", { target: h, clientX: 100, clientY: 260 });        // back to the middle
flush(); flush(); flush();
out.afterLeaving = rafs.length;                                          // it ended
""",
        before=_PHONE,
    )
    assert (out["afterGrab"], out["inside"]) == (0, 0), out
    assert out["atEdge"] >= 1 and out["keepsGoing"] >= 1, out
    assert out["afterLeaving"] == 0, out
