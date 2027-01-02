"""m-25434833: how the map moves on a computer, in a real browser: the wheel, two fingers, the pinch
and Space with the mouse. The table and the numbers of the criteria (CA) are in
`docs/design-system-mapa-menu.md`, «Cómo se mueve el mapa»."""

import re
from collections.abc import Iterator
from typing import Any

import pytest

pytest.importorskip("playwright")

from playwright.sync_api import Locator, Page  # noqa: E402

from .conftest import expect  # noqa: E402
from .test_menu_map import _CARD, _canvas, _errors, _menu, _save  # noqa: E402
from .test_menu_map_connect import (  # noqa: E402
    _LINES,
    _down,
    _edit_mode,  # noqa: F401
    _empty,
    _go,
    _middle,
    _open,
    _places,
    _pull,
    _step,
)
from .test_menu_map_move import _drag, _top_left  # noqa: E402
from .test_menu_map_phone import _go_to, _open_editor  # noqa: E402
from .test_menu_order_form_upgrade import _seed  # noqa: E402

pytestmark = pytest.mark.e2e

_VIEW = """() => {
  const m = new DOMMatrix(document.querySelector('.react-flow__viewport').style.transform);
  return [m.e, m.f, m.a];
}"""
_FOCUS = "document.activeElement.dataset.id ?? document.activeElement.dataset.exit"
#: How far every box around the map has scrolled, and the zoom of the browser.
_PAGE = """() => {
  const all = [visualViewport.scale, scrollX, scrollY];
  for (let e = document.querySelector('.qm-canvas'); e; e = e.parentElement)
    all.push(e.scrollLeft, e.scrollTop);
  return all;
}"""
#: A pinch reaches the page as a wheel with `ctrlKey` and no key down. True: the browser was told
#: not to zoom the page.
_PINCH = """([x, y, dy]) => !document.elementFromPoint(x, y).dispatchEvent(new WheelEvent('wheel',
  {deltaY: dy, ctrlKey: true, clientX: x, clientY: y, bubbles: true, cancelable: true}))"""
#: How far the middle of the frame is inside the picture (its lanes), to the left, right, top and
#: bottom: negative, outside.
_INSIDE = """() => {
  const f = document.querySelector('.qm .react-flow__renderer').getBoundingClientRect();
  const all = [...document.querySelectorAll('.qm-lane')].map(e => e.getBoundingClientRect());
  const x = f.x + f.width / 2, y = f.y + f.height / 2;
  return [x - Math.min(...all.map(r => r.left)), Math.max(...all.map(r => r.right)) - x,
    y - Math.min(...all.map(r => r.top)), Math.max(...all.map(r => r.bottom)) - y].map(Math.round);
}"""
#: Safari's own events of a pinch. True for each one the browser was told not to zoom with.
_GESTURE = """([x, y, scales]) => {
  const on = document.elementFromPoint(x, y);
  const tell = (name, scale) => !on.dispatchEvent(Object.assign(
    new Event(name, {bubbles: true, cancelable: true}), {scale, clientX: x, clientY: y}));
  return [tell('gesturestart', 1), ...scales.map(s => tell('gesturechange', s)),
    tell('gestureend', scales.at(-1))];
}"""
#: The map, with the buttons under it, cut by what scrolls or by the window: above and below, in
#: pixels.
_CUT = """() => {
  const map = document.querySelector('.qm'), r = map.getBoundingClientRect();
  let [from, to] = [0, innerHeight];
  for (let e = map.parentElement; e !== document.documentElement; e = e.parentElement) {
    if (!/auto|scroll/.test(getComputedStyle(e).overflowY)) continue;
    const box = e.getBoundingClientRect();
    [from, to] = [Math.max(from, box.top), Math.min(to, box.bottom)];
  }
  return [Math.max(0, from - r.top), Math.max(0, r.bottom - to)].map(Math.round);
}"""
#: How many steps and ways in touch the frame.
_SEEN = """() => {
  const f = document.querySelector('.qm .react-flow__renderer').getBoundingClientRect();
  return [...document.querySelectorAll('.qm-step, .qm-entry')].map(e => e.getBoundingClientRect())
    .filter(r => r.right > f.left && r.left < f.right && r.bottom > f.top && r.top < f.bottom)
    .length;
}"""
#: The focus, on the last thing that takes it before the map.
_BEFORE_MAP = """() => {
  const map = document.querySelector('.qm-canvas');
  const all = [...document.querySelectorAll('button, a[href], input, [tabindex="0"]')].filter(e =>
    e.checkVisibility() && !e.disabled && !map.contains(e)
    && map.compareDocumentPosition(e) & Node.DOCUMENT_POSITION_PRECEDING);
  all.at(-1).focus({preventScroll: true});
}"""
_AWAY = "Tu menú quedó fuera de la vista. Toca «Ver todo el menú»."
_MAC = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko)"
    " Chrome/131.0.0.0 Safari/537.36"
)


