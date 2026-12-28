"""m-25434921: the phone's «Más» menu is one press of the browser's «atrás».

«Atrás» closes it on the same screen; closed any other way it leaves no dead entry; a
loaded page shows it closed; Escape and Tab behave as in a dialog; and tapping one of its
links never leaves an entry behind, whichever arrives first — the server's «closed» or
the router's push. One business and one tab for the whole file: every test starts from
its own page load.
"""

from __future__ import annotations

import os
import re
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from .conftest import _open_business, expect

_SHOTS = os.environ.get("QUALIFY_E2E_SHOTS", "")
_OPEN = re.compile(r"\bq-mobile-open\b")
_PHONE = {"width": 360, "height": 740}


@pytest.fixture(scope="module")
def business_page(app_server: str, browser) -> Iterator:  # noqa: ANN001 — a Playwright Browser
    context = browser.new_context(viewport=_PHONE)
    yield _open_business(app_server, context, scopes=None)
    context.close()


@pytest.fixture()
def phone(app_server: str, business_page):  # noqa: ANN001, ANN201 — a Playwright Page
    """Inicio → Tu semana, both through the app's router, with the menu closed."""
    page = business_page
    page.set_viewport_size(_PHONE)
    _load(page, f"{app_server}/")
    _tap_bar(page, app_server, "/planner")
    return page


def _load(page, url: str) -> None:  # noqa: ANN001
    page.goto(url)
    _ready(page)


def _ready(page) -> None:  # noqa: ANN001
    """The page answers taps: `.q-panel` is there and the socket has sent the state."""
    expect(page.locator("main.q-panel h1").first).to_be_visible()
    page.wait_for_timeout(700)


def _url(app_server: str, route: str) -> re.Pattern[str]:
    return re.compile(re.escape(app_server + route) + r"(\?.*)?$")


def _tap_bar(page, app_server: str, route: str) -> None:  # noqa: ANN001
    page.locator(f'nav[aria-label="Accesos rápidos"] a[href="{route}"]').click()
    expect(page).to_have_url(_url(app_server, route))
    _ready(page)


def _menu(page):  # noqa: ANN001, ANN202
    return page.locator("#q-sidebar")


def _open(page) -> None:  # noqa: ANN001
    page.locator("#q-more").click()
    expect(_menu(page)).to_have_class(_OPEN)
    expect(page.locator("#q-more")).to_have_attribute("aria-expanded", "true")
    expect(page.locator("#q-sidebar .q-rail-close")).to_be_focused()


def _expect_closed(page) -> None:  # noqa: ANN001
    expect(_menu(page)).not_to_have_class(_OPEN)
    expect(page.locator(".q-nav-backdrop")).to_have_count(0)
    page.wait_for_timeout(300)  # our entry going back, when the menu closed by itself


def _count_pops(page) -> None:  # noqa: ANN001
    """What a listener added after the router's hears: the pops the app would answer."""
    page.evaluate(
        "() => { window.__pops = 0;"
        " window.addEventListener('popstate', () => { window.__pops++; }); }"
    )


def _expect_home(page, app_server: str) -> None:  # noqa: ANN001
    expect(page).to_have_url(_url(app_server, "/"))
    bar = page.locator('nav[aria-label="Accesos rápidos"]')
    expect(bar.locator('[aria-current="page"]')).to_have_attribute("href", "/")
    _expect_closed(page)


def test_back_closes_the_menu_and_stays(phone, app_server: str) -> None:  # noqa: ANN001
    _count_pops(phone)
    _open(phone)
    phone.go_back()
    _expect_closed(phone)
    expect(phone).to_have_url(_url(app_server, "/planner"))
    expect(phone.locator("#q-more")).to_be_focused()
    assert phone.evaluate("window.__pops") == 0  # nobody reloaded the screen
    phone.go_back()
    _expect_home(phone, app_server)


