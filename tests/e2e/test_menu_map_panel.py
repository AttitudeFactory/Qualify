"""m-25434833: the map of the menu takes the page, and everything is edited in its panel: at its
right on a computer, over it on a phone. A step, each way in, and the test conversation."""

import re
from collections.abc import Iterator

import pytest

pytest.importorskip("playwright")

from playwright.sync_api import Locator, Page  # noqa: E402

from .conftest import SWITCHES_DIR, expect  # noqa: E402
from .test_menu_map import (  # noqa: E402
    _AT,
    _CARD,
    _FOOT,
    _SHOTS,
    _canvas,
    _errors,
    _menu,
    _panel,
    _save,
    _versions,
)
from .test_menu_map_ai import _both_themes  # noqa: E402
from .test_menu_map_build import _real  # noqa: E402
from .test_menu_map_phone import _LAGGED, _big_enough, _fingers, _inside, _open_list  # noqa: E402
from .test_menu_map_preview import _at, _chat, _marks, _say  # noqa: E402
from .test_menu_order_form_upgrade import _seed  # noqa: E402

pytestmark = pytest.mark.e2e

TITLE = "#whatsapp-menu-step-title"
PHONE = (360, 740)
COMPUTER = (1366, 640)
_MODE = SWITCHES_DIR / "menu-map"
_SIZE = """s => {
  const r = document.querySelector(s).getBoundingClientRect();
  return [r.width, r.height];
}"""
_HEADER = """() => parseFloat(getComputedStyle(document.querySelector('.q-page-body'))
  .getPropertyValue('--q-sticky-header-height'))"""
_TOP = "() => document.querySelector('.q-map-view').getBoundingClientRect().top"
_ZOOM = "() => new DOMMatrix(document.querySelector('.react-flow__viewport').style.transform).a"


@pytest.fixture(autouse=True)
def _mode() -> Iterator[None]:
    _MODE.write_text("edit", encoding="utf-8")
    yield
    _MODE.unlink()


def _start(page: Page, size: tuple[int, int]) -> object:
    tenant = page._qualify_e2e_tenant_id
    _seed(tenant, two_buttons=False)
    menu = _menu(14)
    menu["entry"]["keywords"]["horario"] = "horario"
    _save(tenant, menu)
    page.set_viewport_size({"width": size[0], "height": size[1]})
    if size[0] < 1280:
        _fingers(page)
    _open_list(page, re.match(r"https?://[^/]+", page.url)[0])
    page.get_by_role("radio", name="Mapa", exact=True).click()
    _canvas(page)
    page.wait_for_timeout(1_000)  # the page goes to the map
    return tenant


def _node(page: Page, start: str) -> Locator:
    return page.locator(f".qm .react-flow__node[data-id^='{start}']").first


def _open(page: Page, node: Locator, title: str) -> None:
    """With the keyboard, as a click, also when the card is out of the frame."""
    node.evaluate("e => e.focus({preventScroll: true})")
    page.keyboard.press("Enter")
    expect(page.locator(TITLE)).to_have_text(title)
    expect(page.locator(TITLE)).to_be_focused()


def _close(page: Page) -> None:
    phone = page.viewport_size["width"] < 1280
    page.get_by_role("button", name="Volver al mapa" if phone else "Cerrar panel").click()
    expect(_panel(page)).to_have_count(0)


def _open_preview(page: Page) -> None:
    page.get_by_role("button", name="Vista previa", exact=True).click()
    expect(_chat(page)).to_be_visible()


