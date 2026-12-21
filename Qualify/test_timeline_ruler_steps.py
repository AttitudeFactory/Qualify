"""m-25205615, Deivid's 3140: the ruler's numbers thin out with the scale instead of piling
up («0:00 0:01 0:02…» 11 px apart on a 44 s video). Python side: every mark carries the
label steps that show its number (`data-steps`), the CSS hides the others, and the script
writes the step (`data-tl-tick-step`). Offline."""

from __future__ import annotations

from pathlib import Path

from .ui import timeline as tl
from .ui import timeline_vm as vm

_ASSETS = Path(__file__).resolve().parent.parent / "assets"


def test_every_mark_names_the_steps_that_show_its_number() -> None:
    marks = vm.ticks(61)
    assert len(marks) == 62
    assert marks[0]["steps"] == "1 2 5 10 15 30 60"
    assert marks[60]["steps"] == "1 2 5 10 15 30 60"
    assert marks[7]["steps"] == "1"
    assert marks[10]["steps"] == "1 2 5 10"
    # the same list the script picks from, and the width it keeps between two numbers
    assert vm.TICK_STEPS == (1, 2, 5, 10, 15, 30, 60)
    assert vm.TICK_MIN_PX == 40


def test_the_ruler_marks_are_drawn_with_their_steps() -> None:
    source = Path(tl.__file__).read_text(encoding="utf-8")
    assert 'custom_attrs={"data-steps": tick["steps"]}' in source


def test_the_css_keeps_the_marks_and_hides_only_the_numbers_off_the_step() -> None:
    css = (_ASSETS / "qualify-creative.css").read_text(encoding="utf-8")
    for step in vm.TICK_STEPS[1:]:
        rule = f'.q-tl[data-tl-tick-step="{step}"] .q-tl__tick:not([data-steps~="{step}"])'
        assert rule in css
    # the mark's line stays: only the colour of the number goes
    assert "{ color: transparent; }" in css
    # the references' rows never show a strip beyond the track while a bar moves
    assert "[data-tl-secs-trim] .q-tl__refs { overflow-x: clip; }" in css


def test_the_script_writes_the_step_from_the_same_scale_as_the_track() -> None:
    js = (_ASSETS / "timeline.js").read_text(encoding="utf-8")
    assert 'setAttribute("data-tl-tick-step", step)' in js
    # a desktop fits the track to its width: the scale is the canvas over the total
    assert "p.canvas.clientWidth / total" in js
    # and it follows a new width, a new total and the first paint
    assert js.count("paintTicks(") >= 4
