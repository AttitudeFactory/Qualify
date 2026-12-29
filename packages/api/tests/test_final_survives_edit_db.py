"""m-25418467 against Postgres: a new text on a piece whose 1080p final the worker already
took. Nothing of the text goes into the final, so that final stays the piece's: its seconds are
charged once, the worker still makes it and approving again orders nothing. The pieces an
earlier worker left stuck are freed by «Aprobar» or «Reintentar», and a discard takes its
queued final back. Real service, ledger, queue, `_validate_reservation` and preparation pass;
no vendor is called and no file is stored."""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_creative.adapters.byteplus_ark import DRAFT_TTL_SECONDS
from qualify_creative.queue_errors import FINAL_LEFT_BEHIND_MARK, FINAL_UNDERWAY_MARK
from qualify_shared.db.session import tenant_session, tenant_unit_of_work
from sqlalchemy import Engine, create_engine, event, text

from qualify_api.creative import final_orders, final_retries, final_review
from qualify_api.creative import media as media_module
from qualify_api.creative import service as service_module
from qualify_api.creative.draft_mode import draft_summary, final_retryable
from qualify_api.creative.final_orders import order_stands
from qualify_api.creative.final_review import nightly_maintenance, promote_scheduled_final
from qualify_api.creative.media import FinalOutcome, MediaProducer
from qualify_api.creative.parts import lock_finals
from qualify_api.creative.pipeline import PipelineStore
from qualify_api.creative.service import DraftExpired
from qualify_api.creative.worker.executor import JobContext
from qualify_api.creative.worker.pipeline import PipelineExecutor, PipelinePreparation
from qualify_api.mail.final_summary import _new_videos
from qualify_api.planner.models import CalendarEvent
from qualify_api.planner.repository import PostgresPlannerRepository

from . import test_approve_after_kept_version_db as kept_version
from .test_approve_after_kept_version_db import (
    SECONDS,
    _approve,
    _block,
    _claim,
    _edit,
    _jobs,
    _piece,
    _quote,
    _revision,
    _set_block,
    _used,
    _videos,
    _worker_accepts,
    assemble_at_the_sources_size,
    assembly_files,
    no_normalize_jobs,
)
from .test_cancel_keeps_version_db import _another, _rows, _state
from .test_planner_db import _provision
from .test_withdraw_queued_final_db import _deliver, _job_ids

pytestmark = pytest.mark.db

__all__ = ["assemble_at_the_sources_size", "assembly_files", "no_normalize_jobs"]

World = dict[str, Any]


def _run(world: World, sql: str, **params: Any) -> None:
    with tenant_session(world["tenant"]) as session:
        session.execute(text(sql), params)


def _assets(world: World, draft: UUID) -> list[UUID]:
    return [
        row[0]
        for row in _rows(
            world["tenant"],
            "SELECT id FROM image_assets WHERE draft_id=:d ORDER BY created_at, position",
            d=draft,
        )
    ]


def _step(world: World, draft: UUID, *, result: bool = False, error: str | None = None) -> None:
    """What the first final's preparation left for its vendor request."""
    _run(
        world,
        "INSERT INTO creative_pipeline_steps "
        "(tenant_id, draft_id, revision, phase, step, job_id, request, result, error) "
        "VALUES (:t, :d, 1, :p, 0, :j, '{}', CAST(:res AS jsonb), :e)",
        t=world["tenant"],
        d=draft,
        p=f"final:{_assets(world, draft)[0]}",
        j=_job_ids(world, draft)[0],
        res='{"media_url": "https://example.test/v.mp4"}' if result else None,
        e=error,
    )


def _job(world: World, draft: UUID, status: str, **values: Any) -> None:
    """The first final's job, as the worker leaves it."""
    fields = {"vendor_task_id": None, "last_error": None, **values}
    _run(
        world,
        "UPDATE creative_jobs SET status=:s, vendor_task_id=:vendor_task_id, "
        "last_error=:last_error, not_before=now() WHERE id=:j",
        s=status,
        j=_job_ids(world, draft)[0],
        **fields,
    )


def _dirty(world: World, draft: UUID, dirty: bool = True) -> None:
    """Whether the first final's run still has something to look at."""
    _run(
        world,
        "UPDATE creative_pipeline_runs SET prepared_version = dirty_version - :n "
        "WHERE draft_id=:d AND phase=:p",
        d=draft,
        p=f"final:{_assets(world, draft)[0]}",
        n=int(dirty),
    )


class _Media:
    """`MediaProducer.finalize` with the vendor's answer already known."""

    def __init__(self, failure: str | None = None) -> None:
        self.failure = failure
        self.made: list[UUID] = []

    def finalize(self, *, asset: Any, **_: Any) -> FinalOutcome:
        self.made.append(asset.id)
        if self.failure:
            return FinalOutcome(failure="provider_error", detail=self.failure)
        return FinalOutcome(media=_write(asset))


def _write(asset: Any) -> Any:
    params = dict(asset.params)
    params["draft"] = {**params["draft"], "status": "final_ready"}
    return media_module.MediaWrite(
        media_type="video",
        media_url=f"{asset.object_key}.final.mp4",
        object_key=f"{asset.object_key}.final.mp4",
        width=1080,
        height=1920,
        aspect_ratio="9:16",
        model_id="fake",
        provider="fake",
        params=params,
        position=asset.position,
    )