@pytest.fixture(autouse=True)
def _keys_up(chats_page: Page) -> Iterator[None]:
    yield
    for key in ("Space", "Shift", "Control", "Meta"):
        chats_page.keyboard.up(key)


def _wheel(page: Page, dx: float, dy: float) -> tuple[float, float]:
    """What the map moved on the screen."""
    x, y, _zoom = page.evaluate(_VIEW)
    page.mouse.wheel(dx, dy)
    page.wait_for_timeout(250)
    now = page.evaluate(_VIEW)
    return round(now[0] - x), round(now[1] - y)


def _under(page: Page, x: float, y: float) -> tuple[float, float]:
    """The point of the map under the mouse."""
    vx, vy, zoom = page.evaluate(_VIEW)
    box = page.locator(".qm .react-flow__renderer").bounding_box()
    return (x - box["x"] - vx) / zoom, (y - box["y"] - vy) / zoom


def _zooms_at(page: Page, x: float, y: float, act: Any) -> None:
    before, zoom = _under(page, x, y), page.evaluate(_VIEW)[2]
    act()
    page.wait_for_timeout(300)
    assert page.evaluate(_VIEW)[2] != zoom
    assert _under(page, x, y) == pytest.approx(before, abs=1.5)


def _start(page: Page, **size: int) -> Locator:
    _seed(page._qualify_e2e_tenant_id, two_buttons=False)
    return _open(page, **size)


@pytest.mark.parametrize("system", ["linux", "mac"])
def test_the_wheel_and_the_pinch(chats_page: Page, system: str) -> None:
    page = chats_page
    if system == "mac":
        page.context.new_cdp_session(page).send(
            "Emulation.setUserAgentOverride", {"userAgent": _MAC, "platform": "MacIntel"}
        )
    errors = _errors(page)
    canvas = _start(page, width=1366, height=640)
    assert page.evaluate("navigator.userAgent.includes('Mac')") == (system == "mac")
    still, places = page.evaluate(_PAGE), _places(page)

    # CA1: both ways, as much as the fingers, over the background, a step, a way in and a line.
    spots = [_empty(page), _middle(_step(page, "inicio").locator(".qm-head"))]
    spots.append(_middle(page.locator(".qm-entry").first))
    for x, y in spots:
        page.mouse.move(x, y)
        assert _wheel(page, 30, 20) == (-30, -20)
        assert _wheel(page, -30, -20) == (30, 20)
    # CA2: sideways with Shift, whoever turns the wheel: the system (dx) or nobody (dy).
    page.keyboard.down("Shift")
    assert _wheel(page, 0, 40) == (-40, 0)
    assert _wheel(page, -40, 0) == (40, 0)
    page.keyboard.up("Shift")

    # CA3 and CA4: at the pointer.
    x, y = spots[1]
    page.mouse.move(x, y)
    told: list[bool] = []
    delta = -4 if system == "mac" else -40
    _zooms_at(page, x, y, lambda: told.append(page.evaluate(_PINCH, [x, y, delta])))
    _zooms_at(page, x, y, lambda: told.append(page.evaluate(_PINCH, [x, y, -delta])))
    assert told == [True, True]
    for key in ("Meta", "Control"):
        page.keyboard.down(key)
        _zooms_at(page, x, y, lambda: page.mouse.wheel(0, -delta))
        _zooms_at(page, x, y, lambda: page.mouse.wheel(0, delta))
        page.keyboard.up(key)
        page.wait_for_timeout(100)
    assert _wheel(page, 0, 10) == (0, -10), "the key was let go"
    assert _wheel(page, 0, -10) == (0, 10)

    # CA5: what floats on the drawing, the names of the lanes and the foot are no dead zones.
    page.mouse.move(*_middle(_step(page, "inicio").locator(".qm-head")))
    edit = page.locator(".qm-edit")
    expect(edit).to_be_visible()
    rail, box = page.locator(".qm-rail").bounding_box(), canvas.bounding_box()
    foot = box["x"] + box["width"] - 30, box["y"] + box["height"] - 8
    for at in (_middle(edit), (rail["x"] + 40, rail["y"] + 90), foot):
        page.mouse.move(*at)
        inside = "p => !!document.elementFromPoint(...p).closest('.react-flow__renderer')"
        assert not page.evaluate(inside, list(at))
        assert _wheel(page, 0, 12) == (0, -12)
        assert _wheel(page, 0, -12) == (0, 12)
        zoom = page.evaluate(_VIEW)[2]
        assert page.evaluate(_PINCH, [*at, delta])
        assert page.evaluate(_VIEW)[2] > zoom
        assert page.evaluate(_PINCH, [*at, -delta])

    # CA6: to the edge and further, the browser is told each time to neither scroll nor go back.
    page.evaluate(
        "() => { window.kept = []; window.addEventListener('wheel', e => queueMicrotask(() =>"
        " setTimeout(() => window.kept.push(e.defaultPrevented))), {capture: true}); }"
    )
    url = page.url
    page.mouse.move(*spots[0])
    for _ in range(6):
        page.mouse.wheel(-600, 0)
    page.wait_for_timeout(500)
    kept = page.evaluate("window.kept")
    assert kept and all(kept) and page.url == url
    assert page.evaluate(_PAGE) == still and _places(page) == places

    # CA7: over the bars, the page moves as always and the map does not.
    # Not even when the page brings the drawing under the mouse.
    page.locator("#whatsapp-menu-steps").evaluate("e => e.scrollIntoView()")
    still = page.evaluate(_PAGE)
    away = page.get_by_role("button", name="Alejar")
    expect(away).to_be_in_viewport(ratio=1)
    page.mouse.move(*_middle(away))
    assert _wheel(page, 0, -200) == (0, 0)
    assert page.evaluate(_PAGE) != still
    errors = [e for e in errors if "SideEffect(NullComponent)" not in e]
    assert not errors, errors


