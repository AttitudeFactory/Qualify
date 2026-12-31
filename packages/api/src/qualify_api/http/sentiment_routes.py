"""HTTP route for the manual sentiment-analysis trigger (QUA-21) — mirrors
`inbox_routes.py`'s shape exactly: Principal-based identity (C1), a `Depends` that
raises until wired at app assembly, typed errors mapped to status codes.

It pays: with the sentiment model on (m-24854496) each pass calls Claude, inside the day's cap
of the business. So it takes the connection's lock and the bound of the automatic pass
(`sentiment.composition.analyze_connection_now`): 409 when that pass is already running, and a
backlog needs several calls. No screen uses it: comments are analyzed after every sync and by
the webhook worker's sweep.

The handler is a plain `def`, not `async def`: the pass is synchronous and waits for Claude
and Postgres, so FastAPI runs it in its thread pool.
"""

from __future__ import annotations

from collections.abc import Callable
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from qualify_api.http.deps import Principal, current_principal
from qualify_api.sentiment.composition import AnalysisBusy, UnknownSentimentConnection
from qualify_api.sentiment.service import AnalysisSummary, SentimentDisabled

router = APIRouter(prefix="/api", tags=["sentiment"])

AnalyzePendingComments = Callable[..., AnalysisSummary]


def get_analyze_pending_comments() -> AnalyzePendingComments:
    """Overridden at app startup (to `sentiment.composition.analyze_connection_now`)
    and in tests — same posture `inbox_routes.get_sync_comments` establishes."""
    raise NotImplementedError("sentiment analysis dependency is not configured")


class AnalyzeRequest(BaseModel):
    """No `tenant_id` — identity is the Principal's (C1), same discipline
    `inbox_routes.SyncRequest` documents."""

    connection_id: UUID


class AnalyzeResponse(BaseModel):
    comments_checked: int
    new_results: int
    skipped_empty: int
    #: Comments Claude answered without a usable label.
    failed: int


@router.post("/sentiment/analyze", response_model=AnalyzeResponse)
def analyze_sentiment(
    body: AnalyzeRequest,
    principal: Principal = Depends(current_principal),
    analyze: AnalyzePendingComments = Depends(get_analyze_pending_comments),
) -> AnalyzeResponse:
    """One bounded pass over one connection's pending comments, newest first. A comment with
    a label is never paid for again; one without a usable answer is, a few times at most."""
    try:
        summary = analyze(tenant_id=principal.tenant_id, connection_id=body.connection_id)
    except UnknownSentimentConnection:
        raise HTTPException(status_code=404, detail="unknown connection") from None
    except AnalysisBusy:
        raise HTTPException(status_code=409, detail="analysis already running") from None
    except SentimentDisabled:
        raise HTTPException(status_code=503, detail="sentiment model unavailable") from None
    return AnalyzeResponse(
        comments_checked=summary.comments_checked,
        new_results=summary.new_results,
        skipped_empty=summary.skipped_empty,
        failed=summary.failed,
    )
