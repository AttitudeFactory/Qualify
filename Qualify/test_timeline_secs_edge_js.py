"""D9 P1 = B (2026-12-19, m-25205615): the START handle of an AI part not created yet moves the
border with the block before it, in whole seconds. The pure rule (`secondsEdge`) per kind of
block before, and the whole sequence on the fake screen: drag -> the live layer -> release ->
the served answer, checking what comes after does not move, the total does not change and
nothing leaves the track. Offline: Node and the fake DOM of the other timeline tests."""

from __future__ import annotations

import json
import subprocess

import pytest

from .test_timeline_secs_fit_js import _ASSETS, _FRAMES, _NODE, _scene, _scene_with

pytestmark = pytest.mark.skipif(_NODE is None, reason="node is not installed")


def _edge(value: int, want: int, lose: int, gain: int) -> dict[str, object]:
    script = (
        f"var core = require({json.dumps(str(_ASSETS / 'timeline-drag-core.js'))});\n"
        "console.log(JSON.stringify(core.secondsEdge("
        f"{{value: {value}, want: {want}, prevLose: {lose}, prevGain: {gain}}})));"
    )
    run = subprocess.run([_NODE, "-e", script], capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, run.stderr[-800:]
    return json.loads(run.stdout)


# (value, want, lose, gain) -> (the part's new value, the block before's gain-to-the-part, hit)
@pytest.mark.parametrize(
    ("args", "expected"),
    [
        # a photo of 2 s (1-5 s): it may lose 1 s and gain 3 s
        ((5, 9, 1, 3), (6, 1, "prev-min")),
        ((5, 1, 1, 3), (2, -3, "prev-max")),
        ((5, 7, 1, 3), (6, 1, "prev-min")),
        ((5, 4, 1, 3), (4, -1, "")),
        # a photo already at its 1 s / 5 s
        ((5, 6, 0, 3), (5, 0, "prev-min")),
        ((5, 4, 1, 0), (5, 0, "prev-max")),
        # an AI part before it (1-10 s): the part itself also stops at 10 and at 1
        ((8, 12, 9, 0), (10, 2, "ten")),
        ((2, 0, 0, 9), (1, -1, "min")),
        # a video before it that cannot be shortened: the handle does not move
        ((5, 9, 0, 2), (5, 0, "prev-min")),
        # a video before it with no more to show: it cannot grow
        ((5, 2, 3, 0), (5, 0, "prev-max")),
    ],
)
def test_the_border_stops_where_the_part_or_the_block_before_cannot_go_on(
    args: tuple[int, int, int, int], expected: tuple[int, int, str]
) -> None:
    got = _edge(*args)
    assert (got["value"], got["gain"], got["hit"]) == expected


_EDGE_SET_UP = r"""
var EDGE = { id: "ai:p1", len: 5, lose: 4, gain: 5, whyMin: "El de antes ya no da mas",
  whyMax: "El de antes ya no recibe mas" };
rows[1].start.setAttribute("data-tl-secs", JSON.stringify({ before: 15, after: 15, fps: 30,
  free: 9, edge: EDGE }));
var px = W / 15;
function seconds() { return model.map(function (m) { return m.len; }); }
// the border move the server makes: the part's new seconds, the part before gets the rest
var serveBefore = serve;
serve = function (ask) {
  if (ask.what !== "edge" && ask.what !== "edge-step") return serveBefore(ask);
  var i = model.findIndex(function (m) { return m.id === ask.id; });
  var before = model.map(function (m) { return m.len; });
  var want = Math.min(Math.max(Math.round(ask.value), 1), 10);
  var up = Math.min(10 - model[i].len, EDGE.lose), down = Math.min(model[i].len - 1, EDGE.gain);
  var gain = Math.min(Math.max(want - model[i].len, -down), up);
  model[i].len += gain; model[i - 1].len -= gain;
  render();
  return model.map(function (m, k) { return { target: rows[k].block, same: before[k] === m.len }; })
    .filter(function (r) { return !r.same; });
};
function atSecond(el) { return placed(el).left * totalNow() / W; }
function widthSecs(el) { return placed(el).width * totalNow() / W; }
function expectSecs(tag, lens) {
  var at = 0;
  lens.forEach(function (l, k) {
    var off = Math.abs(atSecond(rows[k].item) - at), wide = Math.abs(widthSecs(rows[k].item) - l);
    if (off > 0.02 || wide > 0.02) {
      viol.push(tag + ": part " + (k + 1) + " is at " + atSecond(rows[k].item).toFixed(2) + "+"
        + widthSecs(rows[k].item).toFixed(2) + ", wanted " + at + "+" + l);
    }
    // the references' row of the part follows it: the same start and the same length
    var fo = Math.abs(atSecond(rows[k].fold) - at), fw = Math.abs(widthSecs(rows[k].fold) - l);
    if (fo > 0.02 || fw > 0.02) {
      viol.push(tag + ": the row of part " + (k + 1) + " is at " + atSecond(rows[k].fold).toFixed(2)
        + "+" + widthSecs(rows[k].fold).toFixed(2) + ", wanted " + at + "+" + l);
    }
    at += l;
  });
  if (Math.abs(totalNow() - 15) > 0.01) viol.push(tag + ": the total is " + totalNow());
}
function drag(dxSeconds) {
  var x0 = press(1, "start");
  fire("pointermove", { target: rows[1].start, clientX: x0 - dxSeconds * px, clientY: 260 });
  frame("moving " + dxSeconds);
  return x0;
}
"""


def test_dragging_the_start_handle_left_takes_seconds_from_the_part_before() -> None:
    got = _scene(
        _EDGE_SET_UP
        + r"""
var x0 = drag(2);
expectSecs("live", [3, 7, 5]);   // the border moved; what follows did not
fire("pointerup", { target: rows[1].start, clientX: x0 - 2 * px, clientY: 260 });
frame("released");
expectSecs("released", [3, 7, 5]);
if (asked.length !== 1 || asked[0].what !== "edge" || asked[0].value !== 7) {
  viol.push("one edge event with the part's new seconds was expected: " + JSON.stringify(asked));
}
deliver(function () { frame("answered"); });
expectSecs("served", [3, 7, 5]);
"""
    )
    assert got["viol"] == [], "\n".join(got["viol"])  # type: ignore[arg-type]
    assert got["model"] == [
        {"id": "ai:p1", "len": 3},
        {"id": "ai:p2", "len": 7},
        {"id": "ai:p3", "len": 5},
    ]


def test_dragging_the_start_handle_right_gives_seconds_to_the_part_before() -> None:
    got = _scene(
        _EDGE_SET_UP
        + r"""
var x0 = drag(-3);
expectSecs("live", [8, 2, 5]);
fire("pointerup", { target: rows[1].start, clientX: x0 + 3 * px, clientY: 260 });
deliver(function () { frame("answered"); });
expectSecs("served", [8, 2, 5]);
"""
    )
    assert got["viol"] == [], "\n".join(got["viol"])  # type: ignore[arg-type]
    assert [m["len"] for m in got["model"]] == [8, 2, 5]  # type: ignore[index, union-attr]


def test_the_handle_stops_dead_at_the_limit_of_the_block_before() -> None:
    # the block before may lose 4 s: dragging 9 s to the left stops at 4 s, nothing leaves the track
    got = _scene(
        _EDGE_SET_UP
        + r"""
var x0 = drag(9);
expectSecs("live", [1, 9, 5]);
fire("pointerup", { target: rows[1].start, clientX: x0 - 9 * px, clientY: 260 });
deliver(function () { frame("answered"); });
expectSecs("served", [1, 9, 5]);
"""
    )
    assert got["viol"] == [], "\n".join(got["viol"])  # type: ignore[arg-type]


def test_a_start_handle_turned_off_neither_drags_nor_asks() -> None:
    got = _scene(
        _EDGE_SET_UP
        + r"""
rows[1].start.setAttribute("aria-disabled", "true");
rows[1].start.setAttribute("data-tl-off", "La parte de antes ya está creada");
var x0 = press(1, "start");
fire("pointermove", { target: rows[1].start, clientX: x0 - 2 * px, clientY: 260 });
fire("pointerup", { target: rows[1].start, clientX: x0 - 2 * px, clientY: 260 });
expectSecs("untouched", [5, 5, 5]);
if (asked.length) viol.push("an event was asked: " + JSON.stringify(asked));
"""
    )
    assert got["viol"] == [], "\n".join(got["viol"])  # type: ignore[arg-type]


def _run(steps: str) -> dict[str, object]:
    got = _scene_with(_FRAMES + _EDGE_SET_UP, steps)
    assert got["viol"] == [], "\n".join(got["viol"])  # type: ignore[arg-type]
    return got


@pytest.mark.parametrize(
    "ending",
    [
        'fire("pointercancel", { target: rows[1].start });',
        'fire("lostpointercapture", { target: rows[1].start });',
        'fire("keydown", { target: rows[1].start, key: "Escape" });',
    ],
    ids=["pointercancel", "lostpointercapture", "escape"],
)
def test_a_drag_of_the_border_given_up_leaves_both_parts_where_they_were(ending: str) -> None:
    _run(
        r"""
drag(3);
expectSecs("live", [2, 8, 5]);
"""
        + ending
        + r"""
check("given up", true);          // nothing of the layer is left on either part
expectSecs("back", [5, 5, 5]);
if (asked.length) viol.push("an event was asked: " + JSON.stringify(asked));
"""
    )


def test_the_keys_of_the_start_handle_move_the_border_and_ask_edge_step() -> None:
    _run(
        r"""
rows[1].start.setAttribute("aria-valuenow", "5");
fire("keydown", { target: rows[1].start, key: "ArrowRight" });
expectSecs("one key", [4, 6, 5]);
if (asked.length) viol.push("told before the keys paused: " + JSON.stringify(asked));
advance(300);   // the keys paused
if (asked.length !== 1 || asked[0].what !== "edge-step" || asked[0].value !== 6) {
  viol.push("one edge-step with the new seconds was expected: " + JSON.stringify(asked));
}
deliver(function () { frame("answered"); });
expectSecs("served", [4, 6, 5]);
settleAll("settled");
"""
    )


def test_a_key_at_the_limit_of_the_block_before_stops_dead_and_says_why() -> None:
    _run(
        r"""
EDGE.lose = 0;
rows[1].start.setAttribute("data-tl-secs", JSON.stringify({ before: 15, after: 15, fps: 30,
  free: 9, edge: EDGE }));
rows[1].start.setAttribute("aria-valuenow", "5");
fire("keydown", { target: rows[1].start, key: "ArrowRight" });
expectSecs("stuck", [5, 5, 5]);
if (asked.length) viol.push("a key at the limit asked: " + JSON.stringify(asked));
if (rows[1].start.getAttribute("data-tl-time").indexOf(EDGE.whyMin) < 0) {
  viol.push("the limit was not said: " + rows[1].start.getAttribute("data-tl-time"));
}
"""
    )


def test_an_arrow_on_a_start_handle_that_is_off_asks_for_its_reason_and_moves_nothing() -> None:
    _run(
        r"""
rows[1].start.setAttribute("aria-disabled", "true");
rows[1].start.setAttribute("data-tl-off", "La parte de antes ya está creada.");
rows[1].start.setAttribute("aria-valuenow", "5");
fire("keydown", { target: rows[1].start, key: "ArrowRight" });
expectSecs("untouched", [5, 5, 5]);
if (asked.length !== 1 || asked[0].what !== "edge-step" || asked[0].value !== 5) {
  viol.push("the server was not asked to say why: " + JSON.stringify(asked));
}
if (rows[1].start.getAttribute("data-tl-time") !== "La parte de antes ya está creada.") {
  viol.push("the reason is not shown");
}
"""
    )


def test_nodes_replaced_mid_drag_get_the_layer_again_on_both_parts() -> None:
    got = _run(
        r"""
var x0 = drag(2);
// React draws the part before AND the part after again as new nodes
function again(k, start, len) {
  var old = rows[k].item, lane = old.parentElement;
  var fresh = new El(["q-tl__item"], {});
  fresh.style.setProperty("--b-start", String(start));
  fresh.style.setProperty("--b-len", "5");
  fresh.append(new El(["q-tl__block"], { "data-tl-block": "ai", "data-tl-id": "ai:p" + (k + 1),
    "data-tl-len": "5" }));
  lane.children[lane.children.indexOf(old)] = fresh;
  fresh.parentElement = lane;
  old.isConnected = false;
  return fresh;
}
var fresh0 = again(0, 0), fresh2 = again(2, 10);
answer([{ addedNodes: [fresh0, fresh2] }]);
flush();
var out = { before: fresh0.style["--o-len"], after: fresh2.style["--o-start"],
  afterMark: "data-tl-opt-start" in fresh2.attrs };
"""
    )
    # the part before is drawn at its 3 s again; the one after is still where it was (10 s)
    assert got["out"] == {"before": "3", "after": "10", "afterMark": True}


def test_the_part_before_gone_from_the_screen_leaves_nothing_hanging() -> None:
    _run(
        r"""
rows[0].block.removeAttribute("data-tl-len");   // the screen no longer shows it
drag(2);
fire("pointerup", { target: rows[1].start, clientX: 0, clientY: 260 });
deliver();
advance(10000);
check("settled", true);
"""
    )
