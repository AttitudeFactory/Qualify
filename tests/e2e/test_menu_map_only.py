"""m-25434833: the map is the only way to edit the steps. What the list did is done from it, in
production's `view`, on a computer and on a phone; and without the drawing, from its replacement.

Pictures when `QUALIFY_E2E_SHOTS` is set."""

import re
import uuid
from collections.abc import Iterator
from typing import Any

import pytest

pytest.importorskip("playwright")

from playwright.sync_api import Locator, Page  # noqa: E402

from .conftest import SWITCHES_DIR, expect  # noqa: E402
from .test_menu_map import _CARD, _canvas, _errors, _menu, _panel, _save, _versions  # noqa: E402
from .test_menu_map_ai import _both_themes  # noqa: E402
from .test_menu_map_build import _real  # noqa: E402
from .test_menu_map_phone import (  # noqa: E402
    TITLE,
    _big_enough,
    _fingers,
    _go_to,
    _inside,
    _open_editor,
)
from .test_menu_order_form_upgrade import _seed  # noqa: E402

pytestmark = pytest.mark.e2e

_MODE = SWITCHES_DIR / "menu-map"
SIZES = [(360, 800), (1366, 640), (1920, 1080)]
CHOOSE = "Qué quieres cambiar"


@pytest.fixture(autouse=True)
def _mode() -> Iterator[None]:
    _MODE.write_text("view", encoding="utf-8")
    yield
    _MODE.unlink()


def _start(page: Page, size: tuple[int, int], entry: dict[str, Any] | None = None) -> uuid.UUID:
    tenant = page._qualify_e2e_tenant_id
    _seed(tenant, two_buttons=False)
    menu = _menu(14)
    menu["entry"].update(entry or {})
    _save(tenant, menu)
    page.set_viewport_size({"width": size[0], "height": size[1]})
    if size[0] < 1280:
        _fingers(page)
    _open_editor(page, re.match(r"https?://[^/]+", page.url)[0])
    return tenant


def _name(page: Page) -> Locator:
    return _panel(page).locator("xpath=.//*[text()='Nombre del paso']/following-sibling::*//input")


def _add(page: Page, kind: str) -> None:
    add = page.get_by_role("button", name="Agregar paso")
    _big_enough(add)
    add.click()
    page.get_by_role("menuitem", name=kind, exact=True).click()


def _publish_side(page: Page) -> None:
    """Where it is saved: the page's own bar, or step 4 when the map covers it."""
    go = page.get_by_role("button", name="Listo, ir a publicar").filter(visible=True)
    if go.count():
        go.click()
        expect(page.get_by_text("Paso 4 de 4")).to_be_visible()
    page.get_by_role("button", name="Guardar sin publicar").filter(visible=True).first.click()
    expect(page.get_by_text("guardada sin publicar").first).to_be_visible(timeout=60_000)


def _stored(tenant: uuid.UUID) -> dict[str, Any]:
    from qualify_api.whatsapp.menus import PostgresMenuRepository
    from qualify_api.whatsapp.models import WhatsAppPhoneNumber
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import select

    with tenant_session(tenant) as session:
        phone = session.execute(select(WhatsAppPhoneNumber.id)).scalar_one()
    repo = PostgresMenuRepository()
    [menu] = repo.list_menus(tenant_id=tenant, phone_number_row_id=phone)
    versions = repo.list_versions(tenant_id=tenant, menu_id=menu.id)
    return max(versions, key=lambda v: v.version).definition.nodes


