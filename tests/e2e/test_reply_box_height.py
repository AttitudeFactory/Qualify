"""m-25414414: on a phone «Enviar» stays above the bottom bar however long the text is.

The messages and the reply box are one column (`.q-chat-talk`): the messages give up the
height the box gains. «Enviar» must also fall inside `main.q-panel`, which clips what it
scrolls, and take the tap at its edges.

Seeded by `chat_fixtures.seed_chats` (`chats_page`); nothing reaches Meta or R2 and
nothing is sent: no test taps «Enviar».
"""

from __future__ import annotations

import uuid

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


#: «Enviar» whole: inside the page panel, under the pinned top line, above the bottom bar,
#: and it takes the tap at its four corners (inset past the rounded corner) and centre.
_SEND_UNDER_THE_SHEET = """
() => {
  const send = document.querySelector('.q-chat-thread .q-reply-send');
  const rect = (sel) => document.querySelector(sel).getBoundingClientRect();
  const r = send.getBoundingClientRect();
  const panel = rect('main.q-panel'), bar = rect('.q-bottom-bar');
  const head = rect('.q-chat-head__top');
  const top = Math.max(panel.top, head.top <= panel.top + 1 ? head.bottom : 0, 0);
  const bottom = Math.min(panel.bottom, bar.height ? bar.top : innerHeight, innerHeight);
  const xs = [r.left + 8, r.right - 8], ys = [r.top + 8, r.bottom - 8];
  const points = [...xs.flatMap((x) => ys.map((y) => [x, y])),
    [r.left + r.width / 2, r.top + r.height / 2]];
  return {
    visible: Math.max(0, Math.min(r.bottom, bottom) - Math.max(r.top, top)) / r.height,
    hits: points.filter(([x, y]) => send.contains(document.elementFromPoint(x, y))).length,
  };
}
"""
SUGGESTED = "\n".join(f"Línea {n} del pedido" for n in range(1, 10))


def _sheet(page, *, open_: bool) -> None:  # noqa: ANN001
    strip = page.locator(".q-assist-peek")
    if strip.get_attribute("aria-expanded") != ("true" if open_ else "false"):
        strip.click()
    expect(strip).to_have_attribute("aria-expanded", "true" if open_ else "false")
    page.wait_for_timeout(600)


def _suggest(tenant_id: uuid.UUID, thread_id: str) -> None:
    """A suggestion left pending, as «Sugerir respuesta» would (no model is called)."""
    from qualify_api.conversations.drafts import PostgresDraftRepository, new_draft
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import text

    with tenant_session(tenant_id) as session:
        message_id = session.execute(
            text(
                "SELECT id FROM messages WHERE thread_id = :thread AND direction = 'inbound' "
                "ORDER BY posted_at DESC LIMIT 1"
            ),
            {"thread": thread_id},
        ).scalar_one()
    PostgresDraftRepository().create(
        new_draft(
            tenant_id=tenant_id,
            thread_id=uuid.UUID(thread_id),
            message_id=message_id,
            generator_version="e2e",
            generated_text=SUGGESTED,
            gate_reason="e2e",
        )
    )


def test_send_stays_in_view_with_the_suggestions_sheet(chats_page) -> None:  # noqa: ANN001
    """m-25418728: the open sheet takes the foot of the screen; the reply box sticks above
    it, with a long reply written and no field focused."""
    page = chats_page
    ids = page._qualify_e2e_chats
    failures: list[str] = []

    def check(where: str) -> None:
        found = page.evaluate(_SEND_UNDER_THE_SHEET)
        if found["visible"] < 0.99 or found["hits"] != 5:
            failures.append(f"{where}: «Enviar» is not fully visible {found}")

    for width, height in ((360, 740), (390, 844)):
        page.set_viewport_size({"width": width, "height": height})
        _open(page, _instagram(ids, "instagram_open"))
        _sheet(page, open_=False)
        _write(page, 9)
        _sheet(page, open_=True)
        check(f"{width}x{height}, sheet open")
        page.locator(".q-chat-thread .q-reply-row textarea").focus()  # keyboard up
        composer = page.locator(".q-chat-thread .q-wa-composer")
        assert composer.evaluate("el => getComputedStyle(el).position") != "sticky"
        page.locator(".q-chat-thread .q-reply-row textarea").blur()
        _sheet(page, open_=False)
        page.locator(".q-chat-thread .q-reply-row textarea").fill("")
    assert not failures, "\n".join(failures)


