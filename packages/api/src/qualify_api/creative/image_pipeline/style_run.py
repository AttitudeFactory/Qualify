"""Drawing one still image with the brand's style (ADR 52 §2.6-§2.7, m-25192166) — only with
`QUALIFY_BRAND_STYLE` on for the business. Off, `plan_style` returns None at once: nothing is
read, saved nor recorded, and the piece is today's.

**Not for real clients yet.** The switch stays off in production until two paid tests pass
(m-25042550): the choice of recipe and its texts drawn on real pieces (`style_layer`,
`just eval-capa-estilo`), and the blind test of the checker that stops an invented promise
(`style_check`, Haiku 5.5) with texts it has never read.

Three calls around the piece's photo:

0. `saved_spend`, before anything of a pass can fail or branch: what the style already cost this
   piece in an earlier pass.
1. `plan_style`, before anything of the image is paid: which style version, and whether the
   piece can be drawn with it — a recipe of its format that takes its price and data
   (`offers`, `content_problems`), the style's files, the logo. Decided ONCE per generation and
   kept as a step of the queue: a retry never changes the style in the middle, and a piece that
   already missed its style, or whose layer of today was already asked, does not come back to it.
2. `draw_with_style`, over the photo: Claude picks the recipe and writes (`write_style_texts`),
   the texts are measured (`content_problems`), `brand_still` draws and the render gate judges
   (`check_render`, with the limits of the version's own library). Texts that do not fit, or a
   drawing the gate refuses for them, are written ONCE more.

**One reading of the business's data per pass.** The image and its provenance come from the same
one. A retry finds the texts written, not the piece: the price, hours and phone of now are drawn,
and texts that the new data does not prove are written again (`style_layer.refilled`).

**A failure of the style never costs the piece.** Whatever goes wrong becomes a `StyleFallback`
and the caller makes today's piece over the SAME photo; the reason is stored with the file
(`STYLE_FALLBACK_PARAM`). When the owner asks for another version of a piece that HAS the style,
the one they see stays instead (`_kept`), with the reason on the version that did not come out.
Two things are not the style's failures, since today's piece would meet
them too: the render service not answering (the piece waits as always, `compose_run`), and a
finished still that cannot be stored.

**Money.** The style's calls have their own cap (`STYLE_BUDGET_USD`) inside the piece's
`LAYER_BUDGET_USD`: what they spent is charged to today's layer when it takes over, which always
has enough left for its own call. Every answered call is booked in the piece's usage, once a pass
and on every way out (`StyleSpend`). Inside the queue each call is a step (`STYLE_TEXT_STEPS`): a
replay reads it back and pays nothing.

**What is drawn.** The product's approved cutout when it has one, else the piece's photo. The
photo is generated either way; whether to stop paying for it is the founder's to decide. A photo
of the owner's own place, or several products, keeps the photo. «Usar mi foto» takes only a
cutout made of the real photo (`claude_outline`): that piece says it has no AI image.

Every media reference of the content is `asset://<sha256>`: two photos are two render jobs.
"""

from __future__ import annotations

import hashlib
import logging
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from uuid import UUID

from qualify_creative.brand_system.content_fit import content_problems
from qualify_creative.brand_system.ported_v0 import BrandVisualSystem
from qualify_creative.brand_system.render_gate import check_render
from qualify_creative.brand_system.slots import SlotKind, read_recipe
from qualify_creative.enums import ContentFormat, ContentKind, FailureReason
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
from qualify_api.creative.image_pipeline import compose_run, layer_run, style_layer
from qualify_api.creative.image_pipeline.base import BaseScene, _image_type
from qualify_api.creative.image_pipeline.compose_run import ComposedSlide, RenderUnavailable
from qualify_api.creative.image_pipeline.layer import (
    CatalogProduct,
    LayerRequest,
    SlideInput,
    layer_enabled,
)
from qualify_api.creative.image_pipeline.layer_run import QUEUE_SIGNALS, PiecePrice
from qualify_api.creative.image_pipeline.program_title import PROGRAM_TITLE_PARAM
from qualify_api.creative.image_pipeline.style_check import clean_name, cut_name
from qualify_api.creative.image_pipeline.style_context import DbStyleContext
from qualify_api.creative.image_pipeline.style_layer import (
    DECIDED,
    NO_FIXED_TEXTS,
    NOT_BESIDE_A_WARNING,
    STYLE_PROMPT_VERSION,
    StyleLayerRequest,
    StyleLayerResult,
    carried_warnings,
    changed_in,
    data_behind,
    drawable_document,
    fitting,
    in_lines,
    keeps_back,
    keeps_back_its_warning,
    lacks_a_warning,
    leaves_out_a_warning,
    leaves_out_the_fact,
    left_for_a_warning,
    left_out,
    offers,
    product_doubts_left_out,
    product_warnings_left_out,
    refilled,
    still_stands,
    tells_all,
    without_a_warning,
    without_fixed_texts,
    write_style_texts,
)
from qualify_api.creative.image_pipeline.style_notices import (
    CUTOUT_FILE,
    LEFT_OUT_PARAM,
    LOGO_FILE,
    NAME_REASONS,
    STYLE_FALLBACK_PARAM,
    STYLE_PHOTO_FILE,
    WARNINGS_PARAM,
    kept_cause,
    kept_reason,
)
from qualify_api.creative.image_pipeline.style_text_rules import _LINK
from qualify_api.creative.image_pipeline.style_units import (
    FACT_LOST,
    FACT_LOST_ALONE,
    IN_LINES,
    MIXED,
    NOTHING,
)
from qualify_api.creative.media import JPEG, LayerWrite, MediaUsage, _MediaFailed, _Saver
from qualify_api.creative.product_cutouts import Cutout
from qualify_api.creative.topic_source import topic_words

