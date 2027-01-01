"""m-25434835: connecting the steps of the map, in a real browser: dragging, with two clicks and
with the keyboard. That `view` rejects an event sent by hand is in
`Qualify/test_menu_map_connect.py`.

The other files of the map ask for `QUALIFY_MENU_MAP=view`; here each test turns it to `edit` in
the running app (`stubs/switches_fake.py`)."""

import re
from collections.abc import Iterator

import pytest

pytest.importorskip("playwright")

from playwright.sync_api import Locator, Page  # noqa: E402

from .conftest import SWITCHES_DIR, expect  # noqa: E402
from .test_menu_map import (  # noqa: E402
    _AT,
    _CARD,
    _SHOTS,
    _canvas,
    _errors,
    _foot_in_view,
    _looks_right,
    _menu,
    _save,
    _shot,
    _Socket,
)
from .test_menu_map_move import _drag, _menu_as_stored, _publish, _top_left  # noqa: E402
from .test_menu_order_form_upgrade import _seed  # noqa: E402

pytestmark = pytest.mark.e2e


@pytest.fixture(autouse=True)
def _edit_mode() -> Iterator[None]:
    mode = SWITCHES_DIR / "menu-map"
    mode.write_text("edit", encoding="utf-8")
    yield
    mode.unlink()


_LINES = """() => [...document.querySelectorAll('.qm .react-flow__edge')]
  .map(e => e.dataset.id).filter(id => !id.startsWith('entry:')).sort()"""


def _step(page: Page, step: str) -> Locator:
    return page.locator(_CARD.format(step))


def _point(page: Page, step: str, name: str) -> Locator:
    return _step(page, step).get_by_role("button", name=f"Cambiar a dónde lleva «{name}»")


def _middle(at: Locator) -> tuple[float, float]:
    box = at.bounding_box()
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


def _pull(page: Page, point: Locator, to: tuple[float, float], *, release: bool = True) -> None:
    x, y = _middle(point)
    page.mouse.move(x, y)
    page.mouse.down()
    for n in range(1, 11):
        page.mouse.move(x + (to[0] - x) * n / 10, y + (to[1] - y) * n / 10)
    if release:
        page.mouse.up()


def _places(page: Page) -> dict[str, tuple[float, float]]:
    cards = page.locator(".qm .react-flow__node:has(.qm-step)").all()
    return {c.get_attribute("data-id"): _top_left(c) for c in cards}


def _empty(page: Page) -> tuple[float, float]:
    """A point of the frame with no card under it, away from its edges."""
    x, y = page.evaluate(
        """() => {
          const r = document.querySelector('.qm .react-flow__renderer').getBoundingClientRect();
          for (let y = r.top + 60; y < r.bottom - 60; y += 12)
            for (let x = r.left + 60; x < r.right - 60; x += 12)
              if ([[0, 0], [25, 0], [-25, 0]].every(([dx, dy]) =>
                document.elementFromPoint(x + dx, y + dy)?.matches('.react-flow__pane')))
                return [x, y];
        }"""
    )
    return x, y


def _in_sight(page: Page, kind: str, but: str = "") -> Locator:
    """A node whose middle is in the frame, with nothing over it."""
    found = page.evaluate(
        """([kind, but]) => [...document.querySelectorAll(`.qm .react-flow__node:has(${kind})`)]
          .find(e => {
            const r = e.getBoundingClientRect();
            const at = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
            return e.dataset.id !== but && e.contains(at);
          }).dataset.id""",
        [kind, but],
    )
    return _step(page, found)


def _open(page: Page, *, width: int = 1760, height: int = 1000) -> Locator:
    base = re.match(r"https?://[^/]+", page.url)[0]
    page.set_viewport_size({"width": width, "height": height})
    page.goto(f"{base}/chats/ajustes/whatsapp")
    page.get_by_role("button", name="Más opciones (avanzado)").click(timeout=60_000)
    canvas = _canvas(page)
    canvas.evaluate("e => e.scrollIntoView({block: 'center'})")
    page.wait_for_timeout(500)
    return canvas