def _escape(page) -> None:  # noqa: ANN001
    page.keyboard.press("Escape")


def _cross(page) -> None:  # noqa: ANN001
    page.locator("#q-sidebar .q-rail-close").click()


def _outside(page) -> None:  # noqa: ANN001
    page.locator(".q-nav-backdrop").click(position={"x": 350, "y": 300})


def _more_again(page) -> None:  # noqa: ANN001
    # under the backdrop: a screen reader presses it, a finger does not reach it
    page.locator("#q-more").dispatch_event("click")


@pytest.mark.parametrize("close", [_escape, _cross, _outside, _more_again])
def test_closing_it_leaves_no_dead_entry(phone, app_server: str, close) -> None:  # noqa: ANN001
    _count_pops(phone)
    for _ in range(2):
        _open(phone)
        close(phone)
        _expect_closed(phone)
    if close in (_escape, _cross):
        expect(phone.locator("#q-more")).to_be_focused()
    assert phone.evaluate("window.__pops") == 0
    assert not phone.evaluate("!!history.state?.qMenu")
    phone.go_back()
    _expect_home(phone, app_server)


def test_forward_onto_the_closed_menu_does_nothing(phone, app_server: str) -> None:  # noqa: ANN001
    _open(phone)
    phone.go_back()
    _expect_closed(phone)
    phone.evaluate("history.forward()")
    phone.wait_for_timeout(500)
    _expect_closed(phone)
    expect(phone).to_have_url(_url(app_server, "/planner"))
    phone.go_back()
    _expect_home(phone, app_server)


def test_a_reload_shows_it_closed(phone, app_server: str) -> None:  # noqa: ANN001
    _open(phone)
    # Not even for a moment: every class the menu has from the first paint on.
    phone.add_init_script(
        "window.__sawOpen = false; new MutationObserver(() => {"
        " if (document.querySelector('.q-mobile-open')) window.__sawOpen = true;"
        "}).observe(document, {subtree: true, childList: true, attributes: true});"
    )
    phone.reload()
    _ready(phone)
    _expect_closed(phone)
    assert phone.evaluate("window.__sawOpen") is False
    # The first tap opens it again, and the reload left no dead entry.
    _open(phone)
    phone.go_back()
    _expect_closed(phone)
    expect(phone).to_have_url(_url(app_server, "/planner"))
    phone.go_back()
    _expect_home(phone, app_server)


def test_another_page_load_shows_it_closed(phone, app_server: str) -> None:  # noqa: ANN001
    _open(phone)
    _load(phone, f"{app_server}/drafts")
    _expect_closed(phone)


_FOCUS_INSIDE = "document.getElementById('q-sidebar').contains(document.activeElement)"


def test_tab_stays_inside(phone) -> None:  # noqa: ANN001
    _open(phone)
    phone.keyboard.press("Shift+Tab")  # from the first control to the last
    last = phone.locator("#q-sidebar").get_by_role("button", name="Salir", exact=True)
    expect(last).to_be_focused()
    phone.keyboard.press("Tab")
    assert phone.evaluate(_FOCUS_INSIDE)
    expect(last).not_to_be_focused()
    seen = set()
    for key, times in (("Tab", 30), ("Shift+Tab", 30)):
        for _ in range(times):
            phone.keyboard.press(key)
            assert phone.evaluate(_FOCUS_INSIDE), key
            seen.add(phone.evaluate("document.activeElement.textContent"))
    assert len(seen) > 10  # it walks the menu, not one control
    # a tap on the menu's own background drops the focus: Tab brings it back inside
    phone.evaluate("document.activeElement.blur()")
    phone.keyboard.press("Tab")
    assert phone.evaluate(_FOCUS_INSIDE)
    phone.keyboard.press("Escape")
    _expect_closed(phone)


