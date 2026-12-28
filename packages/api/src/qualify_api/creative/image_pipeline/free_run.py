"""«Diseño libre» (docs/plan-diseno-libre.md): Claude designs the whole piece as HTML and CSS, sees
it drawn, corrects it up to three times, and the piece is the last drawing that broke no rule.

Only with `QUALIFY_FREE_DESIGN` on for the business and for the pieces of `free_scope`. Off,
`draw_freely` returns None at once: nothing is read, saved nor recorded, and the piece is today's.

**What decides.** The model places and paints; the system owns the facts (`{{key}}`), refuses what
is unsafe, invented or without proof (`free_page`, `free_checks`) and measures that the price is
seen (`draw_free_still`). A page is good only when all of that said yes. A drawing that fails, or
that the service ends because it draws for too long, is a problem of the page, told to the model
like the others.

**Money.** At most `PIECE_USD` a piece, held before every call (`free_steps`). At the cap, or when
the model stops answering, the piece is the last good drawing; with none, today's.

**A failure never costs the piece.** `FreeOutcome` without a slide carries the notice and the caller
goes on with today's piece. When the owner asked for another version of a piece that already IS a
free design, the one they see stays (`_missed`). The render service not answering, or busy with
others, is not the design's failure: the piece waits (`Steps.wait_for_render`), and only after ten
minutes goes on without this drawing.

**Which way each piece went** is in its first file (`FREE_PATH_PARAM`) and in one log line.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from contextlib import nullcontext
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from uuid import UUID

from qualify_creative.enums import FailureReason
from qualify_creative.photo.normalize import to_meta_jpeg
from qualify_creative.render.client import RenderServiceError
from qualify_creative.render.free_still import (
    SIZE_FOR_FORMAT,
    FreeStill,
    FreeStillFailed,
    FreeStillRefused,
    FreeStillRequest,
    draw_free_still,
    engine_revision,
)
from qualify_creative.router import BudgetContext
from qualify_creative.schemas import BrandKit, ContentBrief, CopyPayload

from qualify_api.claude_tools import (
    PRICING_TABLE_VERSION,
    Attribution,
    Meter,
    MissingAPIKey,
    api_key_from_env,
    default_client,
    messages_create,
    worst_turn_usd,
)
from qualify_api.creative import pipeline
from qualify_api.creative.free_design_switch import FREE_DESIGN, free_design_enabled
from qualify_api.creative.image_pipeline import compose_run, layer_run
from qualify_api.creative.image_pipeline.compose_run import ComposedSlide, RenderUnavailable
from qualify_api.creative.image_pipeline.free_checks import (
    CHECK_PROMPT_VERSION,
    CHECK_USD,
    EXAMPLE_PROMPT_VERSION,
    SmallCalls,
    copied,
    counts_of,
    free_problems,
    judged_problems,
    lines_of,
    slots,
)
from qualify_api.creative.image_pipeline.free_note import note_of_the_piece
from qualify_api.creative.image_pipeline.free_order import (
    INFO_KEYS,
    PRICE_KEY,
    CannotOrder,
    Materials,
    digest,
    freeze,
    materials,
)
from qualify_api.creative.image_pipeline.free_page import Page, build_page, read_answer
from qualify_api.creative.image_pipeline.free_prompt import (
    MAX_REVIEWS,
    MAX_TOKENS,
    MIN_TOKENS,
    MODEL,
    PIECE_USD,
    PROMPT_VERSION,
    SYSTEM,
    first_turn,
    review_turn,
)
from qualify_api.creative.image_pipeline.free_scope import takes_free_design, why_not_free
from qualify_api.creative.image_pipeline.free_steps import (
    CHECK_TRIES,
    DECISION_STEP,
    DESIGN_TRIES,
    EXAMPLE_STEP,
    Answer,
    CallStopped,
    NotSent,
    RenderGone,
    Steps,
    claims_step,
    design_step,
    draw_step,
    saved_calls,
)
from qualify_api.creative.image_pipeline.layer import layer_enabled
from qualify_api.creative.image_pipeline.layer_run import QUEUE_SIGNALS
from qualify_api.creative.image_pipeline.style_check import CHECK_MODEL
from qualify_api.creative.image_pipeline.style_context import DbStyleContext
from qualify_api.creative.image_pipeline.style_notices import (
    FREE_CAUSE,
    FREE_FALLBACK_PARAM,
    FREE_KEPT_TEXT,
    FREE_NOTE_PARAM,
    FREE_PATH_PARAM,
    FREE_STYLE_PARAM,
)
from qualify_api.creative.image_pipeline.style_run import STYLE_DECISION_STEP
from qualify_api.creative.media import JPEG, LayerWrite, MediaUsage, _MediaFailed, _Saver

if TYPE_CHECKING:
    from qualify_api.creative.media import MediaProducer

logger = logging.getLogger(__name__)

#: of this module: raise it when the rules or the order of the steps change what comes out
PIPELINE_VERSION = "diseno-libre-3"
FEATURE = "free-design"
#: a business that stops at its monthly cap starts a design only with room for today's piece too
ROOM_USD = 2 * PIECE_USD
#: a worker told to stop has 300 s (`stop_grace_period`) for the call that is out AND its save
CALL_SECONDS = 240.0
#: counting the tokens goes right before a call, in the same pass
COUNT_SECONDS = 15.0
NOT_DRAWN = "el diseño no se pudo dibujar, hazlo más simple"
SWITCHED_OFF = "switched_off"
NO_ROOM = "no_month_room"
#: why the piece is today's with nothing to tell the owner: no design was tried, or we stopped it
_SILENT = frozenset({SWITCHED_OFF, NO_ROOM})


def call_timeout() -> Any:
    """How long each part of a call may take. The SDK's own type: it refuses `httpx.Timeout`."""
    import anthropic  # noqa: PLC0415 - lazy, like `claude_tools.default_client`

    return anthropic.Timeout(CALL_SECONDS, connect=10, write=20, pool=10)