@pytest.mark.parametrize("size", SIZES)
def test_add_connect_and_remove_a_step(chats_page: Page, size: tuple[int, int]) -> None:
    page, phone = chats_page, size[0] < 1280
    tenant = _start(page, size)
    errors = _errors(page)
    _canvas(page)
    steps = page.locator(".react-flow__node-step")
    had = steps.count()
    undo = page.get_by_role("button", name="Deshacer", exact=True).first
    _big_enough(undo)

    # Added: loose, in its place, and open.
    _add(page, "Texto")
    expect(steps).to_have_count(had + 1)
    expect(_panel(page).locator("textarea").first).to_be_focused()
    _name(page).fill("Promos")
    _panel(page).locator("textarea").first.fill("Hoy, dos arepas por una.")
    if phone:
        _both_themes(page, "agregar-360-paso")
        page.get_by_role("button", name="Volver al mapa").click()
        expect(_panel(page)).to_have_count(0)
    promos = steps.filter(has_text="Promos")
    expect(promos).to_have_count(1)
    # Loose steps stay in sight: on their own lane, or said by the card of a phone.
    loose = page.locator(".qm", has_text="Pasos sueltos") if not phone else promos
    expect(loose).to_contain_text("Nadie llega aquí")
    _both_themes(page, f"agregar-{size[0]}-mapa")

    # «Lleva a» connects it; nothing on the drawing does in this mode.
    expect(page.locator(".qm-exit")).to_have_count(0)
    _go_to(page, "Horario")
    page.keyboard.press("Enter")
    expect(page.locator(TITLE)).to_have_text("Horario")
    _both_themes(page, f"paso-{size[0]}-abierto")
    leads = _panel(page).get_by_role("combobox").filter(visible=True).last
    leads.click()
    page.get_by_role("option", name=re.compile("^Promos")).click()
    if phone:
        page.get_by_role("button", name="Volver al mapa").click()
    expect(page.locator(".qm")).not_to_contain_text("Nadie llega aquí")

    # Removed, and brought back.
    _go_to(page, "Promos")
    if phone:
        page.locator(".qm-edit").click()
        remove = _panel(page).get_by_role("button", name="Quitar este paso")
        remove.scroll_into_view_if_needed()
        _big_enough(remove)
        _both_themes(page, "quitar-360")
        remove.click()
        expect(_panel(page)).to_have_count(0)
        said = page.locator("[data-sonner-toast]").filter(has_text="Quitamos el paso «Promos»")
        expect(said).to_be_visible()
        _both_themes(page, "quitar-360-hecho")
        said.get_by_role("button", name="Deshacer").click()
    else:
        _both_themes(page, f"quitar-{size[0]}")
        page.locator(".qm").get_by_role("button", name=re.compile("^Quitar")).first.click()
        expect(steps).to_have_count(had)
        _both_themes(page, f"quitar-{size[0]}-hecho")
        undo.click()
    expect(steps).to_have_count(had + 1)

    _publish_side(page)
    [stored] = [n for n in _stored(tenant).values() if n.title == "Promos"]
    assert stored.body == "Hoy, dos arepas por una."
    assert not _real(errors), errors


