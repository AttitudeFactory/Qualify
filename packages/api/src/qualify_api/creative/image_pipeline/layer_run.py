"""Running the layer stage inside a generation (m-25017283) — only with
`QUALIFY_IMAGE_LAYER=on`; off, `run_layer_stage` returns at once and nothing changes.

For the advertising image it runs between the base and the composition; for a gallery,
after its slides are made (one call with every generated slide's base, ADR 49 §2.5) and
only once none of them is still pending. When Claude reports invented text in a Seedream
base, the base is regenerated ONCE: first the slide's row in `piece_base_regenerations` is
claimed (the unique key is the cap, 0168), then the base stage makes that scene again and
the layer is asked for once more.

**Replays pay nothing twice.** Inside a queue preparation every layer call is a pipeline
step of its own, in fixed slots outside the router's numbering (`LAYER_STEPS`): the answer
AND the bases it claimed for regeneration are saved with the step, so a replay reads them
back instead of calling Claude or the database again, and makes the same regeneration
router calls in the same order — the router replays their saved Seedream results. A step
left `in_flight` (a crash after a paid call) is never repeated: that pass has no layer.

**Money.** Both Claude calls of one piece draw on ONE `DollarMeter` (`LAYER_BUDGET_USD`);
what the first call spent is saved with its step and charged back to the meter on a
replay, so a crash between the two calls never hands the second a fresh cap. The Seedream
regeneration is not a layer cost: it goes through the router and bills the piece's
`BudgetContext`, like any scene.

**Step numbers.** A regeneration is one router call, so it moves `run.step` by one. That is
safe only because no router call follows the layer stage in `produce()`: the flyer composes
locally after it, the gallery's closing slide is drawn locally. Anything that adds a router
call after this stage must move it before, or replays would read the wrong steps
(`test_no_router_call_follows_the_layer_stage` pins it).

A second call that fails (budget refused, model error) drops only the regenerated slides'
layers: the other slides keep the first answer's, on the first pass and on a replay alike.

Follow-up (2026-11-15, catalog `layout_version` 2, then 3): a step saved under an older catalog
no longer validates, so its replay falls to «no layer» before the regeneration loop — the
claimed regenerations are not made again on that pass. None exist (the switch is off).

Nothing here may cost the owner the piece: any failure (the switch on without a key, the
model, the budget, the database) is logged and the piece goes on without a layer. The
queue's own signals (deferred, pending, checkpoint lost) are never swallowed.

**The rewrite** (m-25040499, ADR 49 §8.1 D5): when the compositor refuses a layer (a price
wider than its box in every layout of the chain), `rewrite_layers` asks Claude ONCE more for
those images, with the reason, on the SAME meter as the stage's calls (step `LAYER_STEPS[2]`).
Its failure is the caller's to handle: a priced piece is never published without its price.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from uuid import UUID

from qualify_creative.layer_spec import LayerSpec
from qualify_creative.layer_spec.text_rules import normalise
from qualify_creative.schemas import ContentBrief, CopyPayload

from qualify_api.claude_tools import CallStats, ClaudeToolError, DollarMeter
from qualify_api.creative import pipeline
from qualify_api.creative.image_pipeline.base import BaseScene
from qualify_api.creative.image_pipeline.layer import (
    CAROUSEL,
    FREE_IDEA,
    LAYER_BUDGET_USD,
    LAYER_MODEL,
    LAYER_PROMPT_VERSION,
    PRODUCT_PROMOTION,
    BusinessFacts,
    CatalogProduct,
    LayerRequest,
    LayerResult,
    SlideInput,
    layer_enabled,
    price_required,
    price_slots,
    write_layers,
)
from qualify_api.creative.image_pipeline.program_title import PROGRAM_TITLE_SUFFIX
from qualify_api.creative.image_pipeline.style_unit_labels import sentences_in
from qualify_api.creative.media import LayerWrite, MediaUsage, _MediaPending
from qualify_api.creative.queue_dispatch import CheckpointError, GenerationDeferred

if TYPE_CHECKING:
    from qualify_api.creative.media import MediaProducer

logger = logging.getLogger(__name__)

#: The pipeline step slots of the layer calls: the first call, then the call after a
#: regeneration. Negative and fixed, like the frozen inputs (-1…-3), so they never shift
#: the router's step numbers whether the switch is on or off.
LAYER_STEPS = (-100, -101, -102)
#: The one more call for the texts of a piece that lost the brand's style (`style_fallen`).
FALLEN_STEP = -103
#: The prompt version a rewritten layer is recorded with (its prompt carries the correction).
REWRITE_SUFFIX = "+reescritura"
#: The queue's signals: the stage re-raises them, never turns them into «no layer».
QUEUE_SIGNALS = (GenerationDeferred, CheckpointError, _MediaPending)


@dataclass(frozen=True)
class LayerOutcome:
    """The scenes (a regenerated one replaces its first) and the layers, by position."""

    scenes: dict[int, BaseScene]
    layers: dict[int, LayerWrite]
    regenerated: tuple[int, ...] = ()
    #: m-25040499: what the compose step needs to ask for a rewrite on the same meter, and
    #: each catalog product's printed price (product id → `price_label`)
    request: LayerRequest | None = None
    budget: DollarMeter | None = None
    prices: Mapping[str, str] = field(default_factory=dict)
    #: how the piece's price was decided (for the compose provenance and the Pillow cover)
    price: PiecePrice | None = None
    #: the piece's usage list (m-25042157): the rewrite books its call into it too
    usage: list[MediaUsage] | None = None
    #: m-25042541: the brief carries a price and the stage failed before it could build the
    #: request (the catalog unreadable): the piece still must not come out without it
    price_unresolved: bool = False
    #: what a rewritten layer still has to pass, for free, in a piece that lost the brand's style
    #: (`style_fallen`): the layer to draw, None for none
    settle: Callable[[LayerWrite], LayerWrite | None] | None = None
    #: m-25397970: by position, the sentences whose days are not on the image because their limit
    #: is not (`LayerResult.days_left_out`), for the notice of what is missing; a rewrite adds its
    #: own. Only of `owner_words`, what the owner typed or may have, never of a proposal; "" when
    #: `style_missed` tells it, which knows what two models read
    days: dict[int, list[str]] = field(default_factory=dict)
    owner_words: str = ""
    #: by position, what the compositor draws, with its own `days`, when it refuses the layer
    #: (`LayerResult.spare`)
    spare: dict[int, tuple[LayerWrite, list[str]]] = field(default_factory=dict)


def _default_writer(request: LayerRequest, *, budget: DollarMeter) -> LayerResult:
    from qualify_api.claude_tools import api_key_from_env  # noqa: PLC0415

    return write_layers(request, api_key=api_key_from_env(), budget=budget)


def _default_claim(**kwargs: Any) -> bool:
    from qualify_api.creative.layer_store import claim_base_regeneration  # noqa: PLC0415

    return claim_base_regeneration(**kwargs)


def _default_context(
    tenant_id: UUID, brand_id: UUID, product_ref: str | None
) -> tuple[BusinessFacts, tuple[CatalogProduct, ...]]:
    from qualify_api.creative.layer_store import (  # noqa: PLC0415
        load_business_facts,
        load_catalog_products,
    )

    return (
        load_business_facts(tenant_id, brand_id),
        load_catalog_products(tenant_id, brand_id, product_ref),
    )


def _seams(producer: MediaProducer) -> tuple[Callable[..., Any], ...]:
    """The producer's own seams when it has them (tests), else the production ones."""
    return (
        getattr(producer, "_layer_writer", None) or _default_writer,
        getattr(producer, "_layer_claim", None) or _default_claim,
        getattr(producer, "_layer_context", None) or _default_context,
    )


