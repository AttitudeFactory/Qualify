"""The persistent reels run (ADR 42 §2.5, §2.8, §4; slice R4, m-24854848).

Closes the two leaks of ADR 42 §1.2: **H5** (the vendor was read before the brief and the
Anthropic key were checked — credits spent, nothing shown) and **H6** (a failed Claude
review saved nothing, so every retry paid the whole read again).

Three doors, and only one of them pays:

- `enqueue_run(tenant, brand, trigger)` — leaves a run in the queue. Idempotent: the
  `UNIQUE (brand_id, trigger, run_date)` of 0117 means the scheduler and a double click
  never make two. `retry=True` puts a `check_failed` / `error` run back in the queue
  («Intentar de nuevo», a later slice: no screen calls it yet); without it a finished
  run is returned as it is.
- `run(tenant, run_id)` — the ONLY thing that pays (ScrapeCreators credits and Claude
  calls); the `reels-worker` (R8) calls it. In order:
  1. claims the run (`queued` → `running`, one more `attempts`); a run another worker
     holds is left alone. The claim's `started_at` is the run's fencing token: progress
     and the final status are written only while the run is still that claim's (R8);
  2. builds the brand brief and finds the Anthropic key **before any paid call** — no
     brief or no key ends the run `check_failed` having called nobody;
  3. per account: page 1 again when older than `PAGE1_TTL` (24 h), the whole 30-day walk
     when older than `FULL_WALK_TTL` (72 h), nothing otherwise. `reel_accounts.
     refresh_lock_until` is taken first, so two businesses that follow the same account
     at once make ONE read — the second waits for the first and then finds it fresh.
     What is read lands in `public_reels` (global, monotonic on `metrics_at`);
  4. transcripts of the candidates that have none (`transcript_at IS NULL`): Instagram's
     paid speech-to-text (up to `reels.MAX_PAID_TRANSCRIPTS`), TikTok's free subtitles.
     Stored on the reel with the timed stretches the same call brought (VE-04b,
     `transcript_segments` + `transcript_reader_version`): a transcript is never paid
     twice — an Instagram one is claimed first (0136 `transcript_lock_until`), so two
     businesses at once pay ONE — its raw answer is kept in `vendor_payloads`, and the
     analysis of step 7 reads its timings from here;
  5. Claude's verdict of every candidate, reused when one exists for the same
     `brief_hash` and `input_hash` (what the model reads, the model, the prompt version
     and the effort), else asked for and stored with `model_id`, `prompt_version`,
     `effort` and `cost_usd`. A failed review ends the run `check_failed` WITHOUT
     deleting anything: the next run pays no list and no transcript again, only the
     review;
  6. the ideas: the `IDEAS_PER_RUN` most viewed reels the check kept, in
     `brand_reel_ideas`; the run ends `ok`;
  7. with the run `ok`, the analysis of each idea (`IdeaAnalyzer`, ADR 44): its cost is
     added to the run and a failure never changes the run's status. The `reels-worker`'s
     production hook copies each idea's cover to R2 first (R12, `reel_covers`): an
     `IdeaSource` carries the cover's URL of this read and the key of a copy already
     made.
- `view(tenant, brand)` — only reads: the latest run (its progress) and the latest `ok`
  run with its ideas. Never calls the vendor nor the model, never writes.

RF-05 (m-25119465, amends R4/R8): the Monday run (`weekly`) reads, after the referentes, the
6 competitors of `reels.brand_competitors` on a client charged with the `competencia`
label — the gate books them under `competitor_reels_*` and the run counts them apart
(`competitor_credits`, `competitor_cost_usd`). Their candidates, transcripts
(`COMPETITOR_PAID_TRANSCRIPTS`) and verdicts are their own; a cap or a failed check on them
never stops the referentes' ideas, which stay the referentes' only. A `competitor_now`
run (the owner's «Ver sus reels ahora», `competitors.read_now`) reads its one account the
same way (`_read_competitor_now`); since RF-07a (ADR 42 amendment of 2026-11-27) it keeps
the reels that fit as ideas and, instead of step 7's analysis, only copies their covers and
videos to R2 (`run(..., keep=...)`, no model call).

RF-14 (m-25129383): the owner's «Buscar reels nuevos» (`manual_search.search_now`) is a
`manual` run — at most one per brand and local day — that reads the same accounts as the
Monday run, the 6 competitors included, and leaves its ideas like it.

A gate refusal (ADR 42 R2: switch off, floor, 402) ends the run `budget_stopped`, with
what was read kept. Anything unexpected ends it `error` (logged), never stuck `running`.

R8 (m-24854855) — the run under the `reels-worker`:
- a stop (SIGTERM on a deploy) is raised into the run as `RunInterrupted`, a
  BaseException that the `except Exception` above lets through: the run goes back to
  `queued` (behind its fence) and the worker stops. A run whose process died outright
  stays `running`; after `STALE_AFTER` the worker puts it back in the queue, and a run
  claimed `MAX_ATTEMPTS` times ends `error` instead;
- the screen calls `mark_opened` (the opening that keeps a brand active, ADR 42 §2.6) and
  `ensure_first_run` (option A, confirmed by the founder on 2026-11-04: a brand that never
  had a run gets this week's queued at once). Neither pays.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Protocol
from uuid import UUID

import httpx
from sqlalchemy.exc import SQLAlchemyError

from qualify_api.claude_tools import Attribution, ModelConfig
from qualify_api.referentes import ai as review_ai
from qualify_api.referentes import brand_brief as brief_builder
from qualify_api.referentes import reel_schedule, reels, reels_ai
from qualify_api.referentes.reel_analysis_types import ReelSource
from qualify_api.referentes.reel_store import (
    ACCOUNT_ERROR,
    ACCOUNT_MISSING,
    ACCOUNT_OK,
    STATUS_BUDGET_STOPPED,
    STATUS_CHECK_FAILED,
    STATUS_ERROR,
    STATUS_OK,
    STATUS_QUEUED,
    STATUS_RUNNING,
    TRANSCRIPT_TIKTOK,
    TRANSCRIPT_VENDOR,
    TRIGGER_COMPETITOR_NOW,
    TRIGGER_MANUAL,
    TRIGGER_OPERATOR_90D,
    TRIGGER_WEEKLY,
    TRIGGERS,
    AccountState,
    Idea,
    KeptAnswer,
    NewIdea,
    NewVerdict,
    PostgresReelRunStore,
    PublicReel,
    ReelRunStore,
    RunRecord,
    StoredVerdict,
    segments_from_json,
)
from qualify_api.vendors import scrapecreators, usage

logger = logging.getLogger(__name__)

#: The run's own provenance (`brand_reel_runs.pipeline_version`). Raise it when what a run
#: reads, keeps or ranks changes.
# reels-run-2 (m-24946121): the reels it keeps are parsed by reel parser 2.
PIPELINE_VERSION = "reels-run-2"
#: The version of the list parser that wrote a `public_reels` row (`parser_version`) —
#: owned by the gate since parser 2 (m-24946121), so this run and the Creators read share one.
REEL_PARSER_VERSION = scrapecreators.REEL_PARSER_VERSION
#: ADR 42 §2.5: page 1 of an account again after 24 h, the whole 30-day walk after 72 h.
PAGE1_TTL = timedelta(hours=24)
FULL_WALK_TTL = timedelta(hours=72)
#: Timeout of one list request (`httpx`, applied per connect/read/write/pool phase).
READ_TIMEOUT_SECONDS = 20.0
#: The least a refresh holds an account (`refresh_lock_until`); a crashed run frees it.
LOCK_SECONDS = 10 * 60
#: How long a reel's transcript claim holds (0136 `public_reels.transcript_lock_until`,
#: VE-04b guard of 2026-11-06): one paid transcript is ONE request whose httpx timeout
#: (`scrapecreators.TRANSCRIPT_TIMEOUT_SECONDS`, 45 s) applies per phase — two phases at
#: worst (`_transcribe`), 90 s — plus the gate's booking and the save; three minutes is
#: twice that. A crashed worker's claim lapses after it and the next run (a week later,
#: or a manual one) may pay the transcript. Same known limit as `lock_seconds`: a
#: response that trickles in longer can outlive the claim and be paid twice — the
#: write-once save still keeps one transcript.
TRANSCRIPT_CLAIM_SECONDS = 3 * 60


def lock_seconds(pages: int) -> int:
    """How long a refresh of `pages` holds its account: an estimated worst case of the
    walk — every page spending its full timeout twice (connect + read, 40 s a page) — plus
    a minute, never less than `LOCK_SECONDS`. The 90-day walk (12 pages) gives 540 s,
    inside the 10 min; a deeper walk grows the lock with it, so another run never takes
    an account whose read is still in flight (and pays it again). Not measured: a normal
    page answers in a few seconds, far under the bound.

    Known limit: httpx's timeout applies per phase (connect, each read, …), not to the
    whole request, so a response that trickles in can outlive the lock. In that rare case
    another run may take the account and pay it a second time. That costs credits but
    breaks nothing: each run releases only its own lock (`lock_until`), and the reel
    upsert keeps the newest metrics."""
    return max(LOCK_SECONDS, int(pages * 2 * READ_TIMEOUT_SECONDS) + 60)


#: How long a run waits for another business's refresh of the same account, and how
#: often it looks. After that it uses what is stored rather than read it twice.
LOCK_WAIT_SECONDS = 5 * 60
LOCK_POLL_SECONDS = 2.0
#: ADR 42 §2.1(a): a run leaves between 6 and 8 ideas.
IDEAS_PER_RUN = 8
#: R8: a run `running` for longer than this was left by a process that died (the
#: worker runs one run at a time and its own runs end or are released on SIGTERM), so
#: the worker puts it back in the queue...
STALE_AFTER = timedelta(minutes=30)
#: ...unless it was already claimed this many times: then it ends `error`, so a run that
#: keeps killing its worker never loops. `enqueue_run(retry=True)` resets the count.
MAX_ATTEMPTS = 3
#: ADR 42 §2.6 / R8: `mark_opened` writes the brand's opening at most this often.
OPENED_EVERY = timedelta(hours=1)
#: Founder, 2026-11-04: a run whose check failed (Claude down, no key, no brief) is queued
#: again by the worker this long after it ended, while it was claimed fewer than
#: `MAX_ATTEMPTS` times; after the third failure it stays `check_failed` until the next
#: Monday. A retry pays only the review: the accounts read and the transcripts paid by the
#: failed attempt are stored, and the brief and the key are checked before any paid call.
CHECK_RETRY_AFTER = timedelta(minutes=15)
#: ...and only while it ended less than this long ago, and only the brand's latest run
#: (R8 re-review, N1): a worker that was down past the retries, or a row older than 0134
#: (whose attempts start at 0), never re-runs an old week's check on today's data.
CHECK_RETRY_WITHIN = timedelta(hours=24)
#: RF-05 (m-25119465): Instagram transcripts the Monday run may pay for its competitors'
#: candidates, on top of `reels.MAX_PAID_TRANSCRIPTS` for the referentes. Worst case of a
#: weekly attempt: 12 × 4 + 40 (referentes) + 6 × 4 + 18 (competitors) = 130 credits,
#: under the business's 150 a day (`usage.DAILY_CAP`).
COMPETITOR_PAID_TRANSCRIPTS = 18
#: RF-05 «Ver sus reels ahora»: the most viewed reels of the one account the check reads,
#: and the Instagram transcripts it may pay — at most 4 + 2 credits and 8 verdicts,
#: ≈ USD 0.01-0.02 per account.
READ_NOW_REVIEWED = 8
READ_NOW_PAID_TRANSCRIPTS = 2


class RunInterrupted(BaseException):
    """Raised into a run by the `reels-worker` when it must stop (SIGTERM on a deploy). A
    BaseException, so `run`'s own `except Exception` lets it through: `run` puts the run
    back in the queue (behind its fence) and re-raises, and the worker stops."""


#: Why a run's check did not run (returned, not stored: the view rebuilds the brief).
CHECK_NO_BRIEF = reels.CHECK_NO_BRIEF
CHECK_UNAVAILABLE = reels.CHECK_UNAVAILABLE


def days_for(trigger: str) -> int:
    """How far back a run of `trigger` reads: the operator's 90 days, else the month."""
    if trigger not in TRIGGERS:
        raise ValueError(f"unknown reels run trigger: {trigger!r}")
    return reels.QUARTER_DAYS if trigger == TRIGGER_OPERATOR_90D else reels.MONTH_DAYS


