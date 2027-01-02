"""The autosave of the menu editor in a real browser, on a phone and on a computer: what is typed is
there on coming back, also when the page is closed at once, and customers receive nothing of it
until it is published. The rules of the saver are in `Qualify/test_whatsapp_menu_autosave.py`."""

import os
import re
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("playwright")

from playwright.sync_api import Locator, Page  # noqa: E402

from .conftest import SWITCHES_DIR, expect  # noqa: E402
from .test_inbox_whatsapp_drawers import _seed_product  # noqa: E402
from .test_menu_map import _canvas, _errors, _log_in, _save  # noqa: E402
from .test_menu_map_build import _real, _text  # noqa: E402
from .test_menu_map_panel import COMPUTER, PHONE, _close, _node, _open  # noqa: E402
from .test_menu_map_unpublished import _publish_newest, _ready_menu  # noqa: E402
from .test_menu_order_form_upgrade import _seed  # noqa: E402

pytestmark = pytest.mark.e2e

SAVED = "Guardado. Tus clientes todavía no ven estos cambios."
BACK = "Aquí están tus cambios sin publicar."
FAILED = "No pudimos guardar tus últimos cambios. No cierres esta página."
LINE = ".q-menu-save-line"
# Set to a directory to save a screenshot of each state (for a PR description).
_SHOTS = os.environ.get("QUALIFY_E2E_SHOTS", "")
# A `beforeunload` sent by hand would hang up Reflex's connection: the listeners are counted.
_LISTENERS = """(() => {
  const on = new Set(), add = window.addEventListener, remove = window.removeEventListener;
  window.addEventListener = function (type, f, ...rest) {
    if (type === 'beforeunload') on.add(f);
    return add.call(window, type, f, ...rest);
  };
  window.removeEventListener = function (type, f, ...rest) {
    if (type === 'beforeunload') on.delete(f);
    return remove.call(window, type, f, ...rest);
  };
  window.qAsksToLeave = () => on.has(window.__qWaGuard);
})()"""
SIZES = pytest.mark.parametrize("size", [PHONE, COMPUTER], ids=["360", "computer"])


@pytest.fixture(autouse=True)
def _switches() -> Iterator[None]:
    files = {"menu-map": "edit", "menu-autosave": "on", "menu-autosave-tenants": "all"}
    for name, value in files.items():
        (SWITCHES_DIR / name).write_text(value, encoding="utf-8")
    yield
    for name in files:
        (SWITCHES_DIR / name).unlink()


def _repo(tenant: uuid.UUID) -> tuple[Any, uuid.UUID, uuid.UUID]:
    from qualify_api.whatsapp.menus import PostgresMenuRepository
    from qualify_api.whatsapp.models import WhatsAppPhoneNumber
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import select

    with tenant_session(tenant) as session:
        phone = session.execute(select(WhatsAppPhoneNumber.id)).scalar_one()
    repo = PostgresMenuRepository()
    [menu] = repo.list_menus(tenant_id=tenant, phone_number_row_id=phone)
    return repo, phone, menu.id


def _draft(tenant: uuid.UUID) -> dict[str, Any] | None:
    repo, _phone, menu = _repo(tenant)
    return repo.get_draft(tenant_id=tenant, menu_id=menu).form


def _stored(tenant: uuid.UUID, text: str) -> None:
    """Wait until the draft holds `text`."""
    until = time.monotonic() + 15
    while text not in str(_draft(tenant)):
        assert time.monotonic() < until, f"{text!r} was not stored"
        time.sleep(0.2)


def _received(tenant: uuid.UUID) -> str:
    """The menu that answers customers, as the worker reads it."""
    repo, phone, _menu = _repo(tenant)
    live = repo.load_published_menu_for_phone(phone)
    assert live is not None
    return live[0].model_dump_json()


def _versions(tenant: uuid.UUID) -> int:
    repo, _phone, menu = _repo(tenant)
    return len(repo.list_versions(tenant_id=tenant, menu_id=menu))


def _start(page: Page, size: tuple[int, int]) -> uuid.UUID:
    tenant = page._qualify_e2e_tenant_id
    _seed(tenant, two_buttons=False)
    _save(tenant, _ready_menu())
    _publish_newest(tenant)
    page.set_viewport_size({"width": size[0], "height": size[1]})
    page.add_init_script(_LISTENERS)
    _enter(page)
    return tenant


def _enter(page: Page) -> None:
    base = re.match(r"https?://[^/]+", page.url)[0]
    page.goto(f"{base}/chats/ajustes/whatsapp")
    expect(_greeting(page)).to_be_visible(timeout=60_000)


def _greeting(page: Page) -> Locator:
    return page.get_by_label("Tu saludo", exact=True)


def _says(page: Page, text: str) -> None:
    expect(page.locator(LINE).filter(visible=True).last).to_have_text(re.compile(re.escape(text)))


def _shot(page: Page, size: tuple[int, int], name: str) -> None:
    if _SHOTS:
        where = "360" if size == PHONE else "desktop"
        page.screenshot(path=str(Path(_SHOTS) / f"autoguardado-{where}-{name}.png"))