def test_space_is_a_hand(chats_page: Page) -> None:
    page = chats_page
    errors = _errors(page)
    canvas = _start(page)
    _down(page)
    places, lines, still = _places(page), page.evaluate(_LINES), page.evaluate(_PAGE)
    first = _step(page, "inicio")
    hand = "getComputedStyle(document.elementFromPoint({}, {})).cursor"

    def carry(x: float, y: float) -> None:
        was = page.evaluate(_VIEW)
        page.mouse.move(x, y)
        page.keyboard.down("Space")
        assert page.evaluate(hand.format(x, y)) == "grab"
        page.mouse.down()
        page.mouse.move(x + 50, y - 30, steps=5)
        assert page.evaluate(hand.format(x + 50, y - 30)) == "grabbing"
        page.mouse.up()
        page.keyboard.up("Space")
        page.wait_for_timeout(300)
        now = page.evaluate(_VIEW)
        assert (round(now[0] - was[0]), round(now[1] - was[1]), now[2]) == (50, -30, was[2])
        assert canvas.get_attribute("data-hand") is None

    # CA8: from the background, a step, the point of an option and «Editar».
    carry(*_empty(page))
    carry(*_middle(first.locator(".qm-head")))
    carry(*_middle(first.locator(".qm-exit").first))
    page.mouse.move(*_middle(first.locator(".qm-head")))
    carry(*_middle(page.locator(".qm-edit")))
    # Nor does a press without moving pick the step.
    page.mouse.move(*_middle(first.locator(".qm-head")))
    page.keyboard.down("Space")
    page.mouse.down()
    page.mouse.up()
    page.keyboard.up("Space")
    page.wait_for_timeout(400)
    expect(page.locator(".qm-step.is-selected, .qm-link, .is-linking")).to_have_count(0)
    expect(page.locator("#whatsapp-menu-step-title")).to_have_count(0)
    assert (_places(page), page.evaluate(_LINES)) == (places, lines)
    assert page.evaluate(_PAGE) == still

    # CA9: with the focus on a step, the drag calls off what Space does there; without it, not.
    first.focus()
    carry(*_middle(first.locator(".qm-head")))
    assert page.evaluate(_FOCUS) == "inicio"
    expect(page.locator(".qm-step.is-selected")).to_have_count(0)
    page.keyboard.press("Space")
    page.wait_for_timeout(500)
    assert page.evaluate(_FOCUS) == "0"  # in its options
    page.keyboard.press("Space")
    expect(canvas).to_have_class("qm-canvas is-linking")
    # Choosing where it leads, the hand moves the map and connects nothing.
    carry(*_middle(_step(page, "horario").locator(".qm-head")))
    expect(canvas).to_have_class("qm-canvas is-linking")
    page.keyboard.press("Escape")
    assert page.evaluate(_LINES) == lines
    page.wait_for_timeout(500)
    # Another key before Space goes up: both are done, once each and in order.
    first.focus()
    page.evaluate(
        "() => { window.keys = []; document.querySelector('.qm-canvas').addEventListener("
        "'keydown', e => window.keys.push(e.key), true); }"
    )
    page.keyboard.down("Space")
    assert page.evaluate("window.keys") == []
    page.keyboard.press("ArrowRight")
    page.keyboard.up("Space")
    page.wait_for_timeout(500)
    assert page.evaluate("window.keys") == [" ", "ArrowRight"]
    # Space went up where nobody told us: the next one does its own action, not the old one.
    first.focus()
    page.keyboard.down("Space")
    page.evaluate("window.keys = []")
    _step(page, "horario").focus()
    page.evaluate(
        "() => document.activeElement.dispatchEvent(new KeyboardEvent('keydown',"
        " {key: ' ', code: 'Space', bubbles: true, cancelable: true}))"
    )
    page.keyboard.up("Space")
    page.wait_for_timeout(500)
    assert page.evaluate("window.keys") == [" "]
    held = "document.activeElement.closest('.react-flow__node').dataset.id"
    assert page.evaluate(held) == "horario"
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    _go(page, "Saludo")
    # With the mouse elsewhere, on the way down, as always.
    first.focus()
    page.mouse.move(2, 2)
    page.keyboard.down("Space")
    page.wait_for_timeout(500)
    assert page.evaluate(_FOCUS) == "0"
    page.keyboard.up("Space")
    page.wait_for_timeout(200)
    assert page.evaluate(_FOCUS) == "0"
    page.keyboard.press("Escape")

    # CA10: a button that keeps the focus. The drag does not press it; Space alone does, once.
    page.get_by_role("button", name="Acercar").click()
    page.wait_for_timeout(400)
    carry(*_empty(page))
    zoom = page.evaluate(_VIEW)[2]
    page.keyboard.press("Space")
    page.wait_for_timeout(500)
    assert page.evaluate(_VIEW)[2] == pytest.approx(min(1.6, zoom * 1.2), abs=0.01)

    # CA11: it is never left stuck, and nothing is done later.
    for leaves in (
        lambda: page.evaluate("window.dispatchEvent(new Event('blur'))"),
        lambda: page.evaluate(
            "document.dispatchEvent(new Event('visibilitychange', {bubbles: true}))"
        ),
        lambda: page.keyboard.press("Meta"),
    ):
        first.focus()
        page.keyboard.down("Space")
        assert canvas.get_attribute("data-hand") == "open"
        leaves()
        assert canvas.get_attribute("data-hand") is None
        page.keyboard.up("Space")
        page.wait_for_timeout(200)
        assert page.evaluate(_FOCUS) == "inicio"

    # CA12: a text keeps its spaces, also with the mouse over the drawing.
    _go(page, "Saludo")
    first.focus()
    page.keyboard.press("Enter")
    text = page.locator("#whatsapp-menu-step-panel textarea:not(#whatsapp-menu-ask)").first
    expect(page.locator("#whatsapp-menu-step-title")).to_be_focused()
    text.fill("Hola")
    page.mouse.move(*_empty(page))
    page.wait_for_timeout(1_500)  # the field and the server agree
    expect(text).to_be_focused()
    page.keyboard.type(" a todos")
    expect(text).to_have_value("Hola a todos")
    assert canvas.get_attribute("data-hand") is None
    errors = [e for e in errors if "SideEffect(NullComponent)" not in e]
    assert not errors, errors


