"""m-25434896: no final is asked of the vendor for a video that will never be completed,
and what was cancelled for that is ordered again once the video is fixed."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Event
from time import sleep
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_shared.db.creative_worker import creative_worker_session
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api.creative import final_retries, final_review, job_queue, unfinishable
from qualify_api.creative.clip_ai_parts import ClipAiPartsRefused
from qualify_api.creative.clip_approved_edit import ClipApprovedEdit
from qualify_api.creative.clip_copy import CopyRefusal
from qualify_api.creative.creations import VIDEO_INCOMPLETE
from qualify_api.creative.draft_mode import FINAL_LOST, closed_video_text
from qualify_api.creative.failed_final_discard import discard_failed_final
from qualify_api.creative.parts import PartChanges, cancel_unsent_finals
from qualify_api.creative.pipeline import PipelineStore
from qualify_api.creative.worker.pipeline import PipelineExecutor

from . import test_creative_part_final_db as byparts
from .test_charge_again_db import _assets, _final_fails, _job, _mixed_clip, _set_job, _spend
from .test_unfinishable_db import (
    _DEAD,
    _dies,
    _job_is,
    _ledger,
    _set_block,
    _settle,
    _used,
    assemble_at_the_sources_size,
    assembly_files,
    no_normalize_jobs,
    parts_world,
)

pytestmark = pytest.mark.db

__all__ = [  # fixtures used by name
    "assemble_at_the_sources_size",
    "assembly_files",
    "no_normalize_jobs",
    "parts_world",
]

_TOTAL = sum(byparts.SECONDS)


def _jobs(tenant: UUID, draft: UUID) -> list[tuple[str, int, str | None]]:
    with tenant_session(tenant) as session:
        return [
            tuple(row)
            for row in session.execute(
                text(
                    "SELECT status, final_attempt, last_error FROM creative_jobs "
                    "WHERE kind = 'final' AND draft_id = :d ORDER BY revision, final_attempt"
                ),
                {"d": draft},
            )
        ]


def _block(tenant: UUID, draft: UUID) -> dict[str, Any]:
    with tenant_session(tenant) as session:
        return session.execute(
            text(
                "SELECT params->'draft' FROM image_assets WHERE draft_id = :d AND params ? 'draft'"
            ),
            {"d": draft},
        ).scalar_one()


def _queued_parts(world: Any, how: str = "lost") -> int:
    """Approved, every final queued and none sent, and the first part's can never be made.
    The seconds left before approving."""
    service, _, _, tenant, brand, _, _, ids = world
    left = byparts._seconds_left(brand, tenant)
    byparts._approve(world)
    _dies(service, tenant, ids[0], how)
    return left


_CANCELLED = [("cancelled", 0, VIDEO_INCOMPLETE)]


@pytest.mark.parametrize("how", sorted(_DEAD))
def test_closing_cancels_the_queued_finals_and_asks_nothing_db(parts_world, how: str) -> None:  # noqa: ANN001
    service, _, media, tenant, brand, _, parent, ids = parts_world
    left = _queued_parts(parts_world, how)
    spend = _spend(tenant)

    assert _settle(service, tenant, parent) == len(ids)
    assert [_jobs(tenant, i) for i in ids[1:]] == [_CANCELLED, _CANCELLED]
    assert byparts._seconds_left(brand, tenant) == left
    closed = _ledger(tenant, ids)
    byparts._worker_pass(service, tenant)
    byparts._worker_pass(service, tenant)
    assert media.finals == [] and _spend(tenant) == spend
    assert _settle(service, tenant, parent) == 0 and _ledger(tenant, ids) == closed
    # the reason on screen is still the failed part's, never «se canceló»
    assert service.closed_final(tenant_id=tenant, draft_id=parent) == closed_video_text(
        _DEAD[how][1], seconds=_TOTAL
    )
    # a tap asks nothing either
    service.retry_final(tenant_id=tenant, draft_id=parent)
    for part in ids[1:]:
        service.retry_final(tenant_id=tenant, draft_id=part)
    assert [_jobs(tenant, i) for i in ids[1:]] == [_CANCELLED, _CANCELLED]
    assert byparts._seconds_left(brand, tenant) == left


def test_a_final_already_sent_is_left_and_gives_back_when_it_ends_db(parts_world) -> None:  # noqa: ANN001
    service, _, _, tenant, brand, _, parent, ids = parts_world
    left = byparts._seconds_left(brand, tenant)
    byparts._approve(parts_world)
    _set_job(tenant, ids[2], "submitted", "cgt-sent")
    _dies(service, tenant, ids[0], "lost")

    assert _settle(service, tenant, parent) == 2
    assert _jobs(tenant, ids[1]) == _CANCELLED
    assert _jobs(tenant, ids[2])[0][0] == "submitted"
    assert byparts._seconds_left(brand, tenant) == left - byparts.SECONDS[2]
    with tenant_session(tenant) as session:  # the worker takes it from where it was sent
        session.execute(
            text("UPDATE creative_jobs SET status='succeeded' WHERE kind='final' AND draft_id=:d"),
            {"d": ids[2]},
        )
    byparts._worker_pass(service, tenant)
    assert _settle(service, tenant, parent) == 1
    assert byparts._seconds_left(brand, tenant) == left


def test_a_final_in_doubt_counts_as_sent_db(parts_world) -> None:  # noqa: ANN001
    service, _, _, tenant, _, _, parent, ids = parts_world
    byparts._approve(parts_world)
    (asset,) = _assets(tenant, ids[1])
    with tenant_session(tenant) as session:
        session.execute(
            text(
                "INSERT INTO creative_pipeline_steps (tenant_id, draft_id, revision, phase, "
                "step, job_id, request, error) SELECT tenant_id, draft_id, revision, :p, 0, id, "
                "'{}', 'submitting' FROM creative_jobs WHERE kind = 'final' AND draft_id = :d"
            ),
            {"d": ids[1], "p": f"final:{asset}"},
        )
    _dies(service, tenant, ids[0], "lost")
    _settle(service, tenant, parent)
    assert _jobs(tenant, ids[1])[0][0] == "queued"


def _fix_and_approve(world: Any) -> None:
    """The dead part made again, the video joined and approved."""
    service, parts, _, tenant, _, user, parent, ids = world
    parts.regenerate_part(
        tenant_id=tenant,
        parent_id=parent,
        part_index=1,
        changes=PartChanges(description="Manos que sirven papas fritas."),
        user_id=user,
    )
    service.run_generation(tenant_id=tenant, draft_id=ids[0])
    byparts._worker_pass(service, tenant)  # the joined preview
    byparts._approve(world)


def _restore_and_approve(world: Any) -> None:
    service, _, _, tenant, _, user, parent, ids = world
    _set_block(service, tenant, ids[0], {"status": "failed", "error": "no salió", FINAL_LOST: None})
    discard_failed_final(
        tenant_id=tenant, draft_id=parent, user_id=user, reason="no", service=service
    )
    version = service.repository.get_draft(tenant_id=tenant, draft_id=parent).active_version_id
    service.restore_version(tenant_id=tenant, draft_id=parent, version_id=version)
    byparts._worker_pass(service, tenant)  # joined again
    byparts._approve(world)


@pytest.mark.parametrize("path", [_fix_and_approve, _restore_and_approve])
def test_what_was_cancelled_is_ordered_again_charged_once_and_completes_db(
    parts_world,  # noqa: ANN001
    path: Any,
) -> None:
    service, _, media, tenant, brand, _, parent, ids = parts_world
    left = _queued_parts(parts_world, "blocked")
    assert _settle(service, tenant, parent) == len(ids)

    path(parts_world)
    assert byparts._seconds_left(brand, tenant) == left - _TOTAL
    assert _settle(service, tenant, parent) == 0  # nothing closes it again
    assert [_jobs(tenant, i)[-1][:2] for i in ids[1:]] == [("queued", 1), ("queued", 1)]
    byparts._finals_and_join(parts_world)
    byparts._approve(parts_world)  # twice charges nothing
    assert sorted(media.finals) == sorted(ids)
    assert byparts._join_row(tenant, parent).params["draft"]["status"] == "final_ready"
    assert byparts._seconds_left(brand, tenant) == left - _TOTAL


def test_a_second_failure_gives_back_again_db(parts_world) -> None:  # noqa: ANN001
    service, _, _, tenant, brand, _, parent, ids = parts_world
    left = _queued_parts(parts_world, "blocked")
    _settle(service, tenant, parent)
    _fix_and_approve(parts_world)
    _dies(service, tenant, ids[1], "lost")
    assert _settle(service, tenant, parent) == len(ids)
    assert byparts._seconds_left(brand, tenant) == left
    assert _jobs(tenant, ids[2])[-1] == ("cancelled", 1, VIDEO_INCOMPLETE)


def test_a_cancelled_unsent_try_uses_up_no_retry_db(parts_world) -> None:  # noqa: ANN001
    service, _, _, tenant, _, _, parent, ids = parts_world
    _queued_parts(parts_world, "blocked")
    _settle(service, tenant, parent)
    with tenant_session(tenant) as session:
        job = dict(
            session.execute(
                text("SELECT * FROM creative_jobs WHERE kind = 'final' AND draft_id = :d"),
                {"d": ids[1]},
            )
            .mappings()
            .one()
        )
        assert final_retries._cancelled_unsent(session, job) == 1


def _transient_failure(service: Any, tenant: UUID, draft: UUID) -> None:
    """A final the vendor failed, that the night may ask again."""
    with tenant_session(tenant) as session:
        session.execute(
            text(
                "UPDATE creative_jobs SET status='failed', finished_at=now(), "
                "vendor_task_id='cgt-x', last_error='failed' WHERE kind='final' AND draft_id=:d"
            ),
            {"d": draft},
        )
    _set_block(service, tenant, draft, {"status": "failed", "final_transient_failure": True})


@pytest.mark.parametrize(("dead", "outcome"), [(True, "blocked"), (False, "created")])
def test_the_night_asks_nothing_for_a_video_by_parts_that_is_dead_db(
    parts_world,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    dead: bool,
    outcome: str,
) -> None:
    service, _, _, tenant, _, _, _, ids = parts_world
    monkeypatch.setattr(final_retries, "automatic_retry_window", lambda *_a, **_k: True)
    byparts._approve(parts_world)
    _transient_failure(service, tenant, ids[1])
    if dead:
        _dies(service, tenant, ids[0], "lost")
    (asset,) = _assets(tenant, ids[1])
    said = final_retries.retry_final_asset(
        tenant_id=tenant, draft_id=ids[1], asset_id=asset, automatic=True
    )
    assert said == outcome
    assert len(_jobs(tenant, ids[1])) == (1 if dead else 2)


def _claim(tenant: UUID, draft: UUID) -> Any:
    job = _job(tenant, draft)
    with creative_worker_session() as session:
        return job_queue.claim_job(
            session,
            job_id=job.id,
            vendor_model=_vendor(tenant, draft),
            size=10_000,
            worker_id=f"test-{uuid4()}",
            lease=timedelta(minutes=5),
            now=datetime.now(UTC),
        )


def _vendor(tenant: UUID, draft: UUID) -> str:
    with tenant_session(tenant) as session:
        return session.execute(
            text("SELECT vendor_model FROM creative_jobs WHERE kind='final' AND draft_id=:d"),
            {"d": draft},
        ).scalar_one()


def _due(tenant: UUID, draft: UUID) -> None:
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE creative_jobs SET not_before=now() WHERE kind='final' AND draft_id=:d"),
            {"d": draft},
        )


@pytest.mark.parametrize("first", ["send", "close"])
def test_closing_against_a_claim_to_send_db(
    parts_world,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    first: str,
) -> None:
    service, _, _, tenant, brand, _, parent, ids = parts_world
    left = _queued_parts(parts_world)
    _due(tenant, ids[1])
    inside, go = Event(), Event()
    real = unfinishable._cancel_unsent

    def held(*args: Any) -> None:
        real(*args)
        inside.set()
        assert go.wait(timeout=30)

    with ThreadPoolExecutor(max_workers=2) as pool:
        if first == "send":
            assert pool.submit(_claim, tenant, ids[1]).result(timeout=30) is not None
            _settle(service, tenant, parent)
            assert _jobs(tenant, ids[1])[0][0] == "claimed"
            assert byparts._seconds_left(brand, tenant) == left - byparts.SECONDS[1]
        else:
            monkeypatch.setattr(unfinishable, "_cancel_unsent", held)
            closing = pool.submit(_settle, service, tenant, parent)
            assert inside.wait(timeout=30)
            assert pool.submit(_claim, tenant, ids[1]).result(timeout=30) is None
            go.set()
            closing.result(timeout=60)
            assert _claim(tenant, ids[1]) is None
            assert _jobs(tenant, ids[1]) == _CANCELLED
            assert byparts._seconds_left(brand, tenant) == left
    _job_is(tenant, ids[1], "failed", "failed")  # end it: it counts against the vendor's pool


@pytest.mark.parametrize("first", ["retry", "close"])
def test_closing_against_a_retry_at_once_db(
    parts_world,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    first: str,
) -> None:
    """The night's retry of a sibling part, with the close running over it."""
    service, _, _, tenant, brand, _, parent, ids = parts_world
    monkeypatch.setattr(final_retries, "automatic_retry_window", lambda *_a, **_k: True)
    left = _queued_parts(parts_world)
    _transient_failure(service, tenant, ids[1])
    (asset,) = _assets(tenant, ids[1])
    inside, go = Event(), Event()
    holds, name = (
        (final_retries, "_set_dead") if first == "retry" else (unfinishable, "_cancel_unsent")
    )
    real = getattr(holds, name)

    def held(*args: Any, **kwargs: Any) -> Any:
        answer = real(*args, **kwargs)
        inside.set()
        assert go.wait(timeout=30)
        return answer

    def retry() -> Any:
        return final_retries.retry_final_asset(
            tenant_id=tenant, draft_id=ids[1], asset_id=asset, automatic=True
        )

    def close() -> int:
        return _settle(service, tenant, parent)

    monkeypatch.setattr(holds, name, held)
    ahead, behind = (retry, close) if first == "retry" else (close, retry)
    with ThreadPoolExecutor(max_workers=2) as pool:
        one = pool.submit(ahead)
        assert inside.wait(timeout=30)
        other = pool.submit(behind)
        sleep(1)  # it meets the locks the first one holds
        go.set()
        one.result(timeout=60)
        other.result(timeout=60)
    monkeypatch.setattr(holds, name, real)
    close()  # the next pass, had it been skipped
    assert [len(_jobs(tenant, i)) for i in ids] == [1, 1, 1]
    assert _jobs(tenant, ids[2]) == _CANCELLED
    assert byparts._seconds_left(brand, tenant) == left


