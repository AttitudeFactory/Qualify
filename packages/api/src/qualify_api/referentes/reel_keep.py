"""Keeping in R2 the cover and the video of every reel «Ideas para tus reels» shows
(m-25205412, under the reels-filter epic and ADR 42 R12 / ADR 44 F9).

Until this ticket only the IDEAS of a run got their cover copied to R2
(`reel_covers.copy_idea_covers`) and their video stored by the shared analysis
(`reel_analysis_worker.analyze_run_ideas`). The reels of «Más reels revisados» — kept by
the product check but not among the 6-8 ideas — showed the network's CDN links only, which
die in ~1 day (TikTok) to ~4 days (Instagram covers) and ~24 h (videos): their cards went
blank («La imagen ya no está disponible») and their player fell back to the network's
embed. This module keeps both for every reel the screen shows, with the SAME mechanisms:

- **Covers** — `copy_idea_covers` itself: downloaded from the network's CDN under the
  cover rules, re-encoded, PUT through the public door at
  `public/reel-covers/{network}/{reel_id}.jpg` and recorded on `public_reels`
  (`cover_r2_key`, `cover_r2_used_at`), so the 30-day purge of covers
  (`reel_retention.purge_reel_covers`) applies unchanged. A reel that already has its copy
  only moves its date: a second pass downloads nothing.
- **Videos** — the shared analysis queue (`public_reel_analyses`) in its download-only
  lane: a row per reel with the CDN link just read (`queue.ensure`), downloaded and stored
  under `public/reel-analyses/…/source/source.mp4` with `source_purge_after` = 30 days
  (VE-12 purges it). The describe step is ALWAYS off here (`describe=None`): no Haiku, no
  model call. A reel whose copy is already stored is never downloaded again; one whose
  link is older than 20 h (or past the expiry the CDN signed) is skipped — nothing to
  download from.

Nothing here calls ScrapeCreators nor a model, and nothing is charged to a business: a
CDN download costs no credit. Provenance: the cover's key is the reel's own id; the
analysis row carries the reel (`network`, `post_id`), the pipeline (`analysis_version`)
and the bytes' `source_sha256`.

**Which reels** (`shown_sources`): the brand's ideas and the first `KEEP_LIMIT` reels of
«Más reels revisados» with no filter — `reviewed_reels.reviewed_reels`, the screen's own
read through `tenant_session`, so a business only ever reaches its own verdicts. The R2
objects and the queue rows are global per reel (a reel two businesses see is ONE object
and ONE row).

**Who calls it.**
- The `--all-tenants` reels-worker, after every `ok` run (`reel_worker.production_run`):
  the reviewed reels that are not ideas (the ideas already went through the run's own
  hook) — covers copied at once, videos only QUEUED (`download_now=0`): the service drains
  that queue in the same loop, URLs still to download first.
- Locally, `just reel-keep --tenant <uuid>` (this module's CLI, option B of the ticket):
  the same copy for ONE business — its ideas and its reviewed reels — downloading the
  videos at once (`--max-videos`), because a `--tenant` worker never drains the global
  queue nor writes public R2 objects (`reel_worker.scoped_run`, FN2). `--dry-run` only
  says what it would copy.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import httpx

from qualify_api.referentes import reel_covers, reviewed_reels
from qualify_api.referentes.reel_analysis import usable_video_url
from qualify_api.referentes.reel_analysis_store import check_enqueueable
from qualify_api.referentes.reel_analysis_types import (
    ANALYSIS_VERSION,
    NETWORKS,
    STATUS_FAILED,
    STATUS_OK,
)
from qualify_api.referentes.reel_runs import IdeaSource
from qualify_api.referentes.reel_store import PublicReel, ReelRunStore
from qualify_api.referentes.reels import public_url

logger = logging.getLogger(__name__)

#: The reviewed reels kept per brand and pass: one full page of «Más reels revisados»
#: (`reviewed_reels.MAX_PAGE_SIZE`) — what the owner sees first and with «Ver más».
KEEP_LIMIT = reviewed_reels.MAX_PAGE_SIZE


# --------------------------------------------------------------------------------------
# which reels
# --------------------------------------------------------------------------------------


def source_of(reel: PublicReel) -> IdeaSource:
    """A stored reel as the copies read it: its public URL, the CDN links of its video
    and cover with when they were read, and the key of a cover copy already made."""
    return IdeaSource(
        network=reel.network,
        post_id=reel.reel_id,
        post_url=public_url(reel.network, reel.handle, reel.reel_id),
        video_url=reel.video_url or "",
        caption=reel.caption or "",
        transcript=reel.transcript or "",
        transcript_segments=tuple(reel.transcript_segments or ()),
        video_url_at=reel.video_url_at,
        cover_url=reel.cover_url or "",
        cover_r2_key=reel.cover_r2_key,
    )


def shown_sources(
    tenant_id: UUID,
    brand_id: UUID,
    *,
    ideas: bool = True,
    limit: int = KEEP_LIMIT,
    now: datetime | None = None,
    store: ReelRunStore | None = None,
    library: reviewed_reels.ReviewedReelsStore | None = None,
) -> list[IdeaSource]:
    """The reels the screen shows this brand with no filter: its ideas (unless `ideas` is
    False) and the first `limit` reviewed reels after them. Only reads, through the
    screen's own `tenant_session` read."""
    page = reviewed_reels.reviewed_reels(
        tenant_id, brand_id, limit=limit, now=now, store=store, library=library
    )
    reels: list[PublicReel] = [i.reel for i in page.ideas] if ideas else []
    reels += [m.reel for m in page.more]
    seen: set[tuple[str, str]] = set()
    out: list[IdeaSource] = []
    for reel in reels:
        if (reel.network, reel.reel_id) in seen:
            continue
        seen.add((reel.network, reel.reel_id))
        out.append(source_of(reel))
    return out