_store: ReelRunStore | None = None
_store_guard = threading.Lock()


def default_store() -> ReelRunStore:
    global _store
    with _store_guard:
        if _store is None:
            _store = PostgresReelRunStore()
        return _store


def _utc(moment: float) -> datetime:
    return datetime.fromtimestamp(moment, UTC)


# --------------------------------------------------------------------------------------
# enqueue_run
# --------------------------------------------------------------------------------------


def enqueue_run(
    tenant_id: UUID,
    brand_id: UUID,
    trigger: str,
    *,
    run_date: date | None = None,
    retry: bool = False,
    account: tuple[str, str] | None = None,
    store: ReelRunStore | None = None,
    clock: Callable[[], float] = time.time,
) -> RunRecord:
    """The brand's run of `trigger` for `run_date` (today, UTC, by default), queued once.
    Calling it again returns the same run; `retry=True` re-queues it when it ended
    `check_failed` or `error`. `account` (network, handle) names the one competitor a
    `competitor_now` run reads (RF-05) — one such run per account and day. Never calls the
    vendor nor the model."""
    now = _utc(clock())
    if account is not None:
        account = (account[0], _handle(account[1]))
    return (store or default_store()).enqueue(
        tenant_id,
        brand_id,
        trigger=trigger,
        run_date=run_date or now.date(),
        days=days_for(trigger),
        pipeline_version=PIPELINE_VERSION,
        now=now,
        retry=retry,
        account=account,
    )


# --------------------------------------------------------------------------------------
# view
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class RunView:
    """What the screen reads (R7 builds the cards from it)."""

    #: The brand's newest run, whatever its state: progress (`accounts_done /
    #: accounts_total`) while it runs, or how it ended.
    latest: RunRecord | None
    #: The newest run that ended `ok`, and its ideas, best first.
    shown: RunRecord | None
    ideas: list[Idea] = field(default_factory=list)
    #: When the worker queues the newest run again by itself (`next_retry_at`); None when
    #: no retry is scheduled.
    next_retry_at: datetime | None = None
    #: When the newest run, while in flight, last went into the queue (`waiting_since`):
    #: what «Estamos preparando…» counts its minutes from. None when none is in flight.
    waiting_since: datetime | None = None


def next_retry_at(record: RunRecord | None, now: datetime | None = None) -> datetime | None:
    """When the worker will queue `record` again by itself: a `check_failed` run claimed
    fewer than `MAX_ATTEMPTS` times, `CHECK_RETRY_AFTER` after it ended, while it ended
    less than `CHECK_RETRY_WITHIN` (24 h) before `now` — an old week's check is never
    re-run on today's data. A moment already past means «at the worker's next minute».
    None for anything else. The worker retries only the brand's latest run
    (`ReelRunStore.retry_check`): `view()` passes exactly that one."""
    if record is None or record.status != STATUS_CHECK_FAILED or record.finished_at is None:
        return None
    if record.attempts >= MAX_ATTEMPTS:
        return None
    if now is not None and now - record.finished_at >= CHECK_RETRY_WITHIN:
        return None
    return record.finished_at + CHECK_RETRY_AFTER


def waiting_since(record: RunRecord | None) -> datetime | None:
    """When `record`, a run in flight, last went into the queue — what the screen counts
    its «preparing» minutes from. A retry keeps the run's first `queued_at` (its place in
    the queue), so counting from it would say «tardando» the moment a retried check is
    back in line: a run the worker queued again after a failed check counts from the
    moment it could (`finished_at`, which the retry keeps, + `CHECK_RETRY_AFTER`; the
    worker does it at its next minute). Anything else counts from `queued_at`. None for a
    run not in flight."""
    if record is None or record.status not in (STATUS_QUEUED, STATUS_RUNNING):
        return None
    if record.finished_at is not None:  # only a retried check is in flight with one
        return record.finished_at + CHECK_RETRY_AFTER
    return record.queued_at


def view(
    tenant_id: UUID,
    brand_id: UUID,
    *,
    store: ReelRunStore | None = None,
    now: datetime | None = None,
) -> RunView:
    """Only reads the database: never the vendor, never the model, never a write. `now`
    is the caller's clock (the screen passes the one moment it reads everything with):
    when the failed check is retried and whether «Replicar» can work are judged at it."""
    active = store or default_store()
    shown = active.latest_run(tenant_id, brand_id, status=STATUS_OK)
    latest = active.latest_run(tenant_id, brand_id)
    now = now or _utc(time.time())
    ideas = active.ideas(tenant_id, brand_id, shown.id) if shown is not None else []
    ideas = [*ideas, *_account_ideas(active, tenant_id, brand_id, ideas, now)]
    ideas = [replace(i, can_replicate=can_replicate(i, now)) for i in ideas]
    log_lost_copies(tenant_id, brand_id, ideas, now)
    return RunView(
        latest=latest,
        shown=shown,
        ideas=ideas,
        next_retry_at=next_retry_at(latest, now),
        waiting_since=waiting_since(latest),
    )


#: RF-07a (Deivid, 2026-11-27): how long the ideas of a one-account read («Ver sus reels
#: ahora», and the account just followed from «Descubrir cuentas nuevas») stay on screen
#: after the shown run's — a week, the weekly run's own rhythm.
ACCOUNT_IDEAS_DAYS = 7


