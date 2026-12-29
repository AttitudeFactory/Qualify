"""m-25414414: on a phone «Enviar» stays above the bottom bar however long the text is.

The messages and the reply box are one column (`.q-chat-talk`): the messages give up the
height the box gains. «Enviar» must also fall inside `main.q-panel`, which clips what it
scrolls, and take the tap at its edges.

Seeded by `chat_fixtures.seed_chats` (`chats_page`); nothing reaches Meta or R2 and
nothing is sent: a press on «Enviar» is either stopped in the page or, in
`test_send_right_after_typing_takes_the_whole_text` (m-25420730), only queued, with no
worker to send it.
"""

from __future__ import annotations

import uuid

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


#: What a phone must show at rest: each part's box, and the panel's own scroll.
_AT_REST = """
() => {
  const rect = (sel) => {
    const r = document.querySelector(sel)?.getBoundingClientRect();
    return r && r.height ? {top: r.top, bottom: r.bottom} : null;
  };
  const list = document.querySelector('.q-chat-thread .q-chat-scroll');
  const bubbles = list.querySelectorAll('.q-chat-msg');
  const last = bubbles[bubbles.length - 1]?.getBoundingClientRect();
  const panel = document.querySelector('main.q-panel');
  return {
    scroll: panel.scrollTop,
    panel: rect('main.q-panel'),
    bar: rect('.q-bottom-bar'),
    head: rect('.q-chat-head__top'),
    list: rect('.q-chat-thread .q-chat-scroll'),
    last: last ? {top: last.top, bottom: last.bottom} : null,
    box: rect('.q-chat-thread .q-reply-box'),
    send: rect('.q-chat-thread .q-reply-send'),
  };
}
"""


