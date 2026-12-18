"""The covers and videos of «Más reels revisados» kept in R2 (`qualify_api.referentes.
reel_keep`, m-25205412), offline: the run is R4's real `reel_runs.run` over
`MemoryReelRunStore`, the vendor and Claude are scripted, the networks' CDN is ONE
`httpx.MockTransport` (covers and synthetic PyAV MP4s), R2 an in-memory bucket behind the
real `PublicObjectGate`, and the shared analysis the real worker over
`InMemoryAnalysisStore` with its describe step forced off.

Pins, per the ticket: a reviewed reel keeps its cover after the CDN link dies; the copy
spends no ScrapeCreators credit and makes no model call; a second pass downloads nothing;
two businesses only ever copy their own reels (a shared reel is ONE object); an old reel
with no copy keeps the placeholder; the videos go to the download-only lane (a link older
than 20 h is skipped without a request); the `--all-tenants` service keeps the reviewed
reels after an `ok` run and a `--tenant` worker does not; an idea left without a copy is
logged once; and the CLI (option B) only touches the business it names."""

from __future__ import annotations

import io
import logging
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import IO, Any
from uuid import UUID, uuid4

import av
import httpx
import numpy as np
import pytest
from PIL import Image
from qualify_shared.objects.gate import ObjectNotFound, StoredObject
from qualify_shared.objects.public import PublicObjectGate, reel_cover_key

from qualify_api.claude_tools import CallStats
from qualify_api.referentes import (
    MemoryReferentesRepository,
    NewDiscoveredAccount,
    NewDiscoveryPhase,
    reel_keep,
    reel_worker,
    reels_ai,
)
from qualify_api.referentes import ai as review_ai
from qualify_api.referentes import reel_analysis_worker as w
from qualify_api.referentes import reel_runs as rr
from qualify_api.referentes.reel_analysis import stored_sources
from qualify_api.referentes.reel_analysis_store import InMemoryAnalysisStore
from qualify_api.referentes.reel_analysis_types import ANALYSIS_VERSION, STATUS_QUEUED
from qualify_api.referentes.reel_covers import MemoryCoverStore, copy_idea_covers
from qualify_api.referentes.reel_store import STATUS_OK, Idea, MemoryReelRunStore
from qualify_api.referentes.reels_ai import ReelReview, ReelToReview
from qualify_api.referentes.reviewed_reels import MemoryReviewedReelsStore, reviewed_reels

NOW = 1_800_000_000.0
DAY = 24 * 3600
TENANT_A = UUID("a0000000-0000-4000-8000-0000000000a1")
TENANT_B = UUID("b0000000-0000-4000-8000-0000000000b2")
BRIEF = review_ai.BrandBrief(handle="heladeria", rubro=("heladería",))
CDN_HOST = "scontent-bog1-1.cdninstagram.com"


def _jpeg() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (1080, 1920), (240, 180, 60)).save(out, "JPEG", quality=90)
    return out.getvalue()


def _mp4(seconds: float = 1.0, fps: int = 30) -> bytes:
    """A synthetic H.264 MP4 — no real reel."""
    out = io.BytesIO()
    with av.open(out, "w", format="mp4") as sink:
        video = sink.add_stream("libx264", rate=fps, options={"preset": "ultrafast"})
        video.width, video.height, video.pix_fmt = 64, 112, "yuv420p"
        for i in range(int(seconds * fps)):
            pixels = np.full((112, 64, 3), (7 * i) % 255, dtype=np.uint8)
            for packet in video.encode(av.VideoFrame.from_ndarray(pixels, format="rgb24")):
                sink.mux(packet)
        for packet in video.encode():
            sink.mux(packet)
    return out.getvalue()


PICTURE, CLIP = _jpeg(), _mp4()


def _cover_url(reel_id: str) -> str:
    """An Instagram cover URL: signed, `oe` = hex epoch, alive 4 days after the read."""
    return f"https://{CDN_HOST}/v/t51.2885-15/{reel_id}.jpg?oe={int(NOW + 4 * DAY):X}&_nc_sid=1"


