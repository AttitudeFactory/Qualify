"""m-25434831: «El mapa de tu menú» on a phone (360x800, a finger), and with the keyboard on a
computer. A real phone and a real screen reader are still to be tried by a person."""

import re
from collections.abc import Callable
from typing import Any

import pytest

pytest.importorskip("playwright")

from playwright.sync_api import Locator, Page  # noqa: E402

from .conftest import FAKE_ENV, expect  # noqa: E402
from .test_menu_map import (  # noqa: E402
    _AT,
    _CARD,
    _canvas,
    _errors,
    _looks_right,
    _menu,
    _panel,
    _save,
    _versions,
)
from .test_menu_map_move import _touch  # noqa: E402
from .test_menu_order_form_upgrade import _seed  # noqa: E402

FAKE_ENV["QUALIFY_MENU_MAP"] = "view"

pytestmark = pytest.mark.e2e

PHONE = {"width": 360, "height": 800}
TITLE = "#whatsapp-menu-step-title"
# How much of the first thing is under the second, in px: «Editar» over the texts of its step.
_COVERS = """() => {
  const b = document.querySelector('.qm-edit').getBoundingClientRect();
  return [...document.querySelectorAll('.qm-step *')].filter(e => {
    if (e.children.length || !e.textContent.trim()) return false;
    const r = e.getBoundingClientRect();
    return r.left < b.right - 1 && b.left < r.right - 1
        && r.top < b.bottom - 1 && b.top < r.bottom - 1;
  }).map(e => e.textContent);
}"""


def _big_menu() -> dict[str, Any]:
    """The ticket's example: 25 steps, a list of 10 options and 20 ways back to the start."""
    data = _menu(24)
    nodes = data["nodes"]
    rows = nodes["tema_1"]["sections"][0]["rows"]
    rows.append({"id": "r_1_9", "title": "Duda 1.9", "next": "duda_1_9"})
    for i in range(10):
        nodes[f"duda_1_{i}"] = {
            "kind": "buttons",
            "title": f"Duda 1.{i}",
            "body": f"Esta es la respuesta a la duda {i}.",
            "options": [
                {"id": f"v_{i}_a", "label": "Volver al inicio", "next": "inicio"},
                {"id": f"v_{i}_b", "label": "Tengo otra duda", "next": "inicio"},
            ],
        }
    assert len(nodes) == 25 and len(rows) == 10
    return data


def _open_list(page: Page, base: str) -> None:
    page.goto(f"{base}/chats/ajustes/whatsapp")
    page.get_by_role("button", name="Más opciones (avanzado)").click(timeout=60_000)


def _fingers(page: Page) -> None:
    page.context.new_cdp_session(page).send(
        "Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 5}
    )


def _tap(page: Page, x: float, y: float) -> None:
    cdp = page.context.new_cdp_session(page)
    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    page.wait_for_timeout(700)


def _tap_on(page: Page, what: Locator) -> None:
    box = what.bounding_box()
    _tap(page, box["x"] + min(60, box["width"] / 2), box["y"] + min(30, box["height"] / 2))


def _uncovered(page: Page) -> None:
    """The buttons of the map can be tapped whole: nothing is over them, also on its side."""
    for name in ("Acercar", "Alejar", "Ver todo el menú", "Listo, ir a publicar"):
        button = page.get_by_role("button", name=name, exact=True)
        expect(button).to_be_in_viewport(ratio=1)
        _big_enough(button)
        assert button.evaluate(
            """e => { const r = e.getBoundingClientRect(), x = r.left + r.width / 2;
              return [r.top + 3, r.bottom - 3].every(
                y => e.contains(document.elementFromPoint(x, y))); }"""
        ), name


def _big_enough(what: Locator) -> None:
    box = what.bounding_box()
    assert box["width"] >= 43.5 and box["height"] >= 43.5, box


def _inside(page: Page, what: Locator) -> bool:
    frame, box = page.locator(".qm-canvas").bounding_box(), what.bounding_box()
    return (
        frame["x"] - 1 <= box["x"]
        and box["x"] + box["width"] <= frame["x"] + frame["width"] + 1
        and frame["y"] - 1 <= box["y"]
        and box["y"] + min(box["height"], 60) <= frame["y"] + frame["height"] + 1
    )


