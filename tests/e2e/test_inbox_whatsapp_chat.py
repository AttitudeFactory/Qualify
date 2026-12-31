"""m-25029798 (BU-A11, first part): a WhatsApp chat tapped in «Por responder» opens where
an Instagram chat opens — beside the single list on a desk, the whole screen with
«‹ Por responder» on a phone — and the list comes back with its filter, channel and
scroll.

Seeded by `chat_fixtures.seed_chats` (`chats_page`); nothing reaches Meta or R2 and
nothing is sent: no test taps «Enviar», «Pedido listo» or «Sí, ya pagó».

`test_capture_whatsapp_in_inbox` only takes screenshots (360 px and 1280 px, light and
dark); it runs when `QUALIFY_E2E_SHOTS` names a directory.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest

from .chat_fixtures import seed_more_whatsapp_chats
from .conftest import _open_business, expect

pytestmark = pytest.mark.e2e

PHONE = {"width": 360, "height": 780}
DESKTOP = {"width": 1280, "height": 800}
MORE = "Más acciones de este chat"
BACK = "Por responder"

#: Where the owner is: the visible «‹ Por responder» buttons, the lit menu entries, the
#: page's title and the address.
_WHERE = """
() => {
  const shown = (el) => {
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden';
  };
  const backs = [...document.querySelectorAll('button')]
    .filter((b) => shown(b) && b.textContent.trim() === 'Por responder'
      && b.querySelector('svg.lucide-chevron-left'));
  // A menu entry's count ("14", "99+") loads late, before (phone) or after (desk) its label.
  const lit = [...document.querySelectorAll('[aria-current="page"]')]
    .filter(shown).map((el) => el.textContent.replace(/^[0-9]+[+]?|[0-9]+[+]?$/g, '').trim());
  const h1 = document.querySelector('h1');
  return {
    url: location.pathname + location.search,
    backs: backs.length,
    lit,
    title: h1 ? h1.textContent.trim() : '',
    whatsappFilters: !!document.querySelector('[aria-label="Filtrar chats"]'),
    overflow: document.documentElement.scrollWidth > window.innerWidth,
  };
}
"""


#: U4: what must fit in a 1280×800 window with a chat open (each fully inside it).
_FIT = """
() => {
  const inside = (el) => {
    if (!el) return false;
    const r = el.getBoundingClientRect();
    return r.height > 0 && r.top >= 0 && r.bottom <= window.innerHeight;
  };
  const byText = (sel, text) => [...document.querySelectorAll(sel)]
    .find((el) => el.textContent.trim().startsWith(text));
  return {
    strip: inside(byText('.q-chat-thread button', 'Pedido')),
    takeOver: inside(byText('.q-chat-thread button', 'Tomar el control')),
    box: inside(document.querySelector('.q-chat-thread .q-wa-composer')),
  };
}
"""
#: m-25029798: the wide open chat — header and messages heights, the messages' share of
#: the window, whether the reply box is fully inside it, whether the page scrolls (down or
#: sideways) and whether the text box and «Enviar» are whole, in the window, uncovered.
_ROOM = """
() => {
  const r = (sel) => {
    const el = document.querySelector(sel);
    return el ? el.getBoundingClientRect() : null;
  };
  const head = r('.q-chat-thread .q-chat-head');
  const msgs = r('.q-chat-thread .q-chat-scroll');
  const box = r('.q-chat-thread .q-wa-composer');
  const panel = document.querySelector('main.q-panel');
  const vh = window.innerHeight;
  const whole = (sel) => {
    const el = document.querySelector(sel);
    if (!el) return false;
    const b = el.getBoundingClientRect();
    const hit = document.elementFromPoint(b.x + b.width / 2, b.y + b.height / 2);
    return b.height >= 44 && b.top >= 0 && b.bottom <= vh && b.right <= window.innerWidth
      && !!hit && el.contains(hit);
  };
  return {
    vh,
    header: head ? Math.round(head.height) : null,
    messages: msgs ? Math.round(msgs.height) : null,
    share: msgs ? Math.round((msgs.height / vh) * 100) : null,
    boxVisible: !!box && box.top >= 0 && box.bottom <= vh,
    pageScrolls: panel.scrollHeight > panel.clientHeight + 2,
    sideways: panel.scrollWidth - panel.clientWidth,
    send: whole('.q-chat-thread .q-reply-send'),
    field: whole('.q-chat-thread .q-reply-field'),
  };
}
"""
#: 1280×860 is just over the height where the page header gives up its subtitle (850 px).
#: m-25453527: 1280×720 and 1366×660 are the short laptop windows that scrolled the page.
WIDE = [(1280, 720), (1366, 660), (1280, 800), (1280, 860), (1512, 664), (1024, 768)]
#: m-25453527: one size just above each height limit of the short-window rules (660, 760,
#: 860 from 1440 wide, 930 under 1280), so a limit set too low scrolls here; 1440×851 is
#: the first height that shows the page's subtitle again, still inside its limit.
JUST_ABOVE = [(1366, 661), (1280, 761), (1440, 851), (1440, 861), (1024, 931)]


def _origin(page) -> str:  # noqa: ANN001
    match = re.match(r"https?://[^/]+", page.url)
    assert match is not None
    return match[0]


def _list(page, query: str = "") -> None:  # noqa: ANN001
    page.goto(_origin(page) + "/responder?tab=mensajes" + query)
    expect(page.locator(".q-conv-list .q-conv-row").first).to_be_visible(timeout=60_000)


def _row(page, name: str):  # noqa: ANN001, ANN202
    return page.locator(".q-conv-list .q-conv-row").filter(has_text=name).first


def _thread_ready(page) -> None:  # noqa: ANN001
    expect(page.locator(".q-chat-thread .q-chat-msg").first).to_be_visible(timeout=60_000)
    page.wait_for_timeout(400)


def _menu_pick(page, head, name: str, *, click: bool = True) -> None:  # noqa: ANN001
    """Open «⋯» until it offers `name` (the act and the refreshes after it redraw the
    header meanwhile), then tap it."""
    for _ in range(10):
        if page.get_by_role("menu").count() == 0:
            head.get_by_role("button", name=MORE).click()
        item = page.get_by_role("menuitem", name=name, exact=True)
        try:
            expect(item).to_be_enabled(timeout=2_000)
            if click:
                item.click(timeout=2_000)
            return
        except AssertionError:
            page.keyboard.press("Escape")
            page.wait_for_timeout(700)
        except Exception:  # noqa: BLE001 — a redraw detached it: try again
            page.keyboard.press("Escape")
            page.wait_for_timeout(700)
    raise AssertionError(f"«⋯» never offered {name}")


def _panel_scroll(page) -> int:  # noqa: ANN001
    return int(page.evaluate("() => document.querySelector('main.q-panel')?.scrollTop || 0"))


@pytest.mark.skipif(not os.environ.get("QUALIFY_E2E_SHOTS"), reason="QUALIFY_E2E_SHOTS not set")
def test_capture_whatsapp_in_inbox(chats_page) -> None:  # noqa: ANN001
    page = chats_page
    out = Path(os.environ["QUALIFY_E2E_SHOTS"])
    out.mkdir(parents=True, exist_ok=True)
    label = os.environ.get("QUALIFY_E2E_SHOTS_LABEL", "shot")
    report: dict[str, object] = {}
    for scheme in ("light", "dark"):
        page.emulate_media(color_scheme=scheme)
        page.evaluate(f"localStorage.setItem('theme', '{scheme}')")
        sizes = [("360", PHONE)] + [(f"{w}x{h}", {"width": w, "height": h}) for w, h in WIDE]
        for size_name, size in sizes:
            page.set_viewport_size(size)
            _list(page, "&filtro=todos")
            page.wait_for_timeout(600)
            key = f"{label}-list-{size_name}-{scheme}"
            page.screenshot(path=str(out / f"{key}.png"))
            report[key] = page.evaluate(_WHERE)
            for chat, name in (("whatsapp", "Laura Gómez"), ("instagram", "Camila Ríos")):
                _list(page, "&filtro=todos")  # a phone hides the list behind an open chat
                _row(page, name).click()
                _thread_ready(page)
                page.evaluate("() => { document.querySelector('main.q-panel').scrollTop = 0; }")
                page.wait_for_timeout(300)
                key = f"{label}-{chat}-open-{size_name}-{scheme}"
                page.screenshot(path=str(out / f"{key}.png"))
                report[key] = {
                    **page.evaluate(_WHERE),
                    "fit": page.evaluate(_FIT),
                    "room": page.evaluate(_ROOM),
                }
            # m-25027373: `/whatsapp` lands on the number's card in «Tus redes».
            page.goto(_origin(page) + "/whatsapp")
            expect(page.get_by_text("Más detalles").first).to_be_visible(timeout=60_000)
            page.wait_for_timeout(600)
            page.screenshot(path=str(out / f"{label}-whatsapp-tab-{size_name}-{scheme}.png"))
    (out / f"{label}-where.json").write_text(json.dumps(report, indent=1), encoding="utf-8")


def test_the_wide_open_chat_gives_the_messages_the_room(chats_page) -> None:  # noqa: ANN001
    """m-25029798: on a wide screen the open chat (either channel) fills the window below
    the tabs: a compact header (≤ about 7rem, no back row: the list is beside it), the
    messages take what is left (never under 12rem) and the reply box rests inside the
    window without scrolling the page. m-25453527: that holds on short laptop windows
    too, with the text box and «Enviar» whole."""
    page = chats_page
    for width, height in WIDE + JUST_ABOVE:
        page.set_viewport_size({"width": width, "height": height})
        _list(page, "&filtro=todos")
        for name in ("Laura Gómez", "Camila Ríos"):
            _row(page, name).click()
            # The chat open before stays on screen until this one answers, and its
            # messages would satisfy `_thread_ready`: wait for THIS chat's header first.
            head = page.locator(".q-chat-thread .q-chat-head")
            expect(head.get_by_role("heading", name=name)).to_be_visible(timeout=60_000)
            _thread_ready(page)
            page.evaluate("() => { document.querySelector('main.q-panel').scrollTop = 0; }")
            page.wait_for_timeout(300)
            room = page.evaluate(_ROOM)
            where = page.evaluate(_WHERE)
            assert where["backs"] == 0, (width, height, name, where)
            if width >= 1280:  # at 1024 the line under the name wraps
                assert room["header"] <= 7.5 * 16, (width, height, name, room)
            assert room["messages"] >= 12 * 16 - 2, (width, height, name, room)
            assert room["boxVisible"] and not room["pageScrolls"], (width, height, name, room)
            assert room["send"] and room["field"], (width, height, name, room)
            assert room["sideways"] <= 0, (width, height, name, room)
            print("ROOM", width, height, name, room)
        expect(page.get_by_text("Quién te espera")).to_have_count(0)
    # m-25453527: lower than anything fits, the page scrolls and the reply box stays at the
    # foot of the window
    page.set_viewport_size({"width": 1366, "height": 560})
    _list(page, "&filtro=todos")
    _row(page, "Laura Gómez").click()
    _thread_ready(page)
    page.evaluate("() => { document.querySelector('main.q-panel').scrollTop = 0; }")
    page.wait_for_timeout(300)
    room = page.evaluate(_ROOM)
    assert room["pageScrolls"] and room["send"] and room["field"], room
    # The order card unfolded is taller than the window allows: the chat grows (the page
    # scrolls) and the reply box stays inside the chat's card, never spilling out of it.
    page.set_viewport_size(DESKTOP)
    # Under 1440 px the Instagram chat left open hides the list behind «Qualify te
    # sugiere» (m-25249767, design-system §11.12-d): go back to it as the owner does.
    head = page.locator(".q-chat-thread .q-chat-head")
    head.get_by_role("button", name="Volver a Por responder").click()
    expect(page.locator(".q-conv-list")).to_be_visible()
    _row(page, "Laura Gómez").click()
    _thread_ready(page)
    page.get_by_role("button", name=re.compile(r"^Pedido · 3 productos")).click()
    expect(page.get_by_role("button", name="Pedido listo")).to_be_visible()
    page.wait_for_timeout(300)
    inside = page.evaluate(
        "() => { const t = document.querySelector('.q-chat-thread').getBoundingClientRect();"
        " const b = document.querySelector('.q-chat-thread .q-wa-composer')"
        ".getBoundingClientRect(); return b.bottom <= t.bottom + 1; }"
    )
    assert inside
    # «✕ Volver a Por responder» (the desk's way back): the list as it was, the figures again.
    close = page.locator(".q-chat-head").first.get_by_role("button", name="Volver a Por responder")
    expect(close).to_be_visible()
    box = close.bounding_box()
    assert box is not None and box["height"] >= 44 and box["width"] >= 44, box
    close.click()
    expect(page.locator(".q-chat-thread")).to_have_count(0)
    expect(page.get_by_text("Quién te espera")).to_be_visible()


#: The reply tools' row: how many lines they take and how much is off to the side.
_TOOLS = """
() => {
  const row = document.querySelector('.q-chat-thread .q-reply-tools');
  const tools = [...row.querySelectorAll('.q-reply-tool')];
  return {
    count: tools.length,
    lines: new Set(tools.map((el) => Math.round(el.getBoundingClientRect().top))).size,
    aside: row.scrollWidth - row.clientWidth,
  };
}
"""
#: The focused control if it is in the tools' row: its name, and whether it is whole and
#: clear of the 2rem fade at the row's edge.
_FOCUSED_TOOL = """
() => {
  const row = document.querySelector('.q-chat-thread .q-reply-tools');
  const el = document.activeElement;
  if (!el || !row.contains(el)) return null;
  const box = row.getBoundingClientRect();
  const item = el.getBoundingClientRect();
  return {
    name: el.getAttribute('aria-label') || el.textContent.trim(),
    clear: item.left >= box.left - 1 && item.right <= box.right - 32 + 1,
  };
}
"""


def test_a_short_window_keeps_the_reply_tools_in_one_row(chats_page) -> None:  # noqa: ANN001
    """m-25453527: on a short window the tools take one row that scrolls sideways; Tab
    reaches every one, in sight and clear of the fade. A list with nothing below has no
    fade of its own."""
    page = chats_page
    page.set_viewport_size({"width": 1366, "height": 660})
    _list(page, "&filtro=todos")  # two chats: nothing below the fold, no fade
    assert not page.evaluate(
        "() => document.getElementById('q-inbox-list').hasAttribute('data-more')"
    )
    _row(page, "Camila Ríos").click()
    _thread_ready(page)
    seen = page.evaluate(_TOOLS)
    assert seen["count"] > 3 and seen["lines"] == 1 and seen["aside"] > 0, seen
    page.locator(".q-chat-thread .q-reply-tools button").first.focus()
    reached: list[dict] = []
    while (focused := page.evaluate(_FOCUSED_TOOL)) is not None and len(reached) < 20:
        reached.append(focused)
        page.keyboard.press("Tab")
        page.wait_for_timeout(100)
    assert all(tool["clear"] for tool in reached), reached
    assert reached[-1]["name"] == "Enviar un corazón", reached


#: The list beside the open chat: its rows' box, how much they hold, and the chat's foot.
_LONG_LIST = """
() => {
  const rows = document.querySelector('.q-wa-scroll--list');
  const panel = document.querySelector('main.q-panel');
  const foot = (el) => el.getBoundingClientRect().bottom;
  return {
    hidden: rows.scrollHeight - rows.clientHeight,
    gap: Math.round(foot(document.querySelector('.q-chat-thread')) - foot(rows)),
    pageScroll: panel.scrollHeight - panel.clientHeight,
  };
}
"""


#: The open chat's row in the list: whether it is whole inside the list, how far the list is
#: scrolled and how much is left below, the fade, and the page's own scroll.
_SELECTED = """
() => {
  const list = document.getElementById('q-inbox-list');
  const panel = document.querySelector('main.q-panel');
  const row = list.querySelector('[aria-current="true"]');
  const box = list.getBoundingClientRect();
  const item = row && row.getBoundingClientRect();
  return {
    name: row ? row.textContent : '',
    shown: !!item && item.top >= box.top - 1 && item.bottom <= box.bottom + 1,
    top: Math.round(list.scrollTop),
    below: Math.round(list.scrollHeight - list.clientHeight - list.scrollTop),
    fade: list.hasAttribute('data-more') && getComputedStyle(list).maskImage !== 'none',
    page: panel.scrollTop,
  };
}
"""


def _selected(page, name: str) -> dict:  # noqa: ANN001
    """What `_SELECTED` sees once the open chat's row is `name`'s and the layout rested."""
    expect(page.locator('#q-inbox-list [aria-current="true"]')).to_contain_text(
        name, timeout=60_000
    )
    _thread_ready(page)
    return page.evaluate(_SELECTED)


def _list_to(page, where: str) -> None:  # noqa: ANN001
    """The owner scrolls the list (`where` is JS for the new `scrollTop`)."""
    page.evaluate(
        f"() => {{ const l = document.getElementById('q-inbox-list'); l.scrollTop = {where}; }}"
    )
    page.wait_for_timeout(300)


def test_the_open_chat_shows_its_row_in_a_long_list(chats_page) -> None:  # noqa: ANN001
    """m-25453527: the list alone scrolls to the open chat's row (by address, keyboard or
    after a resize), leaves an owner who scrolled away where they are, fades its foot while
    there are more chats and gives back its place when the chat closes."""
    page = chats_page
    ids = page._qualify_e2e_chats
    more = seed_more_whatsapp_chats(page._qualify_e2e_tenant_id, ids["whatsapp_connection"], 20)
    page.set_viewport_size({"width": 1366, "height": 660})
    # by its address: a chat far down the list
    _list(
        page,
        f"&filtro=todos&cuenta={ids['whatsapp_connection']}&chat={more[15]}",
    )
    seen = _selected(page, "Cliente 16")
    assert seen["shown"] and seen["top"] > 0 and seen["page"] == 0, seen
    assert seen["below"] > 1 and seen["fade"], seen
    # to the end: no fade; back to the top: the fade again
    _list_to(page, "l.scrollHeight")
    end = page.evaluate(_SELECTED)
    assert end["below"] <= 1 and not end["fade"], end
    _list_to(page, "0")
    away = page.evaluate(_SELECTED)
    assert away["fade"] and not away["shown"], away
    # the owner's place is theirs: through a resize and the 15 s refresh
    page.set_viewport_size({"width": 1366, "height": 720})
    page.wait_for_timeout(16_000)
    assert page.evaluate(_SELECTED)["top"] == 0
    # by keyboard
    row = _row(page, "Cliente 12")
    row.focus()
    tapped_at = page.evaluate(_SELECTED)["top"]
    row.press("Enter")
    seen = _selected(page, "Cliente 12")
    assert seen["shown"] and seen["page"] == 0, seen
    # a lower window: the row that was in sight stays in sight
    page.set_viewport_size({"width": 1366, "height": 660})
    page.wait_for_timeout(400)
    seen = page.evaluate(_SELECTED)
    assert seen["shown"] and seen["page"] == 0, seen
    # closing gives the list its place back (where it was at the tap)
    close = page.locator(".q-chat-head").first.get_by_role("button", name="Volver a Por responder")
    at = "(y) => Math.round(document.getElementById('q-inbox-list').scrollTop) === y"
    assert tapped_at > 0
    _list_to(page, "0")  # somewhere else, so that coming back is seen
    close.click()
    expect(page.locator(".q-chat-thread")).to_have_count(0)
    page.wait_for_function(at, arg=tapped_at)
    _list_to(page, "200")
    page.evaluate("() => document.querySelector('#q-inbox-list [data-opens-chat]').click()")
    seen = _selected(page, "Laura Gómez")
    assert seen["shown"] and seen["top"] < 200, seen
    close.click()
    expect(page.locator(".q-chat-thread")).to_have_count(0)
    page.wait_for_function(at, arg=200)


#: The messages' floor, and whether the newest one ends inside its box, above the reply box.
_FLOOR = "() => getComputedStyle(document.querySelector('.q-chat-thread .q-chat-scroll')).minHeight"
_NEWEST_IN_SIGHT = """
() => {
  const thread = document.querySelector('.q-chat-thread');
  const box = thread.querySelector('.q-chat-scroll').getBoundingClientRect();
  const reply = thread.querySelector('.q-wa-composer').getBoundingClientRect();
  const newest = Math.max(
    ...[...thread.querySelectorAll('.q-chat-msg')].map((el) => el.getBoundingClientRect().bottom));
  return newest <= Math.min(box.bottom, reply.top) + 1;
}
"""


def test_the_buttons_editor_takes_the_messages_room(chats_page) -> None:  # noqa: ANN001
    """m-25453527: «Botones» open (WhatsApp marks the tool pressed, Instagram expanded):
    when the window runs out the messages give their room, down to 5.5rem, instead of the
    page scrolling, with the newest one still above the reply box. «Mensajes guardados»
    opens a popover and takes none. 1280×800 is above the short-window limits, where
    Instagram fits only with «Qualify te sugiere» closed."""
    page = chats_page
    for width, height in ((1366, 660), (1280, 720), (1280, 800)):
        page.set_viewport_size({"width": width, "height": height})
        for name in ("Laura Gómez", "Camila Ríos"):
            _list(page, "&filtro=todos")
            _row(page, name).click()
            head = page.locator(".q-chat-thread .q-chat-head")
            expect(head.get_by_role("heading", name=name)).to_be_visible(timeout=60_000)
            _thread_ready(page)
            if height == 800 and name == "Camila Ríos":
                page.locator(".q-assist-close").first.click()
                expect(page.locator(".q-assist")).to_have_attribute("data-open", "false")
            tools = page.locator(".q-chat-thread .q-reply-tools")
            if name == "Camila Ríos":
                tools.get_by_role("button", name="Mensajes guardados").click()
                expect(page.get_by_role("dialog")).to_be_visible()
                assert page.evaluate(_FLOOR) == "192px", (width, height, name)
                page.keyboard.press("Escape")
                expect(page.get_by_role("dialog")).to_have_count(0)
            buttons = tools.get_by_role("button", name="Botones")
            buttons.click()
            page.wait_for_function(f"() => ({_FLOOR})() === '88px'")
            page.evaluate("() => { document.querySelector('main.q-panel').scrollTop = 0; }")
            page.wait_for_timeout(500)
            room = page.evaluate(_ROOM)
            assert not room["pageScrolls"], (width, height, name, room)
            assert room["send"] and room["field"], (width, height, name, room)
            assert page.evaluate(_NEWEST_IN_SIGHT), (width, height, name, room)
            buttons.click()  # closed again: the floor comes back
            page.wait_for_function(f"() => ({_FLOOR})() === '192px'")


def test_a_long_list_scrolls_inside_beside_the_open_chat(chats_page) -> None:  # noqa: ANN001
    """m-25453527: the rows scroll in their own box, which reaches the chat's foot on a
    tall window too, and the page does not scroll."""
    page = chats_page
    seed_more_whatsapp_chats(
        page._qualify_e2e_tenant_id, page._qualify_e2e_chats["whatsapp_connection"], 20
    )
    # 1600 px tall: past the height where the list's own `max-height: 70vh` cut the rows short
    for width, height in ((1280, 800), (1600, 1600)):
        page.set_viewport_size({"width": width, "height": height})
        _list(page, "&filtro=todos")
        _row(page, "Laura Gómez").click()
        _thread_ready(page)
        seen = page.evaluate(_LONG_LIST)
        assert seen["hidden"] > 100, (width, height, seen)
        assert 0 <= seen["gap"] <= 16, (width, height, seen)
        assert seen["pageScroll"] <= 2, (width, height, seen)


def test_a_whatsapp_row_opens_beside_the_list(chats_page) -> None:  # noqa: ANN001
    """Desk: the chat opens at the right of the list, at a «Por responder» address of the
    same shape as Instagram's, with one «‹ Por responder» and «Por responder» lit; every
    thing the chat did on its own screen is there."""
    page = chats_page
    ids = page._qualify_e2e_chats
    page.set_viewport_size(DESKTOP)
    _list(page, "&filtro=todos")
    _row(page, "Laura Gómez").click()
    _thread_ready(page)
    expect(page).to_have_url(
        re.compile(
            rf"/responder\?tab=mensajes.*cuenta={ids['whatsapp_connection']}"
            rf"&chat={ids['whatsapp_open']}"
        )
    )
    where = page.evaluate(_WHERE)
    assert where["backs"] == 0, where  # the list beside it is the way back on a desk
    assert "Por responder" in where["lit"], where
    assert where["title"] == "Por responder", where
    assert not where["whatsappFilters"], where
    expect(page.locator(".q-conv-list")).to_be_visible()  # the list stays beside it
    head = page.locator(".q-chat-head").first
    expect(head.get_by_role("heading", name="Laura Gómez")).to_be_visible()
    expect(head.get_by_text("Pago por revisar")).to_be_visible()

    # «Tomar el control» / «Devolver al menú» (a state change; nothing is sent)
    page.get_by_role("button", name="Tomar el control").click()
    expect(page.get_by_role("button", name="Devolver al menú")).to_be_visible(timeout=20_000)
    page.get_by_role("button", name="Devolver al menú").click()
    expect(page.get_by_role("button", name="Tomar el control")).to_be_visible(timeout=20_000)

    # The order strip, «Pedido listo» and the payment review (the sheet only opens)
    strip = page.get_by_role("button", name=re.compile(r"^Pedido · 3 productos"))
    strip.click()
    expect(page.get_by_role("button", name="Pedido listo")).to_be_visible()
    page.get_by_role("button", name="Pago recibido").click()
    dialog = page.get_by_role("dialog")
    expect(dialog).to_be_visible()
    dialog.get_by_role("button", name="Todavía no").click()
    expect(dialog).to_have_count(0)
    expect(page.get_by_role("button", name="No lo encuentro")).to_be_visible()

    # «⋯»: Asignar · Cerrar / Reabrir · Ajustes de este canal
    head.get_by_role("button", name=MORE).click()
    expect(page.get_by_role("menuitem")).to_have_text(
        ["Asignar", "Cerrar", "Ajustes de este canal"]
    )
    page.get_by_role("menuitem", name="Cerrar").click()
    _menu_pick(page, head, "Reabrir")  # closed: «⋯» now offers «Reabrir»
    _menu_pick(page, head, "Cerrar", click=False)  # reopened
    page.keyboard.press("Escape")

    # «Botones» and the «+» rows open their panels (choosing never sends)
    page.get_by_role("button", name="Botones").click()
    expect(page.get_by_role("textbox", name="Botón 1")).to_be_visible()
    page.get_by_role("button", name="Botones").click()
    page.get_by_role("button", name="Enviar algo al cliente").click()
    menu_rows = page.get_by_role("menuitem")
    expect(menu_rows.first).to_be_visible()
    menu_rows.first.click()
    drawer = page.get_by_role("dialog")
    expect(drawer).to_be_visible(timeout=20_000)
    page.keyboard.press("Escape")
    expect(drawer).to_have_count(0)

    # The 15 s refresh keeps the draft
    field = page.locator("#wa-reply-field")
    field.fill("Ya casi sale tu pedido")
    page.wait_for_timeout(16_500)
    expect(field).to_have_value("Ya casi sale tu pedido")
    expect(page.locator(".q-conv-list")).to_be_visible()


def test_the_closed_window_chat_offers_the_approved_message(chats_page) -> None:  # noqa: ANN001
    page = chats_page
    page.set_viewport_size(DESKTOP)
    _list(page, "&filtro=cerrados")
    _row(page, "Pedro Díaz").click()
    _thread_ready(page)
    page.get_by_role("button", name="Enviar un mensaje aprobado").click()
    drawer = page.get_by_role("dialog")
    expect(drawer).to_be_visible(timeout=20_000)
    expect(page).to_have_url(re.compile(r"/responder\?.*flujo=mensaje-chat"))
    page.keyboard.press("Escape")
    expect(drawer).to_have_count(0)
    expect(page).to_have_url(re.compile(r"/responder\?tab=mensajes"))


def test_phone_full_screen_back_keeps_filter_channel_and_scroll(chats_page) -> None:  # noqa: ANN001
    """Phone: the chat takes the screen with one «‹ Por responder», the bar lights «Por
    responder»; back (the button, then the browser's «atrás») lands on the same filter,
    channel and scroll, for both channels."""
    from .chat_fixtures import seed_more_whatsapp_chats

    page = chats_page
    ids = page._qualify_e2e_chats
    fillers = seed_more_whatsapp_chats(page._qualify_e2e_tenant_id, ids["whatsapp_connection"], 14)
    page.set_viewport_size(PHONE)
    _list(page, "&filtro=todos&canal=whatsapp")
    last = _row(page, "Cliente 14")
    last.scroll_into_view_if_needed()
    page.wait_for_timeout(300)
    before = _panel_scroll(page)
    assert before > 200, before
    last.click()
    _thread_ready(page)
    expect(page).to_have_url(re.compile(rf"chat={fillers[-1]}"))
    where = page.evaluate(_WHERE)
    assert where["backs"] == 1, where
    assert "Por responder" in where["lit"], where
    expect(page.locator(".q-conv-list")).to_be_hidden()

    page.locator(".q-chat-head").first.get_by_role("button", name=BACK).click()
    expect(page.locator(".q-conv-list")).to_be_visible()
    expect(page).to_have_url(re.compile(r"filtro=todos&canal=whatsapp$"))
    page.wait_for_timeout(600)
    assert abs(_panel_scroll(page) - before) <= 4, (_panel_scroll(page), before)
    expect(_row(page, "Cliente 14")).to_be_in_viewport()
    chips = page.get_by_role("group", name="Qué chats ver")
    expect(chips.get_by_role("button", name=re.compile("^Abiertos"))).to_have_attribute(
        "aria-pressed", "true"
    )

    # The browser's «atrás» from a chat does the same.
    _row(page, "Cliente 14").click()
    _thread_ready(page)
    page.go_back()
    expect(page.locator(".q-conv-list")).to_be_visible()
    page.wait_for_timeout(800)
    assert abs(_panel_scroll(page) - before) <= 4, (_panel_scroll(page), before)

    # Instagram keeps the scroll too (its row is on the «Abiertos» list of every channel).
    _list(page, "&filtro=todos")
    cami = _row(page, "Camila Ríos")
    cami.scroll_into_view_if_needed()
    page.wait_for_timeout(300)
    before, row_y = _panel_scroll(page), cami.bounding_box()["y"]
    assert before > 100, before
    cami.click()
    _thread_ready(page)
    page.locator(".q-chat-head").first.get_by_role("button", name=BACK).click()
    expect(page.locator(".q-conv-list")).to_be_visible()
    page.wait_for_timeout(600)
    assert abs(_panel_scroll(page) - before) <= 4, (_panel_scroll(page), before)
    assert abs(cami.bounding_box()["y"] - row_y) <= 4  # the same row, at the same place


def test_old_whatsapp_chat_addresses_land_in_por_responder(chats_page) -> None:  # noqa: ANN001
    page = chats_page
    ids = page._qualify_e2e_chats
    page.set_viewport_size(DESKTOP)
    base = f"/whatsapp?tab=chats&cuenta={ids['whatsapp_connection']}&chat={ids['whatsapp_open']}"
    for old in (base, base + "&filtro=por-responder&desde=por-responder"):
        page.goto(_origin(page) + old)
        _thread_ready(page)
        expect(page).to_have_url(
            re.compile(
                rf"/responder\?tab=mensajes&cuenta={ids['whatsapp_connection']}"
                rf"&chat={ids['whatsapp_open']}$"
            )
        )
        expect(page.locator(".q-chat-head").first.get_by_role("heading")).to_have_text(
            "Laura Gómez"
        )
    # Nothing else lands in «Por responder» (no loop): «Tu número»'s old addresses go to
    # «Tus redes» / «Ajustes de chats» (m-25027373), the settings stay.
    for stays in ("/whatsapp", "/whatsapp?tab=numero&sub=qr", "/chats/ajustes/whatsapp"):
        page.goto(_origin(page) + stays)
        page.wait_for_timeout(2_000)
        assert "/responder" not in page.url, (stays, page.url)
    # m-25029799: WhatsApp's own list is gone — its address lands on the single list.
    page.goto(_origin(page) + "/whatsapp?tab=chats&filtro=todos")
    expect(page).to_have_url(re.compile(r"/responder\?tab=mensajes&filtro=todos&canal=whatsapp$"))
    _row(page, "Laura Gómez").click()
    _thread_ready(page)
    expect(page).to_have_url(re.compile(rf"/responder\?.*chat={ids['whatsapp_open']}"))


def test_a_chat_of_another_business_never_opens(chats_page, app_server, context) -> None:  # noqa: ANN001
    from .chat_fixtures import seed_chats

    page = chats_page
    mine = page._qualify_e2e_chats
    other = _open_business(app_server, context, scopes=None)
    theirs = seed_chats(other._qualify_e2e_tenant_id, other._qualify_e2e_user_id)
    other.close()
    page.set_viewport_size(DESKTOP)
    cases = [
        # their number and their chat
        f"/responder?tab=mensajes&cuenta={theirs['whatsapp_connection']}"
        f"&chat={theirs['whatsapp_open']}",
        # my number, their chat
        f"/responder?tab=mensajes&cuenta={mine['whatsapp_connection']}"
        f"&chat={theirs['whatsapp_open']}",
        # my number, my Instagram chat (not a chat of that number)
        f"/responder?tab=mensajes&cuenta={mine['whatsapp_connection']}"
        f"&chat={mine['instagram_open']}",
        # the old address with their ids
        f"/whatsapp?tab=chats&cuenta={theirs['whatsapp_connection']}"
        f"&chat={theirs['whatsapp_open']}",
    ]
    for address in cases:
        page.goto(_origin(page) + address)
        expect(page).to_have_url(re.compile(r"/responder/?\?tab=mensajes"), timeout=60_000)
        expect(page.locator(".q-wa-chats__list")).to_be_visible(timeout=60_000)
        page.wait_for_timeout(2_500)
        expect(page.locator(".q-chat-thread")).to_have_count(0)
        expect(page.locator(".q-chat-head")).to_have_count(0)
    # My own chat still opens by its address (the check is not a blanket refusal).
    page.goto(
        _origin(page) + f"/responder?tab=mensajes&cuenta={mine['whatsapp_connection']}"
        f"&chat={mine['whatsapp_open']}"
    )
    _thread_ready(page)
    expect(page.locator(".q-chat-head").first.get_by_role("heading")).to_have_text("Laura Gómez")