def _tap_link(page, app_server: str, route: str) -> None:  # noqa: ANN001
    _menu(page).locator(f'a[href="{route}"]').click()
    expect(page).to_have_url(_url(app_server, route), timeout=60_000)
    _expect_closed(page)


def test_a_link_navigates_and_one_back_returns(phone, app_server: str) -> None:  # noqa: ANN001
    _open(phone)
    _tap_link(phone, app_server, "/brand/kit")
    _ready(phone)
    phone.go_back()
    expect(phone).to_have_url(_url(app_server, "/planner"))
    _expect_closed(phone)
    expect(phone.locator('nav[aria-label="Accesos rápidos"] [aria-current="page"]')).to_have_text(
        "Tu semana"
    )
    phone.go_back()
    _expect_home(phone, app_server)


# Every change of (address, menu open), in the order the page went through them.
_TRACE = """() => {
  window.__trace = [];
  setInterval(() => {
    const now = location.pathname.replace(/\\/$/, '') + ' ' +
      document.getElementById('q-sidebar')?.dataset.mobileOpen;
    if (window.__trace.at(-1) !== now) window.__trace.push(now);
  }, 5);
}"""


def test_a_link_when_the_server_answers_late(phone, app_server: str) -> None:  # noqa: ANN001
    """The router's push first, the server's «closed» 1 s later."""
    late = {"on": False}

    def relay(socket) -> None:  # noqa: ANN001 — a Playwright WebSocketRoute
        server = socket.connect_to_server()

        def answer(message: str | bytes) -> None:
            if late["on"]:
                late["on"] = False  # one wait holds everything that follows it
                time.sleep(1)
            socket.send(message)

        server.on_message(answer)

    phone.route_web_socket(re.compile("_event"), relay)
    _load(phone, f"{app_server}/")
    _tap_bar(phone, app_server, "/planner")
    _open(phone)
    phone.evaluate(_TRACE)
    late["on"] = True
    _tap_link(phone, app_server, "/aprobados")
    assert "/aprobados true" in phone.evaluate("window.__trace")  # that order, really
    _expect_two_backs_home(phone, app_server)


def test_a_link_when_the_page_loads_late(phone, app_server: str) -> None:  # noqa: ANN001
    """The server's «closed» first, the router's push (its page's code) 1 s later."""

    def late(route) -> None:  # noqa: ANN001 — a Playwright Route
        time.sleep(1)
        route.continue_()

    phone.route(re.compile(r"/app/routes/.*connections"), late)
    _open(phone)
    phone.evaluate(_TRACE)
    _tap_link(phone, app_server, "/connections")
    assert "/planner false" in phone.evaluate("window.__trace")
    _expect_two_backs_home(phone, app_server)


def _expect_two_backs_home(page, app_server: str) -> None:  # noqa: ANN001
    page.wait_for_timeout(500)
    page.go_back()
    expect(page).to_have_url(_url(app_server, "/planner"))
    _expect_closed(page)
    page.go_back()
    _expect_home(page, app_server)


def test_the_link_of_the_same_page(phone, app_server: str) -> None:  # noqa: ANN001
    _open(phone)
    _tap_link(phone, app_server, "/planner")
    phone.go_back()
    _expect_home(phone, app_server)


def test_a_step_flow_does_not_answer_the_menus_back(phone, app_server: str) -> None:  # noqa: ANN001
    """Crear writes `?paso=` and answers «atrás» with its previous step. Its own foot takes
    the bar's place on a phone, so «Más» is pressed from script there."""
    page = phone
    _tap_bar_to_create(page, app_server)
    page.evaluate(
        "() => { const u = new URL(location.href); u.searchParams.set('paso', '2');"
        " history.pushState({...history.state, qPrevPaso: '1'}, '', u); }"
    )
    _count_pops(page)
    address = page.url
    for close in (lambda: page.go_back(), lambda: page.keyboard.press("Escape")):
        page.locator("#q-more").dispatch_event("click")
        expect(_menu(page)).to_have_class(_OPEN)
        page.wait_for_timeout(300)
        close()
        _expect_closed(page)
        assert page.url == address
    assert page.evaluate("window.__pops") == 0
    # …and the flow's own «atrás» still is the flow's.
    page.go_back()
    page.wait_for_timeout(300)
    assert page.evaluate("window.__pops") == 1
    assert "paso=2" not in page.url


