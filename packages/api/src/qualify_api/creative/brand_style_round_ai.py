"""The paid side of the rounds of brand styles (m-25042555): the `brand_style_round` jobs of
`creative-worker`. The rules are `brand_style_rounds`; the prompt is
`qualify_creative.brand_system.proposals`.

One job, three steps of the runner:

- `submit` — ONE Claude call for the whole round. Before it: the switch again, the logo and
  the photos read and measured, the quote against the round's hard guard (US$0.50) and the
  brand's monthly budget, and the render being up. The answer goes to R2 before anything reads it;
- `poll` — one candidate per poll, so the job's lease is renewed between them: the validator,
  the words (`brand_style_texts`), the drawing of its three samples and the render gate. The one
  that passes is stored as an `ai_proposal` version, never activated; the rest is written down
  with its reasons;
- `finish` — at least one candidate stored: `ready`, with as many as there are. None: `failed`.
  A second call is never made to complete a round.

**Never paid twice.** `vendor_request_started_at` is written BEFORE the call. A later claim that
finds it goes on from the stored answer and the candidates already settled; with no answer
stored, the quote is booked as our cost and the round fails. Only an answer that says nothing was
created clears the stamp: the service being busy waits up to `BUSY_WINDOW`, any other refusal
fails the round at no cost.

**The money.** `claude_tools.messages_create` books every answered call in the consumption
ledger; a call whose answer was lost is booked here with its quote. Both also go to
`creative_usage_events` (`paid_by=platform`) and the brand's monthly spend, once per round. No
creation is taken.

**The render being down** never discards a candidate: the poll fails and is tried again for
`DRAW_WINDOW` after the call; then the round ends with what it has."""

from __future__ import annotations

import base64
import io
import json
import logging
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_DOWN, Decimal
from typing import Any, Final, NoReturn, Protocol
from uuid import UUID, uuid5

from qualify_creative.adapters.byteplus_ark import VendorBusy
from qualify_creative.brand_system.compile import compile_to_v0
from qualify_creative.brand_system.library import LIBRARY_VERSION
from qualify_creative.brand_system.proposals import (
    CUTOUT_FRAMES,
    LOGO_OPAQUE,
    SAMPLE_PIECES,
    SYSTEM,
    proposals_text,
    split_proposals,
)
from qualify_creative.brand_system.render_gate import PieceReport, check_render
from qualify_creative.brand_system.validator import validate_v1
from qualify_creative.logo_shape import (
    ImageUnreadable,
    PreparedLogo,
    image_size,
    image_type,
    prepare_logo,
    small_jpeg,
)
from qualify_creative.render.brand_still import (
    BrandStillJobFailed,
    BrandStillRefused,
    BrandStillRequest,
    ComposedBrandStill,
    compose_brand_still,
)
from qualify_creative.render.client import RenderServiceError

from qualify_api.claude_tools import (
    Attribution,
    ClientFactory,
    ModelConfig,
    api_key_from_env,
    billed_usd,
    default_client,
    messages_create,
    request_bytes,
    worst_turn_usd,
)
from qualify_api.creative import brand_style
from qualify_api.creative import brand_style_rounds as rounds
from qualify_api.creative.brand_style_rounds import (
    AcceptedStyle,
    DiscardedStyle,
    RoundRepository,
    StyleRound,
)
from qualify_api.creative.brand_style_samples import (
    LOGO_ASSET,
    MIN_PHOTO_SIDE,
    REVIEWED_PHOTO_SIDE,
    StyleInputs,
    described,
    has_price,
    request_photos,
    sample_content,
)
from qualify_api.creative.brand_style_switch import brand_style_enabled
from qualify_api.creative.brand_style_texts import tone_problems
from qualify_api.creative.job_queue import KIND_BRAND_STYLE_ROUND
from qualify_api.creative.logo_palette import extract_palette
from qualify_api.creative.product_sticker_ai import (
    MAX_PHOTO_BYTES,
    PUT_ATTEMPTS,
    PUT_BACKOFF_SECONDS,
    Budget,
    PriceGuardRefused,
    SubmissionAborted,
)
from qualify_api.creative.worker.executor import SUCCEEDED, JobContext, TaskPoll

logger = logging.getLogger("qualify_api.creative.brand_style_round_ai")

FEATURE: Final = "brand-style-round"
USAGE_UNIT: Final = "brand_style_round"
ANTHROPIC: Final = "anthropic"
TASK_PREFIX: Final = "brand-style-round:"
_USAGE_NAMESPACE: Final = UUID("5e0f2c86-7a41-4b19-8d53-25042555b1e7")

