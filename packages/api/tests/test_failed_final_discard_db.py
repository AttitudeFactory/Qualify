"""m-25406906: «Descartar» an approved piece whose video final failed — who can go, what the
discard writes, and the two races (a date, a final asked again) on two real connections."""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import timedelta
from uuid import UUID

import pytest
from qualify_shared.db.session import tenant_session, tenant_unit_of_work
from sqlalchemy import func, select, text

from qualify_api.creative import models as orm
from qualify_api.creative.clip_final import open_clip_final
from qualify_api.creative.failed_final_discard import (
    FailedFinalNotDiscardable,
    discard_failed_final,
    failed_final_discardable,
)
from qualify_api.creative.final_retries import retry_final_asset
from qualify_api.home import read_home_counts
from qualify_api.planner.models import CalendarEvent
from qualify_api.planner.repository import NewEvent, PostgresPlannerRepository
from qualify_api.planner.service import PostNotSchedulable
from qualify_api.tenancy.models import User

from .test_home_summary_db import (
    NOW,
    _assembly_failed,
    _clip,
    _new_version,
    _one_part_failed,
    _part,
    _piece,
    _plain_video_failed,
    _scene_failed,
    _tenant_with_connection,
    _two_parts_failed,
    _video_row,
)

pytestmark = pytest.mark.db


def _listed(tenant_id: UUID) -> list[UUID]:
    with tenant_session(tenant_id) as session:
        return list(session.scalars(select(orm.ContentDraft.id)))


def _can_go(tenant_id: UUID) -> frozenset[UUID]:
    return failed_final_discardable(tenant_id=tenant_id, draft_ids=_listed(tenant_id))


def _charge_final(tenant_id: UUID, draft_id: UUID) -> None:
    """What the Clip's approval charges for its part: without it no final is ever asked."""
    with tenant_session(tenant_id) as session:
        draft = session.get(orm.ContentDraft, draft_id)
        session.add(
            orm.CreationCharge(
                tenant_id=tenant_id,
                brand_id=draft.brand_id,
                draft_id=draft_id,
                revision=draft.revision,
                request_kind="clip",
                weight=0,
                monthly_quota=30,
                weights_version="t",
                pricing_table_version="t",
                period_month=NOW.date().replace(day=1),
                videos=1,
                videos_period_month=NOW.date().replace(day=1),
                videos_charged_at=NOW,
            )
        )


def _user(tenant_id: UUID) -> UUID:
    with tenant_session(tenant_id) as session:
        return session.scalars(select(User.id)).first()


def _discard(tenant_id: UUID, draft_id: UUID) -> None:
    discard_failed_final(
        tenant_id=tenant_id, draft_id=draft_id, user_id=_user(tenant_id), reason="test"
    )


def _snapshot(tenant_id: UUID) -> tuple[list, list, list, list]:
    """Everything a refused discard must leave as it was."""
    with tenant_session(tenant_id) as session:
        return (
            sorted((str(d.id), d.status) for d in session.scalars(select(orm.ContentDraft))),
            sorted((str(a.id), str(a.params)) for a in session.scalars(select(orm.ImageAsset))),
            sorted((str(e.id), e.status) for e in session.scalars(select(CalendarEvent))),
            [
                session.scalar(text("SELECT count(*) FROM creative_jobs")),
                session.scalar(select(func.count()).select_from(orm.CreationCharge)),
            ],
        )


def _event(tenant_id: UUID, connection_id: UUID, draft_id: UUID) -> NewEvent:
    with tenant_session(tenant_id) as session:
        brand_id = session.get(orm.ContentDraft, draft_id).brand_id
    return NewEvent(
        tenant_id=tenant_id,
        brand_id=brand_id,
        post_id=draft_id,
        connection_id=connection_id,
        scheduled_at=NOW + timedelta(days=1),
        scheduled_tz="UTC",
        created_by_user_id=_user(tenant_id),
    )


def _cancelled_video(tenant_id: UUID) -> None:
    _piece(tenant_id, {"status": "failed", "failure_reason": "cancelled"})


def _clip_part_in_doubt(tenant_id: UUID) -> None:
    clip = _clip(tenant_id)
    _piece(
        tenant_id,
        {"status": "failed", "failure_reason": "submission_uncertain"},
        parent_id=clip,
        part_index=1,
        media={"part": {}},
    )


