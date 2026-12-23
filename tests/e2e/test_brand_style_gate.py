"""m-25195547 «Antes de crear, elige cómo se verá tu marca» in a browser: the two moments, the
way to choosing and back, and «Variaciones». The app runs with `QUALIFY_BRAND_STYLE=on`.
`QUALIFY_E2E_SHOTS=<dir>` saves screenshots."""

from __future__ import annotations

import os
import re
from pathlib import Path
from uuid import UUID

import pytest
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from .conftest import OBJECTS_DIR, expect
from .style_fixtures import (
    ask_round,
    complete_brand,
    finish_round,
    give_material,
    visit,
)
from .test_brand_style_choice import _SIDEWAYS
from .test_brand_style_ways_in import _create

pytestmark = pytest.mark.skipif(
    bool(os.environ.get("QUALIFY_E2E_BASE_URL"))
    and os.environ.get("QUALIFY_BRAND_STYLE", "").strip().lower() != "on",
    reason="the app given has no QUALIFY_BRAND_STYLE=on",
)

_WIDTHS = pytest.mark.parametrize("width", [375, 1280])
TITLE = "Antes de crear, elige cómo se verá tu marca"
CHOOSE = "Elegir mi estilo"
IDEA = "La hamburguesa doble de los viernes"


def _shot(page, name: str, width: int) -> None:  # noqa: ANN001
    if where := os.environ.get("QUALIFY_E2E_SHOTS"):
        Path(where).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=f"{where}/{name}-{width}.png", full_page=True)


def _drafts(tenant: UUID) -> int:
    with tenant_session(tenant) as session:
        return session.execute(text("SELECT count(*) FROM content_drafts")).scalar_one()


def _product(tenant: UUID) -> tuple[str, str]:
    with tenant_session(tenant) as session:
        row = session.execute(text("SELECT id, name FROM brand_products LIMIT 1")).one()
    return str(row.id), row.name


def _summary(page) -> str:  # noqa: ANN001
    """What «Revisa y crea» says."""
    _settled(page)
    return " ".join(page.locator("#q-cr-view").inner_text().split())


def _block(page):  # noqa: ANN001, ANN202
    return page.locator("#q-style-gate")


def _set_up(page, *, options: int) -> object:  # noqa: ANN001
    tenant = page._qualify_e2e_tenant_id
    give_material(tenant)
    complete_brand(tenant, page._qualify_e2e_user_id, spoken=True)
    asked = ask_round(tenant)
    if options:
        finish_round(tenant, asked, OBJECTS_DIR, count=options)
    return asked


def _choose(page) -> None:  # noqa: ANN001
    page.get_by_role("button", name=re.compile("Ver en grande: Neón morado")).click()
    page.get_by_role("button", name="Elegir este estilo").click()
    expect(page.get_by_role("heading", name="Listo, este es tu estilo")).to_be_visible()


@_WIDTHS
def test_picking_an_image_shows_the_block_and_a_script_stays_free(
    app_server: str, signed_up_page, width: int
) -> None:  # noqa: ANN001
    page = signed_up_page
    page.set_viewport_size({"width": width, "height": 812})
    _set_up(page, options=4)
    _create(app_server, page)
    expect(_block(page).get_by_role("heading", name=TITLE)).to_be_visible(timeout=20_000)
    expect(page.get_by_text("Ya tienes 4 opciones listas.")).to_be_visible()
    expect(page.get_by_role("button", name="Siguiente")).to_have_count(0)
    for name in (CHOOSE, "Hacer un video o un guion"):
        assert _block(page).get_by_role("button", name=name).bounding_box()["height"] >= 44
    assert page.evaluate(_SIDEWAYS) <= 0
    _shot(page, "crear-bloqueo", width)
    _block(page).get_by_role("button", name="Hacer un video o un guion").click()
    script = page.get_by_text("Guion para grabar", exact=True).locator("visible=true").last
    expect(script).to_be_in_viewport()
    _shot(page, "crear-opciones-tras-bloqueo", width)
    script.click()
    expect(_block(page)).to_have_count(0)
    expect(page.get_by_role("button", name="Siguiente")).to_be_visible()