def _account_ideas(
    store: ReelRunStore,
    tenant_id: UUID,
    brand_id: UUID,
    shown: Sequence[Idea],
    now: datetime,
) -> list[Idea]:
    """The ideas of the brand's `ok` one-account reads of the last `ACCOUNT_IDEAS_DAYS`,
    newest read first, after the shown run's (whose reels they never repeat), ranked on
    from there. Reads only."""
    seen = {(i.reel.network, i.reel.reel_id) for i in shown}
    out: list[Idea] = []
    reads = store.competitor_runs(
        tenant_id, brand_id, finished_after=now - timedelta(days=ACCOUNT_IDEAS_DAYS)
    )
    for record in reads:  # newest first
        if record.status != STATUS_OK:
            continue
        for idea in store.ideas(tenant_id, brand_id, record.id):
            key = (idea.reel.network, idea.reel.reel_id)
            if key in seen:
                continue
            seen.add(key)
            out.append(replace(idea, rank=len(shown) + len(out) + 1))
    return out


def fresh_video_url(reel: PublicReel, now: datetime) -> str:
    """The reel's CDN video link while it is still usable — on the network's CDN, read
    under 20 h ago and not past the expiry the CDN signed (VE-04a's `url_is_stale`, the
    rule the download itself applies) — else "". What «Replicar» and the card's own
    player (m-25205412) fall back to when no copy is stored in R2."""
    url, read_at = reel.video_url, reel.video_url_at
    if not url or read_at is None:
        return ""
    # imported on use: they pull httpx and the video fitter, which the screen rarely needs
    from qualify_api.referentes.reel_analysis_source import url_is_stale  # noqa: PLC0415
    from qualify_api.referentes.reel_reference import source_allowed  # noqa: PLC0415

    if source_allowed(reel.network, url) and not url_is_stale(url, read_at, now):
        return url
    return ""


def can_replicate(idea: Idea, now: datetime) -> bool:
    """«Replicar con mi marca» can work for `idea` now (R8): the shared analysis stored its
    source in R2 (not purged yet), or the vendor's CDN URL is still usable
    (`fresh_video_url`)."""
    if idea.source_available:
        return True
    return bool(fresh_video_url(idea.reel, now))


#: m-25205412: an idea whose video was never stored in R2 loses «Hacer uno parecido» once
#: its CDN link is 20 h old. Logged once per reel per process (`log_lost_copies`), so the
#: case is seen in production without a line on every screen read.
_LOST_LOGGED: set[tuple[str, str]] = set()
_LOST_LOGGED_MAX = 5000
_lost_guard = threading.Lock()


def log_lost_copies(
    tenant_id: UUID, brand_id: UUID, ideas: Sequence[Idea], now: datetime
) -> list[Idea]:
    """Log (`reels.idea.no_source`, a warning) every idea shown without a copy of its
    video in R2 whose CDN link already expired: «Hacer uno parecido» disappeared for it
    and never comes back. Mostly case 1 of m-25205412 (the download did not happen within
    20 h — CDN expired, over 80 MiB, a network error); an idea whose copy was purged at
    30 days (case 2) reads the same here, and `link_age_h` tells them apart (over 720 h).
    A `--tenant` worker never downloads, so locally every idea logs once past 20 h. Once
    per reel per process; returns the ideas it logged now. Never raises."""
    lost = [
        i
        for i in ideas
        if not i.source_available and not i.can_replicate and i.reel.video_url_at is not None
    ]
    logged: list[Idea] = []
    try:
        with _lost_guard:
            for idea in lost:
                key = (idea.reel.network, idea.reel.reel_id)
                if key in _LOST_LOGGED:
                    continue
                if len(_LOST_LOGGED) >= _LOST_LOGGED_MAX:
                    _LOST_LOGGED.clear()
                _LOST_LOGGED.add(key)
                logged.append(idea)
        for idea in logged:
            read_at = idea.reel.video_url_at
            hours = (now - read_at).total_seconds() / 3600 if read_at else -1.0
            logger.warning(
                "reels.idea.no_source tenant_id=%s brand_id=%s network=%s reel_id=%s "
                "link_age_h=%.1f",
                tenant_id,
                brand_id,
                idea.reel.network,
                idea.reel.reel_id,
                hours,
            )
    except Exception:  # noqa: BLE001 — a log line must never cost the owner the screen
        logger.debug("reels: lost copies not logged", exc_info=True)
    return logged


# --------------------------------------------------------------------------------------
# what the screen tells the worker (R8): the opening, and option A's first run
# --------------------------------------------------------------------------------------


def mark_opened(tenant_id: UUID, brand_id: UUID, *, store: ReelRunStore | None = None) -> None:
    """The owner opened «Ideas para tus reels» for this brand: record it in
    `brand_reel_activity` — the signal of the 14-day rule (ADR 42 §2.6), without which the
    brand gets no weekly run. Only forward, at most one write per `OPENED_EVERY` (an
    hour). Never raises: a failure is logged and the screen goes on."""
    try:
        (store or default_store()).mark_opened(
            tenant_id, brand_id, now=_utc(time.time()), every=OPENED_EVERY
        )
    except Exception:  # noqa: BLE001 — the screen must open whatever happens here
        logger.exception("reels: the opening of brand %s was not recorded", brand_id)


def ready_for_runs(tenant_id: UUID, brand_id: UUID) -> bool:
    """The brand has what any run needs before it can find an idea: a brief (it ran its
    referentes search) and at least one account to read. Read through `tenant_session`;
    never calls the vendor nor the model. `ensure_first_run` and the weekly scheduler both
    ask it, so a brand opened before its setup gets no empty Monday run that would then
    stop its first run from ever being queued (review of R8, 2026-11-04)."""
    if brief_builder.brand_brief(tenant_id, brand_id) is None:
        return False
    return bool(reels.brand_referentes(tenant_id, brand_id))


def ensure_first_run(tenant_id: UUID, brand_id: UUID, *, store: ReelRunStore | None = None) -> bool:
    """Option A of R8, confirmed by the founder on 2026-11-04: a brand that never had a
    run gets this week's weekly run queued as soon as its owner opens the screen, instead
    of an empty screen until Monday. Self-contained: dropping it is dropping its one call
    in the screen.

    Only when the brand has NO run at all, HAS a brief and HAS accounts to read — all
    checked here, on the server. The run is the week's own weekly run (`run_date` = this
    week's Monday in the tenant's timezone, the same UNIQUE row the Monday scheduler
    would enqueue, so Monday adds nothing). True when it queued it. Never pays (the
    worker runs it) and never raises (a failure is logged, False)."""
    active = store or default_store()
    try:
        if active.latest_run(tenant_id, brand_id) is not None:
            return False
        if not ready_for_runs(tenant_id, brand_id):
            return False
        moment = time.time()
        run_date = reel_schedule.weekly_run_date(_utc(moment), active.timezone(tenant_id))
        enqueue_run(
            tenant_id,
            brand_id,
            TRIGGER_WEEKLY,
            run_date=run_date,
            store=active,
            clock=lambda: moment,
        )
    except Exception:  # noqa: BLE001 — the screen must open whatever happens here
        logger.exception("reels: the first run of brand %s was not queued", brand_id)
        return False
    return True


# --------------------------------------------------------------------------------------
# run
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class IdeaSource(ReelSource):
    """One idea as the run hands it on: VE-04a's `ReelSource` — what the analysis reads,
    no metrics, no verdict, no handle (V12 of the backend handoff); its `video_url_at` says
    when the link was read — plus its cover (R12, m-24854859): the signed CDN URL of the
    cover as stored (untrusted, never logged) and the key of the R2 copy when one exists.
    The analysis' contract (`ReelSource`) is unchanged: it receives these as sources."""

    cover_url: str = ""
    cover_r2_key: str | None = None


class IdeaAnalyzer(Protocol):
    """ADR 44: called once the run is `ok`, with the business that triggered it, to
    analyze its ideas. The implementation is
    `reel_analysis_worker.analyze_run_ideas` (VE-04a m-24921056); the `reels-worker` (R8)
    passes it as `run(..., analyze=analyze_run_ideas)`. Returns what it cost, in USD."""

    def __call__(
        self, tenant_id: UUID, brand_id: UUID, run_id: UUID, sources: Sequence[IdeaSource]
    ) -> Decimal: ...


@dataclass
class RunOutcome:
    run_id: UUID
    status: str
    #: False when the run was not `queued` (another worker has it, or it already ended).
    ran: bool = True
    #: `CHECK_NO_BRIEF` / `CHECK_UNAVAILABLE` when the check could not run.
    check: str = ""
    accounts_read: int = 0
    accounts_failed: list[str] = field(default_factory=list)
    credits: int = 0
    transcripts_paid: int = 0
    verdicts_new: int = 0
    verdicts_reused: int = 0
    ideas: int = 0
    cost_usd: Decimal = Decimal("0")
    #: RF-05: the `competencia` accounts read, and the part of `credits` / `cost_usd`
    #: spent on them (all of it for a `competitor_now` run).
    competitors_read: int = 0
    competitor_credits: int = 0
    competitor_cost_usd: Decimal = Decimal("0")
    #: False when the run was no longer this claim's when it ended (the worker recovered
    #: it meanwhile): its status was not written and its ideas not analyzed.
    recorded: bool = True
    #: The gate's refusal that stopped a paid read of this run (`below_floor`,
    #: `tenant_daily_cap`, ...), or "" when none did. A refused list read ends the run
    #: `budget_stopped`; a refused transcript only stops the transcripts.
    stopped: str = ""


