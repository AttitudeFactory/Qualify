"""m-25422579: a WhatsApp send from a drawer of «Por responder» (a «+» pick, an approved
message, the payment notice) that fails once its chat is off screen says so in a toast
that names the contact, and the chat warns on return. With the chat still on screen the
failure stays inside the drawer. In a real browser, at phone and desktop widths.

Nothing is sent: no worker runs here, and the failing sends never reach the outbox.
"""

from __future__ import annotations

import os
import re
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest

from .conftest import expect
from .test_inbox_drafts import (
    CHATS,
    DESKTOP,
    PHONE,
    _back_link,
    _open,
    _section,
    _start,
)
from .test_inbox_wrong_chat import (
    _JUMP_TO,
    UNCONFIRMED_NOTICE,
    _slow_failing_outbox,
    _wait,
    _whatsapp_outbox,
)

pytestmark = pytest.mark.e2e

PAYMENT_UNCONFIRMED = (
    "No pudimos confirmar si salió el aviso de pago. Toca «Todavía no» y revisa el chat "
    "antes de enviarlo de nuevo."
)
PRODUCT = "Shawarma de pollo"
TEMPLATE_BODY = "Hola, seguimos atentos a tu pedido."
#: Whose chat each drawer is opened from.
CONTACTS = dict.fromkeys(("pick", "template", "payment"), CHATS["whatsapp"][0])
#: What the toast says did not go.
SUBJECTS = {"pick": "tu mensaje", "template": "el mensaje aprobado", "payment": "el aviso de pago"}
#: What the drawer itself says while its chat is still on screen.
IN_DRAWER = {
    "pick": "No pudimos enviar",
    "template": "No se pudo completar la acción",
    "payment": "No pudimos marcar el pago",
}


def _seed_product(tenant_id: uuid.UUID) -> None:
    """A product with no photo: it goes as text, so no media is stored or read."""
    from qualify_api.catalog.models import BrandProduct
    from qualify_api.tenancy.models import Brand
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import select

    with tenant_session(tenant_id) as session:
        brand_id = session.scalar(select(Brand.id).order_by(Brand.created_at))
        session.add(
            BrandProduct(
                id=uuid.uuid4(),
                tenant_id=tenant_id,
                brand_id=brand_id,
                name=PRODUCT,
                slug="shawarma-de-pollo",
                price_amount=22000,
                price_currency="COP",
            )
        )


def _seed_template(
    tenant_id: uuid.UUID, name: str = "retomar_pedido", body: str = TEMPLATE_BODY
) -> None:
    from qualify_api.whatsapp.models import WhatsAppTemplate
    from qualify_shared.db.session import tenant_session

    with tenant_session(tenant_id) as session:
        session.add(
            WhatsAppTemplate(
                id=uuid.uuid4(),
                tenant_id=tenant_id,
                waba_id="e2e-waba",
                name=name,
                language="es",
                category="utility",
                status="APPROVED",
                components=[{"type": "BODY", "text": body}],
            )
        )


def _expire_open_chat(page) -> None:  # noqa: ANN001
    """Closes the 24 h window of the chat on screen and waits for its refresh to draw
    the way out. After it is open: the default list drops a chat with a closed window."""
    from qualify_api.inbox.models import Thread
    from qualify_shared.db.session import tenant_session

    thread_id = uuid.UUID(page._qualify_e2e_chats["whatsapp_open"])
    with tenant_session(page._qualify_e2e_tenant_id) as session:
        thread = session.get_one(Thread, thread_id)
        thread.last_inbound_at = datetime.now(UTC) - timedelta(days=2)
    expect(page.get_by_role("button", name="Enviar un mensaje aprobado")).to_be_visible(
        timeout=60_000
    )
    page.wait_for_timeout(800)


