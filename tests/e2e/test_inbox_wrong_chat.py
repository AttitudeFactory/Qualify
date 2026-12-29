"""What is done in one chat of «Por responder» stays with that chat, in a real browser, at
phone and desktop widths: an Instagram ❤ that reaches the server after the chat changed, a
send that fails after the owner moved on, and a WhatsApp send that fails once its chat is
off screen (m-25421892).

Nothing is sent: no worker runs here, and the failing sends never reach the outbox.
"""

from __future__ import annotations

import os
import re
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager

import pytest

from .conftest import expect
from .test_inbox_drafts import (
    CHATS,
    DESKTOP,
    PHONE,
    _back_link,
    _box,
    _open,
    _row,
    _section,
    _show_row,
    _start,
    _type,
)

pytestmark = pytest.mark.e2e

#: Chat A and chat B, both Instagram.
CHAT_A, CHAT_B, _ = CHATS["instagram"]
HEART_LABEL = "Enviar un corazón"
#: Either way the screen may name chat A.
NAMES_A = re.compile("Camila|camirios")
NOTICES = "[data-sonner-toast], .rt-CalloutRoot"
#: The banners a failed send or ❤ raises today.
ERROR_BANNERS = re.compile("No se pudo completar la acción|No pudimos confirmar tu último mensaje")
UNCONFIRMED_NOTICE = (
    "No pudimos confirmar tu último mensaje. Revisa el chat antes de enviarlo de nuevo."
)
SEND_FAILS_AFTER_S = 6

#: The row of chat B and the ❤ of chat A, tapped before the server answers the first.
_TAP_ROW_THEN_HEART = """
([name, label]) => {
  const row = [...document.querySelectorAll('.q-conv-list .q-conv-row')]
    .find((el) => el.textContent.includes(name));
  const heart = [...document.querySelectorAll(`button[aria-label="${label}"]`)]
    .find((el) => el.offsetParent && !el.disabled);
  row.click();
  heart.click();
}
"""


def _outbox(tenant_id: uuid.UUID) -> dict[uuid.UUID, tuple[uuid.UUID, dict]]:
    """id → (thread, payload) of the Instagram messages queued for this business."""
    from qualify_api.conversations.models import ConversationOutboxItem as Item
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import select

    with tenant_session(tenant_id) as session:
        rows = session.execute(select(Item.id, Item.thread_id, Item.payload))
        return {row.id: (row.thread_id, row.payload) for row in rows}


def _whatsapp_outbox(tenant_id: uuid.UUID) -> set[uuid.UUID]:
    """The WhatsApp messages queued for this business (the seeded ones included)."""
    from qualify_api.whatsapp.models import WhatsAppOutboxItem as Item
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import select

    with tenant_session(tenant_id) as session:
        return set(session.scalars(select(Item.id)))


def _switch_section(page, name: str) -> None:  # noqa: ANN001
    """By whichever control is on screen: a narrow column has the select, not the tabs."""
    _section(page, name, phone=page.locator("#responder-tab").is_visible())


def _wait(page, ready: Callable[[], bool], what: str, seconds: float = 20) -> None:  # noqa: ANN001
    deadline = time.monotonic() + seconds
    while not ready():
        assert time.monotonic() < deadline, f"timed out waiting for {what}"
        page.wait_for_timeout(200)


@contextmanager
def _slow_failing_outbox(
    tenant_id: uuid.UUID, table: str = "conversation_outbox"
) -> Iterator[Callable[[], bool]]:
    """TEST database only: queuing a message of this business takes a few seconds and
    then fails. Yields «is an insert being held right now?»."""
    from sqlalchemy import create_engine, text
    from testdb import TEST_DEFAULTS  # on sys.path by the root conftest

    name = f"e2e_fail_outbox_{uuid.uuid4().hex[:8]}"
    dsn = os.environ.get("QUALIFY_MIGRATION_DSN", TEST_DEFAULTS["QUALIFY_MIGRATION_DSN"])
    engine = create_engine(dsn, isolation_level="AUTOCOMMIT")

    def held() -> bool:
        with engine.connect() as db:
            return bool(
                db.scalar(
                    text(
                        "SELECT count(*) FROM pg_stat_activity WHERE wait_event = 'PgSleep'"
                        " AND datname = current_database()"
                    )
                )
            )

    try:
        with engine.connect() as db:
            database = db.scalar(text("SELECT current_database()"))
            assert database.endswith("_test"), f"refusing to add a trigger to {database}"
            db.execute(
                text(
                    f"CREATE FUNCTION {name}() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
                    f"PERFORM pg_sleep({SEND_FAILS_AFTER_S}); "
                    "RAISE EXCEPTION 'e2e: the outbox refuses this message'; END $$"
                )
            )
            db.execute(
                text(
                    f"CREATE TRIGGER {name} BEFORE INSERT ON {table} FOR EACH ROW "
                    f"WHEN (NEW.tenant_id = '{uuid.UUID(str(tenant_id))}') "
                    f"EXECUTE FUNCTION {name}()"
                )
            )
        yield held
    finally:
        with engine.connect() as db:
            db.execute(text(f"DROP TRIGGER IF EXISTS {name} ON {table}"))
            db.execute(text(f"DROP FUNCTION IF EXISTS {name}()"))
        engine.dispose()


