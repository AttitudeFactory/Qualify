"""The shared plumbing for every Claude tool run in Qualify — one place for the client,
the per-turn request, usage accounting, the consumption ledger and the strict tool shape.
Every `qualify_api` Claude call goes through `create_turn` (or `messages_create`), and
each answered call is booked to the business and function its REQUIRED `Attribution`
names (m-24955649) — `test_claude_attribution.py` walks every caller.

API facts pinned from the `claude-api` skill (2026-09) and Anthropic's Sonnet 5.6 and
Haiku 5.5 migration guides (read 2026-12-21), not from memory:

- Model ids are the bare aliases (`claude-haiku-5-5`, `claude-sonnet-5-6`), never dated.
- Tools are `strict: true` (arguments checked against the schema; see the last stop reason
  below).
- `effort` lives in `output_config`. Sonnet 5.6 always thinks and rejects a forced
  `tool_choice`, so a config with an effort gets `tool_choice: auto` and the caller checks
  the expected tool was called; a forced tool is used only by a config without effort
  (Haiku 5.5 accepts it and skips thinking). No sampling parameters are sent (Sonnet 5.6
  rejects them).
- A refusal is an HTTP 200 with `stop_reason == "refusal"`: checked before `content`. So is
  `"schema_enforcement_failed"` (Sonnet 5.6 and Opus 5.6, strict tools and
  `output_config.format`): the output does not match the schema, and no tool call from that
  answer may run.
- 16000 is the ceiling the SDK accepts for `max_tokens` without streaming.
- The client is always built with an explicit `api_key` (`QUALIFY_ANTHROPIC_API_KEY`):
  the no-arg constructor would fall back to ambient credentials and bill the wrong
  account.

Every `messages.create` goes through `messages_create`, which records it as one Langfuse
generation (docs/plan-observabilidad-langfuse.md §5) — a no-op without LANGFUSE_* keys.
The caller's function is the trace (`observability.traced`); each turn nests in it.
"""

from __future__ import annotations

import json
import logging
import os
import random
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from decimal import ROUND_FLOOR, ROUND_HALF_EVEN, Decimal
from typing import TYPE_CHECKING, Any
from uuid import UUID

from qualify_shared import observability

from qualify_api.privacy import mask_phones

if TYPE_CHECKING:
    from qualify_api.consumption.daily_cap import DailySpend

API_KEY_ENV = "QUALIFY_ANTHROPIC_API_KEY"

#: The non-streaming `max_tokens` ceiling (larger values make the SDK demand streaming).
MAX_NON_STREAMING_TOKENS = 16000

#: The stop reason of an answer that never matched its schema (an HTTP 200, like a refusal):
#: its content may be cut or absent and no tool call from it may run.
SCHEMA_FAILED_STOP_REASON = "schema_enforcement_failed"

#: $ per million tokens (input, output), from the `claude-api` skill's model table
#: (cached 2026-06-24; Haiku 5.5 added 2026-10-08; Opus 5.5 and Sonnet 5.5 2026-10-13) and,
#: for Sonnet 5.6 and Opus 5.6, the official pricing page (read 2026-12-21).
#: Reported per run (`CallStats.cost_usd`, Langfuse) and the base of the Alta prefill's
#: cost cap (`qualify_api.meegle.prefill`). Haiku 5.5 is its <=100K-token-prompt card
#: ($0.50 / $2.50 above that); no Qualify prompt comes near it. Rows of models no longer
#: called stay: they price what is already recorded and the copy call's fallback targets.
PRICES: dict[str, tuple[float, float]] = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-haiku-4-5": (1.0, 5.0),
    "claude-sonnet-5-6": (2.0, 10.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-sonnet-5": (2.0, 10.0),
    "claude-opus-5-6": (4.0, 20.0),
    "claude-opus-5-5": (4.0, 20.0),
    "claude-opus-5": (5.0, 25.0),
}

#: $ per million cache-read tokens ("Cache hits and refreshes"). Not one multiplier: 0.1x
#: input on most models, 0.05x on Opus 5.6, Opus 5.5, Sonnet 5.6 and Sonnet 5.5. Source:
#: the official pricing table, https://platform.claude.com/docs/en/about-claude/pricing
#: (read 2026-10-25, m-24852539; the 5.6 rows 2026-12-21) — every row below checked
#: against it. The `claude-api` skill (cached 2026-10-06) still says $0.20 for Sonnet 5.5;
#: the live page's $0.10 wins.
CACHE_READ_PRICES: dict[str, float] = {
    "claude-haiku-5-5": 0.01,
    "claude-haiku-4-5": 0.10,
    "claude-sonnet-5-6": 0.10,
    "claude-sonnet-5-5": 0.10,
    "claude-sonnet-5": 0.20,
    "claude-opus-5-6": 0.20,
    "claude-opus-5-5": 0.20,
    "claude-opus-5": 0.50,
}

#: Cache writes cost 1.25x the input rate with the 5-minute TTL (2x with 1 hour). Every
#: `cache_control` this module sends is the default 5-minute `ephemeral`, so writes are
#: priced at 1.25x (same source as `CACHE_READ_PRICES`).
CACHE_WRITE_MULTIPLIER = 1.25

