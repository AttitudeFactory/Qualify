"""`media-worker` — the Galería's job runner and daily reconciler (m-24955918, ADR 47 §4.3,
ADR 39 amendment; founder approved the service 2026-11-05, D8).

    python -m qualify_api.catalog.media_worker --tenant <uuid> [--tenant <uuid> ...] [--once]
    python -m qualify_api.catalog.media_worker --all-tenants [--once] [--interval 5]
    python -m qualify_api.catalog.media_worker --tenant <uuid> --reconcile

Scope is MANDATORY and explicit, like every `*-worker`: `--tenant` locally (the dev
database holds test tenants), `--all-tenants` only in production. Discovery reads tenant
ids only, through `admin_session`; everything else runs under `tenant_session`.

**Jobs** (`gallery_jobs`): one at a time in the whole process (the container runs one
process: 1 CPU, 768 MB). A job is claimed with `FOR UPDATE SKIP LOCKED` and a 10 min
lease; a job whose worker died (a deploy restarts the container) is reclaimed once its
lease expires; after 3 attempts it fails for good. `ingest` (this story):

1. the staged upload (`uploads/{tenant}/gallery-staging/{id}`) → `FfmpegBusinessVideoNormalizer`
   (H.264 + AAC 128 kbps, ≤ 1080×1920, first 60 s, poster) in a temp dir;
2. `video.mp4` + `poster.jpg` → R2 at `gallery/{tenant}/{uuid5(job, "ingest")}/` (a retry
   overwrites the same keys);
3. one transaction: the `business_media` row (`ON CONFLICT DO NOTHING`; if the same file
   went live meanwhile, the job points at that one) + the job `done`, with `trimmed` in
   its result when the source was longer than a minute;
4. the staged file is deleted (a crash before that leaves it to the reconciler).

A failure keeps nothing half-done: a permanent one (unreadable video, missing staged
file) or the third transient one marks the job `failed`, deletes the staged file and the
job's R2 folder.

`cut` (m-24955923, CM-3; ADR 39 amendment rule 4 — write → confirm in the DB → delete):

1. (the service) `start_cut` created the job: the original is «en corte» while the job
   is active (`queued`/`running`/`parts_saved`), so «Quitar» and another cut are refused;
2. the original `video.mp4` is read from R2 into a temp dir and ONLY the kept spans are
   encoded (`FfmpegBusinessVideoCutter`, accurate to ≤ 0.1 s, sound kept); each part goes
   to `gallery/{tenant}/{uuid5(job, i)}/` (a retry overwrites the same keys);
3. **one transaction** — the point of no return: the parts' rows (provenance
   `source_media_id` + `cut_start_ms`/`cut_end_ms` + `job_id` + `gallery-cut-v1`,
   `upload_sha256 = NULL`) in the original's place, the original's tombstone, the job
   `parts_saved` with the part ids;
4. `delete_gallery_media(original)`;
5. one transaction: the original's row deleted, the job `done`.

A failure before 3 leaves the original untouched and visible; a final one deletes the
`uuid5(job, i)` folders (enumerated, never listed) and marks the job `failed`, which lifts
the «en corte» mark. A failure between 3 and 5 is retried (both steps are idempotent);
when the attempts run out the job is closed `done` with `original_left_to_reconciler`,
and the reconciler's tombstone rule (b) finishes it — a saved cut is never undone.

`normalize_local` (m-25042483, migration 0171; founder's decision «Bajarlos a 4K 8 bits»):
the creative worker asked for it because a video stretch of a local assembly is over
3840×2160 or 10-bit (`qualify_creative.video.source_limits`); the piece waits for it,
silently and at cost 0.

1. the normalized copy's key (`payload.normalized_key`, deterministic, under `t/`) already
   in R2 → nothing is encoded again (a retry after the upload; `t/` is write-once);
2. the owner's file (`payload.source_key`: R2, or an old local `uploads/` key — through the
   CM-9 key map, else the volume) into a temp dir; its header gives the length the time
   allowed and the rate cap scale with;
3. `FfmpegLocalSourceNormalizer` (whole length and timing, upright, inside 3840×2160, 8-bit
   `yuv420p` BT.709, no sound), the lease held for the encode's whole allowance; the copy's
   header checked against the rule;
4. the copy to R2 at its key, the job `done` with `{normalized_key, version, …}`.

An unreadable file, a missing one or a copy over the limit fails it for good (the piece
then fails with «No pudimos armar tu video…», never a charge); a killed or timed-out encode
or an R2 hiccup is retried like the other kinds.

`upload_preview` (m-25026643 ED-09, migration 0175; ADR 50 D-E2): the light 480p copy of
a video the owner uploaded to the generator, which the editor plays when the owner comes
back (`qualify_api.creative.upload_previews` queues it and reads it). The same steps as
`normalize_local` (`_process_copy`): the copy's key (`payload.preview_key`,
`t/{tenant}/uploads/previews/…`, deterministic) already in R2 → nothing encoded again; the
owner's file into a temp dir; `FfmpegUploadPreviewer` (whole length and timing, upright,
short side ≤ 480, silent, 8-bit H.264, one thread); the copy's header checked; the copy
to R2, the job `done` with `{preview_key, version, source, preview, bytes, encode_s,
cost_usd}`. Claimed after `ingest`/`cut` and `normalize_local` (a piece being made
waits for a normalize; nobody waits for a preview). A timed-out encode fails it for good
(`preview_timeout`): the copy is dispensable, and more long encodes of the same file would
only delay the jobs behind it. Measured with `deploy/measure/upload-preview-memory.sh`.
ED-11b (m-25029110): a v2 job's payload also names `strip_key` (`…/strip.jpg`, same folder):
the frame strip (one 56 px frame a second, tiled) is a second output of the SAME FFmpeg
run, PUT after the copy (`image/jpeg`); the result gains `strip_key` and `strip` (layout,
tile size, bytes). A copy already in place gets the strip alone (no second 480p encode).
EF-20 phase 2 (m-25026599): with `QUALIFY_VIDEO_PLACEMENT_AI` on, a settled copy is then
read by `qualify_api.creative.placement_advice` (3 frames, one Claude Haiku call at most
per try, Postgres-backed caps) and the advice — where the product is, the band the text
would not cover it in — added to the job's `result` (`placement_advice`). Best effort: it
never changes the job's outcome.

**Reconciler** (at start, then every 24 h — rule 5 of the ADR 39 amendment), per tenant:
(a) R2 folders under `gallery/{tenant}/` with no row (live or tombstoned) and no active
job expecting them, older than 24 h → deleted (an upload cut between the PUT and the row);
(b) tombstones older than 1 h → folder deleted, then the row; (c) staged files older than
24 h no active job points at → deleted (an upload abandoned half-way). It logs how many
folders, objects and bytes it removed. It runs over EVERY tenant id (not only those with
Galería rows), so a folder whose first row never got written is still found.
"""

from __future__ import annotations

import argparse
import logging
import os
import shutil
import signal
import socket
import tempfile
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID, uuid5

from qualify_creative.video.business import (
    BusinessVideoNormalizer,
    TranscodeTimedOut,
    UnreadableVideo,
)
from qualify_creative.video.business_cut import BusinessVideoCutter, CutBusinessPart
from qualify_creative.video.upload_preview import STRIP_CONTENT_TYPE, StripLayout, strip_layout
from qualify_shared.db.session import tenant_session
from qualify_shared.objects.gate import (
    ObjectNotFound,
    ObjectSizeExceeded,
    describe_failure,
    is_bucket_refusal,
    refusal_codes,
)
from qualify_shared.objects.keys import gallery_media_prefix
from sqlalchemy import and_, case, delete, or_, select, update
from sqlalchemy.dialects.postgresql import insert

from qualify_api.catalog.business_media import (
    MAX_TITLE_CHARS,
    POSTER_KEY,
    VIDEO_KEY,
    _live_by_digest,
    _lock_gallery,
    _next_position,
    shown_title,
)
from qualify_api.catalog.business_media_models import (
    ACTIVE_STATUSES,
    CUT_PIPELINE_VERSION,
    INGEST_PIPELINE_VERSION,
    JOB_CUT,
    JOB_INGEST,
    JOB_NORMALIZE_LOCAL,
    JOB_UPLOAD_PREVIEW,
    STATUS_DONE,
    STATUS_FAILED,
    STATUS_PARTS_SAVED,
    STATUS_QUEUED,
    STATUS_RUNNING,
    BusinessMedia,
    GalleryJob,
)
from qualify_api.catalog.business_media_staging import (
    discard_staged,
    resolve_staged,
    staging_dir,
    staging_relpath,
)
from qualify_api.catalog.models import MEDIA_TYPE_VIDEO
from qualify_api.creative import media_refs
from qualify_api.creative.seasonal_job import (
    JOB_SEASONAL,
    SeasonalJob,
    SeasonalMediaJobHandler,
)
from qualify_api.runtime_metrics import measure_connections

