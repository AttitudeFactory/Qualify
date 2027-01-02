"""m-25465435: «Por programar» never covers the publications of «Tu semana», its buttons
stay inside their cards, and its photo and title open the publication without taking the
drag away from the card.

NEVER publishes: approved photos wait for a date, and publications Instagram already
accepted are seeded in the database (`test_planner_minute_groups` owns that seed).
"""

from __future__ import annotations

import io
import re
import uuid
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from .conftest import OBJECTS_DIR, expect
from .test_planner_minute_groups import _seed, _skip_without_fake_bucket

#: How many list cards the panel covers right now.
_COVERED = """() => {
  const panel = document.querySelector('.q-unscheduled-slot');
  if (!panel) return -1;
  const a = panel.getBoundingClientRect();
  return [...document.querySelectorAll('.q-plist-card')].filter(card => {
    const b = card.getBoundingClientRect();
    return Math.min(a.right, b.right) - Math.max(a.left, b.left) > 2
      && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 2;
  }).length;
}"""
#: The panel's buttons that stick out of the card they are in.
_STICKING_OUT = """() => [...document.querySelectorAll('.q-unscheduled-slot button')]
  .filter(button => {
    const a = button.getBoundingClientRect();
    const b = button.closest('.q-card').getBoundingClientRect();
    return a.right - b.right > 1 || b.left - a.left > 1;
  }).map(button => button.innerText || button.getAttribute('aria-label'))"""
#: List pills that are clipped, leave their card or run over another pill.
_BROKEN_PILLS = """() => [...document.querySelectorAll('.q-plist-card')].flatMap(card => {
  const c = card.getBoundingClientRect();
  const pills = [...card.querySelectorAll('.rt-Badge, .q-dest-badge')]
    .filter(p => p.checkVisibility());
  return pills.filter(pill => {
    const a = pill.getBoundingClientRect();
    return pill.scrollWidth - pill.clientWidth > 1 || a.right - c.right > 1 || pills.some(other => {
      const b = other.getBoundingClientRect();
      return other !== pill && Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1
        && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1;
    });
  }).map(pill => pill.innerText);
})"""