def test_the_wheel_while_something_is_held(chats_page: Page) -> None:
    page = chats_page
    _start(page)
    _down(page)
    places, first = _places(page), _step(page, "inicio")

    # CA16: the left button on the background; the middle one also on a step.
    for button, (x, y) in (
        ("left", _empty(page)),
        ("middle", _empty(page)),
        ("middle", _middle(first.locator(".qm-head"))),
    ):
        was = page.evaluate(_VIEW)
        page.mouse.move(x, y)
        page.mouse.down(button=button)
        page.mouse.move(x + 20, y - 10, steps=5)
        page.mouse.up(button=button)
        page.wait_for_timeout(200)
        now = page.evaluate(_VIEW)
        assert (round(now[0] - was[0]), round(now[1] - was[1])) == (20, -10), button
    assert _places(page) == places

    # CA13: the step ends where the mouse is, though the mouse did not move after the wheel.
    zoom = page.evaluate(_VIEW)[2]
    _drag(page, first, 0, 60, release=False)
    expect(first).to_contain_text("Moviendo")
    before = first.bounding_box()
    assert _wheel(page, 0, 40) == (0, -40)
    after = first.bounding_box()
    assert after["y"] == pytest.approx(before["y"], abs=2)
    page.mouse.up()
    expect(page.locator(".qm-spoken")).to_have_text("Moviste «Saludo»")
    moved = _top_left(first)[1] - places["inicio"][1]
    assert moved == pytest.approx(100 / zoom, abs=12)

    # And the line, on the step that came under it.
    page.wait_for_timeout(500)
    point = first.locator(".qm-exit").first
    x, y = _middle(_step(page, "horario").locator(".qm-head"))
    _pull(page, point, (x, y + 150), release=False)
    page.mouse.wheel(0, -150)
    expect(_step(page, "horario")).to_contain_text("Suelta aquí")
    page.mouse.up()
    page.wait_for_timeout(500)
    assert "inicio:0:horario" in page.evaluate(_LINES)


