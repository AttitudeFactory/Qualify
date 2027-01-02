"""m-25463212: what the card of a step looks like while it is moved, where it does not fit and while
it is edited, in a real browser. The criteria (CA34 to CA41) are in
`docs/design-system-mapa-menu.md`, «En la mano y en el editor»."""

from typing import Any

import pytest

pytest.importorskip("playwright")

from playwright.sync_api import Locator, Page  # noqa: E402

from Qualify.whatsapp_menu_route import LOOSE_STEP  # noqa: E402

from .conftest import expect  # noqa: E402
from .test_menu_map import _errors  # noqa: E402
from .test_menu_map_build import _new, _text  # noqa: E402
from .test_menu_map_connect import _places  # noqa: E402
from .test_menu_map_panel import TITLE, _close, _node  # noqa: E402
from .test_menu_map_unpublished import (  # noqa: E402
    TAG,
    _mode,  # noqa: F401
    _publish_newest,
    _to_map,
    _write,
)
from .test_menu_order_form_upgrade import _seed  # noqa: E402

pytestmark = pytest.mark.e2e

LOOSE = "Nadie llega aquí"
MOVING, NO_ROOM, EDITING = "Moviendo", "Aquí no cabe", "Editando ahora"
ACCENT, REFUSED = "--q-map-edge-on", "--q-map-refused"

# The card of a step: its one border (style, token of its colour, px on the screen), what goes round
# it, its header, and the contrast of what the state adds.
_LOOKS = """e => {
  const card = e.querySelector('.qm-step'), edge = getComputedStyle(card, '::before');
  const zoom = new DOMMatrix(document.querySelector('.react-flow__viewport').style.transform).a;
  const pen = document.createElement('canvas').getContext('2d', {willReadFrequently: true});
  const rgb = color => {
    pen.clearRect(0, 0, 1, 1); pen.fillStyle = color; pen.fillRect(0, 0, 1, 1);
    return [...pen.getImageData(0, 0, 1, 1).data].slice(0, 3);
  };
  const light = color => rgb(color).map(c => c / 255)
    .map(c => c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4)
    .reduce((sum, c, i) => sum + c * [.2126, .7152, .0722][i], 0);
  const contrast = (a, b) => {
    const [x, y] = [light(a), light(b)].sort((p, q) => q - p);
    return (x + .05) / (y + .05);
  };
  const token = name => {
    const probe = card.appendChild(document.createElement('i'));
    probe.style.color = `var(${name})`;
    const color = getComputedStyle(probe).color;
    probe.remove();
    return color;
  };
  const line = edge.borderTopColor;
  const head = getComputedStyle(card.querySelector('.qm-head')).backgroundImage;
  const fill = head === 'none' ? '' : head.match(/(rgba?|color)\\([^)]*\\)/)[0];
  const far = document.querySelector('.qm').dataset.far === 'simple';
  const words = card.querySelector(far ? '.qm-far-start' : '.qm-kind > :not(.is-here)');
  const ring = getComputedStyle(card, '::after').content !== 'none';
  return {
    size: [card.offsetWidth, card.offsetHeight], far,
    border: [edge.borderTopStyle,
      ['--q-map-edge-on', '--q-map-refused'].find(name => token(name) === line) ?? line],
    wide: parseFloat(edge.borderTopWidth) * zoom, ring, filled: !!fill,
    word: words?.innerText.trim(), icon: words?.querySelector('svg')?.classList.value ?? '',
    tag: card.querySelector('.qm-unpublished')?.innerText.trim(),
    lineOnCard: contrast(line, token('--q-map-node-bg')),
    lineOnLane: contrast(line, token('--q-map-lane')),
    wordOnCard: words && contrast(getComputedStyle(words).color, fill || token('--q-map-node-bg')),
    nameOnHead: contrast(getComputedStyle(card.querySelector('.qm-name')).color,
      fill || token('--q-map-node-bg')),
  };
}"""


def _looks(node: Locator) -> dict[str, Any]:
    found = node.evaluate(_LOOKS)
    print(found)
    return found


def _readable(seen: dict[str, Any]) -> None:
    assert min(seen["lineOnCard"], seen["lineOnLane"]) >= 3, seen
    assert min(seen["wordOnCard"], seen["nameOnHead"]) >= 4.5, seen