def _pass(world: World, monkeypatch: pytest.MonkeyPatch, failure: str | None = None) -> _Media:
    """One turn of the worker's own loop over this business."""
    media = _Media(failure)
    content, tenant = world["content"], world["tenant"]
    _run(
        world,
        "UPDATE creative_pipeline_runs SET prepared_version=dirty_version WHERE phase='generation'",
    )
    with monkeypatch.context() as patch:
        patch.setattr(content, "_media", media)
        patch.setattr(service_module, "frozen_inputs", lambda *, brief, kit: (brief, kit))
        PipelinePreparation(content, PipelineStore(), (tenant,))()
    return media


def _screen(world: World, draft: UUID) -> tuple[str, bool]:
    """(what the piece's screen says, whether «Reintentar» lights), on both reads."""
    content, tenant = world["content"], world["tenant"]
    status, params = content.video_drafts_state(tenant_id=tenant, draft_id=draft)
    detail = content.get_draft(tenant_id=tenant, draft_id=draft)
    approved = status == "approved"
    said = {
        (
            draft_summary(list(blocks), approved=approved)[0],
            approved and any(final_retryable(b["draft"], approved=True) for b in blocks if b),
        )
        for blocks in (params, [m.params for m in detail.media])
    }
    assert len(said) == 1
    return said.pop()


# -- 1. a new text while the worker has the final ------------------------------------------


@pytest.mark.parametrize("approved_first", [False, True], ids=["then_worker", "then_approve"])
def test_a_taken_final_is_still_made_after_a_new_text(
    monkeypatch: pytest.MonkeyPatch, approved_first: bool
) -> None:
    """Claimed, not sent yet: the worker's last check passes before and after approving."""
    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    executor, job, _ = _claim(world, draft)
    _edit(world, variant)
    assert (_state(world["tenant"], draft)[0][:2], _used(world)) == (("generated", 2), SECONDS)
    assert _quote(world, draft) is None  # approving again uses nothing
    if approved_first:
        _approve(world, draft, variant)
    executor._validate_reservation(job)  # noqa: SLF001
    _step(world, draft)
    executor._stamp_started(job)  # noqa: SLF001
    assert _block(world, draft)["status"] == "rendering"
    assert _block(world, draft)["rendering_at"]
    if not approved_first:
        _approve(world, draft, variant)
    assert (_used(world), _videos(world, draft)) == (SECONDS, [(1, 1, SECONDS, 0)])
    assert _jobs(world, draft) == [(1, "claimed")]


@pytest.mark.parametrize("approved_first", [False, True], ids=["then_file", "then_approve"])
def test_a_sent_final_lands_on_the_new_text(
    monkeypatch: pytest.MonkeyPatch, approved_first: bool
) -> None:
    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    _job(world, draft, "submitted", vendor_task_id="task")
    _step(world, draft, result=True)
    _set_block(world, _assets(world, draft)[0], status="rendering", rendering_at=time.time())
    _dirty(world, draft)
    _edit(world, variant)
    if approved_first:
        _approve(world, draft, variant)
    assert _pass(world, monkeypatch).made == _assets(world, draft)
    if not approved_first:
        _approve(world, draft, variant)
    assert _block(world, draft)["status"] == "final_ready"
    assert (_used(world), _videos(world, draft)) == (SECONDS, [(1, 1, SECONDS, 0)])
    assert _jobs(world, draft) == [(1, "submitted")]
    assert _screen(world, draft) == ("final_ready", False)


@pytest.mark.parametrize("approved_first", [False, True], ids=["then_fails", "then_approve"])
def test_a_sent_final_that_fails_after_a_new_text_is_paid_once(
    monkeypatch: pytest.MonkeyPatch, approved_first: bool
) -> None:
    """It gives its seconds back. Approving charges and orders it again; if the piece was
    approved already, «Reintentar» asks for it again for free, as for any final (D9)."""
    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    _job(world, draft, "failed", vendor_task_id="task", last_error="failed")
    _step(world, draft, error="failed")
    _set_block(world, _assets(world, draft)[0], status="rendering", rendering_at=time.time())
    _dirty(world, draft)
    _edit(world, variant)
    if approved_first:
        _approve(world, draft, variant)
    _pass(world, monkeypatch, failure="no salio")
    assert (_block(world, draft)["status"], _used(world)) == ("failed", 0)
    if approved_first:
        assert _screen(world, draft) == ("failed", True)
        world["content"].retry_final(tenant_id=world["tenant"], draft_id=draft)
        assert (_used(world), _jobs(world, draft)) == (0, [(1, "failed"), (1, "queued")])
    else:
        assert _quote(world, draft) == SECONDS
        _approve(world, draft, variant)
        assert (_used(world), _jobs(world, draft)) == (SECONDS, [(1, "failed"), (2, "queued")])
    _worker_accepts(world, draft)


def test_two_new_texts_in_a_row_keep_the_same_final(monkeypatch: pytest.MonkeyPatch) -> None:
    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    executor, job, _ = _claim(world, draft)
    for _ in range(2):
        _edit(world, variant)
        _approve(world, draft, variant)
        executor._validate_reservation(job)  # noqa: SLF001
    assert (_revision(world, draft), _used(world)) == (3, SECONDS)
    assert _jobs(world, draft) == [(1, "claimed")]


def test_the_worker_expires_a_final_after_a_new_text(monkeypatch: pytest.MonkeyPatch) -> None:
    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    executor, job, phase = _claim(world, draft)
    _edit(world, variant)
    executor._expire_final(job, phase)  # noqa: SLF001
    assert (_block(world, draft)["status"], _used(world)) == ("failed", 0)


def _refuses(executor: PipelineExecutor, job: JobContext) -> None:
    with pytest.raises(ValueError):
        executor._validate_reservation(job)  # noqa: SLF001