def _reel(handle: str, reel_id: str, days_ago: float, views: int) -> dict[str, Any]:
    return {
        "id": reel_id,
        "network": "instagram",
        "handle": handle,
        "url": f"https://www.instagram.com/reel/{reel_id}/",
        "caption": f"helado de yogur {reel_id}",
        "cover": _cover_url(reel_id),
        "takenAt": NOW - days_ago * DAY,
        "views": views,
        "likes": views // 10,
        "comments": 1,
        "shares": None,
        "saves": None,
        "seconds": 12,
        "sound": "Audio original",
        "video": f"https://{CDN_HOST}/o1/v/t16/{reel_id}.mp4",
    }


def _feed(handle: str, prefix: str) -> list[dict[str, Any]]:
    """20 candidates: 8 become ideas, 12 are «Más reels revisados»."""
    return [_reel(handle, f"{prefix}{n:02d}", 2 + n, 50_000 - n * 1_000) for n in range(20)]


FEEDS = {"heladosdonde": _feed("heladosdonde", "A"), "otraheladeria": _feed("otraheladeria", "B")}


@dataclass
class Vendor:
    lists: int = 0

    def fetch(self, network: str, handle: str, **_: Any) -> list[dict[str, Any]]:
        self.lists += 1
        return [dict(r) for r in FEEDS[handle]]

    def transcribe(self, reel: dict[str, Any], client: Any) -> str:
        return ""


@dataclass
class Claude:
    """Keeps every reel: the ideas are the 8 most viewed, the rest are reviewed reels."""

    reviewed: list[str] = field(default_factory=list)

    def review(self, brief: Any, batch: list[ReelToReview], **_: Any) -> tuple[list, CallStats]:
        self.reviewed += [r.id for r in batch]
        answers = [
            ReelReview(id=r.id, fits=True, reason="ok", format="receta", affinity="producto")
            for r in batch
        ]
        return answers, CallStats(reels_ai.REVIEW_MODEL, None, 1000, 100)


class Clock:
    def __init__(self) -> None:
        self.moment = NOW

    def __call__(self) -> float:
        return self.moment

    def at(self) -> datetime:
        return datetime.fromtimestamp(self.moment, UTC)


class Bucket:
    """R2: what was PUT, in order."""

    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}
        self.puts: list[str] = []

    def put(self, key: str, fileobj: IO[bytes], content_type: str) -> None:
        self.puts.append(key)
        self.objects[key] = (fileobj.read(), content_type)

    def open(self, key: str) -> IO[bytes]:
        if key not in self.objects:
            raise ObjectNotFound(key)
        return io.BytesIO(self.objects[key][0])

    def size(self, key: str) -> int:
        if key not in self.objects:
            raise ObjectNotFound(key)
        return len(self.objects[key][0])

    def open_range(self, key: str, start: int, end: int) -> IO[bytes]:
        return io.BytesIO(self.objects[key][0][start : end + 1])

    def list_prefix(self, prefix: str) -> Iterator[StoredObject]:
        for key, (data, _) in sorted(self.objects.items()):
            if key.startswith(prefix):
                yield StoredObject(key, len(data))

    def delete_keys(self, keys: Sequence[str]) -> None:
        for key in keys:
            self.objects.pop(key, None)