def test_a_box_that_scrolls_inside_a_step(chats_page: Page) -> None:
    """CA14. No step has one today: the test puts it there, with the classes of the rule."""
    page = chats_page
    _start(page)
    _down(page)
    places, view, still = _places(page), page.evaluate(_VIEW), page.evaluate(_PAGE)
    _step(page, "inicio").evaluate(
        """e => {
          const box = document.createElement('div');
          box.id = 'e2e-box';
          box.className = 'nowheel nodrag nopan';
          box.style.cssText = 'position:absolute;z-index:9;inset:0;overflow:auto;background:#fff';
          box.innerHTML = '<div style="height:600px">Registro</div>';
          e.querySelector('.qm-step').append(box);
        }"""
    )
    box = page.locator("#e2e-box")
    x, y = _middle(box)
    page.mouse.move(x, y)
    top = "e => e.scrollTop"
    page.mouse.wheel(0, 50)
    page.wait_for_timeout(400)
    assert box.evaluate(top) == 50
    page.mouse.wheel(0, 5000)
    page.wait_for_timeout(400)
    end = box.evaluate(top)
    for dx, dy in ((0, 300), (300, 0)):
        page.mouse.wheel(dx, dy)
        page.wait_for_timeout(400)
    assert box.evaluate(top) == end > 50
    assert page.evaluate(_PINCH, [x, y, -40])
    page.mouse.down()
    page.mouse.move(x + 60, y + 50, steps=5)
    page.mouse.up()
    page.wait_for_timeout(400)
    assert (page.evaluate(_VIEW), page.evaluate(_PAGE), _places(page)) == (view, still, places)


def test_sixty_steps_are_not_drawn_again(chats_page: Page) -> None:
    """CA15: moving the map changes one style, not the cards."""
    page = chats_page
    tenant = page._qualify_e2e_tenant_id
    _seed(tenant, two_buttons=False)
    _save(tenant, _menu(60))
    _open(page)
    page.mouse.move(*_empty(page))
    page.evaluate(
        """() => {
          window.touched = 0;
          window.slow = [];
          new MutationObserver(all => { window.touched += all.length; }).observe(
            document.querySelector('.react-flow__nodes'),
            {subtree: true, childList: true, attributes: true, characterData: true});
          new PerformanceObserver(l => l.getEntries().forEach(e => window.slow.push(e.duration)))
            .observe({type: 'longtask'});
        }"""
    )
    x = page.evaluate(_VIEW)[0]
    for _ in range(40):
        page.mouse.wheel(6, 3)
    page.wait_for_timeout(800)
    print("long tasks (ms):", page.evaluate("window.slow"))
    assert round(page.evaluate(_VIEW)[0] - x) == -240
    assert page.evaluate("window.touched") == 0
    # The background dragged against the limit, either.
    x, y = _empty(page)
    for _ in range(3):
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + 900, y, steps=12)
        page.mouse.up()
    page.wait_for_timeout(300)
    assert page.evaluate(_INSIDE)[0] == 0
    assert page.evaluate("window.touched") == 0
    # Nor the help that says the menu is out of view.
    for _ in range(40):
        page.mouse.wheel(-600, 600)
    expect(page.locator(".qm-notes")).to_have_text(_AWAY)
    assert page.evaluate(_SEEN) == 0
    assert page.evaluate("window.touched") == 0


