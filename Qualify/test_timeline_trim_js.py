"""m-25205615 (D9, PR 2): the bars and the centre of an AI part ALREADY CREATED — the same
machinery as before it was created (`secondsValue`, the live layer, the keys) with a half
second for a step, inside what was made, and the centre of the block sliding the stretch. The
math of `assets/timeline-drag-core.js` and what `assets/timeline-drag.js` tells the screen,
run by `node` over the fake DOM of the other timeline tests:

- half seconds, at least 1 s, never outside what was made, and the words of each limit
  («Hasta aquí llega lo que se creó», «Aquí empieza lo que se creó»);
- the keys: ½ s a key, Home / End to the bounds;
- sliding the stretch (the centre, on a desktop): both ends together, the length unchanged;
- a step of the drag reads nothing from the page (one read at the grab);
- nothing leaves the track at any frame.

Skipped where `node` is not installed."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from .test_timeline_drag_text_pointer_js import _HARNESS
from .test_timeline_secs_fit_js import _LAYOUT
from .test_timeline_secs_perf_js import _FILLER, _FRAMES, _SPIES
from .test_timeline_secs_react_js import _SCENE
from .test_timeline_secs_release_js import _CLOCK

_ASSETS = Path(__file__).resolve().parent.parent / "assets"
_NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(_NODE is None, reason="node is not installed")

_WORDS = {
    "bubble": "{n} s · {desde} a {hasta}",
    "min": "1 s · lo mínimo",
    "room": "Tu video llegó a 60 s",
    "trim": "Usas {n} s de {m} s",
    "made_end": "Hasta aquí llega lo que se creó",
    "made_start": "Aquí empieza lo que se creó",
    "slide": "Mueve qué tramo se usa · {desde} a {hasta}",
}


def _core(body: str) -> object:
    script = (
        f"const core = require({json.dumps(str(_ASSETS / 'timeline-drag-core.js'))});\n"
        f"console.log(JSON.stringify((() => {{ {body} }})()));\n"
    )
    out = subprocess.run(
        [_NODE, "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",  # the words are Spanish: never the console's code page
        timeout=30,
        check=True,
    )
    return json.loads(out.stdout)


def _scene_with(before: str, steps: str) -> dict[str, object]:
    """The scene of the other secs tests (`test_timeline_secs_fit_js._scene_with`), its output
    read as UTF-8: the bubbles carry accents."""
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
    run = subprocess.run(
        [_NODE, "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=30
    )
    assert run.returncode == 0, run.stderr[-1500:]
    return json.loads(run.stdout)


# -- the math -------------------------------------------------------------------------------

_BARS = "{edge: 'end', value: 5, px: 44, min: 1, max: 6, step: 0.5, cap: 60, made: 6"


def test_a_bar_of_a_created_part_moves_half_a_second_at_a_time() -> None:
    got = _core(
        f"return [20, 10, -22, 44, -44].map(dx => core.secondsValue({_BARS}, dx: dx}}).value);"
    )
    assert got == [5.5, 5, 4.5, 6, 4]  # 20 px is 0.45 s: the nearest half second is 0.5


def test_a_bar_stops_at_1_s_and_where_what_was_made_ends_and_says_which() -> None:
    got = _core(f"const f = dx => core.secondsValue({_BARS}, dx: dx}}); return [f(900), f(-900)];")
    assert got == [{"value": 6, "hit": "made"}, {"value": 1, "hit": "min"}]


def test_a_bar_that_stops_short_of_what_was_made_is_the_videos_60_s() -> None:
    # the video's 60 s leave 0.5 s (`max` 5.5), what was made goes to 6: not «lo que se creó»
    got = _core(
        "return core.secondsValue({edge: 'end', value: 5, dx: 900, px: 44, min: 1, max: 5.5,"
        " step: 0.5, cap: 60, made: 6});"
    )
    assert got == {"value": 5.5, "hit": "room"}


def test_the_start_bar_works_backwards_and_a_part_before_creating_is_unchanged() -> None:
    got = _core(
        "return [core.secondsValue({edge: 'start', value: 5, dx: -22, px: 44, min: 1, max: 5,"
        " step: 0.5, cap: 60, made: 5}).value,"
        " core.secondsValue({edge: 'end', value: 5, dx: 22, px: 44, min: 1, max: 10}).value,"
        " core.secondsValue({edge: 'end', value: 5, dx: 900, px: 44, min: 1, max: 10}).hit];"
    )
    # left makes it longer, up to what was made (5 s: the start bar is at its top)
    assert got == [5, 6, "ten"]


def test_a_key_is_half_a_second_and_home_end_go_to_the_bounds() -> None:
    got = _core(
        "const k = key => core.secondsKeyTarget({value: 5, key: key, min: 1, max: 6, step: 0.5,"
        " cap: 60}); return ['ArrowRight', 'ArrowLeft', 'Home', 'End', 'ArrowUp', 'ArrowDown']"
        ".map(k);"
    )
    assert got == [5.5, 4.5, 1, 6, 5.5, 4.5]
    # before creating a key is still a whole second
    whole = _core("return core.secondsKeyTarget({value: 5, key: 'ArrowRight', min: 1, max: 10});")
    assert whole == 6


def test_the_bubble_says_how_much_is_used_and_where_what_was_made_ends() -> None:
    words = json.dumps(_WORDS, ensure_ascii=False)
    got = _core(
        f"const w = {words}; const b = o => core.secondsBalloon(Object.assign({{words: w,"
        " made: 4}, o)); return [b({value: 2.5}), b({value: 4, hit: 'made', edge: 'end'}),"
        " b({value: 4, hit: 'made', edge: 'start'}), b({value: 1, hit: 'min'}),"
        " b({value: 3, hit: 'room'})];"
    )
    assert got == [
        "Usas 2,5 s de 4 s",
        "Hasta aquí llega lo que se creó",
        "Aquí empieza lo que se creó",
        "1 s · lo mínimo",
        "Tu video llegó a 60 s",
    ]


def test_sliding_moves_both_ends_together_and_keeps_the_length() -> None:
    got = _core(
        "const s = dx => core.slideValue({start: 1, end: 3, made: 4, dx: dx, px: 44, step: 0.5});"
        " return [s(22), s(900), s(-900), s(0), s(-44)];"
    )
    assert got == [
        {"start": 1.5, "end": 3.5},
        {"start": 2, "end": 4},  # as late as what was made allows
        {"start": 0, "end": 2},
        {"start": 1, "end": 3},
        {"start": 0, "end": 2},
    ]
    for moved in got:
        assert moved["end"] - moved["start"] == 2  # type: ignore[index]


# -- the drag over the fake page --------------------------------------------------------------

# Three parts of 5 s, created from files of 6 s (the first 5 s played): the end bar may reach
# 6 s, the start bar 5 s; both move half a second at a time; the centre of a chosen block slides.
_TRIM = (
    f"var WORDS = {json.dumps(_WORDS, ensure_ascii=False)};\n"
    r"""