FetchFn = reels.FetchFn
TranscribeFn = reels.TranscribeFn
ReviewFn = reels.ReviewFn
BriefFn = Callable[[UUID, UUID], review_ai.BrandBrief | None]


def _hash(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, default=list).encode()
    ).hexdigest()


def brief_hash(brief: review_ai.BrandBrief) -> str:
    """What changes when the brand's brief changes: a new hash → a new verdict."""
    return _hash(asdict(brief))


def input_hash(item: reels_ai.ReelToReview, config: ModelConfig) -> str:
    """Everything the model reads about the reel (not its caller id), plus the model, the
    prompt version and the effort: a verdict is redone only when one of them changes."""
    data = asdict(item)
    data.pop("id")
    return _hash(
        {
            "reel": data,
            "model": config.model_id,
            "effort": config.effort,
            "prompt": reels_ai.REVIEW_PROMPT_VERSION,
        }
    )


def _api_key(api_key: str | None) -> str | None:
    return api_key or reels._env_key()


class _Blocked(Exception):
    """The gate refused a paid list read: the run stops `budget_stopped`."""


@dataclass
class _Context:
    tenant_id: UUID
    brand_id: UUID
    run_id: UUID
    days: int
    now: datetime
    store: ReelRunStore
    clock: Callable[[], float]
    sleep: Callable[[float], None]
    #: The claim's `started_at`: the fencing token of every write on the run.
    claimed_at: datetime
    #: Who pays this run's reads (R5): the business it runs for, held to its caps — the
    #: operator's 90-day read too (founder decision 2026-11-04, «incluir todo»).
    charge: usage.UsageCharge | None = None
    credits: int = 0
    #: RF-05: what the run is (its trigger) and, for `competitor_now`, the one account.
    trigger: str = TRIGGER_WEEKLY
    account: tuple[str, str] | None = None
    #: The part of `credits` read for `competencia` accounts (RF-05).
    competitor_credits: int = 0
    #: The gate's refusal reason, when one stopped a paid read.
    stopped: str = ""
    #: reel key → the TikTok subtitles URL of this run's read (not stored: it expires).
    caption_urls: dict[str, str] = field(default_factory=dict)
    #: The reels the run kept as ideas, best first (what the analysis reads).
    idea_reels: list[dict[str, Any]] = field(default_factory=list)


def _refresh_need(state: AccountState | None, days: int, now: datetime) -> str | None:
    """`"full"`, `"page1"` or None: what this account needs read for a run of `days`."""
    if (
        state is None
        or state.full_walk_at is None
        or state.covered_days < days
        or now - state.full_walk_at >= FULL_WALK_TTL
    ):
        return "full"
    if state.page1_at is None or now - state.page1_at >= PAGE1_TTL:
        return "page1"
    return None


def _handle(handle: str) -> str:
    return handle.strip().lstrip("@").lower()


def _public_reel(reel: dict[str, Any], now: datetime) -> PublicReel:
    seconds = reel.get("seconds")
    return PublicReel(
        network=reel["network"],
        reel_id=str(reel["id"]),
        handle=_handle(str(reel["handle"])),
        taken_at=_utc(float(reel["takenAt"])),
        metrics_at=now,
        parser_version=REEL_PARSER_VERSION,
        caption=str(reel.get("caption") or ""),
        duration_s=float(seconds) if isinstance(seconds, (int, float)) else None,
        sound=str(reel.get("sound") or ""),
        views=reel.get("views"),
        likes=reel.get("likes"),
        comments=reel.get("comments"),
        saves=reel.get("saves"),
        shares=reel.get("shares"),
        video_url=str(reel.get("video") or "") or None,
        video_url_at=now if reel.get("video") else None,
        # R12 (0141): the cover's signed URL, kept like the video's (it dies in ~4 days on
        # Instagram, ~1 on TikTok) so the run can copy an idea's cover to R2
        cover_url=str(reel.get("cover") or "") or None,
        cover_url_at=now if reel.get("cover") else None,
        # parser 2 (design §15.1: 0117 created these and nobody filled them). The raw page
        # is still not kept on this path (`fetch_reels` drops it): `source_payload_id`
        # stays NULL here until the run moves to `fetch_reel_pages` (ADR 42 epic).
        is_paid_partnership=reel.get("paidPartnership") is True,
        coauthors=tuple(reel["coauthors"]) if isinstance(reel.get("coauthors"), list) else None,
        sound_id=str(reel["soundId"]) if reel.get("soundId") else None,
        sound_is_original=reel.get("soundIsOriginal")
        if isinstance(reel.get("soundIsOriginal"), bool)
        else None,
        counts_hidden=reel.get("countsHidden") is True,
    )


def _reel_dict(reel: PublicReel, ref: reels.Referente | None, caption_url: str) -> dict[str, Any]:
    """A stored reel in the shape the pipeline's helpers read (`reels._candidates`,
    `reels.transcribe_one`)."""
    if reel.network == "instagram":
        url = f"https://www.instagram.com/reel/{reel.reel_id}/"
    else:
        url = f"https://www.tiktok.com/@{reel.handle}/video/{reel.reel_id}"
    return {
        "id": reel.reel_id,
        "network": reel.network,
        "handle": reel.handle,
        "url": url,
        "caption": reel.caption,
        "takenAt": reel.taken_at.timestamp(),
        "views": reel.views,
        "likes": reel.likes,
        "comments": reel.comments,
        "shares": reel.shares,
        "saves": reel.saves,
        "seconds": round(reel.duration_s) if reel.duration_s is not None else None,
        "sound": reel.sound,
        "video": reel.video_url or "",
        "videoAt": reel.video_url_at.timestamp() if reel.video_url_at else None,
        # R12: the cover's URL and the key of its R2 copy, for the ideas' hook
        "cover": reel.cover_url or "",
        "coverKey": reel.cover_r2_key or "",
        "captionUrl": caption_url,
        "transcript": reel.transcript or "",
        "transcriptKnown": reel.transcript_at is not None,
        # VE-04b: the timed stretches stored with it, as plain `{start, end, text}`
        # (None = none read with timings): the reel dicts stay JSON-serializable
        "transcriptSegments": _segment_dicts(reel.transcript_segments),
        "accountKind": ref.kind if ref else "",
        "accountNote": ref.note if ref else "",
    }


def _counting_client(ctx: _Context, timeout: float, *, competitor: bool = False) -> httpx.Client:
    """An HTTP client that counts every answer of the vendor's API — the credits of this
    run (a cached answer is counted too: the vendor does not say which were free) — bound
    to the business that pays them (R5): the transcripts fan out to worker threads, which
    a context variable would not reach.

    `competitor` (RF-05): the reads of `competencia` accounts — counted apart too
    (`competitor_credits`) and charged with the label, so the gate books them under the
    competitor features of `vendor_usage_events`, inside the same caps."""
    lock = threading.Lock()

    def count(response: httpx.Response) -> None:
        if scrapecreators.is_vendor_host(response.request.url.host) and response.is_success:
            with lock:
                ctx.credits += 1
                if competitor:
                    ctx.competitor_credits += 1

    charge = ctx.charge
    if competitor and charge is not None:
        charge = replace(charge, account_label=usage.LABEL_COMPETITOR)
    return usage.bind(httpx.Client(timeout=timeout, event_hooks={"response": [count]}), charge)


