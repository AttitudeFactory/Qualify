"""m-25434896 (PR 1) against Postgres: seconds given back as `video_incomplete` — the whole
video could not be completed — are charged again, on the same row, when the owner approves
it anew. A final already made is never asked of the vendor again; any other refund stays as
it was. Nobody writes that reason yet: these tests give the seconds back themselves."""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_creative.schemas import CopyPayload
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api.creative import character_scene as cs
from qualify_api.creative.creations import (
    VIDEO_INCOMPLETE,
    InMemoryCreationsLedger,
    NotEnoughCreations,
    PostgresCreationsLedger,
    VideoCharge,
)
from qualify_api.creative.fsm import InvalidTransition
from qualify_api.creative.parts import PartChanges
from qualify_api.creative.service import PostgresContentRepository

from . import test_approve_after_kept_version_db as own
from . import test_clip_mixed_db as mixed
from . import test_creative_part_final_db as byparts
from .test_cancel_keeps_version_db import _rows
from .test_character_scene_db import _item as _scene_item
from .test_clip_ai_parts import (
    assemble_at_the_sources_size,
    assembly_files,
    no_normalize_jobs,
)
from .test_creation_charges_db import TENANT_A, _brand
from .test_creation_packs_db import RecordingTeamNotifier
from .test_creative_part_final_db import world as parts_world

pytestmark = pytest.mark.db

__all__ = [  # fixtures used by name
    "assemble_at_the_sources_size",
    "assembly_files",
    "no_normalize_jobs",
    "parts_world",
]

SECONDS = own.SECONDS


def _row(tenant: UUID, draft: UUID, revision: int = 1) -> Any:
    with tenant_session(tenant) as session:
        return session.execute(
            text("""
            SELECT id, videos, video_seconds, videos_period_month, final_refund_reason,
                   final_refunded_at, final_refunded_assets AS given
            FROM creation_charges WHERE draft_id = :d AND revision = :r
        """),
            {"d": draft, "r": revision},
        ).one()


def _assets(tenant: UUID, draft: UUID) -> list[UUID]:
    return [
        row[0]
        for row in _rows(
            tenant,
            "SELECT id FROM image_assets WHERE draft_id = :d AND media_type = 'video' "
            "ORDER BY position",
            d=draft,
        )
    ]


def _give_back(
    tenant: UUID, draft: UUID, *, revision: int = 1, reason: str = VIDEO_INCOMPLETE
) -> None:
    PostgresCreationsLedger().refund_final(
        tenant_id=tenant,
        draft_id=draft,
        revision=revision,
        reason=reason,
        asset_ids=_assets(tenant, draft),
    )


def _net_units(tenant: UUID, draft: UUID) -> int:
    """Units the allocations of the draft's rows still hold, in seconds of video."""
    return _rows(
        tenant,
        "SELECT coalesce(sum(a.units - a.reversed_units), 0) FROM creation_allocations a "
        "JOIN creation_charges c ON c.id = a.charge_id "
        "WHERE c.draft_id = :d AND a.dimension = 'video_seconds'",
        d=draft,
    )[0][0]


def _job_count(tenant: UUID, draft: UUID) -> int:
    return _rows(
        tenant,
        "SELECT count(*) FROM creative_jobs WHERE draft_id = :d AND kind = 'final'",
        d=draft,
    )[0][0]


def _spend(tenant: UUID) -> list[tuple[Any, ...]]:
    return _rows(tenant, "SELECT id, cost_usd FROM creative_usage_events ORDER BY id")


# -- a single clip ------------------------------------------------------------------------------


