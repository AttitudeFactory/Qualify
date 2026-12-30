"""«Tu semana» in the business's own zone (m-25434919; founder 2026-12-29: «lo ya
programado debe salir en el mismo momento; solo cambia la hora que se muestra»).

A business in Colombia with one publication stored at a known UTC instant: the week and
its panel say Bogotá's hour, neither opening the screen nor saving a move without edits
changes the stored instant, and a new publication at a chosen hour is stored as that hour
in Bogotá. «Filtros» offers the business's zone first.

NEVER publishes: the events are only planned, on a connection without a credential, and
the harness's app runs no calendar worker. Pictures go to `QUALIFY_E2E_SHOTS` when set.
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from .conftest import expect
from .test_planner_own_upload import _seed_ready_piece, _skip_without_fake_bucket

_SHOTS = os.environ.get("QUALIFY_E2E_SHOTS", "")
_BOGOTA = ZoneInfo("America/Bogota")
_THEME = """(theme) => {
  const root = document.documentElement;
  root.classList.remove('light', 'dark');
  root.classList.add(theme);
  root.style.colorScheme = theme;
  document.querySelectorAll('.radix-themes').forEach((el) => {
    el.classList.remove('light', 'dark');
    el.classList.add(theme);
  });
}"""


def _shot(page, name: str) -> None:  # noqa: ANN001 — a Playwright Page
    if not _SHOTS:
        return
    Path(_SHOTS).mkdir(parents=True, exist_ok=True)
    width = page.viewport_size["width"]
    for theme in ("dark", "light"):
        page.evaluate(_THEME, theme)
        page.wait_for_timeout(700)  # the drawer's slide-in and the theme's transition
        page.screenshot(path=str(Path(_SHOTS) / f"{name}-{width}-{theme}.png"))


def _seed_event(tenant_id: uuid.UUID, user_id: uuid.UUID, at: datetime) -> uuid.UUID:
    """One ready piece planned at `at` as Caracas planned it before the change, and
    another ready piece with no date yet."""
    from qualify_api.connections.models import SocialConnection
    from qualify_api.planner.composition import production_planner_service
    from qualify_api.tenancy.models import Brand
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import select

    _seed_ready_piece(tenant_id, user_id)
    with tenant_session(tenant_id) as session:
        brand_id = session.scalar(select(Brand.id).order_by(Brand.created_at))
        connection_id = session.scalar(select(SocialConnection.id))
    service = production_planner_service()
    (post,) = service.list_schedulable(tenant_id=tenant_id, brand_id=brand_id)
    event = service.schedule(
        tenant_id=tenant_id,
        brand_id=brand_id,
        post_id=post.post_id,
        connection_id=connection_id,
        scheduled_at=at,
        scheduled_tz="America/Caracas",
        user_id=user_id,
    )
    _seed_ready_piece(tenant_id, user_id)
    return event.id


def _rows(tenant_id: uuid.UUID) -> dict[uuid.UUID, dict]:
    """Every stored event of the business, whole."""
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import text

    with tenant_session(tenant_id) as session:
        found = session.execute(text("SELECT * FROM calendar_events")).mappings()
        return {row["id"]: dict(row) for row in found}


def _afternoon() -> datetime:
    """19:30 UTC three days from now: 2:30 p. m. in Bogotá, 3:30 p. m. in Caracas."""
    day = datetime.now(UTC).date() + timedelta(days=3)
    return datetime.combine(day, time(19, 30), tzinfo=UTC)


def _open_week(page, app_server: str, day: date) -> None:  # noqa: ANN001
    monday = day - timedelta(days=day.weekday())
    page.goto(f"{app_server}/planner?semana={monday}&vista=lista")
    expect(page.get_by_role("button", name="Acciones de la publicación")).to_have_count(
        1, timeout=60_000
    )


def _menu(page, item: str) -> None:  # noqa: ANN001
    page.get_by_role("button", name="Acciones de la publicación").first.click()
    page.get_by_role("menuitem", name=item).click()


@pytest.mark.parametrize("width", [360, 1280])
def test_the_week_opens_in_the_business_zone_and_moves_nothing(
    pre_fase_c_page,  # noqa: ANN001 — a business in Colombia with an Instagram account
    app_server: str,
    width: int,
) -> None:
    _skip_without_fake_bucket()
    page = pre_fase_c_page
    page.set_viewport_size({"width": width, "height": 800})
    tenant_id = page._qualify_e2e_tenant_id
    at = _afternoon()
    event_id = _seed_event(tenant_id, page._qualify_e2e_user_id, at)
    stored = _rows(tenant_id)
    assert stored[event_id]["scheduled_at"] == at

    # 1. the week and the panel: Bogotá's hour, and the week says the city once
    _open_week(page, app_server, at.date())
    expect(page.get_by_text("2:30 p. m.").first).to_be_visible()
    expect(page.get_by_text("3:30 p. m.")).to_have_count(0)
    expect(page.get_by_text("Horas de Bogotá")).to_have_count(1)
    _shot(page, "semana")
    _menu(page, "Más detalles")
    panel = page.get_by_role("dialog")
    expect(panel).to_contain_text("2:30 p. m. · Hora de Bogotá")
    panel.get_by_text("Hora de Bogotá").scroll_into_view_if_needed()
    _shot(page, "detalle")
    page.keyboard.press("Escape")
    expect(panel).to_have_count(0)

    # 2. «Filtros»: the business's zone is marked, listed once, with no «Sugerencias»
    page.get_by_role("button", name="Filtros").first.click()
    zones = page.get_by_role("dialog")
    expect(zones.get_by_text("con la hora de Bogotá")).to_be_visible()
    marked = zones.locator('button[aria-pressed="true"]').filter(has_text="GMT")
    expect(marked.first).to_contain_text("Bogotá, Colombia")
    expect(marked).to_have_count(1)
    expect(zones.get_by_text("Sugerencias")).to_have_count(0)
    zones.get_by_text("Todas las zonas horarias").scroll_into_view_if_needed()
    _shot(page, "zona")
    # a search that leaves the current zone out keeps it above, marked
    zones.get_by_placeholder("Buscar ciudad o país").fill("madrid")
    expect(zones.get_by_text("Sugerencias")).to_be_visible()
    expect(marked).to_contain_text("Bogotá, Colombia")

    # 3. the week names the city picked for this session, and the own one again after
    zones.get_by_placeholder("Buscar ciudad o país").fill("venezuela")
    zones.get_by_role("button", name="Caracas, Venezuela").first.click()
    expect(page.get_by_text("Horas de Caracas")).to_have_count(1)
    expect(page.get_by_text("Horas de Bogotá")).to_have_count(0)
    expect(zones.get_by_text("con la hora de Caracas")).to_be_visible()
    zones.get_by_role("button", name="Bogotá, Colombia").first.click()
    expect(page.get_by_text("Horas de Bogotá")).to_have_count(1)
    expect(page.get_by_text("Horas de Caracas")).to_have_count(0)
    page.keyboard.press("Escape")
    expect(zones).to_have_count(0)
    assert _rows(tenant_id) == stored  # looking changed nothing

    # 4. a move saved without edits: the same instant
    _menu(page, "Reprogramar")
    drawer = page.locator(".q-drawer")
    expect(drawer.get_by_text("Paso 1 de 2").first).to_be_visible(timeout=60_000)
    expect(drawer.locator(".q-tz-chip")).to_have_text("Hora de Bogotá")
    _shot(page, "cuando")
    drawer.get_by_role("button", name="Siguiente").click()
    expect(drawer.get_by_text("Hora de Bogotá · Nada sale")).to_be_visible()
    expect(drawer.get_by_text("2:30 p. m.").first).to_be_visible()
    _shot(page, "confirmar")
    drawer.get_by_role("button", name="Guardar cambios", exact=True).click()
    expect(drawer).to_have_count(0, timeout=60_000)
    moved = _rows(tenant_id)
    assert moved.keys() == stored.keys()
    # saving is a move for the service: its bookkeeping changes, never when it goes out
    changed = {k for k, v in moved[event_id].items() if v != stored[event_id][k]}
    assert changed <= {"revision", "scheduled_tz", "updated_at"}, changed
    assert moved[event_id]["scheduled_at"] == at


def test_a_new_publication_is_stored_at_the_hour_chosen_in_the_business_zone(
    pre_fase_c_page,  # noqa: ANN001
    app_server: str,
) -> None:
    _skip_without_fake_bucket()
    page = pre_fase_c_page
    page.set_viewport_size({"width": 1280, "height": 800})
    tenant_id = page._qualify_e2e_tenant_id
    at = _afternoon()
    event_id = _seed_event(tenant_id, page._qualify_e2e_user_id, at)

    _open_week(page, app_server, at.date())
    page.get_by_role("button", name="Programar publicación").first.click()
    drawer = page.locator(".q-drawer")
    # the tiles are the upload card and the two pieces; the one without a date is chosen
    tiles = drawer.locator(".q-tile-grid .q-tile")
    expect(tiles).to_have_count(3, timeout=60_000)
    tiles.filter(has_not_text="Subir foto o video").first.click()
    drawer.get_by_role("button", name="Siguiente").click()
    day = at.date() + timedelta(days=1)
    drawer.get_by_label("Día", exact=True).fill(day.isoformat())
    for label, option in (("Hora", "6"), ("Minutos", "15")):
        drawer.get_by_label(label, exact=True).click()
        page.get_by_role("option", name=option, exact=True).click()
    drawer.get_by_role("group", name="a. m. o p. m.").get_by_text("p. m.", exact=True).click()
    drawer.get_by_role("button", name="Siguiente").click()
    expect(drawer.get_by_text("Hora de Bogotá · Nada sale")).to_be_visible()
    expect(drawer.get_by_text("6:15 p. m.").first).to_be_visible()
    drawer.get_by_role("button", name="Programar", exact=True).click()
    expect(drawer).to_have_count(0, timeout=60_000)

    rows = _rows(tenant_id)
    assert rows.pop(event_id)["scheduled_at"] == at
    (new,) = rows.values()
    assert new["scheduled_at"] == datetime.combine(day, time(18, 15), tzinfo=_BOGOTA)
    assert new["scheduled_tz"] == "America/Bogota"
