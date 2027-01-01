"""m-25434829: «El mapa de tu menú» on a computer, in a real browser.

`QUALIFY_MENU_MAP` is on for the app of this run only (`FAKE_ENV`), so another file run in the
same session sees the switch too."""

import json
import os
import re
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("playwright")

from playwright.sync_api import Locator, Page  # noqa: E402

from .conftest import FAKE_ENV, SWITCHES_DIR, expect  # noqa: E402
from .test_menu_order_form_upgrade import _seed  # noqa: E402

FAKE_ENV["QUALIFY_MENU_MAP"] = "view"
FAKE_ENV["QUALIFY_MENU_MAP_TENANTS"] = "all"

pytestmark = pytest.mark.e2e

_AT_ZOOM = "() => new DOMMatrix(document.querySelector('.react-flow__viewport').style.transform).a"
_SHOTS = os.environ.get("QUALIFY_E2E_SHOTS", "")  # a folder: saves the screens for a UX review
_CARD = ".qm .react-flow__node[data-id='{}']"
_AT = "() => document.querySelector('.react-flow__viewport').style.transform"

# What a person would see wrong: a line that ends in the air, two cards on top of each other,
# a card shorter than what it says.
_LOOKS = """() => {
  const mid = e => {
    const r = e.getBoundingClientRect();
    return [r.x + r.width / 2, r.y + r.height / 2];
  };
  const near = (p, all) => Math.min(...all.map(q => Math.hypot(p.x - q[0], p.y - q[1])));
  const zoom = Number(getComputedStyle(document.querySelector('.react-flow__viewport'))
    .transform.match(/matrix\\(([^,]+)/)[1]);
  const outs = [...document.querySelectorAll('.qm-step .qm-port.out:not(.is-off)')].map(mid);
  // An entry draws no port: its line leaves from the edge, at the height of the ports in.
  document.querySelectorAll('.qm-entry').forEach(e => {
    const r = e.getBoundingClientRect();
    outs.push([r.right, r.top + 26 * zoom]);
  });
  const ins = [...document.querySelectorAll('.qm-port.in')].map(mid);
  const lines = [...document.querySelectorAll('.qm-line')];
  const loose = lines.filter(l => {
    const m = l.getScreenCTM();
    return near(l.getPointAtLength(0).matrixTransform(m), outs) > 9 * zoom
        || near(l.getPointAtLength(l.getTotalLength()).matrixTransform(m), ins) > 12 * zoom;
  }).length;
  const cards = [...document.querySelectorAll('.react-flow__node')].map(e =>
    [e.dataset.id, (e.querySelector('.qm-step') ?? e).getBoundingClientRect()]);
  const over = [];
  cards.forEach(([a, r], i) => cards.slice(i + 1).forEach(([b, s]) => {
    const x = r.left < s.right && s.left < r.right;
    if (x && r.top < s.bottom && s.top < r.bottom) over.push([a, b]);
  }));
  const cut = [...document.querySelectorAll('.qm-step')].filter(e =>
    [...e.querySelectorAll('.qm-row, .qm-head')].some(r =>
      r.getBoundingClientRect().bottom > e.getBoundingClientRect().bottom + 1)).length;
  return {lines: lines.length, loose, over, cut};
}"""


# What «Ver todo el menú» leaves out of the frame, by name.
_OUTSIDE = """() => {
  const frame = document.querySelector('.qm .react-flow__renderer').getBoundingClientRect();
  const seen = document.querySelector('.qm').dataset.far === 'groups' ? '.qm-group' : '.qm-step';
  return [...document.querySelectorAll(seen)].filter(e => {
    const r = e.getBoundingClientRect();
    return r.left < frame.left - 1 || r.right > frame.right + 1
        || r.top < frame.top - 1 || r.bottom > frame.bottom + 1;
  }).map(e => e.innerText);
}"""


# The foot of the map, buttons and notes, above the foot of the window.
_FOOT = """() => window.innerHeight
  - document.querySelector('.qm').getBoundingClientRect().bottom"""


