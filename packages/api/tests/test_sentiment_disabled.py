"""m-24854498: there is no local sentiment model. Without an injected provider no path
analyzes or reads anything; commercial intent and the queries it opens run unchanged."""

from __future__ import annotations

import asyncio
import logging
from uuid import UUID

import pytest

from qualify_api.comment_analysis import composition
from qualify_api.comment_analysis.runner import SKIP_NONE, SKIP_UNAVAILABLE
from qualify_api.mentions import composition as mentions_composition
from qualify_api.mentions.repository import MemoryMentionsRepository
from qualify_api.mentions.sentiment import MentionSentimentService
from qualify_api.planner.locks import MemoryExecutionLock
from qualify_api.sentiment import composition as sentiment_composition
from qualify_api.sentiment.repository import AnalysisVersion, MemorySentimentRepository
from qualify_api.sentiment.service import SentimentDisabled, SentimentService
from qualify_api.webhooks import worker as webhook_worker

TENANT = UUID("e0000000-0000-4000-8000-0000000000d7")
CONNECTION = UUID("c0000000-0000-4000-8000-0000000000d7")
VERSION = AnalysisVersion(
    detector_version="d1", pipeline_version="p1", model_id="stub", model_revision=None
)


@pytest.fixture(autouse=True)
def _no_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    """The production services as built (no provider), over memory repositories."""
    comments = SentimentService(repository=MemorySentimentRepository(), version=VERSION)
    mentions = MentionSentimentService(repository=MemoryMentionsRepository(), version=VERSION)
    monkeypatch.setattr(sentiment_composition, "production_sentiment_service", lambda: comments)
    monkeypatch.setattr(
        mentions_composition, "_production_mention_sentiment_service", lambda: mentions
    )


def _wire(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The real runner and sentiment seam, with intent and followups recorded."""
    calls: list[str] = []

    def intent(_t: UUID, _c: UUID, _limit: int) -> int:
        calls.append("intent")
        return 2

    def followups(_t: UUID, _c: UUID) -> int:
        calls.append("followups")
        return 1

    def must_not_read(**_kwargs: object) -> None:
        raise AssertionError("read while sentiment is disabled")

    monkeypatch.setattr(sentiment_composition, "_require_connection_visible", must_not_read)
    monkeypatch.setattr(composition, "_intent_pass", intent)
    monkeypatch.setattr(composition, "_followups_pass", followups)
    return calls


def test_without_a_provider_the_runner_skips_sentiment_and_runs_the_rest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _wire(monkeypatch)
    report = composition.build_runner(lock=MemoryExecutionLock()).analyze_connection(
        tenant_id=TENANT, connection_id=CONNECTION
    )
    assert calls == ["intent", "followups"]
    assert report.sentiment_skipped == SKIP_UNAVAILABLE and report.sentiment_new == 0
    assert report.intent_skipped == SKIP_NONE and report.intent_new == 2
    assert report.followups_opened == 1
    assert not report.errored


def test_the_after_sync_pass_of_the_app_skips_sentiment_too(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _wire(monkeypatch)
    runner = composition.build_runner(lock=MemoryExecutionLock())
    monkeypatch.setattr(composition, "production_runner", lambda: runner)
    report = composition.analyze_after_sync(tenant_id=TENANT, connection_id=CONNECTION)
    assert calls == ["intent", "followups"]
    assert report.sentiment_skipped == SKIP_UNAVAILABLE and not report.errored


def test_with_a_provider_the_runner_runs_sentiment_first(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _wire(monkeypatch)

    def sentiment(_t: UUID, _c: UUID, _limit: int) -> int:
        calls.append("sentiment")
        return 1

    monkeypatch.setattr(composition, "_sentiment_pass", sentiment)
    report = composition.build_runner(lock=MemoryExecutionLock()).analyze_connection(
        tenant_id=TENANT, connection_id=CONNECTION
    )
    assert calls == ["sentiment", "intent", "followups"]
    assert report.sentiment_new == 1 and report.sentiment_skipped == SKIP_NONE


def test_the_published_seam_refuses_before_reading_the_connection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _wire(monkeypatch)
    with pytest.raises(SentimentDisabled):
        sentiment_composition.analyze_pending_comments(tenant_id=TENANT, connection_id=CONNECTION)


def test_without_a_provider_the_mention_sweep_reads_nothing_and_reports_skipped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def must_not_run() -> tuple[UUID, ...]:
        raise AssertionError("the sweep listed tenants while sentiment is disabled")

    monkeypatch.setattr(mentions_composition, "instagram_tenant_ids", must_not_run)
    report = mentions_composition.sweep_pending_mention_sentiment()
    assert report.skipped == mentions_composition.SWEEP_SKIPPED_DISABLED
    assert report.tenants == report.tenants_errored == 0


def test_without_a_provider_the_mention_paths_do_nothing() -> None:
    mentions_composition.analyze_mention_after_ingest(tenant_id=TENANT, mention_id=CONNECTION)
    with pytest.raises(SentimentDisabled):
        mentions_composition.analyze_pending_mentions(tenant_id=TENANT)


def test_without_a_provider_the_worker_mention_sweep_logs_no_sweep_line(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO, logger=webhook_worker.logger.name):
        asyncio.run(webhook_worker._sentiment_sweep())
    assert not [r for r in caplog.records if r.levelno >= logging.INFO]