# --------------------------------------------------------------------------------------
# the videos
# --------------------------------------------------------------------------------------


@dataclass
class VideoReport:
    """What `keep_videos` did with one list of reels."""

    reels: int = 0
    #: Already stored in R2 (not purged): nothing downloaded.
    stored: int = 0
    #: Left in the queue with the link just read: the service's drain downloads them.
    queued: int = 0
    #: Downloaded and stored now (`download_now`).
    downloaded: int = 0
    #: No link to download from (none, off the CDN, older than 20 h, signature expired) or
    #: not a reel the door keys.
    skipped: int = 0
    #: The queue or the download failed (logged, never raised).
    failed: int = 0


def keep_videos(
    sources: Sequence[IdeaSource],
    *,
    worker: Any,
    download_now: int = 0,
    run_id: UUID | None = None,
) -> VideoReport:
    """Queue in the shared analysis, download-only, the video of each reel not stored yet,
    and download up to `download_now` of them at once. `worker` is a
    `reel_analysis_worker.Worker`; its describe step is switched off here whatever it is
    (no model call, ever). Never raises for one reel."""
    from qualify_api.referentes import reel_analysis_worker as raw  # noqa: PLC0415 — PyAV

    active = replace(worker, describe=None)
    report = VideoReport()
    now = active.clock()
    tries = [0]  # downloads attempted now, whatever they ended in

    def may_download() -> bool:
        if tries[0] >= download_now:
            return False
        tries[0] += 1
        return True

    for source in sources:
        report.reels += 1
        try:
            outcome = _keep_one_video(raw, active, source, now, may_download)
        except Exception as exc:  # noqa: BLE001 — the next reel goes on
            outcome = "failed"
            logger.warning(
                "reels keep %s: video of %s/%s not kept: %s",
                run_id,
                source.network,
                source.post_id,
                type(exc).__name__,
            )
        setattr(report, outcome, getattr(report, outcome) + 1)
    logger.info(
        "reels keep %s videos: reels=%d stored=%d queued=%d downloaded=%d skipped=%d failed=%d",
        run_id,
        report.reels,
        report.stored,
        report.queued,
        report.downloaded,
        report.skipped,
        report.failed,
    )
    return report


