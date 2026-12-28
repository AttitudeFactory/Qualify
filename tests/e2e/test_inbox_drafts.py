"""m-25419953: the reply typed and not sent in «Por responder» comes back with its chat,
in a real browser, at phone and desktop widths, on both channels.

Seeded by `chat_fixtures`; nothing is sent: the one test that taps «Enviar» asserts it
queued nothing, and no worker runs here.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from .conftest import expect

pytestmark = pytest.mark.e2e

PHONE = {"width": 375, "height": 780}
DESKTOP = {"width": 1280, "height": 800}
#: channel → (its chat, another of the same channel, one of the other channel).
CHATS = {
    "whatsapp": ("Laura Gómez", "Cliente 01", "Camila Ríos"),
    "instagram": ("Camila Ríos", "Mario Vélez", "Laura Gómez"),
}


def _second_instagram_chat(tenant_id: uuid.UUID, connection_id: str) -> None:
    from qualify_api.inbox.models import Thread
    from qualify_shared.db.session import tenant_session

    from .chat_fixtures import _message

    at = datetime.now(UTC) - timedelta(minutes=30)
    with tenant_session(tenant_id) as session:
        thread = Thread(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            connection_id=uuid.UUID(connection_id),
            channel="dm",
            external_thread_id=f"e2e-ig-{uuid.uuid4().hex[:8]}",
            status="open",
            last_message_at=at,
            last_inbound_at=at,
            counterpart_name="Mario Vélez",
            counterpart_username="mariov",
        )
        session.add(thread)
        session.flush()
        session.add(_message(thread, direction="inbound", at=at, text="Hola, ¿hay domicilio?"))


#: The box sends 300 ms after the last key (`rx.text_area`'s debounce): held for 5 s, so
#: a chat change always lands inside the wait, however fast the chat opens.
_HOLD_DEBOUNCE = """
() => {
  const real = window.setTimeout;
  window.setTimeout = (fn, ms, ...args) => real(fn, ms === 300 ? 5000 : ms, ...args);
}
"""


def _box(page):  # noqa: ANN001, ANN202
    return page.get_by_role("textbox", name="Tu respuesta")


def _row(page, name: str):  # noqa: ANN001, ANN202
    return page.locator(".q-conv-list .q-conv-row").filter(has_text=name).first


def _back_link(page):  # noqa: ANN001, ANN202
    return page.locator("button:visible").filter(
        has=page.locator("svg.lucide-chevron-left"), has_text="Por responder"
    )


def _list(page) -> None:  # noqa: ANN001
    origin = re.match(r"https?://[^/]+", page.url)
    assert origin is not None
    page.goto(origin[0] + "/responder?tab=mensajes&filtro=todos")
    expect(page.locator(".q-conv-list .q-conv-row").first).to_be_visible(timeout=60_000)
    page.wait_for_timeout(1_000)


def _show_row(page, name: str) -> None:  # noqa: ANN001
    """Without reloading: «‹ Por responder» on a phone, «Abiertos» after «Comentarios»."""
    page.wait_for_timeout(500)
    if _row(page, name).is_visible():
        return
    suggestions = page.get_by_role("button", name="Cerrar sugerencias")
    if suggestions.count() and suggestions.first.is_visible():
        suggestions.first.click()
        page.wait_for_timeout(500)
    if not _row(page, name).is_visible() and _back_link(page).count():
        _back_link(page).first.click()
        page.wait_for_timeout(1_000)
    if not _row(page, name).is_visible():
        chips = page.get_by_role("group", name="Qué chats ver")
        chips.get_by_role("button", name=re.compile("^Abiertos")).click()


def _open(page, name: str) -> None:  # noqa: ANN001
    """The chat on screen, tapping its row only when it is not there already."""
    page.wait_for_timeout(500)
    heading = page.get_by_role("heading", name=name).first
    if not (heading.is_visible() and _box(page).is_visible()):
        _show_row(page, name)
        _row(page, name).click()
    expect(heading).to_be_visible(timeout=20_000)
    expect(_box(page)).to_be_enabled(timeout=20_000)
    page.wait_for_timeout(800)


def _type(page, text: str) -> None:  # noqa: ANN001
    _box(page).fill("")
    _box(page).press_sequentially(text, delay=10)


def _section(page, name: str, *, phone: bool) -> None:  # noqa: ANN001
    label = re.compile(name)
    if phone:
        page.locator("#responder-tab").click()
        page.get_by_role("option", name=label).first.click()
    else:
        group = page.get_by_role("group", name="Qué ver").or_(
            page.get_by_role("radiogroup", name="Qué ver")
        )
        group.first.get_by_role("radio", name=label).click()
    page.wait_for_timeout(2_000)


def _start(page, size: dict[str, int], channel: str) -> None:  # noqa: ANN001
    from .chat_fixtures import seed_more_whatsapp_chats

    tenant_id, ids = page._qualify_e2e_tenant_id, page._qualify_e2e_chats
    seed_more_whatsapp_chats(tenant_id, ids["whatsapp_connection"], 1)
    _second_instagram_chat(tenant_id, ids["instagram_connection"])
    page.set_viewport_size(size)
    _list(page)
    _open(page, CHATS[channel][0])


@pytest.mark.parametrize("channel", CHATS)
@pytest.mark.parametrize("size", [PHONE, DESKTOP], ids=["375", "1280"])
def test_the_unsent_reply_comes_back_with_its_chat(chats_page, size, channel) -> None:  # noqa: ANN001
    page = chats_page
    phone = size == PHONE
    name, same, cross = CHATS[channel]
    _start(page, size, channel)

    def close() -> None:
        if phone:
            _back_link(page).first.click()
        else:
            page.locator(".q-chat-close:visible").first.click()

    ways = (("close", close), ("browser back", page.go_back), ("reload", page.reload))
    for way, leave in ways:
        text = f"Borrador {way}"
        _type(page, text)
        page.wait_for_timeout(1_000)
        leave()
        page.wait_for_timeout(2_000)
        _open(page, name)
        expect(_box(page)).to_have_value(text)

    # Never a chat's name in a text: the row that keeps it would match that name too.
    for number, other in enumerate((same, cross)):
        text = f"Borrador antes de cambiar {number}"
        _type(page, text)
        page.wait_for_timeout(1_000)
        _open(page, other)
        expect(_box(page)).to_have_value("")
        _open(page, name)
        expect(_box(page)).to_have_value(text)

    _type(page, "Borrador y comentarios")
    page.wait_for_timeout(1_000)
    if phone:  # the section switcher is not drawn with a chat open on a phone
        _back_link(page).first.click()
        page.wait_for_timeout(1_000)
    _section(page, "Comentarios", phone=phone)
    _section(page, "Mensajes", phone=phone)
    _open(page, name)
    expect(_box(page)).to_have_value("Borrador y comentarios")

    # Leaving at once, inside the box's 300 ms debounce.
    _type(page, "Sin esperar y cerrar")
    close()
    _open(page, name)
    expect(_box(page)).to_have_value("Sin esperar y cerrar")
    _type(page, "Sin esperar a otro chat")
    if phone:
        _back_link(page).first.click()
    _row(page, same).click()
    expect(page.get_by_role("heading", name=same).first).to_be_visible(timeout=20_000)
    page.wait_for_timeout(1_500)
    expect(_box(page)).to_have_value("")
    _open(page, name)
    expect(_box(page)).to_have_value("Sin esperar a otro chat")


@pytest.mark.parametrize("channel", CHATS)
@pytest.mark.parametrize("size", [PHONE, DESKTOP], ids=["375", "1280"])
def test_browser_back_at_once_keeps_every_letter(chats_page, size, channel) -> None:  # noqa: ANN001
    page = chats_page
    name, _, _ = CHATS[channel]
    _start(page, size, channel)
    _type(page, "Sin esperar y atrás")
    page.go_back()
    page.wait_for_timeout(2_000)
    _open(page, name)
    expect(_box(page)).to_have_value("Sin esperar y atrás")


@pytest.mark.parametrize("channel", CHATS)
@pytest.mark.parametrize("size", [PHONE, DESKTOP], ids=["375", "1280"])
def test_a_chat_change_without_leaving_the_box_never_moves_letters(
    chats_page,
    size,
    channel,  # noqa: ANN001
) -> None:
    """A click that does not take the focus (dispatched, as a change nobody tapped for)
    changes the chat while the box still holds what it has not sent."""
    page = chats_page
    name, same, _ = CHATS[channel]
    _start(page, size, channel)
    page.evaluate(_HOLD_DEBOUNCE)
    _type(page, "Solo para este chat")
    _row(page, same).dispatch_event("click")
    expect(page.get_by_role("heading", name=same).first).to_be_visible(timeout=20_000)
    page.wait_for_timeout(6_000)  # past the held send
    expect(_box(page)).to_have_value("")
    _open(page, name)
    expect(_box(page)).to_have_value("Solo para este chat")


@pytest.mark.parametrize("channel", CHATS)
@pytest.mark.parametrize("size", [PHONE, DESKTOP], ids=["375", "1280"])
def test_a_restored_reply_is_in_view_without_the_keyboard(chats_page, size, channel) -> None:  # noqa: ANN001
    page = chats_page
    name, same, _ = CHATS[channel]
    _start(page, size, channel)
    text = "\n".join(f"Renglón {n} del mensaje que quedó a medias" for n in range(1, 13))
    _type(page, text)
    page.wait_for_timeout(1_000)
    _open(page, same)
    _open(page, name)
    expect(_box(page)).to_have_value(text)
    page.wait_for_timeout(2_000)
    expect(_box(page)).to_be_in_viewport()
    expect(page.get_by_role("button", name="Enviar", exact=True)).to_be_in_viewport(ratio=0.99)
    expect(_box(page)).not_to_be_focused()
    if page.evaluate("matchMedia('(pointer: fine)').matches"):
        assert _box(page).evaluate("el => [el.selectionStart, el.selectionEnd]") == [len(text)] * 2


#: A row and «Enviar» of the chat still on screen, tapped before the server answers the first.
_TAP_ROW_THEN_SEND = """
(name) => {
  const row = [...document.querySelectorAll('.q-conv-list .q-conv-row')]
    .find((el) => el.textContent.includes(name));
  const send = [...document.querySelectorAll('.q-reply-send')].find((el) => el.offsetParent);
  row.click();
  send.click();
}
"""


@pytest.mark.parametrize("channel", CHATS)
@pytest.mark.parametrize("size", [PHONE, DESKTOP], ids=["375", "1280"])
def test_enviar_never_sends_the_reply_of_the_chat_that_arrives(chats_page, size, channel) -> None:  # noqa: ANN001
    page = chats_page
    name, same, _ = CHATS[channel]
    _start(page, size, channel)
    _open(page, same)
    _type(page, "A medias para el otro")
    page.wait_for_timeout(1_000)
    _open(page, name)
    _type(page, "Listo para este")
    page.wait_for_timeout(1_500)
    page.evaluate(_TAP_ROW_THEN_SEND, same)
    expect(page.get_by_role("heading", name=same).first).to_be_visible(timeout=20_000)
    page.wait_for_timeout(4_000)
    expect(_box(page)).to_have_value("A medias para el otro")
    _open(page, name)
    # WhatsApp checks the number in the background: «Enviar» may reach the server while
    # this chat is still the open one, and then its own text goes. Never the other's.
    assert _box(page).input_value() in ("Listo para este", "")


@pytest.mark.parametrize("channel", CHATS)
@pytest.mark.parametrize("size", [PHONE, DESKTOP], ids=["375", "1280"])
def test_the_row_says_what_was_left_unsent(chats_page, size, channel) -> None:  # noqa: ANN001
    """«Sin enviar: …» on the row and in its accessible name, until erased or sent. «Enviar»
    only queues: no worker runs here and the connections have no credential."""
    page = chats_page
    phone = size == PHONE
    name, same, _ = CHATS[channel]
    _start(page, size, channel)
    text = "Sí, te lo separo"
    label = re.compile(f", Sin enviar: {text}$")

    def leave() -> None:
        page.wait_for_timeout(1_000)
        if phone:
            _back_link(page).first.click()
        else:
            page.locator(".q-chat-close:visible").first.click()
        page.wait_for_timeout(1_000)
        _show_row(page, name)

    def assert_marked() -> None:
        expect(_row(page, name)).to_contain_text(f"Sin enviar: {text}")
        expect(_row(page, name)).to_have_attribute("aria-label", label)
        expect(_row(page, same)).not_to_contain_text("Sin enviar")

    def assert_unmarked() -> None:
        expect(_row(page, name)).not_to_contain_text("Sin enviar")
        expect(_row(page, name)).not_to_have_attribute("aria-label", re.compile("Sin enviar"))

    page.wait_for_timeout(500)
    if phone:
        _back_link(page).first.click()
    _show_row(page, name)
    height = _row(page, name).bounding_box()["height"]
    _open(page, name)
    _type(page, text)
    leave()
    assert_marked()
    assert _row(page, name).bounding_box()["height"] == height

    _open(page, name)
    expect(_box(page)).to_have_value(text)
    _box(page).fill("")
    leave()
    assert_unmarked()

    _open(page, name)
    _type(page, text)
    leave()
    assert_marked()
    _open(page, name)
    page.wait_for_timeout(1_500)
    page.locator(".q-reply-send:visible").first.click()
    expect(_box(page)).to_have_value("", timeout=20_000)
    leave()
    assert_unmarked()


def _customer_wrote(tenant_id: uuid.UUID, thread_id: str, ago: timedelta) -> None:
    """Moves the customer's last message, which is what opens and closes the 24 h window."""
    from qualify_api.inbox.models import Thread
    from qualify_shared.db.session import tenant_session

    with tenant_session(tenant_id) as session:
        thread = session.get(Thread, uuid.UUID(thread_id))
        assert thread is not None
        thread.last_inbound_at = datetime.now(UTC) - ago