def _in_hand(node: Locator, *, refused: bool, size: list[int], tag: str | None = TAG) -> None:
    """One dashed border, and no ring nor filled header; the same size, and its tag."""
    expect(node).to_contain_text(NO_ROOM if refused else MOVING)
    seen = _looks(node)
    assert seen["border"] == ["dashed", REFUSED if refused else ACCENT], seen
    # 3 and 2 px at any zoom, less what the browser rounds down in the units of the map.
    assert seen["wide"] >= (2.4 if refused else 1.5), seen
    assert seen["word"] == (NO_ROOM if refused else MOVING), seen
    assert not seen["ring"] and not seen["filled"], seen
    assert seen["size"] == size and seen["tag"] == tag, seen
    _readable(seen)


def _start(page: Page) -> Locator:
    """The first step, which differs from what customers see and is the chosen one."""
    tenant = page._qualify_e2e_tenant_id
    _seed(tenant, two_buttons=False)
    _publish_newest(tenant)
    page.set_viewport_size({"width": 1440, "height": 1000})
    _to_map(page)
    _write(page, "inicio", "Saludo", "Hola, ¿qué necesitas hoy?")
    step = _node(page, "inicio")
    expect(step.locator(".qm-unpublished")).to_be_visible()
    return step


def _place(node: Locator) -> str:
    return node.evaluate("e => e.style.transform")


def _take(page: Page, node: Locator) -> tuple[float, float]:
    """The mouse on the card, held down."""
    box = node.bounding_box()
    at = box["x"] + box["width"] / 4, box["y"] + box["height"] / 3
    page.mouse.move(*at)
    page.mouse.down()
    return at


def _to(page: Page, at: tuple[float, float], dx: float, dy: float) -> None:
    page.mouse.move(at[0] + dx, at[1] + dy, steps=6)
    page.wait_for_timeout(100)


def _other_theme(page: Page) -> None:
    """Without the mouse, and the focus stays where it is."""
    was = page.evaluate("document.querySelector('.radix-themes').className")
    page.get_by_role("button", name="Cambiar entre tema claro y oscuro").first.evaluate(
        "e => e.click()"
    )
    page.wait_for_function(
        "was => document.querySelector('.radix-themes').className !== was", arg=was
    )
    page.wait_for_timeout(400)


def test_a_step_in_the_hand(chats_page: Page) -> None:
    page = chats_page
    errors = _errors(page)
    step = _start(page)
    _close(page)
    page.mouse.move(1, 1)
    before, place = _looks(step), _place(step)
    assert before["ring"] and before["border"][0] == "solid" and before["tag"] == TAG, before
    size = before["size"]

    at = _take(page, step)
    _to(page, at, 0, 100)
    _in_hand(step, refused=False, size=size)
    _to(page, at, 150, 0)  # over the next step: said before it is dropped
    _in_hand(step, refused=True, size=size)
    _to(page, at, 0, 100)
    _in_hand(step, refused=False, size=size)
    _to(page, at, 60, 0)  # beside it, without touching it
    _in_hand(step, refused=True, size=size)
    page.mouse.up()
    why = page.locator(".qm-notes", has_text="hay otro paso muy cerca")
    expect(why).to_be_visible()
    page.mouse.move(1, 1)
    page.wait_for_timeout(400)
    assert _place(step) == place and _looks(step) == before

    # A step whose options are all drawn under the card: the border goes around them.
    more = _node(page, "mas_preguntas")
    more.click()
    expect(more.locator(".qm-step.is-open")).to_be_visible()
    closed = _looks(more)["size"]
    at = _take(page, more)
    _to(page, at, 0, 30)
    _in_hand(more, refused=False, size=closed, tag=None)
    edge, rows = more.evaluate("""e => {
      const card = e.querySelector('.qm-step'), all = e.querySelector('.qm-all');
      const {bottom} = getComputedStyle(card, '::before');
      return [card.clientHeight - parseFloat(bottom), all.offsetTop + all.offsetHeight];
    }""")
    assert abs(edge - rows) <= 2, (edge, rows)
    page.mouse.up()
    errors = [e for e in errors if "SideEffect(NullComponent)" not in e]
    assert not errors, errors