@dataclass(frozen=True)
class SavedProduct(CatalogProduct):
    """A catalog product with the currency of its price: «$22.000» is money of two countries."""

    currency: str = ""


#: The product whose catalog price a styled image prints (its layer spec names none).
PRICE_PRODUCT_PARAM = "price_product_id"
#: "yes" when the price is of one of several products: whose it is cannot be told later.
PRICE_SHARED_PARAM = "price_shared"


@dataclass(frozen=True)
class PiecePrice:
    """m-25040499: the price this piece prints, decided ONCE from the catalog (ADR 49:
    «precio del catálogo»): `label` is the product's CURRENT catalog label ("" = the piece
    shows no price), `status` why, `brief_line` what the brief said when it was made."""

    #: hidden | matches | changed | edited | product_not_found | ambiguous | no_price_today |
    #: no_slide
    status: str
    brief_line: str = ""
    label: str = ""
    product_id: str = ""
    #: the price is right and its product is not known: `product_id` is one of several, to print the
    #: price by, and nothing else of that product may be said
    shared: bool = False

    def provenance(self) -> dict[str, str]:
        return {
            "price_status": self.status,
            "brief_price_line": self.brief_line,
            "catalog_price_label": self.label,
            # always written: a kept slide's params must not keep an earlier mark
            PRICE_SHARED_PARAM: "yes" if self.shared else "",
        }

    def product_param(self) -> dict[str, str]:
        """Which product the printed price is of; nothing when none is printed or when it
        is one of several products (`shared`)."""
        if not (self.label and self.product_id) or self.shared:
            return {}
        return {PRICE_PRODUCT_PARAM: self.product_id}