@pytest.mark.parametrize("how", ["off", "broken"])
@pytest.mark.parametrize("size", SIZES)
def test_without_the_drawing_the_menu_is_edited_the_same(
    chats_page: Page, size: tuple[int, int], how: str
) -> None:
    page, phone = chats_page, size[0] < 1280
    if how == "off":
        _MODE.write_text("off", encoding="utf-8")
    else:
        page.route(re.compile("menu_map_canvas"), lambda route: route.abort())
    tenant = _start(page, size)
    versions = _versions(tenant)
    choose = page.get_by_role("combobox", name=CHOOSE)
    expect(choose).to_be_visible(timeout=60_000)
    _big_enough(choose)
    expect(page.locator(".qm-canvas")).to_have_count(0)
    again = page.get_by_role("button", name="Intentar de nuevo")
    expect(again).to_have_count(0 if how == "off" else 1)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    _both_themes(page, f"sin-mapa-{how}-{size[0]}")

    def close(opener: Locator = choose) -> None:
        page.get_by_role("button", name="Volver a tu menú" if phone else "Cerrar panel").click()
        expect(_panel(page)).to_have_count(0)
        expect(opener).to_be_focused()  # back where it was opened

    def pick(name: str) -> None:
        choose.click()
        page.get_by_role("option", name=re.compile(f"^{re.escape(name)}")).click()
        expect(page.locator(TITLE)).to_be_focused()
        page.wait_for_timeout(500)
        expect(page.locator(TITLE)).to_be_focused()  # the list does not take it back
        # At the top, or as high as the page goes.
        box = _panel(page).bounding_box()
        assert box["y"] < 200 or box["y"] + box["height"] <= size[1], box
        assert not page.locator(TITLE).evaluate(_COVERED)

    pick("Cuando te escriben")
    expect(_panel(page).get_by_text("Responder al primer mensaje")).to_be_visible()
    close()
    pick("Horario")
    expect(page.locator(TITLE)).to_have_text("Horario")
    _panel(page).locator("textarea").first.fill("Abrimos de martes a domingo.")
    _both_themes(page, f"sin-mapa-{how}-{size[0]}-paso")
    close()

    # Added, removed and undone.
    _add(page, "Texto")
    # The cursor goes to its text once the step is open: typing before it would land there.
    expect(_panel(page).locator("textarea").first).to_be_focused()
    expect(_panel(page).get_by_role("button", name="Quitar este paso")).to_be_visible()
    _name(page).fill("Promos")
    expect(page.locator(TITLE)).to_have_text("Promos")
    _panel(page).get_by_role("button", name="Quitar este paso").click()
    expect(_panel(page)).to_have_count(0)
    said = page.locator("[data-sonner-toast]").filter(has_text="Quitamos el paso «Promos»")
    said.get_by_role("button", name="Deshacer").click()
    choose.click()
    expect(page.get_by_role("option", name=re.compile("^Promos"))).to_have_count(1)
    page.keyboard.press("Escape")
    undo = page.get_by_role("button", name="Deshacer", exact=True).first
    for _ in range(2):  # its name, and the step
        page.wait_for_timeout(400)
        undo.click()
    page.wait_for_timeout(700)
    choose.click()
    expect(page.get_by_role("option", name=re.compile("^(Promos|Texto)"))).to_have_count(0)
    page.keyboard.press("Escape")

    preview = page.get_by_role("button", name="Vista previa", exact=True)
    preview.click()
    expect(page.get_by_placeholder("Escribe como el cliente…")).to_be_visible()
    close(preview)

    page.get_by_role("button", name="Guardar sin publicar").filter(visible=True).first.click()
    expect(page.get_by_text("guardada sin publicar").first).to_be_visible(timeout=60_000)
    assert _versions(tenant) != versions
    assert _stored(tenant)["horario"].body == "Abrimos de martes a domingo."
    if how == "broken":
        page.unroute(re.compile("menu_map_canvas"))
        again.click()
        _canvas(page)
        expect(page.locator(_CARD.format("horario"))).to_contain_text("martes a domingo")


@pytest.mark.parametrize("size", SIZES)
def test_an_empty_way_in_says_what_it_is_for(chats_page: Page, size: tuple[int, int]) -> None:
    page, phone = chats_page, size[0] < 1280
    _start(page, size, {"keywords": {}, "ice_breakers": [], "commands": []})
    _canvas(page)
    panel = _panel(page)
    for kind, title, says, add in (
        ("keyword", "Palabras clave", "le respondemos con el paso que elijas", "Agregar palabra"),
        ("ice_breaker", "Preguntas iniciales", "", "Agregar pregunta"),
        ("command", "Comandos", "Ej.: /horario.", "Agregar comando"),
    ):
        node = page.locator(f".react-flow__node[data-id^='entry:{kind}:']").first
        node.evaluate("e => e.focus({preventScroll: true})")
        page.keyboard.press("Enter")
        expect(page.locator(TITLE)).to_have_text(title)
        expect(panel).to_contain_text(says)
        button = panel.get_by_role("button", name=add)
        _big_enough(button)
        assert button.bounding_box()["width"] >= 250, "it takes the width of the panel"
        expect(panel.get_by_text(re.compile(r"^0( |/|$)"))).to_have_count(0)
        _both_themes(page, f"entrada-vacia-{kind}-{size[0]}")
        page.get_by_role("button", name="Volver al mapa" if phone else "Cerrar panel").click()
        expect(panel).to_have_count(0)


_START = ".react-flow__node-entry[data-id^='entry:start:']"
_WORDS = {"keywords": {"menu": "inicio", "pedido": "inicio", "ayuda": "inicio", "hola": "inicio"}}
_COVERED = """e => { const r = e.getBoundingClientRect(), x = r.left + r.width / 2;
  return ![r.top + 3, r.bottom - 3].every(y => e.contains(document.elementFromPoint(x, y))); }"""


