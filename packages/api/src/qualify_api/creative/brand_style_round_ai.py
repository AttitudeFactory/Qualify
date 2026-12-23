"""The paid side of the rounds of brand styles (m-25042555): the `brand_style_round` jobs of
`creative-worker`. The rules are `brand_style_rounds`; the prompt is
`qualify_creative.brand_system.proposals`.

One job, three steps of the runner:

- `submit` — ONE Claude call for the whole round. Before it: the switch again, every image a
  sample may draw (logo, photos, cutouts) opened and measured, the quote against the round's hard
  guard (US$0.50) and the brand's monthly budget, and the render being up. The answer goes to R2
  before anything reads it or books it;
- `poll` — one step of one candidate per poll, so the job's lease is renewed between them. First
  the validator, the words (`brand_style_texts`) and one Haiku check of what they claim
  (`style_check`, m-25042550); then the drawing of its three samples and the render gate. The one
  that passes is stored as an `ai_proposal` version, never activated; the rest is written down
  with its reasons. A candidate whose words could not be checked is not shown;
- `finish` — at least one candidate stored: `ready`, with as many as there are. None: `failed`.
  A second call is never made to complete a round. Whoever settles it `ready` sends the owner
  the email of `brand_style_mail` (m-25389269).

**Never paid twice.** `vendor_request_started_at` is written BEFORE the call. A later claim that
finds it goes on from the stored answer and the candidates already settled; with no answer
stored, the quote is booked as our cost and the round fails (`UNCERTAIN`): that is what a deploy
in the middle of the call leaves, minutes later, and the round can be asked for again. Only an
answer that says nothing was created clears the stamp: the service being busy waits up to
`BUSY_WINDOW`, any other refusal fails the round at no cost. A check is held in the ledger before
it is asked for, so it is never asked for twice either.

**The money.** `claude_tools.messages_create` books every answered call in the consumption
ledger; a call whose answer was lost is booked here with its quote. Both also go to
`creative_usage_events` (`paid_by=platform`) and the brand's monthly spend, once per call. A
database error while booking leaves the job claimed: the next claim books it from the stored
answer. The round's guard covers the call and its checks (`CHECK_CAP_USD` each). No creation is
taken.

**The render being down** never discards a candidate: the poll fails and is tried again for
`DRAW_WINDOW` after the call; then the round ends with what it has."""

from __future__ import annotations

import base64
import io
import json
import logging
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import ROUND_DOWN, Decimal
from typing import Any, Final, NoReturn, Protocol
from uuid import UUID, uuid5

from qualify_creative.adapters.byteplus_ark import VendorBusy
from qualify_creative.brand_system.compile import compile_to_v0
from qualify_creative.brand_system.content_fit import content_problems, fitting_recipes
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
    ClaudeConsumption,
    ClientFactory,
    DollarMeter,
    Meter,
    ModelConfig,
    api_key_from_env,
    billed_usd,
    default_client,
    ledger_sink,
    messages_create,
    request_bytes,
    worst_turn_usd,
)
from qualify_api.creative import brand_style
from qualify_api.creative import brand_style_rounds as rounds
from qualify_api.creative.brand_style_mail import send_ready_mail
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
    longest_price,
    request_cuts,
    request_photos,
    sample_content,
    stand_ins,
    untitled,
)
from qualify_api.creative.brand_style_switch import brand_style_enabled
from qualify_api.creative.brand_style_texts import claims_something, name_problems, tone_problems
from qualify_api.creative.image_pipeline.style_check import (
    CHECK_MODEL,
    ROUND_PROMPT_VERSION,
    TextVerdict,
    check_texts,
    seen_by_rules,
)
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
from qualify_api.creative.worker.executor import SUCCEEDED, JobContext, RetryLater, TaskPoll

logger = logging.getLogger("qualify_api.creative.brand_style_round_ai")