@contextmanager
def _disconnects_mid_send(tenant_id: uuid.UUID) -> Iterator[tuple[Callable[[], bool], Callable]]:
    """TEST database only: whoever reads this business's connections waits, and then finds
    them disconnected. Yields «is someone waiting?» and «let them read»."""
    from sqlalchemy import create_engine, text
    from testdb import TEST_DEFAULTS  # on sys.path by the root conftest

    dsn = os.environ.get("QUALIFY_MIGRATION_DSN", TEST_DEFAULTS["QUALIFY_MIGRATION_DSN"])
    engine = create_engine(dsn)

    def waiting() -> bool:
        with engine.connect() as db:
            return bool(
                db.scalar(
                    text(
                        "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock'"
                        " AND datname = current_database()"
                    )
                )
            )

    with engine.connect() as db:
        database = db.scalar(text("SELECT current_database()"))
        assert database.endswith("_test"), f"refusing to lock a table of {database}"
        try:
            db.execute(text("LOCK TABLE social_connections IN ACCESS EXCLUSIVE MODE"))
            db.execute(text(f"SET LOCAL app.tenant_id = '{uuid.UUID(str(tenant_id))}'"))
            changed = db.execute(
                text(
                    "UPDATE social_connections SET status = 'revoked' "
                    "WHERE platform = 'whatsapp' AND tenant_id = :tenant"
                ),
                {"tenant": tenant_id},
            )
            assert changed.rowcount == 1
            yield waiting, db.commit
        finally:
            db.rollback()  # nothing to undo once committed
    engine.dispose()


def _with_history(page, size: dict[str, int], drawer: str) -> None:  # noqa: ANN001
    """The chat open, with «Comentarios» behind it in the browser's history: a drawer is
    modal, so the way out of it is «atrás» (a long press, several steps at once)."""
    phone = size == PHONE
    tenant_id = page._qualify_e2e_tenant_id
    if drawer == "pick":
        _seed_product(tenant_id)
    elif drawer == "template":
        _seed_template(tenant_id)
    _start(page, size, "whatsapp")
    if phone:  # the section switcher is not drawn with a chat open on a phone
        _back_link(page).first.click()
        page.wait_for_timeout(1_000)
    _section(page, "Comentarios", phone=phone)
    _section(page, "Mensajes", phone=phone)
    _open(page, CONTACTS[drawer])
    if drawer == "template":
        _expire_open_chat(page)


def _ready_to_send(page, drawer: str) -> Callable[[], None]:  # noqa: ANN001
    """Opens the drawer up to its last step; returns the tap that sends."""
    if drawer == "payment":
        page.locator(".q-chat-order:visible button").first.click()
        page.get_by_role("button", name="Pago recibido").click()
        button = page.get_by_role("button", name="Enviar y marcar pagado")
    else:
        if drawer == "template":
            page.get_by_role("button", name="Enviar un mensaje aprobado").click()
            page.get_by_role("dialog").get_by_text(TEMPLATE_BODY).first.click()
        else:
            page.get_by_role("button", name="Enviar algo al cliente").click()
            page.get_by_role("menuitem", name="Tus productos").click()
            page.get_by_role("dialog").get_by_text(PRODUCT).first.click()
        button = page.get_by_role("dialog").get_by_role("button", name="Enviar", exact=True)
    expect(button).to_be_enabled(timeout=20_000)
    page.wait_for_timeout(1_000)
    return button.click


def _uncovered(locator) -> bool:  # noqa: ANN001
    """Nothing is drawn over its middle: no drawer, no backdrop."""
    return locator.evaluate(
        "el => { const r = el.getBoundingClientRect();"
        " return el.contains(document.elementFromPoint("
        "r.x + r.width / 2, r.y + r.height / 2)); }"
    )


