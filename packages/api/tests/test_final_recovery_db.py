"""m-25419928 against Postgres: a paid 1080p final whose file could not be brought, and a
submission nobody knows the end of. The real worker, queue, ledger and service, for the five
kinds of final; the vendor is an HTTP double behind the real Seedance adapter and counts what
it is asked to make: never more than one task per final, one charge and one refund."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from threading import Barrier, Event
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from qualify_creative.adapters.byteplus_ark import SeedanceVideoAdapter
from qualify_creative.pricing import JsonPricingTable
from qualify_creative.queue_errors import UNCERTAIN_VIDEO_TEXT
from qualify_shared.db.session import tenant_session
from sqlalchemy import create_engine, text

from qualify_api.creative import final_recovery as recovery
from qualify_api.creative import job_queue as q
from qualify_api.creative import media as media_module
from qualify_api.creative import service as service_module
from qualify_api.creative.clip_final import CHILD_EXPIRED_TEXT, CHILD_EXPIRED_UNSETTLED_TEXT
from qualify_api.creative.composition import PRICING_VERSION
from qualify_api.creative.draft_mode import FINAL_LOST, FINAL_LOST_TEXT, lost_part_text
from qualify_api.creative.failed_final_discard import (
    FailedFinalNotDiscardable,
    discard_failed_final,
)
from qualify_api.creative.final_retries import (
    MAX_FINAL_ATTEMPTS,
    closed_final_text,
    final_phase,
    retry_final_asset,
)
from qualify_api.creative.final_review import nightly_maintenance
from qualify_api.creative.media import FinalOutcome, MediaUsage
from qualify_api.creative.part_final import part_final_media
from qualify_api.creative.pipeline import PipelineStore, current_preparation, decode_result
from qualify_api.creative.worker.downloads import DownloadGate
from qualify_api.creative.worker.executor import JobContext
from qualify_api.creative.worker.pipeline import (
    PipelineExecutor,
    PipelinePreparation,
    SubmissionRecorder,
)
from qualify_api.creative.worker.runner import CreativeWorker, WorkerConfig
from qualify_api.creative.worker.store import PostgresQueueStore

from . import test_content_service as base
from .test_approve_after_kept_version_db import (
    _approve,
    _asset,
    _edit,
    _jobs,
    _piece,
    _set_block,
    _used,
    assemble_at_the_sources_size,
    assembly_files,
    no_normalize_jobs,
)
from .test_cancel_keeps_version_db import _another, _rows
from .test_clip_cancel_db import _approve as _approve_clip
from .test_clip_cancel_db import _made_clip
from .test_clip_final_db import _made, _service
from .test_creative_part_final_db import _approve as _approve_parts
from .test_creative_part_final_db import world as parts_world
from .test_final_dead_ends_db import Queued, _scene, _screen, _twice_at_once
from .test_final_survives_edit_db import _write
from .test_withdraw_queued_final_db import _deliver

pytestmark = pytest.mark.db

__all__ = ["assemble_at_the_sources_size", "assembly_files", "no_normalize_jobs", "parts_world"]

World = dict[str, Any]
MODEL = "dreamina-seedance-2-5-260628"
TOKENS = 243_000
KINDS = ["video", "gallery", "scene", "clip_part", "video_part"]
COMING = "Tu video final sigue en camino. No tienes que hacer nada."


# -- the vendor --------------------------------------------------------------------------


class Vendor:
    """ModelArk over HTTP: `sent` counts the paid POSTs."""

    def __init__(self) -> None:
        self.sent = 0
        self.asked = 0
        self.status = "succeeded"
        self.down = False  # it does not answer
        self.missing = False  # it does not know the task
        self.link = True
        self.file = False  # the link gives the file
        self.while_sending: Callable[[], None] | None = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            self.sent += 1
            if self.while_sending is not None:
                self.while_sending()
            return httpx.Response(200, json={"id": f"cgt-{uuid4()}"})
        self.asked += 1
        if self.down:
            return httpx.Response(500, json={"error": {"code": "InternalServiceError"}})
        if self.missing:
            return httpx.Response(404, json={"error": {"code": "ResourceNotFound"}})
        done = self.status == "succeeded"
        return httpx.Response(
            200,
            json={
                "id": request.url.path.rsplit("/", 1)[-1],
                "model": MODEL,
                "status": self.status,
                "content": {"video_url": "https://vendor.test/v.mp4"} if self.link else {},
                "usage": {"completion_tokens": TOKENS if done else 0},
                "duration": 5,
                "resolution": "1080p",
            },
        )

    def download(self, _url: str) -> bytes:
        if not self.file:
            raise OSError("the link is gone")
        return b"mp4"


class Store:
    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}

    def read(self, key: str) -> bytes:
        return self.files[key]

    def write(self, key: str, data: bytes) -> None:
        self.files[key] = data


class Bench:
    """`finalize` from the run's own step, as `CheckpointRouter` reads it; no encoder."""

    def __init__(self, world: World) -> None:
        self.world, self._store = world, Store()
        self.made: list[UUID] = []
        self.while_writing: Callable[[], None] | None = None

    def finalize(self, *, tenant_id: UUID, asset: Any, revision: int, **_: Any) -> FinalOutcome:
        phase = final_phase(asset.id, int(asset.params["draft"].get("final_attempt") or 0))
        step = _rows(
            tenant_id,
            "SELECT result, error FROM creative_pipeline_steps WHERE phase=:p AND revision=:r",
            p=phase,
            r=current_preparation().revision,
        )
        if not step or (step[0][0] is None and step[0][1] in (None, "submitting")):
            return FinalOutcome(pending=True)
        result, error = step[0]
        if result is None:
            if error == "submission_uncertain":
                return FinalOutcome(
                    failure=error,
                    detail=UNCERTAIN_VIDEO_TEXT,
                    draft_changes={"failure_reason": error},
                )
            return FinalOutcome(failure="provider_error", detail="no salio")
        self.made.append(asset.id)
        if self.while_writing is not None:
            self.while_writing()
        spent: list[MediaUsage] = [
            media_module._seedance_spend(  # noqa: SLF001
                self.world["content"]._pricing,  # noqa: SLF001
                decode_result(result, self._store),
                "1080p",
            )
        ]
        if self.world["kind"] in ("clip_part", "video_part"):
            raw = {"key": "raw.mp4", "task_id": spent[0].vendor_task_id}
            media = part_final_media(asset, asset.params["draft"], raw, revision)
        else:
            media = _write(asset)
        return FinalOutcome(media=media, usage=tuple(spent))


class NoWait(Event):
    def wait(self, timeout: float | None = None) -> bool:
        return self.is_set()


