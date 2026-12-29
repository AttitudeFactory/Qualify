"""m-25419940 against Postgres: a paid video that is not a final and that the worker could not
bring. The real queue, worker, reaper, service run and ledger; only the building of the media
is a stand-in. The vendors are doubles that count what they are asked to make: never a second
task, one charge, one refund at most, one spend per task."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from qualify_creative.adapters.byteplus_ark import SeedanceVideoAdapter
from qualify_creative.adapters.byteplus_omnihuman import OMNIHUMAN_15, OmniHumanError
from qualify_creative.enums import GenerationTask
from qualify_creative.pricing import JsonPricingTable
from qualify_creative.providers import GenerationRequest, GenerationResult, RenderedPrompt, Usage
from qualify_shared.db.creative_worker import creative_worker_session
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api.creative import job_queue as q
from qualify_api.creative import media as media_module
from qualify_api.creative import preview_recovery as recovery
from qualify_api.creative import service as service_module
from qualify_api.creative.composition import PRICING_VERSION
from qualify_api.creative.creations import PostgresCreationsLedger
from qualify_api.creative.dispatch import reap_stale_drafts
from qualify_api.creative.pipeline import CheckpointRouter, PipelineStore
from qualify_api.creative.queue_dispatch import CheckpointError, GenerationDeferred
from qualify_api.creative.worker.downloads import DownloadGate
from qualify_api.creative.worker.executor import QUALIFY_TIMEOUT
from qualify_api.creative.worker.pipeline import PipelineExecutor, PipelinePreparation
from qualify_api.creative.worker.runner import CreativeWorker, WorkerConfig
from qualify_api.creative.worker.store import PostgresQueueStore

from . import test_content_service as base
from .test_creative_queue_dispatch_db import _request, setup_queue
from .test_final_recovery_db import MODEL, NoWait, Store, Vendor, _owner

pytestmark = pytest.mark.db

__all__ = ["setup_queue"]

SHAPES = ["video", "child", "scenes", "avatar"]


class Presenter:
    """OmniHuman: `sent` counts the paid submits."""

    model_id = "omnihuman-1-5"

    def __init__(self) -> None:
        self.sent = 0
        self.status = "done"
        #: what `get_task` raises instead of answering
        self.fails: Exception | None = None

    def estimate_cost_usd(self, *_a: Any, **_k: Any) -> Decimal:
        return Decimal("0.5")

    def submit(self, request: GenerationRequest, *, api_key: str) -> str:
        self.sent += 1
        task = f"omni-{uuid4()}"
        request.observer.created(task)
        return task

    def get_task(self, task_id: str, *, api_key: str) -> dict[str, Any]:
        if self.fails is not None:
            raise self.fails
        return {"status": self.status, "task_id": task_id}

    def result(self, request: GenerationRequest, data: dict[str, Any]) -> GenerationResult:
        return GenerationResult(
            payload={
                "task_id": data["task_id"],
                "video_url": "https://vendor.test/v.mp4",
                "req_key": OMNIHUMAN_15,
                "resolution": 720,
            },
            model_id=self.model_id,
            provider="omnihuman",
            usage=Usage(pieces=1, media_seconds=Decimal(5)),
            model_revision=OMNIHUMAN_15,
            media_url="https://vendor.test/v.mp4",
            media_expires_at_seconds=3600,
        )


def _rows(tenant: UUID, sql: str, **params: Any) -> list[Any]:
    with tenant_session(tenant) as session:
        return session.execute(text(sql), params).all()


@pytest.fixture
def presenter_pool(monkeypatch: pytest.MonkeyPatch) -> Any:
    """OmniHuman's queue for this test alone, with its one slot."""
    pool = f"test:presenter:{uuid4()}"
    monkeypatch.setattr(q, "OMNIHUMAN_POOL", pool)
    _owner("INSERT INTO vendor_slots (vendor_model, slot_no) VALUES (:p, 1)", p=pool)
    yield pool
    _owner("UPDATE vendor_slots SET holder_job_id=NULL WHERE vendor_model=:p", p=pool)
    _owner("DELETE FROM creative_jobs WHERE vendor_model=:p", p=pool)
    _owner("DELETE FROM vendor_slots WHERE vendor_model=:p", p=pool)


def _held(pool: str) -> int:
    with creative_worker_session() as session:
        return session.execute(
            text(
                "SELECT count(*) FROM vendor_slots "
                "WHERE vendor_model=:p AND holder_job_id IS NOT NULL"
            ),
            {"p": pool},
        ).scalar_one()


