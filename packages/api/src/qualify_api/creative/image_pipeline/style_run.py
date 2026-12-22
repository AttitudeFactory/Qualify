"""Drawing one still image with the brand's style (ADR 52 §2.6-§2.7, m-25192166) — only with
`QUALIFY_BRAND_STYLE` on for the business. Off, `plan_style` returns None at once: nothing is
read, saved nor recorded, and the piece is today's.

**Not for real clients yet.** The choice of recipe and its texts (`style_layer`, m-25042550) has
no measured quality: the switch stays off in production until its paid eval
(`just eval-capa-estilo`) passes.

Two calls around the piece's photo:

1. `plan_style`, before anything of the image is paid: which style version, and whether the
   piece can be drawn with it — a recipe of its format that takes its price and data
   (`offers`, `content_problems`), the style's files, the logo. Decided ONCE per generation and
   kept as a step of the queue: a retry never changes the style in the middle.
2. `draw_with_style`, over the photo: Claude picks the recipe and writes (`write_style_texts`),
   the texts are measured (`content_problems`), `brand_still` draws and the render gate judges
   (`check_render`, with the limits of the version's own library). Texts that do not fit, or a
   drawing the gate refuses for them, are written ONCE more.

**A failure of the style never costs the piece.** Whatever goes wrong becomes a `StyleFallback`
and the caller makes today's piece over the SAME photo; the reason is stored with the file
(`STYLE_FALLBACK_PARAM`). Two things are not the style's failures, since today's piece would meet
them too: the render service not answering (the piece waits as always, `compose_run`), and a
finished still that cannot be stored.

**Money.** The style's calls have their own cap (`STYLE_BUDGET_USD`) inside the piece's
`LAYER_BUDGET_USD`: what they spent is charged to today's layer when it takes over, which always
has enough left for its own call. Every answered call is booked in the piece's usage. Inside the
queue each call is a step (`STYLE_TEXT_STEPS`): a replay reads it back and pays nothing.

**What is drawn.** The product's approved cutout when it has one, else the piece's photo. The
photo is generated either way; whether to stop paying for it is the founder's to decide. A photo
of the owner's own place, or several products, keeps the photo. «Usar mi foto» takes only a
cutout made of the real photo (`claude_outline`): that piece says it has no AI image.

Every media reference of the content is `asset://<sha256>`: two photos are two render jobs.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from uuid import UUID

from qualify_creative.brand_system.content_fit import content_problems
from qualify_creative.brand_system.ported_v0 import BrandVisualSystem
from qualify_creative.brand_system.render_gate import check_render
from qualify_creative.brand_system.slots import SlotKind, read_recipe
from qualify_creative.enums import ContentFormat
from qualify_creative.photo.normalize import to_meta_jpeg
from qualify_creative.render.brand_still import (
    ASSET_PREFIX,
    TEMPLATE_ID,
    TEMPLATE_VERSION,
    AssetReader,
    BrandStillRequest,
    ComposedBrandStill,
    asset_ids,
    canonical_json,
    compose_brand_still,
    engine_revision,
    owner_notes,
    rewrite_assets,
)
from qualify_creative.schemas import ContentBrief, CopyPayload

from qualify_api.claude_tools import DollarMeter
from qualify_api.creative import pipeline
from qualify_api.creative.brand_style import StyleAssetGone, StyleVersion
from qualify_api.creative.brand_style_switch import brand_style_enabled
from qualify_api.creative.image_pipeline import compose_run, layer_run
from qualify_api.creative.image_pipeline.base import BaseScene, _image_type
from qualify_api.creative.image_pipeline.compose_run import ComposedSlide, RenderUnavailable
from qualify_api.creative.image_pipeline.layer import LayerRequest, SlideInput, layer_enabled
from qualify_api.creative.image_pipeline.layer_run import QUEUE_SIGNALS, PiecePrice
from qualify_api.creative.image_pipeline.style_context import (
    STYLE_FALLBACK_PARAM,
    DbStyleContext,
)
from qualify_api.creative.image_pipeline.style_layer import (
    STYLE_PROMPT_VERSION,
    StyleLayerRequest,
    StyleLayerResult,
    drawable_document,
    offers,
    write_style_texts,
)
from qualify_api.creative.media import JPEG, LayerWrite, MediaUsage, _MediaFailed, _Saver
from qualify_api.creative.product_cutouts import Cutout

if TYPE_CHECKING:
    from qualify_api.creative.media import MediaProducer

logger = logging.getLogger(__name__)

#: The queue step of the decision, and those of the texts and their one rewrite. Fixed and
#: negative like `LAYER_STEPS` (-100…-102), so they never move the router's numbering.
STYLE_DECISION_STEP = -110
STYLE_TEXT_STEPS = (-111, -112)
#: Compose rounds of `attempt_step`: 0 and 1 are today's layer and its rewrite.
_STYLE_ROUND = 2
#: What the style's calls of one piece may spend. The rest of `LAYER_BUDGET_USD` is what
#: today's layer needs when it takes over [H].
STYLE_BUDGET_USD = Decimal("0.12")

# Why a piece came out without the brand's style (`STYLE_FALLBACK_PARAM["code"]`).
NO_RECIPE = "no_recipe"  # the style has no design for this format, price or data
DOES_NOT_FIT = "does_not_fit"  # its price or data are too long for the design
FILE_MISSING = "file_missing"  # a photo of the style, or the brand's logo, cannot be read
STYLE_UNREADABLE = "style_unreadable"  # the style or the business's data cannot be read
TEXTS_REFUSED = "texts_refused"  # no text could be used, or the call failed
DRAWING_REFUSED = "drawing_refused"  # drawn, but not good enough to show
RENDER_FAILED = "render_failed"  # the drawing itself failed
FAILED = "failed"  # anything else

#: The piece's media in a request, before their bytes are known.
_PHOTO, _CUTOUT, _LOGO = "photo", "cutout", "logo"


@dataclass(frozen=True)
class StyleFallback:
    """Why the piece is made without the style."""

    code: str
    detail: str = ""
    style_version_id: UUID | None = None

    def as_json(self) -> dict[str, str]:
        version = {"style_version_id": str(self.style_version_id)} if self.style_version_id else {}
        return {"code": self.code, "detail": self.detail[:500], **version}

    def params(self) -> dict[str, Any]:
        """What the piece's first file carries."""
        return {STYLE_FALLBACK_PARAM: self.as_json()}