def _refresh_account(
    ctx: _Context, ref: reels.Referente, fetch: FetchFn, client: httpx.Client
) -> bool:
    """Read the account if it needs it, holding its refresh lock. True when it is
    readable (fresh, read now, or read meanwhile by another run); False when it failed.
    Raises `_Blocked` when the gate refused."""
    network, handle = ref.network, _handle(ref.handle)
    waited = 0.0
    while True:
        now = _utc(ctx.clock())
        state = ctx.store.account(ctx.tenant_id, network, handle)
        need = _refresh_need(state, ctx.days, now)
        if need is None:
            return True
        pages = 1 if need == "page1" else reels.reel_pages(ctx.days)
        until = now + timedelta(seconds=lock_seconds(pages))
        if ctx.store.try_lock_account(ctx.tenant_id, network, handle, now=now, until=until):
            # re-check under the lock: another business's refresh may have finished
            # between the check above and taking the lock — then nothing is read again
            state = ctx.store.account(ctx.tenant_id, network, handle)
            need = _refresh_need(state, ctx.days, now)
            if need is None:
                ctx.store.release_account(ctx.tenant_id, network, handle, lock_until=until)
                return True
            break
        if waited >= LOCK_WAIT_SECONDS:
            # another run has held it too long: use what is stored, never read it twice
            logger.warning("reels of %s/%s: refresh lock held, using stored", network, handle)
            return state is not None and state.full_walk_at is not None
        ctx.sleep(LOCK_POLL_SECONDS)
        waited += LOCK_POLL_SECONDS
    before = ctx.credits
    status, http_status = ACCOUNT_ERROR, None
    read: list[dict[str, Any]] | None = None
    # a refusal or a stop (R8) says nothing about the account: its status is kept
    kept = False
    try:
        read = fetch(
            network,
            handle,
            since=ctx.now.timestamp() - ctx.days * 24 * 3600,
            client=client,
            max_pages=1 if need == "page1" else reels.reel_pages(ctx.days),
        )
        status = ACCOUNT_OK
    except scrapecreators.ScrapeCreatorsBlocked as exc:
        kept = True
        ctx.stopped = exc.reason
        logger.warning("reels of %s/%s refused by the gate: %s", network, handle, exc.reason)
        raise _Blocked(exc.reason) from exc
    except RunInterrupted:
        kept = True
        raise
    except scrapecreators.ScrapeCreatorsError as exc:
        http_status = exc.status_code
        status = ACCOUNT_MISSING if http_status == 404 else ACCOUNT_ERROR
        logger.warning("reels of %s/%s unreadable: %s", network, handle, exc)
    except ValueError as exc:
        logger.warning("reels of %s/%s unreadable: %s", network, handle, exc)
    finally:
        # always release the lock; a refused or crashed read keeps the account's status
        stamp = _utc(ctx.clock())
        rows = [_public_reel(r, stamp) for r in read or []]
        if rows:
            ctx.store.upsert_reels(ctx.tenant_id, rows)
        for reel in read or []:
            if reel.get("captionUrl"):
                ctx.caption_urls[f"{reel['network']}:{reel['id']}"] = str(reel["captionUrl"])
        ctx.store.finish_account(
            ctx.tenant_id,
            network,
            handle,
            now=stamp,
            status=(state.status if state else ACCOUNT_OK) if kept else status,
            http_status=(state.last_http_status if state else None) if kept else http_status,
            page1=read is not None,
            full_walk_days=ctx.days if read is not None and need == "full" else None,
            newest_taken_at=max((r.taken_at for r in rows), default=None),
            credits=ctx.credits - before,
            lock_until=until,
        )
    return read is not None


def _pool_map(workers: int, call: Callable[[Any], Any], items: Sequence[Any]) -> list[Any]:
    """`call` over `items` on a thread pool, results in order. A `RunInterrupted` raised
    into the waiting thread (the worker's SIGTERM) cancels the calls not started yet and
    does NOT wait for the ones in flight: `run` puts the run back in the queue at once,
    and each call in flight stores what it paid for when its answer arrives, inside the
    stop's grace period. Any other failure waits for them, as `with ThreadPoolExecutor`
    does."""
    pool = ThreadPoolExecutor(max_workers=workers)
    try:
        results = list(pool.map(call, items))
    except RunInterrupted:
        pool.shutdown(wait=False, cancel_futures=True)
        raise
    except BaseException:
        pool.shutdown(wait=True)
        raise
    pool.shutdown(wait=True)
    return results


def _segment_dicts(segments: Sequence[Any] | None) -> list[dict[str, Any]] | None:
    """Timed stretches (`TranscriptSegment` or the vendor's `Segment`) as the plain
    `{start, end, text}` dicts the reel dicts carry — the shape `public_reels.
    transcript_segments` stores and `reel_store.segments_from_json` reads back. None stays
    None (no timed reader)."""
    if segments is None:
        return None
    return [{"start": s.start_s, "end": s.end_s, "text": s.text} for s in segments]


def _timed_segments(transcript: scrapecreators.Transcript) -> list[dict[str, Any]] | None:
    """VE-04b: `transcript`'s timed stretches, verbatim (a stretch of music heard as "ah"
    stays "ah": never turned into a script); None when no timed reader made it (a plain
    string from an untimed fetcher), so nothing claims timings it never read."""
    if not transcript.source:
        return None
    return _segment_dicts(transcript.segments)


def _kept(transcript: scrapecreators.Transcript) -> KeptAnswer | None:
    """The vendor answer a transcript was parsed from, to keep (0136); None for TikTok's
    free subtitles."""
    raw = transcript.raw
    if raw is None:
        return None
    return KeptAnswer(path=raw.path, params=raw.params, body=raw.body, credits=raw.credits)


def _transcribe(
    ctx: _Context,
    ranked: Sequence[dict[str, Any]],
    fetch: TranscribeFn,
    *,
    cap: int | None = None,
    competitor: bool = False,
) -> int:
    """Transcribe the candidates that never were, store each one, return how many
    Instagram ones were paid. Only the `cap` (`reels.MAX_PAID_TRANSCRIPTS`; RF-05 passes
    its own for competitors, whose calls are then booked under the competitor feature)
    most viewed Instagram
    candidates are eligible, transcribed or not — so a retry (Claude down) never reaches
    further down the ranking and pays nothing already-eligible again. A failed one is left
    unknown (a later run retries); a gate refusal stops the paid ones and the review goes
    on with what is known.

    Each transcript is stored as soon as it arrives. On a stop (R8) the ones in flight
    finish — at most two 45 s phases — and are stored before the run goes back to the
    queue: they share this run's HTTP client, so they are waited for, inside the 120 s
    `stop_grace_period`.

    VE-04b guard (0136): `public_reels` is shared by every business, so an Instagram
    transcript is CLAIMED before it is paid (`store.claim_transcript`, held
    `TRANSCRIPT_CLAIM_SECONDS`). A reel another business is transcribing right now is not
    paid here and does not count as paid (it still took its eligible slot); once every
    call of this run is done, its transcript is read back from the store if the other
    business has written it meanwhile — else a later run reads it. A failed call releases
    the claim, so a later run retries; a paid answer whose save fails keeps it until it
    lapses (a retry never pays it again at once); a claim that cannot be read (database
    error) skips the reel. TikTok's subtitles are free and are not claimed."""
    todo: list[dict[str, Any]] = []
    instagram = 0
    for reel in ranked:
        if reel["network"] == "instagram":
            if instagram >= (reels.MAX_PAID_TRANSCRIPTS if cap is None else cap):
                continue
            instagram += 1
        if reel["transcriptKnown"]:
            continue
        if reel["network"] == "tiktok" and not reel.get("captionUrl"):
            continue  # a TikTok without subtitles of this read has nothing to fetch
        todo.append(reel)
    if not todo:
        return 0
    blocked = threading.Event()
    elsewhere: list[dict[str, Any]] = []  # claimed by another business right now

    def one(reel: dict[str, Any]) -> bool:
        if blocked.is_set():
            return False
        claim: datetime | None = None
        if reel["network"] == "instagram":
            now = _utc(ctx.clock())
            claim = now + timedelta(seconds=TRANSCRIPT_CLAIM_SECONDS)
            try:
                taken = ctx.store.claim_transcript(
                    ctx.tenant_id, reel["network"], reel["id"], now=now, until=claim
                )
            except SQLAlchemyError:
                # the claim could not be read: never pay without it; this reel stays
                # unknown (a later run retries) and the rest of the step goes on
                logger.warning(
                    "transcript claim of %s:%s failed, skipped",
                    reel["network"],
                    reel["id"],
                    exc_info=True,
                )
                return False
            if not taken:
                elsewhere.append(reel)
                return False  # another business pays it (or already has): not paid here
        answered = False
        try:
            try:
                transcript = reels.as_transcript(fetch(reel, client))
            except scrapecreators.ScrapeCreatorsBlocked as exc:
                blocked.set()
                ctx.stopped = exc.reason
                logger.warning("reel transcripts refused by the gate: %s", exc.reason)
                return False
            except (scrapecreators.ScrapeCreatorsError, httpx.HTTPError) as exc:
                logger.info("transcript of %s:%s unavailable: %s", reel["network"], reel["id"], exc)
                return False
            # Paid: from here on the claim is never released. If the save below fails,
            # it lapses after TRANSCRIPT_CLAIM_SECONDS, so no retry pays it again at once.
            answered = True
            text, segments = transcript.text, _timed_segments(transcript)
            reel["transcript"] = text
            reel["transcriptKnown"] = True
            reel["transcriptSegments"] = segments
            ctx.store.save_transcript(
                ctx.tenant_id,
                reel["network"],
                reel["id"],
                text=text,
                source=TRANSCRIPT_VENDOR if reel["network"] == "instagram" else TRANSCRIPT_TIKTOK,
                now=_utc(ctx.clock()),
                segments=segments_from_json(segments),
                reader_version=None
                if segments is None
                else scrapecreators.TRANSCRIPT_READER_VERSION,
                raw=_kept(transcript),
            )
            return True
        finally:
            if claim is not None and not answered:
                _release_transcript(ctx, reel, claim)

    with _counting_client(
        ctx, scrapecreators.TRANSCRIPT_TIMEOUT_SECONDS, competitor=competitor
    ) as client:
        with ThreadPoolExecutor(max_workers=reels._TRANSCRIPT_WORKERS) as pool:
            done = list(pool.map(one, todo))
    _read_back(ctx, elsewhere)
    return sum(ok for ok, r in zip(done, todo, strict=True) if r["network"] == "instagram")


