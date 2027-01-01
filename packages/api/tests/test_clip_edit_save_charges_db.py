"""m-25389196 against Postgres: an AI part (or a made avatar) the owner takes out of the
video by saving it is neither charged, nor finished at 1080p, nor held — and only when its
video sounds nowhere in the Clip. No vendor, no render, no R2."""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier, Event
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from qualify_creative.schemas import SourceSegment, VideoPartPlan
from qualify_shared.db.session import tenant_session
from sqlalchemy import event, text
from sqlalchemy.engine import Engine

from qualify_api.creative import clip_avatar as ca
from qualify_api.creative import clip_final as cf
from qualify_api.creative.clip_ai_part_actions import ClipAiPartActions
from qualify_api.creative.clip_ai_parts import ClipAiPartsRefused
from qualify_api.creative.clip_approved_edit import ClipApprovedEdit
from qualify_api.creative.clip_copy import _refuse_unsupported
from qualify_api.creative.creations import NotEnoughCreations, paid_video_row_sql
from qualify_api.creative.failed_final_discard import failed_final_discardable
from qualify_api.creative.final_orders import _release_expired
from qualify_api.creative.final_recovery import recover_finals
from qualify_api.creative.final_retries import retry_final_asset
from qualify_api.creative.fsm import InvalidTransition
from qualify_api.creative.job_queue import FINISH_FAILED
from qualify_api.creative.media import MediaOutcome
from qualify_api.creative.pieces import PARTS_WITH_A_FAILED_FINAL, final_failed_piece
from qualify_api.creative.service import ContentService
from qualify_api.creative.video_pipeline.recipe import CLIP_BLOCK_TRANSITIONS_SWITCH

from .test_clip_ai_parts_db import _avatar, _clip, _world
from .test_clip_edit_save_db import (
    _approve,
    _brief,
    _laid,
    _new_version_made,
    _revision,
    _save,
)
from .test_clip_mixed_db import (
    _assembled,
    _avatar_made,
    _drain_month_to,
    _final_jobs,
    _key,
    _rows_of,
)

pytestmark = pytest.mark.db


def _made_three(monkeypatch: pytest.MonkeyPatch, avatars: tuple[int, ...] = (1,)) -> dict[str, Any]:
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
        avatar_blocks=tuple(_avatar(at=at) for at in avatars),
    )
    content = world["service"]._content  # noqa: SLF001
    world = {**world, "made": made, "content": content, "repo": content.repository}
    for block in made.block_ids[1:]:  # `_assembled` makes the first one alone
        _avatar_made(world, block)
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


def _draft_asset(world: dict[str, Any], part: UUID) -> UUID:
    (video,) = world["repo"].draft_videos_for(tenant_id=world["tenant"], draft_id=part)
    return video.id


def _fail_transiently(world: dict[str, Any], part: UUID) -> None:
    """The vendor said its task failed for a passing reason, inside the approval's night."""
    changes = {
        "status": "failed",
        "final_origin": "approval",
        "final_transient_failure": True,
        "final_batch_not_before": (datetime.now(UTC) - timedelta(minutes=1)).isoformat(),
    }
    _sql(
        world["tenant"],
        "UPDATE image_assets SET params = jsonb_set(params, '{draft}', (params->'draft') || "
        "CAST(:b AS jsonb)) WHERE draft_id = :d",
        d=part,
        b=json.dumps(changes),
    )
    _sql(
        world["tenant"],
        "UPDATE creative_jobs SET status = 'failed', vendor_task_id = 'paid-' || "
        "CAST(id AS text), last_error = 'failed' WHERE draft_id = :d AND kind = 'final'",
        d=part,
    )


def _on_its_way(world: dict[str, Any], part: UUID) -> None:
    _sql(
        world["tenant"],
        "UPDATE image_assets SET params = jsonb_set(jsonb_set(params, '{draft,status}', "
        "to_jsonb(CAST('rendering' AS text))), '{draft,rendering_at}', "
        "to_jsonb(extract(epoch FROM now()))) WHERE draft_id = :d",
        d=part,
    )
    _sql(
        world["tenant"],
        "UPDATE creative_jobs SET status = 'submitted' WHERE draft_id = :d AND kind = 'final'",
        d=part,
    )


