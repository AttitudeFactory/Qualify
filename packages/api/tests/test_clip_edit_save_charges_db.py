"""m-25389196 against Postgres: an AI part (or a made avatar) the owner takes out of the
video by saving it is neither charged, nor finished at 1080p, nor held — and only when its
video sounds nowhere in the Clip. No vendor, no render, no R2."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from typing import Any
from uuid import UUID

import pytest
from qualify_creative.schemas import SourceSegment, VideoPartPlan
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api.creative import clip_avatar as ca
from qualify_api.creative import clip_final as cf
from qualify_api.creative.creations import NotEnoughCreations
from qualify_api.creative.media import MediaOutcome
from qualify_api.creative.video_pipeline.recipe import CLIP_BLOCK_TRANSITIONS_SWITCH

from .test_clip_ai_parts_db import _avatar, _clip, _world
from .test_clip_edit_save_db import _approve, _brief, _laid, _new_version_made, _save
from .test_clip_mixed_db import (
    _assembled,
    _drain_month_to,
    _final_jobs,
    _key,
    _rows_of,
)

pytestmark = pytest.mark.db


def _made_three(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """A mixed Clip with the owner's stretch, an avatar and three AI parts, assembled."""
    monkeypatch.setenv(ca.PRESENTER_SWITCH, "on")
    monkeypatch.setenv(CLIP_BLOCK_TRANSITIONS_SWITCH, "on")
    world = _world(monkeypatch)
    tenant, brand = world["tenant"], world["brand"]
    base = _clip(brand, tenant)
    blocks = tuple(
        SourceSegment(kind="ai_part", key=f"ai_part:{n}", start_s=0, end_s=5) for n in range(3)
    )
    media = base.media.model_copy(
        update={
            "segments": (
                SourceSegment(key=f"uploads/{tenant}/a.mp4", start_s=0, end_s=4, speed=1),
                *blocks,
            ),
            "ai_parts": tuple(
                VideoPartPlan(mode="reference", seconds=5, description=f"La arepa {n}")
                for n in range(3)
            ),
        }
    )
    made = world["service"].create_clip_with_ai_parts(
        tenant_id=tenant,
        brand_id=brand,
        user_id=world["user"],
        brief=base.model_copy(update={"media": media}),
        avatar_blocks=(_avatar(at=1),),
    )
    content = world["service"]._content  # noqa: SLF001
    world = {**world, "made": made, "content": content, "repo": content.repository}
    _assembled(world)
    _laid(world)
    return world


def _sql(tenant: UUID, statement: str, **params: Any) -> None:
    with tenant_session(tenant) as session:
        session.execute(text(statement), params)


def _without(world: dict[str, Any], part: UUID) -> None:
    """Save the Clip without the stretch of `part`, and the new version comes out."""
    key = _key(world["tenant"], part)
    segments = [s for s in _brief(world).media.segments if s.key != key]
    segments[0] = segments[0].model_copy(update={"transition_in": None})
    _save(world, segments)
    _new_version_made(world)


def _shown(world: dict[str, Any], **more: Any) -> int:
    """What the screen says approving uses (seconds)."""
    found = world["content"].approval_videos(
        tenant_id=world["tenant"], draft_id=world["made"].clip_id, **more
    )
    return 0 if found is None else int(found[0])


def _left(world: dict[str, Any]) -> int:
    ledger = world["content"].creations
    return int(ledger.balance(tenant_id=world["tenant"], brand_id=world["brand"]).videos_left)


def _charged(world: dict[str, Any]) -> dict[UUID, int]:
    made, tenant = world["made"], world["tenant"]
    return {d: _rows_of(tenant, d).videos for d in (*made.part_ids, *made.block_ids)}


def _children_of_final(world: dict[str, Any]) -> list[str]:
    (video,) = [
        m
        for m in world["repo"].media_for(tenant_id=world["tenant"], draft_id=world["made"].clip_id)
        if m.media_type == "video"
    ]
    return list(video.params["draft"]["children"])


def _refused_as_today(world: dict[str, Any]) -> None:
    with pytest.raises(ca.ClipAvatarRefused) as refused:
        _approve(world)
    assert refused.value.code == cf.CHILDREN_CHANGED
    assert set(_charged(world).values()) == {0}
    assert _final_jobs(world["tenant"], world["made"]) == {}


