"""m-25205615 (D9), Deivid's 3140: releasing (or keying) a seconds bar of an AI part not
created yet shows its END RESULT in the same frame — nothing is charged or saved before
«Crear», so no «cargando»: no dimmed block, no held box, no busy mark — and the screen's
answer lands quietly after (a refusal puts the track back). Also the ruler's numbers
(`core.tickStep`, `core.tickStepsOf`, the same list as `timeline_vm.tick_steps`).
`assets/timeline-drag.js` run by `node` over the fake DOM of the other secs tests. Skipped
where `node` is not installed."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from .test_timeline_drag_text_pointer_js import _HARNESS
from .test_timeline_secs_js import _PART
from .ui import timeline_vm

_ASSETS = Path(__file__).resolve().parent.parent / "assets"
_NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(_NODE is None, reason="node is not installed")

# The fake DOM gets what the optimistic drop reads and writes: custom properties, text,
# a ruler with a mark a second, the block after the part and the clock's slider.
_SCENE = r"""
document.documentElement = { clientWidth: 1000 };
global.innerWidth = 1000;
El.prototype.removeChild = function (c) {
  this.children = this.children.filter(function (x) { return x !== c; });
  c.parentElement = null;
};
function styled(el, vars) {
  Object.keys(vars || {}).forEach(function (n) { el.style.setProperty(n, vars[n]); });
  el.vars = el.style;
  return el;
}
styled(root, { "--tl-total": "10" });
styled(aiItem, { "--b-start": "5", "--b-len": "5" });
var word = aiItem.append(new El(["q-tl__secs"], {}));
word.firstChild = { nodeType: 3, nodeValue: " \u00b7 5 s" };
var nextItem = styled(lane.append(new El(["q-tl__item"], {},
  { rect: { left: 1000, top: 180, width: 200, height: 40 } })),
  { "--b-start": "10", "--b-len": "2" });
