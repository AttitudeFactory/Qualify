"""m-25422579: a WhatsApp send from a drawer of «Por responder» (a «+» pick, an approved
message, the payment notice) that fails once its chat is off screen says so in a toast
that names the contact, and the chat warns on return. With the chat still on screen the
failure stays inside the drawer. In a real browser, at phone and desktop widths.

Nothing is sent: no worker runs here, and the failing sends never reach the outbox.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable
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


def _seed_template(tenant_id: uuid.UUID) -> None:
    from qualify_api.whatsapp.models import WhatsAppTemplate
    from qualify_shared.db.session import tenant_session

    with tenant_session(tenant_id) as session:
        session.add(
            WhatsAppTemplate(
                id=uuid.uuid4(),
                tenant_id=tenant_id,
                waba_id="e2e-waba",
                name="retomar_pedido",
                language="es",
                category="utility",
                status="APPROVED",
                components=[{"type": "BODY", "text": TEMPLATE_BODY}],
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