@pytest.mark.parametrize("status", ["cancelled", "claimed"])
def test_the_worker_checks_the_job_again_right_before_sending_db(
    parts_world,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    status: str,
) -> None:
    _, _, _, tenant, brand, _, _, ids = parts_world
    byparts._approve(parts_world)
    job = _job(tenant, ids[1])
    token = 0
    if status == "claimed":
        job = _set_job(tenant, ids[1], "claimed", None)
        with tenant_session(tenant) as session:
            token = session.execute(
                text("SELECT claim_token FROM creative_jobs WHERE id = :j"), {"j": job.id}
            ).scalar()
    else:
        with tenant_session(tenant) as session:
            assert cancel_unsent_finals(session, ids[1]) == 1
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
        draft_id=ids[1],
        kind="final",
        claim_token=token,
        deadline=None,
        vendor_priority=0,
    )
    if status == "cancelled":
        with pytest.raises(ValueError, match="no longer belongs"):
            executor.submit(claimed)
        assert sent == []
    else:
        try:
            executor.submit(claimed)
        except Exception:  # noqa: BLE001 — what follows the call is not this test's
            pass
        assert len(sent) == 1
        _job_is(tenant, ids[1], "failed", "failed")


def test_another_business_cancels_nothing_db(parts_world) -> None:  # noqa: ANN001
    _, _, _, tenant, _, _, _, ids = parts_world
    byparts._approve(parts_world)
    with tenant_session(uuid4()) as session:
        assert cancel_unsent_finals(session, ids[1]) == 0
    assert _jobs(tenant, ids[1])[0][0] == "queued"


