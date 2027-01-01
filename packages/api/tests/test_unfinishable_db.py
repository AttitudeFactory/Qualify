"""m-25434896 (PR 2) against Postgres: a Clip with AI parts, or a video by parts, that can no
longer be completed is closed by the worker and gives back the seconds of ALL of it, once;
one that still can, or whose parts are all made, is left alone. No vendor is called."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Barrier
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from qualify_creative.queue_errors import UNCERTAIN_VIDEO_TEXT
from qualify_shared.db.session import tenant_session, tenant_unit_of_work
from sqlalchemy import text

from qualify_api.creative import (
    composition,
    final_recovery,
    final_review,
    part_final,
    unfinishable,
)
from qualify_api.creative.creations import VIDEO_INCOMPLETE, PostgresCreationsLedger
from qualify_api.creative.draft_mode import (
    DRAFT_EXPIRED_TEXT,
    FINAL_EXPIRED_TEXT,
    FINAL_LOST,
    FINAL_LOST_TEXT,
    closed_video_text,
)
from qualify_api.creative.failed_final_discard import (
    discard_failed_final,
)
from qualify_api.creative.final_video import FinalVideoReader
from qualify_api.creative.parts import PartChanges
from qualify_api.creative.pipeline import PipelineStore
from qualify_api.creative.worker.__main__ import _night_preparation
from qualify_api.creative.worker.pipeline import PipelineExecutor, TaskNotFound

from . import test_creative_part_final_db as byparts
from .test_cancel_keeps_version_db import _rows
from .test_charge_again_db import (
    _assets,
    _final_fails,
    _job,
    _mixed_clip,
    _row,
    _set_job,
    _spend,
)
from .test_clip_ai_parts import (
    assemble_at_the_sources_size,
    assembly_files,
    no_normalize_jobs,
)
from .test_creative_part_final_db import world as parts_world

pytestmark = pytest.mark.db

__all__ = [  # fixtures used by name
    "assemble_at_the_sources_size",
    "assembly_files",
    "no_normalize_jobs",
    "parts_world",
]

#: what a part's final block reads once it can never be made, and the words' cause
_DEAD: dict[str, tuple[dict[str, Any], str]] = {
    "lost": ({"status": "failed", "error": FINAL_LOST_TEXT, FINAL_LOST: True}, "lost"),
    "expired": ({"status": "failed", "error": FINAL_EXPIRED_TEXT}, "expired"),
    "cancelled": ({"status": "failed", "failure_reason": "cancelled"}, "cancelled"),
    "uncertain": ({"status": "failed", "failure_reason": UNCERTAIN_VIDEO_TEXT}, "stopped"),
    "blocked": ({"status": "failed", "error": "no salió"}, "stopped"),
}


def _set_block(service: Any, tenant: UUID, draft: UUID, changes: dict[str, Any]) -> None:
    (asset,) = _assets(tenant, draft)
    service.repository.set_video_draft(tenant_id=tenant, asset_id=asset, changes=changes)


def _job_is(tenant: UUID, draft: UUID, status: str, error: str | None = None) -> None:
    with tenant_session(tenant) as session:
        session.execute(
            text(
                "UPDATE creative_jobs SET status = :s, last_error = :e, vendor_task_id = NULL "
                "WHERE kind = 'final' AND draft_id = :d"
            ),
            {"d": draft, "s": status, "e": error},
        )


def _jobs_done(tenant: UUID, parent: UUID) -> None:
    """The parts whose final is kept: their jobs end, as the real worker leaves them."""
    with tenant_session(tenant) as session:
        session.execute(
            text(
                "UPDATE creative_jobs SET status = 'succeeded' WHERE kind = 'final' "
                "AND status = 'queued' AND draft_id IN "
                "(SELECT id FROM content_drafts WHERE parent_draft_id = :p)"
            ),
            {"p": parent},
        )


def _dies(service: Any, tenant: UUID, draft: UUID, how: str) -> str:
    """The part's final can never be made, as `how`; the cause its words use."""
    changes, cause = _DEAD[how]
    _job_is(tenant, draft, "failed", "rejected")
    _set_block(service, tenant, draft, changes)
    return cause


