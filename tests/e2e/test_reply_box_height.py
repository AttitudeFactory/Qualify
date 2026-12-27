"""m-25414414: on a phone «Enviar» stays above the bottom bar however long the text is.

The messages and the reply box are one column (`.q-chat-talk`): the messages give up the
height the box gains. «Enviar» must also fall inside `main.q-panel`, which clips what it
scrolls, and take the tap at its edges.

Seeded by `chat_fixtures.seed_chats` (`chats_page`); nothing reaches Meta or R2 and
nothing is sent: no test taps «Enviar».
"""

from __future__ import annotations

import pytest

from .conftest import expect
from .test_reply_box import DESKTOP, _instagram, _open, _whatsapp
from .test_touch_field_font import _open_buttons

pytestmark = pytest.mark.e2e

PHONES = ((390, 664), (360, 640), (375, 553))
LINES = (1, 3, 6, 9)
#: 8rem, the least the messages keep on a phone.
MIN_MESSAGES = 128

_BOXES = """
() => {
  const rect = (sel) => {
    const el = document.querySelector(sel);
    if (!el) return null;
    const r = el.getBoundingClientRect();
    if (r.width === 0 && r.height === 0) return null;
    return {top: r.top, bottom: r.bottom, height: r.height};
  };
  const hit = () => {
    const el = document.querySelector('.q-chat-thread .q-reply-send');
    if (!el) return false;
    const r = el.getBoundingClientRect();
    const x = r.left + r.width / 2;
    return [r.top + 2, r.bottom - 2].every((y) => el.contains(document.elementFromPoint(x, y)));
  };
  return {
    vh: window.innerHeight,
    send: rect('.q-chat-thread .q-reply-send'),
    bar: rect('.q-bottom-bar'),
    messages: rect('.q-chat-thread .q-chat-scroll'),
    panel: rect('main.q-panel'),
    send_hit: hit(),
  };
}
"""

#: How many lines the tool's name takes, from the text's own boxes.
_TEXT_LINES = """
(el) => {
  const tops = new Set();
  const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (!node.textContent.trim()) continue;
    const range = document.createRange();
    range.selectNodeContents(node);
    for (const r of range.getClientRects()) tops.add(Math.round(r.top));
  }
  return tops.size;
}
"""


def _write(page, lines: int) -> None:  # noqa: ANN001
    field = page.locator(".q-chat-thread .q-reply-row textarea")
    field.focus()
    field.fill("\n".join(f"Línea {n}" for n in range(1, lines + 1)))
    field.blur()
    page.wait_for_timeout(300)


@pytest.mark.parametrize("channel", ["instagram", "whatsapp"])
def test_send_stays_in_view_as_the_text_grows(chats_page, channel: str) -> None:  # noqa: ANN001
    page = chats_page
    ids = page._qualify_e2e_chats
    path = (
        _instagram(ids, "instagram_open")
        if channel == "instagram"
        else _whatsapp(ids, "whatsapp_open")
    )
    failures: list[str] = []
    for width, height in PHONES:
        page.set_viewport_size({"width": width, "height": height})
        _open(page, path)
        expect(page.locator(".q-chat-thread .q-reply-send")).to_be_attached()
        if channel == "instagram":
            tool = page.locator(".q-chat-thread .q-reply-tool", has_text="Foto o video")
            count = tool.evaluate(_TEXT_LINES)
            if count != 1:
                failures.append(f"{channel} {width}x{height}: «Foto o video» on {count} lines")
        for lines in LINES:
            _write(page, lines)
            boxes = page.evaluate(_BOXES)
            where = f"{channel} {width}x{height}, {lines} lines"
            send, bar, messages = boxes["send"], boxes["bar"], boxes["messages"]
            panel = boxes["panel"]
            if not (send and bar and messages and panel):
                failures.append(f"{where}: a piece is not on screen {boxes}")
                continue
            top = max(0, panel["top"]) - 0.5
            bottom = min(bar["top"], panel["bottom"]) + 0.5
            if send["top"] < top or send["bottom"] > bottom or not boxes["send_hit"]:
                failures.append(f"{where}: «Enviar» is not fully visible {boxes}")
            if messages["height"] < MIN_MESSAGES - 1:
                failures.append(f"{where}: the messages are under 8rem {boxes}")

    page.set_viewport_size(DESKTOP)
    _open(page, path)
    _write(page, 1)
    boxes = page.evaluate(_BOXES)
    send, panel = boxes["send"], boxes["panel"]
    if (
        not (send and panel)
        or send["top"] < 0
        or send["bottom"] > min(boxes["vh"], panel["bottom"]) + 0.5
    ):
        failures.append(f"{channel} on a desk: «Enviar» is out of the window {boxes}")
    assert not failures, "\n".join(failures)


# m-25418727: why the reply cannot go is said over the text, where nothing covers it
_PHONES = ((360, 740), (390, 844))