if TYPE_CHECKING:
    from qualify_api.creative.media import MediaProducer

logger = logging.getLogger(__name__)

#: The queue step of the decision, and those of the texts and their one rewrite. Fixed and
#: negative like `LAYER_STEPS` (-100…-102), so they never move the router's numbering.
STYLE_DECISION_STEP = -110
#: Each call takes the next one. A pass uses two at most; the others are for the texts of an
#: earlier pass that rest on data the owner changed since.
STYLE_TEXT_STEPS = (-111, -112, -113, -114)
#: How many times one pass draws: as written, and once more with other texts.
_DRAWINGS = 2
#: Compose rounds of `attempt_step`, one per different drawing (the same piece with another price
#: is another one): 0 and 1 are today's layer and its rewrite.
_STYLE_ROUNDS = range(2, 10)
#: What the style's calls of one piece may spend. The rest of `LAYER_BUDGET_USD` is what
#: today's layer needs when it takes over [H].
STYLE_BUDGET_USD = Decimal("0.12")

# Why a piece came out without the brand's style (`STYLE_FALLBACK_PARAM["code"]`).
NO_RECIPE = "no_recipe"  # the style has no design for this format, price or data
NAME_TOO_LONG = "name_too_long"  # there is a design, and the product's name fits in none
NAME_HAS_SYMBOL = "name_has_symbol"  # the product's name has a character no design can draw
NAME_HAS_LINK = "name_has_link"  # …or what reads as a web address
NAME_NOT_A_TITLE = "name_not_a_title"  # …or says what a title may not («Envío gratis»)
DOES_NOT_FIT = "does_not_fit"  # its price or data are too long for the design
FILE_MISSING = "file_missing"  # a photo of the style, or the brand's logo, cannot be read
STYLE_UNREADABLE = "style_unreadable"  # the style or the business's data cannot be read
TEXTS_REFUSED = "texts_refused"  # no text could be used, or the call failed
NO_TITLE_LEFT = "no title can be drawn without the warning"
WARNING_IN_SCENE = "warning_in_scene"  # it is in the sentence of a scene, and says nothing alone
SENTENCE_IN_LINES = "sentence_in_lines"  # it is not known how its lines go on one
WARNING_LEFT_OUT = "warning_left_out"  # what the owner warns of does not go whole in any design
FACT_IN_SCENE = "fact_in_scene"  # with the style, the piece had nothing of it for the customer
NOTHING_TO_TELL = "nothing_to_tell"  # nothing they typed is for a customer to read
NAME_AND_WARNING = "name_and_warning"  # the product's name and its warning do not fit together
DRAWING_REFUSED = "drawing_refused"  # drawn, but not good enough to show
RENDER_FAILED = "render_failed"  # the drawing itself failed
FAILED = "failed"  # anything else
#: The switch is off and the piece the owner sees has the style: today's look, and it is said.
SWITCHED_OFF = "switched_off"

#: What the owner reads when their styled piece stays (`service.KEPT_PREVIOUS_PREFIX` + this).
NO_DESIGN_TEXT = "el diseño no sirve con el precio, los datos o la foto que tienes ahora"
STYLE_FAILED_TEXT = "esta vez no pudimos usar el estilo de tu marca"

#: The rules about the characters of a name, as `style_layer` says that it breaks them.
_SYMBOL_PROBLEMS = ("symbols, links or accounts are not allowed", "hashtag", "emoji")
_SITE = re.compile(rf"https?:|www\.|{_LINK.pattern}", re.IGNORECASE)

#: Why the writer left the piece to today's look, when it is not «this time»: its code.
_LEFT_FOR_GOOD = {
    style_layer.WARNING_LEFT_OUT: WARNING_LEFT_OUT,
    style_layer.NAME_WARNED: NAME_AND_WARNING,
    MIXED: WARNING_IN_SCENE,
    IN_LINES: SENTENCE_IN_LINES,
    NOTHING: NOTHING_TO_TELL,
    FACT_LOST: FACT_IN_SCENE,
    FACT_LOST_ALONE: FACT_IN_SCENE,
}

#: The piece's media in a request, before their bytes are known.
_PHOTO, _CUTOUT, _LOGO = "photo", "cutout", "logo"


