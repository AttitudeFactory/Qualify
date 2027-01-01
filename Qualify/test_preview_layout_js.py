"""m-25454613: the pure half of `assets/preview-layout.js`, run by `node`: canvas px to
`cqw`, «Sombra» as the final video draws it, and what covers what with the sentences of
`clip_logo_vm`. What the browser paints is `tests/e2e/test_move_on_preview.py`'s."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from . import clip_logo_vm as vm

_SCRIPT = Path(__file__).resolve().parent.parent / "assets" / "preview-layout.js"
_NODE = shutil.which("node")
_SAY = {
    "overLogo": vm.OVER_LOGO,
    "overText": vm.OVER_TEXT,
    "range": vm.WHEN_RANGE,
    "always": vm.WHEN_ALWAYS,
}

pytestmark = pytest.mark.skipif(_NODE is None, reason="node is not installed")


def _run(expression: str) -> object:
    script = (
        f"const lib = require({json.dumps(str(_SCRIPT))});\n"
        f"console.log(JSON.stringify({expression}));\n"
    )
    out = subprocess.run(
        [_NODE], input=script, capture_output=True, encoding="utf-8", timeout=30, check=True
    )
    return json.loads(out.stdout)


def _text(start: float, end: float, y: float, *, moved: bool, text: str = "Hoy") -> dict:
    box = {"x": 100, "y": y, "w": 400, "h": 200}
    return {"text": text, "start": start, "end": end, "moved": moved, "box": box}


def _notes(texts: list[dict], logo: dict | None = None, total: float = 10) -> object:
    args = ", ".join(json.dumps(a) for a in (texts, logo, total, _SAY))
    return _run(f"lib.coverNotes({args})")


def test_px_of_the_video_become_a_share_of_the_frame() -> None:
    assert _run("[lib.unit(1080), lib.unit(54), lib.unit(0)]") == ["100cqw", "5cqw", "0cqw"]


def test_a_text_over_the_logo_is_said_with_its_seconds() -> None:
    logo = {"x": 200, "y": 300, "w": 200, "h": 200}
    assert _notes([_text(2, 5.5, 280, moved=False)], logo) == [
        "El texto «Hoy» tapa tu logo del segundo 2 al 5,5. Muévelo si quieres que se vean los dos."
    ]
    assert _notes([_text(0, 10, 280, moved=False)], logo) == [
        "El texto «Hoy» tapa tu logo durante todo el video. Muévelo si quieres que se vean los dos."
    ]
    assert _notes([_text(0, 10, 900, moved=False)], logo) == []


def test_two_texts_only_when_one_was_moved_and_at_the_same_time() -> None:
    def pair(moved: bool, start: float) -> object:
        return _notes([_text(0, 4, 500, moved=False), _text(start, 9, 550, moved=moved)])

    assert pair(False, 2) == []  # their own rule: one per place
    assert pair(True, 4) == []  # one after the other
    assert pair(True, 2) == [
        "El texto «Hoy» tapa el texto «Hoy» del segundo 2 al 4. "
        "Muévelo si quieres que se vean los dos."
    ]


def test_boxes_that_only_touch_do_not_cover() -> None:
    a = _text(0, 4, 500, moved=False)
    assert _notes([a, _text(0, 4, 695, moved=True)]) == []


def test_a_long_text_is_quoted_short_without_breaking_an_emoji() -> None:
    said = _run(f"lib.quoted({json.dumps('🎉' * 40)})")
    assert said == "🎉" * 23 + "…"


@pytest.mark.parametrize("words", ["Cuesta $$5", "Oferta $& {when}"])
def test_the_owners_words_are_quoted_as_written(words: str) -> None:
    logo = {"x": 200, "y": 300, "w": 200, "h": 200}
    (line,) = _notes([_text(0, 10, 280, moved=False, text=words)], logo)  # type: ignore[misc]
    assert line.startswith(f"El texto «{words}» tapa tu logo durante todo el video.")


def _hold(steps: str) -> object:
    """A text saved at (0.5, 0.2) and its box in the fake page; `at(x, y)` is what the
    screen saves, `send(x, y)` a move let go."""
    return _run(
        """(function () {
  var data = { "data-vt-id": "t", "data-x": "0.5", "data-y": "0.2", "data-place": "" };
  var el = { getAttribute: function (n) { return data[n]; } };
  var saved = function () { return data["data-x"] + "," + data["data-y"] + ","; };
  var at = function (x, y) { data["data-x"] = String(x); data["data-y"] = String(y); };
  var send = function (x, y) {
    var was = el.__qHold;
    el.__qHold = { id: "t", at: { x: x, y: y }, live: false, from: was ? was.from : saved(),
      sent: (was ? was.sent : []).concat([{ x: x, y: y }]), until: Date.now() + 10000 };
  };
  var seen = [];
  var look = function () { seen.push(lib.positionOf(el).y); };
  """
        + steps
        + " return seen; })()"
    )


def test_back_where_it_was_before_the_first_answer_it_does_not_jump() -> None:
    # A → B → A; then the answers arrive: B, then A
    steps = "send(0.5, 0.6); send(0.5, 0.2); look(); at(0.5, 0.6); look(); at(0.5, 0.2); look();"
    assert _hold(steps) == [0.2, 0.2, 0.2]


def test_a_move_never_answered_is_not_held_for_ever() -> None:
    steps = "send(0.5, 0.6); look(); el.__qHold.until = Date.now() - 1; look();"
    assert _hold(steps) == [0.6, 0.2]


def test_another_word_from_the_screen_wins_over_the_held_one() -> None:
    assert _hold("send(0.5, 0.6); at(0.5, 0.9); look();") == [0.9]
