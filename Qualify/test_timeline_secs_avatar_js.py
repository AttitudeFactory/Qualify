"""m-25112921 (PR A): the two seconds bars of an AVATAR block go from 1 to 30 s (an AI part's
stop at 10): the row's `cap` (in its `data-tl-secs`) lifts the limit, in a drag and with the
keys, and a step of the drag still reads nothing from the page. `assets/timeline-drag-core.js`
and `timeline-drag.js` run by `node` over the fake DOM of the other secs tests. Skipped where
`node` is not installed."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from .test_timeline_secs_fit_js import _NODE
from .test_timeline_secs_perf_js import _DRAG, _run

pytestmark = pytest.mark.skipif(_NODE is None, reason="node is not installed")

_ASSETS = Path(__file__).resolve().parent.parent / "assets"
_CORE = json.dumps(str(_ASSETS / "timeline-drag-core.js"))


def _core(expr: str) -> object:
    script = f"var c = require({_CORE}); console.log(JSON.stringify({expr}));"
    run = subprocess.run([_NODE, "-e", script], capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, run.stderr[-1000:]
    return json.loads(run.stdout)


def test_a_drag_reaches_30_s_with_the_cap_and_stops_at_10_without_it() -> None:
    far = "{value: 5, dx: 1000, px: 10, edge: 'end', min: 1, max: 30%s}"
    assert _core("c.secondsValue(" + far % ", cap: 30" + ")")["value"] == 30  # type: ignore[index]
    assert _core("c.secondsValue(" + far % "" + ")")["value"] == 10  # type: ignore[index]
    # both bars set the same whole seconds, from 1 up
    assert _core("c.secondsValue({value: 5, dx: 1000, px: 10, edge: 'start', cap: 30}).value") == 1
    # the room the video's 60 s leave (`aria-valuemax`) still binds first
    room = _core("c.secondsValue({value: 5, dx: 1000, px: 10, edge: 'end', max: 12, cap: 30})")
    assert room == {"value": 12, "hit": "room"}


def test_the_keys_walk_the_bar_from_1_to_30_s() -> None:
    def key(value: int, name: str) -> object:
        return _core(
            f"c.secondsKeyTarget({{value: {value}, key: '{name}', min: 1, max: 30, cap: 30}})"
        )

    assert key(29, "ArrowRight") == 30 and key(30, "ArrowRight") == 30
    assert key(2, "ArrowLeft") == 1 and key(1, "ArrowLeft") == 1
    assert key(5, "End") == 30 and key(25, "Home") == 1
    # without a cap the bar of an AI part stops at 10, as before
    assert _core("c.secondsKeyTarget({value: 10, key: 'ArrowRight', min: 1, max: 30})") == 10


_AS_AVATAR = r"""
rows.forEach(function (r) {
  [r.end, r.start].forEach(function (h) {
    h.attrs["aria-valuemax"] = "30";
    h.attrs["data-tl-secs"] = '{"before":15,"after":15,"fps":30,"free":9,"cap":30}';
  });
});
"""


@pytest.mark.parametrize("extra", [0, 200], ids=["small", "many-blocks-and-marks"])
def test_an_avatar_bar_step_still_reads_nothing_from_the_page(extra: int) -> None:
    steps = _run(_DRAG, extra, before=_AS_AVATAR)["steps"]
    for tag in ("move 1", "move 2", "move 3", "up"):
        assert steps[tag]["r"] == 0, (tag, steps[tag])  # type: ignore[index]
        assert steps[tag]["w"] > 0, tag  # type: ignore[index]
    for tag, rec in steps.items():  # type: ignore[union-attr]
        assert not rec["readAfterWrite"], (tag, rec)