def _menu(steps: int) -> dict[str, Any]:
    """The starter menu (14 steps) with fewer or more answers under «Más preguntas»."""
    from qualify_api.whatsapp.menus.starter import StarterFacts, build_starter_menu

    data = build_starter_menu(StarterFacts(business_name="Arepera")).model_dump(mode="json")
    nodes = data["nodes"]
    rows = nodes["mas_preguntas"]["sections"][0]["rows"]
    if steps < len(nodes):
        for gone in ("domicilio", "ubicacion"):
            del nodes[gone]
        rows[:] = [r for r in rows if r["next"] in nodes]
    topic = 0
    while len(nodes) < steps:
        topic += 1
        leaves = min(9, steps - len(nodes) - 1)
        assert leaves > 0
        rows.append({"id": f"tema_{topic}", "title": f"Tema {topic}", "next": f"tema_{topic}"})
        inner = [
            {"id": f"r_{topic}_{i}", "title": f"Duda {topic}.{i}", "next": f"duda_{topic}_{i}"}
            for i in range(leaves)
        ]
        nodes[f"tema_{topic}"] = {
            "kind": "list",
            "title": f"Tema {topic}",
            "body": f"¿Qué quieres saber del tema {topic}?",
            "button_label": "Ver dudas",
            "sections": [{"title": "Dudas", "rows": inner}],
        }
        for i in range(leaves):
            nodes[f"duda_{topic}_{i}"] = {
                "kind": "text",
                "title": f"Duda {topic}.{i}",
                "body": f"Esta es la respuesta a la duda {i} del tema {topic}, con su detalle.",
            }
    assert len(nodes) == steps
    return data


def _leave(page: Page) -> None:
    """Out of the map, to where it was opened from: «‹ Los 4 pasos», «‹ Paso 4»."""
    page.get_by_role("button", name=re.compile(r"^Volver a(l paso \d| los 4 pasos)$")).click()
    expect(page.locator(".qm-canvas")).to_have_count(0)


def _save(tenant: uuid.UUID, menu: dict[str, Any]) -> None:
    from qualify_api.whatsapp.menus import PostgresMenuRepository
    from qualify_api.whatsapp.menus.schema import MenuDefinition
    from qualify_api.whatsapp.models import WhatsAppPhoneNumber
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import select

    with tenant_session(tenant) as session:
        phone = session.execute(select(WhatsAppPhoneNumber.id)).scalar_one()
    repo = PostgresMenuRepository()
    record = repo.list_menus(tenant_id=tenant, phone_number_row_id=phone)[0]
    repo.save_version(
        tenant_id=tenant,
        menu_id=record.id,
        definition=MenuDefinition.model_validate(menu),
        expected_latest=None,
    )


def _versions(tenant: uuid.UUID) -> int:
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import text

    with tenant_session(tenant) as session:
        return session.execute(text("SELECT count(*) FROM whatsapp_menu_versions")).scalar_one()


def _log_in(page: Page) -> None:
    # The page to go back to arrives after the form: before that, a login ends in «Inicio».
    expect(page.locator('input[name="next"]')).to_have_value(re.compile(r"^/chats"), timeout=60_000)
    page.locator("#login-email").fill(page._qualify_e2e_email)
    page.locator("#login-password").fill("e2e-clave-segura")
    page.get_by_role("button", name="Entrar", exact=True).click()


def _toggle_theme(page: Page) -> None:
    page.get_by_role("button", name="Cambiar entre tema claro y oscuro").first.click()


def _shot(page: Page, name: str) -> None:
    if not _SHOTS:
        return
    for scheme in ("dark", "light"):
        if scheme == "light":
            _toggle_theme(page)
        for width, height in ((1280, 800), (1440, 900)):
            page.set_viewport_size({"width": width, "height": height})
            page.locator("#whatsapp-menu-steps").evaluate("e => e.scrollIntoView()")
            page.wait_for_timeout(500)
            page.screenshot(path=Path(_SHOTS) / f"{name}-{width}-{scheme}.png")
    _toggle_theme(page)
    # Its button is in the page's header: back to the map.
    page.locator("#whatsapp-menu-steps").evaluate("e => e.scrollIntoView()")


