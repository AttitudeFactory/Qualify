"""What the worker does with a claimed job — the contract a job kind implements (m-24852163).

The worker owns the queue mechanics (claim, slot, lease, `vendor_task_id` written once,
settle, release); a `JobExecutor` owns what a kind of job means for BytePlus and for the
piece. One executor per vendor pool (`byteplus:seedance-2-5`, …), registered in the
worker's composition. The generator's executors arrive with m-24852166 (the generator
enqueues instead of starting threads); until then production registers none and the
queue loop only runs the recoveries.

Every method gets a `JobContext` built from the job row read under
`tenant_session(job.tenant_id)` and opens its OWN short `tenant_session(ctx.tenant_id)`
when it touches the piece (security review §3.3: never a session shared between jobs nor
kept by the worker). The BytePlus key is the platform's (env), never a business
credential.

- `submit` sends the paid task and returns its id. BytePlus busy (429) → raise
  `qualify_creative.adapters.byteplus_ark.VendorBusy`: nothing was created, the worker
  puts the job back for later and it does not count as a failure. A read of our own that
  failed for now → raise `RetryLater`: it counts as an attempt.
- `poll` asks BytePlus by id; it never submits.
- `finish` is idempotent: it stores the result (`succeeded`: download, R2, cost once) or
  fails the piece and gives its creations back (`failed`/`cancelled`/`expired`/`unknown`).
  It may be called again for the same task after a crash.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

#: BytePlus's terminal task states as the adapters read them, plus «no such task».
SUCCEEDED = "succeeded"
#: Ours, not ModelArk's: an executor gave up on a task still running past its deadline
#: (m-24976893, seasonal AI) — the task may still be billed.
QUALIFY_TIMEOUT = "qualify_timeout"
FAILED_STATES = frozenset({"failed", "cancelled", "expired", "unknown", QUALIFY_TIMEOUT})
TERMINAL_STATES = FAILED_STATES | {SUCCEEDED}


class RetryLater(Exception):
    """A passing failure of ours (a storage read): the worker leaves the job claimed, and a
    later claim calls `submit` again, up to the job's attempt limit."""


@dataclass(frozen=True)
class JobContext:
    job_id: UUID
    tenant_id: UUID
    #: None for a seasonal AI video (`kind = seasonal_video`, 0146).
    draft_id: UUID | None
    kind: str
    revision: int
    position: int
    vendor_model: str
    lane: str  # the worker lane (`lanes.NOW` …), aged
    vendor_priority: int  # BytePlus `priority` 0–9 for this lane
    deadline: datetime | None
    claim_token: int = 0
    #: m-24976893: a `seasonal_video` job's subject (read tenant-side with the job).
    seasonal_media_id: UUID | None = None
    attempt: int = 0
    #: the price-table version recorded on the job (the accepted price, m-24976893)
    pricing_version: str | None = None
    #: when BytePlus accepted the task (`creative_jobs.submitted_at`)
    submitted_at: datetime | None = None
    #: m-25017372: a `sticker_character` job's subject (read tenant-side with the job).
    sticker_character_id: UUID | None = None
    #: m-25129385: a `business_character` job's subject (read tenant-side with the job).
    business_character_id: UUID | None = None
    #: m-25042551: a `product_cutout` job's subject (read tenant-side with the job).
    product_cutout_id: UUID | None = None
    #: m-25042555: a `brand_style_round` job's subject (read tenant-side with the job).
    brand_style_round_id: UUID | None = None


@dataclass(frozen=True)
class TaskPoll:
    status: str  # queued | running | succeeded | failed | cancelled | expired | unknown
    next_poll_seconds: float = 5.0

    @property
    def terminal(self) -> bool:
        return self.status in TERMINAL_STATES


class JobExecutor(Protocol):
    def submit(self, job: JobContext) -> str:
        """Send the paid task; return BytePlus's task id. Raise `VendorBusy` on 429."""
        ...

    def poll(self, job: JobContext, vendor_task_id: str) -> TaskPoll: ...

    def finish(self, job: JobContext, vendor_task_id: str | None, status: str) -> str | None:
        """Store the result or fail the piece. `vendor_task_id` is None when the job never
        reached BytePlus (the submit itself failed). Returns why the job failed when the
        task succeeded and its file was lost (m-25419928), else None."""
        ...
