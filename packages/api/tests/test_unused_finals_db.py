"""m-25460119: the queued finals of a part taken out, or of a discarded publication, are
withdrawn and their seconds given back."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Event
from time import sleep
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_creative.schemas import CopyPayload, VideoTextLayer
from qualify_shared.db.creative_worker import creative_worker_session
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api.creative import creations, job_queue, parts
from qualify_api.creative.clip_ai_part_actions import ClipAiPartActions
from qualify_api.creative.failed_final_discard import discarded_seconds
from qualify_api.creative.final_deadline import FinalNotUsed
from qualify_api.creative.final_retries import FINAL_WITHDRAWN
from qualify_api.creative.fsm import InvalidTransition
from qualify_api.creative.pipeline import PipelineStore
from qualify_api.creative.queue_visibility import cancel_queued
from qualify_api.creative.worker.pipeline import PipelineExecutor

from . import test_clip_mixed_db as mixed
from . import test_creative_part_final_db as byparts
from .test_approve_after_kept_version_db import _approve as _approve_piece
from .test_approve_after_kept_version_db import _edit as _edit_piece
from .test_approve_after_kept_version_db import _piece
from .test_charge_again_db import _job, _mixed_clip, _set_job
from .test_redo_approved_part_db import _Clip
from .test_unfinishable_db import (
    _used,
    assemble_at_the_sources_size,
    assembly_files,
    no_normalize_jobs,
    parts_world,
)
from .test_unsent_finals_db import _due, _jobs, _vendor

pytestmark = pytest.mark.db

__all__ = [  # fixtures used by name
    "assemble_at_the_sources_size",
    "assembly_files",
    "no_normalize_jobs",
    "parts_world",
]


class _BrokenMedia:
    """A media producer whose every call fails."""

    def __getattr__(self, name: str) -> Any:
        def fail(*_: Any, **__: Any) -> Any:
            raise RuntimeError("no assembly today")

        return fail


def _claim_due(tenant: UUID, job: Any, vendor: str, session: Any) -> Any:
    """A claim as the worker's of a final already due (`_due`)."""
    return job_queue.claim_job(
        session,
        job_id=job.id,
        vendor_model=vendor,
        size=10_000,
        worker_id=f"test-{uuid4()}",
        lease=timedelta(minutes=5),
        now=datetime.now(UTC) + timedelta(minutes=1),
    )


def _claim_now(tenant: UUID, draft: UUID) -> Any:
    job, vendor = _job(tenant, draft), _vendor(tenant, draft)
    with creative_worker_session() as session:
        return _claim_due(tenant, job, vendor, session)


def _edit_text(service: Any, tenant: UUID, draft: UUID, user: UUID) -> None:
    (variant,) = service.repository.variants_for(tenant_id=tenant, draft_id=draft)
    assert not service.edit_variant(
        tenant_id=tenant,
        variant_id=variant.id,
        copy=CopyPayload.model_validate({**variant.copy, "caption": "Otro texto"}),
        user_id=user,
    )


def _charged_seconds(tenant: UUID, draft: UUID) -> int:
    with tenant_session(tenant) as session:
        return session.execute(
            text("SELECT coalesce(sum(video_seconds), 0) FROM creation_charges WHERE draft_id=:d"),
            {"d": draft},
        ).scalar_one()


def _approve_as_said(content: Any, tenant: UUID, clip: UUID, user: UUID, world: Any) -> None:
    said = content.approval_videos(tenant_id=tenant, draft_id=clip)
    before = _used(world)
    (variant,) = content.repository.variants_for(tenant_id=tenant, draft_id=clip)
    for _ in range(2):
        content.approve(tenant_id=tenant, draft_id=clip, variant_id=variant.id, user_id=user)
    assert _used(world) - before == (0 if said is None else said[0])


def _returned_but(world: Any, kept: UUID) -> int:
    """The seconds the discard gives back beside `kept`'s: the other AI part's."""
    with tenant_session(world["tenant"]) as session:
        return session.execute(
            text(
                "SELECT coalesce(sum(video_seconds), 0) FROM creation_charges c "
                "JOIN content_drafts d ON d.id = c.draft_id "
                "WHERE d.parent_draft_id IS NOT NULL AND c.draft_id <> :k "
                "AND cardinality(c.final_refunded_assets) > 0"
            ),
            {"k": kept},
        ).scalar_one()