def _back_stays(page: Page) -> None:
    """«‹ Mapa» is there to be tapped with the editor scrolled to its end."""
    scrolled = "document.querySelector('.q-map-step').scrollTop"
    before = page.evaluate(scrolled)
    _panel(page).locator("input:visible, textarea:visible").last.scroll_into_view_if_needed()
    assert page.evaluate(scrolled) > before
    back = page.get_by_role("button", name="Volver al mapa")
    expect(back).to_be_in_viewport(ratio=1)
    assert back.bounding_box()["y"] < 60
    assert back.evaluate(
        """e => { const r = e.getBoundingClientRect();
          return e.contains(document.elementFromPoint(
            r.left + r.width / 2, r.top + r.height / 2)); }"""
    )


def _go_to(page: Page, name: str) -> None:
    page.get_by_role("combobox", name="Ir a un paso").click()
    # After the name, what the step still needs: «Horario · Falta completar».
    page.get_by_role("option", name=re.compile(f"^{re.escape(name)}( ·|$)")).click()
    page.wait_for_timeout(700)


def test_the_map_on_a_phone(chats_page: Page) -> None:
    from Qualify.whatsapp_menu_map_state import TOOLBAR_ELEMENT_ID

    page = chats_page
    tenant = page._qualify_e2e_tenant_id
    _seed(tenant, two_buttons=False)
    _save(tenant, _big_menu())
    versions = _versions(tenant)
    base = re.match(r"https?://[^/]+", page.url)[0]
    errors = _errors(page)
    page.set_viewport_size(PHONE)
    _fingers(page)

    # It opens as a list, and the map is one tap away.
    _open_list(page, base)
    as_list = page.get_by_role("radio", name="Lista", exact=True)
    as_map = page.get_by_role("radio", name="Mapa", exact=True)
    expect(as_list).to_be_checked()
    _big_enough(as_map)
    as_map.click()
    canvas = _canvas(page)
    expect(page).to_have_url(re.compile("flujo=mapa&paso=1"))

    # The whole view, nothing wider than it, and nothing of the page behind.
    assert page.locator(".q-map-view").bounding_box() == {"x": 0, "y": 0, **PHONE}
    assert page.evaluate("document.querySelector('.q-map-view').scrollWidth") <= 360
    expect(page.get_by_role("navigation")).to_have_count(0)  # hidden: out of the reader's tree
    _uncovered(page)
    _big_enough(page.get_by_role("combobox", name="Ir a un paso"))

    # The start is there to be read, in one column, with every line in its place.
    start = page.locator(_CARD.format("inicio"))
    assert _inside(page, start)
    zoom = page.evaluate(
        "new DOMMatrix(document.querySelector('.react-flow__viewport').style.transform).a"
    )
    assert zoom >= 0.78, zoom
    _looks_right(page)
    lefts = {round(c.bounding_box()["x"]) for c in page.locator(".react-flow__node-step").all()}
    assert len(lefts) == 1, lefts

    # It opens on the step chosen in the list, which always has one; the background lets go of it.
    expect(start).to_have_attribute("aria-current", "true")
    expect(page.locator(".qm-edit")).to_have_count(1)
    frame = canvas.bounding_box()
    _tap(page, frame["x"] + 3, frame["y"] + frame["height"] / 2)
    expect(page.locator(".qm-edit")).to_have_count(0)

    # A finger moves the map and chooses nothing; a tap chooses, the background lets go.
    box, at = start.bounding_box(), page.evaluate(_AT)
    middle = box["x"] + 60, box["y"] + 60
    _touch(page, middle, (middle[0], middle[1] - 50))
    page.wait_for_timeout(500)
    assert page.evaluate(_AT) != at
    expect(page.locator(".qm-step.is-selected")).to_have_count(0)
    _tap_on(page, start)
    expect(start).to_have_attribute("aria-current", "true")
    edit = page.locator(".qm-edit")
    expect(edit).to_have_count(1)
    _big_enough(edit)
    assert page.evaluate(_COVERS) == []
    frame = canvas.bounding_box()
    _tap(page, frame["x"] + 3, frame["y"] + frame["height"] / 2)
    expect(edit).to_have_count(0)
    expect(page).to_have_url(re.compile("flujo=mapa&paso=1"))

    # «Ir a un paso» finds one far away, chooses it, and its «Editar» is in sight.
    _go_to(page, "Duda 1.7")
    far = page.locator(_CARD.format("duda_1_7"))
    expect(far).to_have_attribute("aria-current", "true")
    assert _inside(page, far)
    expect(edit).to_be_in_viewport(ratio=1)
    edit.click()
    expect(page.locator(TITLE)).to_be_focused()
    _back_stays(page)  # here: the editor of this step is taller than the phone
    page.get_by_role("button", name="Volver al mapa").click()
    expect(page).to_have_url(re.compile("flujo=mapa&paso=1"))
    expect(_panel(page)).to_have_count(0)
    _go_to(page, "Horario")
    horario = page.locator(_CARD.format("horario"))
    expect(edit).to_have_count(1)
    assert _inside(page, horario)

    # The editor takes the place of the map; «Mapa» and «atrás» return to the same view, also
    # with the step partly out of it.
    box, frame = horario.bounding_box(), canvas.bounding_box()
    middle = box["x"] + 60, box["y"] + 60
    _touch(page, middle, (middle[0], middle[1] - (box["y"] - frame["y"] + 30)))
    page.wait_for_timeout(500)
    assert horario.bounding_box()["y"] < frame["y"]
    backs: list[Callable[[], Any]] = [
        lambda: page.get_by_role("button", name="Volver al mapa").click(),
        page.go_back,
    ]
    for n, back in enumerate(backs):
        at = page.evaluate(_AT)
        edit.click()
        expect(page).to_have_url(re.compile("flujo=mapa&paso=2"))
        expect(page.locator(TITLE)).to_be_focused()
        assert page.locator(".q-map-step").bounding_box() == {"x": 0, "y": 0, **PHONE}
        expect(page.get_by_role("combobox", name="Ir a un paso")).to_have_count(0)
        field = _panel(page).locator("textarea").first
        field.click()
        page.keyboard.press("Control+A")
        page.keyboard.type(f"Abrimos de martes a domingo. {n}")
        page.wait_for_timeout(700)
        back()
        expect(page).to_have_url(re.compile("flujo=mapa&paso=1"))
        expect(_panel(page)).to_have_count(0)
        expect(horario).to_contain_text(f"Abrimos de martes a domingo. {n}")
        expect(horario).to_have_attribute("aria-current", "true")
        assert page.evaluate(_AT) == at
        expect(edit).to_have_count(1)

    # Turning the phone, also past `lg` and with the editor open: draft, step and address stay.
    for editing in (False, True):
        if editing:
            edit.click()
            expect(page.locator(TITLE)).to_be_focused()
        address = page.url
        for width, height in ((800, 360), (1366, 1024), (360, 800)):
            page.set_viewport_size({"width": width, "height": height})
            page.wait_for_timeout(1_500)
            assert page.url == address
            expect(page.locator(".qm-canvas")).to_have_count(1)
            if editing:
                field = _panel(page).locator("textarea").first
                expect(field).to_have_value("Abrimos de martes a domingo. 1")
            else:
                expect(horario).to_have_attribute("aria-current", "true")
                assert _inside(page, horario), (width, height)
                if width < 1280:
                    expect(edit).to_be_in_viewport(ratio=1)
                    _uncovered(page)
    page.go_back()
    expect(_panel(page)).to_have_count(0)

    # «Atrás» leaves the map, with the draft; the phone does not remember the map.
    page.go_back()
    expect(as_list).to_be_checked()
    expect(page.locator(".qm-canvas")).to_have_count(0)
    expect(page.get_by_text("Cambios sin guardar").first).to_be_visible()

    # An entry, and the foot, leave the map for what they name.
    as_map.click()
    _canvas(page)
    page.locator(".react-flow__node[data-id^='entry:']").first.dispatch_event("click")
    expect(page.locator("#whatsapp-menu-entry")).to_be_focused()
    as_map.click()
    _canvas(page)
    page.get_by_role("button", name="Listo, ir a publicar").click()
    expect(page.locator(".qm-canvas")).to_have_count(0)
    expect(page.locator(f"#{TOOLBAR_ELEMENT_ID}")).to_be_focused()
    expect(page.get_by_role("navigation").first).to_be_visible()

    assert _versions(tenant) == versions, "looking at the map saved something"
    errors = [e for e in errors if "SideEffect(NullComponent)" not in e]
    assert not errors, errors


