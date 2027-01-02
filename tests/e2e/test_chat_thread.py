"""m-25027371 (BU-A5): an open WhatsApp chat and an open Instagram chat look and read alike.

Seeded by `chat_fixtures.seed_chats` (`chats_page`); nothing reaches Meta or R2."""

from __future__ import annotations

import re

import pytest

from .chat_fixtures import seed_long_thread
from .conftest import expect

pytestmark = pytest.mark.e2e

MORE = "Más acciones de este chat"


#: The messages are on screen and the server has answered THIS load of the page (its visit,
#: `route_history`). In development React's strict mode mounts the page twice, so its
#: «leave» and second «enter» draw the chat, take it away and draw it again after a load:
#: whatever is pressed before that ends goes away with the first drawing. A screen with no
#: chat open passes, as the argument, the selector of what it needs instead.
_LOADED = """
(what) => {
  const visit = document.querySelector('main.q-panel .q-route-pop')?.dataset;
  return !!document.querySelector(what || '.q-chat-thread .q-chat-msg')
    && !!visit?.historyLease && visit.historyLease === visit.historyAck;
}
"""


def _open(page, path: str) -> None:  # noqa: ANN001
    origin = re.match(r"https?://[^/]+", page.url)
    assert origin is not None
    page.goto(origin[0] + path)
    expect(page.locator(".q-chat-thread .q-chat-msg").first).to_be_visible(timeout=60_000)
    page.wait_for_function(_LOADED, timeout=60_000)


def _head_is_short(page) -> None:  # noqa: ANN001
    """m-25418630: at 360 px the whole head measures 120 px at most."""
    height = page.evaluate(
        "['top', 'rest'].map(k => document.querySelector('.q-chat-head__' + k)"
        ".getBoundingClientRect().height).reduce((a, b) => a + b, 0)"
    )
    assert 0 < height <= 120, height


def _close_menu(page) -> None:  # noqa: ANN001
    """Escape, and the menu is gone. While it fades out (0.1 s) Radix takes a press on
    «⋯» as one outside the menu and closes it again; nobody presses that fast."""
    page.keyboard.press("Escape")
    expect(page.locator(".q-chat-menu")).to_have_count(0)


