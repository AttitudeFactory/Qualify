"""m-25434836: building a menu on the map, in a real browser: adding a step from an option, what is
asked before, removing with the button and with the keyboard, and the way to the published menu.
What is saved and which events are refused is in `Qualify/test_menu_map_build.py`."""

import re

import pytest

pytest.importorskip("playwright")

from playwright.sync_api import Locator, Page  # noqa: E402

from .conftest import SWITCHES_DIR, expect  # noqa: E402
from .test_menu_map import (  # noqa: E402
    _SHOTS,
    _errors,
    _looks_right,
    _menu,
    _save,
    _shot,
    _Socket,
)
from .test_menu_map_connect import (  # noqa: E402
    _FOCUS_SEEN,
    _LINES,
    _MESSAGE_CUT,
    _ROOM,
    _edit_mode,  # noqa: F401
    _go,
    _open,
    _places,
    _step,
    _tops,
)
from .test_menu_map_move import _drag, _menu_as_stored, _publish  # noqa: E402
from .test_menu_order_form_upgrade import _seed  # noqa: E402

pytestmark = pytest.mark.e2e

COMPLETE = "Completa este paso y elige a dónde lleva."
OLD_BUTTONS = "Si lo quitas, los botones de mensajes viejos de este paso dejan de funcionar."
#: Pairs of cards one over the other.
_OVER = """() => {
  const all = [...document.querySelectorAll('.qm .react-flow__node:has(.qm-step)')]
    .map(e => [e.dataset.id, e.getBoundingClientRect()]);
  return all.flatMap(([a, r], i) => all.slice(i + 1).filter(([, s]) =>
    r.left < s.right - 1 && s.left < r.right - 1 && r.top < s.bottom - 1 && s.top < r.bottom - 1
  ).map(([b]) => [a, b]));
}"""


def _strip(page: Page, name: str) -> Locator:
    return page.locator(".qm-strip").get_by_role("button", name=name, exact=True)


def _said(page: Page) -> Locator:
    return page.locator(".qm-strip").get_by_role("status")


def _text(page: Page) -> Locator:
    return page.locator("#whatsapp-menu-step-panel textarea").first


def _add_here(page: Page, step: str, at: int, kind: str) -> None:
    _step(page, step).locator(".qm-exit").nth(at).click()
    _strip(page, "Agregar un paso aquí").click()
    page.get_by_role("menuitem", name=kind, exact=True).click()


def _new(page: Page, before: dict[str, object]) -> str:
    """The step that was not there."""
    expect(page.locator(".qm .react-flow__node:has(.qm-step)")).to_have_count(len(before) + 1)
    [new] = set(_places(page)) - set(before)
    return new


def _real(errors: list[str]) -> list[str]:
    return [e for e in errors if "SideEffect(NullComponent)" not in e]


