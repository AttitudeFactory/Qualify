"""The autosave of the menu editor in a real browser, on a phone and on a computer: what is typed is
there on coming back, also when the page is closed at once, and customers receive nothing of it
until it is published. The rules of the saver are in `Qualify/test_whatsapp_menu_autosave.py`."""

import re
import time
import uuid
from collections.abc import Iterator
from typing import Any

import pytest

pytest.importorskip("playwright")

from playwright.sync_api import Locator, Page  # noqa: E402

from .conftest import SWITCHES_DIR, expect  # noqa: E402
from .test_menu_map import _canvas, _errors, _save  # noqa: E402
from .test_menu_map_build import _real, _text  # noqa: E402
from .test_menu_map_panel import COMPUTER, PHONE, _close, _node, _open  # noqa: E402
from .test_menu_map_unpublished import _publish_newest, _ready_menu  # noqa: E402
from .test_menu_order_form_upgrade import _seed  # noqa: E402

pytestmark = pytest.mark.e2e

SAVED = "Guardado. Tus clientes todavía no ven estos cambios."
BACK = "Aquí están tus cambios sin publicar."
FAILED = "No pudimos guardar tus últimos cambios. No cierres esta página."
LINE = ".q-menu-save-line"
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


def _guarded(page: Page) -> bool:
    """Whether the browser would ask before closing."""
    return page.evaluate("() => window.qAsksToLeave()")


@SIZES
def test_what_is_typed_is_there_on_coming_back(chats_page: Page, size: tuple[int, int]) -> None:
    page = chats_page
    errors = _errors(page)
    tenant = _start(page, size)
    before, versions = _received(tenant), _versions(tenant)
    line = page.locator(LINE).filter(visible=True)
    box, field = line.bounding_box(), _greeting(page).bounding_box()

    _greeting(page).press_sequentially(" Hoy hay arepas.", delay=20)
    _says(page, SAVED)
    assert not _guarded(page)
    assert line.bounding_box()["height"] == box["height"], "the page jumps"
    assert _greeting(page).bounding_box()["y"] == field["y"]
    assert page.evaluate("document.documentElement.scrollWidth") <= size[0]
    expect(page.locator(f"{LINE} [role=alert]").first).to_be_empty()
    _stored(tenant, "Hoy hay arepas.")

    _enter(page)
    expect(_greeting(page)).to_have_value(re.compile("Hoy hay arepas."))
    _says(page, BACK)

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
    context = page.context
    _greeting(page).press_sequentially(" Última hora", delay=10)
    page.close()  # without the field being left, nor the pause
    _stored(tenant, "Última hora")
    assert len(context.pages) == 0


@SIZES
def test_going_to_another_app_sends_the_last_letters(
    chats_page: Page, size: tuple[int, int]
) -> None:
    page = chats_page
    tenant = _start(page, size)
    _greeting(page).press_sequentially(" Ya vuelvo", delay=10)
    page.evaluate(
        """() => {
          Object.defineProperty(document, 'visibilityState', {value: 'hidden', configurable: true});
          document.dispatchEvent(new Event('visibilitychange'));
        }"""
    )
    expect(_greeting(page)).to_be_focused()
    _stored(tenant, "Ya vuelvo")


@SIZES
def test_a_failure_is_said_and_can_be_retried(chats_page: Page, size: tuple[int, int]) -> None:
    page = chats_page
    tenant = _start(page, size)
    broken = SWITCHES_DIR / f"menu-autosave-fails-{tenant}"
    broken.touch()
    try:
        _greeting(page).press_sequentially(" Sin base", delay=10)
        alert = page.locator(f"{LINE} [role=alert]").filter(visible=True)
        expect(alert).to_have_text(FAILED, timeout=15_000)
        assert _guarded(page)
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
    other.goto(page.url)
    expect(_greeting(other)).to_be_visible(timeout=60_000)

    _greeting(page).press_sequentially(" Uno", delay=10)
    _says(page, SAVED)
    _greeting(other).press_sequentially(" Dos", delay=10)
    _says(other, "No estamos guardando: elige con cuál menú te quedas.")
    _stored(tenant, "Uno")
    other.get_by_role("button", name="Elegir", exact=True).click()
    expect(other.locator("#whatsapp-menu-save-conflict")).to_be_focused()
    other.get_by_role("button", name="Quedarme con lo mío").click()
    _says(other, SAVED)
    _stored(tenant, "Dos")

    page.bring_to_front()
    _greeting(page).press_sequentially(" Tres", delay=10)
    page.get_by_role("button", name="Usar lo que se guardó").click()
    expect(_greeting(page)).to_have_value(re.compile("Dos$"))


@SIZES
def test_publishing_is_what_customers_notice(chats_page: Page, size: tuple[int, int]) -> None:
    page = chats_page
    tenant = _start(page, size)
    versions = _versions(tenant)
    _greeting(page).press_sequentially(" Ya publicado", delay=10)
    _says(page, SAVED)
    assert "Ya publicado" not in _received(tenant)
    switch = SWITCHES_DIR / f"whatsapp-graph-{tenant}"
    switch.touch()
    try:
        for _ in range(3):
            page.get_by_role("button", name="Siguiente", exact=True).filter(visible=True).click()
            page.wait_for_timeout(500)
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
    _greeting(page).press_sequentially(" Sin guardar", delay=10)
    page.wait_for_timeout(4_000)
    assert _draft(tenant) is None and _guarded(page)
    expect(page.locator(LINE)).to_have_count(0)

    (SWITCHES_DIR / "menu-autosave").write_text("on", encoding="utf-8")
    page.evaluate("() => window.removeEventListener('beforeunload', window.__qWaGuard)")
    _enter(page)
    _greeting(page).press_sequentially(" Con borrador", delay=10)
    _stored(tenant, "Con borrador")
    (SWITCHES_DIR / "menu-autosave").write_text("off", encoding="utf-8")
    _enter(page)
    expect(_greeting(page)).to_have_value(re.compile("Con borrador"))
    _says(page, BACK)
