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
from .test_menu_map import _canvas, _errors, _log_in, _save, _toggle_theme  # noqa: E402
from .test_menu_map_build import _real, _text  # noqa: E402
from .test_menu_map_panel import COMPUTER, PHONE, _close, _node, _open  # noqa: E402
from .test_menu_map_unpublished import _publish_newest, _ready_menu  # noqa: E402
from .test_menu_order_form_upgrade import _seed  # noqa: E402
from .test_more_drawer_history import _second_business  # noqa: E402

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


def _shot(page: Page, size: tuple[int, int], name: str, part: str = "") -> None:
    if _SHOTS:
        where = "360" if size == PHONE else "desktop"
        page.screenshot(path=str(Path(_SHOTS) / f"autoguardado{part}-{where}-{name}.png"))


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


def _to_last(page: Page) -> None:
    for _ in range(3):
        _next(page)


def _button(page: Page, name: str) -> Locator:
    return page.get_by_role("button", name=name, exact=True).filter(visible=True)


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
        name = {"catalog": "Agregar mis productos", "payments": "Agregar formas de pago"}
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


def test_changing_business_right_after_typing(chats_page: Page) -> None:
    """What is not stored stops it once, and it is said."""
    first = chats_page
    tenant = _start(first, COMPUTER)
    second = _second_business(first)
    page = first.context.new_page()
    page.set_viewport_size({"width": COMPUTER[0], "height": COMPUTER[1]})
    base = re.match(r"https?://[^/]+", first.url)[0]

    def change() -> None:
        page.locator("#q-sidebar .q-biz-trigger").click()
        page.get_by_role("menuitem", name=second).click()

    def enter() -> None:
        page.goto(f"{base}/login")
        page.locator("#login-email").fill(first._qualify_e2e_email)
        page.locator("#login-password").fill("e2e-clave-segura")
        page.get_by_role("button", name="Entrar", exact=True).click()
        page.get_by_role("button", name="Arepera").click(timeout=30_000)
        page.wait_for_url(lambda url: "/login" not in url and "/elegir" not in url)
        page.goto(f"{base}/chats/ajustes/whatsapp")
        expect(_greeting(page)).to_be_visible(timeout=60_000)

    enter()
    _type(page, " Cambio ya")
    change()
    expect(page.locator("#q-sidebar .q-biz-trigger")).to_contain_text(second, timeout=30_000)
    _stored(tenant, "Cambio ya")

    page.close()
    page = first.context.new_page()
    page.set_viewport_size({"width": COMPUTER[0], "height": COMPUTER[1]})
    enter()
    broken = SWITCHES_DIR / f"menu-autosave-fails-{tenant}"
    broken.touch()
    try:
        _type(page, " Sin base")
        change()
        expect(page.get_by_text("así que sigues aquí")).to_be_visible(timeout=15_000)
        page.wait_for_timeout(700)  # it comes in moving
        _shot(page, COMPUTER, "switch-failed")
        expect(_greeting(page)).to_have_value(re.compile("Sin base$"))
        change()
        page.wait_for_url(re.compile("/cambiar"), wait_until="commit")
    finally:
        broken.unlink()


