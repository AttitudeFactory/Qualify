"""The seam a sentiment model is plugged in through (m-24854496): a batch of texts of ONE
business in, one label per text out. Shared by comments (`sentiment.service`) and mentions
(`mentions.sentiment`).

The provider is registered, not imported: Claude's one lives in `replies.comment_sentiment`,
next to the classifier it reuses, and `sentiment` cannot import `replies` without closing an
import cycle. The processes that analyze register it (`comment_analysis.
install_sentiment_provider`). Unregistered, or registered and turned off, sentiment is
disabled.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Literal, Protocol
from uuid import UUID

SentimentLabelValue = Literal["POS", "NEU", "NEG"]

#: Tries an item gets before no pass offers it again (mentions: `MAX_SENTIMENT_ATTEMPTS`).
MAX_ATTEMPTS: Final = 3
#: Items per call by how many tries (rounded up) already failed them: one text the model
#: chokes on ends up alone, so it does not use up its neighbours' tries.
_BATCH_BY_ATTEMPTS: Final = (25, 5, 1)
#: Text per call, in UTF-8 bytes: keeps the worst cost of a call small and known.
_BATCH_BYTES: Final = 60_000
_COMMENT: Final = "comment:"


@dataclass(frozen=True)
class SentimentLabel:
    label: SentimentLabelValue
    score: float
    #: The model that answered, when the vendor says so.
    model_revision: str | None = None


class SentimentPaused(Exception):
    """The model cannot be used right now (the day's cap is spent, it does not answer,
    or this business must wait after a call without an answer). The pass ends, keeps what it
    recorded and charges no try to the texts it did not reach."""


class SentimentProvider(Protocol):
    def classify_batch(
        self, texts: Sequence[str], *, tenant_id: UUID, refs: Sequence[str]
    ) -> list[SentimentLabel | None]:
        """One result per text, in order; `None` = no usable answer for that text. `refs`
        name the items in what the provider keeps about failures, never their text. Raises
        `SentimentPaused` when the pass must stop."""
        ...

    def failed_attempts(self, *, tenant_id: UUID) -> Mapping[str, float]:
        """`ref` -> tries that left it without a label; a call without an answer may count as
        a part of one."""
        ...


ProviderSource = Callable[[], "SentimentProvider | None"]

_source: ProviderSource | None = None


def configure_sentiment_provider(source: ProviderSource | None) -> None:
    """Register where the provider comes from; asked again on every pass."""
    global _source
    _source = source


def configured_sentiment_provider() -> SentimentProvider | None:
    """The provider in force; `None` means sentiment is disabled."""
    return _source() if _source is not None else None


def batches[T](
    items: Sequence[T],
    *,
    text: Callable[[T], str],
    ref: Callable[[T], str],
    attempts: Mapping[str, float],
) -> Iterator[list[T]]:
    """`items` in calls of at most 25 texts, fewer and later for the ones that already
    failed: a call that stops the pass must not leave the same ones waiting each time."""
    groups: dict[int, list[T]] = {}
    for item in items:
        tried = min(math.ceil(attempts.get(ref(item), 0)), len(_BATCH_BY_ATTEMPTS) - 1)
        groups.setdefault(_BATCH_BY_ATTEMPTS[tried], []).append(item)
    for size in sorted(groups, reverse=True):
        batch: list[T] = []
        used = 0
        for item in sorted(groups[size], key=lambda i: attempts.get(ref(i), 0)):
            weight = len(text(item).encode("utf-8"))
            if batch and (len(batch) >= size or used + weight > _BATCH_BYTES):
                yield batch
                batch, used = [], 0
            batch.append(item)
            used += weight
        yield batch


def classify_pending[T](
    provider: SentimentProvider,
    items: Sequence[T],
    *,
    tenant_id: UUID,
    text: Callable[[T], str],
    ref: Callable[[T], str],
    attempts: Mapping[str, float],
) -> Iterator[tuple[T, SentimentLabel | None]]:
    """Each item with its label, one call at a time, so what a call gave is recorded before
    the next one leaves. Ends early, without an error, when the provider pauses."""
    for batch in batches(items, text=text, ref=ref, attempts=attempts):
        try:
            labels = provider.classify_batch(
                [text(item) for item in batch],
                tenant_id=tenant_id,
                refs=[ref(item) for item in batch],
            )
        except SentimentPaused:
            return
        yield from zip(batch, labels, strict=True)


def comment_ref(message_id: UUID) -> str:
    return f"{_COMMENT}{message_id}"


def exhausted_comments(attempts: Mapping[str, float]) -> frozenset[UUID]:
    """The comments that ran out of tries."""
    return frozenset(
        UUID(ref.removeprefix(_COMMENT))
        for ref, tries in attempts.items()
        if ref.startswith(_COMMENT) and tries >= MAX_ATTEMPTS
    )


def mention_ref(mention_id: UUID, text_md5: str | None) -> str:
    """Names the text too: a mention whose text was edited starts from zero."""
    return f"mention:{mention_id}:{text_md5 or ''}"