@dataclass(frozen=True)
class FreeOutcome:
    """The free design, or why the piece is today's: `params` go with its first file."""

    slide: ComposedSlide | None = None
    params: Mapping[str, Any] = field(default_factory=dict)


class _PieceCap(Exception):
    """What is left does not pay another call."""


@dataclass(frozen=True)
class _Good:
    """A drawing that passed every check."""

    round: int
    document: str
    page: Page
    drawn: Mapping[str, Any]
    #: `_Rounds.said`, the same one: a later yes to this drawing goes in it too
    said: Mapping[int, str]


@dataclass
class _Piece:
    """One piece being designed."""

    producer: MediaProducer
    save: _Saver
    steps: Steps
    attribution: Attribution
    material: Materials
    _client: Any = None

    @property
    def client(self) -> Any:
        if self._client is None:
            self._client = getattr(self.producer, "_free_client", None) or default_client(
                api_key_from_env()
            ).with_options(max_retries=0, timeout=call_timeout())
        return self._client

    @property
    def small(self) -> SmallCalls:
        return SmallCalls(self.client, self.attribution)


# -- before anything of a pass ------------------------------------------------------------------


def saved_free_spend(producer: MediaProducer, brief: ContentBrief, usage: list[MediaUsage]) -> None:
    """Books what the design's calls of earlier passes cost, before this pass can fail or take
    another way. Reads nothing outside the queue nor in the first pass of a piece."""
    run = pipeline.current_preparation()
    if run is None or run.version <= 1 or not takes_free_design(brief):
        return
    store = pipeline.PipelineStore()
    decision, billed = saved_calls(run, store)
    for stats in billed:
        layer_run._append(producer, usage, stats)
    if decision is not None and decision["result"] is None and not free_design_on(run.tenant_id):
        # turned off with the design half made: today's piece, and it never comes back to this one
        _end(run, store, {"code": SWITCHED_OFF})


def free_design_on(tenant_id: UUID) -> bool:
    """The switch, and the text layer it falls back on."""
    return free_design_enabled(tenant_id) and layer_enabled(tenant_id=tenant_id)


