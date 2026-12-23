"""m-25389305: «Tu marca» on a phone always ends loading, says when it could not read the brand,
and after changing business shows only the new one's."""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

import pytest
from sqlalchemy import create_engine, text

from .conftest import _open_business, expect
from .style_fixtures import visit

ROUTE = "/brand/kit"
PHONE = {"width": 375, "height": 812}
#: what the harness's Brand Kit says (`conftest._finish_brand_kit`)
KIT = "Arepas hechas al momento"
OTHER_KIT = "Helados del parque"
SETTLES_MS = 3_000
#: The reads and the page's own handler race: more visits, more chances to see it lose.
VISITS = int(os.environ.get("QUALIFY_E2E_BRAND_VISITS", "3"))


OTHER = "E2E · Heladería Sol"
#: Whether a text was ever on the page, not only at the end.
_WATCH = """(text) => {
  const w = {seen: false};
  const look = () => { w.seen = w.seen || document.body.innerText.includes(text); };
  new MutationObserver(look).observe(document.body,
    {childList: true, subtree: true, characterData: true});
  look();
  return w;
}"""


def _loaded(page, kit: str = KIT) -> None:  # noqa: ANN001
    expect(page.get_by_text(kit).first).to_be_visible(timeout=20_000)
    # it used to show the brand for an instant and go back to loading for good
    page.wait_for_timeout(SETTLES_MS)
    expect(page.get_by_text(kit).first).to_be_visible()
    expect(page.get_by_label("Cargando tu marca")).to_have_count(0)
    expect(page.get_by_role("button", name="Reintentar")).to_have_count(0)


def _from_the_menu(page) -> None:  # noqa: ANN001
    page.locator(".q-bottom-more").click()
    page.locator('nav[aria-label="Secciones"] a[href="/brand/kit"]').click()
    expect(page).to_have_url(re.compile(ROUTE))


def test_coming_back_never_leaves_it_loading(app_server: str, signed_up_page) -> None:  # noqa: ANN001
    page = signed_up_page
    page.set_viewport_size(PHONE)
    visit(page, app_server + ROUTE)
    _loaded(page)
    for _ in range(VISITS):
        visit(page, app_server + "/")
        expect(page.get_by_role("heading", name="Inicio")).to_be_visible()
        _from_the_menu(page)
        _loaded(page)


def test_a_section_and_the_way_back_in_the_address(app_server: str, signed_up_page) -> None:  # noqa: ANN001
    page = signed_up_page
    page.set_viewport_size(PHONE)
    visit(page, f"{app_server}{ROUTE}?seccion=marca&volver=%2Fcreate%3Fmodo%3Dfoto")
    _loaded(page)
    expect(page.get_by_role("link", name="Volver a tu publicación").first).to_be_visible()
    page.get_by_role("button", name="Ir a «Marca»").click()
    expect(page.get_by_role("button", name="Guardar").first).to_be_visible()
    visit(page, f"{app_server}{ROUTE}?seccion=referentes")
    _loaded(page)
    expect(page.locator("#seccion-referentes")).to_be_in_viewport(timeout=20_000)


@contextmanager
def _unreadable(table: str) -> Iterator[None]:
    """The app's role cannot read `table`: its reads fail as with a broken database."""
    engine = create_engine(os.environ["QUALIFY_MIGRATION_DSN"], isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as owner:
            owner.execute(text(f"REVOKE SELECT ON {table} FROM qualify_app"))
            try:
                yield
            finally:
                owner.execute(text(f"GRANT SELECT ON {table} TO qualify_app"))
    finally:
        engine.dispose()


@pytest.mark.parametrize("table", ["brands", "brand_kits", "brand_kit_details", "brand_kit_assets"])
def test_a_read_that_fails_offers_to_try_again(
    app_server: str,
    signed_up_page,  # noqa: ANN001
    table: str,
) -> None:
    page = signed_up_page
    page.set_viewport_size(PHONE)
    again = page.get_by_role("button", name="Reintentar")
    with _unreadable(table):
        _from_the_menu(page)
        expect(page.get_by_text("No pudimos cargar tu marca.")).to_be_visible(timeout=20_000)
        expect(page.get_by_label("Cargando tu marca")).to_have_count(0)
        expect(again).to_have_count(1)
        assert again.bounding_box()["height"] >= 44
    again.click()
    _loaded(page)


def _one_login_two_businesses(mine: UUID, other: UUID) -> None:
    """The other business becomes one more of this login's, with a kit that tells them apart."""
    engine = create_engine(os.environ["QUALIFY_MIGRATION_DSN"])
    seat = "UPDATE users SET auth_user_id = (SELECT auth_user_id FROM users WHERE tenant_id = :a)"
    with engine.begin() as owner:
        both = {"a": mine, "b": other}
        owner.execute(text(f"{seat} WHERE tenant_id = :b"), both)
        owner.execute(text("UPDATE tenants SET name = :n WHERE id = :b"), {**both, "n": OTHER})
        owner.execute(
            text("UPDATE brand_kits SET positioning = :k WHERE tenant_id = :b"),
            {**both, "k": OTHER_KIT},
        )
    engine.dispose()


def test_changing_business_shows_only_the_new_one(app_server: str, context) -> None:  # noqa: ANN001
    other = _open_business(app_server, context, scopes=None)._qualify_e2e_tenant_id
    first = _open_business(app_server, context, scopes=None)
    _one_login_two_businesses(first._qualify_e2e_tenant_id, other)
    first.close()
    page = context.new_page()
    page.set_viewport_size(PHONE)
    page.goto(f"{app_server}/login")
    page.locator("#login-email").fill(first._qualify_e2e_email)
    page.locator("#login-password").fill("e2e-clave-segura")
    page.get_by_role("button", name="Entrar", exact=True).click()
    page.get_by_role("button", name=re.compile("Doña Carmen")).click()
    expect(page.get_by_role("heading", name="Inicio")).to_be_visible(timeout=30_000)
    for there, not_there, name in ((OTHER_KIT, KIT, OTHER), (KIT, OTHER_KIT, "Doña Carmen")):
        visit(page, app_server + ROUTE)
        _loaded(page, not_there)  # the one the owner leaves
        page.locator(".q-bottom-more").click()
        page.get_by_role("button", name=re.compile("Cambiar de negocio")).click()
        page.get_by_role("menuitem", name=re.compile(name)).click()
        expect(page.get_by_text(re.compile(f"Estás en .*{name}")).first).to_be_visible(
            timeout=30_000
        )
        expect(page).to_have_url(f"{app_server}/")
        expect(page.get_by_role("heading", name="Inicio")).to_be_visible(timeout=30_000)
        seen = page.evaluate_handle(_WATCH, not_there)
        _from_the_menu(page)
        _loaded(page, there)
        page.wait_for_timeout(1_000)
        assert not seen.evaluate("w => w.seen") and page.get_by_text(not_there).count() == 0
