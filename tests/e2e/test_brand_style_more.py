"""Asking for more styles, in a browser on a phone: the earlier options once no more can be asked
for (m-25389264), and a brand whose style was loaded by hand (m-25389267)."""

from __future__ import annotations

import re

import pytest

from .conftest import OBJECTS_DIR, expect
from .style_fixtures import (
    ask_round,
    complete_brand,
    count_rounds,
    finish_round,
    give_material,
    load_style,
    show_photos,
    visit,
)
from .test_brand_style_choice import _SIDEWAYS, ROUTE, _options
from .test_brand_style_choice import pytestmark as _with_style
from .test_brand_style_ways_in import NOTICE, TOAST, _create

pytestmark = _with_style
PHONE = {"width": 375, "height": 812}
STILL = "Tu estilo de ahora sigue en uso hasta que elijas otra."


def test_the_earlier_options_come_back_without_rounds(app_server: str, signed_up_page) -> None:  # noqa: ANN001
    page, tenant = signed_up_page, signed_up_page._qualify_e2e_tenant_id
    page.set_viewport_size(PHONE)
    give_material(tenant)
    for _ in range(2):
        finish_round(tenant, ask_round(tenant), OBJECTS_DIR)
    visit(page, app_server + ROUTE)
    expect(_options(page)).to_have_count(4)
    fold = page.get_by_role("button", name="Ver las anteriores")
    expect(fold).to_have_count(0)  # one more can be asked for
    finish_round(tenant, ask_round(tenant), OBJECTS_DIR)

    visit(page, app_server + ROUTE)
    expect(fold).to_have_text("Ver las anteriores (8)")
    expect(fold).to_have_attribute("aria-expanded", "false")
    assert fold.bounding_box()["height"] >= 44
    expect(page.get_by_text("Puedes elegir cualquiera, también de las anteriores")).to_be_visible()
    fold.click()
    earlier = page.get_by_role("list", name="Ver las anteriores").get_by_role("listitem")
    expect(earlier).to_have_count(8)
    page.wait_for_timeout(500)  # it opens
    tops = [round(earlier.nth(n).bounding_box()["y"]) for n in range(3)]
    assert tops[0] == tops[1] < tops[2]
    assert page.evaluate(_SIDEWAYS) <= 0

    heart = earlier.nth(2).get_by_role("button", name="Me gusta")
    assert min(heart.bounding_box()["width"], heart.bounding_box()["height"]) >= 44
    where = earlier.nth(2).get_by_role("button").first.get_attribute("id")
    heart.click()
    expect(heart).to_have_attribute("aria-pressed", "true")
    expect(earlier.nth(2).get_by_role("button").first).to_have_attribute("id", where)
    expect(earlier).to_have_count(8)

    earlier.nth(6).get_by_role("button").first.click()
    expect(page.get_by_text("Opción 7 de 8")).to_be_visible()
    expect(page).to_have_url(re.compile("estilo="))
    page.get_by_role("button", name="Siguiente").click()
    expect(page.get_by_text("Opción 8 de 8")).to_be_visible()
    expect(page.get_by_role("button", name="Siguiente")).to_be_disabled()
    page.get_by_role("button", name="Elegir este estilo").click()
    expect(page.get_by_role("heading", name="Listo, este es tu estilo")).to_be_focused()

    visit(page, app_server + ROUTE)
    expect(page.get_by_role("heading", name="Las que te gustaron")).to_be_visible()
    expect(fold).to_have_text("Ver las anteriores (7)")
    expect(page.get_by_role("heading", name="Las más nuevas", exact=True)).to_be_visible()
    # the one in use is folded: the page says it all the same
    expect(page.get_by_text(STILL)).to_be_visible()
    fold.click()
    expect(earlier.last.get_by_text("En uso")).to_be_visible()


@pytest.mark.parametrize("width", [375])
def test_a_loaded_style_asks_for_options_and_comes_back(
    app_server: str,
    signed_up_page,  # noqa: ANN001
    width: int,
) -> None:
    page, tenant = signed_up_page, signed_up_page._qualify_e2e_tenant_id
    page.set_viewport_size({**PHONE, "width": width})
    give_material(tenant)
    show_photos(tenant, OBJECTS_DIR)
    complete_brand(tenant, page._qualify_e2e_user_id, spoken=True)
    loaded = load_style(tenant)
    visit(page, app_server + "/brand/kit")
    page.get_by_role("link", name="Ver otras opciones").click()
    expect(page.get_by_role("heading", name="Tu marca ya tiene su estilo")).to_be_visible()
    prepare = page.get_by_role("button", name="Preparar otras opciones")
    assert prepare.bounding_box()["height"] >= 44 and page.evaluate(_SIDEWAYS) <= 0
    prepare.click()
    expect(page.locator("main.q-panel h1")).to_have_text("¿Se ve bien tu producto?")
    expect(page).to_have_url(re.compile("paso=1"))
    page.go_back()
    expect(prepare).to_be_visible()
    assert count_rounds(tenant) == 0
    prepare.click()
    yes = page.get_by_role("button", name="Sí, preparar mis opciones")
    expect(yes).to_be_enabled()
    yes.click()
    expect(
        page.get_by_text("las encuentras aquí. Tu estilo de ahora sigue en uso.")
    ).to_be_visible()
    expect(page).not_to_have_url(re.compile("paso="))
    assert count_rounds(tenant) == 1

    # «Crear» says nothing of it, not even when they are ready; the next page does
    _create(app_server, page)
    finish_round(tenant, ask_round(tenant), OBJECTS_DIR)  # `ask_round`: the one there is
    page.wait_for_timeout(13_000)
    expect(page.get_by_text(TOAST)).to_have_count(0)
    expect(page.locator(NOTICE)).to_have_count(0)
    page.locator(".q-step-head").get_by_text("Inicio").click()
    expect(page.get_by_text(f"{TOAST} Míralas en Tu marca.")).to_be_visible(timeout=20_000)
    expect(page.get_by_text("de estilo listas para elegir")).to_have_count(0)

    visit(page, app_server + ROUTE)
    expect(_options(page)).to_have_count(4)
    expect(page.get_by_text(STILL)).to_be_visible()
    expect(page.get_by_role("heading", name="Las más nuevas")).to_have_count(0)
    _options(page).first.click()
    page.get_by_role("button", name="Elegir este estilo").click()
    dialog = page.get_by_role("alertdialog", name="¿Cambiar a este estilo?")
    dialog.get_by_role("button", name="Cambiar a este estilo").click()
    expect(page.get_by_role("heading", name="Listo, este es tu estilo")).to_be_visible()
    # loaded whole: from inside the app, a second visit to «Tu marca» may never stop loading
    visit(page, app_server + "/brand/kit")
    page.get_by_role("button", name=re.compile(f"Volver a este estilo: {loaded}")).click()
    page.get_by_role("alertdialog").get_by_role("button", name="Volver a este estilo").click()
    expect(page.get_by_text(f"Listo, tus imágenes nuevas saldrán con «{loaded}».")).to_be_visible()
    page.get_by_role("link", name="Ver otras opciones").click()
    expect(_options(page)).to_have_count(4)
    expect(page.get_by_text("Tu marca ya tiene su estilo")).to_have_count(0)
    assert count_rounds(tenant) == 1
