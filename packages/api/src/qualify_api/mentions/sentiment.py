"""Sentiment analysis for `mentions` (QUA-49) — the architecturally-correct reuse the
audit called for: SAME model seam `qualify_api.sentiment.service` already uses for comments
(`qualify_api.sentiment.provider`, raw texts in and labels out — nothing about it is
comment-shaped), over a
COMPLETELY SEPARATE persistence (`mention_sentiment_results`, `mentions/repository.py`).

## Why not just call `qualify_api.sentiment.service.analyze_pending_comments`

That function is hard-wired to `messages`/`comment_sentiment_results` end to end — its
repository protocol takes `message_id`, its versioning constant
(`COMMENTS_PIPELINE_VERSION`) names the comments pipeline specifically, and its
`AnalyzedComment`/`ReelSummary` read shapes assume a `Thread`. Routing a mention through it
would require either forging a `messages` row for something that is not a conversational
message (no thread, no direction, no reply window — the exact conflation the audit
explicitly ruled out) or teaching that module to branch on "is this actually a comment",
which would make `messages`/`comment_sentiment_results` lie about what they hold. Neither
is "reuse" in any sense that keeps the schema honest.

## What IS reused, and why that is the right seam

`AnalysisVersion` (`qualify_api.sentiment.repository`) and the model identity itself
(`qualify_api.sentiment.versions`) are genuinely generic — the same
model identity classifies any Spanish text, and
"which detector/model produced this label" is a fact about the MODEL, not about comments.
This module borrows both, mints its own `MENTIONS_PIPELINE_VERSION` (mentions are a
distinct content pipeline from owned comments — same reason `COMMENTS_PIPELINE_VERSION`
exists as its own named constant rather than a shared unnamed one), and writes to its own
table. A new model identity or `MENTIONS_PIPELINE_VERSION` makes a mention without a row
under an accepted version "pending" (`sentiment.versions` says which ones count).

## Automatic since QUA-152 — a sweep

The webhook worker sweeps every tenant's still-pending mentions periodically (`composition.
sweep_pending_mention_sentiment`), so a mention gets its label minutes after it arrives. Not
right after ingest (m-24854496): one call per mention costs several times what a batch does,
and would hold the intake of messages while the model answers. The manual route
(`POST /api/mentions/analyze-sentiment`) runs this same pass. Three rules hold everywhere:

- **Bounded retries, per mention.** An answer that is no use for a mention is recorded in
  `mention_sentiment_failures` (class name only) and the pass moves on; after
  `MAX_SENTIMENT_ATTEMPTS` failures under the current version the mention is `ERROR` and
  is no longer offered. Idempotent: a result is unique per (mention, version), and an
  exhausted mention is never re-read.
- **Bound to the text it analyzed.** Each result and failed attempt carries the
  fingerprint of the text it was computed on (migration 0055). When "Actualizar menciones"
  stores an edited text, the old result stops counting, the mention is pending again and
  its attempts start from zero; an analysis still running on the old text is discarded
  at write time instead of passing for the new one.
- **An outage is not a mention failure.** When the model does not answer or the day's cap is
  spent (`SentimentPaused`) the pass stops and records nothing — otherwise one bad hour would
  burn every mention's attempts and mark them all `ERROR`. A mention whose own calls are
  refused or time out every time does end as `ERROR` (`replies.comment_sentiment`).

There is no default model (see `sentiment.service`): without a `provider` the pass raises
`SentimentDisabled` before reading anything.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from uuid import UUID

from qualify_api.mentions.repository import MentionsRepository, PendingMentionSentiment
from qualify_api.sentiment.provider import (
    MAX_ATTEMPTS,
    SentimentProvider,
    classify_pending,
    mention_ref,
)
from qualify_api.sentiment.repository import AnalysisVersion
from qualify_api.sentiment.service import SentimentDisabled

# Mentions are their own content pipeline, distinct from
# `sentiment.versions.COMMENTS_PIPELINE_VERSION` — bumping this
# re-queues every mention as pending under the new version, independent of comments.
MENTIONS_PIPELINE_VERSION = "mentions-text-1.0.0"

logger = logging.getLogger(__name__)

#: `error_class` of a mention the model answered without a usable label.
UNUSABLE_ANSWER = "UnusableAnswer"
#: `error_class` of a mention whose calls never got an answer. It is not sent any more; each
#: pass writes one of these until the mention reaches `MAX_SENTIMENT_ATTEMPTS`.
NO_ANSWER = "NoAnswer"


def _ref(item: PendingMentionSentiment) -> str:
    return mention_ref(item.mention_id, item.text_md5)


@dataclass(frozen=True)
class MentionAnalysisSummary:
    mentions_checked: int
    new_results: int
    skipped_empty: int
    failed: int = 0  # attempts recorded in `mention_sentiment_failures` this pass


class MentionSentimentService:
    def __init__(
        self,
        *,
        repository: MentionsRepository,
        version: AnalysisVersion,
        provider: SentimentProvider | None = None,
    ) -> None:
        self._repository = repository
        self._version = version
        self._provider = provider

    def analyze_pending_mentions(
        self, *, tenant_id: UUID, mention_id: UUID | None = None, limit: int | None = None
    ) -> MentionAnalysisSummary:
        """One pass over the tenant's pending mentions (or just `mention_id`). Raises
        `SentimentDisabled` without a provider, before reading anything; a failure on one
        mention is recorded and the pass continues."""
        if self._provider is None:
            raise SentimentDisabled("no sentiment provider is configured")
        pending = self._repository.list_pending_for_analysis(
            tenant_id=tenant_id, version=self._version, mention_id=mention_id, limit=limit
        )
        written = [item for item in pending if item.text.strip()]
        attempts = self._provider.failed_attempts(tenant_id=tenant_id) if written else {}
        given_up = [item for item in written if attempts.get(_ref(item), 0) >= MAX_ATTEMPTS]
        for item in given_up:
            self._record_failure(tenant_id, item, NO_ANSWER)
        new_results, failed = 0, len(given_up)
        for item, result in classify_pending(
            self._provider,
            [item for item in written if item not in given_up],
            tenant_id=tenant_id,
            text=lambda m: m.text,
            ref=_ref,
            attempts=attempts,
        ):
            if result is None:
                failed += 1
                self._record_failure(tenant_id, item, UNUSABLE_ANSWER)
                continue
            inserted = self._repository.record_sentiment_result(
                tenant_id=tenant_id,
                mention_id=item.mention_id,
                version=self._version,
                label=result.label,
                score=result.score,
                text_md5=item.text_md5,
                model_revision=result.model_revision,
            )
            if inserted:
                new_results += 1

        return MentionAnalysisSummary(
            mentions_checked=len(pending),
            new_results=new_results,
            skipped_empty=len(pending) - len(written),
            failed=failed,
        )

    def _record_failure(
        self, tenant_id: UUID, item: PendingMentionSentiment, error_class: str
    ) -> None:
        self._repository.record_sentiment_failure(
            tenant_id=tenant_id,
            mention_id=item.mention_id,
            version=self._version,
            error_class=error_class,
            text_md5=item.text_md5,
        )
        logger.warning("mention sentiment failed: mention=%s", item.mention_id)