_TENANTS: list[UUID] = []


# -- the piece ---------------------------------------------------------------------------


def _owner(sql: str, **params: Any) -> None:
    """Columns only the worker's own role writes."""
    engine = create_engine(os.environ["QUALIFY_MIGRATION_DSN"])
    with engine.begin() as conn:
        conn.execute(text(sql), params)
    engine.dispose()


@pytest.fixture(autouse=True)
def slots() -> Any:
    """Places of the vendor of this test alone (`_own_places`): the jobs other tests left on
    their way neither take one nor count in its turn. Given back at the end."""
    yield
    for tenant in _TENANTS:
        _owner(
            "UPDATE creative_jobs SET status='failed', finished_at=now(), last_error='test over' "
            "WHERE tenant_id=:t AND status IN ('queued', 'claimed', 'submitted')",
            t=tenant,
        )
        _owner(
            "UPDATE vendor_slots SET holder_job_id=NULL, lease_until=NULL WHERE holder_job_id IN "
            "(SELECT id FROM creative_jobs WHERE tenant_id=:t)",
            t=tenant,
        )
        _owner("DELETE FROM vendor_slots WHERE vendor_model=:p", p=_pool(tenant))
    _TENANTS.clear()


def _pool(tenant: UUID) -> str:
    return f"test:{tenant}"


def _own_places(tenant: UUID) -> str:
    pool = _pool(tenant)
    _owner(
        "INSERT INTO vendor_slots (vendor_model, slot_no) SELECT :p, generate_series(1, 10) "
        "ON CONFLICT DO NOTHING",
        p=pool,
    )
    _owner(
        "UPDATE creative_jobs SET vendor_model=:p WHERE tenant_id=:t AND vendor_model<>:p",
        p=pool,
        t=tenant,
    )
    return pool


def _ordered(kind: str, monkeypatch: pytest.MonkeyPatch, request: Any) -> World:
    """An approved piece whose final waits in the queue, ready to be sent. `draft` is the
    piece that holds the video, `piece` what the owner opens."""
    if kind in ("video", "gallery"):
        world, draft, variant = _piece(monkeypatch, videos=2 if kind == "gallery" else 1)
        _approve(world, draft, variant)
        world.update(piece=draft, draft=draft, variant=variant, asset=_asset(world, draft))
    elif kind == "scene":
        world = _made(monkeypatch)
        content = world["content"] = _service(Queued())
        tenant, clip, scene = world["tenant"], world["clip"], world["scene"]
        (variant,) = world["repo"].variants_for(tenant_id=tenant, draft_id=clip)
        content.approve(
            tenant_id=tenant, draft_id=clip, variant_id=variant.id, user_id=world["user"]
        )
        _scene(world, scene, world["scene_asset"], asked=None)
        world.update(piece=clip, draft=scene, asset=world["scene_asset"])
    elif kind == "clip_part":
        made = _made_clip(monkeypatch)
        part = made.parts[0]
        world = {**made.world, "content": made.content}
        _set_block(world, _asset(world, part), status="draft", created_at=_stamp())
        _approve_clip(made)
        world.update(piece=made.clip, draft=part, asset=_asset(world, part))
    else:
        parts = request.getfixturevalue("parts_world")
        _approve_parts(parts)
        content, _, _, tenant, brand, user, parent, ids = parts
        world = {"content": content, "tenant": tenant, "brand": brand, "user": user}
        world.update(piece=parent, draft=ids[0], asset=_asset(world, ids[0]))
    world["kind"] = kind
    content, tenant = world["content"], world["tenant"]
    _TENANTS.append(tenant)
    vendor = world["vendor"] = Vendor()
    content._pricing = JsonPricingTable(PRICING_VERSION)  # noqa: SLF001
    content._credentials = base.StaticKeyResolver()  # noqa: SLF001
    content._media = world["bench"] = Bench(world)  # noqa: SLF001
    monkeypatch.setattr(media_module, "_http_download", vendor.download)
    monkeypatch.setattr(service_module, "frozen_inputs", lambda *, brief, kit: (brief, kit))
    # only this final is looked at: the siblings of a gallery or of a video stay parked
    _owner("UPDATE creative_jobs SET not_before='9999-01-01Z' WHERE tenant_id=:t", t=tenant)
    _owner(
        "UPDATE creative_pipeline_runs SET prepared_version=dirty_version WHERE tenant_id=:t",
        t=tenant,
    )
    job = _rows(
        tenant,
        "SELECT j.id FROM creative_jobs j JOIN image_assets a ON a.id=:a AND a.draft_id=j.draft_id "
        "AND a.position=j.position WHERE j.kind='final'",
        a=world["asset"],
    )[0][0]
    world["job"] = job
    _owner(
        "UPDATE creative_jobs j SET status='queued', not_before=now() - interval '1 minute', "
        "last_error=NULL, "
        "charge_id=(SELECT c.id FROM creation_charges c WHERE c.draft_id=j.draft_id "
        "AND c.revision=j.revision) WHERE j.id=:j",
        j=job,
    )
    _set_block(world, world["asset"], status="rendering")
    with tenant_session(tenant) as session:
        session.execute(
            text(
                "INSERT INTO creative_pipeline_steps "
                "(tenant_id, draft_id, revision, phase, step, job_id, request) "
                "SELECT tenant_id, draft_id, revision, :p, 0, id, CAST(:r AS jsonb) "
                "FROM creative_jobs WHERE id=:j"
            ),
            {
                "p": final_phase(world["asset"], 0),
                "j": job,
                "r": json.dumps(
                    {
                        "task": "scene_video",
                        "rendered_prompt": {
                            "stable_prefix": "",
                            "volatile_suffix": "",
                            "prefix_fingerprint": "",
                        },
                        "params": {
                            "model": MODEL,
                            "draft_task_id": "cgt-draft",
                            "ratio": "9:16",
                            "duration_seconds": 5,
                        },
                    }
                ),
            },
        )
    world["adapter"] = SeedanceVideoAdapter(
        model=MODEL, transport=httpx.MockTransport(vendor), sleep=lambda _s: None
    )
    world["used"] = _used(world)
    return world


def _stamp() -> float:
    return datetime.now(UTC).timestamp()


def _worker(world: World) -> CreativeWorker:
    executor = PipelineExecutor(world["content"], PipelineStore(), world["adapter"], "seedance")
    pool = _own_places(world["tenant"])
    return CreativeWorker(
        PostgresQueueStore(),
        {pool: executor},
        WorkerConfig(pools={pool: 10}, tenant_ids=(world["tenant"],)),
        downloads=DownloadGate(2),
        stop=NoWait(),
    )