@pytest.mark.parametrize("drawer", CONTACTS)
@pytest.mark.parametrize("size", [PHONE, DESKTOP], ids=["375", "1280"])
def test_a_drawer_send_that_fails_off_screen_names_the_contact(
    chats_page,
    size,
    drawer,  # noqa: ANN001
) -> None:
    page = chats_page
    tenant_id = page._qualify_e2e_tenant_id
    name = CONTACTS[drawer]
    _with_history(page, size, drawer)
    before = _whatsapp_outbox(tenant_id)
    send = _ready_to_send(page, drawer)

    with _slow_failing_outbox(tenant_id, "whatsapp_outbox") as held:
        send()
        _wait(page, held, "the message to reach the outbox")
        page.evaluate(_JUMP_TO, "tab=comentarios")
        expect(page).to_have_url(re.compile("tab=comentarios"))
        expect(page.get_by_role("heading", name=name)).not_to_be_visible()
        assert held(), "the send failed before the chat was left: the test proves nothing"
        _wait(page, lambda: not held(), "the send to fail")

    toast = page.locator("[data-sonner-toast]").filter(has_text=name)
    expect(toast).to_contain_text(f"No pudimos confirmar {SUBJECTS[drawer]} a {name}.")
    expect(toast).to_be_in_viewport(ratio=0.99)
    assert _whatsapp_outbox(tenant_id) == before

    # Back to the chat without a reload: it says so there, once, with no drawer over it.
    page.evaluate(_JUMP_TO, "chat=")
    expect(page.get_by_role("heading", name=name).first).to_be_visible(timeout=20_000)
    warning = page.locator(".rt-CalloutRoot").filter(has_text=UNCONFIRMED_NOTICE)
    in_sheet = drawer == "payment"
    first = page.locator(".rt-CalloutRoot").filter(has_text=PAYMENT_UNCONFIRMED)
    expect((first if in_sheet else warning).first).to_be_visible(timeout=20_000)
    page.wait_for_timeout(2_000)
    sheet = page.get_by_role("dialog")
    if drawer == "payment":
        # The payment sheet has no history step, so «atrás» leaves it open: it says the
        # doubt itself, and the chat only once it is closed.
        said = sheet.locator(".rt-CalloutRoot").filter(has_text=PAYMENT_UNCONFIRMED)
        expect(said).to_be_visible()
        expect(warning).to_have_count(0)
        assert _uncovered(said), "something is drawn over the sheet's warning"
        sheet.get_by_role("button", name="Todavía no").click()
        expect(sheet).to_have_count(0)
        page.wait_for_timeout(2_000)
    expect(sheet).to_have_count(0)
    expect(warning).to_have_count(1)
    expect(warning).to_be_in_viewport(ratio=0.99)
    assert _uncovered(warning), "something is drawn over the warning"
    assert _whatsapp_outbox(tenant_id) == before


@pytest.mark.parametrize("drawer", CONTACTS)
def test_a_drawer_send_that_fails_on_screen_stays_in_the_drawer(chats_page, drawer) -> None:  # noqa: ANN001
    page = chats_page
    tenant_id = page._qualify_e2e_tenant_id
    _with_history(page, DESKTOP, drawer)
    before = _whatsapp_outbox(tenant_id)
    send = _ready_to_send(page, drawer)

    with _slow_failing_outbox(tenant_id, "whatsapp_outbox") as held:
        send()
        _wait(page, held, "the message to reach the outbox")
        _wait(page, lambda: not held(), "the send to fail")

    said = page.get_by_role("dialog").locator(".rt-CalloutRoot")
    expect(said.filter(has_text=IN_DRAWER[drawer])).to_be_visible(timeout=20_000)
    page.wait_for_timeout(2_000)
    expect(page.locator("[data-sonner-toast]")).to_have_count(0)
    expect(page.locator(".rt-CalloutRoot").filter(has_text=UNCONFIRMED_NOTICE)).to_have_count(0)
    assert _whatsapp_outbox(tenant_id) == before


