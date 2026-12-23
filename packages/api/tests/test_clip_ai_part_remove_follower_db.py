"""m-25389771 against Postgres: «Quitar» on a failed AI part whose follower («Sigue a la
anterior») only waits for it. The real worker preparation and the real producer make the
follower wait; no vendor is called."""

from __future__ import annotations

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_creative.schemas import SourceSegment, VideoPartPlan
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api.creative import clip_ai_part_actions as act
from qualify_api.creative import parts
from qualify_api.creative.part_actions import PART_NEXT_BEING_MADE_TEXT
from qualify_api.creative.part_extend import EXTEND_SWITCH, DbPreviousParts
from qualify_api.creative.parts import PartChangeRefused
from qualify_api.creative.pipeline import CheckpointRouter, PipelineStore
from qualify_api.creative.worker.pipeline import PipelinePreparation

from .test_clip_ai_part_actions_db import _fail, _part_made, _status, _world
from .test_clip_ai_parts import assemble_at_the_sources_size, assembly_files, no_normalize_jobs
from .test_clip_ai_parts_db import _clip, _count, _create
from .test_clip_keeps_text import _Producer
from .test_creative_part_clip import DraftSeedance, ReadLog, _part_brief, _setup

pytestmark = pytest.mark.db

__all__ = ["assemble_at_the_sources_size", "assembly_files", "no_normalize_jobs"]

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
    """A waiting Clip of `modes` AI parts, the first one failed."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, modes: tuple[str, ...]) -> None:
        monkeypatch.setenv(EXTEND_SWITCH, "draft")
        monkeypatch.setattr(parts, "check_split_parts_for_tenant", lambda **_: None)
        self.world = _world(monkeypatch)
        self.tenant, self.user = self.world["tenant"], self.world["user"]
        _BUSINESSES.append(self.tenant)
        self.content = self.world["content"]
        brief = _clip(self.world["brand"], self.tenant)
        own = brief.media.segments[0]
        analysis = uuid4()
        brief = brief.model_copy(
            update={
                "media": brief.media.model_copy(
                    update={
                        "segments": (
                            own,
                            *(
                                SourceSegment(
                                    kind="ai_part", key=f"ai_part:{i}", start_s=0, end_s=5
                                )
                                for i in range(len(modes))
                            ),
                        ),
                        "ai_parts": tuple(
                            VideoPartPlan(
                                mode=mode,
                                seconds=5,
                                description=f"Parte {i}",
                                analysis_id=analysis,
                                shot_indexes=(0, 1) if i == 0 else (1,),
                                original_mode="extend" if mode == "extend" else None,
                            )
                            for i, mode in enumerate(modes)
                        ),
                    }
                )
            }
        )
        made = _create(self.world, brief=brief)
        self.clip, self.parts = made.clip_id, made.part_ids

        self.seedance = DraftSeedance()
        self.producer, *_ = _setup(seedance=self.seedance, store=ReadLog({}))
        self.producer._reference_links = lambda **_: "https://qualify.example/public/media/tok"
        self.producer._previous_parts = DbPreviousParts()
        self.producer._router = CheckpointRouter(
            self.producer._router, PipelineStore(), self.producer._store
        )
        self.content._media = self.producer

    def prepare(self) -> None:
        """One pass of the creative worker's preparation."""
        PipelinePreparation(self.content, PipelineStore(), (self.tenant,))()

    def args(self, index: int) -> dict[str, Any]:
        return {
            "tenant_id": self.tenant,
            "user_id": self.user,
            "clip_id": self.clip,
            "part_id": self.parts[index],
        }

    def remove(self, index: int) -> bool:
        return self.world["actions"].remove_part(**self.args(index))

    def offered(self, index: int) -> bool:
        view = self.world["actions"].parts_view(tenant_id=self.tenant, clip_id=self.clip)
        return "remove" in next(p for p in view.parts if p.part_id == self.parts[index]).actions

    def mode(self, index: int) -> str:
        repo = self.content.repository
        record = repo.get_draft(tenant_id=self.tenant, draft_id=self.parts[index])
        return repo.get_brief(tenant_id=self.tenant, brief_id=record.brief_id).media.part.mode

    def frozen_mode(self, index: int) -> str | None:
        with tenant_session(self.tenant) as session:
            return session.execute(
                text(
                    "SELECT request->'brief'->'media'->'part'->>'mode' "
                    "FROM creative_pipeline_steps WHERE draft_id = :d AND step = -1"
                ),
                {"d": self.parts[index]},
            ).scalar()


def test_a_failed_part_whose_follower_only_waits_is_removed_and_the_clip_is_made(
    monkeypatch: pytest.MonkeyPatch,
    assemble_at_the_sources_size: None,
    assembly_files: None,
    no_normalize_jobs: None,
) -> None:
    scene = _Scene(monkeypatch, ("reference", "extend"))
    first, second = scene.parts
    _fail(scene.tenant, first)
    scene.prepare()  # the real producer: the follower waits, nothing asked of the vendor
    assert _status(scene.tenant, second) == ("drafting", 1)
    assert scene.frozen_mode(1) == "extend"  # its inputs are already frozen
    assert _count(scene.tenant, STEPS, d=second) == 0
    charges = _count(scene.tenant, CHARGES, d=second)

    assert scene.offered(0)
    assert scene.remove(0) is True
    assert scene.mode(1) == "reference"
    assert scene.frozen_mode(1) == "reference"
    assert not scene.remove(0)  # again: harmless

    scene.prepare()  # woken: made as «Nueva», not waiting any more
    assert _count(scene.tenant, STEPS, d=second) == 1
    assert _count(scene.tenant, CHARGES, d=second) == charges == 1

    _part_made(scene.tenant, second)
    scene.content._media = _Producer(scene.tenant)
    scene.content.run_generation(tenant_id=scene.tenant, draft_id=scene.clip)
    assert _status(scene.tenant, scene.clip)[0] == "generated"
    assert _count(scene.tenant, CHARGES, d=second) == 1


