"""m-25437694: «No salió» in «Por aprobar», in a real browser, at 360 px and on a computer,
light and dark. Run: `just e2e tests/e2e/test_por_aprobar_no_salio.py`.

The publications are written straight to the business, no paid call. `QUALIFY_E2E_SHOTS=<dir>`
saves a capture of every state, in both themes."""

from __future__ import annotations

import os
import re
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from .conftest import expect

_VIEWPORTS = {
    "telefono": {"width": 360, "height": 800},
    "computador": {"width": 1280, "height": 900},
}
_SHOTS = os.environ.get("QUALIFY_E2E_SHOTS", "")
_HOUR, _OLD = timedelta(hours=1), timedelta(days=8)


def _piece(
    tenant_id: uuid.UUID,
    title: str,
    *,
    status: str = "failed",
    reason: str | None = "provider_error",
    age: timedelta = _HOUR,
) -> None:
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
                status=status,
                failure_reason=reason if status == "failed" else None,
                category="galeria",
                pipeline_version="v1",
                updated_at=datetime.now(UTC) - age,
            )
        )


def _pending_sticker(tenant_id: uuid.UUID) -> None:
    from qualify_api.tenancy.models import Brand
    from qualify_api.whatsapp.models import BrandSeasonalMedia
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import select

    with tenant_session(tenant_id) as session:
        brand_id = session.scalar(select(Brand.id).order_by(Brand.created_at))
        session.add(
            BrandSeasonalMedia(
                tenant_id=tenant_id,
                brand_id=brand_id,
                season_key="navidad",
                season_label="Navidad",
                kind="sticker",
                recipe="logo-frame",
                source_kind="logo",
                source_ref="logo",
                status="pending",
                pipeline_version="seasonal-v1",
            )
        )


def _shoot(page, name: str) -> None:  # noqa: ANN001 — a Playwright Page
    """Both themes of what is on screen, after checking nothing runs off it sideways."""
    width = page.evaluate("document.documentElement.scrollWidth")
    assert width <= page.viewport_size["width"], f"{name}: {width}"
    if not _SHOTS:
        return
    Path(_SHOTS).mkdir(parents=True, exist_ok=True)
    for scheme in ("light", "dark"):
        page.evaluate(
            """scheme => {
                const root = document.documentElement;
                root.classList.remove('light', 'dark');
                root.classList.add(scheme);
                document.querySelectorAll('.radix-themes').forEach(el => {
                    el.classList.remove('light', 'dark');
                    el.classList.add(scheme);
                });
            }""",
            scheme,
        )
        page.wait_for_timeout(700)
        size = page.viewport_size
        page.screenshot(path=str(Path(_SHOTS) / f"{name}-{size['width']}-{scheme}.png"))
        # the app scrolls inside its own frame, so a tall window is how to see it whole
        page.set_viewport_size({"width": size["width"], "height": 2200})
        page.wait_for_timeout(700)
        page.screenshot(path=str(Path(_SHOTS) / f"{name}-{size['width']}-{scheme}-entera.png"))
        page.set_viewport_size(size)


def _expect_posts_tab(page, count: int) -> None:  # noqa: ANN001
    # at 360 px `tab_strip` hides the segmented control and shows a select instead
    text = f"Publicaciones ({count})" if count else "Publicaciones"
    if page.viewport_size["width"] < 600:
        tabs = page.locator("#gallery-view-tabs")
        # exact: the bare word must not match the one with a number
        expect(tabs).to_have_text(text, timeout=60_000)
    else:
        tab = page.get_by_role("radio", name=text, exact=True)
        expect(tab).to_be_checked(timeout=60_000)


def _expect_menu_number(page, number: str) -> None:  # noqa: ANN001
    link = page.locator('a[href="/drafts"]:visible').first
    if page.viewport_size["width"] >= 600:
        expect(link).to_contain_text(number, timeout=60_000)
        return
    # on a phone «Por aprobar» lives in «Más»
    page.get_by_role("button", name=re.compile("^Más")).last.click()
    expect(link).to_contain_text(number, timeout=60_000)
    page.keyboard.press("Escape")
    expect(link).to_have_count(0)


def _chip(page, word: str):  # noqa: ANN001, ANN202
    return page.get_by_role("button", name=re.compile(f"^{word}"))


@pytest.fixture(params=list(_VIEWPORTS))
def business(signed_up_page, request):  # noqa: ANN001, ANN201
    signed_up_page.set_viewport_size(_VIEWPORTS[request.param])
    return signed_up_page, signed_up_page._qualify_e2e_tenant_id