FEATURE: Final = "brand-style-round"
USAGE_UNIT: Final = "brand_style_round"
CHECK_FEATURE: Final = "brand-style-check"
CHECK_USAGE_UNIT: Final = "brand_style_check"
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
#: The most the check of one candidate may bill (~US$0.0004 [H]): kept apart from the guard.
CHECK_CAP_USD: Final = Decimal("0.01")
CHECK_TIMEOUT_SECONDS: Final = 60.0
#: A busy service made nothing: the check is asked for again after each of these.
CHECK_WAITS: Final = (5.0, 15.0)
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
        answer: Mapping[str, Any] | None,
    ) -> bool:
        """The round's call, once; `answer` is None when it was lost."""

    def hold_check(self, one: StyleRound, n: int, *, occurred_at: datetime) -> bool:
        """Books the check of a candidate at `CHECK_CAP_USD` before it is asked for; False when
        it already was."""

    def settle_check(self, one: StyleRound, n: int, check: Mapping[str, Any]) -> None:
        """Changes the held cost for the real one (`Verdict`). May be repeated."""


Drawer = Callable[[BrandStillRequest, Callable[[str], tuple[bytes, str]]], ComposedBrandStill]
SaveVersion = Callable[..., UUID]


# --- the request --------------------------------------------------------------------------


@dataclass(frozen=True)
class RoundAssets:
    """The images of a round, read from R2 and checked before paying."""

    logo: PreparedLogo
    #: every image of the catalog a sample may draw, by photo or cutout id
    images: Mapping[str, bytes]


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
    jpegs += [small_jpeg(assets.images[p.media_id], PHOTO_SIDE) for p in request_photos(inputs)]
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
        price=longest_price(inputs),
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


def round_attribution(one: StyleRound) -> Attribution:
    return Attribution(
        tenant_id=one.tenant_id,
        feature=FEATURE,
        brand_id=one.brand_id,
        prompt_version=one.prompt_version,
    )


def usage_event_id(round_id: UUID) -> UUID:
    """The `creative_usage_events.id` of a round's call: one round, one booking."""
    return uuid5(_USAGE_NAMESPACE, f"brand-style-round:{round_id}")


def check_event_id(round_id: UUID, n: int) -> UUID:
    return uuid5(_USAGE_NAMESPACE, f"brand-style-check:{round_id}:{n}")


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
    problems += name_problems(raw["name"], inputs.support())
    if logo == LOGO_OPAQUE and raw["components"]["logo"]["variant"] == "plain":
        problems.append("logo: an opaque logo drawn without its badge")
    if inputs.hero.cut is None and raw["components"]["product_frame"]["variant"] in CUTOUT_FRAMES:
        problems.append("frame: it needs a cutout and the product has none")
    if problems:
        raise CandidateRefused(problems)
    return proposal


NAME_SLOT: Final = "nombre"


def candidate_words(raw: Mapping[str, Any]) -> dict[str, str]:
    """What the owner or a customer reads of a candidate that the model wrote."""
    tone = raw["tone"]
    words = {NAME_SLOT: raw["name"]}
    words |= {f"etiqueta_{piece}": text for piece, text in (tone.get("tags") or {}).items()}
    words |= {f"cinta_{i}": text for i, text in enumerate(tone.get("ticker") or [], 1)}
    return words


def known_facts(inputs: StyleInputs) -> dict[str, Any]:
    """What the owner saved about the business: the only proof of a claim. Nothing Claude wrote
    in this round, or shown in an earlier one, may ever be here."""
    return {
        "negocio": inputs.business_name,
        "a_que_se_dedica": inputs.sector,
        "lugar": [p for p in (inputs.place, inputs.city, inputs.country) if p],
        "productos": inputs.product_names,
        "lo_que_escribio_el_dueno": inputs.owner_words,
    }


def _unproven(slot: str, text: str, verdict: TextVerdict, names: list[str]) -> list[str]:
    """Why a text is not shown; empty: everything it states is in the owner's data.

    `product_claims` sees facts the rules of the check do not («recién hecho»): a reading that
    listed nothing there verifies nothing. Of a style's name, which no piece draws, our own rules
    only count for offers: «Domingo azul» is not a promise."""
    if slot == NAME_SLOT and not claims_something(text, name=True):
        ours = seen_by_rules(text, names)
        unproven = [c.text for c in verdict.claims if c.datum is None and c.text not in ours]
        return [f"«{claim}» is not in the data" for claim in unproven]
    why = list(verdict.why)
    if not verdict.claims and claims_something(text, name=slot == NAME_SLOT):
        why.append(f"«{text}» was not verified")
    return why