def _everything(scene: _Scene) -> tuple[Any, ...]:
    """What a refused «Quitar» must leave as it was, the worker's runs included."""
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


def _asked(scene: _Scene, part: UUID, how: str) -> None:
    """The provider asked for `part`, by each of the three traces it leaves."""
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
    _fail(scene.tenant, scene.parts[0])
    scene.prepare()
    _asked(scene, scene.parts[1], how)
    before = _everything(scene)

    assert not scene.offered(0)
    with pytest.raises(PartChangeRefused) as refused:
        scene.remove(0)
    assert str(refused.value) == PART_NEXT_BEING_MADE_TEXT
    assert _everything(scene) == before


@pytest.mark.parametrize("state", ["creating", "failed"])
def test_a_follower_that_continues_the_owners_video_neither_blocks_nor_changes(
    monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    scene = _Scene(monkeypatch, ("reference", "extend"))
    first, second = scene.parts
    repo = scene.content.repository
    record = repo.get_draft(tenant_id=scene.tenant, draft_id=second)
    brief = repo.get_brief(tenant_id=scene.tenant, brief_id=record.brief_id)
    own = SourceSegment(key=f"uploads/{scene.tenant}/a.mp4", start_s=0, end_s=4, speed=1)
    part = brief.media.part.model_copy(update={"extend_own": own})
    repo.replace_brief(
        tenant_id=scene.tenant,
        draft_id=second,
        user_id=scene.user,
        brief=brief.model_copy(update={"media": brief.media.model_copy(update={"part": part})}),
    )
    _fail(scene.tenant, first)
    if state == "failed":
        _fail(scene.tenant, second)
    else:
        _asked(scene, second, "job no longer queued")
    kept = repo.get_draft(tenant_id=scene.tenant, draft_id=second)

    assert scene.offered(0)
    assert scene.remove(0) is True
    assert scene.mode(1) == "extend"
    now = repo.get_draft(tenant_id=scene.tenant, draft_id=second)
    assert (now.brief_id, now.status, now.revision) == (kept.brief_id, kept.status, kept.revision)


def test_in_a_chain_of_three_only_the_next_part_becomes_new(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scene = _Scene(monkeypatch, ("reference", "extend", "extend"))
    first, second, third = scene.parts
    _fail(scene.tenant, first)
    scene.prepare()
    assert scene.offered(0)
    assert scene.remove(0) is True  # the first one
    assert [scene.mode(1), scene.mode(2)] == ["reference", "extend"]
    scene.prepare()
    assert _count(scene.tenant, STEPS, d=second) == 1
    assert _count(scene.tenant, STEPS, d=third) == 0  # it still waits for the second
    assert _status(scene.tenant, third) == ("drafting", 1)


def test_a_worker_that_took_the_follower_before_the_removal_captures_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The worker holds the old brief when the owner taps «Quitar» (another connection):
    its next write fails on the lost lease; the part is not failed nor refunded, and the
    next pass makes it «Nueva»."""
    scene = _Scene(monkeypatch, ("reference", "extend"))
    first, second = scene.parts
    _fail(scene.tenant, first)
    real = scene.producer._previous_parts
    removed: list[bool] = []

    def lookup(**kw: Any) -> Any:
        if not removed:
            with ThreadPoolExecutor(1) as owner:
                removed.append(owner.submit(scene.remove, 0).result(timeout=30))
        return real(**kw)

    scene.producer._previous_parts = lookup
    scene.prepare()
    assert removed == [True]
    assert _status(scene.tenant, second) == ("drafting", 1)
    assert _count(scene.tenant, STEPS, d=second) == 0
    assert _count(scene.tenant, CHARGES + " AND status = 'charged'", d=second) == 1

    scene.prepare()
    assert scene.frozen_mode(1) == "reference"
    assert _count(scene.tenant, STEPS, d=second) == 1


def test_a_removal_waits_for_the_workers_request_being_saved_and_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The other order: the worker's transaction holds the run (its fence) with the
    request not committed yet; «Quitar» waits for it, sees it and refuses."""
    scene = _Scene(monkeypatch, ("reference", "extend"))
    first, second = scene.parts
    _fail(scene.tenant, first)
    scene.prepare()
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
        owner = ThreadPoolExecutor(1)
        tap = owner.submit(scene.remove, 0)
        with pytest.raises(TimeoutError):
            tap.result(timeout=1)  # blocked on the worker's lock
    with pytest.raises(PartChangeRefused):
        tap.result(timeout=30)
    owner.shutdown()
    assert scene.mode(1) == "extend"
    with tenant_session(scene.tenant) as session:  # the refusal gave the run back as it was
        assert session.execute(state, {"p": second}).one() == held


def test_a_tried_part_made_new_follows_no_try() -> None:
    brief = _part_brief("reference")
    part = brief.media.part.model_copy(update={"mode": "extend", "follows_try": uuid4()})
    old = brief.model_copy(update={"media": brief.media.model_copy(update={"part": part})})
    new = act._new_part_brief(old)
    assert (new.media.part.mode, new.media.part.follows_try) == ("reference", None)