def _down(page: Page) -> None:
    """The map opens on its ways in: the background brings the steps under them up."""
    x, y = _empty(page)
    page.mouse.move(x, y + 260)
    page.mouse.down()
    page.mouse.move(x, y, steps=5)
    page.mouse.up()
    page.wait_for_timeout(300)


def _go(page: Page, name: str) -> None:
    # The whole map in sight: under the page's fixed header the click would scroll the page away.
    page.locator(".qm").first.evaluate("e => e.scrollIntoView({block: 'center'})")
    page.get_by_role("combobox", name="Ir a…").click()
    page.get_by_role("option", name=re.compile(f"^{name}")).first.click()
    page.wait_for_timeout(700)


def test_connecting_with_the_mouse(chats_page: Page) -> None:
    page = chats_page
    tenant = page._qualify_e2e_tenant_id
    _seed(tenant, two_buttons=False)
    _publish(tenant)
    stored = _menu_as_stored(tenant)
    errors, socket = _errors(page), _Socket(page)
    _open(page)
    strip = page.locator(".qm-strip")
    said = strip.get_by_role("status")
    places, lines = _places(page), page.evaluate(_LINES)
    first = _step(page, "inicio").locator(".qm-exit").first
    label = first.get_attribute("aria-label").split("«")[1].rstrip("»")
    was = next(line for line in lines if line.startswith("inicio:0:")).split(":")[2]
    assert was == "productos"
    expect(said).to_have_text("")
    expect(page.locator(".qm-notes")).to_have_text("Mueve el mapa con la rueda o con dos dedos.")
    page.mouse.move(*_empty(page))
    page.mouse.wheel(0, 1)  # after it, the usual help
    expect(page.locator(".qm-notes")).to_contain_text("Toca el punto de una opción")
    _shot(page, "conectar-quieto")
    page.set_viewport_size({"width": 1760, "height": 1000})
    page.wait_for_timeout(500)
    _down(page)

    # Dropping on nothing, and Escape: nothing travels and nothing changes.
    sent, _got = socket.of(page, lambda: _pull(page, first, _empty(page)))
    assert sent == []
    expect(page.locator(".qm-link")).to_have_count(0)

    def carry_and_escape() -> None:
        _pull(page, first, _middle(_step(page, "horario")), release=False)
        expect(_step(page, "horario")).to_contain_text("Suelta aquí")
        expect(page.locator(".qm-step.is-target")).to_have_count(1)
        expect(page.locator(".qm-row.is-from")).to_have_count(1)
        expect(page.locator(".qm-step.is-selected, .qm-line.on")).to_have_count(0)
        expect(said).to_contain_text(f"Suelta «{label}»")
        if _SHOTS:
            page.screenshot(path=f"{_SHOTS}/arrastrando-1760.png")
        page.keyboard.press("Escape")
        expect(page.locator(".qm-link")).to_have_count(0)
        page.mouse.up()

    sent, _got = socket.of(page, carry_and_escape)
    assert sent == [], sent
    # A hand that trembles over its own point does not make a loop, nor does the entry connect.
    x, y = _middle(first)
    sent, _got = socket.of(page, lambda: _pull(page, first, (x - 9, y + 3)))
    assert sent == []

    # The entries are above: the background brings them down.
    x, y = _empty(page)
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x, y + 130, steps=5)
    page.mouse.up()

    def onto_an_entry() -> None:
        entry = _in_sight(page, ".qm-entry")
        _pull(page, first, _middle(entry), release=False)
        expect(entry).to_contain_text("No se puede")
        expect(said).to_contain_text("por aquí entran tus clientes")
        expect(page.locator(".qm-link path.refused")).to_have_count(1)
        page.mouse.up()

    sent, _got = socket.of(page, onto_an_entry)
    assert sent == []
    assert (page.evaluate(_LINES), _places(page)) == (lines, places)

    # On a step: only the connection travels, and only that destination changes.
    _go(page, "Saludo")
    sent, _got = socket.of(page, lambda: _pull(page, first, _middle(_step(page, "horario"))))
    assert len(sent) == 1 and "map_connect" in sent[0], sent
    expect(said).to_have_text(
        f"Ahora «{label}» lleva a «Horario». Antes llevaba a «Ver menú y pedir»."
    )
    changed = sorted([*(li for li in lines if li != f"inicio:0:{was}"), "inicio:0:horario"])
    now = page.evaluate(_LINES)
    assert set(now) - set(lines) == {"inicio:0:horario"}
    assert set(lines) - set(now) == {f"inicio:0:{was}"}, (now, changed)
    assert _places(page) == places
    _looks_right(page)
    _shot(page, "conectado")
    page.set_viewport_size({"width": 1760, "height": 1000})
    page.wait_for_timeout(500)

    # The message stays while the map is used, and «Deshacer» gives the focus to the exit.
    _go(page, "Horario")
    expect(said).to_contain_text("Ahora «")
    strip.get_by_role("button", name="Deshacer").click()
    expect(said).to_contain_text("Deshicimos")
    expect(strip.get_by_role("button", name="Deshacer")).to_have_count(0)
    expect(first).to_be_focused()
    assert page.evaluate(_LINES) == lines and _places(page) == places

    # Two clicks. Before the second, the background gives it up.
    _go(page, "Saludo")
    first.click()
    expect(said).to_have_text(f"¿A dónde lleva «{label}»? Toca el paso o búscalo en «Ir a…».")
    page.mouse.click(*_empty(page))
    expect(page.locator(".qm-row.is-from")).to_have_count(0)
    first.click()
    _step(page, "horario").hover()
    expect(_step(page, "horario")).to_contain_text("Llevar aquí")
    sent, _got = socket.of(page, _step(page, "horario").click)
    assert len(sent) == 1 and "map_connect" in sent[0], sent
    expect(said).to_contain_text(f"Ahora «{label}» lleva a «Horario».")
    assert _places(page) == places

    # Moving a step does not begin at a point, and leaves the message.
    _drag(page, _step(page, "inicio"), 0, 60)
    page.wait_for_timeout(700)
    assert _top_left(_step(page, "inicio")) != places["inicio"]
    assert "inicio:0:horario" in page.evaluate(_LINES)
    expect(said).to_contain_text("Ahora «")

    # The start step.
    _go(page, "Horario")
    start = strip.get_by_role("button", name="Empezar por este paso")
    placed = _places(page)
    start.click()
    expect(said).to_have_text("Ahora tu menú empieza en «Horario». Antes empezaba en «Saludo».")
    expect(start).to_have_count(0)
    expect(_step(page, "horario")).to_be_focused()  # its button is gone
    assert _places(page) == placed
    strip.get_by_role("button", name="Deshacer").click()
    expect(start).to_be_visible()
    expect(_step(page, "horario")).to_be_focused()

    # What is stored and what the customers get: untouched until somebody saves.
    assert _menu_as_stored(tenant) == stored
    errors = [e for e in errors if "SideEffect(NullComponent)" not in e]
    assert not errors, errors


