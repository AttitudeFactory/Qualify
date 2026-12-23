"""m-25042557: what «¿Cómo se vería tu marca?» asks for before the first round, in a browser —
yes to a photo of the catalogue, or a picked one with its product. The app needs
`QUALIFY_BRAND_STYLE=on` (see `test_brand_style_choice.py`)."""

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
    own_photo,
    picture_file,
    saved,
    show_photos,
    visit,
)
from .test_brand_style_choice import _SIDEWAYS, ROUTE

pytestmark = pytest.mark.skipif(
    bool(os.environ.get("QUALIFY_E2E_BASE_URL"))
    and os.environ.get("QUALIFY_BRAND_STYLE", "").strip().lower() != "on",
    reason="the app given has no QUALIFY_BRAND_STYLE=on",
)

WAITING = "Estamos preparando tus opciones"
_WIDTHS = pytest.mark.parametrize("width", [375, 1280])


def _open(app_server: str, page, width: int, **material) -> object:  # noqa: ANN001, ANN003
    tenant = page._qualify_e2e_tenant_id
    page.set_viewport_size({"width": width, "height": 812})
    give_material(tenant, **material)
    show_photos(tenant, OBJECTS_DIR)
    visit(page, app_server + ROUTE)
    return tenant


def _title(page, name: str) -> None:  # noqa: ANN001
    expect(page.get_by_role("heading", name=name)).to_be_visible()
    assert page.evaluate(_SIDEWAYS) <= 0


@_WIDTHS
def test_yes_to_the_photo_of_the_catalogue(app_server: str, signed_up_page, width: int) -> None:  # noqa: ANN001
    page = signed_up_page
    page.route("**/r2media/**", lambda _route: None)  # never answered
    tenant = _open(app_server, page, width)
    _title(page, "¿Se ve bien tu producto?")
    expect(page.get_by_text("Arepa de queso")).to_be_visible()
    yes = page.get_by_role("button", name="Sí, preparar mis opciones")
    expect(yes).to_be_disabled()  # its photo is not there yet
    expect(page.get_by_text("Paso ")).to_have_count(0)
    page.unroute_all(behavior="ignoreErrors")
    visit(page, page.url)
    expect(yes).to_be_enabled()
    yes.dblclick()
    expect(page.get_by_text(WAITING)).to_be_visible()
    assert count_rounds(tenant) == 1 and saved(tenant, "product_media_cutouts") == 0


#: what the owner reads before saying yes, against the foot, and the foot's side margins
_ABOVE = """() => {
    const box = (e) => e.getBoundingClientRect();
    const foot = document.querySelector('.q-step-foot');
    const body = document.querySelector('.q-step-body');
    const yes = box(foot.querySelector('.q-step-primary'));
    const pictures = [...body.querySelectorAll('img')];
    return {
        foot: box(foot).top,
        head: box(document.querySelector('.q-step-head')).bottom,
        points: [...body.querySelectorAll('li')].map((e) => box(e).bottom),
        pictures: pictures.map((e) => [box(e).top, box(e).bottom, getComputedStyle(e).objectFit]),
        margins: [yes.left - box(foot).left, box(foot).right - yes.right],
    };
}"""


@pytest.mark.parametrize("cut", [False, True], ids=["one photo", "two images"])
def test_what_to_check_is_read_above_the_button(app_server: str, signed_up_page, cut: bool) -> None:  # noqa: ANN001
    page = signed_up_page
    tenant = _open(app_server, page, 375)
    if cut:
        show_photos(tenant, OBJECTS_DIR, cut=True)
        visit(page, page.url)
    expect(page.get_by_role("button", name="Sí, preparar mis opciones")).to_be_enabled()
    for width, height, points in ((375, 812, 3), (360, 640, 1)):
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(400)
        at = page.evaluate(_ABOVE)
        assert len(at["points"]) == 3 and at["points"][points - 1] <= at["foot"]
        assert len(at["pictures"]) == (2 if cut else 1)
        for top, bottom, fit in at["pictures"]:
            assert at["head"] <= top and bottom <= at["foot"]
            assert fit == "contain" and bottom - top >= 100
        assert abs(at["margins"][0] - at["margins"][1]) <= 1
        assert page.evaluate(_SIDEWAYS) <= 0


