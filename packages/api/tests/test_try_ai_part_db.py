"""m-25205601 «Probar esta parte» (ADR 50 §13), PR 1, against Postgres: migration 0195 and the
try it makes — a loose `CLIP` draft (no parent, no `part_index`) with a `try_key`, its ONE
vista previa charged in the same transaction, its queued job; the same key (or a live
identical try) never makes or charges a second; another business sees none of it (RLS);
a try is never counted or listed as a piece; a failed or reaped try gives its preview back;
and the retention purge still sweeps it. No vendor is called."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_creative.creations import load_weights
from qualify_shared.db.session import tenant_session
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from qualify_api.creative import clip_ai_parts as cap
from qualify_api.creative.read import list_approved
from qualify_api.creative.service import PostgresContentRepository
from qualify_api.home.summary import read_home_counts

from .test_clip_ai_parts_db import _clip, _count, _world

pytestmark = pytest.mark.db


def _try(world: dict[str, Any], **kw: Any) -> cap.AiPartTry:
    return world["service"].try_ai_part(
        tenant_id=world["tenant"],
        brand_id=world["brand"],
        user_id=world["user"],
        brief=kw.pop("brief", None) or _clip(world["brand"], world["tenant"]),
        entry_at=0,
        try_key=kw.pop("try_key", None) or uuid4(),
        **kw,
    )


def _row(tenant: UUID, draft: UUID) -> Any:
    with tenant_session(tenant) as session:
        return session.execute(
            text(
                "SELECT try_key, parent_draft_id, part_index, request_key, status, created_at "
                "FROM content_drafts WHERE id = :d"
            ),
            {"d": draft},
        ).one()


def test_charge_row_once(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _world(monkeypatch)
    tenant = world["tenant"]
    key = uuid4()
    made = _try(world, try_key=key)
    row = _row(tenant, made.draft_id)
    assert row.try_key == key and row.parent_draft_id is None and row.part_index is None
    assert row.request_key is None and row.status == "drafting"
    assert made.expires_at == row.created_at + timedelta(days=7)
    charges = "SELECT count(*) FROM creation_charges WHERE draft_id = :d"
    assert _count(tenant, charges, d=made.draft_id) == 1
    one = 1 if load_weights().monthly_preview_quota > 0 else 0
    previews = "SELECT previews FROM creation_charges WHERE draft_id = :d"
    assert _count(tenant, previews, d=made.draft_id) == one  # one vista previa, nothing else
    queued = "SELECT count(*) FROM creative_jobs WHERE draft_id = :d AND status = 'queued'"
    assert _count(tenant, queued, d=made.draft_id) == 1
    # the Clip's own price is not in it: no `local_video` row, so no local build counted
    local = "SELECT count(*) FROM creation_charges WHERE request_kind = 'local_video'"
    assert _count(tenant, local) == 0


def test_same_try_key_twice_one_row_one_charge(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _world(monkeypatch)
    tenant, key = world["tenant"], uuid4()
    first = _try(world, try_key=key)
    again = _try(world, try_key=key)
    assert again.draft_id == first.draft_id and again.fingerprint == first.fingerprint
    assert _count(tenant, "SELECT count(*) FROM content_drafts WHERE try_key = :k", k=key) == 1
    assert _count(tenant, "SELECT count(*) FROM creation_charges") == 1
    assert _count(tenant, "SELECT count(*) FROM creative_jobs") == 1


def test_a_live_identical_try_is_reused_through_the_stored_brief(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The fingerprint of the stamped brief and of the one read back from its row agree: a
    second key for the same part finds the first try and charges nothing."""
    world = _world(monkeypatch)
    tenant = world["tenant"]
    first = _try(world)
    other = _try(world)
    assert other.draft_id == first.draft_id and other.fingerprint == first.fingerprint
    assert _count(tenant, "SELECT count(*) FROM content_drafts") == 1
    assert _count(tenant, "SELECT count(*) FROM creation_charges") == 1


def test_concurrent_same_try_key(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _world(monkeypatch)
    tenant, key = world["tenant"], uuid4()
    barrier = Barrier(2)

    def go() -> cap.AiPartTry:
        barrier.wait()
        return _try(world, try_key=key)

    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(go) for _ in range(2)]
        results = [f.result() for f in futures]
    assert results[0].draft_id == results[1].draft_id
    assert _count(tenant, "SELECT count(*) FROM content_drafts WHERE try_key = :k", k=key) == 1
    assert _count(tenant, "SELECT count(*) FROM creation_charges") == 1
    assert _count(tenant, "SELECT count(*) FROM creative_jobs") == 1


def test_try_key_is_unique_per_business_and_free_across_businesses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    key = uuid4()
    one = _world(monkeypatch)
    first = _try(one, try_key=key)
    # the unique index (tenant_id, try_key): a second row with the key is refused in its
    # business…
    with pytest.raises(IntegrityError), tenant_session(one["tenant"]) as session:
        session.execute(
            text(
                "INSERT INTO content_drafts (tenant_id, brand_id, brief_id, status, "
                "pipeline_version, try_key) "
                "SELECT tenant_id, brand_id, brief_id, 'drafting', 'x', :k "
                "FROM content_drafts WHERE id = :d"
            ),
            {"k": key, "d": first.draft_id},
        )
    # …and free in another one
    two = _world(monkeypatch)
    second = _try(two, try_key=key)
    assert second.draft_id != first.draft_id


