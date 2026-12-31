"""m-25434832: the steps of the menu say how the order form is and what happens when a customer
orders: in the card of the step and in its editor, on a phone and on a computer.

`whatsapp-graph` (`stubs/switches_fake.py`) stands for Meta, so the form is published for real
in this run's database and nothing leaves the machine. Pictures when `QUALIFY_E2E_SHOTS` is
set."""

from __future__ import annotations

import os
import re
import uuid
from pathlib import Path

import pytest

pytest.importorskip("playwright")

from playwright.sync_api import Locator, Page  # noqa: E402

from .conftest import FAKE_ENV, SWITCHES_DIR, expect  # noqa: E402
from .test_menu_map import (  # noqa: E402
    _CARD,
    _canvas,
    _looks_right,
    _panel,
    _toggle_theme,
)
from .test_menu_map_ai import _both_themes  # noqa: E402

FAKE_ENV["QUALIFY_MENU_MAP"] = "view"
FAKE_ENV["QUALIFY_MENU_MAP_TENANTS"] = "all"

pytestmark = pytest.mark.e2e

_SHOTS = os.environ.get("QUALIFY_E2E_SHOTS", "")

MISSING = "Todavía no tienes tu formulario de pedido"
READY = "Tu formulario está listo. Falta publicar tu menú para que tus clientes lo vean."
LOOSE = "Tu formulario todavía no está conectado a tu menú."
NOT_CONNECTED = "Tu formulario está listo, pero todavía no está conectado a tu menú."
BEFORE = "Antes de pasarte el chat, le preguntamos cómo quiere pagar."
INSTEAD = "recibe esa información en lugar de este mensaje."


def _picture(page: Page, name: str) -> None:
    if _SHOTS:
        page.wait_for_timeout(500)
        page.screenshot(path=Path(_SHOTS) / f"{name}.png", full_page=True)


def _shot(page: Page, name: str, seen: Locator | None = None) -> None:
    """`seen`: what the picture is about, brought to the middle."""
    if not _SHOTS:
        return
    if seen:
        seen.evaluate("e => e.scrollIntoView({block: 'center'})")
    if page.viewport_size["width"] < 1280:  # the theme button is behind the map
        page.wait_for_timeout(500)
        return _both_themes(page, name)
    for scheme in ("dark", "light"):
        if scheme == "light":
            _toggle_theme(page)
        _picture(page, f"{name}-{scheme}")
    _toggle_theme(page)


def _seed(tenant_id: uuid.UUID, *, connected: bool, flow_status: str) -> None:
    """The demo menu, which ends in a person after the summary, plus the form step.
    `flow_status`: what WhatsApp says of the number's form; "" = it has none."""
    from qualify_api.whatsapp.menus import PostgresMenuRepository
    from qualify_api.whatsapp.menus.examples import BIANKI_DEMO_MENU
    from qualify_api.whatsapp.menus.schema import MenuDefinition
    from qualify_api.whatsapp.models import WhatsAppFlow, WhatsAppPhoneNumber
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import select

    data = BIANKI_DEMO_MENU.model_dump(mode="json")
    data["nodes"]["formulario"] = {
        "kind": "flow",
        "title": "Formulario de pedido",
        "body": "Pide aquí",
        "cta": "Hacer pedido",
    }
    if connected:
        data["nodes"]["inicio"]["options"][2] = {
            "id": "pedir",
            "label": "Pedir",
            "next": "formulario",
        }
    with tenant_session(tenant_id) as session:
        phone_id, brand_id, waba_id = session.execute(
            select(
                WhatsAppPhoneNumber.id, WhatsAppPhoneNumber.brand_id, WhatsAppPhoneNumber.waba_id
            )
        ).one()
        if flow_status:
            session.add(
                WhatsAppFlow(
                    id=uuid.uuid4(),
                    tenant_id=tenant_id,
                    phone_number_row_id=phone_id,
                    waba_id=waba_id,
                    meta_flow_id=f"e2e-{uuid.uuid4().hex}",
                    name="Pedido",
                    category="OTHER",
                    status=flow_status,
                    flow_json={"version": "7.3", "screens": []},
                    json_version="7.3",
                    pipeline_version="e2e",
                )
            )
    repo = PostgresMenuRepository()
    menu = repo.create_menu(
        tenant_id=tenant_id, phone_number_row_id=phone_id, name="Principal", brand_id=brand_id
    )
    repo.save_version(
        tenant_id=tenant_id,
        menu_id=menu.id,
        definition=MenuDefinition.model_validate(data),
        expected_latest=None,
    )


