"""Claude Haiku 5.5 as the sentiment model of comments and mentions (m-24854496): the
provider behind `sentiment.provider`'s seam, over the triage classifier of this package.

Off unless `QUALIFY_SENTIMENT_PROVIDER=haiku`, and it never pays without a daily cap
(`QUALIFY_SENTIMENT_MAX_USD_PER_DAY`, US$ per business). Comments and mentions share that cap:
both book under `SENTIMENT_FEATURE`.

What each outcome does to the pass:

- The cap has no room, the ledger cannot be read, or Claude did not answer: the pass stops
  (`SentimentPaused`), nothing is charged to any text, and what is left stays pending. After a
  call without an answer no other call leaves this process for `_PAUSE_SECONDS`, so a sweep
  over every business waits for one timeout and not for one per business.
- Claude answered, and the answer is no use for some texts (refused, cut, malformed, without
  confidence): the call was paid, so those texts are written on its ledger row and lose a
  try. `sentiment.provider.MAX_ATTEMPTS` tries and they are not sent again under this prompt.

Not covered: a text whose call always times out loses no try; the daily cap is what bounds it.
"""

from __future__ import annotations

import logging
import os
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
_LABELS: Final = {Sentiment.POS: "POS", Sentiment.NEU: "NEU", Sentiment.NEG: "NEG"}


class _Pause:
    """Shared by every business of the process: Claude not answering is not about one."""

    def __init__(self, monotonic: Callable[[], float] = time.monotonic) -> None:
        self._monotonic = monotonic
        self._until = 0.0
        self._lock = threading.Lock()

    def start(self) -> None:
        with self._lock:
            self._until = self._monotonic() + _PAUSE_SECONDS

    @property
    def active(self) -> bool:
        with self._lock:
            return self._monotonic() < self._until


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
        if self.pause.active:
            raise SentimentPaused("Claude did not answer a moment ago")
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
            self._log_cap(tenant_id)
            raise SentimentPaused("the daily cap is reached") from exc
        except BudgetExhausted as exc:
            # Too long to have a known price. Nothing was sent.
            logger.warning("comment sentiment: batch not sent (%s)", type(exc).__name__)
            return [None] * len(texts)
        except Exception as exc:
            if not messages.answered:
                # No answer: Claude is down, refuses the key or has no credit, or the ledger
                # is unreachable. None of it is about these texts.
                self.pause.start()
                logger.warning(
                    "comment sentiment: paused %.0f s (%s)", _PAUSE_SECONDS, type(exc).__name__
                )
                raise SentimentPaused("no answer") from exc
            logger.warning(
                "comment sentiment: unusable answer for %d texts (%s)",
                len(texts),
                type(exc).__name__,
            )
            found = [None] * len(texts)
        revision = triager.last_stats[0].model_revision if triager.last_stats else None
        labels = [
            SentimentLabel(_LABELS[t.sentiment], t.confidence, revision)
            if t is not None and t.confidence is not None
            else None
            for t in found
        ]
        unusable = [ref for ref, label in zip(refs, labels, strict=True) if label is None]
        if unusable:
            self._mark(tenant_id, key, unusable)
        return labels

    def failed_attempts(self, *, tenant_id: UUID) -> Mapping[str, int]:
        return self.spend.unusable_counts(tenant_id=tenant_id, prompt_version=HAIKU_PROMPT_VERSION)

    def _mark(self, tenant_id: UUID, key: str, refs: Sequence[str]) -> None:
        try:
            self.spend.mark_unusable(tenant_id=tenant_id, key=key, refs=refs)
        except Exception as exc:  # noqa: BLE001 — the good labels of the batch still count
            logger.warning("comment sentiment: tries not recorded (%s)", type(exc).__name__)

    def _log_cap(self, tenant_id: UUID) -> None:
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