def _release_transcript(ctx: _Context, reel: dict[str, Any], claim: datetime) -> None:
    """Free this run's claim after a failed call (a later run retries). A failure here is
    logged: the claim then lapses by itself after `TRANSCRIPT_CLAIM_SECONDS`."""
    try:
        ctx.store.release_transcript(ctx.tenant_id, reel["network"], reel["id"], lock_until=claim)
    except Exception:  # noqa: BLE001 - the claim lapses by itself
        logger.warning(
            "transcript claim of %s:%s not released", reel["network"], reel["id"], exc_info=True
        )


def _read_back(ctx: _Context, reels_: Sequence[dict[str, Any]]) -> None:
    """The transcripts another business was paying while this run skipped them: those
    already written are taken from the store (free); the rest stay unknown until a later
    run reads them."""
    if not reels_:
        return
    stored = ctx.store.stored_transcripts(ctx.tenant_id, [(r["network"], r["id"]) for r in reels_])
    for reel in reels_:
        got = stored.get((reel["network"], reel["id"]))
        if got is None:
            continue
        reel["transcript"] = got.transcript or ""
        reel["transcriptKnown"] = True
        reel["transcriptSegments"] = _segment_dicts(got.transcript_segments)


def _to_review(reel: dict[str, Any]) -> reels_ai.ReelToReview:
    return reels_ai.ReelToReview(
        id=f"{reel['network']}:{reel['id']}",
        network=reel["network"],
        handle=reel["handle"],
        caption=str(reel.get("caption") or ""),
        sound=str(reel.get("sound") or ""),
        transcript=str(reel.get("transcript") or ""),
        account_kind=str(reel.get("accountKind") or ""),
        account_note=str(reel.get("accountNote") or ""),
    )


class _CheckFailed(Exception):
    """Every call of the check failed: `cause` is for the log only (`check_failure_cause`)."""

    def __init__(self, cause: str, cost: Decimal) -> None:
        super().__init__(cause)
        self.cause = cause
        self.cost = cost


def _check(
    ctx: _Context,
    brief: review_ai.BrandBrief,
    b_hash: str,
    ranked: Sequence[dict[str, Any]],
    *,
    api_key: str,
    review: ReviewFn,
    config: ModelConfig,
    outcome: RunOutcome,
) -> tuple[dict[str, StoredVerdict], Decimal]:
    """reel key → its verdict, stored ones reused. Raises `_CheckFailed` when every call
    failed and nothing was judged before (the run then ends `check_failed`).

    Each batch's verdicts are stored as soon as Claude answers it (R8): an answer is paid
    when it arrives, so a stop later in the run — or one that lands while other batches
    are still in flight — never loses it, and the next attempt reuses it."""
    items = {f"{r['network']}:{r['id']}": _to_review(r) for r in ranked}
    hashes = {key: input_hash(item, config) for key, item in items.items()}
    stored = ctx.store.verdicts(
        ctx.tenant_id, ctx.brand_id, brief_hash=b_hash, reel_ids=[r["id"] for r in ranked]
    )
    known: dict[str, StoredVerdict] = {}
    missing: list[reels_ai.ReelToReview] = []
    for key, item in items.items():
        verdict = stored.get((item.network, key.split(":", 1)[1], hashes[key]))
        if verdict is None:
            missing.append(item)
        else:
            known[key] = verdict
    outcome.verdicts_reused += len(known)
    if not missing:
        return known, Decimal("0")
    size = reels._REVIEW_BATCH
    batches = [missing[i : i + size] for i in range(0, len(missing), size)]
    failures: list[BaseException] = []
    lock = threading.Lock()
    fresh: dict[tuple[str, str, str], StoredVerdict] = {}
    paid: list[Decimal] = []

    def one(batch: list[reels_ai.ReelToReview]) -> bool:
        try:
            answers, stats = review(
                brief,
                batch,
                api_key=api_key,
                config=config,
                # m-24955649: the review is booked to the business that runs it
                attribution=Attribution(
                    tenant_id=ctx.tenant_id, brand_id=ctx.brand_id, feature=reels_ai.FEATURE
                ),
            )
        except Exception as exc:  # noqa: BLE001 — a model call; the batch stays unchecked
            failures.append(exc)
            logger.warning(
                "reel rubro check failed for %d reels: %s",
                len(batch),
                reels.check_failure_cause(exc),
                exc_info=exc,
            )
            return False
        by_id = {item.id: item for item in batch}
        answered = [a for a in answers if a.id in by_id]
        cost = Decimal(str(getattr(stats, "cost_usd", 0.0) or 0.0))
        each = (cost / len(answered)).quantize(Decimal("0.000001")) if answered else cost
        model_id = str(getattr(stats, "model_id", "") or config.model_id)
        verdicts = [
            NewVerdict(
                network=by_id[a.id].network,
                reel_id=a.id.split(":", 1)[1],
                brief_hash=b_hash,
                input_hash=hashes[a.id],
                fits=a.fits,
                model_id=model_id,
                prompt_version=reels_ai.REVIEW_PROMPT_VERSION,
                affinity=a.affinity,
                format=a.format,
                hook=a.hook,
                reason=a.reason,
                effort=config.effort,
                cost_usd=each,
            )
            for a in answered
        ]
        saved = ctx.store.save_verdicts(ctx.tenant_id, ctx.brand_id, verdicts) if verdicts else {}
        with lock:
            fresh.update(saved)
            paid.extend(v.cost_usd for v in verdicts)
        return True

    answered = _pool_map(min(len(batches), 4), one, batches)
    cost = sum(paid, Decimal("0"))
    if not any(answered) and not known:
        last = failures[-1] if failures else None
        cause = reels.check_failure_cause(last) if last else "the model gave no answer"
        raise _CheckFailed(cause, cost)
    outcome.verdicts_new += len(fresh)
    for verdict in fresh.values():
        known[f"{verdict.network}:{verdict.reel_id}"] = verdict
    return known, cost


def _window_days(taken_at: float, now: float, days: int) -> int:
    """The narrowest window (7, 30, 90 days) of the run the reel falls in."""
    for span in sorted(reels.WINDOW_DAYS.values()):
        if span <= days and taken_at >= now - span * 24 * 3600:
            return span
    return days


def _ideas(
    ctx: _Context, ranked: Sequence[dict[str, Any]], verdicts: dict[str, StoredVerdict]
) -> list[tuple[NewIdea, dict[str, Any]]]:
    kept = [r for r in ranked if (v := verdicts.get(f"{r['network']}:{r['id']}")) and v.fits]
    now = ctx.now.timestamp()
    return [
        (
            NewIdea(
                network=r["network"],
                reel_id=r["id"],
                rank=n,
                window_days=_window_days(r["takenAt"], now, ctx.days),
                verdict_id=verdicts[f"{r['network']}:{r['id']}"].id,
            ),
            r,
        )
        for n, r in enumerate(kept[:IDEAS_PER_RUN], 1)
    ]