def _world(shape: str, setup: Any, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """A queued piece whose videos are about to be asked for. `_generate` is the stand-in of
    the media: it replays its video steps through the real checkpoint router."""
    service, tenant, brand, _, _ = setup
    service._creations = PostgresCreationsLedger()  # noqa: SLF001
    service._pricing = JsonPricingTable(PRICING_VERSION)  # noqa: SLF001
    service._credentials = base.StaticKeyResolver()  # noqa: SLF001
    draft = _request(setup)
    if shape == "child":  # a part, a character scene, an AI part: a piece under another
        parent = _request(setup)
        _owner(
            "UPDATE content_drafts SET parent_draft_id=:p, part_index=1 WHERE id=:d",
            p=parent,
            d=draft,
        )
        _owner(
            "UPDATE creative_pipeline_runs SET prepared_version=dirty_version WHERE draft_id=:d",
            d=parent,
        )
        _owner("UPDATE creative_jobs SET status='cancelled' WHERE draft_id=:d", d=parent)
    files = Store()
    service._media = type("Media", (), {"_store": files})()  # noqa: SLF001
    vendor = Vendor()
    provider = "omnihuman" if shape == "avatar" else "seedance"
    videos = 2 if shape == "scenes" else 1
    if videos > 1:
        with tenant_session(tenant) as session:
            revision = session.scalar(
                text("SELECT revision FROM content_drafts WHERE id=:d"), {"d": draft}
            )
            q.enqueue_job(
                session,
                tenant_id=tenant,
                draft_id=draft,
                revision=revision,
                kind=q.KIND_CAROUSEL_SCENE,
                position=1,
                vendor_model=q.SEEDANCE_POOL,
                lane=q.LANE_IMMEDIATE,
                not_before=datetime(9999, 1, 1, tzinfo=UTC),
            )
    pool = q.SEEDANCE_POOL
    if shape == "avatar":
        pool = q.OMNIHUMAN_POOL
        _owner("UPDATE creative_jobs SET vendor_model=:p WHERE draft_id=:d", p=pool, d=draft)
    _charge(draft)
    router = CheckpointRouter(None, PipelineStore(), files)
    world: dict[str, Any] = {
        "service": service,
        "tenant": tenant,
        "brand": brand,
        "draft": draft,
        "vendor": vendor,
        "videos": videos,
        "broken": False,
        "pool": pool,
        "adapter": Presenter()
        if shape == "avatar"
        else SeedanceVideoAdapter(
            model=MODEL, transport=httpx.MockTransport(vendor), sleep=lambda _s: None
        ),
        "provider": provider,
    }

    def generate(*, tenant_id: UUID, draft: Any) -> None:
        results, waiting = [], False
        for _ in range(videos):
            request = GenerationRequest(
                task=GenerationTask.SCENE_VIDEO,
                rendered_prompt=RenderedPrompt("", "", ""),
                params={
                    "model": MODEL,
                    "prompt": "una arepa",
                    "duration_seconds": 5,
                    "audio_seconds": 5,
                    "resolution": 720 if provider == "omnihuman" else "720p",
                    "ratio": "9:16",
                },
            )
            try:
                outcome = router.run(
                    tenant_id=tenant_id,
                    brand_id=brand,
                    chain=(provider,),
                    request=request,
                    budget=None,
                )
            except GenerationDeferred:
                waiting = True
                continue
            if outcome.result is None:
                brief_row = service._repo.get_brief(  # noqa: SLF001
                    tenant_id=tenant_id, brief_id=draft.brief_id
                )
                if service._keeps_previous_version(  # noqa: SLF001
                    tenant_id=tenant_id, draft=draft, kind=brief_row.kind
                ):
                    service._keep_previous_version(  # noqa: SLF001
                        tenant_id=tenant_id,
                        draft=draft,
                        usage=[],
                        spent=Decimal(0),
                        detail="no salio",
                    )
                else:
                    service._fail(  # noqa: SLF001
                        tenant_id=tenant_id,
                        draft_id=draft.id,
                        reason="provider_error",
                        expected_revision=draft.revision,
                    )
                return
            results.append(outcome.result)
        if waiting:
            return
        if world["broken"]:
            raise CheckpointError("the assembly breaks")
        spent = [
            media_module.lost_preview_usage(
                service._pricing,  # noqa: SLF001
                world["adapter"],
                request,
                provider=provider,
                task_id=result.payload["task_id"],
                result=result,
            )
            for result in results
        ]
        service._finish_generation(  # noqa: SLF001
            draft,
            tenant_id=tenant_id,
            draft_id=draft.id,
            brand_id=brand,
            new_status="generated",
            failure_reason=None,
            variants=(
                service_module.VariantWrite(
                    ordinal=0,
                    copy={"hook": "", "caption": "Arepa", "script": ""},
                    fidelity={"passed": True, "hard_failures": []},
                    model_id="none",
                    model_revision=None,
                ),
            ),
            usage=tuple(service._media_usage(spent)),  # noqa: SLF001
            spent_usd=Decimal(0),
            media=tuple(
                media_module.MediaWrite(
                    position=position,
                    media_type="video",
                    media_url=f"v{draft.revision}-{position}.mp4",
                    object_key=f"v{draft.revision}-{position}.mp4",
                    width=480,
                    height=854,
                    aspect_ratio="9:16",
                    model_id=MODEL,
                    provider=provider,
                    ai_generated=True,
                )
                for position in range(videos)
            ),
        )

    monkeypatch.setattr(service, "_generate", generate)
    monkeypatch.setattr(media_module, "_http_download", vendor.download)
    return world


def _charge(draft: UUID) -> None:
    _owner(
        "UPDATE creative_jobs j SET charge_id=(SELECT c.id FROM creation_charges c "
        "WHERE c.draft_id=j.draft_id AND c.revision=j.revision) WHERE j.draft_id=:d",
        d=draft,
    )


def _prepare(world: dict[str, Any]) -> None:
    PipelinePreparation(world["service"], PipelineStore(), (world["tenant"],))()


def _claims(world: dict[str, Any]) -> list[str]:
    executor = PipelineExecutor(
        world["service"], PipelineStore(), world["adapter"], world["provider"]
    )
    worker = CreativeWorker(
        PostgresQueueStore(),
        {world["pool"]: executor},
        WorkerConfig(
            pools={world["pool"]: 1 if world["provider"] == "omnihuman" else 10},
            tenant_ids=(world["tenant"],),
        ),
        downloads=DownloadGate(2),
        stop=NoWait(),
    )
    worker.recover()
    return [worker.process(claim) for claim in worker.claim_round(10)]


def _work(world: dict[str, Any]) -> list[str]:
    _prepare(world)
    done = _claims(world)
    _prepare(world)
    return done


def _sent(world: dict[str, Any]) -> int:
    adapter = world["adapter"]
    return adapter.sent if isinstance(adapter, Presenter) else world["vendor"].sent


def _given_up(shape: str, setup: Any, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Sent, done at the vendor, and the worker out of tries to bring the file."""
    world = _world(shape, setup, monkeypatch)
    _owner("UPDATE creative_jobs SET attempts=5 WHERE draft_id=:d", d=world["draft"])
    assert _work(world) == ["failed"] * world["videos"]
    assert set(_jobs(world)) == {("failed", "finish_failed")}
    assert _sent(world) == world["videos"] and _status(world) == "drafting"
    return world


def _jobs(world: dict[str, Any]) -> list[tuple[str, str | None]]:
    return [
        tuple(row)
        for row in _rows(
            world["tenant"],
            "SELECT status, last_error FROM creative_jobs WHERE draft_id=:d",
            d=world["draft"],
        )
    ]


def _status(world: dict[str, Any]) -> str:
    return _rows(
        world["tenant"], "SELECT status FROM content_drafts WHERE id=:d", d=world["draft"]
    )[0][0]


def _money(world: dict[str, Any]) -> tuple[list[str], int]:
    """The piece's charges and how many spends of a vendor task are on record."""
    charges = _rows(
        world["tenant"],
        "SELECT status FROM creation_charges WHERE draft_id=:d ORDER BY revision",
        d=world["draft"],
    )
    spends = _rows(
        world["tenant"],
        "SELECT count(*) FROM creative_usage_events "
        "WHERE draft_id=:d AND vendor_task_id IS NOT NULL",
        d=world["draft"],
    )
    return [row[0] for row in charges], spends[0][0]


def _stale(world: dict[str, Any]) -> None:
    _owner(
        "UPDATE content_drafts SET updated_at=:at WHERE id=:d",
        at=datetime.now(UTC) - timedelta(minutes=50),
        d=world["draft"],
    )


def _reap(world: dict[str, Any]) -> str:
    _stale(world)
    reap_stale_drafts(tenant_id=world["tenant"])
    return _status(world)


def _recover(world: dict[str, Any], **since: float) -> int:
    """The wait of the last try is over; `since`: the first give-up was that long ago."""
    # longer than the waits these tests reach, well inside an avatar's hour
    then = datetime.now(UTC) - timedelta(minutes=20)
    _owner(
        "UPDATE creative_jobs SET finished_at=:at WHERE draft_id=:d AND status='failed'",
        at=datetime.now(UTC) - timedelta(**since) if since else then,
        d=world["draft"],
    )
    _owner(
        "UPDATE creative_pipeline_steps SET request=jsonb_set(request, '{recovery,at}', "
        "to_jsonb(CAST(:at AS text))) WHERE draft_id=:d AND request ? 'recovery'",
        at=then.isoformat(),
        d=world["draft"],
    )
    if since:
        _owner(
            "UPDATE creative_pipeline_steps SET request=jsonb_set(request, '{recovery,since}', "
            "to_jsonb(CAST(:at AS text))) WHERE draft_id=:d AND request ? 'recovery'",
            at=(datetime.now(UTC) - timedelta(**since)).isoformat(),
            d=world["draft"],
        )
        _owner(
            "UPDATE creative_pipeline_steps SET request=jsonb_set(request, '{seen_done}', "
            "to_jsonb(CAST(:at AS text))) WHERE draft_id=:d AND request ? 'seen_done'",
            at=(datetime.now(UTC) - timedelta(**since)).isoformat(),
            d=world["draft"],
        )
    return recovery.recover_previews((world["tenant"],))


@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.usefixtures("presenter_pool")
def test_a_paid_video_is_brought_without_asking_or_charging_again(
    shape: str, setup_queue: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = _given_up(shape, setup_queue, monkeypatch)
    assert _reap(world) == "drafting"
    assert _recover(world) == world["videos"]
    assert _reap(world) == "drafting"  # queued again
    world["vendor"].file = True
    _work(world)
    assert _status(world) == "generated" and _sent(world) == world["videos"]
    assert _money(world) == (["charged"], world["videos"])


@pytest.mark.parametrize("shape", ["video", "child"])
def test_past_the_deadline_it_gives_back_once_and_is_billed_once(
    shape: str, setup_queue: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = _given_up(shape, setup_queue, monkeypatch)
    _recover(world)
    _claims(world)  # the first try of the recovery, still without the file
    assert _recover(world, hours=25) == 1
    assert _work(world) == ["failed"]
    assert _status(world) == "failed" and _money(world) == (["refunded"], 1)
    assert _jobs(world) == [("failed", "preview_lost")]
    world["vendor"].file = True
    assert _recover(world) == 0 and _work(world) == []
    assert _money(world) == (["refunded"], 1) and _sent(world) == 1
    assert len(_jobs(world)) == 1  # a lost step never orders another paid job


def test_one_not_found_is_waited_out_and_three_in_a_row_are_lost(
    setup_queue: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = _given_up("video", setup_queue, monkeypatch)
    world["vendor"].missing = True
    for _ in range(2):
        assert _recover(world) == 1
        assert _work(world) == ["failed"]
        assert (_status(world), _money(world)) == ("drafting", (["charged"], 0))
    assert _recover(world) == 1
    assert _work(world) == ["failed"]
    assert (_status(world), _money(world), _sent(world)) == ("failed", (["refunded"], 1), 1)


def test_a_silent_vendor_is_waited_for_and_only_past_72_hours_reaped(
    setup_queue: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = _given_up("video", setup_queue, monkeypatch)
    _owner(
        "UPDATE creative_jobs SET status='submitted', last_error=NULL, finished_at=NULL "
        "WHERE draft_id=:d",
        d=world["draft"],
    )
    assert _reap(world) == "drafting"
    _owner(
        "UPDATE creative_jobs SET submitted_at=:at WHERE draft_id=:d",
        at=datetime.now(UTC) - timedelta(hours=75),
        d=world["draft"],
    )
    assert _reap(world) == "failed"
    assert _money(world)[0] == ["refunded"]


def test_a_kept_result_has_two_hours_to_be_assembled(
    setup_queue: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = _world("video", setup_queue, monkeypatch)
    world["vendor"].file, world["broken"] = True, True
    assert _work(world) == ["succeeded"]
    assert _reap(world) == "drafting"
    _owner(
        "UPDATE creative_jobs SET finished_at=:at WHERE draft_id=:d",
        at=datetime.now(UTC) - timedelta(hours=3),
        d=world["draft"],
    )
    assert _reap(world) == "failed" and _money(world)[0] == ["refunded"]


def test_two_workers_and_the_reaper_at_once_move_it_once(
    setup_queue: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = _given_up("video", setup_queue, monkeypatch)
    _stale(world)
    _owner(
        "UPDATE creative_jobs SET finished_at=:at WHERE draft_id=:d",
        at=datetime.now(UTC) - timedelta(hours=2),
        d=world["draft"],
    )
    with ThreadPoolExecutor(max_workers=3) as pool:
        moves = [pool.submit(recovery.recover_previews, (world["tenant"],)) for _ in range(2)]
        reaper = pool.submit(reap_stale_drafts, tenant_id=world["tenant"])
        assert sorted(job.result(timeout=60) for job in moves) == [0, 1]
        assert reaper.result(timeout=60) == 0
    assert _status(world) == "drafting" and _money(world) == (["charged"], 0)


def _fail_piece(world: dict[str, Any]) -> None:
    world["service"]._fail(  # noqa: SLF001
        tenant_id=world["tenant"],
        draft_id=world["draft"],
        reason="provider_error",
        expected_revision=1,
    )


@pytest.mark.parametrize("downloads", [True, False])
def test_a_clip_that_fails_while_its_part_is_sent_records_the_spend_once(
    downloads: bool, setup_queue: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The part is still `submitted`, never given up: it ends by the usual path."""
    world = _given_up("child", setup_queue, monkeypatch)
    _owner(
        "UPDATE creative_jobs SET status='submitted', attempts=5, last_error=NULL, "
        "finished_at=NULL, lease_until=now() - interval '1 minute' WHERE draft_id=:d",
        d=world["draft"],
    )
    tenant, service = world["tenant"], world["service"]
    parent = _rows(
        tenant, "SELECT parent_draft_id FROM content_drafts WHERE id=:d", d=world["draft"]
    )[0][0]
    service._fail_waiting_clip(  # noqa: SLF001
        tenant,
        service._repo.get_draft(tenant_id=tenant, draft_id=parent),  # noqa: SLF001
        reason="provider_error",
        detail="no salio",
        stop_children=True,
    )
    assert _status(world) == "failed"
    charges = _money(world)[0]
    world["vendor"].file = downloads
    done = _work(world)
    assert done == (["succeeded"] if downloads else ["failed"])
    assert _money(world) == (charges, 1) and _sent(world) == 1
    if downloads:
        assert _jobs(world) == [("succeeded", None)]
        return
    assert _jobs(world) == [("failed", "finish_failed")]
    assert _recover(world) == 1 and _work(world) == ["failed"]
    assert _jobs(world) == [("failed", "preview_lost")] and _money(world) == (charges, 1)


@pytest.mark.parametrize("age", [1, 8])
def test_only_recent_spend_is_recorded_for_a_piece_that_no_longer_waits(
    age: int, setup_queue: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = _given_up("video", setup_queue, monkeypatch)
    _fail_piece(world)
    _owner(
        "UPDATE creative_jobs SET submitted_at=:at WHERE draft_id=:d",
        at=datetime.now(UTC) - timedelta(days=age),
        d=world["draft"],
    )
    assert _recover(world) == (1 if age < 7 else 0)
    _work(world)
    assert _money(world)[1] == (1 if age < 7 else 0) and _sent(world) == 1


def test_a_lost_regeneration_keeps_the_version_and_gives_back_once(
    setup_queue: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = _world("video", setup_queue, monkeypatch)
    world["vendor"].file = True
    _work(world)
    assert _status(world) == "generated"
    world["service"].reject(
        tenant_id=world["tenant"],
        draft_id=world["draft"],
        reason="otra",
        user_id=setup_queue[3],
        regenerate=True,
    )
    _charge(world["draft"])
    world["vendor"].file = False
    _owner("UPDATE creative_jobs SET attempts=5 WHERE draft_id=:d AND revision=2", d=world["draft"])
    assert _work(world) == ["failed"]
    _recover(world)
    _claims(world)
    assert _recover(world, hours=25) == 1
    assert _work(world) == ["failed"]
    assert _status(world) == "generated" and _money(world) == (["charged", "refunded"], 2)
    assert _sent(world) == 2


def test_two_scenes_past_the_deadline_at_once_give_back_once(
    setup_queue: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = _given_up("scenes", setup_queue, monkeypatch)
    _recover(world)
    _claims(world)
    assert _recover(world, hours=25) == 2
    assert _work(world) == ["failed", "failed"]
    assert _status(world) == "failed" and _money(world) == (["refunded"], 2)
    assert _sent(world) == 2


def test_a_business_that_cannot_be_read_never_stops_the_others(
    setup_queue: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = _given_up("video", setup_queue, monkeypatch)
    bad, real = uuid4(), recovery.tenant_session

    def session(tenant_id: UUID) -> Any:
        if tenant_id == bad:
            raise RuntimeError("no database")
        return real(tenant_id)

    monkeypatch.setattr(recovery, "tenant_session", session)
    _recover(world)  # sets the wait as over
    _claims(world)
    _owner(
        "UPDATE creative_jobs SET finished_at=:at WHERE draft_id=:d",
        at=datetime.now(UTC) - timedelta(hours=2),
        d=world["draft"],
    )
    later = datetime.now(UTC) + timedelta(hours=2)
    assert recovery.recover_previews((bad, world["tenant"]), now=later) == 1


# -- the avatar, on OmniHuman's own queue ------------------------------------------------


def _avatar(setup: Any, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    world = _world("avatar", setup, monkeypatch)
    _prepare(world)
    return world


def test_an_avatar_is_given_up_at_one_hour_not_a_day(
    setup_queue: Any, presenter_pool: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = _avatar(setup_queue, monkeypatch)
    assert _claims(world) == ["failed"]  # done, no file: given up at once
    assert _jobs(world) == [("failed", "finish_failed")] and _held(presenter_pool) == 0
    assert _reap(world) == "drafting"
    assert _recover(world, minutes=61) == 1
    assert _work(world) == ["failed"]
    assert _status(world) == "failed" and _money(world) == (["refunded"], 1)
    assert _sent(world) == 1 and _held(presenter_pool) == 0


def test_a_refused_render_gives_back_and_records_nothing(
    setup_queue: Any, presenter_pool: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = _avatar(setup_queue, monkeypatch)
    world["adapter"].fails = OmniHumanError("refused", code=50215, http_status=200)
    assert _work(world) == ["failed"]
    assert _status(world) == "failed" and _money(world) == (["refunded"], 0)
    assert _sent(world) == 1 and _held(presenter_pool) == 0


@pytest.mark.parametrize("was_done", [False, True])
def test_a_forgotten_render_is_given_up_three_tries_later(
    was_done: bool, setup_queue: Any, presenter_pool: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = _avatar(setup_queue, monkeypatch)
    if not was_done:
        world["adapter"].status = "not_found"
    assert _claims(world) == ["failed"]
    world["adapter"].status = "not_found"
    for attempt in range(3):
        assert _held(presenter_pool) == 0 and _status(world) == "drafting"
        assert _recover(world) == 1, attempt
        assert _work(world) == ["failed"]
    assert _status(world) == "failed"
    assert _money(world) == (["refunded"], 1 if was_done else 0)
    assert _sent(world) == 1 and _held(presenter_pool) == 0


@pytest.mark.parametrize(
    "error",
    [
        OmniHumanError("throttled", code=50429, http_status=429),
        OmniHumanError("down", code=50500, http_status=503),
        OmniHumanError("unknown status", code=50215),
        OSError("no network"),
    ],
    ids=["429", "503", "no-status", "network"],
)
def test_a_silent_omnihuman_frees_its_slot_and_the_video_is_brought_later(
    error: Exception, setup_queue: Any, presenter_pool: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = _avatar(setup_queue, monkeypatch)
    world["adapter"].fails = error
    assert _claims(world) == ["failed"]
    assert _jobs(world) == [("failed", "finish_failed")] and _held(presenter_pool) == 0
    assert _reap(world) == "drafting" and _money(world) == (["charged"], 0)
    world["adapter"].fails, world["vendor"].file = None, True
    assert _recover(world) == 1
    _work(world)
    assert _status(world) == "generated" and _money(world) == (["charged"], 1)
    assert _sent(world) == 1


def test_a_busy_slot_lets_the_reaper_give_back_first_and_the_spend_still_lands(
    setup_queue: Any, presenter_pool: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The closing try cannot run while another render holds the only slot: one refund by the
    reaper, then one spend and nothing delivered."""
    world = _avatar(setup_queue, monkeypatch)
    assert _claims(world) == ["failed"]
    other = _request(setup_queue)
    _owner(
        "UPDATE creative_pipeline_runs SET prepared_version=dirty_version WHERE draft_id=:d",
        d=other,
    )
    _owner(
        "UPDATE vendor_slots SET holder_job_id=(SELECT id FROM creative_jobs WHERE draft_id=:d), "
        "lease_until=now() + interval '1 hour' WHERE vendor_model=:p",
        d=other,
        p=presenter_pool,
    )
    _owner(
        "UPDATE creative_jobs SET submitted_at=:at WHERE draft_id=:d",
        at=datetime.now(UTC) - timedelta(hours=3, minutes=20),
        d=world["draft"],
    )
    assert _recover(world) == 1
    assert _work(world) == []  # no slot: the closing try waits
    assert _reap(world) == "failed" and _money(world) == (["refunded"], 0)
    _owner("UPDATE vendor_slots SET holder_job_id=NULL WHERE vendor_model=:p", p=presenter_pool)
    world["vendor"].file = True
    assert _work(world) == ["failed"]
    assert _status(world) == "failed" and _money(world) == (["refunded"], 1)
    assert _sent(world) == 1 and _recover(world) == 0


def _lost_sight(shape: str, setup: Any, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Given up in a short outage, with the task still going at the vendor."""
    world = _world(shape, setup, monkeypatch)
    _prepare(world)
    if shape == "avatar":
        world["adapter"].fails = OmniHumanError("no answer")
    else:
        world["vendor"].missing = True
        _owner("UPDATE creative_jobs SET attempts=5 WHERE draft_id=:d", d=world["draft"])
    assert _claims(world) == ["failed"]
    if shape == "avatar":
        world["adapter"].fails = None
    else:
        world["vendor"].missing = False
    return world


def _script(world: dict[str, Any], monkeypatch: pytest.MonkeyPatch, *answers: Any) -> None:
    """The vendor's next answers, in order: «running» or an error. After them, the fake's own."""
    left = list(answers)
    adapter = world["adapter"]
    avatar = isinstance(adapter, Presenter)
    name = "get_task" if avatar else "poll"
    real = getattr(adapter, name)

    def answer(task_id: str, *, api_key: str) -> Any:
        if not left:
            return real(task_id, api_key=api_key)
        item = left.pop(0)
        if isinstance(item, Exception):
            raise item
        return {"status": "generating"} if avatar else SimpleNamespace(status=item)

    monkeypatch.setattr(adapter, name, answer)


def _recovery_state(world: dict[str, Any]) -> tuple[str | None, str | None]:
    """(since, seen_done) of the piece's one video."""
    return tuple(
        _rows(
            world["tenant"],
            "SELECT request->'recovery'->>'since', request->>'seen_done' "
            "FROM creative_pipeline_steps WHERE draft_id=:d",
            d=world["draft"],
        )[0]
    )


LATE = [("avatar", {"minutes": 61}), ("video", {"hours": 25})]


@pytest.mark.parametrize(("shape", "late"), LATE, ids=["avatar", "seedance"])
def test_an_answer_after_an_outage_restarts_the_clock(
    shape: str,
    late: dict[str, int],
    setup_queue: Any,
    presenter_pool: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One failed try long after a short outage does not give up a render still going."""
    world = _lost_sight(shape, setup_queue, monkeypatch)
    assert _recover(world, **late) == 1
    world["vendor"].file = True
    _script(world, monkeypatch, "running", OSError("a blip"))
    _work(world)
    assert _status(world) == "generated" and _money(world) == (["charged"], 1)
    assert _sent(world) == 1 and _recovery_state(world)[0] is None


@pytest.mark.parametrize(("shape", "late"), LATE, ids=["avatar", "seedance"])
def test_an_answer_never_moves_the_cap_counted_from_sending(
    shape: str,
    late: dict[str, int],
    setup_queue: Any,
    presenter_pool: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _lost_sight(shape, setup_queue, monkeypatch)
    assert _recover(world, **late) == 1
    _owner(
        "UPDATE creative_jobs SET submitted_at=:at WHERE draft_id=:d",
        at=datetime.now(UTC) - timedelta(hours=73),
        d=world["draft"],
    )
    world["vendor"].status = "running"
    if shape == "avatar":
        world["adapter"].status = "generating"
    _script(world, monkeypatch, "running", OSError("a blip"))
    _work(world)
    assert _status(world) == "failed" and _money(world) == (["refunded"], 1)
    assert _sent(world) == 1


@pytest.mark.parametrize("shape", ["avatar", "video"])
def test_the_files_clock_starts_when_it_is_seen_done_and_never_moves(
    shape: str, setup_queue: Any, presenter_pool: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = _lost_sight(shape, setup_queue, monkeypatch)
    assert _recover(world) == 1  # given up 20 minutes ago
    asked = datetime.now(UTC)
    assert _work(world) == ["failed"]  # done, no file
    since, seen = _recovery_state(world)
    assert since == seen and datetime.fromisoformat(since) >= asked
    assert _recover(world) == 1
    assert _work(world) == ["failed"]  # done again, still no file
    assert _recovery_state(world) == (since, seen)


@pytest.mark.parametrize(("hours", "alive"), [(71, True), (73, False)])
def test_a_seedance_preview_still_being_made_is_cut_at_72_hours(
    hours: int,
    alive: bool,
    setup_queue: Any,
    presenter_pool: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _lost_sight("video", setup_queue, monkeypatch)
    assert _recover(world) == 1
    _owner(
        "UPDATE creative_jobs SET submitted_at=:at WHERE draft_id=:d",
        at=datetime.now(UTC) - timedelta(hours=hours),
        d=world["draft"],
    )
    world["vendor"].file = True
    _script(world, monkeypatch, "running", "running", "running")
    _work(world)
    assert _sent(world) == 1
    if alive:
        assert _status(world) == "generated" and _money(world) == (["charged"], 1)
    else:
        assert _status(world) == "failed" and _money(world) == (["refunded"], 1)


def _polled(
    provider: str, adapter: Any, monkeypatch: pytest.MonkeyPatch, kind: str, hours: float
) -> tuple[PipelineExecutor, Any]:
    """An executor and a job sent `hours` ago, to ask the vendor about without a queue."""
    executor = PipelineExecutor(SimpleNamespace(), PipelineStore(), adapter, provider)
    row = {"result": None, "error": None, "request": {}, "phase": "generation"}
    key = SimpleNamespace(api_key="k")
    monkeypatch.setattr(executor, "_request", lambda _job: (row, None, key))
    monkeypatch.setattr(executor, "_stamp_started", lambda _job: None)
    job = SimpleNamespace(
        job_id=uuid4(),
        kind=kind,
        tenant_id=uuid4(),
        draft_id=uuid4(),
        revision=1,
        submitted_at=datetime.now(UTC) - timedelta(hours=hours),
    )
    return executor, job


@pytest.mark.parametrize(
    ("kind", "hours", "status"),
    [
        (q.KIND_PREVIEW, 71, "running"),
        (q.KIND_PREVIEW, 73, QUALIFY_TIMEOUT),
        (q.KIND_FINAL, 73, "running"),
    ],
)
def test_the_cap_cuts_a_preview_still_being_made_and_never_a_final(
    kind: str, hours: int, status: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter = SimpleNamespace(poll=lambda *_a, **_k: SimpleNamespace(status="running"))
    executor, job = _polled("seedance", adapter, monkeypatch, kind, hours)
    assert executor.poll(job, "cgt-1").status == status


@pytest.mark.parametrize("last", ["answer", "failure"])
def test_an_avatar_that_answers_and_fails_in_turns_is_cut_at_its_cap(
    last: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each answer forgets the failures before it, so it is never taken for silent."""
    answers: list[str] = []

    def get_task(*_a: Any, **_k: Any) -> dict[str, Any]:
        if answers.pop(0) == "failure":
            raise OmniHumanError("no answer")
        return {"status": "generating"}

    adapter = SimpleNamespace(get_task=get_task)
    executor, job = _polled("omnihuman", adapter, monkeypatch, q.KIND_PREVIEW, 2)
    for _ in range(4):
        answers[:] = ["answer", "failure"]
        assert executor.poll(job, "omni-1").status == "running"
        with pytest.raises(OmniHumanError):
            executor.poll(job, "omni-1")
    job.submitted_at = datetime.now(UTC) - timedelta(hours=3)
    answers[:] = [last]
    assert executor.poll(job, "omni-1").status == QUALIFY_TIMEOUT


def test_a_broken_preview_recovery_never_stops_the_preparation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from qualify_api.creative import final_recovery, final_review
    from qualify_api.creative.worker.__main__ import _night_preparation

    def broken(*_a: Any) -> int:
        raise RuntimeError("night")

    seen: list[str] = []
    monkeypatch.setattr(final_review, "nightly_maintenance", lambda _t: None)
    monkeypatch.setattr(final_recovery, "recover_finals", lambda _t: 0)
    monkeypatch.setattr(recovery, "recover_previews", broken)
    _night_preparation(lambda: seen.append("prepared"), (uuid4(),))()
    assert seen == ["prepared"]