def _canvas(page: Page) -> Locator:
    canvas = page.locator(".qm-canvas")
    expect(canvas.locator(".react-flow__node").first).to_be_visible(timeout=60_000)
    return canvas


def _looks_right(page: Page) -> None:
    looks = page.evaluate(_LOOKS)
    assert looks["lines"] and not looks["loose"], looks
    assert not looks["over"] and not looks["cut"], looks


def _foot_in_view(page: Page, what: str) -> None:
    """At 1280x800, where opening the map leaves the page: the zoom buttons without scrolling."""
    page.set_viewport_size({"width": 1280, "height": 800})
    page.locator("#whatsapp-menu-steps").evaluate("e => e.scrollIntoView()")
    page.wait_for_timeout(500)
    spare = page.evaluate(_FOOT)
    print(f"{what}: {spare:.0f} px under the map at 1280x800")
    assert spare >= 0, (what, spare)
    for name in ("Alejar", "Acercar", "Ver todo el menú"):
        expect(page.get_by_role("button", name=name)).to_be_in_viewport(ratio=1)


def _panel(page: Page) -> Locator:
    return page.locator("#whatsapp-menu-step-panel")


def _errors(page: Page) -> list[str]:
    """What the browser complains of, printed too: a map that does not draw only says so there."""
    errors: list[str] = []

    def add(text: str) -> None:
        errors.append(text)
        print("browser:", text[:600])

    page.on("console", lambda m: add(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: add(str(e)))
    return errors


# Pings, and the clock of `Qualify/ui/layout.py`: they travel whatever the person does.
_BY_ITSELF = re.compile(r'^\{"type":"p[io]ng"\}$|"name":"[^"]*\.(watch_membership|tick)"')


class _Socket:
    """What travels between the page and the server."""

    def __init__(self, page: Page) -> None:
        self.sent: list[str] = []
        self.received: list[str] = []
        page.on("websocket", self._listen)

    def _listen(self, socket: Any) -> None:
        socket.on("framesent", lambda data: self.sent.append(str(data)))
        socket.on("framereceived", lambda data: self.received.append(str(data)))

    def of(self, page: Page, act: Callable[[], None]) -> tuple[list[str], list[str]]:
        page.wait_for_timeout(1_200)
        self.sent.clear()
        self.received.clear()
        act()
        page.wait_for_timeout(1_200)
        keep = [
            [m for m in side if len(m) > 3 and not _BY_ITSELF.search(m)]
            for side in (self.sent, self.received)
        ]
        return keep[0], keep[1]


def test_the_map_on_a_computer(chats_page: Page) -> None:
    page = chats_page
    tenant = page._qualify_e2e_tenant_id
    _seed(tenant, two_buttons=False)
    base = re.match(r"https?://[^/]+", page.url)[0]
    errors = _errors(page)
    leaves: list[str] = []
    page.on("dialog", lambda d: (leaves.append(d.type), d.accept()))
    socket = _Socket(page)
    page.set_viewport_size({"width": 1440, "height": 900})
    page.goto(f"{base}/chats/ajustes/whatsapp")
    versions = _versions(tenant)

    # From step 4, and back to it.
    link = page.get_by_role("button", name="Ver mi menú como mapa")
    advanced = page.get_by_role("button", name="Más opciones (avanzado)")
    expect(advanced).to_be_visible(timeout=60_000)
    expect(link).to_have_count(0)
    for step in (2, 3, 4):
        page.get_by_role("button", name="Siguiente", exact=True).click()
        expect(page.get_by_text(f"Paso {step} de 4")).to_be_visible()
    expect(link).to_be_visible()
    if _SHOTS:
        link.scroll_into_view_if_needed()
        page.screenshot(path=Path(_SHOTS) / "paso4-1440-dark.png")
    link.click()
    _canvas(page)
    expect(page).to_have_url(re.compile("flujo=mapa&paso=1"))
    expect(page.get_by_role("heading", name="El mapa de tu menú")).to_be_visible()
    expect(page.get_by_text("Tus clientes todavía no ven este menú.")).to_be_visible()
    _looks_right(page)
    _foot_in_view(page, "opened")
    _shot(page, "mapa-14")
    page.set_viewport_size({"width": 1440, "height": 900})
    page.get_by_role("button", name="Volver al paso 4").click()
    expect(link).to_be_visible()
    expect(page).to_have_url(re.compile("flujo=menu&paso=4"))
    # The server hears of that address some 0.1 s later: no hand goes forward sooner, and a browser
    # that does stays on step 4.
    page.wait_for_timeout(500)
    page.go_forward()
    _canvas(page)
    page.get_by_role("button", name="Listo, ir a publicar").first.click()
    expect(link).to_be_visible()

    # «Más opciones» is the map.
    advanced.click()
    canvas = _canvas(page)
    horario = page.locator(_CARD.format("horario"))
    page.get_by_role("combobox", name="Ir a…").click()
    page.get_by_role("option", name="Horario").click()
    expect(horario).to_have_attribute("aria-current", "true")
    assert canvas.locator("[tabindex='0']").count() == 1

    page.wait_for_timeout(700)  # the view goes to the step

    # Over the drawing the wheel moves the map and not the page; over its bars, the page, up to its
    # header. With Ctrl, the zoom. The rest is in `test_menu_map_gestures.py`.
    page.locator("#whatsapp-menu-steps").evaluate("e => e.scrollIntoView()")
    box = canvas.bounding_box()
    at = page.evaluate(_AT)
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.wheel(0, -200)
    page.wait_for_timeout(500)
    assert page.evaluate(_AT) != at
    assert canvas.bounding_box() == box
    bar = page.get_by_role("button", name="Alejar").bounding_box()
    page.mouse.move(bar["x"] + 20, bar["y"] + bar["height"] / 2)
    page.mouse.wheel(0, -200)
    page.wait_for_timeout(500)
    now = canvas.bounding_box()
    assert now["y"] > box["y"] + 100
    at = page.evaluate(_AT)
    page.mouse.move(now["x"] + now["width"] / 2, now["y"] + 60)
    page.keyboard.down("Control")
    page.mouse.wheel(0, 200)
    page.keyboard.up("Control")
    page.wait_for_timeout(500)
    assert page.evaluate(_AT) != at

    # Enter opens the editor; choosing another step does not change what is being edited.
    page.get_by_role("combobox", name="Ir a…").click()
    page.get_by_role("option", name="Horario").click()
    expect(horario).to_be_focused()
    page.keyboard.press("Enter")
    expect(page).to_have_url(re.compile("flujo=mapa&paso=2"))
    expect(page.locator("#whatsapp-menu-step-title")).to_be_focused()
    expect(horario).to_contain_text("Editando ahora")
    body = _panel(page).locator("textarea").first
    was = body.input_value()
    _looks_right(page)
    _shot(page, "editor")
    page.set_viewport_size({"width": 1440, "height": 900})
    pagos = page.locator(_CARD.format("pagos"))
    page.get_by_role("combobox", name="Ir a…").click()
    page.get_by_role("option", name="Formas de pago").click()
    expect(pagos).to_have_attribute("aria-current", "true")
    expect(horario).to_contain_text("Editando ahora")
    expect(body).to_have_value(was)
    # Typing leaves the zoom, the places and the picture as they are.
    page.wait_for_timeout(500)  # the map is still gliding to the chosen step
    at = page.evaluate(_AT)
    _sent, got = socket.of(page, lambda: body.fill("Abrimos de martes a domingo."))
    expect(horario).to_contain_text("Abrimos de martes a domingo.")
    assert page.evaluate(_AT) == at
    assert not any("map_picture" in m or "map_texts" in m for m in got), got
    print("typing, received:", sum(map(len, got)))

    # Back: the editor, the map, the guided step it was opened from; the change and the chosen
    # step are still there.
    page.go_back()
    expect(page).to_have_url(re.compile("flujo=mapa&paso=1"))
    expect(_panel(page)).to_have_count(0)
    page.go_back()
    expect(link).to_be_visible()
    expect(page).to_have_url(re.compile("flujo=menu&paso=4"))
    advanced.click()
    _canvas(page)
    expect(horario).to_contain_text("Abrimos de martes a domingo.")
    expect(page.get_by_text("Cambios sin guardar").first).to_be_visible()
    assert not leaves

    # One «atrás» enters the page twice: its late pass leaves alone a map opened in between,
    # and the next «atrás» still closes it.
    for _ in range(4):
        expect(page).to_have_url(re.compile("flujo=mapa&paso=1"))
        page.go_back()
        expect(link).to_be_visible()
        expect(page.locator(".qm-canvas")).to_have_count(0)
        advanced.click()
        _canvas(page)
        page.wait_for_timeout(1500)
        expect(page.locator(".react-flow__viewport")).to_have_count(1)
    assert not leaves

    # A step with something to fix: marked in the card and said above.
    page.get_by_role("combobox", name="Ir a…").click()
    page.get_by_role("option", name="Horario").click()
    expect(horario).to_be_focused()
    page.locator(".qm-edit").click()
    # Opening moves the focus: a key before that is lost.
    expect(page.locator("#whatsapp-menu-step-title")).to_be_focused()
    body.fill("")
    expect(page.get_by_text("Para guardar, completa «Horario».").first).to_be_visible()
    expect(horario).to_contain_text("Revisar")
    _looks_right(page)
    _foot_in_view(page, "with the error line")
    page.get_by_role("combobox", name="Ir a…").click()
    expect(page.get_by_role("option", name="Horario · Revisar")).to_be_visible()
    page.keyboard.press("Escape")
    # «Ver todo el menú» counts it in its group.
    page.get_by_role("button", name="Ver todo el menú").click()
    expect(page.locator(".qm-group", has_text="1 por revisar")).to_be_visible()
    expect(page.get_by_text("Toca un grupo para acercarte y ver sus pasos.")).to_be_visible()
    page.get_by_role("combobox", name="Ir a…").click()
    page.get_by_role("option", name="Horario").click()
    expect(horario).to_be_focused()
    _shot(page, "error")
    page.set_viewport_size({"width": 1440, "height": 900})
    body.fill("Abrimos de martes a domingo.")
    expect(horario).not_to_contain_text("Revisar")

    # An entry is edited in the same panel (`test_menu_map_panel.py`).
    _shot(page, "seleccionado")
    page.set_viewport_size({"width": 1440, "height": 900})
    entry = page.locator(".react-flow__node[data-id^='entry:start:']").first
    entry.dispatch_event("click")
    expect(page.locator("#whatsapp-menu-step-title")).to_have_text("Cuando te escriben")
    expect(page.locator("#whatsapp-menu-step-title")).to_be_focused()

    # Leaving for real still asks; the address brings the map back.
    page.reload()
    assert leaves == ["beforeunload"]
    _canvas(page)
    expect(page).to_have_url(re.compile("flujo=mapa"))
    assert _versions(tenant) == versions, "looking at the map saved something"

    # Bigger menus: what opening a step weighs, and how they look from far.
    weights: dict[int, tuple[int, int]] = {}
    for steps in (12, 20, 60):
        _save(tenant, _menu(steps))
        page.evaluate("sessionStorage.clear()")  # a new session: this one keeps its draft
        page.goto(f"{base}/chats/ajustes/whatsapp")
        _log_in(page)
        expect(advanced).to_be_visible(timeout=60_000)
        page.set_viewport_size({"width": 1280, "height": 800})
        socket.received.clear()
        advanced.click()
        _canvas(page)
        page.wait_for_timeout(1_500)
        opened = sum(len(m) for m in socket.received)
        whole = max((m for m in socket.received if "map_picture" in m), key=len)
        print(f"{steps} steps, opening the map received {opened}, its message {len(whole)}")
        start = page.locator(_CARD.format("inicio"))
        expect(start.locator(".qm-kind")).to_contain_text("· Inicio")
        expect(page.locator(".qm-kind", has_text="· Inicio")).to_have_count(1)
        first = start.bounding_box()
        frame = canvas.bounding_box()
        right = frame["x"] + frame["width"]
        assert frame["x"] <= first["x"] and first["x"] + first["width"] <= right, (first, frame)
        cards = page.locator(".react-flow__node-step").all()
        nexts = [b for b in (c.bounding_box() for c in cards) if b["x"] > first["x"] + 1]
        peek = [
            b
            for b in nexts
            if b["x"] + 40 <= right
            and b["y"] < frame["y"] + frame["height"]
            and b["y"] + b["height"] > frame["y"]
        ]
        assert peek, (nexts, frame)
        # Near, one «Alejar» keeps the texts and «Editar»; from farther, a click brings them back.
        assert page.locator(".qm").get_attribute("data-far") == ""
        if page.evaluate(_AT_ZOOM) < 0.94:  # it opened a little farther, for the step to be seen
            page.get_by_role("button", name="Acercar").click()
            page.wait_for_timeout(500)
            # It grows from the middle, and the first step may leave the frame: the wheel brings it.
            # The browser cannot scroll the frame for the click (m-25434833).
            now = start.bounding_box()
            print(f"{steps} steps, opened {first}, after Acercar {now} in {frame}")
            page.mouse.move(right - 30, frame["y"] + frame["height"] / 2)
            page.mouse.wheel(0, now["y"] - frame["y"] - 60)
            page.wait_for_timeout(300)
        start.click()
        page.wait_for_timeout(300)  # with a step chosen, the strip takes its row
        height = canvas.bounding_box()["height"]
        page.get_by_role("button", name="Alejar").click()
        page.wait_for_timeout(500)
        assert page.locator(".qm").get_attribute("data-far") == ""
        expect(page.locator(".qm-edit")).to_be_visible()
        page.get_by_role("button", name="Alejar").click()
        page.wait_for_timeout(500)
        assert page.locator(".qm").get_attribute("data-far") == "simple"
        expect(page.locator(".qm-edit")).to_have_count(0)
        expect(start.locator(".qm-far-start")).to_have_text("Inicio")
        start.click()
        page.wait_for_timeout(500)
        assert page.locator(".qm").get_attribute("data-far") == ""
        expect(page.locator(".qm-edit")).to_be_visible()
        expect(_panel(page)).to_have_count(0)  # it did not open the editor
        assert canvas.bounding_box()["height"] == height
        _leave(page)
        advanced.click()  # opened again, as an owner finds it
        _canvas(page)
        page.wait_for_timeout(500)
        _looks_right(page)
        _shot(page, f"mapa-{steps}")
        page.set_viewport_size({"width": 1440, "height": 900})
        tab = page.locator(".qm-canvas [tabindex='0']")
        tab.focus()
        page.keyboard.press("ArrowRight")
        sent, got = socket.of(page, lambda: page.keyboard.press("Enter"))
        edits = [m for m in sent if "map_edit" in m]
        assert len(edits) == 1 and len(sent) == 1, sent
        weights[steps] = (len(edits[0]), sum(map(len, got)))
        assert not any("map_picture" in m or "map_texts" in m for m in got)
        page.keyboard.press("Escape")
        page.go_back()
        for width in (1280, 1440):
            page.set_viewport_size({"width": width, "height": 900})
            page.mouse.move(2, 2)  # left on the edge of a button, it goes up and down for ever
            page.get_by_role("button", name="Ver todo el menú").click()
            page.wait_for_timeout(600)
            assert page.evaluate(_OUTSIDE) == [], (steps, width)
        far = page.locator(".qm").get_attribute("data-far")
        print(f"{steps} steps, «Ver todo el menú» shows: {far or 'full'}")
        _shot(page, f"lejos-{steps}")
        page.set_viewport_size({"width": 1440, "height": 900})
        if steps == 60:
            for _ in range(3):
                page.get_by_role("button", name="Alejar").click()
                page.wait_for_timeout(300)
            _shot(page, "grupos-60")
            page.set_viewport_size({"width": 1440, "height": 900})
            for _ in range(20):
                if page.locator(".qm").get_attribute("data-far") == "simple":
                    break
                page.get_by_role("button", name="Acercar").click()
                page.wait_for_timeout(300)
            assert page.locator(".qm").get_attribute("data-far") == "simple"
            _shot(page, "simple-60")
            page.set_viewport_size({"width": 1440, "height": 900})
        page.wait_for_timeout(300)
    print("opening a step (sent, received):", json.dumps(weights))
    assert abs(weights[12][0] - weights[60][0]) < 40

    # Under `lg` it is the map of a phone (`test_menu_map_phone.py`).
    page.set_viewport_size({"width": 1100, "height": 800})
    expect(page.locator(".qm.is-down")).to_have_count(1)
    # `react-helmet`, which Reflex brings, says this of itself on every page.
    errors = [e for e in errors if "SideEffect(NullComponent)" not in e]
    assert not errors, errors


def test_a_failed_download_leaves_a_selector_and_recovers(chats_page: Page) -> None:
    page = chats_page
    _errors(page)
    _seed(page._qualify_e2e_tenant_id, two_buttons=False)
    base = re.match(r"https?://[^/]+", page.url)[0]
    page.set_viewport_size({"width": 1440, "height": 900})
    page.route(re.compile("menu_map_canvas"), lambda route: route.abort())
    page.goto(f"{base}/chats/ajustes/whatsapp")
    page.get_by_role("button", name="Más opciones (avanzado)").click(timeout=60_000)
    expect(page.get_by_text("No pudimos mostrar el mapa.")).to_be_visible(timeout=30_000)
    choose = page.get_by_role("combobox", name="Qué quieres cambiar")
    expect(choose).to_be_visible()
    expect(page.get_by_text("Elige un paso y toca «Editar»")).to_have_count(0)
    _shot(page, "falla")
    page.unroute(re.compile("menu_map_canvas"))
    again = page.get_by_role("button", name="Intentar de nuevo")
    again.focus()
    again.click()
    _canvas(page)
    expect(choose).to_have_count(0)
    assert page.evaluate("document.activeElement !== document.body"), "the focus was lost"


def test_only_a_listed_business_has_the_map(chats_page: Page) -> None:
    """m-25434833: `QUALIFY_MENU_MAP_TENANTS`."""
    page = chats_page
    tenant = page._qualify_e2e_tenant_id
    menu_id = _seed(tenant, two_buttons=False)
    base = re.match(r"https?://[^/]+", page.url)[0]
    listed = SWITCHES_DIR / "menu-map-tenants"
    page.set_viewport_size({"width": 1440, "height": 900})

    button = page.get_by_role("button", name="Más opciones (avanzado)")
    steps = page.locator("#whatsapp-menu-steps")

    def open_menu() -> None:
        page.goto(f"{base}/chats/ajustes/whatsapp")
        expect(button.or_(steps).first).to_be_visible(timeout=60_000)
        if button.is_visible():  # else the page is still on «Más opciones»
            button.click()
        expect(steps).to_be_visible()

    try:
        listed.write_text(str(uuid.uuid4()), encoding="utf-8")  # another business
        open_menu()
        expect(page.get_by_role("combobox", name="Qué quieres cambiar")).to_be_visible()
        expect(page.locator(".qm-canvas")).to_have_count(0)
        page.goto(f"{base}/chats/ajustes/whatsapp?flujo=mapa&paso=1&objeto={menu_id}")
        expect(button.or_(steps).first).to_be_visible(timeout=60_000)
        page.wait_for_timeout(2_000)
        expect(page.locator(".qm-canvas")).to_have_count(0)

        listed.write_text(str(tenant), encoding="utf-8")
        open_menu()
        _canvas(page)
    finally:
        listed.unlink(missing_ok=True)
