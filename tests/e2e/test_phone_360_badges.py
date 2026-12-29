"""m-25434923: at 360 px nothing is cut on a «Tu semana» card (the approval and status
badges) nor on the file bar of «Revisar publicación» («Publicación 4:5» and «Descargar»).
At 1280 px both keep their one layout. With QUALIFY_E2E_SHOTS set, every width writes
screenshots and the measured boxes there.

Nothing is published: the pieces are seeded in the database and the fake bucket, and the
planned one is left without its stored file so it reads as not ready.
"""

from __future__ import annotations

import io
import os
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from .conftest import OBJECTS_DIR, expect
from .test_phone_360_layout import _record, _shot, _sideways

_WIDTHS = [320, 360, 390, 767, 768, 1280]
#: 768 is left out for «Tu semana»: its «Lista» (not the default there) squeezes the text
#: column beside the desktop pills, a layout this ticket does not touch.
_WEEK_WIDTHS = [320, 360, 390, 767, 1280]

#: Boxes of the card or bar, of its content area, of each badge/button and of each text.
_MEASURE_JS = """(host) => {
  const box = (r) => ({x: r.left, y: r.top, right: r.right, bottom: r.bottom});
  const style = getComputedStyle(host);
  const outer = host.getBoundingClientRect();
  const inner = {
    x: outer.left + parseFloat(style.paddingLeft) + parseFloat(style.borderLeftWidth),
    right: outer.right - parseFloat(style.paddingRight) - parseFloat(style.borderRightWidth),
  };
  const cut = (el) => Math.max(el.scrollWidth - el.clientWidth, 0);
  const name = (el) => el.textContent.trim() || el.getAttribute('aria-label') || el.tagName;
  const units = [...host.querySelectorAll('.rt-Badge, button')]
    .map((el) => ({name: name(el), box: box(el.getBoundingClientRect()), cut: cut(el),
      pill: !!el.closest('.q-plist-pills')}));
  const row = host.querySelector('.q-plist-pills');
  const texts = [...host.querySelectorAll('.rt-Text')].filter((el) => !el.closest('button'))
    .map((el) => {
      const range = document.createRange();
      range.selectNodeContents(el);
      const rects = [...range.getClientRects()];
      return {name: name(el), cut: cut(el), ellipsis: getComputedStyle(el).textOverflow,
        rects: rects.map(box)};
    });
  // every box up the tree that cuts or scrolls what overflows it
  const scrollers = [];
  for (let el = host; el; el = el.parentElement) {
    const over = el.scrollWidth - el.clientWidth;
    if (over > 1 && getComputedStyle(el).overflowX !== 'visible')
      scrollers.push({name: el.className, over});
  }
  return {box: box(outer), inner, units, texts, scrollers,
          pills: row && box(row.getBoundingClientRect()),
          viewport: document.documentElement.clientWidth};
}"""


def _seed_piece(
    tenant_id: uuid.UUID, user_id: uuid.UUID, media_type: str = "image", slides: int = 1
) -> uuid.UUID:
    """An approved own piece (4:5 photo, or a video) in the fake bucket."""
    from qualify_api.creative.models import ImageAsset
    from qualify_api.creative.own_upload import OwnUpload, record_planner_upload
    from qualify_api.tenancy.models import Brand
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import select

    image = pytest.importorskip("PIL.Image")
    with tenant_session(tenant_id) as session:
        brand_id = session.scalar(select(Brand.id).order_by(Brand.created_at))
    if media_type == "image":
        buf = io.BytesIO()
        image.new("RGB", (800, 1000), (214, 120, 40)).save(buf, "JPEG")
        data, content_type, suffix = buf.getvalue(), "image/jpeg", "jpg"
    else:
        data, content_type, suffix = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64, "video/mp4", "mp4"
    key = f"t/{tenant_id}/uploads/planner/{uuid.uuid4().hex}_arepa.{suffix}"
    path = OBJECTS_DIR / key
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    piece = record_planner_upload(
        tenant_id=tenant_id,
        brand_id=brand_id,
        user_id=user_id,
        upload=OwnUpload(
            upload_id=uuid.uuid4(),
            object_key=key,
            media_type=media_type,
            content_type=content_type,
            caption="Arepa del día con queso",
            width=800,
            height=1000,
            size_bytes=len(data),
            duration_seconds=12.0 if media_type == "video" else None,
        ),
    )
    with tenant_session(tenant_id) as session:
        first = session.scalars(
            select(ImageAsset).where(ImageAsset.draft_id == piece.draft_id)
        ).one()
        for position in range(1, slides):
            session.add(
                ImageAsset(
                    **{
                        column.key: getattr(first, column.key)
                        for column in ImageAsset.__table__.columns
                        if column.key not in ("id", "position", "created_at")
                    },
                    position=position,
                )
            )
    return piece.draft_id


