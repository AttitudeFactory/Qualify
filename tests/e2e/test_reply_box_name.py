"""m-25418729: on a phone the reply box says who the reply goes to while the owner writes.

iOS takes the chat head off screen with the keyboard. The line appears on focus at the
top of the box, so nothing below it moves and no button slides from under the thumb.

Seeded by `chat_fixtures.seed_chats` (`chats_page`); nothing is sent: no test taps
«Enviar».
"""

from __future__ import annotations

import pytest

from .conftest import expect
from .test_reply_box import DESKTOP, _instagram, _open, _whatsapp

pytestmark = pytest.mark.e2e

PHONES = ((402, 874), (375, 553))
#: An empty field, and one tall enough to hold the messages at their least height.
TEXTS = ("", "\n".join(f"Línea {n}" for n in range(1, 10)))
LONG_NAME = "Nombre Larguísimo " * 12

#: Near the page's foot, but short of it by more than the bottom bar: the bar steps aside
#: while a field has the focus (`assets/qualify.css`), which clamps a scroll at the foot.
_NEAR_FOOT = """
() => {
  const panel = document.querySelector('.q-panel');
  panel.scrollTop = panel.scrollHeight - panel.clientHeight - 90;
}
"""

_SCROLL = "document.querySelector('.q-panel').scrollTop"

#: The same headroom without going further down than the page already is.
_SHORT_OF_FOOT = """
() => {
  const panel = document.querySelector('.q-panel');
  panel.scrollTop = Math.min(panel.scrollTop, panel.scrollHeight - panel.clientHeight - 90);
}
"""

_BOXES = """
() => {
  const rect = (sel) => {
    const r = document.querySelector(sel).getBoundingClientRect();
    return {x: r.x, y: r.y, top: r.top, bottom: r.bottom, width: r.width, height: r.height};
  };
  return {
    vh: window.innerHeight,
    scroll: document.querySelector('.q-panel').scrollTop,
    field: rect('.q-chat-thread .q-reply-row textarea'),
    send: rect('.q-chat-thread .q-reply-send'),
    tool: rect('.q-chat-thread .q-reply-tools .q-reply-tool'),
    tools: rect('.q-chat-thread .q-reply-tools'),
    box: rect('.q-chat-thread .q-reply-box'),
  };
}
"""


def _moved(before: dict, after: dict) -> float:
    return max(
        abs(before[piece][side] - after[piece][side])
        for piece in ("field", "send", "tool")
        for side in ("x", "y", "width", "height")
    )


