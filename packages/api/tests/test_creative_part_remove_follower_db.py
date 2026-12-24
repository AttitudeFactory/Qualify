"""m-25390377 against Postgres: «Quitar parte» on a failed part of a video by parts whose
follower («Sigue a la anterior») only waits for it. The real worker preparation and the
real producer make the follower wait; no vendor is called."""

from __future__ import annotations

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_creative.creations import weight_for
from qualify_creative.schemas import VideoPartPlan
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api.creative.fsm import FAILED, InvalidTransition
from qualify_api.creative.part_actions import (
    PART_BEING_MADE_TEXT,
    PART_NEXT_BEING_MADE_TEXT,
    PartRecovery,
)
from qualify_api.creative.part_extend import EXTEND_SWITCH, DbPreviousParts
from qualify_api.creative.part_progress import PartAction, PartState, read_part_progress
from qualify_api.creative.parts import PartChangeRefused, PartChanges, PartRemoved
from qualify_api.creative.pipeline import CheckpointRouter, PipelineStore
from qualify_api.creative.queue_dispatch import SWITCH
from qualify_api.creative.service import UnknownDraft
from qualify_api.creative.worker.pipeline import PipelinePreparation

from .test_creative_part_clip import DraftSeedance, ReadLog, _jpeg, _setup
from .test_creative_parts import PartsMedia, parent_brief
from .test_creative_parts_db import _business, _scalar, _service

pytestmark = pytest.mark.db

CHARGES = "SELECT count(*) FROM creation_charges WHERE draft_id = :d"
STEPS = "SELECT count(*) FROM creative_pipeline_steps WHERE draft_id = :d AND step >= 0"
#: The businesses the current test made (`_leave_nothing_to_claim`).
_BUSINESSES: list[UUID] = []


@pytest.fixture(autouse=True)
def _leave_nothing_to_claim() -> Iterator[None]:
    """The database is shared by the whole run and the worker and the queue search every
    business: no queued job, pending run or piece still being made stays behind, also when
    the test failed."""
    _BUSINESSES.clear()
    yield
    for tenant in _BUSINESSES:
        with tenant_session(tenant) as session:
            session.execute(
                text(
                    "UPDATE creative_jobs SET status = 'cancelled', finished_at = now() "
                    "WHERE status IN ('queued', 'claimed')"
                )
            )
            session.execute(
                text(
                    "UPDATE creative_pipeline_runs SET prepared_version = dirty_version, "
                    "lease_token = NULL, lease_until = NULL"
                )
            )
            session.execute(
                text(
                    "UPDATE content_drafts SET status = 'failed', "
                    "failure_reason = 'provider_error' WHERE status = 'drafting'"
                )
            )