def _assembled_without(tenant: UUID, clip: UUID) -> None:
    """The Clip as its assembly leaves it: at the gate, its video recording the stretches of
    the recipe it was made with."""
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE content_drafts SET status = 'generated' WHERE id = :d"), {"d": clip}
        )
        session.execute(
            text("""
            UPDATE image_assets a SET params = jsonb_set(coalesce(a.params, '{}'), '{local}',
                jsonb_build_object('segments', b.media->'segments'))
            FROM content_drafts d JOIN content_briefs b ON b.id = d.brief_id
            WHERE d.id = :d AND a.draft_id = d.id AND a.media_type = 'video'
              AND a.version_id = d.active_version_id
            """),
            {"d": clip},
        )


def _plain_clip(monkeypatch: pytest.MonkeyPatch) -> tuple[dict[str, Any], UUID, Any]:
    """Two AI parts and an avatar (no scene), approved and back at the gate."""
    world = mixed._made(monkeypatch)
    _, variant = mixed._assembled(world)
    tenant, user, content = world["tenant"], world["user"], world["content"]
    clip = world["made"].clip_id
    content.approve(tenant_id=tenant, draft_id=clip, variant_id=variant.id, user_id=user)
    _edit_text(content, tenant, clip, user)
    return world, clip, world["made"].part_ids


def _without(world: dict[str, Any], part: UUID) -> Any:
    """«Editar video»: the part's stretch taken out."""
    tenant, content, clip = world["tenant"], world["content"], world["made"].clip_id
    record = content.repository.get_draft(tenant_id=tenant, draft_id=clip)
    brief = content.repository.get_brief(tenant_id=tenant, brief_id=record.brief_id)
    segments = [s for s in brief.media.segments if f"/{part}/" not in (s.key or "")]
    assert len(segments) == len(brief.media.segments) - 1
    return ClipAiPartActions(content).rearrange(
        tenant_id=tenant, user_id=world["user"], clip_id=clip, segments=segments
    )