#: Scrolls the page until «Enviar» sits just above whatever covers the foot, no further.
_SEND_AT_THE_FOOT = """
() => {
  const panel = document.querySelector('main.q-panel');
  const send = document.querySelector('.q-chat-thread .q-reply-send');
  const foot = [...document.querySelectorAll('.q-bottom-bar, .q-assist')]
    .map((el) => el.getBoundingClientRect())
    .filter((r) => r.height > 0)
    .map((r) => r.top);
  const bottom = Math.min(panel.getBoundingClientRect().bottom, innerHeight, ...foot);
  panel.scrollTop += send.getBoundingClientRect().bottom - bottom + 4;
}
"""

#: The share of the error that is on top at its own place (not clipped, not under the
#: chat's pinned line or the bottom bar), whether «Enviar» is whole, and where it is in
#: the page.
_ERROR_IN_VIEW = """
() => {
  const error = document.querySelector('.q-chat-thread .q-reply-box [role=status]');
  const send = document.querySelector('.q-chat-thread .q-reply-send');
  const shown = (node, inset) => {
    const r = node.getBoundingClientRect();
    let hit = 0;
    for (let i = 0; i < 12; i++) for (let j = 0; j < 4; j++) {
      const x = r.left + inset + i * (r.width - 2 * inset) / 11;
      const y = r.top + inset + j * (r.height - 2 * inset) / 3;
      const at = document.elementFromPoint(x, y);
      if (at && node.contains(at)) hit++;
    }
    return hit / 48;
  };
  return {
    error: shown(error, 2),
    send: shown(send, 8),
    at: send.getBoundingClientRect().top + document.querySelector('main.q-panel').scrollTop,
  };
}
"""


def _put_the_keyboard_away(page, channel: str) -> None:  # noqa: ANN001
    """No field focused: a focused one hides the bottom bar and folds the strip."""
    page.evaluate("() => document.activeElement?.blur()")
    expect(page.locator(".q-bottom-bar")).to_be_visible()
    if channel == "instagram":
        expect(page.locator(".q-assist")).to_be_visible()
    page.wait_for_timeout(600)


def _check_error(page, channel: str, *, send_as_left: bool = True) -> float:  # noqa: ANN001
    """The error and «Enviar» whole, first with the page as it was left, then with
    «Enviar» at the foot; where «Enviar» is in the page. `send_as_left=False`: only the
    error is asked for before the scroll."""
    error = page.locator(".q-chat-thread .q-reply-box [role=status]")
    expect(error).to_be_visible()
    _put_the_keyboard_away(page, channel)
    as_left = page.evaluate(_ERROR_IN_VIEW)
    assert as_left["error"] == 1, ("as left", page.viewport_size, as_left)
    assert not send_as_left or as_left["send"] == 1, ("as left", page.viewport_size, as_left)
    page.evaluate(_SEND_AT_THE_FOOT)
    page.wait_for_timeout(300)
    seen = page.evaluate(_ERROR_IN_VIEW)
    assert seen["error"] == 1 and seen["send"] == 1, ("at the foot", page.viewport_size, seen)
    return seen["at"]


@pytest.mark.parametrize("channel", ["whatsapp", "instagram"])
def test_the_reply_error_is_not_covered(chats_page, channel: str) -> None:  # noqa: ANN001
    page = chats_page
    ids = page._qualify_e2e_chats
    box = page.locator(".q-chat-thread .q-reply-box")
    field = box.locator(".q-reply-row textarea")
    for width, height in _PHONES:
        page.set_viewport_size({"width": width, "height": height})
        make = _whatsapp if channel == "whatsapp" else _instagram
        _open(page, make(ids, f"{channel}_closed"))
        _open(page, make(ids, f"{channel}_open"))
        field.fill("")
        if channel == "whatsapp":
            box.get_by_role("button", name="Botones").click()
            box.get_by_role("textbox", name="Botón 1").fill("Pedir")
            _check_error(page, channel)  # no text yet
            box.get_by_role("textbox", name="Botón 2").fill("Pedir")  # repeated
        else:
            if not _open_buttons(page):
                pytest.skip("quick replies are off: QUALIFY_QUICK_REPLIES=on for this case")
            box.get_by_role("textbox", name="Nuevo botón").fill("Quiero pedir")
            box.get_by_role("button", name="Agregar").click()
        for lines in (1, 3, 6):
            # Instagram: blank lines are still no text, so the error stays
            text = "Hola" if channel == "whatsapp" else " "
            field.fill("\n".join([text] * lines))
            # Instagram's error with several lines takes blank lines, which no one types;
            # a box that grows with Instagram's editor open goes past the fold with or
            # without the error, so «Enviar» is asked for after the scroll there.
            at_with_error = _check_error(
                page, channel, send_as_left=channel == "whatsapp" or lines == 1
            )
            if channel == "whatsapp":
                box.get_by_role("textbox", name="Botón 2").fill("Ver menú")
            else:
                field.fill("\n".join(["Hola"] * lines))
            expect(box.locator(".q-reply-error")).to_have_count(0)
            _put_the_keyboard_away(page, channel)
            without = page.evaluate(
                "() => document.querySelector('.q-chat-thread .q-reply-send')"
                ".getBoundingClientRect().top"
                " + document.querySelector('main.q-panel').scrollTop"
            )
            assert abs(at_with_error - without) <= 4, (lines, at_with_error, without)
            if channel == "whatsapp":
                box.get_by_role("textbox", name="Botón 2").fill("Pedir")