class _Fallback(Exception):
    """Leaves the style's path; never seen outside this module."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}")
        self.code, self.detail = code, detail


@dataclass(frozen=True)
class _File:
    """One file the recipe draws: its bytes and where they are stored (None: not kept)."""

    data: bytes
    content_type: str
    key: str | None

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.data).hexdigest()


@dataclass(frozen=True)
class StylePlan:
    """The piece's style, decided: ready to draw, or the reason it will not be."""

    fallback: StyleFallback | None = None
    version: StyleVersion | None = None
    document: Mapping[str, Any] = field(default_factory=dict)
    #: the texts' request, without the photo and with the media by name (`_PHOTO`…)
    request: StyleLayerRequest | None = None
    price: PiecePrice | None = None
    logo: _File | None = None
    #: the photos of the style itself, by the id its document names them with
    style_files: Mapping[str, _File] = field(default_factory=dict)
    cutout: Cutout | None = None
    cutout_file: _File | None = None
    #: some recipe this piece can take shows the piece's photo, not its cutout
    shows_photo: bool = True
    owner_photo: bool = False


@dataclass(frozen=True)
class StyleOutcome:
    """The piece drawn with the style (`slide`), or why today's look takes over."""

    scene: BaseScene
    slide: ComposedSlide | None = None
    fallback: StyleFallback | None = None
    spent_usd: Decimal = Decimal(0)


def _context(producer: MediaProducer) -> Any:
    return getattr(producer, "_style_context", None) or DbStyleContext()


# -- 1. the decision, before the photo -----------------------------------------------------