@pytest.mark.parametrize(
    "make",
    [
        _assembly_failed,
        _one_part_failed,
        _two_parts_failed,
        _scene_failed,
        _plain_video_failed,
        _cancelled_video,
        _clip_part_in_doubt,
    ],
)
def test_what_inicio_counts_can_be_thrown_out_and_the_count_drops(
    make: Callable[[UUID], None],
) -> None:
    from Qualify.final_review_provider import failed_candidate_ids

    tenant_id, _conn = _tenant_with_connection("discard")
    make(tenant_id)
    (listed,) = failed_candidate_ids(tenant_id)
    assert _can_go(tenant_id) == {UUID(listed)}
    before = _snapshot(tenant_id)

    _discard(tenant_id, UUID(listed))

    after = _snapshot(tenant_id)
    assert (listed, "rejected") in after[0]
    assert after[1:] == before[1:]  # no video, date, job or charge touched
    assert read_home_counts(tenant_id, now=NOW).finals_failed == 0
    assert failed_candidate_ids(tenant_id) == ()
    with pytest.raises(FailedFinalNotDiscardable):  # a second tap changes nothing
        _discard(tenant_id, UUID(listed))
    assert _snapshot(tenant_id) == after


def _sibling(status: str) -> Callable[[UUID, UUID], None]:
    def add(tenant_id: UUID, clip_id: UUID) -> None:
        _part(tenant_id, clip_id, status, 2)

    return add


def _job(status: str) -> Callable[[UUID, UUID], None]:
    def add(tenant_id: UUID, clip_id: UUID) -> None:
        with tenant_session(tenant_id) as session:
            part = session.scalar(
                select(orm.ContentDraft.id).where(orm.ContentDraft.parent_draft_id == clip_id)
            )
            session.execute(
                text("""
                INSERT INTO creative_jobs
                    (tenant_id, draft_id, kind, revision, vendor_model, lane, status)
                VALUES (:t, :d, 'final', 1, 'test', 'immediate', :s)
            """),
                {"t": tenant_id, "d": part, "s": status},
            )

    return add


def _dated(status: str) -> Callable[[UUID, UUID], None]:
    def add(tenant_id: UUID, clip_id: UUID) -> None:
        with tenant_session(tenant_id) as session:
            connection_id = session.scalar(text("SELECT id FROM social_connections LIMIT 1"))
        PostgresPlannerRepository().add_many([_event(tenant_id, connection_id, clip_id)])
        with tenant_session(tenant_id) as session:
            session.execute(text("UPDATE calendar_events SET status = :s"), {"s": status})

    return add


@pytest.mark.parametrize(
    "hold",
    [
        _sibling("rendering"),
        _sibling("final_scheduled"),
        _sibling("draft"),  # never made or given back (an expired one not settled yet)
        _job("queued"),
        _dated("scheduled"),
        _dated("publishing"),
        _dated("published"),
    ],
    ids=[
        "rendering",
        "final_scheduled",
        "unsettled",
        "queued_job",
        "dated",
        "publishing",
        "published",
    ],
)
def test_a_date_or_an_unsettled_final_keeps_it(hold: Callable[[UUID, UUID], None]) -> None:
    tenant_id, _conn = _tenant_with_connection("held")
    clip = _clip(tenant_id)
    _part(tenant_id, clip, "failed")
    assert _can_go(tenant_id) == {clip}
    hold(tenant_id, clip)
    before = _snapshot(tenant_id)
    assert _can_go(tenant_id) == frozenset()
    with pytest.raises(FailedFinalNotDiscardable):
        _discard(tenant_id, clip)
    assert _snapshot(tenant_id) == before


@pytest.mark.parametrize(
    "block",
    [
        {"status": "failed", "failure_reason": "submission_uncertain"},
        {"status": "rendering"},
        {"status": "final_ready"},
    ],
    ids=["in_doubt", "preparing", "ready"],
)
def test_a_video_of_its_own_in_doubt_preparing_or_ready_stays(block: dict[str, str]) -> None:
    tenant_id, _conn = _tenant_with_connection("stays")
    draft_id, _brand = _piece(tenant_id, block)
    assert _can_go(tenant_id) == frozenset()
    with pytest.raises(FailedFinalNotDiscardable):
        _discard(tenant_id, draft_id)


def test_an_unapproved_piece_stays() -> None:
    tenant_id, _conn = _tenant_with_connection("unapproved")
    for status in ("generated", "rejected"):
        _piece(tenant_id, {"status": "failed"}, approval=status)
    assert _can_go(tenant_id) == frozenset()


