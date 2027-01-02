"""m-25434831: «El mapa de tu menú» on a phone (360x800, a finger), and with the keyboard on a
computer. A real phone and a real screen reader are still to be tried by a person."""

import os
import re
from collections.abc import Callable
from typing import Any

import pytest

pytest.importorskip("playwright")

from playwright.sync_api import Locator, Page  # noqa: E402

from .conftest import FAKE_ENV, SWITCHES_DIR, expect  # noqa: E402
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
FAKE_ENV["QUALIFY_MENU_MAP_TENANTS"] = "all"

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


def _open_editor(page: Page, base: str) -> None:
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
    page.get_by_role("combobox", name="Ir a…").click()
    # After the name, what the step still needs: «Horario · Falta completar».
    page.get_by_role("option", name=re.compile(f"^{re.escape(name)}( ·|$)")).click()
    page.wait_for_timeout(700)


def test_the_map_on_a_phone(chats_page: Page) -> None:
    page = chats_page
    tenant = page._qualify_e2e_tenant_id
    _seed(tenant, two_buttons=False)
    _save(tenant, _big_menu())
    versions = _versions(tenant)
    base = re.match(r"https?://[^/]+", page.url)[0]
    errors = _errors(page)
    page.set_viewport_size(PHONE)
    _fingers(page)

    _open_editor(page, base)
    canvas = _canvas(page)
    expect(page).to_have_url(re.compile("flujo=mapa&paso=1"))

    # The whole view, nothing wider than it, and nothing of the page behind.
    assert page.locator(".q-map-view").bounding_box() == {"x": 0, "y": 0, **PHONE}
    assert page.evaluate("document.querySelector('.q-map-view').scrollWidth") <= 360
    expect(page.get_by_role("navigation")).to_have_count(0)  # hidden: out of the reader's tree
    _uncovered(page)
    _big_enough(page.get_by_role("combobox", name="Ir a…"))

    # It opens on how the conversation starts. With this many ways in, the start is under them.
    assert _inside(page, page.locator(".react-flow__node-entry[data-id^='entry:start:']"))

    # The start is there to be read, in one column, with every line in its place.
    start = page.locator(_CARD.format("inicio"))
    _go_to(page, "Saludo")
    assert _inside(page, start)
    zoom = page.evaluate(
        "new DOMMatrix(document.querySelector('.react-flow__viewport').style.transform).a"
    )
    assert zoom >= 0.78, zoom
    _looks_right(page)
    lefts = {round(c.bounding_box()["x"]) for c in page.locator(".react-flow__node-step").all()}
    assert len(lefts) == 1, lefts

    # It opens on the start of the menu; the background lets go of it.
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

    # «Ir a…» finds one far away, chooses it, and its «Editar» is in sight.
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
        expect(page.get_by_role("combobox", name="Ir a…")).to_have_count(0)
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

    # «Atrás» leaves the map, with the draft.
    advanced = page.get_by_role("button", name="Más opciones (avanzado)")
    page.go_back()
    expect(advanced).to_be_visible()
    expect(page.locator(".qm-canvas")).to_have_count(0)
    expect(page.get_by_text("Cambios sin guardar").first).to_be_visible()

    # The foot leaves the map for what it names.
    advanced.click()
    _canvas(page)
    page.get_by_role("button", name="Listo, ir a publicar").click()
    expect(page.locator(".qm-canvas")).to_have_count(0)
    expect(page.get_by_text("Paso 4 de 4")).to_be_visible()
    expect(page.get_by_role("button", name="Publicar en mi WhatsApp").first).to_be_visible()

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
    page.get_by_role("button", name="Volver al paso 4").click()
    expect(link).to_be_visible()


