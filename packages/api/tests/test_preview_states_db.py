"""m-25419940 against Postgres: what a screen reads of the paid videos being recovered or lost
(`preview_recovery.preview_states`): one query, its own business only, the real rows."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from qualify_shared.db.session import tenant_session
from sqlalchemy import event

from qualify_api.creative import preview_recovery as recovery
from qualify_api.creative.in_flight import RECOVERING, generation_activity

from .test_creative_queue_dispatch_db import _request, setup_queue
from .test_final_recovery_db import _owner
from .test_preview_recovery_db import (
    _claims,
    _given_up,
    _recover,
    _rows,
    _stale,
    _status,
    _work,
    presenter_pool,
)

pytestmark = pytest.mark.db

__all__ = ["presenter_pool", "setup_queue"]


def _states(world: dict[str, Any], *ids: Any) -> recovery.PreviewStates:
    with tenant_session(world["tenant"]) as session:
        return recovery.preview_states(session, list(ids) or None)


def _parent(world: dict[str, Any]) -> Any:
    return _rows(
        world["tenant"],
        "SELECT parent_draft_id FROM content_drafts WHERE id=:d",
        d=world["draft"],
    )[0][0]


def _age(world: dict[str, Any], hours: int) -> None:
    """Given up, and seen done at the vendor (where the file's clock starts), that long ago."""
    then = datetime.now(UTC) - timedelta(hours=hours)
    _owner("UPDATE creative_jobs SET finished_at=:at WHERE draft_id=:d", at=then, d=world["draft"])
    _owner(
        "UPDATE creative_pipeline_steps SET request=jsonb_set(request, '{seen_done}', "
        "to_jsonb(CAST(:at AS text))) WHERE draft_id=:d AND request ? 'seen_done'",
        at=then.isoformat(),
        d=world["draft"],
    )


@pytest.mark.parametrize("shape", ["video", "child", "scenes", "avatar"])
@pytest.mark.usefixtures("presenter_pool")
def test_given_up_and_taken_up_again_it_reads_as_recovering(
    shape: str, setup_queue: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = _given_up(shape, setup_queue, monkeypatch)
    piece = world["draft"]
    assert _states(world, piece).recovering == {piece}  # given up, before the first pass
    _recover(world)  # queued again
    assert _states(world, piece).recovering == {piece}
    service = world["service"]
    detail = service.get_draft(tenant_id=world["tenant"], draft_id=piece)
    assert detail.recovering and not detail.preview_refunded
    several = service.get_drafts(tenant_id=world["tenant"], draft_ids=[piece])
    assert several[piece].recovering


def test_its_video_counts_for_the_piece_above_it(
    setup_queue: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = _given_up("child", setup_queue, monkeypatch)
    parent = _parent(world)
    assert _states(world, parent).recovering == {parent}
    assert _states(world).recovering == {parent, world["draft"]}
    # a sibling that failed waits for the owner: the piece above does not say «nothing to do»
    sibling = uuid4()
    _owner(
        "INSERT INTO content_drafts (id, tenant_id, brand_id, brief_id, status, "
        "pipeline_version, parent_draft_id, part_index) "
        "SELECT :s, tenant_id, brand_id, brief_id, 'failed', pipeline_version, :p, 2 "
        "FROM content_drafts WHERE id=:d",
        s=sibling,
        p=parent,
        d=world["draft"],
    )
    assert _states(world, parent).recovering == set()


def test_past_its_deadline_it_is_no_longer_recovering(
    setup_queue: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = _given_up("video", setup_queue, monkeypatch)
    _age(world, 25)
    assert _states(world, world["draft"]) == recovery.PreviewStates()


@pytest.mark.parametrize("given_back", [True, False])
def test_lost_counts_only_with_the_give_back_on_record(
    given_back: bool, setup_queue: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = _given_up("video", setup_queue, monkeypatch)
    piece = world["draft"]
    _recover(world)
    _claims(world)
    assert _recover(world, hours=25) == 1
    assert _work(world) == ["failed"] and _status(world) == "failed"
    if not given_back:
        _owner(
            "UPDATE creation_charges SET status='charged', refunded_at=NULL, "
            "refund_reason=NULL WHERE draft_id=:d",
            d=piece,
        )
    assert _states(world, piece) == recovery.PreviewStates(
        lost_refunded=frozenset({piece} if given_back else ())
    )
    detail = world["service"].get_draft(tenant_id=world["tenant"], draft_id=piece)
    assert detail.preview_refunded is given_back and not detail.recovering
    # the whole business is only asked what is still being made: failed pieces are not walked
    assert _states(world) == recovery.PreviewStates()


@pytest.mark.usefixtures("presenter_pool")
def test_an_avatar_removed_while_recovered_no_longer_counts(
    setup_queue: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = _given_up("avatar", setup_queue, monkeypatch)
    parent = _request(setup_queue)  # the Clip the avatar is a part of
    _owner(
        "UPDATE content_drafts SET parent_draft_id=:p, part_index=1 WHERE id=:d",
        p=parent,
        d=world["draft"],
    )
    assert _states(world, parent).recovering == {parent}
    _owner(
        "UPDATE content_drafts SET part_removed_at=now(), part_removed_by=:u WHERE id=:d",
        u=uuid4(),
        d=world["draft"],
    )
    assert _states(world, parent).recovering == set()


def test_another_business_reads_nothing(setup_queue: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    world = _given_up("video", setup_queue, monkeypatch)
    with tenant_session(uuid4()) as session:
        assert recovery.preview_states(session, [world["draft"]]) == recovery.PreviewStates()
        assert recovery.preview_states(session) == recovery.PreviewStates()


def test_a_list_is_read_with_one_query(setup_queue: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    world = _given_up("video", setup_queue, monkeypatch)
    statements: list[str] = []

    def seen(conn: Any, cursor: Any, statement: str, *_a: Any) -> None:
        if "creative_pipeline_steps" in statement:
            statements.append(statement)

    with tenant_session(world["tenant"]) as session:
        engine = session.get_bind()
        event.listen(engine, "before_cursor_execute", seen)
        try:
            recovery.preview_states(session, [world["draft"], uuid4(), uuid4()])
        finally:
            event.remove(engine, "before_cursor_execute", seen)
    assert len(statements) == 1


def test_the_menu_stays_lit_while_a_video_is_recovered(
    setup_queue: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = _given_up("video", setup_queue, monkeypatch)
    _stale(world)  # past the menu's own window: only the recovery is left
    assert generation_activity(world["tenant"]) == RECOVERING
    _age(world, 73)
    assert generation_activity(world["tenant"]) is False
