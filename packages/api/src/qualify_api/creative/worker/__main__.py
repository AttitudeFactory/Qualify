"""CLI of `creative-worker` (m-24852163). See `qualify_api.creative.worker` and `runner`.

    python -m qualify_api.creative.worker --tenant <uuid> [--tenant <uuid> ...] [--once]
    python -m qualify_api.creative.worker --all-tenants [--interval 2]

Scope is MANDATORY, like the other workers: `--tenant` only claims and recovers those
businesses' jobs (use it locally: the worker sends real, billed tasks to BytePlus once
executors are registered); `--all-tenants` is the production service.

`--once`: one round — lease recovery, claims, every claimed job carried to its end, and
one pass of the m-24852492 recovery — then exit.
"""

from __future__ import annotations

import argparse
import logging
import os
import signal
import threading
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from types import FrameType
from uuid import UUID

from qualify_api.creative import job_queue as q
from qualify_api.creative.process import mark_worker_process
from qualify_api.creative.worker.background import BackgroundChore
from qualify_api.creative.worker.downloads import DownloadGate, downloads_allowed
from qualify_api.creative.worker.executor import JobExecutor
from qualify_api.creative.worker.runner import (
    DEFAULT_INTERVAL_SECONDS,
    RECOVERY_EVERY_SECONDS,
    CreativeWorker,
    WorkerConfig,
    run_loop,
)
from qualify_api.creative.worker.store import PostgresQueueStore, QueueStore
from qualify_api.runtime_metrics import measure_connections

logger = logging.getLogger("qualify_api.creative.worker")

MIN_INTERVAL_SECONDS = 0.5


def _load_dotenv() -> None:
    """The repo-root `.env`, never overriding the environment (same as the other CLIs)."""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(Path(__file__).resolve().parents[6] / ".env", override=False)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m qualify_api.creative.worker",
        description="Run the generation queue worker (ADR 41) once or in a loop.",
    )
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument(
        "--tenant",
        dest="tenants",
        action="append",
        type=UUID,
        metavar="UUID",
        help="Only this tenant's jobs (repeatable). Use this locally.",
    )
    scope.add_argument(
        "--all-tenants", action="store_true", help="Every tenant's jobs (production)."
    )
    parser.add_argument("--once", action="store_true", help="Run one round and exit.")
    parser.add_argument(
        "--interval",
        type=float,
        default=DEFAULT_INTERVAL_SECONDS,
        help=f"Seconds between rounds (default {DEFAULT_INTERVAL_SECONDS:g}).",
    )
    return parser


def production_executors(stop: threading.Event | None = None) -> dict[str, JobExecutor]:
    """Real submit/poll/finish executors for the prepared jobs of each vendor pool. `stop`: the
    worker's shutdown signal, for the executors that pay more than once in a job."""
    from qualify_creative.adapters.byteplus_ark import SeedanceVideoAdapter
    from qualify_creative.adapters.byteplus_omnihuman import OmniHumanVideoAdapter

    from qualify_api.creative.brand_style_round_ai import production_round_executor
    from qualify_api.creative.business_character_ai import (
        production_business_character_executor,
    )
    from qualify_api.creative.composition import (
        ARK_BASE_URL,
        ARK_BASE_URL_ENV,
        DEFAULT_OMNIHUMAN_REQ_KEY,
        DEFAULT_SEEDANCE_MODEL,
        OMNIHUMAN_REQ_KEY_ENV,
        SEEDANCE_MODEL_ENV,
        production_content_service,
    )
    from qualify_api.creative.pipeline import PipelineStore
    from qualify_api.creative.product_cutout_ai import production_cutout_executor
    from qualify_api.creative.product_sticker_ai import (
        KIND_STICKER_CHARACTER,
        UnknownKindExecutor,
        production_character_executor,
    )
    from qualify_api.creative.seasonal_ai import (
        KindRoutedExecutor,
        production_seasonal_ai_executor,
    )
    from qualify_api.creative.worker.pipeline import PipelineExecutor

    service = production_content_service()
    store = PipelineStore()
    seedance = SeedanceVideoAdapter(
        model=os.environ.get(SEEDANCE_MODEL_ENV) or DEFAULT_SEEDANCE_MODEL,
        base_url=os.environ.get(ARK_BASE_URL_ENV) or ARK_BASE_URL,
    )
    return {
        # m-24976893: the seasonal AI videos share the Seedance pool's slots (ADR 41)
        q.SEEDANCE_POOL: KindRoutedExecutor(
            PipelineExecutor(service, store, seedance, "seedance"),
            {q.KIND_SEASONAL_VIDEO: lambda: production_seasonal_ai_executor(seedance)},
        ),
        # m-25017372: product sticker characters, one synchronous Seedream call each, on
        # their own pool (never a Seedance slot); the executor opens R2 on first use
        q.SEEDREAM_PRO_POOL: KindRoutedExecutor(
            UnknownKindExecutor(),
            {
                KIND_STICKER_CHARACTER: production_character_executor,
                # m-25129385: the business characters' options ride the same pool
                q.KIND_BUSINESS_CHARACTER: production_business_character_executor,
                # m-25042551: the cutouts of the product photos
                q.KIND_PRODUCT_CUTOUT: production_cutout_executor,
                # m-25042555: the rounds of brand style proposals (Claude, then the render)
                q.KIND_BRAND_STYLE_ROUND: lambda: production_round_executor(stop),
            },
        ),
        q.OMNIHUMAN_POOL: PipelineExecutor(
            service,
            store,
            OmniHumanVideoAdapter(
                req_key=os.environ.get(OMNIHUMAN_REQ_KEY_ENV) or DEFAULT_OMNIHUMAN_REQ_KEY,
            ),
            "omnihuman",
        ),
    }