def test_the_chosen_step_stays_whole_when_the_map_shrinks(chats_page: Page) -> None:
    """m-25434833: the line above takes one more row, or the browser shows its bars."""
    page = chats_page
    _seed(page._qualify_e2e_tenant_id, two_buttons=False)
    base = re.match(r"https?://[^/]+", page.url)[0]
    errors = _errors(page)
    page.set_viewport_size({"width": 360, "height": 800})
    _fingers(page)
    _open_editor(page, base)
    canvas = _canvas(page)
    _go_to(page, "Horario")
    frame = canvas.bounding_box()
    before = page.locator(_CARD.format("horario"))
    cut = next(  # under it, with its foot out of the frame
        card.get_attribute("data-id")
        for card in page.locator(".react-flow__node-step").all()
        if (box := card.bounding_box())["y"] < frame["y"] + frame["height"] - 40
        and box["y"] + box["height"] > frame["y"] + frame["height"] - 24
    )
    card = page.locator(_CARD.format(cut))

    def whole() -> bool:
        page.wait_for_timeout(500)
        box, now = card.bounding_box(), canvas.bounding_box()
        foot = now["y"] + now["height"] - 24  # the strip of «React Flow»
        return box["y"] >= now["y"] + 44 and box["y"] + box["height"] <= foot

    box = card.bounding_box()
    _tap(page, box["x"] + 60, box["y"] + 20)
    expect(card).to_have_attribute("aria-current", "true")
    assert whole()
    # It came up just enough: the one above is still there to be tapped.
    assert before.bounding_box()["y"] + before.bounding_box()["height"] > frame["y"] + 24
    high = canvas.bounding_box()["height"]
    page.set_viewport_size({"width": 360, "height": 760})
    assert whole() and canvas.bounding_box()["height"] < high

    # Where a finger left it half out, it stays.
    now, at = canvas.bounding_box(), card.bounding_box()
    x, y = now["x"] + now["width"] - 20, now["y"] + 60
    _touch(page, (x, y), (x, y + now["y"] + now["height"] - 24 - at["y"] - at["height"] / 2))
    page.wait_for_timeout(300)
    assert not whole()
    left = page.locator(".react-flow__viewport").get_attribute("style")
    page.set_viewport_size({"width": 360, "height": 740})
    page.wait_for_timeout(500)
    assert page.locator(".react-flow__viewport").get_attribute("style") == left
    errors = [e for e in errors if "SideEffect(NullComponent)" not in e]
    assert not errors, errors


def test_the_map_with_the_keyboard(chats_page: Page) -> None:
    page = chats_page
    tenant = page._qualify_e2e_tenant_id
    _seed(tenant, two_buttons=False)
    base = re.match(r"https?://[^/]+", page.url)[0]
    page.emulate_media(reduced_motion="reduce")
    page.set_viewport_size({"width": 1440, "height": 900})
    _open_editor(page, base)
    canvas = _canvas(page)
    start = page.locator(_CARD.format("inicio"))

    # The way out comes before the map; the map is one stop, and no line is one.
    way_out = page.get_by_role("button", name="Volver al paso 1")
    assert way_out.evaluate(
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

    # On a phone with a keyboard, the same way out.
    page.set_viewport_size(PHONE)
    _canvas(page)
    expect(way_out).to_have_count(1)  # the one of the computer goes
    way_out.focus()
    _big_enough(way_out)
    page.keyboard.press("Enter")
    expect(page.locator(".qm-canvas")).to_have_count(0)


# Holds every frame of the app's socket for `window.__lag` ms, both ways, in order: a slow network.
_LAGGED = """(() => {
  const later = (fn) => {
    if (!window.__lag) return fn();
    window.__held = (window.__held || 0) + 1;
    setTimeout(fn, window.__lag);
  };
  const send = WebSocket.prototype.send;
  WebSocket.prototype.send = function (data) { later(() => send.call(this, data)); };
  const on = Object.getOwnPropertyDescriptor(WebSocket.prototype, 'onmessage');
  Object.defineProperty(WebSocket.prototype, 'onmessage', {
    configurable: true,
    get: on.get,
    set(fn) { on.set.call(this, fn && ((event) => later(() => fn.call(this, event)))); },
  });
})()"""


@pytest.mark.parametrize("lag", [0, 600], ids=["fast", "slow"])
@pytest.mark.parametrize("width", [390, 360])
def test_the_last_letters_stay_with_their_step(chats_page: Page, width: int, lag: int) -> None:
    """m-25434833: type at the end of a text, and at once «‹ Mapa» and another step."""
    from qualify_api.whatsapp.menus import PostgresMenuRepository

    page = chats_page
    tenant = page._qualify_e2e_tenant_id
    menu_id = _seed(tenant, two_buttons=False)
    base = re.match(r"https?://[^/]+", page.url)[0]
    errors = _errors(page)
    page.add_init_script(_LAGGED)
    page.set_viewport_size({"width": width, "height": 800})
    _fingers(page)
    cdp = page.context.new_cdp_session(page)

    def tap(box: dict[str, float]) -> None:
        """A finger, with no wait after it."""
        x, y = box["x"] + min(60, box["width"] / 2), box["y"] + min(30, box["height"] / 2)
        point = {"x": x, "y": y}
        cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [point]})
        cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})

    _open_editor(page, base)
    canvas = _canvas(page)
    title, edit = page.locator(TITLE), page.locator(".qm-edit")
    back = page.get_by_role("button", name="Volver al mapa")
    _go_to(page, "Horario")
    first = page.locator(_CARD.format("horario"))
    frame = canvas.bounding_box()
    other = next(
        card.get_attribute("data-id")
        for card in page.locator(".react-flow__node-step").all()
        if card.get_attribute("data-id") != "horario"
        and frame["y"] <= card.bounding_box()["y"]
        and card.bounding_box()["y"] + 40 <= frame["y"] + frame["height"]
    )
    second = page.locator(_CARD.format(other))
    page.evaluate(f"window.__lag = {lag}")

    def still(what: Locator) -> dict[str, float]:
        """Where it is once it stops moving: the map glides to what it shows."""
        box = what.bounding_box()
        for _ in range(40):
            page.wait_for_timeout(100)
            if (now := what.bounding_box()) == box:
                break
            box = now
        return box

    def shown(card: Locator) -> dict[str, float]:
        """The part of the card inside the map: a finger taps what it sees."""
        box, frame = still(card), canvas.bounding_box()
        top = max(box["y"], frame["y"])
        bottom = min(box["y"] + box["height"], frame["y"] + frame["height"])
        assert bottom - top >= 24, ("the card is out of sight", box, frame)
        return {"x": box["x"], "y": top, "width": box["width"], "height": bottom - top}

    def open_step(card: Locator) -> Locator:
        tap(shown(card))
        expect(card).to_have_attribute("aria-current", "true")
        tap(still(edit))
        expect(title).to_be_focused()
        return _panel(page).locator("textarea").first

    def leave() -> None:
        tap(back.bounding_box())

    original: dict[str, str] = {}
    for step, card in (("horario", first), (other, second)):
        original[step] = open_step(card).input_value()
        leave()
        expect(_panel(page)).to_have_count(0)

    typed = {"horario": "", other: ""}
    for round_ in range(4):
        for step, card, name, next_card in (
            ("horario", first, other, second),
            (other, second, "horario", first),
        ):
            field = open_step(card)
            expect(field).to_have_value(original[step] + typed[step])
            field.click()
            page.keyboard.press("Control+End")
            end = f" {step[:2]}{round_}xyz"
            at = back.bounding_box()
            page.keyboard.type(end[:3])
            page.wait_for_timeout(450)  # what was typed so far is on its way to the server
            page.keyboard.type(end[3:])
            tap(at)  # no wait: the last letters have just been typed
            typed[step] += end
            # The other step, as soon as the map is there to be tapped.
            expect(_panel(page)).to_have_count(0)
            expect(open_step(next_card)).to_have_value(original[name] + typed[name])
            leave()
            expect(_panel(page)).to_have_count(0)

    for step, card in (("horario", first), (other, second)):
        field = open_step(card)
        expect(field).to_have_value(original[step] + typed[step])
        leave()
        expect(_panel(page)).to_have_count(0)

    if lag:
        assert page.evaluate("window.__held") > 40, "the socket was not slowed"
    page.wait_for_timeout(3 * lag + 1_000)  # held frames go out first: none overtakes another
    page.evaluate("window.__lag = 0")
    page.get_by_role("button", name="Listo, ir a publicar").click()
    expect(page.locator(".qm-canvas")).to_have_count(0)
    page.get_by_role("button", name="Guardar sin publicar").filter(visible=True).first.click()
    repo = PostgresMenuRepository()
    for _ in range(50):
        versions = repo.list_versions(tenant_id=tenant, menu_id=menu_id)
        if len(versions) > 1:
            break
        page.wait_for_timeout(200)
    saved = max(versions, key=lambda v: v.version).definition.nodes
    for step in typed:
        assert saved[step].body == original[step] + typed[step]
    errors = [e for e in errors if "SideEffect(NullComponent)" not in e]
    assert not errors, errors


