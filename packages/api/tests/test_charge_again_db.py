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
from qualify_creative.creations import load_weights
from qualify_creative.queue_errors import UNCERTAIN_VIDEO_TEXT
from qualify_creative.schemas import CopyPayload
from qualify_shared.db.admin import admin_session
from qualify_shared.db.creative_worker import creative_worker_session
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api.connections.models import PlatformApp, SocialConnection
from qualify_api.creative import character_scene as cs
from qualify_api.creative import clip_avatar as ca
from qualify_api.creative import creations, final_retries
from qualify_api.creative import job_queue as q
from qualify_api.creative.creations import (
    VIDEO_INCOMPLETE,
    InMemoryCreationsLedger,
    NotEnoughCreations,
    PostgresCreationsLedger,
    VideoCharge,
)
from qualify_api.creative.final_recovery import RECOVERY
from qualify_api.creative.final_video import FinalVideoReader
from qualify_api.creative.fsm import InvalidTransition
from qualify_api.creative.part_final import PartCannotBeAsked
from qualify_api.creative.parts import PartChanges, PartVideoScheduled
from qualify_api.creative.pipeline import PipelineStore
from qualify_api.creative.service import PostgresContentRepository
from qualify_api.creative.worker.downloads import DownloadGate
from qualify_api.creative.worker.executor import JobContext, TaskPoll
from qualify_api.creative.worker.pipeline import PipelinePreparation
from qualify_api.creative.worker.runner import MAX_FINISH_ATTEMPTS, CreativeWorker, WorkerConfig
from qualify_api.creative.worker.store import PostgresQueueStore
from qualify_api.planner.models import CalendarEvent
from qualify_api.plans.catalog import load_plans

from . import test_approve_after_kept_version_db as own
from . import test_clip_mixed_db as mixed
from . import test_creative_part_final_db as byparts
from . import test_final_recovery_db as harness
from .test_cancel_keeps_version_db import _rows
from .test_character_scene_db import _item as _scene_item
from .test_clip_ai_parts import (
    assemble_at_the_sources_size,
    assembly_files,
    no_normalize_jobs,
)
from .test_clip_final_db import Dispatcher
from .test_creation_charges_db import TENANT_A, _brand
from .test_creation_packs_db import RecordingTeamNotifier
from .test_creative_part_final_db import world as parts_world
from .test_final_recovery_db import slots  # noqa: F401 — the harness's own vendor places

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


@pytest.mark.parametrize("plan", ["videos_v2", "ilimitado"])
def test_a_plan_in_videos_and_an_unlimited_one_are_charged_again(
    monkeypatch: pytest.MonkeyPatch, plan: str
) -> None:
    weights = load_weights()
    if plan == "videos_v2":
        weights = load_weights("pesos-creaciones-v2")
    else:
        monkeypatch.setattr(
            creations, "plan_in_session", lambda *_a, **_kw: load_plans().get("ilimitado")
        )
    ledger = PostgresCreationsLedger(weights=weights)
    brand, draft, asset = _brand(TENANT_A), uuid4(), uuid4()
    used = lambda: ledger.balance(tenant_id=TENANT_A, brand_id=brand).videos_used  # noqa: E731
    unit = 1 if plan == "videos_v2" else 10
    _charge_video(ledger, brand, draft)
    assert used() == unit
    ledger.refund_final(
        tenant_id=TENANT_A,
        draft_id=draft,
        revision=1,
        reason=VIDEO_INCOMPLETE,
        asset_ids=(asset,),
    )
    assert used() == 0
    (again,) = _charge_video(ledger, brand, draft)
    assert again.recharges == (asset,) and used() == unit
    assert _charge_video(ledger, brand, draft) == []
    held = _rows(
        TENANT_A,
        "SELECT a.dimension, a.plan_code, sum(a.units - a.reversed_units) "
        "FROM creation_allocations a JOIN creation_charges c ON c.id = a.charge_id "
        "WHERE c.draft_id = :d GROUP BY 1, 2",
        d=draft,
    )
    dimension = "videos" if plan == "videos_v2" else "video_seconds"
    assert [(row[0], row[2]) for row in held] == [(dimension, unit)]
    if plan == "ilimitado":
        assert held[0][1] == "ilimitado"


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