var nextBlock = nextItem.append(new El(["q-tl__block"], {
  "data-tl-block": "ai", "data-tl-id": "ai:p2", "data-tl-start": "10", "data-tl-len": "2",
}, { rect: { left: 1000, top: 180, width: 200, height: 40 } }));
var ruler = canvas.append(new El(["q-tl__ruler"], {}));
for (var s = 0; s <= 10; s++) {
  styled(ruler.append(new El(["q-tl__tick"], {})), { "--b-start": String(s) });
}
var scrub = root.append(new El(["q-tl__scrub"], { max: "10" }));
var watchers = [];
global.MutationObserver = class {
  constructor(fn) { this.fn = fn; watchers.push(this); }
  observe() {}
  disconnect() { this.fn = null; }
};
function answer() {
  watchers.forEach(function (w) { if (w.fn) w.fn([{ target: aiBlock }]); });
}
// the screen draws the part at `len` s as React does: its own properties, not the layer
function drew(len) {
  aiBlock.setAttribute("data-tl-len", String(len));
  endHandle.setAttribute("aria-valuenow", String(len));
  aiItem.vars["--b-len"] = String(len);
  nextItem.vars["--b-start"] = String(5 + len);
  root.vars["--tl-total"] = String(5 + len);
  scrub.setAttribute("max", String(5 + len));
  answer();
}
// what is SEEN: the stylesheet gives the optimistic layer (`data-tl-opt-*`, `--o-*`) the last
// word over the screen's own `--b-start` / `--b-len` / `--tl-total` (m-25205615, PR #944)
function shown(el, name, attr, opt) {
  return el.style.getPropertyValue(attr in el.attrs ? opt : name);
}
function look() {
  return {
    cls: Array.from(aiItem.cls), rootAttrs: Object.keys(root.attrs),
    box: aiItem.children.filter(function (c) { return c.cls.has("q-tl__trim"); }).length,
    len: shown(aiItem, "--b-len", "data-tl-opt-len", "--o-len"),
    next: shown(nextItem, "--b-start", "data-tl-opt-start", "--o-start"),
    total: shown(root, "--tl-total", "data-tl-opt-total", "--o-total"),
    max: scrub.attrs.max, text: word.firstChild.nodeValue, marks: ruler.children.length,
    transform: nextItem.style.transform || "", nextCls: Array.from(nextItem.cls),
  };
}
"""


def _scene(steps: str) -> dict[str, object]:
    script = (
        _HARNESS
        + _PART
        + _SCENE
        + "var heard = [];\ntrigger.click = function () { heard.push(window.__qTimelineDrop); };\n"
        + f"require({json.dumps(str(_ASSETS / 'timeline-drag-core.js'))});\n"
        + f"require({json.dumps(str(_ASSETS / 'timeline-drag.js'))});\n"
        + "var out = {};\n"
        + steps
        + "\nout.heard = heard;\nconsole.log(JSON.stringify(out));\nprocess.exit(0);\n"
    )
    run = subprocess.run([_NODE, "-e", script], capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, run.stderr[-1500:]
    return json.loads(run.stdout)


_DROP = r"""
fire("pointerdown", { target: endHandle, clientX: 995, clientY: 200 });
fire("pointermove", { target: endHandle, clientX: 1100, clientY: 200 });
fire("pointermove", { target: endHandle, clientX: 1195, clientY: 200 });
out.moving = look();
fire("pointerup", { target: endHandle, clientX: 1195, clientY: 200 });
out.dropped = look();
"""


def test_releasing_a_seconds_bar_leaves_no_loading_state_in_the_same_frame() -> None:
    got = _scene(_DROP)
    moving, dropped = got["moving"], got["dropped"]
    # while it moves the part is held (the usual chrome)…
    assert "q-tl__item--trimming" in moving["cls"]  # type: ignore[index]
    assert "data-tl-trimming" in moving["rootAttrs"]  # type: ignore[index]
    # …and released, before the screen answered anything, none of it is left
    assert "q-tl__item--trimming" not in dropped["cls"]  # type: ignore[index]
    assert dropped["box"] == 0  # type: ignore[index]
    for busy in ("data-tl-trimming", "data-tl-secs-trim", "data-busy", "aria-busy"):
        assert busy not in dropped["rootAttrs"]  # type: ignore[index]
    assert not [c for c in dropped["cls"] if "busy" in c or "pending" in c]  # type: ignore[index]
    assert dropped["transform"] == ""  # type: ignore[index]
    assert "q-tl__item--shifting" not in dropped["nextCls"]  # type: ignore[index]
    assert got["heard"] == [{"id": "ai:p1", "what": "end", "value": 7}]


def test_the_drop_shows_the_new_width_label_followers_and_ruler_at_once() -> None:
    dropped = _scene(_DROP)["dropped"]
    assert dropped["len"] == "7"  # type: ignore[index]  # the block, as the screen writes it
    assert dropped["text"] == " \u00b7 7 s"  # type: ignore[index]  # its «N s»
    assert dropped["next"] == "12"  # type: ignore[index]  # what comes after slid 2 s
    assert dropped["total"] == "12"  # type: ignore[index]  # the track
    assert dropped["max"] == "12"  # type: ignore[index]  # the clock
    assert dropped["marks"] == 13  # type: ignore[index]  # the ruler grew 0:11 and 0:12


def test_the_screens_answer_lands_without_undoing_or_doubling_anything() -> None:
    got = _scene(
        _DROP
        + r"""
drew(7);   // the screen drew the 7 s part
out.answered = look();
"""
    )
    answered = got["answered"]
    # my temporary marks leave (the screen draws its own); the values stay as they were
    assert answered["marks"] == 11  # type: ignore[index]
    assert (answered["len"], answered["next"], answered["total"]) == ("7", "12", "12")  # type: ignore[index]


def test_a_value_the_screen_bounded_shows_without_going_back_first() -> None:
    got = _scene(
        _DROP
        + r"""
