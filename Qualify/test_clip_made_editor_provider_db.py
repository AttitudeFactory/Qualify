"""`db`-marked (m-25389196): what «Editar video» reads of a made Clip against the test
Postgres — its own with the revision, nothing for another business, and why an approved or
an expired one does not open."""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest
from qualify_api.auth import start_brand_kit_draft
from qualify_api.creative.service import PostgresContentRepository
from qualify_creative.enums import ContentFormat, ContentKind
from qualify_creative.schemas import ContentBrief, MediaInputs, SourceSegment
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from . import clip_made_editor_provider as made_provider
from . import creative_provider as provider
from .connections_provider import acting_user_id

pytestmark = pytest.mark.db


def _business() -> tuple[UUID, UUID, UUID]:
    email = f"negocio-{uuid4().hex[:8]}@example.com"
    tenant = start_brand_kit_draft(
        email, country="CO", timezone="America/Bogota", currency="COP"
    ).tenant_id
    brand = provider.default_brand_id(tenant)
    user = acting_user_id(tenant)
    assert brand is not None and user is not None
    return tenant, brand, user


def _made_clip(tenant: UUID, brand: UUID, user: UUID) -> UUID:
    """A Clip of one own video, «Por aprobar» with a done version, at revision 3."""
    source = f"uploads/{tenant}/a.mp4"
    brief = ContentBrief.model_validate(
        {
            "brand_id": brand,
            "objective": "sale",
            "topic": "arepa",
            "image_route": "from_upload",
            "source_media_key": source,
            "kind": ContentKind.CLIP,
            "format": ContentFormat.REELS_9_16,
            "variants_requested": 1,
            "media": MediaInputs(
                clip_reference_mode="local",
                segments=(SourceSegment(key=source, start_s=0, end_s=4, speed=1),),
            ),
        }
    )
    draft = PostgresContentRepository().insert_brief_and_draft(
        tenant_id=tenant,
        user_id=user,
        brief=brief,
        voice_profile_version=1,
        pipeline_version="creative-v1",
    )
    version = uuid4()
    with tenant_session(tenant) as session:
        session.execute(
            text(
                "INSERT INTO piece_versions (id, tenant_id, brand_id, draft_id, revision, status)"
                " VALUES (:v, :t, :b, :d, 3, 'active')"
            ),
            {"v": version, "t": tenant, "b": brand, "d": draft},
        )
        session.execute(
            text(
                "UPDATE content_drafts SET status = 'generated', revision = 3,"
                " active_version_id = :v WHERE id = :d"
            ),
            {"v": version, "d": draft},
        )
    return draft


def _set(tenant: UUID, draft: UUID, assignment: str) -> None:
    with tenant_session(tenant) as session:
        session.execute(text(f"UPDATE content_drafts SET {assignment} WHERE id = :d"), {"d": draft})


def test_an_own_clip_is_read_with_its_revision_and_only_by_its_business() -> None:
    tenant, brand, user = _business()
    clip = _made_clip(tenant, brand, user)

    read = made_provider.read_made_clip(tenant, clip)

    assert read is not None and read.clip is not None
    assert (read.reason, read.revision) == ("", 3)
    assert [block.kind for block in read.clip.blocks] == ["video"]
    other, _, _ = _business()
    assert made_provider.read_made_clip(other, clip) is None


@pytest.mark.parametrize(
    ("assignment", "reason"),
    [("status = 'approved'", "approved"), ("media_purged_at = now()", "purged")],
)
def test_an_approved_or_expired_clip_says_why_it_does_not_open(
    assignment: str, reason: str
) -> None:
    tenant, brand, user = _business()
    clip = _made_clip(tenant, brand, user)
    _set(tenant, clip, assignment)
    try:
        read = made_provider.read_made_clip(tenant, clip)

        assert read is not None
        assert (read.reason, read.clip) == (reason, None)
    finally:
        # a purged row left behind is picked up by other `db` tests
        _set(tenant, clip, "media_purged_at = NULL")