logger = logging.getLogger("qualify_api.catalog.media_worker")

LEASE = timedelta(minutes=10)
MAX_ATTEMPTS = 3
#: A transient failure waits `RETRY_BACKOFF × attempts` before the next claim.
RETRY_BACKOFF = timedelta(minutes=1)
DEFAULT_INTERVAL_SECONDS = 5
#: Galería jobs are claimed before seasonal ones, but a seasonal job waiting longer than
#: this joins them by age, so a steady stream of uploads never starves a season's batch.
SEASONAL_WAIT_BOUND = timedelta(minutes=10)
#: A seasonal job that failed for these reasons wrote nothing and must not be cleaned up
#: (`give_up` would act on the payload's row and key).
UNTOUCHED_SEASONAL_FAILURES = frozenset({"payload_mismatch", "no_row"})
MIN_INTERVAL_SECONDS = 1
DEFAULT_JOBS_PER_TENANT = 5
RECONCILE_EVERY_SECONDS = 24 * 60 * 60
ORPHAN_AGE = timedelta(hours=24)
TOMBSTONE_AGE = timedelta(hours=1)
STAGING_AGE = timedelta(hours=24)


def ingest_media_id(job_id: UUID) -> UUID:
    """The deterministic id of the medium an `ingest` job produces (its R2 folder)."""
    return uuid5(job_id, "ingest")


def cut_part_media_id(job_id: UUID, index: int) -> UUID:
    """The deterministic id of part `index` of a `cut` job (ADR 39 amendment, rule 1;
    CM-3 writes them, the reconciler and a failed cut enumerate them)."""
    return uuid5(job_id, str(index))


def worker_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


class GalleryObjects(Protocol):
    """The `ObjectGate` methods this worker uses (`has_object` and `put_media` only for
    `normalize_local`)."""

    def put_gallery_media(
        self, tenant_id: UUID, media_id: UUID, filename: str, fileobj: Any, content_type: str
    ) -> str: ...

    def open_object(self, tenant_id: UUID, object_key: str) -> Any: ...

    def delete_gallery_media(self, tenant_id: UUID, media_id: UUID) -> Any: ...

    def list_gallery_media(self, tenant_id: UUID) -> list[Any]: ...

    def has_object(self, tenant_id: UUID, object_key: str) -> bool: ...

    def put_media(
        self, tenant_id: UUID, object_key: str, fileobj: Any, content_type: str
    ) -> None: ...


class LocalSourceNormalizer(Protocol):
    """`qualify_creative.video.local_normalize.FfmpegLocalSourceNormalizer`'s shape."""

    @property
    def version(self) -> str: ...

    def allowance(self, duration_s: float | None) -> timedelta: ...

    def normalize_file(self, source: Path, out: Path, *, duration_s: float | None) -> None: ...


class UploadPreviewer(Protocol):
    """`qualify_creative.video.upload_preview.FfmpegUploadPreviewer`'s shape."""

    @property
    def version(self) -> str: ...

    def allowance(self, duration_s: float | None) -> timedelta: ...

    def make_preview(
        self,
        source: Path,
        out: Path | None,
        *,
        duration_s: float | None,
        strip_out: Path | None = None,
        layout: Any = None,
    ) -> None: ...


class PlacementAdvisor(Protocol):
    """`qualify_api.creative.placement_advice.PlacementAdvisor`'s shape (EF-20 phase 2)."""

    def advise(
        self,
        *,
        tenant_id: UUID,
        brand_id: UUID,
        job_id: UUID,
        source_key: str,
        preview_key: str,
        fetch: Callable[[UUID, str, Path], None],
    ) -> str: ...


@dataclass(frozen=True)
class _CopySpec:
    """How one kind of derived copy (`normalize_local`, `upload_preview`) is named: the
    payload/result field of its key, the only folder it may be written to, and the words
    its error codes and result use (`{step}:<error>`, `{label}_unreadable`, …)."""

    target_field: str
    target_root: str
    step: str
    label: str
    #: Whether an encode that ran out of its time fails the job for good
    #: (`{label}_timeout`) instead of being retried: true for a dispensable copy.
    final_on_timeout: bool = False
    #: Whether a copy found already written still records the original's header
    #: (`result["source"]`): true for the upload preview, whose original size the editor
    #: needs to judge «Cortar» while it shows the copy (m-25026643 review).
    source_on_reuse: bool = False
    #: ED-11b (m-25029110): the payload/result field of a second output of the same
    #: decode — the upload preview's frame strip (`strip_key`); None for a single copy.
    #: A payload without it (a v1 job) makes the copy alone, as before.
    strip_field: str | None = None


@dataclass(frozen=True)
class ClaimedJob:
    id: UUID
    tenant_id: UUID
    brand_id: UUID
    kind: str
    staged_path: str | None
    filename: str
    upload_sha256: str | None
    attempts: int
    #: The status the job was claimed in: a `cut` claimed in `parts_saved` only has
    #: steps 4 and 5 left.
    status: str = STATUS_RUNNING
    source_media_id: UUID | None = None
    #: A `cut` job's kept spans, in order: part `i` is `(start_ms, end_ms)`.
    segments: tuple[tuple[int, int], ...] = ()
    #: A `seasonal_media` job's payload (m-24976891/m-24976892); None for ingest/cut.
    payload: dict[str, Any] | None = None


@dataclass(frozen=True)
class JobOutcome:
    job_id: UUID
    status: str  # done | failed | retry | lost_lease
    error_code: str = ""
    media_id: UUID | None = None


@dataclass
class ReconcileReport:
    tenant_id: UUID
    folders: int = 0
    objects: int = 0
    bytes: int = 0
    tombstones: int = 0
    staging_files: int = 0
    undated: int = 0
    errors: list[str] = field(default_factory=list)
    #: Folders whose delete the BUCKET refused (a lock or a policy, m-24976898): not an
    #: error of ours. The tombstone stays (the owner never sees the medium again) and the
    #: next pass tries again, so the folder goes once the lock lets it.
    locked: int = 0
    locked_codes: set[str] = field(default_factory=set)


def _now() -> datetime:
    return datetime.now(UTC)


