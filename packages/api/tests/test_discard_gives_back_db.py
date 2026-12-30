"""m-25434896 (PR 3) against Postgres: discarding a video whose final failed gives back the
seconds of ALL its parts, once — in either order with the worker's closing — and discarding,
restoring and approving again charges it whole, once. No vendor is called."""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api.creative.creations import VIDEO_INCOMPLETE, PostgresCreationsLedger
from qualify_api.creative.failed_final_discard import (
    FailedFinalNotDiscardable,
    discard_failed_final,
    discarded_seconds,
    failed_final_discardable,
)
from qualify_api.creative.fsm import InvalidTransition
from qualify_api.creative.pieces import final_failed_piece
from qualify_api.home import read_home_counts

from . import test_creative_part_final_db as byparts
from .test_charge_again_db import _final_fails, _spend
from .test_unfinishable_db import (
    _DEAD,
    _all_closed_once,
    _approved_mixed,
    _approved_parts,
    _at_once,
    _dies,
    _job_is,
    _jobs_done,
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


def _discard(service: Any, tenant: UUID, draft: UUID, user: UUID) -> int:
    return discard_failed_final(
        tenant_id=tenant, draft_id=draft, user_id=user, reason="test", service=service
    )


def _dead_part(world: tuple[Any, ...], how: str) -> int:
    """Approved and part 2's final can never be made; the seconds left before approving."""
    service, _, _, tenant, _, _, parent, ids = world
    left = _approved_parts(world, failing=1)
    _dies(service, tenant, ids[1], how)
    _jobs_done(tenant, parent)
    return left


def _fails_retryable(world: tuple[Any, ...]) -> int:
    """Part 2's final fails in a way «Intentar de nuevo» could still fix; the seconds left
    before approving."""
    _, _, media, tenant, brand, _, _, ids = world
    media.fail.add(ids[1])
    left = byparts._seconds_left(brand, tenant)
    byparts._approve(world)
    byparts._finals_and_join(world)
    media.fail.clear()
    _jobs_done(world[3], world[6])
    return left


@pytest.mark.parametrize("how", ["retryable", *sorted(_DEAD)])
def test_a_video_by_parts_thrown_out_gives_back_everything_once_db(
    parts_world,  # noqa: ANN001
    how: str,
) -> None:
    service, _, _, tenant, brand, user, parent, ids = parts_world
    if how == "retryable":
        left = _fails_retryable(parts_world)
    else:
        left = _dead_part(parts_world, how)
    assert failed_final_discardable(tenant_id=tenant, draft_ids=[parent]) == {parent}
    spend = _spend(tenant)

    assert _discard(service, tenant, parent, user) == _TOTAL
    assert byparts._seconds_left(brand, tenant) == left
    assert byparts._status(tenant, parent) == "rejected"
    _all_closed_once(tenant, ids)
    closed = _ledger(tenant, ids)
    with pytest.raises(FailedFinalNotDiscardable):
        _discard(service, tenant, parent, user)
    assert _settle(service, tenant, parent) == 0
    assert _ledger(tenant, ids) == closed and _spend(tenant) == spend


def test_closing_first_or_discarding_first_leave_the_same_balance_db(
    parts_world,  # noqa: ANN001
) -> None:
    service, _, _, tenant, brand, user, parent, ids = parts_world
    left = _dead_part(parts_world, "lost")
    assert _settle(service, tenant, parent) == len(ids)
    closed = _ledger(tenant, ids)
    # the discard says what the ledger gave back, whoever gave it
    assert _discard(service, tenant, parent, user) == _TOTAL
    assert byparts._seconds_left(brand, tenant) == left
    assert _ledger(tenant, ids) == closed
    assert discarded_seconds(tenant_id=tenant, draft_id=parent) == _TOTAL


def test_a_final_on_its_way_keeps_it_and_everything_comes_back_after_db(
    parts_world,  # noqa: ANN001
) -> None:
    service, _, _, tenant, brand, user, parent, ids = parts_world
    left = _dead_part(parts_world, "lost")
    _job_is(tenant, ids[2], "submitted")
    _set_block(service, tenant, ids[2], {"status": "rendering"})
    before = _ledger(tenant, ids)
    with pytest.raises(FailedFinalNotDiscardable):
        _discard(service, tenant, parent, user)
    assert _ledger(tenant, ids) == before

    _job_is(tenant, ids[2], "succeeded")
    _set_block(service, tenant, ids[2], {"status": "part_final"})
    assert _discard(service, tenant, parent, user) == _TOTAL
    assert byparts._seconds_left(brand, tenant) == left


def test_thrown_out_restored_and_approved_is_charged_whole_once_db(
    parts_world,  # noqa: ANN001
) -> None:
    service, _, _, tenant, brand, user, parent, ids = parts_world
    left = _fails_retryable(parts_world)
    _discard(service, tenant, parent, user)
    version = service.repository.get_draft(tenant_id=tenant, draft_id=parent).active_version_id

    service.restore_version(tenant_id=tenant, draft_id=parent, version_id=version)
    assert byparts._seconds_left(brand, tenant) == left  # restoring charges nothing
    byparts._finals_and_join(parts_world)
    byparts._approve(parts_world)
    byparts._approve(parts_world)  # twice
    assert byparts._seconds_left(brand, tenant) == left - _TOTAL
    byparts._finals_and_join(parts_world)
    assert byparts._join_row(tenant, parent).params["draft"]["status"] == "final_ready"
    assert byparts._seconds_left(brand, tenant) == left - _TOTAL


def test_two_discards_and_a_pass_at_once_give_back_once_db(parts_world) -> None:  # noqa: ANN001
    service, _, _, tenant, brand, user, parent, ids = parts_world
    left = _dead_part(parts_world, "lost")

    def discard() -> int:
        return _discard(service, tenant, parent, user)

    first, second, closed = _at_once(discard, discard, lambda: _settle(service, tenant, parent))
    said = [r for r in (first, second) if isinstance(r, int)]
    assert said == [_TOTAL], (first, second)
    assert closed in (0, len(ids))
    _all_closed_once(tenant, ids)
    assert byparts._seconds_left(brand, tenant) == left


def test_a_discard_against_a_retry_and_an_approval_at_once_db(
    parts_world,  # noqa: ANN001
) -> None:
    service, _, _, tenant, brand, user, parent, ids = parts_world
    left = _fails_retryable(parts_world)

    discarded, retried, approved = _at_once(
        lambda: _discard(service, tenant, parent, user),
        lambda: service.retry_final(tenant_id=tenant, draft_id=parent),
        lambda: byparts._approve(parts_world),
    )
    assert not isinstance(approved, Exception) or isinstance(approved, InvalidTransition)
    if isinstance(discarded, int):
        assert discarded == _TOTAL
        assert byparts._status(tenant, parent) == "rejected"
        assert byparts._seconds_left(brand, tenant) == left
    else:  # the retry got there first: its final is on its way, nothing given back twice
        assert isinstance(discarded, FailedFinalNotDiscardable), discarded
        assert byparts._status(tenant, parent) == "approved"
        assert byparts._seconds_left(brand, tenant) <= left
    assert not isinstance(retried, Exception) or isinstance(retried, InvalidTransition)


def test_a_fault_in_the_middle_writes_nothing_db(
    parts_world,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _, _, tenant, brand, user, parent, ids = parts_world
    _dead_part(parts_world, "lost")
    before = _ledger(tenant, ids)
    real, calls = PostgresCreationsLedger.refund_final, []

    def twice(self: Any, **kw: Any) -> bool:
        calls.append(kw)
        if len(calls) > 1:
            raise RuntimeError("the database went away")
        return real(self, **kw)

    monkeypatch.setattr(PostgresCreationsLedger, "refund_final", twice)
    with pytest.raises(RuntimeError):
        _discard(service, tenant, parent, user)
    assert len(calls) == 2
    assert _ledger(tenant, ids) == before
    assert byparts._status(tenant, parent) == "approved"


def test_another_business_gets_nothing_back_db(parts_world) -> None:  # noqa: ANN001
    service, _, _, tenant, _, user, parent, ids = parts_world
    _dead_part(parts_world, "lost")
    before = _ledger(tenant, ids)
    with pytest.raises(FailedFinalNotDiscardable):
        _discard(service, uuid4(), parent, user)
    assert discarded_seconds(tenant_id=uuid4(), draft_id=parent) == 0
    assert _ledger(tenant, ids) == before


def test_a_video_whose_final_did_not_fail_is_left_as_today_db(parts_world) -> None:  # noqa: ANN001
    service, _, _, tenant, brand, user, parent, ids = parts_world
    _approved_parts(parts_world)
    byparts._worker_pass(service, tenant)  # joined
    _jobs_done(tenant, parent)
    before = _ledger(tenant, ids), byparts._seconds_left(brand, tenant)
    with pytest.raises(FailedFinalNotDiscardable):
        _discard(service, tenant, parent, user)
    assert (_ledger(tenant, ids), byparts._seconds_left(brand, tenant)) == before
    with tenant_session(tenant) as session:
        assert not session.scalar(
            text("SELECT 1 FROM creation_charges WHERE final_refund_reason = :r LIMIT 1"),
            {"r": VIDEO_INCOMPLETE},
        )


@pytest.mark.parametrize("how", sorted(_DEAD))
def test_a_clip_thrown_out_gives_back_parts_scene_and_avatar_once_db(
    monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    world, clip, children = _approved_mixed(monkeypatch)
    tenant, content, user = world["tenant"], world["content"], world["user"]
    total = _used(world)
    _dies(content, tenant, children[0], how)
    spend = _spend(tenant)

    assert _discard(content, tenant, clip, user) == total
    assert _used(world) == 0
    _all_closed_once(tenant, children)
    assert discarded_seconds(tenant_id=tenant, draft_id=clip) in (0, total)
    closed = _ledger(tenant, children)
    with pytest.raises(FailedFinalNotDiscardable):
        _discard(content, tenant, clip, user)
    assert _ledger(tenant, children) == closed and _spend(tenant) == spend


def test_inicio_its_list_and_the_card_see_a_video_by_parts_db(parts_world) -> None:  # noqa: ANN001
    service, _, _, tenant, _, user, parent, ids = parts_world

    def seen() -> tuple[int, int, int]:
        with tenant_session(tenant) as session:
            listed = session.scalars(
                text(f"SELECT id FROM content_drafts WHERE {final_failed_piece('content_drafts')}")
            ).all()
        offered = failed_final_discardable(tenant_id=tenant, draft_ids=[parent])
        return read_home_counts(tenant).finals_failed, len(listed), len(offered)

    _approved_parts(parts_world, failing=1)
    _jobs_done(tenant, parent)
    _set_block(service, tenant, ids[1], {"status": "rendering"})
    assert seen() == (0, 0, 0)  # nothing failed yet
    _set_block(service, tenant, ids[1], {"status": "failed"})
    _set_block(service, tenant, ids[2], {"status": "rendering"})
    assert seen() == (1, 1, 0)  # listed; a final on its way keeps it
    _set_block(service, tenant, ids[2], {"status": "part_final"})
    assert seen() == (1, 1, 1)
    with tenant_session(tenant) as session:  # a part the owner took out warns of nothing
        session.execute(
            text(
                "UPDATE content_drafts SET part_removed_at = now(), part_removed_by = :u "
                "WHERE id = :d"
            ),
            {"d": ids[1], "u": user},
        )
    assert seen() == (0, 0, 0)


def test_a_clip_thrown_out_restored_and_approved_is_charged_whole_once_db(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, clip, children = _approved_mixed(monkeypatch)
    tenant, content, user = world["tenant"], world["content"], world["user"]
    total = _used(world)
    _final_fails(tenant, children[0], "vendor_failed")  # a retry could still make it
    _set_block(content, tenant, children[0], {"status": "failed", "error": "no salió"})
    assert _discard(content, tenant, clip, user) == total
    assert _used(world) == 0
    version = content.repository.get_draft(tenant_id=tenant, draft_id=clip).active_version_id

    content.restore_version(tenant_id=tenant, draft_id=clip, version_id=version)
    assert _used(world) == 0
    (variant,) = content.repository.variants_for(tenant_id=tenant, draft_id=clip)
    for _ in range(2):
        content.approve(tenant_id=tenant, draft_id=clip, variant_id=variant.id, user_id=user)
    assert _used(world) == total
