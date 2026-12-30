"""«Por responder»: the tap answers in the browser, before the server does.

The connection is held on purpose (`_Link`): while it is, nothing the page shows can come
from the server. Then it is let go, or cut, and the mark must be gone in every case — a
chat that opens, one that no longer exists, a second tap, «atrás», no answer at all.

Seeded by `chat_fixtures`; nothing reaches Meta and nothing is sent.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

import pytest

from .conftest import expect
from .test_inbox_whatsapp_chat import (
    PHONE,
    _list,
    _panel_scroll,
    _row,
    _thread_ready,
)

pytestmark = pytest.mark.e2e

#: Wide enough for the list to stay beside an Instagram chat with «Qualify te sugiere» open.
WIDE = {"width": 1600, "height": 900}
GONE = "ya no está disponible"
OPENING = "Abriendo el chat…"
LATE = "No pudimos abrir el chat. Revisa tu conexión y tócalo de nuevo."


class _Link:
    """The page's event socket, with a hand on what the page sends."""

    def __init__(self, page: Any) -> None:
        self.held: list[tuple[Any, Any]] = []
        self.sent: list[str] = []
        self.holding = False
        page.route_web_socket(re.compile(r"/_event"), self._connect)

    def _connect(self, ws: Any) -> None:
        server = ws.connect_to_server()

        def on_message(message: Any) -> None:
            if self.holding:
                self.held.append((server, message))
                self.sent.append(str(message))
            else:
                server.send(message)

        ws.on_message(on_message)

    def hold(self) -> None:
        self.holding, self.held, self.sent = True, [], []

    def let_go(self) -> None:
        self.holding = False
        for server, message in self.held:
            server.send(message)
        self.held = []

    def lose(self) -> None:
        """What was sent never arrives."""
        self.holding, self.held = False, []


def _busy(page: Any) -> Any:
    return page.locator('.q-conv-list .q-conv-row[aria-busy="true"]')


def _current(page: Any) -> Any:
    return page.locator('.q-conv-list .q-conv-row[aria-current="true"]')


def _pane_loading(page: Any) -> Any:
    """The pane of a chat on its way: loading rows and no chat of any channel."""
    return page.locator(".q-wa-chats__conv:not(:has(.q-chat-thread)) .rt-Skeleton")


def _status(page: Any) -> Any:
    """What a screen reader is told: the list's one hidden region."""
    return page.locator('.q-inbox-tap-status[role="status"]')


def _notice_under(page: Any, name: str) -> Any:
    """The one notice of the list, which must be right below `name`'s row."""
    notice = page.locator(".q-conv-list .q-conv-late")
    expect(notice).to_have_count(1)
    under = _row(page, name).locator("xpath=following-sibling::*[1]")
    expect(under).to_have_class(re.compile("q-conv-late"))
    expect(notice).to_have_text(LATE)
    expect(_status(page)).to_have_text(LATE)
    return notice


def _no_notice(page: Any) -> None:
    expect(page.locator(".q-conv-late")).to_have_count(0)
    expect(_status(page)).to_have_text("")


def _marked(page: Any, name: str) -> None:
    """`name`, and only it, is on its way."""
    expect(_busy(page)).to_have_count(1, timeout=1_000)
    expect(_busy(page)).to_contain_text(name)
    expect(_busy(page)).to_have_class(re.compile("q-wa-row--active.*q-wa-row--opening"))
    expect(_current(page)).to_have_count(0)


def _settled(page: Any) -> None:
    expect(_busy(page)).to_have_count(0)
    expect(_pane_loading(page)).to_have_count(0)


@pytest.fixture(autouse=True)
def _no_uncaught_errors(page: Any):  # noqa: ANN202
    """A script of the tap that throws opens no chat: no test here may leave one behind."""
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    yield
    assert errors == []


@pytest.mark.parametrize("size", [PHONE, WIDE], ids=["phone", "desk"])
def test_opening_messages_and_tapping_logs_no_error(chats_page, size) -> None:  # noqa: ANN001
    page = chats_page
    page.set_viewport_size(size)
    _list(page, "&filtro=todos")
    # From here on: loading a screen logs React's development warnings, as on `main`.
    errors: list[str] = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    _row(page, "Laura Gómez").click()
    _thread_ready(page)
    _settled(page)
    assert errors == []