@SIZES
def test_a_failure_stays_in_sight(chats_page: Page, size: tuple[int, int]) -> None:
    """Under the header of the page, over nothing that is being typed in."""
    page = chats_page
    tenant = _start(page, size)
    broken = SWITCHES_DIR / f"menu-autosave-fails-{tenant}"
    broken.touch()
    try:
        _type(page, " Sin base")
        line = page.locator(LINE).filter(visible=True)
        expect(line).to_have_attribute("data-note", "failed", timeout=15_000)
        gap = _place(page)[1]
        assert line.get_attribute("data-pinned") is None
        page.evaluate("document.activeElement.blur()")
        _greeting(page).evaluate("e => e.scrollIntoView({block: 'start'})")
        expect(line).to_have_attribute("data-pinned", "")
        box = line.bounding_box()
        header = page.locator(".q-page-header").filter(visible=True).last.bounding_box()
        assert abs(box["y"] - header["y"] - header["height"]) <= 1, (box, header)
        retry = page.get_by_role("button", name="Reintentar").filter(visible=True)
        retry.click()
        _says(page, "Guardando…")
        assert line.bounding_box() == box, "the button moves away"
        _says(page, FAILED)
        assert _greeting(page).bounding_box()["y"] - box["y"] < gap, "the page did not scroll"
        _shot(page, size, "failed-scrolled")

        page.set_viewport_size({"width": size[0], "height": 480})  # as with the keyboard open
        page.mouse.move(size[0] / 2, 300)
        page.mouse.wheel(0, _greeting(page).bounding_box()["y"] - box["y"] - 10)  # under the line
        page.wait_for_timeout(500)
        at = _greeting(page).bounding_box()["y"]
        assert box["y"] < at < box["y"] + box["height"]
        _greeting(page).evaluate("e => e.focus({preventScroll: true})")
        expect(line).not_to_have_attribute("data-pinned", "")
        assert _greeting(page).bounding_box()["y"] == at, "the page jumps"

        # In a step of the map: on a phone under the head of its panel.
        page.set_viewport_size({"width": size[0], "height": size[1]})
        page.evaluate("document.activeElement.blur()")
        page.get_by_role("button", name="Más opciones (avanzado)").click()
        _canvas(page)
        page.wait_for_timeout(1_000)
        _open(page, _node(page, "horario"), "Horario")
        if size == PHONE:
            page.evaluate("document.activeElement.blur()")
            page.mouse.move(180, 400)
            page.mouse.wheel(0, 3_000)
            expect(line.last).to_have_attribute("data-pinned", "")
        page.wait_for_timeout(500)
        retry.last.click(trial=True)  # in sight, and nothing over it
        expect(retry.last).to_be_in_viewport(ratio=1)
        _shot(page, size, "failed-map")
    finally:
        broken.unlink()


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
        if size == PHONE and _SHOTS:
            _toggle_theme(page)
            page.wait_for_timeout(500)
            _shot(page, size, "failed-light")
            _toggle_theme(page)

        retry = page.get_by_role("button", name="Reintentar").filter(visible=True)
        retry.focus()
        retry.press("Enter")
        _says(page, "Guardando…")
        expect(retry).to_be_focused()
        expect(retry.locator("svg, .rt-Spinner, [class*=spinner]").first).to_be_visible()
        expect(alert).to_have_text(FAILED, timeout=15_000)
        expect(retry).to_be_focused()
    finally:
        broken.unlink()
    told = page.locator(f"{LINE} [role=status]").filter(visible=True)
    expect(page.locator(f"{LINE} [role=status]").first).to_be_empty()
    retry.press("Enter")
    expect(told).to_have_text(SAVED)
    expect(retry).to_have_count(0)
    assert _place(page) == place, "the page jumps"
    _stored(tenant, "Sin base")
    assert not _guarded(page)
    _type(page, " y sigo")  # from here on it is not read aloud again
    expect(page.locator(f"{LINE} [role=status]").first).to_be_empty()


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
    card = "#whatsapp-menu-save-conflict"
    _greeting(other).focus()
    other.wait_for_timeout(1_000)  # the screen comes in moving, and goes to the field
    at = _greeting(other).bounding_box()
    _type(other, " Dos")
    _says(other, "Tus cambios no se están guardando. Elige con cuáles te quedas.")
    expect(_greeting(other)).to_be_focused()  # they may still be typing
    other.wait_for_timeout(1_000)
    expect(other.locator(card)).to_be_hidden()
    assert _greeting(other).bounding_box() == at, "the field being typed in moves"
    _shot(other, size, "choose")
    _stored(tenant, "Uno")
    other.get_by_role("button", name="Elegir", exact=True).click()
    expect(other.locator(card)).to_be_focused()
    alerts = other.get_by_role("alert").filter(
        has_text=re.compile("se están guardando|otra pestaña")
    )
    expect(alerts).to_have_count(1)  # read aloud once
    _shot(other, size, "conflict")
    other.get_by_role("button", name="Quedarme con lo mío").click()
    _says(other, SAVED)
    _stored(tenant, "Dos")

    page.bring_to_front()
    _type(page, " Tres")
    _says(page, "Tus cambios no se están guardando.")
    expect(page.locator(card)).to_be_hidden()
    page.evaluate("document.activeElement.blur()")  # leaving the field shows it too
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
        _to_last(page)
        publish = page.get_by_role("button", name="Publicar en mi WhatsApp")
        publish.filter(visible=True).first.click()
        window = page.get_by_role("alertdialog")
        window.get_by_role("button", name="Sí, publicar").click()
        expect(page.get_by_text("ya está activo en WhatsApp").first).to_be_visible()
    finally:
        switch.unlink()
    assert "Ya publicado" in _received(tenant)
    assert _versions(tenant) == versions + 1 and _draft(tenant) is None


