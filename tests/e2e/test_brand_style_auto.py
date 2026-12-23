"""m-25042552: the first round of style options starts by itself, in a browser: approving a
cutout in Galería says so, Tu marca shows it being prepared, and the options say when the logo
changed since. Needs `QUALIFY_BRAND_STYLE=on` (the harness's). With `QUALIFY_E2E_SHOTS=<dir>`
it also leaves a picture of each new message."""

from __future__ import annotations

import os
from pathlib import Path
from uuid import UUID

import pytest

from .conftest import OBJECTS_DIR, expect
from .style_fixtures import (
    _doors,
    brand_of,
    count_rounds,
    finish_round,
    give_material,
    picture_file,
    show_photos,
    visit,
)
from .test_brand_style_choice import _SIDEWAYS

_GIVEN = bool(os.environ.get("QUALIFY_E2E_BASE_URL"))
pytestmark = pytest.mark.skipif(
    _GIVEN and os.environ.get("QUALIFY_BRAND_STYLE", "").strip().lower() != "on",
    reason="the app given has no QUALIFY_BRAND_STYLE=on",
)

STARTED = (
    "Con esta foto estamos preparando opciones para tu marca. En unos dos minutos las ves en "
    "Inicio."
)
CHANGED = "Preparamos estas opciones con tu logo anterior. Tus imágenes saldrán con el nuevo."
PREPARING = "Estamos preparando tus opciones. Tarda unos dos minutos."
CHANGED_PREPARING = (
    "Las opciones que estamos preparando llevan tu logo anterior. "
    "Tus imágenes saldrán con el nuevo."
)
SAVED = "Logo guardado. Estamos preparando opciones para tu marca."


def _shot(page, name: str) -> None:  # noqa: ANN001
    if folder := os.environ.get("QUALIFY_E2E_SHOTS"):
        page.screenshot(path=str(Path(folder) / f"{name}-{page.viewport_size['width']}.png"))


def _cutout_to_review(tenant: UUID) -> UUID:
    """The product's photo with a cutout waiting for the owner; the photo's id."""
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import text

    with tenant_session(tenant) as session:
        media = session.execute(text("SELECT id FROM product_media LIMIT 1")).scalar_one()
    _doors(tenant)._cutout(brand_of(tenant), media, "ready")
    show_photos(tenant, OBJECTS_DIR)
    return media


def _other_logo(tenant: UUID) -> None:
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import text

    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE brand_kits SET logo_asset_key = :logo WHERE brand_id = :b"),
            {"logo": f"t/{tenant}/uploads/new-logo.png", "b": brand_of(tenant)},
        )


@pytest.mark.parametrize("width", [375, 1280])
def test_approving_a_cutout_starts_the_first_round(
    app_server: str, signed_up_page, width: int
) -> None:  # noqa: ANN001
    page, tenant = signed_up_page, signed_up_page._qualify_e2e_tenant_id
    page.set_viewport_size({"width": width, "height": 812})
    give_material(tenant)
    media = _cutout_to_review(tenant)
    assert count_rounds(tenant) == 0

    visit(page, f"{app_server}/catalog?recorte={media}")
    use = page.get_by_role("button", name="Usar foto sin fondo")
    expect(use).to_be_enabled(timeout=30_000)
    use.click()
    expect(page.get_by_text(STARTED)).to_be_visible(timeout=30_000)
    page.wait_for_timeout(800)  # the toast slides in
    _shot(page, "galeria-recorte-aprobado")
    assert count_rounds(tenant) == 1

    visit(page, app_server + "/brand/kit")
    expect(page.get_by_text(PREPARING)).to_be_visible(timeout=30_000)
    page.get_by_text(PREPARING).scroll_into_view_if_needed()
    _shot(page, "tu-marca-preparando")
    assert page.evaluate(_SIDEWAYS) <= 0

    _other_logo(tenant)
    visit(page, app_server + "/brand/kit/estilo")
    expect(page.get_by_text(CHANGED_PREPARING)).to_be_visible(timeout=30_000)
    _shot(page, "preparando-logo-cambiado")
    assert page.evaluate(_SIDEWAYS) <= 0

    finish_round(tenant, _open_round(tenant), OBJECTS_DIR, count=4)
    visit(page, app_server + "/brand/kit/estilo")
    expect(page.get_by_text(CHANGED)).to_be_visible(timeout=30_000)
    expect(page.get_by_text("Toca una para verla en grande.", exact=True)).to_be_visible()
    _shot(page, "opciones-logo-cambiado")
    assert page.evaluate(_SIDEWAYS) <= 0
    assert count_rounds(tenant) == 1


@pytest.mark.parametrize("width", [375, 1280])
def test_uploading_the_logo_starts_the_first_round(
    app_server: str, signed_up_page, width: int
) -> None:  # noqa: ANN001
    """Through «Tu marca»: the photo had its cutout already, the logo was what was missing."""
    page, tenant = signed_up_page, signed_up_page._qualify_e2e_tenant_id
    page.set_viewport_size({"width": width, "height": 812})
    give_material(tenant, reviewed=True)
    _no_logo(tenant)
    show_photos(tenant, OBJECTS_DIR)
    visit(page, app_server + "/brand/kit")
    page.get_by_role("button", name="Subir logo").first.click()
    logo = picture_file((800, 800), "logo.jpg")
    page.locator("#seccion-brandboard input[type=file]").first.set_input_files(logo)
    expect(page.locator("#seccion-brandboard img").first).to_be_visible(timeout=30_000)
    assert count_rounds(tenant) == 0
    page.locator("#seccion-brandboard").get_by_role("button", name="Guardar").click()
    expect(page.get_by_text(SAVED)).to_be_visible(timeout=30_000)
    page.wait_for_timeout(800)  # the toast slides in
    _shot(page, "tu-marca-logo-guardado")
    expect(page.get_by_text(PREPARING)).to_be_visible(timeout=30_000)
    page.get_by_text(PREPARING).scroll_into_view_if_needed()
    _shot(page, "tu-marca-logo-subido")
    assert count_rounds(tenant) == 1


def _no_logo(tenant: UUID) -> None:
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import text

    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE brand_kits SET logo_asset_key = NULL WHERE brand_id = :b"),
            {"b": brand_of(tenant)},
        )


def _open_round(tenant: UUID):  # noqa: ANN202
    from qualify_api.creative import brand_style_rounds as rounds

    repo = rounds.PostgresRoundRepository()
    with repo.on_brand(tenant, brand_of(tenant)) as tx:
        (found,) = tx.rounds
    return found
