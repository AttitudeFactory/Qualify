"""m-25367364: the shared card under a text of a Clip. Offline: the component is built,
never served; the field watcher's script runs in Node when it is there."""

from __future__ import annotations

import json
import shutil
import subprocess

import pytest
import reflex as rx

from . import clip_text_ai_view as view
from . import clip_text_ai_vm as vm
from .test_clip_text_ai_state import Harness

_NODE = shutil.which("node")


def _card() -> str:
    return str(
        view.clip_text_ai(
            Harness,
            target=vm.CAPTION,
            editor_key=Harness.field,
            element="caption",
            text=Harness.field,
            field_id="the-field",
        )
    )


def test_the_card_has_its_words_and_hands_the_text_to_the_screen() -> None:
    drawn = _card()
    for label in (
        vm.IMPROVE_LABEL,
        vm.WRITE_LABEL,
        vm.USE_LABEL,
        vm.AGAIN_LABEL,
        vm.CLOSE_LABEL,
        vm.RESTORE_LABEL,
        vm.PICK_TITLE,
    ):
        assert label in drawn or json.dumps(label)[1:-1] in drawn, label
    assert "the-field-ai" in drawn
    # every button sends the field's live value, and the state decides what to write
    live = 'document.getElementById("the-field")?.value'
    for event in ("ask", "choose", "undo"):
        calls = drawn.split(f'.{event}", ')
        assert len(calls) > 1, event
        assert all(live in call.split("})")[0] for call in calls[1:]), event
    assert "está todo" not in drawn


def test_everything_hangs_from_the_switch() -> None:
    drawn = _card()
    assert "enabled_rx_state_" in drawn
    assert drawn.index("enabled_rx_state_") < drawn.index(view.WATCH_TAG)


@pytest.mark.skipif(_NODE is None, reason="node is not installed")
def test_the_watcher_tells_the_state_when_the_field_changes() -> None:
    code = view.TextWatch.create(slot="s", text="t").add_custom_code()[0]
    script = (
        "const seen = []; let last = '';\n"
        "const useEffect = (run, deps) => {\n"
        "  if (JSON.stringify(deps) !== last) { last = JSON.stringify(deps); run(); } };\n"
        f"{code}\n"
        "const onText = (slot, text) => seen.push(slot + '=' + text);\n"
        "for (const [slot, text] of [['a','1'], ['a','1'], ['a','2'], ['b','2']]) "
        f"{view.WATCH_TAG}({{slot, text, onText}});\n"
        "console.log(seen.join(','));\n"
    )
    done = subprocess.run(  # noqa: S603 — node, a fixed script
        [str(_NODE), "-e", script], capture_output=True, text=True, timeout=30, check=False
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "a=1,a=2,b=2"


def _drawn(target: str = vm.CAPTION) -> str:
    return str(
        view.clip_text_ai(
            Harness,
            target=target,
            editor_key=Harness.field,
            element="caption",
            text=Harness.field,
            field_id="the-field",
            saved=Harness.field,
        )
    )


def _said(text: str) -> str:
    return json.dumps(text)[1:-1]


def _position(drawn: str, *texts: str) -> int:
    found = [drawn.find(t) for text in texts for t in (text, _said(text)) if t in drawn]
    assert found, texts
    return min(found)


def test_the_order_is_field_not_saved_missing_way_back_versions() -> None:
    drawn = _drawn()
    body = drawn[drawn.index(view.WATCH_TAG) :]
    order = [
        _position(body, vm.UNSAVED_LINE),
        _position(body, "triangle-alert", "TriangleAlert"),
        _position(body, vm.RESTORE_LABEL),
        _position(body, vm.PICK_TITLE),
    ]
    assert order == sorted(order)


_BUTTON = "?(jsx(Fragment,{},jsx(RadixThemesButton"


def test_not_saved_is_said_only_for_a_chosen_version_not_stored_yet() -> None:
    drawn = _drawn()
    before = drawn[: _position(drawn, vm.UNSAVED_LINE)]
    condition = before.rsplit('direction:"column"', 1)[1]
    assert '["used"]' in condition and '["saved"]' in condition
    # the saved text has not moved (===), and the field is not it (!(===))
    assert condition.count("===") == 2 and "(!((" in condition


def test_choosing_takes_the_view_to_the_field() -> None:
    drawn = _drawn()
    tap = drawn[drawn.index('.choose", ') :]
    assert "scrollBy" in tap.split("size:")[0]
    assert "getElementById" in tap.split("scrollBy")[0]


def test_the_videos_cap_hides_the_button_only_for_the_publication() -> None:
    caption, on_screen = _drawn(), _drawn(vm.ON_SCREEN)
    parts = caption.split(_BUTTON)
    asking = [at for at in range(1, len(parts)) if '.ask", ' in parts[at]]
    assert len(asking) == 3  # «Otras versiones» and the button, with and without a card
    for at in asking:
        assert "capped_videos" in parts[at - 1][-300:]
    assert _said(vm.CAPTION_CAP_TEXT) in caption
    assert "capped_videos" not in on_screen


def test_the_way_back_is_offered_even_to_an_empty_field() -> None:
    slot = rx.Var.create(f"{Harness.field}:{vm.CAPTION}:caption").to(str)
    card = Harness.cards[slot]
    # exactly this and nothing about the first text being empty
    condition = str(card.used & (card.current != card.original))
    assert f"({condition}?{_BUTTON[1:]}" in _drawn()