def resolve_piece_price(
    found: Sequence[CatalogProduct],
    *,
    price_line: str,
    product_ref: str | None,
    edited: bool = False,
) -> tuple[tuple[CatalogProduct, ...], PiecePrice]:
    """The product of the piece among `found` (the catalog's matches for `product_ref`) and the
    price it prints. Title, texts and price belong to ONE product, tied by its identity, so it is
    the only one returned. When nothing tells several apart, all of them are, without a price: the
    piece may name none.

    The brief's `price_line` only says whether the piece shows a price; the figure is the catalog's
    TODAY — never the stale line — except when the owner typed it for this piece (`edited`,
    m-25042541: what the caption says, printed as is):

    - no `price_line` (the angle hides it): no price;
    - the brief's product is found and priced today: its current label is printed, also when it
      changed since the brief (logged, recorded);
    - several candidates, and the owner typed the price or all have the same one: that price is
      true of any of them, so it is printed (`PiecePrice.shared`) with the name the owner chose,
      `product_ref`, and never that of a candidate;
    - not found, several candidates with nothing to tell them apart, or no price today: the
      piece shows no price (recorded, logged) — nothing required, nothing accepted.

    The product: the only one named exactly like `product_ref`, else the only match, else, among
    those, the only one whose label is the brief's line. A typed price tells nothing of them."""
    line, chosen = price_line.strip(), (product_ref or "").strip()

    def says_line(product: CatalogProduct) -> bool:
        return product.price_text.strip() == line

    named = [p for p in found if p.name.strip().casefold() == chosen.casefold()] or list(found)
    if line and not edited:
        named = list(filter(says_line, named)) or named
    product = named[0] if len(named) == 1 else None
    unpriced = tuple(replace(p, has_price=False) for p in ([product] if product else found))
    if not line:
        return unpriced, PiecePrice("hidden")
    prices = {(p.price_text.strip(), getattr(p, "currency", "")) for p in named}
    shared = len(named) > 1 and (edited or len(prices) == 1)
    if shared:
        product = replace(max(named, key=says_line), name=chosen)
    if product is None:
        status = "ambiguous" if found else "product_not_found"
        logger.warning("piece price: %s for %r, printed without a price", status, product_ref)
        return unpriced, PiecePrice(status, line)
    label = line if edited else product.price_text.strip()
    if not label:
        logger.warning("piece price: %r has no price today, printed without one", product.name)
        return unpriced, PiecePrice("no_price_today", line, product_id=str(product.product_id))
    status = "matches" if all(map(says_line, named)) else "edited" if edited else "changed"
    if status == "changed":
        logger.warning("piece price: the catalog says %r, the brief said %r", label, line)
    priced = replace(product, has_price=True, price_text=label)
    return (priced,), PiecePrice(status, line, label, str(product.product_id), shared)