def test_the_guided_link_opens_the_map_on_a_phone(chats_page: Page) -> None:
    page = chats_page
    _seed(page._qualify_e2e_tenant_id, two_buttons=False)
    base = re.match(r"https?://[^/]+", page.url)[0]
    page.set_viewport_size(PHONE)
    page.goto(f"{base}/chats/ajustes/whatsapp")
    expect(page.get_by_role("button", name="Más opciones (avanzado)")).to_be_visible(timeout=60_000)
    for step in (2, 3, 4):
        page.get_by_role("button", name="Siguiente", exact=True).click()
        expect(page.get_by_text(f"Paso {step} de 4")).to_be_visible()
    link = page.get_by_role("button", name="Ver mi menú como mapa")
    _big_enough(link)
    link.click()
    _canvas(page)
    page.get_by_role("button", name="Volver a Paso 4").click()
    expect(link).to_be_visible()


def test_the_map_with_the_keyboard(chats_page: Page) -> None:
    page = chats_page
    tenant = page._qualify_e2e_tenant_id
    _seed(tenant, two_buttons=False)
    base = re.match(r"https?://[^/]+", page.url)[0]
    page.emulate_media(reduced_motion="reduce")
    page.set_viewport_size({"width": 1440, "height": 900})
    _open_list(page, base)
    page.get_by_role("radio", name="Mapa", exact=True).click()
    canvas = _canvas(page)
    start = page.locator(_CARD.format("inicio"))

    # The way out comes before the map; the map is one stop, and no line is one.
    to_list = page.get_by_role("button", name="Ir a la lista")
    assert to_list.evaluate(
        "(e, map) => !!(e.compareDocumentPosition(map) & Node.DOCUMENT_POSITION_FOLLOWING)",
        canvas.element_handle(),
    )
    assert canvas.locator("[tabindex='0']").count() == 1
    assert canvas.locator(".react-flow__edge[tabindex='0'], .qm-line[tabindex]").count() == 0

    # What is read: name, kind, where it leads.
    heard = start.get_attribute("aria-label")
    print("the start is read:", heard)
    assert re.match(r"^Saludo\. .*Lleva a .+ y .+\.", heard), heard

    # In the order of the conversation, from the start to a step it leads to; Enter and back.
    start.focus()
    seen = ["inicio"]
    for _ in range(4):
        page.keyboard.press("ArrowRight")
        seen.append(page.evaluate("document.activeElement.dataset.id"))
    assert len(set(seen)) == 5, seen
    step = page.locator(_CARD.format(seen[-1]))
    at = page.evaluate(_AT)
    page.wait_for_timeout(100)
    assert page.evaluate(_AT) == at, "it glides although the person asked for less motion"
    page.keyboard.press("Enter")
    expect(page.locator(TITLE)).to_be_focused()
    page.go_back()
    expect(_panel(page)).to_have_count(0)
    expect(step).to_be_focused()

    # Moving a step says which way, and why it went back.
    said = page.locator(".qm-spoken")
    start.focus()
    page.keyboard.down("Shift")
    page.keyboard.press("ArrowDown")
    expect(said).to_have_text(re.compile(r"^Moviendo «.+» hacia abajo\."))
    page.keyboard.up("Shift")
    expect(said).to_have_text(re.compile("^Moviste «"))

    # On a phone with a keyboard, the way out shows when the focus gets to it.
    page.set_viewport_size(PHONE)
    _canvas(page)
    skip = page.get_by_role("button", name="Ir a la lista")
    assert skip.bounding_box()["width"] <= 2
    skip.focus()
    page.keyboard.press("Shift+Tab")
    page.keyboard.press("Tab")
    expect(skip).to_be_focused()
    _big_enough(skip)
    page.keyboard.press("Enter")
    expect(page.locator(".qm-canvas")).to_have_count(0)