@pytest.mark.parametrize("size", [PHONE, DESKTOP], ids=["375", "1280"])
def test_a_late_heart_never_goes_to_the_chat_that_arrives(chats_page, size) -> None:  # noqa: ANN001
    page = chats_page
    tenant_id = page._qualify_e2e_tenant_id
    _start(page, size, "instagram")
    expect(page.get_by_role("button", name=HEART_LABEL)).to_be_enabled()
    before = _outbox(tenant_id)
    notice = page.locator(NOTICES).filter(has_text="El corazón no se envió")

    page.evaluate(_TAP_ROW_THEN_HEART, [CHAT_B, HEART_LABEL])

    expect(page.get_by_role("heading", name=CHAT_B).first).to_be_visible(timeout=20_000)
    _wait(
        page,
        lambda: notice.count() > 0 or _outbox(tenant_id).keys() != before.keys(),
        "the server to answer the ❤",
    )
    page.wait_for_timeout(1_000)
    queued = [row for key, row in _outbox(tenant_id).items() if key not in before]
    seeded = set(page._qualify_e2e_chats.values())  # chat A's thread; B's is not there
    assert not queued, "a ❤ was queued for " + ", ".join(
        CHAT_A if str(thread) in seeded else CHAT_B for thread, _ in queued
    )
    expect(notice.first).to_be_visible()


@pytest.mark.parametrize("action", ["reply", "heart"])
@pytest.mark.parametrize("size", [PHONE, DESKTOP], ids=["375", "1280"])
def test_a_send_that_fails_later_is_not_blamed_on_the_chat_on_screen(
    chats_page,
    size,
    action,  # noqa: ANN001
) -> None:
    page = chats_page
    tenant_id = page._qualify_e2e_tenant_id
    _start(page, size, "instagram")
    before = _outbox(tenant_id)
    if action == "reply":
        _type(page, "Claro, te lo llevamos")
        page.wait_for_timeout(1_000)
        tap = page.get_by_role("button", name="Enviar", exact=True)
    else:
        tap = page.get_by_role("button", name=HEART_LABEL)

    with _slow_failing_outbox(tenant_id) as held:
        tap.click()
        _wait(page, held, "the message to reach the outbox")
        _show_row(page, CHAT_B)
        _row(page, CHAT_B).click()
        expect(page.get_by_role("heading", name=CHAT_B).first).to_be_visible(timeout=20_000)
        assert held(), "the send failed before the chat changed: the test proves nothing"
        _wait(page, lambda: not held(), "the send to fail")

    banner = page.locator(".rt-CalloutRoot").filter(has_text=ERROR_BANNERS)
    notice = page.locator(NOTICES).filter(has_text=NAMES_A)
    _wait(page, lambda: banner.count() + notice.count() > 0, "the screen to say it failed")
    page.wait_for_timeout(1_000)
    expect(banner).to_have_count(0)
    expect(notice.first).to_be_visible()
    said = notice.first.inner_text()
    assert re.search(r"\b[Nn]o\b", said) and "sale en" not in said, said
    assert _outbox(tenant_id).keys() == before.keys()