def _new_version(world: World, draft: UUID, variant: UUID) -> None:
    _edit(world, variant)
    _another(world, draft)
    revision = _revision(world, draft)
    _run(world, "UPDATE content_drafts SET revision=2 WHERE id=:d", d=draft)
    _deliver(world, draft, uuid4())
    _run(world, "UPDATE content_drafts SET revision=:r WHERE id=:d", d=draft, r=revision)


def _another_attempt(world: World, draft: UUID, variant: UUID) -> None:
    _edit(world, variant)
    _set_block(world, _assets(world, draft)[0], final_attempt=1)


def _another_charge(world: World, draft: UUID, variant: UUID) -> None:
    _edit(world, variant)
    _set_block(world, _assets(world, draft)[0], charge_revision=2)


def _charge_given_back(world: World, draft: UUID, variant: UUID) -> None:
    _edit(world, variant)
    _run(
        world,
        "UPDATE creation_charges SET status='refunded', refunded_at=now(), "
        "refund_reason='test' WHERE draft_id=:d",
        d=draft,
    )


def _discarded(world: World, draft: UUID, variant: UUID) -> None:
    _edit(world, variant)
    world["content"].reject(
        tenant_id=world["tenant"], draft_id=draft, reason="no", user_id=world["user"]
    )


@pytest.mark.parametrize(
    "change",
    [_new_version, _another_attempt, _another_charge, _charge_given_back, _discarded],
)
def test_the_worker_refuses_a_final_that_is_not_this_one(
    monkeypatch: pytest.MonkeyPatch, change: Callable[..., None]
) -> None:
    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    executor, job, _ = _claim(world, draft)
    change(world, draft, variant)
    _refuses(executor, job)


def test_another_version_shown_drops_the_old_result(monkeypatch: pytest.MonkeyPatch) -> None:
    """The run of the version left behind never writes on the one now shown."""
    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    _job(world, draft, "submitted", vendor_task_id="task")
    _step(world, draft, result=True)
    _dirty(world, draft)
    _new_version(world, draft, variant)
    assert _pass(world, monkeypatch).made == []
    with tenant_session(world["tenant"]) as session:
        assert not any(
            order_stands(
                session, draft_id=draft, revision=1, asset_id=asset, phase=f"final:{asset}"
            )
            for asset in _assets(world, draft)
        )


# -- 2. the pieces already stuck -----------------------------------------------------------


def _kept(world: World, draft: UUID) -> None:
    _job(world, draft, "succeeded", vendor_task_id="task")
    _step(world, draft, result=True)


def _unsent(world: World, draft: UUID) -> None:
    _job(world, draft, "failed", last_error="ValueError")
    _step(world, draft, error="failed")


def _vendor_failed(world: World, draft: UUID) -> None:
    _job(world, draft, "failed", vendor_task_id="task", last_error="failed")
    _step(world, draft, error="failed")


def _queued(world: World, draft: UUID) -> None:
    """Never prepared: it waits for a request nobody will write."""


def _doubt(world: World, draft: UUID) -> None:
    _job(world, draft, "failed", last_error="ValueError")
    _step(world, draft, error="submission_uncertain")


def _cancelled(world: World, draft: UUID) -> None:
    _job(world, draft, "cancelled")


def _other(world: World, draft: UUID) -> None:
    _job(world, draft, "failed", vendor_task_id="task", last_error="finish_failed")


def _no_job(world: World, draft: UUID) -> None:
    owner = create_engine(os.environ["QUALIFY_MIGRATION_DSN"])  # no role of the app deletes
    with owner.begin() as conn:
        conn.execute(
            text("DELETE FROM creative_jobs WHERE draft_id=:d AND kind='final'"), {"d": draft}
        )
    owner.dispose()


def _stuck(
    monkeypatch: pytest.MonkeyPatch,
    left: Callable[[World, UUID], None],
    *,
    approved: bool,
    old: bool = False,
) -> tuple[World, UUID, UUID]:
    """As the worker of before left it: ordered at 1, the piece at 2, its run used up."""
    from qualify_api.creative import parts

    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    if left is not _queued:
        _set_block(world, _assets(world, draft)[0], status="rendering")
    left(world, draft)
    _dirty(world, draft, False)
    with monkeypatch.context() as before:
        before.setattr(parts, "withdraw_queued_finals", lambda *_, **__: ())
        _edit(world, variant)
    if approved:
        _run(
            world,
            "UPDATE content_drafts SET status='approved', approved_revision=revision WHERE id=:d",
            d=draft,
        )
    if old:
        _set_block(world, _assets(world, draft)[0], created_at=time.time() - DRAFT_TTL_SECONDS - 60)
    assert _used(world) == SECONDS
    return world, draft, variant


def _free(world: World, draft: UUID, variant: UUID, approved: bool) -> None:
    if approved:
        world["content"].retry_final(tenant_id=world["tenant"], draft_id=draft)
    else:
        _approve(world, draft, variant)


by = pytest.mark.parametrize("approved", [False, True], ids=["aprobar", "reintentar"])


@by
@pytest.mark.parametrize("old", [False, True], ids=["fresh", "expired_preview"])
def test_a_paid_final_is_finished_with_its_file(
    monkeypatch: pytest.MonkeyPatch, approved: bool, old: bool
) -> None:
    world, draft, variant = _stuck(monkeypatch, _kept, approved=approved, old=old)
    if approved:
        assert _screen(world, draft) == ("failed", True)
    _free(world, draft, variant, approved)
    assert _screen(world, draft)[1] is False
    assert _pass(world, monkeypatch).made == _assets(world, draft)
    assert _block(world, draft)["status"] == "final_ready"
    assert (_used(world), _videos(world, draft)) == (SECONDS, [(1, 1, SECONDS, 0)])
    assert _jobs(world, draft) == [(1, "succeeded")]