def test_connecting_with_the_keyboard_and_a_long_list(chats_page: Page) -> None:
    page = chats_page
    tenant = page._qualify_e2e_tenant_id
    _seed(tenant, two_buttons=False)
    errors, socket = _errors(page), _Socket(page)
    canvas = _open(page, width=1440, height=900)
    strip = page.locator(".qm-strip")
    said = strip.get_by_role("status")
    places = _places(page)
    more = _step(page, "mas_preguntas")
    expect(more).to_contain_text("y 2 más")
    expect(more.locator(".qm-exit")).to_have_count(3)

    # Chosen, it shows them all, over what is under it: no step and no height changes.
    height = more.evaluate("e => e.offsetHeight")  # without the zoom, which `_go` changes
    _go(page, "Más preguntas")
    expect(more.locator(".qm-exit")).to_have_count(5)
    expect(more.locator(".qm-all")).to_contain_text("Hablar con alguien")
    at = page.evaluate(_AT)
    _step(page, "ubicacion").locator(".qm-tile").click()
    expect(_step(page, "ubicacion")).to_have_attribute("aria-current", "true")
    more.locator(".qm-name").click()
    expect(more.locator(".qm-exit")).to_have_count(5)
    assert page.evaluate(_AT) == at, "choosing a step moved the map"
    more.focus()
    assert more.evaluate("e => e.offsetHeight") == height
    assert _places(page) == places
    if _SHOTS:
        page.screenshot(path=f"{_SHOTS}/lista-completa-1440.png")
    assert canvas.locator("[tabindex='0']").count() == 1

    # The keyboard: Space goes into the options, the arrows between them, Enter picks one, the
    # arrows go to the step, Enter connects. The focus comes back to the option.
    expect(more).to_be_focused()
    page.keyboard.press("Space")
    expect(_point(page, "mas_preguntas", "Domicilio")).to_be_focused()
    for _ in range(4):
        page.keyboard.press("ArrowDown")
    last = _point(page, "mas_preguntas", "Hablar con alguien")
    expect(last).to_be_focused()
    page.keyboard.press("ArrowDown")  # there is no other
    expect(last).to_be_focused()
    page.keyboard.press("Escape")
    expect(more).to_be_focused()
    page.keyboard.press("Space")
    expect(_point(page, "mas_preguntas", "Domicilio")).to_be_focused()
    page.keyboard.press("End")
    expect(last).to_be_focused()

    def connect() -> None:
        page.keyboard.press("Enter")
        expect(said).to_contain_text("¿A dónde lleva «Hablar con alguien»?")
        expect(more).to_be_focused()
        expect(more).to_contain_text("Hablar con alguien")  # in the place of «y 2 más»
        page.keyboard.press("Enter")  # its own step, by mistake
        expect(said).to_contain_text("¿A dónde lleva")
        page.keyboard.press("ArrowRight")
        page.wait_for_timeout(400)

    sent, _got = socket.of(page, connect)
    assert sent == [], sent
    to = page.evaluate("document.activeElement.dataset.id")
    assert to != "mas_preguntas"
    expect(_step(page, to)).to_contain_text("aquí")
    # Who hears the map knows of each step before choosing it.
    name = re.compile(r"\. Llevar aquí\.")
    expect(_step(page, to)).to_have_attribute("aria-label", name)
    expect(_step(page, "horario")).to_have_attribute("aria-label", name)
    now_leads = re.compile(r"\. Ya lleva aquí\.")
    expect(_step(page, "persona")).to_have_attribute("aria-label", now_leads)
    entry = page.locator(".qm .react-flow__node:has(.qm-entry)").first
    expect(entry).to_have_attribute("aria-label", re.compile(r"\. No se puede\."))
    page.keyboard.press("Enter")
    expect(_step(page, "horario")).not_to_have_attribute("aria-label", name)
    expect(said).to_contain_text("Ahora «Hablar con alguien» lleva a «")
    expect(last).to_be_focused()
    assert f"mas_preguntas:4:{to}" in page.evaluate(_LINES)
    assert _places(page) == places
    strip.get_by_role("button", name="Deshacer").focus()
    page.keyboard.press("Enter")
    expect(said).to_contain_text("Deshicimos")
    expect(last).to_be_focused()
    assert "mas_preguntas:4:persona" in page.evaluate(_LINES)

    # Escape in the middle comes back to the option, and Shift still moves the step.
    page.keyboard.press("Enter")
    page.keyboard.press("ArrowRight")
    page.keyboard.press("Escape")
    expect(last).to_be_focused()
    page.keyboard.press("Escape")
    expect(more).to_be_focused()

    # «Después» of a text: it is the only one whose connection is taken away.
    _go(page, "Horario")
    page.keyboard.press("Space")
    after = _step(page, "horario").locator(".qm-exit")
    expect(after).to_be_focused()
    page.keyboard.press("Enter")
    gone = strip.get_by_role("button", name="Quitar conexión")
    expect(strip.get_by_role("button", name="Cancelar")).to_be_visible()
    expect(gone).to_have_count(0)  # it ends there already
    page.keyboard.press("ArrowLeft")
    page.keyboard.press("Enter")
    expect(said).to_contain_text("Ahora «")
    expect(after).to_be_focused()
    page.keyboard.press("Enter")
    gone.click()
    expect(said).to_contain_text("Ahora la conversación termina en «Horario».")
    expect(after).to_be_focused()
    page.keyboard.press("Escape")

    # What was being typed is not lost by a connection made at once.
    page.keyboard.press("Enter")
    expect(page.locator("#whatsapp-menu-step-title")).to_be_focused()
    body = page.locator("#whatsapp-menu-step-panel textarea:not(#whatsapp-menu-ask)").first
    page.set_viewport_size({"width": 1760, "height": 1000})
    page.get_by_role("button", name="Alejar").click()  # room for another step
    page.wait_for_timeout(700)
    body.fill("Abrimos a las 8 en punto")
    canvas.evaluate("e => e.scrollIntoView({block: 'center', behavior: 'instant'})")
    _pull(page, after, _middle(_in_sight(page, ".qm-step", but="horario")))
    expect(said).to_contain_text("Ahora «")
    expect(_step(page, "horario")).to_contain_text("Abrimos a las 8 en punto")
    expect(body).to_have_value("Abrimos a las 8 en punto")
    assert _places(page) == places
    errors = [e for e in errors if "SideEffect(NullComponent)" not in e]
    assert not errors, errors