def _discard_with_finals_sent(world: dict[str, Any]) -> None:
    """Discarded once every 1080p was asked for: a queued one would be withdrawn and its
    seconds given back (m-25460119), and these cases are about the ones that were sent."""
    for part in world["made"].part_ids:
        _on_its_way(world, part)
    world["content"].reject(
        tenant_id=world["tenant"],
        draft_id=world["made"].clip_id,
        reason="otra",
        user_id=world["user"],
    )


def _auto_retry(world: dict[str, Any], part: UUID) -> str:
    return retry_final_asset(
        tenant_id=world["tenant"],
        draft_id=part,
        asset_id=_draft_asset(world, part),
        automatic=True,
    )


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

    monkeypatch.setattr(content, "_media", SimpleNamespace(assemble_clip_final=assemble))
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


def test_a_part_whose_kept_1080p_sounds_stays_charged_once(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _made_three(monkeypatch)
    tenant, made = world["tenant"], world["made"]
    third = made.part_ids[2]
    final = _key(tenant, third) + ".1080"
    # approved before: charged once, then its 1080p came out
    _approve(world)
    _discard_with_finals_sent(world)
    children = (*made.part_ids, *made.block_ids)
    rows = {d: _rows_of(tenant, d) for d in children}
    jobs = _final_jobs(tenant, made)
    # a new version waits for approval again
    _save(world, _brief(world).media.segments)
    _new_version_made(world)
    _sql(
        tenant,
        "UPDATE image_assets SET params = jsonb_set(params, '{draft}', (params->'draft') || "
        "CAST(:b AS jsonb)) WHERE draft_id = :d",
        d=third,
        b=json.dumps({"status": "part_final", "part_final_key": final}),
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
    assert _unplayed(world) == frozenset()
    left = _left(world)
    _approve(world)
    assert _left(world) == left
    assert {d: _rows_of(tenant, d) for d in children} == rows
    assert rows[third].videos == 1
    assert _final_jobs(tenant, made) == jobs
    assert str(third) in _children_of_final(world)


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
    tenant, made = world["tenant"], world["made"]
    first, second, third = made.part_ids
    _approve(world)
    _discard_with_finals_sent(world)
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


def _fail_final(world: dict[str, Any], part: UUID) -> None:
    """The part's 1080p failed, as the worker leaves it."""
    tenant = world["tenant"]
    _sql(
        tenant,
        "UPDATE image_assets SET params = jsonb_set(params, '{draft,status}', '\"failed\"') "
        "WHERE draft_id = :d",
        d=part,
    )
    _sql(
        tenant,
        "UPDATE creative_jobs SET status = 'failed' WHERE draft_id = :d AND kind = 'final'",
        d=part,
    )


def _warned(world: dict[str, Any]) -> tuple[int, list[UUID]]:
    """Inicio's count and the list its notice opens, each as it asks."""
    with tenant_session(world["tenant"]) as session:
        count = session.scalar(
            text(f"SELECT count(*) FROM content_drafts d WHERE {final_failed_piece('d')}")
        )
        listed = list(
            session.scalars(
                text(
                    "SELECT content_drafts.id FROM content_drafts "
                    f"WHERE {final_failed_piece('content_drafts')}"
                )
            )
        )
    return int(count or 0), listed


@pytest.mark.parametrize("case", ["plays", "taken out", "old version", "no file"])
def test_inicio_and_the_charge_read_a_part_alike(
    monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    world = _made_three(monkeypatch)
    tenant, made, content = world["tenant"], world["made"], world["content"]
    third = made.part_ids[2]
    _approve(world)
    content.reject(tenant_id=tenant, draft_id=made.clip_id, reason="otra", user_id=world["user"])
    if case != "plays":
        _without(world, third)
    if case == "old version":
        # the Clip plays it after all, from a version of the part that is not the active one
        _sql(
            tenant,
            "UPDATE content_briefs SET media = jsonb_set(media, '{segments}', "
            "(media->'segments') || jsonb_build_array(jsonb_build_object("
            "'kind', 'video', 'key', CAST(:k AS text), 'start_s', 0, 'end_s', 5))) "
            "WHERE id = (SELECT brief_id FROM content_drafts WHERE id = :c)",
            k=_key(tenant, third),
            c=made.clip_id,
        )
        world["repo"].bump_revision(tenant_id=tenant, draft_id=third)
        _sql(tenant, "UPDATE content_drafts SET active_version_id = NULL WHERE id = :d", d=third)
    elif case == "no file":
        _sql(tenant, "UPDATE image_assets SET object_key = NULL WHERE draft_id = :d", d=third)
    record = world["repo"].get_draft(tenant_id=tenant, draft_id=made.clip_id)
    listed = {c.record.id for c in content._clip_ai_children(tenant, record)}  # noqa: SLF001
    out = world["repo"].unplayed_parts(
        tenant_id=tenant, clip_id=made.clip_id, brief_id=record.brief_id, version_id=None
    )
    assert out == ({third} if case == "taken out" else frozenset())
    assert (third in listed) is (case != "taken out")
    # the Clip waiting on its finals, the third's failed: warned of only when it counts
    _sql(tenant, "UPDATE content_drafts SET status = 'approved' WHERE id = :c", c=made.clip_id)
    _sql(
        tenant,
        "UPDATE image_assets SET params = jsonb_set(COALESCE(params, '{}'::jsonb), '{draft}', "
        "jsonb_build_object('finish', 'clip_final', 'status', 'clip_final_pending')) "
        "WHERE draft_id = :c AND version_id IS NOT DISTINCT FROM "
        "(SELECT active_version_id FROM content_drafts WHERE id = :c)",
        c=made.clip_id,
    )
    _sql(
        tenant,
        "UPDATE content_drafts SET status = 'approved' WHERE id = :d",
        d=third,
    )
    _fail_final(world, third)
    if case in ("old version", "no file"):
        # Inicio reads the active version of the part: give it back to see the warning
        _sql(
            tenant,
            "UPDATE content_drafts SET active_version_id = (SELECT version_id FROM image_assets "
            "WHERE draft_id = :d AND version_id IS NOT NULL LIMIT 1) WHERE id = :d",
            d=third,
        )
    expected = 0 if case == "taken out" else 1
    assert _warned(world) == (expected, [made.clip_id] * expected)


def test_a_failed_final_of_a_part_taken_out_goes_back_once_and_holds_nothing_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _made_three(monkeypatch)
    tenant, made, content = world["tenant"], world["made"], world["content"]
    first, _second, third = made.part_ids
    _approve(world)
    _discard_with_finals_sent(world)
    _without(world, third)
    _approve(world)
    jobs = _final_jobs(tenant, made)
    _fail_transiently(world, third)
    asset = _draft_asset(world, third)
    left = _left(world)
    content._refund_final_part(tenant, third, "final_failed", (asset,))  # noqa: SLF001
    back = _left(world) - left
    assert back > 0
    content._refund_final_part(tenant, third, "final_failed", (asset,))  # noqa: SLF001
    assert _left(world) - left == back
    assert _warned(world) == (0, [])
    # a temporary failure in its night: any other part is ordered again, this one is not
    assert _auto_retry(world, third) == "blocked"
    assert _final_jobs(tenant, made) == jobs
    _fail_transiently(world, first)
    assert _auto_retry(world, first) == "created"


def test_using_the_version_before_lets_its_final_be_retried_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _made_three(monkeypatch)
    tenant, made, content = world["tenant"], world["made"], world["content"]
    third = made.part_ids[2]
    _approve(world)
    content.reject(tenant_id=tenant, draft_id=made.clip_id, reason="otra", user_id=world["user"])
    _without(world, third)
    _approve(world)
    jobs = _final_jobs(tenant, made)
    _fail_transiently(world, third)
    # the Clip is approved and the night is open: only the part being out blocks it
    assert _auto_retry(world, third) == "blocked"
    assert _final_jobs(tenant, made) == jobs
    content.reject(tenant_id=tenant, draft_id=made.clip_id, reason="antes", user_id=world["user"])
    content.restore_version(
        tenant_id=tenant, draft_id=made.clip_id, version_id=_first_version(world)
    )
    # its final on its way again while the Clip is approved, so approving orders nothing
    _on_its_way(world, third)
    _approve(world)
    assert _final_jobs(tenant, made)[third] == jobs[third]
    _fail_transiently(world, third)
    assert _auto_retry(world, third) == "created"


def test_an_expired_preview_of_a_part_taken_out_goes_back_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _made_three(monkeypatch)
    tenant, made = world["tenant"], world["made"]
    third = made.part_ids[2]
    _approve(world)
    _discard_with_finals_sent(world)
    _without(world, third)
    _approve(world)
    jobs = _final_jobs(tenant, made)
    # its asked-for 1080p is over: an expired preview gives nothing back while one is live
    _sql(
        tenant,
        "UPDATE creative_jobs SET status = 'failed' WHERE draft_id = :d AND kind = 'final'",
        d=third,
    )
    _sql(
        tenant,
        "UPDATE image_assets SET params = jsonb_set(jsonb_set(params, '{draft,created_at}', "
        "'0'), '{draft,status}', '\"draft\"') WHERE draft_id = :d",
        d=third,
    )
    left = _left(world)
    _release_expired(world["repo"], tenant_id=tenant, draft_id=made.clip_id)
    back = _left(world) - left
    assert back > 0
    _release_expired(world["repo"], tenant_id=tenant, draft_id=made.clip_id)
    assert _left(world) - left == back
    assert _warned(world) == (0, [])
    assert _final_jobs(tenant, made) == jobs


def _unplayed(world: dict[str, Any]) -> frozenset[UUID]:
    tenant, clip = world["tenant"], world["made"].clip_id
    record = world["repo"].get_draft(tenant_id=tenant, draft_id=clip)
    return world["repo"].unplayed_parts(
        tenant_id=tenant, clip_id=clip, brief_id=record.brief_id, version_id=None
    )


def test_a_file_without_its_row_still_counts_by_its_folder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _made_three(monkeypatch)
    tenant, third = world["tenant"], world["made"].part_ids[2]
    # the recipe and the video still name the part's folder; no row has that file
    _sql(
        tenant,
        "UPDATE image_assets SET object_key = object_key || '.other' WHERE draft_id = :d",
        d=third,
    )
    assert _unplayed(world) == frozenset()


def test_a_second_video_that_records_no_stretches_is_doubt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _made_three(monkeypatch)
    tenant, third = world["tenant"], world["made"].part_ids[2]
    _without(world, third)
    assert _unplayed(world) == {third}
    _sql(
        tenant,
        "INSERT INTO image_assets SELECT (jsonb_populate_record(a, jsonb_build_object("
        "'id', gen_random_uuid(), 'position', 1, 'object_key', a.object_key || '.2', "
        "'params', CAST(:p AS jsonb)))).* FROM image_assets a JOIN content_drafts d "
        "ON d.id = a.draft_id WHERE d.id = :c AND a.media_type = 'video' "
        "AND a.version_id IS NOT DISTINCT FROM d.active_version_id",
        c=world["made"].clip_id,
        p=json.dumps({"local": {}}),
    )
    assert _unplayed(world) == frozenset()


def test_approving_with_every_part_taken_out_charges_only_the_avatar(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _made_three(monkeypatch)
    tenant, made = world["tenant"], world["made"]
    (block,) = made.block_ids
    keys = {_key(tenant, part) for part in made.part_ids}
    segments = [s for s in _brief(world).media.segments if s.key not in keys]
    segments[0] = segments[0].model_copy(update={"transition_in": None})
    _save(world, segments)
    _new_version_made(world)
    shown, left = _shown(world), _left(world)
    _approve(world)
    assert left - _left(world) == shown
    assert _charged(world) == {**{part: 0 for part in made.part_ids}, block: 1}
    assert _final_jobs(tenant, made) == {}
    record = world["repo"].get_draft(tenant_id=tenant, draft_id=made.clip_id)
    assert record.status == "approved"


@pytest.mark.parametrize(
    ("third_final", "discardable"), [("on its way", False), ("dead", True), ("none", True)]
)
def test_discarding_waits_only_for_a_final_still_on_its_way(
    monkeypatch: pytest.MonkeyPatch, third_final: str, discardable: bool
) -> None:
    world = _made_three(monkeypatch)
    tenant, made = world["tenant"], world["made"]
    first, second, third = made.part_ids
    if third_final != "none":
        _approve(world)
        _discard_with_finals_sent(world)
    _without(world, third)
    _approve(world)
    _fail_final(world, first)
    _fail_final(world, second)
    if third_final == "dead":
        _fail_final(world, third)
    found = failed_final_discardable(tenant_id=tenant, draft_ids=(made.clip_id,))
    assert found == (frozenset({made.clip_id}) if discardable else frozenset())


def test_the_copy_of_an_approved_clip_needs_no_1080p_of_a_part_taken_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _made_three(monkeypatch)
    tenant, made, content = world["tenant"], world["made"], world["content"]
    first, second, third = made.part_ids
    (block,) = made.block_ids
    keys = {_key(tenant, third), _key(tenant, block)}
    segments = [s for s in _brief(world).media.segments if s.key not in keys]
    segments[0] = segments[0].model_copy(update={"transition_in": None})
    _save(world, segments)
    _new_version_made(world)
    _approve(world)
    for part in (first, second):
        _sql(
            tenant,
            "UPDATE image_assets SET params = jsonb_set(params, '{draft}', (params->'draft') || "
            "CAST(:b AS jsonb)) WHERE draft_id = :d",
            d=part,
            b=json.dumps({"status": "part_final", "part_final_key": _key(tenant, part) + ".hd"}),
        )
    family = ClipApprovedEdit(content)._load(tenant, made.clip_id).family()  # noqa: SLF001
    assert [p.draft_id for p in family.parts] == [first, second]
    assert third in family.retired_part_ids
    _refuse_unsupported(family)  # no «a part's 1080p is not ready»


def _old_warning(alias: str) -> str:
    """`final_failed_piece` before it narrowed the parts it reads: the oracle."""
    new = final_failed_piece(alias)
    old = new.replace(f" AND {PARTS_WITH_A_FAILED_FINAL}", "")
    assert old != new
    return old


def _waiting_on_finals(
    monkeypatch: pytest.MonkeyPatch, *, taken_out: bool, failed: bool, no_version: bool = False
) -> dict[str, Any]:
    """An approved Clip waiting on its 1080p, its third part approved."""
    world = _made_three(monkeypatch)
    tenant, made, content = world["tenant"], world["made"], world["content"]
    third = made.part_ids[2]
    _approve(world)
    content.reject(tenant_id=tenant, draft_id=made.clip_id, reason="otra", user_id=world["user"])
    if taken_out:
        _without(world, third)
    _sql(
        tenant,
        "UPDATE content_drafts SET status = 'approved' WHERE id IN (:c, :d)",
        c=made.clip_id,
        d=third,
    )
    _sql(
        tenant,
        "UPDATE image_assets SET params = jsonb_set(COALESCE(params, '{}'::jsonb), '{draft}', "
        "jsonb_build_object('finish', 'clip_final', 'status', 'clip_final_pending')) "
        "WHERE draft_id = :c AND version_id IS NOT DISTINCT FROM "
        "(SELECT active_version_id FROM content_drafts WHERE id = :c)",
        c=made.clip_id,
    )
    if failed:
        _fail_final(world, third)
    if no_version:
        # the video on screen and the Clip lose the version, the earlier ones keep theirs
        _sql(
            tenant,
            "UPDATE image_assets SET version_id = NULL WHERE draft_id = :c AND version_id = "
            "(SELECT active_version_id FROM content_drafts WHERE id = :c)",
            c=made.clip_id,
        )
        _sql(
            tenant,
            "UPDATE content_drafts SET active_version_id = NULL WHERE id = :c",
            c=made.clip_id,
        )
    return world


def _ids(tenant: UUID, condition: str) -> list[UUID]:
    with tenant_session(tenant) as session:
        return list(
            session.scalars(text(f"SELECT d.id FROM content_drafts d WHERE {condition} ORDER BY 1"))
        )


def test_inicio_reads_the_same_rows_with_the_parts_narrowed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cases = [
        ({"taken_out": False, "failed": True}, True),
        ({"taken_out": True, "failed": True}, False),
        ({"taken_out": False, "failed": False}, False),
        ({"taken_out": True, "failed": False}, False),
        ({"taken_out": False, "failed": True, "no_version": True}, True),
        ({"taken_out": True, "failed": True, "no_version": True}, False),
    ]
    # each case is a business of its own, all in the same tables
    worlds = [(_waiting_on_finals(monkeypatch, **case), warned) for case, warned in cases]
    for world, warned in worlds:
        tenant = world["tenant"]
        found = _ids(tenant, final_failed_piece("d"))
        assert found == _ids(tenant, _old_warning("d"))
        assert found == ([world["made"].clip_id] if warned else [])


_OLD_HELD = f"""
    SELECT COALESCE(b.media->>'own_script', '') AS script
    FROM content_drafts d
    JOIN content_briefs b ON b.id = d.brief_id
    JOIN content_drafts p ON p.tenant_id = d.tenant_id AND p.id = d.parent_draft_id
    WHERE d.brand_id = :brand
      AND d.part_removed_at IS NULL AND d.status <> 'failed'
      AND COALESCE((b.media->>'clip_avatar_block')::boolean, false)
      AND p.status NOT IN ('approved', 'staged', 'published', 'failed')
      AND p.media_purged_at IS NULL AND d.media_purged_at IS NULL
      AND NOT EXISTS (SELECT 1 FROM creation_charges c
                      WHERE c.draft_id = d.id AND {paid_video_row_sql("c")})
      AND NOT (d.status <> 'drafting'
          AND EXISTS (SELECT 1 FROM image_assets v
              CROSS JOIN LATERAL jsonb_array_elements(
                  CASE WHEN jsonb_typeof(v.params->'local'->'segments') = 'array'
                       THEN v.params->'local'->'segments' ELSE '[]'::jsonb END) s
              JOIN image_assets f ON f.draft_id = d.id AND f.object_key = s->>'key'
              WHERE v.draft_id = p.id)
          AND NOT EXISTS (SELECT 1 FROM content_briefs pb
              CROSS JOIN LATERAL jsonb_array_elements(
                  CASE WHEN jsonb_typeof(pb.media->'segments') = 'array'
                       THEN pb.media->'segments' ELSE '[]'::jsonb END) s
              JOIN image_assets f ON f.draft_id = d.id AND f.object_key = s->>'key'
              WHERE pb.id = p.brief_id))
"""


def _held_as_before(world: dict[str, Any]) -> tuple[int, int]:
    with tenant_session(world["tenant"]) as session:
        scripts = list(session.scalars(text(_OLD_HELD), {"brand": world["brand"]}))
    return len(scripts), sum(ca.script_seconds(str(script)) for script in scripts)


def _statements_of(world: dict[str, Any]) -> tuple[tuple[int, int], list[str]]:
    seen: list[str] = []

    def capture(conn: Any, cursor: Any, statement: str, *_: Any) -> None:
        seen.append(statement)

    event.listen(Engine, "before_cursor_execute", capture)
    try:
        held = _held(world)
    finally:
        event.remove(Engine, "before_cursor_execute", capture)
    return held, [s for s in seen if "image_assets" in s]


@pytest.mark.parametrize("avatars", [(1,), (1, 3)])
def test_the_seconds_held_are_the_same_read_at_once(
    monkeypatch: pytest.MonkeyPatch, avatars: tuple[int, ...]
) -> None:
    world = _made_three(monkeypatch, avatars=avatars)
    made = world["made"]
    assert len(made.block_ids) == len(avatars)

    def same(blocks: int) -> None:
        held, read = _statements_of(world)
        assert held == _held_as_before(world)
        assert held[0] == blocks
        assert len(read) == 1  # the files and stretches of them all, at once

    same(len(avatars))
    _without(world, made.block_ids[0])
    same(len(avatars) - 1)
    _approve(world)  # nothing pending: no file nor stretch is read
    assert _statements_of(world) == ((0, 0), [])
    assert _held_as_before(world) == (0, 0)


def _racing(world: dict[str, Any], monkeypatch: pytest.MonkeyPatch, *taps: Any) -> list[Any]:
    """Each tap in its own thread, a save held until the others are ready too, past what it
    reads before writing. What each one raised (None: it went through)."""
    gate = Barrier(len(taps))
    real = ClipAiPartActions._refuse_missing_files  # noqa: SLF001

    def ready(self: ClipAiPartActions, *args: Any, **kwargs: Any) -> None:
        real(self, *args, **kwargs)
        gate.wait(timeout=20)

    monkeypatch.setattr(ClipAiPartActions, "_refuse_missing_files", ready)

    def run(tap: Any) -> Any:
        try:
            tap(gate)
        except Exception as exc:  # what it raised is what is checked
            return exc
        return None

    with ThreadPoolExecutor(max_workers=len(taps)) as pool:
        return [done.result(timeout=90) for done in [pool.submit(run, tap) for tap in taps]]


def _briefs(world: dict[str, Any]) -> int:
    with tenant_session(world["tenant"]) as session:
        return int(session.scalar(text("SELECT count(*) FROM content_briefs")))


def test_two_saves_at_once_write_one_version(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _made_three(monkeypatch)
    made = world["made"]
    segments = _brief(world).media.segments
    revision, briefs = _revision(world, made.clip_id), _briefs(world)

    def tap(_gate: Barrier) -> None:
        _save(world, segments, expected_revision=revision)

    raised = _racing(world, monkeypatch, tap, tap)
    (refused,) = [exc for exc in raised if exc is not None]
    assert isinstance(refused, ClipAiPartsRefused), repr(refused)
    assert refused.code in ("clip_busy", "clip_moved")
    assert _revision(world, made.clip_id) == revision + 1
    assert _briefs(world) == briefs + 1


def _lock_waiting(world: dict[str, Any]) -> bool:
    with tenant_session(world["tenant"]) as session:
        return bool(
            session.scalar(
                text(
                    "SELECT count(*) FROM pg_stat_activity "
                    "WHERE datname = current_database() AND wait_event_type = 'Lock'"
                )
            )
        )


def _one_behind_the_other(
    world: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    holder: tuple[type, str],
    first: Any,
    second: Any,
) -> tuple[Any, Any]:
    """`first` stops inside its transaction, right after `holder`, until `second` waits for
    one of its locks: the order is fixed and the two overlap. What each one raised."""
    held, release = Event(), Event()
    owner, name = holder
    real = getattr(owner, name)

    def hold(self: Any, *args: Any, **kwargs: Any) -> Any:
        out = real(self, *args, **kwargs)
        held.set()
        assert release.wait(timeout=60)
        return out

    monkeypatch.setattr(owner, name, hold)

    def run(tap: Any) -> Any:
        try:
            tap()
        except Exception as exc:  # what it raised is what is checked
            return exc
        return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        winner = pool.submit(run, first)
        try:
            assert held.wait(timeout=60), repr(winner.result(timeout=1))
            loser = pool.submit(run, second)
            deadline = time.monotonic() + 60
            while not _lock_waiting(world):
                assert not loser.done(), repr(loser.result())
                assert time.monotonic() < deadline
                time.sleep(0.05)
        finally:
            release.set()
        return winner.result(timeout=90), loser.result(timeout=90)


def test_saving_while_an_approval_waits_the_save_goes_through(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _made_three(monkeypatch)
    tenant, made = world["tenant"], world["made"]
    segments = _brief(world).media.segments
    revision, briefs = _revision(world, made.clip_id), _briefs(world)

    saved, approved = _one_behind_the_other(
        world,
        monkeypatch,
        (ClipAiPartActions, "_new_version"),
        lambda: _save(world, segments, expected_revision=revision),
        lambda: _approve(world),
    )
    assert saved is None, repr(saved)
    assert type(approved) is InvalidTransition, repr(approved)
    assert world["repo"].get_draft(tenant_id=tenant, draft_id=made.clip_id).status == "drafting"
    assert _revision(world, made.clip_id) == revision + 1
    assert _briefs(world) == briefs + 1
    assert set(_charged(world).values()) == {0}
    assert _final_jobs(tenant, made) == {}


def test_approving_while_a_save_waits_the_approval_goes_through(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _made_three(monkeypatch)
    tenant, made = world["tenant"], world["made"]
    segments = _brief(world).media.segments
    revision, briefs = _revision(world, made.clip_id), _briefs(world)

    approved, saved = _one_behind_the_other(
        world,
        monkeypatch,
        (ContentService, "_clip_avatar_charges"),
        lambda: _approve(world),
        lambda: _save(world, segments, expected_revision=revision),
    )
    assert approved is None, repr(approved)
    assert isinstance(saved, ClipAiPartsRefused), repr(saved)
    assert saved.code == "clip_busy"
    assert world["repo"].get_draft(tenant_id=tenant, draft_id=made.clip_id).status == "approved"
    assert _revision(world, made.clip_id) == revision
    assert _briefs(world) == briefs
    assert set(_charged(world).values()) == {1}


def test_approving_after_a_save_read_the_clip_the_save_finds_it_moved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _made_three(monkeypatch)
    tenant, made = world["tenant"], world["made"]
    segments = _brief(world).media.segments
    revision, briefs = _revision(world, made.clip_id), _briefs(world)
    real = ClipAiPartActions._refuse_missing_files  # noqa: SLF001

    def approved_meanwhile(self: ClipAiPartActions, *args: Any, **kwargs: Any) -> None:
        real(self, *args, **kwargs)
        _approve(world)

    monkeypatch.setattr(ClipAiPartActions, "_refuse_missing_files", approved_meanwhile)
    with pytest.raises(ClipAiPartsRefused) as refused:
        _save(world, segments, expected_revision=revision)
    assert refused.value.code == "clip_moved"
    assert world["repo"].get_draft(tenant_id=tenant, draft_id=made.clip_id).status == "approved"
    assert _revision(world, made.clip_id) == revision
    assert _briefs(world) == briefs
    assert set(_charged(world).values()) == {1}


def _jobs_and_charges(world: dict[str, Any]) -> tuple[dict[UUID, tuple[Any, ...]], list[Any]]:
    with tenant_session(world["tenant"]) as session:
        jobs = session.execute(
            text("SELECT id, draft_id, kind, status, vendor_task_id FROM creative_jobs")
        ).all()
        charges = session.execute(
            text(
                "SELECT draft_id, revision, status, previews, videos, video_seconds "
                "FROM creation_charges ORDER BY draft_id, revision"
            )
        ).all()
    return {j.id: tuple(j[1:]) for j in jobs}, [tuple(c) for c in charges]


def test_a_given_up_final_of_a_part_taken_out_goes_back_as_the_same_job(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The known limit: a 1080p already ordered is still fetched — by its own job and task,
    ordering and charging nothing."""
    world = _made_three(monkeypatch)
    tenant, made, content = world["tenant"], world["made"], world["content"]
    third = made.part_ids[2]
    _approve(world)
    content.reject(tenant_id=tenant, draft_id=made.clip_id, reason="otra", user_id=world["user"])
    _without(world, third)
    _approve(world)
    # paid and unfinished: the vendor renders it and the worker gave its job up
    _on_its_way(world, third)
    _sql(
        tenant,
        "UPDATE creative_jobs SET status = 'failed', vendor_task_id = 'paid-' || "
        "CAST(id AS text), submitted_at = now(), finished_at = now() - interval '1 day', "
        "last_error = :e WHERE draft_id = :d AND kind = 'final'",
        d=third,
        e=FINISH_FAILED,
    )
    jobs, charges = _jobs_and_charges(world)
    ((job, row),) = [(i, r) for i, r in jobs.items() if r[:2] == (third, "final")]
    assert row[2:] == ("failed", f"paid-{job}")

    assert recover_finals((tenant,)) == 1

    assert _jobs_and_charges(world) == (
        {**jobs, job: (third, "final", "queued", f"paid-{job}")},
        charges,
    )


def test_two_businesses_read_their_own_taken_out_parts(monkeypatch: pytest.MonkeyPatch) -> None:
    quiet = _waiting_on_finals(monkeypatch, taken_out=True, failed=True)
    warned = _waiting_on_finals(monkeypatch, taken_out=True, failed=True)
    # the second also lost a part its video does play
    first = warned["made"].part_ids[0]
    _sql(warned["tenant"], "UPDATE content_drafts SET status = 'approved' WHERE id = :d", d=first)
    _fail_final(warned, first)
    assert _warned(quiet) == (0, [])
    assert _warned(warned) == (1, [warned["made"].clip_id])