@by
def test_a_final_never_sent_is_ordered_again_on_its_charge(
    monkeypatch: pytest.MonkeyPatch, approved: bool
) -> None:
    world, draft, variant = _stuck(monkeypatch, _unsent, approved=approved)
    if approved:
        assert _screen(world, draft) == ("failed", True)
    _free(world, draft, variant, approved)
    assert (_used(world), _videos(world, draft)) == (SECONDS, [(1, 1, SECONDS, 0)])
    assert _jobs(world, draft) == [(1, "failed"), (1, "queued")]
    assert _screen(world, draft) == ("rendering", False)
    _worker_accepts(world, draft)


@by
def test_a_final_the_vendor_failed_goes_back_and_is_ordered_again(
    monkeypatch: pytest.MonkeyPatch, approved: bool
) -> None:
    world, draft, variant = _stuck(monkeypatch, _vendor_failed, approved=approved)
    if approved:
        assert _screen(world, draft) == ("failed", True)
    _free(world, draft, variant, approved)
    if approved:  # «Reintentar» is free (D9)
        assert (_used(world), _jobs(world, draft)) == (0, [(1, "failed"), (1, "queued")])
    else:
        assert _videos(world, draft) == [(1, 1, SECONDS, 1), (2, 1, SECONDS, 0)]
        assert (_used(world), _jobs(world, draft)) == (SECONDS, [(1, "failed"), (2, "queued")])
    _worker_accepts(world, draft)


@by
def test_a_queued_final_passes_to_the_new_text(
    monkeypatch: pytest.MonkeyPatch, approved: bool
) -> None:
    world, draft, variant = _stuck(monkeypatch, _queued, approved=approved)
    _free(world, draft, variant, approved)
    assert (_used(world), _jobs(world, draft)) == (SECONDS, [(1, "queued")])
    assert _screen(world, draft)[1] is False
    assert _pass(world, monkeypatch).made == _assets(world, draft)  # its request is written
    _worker_accepts(world, draft)


def test_a_final_in_doubt_stays_in_review(monkeypatch: pytest.MonkeyPatch) -> None:
    world, draft, variant = _stuck(monkeypatch, _doubt, approved=False)
    _approve(world, draft, variant)
    assert (_used(world), _jobs(world, draft)) == (SECONDS, [(1, "failed")])
    state, _, error = draft_summary(
        list(world["content"].video_drafts_state(tenant_id=world["tenant"], draft_id=draft)[1]),
        approved=True,
    )
    assert state == "failed" and "confirmar" in error
    assert _screen(world, draft) == ("failed", False)


@by
@pytest.mark.parametrize("left", [_queued, _unsent, _vendor_failed])
def test_an_expired_preview_gives_its_seconds_back(
    monkeypatch: pytest.MonkeyPatch, left: Callable[..., None], approved: bool
) -> None:
    world, draft, variant = _stuck(monkeypatch, left, approved=approved, old=True)
    with pytest.raises(DraftExpired):
        _free(world, draft, variant, approved)
    assert (_used(world), _videos(world, draft)) == (0, [(1, 1, SECONDS, 1)])
    assert _block(world, draft)["status"] == "failed"
    assert all(status != "queued" for _, status in _jobs(world, draft))
    assert _screen(world, draft) == ("expired", approved)


@by
@pytest.mark.parametrize("left", [_cancelled, _other, _no_job])
def test_the_states_without_a_rule_are_left_as_they_are(
    monkeypatch: pytest.MonkeyPatch, left: Callable[..., None], approved: bool
) -> None:
    world, draft, variant = _stuck(monkeypatch, left, approved=approved)
    before = (_block(world, draft), _jobs(world, draft), _videos(world, draft))
    _free(world, draft, variant, approved)
    assert (_block(world, draft), _jobs(world, draft), _videos(world, draft)) == before
    assert _screen(world, draft) == ("rendering", False)


def test_a_mixed_gallery_orders_each_final_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """One slide's final never sent, the other's withdrawn by the text: the first is asked
    again on its own charge, the second charged and ordered as any other."""
    world, draft, variant = _piece(monkeypatch, videos=2)
    _approve(world, draft, variant)
    _set_block(world, _assets(world, draft)[0], status="rendering")
    _unsent(world, draft)
    _dirty(world, draft, False)
    _edit(world, variant)
    assert _videos(world, draft) == [(1, 2, 2 * SECONDS, 1)]
    _approve(world, draft, variant)
    assert _used(world) == 2 * SECONDS
    assert _videos(world, draft) == [(1, 2, 2 * SECONDS, 1), (2, 1, SECONDS, 0)]
    assert sorted(_jobs(world, draft)) == [
        (1, "cancelled"),
        (1, "failed"),
        (1, "queued"),
        (2, "queued"),
    ]
    for _ in range(2):  # both, each at its own revision
        executor, job, _ = _claim(world, draft)
        executor._validate_reservation(job)  # noqa: SLF001


# -- 3. discarding -------------------------------------------------------------------------


def _discard(world: World, draft: UUID) -> None:
    world["content"].reject(
        tenant_id=world["tenant"], draft_id=draft, reason="no", user_id=world["user"]
    )


def test_a_discard_takes_its_queued_final_back(monkeypatch: pytest.MonkeyPatch) -> None:
    world, draft, _ = _stuck(monkeypatch, _queued, approved=False)
    _discard(world, draft)
    assert (_used(world), _videos(world, draft)) == (0, [(1, 1, SECONDS, 1)])
    assert _jobs(world, draft) == [(1, "cancelled")]
    assert _state(world["tenant"], draft)[0][0] == "rejected"
    assert _block(world, draft)["status"] == "draft"