def _take_away(tenant_id: uuid.UUID, thread_id: str, elsewhere: str) -> None:
    """The chat leaves its account while its row is still on screen: from then on reading
    it finds nothing, as a deleted one (the app may not delete messages)."""
    from qualify_api.inbox.models import Thread
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import update

    with tenant_session(tenant_id) as session:
        session.execute(
            update(Thread)
            .where(Thread.id == uuid.UUID(thread_id))
            .values(connection_id=uuid.UUID(elsewhere))
        )


def test_the_tapped_chat_shows_it_is_coming_before_the_server_answers(chats_page) -> None:  # noqa: ANN001
    page = chats_page
    link = _Link(page)
    page.set_viewport_size(WIDE)
    _list(page, "&filtro=todos")

    expect(_status(page)).to_have_text("")
    link.hold()
    _row(page, "Laura Gómez").click()
    _marked(page, "Laura Gómez")
    expect(_status(page)).to_have_text(OPENING)
    expect(_pane_loading(page).first).to_be_visible(timeout=1_000)
    page.wait_for_timeout(300)
    # One message opens the chat, and it carries the scroll: no question comes first.
    # (The page's own timers may fall in between, the menu's heartbeat included: they are
    # not the tap's.)
    names = [
        name.rsplit(".", 1)[-1]
        for message in link.sent
        for name in re.findall(r'"name":"([^"]+)"', message)
    ]
    timers = {"refresh", "tick", "watch_membership"}
    assert [name for name in names if name not in timers] == ["open_row"]
    assert any('"scroll":[' in m for m in link.sent), link.sent
    link.let_go()
    _thread_ready(page)
    _settled(page)
    _no_notice(page)
    expect(_current(page)).to_have_count(1)
    expect(_current(page)).to_contain_text("Laura Gómez")

    # From one open chat to the other channel's, by keyboard: the previous chat leaves
    # the pane at once and is not «the current one» meanwhile.
    link.hold()
    _row(page, "Camila Ríos").press("Enter")
    _marked(page, "Camila Ríos")
    expect(page.locator(".q-chat-thread")).to_have_count(0)
    link.let_go()
    _thread_ready(page)
    _settled(page)
    expect(_current(page)).to_contain_text("Camila Ríos")

    # The chat already on screen, tapped again: it stays there.
    link.hold()
    _row(page, "Camila Ríos").click()
    page.wait_for_timeout(300)
    expect(_busy(page)).to_have_count(0)
    expect(page.locator(".q-chat-thread")).to_be_visible()
    link.let_go()
    page.wait_for_timeout(500)
    expect(_current(page)).to_contain_text("Camila Ríos")


#: What must not move from one open chat to the next: the list, the page's header.
_FRAME = """
() => ['.q-wa-chats__list', '.q-page-header'].map((selector) => {
  const box = document.querySelector(selector).getBoundingClientRect();
  return [selector, Math.round(box.top), Math.round(box.height)];
})
"""


@pytest.mark.parametrize(
    "size", [{"width": 1280, "height": 800}, WIDE], ids=["short-window", "desk"]
)
def test_from_one_chat_to_the_next_nothing_around_it_jumps(chats_page, size) -> None:  # noqa: ANN001
    """m-25453527: while the next chat loads, the list keeps its place and height and the
    page header its own (on a short window, without its subtitle)."""
    page = chats_page
    link = _Link(page)
    page.set_viewport_size(size)
    _list(page, "&filtro=todos")
    _row(page, "Laura Gómez").click()
    _thread_ready(page)
    before = page.evaluate(_FRAME)
    link.hold()
    _row(page, "Camila Ríos").click()
    expect(_pane_loading(page).first).to_be_visible(timeout=1_000)
    page.wait_for_timeout(300)
    assert page.evaluate(_FRAME) == before
    link.let_go()
    _thread_ready(page)
    _settled(page)