def plan_style(
    producer: MediaProducer,
    *,
    tenant_id: UUID,
    draft_id: UUID,
    brief: ContentBrief,
    copy: CopyPayload,
    brand_name: str,
    logo_key: str | None,
    owner_photo: bool = False,
) -> StylePlan | None:
    """The style this piece is drawn with; None: today's piece, with nothing to record.
    `logo_key`: the brand's logo now, also for a piece that carries it inside its scene."""
    if not brand_style_enabled(tenant_id) or not layer_enabled(tenant_id=tenant_id):
        return None
    if brief.media.carousel or brief.format is ContentFormat.REELS_9_16:
        return None  # a style draws one image: no recipe for a gallery nor for a video
    run = pipeline.current_preparation()
    store = pipeline.PipelineStore() if run is not None else None
    context = _context(producer)
    decided = None
    if run is not None and store is not None:
        row = store.load_step(run, STYLE_DECISION_STEP)
        if row is not None:
            decided = dict(row["request"])
        elif store.load_step(run, layer_run.LAYER_STEPS[0]) is not None:
            return None  # the switch came on after today's layer was paid for
    if decided is not None and decided.get("fallback"):
        return StylePlan(_fallback_from(decided["fallback"]))
    if decided is not None and not decided.get("style_version_id"):
        return None
    version: StyleVersion | None = None
    plan: StylePlan | None
    try:
        if decided is not None:
            version = context.version(tenant_id, brief.brand_id, UUID(decided["style_version_id"]))
        else:
            version = context.style_of(tenant_id, brief.brand_id, draft_id)
        plan = version and _prepare(
            producer, context, tenant_id, brief, copy, brand_name, logo_key, owner_photo, version
        )
    except QUEUE_SIGNALS:
        raise
    except Exception as exc:  # noqa: BLE001 - the style never costs the piece
        plan = StylePlan(_as_fallback(exc, STYLE_UNREADABLE, draft_id, version))
    if decided is None and run is not None and store is not None:
        store.save_step(
            run,
            STYLE_DECISION_STEP,
            {
                "style_version_id": str(version.version_id) if version else None,
                "fallback": plan.fallback.as_json() if plan and plan.fallback else None,
            },
            None,
        )
    return plan


def _fallback_from(saved: Mapping[str, str]) -> StyleFallback:
    version = saved.get("style_version_id")
    return StyleFallback(saved["code"], saved.get("detail", ""), UUID(version) if version else None)


def _as_fallback(
    exc: Exception, code: str, draft_id: UUID, version: StyleVersion | None
) -> StyleFallback:
    if isinstance(exc, _Fallback):
        code, detail = exc.code, exc.detail
    elif isinstance(exc, StyleAssetGone):
        code, detail = FILE_MISSING, str(exc)
    else:  # the type only: a message may quote the brand's document
        detail = type(exc).__name__
        logger.warning("draft %s: the brand's style failed", draft_id, exc_info=True)
    logger.warning("draft %s: made without the brand's style (%s: %s)", draft_id, code, detail)
    return StyleFallback(code, detail, version.version_id if version else None)


def _stored_file(producer: MediaProducer, key: str, what: str) -> _File:
    try:
        data = producer._read(key)
    except Exception as exc:  # noqa: BLE001 - gone, or the store does not answer
        raise _Fallback(FILE_MISSING, f"{what}: {type(exc).__name__}") from exc
    if not data:
        raise _Fallback(FILE_MISSING, what)
    return _File(data, _image_type(data)[0], key)