def test_a_discard_goes_on_with_a_final_the_vendor_has(monkeypatch: pytest.MonkeyPatch) -> None:
    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    _job(world, draft, "submitted", vendor_task_id="task")
    _set_block(world, _assets(world, draft)[0], status="rendering", rendering_at=time.time())
    _edit(world, variant)
    _discard(world, draft)
    assert (_used(world), _videos(world, draft)) == (SECONDS, [(1, 1, SECONDS, 0)])
    assert _jobs(world, draft) == [(1, "submitted")]
    assert _state(world["tenant"], draft)[0][0] == "rejected"


# -- the calendar and the morning mail -----------------------------------------------------


def test_a_date_moves_the_final_ordered_before_the_text(monkeypatch: pytest.MonkeyPatch) -> None:
    world, draft, variant = _stuck(monkeypatch, _queued, approved=False)
    _approve(world, draft, variant)
    _run(
        world,
        "UPDATE creative_jobs SET not_before=now() + interval '10 hours', lane='nightly' "
        "WHERE id=:j",
        j=_job_ids(world, draft)[0],
    )
    now = datetime.now(UTC)
    _set_block(world, _assets(world, draft)[0], final_not_before=now.isoformat())
    with tenant_session(world["tenant"]) as session:
        promote_scheduled_final(session, tenant_id=world["tenant"], draft_id=draft, now=now)
    ((when,),) = _rows(
        world["tenant"],
        "SELECT not_before FROM creative_jobs WHERE draft_id=:d AND kind='final'",
        d=draft,
    )
    assert when <= now


def test_the_morning_mail_names_a_final_ordered_before_the_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    _job(world, draft, "succeeded", vendor_task_id="task")
    _run(world, "UPDATE creative_jobs SET finished_at=now() WHERE draft_id=:d", d=draft)
    _set_block(world, _assets(world, draft)[0], status="final_ready", final_nightly=True)
    _edit(world, variant)
    _approve(world, draft, variant)
    with tenant_session(world["tenant"]) as session:
        found = _new_videos(session, datetime.now(UTC) + timedelta(minutes=1))
    assert [video.piece_id for video in found] == [draft]


# -- at once, on their own connections -----------------------------------------------------


def _at_once(*calls: Callable[[], Any]) -> list[Any]:
    gate = Barrier(len(calls))

    def go(call: Callable[[], Any]) -> Any:
        gate.wait()
        try:
            return call()
        except Exception as exc:  # noqa: BLE001 — the loser's refusal is part of the result
            return exc

    with ThreadPoolExecutor(len(calls)) as pool:
        done = [pool.submit(go, call) for call in calls]
        return [f.result(timeout=60) for f in done]


@pytest.mark.parametrize("_round", range(4))
def test_two_approvals_at_once_order_once(monkeypatch: pytest.MonkeyPatch, _round: int) -> None:
    world, draft, variant = _stuck(monkeypatch, _unsent, approved=False)
    _at_once(*[lambda: _approve(world, draft, variant)] * 2)
    assert _state(world["tenant"], draft)[0][0] == "approved"
    assert (_used(world), _videos(world, draft)) == (SECONDS, [(1, 1, SECONDS, 0)])
    assert _jobs(world, draft) == [(1, "failed"), (1, "queued")]


@pytest.mark.parametrize("_round", range(4))
def test_approve_edit_and_the_worker_at_once(monkeypatch: pytest.MonkeyPatch, _round: int) -> None:
    """Whoever goes first, the final taken is one, paid once, and nobody blocks nobody."""
    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    executor, job, _ = _claim(world, draft)
    _edit(world, variant)
    done = _at_once(
        lambda: _approve(world, draft, variant),
        lambda: _edit(world, variant),
        lambda: executor._validate_reservation(job),  # noqa: SLF001
    )
    assert "deadlock" not in " ".join(str(item) for item in done).lower()
    assert done[2] is None
    if _state(world["tenant"], draft)[0][0] == "generated":
        _approve(world, draft, variant)
    assert (_used(world), _videos(world, draft)) == (SECONDS, [(1, 1, SECONDS, 0)])
    assert _jobs(world, draft) == [(1, "claimed")]


@pytest.mark.parametrize("_round", range(4))
def test_approve_edit_and_the_file_landing_at_once(
    monkeypatch: pytest.MonkeyPatch, _round: int
) -> None:
    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    _job(world, draft, "submitted", vendor_task_id="task")
    _step(world, draft, result=True)
    _set_block(world, _assets(world, draft)[0], status="rendering", rendering_at=time.time())
    _dirty(world, draft)
    _edit(world, variant)
    done = _at_once(
        lambda: _approve(world, draft, variant),
        lambda: _edit(world, variant),
        lambda: _pass(world, monkeypatch),
    )
    assert "deadlock" not in " ".join(str(item) for item in done).lower()
    _pass(world, monkeypatch)  # a pass that lost its turn is taken again by the next
    assert _block(world, draft)["status"] == "final_ready"
    assert (_used(world), _videos(world, draft)) == (SECONDS, [(1, 1, SECONDS, 0)])
    assert _jobs(world, draft) == [(1, "submitted")]


# -- what the final is made of -------------------------------------------------------------