class MediaJobRunner:
    def __init__(
        self,
        *,
        gate: GalleryObjects,
        staging_root: Path,
        normalizer: BusinessVideoNormalizer,
        cutter: BusinessVideoCutter | None = None,
        seasonal: SeasonalMediaJobHandler | None = None,
        local_normalizer: LocalSourceNormalizer | None = None,
        previewer: UploadPreviewer | None = None,
        placement: PlacementAdvisor | None = None,
        clock: Callable[[], datetime] = _now,
        lease: timedelta = LEASE,
        max_attempts: int = MAX_ATTEMPTS,
    ) -> None:
        self._gate = gate
        self._root = staging_root
        self._normalizer = normalizer
        self._cutter = cutter
        self._seasonal = seasonal
        self._local_normalizer = local_normalizer
        self._previewer = previewer
        self._placement = placement
        self._clock = clock
        self._lease = lease
        self._max_attempts = max_attempts

    # -- claim -------------------------------------------------------------------------

    def claim(self, tenant_id: UUID) -> ClaimedJob | None:
        """The oldest claimable job of the tenant, leased to this worker: the Galería's
        own (`ingest`, `cut`) first, then `normalize_local` (m-25042483: a long normalize
        never delays an owner's upload or cut; a piece being made waits for it), then
        `upload_preview` (m-25026643: nobody waits for it — the editor plays the phone's
        own file right after the upload), then `seasonal_media` — except a seasonal job
        waiting `SEASONAL_WAIT_BOUND`, which joins the Galería's by age. A job only of a
        kind this runner can run (`seasonal_media`, `normalize_local` and `upload_preview`
        need their handler). A job already at the
        attempt ceiling whose lease expired (its worker kept dying) is failed here instead
        of being run a fourth time — except a cut already past its point of no return
        (`parts_saved`), which is closed for the reconciler instead: a saved cut is never
        undone."""
        while True:
            exhausted: ClaimedJob | None = None
            now = self._clock()
            expired = or_(GalleryJob.lease_until.is_(None), GalleryJob.lease_until <= now)
            # m-24976892: `seasonal_media` jobs only when this runner has their handler
            kinds = (JOB_INGEST, JOB_CUT) + ((JOB_SEASONAL,) if self._seasonal else ())
            # m-25042483: `normalize_local` jobs only when this runner has its normalizer
            kinds += (JOB_NORMALIZE_LOCAL,) if self._local_normalizer else ()
            # m-25026643: `upload_preview` jobs only when this runner has its previewer
            kinds += (JOB_UPLOAD_PREVIEW,) if self._previewer else ()
            with tenant_session(tenant_id) as session:
                job = session.scalar(
                    select(GalleryJob)
                    .where(
                        GalleryJob.kind.in_(kinds),
                        or_(
                            and_(GalleryJob.status == STATUS_QUEUED, expired),
                            and_(GalleryJob.status == STATUS_RUNNING, GalleryJob.lease_until < now),
                            and_(
                                GalleryJob.kind == JOB_CUT,
                                GalleryJob.status == STATUS_PARTS_SAVED,
                                expired,
                            ),
                        ),
                    )
                    # the Galería first (a season's batch never delays an owner's upload),
                    # except a seasonal job already waiting SEASONAL_WAIT_BOUND: by age
                    .order_by(
                        case(
                            # m-25042483: after every queued `ingest`/`cut`
                            (GalleryJob.kind == JOB_NORMALIZE_LOCAL, 1),
                            # m-25026643: after a normalize too — a piece being made
                            # waits for that one; nobody waits for a preview (the editor
                            # plays the phone's own file right after the upload)
                            (GalleryJob.kind == JOB_UPLOAD_PREVIEW, 2),
                            (
                                and_(
                                    GalleryJob.kind == JOB_SEASONAL,
                                    GalleryJob.created_at > now - SEASONAL_WAIT_BOUND,
                                ),
                                3,
                            ),
                            else_=0,
                        ),
                        GalleryJob.created_at,
                        GalleryJob.id,
                    )
                    .limit(1)
                    .with_for_update(skip_locked=True)
                )
                if job is None:
                    return None
                # A saved cut whose worker died gets one more try at steps 4-5 (cheap: one
                # R2 delete) before the reconciler is left to finish it.
                ceiling = self._max_attempts + (job.status == STATUS_PARTS_SAVED)
                if job.attempts >= ceiling:
                    if job.status == STATUS_PARTS_SAVED:
                        _hand_off_to_reconciler(job, "attempts_exhausted", now)
                        continue
                    _settle_failed(job, "attempts_exhausted", now)
                    exhausted = _claimed(job)
                else:
                    if job.status != STATUS_PARTS_SAVED:
                        job.status = STATUS_RUNNING
                    job.attempts += 1
                    job.lease_until = now + self._lease
                    job.updated_at = now
                    session.flush()
                    return _claimed(job)
            self._cleanup_failed(exhausted)

    # -- run ---------------------------------------------------------------------------

    def run_tenant(
        self, tenant_id: UUID, *, limit: int = DEFAULT_JOBS_PER_TENANT
    ) -> list[JobOutcome]:
        outcomes: list[JobOutcome] = []
        for _ in range(limit):
            job = self.claim(tenant_id)
            if job is None:
                break
            outcomes.append(self.process(job))
        return outcomes

    def process(self, job: ClaimedJob) -> JobOutcome:
        if job.kind == JOB_INGEST:
            return self._process_ingest(job)
        if job.kind == JOB_CUT:
            return self._process_cut(job)
        if job.kind == JOB_SEASONAL:
            return self._process_seasonal(job)
        if job.kind == JOB_NORMALIZE_LOCAL:
            return self._process_normalize_local(job)
        if job.kind == JOB_UPLOAD_PREVIEW:
            return self._process_upload_preview(job)
        return self._fail(job, "unsupported_kind", permanent=True)

    # -- normalize_local (m-25042483) --------------------------------------------------

    def _process_normalize_local(self, job: ClaimedJob) -> JobOutcome:
        """A local-video source brought to 4K 8 bits (see the module): written once at
        its deterministic key, the job `done` with the copy's key and the version."""
        normalizer = self._local_normalizer
        if normalizer is None:
            return self._fail(job, "normalizer_unavailable", permanent=False)
        return self._process_copy(
            job,
            _CopySpec(
                target_field="normalized_key",
                target_root=f"t/{job.tenant_id}/normalized/",
                step="normalize",
                label="normalized",
            ),
            version=normalizer.version,
            allowance=normalizer.allowance,
            make=normalizer.normalize_file,
            rejects=lambda made: made.needs_normalizing(),
        )

    # -- upload_preview (m-25026643) ---------------------------------------------------

    def _process_upload_preview(self, job: ClaimedJob) -> JobOutcome:
        """The light 480p copy of a video uploaded to the generator (ED-09): written once
        at its deterministic key next to the original, the job `done` with the copy's key,
        the version and both headers."""
        from qualify_creative.video.upload_preview import fits_preview  # noqa: PLC0415

        from qualify_api.creative.upload_previews import preview_root  # noqa: PLC0415

        previewer = self._previewer
        if previewer is None:
            return self._fail(job, "previewer_unavailable", permanent=False)
        outcome = self._process_copy(
            job,
            _CopySpec(
                target_field="preview_key",
                target_root=preview_root(job.tenant_id),
                step="preview",
                label="preview",
                # m-25026643 review: nobody waits for the copy — a file too slow to copy
                # in its time is not tried three times more (the editor plays the original)
                final_on_timeout=True,
                source_on_reuse=True,
                strip_field="strip_key",
            ),
            version=previewer.version,
            allowance=previewer.allowance,
            make=previewer.make_preview,
            rejects=lambda made: (
                not fits_preview(made.width, made.height, made.rotation, made.bits)
            ),
        )
        if outcome.status == STATUS_DONE and self._placement is not None:
            self._advise_placement(job)
        return outcome

    def _advise_placement(self, job: ClaimedJob) -> None:
        """EF-20 phase 2 (m-25026599): once the copy is settled, where the product is in
        the video and the band the text would not cover it in — kept in this job's
        `result` (`placement_advice`). Best effort: the job is already `done`; nothing
        here can change it (`PlacementAdvisor.advise` never raises; this guards anyway)."""
        placement = self._placement
        if placement is None:
            return
        payload = job.payload or {}
        try:
            code = placement.advise(
                tenant_id=job.tenant_id,
                brand_id=job.brand_id,
                job_id=job.id,
                source_key=str(payload.get("source_key") or ""),
                preview_key=str(payload.get("preview_key") or ""),
                fetch=self._download,
            )
        except Exception as exc:  # noqa: BLE001 — never undoes the copy
            code = f"error:{type(exc).__name__}"
        logger.info("media_worker.placement_advice job=%s outcome=%s", job.id, code)

    # -- a derived copy of an owner's file (normalize_local, upload_preview) -----------

    def _process_copy(
        self,
        job: ClaimedJob,
        spec: _CopySpec,
        *,
        version: str,
        allowance: Callable[[float | None], timedelta],
        make: Callable[..., None],
        rejects: Callable[[Any], bool],
    ) -> JobOutcome:
        """One file of the owner's -> one derived copy at the payload's deterministic key,
        written once (`t/` is write-once: a retry after the upload finds it and encodes
        nothing). A file of the owner's that cannot be read fails for good; a killed or
        timed-out encode or an R2 hiccup is retried.

        ED-11b (m-25029110): with `spec.strip_field` and that key in the payload, the frame
        strip comes out of the SAME decode (`make(..., strip_out=, layout=)`). A copy
        already in place (a retry after its PUT, or a v1 copy whose strip was asked for
        apart) is never encoded again: the original is decoded for the strip alone
        (`make(source, None, …)`). Both kept → nothing decoded. A source whose header gives
        no length gets no strip (`strip_skipped`); its copy is still made."""
        from qualify_creative.video.source_limits import read_header  # noqa: PLC0415

        from qualify_api.creative.media import owned_by  # noqa: PLC0415

        payload = job.payload or {}
        source_key = str(payload.get("source_key") or "")
        target_key = str(payload.get(spec.target_field) or "")
        strip_key = str(payload.get(spec.strip_field) or "") if spec.strip_field else ""
        if (
            not owned_by(job.tenant_id, source_key)
            or not target_key.startswith(spec.target_root)
            or ".." in target_key
            or (strip_key and (not strip_key.startswith(spec.target_root) or ".." in strip_key))
        ):
            return self._fail(job, "payload_invalid", permanent=True, cleanup=False)
        try:
            already = self._gate.has_object(job.tenant_id, target_key)
            strip_kept = bool(strip_key) and self._gate.has_object(job.tenant_id, strip_key)
        except Exception as exc:  # noqa: BLE001 — R2 hiccup: retry
            return self._fail(job, f"r2_head:{type(exc).__name__}", permanent=False)
        if already and (not strip_key or strip_kept):  # a retry after the upload(s)
            facts: dict[str, Any] = {"reused": True}
            if spec.source_on_reuse or strip_kept:
                kept_head = self._source_header(job.tenant_id, source_key)
                if kept_head is not None and spec.source_on_reuse:
                    facts["source"] = kept_head.to_dict()
                if strip_kept:
                    facts.update(self._kept_strip_facts(job.tenant_id, strip_key, kept_head, spec))
            return self._settle_copy(job, spec, target_key, version, facts)
        with tempfile.TemporaryDirectory(prefix=f"qualify-{spec.step}-") as tmp:
            source = Path(tmp) / "source"
            out = Path(tmp) / "video.mp4"
            strip_out = Path(tmp) / "strip.jpg"
            try:
                self._fetch_local_source(job.tenant_id, source_key, source)
            except (ObjectNotFound, FileNotFoundError):
                return self._fail(job, "source_missing", permanent=True, cleanup=False)
            except Exception as exc:  # noqa: BLE001 — R2 hiccup: retry
                return self._fail(job, f"r2_read:{type(exc).__name__}", permanent=False)
            try:
                head = read_header(source)
            except Exception:  # noqa: BLE001 — PyAV refused the owner's file
                return self._fail(job, "unreadable", permanent=True, cleanup=False)
            layout = strip_layout(head.duration_s) if strip_key and not strip_kept else None
            strip_facts: dict[str, Any] = {}
            if strip_key and not strip_kept and layout is None:
                strip_facts["strip_skipped"] = "no_duration"
            if strip_kept:
                strip_facts = self._kept_strip_facts(job.tenant_id, strip_key, head, spec)
            if already and layout is None:  # the copy is kept and no strip can be made
                return self._settle_copy(
                    job,
                    spec,
                    target_key,
                    version,
                    {"reused": True, "source": head.to_dict(), **strip_facts},
                )
            # the encode may outlast the lease: held for its whole allowance
            if not self._renew_lease(job, until=allowance(head.duration_s)):
                return JobOutcome(job.id, "lost_lease")
            started = time.monotonic()
            extra: dict[str, Any] = (
                {"strip_out": strip_out, "layout": layout} if layout is not None else {}
            )
            try:
                make(source, None if already else out, duration_s=head.duration_s, **extra)
            except UnreadableVideo:
                return self._fail(job, "unreadable", permanent=True, cleanup=False)
            except TranscodeTimedOut:
                return self._fail(
                    job,
                    f"{spec.label}_timeout" if spec.final_on_timeout else f"{spec.step}:timeout",
                    permanent=spec.final_on_timeout,
                    cleanup=False,
                )
            except Exception as exc:  # noqa: BLE001 — killed, timed out, out of disk: retry
                return self._fail(job, f"{spec.step}:{type(exc).__name__}", permanent=False)
            encode_s = round(time.monotonic() - started, 1)
            source.unlink(missing_ok=True)
            made_facts: dict[str, Any] = {"source": head.to_dict(), "encode_s": encode_s}
            if already:
                made_facts["reused"] = True
            else:
                try:
                    made = read_header(out)
                except Exception:  # noqa: BLE001 — our own output unreadable: retry
                    return self._fail(job, f"{spec.label}_unreadable", permanent=False)
                if rejects(made):
                    return self._fail(
                        job, f"{spec.label}_over_limit", permanent=True, cleanup=False
                    )
                made_facts.update(
                    {
                        spec.label: made.to_dict(),
                        "duration_s": made.duration_s,
                        "bytes": out.stat().st_size,
                    }
                )
            made_strip = _made_strip_facts(strip_out, layout) if layout is not None else None
            if layout is not None and made_strip is None:  # no strip written: the copy counts
                strip_facts["strip_skipped"] = "empty"
            if not self._renew_lease(job):  # reclaimed while encoding: not ours any more
                return JobOutcome(job.id, "lost_lease")
            if not already:
                try:
                    with out.open("rb") as fh:
                        self._gate.put_media(job.tenant_id, target_key, fh, "video/mp4")
                except ObjectSizeExceeded:
                    return self._fail(job, f"{spec.label}_too_large", permanent=True, cleanup=False)
                except Exception as exc:  # noqa: BLE001 — R2 hiccup: retry onto the same key
                    return self._fail(job, f"r2_write:{type(exc).__name__}", permanent=False)
            if layout is not None and made_strip is not None:
                # after the copy: a failed strip PUT is retried as the strip alone (the copy
                # is found in place and never encoded again)
                try:
                    with strip_out.open("rb") as fh:
                        self._gate.put_media(job.tenant_id, strip_key, fh, STRIP_CONTENT_TYPE)
                except Exception as exc:  # noqa: BLE001 — R2 hiccup (or too big): retry
                    return self._fail(job, f"r2_write_strip:{type(exc).__name__}", permanent=False)
                strip_facts = {"strip_key": strip_key, "strip": made_strip}
        return self._settle_copy(job, spec, target_key, version, {**made_facts, **strip_facts})

    def _source_header(self, tenant_id: UUID, source_key: str) -> Any | None:
        """The original's header (`SourceHeader`) for a copy found already written —
        never encoded, but the whole original is downloaded to read it (up to the 200 MB
        upload cap; a rare path: a retried job that finds its copy in place). None when it
        cannot be read: the job still settles (the copy exists) and the editor keeps
        playing the original, which needs no size."""
        from qualify_creative.video.source_limits import read_header  # noqa: PLC0415

        with tempfile.TemporaryDirectory(prefix="qualify-source-head-") as tmp:
            source = Path(tmp) / "source"
            try:
                self._fetch_local_source(tenant_id, source_key, source)
                return read_header(source)
            except Exception as exc:  # noqa: BLE001 — the copy is kept either way
                logger.warning("source header not read on reuse: %s", type(exc).__name__)
                return None

    def _kept_strip_facts(
        self, tenant_id: UUID, strip_key: str, head: Any | None, spec: _CopySpec
    ) -> dict[str, Any]:
        """The result's strip facts for a strip found already written (a retry after its
        PUT): the layout from the original's length, the tile size from the kept JPEG's
        own header (a few KB read back). `strip_skipped` when either cannot be read — the
        timeline then shows no frames, never misplaced ones."""
        layout = strip_layout(getattr(head, "duration_s", None))
        if layout is None:
            return {"strip_skipped": "no_duration"}
        with tempfile.TemporaryDirectory(prefix=f"qualify-{spec.step}-strip-") as tmp:
            kept = Path(tmp) / "strip.jpg"
            try:
                self._download(tenant_id, strip_key, kept)
            except Exception as exc:  # noqa: BLE001 — the copy is kept either way
                logger.warning("kept strip not read: %s", type(exc).__name__)
                return {"strip_skipped": "unread"}
            made = _made_strip_facts(kept, layout)
        if made is None:
            return {"strip_skipped": "unread"}
        return {"strip_key": strip_key, "strip": {**made, "reused": True}}

    def _fetch_local_source(self, tenant_id: UUID, key: str, target: Path) -> None:
        """The owner's file into `target`: from R2 (`t/…`, `gallery/…`), or an old local
        `uploads/…` key through the CM-9 key map, else from the volume."""
        from qualify_shared.objects.keys import is_object_store_key  # noqa: PLC0415

        if not is_object_store_key(key):
            from qualify_api.creative.owner_uploads import resolve_moved_key  # noqa: PLC0415

            moved = resolve_moved_key(tenant_id, key)
            if moved is None:
                local = self._root / key
                if not local.is_file():
                    raise FileNotFoundError(key)
                shutil.copyfile(local, target)
                return
            key = moved
        self._download(tenant_id, key, target)

    def _settle_copy(
        self, job: ClaimedJob, spec: _CopySpec, key: str, version: str, facts: dict[str, Any]
    ) -> JobOutcome:
        now = self._clock()
        with tenant_session(job.tenant_id) as session:
            row = session.get(GalleryJob, job.id, with_for_update=True)
            if row is None or row.status != STATUS_RUNNING or row.attempts != job.attempts:
                return JobOutcome(job.id, "lost_lease")
            row.status = STATUS_DONE
            row.lease_until = None
            row.updated_at = now
            row.finished_at = now
            row.last_error_code = None
            # ED-11b review: the result's version is the JOB's (what was asked for and what
            # the readers match on), the encoder's own is kept beside it — a job settled by
            # a worker of another version is then told apart (`upload_previews._fold`)
            payload = job.payload or {}
            row.result = {
                **facts,
                "source_key": payload.get("source_key"),
                spec.target_field: key,
                "version": str(
                    payload.get("version") or getattr(row, "pipeline_version", None) or version
                ),
                "made_with": version,
                "cost_usd": "0.00",
                "worker": worker_id(),
            }
        return JobOutcome(job.id, STATUS_DONE)

    # -- seasonal_media (m-24976892) ---------------------------------------------------

    def _seasonal_job(self, job: ClaimedJob) -> SeasonalJob | None:
        try:
            return SeasonalJob.from_payload(
                job.payload, tenant_id=job.tenant_id, brand_id=job.brand_id
            )
        except (KeyError, ValueError, TypeError):
            return None

    def _process_seasonal(self, job: ClaimedJob) -> JobOutcome:
        """One seasonal sticker or short video (`creative.seasonal_job`): the handler
        renders, stores and marks the library row; this settles the queue row."""
        if self._seasonal is None:
            return self._fail(job, "seasonal_unavailable", permanent=False)
        seasonal = self._seasonal_job(job)
        if seasonal is None:
            return self._fail(job, "payload_invalid", permanent=True)
        outcome = self._seasonal.handle(seasonal, still_ours=lambda: self._renew_lease(job))
        if outcome.status in ("done", "skipped"):
            return self._settle_seasonal_done(job, outcome.result, outcome.reason)
        if outcome.status == "lost_lease":
            return JobOutcome(job.id, "lost_lease")
        if outcome.reason in UNTOUCHED_SEASONAL_FAILURES:
            # The payload is not this row's (or the row is gone): nothing was written and
            # nothing may be — no `give_up` (it would mark/delete from the payload).
            return self._fail(job, outcome.reason, permanent=True, cleanup=False)
        # "failed": the handler already marked the row; "retry": transient
        return self._fail(job, outcome.reason or "seasonal", permanent=outcome.status == "failed")

    def _settle_seasonal_done(
        self, job: ClaimedJob, result: dict[str, Any], skipped: str
    ) -> JobOutcome:
        now = self._clock()
        with tenant_session(job.tenant_id) as session:
            row = session.get(GalleryJob, job.id, with_for_update=True)
            if row is None or row.status != STATUS_RUNNING or row.attempts != job.attempts:
                return JobOutcome(job.id, "lost_lease")
            row.status = STATUS_DONE
            row.lease_until = None
            row.updated_at = now
            row.finished_at = now
            row.last_error_code = None
            row.result = {**result, "skipped": skipped or None, "worker": worker_id()}
        return JobOutcome(job.id, STATUS_DONE)

    # -- cut (CM-3) --------------------------------------------------------------------

    def _process_cut(self, job: ClaimedJob) -> JobOutcome:
        if job.status == STATUS_PARTS_SAVED:  # reclaimed past the point of no return
            return self._finish_cut(job)
        if self._cutter is None:
            return self._fail(job, "cutter_unavailable", permanent=False)
        if job.source_media_id is None or not job.segments:
            return self._fail(job, "cut_invalid", permanent=True)
        with tenant_session(job.tenant_id) as session:
            source = session.get(BusinessMedia, job.source_media_id)
            if source is None or source.deleted_at is not None:
                source_key, duration_ms = None, 0
            else:
                source_key, duration_ms = source.object_key, int(source.duration_ms or 0)
        if source_key is None:
            return self._fail(job, "source_missing", permanent=True)
        if job.segments[-1][1] > duration_ms:
            return self._fail(job, "cut_invalid", permanent=True)
        with tempfile.TemporaryDirectory(prefix="qualify-gallery-cut-") as tmp:
            original = Path(tmp) / "original.mp4"
            try:
                self._download(job.tenant_id, source_key, original)
            except ObjectNotFound:
                return self._fail(job, "source_missing", permanent=True)
            except Exception as exc:  # noqa: BLE001 — R2 hiccup: retry
                return self._fail(job, f"r2_read:{type(exc).__name__}", permanent=False)
            parts: list[CutBusinessPart] = []
            for index, (start_ms, end_ms) in enumerate(job.segments):
                try:
                    part = self._cutter.cut_file(
                        original,
                        start_ms=start_ms,
                        end_ms=end_ms,
                        out_dir=Path(tmp) / f"part-{index}",
                    )
                except UnreadableVideo:
                    return self._fail(job, "unreadable", permanent=True)
                except Exception as exc:  # noqa: BLE001 — timeouts, OOM kills: retry
                    return self._fail(job, f"cut:{type(exc).__name__}", permanent=False)
                if not self._renew_lease(job):  # reclaimed meanwhile: not ours any more
                    return JobOutcome(job.id, "lost_lease")
                parts.append(part)
            sizes: list[int] = []
            try:
                for index, part in enumerate(parts):
                    part_id = cut_part_media_id(job.id, index)
                    with part.video_path.open("rb") as fh:
                        self._gate.put_gallery_media(
                            job.tenant_id, part_id, VIDEO_KEY, fh, part.content_type
                        )
                    with part.poster_path.open("rb") as fh:
                        self._gate.put_gallery_media(
                            job.tenant_id, part_id, POSTER_KEY, fh, part.poster_content_type
                        )
                    sizes.append(part.video_path.stat().st_size)
            except Exception as exc:  # noqa: BLE001 — retry onto the same keys
                return self._fail(job, f"r2_write:{type(exc).__name__}", permanent=False)
        try:
            saved = self._save_parts(job, parts, sizes)
        except Exception as exc:  # noqa: BLE001 — the transaction rolled back as a whole
            return self._fail(job, f"settle:{type(exc).__name__}", permanent=False)
        if saved is not None:
            return saved
        return self._finish_cut(job)

    def _download(self, tenant_id: UUID, object_key: str, target: Path) -> None:
        stream = self._gate.open_object(tenant_id, object_key)
        try:
            with target.open("wb") as out:
                shutil.copyfileobj(stream, out, 1024 * 1024)
        finally:
            close = getattr(stream, "close", None)
            if callable(close):
                close()

    def _save_parts(
        self, job: ClaimedJob, parts: Sequence[CutBusinessPart], sizes: Sequence[int]
    ) -> JobOutcome | None:
        """Step 3, ONE transaction: the parts' rows in the original's place, the
        original's tombstone and the job `parts_saved`. None when it committed; an
        outcome when it did not (lease lost, or the original vanished). When a publication
        uses the original (m-25017286, 6d) the parts go right after it, the original stays
        untouched and the job is `done` here — the outcome says so."""
        now = self._clock()
        part_ids = [cut_part_media_id(job.id, i) for i in range(len(parts))]
        with tenant_session(job.tenant_id) as session:
            row = session.get(GalleryJob, job.id, with_for_update=True)
            if row is None or row.status != STATUS_RUNNING or row.attempts != job.attempts:
                return JobOutcome(job.id, "lost_lease")
            _lock_gallery(session, job.brand_id)
            source = session.get(BusinessMedia, job.source_media_id, with_for_update=True)
            kept = False
            if source is None or source.deleted_at is not None:
                missing = True
            else:
                missing = False
                # m-25017286 (ADR 49 §2.6, 6d): a publication that uses the original keeps
                # it — the parts are saved as new videos after it and nothing is removed.
                # Asked here, with the original locked, so the 0200 trigger never refuses
                # the tombstone and fails the cut
                kept = bool(
                    media_refs.holders(
                        session,
                        tenant_id=job.tenant_id,
                        kind=media_refs.BUSINESS,
                        media_id=source.id,
                    )
                )
                first = source.position + 1 if kept else source.position
                room = len(parts) if kept else len(parts) - 1
                if room > 0:  # make room right after the original, keep the order
                    session.execute(
                        update(BusinessMedia)
                        .where(
                            BusinessMedia.brand_id == job.brand_id,
                            BusinessMedia.deleted_at.is_(None),
                            BusinessMedia.position > source.position,
                            BusinessMedia.id != source.id,
                        )
                        .values(position=BusinessMedia.position + room)
                    )
                base_name = (source.filename or "")[:180]
                base_title = shown_title(source.title, source.filename or "")
                for index, (part, size) in enumerate(zip(parts, sizes, strict=True)):
                    prefix = gallery_media_prefix(job.tenant_id, part_ids[index])
                    part_suffix = f" (parte {index + 1})"
                    session.execute(
                        insert(BusinessMedia)
                        .values(
                            id=part_ids[index],
                            tenant_id=job.tenant_id,
                            brand_id=job.brand_id,
                            media_type=MEDIA_TYPE_VIDEO,
                            object_key=prefix + VIDEO_KEY,
                            poster_key=prefix + POSTER_KEY,
                            content_type=part.content_type,
                            width=part.width,
                            height=part.height,
                            duration_ms=min(max(int(part.duration_ms), 1), 60_000),
                            bytes=size,
                            has_audio=bool(part.has_audio),
                            position=first + index,
                            filename=f"{base_name} (parte {index + 1})".strip(),
                            # The original is deleted: its words move to the parts (m-25264111).
                            title=(
                                base_title[: MAX_TITLE_CHARS - len(part_suffix)].rstrip()
                                + part_suffix
                            ).strip(),
                            description=source.description,
                            tags=list(source.tags),
                            upload_sha256=None,
                            source_media_id=source.id,
                            cut_start_ms=part.start_ms,
                            cut_end_ms=part.end_ms,
                            job_id=job.id,
                            pipeline_version=CUT_PIPELINE_VERSION,
                        )
                        .on_conflict_do_nothing(index_elements=["id"])
                    )
                row.updated_at = now
                row.last_error_code = None
                row.result = {
                    **(row.result or {}),
                    "part_ids": [str(p) for p in part_ids],
                    "parts_bytes": sum(sizes),
                    "worker": worker_id(),
                }
                if kept:
                    # nothing to delete: the job is done in this same transaction
                    row.status = STATUS_DONE
                    row.lease_until = None
                    row.finished_at = now
                    row.result = {**row.result, "original_kept": True}
                else:
                    source.deleted_at = now
                    row.status = STATUS_PARTS_SAVED
                    row.lease_until = now + self._lease
        if missing:
            return self._fail(job, "source_missing", permanent=True)
        if kept:
            return JobOutcome(job.id, STATUS_DONE)
        return None

    def _finish_cut(self, job: ClaimedJob) -> JobOutcome:
        """Steps 4 and 5, both idempotent: the original's folder, then its row and the
        job `done`. A failure keeps the job `parts_saved` for a retry."""
        assert job.source_media_id is not None
        try:
            deleted = self._gate.delete_gallery_media(job.tenant_id, job.source_media_id)
        except Exception as exc:  # noqa: BLE001 — R2 hiccup: retry steps 4 and 5
            return self._retry_finish(job, f"r2_delete:{type(exc).__name__}")
        now = self._clock()
        with tenant_session(job.tenant_id) as session:
            row = session.get(GalleryJob, job.id, with_for_update=True)
            if row is None or row.status != STATUS_PARTS_SAVED or row.attempts != job.attempts:
                return JobOutcome(job.id, "lost_lease")
            session.execute(
                delete(BusinessMedia).where(
                    BusinessMedia.id == job.source_media_id, BusinessMedia.deleted_at.is_not(None)
                )
            )
            row.status = STATUS_DONE
            row.lease_until = None
            row.updated_at = now
            row.finished_at = now
            row.last_error_code = None
            row.result = {
                **(row.result or {}),
                "deleted_objects": deleted.objects,
                "deleted_bytes": deleted.bytes,
            }
        return JobOutcome(job.id, STATUS_DONE)

    def _retry_finish(self, job: ClaimedJob, code: str) -> JobOutcome:
        now = self._clock()
        with tenant_session(job.tenant_id) as session:
            row = session.get(GalleryJob, job.id, with_for_update=True)
            if row is None or row.status != STATUS_PARTS_SAVED or row.attempts != job.attempts:
                return JobOutcome(job.id, "lost_lease", code)
            if row.attempts >= self._max_attempts:
                _hand_off_to_reconciler(row, code, now)
                handed_off = True
            else:
                row.lease_until = now + RETRY_BACKOFF * row.attempts
                row.last_error_code = code
                row.updated_at = now
                handed_off = False
        logger.warning(
            "media_worker.cut_finish_failed tenant=%s job=%s code=%s handed_off=%s",
            job.tenant_id,
            job.id,
            code,
            handed_off,
        )
        return JobOutcome(job.id, STATUS_DONE if handed_off else "retry", code)

    def _process_ingest(self, job: ClaimedJob) -> JobOutcome:
        media_id = ingest_media_id(job.id)
        try:
            source = resolve_staged(self._root, job.tenant_id, job.staged_path or "")
        except ValueError:
            return self._fail(job, "staging_invalid", permanent=True)
        if not source.is_file():
            return self._fail(job, "staging_missing", permanent=True)
        with tempfile.TemporaryDirectory(prefix="qualify-gallery-") as tmp:
            try:
                video = self._normalizer.normalize_file(source, out_dir=Path(tmp))
            except UnreadableVideo:
                return self._fail(job, "unreadable", permanent=True)
            except Exception as exc:  # noqa: BLE001 — timeouts, OOM kills: retry
                return self._fail(job, f"normalize:{type(exc).__name__}", permanent=False)
            if not self._renew_lease(job):  # reclaimed while transcoding: not ours any more
                return JobOutcome(job.id, "lost_lease")
            try:
                with video.video_path.open("rb") as fh:
                    self._gate.put_gallery_media(
                        job.tenant_id, media_id, VIDEO_KEY, fh, video.content_type
                    )
                with video.poster_path.open("rb") as fh:
                    self._gate.put_gallery_media(
                        job.tenant_id, media_id, POSTER_KEY, fh, video.poster_content_type
                    )
                size = video.video_path.stat().st_size
            except Exception as exc:  # noqa: BLE001 — R2 hiccup: retry onto the same keys
                return self._fail(job, f"r2_write:{type(exc).__name__}", permanent=False)
        try:
            outcome = self._settle_done(job, media_id, video, size)
        except Exception as exc:  # noqa: BLE001
            return self._fail(job, f"settle:{type(exc).__name__}", permanent=False)
        if outcome.status == STATUS_DONE:
            discard_staged(self._root, job.tenant_id, job.staged_path or "")
            if outcome.media_id != media_id:  # the same file went live meanwhile
                self._forget(job.tenant_id, media_id)
        return outcome

    def _renew_lease(self, job: ClaimedJob, *, until: timedelta | None = None) -> bool:
        """Extend the lease (by `until`, else the usual lease) before a long step or the
        R2 upload, if the job is still this worker's."""
        now = self._clock()
        with tenant_session(job.tenant_id) as session:
            row = session.get(GalleryJob, job.id, with_for_update=True)
            if row is None or row.status != STATUS_RUNNING or row.attempts != job.attempts:
                return False
            row.lease_until = now + max(self._lease, until or self._lease)
            row.updated_at = now
        return True

    def _settle_done(self, job: ClaimedJob, media_id: UUID, video: Any, size: int) -> JobOutcome:
        now = self._clock()
        prefix = gallery_media_prefix(job.tenant_id, media_id)
        with tenant_session(job.tenant_id) as session:
            row = session.get(GalleryJob, job.id, with_for_update=True)
            if row is None or row.status != STATUS_RUNNING or row.attempts != job.attempts:
                return JobOutcome(job.id, "lost_lease")
            _lock_gallery(session, job.brand_id)
            final_id = media_id
            existing = _live_by_digest(session, job.brand_id, job.upload_sha256 or "")
            if existing is not None and existing.id != media_id:
                final_id = existing.id
            elif existing is None:
                session.execute(
                    insert(BusinessMedia)
                    .values(
                        id=media_id,
                        tenant_id=job.tenant_id,
                        brand_id=job.brand_id,
                        media_type=MEDIA_TYPE_VIDEO,
                        object_key=prefix + VIDEO_KEY,
                        poster_key=prefix + POSTER_KEY,
                        content_type=video.content_type,
                        width=video.width,
                        height=video.height,
                        duration_ms=min(max(int(video.duration_ms), 1), 60_000),
                        bytes=size,
                        has_audio=bool(video.has_audio),
                        position=_next_position(session, job.brand_id),
                        filename=job.filename[:200],
                        upload_sha256=job.upload_sha256,
                        job_id=job.id,
                        pipeline_version=INGEST_PIPELINE_VERSION,
                    )
                    .on_conflict_do_nothing()
                )
            row.status = STATUS_DONE
            row.lease_until = None
            row.updated_at = now
            row.finished_at = now
            row.last_error_code = None
            row.result = {
                "media_id": str(final_id),
                "trimmed": bool(video.trimmed),
                "source_duration_ms": video.source_duration_ms,
                "duration_ms": int(video.duration_ms),
                "has_audio": bool(video.has_audio),
                "bytes": size,
                "duplicate_of_live": final_id != media_id,
                "worker": worker_id(),
            }
        return JobOutcome(job.id, STATUS_DONE, media_id=final_id)

    def _fail(
        self, job: ClaimedJob, code: str, *, permanent: bool, cleanup: bool = True
    ) -> JobOutcome:
        now = self._clock()
        with tenant_session(job.tenant_id) as session:
            row = session.get(GalleryJob, job.id, with_for_update=True)
            if row is None or row.status != STATUS_RUNNING or row.attempts != job.attempts:
                return JobOutcome(job.id, "lost_lease", code)
            final = permanent or row.attempts >= self._max_attempts
            if final:
                _settle_failed(row, code, now)
            else:
                row.status = STATUS_QUEUED
                row.lease_until = now + RETRY_BACKOFF * row.attempts
                row.last_error_code = code
                row.updated_at = now
        logger.warning(
            "media_worker.job_failed tenant=%s job=%s code=%s final=%s",
            job.tenant_id,
            job.id,
            code,
            final,
        )
        if final and cleanup:
            self._cleanup_failed(job, code)
        if final:
            return JobOutcome(job.id, STATUS_FAILED, code)
        return JobOutcome(job.id, "retry", code)

    def _cleanup_failed(self, job: ClaimedJob | None, code: str = "attempts_exhausted") -> None:
        """A failed job leaves nothing behind: an ingest's staged file and R2 folder; a
        cut's part folders `uuid5(job, i)`, enumerated from its spans without listing the
        bucket (it only ever fails BEFORE its parts were saved, so no row points there,
        and the original was never touched)."""
        if job is None:
            return
        if job.staged_path:
            discard_staged(self._root, job.tenant_id, job.staged_path)
        if job.kind == JOB_INGEST:
            self._forget(job.tenant_id, ingest_media_id(job.id))
        elif job.kind == JOB_CUT:
            for index in range(len(job.segments)):
                self._forget(job.tenant_id, cut_part_media_id(job.id, index))
        elif job.kind == JOB_SEASONAL and self._seasonal is not None:
            # the library row is failed (a no-op if the handler already did) and the
            # medium's deterministic key removed; nothing else was written
            seasonal = self._seasonal_job(job)
            if seasonal is not None:
                self._seasonal.give_up(seasonal, code)

    def _forget(self, tenant_id: UUID, media_id: UUID) -> None:
        try:
            self._gate.delete_gallery_media(tenant_id, media_id)
        except Exception as exc:  # noqa: BLE001 — the reconciler deletes it after 24 h
            logger.warning("media_worker.forget_failed error=%s", describe_failure(exc))

    # -- reconciler --------------------------------------------------------------------

    def reconcile_tenant(self, tenant_id: UUID) -> ReconcileReport:
        now = self._clock()
        report = ReconcileReport(tenant_id=tenant_id)
        with tenant_session(tenant_id) as session:
            rows = session.execute(select(BusinessMedia.id, BusinessMedia.deleted_at)).all()
            jobs = session.execute(
                select(
                    GalleryJob.id, GalleryJob.kind, GalleryJob.staged_path, GalleryJob.segments
                ).where(GalleryJob.status.in_(ACTIVE_STATUSES))
            ).all()
        known = {r.id for r in rows}
        expected: set[UUID] = set()
        staged_in_use: set[str] = set()
        for j in jobs:
            if j.kind == JOB_INGEST:
                expected.add(ingest_media_id(j.id))
            elif j.kind == JOB_CUT:
                expected.update(cut_part_media_id(j.id, i) for i in range(len(j.segments or [])))
            if j.staged_path:
                staged_in_use.add(j.staged_path)

        # (a) folders with no row, no tombstone and no active job, older than 24 h.
        try:
            listed = self._gate.list_gallery_media(tenant_id)
        except Exception as exc:  # noqa: BLE001
            report.errors.append(f"list:{type(exc).__name__}")
            listed = []
        newest: dict[UUID, datetime | None] = {}
        for obj in listed:
            if obj.media_id is None:
                continue
            seen = newest.get(obj.media_id, datetime.min.replace(tzinfo=UTC))
            if obj.last_modified is None or seen is None:
                newest[obj.media_id] = None
            else:
                newest[obj.media_id] = max(seen, obj.last_modified)
        for media_id, modified in sorted(newest.items(), key=lambda kv: str(kv[0])):
            if media_id in known or media_id in expected:
                continue
            if modified is None:
                report.undated += 1
                continue
            if now - modified <= ORPHAN_AGE:
                continue
            self._delete_folder(tenant_id, media_id, report, count_folder=True)

        # (b) tombstones older than 1 h: folder, then row.
        for r in rows:
            if r.deleted_at is None or now - r.deleted_at <= TOMBSTONE_AGE:
                continue
            if not self._delete_folder(tenant_id, r.id, report, count_folder=False):
                continue
            with tenant_session(tenant_id) as session:
                session.execute(
                    delete(BusinessMedia).where(
                        BusinessMedia.id == r.id, BusinessMedia.deleted_at.is_not(None)
                    )
                )
            report.tombstones += 1

        # (c) staged files older than 24 h that no active job points at.
        folder = staging_dir(self._root, tenant_id)
        if folder.is_dir():
            for path in folder.iterdir():
                try:
                    relpath = staging_relpath(tenant_id, UUID(path.name))
                except ValueError:
                    continue
                if relpath in staged_in_use or not path.is_file():
                    continue
                age = now - datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)
                if age > STAGING_AGE:
                    path.unlink(missing_ok=True)
                    report.staging_files += 1
        return report

    def _delete_folder(
        self, tenant_id: UUID, media_id: UUID, report: ReconcileReport, *, count_folder: bool
    ) -> bool:
        try:
            deleted = self._gate.delete_gallery_media(tenant_id, media_id)
        except Exception as exc:  # noqa: BLE001 — next run tries again
            # Per folder, unlike the piece purges that stop at the first refusal: a
            # Galería pass meets a handful of tombstones, and a lock may cover some of
            # them only (by age), so each folder gets its own try.
            if is_bucket_refusal(exc):
                report.locked += 1
                report.locked_codes.update(refusal_codes(exc))
            else:
                report.errors.append(f"delete:{describe_failure(exc)}")
            return False
        report.objects += deleted.objects
        report.bytes += deleted.bytes
        if count_folder or deleted.objects:
            report.folders += 1
        return True