ClientFactory = Callable[[str], Any]


class ClaudeToolError(RuntimeError):
    """The run could not produce a usable answer (refusal, truncation, no final tool).
    `stats` is what the run spent before it failed (every turn that got an answer), when
    the raiser knew it — a caller's books stay exact without guessing."""

    def __init__(self, *args: object, stats: CallStats | None = None) -> None:
        super().__init__(*args)
        self.stats = stats


class BudgetExhausted(ClaudeToolError):
    """The run's `DollarMeter` cannot pay for the next turn even with the least useful
    output: the turn is not made — nothing is sent."""


class DailyCapReached(ClaudeToolError):
    """The next call does not fit in what is left of today's cap (`CappedMessages`): nothing
    is sent."""


class MissingAPIKey(ClaudeToolError):
    """`QUALIFY_ANTHROPIC_API_KEY` is not set — callers fall back to their rule path."""


class SchemaNotMatched(ClaudeToolError):
    """The answer never matched its schema (`SCHEMA_FAILED_STOP_REASON`): a fault of that
    one generation, so the same request may work if it is sent again."""


@dataclass(frozen=True)
class ModelConfig:
    model_id: str
    #: `output_config.effort` — None sends none, and the run then forces its tool
    #: (`forced_or_auto`): Haiku 5.5 accepts a forced tool call and skips thinking on it
    #: (Haiku 4.5 rejects `effort` altogether). Sonnet 5.6 and Opus 5.6 reject a forced
    #: tool call, so their configs always name an effort.
    effort: str | None = None

    @property
    def label(self) -> str:
        return f"{self.model_id}@{self.effort}" if self.effort else self.model_id

    @property
    def thinks(self) -> bool:
        return self.effort is not None


@dataclass(frozen=True)
class CallStats:
    """Provenance and cost of one run (every turn summed) — recorded with the answer."""

    model_id: str
    model_revision: str | None
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int = 0
    turns: int = 0
    tool_calls: int = 0
    cache_creation_tokens: int = 0

    @property
    def cost_usd(self) -> float:
        """Every token at its own rate (`cost_breakdown`); 0.0 for an unpriced model."""
        return sum(
            cost_breakdown(
                self.model_id,
                input_tokens=self.input_tokens,
                output_tokens=self.output_tokens,
                cache_read_tokens=self.cache_read_tokens,
                cache_creation_tokens=self.cache_creation_tokens,
            ).values()
        )


def cost_breakdown(
    model_id: str,
    *,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_creation_tokens: int = 0,
) -> dict[str, float]:
    """USD per token kind — uncached input, cache reads, cache writes, output: the one
    pricing behind both `CallStats.cost_usd` and the Langfuse cost details. Empty when
    the model has no price (refuse to guess)."""
    if model_id not in PRICES or model_id not in CACHE_READ_PRICES:
        return {}
    price_in, price_out = PRICES[model_id]
    return {
        "input": input_tokens * price_in / 1_000_000,
        "cache_read": cache_read_tokens * CACHE_READ_PRICES[model_id] / 1_000_000,
        "cache_creation": cache_creation_tokens * price_in * CACHE_WRITE_MULTIPLIER / 1_000_000,
        "output": output_tokens * price_out / 1_000_000,
    }


# --------------------------------------------------------------------------------------
# The consumption interceptor (m-24955649): every paid call booked to a business
# --------------------------------------------------------------------------------------

#: The price sheet `PRICES` / `CACHE_READ_PRICES` mirror (`qualify_creative/pricing_data/
#: v13.json`, the Anthropic entries; a test pins that they agree). Recorded on every row as
#: its provenance, so a `cost_usd` stays reproducible after Anthropic reprices.
PRICING_TABLE_VERSION = "v13"

_logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Attribution:
    """Who pays for a Claude call and for which function (m-24955649) — REQUIRED by
    `create_turn` and `messages_create`, with no default, so no caller can forget it.

    `tenant_id` is the business (RLS key of the ledger row), `brand_id` the brand when
    the caller knows it, `feature` the product function the monthly report groups by
    (`wa-suggest`, `alta-prefill`…), `prompt_version` the prompt/pipeline provenance. A
    call no business pays for (a shared analysis, an offline eval) says so explicitly
    with `Attribution.no_business` — the ONLY way to build one without a tenant (the
    constructor refuses `tenant_id=None`, so a «sin negocio» booking is always a visible,
    greppable decision): it is still booked — «sin negocio» — never lost."""

    tenant_id: UUID | None
    feature: str
    brand_id: UUID | None = None
    prompt_version: str | None = None
    #: The publication the call is about, when there is one.
    draft_id: UUID | None = None
    #: The ledger row this call already has (`consumption.reserve`): its answer completes it.
    reserved_key: str | None = None

    def __post_init__(self) -> None:
        if not self.feature or not self.feature.strip():
            raise ValueError("Attribution.feature is required")
        if self.tenant_id is None:
            raise ValueError("Attribution needs a tenant: use Attribution.no_business(...)")

    @classmethod
    def no_business(cls, feature: str, *, prompt_version: str | None = None) -> Attribution:
        """A call charged to no business on purpose — booked «sin negocio»."""
        if not feature or not feature.strip():
            raise ValueError("Attribution.feature is required")
        made = object.__new__(cls)  # past __post_init__'s tenant check, on purpose
        for name, value in (
            ("tenant_id", None),
            ("feature", feature),
            ("brand_id", None),
            ("prompt_version", prompt_version),
            ("draft_id", None),
            ("reserved_key", None),
        ):
            object.__setattr__(made, name, value)
        return made

    @property
    def sin_negocio(self) -> bool:
        return self.tenant_id is None

    def versioned(self, prompt_version: str | None) -> Attribution:
        """The same attribution carrying the caller's prompt version (kept when set)."""
        if self.prompt_version or not prompt_version:
            return self
        if self.tenant_id is None:
            return Attribution.no_business(self.feature, prompt_version=prompt_version)
        return replace(self, prompt_version=prompt_version)