def _seed_week(tenant_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """Two approved photos waiting for a date and five publications of their own."""
    from qualify_api.creative.own_upload import OwnUpload, record_planner_upload
    from qualify_api.tenancy.models import Brand
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import select

    image = pytest.importorskip("PIL.Image")
    with tenant_session(tenant_id) as session:
        brand_id = session.scalar(select(Brand.id).order_by(Brand.created_at))
    buf = io.BytesIO()
    image.new("RGB", (800, 1000), (40, 90, 60)).save(buf, "JPEG")
    data = buf.getvalue()
    for number in (1, 2):
        key = f"t/{tenant_id}/uploads/planner/{uuid.uuid4().hex}_x.jpg"
        path = OBJECTS_DIR / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        record_planner_upload(
            tenant_id=tenant_id,
            brand_id=brand_id,
            user_id=user_id,
            upload=OwnUpload(
                upload_id=uuid.uuid4(),
                object_key=key,
                media_type="image",
                content_type="image/jpeg",
                caption=f"Combo {number} de arepa reina pepiada con jugo para compartir",
                width=800,
                height=1000,
                size_bytes=len(data),
            ),
        )
    now = datetime.now(UTC).replace(second=0, microsecond=0)
    # 20 minutes apart: never folded into one row
    _seed(tenant_id, user_id, [(now - timedelta(minutes=20 * k), "IMAGE") for k in range(1, 6)])


def _seed_not_ready(tenant_id: uuid.UUID) -> None:
    """One of the waiting photos scheduled with its file gone: «Aprobado, pero no listo
    para publicar», the longest pill of the list."""
    from qualify_api.planner.models import CalendarEvent
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import text

    with tenant_session(tenant_id) as session:
        draft_id, brand_id, user_id = session.execute(
            text(
                "SELECT d.id, d.brand_id, e.created_by_user_id FROM content_drafts d,"
                " calendar_events e WHERE d.id NOT IN (SELECT post_id FROM calendar_events) LIMIT 1"
            )
        ).one()
        connection_id = session.execute(
            text("SELECT id FROM social_connections WHERE platform = 'instagram' LIMIT 1")
        ).scalar_one()
        session.execute(
            text("UPDATE image_assets SET object_key = NULL WHERE draft_id = :d"), {"d": draft_id}
        )
        # 30 minutes ahead, but never past the week the page opens on (Sunday night)
        now = datetime.now(ZoneInfo("America/Bogota"))
        next_monday = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(
            days=7 - now.weekday()
        )
        session.add(
            CalendarEvent(
                tenant_id=tenant_id,
                brand_id=brand_id,
                post_id=draft_id,
                connection_id=connection_id,
                scheduled_at=min(now + timedelta(minutes=30), next_monday - timedelta(minutes=1)),
                scheduled_tz="America/Bogota",
                status="scheduled",
                destination="post",
                created_by_user_id=user_id,
            )
        )


def test_a_long_state_pill_leaves_the_title_readable(
    pre_fase_c_page,  # noqa: ANN001 — a Playwright Page with an Instagram account
    app_server: str,
) -> None:
    _skip_without_fake_bucket()
    page = pre_fase_c_page
    page.set_viewport_size({"width": 500, "height": 800})
    _seed_week(page._qualify_e2e_tenant_id, page._qualify_e2e_user_id)
    _seed_not_ready(page._qualify_e2e_tenant_id)
    page.goto(f"{app_server}/planner?vista=lista")
    long_pill = page.get_by_text("Aprobado, pero no listo para publicar").locator("visible=true")
    expect(long_pill.first).to_be_visible(timeout=60_000)
    page.wait_for_timeout(1_500)  # the page's first reads redraw it

    card = page.locator(".q-plist-card:visible").filter(has=long_pill)
    title = card.locator(".q-plist-body > .rx-Stack")
    assert title.bounding_box()["width"] >= 200
    assert page.evaluate(_BROKEN_PILLS) == []


@pytest.mark.parametrize("width", [1440, 1280, 1100, 360])
def test_the_panel_covers_nothing_and_keeps_its_buttons_inside(
    pre_fase_c_page,  # noqa: ANN001 — a Playwright Page with an Instagram account
    app_server: str,
    width: int,
) -> None:
    _skip_without_fake_bucket()
    page = pre_fase_c_page
    page.set_viewport_size({"width": width, "height": 800})
    _seed_week(page._qualify_e2e_tenant_id, page._qualify_e2e_user_id)
    page.goto(f"{app_server}/planner?vista=lista")
    toggle = page.get_by_role("button", name=re.compile("^Por programar"))
    expect(toggle.first).to_be_visible(timeout=60_000)
    page.wait_for_timeout(1_500)  # the page's first reads redraw it
    panel = page.locator(".q-unscheduled-slot")
    if not panel.is_visible():
        toggle.locator("visible=true").click()
    expect(panel.get_by_role("button", name="Elegir día y hora")).to_have_count(2)

    assert page.evaluate(_STICKING_OUT) == []
    # 1280 is the narrowest the list gets: the panel beside it
    assert page.evaluate(_BROKEN_PILLS) == []
    if width == 360:
        return
    cards = page.locator(".q-plist-card:visible")
    expect(cards.first).to_be_visible()
    for _ in range(8):  # the panel is sticky: look again all the way down
        assert page.evaluate(_COVERED) == 0
        page.mouse.move(width // 4, 400)
        page.mouse.wheel(0, 250)
        page.wait_for_timeout(200)


def test_the_panel_card_opens_from_its_photo_and_still_drags(
    pre_fase_c_page,  # noqa: ANN001 — a Playwright Page with an Instagram account
    app_server: str,
) -> None:
    _skip_without_fake_bucket()
    page = pre_fase_c_page
    page.set_viewport_size({"width": 1440, "height": 900})
    _seed_week(page._qualify_e2e_tenant_id, page._qualify_e2e_user_id)
    page.goto(f"{app_server}/planner?vista=calendario")
    toggle = page.get_by_role("button", name=re.compile("^Por programar"))
    expect(toggle.first).to_be_visible(timeout=60_000)
    page.wait_for_timeout(1_500)  # the page's first reads redraw it
    panel = page.locator(".q-unscheduled-slot")
    if not panel.is_visible():
        toggle.locator("visible=true").click()
    link = panel.get_by_title("Ver publicación").first
    expect(link).to_be_visible()

    # dragged by the link onto Sunday (never a past day): the card moves, not the link
    link.drag_to(page.locator(".q-drop-target").nth(8 * 7 + 6))
    drawer = page.get_by_role("dialog")
    expect(drawer).to_contain_text("Paso 2 de 3")
    assert "/drafts" not in page.url
    page.keyboard.press("Escape")
    expect(drawer).to_have_count(0)

    page.wait_for_timeout(1_000)  # closing the drawer steps back in history
    link.locator(".q-post-media").click()  # the photo
    # the dev server compiles the publication's page on its first visit
    expect(page).to_have_url(re.compile(r"/drafts/"), timeout=60_000)