def _settle(service: Any, tenant: UUID, parent: UUID) -> int:
    return unfinishable.settle_unfinishable(tenant, parent, service=service)


def _ledger(tenant: UUID, drafts: Any) -> list[Any]:
    return [
        tuple(row)
        for draft in drafts
        for row in _rows(
            tenant,
            "SELECT draft_id, revision, videos, video_seconds, final_refund_reason, "
            "final_refunded_at, final_refunded_assets FROM creation_charges "
            "WHERE draft_id = :d AND videos > 0 ORDER BY revision",
            d=draft,
        )
    ]


def _approved_parts(world: Any, *, failing: int | None = None) -> int:
    """Approved, every part's final made (but `failing`'s, so the video is not joined); the
    seconds left before approving."""
    _, _, media, tenant, brand, _, _, ids = world
    if failing is not None:
        media.fail.add(ids[failing])
    left = byparts._seconds_left(brand, tenant)
    byparts._approve(world)
    byparts._worker_pass(world[0], tenant)  # the parts' finals, not the join
    return left


# -- a video by parts ---------------------------------------------------------------------------


@pytest.mark.parametrize("how", sorted(_DEAD))
def test_a_video_by_parts_gives_back_all_its_seconds_once_db(parts_world, how: str) -> None:  # noqa: ANN001
    service, _, _, tenant, brand, _, parent, ids = parts_world
    left = _approved_parts(parts_world, failing=1)
    cause = _dies(service, tenant, ids[1], how)
    spend = _spend(tenant)

    assert unfinishable.settle_unfinished((tenant,), lambda: service) == len(ids)
    assert byparts._seconds_left(brand, tenant) == left
    for child in ids:
        assert _row(tenant, child).final_refund_reason == VIDEO_INCOMPLETE
    words = service.closed_final(tenant_id=tenant, draft_id=parent)
    assert words == closed_video_text(cause, seconds=sum(byparts.SECONDS))

    closed = _ledger(tenant, ids)
    assert unfinishable.settle_unfinished((tenant,), lambda: service) == 0
    assert _ledger(tenant, ids) == closed
    assert byparts._seconds_left(brand, tenant) == left
    assert _spend(tenant) == spend


def test_a_part_that_can_still_be_retried_gives_back_only_its_own_db(parts_world) -> None:  # noqa: ANN001
    service, _, media, tenant, brand, _, parent, ids = parts_world
    media.fail.add(ids[1])
    left = _approved_parts(parts_world)
    _final_fails(tenant, ids[1], "vendor_failed")
    before = _ledger(tenant, ids)
    assert _settle(service, tenant, parent) == 0
    assert _ledger(tenant, ids) == before
    assert byparts._seconds_left(brand, tenant) == left - byparts.SECONDS[0] - byparts.SECONDS[2]


def test_a_video_with_every_part_made_is_not_closed_db(parts_world) -> None:  # noqa: ANN001
    service, _, _, tenant, _, _, parent, ids = parts_world
    _approved_parts(parts_world)
    before = _ledger(tenant, ids)
    assert _settle(service, tenant, parent) == 0
    assert unfinishable.settle_unfinished((tenant,), lambda: service) == 0
    assert _ledger(tenant, ids) == before


@pytest.mark.parametrize("ends", ["made", "failed"])
def test_a_part_on_its_way_gives_back_its_own_when_it_ends_db(parts_world, ends: str) -> None:  # noqa: ANN001
    service, _, media, tenant, brand, _, parent, ids = parts_world
    left = byparts._seconds_left(brand, tenant)
    byparts._approve(parts_world)  # the finals wait for tonight
    _dies(service, tenant, ids[0], "lost")
    first, second, third = byparts.SECONDS
    _sent(tenant, ids[1:])

    assert _settle(service, tenant, parent) == 1
    assert byparts._seconds_left(brand, tenant) == left - second - third
    assert service.closed_final(tenant_id=tenant, draft_id=parent) == closed_video_text(
        "lost", seconds=first, pending=second + third
    )

    if ends == "failed":
        media.fail.update(ids[1:])
    byparts._worker_pass(service, tenant)
    _ended(tenant, ids[1:])
    assert unfinishable.settle_unfinished((tenant,), lambda: service) == 2
    assert byparts._seconds_left(brand, tenant) == left
    assert service.closed_final(tenant_id=tenant, draft_id=parent) == closed_video_text(
        "lost", seconds=sum(byparts.SECONDS)
    )