def test_building_and_publishing_a_menu(chats_page: Page) -> None:
    page = chats_page
    tenant = page._qualify_e2e_tenant_id
    _seed(tenant, two_buttons=False)
    menu = _menu(14)
    for node in menu["nodes"].values():  # what the owner has to complete in the starter menu
        for field, value in node.items():
            if isinstance(value, str):
                node[field] = re.sub(r"\[[^]]*\]", "listo", value)
    _save(tenant, menu)
    errors = _errors(page)
    _open(page, width=1440, height=900)
    before, lines = _places(page), page.evaluate(_LINES)

    # The form, loose; and then connected from the option of the greeting.
    page.get_by_role("button", name="Agregar paso").click()
    assert page.get_by_role("menuitem").count() == 8
    page.get_by_role("menuitem", name="Formulario de pedido").click()
    form = _new(page, before)
    expect(_said(page)).to_have_text("Completa este paso.")
    expect(_text(page)).to_be_focused()
    expect(_step(page, form)).to_have_attribute("aria-current", "true")
    page.wait_for_timeout(700)
    if _SHOTS:
        page.screenshot(path=f"{_SHOTS}/agregado-suelto-1440.png")
    expect(_step(page, form)).to_be_in_viewport(ratio=0.9)
    assert {k: v for k, v in _places(page).items() if k != form}.keys() == before.keys()
    assert page.evaluate(_OVER) == []

    _go(page, "Saludo")
    _step(page, "inicio").locator(".qm-exit").first.click()
    _go(page, "Formulario de pedido")
    _step(page, form).click()
    expect(_said(page)).to_contain_text("lleva a «Formulario de pedido»")
    assert f"inicio:0:{form}" in page.evaluate(_LINES)

    # Its editor, and back.
    _go(page, "Formulario de pedido")
    page.get_by_role("button", name="Editar Formulario de pedido").click()
    _text(page).fill("Haz tu pedido en este formulario.")
    expect(_step(page, form)).to_contain_text("Haz tu pedido en este formulario.")

    # The conversation.
    page.get_by_role("radio", name="Vista previa").click()
    page.get_by_role("button", name="Reiniciar").click()
    preview = page.locator("#whatsapp-menu-preview")
    preview.get_by_role("textbox").fill("hola")
    preview.get_by_role("textbox").press("Enter")
    label = _step(page, "inicio").locator(".qm-exit").first.get_attribute("aria-label")
    name = label.split("«")[1].rstrip("»")
    preview.get_by_role("button", name=name).first.click()
    expect(preview.get_by_text("Haz tu pedido en este formulario.")).to_be_visible()
    _shot(page, "armar-conversacion")
    page.set_viewport_size({"width": 1440, "height": 900})

    # Saved and published, with nothing of Meta behind.
    switch = SWITCHES_DIR / f"whatsapp-graph-{tenant}"
    switch.touch()
    try:
        page.get_by_role("button", name="Publicar en mi WhatsApp").first.click()
        window = page.get_by_role("alertdialog")
        window.get_by_role("button", name="Sí, publicar").click()
        expect(window).to_have_count(0)
        expect(page.get_by_text("ya está activo en WhatsApp").first).to_be_visible()
    finally:
        switch.unlink()
    assert any(form in str(row) for row in _menu_as_stored(tenant))
    assert set(page.evaluate(_LINES)) - set(lines) == {f"inicio:0:{form}"}
    assert not _real(errors), errors