def test_a_photo_cut_out_meanwhile_is_shown_before_it_is_used(
    app_server: str, signed_up_page
) -> None:  # noqa: ANN001
    page = signed_up_page
    tenant = _open(app_server, page, 375)
    yes = page.get_by_role("button", name="Sí, preparar mis opciones")
    expect(yes).to_be_enabled()
    show_photos(tenant, OBJECTS_DIR, cut=True)  # approved in another tab
    yes.click()
    expect(page.get_by_text("Esta foto cambió. Mírala de nuevo antes de seguir.")).to_be_visible()
    expect(page.get_by_text("Sin fondo", exact=True)).to_be_visible()
    assert count_rounds(tenant) == 0 and page.evaluate(_SIDEWAYS) <= 0
    for width, height, points in ((375, 812, 3), (360, 640, 1)):
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(400)
        at = page.evaluate(_ABOVE)  # the notice, both images and what to check in them
        assert at["points"][points - 1] <= at["foot"]
        assert all(bottom - top >= 100 for top, bottom, _fit in at["pictures"])
    page.evaluate("() => document.querySelector('main.q-panel').scrollTo(0, 1e6)")
    page.wait_for_timeout(300)
    at = page.evaluate(_ABOVE)  # on the lowest phone the last check is one scroll away
    assert at["head"] < at["points"][-1] <= at["foot"]
    expect(yes).to_be_enabled()
    yes.click()
    expect(page.get_by_text(WAITING)).to_be_visible()
    assert count_rounds(tenant) == 1


@_WIDTHS
def test_another_photo_is_always_in_view(app_server: str, signed_up_page, width: int) -> None:  # noqa: ANN001
    """On a phone it takes the place of «Seguir después» in the foot; «‹ Tu marca» leaves."""
    page = signed_up_page
    tenant = _open(app_server, page, width)
    phone = width == 375
    for name in ("Usar otra foto", "Elegir otra"):
        button = page.get_by_role("button", name=name)  # only the one that is seen
        expect(button).to_have_count(1)
        assert button.evaluate("e => !!e.closest('.q-step-foot')") is phone
        expect(page.get_by_role("button", name="Seguir después")).to_have_count(0 if phone else 1)
        expect(page.get_by_role("link", name="Tu marca").first).to_be_visible()
        button.click()
        _title(page, "Muéstranos un producto")
        page.locator("main.q-panel input[type=file]").set_input_files(picture_file((1200, 1600)))
    page.locator("main.q-panel").get_by_role("link", name="Tu marca").click()
    expect(page).to_have_url(re.compile(r"/brand/kit$"))
    assert count_rounds(tenant) == 0


@_WIDTHS
def test_a_photo_of_the_gallery_is_seen_before_it_is_used(
    app_server: str, signed_up_page, width: int
) -> None:  # noqa: ANN001
    page = signed_up_page
    tenant = _open(app_server, page, width)
    own_photo(tenant, OBJECTS_DIR)
    own_photo(tenant, OBJECTS_DIR, size=(1080, 400))  # too small: not offered
    other = page.get_by_role("button", name="Usar otra foto")
    kept = page.get_by_role("button", name="Elegir una que ya subiste")
    other.click()
    kept.click()
    panel = page.get_by_role("dialog", name="Tu Galería")
    expect(panel.get_by_role("checkbox")).to_have_count(2)
    assert page.evaluate(_SIDEWAYS) <= 0
    page.keyboard.press("Escape")
    expect(panel).to_have_count(0)
    expect(kept).to_be_focused()
    kept.click()
    panel.get_by_role("checkbox", name="Foto de Arepa de queso").click()
    _title(page, "¿Se ve bien tu producto?")  # the catalogue's, as a round would use it
    expect(page.get_by_role("button", name="Sí, preparar mis opciones")).to_be_enabled()
    other.click()
    kept.click()
    panel.get_by_role("checkbox", name="Foto de tu negocio").click()
    use = page.get_by_role("button", name="Usar esta foto")
    expect(use).to_be_enabled()
    expect(page.get_by_alt_text("Tu foto")).to_be_visible()
    assert saved(tenant, "product_media") == 1 and count_rounds(tenant) == 0
    use.click()
    _title(page, "¿Qué producto es?")
    page.get_by_label("Nombre").fill("Arepa reina")
    page.get_by_label("Nombre").blur()  # on a phone the foot waits for the keyboard
    page.get_by_role("button", name="Preparar mis opciones").click()
    expect(page.get_by_text(WAITING)).to_be_visible()
    assert saved(tenant, "product_media") == 2 and count_rounds(tenant) == 1