def _approved_clip(
    monkeypatch: pytest.MonkeyPatch, *, final: str = "made"
) -> tuple[dict[str, Any], UUID, UUID]:
    """A clip approved, its final `made` or `failed`, its seconds still charged."""
    world, draft, variant = own._piece(monkeypatch)
    own._approve(world, draft, variant)
    if final == "made":
        own._final_done(world, draft)
    else:
        with tenant_session(world["tenant"]) as session:
            session.execute(
                text(
                    "UPDATE creative_jobs SET status = 'failed', vendor_task_id = 'v', "
                    "last_error = 'failed' WHERE draft_id = :d AND kind = 'final'"
                ),
                {"d": draft},
            )
        own._set_block(world, own._asset(world, draft), status="failed", error="no salió")
    return world, draft, variant


def test_a_made_final_is_charged_again_on_its_row_and_never_asked_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, draft, variant = _approved_clip(monkeypatch)
    tenant = world["tenant"]
    other, other_draft, _ = _approved_clip(monkeypatch)
    _give_back(other["tenant"], other_draft)
    theirs = _row(other["tenant"], other_draft)
    spend = _spend(tenant)
    for cycle in (1, 2):
        _give_back(tenant, draft)
        assert own._used(world) == 0 and _net_units(tenant, draft) == 0
        own._edit(world, variant)  # the owner fixes it: a new revision to approve
        assert own._quote(world, draft) == SECONDS
        own._approve(world, draft, variant)
        row = _row(tenant, draft)
        assert own._used(world) == SECONDS and _net_units(tenant, draft) == SECONDS, cycle
        assert (row.videos, row.video_seconds, row.given) == (1, SECONDS, [])
        assert (row.final_refunded_at, row.final_refund_reason) == (None, None)
        assert own._videos(world, draft) == [(1, 1, SECONDS, 0)]  # no other row
        assert _job_count(tenant, draft) == 1
    assert _spend(tenant) == spend
    # another business's given-back row is nobody's business
    assert _row(other["tenant"], other_draft) == theirs


@pytest.mark.parametrize("reason", ["final_failed", "draft_expired", "queue_cancelled"])
def test_any_other_refund_of_a_made_final_is_as_before(
    monkeypatch: pytest.MonkeyPatch, reason: str
) -> None:
    world, draft, variant = _approved_clip(monkeypatch)
    tenant = world["tenant"]
    _give_back(tenant, draft, reason=reason)
    own._edit(world, variant)
    own._approve(world, draft, variant)
    assert own._used(world) == 0
    assert _row(tenant, draft).given == _assets(tenant, draft)


def test_a_final_not_made_goes_the_ordinary_way_at_a_new_revision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, draft, variant = _approved_clip(monkeypatch, final="failed")
    tenant = world["tenant"]
    _give_back(tenant, draft)
    own._edit(world, variant)
    own._approve(world, draft, variant)
    revision = own._revision(world, draft)
    assert revision > 1 and own._used(world) == SECONDS
    assert own._videos(world, draft) == [(1, 1, SECONDS, 1), (revision, 1, SECONDS, 0)]
    assert own._jobs(world, draft)[-1] == (revision, "queued")


def test_without_enough_seconds_nothing_is_written(monkeypatch: pytest.MonkeyPatch) -> None:
    world, draft, variant = _approved_clip(monkeypatch)
    tenant, brand = world["tenant"], world["brand"]
    _give_back(tenant, draft)
    own._edit(world, variant)
    ledger = PostgresCreationsLedger()
    left = ledger.balance(tenant_id=tenant, brand_id=brand).videos_left
    ledger.charge_videos(
        tenant_id=tenant,
        brand_id=brand,
        draft_id=uuid4(),
        revision=1,
        videos=1,
        seconds=left - SECONDS + 1,
    )
    before = _row(tenant, draft)
    with pytest.raises(NotEnoughCreations):
        own._approve(world, draft, variant)
    assert _row(tenant, draft) == before and _net_units(tenant, draft) == 0
    assert own._state(tenant, draft)[0][0] == "generated"