@pytest.mark.parametrize("size", SIZES)
def test_the_map_opens_on_how_a_conversation_starts(
    chats_page: Page, size: tuple[int, int]
) -> None:
    page, phone = chats_page, size[0] < 1280
    _start(page, size, _WORDS)
    _canvas(page)
    page.wait_for_timeout(700)
    _both_themes(page, f"abre-{size[0]}")
    start, first = page.locator(_START), page.locator(_CARD.format("inicio"))
    expect(start).to_contain_text("Cuando te escriben")
    assert _inside(page, start), start.bounding_box()
    if size[1] > 640:  # there the five ways in and the step are not read at once
        assert _inside(page, first), first.bounding_box()
    zoom = "new DOMMatrix(document.querySelector('.react-flow__viewport').style.transform).a"
    assert page.evaluate(zoom) >= 0.78

    # Each keyword of a way in opens its own row; what is counted, the first one not named.
    ways = page.locator(".qm-entry", has_text="Palabras clave")
    expect(ways).to_contain_text("Palabras clave «ayuda», «hola» y 2 más")
    rows = page.locator(".q-map-way")
    for said, row in (("«hola»", 1), ("y 2 más", 2), ("«ayuda»", 0)):
        ways.locator("[data-row]", has_text=said).click()
        expect(page.locator(TITLE)).to_have_text("Palabras clave")
        expect(rows.nth(row)).to_have_class(re.compile("is-tapped"))
        expect(page.locator(".q-map-way.is-tapped")).to_have_count(1)
        expect(rows.nth(row)).to_be_in_viewport()
        _both_themes(page, f"palabra-{size[0]}-{row}")
        close = "Volver al mapa" if phone else "Cerrar panel"
        page.get_by_role("button", name=close).click()
        expect(_panel(page)).to_have_count(0)

    # Out of the map, the focus is on the title of the guided step.
    page.get_by_role("button", name="Listo, ir a publicar").filter(visible=True).click()
    expect(page.locator(".q-step-title")).to_be_focused()


@pytest.mark.parametrize("size", [(360, 800), (1366, 640)])
def test_a_new_step_says_what_it_lacks_when_it_is_left(
    chats_page: Page, size: tuple[int, int]
) -> None:
    page, phone = chats_page, size[0] < 1280
    _start(page, size)
    _canvas(page)
    _add(page, "Texto")
    text, missing = _panel(page).locator("textarea").first, page.get_by_text("Obligatorio.")
    expect(text).to_be_focused()
    page.wait_for_timeout(700)
    expect(missing).to_have_count(0)
    expect(page.get_by_text(re.compile("^Para guardar, completa (lo|«)"))).to_have_count(0)
    _both_themes(page, f"nuevo-{size[0]}")
    if phone:
        for one in _panel(page).locator(".rt-TextFieldRoot").filter(visible=True).all():
            _big_enough(one)
    _name(page).click()
    expect(missing.filter(visible=True)).to_have_count(1)
    text.fill("Hoy, dos arepas por una.")
    expect(missing).to_have_count(0)
    if not phone:
        return

    # One notice at a time, over the buttons at the foot, for a finger.
    _panel(page).get_by_role("button", name="Quitar este paso").click()
    toasts = page.locator("[data-sonner-toast]").filter(visible=True)
    expect(toasts).to_have_count(1)
    page.wait_for_timeout(700)
    _both_themes(page, "aviso-360")
    _big_enough(toasts.get_by_role("button", name="Deshacer"))
    close = toasts.locator("[data-close-button]")
    assert close.evaluate(
        """e => { const r = e.getBoundingClientRect(), x = r.left + r.width / 2;
          const y = r.top + r.height / 2;
          return [[x, y], [x + 20, y], [x, y - 20], [x, y + 20]].every(
            ([a, b]) => e.contains(document.elementFromPoint(a, b))); }"""
    )
    for name in ("Vista previa", "Listo, ir a publicar"):
        assert not page.get_by_role("button", name=name, exact=True).evaluate(_COVERED), name
    toasts.get_by_role("button", name="Deshacer").click()
    expect(toasts.filter(has_text="Deshicimos")).to_have_count(1)
    page.wait_for_timeout(700)
    expect(toasts).to_have_count(1)
    _both_themes(page, "aviso-360-deshecho")
