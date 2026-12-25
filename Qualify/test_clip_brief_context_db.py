"""`db`-marked: what the detail reads of a Clip's brief about its avatars (m-25112921),
against the test Postgres — a planned brief, the one the worker derives from it, one without
avatars, and nothing for another business."""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest
from qualify_api.auth import start_brand_kit_draft
from qualify_api.creative.service import PostgresContentRepository
from qualify_creative.enums import ContentFormat, ContentKind
from qualify_creative.schemas import ClipAvatarSlot, ContentBrief, MediaInputs, SourceSegment
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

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


def _brief_id(tenant: UUID, brand: UUID, user: UUID, **media: object) -> UUID:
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
                **media,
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
    with tenant_session(tenant) as session:
        return session.execute(
            text("SELECT brief_id FROM content_drafts WHERE id = :d"), {"d": draft}
        ).scalar_one()


def test_the_flags_follow_the_brief_and_the_one_it_came_from() -> None:
    tenant, brand, user = _business()
    planned = _brief_id(
        tenant,
        brand,
        user,
        clip_avatar_plan=(ClipAvatarSlot(slot=1, at=1, seconds_estimate=4),),
    )
    derived = _brief_id(tenant, brand, user, derived_from_brief_id=planned)
    plain = _brief_id(tenant, brand, user)

    def flags(brief: UUID, as_tenant: UUID = tenant) -> tuple[bool, bool]:
        return provider._brief_context(as_tenant, brief, brand, avatars=True)[2:]

    assert flags(planned) == (True, False)
    assert flags(derived) == (True, False)
    assert flags(plain) == (False, False)
    other, _, _ = _business()
    assert flags(planned, other) == (False, False)
    assert flags(derived, other) == (False, False)