def piece_type(brief: ContentBrief, *, gallery: bool) -> str:
    if gallery:
        return CAROUSEL
    return PRODUCT_PROMOTION if brief.product_ref or brief.media.product_keys else FREE_IDEA


def _layer_write(result: LayerResult, position: int) -> LayerWrite | None:
    spec = result.specs.get(position)
    if spec is None:
        return None
    return LayerWrite(
        spec=spec.model_dump(mode="json"),
        spec_sha256=spec.spec_sha256(),
        layout_id=spec.layout_id.value,
        layout_version=spec.layout_version,
        model_id=result.model_id,
        prompt_version=result.prompt_version
        + (PROGRAM_TITLE_SUFFIX if position in result.program_titled else ""),
    )


def _owner_words(brief: ContentBrief) -> str:
    from qualify_api.creative.topic_source import topic_words  # noqa: PLC0415

    texts = (text for some in topic_words(brief) for text in some)
    return normalise(" ".join(sentence for text in texts for sentence in sentences_in(text)))


def _spare_of(result: LayerResult, words: str) -> dict[int, tuple[LayerWrite, list[str]]]:
    if result.spare is None:
        return {}
    days = _of_the_owner(words, result.spare.days_left_out)
    written = {p: _layer_write(result.spare, p) for p in result.spare.specs}
    return {p: (layer, days.get(p, [])) for p, layer in written.items() if layer}


def _of_the_owner(words: str, days: Mapping[int, Sequence[str]]) -> dict[int, list[str]]:
    kept = {p: [s for s in some if normalise(s) in words] for p, some in days.items()}
    return {p: some for p, some in kept.items() if some}


# -- the checkpoint -----------------------------------------------------------------------


def _result_json(result: LayerResult) -> dict[str, Any]:
    return {
        "specs": {str(p): s.model_dump(mode="json") for p, s in result.specs.items()},
        "invented_text": list(result.invented_text),
        "failed": {str(p): why for p, why in result.failed.items()},
        "model_id": result.model_id,
        "prompt_version": result.prompt_version,
        "repairs": result.repairs,
        # only when there is some: an answer without it is saved as before
        **({"program_titled": result.program_titled} if result.program_titled else {}),
        **(
            {"days_left_out": {str(p): some for p, some in result.days_left_out.items()}}
            if result.days_left_out
            else {}
        ),
        **({"spare": _result_json(result.spare)} if result.spare else {}),
        # m-25042157: what the call consumed, so every pass (a replay too) books it
        "usage": _stats_json(result.stats),
    }


def _stats_json(stats: CallStats | None) -> dict[str, Any] | None:
    if stats is None:
        return None
    return {
        "model_id": stats.model_id,
        "input_tokens": stats.input_tokens,
        "output_tokens": stats.output_tokens,
        "cache_read_tokens": stats.cache_read_tokens,
        "cache_creation_tokens": stats.cache_creation_tokens,
    }