def test_a_kept_result_needs_no_live_preview(monkeypatch: pytest.MonkeyPatch) -> None:
    producer = MediaProducer.__new__(MediaProducer)
    monkeypatch.setattr(MediaProducer, "_final_video", lambda *_, **__: "made")
    asset = SimpleNamespace(
        params={"draft": {"status": "rendering", "task_id": "t", "model": "m", "created_at": 1.0}}
    )
    call: dict[str, Any] = dict(
        tenant_id=uuid4(), draft_id=uuid4(), brief=None, kit=None, asset=asset, budget=None,
        revision=2,
    )  # fmt: skip
    assert producer.finalize(**call).failure is not None
    monkeypatch.setattr(media_module, "paid_result_kept", lambda: True)
    assert producer.finalize(**call).media == "made"


def test_the_final_is_asked_with_nothing_of_the_text(monkeypatch: pytest.MonkeyPatch) -> None:
    """The producer gets the brief, the kit and the video: neither the copy nor a door to it."""
    import inspect

    assert set(inspect.signature(MediaProducer.finalize).parameters) == {
        "self", "tenant_id", "draft_id", "brief", "kit", "asset", "budget", "revision",
        "on_raw_kept", "vendor_tasks",
    }  # fmt: skip
    source = inspect.getsource(MediaProducer._final_video)  # noqa: SLF001
    assert "edited_copy" not in source and "variants_for" not in source


# -- what the piece waiting for approval again is shown --------------------------------------


def _shown(world: World, draft: UUID) -> tuple[str, str]:
    """(state, mark) of what the piece's screen is told, the same on both reads."""
    content, tenant = world["content"], world["tenant"]
    params = content.video_drafts_state(tenant_id=tenant, draft_id=draft)[1]
    detail = content.get_draft(tenant_id=tenant, draft_id=draft)
    said = {
        (summary[0], summary[2])
        for summary in (
            draft_summary(list(blocks)) for blocks in (params, [m.params for m in detail.media])
        )
    }
    assert len(said) == 1
    return said.pop()


def test_a_taken_final_is_shown_as_under_way_only_until_approved_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    _claim(world, draft)
    _set_block(
        world, _assets(world, draft)[0], status="rendering", rendering_at=time.time()
    )  # as the worker stamps it
    _edit(world, variant)
    stored = _block(world, draft)
    assert _shown(world, draft) == ("rendering", FINAL_UNDERWAY_MARK)
    assert _block(world, draft) == stored  # only shown
    _approve(world, draft, variant)
    assert _shown(world, draft) == ("rendering", "")


@pytest.mark.parametrize("left", [_kept, _unsent, _vendor_failed, _queued])
def test_a_final_left_behind_is_shown_as_missing(
    monkeypatch: pytest.MonkeyPatch, left: Callable[..., None]
) -> None:
    world, draft, _ = _stuck(monkeypatch, left, approved=False)
    before = (_block(world, draft), _jobs(world, draft), _videos(world, draft))
    assert _shown(world, draft) == ("failed", FINAL_LEFT_BEHIND_MARK)
    assert (_block(world, draft), _jobs(world, draft), _videos(world, draft)) == before


def test_a_final_in_doubt_is_shown_as_before_while_waiting_for_approval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, draft, _ = _stuck(monkeypatch, _doubt, approved=False)
    assert _shown(world, draft) == ("rendering", "")


# -- one lock order with «Aprobar» and a new text --------------------------------------------


def _promote(world: World, draft: UUID) -> None:
    """A date of the calendar moved."""
    with tenant_session(world["tenant"]) as session:
        promote_scheduled_final(session, tenant_id=world["tenant"], draft_id=draft)


def _overnight(world: World, draft: UUID) -> None:
    """The morning after its night window."""
    noon = datetime.now(UTC).replace(hour=17)  # in Colombia
    nightly_maintenance((world["tenant"],), now=noon)


