"""m-25205615 (D9), Deivid's 3140 on PR #944: stretching the end handle of an AI part (not
created yet) two or three times in a row, or a long way, left blocks over each other, a block
before 0:00 and a track longer than its total. The optimistic drop wrote the very custom
properties React owns (`--b-start`, `--b-len`, `--tl-total`, `max`); React rewrites a property
only when ITS value changed, so whatever the screen's answer did not change stayed as the
script left it (a server bound at the cap, a part that was shrunk, a node reused for another
part).

These tests play the whole thing: three AI parts under a cap of 15 s, a screen that re-draws
like React (it writes only what differs from what IT drew last) and a server that bounds and
shrinks. `assets/timeline-drag.js` is run by `node` over the fake DOM of the other timeline
tests (skipped where `node` is not installed). After every release / key / answer it checks:
(a) no block over another, (b) none before 0, (c) the ruler's total, the clock's `max` and the
marks agree with the sum of the parts, and — once the screen answered — (d) nothing of the
optimistic layer is left and the page holds exactly what the screen drew.

What is SEEN is read the way the stylesheet resolves it: an element marked `data-tl-opt-start`
/ `data-tl-opt-len` (the timeline: `data-tl-opt-total`) shows its `--o-start` / `--o-len`
(`--o-total`) instead of the screen's own `--b-start` / `--b-len` (`--tl-total`)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from .test_timeline_drag_text_pointer_js import _HARNESS
from .test_timeline_secs_release_js import _CLOCK

_ASSETS = Path(__file__).resolve().parent.parent / "assets"
_NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(_NODE is None, reason="node is not installed")

_SCENE = r"""
document.documentElement = { clientWidth: 1000 };
global.innerWidth = 1000;
El.prototype.removeChild = function (c) {
  this.children = this.children.filter(function (x) { return x !== c; });
  c.parentElement = null;
};
var CAP = 15;
var model = [{ id: "ai:p1", len: 5 }, { id: "ai:p2", len: 5 }, { id: "ai:p3", len: 5 }];
root.css["--tl-total"] = "15";
var ailane = canvas.append(new El(["q-tl__lane", "q-tl__lane--ai"], {},
  { rect: { left: 0, top: 240, width: 1000, height: 40 } }));