def test_with_no_switches_a_phone_has_the_map_to_view(chats_page: Page) -> None:
    """m-25434833: on by default, in `view`."""
    if os.environ.get("QUALIFY_E2E_BASE_URL") and not os.environ.get("QUALIFY_E2E_SWITCHES"):
        pytest.skip("the running app's QUALIFY_E2E_SWITCHES is needed here")
    page = chats_page
    _seed(page._qualify_e2e_tenant_id, two_buttons=False)
    base = re.match(r"https?://[^/]+", page.url)[0]
    page.set_viewport_size({"width": 390, "height": 844})
    _fingers(page)
    switches = [SWITCHES_DIR / name for name in ("menu-map", "menu-map-ai", "menu-map-tenants")]

    def only_to_view() -> None:
        expect(page.locator("#whatsapp-menu-ask-card")).to_have_count(0)
        expect(page.locator(".qm-exit")).to_have_count(0)  # nothing to connect on the drawing

    try:
        for switch in switches:
            switch.write_text("<unset>", encoding="utf-8")
        _open_editor(page, base)
        _canvas(page)
        expect(page).to_have_url(re.compile("flujo=mapa&paso=1"))
        expect(page.locator(".qm-edit")).to_have_count(1)  # opens the editor of the step
        _big_enough(page.get_by_role("button", name="Agregar paso"))
        only_to_view()

        # On a computer, where `edit` would show its controls.
        page.set_viewport_size({"width": 1440, "height": 900})
        _canvas(page)
        page.wait_for_timeout(1_500)
        only_to_view()
        expect(page.get_by_role("button", name="Agregar paso")).to_be_visible()
    finally:
        for switch in switches:
            switch.unlink(missing_ok=True)