def test_taking_a_part_out_withdraws_its_queued_final_db(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, _, (first, second) = _plain_clip(monkeypatch)
    tenant = world["tenant"]
    assert _jobs(tenant, second)[0][0] == "queued"
    used = _used(world)
    saved = _without(world, second)
    assert _jobs(tenant, second)[0][0] == "cancelled"
    assert _jobs(tenant, first)[0][0] == "queued"
    assert saved.seconds_back == used - _used(world) > 0  # what the ledger says


def test_discarding_a_clip_back_at_the_gate_withdraws_its_childrens_finals_db(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, clip, variant, children = _mixed_clip(monkeypatch)
    tenant, user, content = world["tenant"], world["user"], world["content"]
    content.approve(tenant_id=tenant, draft_id=clip, variant_id=variant, user_id=user)
    _edit_text(content, tenant, clip, user)
    used = _used(world)
    content.reject(tenant_id=tenant, draft_id=clip, reason="no", user_id=user)
    assert [_jobs(tenant, c)[0][0] for c in children[:3]] == ["cancelled"] * 3
    # the avatar has no 1080p to take back
    assert _jobs(tenant, children[3]) == []
    avatar = _charged_seconds(tenant, children[3])
    assert _used(world) == avatar
    assert discarded_seconds(tenant_id=tenant, draft_id=clip) == (used - avatar, 0)

    version = content.repository.get_draft(tenant_id=tenant, draft_id=clip).active_version_id
    content.restore_version(tenant_id=tenant, draft_id=clip, version_id=version)
    _approve_as_said(content, tenant, clip, user, world)
    assert _used(world) == used
    assert [_jobs(tenant, c)[-1][0] for c in children[:3]] == ["queued"] * 3


def test_discarding_a_video_by_parts_back_at_the_gate_withdraws_its_parts_db(
    parts_world,  # noqa: ANN001
) -> None:
    service, _, _, tenant, brand, user, parent, ids = parts_world
    left = byparts._seconds_left(brand, tenant)
    byparts._approve(parts_world)
    _edit_text(service, tenant, parent, user)
    service.reject(tenant_id=tenant, draft_id=parent, reason="no", user_id=user)
    assert [_jobs(tenant, i)[0][0] for i in ids] == ["cancelled"] * 3
    assert byparts._seconds_left(brand, tenant) == left
    assert discarded_seconds(tenant_id=tenant, draft_id=parent) == (sum(byparts.SECONDS), 0)

    version = service.repository.get_draft(tenant_id=tenant, draft_id=parent).active_version_id
    service.restore_version(tenant_id=tenant, draft_id=parent, version_id=version)
    byparts._worker_pass(service, tenant)  # joined again
    for _ in range(2):
        byparts._approve(parts_world)
    assert byparts._seconds_left(brand, tenant) == left - sum(byparts.SECONDS)
    assert [_jobs(tenant, i)[-1][0] for i in ids] == ["queued"] * 3


@pytest.mark.parametrize("how", ["cancelled", "assembly_fails"])
def test_the_part_back_in_the_video_is_asked_and_charged_once_db(
    monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    """The new version does not come out: the one with the part comes back."""
    world, clip, (_, second) = _plain_clip(monkeypatch)
    tenant, user, content = world["tenant"], world["user"], world["content"]
    total = _used(world)
    before = content.repository.get_draft(tenant_id=tenant, draft_id=clip).active_version_id
    _without(world, second)
    if how == "cancelled":
        assert cancel_queued(tenant_id=tenant, draft_id=clip)
    else:
        with monkeypatch.context() as patch:
            patch.setattr(content, "_media", _BrokenMedia())
            content.run_generation(tenant_id=tenant, draft_id=clip)
    record = content.repository.get_draft(tenant_id=tenant, draft_id=clip)
    assert (record.status, record.active_version_id) == ("generated", before)
    _approve_as_said(content, tenant, clip, user, world)
    assert _used(world) == total
    assert _jobs(tenant, second)[-1][0] == "queued"


def _last_job(tenant: UUID, draft: UUID) -> Any:
    with tenant_session(tenant) as session:
        return session.execute(
            text(
                "SELECT id, claim_token, vendor_model, final_attempt FROM creative_jobs "
                "WHERE draft_id = :d AND kind = 'final' "
                "ORDER BY revision DESC, final_attempt DESC LIMIT 1"
            ),
            {"d": draft},
        ).one()


def _submit(monkeypatch: pytest.MonkeyPatch, tenant: UUID, draft: UUID, brand: UUID) -> list[Any]:
    """The worker asking for the draft's claimed final; what reached the vendor."""
    job = _last_job(tenant, draft)
    token = job.claim_token
    sent: list[Any] = []
    adapter = SimpleNamespace(
        estimate_cost_usd=lambda *_a, **_k: 0,
        submit=lambda *a, **k: sent.append(a) or "cgt-new",
    )
    service = SimpleNamespace(_repo=SimpleNamespace(budget_state=lambda **_: None), _pricing=None)
    executor = PipelineExecutor(service, PipelineStore(), adapter, "seedance")
    row = {"error": None, "brand_id": brand}
    request = SimpleNamespace(__dataclass_fields__={})
    monkeypatch.setattr(
        executor, "_request", lambda _j: (row, request, SimpleNamespace(api_key="k"))
    )
    monkeypatch.setattr(executor, "_validate_reservation", lambda _j: None)
    monkeypatch.setattr(executor, "_stamp_started", lambda _j: None)
    monkeypatch.setattr("qualify_api.creative.worker.pipeline.replace", lambda value, **_: value)
    claimed = SimpleNamespace(
        job_id=job.id,
        tenant_id=tenant,
        draft_id=draft,
        kind="final",
        claim_token=token,
        deadline=None,
        vendor_priority=0,
    )
    try:
        executor.submit(claimed)
    except FinalNotUsed:
        assert sent == []
    except Exception:  # noqa: BLE001 — what follows the call is not this test's
        pass
    return sent


@pytest.mark.parametrize("change", ["taken_out", "discarded", "kept", "assembling"])
def test_the_worker_does_not_ask_for_a_final_the_video_no_longer_uses_db(
    monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    world, clip, (_, second) = _plain_clip(monkeypatch)
    tenant, user, content = world["tenant"], world["user"], world["content"]
    _set_job(tenant, second, "claimed", None)  # the worker has it: the edit leaves it
    used = _used(world)
    if change == "discarded":
        content.reject(tenant_id=tenant, draft_id=clip, reason="no", user_id=user)
    elif change != "kept":
        assert _without(world, second).seconds_back == 0
        _assembled_without(tenant, clip)
    if change == "assembling":
        with tenant_session(tenant) as session:
            session.execute(
                text("UPDATE content_drafts SET status='drafting' WHERE id=:d"), {"d": clip}
            )
    assert _jobs(tenant, second)[0][0] == "claimed"
    after = _used(world)

    sent = _submit(monkeypatch, tenant, second, world["brand"])

    if change in ("kept", "assembling"):
        assert len(sent) == 1 and _used(world) == after
        return
    assert sent == [] and _jobs(tenant, second) == [("cancelled", 0, FINAL_WITHDRAWN)]
    assert _used(world) == after - _charged_seconds(tenant, second)
    _submit(monkeypatch, tenant, second, world["brand"])  # asked again: given back once
    assert _used(world) == after - _charged_seconds(tenant, second)
    assert after <= used


@pytest.mark.parametrize("status", ["submitted", "succeeded", "failed"])
def test_a_final_already_asked_is_neither_cancelled_nor_given_back_db(
    monkeypatch: pytest.MonkeyPatch, status: str
) -> None:
    world, clip, (_, second) = _plain_clip(monkeypatch)
    tenant = world["tenant"]
    _set_job(tenant, second, status, "cgt-sent")
    used = _used(world)

    assert _without(world, second).seconds_back == 0
    world["content"].run_generation(tenant_id=tenant, draft_id=clip)
    world["content"].reject(tenant_id=tenant, draft_id=clip, reason="no", user_id=world["user"])

    assert _jobs(tenant, second)[0][0] == status
    assert _used(world) == used - _returned_but(world, second)


def test_a_discard_and_the_worker_s_claim_never_both_take_a_final_db(
    parts_world,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _, _, tenant, brand, user, parent, ids = parts_world
    byparts._approve(parts_world)
    _edit_text(service, tenant, parent, user)
    _due(tenant, ids[1])
    inside, go = Event(), Event()
    real = parts.withdraw_children_finals

    def held(*args: Any) -> int:
        back = real(*args)
        inside.set()
        assert go.wait(timeout=30)
        return back

    monkeypatch.setattr(parts, "withdraw_children_finals", held)
    with ThreadPoolExecutor(max_workers=2) as pool:
        discard = pool.submit(
            service.reject, tenant_id=tenant, draft_id=parent, reason="no", user_id=user
        )
        assert inside.wait(timeout=30)
        assert pool.submit(_claim_now, tenant, ids[1]).result(timeout=30) is None
        go.set()
        discard.result(timeout=60)
    assert _claim_now(tenant, ids[1]) is None
    assert [_jobs(tenant, i)[0][0] for i in ids] == ["cancelled"] * 3


def test_a_discard_that_fails_half_way_writes_nothing_db(
    parts_world,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _, _, tenant, brand, user, parent, ids = parts_world
    byparts._approve(parts_world)
    _edit_text(service, tenant, parent, user)
    left = byparts._seconds_left(brand, tenant)
    real, calls = creations.refund_final_in_session, []

    def second_fails(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("boom")
        return real(*args, **kwargs)

    monkeypatch.setattr(creations, "refund_final_in_session", second_fails)
    with pytest.raises(RuntimeError, match="boom"):
        service.reject(tenant_id=tenant, draft_id=parent, reason="no", user_id=user)
    assert [_jobs(tenant, i)[0][0] for i in ids] == ["queued"] * 3
    assert byparts._seconds_left(brand, tenant) == left
    assert service.repository.get_draft(tenant_id=tenant, draft_id=parent).status == "generated"


def test_another_business_withdraws_nothing_db(parts_world) -> None:  # noqa: ANN001
    _, _, _, tenant, _, _, _, ids = parts_world
    byparts._approve(parts_world)
    with tenant_session(uuid4()) as session:
        assert parts.withdraw_children_finals(session, list(ids), "discarded") == 0
    assert [_jobs(tenant, i)[0][0] for i in ids] == ["queued"] * 3


def _in_doubt(tenant: UUID, draft: UUID) -> None:
    """The draft's queued final was asked, and nobody knows how that ended."""
    with tenant_session(tenant) as session:
        written = session.execute(
            text("""
            INSERT INTO creative_pipeline_steps
                (tenant_id, draft_id, revision, phase, step, job_id, request, error)
            SELECT j.tenant_id, j.draft_id, j.revision, r.phase, 0, j.id, '{}', 'submitting'
            FROM creative_jobs j JOIN creative_pipeline_runs r
              ON r.draft_id = j.draft_id AND r.revision = j.revision AND r.phase LIKE 'final:%'
            WHERE j.kind = 'final' AND j.draft_id = :d
            """),
            {"d": draft},
        )
        assert written.rowcount == 1


def test_a_final_in_doubt_is_left_when_its_part_is_taken_out_db(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, clip, (_, second) = _plain_clip(monkeypatch)
    tenant, user, content = world["tenant"], world["user"], world["content"]
    _in_doubt(tenant, second)
    used, jobs = _used(world), _jobs(tenant, second)

    assert _without(world, second).seconds_back == 0
    assert (_jobs(tenant, second), _used(world)) == (jobs, used)

    assert cancel_queued(tenant_id=tenant, draft_id=clip)  # the version with it comes back
    _approve_as_said(content, tenant, clip, user, world)
    assert (_jobs(tenant, second), _used(world)) == (jobs, used)


def test_a_final_in_doubt_is_left_when_the_publication_is_discarded_db(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, clip, (first, second) = _plain_clip(monkeypatch)
    tenant, user, content = world["tenant"], world["user"], world["content"]
    _in_doubt(tenant, second)
    used, jobs, paid = _used(world), _jobs(tenant, second), _charged_seconds(tenant, second)

    content.reject(tenant_id=tenant, draft_id=clip, reason="no", user_id=user)
    assert _jobs(tenant, second) == jobs and _jobs(tenant, first)[0][0] == "cancelled"
    assert _used(world) == used - _charged_seconds(tenant, first)

    version = content.repository.get_draft(tenant_id=tenant, draft_id=clip).active_version_id
    content.restore_version(tenant_id=tenant, draft_id=clip, version_id=version)
    _approve_as_said(content, tenant, clip, user, world)
    assert (_jobs(tenant, second), _used(world)) == (jobs, used)
    assert _charged_seconds(tenant, second) == paid


def test_editing_only_the_text_touches_no_final_and_no_seconds_db(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, clip, variant, children = _mixed_clip(monkeypatch)
    tenant, user, content = world["tenant"], world["user"], world["content"]
    content.approve(tenant_id=tenant, draft_id=clip, variant_id=variant, user_id=user)
    used, jobs = _used(world), [_jobs(tenant, c) for c in children]
    _edit_text(content, tenant, clip, user)
    assert (_used(world), [_jobs(tenant, c) for c in children]) == (used, jobs)


def test_withdrawing_again_gives_nothing_more_back_db(parts_world) -> None:  # noqa: ANN001
    _, _, _, tenant, brand, _, _, ids = parts_world
    left = byparts._seconds_left(brand, tenant)
    byparts._approve(parts_world)
    for back in (sum(byparts.SECONDS), 0):
        with tenant_session(tenant) as session:
            assert parts.withdraw_children_finals(session, list(ids), "discarded") == back
    assert byparts._seconds_left(brand, tenant) == left


def test_a_discard_waits_for_a_claim_under_way_and_leaves_that_final_db(
    parts_world,  # noqa: ANN001
) -> None:
    service, _, _, tenant, brand, user, parent, ids = parts_world
    left = byparts._seconds_left(brand, tenant)
    byparts._approve(parts_world)
    _edit_text(service, tenant, parent, user)
    _due(tenant, ids[1])
    job, vendor = _job(tenant, ids[1]), _vendor(tenant, ids[1])
    inside, go = Event(), Event()

    def claim() -> Any:
        with creative_worker_session() as session:
            taken = _claim_due(tenant, job, vendor, session)
            inside.set()
            assert go.wait(timeout=30)
            return taken

    with ThreadPoolExecutor(max_workers=2) as pool:
        claiming = pool.submit(claim)
        assert inside.wait(timeout=30)
        discard = pool.submit(
            service.reject, tenant_id=tenant, draft_id=parent, reason="no", user_id=user
        )
        sleep(1)  # it meets the claim's lock
        assert not discard.done()
        go.set()
        assert claiming.result(timeout=30) is not None
        discard.result(timeout=60)
    assert [_jobs(tenant, i)[0][0] for i in ids] == ["cancelled", "claimed", "cancelled"]
    assert byparts._seconds_left(brand, tenant) == left - byparts.SECONDS[1]


def test_a_save_that_fails_half_way_writes_nothing_db(monkeypatch: pytest.MonkeyPatch) -> None:
    world, clip, (_, second) = _plain_clip(monkeypatch)
    tenant, content = world["tenant"], world["content"]
    used, jobs = _used(world), _jobs(tenant, second)
    before = content.repository.get_draft(tenant_id=tenant, draft_id=clip)
    real = parts.withdraw_children_finals

    def then_fails(*args: Any) -> int:
        assert real(*args) > 0
        raise RuntimeError("boom")

    monkeypatch.setattr(parts, "withdraw_children_finals", then_fails)
    with pytest.raises(RuntimeError, match="boom"):
        _without(world, second)
    after = content.repository.get_draft(tenant_id=tenant, draft_id=clip)
    assert (_jobs(tenant, second), _used(world)) == (jobs, used)
    assert (after.status, after.brief_id, after.revision) == (
        before.status,
        before.brief_id,
        before.revision,
    )


def _claim_last(tenant: UUID, draft: UUID) -> None:
    _due(tenant, draft)
    job = _last_job(tenant, draft)
    with creative_worker_session() as session:
        assert _claim_due(tenant, job, job.vendor_model, session) is not None


def _fail_last(content: Any, tenant: UUID, draft: UUID) -> None:
    """The vendor failed the draft's last final: a try used."""
    job = _last_job(tenant, draft)
    with tenant_session(tenant) as session:
        session.execute(
            text(
                "UPDATE creative_jobs SET status = 'failed', finished_at = now(), "
                "vendor_task_id = :t, last_error = 'failed' WHERE id = :j"
            ),
            {"j": job.id, "t": f"task-{job.id}"},
        )
    (video,) = content.repository.draft_videos_for(tenant_id=tenant, draft_id=draft)
    content.repository.set_video_draft(
        tenant_id=tenant, asset_id=video.id, changes={"status": "failed"}
    )


@pytest.mark.parametrize("withdrawn_by", ["the edit", "the worker"])
def test_a_withdrawn_final_uses_up_no_try_db(
    monkeypatch: pytest.MonkeyPatch, withdrawn_by: str
) -> None:
    """Withdrawn twice and approved again, a failed final still has its two retries."""
    world, clip, (_, second) = _plain_clip(monkeypatch)
    tenant, user, content = world["tenant"], world["user"], world["content"]
    for cycle in range(2):
        if cycle:  # back at «Por aprobar»
            _edit_text(content, tenant, clip, user)
        shown = content.repository.get_draft(tenant_id=tenant, draft_id=clip).active_version_id
        if withdrawn_by == "the edit":
            _without(world, second)
            assert cancel_queued(tenant_id=tenant, draft_id=clip)
        else:
            _claim_last(tenant, second)
            content.reject(tenant_id=tenant, draft_id=clip, reason="no", user_id=user)
            assert _submit(monkeypatch, tenant, second, world["brand"]) == []
            content.restore_version(tenant_id=tenant, draft_id=clip, version_id=shown)
        _approve_as_said(content, tenant, clip, user, world)
    assert [job[0] for job in _jobs(tenant, second)] == ["cancelled", "cancelled", "queued"]

    for tries in (2, 1, 0):
        _fail_last(content, tenant, second)
        asked = len(_jobs(tenant, second))
        try:
            content.retry_final(tenant_id=tenant, draft_id=second)
        except InvalidTransition:
            assert not tries
        assert len(_jobs(tenant, second)) == asked + bool(tries)
    attempts = [job[1] for job in _jobs(tenant, second)]
    assert len(set(attempts)) == len(attempts)  # no identity used twice


def test_the_version_before_a_text_change_keeps_its_queued_final_db(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nothing taken out: the same job waits, the worker asks for it, nothing is charged."""
    world = mixed._made(monkeypatch)
    _, variant = mixed._assembled(world)
    tenant, user, content = world["tenant"], world["user"], world["content"]
    clip, (_, second) = world["made"].clip_id, world["made"].part_ids
    content.approve(tenant_id=tenant, draft_id=clip, variant_id=variant.id, user_id=user)
    before = content.repository.get_draft(tenant_id=tenant, draft_id=clip).active_version_id
    queued, used = _last_job(tenant, second).id, _used(world)

    _edit_text(content, tenant, clip, user)  # back at «Por aprobar»
    record = content.repository.get_draft(tenant_id=tenant, draft_id=clip)
    segments = content.repository.get_brief(
        tenant_id=tenant, brief_id=record.brief_id
    ).media.segments
    # «Editar video»: a text over it, every block kept — a new version
    ClipAiPartActions(content).rearrange(
        tenant_id=tenant,
        user_id=user,
        clip_id=clip,
        segments=segments,
        text_layers=[VideoTextLayer(text="Hoy 2x1")],
    )
    content.run_generation(tenant_id=tenant, draft_id=clip)
    record = content.repository.get_draft(tenant_id=tenant, draft_id=clip)
    assert (record.status, record.active_version_id != before) == ("generated", True)
    content.restore_version(tenant_id=tenant, draft_id=clip, version_id=before)
    record = content.repository.get_draft(tenant_id=tenant, draft_id=clip)
    assert record.active_version_id == before
    assert (_last_job(tenant, second).id, _jobs(tenant, second)) == (
        queued,
        [("queued", 0, None)],
    )

    _claim_last(tenant, second)
    assert len(_submit(monkeypatch, tenant, second, world["brand"])) == 1
    assert _used(world) == used
    _approve_as_said(content, tenant, clip, user, world)
    assert _used(world) == used
    assert (_last_job(tenant, second).id, len(_jobs(tenant, second))) == (queued, 1)


def _retries_until_spent(content: Any, tenant: UUID, draft: UUID) -> int:
    """The draft's live final fails, and every new try after it: how many were ordered."""
    for tries in range(10):
        _fail_last(content, tenant, draft)
        asked = len(_jobs(tenant, draft))
        try:
            content.retry_final(tenant_id=tenant, draft_id=draft)
        except InvalidTransition:
            return tries
        if len(_jobs(tenant, draft)) == asked:
            return tries
    return 10


@pytest.mark.parametrize("changes", [0, 1, 3])
def test_a_piece_of_its_own_keeps_two_retries_after_text_changes_db(
    monkeypatch: pytest.MonkeyPatch, changes: int
) -> None:
    """A withdrawn final of a piece of its own shares its number with the next order."""
    world, draft, variant = _piece(monkeypatch)
    _approve_piece(world, draft, variant)
    for _ in range(changes):
        _edit_piece(world, variant)
        _approve_piece(world, draft, variant)
    assert len(_jobs(world["tenant"], draft)) == changes + 1
    assert _retries_until_spent(world["content"], world["tenant"], draft) == 2


@pytest.mark.parametrize("then", ["nothing", "withdrawn_again"])
def test_a_part_made_again_keeps_two_retries_db(monkeypatch: pytest.MonkeyPatch, then: str) -> None:
    """A final withdrawn before the part is made again, and others after."""
    clip = _Clip(monkeypatch)
    tenant, content, part = clip.tenant, clip.content, clip.part

    def discard_and_approve() -> None:
        clip.edit_text()
        content.reject(tenant_id=tenant, draft_id=clip.clip, reason="no", user_id=clip.user)
        clip.restore_version()
        clip.approve()

    discard_and_approve()
    clip.edit_text()
    clip.redo()  # retires the one queued
    clip.made_again()
    clip.approve()
    if then == "withdrawn_again":
        discard_and_approve()
    assert _jobs(tenant, part)[-1][0] == "queued"
    assert _retries_until_spent(content, tenant, part) == 2


def test_numbers_past_the_one_decided_give_no_extra_retry_db(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Five finals withdrawn in a row, the last by making the part again: its new final
    starts below the numbers they used."""
    clip = _Clip(monkeypatch)
    tenant, content, part = clip.tenant, clip.content, clip.part
    for _ in range(4):
        clip.edit_text()
        content.reject(tenant_id=tenant, draft_id=clip.clip, reason="no", user_id=clip.user)
        clip.restore_version()
        clip.approve()
    clip.edit_text()
    clip.redo()  # the fifth
    clip.made_again()
    clip.approve()
    assert [j[:2] for j in _jobs(tenant, part)[-2:]] == [("cancelled", 4), ("queued", 0)]
    assert _retries_until_spent(content, tenant, part) == 2