def _keep_one_video(
    raw: Any, worker: Any, source: IdeaSource, now: datetime, may_download: Callable[[], bool]
) -> str:
    """`stored`, `queued`, `downloaded`, `skipped` or `failed` for one reel."""
    if source.network not in NETWORKS or not source.post_url:
        return "skipped"
    try:
        check_enqueueable(source)  # the public door's own shape: a made-up id never queues
    except ValueError:
        return "skipped"
    queue = worker.queue
    existing = queue.get_by_key(source.network, source.post_id, ANALYSIS_VERSION)
    if existing is not None and existing.source_key:
        if existing.source_purged_at is None:
            return "stored"  # idempotent: a stored copy is never downloaded again
        # purged after 30 days: the queue never claims such a row again (FN3), so there
        # is nothing to queue — the card plays the CDN link or the network's embed
        return "skipped"
    url = usable_video_url(source, now)
    if url is None:
        return "skipped"
    record, _ = queue.ensure(replace(source, video_url=url), ANALYSIS_VERSION, now)
    if record.status == STATUS_FAILED:
        refreshed = queue.refresh_url(record.id, url, now, raw.MAX_ATTEMPTS)
        if refreshed is None:
            return "skipped"
        record = refreshed
    if record.source_key:
        return "stored" if record.source_purged_at is None else "skipped"
    if record.status == STATUS_OK:
        return "skipped"  # an `ok` row with no source is not one this lane can fill
    if not may_download():
        return "queued"
    fresh = record.pending_video_url == url
    outcome = raw.run_analysis(
        record.id, worker, url_read_at=(source.video_url_at or now) if fresh else None
    )
    if outcome.outcome == raw.OUTCOME_DOWNLOADED:
        return "downloaded"
    if outcome.outcome == raw.OUTCOME_FAILED:
        return "failed"
    return "queued"  # retried later, or held by another process


# --------------------------------------------------------------------------------------
# both
# --------------------------------------------------------------------------------------


@dataclass
class KeepReport:
    brand_id: UUID | None = None
    covers: reel_covers.CoverReport = field(default_factory=reel_covers.CoverReport)
    videos: VideoReport = field(default_factory=VideoReport)


def keep_reels(
    tenant_id: UUID,
    run_id: UUID,
    sources: Sequence[IdeaSource],
    *,
    worker: Any = None,
    download_now: int = 0,
    gate: Any = None,
    cover_store: reel_covers.CoverStore | None = None,
    client: httpx.Client | None = None,
    clock: Callable[[], float] = time.time,
) -> KeepReport:
    """The cover (copied now) and the video (queued; up to `download_now` downloaded now)
    of each reel of `sources`. `tenant_id` is the business whose screen shows them: the
    covers' writes go through its `tenant_session`, like a run's. Never raises."""
    report = KeepReport()
    report.covers = reel_covers.copy_idea_covers(
        tenant_id, run_id, sources, gate=gate, store=cover_store, client=client, clock=clock
    )
    try:
        if worker is None:
            from qualify_api.referentes import reel_analysis_worker as raw  # noqa: PLC0415

            worker = raw.default_worker()
        report.videos = keep_videos(
            sources, worker=worker, download_now=download_now, run_id=run_id
        )
    except Exception:  # noqa: BLE001 — never the run's failure
        logger.exception("reels keep %s: the videos were not kept", run_id)
    return report


def keep_shown(
    tenant_id: UUID,
    brand_id: UUID,
    run_id: UUID,
    *,
    ideas: bool = True,
    limit: int = KEEP_LIMIT,
    download_now: int = 0,
    worker: Any = None,
    gate: Any = None,
    cover_store: reel_covers.CoverStore | None = None,
    client: httpx.Client | None = None,
    clock: Callable[[], float] = time.time,
    store: ReelRunStore | None = None,
    library: reviewed_reels.ReviewedReelsStore | None = None,
) -> KeepReport:
    """`keep_reels` over what the brand's screen shows (`shown_sources`). Never raises."""
    try:
        sources = shown_sources(
            tenant_id,
            brand_id,
            ideas=ideas,
            limit=limit,
            now=datetime.fromtimestamp(clock(), UTC),
            store=store,
            library=library,
        )
    except Exception:  # noqa: BLE001 — the run already ended; this never changes it
        logger.exception("reels keep %s: the shown reels could not be read", run_id)
        return KeepReport(brand_id=brand_id)
    report = keep_reels(
        tenant_id,
        run_id,
        sources,
        worker=worker,
        download_now=download_now,
        gate=gate,
        cover_store=cover_store,
        client=client,
        clock=clock,
    )
    report.brand_id = brand_id
    return report


# --------------------------------------------------------------------------------------
# the CLI (option B of m-25205412): `just reel-keep --tenant <uuid>`
# --------------------------------------------------------------------------------------


def tenant_brands(tenant_id: UUID) -> list[UUID]:
    """The brands of ONE business that have an `ok` run (anything else shows no reel),
    read through its `tenant_session`."""
    from qualify_shared.db.session import tenant_session  # noqa: PLC0415
    from sqlalchemy import text  # noqa: PLC0415

    with tenant_session(tenant_id) as session:
        rows = session.execute(
            text(
                "SELECT DISTINCT brand_id FROM brand_reel_runs "
                "WHERE tenant_id = :t AND status = 'ok' ORDER BY brand_id"
            ),
            {"t": tenant_id},
        ).all()
    return [row.brand_id for row in rows]