@dataclass(frozen=True)
class ClaudeConsumption:
    """One paid `messages.create`, as the interceptor books it."""

    attribution: Attribution
    model_id: str
    model_revision: str | None
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_creation_tokens: int
    cost_usd: Decimal
    priced: bool
    pricing_table_version: str = PRICING_TABLE_VERSION
    #: The answer's own id (`msg_…`): the row's idempotency key, so a retried write of
    #: the same answer is dropped (`ON CONFLICT DO NOTHING`), never booked twice.
    response_id: str | None = None

    @property
    def idempotency_key(self) -> str | None:
        return f"anthropic:{self.response_id}" if self.response_id else None


ConsumptionSink = Callable[[ClaudeConsumption], None]

#: Where `messages_create` books each paid call. `None` = the Postgres ledger
#: (`ledger_sink`). The repo-wide conftest installs an offline recorder, so no test
#: reaches a database; a test that checks the booking reads that recorder.
_consumption_sink: ConsumptionSink | None = None


def configure_consumption_sink(sink: ConsumptionSink | None) -> None:
    global _consumption_sink
    _consumption_sink = sink


def ledger_sink(record: ClaudeConsumption) -> None:
    """The production sink: one `consumption_ledger` row through `record_consumption`
    (a `tenant_session`, so RLS checks the tenant). «Sin negocio» has no tenant to write
    under (the table's `tenant_id` is NOT NULL, RLS-keyed): it is logged as a WARNING with
    every field of the row — the record a monthly grep of the logs sums."""
    attribution = record.attribution
    metadata: dict[str, Any] = {
        "model_revision": record.model_revision,
        "prompt_version": attribution.prompt_version,
    }
    if attribution.draft_id is not None:
        metadata["draft_id"] = str(attribution.draft_id)
    if not record.priced:
        metadata["unpriced"] = True
    if attribution.tenant_id is None:
        _logger.warning(
            "claude consumption sin negocio: feature=%s model=%s revision=%s "
            "prompt_version=%s input=%d output=%d cache_read=%d cache_creation=%d "
            "cost_usd=%s pricing=%s",
            attribution.feature,
            record.model_id,
            record.model_revision,
            attribution.prompt_version,
            record.input_tokens,
            record.output_tokens,
            record.cache_read_tokens,
            record.cache_creation_tokens,
            record.cost_usd,
            record.pricing_table_version,
        )
        return
    from qualify_api.consumption import (  # noqa: PLC0415 — DB layer
        ANTHROPIC,
        complete_reserved,
        record_now,
    )

    if attribution.reserved_key is not None and complete_reserved(
        tenant_id=attribution.tenant_id,
        idempotency_key=attribution.reserved_key,
        metadata={**metadata, "response_id": record.response_id},
        input_tokens=record.input_tokens,
        output_tokens=record.output_tokens,
        cache_read_tokens=record.cache_read_tokens,
        cache_creation_tokens=record.cache_creation_tokens,
        cost_usd=record.cost_usd,
        pricing_table_version=record.pricing_table_version,
    ):
        return

    # Synchronous on purpose (m-24955649 review): one short INSERT in its own
    # `tenant_session` right after the answer, so the row exists the moment the call is
    # paid — no background thread to lose it on a worker restart. It never raises into
    # the owner's action: `_book_consumption` catches and logs any failure at ERROR.
    record_now(
        tenant_id=attribution.tenant_id,
        brand_id=attribution.brand_id,
        operation=attribution.feature,
        provider=ANTHROPIC,
        model_id=record.model_id,
        input_tokens=record.input_tokens,
        output_tokens=record.output_tokens,
        cache_read_tokens=record.cache_read_tokens,
        cache_creation_tokens=record.cache_creation_tokens,
        cost_usd=record.cost_usd,
        metadata=metadata,
        pricing_table_version=record.pricing_table_version,
        idempotency_key=record.idempotency_key,
    )


def _response_id(response: Any) -> str | None:
    value = getattr(response, "id", None)
    return value if isinstance(value, str) and value else None