def _end(run: pipeline.Preparation, store: Any, fallback: Mapping[str, Any]) -> None:
    store.complete_step(
        run.tenant_id,
        identity={**run.params(), "s": DECISION_STEP},
        result={"fallback": dict(fallback)},
        run=run,
    )


# -- the piece ----------------------------------------------------------------------------------


def draw_freely(
    producer: MediaProducer,
    *,
    tenant_id: UUID,
    draft_id: UUID,
    brief: ContentBrief,
    copy: CopyPayload,
    kit: BrandKit,
    brand_name: str,
    logo_key: str | None,
    save: _Saver,
    usage: list[MediaUsage],
    budget: BudgetContext | None = None,
) -> FreeOutcome | None:
    """The piece designed by Claude; without a slide, why it is today's. None: the business does
    not have it. Raises when it failed and the owner keeps the free design they see."""
    if not free_design_on(tenant_id):
        return None
    run = pipeline.current_preparation()

    def todays(why: str) -> FreeOutcome:
        if run is None or run.version <= 1:
            _log_path(draft_id, why)
        return FreeOutcome(params={FREE_PATH_PARAM: why})

    if why := why_not_free(brief):
        return todays(why)
    store = pipeline.PipelineStore() if run is not None else None
    decided = store.load_step(run, DECISION_STEP) if run is not None and store else None
    if decided is None:
        if run is not None and store is not None and _todays_began(run, store):
            return todays("began_before")
        if budget is not None and budget.hard_stop and budget.remaining_usd < ROOM_USD:
            if run is not None and store is not None:  # later passes say the same
                store.save_step(run, DECISION_STEP, {}, None)
                _end(run, store, {"code": NO_ROOM})
            return todays(NO_ROOM)
    context = getattr(producer, "_style_context", None) or DbStyleContext()
    if decided is not None and (missed := (decided["result"] or {}).get("fallback")):
        return _missed(context, tenant_id, draft_id, save.revision, missed)

    clock = getattr(producer, "_compose_clock", None) or compose_run._now
    steps = Steps(
        clock=clock,
        book=lambda stats: layer_run._append(producer, usage, stats),
        run=run,
        store=store,
    )
    kept = pipeline.lease_kept(store, run) if run is not None else nullcontext()
    with kept:
        try:
            frozen = (decided or {}).get("request")
            if frozen is None:
                frozen = freeze(
                    producer,
                    context,
                    tenant_id=tenant_id,
                    brief=brief,
                    copy=copy,
                    kit=kit,
                    brand_name=brand_name,
                    logo_key=logo_key,
                )
            frozen = steps.save(DECISION_STEP, frozen)["request"]
            piece = _Piece(
                producer,
                save,
                steps,
                Attribution(tenant_id, FEATURE, brief.brand_id, PROMPT_VERSION, draft_id),
                materials(producer, frozen),
            )
            slide = _design(piece, frozen)
            _log_path(draft_id, FREE_DESIGN)
            return FreeOutcome(slide)
        except (*QUEUE_SIGNALS, _MediaFailed):
            raise  # the piece waits, or the render service is down: today's piece would too
        except CannotOrder as exc:
            code, detail = exc.code, exc.detail
        except MissingAPIKey:
            code, detail = "no_model", ""
        except RenderGone as exc:
            code, detail = "render_down", str(exc)
        except Exception as exc:  # noqa: BLE001 - the design never costs the piece
            logger.warning("draft %s: the free design failed", draft_id, exc_info=True)
            code, detail = "failed", type(exc).__name__
        fallback = {
            "code": code,
            "detail": detail,
            "usd": _usd(steps.spent - steps.unconfirmed),
            "unconfirmed_usd": _usd(steps.unconfirmed),
        }
        if run is not None and store is not None:
            if store.load_step(run, DECISION_STEP) is None:
                store.save_step(run, DECISION_STEP, {}, None)
            _end(run, store, fallback)
    _log_path(draft_id, code, detail)
    return _missed(context, tenant_id, draft_id, save.revision, fallback)


def _log_path(draft_id: UUID, path: str, detail: str = "") -> None:
    """One line for each piece of a business that has it on."""
    logger.info("free_design.path draft_id=%s path=%s detail=%s", draft_id, path, detail or "-")