def _media_usage(producer: Any, stats: Mapping[str, Any]) -> MediaUsage:
    """One layer call as a `MediaUsage` (`creative_usage_events`, the `creative.cost` line):
    priced like the copy's Claude call (`service.call_cost`, the versioned pricing table)."""
    from qualify_creative.providers import Usage  # noqa: PLC0415

    from qualify_api.claude_tools import cost_breakdown  # noqa: PLC0415

    used = Usage(
        input_tokens=int(stats.get("input_tokens", 0)),
        output_tokens=int(stats.get("output_tokens", 0)),
        cache_read_tokens=int(stats.get("cache_read_tokens", 0)),
        cache_creation_tokens=int(stats.get("cache_creation_tokens", 0)),
    )
    model_id = str(stats.get("model_id") or LAYER_MODEL.model_id)
    pricing = getattr(producer, "_pricing", None)
    if pricing is not None:
        from qualify_api.creative.service import call_cost  # noqa: PLC0415 - no cycle at import

        cost = call_cost(pricing, used, model_id)
    else:  # a producer without a table (tests): the same per-token rates
        cost = Decimal(
            repr(
                sum(
                    cost_breakdown(
                        model_id,
                        input_tokens=used.input_tokens,
                        output_tokens=used.output_tokens,
                        cache_read_tokens=used.cache_read_tokens,
                        cache_creation_tokens=used.cache_creation_tokens,
                    ).values()
                )
            )
        )
    return MediaUsage(
        provider="anthropic",
        model_id=model_id,
        unit="token",
        quantity=used.input_tokens + used.output_tokens,
        cost_usd=cost,
        output_tokens=used.output_tokens,
        input_tokens=used.input_tokens,
        cache_read_tokens=used.cache_read_tokens,
        cache_creation_tokens=used.cache_creation_tokens,
    )


def _append(producer: Any, usage: list[MediaUsage] | None, stats: Mapping[str, Any] | None) -> None:
    """One usage line for a call that consumed tokens (a budget refused before any turn
    consumed none: no line)."""
    if usage is None or not stats:
        return
    if int(stats.get("input_tokens", 0)) + int(stats.get("output_tokens", 0)) <= 0:
        return
    usage.append(_media_usage(producer, stats))


def _book(producer: Any, usage: list[MediaUsage] | None, saved: Mapping[str, Any] | None) -> None:
    """Add a saved layer call to the piece's usage — on every pass, the replay included:
    the usage list is rebuilt each pass and only the pass that finishes is written."""
    _append(producer, usage, ((saved or {}).get("layer") or {}).get("usage"))


def _booker(producer: Any, usage: list[MediaUsage] | None) -> Callable[[Mapping[str, Any]], None]:
    """What `_checkpointed` calls with a FAILED step's saved usage on a replay."""
    return lambda stats: _append(producer, usage, stats)


def _paid(
    producer: Any, usage: list[MediaUsage] | None, call: Callable[[], LayerResult]
) -> LayerResult:
    """`call()`; when it fails after paying (`ClaudeToolError.stats`), that spend still
    goes into this pass's usage before the error goes on (and `_checkpointed` saves it with
    the step's error, so a later pass books it too)."""
    try:
        return call()
    except ClaudeToolError as exc:
        _append(producer, usage, _stats_json(exc.stats))
        raise


def _result_from_json(data: Mapping[str, Any]) -> LayerResult:
    return LayerResult(
        specs={int(p): LayerSpec.model_validate(s) for p, s in data["specs"].items()},
        invented_text=[int(p) for p in data["invented_text"]],
        failed={int(p): str(why) for p, why in data["failed"].items()},
        stats=None,  # booked in the ledger when it was paid; a replay books nothing
        model_id=str(data["model_id"]),
        prompt_version=str(data["prompt_version"]),
        repairs=int(data.get("repairs", 0)),
        program_titled=[int(p) for p in data.get("program_titled") or ()],
        days_left_out={
            int(p): [str(s) for s in some] for p, some in (data.get("days_left_out") or {}).items()
        },
        spare=_result_from_json(data["spare"]) if data.get("spare") else None,
    )