def _book_consumption(
    attribution: Attribution, model_id: str, response: Any, usage: Mapping[str, int]
) -> None:
    """Book one answered `messages.create` (it billed, whatever its `stop_reason`). Never
    raises into the owner's action: a sink failure is logged at ERROR with its traceback
    and the call goes on."""
    try:
        parts = cost_breakdown(
            model_id,
            input_tokens=usage.get("input", 0),
            output_tokens=usage.get("output", 0),
            cache_read_tokens=usage.get("cache_read", 0),
            cache_creation_tokens=usage.get("cache_creation", 0),
        )
        if not parts:
            _logger.warning("claude consumption: %s has no price, booked at 0 USD", model_id)
        record = ClaudeConsumption(
            attribution=attribution,
            model_id=model_id,
            model_revision=getattr(response, "model", None),
            input_tokens=int(usage.get("input", 0)),
            output_tokens=int(usage.get("output", 0)),
            cache_read_tokens=int(usage.get("cache_read", 0)),
            cache_creation_tokens=int(usage.get("cache_creation", 0)),
            cost_usd=_usd(sum(parts.values())) if parts else Decimal(0),
            priced=bool(parts),
            response_id=_response_id(response),
        )
        (_consumption_sink or ledger_sink)(record)
    except Exception:  # noqa: BLE001 — the answer is paid for; losing the row is logged
        _logger.error(
            "claude consumption NOT booked: feature=%s tenant=%s model=%s",
            attribution.feature,
            attribution.tenant_id,
            model_id,
            exc_info=True,
        )


# --------------------------------------------------------------------------------------
# The dollar meter (m-24854322): a run's spend bounded per TURN, not per call
# --------------------------------------------------------------------------------------

#: The least output a turn is sent with: below it a thinking model cannot reach its tool
#: call, so a lowered turn would only pay for a truncation.
MIN_TURN_OUTPUT_TOKENS = 512
#: Tokens added to the first turn's byte count: the tool-use system prompt the API adds
#: around `tools` and the per-message framing, neither of which is in the request bytes.
FIRST_TURN_MARGIN_TOKENS = 1_000

#: Money is booked to the nano-dollar: every price x token count is exact at 9 decimals,
#: so rounding there only removes float noise, never a real fraction.
_NANO = Decimal("0.000000001")


def _usd(value: float) -> Decimal:
    return Decimal(repr(value)).quantize(_NANO, rounding=ROUND_HALF_EVEN)


def worst_turn_usd(model_id: str, input_tokens: int, max_tokens: int) -> Decimal | None:
    """The most one turn can bill: every input token as a 5-minute cache WRITE (the
    dearest an input token can be: x1.25) and `max_tokens` of output, through
    `cost_breakdown`. None for an unpriced model (refuse to guess)."""
    parts = cost_breakdown(
        model_id, input_tokens=0, output_tokens=max_tokens, cache_creation_tokens=input_tokens
    )
    if not parts:
        return None
    return _usd(sum(parts.values()))


def billed_usd(model_id: str, usage: Any) -> Decimal | None:
    """What a turn's `usage` bills, every token at its own rate; None when unpriced."""
    parts = cost_breakdown(
        model_id,
        input_tokens=getattr(usage, "input_tokens", 0) or 0,
        output_tokens=getattr(usage, "output_tokens", 0) or 0,
        cache_read_tokens=getattr(usage, "cache_read_input_tokens", 0) or 0,
        cache_creation_tokens=getattr(usage, "cache_creation_input_tokens", 0) or 0,
    )
    if not parts:
        return None
    return _usd(sum(parts.values()))