@pytest.mark.parametrize("mode", ["view", "edit"])
@pytest.mark.parametrize(
    ("width", "height", "tall"), [(1366, 640, 380), (1280, 800, 520), (1920, 1080, 800)]
)
def test_the_map_takes_the_page(
    chats_page: Page, width: int, height: int, tall: int, mode: str
) -> None:
    page = chats_page
    _MODE.write_text(mode, encoding="utf-8")
    _start(page, (width, height))
    card, canvas = (page.evaluate(_SIZE, s) for s in (".q-map-view", ".qm-canvas"))
    body = page.evaluate(_SIZE, ".qm-body")
    print(f"{mode} {width}x{height}: card {card}, drawing {canvas}, with its lanes {body}")
    assert canvas[1] >= tall
    # The width the menu of the page leaves, less the edges of the card.
    beside = page.locator("main.q-panel").evaluate("e => e.clientWidth")
    assert card[0] >= beside - 80 and body[0] >= card[0] - 40, (beside, card, body)
    assert body[0] >= 1000 or width < 1366
    # Opening it left the card in the window, whole, and the header out of it.
    assert 0 <= page.evaluate(_TOP) <= 24 and page.evaluate(_FOOT) >= 0
    names = ["Lista", "Mapa", "Alejar", "Acercar", "Ver todo el menú", "Vista previa"]
    for name in names:
        role = "radio" if name in ("Lista", "Mapa") else "button"
        expect(page.get_by_role(role, name=name, exact=True)).to_be_in_viewport(ratio=1)
    expect(page.get_by_role("combobox", name="Ir a…")).to_be_in_viewport(ratio=1)
    expect(page.locator(".q-page-header")).not_to_be_in_viewport()
    expect(page.get_by_text("Vista previa", exact=True)).to_have_count(1)
    expect(page.locator("#whatsapp-menu-entry")).to_have_count(0)
    # Without the map the header stays again.
    page.get_by_role("radio", name="Lista", exact=True).click()
    header = page.locator(".q-page-header")
    expect(header).to_have_css("position", "sticky")
    expect(page.locator("#whatsapp-menu-entry")).to_be_visible()
    page.wait_for_function(f"() => ({_HEADER})() > 40")


def test_the_panel_opens_beside_the_map_and_closes(chats_page: Page) -> None:
    page = chats_page
    tenant = _start(page, COMPUTER)
    errors = _errors(page)
    versions = _versions(tenant)
    opener = page.get_by_role("button", name="Vista previa", exact=True)
    expect(_panel(page)).to_have_count(0)  # closed by default
    if _SHOTS:
        _both_themes(page, "panel-cerrado-1366")
    wide, top = page.evaluate(_SIZE, ".q-map-view"), page.evaluate(_TOP)

    # A step: beside the map, which gets narrower with the step in sight and the zoom it had.
    start, zoom = page.locator(_CARD.format("inicio")), page.evaluate(_ZOOM)
    _open(page, start, "Saludo")
    expect(page).to_have_url(re.compile("flujo=mapa&paso=2"))
    page.wait_for_timeout(700)
    panel, view = _panel(page).bounding_box(), page.locator(".q-map-view").bounding_box()
    assert view["x"] + view["width"] <= panel["x"] and 350 <= panel["width"] <= 385
    assert abs(panel["height"] - view["height"]) < 2 and view["width"] < wide[0] - 300
    assert page.evaluate(_TOP) == top and page.evaluate(_ZOOM) == zoom
    assert _inside(page, start)
    if _SHOTS:
        _both_themes(page, "panel-paso-1366")

    # Escape closes a list first, and then the panel. The focus goes back to the step.
    page.locator(".q-map-step").get_by_role("combobox").first.click()
    expect(page.get_by_role("listbox")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.get_by_role("listbox")).to_have_count(0)
    expect(_panel(page)).to_have_count(1)
    page.wait_for_timeout(300)
    page.keyboard.press("Escape")
    expect(_panel(page)).to_have_count(0)
    expect(start).to_be_focused()
    expect(page).to_have_url(re.compile("flujo=mapa&paso=1"))
    assert page.evaluate(_SIZE, ".q-map-view") == wide

    # The conversation, from its button; the mark is seen beside it.
    _open_preview(page)
    _say(page, "horario")
    _at(page, "horario")
    expect(_chat(page)).to_be_in_viewport(ratio=1)
    assert page.evaluate(_TOP) == top
    if _SHOTS:
        _both_themes(page, "panel-vista-previa-1366")
    talk = page.locator("#whatsapp-menu-preview-chat").inner_text()
    _chat(page).fill("a medio escribir")

    # «Editar» with nothing open yet: the chosen step. The conversation and its text stay.
    page.get_by_role("radio", name="Editar", exact=True).click()
    expect(page.locator(TITLE)).to_have_text("Saludo")
    field = _panel(page).locator("textarea").first
    field.fill("¿Qué necesitas hoy, prueba?")
    page.get_by_role("radio", name="Vista previa", exact=True).click()
    assert page.locator("#whatsapp-menu-preview-chat").inner_text() == talk
    expect(_chat(page)).to_have_value("a medio escribir")
    page.get_by_role("radio", name="Editar", exact=True).click()
    expect(field).to_have_value("¿Qué necesitas hoy, prueba?")
    page.get_by_role("button", name="Cerrar panel").click()
    expect(_panel(page)).to_have_count(0)
    expect(opener).to_be_focused()

    # The address: one entry for the panel, whatever was seen in it; a reload keeps the map.
    page.go_forward()
    expect(_panel(page)).to_have_count(1)
    page.go_back()
    expect(_panel(page)).to_have_count(0)
    expect(page.locator(".qm-canvas")).to_have_count(1)
    page.go_back()
    expect(page.locator(".qm-canvas")).to_have_count(0)
    assert _versions(tenant) == versions
    assert not _real(errors), errors


