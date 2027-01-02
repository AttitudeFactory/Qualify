"""m-25434838: putting the steps of the map where one wants them, in a real browser. What the
client's customers get must be the same before and after."""

import re
import uuid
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
    _log_in,
    _looks_right,
    _shot,
    _Socket,
)
from .test_menu_order_form_upgrade import _seed  # noqa: E402

FAKE_ENV["QUALIFY_MENU_MAP"] = "view"
FAKE_ENV["QUALIFY_MENU_MAP_TENANTS"] = "all"

pytestmark = pytest.mark.e2e

TIDY = "Ordenar automáticamente"


def _publish(tenant: uuid.UUID) -> None:
    from qualify_api.whatsapp.menus import PostgresMenuRepository
    from qualify_api.whatsapp.models import WhatsAppPhoneNumber
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import select

    with tenant_session(tenant) as session:
        phone = session.execute(select(WhatsAppPhoneNumber.id)).scalar_one()
    repo = PostgresMenuRepository()
    menu = repo.list_menus(tenant_id=tenant, phone_number_row_id=phone)[0]
    [version] = repo.list_versions(tenant_id=tenant, menu_id=menu.id)
    repo.publish_version(tenant_id=tenant, menu_id=menu.id, version_id=version.id, user_id=None)


def _rows(tenant: uuid.UUID, query: str) -> list[Any]:
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import text

    with tenant_session(tenant) as session:
        return [tuple(row) for row in session.execute(text(query))]


def _menu_as_stored(tenant: uuid.UUID) -> list[Any]:
    """Everything of the menu and of its versions, dates included."""
    return [
        _rows(tenant, f"SELECT to_jsonb(t)::text FROM {table} t ORDER BY id")
        for table in ("whatsapp_menus", "whatsapp_menu_versions")
    ]


def _places(tenant: uuid.UUID) -> dict[str, tuple[int, int]]:
    rows = _rows(tenant, "SELECT step_id, x, y FROM whatsapp_menu_step_positions")
    return {step: (x, y) for step, x, y in rows}


def _drag(page: Page, card: Locator, dx: int, dy: int, *, release: bool = True) -> None:
    box = card.bounding_box()
    x, y = box["x"] + 60, box["y"] + 60
    page.mouse.move(x, y)
    page.mouse.down()
    for n in range(1, 11):
        page.mouse.move(x + dx * n / 10, y + dy * n / 10)
    if release:
        page.mouse.up()


def _top_left(card: Locator) -> tuple[float, float]:
    """In the units of the map, whatever the zoom and the position of the view."""
    found = card.evaluate("e => e.style.transform.match(/-?[\\d.]+/g).map(Number)")
    return found[0], found[1]


def _touch(page: Page, at: tuple[float, float], to: tuple[float, float]) -> None:
    cdp = page.context.new_cdp_session(page)

    def send(kind: str, *points: tuple[float, float]) -> None:
        cdp.send(
            "Input.dispatchTouchEvent",
            {"type": kind, "touchPoints": [{"x": x, "y": y} for x, y in points]},
        )

    send("touchStart", at)
    for n in range(1, 9):
        send("touchMove", tuple(a + (b - a) * n / 8 for a, b in zip(at, to)))
    send("touchEnd")


def _stored(page: Page, tenant: uuid.UUID, done: Callable[[dict], bool]) -> dict:
    """The places once the server has stored the move; a slow machine takes its time."""
    for _ in range(50):
        if done(places := _places(tenant)):
            return places
        page.wait_for_timeout(200)
    raise AssertionError(f"never stored: {places}")