def _open_steps(page: Page, width: int, *, connected: bool = True, flow_status: str = "") -> None:
    from .chat_fixtures import seed_cash_method

    if os.environ.get("QUALIFY_E2E_BASE_URL") and not os.environ.get("QUALIFY_E2E_SWITCHES"):
        pytest.skip("the running app's QUALIFY_E2E_SWITCHES is needed here")
    tenant_id = page._qualify_e2e_tenant_id
    seed_cash_method(tenant_id)
    _seed(tenant_id, connected=connected, flow_status=flow_status)
    base = re.match(r"https?://[^/]+", page.url)[0]
    page.set_viewport_size({"width": width, "height": 800})
    page.goto(f"{base}/chats/ajustes/whatsapp")
    page.get_by_role("button", name="Más opciones (avanzado)").click(timeout=60_000)
    _canvas(page)
    page.wait_for_timeout(1_000)


def _open_step(page: Page, step: str, name: str) -> Locator:
    """The card, with its editor open."""
    if _panel(page).count():
        close = "Volver al mapa" if page.viewport_size["width"] < 1280 else "Cerrar panel"
        page.get_by_role("button", name=close).click()
        expect(_panel(page)).to_have_count(0)
    card = _go_to(page, step, name)
    page.keyboard.press("Enter")
    expect(page.locator("#whatsapp-menu-step-title")).to_be_focused()
    return card


def _publish_the_form(page: Page) -> None:
    """From the open form editor to «Listo», with Meta answering yes."""
    flag = SWITCHES_DIR / f"whatsapp-graph-{page._qualify_e2e_tenant_id}"
    drawer = page.get_by_role("dialog")
    drawer.get_by_role("button", name="Siguiente: probarlo").click()
    drawer.get_by_role("button", name="Siguiente: publicarlo").click()
    flag.touch()
    try:
        drawer.get_by_role("button", name="Publicar mi formulario").click()
        done = drawer.get_by_role("button", name="Listo")  # only once it is published
        expect(done).to_be_visible(timeout=60_000)
    finally:
        flag.unlink()
    done.click()
    expect(drawer).to_have_count(0)


def _fits(page: Page) -> None:
    assert page.evaluate(
        "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
    )


def _notes_fit(page: Page) -> None:
    """The height kept for each note of a card is enough for all its lines."""
    assert not page.evaluate(
        "[...document.querySelectorAll('.qm-said span')]"
        ".filter(e => e.scrollHeight > e.clientHeight + 1).map(e => e.innerText)"
    )


def _go_to(page: Page, step: str, name: str) -> Locator:
    page.get_by_role("combobox", name="Ir a…").click()
    page.get_by_role("option", name=re.compile(f"^{name}")).click()
    card = page.locator(_CARD.format(step))
    expect(card).to_be_focused()
    return card


def test_the_map_says_how_the_form_is_on_a_phone(chats_page: Page) -> None:
    page = chats_page
    _open_steps(page, 360)
    card = _go_to(page, "formulario", "Formulario de pedido")
    expect(card).to_contain_text(MISSING)
    _notes_fit(page)
    _shot(page, "mapa-360-falta")
    _open_step(page, "formulario", "Formulario de pedido")
    panel = _panel(page)
    make = panel.get_by_role("button", name="Armar mi formulario")
    expect(make).to_have_count(1)
    assert make.bounding_box()["height"] >= 43.5
    expect(panel.get_by_text("Tu cliente escribe lo que quiere.")).to_be_visible()
    expect(panel.get_by_role("listitem").filter(has_text="Te llega el pedido")).to_be_visible()
    _fits(page)
    _shot(page, "paso-360-falta", make)

    make.click()
    _publish_the_form(page)
    expect(panel.get_by_role("button", name="Cambiar mi formulario")).to_be_visible()
    expect(panel.get_by_text(READY)).to_be_visible()
    _shot(page, "paso-360-listo")
    expect(card).to_contain_text(READY)
    expect(card).not_to_contain_text(MISSING)

    _open_step(page, "direccion", "Pedir la dirección")
    expect(panel.get_by_text(BEFORE)).to_be_visible()
    _shot(page, "paso-360-antes-de-la-persona", panel.get_by_text(BEFORE))
    _open_step(page, "pedido_confirmado", "Pedido confirmado")
    expect(panel.get_by_text(INSTEAD)).to_be_visible()
    _fits(page)
    _shot(page, "paso-360-persona", panel.get_by_text(INSTEAD))


def test_the_map_says_how_the_form_is_and_is_told_when_it_changes(chats_page: Page) -> None:
    page = chats_page
    _open_steps(page, 1280)
    card = page.locator(_CARD.format("formulario"))
    expect(card).to_contain_text(MISSING)
    expect(page.locator(_CARD.format("direccion"))).to_contain_text(BEFORE)
    expect(page.locator(_CARD.format("pedido_confirmado"))).to_contain_text(INSTEAD)
    _looks_right(page)
    _notes_fit(page)
    _shot(page, "mapa-1280-falta")
    for step, name in (("direccion", "Pedir la dirección"), ("pedido_confirmado", "Pedido conf")):
        _go_to(page, step, name)
        page.wait_for_timeout(600)
        _shot(page, f"mapa-1280-{step}")

    _go_to(page, "formulario", "Formulario de pedido")
    page.keyboard.press("Enter")
    make = _panel(page).get_by_role("button", name="Armar mi formulario")
    expect(make).to_be_visible()
    _shot(page, "mapa-1280-editor")
    make.click()
    _publish_the_form(page)
    expect(card).to_contain_text(READY)
    expect(card).not_to_contain_text(MISSING)
    page.wait_for_timeout(1_000)
    _looks_right(page)
    _notes_fit(page)
    _shot(page, "mapa-1280-listo")
    # The numbered steps are in the editor of the step only.
    notes = page.locator(".qm-notes")
    expect(notes).to_contain_text("Tu cliente escribe lo que quiere.")
    expect(notes).not_to_contain_text("Tú le confirmas el total")