#: F7: the model is signed; the effort is a setting that may change.
ROUND_MODEL: Final = ModelConfig(rounds.ROUND_MODEL_ID, effort="high")
#: SISVIS-003 used 10–11.4k output tokens a round, with its thinking.
MAX_OUTPUT_TOKENS: Final = 20_000
#: With less room than this an answer would be cut: the round is refused instead.
MIN_OUTPUT_TOKENS: Final = 14_000
#: Under the runner's lease (5 min): the call is synchronous and nothing renews it meanwhile.
CALL_TIMEOUT_SECONDS: Final = 240.0
_FRAMING_TOKENS: Final = 1_000
LOGO_SIDE: Final = 600
PHOTO_SIDE: Final = 1000

#: How long a round waits for a busy service, and how long each time.
BUSY_WINDOW: Final = timedelta(minutes=30)
BUSY_RETRY_SECONDS: Final = 60.0
#: A stamp younger than this may belong to a worker that is still waiting for the answer.
CALL_WINDOW: Final = timedelta(minutes=5)
DRAW_WINDOW: Final = timedelta(hours=1)
STILL_TIMEOUT_SECONDS: Final = 80.0
#: A drawing that fails this many times is the candidate's fault.
DRAW_FAILURES: Final = 3
#: A cancelled job keeps its id in the render service: the next try needs a new one.
DRAW_ATTEMPTS: Final = 60
SAMPLE_SIDE: Final = 1350
MAX_RAW_BYTES: Final = 2_000_000


class SwitchedOff(Exception):
    """`QUALIFY_BRAND_STYLE` went off with the round queued: nothing was paid."""


class StyledMeanwhile(Exception):
    """The brand got its style with its automatic round queued: nothing was paid."""


class RoundObjects(Protocol):
    def open_object(self, tenant_id: UUID, object_key: str) -> Any: ...

    def put_media(
        self, tenant_id: UUID, object_key: str, fileobj: Any, content_type: str
    ) -> None: ...


class RoundLedger(Protocol):
    def record(
        self,
        one: StyleRound,
        *,
        cost_usd: Decimal,
        occurred_at: datetime,
        usage: Mapping[str, int] | None,
    ) -> bool: ...


Drawer = Callable[[BrandStillRequest, Callable[[str], tuple[bytes, str]]], ComposedBrandStill]
SaveVersion = Callable[..., UUID]


# --- the request --------------------------------------------------------------------------


@dataclass(frozen=True)
class RoundAssets:
    """The images of a round, read from R2 and checked before paying."""

    logo: PreparedLogo
    photos: Mapping[str, bytes]


@dataclass(frozen=True)
class RoundCall:
    messages: list[dict[str, Any]]
    max_tokens: int
    quote_usd: Decimal


_LOGO_WORDS = {
    "transparent": "el logo, sobre un fondo liso puesto para que lo veas",
    "circle": "el logo, recortado en círculo",
}


def _image(jpeg: bytes) -> dict[str, Any]:
    data = base64.standard_b64encode(jpeg).decode("ascii")
    return {
        "type": "image",
        "source": {"type": "base64", "media_type": "image/jpeg", "data": data},
    }


def _palette(inputs: StyleInputs, logo: PreparedLogo) -> list[str]:
    return inputs.palette or extract_palette(logo.data)


def round_messages(
    inputs: StyleInputs, assets: RoundAssets, *, wanted: int, library_version: int
) -> tuple[list[dict[str, Any]], int]:
    """The request and how many pixels its images carry."""
    jpegs = [small_jpeg(assets.logo.data, LOGO_SIDE)]
    jpegs += [small_jpeg(assets.photos[p.media_id], PHOTO_SIDE) for p in request_photos(inputs)]
    data = described(
        inputs,
        palette=_palette(inputs, assets.logo),
        logo_note=_LOGO_WORDS.get(assets.logo.shape, "el logo"),
    )
    text = proposals_text(
        data,
        wanted=wanted,
        library_version=library_version,
        logo=assets.logo.shape,
        cutout=inputs.hero.cut is not None,
        seen=inputs.seen,
    )
    content = [*(_image(j) for j in jpegs), {"type": "text", "text": text}]
    pixels = sum(math.prod(image_size(j)) for j in jpegs)
    return [{"role": "user", "content": content}], pixels