class Cdn:
    """The networks' CDN: a cover for `.jpg`, a synthetic MP4 for `.mp4`."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        name = request.url.path.rsplit("/", 1)[-1]
        self.asked.append(name)
        if name.endswith(".mp4"):
            return httpx.Response(200, headers={"content-type": "video/mp4"}, content=CLIP)
        return httpx.Response(200, headers={"content-type": "image/jpeg"}, content=PICTURE)

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handler), follow_redirects=False)


class NoDescribe:
    """A describe step that must never run: the copies are download-only."""

    calls = 0

    def __call__(self, job: Any) -> Any:
        NoDescribe.calls += 1
        raise AssertionError("the copies never call a model")


@dataclass
class World:
    store: MemoryReelRunStore
    covers: MemoryCoverStore
    repo: MemoryReferentesRepository
    library: MemoryReviewedReelsStore
    analyses: InMemoryAnalysisStore
    vendor: Vendor
    claude: Claude
    clock: Clock
    bucket: Bucket
    gate: PublicObjectGate
    cdn: Cdn
    client: httpx.Client
    worker: w.Worker


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    store, bucket, cdn, clock = MemoryReelRunStore(), Bucket(), Cdn(), Clock()
    repo = MemoryReferentesRepository()
    analyses = InMemoryAnalysisStore()
    gate = PublicObjectGate(bucket)
    work = tmp_path / "work"
    work.mkdir()
    NoDescribe.calls = 0
    with cdn.client() as client:
        yield World(
            store=store,
            covers=MemoryCoverStore(store),
            repo=repo,
            library=MemoryReviewedReelsStore(store, repo),
            analyses=analyses,
            vendor=Vendor(),
            claude=Claude(),
            clock=clock,
            bucket=bucket,
            gate=gate,
            cdn=cdn,
            client=client,
            worker=w.Worker(
                queue=analyses,
                gate=gate,
                describe=NoDescribe(),  # forced off by the copies
                http=client,
                clock=clock.at,
                temp_root=str(work),
                renew_every=0.05,
                fleet_cap=1500,
            ),
        )


def _brand(world: World, tenant: UUID, handle: str = "heladosdonde") -> UUID:
    brand = uuid4()
    world.repo.add_brand(tenant_id=tenant, brand_id=brand)
    world.repo.save_phase(
        NewDiscoveryPhase(
            tenant_id=tenant,
            brand_id=brand,
            phase_key="sector",
            algorithm_version=1,
            seed_signature="s",
            seed={"handle": "heladeria", "terms": ["heladería"], "hashtags": []},
            title="Sector",
            accounts=(NewDiscoveredAccount(network="instagram", handle=handle, card={}),),
        )
    )
    world.repo.set_label(
        tenant_id=tenant,
        brand_id=brand,
        network="instagram",
        handle=handle,
        label="referente",
        labeled_by=None,
    )
    return brand


def _ideas_hook(world: World) -> rr.IdeaAnalyzer:
    """The production hook's cover half (the ideas' own copies), with the test's doors."""

    def hook(tenant: UUID, brand: UUID, run_id: UUID, sources: Any) -> Decimal:
        copy_idea_covers(
            tenant,
            run_id,
            sources,
            gate=world.gate,
            store=world.covers,
            client=world.client,
            clock=world.clock,
        )
        return Decimal("0")

    return hook


def _run(world: World, tenant: UUID, brand: UUID, *, trigger: str = "weekly") -> rr.RunOutcome:
    queued = rr.enqueue_run(tenant, brand, trigger, store=world.store, clock=world.clock)
    return rr.run(
        tenant,
        queued.id,
        store=world.store,
        repository=world.repo,
        brief=lambda t, b: BRIEF,
        api_key="k",
        fetch=world.vendor.fetch,
        transcribe_fetch=world.vendor.transcribe,
        review=world.claude.review,
        analyze=_ideas_hook(world),
        clock=world.clock,
        sleep=lambda seconds: None,
    )


def _keep(
    world: World, tenant: UUID, brand: UUID, run_id: UUID, **kwargs: Any
) -> reel_keep.KeepReport:
    kwargs.setdefault("ideas", False)
    return reel_keep.keep_shown(
        tenant,
        brand,
        run_id,
        worker=world.worker,
        gate=world.gate,
        cover_store=world.covers,
        client=world.client,
        clock=world.clock,
        store=world.store,
        library=world.library,
        **kwargs,
    )


def _shown(world: World, tenant: UUID, brand: UUID) -> Any:
    return reviewed_reels(
        tenant, brand, store=world.store, library=world.library, now=world.clock.at()
    )


# --------------------------------------------------------------------------------------
# covers
# --------------------------------------------------------------------------------------


def test_a_reviewed_reel_keeps_its_cover_after_the_cdn_link_expires(world: World) -> None:
    brand = _brand(world, TENANT_A)
    outcome = _run(world, TENANT_A, brand)
    page = _shown(world, TENANT_A, brand)
    assert outcome.status == STATUS_OK and len(page.ideas) == 8 and len(page.more) == 12
    assert all(m.reel.cover_r2_key is None for m in page.more)  # before: CDN links only

    report = _keep(world, TENANT_A, brand, outcome.run_id)

    assert (report.covers.ideas, report.covers.copied, report.covers.failed) == (12, 12, 0)
    world.clock.moment += 6 * DAY  # every CDN link has died
    page = _shown(world, TENANT_A, brand)
    for item in page.more:
        key = reel_cover_key("instagram", item.reel.reel_id)
        assert item.reel.cover_r2_key == key and key in world.bucket.objects
    # the same 30-day retention as the ideas' covers: their date is the copy's
    assert {world.covers.used[("instagram", m.reel.reel_id)] for m in page.more} == {
        datetime.fromtimestamp(NOW, UTC)
    }