def test_a_step_on_a_connection_and_what_is_asked_first(chats_page: Page) -> None:
    page = chats_page
    tenant = page._qualify_e2e_tenant_id
    _seed(tenant, two_buttons=False)
    stored = _menu_as_stored(tenant)
    errors, socket = _errors(page), _Socket(page)
    _open(page, width=1440, height=900)
    # One put by hand stays where it is.
    _drag(page, _step(page, "horario"), 40, 30)
    page.wait_for_timeout(700)
    _go(page, "Saludo")
    before, lines = _places(page), page.evaluate(_LINES)
    first = _step(page, "inicio").locator(".qm-exit").first
    first.click()
    expect(_strip(page, "Agregar un paso aquí")).to_be_visible()
    _shot(page, "agregar-aqui")
    page.set_viewport_size({"width": 1440, "height": 900})
    _strip(page, "Agregar un paso aquí").click()
    assert page.get_by_role("menuitem").count() == 8
    if _SHOTS:
        page.screenshot(path=f"{_SHOTS}/agregar-tipos-1440.png")
    # Escape closes the list and, again, gives the option up.
    page.keyboard.press("Escape")
    expect(page.get_by_role("menuitem")).to_have_count(0)
    expect(_said(page)).to_contain_text("¿A dónde lleva")
    page.keyboard.press("Escape")
    expect(first).to_be_focused()

    # A step with several exits: the first one goes on, and the rest is to be chosen.
    sent, _got = socket.of(page, lambda: _add_here(page, "inicio", 0, "Botones"))
    assert sum("map_add" in one for one in sent) == 1, sent
    new = _new(page, before)
    expect(_said(page)).to_have_text(COMPLETE)
    expect(_text(page)).to_be_focused()
    expect(_step(page, new)).to_contain_text("Falta completar")
    page.wait_for_timeout(700)
    expect(_step(page, new)).to_be_in_viewport(ratio=0.9)
    now = page.evaluate(_LINES)
    assert set(now) - set(lines) == {f"inicio:0:{new}", f"{new}:0:productos"}
    assert set(lines) - set(now) == {"inicio:0:productos"}
    assert page.evaluate(_OVER) == []
    expect(page.get_by_role("button", name="Guardar sin publicar").first).to_be_disabled()
    _shot(page, "agregado")
    page.set_viewport_size({"width": 1440, "height": 900})

    # What is typed there is not a key of the map.
    _text(page).fill("Hola!")
    page.keyboard.press("Backspace")
    page.keyboard.press("Delete")
    expect(_text(page)).to_have_value("Hola")
    expect(_step(page, new)).to_be_visible()
    page.get_by_role("button", name="Deshacer", exact=True).first.click()  # the text
    page.get_by_role("button", name="Deshacer", exact=True).first.click()  # the step, whole
    expect(_step(page, new)).to_have_count(0)
    assert page.evaluate(_LINES) == lines

    # One that ends the conversation is asked first.
    _go(page, "Saludo")
    final = "Este paso termina la conversación: «Ver menú y pedir» puede quedar sin conectar."
    _add_here(page, "inicio", 0, "Pasar a una persona")
    expect(_said(page)).to_have_text(final)
    expect(_strip(page, "No agregar")).to_be_focused()
    assert page.evaluate(_LINES) == lines
    _shot(page, "agregar-final-aviso")
    page.set_viewport_size({"width": 1440, "height": 900})
    _strip(page, "No agregar").click()
    expect(_said(page)).to_have_text("")
    expect(first).to_be_focused()
    assert page.evaluate(_LINES) == lines
    _add_here(page, "inicio", 0, "Pasar a una persona")
    _strip(page, "Agregar").click()
    new = _new(page, before)
    expect(_said(page)).to_have_text("Completa este paso.")
    expect(_text(page)).to_be_focused()
    assert f"inicio:0:{new}" in page.evaluate(_LINES)
    assert _menu_as_stored(tenant) == stored
    assert not _real(errors), errors


def test_removing_with_the_button_and_the_keyboard(chats_page: Page) -> None:
    page = chats_page
    tenant = page._qualify_e2e_tenant_id
    _seed(tenant, two_buttons=False)
    errors, socket = _errors(page), _Socket(page)
    _open(page, width=1440, height=900)
    _go(page, "Horario")
    before, lines = _places(page), page.evaluate(_LINES)
    to_it = sum(line.endswith(":horario") for line in lines)
    left = "1 opción quedó" if to_it == 1 else f"{to_it} opciones quedaron"

    # The button: never published, so nothing is asked.
    _strip(page, "Quitar este paso").click()
    expect(_step(page, "horario")).to_have_count(0)
    expect(_said(page)).to_contain_text(f"Quitaste «Horario». {left} sin destino.")
    assert page.evaluate("document.activeElement.classList.contains('react-flow__node')")
    page.wait_for_timeout(700)
    assert page.evaluate(_FOCUS_SEEN)
    now = _places(page)
    assert now == {k: v for k, v in before.items() if k != "horario"}
    _shot(page, "quitado")
    page.set_viewport_size({"width": 1440, "height": 900})
    _strip(page, "Deshacer").click()
    expect(_step(page, "horario")).to_be_focused()
    page.wait_for_timeout(700)
    assert page.evaluate(_FOCUS_SEEN)
    assert page.evaluate(_LINES) == lines

    # Delete, with the focus on the step; on one of its options it does nothing.
    page.keyboard.press("Space")
    expect(_step(page, "horario").locator(".qm-exit")).to_be_focused()
    sent, _got = socket.of(page, lambda: page.keyboard.press("Delete"))
    assert sent == [], sent
    page.keyboard.press("Escape")
    expect(_step(page, "horario")).to_be_focused()
    page.keyboard.press("Backspace")
    expect(_step(page, "horario")).to_have_count(0)
    _strip(page, "Deshacer").click()
    expect(_step(page, "horario")).to_be_focused()

    # Published: said before, and it can be left as it is.
    _publish(tenant)
    page.keyboard.press("Delete")
    expect(_said(page)).to_have_text(OLD_BUTTONS)
    expect(_strip(page, "No quitar")).to_be_focused()
    _shot(page, "quitar-aviso")
    page.set_viewport_size({"width": 1440, "height": 900})
    _strip(page, "No quitar").focus()  # the pictures took it
    page.keyboard.press("Escape")
    expect(_said(page)).to_have_text("")
    expect(_step(page, "horario")).to_be_focused()
    assert page.evaluate(_LINES) == lines
    page.keyboard.press("Delete")
    _strip(page, "Quitar").click()
    expect(_step(page, "horario")).to_have_count(0)
    expect(_said(page)).to_contain_text("Quitaste «Horario».")

    # The start step says so.
    _go(page, "Saludo")
    _strip(page, "Quitar este paso").click()
    _strip(page, "Quitar").click()
    expect(_said(page)).to_contain_text("el inicio de tu menú")
    assert not _real(errors), errors


