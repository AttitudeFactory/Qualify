"""m-25406905 against Postgres: a failed 1080p final that no retry can make. The screen and
`retry_final` give one answer from the job, its step and the block; nothing is ordered,
charged or given back twice, also with two requests at once; a part of a Clip that was
thrown out is never ordered. Real service, ledger and queue; no vendor, no file."""

from __future__ import annotations

import os
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier, Event
from time import sleep
from typing import Any
from uuid import UUID

import pytest
from qualify_creative.queue_errors import CANCELLED_TEXT, UNCERTAIN_VIDEO_TEXT
from qualify_shared.db.session import tenant_session, tenant_unit_of_work
from sqlalchemy import create_engine, text

from qualify_api.creative import job_queue as q
from qualify_api.creative.draft_mode import FINAL_EXPIRED_TEXT
from qualify_api.creative.failed_final_discard import (
    FailedFinalNotDiscardable,
    discard_failed_final,
)
from qualify_api.creative.final_retries import MAX_FINAL_ATTEMPTS, final_phase, retry_final_asset
from qualify_api.creative.final_review import nightly_maintenance

from .test_approve_after_kept_version_db import (
    _approve,
    _asset,
    _block,
    _edit,
    _final_fails,
    _jobs,
    _piece,
    _set_block,
    _used,
    _videos,
    assemble_at_the_sources_size,
    assembly_files,
    no_normalize_jobs,
)
from .test_cancel_keeps_version_db import _rows
from .test_clip_final_db import Dispatcher, _made, _service

pytestmark = pytest.mark.db

__all__ = ["assemble_at_the_sources_size", "assembly_files", "no_normalize_jobs"]

World = dict[str, Any]

_REFUND = "Te devolvimos sus segundos. "
_VIDEO = (
    "No pudimos preparar tu video final y ya no se puede intentar otra vez. "
    "Te devolvimos sus segundos. Crea otra publicación para tenerlo."
)
_CLIP = (
    "No pudimos preparar la versión final de una parte de tu video y ya no se puede "
    "intentar otra vez. Te devolvimos sus segundos. Crea otra publicación para tener tu "
    "video final."
)


def _run(tenant: UUID, sql: str, **params: Any) -> None:
    with tenant_session(tenant) as session:
        session.execute(text(sql), params)


def _job(draft: UUID, **values: Any) -> None:
    """The final's job as the worker leaves it (only its role writes these columns)."""
    fields = ", ".join(f"{name}=:{name}" for name in values)
    owner = create_engine(os.environ["QUALIFY_MIGRATION_DSN"])
    with owner.begin() as conn:
        conn.execute(
            text(f"UPDATE creative_jobs SET {fields} WHERE draft_id=:d AND kind='final'"),
            {"d": draft, **values},
        )
    owner.dispose()


def _failed_piece(monkeypatch: pytest.MonkeyPatch) -> tuple[World, UUID, UUID]:
    """An approved video whose final the vendor failed: its seconds given back."""
    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    _final_fails(world, draft)
    return world, draft, variant


def _never_asked_piece(monkeypatch: pytest.MonkeyPatch) -> tuple[World, UUID]:
    """An approved video whose final failed before the vendor was asked."""
    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    _job(draft, status="failed", last_error="ValueError")
    asset = _asset(world, draft)
    _set_block(world, asset, status="failed", error="no salio")
    world["content"]._refund_final_part(  # noqa: SLF001
        world["tenant"], draft, "final_failed", (asset,)
    )
    return world, draft


def _exhausted(world: World, draft: UUID) -> None:
    _job(draft, final_attempt=MAX_FINAL_ATTEMPTS - 1)
    _set_block(world, _asset(world, draft), final_attempt=MAX_FINAL_ATTEMPTS - 1)
    _run(
        world["tenant"],
        "UPDATE creative_pipeline_runs SET phase=:p WHERE draft_id=:d AND phase=:old",
        d=draft,
        p=final_phase(_asset(world, draft), MAX_FINAL_ATTEMPTS - 1),
        old=final_phase(_asset(world, draft), 0),
    )


def _deadline_passed(world: World, draft: UUID) -> None:
    passed = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    _set_block(world, _asset(world, draft), final_deadline=passed)


def _local_retries_spent(world: World, draft: UUID) -> None:
    _job(draft, last_error="finish_failed")
    _set_block(world, _asset(world, draft), final_local_retries=MAX_FINAL_ATTEMPTS)


def _paid_result(world: World, draft: UUID) -> None:
    _job(draft, last_error="finish_failed")


def _uncertain(world: World, draft: UUID) -> None:
    _set_block(
        world,
        _asset(world, draft),
        failure_reason="submission_uncertain",
        error=UNCERTAIN_VIDEO_TEXT,
    )


def _cancelled(world: World, draft: UUID) -> None:
    _set_block(world, _asset(world, draft), failure_reason="cancelled", error=CANCELLED_TEXT)


def _vendor_failed(world: World, draft: UUID) -> None:
    pass


def _screen(world: World, draft: UUID, monkeypatch: pytest.MonkeyPatch) -> Any:
    from Qualify import creative_provider as provider

    monkeypatch.setattr(provider, "production_content_service", lambda: world["content"])
    return provider.final_video_state(world["tenant"], draft)


def _retry(world: World, draft: UUID) -> None:
    world["content"].retry_final(tenant_id=world["tenant"], draft_id=draft)


def _tap(world: World, draft: UUID) -> None:
    """A tap, or one from a screen that still showed the button: a refusal is an answer."""
    from qualify_api.creative.service import InvalidTransition

    try:
        _retry(world, draft)
    except InvalidTransition:
        pass


def _twice_at_once(action: Callable[[], None]) -> None:
    gate = Barrier(2)

    def go() -> None:
        gate.wait(timeout=30)
        action()

    with ThreadPoolExecutor(max_workers=2) as pool:
        for done in [pool.submit(go), pool.submit(go)]:
            done.result(timeout=60)