def test_an_approved_piece_that_went_out_stays() -> None:
    """What went out stays `approved`: only the calendar says it was published."""
    tenant_id, _conn = _tenant_with_connection("published")
    draft_id, _brand = _piece(tenant_id, {"status": "failed"})
    _dated("published")(tenant_id, draft_id)
    before = _snapshot(tenant_id)
    assert _can_go(tenant_id) == frozenset()
    with pytest.raises(FailedFinalNotDiscardable):
        _discard(tenant_id, draft_id)
    assert _snapshot(tenant_id) == before


def test_a_date_that_failed_to_publish_does_not_hold_it() -> None:
    tenant_id, _conn = _tenant_with_connection("publish-failed")
    draft_id, _brand = _piece(tenant_id, {"status": "failed"})
    _dated("failed")(tenant_id, draft_id)
    assert _can_go(tenant_id) == {draft_id}


def test_a_failed_final_of_an_older_version_is_not_one() -> None:
    from Qualify.final_review_provider import failed_candidate_ids

    tenant_id, _conn = _tenant_with_connection("old-version")
    draft_id, _brand = _piece(tenant_id, {"status": "failed"})
    _new_version(tenant_id, draft_id, {"status": "final_ready"})
    assert read_home_counts(tenant_id, now=NOW).finals_failed == 0
    assert failed_candidate_ids(tenant_id) == ()
    assert _can_go(tenant_id) == frozenset()  # the card offers no «Descartar»
    with pytest.raises(FailedFinalNotDiscardable):
        _discard(tenant_id, draft_id)
    assert _status(tenant_id, draft_id) == "approved"


@pytest.mark.parametrize("legacy", [False, True], ids=["shown_version", "row_without_version"])
def test_a_failed_final_on_screen_is_one(legacy: bool) -> None:
    from Qualify.final_review_provider import failed_candidate_ids

    tenant_id, _conn = _tenant_with_connection("shown-version")
    draft_id, _brand = _piece(tenant_id, {"status": "final_ready"})
    if legacy:  # rows from before versions belong to whatever is shown
        _new_version(tenant_id, draft_id, {"status": "final_ready"})
        _video_row(tenant_id, draft_id, {"status": "failed"})
    else:
        _new_version(tenant_id, draft_id, {"status": "failed"})
    assert read_home_counts(tenant_id, now=NOW).finals_failed == 1
    assert failed_candidate_ids(tenant_id) == (str(draft_id),)
    assert _can_go(tenant_id) == {draft_id}


def test_another_business_cannot_see_or_discard_it() -> None:
    mine, _ = _tenant_with_connection("mine")
    other, _ = _tenant_with_connection("other")
    draft_id, _brand = _piece(other, {"status": "failed"})
    assert failed_final_discardable(tenant_id=mine, draft_ids=[draft_id]) == frozenset()
    with pytest.raises(FailedFinalNotDiscardable):
        discard_failed_final(tenant_id=mine, draft_id=draft_id, user_id=_user(mine), reason="test")
    assert _can_go(other) == {draft_id}


# -- the races: the other writer holds its transaction open while the owner confirms --


def _race(tenant_id: UUID, draft_id: UUID, write: Callable[[], None]) -> None:
    """`write` runs in its own transaction and stays uncommitted; the discard, on another
    connection, must wait for it and then refuse."""
    written, release = threading.Event(), threading.Event()
    failures: list[BaseException] = []

    def writer() -> None:
        try:
            with tenant_unit_of_work(tenant_id):
                write()
                written.set()
                release.wait(20)
        except BaseException as exc:  # noqa: BLE001 — asserted below
            failures.append(exc)
            written.set()

    outcome: list[BaseException | None] = []
    user_id = _user(tenant_id)

    def confirm() -> None:
        try:
            discard_failed_final(
                tenant_id=tenant_id, draft_id=draft_id, user_id=user_id, reason="test"
            )
            outcome.append(None)
        except BaseException as exc:  # noqa: BLE001 — asserted below
            outcome.append(exc)

    holder, confirmer = threading.Thread(target=writer), threading.Thread(target=confirm)
    holder.start()
    assert written.wait(20) and not failures, failures
    confirmer.start()
    confirmer.join(1.5)
    waited = confirmer.is_alive()
    release.set()
    holder.join(20)
    confirmer.join(20)
    assert not failures, failures
    assert waited, f"the discard did not wait: {outcome}"
    assert [type(o) for o in outcome] == [FailedFinalNotDiscardable], outcome