def _prepare(
    producer: MediaProducer,
    context: Any,
    tenant_id: UUID,
    brief: ContentBrief,
    copy: CopyPayload,
    brand_name: str,
    logo_key: str | None,
    owner_photo: bool,
    version: StyleVersion,
) -> StylePlan:
    """Everything the drawing needs, read and checked while nothing has been paid."""
    media = brief.media
    document = drawable_document(version)
    system = BrandVisualSystem.model_validate(document)
    _writer, _claim, layer_context = layer_run._seams(producer)
    facts, found = layer_context(tenant_id, brief.brand_id, brief.product_ref)
    products, price = layer_run.resolve_piece_price(
        found,
        price_line=media.price_line,
        product_ref=brief.product_ref,
        edited=media.price_edited,
    )
    priced = UUID(price.product_id) if price.product_id else None
    product_id = priced or (products[0].product_id if len(products) == 1 else None)
    saved = context.facts(tenant_id, brief.brand_id, product_id)
    logo = _stored_file(producer, logo_key, "the brand's logo") if logo_key else None
    ids = asset_ids(document)
    keys = context.files(tenant_id, brief.brand_id, ids) if ids else {}
    style_files = {i: _stored_file(producer, keys[i], "a photo of the style") for i in ids}
    cutout, cutout_file, product = None, None, {"photo": ASSET_PREFIX + _PHOTO}
    if len(media.product_keys) == 1 and not media.background_key:
        cutout = context.cutout(tenant_id, brief.brand_id, media.product_keys[0])
        if cutout is not None and owner_photo and not cutout.is_outline:
            cutout = None
    if cutout is not None:
        key = cutout.source_object_key if cutout.is_outline else cutout.object_key
        cutout_file = _stored_file(producer, key or "", "the product's cutout")
        product = {"photo": ASSET_PREFIX + _CUTOUT, "cutout": True}
        if cutout.is_outline:
            product["outline"] = [[list(p) for p in shape] for shape in cutout.outline or ()]
            product["photo_size"] = [cutout.photo_width, cutout.photo_height]
    request = StyleLayerRequest(
        base=LayerRequest(
            tenant_id=tenant_id,
            brand_id=brief.brand_id,
            format=brief.format.aspect_ratio,
            piece_type=layer_run.piece_type(brief, gallery=False),
            slides=(SlideInput(0, None, owner_photo=owner_photo),),
            brand_name=brand_name,
            topic=brief.topic,
            scene=media.scene_prompt,
            hook=copy.hook,
            cta=copy.cta,
            facts=facts,
            products=products,
            price_line=price.label,
        ),
        style=version,
        sector=saved.sector,
        product_description=saved.product_description,
        # the topic of a product's piece is a proposed angle's (`angles.angle_brief`), written by
        # Claude: it proves nothing. That of any other piece is what the owner typed.
        owner_words=() if brief.product_ref else (brief.topic,),
        currency_code=saved.currency_code,
        product=product if media.product_keys else None,
        photo=ASSET_PREFIX + _PHOTO,
        logo=ASSET_PREFIX + _LOGO if logo else None,
    )
    offered, refused = offers(request, system)
    if not offered:
        raise _Fallback(NO_RECIPE, "; ".join(f"{r}: {why}" for r, why in refused.items()))
    # what the server puts on the piece is known now: a price too long is found before paying
    problems = {o.recipe: content_problems(document, o.recipe, _nested(o.server)) for o in offered}
    if all(problems.values()):
        raise _Fallback(DOES_NOT_FIT, "; ".join(p for found in problems.values() for p in found))
    return StylePlan(
        version=version,
        document=document,
        request=request,
        price=price,
        logo=logo,
        style_files=style_files,
        cutout=cutout,
        cutout_file=cutout_file,
        shows_photo=any(_PHOTO in asset_ids(dict(o.server)) for o in offered),
        owner_photo=owner_photo,
    )


def _nested(values: Mapping[str, Any]) -> dict[str, Any]:
    """Slot values by dotted path as the content `brand_still` takes; a product goes first, so
    its own texts go into it."""
    out: dict[str, Any] = {}
    for path in sorted(values):
        *parents, last = path.split(".")
        node = out
        for name in parents:
            node = node.setdefault(name, {})
        value = values[path]
        node[last] = dict(value) if isinstance(value, Mapping) else value
    return out


# -- 2. the drawing, over the photo --------------------------------------------------------


@dataclass
class _Drawing:
    """One piece being drawn (and what `compose_run`'s wait for the service reads)."""

    producer: MediaProducer
    plan: StylePlan
    tenant_id: UUID
    draft_id: UUID
    revision: int
    save: _Saver
    usage: list[MediaUsage]
    budget: DollarMeter
    scene: BaseScene
    regenerate: Callable[[], BaseScene | None] | None
    photo_key: str | None
    clock: Callable[[], datetime]
    first_failure: datetime | None = None


def draw_with_style(
    producer: MediaProducer,
    plan: StylePlan,
    *,
    tenant_id: UUID,
    draft_id: UUID,
    scene: BaseScene,
    regenerate: Callable[[], BaseScene | None] | None,
    save: _Saver,
    usage: list[MediaUsage],
    photo_key: str | None = None,
) -> StyleOutcome:
    """The piece drawn with its style, or the reason to make today's one over `scene` (which may
    have been made again once, for invented letters: `regenerate`, None for the owner's photo).
    `photo_key`: where the owner's own photo is stored."""
    if plan.fallback is not None or plan.version is None:
        return StyleOutcome(scene, fallback=plan.fallback)
    drawing = _Drawing(
        producer=producer,
        plan=plan,
        tenant_id=tenant_id,
        draft_id=draft_id,
        revision=save.revision,
        save=save,
        usage=usage,
        budget=DollarMeter(STYLE_BUDGET_USD),
        scene=scene,
        regenerate=regenerate,
        photo_key=photo_key,
        clock=getattr(producer, "_compose_clock", None) or compose_run._now,
    )
    slide, fallback = None, None
    try:
        run = pipeline.current_preparation()
        if run is None:
            slide = _draw(drawing)
        else:
            with pipeline.lease_kept(pipeline.PipelineStore(), run):
                slide = _draw(drawing)
    except (*QUEUE_SIGNALS, _MediaFailed):
        raise  # the service is down, or the file cannot be stored: today's piece meets it too
    except Exception as exc:  # noqa: BLE001 - the style never costs the piece
        fallback = _as_fallback(exc, FAILED, draft_id, plan.version)
    return StyleOutcome(drawing.scene, slide, fallback, drawing.budget.spent_usd)