def test_with_less_motion_the_panel_is_there_at_once(chats_page: Page) -> None:
    page = chats_page
    _start(page, COMPUTER)
    page.emulate_media(reduced_motion="reduce")
    _open_preview(page)
    assert _panel(page).evaluate("e => getComputedStyle(e).animationName") == "none"
    page.emulate_media(reduced_motion="no-preference")
    assert _panel(page).evaluate("e => getComputedStyle(e).animationName") == "q-map-panel"


@pytest.mark.parametrize("size", [COMPUTER, PHONE])
def test_each_way_in_is_edited_from_its_place(chats_page: Page, size: tuple[int, int]) -> None:
    page = chats_page
    tenant = _start(page, size)
    errors, versions = _errors(page), _versions(tenant)
    phone, panel = size == PHONE, _panel(page)

    def undo() -> None:
        """On a phone that draft is undone in the list, as always."""
        page.get_by_role("button", name="Deshacer", exact=True).first.click()

    # Each kind opens with its own settings only.
    for start, title, has in (
        ("entry:start:", "Cuando te escriben", "Bienvenida"),
        ("entry:keyword:", "Palabras clave", "Agregar palabra"),
        ("entry:ice_breaker:", "Preguntas iniciales", "Agregar pregunta"),
        ("entry:command:", "Comandos", "Agregar comando"),
        ("entry:fallback:", "Si seguimos sin entender", "sin entender"),
    ):
        _open(page, _node(page, start), title)
        expect(panel.get_by_text(re.compile(has, re.I)).first).to_be_visible()
        expect(page.locator(".qm-entry.is-selected").first).to_have_count(1)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        if phone:
            assert panel.bounding_box() == {"x": 0, "y": 0, "width": 360, "height": 740}
        else:
            assert page.locator(".qm-entry.is-selected").first.is_visible()
        if _SHOTS:
            _both_themes(page, f"entrada-{start.split(':')[1]}-{size[0]}")
        _close(page)
        expect(_node(page, start)).to_be_focused()

    # Changed: the map says it at once, and it can be undone.
    _open(page, _node(page, "entry:keyword:"), "Palabras clave")
    words = panel.locator("input")
    first, count = words.first.input_value(), words.count()
    words.first.fill("novedades")
    words.first.blur()
    _close(page)
    named = page.locator(".qm-entry", has_text="«novedades»")
    if not phone:
        expect(named).to_have_count(1)
        undo()
        expect(named).to_have_count(0)
    _open(page, _node(page, "entry:keyword:"), "Palabras clave")
    expect(words).to_have_count(count)
    expect(words.first).to_have_value("novedades" if phone else first)

    # The first one of a kind with none: from its place on the map.
    if phone:
        _close(page)
    empty = page.locator(".qm-entry.is-empty")
    expect(empty).to_have_count(2)
    _open(page, _node(page, "entry:ice_breaker:"), "Preguntas iniciales")
    expect(panel.locator("input")).to_have_count(0)
    panel.get_by_role("button", name="Agregar pregunta").click()
    panel.locator("input").first.fill("¿Hacen domicilios?")
    panel.locator("input").first.blur()
    _close(page)
    added = page.locator(".qm-entry", has_text="¿Hacen domicilios?")
    expect(added).to_have_count(1)
    expect(empty).to_have_count(1)
    if phone:
        page.get_by_role("radio", name="Lista", exact=True).click()
        undo()
        page.wait_for_timeout(500)
        page.get_by_role("radio", name="Mapa", exact=True).click()
        _canvas(page)
    else:
        undo()
    expect(added).to_have_count(0)
    assert _versions(tenant) == versions, "it saved something"
    assert not _real(errors), errors