class _Scene:
    """A video by parts of `modes`; `create` says which parts exist (all by default)."""

    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        modes: tuple[str, ...],
        create: tuple[int, ...] | None = None,
    ) -> None:
        monkeypatch.setenv(EXTEND_SWITCH, "draft")
        monkeypatch.setenv(SWITCH, "queue")
        self.tenant, brand, self.user = _business(monkeypatch)
        _BUSINESSES.append(self.tenant)
        self.content, parts, _ = _service()
        photo = f"uploads/{self.tenant}/burger.jpg"
        brief = parent_brief(
            *(
                VideoPartPlan(mode=mode, seconds=5, description=f"La mano toma el vaso {i}.")
                for i, mode in enumerate(modes)
            )
        ).model_copy(update={"brand_id": brand})
        brief = brief.model_copy(
            update={"media": brief.media.model_copy(update={"product_keys": (photo,)})}
        )
        self.parent = self.content.create_draft(
            tenant_id=self.tenant, brand_id=brand, brief=brief, user_id=self.user
        )
        self.content.run_generation(tenant_id=self.tenant, draft_id=self.parent)
        kwargs = {} if create is None else {"part_indexes": create}
        self.parts = parts.create_parts(
            tenant_id=self.tenant, parent_id=self.parent, user_id=self.user, **kwargs
        )
        self.recovery = PartRecovery(parts)
        producer, *_ = _setup(seedance=DraftSeedance(), store=ReadLog({photo: _jpeg()}))
        producer._reference_links = lambda **_: "https://qualify.example/public/media/tok"
        producer._previous_parts = DbPreviousParts()
        producer._router = CheckpointRouter(producer._router, PipelineStore(), producer._store)
        self.producer = producer
        self.content._media = producer

    def fail(self, index: int) -> None:
        """Part `index` (1-based) failed, its job and preparation settled."""
        part = self.parts[index - 1]
        self.content.repository.update_status(
            tenant_id=self.tenant, draft_id=part, new_status=FAILED, failure_reason="timeout"
        )
        with tenant_session(self.tenant) as session:
            session.execute(
                text(
                    "UPDATE creative_jobs SET status = 'failed', finished_at = now() "
                    "WHERE draft_id = :p"
                ),
                {"p": part},
            )
            session.execute(
                text(
                    "UPDATE creative_pipeline_runs SET prepared_version = dirty_version "
                    "WHERE draft_id = :p"
                ),
                {"p": part},
            )

    def prepare(self) -> None:
        """One pass of the creative worker's preparation."""
        PipelinePreparation(self.content, PipelineStore(), (self.tenant,))()

    def remove(self, index: int) -> bool:
        return self.recovery.remove_part(
            tenant_id=self.tenant, parent_id=self.parent, part_index=index, user_id=self.user
        )

    def row(self, index: int) -> Any:
        progress = read_part_progress(tenant_id=self.tenant, parent_id=self.parent)
        assert progress is not None
        return next(r for r in progress.parts if r.index == index)

    def offered(self, index: int) -> bool:
        return PartAction.REMOVE in self.row(index).actions

    def brief(self, index: int) -> Any:
        repo = self.content.repository
        record = repo.get_draft(tenant_id=self.tenant, draft_id=self.parts[index - 1])
        return repo.get_brief(tenant_id=self.tenant, brief_id=record.brief_id)

    def mode(self, index: int) -> str:
        return self.brief(index).media.part.mode

    def status(self, index: int) -> tuple[str, int]:
        with tenant_session(self.tenant) as session:
            row = session.execute(
                text("SELECT status, revision FROM content_drafts WHERE id = :d"),
                {"d": self.parts[index - 1]},
            ).one()
        return str(row.status), int(row.revision)

    def count(self, sql: str, index: int) -> int:
        return int(_scalar(self.tenant, sql, d=self.parts[index - 1]))

    def frozen_mode(self, index: int) -> str | None:
        return _scalar(
            self.tenant,
            "SELECT request->'brief'->'media'->'part'->>'mode' "
            "FROM creative_pipeline_steps WHERE draft_id = :d AND step = -1",
            d=self.parts[index - 1],
        )


@pytest.mark.parametrize(
    ("modes", "failed"),
    [(("reference", "extend"), 1), (("reference", "reference", "extend"), 2)],
    ids=["first part", "middle part"],
)
def test_a_failed_part_whose_follower_only_waits_is_removed_and_the_follower_is_made(
    monkeypatch: pytest.MonkeyPatch, modes: tuple[str, ...], failed: int
) -> None:
    scene = _Scene(monkeypatch, modes)
    follower = failed + 1
    scene.fail(failed)
    scene.prepare()  # the real producer: the follower waits, nothing asked of the vendor
    assert scene.status(follower) == ("drafting", 1)
    assert scene.frozen_mode(follower) == "extend"  # its inputs are already frozen
    assert scene.count(STEPS, follower) == 0
    assert scene.row(follower).waiting_for is not None
    before = scene.brief(follower)

    assert scene.offered(failed)
    assert scene.remove(failed) is True
    assert scene.mode(follower) == "reference"
    assert scene.frozen_mode(follower) == "reference"
    # the price of its vista previa, of another one and of its seconds: unchanged
    after = scene.brief(follower)
    assert weight_for(after) == weight_for(before)
    assert weight_for(after, redo=True) == weight_for(before, redo=True)
    assert after.media.part.seconds == before.media.part.seconds
    assert after.media.duration_seconds == before.media.duration_seconds
    assert not scene.remove(failed)  # again: harmless

    scene.prepare()  # woken: made as «Nueva», not waiting any more
    assert scene.count(STEPS, follower) == 1
    scene.content._media = PartsMedia()
    scene.content.run_generation(tenant_id=scene.tenant, draft_id=scene.parts[follower - 1])
    assert scene.status(follower) == ("generated", 1)
    assert scene.row(follower).state is PartState.TO_REVIEW
    assert scene.count(CHARGES, follower) == 1
    assert scene.count(CHARGES + " AND status = 'charged'", follower) == 1