def _money(world: World, draft: UUID) -> tuple[Any, ...]:
    return _used(world), _videos(world, draft)


@pytest.mark.parametrize(
    ("state", "works"),
    [
        (_vendor_failed, True),
        (_paid_result, True),
        (_exhausted, False),
        (_deadline_passed, False),
        (_local_retries_spent, False),
        (_uncertain, False),
        (_cancelled, False),
    ],
)
def test_the_screen_and_the_retry_give_the_same_answer(
    monkeypatch: pytest.MonkeyPatch, state: Callable[[World, UUID], None], works: bool
) -> None:
    world, draft, _variant = _failed_piece(monkeypatch)
    state(world, draft)
    offered = _screen(world, draft, monkeypatch).can_retry
    money, jobs = _money(world, draft), _jobs(world, draft)
    _twice_at_once(lambda: _tap(world, draft))
    asked = _block(world, draft)["status"] in ("rendering", "final_scheduled")
    assert offered is works and asked is works
    assert _money(world, draft) == money  # never charged again, never given back again
    if not works:
        assert _jobs(world, draft) == jobs
    else:  # two taps, one order; a result already paid is only finished
        assert len(_jobs(world, draft)) == len(jobs) + (state is _vendor_failed)


@pytest.mark.parametrize("state", [_exhausted, None, _deadline_passed])
def test_a_video_no_retry_can_make_says_why(
    monkeypatch: pytest.MonkeyPatch, state: Callable[[World, UUID], None] | None
) -> None:
    if state is None:
        world, draft = _never_asked_piece(monkeypatch)
    else:
        world, draft, _variant = _failed_piece(monkeypatch)
        state(world, draft)
    seen = _screen(world, draft, monkeypatch)
    assert seen.note == _VIDEO and seen.tone == "warn"
    assert seen.final_expired and not seen.can_retry and not seen.rendering
    # the piece's own page and «Revisa el video final» say the same
    from Qualify import creative_provider, final_review_provider

    detail = creative_provider.draft_detail(world["tenant"], draft)
    assert detail is not None and detail.video_draft == seen
    monkeypatch.setattr(
        final_review_provider, "production_content_service", lambda: world["content"]
    )
    monkeypatch.setattr(final_review_provider, "issue_view_path", lambda *_a: "/v")
    panel, _manifest = final_review_provider.load_final_panel(world["tenant"], draft, world["user"])
    assert panel.note == _VIDEO and panel.create_another and not panel.can_retry
    # not on record (another business's rows are never read either): not said
    _run(
        world["tenant"],
        "UPDATE creation_charges SET final_refunded_assets='{}', final_refunded_at=NULL "
        "WHERE draft_id=:d",
        d=draft,
    )
    assert _screen(world, draft, monkeypatch).note == _VIDEO.replace(_REFUND, "")


def test_a_final_that_never_reached_the_vendor_is_not_asked_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, draft = _never_asked_piece(monkeypatch)
    money, jobs = _money(world, draft), _jobs(world, draft)
    _twice_at_once(lambda: _retry(world, draft))
    assert _money(world, draft) == money and _jobs(world, draft) == jobs
    assert _block(world, draft)["status"] == "failed"