def test_moved_with_the_keyboard_in_both_themes(chats_page: Page) -> None:
    page = chats_page
    step = _start(page)
    _close(page)
    page.mouse.move(1, 1)
    place, size = _place(step), _looks(step)["size"]
    step.evaluate("e => e.focus({preventScroll: true})")

    def focus() -> None:
        """Outside the border, solid and of another colour."""
        expect(step).to_be_focused()
        style, px, gap, same = step.locator(".qm-step").evaluate("""e => {
          const own = getComputedStyle(e), edge = getComputedStyle(e, '::before');
          return [own.outlineStyle, parseFloat(own.outlineWidth), parseFloat(own.outlineOffset),
            own.outlineColor === edge.borderTopColor];
        }""")
        assert style == "solid" and px >= 2 and gap >= 5 and not same, (style, px, gap, same)

    page.keyboard.down("Shift")
    page.keyboard.press("ArrowRight")
    for _ in range(2):
        _in_hand(step, refused=False, size=size)
        focus()
        _other_theme(page)
    for _ in range(3):
        page.keyboard.press("ArrowRight")
    for _ in range(2):
        _in_hand(step, refused=True, size=size)
        focus()
        _other_theme(page)
    for _ in range(3):
        page.keyboard.press("ArrowLeft")
    _in_hand(step, refused=False, size=size)
    page.keyboard.press("Escape")
    page.keyboard.up("Shift")
    page.wait_for_timeout(300)
    after = _looks(step)
    assert _place(step) == place and after["ring"] and after["border"][0] == "solid", after


def _no_button_while_editing(page: Page, step: Locator) -> None:
    """«Editar» is for the other steps, and for this one once its editor is not what is open."""
    button, panel = page.locator(".qm-edit"), page.locator("#whatsapp-menu-step-panel")
    mine = page.get_by_role("button", name="Editar Saludo", exact=True)
    head = step.locator(".qm-head")
    expect(button).to_have_count(0)
    head.hover()
    page.wait_for_timeout(200)
    expect(button).to_have_count(0)
    page.mouse.move(1, 1)
    page.keyboard.press("Shift+Tab")  # so that the next focus is one of the keyboard
    step.focus()
    assert step.evaluate("e => e.matches(':focus-visible')")
    page.wait_for_timeout(200)
    expect(button).to_have_count(0)
    _node(page, "productos").locator(".qm-head").hover()
    expect(button).to_have_accessible_name("Editar Ver menú y pedir")
    page.mouse.move(1, 1)
    expect(button).to_have_count(0)

    panel.get_by_role("radio", name="Vista previa").click()
    expect(step).not_to_contain_text(EDITING)
    expect(mine).to_be_visible()
    panel.get_by_role("radio", name="Editar", exact=True).click()
    expect(step).to_contain_text(EDITING)
    expect(button).to_have_count(0)

    # Closed, it is back; pressed, it goes away and the focus still gets to the editor and back.
    _close(page)
    expect(step).to_be_focused()
    expect(mine).to_be_visible()
    mine.click()
    expect(page.locator(TITLE)).to_be_focused()
    expect(button).to_have_count(0)
    page.wait_for_timeout(300)
    expect(page.locator(TITLE)).to_be_focused()
    page.keyboard.press("Escape")
    expect(panel).to_have_count(0)
    expect(step).to_be_focused()
    expect(mine).to_be_visible()
    mine.click()
    expect(page.locator(TITLE)).to_be_focused()
    page.mouse.move(1, 1)


def test_the_step_being_edited(chats_page: Page) -> None:
    page = chats_page
    step = _start(page)
    page.mouse.move(1, 1)
    for _ in range(2):
        seen = _looks(step)
        assert seen["filled"] and seen["word"].startswith(EDITING), seen
        assert "pen" in seen["icon"] and seen["tag"] == TAG, seen
        assert seen["border"] == ["solid", ACCENT] and seen["ring"], seen
        _readable(seen)
        _other_theme(page)
    size = seen["size"]
    other = _looks(_node(page, "productos"))
    assert not other["filled"] and other["border"][1] != ACCENT, other
    _no_button_while_editing(page, step)

    # In the hand it says so, and only so.
    at = _take(page, step)
    _to(page, at, 0, 60)
    _in_hand(step, refused=False, size=size)
    _to(page, at, 150, 0)
    _in_hand(step, refused=True, size=size)
    page.mouse.up()
    expect(step).to_contain_text(EDITING)
    page.mouse.move(1, 1)
    page.wait_for_timeout(300)
    assert _looks(step)["filled"]
    # An error keeps the border for itself; the header still says which step it is.
    _text(page).fill("Hola " * 400)  # longer than WhatsApp takes
    expect(step.locator(".qm-tag.error").first).to_be_visible()
    seen = _looks(step)
    assert seen["filled"] and seen["border"][1] != ACCENT, seen
    _text(page).fill("Hola")
    expect(step.locator(".qm-tag.error")).to_have_count(0)
    _close(page)
    seen = _looks(step)
    assert not seen["filled"] and seen["size"] == size, seen


