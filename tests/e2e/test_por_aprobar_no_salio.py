"""m-25437694: «No salió» in «Por aprobar», in a real browser, at 360 px and on a computer,
light and dark. Run: `just e2e tests/e2e/test_por_aprobar_no_salio.py`.

Two failed publications are written straight to the business: a recent one (in the list, with
«Ver qué pasó») and one that failed 8 days ago (folded apart). No paid call."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from .conftest import expect

_VIEWPORTS = {
    "telefono": {"width": 360, "height": 800},
    "computador": {"width": 1280, "height": 900},
}


def _failed(tenant_id: uuid.UUID, title: str, age: timedelta) -> None:
    from qualify_api.creative import models as orm
    from qualify_api.tenancy.models import Brand
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import select

    with tenant_session(tenant_id) as session:
        brand_id = session.scalar(select(Brand.id).order_by(Brand.created_at))
        brief = orm.ContentBrief(
            tenant_id=tenant_id,
            brand_id=brand_id,
            objective="sale",
            topic=title,
            platform="instagram",
            format="feed_4_5",
            intent="organic",
            content_type="promotion",
            image_route="template_only",
        )
        session.add(brief)
        session.flush()
        session.add(
            orm.ContentDraft(
                tenant_id=tenant_id,
                brief_id=brief.id,
                brand_id=brand_id,
                status="failed",
                failure_reason="provider_error",
                category="galeria",
                pipeline_version="v1",
                updated_at=datetime.now(UTC) - age,
            )
        )


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("device", list(_VIEWPORTS))
def test_a_failed_publication_says_no_salio(
    signed_up_page,  # noqa: ANN001 — a Playwright Page
    app_server: str,
    device: str,
    scheme: str,
) -> None:
    page = signed_up_page
    page.set_viewport_size(_VIEWPORTS[device])
    page.emulate_media(color_scheme=scheme)
    tenant_id = page._qualify_e2e_tenant_id
    _failed(tenant_id, "Arepa de queso", timedelta(hours=1))
    _failed(tenant_id, "Jugo de mora", timedelta(days=8))

    page.goto(f"{app_server}/drafts?estado=no-salio")
    # at 360 px `tab_strip` hides the segmented control and shows a select instead
    if device == "telefono":
        tabs = page.locator("#gallery-view-tabs")
        expect(tabs).to_contain_text("Publicaciones (1)", timeout=60_000)
    else:
        tab = page.get_by_role("radio", name="Publicaciones (1)")
        expect(tab).to_be_visible(timeout=60_000)
    expect(page.get_by_role("link", name="Ver qué pasó")).to_have_count(1)
    expect(page.get_by_text("¡Al día!")).to_have_count(0)
    for name in ("Aprobar", "Elegir día y hora", "Descartar"):
        expect(page.get_by_role("button", name=name, exact=True)).to_have_count(0)
    page.get_by_text("No salieron antes (1)").click()
    expect(page.get_by_text("Jugo de mora").first).to_be_visible()
    width = page.evaluate("document.documentElement.scrollWidth")
    assert width <= _VIEWPORTS[device]["width"], width

    page.get_by_role("link", name="Ver qué pasó").first.click()
    expect(page).to_have_url(re.compile(r"/drafts/[0-9a-f-]{36}"), timeout=60_000)
    expect(page.get_by_text("No salió", exact=True).first).to_be_visible()