@SIZES
def test_publishing_right_after_typing(chats_page: Page, size: tuple[int, int]) -> None:
    """Nothing to save first, nor asked for."""
    page = chats_page
    tenant = _start(page, size)
    versions = _versions(tenant)
    switch = SWITCHES_DIR / f"whatsapp-graph-{tenant}"
    switch.touch()
    try:
        _type(page, " Recién escrito")
        for _ in range(3):
            page.evaluate("document.activeElement.blur()")
            _button(page, "Siguiente").click()
        publish = _button(page, "Publicar en mi WhatsApp").first
        expect(publish).to_be_enabled()
        expect(page.get_by_role("button", name="Guardar sin publicar")).to_have_count(0)
        publish.click()
        window = page.get_by_role("alertdialog")
        expect(window).to_contain_text("Tus cambios quedan guardados como una versión nueva.")
        window.get_by_role("button", name="Sí, publicar").click()
        expect(page.get_by_text("ya está activo en WhatsApp").first).to_be_visible()
    finally:
        switch.unlink()
    assert "Recién escrito" in _received(tenant)
    assert _versions(tenant) == versions + 1 and _draft(tenant) is None


@SIZES
def test_a_publish_that_fails(chats_page: Page, size: tuple[int, int]) -> None:
    """It says where the changes are, and trying again makes no other version."""
    page = chats_page
    tenant = _start(page, size)
    before, versions = _received(tenant), _versions(tenant)
    fails = SWITCHES_DIR / f"menu-publish-fails-{tenant}"
    graph = SWITCHES_DIR / f"whatsapp-graph-{tenant}"
    fails.touch()
    graph.touch()
    try:
        _type(page, " Casi sale")
        _to_last(page)
        _button(page, "Publicar en mi WhatsApp").first.click()
        confirm = page.get_by_role("alertdialog").get_by_role("button", name="Sí, publicar")
        confirm.click()
        told = page.get_by_text("No pudimos confirmar que tu menú quedó publicado.")
        expect(told.filter(visible=True).first).to_contain_text("Tus cambios están guardados.")
        page.wait_for_timeout(700)
        _shot(page, size, "publish-failed", "3")
        assert page.evaluate("document.documentElement.scrollWidth") <= size[0]
        assert _received(tenant) == before and _versions(tenant) == versions + 1
        assert not _guarded(page)
        fails.unlink()
        _button(page, "Publicar en mi WhatsApp").first.click()
        confirm.click()
        expect(page.get_by_text("ya está activo en WhatsApp").first).to_be_visible()
    finally:
        fails.unlink(missing_ok=True)
        graph.unlink()
    assert "Casi sale" in _received(tenant) and _versions(tenant) == versions + 1


@SIZES
def test_discarding(chats_page: Page, size: tuple[int, int]) -> None:
    page = chats_page
    errors = _errors(page)
    tenant = _start(page, size)
    before, versions = _received(tenant), _versions(tenant)
    said = _greeting(page).input_value()
    _to_last(page)
    expect(page.get_by_role("button", name="Guardar sin publicar")).to_have_count(0)
    discard = _button(page, "Descartar cambios").first
    expect(discard).to_be_disabled()
    kept = page.get_by_text("Tus cambios ya están guardados.").filter(visible=True)
    expect(kept).to_have_count(0)
    _enter(page)

    _type(page, " Me arrepentí")
    _stored(tenant, "Me arrepentí")
    _to_last(page)
    expect(discard).to_be_enabled()
    expect(kept).to_have_count(1)
    expect(page.get_by_text("Todavía no has guardado")).to_have_count(0)
    discard.scroll_into_view_if_needed()
    _shot(page, size, "step4", "3")
    assert page.evaluate("document.documentElement.scrollWidth") <= size[0]
    window = page.get_by_role("alertdialog")
    discard.click()
    expect(window).to_contain_text("Tu menú volverá a como lo ven tus clientes hoy.")
    expect(window).to_contain_text("Se quitan los cambios que no has publicado.")
    page.wait_for_timeout(500)
    _shot(page, size, "confirm", "3")
    window.get_by_role("button", name="Cancelar").click()
    expect(window).to_have_count(0)
    assert "Me arrepentí" in str(_draft(tenant))

    discard.click()
    window.get_by_role("button", name="Descartar cambios").click()
    told = page.get_by_text("Listo. Tu menú volvió a como lo ven tus clientes hoy.")
    expect(told.filter(visible=True).first).to_be_visible()
    expect(discard).to_be_disabled()
    page.wait_for_timeout(700)
    _shot(page, size, "discarded", "3")
    assert _draft(tenant) is None and not _guarded(page)
    assert _received(tenant) == before and _versions(tenant) == versions
    _enter(page)
    expect(_greeting(page)).to_have_value(said)
    assert not _real(errors), errors