def _made_strip_facts(path: Path, layout: StripLayout) -> dict[str, Any] | None:
    """What the result records of a strip JPEG at `path` (ED-11b): its layout, the tile's
    size in pixels (the image's over `columns` × `rows`: the `tile` filter adds no margin)
    and its bytes. None when there is no image or its size does not split into the grid."""
    from PIL import Image  # noqa: PLC0415

    try:
        size = path.stat().st_size
        with Image.open(path) as image:
            width, height = image.size
    except Exception:  # noqa: BLE001 — absent or not an image
        return None
    if size <= 0 or width % layout.columns or height % layout.rows:
        return None
    return {
        **layout.to_dict(),
        "tile_width": width // layout.columns,
        "tile_height": height // layout.rows,
        "bytes": size,
    }


def _claimed(job: GalleryJob) -> ClaimedJob:
    return ClaimedJob(
        id=job.id,
        tenant_id=job.tenant_id,
        brand_id=job.brand_id,
        kind=job.kind,
        staged_path=job.staged_path,
        filename=job.filename,
        upload_sha256=job.upload_sha256,
        attempts=job.attempts,
        status=job.status,
        source_media_id=job.source_media_id,
        segments=_spans(job.segments),
        payload=dict(job.payload) if job.payload else None,
    )


def _spans(segments: Any) -> tuple[tuple[int, int], ...]:
    """A cut job's stored spans (`[{"start_ms", "end_ms"}, …]`) as tuples; anything
    malformed gives () and the job fails as `cut_invalid`."""
    if not isinstance(segments, list):
        return ()
    spans: list[tuple[int, int]] = []
    for item in segments:
        try:
            spans.append((int(item["start_ms"]), int(item["end_ms"])))
        except (KeyError, TypeError, ValueError):
            return ()
    return tuple(spans)