@pytest.mark.parametrize("steps", [12, 26])
def test_the_messages_are_whole_at_1280(chats_page: Page, steps: int) -> None:
    page = chats_page
    tenant = page._qualify_e2e_tenant_id
    _seed(tenant, two_buttons=False)
    menu = _menu(steps)
    names = {
        "inicio": "Bienvenida a la tienda de arepas de doña Carmen y sus hijas",
        "horario": "Horario de atención de lunes a domingo y días feriados",
        "mas_preguntas": "Más preguntas frecuentes de los clientes del barrio",
        "productos": "Arepas, empanadas, jugos y combos para toda la familia",
    }
    for step, name in names.items():
        menu["nodes"][step]["title"] = name
    _save(tenant, menu)
    _open(page, width=1280, height=800)

    def whole(what: str) -> None:
        page.wait_for_timeout(500)  # the page may still be scrolling
        cut, room = page.evaluate(_MESSAGE_CUT), page.evaluate(_ROOM)
        print(f"{steps} steps, {what}: {room} px, {_said(page).inner_text()!r}")
        assert cut <= 0, (what, _said(page).inner_text())
        assert room >= 300, (what, room)
        assert len(_tops(page)) == 1, what

    whole("quiet")
    _go(page, "Bienvenida")
    whole("the start, chosen")
    _go(page, "Horario")
    expect(_strip(page, "Empezar por este paso")).to_be_visible()
    whole("another, chosen")
    _shot(page, f"elegido-{steps}")
    page.set_viewport_size({"width": 1280, "height": 800})
    _go(page, "Bienvenida")
    _step(page, "inicio").locator(".qm-exit").first.click()
    whole("connecting")
    page.keyboard.press("Escape")
    _add_here(page, "inicio", 0, "Pasar a una persona")
    whole("asked")
    _strip(page, "No agregar").click()
    _add_here(page, "inicio", 0, "Texto")
    expect(_said(page)).to_have_text(COMPLETE)
    whole("added")
    page.wait_for_timeout(700)
    assert page.evaluate(_OVER) == []
    if steps <= 15:
        _looks_right(page)
    _go(page, "Horario")
    _strip(page, "Quitar este paso").click()
    expect(_said(page)).to_contain_text("Quitaste «Horario")
    whole("removed")
    _go(page, "Bienvenida")
    _strip(page, "Quitar este paso").click()
    expect(_said(page)).to_contain_text("el inicio de tu menú")
    page.wait_for_timeout(700)
    assert page.evaluate(_FOCUS_SEEN)
    whole("start removed")
    _shot(page, f"quitado-inicio-{steps}")