def _checkpointed(
    step: int,
    request: LayerRequest,
    compute: Callable[[], dict[str, Any]],
    book_failed: Callable[[Mapping[str, Any]], None] | None = None,
    *,
    prompt_version: str = LAYER_PROMPT_VERSION,
) -> dict[str, Any] | None:
    """`compute()` once per preparation: outside the queue it just runs; inside, its
    value is the step's saved result. None: an earlier pass left the step in flight or
    failed — a paid call may have been billed, so it is never made again. A call that
    failed AFTER paying keeps its tokens with the error (`failed_usage`), and every later
    pass books them through `book_failed` (m-25042157): the pass that finishes writes them."""
    run = pipeline.current_preparation()
    if run is None:
        return compute()
    store = pipeline.PipelineStore()
    row = store.load_step(run, step)
    if row is None:
        row = store.save_step(
            run,
            step,
            {
                "provider": "claude-layer",
                "model_id": LAYER_MODEL.model_id,
                "prompt_version": prompt_version,
                "positions": [s.position for s in request.slides],
            },
            None,
        )
    if row["error"] is not None:
        failed = (row["result"] or {}).get("failed_usage") if row["result"] else None
        if failed and book_failed is not None:
            book_failed(failed)
        logger.warning(
            "draft %s: layer step %s was left %s, no layer this time",
            run.draft_id,
            step,
            row["error"],
        )
        return None
    if row["result"] is not None:
        return dict(row["result"])
    pipeline.refuse_if_stopping(run)
    store.intent(run, step)
    identity = {**run.params(), "s": step}
    try:
        value = compute()
    except QUEUE_SIGNALS:
        raise
    except Exception as exc:
        paid = _stats_json(getattr(exc, "stats", None))
        store.complete_step(
            run.tenant_id,
            identity=identity,
            # the error row keeps what the failed call consumed (read only on that branch)
            result={"failed_usage": paid} if paid else None,
            error=f"layer failed: {type(exc).__name__}",
            run=run,
        )
        raise
    store.complete_step(run.tenant_id, identity=identity, result=value, run=run)
    return value


def charge_back(budget: DollarMeter, saved: Mapping[str, Any] | None) -> None:
    """A step read back from an earlier pass: charge this meter what the piece had spent
    by then (`spent_usd`, cumulative), so a crash never hands a later call a fresh cap."""
    if not saved:
        return
    paid = Decimal(str(saved.get("spent_usd", "0")))
    if paid > budget.spent_usd:
        budget.charge(paid - budget.spent_usd, what="layer call saved in an earlier pass")


# -- the stage ----------------------------------------------------------------------------


