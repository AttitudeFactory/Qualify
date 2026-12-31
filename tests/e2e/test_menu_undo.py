"""m-25434821: «Deshacer» in the menu editor, in a real browser — button, Ctrl+Z, 360 px."""

import os
import re
from pathlib import Path

import pytest

pytest.importorskip("playwright")

from playwright.sync_api import Locator, Page  # noqa: E402

from .conftest import FAKE_ENV, expect  # noqa: E402
from .test_menu_map import _CARD, _canvas, _leave, _panel  # noqa: E402
from .test_menu_map_ai import _both_themes  # noqa: E402
from .test_menu_order_form_upgrade import _seed  # noqa: E402

FAKE_ENV["QUALIFY_MENU_MAP"] = "view"
FAKE_ENV["QUALIFY_MENU_MAP_TENANTS"] = "all"

pytestmark = pytest.mark.e2e

_SHOTS = os.environ.get("QUALIFY_E2E_SHOTS", "")  # a folder: saves the screens for a UX review
UNDONE = "Deshicimos tu último cambio."
REMOVED = "Quitamos el paso"


def _header_undo(page: Page) -> Locator:
    """The map's «Deshacer», not the one a toast carries."""
    return page.get_by_role("button", name="Deshacer").and_(page.locator(".rt-Button"))


def _open_step(page: Page, name: str) -> None:
    page.get_by_role("combobox", name="Ir a…").click()
    page.get_by_role("option", name=re.compile(f"^{name}")).click()
    page.wait_for_timeout(700)
    page.locator(".qm-edit").click()
    expect(page.locator("#whatsapp-menu-step-title")).to_be_focused()


def _to_map(page: Page) -> None:
    page.get_by_role("button", name="Volver al mapa").click()
    expect(_panel(page)).to_have_count(0)


def test_undo_button_and_ctrl_z(chats_page: Page) -> None:
    page = chats_page
    _seed(page._qualify_e2e_tenant_id, two_buttons=False)
    base = re.match(r"https?://[^/]+", page.url)[0]
    page.set_viewport_size({"width": 360, "height": 800})
    page.goto(f"{base}/chats/ajustes/whatsapp")
    advanced = page.get_by_role("button", name="Más opciones (avanzado)")
    advanced.click(timeout=60_000)
    _canvas(page)

    undo = _header_undo(page)
    toast = page.locator("[data-sonner-toast]").filter(has_text=UNDONE)
    steps = page.locator(".react-flow__node-step")
    title = (
        _panel(page)
        .get_by_label("Nombre del paso")
        .or_(
            _panel(page).locator("xpath=//*[text()='Nombre del paso']/following-sibling::*//input")
        )
    )
    expect(undo).to_be_disabled(timeout=30_000)
    box = undo.bounding_box()
    assert box["height"] >= 43.5, box
    assert box["x"] >= 0 and box["x"] + box["width"] <= 360, box
    assert page.evaluate("document.querySelector('.q-map-view').scrollWidth") <= 360
    if _SHOTS:
        _both_themes(page, "deshacer-360-apagado")
    start = steps.count()

    def toast_gone() -> None:
        for close in toast.locator("[data-close-button]").all():
            close.click()
        expect(toast).to_have_count(0, timeout=15_000)

    def add() -> None:
        had = steps.count()
        page.get_by_role("button", name="Agregar paso").click()
        page.get_by_role("menuitem", name="Texto").click()
        expect(steps).to_have_count(had + 1)
        expect(_panel(page).locator("textarea").first).to_be_focused()  # it asks for its text

    # Two changes: a new step, then its title.
    add()
    title.fill("Promos del día")
    _to_map(page)
    expect(steps.filter(has_text="Promos del día")).to_have_count(1)
    expect(undo).to_be_enabled()
    if _SHOTS:
        _both_themes(page, "deshacer-360-prendido")

    # Remove a step others lead to («Horario», from the first step's button).
    horario = page.locator(_CARD.format("horario"))
    leads = page.locator(_CARD.format("inicio"))
    expect(leads).to_contain_text("Horario")
    before = leads.get_attribute("aria-label")
    card = horario.get_attribute("aria-label")
    _open_step(page, "Horario")
    _panel(page).get_by_role("button", name="Quitar este paso").click()
    expect(horario).to_have_count(0)
    expect(_panel(page)).to_have_count(0)
    expect(leads).not_to_have_attribute("aria-label", before)

    removed = page.locator("[data-sonner-toast]").filter(has_text=REMOVED)
    expect(removed).to_be_visible()
    action = removed.get_by_role("button", name="Deshacer")
    expect(action).to_be_in_viewport()
    action.click()
    expect(toast).to_be_visible()
    if _SHOTS:
        page.wait_for_timeout(500)
        page.screenshot(path=Path(_SHOTS) / "deshacer-360-aviso.png")
    expect(horario).to_have_attribute("aria-label", card)
    expect(leads).to_have_attribute("aria-label", before)
    toast_gone()
    _open_step(page, "Horario")
    expect(_panel(page).locator("textarea").first).not_to_have_value("")
    _to_map(page)

    # The map's own button, on another change.
    add()
    _to_map(page)
    expect(steps).to_have_count(start + 2)
    undo.click()
    expect(toast).to_be_visible()
    expect(steps).to_have_count(start + 1)
    toast_gone()

    # Ctrl+Z inside a text field is the browser's own: no toast, our history untouched.
    _open_step(page, "Horario")
    title.click()
    page.keyboard.press("Control+z")
    page.wait_for_timeout(2_000)
    expect(toast).to_have_count(0)
    expect(steps).to_have_count(start + 1)
    _to_map(page)
    expect(undo).to_be_enabled()

    # With a dialog open it does nothing.
    page.set_viewport_size({"width": 1280, "height": 800})  # behind the map on a phone
    _canvas(page)
    page.get_by_role("button", name=re.compile("^Más opciones del menú")).click()
    page.get_by_role("menuitem", name="Eliminar este menú").click()
    dialog = page.get_by_role("alertdialog")
    expect(dialog).to_be_visible()
    page.keyboard.press("Control+z")
    page.wait_for_timeout(2_000)
    expect(toast).to_have_count(0)
    dialog.get_by_role("button", name="Cancelar").click()
    expect(dialog).to_have_count(0)
    expect(steps).to_have_count(start + 1)

    # Leaving and coming back must not leave two key listeners behind.
    _leave(page)
    page.get_by_role("link", name="Ajustes de chats").first.click()
    expect(page).not_to_have_url(re.compile("/whatsapp$"))
    page.go_back()
    expect(advanced.or_(undo).first).to_be_visible(timeout=60_000)
    if advanced.is_visible():
        advanced.click()
    _canvas(page)
    # The screen reloaded the menu (history empty): make two changes of different keys.
    expect(undo).to_be_visible()
    for _ in range(2):
        add()
    count = steps.count()
    page.locator("body").click(position={"x": 2, "y": 2})
    page.evaluate("document.activeElement && document.activeElement.blur()")
    page.keyboard.press("Control+z")
    expect(toast).to_be_visible()
    page.wait_for_timeout(2_000)
    expect(steps).to_have_count(count - 1)
