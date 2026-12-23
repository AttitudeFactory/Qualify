"""m-25042557: «¿Cómo se vería tu marca?» in a browser — waiting, comparing on a phone, the
browser's «atrás», and choosing. The app runs with `QUALIFY_BRAND_STYLE=on` (the harness sets
it; an app given by `QUALIFY_E2E_BASE_URL` needs it, or the tests skip)."""

from __future__ import annotations

import os
import re

import pytest

from .conftest import OBJECTS_DIR, expect
from .style_fixtures import (
    ask_round,
    count_rounds,
    finish_round,
    give_material,
    show_photos,
    visit,
)

pytestmark = pytest.mark.skipif(
    bool(os.environ.get("QUALIFY_E2E_BASE_URL"))
    and os.environ.get("QUALIFY_BRAND_STYLE", "").strip().lower() != "on",
    reason="the app given has no QUALIFY_BRAND_STYLE=on",
)

ROUTE = "/brand/kit/estilo"
_SIDEWAYS = (
    "() => Math.max(document.documentElement.scrollWidth - innerWidth,"
    " ...[...document.querySelectorAll('main.q-panel, .q-drawer-body')]"
    ".map(e => e.scrollWidth - e.clientWidth))"
)


def _options(page):  # noqa: ANN001, ANN202
    return page.get_by_role("button", name="Ver en grande")


@pytest.mark.parametrize("width", [360, 375])
def test_the_owner_waits_compares_and_chooses(app_server: str, signed_up_page, width: int) -> None:  # noqa: ANN001
    page, tenant = signed_up_page, signed_up_page._qualify_e2e_tenant_id
    page.set_viewport_size({"width": width, "height": 780})
    give_material(tenant)
    asked = ask_round(tenant)
    visit(page, app_server + ROUTE)
    expect(page.get_by_text("Estamos preparando tus opciones")).to_be_visible()
    finish_round(tenant, asked, OBJECTS_DIR)

    expect(_options(page)).to_have_count(4, timeout=20_000)  # it reads again on its own
    expect(page.get_by_role("status").filter(has_text="están listas")).to_have_count(1)
    tops = [round(_options(page).nth(n).bounding_box()["y"]) for n in range(4)]
    assert tops[0] == tops[1] < tops[2] == tops[3]
    assert page.evaluate(_SIDEWAYS) <= 0
    page.wait_for_function(
        "() => [...document.querySelectorAll('main.q-panel img.q-thumb')]"
        ".filter(i => i.naturalWidth === 1080).length === 4"
    )

    _options(page).nth(1).click()
    expect(page.get_by_text("Opción 2 de 4")).to_be_visible()
    expect(page).to_have_url(re.compile("estilo="))  # added right after it is drawn
    assert page.evaluate(_SIDEWAYS) <= 0
    page.get_by_role("button", name="Siguiente").click()
    expect(page.get_by_role("heading", name="Crema suave")).to_be_focused()
    page.go_back()
    expect(page.locator(".q-drawer")).to_have_count(0)
    assert page.url.endswith(ROUTE)
    expect(_options(page).nth(2)).to_be_focused()

    _options(page).nth(2).click()
    page.get_by_role("button", name="Elegir este estilo").dblclick()
    expect(page.get_by_role("heading", name="Listo, este es tu estilo")).to_be_focused()
    page.get_by_role("button", name="Ir a Tu marca").click()
    expect(page.get_by_role("heading", name="El estilo de tu marca")).to_be_visible()
    page.get_by_role("link", name="Ver otras opciones").click()
    expect(_options(page)).to_have_count(4)
    _options(page).nth(0).click()
    page.get_by_role("button", name="Elegir este estilo").click()
    expect(page.get_by_role("alertdialog", name="¿Cambiar a este estilo?")).to_be_visible()


def test_a_tab_left_open_shows_the_options_there_are(app_server: str, signed_up_page) -> None:  # noqa: ANN001
    """Another tab asked for the round, and it finished: the tap here pays for nothing."""
    page, tenant = signed_up_page, signed_up_page._qualify_e2e_tenant_id
    page.set_viewport_size({"width": 375, "height": 780})
    give_material(tenant)
    show_photos(tenant, OBJECTS_DIR)
    visit(page, app_server + ROUTE)
    ask = page.get_by_role("button", name="Sí, preparar mis opciones")
    expect(ask).to_be_enabled()
    finish_round(tenant, ask_round(tenant), OBJECTS_DIR, count=3)
    ask.click()
    expect(_options(page)).to_have_count(3)
    expect(page.get_by_text("Esta vez te mostramos 3: la otra no quedó bien.")).to_be_visible()
    expect(page.get_by_role("heading", name="¿Cómo se vería tu marca?")).to_be_focused()
    assert count_rounds(tenant) == 1


def test_pictures_come_back_after_the_network_fails(app_server: str, signed_up_page) -> None:  # noqa: ANN001
    page, tenant = signed_up_page, signed_up_page._qualify_e2e_tenant_id
    page.set_viewport_size({"width": 375, "height": 780})
    give_material(tenant)
    finish_round(tenant, ask_round(tenant), OBJECTS_DIR)
    failed: set[str] = set()

    def drop(route) -> None:  # noqa: ANN001
        # each of the four, and the new address of two of them
        if len(failed) < 6 or route.request.url in failed:
            failed.add(route.request.url)
            route.abort()
        else:
            route.continue_()

    page.route("**/r2media/**", drop)
    visit(page, app_server + ROUTE)
    page.wait_for_function(
        "() => [...document.querySelectorAll('main.q-panel img.q-thumb')]"
        ".filter(i => i.naturalWidth === 1080).length === 4"
    )
    assert len(failed) == 6


def test_the_card_of_tu_marca_stops_below_the_header(app_server: str, signed_up_page) -> None:  # noqa: ANN001
    page, tenant = signed_up_page, signed_up_page._qualify_e2e_tenant_id
    page.set_viewport_size({"width": 375, "height": 560})
    give_material(tenant)
    ask_round(tenant)
    visit(page, app_server + "/brand/kit")
    title = page.get_by_role("heading", name="¿Cómo se vería tu marca?")
    expect(title).to_be_visible()
    page.evaluate("() => document.getElementById('opciones-estilo').scrollIntoView()")
    page.wait_for_timeout(600)
    header = page.locator(".q-page-head-bar").bounding_box()
    assert title.bounding_box()["y"] >= header["y"] + header["height"]
