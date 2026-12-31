"""m-25434838: where the steps go on the map once a person moved some. The module is the one the
browser runs; Node runs it here over the real automatic pictures."""

from __future__ import annotations

import json
import random
import re
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from . import menu_map_layout as measures
from . import menu_map_vm
from .menu_map_layout import NOTICE_H, STEP_W, Direction, EntryBox, Link, MapShape, StepBox

MODULE = Path(__file__).with_name("menu_map_moves.mjs")

_RUN = """
const { settle, draw, fits, inLane } = await import(MODULE);
const said = CASES.map(({ picture, moved, ask }) => {
  const before = JSON.stringify(picture);
  const places = settle(picture, moved);
  const drawn = draw(picture, places);
  return {
    places: Object.fromEntries([...places].map(([id, { x, y }]) => [id, [x, y]])),
    drawn,
    fits: ask && fits(picture, places, ask[0], inLane(ask[1], ask[2])),
    untouched: before === JSON.stringify(picture),
  };
});
console.log(JSON.stringify(said));
"""


def map_picture(shape: MapShape, direction: Direction = "LR") -> dict[str, Any]:
    """As the browser gets it."""
    return json.loads(json.dumps(menu_map_vm.map_picture(shape, direction)))


def _node(script: str) -> Any:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is unavailable")
    result = subprocess.run(
        [node, "--input-type=module", "-"],
        input=script,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def _run(*cases: dict[str, Any]) -> list[dict[str, Any]]:
    script = _RUN.replace("MODULE", json.dumps(MODULE.as_uri()))
    return _node(script.replace("CASES", json.dumps(list(cases))))


def _shape() -> MapShape:
    """Two entries; a and b in lane 1, c (from both) in lane 1, d in lane 0, e in lane 2, one
    loose. The line a → e crosses lanes."""
    steps = (
        StepBox("a", 1, 2),
        StepBox("b", 1, 1),
        StepBox("c", 1, 0),
        StepBox("d", 0, 1),
        StepBox("e", 2, 0),
        StepBox("z", 0, 0, loose=True),
    )
    links = (Link("a", 0, "b"), Link("a", 1, "e"), Link("b", 0, "c"), Link("d", 0, "c"))
    return MapShape(steps, links, (EntryBox("i1", 52, "a"), EntryBox("i2", 52, "d")))


def _by_id(picture: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {s["id"]: s for s in picture["steps"]}


def _overlaps(picture: dict[str, Any]) -> list[tuple[str, str]]:
    boxes = [
        *((e["id"], e["x"], e["y"], e["h"]) for e in picture["entries"]),
        *((s["id"], s["x"], s["y"], s["h"] + NOTICE_H) for s in picture["steps"]),
    ]
    return [
        (a[0], b[0])
        for n, a in enumerate(boxes)
        for b in boxes[n + 1 :]
        if abs(a[1] - b[1]) < STEP_W and a[2] < b[2] + b[3] and b[2] < a[2] + a[3]
    ]


def _inside_lanes(picture: dict[str, Any]) -> bool:
    lanes = picture["lanes"]
    apart = all(a["y"] + a["h"] < b["y"] for a, b in zip(lanes, lanes[1:]))
    return apart and all(
        lanes[s["lane"]]["y"] < s["y"]
        and s["y"] + s["h"] + NOTICE_H < lanes[s["lane"]]["y"] + lanes[s["lane"]]["h"]
        for s in picture["steps"]
    )


def test_the_browser_measures_as_the_layout() -> None:
    source = MODULE.read_text(encoding="utf-8")
    for here, there in {
        "STEP_W": STEP_W,
        "NOTICE_H": NOTICE_H,
        "SIDE": measures._SIDE,
        "LANE_TOP": measures._LANE_TOP,
        "LANE_BOTTOM": measures._LANE_BOTTOM,
    }.items():
        assert re.search(rf"^const {here} = {there};", source, re.M), here
    air = int(re.search(r"AIR_Y = (\d+)", source)[1])
    assert air < measures.GAP


def test_nothing_moved_is_the_automatic_picture() -> None:
    picture = map_picture(_shape())
    phone = map_picture(_shape(), "TB")
    lost, tall = _run(
        {"picture": picture, "moved": {"gone": [5, 5]}},  # a place of a step that is not there
        {"picture": phone, "moved": {"a": [900, 900]}},
    )
    assert lost["drawn"] == picture and lost["untouched"]
    assert tall["drawn"] == phone  # the phone keeps its own order


def test_a_phone_offers_no_way_to_move_a_step() -> None:
    canvas = MODULE.with_name("menu_map_canvas.jsx").read_text(encoding="utf-8")
    assert "nodesDraggable={!down && !finger && !link}" in canvas  # no drag
    assert 'if (!event.key.startsWith("Arrow") || down ||' in canvas  # nor Shift and an arrow
    assert "const arranged = !down && " in canvas  # no «Ordenar automáticamente»


def test_a_step_goes_back_when_its_move_is_answered_and_was_not_stored() -> None:
    pending = [{"n": 2, "at": {"b": [900, 700]}}, {"n": 3, "at": {"c": [28, 500]}}]
    kept = {"b": [600, 60]}
    cases = [
        ({"at": kept, "answered": 1}, {"b": [900, 700], "c": [28, 500]}),  # both on their way
        ({"at": kept, "answered": 2}, {"b": [600, 60], "c": [28, 500]}),  # b was refused
        ({"at": {}, "answered": 3}, {}),  # a session that was lost
        (None, {"b": [900, 700], "c": [28, 500]}),  # before the first answer
    ]
    script = (
        f"const {{ placed }} = await import({json.dumps(MODULE.as_uri())});"
        f"console.log(JSON.stringify({json.dumps([moves for moves, _ in cases])}"
        f".map((moves) => placed(moves, {json.dumps(pending)}))));"
    )
    assert _node(script) == [there for _, there in cases]


def test_a_moved_step_takes_its_lines_and_its_lane_with_it() -> None:
    picture = map_picture(_shape())
    before = _by_id(picture)
    x = before["b"]["x"] + 600
    [said] = _run({"picture": picture, "moved": {"b": [x, 700]}})
    drawn, after = said["drawn"], _by_id(said["drawn"])
    lane = before["b"]["lane"]
    assert (after["b"]["x"], after["b"]["y"]) == (x, picture["lanes"][lane]["y"] + 700)
    assert _inside_lanes(drawn) and not _overlaps(drawn)
    # What did not move is where it was, except for the lanes under the one that grew.
    grown = drawn["lanes"][lane]["h"] - picture["lanes"][lane]["h"]
    assert grown > 0
    assert (after["a"], after["d"]) == (before["a"], before["d"])
    assert after["e"]["y"] == before["e"]["y"] + grown
    lines = {e["id"]: e["points"] for e in drawn["edges"]}
    auto = {e["id"]: e["points"] for e in picture["edges"]}
    assert lines["a:0:b"] == lines["b:0:c"] == []  # they follow the step
    assert lines["d:0:c"] == auto["d:0:c"]
    assert lines["a:1:e"][0] == auto["a:1:e"][0]
    assert lines["a:1:e"][-1] == [auto["a:1:e"][-1][0], auto["a:1:e"][-1][1] + grown]
    assert drawn["width"] >= x + STEP_W and drawn["height"] == picture["height"] + grown


def test_a_step_without_a_place_makes_room() -> None:
    picture = map_picture(_shape())
    before = _by_id(picture)
    lane = picture["lanes"][before["a"]["lane"]]["y"]
    onto_a = [before["a"]["x"] + 30, before["a"]["y"] - lane]
    [said] = _run({"picture": picture, "moved": {"c": onto_a}, "ask": ["b", *onto_a]})
    assert said["places"]["c"] == onto_a  # the person's place wins
    assert said["places"]["a"][1] > onto_a[1] and not _overlaps(said["drawn"])
    assert said["fits"] is False  # and a third one cannot be dropped there


def test_any_place_ends_in_a_picture_without_overlaps() -> None:
    """Places of another version, of a menu that grew, or out of every measure."""
    rng = random.Random(25434838)
    picture = map_picture(_shape())
    ids = [*_by_id(picture), "constructor"]
    cases = [
        {
            "picture": picture,
            "moved": {
                i: [rng.randint(-500, 1500), rng.randint(-500, 900)]
                for i in rng.sample(ids, rng.randint(1, len(ids)))
            },
        }
        for _ in range(200)
    ]
    # An id that is also the name of something every object has.
    odd = MapShape((StepBox("constructor", 1, 0), StepBox("a", 1, 0)), (), ())
    cases.append({"picture": map_picture(odd), "moved": {"a": [28, 42]}})
    for case, said in zip(cases, _run(*cases)):
        assert not _overlaps(said["drawn"]) and _inside_lanes(said["drawn"]), case["moved"]
        assert all(s["x"] >= measures._SIDE for s in said["drawn"]["steps"])


def test_the_places_kept_from_when_the_ways_in_were_farther_apart_stay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The lane of the entries is shorter since: a place counts from the top of its lane."""
    ways = tuple(EntryBox(f"i{n}", 52, "a") for n in range(5))
    shape = replace(_shape(), entries=ways)
    now = map_picture(shape)
    monkeypatch.setattr(measures, "_ENTRY_GAP", measures.GAP)
    before = map_picture(shape)
    assert now["lanes"][0]["h"] < before["lanes"][0]["h"]
    foot = before["entries"][-1]["y"] + 52 + 24
    kept = {"d": [28, foot], "a": [500, 300], "b": [900, 60], "e": [28, 90]}
    old, new = _run({"picture": before, "moved": kept}, {"picture": now, "moved": kept})
    for step, place in kept.items():
        for picture in (old["drawn"], new["drawn"]):
            at = _by_id(picture)[step]
            assert [at["x"], at["y"] - picture["lanes"][at["lane"]]["y"]] == place, step
    assert _overlaps(new["drawn"]) == [] and _inside_lanes(new["drawn"])
