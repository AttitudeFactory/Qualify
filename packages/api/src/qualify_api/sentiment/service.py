"""The sentiment service (QUA-21): analyzes pending comments for one connection and
persists results, versioned. This module only knows how to run one pass when asked;
who asks lives outside it. Since m-24852204 (founder, 2026-10-24) that is automatic:
`qualify_api.comment_analysis` runs a bounded pass after every comment sync and on the
webhook worker's periodic sweep — the manual button is gone.

The model is a `provider` (`sentiment.provider`; in production Claude Haiku 5.5, m-24854496).
A service built without one raises `SentimentDisabled` before reading anything. The read seams
need none: stored rows stay readable, whichever model wrote them.

Synchronous throughout, same posture `connections.composition.check_connection_health`/
`revoke_connection` already establish: nothing here awaits (the model is called through the
synchronous `SentimentProvider`, Postgres access is the ordinary blocking `tenant_session`
pattern every repository in this codebase uses). A caller off the event loop (a Reflex
background event, if this is ever wired to one) is responsible for `asyncio.to_thread`;
an HTTP route handler is not, since FastAPI already thread-pools a sync `def` endpoint —
see `connections_routes.start_connect` for the precedent this mirrors.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from uuid import UUID

from qualify_api.sentiment.provider import (
    SentimentProvider,
    classify_pending,
    comment_ref,
    exhausted_comments,
)
from qualify_api.sentiment.repository import (
    DEFAULT_COMMENT_PAGE_SIZE,
    DEFAULT_REEL_PAGE_SIZE,
    AnalysisVersion,
    AnalyzedComment,
    CommentListCursor,
    GlobalSentimentSummary,
    ReelListCursor,
    ReelSummary,
    SentimentRepository,
)

logger = logging.getLogger(__name__)


class SentimentDisabled(Exception):
    """No sentiment provider is configured, so nothing can be analyzed. Raised before
    anything is read; every caller treats it as "skipped"."""


@dataclass(frozen=True)
class AnalysisSummary:
    comments_checked: int
    new_results: int
    # A whitespace-only comment is never classified, only counted (QUA-21 AC5).
    skipped_empty: int
    # m-24852236: comments the model answered without a usable label. They stay pending and
    # are tried again, `provider.MAX_ATTEMPTS` times in all; the rest of the batch is recorded.
    failed: int = 0


class SentimentService:
    def __init__(
        self,
        *,
        repository: SentimentRepository,
        version: AnalysisVersion,
        provider: SentimentProvider | None = None,
    ) -> None:
        self._repository = repository
        self._version = version
        self._provider = provider

    def require_provider(self) -> SentimentProvider:
        """The injected provider, or `SentimentDisabled`."""
        if self._provider is None:
            raise SentimentDisabled("no sentiment provider is configured")
        return self._provider

    def analyze_pending_comments(
        self, *, tenant_id: UUID, connection_id: UUID, limit: int | None = None
    ) -> AnalysisSummary:
        """One pass over the connection's pending comments — the newest `limit` of them
        when bounded (m-24852204's automatic analysis), every one when `None`."""
        provider = self.require_provider()
        attempts = provider.failed_attempts(tenant_id=tenant_id)
        pending = self._repository.list_pending_for_analysis(
            tenant_id=tenant_id,
            connection_id=connection_id,
            version=self._version,
            limit=limit,
            exclude=exhausted_comments(attempts),
        )
        written = [comment for comment in pending if comment.text.strip()]
        new_results = failed = 0
        for comment, result in classify_pending(
            provider,
            written,
            tenant_id=tenant_id,
            text=lambda c: c.text,
            ref=lambda c: comment_ref(c.message_id),
            attempts=attempts,
        ):
            if result is None:
                failed += 1
                logger.warning("comment sentiment failed: message=%s", comment.message_id)
                continue
            inserted = self._repository.record_sentiment_result(
                tenant_id=tenant_id,
                connection_id=connection_id,
                message_id=comment.message_id,
                source_id=comment.source_id,
                version=self._version,
                label=result.label,
                score=result.score,
                model_revision=result.model_revision,
            )
            if inserted:
                new_results += 1

        return AnalysisSummary(
            comments_checked=len(pending),
            new_results=new_results,
            skipped_empty=len(pending) - len(written),
            failed=failed,
        )

    def list_reel_summaries(
        self,
        *,
        tenant_id: UUID,
        connection_id: UUID,
        cursor: ReelListCursor | None = None,
        limit: int = DEFAULT_REEL_PAGE_SIZE,
    ) -> tuple[ReelSummary, ...]:
        """QUA-93's read seam for the summary-card list: a page of Reels with their
        sentiment counts. Pure passthrough — no model, no network, no write — kept as a
        method for the same reason `list_pending_for_analysis` is: only
        `production_sentiment_service()` decides which `AnalysisVersion` backs it."""
        return self._repository.list_reel_summaries(
            tenant_id=tenant_id,
            connection_id=connection_id,
            version=self._version,
            cursor=cursor,
            limit=limit,
        )

    def global_sentiment_summary(
        self, *, tenant_id: UUID, connection_id: UUID
    ) -> GlobalSentimentSummary:
        """QUA-93's read seam for the top-of-page summary widget."""
        return self._repository.global_sentiment_summary(
            tenant_id=tenant_id, connection_id=connection_id, version=self._version
        )

    def list_comments_for_thread(
        self,
        *,
        tenant_id: UUID,
        connection_id: UUID,
        thread_id: UUID,
        sentiment_filter: str | None = None,
        search: str | None = None,
        cursor: CommentListCursor | None = None,
        limit: int = DEFAULT_COMMENT_PAGE_SIZE,
        commercial_intent: AnalysisVersion | None = None,
    ) -> tuple[AnalyzedComment, ...]:
        """QUA-93's read seam for the Reel detail view: one Reel's comments, filtered,
        searched, paginated."""
        return self._repository.list_comments_for_thread(
            tenant_id=tenant_id,
            connection_id=connection_id,
            thread_id=thread_id,
            version=self._version,
            sentiment_filter=sentiment_filter,
            search=search,
            cursor=cursor,
            limit=limit,
            commercial_intent=commercial_intent,
        )