def _settle_failed(job: GalleryJob, code: str, now: datetime) -> None:
    job.status = STATUS_FAILED
    job.lease_until = None
    job.last_error_code = code
    job.updated_at = now
    job.finished_at = now


def _hand_off_to_reconciler(job: GalleryJob, code: str, now: datetime) -> None:
    """A cut whose parts are saved but whose original could not be deleted after every
    attempt: the parts stay (never undone), the original is a tombstone the daily
    reconciler finishes (rule b). The job ends `done` so the video's mark is lifted."""
    job.status = STATUS_DONE
    job.lease_until = None
    job.last_error_code = code
    job.updated_at = now
    job.finished_at = now
    job.result = {**(job.result or {}), "original_left_to_reconciler": True}


# --- which tenants ------------------------------------------------------------------------


class TenantSource(Protocol):
    def with_jobs(self) -> list[UUID]: ...

    def for_reconcile(self) -> list[UUID]: ...


class ScopedTenants:
    """A fixed, non-empty set of tenants: no cross-tenant read ever happens."""

    def __init__(self, tenant_ids: Iterable[UUID]) -> None:
        self._ids = list(dict.fromkeys(tenant_ids))
        if not self._ids:
            raise ValueError("a scoped pass needs at least one tenant id")

    def with_jobs(self) -> list[UUID]:
        return list(self._ids)

    def for_reconcile(self) -> list[UUID]:
        return list(self._ids)


