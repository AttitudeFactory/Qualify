"""The reply box's text is at least 16 px on a phone, so iOS Safari does not zoom on focus.

A touch screen wider than a phone (one held sideways) gets 16 px too, and a desktop with a
mouse keeps 14 px.
Chromium does not reproduce the zoom itself; this checks the computed size that triggers it.

Seeded by `chat_fixtures.seed_chats` (`chats_page`); nothing reaches Meta and nothing is
sent.
"""

from __future__ import annotations

import pytest

from .conftest import expect
from .test_reply_box import _instagram, _open, _whatsapp

pytestmark = pytest.mark.e2e

PHONE_WIDTHS = ((360, 780), (390, 844), (700, 900))
DESKTOP = (1280, 800)
#: A phone held sideways: wider than the CSS breakpoint, so only `pointer: coarse` applies.
SIDEWAYS = (844, 390)

#: The class may sit on the Radix root or on the textarea itself.
_TEXTAREA = ".q-chat-thread textarea.q-reply-field, .q-chat-thread .q-reply-field textarea"

_MEASURE = """
(el) => {
  const send = document.querySelector('.q-chat-thread .q-reply-send');
  const r = send && send.getBoundingClientRect();
  return {font: parseFloat(getComputedStyle(el).fontSize),
          send: r && {left: r.left, right: r.right, width: r.width},
          viewport: document.documentElement.clientWidth};
}
"""


def _phone_failures(got: dict, where: str) -> list[str]:
    failures: list[str] = []
    if got["font"] < 16:
        failures.append(f"{where}: the text is under 16 px {got}")
    send = got["send"]
    if not send or not send["width"]:
        failures.append(f"{where}: no «Enviar» {got}")
    elif send["left"] < -1 or send["right"] > got["viewport"] + 1:
        failures.append(f"{where}: «Enviar» is outside the viewport {got}")
    return failures


@pytest.mark.parametrize("channel", ["instagram", "whatsapp"])
def test_reply_text_does_not_trigger_ios_zoom(chats_page, channel: str) -> None:  # noqa: ANN001
    page = chats_page
    ids = page._qualify_e2e_chats
    path = (
        _instagram(ids, "instagram_open")
        if channel == "instagram"
        else _whatsapp(ids, "whatsapp_open")
    )
    failures: list[str] = []
    for width, height in (*PHONE_WIDTHS, DESKTOP):
        page.set_viewport_size({"width": width, "height": height})
        _open(page, path)
        field = page.locator(_TEXTAREA).first
        expect(field).to_be_visible()
        where = f"{channel} at {width} px"
        got = field.evaluate(_MEASURE)
        if (width, height) == DESKTOP:
            if got["font"] != 14:
                failures.append(f"{where}: the desktop size changed {got}")
            continue
        failures += _phone_failures(got, where)

    # Touch is switched on in this same tab: the login lives in its sessionStorage.
    cdp = page.context.new_cdp_session(page)
    try:
        page.set_viewport_size({"width": SIDEWAYS[0], "height": SIDEWAYS[1]})
        cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 5})
        _open(page, path)
        assert page.evaluate("() => matchMedia('(pointer: coarse)').matches")
        field = page.locator(_TEXTAREA).first
        expect(field).to_be_visible()
        where = f"{channel} on touch at {SIDEWAYS[0]} px"
        failures += _phone_failures(field.evaluate(_MEASURE), where)
    finally:
        cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": False})
        cdp.detach()
    assert not failures, "\n".join(failures)
