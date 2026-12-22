"""m-25384385: «Aprobar» on a «Variaciones» tile whose image changed elsewhere, on a
phone: nothing is approved and the reason is brought into view (it sits at the top of the
page, far above the tile). The angle set and its pieces are seeded straight in the local
database: no Claude, no image model, no object is written.
"""

from __future__ import annotations

import re
import uuid
from decimal import Decimal
from pathlib import Path

from .conftest import expect

_REASON = "La imagen cambió desde que la abriste. Mírala y apruébala de nuevo."


def _seed(tenant_id: uuid.UUID, user_id: uuid.UUID) -> list[uuid.UUID]:
    """A set of three angles whose composed pieces wait for review; their drafts."""
    from qualify_api.catalog.service import CatalogService
    from qualify_api.creative import models as orm
    from qualify_api.creative.angle_sets import (
        ANGLE_QUEUED,
        SET_COMPLETED,
        AngleSetWrite,
        PostgresAngleSetRepository,
    )
    from qualify_api.creative.media import LocalMediaStore, MediaWrite
    from qualify_api.creative.service import PostgresContentRepository, VariantWrite, _brief_row
    from qualify_api.tenancy.models import Brand
    from qualify_creative.angles import CreativeAngle
    from qualify_creative.enums import BriefObjective, ContentKind, ImageRoute
    from qualify_creative.schemas import ContentBrief
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import select, text

    with tenant_session(tenant_id) as session:
        brand_id = session.scalar(select(Brand.id).order_by(Brand.created_at))
    product_id = CatalogService(store=LocalMediaStore(Path("uploaded_files"))).create_product(
        tenant_id=tenant_id,
        brand_id=brand_id,
        user_id=None,
        name="Arepa de queso",
        description="",
        category="",
    )
    repo = PostgresAngleSetRepository()
    set_id = repo.insert_set(
        AngleSetWrite(
            tenant_id=tenant_id,
            brand_id=brand_id,
            product_id=product_id,
            preset_key="escena_producto",
            requested_count=3,
            product_name="Arepa de queso",
            price_label="",
            price_missing=True,
            created_by=user_id,
        )
    )
    angle_ids = repo.insert_angles(
        tenant_id=tenant_id,
        set_id=set_id,
        angles=[
            CreativeAngle(position=n, title=f"Idea {n}", scene="Mesa de madera") for n in (1, 2, 3)
        ],
    )
    drafts = []
    for angle_id in angle_ids:
        draft_id = uuid.uuid4()
        brief = ContentBrief(
            brand_id=brand_id,
            objective=BriefObjective.SALE,
            topic="Arepa de queso",
            image_route=ImageRoute.TEMPLATE_ONLY,
            kind=ContentKind.STATIC_FLYER,
            format=ContentKind.STATIC_FLYER.default_format,
        )
        with tenant_session(tenant_id) as session:
            row = _brief_row(tenant_id, user_id, brief)
            session.add(row)
            session.flush()
            session.execute(
                text(
                    "INSERT INTO content_drafts (id, tenant_id, brief_id, brand_id, status)"
                    " VALUES (:d, :t, :brief, :b, 'drafting')"
                ),
                {"d": draft_id, "t": tenant_id, "brief": row.id, "b": brand_id},
            )
        key = f"t/{tenant_id}/generated/{draft_id}/r1/slide-1.jpg"
        PostgresContentRepository().finish_generation(
            tenant_id=tenant_id,
            draft_id=draft_id,
            brand_id=brand_id,
            new_status="generated",
            failure_reason=None,
            variants=(
                VariantWrite(
                    ordinal=0,
                    copy={"hook": "Hola", "caption": "Ven hoy", "cta": "Pide ya", "hashtags": []},
                    fidelity={},
                    model_id="claude-test",
                    model_revision="",
                ),
            ),
            usage=(),
            spent_usd=Decimal(0),
            media=(
                MediaWrite(
                    position=0,
                    media_type="image",
                    media_url=key,
                    object_key=key,
                    width=1080,
                    height=1350,
                    aspect_ratio="4:5",
                    model_id="seedream-test",
                    provider="seedream",
                    params={"composer": "layer_still"},
                    content_type="image/jpeg",
                    ai_generated=True,
                    rendered_prompt="scene",
                ),
            ),
        )
        repo.update_angle(
            tenant_id=tenant_id, angle_id=angle_id, status=ANGLE_QUEUED, draft_id=draft_id
        )
        drafts.append(draft_id)
    repo.update_set(tenant_id=tenant_id, set_id=set_id, status=SET_COMPLETED)
    with tenant_session(tenant_id) as session:
        assert session.get(orm.CreativeAngleSet, set_id) is not None
    return drafts


def _change_image(tenant_id: uuid.UUID, draft_id: uuid.UUID) -> None:
    """What another tab does when it changes the words: the slide moves to a new still."""
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import text

    with tenant_session(tenant_id) as session:
        session.execute(
            text("UPDATE image_assets SET object_key = object_key || '-v2' WHERE draft_id = :d"),
            {"d": draft_id},
        )


def test_a_changed_image_is_refused_in_sight_on_a_phone(app_server: str, signed_up_page) -> None:  # noqa: ANN001
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import text

    page = signed_up_page
    tenant_id = page._qualify_e2e_tenant_id
    drafts = _seed(tenant_id, page._qualify_e2e_user_id)
    page.set_viewport_size({"width": 375, "height": 700})
    page.goto(f"{app_server}/create?modo=variaciones")
    page.get_by_text("Arepa de queso").first.click()
    approve = page.get_by_role("button", name=re.compile("^Aprobar$")).last
    expect(approve).to_be_visible()
    _change_image(tenant_id, drafts[-1])
    approve.scroll_into_view_if_needed()

    approve.click()

    expect(page.get_by_text(_REASON)).to_be_in_viewport()
    with tenant_session(tenant_id) as session:
        status = session.scalar(
            text("SELECT status FROM content_drafts WHERE id = :d"), {"d": drafts[-1]}
        )
    assert status == "generated"