# -- a final paid and not finished -------------------------------------------------------------


def _job(tenant: UUID, draft: UUID) -> Any:
    with tenant_session(tenant) as session:
        return session.execute(
            text(
                "SELECT id, status, vendor_task_id, final_attempt, charge_id "
                "FROM creative_jobs WHERE draft_id = :d AND kind = 'final'"
            ),
            {"d": draft},
        ).one()


def _final_fails(tenant: UUID, draft: UUID, how: str) -> None:
    """The draft's final job ends failed: the vendor failed it (`vendor_failed`), or the
    vendor made it and finishing it here failed (`finish_failed`), with its result saved
    (`saved_result`)."""
    error = "finish_failed" if how == "finish_failed" else "failed"
    with tenant_session(tenant) as session:
        session.execute(
            text(
                "UPDATE creative_jobs SET status='failed', finished_at=now(), "
                "vendor_task_id='task-paid', last_error=:e WHERE kind='final' AND draft_id=:d"
            ),
            {"d": draft, "e": error},
        )
        if how == "saved_result":
            saved = session.execute(
                text(
                    "UPDATE creative_pipeline_steps SET result='{}', error=NULL WHERE job_id IN "
                    "(SELECT id FROM creative_jobs WHERE kind='final' AND draft_id=:d)"
                ),
                {"d": draft},
            )
            if not saved.rowcount:
                session.execute(
                    text("""
                    INSERT INTO creative_pipeline_steps
                        (tenant_id, draft_id, revision, phase, step, job_id, request, result)
                    SELECT j.tenant_id, j.draft_id, j.revision, r.phase, 0, j.id, '{}', '{}'
                    FROM creative_jobs j JOIN creative_pipeline_runs r
                      ON r.draft_id = j.draft_id AND r.revision = j.revision
                     AND r.phase LIKE 'final:%'
                    WHERE j.kind = 'final' AND j.draft_id = :d
                """),
                    {"d": draft},
                )


def _assert_resumed(tenant: UUID, draft: UUID, before: Any) -> None:
    """The same job goes on, with its paid task: nothing new is asked of the vendor."""
    job = _job(tenant, draft)  # `one()`: no second job
    assert (job.id, job.status, job.vendor_task_id, job.final_attempt) == (
        before.id,
        "queued",
        "task-paid",
        0,
    )
    assert job.charge_id == _row(tenant, draft).id
    (asset,) = _assets(tenant, draft)
    block = _rows(tenant, "SELECT params->'draft' FROM image_assets WHERE id = :a", a=asset)[0][0]
    assert (block["status"], block["error"]) == ("rendering", None)


class _Vendor:
    """The queue's executor with no vendor behind it: counts sends; `broken` fails to
    finish."""

    def __init__(self) -> None:
        self.sent: list[UUID] = []
        self.finished: list[UUID] = []
        self.broken = False

    def submit(self, job: JobContext) -> str:
        self.sent.append(job.draft_id)
        return "task-paid"

    def poll(self, job: JobContext, vendor_task_id: str) -> TaskPoll:
        return TaskPoll("succeeded")

    def finish(self, job: JobContext, vendor_task_id: str | None, status: str) -> None:
        if self.broken:
            raise RuntimeError("the file could not be kept")
        self.finished.append(job.draft_id)


def _set_job(tenant: UUID, draft: UUID, status: str, task: str | None) -> Any:
    """The draft's final job as `status` (with the vendor's `task`), its video still waiting."""
    if status == "claimed":  # the worker's own columns, with the lease a claim has
        with creative_worker_session() as session:
            session.execute(
                text(
                    "UPDATE creative_jobs SET status='claimed', claimed_by='test', "
                    "claim_token=claim_token+1, lease_until=now() + interval '5 minutes' "
                    "WHERE id=:j"
                ),
                {"j": _job(tenant, draft).id},
            )
    else:
        with tenant_session(tenant) as session:
            session.execute(
                text(
                    "UPDATE creative_jobs SET status=:s, vendor_task_id=:t "
                    "WHERE kind='final' AND draft_id=:d"
                ),
                {"d": draft, "s": status, "t": task},
            )
    return _job(tenant, draft)