drew(6);   // the screen kept it to 6 s and wrote its own
out.answered = look();
"""
    )
    answered = got["answered"]
    assert (answered["len"], answered["next"], answered["total"]) == ("6", "11", "11")  # type: ignore[index]


def test_a_refusal_puts_the_track_back() -> None:
    got = _scene(
        _DROP
        + r"""
endHandle.setAttribute("aria-valuenow", "5");  // the screen answered: same 5 s
answer();
out.answered = look();
"""
    )
    answered = got["answered"]
    assert (answered["len"], answered["next"], answered["total"]) == ("5", "10", "10")  # type: ignore[index]
    assert answered["text"] == " \u00b7 5 s"  # type: ignore[index]
    assert answered["max"] == "10"  # type: ignore[index]
    assert answered["marks"] == 11  # type: ignore[index]


# a clock the script cannot outrun: `advance(ms)` runs what is due, `timers` lists the pending
_CLOCK = r"""
var now = 0, timers = [], seq = 0;
global.setTimeout = function (fn, ms) {
  timers.push({ id: ++seq, at: now + ms, fn: fn });
  return seq;
};
global.clearTimeout = function (id) {
  timers = timers.filter(function (t) { return t.id !== id; });
};
function advance(ms) {
  now += ms;
  timers.filter(function (t) { return t.at <= now; }).forEach(function (t) {
    timers = timers.filter(function (x) { return x !== t; });
    t.fn();
  });
}
"""


def test_a_later_key_bounded_to_the_first_ones_value_leaves_nothing_of_the_second() -> None:
    got = _scene(
        _CLOCK
        + r"""
fire("keydown", { target: endHandle, key: "ArrowRight" });   // asks 6
fire("keydown", { target: endHandle, key: "Enter" });        // (the keys paused: told)
fire("keydown", { target: endHandle, key: "ArrowRight" });   // asks 7
fire("keydown", { target: endHandle, key: "Enter" });
out.keys = look();
drew(6);   // answer 1: the 6 s part
out.first = look();
advance(10000);                             // answer 2 never comes: the screen kept 6 s
out.settled = look();
"""
    )
    keys, first, settled = got["keys"], got["first"], got["settled"]
    assert (keys["len"], keys["total"]) == ("7", "12")  # type: ignore[index]
    assert (first["len"], first["total"]) == ("7", "12")  # type: ignore[index]  # key 2 still shown
    assert (settled["len"], settled["next"], settled["total"]) == ("6", "11", "11")  # type: ignore[index]
    assert (settled["max"], settled["text"]) == ("11", " \u00b7 6 s")  # type: ignore[index]
    assert settled["marks"] == 11  # type: ignore[index]  # the screen draws its own ruler


def test_a_slow_answer_does_not_blink_back_before_ten_seconds() -> None:
    got = _scene(
        _CLOCK
        + r"""
fire("keydown", { target: endHandle, key: "ArrowRight" });
advance(9999);
out.waiting = look();
drew(6);   // the answer, late
advance(20000);
out.answered = look();
"""
    )
    waiting, answered = got["waiting"], got["answered"]
    assert (waiting["len"], waiting["next"], waiting["total"]) == ("6", "11", "11")  # type: ignore[index]
    assert (answered["len"], answered["next"], answered["total"]) == ("6", "11", "11")  # type: ignore[index]


def test_a_refusal_never_heard_puts_the_track_back_when_the_wait_ends() -> None:
    got = _scene(
        _CLOCK
        + r"""
fire("keydown", { target: endHandle, key: "ArrowRight" });
advance(300);     // the keys pause: the screen is told
advance(10000);   // the 10 s wait for an answer that never comes
out.settled = look();
"""
    )
    settled = got["settled"]
    assert (settled["len"], settled["next"], settled["total"]) == ("5", "10", "10")  # type: ignore[index]
    assert (settled["max"], settled["text"]) == ("10", " \u00b7 5 s")  # type: ignore[index]
    assert settled["marks"] == 11  # type: ignore[index]


def test_a_key_shows_its_result_at_once_too() -> None:
    got = _scene(
        _CLOCK
        + r"""