def _work(world: World) -> list[str]:
    """One turn: what is due is claimed and carried as far as it goes, then prepared."""
    worker = _worker(world)
    worker.recover()
    done = [worker.process(claim) for claim in worker.claim_round(10)]
    PipelinePreparation(world["content"], PipelineStore(), (world["tenant"],))()
    return done


def _given_up(kind: str, monkeypatch: pytest.MonkeyPatch, request: Any) -> World:
    """Sent, done at the vendor, and the worker out of tries to bring its file."""
    world = _ordered(kind, monkeypatch, request)
    _owner("UPDATE creative_jobs SET attempts=5 WHERE id=:j", j=world["job"])
    assert _work(world) == ["failed"]
    assert _job(world)[:2] == ("failed", "finish_failed") and world["vendor"].sent == 1
    assert _status(world) == "rendering"
    return world


def _job(world: World) -> tuple[Any, ...]:
    return tuple(
        _rows(
            world["tenant"],
            "SELECT status, last_error, vendor_task_id FROM creative_jobs WHERE id=:j",
            j=world["job"],
        )[0]
    )


def _block(world: World) -> dict[str, Any]:
    return _rows(
        world["tenant"],
        "SELECT params->'draft' FROM image_assets WHERE id=:a",
        a=world["asset"],
    )[0][0]


def _status(world: World) -> str:
    return _block(world)["status"]


def _refunds(world: World) -> int:
    """How many times this video's final is on record as given back."""
    return _rows(
        world["tenant"],
        "SELECT count(*) FROM creation_charges c, unnest(c.final_refunded_assets) a WHERE a=:a",
        a=world["asset"],
    )[0][0]


def _spend(world: World) -> list[tuple[Any, ...]]:
    return _rows(
        world["tenant"],
        "SELECT output_tokens, cost_usd FROM creative_usage_events "
        "WHERE vendor_task_id IS NOT NULL",
    )


def _facts(world: World) -> tuple[Any, ...]:
    return (
        _used(world),
        _refunds(world),
        _spend(world),
        world["vendor"].sent,
        _status(world),
        len(_jobs(world, world["draft"])),
    )


def _ended(world: World, **ago: float) -> datetime:
    """The last try ended that long ago."""
    then = datetime.now(UTC) - timedelta(**ago)
    _owner("UPDATE creative_jobs SET finished_at=:at WHERE id=:j", at=then, j=world["job"])
    kept = _block(world).get(recovery.RECOVERY)
    if kept:
        _set_block(world, world["asset"], **{recovery.RECOVERY: {**kept, "at": then.isoformat()}})
    return then


def _later(world: World, **ago: float) -> None:
    """The worker gave up (and its recovery began) that long ago."""
    then = _ended(world, **ago)
    kept = _block(world).get(recovery.RECOVERY)
    if kept:
        _set_block(
            world, world["asset"], **{recovery.RECOVERY: {**kept, "since": then.isoformat()}}
        )


def _recover(world: World, now: datetime | None = None) -> int:
    return recovery.recover_finals((world["tenant"],), now=now)


def _tap(world: World) -> str | None:
    detail = world["content"].retry_final(tenant_id=world["tenant"], draft_id=world["piece"])
    return detail.final_retry


def _tap_video(world: World) -> str:
    return retry_final_asset(
        tenant_id=world["tenant"], draft_id=world["draft"], asset_id=world["asset"]
    )


def _throw_out(world: World) -> None:
    discard_failed_final(
        tenant_id=world["tenant"], draft_id=world["piece"], user_id=world["user"], reason="no"
    )