def _everything(scene: _Scene) -> tuple[Any, ...]:
    """What a refused «Quitar parte» must leave as it was, the worker's runs included."""
    with tenant_session(scene.tenant) as session:
        return tuple(
            tuple(session.execute(text(sql)).all())
            for sql in (
                "SELECT id, status, revision, brief_id, part_removed_at FROM content_drafts "
                "ORDER BY id",
                "SELECT draft_id, step, request, error FROM creative_pipeline_steps "
                "ORDER BY draft_id, step",
                "SELECT draft_id, phase, dirty_version, lease_token FROM creative_pipeline_runs "
                "ORDER BY draft_id, phase",
                "SELECT draft_id, revision, status FROM creation_charges ORDER BY draft_id",
            )
        )


def _asked(scene: _Scene, index: int, how: str) -> None:
    """The provider asked for part `index`, by each of the three traces it leaves."""
    part = scene.parts[index - 1]
    with tenant_session(scene.tenant) as session:
        if how == "job no longer queued":
            session.execute(
                text("UPDATE creative_jobs SET status = 'succeeded' WHERE draft_id = :p"),
                {"p": part},
            )
        elif how == "vendor task":
            session.execute(
                text("UPDATE creative_jobs SET vendor_task_id = 'cgt-1' WHERE draft_id = :p"),
                {"p": part},
            )
        else:
            job = session.scalar(
                text("SELECT id FROM creative_jobs WHERE draft_id = :p"), {"p": part}
            )
            run = session.execute(
                text("""
                INSERT INTO creative_pipeline_steps
                    (tenant_id, draft_id, revision, phase, step, job_id, request)
                SELECT tenant_id, draft_id, revision, phase, 0, :j, '{}'::jsonb
                FROM creative_pipeline_runs WHERE draft_id = :p AND phase = 'generation'
                """),
                {"p": part, "j": job},
            )
            assert run.rowcount == 1


