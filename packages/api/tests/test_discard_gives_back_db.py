"""m-25434896 (PR 3) against Postgres: discarding a video whose final failed gives back the
seconds of ALL its parts, once — in either order with the worker's closing — and discarding,
restoring and approving again charges it whole, once. No vendor is called."""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api.creative import composition
from qualify_api.creative.creations import VIDEO_INCOMPLETE, PostgresCreationsLedger
from qualify_api.creative.failed_final_discard import (
    FailedFinalNotDiscardable,
    discard_failed_final,
    discarded_seconds,
    failed_final_discardable,
    made_of_parts,
)
from qualify_api.creative.final_orders import _release_expired
from qualify_api.creative.final_video import rejoin
from qualify_api.creative.fsm import InvalidTransition
from qualify_api.creative.part_request import PartsRequests
from qualify_api.creative.parts import DISCARDED_PARENT_TEXT, PartChangeRefused
from qualify_api.creative.pieces import final_failed_piece
from qualify_api.home import read_home_counts
from qualify_api.tenancy.models import TenantMember

from . import test_creative_part_final_db as byparts
from .test_cancel_keeps_version_db import _rows
from .test_charge_again_db import _assets, _final_fails, _spend
from .test_failed_final_discard_db import _charge_final, _listed, _user
from .test_home_summary_db import _plain_video_failed, _tenant_with_connection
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
    return _said(service, tenant, draft, user).now


def _said(service: Any, tenant: UUID, draft: UUID, user: UUID) -> tuple[int, int]:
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
    _final_fails(world[3], world[7][1], "vendor_failed")  # its job failed, not finished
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

    owed = left - byparts._seconds_left(brand, tenant)  # a failed part already came back
    assert _discard(service, tenant, parent, user) == owed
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
    # everything had come back: the discard gave nothing and says so
    assert _said(service, tenant, parent, user) == (0, _TOTAL)
    assert byparts._seconds_left(brand, tenant) == left
    assert _ledger(tenant, ids) == closed
    assert discarded_seconds(tenant_id=tenant, draft_id=parent) == (0, _TOTAL)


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
    owed = left - byparts._seconds_left(brand, tenant)
    assert _discard(service, tenant, parent, user) == owed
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
    assert len(said) == 1, (first, second)  # never two that both say they gave back
    assert said[0] in (0, _TOTAL - byparts.SECONDS[1])  # 0: the pass got there first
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
        assert discarded == _TOTAL - byparts.SECONDS[1]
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
    assert discarded_seconds(tenant_id=uuid4(), draft_id=parent) == (0, 0)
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
    _dies(content, tenant, children[0], how)
    spend = _spend(tenant)

    owed = _used(world)
    assert _discard(content, tenant, clip, user) == owed
    assert _used(world) == 0
    _all_closed_once(tenant, children)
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
    owed = _used(world)
    assert _discard(content, tenant, clip, user) == owed
    assert _used(world) == 0
    version = content.repository.get_draft(tenant_id=tenant, draft_id=clip).active_version_id

    content.restore_version(tenant_id=tenant, draft_id=clip, version_id=version)
    assert _used(world) == 0
    (variant,) = content.repository.variants_for(tenant_id=tenant, draft_id=clip)
    for _ in range(2):
        content.approve(tenant_id=tenant, draft_id=clip, variant_id=variant.id, user_id=user)
    assert _used(world) == total


def _panel(monkeypatch: pytest.MonkeyPatch, service: Any, tenant: UUID, piece: UUID, user: UUID):
    """The final-review panel as Inicio's notice opens it, over `service`."""
    from Qualify import creative_provider, final_review_provider

    for module in (composition, creative_provider, final_review_provider):
        monkeypatch.setattr(module, "production_content_service", lambda: service)
    panel, _ = final_review_provider.load_final_panel(tenant, piece, user, failed_only=True)
    return panel


