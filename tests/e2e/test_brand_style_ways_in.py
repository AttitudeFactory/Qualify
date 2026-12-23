"""m-25042557: the ways in to «¿Cómo se vería tu marca?» — the notice in Crear, the card in
Inicio and the message when the options are ready —, in a browser. Two kinds of app: with
`QUALIFY_BRAND_STYLE=on` (the harness's), and, for the last test, with it off:

    QUALIFY_BRAND_STYLE=off QUALIFY_E2E_BASE_URL=<that app> pytest <this file>
"""

from __future__ import annotations

import os
import re

import pytest

from .conftest import OBJECTS_DIR, expect
from .style_fixtures import (
    ask_round,
    complete_brand,
    finish_round,
    give_material,
    visit,
)
from .test_brand_style_choice import _SIDEWAYS

_GIVEN = bool(os.environ.get("QUALIFY_E2E_BASE_URL"))
_ON = not _GIVEN or os.environ.get("QUALIFY_BRAND_STYLE", "").strip().lower() == "on"
with_style = pytest.mark.skipif(not _ON, reason="the app given has no QUALIFY_BRAND_STYLE=on")
_WIDTHS = pytest.mark.parametrize("width", [375, 1280])

BLOCKED = "Antes de crear, elige cómo se verá tu marca"
READY = "Elige cómo se verá tu marca antes de crear."
NO_PHOTO = "Solo falta una foto de un producto para mostrarte cómo se vería tu marca."
NO_BRAND = "Completa tu marca (colores, logo y forma de hablar) para que todo salga con tu estilo."
NO_VOICE = "Tu marca todavía no tiene su voz: lo que crees sonará genérico."
PREPARING = "Estamos preparando opciones para tu marca. Puedes seguir creando."
TOAST = "Tus opciones de estilo están listas."
NOTICE = "#aviso-estilo"


def _blocked(page) -> None:  # noqa: ANN001
    """The options are ready and none is chosen: the block, and no notice above it."""
    expect(page.get_by_role("heading", name=BLOCKED)).to_be_visible(timeout=15_000)
    for other in (READY, NO_BRAND, NO_PHOTO, NO_VOICE, PREPARING):
        expect(page.get_by_text(other, exact=True)).to_have_count(0)
    assert page.evaluate(_SIDEWAYS) <= 0


_HIDDEN = """() => [...document.querySelector('#q-cr-view').children]
    .filter((e) => getComputedStyle(e).display === 'none').length"""


def _create(app_server: str, page, kind: str = "Imagen") -> None:  # noqa: ANN001
    """`kind` empty: the one of the last visit, which Crear remembers."""
    sound = page.get_by_role("button", name="Ahora no")  # comes up over the head, when it wants
    page.add_locator_handler(sound, lambda: sound.click())
    visit(page, app_server + "/create")
    # attached, not visible: the style block hides the product row on a phone (m-25195547)
    expect(page.get_by_text("Sin producto").first).to_be_attached(timeout=30_000)
    if kind:
        _kind(page, kind)


def _kind(page, kind: str) -> None:  # noqa: ANN001
    if page.viewport_size["width"] < 700:
        page.get_by_text("Cambiar", exact=True).first.click()
    page.locator("main.q-panel").get_by_text(kind, exact=True).locator("visible=true").last.click()


def _only(page, text: str) -> None:  # noqa: ANN001
    """Of every notice Crear may show, just this one."""
    expect(page.get_by_text(text, exact=True)).to_be_visible(timeout=15_000)
    for other in {READY, NO_BRAND, NO_PHOTO, NO_VOICE, PREPARING} - {text}:
        expect(page.get_by_text(other, exact=True)).to_have_count(0)
    assert page.evaluate(_SIDEWAYS) <= 0


@with_style
@_WIDTHS
def test_crear_shows_one_notice_at_a_time(app_server: str, signed_up_page, width: int) -> None:  # noqa: ANN001
    page, tenant = signed_up_page, signed_up_page._qualify_e2e_tenant_id
    user = signed_up_page._qualify_e2e_user_id
    page.set_viewport_size({"width": width, "height": 812})
    _create(app_server, page)
    _only(page, NO_BRAND)  # the logo is missing too: it says so already
    _kind(page, "Guion para grabar")
    _only(page, NO_BRAND)
    give_material(tenant, product=False)
    complete_brand(tenant, user, spoken=False)
    _create(app_server, page)
    _only(page, NO_PHOTO)
    _kind(page, "Guion para grabar")
    _only(page, NO_VOICE)
    give_material(tenant)
    asked = ask_round(tenant)
    _create(app_server, page)
    _only(page, NO_VOICE)
    complete_brand(tenant, user, spoken=True)
    _create(app_server, page, "")
    _only(page, PREPARING)
    finish_round(tenant, asked, OBJECTS_DIR, count=4)
    complete_brand(tenant, user, complete=False, spoken=False)  # and still, choosing is first
    _create(app_server, page, "")  # an image waits for the choice: the block, no notice
    _blocked(page)


