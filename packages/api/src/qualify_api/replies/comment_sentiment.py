"""Claude Haiku 5.5 as the sentiment model of comments and mentions (m-24854496): the
provider behind `sentiment.provider`'s seam, over the triage classifier of this package.

Off unless `QUALIFY_SENTIMENT_PROVIDER=haiku`, and it never pays without a daily cap
(`QUALIFY_SENTIMENT_MAX_USD_PER_DAY`, US$ per business). Comments and mentions share that cap:
both book under `SENTIMENT_FEATURE`.

What each outcome does to the pass:

- The day's cap has no room: the business waits (`SentimentPaused`), no text loses a try.
- Claude is out for everyone (`_is_outage`: no connection, 401/403/429/5xx, no credit): no
  call leaves this process for `_PAUSE_SECONDS`, and no text loses a try.
- The call got no answer because of what it carried (400/413/422), or timed out: only this
  business waits, and its texts lose HALF a try, written on the call's ledger row. Fewer
  texts go together each time (25, 5, 1), so the one that breaks the call ends up alone,
  behind the rest, and is not sent again after `2 * MAX_ATTEMPTS` calls. Two businesses in a
  row timing out, with no answer in between, is an outage.
- The ledger cannot be read or written: nothing is paid, and only this business waits.
- Claude answered, and the answer is no use for some texts (refused, cut, malformed, without
  confidence): the call was paid, so those texts lose a whole try.
  `sentiment.provider.MAX_ATTEMPTS` tries and they are not sent again under this prompt.

A timeout keeps its worst cost reserved, so the daily cap also bounds those repeats. Not
covered: a text that made Claude answer 5xx every time would read as an outage.
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, Final
from uuid import UUID, uuid4

from qualify_api.claude_tools import (
    Attribution,
    BudgetExhausted,
    CappedMessages,
    DailyCapReached,
    MissingAPIKey,
    api_key_from_env,
    daily_spend,
    default_client,
    not_billed,
)
from qualify_api.replies.triage import ClaudeCommentTriager, Sentiment, Triage
from qualify_api.sentiment.provider import (
    SentimentLabel,
    SentimentPaused,
    configure_sentiment_provider,
)
from qualify_api.sentiment.versions import HAIKU_PROMPT_VERSION

if TYPE_CHECKING:
    from qualify_api.consumption.daily_cap import DailySpend

logger = logging.getLogger("qualify_api.replies.comment_sentiment")

PROVIDER_ENV: Final = "QUALIFY_SENTIMENT_PROVIDER"
CAP_ENV: Final = "QUALIFY_SENTIMENT_MAX_USD_PER_DAY"
PROVIDER_HAIKU: Final = "haiku"
PROVIDER_OFF: Final = "off"
SENTIMENT_FEATURE: Final = "comment-sentiment"

#: A batch of 25 answers in a few seconds; longer than this is an outage.
_TIMEOUT_SECONDS: Final = 45.0
_PAUSE_SECONDS: Final = 300.0
#: Calls without an answer that cost a text one try.
_LOST_PER_TRY: Final = 2
_LABELS: Final = {Sentiment.POS: "POS", Sentiment.NEU: "NEU", Sentiment.NEG: "NEG"}


class _Pause:
    """Who must wait after a call without an answer: one business, or all of them (shared by
    every business of the process)."""

    def __init__(self, monotonic: Callable[[], float] = time.monotonic) -> None:
        self._monotonic = monotonic
        #: business, or `None` for all -> when it may call again.
        self._until: dict[UUID | None, float] = {}
        self._timed_out: UUID | None = None
        self._lock = threading.Lock()

    def start(self, tenant_id: UUID | None = None) -> None:
        with self._lock:
            self._until[tenant_id] = self._monotonic() + _PAUSE_SECONDS

    def timed_out(self, tenant_id: UUID) -> bool:
        """Whether another business was the last to time out, with no answer since."""
        with self._lock:
            before, self._timed_out = self._timed_out, tenant_id
            return before not in (None, tenant_id)

    def answered(self) -> None:
        with self._lock:
            self._timed_out = None

    def active(self, tenant_id: UUID | None = None) -> bool:
        with self._lock:
            now = self._monotonic()
            return any(now < self._until.get(who, 0.0) for who in {None, tenant_id})


#: Money of the account, not the request: they may come as a plain 400.
_NO_CREDIT = re.compile(r"credit balance|usage limit|spend.{0,3}limit|billing", re.IGNORECASE)


def _is_timeout(exc: Exception) -> bool:
    import anthropic  # noqa: PLC0415 — lazy, like `claude_tools.default_client`

    if isinstance(exc, anthropic.APITimeoutError):
        return not not_billed(exc)  # it never connected: an outage
    return getattr(exc, "status_code", None) in (408, 504)


def _is_outage(exc: Exception) -> bool:
    """Any other call would fail the same way. False: this call's own content is to blame."""
    import anthropic  # noqa: PLC0415

    if not isinstance(exc, anthropic.AnthropicError):
        return False
    if getattr(exc, "status_code", None) not in (400, 413, 422):
        return True
    cause = (getattr(exc, name, None) or "" for name in ("type", "error_code", "message"))
    return _NO_CREDIT.search(" ".join(map(str, cause))) is not None


