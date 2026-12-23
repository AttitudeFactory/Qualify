"""m-25042560 in a browser at 375 px: Inicio's style message, «Entendido» and one of its
buttons. The app runs with `QUALIFY_BRAND_STYLE=on`. `QUALIFY_E2E_SHOTS=<dir>` saves
screenshots."""

from __future__ import annotations

import os
import re
from pathlib import Path
from uuid import UUID

import pytest
from qualify_api.creative.brand_kit_store import BrandKitStore
from qualify_shared.db.session import tenant_session

from .conftest import expect
from .style_fixtures import brand_of, complete_brand, give_material, visit
from .test_brand_style_choice import _SIDEWAYS
from .test_brand_style_ways_in import _create

pytestmark = pytest.mark.skipif(
    bool(os.environ.get("QUALIFY_E2E_BASE_URL"))
    and os.environ.get("QUALIFY_BRAND_STYLE", "").strip().lower() != "on",
    reason="the app given has no QUALIFY_BRAND_STYLE=on",
)

TITLE = "Tus imágenes nuevas, con el estilo de tu marca"
START = "Mira cómo se vería tu marca antes de crear."


def _has_created(tenant: UUID) -> None:
    """A publication already made, waiting for the owner."""
    from qualify_api.creative import models as creative

    with tenant_session(tenant) as session:
        brief = creative.ContentBrief(
            tenant_id=tenant,
            brand_id=brand_of(tenant),
            objective="sale",
            topic="Lanzamiento",
            platform="instagram",
            format="feed_4_5",
            intent="organic",
            content_type="promotion",
            image_route="template_only",
        )
        session.add(brief)
        session.flush()
        session.add(
            creative.ContentDraft(
                tenant_id=tenant,
                brief_id=brief.id,
                brand_id=brief.brand_id,
                status="drafting",
                pipeline_version="test",
            )
        )


def _shot(page, name: str) -> None:  # noqa: ANN001
    if where := os.environ.get("QUALIFY_E2E_SHOTS"):
        Path(where).mkdir(parents=True, exist_ok=True)
        for width in (375, 1280):
            page.set_viewport_size({"width": width, "height": 812})
            page.wait_for_timeout(500)
            page.screenshot(path=f"{where}/{name}-{width}.png", full_page=True)
        page.set_viewport_size({"width": 375, "height": 812})


def test_the_message_is_said_once(app_server: str, signed_up_page) -> None:  # noqa: ANN001
    page, tenant = signed_up_page, signed_up_page._qualify_e2e_tenant_id
    page.set_viewport_size({"width": 375, "height": 812})
    give_material(tenant)
    complete_brand(tenant, page._qualify_e2e_user_id, spoken=True)
    _has_created(tenant)
    visit(page, app_server + "/")
    title = page.get_by_role("heading", name=TITLE)
    expect(title).to_be_visible(timeout=30_000)
    for name in ("Ver cómo se vería", "Entendido"):
        assert page.get_by_role("button", name=name).bounding_box()["height"] >= 44
    expect(page.get_by_text("de estilo listas")).to_have_count(0)
    assert page.evaluate(_SIDEWAYS) <= 0
    _shot(page, "inicio-mensaje")
    page.get_by_role("button", name="Entendido").click()
    expect(title).to_have_count(0)
    expect(page.locator("main h2:focus")).to_have_count(1)
    visit(page, app_server + "/")
    expect(page.get_by_role("heading", name="Así te fue esta semana")).to_be_visible()
    expect(title).to_have_count(0)