def check_words(
    raw: Mapping[str, Any],
    one: StyleRound,
    *,
    client: Any,
    sleep: Callable[[float], None],
) -> dict[str, Any]:
    """The verdict on a candidate's words, as it is stored: `claims` by text, or None with the
    `error` when there was no complete answer. Never raises."""
    words, facts = candidate_words(raw), known_facts(one.inputs)
    attribution = Attribution(tenant_id=one.tenant_id, feature=CHECK_FEATURE, brand_id=one.brand_id)
    for wait in (*CHECK_WAITS, None):
        meter = Meter(CHECK_MODEL)
        result = check_texts(
            words,
            facts,
            client=client,
            attribution=attribution,
            budget=DollarMeter(CHECK_CAP_USD),
            meter=meter,
            undrawn=(NAME_SLOT,),
        )
        if wait is None or result.error is None or not _is_busy(result.error):
            break
        sleep(wait)
    error, claims = result.error, None
    if error is None:
        names = [facts["negocio"], *facts["productos"]]
        found = {slot: _unproven(slot, words[slot], v, names) for slot, v in result.texts.items()}
        claims = {slot: why for slot, why in found.items() if why}
    free = error is not None and _nothing_created(error)
    return {
        "claims": claims,
        "error": f"{type(error).__name__} {_status_of(error) or ''}".strip() if error else None,
        "answered": meter.turns > 0,
        "cost_usd": str(Decimal(0) if free else result.cost_usd),
        "input_tokens": meter.input_tokens,
        "output_tokens": meter.output_tokens,
        "model": meter.revision or CHECK_MODEL.model_id,
        "prompt_version": ROUND_PROMPT_VERSION,
    }


#: The verdict of a check that was started and left nothing behind.
LOST_CHECK: Final[Mapping[str, Any]] = {
    "claims": None,
    "error": "its answer was lost",
    "answered": False,
    "cost_usd": str(CHECK_CAP_USD),
}


@dataclass(frozen=True)
class ReadyStyle:
    """A candidate compiled, with what each of its samples draws."""

    document: dict[str, Any]
    contents: Mapping[str, Mapping[str, Any]]


def fit_candidate(
    raw: dict[str, Any],
    proposal: Any,
    inputs: StyleInputs,
    *,
    created_at: datetime,
    library_version: int,
    prompt_version: str,
) -> ReadyStyle:
    """The candidate, once its recipes hold what the business has: the price whole, the tags, and
    the name of each product. A name so long that no recipe of the library takes it in this style's
    letters is not the candidate's fault: its samples draw another product of the round, or none
    of the names. Free. Raises `CandidateRefused`.

    Not measured here: a description that is too long is left out, and no recipe needs one (the
    template draws the rest without it). No sample has hours. A proposal only uses the closed list
    of fonts (validator), and `content_fit` says nothing of a brand's own."""
    document = compile_to_v0(
        proposal,
        library_version=library_version,
        brand=inputs.business_name,
        model=ROUND_MODEL.model_id,
        prompt_version=prompt_version,
        created_at=created_at.isoformat(),
    )
    contents: dict[str, Mapping[str, Any]] = {}
    problems: list[str] = []
    for piece in SAMPLE_PIECES:
        own = sample_content(inputs, piece, doc=raw, document=document)
        rest = content_problems(document, piece, untitled(own))
        name = [p for p in content_problems(document, piece, own) if p not in rest]
        problems += rest
        if name and _another_takes(document, piece, own, raw, library_version):
            problems += name
        contents[piece] = own
        if name:
            others = [
                sample_content(inputs, piece, doc=raw, document=document, photo=photo)
                for photo in stand_ins(inputs, piece)
            ]
            fits = [c for c in others if not content_problems(document, piece, c)]
            contents[piece] = next(iter(fits), untitled(own))
    if problems:
        raise CandidateRefused([f"fit: {problem}" for problem in dict.fromkeys(problems)])
    return ReadyStyle(document, contents)


