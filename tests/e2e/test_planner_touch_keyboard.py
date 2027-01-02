"""m-25465482: «Tu semana» by touch and keyboard, in a browser.

A list row opens with the keyboard; the panels open on their title; closing «Programar
publicación» with changes asks first (×, Esc and «atrás»); the arrows move «¿Cuándo sale?»;
and the planner's controls are 44 px on a phone and on a computer.

NEVER publishes: nothing is ever confirmed, and what is on screen is seeded in the database
(the seeds of `test_planner_own_upload` and `test_planner_minute_groups`).
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

import pytest

from .conftest import expect
from .test_planner_minute_groups import _seed
from .test_planner_own_upload import _seed_ready_piece, _skip_without_fake_bucket

_LEAVE = "¿Salir sin programar?"
_TITLE_FOCUSED = "document.activeElement?.matches('.q-drawer .q-drawer-head h2') === true"
_FOCUS_IN_PANEL = """() => {
  const d = document.querySelector('.q-drawer[data-state=open]'), a = document.activeElement;
  return !!d && d.contains(a); }"""
#: Every control of `scope` under 44 px in either direction. A switch's drawing is small:
#: its whole row is the target, measured as the `label` around it.
_SMALL = """scope => [...document.querySelectorAll(
    ['button', 'a[href]', '.rt-TextFieldRoot', 'label'].map(s => scope + ' ' + s).join(','))]
  .filter(e => e.checkVisibility() && !e.matches('[role=switch]')
      && !e.closest('[aria-hidden=true]') && (e.tagName !== 'LABEL'
      || e.querySelector('[role=switch]')))
  .map(e => [e.getAttribute('aria-label') || e.innerText.trim() || e.className,
             Math.round(e.getBoundingClientRect().width),
             Math.round(e.getBoundingClientRect().height)])
  .filter(([, w, h]) => w < 44 || h < 44)"""
_NO_SIDEWAYS = """() => { const b = document.querySelector('.q-drawer .q-drawer-body');
  return b.scrollWidth <= b.clientWidth + 1; }"""


def _open(page, app_server: str) -> None:  # noqa: ANN001 — a Playwright Page
    """«Programar publicación» once the week's first read wrote its address (a read still
    in flight rewrites the address under the form), with the focus on the title."""
    page.goto(f"{app_server}/planner")
    expect(page).to_have_url(re.compile(r"semana="), timeout=60_000)
    page.wait_for_timeout(1_000)
    page.get_by_role("button", name="Programar publicación").first.click()
    expect(page.get_by_text("¿Qué vas a publicar?")).to_be_visible(timeout=60_000)
    page.wait_for_function(_TITLE_FOCUSED)


def _open_and_pick(page, app_server: str) -> None:  # noqa: ANN001 — a Playwright Page
    _open(page, app_server)
    page.locator(".q-drawer .q-tile-grid .q-tile").nth(1).click()
    expect(page.locator(".q-drawer .q-tile--selected")).to_have_count(1)


def _next(page) -> None:  # noqa: ANN001 — a Playwright Page
    page.locator(".q-drawer .q-drawer-foot").get_by_role("button", name="Siguiente").click()


def _step_is(page, n: int) -> None:  # noqa: ANN001 — a Playwright Page
    expect(page).to_have_url(re.compile(rf"flujo=programar&paso={n}\b"))


def _small(page, scope: str) -> list:  # noqa: ANN001 — a Playwright Page
    page.wait_for_timeout(500)  # the slide-in and the fold settle
    return page.evaluate(_SMALL, scope)


def test_closing_asks_only_when_there_is_something_to_lose(
    pre_fase_c_page,  # noqa: ANN001 — a Playwright Page with an Instagram account
    app_server: str,
) -> None:
    _skip_without_fake_bucket()
    page = pre_fase_c_page
    page.set_viewport_size({"width": 1280, "height": 900})
    _seed_ready_piece(page._qualify_e2e_tenant_id, page._qualify_e2e_user_id)
    drawer = page.get_by_role("dialog")
    question = page.get_by_role("alertdialog")

    _open(page, app_server)
    page.keyboard.press("Escape")
    expect(drawer).to_have_count(0)
    expect(question).to_have_count(0)

    _open_and_pick(page, app_server)
    page.keyboard.press("Escape")
    expect(question).to_contain_text(_LEAVE)
    expect(question.get_by_role("button", name="Seguir aquí")).to_be_focused()
    page.keyboard.press("Enter")
    expect(question).to_have_count(0)
    expect(page.locator(".q-drawer .q-tile--selected")).to_have_count(1)

    page.locator(".q-drawer").get_by_role("button", name="Cerrar").click()
    question.get_by_role("button", name="Salir sin programar").click()
    expect(drawer).to_have_count(0)
    expect(question).to_have_count(0)


def test_atras_on_a_phone_asks_and_keeps_the_step_and_the_address(
    pre_fase_c_page,  # noqa: ANN001 — a Playwright Page with an Instagram account
    app_server: str,
) -> None:
    _skip_without_fake_bucket()
    page = pre_fase_c_page
    page.set_viewport_size({"width": 360, "height": 780})
    _seed_ready_piece(page._qualify_e2e_tenant_id, page._qualify_e2e_user_id)
    question = page.get_by_role("alertdialog")

    _open_and_pick(page, app_server)
    _step_is(page, 1)
    _next(page)
    _step_is(page, 2)
    page.go_back()  # inside the flow: one step, no question
    _step_is(page, 1)
    expect(question).to_have_count(0)

    for _ in range(2):  # twice: one question each time, never two
        page.go_back()
        expect(question).to_contain_text(_LEAVE)
        _step_is(page, 1)
    page.wait_for_timeout(800)
    expect(question).to_have_count(1)
    question.get_by_role("button", name="Seguir aquí").click()
    expect(question).to_have_count(0)
    page.wait_for_function(_FOCUS_IN_PANEL)  # not left on <body>, behind the panel
    _step_is(page, 1)
    expect(page.locator(".q-drawer .q-tile--selected")).to_have_count(1)
    _next(page)  # the address still follows the form
    _step_is(page, 2)
    # a new step opens at its top, with the focus on the panel's title
    page.wait_for_function(_TITLE_FOCUSED)
    assert page.evaluate("document.querySelector('.q-drawer .q-drawer-body').scrollTop") == 0

    page.go_back()
    _step_is(page, 1)
    page.go_back()
    expect(question).to_contain_text(_LEAVE)
    _step_is(page, 1)  # it went forward again before the answer, as for a person reading
    question.get_by_role("button", name="Salir sin programar").click()
    expect(page.get_by_role("dialog")).to_have_count(0)
    expect(page).to_have_url(re.compile(r"/planner(?!.*flujo)"))


@pytest.mark.parametrize("width", [360, 1280])
def test_the_form_is_touch_sized_and_the_arrows_move_when_it_goes_out(
    pre_fase_c_page,  # noqa: ANN001 — a Playwright Page with an Instagram account
    app_server: str,
    width: int,
) -> None:
    _skip_without_fake_bucket()
    page = pre_fase_c_page
    page.set_viewport_size({"width": width, "height": 900})
    _seed_ready_piece(page._qualify_e2e_tenant_id, page._qualify_e2e_user_id)
    _open_and_pick(page, app_server)
    _next(page)
    page.wait_for_function(_TITLE_FOCUSED)  # the new step takes the focus first

    card = page.locator(".q-drawer .q-plan-card")
    later = card.get_by_role("radio", name="Elegir día y hora")
    now = card.get_by_role("radio", name="Ahora")
    later.focus()
    page.keyboard.press("ArrowRight")
    expect(now).to_be_focused()
    expect(now).to_have_attribute("aria-checked", "true")
    expect(later).to_have_attribute("tabindex", "-1")
    page.keyboard.press("ArrowLeft")
    expect(later).to_have_attribute("aria-checked", "true")
    boxes = [choice.bounding_box() for choice in (later, now)]
    assert boxes[0] and boxes[1] and boxes[0]["height"] == boxes[1]["height"], boxes

    card.get_by_role("button", name="Más opciones").click()
    card.get_by_role("switch", name="Repetir cada semana").click()
    expect(card.locator(".q-weekday").first).to_be_visible()
    assert _small(page, ".q-drawer .q-drawer-body") == []
    assert page.evaluate(_NO_SIDEWAYS)
    if width >= 640:
        assert _small(page, ".q-drawer .q-stepper-wrap") == []

    _next(page)
    edit = page.get_by_role("button", name=re.compile("^Editar "))
    remove = page.get_by_role("button", name=re.compile("^Quitar .* del plan$"))
    for button in (edit, remove):
        box = button.bounding_box()
        assert box and box["width"] >= 44 and box["height"] >= 44, box
    middles = page.evaluate(
        "() => [...document.querySelectorAll('.q-drawer .q-tl-badges .q-kind-chip,"
        " .q-drawer .q-tl-badges .q-dest-badge, .q-drawer .q-tl-badges .q-temp')]"
        ".map(e => { const r = e.getBoundingClientRect(); return r.y + r.height / 2; })"
    )
    assert len(middles) >= 2 and max(middles) - min(middles) <= 1.5, middles
    assert page.evaluate(_NO_SIDEWAYS)


@pytest.mark.parametrize("width", [360, 1280])
def test_the_keyboard_opens_a_list_row_and_the_panel_gives_the_focus_back(
    pre_fase_c_page,  # noqa: ANN001 — a Playwright Page with an Instagram account
    app_server: str,
    width: int,
) -> None:
    _skip_without_fake_bucket()
    page = pre_fase_c_page
    page.set_viewport_size({"width": width, "height": 900})
    when = datetime.now(UTC).replace(second=0, microsecond=0) - timedelta(minutes=30)
    _seed(page._qualify_e2e_tenant_id, page._qualify_e2e_user_id, [(when, "IMAGE")])
    page.goto(f"{app_server}/planner?vista=lista")
    row = page.locator(".q-plist-body:visible")
    expect(row).to_have_count(1, timeout=60_000)
    page.wait_for_timeout(1_500)  # the page's first reads redraw it
    if width >= 640:
        expect(page.locator(".q-view-toggle button").first).to_be_visible()
        assert _small(page, ".q-view-toggle") == []
    page.get_by_role("button", name="Filtros").first.click()
    expect(page.locator(".q-drawer .q-filters")).to_be_visible()
    assert _small(page, ".q-drawer .q-filters") == []
    page.keyboard.press("Escape")
    expect(page.get_by_role("dialog")).to_have_count(0)
    page.evaluate("document.activeElement.blur()")
    expect(row).to_have_accessible_name(re.compile(r"^Mural 1, .*\d:\d\d .*, Publicado"))

    for _ in range(80):
        page.keyboard.press("Tab")
        if row.evaluate("e => e === document.activeElement"):
            break
    expect(row).to_be_focused()
    page.keyboard.press("Enter")
    expect(page.get_by_role("dialog")).to_contain_text("Publicación que ya salió")
    page.wait_for_function(_TITLE_FOCUSED)
    assert _small(page, ".q-drawer .q-event-panel") == []
    page.keyboard.press("Escape")
    expect(page.get_by_role("dialog")).to_have_count(0)
    page.wait_for_timeout(2_000)  # past the card menu's own retries
    expect(row).to_be_focused()


def test_a_direct_opening_follows_the_form_in_the_address(
    pre_fase_c_page,  # noqa: ANN001 — a Playwright Page with an Instagram account
    app_server: str,
) -> None:
    """The first read writes `semana=` while the history lease is on its way: the address
    must be followed all the same, or «atrás» drops the plan without asking."""
    _skip_without_fake_bucket()
    page = pre_fase_c_page
    page.set_viewport_size({"width": 360, "height": 780})
    _seed_ready_piece(page._qualify_e2e_tenant_id, page._qualify_e2e_user_id)
    question = page.get_by_role("alertdialog")
    for opening in range(8):
        _open_and_pick(page, app_server)
        expect(page, f"opening {opening}").to_have_url(re.compile("flujo=programar"))
        page.go_back()
        expect(question).to_contain_text(_LEAVE)
        question.get_by_role("button", name="Salir sin programar").click()
        expect(page.get_by_role("dialog")).to_have_count(0)


def test_atras_after_swapping_the_publication_the_address_named_asks(
    pre_fase_c_page,  # noqa: ANN001 — a Playwright Page with an Instagram account
    app_server: str,
) -> None:
    _skip_without_fake_bucket()
    page = pre_fase_c_page
    page.set_viewport_size({"width": 360, "height": 780})
    tenant, user = page._qualify_e2e_tenant_id, page._qualify_e2e_user_id
    named = _seed_ready_piece(tenant, user)
    _seed_ready_piece(tenant, user)
    question = page.get_by_role("alertdialog")

    _open(page, app_server)
    # The entry names a publication, as «Elegir día y hora» leaves it. (Written here, not
    # opened directly: a direct `?post=` opening races the history lease and may close.)
    page.evaluate(
        "(id) => { const u = new URL(location.href); u.searchParams.set('post', id);"
        " history.replaceState(history.state, '', u); }",
        str(named),
    )
    tiles = page.locator(".q-drawer .q-tile-grid .q-tile")
    tiles.nth(2).click()  # the older piece of the two: the one the address names
    _next(page)
    _step_is(page, 2)
    page.locator(".q-drawer-foot").get_by_role("button", name="Atrás").click()
    _step_is(page, 1)
    assert f"post={named}" in page.url
    tiles.nth(2).click()  # the named one out, the other one in
    tiles.nth(1).click()
    expect(page.locator(".q-drawer .q-tile--selected")).to_have_count(1)
    _next(page)
    _step_is(page, 2)
    page.go_back()
    _step_is(page, 1)
    expect(page.get_by_role("dialog")).to_have_count(1)
    page.go_back()
    expect(question).to_contain_text(_LEAVE)
    _step_is(page, 1)
    question.get_by_role("button", name="Salir sin programar").click()
    expect(page.get_by_role("dialog")).to_have_count(0)


def test_the_event_panel_keeps_the_focus_and_its_tag_menu_fits_a_phone(
    pre_fase_c_page,  # noqa: ANN001 — a Playwright Page with an Instagram account
    app_server: str,
) -> None:
    _skip_without_fake_bucket()
    from Qualify.planner_provider import create_tag

    page = pre_fase_c_page
    page.set_viewport_size({"width": 360, "height": 780})
    tenant, user = page._qualify_e2e_tenant_id, page._qualify_e2e_user_id
    when = datetime.now(UTC).replace(second=0, microsecond=0) - timedelta(minutes=30)
    _seed(tenant, user, [(when, "IMAGE")])
    create_tag(tenant, "Campaña de octubre")
    page.goto(f"{app_server}/planner?vista=lista")
    row = page.locator(".q-plist-body:visible")
    expect(row).to_have_count(1, timeout=60_000)
    page.wait_for_timeout(1_500)
    row.click()
    panel = page.locator(".q-drawer .q-event-panel")
    add = panel.locator(".q-tag-add")
    add.click()
    item = page.get_by_role("menuitem", name="Campaña de octubre")
    menu = page.locator(".q-tag-menu")
    page.wait_for_timeout(500)
    box, menu_box = item.bounding_box(), menu.bounding_box()
    assert box and box["height"] >= 44, box
    assert menu_box and menu_box["x"] >= 0 and menu_box["x"] + menu_box["width"] <= 360, menu_box
    item.click()
    remove = panel.get_by_role("button", name="Quitar etiqueta Campaña de octubre")
    remove.click()
    expect(remove).to_have_count(0)
    expect(add).to_be_focused()
    add.click()  # no tags left over: the long line wraps inside the screen
    page.wait_for_timeout(500)
    menu_box = menu.bounding_box()
    assert menu_box and menu_box["x"] >= 0 and menu_box["x"] + menu_box["width"] <= 360, menu_box