def test_the_copies_spend_no_credit_and_call_no_model(world: World) -> None:
    brand = _brand(world, TENANT_A)
    outcome = _run(world, TENANT_A, brand)
    lists, reviewed = world.vendor.lists, list(world.claude.reviewed)

    report = _keep(world, TENANT_A, brand, outcome.run_id, download_now=2)

    assert world.vendor.lists == lists and world.claude.reviewed == reviewed
    assert report.videos.downloaded == 2 and NoDescribe.calls == 0
    # only the networks' CDN was asked: covers and videos, nothing else
    assert all(name.endswith((".jpg", ".mp4")) for name in world.cdn.asked)


def test_a_second_pass_downloads_nothing_already_copied(world: World) -> None:
    brand = _brand(world, TENANT_A)
    outcome = _run(world, TENANT_A, brand)
    _keep(world, TENANT_A, brand, outcome.run_id, download_now=50)
    asked, puts = list(world.cdn.asked), list(world.bucket.puts)

    world.clock.moment += 3600
    again = _keep(world, TENANT_A, brand, outcome.run_id, download_now=50)

    assert world.cdn.asked == asked and world.bucket.puts == puts  # no download, no PUT
    assert (again.covers.reused, again.covers.copied) == (12, 0)
    assert (again.videos.stored, again.videos.downloaded, again.videos.queued) == (12, 0, 0)


def test_two_businesses_only_copy_their_own_reels(world: World) -> None:
    brand_a = _brand(world, TENANT_A, "heladosdonde")
    brand_b = _brand(world, TENANT_B, "otraheladeria")
    run_a, run_b = _run(world, TENANT_A, brand_a), _run(world, TENANT_B, brand_b)
    world.cdn.asked.clear()

    _keep(world, TENANT_A, brand_a, run_a.run_id, download_now=50)

    touched = {name.split(".")[0] for name in world.cdn.asked}
    assert touched and all(name.startswith("A") for name in touched)
    b_reels = [m.reel for m in _shown(world, TENANT_B, brand_b).more]
    assert all(r.cover_r2_key is None for r in b_reels)
    assert not stored_sources(
        TENANT_B, [(r.network, r.reel_id) for r in b_reels], store=world.analyses
    )

    _keep(world, TENANT_B, brand_b, run_b.run_id)
    assert all(m.reel.cover_r2_key for m in _shown(world, TENANT_B, brand_b).more)


def test_two_businesses_showing_the_same_reel_write_one_object(world: World) -> None:
    brand_a, brand_b = _brand(world, TENANT_A), _brand(world, TENANT_B)
    run_a, run_b = _run(world, TENANT_A, brand_a), _run(world, TENANT_B, brand_b)

    _keep(world, TENANT_A, brand_a, run_a.run_id)
    puts = list(world.bucket.puts)
    second = _keep(world, TENANT_B, brand_b, run_b.run_id)

    assert world.bucket.puts == puts and second.covers.reused == 12
    assert len(puts) == len(set(puts))


def test_an_old_reel_without_a_copy_keeps_its_placeholder(world: World) -> None:
    """Out of scope: a cover already dead before the change is not recovered — the copy
    skips it (no request) and the card keeps today's notice."""
    brand = _brand(world, TENANT_A)
    outcome = _run(world, TENANT_A, brand)
    world.clock.moment += 5 * DAY  # the covers' `oe` has passed
    world.cdn.asked.clear()

    report = _keep(world, TENANT_A, brand, outcome.run_id)

    assert (report.covers.skipped, report.covers.copied, report.covers.failed) == (12, 0, 0)
    assert not any(name.endswith(".jpg") for name in world.cdn.asked)
    assert all(m.reel.cover_r2_key is None for m in _shown(world, TENANT_A, brand).more)


# --------------------------------------------------------------------------------------
# videos
# --------------------------------------------------------------------------------------