def _sent(tenant: UUID, drafts: list[UUID]) -> None:
    """Their finals were already asked of the vendor: a close leaves them to end."""
    for draft in drafts:
        _set_job(tenant, draft, "submitted", f"cgt-sent-{draft}")


def _ended(tenant: UUID, drafts: list[UUID]) -> None:
    """Out of the vendor's pool."""
    with tenant_session(tenant) as session:
        session.execute(
            text(
                "UPDATE creative_jobs SET status = 'succeeded' "
                "WHERE kind = 'final' AND draft_id = ANY(:d)"
            ),
            {"d": drafts},
        )


def test_an_expired_preview_is_settled_without_a_tap_db(parts_world) -> None:  # noqa: ANN001
    service, _, _, tenant, brand, _, parent, ids = parts_world
    left = byparts._seconds_left(brand, tenant)
    byparts._approve(parts_world)
    _job_is(tenant, ids[0], "failed", "rejected")
    _set_block(service, tenant, ids[0], {"status": "rendering", "rendering_at": 1.0})
    byparts._age(tenant, [ids[0]])
    _sent(tenant, ids[1:])

    assert _settle(service, tenant, parent) == 1  # the other two are still on their way
    (block, *_) = byparts._part_blocks(tenant, ids)
    assert (block["status"], block["error"]) == ("failed", DRAFT_EXPIRED_TEXT)
    assert byparts._seconds_left(brand, tenant) == left - sum(byparts.SECONDS[1:])
    _ended(tenant, ids[1:])