@pytest.mark.parametrize("channel", ["instagram", "whatsapp"])
def test_the_box_names_the_client_while_writing(chats_page, channel: str) -> None:  # noqa: ANN001
    page = chats_page
    ids = page._qualify_e2e_chats
    path = (
        _instagram(ids, "instagram_open")
        if channel == "instagram"
        else _whatsapp(ids, "whatsapp_open")
    )
    line = page.locator(".q-chat-thread .q-reply-to")
    field = page.locator(".q-chat-thread .q-reply-row textarea")
    for width, height in PHONES:
        page.set_viewport_size({"width": width, "height": height})
        _open(page, path)
        name = page.locator(".q-chat-thread .q-chat-head h2").inner_text().strip()
        assert name
        for text in TEXTS:
            where = f"{channel} {width}x{height}, {len(text.splitlines())} lines"
            field.fill(text)
            field.blur()
            page.wait_for_timeout(300)
            page.evaluate(_NEAR_FOOT)
            page.wait_for_timeout(300)
            expect(line).to_be_hidden()
            before = page.evaluate(_BOXES)

            field.evaluate("el => el.focus({preventScroll: true})")
            expect(line).to_be_visible()
            expect(line).to_have_text(f"Para {name}")
            focused = page.evaluate(_BOXES)
            shown = line.bounding_box()
            assert shown is not None
            assert shown["y"] >= 0 and shown["y"] + shown["height"] <= focused["vh"], where
            field.blur()
            expect(line).to_be_hidden()
            after = page.evaluate(_BOXES)
            shifts = (_moved(before, focused), _moved(before, after))
            print(where, "shift on focus / after blur:", shifts)  # noqa: T201
            assert before["scroll"] == focused["scroll"] == after["scroll"], where
            assert max(shifts) <= 1, f"{where}: {before} {focused} {after}"
            # first in the box, above the tools
            assert focused["box"]["top"] <= shown["y"], where
            assert shown["y"] + shown["height"] <= focused["tools"]["top"], where
            distance = focused["field"]["top"] - (shown["y"] + shown["height"])
            print(where, "line to field:", distance)  # noqa: T201

        # a long name stays on one line and never widens the box
        field.focus()
        box = page.locator(".q-chat-thread .q-reply-box")
        narrow = box.bounding_box()
        line.locator("span").evaluate("(el, text) => { el.textContent = text; }", LONG_NAME)
        wide, shown = box.bounding_box(), line.bounding_box()
        assert narrow and wide and shown
        assert wide["width"] == narrow["width"] and shown["width"] <= narrow["width"] + 0.5
        assert shown["height"] <= 21
        assert not page.evaluate("document.documentElement.scrollWidth > window.innerWidth")

    viewport = page.locator("meta[name=viewport]").last.get_attribute("content") or ""
    assert "user-scalable=no" not in viewport.replace(" ", "")
    assert "maximum-scale" not in viewport

    page.set_viewport_size(DESKTOP)
    _open(page, path)
    field.focus()
    expect(field).to_be_focused()
    expect(line).to_be_hidden()


def _open_editor(page, channel: str):  # noqa: ANN001, ANN202
    """What shows that «Botones» opened, and the text field to measure with it open:
    «Botón 1» on WhatsApp. Instagram's panel has a field only where quick replies are
    switched on (`QUALIFY_QUICK_REPLIES`); without it, the reply's own."""
    box = page.locator(".q-chat-thread .q-reply-box")
    if channel == "instagram":
        opened = box.get_by_role("button", name="Cerrar los botones")
        expect(opened).to_be_visible()
        new = box.get_by_role("textbox", name="Nuevo botón")
        return opened, new if new.count() else box.locator(".q-reply-row textarea")
    first = box.get_by_role("textbox", name="Botón 1")
    return first, first


@pytest.mark.browser_context_args(has_touch=True, is_mobile=True)  # a finger
@pytest.mark.parametrize("share", [0.25, 0.5])
@pytest.mark.parametrize("channel", ["instagram", "whatsapp"])
def test_botones_takes_the_first_tap_while_writing(
    chats_page,
    channel: str,
    share: float,  # noqa: ANN001
) -> None:
    page = chats_page
    ids = page._qualify_e2e_chats
    path = (
        _instagram(ids, "instagram_open")
        if channel == "instagram"
        else _whatsapp(ids, "whatsapp_open")
    )
    line = page.locator(".q-chat-thread .q-reply-to")
    field = page.locator(".q-chat-thread .q-reply-row textarea")
    tool = page.locator(".q-chat-thread .q-reply-tool", has_text="Botones")
    page.set_viewport_size({"width": 360, "height": 740})
    _open(page, path)
    field.tap()
    expect(line).to_be_visible()
    tool.evaluate("el => el.scrollIntoView({block: 'center', inline: 'nearest'})")
    page.wait_for_timeout(500)
    expect(field).to_be_focused()
    at = tool.bounding_box()
    assert at is not None
    page.touchscreen.tap(at["x"] + at["width"] / 2, at["y"] + at["height"] * share)
    opened, first = _open_editor(page, channel)
    expect(opened).to_be_visible()

    # with the editor open, its own field shows the line and stays where it is
    # no field focused: Instagram's «Botones» leaves the focus in the reply's (m-25434572)
    first.evaluate("el => { document.activeElement.blur(); el.scrollIntoView({block: 'center'}); }")
    page.evaluate(_SHORT_OF_FOOT)
    page.wait_for_timeout(500)
    expect(line).to_be_hidden()
    before, scroll = first.bounding_box(), page.evaluate(_SCROLL)
    first.evaluate("el => el.focus({preventScroll: true})")
    expect(line).to_be_visible()
    focused, shown = first.bounding_box(), line.bounding_box()
    assert before and focused and shown
    assert page.evaluate(_SCROLL) == scroll
    assert abs(focused["y"] - before["y"]) <= 1, f"{before} {focused}"
    written = field.bounding_box()
    assert written is not None
    print(  # noqa: T201
        channel,
        "editor open: its field moved",
        focused["y"] - before["y"],
        "line to field:",
        written["y"] - (shown["y"] + shown["height"]),
        "line top:",
        shown["y"],
    )