def test_a_way_in_with_the_mouse(chats_page: Page) -> None:
    page = chats_page
    _start(page, (1920, 1080))
    entry = _node(page, "entry:start:")
    page.get_by_role("button", name="Ver todo el menú").click()
    page.wait_for_timeout(700)
    page.get_by_role("combobox", name="Ir a…").click()
    page.get_by_role("option", name="Saludo").click()
    page.wait_for_timeout(700)
    entry.evaluate("e => e.focus({preventScroll: true})")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowUp")
    page.wait_for_timeout(700)
    # The same «Editar» as a step, with the mouse over it.
    entry.hover()
    page.get_by_role("button", name="Editar Cuando te escriben").click()
    expect(page.locator(TITLE)).to_be_focused()
    page.wait_for_timeout(700)
    assert _inside(page, entry)
    if _SHOTS:
        _both_themes(page, "panel-entrada-1920")
    # Another one, with the panel already open: the map goes to it.
    step = page.locator(_CARD.format("horario"))
    assert not _inside(page, step)
    _open(page, step, "Horario")
    page.wait_for_timeout(700)
    assert _inside(page, step)
    if _SHOTS:
        _both_themes(page, "panel-paso-1920")


@pytest.mark.parametrize("lag", [0, 600], ids=["fast", "slow"])
@pytest.mark.parametrize("size", [COMPUTER, PHONE])
def test_what_was_typed_is_not_lost(chats_page: Page, size: tuple[int, int], lag: int) -> None:
    """Type, close at once, open another, and come back: every letter is there."""
    page = chats_page
    page.add_init_script(_LAGGED)
    _start(page, size)
    page.evaluate("lag => { window.__lag = lag }", lag)
    places = {
        "Horario": (page.locator(_CARD.format("horario")), "textarea"),
        "Cuando te escriben": (_node(page, "entry:start:"), "textarea"),
        "Palabras clave": (_node(page, "entry:keyword:"), "input"),
    }
    typed: dict[str, str] = {}
    for round_, how in enumerate(("button", "escape")):
        for title, (node, kind) in places.items():
            _open(page, node, title)
            field = _panel(page).locator(kind).first
            before = typed.get(title, field.input_value())
            expect(field).to_have_value(before)
            field.click()
            page.keyboard.press("Control+End")
            page.keyboard.type(f"prueba{round_}")
            if how == "button":
                page.locator("#whatsapp-menu-close-panel").click()
            else:
                page.keyboard.press("Escape")
            typed[title] = f"{before}prueba{round_}"
            expect(_panel(page)).to_have_count(0)
            expect(node).to_be_focused()  # it comes back here: the next Enter is of the next one
    for title, (node, kind) in places.items():
        _open(page, node, title)
        expect(_panel(page).locator(kind).first).to_have_value(typed[title])
        _close(page)


def test_going_from_a_field_straight_to_another_place(chats_page: Page) -> None:
    """On a computer the map is there to be clicked while a text is being typed."""
    page = chats_page
    _start(page, (1920, 1080))
    start = page.locator(_CARD.format("inicio"))
    _open(page, start, "Saludo")
    page.wait_for_timeout(700)
    field = _panel(page).locator("textarea").first
    was = field.input_value()
    field.click()
    page.keyboard.press("Control+End")
    page.keyboard.type(" prueba")
    other = page.locator(_CARD.format("productos"))
    other.click()
    page.get_by_role("button", name="Editar Ver menú y pedir").click()
    expect(page.locator(TITLE)).to_have_text("Ver menú y pedir")
    expect(page.locator(TITLE)).to_be_focused()
    _open(page, start, "Saludo")
    expect(field).to_have_value(f"{was} prueba")