@pytest.mark.parametrize("size", [PHONE, DESKTOP], ids=["375", "1280"])
def test_a_reply_that_fails_with_its_chat_hidden_warns_there(chats_page, size) -> None:  # noqa: ANN001
    """Hidden, not changed: «atrás» on a phone, another section on a desktop."""
    page = chats_page
    tenant_id = page._qualify_e2e_tenant_id
    phone = size == PHONE
    _start(page, size, "instagram")
    before = _outbox(tenant_id)
    _type(page, "Claro, te lo llevamos")
    page.wait_for_timeout(1_000)

    with _slow_failing_outbox(tenant_id) as held:
        page.get_by_role("button", name="Enviar", exact=True).click()
        _wait(page, held, "the message to reach the outbox")
        if phone:
            page.go_back()  # «‹ Por responder» closes the chat instead of hiding it
        else:
            _switch_section(page, "Comentarios")
        expect(page.get_by_role("heading", name=CHAT_A).first).to_be_hidden()
        assert held(), "the send failed before the chat was hidden: the test proves nothing"
        _wait(page, lambda: not held(), "the send to fail")

    notice = page.locator("[data-sonner-toast]").filter(has_text=CHAT_A)
    expect(notice.first).to_be_visible()
    said = notice.first.inner_text()
    assert re.search(r"\b[Nn]o\b", said) and "sale en" not in said, said
    assert _outbox(tenant_id).keys() == before.keys()

    if not phone:
        _switch_section(page, "Mensajes")
    _open(page, CHAT_A)
    banners = page.locator(".rt-CalloutRoot").filter(has_text=ERROR_BANNERS)
    expect(banners).to_have_text([UNCONFIRMED_NOTICE])
    expect(_box(page)).to_have_value("Claro, te lo llevamos")

    _open(page, CHAT_B)
    expect(banners).to_have_count(0)


#: The nearest history entry, back or forward, whose address has `part`, reached in one jump.
_JUMP_TO = """
(part) => {
  const now = navigation.currentEntry.index;
  const found = navigation.entries().filter((e) => e.url.includes(part)).map((e) => e.index);
  found.sort((a, b) => Math.abs(a - now) - Math.abs(b - now));
  history.go(found[0] - now);
}
"""


@pytest.mark.parametrize("leave", ["tab", "section"])
@pytest.mark.parametrize("size", [PHONE, DESKTOP], ids=["375", "1280"])
def test_a_whatsapp_send_that_fails_off_screen_names_the_contact(
    chats_page,
    size,
    leave,  # noqa: ANN001
) -> None:
    page = chats_page
    phone = size == PHONE
    tenant_id = page._qualify_e2e_tenant_id
    name = CHATS["whatsapp"][0]
    _start(page, size, "whatsapp")
    if phone and leave == "tab":
        # The tab switcher is not drawn with a chat open on a phone: the way there is the
        # browser's history, jumping back several steps (a long press on «atrás»).
        _back_link(page).first.click()
        page.wait_for_timeout(1_000)
        _section(page, "Comentarios", phone=True)
        _section(page, "Mensajes", phone=True)
        _open(page, name)
    before = _whatsapp_outbox(tenant_id)
    _type(page, "Claro, te lo llevamos")
    page.wait_for_timeout(1_000)

    with _slow_failing_outbox(tenant_id, "whatsapp_outbox") as held:
        page.get_by_role("button", name="Enviar", exact=True).click()
        _wait(page, held, "the message to reach the outbox")
        if leave == "section":
            menu = page.get_by_role("navigation", name="Accesos rápidos" if phone else "Secciones")
            menu.get_by_role("link", name="Inicio").click()
            expect(page).not_to_have_url(re.compile("/responder"))
        else:
            if phone:
                page.evaluate(_JUMP_TO, "tab=comentarios")
            else:
                _switch_section(page, "Comentarios")
            expect(page).to_have_url(re.compile("tab=comentarios"))
        expect(page.get_by_role("heading", name=name)).not_to_be_visible()
        assert held(), "the send failed before the chat was left: the test proves nothing"
        _wait(page, lambda: not held(), "the send to fail")

    toast = page.locator("[data-sonner-toast]").filter(has_text=name)
    expect(toast).to_contain_text(f"No pudimos confirmar tu mensaje a {name}.")
    assert _whatsapp_outbox(tenant_id) == before

    # Back to the chat without a reload: it says so again, and keeps the text.
    if leave == "section":
        page.go_back()
    else:
        page.evaluate(_JUMP_TO, "chat=")
    expect(page.get_by_role("heading", name=name).first).to_be_visible(timeout=20_000)
    warning = page.locator(".rt-CalloutRoot").filter(has_text=UNCONFIRMED_NOTICE)
    expect(warning).to_be_visible(timeout=20_000)
    expect(_box(page)).to_have_value("Claro, te lo llevamos")