def _seed_scheduled_not_ready(tenant_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """A piece planned while it was ready, whose stored file is then gone."""
    from qualify_api.connections.models import SocialConnection
    from qualify_api.creative.models import ImageAsset
    from qualify_api.planner.composition import production_planner_service
    from qualify_api.tenancy.models import Brand
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import select, update

    draft_id = _seed_piece(tenant_id, user_id)
    with tenant_session(tenant_id) as session:
        brand_id = session.scalar(select(Brand.id).order_by(Brand.created_at))
        connection_id = session.scalar(select(SocialConnection.id))
    production_planner_service().schedule(
        tenant_id=tenant_id,
        brand_id=brand_id,
        post_id=draft_id,
        connection_id=connection_id,
        scheduled_at=datetime.now(UTC) + timedelta(minutes=30),
        scheduled_tz="America/Bogota",
        user_id=user_id,
    )
    with tenant_session(tenant_id) as session:
        session.execute(
            update(ImageAsset).where(ImageAsset.draft_id == draft_id).values(object_key=None)
        )


def _overlap(a: dict[str, float], b: dict[str, float]) -> bool:
    return (
        min(a["right"], b["right"]) - max(a["x"], b["x"]) > 0.5
        and min(a["bottom"], b["bottom"]) - max(a["y"], b["y"]) > 0.5
    )


def _problems(got: dict[str, Any]) -> list[str]:
    """Everything cut, outside its card, overlapping or draggable sideways."""
    problems = [f"scrolls sideways: {s}" for s in got["scrollers"]]
    inner, outer = got["inner"], got["box"]
    for unit in got["units"]:
        box = unit["box"]
        # against the card's own edge: a touch target may reach into the padding
        if box["x"] < outer["x"] - 0.5 or box["right"] > outer["right"] + 0.5:
            problems.append(f"«{unit['name']}» leaves the card: {box} in {outer}")
        if box["right"] > got["viewport"] + 0.5:
            problems.append(f"«{unit['name']}» leaves the screen: {box['right']:.1f}px")
        if unit["cut"] > 1:
            problems.append(f"«{unit['name']}» is cut by {unit['cut']}px")
    row = got["pills"]
    for index, unit in enumerate(got["units"]):
        box = unit["box"]
        if unit["pill"] and (box["x"] < row["x"] - 0.5 or box["right"] > row["right"] + 0.5):
            problems.append(f"«{unit['name']}» leaves its row: {box} in {row}")
        for other in got["units"][index + 1 :]:
            if _overlap(box, other["box"]):
                problems.append(f"«{unit['name']}» and «{other['name']}» overlap")
    for text in got["texts"]:
        # a title or caption cut with «…» is the card's design
        if text["ellipsis"] == "ellipsis":
            continue
        for rect in text["rects"]:
            if rect["x"] < inner["x"] - 0.5 or rect["right"] > inner["right"] + 0.5:
                problems.append(f"«{text['name']}» leaves the card: {rect}")
            for unit in got["units"]:
                if _overlap(rect, unit["box"]):
                    problems.append(f"«{unit['name']}» covers «{text['name']}»")
    return problems


def _unit(got: dict[str, Any], name: str) -> dict[str, float]:
    return next(u["box"] for u in got["units"] if u["name"] == name)


@pytest.mark.parametrize("width", _WEEK_WIDTHS)
def test_the_week_card_badges_are_whole(
    pre_fase_c_page,  # noqa: ANN001
    app_server: str,
    width: int,
) -> None:
    page = pre_fase_c_page
    _seed_scheduled_not_ready(page._qualify_e2e_tenant_id, page._qualify_e2e_user_id)
    page.set_viewport_size({"width": width, "height": 740})
    page.goto(f"{app_server}/planner")
    if width >= 768:
        page.get_by_role("radio", name="Lista").first.click()
    card = page.locator(".q-plist-card:visible").first
    expect(card).to_be_visible(timeout=60_000)
    approval = card.get_by_text("Aprobado, pero no listo para publicar", exact=True)
    expect(approval).to_be_visible()
    approval.scroll_into_view_if_needed()
    page.wait_for_timeout(700)

    got = card.evaluate(_MEASURE_JS)
    _shot(page, f"week-{width}")
    _record(f"week-{width}", got)
    problems = _problems(got)
    if _sideways(page) > 1:
        problems.append(f"the page scrolls sideways {_sideways(page)}px")
    pill = _unit(got, "Aprobado, pero no listo para publicar")
    status = _unit(got, "Programado")
    if width >= 768:
        # the desktop layout: two pills stacked on the right, beside the text
        if status["y"] < pill["bottom"] or abs(status["right"] - pill["right"]) > 0.5:
            problems.append(f"desktop pills moved: {pill} {status}")
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("width", _WIDTHS)
@pytest.mark.parametrize("piece", ["photo", "carousel", "video"])
def test_the_review_file_bar_is_whole(
    pre_fase_c_page,  # noqa: ANN001
    app_server: str,
    width: int,
    piece: str,
) -> None:
    page = pre_fase_c_page
    draft_id = _seed_piece(
        page._qualify_e2e_tenant_id,
        page._qualify_e2e_user_id,
        media_type="video" if piece == "video" else "image",
        slides=2 if piece == "carousel" else 1,
    )
    page.set_viewport_size({"width": width, "height": 740})
    page.goto(f"{app_server}/drafts/{draft_id}")
    bar = page.locator(".q-rv-mediabar").first
    expect(bar).to_be_visible(timeout=60_000)
    line = "Vertical 9:16" if piece == "video" else "Publicación 4:5"
    expect(bar.get_by_text(line, exact=True)).to_be_visible()
    bar.scroll_into_view_if_needed()
    page.wait_for_timeout(700)

    got = bar.evaluate(_MEASURE_JS)
    _shot(page, f"review-{piece}-{width}")
    _record(f"review-{piece}-{width}", got)
    problems = _problems(got)
    if _sideways(page) > 1:
        problems.append(f"the page scrolls sideways {_sideways(page)}px")
    if width == 1280:
        # the desktop layout: one row (the words shrink, the button stays beside them),
        # «Descargar» at the right end
        button = _unit(got, "Descargar")
        rects = [r for text in got["texts"] for r in text["rects"]]
        middle = (button["y"] + button["bottom"]) / 2
        words = (min(r["y"] for r in rects) + max(r["bottom"] for r in rects)) / 2
        if abs(middle - words) > 2 or abs(button["right"] - got["inner"]["right"]) > 0.5:
            problems.append(f"desktop bar moved: {button} {rects}")

    # on a phone, a longer name than today's wraps instead of pushing anything out
    if width < 768 and os.environ.get("QUALIFY_E2E_LONG_LABEL", "1") == "1":
        bar.get_by_text(line, exact=True).evaluate(
            "el => { el.textContent = 'Publicación vertical para el perfil 4:5'; }"
        )
        longer = bar.evaluate(_MEASURE_JS)
        problems += [f"longer label: {p}" for p in _problems(longer)]
    assert not problems, "\n".join(problems)