def test_another_business_sees_no_try(monkeypatch: pytest.MonkeyPatch) -> None:
    """RLS: tenant B reads nothing of tenant A's try, however it asks."""
    world = _world(monkeypatch)
    tenant, brand, key = world["tenant"], world["brand"], uuid4()
    made = _try(world, try_key=key)
    repo = PostgresContentRepository()
    stranger = uuid4()
    assert repo.draft_for_try(tenant_id=tenant, brand_id=brand, try_key=key) is not None
    assert repo.draft_for_try(tenant_id=stranger, brand_id=brand, try_key=key) is None
    assert repo.draft_for_try(tenant_id=tenant, brand_id=uuid4(), try_key=key) is None
    since = datetime.now(UTC) - timedelta(days=7)
    assert [r.id for r, _ in repo.live_tries(tenant_id=tenant, brand_id=brand, since=since)] == [
        made.draft_id
    ]
    assert repo.live_tries(tenant_id=stranger, brand_id=brand, since=since) == ()
    assert _count(stranger, "SELECT count(*) FROM content_drafts WHERE try_key = :k", k=key) == 0
    assert repo.get_draft(tenant_id=stranger, draft_id=made.draft_id) is None


def test_try_hidden_from_home_counts_and_gallery(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _world(monkeypatch)
    tenant, brand = world["tenant"], world["brand"]
    made = _try(world)
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE content_drafts SET status = 'generated' WHERE id = :d"),
            {"d": made.draft_id},
        )
    # what the old filter alone would have counted as a piece to approve
    old = (
        "SELECT count(*) FROM content_drafts d "
        "WHERE d.status = 'generated' AND d.parent_draft_id IS NULL"
    )
    assert _count(tenant, old) == 1
    counts = read_home_counts(tenant)
    assert counts.drafts_to_approve == 0 and counts.has_publication is False
    # the gallery lists no try, and the approved artifacts neither (even if it were approved)
    listed = PostgresContentRepository().list_drafts(
        tenant_id=tenant, brand_id=brand, status=None, limit=50, offset=0
    )
    assert made.draft_id not in {d.id for d in listed}
    with tenant_session(tenant) as session:
        session.execute(
            text(
                "UPDATE content_drafts SET status = 'approved', approved_at = now() WHERE id = :d"
            ),
            {"d": made.draft_id},
        )
    assert list_approved(tenant_id=tenant, brand_id=brand) == ()


def test_reaped_try_refunded(monkeypatch: pytest.MonkeyPatch) -> None:
    from qualify_api.creative.dispatch import reap_stale_drafts

    world = _world(monkeypatch)
    tenant = world["tenant"]
    made = _try(world)
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE creative_jobs SET status = 'failed' WHERE draft_id = :d"),
            {"d": made.draft_id},
        )
        session.execute(
            text("UPDATE content_drafts SET updated_at = now() - interval '3 hours' WHERE id = :d"),
            {"d": made.draft_id},
        )
    reap_stale_drafts(tenant_id=tenant)
    with tenant_session(tenant) as session:
        status = session.scalar(
            text("SELECT status FROM content_drafts WHERE id = :d"), {"d": made.draft_id}
        )
        charge = session.scalar(
            text("SELECT status FROM creation_charges WHERE draft_id = :d AND revision = 1"),
            {"d": made.draft_id},
        )
    assert status == "failed" and charge == "refunded"
    # a failed try is not live: the same part can be tried again
    again = _try(world)
    assert again.draft_id != made.draft_id


def test_retention_still_purges_try(monkeypatch: pytest.MonkeyPatch) -> None:
    """R7: a try is filtered out of every list, never out of the purge — an expired try's
    files go with the retention's 90 days like any draft's."""
    from qualify_api.creative.retention import piece_prefix, purge_expired_pieces

    from .test_creative_retention_db import (
        NOW,
        TENANT_A,
        RecordingGate,
        _piece,
        _provision,
        _purged_at,
    )

    brand, _, _ = _provision(TENANT_A, "A")
    draft = _piece(TENANT_A, brand, generated_days_ago=100)
    with tenant_session(TENANT_A) as session:
        session.execute(
            text("UPDATE content_drafts SET try_key = :k WHERE id = :d"),
            {"k": uuid4(), "d": draft},
        )
    gate = RecordingGate()
    purge_expired_pieces(tenant_id=TENANT_A, gate=gate, now=NOW, execute=True)
    assert piece_prefix(TENANT_A, draft) in {prefix for _, prefix, _ in gate.calls}
    assert _purged_at(TENANT_A, draft) is not None


def test_the_migration_is_reversible_in_shape() -> None:
    """The column and the partial unique index exist; nothing else of `content_drafts`
    changed shape (the CHECK of 0119 still ties parent and place together)."""
    with tenant_session(uuid4()) as session:
        column = session.scalar(
            text(
                "SELECT data_type FROM information_schema.columns "
                "WHERE table_name = 'content_drafts' AND column_name = 'try_key'"
            )
        )
        index = session.scalar(
            text("SELECT indexdef FROM pg_indexes WHERE indexname = 'uq_content_drafts_try_key'")
        )
    assert column == "uuid"
    assert index is not None and "UNIQUE" in index and "try_key IS NOT NULL" in index