def test_its_button_leads_to_what_is_missing(app_server: str, signed_up_page) -> None:  # noqa: ANN001
    page, tenant = signed_up_page, signed_up_page._qualify_e2e_tenant_id
    page.set_viewport_size({"width": 375, "height": 812})
    _has_created(tenant)
    visit(page, app_server + "/")
    expect(page.get_by_text("Para empezar, falta tu logo.")).to_be_visible(timeout=30_000)
    _shot(page, "inicio-sin-logo")
    page.get_by_role("button", name="Subir logo").click()
    expect(page).to_have_url(re.compile(r"/brand/kit\?"))
    visit(page, app_server + "/")  # m-25389777: the logo was never reached: still said
    expect(page.get_by_role("heading", name=TITLE)).to_be_visible(timeout=30_000)


def test_an_uncut_photo_is_never_asked_for_again(app_server: str, signed_up_page) -> None:  # noqa: ANN001
    page, tenant = signed_up_page, signed_up_page._qualify_e2e_tenant_id
    page.set_viewport_size({"width": 375, "height": 812})
    give_material(tenant)  # its product photo is not cut out
    complete_brand(tenant, page._qualify_e2e_user_id, spoken=True)
    _has_created(tenant)
    missing = page.get_by_text("Solo falta una foto")
    visit(page, app_server + "/")
    expect(page.get_by_role("heading", name=TITLE)).to_be_visible(timeout=30_000)
    expect(missing).to_have_count(0)
    page.get_by_role("button", name="Entendido").click()
    expect(page.get_by_role("heading", name=TITLE)).to_have_count(0)
    visit(page, app_server + "/brand/kit")
    expect(page.get_by_text(START)).to_be_visible(timeout=30_000)
    expect(missing).to_have_count(0)
    _shot(page, "tu-marca-foto-sin-recortar")
    _create(app_server, page)
    expect(page.get_by_role("link", name="Ver cómo se vería")).to_be_visible(timeout=15_000)
    expect(missing).to_have_count(0)
    _shot(page, "crear-foto-sin-recortar")


def _brand_finished(tenant: UUID, done: bool) -> None:
    BrandKitStore().set_document_key(
        tenant_id=tenant,
        brand_id=brand_of(tenant),
        document="connect",
        key="progress",
        value={"completed": done, "flow": "minimal"},
    )


def _log_in(app_server: str, context, email: str):  # noqa: ANN001, ANN202
    """A new tab: whether the brand is done is read at login."""
    page = context.new_page()
    page.set_default_timeout(30_000)
    page.set_viewport_size({"width": 375, "height": 812})
    page.goto(f"{app_server}/login")
    page.locator("#login-email").fill(email)
    page.locator("#login-password").fill("e2e-clave-segura")
    page.get_by_role("button", name="Entrar", exact=True).click()
    expect(page).not_to_have_url(re.compile(r"/login"), timeout=60_000)
    return page


def test_an_unfinished_brand_has_only_termina_tu_marca(
    app_server: str, signed_up_page, context
) -> None:  # noqa: ANN001
    tenant, email = signed_up_page._qualify_e2e_tenant_id, signed_up_page._qualify_e2e_email
    give_material(tenant)
    _has_created(tenant)
    _brand_finished(tenant, False)
    page = _log_in(app_server, context, email)
    visit(page, app_server + "/")
    expect(page.get_by_text("Termina tu marca")).to_be_visible(timeout=30_000)
    expect(page.get_by_role("heading", name=TITLE)).to_have_count(0)
    _shot(page, "inicio-marca-sin-terminar")
    _brand_finished(tenant, True)
    done = _log_in(app_server, context, email)
    visit(done, app_server + "/")
    expect(done.get_by_role("heading", name=TITLE)).to_be_visible(timeout=30_000)
    done.get_by_role("button", name="Ver cómo se vería").click()
    expect(done).to_have_url(re.compile(r"/brand/kit/estilo"))
    expect(done.get_by_role("heading", name="¿Se ve bien tu producto?")).to_be_visible()
    visit(done, app_server + "/")  # the styles were reached: closed for good
    expect(done.get_by_role("heading", name="Así te fue esta semana")).to_be_visible()
    expect(done.get_by_role("heading", name=TITLE)).to_have_count(0)
