"""m-25142725 «plegar» (mockup 05): an AI part dragged with the reference group folded —
its own references ride under it in a small box (the server's hidden `.q-tl__ref-travel`,
one of the drag's followers) and its balloon says «0:07 · sus referencias van con ella»,
where it lands — run by `node` on `assets/timeline-drag-core.js` (`travelBalloon`).
Skipped where `node` is not installed."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from . import clip_refs_vm

_ASSETS = Path(__file__).resolve().parent.parent / "assets"
_NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(_NODE is None, reason="node is not installed")


def _run(body: str) -> object:
    script = (
        f"const core = require({json.dumps(str(_ASSETS / 'timeline-drag-core.js'))});\n"
        f"console.log(JSON.stringify((() => {{ {body} }})()));\n"
    )
    out = subprocess.run(
        [_NODE, "-e", script], capture_output=True, text=True, timeout=30, check=True
    )
    return json.loads(out.stdout)


def test_the_balloon_says_where_the_part_lands() -> None:
    template = json.dumps(clip_refs_vm.TRAVEL_BALLOON)
    # «Parte con IA 2» at 11 s (484 px, 44 px a second) dragged before «Video 1»: its slot
    # starts 176 px earlier — 7 s (mockup 05 A)
    got = _run(
        f"return [core.travelBalloon({{template: {template}, left: 484 - 176, px: 44}}),"
        f" core.travelBalloon({{template: {template}, left: 484, px: 44}}),"
        f" core.travelBalloon({{template: {template}, left: 101, px: 44}})];"
    )
    assert got == [
        "0:07 · sus referencias van con ella",
        "0:11 · sus referencias van con ella",
        "0:02,5 · sus referencias van con ella",
    ]


def test_no_template_no_balloon_and_never_before_zero() -> None:
    got = _run(
        "return [core.travelBalloon({left: 88, px: 44}), core.travelBalloon({}),"
        " core.travelBalloon({template: '{hora}', left: -50, px: 44}),"
        " core.travelBalloon({template: '{hora}', left: 50, px: 0})];"
    )
    assert got == ["", "", "0:00", "0:00"]


def test_the_balloon_and_the_travelling_box_follow_the_held_part_and_go_with_it() -> None:
    script = (_ASSETS / "timeline-drag.js").read_text(encoding="utf-8")
    # only the held part's box, only with the group folded (it never unfolds by itself)
    assert "el.closest('.q-tl__refs[data-folded=\"1\"]')" in script
    assert 'el.classList.contains("q-tl__ref-travel")' in script
    assert 'd.travel.classList.add("q-tl__ref-travel--on")' in script
    assert "core().travelBalloon(" in script
    # the balloon is the block's time bubble: every clean-up already takes it away
    assert 'd.item.setAttribute("data-tl-time", text)' in script
    # and the box hides with the drag: Escape, a drop off the tracks, the screen's answer
    assert script.count("hideTravel(d);") >= 2
    assert ".q-tl__refs [data-tl-follow]" in script