def run(
    tenant_id: UUID,
    run_id: UUID,
    *,
    store: ReelRunStore | None = None,
    repository: Any = None,
    brief: BriefFn | None = None,
    api_key: str | None = None,
    fetch: FetchFn = scrapecreators.fetch_reels,
    transcribe_fetch: TranscribeFn = reels.transcribe_one,
    review: ReviewFn = reels_ai.review_reels,
    config: ModelConfig | None = None,
    analyze: IdeaAnalyzer | None = None,
    keep: IdeaAnalyzer | None = None,
    clock: Callable[[], float] = time.time,
    sleep: Callable[[float], None] = time.sleep,
) -> RunOutcome:
    """Run one queued run (see the module docstring). The only door that pays.

    `analyze` is step 7 of an `ok` run with ideas; `keep` is its part a one-account read
    (`competitor_now`, RF-07a) gets instead: the ideas' covers and videos copied to R2,
    with no model call, so «Hacer uno parecido» still works once the CDN link expires.

    `RunInterrupted` raised into it (the worker's SIGTERM) puts the run back in the queue
    and is re-raised."""
    active = store or default_store()
    claimed = active.claim(tenant_id, run_id, now=_utc(clock()))
    if claimed is None:
        record = active.get_run(tenant_id, run_id)
        if record is None:
            raise LookupError(f"no reels run {run_id} for this tenant")
        return RunOutcome(run_id=run_id, status=record.status, ran=False)
    if claimed.started_at is None:  # the claim always sets it; the fence needs it
        raise RuntimeError(f"reels run {run_id} was claimed without a start time")
    claimed_at = claimed.started_at
    outcome = RunOutcome(run_id=run_id, status=STATUS_RUNNING)
    ctx = _Context(
        tenant_id=tenant_id,
        brand_id=claimed.brand_id,
        run_id=run_id,
        days=claimed.days,
        now=_utc(clock()),
        store=active,
        clock=clock,
        sleep=sleep,
        claimed_at=claimed_at,
        charge=usage.UsageCharge(tenant_id, claimed.brand_id),
        trigger=claimed.trigger,
        account=(claimed.account_network, claimed.account_handle)
        if claimed.account_network and claimed.account_handle
        else None,
    )
    b_hash: str | None = None
    try:
        try:
            status, b_hash = _run_claimed(
                ctx,
                outcome,
                repository=repository,
                brief=brief,
                api_key=api_key,
                fetch=fetch,
                transcribe_fetch=transcribe_fetch,
                review=review,
                config=config or ModelConfig(reels_ai.REVIEW_MODEL, reels_ai.REVIEW_EFFORT),
            )
        except Exception:
            logger.exception("reels run %s failed", run_id)
            status = STATUS_ERROR
        outcome.status = status
        outcome.credits = ctx.credits
        outcome.competitor_credits = ctx.competitor_credits
        outcome.stopped = ctx.stopped
        outcome.recorded = active.finish(
            tenant_id,
            run_id,
            status=status,
            now=_utc(clock()),
            credits=ctx.credits,
            cost_usd=outcome.cost_usd,
            brief_hash=b_hash,
            started_at=claimed_at,
            competitor_credits=ctx.competitor_credits,
            competitor_cost_usd=outcome.competitor_cost_usd,
        )
    except RunInterrupted:
        if active.release(tenant_id, run_id, started_at=claimed_at):
            logger.warning("reels run %s interrupted: back in the queue", run_id)
        raise
    if not outcome.recorded:
        logger.warning(
            "reels run %s ended %s after it was recovered from this worker: not recorded",
            run_id,
            status,
        )
    elif status == STATUS_OK and outcome.ideas:
        # RF-07a: a one-account read never runs the analysis; it only keeps its ideas'
        # videos in R2 (`keep`), like step 7 does for a weekly run's
        step = keep if ctx.trigger == TRIGGER_COMPETITOR_NOW else analyze
        if step is not None:
            _analyze(ctx, step, outcome)
    logger.info(
        "reels run %s: %s (accounts %d read, %d credits, %d transcripts paid, "
        "%d verdicts new / %d reused, %d ideas; competitors %d read, %d credits)",
        run_id,
        status,
        outcome.accounts_read,
        outcome.credits,
        outcome.transcripts_paid,
        outcome.verdicts_new,
        outcome.verdicts_reused,
        outcome.ideas,
        outcome.competitors_read,
        outcome.competitor_credits,
    )
    return outcome


def _run_claimed(
    ctx: _Context,
    outcome: RunOutcome,
    *,
    repository: Any,
    brief: BriefFn | None,
    api_key: str | None,
    fetch: FetchFn,
    transcribe_fetch: TranscribeFn,
    review: ReviewFn,
    config: ModelConfig,
) -> tuple[str, str | None]:
    """Steps 2-6 of `run`; returns `(status, brief_hash)`."""
    # 2. the brief and the key, BEFORE anything is paid (H5)
    build = brief or (
        lambda tenant, brand: brief_builder.brand_brief(tenant, brand, repository=repository)
    )
    brand = build(ctx.tenant_id, ctx.brand_id)
    if brand is None:
        outcome.check = CHECK_NO_BRIEF
        logger.info("reels run %s: no brief, nothing read", ctx.run_id)
        return STATUS_CHECK_FAILED, None
    b_hash = brief_hash(brand)
    key = _api_key(api_key)
    if key is None:
        outcome.check = CHECK_UNAVAILABLE
        logger.warning("reels run %s: no Anthropic key configured, nothing read", ctx.run_id)
        return STATUS_CHECK_FAILED, b_hash

    if ctx.trigger == TRIGGER_COMPETITOR_NOW:
        return _read_competitor_now(
            ctx,
            outcome,
            brand,
            b_hash,
            api_key=key,
            repository=repository,
            fetch=fetch,
            transcribe_fetch=transcribe_fetch,
            review=review,
            config=config,
        )

    # 3. the accounts, each refreshed at most once across every business — the referentes
    # first, then (RF-05) the competitors the owner picked — on the Monday run and on the
    # owner's «Buscar reels nuevos» (RF-14), which reads the same accounts
    referentes = reels.brand_referentes(ctx.tenant_id, ctx.brand_id, repository=repository)
    competitors = (
        reels.brand_competitors(ctx.tenant_id, ctx.brand_id, repository=repository)
        if ctx.trigger in (TRIGGER_WEEKLY, TRIGGER_MANUAL)
        else []
    )
    total = len(referentes) + len(competitors)
    ctx.store.progress(
        ctx.tenant_id,
        ctx.run_id,
        accounts_total=total,
        accounts_done=0,
        started_at=ctx.claimed_at,
    )
    readable: list[reels.Referente] = []
    try:
        with _counting_client(ctx, READ_TIMEOUT_SECONDS) as client:
            for done, ref in enumerate(referentes, 1):
                if _refresh_account(ctx, ref, fetch, client):
                    readable.append(ref)
                else:
                    outcome.accounts_failed.append(f"@{ref.handle}")
                ctx.store.progress(
                    ctx.tenant_id,
                    ctx.run_id,
                    accounts_total=total,
                    accounts_done=done,
                    started_at=ctx.claimed_at,
                )
    except _Blocked:
        return STATUS_BUDGET_STOPPED, b_hash
    outcome.accounts_read = len(readable)

    # the candidates, from what is STORED (this read and every earlier one)
    ranked = _ranked(ctx, referentes)

    # 4. what they say — stored, never paid twice. The referentes' transcripts are paid
    # BEFORE any competitor is read (RF-05): with little room left in the day, the
    # competitors never take the credits the ideas need
    if ranked:
        outcome.transcripts_paid = _transcribe(ctx, ranked, transcribe_fetch)
    if competitors:
        _read_competitors(ctx, outcome, competitors, fetch, done=len(referentes), total=total)
    ranked_rivals = _ranked(ctx, competitors)
    if ranked_rivals:
        outcome.transcripts_paid += _transcribe(
            ctx,
            ranked_rivals,
            transcribe_fetch,
            cap=COMPETITOR_PAID_TRANSCRIPTS,
            competitor=True,
        )

    # 5. the check — stored verdicts reused; a failure keeps everything read
    verdicts: dict[str, StoredVerdict] = {}
    if ranked:
        try:
            verdicts, cost = _check(
                ctx,
                brand,
                b_hash,
                ranked,
                api_key=key,
                review=review,
                config=config,
                outcome=outcome,
            )
        except _CheckFailed as exc:
            outcome.check = CHECK_UNAVAILABLE
            outcome.cost_usd += exc.cost
            logger.warning("reels run %s: check unavailable: %s", ctx.run_id, exc.cause)
            return STATUS_CHECK_FAILED, b_hash
        outcome.cost_usd += cost
    if ranked_rivals:
        # the competitors' verdicts feed «Más reels revisados» (RF-01), never the ideas: a
        # failure here is logged and the referentes' ideas still land
        try:
            _, rival_cost = _check(
                ctx,
                brand,
                b_hash,
                ranked_rivals,
                api_key=key,
                review=review,
                config=config,
                outcome=outcome,
            )
        except _CheckFailed as exc:
            rival_cost = exc.cost
            logger.warning(
                "reels run %s: competitors' check unavailable: %s", ctx.run_id, exc.cause
            )
        outcome.cost_usd += rival_cost
        outcome.competitor_cost_usd += rival_cost

    # 6. the ideas of the weekly / manual run — of the referentes only (R11; one-account
    # reads keep their own ideas since the ADR 42 amendment of 2026-11-27)
    ideas = _ideas(ctx, ranked, verdicts)
    if not ctx.store.save_ideas(
        ctx.tenant_id,
        ctx.brand_id,
        ctx.run_id,
        [i for i, _ in ideas],
        started_at=ctx.claimed_at,
    ):
        # the run was recovered from this worker meanwhile: its `finish` is fenced out too
        logger.warning("reels run %s: no longer this worker's, its ideas not saved", ctx.run_id)
        return STATUS_OK, b_hash
    outcome.ideas = len(ideas)
    ctx.idea_reels = [r for _, r in ideas]
    return STATUS_OK, b_hash


def _stored_dicts(ctx: _Context, accounts: Sequence[reels.Referente]) -> list[dict[str, Any]]:
    """The stored reels of `accounts` in the run's span, as the pipeline's reel dicts."""
    by_account = {(ref.network, _handle(ref.handle)): ref for ref in accounts}
    if not by_account:
        return []
    stored = ctx.store.reels_of(
        ctx.tenant_id,
        list(by_account),
        since=ctx.now - timedelta(days=ctx.days),
    )
    return [
        _reel_dict(
            r,
            by_account.get((r.network, r.handle)),
            ctx.caption_urls.get(f"{r.network}:{r.reel_id}", ""),
        )
        for r in stored
    ]