def _todays_began(run: pipeline.Preparation, store: Any) -> bool:
    """Today's piece is already half made (the switch was turned on meanwhile): it finishes."""
    began = (STYLE_DECISION_STEP, layer_run.LAYER_STEPS[0], run.step)
    return any(store.load_step(run, step) is not None for step in began)


def _missed(
    context: Any, tenant_id: UUID, draft_id: UUID, revision: int, fallback: Mapping[str, Any]
) -> FreeOutcome:
    path = {FREE_PATH_PARAM: str(fallback["code"])}
    if fallback["code"] in _SILENT:
        return FreeOutcome(params=path)
    if revision > 1 and context.shows_free_design(tenant_id, draft_id):
        # they asked for another version of a free design: the one they see stays
        raise _MediaFailed(
            FailureReason.RENDER_ERROR.value,
            FREE_KEPT_TEXT,
            raw=f"free design {fallback['code']}: {fallback.get('detail', '')}",
            cause=FREE_CAUSE + str(fallback["code"]),
        )
    return FreeOutcome(params={FREE_FALLBACK_PARAM: dict(fallback), **path})


# -- the rounds ---------------------------------------------------------------------------------


def _design(piece: _Piece, frozen: Mapping[str, Any]) -> ComposedSlide:
    """First design, then up to `MAX_REVIEWS` corrections. Raises `CannotOrder` without a page that
    passed everything."""
    rounds = _Rounds(piece, _example(piece))
    try:
        stopped = _go_round(piece, rounds)
    except QUEUE_SIGNALS:
        raise
    except Exception as exc:  # noqa: BLE001 - what was good before it is still good
        if rounds.good is None:
            raise
        logger.warning("free design: a round failed, its last good drawing is used", exc_info=True)
        stopped = "render_down" if isinstance(exc, RenderGone) else type(exc).__name__
    if rounds.good is None:
        raise CannotOrder("no_design", stopped)
    return _slide(piece, frozen, rounds, stopped)


def _go_round(piece: _Piece, rounds: _Rounds) -> str:
    """Why it ended before the model said it was done; "" when it did, or used every review."""
    for number in range(1 + MAX_REVIEWS):
        try:
            answer = _ask(piece, rounds, number)
        except _PieceCap:
            return "piece_cap"
        except CallStopped as exc:
            return f"call_{exc.code}"
        if answer["stop_reason"] in ("refusal", "max_tokens"):
            return str(answer["stop_reason"])
        returned, approved = read_answer(answer["text"])
        if returned is not None:
            rounds.take(number, returned, answer["text"])
            continue
        if not approved:
            return "no_html"
        if rounds.unread:  # the small model did not answer when this page was drawn
            rounds.read_again(number)
        if rounds.ok:
            rounds.approved = rounds.current
            rounds.said[number] = answer["text"]
        if rounds.good:
            return ""
        # a yes to a page with problems is no approval: with nothing better, it is asked again
    return ""