def test_the_map_has_a_limit(chats_page: Page) -> None:
    """CA18: the middle of the frame stays on the picture, and the way back is always open."""
    page = chats_page
    _start(page, width=1366, height=640)
    x, y = _middle(page.locator(".qm-canvas"))

    def wheel(dx: int, dy: int) -> None:
        for _ in range(8):
            page.mouse.wheel(dx * 600, dy * 600)

    def drag(dx: int, dy: int) -> None:
        for _ in range(8):
            page.mouse.move(x, y)
            page.mouse.down()
            page.mouse.move(x - dx * 400, y - dy * 400, steps=4)
            page.mouse.up()

    def hand(dx: int, dy: int) -> None:
        page.keyboard.down("Space")
        drag(dx, dy)
        page.keyboard.up("Space")

    for go in (wheel, hand, drag):
        for side, way in enumerate(((-1, 0), (1, 0), (0, -1), (0, 1))):
            if go is drag:  # from the background, wherever it is now
                page.get_by_role("button", name="Ver todo el menú").click()
                page.wait_for_timeout(400)
                x, y = _empty(page)
            page.mouse.move(x, y)
            go(*way)
            page.wait_for_timeout(300)
            inside = page.evaluate(_INSIDE)
            assert min(inside) >= -1 and inside[side] <= 1, (go.__name__, way, inside)
            page.mouse.move(x, y)
            back = -30 * way[0], -30 * way[1]
            assert _wheel(page, *back) == (-back[0], -back[1])

    # Already outside (here, by zooming): it does not jump, does not go further and comes back.
    page.get_by_role("button", name="Ver todo el menú").click()
    page.wait_for_timeout(400)
    box = page.locator(".qm-canvas").bounding_box()
    x, y = box["x"] + box["width"] - 40, box["y"] + 60
    page.mouse.move(x, y)
    page.mouse.wheel(-6000, 0)
    page.wait_for_timeout(300)
    for _ in range(3):
        page.evaluate(_PINCH, [x, y, 100])
    page.wait_for_timeout(300)
    outside = page.evaluate(_INSIDE)[0]
    assert outside < -20
    assert _wheel(page, -50, 0) == (0, 0)
    assert _wheel(page, 10, 0) == (-10, 0)

    def pull(dx: int, *, hand: bool) -> tuple[float, float]:
        """What the map moved on the screen, from the background."""
        was = page.evaluate(_VIEW)
        at = _empty(page)
        page.mouse.move(*at)
        if hand:
            page.keyboard.down("Space")
        page.mouse.down()
        page.mouse.move(at[0] + dx, at[1], steps=5)
        page.mouse.up()
        if hand:
            page.keyboard.up("Space")
        page.wait_for_timeout(300)
        now = page.evaluate(_VIEW)
        return round(now[0] - was[0]), round(now[1] - was[1])

    for hand in (False, True):
        assert page.evaluate(_INSIDE)[0] < 0
        assert pull(50, hand=hand) == (0, 0), hand
        assert pull(-10, hand=hand) == (-10, 0), hand
    # What goes to a place goes there.
    page.get_by_role("button", name="Ver todo el menú").click()
    page.wait_for_timeout(400)
    assert min(page.evaluate(_INSIDE)) > 0


@pytest.mark.parametrize("height", [768, 640])
def test_back_from_the_header_of_the_page(chats_page: Page, height: int) -> None:
    """CA19: with the map cut, the wheel first brings it in, down to its buttons."""
    page = chats_page
    _start(page, width=1366, height=height)
    # Only the top of the drawing is in, and the mouse is on it. It stays over the drawing, and not
    # over the buttons, until they are in too.
    y = page.evaluate(
        """() => {
          const panel = document.querySelector('.q-panel');
          const y = Math.round(panel.getBoundingClientRect().bottom) - 95;
          const top = document.querySelector('.qm-body').getBoundingClientRect().top;
          panel.scrollTop += top - y + 10;
          return y;
        }"""
    )
    page.wait_for_timeout(300)
    assert page.evaluate(_CUT)[1] > 50
    x = _middle(page.locator(".qm-canvas"))[0]
    page.mouse.move(x, y)
    assert page.evaluate("y => !!document.elementFromPoint(...y).closest('.qm-body')", [x, y])

    # Sideways, and to zoom, it is the map's all the same.
    still = page.evaluate(_PAGE)
    page.keyboard.down("Shift")
    assert _wheel(page, 0, 40) == (-40, 0)
    page.keyboard.up("Shift")
    assert _wheel(page, -40, 10)[0] == 40
    _zooms_at(page, x, y, lambda: page.evaluate(_PINCH, [x, y, -40]))
    page.keyboard.down("Control")
    _zooms_at(page, x, y, lambda: page.mouse.wheel(0, 40))
    page.keyboard.up("Control")
    assert page.evaluate(_PAGE) == still

    def turn(dy: int) -> tuple[bool, bool]:
        """Whether the page and the map moved. Each one is another gesture."""
        was = page.evaluate(_PAGE)
        moved = _wheel(page, 0, dy) != (0, 0)
        page.wait_for_timeout(600)
        return page.evaluate(_PAGE) != was, moved

    turns = []
    while page.evaluate(_CUT)[1] > 1:
        turns.append(turn(40))
        assert turns[-1] == (True, False), (turns, page.evaluate(_CUT))
    assert len(turns) > 5
    whole = page.get_by_role("button", name="Ver todo el menú")
    expect(whole).to_be_in_viewport(ratio=1)
    expect(page.locator(".qm-notes")).to_be_in_viewport(ratio=1)
    assert turn(40) == (False, True)
    assert turn(-40) == (False, True)

    # A window shorter than the drawing: first the page and then the map, both ways.
    page.set_viewport_size({"width": 1366, "height": 380})
    page.wait_for_timeout(700)
    page.mouse.move(x, 200)
    for dy in (60, -60):
        seen = [turn(dy) for _ in range(20)]
        print("short window", dy, seen)
        assert (False, False) not in seen[: seen.index((False, True)) + 1]