def _wait_no_pending_draft(page, thread_id: str) -> None:  # noqa: ANN001
    """«Descartar» records the verdict in the background, after the label is gone."""
    from qualify_api.conversations.drafts import PostgresDraftRepository

    for _ in range(100):
        if not PostgresDraftRepository().list_pending(
            tenant_id=page._qualify_e2e_tenant_id, thread_id=uuid.UUID(thread_id)
        ):
            return
        page.wait_for_timeout(200)
    raise AssertionError("the discarded suggestion is still pending")


@pytest.mark.browser_context_args(has_touch=True, is_mobile=True)
def test_send_is_in_view_after_using_a_suggestion(chats_page) -> None:  # noqa: ANN001
    """m-25418728: «Usar esta respuesta» on a phone leaves «Enviar» in view, without the
    keyboard, with the label above the nine lines it filled."""
    page = chats_page
    ids = page._qualify_e2e_chats
    failures: list[str] = []

    def check(where: str) -> None:
        page.wait_for_timeout(600)
        found = page.evaluate(_SEND_UNDER_THE_SHEET)
        if found["visible"] < 0.99 or found["hits"] != 5:
            failures.append(f"{where}: «Enviar» is not fully visible {found}")

    for width, height in ((375, 553), (390, 844)):
        page.set_viewport_size({"width": width, "height": height})
        _suggest(page._qualify_e2e_tenant_id, ids["instagram_open"])
        _open(page, _instagram(ids, "instagram_closed"))
        _open(page, _instagram(ids, "instagram_open"))
        _sheet(page, open_=True)
        page.get_by_role("button", name="Usar esta respuesta").click()
        chip = page.locator(".q-chat-thread .q-conv-suggest")
        expect(chip).to_be_visible()
        field = page.locator(".q-chat-thread .q-reply-row textarea")
        expect(field).to_have_value(SUGGESTED)
        expect(field).not_to_be_focused()  # a finger gets no keyboard
        check(f"{width}x{height} right after «Usar»")
        for open_ in (True, False):
            _sheet(page, open_=open_)
            check(f"{width}x{height} after «Usar», sheet {'open' if open_ else 'folded'}")
        chip.get_by_role("button", name="Descartar").click()
        expect(chip).to_have_count(0)
        _wait_no_pending_draft(page, ids["instagram_open"])
    assert not failures, "\n".join(failures)


#: Counts the clicks that reach «Enviar» and stops them there: nothing is sent.
_COUNT_SEND_CLICKS = """
() => {
  window.__sendClicks = 0;
  window.addEventListener('click', (event) => {
    if (!event.target.closest('.q-reply-send')) return;
    event.stopImmediatePropagation();
    event.preventDefault();
    window.__sendClicks += 1;
  }, true);
}
"""


def test_a_press_on_send_is_not_lost_as_the_field_blurs(chats_page) -> None:  # noqa: ANN001
    """m-25418728: with the sheet folded, the press that takes the focus off the field must
    find «Enviar» still there on release."""
    page = chats_page
    ids = page._qualify_e2e_chats
    page.set_viewport_size({"width": 390, "height": 844})
    _open(page, _instagram(ids, "instagram_open"))
    _sheet(page, open_=False)
    field = page.locator(".q-chat-thread .q-reply-row textarea")
    field.click()
    field.fill("\n".join(f"Línea {n}" for n in range(1, 10)))
    page.wait_for_timeout(600)
    page.evaluate(
        "() => { const p = document.querySelector('main.q-panel'); p.scrollTop = p.scrollHeight; }"
    )
    page.wait_for_timeout(300)
    expect(field).to_be_focused()
    page.evaluate(_COUNT_SEND_CLICKS)
    box = page.locator(".q-chat-thread .q-reply-send").bounding_box()
    assert box is not None
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.down()
    page.wait_for_timeout(200)
    page.mouse.up()
    assert page.evaluate("window.__sendClicks") == 1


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
