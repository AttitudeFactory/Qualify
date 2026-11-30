"""m-25142725: while an AI part of «Fotos y videos» is dragged, the references whole under
it and its column across the reference tracks slide with it (`data-tl-follow`), and the
others' with theirs — run by `node` on `assets/timeline-drag-core.js` (`followShifts`).
Skipped where `node` is not installed."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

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


def test_the_held_parts_references_go_with_the_pointer_the_others_with_their_blocks() -> None:
    # photo f1 (88 px), «Parte con IA 1» (220 px), «Parte con IA 2» (220 px): part 1 held
    # and dragged 250 px right, past part 2 — part 2 makes room 220 px to the left
    got = _run(
        "const widths = [88, 220, 220];"
        "const shifts = core.layoutShifts(widths, 1, 2);"
        "return core.followShifts({ids: ['f1', 'ai:p1', 'ai:p2'], shifts: shifts,"
        " from: 1, dx: 250});"
    )
    assert got == {"ai:p1": 250, "ai:p2": -220}


def test_on_release_the_held_ones_settle_into_its_slot() -> None:
    got = _run(
        "const shifts = core.layoutShifts([88, 220, 220], 1, 2);"
        "return core.followShifts({ids: ['f1', 'ai:p1', 'ai:p2'], shifts: shifts,"
        " from: 1, dx: shifts[1]});"
    )
    assert got == {"ai:p1": 220, "ai:p2": -220}


def test_nothing_moves_before_the_order_changes_and_a_block_without_id_is_skipped() -> None:
    got = _run(
        "return [core.followShifts({ids: ['f1', 'ai:p1'], shifts: [], from: 1, dx: 0}),"
        " core.followShifts({ids: ['', 'ai:p1'], shifts: [40, 0], from: 1, dx: 12}),"
        " core.followShifts({})];"
    )
    assert got == [{}, {"ai:p1": 12}, {}]


def test_the_drag_script_moves_the_followers_and_puts_them_back() -> None:
    script = (_ASSETS / "timeline-drag.js").read_text(encoding="utf-8")
    assert ".q-tl__refs [data-tl-follow]" in script
    assert "core().followShifts(" in script
    # they go back with the blocks (Escape, a drop off the tracks, the screen's answer)
    assert "concat(d.followers || [])" in script
    assert 'd.root.querySelector(".q-tl__refs")' in script