# -- a Clip with AI parts, a scene and an avatar -------------------------------------------------


def test_a_clip_closed_with_queued_finals_asks_nothing_db(monkeypatch: pytest.MonkeyPatch) -> None:
    world, clip, variant, children = _mixed_clip(monkeypatch)
    tenant, content, user = world["tenant"], world["content"], world["user"]
    content.approve(tenant_id=tenant, draft_id=clip, variant_id=variant, user_id=user)
    queued = children[1:3]  # the other part and the scene
    _dies(content, tenant, children[0], "blocked")

    assert _settle(content, tenant, clip) > 0
    assert [_jobs(tenant, c) for c in queued] == [_CANCELLED, _CANCELLED]
    assert _used(world) == 0
    words = content.clip_final_view(tenant_id=tenant, clip_id=clip)
    assert (words.state, words.cause) == ("expired", "stopped")


def test_a_clip_discarded_and_restored_orders_what_was_cancelled_once_db(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, clip, variant, children = _mixed_clip(monkeypatch)
    tenant, content, user = world["tenant"], world["content"], world["user"]
    content.approve(tenant_id=tenant, draft_id=clip, variant_id=variant, user_id=user)
    total = _used(world)
    queued = children[1:3]
    _dies(content, tenant, children[0], "lost")
    _settle(content, tenant, clip)
    assert [_jobs(tenant, c) for c in queued] == [_CANCELLED, _CANCELLED]
    assert _used(world) == 0

    _final_fails(tenant, children[0], "vendor_failed")  # a retry could still make it
    _set_block(content, tenant, children[0], {"error": "no salió", FINAL_LOST: None})
    discard_failed_final(
        tenant_id=tenant, draft_id=clip, user_id=user, reason="no", service=content
    )
    version = content.repository.get_draft(tenant_id=tenant, draft_id=clip).active_version_id
    content.restore_version(tenant_id=tenant, draft_id=clip, version_id=version)
    for _ in range(2):
        content.approve(tenant_id=tenant, draft_id=clip, variant_id=variant, user_id=user)
    assert _used(world) == total
    assert [_jobs(tenant, c)[-1][:2] for c in queued] == [("queued", 1), ("queued", 1)]
    assert _settle(content, tenant, clip) == 0


@pytest.mark.parametrize("how", ["uncertain", "cancelled"])
def test_old_previews_of_the_cancelled_parts_do_not_become_the_cause_db(
    parts_world,  # noqa: ANN001
    how: str,
) -> None:
    service, _, _, tenant, _, _, parent, ids = parts_world
    _queued_parts(parts_world, how)
    _settle(service, tenant, parent)
    words = service.closed_final(tenant_id=tenant, draft_id=parent)
    byparts._age(tenant, ids[1:])
    assert service.closed_final(tenant_id=tenant, draft_id=parent) == words
    assert words == closed_video_text(_DEAD[how][1], seconds=_TOTAL)


@pytest.mark.parametrize("how", ["uncertain", "cancelled"])
def test_old_previews_of_a_clips_cancelled_parts_do_not_become_the_cause_db(
    monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    world, clip, variant, children = _mixed_clip(monkeypatch)
    tenant, content, user = world["tenant"], world["content"], world["user"]
    content.approve(tenant_id=tenant, draft_id=clip, variant_id=variant, user_id=user)
    _dies(content, tenant, children[0], how)
    _settle(content, tenant, clip)
    words = content.clip_final_view(tenant_id=tenant, clip_id=clip)
    byparts._age(tenant, list(children[1:3]))
    said = content.clip_final_view(tenant_id=tenant, clip_id=clip)
    assert (said.cause, said.owner_text) == (words.cause, words.owner_text)
    assert said.cause == _DEAD[how][1]
    editor = ClipApprovedEdit(content)

    def not_ready(*_args: Any) -> None:  # this mixed Clip is refused earlier for its scene
        raise ClipAiPartsRefused(CopyRefusal.PART_FINAL_NOT_READY.value, "")

    monkeypatch.setattr(editor, "_plan", not_ready)
    with pytest.raises(ClipAiPartsRefused) as refused:
        editor._check(tenant, editor._load(tenant, clip))  # noqa: SLF001
    assert refused.value.code == "final_gone"


def test_alone_the_cancelled_parts_read_by_todays_rule_db(parts_world) -> None:  # noqa: ANN001
    service, _, _, tenant, _, _, parent, ids = parts_world
    _queued_parts(parts_world)
    _settle(service, tenant, parent)
    _set_block(service, tenant, ids[0], {"status": "part_final", "part_final_key": "k"})
    _set_block(service, tenant, ids[0], {"error": None, FINAL_LOST: None})
    byparts._age(tenant, ids[1:])
    assert service._dead_parts_final(tenant, parent)[0] == "expired"  # noqa: SLF001


def test_a_hundred_cancelled_videos_do_not_crowd_out_a_live_retry_db(
    parts_world,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _, _, tenant, _, _, _, ids = parts_world
    byparts._approve(parts_world)
    _transient_failure(service, tenant, ids[1])
    _set_block(service, tenant, ids[1], {"final_origin": "approval"})
    (live,) = _assets(tenant, ids[1])
    with tenant_session(tenant) as session:
        session.execute(text("UPDATE image_assets SET position = 1000 WHERE id = :a"), {"a": live})
        session.execute(
            text("""
            INSERT INTO image_assets
            SELECT (jsonb_populate_record(a, jsonb_build_object(
                'id', gen_random_uuid(), 'position', n, 'params', jsonb_set(
                    a.params, '{draft,final_unsent_incomplete}', 'true')))).*
            FROM image_assets a, generate_series(1, 100) n WHERE a.id = :a
            """),
            {"a": live},
        )
    asked: list[UUID] = []
    monkeypatch.setattr(
        final_retries, "retry_final_asset", lambda **kw: asked.append(kw["asset_id"]) or "created"
    )
    assert final_review._retry_failed(tenant, datetime.now(UTC)) == 1  # noqa: SLF001
    assert asked == [live]