def test_the_videos_go_to_the_download_only_lane(world: World) -> None:
    brand = _brand(world, TENANT_A)
    outcome = _run(world, TENANT_A, brand)

    report = _keep(world, TENANT_A, brand, outcome.run_id, download_now=3)

    v = report.videos
    assert (v.reels, v.downloaded, v.queued, v.skipped, v.failed) == (12, 3, 9, 0, 0)
    more = [m.reel for m in _shown(world, TENANT_A, brand).more]
    stored = stored_sources(TENANT_A, [(r.network, r.reel_id) for r in more], store=world.analyses)
    assert len(stored) == 3
    for (network, reel_id), analysis_id in stored.items():
        row = world.analyses.get(analysis_id)
        # provenance: the reel and the pipeline version; 30-day retention; no model
        assert (row.network, row.post_id, row.analysis_version) == (
            network,
            reel_id,
            ANALYSIS_VERSION,
        )
        assert row.source_key in world.bucket.objects and row.source_sha256
        assert row.source_purge_after == world.clock.at() + timedelta(days=30)
        assert row.status == STATUS_QUEUED and row.model_id is None
    # the other 9 wait in the queue with the link just read: the service drains them
    queued = [world.analyses.get_by_key("instagram", r.reel_id, ANALYSIS_VERSION) for r in more]
    assert sum(1 for row in queued if row and row.pending_video_url) == 9


def test_a_video_link_older_than_20_hours_is_skipped_without_a_request(world: World) -> None:
    brand = _brand(world, TENANT_A)
    outcome = _run(world, TENANT_A, brand)
    world.clock.moment += 21 * 3600
    world.cdn.asked.clear()

    report = _keep(world, TENANT_A, brand, outcome.run_id, download_now=50)

    assert report.videos.skipped == 12 and report.videos.queued == 0
    assert not any(name.endswith(".mp4") for name in world.cdn.asked)


def test_stored_sources_reads_the_newest_unpurged_copy() -> None:
    store = InMemoryAnalysisStore()
    at = datetime.fromtimestamp(NOW, UTC)
    source = rr.IdeaSource(
        network="instagram",
        post_id="DABC1",
        post_url="https://www.instagram.com/reel/DABC1/",
        video_url=f"https://{CDN_HOST}/a.mp4",
    )
    old, _ = store.ensure(source, ANALYSIS_VERSION - 1, at)
    new, _ = store.ensure(source, ANALYSIS_VERSION, at + timedelta(minutes=1))
    assert stored_sources(TENANT_A, [("instagram", "DABC1")], store=store) == {}
    store.put(replace(old, source_key="k-old"))
    store.put(replace(new, source_key="k-new", created_at=at + timedelta(minutes=1)))
    assert stored_sources(TENANT_A, [("instagram", "DABC1")], store=store) == {
        ("instagram", "DABC1"): new.id
    }
    store.put(replace(store.get(new.id), source_purged_at=at))
    assert stored_sources(TENANT_A, [("instagram", "DABC1")], store=store) == {
        ("instagram", "DABC1"): old.id
    }


# --------------------------------------------------------------------------------------
# the worker: --all-tenants keeps them, --tenant does not
# --------------------------------------------------------------------------------------


def _fake_outcome(status: str = STATUS_OK, **kw: Any) -> rr.RunOutcome:
    return rr.RunOutcome(run_id=uuid4(), status=status, **kw)


def test_the_all_tenants_run_keeps_the_reviewed_reels(monkeypatch: pytest.MonkeyPatch) -> None:
    brand, calls = uuid4(), []
    outcome = _fake_outcome()
    monkeypatch.setattr(rr, "run", lambda *a, **k: outcome)
    record = type("R", (), {"brand_id": brand})()
    monkeypatch.setattr(
        rr, "default_store", lambda: type("S", (), {"get_run": lambda *a: record})()
    )
    monkeypatch.setattr(w, "default_worker", lambda **_: w.Worker(queue=None, gate=None))
    monkeypatch.setattr(reel_keep, "keep_shown", lambda *a, **k: calls.append((a, k)))

    assert reel_worker.production_run(TENANT_A, outcome.run_id) is outcome

    ((args, kwargs),) = calls
    assert args == (TENANT_A, brand, outcome.run_id)
    assert kwargs["ideas"] is False and kwargs["download_now"] == 0
    assert kwargs["worker"].describe is None