def _ask(piece: _Piece, rounds: _Rounds, number: int) -> Mapping[str, Any]:
    order, steps = piece.material.order, piece.steps

    def messages() -> list[dict[str, Any]]:
        content = (
            review_turn(order, rounds.document, rounds.picture(), rounds.problems)
            if number
            else first_turn(order)
        )
        return [{"role": "user", "content": content}]

    sent: list[dict[str, Any]] = []

    def hold() -> tuple[Decimal, Mapping[str, Any]]:
        client = piece.client
        sent[:] = messages()
        try:
            counted = client.messages.count_tokens(
                model=MODEL.model_id, system=SYSTEM, messages=sent, timeout=COUNT_SECONDS
            ).input_tokens
        except Exception as exc:  # noqa: BLE001 - free, and nothing was asked yet
            raise NotSent(type(exc).__name__) from exc
        # the count is an estimate, and the reading of the page is paid after it
        tokens = int(counted * 1.02) + 200
        room = PIECE_USD - steps.spent - CHECK_USD
        for allowed in range(MAX_TOKENS, MIN_TOKENS - 1, -500):
            worst = worst_turn_usd(MODEL.model_id, tokens, allowed)
            if worst is None:
                raise CannotOrder("no_price", MODEL.model_id)
            if worst <= room:
                return worst, {"max_tokens": allowed, "input_tokens": counted}
        raise _PieceCap()

    def call(request: Mapping[str, Any]) -> Answer:
        response = messages_create(
            piece.client,
            MODEL,
            attribution=piece.attribution,
            model=MODEL.model_id,
            max_tokens=int(request["max_tokens"]),
            system=SYSTEM,
            messages=sent or messages(),
            output_config={"effort": MODEL.effort},
        )
        meter = Meter(MODEL)
        meter.add(response)
        value = {
            "text": "".join(b.text for b in response.content if b.type == "text"),
            "stop_reason": response.stop_reason,
            "model_served": meter.revision,
        }
        return _answer(value, meter)

    what = {
        "kind": "design",
        "round": number,
        "model": MODEL.model_id,
        "effort": MODEL.effort,
        "prompt_version": PROMPT_VERSION,
    }
    tries = (design_step(number, attempt) for attempt in range(DESIGN_TRIES))
    _request, value = steps.paid(tries, what, hold, call)
    return value


def _answer(value: Mapping[str, Any], meter: Meter) -> Answer:
    stats = meter.stats()
    return Answer(value, stats, Decimal(str(stats.cost_usd or 0)))


def _small_hold(piece: _Piece) -> Callable[[], tuple[Decimal, Mapping[str, Any]]]:
    def hold() -> tuple[Decimal, Mapping[str, Any]]:
        assert piece.client is not None  # a missing key is known before anything is held
        if PIECE_USD - piece.steps.spent < CHECK_USD:
            raise _PieceCap()
        return CHECK_USD, {}

    return hold


def _example(piece: _Piece) -> list[str]:
    """What the example says, so that no phrase of it is copied. An example that cannot be read is
    not shown to the model at all."""
    order = piece.material.order
    if not order.examples:
        return []

    def call(_request: Mapping[str, Any]) -> Answer:
        lines, meter = piece.small.example(order.examples)
        return _answer({"lines": lines}, meter)

    what = {
        "kind": "example",
        "model": CHECK_MODEL.model_id,
        "effort": CHECK_MODEL.effort,
        "prompt_version": EXAMPLE_PROMPT_VERSION,
    }
    try:
        _request, value = piece.steps.paid([EXAMPLE_STEP], what, _small_hold(piece), call)
    except CallStopped:
        piece.material = replace(piece.material, order=replace(order, examples=()))
        return []
    return list(value["lines"])