def test_the_panel_offers_the_retry_of_a_video_by_parts_and_it_works_db(
    parts_world,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from Qualify import final_review_provider

    service, _, _, tenant, _, user, parent, ids = parts_world
    _fails_retryable(parts_world)
    with admin_session() as session:  # only the business's owner is offered the retry
        session.add(TenantMember(tenant_id=tenant, user_id=user, role="owner"))
    panel = _panel(monkeypatch, service, tenant, parent, user)
    assert (panel.state, panel.can_retry, panel.can_discard) == ("failed", True, True)
    assert panel.discard_gives_back  # the dialog says the seconds come back
    from Qualify import planner_provider

    (card,) = [
        post for post in planner_provider.load_gallery(tenant).posts if post.post_id == str(parent)
    ]
    assert card.can_discard_failed and card.discard_gives_back  # and in Piezas
    before = len(byparts._final_jobs(tenant, ids))

    assert final_review_provider.retry_review(tenant, parent)
    assert len(byparts._final_jobs(tenant, ids)) > before
    assert not _panel(monkeypatch, service, tenant, parent, user).can_retry


def test_the_panel_of_a_discarded_video_says_the_same_seconds_db(
    parts_world,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _, _, tenant, _, user, parent, _ = parts_world
    _fails_retryable(parts_world)
    said = _discard(service, tenant, parent, user)
    panel = _panel(monkeypatch, service, tenant, parent, user)
    assert panel.note == f"Publicación descartada. Te devolvimos {said} segundos."


def test_a_single_videos_panel_says_the_same_seconds_after_the_discard_db(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant, _ = _tenant_with_connection("single")
    _plain_video_failed(tenant)
    (piece,) = _listed(tenant)
    (asset,) = _assets(tenant, piece)
    _charge_final(tenant, piece)
    with tenant_session(tenant) as session:  # its failed final gave its 8 seconds back
        session.execute(
            text(
                "UPDATE creation_charges SET video_seconds = 8, final_refunded_at = now(), "
                "final_refunded_assets = ARRAY[CAST(:a AS uuid)] WHERE draft_id = :d"
            ),
            {"a": asset, "d": piece},
        )
    service = composition.production_content_service()
    said = _said(service, tenant, piece, _user(tenant))
    assert said == (0, 8)  # they came back with the failed final, not with the discard
    monkeypatch.setattr(composition, "production_content_service", lambda: service)
    assert discarded_seconds(tenant_id=tenant, draft_id=piece) == said
    assert made_of_parts(tenant_id=tenant, draft_ids=[piece]) == frozenset()
    panel = _panel(monkeypatch, service, tenant, piece, _user(tenant))
    assert panel.note == "Publicación descartada. Sus 8 segundos ya habían vuelto."


def _close(service: Any, tenant: UUID, parent: UUID, ids: Any, how: str = "lost") -> None:
    _dies(service, tenant, ids[1], how)
    _jobs_done(tenant, parent)
    _settle(service, tenant, parent)


def test_a_video_already_closed_says_its_seconds_had_come_back_db(
    parts_world,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _, _, tenant, brand, user, parent, ids = parts_world
    left = _approved_parts(parts_world, failing=1)
    _close(service, tenant, parent, ids)
    assert byparts._seconds_left(brand, tenant) == left

    assert _said(service, tenant, parent, user) == (0, _TOTAL)
    assert byparts._seconds_left(brand, tenant) == left
    panel = _panel(monkeypatch, service, tenant, parent, user)
    assert panel.note == f"Publicación descartada. Sus {_TOTAL} segundos ya habían vuelto."


def test_a_part_given_back_before_leaves_only_the_rest_to_say_db(
    parts_world,  # noqa: ANN001
) -> None:
    service, _, _, tenant, brand, user, parent, ids = parts_world
    left = _fails_retryable(parts_world)
    ((revision, assets),) = [(row[1], _assets(tenant, ids[1])) for row in _ledger(tenant, ids[1:2])]
    service.creations.refund_final(
        tenant_id=tenant,
        draft_id=ids[1],
        revision=revision,
        reason="vendor_failed",
        asset_ids=assets,
    )
    back = byparts.SECONDS[1]

    assert _said(service, tenant, parent, user) == (_TOTAL - back, 0)
    assert byparts._seconds_left(brand, tenant) == left
    assert discarded_seconds(tenant_id=tenant, draft_id=parent) == (_TOTAL - back, 0)


def test_a_video_never_charged_says_nothing_of_seconds_db(
    parts_world,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _, _, tenant, _, user, parent, ids = parts_world
    _dead_part(parts_world, "lost")
    monkeypatch.setattr(service, "_video_charges", lambda *_a, **_k: [])
    assert made_of_parts(tenant_id=tenant, draft_ids=[parent]) == {parent}
    assert _said(service, tenant, parent, user) == (0, 0)


def test_a_discarded_video_by_parts_is_only_to_watch_db(
    parts_world,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from Qualify import final_video_card_provider as card

    service, _, media, tenant, brand, user, parent, ids = parts_world
    _fails_retryable(parts_world)
    _discard(service, tenant, parent, user)
    monkeypatch.setattr(card, "production_content_service", lambda: service)

    def spent() -> tuple[Any, ...]:
        return (_ledger(tenant, ids), byparts._seconds_left(brand, tenant), len(media.finals))

    before = spent()
    read = card.read_card(tenant, parent)
    assert read is not None and read.state == "discarded"
    vm = read.vm
    assert vm.status_text == DISCARDED_PARENT_TEXT
    assert not (vm.approve_visible or vm.change_part_visible or vm.rejoin_visible)
    assert not (vm.recreate_visible or vm.create_visible)

    with pytest.raises(PartChangeRefused, match="Descartaste"):
        card.change_part(tenant, parent, 1, "otra cosa", user)
    with pytest.raises(PartChangeRefused, match="Descartaste"):
        PartsRequests(service).request_parts(tenant_id=tenant, parent_id=parent, user_id=user)
    assert not rejoin(tenant_id=tenant, parent_id=parent)
    assert spent() == before

    with tenant_session(tenant) as session:  # restored: the fence is gone
        session.execute(
            text("UPDATE content_drafts SET status = 'generated' WHERE id = :p"), {"p": parent}
        )
    assert rejoin(tenant_id=tenant, parent_id=parent)
    restored = card.read_card(tenant, parent)
    assert restored is not None and restored.state != "discarded"


def test_a_clip_with_a_hopeless_part_restored_and_approved_costs_nothing_db(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, clip, children = _approved_mixed(monkeypatch)
    tenant, content, user = world["tenant"], world["content"], world["user"]
    _dies(content, tenant, children[0], "lost")
    _discard(content, tenant, clip, user)
    version = content.repository.get_draft(tenant_id=tenant, draft_id=clip).active_version_id
    content.restore_version(tenant_id=tenant, draft_id=clip, version_id=version)
    (variant,) = content.repository.variants_for(tenant_id=tenant, draft_id=clip)

    def asked() -> list[Any]:
        return _rows(tenant, "SELECT draft_id, status FROM creative_jobs ORDER BY created_at")

    before = asked(), _ledger(tenant, children), _spend(tenant)
    content.approve(tenant_id=tenant, draft_id=clip, variant_id=variant.id, user_id=user)
    assert content.repository.get_draft(tenant_id=tenant, draft_id=clip).status == "approved"
    assert _used(world) == 0
    assert (asked(), _ledger(tenant, children), _spend(tenant)) == before
    view = content.clip_final_view(tenant_id=tenant, clip_id=clip)
    assert (view.state, view.can_retry) == ("expired", False)  # no part is handed over


def test_a_discard_against_a_restore_approval_and_a_retry_at_once_db(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, clip, children = _approved_mixed(monkeypatch)
    tenant, content, user = world["tenant"], world["content"], world["user"]
    total = _used(world)
    _final_fails(tenant, children[0], "vendor_failed")
    _set_block(content, tenant, children[0], {"status": "failed", "error": "no salió"})
    version = content.repository.get_draft(tenant_id=tenant, draft_id=clip).active_version_id
    (variant,) = content.repository.variants_for(tenant_id=tenant, draft_id=clip)

    def approve_again() -> None:
        content.restore_version(tenant_id=tenant, draft_id=clip, version_id=version)
        content.approve(tenant_id=tenant, draft_id=clip, variant_id=variant.id, user_id=user)

    _at_once(
        lambda: _discard(content, tenant, clip, user),
        approve_again,
        lambda: content.retry_final(tenant_id=tenant, draft_id=clip),
    )
    status = content.repository.get_draft(tenant_id=tenant, draft_id=clip).status
    used = _used(world)
    if status == "rejected":
        assert used == 0
    else:  # charged once: never twice over, never for free
        assert status == "approved" and 0 < used <= total, (status, used)


def test_a_discard_against_a_final_that_arrives_db(
    parts_world,  # noqa: ANN001
) -> None:
    service, _, _, tenant, brand, user, parent, ids = parts_world
    left = _fails_retryable(parts_world)
    service.retry_final(tenant_id=tenant, draft_id=parent)

    discarded, _ = _at_once(
        lambda: _discard(service, tenant, parent, user),
        lambda: byparts._worker_pass(service, tenant),
    )
    if isinstance(discarded, int):
        assert byparts._status(tenant, parent) == "rejected"
        assert byparts._seconds_left(brand, tenant) == left
    else:
        assert isinstance(discarded, FailedFinalNotDiscardable), discarded
        assert byparts._status(tenant, parent) == "approved"
        assert byparts._seconds_left(brand, tenant) == left - _TOTAL + byparts.SECONDS[1]


def test_a_discard_against_the_release_of_expired_previews_db(
    parts_world,  # noqa: ANN001
) -> None:
    service, _, _, tenant, brand, user, parent, ids = parts_world
    left = _fails_retryable(parts_world)
    _set_block(service, tenant, ids[1], {"created_at": 0})

    discarded, released = _at_once(
        lambda: _said(service, tenant, parent, user),
        lambda: _release_expired(service.repository, tenant_id=tenant, draft_id=parent),
    )
    assert released is None, released
    assert not isinstance(discarded, Exception), discarded
    assert byparts._status(tenant, parent) == "rejected"
    assert byparts._seconds_left(brand, tenant) == left  # each second came back once
    assert discarded.now in (_TOTAL, _TOTAL - byparts.SECONDS[1])