@pytest.mark.parametrize("size", [PHONE], ids=["375"])
def test_a_retry_from_the_open_payment_sheet_leaves_no_warning(chats_page, size) -> None:  # noqa: ANN001
    """The retry only queues its row: no worker runs here."""
    page = chats_page
    tenant_id = page._qualify_e2e_tenant_id
    _with_history(page, size, "payment")
    before = _whatsapp_outbox(tenant_id)
    send = _ready_to_send(page, "payment")

    with _slow_failing_outbox(tenant_id, "whatsapp_outbox") as held:
        send()
        _wait(page, held, "the message to reach the outbox")
        page.evaluate(_JUMP_TO, "tab=comentarios")
        expect(page).to_have_url(re.compile("tab=comentarios"))
        _wait(page, lambda: not held(), "the send to fail")

    page.evaluate(_JUMP_TO, "chat=")
    sheet = page.get_by_role("dialog")
    warning = page.locator(".rt-CalloutRoot").filter(has_text=UNCONFIRMED_NOTICE)
    expect(sheet.locator(".rt-CalloutRoot").filter(has_text=PAYMENT_UNCONFIRMED)).to_be_visible(
        timeout=20_000
    )
    sheet.get_by_role("button", name="Enviar y marcar pagado").click()
    expect(sheet).to_have_count(0, timeout=20_000)
    page.wait_for_timeout(3_000)
    expect(warning).to_have_count(0)
    assert len(_whatsapp_outbox(tenant_id)) == len(before) + 1


@pytest.mark.parametrize("size", [PHONE], ids=["375"])
def test_a_certain_refusal_leaves_the_unconfirmed_warning_up(chats_page, size) -> None:  # noqa: ANN001
    page = chats_page
    tenant_id = page._qualify_e2e_tenant_id
    name = CONTACTS["pick"]
    _with_history(page, size, "pick")
    before = _whatsapp_outbox(tenant_id)
    send = _ready_to_send(page, "pick")

    with _slow_failing_outbox(tenant_id, "whatsapp_outbox") as held:
        send()
        _wait(page, held, "the message to reach the outbox")
        page.evaluate(_JUMP_TO, "tab=comentarios")
        expect(page).to_have_url(re.compile("tab=comentarios"))
        _wait(page, lambda: not held(), "the send to fail")

    page.evaluate(_JUMP_TO, "chat=")
    warning = page.locator(".rt-CalloutRoot").filter(has_text=UNCONFIRMED_NOTICE)
    expect(warning).to_have_count(1, timeout=20_000)
    expect(page.get_by_role("dialog")).to_have_count(0)
    send = _ready_to_send(page, "pick")

    with _disconnects_mid_send(tenant_id) as (waiting, disconnect):
        send()
        _wait(page, waiting, "the send to reach the number's check")
        page.wait_for_timeout(1_000)
        page.get_by_role("dialog").get_by_role("button", name="Cerrar", exact=True).click()
        expect(page.get_by_role("dialog")).to_have_count(0)
        disconnect()

    toast = page.locator("[data-sonner-toast]").filter(has_text=f"Tu mensaje a {name} no se envió")
    expect(toast).to_have_count(1, timeout=20_000)
    expect(toast).to_be_in_viewport(ratio=0.99)
    page.wait_for_timeout(2_000)
    expect(warning).to_have_count(1)
    # At phone width it sits above the fold while the composer is in view.
    warning.scroll_into_view_if_needed()
    expect(warning).to_be_in_viewport(ratio=0.99)
    assert _uncovered(warning), "something is drawn over the warning"
    assert _whatsapp_outbox(tenant_id) == before


def _close_drawer_mid_send(page) -> None:  # noqa: ANN001
    page.get_by_role("dialog").get_by_role("button", name="Cerrar", exact=True).click()
    expect(page.get_by_role("dialog")).to_have_count(0)


def _chat_says(page, words: str):  # noqa: ANN001, ANN202
    """The chat's own notice, once and uncovered, with no drawer over it."""
    said = page.locator(".rt-CalloutRoot").filter(has_text=words)
    expect(said).to_have_count(1, timeout=20_000)
    page.wait_for_timeout(2_000)
    expect(page.get_by_role("dialog")).to_have_count(0)
    said.scroll_into_view_if_needed()  # at phone width it can sit above the fold
    expect(said).to_be_in_viewport(ratio=0.99)
    assert _uncovered(said), "something is drawn over the warning"
    return said