def _draw(drawing: _Drawing) -> ComposedSlide:
    plan = drawing.plan
    note, why = "", _Fallback(FAILED)
    for round_ in range(len(STYLE_TEXT_STEPS)):
        texts = _texts(drawing, round_, note)
        content, problems = _fitted(plan, texts)
        if problems:
            why = _Fallback(TEXTS_REFUSED, "; ".join(problems))
        else:
            result, layer = _render(drawing, round_, texts, content)
            if result["status"] == "composed":
                return ComposedSlide(
                    position=0,
                    key=str(result["key"]),
                    image=None,
                    layer=layer,
                    params=_params(result, layer, texts, plan),
                )
            why = _Fallback(result["code"], result["detail"])
            if not result.get("rewrite"):
                break
        note = (
            f"El programa no pudo dibujar estos textos con la receta «{texts['recipe']}»: "
            f"{why.detail}. Escríbelos más cortos o usa otra receta."
        )
    raise why


def _texts(drawing: _Drawing, round_: int, note: str) -> dict[str, Any]:
    """The recipe and its texts, once per queue preparation. When Claude sees invented letters
    in a generated photo the piece shows, the photo is made again once, as today."""
    plan, request, scene = drawing.plan, drawing.plan.request, drawing.scene
    assert request is not None
    shown = _File(scene.image, _image_type(scene.image)[0], None)
    if not plan.shows_photo and plan.cutout_file is not None:
        shown = plan.cutout_file
    generated = plan.shows_photo and not plan.owner_photo
    slide = SlideInput(0, shown.data, shown.content_type, owner_photo=not generated)
    request = replace(request, base=replace(request.base, slides=(slide,), rewrite_note=note))
    writer = getattr(drawing.producer, "_style_writer", None) or _default_writer
    _writer, claim, _layer_context = layer_run._seams(drawing.producer)

    def call() -> dict[str, Any]:
        result: StyleLayerResult = writer(request, budget=drawing.budget)
        again = (
            round_ == 0
            and generated
            and result.invented_text
            and _PHOTO in asset_ids(dict(result.content))
            and drawing.regenerate is not None
            and claim(
                tenant_id=drawing.tenant_id,
                brand_id=request.base.brand_id,
                draft_id=drawing.draft_id,
                revision=drawing.revision,
                position=0,
                reason="base_has_invented_text",
                model_id=result.model_id,
                prompt_version=result.prompt_version,
            )
        )
        return {
            "recipe": result.recipe,
            "recipe_variant_id": result.recipe_variant_id,
            "content": result.content,
            "safe_title": result.safe_title,
            "check_failed": result.check_failed,
            "fallback_reason": result.fallback_reason,
            "model_id": result.model_id,
            "prompt_version": result.prompt_version + (layer_run.REWRITE_SUFFIX if round_ else ""),
            "usage": [layer_run._stats_json(s) for s in (result.stats, result.check_stats) if s],
            "spent_usd": str(drawing.budget.spent_usd),
            "regenerate": bool(again),
        }

    saved = layer_run._checkpointed(
        STYLE_TEXT_STEPS[round_], request.base, call, prompt_version=STYLE_PROMPT_VERSION
    )
    if saved is None:
        raise _Fallback(TEXTS_REFUSED, "the call was left without an answer in an earlier pass")
    layer_run._charge_back(drawing.budget, saved)
    for stats in saved["usage"]:
        layer_run._append(drawing.producer, drawing.usage, stats)
    if not saved["recipe"]:
        raise _Fallback(TEXTS_REFUSED, saved["fallback_reason"] or "")
    if saved["regenerate"] and drawing.regenerate is not None:
        try:
            drawing.scene = drawing.regenerate() or scene
        except QUEUE_SIGNALS:
            raise
        except Exception as exc:  # noqa: BLE001 - today's piece goes on with the photo it has
            raise _Fallback(FAILED, f"the photo was not made again: {type(exc).__name__}") from exc
    return saved