@dataclass
class DollarMeter:
    """What one run may spend in USD, and what it spent — every Claude turn and every
    other paid unit (ScrapeCreators credits, `charge`) in ONE balance.

    Before each turn `fit_turn` prices the worst the turn can bill (`worst_turn_usd` over
    `turn_input_ceiling`) and RESERVES it: if it fits, the turn goes as asked; if it fits
    only with less output, `max_tokens` is lowered to what fits (`lowered_turns`); if not
    even `MIN_TURN_OUTPUT_TOKENS` fit, the turn is refused (`BudgetExhausted`,
    `refused_turns`) and nothing is sent. `settle_turn` swaps the reservation for what
    the answer billed — or keeps the whole reservation as spent when no answer came (a
    timeout may still have billed). A billed turn above its reservation is booked anyway
    and counted in `overruns` (the input bound was wrong; tests pin 0)."""

    limit_usd: Decimal
    spent_usd: Decimal = Decimal(0)
    reserved_usd: Decimal = Decimal(0)
    refused_turns: int = 0
    lowered_turns: int = 0
    overruns: int = 0
    #: (what, usd) of every booking, in order.
    entries: list[tuple[str, Decimal]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.limit_usd = Decimal(str(self.limit_usd))

    @property
    def remaining_usd(self) -> Decimal:
        return self.limit_usd - self.spent_usd - self.reserved_usd

    def charge(self, usd: Decimal, *, what: str = "") -> None:
        """Book a non-Claude cost (a ScrapeCreators credit) BEFORE it is incurred; raises
        `BudgetExhausted` — and books nothing — when it does not fit."""
        usd = Decimal(str(usd))
        if usd > self.remaining_usd:
            raise BudgetExhausted(f"{what or 'charge'} of {usd} USD does not fit the meter")
        self.spent_usd += usd
        self.entries.append((what, usd))

    def fit_turn(self, model_id: str, input_tokens: int, max_tokens: int) -> tuple[int, Decimal]:
        """`(allowed_max_tokens, reservation)` for a turn whose prompt is at most
        `input_tokens`; the reservation is held until `settle_turn`."""
        worst = worst_turn_usd(model_id, input_tokens, max_tokens)
        if worst is None:
            self.refused_turns += 1
            raise BudgetExhausted(f"{model_id} has no price: the turn cannot be bounded")
        allowed = max_tokens
        if worst > self.remaining_usd:
            input_only = worst_turn_usd(model_id, input_tokens, 0) or Decimal(0)
            per_output = Decimal(repr(PRICES[model_id][1])) / Decimal(1_000_000)
            room = self.remaining_usd - input_only
            allowed = 0
            if room > 0:
                allowed = int((room / per_output).to_integral_value(rounding=ROUND_FLOOR))
            allowed = min(allowed, max_tokens)
            # rounding to the nano-dollar: step down until the reservation fits
            while allowed >= MIN_TURN_OUTPUT_TOKENS:
                worst = worst_turn_usd(model_id, input_tokens, allowed) or worst
                if worst <= self.remaining_usd:
                    break
                allowed -= 1
            if allowed < MIN_TURN_OUTPUT_TOKENS:
                self.refused_turns += 1
                raise BudgetExhausted(
                    f"{model_id}: {self.remaining_usd} USD left does not pay a turn of "
                    f"{input_tokens} input tokens"
                )
            self.lowered_turns += 1
        self.reserved_usd += worst
        return allowed, worst

    def settle_turn(self, model_id: str, reserved: Decimal, usage: Any | None) -> Decimal:
        """Release `reserved` and book what the turn billed (`usage`), or the whole
        reservation when there is no usage (no answer came). Returns what was booked."""
        self.reserved_usd -= reserved
        billed = billed_usd(model_id, usage) if usage is not None else None
        booked = reserved if billed is None else billed
        if booked > reserved:
            self.overruns += 1
        self.spent_usd += booked
        self.entries.append((f"claude:{model_id}", booked))
        return booked

    def as_document(self) -> dict[str, Any]:
        return {
            "limit_usd": str(self.limit_usd),
            "spent_usd": str(self.spent_usd),
            "refused_turns": self.refused_turns,
            "lowered_turns": self.lowered_turns,
            "overruns": self.overruns,
        }


@dataclass(frozen=True)
class TurnBound:
    """What `turn_input_ceiling` needs of the previous turn of the same run."""

    #: The input bound that turn was priced with.
    ceiling: int
    #: Its billed prompt (input + cache read + cache write); 0 when unknown.
    billed_prompt: int
    #: Its billed output (the assistant content the next turn carries back).
    output: int
    #: The request bytes it counted (`request_bytes`).
    sent_bytes: int


def _jsonable(value: Any) -> Any:
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        return dump()
    return str(value)


def request_bytes(system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> int:
    """UTF-8 bytes of what a turn sends, WITHOUT the assistant messages (their tokens are
    the previous turns' billed output, counted as such). A token is never shorter than
    one byte, so bytes bound tokens from above."""
    sent = {
        "system": system,
        "tools": tools,
        "messages": [m for m in messages if m.get("role") != "assistant"],
    }
    blob = json.dumps(sent, ensure_ascii=False, default=_jsonable)
    return len(blob.encode("utf-8"))


def turn_input_ceiling(
    system: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    previous: TurnBound | None = None,
) -> tuple[int, int]:
    """`(input_token_bound, request_bytes)` of the next turn. The first turn: its bytes
    + `FIRST_TURN_MARGIN_TOKENS`. A later turn: the LARGER of the previous turn's billed
    prompt and its own bound (a turn that under-reports its input must never lower the
    next bound — a property test pins it), plus the previous output, plus the bytes
    added since."""
    sent = request_bytes(system, messages, tools)
    if previous is None:
        return sent + FIRST_TURN_MARGIN_TOKENS, sent
    added = max(0, sent - previous.sent_bytes)
    base = max(previous.billed_prompt, previous.ceiling)
    return base + previous.output + added, sent


def api_key_from_env() -> str:
    key = os.environ.get(API_KEY_ENV, "").strip()
    if not key:
        raise MissingAPIKey(f"{API_KEY_ENV} is not set")
    return key


def default_client(api_key: str) -> Any:
    """Anthropic itself: every call goes straight to api.anthropic.com."""
    import anthropic  # lazy: optional dependency (`qualify-creative[llm]`)

    return anthropic.Anthropic(api_key=api_key)


def not_billed(exc: Exception) -> bool:
    """Claude never got the request, or refused it with an HTTP error that is no timeout."""
    import anthropic  # noqa: PLC0415 — lazy, like `default_client`
    import httpx2  # noqa: PLC0415 — the SDK's own HTTP stack: its errors are not `httpx`'s

    if isinstance(exc, anthropic.APIStatusError):
        return exc.status_code >= 400 and exc.status_code not in (408, 504)
    return isinstance(exc, anthropic.APIConnectionError) and isinstance(
        exc.__cause__, (httpx2.ConnectError, httpx2.ConnectTimeout)
    )


# --------------------------------------------------------------------------------------
# The daily cap (m-24854496): automatic calls priced and reserved BEFORE they leave
# --------------------------------------------------------------------------------------

#: The longest prompt `PRICES` holds for: above it Haiku 5.5 bills another card, so a longer
#: request has no known worst cost and is not sent under a cap.
CAPPED_INPUT_TOKENS = 100_000


def daily_spend(feature: str) -> DailySpend:
    """Today's spend of `feature` per business, on the consumption ledger."""
    from qualify_api.consumption.daily_cap import DailySpend  # noqa: PLC0415 — DB layer

    return DailySpend(feature)


class CappedMessages:
    """`client.messages` whose every `create` first takes its worst cost from the day's cap
    (`consumption.daily_cap`). Raises `DailyCapReached` or `BudgetExhausted` with nothing
    sent. For ONE call: the attribution's `reserved_key` is that call's ledger row. The
    client must not retry by itself, or a retry would spend money nobody reserved."""

    def __init__(
        self, messages: Any, *, spend: DailySpend, attribution: Attribution, cap_usd: Decimal
    ) -> None:
        if attribution.tenant_id is None or attribution.reserved_key is None:
            raise ValueError("a capped call needs a business and a reserved_key")
        self._messages, self._spend, self._cap_usd = messages, spend, cap_usd
        self._tenant_id = attribution.tenant_id
        self._key = attribution.reserved_key
        self._prompt_version = attribution.prompt_version
        #: Claude answered, so the call was billed whatever the answer is worth.
        self.answered = False
        #: The call has its ledger row. False after an error: the ledger failed, not Claude.
        self.reserved = False
        #: The most the call can cost, once it is known.
        self.worst_usd: Decimal | None = None

    def create(self, **kwargs: Any) -> Any:
        model_id = kwargs["model"]
        ceiling, _sent = turn_input_ceiling(
            _system_text(kwargs.get("system") or ""), kwargs["messages"], kwargs.get("tools") or []
        )
        worst = worst_turn_usd(model_id, ceiling, kwargs["max_tokens"])
        if worst is None or ceiling > CAPPED_INPUT_TOKENS:
            raise BudgetExhausted(f"{model_id}: no known worst cost for this request")
        self.worst_usd = worst
        if not self._spend.take(
            tenant_id=self._tenant_id,
            key=self._key,
            provider="anthropic",
            model_id=model_id,
            worst_usd=worst,
            cap_usd=self._cap_usd,
            metadata={"prompt_version": self._prompt_version},
        ):
            raise DailyCapReached("the daily cap is reached")
        self.reserved = True
        try:
            response = self._messages.create(**kwargs)
        except Exception as exc:
            if not_billed(exc):
                self._give_back()
            raise
        self.answered = True
        return response

    def _give_back(self) -> None:
        try:
            self._spend.give_back(tenant_id=self._tenant_id, key=self._key)
        except Exception as exc:  # noqa: BLE001 — stays reserved; Claude's error is the news
            _logger.warning("daily cap: reservation not given back: %s", type(exc).__name__)


@dataclass
class Meter:
    """Usage summed over every turn of one run."""

    config: ModelConfig
    revision: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read: int = 0
    cache_creation: int = 0
    turns: int = 0
    tool_calls: int = 0
    #: The last metered turn's bound (`turn_input_ceiling`), for the next one.
    last_bound: TurnBound | None = None

    def add(self, response: Any) -> None:
        self.turns += 1
        self.revision = getattr(response, "model", None) or self.revision
        usage = response.usage
        self.input_tokens += usage.input_tokens
        self.output_tokens += usage.output_tokens
        self.cache_read += getattr(usage, "cache_read_input_tokens", 0) or 0
        self.cache_creation += getattr(usage, "cache_creation_input_tokens", 0) or 0

    def stats(self) -> CallStats:
        return CallStats(
            self.config.model_id,
            self.revision,
            self.input_tokens,
            self.output_tokens,
            self.cache_read,
            self.turns,
            self.tool_calls,
            self.cache_creation,
        )


#: Content blocks that carry a tenant's file — replaced by a marker before tracing.
_FILE_BLOCKS = frozenset({"image", "document"})


def _traceable(value: Any) -> Any:
    """What Langfuse may see of a request or an answer: every image or document block (a
    brief's PDF, a logo, a brandboard page) becomes a marker — base64 without a `data:`
    prefix would slip past the generic masking — and every phone number in a text is
    masked (`qualify_api.privacy.mask_phones`, m-24854323: bios and captions carry them,
    and the full number never leaves the tenant)."""
    if isinstance(value, str):
        return mask_phones(value)
    if isinstance(value, list):
        return [_traceable(item) for item in value]
    if isinstance(value, dict):
        if value.get("type") in _FILE_BLOCKS:
            source = value.get("source") if isinstance(value.get("source"), dict) else {}
            return {"type": value["type"], "omitted": True, "media_type": source.get("media_type")}
        return {key: _traceable(item) for key, item in value.items()}
    return value


def _response_blocks(response: Any) -> list[dict[str, Any]]:
    """The answer as text and tool calls; thinking blocks are left out (empty by default,
    and never the user's business)."""
    out: list[dict[str, Any]] = []
    for block in getattr(response, "content", None) or ():
        kind = getattr(block, "type", None)
        if kind == "text":
            out.append({"type": "text", "text": block.text})
        elif kind == "tool_use":
            out.append({"type": "tool_use", "name": block.name, "input": block.input})
    return out


def _usage_tokens(response: Any) -> dict[str, int]:
    """The response's tokens per kind, under the keys Langfuse prices."""
    usage = response.usage
    return {
        "input": usage.input_tokens,
        "output": usage.output_tokens,
        "cache_read": getattr(usage, "cache_read_input_tokens", 0) or 0,
        "cache_creation": getattr(usage, "cache_creation_input_tokens", 0) or 0,
    }


def _token_cost(model_id: str, tokens: Mapping[str, int]) -> dict[str, float]:
    """The price per kind from `cost_breakdown` — the same keys as the tokens, so Langfuse
    prices each kind and the total equals `CallStats.cost_usd`."""
    return cost_breakdown(
        model_id,
        input_tokens=tokens["input"],
        output_tokens=tokens["output"],
        cache_read_tokens=tokens["cache_read"],
        cache_creation_tokens=tokens["cache_creation"],
    )


def _system_text(system: Any) -> Any:
    """The system prompt as plain text: `create_turn` sends it as a cached text block."""
    if isinstance(system, list):
        return "\n\n".join(block.get("text", "") for block in system if isinstance(block, dict))
    return system


class Deadline:
    """One time budget shared by the turns that receive it (m-25382874): each attempt gets
    the lesser of `attempt_seconds` and what is left, and the retries are made here so that
    their waits count too. The client handed in must not retry by itself
    (`with_options(max_retries=0)`): the SDK's retries know nothing of a deadline. The SDK
    applies the timeout to each network phase, not to the whole request."""

    #: The SDK's own default.
    MAX_RETRIES = 2

    def __init__(
        self,
        seconds: float,
        attempt_seconds: float,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._at = clock() + seconds
        self._attempt_seconds = attempt_seconds
        self._clock, self._sleep = clock, sleep

    def left(self) -> float:
        return self._at - self._clock()

    def create(self, client: Any, kwargs: Mapping[str, Any]) -> Any:
        """`client.messages.create(**kwargs)` inside the time left. A retry whose wait does
        not fit is not made: the last error is raised."""
        import anthropic  # noqa: PLC0415 — lazy: optional dependency

        attempt = 0
        while True:
            seconds = min(self._attempt_seconds, self.left())
            timeout = anthropic.Timeout(seconds, connect=min(5.0, seconds))
            try:
                return client.messages.create(**kwargs, timeout=timeout)
            except Exception as exc:
                wait = _retry_wait(exc, attempt)
                if wait is None or attempt >= self.MAX_RETRIES or wait >= self.left():
                    raise
                self._sleep(wait)
                attempt += 1


def _retry_wait(exc: Exception, attempt: int) -> float | None:
    """Seconds to wait before trying again, or None: the SDK's retry policy (connection
    errors and timeouts, 408, 409, 429, 5xx, its `x-should-retry` and `retry-after`)."""
    import anthropic  # noqa: PLC0415

    headers: Mapping[str, str] = {}
    if isinstance(exc, anthropic.APIStatusError):
        headers = exc.response.headers
        verdict = headers.get("x-should-retry")
        transient = exc.status_code in (408, 409, 429) or exc.status_code >= 500
        if verdict == "false" or (verdict != "true" and not transient):
            return None
    elif not isinstance(exc, anthropic.APIConnectionError):
        return None
    for name, unit in (("retry-after-ms", 1000.0), ("retry-after", 1.0)):
        try:
            asked = float(headers.get(name, "")) / unit
        except ValueError:
            continue
        if asked > 0:
            return asked
    return min(0.5 * 2**attempt, 8.0) * (1 - 0.25 * random.random())


def messages_create(
    client: Any,
    config: ModelConfig,
    *,
    attribution: Attribution,
    deadline: Deadline | None = None,
    **kwargs: Any,
) -> Any:
    """`client.messages.create(**kwargs)`, recorded as one Langfuse generation: the
    request (files replaced by markers), the answer, the tokens and their price. A
    refusal, a truncation or a schema failure is marked on it; the caller still decides
    what it means.

    THE interceptor of m-24955649: every answered call is booked to `attribution` (the
    consumption ledger, `_book_consumption`) — the one point every paid Claude call of
    `qualify_api` passes through."""
    with observability.generation(
        "claude",
        model=config.model_id,
        input={
            "system": _traceable(_system_text(kwargs.get("system"))),
            "messages": _traceable(kwargs.get("messages")),
            "tools": [tool.get("name") for tool in kwargs.get("tools") or ()],
        },
        metadata={"effort": config.effort, "max_tokens": kwargs.get("max_tokens")},
    ) as observation:
        if deadline is None:
            response = client.messages.create(**kwargs)
        else:  # its retries stay under this one generation, booking and reservation
            response = deadline.create(client, kwargs)
        model = getattr(response, "model", None) or config.model_id
        try:
            usage = _usage_tokens(response)
        except Exception:  # noqa: BLE001 — an odd usage object is still traced
            usage = {}
        try:
            # apart from the tokens: an unpriced model loses its cost, never its usage
            cost = _token_cost(config.model_id, usage) if usage else {}
        except Exception:  # noqa: BLE001
            cost = {}
        if usage:
            _book_consumption(attribution, config.model_id, response, usage)
        else:
            _logger.error(
                "claude consumption NOT booked: no usage on the answer (feature=%s)",
                attribution.feature,
            )
        observation.finish(
            output=_traceable(_response_blocks(response)),
            model=model,
            usage=usage,
            cost=cost,
            metadata={"stop_reason": response.stop_reason},
        )
        if response.stop_reason in ("refusal", "max_tokens", SCHEMA_FAILED_STOP_REASON):
            observation.fail(ClaudeToolError(f"stop_reason={response.stop_reason}"))
        return response


def create_turn(
    client: Any,
    config: ModelConfig,
    meter: Meter,
    *,
    system: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    tool_choice: dict[str, Any],
    max_tokens: int,
    attribution: Attribution,
    budget: DollarMeter | None = None,
    input_ceiling: int | None = None,
    deadline: Deadline | None = None,
    cache_history: bool = False,
) -> Any:
    """One `messages.create` with the stable system prompt cached, metered, and a
    refusal, truncation or schema failure turned into `ClaudeToolError` before `content`
    is read.

    With a `budget` (the Alta prefill, m-24854322) the turn is priced first
    (`DollarMeter.fit_turn` over `turn_input_ceiling`): it goes as asked, with a lower
    `max_tokens`, or not at all (`BudgetExhausted`: nothing is sent). Its reservation is
    settled with what it billed, or kept whole when the call raised. Every error raised
    here carries the run's `stats` so far. Without a budget nothing changes.

    `input_ceiling` replaces the byte bound of the prompt when the caller measured it
    (`messages.count_tokens`): an image or a PDF travels as base64, whose bytes say
    nothing useful about its tokens (m-24936840). Only for a fresh single-turn request.

    `attribution` (required, m-24955649) is who pays and for what: the call is booked in
    the consumption ledger by `messages_create`.

    `deadline` bounds the call and its retries in time (`Deadline`).

    `cache_history` adds the API's top-level automatic `cache_control`, which caches up to
    the last block, so the next turn of a tool loop reads this turn's history back. Only
    for loops: a single-shot call would pay the 1.25x cache write on its unique tail and
    never read it."""
    reservation: Decimal | None = None
    sent = ceiling = 0
    if budget is not None:
        if input_ceiling is not None:
            ceiling, sent = input_ceiling, 0
        else:
            ceiling, sent = turn_input_ceiling(system, messages, tools, meter.last_bound)
        try:
            max_tokens, reservation = budget.fit_turn(config.model_id, ceiling, max_tokens)
        except BudgetExhausted as exc:
            exc.stats = meter.stats()
            raise
    kwargs: dict[str, Any] = {
        "model": config.model_id,
        "max_tokens": max_tokens,
        "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        "messages": messages,
        "tools": tools,
        "tool_choice": tool_choice,
    }
    if cache_history:
        kwargs["cache_control"] = {"type": "ephemeral"}
    if config.effort:
        kwargs["output_config"] = {"effort": config.effort}
    try:
        response = messages_create(
            client, config, attribution=attribution, deadline=deadline, **kwargs
        )
    except BaseException:
        if budget is not None and reservation is not None:
            budget.settle_turn(config.model_id, reservation, None)
        raise
    if budget is not None and reservation is not None:
        usage = getattr(response, "usage", None)
        budget.settle_turn(config.model_id, reservation, usage)
        meter.last_bound = TurnBound(
            ceiling=ceiling,
            billed_prompt=_billed_prompt(usage),
            output=int(getattr(usage, "output_tokens", 0) or 0),
            sent_bytes=sent,
        )
    meter.add(response)
    if response.stop_reason == "refusal":
        raise ClaudeToolError(f"{config.model_id} refused the request", stats=meter.stats())
    if response.stop_reason == "max_tokens":
        raise ClaudeToolError(f"{config.model_id} hit max_tokens={max_tokens}", stats=meter.stats())
    if response.stop_reason == SCHEMA_FAILED_STOP_REASON:
        raise SchemaNotMatched(
            f"{config.model_id} answer did not match the schema ({SCHEMA_FAILED_STOP_REASON})",
            stats=meter.stats(),
        )
    return response


def _billed_prompt(usage: Any) -> int:
    return int(
        (getattr(usage, "input_tokens", 0) or 0)
        + (getattr(usage, "cache_read_input_tokens", 0) or 0)
        + (getattr(usage, "cache_creation_input_tokens", 0) or 0)
    )


def tool_uses(response: Any) -> list[Any]:
    return [b for b in response.content if getattr(b, "type", None) == "tool_use"]


def strict_tool(name: str, description: str, properties: dict[str, Any]) -> dict[str, Any]:
    """A `strict: true` tool whose every property is required and nothing else is
    allowed — the shape strict tool use needs."""
    return {
        "name": name,
        "description": description,
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": properties,
            "required": list(properties),
            "additionalProperties": False,
        },
    }


def forced_or_auto(config: ModelConfig, tool_name: str) -> dict[str, Any]:
    """Force `tool_name` on a model without thinking; `auto` on a thinking one (the
    caller checks the tool was called)."""
    return {"type": "auto"} if config.thinks else {"type": "tool", "name": tool_name}