def test_a_lost_raw_file_closes_the_video_db(
    parts_world,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _, _, tenant, brand, _, parent, ids = parts_world

    def gone(*_args: Any) -> None:
        raise part_final.PartsGone("part 2: its raw final is gone")

    monkeypatch.setattr(part_final, "_fetch_raw", gone)
    monkeypatch.setattr(part_final, "RAW_GONE_AFTER_S", 0.0)
    left = _approved_parts(parts_world)
    for _ in range(2):  # the join, then asked again: one answer is not proof
        byparts._worker_pass(service, tenant)
    assert byparts._join_row(tenant, parent).params["draft"]["join_parts_gone"] is True
    jobs = byparts._final_jobs(tenant, ids)

    assert unfinishable.settle_unfinished((tenant,), lambda: service) == len(ids)
    assert byparts._seconds_left(brand, tenant) == left
    assert service.closed_final(tenant_id=tenant, draft_id=parent) == closed_video_text(
        "lost", seconds=sum(byparts.SECONDS)
    )
    service.retry_final(tenant_id=tenant, draft_id=parent)  # a tap from an older screen
    assert byparts._join_row(tenant, parent).params["draft"]["status"] == "failed"
    assert byparts._final_jobs(tenant, ids) == jobs


def test_a_second_loss_after_approving_again_gives_back_again_db(parts_world) -> None:  # noqa: ANN001
    service, _, _, tenant, brand, _, parent, ids = parts_world
    left = byparts._seconds_left(brand, tenant)
    byparts._fail_for_changed_parts(parts_world)
    _dies(service, tenant, ids[1], "lost")
    assert _settle(service, tenant, parent) == len(ids)
    assert byparts._seconds_left(brand, tenant) == left
    _set_block(service, tenant, ids[1], {"status": "part_final", FINAL_LOST: None})
    service.retry_final(tenant_id=tenant, draft_id=parent)  # back to review
    byparts._finals_and_join(parts_world)
    byparts._approve(parts_world)
    assert byparts._seconds_left(brand, tenant) == left - sum(byparts.SECONDS)
    _dies(service, tenant, ids[1], "lost")
    assert _settle(service, tenant, parent) == len(ids)
    assert byparts._seconds_left(brand, tenant) == left


def test_back_at_review_a_part_to_be_charged_again_is_not_said_free_db(
    parts_world,  # noqa: ANN001
) -> None:
    service, _, _, tenant, _, _, parent, ids = parts_world
    byparts._fail_for_changed_parts(parts_world)
    service.retry_final(tenant_id=tenant, draft_id=parent)  # back to review, all paid
    reader = FinalVideoReader(service)
    assert service.parts_owed_again(tenant_id=tenant, parent_id=parent) == frozenset()
    assert reader.read(tenant_id=tenant, parent_id=parent).approved_parts == (1, 2, 3)

    byparts._finals_and_join(parts_world)
    byparts._approve(parts_world)
    _dies(service, tenant, ids[1], "lost")
    assert _settle(service, tenant, parent) == len(ids)
    _set_block(service, tenant, ids[1], {"status": "part_final", FINAL_LOST: None})
    service.retry_final(tenant_id=tenant, draft_id=parent)
    byparts._finals_and_join(parts_world)
    assert service.parts_owed_again(tenant_id=tenant, parent_id=parent) == frozenset(ids)
    assert reader.read(tenant_id=tenant, parent_id=parent).approved_parts == ()


def test_two_passes_at_once_give_back_once_db(parts_world) -> None:  # noqa: ANN001
    service, _, _, tenant, brand, _, parent, ids = parts_world
    left = _approved_parts(parts_world, failing=1)
    _dies(service, tenant, ids[1], "lost")
    with ThreadPoolExecutor(max_workers=2) as pool:
        done = list(pool.map(lambda _: _settle(service, tenant, parent), range(2)))
    assert sum(done) == len(ids)
    assert byparts._seconds_left(brand, tenant) == left


_HELD = {
    # who writes it: a retry or an approval (the video), another version (a part), a final
    # arriving (its video), a claim (its job), a refund (its charge)
    "video": "SELECT 1 FROM content_drafts WHERE id = :parent FOR UPDATE",
    "part": "SELECT 1 FROM content_drafts WHERE id = :part FOR UPDATE",
    "final": "SELECT 1 FROM image_assets WHERE draft_id = :part FOR UPDATE",
    "job": "SELECT 1 FROM creative_jobs WHERE draft_id = :part AND kind = 'final' FOR UPDATE",
    "charge": "SELECT 1 FROM creation_charges WHERE draft_id = :part FOR UPDATE",
}


@pytest.mark.parametrize("held", sorted(_HELD))
def test_a_busy_video_is_skipped_and_closed_by_the_next_pass_db(parts_world, held: str) -> None:  # noqa: ANN001
    service, _, _, tenant, brand, _, parent, ids = parts_world
    left = _approved_parts(parts_world, failing=1)
    _dies(service, tenant, ids[1], "lost")
    before = _ledger(tenant, ids)
    with tenant_unit_of_work(tenant) as session:
        session.execute(text(_HELD[held]), {"parent": parent, "part": ids[2]})
        with ThreadPoolExecutor(max_workers=1) as pool:
            assert pool.submit(_settle, service, tenant, parent).result(timeout=20) == 0
    assert _ledger(tenant, ids) == before
    assert _settle(service, tenant, parent) == len(ids)
    assert byparts._seconds_left(brand, tenant) == left


def _at_once(*calls: Any) -> list[Any]:
    """Each call on its own thread, started together; what it returned or raised."""
    gate = Barrier(len(calls))

    def run(call: Any) -> Any:
        gate.wait(timeout=20)
        try:
            return call()
        except Exception as exc:  # noqa: BLE001 — the test reads it
            return exc

    with ThreadPoolExecutor(max_workers=len(calls)) as pool:
        return [f.result(timeout=60) for f in [pool.submit(run, call) for call in calls]]


def _all_closed_once(tenant: UUID, ids: Any) -> None:
    for _, _, videos, _, reason, _, assets in _ledger(tenant, ids):
        assert reason == VIDEO_INCOMPLETE
        assert len(assets) == videos


def test_a_pass_and_a_retry_at_once_order_it_again_and_give_nothing_back_db(
    parts_world,  # noqa: ANN001
) -> None:
    service, _, media, tenant, brand, _, parent, ids = parts_world
    media.fail.add(ids[1])
    byparts._approve(parts_world)
    byparts._finals_and_join(parts_world)
    media.fail.clear()
    with tenant_session(tenant) as session:  # the executor's side: that job failed
        session.execute(
            text(
                "UPDATE creative_jobs SET status='failed', finished_at=now(), "
                "vendor_task_id='task-failed', last_error='failed' "
                "WHERE kind='final' AND draft_id=:d"
            ),
            {"d": ids[1]},
        )
    charged = byparts._seconds_left(brand, tenant)
    closed, tap = _at_once(
        lambda: _settle(service, tenant, parent),
        lambda: service.retry_final(tenant_id=tenant, draft_id=parent),
    )
    assert closed == 0 and not isinstance(tap, Exception), tap
    orders = _rows(
        tenant, "SELECT status FROM creative_jobs WHERE kind='final' AND draft_id=:d", d=ids[1]
    )
    assert "queued" in [status for (status,) in orders]  # the retry did order it
    assert _settle(service, tenant, parent) == 0
    # ordering it again gave its seconds back to nobody and charged nothing more
    assert byparts._seconds_left(brand, tenant) <= charged


def test_a_pass_and_a_discard_at_once_give_back_once_db(
    parts_world,  # noqa: ANN001
) -> None:
    service, _, _, tenant, brand, user, parent, ids = parts_world
    before = byparts._seconds_left(brand, tenant)
    _approved_parts(parts_world, failing=1)
    _dies(service, tenant, ids[1], "lost")
    _jobs_done(tenant, parent)
    closed, discarded = _at_once(
        lambda: _settle(service, tenant, parent),
        lambda: discard_failed_final(
            tenant_id=tenant, draft_id=parent, user_id=user, reason="no salió"
        ),
    )
    assert isinstance(closed, int), closed
    assert isinstance(discarded, tuple), discarded
    assert closed + _settle(service, tenant, parent) in (0, len(ids))
    _all_closed_once(tenant, ids)
    assert byparts._seconds_left(brand, tenant) == before


def test_a_pass_and_another_version_at_once_give_back_at_most_once_db(
    parts_world,  # noqa: ANN001
) -> None:
    service, parts, _, tenant, brand, user, parent, ids = parts_world
    before = byparts._seconds_left(brand, tenant)
    _approved_parts(parts_world, failing=1)
    _dies(service, tenant, ids[1], "lost")
    closed, again = _at_once(
        lambda: _settle(service, tenant, parent),
        lambda: parts.regenerate_part(
            tenant_id=tenant,
            parent_id=parent,
            part_index=3,
            changes=PartChanges(description="Manos que sirven papas fritas."),
            user_id=user,
        ),
    )
    assert isinstance(closed, int), closed
    assert not isinstance(again, Exception), again
    assert _settle(service, tenant, parent) == 0  # back at review, or closed already
    if closed:
        _all_closed_once(tenant, ids)
        assert byparts._seconds_left(brand, tenant) == before
    else:
        assert byparts._seconds_left(brand, tenant) < before


def test_a_pass_and_an_approval_at_once_keep_the_new_charge_db(
    parts_world,  # noqa: ANN001
) -> None:
    service, _, _, tenant, brand, _, parent, ids = parts_world
    left = byparts._seconds_left(brand, tenant)
    byparts._fail_for_changed_parts(parts_world)
    _dies(service, tenant, ids[1], "lost")
    assert _settle(service, tenant, parent) == len(ids)
    _set_block(service, tenant, ids[1], {"status": "part_final", FINAL_LOST: None})
    service.retry_final(tenant_id=tenant, draft_id=parent)  # back to review
    byparts._finals_and_join(parts_world)
    closed, approved = _at_once(
        lambda: _settle(service, tenant, parent), lambda: byparts._approve(parts_world)
    )
    assert closed == 0 and not isinstance(approved, Exception), approved
    assert _settle(service, tenant, parent) == 0
    assert byparts._seconds_left(brand, tenant) == left - sum(byparts.SECONDS)


def test_a_pass_and_a_final_arriving_at_once_give_back_all_of_it_db(
    parts_world,  # noqa: ANN001
) -> None:
    service, _, _, tenant, brand, _, parent, ids = parts_world
    left = byparts._seconds_left(brand, tenant)
    byparts._approve(parts_world)
    _job_is(tenant, ids[0], "succeeded")
    first = f"t/{tenant}/generated/{ids[0]}/f.mp4"
    _set_block(service, tenant, ids[0], {"status": "part_final", "part_final_key": first})
    _dies(service, tenant, ids[1], "lost")
    _job_is(tenant, ids[2], "succeeded")
    key = f"t/{tenant}/generated/{ids[2]}/f.mp4"
    closed, arrived = _at_once(
        lambda: _settle(service, tenant, parent),
        lambda: _set_block(
            service, tenant, ids[2], {"status": "part_final", "part_final_key": key}
        ),
    )
    assert isinstance(closed, int) and arrived is None, (closed, arrived)
    unfinishable.settle_unfinished((tenant,), lambda: service)  # the next pass
    _all_closed_once(tenant, ids)
    assert byparts._seconds_left(brand, tenant) == left


def test_a_failure_half_way_writes_nothing_db(
    parts_world,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _, _, tenant, brand, _, parent, ids = parts_world
    _approved_parts(parts_world, failing=1)
    _dies(service, tenant, ids[1], "lost")
    before, left = _ledger(tenant, ids), byparts._seconds_left(brand, tenant)
    real = PostgresCreationsLedger.refund_final
    calls: list[int] = []

    def second_fails(self: PostgresCreationsLedger, **kwargs: Any) -> bool:
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("the database is gone")
        return real(self, **kwargs)

    monkeypatch.setattr(PostgresCreationsLedger, "refund_final", second_fails)
    with pytest.raises(RuntimeError):
        _settle(service, tenant, parent)
    assert _ledger(tenant, ids) == before
    assert byparts._seconds_left(brand, tenant) == left


def test_another_business_closes_nothing_db(parts_world) -> None:  # noqa: ANN001
    service, _, _, tenant, _, _, parent, ids = parts_world
    _approved_parts(parts_world, failing=1)
    _dies(service, tenant, ids[1], "lost")
    before = _ledger(tenant, ids)
    from .test_creation_charges_db import TENANT_A

    assert _settle(service, TENANT_A, parent) == 0
    assert _ledger(tenant, ids) == before


def test_the_workers_night_pass_closes_it_db(
    parts_world,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _, _, tenant, brand, _, _, ids = parts_world
    left = _approved_parts(parts_world, failing=1)
    _dies(service, tenant, ids[1], "lost")
    monkeypatch.setattr(final_review, "nightly_maintenance", lambda _t: None)
    monkeypatch.setattr(composition, "production_content_service", lambda: service)
    _night_preparation(lambda: None, (tenant,))()
    assert byparts._seconds_left(brand, tenant) == left


@pytest.mark.parametrize("how", ["retryable", "in_flight", "scheduled", "finish_failed"])
def test_a_clip_that_can_still_be_completed_is_not_closed_db(
    monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    world, clip, children = _approved_mixed(monkeypatch)
    tenant, content = world["tenant"], world["content"]
    part = children[1]
    if how == "in_flight":
        _set_job(tenant, part, "claimed", None)
        _set_block(content, tenant, part, {"status": "rendering"})
    elif how == "scheduled":  # the night's final, not sent yet
        with tenant_session(tenant) as session:
            session.execute(
                text(
                    "UPDATE creative_jobs SET status='queued', lane='nightly' "
                    "WHERE kind='final' AND draft_id=:d"
                ),
                {"d": part},
            )
        _set_block(content, tenant, part, {"status": "final_scheduled"})
    else:
        _final_fails(tenant, part, "finish_failed" if how == "finish_failed" else "vendor_failed")
        _set_block(content, tenant, part, {"status": "failed", "error": "no salió"})
    used, before = _used(world), _ledger(tenant, children)
    assert _settle(content, tenant, clip) == 0
    assert (_used(world), _ledger(tenant, children)) == (used, before)
    if how in ("in_flight", "scheduled"):  # end it: it counts against the vendor's pool
        _job_is(tenant, part, "failed", "failed")


def test_the_workers_finish_does_not_close_a_final_waiting_again_db(
    parts_world,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`finish` read the video as failed; an approval made it wait before the close."""
    service, _, _, tenant, brand, _, _, ids = parts_world
    byparts._approve(parts_world)
    job = _set_job(tenant, ids[0], "claimed", None)
    with tenant_session(tenant) as session:
        token = session.execute(
            text("SELECT claim_token FROM creative_jobs WHERE id = :j"), {"j": job.id}
        ).scalar()
    (asset,) = _assets(tenant, ids[0])
    step = {
        "result": None,
        "error": None,
        "phase": f"final:{asset}",
        "step": 0,
        "request": {},
        "brand_id": brand,
    }
    executor = PipelineExecutor(SimpleNamespace(), PipelineStore(), None, "seedance")
    monkeypatch.setattr(executor, "_step", lambda _job: step)
    monkeypatch.setattr(
        executor,
        "_recovery",
        lambda *_a: final_recovery.Recovery(since=datetime.now(UTC), settled=True),
    )
    monkeypatch.setattr(executor, "_lost_usage", lambda *_a: ())
    claimed = SimpleNamespace(
        job_id=job.id,
        tenant_id=tenant,
        draft_id=ids[0],
        kind="final",
        claim_token=token,
        submitted_at=datetime.now(UTC),
    )
    before = _ledger(tenant, ids)
    with pytest.raises(TaskNotFound):
        executor.finish(claimed, "cgt-1", "succeeded")
    assert _ledger(tenant, ids) == before
    assert _job(tenant, ids[0]).status == "claimed"
    _job_is(tenant, ids[0], "failed", "failed")  # end it: it counts against the vendor's pool


def test_a_final_waiting_again_is_not_closed_by_the_try_that_read_it_failed_db(
    parts_world,  # noqa: ANN001
) -> None:
    """The job's `finish` read `failed`; an approval made the video wait for it again."""
    _, _, _, tenant, brand, _, _, ids = parts_world
    byparts._approve(parts_world)
    job = _set_job(tenant, ids[0], "claimed", None)
    (asset,) = _assets(tenant, ids[0])
    with tenant_session(tenant) as session:
        token = session.execute(
            text("SELECT claim_token FROM creative_jobs WHERE id = :j"), {"j": job.id}
        ).scalar()
    before, spend = _ledger(tenant, ids), _spend(tenant)
    closed = final_recovery.close_lost_final(
        tenant_id=tenant,
        draft_id=ids[0],
        job_id=job.id,
        claim_token=token,
        asset_id=asset,
        brand_id=brand,
        usage=(),
        only_if_failed=True,
    )
    assert closed is False
    assert (_ledger(tenant, ids), _spend(tenant)) == (before, spend)
    assert _job(tenant, ids[0]).status == "claimed"
    _job_is(tenant, ids[0], "failed", "failed")  # end it: it counts against the vendor's pool


# -- a Clip with AI parts, a scene and an avatar -------------------------------------------------


def _approved_mixed(monkeypatch: pytest.MonkeyPatch) -> tuple[dict[str, Any], UUID, Any]:
    """The mixed Clip approved, every child's final made."""
    world, clip, variant, children = _mixed_clip(monkeypatch)
    tenant, content = world["tenant"], world["content"]
    content.approve(tenant_id=tenant, draft_id=clip, variant_id=variant, user_id=world["user"])
    for child in children[:3]:  # both parts and the scene; the avatar has no 1080p
        _job_is(tenant, child, "succeeded")
        made = (
            {"status": "final_ready", "final_object_key": f"t/{tenant}/generated/{child}/f.mp4"}
            if child == children[2]
            else {"status": "part_final", "part_final_key": f"t/{tenant}/generated/{child}/f.mp4"}
        )
        _set_block(content, tenant, child, made)
    return world, clip, children


def _used(world: dict[str, Any]) -> int:
    ledger = world["content"].creations
    return ledger.balance(tenant_id=world["tenant"], brand_id=world["brand"]).videos_used


def _words(world: dict[str, Any], clip: UUID) -> str:
    return world["content"].clip_final_view(tenant_id=world["tenant"], clip_id=clip).owner_text


@pytest.mark.parametrize("how", sorted(_DEAD))
def test_a_clip_gives_back_its_parts_scene_and_avatar_once_db(
    monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    world, clip, children = _approved_mixed(monkeypatch)
    tenant, content = world["tenant"], world["content"]
    total = _used(world)
    cause = _dies(content, tenant, children[0], how)
    spend = _spend(tenant)

    assert unfinishable.settle_unfinished((tenant,), lambda: content) == len(children)
    assert _used(world) == 0
    assert _words(world, clip) == closed_video_text(cause, seconds=total)
    closed = _ledger(tenant, children)
    assert unfinishable.settle_unfinished((tenant,), lambda: content) == 0
    assert _ledger(tenant, children) == closed and _spend(tenant) == spend


def test_a_clip_with_every_part_made_is_not_closed_db(monkeypatch: pytest.MonkeyPatch) -> None:
    world, clip, children = _approved_mixed(monkeypatch)
    total = _used(world)
    assert _settle(world["content"], world["tenant"], clip) == 0
    assert _used(world) == total


def _take_out(tenant: UUID, clip: UUID, child: UUID, children: Any) -> None:
    """The recipe no longer plays `child`'s file. A «parte con IA» is out once the video
    the Clip shows does not play it either (`unplayed_parts_sql`); an avatar, when that
    video did (`_taken_out`)."""
    keys = {
        one: _rows(
            tenant,
            "SELECT object_key FROM image_assets WHERE draft_id = :d AND media_type = 'video'",
            d=one,
        )[0][0]
        for one in children
    }
    laid = [{"key": key} for one, key in keys.items() if one != child or child == children[3]]
    recipe = [{"kind": "video", "key": key} for one, key in keys.items() if one != child]
    with tenant_session(tenant) as session:
        session.execute(
            text("""
            UPDATE image_assets SET params = jsonb_set(params, '{local,segments}',
                CAST(:laid AS jsonb))
            WHERE draft_id = :c AND media_type = 'video'
        """),
            {"c": clip, "laid": json.dumps(laid)},
        )
        session.execute(
            text("""
            UPDATE content_briefs b SET media = jsonb_set(b.media, '{segments}',
                CAST(:recipe AS jsonb))
            FROM content_drafts d WHERE d.id = :c AND b.id = d.brief_id
        """),
            {"c": clip, "recipe": json.dumps(recipe)},
        )


@pytest.mark.parametrize("which", ["part", "avatar"])
def test_what_the_owner_took_out_neither_ends_the_video_nor_is_given_back_db(
    monkeypatch: pytest.MonkeyPatch, which: str
) -> None:
    world, clip, children = _approved_mixed(monkeypatch)
    tenant, content = world["tenant"], world["content"]
    out = children[0] if which == "part" else children[3]
    _take_out(tenant, clip, out, children)
    if which == "part":
        _dies(content, tenant, out, "lost")
    else:
        with tenant_session(tenant) as session:
            session.execute(
                text("UPDATE content_drafts SET status = 'failed' WHERE id = :d"), {"d": out}
            )
    theirs = _ledger(tenant, [out])
    assert _settle(content, tenant, clip) == 0
    _dies(content, tenant, children[1], "lost")
    assert _settle(content, tenant, clip) == len(children) - 1
    assert _ledger(tenant, [out]) == theirs


def test_a_closed_video_with_nothing_pending_is_not_looked_at_again_db(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The row of a part the owner took out stays paid: it must not keep the video a
    candidate for ever."""
    world, clip, children = _approved_mixed(monkeypatch)
    tenant, content = world["tenant"], world["content"]
    _take_out(tenant, clip, children[0], children)
    _dies(content, tenant, children[1], "lost")
    assert unfinishable._candidates(tenant, None, 5) == [clip]  # noqa: SLF001
    assert _settle(content, tenant, clip) == len(children) - 1
    assert unfinishable._candidates(tenant, None, 5) == []  # noqa: SLF001
    _set_block(content, tenant, children[0], {"status": "failed", "error": "no salió"})
    assert unfinishable._candidates(tenant, None, 5) == [clip]  # noqa: SLF001


def test_a_part_that_failed_without_a_video_still_counts_db(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """In doubt the part counts: with no file it is not one the owner took out."""
    world, clip, children = _approved_mixed(monkeypatch)
    tenant, content = world["tenant"], world["content"]
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE image_assets SET object_key = NULL WHERE draft_id = :d"),
            {"d": children[0]},
        )
    _dies(content, tenant, children[0], "lost")
    assert _settle(content, tenant, clip) == len(children)
    assert _used(world) == 0