root.attrs["data-tl-secs-words"] = JSON.stringify(WORDS);
var TRIMDATA = JSON.stringify({ before: 0, after: 0, fps: 30, free: 9, step: 0.5, cap: 60,
  made: { start: 5, end: 6, all: 6 } });
rows.forEach(function (r) {
  r.end.attrs["data-tl-secs"] = TRIMDATA;
  r.start.attrs["data-tl-secs"] = TRIMDATA;
  r.end.attrs["aria-valuemax"] = "6";
  r.start.attrs["aria-valuemax"] = "5";
  r.block.attrs["aria-pressed"] = "true";
  r.block.attrs["data-tl-slide"] = JSON.stringify({ start: 0, end: 5, made: 6, step: 0.5 });
});
"""
)


def _drag(steps: str) -> dict[str, object]:
    got = _scene_with(_TRIM, steps)
    assert got["viol"] == [], "\n".join(got["viol"])  # type: ignore[arg-type]
    return got


def test_a_released_bar_tells_the_screen_half_seconds_inside_what_was_made() -> None:
    got = _drag(
        r"""
var x0 = press(1, "end"), h = rows[1].end, px = W / 15;
fire("pointermove", { target: h, clientX: x0 + 0.5 * px, clientY: 260 });
fire("pointerup", { target: h, clientX: x0 + 0.5 * px, clientY: 260 });
x0 = press(2, "end"); h = rows[2].end;
fire("pointermove", { target: h, clientX: x0 + 3 * px, clientY: 260 });
out = { bubble: h.attrs["data-tl-time"] };
fire("pointerup", { target: h, clientX: x0 + 3 * px, clientY: 260 });
x0 = press(0, "start"); h = rows[0].start;
fire("pointermove", { target: h, clientX: x0 + 1 * px, clientY: 260 });
fire("pointerup", { target: h, clientX: x0 + 1 * px, clientY: 260 });
"""
    )
    asked = got["asked"]
    assert [(a["id"], a["what"], a["value"]) for a in asked] == [  # type: ignore[union-attr]
        ("ai:p2", "end", 5.5),
        ("ai:p3", "end", 6),  # stopped where what was made ends
        ("ai:p1", "start", 4),  # the start bar to the right: 1 s shorter
    ]
    assert got["out"] == {"bubble": "Hasta aquí llega lo que se creó"}


def test_the_start_bar_at_the_top_says_where_what_was_made_begins() -> None:
    got = _drag(
        r"""