@dataclass
class _Rounds:
    """The current page, what is wrong with it, and the last one with nothing wrong."""

    piece: _Piece
    example: list[str]
    document: str = ""
    page: Page = field(default_factory=Page)
    problems: list[str] = field(default_factory=list)
    drawn: Mapping[str, Any] | None = None
    #: the claims of the current page were not read: it cannot be the piece
    unread: bool = False
    current: int = 0
    good: _Good | None = None
    approved: int | None = None
    #: round -> what Claude answered about the current page, the one that designed it and the ones
    #: that approve it: it may leave something for the owner to confirm (`free_note`)
    said: dict[int, str] = field(default_factory=dict)
    #: the texts read so far, with their phrases: the same ones are never paid twice
    readings: list[tuple[Mapping[str, str], Mapping[str, Any]]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.drawn is not None and not self.problems and not self.unread

    def picture(self) -> bytes | None:
        """The drawing of the current page, as it was stored."""
        return self.piece.producer._read(str(self.drawn["key"])) if self.drawn else None

    def take(self, number: int, document: str, answer: str = "") -> None:
        material = self.piece.material
        self.said = {number: answer}
        self.document, self.current, self.drawn = document, number, None
        self.page = build_page(document, material.order.facts, material.files)
        self.problems = [
            *self.page.problems,
            *free_problems(self.page, material.data),
            *copied(self.page, self.example, material.data),
        ]
        self.unread = False
        if not self.page.unsafe:
            self._draw(number)
        self._read(number)
        self._settle()

    def read_again(self, number: int) -> None:
        self._read(number)
        self._settle()

    def _settle(self) -> None:
        self.problems = list(dict.fromkeys(self.problems))
        if self.ok and self.drawn is not None:
            self.good = _Good(self.current, self.document, self.page, self.drawn, self.said)

    def _read(self, number: int) -> None:
        """What the page claims, against the owner's data."""
        lines = lines_of(self.page)
        texts = slots(lines)
        self.unread = False
        if not texts:
            return
        read = next((found for asked, found in self.readings if asked == texts), None)
        if read is None:
            what = {
                "kind": "claims",
                "round": number,
                "model": CHECK_MODEL.model_id,
                "effort": CHECK_MODEL.effort,
                "prompt_version": CHECK_PROMPT_VERSION,
            }

            def call(_request: Mapping[str, Any]) -> Answer:
                phrases, meter = self.piece.small.claims(texts)
                return _answer({"read": phrases}, meter)

            tries = (claims_step(number, attempt) for attempt in range(CHECK_TRIES))
            try:
                _request, value = self.piece.steps.paid(tries, what, _small_hold(self.piece), call)
            except (CallStopped, _PieceCap):
                self.unread = True
                return
            read = value["read"]
            self.readings.append((texts, read))
        data = self.piece.material.data
        self.problems += judged_problems(lines, read, data, counts_of(self.page, data))

    # -- drawing --------------------------------------------------------------------------------

    def _draw(self, number: int) -> None:
        for attempt in range(2):
            result = self._drawn(number, attempt)
            if result["status"] == "drawn":
                self.drawn = result
                self.problems += result["price_problems"]
                return
            if result["status"] == "refused":
                break
        self.problems.append(f"{NOT_DRAWN} ({result['detail']})")

    def _drawn(self, number: int, attempt: int) -> Mapping[str, Any]:
        """One drawing, kept with its file, and the pass ends. Free: a pass that dies here draws it
        again."""
        steps, step, material = self.piece.steps, draw_step(number, attempt), self.piece.material
        order = material.order
        request = FreeStillRequest(
            html=self.page.html,
            images={n: b for n, b in material.files.items() if f"asset:{n}" in self.page.html},
            fonts=order.families,
            format=_ratio(order.size),
            price=order.facts[order.price_key] if order.price_key else None,
            attempt=attempt,
        )
        row = steps.load(step) or steps.save(step, {"kind": "drawing", "job_id": request.job_id()})
        if row["result"] is not None:
            if row["result"]["status"] == "gone":
                raise RenderGone(row["result"]["detail"])
            return row["result"]
        steps.before_render(number, attempt)
        try:
            still = _composer(self.piece.producer)(request)
        except FreeStillRefused as exc:
            result = {"status": "refused", "detail": type(exc).__name__}
        except Exception as exc:  # noqa: BLE001 - told apart as today's compositor does
            if isinstance(exc, FreeStillFailed):  # it ran: too heavy, or a file did not load
                again = exc.code == "dependency_failed"
                result = {"status": "again" if again else "refused", "detail": exc.code}
            elif (kind := _kind(exc)) == "outage":
                try:
                    steps.wait_for_render(number, attempt, compose_run._code(exc))
                except RenderGone as gone:
                    steps.done(step, {"status": "gone", "detail": str(gone)})
                    raise
            elif kind == "transient":
                result = {"status": "again", "detail": compose_run._code(exc)}
            else:
                raise
        else:
            key = self.piece.save(f"diseno-{number + 1}.jpg", to_meta_jpeg(still.png), JPEG)
            result = {
                "status": "drawn",
                "key": key,
                "job_id": still.job_id,
                "price_problems": list(still.price_problems),
            }
        steps.done(step, result)
        steps.pause(f"free design: drawing {step} is saved")
        return result


def _kind(exc: Exception) -> str:
    """Today's compositor counts a 500 of the service as one try of two. Here giving up on a drawing
    costs another paid round, so it is waited for like any other outage, up to its clock."""
    broken = isinstance(exc, RenderServiceError) and exc.status >= 500
    return "outage" if broken else compose_run._kind(exc)


def _ratio(size: tuple[int, int]) -> str:
    return next(ratio for ratio, dimensions in SIZE_FOR_FORMAT.items() if dimensions == size)


def _usd(value: Decimal) -> str:
    return f"{round(value, 6).normalize():f}"


def _composer(producer: MediaProducer) -> Callable[[FreeStillRequest], FreeStill]:
    remotion = getattr(producer, "_remotion", None)

    def draw(request: FreeStillRequest) -> FreeStill:
        if remotion is None:
            raise RenderUnavailable("no render service configured")
        return draw_free_still(remotion.client, request)

    return getattr(producer, "_free_composer", None) or draw


# -- what is stored -----------------------------------------------------------------------------


def _slide(
    piece: _Piece,
    frozen: Mapping[str, Any],
    rounds: _Rounds,
    stopped: str,
) -> ComposedSlide:
    good, steps = rounds.good, piece.steps
    assert good is not None
    keys = {key: f"{{{{{key}}}}}" for key in frozen["facts"]}
    # the page with its keys instead of the values: what the system wrote can be told apart
    clean = build_page(good.document, keys, piece.material.files)
    used = [key for key in dict.fromkeys(good.page.keys) if key in frozen["facts"]]
    price = frozen["price"]
    product = frozen.get("product_id")
    spec = {
        "html": clean.html,
        "format": frozen["format"],
        "size": list(piece.material.order.size),
        "fonts": frozen["families"],
        "facts": {key: frozen["facts"][key] for key in used},
        # what `business_info.stale` compares with today's data
        "info_blocks": [
            {"kind": INFO_KEYS[key], "value": frozen["info"][key]}
            for key in used
            if key in INFO_KEYS
        ],
        "price_ref": {"product_id": product} if PRICE_KEY in used and product else None,
        "product_id": product,
        "files": frozen["files"],
        "example_source": frozen["example_source"] if piece.material.order.examples else "none",
        "style_version_id": frozen["style_version_id"],
        "inputs_sha256": digest(frozen),
        "model": MODEL.model_id,
        "effort": MODEL.effort,
        "max_tokens": MAX_TOKENS,
        "prompt_version": PROMPT_VERSION,
        "check_model": CHECK_MODEL.model_id,
        "check_prompt_version": CHECK_PROMPT_VERSION,
        "pipeline_version": PIPELINE_VERSION,
        "pricing_table_version": PRICING_TABLE_VERSION,
        "engine_revision": engine_revision(),
        "calls": steps.calls,
        "usd": _usd(steps.spent - steps.unconfirmed),
        "unconfirmed_usd": _usd(steps.unconfirmed),
        "round": good.round,
        "approved_round": rounds.approved,
        "stopped": stopped,
    }
    layer = LayerWrite(
        spec=spec,
        spec_sha256=digest(spec),
        layout_id=FREE_DESIGN,
        layout_version=1,
        model_id=MODEL.model_id,
        prompt_version=PROMPT_VERSION,
    )
    note = note_of_the_piece(list(good.said.values()), frozen["facts"])
    params = {
        "printed": {"title": True, "price": PRICE_KEY in used},
        "composer": FREE_DESIGN,
        FREE_PATH_PARAM: FREE_DESIGN,
        "compose_job_id": good.drawn["job_id"],
        "compose_engine_revision": engine_revision(),
        "compose_cost_usd": "0",
        "layer_spec_sha256": layer.spec_sha256,
        "layer_model_id": layer.model_id,
        "layer_prompt_version": layer.prompt_version,
        "free_design_usd": spec["usd"],
        "free_design_unconfirmed_usd": spec["unconfirmed_usd"],
        **({FREE_STYLE_PARAM: frozen["style_version_id"]} if frozen["style_version_id"] else {}),
        **({FREE_NOTE_PARAM: note} if note else {}),
        **price,
    }
    return ComposedSlide(0, str(good.drawn["key"]), None, layer, params)


__all__ = ["PIPELINE_VERSION", "FreeOutcome", "draw_freely", "free_design_on", "saved_free_spend"]