_PAUSE = _Pause()
#: business -> the last day its spent cap was logged, so a sweep every 10 minutes says it once.
_cap_logged: dict[UUID, date] = {}


@dataclass
class HaikuCommentSentiment:
    """`sentiment.provider.SentimentProvider`."""

    api_key: str
    cap_usd: Decimal
    client_factory: Callable[[str], Any]
    spend: DailySpend = field(default_factory=lambda: daily_spend(SENTIMENT_FEATURE))
    pause: _Pause = field(default_factory=lambda: _PAUSE)

    def classify_batch(
        self, texts: Sequence[str], *, tenant_id: UUID, refs: Sequence[str]
    ) -> list[SentimentLabel | None]:
        if self.pause.active(tenant_id):
            raise SentimentPaused("a call got no answer a moment ago")
        key = f"{SENTIMENT_FEATURE}:{uuid4()}"
        attribution = Attribution(
            tenant_id=tenant_id,
            feature=SENTIMENT_FEATURE,
            prompt_version=HAIKU_PROMPT_VERSION,
            reserved_key=key,
        )
        messages = CappedMessages(
            self.client_factory(self.api_key).messages,
            spend=self.spend,
            attribution=attribution,
            cap_usd=self.cap_usd,
        )
        triager = ClaudeCommentTriager(
            self.api_key,
            client_factory=lambda _key: SimpleNamespace(messages=messages),
            batch_size=len(texts),
            prompt_version=HAIKU_PROMPT_VERSION,
        )
        try:
            found: list[Triage | None] = triager.triage(texts, attribution=attribution)
        except DailyCapReached as exc:
            self._log_cap(tenant_id, messages.worst_usd)
            raise SentimentPaused("the daily cap is reached") from exc
        except BudgetExhausted as exc:
            # Too long to have a known price. Nothing was sent.
            logger.warning("comment sentiment: batch not sent (%s)", type(exc).__name__)
            return [None] * len(texts)
        except Exception as exc:
            if not messages.answered:
                self._no_answer(tenant_id, key, refs, exc, reserved=messages.reserved)
                raise SentimentPaused("no answer") from exc
            logger.warning(
                "comment sentiment: unusable answer for %d texts (%s)",
                len(texts),
                type(exc).__name__,
            )
            found = [None] * len(texts)
        self.pause.answered()
        revision = triager.last_stats[0].model_revision if triager.last_stats else None
        labels = [
            SentimentLabel(_LABELS[t.sentiment], t.confidence, revision)
            if t is not None and t.confidence is not None
            else None
            for t in found
        ]
        unusable = [ref for ref, label in zip(refs, labels, strict=True) if label is None]
        if unusable:
            self._mark(tenant_id, key, unusable, answered=True)
        return labels

    def failed_attempts(self, *, tenant_id: UUID) -> Mapping[str, float]:
        counts = self.spend.failed_counts(tenant_id=tenant_id, prompt_version=HAIKU_PROMPT_VERSION)
        return {ref: answered + lost / _LOST_PER_TRY for ref, (answered, lost) in counts.items()}

    def _no_answer(
        self, tenant_id: UUID, key: str, refs: Sequence[str], exc: Exception, *, reserved: bool
    ) -> None:
        """Make whoever is affected wait; what the call carried loses part of a try when it
        may be to blame."""
        timeout = _is_timeout(exc)
        outage = not timeout and _is_outage(exc)
        if reserved and not outage:
            self._mark(tenant_id, key, refs, answered=False)
        everyone = outage or (timeout and self.pause.timed_out(tenant_id))
        self.pause.start(None if everyone else tenant_id)
        logger.warning(
            "comment sentiment: %s paused %.0f s, %d texts (%s, status %s)",
            "all" if everyone else f"tenant={tenant_id}",
            _PAUSE_SECONDS,
            len(refs),
            type(exc).__name__,
            getattr(exc, "status_code", None),
        )

    def _mark(self, tenant_id: UUID, key: str, refs: Sequence[str], *, answered: bool) -> None:
        try:
            self.spend.mark_failed(tenant_id=tenant_id, key=key, refs=refs, answered=answered)
        except Exception as exc:  # noqa: BLE001 — the good labels of the batch still count
            logger.warning("comment sentiment: tries not recorded (%s)", type(exc).__name__)

    def _log_cap(self, tenant_id: UUID, worst_usd: Decimal | None) -> None:
        if worst_usd is not None and worst_usd > self.cap_usd:
            _warn_once(f"{CAP_ENV}={self.cap_usd} does not pay for one call, not even the first")
            return
        today = datetime.now(UTC).date()
        if _cap_logged.get(tenant_id) != today:
            _cap_logged[tenant_id] = today
            logger.warning(
                "comment sentiment: tenant=%s reached its cap of US$%s for today; the rest "
                "waits for tomorrow",
                tenant_id,
                self.cap_usd,
            )


