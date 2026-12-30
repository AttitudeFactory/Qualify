"""The webhook intake worker (QUA-147): runs the processor and the retention purge.

    python -m qualify_api.webhooks.worker --once            # one batch, then exit
    python -m qualify_api.webhooks.worker [--interval 5]    # a batch every N s until Ctrl+C
    python -m qualify_api.webhooks.worker --purge [--execute]
    python -m qualify_api.webhooks.worker --purge-account <ig_account_id> [--execute]
    python -m qualify_api.webhooks.worker --requeue-comments [--account <ig_id>] [--execute]
    python -m qualify_api.webhooks.worker --requeue-postbacks [--account <ig_id>] [--execute]
    python -m qualify_api.webhooks.worker --requeue-deleted (--account <ig_id> | --all-accounts)
                                          [--execute]

(`just webhook-tick`, `just webhook-worker`, `just webhook-purge …`,
`just webhook-requeue-comments`, `just webhook-requeue-postbacks`,
`just webhook-requeue-deleted`.)

`--requeue-comments` puts Instagram `comments` changes recorded as `unsupported` before the
`instagram:comments` handler existed back in the queue, so the next batches turn the ones
that @mention the account into mentions. Dry run (a count) unless `--execute`; idempotent
(`WebhookQueue.requeue_unsupported_comments`).

`--requeue-postbacks` does the same for Instagram `postback` items (Ice Breakers, template
buttons, menu items) recorded as `unsupported` before the `instagram:messages` handler read
them (m-24789472): the next batches turn them into inbound messages of Conversaciones,
one per `mid`, and reply to none of them (`WebhookQueue.requeue_unsupported_postbacks`).

`--requeue-deleted` does the same for Instagram DMs a person unsent (`is_deleted`) that were
recorded as `unsupported` (`message_deleted`) before m-25018661: the next batches erase the
stored copy and the original changes (`WebhookQueue.requeue_unsupported_deleted`). It
requires an explicit scope — `--account <ig_id>` or `--all-accounts` — because what it
replays deletes data.

In production the loop runs as the `webhook-worker` service of
`deploy/docker-compose.prod.yml`. Locally it runs only when someone starts it, against
whatever database `QUALIFY_WEBHOOK_WORKER_DSN` names (by default the local development
`qualify`).

Loop mode also sweeps mention sentiment still pending, once at start and then every
`SENTIMENT_SWEEP_EVERY` (QUA-152): that is when a new mention gets its label.

Loop mode also prioritizes the comments of Interacciones on the same cadence
(m-24852204): sentiment, commercial intent and the queries they open, a bounded batch per
Instagram connection (`comment_analysis.sweep_pending_comment_analysis`). Each comment is
normally analyzed right after the sync that brought it; the sweep catches backlogs,
failures and model outages. It never calls Meta and never sends anything.

**Both sweeps pay for sentiment** (Claude Haiku, m-24854496) only with
`QUALIFY_SENTIMENT_PROVIDER=haiku` and `QUALIFY_SENTIMENT_MAX_USD_PER_DAY`: at most that much
per business and day. Without them it is skipped; commercial intent and its queries still run.

Every `PREFILL_EVERY` in loop mode (and after the batch of `--once`) the worker also
drains the Brand Kit prefill jobs of Meegle Altas (PB-4, m-24852198;
`qualify_api.meegle.prefill`) when the Meegle engine is configured: ScrapeCreators +
Claude for real, then one comment on the Alta item. Nothing is queued
unless `QUALIFY_ALTA_PREFILL_ENABLED` and `QUALIFY_ALTA_PREFILL_MAX_USD` are set (off by
default), and a job found while off is settled without running.

Loop mode also runs the age purge for real, once at start and then every `PURGE_EVERY` —
that is what keeps "29 days + at most 24 h" ≤ 30 days (QUA-127). It deletes only
settled/failed changes older than `RETENTION`, never `pending`/`processing`.
The explicit `--purge` / `--purge-account` commands are DRY RUNS unless `--execute`: they
print what they would delete and delete nothing.

**Messages first (m-25017174, m-24854496).** Each loop pass processes the message batch and
runs every `DEFAULT_INTERVAL_SECONDS` (5 s; was 30 s, which made an Instagram or
WhatsApp message wait up to half a minute before it reached Conversaciones). The other
work runs beside the batches, in one task of its own that starts after the first batch: a
message never waits for a sweep, a Claude call or a prefill, only for the next tick. That
task does one job at a time and each keeps its own clock: the purge every `PURGE_EVERY`, the
two sweeps every `SENTIMENT_SWEEP_EVERY`, the Alta prefill drain every `PREFILL_EVERY` (30 s,
later while a sweep runs; `*.sweep … duration_s=` measures that). A sweep takes a bounded
batch of each business, so a backlog of one does not hold the others.

Stopping the worker in the middle of a sweep loses nothing: what was answered is recorded,
the call in flight stays on the ledger at its worst cost and its texts stay pending.

A batch that raises is logged and the loop continues; a crash loses nothing (claimed rows
go stale and are reclaimed). Several workers at once are safe (`FOR UPDATE SKIP LOCKED`,
compare-and-set settlement).
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import socket
import time
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from qualify_api.runtime_metrics import measure_connections
from qualify_api.webhooks.processor import DEFAULT_BATCH, ProcessReport, production_processor
from qualify_api.webhooks.repository import RETENTION, PurgeReport, WebhookQueue

if TYPE_CHECKING:
    from qualify_api.meegle.prefill import AltaPrefillRunner

logger = logging.getLogger("qualify_api.webhooks.worker")

# m-25017174: 30 s -> 5 s. A message (Instagram Direct, WhatsApp) is only visible in
# Conversaciones once a batch processed it; the HTTP intake only records it.
DEFAULT_INTERVAL_SECONDS = 5
MIN_INTERVAL_SECONDS = 5
PURGE_EVERY = timedelta(hours=24)
# m-25017174: the Alta prefill drain (PB-4) used to run after every batch, i.e. every 30 s.
# With a 5 s tick it keeps that cadence on its own clock (a DB poll when idle; a job is
# run once whatever the cadence, so the paid calls do not depend on it).
PREFILL_EVERY = timedelta(seconds=30)
# QUA-152: how often the loop analyzes the mentions and comments still pending.
SENTIMENT_SWEEP_EVERY = timedelta(minutes=10)
#: Housekeeping running longer than this is worth a line in the log: nothing else would say it.
CHORES_LATE = timedelta(minutes=15)


def _load_dotenv() -> None:
    """Same convention as the planner worker: the repo-root `.env`, never overriding
    what the environment already sets."""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(Path(__file__).resolve().parents[5] / ".env", override=False)


def worker_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m qualify_api.webhooks.worker",
        description="Process recorded Meta webhook changes (QUA-147).",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true", help="one batch, then exit")
    mode.add_argument("--purge", action="store_true", help="age purge (dry run unless --execute)")
    mode.add_argument(
        "--purge-account",
        metavar="IG_ACCOUNT_ID",
        help="delete everything recorded for one account (dry run unless --execute)",
    )
    mode.add_argument(
        "--requeue-comments",
        action="store_true",
        help="requeue Instagram comments recorded as unsupported (dry run unless --execute)",
    )
    mode.add_argument(
        "--requeue-postbacks",
        action="store_true",
        help="requeue Instagram postbacks recorded as unsupported (dry run unless --execute)",
    )
    mode.add_argument(
        "--requeue-deleted",
        action="store_true",
        help="requeue Instagram unsent DMs recorded as unsupported, so they are erased "
        "(needs --account or --all-accounts; dry run unless --execute)",
    )
    parser.add_argument(
        "--execute", action="store_true", help="really apply (purges and the --requeue-* modes)"
    )
    parser.add_argument("--account", metavar="IG_ACCOUNT_ID", help="--requeue-*: only this account")
    parser.add_argument(
        "--all-accounts",
        action="store_true",
        help="--requeue-deleted: every account (production only; the explicit opposite of "
        "--account)",
    )
    parser.add_argument("--interval", type=int, default=DEFAULT_INTERVAL_SECONDS)
    parser.add_argument("--limit", type=int, default=DEFAULT_BATCH)
    return parser


def _report_purge(kind: str, report: PurgeReport) -> None:
    verb = "deleted" if report.executed else "would delete (dry run)"
    print(f"{kind}: {verb} events={report.events} deliveries={report.deliveries}")


def _auto_purge(queue: WebhookQueue) -> None:
    try:
        report = queue.purge_expired(now=datetime.now(UTC), older_than=RETENTION, execute=True)
        logger.info(
            "webhooks.purge events=%d deliveries=%d (older than %s)",
            report.events,
            report.deliveries,
            RETENTION,
        )
    except Exception:  # noqa: BLE001 — a failed purge must not stop processing
        logger.exception("webhooks.purge failed")


async def _sentiment_sweep() -> None:
    """QUA-152: analyze mentions still pending (never analyzed, or failed below the
    attempt limit). The sweep itself never raises; this guard is belt and braces."""
    from qualify_api.comment_analysis import install_sentiment_provider  # noqa: PLC0415
    from qualify_api.mentions.composition import (  # noqa: PLC0415
        sweep_pending_mention_sentiment,
    )

    started = time.monotonic()
    try:
        install_sentiment_provider()
        report = await asyncio.to_thread(sweep_pending_mention_sentiment)
        if report.skipped:
            # No sentiment provider — nothing read.
            logger.debug("mentions.sentiment_sweep skipped=%s", report.skipped)
            return
        logger.info(
            "mentions.sentiment_sweep tenants=%d new=%d failed=%d tenants_errored=%d "
            "duration_s=%.1f",
            report.tenants,
            report.new_results,
            report.failed,
            report.tenants_errored,
            time.monotonic() - started,
        )
    except Exception:  # noqa: BLE001 — a failed sweep must not stop processing
        logger.exception("mentions.sentiment_sweep failed")


async def _comment_analysis_sweep() -> None:
    """m-24852204: prioritize comments still pending. The sweep never raises; this guard
    is belt and braces, same as `_sentiment_sweep`."""
    from qualify_api.comment_analysis import sweep_pending_comment_analysis  # noqa: PLC0415

    started = time.monotonic()
    try:
        report = await asyncio.to_thread(sweep_pending_comment_analysis)
        logger.info(
            "comments.analysis_sweep connections=%d sentiment=%d intent=%d followups=%d "
            "errored=%d duration_s=%.1f",
            report.connections,
            report.sentiment_new,
            report.intent_new,
            report.followups_opened,
            report.errored,
            time.monotonic() - started,
        )
    except Exception:  # noqa: BLE001 — a failed sweep must not stop processing
        logger.exception("comments.analysis_sweep failed")


async def _alta_prefill_pass(runner: AltaPrefillRunner | None) -> None:
    """PB-4: the due Alta prefill jobs. Never raises; one bad job never stops the loop."""
    if runner is None:
        return
    try:
        report = await asyncio.to_thread(runner.run_once)
        if report:
            logger.info("meegle.alta_prefill %s", dict(report))
    except Exception:  # noqa: BLE001 — a failed pass must not stop processing
        logger.exception("meegle.alta_prefill failed")


def _prefill_runner(wid: str) -> AltaPrefillRunner | None:
    from qualify_api.meegle.handlers import production_prefill_runner  # noqa: PLC0415

    return production_prefill_runner(worker_id=wid)


class _Batches(Protocol):
    async def run_once(self, *, limit: int = DEFAULT_BATCH) -> ProcessReport: ...


async def _process_batch(processor: _Batches, *, limit: int) -> None:
    """One batch of recorded changes. Never raises: a failed batch is logged and the next
    pass retries (claimed rows go stale and are reclaimed)."""
    try:
        report = await processor.run_once(limit=limit)
        if report.claimed:
            logger.info(
                "webhooks.batch claimed=%d outcomes=%s lost=%d",
                report.claimed,
                dict(report.outcomes),
                report.lost,
            )
    except Exception:  # noqa: BLE001 — log and keep going
        logger.exception("webhooks.batch failed")


class _Housekeeping:
    """The time-gated work that runs beside the batches (purge, sweeps, Alta
    prefill). Each job keeps its own deadline, so the loop's tick does not change how
    often it runs; every job is due on the first pass, as before m-25017174."""

    def __init__(
        self,
        *,
        queue: WebhookQueue,
        prefill: AltaPrefillRunner | None,
        purge: Callable[[WebhookQueue], None] = _auto_purge,
        sentiment_sweep: Callable[[], Awaitable[None]] = _sentiment_sweep,
        comment_sweep: Callable[[], Awaitable[None]] = _comment_analysis_sweep,
        prefill_pass: Callable[[AltaPrefillRunner | None], Awaitable[None]] = _alta_prefill_pass,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._queue = queue
        self._prefill = prefill
        self._purge = purge
        self._sentiment_sweep = sentiment_sweep
        self._comment_sweep = comment_sweep
        self._prefill_pass = prefill_pass
        self._monotonic = monotonic
        now = monotonic()
        self._next_purge = now
        self._next_sweep = now
        self._next_prefill = now

    async def run_due(self) -> None:
        now = self._monotonic()
        if now >= self._next_purge:
            await asyncio.to_thread(self._purge, self._queue)
            self._next_purge = now + PURGE_EVERY.total_seconds()
        if now >= self._next_sweep:
            await self._sentiment_sweep()
            await self._comment_sweep()
            self._next_sweep = now + SENTIMENT_SWEEP_EVERY.total_seconds()
        if self._prefill is not None and now >= self._next_prefill:
            await self._prefill_pass(self._prefill)
            self._next_prefill = now + PREFILL_EVERY.total_seconds()


async def run_loop(
    processor: _Batches,
    housekeeping: _Housekeeping,
    *,
    interval: int,
    limit: int,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    monotonic: Callable[[], float] = time.monotonic,
    max_passes: int | None = None,
) -> None:
    """The message batch every `interval`; the housekeeping that is due, one run at a time,
    beside it. Its jobs only share Postgres with the batches, as two workers already do."""
    passes = 0
    chores: asyncio.Task[None] | None = None
    chores_since, chores_late = 0.0, False
    try:
        while max_passes is None or passes < max_passes:
            started = monotonic()
            await _process_batch(processor, limit=limit)
            if chores is None or chores.done():
                chores = asyncio.create_task(_run_chores(housekeeping))
                chores_since, chores_late = started, False
            elif not chores_late and started - chores_since > CHORES_LATE.total_seconds():
                chores_late = True  # once per run, not once per tick
                logger.warning(
                    "webhooks.housekeeping still running after %.0f min",
                    (started - chores_since) / 60,
                )
            passes += 1
            await sleep(max(0.0, interval - (monotonic() - started)))
        if chores is not None:
            await chores
    finally:
        if chores is not None:
            chores.cancel()


async def _run_chores(housekeeping: _Housekeeping) -> None:
    """Never raises: nobody awaits this task while the loop runs."""
    try:
        await housekeeping.run_due()
    except Exception:  # noqa: BLE001 — the next pass runs what is due again
        logger.exception("webhooks.housekeeping failed")


async def _run_loop(*, interval: int, limit: int) -> None:
    processor = production_processor(worker_id=worker_id())
    housekeeping = _Housekeeping(queue=WebhookQueue(), prefill=_prefill_runner(worker_id()))
    logger.info(
        "webhooks.worker started interval=%ss limit=%d",
        interval,
        limit,
    )
    await run_loop(processor, housekeeping, interval=interval, limit=limit)


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    requeue = args.requeue_comments or args.requeue_postbacks or args.requeue_deleted
    if args.requeue_deleted and bool(args.account) == bool(args.all_accounts):
        print("--requeue-deleted needs exactly one of --account <ig_account_id> / --all-accounts")
        return 2
    if args.all_accounts and not args.requeue_deleted:
        print("--all-accounts only applies to --requeue-deleted")
        return 2
    if args.execute and not (args.purge or args.purge_account or requeue):
        print("--execute only applies to --purge / --purge-account / --requeue-*")
        return 2
    if args.account and not requeue:
        print("--account only applies to the --requeue-* modes")
        return 2
    if args.interval < MIN_INTERVAL_SECONDS:
        print(f"--interval must be at least {MIN_INTERVAL_SECONDS}")
        return 2
    _load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")

    if args.purge:
        report = WebhookQueue().purge_expired(
            now=datetime.now(UTC), older_than=RETENTION, execute=args.execute
        )
        _report_purge(f"purge older than {RETENTION}", report)
        return 0
    if args.purge_account:
        report = WebhookQueue().purge_by_entry_id(entry_id=args.purge_account, execute=args.execute)
        _report_purge(f"purge account {args.purge_account}", report)
        return 0
    if args.requeue_comments:
        count = WebhookQueue().requeue_unsupported_comments(
            now=datetime.now(UTC), execute=args.execute, entry_id=args.account
        )
        verb = "requeued" if args.execute else "would requeue (dry run)"
        print(f"instagram comments: {verb} events={count}")
        return 0
    if args.requeue_postbacks:
        count = WebhookQueue().requeue_unsupported_postbacks(
            now=datetime.now(UTC), execute=args.execute, entry_id=args.account
        )
        verb = "requeued" if args.execute else "would requeue (dry run)"
        print(f"instagram postbacks: {verb} events={count}")
        return 0
    if args.requeue_deleted:
        count = WebhookQueue().requeue_unsupported_deleted(
            now=datetime.now(UTC), execute=args.execute, entry_id=args.account
        )
        verb = "requeued" if args.execute else "would requeue (dry run)"
        print(f"instagram unsent messages: {verb} events={count}")
        return 0
    if args.once:
        report = asyncio.run(production_processor(worker_id=worker_id()).run_once(limit=args.limit))
        print(f"claimed={report.claimed} outcomes={dict(report.outcomes)} lost={report.lost}")
        asyncio.run(_alta_prefill_pass(_prefill_runner(worker_id())))
        return 0
    try:
        with measure_connections():
            asyncio.run(_run_loop(interval=args.interval, limit=args.limit))
    except KeyboardInterrupt:
        logger.info("webhooks.worker stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