@_WIDTHS
def test_options_ready_while_writing_block_on_crear_and_the_way_back_keeps_everything(
    app_server: str, signed_up_page, width: int
) -> None:  # noqa: ANN001
    page, tenant = signed_up_page, signed_up_page._qualify_e2e_tenant_id
    page.set_viewport_size({"width": width, "height": 812})
    asked = _set_up(page, options=0)
    product_id, product = _product(tenant)
    _create(app_server, page)  # «Imagen», which Crear remembers
    visit(page, app_server + f"/create?producto={product_id}")
    expect(page.locator(".q-cr-product-row-name")).to_have_text(product, timeout=30_000)
    expect(page).to_have_url(re.compile("paso=1"))  # the page has finished entering
    _settled(page)
    next_step = page.get_by_role("button", name="Siguiente")
    create = page.get_by_role("button", name="Crear", exact=True)
    next_step.click()
    expect(page.get_by_text("Paso 2 de")).to_be_visible()
    field = page.locator("#q-context-field")
    field.fill(IDEA)
    page.evaluate("document.activeElement.blur()")  # the foot hides while writing
    for step in range(3, 6):
        if create.count():
            break
        next_step.click()
        expect(page.get_by_text(f"Paso {step} de")).to_be_visible()
    finish_round(tenant, asked, OBJECTS_DIR, count=4)
    expect(_block(page)).to_have_count(0)  # nothing moves while they write
    drafts = _drafts(tenant)
    written = _summary(page)
    assert product in written and "1 foto" in written, written  # the product, with its photo
    _shot(page, "crear-ultimo-paso", width)
    create.click()
    expect(_block(page).get_by_role("heading", name=TITLE)).to_be_focused(timeout=20_000)
    expect(page.get_by_text("Conservamos lo que llevas.")).to_be_visible()
    _shot(page, "crear-bloqueo-al-crear", width)
    _block(page).get_by_role("button", name=CHOOSE).click()
    expect(page).to_have_url(re.compile(r"/brand/kit/estilo\?volver="))
    _choose(page)
    if width < 700:  # the usual way; the other width takes the head's «‹ volver»
        page.get_by_role("button", name="Seguir con tu publicación").click()
    else:
        page.get_by_role("link", name=re.compile("Volver")).or_(
            page.get_by_role("button", name=re.compile("Volver"))
        ).first.click()
    expect(page).to_have_url(re.compile(r"/create"))
    expect(create).to_be_visible(timeout=20_000)
    expect(_block(page)).to_have_count(0)
    assert _drafts(tenant) == drafts == 0  # nothing created on its own
    _shot(page, "crear-de-vuelta", width)
    expect(page.locator("#q-cr-view")).to_contain_text(IDEA)
    assert _summary(page) == written  # product, photos and text, as they were


@_WIDTHS
def test_variations_shows_the_same_block(app_server: str, signed_up_page, width: int) -> None:  # noqa: ANN001
    page = signed_up_page
    page.set_viewport_size({"width": width, "height": 812})
    _set_up(page, options=1)
    visit(page, app_server + "/create?modo=variaciones")
    expect(_block(page).get_by_role("heading", name=TITLE)).to_be_visible(timeout=30_000)
    expect(page.get_by_text("Ya tienes una opción lista.")).to_be_visible()
    assert page.evaluate(_SIDEWAYS) <= 0
    _shot(page, "variaciones-bloqueo", width)
    _block(page).get_by_role("button", name=CHOOSE).click()
    expect(page).to_have_url(re.compile("modo%3Dvariaciones"))


def _settled(page) -> None:  # noqa: ANN001
    """Until nothing on the page has moved for a few frames."""
    page.wait_for_function(
        "() => new Promise((done) => { let last = '', same = 0; const tick = () => {"
        " const now = JSON.stringify([...document.querySelectorAll('button, a.rt-Button')]"
        ".map((e) => e.getBoundingClientRect())); same = now === last ? same + 1 : 0;"
        " last = now; same > 20 ? done(true) : requestAnimationFrame(tick); }; tick(); })"
    )