def _night_preparation(
    prepare_pipeline: Callable[[], None], tenant_ids: Sequence[UUID] | None
) -> Callable[[], None]:
    import time

    from qualify_api.creative.final_recovery import recover_finals
    from qualify_api.creative.final_review import nightly_maintenance
    from qualify_api.creative.idle_joins import reopen_idle_joins
    from qualify_api.creative.preview_recovery import recover_previews
    from qualify_api.creative.unfinishable import settle_unfinished

    next_night_maintenance = 0.0

    def preparation() -> None:
        nonlocal next_night_maintenance
        now = time.monotonic()
        if now >= next_night_maintenance:
            try:
                night_tenants = tenant_ids
                if night_tenants is None:
                    from qualify_shared.db.creative_worker import creative_worker_session
                    from sqlalchemy import text

                    with creative_worker_session() as session:
                        night_tenants = tuple(
                            session.scalars(
                                text(
                                    "SELECT DISTINCT tenant_id FROM creative_jobs "
                                    "WHERE kind='final' AND status IN ('queued','failed')"
                                )
                            )
                        )
                # m-25419928: apart, so an error of one never stops the other
                try:
                    recover_finals(night_tenants)
                except Exception:
                    logger.exception("creative.worker.final_recovery_failed")
                # m-25434896: apart too; a video to close may have no job waiting
                try:
                    settle_unfinished(tenant_ids if tenant_ids is not None else _job_tenants())
                except Exception:
                    logger.exception("creative.worker.unfinishable_failed")
                nightly_maintenance(night_tenants)
            except Exception:
                logger.exception("creative.worker.nightly_maintenance_failed")
            finally:
                next_night_maintenance = now + 60
            # m-25419940: apart, so an error of one never stops the others
            try:
                recover_previews(tenant_ids if tenant_ids is not None else _given_up_tenants())
            except Exception as exc:
                logger.error(
                    "creative.worker.preview_recovery_failed error_type=%s", type(exc).__name__
                )
            # m-25434911: apart too; a stuck video's jobs are all done, so its own list
            try:
                reopen_idle_joins(tenant_ids if tenant_ids is not None else _job_tenants())
            except Exception:
                logger.exception("creative.worker.idle_joins_failed")
        prepare_pipeline()

    return preparation


def _job_tenants() -> tuple[UUID, ...]:
    """Every business with a generation job, whatever its state (queue columns only)."""
    from qualify_shared.db.creative_worker import creative_worker_session
    from sqlalchemy import text

    with creative_worker_session() as session:
        return tuple(session.scalars(text("SELECT DISTINCT tenant_id FROM creative_jobs")))


def _given_up_tenants() -> tuple[UUID, ...]:
    """The businesses with a video job that failed with a vendor task (queue columns only:
    the recovery reads the rest through each one's own door)."""
    from qualify_shared.db.creative_worker import creative_worker_session
    from sqlalchemy import text

    with creative_worker_session() as session:
        return tuple(
            session.scalars(
                text(
                    "SELECT DISTINCT tenant_id FROM creative_jobs WHERE kind<>'final' "
                    "AND status='failed' AND vendor_task_id IS NOT NULL"
                )
            )
        )