def run_layer_stage(
    producer: MediaProducer,
    *,
    tenant_id: UUID,
    draft_id: UUID,
    revision: int,
    brief: ContentBrief,
    copy: CopyPayload,
    brand: str,
    scenes: Mapping[int, BaseScene],
    regenerate: Callable[[int], BaseScene | None],
    gallery: bool,
    slide_count: int | None = None,
    title_font: str = "",
    price_line: str = "",
    usage: list[MediaUsage] | None = None,
    env: Mapping[str, str] | None = None,
    owner_photo: bool = False,
    spent_usd: Decimal = Decimal(0),
) -> LayerOutcome:
    """The layers of `scenes` (position → base), regenerating a base once when Claude saw
    invented text in it. Off (`QUALIFY_IMAGE_LAYER`), or on any failure: no layers.
    `owner_photo` (m-25017286, «Usar mi foto»): every scene is the owner's own photo — the
    model is told so and nothing is ever regenerated. `spent_usd` (m-25192166): what the
    brand's style already spent of this piece's cap before this stage took over."""
    scenes = dict(scenes)
    if not scenes or not layer_enabled(env, tenant_id):
        return LayerOutcome(scenes, {})
    writer, claim, context = _seams(producer)
    # ONE meter for every call of this piece
    budget = DollarMeter(LAYER_BUDGET_USD, spent_usd=spent_usd)
    request: LayerRequest | None = None
    price: PiecePrice | None = None

    def without_layers() -> LayerOutcome:
        """The stage failed: no layers. The request and the price, once known, still ride
        along, so a priced piece fails (`require_price_drawn`, founder's D5: never published
        without its price) instead of falling back; a piece without price goes on as before."""
        # before the request exists, only the brief says whether a price was due
        due = bool(price.label if price else price_line.strip())
        return LayerOutcome(
            scenes, {}, (), request, budget, {}, price, usage, request is None and due
        )

    try:
        facts, found = context(tenant_id, brief.brand_id, brief.product_ref)
        products, price = resolve_piece_price(
            found,
            price_line=price_line,
            product_ref=brief.product_ref,
            edited=brief.media.price_edited,
        )
        request = LayerRequest(
            tenant_id=tenant_id,
            brand_id=brief.brand_id,
            format=brief.format.aspect_ratio,
            piece_type=piece_type(brief, gallery=gallery),
            slides=tuple(
                SlideInput(position=p, photo=scenes[p].image, owner_photo=owner_photo)
                for p in sorted(scenes)
            ),
            slide_count=slide_count,
            brand_name=brand,
            topic=brief.topic,
            scene=brief.media.scene_prompt,
            hook=copy.hook,
            cta=copy.cta,
            facts=facts,
            # of several, the model would name one by guessing
            products=products if len(products) == 1 else (),
            title_font=title_font,
            price_line=price.label,  # the catalog's label today, "" = no price
            positions=tuple(sorted(scenes)),
        )
        if price_required(request) and not price_slots(request):
            # m-25042541: e.g. a gallery whose only generated still is its last slide
            logger.warning("draft %s: no image can carry the price, printed without", draft_id)
            price = replace(price, status="no_slide", label="")
            unpriced = tuple(replace(p, has_price=False) for p in request.products)
            request = replace(request, products=unpriced, price_line="")

        def first() -> dict[str, Any]:
            result = _paid(producer, usage, lambda: writer(request, budget=budget))
            claimed: list[int] = []
            for position in result.invented_text:
                if claim(
                    tenant_id=tenant_id,
                    brand_id=brief.brand_id,
                    draft_id=draft_id,
                    revision=revision,
                    position=position,
                    reason="base_has_invented_text",
                    model_id=result.model_id,
                    prompt_version=result.prompt_version,
                ):
                    claimed.append(position)
                else:
                    logger.info("draft %s slide %s: base already made again", draft_id, position)
            # saved with the answer: a replay regenerates exactly these, claiming nothing,
            # and charges back what was spent (the cap spans both calls across a crash)
            return {
                "layer": _result_json(result),
                "regenerate": claimed,
                "spent_usd": str(budget.spent_usd),
            }

        saved = _checkpointed(LAYER_STEPS[0], request, first, _booker(producer, usage))
        if saved is None:
            return without_layers()
        charge_back(budget, saved)  # a replay: this meter has not seen the first call yet
        _book(producer, usage, saved)
        result = _result_from_json(saved["layer"])
        regenerated: list[int] = []
        for position in saved["regenerate"]:
            fresh = regenerate(int(position))
            if fresh is not None:
                scenes[int(position)] = fresh
                regenerated.append(int(position))
        remade = None
        if regenerated:
            again_request = replace(
                request,
                slides=tuple(SlideInput(position=p, photo=scenes[p].image) for p in sorted(scenes)),
            )
            try:

                def second() -> dict[str, Any]:
                    answer = _paid(producer, usage, lambda: writer(again_request, budget=budget))
                    return {"layer": _result_json(answer), "spent_usd": str(budget.spent_usd)}

                again = _checkpointed(
                    LAYER_STEPS[1], again_request, second, _booker(producer, usage)
                )
                charge_back(budget, again)
                _book(producer, usage, again)
            except QUEUE_SIGNALS:
                raise
            except Exception:  # noqa: BLE001 - as a replay of the failed step: None
                logger.warning(
                    "draft %s: layer after regeneration failed, %s keep no layer",
                    draft_id,
                    regenerated,
                    exc_info=True,
                )
                again = None
            remade = _result_from_json(again["layer"]) if again else None
            for position in regenerated:
                result.days_left_out.pop(position, None)
                titled = [p for p in result.program_titled if p != position]
                if remade and position in remade.specs:
                    result.specs[position] = remade.specs[position]
                    titled += [position] if position in remade.program_titled else []
                    if some := remade.days_left_out.get(position):
                        result.days_left_out[position] = some
                else:
                    result.specs.pop(position, None)
                result.program_titled = titled
        layers = {p: w for p in scenes if (w := _layer_write(result, p)) is not None}
        if result.failed:
            logger.warning("draft %s: no layer for %s", draft_id, sorted(result.failed))
        # only the piece's own price can be drawn (`resolve_piece_price`)
        prices = {price.product_id: price.label} if price.label else {}
        words = _owner_words(brief)
        spare = {p: one for p, one in _spare_of(result, words).items() if p not in regenerated}
        if remade:  # of a base made again, only what was written for it
            again_spare = _spare_of(remade, words)
            spare |= {p: again_spare[p] for p in regenerated if p in again_spare}
        return LayerOutcome(
            scenes,
            layers,
            tuple(regenerated),
            request,
            budget,
            prices,
            price,
            usage,
            days=_of_the_owner(words, result.days_left_out),
            owner_words=words,
            spare=spare,
        )
    except QUEUE_SIGNALS:
        raise
    except Exception:  # noqa: BLE001 - the layer never costs the paid piece
        logger.warning(
            "draft %s: layer stage failed, piece goes on without it", draft_id, exc_info=True
        )
        return without_layers()


