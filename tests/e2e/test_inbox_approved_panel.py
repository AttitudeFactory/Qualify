"""The approved message's panel of an expired chat stays closed once closed, and «atrás»
takes one press per step.

Seeded by `chat_fixtures` plus two approved messages. Nothing is sent: «Enviar» only queues,
and no worker runs here.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from .conftest import expect
from .test_inbox_drafts import DESKTOP, PHONE
from .test_inbox_whatsapp_chat import _list, _row, _thread_ready

pytestmark = pytest.mark.e2e

FIRST = "Hola, seguimos atentos a tu pedido."
SECOND = "Hola, tenemos novedades para ti."
OPENER = "Enviar un mensaje aprobado"
PANEL = re.compile(r"flujo=mensaje-chat")
SIZES = pytest.mark.parametrize("size", [PHONE, DESKTOP], ids=["375", "1280"])


def _seed_templates(tenant_id: uuid.UUID) -> None:
    from qualify_api.whatsapp.models import WhatsAppTemplate
    from qualify_shared.db.session import tenant_session

    with tenant_session(tenant_id) as session:
        for name, body in (("retomar_pedido", FIRST), ("novedades", SECOND)):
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


def _queued(tenant_id: uuid.UUID) -> int:
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import text

    with tenant_session(tenant_id) as session:
        return session.execute(text("select count(*) from whatsapp_outbox")).scalar_one()


def _expired_chat(page, size: dict[str, int]):  # noqa: ANN001, ANN202
    page.set_viewport_size(size)
    _seed_templates(page._qualify_e2e_tenant_id)
    _list(page, "&filtro=cerrados")
    _row(page, "Pedro Díaz").click()
    _thread_ready(page)
    expect(page.get_by_role("button", name=OPENER)).to_be_visible(timeout=20_000)
    page.wait_for_timeout(800)
    return page.get_by_role("dialog")


def _open(page, step: int = 2, body: str = FIRST):  # noqa: ANN001, ANN202
    page.get_by_role("button", name=OPENER).click()
    dialog = page.get_by_role("dialog")
    expect(page).to_have_url(re.compile(r"flujo=mensaje-chat&paso=[12]"), timeout=20_000)
    page.wait_for_timeout(1_000)
    # ✕ keeps the choice: opened again it may already be on «Revisa el mensaje»
    if step == 2 and dialog.get_by_text("Paso 1 de 2").count():
        _choose(page, body)
    return dialog


def _choose(page, body: str) -> None:  # noqa: ANN001
    page.get_by_role("dialog").get_by_text(body).first.click()
    expect(page).to_have_url(re.compile(r"flujo=mensaje-chat&paso=2"), timeout=20_000)
    page.wait_for_timeout(500)


def _button(page, name: str):  # noqa: ANN001, ANN202
    return page.get_by_role("dialog").get_by_role("button", name=name, exact=True)


def _stays_closed(page) -> None:  # noqa: ANN001
    expect(page.get_by_role("dialog")).to_have_count(0, timeout=20_000)
    expect(page).not_to_have_url(PANEL)
    page.wait_for_timeout(3_000)
    expect(page.get_by_role("dialog")).to_have_count(0)
    expect(page).not_to_have_url(PANEL)
    # the chat it was opened from is still there
    expect(page.get_by_role("button", name=OPENER)).to_be_visible()


@SIZES
def test_each_way_of_closing_closes_it_from_step_two(chats_page, size) -> None:  # noqa: ANN001
    page = chats_page
    _expired_chat(page, size)

    _open(page)
    _button(page, "Cerrar").click()
    _stays_closed(page)

    _open(page)  # and it opens again
    page.keyboard.press("Escape")
    _stays_closed(page)

    _open(page)
    page.get_by_role("dialog").get_by_role("button", name="Atrás").click()
    expect(page).to_have_url(re.compile(r"paso=1"), timeout=20_000)
    page.wait_for_timeout(500)
    _button(page, "Cancelar").click()
    _stays_closed(page)


@SIZES
def test_another_message_after_going_back_still_closes(chats_page, size) -> None:  # noqa: ANN001
    page = chats_page
    _expired_chat(page, size)
    _open(page)
    page.get_by_role("dialog").get_by_role("button", name="Atrás").click()
    expect(page).to_have_url(re.compile(r"paso=1"), timeout=20_000)
    page.wait_for_timeout(500)

    _choose(page, SECOND)
    _button(page, "Cerrar").click()

    _stays_closed(page)


@SIZES
def test_browser_back_takes_one_press_per_step(chats_page, size) -> None:  # noqa: ANN001
    page = chats_page
    dialog = _expired_chat(page, size)
    for _ in range(2):
        _open(page)
        page.evaluate("history.back()")
        expect(page).to_have_url(re.compile(r"paso=1"), timeout=20_000)
        expect(dialog.get_by_text(SECOND).first).to_be_visible()
        page.wait_for_timeout(2_000)
        page.evaluate("history.back()")
        _stays_closed(page)


@SIZES
def test_a_message_that_went_leaves_nothing_to_send_again(chats_page, size) -> None:  # noqa: ANN001
    page = chats_page
    _expired_chat(page, size)
    before = _queued(page._qualify_e2e_tenant_id)
    _open(page)

    _button(page, "Enviar").click()

    _stays_closed(page)
    page.reload()
    _thread_ready(page)
    page.wait_for_timeout(4_000)
    expect(page.get_by_role("dialog")).to_have_count(0)
    assert _queued(page._qualify_e2e_tenant_id) == before + 1


def test_a_reload_on_step_two_reopens_it_and_it_still_closes(chats_page) -> None:  # noqa: ANN001
    page = chats_page
    _expired_chat(page, PHONE)
    _open(page)

    page.reload()

    expect(page.get_by_role("dialog").get_by_text("Paso 2 de 2")).to_be_visible(timeout=40_000)
    page.wait_for_timeout(2_000)
    _button(page, "Cerrar").click()
    _stays_closed(page)


def _close_window_of(tenant_id: uuid.UUID, thread_id: str) -> None:
    from qualify_api.inbox.models import Thread
    from qualify_shared.db.session import tenant_session

    with tenant_session(tenant_id) as session:
        row = session.get(Thread, uuid.UUID(thread_id))
        row.last_inbound_at = datetime.now(UTC) - timedelta(days=3)


@SIZES
@pytest.mark.parametrize("step", [1, 2, 3])
@pytest.mark.parametrize("leave", ["close", "back"])
def test_the_plus_panel_hands_over_to_it_and_it_stays_open(
    chats_page, size, step, leave, tmp_path
) -> None:  # noqa: ANN001, E501
    """«+» › a photo from the phone; the window closes before «Enviar» (refused, nothing
    queued), and «Enviar un mensaje aprobado» is tapped from each step of that panel."""
    from PIL import Image

    page = chats_page
    page.set_viewport_size(size)
    _seed_templates(page._qualify_e2e_tenant_id)
    _list(page, "&filtro=abiertos")
    _row(page, "Laura Gómez").click()
    _thread_ready(page)
    photo = tmp_path / "foto.jpg"
    Image.new("RGB", (800, 800), "#aa5533").save(photo)

    page.get_by_role("button", name="Enviar algo al cliente").click()
    page.get_by_role("menuitem", name=re.compile("Fotos y videos")).click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_text(re.compile("celular")).first.click()
    page.wait_for_timeout(800)
    dialog.locator("input[type=file]").set_input_files(str(photo))
    expect(page).to_have_url(re.compile(r"flujo=enviar&paso=3"), timeout=20_000)
    page.wait_for_timeout(800)
    _close_window_of(page._qualify_e2e_tenant_id, page._qualify_e2e_chats["whatsapp_open"])
    before = _queued(page._qualify_e2e_tenant_id)
    _button(page, "Enviar").click()
    handover = dialog.get_by_role("button", name=OPENER)
    expect(handover).to_be_visible(timeout=20_000)
    for now in range(3, step, -1):
        dialog.get_by_role("button", name="Atrás").click()
        expect(page).to_have_url(re.compile(rf"paso={now - 1}"), timeout=20_000)
        page.wait_for_timeout(500)

    handover.click()

    expect(page.get_by_role("dialog").get_by_text("Paso 1 de 2")).to_be_visible(timeout=20_000)
    page.wait_for_timeout(3_000)
    expect(page.get_by_role("dialog")).to_have_count(1)
    expect(page.get_by_role("dialog").get_by_text("Paso 1 de 2")).to_be_visible()
    expect(page).to_have_url(re.compile(r"flujo=mensaje-chat&paso=1"))
    assert _queued(page._qualify_e2e_tenant_id) == before
    # two more entries of the page, as one history pop made: it stays
    page.evaluate("dispatchEvent(new PopStateEvent('popstate'))")
    page.wait_for_timeout(50)
    page.evaluate("dispatchEvent(new PopStateEvent('popstate'))")
    page.wait_for_timeout(3_000)
    expect(page.get_by_role("dialog").get_by_text("Paso 1 de 2")).to_be_visible()

    if leave == "close":  # one press, back to the chat
        _button(page, "Cerrar").click()
    else:  # one press per step
        _choose(page, FIRST)
        page.evaluate("history.back()")
        expect(page).to_have_url(re.compile(r"paso=1"), timeout=20_000)
        expect(page.get_by_role("dialog").get_by_text("Paso 1 de 2")).to_be_visible()
        page.wait_for_timeout(2_000)
        page.evaluate("history.back()")

    _stays_closed(page)
    expect(page).not_to_have_url(re.compile(r"flujo="))
    expect(page).to_have_url(re.compile(r"chat="))


@SIZES
def test_browser_forward_never_brings_back_a_message_that_went(chats_page, size) -> None:  # noqa: ANN001
    page = chats_page
    _expired_chat(page, size)
    before = _queued(page._qualify_e2e_tenant_id)
    _open(page)
    _button(page, "Enviar").click()
    _stays_closed(page)

    for _ in range(3):
        page.evaluate("history.forward()")
        page.wait_for_timeout(2_000)
        _stays_closed(page)
    assert _queued(page._qualify_e2e_tenant_id) == before + 1

    # asked for on purpose, it opens at step 1 and a second send works
    page.get_by_role("button", name=OPENER).click()
    expect(page.get_by_role("dialog").get_by_text("Paso 1 de 2")).to_be_visible(timeout=20_000)
    page.wait_for_timeout(1_000)
    _choose(page, FIRST)
    _button(page, "Enviar").click()
    _stays_closed(page)
    assert _queued(page._qualify_e2e_tenant_id) == before + 2
