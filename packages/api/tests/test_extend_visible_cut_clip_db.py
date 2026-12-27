"""m-25399878 against Postgres: under a Clip with AI parts, `DbPreviousParts` reads what the
Clip plays of the previous part — as the owning business (RLS), and only with the switch on.

No vendor is called."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_creative.schemas import SourceSegment, VideoPartPlan
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api.creative import clip_ai_parts as cap
from qualify_api.creative import models as orm
from qualify_api.creative.media import MediaWrite
from qualify_api.creative.part_extend import (
    EXTEND_CUT_SWITCH,
    WHOLE_FILE,
    DbPreviousParts,
)

from .test_clip_ai_parts_db import _clip, _create
from .test_clip_ai_parts_db import _world as _parts_world

pytestmark = pytest.mark.db


def _made(world: dict[str, Any], part: UUID) -> str:
    from decimal import Decimal

    tenant, repo = world["tenant"], world["service"]._content.repository  # noqa: SLF001
    key = f"t/{tenant}/generated/{part}/r1/video.mp4"
    meta = {"mode": "reference", "seconds": 5, "generation_seconds": 5, "raw_key": key}
    repo.finish_generation(
        tenant_id=tenant,
        draft_id=part,
        brand_id=world["brand"],
        new_status="generated",
        failure_reason=None,
        variants=(),
        usage=(),
        spent_usd=Decimal("0"),
        media=(
            MediaWrite(
                position=0,
                media_type="video",
                media_url=key,
                object_key=key,
                width=480,
                height=854,
                aspect_ratio="9:16",
                model_id="dreamina-seedance-2-0",
                provider="seedance",
                params={"duration_seconds": 5.0, "part": meta},
            ),
        ),
        expected_revision=1,
    )
    return key


def _assembled_clip(world: dict[str, Any]) -> tuple[UUID, tuple[UUID, ...]]:
    """A Clip with two AI parts, the first made and played cut to 3 s by the recipe only."""
    tenant, content = world["tenant"], world["service"]._content  # noqa: SLF001
    brief = _clip(world["brand"], tenant)
    own = brief.media.segments[0]
    entry = VideoPartPlan(mode="reference", seconds=5, description="La arepa servida")
    brief = brief.model_copy(
        update={
            "media": brief.media.model_copy(
                update={
                    "segments": (
                        own,
                        SourceSegment(kind="ai_part", key="ai_part:0", start_s=0, end_s=5),
                        SourceSegment(kind="ai_part", key="ai_part:1", start_s=0, end_s=5),
                    ),
                    "ai_parts": (entry, entry),
                }
            )
        }
    )
    made = _create(world, brief=brief)
    key = _made(world, made.part_ids[0])
    _made(world, made.part_ids[1])
    store = cap.PostgresAiPartsStore()
    clip = content.repository.get_draft(tenant_id=tenant, draft_id=made.clip_id)
    asked = content.repository.get_brief(tenant_id=tenant, brief_id=clip.brief_id)
    videos = {
        at: store.part_video(tenant_id=tenant, part_id=part)
        for at, part in enumerate(made.part_ids)
    }
    resolved = cap.resolve(asked, videos).brief
    first, second, third = resolved.media.segments
    assert second.key == key
    media = resolved.media.model_copy(
        update={
            "segments": (first, second.model_copy(update={"end_s": 3.0}), third),
            "derived_from_brief_id": clip.brief_id,
        }
    )
    content.repository.replace_brief(
        tenant_id=tenant,
        draft_id=made.clip_id,
        user_id=world["user"],
        brief=resolved.model_copy(update={"media": media}),
    )
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE content_drafts SET status = 'drafting' WHERE id = :p"),
            {"p": made.part_ids[1]},
        )
    return made.clip_id, made.part_ids


def test_it_reads_the_clips_stretch_only_with_the_switch_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _parts_world(monkeypatch)
    tenant = world["tenant"]
    _clip_id, (_first, second) = _assembled_clip(world)
    lookup = DbPreviousParts()

    def never(**_kwargs: Any) -> None:
        raise AssertionError("read with the switch off")

    with monkeypatch.context() as off:
        off.setattr(cap, "stretch_before", never)
        found = lookup(tenant_id=tenant, draft_id=second)
    assert found.state == "ready" and found.source.visible is None

    monkeypatch.setenv(EXTEND_CUT_SWITCH, "on")
    found = lookup(tenant_id=tenant, draft_id=second)
    assert found.source.visible == (0.0, 3.0)
    assert lookup(tenant_id=uuid4(), draft_id=second).state == "missing"  # RLS

    def broken(**_kwargs: Any) -> None:
        raise RuntimeError("no database")

    monkeypatch.setattr(cap, "stretch_before", broken)
    assert lookup(tenant_id=tenant, draft_id=second).source.visible == WHOLE_FILE


def test_it_never_waits_for_the_clips_row(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(EXTEND_CUT_SWITCH, "on")
    world = _parts_world(monkeypatch)
    tenant = world["tenant"]
    clip_id, (_first, second) = _assembled_clip(world)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with tenant_session(tenant) as holder:  # released before the pool waits for its thread
            holder.execute(
                text("SELECT 1 FROM content_drafts WHERE id = :c FOR UPDATE"), {"c": clip_id}
            )
            asked = pool.submit(DbPreviousParts(), tenant_id=tenant, draft_id=second)
            found = asked.result(timeout=20)
    assert found.source.visible == (0.0, 3.0)


def test_a_failed_clip_is_only_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(EXTEND_CUT_SWITCH, "on")
    world = _parts_world(monkeypatch)
    tenant = world["tenant"]
    clip_id, (_first, second) = _assembled_clip(world)
    loose = uuid4()
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE content_drafts SET status = 'failed' WHERE id = :c"), {"c": clip_id}
        )
        # a file with no version: what a locking read of a failed piece would snapshot
        session.add(
            orm.ImageAsset(
                id=loose,
                tenant_id=tenant,
                draft_id=clip_id,
                media_url="clip.mp4",
                object_key="clip.mp4",
                media_type="video",
                provider="local",
                model_id="local",
                params={},
            )
        )

    def state() -> tuple[object, ...]:
        with tenant_session(tenant) as session:
            row = session.execute(
                text("SELECT active_version_id, updated_at FROM content_drafts WHERE id = :c"),
                {"c": clip_id},
            ).one()
            version = session.scalar(
                text("SELECT version_id FROM image_assets WHERE id = :a"), {"a": loose}
            )
            versions = session.scalar(
                text("SELECT count(*) FROM piece_versions WHERE draft_id = :c"), {"c": clip_id}
            )
        return (*row, version, versions)

    before = state()
    found = DbPreviousParts()(tenant_id=tenant, draft_id=second)
    assert found.source.visible == (0.0, 3.0)
    assert state() == before