def main(
    argv: Sequence[str] | None = None,
    *,
    store: QueueStore | None = None,
    executors: Mapping[str, JobExecutor] | None = None,
    recovery: Callable[[], object] | None = None,
    install_signals: bool = True,
) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.interval < MIN_INTERVAL_SECONDS:
        parser.error(f"--interval must be at least {MIN_INTERVAL_SECONDS:g} seconds")
    _load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    mark_worker_process()  # VE-04d: heavy cuts run here, never in the Reflex process

    try:
        pools = q.parse_vendor_pools(os.environ.get(q.POOLS_ENV))
    except q.VendorPoolsConfigError as exc:
        logger.error("creative.worker.bad_config %s", exc)
        return 2
    scope_ids: list[UUID] | None = None if args.all_tenants else list(dict.fromkeys(args.tenants))
    if recovery is None:
        from qualify_api.creative.vendor_recovery import recovery_chore  # noqa: PLC0415

        recovery = recovery_chore(scope_ids)
    publish_load = None
    if store is None and scope_ids is None:
        from qualify_api.creative.worker.queue_load import production_load_chore  # noqa: PLC0415

        publish_load = production_load_chore(pools=pools)
    stop = threading.Event()
    chosen = dict(production_executors(stop) if executors is None else executors)
    # Monitor only the production store; injected stores never reach Redis/webhooks.
    from qualify_api.creative.worker.operations import (  # noqa: PLC0415
        production_monitor,
        read_snapshot,
    )

    monitor = production_monitor(scope_ids) if store is None else None
    original_recovery = recovery
    from qualify_api.mail.final_summary import morning_chore

    morning = morning_chore(scope_ids) if store is None and executors is None else None
    if morning is not None:
        # m-25120319: the email of a failed avatar rides the same background mail pass
        from qualify_api.creative.clip_avatar_mail import failure_mail_chore  # noqa: PLC0415

        morning = _chain(morning, failure_mail_chore(scope_ids))
    mail_runner: BackgroundChore | None = None
    covers_runner: BackgroundChore | None = None

    def maintenance() -> None:
        if mail_runner is not None:
            mail_runner.schedule()
        if covers_runner is not None:
            covers_runner.schedule()
        if original_recovery is not None:
            try:
                original_recovery()
            except Exception:
                logger.exception("creative.worker.legacy_recovery_failed")
        if publish_load is not None:
            try:
                publish_load()
            except Exception:
                logger.exception("creative.worker.public_load_failed")
        if monitor is not None:
            try:
                monitor.check(read_snapshot(now=monitor.clock(), tenant_ids=scope_ids))
            except Exception:
                logger.exception("creative.worker.queue_monitor_failed")

    def vendor_busy(busy: object) -> None:
        if monitor is not None and getattr(busy, "code", None) == "QuotaExceeded":
            monitor.quota_exceeded()

    gate = DownloadGate(downloads_allowed())
    worker = CreativeWorker(
        store or PostgresQueueStore(),
        chosen,
        WorkerConfig(pools=pools, tenant_ids=scope_ids),
        downloads=gate,
        on_vendor_busy=vendor_busy,
        stop=stop,
    )
    if morning is not None:
        mail_runner = BackgroundChore(morning, worker.stop)
    if store is None and executors is None:
        # N1 (m-25142900): the covers of video historias, off the loop's thread
        from qualify_api.creative.story_covers import cover_chore  # noqa: PLC0415

        covers_runner = BackgroundChore(cover_chore(scope_ids), worker.stop)
    if install_signals:
        _stop_on_signals(worker.stop)
    logger.info(
        "creative.worker.start scope=%s mode=%s pools=%s executors=%s downloads=%s",
        "all-tenants" if scope_ids is None else ",".join(str(t) for t in scope_ids),
        "once" if args.once else "loop",
        ",".join(f"{pool}={size}" for pool, size in pools.items()),
        ",".join(sorted(chosen)) or "none",
        gate.limit,
    )
    preparation = None
    prepare_pipeline = None
    if executors is None:
        from qualify_api.creative.composition import production_content_service
        from qualify_api.creative.pipeline import PipelineStore
        from qualify_api.creative.worker.pipeline import (
            JOIN_SHUTDOWN_GRACE_SECONDS,
            PipelinePreparation,
        )

        # VE-10a: a parent's join runs on its own thread, so the loop keeps beating
        prepare_pipeline = PipelinePreparation(
            production_content_service(),
            PipelineStore(),
            scope_ids,
            background_joins=True,
            stop=worker.stop,
        )
        preparation = _night_preparation(prepare_pipeline, scope_ids)
        join_grace = JOIN_SHUTDOWN_GRACE_SECONDS

    with measure_connections():
        try:
            code = run_loop(
                worker,
                once=args.once,
                interval=args.interval,
                sidecar=maintenance,
                preparation=preparation,
                sidecar_every=RECOVERY_EVERY_SECONDS,
                on_round=monitor.beat if monitor is not None else None,
            )
        finally:
            shutdown = getattr(prepare_pipeline, "shutdown", None)
            if callable(shutdown):
                # `--once` waits for its join; a stopping loop waits a little, then lets it go
                shutdown(None if args.once else join_grace)
    logger.info("creative.worker.stopped downloads_peak=%s", gate.peak)
    return code


def _chain(*chores: Callable[[], int]) -> Callable[[], int]:
    """One mail pass running each chore in turn; one that raises never stops the next."""

    def run() -> int:
        count = 0
        for chore in chores:
            try:
                count += chore()
            except Exception as exc:
                # the type only: a mail error's text may carry an address or a body
                logger.error("creative.worker.mail_chore_failed error_type=%s", type(exc).__name__)
        return count

    return run


def _stop_on_signals(stop: threading.Event) -> None:
    """SIGTERM (a deploy) and SIGINT (Ctrl+C) end the loop between rounds; in-flight jobs
    hand themselves back at their next poll."""

    def handler(signum: int, frame: FrameType | None) -> None:
        logger.info("creative.worker.stopping signal=%s", signum)
        stop.set()

    signal.signal(signal.SIGTERM, handler)
    signal.signal(signal.SIGINT, handler)


if __name__ == "__main__":
    raise SystemExit(main())