def quote(messages: list[dict[str, Any]], pixels: int, cap_usd: Decimal) -> RoundCall:
    """The call with the most output that keeps its worst case under the cap. Raises
    `PriceGuardRefused` when an answer would not fit."""
    text = [block for block in messages[0]["content"] if block["type"] == "text"]
    # a token is never shorter than a byte; an image is its pixels / 750
    tokens = request_bytes(SYSTEM, [{"role": "user", "content": text}], [])
    tokens += math.ceil(pixels / 750) + _FRAMING_TOKENS
    model = ROUND_MODEL.model_id
    of_input, of_million = worst_turn_usd(model, tokens, 0), worst_turn_usd(model, 0, 1_000_000)
    assert of_input is not None and of_million is not None, "the model has no price"
    room = int(((cap_usd - of_input) * 1_000_000 / of_million).to_integral_value(ROUND_DOWN))
    max_tokens = min(MAX_OUTPUT_TOKENS, room)
    if max_tokens < MIN_OUTPUT_TOKENS:
        raise PriceGuardRefused(f"{tokens} input tokens leave {max_tokens} under {cap_usd}")
    worst = worst_turn_usd(model, tokens, max_tokens)
    assert worst is not None
    return RoundCall(messages, max_tokens, worst.quantize(Decimal("0.000001")))


def _status_of(exc: Exception) -> int | None:
    status = getattr(exc, "status_code", None)
    return status if isinstance(status, int) else None


def _is_busy(exc: Exception) -> bool:
    return _status_of(exc) in (429, 529)


def _nothing_created(exc: Exception) -> bool:
    """The vendor ANSWERED that it made nothing. Any other error may have been billed: an
    overcount beats paying twice."""
    status = _status_of(exc)
    return status is not None and (400 <= status < 500 or status == 529)


def usage_event_id(round_id: UUID) -> UUID:
    """The `creative_usage_events.id` of a round's call: one round, one booking."""
    return uuid5(_USAGE_NAMESPACE, f"brand-style-round:{round_id}")


def _usage(response: Any) -> dict[str, int]:
    usage = response.usage
    return {
        "input_tokens": usage.input_tokens or 0,
        "output_tokens": usage.output_tokens or 0,
        "cache_read_input_tokens": getattr(usage, "cache_read_input_tokens", 0) or 0,
        "cache_creation_input_tokens": getattr(usage, "cache_creation_input_tokens", 0) or 0,
    }


def kept_answer(response: Any) -> dict[str, Any]:
    """What is stored of an answer: enough to read it again and to know what it cost."""
    text = "".join(b.text for b in response.content if getattr(b, "type", "") == "text")
    return {
        "id": getattr(response, "id", None),
        "model": getattr(response, "model", None),
        "stop_reason": getattr(response, "stop_reason", None),
        "usage": _usage(response),
        "text": text,
    }


def answer_cost_usd(answer: Mapping[str, Any]) -> Decimal:
    from types import SimpleNamespace  # noqa: PLC0415

    cost = billed_usd(ROUND_MODEL.model_id, SimpleNamespace(**answer["usage"]))
    assert cost is not None, "the model has no price"
    return cost.quantize(Decimal("0.000001"))


# --- the checks of one candidate -----------------------------------------------------------


class CandidateRefused(Exception):
    """The candidate is discarded, with why."""

    def __init__(self, reasons: list[str]) -> None:
        self.reasons = reasons
        super().__init__("; ".join(reasons))


@dataclass(frozen=True)
class DrawnStyle:
    doc: dict[str, Any]
    reports: list[PieceReport]
    priced: dict[str, bool]
    stills: dict[str, bytes]


def check_candidate(raw: Any, inputs: StyleInputs, *, logo: str, library_version: int) -> Any:
    """The proposal, once the validator and the rules of its words accept it. Raises
    `CandidateRefused`: a candidate is never repaired."""
    if not isinstance(raw, dict):
        raise CandidateRefused(["json: the proposal could not be read"])
    proposal, problems = validate_v1(raw, inputs.brand_context(), library_version=library_version)
    if proposal is None:
        raise CandidateRefused(problems)
    problems = tone_problems(raw["tone"], inputs.owner_data(), inputs.support())
    if logo == LOGO_OPAQUE and raw["components"]["logo"]["variant"] == "plain":
        problems.append("logo: an opaque logo drawn without its badge")
    if inputs.hero.cut is None and raw["components"]["product_frame"]["variant"] in CUTOUT_FRAMES:
        problems.append("frame: it needs a cutout and the product has none")
    if problems:
        raise CandidateRefused(problems)
    return proposal