@pytest.mark.parametrize(
    "outcome",
    [
        _fake_outcome("check_failed"),
        _fake_outcome(ran=False),
        _fake_outcome(recorded=False),
    ],
)
def test_a_run_that_did_not_end_ok_keeps_nothing(monkeypatch, outcome) -> None:
    calls: list[Any] = []
    monkeypatch.setattr(rr, "run", lambda *a, **k: outcome)
    monkeypatch.setattr(reel_worker, "production_reviewed_hook", lambda *a: calls.append(a))
    reel_worker.production_run(TENANT_A, outcome.run_id)
    assert calls == []


def test_a_tenant_worker_keeps_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[Any] = []
    outcome = _fake_outcome()
    monkeypatch.setattr(rr, "run", lambda *a, **k: outcome)
    monkeypatch.setattr(reel_worker, "production_reviewed_hook", lambda *a: calls.append(a))
    monkeypatch.setattr(reel_keep, "keep_shown", lambda *a, **k: calls.append(a))
    reel_worker.scoped_run(TENANT_A, outcome.run_id)
    assert calls == []


def test_a_failing_keep_never_changes_the_run(monkeypatch: pytest.MonkeyPatch, caplog) -> None:
    outcome = _fake_outcome()
    monkeypatch.setattr(rr, "run", lambda *a, **k: outcome)

    def broken() -> Any:
        raise RuntimeError("database down")

    monkeypatch.setattr(rr, "default_store", broken)
    with caplog.at_level(logging.ERROR):
        assert reel_worker.production_run(TENANT_A, outcome.run_id) is outcome
    assert "reviewed reels were not kept" in caplog.text


# --------------------------------------------------------------------------------------
# the record of ideas left without a copy
# --------------------------------------------------------------------------------------


def test_an_idea_without_a_copy_after_20_hours_is_logged_once(world: World, caplog) -> None:
    brand = _brand(world, TENANT_A)
    _run(world, TENANT_A, brand)
    world.clock.moment += 21 * 3600
    rr._LOST_LOGGED.clear()

    with caplog.at_level(logging.WARNING, logger=rr.__name__):
        view = rr.view(TENANT_A, brand, store=world.store, now=world.clock.at())
        rr.view(TENANT_A, brand, store=world.store, now=world.clock.at())

    lines = [r.getMessage() for r in caplog.records if "reels.idea.no_source" in r.getMessage()]
    assert len(lines) == len(view.ideas) == 8  # once per idea, not once per read
    assert all(f"tenant_id={TENANT_A}" in line and "link_age_h=21.0" in line for line in lines)


def test_an_idea_with_its_copy_or_a_fresh_link_is_not_logged(world: World, caplog) -> None:
    brand = _brand(world, TENANT_A)
    _run(world, TENANT_A, brand)
    rr._LOST_LOGGED.clear()
    with caplog.at_level(logging.WARNING, logger=rr.__name__):
        view = rr.view(TENANT_A, brand, store=world.store, now=world.clock.at())  # fresh
        world.clock.moment += 21 * 3600
        kept = [replace(i, source_available=True, can_replicate=True) for i in view.ideas]
        assert rr.log_lost_copies(TENANT_A, brand, kept, world.clock.at()) == []
    assert "reels.idea.no_source" not in caplog.text
    assert isinstance(view.ideas[0], Idea)


# --------------------------------------------------------------------------------------
# the CLI (option B)
# --------------------------------------------------------------------------------------


def test_the_cli_keeps_only_the_named_business(capsys) -> None:
    brand_1, brand_2, calls = uuid4(), uuid4(), []
    worker = w.Worker(queue=InMemoryAnalysisStore(), gate=None, describe=NoDescribe())

    def keep(tenant: UUID, brand: UUID, run_id: UUID, **kw: Any) -> reel_keep.KeepReport:
        calls.append((tenant, brand, run_id, kw))
        return reel_keep.KeepReport(brand_id=brand)

    code = reel_keep.main(
        ["--tenant", str(TENANT_A), "--max-videos", "5"],
        worker=worker,
        brands=lambda tenant: [brand_1, brand_2] if tenant == TENANT_A else [],
        keep=keep,
        latest_ok_run=lambda tenant, brand: None,
    )

    assert code == 0 and [c[:2] for c in calls] == [(TENANT_A, brand_1), (TENANT_A, brand_2)]
    assert all(c[3]["download_now"] == 5 and c[3]["worker"].describe is None for c in calls)
    assert "covers copied=" in capsys.readouterr().out


