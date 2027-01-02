"""m-25434833: on the map, what customers do not see yet, in a real browser: the tag of each step
and way in and the line above, from the first letter until the menu is published. What counts as a
difference is in `packages/api/tests/test_whatsapp_menu_diff.py`; the words of the line, in
`Qualify/test_menu_map.py`."""

import re
import uuid
from collections.abc import Iterator
from typing import Any

import pytest

pytest.importorskip("playwright")

from playwright.sync_api import Page  # noqa: E402

from .conftest import SWITCHES_DIR, expect  # noqa: E402
from .test_menu_map import _canvas, _errors, _menu, _save  # noqa: E402
from .test_menu_map_build import _real, _text  # noqa: E402
from .test_menu_map_only import _publish_side  # noqa: E402
from .test_menu_map_panel import COMPUTER, PHONE, _close, _node, _open  # noqa: E402
from .test_menu_map_phone import _fingers, _go_to, _open_editor  # noqa: E402
from .test_menu_order_form_upgrade import _seed  # noqa: E402

pytestmark = pytest.mark.e2e

TAG = "Sin publicar"
SEEN = "Esto es lo que ven tus clientes."
NOT_YET = "Tus clientes todavía no ven este menú."
ONE = "1 paso sin publicar. Tus clientes siguen viendo la versión 2."
UNSAVED = "Todavía no has guardado."

# [the box, the colour of its edge, the tag inside the frame] of a step or way in.
_LOOKS = """e => {
  const card = e.querySelector('.qm-step, .qm-entry'), edge = getComputedStyle(card, '::before');
  const tag = e.querySelector('.qm-unpublished');
  const token = document.createElement('i');
  token.style.color = 'var(--q-map-unpublished)';
  card.append(token);
  const own = getComputedStyle(token).color;
  token.remove();
  return {h: card.offsetHeight, own: edge.borderTopColor === own,
          solid: edge.borderTopStyle === 'solid',
          wide: parseFloat(edge.borderTopWidth), tag: tag && tag.innerText.trim()};
}"""
# The texts of cards a tag is over, in px: it lies in the air between two.
_COVERED = """() => [...document.querySelectorAll('.qm-unpublished')].flatMap(t => {
  const b = t.getBoundingClientRect();
  return [...document.querySelectorAll('.qm-step *, .qm-entry span')].filter(e => {
    if (e.children.length || !e.textContent.trim() || t.contains(e)) return false;
    if (!e.checkVisibility({visibilityProperty: true})) return false;
    const r = e.getBoundingClientRect();
    return r.left < b.right - 1 && b.left < r.right - 1
        && r.top < b.bottom - 2 && b.top < r.bottom - 2;
  }).map(e => e.textContent);
})"""


@pytest.fixture(autouse=True)
def _mode() -> Iterator[None]:
    mode = SWITCHES_DIR / "menu-map"
    mode.write_text("edit", encoding="utf-8")
    yield
    mode.unlink()


def _ready_menu() -> dict[str, Any]:
    """Nothing left to complete, and a step nobody reaches: removing it breaks no other."""
    menu = _menu(14)
    for node in menu["nodes"].values():
        for field, value in node.items():
            if isinstance(value, str):
                node[field] = re.sub(r"\[[^]]*\]", "listo", value)
    menu["nodes"]["viejo"] = {"kind": "text", "title": "Promo vieja", "body": "Ya pasó."}
    return menu


def _publish_newest(tenant: uuid.UUID) -> None:
    from qualify_api.whatsapp.menus import PostgresMenuRepository
    from qualify_api.whatsapp.models import WhatsAppPhoneNumber
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import select

    with tenant_session(tenant) as session:
        phone = session.execute(select(WhatsAppPhoneNumber.id)).scalar_one()
    repo = PostgresMenuRepository()
    [menu] = repo.list_menus(tenant_id=tenant, phone_number_row_id=phone)
    versions = repo.list_versions(tenant_id=tenant, menu_id=menu.id)
    newest = max(versions, key=lambda v: v.version)
    repo.publish_version(tenant_id=tenant, menu_id=menu.id, version_id=newest.id, user_id=None)


