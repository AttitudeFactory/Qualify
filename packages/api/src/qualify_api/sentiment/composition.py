"""Production assembly for the sentiment module (QUA-21) — the analogue of
`inbox/composition.py`.

`analyze_pending_comments` below is the published seam: a plain function over ids, no
HTTP hop, same role `inbox.composition.sync_comments`/`connections.composition.
check_connection_health` have for their own modules. Its caller
is `qualify_api.comment_analysis`: the automatic pass after every comment sync, the webhook
worker's sweep and `POST /api/sentiment/analyze`. Chaining, scheduling and the lock live
there, not here.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Final
from uuid import UUID

from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api.connections.models import SocialConnection
from qualify_api.sentiment import provider as sentiment_provider
from qualify_api.sentiment.repository import (
    DEFAULT_COMMENT_PAGE_SIZE,
    DEFAULT_REEL_PAGE_SIZE,
    AnalysisVersion,
    AnalyzedComment,
    CommentListCursor,
    GlobalSentimentSummary,
    PostgresSentimentRepository,
    ReelListCursor,
    ReelSummary,
)
from qualify_api.sentiment.service import AnalysisSummary, SentimentDisabled, SentimentService
from qualify_api.sentiment.versions import COMMENTS_PIPELINE_VERSION, current_version

#: Pending comments of a connection that one pass takes, newest first.
ANALYSIS_BATCH: Final = 100


def analysis_lock_key(connection_id: UUID) -> str:
    """One pass per connection at a time: two would pay for the same comments."""
    return f"m-24852204:comment-analysis:{connection_id}"


def current_analysis_version() -> AnalysisVersion:
    """The version comments are analyzed under today, and the older one that still counts
    (`sentiment.versions`). A new detector or model makes every comment without a row under
    an accepted version "pending", by construction of `list_pending_for_analysis`."""
    return current_version(COMMENTS_PIPELINE_VERSION)


class UnknownSentimentConnection(Exception):
    """No connection with this id is visible to this tenant. Deliberately duplicated
    rather than imported from `inbox`/`publishing` — same self-containment discipline
    every client module in this codebase already follows (see `inbox/composition.py`'s
    `PostgresIgUserIdReader` docstring)."""


def _require_connection_visible(*, tenant_id: UUID, connection_id: UUID) -> None:
    """Same shape as `inbox.composition.PostgresIgUserIdReader.read` and
    `publishing.composition.PostgresConnectionTargetReader.read` — read straight from
    `social_connections` through `tenant_session`, so RLS filters out another tenant's
    connection before this code ever sees it (missing and cross-tenant are the same
    case, on purpose)."""
    with tenant_session(tenant_id) as session:
        connection_row = session.get(SocialConnection, connection_id)
    if connection_row is None:
        raise UnknownSentimentConnection(
            f"connection {connection_id} is not visible to tenant {tenant_id}"
        )


def production_sentiment_service() -> SentimentService:
    """Built per call: it holds nothing, and the provider is the one in force now
    (`sentiment.provider`), not the one of the first call."""
    return SentimentService(
        repository=PostgresSentimentRepository(),
        version=current_analysis_version(),
        provider=sentiment_provider.configured_sentiment_provider(),
    )


def analyze_pending_comments(
    *, tenant_id: UUID, connection_id: UUID, limit: int | None = None
) -> AnalysisSummary:
    """The published seam; `limit` bounds the pass to the newest pending comments.
    Synchronous — see `service.py`'s module docstring for why. Raises
    `UnknownSentimentConnection` if the connection id is not visible to this tenant, and
    `SentimentDisabled` when no provider is configured, checked first so nothing reads
    the database."""
    if sentiment_provider.configured_sentiment_provider() is None:
        raise SentimentDisabled("no sentiment provider is configured")
    _require_connection_visible(tenant_id=tenant_id, connection_id=connection_id)
    return production_sentiment_service().analyze_pending_comments(
        tenant_id=tenant_id, connection_id=connection_id, limit=limit
    )


class AnalysisBusy(Exception):
    """Another pass is already analyzing the same comments, or the same mentions."""


@contextmanager
def analysis_lock(*, tenant_id: UUID, key: str) -> Iterator[None]:
    """Hold `key` for the block, or raise `AnalysisBusy` at once. The lock of
    `planner.locks.PostgresAdvisoryLock`, which the automatic pass over comments holds:
    importing it here would close an import cycle."""
    with tenant_session(tenant_id) as session:
        if not session.scalar(
            text("SELECT pg_try_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": key}
        ):
            raise AnalysisBusy(key)
        yield


def analyze_connection_now(*, tenant_id: UUID, connection_id: UUID) -> AnalysisSummary:
    """`POST /api/sentiment/analyze`: one pass under the same lock and bound as the automatic
    one. Raises `AnalysisBusy`, or what `analyze_pending_comments` raises."""
    with analysis_lock(tenant_id=tenant_id, key=analysis_lock_key(connection_id)):
        return analyze_pending_comments(
            tenant_id=tenant_id, connection_id=connection_id, limit=ANALYSIS_BATCH
        )


def list_reel_summaries(
    *,
    tenant_id: UUID,
    connection_id: UUID,
    cursor: ReelListCursor | None = None,
    limit: int = DEFAULT_REEL_PAGE_SIZE,
) -> tuple[ReelSummary, ...]:
    """QUA-93's published read seam for the Reel summary-card list — in-process, no HTTP
    hop, same role `analyze_pending_comments` has for the write side. Read-only: never
    analyzes, never calls Meta, never chains after a sync. Raises
    `UnknownSentimentConnection` if the connection id is not visible to this tenant."""
    _require_connection_visible(tenant_id=tenant_id, connection_id=connection_id)
    return production_sentiment_service().list_reel_summaries(
        tenant_id=tenant_id, connection_id=connection_id, cursor=cursor, limit=limit
    )


def global_sentiment_summary(*, tenant_id: UUID, connection_id: UUID) -> GlobalSentimentSummary:
    """QUA-93's published read seam for the top-of-page summary widget."""
    _require_connection_visible(tenant_id=tenant_id, connection_id=connection_id)
    return production_sentiment_service().global_sentiment_summary(
        tenant_id=tenant_id, connection_id=connection_id
    )


def list_comments_for_thread(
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
    """QUA-93's published read seam for the Reel detail view. `commercial_intent`
    (m-24789644) narrows it to the comments commercial under that intent version."""
    _require_connection_visible(tenant_id=tenant_id, connection_id=connection_id)
    return production_sentiment_service().list_comments_for_thread(
        tenant_id=tenant_id,
        connection_id=connection_id,
        thread_id=thread_id,
        sentiment_filter=sentiment_filter,
        search=search,
        cursor=cursor,
        limit=limit,
        commercial_intent=commercial_intent,
    )