fire("keydown", { target: endHandle, key: "ArrowRight" });
out.key = look();
out.beforePause = heard.length;   // the screen is not told until the keys pause
advance(300);
"""
    )
    assert got["beforePause"] == 0
    key = got["key"]
    assert (key["len"], key["next"], key["total"], key["text"]) == ("6", "11", "11", " \u00b7 6 s")  # type: ignore[index]
    assert got["heard"] == [{"id": "ai:p1", "what": "step", "value": 6}]
    assert not [a for a in key["rootAttrs"] if "busy" in a or "trimming" in a]  # type: ignore[index]


def test_the_start_handle_of_a_part_moved_by_another_answer_is_not_its_answer() -> None:
    # PR #944, round 9: the server answers part B and moves part A, whose START handle's
    # `aria-valuenow` changes — A's own pending stretch (7 s, not served yet) must keep showing
    got = _scene(
        _DROP
        + r"""
startHandle.setAttribute("aria-valuenow", "5");
watchers.forEach(function (w) { if (w.fn) w.fn([{ target: startHandle }]); });
out.moved = look();
"""
    )
    moved = got["moved"]
    assert (moved["len"], moved["next"], moved["total"]) == ("7", "12", "12")  # type: ignore[index]
    assert moved["text"] == " \u00b7 7 s"  # type: ignore[index]


def test_the_end_handle_or_the_block_changing_is_the_parts_answer() -> None:
    for target in ("endHandle", "aiBlock"):
        got = _scene(
            _DROP
            + f"""
endHandle.setAttribute("aria-valuenow", "5");  // the screen answered: still 5 s
watchers.forEach(function (w) {{ if (w.fn) w.fn([{{ target: {target} }}]); }});
out.answered = look();
"""
        )
        answered = got["answered"]
        assert (answered["len"], answered["next"], answered["total"]) == ("5", "10", "10")  # type: ignore[index]


# -- the ruler's numbers ----------------------------------------------------------------------


def _core(body: str) -> object:
    script = (
        f"const core = require({json.dumps(str(_ASSETS / 'timeline-drag-core.js'))});\n"
        f"console.log(JSON.stringify((() => {{ {body} }})()));\n"
    )
    out = subprocess.run(
        [_NODE, "-e", script], capture_output=True, text=True, timeout=30, check=True
    )
    return json.loads(out.stdout)


def test_the_ruler_numbers_keep_40_px_apart_whatever_the_scale() -> None:
    # px a second -> the smallest step of 1, 2, 5, 10, 15, 30, 60 s that leaves 40 px
    got = _core(
        "return [44, 40, 22, 20, 19, 8, 4, 2.7, 1, 0.5, 0.01].map(px => core.tickStep(px, 40));"
    )
    assert got == [1, 1, 2, 2, 5, 5, 10, 15, 60, 60, 60]
    # Deivid's 3140: 44 s over ~970 px is 22 px a second — a number every 2 s, not every 1 s
    assert _core("return core.tickStep(970 / 44, 40);") == 2


def test_each_mark_lists_the_steps_that_show_its_number_in_python_and_in_the_script() -> None:
    assert timeline_vm.tick_steps(0) == "1 2 5 10 15 30 60"
    assert timeline_vm.tick_steps(7) == "1"
    assert timeline_vm.tick_steps(30) == "1 2 5 10 15 30"
    assert timeline_vm.tick_steps(45) == "1 5 15"
    seconds = list(range(0, 130))
    assert _core(f"return {json.dumps(seconds)}.map(s => core.tickStepsOf(s));") == [
        timeline_vm.tick_steps(s) for s in seconds
    ]
    assert [t["steps"] for t in timeline_vm.ticks(3)] == ["1 2 5 10 15 30 60", "1", "1 2", "1"]