def test_an_approval_that_cannot_be_written_leaves_it_given_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, draft, variant = _approved_clip(monkeypatch)
    tenant = world["tenant"]
    _give_back(tenant, draft)
    own._edit(world, variant)

    def broken(**_: Any) -> None:
        raise RuntimeError("no database")

    monkeypatch.setattr(world["content"].repository, "set_approved", broken)
    with pytest.raises(RuntimeError):
        own._approve(world, draft, variant)
    row = _row(tenant, draft)
    assert (row.videos, row.given) == (1, _assets(tenant, draft))
    assert row.final_refund_reason == VIDEO_INCOMPLETE and own._used(world) == 0
    monkeypatch.undo()
    assert own._quote(world, draft) == SECONDS  # still owed, never free


def test_two_approvals_at_once_charge_once(monkeypatch: pytest.MonkeyPatch) -> None:
    world, draft, variant = _approved_clip(monkeypatch)
    tenant = world["tenant"]
    _give_back(tenant, draft)
    own._edit(world, variant)

    def approve() -> None:
        try:
            own._approve(world, draft, variant)
        except Exception:  # noqa: BLE001 — the loser may be refused; what counts is the ledger
            pass

    with ThreadPoolExecutor(max_workers=2) as pool:
        for future in [pool.submit(approve), pool.submit(approve)]:
            future.result()
    assert own._state(tenant, draft)[0][0] == "approved"
    assert own._used(world) == SECONDS and _net_units(tenant, draft) == SECONDS


# -- the ledger: months, packs, tenants ----------------------------------------------------------


def _charge_video(ledger: PostgresCreationsLedger, brand: UUID, draft: UUID) -> list[VideoCharge]:
    return ledger.charged_videos_many(
        tenant_id=TENANT_A, brand_id=brand, charges=(VideoCharge(draft, 1, 1, 10),)
    )


def test_it_counts_in_the_month_of_the_new_approval_and_once() -> None:
    brand, draft, asset = _brand(TENANT_A), uuid4(), uuid4()
    may = datetime(2026, 5, 20, 12, tzinfo=UTC)
    then = PostgresCreationsLedger(clock=lambda: may)
    later = PostgresCreationsLedger(clock=lambda: may + timedelta(days=30))
    used = lambda ledger: ledger.balance(tenant_id=TENANT_A, brand_id=brand).videos_used  # noqa: E731
    _charge_video(then, brand, draft)
    then.refund_final(
        tenant_id=TENANT_A,
        draft_id=draft,
        revision=1,
        reason=VIDEO_INCOMPLETE,
        asset_ids=(asset,),
    )
    assert (used(then), used(later)) == (0, 0)
    (again,) = _charge_video(later, brand, draft)
    assert again.recharges == (asset,)
    assert (used(then), used(later)) == (0, 10)
    assert _row(TENANT_A, draft).videos_period_month.month == 6
    assert _charge_video(later, brand, draft) == []


