"""`db`-marked tests of «Usada en» (m-25264116, `catalog.business_media_uses`) against the
compose Postgres: a medium used by two publications lists both, newest first; an unused
one lists nothing; another tenant's medium (same id, same key shape) is invisible; a
part counts for its parent piece; a layer's `base_media_ref` counts too. Rows only."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session
from sqlalchemy import select, text

from qualify_api.catalog.business_media_uses import media_uses, pieces_using
from qualify_api.creative import models as creative
from qualify_api.tenancy.models import Brand, Tenant

pytestmark = pytest.mark.db

TENANT_A = UUID("a0000000-0000-4000-8000-000025264116")
TENANT_B = UUID("b0000000-0000-4000-8000-000025264116")
T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def _brand(tenant_id: UUID) -> UUID:
    with admin_session() as session:
        if session.get(Tenant, tenant_id) is None:
            session.add(
                Tenant(
                    id=tenant_id,
                    name=f"uses-{tenant_id}",
                    country="CO",
                    timezone="America/Bogota",
                    currency="COP",
                )
            )
            session.flush()
        brand = session.scalar(select(Brand).where(Brand.tenant_id == tenant_id))
        if brand is None:
            brand = Brand(tenant_id=tenant_id, name="uses-brand")
            session.add(brand)
            session.flush()
        return brand.id


def _piece(
    tenant_id: UUID,
    brand_id: UUID,
    *,
    title: str,
    created_at: datetime,
    media: dict | None = None,
    parent_id: UUID | None = None,
    removed_at: datetime | None = None,
) -> UUID:
    with tenant_session(tenant_id) as session:
        brief = creative.ContentBrief(
            tenant_id=tenant_id,
            brand_id=brand_id,
            objective="sale",
            topic=title,
            platform="instagram",
            format="feed_4_5",
            intent="organic",
            content_type="promotion",
            image_route="from_upload",
            media=media or {},
        )
        session.add(brief)
        session.flush()
        draft = creative.ContentDraft(
            tenant_id=tenant_id,
            brief_id=brief.id,
            brand_id=brand_id,
            status="generated",
            pipeline_version="test",
            title=title,
            parent_draft_id=parent_id,
            part_index=1 if parent_id else None,
            part_removed_at=removed_at,
            part_removed_by=uuid4() if removed_at else None,
            created_at=created_at,
        )
        session.add(draft)
        session.flush()
        return draft.id


def _slides(tenant_id: UUID, media_id: UUID) -> dict:
    key = f"gallery/{tenant_id}/{media_id}/photo.jpg"
    return {
        "slides": [
            {
                "source": "gallery",
                "object_key": key,
                "gallery_origin": "business",
                "gallery_media_id": str(media_id),
            }
        ]
    }


def test_two_publications_are_listed_newest_first_and_unused_is_empty() -> None:
    brand = _brand(TENANT_A)
    used, unused = uuid4(), uuid4()
    first = _piece(TENANT_A, brand, title="Primera", created_at=T0, media=_slides(TENANT_A, used))
    second = _piece(
        TENANT_A,
        brand,
        title="Segunda",
        created_at=T0 + timedelta(days=1),
        media=_slides(TENANT_A, used),
    )
    _piece(TENANT_A, brand, title="Otra", created_at=T0, media=_slides(TENANT_A, uuid4()))

    uses = media_uses(tenant_id=TENANT_A, media_id=used)

    assert [u.post_id for u in uses] == [second, first]
    assert [u.title for u in uses] == ["Segunda", "Primera"]
    assert uses[0].detail_href == f"/drafts/{second}"
    assert uses[0].lifecycle_status == "generated"
    assert media_uses(tenant_id=TENANT_A, media_id=unused) == ()


def test_another_tenants_medium_is_invisible() -> None:
    brand_a, brand_b = _brand(TENANT_A), _brand(TENANT_B)
    media_id = uuid4()
    _piece(TENANT_B, brand_b, title="De B", created_at=T0, media=_slides(TENANT_B, media_id))
    # a piece of A naming B's folder (not possible through the app) still is not B's use
    _piece(TENANT_A, brand_a, title="Raro", created_at=T0, media=_slides(TENANT_B, media_id))

    assert media_uses(tenant_id=TENANT_A, media_id=media_id) == ()
    assert [u.title for u in media_uses(tenant_id=TENANT_B, media_id=media_id)] == ["De B"]


def test_a_part_counts_for_its_piece_and_a_layer_ref_counts() -> None:
    brand = _brand(TENANT_A)
    clip_video, layered, removed = uuid4(), uuid4(), uuid4()
    root = _piece(TENANT_A, brand, title="Clip", created_at=T0)
    _piece(
        TENANT_A,
        brand,
        title="Parte",
        created_at=T0,
        parent_id=root,
        media={"parts": [{"media_key": f"gallery/{TENANT_A}/{clip_video}/video.mp4"}]},
    )
    assert pieces_using(tenant_id=TENANT_A, media_id=clip_video) == (root,)
    _piece(
        TENANT_A,
        brand,
        title="Parte quitada",
        created_at=T0,
        parent_id=_piece(TENANT_A, brand, title="Otro clip", created_at=T0),
        removed_at=T0,
        media={"parts": [{"media_key": f"gallery/{TENANT_A}/{removed}/video.mp4"}]},
    )
    assert pieces_using(tenant_id=TENANT_A, media_id=removed) == ()

    piece = _piece(TENANT_A, brand, title="Con capa", created_at=T0)
    version_id = uuid4()
    with tenant_session(TENANT_A) as session:
        session.execute(
            text(
                "INSERT INTO piece_versions (id, tenant_id, brand_id, draft_id, revision, status)"
                " VALUES (:v, :t, :b, :d, 1, 'active')"
            ),
            {"v": version_id, "t": TENANT_A, "b": brand, "d": piece},
        )
        spec = {"title": "Capa", "subtitle": "", "blocks": []}
        session.add(
            creative.PieceLayer(
                tenant_id=TENANT_A,
                brand_id=brand,
                draft_id=piece,
                version_id=version_id,
                position=0,
                layout_id="headline_top",
                layout_version=1,
                spec=spec,
                spec_sha256=hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest(),
                source="model",
                model_id="claude-test",
                prompt_version="layer-v1",
                pipeline_version="image-pipeline-v1",
                base_media_ref=f"n:{layered}",
            )
        )
    assert pieces_using(tenant_id=TENANT_A, media_id=layered) == (piece,)