@_WIDTHS
def test_a_picked_photo_its_product_and_one_round(
    app_server: str, signed_up_page, width: int
) -> None:  # noqa: ANN001
    page = signed_up_page
    tenant = _open(app_server, page, width, product=False)
    _title(page, "Muéstranos un producto")
    expect(page.get_by_text("Paso 1 de 2")).to_be_visible()
    picker = page.locator("main.q-panel input[type=file]")
    picker.set_input_files(picture_file((500, 500)))
    expect(page.get_by_text("Esta foto es muy pequeña")).to_be_visible()
    assert saved(tenant, "brand_products") == count_rounds(tenant) == 0

    picker.set_input_files(picture_file((1200, 1600)))
    use = page.get_by_role("button", name="Usar esta foto")
    expect(use).to_be_enabled()
    use.click()
    _title(page, "¿Qué producto es?")
    expect(page.get_by_role("heading", name="¿Qué producto es?")).to_be_focused()
    expect(page.get_by_text("Paso 2 de 2")).to_be_visible()
    page.get_by_label("Nombre").fill("Shawarma mixto")
    page.go_back()
    expect(use).to_be_visible()
    use.click()

    visit(page, page.url)  # the same step, with what was written
    expect(page.get_by_label("Nombre")).to_have_value("Shawarma mixto")
    page.get_by_role("button", name="Seguir después").click()
    page.wait_for_url(app_server + "/")
    assert saved(tenant, "brand_products") == 0
    visit(page, app_server + ROUTE)
    page.get_by_label("Precio (opcional)").fill("18.000")
    page.get_by_label("Precio (opcional)").blur()  # on a phone the foot waits for the keyboard
    page.get_by_role("button", name="Preparar mis opciones").dblclick()
    expect(page.get_by_text(WAITING)).to_be_visible()
    expect(page).not_to_have_url(re.compile("paso="))
    assert saved(tenant, "brand_products") == saved(tenant, "product_media") == 1
    assert count_rounds(tenant) == 1 and saved(tenant, "product_media_cutouts") == 0


@_WIDTHS
def test_forward_never_takes_another_photo_to_its_product(
    app_server: str, signed_up_page, width: int
) -> None:  # noqa: ANN001
    page = signed_up_page
    tenant = _open(app_server, page, width, product=False)
    _title(page, "Muéstranos un producto")
    picker = page.locator("main.q-panel input[type=file]")
    picker.set_input_files(picture_file((1200, 1600)))
    use = page.get_by_role("button", name="Usar esta foto")
    expect(use).to_be_enabled()
    use.click()
    page.get_by_label("Nombre").fill("Shawarma mixto")
    page.get_by_label("Nombre").blur()
    page.get_by_role("button", name="Atrás", exact=True).click()
    page.get_by_role("button", name="Elegir otra").click()
    picker.set_input_files(picture_file((1600, 1200)))
    expect(use).to_be_enabled()
    page.go_forward()
    page.wait_for_url("**paso=1")
    _title(page, "¿Se ve bien tu producto?")
    expect(page.get_by_role("button", name="Preparar mis opciones")).to_have_count(0)
    use.click()  # its own yes
    _title(page, "¿Qué producto es?")
    expect(page.get_by_label("Nombre")).to_have_value("Shawarma mixto")
    assert saved(tenant, "brand_products") == count_rounds(tenant) == 0


@_WIDTHS
@pytest.mark.parametrize("options", [False, True], ids=["none yet", "with options"])
def test_a_retry_asks_again_about_a_photo_that_changed(
    app_server: str, signed_up_page, width: int, options: bool
) -> None:  # noqa: ANN001
    page = signed_up_page
    tenant = page._qualify_e2e_tenant_id
    page.set_viewport_size({"width": width, "height": 812})
    give_material(tenant)
    finish_round(tenant, ask_round(tenant), OBJECTS_DIR, count=4 if options else 0)
    show_photos(tenant, OBJECTS_DIR, cut=True)  # approved since
    visit(page, app_server + ROUTE)
    if options:
        page.get_by_role("button", name="Preparar otras opciones").click()
        page.get_by_role("button", name="Preparar otras", exact=True).click()
    else:
        page.get_by_role("button", name="Intentar de nuevo").click()
    _title(page, "¿Se ve bien tu producto?")
    expect(page.get_by_role("heading", name="¿Se ve bien tu producto?")).to_be_focused()
    expect(page.get_by_text("Esta foto cambió. Mírala de nuevo antes de seguir.")).to_be_visible()
    expect(
        page.get_by_text("Usaremos las dos para mostrarte cómo se vería tu marca.")
    ).to_be_visible()
    assert count_rounds(tenant) == 1
    if options:
        page.go_back()
        expect(page.get_by_role("button", name="Preparar otras opciones")).to_be_visible()
        page.go_forward()
        page.get_by_role("button", name="Preparar otras opciones").click()
        page.get_by_role("button", name="Preparar otras", exact=True).click()
    yes = page.get_by_role("button", name="Sí, preparar mis opciones")
    expect(yes).to_be_enabled()
    yes.click()
    waiting = "Estamos preparando otras opciones" if options else WAITING
    expect(page.get_by_text(waiting)).to_be_visible()
    expect(page).not_to_have_url(re.compile("paso="))
    assert count_rounds(tenant) == 2
