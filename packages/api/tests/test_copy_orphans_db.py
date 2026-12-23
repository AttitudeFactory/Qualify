"""`db` tests for the cleanup of copies that never became a piece (m-25389671): which
folders have a row is read through RLS (`copy_orphans.piece_rows`), against a gate over
the in-memory store. Never R2."""

from __future__ import annotations

import io
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session
from qualify_shared.objects.gate import ObjectGate
from qualify_shared.objects.memory import MemoryObjectStore
from sqlalchemy import select

from qualify_api.creative import copy_orphans as co
from qualify_api.creative import models as creative
from qualify_api.tenancy.models import Brand, Tenant

pytestmark = pytest.mark.db

# Distinct from every other schema-test module's tenants.
TENANT_A = UUID("a0000000-0000-4000-8000-000025389671")
TENANT_B = UUID("b0000000-0000-4000-8000-000025389671")
EMPTY = UUID("c0000000-0000-4000-8000-000025389671")


def _brand(tenant_id: UUID) -> UUID:
    with admin_session() as session:
        if session.get(Tenant, tenant_id) is None:
            session.add(
                Tenant(
                    id=tenant_id,
                    name=f"copies {tenant_id.hex[:4]}",
                    country="CO",
                    timezone="America/Bogota",
                    currency="COP",
                )
            )
            session.flush()
        brand = session.scalar(select(Brand).where(Brand.tenant_id == tenant_id))
        if brand is None:
            brand = Brand(tenant_id=tenant_id, name="copies")
            session.add(brand)
            session.flush()
        return brand.id


def _piece(tenant_id: UUID, *, status: str = "approved", purged: bool = False) -> UUID:
    brand_id = _brand(tenant_id)
    with tenant_session(tenant_id) as session:
        brief = creative.ContentBrief(
            tenant_id=tenant_id,
            brand_id=brand_id,
            objective="sale",
            topic="Copias",
            platform="instagram",
            format="feed_4_5",
            intent="organic",
            content_type="promotion",
            image_route="template_only",
        )
        session.add(brief)
        session.flush()
        draft = creative.ContentDraft(
            tenant_id=tenant_id,
            brief_id=brief.id,
            brand_id=brand_id,
            status=status,
            pipeline_version="test",
            revision=1,
            approved_revision=1 if status == "approved" else None,
            media_purged_at=datetime.now(UTC) if purged else None,
        )
        session.add(draft)
        session.flush()
        return draft.id


def test_a_row_in_any_state_counts_and_only_for_its_own_business() -> None:
    mine = [
        _piece(TENANT_A),
        _piece(TENANT_A, status="failed"),
        _piece(TENANT_A, status="generated", purged=True),
    ]
    theirs = _piece(TENANT_B)
    assert co.piece_rows(TENANT_A, [*mine, theirs, uuid4()]) == set(mine)


def test_a_business_that_cannot_be_seen_judges_nothing() -> None:
    _brand(EMPTY)
    assert co.piece_rows(uuid4(), ()) is None  # no such business here
    assert co.piece_rows(EMPTY, ()) is None  # no piece to prove the rows are visible


def test_only_the_copy_without_a_row_is_deleted() -> None:
    piece, orphan = _piece(TENANT_A), uuid4()
    store = MemoryObjectStore(locked=False)
    for folder in (piece, orphan):
        store.put(
            f"t/{TENANT_A}/generated/{folder}/copied-r1/local.mp4", io.BytesIO(b"1"), "video/mp4"
        )
    [report] = co.run_copy_orphans(
        [TENANT_A],
        execute=True,
        now=datetime.now(UTC) + timedelta(hours=49),
        gate=ObjectGate(store),
    )
    assert report.deleted == 1
    assert list(store.objects) == [f"t/{TENANT_A}/generated/{piece}/copied-r1/local.mp4"]