class DiscoveredTenants:
    """Production discovery through `admin_session` — tenant ids only."""

    def with_jobs(self) -> list[UUID]:
        from qualify_shared.db.admin import admin_session  # noqa: PLC0415

        with admin_session() as session:
            return list(
                session.scalars(
                    select(GalleryJob.tenant_id)
                    .where(GalleryJob.status.in_(ACTIVE_STATUSES))
                    .distinct()
                    .order_by(GalleryJob.tenant_id)
                )
            )

    def for_reconcile(self) -> list[UUID]:
        from qualify_shared.db.admin import admin_session  # noqa: PLC0415

        from qualify_api.tenancy.models import Tenant  # noqa: PLC0415

        with admin_session() as session:
            return list(session.scalars(select(Tenant.id).order_by(Tenant.id)))


# --- the loop -----------------------------------------------------------------------------


@dataclass
class PassReport:
    tenants: int = 0
    outcomes: list[JobOutcome] = field(default_factory=list)
    error: str = ""


def jobs_pass(runner: MediaJobRunner, tenants: TenantSource, *, limit: int) -> PassReport:
    report = PassReport()
    try:
        tenant_ids = tenants.with_jobs()
    except Exception as exc:  # noqa: BLE001
        logger.exception("media_worker.discovery_failed")
        report.error = type(exc).__name__
        return report
    report.tenants = len(tenant_ids)
    for tenant_id in tenant_ids:
        try:
            report.outcomes.extend(runner.run_tenant(tenant_id, limit=limit))
        except Exception:  # noqa: BLE001 — one tenant must not stop the others
            logger.exception("media_worker.tenant_failed tenant=%s", tenant_id)
    for outcome in report.outcomes:
        logger.info(
            "media_worker.job job=%s status=%s code=%s",
            outcome.job_id,
            outcome.status,
            outcome.error_code or "none",
        )
    return report