@dataclass(frozen=True)
class StyleFallback:
    """Why the piece is made without the style."""

    code: str
    detail: str = ""
    style_version_id: UUID | None = None
    #: the sentence of the owner's that it is about, for them to read it
    text: str = ""

    def as_json(self) -> dict[str, str]:
        version = {"style_version_id": str(self.style_version_id)} if self.style_version_id else {}
        said = {"text": self.text} if self.text else {}
        return {"code": self.code, "detail": self.detail[:500], **version, **said}

    def params(self) -> dict[str, Any]:
        """What the piece's first file carries."""
        return {STYLE_FALLBACK_PARAM: self.as_json()}


@dataclass
class StyleSpend:
    """What the style of this piece has cost, in every pass; its calls are already in the piece's
    usage. `usd` is where any later call starts from: the style's, or today's layer."""

    usd: Decimal = Decimal(0)
    #: the answers of earlier passes, by step
    answers: dict[int, Mapping[str, Any]] = field(default_factory=dict)

    @property
    def photo_again(self) -> bool:
        """The photo showed invented letters: a second one was asked for, and may be paid."""
        return any(answer["regenerate"] for answer in self.answers.values())


class _Fallback(Exception):
    """Leaves the style's path; never seen outside this module."""

    def __init__(self, code: str, detail: str = "", text: str = "") -> None:
        super().__init__(f"{code}: {detail}")
        self.code, self.detail, self.text = code, detail, text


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
    """The piece's style, decided: ready to draw, or the reason it will not be. Without either,
    the piece is today's and only owes what an earlier pass started."""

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


def _context(producer: MediaProducer) -> Any:
    return getattr(producer, "_style_context", None) or DbStyleContext()


# -- 0. what was already paid ---------------------------------------------------------------


def _takes_style(brief: ContentBrief) -> bool:
    """A style draws one image: no recipe for a gallery nor for a video."""
    return (
        brief.kind is ContentKind.STATIC_FLYER
        and not brief.media.carousel
        and brief.format is not ContentFormat.REELS_9_16
    )


def saved_spend(
    producer: MediaProducer, brief: ContentBrief, usage: list[MediaUsage]
) -> StyleSpend:
    """What the style's calls of earlier passes cost, booked in `usage` now: before this pass can
    fail, find the switch off or go on with today's look. Reads nothing outside the queue nor in
    the first pass of a piece."""
    spend = StyleSpend()
    run = pipeline.current_preparation()
    # every step that ends moves the version of its run, which starts at 1
    if run is None or run.version <= 1 or not _takes_style(brief):
        return spend
    store = pipeline.PipelineStore()
    for step in STYLE_TEXT_STEPS:
        row = store.load_step(run, step)
        if row is None:
            break
        if row["result"] is not None:
            _book(producer, spend, usage, step, row["result"])
    return spend


def _book(
    producer: MediaProducer,
    spend: StyleSpend,
    usage: list[MediaUsage],
    step: int,
    answer: Mapping[str, Any],
) -> None:
    spend.answers[step] = answer
    spend.usd = Decimal(answer["spent_usd"])  # cumulative
    for stats in answer["usage"]:
        layer_run._append(producer, usage, stats)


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
    revision: int,
    spend: StyleSpend,
    owner_photo: bool = False,
) -> StylePlan | None:
    """The style this piece is drawn with; None: today's piece, with nothing to record.
    `logo_key`: the brand's logo now, also for a piece that carries it inside its scene. Raises
    when it misses the style and the owner keeps the piece they see (`_kept`)."""
    if not _takes_style(brief):
        return None
    plan = _plan(
        producer, tenant_id, draft_id, brief, copy, brand_name, logo_key, owner_photo, spend
    )
    todays = plan is None or (plan.version is None and plan.fallback is None)
    if todays and _left_behind(_context(producer), tenant_id, draft_id, revision):
        return StylePlan(StyleFallback(SWITCHED_OFF))
    if plan and plan.request and revision > 1:
        try:
            styled = _context(producer).shows_style(tenant_id, draft_id)
        except Exception:  # noqa: BLE001 - in doubt the piece keeps the style, never lost
            logger.warning("draft %s: its style is unreadable", draft_id, exc_info=True)
            styled = True
        if styled:
            plan = replace(plan, request=replace(plan.request, keeps_style=True))
    if plan is not None and plan.fallback is not None and not _photo_asked():
        _kept(_context(producer), plan.fallback, tenant_id, draft_id, revision)
    return plan


def _plan(
    producer: MediaProducer,
    tenant_id: UUID,
    draft_id: UUID,
    brief: ContentBrief,
    copy: CopyPayload,
    brand_name: str,
    logo_key: str | None,
    owner_photo: bool,
    spend: StyleSpend,
) -> StylePlan | None:
    today = StylePlan() if spend.answers else None
    if not brand_style_enabled(tenant_id) or not layer_enabled(tenant_id=tenant_id):
        return today
    run = pipeline.current_preparation()
    store = pipeline.PipelineStore() if run is not None else None
    context = _context(producer)
    decided = None
    if run is not None and store is not None:
        row = store.load_step(run, STYLE_DECISION_STEP)
        if row is not None:
            decided = dict(row["request"])
            missed = (row["result"] or decided).get("fallback")
            if missed:
                return StylePlan(_fallback_from(missed))
        if store.load_step(run, layer_run.LAYER_STEPS[0]) is not None:
            return today  # today's layer was already asked, with the switch off: it finishes
    if decided is not None and not decided.get("style_version_id"):
        return today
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
    elif plan and plan.fallback:
        _record_fallback(plan.fallback)
    return plan