def _fits(page) -> tuple[float, float]:  # noqa: ANN001
    """Without scrolling: the bottom of «Elegir mi estilo» and the top of what sits under it."""
    button = _block(page).get_by_role("button", name=CHOOSE)
    expect(button).to_be_visible(timeout=20_000)
    _settled(page)
    bottom = button.bounding_box()
    under = page.evaluate(
        "() => Math.min(innerHeight, ...[...document.querySelectorAll("
        "'.q-step-foot, .q-tabbar, .q-bottom-bar, nav')].map(e => e.getBoundingClientRect())"
        ".filter(r => r.height > 0 && r.height < 300 && r.top > innerHeight / 2).map(r => r.top),"
        # the panel cuts its content above the footer
        " ...[...document.querySelectorAll('main.q-panel')].map(e => e.getBoundingClientRect())"
        ".filter(r => r.height > 0).map(r => r.bottom))"
    )
    return bottom["y"] + bottom["height"], under


_PHONES = pytest.mark.parametrize("size", [(375, 812), (360, 640)])


@_PHONES
def test_choosing_fits_on_a_phone_without_scrolling(
    app_server: str, signed_up_page, size: tuple[int, int]
) -> None:  # noqa: ANN001
    page, width = signed_up_page, size[0]
    page.set_viewport_size({"width": width, "height": size[1]})
    _set_up(page, options=4)
    measured: dict[str, tuple[float, float]] = {}
    for name, kind in (("imagen", "Imagen"), ("carrusel", "Carrusel")):
        _create(app_server, page, kind)
        measured[name] = _fits(page)
        _shot(page, f"crear-bloqueo-{name}-alto{size[1]}", width)
    visit(page, app_server + "/create?modo=variaciones")
    measured["variaciones"] = _fits(page)
    _shot(page, f"variaciones-bloqueo-alto{size[1]}", width)
    print("FITS", size, measured)
    assert all(bottom <= top for bottom, top in measured.values()), measured


@_PHONES
def test_choosing_fits_with_something_written(
    app_server: str, signed_up_page, size: tuple[int, int]
) -> None:  # noqa: ANN001
    page, tenant = signed_up_page, signed_up_page._qualify_e2e_tenant_id
    width = size[0]
    page.set_viewport_size({"width": width, "height": size[1]})
    asked = _set_up(page, options=0)
    _create(app_server, page)
    page.get_by_role("button", name="Siguiente").click()
    expect(page.get_by_text("Paso 2 de")).to_be_visible()
    page.locator("#q-context-field").fill(IDEA)
    page.evaluate("document.activeElement.blur()")
    expect(page.get_by_role("button", name="Siguiente")).to_be_visible()
    finish_round(tenant, asked, OBJECTS_DIR, count=4)
    _create(app_server, page, "")  # «Imagen» is remembered
    expect(page.get_by_text("Conservamos lo que llevas.")).to_be_attached(timeout=20_000)
    measured = _fits(page)
    print("FITS", size, {"con texto": measured})
    _shot(page, f"crear-bloqueo-con-texto-alto{size[1]}", width)
    assert measured[0] <= measured[1], measured


@_WIDTHS
def test_the_buttons_of_the_notices_are_a_finger_tall(
    app_server: str, signed_up_page, width: int
) -> None:  # noqa: ANN001
    page = signed_up_page
    page.set_viewport_size({"width": width, "height": 812})
    _create(app_server, page)
    complete = page._qualify_e2e_user_id
    notices = [("Completar mi marca", "Completa tu marca", None)]
    notices.append(("Preparar mi voz", "su voz", "Guion para grabar"))
    for name, said, kind in notices:
        if kind:
            complete_brand(page._qualify_e2e_tenant_id, complete, spoken=False)
            _create(app_server, page, kind)
        button = page.get_by_role("link", name=name).or_(page.get_by_role("button", name=name))
        button = button.locator("visible=true").first
        expect(button).to_be_visible(timeout=15_000)
        _settled(page)
        assert button.bounding_box()["height"] >= 44
        if width < 700:
            words = page.get_by_text(said).locator("visible=true").first.bounding_box()
            assert button.bounding_box()["y"] >= words["y"] + words["height"]
        _shot(page, f"crear-aviso-{'voz' if kind else 'marca'}", width)