@lru_cache(maxsize=1)
def _client(api_key: str) -> Any:
    # No retries of its own: each one could bill outside the reservation.
    return default_client(api_key).with_options(max_retries=0, timeout=_TIMEOUT_SECONDS)


def _cap(raw: str) -> Decimal | None:
    try:
        value = Decimal(raw.strip())
    except InvalidOperation:
        return None
    return value if value.is_finite() and value > 0 else None


@lru_cache(maxsize=16)
def _warn_once(reason: str) -> None:
    logger.warning("comment sentiment is off: %s", reason)


def provider_from_env() -> HaikuCommentSentiment | None:
    """The provider this process may use now, or `None`: off, unknown name, no valid cap or
    no key. Read on every pass, so nothing keeps an older setting."""
    name = os.environ.get(PROVIDER_ENV, "").strip().lower()
    if name in ("", PROVIDER_OFF):
        return None
    if name != PROVIDER_HAIKU:
        _warn_once(f"{PROVIDER_ENV} is neither {PROVIDER_HAIKU!r} nor {PROVIDER_OFF!r}")
        return None
    cap = _cap(os.environ.get(CAP_ENV, ""))
    if cap is None:
        _warn_once(f"{CAP_ENV} must be an amount of US$ above zero")
        return None
    try:
        api_key = api_key_from_env()
    except MissingAPIKey as exc:
        _warn_once(str(exc))
        return None
    return HaikuCommentSentiment(api_key, cap, _client)


def install() -> None:
    """Register this provider in `sentiment` for the current process. Idempotent."""
    configure_sentiment_provider(provider_from_env)


__all__ = [
    "CAP_ENV",
    "PROVIDER_ENV",
    "SENTIMENT_FEATURE",
    "HaikuCommentSentiment",
    "install",
    "provider_from_env",
]