_ROOM = "() => document.querySelector('.qm .react-flow__renderer').clientHeight"
#: Whether the focus is inside the frame, with some air.
_FOCUS_SEEN = """() => {
  const e = document.activeElement.closest('.qm-row') ?? document.activeElement;
  const [r, f] = [e, document.querySelector('.qm .react-flow__renderer')]
    .map(x => x.getBoundingClientRect());
  return r.top >= f.top && r.bottom <= f.bottom && r.left >= f.left && r.right <= f.right;
}"""
_MESSAGE_CUT = """() => {
  const e = document.querySelector('.qm-strip-text');
  return e.scrollHeight - e.clientHeight;
}"""


def _tops(page: Page) -> set[int]:
    """Where the buttons over the map are: one height is one row."""
    bar = page.locator(".qm-bar").first.locator("button").all()
    return {round(_middle(button)[1]) for button in bar}


@pytest.mark.parametrize("steps", [12, 26])
def test_the_map_has_room_and_its_message_is_whole_at_1280(chats_page: Page, steps: int) -> None:
    page = chats_page
    tenant = page._qualify_e2e_tenant_id
    _seed(tenant, two_buttons=False)
    menu = _menu(steps)
    # Names close to the 60 characters allowed.
    menu["nodes"]["inicio"]["title"] = "Bienvenida a la tienda de arepas de doña Carmen y sus hijas"
    menu["nodes"]["horario"]["title"] = "Horario de atención de lunes a domingo y días feriados"
    menu["nodes"]["mas_preguntas"]["title"] = "Más preguntas frecuentes de los clientes del barrio"
    _save(tenant, menu)
    errors = _errors(page)
    _open(page, width=1280, height=800)
    strip = page.locator(".qm-strip")
    said = strip.get_by_role("status")
    _foot_in_view(page, f"{steps} steps, connecting")
    quiet = page.evaluate(_ROOM)
    print(f"{steps} steps: {quiet} px of drawing at 1280x800")
    assert quiet >= 300
    assert page.evaluate(_MESSAGE_CUT) <= 0  # how to use it
    expect(page.get_by_text("usa Mayús")).to_have_count(0)

    # A connection by «Ir a…», also with more than 15 steps.
    places = _places(page)
    _go(page, "Más preguntas")
    more = _step(page, "mas_preguntas")
    more.locator(".qm-exit").first.click()
    expect(said).to_contain_text("Toca el paso")
    _go(page, "Horario")
    expect(_step(page, "horario")).to_contain_text("Llevar aquí")
    _step(page, "horario").click()
    expect(said).to_contain_text("lleva a «Horario de atención")
    assert any(line.endswith(":horario") for line in page.evaluate(_LINES))
    assert _places(page) == places
    _go(page, "Más preguntas")
    start = strip.get_by_role("button", name="Empezar por este paso")
    expect(strip.get_by_role("button", name="Deshacer")).to_be_visible()
    expect(start).to_be_visible()  # with a message too
    expect(page.get_by_role("button", name="Ordenar automáticamente")).to_be_visible()
    assert page.evaluate(_MESSAGE_CUT) <= 0, said.inner_text()
    start.click()
    expect(said).to_contain_text("Antes empezaba en «Bienvenida")
    expect(more).to_be_focused()
    assert page.evaluate(_MESSAGE_CUT) <= 0, said.inner_text()
    assert len(_tops(page)) == 1, "the buttons over the map take two rows"
    changed = page.evaluate(_ROOM)
    print(f"{steps} steps, with «Ordenar automáticamente»: {changed} px")
    assert changed >= 300
    _foot_in_view(page, f"{steps} steps, connected")
    _shot(page, f"sitio-{steps}")
    errors = [e for e in errors if "SideEffect(NullComponent)" not in e]
    assert not errors, errors