def _start(page: Page, size: tuple[int, int], *, published: bool = True) -> uuid.UUID:
    tenant = page._qualify_e2e_tenant_id
    _seed(tenant, two_buttons=False)
    _save(tenant, _ready_menu())
    if published:
        _publish_newest(tenant)
    page.set_viewport_size({"width": size[0], "height": size[1]})
    if size[0] < 1280:
        _fingers(page)
    _to_map(page)
    return tenant


def _to_map(page: Page) -> None:
    _open_editor(page, re.match(r"https?://[^/]+", page.url)[0])
    _canvas(page)
    page.wait_for_timeout(1_000)  # the page goes to the map


def _write(page: Page, step: str, title: str, text: str) -> str:
    """In the editor of that step, once the focus is in it. What it said."""
    _open(page, _node(page, step), title)
    field = _text(page)
    was = field.input_value()
    field.fill(text)
    return was


def _leave(page: Page) -> None:
    """Another step is the chosen one: on a computer there is always one."""
    other = _node(page, "pagos")
    other.evaluate("e => e.focus({preventScroll: true})")
    page.keyboard.press("Space")
    page.mouse.move(1, 1)
    expect(other.locator(".qm-step.is-selected")).to_be_visible()


def _marked(page: Page) -> list[str]:
    tagged = page.locator(".qm .react-flow__node:has(.qm-unpublished)")
    return sorted(node.get_attribute("data-id") for node in tagged.all())


def _line(page: Page, text: str, *, unsaved: bool = False) -> None:
    """The line above the map says `text`, and last that it is not saved only when it is not."""
    said = re.compile(f"^{re.escape(f'{text} {UNSAVED}' if unsaved else text)}$")
    expect(page.locator(".q-map-view").get_by_text(said).first).to_be_visible()


@pytest.mark.parametrize("size", [COMPUTER, PHONE])
def test_a_step_says_it_is_not_published(chats_page: Page, size: tuple[int, int]) -> None:
    page = chats_page
    phone = size == PHONE
    errors = _errors(page)
    _start(page, size)
    _line(page, SEEN)
    assert _marked(page) == []
    horario = _node(page, "horario")
    plain = horario.evaluate(_LOOKS)

    # Before saving. While it is written on a computer the border is the one of a chosen step.
    was = _write(page, "horario", "Horario", "Abrimos todos los días.")
    if not phone:
        expect(horario.locator(".qm-unpublished")).to_have_text(TAG)
        assert not horario.evaluate(_LOOKS)["own"]
    _close(page)
    _leave(page)
    expect(horario.locator(".qm-unpublished")).to_have_text(TAG)
    expect(horario).to_have_attribute("aria-label", re.compile(rf"^Horario\. {TAG}"))
    looks = horario.evaluate(_LOOKS)
    assert looks["own"] and looks["wide"] > plain["wide"] and looks["tag"] == TAG
    assert looks["solid"] and looks["h"] == plain["h"]
    _line(page, ONE, unsaved=True)
    assert _marked(page) == ["horario"] and page.evaluate(_COVERED) == []

    # Saved it is the same, also when the page is opened again.
    _publish_side(page)
    _to_map(page)
    assert _marked(page) == ["horario"]
    _line(page, ONE)

    # As it was, by hand.
    _write(page, "horario", "Horario", was)
    _close(page)
    expect(page.locator(".qm-unpublished")).to_have_count(0)
    _line(page, SEEN, unsaved=True)

    # One removed is no longer on the map: the line counts it.
    _open(page, _node(page, "viejo"), "Promo vieja")
    page.get_by_role("button", name="Quitar este paso").filter(visible=True).click()
    page.get_by_role("button", name="Quitar", exact=True).filter(visible=True).click()
    expect(_node(page, "viejo")).to_have_count(0)
    still = "Tus clientes siguen viendo la versión 2."
    _line(page, f"Quitaste 1 paso y falta publicar ese cambio. {still}", unsaved=True)
    _write(page, "ubicacion", "Dónde estamos", "Estamos en el centro.")
    _close(page)
    two = "2 pasos sin publicar: 1 en el mapa y 1 que quitaste."
    _line(page, f"{two} {still}", unsaved=True)
    assert _marked(page) == ["ubicacion"]

    # What has to be completed goes first, and the tag stays.
    _write(page, "horario", "Horario", "")
    _close(page)
    expect(
        page.locator(".q-map-view").get_by_text("Para guardar, completa «Horario»").first
    ).to_be_visible()
    assert _marked(page) == ["horario", "ubicacion"]
    _leave(page)
    # An error («Revisar», where the map does not edit) goes before; «Falta completar» is not one.
    expect(horario).to_contain_text("Revisar" if phone else "Falta completar")
    assert horario.evaluate(_LOOKS)["own"] is not phone
    _write(page, "horario", "Horario", was)
    _close(page)

    # Published, everything is what customers see.
    switch = SWITCHES_DIR / f"whatsapp-graph-{page._qualify_e2e_tenant_id}"
    switch.touch()
    try:
        go = page.get_by_role("button", name="Listo, ir a publicar").filter(visible=True)
        if go.count():
            go.click()
        publish = page.get_by_role("button", name="Publicar en mi WhatsApp")
        publish.filter(visible=True).first.click()
        window = page.get_by_role("alertdialog")
        window.get_by_role("button", name="Sí, publicar").click()
        expect(window).to_have_count(0)
        expect(page.get_by_text("ya está activo en WhatsApp").first).to_be_visible()
    finally:
        switch.unlink()
    if not page.locator(".qm-canvas").count():
        page.get_by_role("button", name="Más opciones (avanzado)").click()
        _canvas(page)
    expect(page.locator(".qm-unpublished")).to_have_count(0)
    _line(page, SEEN)
    assert not _real(errors), errors