@with_style
@_WIDTHS
def test_the_notice_of_crear_never_stops_creating(
    app_server: str, signed_up_page, width: int
) -> None:  # noqa: ANN001
    page, tenant = signed_up_page, signed_up_page._qualify_e2e_tenant_id
    page.set_viewport_size({"width": width, "height": 812})
    give_material(tenant, product=False)
    complete_brand(tenant, page._qualify_e2e_user_id, spoken=True)
    _create(app_server, page)
    expect(page.get_by_text("Solo falta una foto de un producto")).to_be_visible()
    assert page.evaluate(_SIDEWAYS) <= 0
    # with it on screen, creating goes on; on the next step it is out of the way
    page.get_by_role("button", name="Siguiente").click()
    expect(page.get_by_text("Paso 2 de")).to_be_visible()
    expect(page.locator(NOTICE)).to_have_count(0)
    page.get_by_role("button", name="Atrás").click()
    page.locator(NOTICE).get_by_role("link", name="Elegir foto").click()
    expect(page.get_by_role("heading", name="Muéstranos un producto")).to_be_visible()
    page.get_by_role("link", name="Volver a tu publicación").click()
    expect(page).to_have_url(re.compile(r"/create"))
    expect(page.locator(NOTICE)).to_be_visible()
    _kind(page, "Guion para grabar")
    expect(page.locator(NOTICE)).to_have_count(0)


@with_style
@_WIDTHS
def test_the_options_are_announced_where_the_owner_is(
    app_server: str, signed_up_page, width: int
) -> None:  # noqa: ANN001
    page, tenant = signed_up_page, signed_up_page._qualify_e2e_tenant_id
    page.set_viewport_size({"width": width, "height": 812})
    give_material(tenant)
    complete_brand(tenant, page._qualify_e2e_user_id, spoken=True)
    asked = ask_round(tenant)
    _create(app_server, page)
    expect(page.get_by_text(PREPARING)).to_be_visible()
    expect(page.locator(NOTICE).get_by_role("link")).to_have_count(0)
    page.locator(".q-step-head").get_by_text("Inicio").click()
    expect(page.get_by_role("heading", name="Inicio")).to_be_visible()
    expect(page.get_by_text("de estilo")).to_have_count(0)
    finish_round(tenant, asked, OBJECTS_DIR, count=4)
    expect(page.get_by_text(TOAST)).to_be_visible(timeout=30_000)
    visit(page, app_server + "/")
    card = page.get_by_role("link", name="4 opciones de estilo listas para elegir")
    expect(card).to_be_visible()
    assert page.evaluate(_SIDEWAYS) <= 0
    _create(app_server, page, "")  # m-25195547: the block takes the notice's place
    _blocked(page)
    visit(page, app_server + "/")
    card.click()
    expect(page.get_by_role("link", name="Inicio", exact=True).last).to_be_visible()
    page.get_by_role("button", name=re.compile("Ver en grande: Neón morado")).click()
    page.get_by_role("button", name="Elegir este estilo").click()
    expect(page.get_by_role("heading", name="Listo, este es tu estilo")).to_be_visible()
    # chosen: neither of them comes back
    visit(page, app_server + "/")
    expect(page.get_by_role("heading", name="Para tu primera publicación")).to_be_visible()
    expect(page.get_by_text("de estilo")).to_have_count(0)
    _create(app_server, page, "")
    page.wait_for_timeout(2_000)
    expect(page.locator(NOTICE)).to_have_count(0)


@pytest.mark.skipif(_ON, reason="for an app with QUALIFY_BRAND_STYLE off")
@_WIDTHS
def test_with_the_switch_off_crear_and_inicio_are_as_before(
    app_server: str, signed_up_page, width: int
) -> None:  # noqa: ANN001
    """With everything there: a logo, a product and four options. The two notices Crear had are
    both there, one below the other, and nothing at all is added to the page."""
    page, tenant = signed_up_page, signed_up_page._qualify_e2e_tenant_id
    page.set_viewport_size({"width": width, "height": 812})
    give_material(tenant)
    finish_round(tenant, ask_round(tenant), OBJECTS_DIR, count=4)
    visit(page, app_server + "/")
    expect(page.get_by_role("heading", name="Para tu primera publicación")).to_be_visible()
    expect(page.get_by_text("de estilo")).to_have_count(0)
    _create(app_server, page)
    page.wait_for_timeout(2_500)
    expect(page.locator(NOTICE)).to_have_count(0)
    brand, voice = (page.get_by_text(text, exact=True) for text in (NO_BRAND, NO_VOICE))
    expect(brand).to_be_visible()
    expect(voice).to_be_visible()
    assert brand.bounding_box()["y"] < voice.bounding_box()["y"]
    # the notices and the form, and no hidden box among them
    blocks = "() => [...document.querySelector('#q-cr-view').children].map((e) => e.role ?? '')"
    assert page.evaluate(blocks)[:2] == ["status", "status"]
    assert page.evaluate(_HIDDEN) == 0
    # m-25195547: nothing of Crear steps aside with the switch off
    expect(page.get_by_text("Sin producto").locator("visible=true").first).to_be_visible()
    suggests = page.get_by_text(re.compile("Qualify te sugiere|Sugerencias"))
    expect(suggests.locator("visible=true").first).to_be_visible()
    visit(page, app_server + "/brand/kit/estilo")
    expect(page).to_have_url(re.compile(r"/brand/kit$"))
    expect(page.locator("#opciones-estilo")).to_have_count(0)