@pytest.mark.parametrize("size", [PHONE, DESKTOP], ids=["375", "1280"])
def test_a_panel_closed_mid_send_leaves_the_refusal_in_the_chat(chats_page, size) -> None:  # noqa: ANN001
    page = chats_page
    tenant_id = page._qualify_e2e_tenant_id
    _with_history(page, size, "template")
    before = _whatsapp_outbox(tenant_id)
    send = _ready_to_send(page, "template")

    with _disconnects_mid_send(tenant_id) as (waiting, disconnect):
        send()
        _wait(page, waiting, "the send to reach the number's check")
        page.wait_for_timeout(1_000)
        _close_drawer_mid_send(page)
        disconnect()

    _chat_says(page, f"El mensaje aprobado a {CONTACTS['template']} no se envió")
    assert _whatsapp_outbox(tenant_id) == before


@pytest.mark.parametrize("size", [PHONE, DESKTOP], ids=["375", "1280"])
def test_a_panel_closed_mid_send_leaves_the_doubt_in_the_chat(chats_page, size) -> None:  # noqa: ANN001
    page = chats_page
    tenant_id = page._qualify_e2e_tenant_id
    _with_history(page, size, "template")
    before = _whatsapp_outbox(tenant_id)
    send = _ready_to_send(page, "template")

    with _slow_failing_outbox(tenant_id, "whatsapp_outbox") as held:
        send()
        _wait(page, held, "the message to reach the outbox")
        _close_drawer_mid_send(page)
        assert held(), "the send failed before the panel was closed: the test proves nothing"
        _wait(page, lambda: not held(), "the send to fail")

    _chat_says(page, UNCONFIRMED_NOTICE)
    # «Adelante» brings the panel back with the same choice: it says the doubt too.
    page.go_forward()
    sheet = page.get_by_role("dialog")
    expect(sheet.locator(".rt-CalloutRoot").filter(has_text=UNCONFIRMED_NOTICE)).to_be_visible(
        timeout=20_000
    )
    assert _whatsapp_outbox(tenant_id) == before


@contextmanager
def _held_send() -> Iterator[tuple[Callable[[], bool], Callable[[], None]]]:
    """TEST database only: the next message to be queued waits until it is let through.
    Yields «is someone waiting?» and «let it queue»."""
    from sqlalchemy import create_engine, text
    from testdb import TEST_DEFAULTS  # on sys.path by the root conftest

    dsn = os.environ.get("QUALIFY_MIGRATION_DSN", TEST_DEFAULTS["QUALIFY_MIGRATION_DSN"])
    engine = create_engine(dsn)

    def waiting() -> bool:
        with engine.connect() as db:
            return bool(
                db.scalar(
                    text(
                        "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock'"
                        " AND datname = current_database()"
                    )
                )
            )

    with engine.connect() as db:
        database = db.scalar(text("SELECT current_database()"))
        assert database.endswith("_test"), f"refusing to lock a table of {database}"
        try:
            db.execute(text("LOCK TABLE whatsapp_outbox IN EXCLUSIVE MODE"))
            yield waiting, db.commit
        finally:
            db.rollback()  # nothing to undo once committed
    engine.dispose()