def test_a_recent_failure_is_listed_and_opens(business, app_server: str) -> None:  # noqa: ANN001
    page, tenant = business
    _piece(tenant, "Arepa de queso")
    _piece(tenant, "Promo del viernes", status="generated")
    _piece(tenant, "Jugo de mora", age=_OLD)

    page.goto(f"{app_server}/drafts")
    _expect_posts_tab(page, 2)
    failed = page.locator(".q-gcard--failed:visible")
    expect(failed).to_have_count(1)
    expect(failed).to_contain_text("No salió")
    expect(failed.get_by_role("link", name="Ver qué pasó")).to_be_visible()
    for name in ("Aprobar", "Elegir día y hora", "Descartar"):
        expect(failed.get_by_role("button", name=name, exact=True)).to_have_count(0)
    expect(_chip(page, "No salió")).to_be_visible()
    _shoot(page, "1-reciente-lista")

    page.goto(f"{app_server}/drafts?estado=no-salio")
    expect(_chip(page, "No salió")).to_have_attribute("aria-pressed", "true", timeout=60_000)
    expect(page.locator(".q-gcard:visible")).to_have_count(1)
    _shoot(page, "2-filtro-no-salio")
    page.get_by_text("No salieron antes (1)").click()
    expect(page.get_by_text("Jugo de mora").first).to_be_visible()
    _shoot(page, "3-filtro-con-antiguas-abiertas")

    page.get_by_role("link", name="Ver qué pasó").first.click()
    expect(page).to_have_url(re.compile(r"/drafts/[0-9a-f-]{36}"), timeout=60_000)
    expect(page.get_by_text("No salió", exact=True).first).to_be_visible(timeout=60_000)
    page.wait_for_timeout(2_000)
    _shoot(page, "4-detalle")


def test_only_old_failures_are_folded(business, app_server: str) -> None:  # noqa: ANN001
    page, tenant = business
    _piece(tenant, "Jugo de mora", age=_OLD)

    page.goto(f"{app_server}/drafts")
    fold = page.get_by_text("No salieron antes (1)")
    expect(fold).to_be_visible(timeout=60_000)
    _expect_posts_tab(page, 0)
    expect(page.get_by_text("Nada espera tu aprobación", exact=True)).to_be_visible()
    expect(page.get_by_text("¡Al día!")).to_have_count(0)
    expect(page.locator(".q-gcard:visible")).to_have_count(0)
    expect(_chip(page, "No salió")).to_have_count(0)
    _shoot(page, "5-solo-antiguas-cerrado")
    fold.click()
    expect(page.get_by_role("link", name="Ver qué pasó")).to_be_visible()
    _shoot(page, "6-solo-antiguas-abierto")

    page.goto(f"{app_server}/drafts?estado=no-salio")
    expect(fold).to_be_visible(timeout=60_000)
    _shoot(page, "7-enlace-sin-ninguna-a-la-vista")


def test_what_the_owner_discarded_and_the_menu_number_stay(business, app_server: str) -> None:  # noqa: ANN001
    page, tenant = business
    _piece(tenant, "Promo del viernes", status="generated")
    _piece(tenant, "La que descarté", status="rejected")
    _piece(tenant, "La que cancelé", reason="cancelled")

    page.goto(f"{app_server}/drafts")
    _expect_posts_tab(page, 1)
    _expect_menu_number(page, "1")
    expect(_chip(page, "No salió")).to_have_count(0)
    fold = page.get_by_text("Descartadas (2)")
    fold.click()
    expect(page.locator(".q-gcard--discarded:visible")).to_have_count(2)
    expect(page.locator(".q-gcard--failed")).to_have_count(0)
    _shoot(page, "8-descartadas")

    page.goto(f"{app_server}/drafts?estado=no-salio")
    expect(page.get_by_text("Descartadas (2)")).to_be_visible(timeout=60_000)
    page.wait_for_timeout(1_500)
    _shoot(page, "9-enlace-sin-fallidas")

    _piece(tenant, "Arepa de queso")
    page.goto(f"{app_server}/drafts")
    _expect_posts_tab(page, 2)
    _expect_menu_number(page, "1")
    _shoot(page, "10-menu-con-fallida")


@pytest.mark.parametrize(("age", "opens"), [(_HOUR, "posts"), (_OLD, "stickers")])
def test_which_tab_opens_with_pending_stickers(
    business,  # noqa: ANN001
    app_server: str,
    age: timedelta,
    opens: str,
) -> None:
    page, tenant = business
    _piece(tenant, "Arepa de queso", age=age)
    _pending_sticker(tenant)

    page.goto(f"{app_server}/drafts")
    stickers = "Stickers y videos (1)"
    if page.viewport_size["width"] < 600:
        expected = "Publicaciones (1)" if opens == "posts" else stickers
        expect(page.locator("#gallery-view-tabs")).to_contain_text(expected, timeout=60_000)
    else:
        expected = "Publicaciones (1)" if opens == "posts" else stickers
        expect(page.get_by_role("radio", name=expected)).to_be_checked(timeout=60_000)
    page.wait_for_timeout(1_500)
    _shoot(page, f"11-stickers-abre-{opens}")