def test_a_part_taken_out_is_neither_charged_nor_finished_nor_waited_for(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _made_three(monkeypatch)
    tenant, made, content = world["tenant"], world["made"], world["content"]
    first, second, third = made.part_ids
    (block,) = made.block_ids
    _without(world, third)
    shown, left = _shown(world), _left(world)
    _approve(world)
    assert left - _left(world) == shown
    assert _charged(world) == {first: 1, second: 1, third: 0, block: 1}
    assert _final_jobs(tenant, made) == {first: 1, second: 1}
    assert _children_of_final(world) == [str(first), str(second)]
    # both finals kept: the assembly goes on, with no 1080p of the third to wait for
    for part in (first, second):
        _sql(
            tenant,
            "UPDATE image_assets SET params = jsonb_set(params, '{draft}', (params->'draft') || "
            "CAST(:b AS jsonb)) WHERE draft_id = :d",
            d=part,
            b=json.dumps({"status": "part_final", "part_final_key": _key(tenant, part) + ".1080"}),
        )
    asked: list[Any] = []

    def assemble(**kwargs: Any) -> tuple[MediaOutcome, str]:
        asked.append(kwargs["brief"])
        return MediaOutcome(failure="render_error"), "digest"

    monkeypatch.setattr(content._media, "assemble_clip_final", assemble, raising=False)  # noqa: SLF001
    content.run_clip_final(tenant_id=tenant, clip_id=made.clip_id)
    assert len(asked) == 1


def test_a_clip_with_nothing_taken_out_charges_as_before(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _made_three(monkeypatch)
    made = world["made"]
    shown, left = _shown(world), _left(world)
    _approve(world)
    assert left - _left(world) == shown
    assert set(_charged(world).values()) == {1}
    assert _final_jobs(world["tenant"], made) == {part: 1 for part in made.part_ids}


def test_a_part_whose_kept_1080p_sounds_is_charged(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _made_three(monkeypatch)
    tenant, third = world["tenant"], world["made"].part_ids[2]
    final = _key(tenant, third) + ".1080"
    _sql(
        tenant,
        "UPDATE image_assets SET params = jsonb_set(params, '{draft,part_final_key}', "
        "to_jsonb(CAST(:k AS text))) WHERE draft_id = :d",
        d=third,
        k=final,
    )
    brief = _brief(world)
    segments = tuple(
        s.model_copy(update={"key": final}) if s.key == _key(tenant, third) else s
        for s in brief.media.segments
    )
    record = world["repo"].get_draft(tenant_id=tenant, draft_id=world["made"].clip_id)
    world["repo"].replace_brief(
        tenant_id=tenant,
        draft_id=record.id,
        user_id=world["user"],
        brief=brief.model_copy(
            update={"media": brief.media.model_copy(update={"segments": segments})}
        ),
    )
    _laid(world)
    _approve(world)
    assert _charged(world)[third] == 1


@pytest.mark.parametrize("unknown", ["another version", "no file", "no stretches recorded"])
def test_a_part_is_never_left_out_without_knowing(
    monkeypatch: pytest.MonkeyPatch, unknown: str
) -> None:
    world = _made_three(monkeypatch)
    tenant, third = world["tenant"], world["made"].part_ids[2]
    if unknown == "another version":
        # the Clip still plays it, from a version of the part that is not the active one
        world["repo"].bump_revision(tenant_id=tenant, draft_id=third)
        _sql(tenant, "UPDATE content_drafts SET active_version_id = NULL WHERE id = :d", d=third)
    elif unknown == "no file":
        _without(world, third)
        _sql(tenant, "UPDATE image_assets SET object_key = NULL WHERE draft_id = :d", d=third)
    else:
        _without(world, third)
        _sql(
            tenant,
            "UPDATE image_assets SET params = params #- '{local,segments}' WHERE draft_id = :d",
            d=world["made"].clip_id,
        )
    _refused_as_today(world)


def test_a_part_approved_before_and_taken_out_is_not_charged_nor_asked_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _made_three(monkeypatch)
    tenant, made, content = world["tenant"], world["made"], world["content"]
    first, second, third = made.part_ids
    _approve(world)
    content.reject(tenant_id=tenant, draft_id=made.clip_id, reason="otra", user_id=world["user"])
    children = (*made.part_ids, *made.block_ids)
    rows = {d: _rows_of(tenant, d) for d in children}
    jobs = _final_jobs(tenant, made)
    _without(world, third)
    _approve(world)  # the third's final, still on its way, is not waited for
    assert {d: _rows_of(tenant, d) for d in children} == rows
    assert _final_jobs(tenant, made) == jobs
    assert _children_of_final(world) == [str(first), str(second)]


def _first_version(world: dict[str, Any]) -> UUID:
    with tenant_session(world["tenant"]) as session:
        return session.scalar(
            text("SELECT id FROM piece_versions WHERE draft_id = :d ORDER BY revision LIMIT 1"),
            {"d": world["made"].clip_id},
        )


def test_using_the_version_before_brings_the_part_back_charged_and_finished(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _made_three(monkeypatch)
    tenant, made, content = world["tenant"], world["made"], world["content"]
    third = made.part_ids[2]
    _without(world, third)
    without = _shown(world)
    version = _first_version(world)
    shown, left = _shown(world, version_id=version), _left(world)
    assert shown > without
    (variant,) = _variants_of(world, version)
    content.approve_version(
        tenant_id=tenant,
        draft_id=made.clip_id,
        version_id=version,
        variant_id=variant,
        user_id=world["user"],
    )
    assert left - _left(world) == shown
    assert _charged(world)[third] == 1
    assert _final_jobs(tenant, made)[third] == 1


def _variants_of(world: dict[str, Any], version: UUID) -> list[UUID]:
    with tenant_session(world["tenant"]) as session:
        return list(
            session.scalars(
                text("SELECT id FROM copy_variants WHERE version_id = :v"), {"v": version}
            )
        )


def _held(world: dict[str, Any]) -> tuple[int, int]:
    return ca.PostgresClipAvatarStore().pending_block_seconds(
        tenant_id=world["tenant"], brand_id=world["brand"]
    )


def test_a_made_avatar_taken_out_holds_nothing_until_it_plays_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _made_three(monkeypatch)
    tenant, made, content = world["tenant"], world["made"], world["content"]
    (block,) = made.block_ids
    held = _held(world)
    assert held[0] == 1 and held[1] > 0
    _without(world, block)
    assert _held(world) == (0, 0)
    # one being made again holds while it is
    _sql(tenant, "UPDATE content_drafts SET status = 'drafting' WHERE id = :d", d=block)
    assert _held(world) == held
    _sql(tenant, "UPDATE content_drafts SET status = 'generated' WHERE id = :d", d=block)
    content.restore_version(
        tenant_id=tenant, draft_id=made.clip_id, version_id=_first_version(world)
    )
    assert _held(world) == held
    _drain_month_to(world, 1)
    with pytest.raises(NotEnoughCreations):
        _approve(world)
    assert _rows_of(tenant, block).videos == 0


def test_a_made_avatar_not_placed_yet_still_holds(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _made_three(monkeypatch)
    tenant, block = world["tenant"], world["made"].block_ids[0]
    # as if it were made and never placed: nor the recipe nor any video of the Clip has it
    brief = _brief(world)
    segments = tuple(s for s in brief.media.segments if s.key != _key(tenant, block))
    record = world["repo"].get_draft(tenant_id=tenant, draft_id=world["made"].clip_id)
    world["repo"].replace_brief(
        tenant_id=tenant,
        draft_id=record.id,
        user_id=world["user"],
        brief=brief.model_copy(
            update={"media": brief.media.model_copy(update={"segments": segments})}
        ),
    )
    _laid(world)
    assert _held(world)[0] == 1


def test_approving_twice_at_once_charges_once(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _made_three(monkeypatch)
    tenant, made = world["tenant"], world["made"]
    first, second, third = made.part_ids
    _without(world, third)
    shown, left = _shown(world), _left(world)
    gate = Barrier(2)

    def tap() -> None:
        gate.wait(timeout=10)
        _approve(world)

    with ThreadPoolExecutor(max_workers=2) as pool:
        for done in [pool.submit(tap), pool.submit(tap)]:
            done.result(timeout=60)
    assert left - _left(world) == shown
    assert _final_jobs(tenant, made) == {first: 1, second: 1}


def test_retrying_a_final_never_asks_for_the_part_taken_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _made_three(monkeypatch)
    tenant, made, content = world["tenant"], world["made"], world["content"]
    first, _second, third = made.part_ids
    _without(world, third)
    _approve(world)
    _sql(
        tenant,
        "UPDATE image_assets SET params = jsonb_set(params, '{draft,status}', '\"failed\"') "
        "WHERE draft_id = :d",
        d=first,
    )
    _sql(tenant, "UPDATE creative_jobs SET status = 'failed' WHERE draft_id = :d", d=first)
    content.retry_final(tenant_id=tenant, draft_id=made.clip_id)
    assert third not in _final_jobs(tenant, made)
    assert _rows_of(tenant, third).videos == 0
