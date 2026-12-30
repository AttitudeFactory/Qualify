"""The Haiku sentiment provider and its settings (m-24854496), offline: Claude is a fake
client and the daily spend an in-memory one."""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Iterator
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import anthropic
import httpx2
import pytest

from qualify_api.claude_tools import (
    CAPPED_INPUT_TOKENS,
    Attribution,
    turn_input_ceiling,
    worst_turn_usd,
)
from qualify_api.comment_analysis import composition as analysis
from qualify_api.comment_analysis.runner import CommentAnalysisRunner
from qualify_api.intent import classifier as intent_classifier
from qualify_api.planner.locks import MemoryExecutionLock
from qualify_api.replies import comment_sentiment as haiku
from qualify_api.replies import composition as replies_composition
from qualify_api.replies.triage import (
    SYSTEM_PROMPT,
    SYSTEM_PROMPT_CONFIDENCE,
    SYSTEM_PROMPT_SENTIMENT,
    TRIAGE_TOOL,
)
from qualify_api.sentiment import provider as seam
from qualify_api.sentiment.composition import current_analysis_version
from qualify_api.sentiment.provider import SentimentLabel, SentimentPaused, comment_ref
from qualify_api.sentiment.repository import AnalysisVersion, MemorySentimentRepository
from qualify_api.sentiment.service import SentimentService
from qualify_api.sentiment.versions import (
    HAIKU_DETECTOR_VERSION,
    HAIKU_MODEL_ID,
    HAIKU_PROMPT_VERSION,
)

TENANT = UUID("e0000000-0000-4000-8000-0000000000a1")
OTHER = UUID("e0000000-0000-4000-8000-0000000000a2")
CONNECTION = UUID("c0000000-0000-4000-8000-0000000000a1")
ANSWERED_BY = "claude-haiku-5-5-20261101"

_REQUEST = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")


def entry(n: int, sentiment: str = "pos", **changes: Any) -> dict[str, Any]:
    return {
        "id": n,
        "sentiment": sentiment,
        "kind": "praise",
        "needs_reply": False,
        "confidence": 0.8,
        **changes,
    }


class FakeClaude:
    """`answers` per call: a list of entries, an exception, or `None` for no tool call.
    When they run out, every comment is positive."""

    def __init__(self, *answers: Any, stop_reason: str = "tool_use") -> None:
        self.answers = list(answers)
        self.stop_reason = stop_reason
        self.requests: list[dict[str, Any]] = []
        self.messages = self

    def __call__(self, _key: str) -> FakeClaude:
        return self

    def create(self, **kwargs: Any) -> Any:
        self.requests.append(kwargs)
        texts = kwargs["messages"][0]["content"].splitlines()[1:]
        answer = self.answers.pop(0) if self.answers else [entry(i + 1) for i in range(len(texts))]
        if isinstance(answer, Exception):
            raise answer
        block = SimpleNamespace(
            type="tool_use", id="t1", name=TRIAGE_TOOL, input={"results": answer}
        )
        return SimpleNamespace(
            id=f"msg_{uuid4()}",
            model=ANSWERED_BY,
            stop_reason=self.stop_reason,
            usage=SimpleNamespace(input_tokens=1_500, output_tokens=300),
            content=[SimpleNamespace(type="text", text="no") if answer is None else block],
        )


class FakeSpend:
    """`DailySpend` in memory: `calls` reservations fit."""

    def __init__(self, calls: int = 100) -> None:
        self.left = calls
        self.taken: list[tuple[UUID, Decimal]] = []
        self.given_back: list[str] = []
        self.unusable: list[tuple[UUID, tuple[str, ...]]] = []

    def take(self, *, tenant_id: UUID, worst_usd: Decimal, **_kw: Any) -> bool:
        if self.left == 0:
            return False
        self.left -= 1
        self.taken.append((tenant_id, worst_usd))
        return True

    def give_back(self, *, tenant_id: UUID, key: str) -> None:
        self.given_back.append(key)

    def mark_unusable(self, *, tenant_id: UUID, key: str, refs: Any) -> None:
        self.unusable.append((tenant_id, tuple(refs)))

    def unusable_counts(self, *, tenant_id: UUID, prompt_version: str) -> dict[str, int]:
        assert prompt_version == HAIKU_PROMPT_VERSION
        found: dict[str, int] = {}
        for tenant, refs in self.unusable:
            for ref in refs if tenant == tenant_id else ():
                found[ref] = found.get(ref, 0) + 1
        return found