def test_the_open_whatsapp_chat_tapped_again_keeps_the_reply(chats_page) -> None:  # noqa: ANN001
    """m-25407369: the reply half written stays, and the chat is not loaded again."""
    page = chats_page
    page.set_viewport_size(WIDE)
    _list(page, "&filtro=todos")
    _row(page, "Laura Gómez").click()
    _thread_ready(page)
    reply = page.locator(".q-reply-box").get_by_role("textbox", name="Tu respuesta")
    reply.fill("Ya casi está tu pedido")
    page.wait_for_timeout(1_500)  # the state has it
    url = page.url
    page.evaluate(
        """() => {
            window.__gone = 0;
            new MutationObserver(() => {
                if (!document.querySelector('.q-chat-thread .q-chat-msg')) window.__gone += 1;
            }).observe(document.body, {childList: true, subtree: true});
        }"""
    )
    for tap in (_row(page, "Laura Gómez").click, _row(page, "Laura Gómez").dblclick):
        tap()
        page.wait_for_timeout(1_500)
        expect(reply).to_have_value("Ya casi está tu pedido")
        assert page.url == url
        assert page.evaluate("() => window.__gone") == 0
    # A filter leaves the chat open but out of the address: the tap puts it back.
    chips = page.get_by_role("group", name="Qué chats ver")
    chips.get_by_role("button", name=re.compile("^Pago por revisar")).click()
    expect(page).to_have_url(re.compile(r"filtro=pago-por-revisar(?!.*chat=)"))
    page.wait_for_timeout(1_500)
    chat = page._qualify_e2e_chats["whatsapp_open"]
    _row(page, "Laura Gómez").click()
    expect(page).to_have_url(re.compile(rf"filtro=pago-por-revisar.*chat={chat}"))
    page.wait_for_timeout(1_500)
    expect(reply).to_have_value("Ya casi está tu pedido")
    chips.get_by_role("button", name=re.compile("^Abiertos")).click()
    _row(page, "Camila Ríos").click()
    _thread_ready(page)
    expect(_current(page)).to_contain_text("Camila Ríos")
    expect(page).to_have_url(re.compile(rf"chat={page._qualify_e2e_chats['instagram_open']}"))


def test_the_last_of_two_quick_taps_wins(chats_page) -> None:  # noqa: ANN001
    page = chats_page
    ids = page._qualify_e2e_chats
    link = _Link(page)
    page.set_viewport_size(WIDE)
    _list(page, "&filtro=todos")
    for first, last, key in (
        ("Laura Gómez", "Camila Ríos", "instagram_open"),
        ("Camila Ríos", "Laura Gómez", "whatsapp_open"),
    ):
        link.hold()
        _row(page, first).click()
        _row(page, last).click()
        _marked(page, last)
        link.let_go()
        expect(_current(page)).to_contain_text(last)
        _thread_ready(page)
        _settled(page)
        page.wait_for_timeout(1_000)  # nothing of the first tap lands later
        expect(_current(page)).to_have_count(1)
        expect(_current(page)).to_contain_text(last)
        expect(page).to_have_url(re.compile(rf"chat={ids[key]}"))


def test_the_mark_goes_when_the_chat_is_gone_or_nobody_answers(chats_page) -> None:  # noqa: ANN001
    from .chat_fixtures import seed_more_whatsapp_chats

    page = chats_page
    tenant, ids = page._qualify_e2e_tenant_id, page._qualify_e2e_chats
    fillers = seed_more_whatsapp_chats(tenant, ids["whatsapp_connection"], 2)
    link = _Link(page)
    page.set_viewport_size(WIDE)
    _list(page, "&filtro=todos")

    # Gone, on each channel: the notice, and the pane's hint again.
    for name, thread, elsewhere in (
        ("Cliente 01", fillers[0], ids["instagram_connection"]),
        ("Camila Ríos", ids["instagram_open"], ids["whatsapp_connection"]),
    ):
        link.hold()
        _row(page, name).click()
        _marked(page, name)
        _take_away(tenant, thread, elsewhere)
        link.let_go()
        expect(page.get_by_text(re.compile(GONE)).first).to_be_visible()
        _settled(page)
        expect(page.locator(".q-conv-placeholder")).to_be_visible()

    # A filter chosen right after the tap.
    link.hold()
    _row(page, "Laura Gómez").click()
    _marked(page, "Laura Gómez")
    chips = page.get_by_role("group", name="Qué chats ver")
    chips.get_by_role("button").first.click()
    link.let_go()
    _thread_ready(page)
    _settled(page)

    # The tap is lost on the way: the mark ends by itself and the row works again.
    reply = page.locator(".q-reply-box").get_by_role("textbox", name="Tu respuesta")
    reply.fill("Ya casi está tu pedido")
    page.wait_for_timeout(1_500)  # the state has it
    link.hold()
    _row(page, "Cliente 02").click()
    _marked(page, "Cliente 02")
    link.lose()
    expect(_busy(page)).to_have_count(0, timeout=12_000)
    _settled(page)
    expect(_notice_under(page, "Cliente 02")).to_be_visible()
    expect(page.get_by_role("heading", name="Laura Gómez")).to_be_visible()  # still open
    expect(reply).to_have_value("Ya casi está tu pedido")
    _row(page, "Cliente 02").click()
    expect(_current(page)).to_contain_text("Cliente 02")
    _settled(page)
    _no_notice(page)