var x0 = press(1, "start"), h = rows[1].start, px = W / 15;
fire("pointermove", { target: h, clientX: x0 - 3 * px, clientY: 260 });
out = { bubble: h.attrs["data-tl-time"] };
fire("pointerup", { target: h, clientX: x0 - 3 * px, clientY: 260 });
"""
    )
    assert got["out"] == {"bubble": "Aquí empieza lo que se creó"}
    assert got["asked"] == []  # a part at its top is no change: nothing is told


def test_a_key_on_a_bar_is_half_a_second_and_the_screen_hears_which_bar() -> None:
    got = _drag(
        r"""
var h = rows[1].end;
fire("keydown", { target: h, key: "ArrowRight" });
fire("keydown", { target: h, key: "Enter" });
var s = rows[0].start;
fire("keydown", { target: s, key: "ArrowRight" });  // later in what was made: shorter
fire("keydown", { target: s, key: "Enter" });
"""
    )
    asked = got["asked"]
    assert [(a["id"], a["what"], a["value"]) for a in asked] == [  # type: ignore[union-attr]
        ("ai:p2", "trim-end", 5.5),
        ("ai:p1", "trim-start", 4.5),
    ]


@pytest.mark.parametrize(
    ("bar", "key", "what", "length"),
    [
        ("end", "ArrowRight", "trim-end", 3.5),  # later: the end, longer
        ("end", "ArrowLeft", "trim-end", 2.5),
        ("start", "ArrowRight", "trim-start", 2.5),  # later: the start, a shorter part
        ("start", "ArrowLeft", "trim-start", 3),  # earlier, but already at the longest it can
        ("start", "End", "trim-start", 1),  # the latest start: 1 s left to play
        ("start", "Home", "trim-start", 3),  # the earliest start
    ],
)
def test_the_bars_read_a_second_for_the_screen_reader_and_move_the_length_for_the_script(
    bar: str, key: str, what: str, length: float
) -> None:
    # part 2 plays 1.0 to 4.0 of 6 s made: the end bar sits at second 4 (`aria-valuenow` 4, 2 to
    # 6) and the start bar at second 1 (0 to 3); the script moves how long it plays (3 s)
    got = _drag(
        r"""
var data = JSON.stringify({ before: 0, after: 0, fps: 30, free: 9, step: 0.5, cap: 60,
  made: { start: 5, end: 6, all: 6 },
  len: { end: { now: 3, min: 1, max: 5 }, start: { now: 3, min: 1, max: 3 } } });
var e = rows[1].end, s = rows[1].start;
e.attrs["data-tl-secs"] = data; s.attrs["data-tl-secs"] = data;
e.attrs["aria-valuenow"] = "4"; e.attrs["aria-valuemin"] = "2"; e.attrs["aria-valuemax"] = "6";
s.attrs["aria-valuenow"] = "1"; s.attrs["aria-valuemin"] = "0"; s.attrs["aria-valuemax"] = "3";
"""
        f'var h = rows[1].{bar}; fire("keydown", {{ target: h, key: "{key}" }});'
        'fire("keydown", { target: h, key: "Enter" });'
    )
    asked = got["asked"]
    assert [(a["id"], a["what"], a["value"]) for a in asked] == [  # type: ignore[union-attr]
        ("ai:p2", what, length)
    ]


def test_nothing_leaves_the_track_while_the_bars_trim_and_after_the_release() -> None:
    _drag(
        'stretch(1, "end", [0.5, 1, -0.5, -3]);'
        'stretch(0, "start", [0.5, -1, -2]);'
        'stretch(2, "end", [1, 3, -1]);'
    )


# -- sliding with the centre of the block ----------------------------------------------------

_SLIDE = r"""
function slide(target, dx) {
  var b = rows[1].block.getBoundingClientRect(), x = b.left + b.width / 2;
  fire("pointerdown", { target: target, clientX: x, clientY: 260 });
  fire("pointermove", { target: target, clientX: x + dx, clientY: 260 });
  var bubble = rows[1].item.attrs["data-tl-time"] || "";
  fire("pointerup", { target: target, clientX: x + dx, clientY: 260 });
  return bubble;
}
"""


def test_the_centre_of_a_chosen_created_part_slides_what_it_plays() -> None:
    got = _drag(_SLIDE + r"""out = { bubble: slide(rows[1].block, 40) };  // 0.6 s: ½ s""")
    assert got["out"] == {"bubble": "Mueve qué tramo se usa · 0:00,5 a 0:05,5"}
    assert [(a["id"], a["what"], a["value"]) for a in got["asked"]] == [  # type: ignore[union-attr]
        ("ai:p2", "slide", 0.5)
    ]