def test_two_charges_at_once_charge_a_given_back_row_once() -> None:
    brand, draft = _brand(TENANT_A), uuid4()
    ledger = PostgresCreationsLedger()
    _charge_video(ledger, brand, draft)
    ledger.refund_final(
        tenant_id=TENANT_A,
        draft_id=draft,
        revision=1,
        reason=VIDEO_INCOMPLETE,
        asset_ids=(uuid4(),),
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        taken = list(pool.map(lambda _: _charge_video(ledger, brand, draft), range(2)))
    assert sorted(len(t) for t in taken) == [0, 1]
    assert _net_units(TENANT_A, draft) == 10


def test_seconds_of_an_expired_pack_are_paid_by_what_lives_now() -> None:
    brand, draft, asset = _brand(TENANT_A), uuid4(), uuid4()
    start = datetime.now(UTC)
    now_ledger = PostgresCreationsLedger(clock=lambda: start)
    month = now_ledger.balance(tenant_id=TENANT_A, brand_id=brand).videos_left
    now_ledger.charge_videos(
        tenant_id=TENANT_A,
        brand_id=brand,
        draft_id=uuid4(),
        revision=1,
        videos=1,
        seconds=month,
    )
    from qualify_api.plans.pack_service import add_pack  # noqa: PLC0415

    add_pack(
        tenant_id=TENANT_A,
        brand_id=brand,
        pack="+2 videos",
        reason="test",
        granted_by="test",
        idempotency_key=str(uuid4()),
        notifier=RecordingTeamNotifier(),
    )
    _charge_video(now_ledger, brand, draft)
    now_ledger.refund_final(
        tenant_id=TENANT_A,
        draft_id=draft,
        revision=1,
        reason=VIDEO_INCOMPLETE,
        asset_ids=(asset,),
    )
    # 120 days on: the pack expired, a new month of the plan pays
    after = PostgresCreationsLedger(clock=lambda: start + timedelta(days=120))
    (again,) = _charge_video(after, brand, draft)
    assert again.recharges == (asset,)
    sources = _rows(
        TENANT_A,
        "SELECT a.source, a.units - a.reversed_units FROM creation_allocations a "
        "JOIN creation_charges c ON c.id = a.charge_id "
        "WHERE c.draft_id = :d ORDER BY a.seq",
        d=draft,
    )
    assert sources == [("pack", 0), ("plan", 10)]


def test_a_later_refund_never_forgets_the_video_was_closed() -> None:
    for ledger in (PostgresCreationsLedger(), InMemoryCreationsLedger()):
        brand, draft, first, second = _brand(TENANT_A), uuid4(), uuid4(), uuid4()
        charges = (VideoCharge(draft, 1, 2, 20),)
        ledger.charge_videos_many(tenant_id=TENANT_A, brand_id=brand, charges=charges)

        def back(asset: UUID, reason: str) -> bool:
            return ledger.refund_final(
                tenant_id=TENANT_A,
                draft_id=draft,
                revision=1,
                reason=reason,
                asset_ids=(asset,),
            )

        assert back(first, "final_failed")
        # not all given back yet: nothing to charge again
        assert ledger.charged_videos_many(tenant_id=TENANT_A, brand_id=brand, charges=charges) == []
        assert back(second, "final_failed")
        assert ledger.charged_videos_many(tenant_id=TENANT_A, brand_id=brand, charges=charges) == []
        # closed with nothing left to give: the row is owed again all the same
        assert not back(first, VIDEO_INCOMPLETE)
        assert not back(first, "final_failed")
        (again,) = ledger.charged_videos_many(tenant_id=TENANT_A, brand_id=brand, charges=charges)
        assert set(again.recharges) == {first, second}


# -- a video by parts ---------------------------------------------------------------------------


def _fix(world: tuple[Any, ...], index: int) -> None:
    """The owner makes part `index` (from 1) again: the video is back at the gate."""
    service, parts, _, tenant, _, user, parent, ids = world
    parts.regenerate_part(
        tenant_id=tenant,
        parent_id=parent,
        part_index=index,
        changes=PartChanges(description="Manos que sirven papas fritas."),
        user_id=user,
    )
    service.run_generation(tenant_id=tenant, draft_id=ids[index - 1])
    byparts._worker_pass(service, tenant)  # the new joined preview


@pytest.mark.parametrize("failed", [False, True])
def test_a_video_by_parts_is_charged_whole_once_asking_only_what_is_missing(
    parts_world,  # noqa: ANN001
    failed: bool,
) -> None:
    """Part 2's final is missing (`failed`) or made; the owner makes part 3 again."""
    service, _, media, tenant, brand, _, parent, ids = parts_world
    if failed:
        media.fail.add(ids[1])
    left = byparts._seconds_left(brand, tenant)
    byparts._approve(parts_world)
    byparts._finals_and_join(parts_world) if failed else byparts._worker_pass(service, tenant)
    if failed:
        with tenant_session(tenant) as session:  # the executor's side: that job failed
            session.execute(
                text(
                    "UPDATE creative_jobs SET status='failed', finished_at=now(), "
                    "vendor_task_id='task-failed', last_error='failed' "
                    "WHERE kind='final' AND draft_id=:d"
                ),
                {"d": ids[1]},
            )
        media.fail.clear()
    for child in ids:
        _give_back(tenant, child)
    assert byparts._seconds_left(brand, tenant) == left
    jobs = {child: _job_count(tenant, child) for child in ids}
    asked = list(media.finals)

    _fix(parts_world, 3)
    assert service.parts_approval_videos(tenant_id=tenant, parent_id=parent)[0] == sum(
        byparts.SECONDS
    )
    byparts._approve(parts_world)
    total = left - sum(byparts.SECONDS)
    assert byparts._seconds_left(brand, tenant) == total
    first, second, third = byparts.SECONDS
    assert sorted(byparts._charges(tenant, ids)) == sorted(
        [(ids[0], 1, 1, first), (ids[1], 1, 1, second), (ids[2], 1, 1, third)]
        + [(ids[2], 2, 1, third)]
    )
    assert [_job_count(tenant, c) - jobs[c] for c in ids] == [0, int(failed), 1]
    byparts._approve(parts_world)  # twice
    assert byparts._seconds_left(brand, tenant) == total
    byparts._finals_and_join(parts_world)
    assert sorted(media.finals[len(asked) :]) == sorted(([ids[1]] if failed else []) + [ids[2]])
    assert byparts._join_row(tenant, parent).params["draft"]["status"] == "final_ready"


def test_a_cancelled_part_is_never_sent_again_by_approving(
    parts_world,  # noqa: ANN001
) -> None:
    service, _, _, tenant, brand, _, _, ids = parts_world
    byparts._approve(parts_world)
    (asset,) = _assets(tenant, ids[1])
    service.repository.set_video_draft(
        tenant_id=tenant,
        asset_id=asset,
        changes={"status": "failed", "failure_reason": "cancelled"},
    )
    for child in ids:
        _give_back(tenant, child)
    _fix(parts_world, 3)
    left = byparts._seconds_left(brand, tenant)
    before = [_row(tenant, child) for child in ids]
    with pytest.raises(InvalidTransition):
        byparts._approve(parts_world)
    assert byparts._seconds_left(brand, tenant) == left
    assert [_row(tenant, child) for child in ids] == before


# -- a Clip with AI parts, a scene and an avatar -------------------------------------------------


def _mixed_clip(monkeypatch: pytest.MonkeyPatch) -> tuple[dict[str, Any], UUID, UUID, Any]:
    """A Clip with two AI parts, one character scene and one avatar, all made, waiting."""
    world = mixed._made(monkeypatch)
    tenant, made, content, repo = world["tenant"], world["made"], world["content"], world["repo"]
    mixed._everything_made(world)
    record = repo.get_draft(tenant_id=tenant, draft_id=made.clip_id)
    asked = repo.get_brief(tenant_id=tenant, brief_id=record.brief_id)
    fresh, _ = content._clip_children_ready(tenant, record, asked)  # noqa: SLF001
    item = _scene_item(tenant, 12.0, 6)
    scene = PostgresContentRepository().insert_brief_and_draft(
        tenant_id=tenant,
        user_id=world["user"],
        brief=cs.scene_brief(asked, item),
        voice_profile_version=1,
        pipeline_version="creative-v1",
        parent_draft_id=made.clip_id,
        part_index=4,
    )
    draft = {
        "status": "draft",
        "task_id": "cgt-scene",
        "created_at": time.time(),
        "model": cs.SCENE_MODEL,
        "duration_seconds": 6,
        "finish": "video",
    }
    mixed._finish(
        world,
        scene,
        mixed._video(f"t/{tenant}/generated/{scene}/r1/scene.mp4", "seedance", {"draft": draft}),
    )
    (scene_asset,) = _assets(tenant, scene)
    laid = {"character_scenes": [{"draft_id": str(scene), "asset_id": str(scene_asset)}]}
    key = f"t/{tenant}/generated/{made.clip_id}/r1/local.mp4"
    mixed._finish(world, fresh.id, mixed._video(key, "qualify", {"local": laid}))
    (variant,) = repo.variants_for(tenant_id=tenant, draft_id=made.clip_id)
    return world, made.clip_id, variant.id, (*made.part_ids, scene, *made.block_ids)


@pytest.mark.parametrize("missing", [False, True])
def test_a_clip_is_charged_whole_once_with_its_parts_scene_and_avatar(
    monkeypatch: pytest.MonkeyPatch, missing: bool
) -> None:
    """`missing`: the first part's final failed; only that one is asked of the vendor."""
    world, clip, variant, children = _mixed_clip(monkeypatch)
    tenant, content, user = world["tenant"], world["content"], world["user"]
    ledger, brand = content.creations, world["brand"]
    used = lambda: ledger.balance(tenant_id=tenant, brand_id=brand).videos_used  # noqa: E731
    finals = children[:3]  # both parts and the scene; the avatar has no 1080p

    def approve() -> None:
        content.approve(tenant_id=tenant, draft_id=clip, variant_id=variant, user_id=user)

    approve()
    total = used()
    assert total == sum(_row(tenant, c).video_seconds for c in children) > 0
    for child in finals:  # their finals arrived
        with tenant_session(tenant) as session:
            session.execute(
                text("UPDATE creative_jobs SET status='succeeded' WHERE draft_id=:d"), {"d": child}
            )
        (asset,) = _assets(tenant, child)
        content.repository.set_video_draft(
            tenant_id=tenant, asset_id=asset, changes={"status": "part_final"}
        )
    if missing:
        with tenant_session(tenant) as session:
            session.execute(
                text(
                    "UPDATE creative_jobs SET status='failed', vendor_task_id='v', "
                    "last_error='failed' WHERE draft_id=:d AND kind='final'"
                ),
                {"d": finals[0]},
            )
        (asset,) = _assets(tenant, finals[0])
        content.repository.set_video_draft(
            tenant_id=tenant, asset_id=asset, changes={"status": "failed"}
        )
    jobs = [_job_count(tenant, c) for c in children]
    for child in children:
        _give_back(tenant, child)
    assert used() == 0
    spend = _spend(tenant)

    copy = CopyPayload(hook="", caption="Pruébala mañana", script="")
    assert not content.edit_variant(tenant_id=tenant, variant_id=variant, copy=copy, user_id=user)
    assert content.approval_videos(tenant_id=tenant, draft_id=clip)[0] == total
    approve()
    approve()  # twice
    assert used() == total
    for child in children:
        row = _row(tenant, child)
        assert (row.given, row.final_refund_reason) == ([], None)
        assert _rows(
            tenant,
            "SELECT count(*) FROM creation_charges WHERE draft_id=:d AND videos > 0",
            d=child,
        ) == [(1,)]
    expected = [n + int(missing and c == finals[0]) for c, n in zip(children, jobs, strict=True)]
    assert [_job_count(tenant, c) for c in children] == expected
    assert _spend(tenant) == spend
    if missing:  # a job of its own, paid by the row charged again
        assert _rows(
            tenant,
            "SELECT j.final_attempt, j.charge_id = c.id FROM creative_jobs j "
            "JOIN creation_charges c ON c.draft_id = j.draft_id AND c.revision = j.revision "
            "WHERE j.draft_id=:d AND j.kind='final' ORDER BY j.final_attempt DESC LIMIT 1",
            d=finals[0],
        ) == [(1, True)]
    with tenant_session(tenant) as session:
        video = session.scalars(
            text(
                "SELECT params->'draft'->>'status' FROM image_assets "
                "WHERE draft_id=:d AND media_type='video'"
            ),
            {"d": clip},
        ).all()
    assert "clip_final_pending" in video