#: The share of each piece that is on top at its own place: not off screen, not clipped,
#: not under the chat's pinned line.
_IN_VIEW = """
() => Object.fromEntries(['.q-reply-to', '.q-reply-error', '.q-reply-send'].map((sel) => {
  const node = document.querySelector('.q-chat-thread ' + sel);
  const r = node.getBoundingClientRect();
  let hit = 0;
  for (let i = 0; i < 12; i++) for (let j = 0; j < 4; j++) {
    const x = r.left + 8 + i * (r.width - 16) / 11;
    const y = r.top + 3 + j * (r.height - 6) / 3;
    const at = document.elementFromPoint(x, y);
    if (at && node.contains(at)) hit++;
  }
  return [sel, hit / 48];
}))
"""


@pytest.mark.parametrize("channel", ["instagram", "whatsapp"])
def test_the_name_and_the_reply_error_together(chats_page, channel: str) -> None:  # noqa: ANN001
    """m-25418729 with m-25418727: both lines take their height from the messages, so
    with an error showing, focus and blur still move nothing."""
    page = chats_page
    ids = page._qualify_e2e_chats
    make = _instagram if channel == "instagram" else _whatsapp
    box = page.locator(".q-chat-thread .q-reply-box")
    field = box.locator(".q-reply-row textarea")
    line, error = box.locator(".q-reply-to"), box.locator(".q-reply-error")
    for width, height in ((375, 553), (360, 740), (390, 844)):
        where = f"{channel} {width}x{height}, with the error"
        page.set_viewport_size({"width": width, "height": height})
        _open(page, make(ids, f"{channel}_closed"))
        _open(page, make(ids, f"{channel}_open"))
        field.fill("")
        box.get_by_role("button", name="Botones").click()
        if channel == "whatsapp":
            box.get_by_role("textbox", name="Botón 1").fill("Pedir")
        else:
            box.get_by_role("textbox", name="Nuevo botón").fill("Quiero pedir")
            box.get_by_role("button", name="Agregar").click()
        expect(error).to_be_visible()
        page.evaluate("() => document.activeElement?.blur()")
        expect(page.locator(".q-bottom-bar")).to_be_visible()
        page.wait_for_timeout(600)
        page.evaluate(_NEAR_FOOT)
        page.wait_for_timeout(300)
        expect(line).to_be_hidden()
        before = page.evaluate(_BOXES)

        field.evaluate("el => el.focus({preventScroll: true})")
        expect(line).to_be_visible()
        expect(error).to_be_visible()
        page.wait_for_timeout(300)
        focused = page.evaluate(_BOXES)
        seen = page.evaluate(_IN_VIEW)

        field.blur()
        expect(line).to_be_hidden()
        page.wait_for_timeout(300)
        after = page.evaluate(_BOXES)
        shifts = (_moved(before, focused), _moved(before, after))
        print(where, "shift on focus / after blur:", shifts, seen)  # noqa: T201
        assert before["scroll"] == focused["scroll"] == after["scroll"], where
        assert max(shifts) <= 1, f"{where}: {before} {focused} {after}"
        # Instagram's editor on the shortest phone is taller than what the pinned head and
        # the suggestions strip leave: the three cannot be on screen at once there.
        if channel == "whatsapp" or height > 553:
            assert all(share == 1 for share in seen.values()), f"{where}: {seen}"