@pytest.mark.parametrize(("width", "height"), [(1280, 800), (1440, 900)])
def test_the_map_follows_the_keyboard_along_ten_options(
    chats_page: Page, width: int, height: int
) -> None:
    page = chats_page
    tenant = page._qualify_e2e_tenant_id
    _seed(tenant, two_buttons=False)
    menu = _menu(26)
    rows = menu["nodes"]["tema_1"]["sections"][0]["rows"]
    rows.append({"id": "otra", "title": "Otra duda", "next": "horario"})
    assert len(rows) == 10
    _save(tenant, menu)
    _open(page, width=width, height=height)
    _go(page, "Tema 1")
    page.keyboard.press("Space")
    exits = _step(page, "tema_1").locator(".qm-exit")
    expect(exits).to_have_count(10)
    for n in range(10):
        expect(exits.nth(n)).to_be_focused()
        page.wait_for_timeout(350)
        assert page.evaluate(_FOCUS_SEEN), f"option {n + 1} is out of sight"
        page.keyboard.press("ArrowDown")
    page.keyboard.press("Home")
    page.wait_for_timeout(350)
    assert page.evaluate(_FOCUS_SEEN)


def test_a_quick_hand_and_the_edge_of_the_map(chats_page: Page) -> None:
    page = chats_page
    _seed(page._qualify_e2e_tenant_id, two_buttons=False)
    canvas = _open(page)
    said = page.locator(".qm-strip").get_by_role("status")
    point = _step(page, "inicio").locator(".qm-exit").first
    _down(page)

    # Pressed, moved and released before the page draws anything.
    point.evaluate(
        """(e, [x, y]) => {
          const r = e.getBoundingClientRect();
          const send = (to, kind, x, y) => to.dispatchEvent(new PointerEvent(kind,
            {bubbles: true, clientX: x, clientY: y, button: 0, pointerType: 'mouse'}));
          send(e, 'pointerdown', r.x + r.width / 2, r.y + r.height / 2);
          send(window, 'pointermove', x, y);
          send(window, 'pointerup', x, y);
        }""",
        list(_middle(_step(page, "horario"))),
    )
    expect(said).to_contain_text("lleva a «Horario».")
    expect(page.locator(".qm-link")).to_have_count(0)

    # The map waits until the hand is at the very edge, and then goes slowly.
    frame = canvas.locator(".react-flow__renderer").bounding_box()
    _, y = _middle(point)
    right = frame["x"] + frame["width"]
    _pull(page, point, (right - 30, y), release=False)
    at = page.evaluate(_AT)
    page.wait_for_timeout(400)
    assert page.evaluate(_AT) == at, "the map runs away"
    page.mouse.move(right - 4, y)
    moved = page.evaluate(
        """async () => {
          const x = () => new DOMMatrix(
            getComputedStyle(document.querySelector('.react-flow__viewport')).transform).e;
          let [last, most, all] = [x(), 0, 0];
          for (let n = 0; n < 20; n++) {
            await new Promise(requestAnimationFrame);
            const now = x();
            [most, all, last] = [Math.max(most, last - now), all + last - now, now];
          }
          return [most, all];
        }"""
    )
    assert 0 < moved[0] <= 6.5 and moved[1] > 20, moved  # pixels in one frame, and in twenty
    page.keyboard.press("Escape")
    page.mouse.up()