def reconcile_pass(runner: MediaJobRunner, tenants: TenantSource) -> list[ReconcileReport]:
    try:
        tenant_ids = tenants.for_reconcile()
    except Exception:  # noqa: BLE001
        logger.exception("media_worker.reconcile_discovery_failed")
        return []
    reports: list[ReconcileReport] = []
    for tenant_id in tenant_ids:
        try:
            report = runner.reconcile_tenant(tenant_id)
        except Exception:  # noqa: BLE001
            logger.exception("media_worker.reconcile_tenant_failed tenant=%s", tenant_id)
            continue
        if report.locked:
            logger.warning(
                "media_worker.reconcile_locked tenant=%s folders=%d codes=%s "
                "(the bucket refuses these deletes; folders and tombstones kept, "
                "retried next pass)",
                tenant_id,
                report.locked,
                ",".join(sorted(report.locked_codes)) or "unknown",
            )
        if (
            report.folders
            or report.tombstones
            or report.staging_files
            or report.errors
            or report.locked
        ):
            logger.info(
                "media_worker.reconcile tenant=%s folders=%d objects=%d bytes=%d "
                "tombstones=%d staging_files=%d undated=%d locked=%d errors=%s",
                tenant_id,
                report.folders,
                report.objects,
                report.bytes,
                report.tombstones,
                report.staging_files,
                report.undated,
                report.locked,
                ",".join(report.errors) or "none",
            )
        reports.append(report)
    return reports