def test_the_cli_dry_run_writes_nothing(capsys) -> None:
    brand = uuid4()
    queue = InMemoryAnalysisStore()
    at = datetime.now(UTC)
    fresh = rr.IdeaSource(
        network="instagram",
        post_id="DABC1",
        post_url="https://www.instagram.com/reel/DABC1/",
        video_url=f"https://{CDN_HOST}/a.mp4",
        video_url_at=at,
        cover_url=f"https://{CDN_HOST}/v/t51.2885-15/DABC1.jpg?oe={int(at.timestamp() + DAY):X}",
    )
    stale = replace(fresh, post_id="DABC2", video_url_at=at - timedelta(hours=30), cover_r2_key="k")

    def keep(*a: Any, **k: Any) -> Any:
        raise AssertionError("a dry run keeps nothing")

    code = reel_keep.main(
        ["--tenant", str(TENANT_A), "--brand", str(brand), "--dry-run"],
        worker=w.Worker(queue=queue, gate=None),
        brands=lambda tenant: pytest.fail("--brand names it"),
        keep=keep,
        sources=lambda tenant, b: [fresh, stale],
        latest_ok_run=lambda tenant, b: None,
    )

    assert code == 0 and queue.get_by_key("instagram", "DABC1", ANALYSIS_VERSION) is None
    out = capsys.readouterr().out
    assert "2 reels shown; would copy 1 covers and download 1 videos" in out


def test_a_purged_copy_is_skipped_not_counted_as_stored_or_queued(world: World) -> None:
    """After the 30-day purge the queue never claims the row again (FN3): the pass says
    so (`skipped`) instead of pretending it is stored or waiting, and asks no CDN."""
    brand = _brand(world, TENANT_A)
    outcome = _run(world, TENANT_A, brand)
    _keep(world, TENANT_A, brand, outcome.run_id, download_now=50)
    for (network, post_id), analysis_id in stored_sources(
        TENANT_A,
        [(m.reel.network, m.reel.reel_id) for m in _shown(world, TENANT_A, brand).more],
        store=world.analyses,
    ).items():
        world.analyses.put(
            replace(world.analyses.get(analysis_id), source_purged_at=world.clock.at())
        )
    world.cdn.asked.clear()

    again = _keep(world, TENANT_A, brand, outcome.run_id, download_now=50)

    v = again.videos
    assert (v.skipped, v.stored, v.queued, v.downloaded) == (12, 0, 0, 0)
    assert not any(name.endswith(".mp4") for name in world.cdn.asked)


def test_the_cli_dry_run_does_not_count_a_purged_copy() -> None:
    """The real pass skips a purged copy (FN3), so the dry run must not count its video."""
    queue = InMemoryAnalysisStore()
    at = datetime.now(UTC)
    src = rr.IdeaSource(
        network="instagram",
        post_id="DABC3",
        post_url="https://www.instagram.com/reel/DABC3/",
        video_url=f"https://{CDN_HOST}/a.mp4",
        video_url_at=at,
    )
    record, _ = queue.ensure(src, ANALYSIS_VERSION, at)
    queue.put(replace(record, source_key="k", source_purged_at=at))

    out = reel_keep.plan([src], worker=w.Worker(queue=queue, gate=None), now=at)

    assert out.videos == 0


def test_a_reviewed_non_idea_copies_its_video_without_a_model(world: World) -> None:
    """`ideas=False` (reviewed reels only): the video lands in R2, describe stays off."""
    brand = _brand(world, TENANT_A)
    outcome = _run(world, TENANT_A, brand)
    claude_calls = list(world.claude.reviewed)

    report = _keep(world, TENANT_A, brand, outcome.run_id, ideas=False, download_now=50)

    assert NoDescribe.calls == 0
    assert report.videos.downloaded > 0 and list(world.claude.reviewed) == claude_calls
    more = [(m.reel.network, m.reel.reel_id) for m in _shown(world, TENANT_A, brand).more]
    assert stored_sources(TENANT_A, more, store=world.analyses)