def _left_behind(context: Any, tenant_id: UUID, draft_id: UUID, revision: int) -> bool:
    """The switch is off and the owner asked for another version of a piece that HAS the style.
    One read, and only for another version. The style never costs the piece."""
    if revision <= 1 or (brand_style_enabled(tenant_id) and layer_enabled(tenant_id=tenant_id)):
        return False
    try:
        return context.shows_style(tenant_id, draft_id)
    except Exception:  # noqa: BLE001 - only the notice is lost
        logger.warning("draft %s: its style is unreadable", draft_id, exc_info=True)
        return False


def _photo_asked() -> bool:
    """The piece's photo was already asked for in an earlier pass: the caller reads it back, and
    with it its cost, before `draw_with_style` settles the piece."""
    run = pipeline.current_preparation()
    return run is not None and pipeline.PipelineStore().load_step(run, run.step) is not None


def _record_fallback(fallback: StyleFallback) -> None:
    """Beside the decision: a later pass does not go back to the style after today's look."""
    run = pipeline.current_preparation()
    if run is not None:
        pipeline.PipelineStore().complete_step(
            run.tenant_id,
            identity={**run.params(), "s": STYLE_DECISION_STEP},
            result={"fallback": fallback.as_json()},
            run=run,
        )


def _kept(
    context: Any, fallback: StyleFallback, tenant_id: UUID, draft_id: UUID, revision: int
) -> None:
    """Raises when the owner asked for another version of a piece that HAS the brand's style: the
    one they see stays (`service._keep_previous_version`), never replaced by today's look. A new
    piece, or one that never had the style, goes on with today's."""
    if fallback.code == SWITCHED_OFF:
        return  # turned off for everyone: the owner still gets the version they asked for
    if revision <= 1 or not context.shows_style(tenant_id, draft_id):
        return
    said = {NO_RECIPE: NO_DESIGN_TEXT, DOES_NOT_FIT: NO_DESIGN_TEXT, **NAME_REASONS}
    raise _MediaFailed(
        FailureReason.RENDER_ERROR.value,
        said.get(fallback.code)
        or kept_reason(fallback.code, fallback.detail, fallback.text)
        or STYLE_FAILED_TEXT,
        raw=f"brand style {fallback.code}: {fallback.detail}",
        cause=kept_cause(fallback.code, fallback.detail),
    )


def _fallback_from(saved: Mapping[str, str]) -> StyleFallback:
    version = saved.get("style_version_id")
    return StyleFallback(
        saved["code"],
        saved.get("detail", ""),
        UUID(version) if version else None,
        saved.get("text", ""),
    )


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
    text = getattr(exc, "text", "") if isinstance(exc, _Fallback) else ""
    return StyleFallback(code, detail, version.version_id if version else None, text)


def _no_offer(code: str, refused: Mapping[str, str], names: str) -> _Fallback:
    """`code`, or that of the product's name when it is what keeps a design from the piece: too
    long, or what it has. `names`: those of the piece."""
    unprintable = [why for why in refused.values() if why.startswith(style_layer.NAME_REFUSED)]
    if any(why.startswith(style_layer.NAME_TOO_LONG) for why in refused.values()):
        code = NAME_TOO_LONG
    elif any(problem in why for why in unprintable for problem in _SYMBOL_PROBLEMS):
        # the «@» of an e-mail or an account is a symbol
        code = NAME_HAS_LINK if _SITE.search(names) and "@" not in names else NAME_HAS_SYMBOL
    elif unprintable:
        code = NAME_NOT_A_TITLE
    return _Fallback(code, "; ".join(f"{r}: {why}" for r, why in refused.items()))


def _stored_file(producer: MediaProducer, key: str, what: str) -> _File:
    try:
        data = producer._read(key)
    except Exception as exc:  # noqa: BLE001 - gone, or the store does not answer
        raise _Fallback(FILE_MISSING, f"{what}: {type(exc).__name__}") from exc
    if not data:
        raise _Fallback(FILE_MISSING, what)
    return _File(data, _image_type(data)[0], key)


def _descriptions(
    context: Any, tenant_id: UUID, brand_id: UUID, products: Sequence[CatalogProduct]
) -> tuple[tuple[str, ...], bool]:
    """What the owner says of each of some products, and whether that of one could not be read."""
    if not products:
        return (), False
    ids = [product.product_id for product in products]
    try:
        found = context.descriptions(tenant_id, brand_id, ids)
    except QUEUE_SIGNALS:
        raise
    except Exception as exc:  # noqa: BLE001 - the piece goes on without what it may not say
        logger.warning("the products' descriptions were not read: %s", type(exc).__name__)
        return (), True
    return tuple(found[i] for i in ids if found.get(i)), any(i not in found for i in ids)