def test_each_step_stays_where_it_was_put(chats_page: Page) -> None:
    page = chats_page
    tenant = page._qualify_e2e_tenant_id
    _seed(tenant, two_buttons=False)
    _publish(tenant)
    stored = _menu_as_stored(tenant)
    base = re.match(r"https?://[^/]+", page.url)[0]
    errors = _errors(page)
    socket = _Socket(page)
    page.set_viewport_size({"width": 1760, "height": 1300})  # both steps in sight, also lower
    page.goto(f"{base}/chats/ajustes/whatsapp")
    page.get_by_role("button", name="Más opciones (avanzado)").click(timeout=60_000)
    canvas = _canvas(page)
    canvas.evaluate("e => e.scrollIntoView({block: 'center'})")
    page.wait_for_timeout(500)
    start, products = (page.locator(_CARD.format(i)) for i in ("inicio", "productos"))
    tidy = page.get_by_role("button", name=TIDY)
    said = page.locator(".qm-spoken")
    automatic = _top_left(start), _top_left(products)
    expect(tidy).to_have_count(0)

    # A hand that trembles is still a click.
    _drag(page, products, 3, 2)
    expect(products).to_have_attribute("aria-current", "true")
    assert _top_left(products) == automatic[1]

    # The mouse: nothing travels until the release, then one message. The chosen step stays so.
    def carry() -> None:
        _drag(page, start, 0, 100, release=False)

    sent, _got = socket.of(page, carry)
    assert sent == []
    expect(start).to_contain_text("Moviendo")
    expect(page.locator(".qm-edit")).to_have_count(0)
    expect(products.locator(".qm-step.is-selected")).to_have_count(1)
    sent, _got = socket.of(page, page.mouse.up)
    assert len(sent) == 1 and "map_move" in sent[0], sent
    assert "map_select" not in sent[0]
    expect(said).to_have_text(re.compile("^Moviste «"))
    expect(products.locator(".qm-step.is-selected")).to_have_count(1)
    first = _top_left(start)
    assert first[0] == automatic[0][0] and first[1] > automatic[0][1] + 60
    _stored(page, tenant, lambda p: list(p) == ["inicio"])
    expect(tidy).to_be_visible()
    _looks_right(page)

    # Where it does not fit it goes back.
    _drag(page, start, 200, 5, release=False)
    expect(start).to_contain_text("Aquí no cabe")
    page.mouse.up()
    page.wait_for_timeout(500)
    assert _top_left(start) == first
    expect(said).to_have_text(re.compile("^Aquí no cabe"))

    # The keyboard: the arrows alone go from step to step, with Shift they move the step.
    products.focus()
    page.keyboard.press("ArrowLeft")
    assert page.evaluate("document.activeElement.dataset.id") != "productos"
    products.focus()

    def push() -> None:
        page.keyboard.down("Shift")
        for _ in range(2):
            page.keyboard.press("ArrowRight")
        expect(said).to_have_text(
            re.compile(
                r"^Moviendo «.+» a la derecha\. Suelta Mayús para dejarlo ahí o presiona Escape"
            )
        )
        page.keyboard.up("Shift")

    sent, _got = socket.of(page, push)
    before = _stored(page, tenant, lambda p: set(p) == {"inicio", "productos"})
    page.keyboard.down("Shift")
    page.keyboard.press("ArrowUp")
    page.keyboard.press("Escape")
    page.keyboard.up("Shift")
    page.wait_for_timeout(500)
    assert _places(tenant) == before
    assert len([m for m in sent if "map_move" in m]) == 1 and len(sent) == 1, sent
    assert _top_left(products) == (automatic[1][0] + 40, automatic[1][1])
    assert page.evaluate("document.activeElement.dataset.id") == "productos"
    _looks_right(page)
    _shot(page, "movido")
    page.set_viewport_size({"width": 1760, "height": 1000})

    # A reload keeps them, also in a tab the server does not know.
    placed = _top_left(start), _top_left(products)
    page.evaluate("sessionStorage.clear()")
    # From here on a computer with a touch screen: without one the map listens to no finger.
    page.context.new_cdp_session(page).send(
        "Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 5}
    )
    page.reload()
    _log_in(page)
    page.get_by_role("button", name="Más opciones (avanzado)").click(timeout=60_000)
    _canvas(page)
    assert (_top_left(start), _top_left(products)) == placed
    canvas.evaluate("e => e.scrollIntoView({block: 'center'})")
    page.wait_for_timeout(500)
    _looks_right(page)

    # The rest of the map is as before: background, wheel with Ctrl, a click, «Editar».
    box = canvas.bounding_box()
    at = page.evaluate(_AT)
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + 8)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] / 2 - 40, box["y"] + 30, steps=5)
    page.mouse.up()
    assert page.evaluate(_AT) != at
    card = start.bounding_box()
    page.mouse.move(card["x"] + 60, card["y"] + 60)
    at = page.evaluate(_AT)
    page.keyboard.down("Control")
    page.mouse.wheel(0, -60)
    page.keyboard.up("Control")
    page.wait_for_timeout(500)
    assert page.evaluate(_AT) != at
    # Without it, over a step, the map moves under the mouse and the step keeps its place.
    at = page.evaluate(_AT)
    page.mouse.wheel(0, 30)
    page.wait_for_timeout(500)
    assert page.evaluate(_AT) != at and _top_left(start) == placed[0]
    # A finger moves the map, not the step.
    card, at = start.bounding_box(), page.evaluate(_AT)
    middle = card["x"] + 60, card["y"] + 60
    _touch(page, middle, (middle[0] + 50, middle[1] + 40))
    page.wait_for_timeout(500)
    assert page.evaluate(_AT) != at
    assert _top_left(start) == placed[0] and _places(tenant) == before

    # The mouse still moves the steps after a finger.
    _drag(page, start, 0, 40)
    expect(said).to_have_text(re.compile("^Moviste «"))
    page.wait_for_timeout(500)
    after = _top_left(start)
    assert after[0] == placed[0][0] and after[1] > placed[0][1]
    was, placed = before, (after, placed[1])
    before = _stored(page, tenant, lambda p: p["inicio"][1] > was["inicio"][1])
    assert before["productos"] == was["productos"]

    # A move that cannot be stored goes back and says so: the menu is out of reach meanwhile.
    [(live,)] = _rows(tenant, "SELECT published_version_id FROM whatsapp_menus")
    _rows(
        tenant,
        "UPDATE whatsapp_menus SET archived_at = now(), published_version_id = NULL RETURNING id",
    )
    try:
        _drag(page, start, 0, 40)
        failed = page.get_by_text("No pudimos guardar el orden del mapa. Tu menú no cambió.")
        expect(failed).to_be_visible()
        page.wait_for_timeout(500)
        assert _top_left(start) == placed[0]
    finally:
        _rows(
            tenant,
            "UPDATE whatsapp_menus SET archived_at = NULL,"
            f" published_version_id = '{live}' RETURNING id",
        )
    assert _places(tenant) == before

    # Order automatically, and undo.
    tidy.click()
    expect(page.get_by_text("Ordenamos tu mapa. Tu menú no cambió.")).to_be_visible()
    expect(tidy).to_have_count(0)
    assert (_top_left(start), _top_left(products)) == automatic
    assert _places(tenant) == {}
    assert page.evaluate("!!document.activeElement.closest('.qm-canvas')"), "the focus was lost"
    page.get_by_role("button", name="Deshacer", exact=True).last.click()
    expect(tidy).to_be_visible()
    assert (_top_left(start), _top_left(products)) == placed
    assert _places(tenant) == before

    # The draft never knew: nothing to save, and what is published is what it was.
    assert _menu_as_stored(tenant) == stored
    start.click()
    # Showing a step that is cut off is for the map to do: a frame that the browser scrolls moves
    # the drawing under the hand when it goes back.
    frame = page.locator(".react-flow__renderer")
    assert frame.evaluate("e => (e.scrollTop = 50, e.scrollTop)") == 0
    page.locator(".qm-edit").click()
    expect(page.locator("#whatsapp-menu-step-panel")).to_be_visible()

    # A step that goes while the mouse holds it: nothing is sent, and the others still move.
    page.get_by_role("button", name="Agregar paso").click()
    page.get_by_role("menuitem", name="Texto").click()
    added = page.locator(".qm .react-flow__node[aria-current=true]")
    expect(added).not_to_have_attribute("data-id", "inicio")
    added = page.locator(_CARD.format(added.get_attribute("data-id")))
    canvas.evaluate("e => e.scrollIntoView({block: 'center'})")
    page.wait_for_timeout(700)
    _drag(page, added, 0, 40, release=False)
    expect(added).to_contain_text("Moviendo")
    undo = page.get_by_role("button", name="Deshacer").and_(page.locator(".rt-Button")).first
    undo.evaluate("e => e.click()")
    expect(added).to_have_count(0)
    sent, _got = socket.of(page, page.mouse.up)
    assert not [m for m in sent if "map_move" in m] and _places(tenant) == before
    page.get_by_role("combobox", name="Ir a…").click()
    page.get_by_role("option", name="Saludo").first.click()
    page.wait_for_timeout(700)
    _drag(page, start, 0, 40)
    _stored(page, tenant, lambda p: p["inicio"][1] > before["inicio"][1])
    errors = [e for e in errors if "SideEffect(NullComponent)" not in e]
    assert not errors, errors