def _place(page: Page) -> tuple[float, float]:
    """The height of the line, and how far under it the field starts."""
    line = page.locator(LINE).filter(visible=True).bounding_box()
    return line["height"], _greeting(page).bounding_box()["y"] - line["y"]


def _type(page: Page, text: str) -> None:
    """At the end of the greeting, as a person does."""
    _greeting(page).press("Control+End")
    _greeting(page).press_sequentially(text, delay=10)


def _to_settings(page: Page) -> None:
    """Within the app, where the page does not load again."""
    page.get_by_text("Ajustes de chats", exact=True).filter(visible=True).last.click()
    expect(_greeting(page)).to_have_count(0)


def _to_brand(page: Page) -> None:
    link = page.locator('a[href^="/brand"]').filter(visible=True)
    if not link.count():  # on a phone the editor's foot is where «Más» was
        _to_settings(page)
        page.locator("#q-more").click()  # its name carries a count
    link.first.click()
    page.wait_for_url(re.compile("/brand"))


def _next(page: Page) -> None:
    page.evaluate("document.activeElement.blur()")  # on a phone the foot is not there meanwhile
    page.get_by_role("button", name="Siguiente", exact=True).filter(visible=True).click()
    page.wait_for_timeout(500)


def _guarded(page: Page) -> bool:
    """Whether the browser would ask before closing."""
    return page.evaluate("() => window.qAsksToLeave()")


@SIZES
def test_what_is_typed_is_there_on_coming_back(chats_page: Page, size: tuple[int, int]) -> None:
    page = chats_page
    errors = _errors(page)
    tenant = _start(page, size)
    before, versions = _received(tenant), _versions(tenant)
    place = _place(page)

    _type(page, " Hoy hay arepas.")
    _says(page, SAVED)
    assert not _guarded(page)
    _shot(page, size, "saved")
    assert _place(page) == place, "the page jumps"
    assert page.evaluate("document.documentElement.scrollWidth") <= size[0]
    expect(page.locator(f"{LINE} [role=alert]").first).to_be_empty()
    _stored(tenant, "Hoy hay arepas.")

    _enter(page)
    expect(_greeting(page)).to_have_value(re.compile("Hoy hay arepas."))
    _says(page, SAVED)  # the same visit

    # In a step of the map, where on a phone the page is behind.
    page.get_by_role("button", name="Más opciones (avanzado)").click()
    _canvas(page)
    page.wait_for_timeout(1_000)
    _open(page, _node(page, "horario"), "Horario")
    _text(page).fill("Abrimos a las seis.")
    _says(page, SAVED)
    _close(page)
    expect(_node(page, "horario").locator(".qm-unpublished")).to_have_text("Sin publicar")
    _stored(tenant, "Abrimos a las seis.")

    assert _received(tenant) == before and _versions(tenant) == versions
    assert not _real(errors), errors


@SIZES
def test_closing_right_after_typing_loses_nothing(chats_page: Page, size: tuple[int, int]) -> None:
    page = chats_page
    tenant = _start(page, size)
    _type(page, " Última hora")
    page.close(run_before_unload=True)  # without the field being left, nor the pause
    _stored(tenant, "Última hora")


@SIZES
def test_going_to_another_app_sends_the_last_letters(
    chats_page: Page, size: tuple[int, int]
) -> None:
    page = chats_page
    tenant = _start(page, size)
    _type(page, " Ya vuelvo")
    page.evaluate(
        """() => {
          Object.defineProperty(document, 'visibilityState', {value: 'hidden', configurable: true});
          document.dispatchEvent(new Event('visibilitychange'));
        }"""
    )
    expect(_greeting(page)).to_be_focused()
    _stored(tenant, "Ya vuelvo")


@SIZES
def test_the_back_arrow_loses_nothing(chats_page: Page, size: tuple[int, int]) -> None:
    page = chats_page
    tenant = _start(page, size)
    here = page.url
    _type(page, " Me devolví")
    page.go_back()
    _stored(tenant, "Me devolví")
    page.goto(here)
    expect(_greeting(page)).to_have_value(re.compile("Me devolví$"), timeout=60_000)

    _to_settings(page)
    page.go_back()
    expect(_greeting(page)).to_have_value(re.compile("Me devolví$"), timeout=60_000)
    _type(page, " otra vez")
    page.go_forward()
    expect(_greeting(page)).to_have_count(0)
    _stored(tenant, "Me devolví otra vez")


@SIZES
@pytest.mark.parametrize("to", ["catalog", "payments", "brand"])
def test_leaving_for_another_screen(chats_page: Page, size: tuple[int, int], to: str) -> None:
    """Stored as a draft, also with something to fix, and the owner goes."""
    page = chats_page
    if to == "payments":  # offered when there is something to sell
        _seed_product(page._qualify_e2e_tenant_id)
    tenant = _start(page, size)
    versions = _versions(tenant)
    _greeting(page).fill("")
    _type(page, "Salgo un momento")
    if to == "brand":
        _to_brand(page)
    else:
        _next(page)
        _next(page)
        name = {"catalog": "Guardar y agregar mis productos", "payments": "Agregar formas de pago"}
        page.get_by_role("button", name=name[to]).filter(visible=True).click()
    page.wait_for_url(re.compile({"catalog": "/catalog", "payments": "pago"}.get(to, "/brand")))
    _stored(tenant, "Salgo un momento")
    assert _versions(tenant) == versions
    _enter(page)
    expect(_greeting(page)).to_have_value("Salgo un momento")