@pytest.mark.parametrize("how", ["captured request", "vendor task", "job no longer queued"])
def test_a_follower_already_asked_of_the_provider_refuses_and_writes_nothing(
    monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    scene = _Scene(monkeypatch, ("reference", "extend"))
    scene.fail(1)
    scene.prepare()
    _asked(scene, 2, how)
    before = _everything(scene)

    assert not scene.offered(1)
    with pytest.raises(PartChangeRefused) as refused:
        scene.remove(1)
    assert str(refused.value) == PART_NEXT_BEING_MADE_TEXT
    assert _everything(scene) == before


@pytest.mark.parametrize("switch", ["inline", "quue"], ids=["queue off", "misspelled switch"])
def test_with_the_queue_off_the_screen_and_the_action_both_hold_the_removal(
    monkeypatch: pytest.MonkeyPatch, switch: str
) -> None:
    """Inline generation leaves no trace and nobody would wake the follower."""
    scene = _Scene(monkeypatch, ("reference", "extend"))
    scene.fail(1)
    scene.prepare()
    monkeypatch.setenv(SWITCH, switch)
    assert not scene.offered(1)
    before = _everything(scene)
    with pytest.raises(PartChangeRefused) as refused:
        scene.remove(1)
    assert str(refused.value) == PART_NEXT_BEING_MADE_TEXT
    assert _everything(scene) == before


def test_in_a_chain_of_three_only_the_next_part_becomes_new(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scene = _Scene(monkeypatch, ("reference", "extend", "extend"))
    scene.fail(1)
    scene.prepare()
    assert scene.offered(1)
    assert scene.remove(1) is True
    assert [scene.mode(2), scene.mode(3)] == ["reference", "extend"]
    scene.prepare()
    assert scene.count(STEPS, 2) == 1
    assert scene.count(STEPS, 3) == 0  # it still waits for the second
    assert scene.status(3) == ("drafting", 1)


def test_a_follower_not_created_yet_is_not_in_the_way(monkeypatch: pytest.MonkeyPatch) -> None:
    scene = _Scene(monkeypatch, ("reference", "extend"), create=(1,))
    scene.fail(1)
    assert scene.offered(1)
    assert scene.remove(1) is True
    assert not scene.remove(1)


def test_the_last_part_is_removed_without_touching_the_others(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scene = _Scene(monkeypatch, ("reference", "extend"))
    scene.fail(2)
    before = scene.brief(1)
    assert scene.offered(2)
    assert scene.remove(2) is True
    assert scene.brief(1) == before
    assert scene.status(1) == ("drafting", 1)
    assert not scene.remove(2)


def test_a_worker_that_took_the_follower_before_the_removal_captures_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The worker holds the old brief when the owner taps «Quitar parte» (another
    connection): its next write fails on the lost lease; the part is not failed nor
    refunded, and the next pass makes it «Nueva»."""
    scene = _Scene(monkeypatch, ("reference", "extend"))
    scene.fail(1)
    real = scene.producer._previous_parts
    removed: list[bool] = []

    def lookup(**kw: Any) -> Any:
        if not removed:
            with ThreadPoolExecutor(1) as owner:
                removed.append(owner.submit(scene.remove, 1).result(timeout=30))
        return real(**kw)

    scene.producer._previous_parts = lookup
    scene.prepare()
    assert removed == [True]
    assert scene.status(2) == ("drafting", 1)
    assert scene.count(STEPS, 2) == 0
    assert scene.count(CHARGES + " AND status = 'charged'", 2) == 1

    scene.prepare()
    assert scene.frozen_mode(2) == "reference"
    assert scene.count(STEPS, 2) == 1


def test_a_removal_waits_for_the_workers_request_being_saved_and_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The other order: the worker's transaction holds the run (its fence) with the
    request not committed yet; «Quitar parte» waits for it, sees it and refuses."""
    scene = _Scene(monkeypatch, ("reference", "extend"))
    scene.fail(1)
    scene.prepare()
    second = scene.parts[1]
    run = "FROM creative_pipeline_runs WHERE draft_id = :p AND phase = 'generation'"
    state = text(f"SELECT lease_token, lease_until, dirty_version {run}")
    with tenant_session(scene.tenant) as session:  # a worker holds the run's lease
        session.execute(
            text("""
            UPDATE creative_pipeline_runs
            SET lease_token = :t, lease_until = now() + interval '5 minutes'
            WHERE draft_id = :p AND phase = 'generation'
            """),
            {"p": second, "t": uuid4()},
        )
        held = session.execute(state, {"p": second}).one()
    owner = ThreadPoolExecutor(1)
    with tenant_session(scene.tenant) as session:  # as `PipelineStore.save_step`
        session.execute(
            text("""
            UPDATE creative_pipeline_runs SET lease_token = lease_token
            WHERE draft_id = :p AND phase = 'generation'
            """),
            {"p": second},
        )
        session.execute(
            text("""
            INSERT INTO creative_pipeline_steps
                (tenant_id, draft_id, revision, phase, step, request)
            SELECT tenant_id, draft_id, revision, phase, 0, '{}'::jsonb
            FROM creative_pipeline_runs WHERE draft_id = :p AND phase = 'generation'
            """),
            {"p": second},
        )
        tap = owner.submit(scene.remove, 1)
        with pytest.raises(TimeoutError):
            tap.result(timeout=1)  # blocked on the worker's lock
    with pytest.raises(PartChangeRefused):
        tap.result(timeout=30)
    owner.shutdown()
    assert scene.mode(2) == "extend"
    with tenant_session(scene.tenant) as session:  # the refusal gave the run back as it was
        assert session.execute(state, {"p": second}).one() == held


def test_another_business_cannot_remove_it(monkeypatch: pytest.MonkeyPatch) -> None:
    scene = _Scene(monkeypatch, ("reference", "extend"))
    scene.fail(1)
    scene.prepare()
    before = _everything(scene)
    other, _brand, user = _business(monkeypatch)
    with pytest.raises(UnknownDraft):
        scene.recovery.remove_part(
            tenant_id=other, parent_id=scene.parent, part_index=1, user_id=user
        )
    assert _everything(scene) == before


JOBS = "SELECT count(*) FROM creative_jobs WHERE draft_id = :d"


def _retry(scene: _Scene) -> UUID:
    return scene.recovery.retry_part(
        tenant_id=scene.tenant, parent_id=scene.parent, part_index=1, user_id=scene.user
    )


def test_a_retry_that_read_the_part_before_it_was_removed_makes_and_charges_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two tabs, two connections: «Intentar de nuevo» reads the part, «Quitar parte» takes
    the video's lock, the retry waits for it and then finds the part removed."""
    scene = _Scene(monkeypatch, ("reference", "reference"))
    scene.fail(1)
    jobs = scene.count(JOBS, 1)
    read_done, go = Event(), Event()
    repo = scene.content.repository
    read, mark = repo.get_brief, repo.mark_part_removed

    def read_then_pause(**kw: Any) -> Any:
        brief = read(**kw)
        if not read_done.is_set() and brief is not None and brief.media.part is not None:
            read_done.set()
            assert go.wait(timeout=30)
        return brief

    other = ThreadPoolExecutor(1)
    monkeypatch.setattr(repo, "get_brief", read_then_pause)
    retry = other.submit(_retry, scene)
    assert read_done.wait(timeout=30)

    def mark_while_the_retry_waits(**kw: Any) -> bool:
        go.set()
        with pytest.raises(TimeoutError):
            retry.result(timeout=1)  # blocked on the video's lock
        return mark(**kw)

    monkeypatch.setattr(repo, "mark_part_removed", mark_while_the_retry_waits)
    assert scene.remove(1) is True
    with pytest.raises(PartRemoved):
        retry.result(timeout=30)
    other.shutdown()
    assert scene.status(1) == ("failed", 1)
    assert scene.count(CHARGES, 1) == 1
    assert scene.count(JOBS, 1) == jobs


def test_a_removal_during_a_retry_waits_and_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """The other order: the retry holds the video's lock, the removal waits and finds the
    part being made again."""
    scene = _Scene(monkeypatch, ("reference", "reference"))
    scene.fail(1)
    other = ThreadPoolExecutor(1)
    taps: list[Any] = []
    dispatcher = scene.content.dispatcher
    dispatch = dispatcher.dispatch_generation

    def dispatch_while_the_other_tab_removes(**kw: Any) -> None:
        taps.append(other.submit(scene.remove, 1))
        with pytest.raises(TimeoutError):
            taps[0].result(timeout=1)
        dispatch(**kw)

    monkeypatch.setattr(dispatcher, "dispatch_generation", dispatch_while_the_other_tab_removes)
    _retry(scene)
    with pytest.raises(PartChangeRefused) as refused:
        taps[0].result(timeout=30)
    other.shutdown()
    assert str(refused.value) == PART_BEING_MADE_TEXT
    assert scene.status(1) == ("drafting", 2)
    assert scene.count(CHARGES, 1) == 2
    assert not scene.row(1).actions


def test_another_version_asked_of_a_part_removed_meanwhile_writes_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`regenerate_part` needs no check of its own: a removed part is a failed one, and
    the state machine refuses it before any charge."""
    scene = _Scene(monkeypatch, ("reference", "reference"))
    scene.fail(1)
    parts = scene.recovery._parts
    repo = scene.content.repository
    read = repo.get_brief
    removed: list[bool] = []

    def read_then_the_other_tab_removes(**kw: Any) -> Any:
        brief = read(**kw)
        if not removed and brief is not None and brief.media.part is not None:
            removed.append(False)
            with ThreadPoolExecutor(1) as other:
                removed[0] = other.submit(scene.remove, 1).result(timeout=30)
        return brief

    monkeypatch.setattr(repo, "get_brief", read_then_the_other_tab_removes)
    jobs = scene.count(JOBS, 1)
    with pytest.raises(InvalidTransition):
        parts.regenerate_part(
            tenant_id=scene.tenant,
            parent_id=scene.parent,
            part_index=1,
            changes=PartChanges(),
            user_id=scene.user,
        )
    assert removed == [True]
    assert scene.status(1) == ("failed", 1)
    assert scene.count(CHARGES, 1) == 1
    assert scene.count(JOBS, 1) == jobs