@pytest.mark.parametrize("size", [PHONE, DESKTOP], ids=["375", "1280"])
def test_a_message_queued_from_another_tab_is_not_left_ready_to_send(chats_page, size) -> None:  # noqa: ANN001
    page = chats_page
    tenant_id = page._qualify_e2e_tenant_id
    name = CONTACTS["template"]
    _with_history(page, size, "template")
    before = _whatsapp_outbox(tenant_id)
    send = _ready_to_send(page, "template")

    with _held_send() as (waiting, release):
        send()
        _wait(page, waiting, "the message to reach the outbox")
        page.evaluate(_JUMP_TO, "tab=comentarios")
        expect(page).to_have_url(re.compile("tab=comentarios"))
        expect(page.get_by_role("heading", name=name)).not_to_be_visible()
        release()
        _wait(page, lambda: len(_whatsapp_outbox(tenant_id)) > len(before), "the message to queue")

    page.wait_for_timeout(2_000)
    page.evaluate(_JUMP_TO, "chat=")
    page.get_by_role("button", name="Enviar un mensaje aprobado").click()
    sheet = page.get_by_role("dialog")
    expect(sheet.get_by_text(TEMPLATE_BODY).first).to_be_visible(timeout=20_000)
    page.wait_for_timeout(2_000)
    expect(sheet.get_by_role("button", name="Enviar", exact=True)).to_have_count(0)
    assert len(_whatsapp_outbox(tenant_id)) == len(before) + 1


@pytest.mark.parametrize("size", [PHONE, DESKTOP], ids=["375", "1280"])
def test_leaving_an_unconfirmed_message_for_the_list_warns_on_return(chats_page, size) -> None:  # noqa: ANN001
    page = chats_page
    tenant_id = page._qualify_e2e_tenant_id
    name = CONTACTS["template"]
    _with_history(page, size, "template")
    before = _whatsapp_outbox(tenant_id)
    send = _ready_to_send(page, "template")

    with _slow_failing_outbox(tenant_id, "whatsapp_outbox") as held:
        send()
        _wait(page, held, "the message to reach the outbox")
        _wait(page, lambda: not held(), "the send to fail")

    sheet = page.get_by_role("dialog")
    said = sheet.locator(".rt-CalloutRoot").filter(has_text=IN_DRAWER["template"])
    expect(said).to_be_visible(timeout=20_000)
    expect(page.locator(".rt-CalloutRoot").filter(has_text=UNCONFIRMED_NOTICE)).to_have_count(0)
    for _ in range(3):  # step 2 → step 1 → the chat → the list
        page.go_back()
        page.wait_for_timeout(1_500)
    expect(sheet).to_have_count(0)
    expect(page.get_by_role("heading", name=name)).not_to_be_visible()

    page.go_forward()
    expect(page.get_by_role("heading", name=name).first).to_be_visible(timeout=20_000)
    _chat_says(page, UNCONFIRMED_NOTICE)
    assert _whatsapp_outbox(tenant_id) == before


@pytest.mark.parametrize("size", [PHONE, DESKTOP], ids=["375", "1280"])
def test_an_unconfirmed_message_chosen_again_after_another_still_says_so(chats_page, size) -> None:  # noqa: ANN001
    page = chats_page
    tenant_id = page._qualify_e2e_tenant_id
    other = "Hola, ya tenemos tu pedido."
    _seed_template(tenant_id, "pedido_listo", other)
    _with_history(page, size, "template")
    before = _whatsapp_outbox(tenant_id)
    send = _ready_to_send(page, "template")

    with _slow_failing_outbox(tenant_id, "whatsapp_outbox") as held:
        send()
        _wait(page, held, "the message to reach the outbox")
        _wait(page, lambda: not held(), "the send to fail")

    sheet = page.get_by_role("dialog")
    expect(sheet.locator(".rt-CalloutRoot")).to_have_count(1, timeout=20_000)
    for body, doubt in ((other, False), (TEMPLATE_BODY, True)):
        sheet.get_by_role("button", name="Atrás").click()
        page.wait_for_timeout(1_000)
        sheet.get_by_text(body).first.click()
        expect(sheet.get_by_role("button", name="Enviar", exact=True)).to_be_visible()
        page.wait_for_timeout(1_000)
        said = sheet.locator(".rt-CalloutRoot").filter(has_text=UNCONFIRMED_NOTICE)
        expect(said).to_have_count(int(doubt))
    expect(page.locator(".rt-CalloutRoot").filter(has_text=UNCONFIRMED_NOTICE)).to_have_count(1)
    assert _whatsapp_outbox(tenant_id) == before