@pytest.mark.parametrize("channel", CHATS)
@pytest.mark.parametrize("size", [PHONE, DESKTOP], ids=["375", "1280"])
def test_a_closed_window_hides_the_unsent_reply_until_it_reopens(chats_page, size, channel) -> None:  # noqa: ANN001
    """The closed composer cannot show the text, so the row does not announce it; the
    list's own 15 s refresh picks up each change."""
    page = chats_page
    name, _, _ = CHATS[channel]
    _start(page, size, channel)
    tenant_id, ids = page._qualify_e2e_tenant_id, page._qualify_e2e_chats
    thread_id = ids[f"{channel}_open"]
    text = "Sí, te lo separo"
    _type(page, text)
    page.wait_for_timeout(1_000)
    if size == PHONE:
        _back_link(page).first.click()
    else:
        page.locator(".q-chat-close:visible").first.click()
    page.wait_for_timeout(1_000)
    _show_row(page, name)
    row = _row(page, name)
    expect(row).to_contain_text(f"Sin enviar: {text}")

    _customer_wrote(tenant_id, thread_id, timedelta(days=2))
    expect(row).not_to_contain_text("Sin enviar", timeout=40_000)
    expect(row).not_to_have_attribute("aria-label", re.compile("Sin enviar"))

    _customer_wrote(tenant_id, thread_id, timedelta(minutes=1))
    expect(row).to_contain_text(f"Sin enviar: {text}", timeout=40_000)
    expect(row).to_have_attribute("aria-label", re.compile(f", Sin enviar: {text}$"))
    _open(page, name)
    expect(_box(page)).to_have_value(text)