def draw_candidate(
    raw: dict[str, Any],
    proposal: Any,
    inputs: StyleInputs,
    *,
    tenant_id: UUID,
    draft_id: UUID,
    style_id: str,
    created_at: datetime,
    library_version: int,
    prompt_version: str,
    draw: Drawer,
    read_asset: Callable[[str], tuple[bytes, str]],
) -> DrawnStyle:
    """The three samples of a candidate, passed by the render gate. Raises `CandidateRefused`;
    any other error is the render service's."""
    document = compile_to_v0(
        proposal,
        library_version=library_version,
        brand=inputs.business_name,
        model=ROUND_MODEL.model_id,
        prompt_version=prompt_version,
        created_at=created_at.isoformat(),
    )
    reports: list[PieceReport] = []
    stills: dict[str, bytes] = {}
    for piece in SAMPLE_PIECES:
        still = _still(
            draw,
            read_asset,
            piece=piece,
            tenant_id=str(tenant_id),
            draft_id=str(draft_id),
            style_version_id=style_id,
            recipe=piece,
            document=document,
            content=sample_content(inputs, piece, doc=raw, document=document),
        )
        reports.append(still.piece_report)
        stills[piece] = still.png
    priced = {piece: has_price(inputs, piece) for piece in SAMPLE_PIECES}
    problems = check_render(reports, priced, library_version=library_version)
    if problems:
        raise CandidateRefused(problems)
    return DrawnStyle(raw, reports, priced, stills)


def _still(
    draw: Drawer, read_asset: Callable[[str], tuple[bytes, str]], *, piece: str, **request: Any
) -> ComposedBrandStill:
    failures = 0
    for attempt in range(DRAW_ATTEMPTS):
        try:
            return draw(BrandStillRequest(**request, attempt=attempt), read_asset)
        except BrandStillRefused as exc:
            raise CandidateRefused([f"render: {piece}: refused: {exc.message[:300]}"]) from exc
        except BrandStillJobFailed as exc:
            if exc.code == "cancelled":  # an earlier try that ran out of time
                continue
            failures += 1
            if failures == DRAW_FAILURES:
                raise CandidateRefused([f"render: {piece}: failed: {exc.code}"]) from exc
    raise RenderServiceError("timeout", 504, f"{piece}: every try was cancelled")


# --- the executor -------------------------------------------------------------------------