def provider(claude: FakeClaude, *, calls: int = 100) -> tuple[Any, FakeSpend]:
    spend = FakeSpend(calls)
    return (
        haiku.HaikuCommentSentiment(
            "key", Decimal("0.10"), claude, spend=spend, pause=haiku._Pause()
        ),
        spend,
    )


def classify(p: Any, texts: list[str]) -> list[SentimentLabel | None]:
    return p.classify_batch(texts, tenant_id=TENANT, refs=[f"comment:{t}" for t in texts])


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for name in (haiku.PROVIDER_ENV, haiku.CAP_ENV):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("QUALIFY_ANTHROPIC_API_KEY", "test-key")
    haiku._warn_once.cache_clear()
    haiku._cap_logged.clear()
    before = seam._source
    yield
    seam.configure_sentiment_provider(before)
    haiku._warn_once.cache_clear()


# --- settings ---------------------------------------------------------------------------------


@pytest.mark.parametrize("value", [None, "", "  ", "off", "OFF"])
def test_it_is_off_by_default_and_silent(
    value: str | None, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv(haiku.CAP_ENV, "0.10")
    if value is not None:
        monkeypatch.setenv(haiku.PROVIDER_ENV, value)
    assert haiku.provider_from_env() is None
    assert not caplog.records


def test_an_unknown_provider_is_off_and_said_once(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv(haiku.PROVIDER_ENV, "robertuito")
    monkeypatch.setenv(haiku.CAP_ENV, "0.10")
    assert haiku.provider_from_env() is None and haiku.provider_from_env() is None
    assert len(caplog.records) == 1


@pytest.mark.parametrize("cap", [None, "", "0", "-1", "mucho", "nan", "Infinity"])
def test_without_a_valid_cap_nothing_is_paid(
    cap: str | None, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv(haiku.PROVIDER_ENV, "haiku")
    if cap is not None:
        monkeypatch.setenv(haiku.CAP_ENV, cap)
    assert haiku.provider_from_env() is None
    assert haiku.CAP_ENV in caplog.text


def test_without_a_key_it_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(haiku.PROVIDER_ENV, "haiku")
    monkeypatch.setenv(haiku.CAP_ENV, "0.10")
    monkeypatch.delenv("QUALIFY_ANTHROPIC_API_KEY")
    assert haiku.provider_from_env() is None


def test_it_turns_on_and_off_without_a_restart_of_the_wiring(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    analysis.install_sentiment_provider()
    assert seam.configured_sentiment_provider() is None
    monkeypatch.setenv(haiku.PROVIDER_ENV, " Haiku ")
    monkeypatch.setenv(haiku.CAP_ENV, "0.10")
    found = seam.configured_sentiment_provider()
    assert isinstance(found, haiku.HaikuCommentSentiment) and found.cap_usd == Decimal("0.10")
    monkeypatch.setenv(haiku.PROVIDER_ENV, "off")
    assert seam.configured_sentiment_provider() is None


# --- one call ---------------------------------------------------------------------------------


def _system(request: dict[str, Any]) -> str:
    return "".join(block["text"] for block in request["system"])


def test_it_asks_with_the_prompt_that_was_measured() -> None:
    claude = FakeClaude()
    classify(provider(claude)[0], ["a"])
    assert _system(claude.requests[0]) == SYSTEM_PROMPT_SENTIMENT
    # SENT-HAIKU-001 measured this exact text: another one needs its own version and measure.
    assert (
        hashlib.sha256(SYSTEM_PROMPT_SENTIMENT.encode()).hexdigest()
        == "e63be8fda27046eadf53a3fcdff3c5e0cb837002cd28982f3f6ae53d7986fc57"
    )
    assert HAIKU_PROMPT_VERSION == "atender4a.3-conf"
    assert HAIKU_PROMPT_VERSION in HAIKU_DETECTOR_VERSION


def test_replies_and_intent_keep_their_own_prompts_with_sentiment_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(haiku.PROVIDER_ENV, "haiku")
    monkeypatch.setenv(haiku.CAP_ENV, "0.10")
    haiku.install()
    rule = "Casos que se confunden"
    assert rule in SYSTEM_PROMPT_SENTIMENT
    assert rule not in SYSTEM_PROMPT and rule not in SYSTEM_PROMPT_CONFIDENCE

    claude = FakeClaude()
    triager: Any = replies_composition.comment_triager()
    triager.client_factory = claude
    (triage,) = triager.triage(["hola"], attribution=Attribution(tenant_id=TENANT, feature="t"))
    assert triage is not None and triage.prompt_version == "atender4a.1"
    assert _system(claude.requests[0]) == SYSTEM_PROMPT
    items = claude.requests[0]["tools"][0]["input_schema"]["properties"]["results"]["items"]
    assert "confidence" not in items["properties"]
    assert rule not in intent_classifier.SYSTEM_PROMPT


def test_labels_carry_the_confidence_and_the_model_that_answered() -> None:
    claude = FakeClaude([entry(2, "neg", confidence=0.4), entry(1), entry(3, "neu")])
    p, spend = provider(claude)

    assert classify(p, ["a", "b", "c"]) == [
        SentimentLabel("POS", 0.8, ANSWERED_BY),
        SentimentLabel("NEG", 0.4, ANSWERED_BY),
        SentimentLabel("NEU", 0.8, ANSWERED_BY),
    ]
    assert len(claude.requests) == 1 and claude.requests[0]["model"] == HAIKU_MODEL_ID
    assert spend.unusable == []


def test_the_reservation_covers_the_whole_request() -> None:
    claude = FakeClaude()
    p, spend = provider(claude)
    classify(p, ["¿precio?"] * 25)

    (request,) = claude.requests
    bound, _ = turn_input_ceiling(
        "".join(block["text"] for block in request["system"]),
        request["messages"],
        request["tools"],
    )
    assert spend.taken == [(TENANT, worst_turn_usd(HAIKU_MODEL_ID, bound, request["max_tokens"]))]
    assert spend.taken[0][1] < Decimal("0.01")


def test_missing_malformed_and_repeated_items_only_cost_themselves_a_try() -> None:
    answer = [
        entry(1),
        entry(2, "genial"),
        entry(3, confidence=None),
        entry(1, "neg"),
        entry(99),
        "basura",
    ]
    p, spend = provider(FakeClaude(answer))

    labels = classify(p, ["a", "b", "c", "d"])

    assert labels == [SentimentLabel("POS", 0.8, ANSWERED_BY), None, None, None]
    assert spend.unusable == [(TENANT, ("comment:b", "comment:c", "comment:d"))]


@pytest.mark.parametrize(
    "claude",
    [
        FakeClaude(None),
        FakeClaude("no es una lista"),
        FakeClaude(stop_reason="refusal"),
        FakeClaude(stop_reason="max_tokens"),
    ],
    ids=["no tool call", "malformed", "refusal", "cut"],
)
def test_a_paid_answer_that_is_no_use_costs_every_text_a_try(claude: FakeClaude) -> None:
    p, spend = provider(claude)
    assert classify(p, ["a", "b"]) == [None, None]
    assert spend.unusable == [(TENANT, ("comment:a", "comment:b"))]
    assert not p.pause.active


def test_a_request_too_long_to_price_is_not_sent() -> None:
    claude = FakeClaude()
    p, spend = provider(claude)
    assert classify(p, ["x" * CAPPED_INPUT_TOKENS]) == [None]
    assert claude.requests == [] and spend.taken == []


def test_no_answer_pauses_every_business_and_costs_no_text_a_try(
    caplog: pytest.LogCaptureFixture,
) -> None:
    claude = FakeClaude(anthropic.APITimeoutError(request=_REQUEST))
    p, spend = provider(claude)
    with pytest.raises(SentimentPaused):
        classify(p, ["secreto del cliente"])
    with pytest.raises(SentimentPaused):
        p.classify_batch(["a"], tenant_id=OTHER, refs=["comment:a"])

    assert len(claude.requests) == 1
    # It may have been billed: the reservation is not given back.
    assert spend.unusable == [] and spend.given_back == []
    assert "secreto" not in caplog.text


def test_a_request_claude_refused_gives_its_reservation_back() -> None:
    refused = anthropic.APIStatusError(
        "x", response=httpx2.Response(429, request=_REQUEST), body=None
    )
    p, spend = provider(FakeClaude(refused))
    with pytest.raises(SentimentPaused):
        classify(p, ["a"])
    assert len(spend.given_back) == 1


def test_the_pause_ends_by_itself() -> None:
    now = [0.0]
    pause = haiku._Pause(monotonic=lambda: now[0])
    assert not pause.active
    pause.start()
    assert pause.active
    now[0] = haiku._PAUSE_SECONDS
    assert not pause.active


def test_a_spent_cap_stops_this_business_only_and_is_logged_once(
    caplog: pytest.LogCaptureFixture,
) -> None:
    claude = FakeClaude()
    p, _ = provider(claude, calls=0)
    for _ in range(3):
        with pytest.raises(SentimentPaused):
            classify(p, ["a"])
    assert claude.requests == [] and not p.pause.active
    assert len([r for r in caplog.records if "cap" in r.getMessage()]) == 1


def test_the_real_client_never_retries_by_itself() -> None:
    client = haiku._client("test-key")
    assert client.max_retries == 0 and client.timeout == haiku._TIMEOUT_SECONDS


# --- a pass over comments ---------------------------------------------------------------------


def _service(claude: FakeClaude, comments: int, **kw: Any) -> tuple[SentimentService, Any, Any]:
    repo = MemorySentimentRepository()
    for n in range(comments):
        repo.seed_message(
            message_id=uuid4(), connection_id=CONNECTION, source_id=f"c{n}", text=f"rico {n}"
        )
    p, spend = provider(claude, **kw)
    version = current_analysis_version()
    return SentimentService(repository=repo, version=version, provider=p), repo, spend


def test_a_pass_batches_records_and_never_pays_twice() -> None:
    claude = FakeClaude()
    service, repo, _ = _service(claude, 60)

    first = service.analyze_pending_comments(tenant_id=TENANT, connection_id=CONNECTION)
    again = service.analyze_pending_comments(tenant_id=TENANT, connection_id=CONNECTION)

    assert (first.new_results, again.comments_checked) == (60, 0)
    assert len(claude.requests) == 3
    assert {key[1:] for key in repo._results} == {
        (HAIKU_DETECTOR_VERSION, "owned-comments-0.1.0", HAIKU_MODEL_ID, ANSWERED_BY)
    }


@pytest.mark.parametrize(
    ("label", "confidence", "uncertain"),
    [("pos", 0.69, True), ("neu", 0.2, True), ("pos", 0.7, False), ("neg", 0.1, False)],
)
def test_an_unsure_label_is_told_apart_and_a_complaint_is_never_hidden(
    label: str, confidence: float, uncertain: bool
) -> None:
    claude = FakeClaude([entry(1, label, confidence=confidence)])
    service, repo, _ = _service(claude, 1)
    service.analyze_pending_comments(tenant_id=TENANT, connection_id=CONNECTION)

    (((_, detector, *_), (stored, score)),) = repo._results.items()
    assert (stored, score) == (label.upper(), confidence)
    version = current_analysis_version()
    assert version.is_uncertain(stored, score, detector) is uncertain
    # The threshold was measured on Haiku's confidence, not on the retired model's score.
    assert not version.is_uncertain(stored, score, version.also_current[0].detector_version)


def test_the_cap_stops_the_pass_and_the_next_day_goes_on() -> None:
    claude = FakeClaude()
    service, _, spend = _service(claude, 60, calls=1)

    today = service.analyze_pending_comments(tenant_id=TENANT, connection_id=CONNECTION)
    still = service.analyze_pending_comments(tenant_id=TENANT, connection_id=CONNECTION)
    spend.left = 100
    tomorrow = service.analyze_pending_comments(tenant_id=TENANT, connection_id=CONNECTION)

    assert [s.new_results for s in (today, still, tomorrow)] == [25, 0, 35]
    assert today.failed == still.failed == 0


def test_a_comment_without_a_usable_answer_is_paid_three_times_at_most() -> None:
    claude = FakeClaude(*[[] for _ in range(10)])
    service, _, _ = _service(claude, 1)
    for _ in range(6):
        service.analyze_pending_comments(tenant_id=TENANT, connection_id=CONNECTION)
    assert len(claude.requests) == 3


def test_the_labels_of_the_retired_model_count_and_are_not_paid_again() -> None:
    claude = FakeClaude()
    service, repo, _ = _service(claude, 2)
    version = current_analysis_version()
    old = repo.list_pending_for_analysis(
        tenant_id=TENANT, connection_id=CONNECTION, version=version
    )[0]
    (legacy,) = version.also_current
    repo.record_sentiment_result(
        tenant_id=TENANT,
        connection_id=CONNECTION,
        message_id=old.message_id,
        source_id=old.source_id,
        version=legacy,
        label="NEG",
        score=0.7,
    )

    summary = service.analyze_pending_comments(tenant_id=TENANT, connection_id=CONNECTION)

    assert (summary.comments_checked, summary.new_results) == (1, 1)
    counts = service.global_sentiment_summary(tenant_id=TENANT, connection_id=CONNECTION)
    assert (counts.positive, counts.negative, counts.not_analyzed) == (1, 1, 0)


def test_the_retired_version_is_the_one_its_rows_hold() -> None:
    from qualify_models.sentiment import DETECTOR_VERSION, MODEL_ID
    from qualify_models.social.ig_comments import OWNED_COMMENTS_PIPELINE_VERSION

    assert current_analysis_version().also_current == (
        AnalysisVersion(
            detector_version=DETECTOR_VERSION,
            pipeline_version=OWNED_COMMENTS_PIPELINE_VERSION,
            model_id=MODEL_ID,
            model_revision=None,
        ),
    )


@pytest.mark.parametrize("calls", [0, 100], ids=["cap spent", "Claude down"])
def test_a_sentiment_that_cannot_run_leaves_intent_and_queries_alone(calls: int) -> None:
    claude = FakeClaude(anthropic.APITimeoutError(request=_REQUEST))
    service, _, _ = _service(claude, 3, calls=calls)
    ran: list[str] = []

    def sentiment(tenant_id: UUID, connection_id: UUID, limit: int) -> int:
        return service.analyze_pending_comments(
            tenant_id=tenant_id, connection_id=connection_id, limit=limit
        ).new_results

    report = CommentAnalysisRunner(
        sentiment=sentiment,
        intent=lambda *_: ran.append("intent") or 4,
        open_followups=lambda *_: ran.append("followups") or 1,
        lock=MemoryExecutionLock(),
        sentiment_unavailable=(),
        intent_unavailable=(),
    ).analyze_connection(tenant_id=TENANT, connection_id=CONNECTION)

    assert ran == ["intent", "followups"]
    assert (report.sentiment_new, report.intent_new) == (0, 4)
    assert not report.errored


def test_without_settings_the_production_pass_never_builds_a_client(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def must_not(*_args: object, **_kw: object) -> None:
        raise AssertionError("a client was built while sentiment is off")

    monkeypatch.setattr(haiku, "_client", must_not)
    monkeypatch.setattr(analysis, "_intent_pass", lambda *_: 0)
    monkeypatch.setattr(analysis, "_followups_pass", lambda *_: 0)
    with caplog.at_level(logging.INFO):
        report = analysis.build_runner(lock=MemoryExecutionLock()).analyze_connection(
            tenant_id=TENANT, connection_id=CONNECTION
        )
    assert report.sentiment_new == 0 and not report.errored


def test_refs_name_the_comment_and_never_its_text() -> None:
    message_id = uuid4()
    assert comment_ref(message_id) == f"comment:{message_id}"