def test_a_way_in_and_a_step_moved_by_hand(chats_page: Page) -> None:
    page = chats_page
    _start(page, COMPUTER)
    horario = _node(page, "horario")
    horario.evaluate("e => e.focus({preventScroll: true})")
    page.keyboard.press("Shift+ArrowRight")
    page.wait_for_timeout(1_000)
    assert _marked(page) == []
    _line(page, SEEN)

    start = _node(page, "entry:start:")
    _write(page, "entry:start:", "Cuando te escriben", "¡Bienvenida a la arepera!")
    expect(start.locator(".qm-unpublished")).to_have_text(TAG)
    expect(start).to_have_attribute("aria-label", re.compile(TAG))
    assert len(_marked(page)) == 1
    assert page.evaluate(_COVERED) == []
    still = "Tus clientes siguen viendo la versión 2."
    _line(page, f"Tienes cambios sin publicar al inicio del mapa. {still}", unsaved=True)

    _close(page)
    _leave(page)
    assert start.evaluate(_LOOKS)["own"]
    _go_to(page, "Cuando te escriben")  # it was out of the frame
    start.hover()
    page.wait_for_timeout(300)
    assert start.evaluate(_LOOKS)["own"], "the mouse over it takes the border away"

    # From far too: with its word on a step, where there is no air for it only the icon.
    _write(page, "horario", "Horario", "Abrimos todos los días.")
    _close(page)
    for _ in range(12):
        if page.locator(".qm").get_attribute("data-far") == "simple":
            break
        page.get_by_role("button", name="Alejar").click()
        page.wait_for_timeout(300)
    assert page.locator(".qm").get_attribute("data-far") == "simple"
    expect(horario.locator(".qm-unpublished")).to_be_visible()
    expect(start.locator(".qm-unpublished svg")).to_be_visible()
    assert page.evaluate(_COVERED) == []


def test_a_menu_never_published_marks_nothing(chats_page: Page) -> None:
    page = chats_page
    _start(page, COMPUTER, published=False)
    _line(page, NOT_YET)
    _write(page, "horario", "Horario", "Abrimos todos los días.")
    _close(page)
    expect(_node(page, "horario")).to_contain_text("Abrimos todos los días.")
    assert _marked(page) == []
    _line(page, NOT_YET, unsaved=True)
