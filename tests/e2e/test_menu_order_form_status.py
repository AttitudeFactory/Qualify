"""m-25434832: the steps of the menu say how the order form is and what happens when a customer
orders: in the list on a phone, and in the list and the map on a computer.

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

from playwright.sync_api import Page  # noqa: E402

from .conftest import FAKE_ENV, SWITCHES_DIR, expect  # noqa: E402
from .test_menu_map import _CARD, _canvas, _looks_right, _panel, _toggle_theme  # noqa: E402

FAKE_ENV["QUALIFY_MENU_MAP"] = "view"

pytestmark = pytest.mark.e2e

_SHOTS = os.environ.get("QUALIFY_E2E_SHOTS", "")

MISSING = "Todavía no tienes tu formulario de pedido"
READY = "Tu formulario está listo. Falta publicar tu menú para que tus clientes lo vean."
LOOSE = "Tu formulario todavía no está conectado a tu menú."
BEFORE = "Antes de pasarte el chat, le preguntamos cómo quiere pagar."
INSTEAD = "recibe esa información en lugar de este mensaje."


def _shot(page: Page, name: str) -> None:
    if not _SHOTS:
        return
    Path(_SHOTS).mkdir(parents=True, exist_ok=True)
    for scheme in ("dark", "light"):
        if scheme == "light":
            _toggle_theme(page)
        page.wait_for_timeout(500)
        page.screenshot(path=Path(_SHOTS) / f"{name}-{scheme}.png", full_page=True)
    _toggle_theme(page)


def _seed(tenant_id: uuid.UUID, *, connected: bool) -> None:
    """The demo menu, which ends in a person after the summary, plus the form step."""
    from qualify_api.whatsapp.menus import PostgresMenuRepository
    from qualify_api.whatsapp.menus.examples import BIANKI_DEMO_MENU
    from qualify_api.whatsapp.menus.schema import MenuDefinition
    from qualify_api.whatsapp.models import WhatsAppPhoneNumber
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
        phone_id, brand_id = session.execute(
            select(WhatsAppPhoneNumber.id, WhatsAppPhoneNumber.brand_id)
        ).one()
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


def _open_steps(page: Page, width: int, *, connected: bool) -> None:
    from .chat_fixtures import seed_cash_method

    if os.environ.get("QUALIFY_E2E_BASE_URL") and not os.environ.get("QUALIFY_E2E_SWITCHES"):
        pytest.skip("the running app's QUALIFY_E2E_SWITCHES is needed here")
    tenant_id = page._qualify_e2e_tenant_id
    seed_cash_method(tenant_id)
    _seed(tenant_id, connected=connected)
    base = re.match(r"https?://[^/]+", page.url)[0]
    page.set_viewport_size({"width": width, "height": 800})
    page.goto(f"{base}/chats/ajustes/whatsapp")
    page.get_by_role("button", name="Más opciones (avanzado)").click(timeout=60_000)


def _publish_the_form(page: Page) -> None:
    """From the open form editor to «Listo», with Meta answering yes."""
    flag = SWITCHES_DIR / f"whatsapp-graph-{page._qualify_e2e_tenant_id}"
    drawer = page.get_by_role("dialog")
    drawer.get_by_role("button", name="Siguiente: probarlo").click()
    drawer.get_by_role("button", name="Siguiente: publicarlo").click()
    flag.touch()
    try:
        drawer.get_by_role("button", name="Publicar mi formulario").click()
        expect(drawer.get_by_text("Publicamos tu formulario.").first).to_be_visible(timeout=60_000)
    finally:
        flag.unlink()
    drawer.get_by_role("button", name="Listo").click()
    expect(drawer).to_have_count(0)


def _fits(page: Page) -> None:
    assert page.evaluate(
        "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
    )


def test_the_list_says_how_the_form_is_on_a_phone(chats_page: Page) -> None:
    page = chats_page
    _open_steps(page, 360, connected=True)
    row = page.get_by_role("radio", name=re.compile("^Formulario de pedido"))
    expect(row).to_contain_text(MISSING)
    expect(row).to_contain_text("Revisar")
    row.click()
    make = page.get_by_role("button", name="Armar mi formulario")
    expect(make).to_have_count(1)
    assert make.bounding_box()["height"] >= 43.5
    expect(page.get_by_text("Tu cliente escribe lo que quiere.")).to_be_visible()
    expect(page.get_by_role("listitem").filter(has_text="Te llega el pedido")).to_be_visible()
    _fits(page)
    _shot(page, "lista-360-falta")

    make.click()
    _publish_the_form(page)
    expect(row).to_contain_text(READY)
    expect(row).not_to_contain_text("Revisar")
    expect(page.get_by_role("button", name="Cambiar mi formulario")).to_be_visible()
    _shot(page, "lista-360-listo")

    page.get_by_role("radio", name=re.compile("^Pedir la dirección")).click()
    expect(page.get_by_text(BEFORE)).to_be_visible()
    _shot(page, "lista-360-antes-de-la-persona")
    page.get_by_role("radio", name=re.compile("^Pedido confirmado")).click()
    expect(page.get_by_text(INSTEAD)).to_be_visible()
    _fits(page)
    _shot(page, "lista-360-persona")


def test_the_map_says_how_the_form_is_and_is_told_when_it_changes(chats_page: Page) -> None:
    page = chats_page
    _open_steps(page, 1280, connected=True)
    row = page.get_by_role("radio", name=re.compile("^Formulario de pedido"))
    expect(row).to_contain_text(MISSING)
    row.click()
    _shot(page, "lista-1280-falta")
    page.get_by_role("radio", name="Mapa", exact=True).click()
    _canvas(page)
    card = page.locator(_CARD.format("formulario"))
    expect(card).to_contain_text(MISSING)
    expect(page.locator(_CARD.format("direccion"))).to_contain_text(BEFORE)
    expect(page.locator(_CARD.format("pedido_confirmado"))).to_contain_text(INSTEAD)
    page.wait_for_timeout(1_000)
    _looks_right(page)
    _shot(page, "mapa-1280-falta")

    page.get_by_role("combobox", name="Ir a un paso").click()
    page.get_by_role("option", name="Formulario de pedido").click()
    expect(card).to_be_focused()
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
    _shot(page, "mapa-1280-listo")


@pytest.mark.parametrize("width", [360, 1280])
def test_a_loose_form_is_told_before_publishing(chats_page: Page, width: int) -> None:
    page = chats_page
    _open_steps(page, width, connected=False)
    page.get_by_role("button", name="Armar mi formulario").first.click()
    _publish_the_form(page)
    publish = page.get_by_role("button", name="Publicar en mi WhatsApp").first
    expect(publish).to_be_enabled()
    publish.click()
    window = page.get_by_role("alertdialog")
    expect(window.get_by_text(LOOSE)).to_be_visible()
    expect(window.get_by_role("button", name="Sí, publicar")).to_be_enabled()
    _shot(page, f"publicar-{width}-suelto")
    window.get_by_role("button", name="Cancelar").click()
    expect(window).to_have_count(0)
