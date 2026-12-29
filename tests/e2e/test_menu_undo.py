"""m-25434821: «Deshacer» in the menu editor, in a real browser — button, Ctrl+Z, 360 px."""

import os
import re
from pathlib import Path

import pytest

pytest.importorskip("playwright")

from playwright.sync_api import Locator, Page  # noqa: E402

from .conftest import expect  # noqa: E402
from .test_menu_order_form_upgrade import _seed  # noqa: E402

pytestmark = pytest.mark.e2e

_SHOTS = os.environ.get("QUALIFY_E2E_SHOTS", "")  # a folder: saves the screens for a UX review
UNDONE = "Deshicimos tu último cambio."
REMOVED = "Quitamos el paso"


def _header_undo(page: Page) -> Locator:
    """The list's «Deshacer», not the one a toast carries."""
    return page.get_by_role("button", name="Deshacer").and_(page.locator(".rt-Button"))


def _shot(page: Page, name: str) -> None:
    """The list with «Deshacer» in view, phone and desktop, dark (default) and light."""
    if not _SHOTS:
        return
    for scheme in ("dark", "light"):
        if scheme == "light":
            _toggle_theme(page)
        for device, size in (("360", (360, 800)), ("desktop", (1280, 800))):
            page.set_viewport_size({"width": size[0], "height": size[1]})
            _header_undo(page).scroll_into_view_if_needed()
            page.wait_for_timeout(500)
            page.screenshot(path=Path(_SHOTS) / f"{name}-{device}-{scheme}.png")
    _toggle_theme(page)
    page.set_viewport_size({"width": 360, "height": 800})


def _toggle_theme(page: Page) -> None:
    page.get_by_role("button", name="Cambiar entre tema claro y oscuro").first.click()


def test_undo_button_and_ctrl_z(chats_page: Page) -> None:
    page = chats_page
    _seed(page._qualify_e2e_tenant_id, two_buttons=False)
    base = re.match(r"https?://[^/]+", page.url)[0]
    page.set_viewport_size({"width": 360, "height": 800})
    page.goto(f"{base}/chats/ajustes/whatsapp")
    page.get_by_role("button", name="Más opciones (avanzado)").click(timeout=60_000)

    undo = _header_undo(page)
    toast = page.locator("[data-sonner-toast]").filter(has_text=UNDONE)
    steps = page.get_by_role("button", name="Quitar paso")
    title = page.get_by_label("Nombre del paso").or_(
        page.locator("xpath=//*[text()='Nombre del paso']/following-sibling::*//input")
    )
    expect(undo).to_be_disabled(timeout=30_000)
    box = undo.bounding_box()
    assert box["height"] >= 44, box
    assert box["x"] >= 0 and box["x"] + box["width"] <= 360, box
    assert page.evaluate("document.documentElement.scrollWidth") <= 360
    # The header of «Pasos» holds both buttons without spilling out of its card.
    header = undo.locator("xpath=../..")
    assert header.evaluate("e => e.scrollWidth <= e.clientWidth"), "header overflows"
    _shot(page, "disabled")
    start = steps.count()

    def toast_gone() -> None:
        for close in toast.locator("[data-close-button]").all():
            close.click()
        expect(toast).to_have_count(0, timeout=15_000)

    # Two changes: a new step, then its title.
    page.get_by_role("button", name="Agregar paso").click()
    page.get_by_role("menuitem", name="Texto").click()
    expect(steps).to_have_count(start + 1)
    title.fill("Promos del día")
    expect(page.get_by_role("radio", name=re.compile("Promos del día"))).to_be_visible()
    expect(undo).to_be_enabled()
    _shot(page, "enabled")

    # Remove a step others lead to («Horario», from the first step's button).
    horario = page.get_by_role("radio", name=re.compile(r"^Horario"))
    leads = page.get_by_role("radio", name=re.compile("^Saludo"))
    expect(leads).to_contain_text("Horario")
    before = leads.inner_text()
    body_of_row = horario.inner_text()
    horario.locator("xpath=..").get_by_role("button", name="Quitar paso").click()
    expect(horario).to_have_count(0)
    expect(leads).not_to_have_text(before, use_inner_text=True)

    removed = page.locator("[data-sonner-toast]").filter(has_text=REMOVED)
    expect(removed).to_be_visible()
    action = removed.get_by_role("button", name="Deshacer")
    expect(action).to_be_in_viewport()
    action.click()
    expect(toast).to_be_visible()
    if _SHOTS:  # the toast lasts a few seconds: only the phone, one shot per scheme
        for scheme in ("dark", "light"):
            if scheme == "light":
                _toggle_theme(page)
            page.wait_for_timeout(500)
            page.screenshot(path=Path(_SHOTS) / f"toast-360-{scheme}.png")
        _toggle_theme(page)
    expect(horario).to_have_text(body_of_row, use_inner_text=True)
    expect(leads).to_have_text(before, use_inner_text=True)
    horario.click()
    expect(page.locator("textarea").first).not_to_have_value("")
    toast_gone()

    # The header's own button, on another change.
    page.get_by_role("button", name="Agregar paso").click()
    page.get_by_role("menuitem", name="Texto").click()
    expect(steps).to_have_count(start + 2)
    undo.click()
    expect(toast).to_be_visible()
    expect(steps).to_have_count(start + 1)
    toast_gone()

    # Ctrl+Z inside a text field is the browser's own: no toast, our history untouched.
    horario.click()
    title.click()
    page.keyboard.press("Control+z")
    page.wait_for_timeout(2_000)
    expect(toast).to_have_count(0)
    expect(steps).to_have_count(start + 1)
    expect(undo).to_be_enabled()

    # With a dialog open it does nothing.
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
    page.get_by_role("button", name="Volver a Los 4 pasos").click()
    page.set_viewport_size({"width": 1280, "height": 800})  # the side menu is hidden on a phone
    page.get_by_role("link", name="Ajustes de chats").first.click()
    expect(page).not_to_have_url(re.compile("/whatsapp$"))
    page.go_back()
    more = page.get_by_role("button", name="Más opciones (avanzado)")
    expect(more.or_(undo)).to_be_visible(timeout=60_000)
    if more.is_visible():
        more.click()
    # The screen reloaded the menu (history empty): make two changes of different keys.
    expect(undo).to_be_visible()
    count = steps.count()
    for _ in range(2):
        page.get_by_role("button", name="Agregar paso").click()
        page.get_by_role("menuitem", name="Texto").click()
        count += 1
        expect(steps).to_have_count(count)
    page.locator("body").click(position={"x": 2, "y": 2})
    page.evaluate("document.activeElement && document.activeElement.blur()")
    page.keyboard.press("Control+z")
    expect(toast).to_be_visible()
    page.wait_for_timeout(2_000)
    expect(steps).to_have_count(count - 1)
