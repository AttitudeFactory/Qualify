"""The queue steps of a free design and its money: every paid call is made once, one in each pass.

**One call, or the drawing of one page, per pass.** After a call its answer AND its cost are saved
in one transaction and the pass ends (`FreeWait`), and so it does after a drawing: the worker's
queue serves other pieces in between and a restart finds everything made so far. Without a queue
(tests, the bench) the steps live in memory and nothing pauses.

**What a call may cost is held before it goes.** Its worst case is written in the step; the answer
replaces it with the real cost.

- The service says no (429, 5xx): nothing was billed. Tried again in later passes, three in all.
- **Nobody knows** (no reply, a connection cut, or a process that died with the call out): it may
  have been billed, and the vendor has no way to ask. The whole hold counts as spent, the call is
  never sent again and the piece goes on with what it already has. That amount is told apart
  (`unconfirmed`): it is of the piece's cap, never of the business's reported cost.

**The render service does not answer, or is busy with others** (`wait_for_render`): the piece waits
on a clock of its own that starts at the first failure of THIS drawing, so two short outages far
apart never add up. After `OUTAGE_WINDOW` it is `RenderGone`: the last good drawing, or today's
piece, which then has its own clock.

The steps are fixed and negative (-400…-499, and -500…-659 for that clock), so they never move the
router's numbering.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from qualify_api.claude_tools import BudgetExhausted, CallStats, ClaudeToolError
from qualify_api.creative import pipeline
from qualify_api.creative.image_pipeline.compose_run import (
    OUTAGE_BACKOFF,
    OUTAGE_WINDOW,
    RenderWait,
)
from qualify_api.creative.image_pipeline.free_prompt import MAX_REVIEWS
from qualify_api.creative.queue_dispatch import CheckpointError

logger = logging.getLogger(__name__)

DECISION_STEP = -400
EXAMPLE_STEP = -401
#: how many times each call may be sent when the service refuses it
DESIGN_TRIES, CHECK_TRIES = 3, 2
#: between two of them
RETRY_AFTER = timedelta(seconds=30)
_REFUSED = frozenset({429, 500, 502, 503, 529})


def design_step(round_: int, attempt: int) -> int:
    return -(410 + 20 * round_ + attempt)


def claims_step(round_: int, attempt: int) -> int:
    return -(410 + 20 * round_ + 5 + attempt)


def draw_step(round_: int, attempt: int) -> int:
    return -(410 + 20 * round_ + 10 + attempt)


def wait_step(round_: int, attempt: int, bucket: int) -> int:
    """Bucket 0 keeps when this drawing first found no service; the others, that it was tried in
    that `OUTAGE_BACKOFF` since."""
    return -(500 + 40 * round_ + 20 * attempt + bucket)


class FreeWait(RenderWait):
    """The pass ends here and the piece goes on in the next one: not a failure."""


class RenderGone(Exception):
    """The render service did not draw this page in all the time there is to wait for it."""


class CallStopped(Exception):
    """This call will not have an answer. `code`: `refused`, `rejected`, `unknown` or `failed`."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}")
        self.code, self.detail = code, detail


class NotSent(Exception):
    """What goes before a call (counting its tokens) had no answer: nothing was sent nor billed."""


@dataclass(frozen=True)
class Answer:
    """What a paid call returned: `value` is saved as it is, with the tokens it billed."""

    value: Mapping[str, Any]
    stats: CallStats
    usd: Decimal


def stats_json(stats: CallStats) -> dict[str, Any]:
    return {
        "model_id": stats.model_id,
        "input_tokens": stats.input_tokens,
        "output_tokens": stats.output_tokens,
        "cache_read_tokens": stats.cache_read_tokens,
        "cache_creation_tokens": stats.cache_creation_tokens,
    }