def test_both_threads_share_the_header_bubbles_and_menu(chats_page) -> None:  # noqa: ANN001
    page = chats_page
    ids = page._qualify_e2e_chats
    page.set_viewport_size({"width": 360, "height": 800})

    _open(
        page,
        f"/whatsapp?tab=chats&cuenta={ids['whatsapp_connection']}&chat={ids['whatsapp_open']}"
        "&filtro=por-responder&desde=por-responder",
    )
    head = page.locator(".q-chat-head").first
    expect(head.get_by_role("heading", name="Laura Gómez")).to_be_visible()
    expect(head.get_by_role("button", name="Por responder")).to_be_visible()
    expect(head.get_by_text("Pago por revisar")).to_be_visible()
    expect(page.get_by_role("separator", name="Ayer")).to_be_visible()
    expect(page.get_by_role("img", name="Leído")).to_have_count(1)
    expect(page.get_by_role("img", name="No entregado")).to_have_count(1)
    head.get_by_role("button", name=MORE).click()
    expect(page.get_by_role("menuitem")).to_have_text(
        ["Tomar el control", "Asignar", "Cerrar", "Ajustes de este canal"]
    )
    _close_menu(page)
    _head_is_short(page)
    # on a computer the action is a button of the head, never twice
    page.set_viewport_size({"width": 1280, "height": 800})
    expect(head.get_by_role("button", name="Tomar el control")).to_be_visible()
    head.get_by_role("button", name=MORE).click()
    expect(page.get_by_role("menuitem")).to_have_text(
        ["Asignar", "Cerrar", "Ajustes de este canal"]
    )
    _close_menu(page)
    page.set_viewport_size({"width": 360, "height": 800})
    strip = page.get_by_role("button", name=re.compile(r"^Pedido · 3 productos"))
    expect(strip).to_have_attribute("aria-expanded", "false")
    strip.click()
    expect(page.get_by_role("button", name="Pedido listo")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")

    _open(
        page,
        f"/responder?tab=mensajes&cuenta={ids['instagram_connection']}"
        f"&chat={ids['instagram_open']}",
    )
    head = page.locator(".q-chat-head").first
    expect(head.get_by_role("heading", name="Camila Ríos")).to_be_visible()
    expect(page.get_by_role("separator", name="Hoy")).to_be_visible()
    _head_is_short(page)
    head.get_by_role("button", name=MORE).click()
    expect(page.get_by_role("menuitem")).to_have_text(["Cerrar", "Ajustes de este canal"])


#: Scrolls the messages until the one with this text is cut by the top edge of the box.
_SCROLL_TO = """
(text) => {
  const box = document.querySelector('.q-chat-thread .q-chat-scroll');
  const msg = [...box.querySelectorAll('.q-chat-msg')]
    .find((el) => el.querySelector('.q-bubble').textContent.startsWith(text));
  box.scrollTop += msg.getBoundingClientRect().top - box.getBoundingClientRect().top;
}
"""

#: The date on screen at the top of the messages: of those stuck there, the one painted
#: over the others; how far it sits from the top; whether a tap on its row stops at it.
_TOP_DATE = """
() => {
  const box = document.querySelector('.q-chat-thread .q-chat-scroll');
  const top = box.getBoundingClientRect().top + parseFloat(getComputedStyle(box).paddingTop);
  const days = [...box.querySelectorAll('.q-chat-day')];
  const pill = days[0].firstElementChild.getBoundingClientRect();
  const at = () => document.elementFromPoint(pill.left + pill.width / 2, top + pill.height / 2);
  const tapStops = !!at().closest('.q-chat-day');
  days.forEach((d) => { d.style.pointerEvents = 'auto'; });
  const painted = at().closest('.q-chat-day');
  days.forEach((d) => { d.style.pointerEvents = ''; });
  return {
    label: painted && painted.getAttribute('aria-label'),
    offset: painted && painted.getBoundingClientRect().top - top,
    tapStops,
    widths: days.map((d) => d.firstElementChild.getBoundingClientRect().width),
  };
}
"""

#: The oldest message after scrolling all the way up: in the box, under its day's date.
_OLDEST = """
() => {
  const box = document.querySelector('.q-chat-thread .q-chat-scroll');
  box.scrollTop = -box.scrollHeight;
  const edge = box.getBoundingClientRect();
  const msg = box.querySelector('.q-chat-msg').getBoundingClientRect();
  const date = box.querySelector('.q-chat-day').getBoundingClientRect();
  return date.top >= edge.top && msg.top >= date.bottom && msg.bottom <= edge.bottom;
}
"""

_ENTERING = """
() => [...document.querySelectorAll('.q-chat-thread .q-chat-msg')]
  .filter((el) => getComputedStyle(el).animationName !== 'none')
  .map((el) => el.querySelector('.q-bubble').textContent)
"""


@pytest.mark.parametrize(
    "size",
    [{"width": 390, "height": 844}, {"width": 1280, "height": 800}],
    ids=["phone", "desktop"],
)
def test_the_date_of_what_is_read_stays_at_the_top(chats_page, size) -> None:  # noqa: ANN001
    page = chats_page
    ids = page._qualify_e2e_chats
    thread_id, days = seed_long_thread(page._qualify_e2e_tenant_id, ids["whatsapp_connection"])
    page.set_viewport_size(size)
    _open(
        page,
        f"/whatsapp?tab=chats&cuenta={ids['whatsapp_connection']}&chat={thread_id}"
        "&filtro=por-responder&desde=por-responder",
    )
    expect(page.locator(".q-chat-thread .q-chat-msg")).to_have_count(
        sum(len(texts) for _, texts in days)
    )
    expect(page.locator(".q-chat-thread .q-chat-day")).to_have_text([label for label, _ in days])
    # only the newest bubble plays the entrance
    (entering,) = page.evaluate(_ENTERING)
    assert entering.startswith(days[-1][1][-1])

    # back in time and forward again: always the date of the messages under the top edge
    for label, texts in [*reversed(days), *days[1:]]:
        page.evaluate(_SCROLL_TO, texts[len(texts) // 2])
        top = page.evaluate(_TOP_DATE)
        assert top["label"] == label, (label, top)
        assert abs(top["offset"]) < 1, (label, top)
        assert not top["tapStops"]
        # as wide as each other: the one on top leaves nothing of those under it
        assert len(set(top["widths"])) == 1, top["widths"]

    assert page.evaluate(_OLDEST)