def test_editing_a_step_nobody_leads_to(chats_page: Page) -> None:
    """The card says it is being edited; why nobody gets to it is read below the map meanwhile."""
    page = chats_page
    _start(page)
    _close(page)
    before = _places(page)
    page.get_by_role("button", name="Agregar paso").click()
    page.get_by_role("menuitem", name="Texto", exact=True).click()
    step = _node(page, _new(page, before))
    if page.locator(TITLE).count():
        _close(page)
    expect(step).to_contain_text(LOOSE)
    page.mouse.move(1, 1)
    size = _looks(step)["size"]
    _write(page, step.get_attribute("data-id"), "Texto", "Hoy, dos arepas por una.")
    seen = _looks(step)
    assert seen["word"] == EDITING and "pen" in seen["icon"] and seen["filled"], seen
    assert seen["size"] == size, seen
    _readable(seen)
    expect(step).not_to_contain_text(LOOSE)
    expect(page.locator(".qm-notes")).to_contain_text(LOOSE_STEP)
    _close(page)
    expect(step).to_contain_text(LOOSE)


def _whole(page: Page) -> int:
    """From far, each card fills its place, and has its points, its border and its ring around it
    and nothing else. How many were looked at."""
    cards = page.locator(".qm .react-flow__node-step").evaluate_all("""all => all.map(e => {
      const card = e.querySelector('.qm-step');
      const rect = at => at.getBoundingClientRect();
      const [own, place] = [rect(card), rect(e)];
      const gaps = which => {
        const style = getComputedStyle(card, which);
        if (style.content === 'none') return 0;
        return Math.abs(parseFloat(style.top) - parseFloat(style.bottom));
      };
      const seen = [...card.querySelectorAll('.qm-port')]
        .filter(port => getComputedStyle(port).visibility === 'visible');
      return {
        id: e.dataset.id, ports: seen.length,
        // The row of a notice goes below the place of its card, near and from far.
        row: card.querySelector('.qm-mark') ? 1 : 0,
        off: Math.max(...['left', 'top', 'right'].map(k => Math.abs(own[k] - place[k]))),
        longer: card.offsetHeight - e.offsetHeight,
        out: seen.filter(port => rect(port).top < own.top || rect(port).bottom > own.bottom).length,
        uneven: Math.max(gaps('::before'), gaps('::after')),
      };
    })""")
    for card in cards:
        assert card["ports"] and card["off"] <= 1 and not card["out"], card
        assert abs(card["longer"] - 30 * card["row"]) <= 1, card
        assert card["uneven"] <= 1, card
    return len(cards)


def test_the_chosen_step_with_many_options_from_far(chats_page: Page) -> None:
    """Near, all its options go out of its card; from far, where they are not read, nothing does."""
    page = chats_page
    _start(page)
    _close(page)
    more = _node(page, "mas_preguntas")
    more.click()
    expect(more.locator(".qm-step.is-open")).to_be_visible()
    page.get_by_role("button", name="Ver todo el menú").click()
    page.wait_for_timeout(600)
    expect(page.locator(".qm[data-far=simple]")).to_be_visible()
    page.mouse.move(1, 1)
    chosen = _looks(more)
    assert chosen["ring"] and _whole(page) > 5, chosen
    at = _take(page, more)
    _to(page, at, 0, 20)
    _in_hand(more, refused=False, size=chosen["size"], tag=None)
    _whole(page)
    page.mouse.up()
    page.get_by_role("button", name="Acercar").click(click_count=4, delay=50)
    expect(page.locator(".qm[data-far='']")).to_be_visible()
    expect(more.locator(".qm-step.is-open")).to_have_count(1)


def test_in_the_hand_from_far(chats_page: Page) -> None:
    """The simple card, and a step over a way in."""
    page = chats_page
    step = _start(page)
    _close(page)
    page.get_by_role("button", name="Ver todo el menú").click()
    page.wait_for_timeout(600)
    expect(page.locator(".qm[data-far=simple]")).to_be_visible()
    for node, tag, free, taken in (
        (step, TAG, (0, 30), "productos"),
        (_node(page, "direccion"), None, (30, 0), "entry:start"),
    ):
        size, place = _looks(node)["size"], _place(node)
        over, box = _node(page, taken).bounding_box(), node.bounding_box()
        at = _take(page, node)
        for _ in range(2):
            _to(page, at, *free)
            _in_hand(node, refused=False, size=size, tag=tag)
            _to(page, at, over["x"] - box["x"], over["y"] - box["y"])
            _in_hand(node, refused=True, size=size, tag=tag)
            _other_theme(page)
        page.mouse.up()
        page.mouse.move(1, 1)
        page.wait_for_timeout(400)
        assert _place(node) == place and _looks(node)["border"][0] == "solid"