def test_the_conversation_on_the_map_of_a_phone(chats_page: Page) -> None:
    page = chats_page
    tenant = _start(page, PHONE)
    versions, at = _versions(tenant), page.evaluate(_AT)
    if _SHOTS:
        _both_themes(page, "panel-cerrado-360")
    opener = page.get_by_role("button", name="Vista previa", exact=True)
    expect(opener).to_be_in_viewport(ratio=1)
    _big_enough(opener)
    _open_preview(page)
    assert _panel(page).bounding_box() == {"x": 0, "y": 0, "width": 360, "height": 740}
    _say(page, "horario")
    page.wait_for_timeout(700)
    expect(_chat(page)).to_be_in_viewport(ratio=1)
    if _SHOTS:
        _both_themes(page, "panel-vista-previa-360")
    talk = page.locator("#whatsapp-menu-preview-chat").inner_text()
    _close(page)
    expect(opener).to_be_focused()
    assert _marks(page) == ["horario"] and page.evaluate(_AT) != at
    _at(page, "horario")
    _open_preview(page)
    assert page.locator("#whatsapp-menu-preview-chat").inner_text() == talk
    page.go_back()
    expect(_panel(page)).to_have_count(0)
    expect(page.locator(".qm-canvas")).to_have_count(1)
    assert _versions(tenant) == versions


def test_the_focus_comes_back_to_a_way_in_that_leads_elsewhere(chats_page: Page) -> None:
    page = chats_page
    _start(page, COMPUTER)
    start = _node(page, "entry:start:")
    _open(page, start, "Cuando te escriben")
    was = start.get_attribute("data-id")
    page.locator(".q-map-step").get_by_role("combobox").first.click()
    page.get_by_role("option", name="Horario", exact=True).click()
    expect(start).not_to_have_attribute("data-id", was)
    _close(page)
    expect(start).to_be_focused()


def test_one_of_several_ways_in(chats_page: Page) -> None:
    """Only the one tapped is marked, with its row in sight; «Ir a…» takes to it."""
    page = chats_page
    _start(page, (1366, 640))
    panel, marked = _panel(page), page.locator(".qm-entry.is-selected")
    _open(page, _node(page, "entry:keyword:"), "Palabras clave")
    for word in ("domicilio", "promos", "tortas", "eventos", "parqueadero"):
        rows = panel.locator(".q-map-way")
        had = rows.count()
        panel.get_by_role("button", name="Agregar palabra").click()
        expect(rows).to_have_count(had + 1)
        row = rows.last
        row.locator("input").fill(word)
        row.locator("input").blur()
    row.get_by_role("combobox").click()
    page.get_by_role("option", name="Pedido cancelado", exact=True).click()
    _close(page)

    page.get_by_role("combobox", name="Ir a…").click()
    listed = page.get_by_role("listbox")
    for group in ("Entrada", "Pasos"):
        expect(listed.get_by_text(group, exact=True)).to_be_visible()
    if _SHOTS:
        _both_themes(page, "entrada-ir-a-1366")
    last = page.get_by_role("option", name=re.compile("parqueadero»"))
    last.click()
    node = page.locator(".react-flow__node:has(.qm-entry)", has_text="«parqueadero»")
    expect(node).to_be_focused()
    page.wait_for_timeout(700)
    assert _inside(page, node)
    page.keyboard.press("Enter")
    expect(page.locator(TITLE)).to_be_focused()
    expect(marked).to_have_count(1)
    expect(marked).to_contain_text("«parqueadero»")
    expect(panel.locator(".q-map-way").last.locator("input")).to_be_in_viewport(ratio=1)
    if _SHOTS:
        _both_themes(page, "entrada-una-1366")
    _close(page)
    expect(node).to_be_focused()


def test_the_fields_of_a_way_in_are_big_enough_for_a_finger(chats_page: Page) -> None:
    page = chats_page
    _start(page, PHONE)
    for start, title, add in (
        ("entry:keyword:", "Palabras clave", "Agregar palabra"),
        ("entry:ice_breaker:", "Preguntas iniciales", "Agregar pregunta"),
        ("entry:command:", "Comandos", "Agregar comando"),
    ):
        _open(page, _node(page, start), title)
        _panel(page).get_by_role("button", name=add).click()
        row = _panel(page).locator(".q-map-way").last
        expect(row).to_be_visible()
        for target in row.locator(".rt-TextFieldRoot, button").all():
            box = target.bounding_box()
            assert box["height"] >= 44 and box["width"] >= 44, (title, box)
        if _SHOTS:
            _both_themes(page, f"entrada-fila-{start.split(':')[1]}-360")
        _close(page)