def run_loop(
    runner: MediaJobRunner,
    tenants: TenantSource,
    *,
    interval: int,
    limit: int,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    should_stop: Callable[[], bool] = lambda: False,
    max_ticks: int | None = None,
) -> int:
    """Reconcile at start and every 24 h; a jobs pass every `interval` s (start to start)."""
    last_reconcile: float | None = None
    ticks = 0
    while not should_stop():
        started = clock()
        if last_reconcile is None or started - last_reconcile >= RECONCILE_EVERY_SECONDS:
            reconcile_pass(runner, tenants)
            last_reconcile = started
        jobs_pass(runner, tenants, limit=limit)
        ticks += 1
        if max_ticks is not None and ticks >= max_ticks:
            return 0
        sleep(max(0.0, interval - (clock() - started)))
    return 0


# --- production wiring and CLI ------------------------------------------------------------


def production_runner() -> MediaJobRunner:
    from qualify_creative.video.business import FfmpegBusinessVideoNormalizer  # noqa: PLC0415
    from qualify_creative.video.business_cut import FfmpegBusinessVideoCutter  # noqa: PLC0415
    from qualify_creative.video.local_normalize import (  # noqa: PLC0415
        FfmpegLocalSourceNormalizer,
    )
    from qualify_creative.video.upload_preview import FfmpegUploadPreviewer  # noqa: PLC0415
    from qualify_shared.objects.config import R2Settings  # noqa: PLC0415
    from qualify_shared.objects.gate import ObjectGate  # noqa: PLC0415
    from qualify_shared.objects.s3 import R2ObjectStore  # noqa: PLC0415

    from qualify_api.creative.composition import media_root  # noqa: PLC0415
    from qualify_api.creative.placement_advice import (  # noqa: PLC0415
        production_placement_advisor,
    )
    from qualify_api.creative.placement_ai import placement_enabled  # noqa: PLC0415
    from qualify_api.creative.seasonal_job import production_seasonal_handler  # noqa: PLC0415

    gate = ObjectGate(R2ObjectStore(R2Settings.from_env()))
    return MediaJobRunner(
        gate=gate,
        staging_root=media_root(),
        normalizer=FfmpegBusinessVideoNormalizer(),
        cutter=FfmpegBusinessVideoCutter(),
        seasonal=production_seasonal_handler(gate),
        local_normalizer=FfmpegLocalSourceNormalizer(),
        previewer=FfmpegUploadPreviewer(),
        # EF-20 phase 2 (m-25026599): only behind its switch (off by default)
        placement=production_placement_advisor() if placement_enabled() else None,
    )


def _load_dotenv() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(Path(__file__).resolve().parents[5] / ".env", override=False)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m qualify_api.catalog.media_worker",
        description="Prepare the Galería's videos and reconcile its R2 folders (m-24955918).",
    )
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument(
        "--tenant",
        dest="tenants",
        action="append",
        type=UUID,
        metavar="UUID",
        help="Only this tenant (repeatable). Use this locally.",
    )
    scope.add_argument(
        "--all-tenants", action="store_true", help="Every tenant (production discovery)."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true", help="One jobs pass, then exit.")
    mode.add_argument("--reconcile", action="store_true", help="One reconcile pass, then exit.")
    parser.add_argument(
        "--interval",
        type=int,
        default=DEFAULT_INTERVAL_SECONDS,
        help=f"Seconds between jobs passes (default {DEFAULT_INTERVAL_SECONDS}).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=DEFAULT_JOBS_PER_TENANT,
        help=f"Jobs per tenant per pass (default {DEFAULT_JOBS_PER_TENANT}).",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    make_runner: Callable[[], MediaJobRunner] | None = None,
) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.interval < MIN_INTERVAL_SECONDS:
        parser.error(f"--interval must be at least {MIN_INTERVAL_SECONDS} second(s)")
    if args.limit < 1:
        parser.error("--limit must be at least 1")
    _load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    tenants: TenantSource = DiscoveredTenants() if args.all_tenants else ScopedTenants(args.tenants)
    runner = (make_runner or production_runner)()
    logger.info(
        "media_worker.start scope=%s mode=%s interval=%ss",
        "all-tenants" if args.all_tenants else ",".join(str(t) for t in args.tenants),
        "once" if args.once else "reconcile" if args.reconcile else "loop",
        args.interval,
    )
    if args.once:
        return 1 if jobs_pass(runner, tenants, limit=args.limit).error else 0
    if args.reconcile:
        reconcile_pass(runner, tenants)
        return 0
    stopping = {"stop": False}

    def _stop(*_: object) -> None:
        stopping["stop"] = True

    signal.signal(signal.SIGTERM, _stop)
    try:
        with measure_connections():
            return run_loop(
                runner,
                tenants,
                interval=args.interval,
                limit=args.limit,
                should_stop=lambda: stopping["stop"],
            )
    except KeyboardInterrupt:
        logger.info("media_worker.stopped")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