@pytest.mark.parametrize(("width", "height"), [(360, 740), (390, 844)])
@pytest.mark.parametrize("channel", ["whatsapp", "instagram"])
def test_the_chat_opens_with_its_reply_box_in_view(
    chats_page,  # noqa: ANN001
    channel: str,
    width: int,
    height: int,
) -> None:
    """m-25434918: opening a chat on a phone shows the last message and the whole reply box
    (its note included) above the bottom bar, with no scroll; a long reply keeps both, and
    «Enviar» stays where it was, focused or not."""
    page = chats_page
    page.set_viewport_size({"width": width, "height": height})
    path = _whatsapp if channel == "whatsapp" else _instagram
    _open(page, path(page._qualify_e2e_chats, f"{channel}_open"))
    field = page.locator(".q-chat-thread .q-reply-row textarea")
    opened = page.evaluate(_AT_REST)
    _write(page, 9)
    written = page.evaluate(_AT_REST)
    for m in (opened, written):
        assert m["scroll"] == 0, m
        floor = min(m["panel"]["bottom"], m["bar"]["top"])
        assert m["box"]["bottom"] <= floor and m["send"]["bottom"] <= floor, m
        # the last message whole, or its end when it is taller than the list
        assert m["last"]["bottom"] <= m["list"]["bottom"] <= m["box"]["top"] + 1, m
        assert m["last"]["bottom"] - max(m["list"]["top"], m["head"]["bottom"]) >= 60, m
        assert page.evaluate(_BOXES)["send_hit"], m
    assert abs(written["send"]["top"] - opened["send"]["top"]) <= 1

    field.focus()
    page.wait_for_timeout(300)
    assert abs(page.evaluate(_AT_REST)["send"]["top"] - written["send"]["top"]) <= 1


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
    keyboard, with the label above the nine lines it filled. m-25434918: also with the text
    shortened to one word and the sheet opened again, wherever the page was scrolled."""
    page = chats_page
    ids = page._qualify_e2e_chats
    failures: list[str] = []

    def check(where: str) -> None:
        page.wait_for_timeout(600)
        found = page.evaluate(_SEND_UNDER_THE_SHEET)
        if found["visible"] < 0.99 or found["hits"] != 5:
            failures.append(f"{where}: «Enviar» is not fully visible {found}")

    for width, height in ((360, 740), (375, 553), (390, 844)):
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
        field.click()
        field.fill("Hola")
        field.blur()
        _sheet(page, open_=True)
        check(f"{width}x{height} shortened, sheet open")
        if height > 553:  # shorter than that, the page must scroll
            page.evaluate("() => { document.querySelector('main.q-panel').scrollTop = 0; }")
            check(f"{width}x{height} shortened, sheet open, page at its top")
        _sheet(page, open_=False)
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


@pytest.mark.parametrize(
    ("width", "height", "scrolls"), [(390, 844, False), (375, 553, True), (360, 400, True)]
)
@pytest.mark.parametrize("channel", ["instagram", "whatsapp"])
def test_a_press_on_send_is_not_lost_as_the_field_blurs(
    chats_page,  # noqa: ANN001
    channel: str,
    width: int,
    height: int,
    scrolls: bool,
) -> None:
    """m-25418728: with the sheet folded, the press that takes the focus off the field must
    find «Enviar» still there on release; also where the page scrolls (m-25434918)."""
    page = chats_page
    page.set_viewport_size({"width": width, "height": height})
    path = _instagram if channel == "instagram" else _whatsapp
    _open(page, path(page._qualify_e2e_chats, f"{channel}_open"))
    if channel == "instagram":
        _sheet(page, open_=False)
    field = page.locator(".q-chat-thread .q-reply-row textarea")
    field.click()
    field.fill("\n".join(f"Línea {n}" for n in range(1, 10)))
    page.wait_for_timeout(600)
    scrolled = page.evaluate(
        "() => { const p = document.querySelector('main.q-panel');"
        " p.scrollTop = p.scrollHeight; return p.scrollTop; }"
    )
    assert (scrolled > 0) is scrolls, scrolled
    page.wait_for_timeout(300)
    expect(field).to_be_focused()
    page.evaluate(_COUNT_SEND_CLICKS)
    send = page.locator(".q-chat-thread .q-reply-send")
    box = send.bounding_box()
    assert box is not None
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.wait_for_timeout(300)  # the button lifts 2px under the pointer
    hovered = send.bounding_box()
    page.mouse.down()
    page.wait_for_timeout(300)
    pressed = send.bounding_box()
    page.mouse.up()
    assert page.evaluate("window.__sendClicks") == 1
    assert hovered is not None and pressed is not None
    assert abs(pressed["y"] - hovered["y"]) <= 2


@pytest.mark.parametrize("channel", ["instagram", "whatsapp"])
def test_the_keyboard_window_has_no_empty_band(chats_page, channel: str) -> None:  # noqa: ANN001
    """m-25434918: at the height the keyboard leaves (360 × 400) the reply box ends at the
    foot of the page panel, so the rest is the messages'; «Enviar» does not move on the
    blur and nothing comes back over it."""
    page = chats_page
    page.set_viewport_size({"width": 360, "height": 400})
    path = _instagram if channel == "instagram" else _whatsapp
    _open(page, path(page._qualify_e2e_chats, f"{channel}_open"))
    field = page.locator(".q-chat-thread .q-reply-row textarea")
    for lines in (1, 9):
        field.click()
        field.fill("\n".join(["Hola"] * lines))
        page.wait_for_timeout(400)
        focused = page.evaluate(_AT_REST)
        assert focused["panel"]["bottom"] - focused["box"]["bottom"] <= 24, (lines, focused)
        if lines == 1:
            seen = focused["box"]["top"] - max(focused["head"]["bottom"], focused["list"]["top"])
            assert seen >= 48, focused
        field.blur()
        page.wait_for_timeout(400)
        left = page.evaluate(_AT_REST)
        assert abs(left["send"]["top"] - focused["send"]["top"]) <= 1, (lines, focused, left)
        assert page.evaluate(_BOXES)["send_hit"], (lines, left)


#: m-25420730: the phones and the states of the box «Enviar» is pressed in.
_PRESS_SIZES = ((375, 553), (360, 640), (390, 844))
_PRESS_CASES = ("instagram, sheet open", "instagram, sheet folded", "whatsapp")


def _channel_path(ids: dict[str, str], case: str) -> str:
    if case.startswith("instagram"):
        return _instagram(ids, "instagram_open")
    return _whatsapp(ids, "whatsapp_open")


def _write_and_keep_focus(page, case: str, text: str):  # noqa: ANN001, ANN202
    """`text` in the focused field, already in the state (the debounce is over)."""
    if case.startswith("instagram"):
        _sheet(page, open_=case.endswith("open"))
    field = page.locator(".q-chat-thread .q-reply-row textarea")
    field.click()
    field.fill(text)
    page.wait_for_timeout(600)
    send = page.locator(".q-chat-thread .q-reply-send")
    expect(send).to_be_enabled()
    send.scroll_into_view_if_needed()
    page.wait_for_timeout(300)
    expect(field).to_be_focused()
    return field


def _centre(page) -> tuple[float, float]:  # noqa: ANN001
    box = page.locator(".q-chat-thread .q-reply-send").bounding_box()
    assert box is not None
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


def _press_and_count(page, *, touch: bool) -> list[str]:  # noqa: ANN001
    """Every size and case where a press with the keyboard up did not click «Enviar»."""
    ids = page._qualify_e2e_chats
    failures: list[str] = []
    for width, height in _PRESS_SIZES:
        page.set_viewport_size({"width": width, "height": height})
        for case in _PRESS_CASES:
            _open(page, _channel_path(ids, case))
            _write_and_keep_focus(page, case, "Hola, ¿te lo aparto?")
            page.evaluate(_COUNT_SEND_CLICKS)
            x, y = _centre(page)
            if touch:
                page.touchscreen.tap(x, y)
            else:
                page.mouse.move(x, y)
                page.mouse.down()
                page.wait_for_timeout(200)
                page.mouse.up()
            page.wait_for_timeout(300)
            clicks = page.evaluate("window.__sendClicks")
            if clicks != 1:
                failures.append(f"{case} {width}x{height}: {clicks} clicks")
    return failures


def test_a_press_on_send_with_the_keyboard_up_reaches_it(chats_page) -> None:  # noqa: ANN001
    """m-25420730: the focused field folds the sheet and hides the bottom bar; the press
    must not take the focus away, or «Enviar» moves before the release."""
    failures = _press_and_count(chats_page, touch=False)
    assert not failures, "\n".join(failures)


@pytest.mark.browser_context_args(has_touch=True, is_mobile=True)
def test_a_tap_on_send_with_the_keyboard_up_reaches_it(chats_page) -> None:  # noqa: ANN001
    """m-25420730: the same with a finger."""
    failures = _press_and_count(chats_page, touch=True)
    assert not failures, "\n".join(failures)


_TIMES = """
() => {
  window.addEventListener('input', () => { window.__lastInput = performance.now(); }, true);
  window.addEventListener('click', () => { window.__clickAt = performance.now(); }, true);
}
"""


def _outbox(tenant_id: uuid.UUID, table: str, thread_id: str) -> dict[uuid.UUID, str]:
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import text

    query = text(f"SELECT id, payload::text FROM {table} WHERE thread_id = :thread")  # noqa: S608
    with tenant_session(tenant_id) as session:
        return dict(session.execute(query, {"thread": thread_id}).all())


@pytest.mark.parametrize("case", ["instagram, sheet open", "whatsapp"])
def test_send_right_after_typing_takes_the_whole_text(chats_page, case: str) -> None:  # noqa: ANN001
    """m-25420730: the field hands its text to the state 300 ms after the last key. A press
    sooner than that must still send all of it. The row is only queued: no worker runs."""
    page = chats_page
    ids = page._qualify_e2e_chats
    tenant_id = page._qualify_e2e_tenant_id
    instagram = case.startswith("instagram")
    table = "conversation_outbox" if instagram else "whatsapp_outbox"
    thread_id = ids["instagram_open" if instagram else "whatsapp_open"]
    page.set_viewport_size({"width": 390, "height": 844})
    _open(page, _channel_path(ids, case))
    page.evaluate(_TIMES)
    # A slow machine can take over 300 ms to press: the text must be whole all the same,
    # but only an attempt inside the debounce tests the race, so it is typed again.
    for attempt in range(1, 4):
        before = _outbox(tenant_id, table, thread_id)
        field = _write_and_keep_focus(page, case, f"Intento {attempt}: te lo aparto")
        page.keyboard.type(" para las 5")
        page.mouse.click(*_centre(page))
        queued: dict[uuid.UUID, str] = {}
        for _ in range(50):
            page.wait_for_timeout(200)
            rows = _outbox(tenant_id, table, thread_id)
            queued = {key: rows[key] for key in rows.keys() - before.keys()}
            if queued:
                break
        page.wait_for_timeout(2_000)  # a second send would be queued by now
        rows = _outbox(tenant_id, table, thread_id)
        queued = {key: rows[key] for key in rows.keys() - before.keys()}
        assert len(queued) == 1, f"queued {queued}"
        assert f"Intento {attempt}: te lo aparto para las 5" in next(iter(queued.values()))
        expect(field).to_have_value("")
        expect(field).not_to_be_focused()  # the keyboard closes on send, as before
        gap = page.evaluate("window.__clickAt - window.__lastInput")
        if gap < 300:
            return
    pytest.skip(f"this machine never pressed within the 300 ms debounce (last: {gap} ms)")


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
            # tapped first, as a person does: `fill` alone skips the scroll of the focus
            box.get_by_role("textbox", name="Botón 1").click()
            box.get_by_role("textbox", name="Botón 1").fill("Pedir")
            _check_error(page, channel)  # no text yet
            box.get_by_role("textbox", name="Botón 2").fill("Pedir")  # repeated
        else:
            if not _open_buttons(page):
                pytest.skip("quick replies are off: QUALIFY_QUICK_REPLIES=on for this case")
            box.get_by_role("textbox", name="Nuevo botón").click()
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
