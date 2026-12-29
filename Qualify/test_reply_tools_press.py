"""m-25434955: the guard CI can run for `tests/e2e/test_reply_box_tools_tap.py`."""

from __future__ import annotations

import reflex as rx

from . import conversations_page as page


def test_a_press_on_an_instagram_tool_keeps_the_focus_in_the_field() -> None:
    for component in (
        page._attach_tool("upload", "image", "Foto o video", {}, 1),
        page._voice_tool(),
        page._heart_button(),
        page._templates_picker(),
        page._quick_replies_editor(),
        page._attachment_chip(),
    ):
        assert "preventDefault" in str(component.render())


def test_agregar_hands_the_typed_text_over_before_the_submit() -> None:
    rendered = str(rx.box(page._quick_replies_editor()).render())
    assert "onClickCapture" in rendered
    assert rendered.index("field.blur()") < rendered.index("field.focus()")
    assert rendered.index("field.focus()") < rendered.index("field.select()")


def test_a_press_on_the_recording_row_keeps_the_focus() -> None:
    assert str(page._recording().render()).count("preventDefault") == 2