@dataclass
class Steps:
    """The steps of one piece, over the queue or in memory, and what they have cost."""

    clock: Callable[[], datetime]
    #: called with the tokens of a call made in THIS pass
    book: Callable[[Mapping[str, Any]], None]
    run: pipeline.Preparation | None = None
    store: Any = None
    memory: dict[int, dict[str, Any]] = field(default_factory=dict)
    spent: Decimal = Decimal(0)
    unconfirmed: Decimal = Decimal(0)
    #: one entry per call, for the piece's provenance
    calls: list[dict[str, Any]] = field(default_factory=list)

    def load(self, step: int) -> Mapping[str, Any] | None:
        if self.run is None:
            return self.memory.get(step)
        return self.store.load_step(self.run, step)

    def save(self, step: int, request: Mapping[str, Any]) -> Mapping[str, Any]:
        if self.run is None:
            row = {"request": dict(request), "result": None, "error": None}
            return self.memory.setdefault(step, row)
        return self.store.save_step(self.run, step, request, None)

    def done(self, step: int, result: Mapping[str, Any]) -> Mapping[str, Any]:
        if self.run is None:
            self.memory[step]["result"] = dict(result)
        else:
            identity = {**self.run.params(), "s": step}
            self.store.complete_step(
                self.run.tenant_id, identity=identity, result=result, run=self.run
            )
        return result

    def pause(self, why: str) -> None:
        """Ends this pass, when there is a queue to come back from."""
        if self.run is not None:
            raise FreeWait(why)

    # -- the render service -------------------------------------------------------------------

    def before_render(self, round_: int, attempt: int) -> None:
        """While the service is down it is tried once in each `OUTAGE_BACKOFF`."""
        first = self.load(wait_step(round_, attempt, 0))
        if first is None:
            return
        waited = self._waited(first)
        bucket = waited // OUTAGE_BACKOFF
        if waited < OUTAGE_WINDOW and self.load(wait_step(round_, attempt, bucket)) is not None:
            self.pause("free design: the render service is not drawing now")

    def wait_for_render(self, round_: int, attempt: int, why: str) -> None:
        """Ends the pass, to try the same drawing later. Raises `RenderGone` when that is enough
        waiting, or when there is no queue to come back from."""
        if self.run is None:
            raise RenderGone(why)
        now = {"at": self.clock().isoformat()}
        waited = self._waited(self.save(wait_step(round_, attempt, 0), now))
        if waited >= OUTAGE_WINDOW:
            raise RenderGone(why)
        self.save(wait_step(round_, attempt, waited // OUTAGE_BACKOFF), now)
        logger.info("free design: waiting for the render service (%s)", why)
        self.pause(f"free design: no drawing yet ({why})")

    def _waited(self, first: Mapping[str, Any]) -> timedelta:
        since = self.clock() - datetime.fromisoformat(str(first["request"]["at"]))
        return max(timedelta(0), since)

    # -- a paid call --------------------------------------------------------------------------

    def paid(
        self,
        steps: Iterator[int],
        what: Mapping[str, Any],
        hold: Callable[[], tuple[Decimal, Mapping[str, Any]]],
        call: Callable[[Mapping[str, Any]], Answer],
    ) -> tuple[Mapping[str, Any], Mapping[str, Any]]:
        """(what was asked, its answer), sent at most once for each of `steps`. `hold`: the worst
        it can cost and what else goes in the request; it raises when the money left is not
        enough, and `NotSent` when it could not tell. `call` receives the saved request. Raises
        `CallStopped`."""
        last = CallStopped("refused")
        for step in steps:
            row = self.load(step)
            if row is None or (row["result"] is None and row["error"] is None):
                result, request = self._send(step, row, what, hold, call)
                self._count(step, request, result)
                self.pause(f"free design: step {step} is saved")
            elif row["result"] is None:  # the process died with the call out
                request = row["request"]
                result = self.done(step, {"status": "unknown", "detail": "no answer was saved"})
                self._count(step, request, result)
            else:
                request, result = row["request"], row["result"]
                self._count(step, request, result)
            if result["status"] == "answered":
                return request, result["value"]
            last = CallStopped(str(result["status"]), str(result.get("detail") or ""))
            if last.code == "refused":
                self._rest(result)
            elif last.code != "failed":
                break  # it may have been billed, or would be rejected again
        raise last

    def _send(
        self,
        step: int,
        row: Mapping[str, Any] | None,
        what: Mapping[str, Any],
        hold: Callable[[], tuple[Decimal, Mapping[str, Any]]],
        call: Callable[[Mapping[str, Any]], Answer],
    ) -> tuple[Mapping[str, Any], Mapping[str, Any]]:
        if row is None:
            try:
                usd, more = hold()
            except NotSent as exc:
                row = self.save(step, {**what, "hold_usd": "0"})
                return self.done(step, self._refused(str(exc))), row["request"]
            row = self.save(step, {**what, **more, "hold_usd": str(usd)})
        request = row["request"]
        if self.run is not None:
            pipeline.refuse_if_stopping(self.run)
            self.store.intent(self.run, step)
        try:
            answer = call(request)
            result: Mapping[str, Any] = {
                "status": "answered",
                "value": dict(answer.value),
                "usage": stats_json(answer.stats),
                "usd": str(answer.usd),
            }
        except CheckpointError:
            raise
        except Exception as exc:  # noqa: BLE001 - what it cost is told apart below
            result = self._failure(exc)
        # tokens and answer in one transaction; dying right before it leaves the intent
        self.done(step, result)
        if usage := result.get("usage"):
            self.book(usage)
        return result, request

    def _failure(self, exc: Exception) -> dict[str, Any]:
        """Never the message: it may quote the request."""
        said, status = type(exc).__name__, _status(exc)
        logger.warning("free design: a call failed: %s %s", said, status or "")
        if isinstance(exc, ClaudeToolError):
            stats = exc.stats
            paid = stats is not None and stats.input_tokens + stats.output_tokens > 0
            if paid:  # it answered, and its answer is of no use
                usage = stats_json(stats)
                return {
                    "status": "failed",
                    "detail": said,
                    "usage": usage,
                    "usd": str(stats.cost_usd),
                }
            if isinstance(exc, BudgetExhausted):  # it would cost more than it may: not sent
                return {"status": "rejected", "detail": said}
            cause = exc.__cause__
            status = _status(cause) if cause is not None else None
        if status in _REFUSED:
            return self._refused(f"{said} {status}")
        if status is not None and 400 <= status < 500 and status != 408:
            return {"status": "rejected", "detail": f"{said} {status}"}
        return {"status": "unknown", "detail": said}

    def _refused(self, detail: str) -> dict[str, Any]:
        return {"status": "refused", "detail": detail, "at": self.clock().isoformat()}

    def _rest(self, result: Mapping[str, Any]) -> None:
        """After a refusal the piece waits a little, letting others through."""
        at = result.get("at")
        if at and self.clock() < datetime.fromisoformat(str(at)) + RETRY_AFTER:
            self.pause("free design: the model does not take calls now")

    def _count(self, step: int, request: Mapping[str, Any], result: Mapping[str, Any]) -> None:
        unknown = result["status"] == "unknown"
        usd = Decimal(str(request["hold_usd"] if unknown else result.get("usd") or 0))
        self.spent += usd
        self.unconfirmed += usd if unknown else 0
        self.calls.append(
            {
                "step": step,
                **{k: v for k, v in request.items() if k != "hold_usd"},
                "status": result["status"],
                "usd": str(usd),
                "usage": result.get("usage"),
            }
        )


def _status(exc: BaseException) -> int | None:
    status = getattr(exc, "status_code", None)
    return status if isinstance(status, int) else None


# -- what earlier passes paid -------------------------------------------------------------------


def _paid_steps(load: Callable[[int], Mapping[str, Any] | None]) -> Iterator[Mapping[str, Any]]:
    """Every saved paid step of a piece, stopping where nothing more can follow."""
    if row := load(EXAMPLE_STEP):
        yield row
    for round_ in range(1 + MAX_REVIEWS):
        first = None
        for step_of, tries in ((design_step, DESIGN_TRIES), (claims_step, CHECK_TRIES)):
            for attempt in range(tries):
                row = load(step_of(round_, attempt))
                if row is None:
                    break
                first = first or row
                yield row
        if first is None:
            return


def saved_calls(
    run: pipeline.Preparation, store: Any
) -> tuple[Mapping[str, Any] | None, list[Mapping[str, Any]]]:
    """The decision of a free design, and the tokens that its earlier passes billed."""
    decision = store.load_step(run, DECISION_STEP)
    if decision is None:
        return None, []
    rows = _paid_steps(lambda step: store.load_step(run, step))
    return decision, [u for row in rows if (u := (row["result"] or {}).get("usage"))]


__all__ = [
    "CHECK_TRIES",
    "DECISION_STEP",
    "DESIGN_TRIES",
    "EXAMPLE_STEP",
    "Answer",
    "CallStopped",
    "FreeWait",
    "NotSent",
    "RenderGone",
    "Steps",
    "claims_step",
    "design_step",
    "draw_step",
    "saved_calls",
    "stats_json",
    "wait_step",
]