# -- the rewrite after a refusal (m-25040499) ----------------------------------------------


def rewrite_layers(
    producer: MediaProducer,
    outcome: LayerOutcome,
    notes: Mapping[int, str],
    *,
    step: int = LAYER_STEPS[2],
    budget: DollarMeter | None = None,
) -> dict[int, LayerWrite]:
    """ONE more layer call for the images the compositor refused (`notes`: position → why,
    in the model's language), on the stage's meter. Returns the new layers it could write
    (a position missing = no layer). Raises what the call raises — the caller fails the
    piece, never publishes it without its price — and the queue's signals as they are.
    `step` and `budget`: another one than the compositor's, on its own meter, that is one turn and
    never more (`LayerRequest.once`)."""
    request = outcome.request
    if request is None or outcome.budget is None or not notes:
        return {}
    writer, _claim, _context = _seams(producer)
    once, budget = budget is not None, budget or outcome.budget
    scenes = outcome.scenes
    owners = {s.position for s in request.slides if s.owner_photo}
    again = replace(
        request,
        slides=tuple(
            SlideInput(position=p, photo=scenes[p].image, owner_photo=p in owners)
            for p in sorted(notes)
        ),
        # a gallery keeps its roles: the count is the whole gallery's
        slide_count=request.count if request.is_carousel else None,
        rewrite_note="\n".join(f"- imagen {p}: {why}" for p, why in sorted(notes.items())),
        once=once,
    )

    def call() -> dict[str, Any]:
        answer = _paid(producer, outcome.usage, lambda: writer(again, budget=budget))
        return {"layer": _result_json(answer), "spent_usd": str(budget.spent_usd)}

    saved = _checkpointed(step, again, call, _booker(producer, outcome.usage))
    if saved is None:
        raise RuntimeError("the layer rewrite was left unfinished in an earlier pass")
    charge_back(budget, saved)
    _book(producer, outcome.usage, saved)
    result = _result_from_json(saved["layer"])
    result = replace(result, prompt_version=result.prompt_version + REWRITE_SUFFIX)
    if result.spare:
        result.spare.prompt_version += REWRITE_SUFFIX
        outcome.spare.update(_spare_of(result, outcome.owner_words))
    for position, some in _of_the_owner(outcome.owner_words, result.days_left_out).items():
        outcome.days[position] = list(dict.fromkeys([*outcome.days.get(position, ()), *some]))
    written = {p: w for p in notes if (w := _layer_write(result, p)) is not None}
    if outcome.settle is None:
        return written
    return {p: one for p, w in written.items() if (one := outcome.settle(w)) is not None}