def _products_of(
    brief: ContentBrief, found: Sequence[CatalogProduct]
) -> tuple[tuple[CatalogProduct, ...], layer_run.PiecePrice, tuple[CatalogProduct, ...]]:
    """The product of the piece and its price (`resolve_piece_price`), and all those that it may be
    when nothing tells which."""
    products, price = layer_run.resolve_piece_price(
        found,
        price_line=brief.media.price_line,
        product_ref=brief.product_ref,
        edited=brief.media.price_edited,
    )
    return products, price, tuple(found) if price.shared or len(products) > 1 else ()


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
    products, price, several = _products_of(brief, found)
    product_id = products[0].product_id if len(products) == 1 else None
    saved = context.facts(tenant_id, brief.brand_id, product_id)
    if price.shared:  # the description is that of one of several products
        saved = replace(saved, product_description="")
        names = [name for p in found if (name := clean_name(p.name))]
        cut = cut_name(products[0].name, names, [saved.sector])
        if cut:
            raise _Fallback(NAME_NOT_A_TITLE, f"«{products[0].name}» hides what «{cut}» is")
    # which one it is, nobody knows: a warning of any of them is of this piece
    alike, unread = _descriptions(context, tenant_id, brief.brand_id, several)
    logo = _stored_file(producer, logo_key, LOGO_FILE) if logo_key else None
    ids = asset_ids(document)
    keys = context.files(tenant_id, brief.brand_id, ids) if ids else {}
    style_files = {i: _stored_file(producer, keys[i], STYLE_PHOTO_FILE) for i in ids}
    cutout, cutout_file, product = None, None, {"photo": ASSET_PREFIX + _PHOTO}
    if len(media.product_keys) == 1 and not media.background_key:
        cutout = context.cutout(tenant_id, brief.brand_id, media.product_keys[0])
        if cutout is not None and owner_photo and not cutout.is_outline:
            cutout = None
    if cutout is not None:
        key = cutout.source_object_key if cutout.is_outline else cutout.object_key
        cutout_file = _stored_file(producer, key or "", CUTOUT_FILE)
        product = {"photo": ASSET_PREFIX + _CUTOUT, "cutout": True}
        if cutout.is_outline:
            product["outline"] = [[list(p) for p in shape] for shape in cutout.outline or ()]
            product["photo_size"] = [cutout.photo_width, cutout.photo_height]
    typed, unsure = topic_words(brief)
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
        owner_words=typed,
        unsure_words=unsure,
        # «Describe la escena»; over the owner's own photo they write what the piece says
        scene_words=not owner_photo,
        alike=alike,
        alike_unread=unread,
        currency_code=saved.currency_code,
        product=product if media.product_keys else None,
        photo=ASSET_PREFIX + _PHOTO,
        logo=ASSET_PREFIX + _LOGO if logo else None,
    )
    offered, refused = offers(request, system)
    called = " ".join(product.name for product in products)
    if not offered:
        raise _no_offer(NO_RECIPE, refused, called)
    # what the server puts on the piece is known now: a price too long is found before paying
    offered, too_long = fitting(document, offered)
    if not offered:
        raise _no_offer(DOES_NOT_FIT, too_long, called)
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
    spend: StyleSpend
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
    spend: StyleSpend,
    photo_key: str | None = None,
) -> StyleOutcome:
    """The piece drawn with its style, or the reason to make today's one over `scene` (which may
    have been made again once, for invented letters: `regenerate`, None for the owner's photo).
    `photo_key`: where the owner's own photo is stored."""
    if plan.version is None:
        if spend.photo_again:  # with its cost: the pass that asked for it did not finish
            scene = _again(regenerate, scene)
        if plan.fallback is not None:
            _kept(_context(producer), plan.fallback, tenant_id, draft_id, save.revision)
        return StyleOutcome(scene, fallback=plan.fallback)
    drawing = _Drawing(
        producer=producer,
        plan=plan,
        tenant_id=tenant_id,
        draft_id=draft_id,
        revision=save.revision,
        save=save,
        usage=usage,
        spend=spend,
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
        _record_fallback(fallback)
        _kept(_context(producer), fallback, tenant_id, draft_id, save.revision)
    return StyleOutcome(drawing.scene, slide, fallback)


def _again(regenerate: Callable[[], BaseScene | None] | None, scene: BaseScene) -> BaseScene:
    """The photo made again, or the one there is."""
    try:
        return (regenerate and regenerate()) or scene
    except QUEUE_SIGNALS:
        raise
    except Exception as exc:  # noqa: BLE001 - the piece goes on with the photo it has
        logger.warning("the photo was not made again: %s", type(exc).__name__)
        return scene


def _draw(drawing: _Drawing) -> ComposedSlide:
    plan = drawing.plan
    note, why = "", _Fallback(FAILED)
    steps = iter(STYLE_TEXT_STEPS)
    for _drawing in range(_DRAWINGS):
        texts, content = _texts(drawing, steps, note)
        fitted = _fitted(plan, texts, content)
        if fitted[1] and _no_room_code(plan, texts, fitted[2]) == WARNING_LEFT_OUT:
            if labels := keeps_back_its_warning(texts.get("labels")):  # the style without it
                texts = {**texts, "labels": labels}
                fitted = _fitted(plan, texts, content)
        content, problems, no_room = fitted
        if problems:
            if problems == [NO_TITLE_LEFT]:  # no other words would do, so none are asked for
                raise _Fallback(WARNING_LEFT_OUT, NO_TITLE_LEFT)
            why = _Fallback(_no_room_code(plan, texts, no_room), "; ".join(problems))
        else:
            result, layer = _render(drawing, texts, content)
            if result["status"] == "composed":
                return ComposedSlide(
                    position=0,
                    key=str(result["key"]),
                    image=None,
                    layer=layer,
                    params=_params(result, layer, texts, plan, no_room),
                )
            why = _Fallback(result["code"], result["detail"])
            if not result.get("rewrite"):
                break
        note = (
            f"El programa no pudo dibujar estos textos con la receta «{texts['recipe']}»: "
            f"{why.detail}. Escríbelos más cortos o usa otra receta."
        )
    raise why


def _texts(
    drawing: _Drawing, steps: Iterator[int], note: str
) -> tuple[Mapping[str, Any], dict[str, Any]]:
    """The recipe with its texts, and the piece's content over the business's data of now. Those
    of an earlier pass while they still hold; else written, one queue step per call. When Claude
    sees invented letters in a generated photo the piece shows, the photo is made again once, as
    today."""
    plan = drawing.plan
    assert plan.request is not None
    for step in steps:
        shown = _shown(drawing)
        answer = drawing.spend.answers.get(step) or _write(drawing, step, note, shown)
        if answer["regenerate"]:
            drawing.scene = _again(drawing.regenerate, drawing.scene)
        if not answer["recipe"]:
            reason = answer["fallback_reason"] or ""
            code = _LEFT_FOR_GOOD.get(reason, TEXTS_REFUSED)
            raise _Fallback(code, reason, in_lines(plan.request) if reason == IN_LINES else "")
        content = None
        if answer["shown_sha256"] == shown.sha256:
            content = refilled(
                plan.request,
                answer["recipe"],
                answer["written"],
                answer["phrases"],
                answer["behind"],
                answer.get("labels"),
            )
        if content is not None:
            return answer, content
        logger.info("draft %s: its data changed, its texts are written again", drawing.draft_id)
    raise _Fallback(TEXTS_REFUSED, "the business's data changed too many times")


def _shown(drawing: _Drawing) -> _File:
    """What Claude sees: the piece's photo, or the cutout when every recipe shows that."""
    plan, scene = drawing.plan, drawing.scene
    if not plan.shows_photo and plan.cutout_file is not None:
        return plan.cutout_file
    return _File(scene.image, _image_type(scene.image)[0], None)


def _write(drawing: _Drawing, step: int, note: str, shown: _File) -> Mapping[str, Any]:
    """One paid call, booked. Never made twice for the same step."""
    plan = drawing.plan
    assert plan.request is not None
    generated = plan.shows_photo and not plan.owner_photo
    slide = SlideInput(0, shown.data, shown.content_type, owner_photo=not generated)
    base = replace(plan.request.base, slides=(slide,), rewrite_note=note)
    # what an earlier answer decided of the owner's sentence is not asked nor paid for again
    before = [(one.get("labels") or {}).get(DECIDED) for one in drawing.spend.answers.values()]
    request = replace(plan.request, base=base, decided=next(filter(None, before), None))
    writer = getattr(drawing.producer, "_style_writer", None) or _default_writer
    _writer, claim, _layer_context = layer_run._seams(drawing.producer)
    # one cap for every call of the piece, whatever the pass
    budget = DollarMeter(STYLE_BUDGET_USD, spent_usd=drawing.spend.usd)

    def photo_again(result: StyleLayerResult) -> bool:
        return (
            step == STYLE_TEXT_STEPS[0]
            and generated
            and result.invented_text
            and _PHOTO in asset_ids(dict(result.content))
            and drawing.regenerate is not None
            and claim(
                tenant_id=drawing.tenant_id,
                brand_id=base.brand_id,
                draft_id=drawing.draft_id,
                revision=drawing.revision,
                position=0,
                reason="base_has_invented_text",
                model_id=result.model_id,
                prompt_version=result.prompt_version,
            )
        )

    def call() -> dict[str, Any]:
        result: StyleLayerResult = writer(request, budget=budget)
        recipe, reason, again = result.recipe, result.fallback_reason, False
        try:
            again = photo_again(result)
        except QUEUE_SIGNALS:
            raise
        except Exception as exc:  # noqa: BLE001 - the call is paid: its answer is saved anyway
            recipe, reason = None, f"the photo could not be made again: {type(exc).__name__}"
        return {
            "recipe": recipe,
            "recipe_variant_id": result.recipe_variant_id,
            "written": result.written,
            "phrases": result.phrases,
            "labels": result.labels,
            "behind": data_behind(request),
            "shown_sha256": shown.sha256,
            "dropped": result.why_dropped,
            "safe_title": result.safe_title,
            **({"program_title": True} if result.program_title else {}),
            **({"program_words": result.program_words} if result.program_words else {}),
            "check_failed": result.check_failed,
            "fallback_reason": reason,
            "model_id": result.model_id,
            "prompt_version": result.prompt_version + (layer_run.REWRITE_SUFFIX if note else ""),
            "usage": [layer_run._stats_json(s) for s in (result.stats, result.check_stats) if s],
            "spent_usd": str(budget.spent_usd),
            "regenerate": bool(again),
        }

    answer = layer_run._checkpointed(step, base, call, prompt_version=STYLE_PROMPT_VERSION)
    if answer is None:
        raise _Fallback(TEXTS_REFUSED, "the call was left without an answer in an earlier pass")
    _book(drawing.producer, drawing.spend, drawing.usage, step, answer)
    return answer


def _default_writer(request: StyleLayerRequest, *, budget: DollarMeter) -> StyleLayerResult:
    from qualify_api.claude_tools import api_key_from_env  # noqa: PLC0415

    return write_style_texts(request, api_key=api_key_from_env(), budget=budget)


def _fitted(
    plan: StylePlan, texts: Mapping[str, Any], content: dict[str, Any]
) -> tuple[dict[str, Any], list[str], dict[str, str]]:
    """The content without the optional texts that do not fit, what still does not, and why each
    text left out was. A tip that another text finishes needs that text."""
    assert plan.request is not None
    recipe = texts["recipe"]
    written, content = _only_neutral(plan, texts, texts["written"], content)
    if written is None:
        return content, [NO_TITLE_LEFT], {}
    no_room: dict[str, str] = {}
    problems = content_problems(plan.document, recipe, content)
    slots = read_recipe(BrandVisualSystem.model_validate(plan.document), recipe).written
    for slot in slots if problems else ():
        if slot.kind is SlotKind.HEADLINE:
            continue
        shorter = _without(content, slot.path)
        left = content_problems(plan.document, recipe, shorter)
        if len(left) < len(problems):
            no_room[slot.path] = "; ".join(p for p in problems if p not in left)[:300]
            content, problems = shorter, left
    if problems or not no_room:
        return content, problems, no_room
    if texts.get("program_title") and not tells_all(plan.request, content, texts.get("labels")):
        return content, list(no_room.values()), no_room  # it goes only with all that they wrote
    ours = [p for p in texts.get("program_words") or () if p in written and p not in no_room]
    if ours and keeps_back(plan.request, content, texts.get("labels")):
        for path in ours:  # so does a sentence of theirs that the program put
            no_room[path], content = (
                "it goes only with all that they wrote",
                _without(content, path),
            )
        problems = content_problems(plan.document, recipe, content)
    written = {p: t for p, t in written.items() if p not in no_room}
    labels = texts.get("labels")
    # a warning of the product's may be what did not fit
    left, content = _only_neutral(plan, texts, written, content)
    if left is None:
        return content, [NO_TITLE_LEFT], no_room
    if not still_stands(plan.request, recipe, left, texts["phrases"], labels):
        if product_warnings_left_out(plan.request, content, labels):
            return content, [NO_TITLE_LEFT], no_room  # the name says what its warning does
        return content, list(no_room.values()), no_room  # what is left leans on what did not fit
    for path in [p for p in left if left[p] != written.get(p)]:
        if content_problems(plan.document, recipe, content):
            content = _without(content, path)
    return content, content_problems(plan.document, recipe, content), no_room


def _only_neutral(
    plan: StylePlan, texts: Mapping[str, Any], written: Mapping[str, Any], content: dict[str, Any]
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """The texts of a piece and its content, with only what may be said when a warning is not whole
    in it (`without_a_warning`); None instead of the texts when no title is left."""
    assert plan.request is not None
    left = without_a_warning(
        plan.request, texts["recipe"], written, texts["phrases"], texts.get("labels")
    )
    if left is None or left == written:
        return left, content
    for path in written:
        if path not in left:
            content = _without(content, path)
    for path, value in left.items():
        if value != written.get(path):
            content = _with(content, path, value)
    return left, content


def _with(content: Mapping[str, Any], path: str, value: Any) -> dict[str, Any]:
    first, _, rest = path.partition(".")
    out = dict(content)
    out[first] = _with(out.get(first) or {}, rest, value) if rest else value
    return out


def _no_room_code(plan: StylePlan, texts: Mapping[str, Any], no_room: Mapping[str, str]) -> str:
    """Whether it is the owner's warning, copied whole, that has no room in the drawing, or all that
    they wrote for the customer."""
    assert plan.request is not None
    left = {p: t for p, t in texts["written"].items() if p not in no_room}
    warned = no_room and leaves_out_a_warning(
        plan.request, texts["recipe"], left, texts.get("labels")
    )
    if warned:
        return WARNING_LEFT_OUT
    lost = no_room and leaves_out_the_fact(plan.request, texts["recipe"], left, texts.get("labels"))
    return FACT_IN_SCENE if lost else TEXTS_REFUSED


def _without(content: Mapping[str, Any], path: str) -> dict[str, Any]:
    first, _, rest = path.partition(".")
    out = dict(content)
    if rest and isinstance(out.get(first), Mapping):
        out[first] = _without(out[first], rest)
    elif not rest:
        out.pop(first, None)
    return out


def _round_for(run: Any, store: Any, spec_sha256: str) -> int:
    """The steps of this very drawing: an earlier pass's, or the next free ones."""
    if run is None or store is None:
        return _STYLE_ROUNDS[0]
    for round_ in _STYLE_ROUNDS:
        row = store.load_step(run, compose_run.attempt_step(0, round_, 0))
        if row is None or row["request"]["spec_sha256"] == spec_sha256:
            return round_
    raise _Fallback(RENDER_FAILED, f"{len(_STYLE_ROUNDS)} different drawings of one piece")


def _render(
    drawing: _Drawing, texts: Mapping[str, Any], content: Mapping[str, Any]
) -> tuple[dict[str, Any], LayerWrite]:
    """The still — `composed` (stored) or `refused` — and the layer it draws. Read back when an
    earlier pass has the same one. Attempts, waits and steps are `compose_run`'s."""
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
    recipe, document = texts["recipe"], plan.document
    assert plan.request is not None
    if read_recipe(BrandVisualSystem.model_validate(document), recipe).fixed_texts and (
        lacks_a_warning(plan.request, recipe, content, texts.get("labels"))
    ):  # nobody read them beside the warning that is not there
        spec[NO_FIXED_TEXTS] = True
        document = without_fixed_texts(document, recipe)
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
        document=document,
        content=drawn,
    )
    by_ref = {file.sha256: file for file in used.values()} | dict(plan.style_files)

    def read_asset(asset_id: str) -> tuple[bytes, str]:
        return by_ref[asset_id].data, by_ref[asset_id].content_type

    run = pipeline.current_preparation()
    store = pipeline.PipelineStore() if run is not None else None
    round_ = _round_for(run, store, layer.spec_sha256)
    for attempt in range(compose_run.MAX_ATTEMPTS):
        step = compose_run.attempt_step(0, round_, attempt)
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
    result: Mapping[str, Any],
    layer: LayerWrite,
    texts: Mapping[str, Any],
    plan: StylePlan,
    no_room: Mapping[str, str],
) -> dict[str, Any]:
    """The provenance the file carries in `image_assets.params` (as `compose_params`)."""
    price = plan.price
    assert plan.request is not None
    written = {p: t for p, t in texts["written"].items() if p not in no_room}
    recipe, labels = texts["recipe"], texts.get("labels")
    warnings = carried_warnings(plan.request, recipe, written, labels)
    content = layer.spec["content"]
    missing = left_out(plan.request, recipe, content, labels, no_room)
    dropped = {
        **(texts.get("dropped") or {}),
        **dict.fromkeys(changed_in(written, content), NOT_BESIDE_A_WARNING),
        **no_room,
    }
    removed = left_for_a_warning(dropped) or NO_FIXED_TEXTS in layer.spec
    doubts = product_doubts_left_out(plan.request, content, labels)
    if any(one.get("warning") for one in missing):  # it takes them all out: it is what is told
        removed = removed or bool(doubts)
    # beside a warning that they typed, only their own sentences count, and not a text of ours that
    # went with it: they did not write «otras frases»
    theirs = bool(doubts) or any(
        not (one.get("warning") or one.get("for_us") or one.get("order")) for one in missing
    )
    missing = [
        {**one, "removed": (removed and theirs) or "removed" in one} if one.get("warning") else one
        for one in missing
    ]
    missing += [
        {"text": text, "fits": False, "product": True, "removed": removed}
        for text in product_warnings_left_out(plan.request, content, labels)
    ]
    if not any(one.get("warning") for one in missing):
        missing += [
            {"text": text, "fits": False, "product": True, "removed": False} for text in doubts
        ]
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
        **({PROGRAM_TITLE_PARAM: True} if texts.get("program_title") else {}),
        "layer_check_failed": texts["check_failed"],
        # why each text that was left out was: it broke a rule, repeated, or had no room
        "layer_dropped": dropped,
        "base_sha256": result["base_sha256"],
        **(price.provenance() if price else {}),
        **(price.product_param() if price else {}),
        **({WARNINGS_PARAM: warnings} if warnings else {}),
        **({LEFT_OUT_PARAM: missing} if missing else {}),
    }


__all__ = [
    "STYLE_BUDGET_USD",
    "STYLE_DECISION_STEP",
    "STYLE_TEXT_STEPS",
    "StyleFallback",
    "StyleOutcome",
    "StylePlan",
    "StyleSpend",
    "draw_with_style",
    "plan_style",
    "saved_spend",
]