# -- 1. the file comes ---------------------------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
def test_a_paid_final_is_brought_without_asking_or_charging_again(
    kind: str, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    world = _given_up(kind, monkeypatch, request)
    task = _job(world)[2]
    assert _tap_video(world) == "inflight"
    assert _recover(world) == 0  # it waits first
    world["vendor"].file = True
    _later(world, minutes=3)
    assert _recover(world) == 1
    assert _status(world) == "rendering"  # never `failed`: that would give the seconds back
    assert _work(world) == ["succeeded"]
    assert _job(world) == ("succeeded", None, task)
    assert _status(world) == (
        "part_final" if kind in ("clip_part", "video_part") else "final_ready"
    )
    assert world["bench"].made == [world["asset"]]
    assert (_used(world), _refunds(world), world["vendor"].sent) == (world["used"], 0, 1)
    assert [row[0] for row in _spend(world)] == [TOKENS]
    after = _facts(world)
    assert _recover(world, datetime.now(UTC) + timedelta(days=3)) == 0 and _work(world) == []
    assert _facts(world) == after


def test_the_waits_grow_and_each_one_is_a_single_download(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    world = _given_up("video", monkeypatch, request)
    since: list[str] = []
    for minutes in (2, 5, 15, 30, 60, 60):
        _ended(world, minutes=minutes, seconds=-30)
        assert _recover(world) == 0
        # nor from a pass that read it before another one tried
        seen, now = SimpleNamespace(id=world["job"], draft_id=world["draft"]), datetime.now(UTC)
        assert not recovery._one(world["tenant"], seen, recovery._resume, now)  # noqa: SLF001
        _ended(world, minutes=minutes)
        assert _recover(world) == 1
        assert _work(world) == ["failed"] and _status(world) == "rendering"
        since.append(_block(world)[recovery.RECOVERY]["since"])
    assert len(set(since)) == 1  # its deadline counts from the first time, not the last try
    assert (_used(world), _refunds(world), world["vendor"].sent) == (world["used"], 0, 1)


def test_a_new_text_does_not_stop_the_recovery(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    world = _given_up("video", monkeypatch, request)
    _edit(world, world["variant"])
    _later(world, minutes=3)
    world["vendor"].file = True
    assert _recover(world) == 1 and _work(world) == ["succeeded"]
    assert (_status(world), _used(world), _refunds(world)) == ("final_ready", world["used"], 0)


def test_a_result_already_ours_is_only_finished(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    """Its file is kept: no deadline, nothing asked of the vendor."""
    world = _given_up("video", monkeypatch, request)
    world["vendor"].file = True
    executor = PipelineExecutor(world["content"], PipelineStore(), world["adapter"], "seedance")
    context = _context(world)
    data = executor._bring(context, _job(world)[2])  # noqa: SLF001
    with tenant_session(world["tenant"]) as session:
        session.execute(
            text("UPDATE creative_pipeline_steps SET result=CAST(:r AS jsonb) WHERE job_id=:j"),
            {"r": json.dumps(data), "j": world["job"]},
        )
    asked = world["vendor"].asked
    _later(world, days=9)
    assert _recover(world) == 1
    assert _work(world) == [] and _status(world) == "final_ready"
    assert world["vendor"].asked == asked and _refunds(world) == 0


def test_a_result_already_ours_is_not_woken_every_minute(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    """Its run ends without finishing the piece: the same waits as any other try."""
    world = _given_up("video", monkeypatch, request)
    _owner("UPDATE creative_pipeline_steps SET result='{}' WHERE job_id=:j", j=world["job"])
    _later(world, minutes=3)
    now = datetime.now(UTC)
    moved = []
    for minute in range(24):
        moved.append(_recover(world, now + timedelta(minutes=minute)))
        _owner(
            "UPDATE creative_pipeline_runs SET prepared_version=dirty_version WHERE tenant_id=:t",
            t=world["tenant"],
        )
    assert [minute for minute, count in enumerate(moved) if count] == [0, 5, 20]


# -- 2. the file never comes -----------------------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
def test_past_its_deadline_a_lost_final_gives_back_once_and_is_billed_once(
    kind: str, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    world = _given_up(kind, monkeypatch, request)
    with pytest.raises(FailedFinalNotDiscardable):
        _throw_out(world)
    _later(world, hours=25)
    world["vendor"].link = False  # as ModelArk leaves an old video
    assert _recover(world) == 1 and _status(world) == "rendering"
    assert _work(world) == ["failed"]
    assert _job(world)[:2] == ("failed", "final_lost")
    assert (_status(world), _refunds(world)) == ("failed", 1)
    assert _used(world) < world["used"]
    assert [row[0] for row in _spend(world)] == [TOKENS]
    after = _facts(world)
    _twice_at_once(lambda: _tap_video(world))
    assert _tap_video(world) == "expired"
    # the other videos of a gallery or of a video by parts are still coming
    assert _tap(world) == ("inflight" if kind in ("gallery", "video_part") else "expired")
    nightly_maintenance((world["tenant"],))
    assert _recover(world, datetime.now(UTC) + timedelta(days=3)) == 0
    assert _work(world) == [] and _facts(world) == after
    if kind == "video":
        seen = _screen(world, world["piece"], monkeypatch)
        assert not seen.can_retry and seen.note == (
            "No pudimos recuperar tu video final y te devolvimos los 5 segundos. "
            "Para tenerlo, crea la publicación otra vez."
        )
    if kind in ("video", "scene"):  # the others keep siblings on their way
        _throw_out(world)
        assert _facts(world) == after


def test_a_lost_final_charged_again_is_ordered_again(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    """A new text and its approval pay for another final: it is not a lost one."""
    world = _given_up("video", monkeypatch, request)
    _later(world, hours=25)
    assert _recover(world) == 1 and _work(world) == ["failed"]
    assert (_status(world), _used(world)) == ("failed", 0)
    _edit(world, world["variant"])
    _approve(world, world["draft"], world["variant"])
    assert _used(world) == world["used"] and not _block(world).get("final_lost")
    assert [status for _, status in _jobs(world, world["draft"])] == ["failed", "queued"]


@pytest.mark.parametrize(
    ("kind", "days"), [(q.KIND_FINAL, 4), (q.KIND_PREVIEW, 4), (q.KIND_PREVIEW, 0)]
)
def test_only_a_final_is_ever_called_lost(
    kind: str, days: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Any other video that cannot be downloaded fails its try while in time, and past it is
    closed as a lost preview (m-25419940), never as a lost final."""

    def gone(*_a: Any) -> dict[str, Any]:
        raise OSError("the link is gone")

    step = {"result": None, "error": None, "phase": "generation", "step": 0, "request": {}}
    executor = PipelineExecutor(SimpleNamespace(), PipelineStore(), None, "seedance")
    monkeypatch.setattr(executor, "_step", lambda _job: step)
    monkeypatch.setattr(executor, "_recovery", lambda *_a: recovery.Recovery())
    monkeypatch.setattr(executor, "_bring", gone)
    monkeypatch.setattr(executor, "_close_lost", lambda *_a: "final_lost")
    monkeypatch.setattr(executor, "_close_preview_if_lost", lambda *_a: None)
    monkeypatch.setattr(executor, "_close_preview", lambda *_a: "preview_lost")
    job = SimpleNamespace(
        job_id=uuid4(),
        kind=kind,
        tenant_id=uuid4(),
        draft_id=uuid4(),
        revision=1,
        submitted_at=datetime.now(UTC) - timedelta(days=days),
    )
    if kind == q.KIND_FINAL:
        assert executor.finish(job, "cgt-1", "succeeded") == "final_lost"
    elif days:
        assert executor.finish(job, "cgt-1", "succeeded") == "preview_lost"
    else:
        with pytest.raises(OSError):
            executor.finish(job, "cgt-1", "succeeded")


def _down(vendor: Vendor) -> None:
    vendor.down = True


def _missing(vendor: Vendor) -> None:
    vendor.missing = True


def _failed(vendor: Vendor) -> None:
    vendor.status = "failed"


@pytest.mark.parametrize(
    ("answer", "hours", "billed"), [(_down, 25, True), (_missing, 25, True), (_failed, 1, False)]
)
def test_a_final_the_vendor_does_not_have_ends_with_one_refund(
    answer: Callable[[Vendor], None],
    hours: int,
    billed: bool,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    """`finish_failed` says nothing of the video: the vendor's own answer decides. One it
    failed is not billed; with no answer the spend is the estimate, with no tokens."""
    world = _given_up("video", monkeypatch, request)
    _later(world, hours=hours)
    answer(world["vendor"])
    assert _recover(world) == 1 and _work(world) == ["failed"]
    assert _job(world)[1] == ("final_lost" if billed else "failed")
    assert (_status(world), _refunds(world), _used(world)) == ("failed", 1, 0)
    spend = _spend(world)
    assert len(spend) == billed and all(row[0] == 0 and row[1] > Decimal(0) for row in spend)
    assert world["vendor"].sent == 1
    after = _facts(world)
    assert _recover(world, datetime.now(UTC) + timedelta(days=3)) == 0
    assert _work(world) == [] and _facts(world) == after


def _not_found(world: World) -> None:
    """One recovery try the vendor answers with a 404."""
    world["vendor"].missing = True
    _ended(world, hours=1)
    assert _recover(world) == 1 and _work(world) == ["failed"]


@pytest.mark.parametrize("times", [1, 2])
def test_a_task_the_vendor_loses_sight_of_for_a_while_is_still_brought(
    times: int, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    world = _given_up("video", monkeypatch, request)
    for _ in range(times):
        _not_found(world)
        assert _job(world)[:2] == ("failed", "finish_failed")
        assert _recover(world) == 0  # the next one waits its time
    assert (_status(world), _refunds(world), _spend(world)) == ("rendering", 0, [])
    world["vendor"].missing, world["vendor"].file = False, True
    _ended(world, hours=1)
    assert _recover(world) == 1 and _work(world) == ["succeeded"]
    assert (_status(world), _used(world), _refunds(world)) == ("final_ready", world["used"], 0)
    assert len(_spend(world)) == 1 and world["vendor"].sent == 1


def test_three_not_found_in_a_row_are_a_lost_final(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    world = _given_up("video", monkeypatch, request)
    _not_found(world)
    _not_found(world)
    world["vendor"].missing = False  # it knows it again: the count starts over
    _ended(world, hours=1)
    assert _recover(world) == 1 and _work(world) == ["failed"]
    _not_found(world)
    _not_found(world)
    assert (_status(world), _refunds(world), _spend(world)) == ("rendering", 0, [])
    _not_found(world)
    assert _job(world)[:2] == ("failed", "final_lost")
    assert (_status(world), _refunds(world), len(_spend(world))) == ("failed", 1, 1)
    after = _facts(world)
    assert _recover(world, datetime.now(UTC) + timedelta(days=3)) == 0 and _facts(world) == after


def test_the_same_try_counts_its_not_found_once(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    """A worker that dies after counting it asks again on the same try."""
    world = _given_up("video", monkeypatch, request)
    _ended(world, hours=1)
    assert _recover(world) == 1
    for _ in range(3):
        seen = recovery.record_missing(world["tenant"], world["asset"], world["job"])
    assert seen.missing == {1} and not seen.unknown_to_the_vendor()


def test_a_vendor_that_does_not_answer_is_waited_for_until_the_deadline(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    world = _given_up("video", monkeypatch, request)
    _later(world, hours=2)
    world["vendor"].down = True
    assert _recover(world) == 1 and _work(world) == ["interrupted"]
    assert (_status(world), _refunds(world), _spend(world)) == ("rendering", 0, [])
    world["vendor"].down, world["vendor"].file = False, True
    assert _work(world) == ["succeeded"] and _status(world) == "final_ready"


def test_a_piece_thrown_out_before_the_deadline_gets_its_seconds_back_once(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    world = _given_up("video", monkeypatch, request)
    world["content"].reject(
        tenant_id=world["tenant"], draft_id=world["draft"], reason="no", user_id=world["user"]
    )
    assert (_used(world), _refunds(world)) == (world["used"], 0)
    _later(world, hours=25)
    assert _recover(world) == 1 and _work(world) == ["failed"]
    assert (_used(world), _refunds(world), len(_spend(world))) == (0, 1, 1)


@pytest.mark.parametrize("answer", [None, _failed])
def test_a_final_of_a_version_left_behind_is_closed_at_once(
    answer: Callable[[Vendor], None] | None,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    """Its run would never be looked at: nothing is delivered on the new version, and the
    seconds go back on the charge that paid the old one."""
    world = _given_up("video", monkeypatch, request)
    _set_block(world, world["asset"], rendering_at=1.0)  # aged: another version is allowed
    _another(world, world["draft"])
    _deliver(world, world["draft"], uuid4())
    _owner(
        "UPDATE creative_pipeline_runs SET prepared_version=dirty_version WHERE tenant_id=:t",
        t=world["tenant"],
    )
    _later(world, minutes=3)
    world["vendor"].file = True
    if answer is not None:
        answer(world["vendor"])
    assert _recover(world) == 1 and _work(world) == ["failed"]
    assert world["bench"].made == [] and _status(world) == "failed"
    assert (_used(world), _refunds(world), len(_spend(world))) == (0, 1, answer is None)
    assert _recover(world, datetime.now(UTC) + timedelta(days=3)) == 0


# -- 2b. approved again, or given back, while it is being brought ------------------------------


def _sibling(world: World) -> UUID:
    return _rows(
        world["tenant"],
        "SELECT id FROM image_assets WHERE draft_id=:d AND id<>:a AND params ? 'draft'",
        d=world["draft"],
        a=world["asset"],
    )[0][0]


def _fails(world: World, asset: UUID) -> None:
    """The vendor failed that video's final: its seconds go back."""
    _owner(
        "UPDATE creative_jobs j SET status='failed', last_error='failed', finished_at=now(), "
        "vendor_task_id='cgt-' || j.id FROM image_assets a "
        "WHERE a.id=:a AND j.draft_id=a.draft_id AND j.position=a.position",
        a=asset,
    )
    world["content"].repository.set_video_draft(
        tenant_id=world["tenant"], asset_id=asset, changes={"status": "failed", "error": "no salio"}
    )


def _orders(world: World, asset: UUID) -> list[int]:
    """The revisions that ordered that video's final."""
    rows = _rows(
        world["tenant"],
        "SELECT revision FROM creative_pipeline_runs WHERE phase LIKE 'final:' || :a || '%' "
        "ORDER BY revision",
        a=str(asset),
    )
    return [row[0] for row in rows]


def _approved_again(monkeypatch: pytest.MonkeyPatch, request: Any) -> World:
    """A gallery: one final is being brought, the other failed; new text, approved again."""
    world = _given_up("gallery", monkeypatch, request)
    _fails(world, _sibling(world))
    assert _used(world) < world["used"]
    _edit(world, world["variant"])
    _approve(world, world["draft"], world["variant"])
    return world


def test_approving_again_never_orders_a_final_being_brought(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    world = _approved_again(monkeypatch, request)
    assert len(_orders(world, world["asset"])) == 1
    assert len(_orders(world, _sibling(world))) == 2
    assert _used(world) == world["used"]  # only the one that failed is paid again
    _later(world, minutes=3)
    world["vendor"].file = True
    assert _recover(world) == 1 and _work(world) == ["succeeded"]
    assert _status(world) == "final_ready" and world["bench"].made == [world["asset"]]
    assert (_used(world), _refunds(world), world["vendor"].sent) == (world["used"], 0, 1)
    assert len(_spend(world)) == 1


def test_a_final_ordered_again_is_not_touched_by_its_old_order(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    """Two orders of one video, as the approval above used to leave: the old one only
    records what the vendor billed."""
    from qualify_api.creative.queue_dispatch import QueueDispatcher

    monkeypatch.setattr(QueueDispatcher, "_asked_before", staticmethod(lambda *_a: False))
    world = _approved_again(monkeypatch, request)
    assert len(_orders(world, world["asset"])) == 2
    block, used = _block(world), _used(world)
    _ended(world, minutes=61)
    assert _recover(world) == 1 and _work(world) == ["failed"]
    assert _job(world)[:2] == ("failed", "final_lost")
    assert (_block(world), _used(world), _refunds(world)) == (block, used, 0)
    assert [row[0] for row in _spend(world)] == [TOKENS] and world["bench"].made == []
    assert _recover(world, datetime.now(UTC) + timedelta(days=3)) == 0


def _too_old(world: World) -> None:
    for asset in (world["asset"], _sibling(world)):
        _set_block(world, asset, created_at=_stamp() - 8 * 86_400, rendering_at=1.0)


@pytest.mark.parametrize("again", [False, True])
def test_a_tap_never_gives_back_a_final_being_brought(
    again: bool, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    """Its previews are too old, the other video failed, and the pass has just put this one
    back in the queue with its task. `again`: after a new text approved again."""
    if again:
        world = _approved_again(monkeypatch, request)
    else:
        world = _given_up("gallery", monkeypatch, request)
    _fails(world, _sibling(world))
    used = _used(world)
    _too_old(world)
    _later(world, minutes=3)
    assert _recover(world) == 1 and _job(world)[0] == "queued"
    with pytest.raises(service_module.DraftExpired):
        _tap(world)
    assert (_status(world), _refunds(world), _used(world)) == ("rendering", 0, used)
    world["vendor"].file = True
    assert _work(world) == ["succeeded"] and _status(world) == "final_ready"
    assert (_used(world), _refunds(world), world["vendor"].sent) == (used, 0, 1)
    assert len(_spend(world)) == 1


def _given_back(world: World) -> None:
    world["content"].repository.set_video_draft(
        tenant_id=world["tenant"],
        asset_id=world["asset"],
        changes={"status": "failed", "error": "no salio"},
    )


@pytest.mark.parametrize("when", ["at_the_vendor", "being_written"])
def test_a_final_given_back_is_never_delivered(
    when: str, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    """Whoever gave its seconds back while it was on its way: only its spend is recorded."""
    world = _ordered("video", monkeypatch, request)
    world["vendor"].file = True
    if when == "at_the_vendor":
        world["vendor"].down = True
        assert _work(world) == ["interrupted"]
        _given_back(world)
        world["vendor"].down = False
        assert _work(world) == ["failed"] and world["bench"].made == []
    else:
        world["bench"].while_writing = lambda: _given_back(world)
        assert _work(world) == ["succeeded"]
    assert (_status(world), _refunds(world), _used(world)) == ("failed", 1, 0)
    assert [row[0] for row in _spend(world)] == [TOKENS] and world["vendor"].sent == 1
    after = _facts(world)
    assert _work(world) == [] and _facts(world) == after


# -- 3. at the same time -----------------------------------------------------------------------


@pytest.mark.parametrize("ends", ["delivered", "lost"])
def test_two_workers_a_tap_and_a_discard_at_once_move_it_once(
    ends: str,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # the night pass only logs what breaks; an in-process migration may have disabled it
    monkeypatch.setattr("qualify_api.creative.final_review.logger.disabled", False)
    world = _given_up("video", monkeypatch, request)
    _later(world, hours=25 if ends == "lost" else 1)
    world["vendor"].file = ends == "delivered"
    gate = Barrier(5)
    moved: list[int] = []

    def discard() -> None:
        with pytest.raises(FailedFinalNotDiscardable):
            _throw_out(world)

    def go(act: Callable[[], Any]) -> None:
        gate.wait(timeout=30)
        act()

    with ThreadPoolExecutor(max_workers=5) as pool:
        jobs = [
            pool.submit(go, lambda: moved.append(_recover(world))),
            pool.submit(go, lambda: moved.append(_recover(world))),
            pool.submit(go, lambda: _tap_video(world)),
            pool.submit(go, lambda: nightly_maintenance((world["tenant"],))),
            pool.submit(go, discard),
        ]
        for job in jobs:
            job.result(timeout=60)
    assert "creative.night." not in caplog.text
    assert sorted(moved) == [0, 1]
    taken: list[str] = []
    _twice_at_once(lambda: taken.extend(_work(world)))
    assert taken == ["succeeded" if ends == "delivered" else "failed"]
    _work(world)
    assert world["vendor"].sent == 1 and len(_spend(world)) == 1
    if ends == "delivered":
        assert (_status(world), _used(world), _refunds(world)) == ("final_ready", world["used"], 0)
    else:
        assert (_status(world), _used(world), _refunds(world)) == ("failed", 0, 1)


def test_closing_is_whole_or_nothing_and_a_lost_claim_writes_nothing(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    world = _given_up("video", monkeypatch, request)
    _later(world, hours=25)
    refund = recovery.refund_final_in_session

    def broken(*_a: Any, **_k: Any) -> bool:
        raise RuntimeError("no database")

    monkeypatch.setattr(recovery, "refund_final_in_session", broken)
    assert _recover(world) == 1 and _work(world) == ["failed"]
    assert (_status(world), _refunds(world), _spend(world)) == ("rendering", 0, [])
    with pytest.raises(ValueError):
        recovery.close_lost_final(
            tenant_id=world["tenant"],
            draft_id=world["draft"],
            job_id=world["job"],
            claim_token=1,
            asset_id=world["asset"],
            brand_id=world["brand"],
            usage=(),
        )
    monkeypatch.setattr(recovery, "refund_final_in_session", refund)
    _later(world, hours=26)
    assert _recover(world) == 1 and _work(world) == ["failed"]
    assert (_status(world), _refunds(world), len(_spend(world))) == ("failed", 1, 1)


# -- 4. a submission in doubt --------------------------------------------------------------------


def _context(world: World) -> JobContext:
    row = _rows(
        world["tenant"],
        "SELECT revision, position, claim_token FROM creative_jobs WHERE id=:j",
        j=world["job"],
    )[0]
    return JobContext(
        job_id=world["job"],
        tenant_id=world["tenant"],
        draft_id=world["draft"],
        kind=q.KIND_FINAL,
        revision=row[0],
        position=row[1],
        vendor_model=q.SEEDANCE_POOL,
        lane="now",
        vendor_priority=0,
        deadline=None,
        claim_token=row[2],
    )


def _dies_sending(
    kind: str, monkeypatch: pytest.MonkeyPatch, request: Any
) -> tuple[World, SubmissionRecorder]:
    """The process dies between the POST and its answer. Also what would have recorded the
    answer, for one that was only slow."""
    world = _ordered(kind, monkeypatch, request)
    late: list[SubmissionRecorder] = []

    def die() -> None:
        late.append(SubmissionRecorder(_context(world)))
        raise SystemExit

    world["vendor"].while_sending = die
    worker = _worker(world)
    (claim,) = worker.claim_round(1)
    with pytest.raises(SystemExit):
        worker.process(claim)
    world["vendor"].while_sending = None
    assert _step(world) == "submitting" and _job(world)[2] is None
    _owner(
        "UPDATE creative_jobs SET lease_until=now() - interval '1 minute' WHERE id=:j",
        j=world["job"],
    )
    return world, late[0]


def _step(world: World) -> str | None:
    return _rows(
        world["tenant"],
        "SELECT error FROM creative_pipeline_steps WHERE job_id=:j",
        j=world["job"],
    )[0][0]


@pytest.mark.parametrize("kind", KINDS)
def test_a_submission_in_doubt_gives_its_seconds_back_at_twenty_minutes(
    kind: str, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    world, _late = _dies_sending(kind, monkeypatch, request)
    now = datetime.now(UTC)
    assert _recover(world, now + timedelta(minutes=21)) == 0  # a worker still holds it
    assert _work(world) == [] and _status(world) == "rendering"
    assert _recover(world, now + timedelta(minutes=19)) == 0
    assert _refunds(world) == 0
    assert _recover(world, now + timedelta(minutes=21)) == 1
    assert _work(world) == []
    assert (_status(world), _refunds(world)) == ("failed", 1)
    assert _block(world)["failure_reason"] == "submission_uncertain"
    assert _tap_video(world) == "uncertain"
    after = _facts(world)
    # its fence ends: the job comes back to the worker and is still never sent
    _owner(
        "UPDATE creative_jobs SET not_before=now() - interval '1 minute' WHERE id=:j",
        j=world["job"],
    )
    assert _work(world) == ["failed"]
    assert _recover(world, now + timedelta(days=4)) == 0
    assert _facts(world) == after and world["vendor"].sent == 1


def test_an_answer_that_was_only_slow_is_followed_as_any_other(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    world, late = _dies_sending("video", monkeypatch, request)
    assert _work(world) == []  # its lease ran out: it is back in the queue
    with pytest.raises(RuntimeError):
        late.created("cgt-late")
    world["vendor"].file = True
    assert _recover(world, datetime.now(UTC) + timedelta(minutes=30)) == 0
    assert _work(world) == ["succeeded"]
    assert (_status(world), _used(world), _refunds(world)) == ("final_ready", world["used"], 0)
    assert len(_spend(world)) == 1 and world["vendor"].sent == 1


@pytest.mark.parametrize("answer", [None, _failed, _missing])
def test_a_task_that_turns_up_after_the_refund_is_only_billed(
    answer: Callable[[Vendor], None] | None,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    world, late = _dies_sending("video", monkeypatch, request)
    _work(world)
    _recover(world, datetime.now(UTC) + timedelta(minutes=21))
    _work(world)
    assert (_status(world), _refunds(world), _used(world)) == ("failed", 1, 0)
    with pytest.raises(RuntimeError):
        late.created("cgt-late")
    world["vendor"].file = True
    if answer is not None:
        answer(world["vendor"])
    assert _work(world) == ["failed"]
    assert (_status(world), _refunds(world), _used(world)) == ("failed", 1, 0)
    assert [row[0] for row in _spend(world)] == ([TOKENS] if answer is None else [])
    assert world["bench"].made == [] and _tap_video(world) == "uncertain"
    after = _facts(world)
    assert _work(world) == [] and _facts(world) == after


# -- 5. what a tap answers and the screen offers --------------------------------------------------


def test_the_screen_says_a_recovery_is_on_its_way(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    world = _given_up("scene", monkeypatch, request)
    _set_block(world, world["asset"], rendering_at=1.0)
    view = world["content"].clip_final_view(tenant_id=world["tenant"], clip_id=world["piece"])
    assert (view.state, view.owner_text, view.can_retry) == ("waiting", COMING, False)
    assert _tap(world) == "inflight"


@pytest.mark.parametrize("kind", ["video", "scene", "video_part"])
def test_a_final_somebody_still_has_offers_no_tap_however_old(
    kind: str, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    """The vendor does not answer for more than twenty minutes."""
    world = _ordered(kind, monkeypatch, request)
    world["vendor"].down = True
    assert _work(world) == ["interrupted"]
    _set_block(world, world["asset"], rendering_at=1.0)
    before = _facts(world)
    if kind == "video":
        seen = _screen(world, world["piece"], monkeypatch)
        assert seen.rendering and not seen.can_retry
        params = world["content"].video_drafts_state(
            tenant_id=world["tenant"], draft_id=world["draft"]
        )[1]
        assert params[0]["draft"]["final_recovering"] is True
    elif kind == "scene":
        view = world["content"].clip_final_view(tenant_id=world["tenant"], clip_id=world["piece"])
        assert view.state == "waiting" and not view.can_retry
    assert _tap(world) == "inflight" and _facts(world) == before


def test_a_retry_says_what_it_did(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    world = _ordered("video", monkeypatch, request)
    world["vendor"].status = "failed"
    assert _work(world) == ["failed"] and _status(world) == "failed"
    assert _tap(world) == "created" and _tap(world) == "inflight"


@pytest.mark.parametrize(("tries", "said"), [(0, "resumed"), (MAX_FINAL_ATTEMPTS, "exhausted")])
def test_the_file_we_have_is_finished_three_times_at_most(
    tries: int, said: str, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    world = _ordered("video", monkeypatch, request)
    world["vendor"].file = True
    _work(world)
    _set_block(world, world["asset"], status="failed", error="no salio", final_local_retries=tries)
    assert _screen(world, world["piece"], monkeypatch).can_retry is (said == "resumed")
    assert _tap(world) == said


def test_a_part_approved_with_nothing_charged_is_never_ordered(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    """Approved while its Clip could have no final: the worker would refuse it."""
    world = _ordered("scene", monkeypatch, request)
    _owner("DELETE FROM creative_jobs WHERE id=:j", j=world["job"])
    _set_block(world, world["asset"], status="draft")
    _owner(
        "UPDATE creation_charges SET videos=0, video_seconds=0, videos_charged_at=NULL, "
        "videos_period_month=NULL WHERE draft_id=:d",
        d=world["draft"],
    )
    view = world["content"].clip_final_view(tenant_id=world["tenant"], clip_id=world["piece"])
    assert not view.can_retry
    assert _tap_video(world) == "blocked" and _tap(world) == "blocked"
    assert _jobs(world, world["draft"]) == []


def test_the_worker_runs_the_recovery_even_if_the_nightly_pass_breaks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from qualify_api.creative import final_review
    from qualify_api.creative.worker.__main__ import _night_preparation

    seen: list[Any] = []

    def broken(_tenants: Any) -> int:
        raise RuntimeError("night")

    monkeypatch.setattr(final_review, "nightly_maintenance", broken)
    monkeypatch.setattr(recovery, "recover_finals", lambda tenants: seen.append(tenants))
    tenant = uuid4()
    _night_preparation(lambda: seen.append("prepared"), (tenant,))()
    assert seen == [(tenant,), "prepared"]


def test_one_final_that_breaks_never_stops_the_others(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    world = _given_up("gallery", monkeypatch, request)
    _later(world, minutes=3)
    real, calls = recovery._one, []  # noqa: SLF001

    def one(tenant: UUID, row: Any, act: Any, now: datetime) -> bool:
        calls.append(row.id)
        real(tenant, SimpleNamespace(id=row.id, draft_id="nope"), act, now)
        return real(tenant, row, act, now)

    monkeypatch.setattr(recovery, "_one", one)
    assert _recover(world) == 1 and calls == [world["job"]]


_OLD_PREVIEW = 1_000_000.0
_PART_WORDS = {
    "lost": lost_part_text(given_back=True),
    "lost_not_given_back": lost_part_text(given_back=False),
    "exhausted": closed_final_text(given_back=True),
    "blocked": closed_final_text(given_back=True),
    "cancelled": closed_final_text(given_back=True),
    "uncertain": UNCERTAIN_VIDEO_TEXT,
    "expired": CHILD_EXPIRED_TEXT,
    "expired_unsettled": CHILD_EXPIRED_UNSETTLED_TEXT,
    "lost_and_expired_unsettled": CHILD_EXPIRED_UNSETTLED_TEXT,
}
#: state of one part -> whether the video offers «Intentar de nuevo»
_PART_BUTTON = {
    "coming": False,
    "lost": False,
    "lost_not_given_back": False,
    "retryable": True,
    "exhausted": False,
    "uncertain": False,
    "cancelled": False,
    "expired": False,
    "expired_unsettled": True,
    "lost_and_expired_unsettled": True,
    "blocked": False,
}


def _part_is(world: World, case: str) -> None:
    """Put the first part of the video by parts in the state `case` names."""
    job, tenant = world["job"], world["tenant"]
    if case == "coming":
        return
    _owner(
        "UPDATE creative_jobs SET status='failed', last_error='failed', vendor_task_id='cgt-t' "
        "WHERE id=:j",
        j=job,
    )
    changes: dict[str, Any] = {"status": "failed", "error": "boom"}
    if case.startswith("lost"):
        changes.update(error=FINAL_LOST_TEXT, **{FINAL_LOST: True})
    elif case == "exhausted":
        _owner(
            "UPDATE creative_jobs SET final_attempt=:a WHERE id=:j",
            a=MAX_FINAL_ATTEMPTS - 1,
            j=job,
        )
    elif case == "uncertain":
        changes.update(error=UNCERTAIN_VIDEO_TEXT)
    elif case == "cancelled":
        changes.update(failure_reason="cancelled")
    elif case == "expired":
        changes.update(created_at=_OLD_PREVIEW)
    elif case == "blocked":
        _owner("UPDATE creative_jobs SET last_error='other' WHERE id=:j", j=job)
    if case == "expired_unsettled":  # never ordered again, still charged
        changes = {"status": "draft", "error": None, "created_at": _OLD_PREVIEW}
    _set_block(world, world["asset"], **changes)
    if case == "lost_and_expired_unsettled":
        other = _rows(
            tenant,
            "SELECT a.id FROM image_assets a JOIN content_drafts d ON d.id=a.draft_id "
            "WHERE d.parent_draft_id=:p AND d.id<>:d AND a.params ? 'draft' "
            "ORDER BY d.part_index LIMIT 1",
            p=world["piece"],
            d=world["draft"],
        )[0][0]
        world["other"] = other
        _set_block(world, other, status="draft", error=None, created_at=_OLD_PREVIEW)


def _parts_facts(world: World) -> tuple[Any, ...]:
    return (
        _used(world),
        _rows(
            world["tenant"],
            "SELECT count(*), count(*) FILTER (WHERE status IN ('queued','claimed')) "
            "FROM creative_jobs WHERE kind='final'",
        )[0],
    )


@pytest.mark.parametrize("case", list(_PART_BUTTON))
def test_a_video_by_parts_offers_the_retry_only_when_the_tap_does_something(
    case: str, monkeypatch: pytest.MonkeyPatch, request: Any
) -> None:
    """m-25419928: one row per state of a part: button or not, the words, and the tap."""
    from Qualify import creative_provider as provider

    world = _ordered("parts", monkeypatch, request)
    content, tenant, parent = world["content"], world["tenant"], world["piece"]
    monkeypatch.setattr(provider, "production_content_service", lambda: content)
    _part_is(world, case)
    if case == "lost_not_given_back":  # the ledger records no refund: none is claimed
        monkeypatch.setattr(content, "_finals_given_back", lambda *_a: False)
    elif case in ("lost", "lost_and_expired_unsettled", "cancelled", "blocked", "exhausted"):
        content._refund_final_part(tenant, world["draft"], "lost", (world["asset"],))  # noqa: SLF001

    before = provider.final_video_state(tenant, parent)
    assert before.can_retry is _PART_BUTTON[case]
    if case in _PART_WORDS:
        assert before.note == _PART_WORDS[case]
    assert ("se llegó a pedir" in before.note) is (case == "retryable")
    facts = _parts_facts(world)
    content.retry_final(tenant_id=tenant, draft_id=parent)  # never raises, also a stale tap
    after = provider.final_video_state(tenant, parent)
    if before.can_retry:  # a button whose tap moves and shows nothing is the bug
        assert _parts_facts(world) != facts and (after.note, after.can_retry) != (
            before.note,
            before.can_retry,
        )
    else:
        assert _parts_facts(world) == facts
        assert (after.note, after.can_retry) == (before.note, False)
    if case == "expired_unsettled":
        assert (after.note, after.can_retry) == (CHILD_EXPIRED_TEXT, False)
    if case == "lost_and_expired_unsettled":
        assert (after.note, after.can_retry) == (lost_part_text(given_back=True), False)
    if case.endswith("expired_unsettled"):  # what was due is given back once
        once = _used(world)
        content.retry_final(tenant_id=tenant, draft_id=parent)
        assert once < facts[0] and _used(world) == once