def _default_writer(request: StyleLayerRequest, *, budget: DollarMeter) -> StyleLayerResult:
    from qualify_api.claude_tools import api_key_from_env  # noqa: PLC0415

    return write_style_texts(request, api_key=api_key_from_env(), budget=budget)


def _fitted(plan: StylePlan, texts: Mapping[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """The content without the optional texts that do not fit, and what still does not."""
    recipe, content = texts["recipe"], texts["content"]
    problems = content_problems(plan.document, recipe, content)
    slots = read_recipe(BrandVisualSystem.model_validate(plan.document), recipe).written
    for slot in slots if problems else ():
        if slot.kind is SlotKind.HEADLINE:
            continue
        shorter = _without(content, slot.path)
        left = content_problems(plan.document, recipe, shorter)
        if len(left) < len(problems):
            content, problems = shorter, left
    return content, problems


def _without(content: Mapping[str, Any], path: str) -> dict[str, Any]:
    first, _, rest = path.partition(".")
    out = dict(content)
    if rest and isinstance(out.get(first), Mapping):
        out[first] = _without(out[first], rest)
    elif not rest:
        out.pop(first, None)
    return out


def _render(
    drawing: _Drawing, round_: int, texts: Mapping[str, Any], content: Mapping[str, Any]
) -> tuple[dict[str, Any], LayerWrite]:
    """The still — `composed` (stored) or `refused` — and the layer it draws. Read back when an
    earlier pass has it. Attempts, waits and steps are `compose_run`'s."""
    plan, version = drawing.plan, drawing.plan.version
    assert version is not None
    scene, stored = drawing.scene, drawing.scene.stored
    photo = _File(
        scene.image, _image_type(scene.image)[0], stored.key if stored else drawing.photo_key
    )
    named = {_PHOTO: photo, _CUTOUT: plan.cutout_file, _LOGO: plan.logo}
    used = {name: named[name] for name in asset_ids(dict(content))}
    refs = {name: ASSET_PREFIX + file.sha256 for name, file in used.items()}
    drawn = rewrite_assets(dict(content), refs)
    # the price is in the content, printed whole: `spec` is what «Cambiar textos» starts from
    spec = {
        "layout_id": texts["recipe"],
        "content": drawn,
        "files": {file.sha256: {"key": file.key, "role": name} for name, file in used.items()},
    }
    layer = LayerWrite(
        spec=spec,
        spec_sha256=hashlib.sha256(canonical_json(spec).encode()).hexdigest(),
        layout_id=texts["recipe"],
        layout_version=1,
        model_id=texts["model_id"],
        prompt_version=texts["prompt_version"],
        style_version_id=version.version_id,
        recipe_variant_id=texts["recipe_variant_id"],
        recipe_library_version=version.library_version,
        cutout_id=plan.cutout.id if plan.cutout is not None and _CUTOUT in used else None,
    )
    request = BrandStillRequest(
        tenant_id=str(drawing.tenant_id),
        draft_id=str(drawing.draft_id),
        style_version_id=str(version.version_id),
        recipe=texts["recipe"],
        document=plan.document,
        content=drawn,
    )
    by_ref = {file.sha256: file for file in used.values()} | dict(plan.style_files)

    def read_asset(asset_id: str) -> tuple[bytes, str]:
        return by_ref[asset_id].data, by_ref[asset_id].content_type

    run = pipeline.current_preparation()
    store = pipeline.PipelineStore() if run is not None else None
    for attempt in range(compose_run.MAX_ATTEMPTS):
        step = compose_run.attempt_step(0, _STYLE_ROUND + round_, attempt)
        request = replace(request, attempt=attempt)
        if run is not None and store is not None:
            row = store.load_step(run, step)
            if row is not None and row["result"] is not None:
                saved = dict(row["result"])
                return saved, LayerWrite.from_json(saved["layer"])
            if row is not None and row["error"] is not None:
                continue
            if row is None:
                provenance = {
                    "provider": "remotion",
                    "template": f"{TEMPLATE_ID}@{TEMPLATE_VERSION}",
                    "attempt": attempt,
                    "job_id": request.job_id(),
                    "spec_sha256": layer.spec_sha256,
                }
                store.save_step(run, step, provenance, None)

        def done(value: dict[str, Any], step: int = step) -> tuple[dict[str, Any], LayerWrite]:
            value["layer"] = layer.as_json()
            return compose_run._done(run, store, step, value), layer

        try:
            still = _composer(drawing.producer)(request, read_asset)
        except QUEUE_SIGNALS:
            raise
        except Exception as exc:  # noqa: BLE001 - classified right here
            kind, detail = compose_run._kind(exc), f"{compose_run._code(exc)}: {exc}"[:300]
            if kind == "outage":
                compose_run.wait_for_service(drawing, run, store, 0, exc)
            if kind != "transient":
                return done({"status": "refused", "code": RENDER_FAILED, "detail": detail})
            logger.warning(
                "draft %s: brand_still attempt %s failed: %s", drawing.draft_id, attempt, detail
            )
            if run is not None and store is not None:
                store.complete_step(
                    run.tenant_id,
                    identity={**run.params(), "s": step},
                    result=None,
                    error=f"transient: {compose_run._code(exc)}",
                    run=run,
                )
            continue
        priced = bool(plan.price and plan.price.label)
        reasons = check_render(
            [still.piece_report],
            {request.recipe: priced},
            library_version=version.library_version,
        )
        if reasons:
            lost = priced and not still.piece_report.price_drawn
            refusal = {"code": DRAWING_REFUSED, "detail": "; ".join(reasons)[:500]}
            return done({"status": "refused", **refusal, "rewrite": not lost})
        jpeg = to_meta_jpeg(still.png)
        name = f"brand_still/{version.version_id}/{still.job_id}/{request.recipe}.jpg"
        engine = still.provenance.get("engine_revision") or engine_revision()
        return done(
            {
                "status": "composed",
                "key": drawing.save(name, jpeg, JPEG),
                "sha256": hashlib.sha256(jpeg).hexdigest(),
                "job_id": still.job_id,
                "attempt": attempt,
                "engine_revision": int(engine),
                "base_sha256": photo.sha256,
                "report": still.piece_report.model_dump(mode="json"),
                "owner_notes": owner_notes(still.report),
            }
        )
    detail = f"{compose_run.MAX_ATTEMPTS} attempts"
    return {"status": "refused", "code": RENDER_FAILED, "detail": detail}, layer


def _composer(
    producer: MediaProducer,
) -> Callable[[BrandStillRequest, AssetReader], ComposedBrandStill]:
    remotion = getattr(producer, "_remotion", None)

    def compose(request: BrandStillRequest, read_asset: AssetReader) -> ComposedBrandStill:
        if remotion is None:
            raise RenderUnavailable("no render service configured")
        return compose_brand_still(remotion.client, request, read_asset=read_asset)

    return getattr(producer, "_style_composer", None) or compose


def _params(
    result: Mapping[str, Any], layer: LayerWrite, texts: Mapping[str, Any], plan: StylePlan
) -> dict[str, Any]:
    """The provenance the file carries in `image_assets.params` (as `compose_params`)."""
    price = plan.price
    return {
        "printed": {"title": True, "price": bool(price and price.label)},
        "composer": compose_run.STYLE_COMPOSE_PIPELINE,
        "compose_template": f"{TEMPLATE_ID}@{TEMPLATE_VERSION}",
        "compose_job_id": result["job_id"],
        "compose_attempt": result["attempt"],
        "compose_engine_revision": result["engine_revision"],
        "compose_sha256": result["sha256"],
        "compose_report": result["report"],
        "compose_owner_notes": result["owner_notes"],
        "compose_cost_usd": "0",
        "layer_spec_sha256": layer.spec_sha256,
        "layer_model_id": layer.model_id,
        "layer_prompt_version": layer.prompt_version,
        "layer_safe_title": texts["safe_title"],
        "layer_check_failed": texts["check_failed"],
        "base_sha256": result["base_sha256"],
        **(price.provenance() if price else {}),
    }


__all__ = [
    "STYLE_BUDGET_USD",
    "STYLE_DECISION_STEP",
    "STYLE_TEXT_STEPS",
    "StyleFallback",
    "StyleOutcome",
    "StylePlan",
    "draw_with_style",
    "plan_style",
]