def _settle(tenant: UUID, draft: UUID) -> None:
    """A job left «on its way» counts against the vendor's pool for every business: end it."""
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE creative_jobs SET status='failed' WHERE kind='final' AND draft_id=:d"),
            {"d": draft},
        )


def _block(tenant: UUID, draft: UUID) -> dict[str, Any]:
    (asset,) = _assets(tenant, draft)
    return _rows(tenant, "SELECT params->'draft' FROM image_assets WHERE id = :a", a=asset)[0][0]


def _claimable_first_part(
    parts_world,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> dict[str, Any]:
    """An approved video by parts whose part 1 has no final yet and part 3 a new version
    to approve. Part 1's job is set up for the real worker, with only the vendor a double
    (`test_final_recovery_db`)."""
    _, _, media, _, _, _, _, ids = parts_world
    media.fail.add(ids[0])
    byparts._approve(parts_world)
    byparts._finals_and_join(parts_world)
    media.fail.clear()
    _fix(parts_world, 3)
    monkeypatch.setattr(harness, "_approve_parts", lambda _parts: None)  # approved above
    world = harness._ordered("video_part", monkeypatch, request)
    # the frozen inputs the first preparation kept: the harness's producer reads only step 0
    harness._owner(
        "DELETE FROM creative_pipeline_steps WHERE tenant_id=:t AND step<0", t=world["tenant"]
    )
    return world


class _Died(BaseException):
    """The worker process gone: nothing of it catches this."""


def _die(*_args: Any, **_kwargs: Any) -> Any:
    raise _Died


@pytest.mark.parametrize("ends", ["delivered", "died"])
@pytest.mark.parametrize("held", ["claimed", "submitted", "queued", "closing"])
def test_a_final_on_its_way_is_delivered_or_given_back_once(
    parts_world,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    held: str,
    ends: str,
) -> None:
    """`held`: a worker has the job (claimed, or sent and its worker dead), or it is back
    in the queue with its vendor task; `closing`: in the queue, with a recovery that had
    been told only to close it."""
    _, _, _, tenant, _, _, _, ids = parts_world
    world = _claimable_first_part(parts_world, monkeypatch, request)
    vendor, content = world["vendor"], world["content"]
    worker = harness._worker(world)
    (claim,) = worker.claim_round(10)
    if held in ("queued", "closing"):
        vendor.while_sending = worker.stop.set  # it shuts down with the task just made
        worker.process(claim)
        assert (_job(tenant, ids[0]).status, vendor.sent) == ("queued", 1)
    if held == "submitted":
        world["adapter"].poll = _die  # the worker dies while it waits for the vendor
        with pytest.raises(_Died):
            worker.process(claim)
        del world["adapter"].poll
        assert (_job(tenant, ids[0]).status, vendor.sent) == ("submitted", 1)
    changes: dict[str, Any] = {"status": "failed", "error": "no salio"}
    since = datetime.now(UTC).isoformat()
    if held == "closing":
        job = str(world["job"])
        changes[RECOVERY] = {"job": job, "since": since, "tries": 1, "closing": True}
    content.repository.set_video_draft(tenant_id=tenant, asset_id=world["asset"], changes=changes)
    for child in ids:
        _give_back(tenant, child)
    byparts._approve(parts_world)
    assert _job_count(tenant, ids[0]) == 1 and _block(tenant, ids[0])["status"] == "rendering"
    if held == "closing":
        kept = _block(tenant, ids[0])[RECOVERY]
        assert (kept["closing"], kept["since"], kept["tries"]) == (False, since, 1)
    charged = harness._used(world)
    harness._owner(  # only this final is worked: the new part's waits its turn
        "UPDATE creative_jobs SET not_before='9999-01-01Z' WHERE tenant_id=:t AND id<>:j",
        t=tenant,
        j=world["job"],
    )
    vendor.file = True
    vendor.status = "succeeded" if ends == "delivered" else "failed"
    if held in ("claimed", "submitted"):
        worker.process(claim)
        PipelinePreparation(content, PipelineStore(), (tenant,))()
    else:
        harness._work(world)
    harness._work(world)  # again: nothing more
    assert vendor.sent == 1 and _job_count(tenant, ids[0]) == 1
    if ends == "delivered":
        assert _block(tenant, ids[0])["status"] == "part_final"
        assert world["bench"].made == [world["asset"]]
        assert harness._used(world) == charged
    else:
        assert _block(tenant, ids[0])["status"] == "failed"
        assert harness._used(world) == charged - byparts.SECONDS[0]


def test_a_part_that_may_have_been_sent_is_neither_charged_nor_sent_again(
    parts_world,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _, _, _, tenant, brand, _, parent, ids = parts_world
    world = _claimable_first_part(parts_world, monkeypatch, request)
    with tenant_session(tenant) as session:  # asked, and no task to show for it
        session.execute(
            text("UPDATE creative_pipeline_steps SET error='submitting' WHERE job_id=:j"),
            {"j": world["job"]},
        )
    world["content"].repository.set_video_draft(
        tenant_id=tenant, asset_id=world["asset"], changes={"status": "failed"}
    )
    for child in ids:
        _give_back(tenant, child)
    left = byparts._seconds_left(brand, tenant)
    rows = [_row(tenant, child) for child in ids]
    jobs = [_job_count(tenant, child) for child in ids]
    with pytest.raises(InvalidTransition):
        byparts._approve(parts_world)
    assert byparts._seconds_left(brand, tenant) == left
    assert [_row(tenant, child) for child in ids] == rows
    assert [_job_count(tenant, child) for child in ids] == jobs
    assert byparts._status(tenant, parent) == "generated" and world["vendor"].sent == 0


def test_a_clip_with_a_part_that_may_have_been_sent_is_approved_without_charging(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, clip, variant, children = _mixed_clip(monkeypatch)
    tenant, content, user = world["tenant"], world["content"], world["user"]

    def approve() -> None:
        content.approve(tenant_id=tenant, draft_id=clip, variant_id=variant, user_id=user)

    approve()
    part = children[0]
    with tenant_session(tenant) as session:  # asked, and no task to show for it
        session.execute(
            text("""
            INSERT INTO creative_pipeline_steps
                (tenant_id, draft_id, revision, phase, step, job_id, request, error)
            SELECT j.tenant_id, j.draft_id, j.revision, r.phase, 0, j.id, '{}', 'submitting'
            FROM creative_jobs j JOIN creative_pipeline_runs r
              ON r.draft_id = j.draft_id AND r.revision = j.revision AND r.phase LIKE 'final:%'
            WHERE j.kind = 'final' AND j.draft_id = :d
        """),
            {"d": part},
        )
    (asset,) = _assets(tenant, part)
    content.repository.set_video_draft(
        tenant_id=tenant, asset_id=asset, changes={"status": "failed"}
    )
    for child in children:
        _give_back(tenant, child)
    jobs = [_job_count(tenant, child) for child in children]
    copy = CopyPayload(hook="", caption="Pruébala mañana", script="")
    content.edit_variant(tenant_id=tenant, variant_id=variant, copy=copy, user_id=user)
    approve()
    ledger = content.creations
    assert ledger.balance(tenant_id=tenant, brand_id=world["brand"]).videos_used == 0
    assert [_job_count(tenant, child) for child in children] == jobs
    _settle(tenant, part)


def test_a_doubt_found_after_charging_a_video_by_parts_writes_nothing(
    parts_world,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, _, media, tenant, brand, _, parent, ids = parts_world
    media.fail.add(ids[1])
    byparts._approve(parts_world)
    byparts._finals_and_join(parts_world)
    media.fail.clear()
    for child in ids:
        _give_back(tenant, child)
    _fix(parts_world, 1)  # ordered before part 2 is looked at
    monkeypatch.setattr(final_retries, "resume_paid_final", lambda **_: "doubt")
    left = byparts._seconds_left(brand, tenant)
    rows = [_row(tenant, child) for child in ids]
    jobs = [_job_count(tenant, child) for child in ids]
    with pytest.raises(InvalidTransition):
        byparts._approve(parts_world)
    assert byparts._seconds_left(brand, tenant) == left
    assert [_row(tenant, child) for child in ids] == rows
    assert [_job_count(tenant, child) for child in ids] == jobs
    assert byparts._status(tenant, parent) == "generated"
    assert byparts._status(tenant, ids[0]) == "generated"


def test_a_doubt_found_after_charging_a_clip_writes_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, clip, variant, children = _mixed_clip(monkeypatch)
    tenant, content, user = world["tenant"], world["content"], world["user"]

    def approve() -> None:
        content.approve(tenant_id=tenant, draft_id=clip, variant_id=variant, user_id=user)

    approve()
    (asset,) = _assets(tenant, children[0])
    content.repository.set_video_draft(
        tenant_id=tenant, asset_id=asset, changes={"status": "failed"}
    )
    for child in children:
        _give_back(tenant, child)
    copy = CopyPayload(hook="", caption="Pruébala mañana", script="")
    content.edit_variant(tenant_id=tenant, variant_id=variant, copy=copy, user_id=user)
    monkeypatch.setattr(final_retries, "resume_paid_final", lambda **_: "doubt")
    rows = [_row(tenant, child) for child in children]
    jobs = [_job_count(tenant, child) for child in children]
    with pytest.raises(InvalidTransition):
        approve()
    ledger = content.creations
    assert ledger.balance(tenant_id=tenant, brand_id=world["brand"]).videos_used == 0
    assert [_row(tenant, child) for child in children] == rows
    assert [_job_count(tenant, child) for child in children] == jobs
    assert byparts._status(tenant, clip) == "generated"


UNDERWAY = [("claimed", None), ("submitted", "task-paid"), ("queued", "task-paid")]


@pytest.mark.parametrize(("status", "task"), UNDERWAY + [("queued", None)])
def test_a_part_whose_final_is_on_its_way_is_not_asked_again(
    parts_world,  # noqa: ANN001
    status: str,
    task: str | None,
) -> None:
    service, _, _, tenant, _, _, _, ids = parts_world
    byparts._approve(parts_world)
    byparts._finals_and_join(parts_world)
    job = _set_job(tenant, ids[1], status, task)
    (asset,) = _assets(tenant, ids[1])
    service.repository.set_video_draft(
        tenant_id=tenant, asset_id=asset, changes={"status": "failed"}
    )
    for child in ids:
        _give_back(tenant, child)
    _fix(parts_world, 3)
    byparts._approve(parts_world)
    if (status, task) == ("queued", None):  # never sent: it may be asked
        assert _job_count(tenant, ids[1]) == 2
    else:
        assert _job(tenant, ids[1]) == job  # `one()`: no new job, the same one untouched
        assert _block(tenant, ids[1])["status"] == "rendering"  # it waits for that job
        _settle(tenant, ids[1])


def test_a_resumed_final_is_finished_by_the_worker_with_one_send_in_all(
    parts_world,  # noqa: ANN001
) -> None:
    _, _, media, tenant, _, _, parent, ids = parts_world
    media.fail.add(ids[1])  # part 2 has no final yet
    byparts._approve(parts_world)
    byparts._finals_and_join(parts_world)
    media.fail.clear()
    vendor = _Vendor()
    worker = CreativeWorker(
        PostgresQueueStore(),
        {q.SEEDANCE_POOL: vendor},
        WorkerConfig(pools={q.SEEDANCE_POOL: 10}, tenant_ids=(tenant,)),
        downloads=DownloadGate(2),
    )

    def work() -> str:
        """One turn of the real worker over part 2's final. Claimed by id: what the pool
        holds for other businesses is not this test's business."""
        job = _job(tenant, ids[1]).id
        with tenant_session(tenant) as session:
            session.execute(
                text("UPDATE creative_jobs SET not_before=now() WHERE id=:j"), {"j": job}
            )
        with creative_worker_session() as session:
            session.execute(  # one finishing try left
                text("UPDATE creative_jobs SET attempts=:a WHERE id=:j"),
                {"j": job, "a": MAX_FINISH_ATTEMPTS},
            )
            claim = q.claim_job(
                session,
                job_id=job,
                vendor_model=q.SEEDANCE_POOL,
                size=50,
                worker_id="test",
                lease=timedelta(minutes=5),
                now=datetime.now(UTC) + timedelta(seconds=5),
            )
        assert claim is not None
        return worker.process(claim)

    vendor.broken = True
    assert work() == "failed"  # sent and made; finishing it here failed for good
    assert _job(tenant, ids[1]).status == "failed"
    for child in ids:
        _give_back(tenant, child)
    _fix(parts_world, 3)
    byparts._approve(parts_world)
    vendor.broken = False
    assert work() == "succeeded"
    assert vendor.sent == [ids[1]] and vendor.finished == [ids[1]]
    assert (_job(tenant, ids[1]).status, _job(tenant, ids[1]).final_attempt) == ("succeeded", 0)
    byparts._finals_and_join(parts_world)
    assert byparts._join_row(tenant, parent).params["draft"]["status"] == "final_ready"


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
    # two passes: the worker takes runs by draft id, so one may try the join before the part
    byparts._finals_and_join(world)  # the new joined preview


@pytest.mark.parametrize("missing", [None, "vendor_failed", "finish_failed", "saved_result"])
def test_a_video_by_parts_is_charged_whole_once_asking_only_what_is_missing(
    parts_world,  # noqa: ANN001
    missing: str | None,
) -> None:
    """Part 2's final is made, or missing; the owner makes part 3 again."""
    service, _, media, tenant, brand, _, parent, ids = parts_world
    if missing is not None:
        media.fail.add(ids[1])
    left = byparts._seconds_left(brand, tenant)
    byparts._approve(parts_world)
    byparts._finals_and_join(parts_world)
    if missing is not None:
        _final_fails(tenant, ids[1], missing)
        media.fail.clear()
    if missing == "saved_result":  # the old order ran out of time and of local retries
        (asset,) = _assets(tenant, ids[1])
        service.repository.set_video_draft(
            tenant_id=tenant,
            asset_id=asset,
            changes={"final_deadline": "2000-01-01T00:00:00+00:00", "final_local_retries": 9},
        )
    for child in ids:
        _give_back(tenant, child)
    assert byparts._seconds_left(brand, tenant) == left
    jobs = {child: _job_count(tenant, child) for child in ids}
    failed_job = _job(tenant, ids[1])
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
    ordered = int(missing == "vendor_failed")
    assert [_job_count(tenant, c) - jobs[c] for c in ids] == [0, ordered, 1]
    if missing in ("finish_failed", "saved_result"):
        _assert_resumed(tenant, ids[1], failed_job)
    byparts._approve(parts_world)  # twice
    assert byparts._seconds_left(brand, tenant) == total
    if missing in (None, "vendor_failed"):
        byparts._finals_and_join(parts_world)
        assert sorted(media.finals[len(asked) :]) == sorted(
            ([ids[1]] if ordered else []) + [ids[2]]
        )
        assert byparts._join_row(tenant, parent).params["draft"]["status"] == "final_ready"


@pytest.mark.parametrize("closed", [False, True])
def test_a_free_retry_that_came_out_is_charged_again_only_after_a_closing(
    parts_world,  # noqa: ANN001
    closed: bool,
) -> None:
    service, _, media, tenant, brand, _, parent, ids = parts_world
    media.fail.add(ids[1])
    left = byparts._seconds_left(brand, tenant)
    byparts._approve(parts_world)
    byparts._finals_and_join(parts_world)
    _final_fails(tenant, ids[1], "vendor_failed")
    media.fail.clear()
    service.retry_final(tenant_id=tenant, draft_id=parent)  # «Reintentar»: free
    byparts._finals_and_join(parts_world)
    first, second, third = byparts.SECONDS
    assert byparts._seconds_left(brand, tenant) == left - first - third
    if closed:
        for child in ids:
            _give_back(tenant, child)
        assert byparts._seconds_left(brand, tenant) == left

    _fix(parts_world, 3)
    byparts._approve(parts_world)
    # a closing charges every part once; without one the free retry stays free
    spent = first + second + third if closed else first + third + third
    assert byparts._seconds_left(brand, tenant) == left - spent


@pytest.mark.parametrize("queued", [True, False])
@pytest.mark.parametrize("why", ["cancelled", "uncertain"])
def test_a_final_never_to_be_sent_again_refuses_before_any_charge(
    parts_world,  # noqa: ANN001
    queued: bool,
    why: str,
) -> None:
    service, _, _, tenant, brand, _, parent, ids = parts_world
    byparts._approve(parts_world)
    byparts._finals_and_join(parts_world)
    (asset,) = _assets(tenant, ids[1])
    reason = "cancelled" if why == "cancelled" else UNCERTAIN_VIDEO_TEXT
    service.repository.set_video_draft(
        tenant_id=tenant,
        asset_id=asset,
        changes={"status": "failed", "failure_reason": reason},
    )
    for child in ids:
        _give_back(tenant, child)
    _fix(parts_world, 3)
    left = byparts._seconds_left(brand, tenant)
    before = [_row(tenant, child) for child in ids]
    if not queued:
        service.dispatcher = Dispatcher()
    with pytest.raises(InvalidTransition):
        byparts._approve(parts_world)
    assert byparts._seconds_left(brand, tenant) == left
    assert [_row(tenant, child) for child in ids] == before
    assert byparts._status(tenant, parent) == "generated"


@pytest.mark.parametrize("removed", [False, True])
@pytest.mark.parametrize("why", ["cancelled", "uncertain", "found after the charge"])
def test_the_refused_part_is_named_nothing_is_charged_and_changing_it_lets_approve(
    parts_world,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    why: str,
    removed: bool,
) -> None:
    """m-25434896: the number is the one the owner sees, a removed part leaving no gap;
    «Cambiar una parte» is offered for it and afterwards the video is approved."""
    service, _, media, tenant, brand, _, parent, ids = parts_world
    if why == "found after the charge":
        media.fail.add(ids[1])
    byparts._approve(parts_world)
    byparts._finals_and_join(parts_world)
    media.fail.clear()
    if why != "found after the charge":
        (asset,) = _assets(tenant, ids[1])
        reason = "cancelled" if why == "cancelled" else UNCERTAIN_VIDEO_TEXT
        service.repository.set_video_draft(
            tenant_id=tenant,
            asset_id=asset,
            changes={"status": "failed", "failure_reason": reason},
        )
    for child in ids:
        _give_back(tenant, child)
    if removed:
        with tenant_session(tenant) as session:
            session.execute(
                text(
                    "UPDATE content_drafts SET part_removed_at = now(), "
                    "part_removed_by = :u WHERE id = :d"
                ),
                {"d": ids[0], "u": parts_world[5]},
            )
    _fix(parts_world, 3)
    left = byparts._seconds_left(brand, tenant)
    rows = [_row(tenant, child) for child in ids]

    with monkeypatch.context() as patch:
        if why == "found after the charge":
            patch.setattr(final_retries, "resume_paid_final", lambda **_: "doubt")
        with pytest.raises(PartCannotBeAsked) as refused:
            byparts._approve(parts_world)
    assert refused.value.number == (1 if removed else 2)
    assert byparts._seconds_left(brand, tenant) == left
    assert [_row(tenant, child) for child in ids] == rows
    assert byparts._status(tenant, parent) == "generated"

    card = FinalVideoReader(service).read(tenant_id=tenant, parent_id=parent)
    assert 2 in [part.index for part in card.changeable_parts]
    _fix(parts_world, 2)
    byparts._approve(parts_world)
    assert byparts._status(tenant, parent) == "approved"


def _on_the_calendar(world: tuple[Any, ...]) -> None:
    _, _, _, tenant, brand, user, parent, _ = world
    with admin_session() as session:
        app = PlatformApp(app_id=f"m25434896-{uuid4()}", secret_ref="test", api_version="v21.0")
        session.add(app)
        session.flush()
        app_id = app.id
    with tenant_session(tenant) as session:
        connection = SocialConnection(
            tenant_id=tenant, platform_app_id=app_id, platform="instagram",
            account_type="business", external_account_id=str(uuid4()), linked_page_id="t",
            granted_scopes=[], status="active", access_posture="development",
            current_credential_version=0, connected_by_user_id=user,
        )  # fmt: skip
        session.add(connection)
        session.flush()
        session.add(
            CalendarEvent(
                tenant_id=tenant, brand_id=brand, post_id=parent, connection_id=connection.id,
                scheduled_at=datetime.now(UTC) + timedelta(days=1), scheduled_tz="UTC",
                status="scheduled", created_by_user_id=user,
            )
        )  # fmt: skip


def test_approving_from_an_old_screen_says_scheduled_only_when_it_is(
    parts_world,  # noqa: ANN001
) -> None:
    service, _, _, tenant, _, _, parent, _ = parts_world
    byparts._approve(parts_world)
    byparts._finals_and_join(parts_world)
    with tenant_session(tenant) as session:  # approved, then changed underneath
        session.execute(
            text(
                "UPDATE image_assets SET params = jsonb_set(params, "
                "'{draft,approved_fingerprint}', '\"other\"') WHERE draft_id = :d"
            ),
            {"d": parent},
        )
    with pytest.raises(InvalidTransition) as changed:
        byparts._approve(parts_world)
    assert not isinstance(changed.value, PartVideoScheduled)
    _on_the_calendar(parts_world)
    with pytest.raises(PartVideoScheduled):
        byparts._approve(parts_world)


def test_a_closed_video_by_parts_with_changed_parts_is_charged_again_once(
    parts_world,  # noqa: ANN001
) -> None:
    """m-25434911 with m-25434896: the parts' seconds are given back while the video waits
    with parts that are not the approved ones; reviewing it charges each part once."""
    service, _, media, tenant, brand, _, parent, ids = parts_world
    left = byparts._seconds_left(brand, tenant)
    byparts._fail_for_changed_parts(parts_world)
    paid = list(media.finals)
    for child in ids:
        _give_back(tenant, child)
    assert byparts._seconds_left(brand, tenant) == left

    service.retry_final(tenant_id=tenant, draft_id=parent)
    assert byparts._seconds_left(brand, tenant) == left  # reviewing charges nothing
    byparts._finals_and_join(parts_world)
    byparts._approve(parts_world)
    byparts._approve(parts_world)  # twice
    assert byparts._seconds_left(brand, tenant) == left - sum(byparts.SECONDS)
    byparts._finals_and_join(parts_world)
    assert byparts._join_row(tenant, parent).params["draft"]["status"] == "final_ready"
    assert byparts._seconds_left(brand, tenant) == left - sum(byparts.SECONDS)
    assert media.finals == paid  # nothing asked of the vendor again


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


@pytest.mark.parametrize(
    "missing", [None, "vendor_failed", "finish_failed", "saved_result", "underway"]
)
def test_a_clip_is_charged_whole_once_with_its_parts_scene_and_avatar(
    monkeypatch: pytest.MonkeyPatch, missing: str | None
) -> None:
    """`missing`: how the first part's final failed; a paid one is finished, not asked again."""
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
        if missing == "underway":
            _set_job(tenant, finals[0], "submitted", "task-paid")
        else:
            _final_fails(tenant, finals[0], missing)
        (asset,) = _assets(tenant, finals[0])
        content.repository.set_video_draft(
            tenant_id=tenant, asset_id=asset, changes={"status": "failed"}
        )
        failed_job = _job(tenant, finals[0])
    jobs = [_job_count(tenant, c) for c in children]
    for child in children:
        _give_back(tenant, child)
    assert used() == 0
    spend = _spend(tenant)

    blocks = ca.PostgresClipAvatarStore()
    scenes = cs.PostgresCharacterSceneStore()

    def pending() -> tuple[int, int]:
        return (
            blocks.pending_block_seconds(tenant_id=tenant, brand_id=brand)[0],
            scenes.pending_scene_seconds(tenant_id=tenant, brand_id=brand)[0],
        )

    assert pending() == (0, 0)  # the Clip is approved
    copy = CopyPayload(hook="", caption="Pruébala mañana", script="")
    assert not content.edit_variant(tenant_id=tenant, variant_id=variant, copy=copy, user_id=user)
    assert pending() == (1, 1)  # given back: the month still has to pay them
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
    expected = [
        n + int(missing == "vendor_failed" and c == finals[0])
        for c, n in zip(children, jobs, strict=True)
    ]
    assert [_job_count(tenant, c) for c in children] == expected
    assert _spend(tenant) == spend
    if missing in ("finish_failed", "saved_result"):
        _assert_resumed(tenant, finals[0], failed_job)
    if missing == "underway":  # left alone: the same job, still on its way
        assert _job(tenant, finals[0]) == failed_job
        _settle(tenant, finals[0])
    if missing == "vendor_failed":  # a job of its own, paid by the row charged again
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