def _status(tenant_id: UUID, draft_id: UUID) -> str:
    with tenant_session(tenant_id) as session:
        return session.get(orm.ContentDraft, draft_id).status


def test_a_date_given_while_the_owner_confirms_wins() -> None:
    tenant_id, connection_id = _tenant_with_connection("race-date")
    draft_id, _brand = _piece(tenant_id, {"status": "failed"})
    event = _event(tenant_id, connection_id, draft_id)

    _race(tenant_id, draft_id, lambda: PostgresPlannerRepository().add_many([event]))

    assert _status(tenant_id, draft_id) == "approved"
    state = _snapshot(tenant_id)
    assert [status for _id, status in state[2]] == ["scheduled"]
    assert "'status': 'failed'" in state[1][0][1]


@pytest.mark.parametrize("of_a_clip", [False, True], ids=["video", "clip_part"])
def test_a_final_asked_again_while_the_owner_confirms_wins(of_a_clip: bool) -> None:
    tenant_id, _conn = _tenant_with_connection("race-retry")
    if of_a_clip:
        piece = _clip(tenant_id)
        retried = _part(tenant_id, piece, "failed")
        _charge_final(tenant_id, retried)
    else:
        piece = retried = _piece(tenant_id, {"status": "failed"})[0]
    with tenant_session(tenant_id) as session:
        asset_id = session.scalar(
            select(orm.ImageAsset.id).where(orm.ImageAsset.draft_id == retried)
        )

    def ask_again() -> None:
        outcome = retry_final_asset(tenant_id=tenant_id, draft_id=retried, asset_id=asset_id)
        assert outcome == "initial"
        with tenant_session(tenant_id) as session:
            session.get(orm.ImageAsset, asset_id).params = {"draft": {"status": "rendering"}}

    _race(tenant_id, piece, ask_again)

    assert _status(tenant_id, piece) == "approved"
    assert any("rendering" in params for _id, params in _snapshot(tenant_id)[1])


def test_an_assembly_asked_again_while_the_owner_confirms_wins() -> None:
    tenant_id, _conn = _tenant_with_connection("race-assembly")
    clip = _clip(tenant_id, "clip_final_failed")
    with tenant_session(tenant_id) as session:
        asset_id = session.scalar(select(orm.ImageAsset.id).where(orm.ImageAsset.draft_id == clip))

    def ask_again() -> None:
        with tenant_session(tenant_id) as session:
            session.get(orm.ImageAsset, asset_id).params = {
                "draft": {"finish": "clip_final", "status": "clip_final_pending"}
            }
            session.flush()
            assert open_clip_final(session, clip)

    _race(tenant_id, clip, ask_again)

    assert _status(tenant_id, clip) == "approved"


def test_a_date_written_while_the_discard_commits_is_refused() -> None:
    """The other order, on two connections: the discard is not committed yet and a date
    already checked is being written; it waits for the piece's row and is then refused."""
    tenant_id, connection_id = _tenant_with_connection("late-date")
    draft_id, _brand = _piece(tenant_id, {"status": "failed"})
    event = _event(tenant_id, connection_id, draft_id)
    user_id = _user(tenant_id)
    discarded, release = threading.Event(), threading.Event()
    failures: list[BaseException] = []
    outcome: list[BaseException | None] = []

    def discard() -> None:
        try:
            with tenant_unit_of_work(tenant_id):
                discard_failed_final(
                    tenant_id=tenant_id, draft_id=draft_id, user_id=user_id, reason="test"
                )
                discarded.set()
                release.wait(20)
        except BaseException as exc:  # noqa: BLE001 — asserted below
            failures.append(exc)
            discarded.set()

    def schedule() -> None:
        try:
            PostgresPlannerRepository().add_many([event])
            outcome.append(None)
        except BaseException as exc:  # noqa: BLE001 — asserted below
            outcome.append(exc)

    holder, scheduler = threading.Thread(target=discard), threading.Thread(target=schedule)
    holder.start()
    assert discarded.wait(20) and not failures, failures
    scheduler.start()
    scheduler.join(1.5)
    waited = scheduler.is_alive()
    release.set()
    holder.join(20)
    scheduler.join(20)

    assert not failures, failures
    assert waited, f"the date did not wait: {outcome}"
    assert [type(o) for o in outcome] == [PostNotSchedulable], outcome
    assert _status(tenant_id, draft_id) == "rejected"
    assert _snapshot(tenant_id)[2] == []