def test_a_form_whatsapp_blocked_can_be_read_whole(chats_page: Page) -> None:
    """The longest text of a card, whole there and in the editor, and no steps that would not
    happen."""
    page = chats_page
    _open_steps(page, 1280, flow_status="BLOCKED")
    _looks_right(page)
    card = _go_to(page, "formulario", "Formulario de pedido")
    expect(card).to_contain_text("WhatsApp bloqueó")
    expect(card).to_contain_text("Escríbenos y lo revisamos contigo.")
    _notes_fit(page)
    page.keyboard.press("Enter")
    expect(_panel(page).get_by_text("WhatsApp bloqueó")).to_be_visible()
    expect(_panel(page).get_by_role("button", name="Cambiar mi formulario")).to_have_count(0)
    expect(_panel(page).get_by_text("Tu cliente escribe lo que quiere.")).to_have_count(0)
    _shot(page, "mapa-1280-bloqueado", _panel(page).get_by_text("WhatsApp bloqueó"))


@pytest.mark.parametrize("width", [360, 1280])
def test_a_form_whatsapp_limited_is_marked_and_can_be_changed(chats_page: Page, width: int) -> None:
    page = chats_page
    _open_steps(page, width, flow_status="THROTTLED")
    _looks_right(page)
    card = _go_to(page, "formulario", "Formulario de pedido")
    expect(card).to_contain_text("WhatsApp limitó")
    expect(card).to_contain_text("toma ahí los pedidos que falten.")
    _notes_fit(page)
    page.wait_for_timeout(600)
    _shot(page, f"mapa-{width}-limitado")
    _open_step(page, "formulario", "Formulario de pedido")
    change = _panel(page).get_by_role("button", name="Cambiar mi formulario")
    expect(change).to_be_visible()
    _fits(page)
    _shot(page, f"paso-{width}-limitado", change)


@pytest.mark.parametrize("width", [360, 1280])
def test_a_loose_form_is_told_before_and_after_publishing(chats_page: Page, width: int) -> None:
    page = chats_page
    _open_steps(page, width, connected=False)
    _open_step(page, "formulario", "Formulario de pedido")
    _panel(page).get_by_role("button", name="Armar mi formulario").click()
    _publish_the_form(page)
    page.get_by_role("button", name="Volver al mapa" if width < 1280 else "Cerrar panel").click()
    page.get_by_role("button", name="Listo, ir a publicar").filter(visible=True).click()
    publish = page.get_by_role("button", name="Publicar en mi WhatsApp").first
    expect(publish).to_be_enabled()
    window = page.get_by_role("alertdialog")
    for scheme in ("dark", "light"):  # the theme button is out of reach behind the window
        publish.click()
        expect(window.get_by_text(LOOSE)).to_be_visible()
        expect(window.get_by_role("button", name="Sí, publicar")).to_be_enabled()
        _picture(page, f"publicar-{width}-suelto-{scheme}")
        window.get_by_role("button", name="Cancelar").click()
        expect(window).to_have_count(0)
        _toggle_theme(page)

    # Published like that, nobody gets the form: it is never told as working.
    publish.click()
    window.get_by_role("button", name="Sí, publicar").click()
    expect(window).to_have_count(0)
    expect(page.get_by_text("ya está activo en WhatsApp").first).to_be_visible()
    page.get_by_role("button", name="Más opciones (avanzado)").click()
    _canvas(page)
    page.wait_for_timeout(1_000)
    _looks_right(page)
    expect(_go_to(page, "formulario", "Formulario de pedido")).to_contain_text(NOT_CONNECTED)
    _notes_fit(page)
    page.wait_for_timeout(600)
    _shot(page, f"mapa-{width}-suelto-publicado")
    _open_step(page, "formulario", "Formulario de pedido")
    expect(page.get_by_text(LOOSE, exact=True)).to_have_count(0)  # said once, by the step
    _fits(page)
    connect = _panel(page).get_by_role("button", name="Usar mi formulario de pedido")
    expect(connect).to_have_count(1)
    assert connect.evaluate("e => e.scrollHeight <= e.clientHeight")  # a wrapped label fits
    _shot(page, f"paso-{width}-suelto-publicado", connect)