def test_a_late_notice_is_not_there_on_coming_back(chats_page) -> None:  # noqa: ANN001
    page = chats_page
    link = _Link(page)
    page.set_viewport_size(WIDE)
    _list(page, "&filtro=todos")
    tabs = page.get_by_role("radiogroup", name="Qué ver")

    link.hold()
    _row(page, "Laura Gómez").click()
    link.lose()
    expect(page.locator(".q-conv-late")).to_be_visible(timeout=12_000)
    _notice_under(page, "Laura Gómez")
    tabs.get_by_role("radio", name=re.compile("Comentarios")).click()
    expect(page.locator(".q-conv-list")).to_have_count(0)
    tabs.get_by_role("radio", name=re.compile("Mensajes")).click()
    # Coming back starts at «Por responder», empty here.
    chips = page.get_by_role("group", name="Qué chats ver")
    chips.get_by_role("button", name=re.compile("^Abiertos")).click()
    expect(_row(page, "Laura Gómez")).to_be_visible(timeout=60_000)
    page.wait_for_timeout(500)
    _no_notice(page)
    _settled(page)


def test_the_browser_back_takes_the_mark_off(chats_page) -> None:  # noqa: ANN001
    page = chats_page
    link = _Link(page)
    page.set_viewport_size(WIDE)
    _list(page, "&filtro=todos")
    _row(page, "Laura Gómez").click()
    _thread_ready(page)

    link.hold()
    _row(page, "Camila Ríos").click()
    _marked(page, "Camila Ríos")
    page.go_back()
    expect(_busy(page)).to_have_count(0, timeout=1_000)
    link.lose()
    page.reload()
    expect(page.locator(".q-conv-list .q-conv-row").first).to_be_visible(timeout=60_000)
    _settled(page)


def test_on_a_phone_the_list_stays_until_the_chat_is_there(chats_page) -> None:  # noqa: ANN001
    from .chat_fixtures import seed_more_whatsapp_chats

    page = chats_page
    tenant, ids = page._qualify_e2e_tenant_id, page._qualify_e2e_chats
    fillers = seed_more_whatsapp_chats(tenant, ids["whatsapp_connection"], 14)
    link = _Link(page)
    page.set_viewport_size(PHONE)
    _list(page, "&filtro=todos&canal=whatsapp")
    row = _row(page, "Cliente 14")
    row.scroll_into_view_if_needed()
    page.wait_for_timeout(300)
    before = _panel_scroll(page)
    assert before > 200, before

    link.hold()
    row.click()
    _marked(page, "Cliente 14")
    expect(row).to_be_in_viewport()
    expect(_pane_loading(page).first).to_be_hidden()
    assert abs(_panel_scroll(page) - before) <= 4
    # Never answered: the owner is exactly where they were.
    link.lose()
    expect(_busy(page)).to_have_count(0, timeout=12_000)
    # It may move just enough to show the notice, never away from the row.
    assert -4 <= _panel_scroll(page) - before <= 160
    notice = _notice_under(page, "Cliente 14")
    expect(notice).to_be_in_viewport()
    box = notice.bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= PHONE["width"], box

    link.hold()
    row.click()
    _marked(page, "Cliente 14")
    expect(notice).to_have_count(0)
    link.let_go()
    _thread_ready(page)
    expect(page).to_have_url(re.compile(rf"chat={fillers[-1]}"))
    expect(page.locator(".q-conv-list")).to_be_hidden()