@SIZES
def test_undoing_a_discard_from_its_notice(chats_page: Page, size: tuple[int, int]) -> None:
    page = chats_page
    tenant = _start(page, size)
    _type(page, " Siempre sí")
    _stored(tenant, "Siempre sí")
    _to_last(page)
    _button(page, "Descartar cambios").first.click()
    page.get_by_role("alertdialog").get_by_role("button", name="Descartar cambios").click()
    told = page.get_by_role("status").filter(has_text="Listo. Tu menú volvió a como")
    undo = told.get_by_role("button", name="Deshacer")
    expect(undo).to_be_visible()
    assert undo.bounding_box()["height"] >= 44
    assert page.evaluate("document.documentElement.scrollWidth") <= size[0]
    undo.click()
    expect(told).to_have_count(0)
    page.wait_for_timeout(700)
    _shot(page, size, "undone", "3")
    _stored(tenant, "Siempre sí")
    _enter(page)
    expect(_greeting(page)).to_have_value(re.compile("Siempre sí$"))


@SIZES
def test_discarding_with_another_tab_open(chats_page: Page, size: tuple[int, int]) -> None:
    """What the other one saved meanwhile is shown, not discarded."""
    page = chats_page
    tenant = _start(page, size)
    _type(page, " Cero")
    _stored(tenant, "Cero")
    other = page.context.new_page()
    other.set_viewport_size({"width": size[0], "height": size[1]})
    other.goto(page.url)
    other._qualify_e2e_email = page._qualify_e2e_email
    _log_in(other)
    expect(_greeting(other)).to_have_value(re.compile("Cero$"), timeout=60_000)

    page.bring_to_front()
    _to_last(page)
    _button(page, "Descartar cambios").first.click()
    window = page.get_by_role("alertdialog")
    expect(window).to_be_visible()
    _type(other, " Uno")
    _stored(tenant, "Cero Uno")
    window.get_by_role("button", name="Descartar cambios").click()
    told = page.get_by_text("No descartamos nada: ahora ves lo más reciente.")
    expect(told.filter(visible=True).first).to_be_visible()
    page.wait_for_timeout(700)
    _shot(page, size, "another-tab", "3")
    assert "Cero Uno" in str(_draft(tenant))
    _enter(page)
    expect(_greeting(page)).to_have_value(re.compile("Cero Uno$"))


@SIZES
def test_over_a_draft_it_cannot_read_there_is_a_button(
    chats_page: Page, size: tuple[int, int]
) -> None:
    page = chats_page
    tenant = _start(page, size)
    repo, _phone, menu = _repo(tenant)
    versions = _versions(tenant)
    newest = repo.list_versions(tenant_id=tenant, menu_id=menu)[-1]
    future = {"de": "una forma más nueva"}
    repo.save_draft(
        tenant_id=tenant,
        menu_id=menu,
        form=future,
        form_version=99,
        base_version=newest.version,
        from_version_id=newest.id,
        expected_revision=0,
        ai=None,
        user_id=None,
    )
    _enter(page)
    place = _place(page)[0]
    _type(page, " A mano")
    _says(page, "Estos cambios no se guardan solos.")
    page.wait_for_timeout(500)
    _shot(page, size, "manual", "3")
    assert place <= _place(page)[0]
    assert page.evaluate("document.documentElement.scrollWidth") <= size[0]
    _button(page, "Guardar ahora").click()
    expect(_button(page, "Guardar ahora")).to_have_count(0)
    assert _versions(tenant) == versions + 1 and _draft(tenant) == future
    _enter(page)
    expect(_greeting(page)).to_have_value(re.compile("A mano$"))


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