def test_a_gallery_with_one_final_lost_only_gives_back_the_other(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One slide past its deadline, the other never sent before a new text: the tap gives
    the second one's seconds back and asks the vendor nothing."""
    world, draft, variant = _piece(monkeypatch, videos=2)
    _approve(world, draft, variant)
    first, second = (
        row[0]
        for row in _rows(
            world["tenant"],
            "SELECT id FROM image_assets WHERE draft_id=:d ORDER BY position",
            d=draft,
        )
    )
    _job(draft, status="failed", last_error="ValueError")
    passed = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    _set_block(world, first, status="failed", error="no salio", final_deadline=passed)
    world["content"]._refund_final_part(  # noqa: SLF001
        world["tenant"], draft, "final_failed", (first,)
    )
    _edit(world, variant)
    # approved again by an app that did not free it yet
    _run(world["tenant"], "UPDATE content_drafts SET status='approved' WHERE id=:d", d=draft)
    _run(
        world["tenant"],
        "UPDATE creative_pipeline_runs SET prepared_version=dirty_version WHERE draft_id=:d",
        d=draft,
    )
    assert _screen(world, draft, monkeypatch).can_retry
    used, jobs = _used(world), _jobs(world, draft)
    _retry(world, draft)
    assert _used(world) < used and _jobs(world, draft) == jobs
    after = _money(world, draft)
    seen = _screen(world, draft, monkeypatch)
    assert seen.note == _VIDEO and not seen.can_retry
    _twice_at_once(lambda: _retry(world, draft))
    assert _money(world, draft) == after and _jobs(world, draft) == jobs


def test_a_button_that_stops_working_with_the_screen_open_asks_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, draft, _variant = _failed_piece(monkeypatch)
    assert _screen(world, draft, monkeypatch).can_retry
    _deadline_passed(world, draft)
    money, jobs = _money(world, draft), _jobs(world, draft)
    _retry(world, draft)
    assert _money(world, draft) == money and _jobs(world, draft) == jobs
    assert _screen(world, draft, monkeypatch).note == _VIDEO


# -- a Clip with a scene ---------------------------------------------------------------


class Queued(Dispatcher):
    supports_deferred_final = True


def _failed_clip(monkeypatch: pytest.MonkeyPatch, *, asked: bool = True) -> World:
    """An approved Clip whose scene's final failed, on the queue's path: at the vendor, or
    (`asked=False`) before it was asked."""
    world = _made(monkeypatch)
    content = world["content"] = _service(Queued())
    tenant, clip, scene = world["tenant"], world["clip"], world["scene"]
    (variant,) = world["repo"].variants_for(tenant_id=tenant, draft_id=clip)
    content.approve(tenant_id=tenant, draft_id=clip, variant_id=variant.id, user_id=world["user"])
    with tenant_session(tenant) as session:
        q.enqueue_job(
            session,
            tenant_id=tenant,
            draft_id=scene,
            revision=1,
            kind=q.KIND_FINAL,
            vendor_model=q.SEEDANCE_POOL,
            lane=q.LANE_IMMEDIATE,
        )
        session.execute(
            text(
                "INSERT INTO creative_pipeline_runs "
                "(tenant_id, draft_id, revision, phase, pipeline_version) "
                "VALUES (:t, :d, 1, :p, 'test')"
            ),
            {"t": tenant, "d": scene, "p": final_phase(world["scene_asset"], 0)},
        )
    _job(
        scene,
        status="failed",
        vendor_task_id="paid" if asked else None,
        last_error="failed" if asked else "ValueError",
    )
    repo = world["repo"]
    repo.set_video_draft(
        tenant_id=tenant,
        asset_id=world["scene_asset"],
        changes={"status": "failed", "error": "no salio", "final_origin": "approval"},
    )
    content._refund_final_part(tenant, scene, "final_failed", (world["scene_asset"],))  # noqa: SLF001
    return world


def _clip_money(world: World) -> list[Any]:
    return _rows(
        world["tenant"],
        "SELECT draft_id, revision, videos, video_seconds, final_refunded_assets "
        "FROM creation_charges WHERE draft_id IN (:c, :s) ORDER BY draft_id, revision",
        c=world["clip"],
        s=world["scene"],
    )


@pytest.mark.parametrize("works", [True, False])
def test_the_clips_screen_and_retry_give_the_same_answer(
    monkeypatch: pytest.MonkeyPatch, works: bool
) -> None:
    world = _failed_clip(monkeypatch, asked=works)
    content, tenant, clip = world["content"], world["tenant"], world["clip"]
    view = content.clip_final_view(tenant_id=tenant, clip_id=clip)
    assert view.can_retry is works
    if not works:
        assert view.state == "expired" and view.owner_text == _CLIP
    money, jobs = _clip_money(world), _jobs(world, world["scene"])
    _twice_at_once(lambda: _retry(world, clip))
    assert _clip_money(world) == money
    assert len(_jobs(world, world["scene"])) == len(jobs) + works


def _discard(world: World) -> None:
    discard_failed_final(
        tenant_id=world["tenant"], draft_id=world["clip"], user_id=world["user"], reason="no"
    )


def _retry_part(world: World) -> str:
    return retry_final_asset(
        tenant_id=world["tenant"], draft_id=world["scene"], asset_id=world["scene_asset"]
    )


def test_a_part_of_a_thrown_out_clip_is_never_ordered(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _failed_clip(monkeypatch)
    _discard(world)
    money, jobs = _clip_money(world), _jobs(world, world["scene"])
    assert _retry_part(world) == "blocked"
    # nor by the night's own retry of a temporary failure
    now = datetime.now(UTC)
    world["repo"].set_video_draft(
        tenant_id=world["tenant"],
        asset_id=world["scene_asset"],
        changes={
            "final_transient_failure": True,
            "final_batch_not_before": (now - timedelta(minutes=1)).isoformat(),
        },
    )
    nightly_maintenance((world["tenant"],), now=now)
    assert _clip_money(world) == money and _jobs(world, world["scene"]) == jobs


def test_discarding_while_retrying_leaves_one_of_the_two(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _failed_clip(monkeypatch)
    jobs = len(_jobs(world, world["scene"]))
    gate, outcomes = Barrier(2), {}

    def discard() -> None:
        gate.wait(timeout=30)
        try:
            _discard(world)
            outcomes["discard"] = True
        except FailedFinalNotDiscardable:
            outcomes["discard"] = False

    def retry() -> None:
        gate.wait(timeout=30)
        outcomes["retry"] = _retry_part(world)

    with ThreadPoolExecutor(max_workers=2) as pool:
        for done in [pool.submit(discard), pool.submit(retry)]:
            done.result(timeout=60)
    ordered = len(_jobs(world, world["scene"])) - jobs
    assert (outcomes["discard"], outcomes["retry"], ordered) in (
        (True, "blocked", 0),
        (False, "created", 1),
    )


# -- the corrections of the review --------------------------------------------------------


def _scene(world: World, draft: UUID, asset: UUID, *, asked: str | None) -> None:
    """The job and run of one scene's final, failed: at the vendor, or before it."""
    with tenant_session(world["tenant"]) as session:
        q.enqueue_job(
            session,
            tenant_id=world["tenant"],
            draft_id=draft,
            revision=1,
            kind=q.KIND_FINAL,
            vendor_model=q.SEEDANCE_POOL,
            lane=q.LANE_IMMEDIATE,
        )
        session.execute(
            text(
                "INSERT INTO creative_pipeline_runs "
                "(tenant_id, draft_id, revision, phase, pipeline_version) "
                "VALUES (:t, :d, 1, :p, 'test')"
            ),
            {"t": world["tenant"], "d": draft, "p": final_phase(asset, 0)},
        )
    _job(draft, status="failed", vendor_task_id=asked, last_error="failed")


def _add_scene(world: World) -> tuple[UUID, UUID]:
    """A second scene of the Clip, made and waiting for approval. Returns draft and video."""
    from .test_clip_final_db import (
        Decimal,
        _variant,
        _video,
        cs,
        scenes_db,
    )

    tenant, clip, repo = world["tenant"], world["clip"], world["repo"]
    item = scenes_db._item(tenant, 6.0, 6)
    brief = scenes_db._clip(world["brand"], tenant, item)
    second = repo.insert_brief_and_draft(
        tenant_id=tenant,
        user_id=world["user"],
        brief=cs.scene_brief(brief, item),
        voice_profile_version=1,
        pipeline_version="creative-v1",
        parent_draft_id=clip,
        part_index=2,
    )
    block = {
        "status": "draft",
        "task_id": "cgt-draft-2",
        "created_at": datetime.now(UTC).timestamp(),
        "model": cs.SCENE_MODEL,
        "duration_seconds": 6,
        "finish": "video",
    }
    repo.finish_generation(
        tenant_id=tenant,
        draft_id=second,
        brand_id=world["brand"],
        new_status="generated",
        failure_reason=None,
        variants=(_variant(),),
        usage=(),
        spent_usd=Decimal(0),
        media=(_video(f"t/{tenant}/generated/{second}/r1/scene.mp4", {"draft": block}),),
    )
    (video,) = repo.draft_videos_for(tenant_id=tenant, draft_id=second)
    with tenant_session(tenant) as session:
        session.execute(
            text(
                "UPDATE image_assets SET params = jsonb_set(params, '{local,character_scenes}', "
                "params->'local'->'character_scenes' || jsonb_build_array(jsonb_build_object("
                "'draft_id', CAST(:d AS text), 'asset_id', CAST(:a AS text)))) WHERE draft_id=:c"
            ),
            {"d": str(second), "a": str(video.id), "c": clip},
        )
    return second, video.id


def _doubt_and_failed(monkeypatch: pytest.MonkeyPatch) -> tuple[World, UUID, UUID]:
    """An approved Clip with two scenes: A's final in doubt, B's failed at the vendor (a
    temporary failure the night would retry). Returns B's draft and video."""
    world = _made(monkeypatch)
    tenant, clip, repo = world["tenant"], world["clip"], world["repo"]
    second, video = _add_scene(world)
    content = world["content"] = _service(Queued())
    (variant,) = repo.variants_for(tenant_id=tenant, draft_id=clip)
    content.approve(tenant_id=tenant, draft_id=clip, variant_id=variant.id, user_id=world["user"])
    a, a_video = world["scene"], world["scene_asset"]
    night = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    for draft, asset, asked, changes in (
        (
            a,
            a_video,
            None,
            {"failure_reason": "submission_uncertain", "error": UNCERTAIN_VIDEO_TEXT},
        ),
        (
            second,
            video,
            "paid-b",
            {"error": "no salio", "final_transient_failure": True, "final_batch_not_before": night},
        ),
    ):
        _scene(world, draft, asset, asked=asked)
        repo.set_video_draft(
            tenant_id=tenant,
            asset_id=asset,
            changes={"status": "failed", "final_origin": "approval", **changes},
        )
        content._refund_final_part(tenant, draft, "final_failed", (asset,))  # noqa: SLF001
    return world, second, video


def _everything(world: World, *scenes: UUID) -> tuple[Any, ...]:
    return (
        _rows(
            world["tenant"],
            "SELECT draft_id, revision, videos, video_seconds, final_refunded_assets "
            "FROM creation_charges ORDER BY draft_id, revision",
        ),
        [_jobs(world, scene) for scene in scenes],
        _used(world),
    )


def test_approving_again_a_clip_that_can_have_no_final_asks_and_charges_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, second, _video_b = _doubt_and_failed(monkeypatch)
    content, tenant, clip = world["content"], world["tenant"], world["clip"]
    (variant,) = world["repo"].variants_for(tenant_id=tenant, draft_id=clip)
    _edit(world, variant.id)
    assert content.approval_videos(tenant_id=tenant, draft_id=clip) is None
    before = _everything(world, world["scene"], second)
    asked = list(content.dispatcher.finals)
    content.approve(tenant_id=tenant, draft_id=clip, variant_id=variant.id, user_id=world["user"])
    assert _everything(world, world["scene"], second) == before
    assert content.dispatcher.finals == asked
    view = content.clip_final_view(tenant_id=tenant, clip_id=clip)
    assert view.state == "expired" and not view.can_retry
    assert view.owner_text.startswith("No pudimos confirmar")


def test_the_night_asks_nothing_more_of_a_clip_that_can_have_no_final(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, second, _video_b = _doubt_and_failed(monkeypatch)
    before = _everything(world, world["scene"], second)
    nightly_maintenance((world["tenant"],), now=datetime.now(UTC))
    assert _everything(world, world["scene"], second) == before


def _gallery(monkeypatch: pytest.MonkeyPatch) -> tuple[World, UUID, UUID, UUID, UUID]:
    world, draft, variant = _piece(monkeypatch, videos=2)
    _approve(world, draft, variant)
    first, second = (
        row[0]
        for row in _rows(
            world["tenant"],
            "SELECT id FROM image_assets WHERE draft_id=:d ORDER BY position",
            d=draft,
        )
    )
    return world, draft, variant, first, second


@pytest.mark.parametrize("dead", ["deadline", "cancelled"])
def test_the_night_asks_nothing_more_of_a_gallery_with_a_dead_video(
    monkeypatch: pytest.MonkeyPatch, dead: str
) -> None:
    world, draft, _variant_id, first, second = _gallery(monkeypatch)
    now = datetime.now(UTC)
    _job(draft, status="failed", last_error="failed")
    owner = create_engine(os.environ["QUALIFY_MIGRATION_DSN"])
    with owner.begin() as conn:
        conn.execute(
            text("UPDATE creative_jobs SET vendor_task_id=id::text WHERE draft_id=:d"),
            {"d": draft},
        )
    owner.dispose()
    gone = (
        {"final_deadline": (now - timedelta(hours=1)).isoformat()}
        if dead == "deadline"
        else {"failure_reason": "cancelled", "error": CANCELLED_TEXT}
    )
    _set_block(world, first, **{"status": "failed", "error": "no salio", **gone})
    _set_block(
        world,
        second,
        status="failed",
        error="no salio",
        final_origin="approval",
        final_transient_failure=True,
        final_batch_not_before=(now - timedelta(minutes=1)).isoformat(),
    )
    jobs = _jobs(world, draft)
    nightly_maintenance((world["tenant"],), now=now)
    assert _jobs(world, draft) == jobs


@pytest.mark.parametrize("left", ["parked", "kept"])
def test_a_dead_gallery_offers_the_tap_only_when_it_gives_something_back(
    monkeypatch: pytest.MonkeyPatch, left: str
) -> None:
    """One slide past its deadline; the other left behind by a new text: parked (never at
    the vendor: cancelled and given back) or kept (paid: nothing to give)."""
    world, draft, variant, first, second = _gallery(monkeypatch)
    _job(draft, status="failed", last_error="ValueError")
    passed = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    _set_block(world, first, status="failed", error="no salio", final_deadline=passed)
    world["content"]._refund_final_part(  # noqa: SLF001
        world["tenant"], draft, "final_failed", (first,)
    )
    _edit(world, variant)
    _run(world["tenant"], "UPDATE content_drafts SET status='approved' WHERE id=:d", d=draft)
    _run(
        world["tenant"],
        "UPDATE creative_pipeline_runs SET prepared_version=dirty_version WHERE draft_id=:d",
        d=draft,
    )
    if left == "parked":
        owner = create_engine(os.environ["QUALIFY_MIGRATION_DSN"])
        with owner.begin() as conn:
            conn.execute(
                text(
                    "UPDATE creative_jobs SET status='queued', not_before='9999-01-01Z', "
                    "finished_at=NULL WHERE draft_id=:d AND position="
                    "(SELECT position FROM image_assets WHERE id=:a)"
                ),
                {"d": draft, "a": second},
            )
        owner.dispose()
    else:
        _set_block(world, second, raw_final={"key": "t/kept.mp4"})
    before = _money(world, draft), _jobs(world, draft)
    seen = _screen(world, draft, monkeypatch)
    assert seen.can_retry is (left == "parked")
    _twice_at_once(lambda: _retry(world, draft))
    if left == "kept":
        assert (_money(world, draft), _jobs(world, draft)) == before
        assert seen.note == _VIDEO
        return
    assert _used(world) < before[0][0]
    assert sorted(status for _rev, status in _jobs(world, draft)) == ["cancelled", "failed"]
    after = _screen(world, draft, monkeypatch)
    assert not after.can_retry and after.note == _VIDEO


@pytest.mark.parametrize("first", ["retry", "discard"])
def test_the_clips_retry_and_discard_never_wait_for_each_other(
    monkeypatch: pytest.MonkeyPatch, first: str
) -> None:
    """One holds its first locks while the other starts: both end, neither is shot down as a
    deadlock."""
    from qualify_api.creative import failed_final_discard, service

    world = _failed_clip(monkeypatch)
    held = Event()
    if first == "retry":
        real = service.lock_piece

        def lock_piece(session: Any, draft: UUID) -> Any:
            found = real(session, draft)
            if draft == world["clip"] and not held.is_set():
                held.set()
                sleep(2)
            return found

        monkeypatch.setattr(service, "lock_piece", lock_piece)
    else:
        lock = failed_final_discard.lock_finals

        def lock_finals(session: Any, draft: UUID) -> None:
            lock(session, draft)
            if draft == world["scene"]:
                held.set()
                sleep(2)

        monkeypatch.setattr(failed_final_discard, "lock_finals", lock_finals)

    def retry() -> None:
        # one transaction, as `transactional_dispatch` makes it with the real queue
        with tenant_unit_of_work(world["tenant"]):
            _tap(world, world["clip"])

    def discard() -> None:
        try:
            _discard(world)
        except FailedFinalNotDiscardable:
            pass

    actions = [retry, discard]
    if first == "discard":
        actions.reverse()
    with ThreadPoolExecutor(max_workers=2) as pool:
        holder = pool.submit(actions[0])
        assert held.wait(timeout=30)
        other = pool.submit(actions[1])
        holder.result(timeout=60)
        other.result(timeout=60)


@pytest.mark.parametrize("state", ["uncertain", "cancelled", "expired"])
def test_revisa_el_video_says_what_the_pieces_page_says(
    monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    from Qualify import creative_provider, final_review_provider
    from Qualify.final_review_vm import final_state

    world, draft, _variant_id = _failed_piece(monkeypatch)
    if state == "expired":
        _set_block(world, _asset(world, draft), error=FINAL_EXPIRED_TEXT)
    else:
        {"uncertain": _uncertain, "cancelled": _cancelled}[state](world, draft)
    seen = _screen(world, draft, monkeypatch)
    for module in (creative_provider, final_review_provider):
        monkeypatch.setattr(module, "production_content_service", lambda: world["content"])
    monkeypatch.setattr(final_review_provider, "issue_view_path", lambda *_a: "/v")
    panel, _manifest = final_review_provider.load_final_panel(world["tenant"], draft, world["user"])
    assert (panel.badge, panel.tone, panel.note) == (seen.badge, seen.tone, seen.note)
    assert panel.note != final_state("other_version")[2] and "Inténtalo" not in panel.note
    assert not panel.can_retry and panel.create_another is (state != "uncertain")


def test_a_clip_with_no_failed_part_reads_no_retry_and_a_part_no_stranded_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from qualify_api.creative import final_orders

    world = _failed_clip(monkeypatch)
    content, tenant, clip = world["content"], world["tenant"], world["clip"]

    def never(*_a: Any, **_kw: Any) -> None:
        raise AssertionError("not needed")

    monkeypatch.setattr(final_orders, "_waiting", never)
    assert content.clip_final_view(tenant_id=tenant, clip_id=clip).can_retry
    world["repo"].set_video_draft(
        tenant_id=tenant, asset_id=world["scene_asset"], changes={"status": "rendering"}
    )
    monkeypatch.setattr(content, "_closed_videos", never)
    assert content.clip_final_view(tenant_id=tenant, clip_id=clip).state == "waiting"


# -- a final the vendor finished and the worker gave up closing ---------------------------

_OLD_STAMP = 1_000_000.0


def _unclosed(
    world: World, draft: UUID, asset: UUID, *, task: bool, result: bool, hours: float = 1
) -> None:
    """The job failed `finish_failed` and the block left `rendering`, long stale and past
    its preview's days; with or without the vendor's id and the stored result."""
    _job(
        draft,
        status="failed",
        last_error="finish_failed",
        vendor_task_id="t" if task else None,
        finished_at=datetime.now(UTC) - timedelta(hours=hours),
    )
    if result:
        _run(
            world["tenant"],
            "INSERT INTO creative_pipeline_steps "
            "(tenant_id, draft_id, revision, phase, step, job_id, request, result) "
            "SELECT :t, :d, revision, :p, 0, id, '{}', '{}' FROM creative_jobs "
            "WHERE draft_id=:d AND kind='final' "
            "AND position=(SELECT position FROM image_assets WHERE id=:a)",
            t=world["tenant"],
            d=draft,
            p=final_phase(asset, 0),
            a=asset,
        )
    _run(
        world["tenant"],
        "UPDATE creative_pipeline_runs SET prepared_version=dirty_version WHERE draft_id=:d",
        d=draft,
    )
    world["content"].repository.set_video_draft(
        tenant_id=world["tenant"],
        asset_id=asset,
        changes={"status": "rendering", "rendering_at": _OLD_STAMP, "created_at": _OLD_STAMP},
    )


_RECOVERABLE = [(True, False), (True, True), (False, True)]


@pytest.mark.parametrize(("task", "result"), _RECOVERABLE)
def test_a_paid_final_left_unclosed_is_neither_lost_nor_given_back(
    monkeypatch: pytest.MonkeyPatch, task: bool, result: bool
) -> None:
    from Qualify import creative_provider, final_review_provider

    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    _unclosed(world, draft, _asset(world, draft), task=task, result=result)
    money, jobs = _money(world, draft), _jobs(world, draft)
    seen = _screen(world, draft, monkeypatch)
    assert seen.rendering and not seen.can_retry and "Te devolvimos" not in seen.note
    monkeypatch.setattr(
        final_review_provider, "production_content_service", lambda: world["content"]
    )
    monkeypatch.setattr(final_review_provider, "issue_view_path", lambda *_a: "/v")
    panel, _manifest = final_review_provider.load_final_panel(world["tenant"], draft, world["user"])
    assert panel.state == "rendering" and not panel.can_retry and not panel.create_another
    detail = creative_provider.draft_detail(world["tenant"], draft)
    assert detail is not None and detail.video_draft == seen
    assert world["content"].closed_final(tenant_id=world["tenant"], draft_id=draft) is None
    _retry(world, draft)
    nightly_maintenance((world["tenant"],), now=datetime.now(UTC))
    assert (_money(world, draft), _jobs(world, draft)) == (money, jobs)
    assert _block(world, draft)["status"] == "rendering"
    with pytest.raises(FailedFinalNotDiscardable):
        discard_failed_final(
            tenant_id=world["tenant"], draft_id=draft, user_id=world["user"], reason="no"
        )


def test_a_final_left_unclosed_with_neither_id_nor_result_stays_as_today(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    _unclosed(world, draft, _asset(world, draft), task=False, result=False)
    _set_block(world, _asset(world, draft), created_at=datetime.now(UTC).timestamp())
    assert not _screen(world, draft, monkeypatch).rendering


@pytest.mark.parametrize("sibling", ["alone", "beside_a_failed_one"])
@pytest.mark.parametrize(("task", "result"), _RECOVERABLE)
def test_a_clips_paid_part_left_unclosed_is_neither_lost_nor_given_back(
    monkeypatch: pytest.MonkeyPatch, task: bool, result: bool, sibling: str
) -> None:
    if sibling == "alone":
        world = _failed_clip(monkeypatch, asked=False)
        scene, asset = world["scene"], world["scene_asset"]
        _run(
            world["tenant"],
            "UPDATE creation_charges SET final_refunded_assets='{}', final_refunded_at=NULL "
            "WHERE draft_id=:d",
            d=scene,
        )
        other = None
    else:
        world, other, _video = _doubt_and_failed(monkeypatch)
        scene, asset = world["scene"], world["scene_asset"]
        _run(
            world["tenant"],
            "UPDATE creation_charges SET final_refunded_assets='{}', final_refunded_at=NULL "
            "WHERE draft_id=:d",
            d=scene,
        )
    content, tenant, clip = world["content"], world["tenant"], world["clip"]
    _unclosed(world, scene, asset, task=task, result=result)
    money, jobs = _clip_money(world), _jobs(world, scene)
    view = content.clip_final_view(tenant_id=tenant, clip_id=clip)
    if other is None:
        assert view.state == "waiting" and not view.can_retry
    else:  # the other part failed: nothing of the unclosed one is named nor promised
        assert world["scene"] not in view.failed_children
    _tap(world, clip)
    nightly_maintenance((tenant,), now=datetime.now(UTC))
    assert (_clip_money(world), _jobs(world, scene)) == (money, jobs)
    status = _rows(
        tenant, "SELECT params->'draft'->>'status' FROM image_assets WHERE id=:a", a=asset
    )
    assert status[0][0] == "rendering"
    with pytest.raises(FailedFinalNotDiscardable):
        _discard(world)


# -- the read before approving --------------------------------------------------------------


def _announced_and_charged(world: World, variant: UUID) -> tuple[Any, int]:
    """Approve the Clip; what was announced before, and the videos charged by it."""
    content, tenant, clip = world["content"], world["tenant"], world["clip"]
    announced = content.approval_videos(tenant_id=tenant, draft_id=clip)
    before = _used(world)
    content.approve(tenant_id=tenant, draft_id=clip, variant_id=variant, user_id=world["user"])
    return announced, _used(world) - before


@pytest.mark.parametrize("new_part", [False, True])
def test_approving_again_orders_once_a_part_that_failed_for_now(
    monkeypatch: pytest.MonkeyPatch, new_part: bool
) -> None:
    world = _failed_clip(monkeypatch)
    content, tenant, clip = world["content"], world["tenant"], world["clip"]
    (variant,) = world["repo"].variants_for(tenant_id=tenant, draft_id=clip)
    second = _add_scene(world)[0] if new_part else None
    _edit(world, variant.id)
    jobs = len(_jobs(world, world["scene"]))
    announced, charged = _announced_and_charged(world, variant.id)
    assert len(_jobs(world, world["scene"])) == jobs + 1
    if second is None:
        assert (announced, charged) == (None, 0)  # given back already: never charged again
    else:
        assert second in content.dispatcher.finals
        assert announced is not None and announced[0] == charged > 0


@pytest.mark.parametrize("dead", [False, True])
def test_the_clips_own_charges_and_avatar_blocks_follow_whether_it_is_dead(
    monkeypatch: pytest.MonkeyPatch, dead: bool
) -> None:
    from qualify_api.creative.creations import VideoCharge

    world = _doubt_and_failed(monkeypatch)[0] if dead else _failed_clip(monkeypatch)
    content, tenant, clip = world["content"], world["tenant"], world["clip"]
    (variant,) = world["repo"].variants_for(tenant_id=tenant, draft_id=clip)
    _edit(world, variant.id)
    monkeypatch.setattr(
        content,
        "_clip_avatar_charges",
        # a revision of its own: a row no approval charged yet
        lambda *_a: (VideoCharge(draft_id=clip, revision=99, videos=1, seconds=7),),
    )
    announced, charged = _announced_and_charged(world, variant.id)
    taken = [row for row in _videos(world, clip) if row[0] == 99]
    if dead:
        assert (announced, charged, taken) == (None, 0, [])
    else:
        assert announced is not None and announced[0] == charged > 0 and len(taken) == 1


def test_an_approved_video_never_ordered_is_not_lost(monkeypatch: pytest.MonkeyPatch) -> None:
    world, draft, variant = _piece(monkeypatch)
    _run(world["tenant"], "UPDATE content_drafts SET status='approved' WHERE id=:d", d=draft)
    assert world["content"].closed_final(tenant_id=world["tenant"], draft_id=draft) is None
    assert _screen(world, draft, monkeypatch).can_retry
    _retry(world, draft)
    assert len(_jobs(world, draft)) == 1


# -- the limits of a paid final left unclosed -------------------------------------------------


@pytest.mark.parametrize(("hours", "result"), [(23.0, False), (25.0, False), (25.0, True)])
def test_a_paid_final_left_unclosed_is_on_its_way_until_its_recovery_ends(
    monkeypatch: pytest.MonkeyPatch, hours: float, result: bool
) -> None:
    """m-25419928: only `final_recovery` says it is lost, with its seconds back."""
    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    _unclosed(world, draft, _asset(world, draft), task=True, result=result, hours=hours)
    money, jobs = _money(world, draft), _jobs(world, draft)
    seen = _screen(world, draft, monkeypatch)
    text_ = world["content"].closed_final(tenant_id=world["tenant"], draft_id=draft)
    assert seen.rendering and not seen.can_retry and text_ is None
    _tap(world, draft)
    nightly_maintenance((world["tenant"],), now=datetime.now(UTC))
    assert (_money(world, draft), _jobs(world, draft)) == (money, jobs)
    assert _block(world, draft)["status"] == "rendering"
    with pytest.raises(FailedFinalNotDiscardable):
        discard_failed_final(
            tenant_id=world["tenant"], draft_id=draft, user_id=world["user"], reason="no"
        )


@pytest.mark.parametrize("hours", [23.0, 25.0])
def test_a_clips_paid_part_is_on_its_way_until_its_recovery_ends(
    monkeypatch: pytest.MonkeyPatch, hours: float
) -> None:
    world = _failed_clip(monkeypatch, asked=False)
    content, tenant, clip = world["content"], world["tenant"], world["clip"]
    scene, asset = world["scene"], world["scene_asset"]
    _run(
        tenant,
        "UPDATE creation_charges SET final_refunded_assets='{}', final_refunded_at=NULL "
        "WHERE draft_id=:d",
        d=scene,
    )
    _unclosed(world, scene, asset, task=True, result=False, hours=hours)
    money, jobs = _clip_money(world), _jobs(world, scene)
    view = content.clip_final_view(tenant_id=tenant, clip_id=clip)
    assert (view.state, view.can_retry) == ("waiting", False)
    _tap(world, clip)
    nightly_maintenance((tenant,), now=datetime.now(UTC))
    assert (_clip_money(world), _jobs(world, scene)) == (money, jobs)
    with pytest.raises(FailedFinalNotDiscardable):
        _discard(world)


def test_retrying_an_expired_video_never_gives_back_the_paid_one_beside_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from qualify_api.creative.service import DraftExpired

    world, draft, _variant_id, first, second = _gallery(monkeypatch)
    _unclosed(world, draft, first, task=True, result=False)
    _set_block(world, second, status="failed", error="no salio", created_at=_OLD_STAMP)
    with pytest.raises(DraftExpired):
        _retry(world, draft)
    status = _rows(
        world["tenant"], "SELECT params->'draft'->>'status' FROM image_assets WHERE id=:a", a=first
    )
    assert status[0][0] == "rendering"
    refunded = _rows(
        world["tenant"],
        "SELECT unnest(final_refunded_assets) FROM creation_charges WHERE draft_id=:d",
        d=draft,
    )
    assert first not in [row[0] for row in refunded]


def test_the_page_of_a_final_cancelled_in_the_queue_can_start_another(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from Qualify import creative_provider

    from qualify_api.creative.queue_visibility import cancel_queued

    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    assert cancel_queued(tenant_id=world["tenant"], draft_id=draft, user_id=world["user"])
    monkeypatch.setenv("QUALIFY_CREATIVE_DISPATCHER", "queue")
    monkeypatch.setattr(creative_provider, "production_content_service", lambda: world["content"])
    detail = creative_provider.draft_detail(world["tenant"], draft)
    assert detail is not None and detail.status == "approved"
    assert detail.queue.cancelled and not detail.queue.kept_previous
    assert detail.video_draft.final_expired and not detail.video_draft.can_retry


# -- m-25419928: what the screen says of a paid final being recovered --------------------------

_ON_ITS_WAY = "Tu video final sigue en camino. No tienes que hacer nada."


@pytest.mark.parametrize(("task", "result"), _RECOVERABLE)
def test_the_page_and_the_review_panel_say_a_recovering_final_is_on_its_way(
    monkeypatch: pytest.MonkeyPatch, task: bool, result: bool
) -> None:
    from Qualify import final_review_provider as panel

    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    _unclosed(world, draft, _asset(world, draft), task=task, result=result)
    seen = _screen(world, draft, monkeypatch)
    assert (seen.note, seen.can_retry) == (_ON_ITS_WAY, False)
    monkeypatch.setattr(panel, "production_content_service", lambda: world["content"])
    loaded, _ = panel.load_final_panel(world["tenant"], draft, world["user"])
    assert (loaded.note, loaded.can_retry) == (_ON_ITS_WAY, False)


def test_a_final_waiting_for_its_preparation_offers_no_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    _job(draft, status="queued", not_before=datetime(9999, 1, 1, tzinfo=UTC))
    _set_block(world, _asset(world, draft), status="rendering", rendering_at=_OLD_STAMP)
    seen = _screen(world, draft, monkeypatch)
    assert (seen.note, seen.can_retry) == (_ON_ITS_WAY, False)


def test_a_lost_final_says_the_seconds_given_back_and_can_be_thrown_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from qualify_api.creative.draft_mode import FINAL_LOST, FINAL_LOST_TEXT, lost_final_text

    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    asset = _asset(world, draft)
    _job(draft, status="failed", vendor_task_id="t", last_error="finish_failed")
    _set_block(world, asset, status="failed", error=FINAL_LOST_TEXT, **{FINAL_LOST: True})
    world["content"]._refund_final_part(world["tenant"], draft, FINAL_LOST, (asset,))  # noqa: SLF001
    seen = _screen(world, draft, monkeypatch)
    words = world["content"].closed_final(tenant_id=world["tenant"], draft_id=draft)
    assert words is not None and words.startswith(lost_final_text(given_back=True, seconds=6)[:30])
    assert (seen.note, seen.can_retry) == (words, False)
    discard_failed_final(
        tenant_id=world["tenant"], draft_id=draft, user_id=world["user"], reason="no"
    )


def test_a_recovered_clip_never_asks_the_part_it_approved_without_charging(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A part approved while the Clip could have no final was never charged: once the lost
    one comes back, «Intentar de nuevo» is not offered for it and a tap asks nothing."""
    world = _failed_clip(monkeypatch)
    content, tenant, clip = world["content"], world["tenant"], world["clip"]
    (variant,) = world["repo"].variants_for(tenant_id=tenant, draft_id=clip)
    second, _video = _add_scene(world)
    asset = world["scene_asset"]
    world["repo"].set_video_draft(
        tenant_id=tenant,
        asset_id=asset,
        changes={"failure_reason": "submission_uncertain", "error": UNCERTAIN_VIDEO_TEXT},
    )
    _edit(world, variant.id)
    content.approve(tenant_id=tenant, draft_id=clip, variant_id=variant.id, user_id=world["user"])
    world["repo"].set_video_draft(
        tenant_id=tenant,
        asset_id=asset,
        changes={
            "status": "final_ready",
            "failure_reason": None,
            "error": None,
            "final_object_key": "k",
        },
    )
    view = content.clip_final_view(tenant_id=tenant, clip_id=clip)
    assert not view.can_retry
    money = _clip_money(world)
    _tap(world, clip)
    assert not _jobs(world, second) and _clip_money(world) == money


def test_a_lost_final_past_its_preview_days_still_says_it_was_given_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Neither the screen, a tap from an older one nor the night turns it into an expired
    preview."""
    from qualify_api.creative.draft_mode import FINAL_LOST, FINAL_LOST_TEXT

    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    asset = _asset(world, draft)
    _job(draft, status="failed", vendor_task_id="t", last_error="finish_failed")
    _set_block(
        world,
        asset,
        status="failed",
        error=FINAL_LOST_TEXT,
        created_at=_OLD_STAMP,
        **{FINAL_LOST: True},
    )
    world["content"]._refund_final_part(world["tenant"], draft, FINAL_LOST, (asset,))  # noqa: SLF001
    seen = _screen(world, draft, monkeypatch)
    words = world["content"].closed_final(tenant_id=world["tenant"], draft_id=draft)
    assert words is not None and "te devolvimos" in words
    assert (seen.note, seen.can_retry, seen.final_expired) == (words, False, True)
    money = _money(world, draft)
    _tap(world, draft)
    nightly_maintenance((world["tenant"],), now=datetime.now(UTC))
    assert _block(world, draft)["error"] == FINAL_LOST_TEXT and _money(world, draft) == money
    assert _screen(world, draft, monkeypatch).note == words
    from Qualify import tiktok_vm

    wait = tiktok_vm.final_wait_vm(
        tiktok_vm.REASON_DRAFT_PENDING,
        seen.state,
        seen.note,
        clip_final=seen.clip_final,
        expired=seen.final_expired,
    )
    assert wait.note == words
    discard_failed_final(
        tenant_id=world["tenant"], draft_id=draft, user_id=world["user"], reason="no"
    )


@pytest.mark.parametrize("old", [False, True])
def test_a_clips_lost_part_says_the_same_after_its_preview_days(
    monkeypatch: pytest.MonkeyPatch, old: bool
) -> None:
    from qualify_api.creative.draft_mode import FINAL_LOST, FINAL_LOST_TEXT, lost_part_text

    world = _failed_clip(monkeypatch)
    content, tenant, clip = world["content"], world["tenant"], world["clip"]
    created = _OLD_STAMP if old else datetime.now(UTC).timestamp()
    world["repo"].set_video_draft(
        tenant_id=tenant,
        asset_id=world["scene_asset"],
        changes={"error": FINAL_LOST_TEXT, FINAL_LOST: True, "created_at": created},
    )
    view = content.clip_final_view(tenant_id=tenant, clip_id=clip)
    assert (view.state, view.can_retry) == ("expired", False)
    assert view.owner_text == lost_part_text(given_back=True)
