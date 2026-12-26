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