#: Index of the lowest row nothing covers: inside the list, the window and above the bar.
_LOWEST_ROW = """
(rows) => rows.reduce((found, row, index) => {
  const box = row.getBoundingClientRect();
  const x = box.left + box.width / 2;
  const seen = [box.top + 2, box.bottom - 2].every(
    (y) => row.contains(document.elementFromPoint(x, y)));
  return seen ? index : found;
}, -1)
"""
#: Every corner of the notice is the notice itself: in view and under nothing.
_UNCOVERED = """
(notice) => {
  const box = notice.getBoundingClientRect();
  return [box.left + 2, box.right - 2].every((x) => [box.top + 2, box.bottom - 2].every(
    (y) => notice.contains(document.elementFromPoint(x, y))));
}
"""


@pytest.mark.parametrize("size", [PHONE, WIDE], ids=["phone", "desk"])
def test_the_notice_of_the_lowest_row_is_not_out_of_sight(chats_page, size) -> None:  # noqa: ANN001
    from .chat_fixtures import seed_more_whatsapp_chats

    page = chats_page
    ids = page._qualify_e2e_chats
    seed_more_whatsapp_chats(page._qualify_e2e_tenant_id, ids["whatsapp_connection"], 14)
    link = _Link(page)
    page.set_viewport_size(size)
    _list(page, "&filtro=todos&canal=whatsapp")
    page.wait_for_timeout(1_000)
    rows = page.locator(".q-conv-list .q-conv-row")
    # The list starts near the fold: go down to where rows fill the screen.
    rows.nth(7).evaluate("(row) => row.scrollIntoView({ block: 'center' })")
    page.wait_for_timeout(300)
    index = rows.evaluate_all(_LOWEST_ROW)
    assert index >= 0

    link.hold()
    # By script: a click by hand would scroll the row first.
    rows.nth(index).evaluate("(row) => row.click()")
    link.lose()
    notice = page.locator(".q-conv-list .q-conv-late")
    expect(notice).to_be_visible(timeout=12_000)
    page.wait_for_timeout(300)
    assert notice.evaluate(_UNCOVERED), notice.bounding_box()


def test_a_tab_changes_the_address_at_once_and_keeps_its_step(signed_up_page) -> None:  # noqa: ANN001
    page = signed_up_page
    link = _Link(page)
    page.set_viewport_size(WIDE)
    origin = page.evaluate("() => window.location.origin")
    page.goto(origin + "/responder?tab=mensajes")
    strip = page.get_by_role("radiogroup", name="Qué ver")
    tab = lambda name: strip.get_by_role("radio", name=re.compile(name))  # noqa: E731
    expect(tab("Mensajes")).to_be_checked(timeout=60_000)
    page.wait_for_timeout(1_000)
    steps = page.evaluate("() => window.history.length")

    # The address moves with the server still silent, once however many times it is tapped.
    link.hold()
    tab("Comentarios").click()
    expect(page).to_have_url(re.compile(r"/responder\?tab=comentarios$"), timeout=1_000)
    tab("Comentarios").click()
    page.wait_for_timeout(200)
    assert page.evaluate("() => window.history.length") == steps + 1
    link.let_go()
    expect(tab("Comentarios")).to_be_checked()

    tab("Comentarios").click()  # the open tab: nothing happens
    page.wait_for_timeout(300)
    assert page.evaluate("() => window.history.length") == steps + 1

    tab("Interesados").click()
    expect(tab("Interesados")).to_be_checked()
    page.go_back()
    expect(page).to_have_url(re.compile(r"tab=comentarios$"))
    expect(tab("Comentarios")).to_be_checked()
    page.go_back()
    expect(page).to_have_url(re.compile(r"tab=mensajes$"))
    expect(tab("Mensajes")).to_be_checked()
    page.go_forward()
    expect(tab("Comentarios")).to_be_checked()

    # The phone's select does the same; an address that names no tab opens «Mensajes».
    page.set_viewport_size(PHONE)
    page.get_by_role("combobox", name="Estás viendo").click()
    page.get_by_role("option", name=re.compile("Quieren comprar")).click()
    expect(page).to_have_url(re.compile(r"tab=comprar$"))
    expect(page.get_by_role("combobox", name="Estás viendo")).to_contain_text("Quieren comprar")
    page.goto(origin + "/responder?tab=nada")
    expect(page.get_by_role("combobox", name="Estás viendo")).to_contain_text("Mensajes")