def test_the_pinch_of_safari(chats_page: Page) -> None:
    """CA20, with made-up events: no Safari here."""
    page = chats_page
    page.context.new_cdp_session(page).send(
        "Emulation.setUserAgentOverride", {"userAgent": _MAC, "platform": "MacIntel"}
    )
    _start(page, width=1366, height=640)
    still = page.evaluate(_PAGE)
    x, y = _middle(_step(page, "inicio").locator(".qm-head"))
    page.mouse.move(x, y)
    zoom = page.evaluate(_VIEW)[2]
    for scales, ends in (([1.1, 1.25], 1.25), ([0.9, 0.8], 1)):
        told: list[bool] = []
        _zooms_at(page, x, y, lambda s=scales, t=told: t.extend(page.evaluate(_GESTURE, [x, y, s])))
        assert told == [True] * 4
        assert page.evaluate(_VIEW)[2] == pytest.approx(zoom * ends, rel=0.01)
    # Told twice, as a wheel too: it counts once. A while later, the wheel is heard again.
    page.evaluate(_GESTURE, [x, y, [1.2]])
    assert page.evaluate(_PINCH, [x, y, -10])
    assert page.evaluate(_VIEW)[2] == pytest.approx(zoom * 1.2, rel=0.01)
    page.wait_for_timeout(400)
    assert page.evaluate(_PINCH, [x, y, 10])
    assert page.evaluate(_VIEW)[2] < zoom * 1.15
    # With a touch screen, the fingers are React Flow's.
    zoom = page.evaluate(_VIEW)[2]
    page.evaluate(
        "Object.defineProperty(navigator, 'maxTouchPoints', {get: () => 5, configurable: true})"
    )
    assert page.evaluate(_GESTURE, [x, y, [1.5]]) == [False] * 3
    assert page.evaluate(_VIEW)[2] == zoom
    page.evaluate("delete navigator.maxTouchPoints")
    # Over a box that scrolls it only keeps the page as it is.
    _step(page, "inicio").evaluate("e => e.classList.add('nowheel')")
    assert page.evaluate(_GESTURE, [x, y, [1.5]]) == [True] * 3
    assert page.evaluate(_VIEW)[2] == zoom
    assert page.evaluate(_PAGE) == still


def test_the_menu_out_of_view(chats_page: Page) -> None:
    """CA23: said when the map stops, whatever moved it, and not along the way."""
    page = chats_page
    _start(page, width=1366, height=640)
    notes, whole = page.locator(".qm-notes"), page.get_by_role("button", name="Ver todo el menú")
    x, y = _middle(page.locator(".qm-canvas"))

    def near() -> None:
        whole.click()
        page.wait_for_timeout(600)
        while page.evaluate(_VIEW)[2] < 0.9:
            page.get_by_role("button", name="Acercar").click()
            page.wait_for_timeout(400)

    def corner() -> None:
        page.mouse.move(x, y)
        for _ in range(10):
            page.mouse.wheel(-600, 600)
        expect(notes).to_have_text(_AWAY)
        assert page.evaluate(_SEEN) == 0

    # The button, and then the wheel: with one in view it goes away.
    corner()
    whole.click()
    expect(notes).not_to_have_text(_AWAY)
    assert page.evaluate(_SEEN) > 0
    near()
    corner()
    for _ in range(10):
        page.mouse.wheel(60, -60)
    expect(notes).not_to_have_text(_AWAY)
    assert page.evaluate(_SEEN) > 0

    # By dragging, with Space or from the background: only once the mouse lets go.
    for key in ("Space", None):
        near()
        from_x, from_y = (x, y) if key else _empty(page)
        page.mouse.move(from_x, from_y)
        if key:
            page.keyboard.down(key)
        page.mouse.down()
        page.mouse.move(from_x + 2500, from_y - 2500, steps=6)
        page.wait_for_timeout(700)
        assert page.evaluate(_SEEN) == 0
        expect(notes).not_to_have_text(_AWAY, timeout=1)
        page.mouse.up()
        if key:
            page.keyboard.up(key)
        expect(notes).to_have_text(_AWAY)
    whole.click()
    expect(notes).not_to_have_text(_AWAY)

    # The frame changes size and the map does not move: looked at again, both ways. The nearest
    # step to the right is left just outside.
    near()
    corner()
    gap = page.evaluate(
        """() => {
          const f = document.querySelector('.qm .react-flow__renderer').getBoundingClientRect();
          return Math.min(...[...document.querySelectorAll('.qm-step, .qm-entry')]
            .map(e => e.getBoundingClientRect())
            .filter(r => r.bottom > f.top && r.top < f.bottom).map(r => r.left)) - f.right;
        }"""
    )
    page.mouse.wheel(gap - 60, 0)
    page.wait_for_timeout(600)
    view = page.evaluate(_VIEW)
    expect(notes).to_have_text(_AWAY)
    for width, seen in ((1700, True), (1366, False)):
        page.set_viewport_size({"width": width, "height": 640})
        if seen:
            expect(notes).not_to_have_text(_AWAY)
        else:
            expect(notes).to_have_text(_AWAY)
        assert (page.evaluate(_SEEN) > 0) == seen
        assert page.evaluate(_VIEW) == view