def test_logging_out_right_after_typing_loses_nothing(chats_page: Page) -> None:
    page = chats_page
    tenant = _start(page, COMPUTER)
    _type(page, " Cierro sesión")
    page.get_by_role("button", name="Salir", exact=True).filter(visible=True).first.click()
    page.wait_for_url(re.compile("/(login|brand)"))
    _stored(tenant, "Cierro sesión")


@SIZES
def test_a_failure_is_said_and_can_be_retried(chats_page: Page, size: tuple[int, int]) -> None:
    page = chats_page
    tenant = _start(page, size)
    broken = SWITCHES_DIR / f"menu-autosave-fails-{tenant}"
    broken.touch()
    place = _place(page)
    try:
        _type(page, " Sin base")
        alert = page.locator(f"{LINE} [role=alert]").filter(visible=True)
        expect(alert).to_have_text(FAILED, timeout=15_000)
        assert _guarded(page)
        _shot(page, size, "failed")
        assert _place(page) == place, "the page jumps"
        assert page.evaluate("document.documentElement.scrollWidth") <= size[0]
    finally:
        broken.unlink()
    page.get_by_role("button", name="Reintentar").filter(visible=True).click()
    _says(page, SAVED)
    _stored(tenant, "Sin base")
    assert not _guarded(page)


@SIZES
def test_two_tabs(chats_page: Page, size: tuple[int, int]) -> None:
    page = chats_page
    tenant = _start(page, size)
    other = page.context.new_page()
    other.set_viewport_size({"width": size[0], "height": size[1]})
    _type(page, " Cero")
    _stored(tenant, "Cero")
    other.goto(page.url)
    other._qualify_e2e_email = page._qualify_e2e_email
    _log_in(other)  # each tab has its own login
    expect(_greeting(other)).to_have_value(re.compile("Cero$"), timeout=60_000)
    _says(other, BACK)

    _type(page, " Uno")
    _says(page, SAVED)
    _type(other, " Dos")
    _says(other, "No estamos guardando: elige con cuál menú te quedas.")
    expect(_greeting(other)).to_be_focused()  # they may still be typing
    _shot(other, size, "choose")
    _stored(tenant, "Uno")
    other.get_by_role("button", name="Elegir", exact=True).click()
    expect(other.locator("#whatsapp-menu-save-conflict")).to_be_focused()
    _shot(other, size, "conflict")
    other.get_by_role("button", name="Quedarme con lo mío").click()
    _says(other, SAVED)
    _stored(tenant, "Dos")

    page.bring_to_front()
    _type(page, " Tres")
    page.get_by_role("button", name="Usar lo que se guardó").click()
    expect(_greeting(page)).to_have_value(re.compile("Dos$"))


@SIZES
def test_publishing_is_what_customers_notice(chats_page: Page, size: tuple[int, int]) -> None:
    page = chats_page
    tenant = _start(page, size)
    versions = _versions(tenant)
    _type(page, " Ya publicado")
    _says(page, SAVED)
    assert "Ya publicado" not in _received(tenant)
    switch = SWITCHES_DIR / f"whatsapp-graph-{tenant}"
    switch.touch()
    try:
        for _ in range(3):
            _next(page)
        publish = page.get_by_role("button", name="Publicar en mi WhatsApp")
        publish.filter(visible=True).first.click()
        window = page.get_by_role("alertdialog")
        window.get_by_role("button", name="Sí, publicar").click()
        expect(page.get_by_text("ya está activo en WhatsApp").first).to_be_visible()
    finally:
        switch.unlink()
    assert "Ya publicado" in _received(tenant)
    assert _versions(tenant) == versions + 1 and _draft(tenant) is None


def test_off_nothing_changes_and_a_draft_still_opens(chats_page: Page) -> None:
    page = chats_page
    (SWITCHES_DIR / "menu-autosave").write_text("off", encoding="utf-8")
    tenant = _start(page, PHONE)
    expect(page.locator(LINE)).to_have_count(0)
    _type(page, " Sin guardar")
    page.wait_for_timeout(4_000)
    assert _draft(tenant) is None and _guarded(page)
    expect(page.locator(LINE)).to_have_count(0)

    (SWITCHES_DIR / "menu-autosave").write_text("on", encoding="utf-8")
    page.evaluate("() => window.removeEventListener('beforeunload', window.__qWaGuard)")
    _enter(page)
    _type(page, " Con borrador")
    _stored(tenant, "Con borrador")
    (SWITCHES_DIR / "menu-autosave").write_text("off", encoding="utf-8")
    _enter(page)
    expect(_greeting(page)).to_have_value(re.compile("Con borrador"))
    _says(page, SAVED)
