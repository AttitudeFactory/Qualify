"""The daily cap and the stored rows of the Haiku sentiment (m-24854496), against Postgres.
Claude is always a fake client. Fresh tenants per test: nothing here depends on the hour."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import anthropic
import httpx2
import pytest
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session
from sqlalchemy import select, text

from qualify_api import claude_tools
from qualify_api.comment_analysis.runner import lock_key
from qualify_api.consumption.daily_cap import RESERVED_USD, DailySpend
from qualify_api.consumption.models import ConsumptionLedger
from qualify_api.mentions import composition as mentions_composition
from qualify_api.mentions.models import MentionSentimentResult
from qualify_api.mentions.repository import (
    SENTIMENT_ERROR,
    MentionQuery,
    PostgresMentionsRepository,
)
from qualify_api.mentions.sentiment import MentionSentimentService
from qualify_api.planner.locks import PostgresAdvisoryLock
from qualify_api.replies import comment_sentiment as haiku
from qualify_api.replies.repository import PostgresReplyRepository
from qualify_api.sentiment import composition as sentiment_composition
from qualify_api.sentiment import provider as seam
from qualify_api.sentiment.composition import current_analysis_version
from qualify_api.sentiment.models import CommentSentimentResult
from qualify_api.sentiment.repository import PostgresSentimentRepository
from qualify_api.sentiment.service import SentimentService
from qualify_api.sentiment.versions import (
    HAIKU_DETECTOR_VERSION,
    HAIKU_MODEL_ID,
    HAIKU_PROMPT_VERSION,
    current_version,
)

from .test_comment_sentiment_haiku import (
    ANSWERED_BY,
    Clock,
    Down,
    FakeClaude,
    Poison,
    api_error,
    entry,
    timeout,
)
from .test_mentions_sentiment_db import _add, _fresh_tenant_with_connection

pytestmark = pytest.mark.db


@pytest.fixture(autouse=True)
def _ledger(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(claude_tools, "_consumption_sink", claude_tools.ledger_sink)


def _provider(claude: FakeClaude, cap: str = "0.10") -> haiku.HaikuCommentSentiment:
    return haiku.HaikuCommentSentiment("key", Decimal(cap), claude, pause=haiku._Pause())


def _take(spend: DailySpend, tenant_id: UUID, worst: str = "0.4", cap: str = "1") -> str | None:
    key = f"test:{uuid4()}"
    taken = spend.take(
        tenant_id=tenant_id,
        key=key,
        provider="anthropic",
        model_id=HAIKU_MODEL_ID,
        worst_usd=Decimal(worst),
        cap_usd=Decimal(cap),
        metadata={"prompt_version": HAIKU_PROMPT_VERSION},
    )
    return key if taken else None


def _yesterday(tenant_id: UUID) -> None:
    with admin_session() as session:
        session.execute(
            text(
                "UPDATE consumption_ledger SET created_at = created_at - interval '1 day'"
                " WHERE tenant_id = :t"
            ),
            {"t": tenant_id},
        )


def _ledger_rows(tenant_id: UUID) -> list[ConsumptionLedger]:
    with tenant_session(tenant_id) as session:
        return list(session.scalars(select(ConsumptionLedger)))


def test_waiting_calls_hold_their_worst_cost_until_the_next_local_day() -> None:
    tenant_id, _ = _fresh_tenant_with_connection()
    other, _ = _fresh_tenant_with_connection()
    spend = DailySpend("comment-sentiment")

    first = _take(spend, tenant_id)
    assert first and _take(spend, tenant_id)
    assert _take(spend, tenant_id) is None
    assert len(_ledger_rows(tenant_id)) == 2
    assert _take(spend, other)  # its own cap
    assert _take(DailySpend("another-operation"), tenant_id)

    spend.give_back(tenant_id=tenant_id, key=first)
    assert _take(spend, tenant_id) and _take(spend, tenant_id) is None
    _yesterday(tenant_id)
    assert _take(spend, tenant_id)


def test_calls_at_the_same_time_never_pass_the_cap() -> None:
    tenant_id, _ = _fresh_tenant_with_connection()
    with ThreadPoolExecutor(8) as pool:
        taken = list(
            pool.map(
                lambda _: _take(DailySpend("comment-sentiment"), tenant_id, "0.1", "0.35"), range(8)
            )
        )
    assert sum(key is not None for key in taken) == 3


def _seed_comments(tenant_id: UUID, connection_id: UUID, texts: list[str]) -> list[UUID]:
    from qualify_api.inbox.models import Message, Thread

    with tenant_session(tenant_id) as session:
        thread = Thread(
            tenant_id=tenant_id,
            connection_id=connection_id,
            channel="comment",
            external_thread_id=f"media-{uuid4()}",
            status="open",
        )
        session.add(thread)
        session.flush()
        rows = [
            Message(
                tenant_id=tenant_id,
                thread_id=thread.id,
                connection_id=connection_id,
                external_message_id=f"c-{uuid4()}",
                direction="inbound",
                text=body,
                shape_version="ig-comment-shapes-1.0.0",
            )
            for body in texts
        ]
        session.add_all(rows)
        session.flush()
        return [row.id for row in rows]


def _comments(claude: FakeClaude, cap: str = "0.10") -> SentimentService:
    return SentimentService(
        repository=PostgresSentimentRepository(),
        version=current_analysis_version(),
        provider=_provider(claude, cap),
    )


def _results(tenant_id: UUID, model: Any = CommentSentimentResult) -> list[Any]:
    with tenant_session(tenant_id) as session:
        found = list(session.scalars(select(model)))
        session.expunge_all()
        return found


def test_a_comment_row_says_which_model_and_prompt_made_it() -> None:
    tenant_id, connection_id = _fresh_tenant_with_connection()
    ids = _seed_comments(tenant_id, connection_id, ["qué rico", "mm"])
    claude = FakeClaude([entry(1, confidence=0.65), entry(2, confidence=0.65)])
    service = _comments(claude)

    first = service.analyze_pending_comments(tenant_id=tenant_id, connection_id=connection_id)
    again = service.analyze_pending_comments(tenant_id=tenant_id, connection_id=connection_id)

    assert (first.new_results, again.comments_checked, len(claude.requests)) == (2, 0, 1)
    rows = _results(tenant_id)
    assert {(r.detector_version, r.model_id, r.model_revision, r.label, r.score) for r in rows} == {
        (HAIKU_DETECTOR_VERSION, HAIKU_MODEL_ID, ANSWERED_BY, "POS", 0.65)
    }
    assert HAIKU_PROMPT_VERSION in HAIKU_DETECTOR_VERSION

    (paid,) = _ledger_rows(tenant_id)
    assert (paid.operation, paid.model_id) == (haiku.SENTIMENT_FEATURE, HAIKU_MODEL_ID)
    assert paid.cost_usd > 0

    with tenant_session(tenant_id) as session:
        thread_id = session.scalar(text("SELECT thread_id FROM messages LIMIT 1"))
    listed = service._repository.list_comments_for_thread(
        tenant_id=tenant_id,
        connection_id=connection_id,
        thread_id=thread_id,
        version=service._version,
        sentiment_filter=None,
        search=None,
        cursor=None,
    )
    assert {c.message_id: c.uncertain for c in listed} == dict.fromkeys(ids, True)


def test_a_legacy_label_stays_alone_and_feeds_one_reply_candidate() -> None:
    tenant_id, connection_id = _fresh_tenant_with_connection()
    (message_id,) = _seed_comments(tenant_id, connection_id, ["qué rico"])
    repo = PostgresSentimentRepository()
    version = current_analysis_version()
    (legacy,) = version.also_current
    stored = {
        "tenant_id": tenant_id,
        "connection_id": connection_id,
        "message_id": message_id,
        "source_id": "c",
        "label": "POS",
        "score": 0.6,
    }
    assert repo.record_sentiment_result(version=legacy, **stored)
    assert not repo.record_sentiment_result(version=version, model_revision=ANSWERED_BY, **stored)

    claude = FakeClaude()
    summary = _comments(claude).analyze_pending_comments(
        tenant_id=tenant_id, connection_id=connection_id
    )
    assert summary.comments_checked == 0 and claude.requests == []
    assert len(_results(tenant_id)) == 1
    candidates = PostgresReplyRepository().list_reply_candidates(
        tenant_id=tenant_id,
        connection_id=connection_id,
        sentiment_version=version,
        intent_version=None,
    )
    assert [c.message_id for c in candidates] == [message_id]


def test_another_revision_of_the_alias_is_not_a_second_row() -> None:
    tenant_id, connection_id = _fresh_tenant_with_connection()
    (message_id,) = _seed_comments(tenant_id, connection_id, ["qué rico"])
    repo = PostgresSentimentRepository()
    written = [
        repo.record_sentiment_result(
            tenant_id=tenant_id,
            connection_id=connection_id,
            message_id=message_id,
            source_id="c",
            version=current_analysis_version(),
            label="POS",
            score=0.9,
            model_revision=revision,
        )
        for revision in ("claude-haiku-5-5-a", "claude-haiku-5-5-b")
    ]
    assert written == [True, False] and len(_results(tenant_id)) == 1


def test_a_comment_is_paid_three_times_at_most_and_others_still_go() -> None:
    tenant_id, connection_id = _fresh_tenant_with_connection()
    _seed_comments(tenant_id, connection_id, ["imposible"])
    claude = FakeClaude(*[[] for _ in range(3)])
    service = _comments(claude)
    for _ in range(5):
        service.analyze_pending_comments(tenant_id=tenant_id, connection_id=connection_id)
    assert len(claude.requests) == 3

    _seed_comments(tenant_id, connection_id, ["qué rico"])
    summary = service.analyze_pending_comments(tenant_id=tenant_id, connection_id=connection_id)
    assert summary.new_results == 1 and len(claude.requests) == 4


def test_a_spent_cap_leaves_comments_pending_until_tomorrow() -> None:
    tenant_id, connection_id = _fresh_tenant_with_connection()
    _seed_comments(tenant_id, connection_id, ["a"])
    timeout = anthropic.APITimeoutError(request=httpx2.Request("POST", "https://x"))
    # The worst cost of the unanswered call is all the cap holds.
    _comments(FakeClaude(timeout), "0.004").analyze_pending_comments(
        tenant_id=tenant_id, connection_id=connection_id
    )
    (waiting,) = _ledger_rows(tenant_id)
    assert waiting.cost_usd == 0
    assert Decimal("0.002") < Decimal(waiting.extra_metadata[RESERVED_USD]) <= Decimal("0.004")

    claude = FakeClaude()
    service = _comments(claude, "0.004")
    today = service.analyze_pending_comments(tenant_id=tenant_id, connection_id=connection_id)
    assert (today.new_results, claude.requests) == (0, [])
    _yesterday(tenant_id)
    tomorrow = service.analyze_pending_comments(tenant_id=tenant_id, connection_id=connection_id)
    assert tomorrow.new_results == 1


def test_mentions_store_the_same_provenance_and_show_doubt() -> None:
    tenant_id, connection_id = _fresh_tenant_with_connection()
    other, other_connection = _fresh_tenant_with_connection()
    repo = PostgresMentionsRepository()
    _add(repo, tenant_id, connection_id, "a")
    _add(repo, tenant_id, connection_id, "b")
    _add(repo, other, other_connection, "de otro negocio")
    claude = FakeClaude([entry(1, "neu", confidence=0.5), entry(2, "neg", confidence=0.5)])
    version = current_version("mentions-text-1.0.0")
    service = MentionSentimentService(repository=repo, version=version, provider=_provider(claude))

    assert service.analyze_pending_mentions(tenant_id=tenant_id).new_results == 2
    assert "de otro negocio" not in claude.requests[0]["messages"][0]["content"]
    rows = _results(tenant_id, MentionSentimentResult)
    assert {(r.detector_version, r.model_id, r.model_revision) for r in rows} == {
        (HAIKU_DETECTOR_VERSION, HAIKU_MODEL_ID, ANSWERED_BY)
    }
    page = repo.list_mentions_page(
        tenant_id=tenant_id, version=version, query=MentionQuery(), page=1
    )
    assert {r.sentiment_state: r.sentiment_uncertain for r in page.rows} == {
        "NEU": True,
        "NEG": False,
    }
    assert _results(other, MentionSentimentResult) == []


@pytest.mark.parametrize(("label", "score", "unsure"), [("POS", 0.6, True), ("POS", 0.9, False)])
def test_the_reply_queue_says_whether_the_tone_was_sure(
    label: str, score: float, unsure: bool
) -> None:
    tenant_id, connection_id = _fresh_tenant_with_connection()
    (message_id,) = _seed_comments(tenant_id, connection_id, ["qué rico"])
    version = current_analysis_version()
    assert PostgresSentimentRepository().record_sentiment_result(
        tenant_id=tenant_id,
        connection_id=connection_id,
        message_id=message_id,
        source_id="c",
        version=version,
        label=label,
        score=score,
        model_revision=ANSWERED_BY,
    )
    replies = PostgresReplyRepository()
    (candidate,) = replies.list_reply_candidates(
        tenant_id=tenant_id,
        connection_id=connection_id,
        sentiment_version=version,
        intent_version=None,
    )
    replies.create_draft(
        tenant_id=tenant_id,
        connection_id=connection_id,
        candidate=candidate,
        gate_reason="ok",
        generator_version="test",
        generated_text="¡Gracias!",
    )
    (draft,) = replies.list_pending_drafts(tenant_id=tenant_id, connection_id=connection_id)
    assert draft.sentiment_uncertain is unsure


@pytest.mark.parametrize("error", [lambda: api_error(400), timeout], ids=["400", "timeout"])
def test_a_poison_comment_is_called_six_times_at_most_and_the_rest_get_their_label(
    error: Any,
) -> None:
    tenant_id, connection_id = _fresh_tenant_with_connection()
    _seed_comments(tenant_id, connection_id, ["VENENO", *(f"rico {n}" for n in range(6))])
    claude, clock = Poison(error), Clock()
    service = _comments(claude)  # type: ignore[arg-type]
    service._provider.pause = clock.pause

    for _ in range(9):
        service.analyze_pending_comments(tenant_id=tenant_id, connection_id=connection_id)
        clock.next_sweep()

    assert len(_results(tenant_id)) == 6
    rows = _ledger_rows(tenant_id)
    unanswered = [r for r in rows if "unanswered" in r.extra_metadata]
    assert len(unanswered) == 6
    # A refused call holds no money; one that timed out may have been billed.
    held = [r for r in unanswered if "reserved" in r.extra_metadata]
    assert len(held) == (0 if "not_billed" in unanswered[0].extra_metadata else 6)
    assert (error is timeout) == bool(held)
    last = service.analyze_pending_comments(tenant_id=tenant_id, connection_id=connection_id)
    assert last.comments_checked == 0


def test_a_poison_mention_ends_as_failed_and_an_edited_one_starts_again() -> None:
    tenant_id, connection_id = _fresh_tenant_with_connection()
    repo = PostgresMentionsRepository()
    mention_id = _add(repo, tenant_id, connection_id, "VENENO")
    claude, clock = Poison(lambda: api_error(400)), Clock()
    provider = _provider(claude)  # type: ignore[arg-type]
    provider.pause = clock.pause
    version = current_version("mentions-text-1.0.0")
    service = MentionSentimentService(repository=repo, version=version, provider=provider)

    for _ in range(12):
        service.analyze_pending_mentions(tenant_id=tenant_id)
        clock.next_sweep()

    assert len(claude.requests) == 12  # each one with the fixed text after it
    page = repo.list_mentions_page(
        tenant_id=tenant_id, version=version, query=MentionQuery(), page=1
    )
    assert [r.sentiment_state for r in page.rows] == [SENTIMENT_ERROR]

    with tenant_session(tenant_id) as session:
        session.execute(
            text("UPDATE mentions SET caption = 'VENENO otra vez' WHERE id = :id"),
            {"id": mention_id},
        )
    service.analyze_pending_mentions(tenant_id=tenant_id)
    assert len(claude.requests) == 14


def test_mentions_survive_an_outage_with_no_try_lost() -> None:
    tenant_id, connection_id = _fresh_tenant_with_connection()
    repo = PostgresMentionsRepository()
    _add(repo, tenant_id, connection_id, "rico")
    claude, clock = Down(timeout), Clock()
    provider = _provider(claude, cap="5")  # type: ignore[arg-type]
    provider.pause = clock.pause
    service = MentionSentimentService(
        repository=repo, version=current_version("mentions-text-1.0.0"), provider=provider
    )
    for _ in range(9):
        assert service.analyze_pending_mentions(tenant_id=tenant_id).failed == 0
        clock.next_sweep()
    claude.error, claude.answers = None, []
    assert service.analyze_pending_mentions(tenant_id=tenant_id).new_results == 1


def test_the_manual_pass_over_mentions_and_the_sweep_share_a_lock_and_a_bound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant_id, connection_id = _fresh_tenant_with_connection()
    repo = PostgresMentionsRepository()
    for n in range(3):
        _add(repo, tenant_id, connection_id, f"rico {n}")
    monkeypatch.setattr(mentions_composition, "SENTIMENT_SWEEP_BATCH", 2)
    monkeypatch.setattr(mentions_composition, "instagram_tenant_ids", lambda: (tenant_id,))
    claude = FakeClaude()
    before = seam._source
    seam.configure_sentiment_provider(lambda: _provider(claude))
    try:
        key = mentions_composition.mention_analysis_lock_key(tenant_id)
        with PostgresAdvisoryLock().hold(tenant_id=tenant_id, key=key) as held:
            assert held
            with pytest.raises(sentiment_composition.AnalysisBusy):
                mentions_composition.analyze_pending_mentions(tenant_id=tenant_id)
            swept = mentions_composition.sweep_pending_mention_sentiment()
            assert (swept.new_results, swept.tenants_errored) == (0, 0)
        assert claude.requests == []
        assert mentions_composition.analyze_pending_mentions(tenant_id=tenant_id).new_results == 2
        assert mentions_composition.sweep_pending_mention_sentiment().new_results == 1
    finally:
        seam.configure_sentiment_provider(before)


def test_the_manual_pass_takes_the_automatic_ones_lock_and_bound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both pay for the same comments: never at once, and never a whole backlog."""
    tenant_id, connection_id = _fresh_tenant_with_connection()
    _seed_comments(tenant_id, connection_id, ["rico"] * 3)
    monkeypatch.setattr(sentiment_composition, "ANALYSIS_BATCH", 2)
    before = seam._source
    seam.configure_sentiment_provider(lambda: _provider(FakeClaude()))
    try:
        ids = {"tenant_id": tenant_id, "connection_id": connection_id}
        with PostgresAdvisoryLock().hold(tenant_id=tenant_id, key=lock_key(connection_id)) as held:
            assert held
            with pytest.raises(sentiment_composition.AnalysisBusy):
                sentiment_composition.analyze_connection_now(**ids)
        assert sentiment_composition.analyze_connection_now(**ids).new_results == 2
    finally:
        seam.configure_sentiment_provider(before)