class BrandStyleRoundExecutor:
    """`JobExecutor` for `brand_style_round` jobs (module docstring)."""

    def __init__(
        self,
        *,
        repo: RoundRepository,
        objects: RoundObjects,
        ledger: RoundLedger,
        budget: Callable[[UUID, UUID], Budget | None],
        claude_client: ClientFactory,
        draw: Drawer,
        render_ready: Callable[[], bool] = lambda: True,
        save_version: SaveVersion = brand_style.save_version,
        claude_key: Callable[[], str] = api_key_from_env,
        enabled: Callable[[UUID], bool] = brand_style_enabled,
        has_style: Callable[[UUID, UUID], bool] = rounds.has_active_style,
        library_version: int = LIBRARY_VERSION,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        import time  # noqa: PLC0415

        self._repo = repo
        self._objects = objects
        self._ledger = ledger
        self._budget = budget
        self._claude_client = claude_client
        self._draw = draw
        self._render_ready = render_ready
        self._save_version = save_version
        self._claude_key = claude_key
        self._enabled = enabled
        self._has_style = has_style
        self._library_version = library_version
        self._clock = clock
        self._sleep = sleep or time.sleep

    # -- the call ------------------------------------------------------------------------

    def submit(self, job: JobContext) -> str:
        one = self._open_round(job)
        if one is None:
            raise ValueError("not an open round of brand styles")
        if one.paid:
            return self._resume(one)
        if not self._enabled(one.tenant_id):
            self._fail(one, rounds.SWITCHED_OFF)
            raise SwitchedOff(str(one.id))
        assets = self._assets(one)
        library = self._library_version
        try:
            messages, pixels = round_messages(
                one.inputs, assets, wanted=one.requested_n, library_version=library
            )
        except ImageUnreadable as exc:
            self._refuse(one, rounds.PHOTO_UNREADABLE, exc)
        try:
            call = quote(messages, pixels, rounds.round_cap_usd())
        except PriceGuardRefused:
            self._fail(one, rounds.OVER_ROUND_CAP)
            raise
        budget = self._budget(one.tenant_id, one.brand_id)
        if budget is not None and budget.hard_stop and call.quote_usd > budget.remaining_usd:
            self._fail(one, rounds.BUDGET_CAP)
            raise PriceGuardRefused(f"{call.quote_usd} over {budget.remaining_usd}")
        automatic = one.trigger == rounds.TRIGGER_AUTOMATIC
        if automatic and self._has_style(one.tenant_id, one.brand_id):
            self._fail(one, rounds.ALREADY_STYLED)
            raise StyledMeanwhile(str(one.id))
        if not self._render_ready():  # an answer nobody can draw is not worth paying for
            if self._may_wait(one):
                raise VendorBusy(503, None, "the render is down", BUSY_RETRY_SECONDS)
            self._fail(one, rounds.RENDER_DOWN)
            raise ValueError(rounds.RENDER_DOWN)
        client = self._claude_client(self._claude_key())
        if not self._repo.start_request(
            one.tenant_id, one.id, at=self._clock(), quoted_usd=call.quote_usd
        ):
            return self._resume(self._repo.get(one.tenant_id, one.id) or one)
        try:
            response = messages_create(
                client,
                ROUND_MODEL,
                attribution=Attribution(
                    tenant_id=one.tenant_id,
                    feature=FEATURE,
                    brand_id=one.brand_id,
                    prompt_version=one.prompt_version,
                ),
                model=ROUND_MODEL.model_id,
                max_tokens=call.max_tokens,
                output_config={"effort": ROUND_MODEL.effort},
                system=SYSTEM,
                messages=call.messages,
            )
        except Exception as exc:
            self._call_failed(one, call.quote_usd, exc)
            raise
        answer = {**kept_answer(response), "library_version": library}
        self._book(one, answer_cost_usd(answer), answer["usage"])
        self._keep(one, answer)
        return self._task_id(one)

    def _call_failed(self, one: StyleRound, quoted: Decimal, exc: Exception) -> None:
        created_nothing = _nothing_created(exc)
        logger.warning(
            "brand_style_round_ai.call_failed round=%s error=%s status=%s billed=%s",
            one.id,
            type(exc).__name__,
            _status_of(exc),
            not created_nothing,
        )
        if not created_nothing:
            self._lost(one, quoted)
            return
        self._repo.clear_request(one.tenant_id, one.id)
        if _is_busy(exc) and self._may_wait(one):
            raise VendorBusy(429, None, "Claude is busy", BUSY_RETRY_SECONDS) from exc
        self._fail(one, rounds.VENDOR_BUSY if _is_busy(exc) else rounds.VENDOR_FAILED)

    def _may_wait(self, one: StyleRound) -> bool:
        return self._clock() - one.created_at < BUSY_WINDOW

    def _keep(self, one: StyleRound, answer: Mapping[str, Any]) -> None:
        key = self._raw_key(one)
        data = json.dumps(answer, ensure_ascii=False).encode("utf-8")
        cost = answer_cost_usd(answer)
        try:
            self._put(one.tenant_id, key, data, "application/json")
        except Exception:
            self._repo.note_paid(one.tenant_id, one.id, cost_usd=cost, raw_response_key=None)
            self._fail(one, rounds.UNCERTAIN)
            raise
        self._repo.note_paid(one.tenant_id, one.id, cost_usd=cost, raw_response_key=key)

    def _resume(self, one: StyleRound) -> str:
        """An earlier claim started the paid call. Its answer is used if it was kept;
        otherwise it may have been billed: it is booked, and never asked for again."""
        answer = self._answer(one)
        if answer is not None:
            cost = answer_cost_usd(answer)
            self._book(one, cost, answer["usage"])  # once per round: else a no-op
            self._repo.note_paid(
                one.tenant_id, one.id, cost_usd=cost, raw_response_key=self._raw_key(one)
            )
            return self._task_id(one)
        started = one.vendor_request_started_at
        if started is not None and self._clock() - started < CALL_WINDOW:
            raise VendorBusy(429, None, "another worker may be waiting", BUSY_RETRY_SECONDS)
        self._lost(one, one.quoted_usd)
        raise SubmissionAborted(str(one.id))

    def _lost(self, one: StyleRound, quoted: Decimal) -> None:
        self._book(one, quoted, None)
        self._repo.note_paid(one.tenant_id, one.id, cost_usd=quoted, raw_response_key=None)
        self._fail(one, rounds.UNCERTAIN)

    # -- the candidates --------------------------------------------------------------------

    def poll(self, job: JobContext, vendor_task_id: str) -> TaskPoll:
        done = TaskPoll(status=SUCCEEDED, next_poll_seconds=0.0)
        one = self._open_round(job)
        if one is None or self._out_of_time(one):
            return done
        answer = self._answer(one)
        if answer is None:
            return done  # `finish` says so
        candidates = split_proposals(answer["text"], wanted=one.requested_n)
        n = next((i for i in range(1, len(candidates) + 1) if i not in one.done), None)
        if n is None:
            return done
        self._candidate(one, n, candidates[n - 1], library_version=answer["library_version"])
        return TaskPoll(status="running", next_poll_seconds=0.0)

    def _candidate(self, one: StyleRound, n: int, raw: Any, *, library_version: int) -> None:
        try:
            assets = self._assets(one)
            proposal = check_candidate(
                raw, one.inputs, logo=assets.logo.shape, library_version=library_version
            )
            drawn = draw_candidate(
                raw,
                proposal,
                one.inputs,
                tenant_id=one.tenant_id,
                draft_id=one.id,
                style_id=f"{one.id}:{n}",
                created_at=one.created_at,
                library_version=library_version,
                prompt_version=one.prompt_version,
                draw=self._draw,
                read_asset=self._asset_reader(one, assets),
            )
            version_id = self._save(one, drawn, library_version)
        except CandidateRefused as exc:
            self._repo.note_discarded(one.tenant_id, one.id, DiscardedStyle(n, tuple(exc.reasons)))
            logger.info(
                "brand_style_round_ai.discarded round=%s n=%d reasons=%d",
                one.id,
                n,
                len(exc.reasons),
            )
            return
        kept = {
            piece: self._put(
                one.tenant_id,
                sample_key(one, n, piece),
                small_jpeg(png, SAMPLE_SIDE),
                "image/jpeg",
            )
            for piece, png in drawn.stills.items()
        }
        self._repo.note_accepted(one.tenant_id, one.id, AcceptedStyle(n, version_id, kept))

    def _save(self, one: StyleRound, drawn: DrawnStyle, library_version: int) -> UUID:
        """The stored version. The same document in an earlier round, or twice in this one, is
        not a new proposal."""
        try:
            version_id = self._save_version(
                tenant_id=one.tenant_id,
                brand_id=one.brand_id,
                version=brand_style.NewStyleVersion(
                    origin="ai_proposal",
                    schema_version="v1",
                    doc=drawn.doc,
                    brand=one.inputs.brand_context(),
                    render=brand_style.RenderGate(
                        doc_sha256=brand_style.doc_sha256(drawn.doc),
                        library_version=library_version,
                        reports=drawn.reports,
                        priced=drawn.priced,
                    ),
                    pipeline_version=rounds.ROUND_PIPELINE_VERSION,
                    library_version=library_version,
                    round_id=one.id,
                    model_id=one.model_id,
                    prompt_version=one.prompt_version,
                    created_by=one.created_by,
                ),
            )
        except brand_style.StyleRefused as exc:
            raise CandidateRefused(exc.reasons) from exc
        repeated = any(style.version_id == version_id for style in one.accepted)
        if repeated or self._repo.version_round(one.tenant_id, version_id) != one.id:
            raise CandidateRefused(["repeated: the business already has this very style"])
        return version_id

    def _out_of_time(self, one: StyleRound) -> bool:
        started = one.vendor_request_started_at
        return started is not None and self._clock() - started > DRAW_WINDOW

    # -- the end ---------------------------------------------------------------------------

    def finish(self, job: JobContext, vendor_task_id: str | None, status: str) -> None:
        one = self._open_round(job)
        if one is None:
            return  # settled meanwhile: nothing to do
        if status != SUCCEEDED or vendor_task_id is None:
            self._fail(one, rounds.UNCERTAIN if one.paid else rounds.NOT_STARTED)
            return
        self._settle(one)

    def give_up(self, job: JobContext) -> None:
        """The runner ran out of finish attempts: the round never stays open."""
        one = self._open_round(job)
        if one is not None:
            self._settle(one)

    def _settle(self, one: StyleRound) -> None:
        for n in range(1, one.requested_n + 1):
            if n not in one.done:
                why = "render: it was not drawn in time" if self._out_of_time(one) else "missing"
                self._repo.note_discarded(one.tenant_id, one.id, DiscardedStyle(n, (why,)))
        status = rounds.READY if one.accepted else rounds.FAILED
        reason = None if one.accepted else rounds.NONE_VALID
        self._repo.settle(one.tenant_id, one.id, status=status, reason=reason, at=self._clock())
        logger.info(
            "brand_style_round_ai.settled tenant=%s round=%s status=%s valid=%d of=%d cost=%s",
            one.tenant_id,
            one.id,
            status,
            len(one.accepted),
            one.requested_n,
            one.cost_usd,
        )

    # -- helpers ---------------------------------------------------------------------------

    def _open_round(self, job: JobContext) -> StyleRound | None:
        if job.kind != KIND_BRAND_STYLE_ROUND or job.brand_style_round_id is None:
            return None
        found = self._repo.get(job.tenant_id, job.brand_style_round_id)
        return found if found is not None and found.is_open else None

    def _fail(self, one: StyleRound, reason: str) -> None:
        self._repo.settle(
            one.tenant_id, one.id, status=rounds.FAILED, reason=reason, at=self._clock()
        )
        logger.warning("brand_style_round_ai.failed round=%s reason=%s", one.id, reason)

    def _book(self, one: StyleRound, cost: Decimal, usage: Mapping[str, int] | None) -> None:
        self._ledger.record(one, cost_usd=cost, occurred_at=self._clock(), usage=usage)

    def _assets(self, one: StyleRound) -> RoundAssets:
        """The logo and the photos, readable and large enough. A missing one fails the round
        while nothing was paid; after paying, its candidates cannot be drawn."""
        inputs = one.inputs
        data = self._read(one.tenant_id, inputs.logo_key)
        try:
            logo = prepare_logo(data or b"", from_profile=inputs.logo_from_profile)
        except ImageUnreadable as exc:
            self._refuse(one, rounds.LOGO_UNREADABLE, exc)
        least = REVIEWED_PHOTO_SIDE if one.trigger == rounds.TRIGGER_AUTOMATIC else MIN_PHOTO_SIDE
        photos: dict[str, bytes] = {}
        for photo in request_photos(inputs):
            data = self._read(one.tenant_id, photo.object_key) or b""
            try:
                size = image_size(data)
            except ImageUnreadable as exc:
                self._refuse(one, rounds.PHOTO_UNREADABLE, exc)
            if min(size) < least:
                self._refuse(one, rounds.PHOTO_TOO_SMALL, ValueError(f"{size}"))
            photos[photo.media_id] = data
        return RoundAssets(logo, photos)

    def _refuse(self, one: StyleRound, reason: str, cause: Exception) -> NoReturn:
        if one.paid:
            raise CandidateRefused([f"assets: {reason}"]) from cause
        self._fail(one, reason)
        raise ValueError(reason) from cause

    def _asset_reader(
        self, one: StyleRound, assets: RoundAssets
    ) -> Callable[[str], tuple[bytes, str]]:
        cuts = {p.cut.cutout_id: p.cut for p in one.inputs.photos.values() if p.cut is not None}

        def read(asset_id: str) -> tuple[bytes, str]:
            if asset_id == LOGO_ASSET:
                return assets.logo.data, assets.logo.content_type
            data = assets.photos.get(asset_id)
            if data is None:
                data = self._read(one.tenant_id, cuts[asset_id].object_key) or b""
            kind = image_type(data)
            # a format the browser may not read (HEIC): drawn from its JPEG
            return (data, kind) if kind else (small_jpeg(data, 2160), "image/jpeg")

        return read

    def _answer(self, one: StyleRound) -> dict[str, Any] | None:
        raw = self._read(one.tenant_id, self._raw_key(one), limit=MAX_RAW_BYTES)
        return json.loads(raw) if raw is not None else None

    def _read(
        self, tenant_id: UUID, object_key: str, *, limit: int = MAX_PHOTO_BYTES
    ) -> bytes | None:
        """The object; None when it is not there or is over the limit. An R2 hiccup is tried
        again, then raised."""
        from qualify_shared.objects.gate import ObjectNotFound  # noqa: PLC0415

        def read() -> bytes | None:
            try:
                stream = self._objects.open_object(tenant_id, object_key)
            except (ObjectNotFound, KeyError, FileNotFoundError):
                return None
            try:
                data = stream.read(limit + 1)
            finally:
                getattr(stream, "close", lambda: None)()
            return data if len(data) <= limit else None

        return self._retried(read)

    def _put(self, tenant_id: UUID, key: str, data: bytes, content_type: str) -> str:
        """The key, once the object is there. A write that failed after landing is not written
        over (the bucket refuses it): one round writes each key with one content."""

        def put() -> str:
            try:
                self._objects.put_media(tenant_id, key, io.BytesIO(data), content_type)
            except Exception:
                if self._read(tenant_id, key) is None:
                    raise
            return key

        return self._retried(put)

    def _retried(self, action: Callable[[], Any]) -> Any:
        for attempt in range(1, PUT_ATTEMPTS + 1):
            try:
                return action()
            except Exception:  # noqa: BLE001 — retried (creative rule 3)
                if attempt == PUT_ATTEMPTS:
                    raise
                self._sleep(PUT_BACKOFF_SECONDS * attempt)
        raise AssertionError("unreachable")

    @staticmethod
    def _task_id(one: StyleRound) -> str:
        return f"{TASK_PREFIX}{one.id}"

    @staticmethod
    def _raw_key(one: StyleRound) -> str:
        return f"{_folder(one)}/answer.json"


def _folder(one: StyleRound) -> str:
    return f"t/{one.tenant_id}/brand-styles/{one.brand_id}/{one.id}"


def sample_key(one: StyleRound, n: int, piece: str) -> str:
    return f"{_folder(one)}/{n}-{piece}.jpg"


# --- production wiring --------------------------------------------------------------------


class PostgresRoundLedger:
    """`creative_usage_events` (draft-less) and the brand's `budget_spent_usd` in ONE
    `tenant_session`, once per round: the monthly dollar cap counts the rounds. With no
    `usage` (the answer was lost) the consumption ledger gets the quote too: the interceptor
    only books what was answered."""

    def record(
        self,
        one: StyleRound,
        *,
        cost_usd: Decimal,
        occurred_at: datetime,
        usage: Mapping[str, int] | None,
    ) -> bool:
        from qualify_creative.enums import PaidBy  # noqa: PLC0415
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415
        from sqlalchemy import select  # noqa: PLC0415
        from sqlalchemy.dialects.postgresql import insert  # noqa: PLC0415

        from qualify_api.consumption import record_now  # noqa: PLC0415
        from qualify_api.creative import models as orm  # noqa: PLC0415

        tokens = usage or {}
        with tenant_session(one.tenant_id) as session:
            booked = session.scalar(
                insert(orm.CreativeUsageEvent)
                .values(
                    id=usage_event_id(one.id),
                    tenant_id=one.tenant_id,
                    brand_id=one.brand_id,
                    draft_id=None,
                    provider=ANTHROPIC,
                    model_id=one.model_id,
                    unit=USAGE_UNIT,
                    input_tokens=tokens.get("input_tokens", 0),
                    output_tokens=tokens.get("output_tokens", 0),
                    cache_read_tokens=tokens.get("cache_read_input_tokens", 0),
                    cache_creation_tokens=tokens.get("cache_creation_input_tokens", 0),
                    pieces=0,
                    cost_usd=cost_usd,
                    paid_by=PaidBy.PLATFORM.value,
                    pricing_table_version=one.pricing_table_version,
                    occurred_at=occurred_at,
                )
                .on_conflict_do_nothing(index_elements=["id"])
                .returning(orm.CreativeUsageEvent.id)
            )
            if booked is None:
                return False
            config = session.scalar(
                select(orm.CreativeEngineConfig)
                .where(orm.CreativeEngineConfig.brand_id == one.brand_id)
                .with_for_update()
            )
            if config is not None:
                config.budget_spent_usd = Decimal(config.budget_spent_usd) + cost_usd
        if usage is None:
            record_now(
                tenant_id=one.tenant_id,
                brand_id=one.brand_id,
                operation=FEATURE,
                provider=ANTHROPIC,
                model_id=one.model_id,
                cost_usd=cost_usd,
                metadata={"answer_lost": True, "prompt_version": one.prompt_version},
                pricing_table_version=one.pricing_table_version,
                idempotency_key=f"brand-style-round:{one.id}",
            )
        return True


def _claude(api_key: str) -> Any:
    """One try, bounded: a retry inside the SDK would be a second paid call we cannot see."""
    return default_client(api_key).with_options(max_retries=0, timeout=CALL_TIMEOUT_SECONDS)


def render_drawer(render_url: str) -> Drawer:
    from qualify_creative.render.client import RemotionRenderClient  # noqa: PLC0415

    client = RemotionRenderClient(render_url)
    return lambda request, read_asset: compose_brand_still(
        client, request, read_asset=read_asset, timeout_seconds=STILL_TIMEOUT_SECONDS
    )


def _render_ready(render_url: str) -> Callable[[], bool]:
    from qualify_creative.render.client import RemotionRenderClient  # noqa: PLC0415

    client = RemotionRenderClient(render_url)

    def ready() -> bool:
        try:
            client.health()
        except Exception as exc:  # noqa: BLE001 — down, whatever the error
            logger.warning("brand_style_round_ai.render_down error=%s", type(exc).__name__)
            return False
        return True

    return ready


def production_round_executor() -> BrandStyleRoundExecutor:
    import os  # noqa: PLC0415

    from qualify_shared.objects.config import R2Settings  # noqa: PLC0415
    from qualify_shared.objects.gate import ObjectGate  # noqa: PLC0415
    from qualify_shared.objects.s3 import R2ObjectStore  # noqa: PLC0415

    from qualify_api.creative.composition import (  # noqa: PLC0415
        DEFAULT_RENDER_URL,
        RENDER_URL_ENV,
    )
    from qualify_api.creative.product_sticker_ai import PostgresCharacterReads  # noqa: PLC0415

    render_url = os.environ.get(RENDER_URL_ENV) or DEFAULT_RENDER_URL
    return BrandStyleRoundExecutor(
        repo=rounds.PostgresRoundRepository(),
        objects=ObjectGate(R2ObjectStore(R2Settings.from_env())),
        ledger=PostgresRoundLedger(),
        budget=PostgresCharacterReads().budget,
        claude_client=_claude,
        draw=render_drawer(render_url),
        render_ready=_render_ready(render_url),
    )