def test_sliding_stops_where_what_was_made_ends_and_keeps_the_length() -> None:
    got = _drag(_SLIDE + r"""out = { bubble: slide(rows[1].block, 900) };""")
    assert got["out"] == {"bubble": "Mueve qué tramo se usa · 0:01 a 0:06"}  # the 6 s made
    assert [a["value"] for a in got["asked"]] == [1]  # type: ignore[union-attr]


def test_a_click_without_moving_chooses_as_always_and_slides_nothing() -> None:
    got = _drag(_SLIDE + r"""slide(rows[1].block, 0);""")
    assert got["asked"] == []


def test_the_capsule_keeps_moving_the_part_and_a_phone_slides_from_the_panel() -> None:
    got = _drag(
        _SLIDE
        + r"""
var cap = rows[1].block.append(new El(["q-tl__mode"], {}));
slide(cap, 40);                               // the capsule: the part's own grip
root.children[0].css["--tl-mode"] = "phone";  // a phone: only from the panel
slide(rows[1].block, 40);
"""
    )
    assert [a for a in got["asked"] if a["what"] == "slide"] == []  # type: ignore[union-attr]


def test_escape_while_sliding_gives_it_up_and_the_release_does_not_click_the_block() -> None:
    got = _drag(
        r"""
var b = rows[1].block.getBoundingClientRect(), x = b.left + b.width / 2, t = rows[1].block;
fire("pointerdown", { target: t, clientX: x, clientY: 260 });
fire("pointermove", { target: t, clientX: x + 40, clientY: 260 });
fire("keydown", { target: t, key: "Escape" });
fire("pointermove", { target: t, clientX: x + 80, clientY: 260 });  // nothing moves any more
fire("pointerup", { target: t, clientX: x + 80, clientY: 260 });
var click = fire("click", { target: t });
out = { swallowed: click.defaultPrevented, time: rows[1].item.attrs["data-tl-time"] || "" };
"""
    )
    assert got["out"] == {"swallowed": True, "time": ""}
    assert got["asked"] == []  # nothing was slid


def test_an_unchosen_part_is_not_slid() -> None:
    got = _drag(
        _SLIDE + r"""rows[1].block.attrs["aria-pressed"] = "false"; slide(rows[1].block, 40);"""
    )
    assert [a for a in got["asked"] if a["what"] == "slide"] == []  # type: ignore[union-attr]


# -- a step of the drag reads nothing --------------------------------------------------------


def _reads(steps: str, extra: int = 0) -> dict[str, object]:
    setup = _FRAMES + _FILLER.replace("EXTRA", str(extra)) + _TRIM + _SPIES
    got = _scene_with(setup, steps)
    assert got["viol"] == [], "\n".join(got["viol"])  # type: ignore[arg-type]
    return got["out"]  # type: ignore[return-value]


_TRIM_DRAG = r"""
var x0 = 0, h = rows[1].end;
seg("down", function () { x0 = press(1, "end"); });
[-0.5, -1, -1.5, -1, -0.5].forEach(function (s, k) {
  seg("move " + k, function () {
    fire("pointermove", { target: h, clientX: x0 + s * px, clientY: 260 });
  });
});
seg("up", function () { fire("pointerup", { target: h, clientX: x0 - 0.5 * px, clientY: 260 }); });
"""


@pytest.mark.parametrize("extra", [0, 200], ids=["small", "many-blocks-and-marks"])
def test_a_step_of_a_trim_reads_nothing_and_never_reads_after_a_write(extra: int) -> None:
    steps = _reads(_TRIM_DRAG, extra)["steps"]
    for tag in ("move 0", "move 1", "move 2", "move 3", "move 4", "up"):
        assert steps[tag]["r"] == 0, (tag, steps[tag])  # type: ignore[index]
        assert steps[tag]["w"] > 0, tag  # type: ignore[index]
    for tag, rec in steps.items():  # type: ignore[union-attr]
        assert not rec["readAfterWrite"], (tag, rec)
    assert steps["down"]["r"] > 0  # type: ignore[index]  # the one read of the page, at the grab