@pytest.mark.parametrize("key", ["Space", None])
def test_how_to_move_is_told_until_it_moves(chats_page: Page, key: str | None) -> None:
    """CA22, without the wheel: with Space or by dragging the background."""
    page = chats_page
    _start(page, width=1366, height=640)
    notes = page.locator(".qm-notes")
    expect(notes).to_have_text("Mueve el mapa con la rueda o con dos dedos.")
    x, y = _empty(page)
    page.mouse.move(x, y)
    if key:
        page.keyboard.down(key)
    page.mouse.down()
    page.mouse.move(x + 30, y + 20, steps=4)
    page.mouse.up()
    if key:
        page.keyboard.up(key)
    expect(notes).to_have_text(re.compile("^Toca el punto de una opción para agregar un paso ahí"))


def test_the_way_back_and_how_to_move(chats_page: Page) -> None:
    """CA21 and CA22."""
    page = chats_page
    _start(page, width=1366, height=640)
    notes, hint = page.locator(".qm-notes"), "Mueve el mapa con la rueda o con dos dedos."
    usual = re.compile("^Toca el punto de una opción para agregar un paso ahí")
    expect(notes).to_have_text(hint)
    # While a step is connected or moved, not.
    first = _step(page, "inicio")
    _pull(page, first.locator(".qm-exit").first, _empty(page), release=False)
    expect(notes).to_have_text(usual)
    page.keyboard.press("Escape")
    page.mouse.up()
    expect(notes).to_have_text(hint)
    page.mouse.move(*_empty(page))
    page.mouse.wheel(0, 20)
    expect(notes).to_have_text(usual)

    for width, height in ((1366, 640), (1440, 900)):
        page.set_viewport_size({"width": width, "height": height})
        title = page.locator("#whatsapp-menu-steps")
        title.evaluate("e => e.scrollIntoView()")
        back = page.get_by_role("button", name="Volver al paso 1")
        expect(back).to_have_count(1)
        expect(back).to_be_in_viewport(ratio=1)
        at, name = back.bounding_box(), title.bounding_box()
        assert at["x"] + at["width"] <= name["x"]
        assert abs(_middle(back)[1] - _middle(title)[1]) < 4
    back.click()
    expect(page.get_by_text("Paso 1 de 4")).to_be_visible()
    expect(page.locator(".q-step-title")).to_be_focused()
    # The same visit: it is not told again.
    page.get_by_role("button", name="Más opciones (avanzado)").click()
    expect(notes).to_have_text(usual)


@pytest.mark.parametrize("size", [(1440, 900), (1280, 700), (390, 800)], ids=str)
@pytest.mark.parametrize("dy", [-3_000, 900], ids=["step-below", "step-above"])
def test_tab_brings_the_map_and_not_the_page(
    chats_page: Page, size: tuple[int, int], dy: int
) -> None:
    """m-25434833: Tab into the map, with the step that takes the focus out of sight."""
    page = chats_page
    _seed(page._qualify_e2e_tenant_id, two_buttons=False)
    base = re.match(r"https?://[^/]+", page.url)[0]
    page.set_viewport_size({"width": size[0], "height": size[1]})
    _open_editor(page, base)
    canvas = _canvas(page)
    _go_to(page, "Horario")
    canvas.evaluate("e => e.scrollIntoView({block: 'center', behavior: 'instant'})")
    box, step = canvas.bounding_box(), page.locator(_CARD.format("horario"))
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    for _ in range(6):
        page.mouse.wheel(-dy / 6, dy / 6)
        page.wait_for_timeout(60)
    page.wait_for_timeout(500)
    at = step.bounding_box()
    assert at["y"] + at["height"] < box["y"] or at["y"] > box["y"] + box["height"], (at, box)
    page.evaluate(_BEFORE_MAP)
    where = page.evaluate(_PAGE)
    page.keyboard.press("Tab")
    expect(step).to_be_focused()
    page.wait_for_timeout(500)
    assert page.evaluate(_PAGE) == where and canvas.bounding_box() == box
    at = step.bounding_box()
    assert at["y"] >= box["y"] and at["y"] + at["height"] <= box["y"] + box["height"], (at, box)
    assert at["x"] >= box["x"] and at["x"] + at["width"] <= box["x"] + box["width"], (at, box)