@pytest.fixture
def night_log(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> pytest.LogCaptureFixture:
    """The pass only logs what breaks. A migration run in this process (alembic's
    `fileConfig`) disables the loggers that exist: without this, «no log» proves nothing."""
    monkeypatch.setattr(final_review.logger, "disabled", False)
    return caplog


@pytest.mark.parametrize("other", [_promote, _overnight])
@pytest.mark.parametrize("change", ["approve", "edit"])
def test_the_calendar_and_the_night_pass_do_not_block_a_change(
    monkeypatch: pytest.MonkeyPatch,
    night_log: pytest.LogCaptureFixture,
    change: str,
    other: Callable[[World, UUID], None],
) -> None:
    world, draft, variant = _stuck(monkeypatch, _queued, approved=change == "edit")
    _run(
        world,
        "UPDATE creative_jobs SET lane='nightly', not_before='2020-01-01' WHERE id=:j",
        j=_job_ids(world, draft)[0],
    )
    with ThreadPoolExecutor(1) as pool:
        with tenant_unit_of_work(world["tenant"]) as session:
            lock_finals(session, draft)  # «Aprobar» or a new text, as they start
            running = pool.submit(other, world, draft)
            time.sleep(1.5)
            assert not running.done()
            session.execute(
                text("SELECT 1 FROM content_drafts WHERE id=:d FOR UPDATE NOWAIT"), {"d": draft}
            )
            if change == "approve":
                _approve(world, draft, variant)
            else:
                _edit(world, variant)
        running.result(timeout=20)
    assert "creative.night." not in night_log.text


def _due_tonight(monkeypatch: pytest.MonkeyPatch, world: World, draft: UUID, variant: UUID) -> None:
    """Waiting for approval again, each queued final's night window passed."""
    from qualify_api.creative import parts

    _approve(world, draft, variant)
    with monkeypatch.context() as before:
        before.setattr(parts, "withdraw_queued_finals", lambda *_, **__: ())
        _edit(world, variant)
    _run(
        world,
        "UPDATE creative_jobs SET lane='nightly', not_before='2020-01-01' "
        "WHERE draft_id=:d AND kind='final'",
        d=draft,
    )


def _two_due(monkeypatch: pytest.MonkeyPatch) -> tuple[World, list[UUID]]:
    """Two pieces of one business due tonight, in the order the night pass takes them."""
    world, draft, variant = _piece(monkeypatch)
    with monkeypatch.context() as patch:
        patch.setattr(kept_version, "_world", lambda _: world)
        _, other, other_variant = _piece(monkeypatch)
    pieces = sorted([(draft, variant), (other, other_variant)])
    for piece, chosen in pieces:
        _due_tonight(monkeypatch, world, piece, chosen)
    world["variants"] = dict(pieces)
    return world, [piece for piece, _ in pieces]


def _lane(world: World, draft: UUID) -> str:
    return _rows(
        world["tenant"], "SELECT lane FROM creative_jobs WHERE id=:d", d=_job_ids(world, draft)[0]
    )[0][0]


def _night(world: World) -> int:
    noon = datetime.now(UTC).replace(hour=17)  # in Colombia
    return nightly_maintenance((world["tenant"],), now=noon)


@pytest.mark.parametrize("change", ["approve", "discard"])
def test_the_night_pass_holds_one_piece_at_a_time(
    monkeypatch: pytest.MonkeyPatch, night_log: pytest.LogCaptureFixture, change: str
) -> None:
    """While the pass waits for the second piece, the first one is free."""
    world, (first, second) = _two_due(monkeypatch)

    def act() -> None:
        if change == "approve":
            _approve(world, first, world["variants"][first])
        else:
            _discard(world, first)

    with ThreadPoolExecutor(2) as pool:
        with tenant_session(world["tenant"]) as holder:  # not a unit: `act` has its own
            holder.execute(
                text("SELECT 1 FROM content_drafts WHERE id=:d FOR UPDATE"), {"d": second}
            )
            night = pool.submit(_night, world)
            limit = time.monotonic() + 10
            while _lane(world, first) != "immediate":  # committed, the second still held
                assert time.monotonic() < limit, "the first piece was not let go"
                time.sleep(0.05)
            pool.submit(act).result(timeout=10)
            assert not night.done()
        assert night.result(timeout=20) == 2
    assert (_lane(world, first), _lane(world, second)) == ("immediate", "immediate")
    assert "creative.night." not in night_log.text


@pytest.mark.parametrize("breaks", [False, True], ids=["both", "neither"])
def test_the_two_videos_of_a_gallery_are_promoted_together(
    monkeypatch: pytest.MonkeyPatch, night_log: pytest.LogCaptureFixture, breaks: bool
) -> None:
    world, draft, variant = _piece(monkeypatch, videos=2)
    _due_tonight(monkeypatch, world, draft, variant)

    def finals() -> list[tuple[Any, ...]]:
        return _rows(
            world["tenant"],
            "SELECT j.lane, a.params->'draft' FROM creative_jobs j JOIN image_assets a "
            "ON a.draft_id=j.draft_id AND a.position=j.position "
            "WHERE j.draft_id=:d AND j.kind='final' ORDER BY j.position",
            d=draft,
        )

    before = finals()
    assert [lane for lane, _ in before] == ["nightly", "nightly"]
    if breaks:  # on the second video, with the first one already written
        real, read = final_review.draft_state, []

        def second_breaks(params: Any) -> Any:
            read.append(params)
            if len(read) == 2:
                raise RuntimeError("broken")
            return real(params)

        monkeypatch.setattr(final_review, "draft_state", second_breaks)
    assert _night(world) == (0 if breaks else 2)
    if breaks:
        assert finals() == before
        assert "error_type=RuntimeError at=final_review.py:" in night_log.text
    else:
        assert [lane for lane, _ in finals()] == ["immediate", "immediate"]
        assert "creative.night." not in night_log.text


def test_a_piece_that_breaks_leaves_the_others_to_the_night_pass(
    monkeypatch: pytest.MonkeyPatch, night_log: pytest.LogCaptureFixture
) -> None:
    world, (first, second) = _two_due(monkeypatch)
    real = final_orders.lock_piece

    def breaks(session: Any, draft_id: UUID) -> Any:
        if draft_id == first:
            raise RuntimeError("broken")
        return real(session, draft_id)

    monkeypatch.setattr(final_orders, "lock_piece", breaks)
    assert _night(world) == 1
    assert (_lane(world, first), _lane(world, second)) == ("nightly", "immediate")
    assert f"draft_id={first} error_type=RuntimeError at=final_review.py:" in night_log.text


def test_a_retry_that_breaks_leaves_the_others_and_the_next_business(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def failed(world: World, draft: UUID) -> None:
        _job(world, draft, "failed")
        _run(
            world,
            "UPDATE content_drafts SET status='approved', approved_revision=revision WHERE id=:d",
            d=draft,
        )
        _set_block(world, _assets(world, draft)[0], status="failed", final_origin="approval")

    world, pieces = _two_due(monkeypatch)
    for piece in pieces:
        failed(world, piece)
    following, draft, variant = _piece(monkeypatch)
    _approve(following, draft, variant)
    failed(following, draft)
    asked: list[UUID] = []

    def retry(*, draft_id: UUID, **_: Any) -> str:
        asked.append(draft_id)
        if len(asked) == 1:
            raise RuntimeError("broken")
        return "created"

    monkeypatch.setattr(final_retries, "retry_final_asset", retry)
    assert nightly_maintenance((world["tenant"], following["tenant"])) == 2
    assert asked == [*pieces, draft]


@pytest.mark.parametrize("moved", ["not_before='2999-01-01'", "status='cancelled'"])
def test_a_job_changed_after_the_night_pass_listed_it_is_left_alone(
    monkeypatch: pytest.MonkeyPatch, night_log: pytest.LogCaptureFixture, moved: str
) -> None:
    world, (first, second) = _two_due(monkeypatch)
    real = final_orders.lock_piece
    before = _block(world, first)

    def late(session: Any, draft_id: UUID) -> Any:
        if draft_id == first:  # listed already, not locked yet
            with tenant_session(world["tenant"], independent=True) as other:
                other.execute(
                    text(f"UPDATE creative_jobs SET {moved} WHERE id=:j"),
                    {"j": _job_ids(world, first)[0]},
                )
        return real(session, draft_id)

    monkeypatch.setattr(final_orders, "lock_piece", late)
    assert _night(world) == 1
    assert (_lane(world, first), _lane(world, second)) == ("nightly", "immediate")
    assert _block(world, first) == before
    # the change was made and nothing broke: the pass left the job by its own condition
    assert "creative.night." not in night_log.text
    assert _rows(
        world["tenant"],
        f"SELECT count(*) FROM creative_jobs WHERE id=:d AND {moved}",
        d=_job_ids(world, first)[0],
    ) == [(1,)]


def _two_dates(world: World, draft: UUID) -> list[UUID]:
    """The piece scheduled twice; the dates' ids in the order «Aprobar» locks them."""
    tenant = world["tenant"]
    brand, user, connection = _provision(tenant, "t-survives")
    ids = sorted((uuid4(), uuid4()))
    with tenant_session(tenant) as session:
        session.add_all(
            [
                CalendarEvent(
                    id=event_id,
                    tenant_id=tenant,
                    brand_id=brand,
                    post_id=draft,
                    connection_id=connection,
                    scheduled_at=datetime.now(UTC) + timedelta(days=days),
                    scheduled_tz="America/Caracas",
                    status="scheduled",
                    created_by_user_id=user,
                )
                for days, event_id in enumerate(ids, start=2)
            ]
        )
    return ids


@pytest.mark.parametrize("change", ["approve", "edit"])
def test_moving_one_of_two_dates_does_not_block_a_change(
    monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    world, draft, variant = _stuck(monkeypatch, _queued, approved=change == "edit")
    first, second = _two_dates(world, draft)
    with ThreadPoolExecutor(1) as pool:
        with tenant_unit_of_work(world["tenant"]) as session:
            session.execute(
                text("SELECT 1 FROM calendar_events WHERE id=:e FOR UPDATE"), {"e": first}
            )  # «Aprobar» or a new text, on its way through the dates
            moving = pool.submit(
                PostgresPlannerRepository().reschedule,
                tenant_id=world["tenant"],
                event_id=second,
                expected_revision=1,
                scheduled_at=datetime.now(UTC) + timedelta(days=5),
                scheduled_tz="America/Caracas",
                connection_id=_connection(world, second),
            )
            time.sleep(1.5)
            if change == "approve":
                _approve(world, draft, variant)
            else:
                _edit(world, variant)
        assert moving.result(timeout=20) is not None


def _connection(world: World, event_id: UUID) -> UUID:
    return _rows(
        world["tenant"], "SELECT connection_id FROM calendar_events WHERE id=:d", d=event_id
    )[0][0]


def test_the_run_of_an_earlier_attempt_leaves_the_new_one_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    _job(world, draft, "failed", vendor_task_id="task", last_error="failed")
    _step(world, draft, error="failed")
    asset = _assets(world, draft)[0]
    _set_block(world, asset, status="rendering", rendering_at=time.time())
    _pass(world, monkeypatch, failure="no salio")
    world["content"].retry_final(tenant_id=world["tenant"], draft_id=draft)
    executor, job, _ = _claim(world, draft)  # attempt 1
    _set_block(world, asset, status="rendering", rendering_at=time.time())
    _edit(world, variant)
    _run(  # only attempt 0's run is looked at again
        world,
        "UPDATE creative_pipeline_runs SET prepared_version=dirty_version WHERE draft_id=:d",
        d=draft,
    )
    _dirty(world, draft)
    before = (_block(world, draft), _used(world))
    assert _pass(world, monkeypatch).made == []
    assert (_block(world, draft), _used(world)) == before
    executor._validate_reservation(job)  # noqa: SLF001


# -- reading a piece that waits for no final -------------------------------------------------


def _queries(read: Callable[[], object]) -> int:
    seen: list[str] = []

    def count(conn: Any, cursor: Any, statement: str, *_: Any) -> None:
        seen.append(statement)

    event.listen(Engine, "before_cursor_execute", count)
    try:
        read()
    finally:
        event.remove(Engine, "before_cursor_execute", count)
    return len(seen)


@pytest.mark.parametrize("approved", [False, True], ids=["waiting_approval", "final_made"])
def test_a_piece_with_no_final_waiting_is_read_as_before(
    monkeypatch: pytest.MonkeyPatch, approved: bool
) -> None:
    world, draft, variant = _piece(monkeypatch)
    content, tenant = world["content"], world["tenant"]
    if approved:
        _approve(world, draft, variant)
        _set_block(world, _assets(world, draft)[0], status="final_ready")

    def read() -> None:
        content.get_draft(tenant_id=tenant, draft_id=draft)
        content.video_drafts_state(tenant_id=tenant, draft_id=draft)

    read()  # whatever is cached once
    now = _queries(read)
    monkeypatch.setattr(content, "_shown_blocks", lambda *_: {})  # as before m-25418467
    assert now == _queries(read) > 0