var refs = root.append(new El(["q-tl__refs"], {}));
var ruler = canvas.append(new El(["q-tl__ruler"], {}));
var scrub = root.append(new El(["q-tl__scrub"], {}));
var rows = [], reactTicks = [], vd = new Map(), allNodes = [root, scrub];
model.forEach(function (m, i) {
  var item = ailane.append(new El(["q-tl__item"], {}, { rect: { left: i * 333, top: 240,
    width: 333, height: 40 } }));
  var block = item.append(new El(["q-tl__block"], { "data-tl-block": "ai", "data-tl-id": m.id },
    { rect: { left: i * 333, top: 240, width: 333, height: 40 } }));
  function handle(edge) {
    return item.append(new El(["q-tl__handle"], { "data-tl-handle": edge, "data-tl-id": m.id,
      "aria-valuemin": "1", "aria-valuemax": "10",
      "data-tl-secs": '{"before":15,"after":15,"fps":30,"free":9}' },
      { rect: { left: i * 333 + 323, top: 240, width: 10, height: 40 } }));
  }
  var end = handle("end"), start = handle("start");
  var word = item.append(new El(["q-tl__secs"], {}));
  word.firstChild = { nodeType: 3, nodeValue: "" };
  var fold = refs.append(new El(["q-tl__ref-fold-row"], { "data-tl-follow": m.id }));
  rows.push({ item: item, block: block, end: end, start: start, word: word, fold: fold });
  allNodes.push(item, block, end, start, fold);
});
var foldRows = rows.map(function (r) { return r.fold; });
root.querySelectorAll = function (sel) {
  if (sel === ".q-tl__refs [data-tl-follow]") return foldRows;
  return El.prototype.querySelectorAll.call(this, sel);
};
// the screen: writes a property only when ITS last drawn value differs (React's vDOM diff)
function note(el) { if (!vd.has(el)) vd.set(el, {}); return vd.get(el); }
function rStyle(el, name, v) {
  var r = note(el), k = "s:" + name;
  if (r[k] !== String(v)) { el.style.setProperty(name, String(v)); r[k] = String(v); }
}
function rAttr(el, name, v) {
  var r = note(el), k = "a:" + name;
  if (r[k] !== String(v)) { el.setAttribute(name, String(v)); r[k] = String(v); }
}
function rText(node, v) {
  var r = note(node);
  if (r.t !== v) { node.nodeValue = v; r.t = v; }
}
function render() {
  var at = 0, total = 0;
  model.forEach(function (m, i) {
    var r = rows[i];
    rStyle(r.item, "--b-start", at); rStyle(r.item, "--b-len", m.len);
    rStyle(r.fold, "--b-start", at); rStyle(r.fold, "--b-len", m.len);
    rAttr(r.block, "data-tl-start", at); rAttr(r.block, "data-tl-len", m.len);
    rAttr(r.end, "aria-valuenow", m.len); rAttr(r.start, "aria-valuenow", m.len);
    rText(r.word.firstChild, " \u00b7 " + m.len + " s");
    at += m.len; total += m.len;
  });
  rStyle(root, "--tl-total", total);
  rAttr(scrub, "max", total);
  while (reactTicks.length < Math.floor(total) + 1) {
    var tick = ruler.append(new El(["q-tl__tick"], {}));
    reactTicks.push(tick);
  }
  while (reactTicks.length > Math.floor(total) + 1) ruler.removeChild(reactTicks.pop());
  reactTicks.forEach(function (tick, s) { rStyle(tick, "--b-start", s); });
}
render();
var watchers = [];
global.MutationObserver = class {
  constructor(fn) { this.fn = fn; watchers.push(this); }
  observe() {}
  disconnect() { this.fn = null; }
};
function answer(records) { watchers.forEach(function (w) { if (w.fn) w.fn(records || []); }); }
// the server bounds a part to 1..10 s and to the cap, shrinking what comes after it
var asked = [];
trigger.click = function () { asked.push(window.__qTimelineDrop); };
function serve(ask) {
  var i = model.findIndex(function (m) { return m.id === ask.id; });
  if (i < 0 || (ask.what !== "end" && ask.what !== "step")) return [];
  var before = model.map(function (m) { return m.len; });
  model[i].len = Math.min(Math.max(Math.round(ask.value), 1), 10);
  var over = model.reduce(function (n, m) { return n + m.len; }, 0) - CAP;
  for (var j = model.length - 1; j > i && over > 0; j--) {
    var cut = Math.min(over, model[j].len - 1);
    model[j].len -= cut; over -= cut;
  }
  if (over > 0) model[i].len -= over;
  render();
  // what the observer is told: the blocks of the parts whose seconds the screen changed
  return model.map(function (m, k) { return { target: rows[k].block, same: before[k] === m.len }; })
    .filter(function (r) { return !r.same; });
}
// one answer per ask, in order, each one drawn and heard
function deliver(each) {
  while (asked.length) {
    var heard = serve(asked.shift());
    if (heard.length) answer(heard);
    if (each) each();
  }
}
// what is SEEN: the stylesheet gives the optimistic layer the last word
function shown(el, name, attr, opt) {
  var src = attr in el.attrs ? opt : name;
  return parseFloat(el.style.getPropertyValue(src));
}
var viol = [];
function check(tag, settled) {
  function bad(msg) { viol.push(tag + ": " + msg); }
  var geo = rows.map(function (r) {
    return { s: shown(r.item, "--b-start", "data-tl-opt-start", "--o-start"),
             l: shown(r.item, "--b-len", "data-tl-opt-len", "--o-len") };
  });
  geo.forEach(function (g, i) {
    if (!(g.s >= -1e-6)) bad("part " + (i + 1) + " starts before 0 (" + g.s + ")");
    if (!(g.l >= 1 - 1e-6)) bad("part " + (i + 1) + " is shorter than 1 s (" + g.l + ")");
    if (i && g.s < geo[i - 1].s + geo[i - 1].l - 1e-6) {
      bad("part " + (i + 1) + " (" + g.s + ") overlaps part " + i + " ending at "
        + (geo[i - 1].s + geo[i - 1].l));
    }
    var f = rows[i].fold;
    var fs = shown(f, "--b-start", "data-tl-opt-start", "--o-start");
    var fl = shown(f, "--b-len", "data-tl-opt-len", "--o-len");
    if (Math.abs(fs - g.s) > 1e-6 || Math.abs(fl - g.l) > 1e-6) {
      bad("the row under part " + (i + 1) + " is at " + fs + "+" + fl + ", the part at "
        + g.s + "+" + g.l);
    }
  });
  var sum = geo.reduce(function (n, g) { return n + g.l; }, 0);
  var total = shown(root, "--tl-total", "data-tl-opt-total", "--o-total");
  if (Math.abs(total - sum) > 1e-6) bad("total " + total + " but the parts add up to " + sum);
  var max = parseFloat(scrub.attrs.max);
  if (Math.abs(max - sum) > 1e-6) bad("the clock's max is " + max + " for " + sum + " s");
  var marks = ruler.children.filter(function (c) { return !("hidden" in c.attrs); }).length;
  if (marks !== Math.floor(sum) + 1) bad(marks + " marks on the ruler for " + sum + " s");
  if (!settled) return;
  allNodes.forEach(function (el) {
    Object.keys(el.attrs).forEach(function (a) {
      if (a.indexOf("data-tl-opt") === 0) bad("left over: " + a);
    });
    Object.keys(el.style).forEach(function (n) {
      if (n.indexOf("--o-") === 0) bad("left over: " + n);
    });
    var r = vd.get(el) || {};
    Object.keys(r).forEach(function (k) {
      var n = k.slice(2);
      var now = k[0] === "s" ? el.style.getPropertyValue(n) : el.getAttribute(n);
      if (k[0] !== "t" && now !== r[k]) bad(n + " is " + now + ", the screen drew " + r[k]);
    });
  });
  rows.forEach(function (r) {
    if (r.word.firstChild.nodeValue !== vd.get(r.word.firstChild).t) bad("a label was left");
  });
  if (ruler.children.length !== reactTicks.length) bad("marks of the script are still there");
  reactTicks.forEach(function (t) { if ("hidden" in t.attrs) bad("a mark is still hidden"); });
}
function settleAll(tag) {
  deliver(function () { check(tag + " (answer)", false); });
  advance(10000);
  check(tag + " (settled)", true);
}
"""

_PAGE_UP = r"""
function drag(i, seconds) {
  var h = rows[i].end, x = 333 * i + 328, px = 1000 / 15;
  fire("pointerdown", { target: h, clientX: x, clientY: 260 });
  fire("pointermove", { target: h, clientX: x + 20, clientY: 260 });
  fire("pointermove", { target: h, clientX: x + seconds * px, clientY: 260 });
  fire("pointerup", { target: h, clientX: x + seconds * px, clientY: 260 });
}
// a key and the pause after it (Enter sends what waits: the screen is told at once)
function key(i, k) {
  fire("keydown", { target: rows[i].end, key: k });
  fire("keydown", { target: rows[i].end, key: "Enter" });
}
"""


def _scene(steps: str) -> dict[str, object]:
    script = (
        _HARNESS
        + _CLOCK
        + _SCENE
        + _PAGE_UP
        + f"require({json.dumps(str(_ASSETS / 'timeline-drag-core.js'))});\n"
        + f"require({json.dumps(str(_ASSETS / 'timeline-drag.js'))});\n"
        + steps
        + "\nconsole.log(JSON.stringify({ viol: viol, model: model }));\nprocess.exit(0);\n"
    )
    run = subprocess.run([_NODE, "-e", script], capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, run.stderr[-1500:]
    return json.loads(run.stdout)


def _clean(got: dict[str, object]) -> None:
    assert got["viol"] == [], "\n".join(got["viol"])  # type: ignore[arg-type]


def test_a_stretch_the_cap_bounds_leaves_the_track_as_the_screen_drew_it() -> None:
    # 5+5+5 is the cap: part 1 to 8 s makes the screen shrink part 3 to 2 s — the total stays
    # 15, so the screen writes no new total: nothing of the guess may stay in its place
    got = _scene(
        r"""
drag(0, 3);
check("released", false);
settleAll("one stretch");
"""
    )
    _clean(got)
    assert [m["len"] for m in got["model"]] == [8, 5, 2]  # type: ignore[index]


def test_three_stretches_in_a_row_on_different_parts_stay_in_order() -> None:
    got = _scene(
        r"""
drag(0, 2);          check("1 released", false);
key(1, "ArrowRight"); check("2 keyed", false);
key(2, "ArrowLeft");  check("3 keyed", false);
settleAll("three stretches");
"""
    )
    _clean(got)


def test_stretches_one_after_the_other_answered_each_time() -> None:
    got = _scene(
        r"""
drag(0, 3);  settleAll("first");
drag(1, 2);  check("second released", false); settleAll("second");
key(2, "ArrowRight"); check("third keyed", false); settleAll("third");
"""
    )
    _clean(got)


def test_a_long_stretch_to_the_bound_and_back() -> None:
    got = _scene(
        r"""
key(1, "End");  check("end keyed", false); settleAll("to the bound");
key(0, "Home"); check("home keyed", false); settleAll("back to 1 s");
drag(2, 4);     check("long drag", false);  settleAll("long drag");
"""
    )
    _clean(got)