def _tap_bar_to_create(page, app_server: str) -> None:  # noqa: ANN001
    page.locator('nav[aria-label="Accesos rápidos"] a[href="/create"]').click()
    expect(page).to_have_url(_url(app_server, "/create"))
    _ready(page)
    page.wait_for_timeout(1_000)


def test_over_the_open_suggestions_each_back_closes_one(phone, app_server: str) -> None:  # noqa: ANN001
    """«Sugerencias» has its own entry under the menu's: one «atrás» for each."""
    sheet = phone.locator("#q-assist")
    phone.locator(".q-assist-peek").click()
    expect(sheet).to_have_attribute("data-sheet", "true")
    phone.wait_for_timeout(300)
    _count_pops(phone)
    _open(phone)
    phone.go_back()
    _expect_closed(phone)
    expect(sheet).to_have_attribute("data-sheet", "true")
    _open(phone)
    _escape(phone)
    _expect_closed(phone)
    expect(sheet).to_have_attribute("data-sheet", "true")
    phone.go_back()
    expect(sheet).to_have_attribute("data-sheet", "false")
    expect(phone).to_have_url(_url(app_server, "/planner"))
    assert phone.evaluate("window.__pops") == 0
    phone.go_back()
    _expect_home(phone, app_server)


def test_a_desktop_is_untouched(phone, app_server: str) -> None:  # noqa: ANN001
    page = phone
    page.set_viewport_size({"width": 1280, "height": 800})
    _load(page, f"{app_server}/")
    before = page.evaluate("history.length")
    page.keyboard.press("Escape")
    page.locator("#q-zen-toggle").focus()
    page.keyboard.press("Shift+Tab")
    page.keyboard.press("Shift+Tab")
    assert not page.evaluate(_FOCUS_INSIDE)  # no trap in the sidebar
    _menu(page).locator('a[href="/planner"]').click()
    expect(page).to_have_url(_url(app_server, "/planner"))
    assert page.evaluate("history.length") == before + 1
    page.go_back()
    expect(page).to_have_url(_url(app_server, "/"))


def test_turning_the_phone_closes_it(phone, app_server: str) -> None:  # noqa: ANN001
    """Above 640 px there is no menu to close: its entry must not eat an «atrás»."""
    _open(phone)
    phone.set_viewport_size({"width": 740, "height": 360})
    _expect_closed(phone)
    phone.go_back()
    expect(phone).to_have_url(_url(app_server, "/"))


def test_shots(phone, app_server: str) -> None:  # noqa: ANN001
    if not _SHOTS:
        pytest.skip("QUALIFY_E2E_SHOTS is not set")
    Path(_SHOTS).mkdir(parents=True, exist_ok=True)
    prefix = os.environ.get("QUALIFY_E2E_SHOTS_PREFIX", "")

    def shot(name: str) -> None:
        phone.wait_for_timeout(500)
        phone.screenshot(path=str(Path(_SHOTS) / f"{prefix}{name}.png"))

    for theme in ("light", "dark"):
        phone.emulate_media(color_scheme=theme)
        phone.evaluate(f"localStorage.setItem('theme', '{theme}')")
        phone.set_viewport_size(_PHONE)
        _load(phone, f"{app_server}/")
        shot(f"360-{theme}-cerrado")
        _open(phone)
        shot(f"360-{theme}-abierto")
        _cross(phone)
        _expect_closed(phone)
        phone.set_viewport_size({"width": 1280, "height": 800})
        shot(f"1280-{theme}")