def _another_takes(
    document: Mapping[str, Any],
    piece: str,
    content: Mapping[str, Any],
    raw: Mapping[str, Any],
    library_version: int,
) -> bool:
    """Whether another recipe of the library holds `content` in this style. The second product
    piece picks from the recipes of the first: `product_hero.center`."""
    kind = raw["recipes"][piece].split(".")[0]
    own = {**document, "recipes": {kind: document["recipes"][piece]}}
    found = fitting_recipes(own, kind, content, library_version=library_version)
    return any(not problems for problems in found.values())


def draw_candidate(
    raw: dict[str, Any],
    ready: ReadyStyle,
    inputs: StyleInputs,
    *,
    tenant_id: UUID,
    draft_id: UUID,
    style_id: str,
    library_version: int,
    draw: Drawer,
    read_asset: Callable[[str], tuple[bytes, str]],
) -> DrawnStyle:
    """The three samples of a candidate, passed by the render gate. Raises `CandidateRefused`;
    any other error is the render service's."""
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
            document=ready.document,
            content=ready.contents[piece],
        )
        reports.append(still.piece_report)
        stills[piece] = still.png
    priced = {piece: has_price(ready.contents[piece]) for piece in SAMPLE_PIECES}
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


def _require_no_claims(verdict: Mapping[str, Any]) -> None:
    if verdict["claims"] is None:
        raise CandidateRefused([f"claims: not checked: {verdict['error']}"])
    found = [f"claims: {slot}: {why}" for slot, whys in verdict["claims"].items() for why in whys]
    if found:
        raise CandidateRefused(found)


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
        check_client: ClientFactory,
        draw: Drawer,
        render_ready: Callable[[], bool] = lambda: True,
        save_version: SaveVersion = brand_style.save_version,
        claude_key: Callable[[], str] = api_key_from_env,
        enabled: Callable[[UUID], bool] = brand_style_enabled,
        has_style: Callable[[UUID, UUID], bool] = rounds.has_active_style,
        library_version: int = LIBRARY_VERSION,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        sleep: Callable[[float], None] | None = None,
        notify: Callable[[StyleRound], object] = lambda _one: None,
    ) -> None:
        import time  # noqa: PLC0415

        self._repo = repo
        self._objects = objects
        self._ledger = ledger
        self._budget = budget
        self._claude_client = claude_client
        self._check_client = check_client
        self._draw = draw
        self._render_ready = render_ready
        self._save_version = save_version
        self._claude_key = claude_key
        self._enabled = enabled
        self._has_style = has_style
        self._library_version = library_version
        self._clock = clock
        self._sleep = sleep or time.sleep
        self._notify = notify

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
        checks = CHECK_CAP_USD * one.requested_n
        try:
            messages, pixels = round_messages(
                one.inputs, assets, wanted=one.requested_n, library_version=library
            )
        except ImageUnreadable as exc:
            self._refuse(one, rounds.PHOTO_UNREADABLE, exc)
        try:
            call = quote(messages, pixels, rounds.round_cap_usd() - checks)
        except PriceGuardRefused:
            self._fail(one, rounds.OVER_ROUND_CAP)
            raise
        worst = call.quote_usd + checks
        budget = self._budget(one.tenant_id, one.brand_id)
        if budget is not None and budget.hard_stop and worst > budget.remaining_usd:
            self._fail(one, rounds.BUDGET_CAP)
            raise PriceGuardRefused(f"{worst} over {budget.remaining_usd}")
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
        started = self._clock()
        if not self._repo.start_request(
            one.tenant_id, one.id, at=started, quoted_usd=call.quote_usd
        ):
            return self._resume(self._repo.get(one.tenant_id, one.id) or one)
        one = replace(one, vendor_request_started_at=started, quoted_usd=call.quote_usd)
        try:
            response = messages_create(
                client,
                ROUND_MODEL,
                attribution=round_attribution(one),
                model=ROUND_MODEL.model_id,
                max_tokens=call.max_tokens,
                output_config={"effort": ROUND_MODEL.effort},
                system=SYSTEM,
                messages=call.messages,
            )
        except Exception as exc:
            self._call_failed(one, exc)
            raise
        answer = {**kept_answer(response), "library_version": library}
        self._keep(one, answer)
        self._charge_or_retry(one, answer)
        return self._task_id(one)

    def _call_failed(self, one: StyleRound, exc: Exception) -> None:
        created_nothing = _nothing_created(exc)
        logger.warning(
            "brand_style_round_ai.call_failed round=%s error=%s status=%s billed=%s",
            one.id,
            type(exc).__name__,
            _status_of(exc),
            not created_nothing,
        )
        if not created_nothing:
            self._lost(one)
            return
        self._repo.clear_request(one.tenant_id, one.id)
        if _is_busy(exc) and self._may_wait(one):
            raise VendorBusy(429, None, "Claude is busy", BUSY_RETRY_SECONDS) from exc
        self._fail(one, rounds.VENDOR_BUSY if _is_busy(exc) else rounds.VENDOR_FAILED)

    def _may_wait(self, one: StyleRound) -> bool:
        return self._clock() - one.created_at < BUSY_WINDOW

    def _keep(self, one: StyleRound, answer: Mapping[str, Any]) -> None:
        """The paid answer, stored before anything else that can fail. Without it the round
        cannot go on: it is booked with what it cost and it fails."""
        try:
            self._put_json(one, self._raw_key(one), answer)
        except Exception:
            self._charge(one, answer, kept=False)
            self._fail(one, rounds.UNCERTAIN)
            raise

    def _charge(self, one: StyleRound, answer: Mapping[str, Any] | None, *, kept: bool) -> None:
        """What the call cost, in the ledgers and on the round: its answer's tokens, or its
        quote when there is no answer. Repeating it changes nothing."""
        cost = one.quoted_usd if answer is None else answer_cost_usd(answer)
        self._ledger.record(one, cost_usd=cost, occurred_at=self._clock(), answer=answer)
        key = self._raw_key(one) if kept else None
        self._repo.note_paid(one.tenant_id, one.id, cost_usd=cost, raw_response_key=key)

    def _charge_or_retry(self, one: StyleRound, answer: Mapping[str, Any]) -> None:
        """The answer is stored: a database error waits for the next claim, never loses it."""
        try:
            self._charge(one, answer, kept=True)
        except Exception as exc:
            logger.exception("brand_style_round_ai.not_booked round=%s", one.id)
            raise RetryLater(str(one.id)) from exc

    def _resume(self, one: StyleRound) -> str:
        """An earlier claim started the paid call. Its answer is used if it was kept;
        otherwise it may have been billed: it is booked, and never asked for again."""
        answer = self._answer(one)
        if answer is not None:
            self._charge_or_retry(one, answer)
            return self._task_id(one)
        started = one.vendor_request_started_at
        if started is not None and self._clock() - started < CALL_WINDOW:
            raise VendorBusy(429, None, "another worker may be waiting", BUSY_RETRY_SECONDS)
        self._lost(one)
        raise SubmissionAborted(str(one.id))

    def _lost(self, one: StyleRound) -> None:
        self._charge(one, None, kept=False)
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
        checked = Decimal(0)
        try:
            assets = self._assets(one)
            proposal = check_candidate(
                raw, one.inputs, logo=assets.logo.shape, library_version=library_version
            )
            ready = fit_candidate(
                raw,
                proposal,
                one.inputs,
                created_at=one.created_at,
                library_version=library_version,
                prompt_version=one.prompt_version,
            )
            verdict = self._verdict(one, n, raw)
            if verdict is None:
                return  # asked in this poll: the next one draws it
            checked = Decimal(verdict["cost_usd"])
            _require_no_claims(verdict)
            drawn = draw_candidate(
                raw,
                ready,
                one.inputs,
                tenant_id=one.tenant_id,
                draft_id=one.id,
                style_id=f"{one.id}:{n}",
                library_version=library_version,
                draw=self._draw,
                read_asset=self._asset_reader(assets),
            )
            version_id = self._save(one, drawn, library_version)
        except CandidateRefused as exc:
            self._repo.note_discarded(
                one.tenant_id, one.id, DiscardedStyle(n, tuple(exc.reasons), checked)
            )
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
        self._repo.note_accepted(one.tenant_id, one.id, AcceptedStyle(n, version_id, kept, checked))

    def _verdict(self, one: StyleRound, n: int, raw: Mapping[str, Any]) -> dict[str, Any] | None:
        """What the check said of this candidate's words; None when it was asked for just now.
        A check that was started and left no verdict is not asked for again."""
        key = f"{_folder(one)}/{n}-check.json"
        kept = self._json(one.tenant_id, key)
        if kept is None:
            if self._ledger.hold_check(one, n, occurred_at=self._clock()):
                client = self._check_client(self._claude_key())
                verdict = check_words(raw, one, client=client, sleep=self._sleep)
                self._put_json(one, key, verdict)
                return None
            kept = dict(LOST_CHECK)
        self._ledger.settle_check(one, n, kept)
        return kept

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
            self.charge_if_paid(one)
            self._fail(one, rounds.UNCERTAIN if one.paid else rounds.NOT_STARTED)
            return
        self._settle(one)

    def give_up(self, job: JobContext) -> None:
        """The runner ran out of finish attempts: the round never stays open."""
        one = self._open_round(job)
        if one is not None:
            self.charge_if_paid(one)
            self._settle(one)

    def charge_if_paid(self, one: StyleRound) -> None:
        """A round never ends with a call that nobody booked: its real cost if the answer was
        stored, its quote if not. Raises when the answer cannot be looked for or the cost cannot be
        written, and the round stays open."""
        if one.paid and not one.cost_usd:
            answer = self._answer(one)
            self._charge(one, answer, kept=answer is not None)

    def _settle(self, one: StyleRound) -> None:
        for n in range(1, one.requested_n + 1):
            if n not in one.done:
                why = "render: it was not drawn in time" if self._out_of_time(one) else "missing"
                self._repo.note_discarded(one.tenant_id, one.id, DiscardedStyle(n, (why,)))
        status = rounds.READY if one.accepted else rounds.FAILED
        reason = None if one.accepted else rounds.NONE_VALID
        settled = self._repo.settle(
            one.tenant_id, one.id, status=status, reason=reason, at=self._clock()
        )
        logger.info(
            "brand_style_round_ai.settled tenant=%s round=%s status=%s valid=%d of=%d cost=%s",
            one.tenant_id,
            one.id,
            status,
            len(one.accepted),
            one.requested_n,
            one.cost_usd,
        )
        # only the one that made it `ready`: a repeated job or a second worker sends nothing
        if settled and status == rounds.READY:
            self._notify(one)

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

    def _assets(self, one: StyleRound) -> RoundAssets:
        """The logo, the photos and the cutouts, opened, and the photos large enough. A missing
        one fails the round while nothing was paid; after paying, its candidates cannot be
        drawn."""
        inputs = one.inputs
        data = self._read(one.tenant_id, inputs.logo_key)
        try:
            logo = prepare_logo(data or b"", from_profile=inputs.logo_from_profile)
        except ImageUnreadable as exc:
            self._refuse(one, rounds.LOGO_UNREADABLE, exc)
        least = REVIEWED_PHOTO_SIDE if one.trigger == rounds.TRIGGER_AUTOMATIC else MIN_PHOTO_SIDE
        images: dict[str, bytes] = {}
        for photo in request_photos(inputs):
            data = self._read(one.tenant_id, photo.object_key) or b""
            try:
                size = image_size(data)
            except ImageUnreadable as exc:
                self._refuse(one, rounds.PHOTO_UNREADABLE, exc)
            if min(size) < least:
                self._refuse(one, rounds.PHOTO_TOO_SMALL, ValueError(f"{size}"))
            images[photo.media_id] = data
        for cut in request_cuts(inputs):
            data = self._read(one.tenant_id, cut.object_key) or b""
            try:
                small_jpeg(data, 64)  # the whole file is read: a cut one does not open
            except ImageUnreadable as exc:
                self._refuse(one, rounds.PHOTO_UNREADABLE, exc)
            images[cut.cutout_id] = data
        return RoundAssets(logo, images)

    def _refuse(self, one: StyleRound, reason: str, cause: Exception) -> NoReturn:
        if one.paid:
            raise CandidateRefused([f"assets: {reason}"]) from cause
        self._fail(one, reason)
        raise ValueError(reason) from cause

    @staticmethod
    def _asset_reader(assets: RoundAssets) -> Callable[[str], tuple[bytes, str]]:
        def read(asset_id: str) -> tuple[bytes, str]:
            if asset_id == LOGO_ASSET:
                return assets.logo.data, assets.logo.content_type
            data = assets.images[asset_id]
            kind = image_type(data)
            # a format the browser may not read (HEIC): drawn from its JPEG
            return (data, kind) if kind else (small_jpeg(data, 2160), "image/jpeg")

        return read

    def _answer(self, one: StyleRound) -> dict[str, Any] | None:
        return self._json(one.tenant_id, self._raw_key(one))

    def _json(self, tenant_id: UUID, key: str) -> dict[str, Any] | None:
        raw = self._read(tenant_id, key, limit=MAX_RAW_BYTES)
        return json.loads(raw) if raw is not None else None

    def _put_json(self, one: StyleRound, key: str, value: Mapping[str, Any]) -> None:
        data = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self._put(one.tenant_id, key, data, "application/json")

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
    `answer` the consumption ledger gets the quote too: the interceptor only books what was
    answered. An answered call is written there again under the interceptor's own key, in case
    the database refused it then."""

    def record(
        self,
        one: StyleRound,
        *,
        cost_usd: Decimal,
        occurred_at: datetime,
        answer: Mapping[str, Any] | None,
    ) -> bool:
        booked = self._event(
            one,
            usage_event_id(one.id),
            unit=USAGE_UNIT,
            model_id=one.model_id,
            tokens=answer["usage"] if answer is not None else {},
            cost_usd=cost_usd,
            occurred_at=occurred_at,
        )
        if answer is None:
            self._ledger_row(
                one,
                feature=FEATURE,
                model_id=one.model_id,
                cost_usd=cost_usd,
                prompt_version=one.prompt_version,
                key=f"brand-style-round:{one.id}",
                since=one.vendor_request_started_at,
            )
        elif answer.get("id"):
            usage = answer["usage"]
            ledger_sink(
                ClaudeConsumption(
                    attribution=round_attribution(one),
                    model_id=one.model_id,
                    model_revision=answer.get("model"),
                    input_tokens=usage["input_tokens"],
                    output_tokens=usage["output_tokens"],
                    cache_read_tokens=usage["cache_read_input_tokens"],
                    cache_creation_tokens=usage["cache_creation_input_tokens"],
                    cost_usd=cost_usd,
                    priced=True,
                    response_id=answer["id"],
                )
            )
        return booked

    def hold_check(self, one: StyleRound, n: int, *, occurred_at: datetime) -> bool:
        return self._event(
            one,
            check_event_id(one.id, n),
            unit=CHECK_USAGE_UNIT,
            model_id=CHECK_MODEL.model_id,
            tokens={},
            cost_usd=CHECK_CAP_USD,
            occurred_at=occurred_at,
        )

    def settle_check(self, one: StyleRound, n: int, check: Mapping[str, Any]) -> None:
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415

        from qualify_api.creative import models as orm  # noqa: PLC0415

        cost, held_at = Decimal(check["cost_usd"]).quantize(Decimal("0.000001")), None
        with tenant_session(one.tenant_id) as session:
            event = session.get(
                orm.CreativeUsageEvent, check_event_id(one.id, n), with_for_update=True
            )
            if event is not None:
                held_at = event.occurred_at
                self._spend(session, one, cost - Decimal(event.cost_usd))
                event.cost_usd = cost
                event.input_tokens = check.get("input_tokens", 0)
                event.output_tokens = check.get("output_tokens", 0)
        if cost and not check["answered"]:
            self._ledger_row(
                one,
                feature=CHECK_FEATURE,
                model_id=CHECK_MODEL.model_id,
                cost_usd=cost,
                prompt_version=ROUND_PROMPT_VERSION,
                key=f"brand-style-check:{one.id}:{n}",
                since=held_at,
            )

    @staticmethod
    def _ledger_row(
        one: StyleRound,
        *,
        feature: str,
        model_id: str,
        cost_usd: Decimal,
        prompt_version: str,
        key: str,
        since: datetime | None,
    ) -> None:
        """The quote of a call whose answer was lost, unless the interceptor booked the answer
        before the worker died. The brand has one round open and its calls go one by one, so an
        answered call of this feature `since` this one started is this one."""
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415
        from sqlalchemy import select  # noqa: PLC0415

        from qualify_api.consumption import record_now  # noqa: PLC0415
        from qualify_api.consumption.models import ConsumptionLedger  # noqa: PLC0415

        if since is not None:
            answered = (
                select(ConsumptionLedger.id)
                .where(ConsumptionLedger.brand_id == one.brand_id)
                .where(ConsumptionLedger.operation == feature)
                .where(ConsumptionLedger.created_at >= since)
                .where(ConsumptionLedger.idempotency_key.startswith(f"{ANTHROPIC}:"))
            )
            with tenant_session(one.tenant_id) as session:
                if session.scalar(answered.limit(1)) is not None:
                    return
        record_now(
            tenant_id=one.tenant_id,
            brand_id=one.brand_id,
            operation=feature,
            provider=ANTHROPIC,
            model_id=model_id,
            cost_usd=cost_usd,
            metadata={"answer_lost": True, "prompt_version": prompt_version},
            pricing_table_version=one.pricing_table_version,
            idempotency_key=key,
        )

    @staticmethod
    def _spend(session: Any, one: StyleRound, cost_usd: Decimal) -> None:
        from sqlalchemy import select  # noqa: PLC0415

        from qualify_api.creative import models as orm  # noqa: PLC0415

        config = session.scalar(
            select(orm.CreativeEngineConfig)
            .where(orm.CreativeEngineConfig.brand_id == one.brand_id)
            .with_for_update()
        )
        if config is not None:
            config.budget_spent_usd = Decimal(config.budget_spent_usd) + cost_usd

    def _event(
        self,
        one: StyleRound,
        event_id: UUID,
        *,
        unit: str,
        model_id: str,
        tokens: Mapping[str, int],
        cost_usd: Decimal,
        occurred_at: datetime,
    ) -> bool:
        from qualify_creative.enums import PaidBy  # noqa: PLC0415
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415
        from sqlalchemy.dialects.postgresql import insert  # noqa: PLC0415

        from qualify_api.creative import models as orm  # noqa: PLC0415

        with tenant_session(one.tenant_id) as session:
            booked = session.scalar(
                insert(orm.CreativeUsageEvent)
                .values(
                    id=event_id,
                    tenant_id=one.tenant_id,
                    brand_id=one.brand_id,
                    draft_id=None,
                    provider=ANTHROPIC,
                    model_id=model_id,
                    unit=unit,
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
            self._spend(session, one, cost_usd)
        return True


def _claude(api_key: str) -> Any:
    """One try, bounded: a retry inside the SDK would be a second paid call we cannot see."""
    return default_client(api_key).with_options(max_retries=0, timeout=CALL_TIMEOUT_SECONDS)


def _check_claude(api_key: str) -> Any:
    return default_client(api_key).with_options(max_retries=0, timeout=CHECK_TIMEOUT_SECONDS)


def render_drawer(render_url: str) -> Drawer:
    from qualify_creative.render.client import RemotionRenderClient  # noqa: PLC0415

    client = RemotionRenderClient(render_url)
    return lambda request, read_asset: compose_brand_still(
        client, request, read_asset=read_asset, timeout_seconds=STILL_TIMEOUT_SECONDS
    )


def _render_ready(render_url: str) -> Callable[[], bool]:
    from qualify_creative.render.client import RemotionRenderClient  # noqa: PLC0415

    client = RemotionRenderClient(render_url)

    def check() -> bool:
        try:
            ready = bool(client.health().get("bundleReady"))  # it answers before it can draw
        except Exception as exc:  # noqa: BLE001 — down, whatever the error
            logger.warning("brand_style_round_ai.render_down error=%s", type(exc).__name__)
            return False
        return ready

    return check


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
        check_client=_check_claude,
        draw=render_drawer(render_url),
        render_ready=_render_ready(render_url),
        notify=send_ready_mail,
    )