def _ranked(ctx: _Context, accounts: Sequence[reels.Referente]) -> list[dict[str, Any]]:
    """The candidates of `accounts` for the check, most viewed first: each window's top
    plus every account's own top in the widest (`reels._candidates`), from what is STORED
    (this read and every earlier one). The referentes and the competitors are ranked
    apart, so the competitors never take a referente's place among the candidates."""
    reel_dicts = _stored_dicts(ctx, accounts)
    if not reel_dicts:
        return []
    moment = ctx.now.timestamp()
    windows = {
        name: moment - span * 24 * 3600
        for name, span in reels.WINDOW_DAYS.items()
        if span <= ctx.days
    }
    widest = moment - ctx.days * 24 * 3600
    candidates = {
        f"{r['network']}:{r['id']}": r
        for since in windows.values()
        for r in reels._candidates(reel_dicts, since, per_account=since == widest)
    }
    return sorted(candidates.values(), key=reels._views_rank, reverse=True)


def _read_competitors(
    ctx: _Context,
    outcome: RunOutcome,
    competitors: Sequence[reels.Referente],
    fetch: FetchFn,
    *,
    done: int,
    total: int,
) -> None:
    """RF-05: read the Monday run's competitors after the referentes, on a client whose
    every credit is booked under the competitor features and counted apart. A gate refusal
    (a cap the referentes already neared) stops the competitors only: the run goes on with
    what is stored, so the referentes' ideas never pay for them."""
    try:
        with _counting_client(ctx, READ_TIMEOUT_SECONDS, competitor=True) as client:
            for step, ref in enumerate(competitors, done + 1):
                if _refresh_account(ctx, ref, fetch, client):
                    outcome.competitors_read += 1
                else:
                    outcome.accounts_failed.append(f"@{ref.handle}")
                ctx.store.progress(
                    ctx.tenant_id,
                    ctx.run_id,
                    accounts_total=total,
                    accounts_done=step,
                    started_at=ctx.claimed_at,
                )
    except _Blocked as exc:
        logger.warning("reels run %s: competitors not read, gate refused: %s", ctx.run_id, exc)


def _read_competitor_now(
    ctx: _Context,
    outcome: RunOutcome,
    brand: review_ai.BrandBrief,
    b_hash: str,
    *,
    api_key: str,
    repository: Any,
    fetch: FetchFn,
    transcribe_fetch: TranscribeFn,
    review: ReviewFn,
    config: ModelConfig,
) -> tuple[str, str | None]:
    """RF-05 «Ver sus reels ahora»: steps 3-6 for the ONE account the run names — a
    competitor, or (RF-07a, Deivid 2026-11-27) an account that inspires the brand: its
    reels (page 1 / the 30-day walk only when not fresh: an account read in the last
    24 h / 72 h, by this business or another, costs nothing), up to
    `READ_NOW_PAID_TRANSCRIPTS` Instagram transcripts, Claude's verdict of its
    `READ_NOW_REVIEWED` most viewed (stored ones reused). The verdicts that fit the
    product become the read's ideas (`_ideas`, the strict product filter) — shown with
    «Hacer uno parecido» for `ACCOUNT_IDEAS_DAYS` (`view`); no analysis is run for them
    (its cost stays on the owner's press). A competitor's credits and dollars are the
    competitors'; an inspiring account's, the referentes'."""
    if ctx.account is None:
        raise RuntimeError(f"competitor read {ctx.run_id} names no account")
    network, handle = ctx.account
    rivals = {
        (a.network, a.handle): a
        for a in reels.competitor_accounts(ctx.tenant_id, ctx.brand_id, repository=repository)
    }
    rival = rivals.get((network, handle))
    competitor = rival is not None
    if rival is not None:
        ref = reels.Referente(network=network, handle=handle, kind=rival.kind, note=rival.note)
    else:
        inspiring = {
            (r.network, _handle(r.handle)): r
            for r in reels.brand_referentes(ctx.tenant_id, ctx.brand_id, repository=repository)
        }
        repo = repository or reels.default_repository()
        labelled = any(
            (label.network, label.handle) == (network, handle) and label.label == "referente"
            for label in repo.labels(tenant_id=ctx.tenant_id, brand_id=ctx.brand_id)
        )
        if not labelled:
            logger.info("account read %s: the account is no longer followed", ctx.run_id)
            return STATUS_OK, b_hash
        # past `reels.MAX_REFERENTES` (the account just followed) it is read all the same
        ref = inspiring.get((network, handle)) or reels.Referente(
            network=network, handle=handle, kind="", note=""
        )
    ctx.store.progress(
        ctx.tenant_id, ctx.run_id, accounts_total=1, accounts_done=0, started_at=ctx.claimed_at
    )
    try:
        with _counting_client(ctx, READ_TIMEOUT_SECONDS, competitor=competitor) as client:
            if _refresh_account(ctx, ref, fetch, client):
                if competitor:
                    outcome.competitors_read = 1
                else:
                    outcome.accounts_read = 1
            else:
                outcome.accounts_failed.append(f"@{handle}")
    except _Blocked:
        return STATUS_BUDGET_STOPPED, b_hash
    ctx.store.progress(
        ctx.tenant_id, ctx.run_id, accounts_total=1, accounts_done=1, started_at=ctx.claimed_at
    )
    widest = ctx.now.timestamp() - ctx.days * 24 * 3600
    ranked = reels._top(_stored_dicts(ctx, [ref]), widest, READ_NOW_REVIEWED)
    if not ranked:
        return STATUS_OK, b_hash
    outcome.transcripts_paid = _transcribe(
        ctx, ranked, transcribe_fetch, cap=READ_NOW_PAID_TRANSCRIPTS, competitor=competitor
    )
    try:
        verdicts, cost = _check(
            ctx,
            brand,
            b_hash,
            ranked,
            api_key=api_key,
            review=review,
            config=config,
            outcome=outcome,
        )
    except _CheckFailed as exc:
        outcome.check = CHECK_UNAVAILABLE
        outcome.cost_usd += exc.cost
        if competitor:
            outcome.competitor_cost_usd += exc.cost
        logger.warning("competitor read %s: check unavailable: %s", ctx.run_id, exc.cause)
        return STATUS_CHECK_FAILED, b_hash
    outcome.cost_usd += cost
    if competitor:
        outcome.competitor_cost_usd += cost
    # RF-07a: what fits the product becomes this read's ideas, as a weekly run's do
    ideas = _ideas(ctx, ranked, verdicts)
    if ideas and not ctx.store.save_ideas(
        ctx.tenant_id,
        ctx.brand_id,
        ctx.run_id,
        [i for i, _ in ideas],
        started_at=ctx.claimed_at,
    ):
        logger.warning("account read %s: no longer this worker's, its ideas not saved", ctx.run_id)
        return STATUS_OK, b_hash
    outcome.ideas = len(ideas)
    ctx.idea_reels = [r for _, r in ideas]
    return STATUS_OK, b_hash


def _analyze(ctx: _Context, analyze: IdeaAnalyzer, outcome: RunOutcome) -> None:
    """Step 7 (ADR 44): analyze the ideas of an `ok` run; add its cost; a failure is
    logged and never changes the run's status."""
    sources = [
        IdeaSource(
            network=r["network"],
            post_id=r["id"],
            post_url=r["url"],
            video_url=r.get("video") or "",
            caption=r.get("caption") or "",
            transcript=r.get("transcript") or "",
            # VE-04b: the stretches the listing's own transcript call brought, read back
            # from `public_reels` — no vendor call here (ADR 42 R14)
            transcript_segments=segments_from_json(r.get("transcriptSegments")) or (),
            video_url_at=_utc(float(r["videoAt"])) if r.get("videoAt") else None,
            cover_url=r.get("cover") or "",
            cover_r2_key=r.get("coverKey") or None,
        )
        for r in ctx.idea_reels
    ]
    try:
        cost = Decimal(analyze(ctx.tenant_id, ctx.brand_id, ctx.run_id, sources) or 0)
    except Exception:
        logger.exception("reels run %s: the analysis of its ideas failed", ctx.run_id)
        return
    if cost > 0:
        ctx.store.add_cost(ctx.tenant_id, ctx.run_id, cost)
        outcome.cost_usd += cost


__all__ = [
    "CHECK_NO_BRIEF",
    "CHECK_UNAVAILABLE",
    "FULL_WALK_TTL",
    "CHECK_RETRY_AFTER",
    "CHECK_RETRY_WITHIN",
    "ACCOUNT_IDEAS_DAYS",
    "IDEAS_PER_RUN",
    "MAX_ATTEMPTS",
    "OPENED_EVERY",
    "PAGE1_TTL",
    "PIPELINE_VERSION",
    "STALE_AFTER",
    "IdeaAnalyzer",
    "IdeaSource",
    "RunInterrupted",
    "RunOutcome",
    "RunView",
    "brief_hash",
    "can_replicate",
    "fresh_video_url",
    "log_lost_copies",
    "days_for",
    "default_store",
    "enqueue_run",
    "ensure_first_run",
    "input_hash",
    "mark_opened",
    "next_retry_at",
    "ready_for_runs",
    "run",
    "view",
    "waiting_since",
]
