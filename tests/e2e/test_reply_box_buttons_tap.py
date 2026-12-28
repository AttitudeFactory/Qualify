"""m-25434572: on a phone the first press on Instagram's «Botones» works while the reply
field has the focus, with «Qualify te sugiere» open or folded.

Seeded by `chat_fixtures.seed_chats` (`chats_page`); nothing is sent: only «Botones» is
pressed. Needs quick replies on (the harness sets `QUALIFY_QUICK_REPLIES=on`).
"""

from __future__ import annotations

import pytest

from .conftest import expect
from .test_reply_box import _instagram, _open
from .test_reply_box_height import _sheet

pytestmark = pytest.mark.e2e

_SIZES = ((375, 553), (360, 740), (390, 844))
_TEXT = "Hola, ¿te lo aparto?"


def _press(page, button, *, touch: bool) -> None:  # noqa: ANN001
    """One real press at the middle of `button`, where it is now."""
    button.scroll_into_view_if_needed()
    page.wait_for_timeout(300)
    box = button.bounding_box()
    assert box is not None
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    if touch:
        page.touchscreen.tap(x, y)
    else:
        page.mouse.move(x, y)
        page.mouse.down()
        page.wait_for_timeout(80)
        page.mouse.up()
    page.wait_for_timeout(800)


def _check(page, *, touch: bool) -> None:  # noqa: ANN001
    ids = page._qualify_e2e_chats
    field = page.locator(".q-chat-thread .q-reply-row textarea")
    # by CSS, not by role: a lost press leaves the row hidden, and it must still be read
    toggle = page.locator(".q-chat-thread .q-reply-tools button", has_text="Botones")
    failures: list[str] = []
    for width, height in _SIZES:
        page.set_viewport_size({"width": width, "height": height})
        for open_ in (True, False):
            where = f"{width}x{height}, sheet {'open' if open_ else 'folded'}"
            _open(page, _instagram(ids, "instagram_open"))
            _sheet(page, open_=open_)
            field.click()  # first: with text and no focus, the open sheet hides the tools
            field.fill(_TEXT)
            page.wait_for_timeout(600)
            expect(toggle).to_have_attribute("aria-expanded", "false")
            expect(field).to_be_focused()
            _press(page, toggle, touch=touch)
            if toggle.get_attribute("aria-expanded") != "true":
                failures.append(f"{where}: the first press did not open the buttons")
                continue
            expect(page.get_by_role("textbox", name="Nuevo botón")).to_be_visible()
            expect(field).to_have_value(_TEXT)
            _press(page, toggle, touch=touch)
            if toggle.get_attribute("aria-expanded") != "false":
                failures.append(f"{where}: the second press did not close the buttons")
            expect(field).to_have_value(_TEXT)
    assert not failures, "\n".join(failures)


def test_a_press_opens_the_buttons_with_the_keyboard_up(chats_page) -> None:  # noqa: ANN001
    _check(chats_page, touch=False)


@pytest.mark.browser_context_args(has_touch=True, is_mobile=True)
def test_a_tap_opens_the_buttons_with_the_keyboard_up(chats_page) -> None:  # noqa: ANN001
    _check(chats_page, touch=True)