@dataclass(frozen=True)
class Plan:
    """What a pass would copy (`--dry-run`): no network, no write."""

    reels: int
    covers: int
    videos: int


def plan(sources: Sequence[IdeaSource], *, worker: Any, now: datetime) -> Plan:
    """Covers without a copy whose link is fresh, and videos not stored whose link is."""
    from qualify_api.vendors.cdn_media import signature_expired  # noqa: PLC0415

    covers = sum(
        1
        for s in sources
        if not s.cover_r2_key
        and s.cover_url
        and not signature_expired(s.cover_url, now=now.timestamp())
    )
    videos = 0
    for s in sources:
        row = worker.queue.get_by_key(s.network, s.post_id, ANALYSIS_VERSION)
        if row is not None and row.source_key:  # stored, or purged: the real pass skips both
            continue
        if usable_video_url(s, now) is not None:
            videos += 1
    return Plan(reels=len(sources), covers=covers, videos=videos)


def main(
    argv: Sequence[str] | None = None,
    *,
    worker: Any = None,
    brands: Callable[[UUID], list[UUID]] = tenant_brands,
    keep: Callable[..., KeepReport] = keep_shown,
    sources: Callable[..., list[IdeaSource]] = shown_sources,
    latest_ok_run: Callable[[UUID, UUID], UUID | None] | None = None,
) -> int:
    parser = argparse.ArgumentParser(
        prog="reel-keep",
        description=(
            "Keep in R2 the cover and the video of every reel «Ideas para tus reels» shows "
            "ONE business (its ideas and «Más reels revisados»): downloads from the "
            "networks' CDNs and writes to R2. Never ScrapeCreators, never a model."
        ),
    )
    parser.add_argument("--tenant", type=UUID, required=True, help="The business (mandatory).")
    parser.add_argument("--brand", type=UUID, help="Only this brand of the business.")
    parser.add_argument(
        "--max-videos",
        type=int,
        default=KEEP_LIMIT,
        help="videos downloaded now per brand (the rest stay queued); default %(default)s",
    )
    parser.add_argument("--dry-run", action="store_true", help="only say what it would copy")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if worker is None:
        from qualify_api.referentes import reel_analysis_worker as raw  # noqa: PLC0415

        worker = raw.default_worker()
    worker = replace(worker, describe=None)
    if latest_ok_run is None:
        latest_ok_run = _latest_ok_run
    chosen = [args.brand] if args.brand else brands(args.tenant)
    if not chosen:
        print(f"tenant {args.tenant}: no brand with an ok run — nothing to keep")
        return 0
    for brand in chosen:
        # the run id only names the pass in the log; a brand seen only through its
        # one-account reads has none, and its own id stands in
        run_id = latest_ok_run(args.tenant, brand) or brand
        if args.dry_run:
            found = sources(args.tenant, brand)
            would = plan(found, worker=worker, now=datetime.now(UTC))
            print(
                f"brand {brand}: {would.reels} reels shown; would copy {would.covers} covers "
                f"and download {would.videos} videos (dry run: nothing written)"
            )
            continue
        report = keep(
            args.tenant, brand, run_id, download_now=max(0, args.max_videos), worker=worker
        )
        c, v = report.covers, report.videos
        print(
            f"brand {brand}: covers copied={c.copied} reused={c.reused} skipped={c.skipped} "
            f"failed={c.failed}; videos stored={v.stored} downloaded={v.downloaded} "
            f"queued={v.queued} skipped={v.skipped} failed={v.failed}"
        )
    return 0


def _latest_ok_run(tenant_id: UUID, brand_id: UUID) -> UUID | None:
    from qualify_api.referentes import reel_runs  # noqa: PLC0415
    from qualify_api.referentes.reel_store import STATUS_OK as RUN_OK  # noqa: PLC0415

    record = reel_runs.default_store().latest_run(tenant_id, brand_id, status=RUN_OK)
    return record.id if record is not None else None


__all__ = [
    "KEEP_LIMIT",
    "KeepReport",
    "Plan",
    "VideoReport",
    "keep_reels",
    "keep_shown",
    "keep_videos",
    "main",
    "plan",
    "shown_sources",
    "source_of",
    "tenant_brands",
]


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
