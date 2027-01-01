"""ContentService — the draft lifecycle of the Brand Content Engine (design §4.4).

Same shape as ``ConnectService`` / ``PublishService``: keyword-only UUID identity on
every method, never ambient; all tenant-data access through the sanctioned
``tenant_session`` door (here via ``PostgresContentRepository``); every status mutation
computed by ``fsm.apply_transition``, nowhere else.

The one rule this module exists to uphold (§7.4): **every exit path of
``run_generation`` writes a terminal or ``GENERATED`` status.** A draft stuck in
``DRAFTING`` forever is the failure mode of in-process execution, so the method is
wrapped so that refusals, budget blocks, provider failures and *unexpected* exceptions
all land in ``FAILED`` with a typed ``failure_reason`` — and the reaper
(``dispatch.reap_stale_drafts``) covers the only case code cannot: the process dying
mid-flight.

Image generation in this slice: only the no-model routes (``TEMPLATE_ONLY`` /
``FROM_UPLOAD``) are in MVP scope, and the local template renderer is not wired here
yet — when the brand kit has no ``template_asset_key`` there is nothing to render, and a
**copy-only draft is legal** (the operator attaches their own photo at publish time).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal
from functools import wraps
from typing import Any, Protocol
from uuid import UUID, uuid4

from qualify_creative.ad_destination import AdCTA
from qualify_creative.adapters.anthropic_copy import CopyRefused
from qualify_creative.brand import (
    check_hard_rules,
    check_route_allowed,
    fit_caption,
    printed_limits,
    render_prompt,
)
from qualify_creative.brand.fidelity import RULE_CAPTION_LENGTH
from qualify_creative.brand.render import VARIANT_ANGLES
from qualify_creative.creations import (
    REQUEST_LOCAL_VIDEO,
    CreationNotOffered,
    CreationPrice,
    GivenBack,
    weight_for,
)
from qualify_creative.effects import RecipeProblem
from qualify_creative.enums import (
    AdImageMode,
    ContentKind,
    FailureReason,
    GenerationTask,
    PaidBy,
    PostCategory,
    ReuseType,
    SlideSource,
    default_category,
)
from qualify_creative.providers import (
    CredentialResolver,
    GenerationRequest,
    GenerationResult,
    PricingTable,
    RenderedPrompt,
    Usage,
)
from qualify_creative.queue_errors import (
    CANCELLED_TEXT,
    FINAL_EXPIRED_TEXT,
    UNCERTAIN_REASON,
    UNCERTAIN_VIDEO_TEXT,
    uncertain_error,
)
from qualify_creative.router import BudgetContext, CreativeRouter, Hop, HopAction
from qualify_creative.schemas import (
    HASHTAG_HARD_LIMIT,
    BrandContext,
    BrandKit,
    BrandVoiceProfile,
    ContentBrief,
    CopyPayload,
    HardFailure,
    OwnerRebuild,
)
from qualify_shared import observability
from qualify_shared.db.session import tenant_session, tenant_unit_of_work
from sqlalchemy import select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError

from qualify_api.claude_tools import cost_breakdown
from qualify_api.creative import models as orm
from qualify_api.creative import review, trace
from qualify_api.creative.base_photos import alert_missing_bases, record_base_photos
from qualify_api.creative.brand_spend import month_spend_usd
from qualify_api.creative.brand_style_gate import require_style_choice, takes_brand_design
from qualify_api.creative.creations import (
    CHARGED,
    VIDEO_INCOMPLETE,
    CreationsBalance,
    CreationsLedger,
    NotEnoughCreations,
    PostgresCreationsLedger,
    VideoCharge,
    owed_again,
    refunded_seconds,
)
from qualify_api.creative.data_templates import PIPELINE_VERSION as TEMPLATE_PIPELINE_VERSION
from qualify_api.creative.data_templates import menu_notices
from qualify_api.creative.dispatch import (
    TaskDispatcher,
    claim_waiting_drafts,
    reap_stale_drafts,
)
from qualify_api.creative.draft_mode import (
    DRAFT_EXPIRED_TEXT,
    DRAFT_FAILED,
    DRAFT_FINAL_SCHEDULED,
    DRAFT_READY,
    DRAFT_RENDERING,
    FINAL_FAILURE_DUE,
    FINAL_LOST,
    FINAL_NOT_ORDERED_TEXT,
    FINAL_UNSENT,
    FINAL_USAGE_DUE,
    draft_expired,
    draft_state,
    final_failure_due,
    final_retryable,
    final_stale,
    lost_final_text,
    lost_part_text,
    preview_expired,
    raw_final_task_id,
)
from qualify_api.creative.final_orders import (
    has_queue,
    keeps_expired_refund,
    lock_piece,
    release_stranded,
    shown_blocks,
    with_shown_block,
)
from qualify_api.creative.free_design_switch import FREE_DESIGN
from qualify_api.creative.fsm import (
    APPROVED,
    DRAFT_STATUSES,
    DRAFTING,
    FAILED,
    GENERATED,
    PUBLISHED,
    REJECTED,
    STAGED,
    DraftTrigger,
    InvalidTransition,
    apply_transition,
)
from qualify_api.creative.heartbeat import beating
from qualify_api.creative.image_pipeline.free_run import free_design_on
from qualify_api.creative.image_pipeline.free_scope import takes_free_design
from qualify_api.creative.image_pipeline.style_notices import (
    caption_texts,
    free_design_notes,
    free_design_notice,
    kept_step,
    left_out_notices,
    style_notice,
    styled,
)
from qualify_api.creative.local_cap import check_local_daily_cap
from qualify_api.creative.media import (
    BRAND_COLORS_DEFAULT,
    BRAND_FONT_DEFAULT,
    KEPT_FROM_REVISION,
    RESUMED_VIDEO_FAILED_TEXT,
    UNAVAILABLE_TEXT,
    BasePhoto,
    FinalOutcome,
    MediaProducer,
    MediaUsage,
    MediaWarning,
    MediaWrite,
    TemplateRunWrite,
    ai_generated_media,
    gallery_slide_is_paid,
)
from qualify_api.creative.pieces import orm_top_level_piece, unplayed_parts_sql
from qualify_api.creative.pipeline import (
    current_preparation,
    frozen_inputs,
    has_paid_steps,
    pipeline_assembly,
)
from qualify_api.creative.preview_recovery import PreviewStates, preview_states
from qualify_api.creative.queue_dispatch import (
    CheckpointError,
    QueueDispatcher,
    queue_enabled,
    transactional_dispatch,
)
from qualify_api.creative.undelivered import (
    KEPT_NOTE_END,
    KEPT_PREVIOUS_PREFIX,
    OutcomeNotSaved,
    record_failure,
    restore_brief_in_session,
    settle_recorded,
    settle_recorded_failure,
    settle_undelivered,
    undone_note,
    wake_after,
    with_refund,
)
from qualify_api.creative.vendor_tasks import (
    PENDING as TASK_PENDING,
)
from qualify_api.creative.vendor_tasks import (
    DraftVendorTasks,
    FinalVendorTasks,
    VendorTaskRecord,
    VendorTaskStore,
    context_of,
    resumable,
    snapshot,
)
from qualify_api.creative.versions import visible_version
from qualify_api.creative.video_pipeline.local import effects_version_for, is_local_recipe
from qualify_api.creative.video_pipeline.recipe import RecipeRefused, refuse_unbuilt_recipe
from qualify_api.creative.video_pipeline.recompose import composes_over_seedance
from qualify_api.plans.packs import legacy_seconds_per_video
from qualify_api.tenancy.acting import require_acting_member

logger = logging.getLogger(__name__)
#: Every vendor call of a generation and its cost, one line each plus a total per
#: draft (§ request 2026-10-01: "que los costos del generador se impriman en la
#: terminal para auditarlos"). Its own logger, so it can be filtered or routed; the
#: same facts are stored durably in `creative_usage_events`.
cost_logger = logging.getLogger("qualify_api.creative.costs")

#: m-25103284: how often a queued final restarts its `rendering_at` while it is made
#: (well under `draft_mode.FINAL_STALE_SECONDS`, 20 min). Tests shorten it.
FINAL_HEARTBEAT_EVERY_S = 60.0


def _beating(beat: Callable[[], None], every_s: float) -> AbstractContextManager[None]:
    """Call `beat` every `every_s` seconds on a daemon thread while the block runs; it
    stops (and is waited for) when the block ends, so no beat lands after it. Shared with
    the local assembly since m-25119832 (`heartbeat.beating`)."""
    return beating(beat, every_s, name="creative-final-beat")


#: Stamped on every draft this service creates; provenance, per the hard architectural
#: rule that every model-written artifact carries the pipeline that wrote it.
PIPELINE_VERSION = "creative-v1"
BRAND_APPLIED_PIPELINE_VERSION = "creative-v2-brand9"

#: The copy chain (design §4.1): Anthropic only — there is no aggregator mirror for
#: text, which is why a refusal is a policy outcome, not a fallback hop.
COPY_CHAIN: tuple[str, ...] = ("anthropic",)

_MTOK = Decimal(1_000_000)

#: The `image_assets.params` key a generation's composition warnings are kept under
#: (ticket 24803289: a catalog price that could not be printed whole). Not `warnings`,
#: which a template's assets already use for the render service's own.
COMPOSITION_WARNINGS_PARAM = "composition_warnings"
#: The kit has no letter or no colours: not true of an image drawn with the brand's style.
_KIT_LOOK_WARNINGS = frozenset({BRAND_FONT_DEFAULT, BRAND_COLORS_DEFAULT})


# ---------------------------------------------------------------------------
# Exceptions


class BrandNotReady(Exception):
    """The brand substrate is incomplete — raised by ``create_draft`` BEFORE any row is
    written, so a half-configured brand never accumulates doomed drafts."""

    def __init__(self, *, missing: tuple[str, ...]) -> None:
        super().__init__(f"brand not ready for generation; missing: {', '.join(missing)}")
        self.missing = missing


class RouteBlockedByPolicy(Exception):
    """The brief asks for an image route the brand's ``ImagePolicy`` blocks. Enforced
    before any row and before any vendor call — a blocked route costs nothing."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class UnknownDraft(Exception):
    """No draft with that id is visible in this tenant (missing or RLS-filtered —
    indistinguishable on purpose, same as ``UnknownConnection``)."""


class UnknownVariant(Exception):
    """No such variant visible in this tenant, or it belongs to another draft."""


class ApprovalBlocked(Exception):
    """An approval guard refused the copy about to be approved (ticket 24803289: a draft
    of a variations set quoting a price that is not the catalog's). Raised before any
    write; `detail` is the operator's Spanish."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class OwnMediaLocked(Exception):
    """m-25019217: an own-media piece (`ContentKind.OWN_MEDIA`, what the owner published
    from «Publicar») is the published file and caption as they went out — never edited
    and never regenerated. Raised before any charge, write or dispatch."""

    def __init__(self, draft_id: UUID) -> None:
        super().__init__(f"own-media piece {draft_id} cannot be edited or regenerated")
        self.draft_id = draft_id


class TemplatePieceLocked(Exception):
    """m-25042561: a data template piece prints what the business saved. It is never
    regenerated (a model would write it): change the data and make the template again.
    Raised before any charge, write or dispatch."""

    def __init__(self, draft_id: UUID) -> None:
        super().__init__(f"data template piece {draft_id} cannot be regenerated")
        self.draft_id = draft_id


#: The refund sentence of `clip_final.CHILD_EXPIRED_TEXT`, said only when it is on record.
_REFUND_SENTENCE = " Te devolvimos sus segundos."


def _unsettled_expiry(block: Mapping[str, Any]) -> bool:
    """Whether an expired final is neither marked nor given back yet (`final_view`'s rule)."""
    return (
        block.get("error") not in (DRAFT_EXPIRED_TEXT, FINAL_EXPIRED_TEXT)
        # a final that failed gave its seconds back already (D9)
        and block.get("status") != DRAFT_FAILED
    )


class DraftExpired(Exception):
    """A draft video's id can no longer make its final (m-24820142: ModelArk keeps a
    draft 7 days). Raised before any write or vendor call; the operator regenerates."""

    def __init__(self, detail: str = DRAFT_EXPIRED_TEXT) -> None:
        super().__init__(detail)
        self.detail = detail


#: m-24820842: what a failed gallery that kept some slides adds to its failure — the
#: owner's retry («Crear las que faltan») makes only the missing ones.
#: The UI reads the numbers from `DraftDetail.kept_slides` / `gallery_slides`, never
#: from this text (UX review 2026-11-03).
GALLERY_KEPT_TEXT = (
    "Ya están listas {done} de tus {total} diapositivas. Toca «Crear la que falta» y "
    "haremos solo esa."
)
GALLERY_KEPT_PLURAL_TEXT = (
    "Ya están listas {done} de tus {total} diapositivas. Toca «Crear las que faltan» y "
    "haremos solo esas."
)


def gallery_kept_text(done: int, total: int) -> str:
    """The note of a gallery that failed with `done` of its `total` slides finished."""
    template = GALLERY_KEPT_TEXT if total - done == 1 else GALLERY_KEPT_PLURAL_TEXT
    return template.format(done=done, total=total)


NOTHING_TO_FINISH_TEXT = (
    "Este carrusel no tiene diapositivas guardadas para terminar. Créalo de nuevo desde Crear "
    "publicación."
)


class NothingToFinish(Exception):
    """«Crear las que faltan» (m-24820842) on a draft that is not a failed gallery with
    finished slides: nothing is charged, written or dispatched. `detail` is Spanish."""

    def __init__(self, detail: str = NOTHING_TO_FINISH_TEXT) -> None:
        super().__init__(detail)
        self.detail = detail


class DuplicateDraftRequest(Exception):
    """A draft with this `request_key` already exists (a concurrent create won the
    unique index): `draft_id` is that draft. Raised by the repository, absorbed by
    `ContentService.create_draft`, which returns it without dispatching again."""

    def __init__(self, draft_id: UUID) -> None:
        super().__init__(f"draft {draft_id} already holds this request key")
        self.draft_id = draft_id


#: m-25205601 (D8): a «Probar esta parte» draft is a loose AI part, never a piece: it is not
#: approved or regenerated on its own; its Clip approves it with the rest, all or nothing.
AI_PART_TRY_NOT_A_PIECE = "ai_part_try_not_a_piece"


class TryNotAPiece(Exception):
    """A tried part (`try_key`) was asked to be approved or regenerated on its own. Nothing
    written; `code` is `AI_PART_TRY_NOT_A_PIECE`."""

    code = AI_PART_TRY_NOT_A_PIECE

    def __init__(self) -> None:
        super().__init__("Una prueba no se aprueba sola: úsala dentro de tu video.")


# ---------------------------------------------------------------------------
# Read models and write shapes (plain frozen dataclasses — no ORM leaves this module)


@dataclass(frozen=True)
class DraftRecord:
    """One ``content_drafts`` row as the service sees it."""

    id: UUID
    brand_id: UUID
    brief_id: UUID
    status: str
    failure_reason: str | None
    selected_variant_id: UUID | None
    voice_profile_version: int | None
    pipeline_version: str
    requires_ai_disclosure: bool
    approved_by: UUID | None
    approved_at: datetime | None
    created_at: datetime
    # the POST fields (0027, QUA-109)
    title: str = ""
    category: str | None = None
    reuse_type: str | None = None
    preview_key: str | None = None
    revision: int = 1
    approved_revision: int | None = None
    failure_detail: str | None = None
    #: m-24828906: the version the screen shows. None = a draft that failed its first
    #: generation has no version to show.
    active_version_id: UUID | None = None
    #: ADR 44 / VE-08 (0119): a part of a video by parts — its parent and 1-based place
    #: in the parent's plan. Both None on every other piece.
    parent_draft_id: UUID | None = None
    part_index: int | None = None
    #: m-25205601 (0195): the key of a loose AI part tried before its Clip exists; None
    #: on every other draft.
    try_key: UUID | None = None


@dataclass(frozen=True)
class VersionSummary:
    """One row of `piece_versions` as the version selector shows it (m-24828906):
    revision, when it was made, whether it came out, and its provenance and cost."""

    revision: int
    created_at: datetime
    status: str  # 'active' | 'failed'
    model_id: str
    model_revision: str | None
    spent_usd: Decimal
    id: UUID | None = None
    #: 0119 (VE-08): the brief the version was made from — a part's «Crear otra versión»
    #: writes a new one, so an earlier version shows its own description. None before 0119.
    brief_id: UUID | None = None


@dataclass(frozen=True)
class VariantRecord:
    id: UUID
    draft_id: UUID
    ordinal: int
    copy: Mapping[str, object]
    edited_copy: Mapping[str, object] | None
    fidelity: Mapping[str, object] | None
    model_id: str
    model_revision: str | None


@dataclass(frozen=True)
class ImageRecord:
    """One ``image_assets`` row: an image or (since 0026) a video, in carousel order."""

    id: UUID
    # NULL for media that lives only in R2 (`object_key`); the column is nullable (0009).
    media_url: str | None
    width: int | None
    height: int | None
    aspect_ratio: str | None
    media_type: str = "image"
    position: int = 0
    params: Mapping[str, object] | None = None
    object_key: str | None = None


@dataclass(frozen=True)
class DraftDetail:
    """A draft plus its variants and image (or None) — what the UI polls for."""

    id: UUID
    brand_id: UUID
    brief_id: UUID
    status: str
    failure_reason: str | None
    selected_variant_id: UUID | None
    voice_profile_version: int | None
    pipeline_version: str
    requires_ai_disclosure: bool
    approved_by: UUID | None
    approved_at: datetime | None
    created_at: datetime
    variants: tuple[VariantRecord, ...]
    image: ImageRecord | None
    #: Every media item in order — the flyer, the carousel's slides or the video (0026).
    media: tuple[ImageRecord, ...] = ()
    #: The brief's `ContentKind` value.
    kind: str = "static_flyer"
    #: m-24820837: the reel this replica was made from (the brief's JSONB `source_reel`);
    #: None for every other piece. The detail screen names the reel from it.
    source_reel: Mapping[str, object] | None = None
    # the POST fields (0027, QUA-109)
    title: str = ""
    category: str | None = None
    reuse_type: str | None = None
    preview_key: str | None = None
    revision: int = 1
    approved_revision: int | None = None
    failure_detail: str | None = None
    #: m-24852154: still `drafting` because its video waits in the vendor's queue past
    #: the usual time — the screen says so (it will land in Por aprobar on its own).
    waiting_vendor: bool = False
    #: m-25419940: still `drafting` while a paid video that could not be brought is
    #: recovered by itself
    recovering: bool = False
    #: m-25419940: failed because that video never came, and its creation is back
    preview_refunded: bool = False
    #: still `drafting`, and Claude designs it freely (`free_run`): it takes about three minutes
    long_design: bool = False
    #: m-24828906: every version of this draft, ordered by revision (the version
    #: selector), and the one the screen shows (the rest can be reactivated without
    #: paying another generation).
    versions: tuple[VersionSummary, ...] = ()
    active_version_id: UUID | None = None
    viewed_version_id: UUID | None = None
    is_version_preview: bool = False
    can_restore_version: bool = False
    #: m-25419928: what «Intentar de nuevo» did (`final_retries.RetryOutcome`); only on the
    #: answer of `retry_final`. None: no video of it waits for a final.
    final_retry: str | None = None
    #: m-24820842: a FAILED gallery's slides already made and kept — «Crear las que
    #: faltan» makes only the rest. 0 for every other draft.
    kept_slides: int = 0
    #: m-24820842: with `kept_slides`, the gallery's generated slides in all — the UI
    #: shows «Crear la que falta» / «Crear las que faltan» from `gallery_slides -
    #: kept_slides` instead of parsing the failure text. 0 for every other draft.
    gallery_slides: int = 0
    #: it already went out, by the calendar or «Publicar ahora»; only asked when `notes` would
    #: say something
    published: bool = False

    @property
    def warnings(self) -> tuple[DraftWarning, ...]:
        """What the composition of the current media had to leave out (ticket 24803289)
        — kept in `image_assets.params`, so a regeneration that replaces the media
        replaces them too. Each one once, in order."""
        seen: dict[tuple[str, str], DraftWarning] = {}
        has_style = styled(self.media)
        for item in self.media:
            raw = (item.params or {}).get(COMPOSITION_WARNINGS_PARAM) or ()
            for entry in raw if isinstance(raw, (list, tuple)) else ():
                if not isinstance(entry, Mapping):
                    continue
                warning = DraftWarning(
                    code=str(entry.get("code") or ""), detail=str(entry.get("detail") or "")
                )
                if warning.code and not (has_style and warning.code in _KIT_LOOK_WARNINGS):
                    seen.setdefault((warning.code, warning.detail), warning)
        # m-25192166: made without the brand's style
        if notice := style_notice(self.media, self._caption):
            seen.setdefault(notice, DraftWarning(*notice))
        elif notice := free_design_notice(self.media):  # one is enough: both offer the same
            seen.setdefault(notice, DraftWarning(*notice))
        return tuple(seen.values())

    @property
    def notes(self) -> tuple[str, ...]:
        """What its images and its text do not say (m-25192166): the product's warning and then
        what the owner typed, each in its own box after the warnings. Before them, while the
        piece waits for a decision, what Claude left to confirm in a free design. None once it is
        published."""
        if self.published or self.status == PUBLISHED:
            return ()
        # an older version that is only being looked at waits for no decision
        waits = self.status == GENERATED and not self.is_version_preview
        return (
            *(free_design_notes(self.media) if waits else ()),
            *menu_notices(self.media),
            *left_out_notices(self.media, self._caption),
        )

    @property
    def _caption(self) -> tuple[str, ...]:
        """The text of the publication, as the chosen variant has it now."""
        variants = self.variants or ()
        chosen = next(
            (v for v in variants if v.id == self.selected_variant_id),
            variants[0] if variants else None,
        )
        copy = chosen and (chosen.edited_copy or chosen.copy)
        return caption_texts(copy)


@dataclass(frozen=True)
class DraftWarning:
    """One composition warning as the review screens show it: `code` to key on
    (`media.PRICE_NOT_PRINTED`), `detail` in the operator's Spanish."""

    code: str
    detail: str


def with_composition_warnings(
    media: tuple[MediaWrite, ...], warnings: Sequence[MediaWarning]
) -> tuple[MediaWrite, ...]:
    """`media` with the generation's composition warnings on its first item (the
    piece's cover — what lists and the gallery preview), so they are written with the
    media, in the same transaction, and live exactly as long as it. No media, nothing
    to attach to: a piece that was not made has nothing to warn about."""
    if not warnings or not media:
        return media
    first = min(media, key=lambda item: item.position)
    entries = [{"code": w.code, "detail": w.detail, "fields": dict(w.fields)} for w in warnings]
    return tuple(
        replace(item, params={**item.params, COMPOSITION_WARNINGS_PARAM: entries})
        if item is first
        else item
        for item in media
    )


@dataclass(frozen=True)
class VariantWrite:
    ordinal: int
    copy: Mapping[str, object]
    fidelity: Mapping[str, object]
    model_id: str
    model_revision: str | None


@dataclass(frozen=True)
class NewDraftInputs:
    """What `ContentService.new_draft_inputs` hands back: the stamped brief, the voice
    profile and pipeline versions the draft is born with, and its price (None without a
    monthly quota)."""

    brief: ContentBrief
    voice_version: int
    pipeline_version: str
    price: Any


@dataclass(frozen=True)
class UsageWrite:
    """One ``creative_usage_events`` row: cost provenance for one vendor call."""

    provider: str
    model_id: str
    unit: str
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_creation_tokens: int
    cost_usd: Decimal
    paid_by: str
    pricing_table_version: str
    #: Pieces or seconds for a per-piece / per-second vendor (0 for token-priced calls).
    pieces: int = 0
    #: m-25112161: the vendor's id of the task this row paid for (Seedance, OmniHuman).
    #: Set → the row is written once per `(tenant, task)` and a repeat adds no spend.
    vendor_task_id: str | None = None


@dataclass(frozen=True)
class BudgetState:
    remaining_usd: Decimal
    hard_stop: bool


#: No ``creative_engine_config`` row yet → effectively unlimited, soft. The conservative
#: default cap D4 demands is seeded WITH the config row; its absence must not brick
#: generation for a brand provisioned before the config UI existed.
_UNLIMITED_BUDGET = BudgetState(remaining_usd=Decimal("1000000000"), hard_stop=False)

#: How many times one run tries to save a failure with its refund before leaving it for the
#: next pass (or the reaper).
_SETTLE_TRIES = 3

# ---------------------------------------------------------------------------
# Collaborator seams


class BrandService(Protocol):
    """What ContentService needs from the brand-kit side (design §4.4's
    ``BrandKitService``): the kit as the pure ``qualify_creative`` schema, or ``None``
    when the brand has no usable kit — which IS the readiness signal."""

    def kit(self, *, tenant_id: UUID, brand_id: UUID) -> BrandKit | None: ...


class BrandContextReader(Protocol):
    """The business context the Brand Kit saved beyond the kit (§ 2026-10-01): rubro,
    location, hashtags, the account, the brandboard's elements, referentes and
    competitors — `None` when there is nothing."""

    def context(self, *, tenant_id: UUID, brand_id: UUID) -> BrandContext | None: ...


class ApprovalGuard(Protocol):
    """A check the copy about to be approved must pass (ticket 24803289: the variations
    sets' catalog price). Raises `ApprovalBlocked`; a draft the guard knows nothing
    about passes."""

    def check(self, *, tenant_id: UUID, draft_id: UUID, copy: Mapping[str, object]) -> None: ...


class VoiceService(Protocol):
    """The voice side (design §4.4's ``VoiceProfileService.active``)."""

    def active(self, *, tenant_id: UUID, brand_id: UUID) -> BrandVoiceProfile | None: ...


#: How many of the brand's latest variants the prompt is told not to echo
#: (§ request 2026-10-08) — about 250 input tokens, ~USD 0.001 a call.
RECENT_OPENINGS = 8


def _openings(copies: object) -> tuple[str, ...]:
    """Each copy's hook and CTA, in order, blanks and repeats dropped."""
    seen: dict[str, None] = {}
    for copy in copies:  # type: ignore[attr-defined]
        if not isinstance(copy, Mapping):
            continue
        for field in ("hook", "cta"):
            line = str(copy.get(field) or "").strip()
            if line:
                seen.setdefault(line, None)
    return tuple(seen)


@dataclass(frozen=True)
class DraftBundle:
    """Everything `DraftDetail` is made of for one draft, read in a batch."""

    record: DraftRecord
    variants: tuple[VariantRecord, ...]
    image: ImageRecord | None
    media: tuple[ImageRecord, ...]
    kind: str | None
    #: m-24820837: the reel a replica was made from (the brief's JSONB `source_reel`);
    #: None for every other piece, and for the list read, which does not need it.
    source_reel: Mapping[str, object] | None = None
    #: m-24828906: every version of this draft (ordered by revision) and the one the
    #: screen shows. Empty for drafts created before 0098 backfill touched them.
    versions: tuple[VersionSummary, ...] = ()
    active_version_id: UUID | None = None


@dataclass(frozen=True)
class FailedAttempt:
    """m-24820842: what a failed generation of a gallery left on its `failed` version —
    the copy it was made from and the paid slides it finished (provider, model, prompt
    and cost provenance in their `params`), ready to be reused by the next attempt."""

    revision: int
    variants: tuple[VariantWrite, ...]
    slides: tuple[MediaWrite, ...]

    @property
    def copy_passed(self) -> bool:
        return any(v.fidelity.get("passed") for v in self.variants)

    @property
    def prompt_compiler_version(self) -> int | None:
        """The prompt compiler the kept slides were made with (their provenance), None
        for slides kept before it was recorded."""
        versions = {
            int(value)
            for slide in self.slides
            if isinstance(value := slide.params.get("prompt_compiler_version"), int)
        }
        return max(versions) if versions else None


def _with_compiler(
    prepare: Callable[[ContentBrief, BrandKit], ContentBrief], version: int
) -> Callable[[ContentBrief, BrandKit], ContentBrief]:
    """`prepare_new_brief`, but stamping `version` instead of today's prompt compiler."""

    def prepare_at(brief: ContentBrief, kit: BrandKit) -> ContentBrief:
        prepared = prepare(brief, kit)
        return prepared.model_copy(
            update={"media": prepared.media.model_copy(update={"prompt_compiler_version": version})}
        )

    return prepare_at


@dataclass(frozen=True)
class GalleryResume:
    """m-24820842 (review #2, #6): the stamp «Crear las que faltan» puts on the revision it
    creates — which failed version's copy and slides that revision reuses, and the prompt
    compiler the gallery was made with (founder, 2026-11-03: the missing slides are
    compiled exactly like the kept ones). No other revision reuses a failed attempt."""

    kept_revision: int
    prompt_compiler_version: int | None = None


class ContentRepository(Protocol):
    """Persistence seam, same pattern as ``PublishAttemptRepository``: the service holds
    the FSM and the money math; the repository holds the transactions. Pure tests
    substitute an in-memory implementation; ``PostgresContentRepository`` is the real
    one, built entirely on ``tenant_session``."""

    def insert_brief_and_draft(
        self,
        *,
        tenant_id: UUID,
        user_id: UUID,
        brief: ContentBrief,
        voice_profile_version: int,
        pipeline_version: str,
        request_key: UUID | None = None,
    ) -> UUID: ...

    def draft_id_for_request(self, *, tenant_id: UUID, request_key: UUID) -> UUID | None: ...

    def draft_for_try(
        self, *, tenant_id: UUID, brand_id: UUID, try_key: UUID
    ) -> DraftRecord | None: ...

    def live_tries(
        self, *, tenant_id: UUID, brand_id: UUID, since: datetime
    ) -> tuple[tuple[DraftRecord, ContentBrief], ...]: ...

    def lock_tries(
        self, *, tenant_id: UUID, brand_id: UUID, ids: Sequence[UUID], since: datetime
    ) -> frozenset[UUID]: ...

    def adopt_tries(
        self, *, tenant_id: UUID, clip_id: UUID, places: Sequence[tuple[UUID, int]]
    ) -> frozenset[UUID]: ...

    def get_draft(self, *, tenant_id: UUID, draft_id: UUID) -> DraftRecord | None: ...

    def get_brief(self, *, tenant_id: UUID, brief_id: UUID) -> ContentBrief | None: ...

    def budget_state(self, *, tenant_id: UUID, brand_id: UUID) -> BudgetState | None: ...

    def recent_openings(
        self, *, tenant_id: UUID, brand_id: UUID, limit: int = RECENT_OPENINGS
    ) -> tuple[str, ...]: ...

    def finish_generation(
        self,
        *,
        tenant_id: UUID,
        draft_id: UUID,
        brand_id: UUID,
        new_status: str,
        failure_reason: str | None,
        variants: tuple[VariantWrite, ...],
        usage: tuple[UsageWrite, ...],
        spent_usd: Decimal,
        media: tuple[MediaWrite, ...] = (),
        failure_detail: str | None = None,
        template_run: TemplateRunWrite | None = None,
        requires_ai_disclosure: bool | None = None,
    ) -> None: ...

    def update_status(
        self,
        *,
        tenant_id: UUID,
        draft_id: UUID,
        new_status: str,
        failure_reason: str | None,
    ) -> None: ...

    def bump_revision(
        self, *, tenant_id: UUID, draft_id: UUID, pipeline_version: str | None = None
    ) -> int: ...

    def restore_brief(
        self, *, tenant_id: UUID, draft_id: UUID, revision: int, brief_id: UUID, note: str
    ) -> bool:
        """m-25388633: after `revision` kept the previous version, give the draft back
        `brief_id`, the brief it had just before, with `note` for its owner. False (nothing
        written) when the draft moved past `revision`, that revision did come out or the
        brief is not this business's. Optional: read through `getattr`."""
        ...

    def update_post(
        self,
        *,
        tenant_id: UUID,
        draft_id: UUID,
        title: str | None,
        category: str | None,
        reuse_type: str | None,
    ) -> None: ...

    def set_approved(
        self,
        *,
        tenant_id: UUID,
        draft_id: UUID,
        new_status: str,
        variant_id: UUID,
        user_id: UUID,
        approved_at: datetime,
    ) -> None: ...

    def list_drafts(
        self,
        *,
        tenant_id: UUID,
        brand_id: UUID,
        status: str | None,
        limit: int,
        offset: int,
    ) -> tuple[DraftRecord, ...]: ...

    def variants_for(self, *, tenant_id: UUID, draft_id: UUID) -> tuple[VariantRecord, ...]: ...

    def image_for(self, *, tenant_id: UUID, draft_id: UUID) -> ImageRecord | None: ...

    def media_for(self, *, tenant_id: UUID, draft_id: UUID) -> tuple[ImageRecord, ...]: ...

    def draft_videos_for(self, *, tenant_id: UUID, draft_id: UUID) -> tuple[ImageRecord, ...]:
        """Only the videos of the draft made as a Seedance draft (`params ? 'draft'`,
        m-24820142), in order — what approving and finishing read, without every
        other media row."""
        ...

    def unplayed_parts(
        self, *, tenant_id: UUID, clip_id: UUID, brief_id: UUID, version_id: UUID | None
    ) -> frozenset[UUID]:
        """m-25389196: the Clip's AI parts it does not play (`pieces.unplayed_parts_sql`),
        with `brief_id` as its recipe and the video of `version_id` (None: the active one).
        Optional, read through `getattr`: without it no part is left out."""
        ...

    def failed_attempt(
        self, *, tenant_id: UUID, draft_id: UUID, revision: int
    ) -> FailedAttempt | None:
        """m-24820842: the latest version of the draft at or below `revision`, when it
        is a `failed` one — its copy and its paid gallery slides; None otherwise.
        Optional: the service reads it through `getattr` (test doubles may lack it)."""
        ...

    def stamp_gallery_resume(
        self, *, tenant_id: UUID, draft_id: UUID, revision: int, resume: GalleryResume
    ) -> None:
        """m-24820842: mark `revision` as the «Crear las que faltan» of `resume`. Once per
        revision (a second stamp is ignored). Optional, like `failed_attempt`."""
        ...

    def gallery_resume(
        self, *, tenant_id: UUID, draft_id: UUID, revision: int
    ) -> GalleryResume | None:
        """The stamp of exactly `revision`, None for any other revision."""
        ...

    def brief_kind(self, *, tenant_id: UUID, brief_id: UUID) -> str | None: ...

    def brief_source_reel(
        self, *, tenant_id: UUID, brief_id: UUID
    ) -> Mapping[str, object] | None: ...

    def details_for(
        self, *, tenant_id: UUID, draft_ids: Sequence[UUID]
    ) -> dict[UUID, DraftBundle]: ...

    def get_variant(self, *, tenant_id: UUID, variant_id: UUID) -> VariantRecord | None: ...

    def set_edited_copy(
        self, *, tenant_id: UUID, variant_id: UUID, edited_copy: Mapping[str, object]
    ) -> None: ...

    def set_video_draft(
        self, *, tenant_id: UUID, asset_id: UUID, changes: Mapping[str, object]
    ) -> None:
        """Merge `changes` into one video's draft block (m-24820142), under the row's
        lock: only the keys given are written, every other key keeps what the row holds
        NOW (a newer order's `status`/`attempt` written meanwhile is never lost)."""
        ...

    def claim_final(
        self, *, tenant_id: UUID, asset_id: UUID, attempt: str | None, claim: str
    ) -> bool:
        """Atomically take one ordered final for the run making it (m-24820142): only
        while the video is still `rendering` for `attempt` (the order this run read) and
        no run claimed it yet. Stamps `claim` and restarts its `rendering_at`."""
        ...

    def fail_final(self, *, tenant_id: UUID, asset_id: UUID, claim: str, error: str) -> None:
        """Mark a claimed final failed with why — only while `claim` still holds it."""
        ...

    def settle_final(
        self,
        *,
        tenant_id: UUID,
        draft_id: UUID,
        brand_id: UUID,
        asset_id: UUID,
        media: MediaWrite | None,
        error: str | None,
        usage: tuple[UsageWrite, ...],
        spent_usd: Decimal,
        claim: str | None = None,
        draft_changes: Mapping[str, object] | None = None,
        held_usage: tuple[UsageWrite, ...] = (),
        final_task_id: str | None = None,
        raw_usage: tuple[UsageWrite, ...] = (),
    ) -> None:
        """m-25111780: `raw_usage` is what THIS pass paid for the raw 1080p
        `final_task_id` (apart from `usage`, always recorded),
        `held_usage` what an earlier pass paid for it. `held_usage` is recorded only
        while the stored draft block still marks the task due (`FINAL_USAGE_DUE` ==
        `final_task_id`); `raw_usage` is dropped when the block names that task in its
        `raw_final` with no mark (another pass recorded it). The mark is cleared in the
        same transaction that records that task's spend. m-25112161: a row naming a
        vendor task adds a row and spend only the first time for its `(tenant, task)`;
        a `held_usage` row of another task than `final_task_id` is recorded on that key."""
        ...


# ---------------------------------------------------------------------------
# Postgres repository


def _draft_record(row: orm.ContentDraft) -> DraftRecord:
    return DraftRecord(
        id=row.id,
        brand_id=row.brand_id,
        brief_id=row.brief_id,
        status=row.status,
        failure_reason=row.failure_reason,
        selected_variant_id=row.selected_variant_id,
        voice_profile_version=row.voice_profile_version,
        pipeline_version=row.pipeline_version,
        requires_ai_disclosure=row.requires_ai_disclosure,
        approved_by=row.approved_by,
        approved_at=row.approved_at,
        created_at=row.created_at,
        title=row.title,
        category=row.category,
        reuse_type=row.reuse_type,
        preview_key=row.preview_key,
        revision=row.revision,
        approved_revision=row.approved_revision,
        failure_detail=row.failure_detail,
        active_version_id=row.active_version_id,
        parent_draft_id=row.parent_draft_id,
        part_index=row.part_index,
        try_key=row.try_key,
    )


def _with_server_effects_version(brief: ContentBrief) -> ContentBrief:
    """EF-02: `effects_pipeline_version` is the server's (like `prompt_compiler_version`):
    whatever a caller sent, a new execution gets the server's — EF-06's (1) for a `local`
    recipe with stretches, which `video_pipeline.local` makes; 0 for anything else."""
    version = effects_version_for(brief)
    if brief.media.effects_pipeline_version == version:
        return brief
    media = brief.media.model_copy(update={"effects_pipeline_version": version})
    return brief.model_copy(update={"media": media})


def refuse_local_without_queue(brief: ContentBrief) -> None:
    """EF-06: a `local` video is made only in the creative worker — with the dispatcher
    `inline` (Reflex request threads) it is refused before any row, charge or decode,
    like a video by parts (VE-08, `parts.PartsUnavailable`): `local_unavailable`. EF-14:
    so is a Clip made by Seedance with texts or layers to compose — the compose decodes
    and encodes, which never runs in a Reflex thread."""
    if not (is_local_recipe(brief) or composes_over_seedance(brief)):
        return
    try:
        on = queue_enabled()
    except ValueError:  # a malformed switch: fail closed
        on = False
    if not on:
        raise RecipeRefused((RecipeProblem(code="local_unavailable", part=None, field="mode"),))


def check_part_link(
    brief: ContentBrief,
    parent_draft_id: UUID | None,
    part_index: int | None,
    try_key: UUID | None = None,
) -> None:
    """VE-08 (criterion 6): a child's brief names its part (`media.part`) exactly when the
    draft has a parent, and the part's index is the draft's `part_index` — a part never
    exists loose, and a loose piece never carries a part.

    m-25112920: an avatar block of a Clip (`media.clip_avatar_block`, an avatar kind) is
    the other child: always under its Clip, in a slot (`part_index`), never with a part —
    and a block is never created loose.

    m-25205601 «Probar esta parte»: an AI part tried before its Clip exists is the one
    part that lives loose — no parent, no `part_index`, a `try_key` (and only then)."""
    part = brief.media.part
    if brief.kind is ContentKind.CHARACTER_SCENE:
        # m-25128784 (ADR 50 §12.2): a character's scene lives under its Clip, in a slot
        if part is not None:
            raise ValueError("a character scene of a Clip is a scene, never a part")
        if parent_draft_id is None or part_index is None:
            raise ValueError("a character scene of a Clip lives under its Clip, in a slot")
        return
    if brief.media.clip_avatar_block:
        if part is not None or not brief.kind.is_video:
            raise ValueError("an avatar block of a Clip is an avatar, never a part")
        if parent_draft_id is None or part_index is None:
            raise ValueError("an avatar block of a Clip lives under its Clip, in a slot")
        return
    if try_key is not None:
        if part is None or parent_draft_id is not None or part_index is not None:
            raise ValueError("a try is a loose part: a part with no parent and no place")
        return
    if (part is None) != (parent_draft_id is None) or (parent_draft_id is None) != (
        part_index is None
    ):
        raise ValueError("a part of a video by parts has its parent, and only a part has one")
    if part is not None and part.index != part_index:
        raise ValueError("a part's place in the plan is its draft's part_index")


def brief_from_row(row: orm.ContentBrief) -> ContentBrief:
    """A stored `content_briefs` row as the brief it was written from."""
    return ContentBrief.model_validate(
        {
            "brand_id": row.brand_id,
            "objective": row.objective,
            "content_type": row.content_type,
            "topic": row.topic,
            "product_ref": row.product_ref,
            "platform": row.platform,
            "format": row.format,
            "intent": row.intent,
            "image_route": row.image_route,
            "source_media_key": row.source_media_key,
            "video_plan": row.video_plan,
            "constraints": row.constraints or {},
            "variants_requested": row.variants_requested,
            "kind": row.kind,
            "media": row.media or {},
            # 0166: the angle's awareness level; NULL on every brief written before it
            "awareness_level": getattr(row, "awareness_level", None),
        },
        context={"preserve_stored_logo_mode": True},
    )


def _brief_row(tenant_id: UUID, user_id: UUID, brief: ContentBrief) -> orm.ContentBrief:
    """A `content_briefs` row for `brief` (a new draft's, or a part's new version's)."""
    return orm.ContentBrief(
        tenant_id=tenant_id,
        brand_id=brief.brand_id,
        objective=brief.objective.value,
        topic=brief.topic,
        product_ref=brief.product_ref,
        platform=brief.platform.value,
        format=brief.format.value,
        intent=brief.intent.value,
        content_type=brief.content_type.value,
        image_route=brief.image_route.value,
        source_media_key=brief.source_media_key,
        video_plan=(brief.video_plan.model_dump(mode="json") if brief.video_plan else None),
        variants_requested=brief.variants_requested,
        constraints=brief.constraints.model_dump(mode="json"),
        kind=brief.kind.value,
        media=brief.media.model_dump(mode="json"),
        awareness_level=brief.awareness_level.value if brief.awareness_level else None,
        created_by=user_id,
    )


def _variant_record(row: orm.CopyVariant) -> VariantRecord:
    return VariantRecord(
        id=row.id,
        draft_id=row.draft_id,
        ordinal=row.ordinal,
        copy=row.copy,
        edited_copy=row.edited_copy,
        fidelity=row.fidelity,
        model_id=row.model_id,
        model_revision=row.model_revision,
    )


#: The order of a draft's media, and so its cover (the first): by slide position, then
#: the earliest, then the id. Every slide of a generation is written in one transaction
#: (their `created_at` tie), so the id is what makes the single and the batch read agree
#: (m-25017278, PR #651 CI).
_MEDIA_ORDER = (orm.ImageAsset.position, orm.ImageAsset.created_at, orm.ImageAsset.id)


def _image_record(row: orm.ImageAsset) -> ImageRecord:
    return ImageRecord(
        id=row.id,
        media_url=row.media_url,
        width=row.width,
        height=row.height,
        aspect_ratio=row.aspect_ratio,
        media_type=row.media_type,
        position=row.position,
        params=row.params,
        object_key=row.object_key,
    )


def _detail(bundle: DraftBundle) -> DraftDetail:
    """The read model of one draft — the single place `get_draft` and `get_drafts`
    build it from what the repository returned."""
    record = bundle.record
    return DraftDetail(
        id=record.id,
        brand_id=record.brand_id,
        brief_id=record.brief_id,
        status=record.status,
        failure_reason=record.failure_reason,
        selected_variant_id=record.selected_variant_id,
        voice_profile_version=record.voice_profile_version,
        pipeline_version=record.pipeline_version,
        requires_ai_disclosure=record.requires_ai_disclosure,
        approved_by=record.approved_by,
        approved_at=record.approved_at,
        created_at=record.created_at,
        variants=bundle.variants,
        image=bundle.image,
        media=bundle.media,
        kind=bundle.kind or ContentKind.STATIC_FLYER.value,
        source_reel=bundle.source_reel,
        title=record.title,
        category=record.category,
        reuse_type=record.reuse_type,
        preview_key=record.preview_key,
        revision=record.revision,
        approved_revision=record.approved_revision,
        failure_detail=record.failure_detail,
        versions=bundle.versions,
        active_version_id=record.active_version_id,
        viewed_version_id=record.active_version_id,
    )


@dataclass(frozen=True)
class _VideoRow:
    """One `creation_charges` row, as an approval reads it."""

    status: str
    videos: int
    given_back: frozenset[UUID]
    video_seconds: int = 0
    reason: str | None = None

    def pays(self, asset_id: UUID) -> bool:
        return self.status == CHARGED and self.videos > 0 and asset_id not in self.given_back

    @property
    def owed_again(self) -> bool:
        """m-25434896: given back because the video could not be completed."""
        return owed_again(self.status, self.videos, len(self.given_back), self.reason)


def _withdrawn(assets: Iterable[ImageRecord]) -> bool:
    """m-25460119: an approved part whose unsent final was taken back waits as before its
    approval: it is ordered again as the first time, with the next attempt."""
    return all((draft_state(a.params) or {}).get("status") == DRAFT_READY for a in assets)


def _refuse_unsendable(assets: Iterable[ImageRecord]) -> None:
    """As «Reintentar» (`retry_final`): a final cancelled, or whose submission nobody knows
    the end of, is never sent again."""
    for asset in assets:
        block = draft_state(asset.params) or {}
        if block.get("failure_reason") == "cancelled":
            raise InvalidTransition(CANCELLED_TEXT)
        if uncertain_error(block.get("failure_reason")) or uncertain_error(block.get("error")):
            raise InvalidTransition(UNCERTAIN_VIDEO_TEXT)


class PostgresContentRepository:
    """The real repository. Every method is one ``tenant_session`` transaction; RLS is
    the isolation, the explicit ``tenant_id`` argument is the identity discipline."""

    def insert_brief_and_draft(
        self,
        *,
        tenant_id: UUID,
        user_id: UUID,
        brief: ContentBrief,
        voice_profile_version: int,
        pipeline_version: str,
        request_key: UUID | None = None,
        draft_id: UUID | None = None,
        parent_draft_id: UUID | None = None,
        part_index: int | None = None,
        try_key: UUID | None = None,
    ) -> UUID:
        """`draft_id`, `parent_draft_id` and `part_index` (VE-08): a part of a video by
        parts is born with an id chosen by `parts.create_parts`, under its parent.
        `try_key` (m-25205601): a loose AI part tried before its Clip exists."""
        try:
            return self._insert_brief_and_draft(
                tenant_id=tenant_id,
                user_id=user_id,
                brief=brief,
                voice_profile_version=voice_profile_version,
                pipeline_version=pipeline_version,
                request_key=request_key,
                draft_id=draft_id,
                parent_draft_id=parent_draft_id,
                part_index=part_index,
                try_key=try_key,
            )
        except IntegrityError:
            # the whole transaction (brief + draft) rolled back; if the key is why, the
            # winner's draft is the answer
            if request_key is None:
                raise
            existing = self.draft_id_for_request(tenant_id=tenant_id, request_key=request_key)
            if existing is None:
                raise
            raise DuplicateDraftRequest(existing) from None

    def draft_id_for_request(self, *, tenant_id: UUID, request_key: UUID) -> UUID | None:
        with tenant_session(tenant_id) as session:
            return session.scalar(
                select(orm.ContentDraft.id).where(orm.ContentDraft.request_key == request_key)
            )

    def draft_for_try(
        self, *, tenant_id: UUID, brand_id: UUID, try_key: UUID
    ) -> DraftRecord | None:
        """m-25205601: the brand's «Probar esta parte» draft made with `try_key`, if any."""
        with tenant_session(tenant_id) as session:
            row = session.scalar(
                select(orm.ContentDraft).where(
                    orm.ContentDraft.try_key == try_key, orm.ContentDraft.brand_id == brand_id
                )
            )
            return _draft_record(row) if row is not None else None

    def live_tries(
        self, *, tenant_id: UUID, brand_id: UUID, since: datetime
    ) -> tuple[tuple[DraftRecord, ContentBrief], ...]:
        """m-25205601: the brand's tries still worth reusing — made (or being made) since
        `since`, with their files — newest first, each with the brief it was made from."""
        with tenant_session(tenant_id) as session:
            rows = session.execute(
                select(orm.ContentDraft, orm.ContentBrief)
                .join(orm.ContentBrief, orm.ContentBrief.id == orm.ContentDraft.brief_id)
                .where(
                    orm.ContentDraft.brand_id == brand_id,
                    orm.ContentDraft.try_key.is_not(None),
                    orm.ContentDraft.parent_draft_id.is_(None),
                    orm.ContentDraft.status.in_((DRAFTING, GENERATED)),
                    orm.ContentDraft.created_at >= since,
                    orm.ContentDraft.media_purged_at.is_(None),
                    orm.ContentDraft.part_removed_at.is_(None),
                )
                .order_by(orm.ContentDraft.created_at.desc(), orm.ContentDraft.id)
            ).all()
            return tuple((_draft_record(d), brief_from_row(b)) for d, b in rows)

    def lock_tries(
        self, *, tenant_id: UUID, brand_id: UUID, ids: Sequence[UUID], since: datetime
    ) -> frozenset[UUID]:
        """m-25205601 (D10): lock `FOR UPDATE` ONLY the chosen tries (`ids`), checking again
        under the lock that each is still live — loose, `drafting` or `generated`, made since
        `since`, files kept. The ids that are returned are the ones that may be adopted; the
        worker finishing or failing one of them waits for this transaction."""
        if not ids:
            return frozenset()
        with tenant_session(tenant_id) as session:
            found = session.scalars(
                select(orm.ContentDraft.id)
                .where(
                    orm.ContentDraft.id.in_(list(ids)),
                    orm.ContentDraft.brand_id == brand_id,
                    orm.ContentDraft.try_key.is_not(None),
                    orm.ContentDraft.parent_draft_id.is_(None),
                    orm.ContentDraft.status.in_((DRAFTING, GENERATED)),
                    orm.ContentDraft.created_at >= since,
                    orm.ContentDraft.media_purged_at.is_(None),
                    orm.ContentDraft.part_removed_at.is_(None),
                )
                .with_for_update()
            ).all()
            return frozenset(found)

    def adopt_tries(
        self, *, tenant_id: UUID, clip_id: UUID, places: Sequence[tuple[UUID, int]]
    ) -> frozenset[UUID]:
        """m-25205601 (D10): ONE statement that makes every try of `places` — `(draft id,
        place)` — a part of the Clip, in its place: `parent_draft_id` and `part_index`
        written together (the CHECK of 0119). Only a try still loose (no parent, a
        `try_key`) turns; the ids that did are returned, so a caller finding fewer than it
        asked rolls everything back."""
        if not places:
            return frozenset()
        values = ", ".join(f"(CAST(:d{n} AS uuid), :s{n})" for n in range(len(places)))
        params: dict[str, Any] = {"c": clip_id}
        for n, (draft_id, slot) in enumerate(places):
            params[f"d{n}"], params[f"s{n}"] = draft_id, slot
        with tenant_session(tenant_id) as session:
            rows = session.execute(
                text(f"""
                UPDATE content_drafts d SET parent_draft_id = :c, part_index = v.slot,
                    updated_at = now()
                FROM (VALUES {values}) AS v(id, slot)
                WHERE d.id = v.id AND d.parent_draft_id IS NULL AND d.try_key IS NOT NULL
                RETURNING d.id
            """),  # noqa: S608 — only generated `(:dN, :sN)` placeholders are interpolated
                params,
            ).all()
            return frozenset(row.id for row in rows)

    def _insert_brief_and_draft(
        self,
        *,
        tenant_id: UUID,
        user_id: UUID,
        brief: ContentBrief,
        voice_profile_version: int,
        pipeline_version: str,
        request_key: UUID | None,
        draft_id: UUID | None = None,
        parent_draft_id: UUID | None = None,
        part_index: int | None = None,
        try_key: UUID | None = None,
    ) -> UUID:
        check_part_link(brief, parent_draft_id, part_index, try_key)
        with tenant_session(tenant_id) as session:
            brief_row = _brief_row(tenant_id, user_id, brief)
            session.add(brief_row)
            session.flush()
            draft_row = orm.ContentDraft(
                **({"id": draft_id} if draft_id is not None else {}),
                tenant_id=tenant_id,
                brand_id=brief.brand_id,
                brief_id=brief_row.id,
                parent_draft_id=parent_draft_id,
                part_index=part_index,
                try_key=try_key,
                status=DRAFTING,
                voice_profile_version=voice_profile_version,
                pipeline_version=pipeline_version,
                requires_ai_disclosure=brief.requires_ai_disclosure,
                title=brief.topic[:TITLE_MAX],
                category=default_category(brief.kind, brief.format).value,
                revision=1,
                request_key=request_key,
            )
            session.add(draft_row)
            session.flush()
            return draft_row.id

    def parts_of(self, *, tenant_id: UUID, parent_id: UUID) -> tuple[DraftRecord, ...]:
        """VE-08: the parts (child drafts) of a video by parts, in plan order. Another
        business's parent has none here (RLS). m-24985192: a part its owner removed
        («Quitar parte», `part_removed_at`) is not a part of the video any more — never
        approved, charged, joined or ordered a final — and is left out."""
        with tenant_session(tenant_id) as session:
            rows = session.scalars(
                select(orm.ContentDraft)
                .where(
                    orm.ContentDraft.parent_draft_id == parent_id,
                    orm.ContentDraft.part_removed_at.is_(None),
                )
                .order_by(orm.ContentDraft.part_index)
            ).all()
            return tuple(_draft_record(row) for row in rows)

    def mark_part_removed(self, *, tenant_id: UUID, draft_id: UUID, user_id: UUID) -> bool:
        """m-24985192 «Quitar parte»: mark the part removed (once — True when this call
        marked it). Nothing else changes: its charges, jobs, versions and files stay."""
        with tenant_session(tenant_id) as session:
            marked = session.execute(
                text("""
                UPDATE content_drafts SET part_removed_at = now(), part_removed_by = :u,
                    updated_at = now()
                WHERE id = :d AND parent_draft_id IS NOT NULL AND part_removed_at IS NULL
                RETURNING id
            """),
                {"d": draft_id, "u": user_id},
            ).first()
            return marked is not None

    def removed_part_indexes(self, *, tenant_id: UUID, parent_id: UUID) -> frozenset[int]:
        """m-24985192: the places in the plan of the parts the owner removed."""
        with tenant_session(tenant_id) as session:
            found = session.scalars(
                select(orm.ContentDraft.part_index).where(
                    orm.ContentDraft.parent_draft_id == parent_id,
                    orm.ContentDraft.part_removed_at.is_not(None),
                )
            ).all()
            return frozenset(int(i) for i in found if i is not None)

    def replace_brief(
        self, *, tenant_id: UUID, draft_id: UUID, user_id: UUID, brief: ContentBrief
    ) -> UUID:
        """VE-08 «Crear otra versión» of a part: a NEW brief row becomes the draft's — the
        old one stays, so the versions made from it keep showing it
        (`piece_versions.brief_id`). The part's link is checked as at creation."""
        with tenant_session(tenant_id) as session:
            draft = session.get(orm.ContentDraft, draft_id, with_for_update=True)
            if draft is None:
                raise UnknownDraft(str(draft_id))
            # a try adopted by its Clip keeps its `try_key` but is a part like any other
            loose_try = draft.try_key if draft.parent_draft_id is None else None
            check_part_link(brief, draft.parent_draft_id, draft.part_index, loose_try)
            row = _brief_row(tenant_id, user_id, brief)
            session.add(row)
            session.flush()
            draft.brief_id = row.id
            return row.id

    def parent_texts_regenerated_today(self, *, tenant_id: UUID) -> int:
        """VE-08 (criterion 7): how many times today (the business's own day) a video by
        parts asked Claude for a text — its FIRST text (the parent's creation, revision
        1; Deivid 2026-11-09, m-24921081) and each «Pedir otra versión» (`revision + 1`).
        Each writes ONE `creation_charges` row (0 creations) per (draft, revision),
        refunded or not: the call is made either way, and nothing is counted twice.
        RLS: only this business's rows. (The name predates counting the first text.)"""
        with tenant_session(tenant_id) as session:
            counted = session.scalar(
                text("""
                WITH z AS (
                  SELECT COALESCE(NULLIF(
                    (SELECT timezone FROM tenants WHERE id = :tenant), ''), 'UTC') AS zone
                )
                SELECT count(*) FROM creation_charges c, z
                WHERE c.request_kind = :kind
                  AND c.charged_at
                      >= (date_trunc('day', now() AT TIME ZONE z.zone) AT TIME ZONE z.zone)
                """),
                {"tenant": tenant_id, "kind": ContentKind.SHOT_VIDEO.value},
            )
            return int(counted or 0)

    def local_builds_today(self, *, tenant_id: UUID) -> int:
        """EF-15 (`local_cap`): how many local builds this business started today (its
        own day) — one `creation_charges` row per (draft, revision) with
        `request_kind = 'local_video'`, refunded or not (a failed build spent the CPU
        too). Under a unit of work it first takes this business's transaction lock, so
        two builds asked at once are counted one after the other. RLS: only this
        business's rows."""
        with tenant_session(tenant_id) as session:
            session.execute(
                text("SELECT pg_advisory_xact_lock(hashtext('local_daily_cap'), hashtext(:t))"),
                {"t": str(tenant_id)},
            )
            counted = session.scalar(
                text("""
                WITH z AS (
                  SELECT COALESCE(NULLIF(
                    (SELECT timezone FROM tenants WHERE id = :tenant), ''), 'UTC') AS zone
                )
                SELECT count(*) FROM creation_charges c, z
                WHERE c.request_kind = :kind
                  AND c.charged_at
                      >= (date_trunc('day', now() AT TIME ZONE z.zone) AT TIME ZONE z.zone)
                """),
                {"tenant": tenant_id, "kind": REQUEST_LOCAL_VIDEO},
            )
            return int(counted or 0)

    def get_draft(self, *, tenant_id: UUID, draft_id: UUID) -> DraftRecord | None:
        with tenant_session(tenant_id) as session:
            row = session.get(orm.ContentDraft, draft_id, with_for_update=True)
            if row is not None and row.status == FAILED:
                from qualify_api.creative.versions import snapshot_current

                snapshot_current(session, row)
            return None if row is None else _draft_record(row)

    def versions_for(self, *, tenant_id: UUID, draft_id: UUID) -> tuple[VersionSummary, ...]:
        with tenant_session(tenant_id) as session:
            return tuple(
                VersionSummary(
                    id=row.id,
                    revision=row.revision,
                    created_at=row.created_at,
                    status=row.status,
                    model_id=row.model_id,
                    model_revision=row.model_revision,
                    spent_usd=row.spent_usd,
                    brief_id=row.brief_id,
                )
                for row in session.scalars(
                    select(orm.PieceVersion)
                    .where(orm.PieceVersion.draft_id == draft_id)
                    .order_by(orm.PieceVersion.revision.asc())
                )
            )

    def get_brief(self, *, tenant_id: UUID, brief_id: UUID) -> ContentBrief | None:
        with tenant_session(tenant_id) as session:
            row = session.get(orm.ContentBrief, brief_id)
            return None if row is None else brief_from_row(row)

    def brief_kind(self, *, tenant_id: UUID, brief_id: UUID) -> str | None:
        with tenant_session(tenant_id) as session:
            row = session.get(orm.ContentBrief, brief_id)
            return None if row is None else row.kind

    def brief_source_reel(self, *, tenant_id: UUID, brief_id: UUID) -> Mapping[str, object] | None:
        """m-24820837: the reel a replica was made from, read from the brief's JSONB
        (`media.source_reel`) — the piece keeps its origin even after the discovery card
        and the original reel are gone. None for any other piece."""
        with tenant_session(tenant_id) as session:
            row = session.get(orm.ContentBrief, brief_id)
            if row is None or row.media is None:
                return None
            reel = row.media.get("source_reel")
            return reel if isinstance(reel, dict) else None

    def details_for(self, *, tenant_id: UUID, draft_ids: Sequence[UUID]) -> dict[UUID, DraftBundle]:
        """The drafts of `draft_ids` (those visible in this tenant) with their variants,
        media and brief kind: three statements in one session, whatever the count —
        the same rows `get_draft` + `variants_for` + `image_for` + `media_for` +
        `brief_kind` read one draft at a time."""
        ids = list(dict.fromkeys(draft_ids))
        if not ids:
            return {}
        with tenant_session(tenant_id) as session:
            drafts = session.execute(
                select(orm.ContentDraft, orm.ContentBrief.kind)
                .outerjoin(orm.ContentBrief, orm.ContentBrief.id == orm.ContentDraft.brief_id)
                .where(orm.ContentDraft.id.in_(ids))
            ).all()
            for draft, _kind in drafts:
                if draft.status == FAILED:
                    from qualify_api.creative.versions import snapshot_current

                    snapshot_current(session, draft)
            variants: dict[UUID, list[VariantRecord]] = {}
            for row in session.scalars(
                select(orm.CopyVariant)
                .where(orm.CopyVariant.draft_id.in_(ids), visible_version(orm.CopyVariant))
                .order_by(orm.CopyVariant.draft_id, orm.CopyVariant.ordinal)
            ):
                variants.setdefault(row.draft_id, []).append(_variant_record(row))
            assets: dict[UUID, list[orm.ImageAsset]] = {}
            for row in session.scalars(
                select(orm.ImageAsset)
                .where(orm.ImageAsset.draft_id.in_(ids), visible_version(orm.ImageAsset))
                .order_by(*_MEDIA_ORDER)
            ):
                assets.setdefault(row.draft_id, []).append(row)
            versions: dict[UUID, list[VersionSummary]] = {}
            for row in session.scalars(
                select(orm.PieceVersion)
                .where(orm.PieceVersion.draft_id.in_(ids))
                .order_by(orm.PieceVersion.revision)
            ):
                versions.setdefault(row.draft_id, []).append(
                    VersionSummary(
                        id=row.id,
                        revision=row.revision,
                        created_at=row.created_at,
                        status=row.status,
                        model_id=row.model_id,
                        model_revision=row.model_revision,
                        spent_usd=row.spent_usd,
                        brief_id=row.brief_id,
                    )
                )
            bundles: dict[UUID, DraftBundle] = {}
            for draft, kind in drafts:
                rows = assets.get(draft.id, [])
                # the cover (`image_for`) is the first of `media_for`'s order (`_MEDIA_ORDER`)
                first = rows[0] if rows else None
                bundles[draft.id] = DraftBundle(
                    record=_draft_record(draft),
                    variants=tuple(variants.get(draft.id, ())),
                    image=_image_record(first) if first is not None else None,
                    media=tuple(_image_record(a) for a in rows),
                    kind=kind,
                    versions=tuple(versions.get(draft.id, ())),
                )
            return bundles

    def budget_state(self, *, tenant_id: UUID, brand_id: UUID) -> BudgetState | None:
        with tenant_session(tenant_id) as session:
            row = session.scalar(
                select(orm.CreativeEngineConfig).where(
                    orm.CreativeEngineConfig.brand_id == brand_id
                )
            )
            if row is None:
                return None
            spent = month_spend_usd(
                session, tenant_id=tenant_id, brand_id=brand_id, now=datetime.now(UTC)
            )
            return BudgetState(
                remaining_usd=Decimal(row.monthly_budget_cap_usd) - spent,
                hard_stop=row.hard_stop_on_cap,
            )

    def recent_openings(
        self, *, tenant_id: UUID, brand_id: UUID, limit: int = RECENT_OPENINGS
    ) -> tuple[str, ...]:
        """The hooks and CTAs of the brand's `limit` latest variants (the operator's edit
        over the model's when there is one), newest first, without repeats."""
        with tenant_session(tenant_id) as session:
            rows = session.execute(
                select(orm.CopyVariant.copy, orm.CopyVariant.edited_copy)
                .join(orm.ContentDraft, orm.ContentDraft.id == orm.CopyVariant.draft_id)
                .where(
                    orm.ContentDraft.brand_id == brand_id,
                    # VE-08: a part carries a copy of its parent's text — not another one
                    orm_top_level_piece(orm.ContentDraft),
                    # m-25388633: a text copied from another variant is not another one,
                    # until its owner edits it
                    orm.CopyVariant.fidelity["inherited_from"].astext.is_(None)
                    | orm.CopyVariant.edited_copy.is_not(None),
                )
                .order_by(orm.CopyVariant.created_at.desc())
                .limit(limit)
            ).all()
        return _openings(edited or copy for copy, edited in rows)

    @pipeline_assembly
    def finish_generation(
        self,
        *,
        tenant_id: UUID,
        draft_id: UUID,
        brand_id: UUID,
        new_status: str,
        failure_reason: str | None,
        variants: tuple[VariantWrite, ...],
        usage: tuple[UsageWrite, ...],
        spent_usd: Decimal,
        media: tuple[MediaWrite, ...] = (),
        failure_detail: str | None = None,
        template_run: TemplateRunWrite | None = None,
        requires_ai_disclosure: bool | None = None,
        expected_revision: int | None = None,
        version_cause: str | None = None,
    ) -> None:
        """One transaction for the whole outcome. Usage rows are written even
        if the draft lost a race with the reaper — the money was spent either way, and
        cost provenance over facts is the point of ``creative_usage_events``.

        ``requires_ai_disclosure`` (PR #100 review): the label as recomputed from the media
        this generation actually made; ``None`` leaves the draft's value as it is.

        ``version_cause`` (m-25192166): why the version did not come out, when the draft itself
        does not fail (its previous version stays).

        An outcome that delivers nothing is written with its refund, both or neither: when
        the refund cannot be saved everything else here still is, and the draft stays
        `drafting` with its `failed` version, settled later (`undelivered`)."""
        missing_bases: list[str] = []  # m-25017279: alerted only after the commit
        with tenant_session(tenant_id) as session:
            from qualify_api.creative.versions import snapshot_current

            draft = session.get(
                orm.ContentDraft,
                draft_id,
                # NO KEY when it fails: a Clip that fails locks its children next
                # (`give_back_undelivered`), and a settling child references its Clip
                with_for_update={"key_share": True} if new_status == FAILED else True,
            )
            if draft is None:
                raise UnknownDraft(str(draft_id))
            if _purged_meanwhile(session, draft):
                _drop_purged_generation(
                    session,
                    draft,
                    brand_id=brand_id,
                    terminal=new_status != DRAFTING,
                    usage=usage,
                    spent_usd=spent_usd,
                )
                return
            if (
                expected_revision is not None
                and (draft.revision != expected_revision or draft.status != DRAFTING)
            ) or (new_status == DRAFTING):
                # Record paid work, but neither a pending checkpoint nor a stale worker
                # is a completed version of the current publication.
                _add_usage(session, tenant_id, brand_id, draft_id, usage)
                return
            initial_partial = (
                draft.status == DRAFTING and draft.revision == 1 and draft.active_version_id is None
            )
            if not initial_partial:
                snapshot_current(session, draft)
            kept = (failure_detail or "").startswith(KEPT_PREVIOUS_PREFIX)
            succeeded = new_status == GENERATED and not kept
            version = session.scalar(
                select(orm.PieceVersion).where(
                    orm.PieceVersion.draft_id == draft_id,
                    orm.PieceVersion.revision == draft.revision,
                )
            )
            if version is None:
                first = media[0] if media else variants[0] if variants else None
                version = orm.PieceVersion(
                    id=uuid4(),
                    tenant_id=tenant_id,
                    brand_id=brand_id,
                    draft_id=draft_id,
                    revision=draft.revision,
                    status="active" if succeeded else "failed",
                    model_id=getattr(first, "model_id", None)
                    or (usage[-1].model_id if usage else ""),
                    model_revision=(
                        getattr(first, "model_revision", None)
                        or (getattr(first, "params", None) or {}).get("model_revision")
                    ),
                    pipeline_version=draft.pipeline_version,
                    requires_ai_disclosure=(
                        requires_ai_disclosure
                        if requires_ai_disclosure is not None
                        else draft.requires_ai_disclosure
                    ),
                    # gross on purpose: what THIS version cost, all of it — a vendor task
                    # recorded already (m-25112161) adds no usage row, but it is still
                    # part of what made this version
                    spent_usd=spent_usd,
                    failure_reason=failure_reason or version_cause,
                    failure_detail=failure_detail,
                    # 0119 (VE-08): the brief this version was made from, so an earlier
                    # version of a part keeps showing its own description
                    brief_id=draft.brief_id,
                )
                session.add(version)
                session.flush()
            else:
                # A completed generation is immutable: retries cannot overwrite its history.
                _add_usage(session, tenant_id, brand_id, draft_id, usage)
                settle_recorded(session, draft)  # a failure still owed its refund
                return
            for write in variants:
                session.add(
                    orm.CopyVariant(
                        tenant_id=tenant_id,
                        draft_id=draft_id,
                        ordinal=write.ordinal,
                        version_id=version.id,
                        copy=dict(write.copy),
                        fidelity=dict(write.fidelity),
                        model_id=write.model_id,
                        model_revision=write.model_revision,
                    )
                )
            _add_usage(session, tenant_id, brand_id, draft_id, usage)
            if template_run is not None:
                # The render job as Python saw it (0038) — written before the assets that
                # reference it, and also when the run failed: the attempt is the evidence.
                # Idempotent on the job id: a retried draft updates the same row.
                row = session.get(orm.TemplateRun, template_run.id)
                if row is None:
                    row = orm.TemplateRun(
                        id=template_run.id,
                        tenant_id=tenant_id,
                        brand_id=brand_id,
                        draft_id=draft_id,
                        template_id=template_run.template_id,
                        template_version=template_run.template_version,
                        engine=template_run.engine,
                        status=template_run.status,
                        outputs=dict(template_run.outputs),
                        props=dict(template_run.props),
                    )
                    session.add(row)
                row.status = template_run.status
                row.outputs = dict(template_run.outputs)
                row.router_rule = template_run.router_rule
                row.prompt_id = template_run.prompt_id
                row.prompt_version = template_run.prompt_version
                row.estimated_eta_sec = template_run.estimated_eta_sec
                row.actual_sec = template_run.actual_sec
                row.estimated_cost_usd = template_run.estimated_cost_usd
                row.actual_cost_usd = template_run.actual_cost_usd
                row.failure_reason = template_run.failure_reason
                row.error_message = template_run.error_message
                now = datetime.now(UTC)
                if row.started_at is None:
                    row.started_at = now
                if template_run.status in ("completed", "failed", "cancelled"):
                    row.finished_at = now
                session.flush()
            for item in media:
                session.add(
                    orm.ImageAsset(
                        tenant_id=tenant_id,
                        draft_id=draft_id,
                        version_id=version.id,
                        media_url=item.media_url,
                        object_key=item.object_key,
                        width=item.width,
                        height=item.height,
                        aspect_ratio=item.aspect_ratio,
                        model_id=item.model_id,
                        provider=item.provider,
                        params=dict(item.params),
                        media_type=item.media_type,
                        position=item.position,
                        output_port=item.output_port,
                        template_run_id=item.template_run_id,
                        content_type=item.content_type,
                        rendered_prompt=item.rendered_prompt,
                    )
                )
            # m-25017279: the base photos the stills were composed over, in their own table
            # (0165) — no reader of the piece's outputs sees them. Never fails the piece
            # (a savepoint); bases that end up missing get ONE alert, sent in the background
            # after the commit, below
            missing_bases = record_base_photos(
                session,
                tenant_id=tenant_id,
                brand_id=brand_id,
                draft_id=draft_id,
                version_id=version.id,
                media=media,
            )
            # m-25017283: the ROOT text layer of each still that carries one (none while
            # QUALIFY_IMAGE_LAYER is off), pointing at the base row above; never fails it,
            # except a piece drawn with the brand's style (m-25192166): never kept without it
            from qualify_api.creative.layer_store import record_layers

            record_layers(
                session,
                tenant_id=tenant_id,
                brand_id=brand_id,
                draft_id=draft_id,
                version_id=version.id,
                media=media,
            )
            if succeeded:
                draft.active_version_id = version.id
                draft.selected_variant_id = None
                if initial_partial:
                    # Initial pipeline checkpoints may already have saved copy or media.
                    # Adopt those rows unless this completion supplied replacements.
                    for model, writes in ((orm.CopyVariant, variants), (orm.ImageAsset, media)):
                        for partial in session.scalars(
                            select(model).where(
                                model.draft_id == draft_id, model.version_id.is_(None)
                            )
                        ):
                            if writes:
                                session.delete(partial)
                            else:
                                partial.version_id = version.id
            if template_run is not None:
                version.template_run_id = template_run.id
            if draft is not None and succeeded and (media or variants):
                draft.preview_key = preview_of(media)
            if draft is not None and succeeded and requires_ai_disclosure is not None:
                draft.requires_ai_disclosure = requires_ai_disclosure
            owed = False  # recorded, but still `drafting` and charged until it is settled
            if draft is not None and draft.status == DRAFTING:
                if new_status == FAILED or kept:
                    owed = not settle_undelivered(
                        session,
                        draft,
                        status=new_status,
                        reason=failure_reason,
                        detail=failure_detail,
                    )
                else:
                    draft.status = new_status
                    draft.failure_reason = failure_reason
                    draft.failure_detail = failure_detail
            if draft.try_key is not None and not owed:
                from qualify_api.creative.part_extend import release_next_try_extend

                # m-25205601 (D15): a try settled — the «Sigue a la anterior» try that
                # follows it, still waiting, runs its preparation again
                session.flush()
                release_next_try_extend(session, draft_id)
            if owed:
                pass  # what waits for this draft is woken when it is settled (`wake_after`)
            elif draft.parent_draft_id is not None:
                from qualify_api.creative.parts import mark_parent_dirty

                # a part settled (made or failed): its video by parts joins again
                mark_parent_dirty(session, draft_id)
            elif succeeded:
                from qualify_api.creative.parts import open_parent_join, parent_picture

                # VE-10a: a parent with parts got a new version (another text): its
                # joined preview lives on the active version, so its parts join again;
                # meanwhile it keeps the poster of its last join (never no picture)
                session.flush()
                open_parent_join(session, draft_id)
                parent_picture(session, draft_id)
        # m-25017279: only once the transaction above committed (`tenant_session` commits
        # on a clean exit): a commit that fails sends no alert, and its retry sends one
        alert_missing_bases(tenant_id, draft_id, missing_bases)

    def update_status(
        self,
        *,
        tenant_id: UUID,
        draft_id: UUID,
        new_status: str,
        failure_reason: str | None,
    ) -> None:
        with tenant_session(tenant_id) as session:
            draft = session.get(
                orm.ContentDraft,
                draft_id,
                # locked when it fails: the revision given back is the one that failed
                with_for_update={"key_share": True} if new_status == FAILED else None,
            )
            if draft is None:
                raise UnknownDraft(str(draft_id))
            if new_status == FAILED:
                if settle_undelivered(
                    session,
                    draft,
                    status=new_status,
                    reason=failure_reason,
                    detail=draft.failure_detail,
                ):
                    wake_after(session, draft)
                else:
                    record_failure(session, draft, failure_reason)
                return
            if new_status == REJECTED and draft.status == APPROVED:
                # discarded: a later version is not asked over an approval (m-25406928)
                draft.approved_revision = None
            draft.status = new_status
            draft.failure_reason = failure_reason
            if new_status == DRAFTING:
                # a run starts (m-24852156): the reaper measures from here, not from the
                # draft's birth — «Pedir otra versión» on an old piece is not stale
                draft.updated_at = datetime.now(UTC)

    def set_approved(
        self,
        *,
        tenant_id: UUID,
        draft_id: UUID,
        new_status: str,
        variant_id: UUID,
        user_id: UUID,
        approved_at: datetime,
    ) -> None:
        with tenant_session(tenant_id) as session:
            draft = session.get(orm.ContentDraft, draft_id)
            if draft is None:
                raise UnknownDraft(str(draft_id))
            draft.status = new_status
            draft.selected_variant_id = variant_id
            draft.approved_by = user_id
            draft.approved_at = approved_at
            draft.approved_revision = draft.revision

    def bump_revision(
        self, *, tenant_id: UUID, draft_id: UUID, pipeline_version: str | None = None
    ) -> int:
        with tenant_session(tenant_id) as session:
            draft = session.get(orm.ContentDraft, draft_id)
            if draft is None:
                raise UnknownDraft(str(draft_id))
            from qualify_api.creative.versions import snapshot_current

            snapshot_current(session, draft, revision=draft.revision)
            draft.revision += 1
            if pipeline_version is not None:
                draft.pipeline_version = pipeline_version
            return draft.revision

    def restore_brief(
        self, *, tenant_id: UUID, draft_id: UUID, revision: int, brief_id: UUID, note: str
    ) -> bool:
        with tenant_session(tenant_id) as session:
            draft = session.get(orm.ContentDraft, draft_id, with_for_update=True)
            return draft is not None and restore_brief_in_session(
                session, draft, revision=revision, brief_id=brief_id, note=note
            )

    def update_post(
        self,
        *,
        tenant_id: UUID,
        draft_id: UUID,
        title: str | None,
        category: str | None,
        reuse_type: str | None,
    ) -> None:
        with tenant_session(tenant_id) as session:
            draft = session.get(orm.ContentDraft, draft_id)
            if draft is None:
                raise UnknownDraft(str(draft_id))
            if title is not None:
                draft.title = title
            if category is not None:
                draft.category = category
            if reuse_type is not None:
                draft.reuse_type = reuse_type or None

    def list_drafts(
        self,
        *,
        tenant_id: UUID,
        brand_id: UUID,
        status: str | None,
        limit: int,
        offset: int,
    ) -> tuple[DraftRecord, ...]:
        with tenant_session(tenant_id) as session:
            stmt = (
                select(orm.ContentDraft)
                .where(
                    orm.ContentDraft.brand_id == brand_id,
                    # VE-08: a part shows inside its video by parts, never loose
                    orm_top_level_piece(orm.ContentDraft),
                )
                .order_by(orm.ContentDraft.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
            if status is not None:
                stmt = stmt.where(orm.ContentDraft.status == status)
            return tuple(_draft_record(row) for row in session.scalars(stmt))

    def variants_for(self, *, tenant_id: UUID, draft_id: UUID) -> tuple[VariantRecord, ...]:
        with tenant_session(tenant_id) as session:
            rows = session.scalars(
                select(orm.CopyVariant)
                .where(orm.CopyVariant.draft_id == draft_id, visible_version(orm.CopyVariant))
                .order_by(orm.CopyVariant.ordinal)
            )
            return tuple(_variant_record(row) for row in rows)

    def image_for(self, *, tenant_id: UUID, draft_id: UUID) -> ImageRecord | None:
        with tenant_session(tenant_id) as session:
            row = session.scalars(
                select(orm.ImageAsset)
                .where(orm.ImageAsset.draft_id == draft_id, visible_version(orm.ImageAsset))
                .order_by(*_MEDIA_ORDER)
                .limit(1)
            ).first()
            if row is None:
                return None
            return _image_record(row)

    def media_for(self, *, tenant_id: UUID, draft_id: UUID) -> tuple[ImageRecord, ...]:
        with tenant_session(tenant_id) as session:
            rows = session.scalars(
                select(orm.ImageAsset)
                .where(orm.ImageAsset.draft_id == draft_id, visible_version(orm.ImageAsset))
                .order_by(*_MEDIA_ORDER)
            )
            return tuple(_image_record(row) for row in rows)

    def failed_attempt(
        self, *, tenant_id: UUID, draft_id: UUID, revision: int
    ) -> FailedAttempt | None:
        with tenant_session(tenant_id) as session:
            version = session.scalar(
                select(orm.PieceVersion)
                .where(
                    orm.PieceVersion.draft_id == draft_id,
                    orm.PieceVersion.revision <= revision,
                )
                .order_by(orm.PieceVersion.revision.desc())
                .limit(1)
            )
            if version is None or version.status != "failed":
                return None
            variants = session.scalars(
                select(orm.CopyVariant)
                .where(orm.CopyVariant.version_id == version.id)
                .order_by(orm.CopyVariant.ordinal)
            ).all()
            assets = session.scalars(
                select(orm.ImageAsset)
                .where(orm.ImageAsset.version_id == version.id)
                .order_by(*_MEDIA_ORDER)
            ).all()
            # m-25042541: a kept still keeps its base, so the retry writes it to the new
            # version and its layer points at it (a later re-compose starts from it)
            bases = {
                row.position: BasePhoto(
                    key=row.object_key,
                    sha256=row.sha256,
                    content_type=row.content_type,
                    model_id=row.model_id,
                    provider=row.provider,
                    rendered_prompt=row.rendered_prompt,
                    prompt_compiler_version=row.prompt_compiler_version,
                    width=row.width,
                    height=row.height,
                )
                for row in session.scalars(
                    select(orm.PieceBasePhoto).where(
                        orm.PieceBasePhoto.version_id == version.id,
                        orm.PieceBasePhoto.state == "stored",
                    )
                )
            }
            slides = tuple(
                write
                for write in (
                    MediaWrite(
                        position=row.position,
                        media_type=row.media_type,
                        media_url=row.media_url or row.object_key or "",
                        object_key=row.object_key or "",
                        width=row.width,
                        height=row.height,
                        aspect_ratio=row.aspect_ratio,
                        model_id=row.model_id,
                        provider=row.provider,
                        params={
                            **dict(row.params or {}),
                            KEPT_FROM_REVISION: (row.params or {}).get(KEPT_FROM_REVISION)
                            or version.revision,
                        },
                        content_type=row.content_type,
                        # only paid gallery slides are kept, and every one is AI imagery
                        ai_generated=True,
                        rendered_prompt=row.rendered_prompt,
                        base=bases.get(row.position),
                    )
                    for row in assets
                    if row.object_key
                )
                if gallery_slide_is_paid(write)
            )
            return FailedAttempt(
                revision=version.revision,
                variants=tuple(
                    VariantWrite(
                        ordinal=row.ordinal,
                        copy=dict(row.copy),
                        fidelity=dict(row.fidelity or {}),
                        model_id=row.model_id,
                        model_revision=row.model_revision,
                    )
                    for row in variants
                ),
                slides=slides,
            )

    def stamp_gallery_resume(
        self, *, tenant_id: UUID, draft_id: UUID, revision: int, resume: GalleryResume
    ) -> None:
        # 0116: three columns of the (locked) draft row — an idempotent UPDATE
        with tenant_session(tenant_id) as session:
            draft = session.get(orm.ContentDraft, draft_id)
            if draft is None:
                raise UnknownDraft(str(draft_id))
            draft.resume_for_revision = revision
            draft.resume_of_revision = resume.kept_revision
            draft.resume_compiler_version = resume.prompt_compiler_version

    def gallery_resume(
        self, *, tenant_id: UUID, draft_id: UUID, revision: int
    ) -> GalleryResume | None:
        with tenant_session(tenant_id) as session:
            draft = session.get(orm.ContentDraft, draft_id)
            if (
                draft is None
                or draft.resume_for_revision != revision
                or draft.resume_of_revision is None
            ):
                return None
            return GalleryResume(
                kept_revision=draft.resume_of_revision,
                prompt_compiler_version=draft.resume_compiler_version,
            )

    def draft_videos_for(self, *, tenant_id: UUID, draft_id: UUID) -> tuple[ImageRecord, ...]:
        with tenant_session(tenant_id) as session:
            rows = session.scalars(
                select(orm.ImageAsset)
                .where(
                    orm.ImageAsset.draft_id == draft_id,
                    orm.ImageAsset.params.has_key("draft"),
                    visible_version(orm.ImageAsset),
                )
                .order_by(*_MEDIA_ORDER)
            )
            return tuple(_image_record(row) for row in rows)

    def unplayed_parts(
        self, *, tenant_id: UUID, clip_id: UUID, brief_id: UUID, version_id: UUID | None
    ) -> frozenset[UUID]:
        sql = unplayed_parts_sql(
            "uc.parent_draft_id = :clip",
            brief="CAST(:brief AS uuid)",
            version="COALESCE(CAST(:version AS uuid), up.active_version_id)",
        )
        with tenant_session(tenant_id) as session:
            rows = session.scalars(
                text(sql), {"clip": clip_id, "brief": brief_id, "version": version_id}
            )
            return frozenset(rows)

    def get_variant(self, *, tenant_id: UUID, variant_id: UUID) -> VariantRecord | None:
        with tenant_session(tenant_id) as session:
            row = session.scalar(
                select(orm.CopyVariant).where(
                    orm.CopyVariant.id == variant_id, visible_version(orm.CopyVariant)
                )
            )
            return None if row is None else _variant_record(row)

    def set_edited_copy(
        self, *, tenant_id: UUID, variant_id: UUID, edited_copy: Mapping[str, object]
    ) -> None:
        with tenant_session(tenant_id) as session:
            row = session.get(orm.CopyVariant, variant_id)
            if row is None:
                raise UnknownVariant(str(variant_id))
            row.edited_copy = dict(edited_copy)

    def set_video_draft(
        self, *, tenant_id: UUID, asset_id: UUID, changes: Mapping[str, object]
    ) -> None:
        with tenant_session(tenant_id) as session:
            # the row lock, like `claim_final`/`fail_final`/`settle_final`: a concurrent
            # merge (an order and a stale run's raw-final record) waits for the other's
            # commit and merges over what it wrote, instead of over a stale read
            row = session.get(orm.ImageAsset, asset_id, with_for_update=True)
            if row is None:
                raise UnknownDraft(str(asset_id))
            params = dict(row.params or {})
            # a new dict, so the JSONB column is seen as changed
            block = dict(params.get("draft") or {})
            if "status" in changes:
                block.pop(FINAL_FAILURE_DUE, None)  # this write says how the final stands
            params["draft"] = {**block, **changes}
            row.params = params
            if changes.get("status") == DRAFT_FAILED:
                _give_back_final(session, row)

    def final_schedule_context(
        self, *, tenant_id: UUID, draft_id: UUID
    ) -> tuple[str, tuple[datetime, ...]]:
        from qualify_api.planner.models import CalendarEvent
        from qualify_api.tenancy.models import Tenant

        with tenant_session(tenant_id) as session:
            tenant = session.get(Tenant, tenant_id)
            dates = tuple(
                session.scalars(
                    select(CalendarEvent.scheduled_at).where(
                        CalendarEvent.post_id == draft_id, CalendarEvent.status == "scheduled"
                    )
                )
            )
            return tenant.timezone if tenant is not None else "UTC", dates

    def claim_final(
        self, *, tenant_id: UUID, asset_id: UUID, attempt: str | None, claim: str
    ) -> bool:
        with tenant_session(tenant_id) as session:
            # the row lock makes the check-and-set atomic against a concurrent run
            row = session.get(orm.ImageAsset, asset_id, with_for_update=True)
            if row is None:
                return False
            block = dict((row.params or {}).get("draft") or {})
            if not _final_claimable(block, attempt):
                return False
            params = dict(row.params or {})
            params["draft"] = {**block, "claim": claim, "rendering_at": time.time()}
            row.params = params
            return True

    def fail_final(self, *, tenant_id: UUID, asset_id: UUID, claim: str, error: str) -> None:
        with tenant_session(tenant_id) as session:
            row = session.get(orm.ImageAsset, asset_id, with_for_update=True)
            if row is None:
                return
            block = dict((row.params or {}).get("draft") or {})
            if not _final_held_by(block, claim):
                return
            _settle_failed_final(session, row, error)

    def settle_due_final(self, *, tenant_id: UUID, asset_id: UUID) -> bool:
        """Settle a final whose failure is recorded without its refund. False while the
        refund cannot be saved; True when nothing is due any more."""
        with tenant_session(tenant_id) as session:
            row = session.get(orm.ImageAsset, asset_id, with_for_update=True)
            due = final_failure_due(draft_state(row.params)) if row is not None else None
            return due is None or _settle_failed_final(session, row, due.get("error"))

    @pipeline_assembly
    def settle_final(
        self,
        *,
        tenant_id: UUID,
        draft_id: UUID,
        brand_id: UUID,
        asset_id: UUID,
        media: MediaWrite | None,
        error: str | None,
        usage: tuple[UsageWrite, ...],
        spent_usd: Decimal,
        claim: str | None = None,
        draft_changes: Mapping[str, object] | None = None,
        held_usage: tuple[UsageWrite, ...] = (),
        final_task_id: str | None = None,
        raw_usage: tuple[UsageWrite, ...] = (),
    ) -> None:
        """One transaction: the final's spend (also when it failed — the money went
        either way) and either the final in place of its draft, in the SAME row every
        reader already reads, or the draft marked failed with why. With `claim`, the
        row is written only while that claim still holds it (a final ordered again
        meanwhile belongs to its new run); the spend is recorded either way. A failure
        keeps `draft_changes` in the draft block (the paid raw final a retry reuses); when
        its refund cannot be saved the spend still is, and the failure stays due
        (`_settle_failed_final`).

        m-25111780: the raw 1080p `final_task_id` is recorded exactly once whichever
        pass gets here, decided on the row read locked: `held_usage` (paid by an earlier
        pass whose settle was rolled back) only while the row still marks the task due;
        `raw_usage` (paid by this pass) unless the row names that task in its
        `raw_final` with no mark — another pass recorded it (this run lost its claim and
        settles last). The mark goes in the same write that records the spend.
        `usage` is everything this pass paid besides `raw_usage`; the brand's spend is the
        sum of these rows (`brand_spend`), so `spent_usd` is written nowhere here.

        m-25112161: every row naming a vendor task is written once per `(tenant, task)`
        (0179); a repeat adds neither a row nor spend. A `held_usage` row of a task other
        than `final_task_id` (an earlier raw file, due and then unreadable) is recorded on
        that key alone — also when `final_task_id` is None (the raw file was lost and
        the 1080p paid in its place never came back, so nothing names a new task): then
        every held row naming a task is such a row. When the stored mark names a task
        recorded that way, the mark goes with this write too (the block is never left
        marking a spend that is in the table)."""
        with tenant_session(tenant_id) as session:
            row = session.get(
                orm.ImageAsset,
                asset_id,
                with_for_update=claim is not None or bool(held_usage or raw_usage),
            )
            stored = dict((row.params or {}).get("draft") or {}) if row is not None else {}
            ours = row is not None and (claim is None or _final_held_by(stored, claim))
            stored_raw = stored.get("raw_final")
            due = final_task_id is not None and stored.get(FINAL_USAGE_DUE) == final_task_id
            recorded_before = (
                final_task_id is not None
                and not due
                and isinstance(stored_raw, Mapping)
                and raw_final_task_id(stored_raw) == final_task_id
            )
            paid = () if recorded_before else tuple(raw_usage)
            # m-25112161: a held row of ANOTHER task — a raw 1080p kept, still due, then
            # unreadable, so this pass paid `final_task_id` in its place — has no mark
            # left to gate it (the block names one task): it is recorded on its task id
            # alone, whichever pass gets here, and a repeat adds nothing (0179)
            lost = tuple(
                h
                for h in held_usage
                if h.vendor_task_id is not None and h.vendor_task_id != final_task_id
            )
            # a run that lost its claim leaves a held spend to the run that owns it now
            held = (
                tuple(h for h in held_usage if not any(h is other for other in lost))
                if ours and due
                else ()
            )
            if recorded_before and raw_usage:
                logger.info("final of asset %s: task %s recorded already", asset_id, final_task_id)
            _add_usage(session, tenant_id, brand_id, draft_id, (*usage, *paid, *held, *lost))
            # the mark as it stands once this commits: gone when this write recorded the
            # spend it named — its own task's (`paid`/`held`) or, m-25112161, a lost
            # task's (written now or found on the key: recorded either way) — else as
            # stored (never revived from a stale in-memory block)
            mark = stored.get(FINAL_USAGE_DUE)
            recorded_mark = (due and bool(paid or held)) or (
                mark is not None and any(h.vendor_task_id == mark for h in lost)
            )
            due_after = None if recorded_mark else mark
            if row is None:
                return
            if not ours:
                logger.warning("final of asset %s settled after it was ordered again", asset_id)
                if due_after != stored.get(FINAL_USAGE_DUE):
                    # the new run would find the raw file still marked due: recorded here
                    row.params = _with_usage_due(dict(row.params or {}), due_after)
                return
            if media is None:
                params = dict(row.params or {})
                changes = dict(draft_changes or {})
                changes.pop("status", None)
                params["draft"] = {**stored, **changes}
                row.params = _with_usage_due(params, due_after)
                _settle_failed_final(session, row, error)
                return
            row.media_url = media.media_url
            row.object_key = media.object_key
            row.media_expires_at = None
            row.width = media.width
            row.height = media.height
            row.model_id = media.model_id
            row.provider = media.provider
            row.params = _with_usage_due(dict(media.params), due_after)
            row.content_type = media.content_type
            row.updated_at = datetime.now(UTC)
            session.flush()
            draft = session.get(orm.ContentDraft, draft_id)
            kept_status = (media.params.get("draft") or {}).get("status")
            clip_parent = None
            if (
                draft is not None
                and draft.parent_draft_id is not None
                and kept_status in ("part_final", "final_ready", "final")
            ):
                from qualify_api.creative.clip_final import clip_parent_of, open_clip_final

                clip_parent = clip_parent_of(session, draft_id)
                if clip_parent is not None:
                    # m-25129408: an AI child's 1080p is kept — its approved Clip is
                    # assembled again once EVERY child's is (same transaction as the
                    # child's own write); never a video by parts' join
                    open_clip_final(session, clip_parent)
            if (
                draft is not None
                and draft.parent_draft_id is not None
                and clip_parent is None
                and kept_status == "part_final"
            ):
                from qualify_api.creative.parts import mark_parent_dirty, open_parent_join_final

                # VE-10b: a part's 1080p is kept — its video by parts joins its final
                # once every part's is (same transaction as the part's own write); and
                # its preview join is dirtied too: if the parent went back to the gate
                # («Pedir otra versión» of another part), the new joined preview waited
                # for this part (a no-op when nothing changed: same fingerprint)
                open_parent_join_final(session, draft_id)
                mark_parent_dirty(session, draft_id)
            if draft is not None:
                rows = tuple(
                    session.scalars(
                        select(orm.ImageAsset).where(
                            orm.ImageAsset.draft_id == draft_id, visible_version(orm.ImageAsset)
                        )
                    )
                )
                draft.preview_key = preview_of(rows)  # type: ignore[arg-type]


def _give_back_final(session: Any, asset: orm.ImageAsset) -> None:
    """CREAR-5 v2 (D9): a 1080p final marked failed gives its video back in the SAME
    transaction that marks it (as `give_back_undelivered`). VE-10b: on the charge that
    paid it (`charge_revision`), else the draft's revision. Idempotent per video."""
    from qualify_api.creative.creations import refund_final_in_session  # noqa: PLC0415

    session.flush()
    block = draft_state(asset.params) or {}
    revision = block.get("charge_revision")
    if not isinstance(revision, int):
        revision = session.scalar(
            select(orm.ContentDraft.revision).where(orm.ContentDraft.id == asset.draft_id)
        )
    error = str(block.get("error") or "")
    refund_final_in_session(
        session,
        draft_id=asset.draft_id,
        revision=int(revision),
        reason=_FINAL_REFUND_REASONS.get(error, error or "final_failed"),
        asset_ids=(asset.id,),
        now=datetime.now(UTC),
    )


def _settle_failed_final(session: Any, asset: orm.ImageAsset, error: str | None) -> bool:
    """A final marked failed with its refund, or neither: then it stays `rendering` and its
    draft block says the failure is due (`FINAL_FAILURE_DUE`), with why."""
    block = dict((asset.params or {}).get("draft") or {})

    def write() -> None:
        failed = {key: value for key, value in block.items() if key != FINAL_FAILURE_DUE}
        failed.update(status=DRAFT_FAILED, error=error)
        asset.params = {**dict(asset.params or {}), "draft": failed}
        _give_back_final(session, asset)

    if with_refund(session, write, f"final of asset {asset.id}"):
        return True
    due = {"attempt": block.get("attempt"), "error": error}
    asset.params = {**dict(asset.params or {}), "draft": {**block, FINAL_FAILURE_DUE: due}}
    return False


def _purged_meanwhile(session: Any, draft: orm.ContentDraft) -> bool:
    """m-24921069: whether the retention purge removed the piece — or, for a part of a
    video by parts, its video — so a generation finishing now must not attach files."""
    if draft.media_purged_at is not None:
        return True
    if draft.parent_draft_id is None:
        return False
    return (
        session.scalar(
            select(orm.ContentDraft.media_purged_at).where(
                orm.ContentDraft.id == draft.parent_draft_id
            )
        )
        is not None
    )


def _drop_purged_generation(
    session: Any,
    draft: orm.ContentDraft,
    *,
    brand_id: UUID,
    terminal: bool,
    usage: Sequence[UsageWrite],
    spent_usd: Decimal,
) -> None:
    """m-24921069: the retention purge removed this piece (or its video by parts) while
    the worker made it, so nothing is attached:

    - the draft is (or stays) purged with its objects pending — the files the worker
      already put in its folder are left to `retention.purge_pending_objects`;
    - its vendor tasks still pending for this revision are settled (`failed`), as a
      finished generation settles them, so the reaper is not held back by them;
    - the paid work is recorded ONCE per revision: a terminal outcome leaves a `failed`
      version (`cancelled`, nothing shown) and a repeated terminal call for the same
      revision records nothing again. A checkpoint (`DRAFTING`) records its own
      increment, as on the normal path."""
    from qualify_api.creative.vendor_tasks import FAILED as TASK_FAILED  # noqa: PLC0415
    from qualify_api.creative.vendor_tasks import PENDING as TASK_PENDING  # noqa: PLC0415

    now = datetime.now(UTC)
    if draft.media_purged_at is None:  # a part whose video was purged
        draft.media_purged_at = now
    if draft.media_objects_pending_at is None:
        draft.media_objects_pending_at = now
    session.execute(
        update(orm.CreativeVendorTask)
        .where(
            orm.CreativeVendorTask.draft_id == draft.id,
            orm.CreativeVendorTask.revision == draft.revision,
            orm.CreativeVendorTask.status == TASK_PENDING,
        )
        .values(status=TASK_FAILED, settled_at=now, updated_at=now)
    )
    if terminal:
        dropped = session.scalar(
            select(orm.PieceVersion.id).where(
                orm.PieceVersion.draft_id == draft.id,
                orm.PieceVersion.revision == draft.revision,
            )
        )
        if dropped is not None:
            logger.info("generation of purged piece %s dropped again", draft.id)
            return
        session.add(
            orm.PieceVersion(
                id=uuid4(),
                tenant_id=draft.tenant_id,
                brand_id=brand_id,
                draft_id=draft.id,
                revision=draft.revision,
                status="failed",
                model_id=usage[-1].model_id if usage else "",
                pipeline_version=draft.pipeline_version,
                requires_ai_disclosure=draft.requires_ai_disclosure,
                spent_usd=spent_usd,
                failure_reason=FailureReason.CANCELLED.value,
                failure_detail=None,
                brief_id=draft.brief_id,
            )
        )
    _add_usage(session, draft.tenant_id, brand_id, draft.id, usage)
    logger.info("generation of purged piece %s dropped", draft.id)


def _add_usage(
    session: Any, tenant_id: UUID, brand_id: UUID, draft_id: UUID, usage: Sequence[UsageWrite]
) -> None:
    """The usage rows. A row naming a vendor task already recorded for this tenant
    (m-25112161, the partial key of 0179) adds nothing."""
    for event in usage:
        values = {
            "tenant_id": tenant_id,
            "brand_id": brand_id,
            "draft_id": draft_id,
            "provider": event.provider,
            "model_id": event.model_id,
            "unit": event.unit,
            "input_tokens": event.input_tokens,
            "output_tokens": event.output_tokens,
            "cache_read_tokens": event.cache_read_tokens,
            "cache_creation_tokens": event.cache_creation_tokens,
            # Applied DDL (0009): `pieces` NOT NULL (0 for token-priced
            # calls) and `occurred_at` NOT NULL with no server default.
            "pieces": event.pieces,
            "cost_usd": event.cost_usd,
            "paid_by": event.paid_by,
            "pricing_table_version": event.pricing_table_version,
            "occurred_at": datetime.now(UTC),
        }
        if event.vendor_task_id is None:
            session.add(orm.CreativeUsageEvent(**values))
            continue
        if session.scalar(_usage_once(values, event.vendor_task_id)) is None:
            logger.info(
                "usage of vendor task %s recorded already: %s USD not added again",
                event.vendor_task_id,
                event.cost_usd,
            )


def _usage_once(values: Mapping[str, Any], vendor_task_id: str) -> Any:
    """`INSERT … ON CONFLICT (tenant_id, vendor_task_id) WHERE vendor_task_id IS NOT NULL
    DO NOTHING RETURNING id` — the id when written, no row when the task was recorded."""
    return (
        pg_insert(orm.CreativeUsageEvent)
        .values(**values, vendor_task_id=vendor_task_id)
        .on_conflict_do_nothing(
            index_elements=["tenant_id", "vendor_task_id"],
            index_where=text("vendor_task_id IS NOT NULL"),
        )
        .returning(orm.CreativeUsageEvent.id)
    )


# ---------------------------------------------------------------------------
# The service


#: A POST title is a label, not a caption.
TITLE_MAX = 120

#: What a final that failed in our own code (not the vendor's) says on the screen.
_FINAL_FAILED_TEXT = "Algo falló al generar el video final. Inténtalo de nuevo."
_FINAL_SAVE_FAILED_TEXT = "No pudimos guardar el video final. Inténtalo de nuevo."

#: What the ledger keeps for the texts this module writes on a failed final.
_FINAL_REFUND_REASONS = {
    DRAFT_EXPIRED_TEXT: "draft_expired",
    FINAL_NOT_ORDERED_TEXT: "final_not_ordered",
    _FINAL_FAILED_TEXT: "final_failed",
    _FINAL_SAVE_FAILED_TEXT: "final_not_saved",
}


def _final_claimable(block: Mapping[str, Any], attempt: str | None) -> bool:
    """A final ordered for `attempt` that no run has taken yet."""
    return (
        block.get("status") == DRAFT_RENDERING
        and block.get("attempt") == attempt
        and not block.get("claim")
    )


def _final_held_by(block: Mapping[str, Any], claim: str) -> bool:
    return block.get("status") == DRAFT_RENDERING and block.get("claim") == claim


def _with_usage_due(params: dict[str, Any], due: object) -> dict[str, Any]:
    """`params` whose draft block carries `due` as its `FINAL_USAGE_DUE` (m-25111780),
    the key dropped when None; params without a draft block are returned as they are."""
    block = params.get("draft")
    if not isinstance(block, Mapping):
        return params
    block = {key: value for key, value in block.items() if key != FINAL_USAGE_DUE}
    if due is not None:
        block[FINAL_USAGE_DUE] = due
    return {**params, "draft": block}


def preview_of(media: tuple[MediaWrite, ...]) -> str | None:
    """What lists and Calendar show for a POST: a video's thumbnail, else the first
    media item in order — the copy the app SERVES (`media_url`), not the R2 one the
    publisher reads (`object_key`, § 2026-10-06)."""
    if not media:
        return None
    first = min(media, key=lambda item: item.position)
    thumbnail = first.params.get("thumbnail_key") if first.media_type == "video" else None
    return str(thumbnail) if thumbnail else first.media_url or first.object_key


def _failure_from_hops(hops: tuple[Hop, ...]) -> str:
    """Classify a router walk that produced no result. Budget wins (it is the reason the
    walk stopped under hard_stop); a swallowed ``CopyRefused`` — the router records
    exceptions as hops — is a policy refusal; anything else is a provider error."""
    if any(hop.reason == UNCERTAIN_REASON for hop in hops):
        return FailureReason.SUBMISSION_UNCERTAIN.value
    if any(hop.action is HopAction.BUDGET_BLOCKED for hop in hops):
        return FailureReason.BUDGET_EXCEEDED.value
    if any(hop.reason is not None and CopyRefused.__name__ in hop.reason for hop in hops):
        return FailureReason.REFUSAL.value
    return FailureReason.PROVIDER_ERROR.value


def call_cost(pricing: PricingTable, usage: Usage, model_id: str) -> Decimal:
    """`ContentService._call_cost`, usable without a service (the Langfuse copy usage)."""
    breakdown = cost_breakdown(
        model_id,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cache_read_tokens=usage.cache_read_tokens,
        cache_creation_tokens=usage.cache_creation_tokens,
    )
    if breakdown:
        return Decimal(repr(sum(breakdown.values())))
    per_in = pricing.unit_price(model_id=model_id, unit="per_mtok_in")
    per_out = pricing.unit_price(model_id=model_id, unit="per_mtok_out")
    billable_in = usage.input_tokens + usage.cache_read_tokens + usage.cache_creation_tokens
    return (Decimal(billable_in) * per_in + Decimal(usage.output_tokens) * per_out) / _MTOK


class DraftEditConflict(ValueError):
    """The editor's revision no longer matches the locked current piece."""

    def __init__(self) -> None:
        super().__init__("La publicación cambió. Vuelve a abrirla antes de guardar.")


def fenced_copy_edit(method: Callable[..., Any]) -> Callable[..., Any]:
    """Keep the copy, revision and approval transition in one transaction."""

    @wraps(method)
    def call(self: Any, *args: Any, **kwargs: Any) -> Any:
        if not isinstance(self._repo, PostgresContentRepository):
            return method(self, *args, **kwargs)
        from qualify_api.creative.parts import lock_finals
        from qualify_api.planner.models import CalendarEvent

        with (
            tenant_unit_of_work(kwargs["tenant_id"]),
            tenant_session(kwargs["tenant_id"]) as session,
        ):
            draft_id = session.scalar(
                select(orm.CopyVariant.draft_id).where(
                    orm.CopyVariant.id == kwargs["variant_id"], visible_version(orm.CopyVariant)
                )
            )
            if draft_id is None:
                raise UnknownVariant(str(kwargs["variant_id"]))
            events = session.scalars(
                select(CalendarEvent)
                .where(CalendarEvent.post_id == draft_id)
                .order_by(CalendarEvent.id)
                .with_for_update()
            ).all()
            lock_finals(session, draft_id)
            session.get(orm.ContentDraft, draft_id, with_for_update=True, populate_existing=True)
            if any(event.status == "publishing" for event in events):
                raise ValueError(
                    "La publicación ya está en curso. Espera antes de editar la pieza."
                )
            return method(self, *args, **kwargs)

    return call


def fenced_regeneration(method: Callable[..., Any]) -> Callable[..., Any]:
    """Serialize another version (or a discard, where finals wait in a queue) with the
    calendar claim before invalidating its media."""

    @wraps(method)
    def call(self: Any, *args: Any, **kwargs: Any) -> Any:
        if not kwargs.get("regenerate"):
            if not has_queue(self):
                return method(self, *args, **kwargs)
            # m-25418467: a plain discard takes its queued finals back
            with (
                tenant_unit_of_work(kwargs["tenant_id"]),
                tenant_session(kwargs["tenant_id"]) as session,
            ):
                lock_piece(session, kwargs["draft_id"])
                return method(self, *args, **kwargs)
        if not isinstance(self._repo, PostgresContentRepository):
            return method(self, *args, **kwargs)
        from qualify_api.creative.parts import lock_finals
        from qualify_api.planner.models import CalendarEvent

        with (
            tenant_unit_of_work(kwargs["tenant_id"]),
            tenant_session(kwargs["tenant_id"]) as session,
        ):
            events = session.scalars(
                select(CalendarEvent)
                .where(CalendarEvent.post_id == kwargs["draft_id"])
                .order_by(CalendarEvent.id)
                .with_for_update()
            ).all()
            lock_finals(session, kwargs["draft_id"])
            session.get(orm.ContentDraft, kwargs["draft_id"], with_for_update=True)
            if any(event.status == "publishing" for event in events):
                raise ValueError(
                    "La publicación ya está en curso. Espera a que termine para pedir otra versión."
                )
            return method(self, *args, **kwargs)

    return call


def keeps_previous_version(
    repo: ContentRepository, *, tenant_id: UUID, draft: Any, kind: ContentKind
) -> bool:
    """A REGENERATION that did not come out, over a draft (`id`, `revision`) that still shows
    a version (its copy and, for a kind with media, its files): that version stays instead of
    an empty piece (m-24828909). A first generation, or a draft whose previous run also
    failed, has nothing to keep. One rule for a failure and for «Cancelar» (m-25406928)."""
    if draft.revision <= 1:
        return False
    if not repo.variants_for(tenant_id=tenant_id, draft_id=draft.id):
        return False
    # a script and the parent of a video by parts (ADR 44) are whole without media
    return (
        kind is ContentKind.CREATOR_SCRIPT
        or kind.is_parts_parent
        or bool(repo.media_for(tenant_id=tenant_id, draft_id=draft.id))
    )


class ContentService:
    """Draft lifecycle: create → (out-of-band) generate → HITL #2 → approve/reject.

    ``dispatcher`` is deliberately a mutable public attribute wired POST-construction:
    the production ``InlineDispatcher`` wraps ``self.run_generation``, which does not
    exist until the service does (see ``composition.production_content_service``).
    """

    def __init__(
        self,
        *,
        router: CreativeRouter,
        pricing: PricingTable,
        credentials: CredentialResolver,
        voice_service: VoiceService,
        brand_service: BrandService,
        repository: ContentRepository | None = None,
        dispatcher: TaskDispatcher | None = None,
        copy_chain: tuple[str, ...] = COPY_CHAIN,
        media: MediaProducer | None = None,
        context_reader: BrandContextReader | None = None,
        approval_guard: ApprovalGuard | None = None,
        creations: CreationsLedger | None = None,
        progress: Callable[[UUID, UUID], None] | None = None,
        vendor_tasks: VendorTaskStore | None = None,
        clip_avatar_sources: Callable[[UUID, Sequence[str]], Mapping[str, Any]] | None = None,
        clip_avatar_store: Any = None,
        clip_avatar_clock: Callable[[], datetime] | None = None,
        clip_failure_outbox: Any = None,
        clip_ai_parts_store: Any = None,
        character_scene_store: Any = None,
        clip_final_store: Any = None,
        own_photo_refs: Any = None,
    ) -> None:
        self._media = media
        #: m-25017286 «Usar mi foto»: resolves and locks the owner's photo
        #: (`media_refs.DbOwnPhotoRefs` on Postgres when None; nothing elsewhere).
        self._own_photo_refs = own_photo_refs
        #: m-25129408: where an approved Clip's final with its AI children's 1080p goes
        #: (`clip_final.ClipFinalStore`; `PostgresClipFinalStore` on Postgres when None).
        self._clip_final_store = clip_final_store
        #: m-25128784 PR 2: the character scenes a Clip waits for
        #: (`character_scene.SceneRowsStore`; `PostgresCharacterSceneStore` on Postgres
        #: when None).
        self._character_scene_store = character_scene_store
        #: m-25129406: the AI parts a Clip waits for (`clip_ai_parts.AiPartsStore`;
        #: `PostgresAiPartsStore` on Postgres when None).
        self._clip_ai_parts_store = clip_ai_parts_store
        #: m-25120319: where the email of a failed avatar is staged, in the same write as
        #: its `failed_at` (`clip_avatar_mail.AvatarFailureOutbox`; Postgres when None on a
        #: Postgres repository; none at all on an in-memory one unless injected).
        self._clip_failure_outbox = clip_failure_outbox
        #: m-25119867 PR 2: the clock the owner's 72 h are measured with (tests inject it).
        self._clip_avatar_clock = clip_avatar_clock or (lambda: datetime.now(UTC))
        #: m-25119867: the avatar blocks a Clip waits for (`clip_avatar.ClipAvatarStore`;
        #: `PostgresClipAvatarStore` on Postgres when None).
        self._clip_avatar_store = clip_avatar_store
        #: m-25112920: which stretches of a Clip's recipe are its avatar blocks' videos
        #: (`clip_avatar.db_generated_sources` on Postgres when None) — what approving the
        #: Clip charges of the month's video seconds.
        self._clip_avatar_sources = clip_avatar_sources
        #: The vendor tasks a generation created, kept by id (m-24852154): None = a
        #: task that outlives the wait cannot be resumed (tests, scripts).
        self._vendor_tasks = vendor_tasks
        #: (tenant, draft, failed revision) -> slides «Crear las que faltan» keeps
        self._kept_counts: dict[tuple[UUID, UUID, int], tuple[int, int]] = {}
        #: The run's heartbeat (m-24852156, `dispatch.record_progress`): called with
        #: (tenant_id, draft_id) each time the media run keeps a file. None = no stamp.
        self._progress = progress
        #: «Creaciones del mes» (CREAR-5): None = no monthly quota (tests, scripts).
        self._creations = creations
        self._approval_guard = approval_guard
        self._router = router
        self._pricing = pricing
        self._credentials = credentials
        self._voice = voice_service
        self._brand = brand_service
        self._context = context_reader
        self._repo: ContentRepository = repository or PostgresContentRepository()
        self._chain = copy_chain
        self.dispatcher = dispatcher

    # -- collaborators the parts of a video by parts share (VE-08, `parts.py`) ----------

    @property
    def repository(self) -> ContentRepository:
        return self._repo

    @property
    def creations(self) -> CreationsLedger | None:
        return self._creations

    def prepare_new_generation(
        self, *, tenant_id: UUID, brand_id: UUID, brief: ContentBrief
    ) -> tuple[ContentBrief, int, str]:
        """What `create_draft` does to a brief before its row exists, for a brief that
        does not go through it (a part, VE-08): the brand must be ready, its route allowed,
        and the brief is stamped by the producer. Returns the stamped brief, the voice
        profile version and the pipeline version the draft is born with."""
        kit = self._brand.kit(tenant_id=tenant_id, brand_id=brand_id)
        voice = self._voice.active(tenant_id=tenant_id, brand_id=brand_id)
        missing = tuple(
            name
            for name, present in (
                ("brand_kit", kit is not None),
                ("voice_profile", voice is not None),
            )
            if not present
        )
        if missing or kit is None or voice is None:
            raise BrandNotReady(missing=missing)
        blocked = check_route_allowed(route=brief.image_route, policy=kit.image_policy)
        if blocked is not None:
            raise RouteBlockedByPolicy(blocked.detail)
        # EF-02: a part's recipe (effects, stretches, `local`) checked before its row,
        # charge or vendor call; the effects pipeline version is the server's to stamp
        # (EF-06: 1 for a `local` part, made in the creative worker at cost 0 — the parts
        # themselves are refused without the queue, `PartsService`, VE-08)
        refuse_unbuilt_recipe(brief, tenant_id=tenant_id)
        brief = _with_server_effects_version(brief)
        prepare_new = getattr(self._media, "prepare_new_brief", None)
        if callable(prepare_new):
            brief = prepare_new(brief, kit)
        version = getattr(self._media, "new_generation_pipeline_version", PIPELINE_VERSION)
        return brief, voice.version, version

    def new_draft_inputs(
        self,
        *,
        tenant_id: UUID,
        brand_id: UUID,
        brief: ContentBrief,
        recipe_brief: ContentBrief | None = None,
        check_daily_cap: bool = True,
    ) -> NewDraftInputs:
        """Everything `create_draft` checks and stamps before a top-level draft's row
        exists — readiness, route policy, the parts' text cap, the recipe, the queue, the
        local daily cap, the server-owned versions, the producer's stamp and the month's
        price — refused with nothing written. m-25119867: `recipe_brief` is the recipe
        the owner sees when it differs from the stored one (a Clip whose avatar blocks are
        still to be made: their stretches at their estimated length); it is the one
        `refuse_unbuilt_recipe` checks. m-25205601: `check_daily_cap=False` — a «Probar esta
        parte» never counts in the day's local builds, so it is not refused by them."""
        kit = self._brand.kit(tenant_id=tenant_id, brand_id=brand_id)
        voice = self._voice.active(tenant_id=tenant_id, brand_id=brand_id)
        missing = tuple(
            name
            for name, present in (
                ("brand_kit", kit is not None),
                ("voice_profile", voice is not None),
            )
            if not present
        )
        if missing or kit is None or voice is None:
            raise BrandNotReady(missing=missing)
        blocked = check_route_allowed(route=brief.image_route, policy=kit.image_policy)
        if blocked is not None:
            raise RouteBlockedByPolicy(blocked.detail)
        if brief.kind.is_parts_parent:
            from qualify_api.creative.parts import check_parent_text_cap

            # Deivid, 2026-11-09 (m-24921081): a video by parts' FIRST text is a Claude
            # call the platform pays too — the same daily cap per business as «Pedir otra
            # versión», before any row exists (a retry with the same key returned above)
            check_parent_text_cap(self._repo, tenant_id=tenant_id)
        # EF-02: the recipe (effects, video text, stretches of own video, `local`) is
        # checked against the effects library before any row, charge or vendor call —
        # what the engine does not draw yet fails closed (`RecipeRefused`, codes in
        # `problems`; a `local` Clip lasting under 3 s or over 60 s says its
        # `duration_s`). EF-06: a `local` Clip is made only in the creative worker.
        refuse_unbuilt_recipe(recipe_brief or brief, tenant_id=tenant_id)
        refuse_local_without_queue(brief)
        if check_daily_cap and is_local_recipe(brief):
            # EF-15 (m-25026575): a business builds at most `local_daily_cap()` local
            # pieces a day — before any row, charge or job, like `check_parent_text_cap`
            # (D3: a local piece uses no video seconds and no vista previa, so nothing
            # else limits the CPU it takes)
            check_local_daily_cap(self._repo, tenant_id=tenant_id)
        # Caller cannot select an internal compiler version through MediaInputs.
        brief = brief.model_copy(
            update={
                "media": brief.media.model_copy(
                    update={
                        "brand_application_version": 0,
                        # m-25119867: server-owned provenance, never the caller's
                        "derived_from_brief_id": None,
                        # m-25388633: server-owned too
                        "owner_rebuild": None,
                        # m-25388360: server-owned provenance too
                        "copied_from": None,
                        "prompt_compiler_version": 0,
                        "script_word_budget": None,
                        "script_rewrites": 0,
                        # EF-02: server-owned, like the prompt compiler's (EF-06: 1
                        # for a `local` recipe with stretches)
                        "effects_pipeline_version": effects_version_for(brief),
                        # m-24820842: the Brand Kit wording option belongs to reel replicas only
                        "replication_brand_text": brief.media.replication_brand_text
                        and brief.kind is ContentKind.CLIP
                        and brief.media.clip_reference_mode == "edit",
                        # founder, 2026-11-03: the copy as subtitles belongs to clips only
                        "clip_subtitles": brief.media.clip_subtitles
                        and brief.kind is ContentKind.CLIP,
                    }
                )
            }
        )
        execution_version = getattr(
            self._media, "new_generation_pipeline_version", PIPELINE_VERSION
        )
        prepare_new = getattr(self._media, "prepare_new_brief", None)
        if callable(prepare_new):
            brief = prepare_new(brief, kit)
        # CREAR-5: priced and checked against the month BEFORE any row exists — without
        # enough creations, or (v2) videos, nothing is created (`CreationNotOffered` /
        # `NotEnoughCreations`)
        price = weight_for(brief) if self._creations is not None else None
        if price is not None and self._creations is not None:
            balance = self._creations.balance(tenant_id=tenant_id, brand_id=brand_id)
            short = balance.shortfall(price)
            if short is not None:
                raise short
        return NewDraftInputs(
            brief=brief,
            voice_version=voice.version,
            pipeline_version=execution_version,
            price=price,
        )

    # -- create -------------------------------------------------------------

    @transactional_dispatch
    def create_draft(
        self,
        *,
        tenant_id: UUID,
        brand_id: UUID,
        brief: ContentBrief,
        user_id: UUID,
        request_key: UUID | None = None,
        keeps_design: bool = False,
    ) -> UUID:
        """Persist brief + draft in ``DRAFTING`` (one transaction), dispatch generation,
        return the draft id immediately — generation runs out of band (§7.4).

        Readiness and the image-route policy are checked BEFORE any row exists:
        ``BrandNotReady`` / ``RouteBlockedByPolicy`` leave nothing behind to reap.

        ``request_key`` makes it idempotent (ticket 24803289): a key that already has a
        draft returns that draft and dispatches nothing — its generation, which is what
        costs money, runs once whatever retries or concurrent calls the caller makes.
        Without a key nothing changes.

        m-25195547: ``StyleChoiceRequired``, with nothing written, while the owner has styles
        to choose from and the piece would take the brand's design. ``keeps_design``: another
        take of a piece that keeps its own, never a new one.
        """
        if brief.brand_id != brand_id:
            raise ValueError("brief.brand_id does not match brand_id")
        # VE-08 (criterion 6): a part is born with its parent, all its siblings charged
        # together (`parts.PartsService.create_parts`) — never as a loose piece
        check_part_link(brief, None, None)
        if brief.kind is ContentKind.OWN_MEDIA:
            # m-25019217: recorded from a publication (`creative.own_media`), never generated
            raise ValueError("an own-media piece is recorded from «Publicar», not generated")
        if request_key is not None:
            existing = self._repo.draft_id_for_request(tenant_id=tenant_id, request_key=request_key)
            if existing is not None:
                return existing
        if brief.kind is ContentKind.SHOT_VIDEO:
            # m-25129410: covers «Crear», `recreate` and any other caller, before the
            # style, the balance or a row
            from qualify_api.creative.parts import refuse_new_video_by_parts  # noqa: PLC0415

            refuse_new_video_by_parts()
        if not keeps_design and takes_brand_design(brief):
            require_style_choice(tenant_id, brand_id)
        received_middle = len(brief.media.clip_image_keys)
        if brief.media.character_scenes:
            # m-25128784: a Clip with a «Personajes» track is created with its scenes by
            # `character_scene.CharacterSceneService.create_clip_with_scenes` (switch,
            # daily cap, vistas previas, seconds) — never as a plain draft
            raise ValueError("a Clip with character scenes is created by its own service")
        if brief.media.clip_avatar_plan:
            # m-25119867: server-owned — only `clip_avatar.create_clip_with_blocks` plans; a
            # brief sent with one (by hand, or «Crearla otra vez» of such a Clip) is refused
            # with a stable code (PR 2)
            from qualify_api.creative.clip_avatar import (  # noqa: PLC0415
                RECREATE_FROM_EDITOR_CODE,
                RECREATE_FROM_EDITOR_TEXT,
                ClipAvatarRefused,
            )

            raise ClipAvatarRefused(
                RECREATE_FROM_EDITOR_CODE,
                RECREATE_FROM_EDITOR_TEXT,
                raw="a Clip's avatar blocks are planned by their own service",
            )
        brief = self._resolve_own_photo(tenant_id=tenant_id, brand_id=brand_id, brief=brief)
        inputs = self.new_draft_inputs(tenant_id=tenant_id, brand_id=brand_id, brief=brief)
        brief, price = inputs.brief, inputs.price
        voice_version, execution_version = inputs.voice_version, inputs.pipeline_version

        # the key only reaches repositories that know it (every other caller sends none)
        keyed: dict[str, UUID] = {"request_key": request_key} if request_key else {}
        try:
            draft_id = self._repo.insert_brief_and_draft(
                tenant_id=tenant_id,
                user_id=user_id,
                brief=brief,
                voice_profile_version=voice_version,
                pipeline_version=execution_version,
                **keyed,
            )
        except DuplicateDraftRequest as duplicate:
            # a concurrent call with the same key won the unique index: its draft is
            # ours, and its generation is already dispatched — never a second one
            return duplicate.draft_id
        if brief.media.own_photo_ref:
            self._lock_own_photo(
                tenant_id=tenant_id, brand_id=brand_id, draft_id=draft_id, brief=brief
            )
        if brief.kind is ContentKind.CLIP:
            # m-24820842 (draft 9808559f): a clip whose middle photo went missing — what
            # the form handed over and what the stored brief keeps, side by side
            logger.info(
                "draft %s: clip created with %d middle image(s) received, %d stored, "
                "frames: first %s, last %s, %d reference video(s)",
                draft_id,
                received_middle,
                len(brief.media.clip_image_keys),
                "yes" if brief.media.clip_first_frame_key else "no",
                "yes" if brief.media.clip_last_frame_key else "no",
                len(brief.media.clip_video_keys),
            )
        if price is not None and self._creations is not None:
            try:
                self._creations.charge(
                    tenant_id=tenant_id,
                    brand_id=brand_id,
                    draft_id=draft_id,
                    revision=1,
                    price=price,
                )
            except NotEnoughCreations:
                # a concurrent ask spent the last creations between the check and here:
                # the draft never generates (nothing paid), and the caller says why
                self._fail(
                    tenant_id=tenant_id,
                    draft_id=draft_id,
                    reason=FailureReason.NOT_ENOUGH_CREATIONS.value,
                )
                raise
        if self.dispatcher is not None:
            self.dispatcher.dispatch_generation(tenant_id=tenant_id, draft_id=draft_id)
        return draft_id

    def _own_photo_store(self) -> Any:
        store = self._own_photo_refs
        if store is None and isinstance(self._repo, PostgresContentRepository):
            from qualify_api.creative.media_refs import DbOwnPhotoRefs  # noqa: PLC0415

            store = DbOwnPhotoRefs()
        return store

    def _resolve_own_photo(
        self, *, tenant_id: UUID, brand_id: UUID, brief: ContentBrief
    ) -> ContentBrief:
        """m-25017286 «Usar mi foto»: the brief with the reference of its photo, resolved here
        from the file key (`media_refs.resolve_own_photo`) — never the caller's. Refused
        (`BrandReferenceError`) while the image layer is off for the business. Any other
        brief is returned as it is."""
        media = brief.media
        if brief.kind is not ContentKind.STATIC_FLYER or media.ad_mode is not AdImageMode.OWN_PHOTO:
            return brief
        from qualify_api.creative.brand_references import BrandReferenceError  # noqa: PLC0415
        from qualify_api.creative.image_pipeline.layer import layer_enabled  # noqa: PLC0415
        from qualify_api.creative.media_refs import OWN_PHOTO_OFF_TEXT, OwnPhotoGone  # noqa: PLC0415

        if not layer_enabled(tenant_id=tenant_id):
            # the text goes on the photo only through the layer and Remotion: refused here,
            # before a row or a creation, never a piece that fails after it was charged
            raise BrandReferenceError(OWN_PHOTO_OFF_TEXT)
        if not media.product_keys:
            raise OwnPhotoGone()
        store = self._own_photo_store()
        ref = (
            store.resolve(tenant_id=tenant_id, brand_id=brand_id, object_key=media.product_keys[0])
            if store is not None and media.product_keys
            else None
        )
        return brief.model_copy(update={"media": media.model_copy(update={"own_photo_ref": ref})})

    def _lock_own_photo(
        self, *, tenant_id: UUID, brand_id: UUID, draft_id: UUID, brief: ContentBrief
    ) -> None:
        """The draft's `piece_media_refs` row (ADR 49 §2.6): from now on the photo cannot be
        removed. A photo removed between the screen and here fails the draft before anything
        is charged or generated, and `OwnPhotoGone` tells the owner."""
        from qualify_api.creative.media_refs import OwnPhotoGone  # noqa: PLC0415

        store = self._own_photo_store()
        if store is None:
            return
        try:
            store.reference(
                tenant_id=tenant_id,
                brand_id=brand_id,
                draft_id=draft_id,
                ref=str(brief.media.own_photo_ref),
            )
        except OwnPhotoGone:
            self._fail(
                tenant_id=tenant_id,
                draft_id=draft_id,
                reason=FailureReason.ROUTE_BLOCKED_BY_POLICY.value,
            )
            raise

    def creations_balance(self, *, tenant_id: UUID, brand_id: UUID) -> CreationsBalance | None:
        """The month's «creaciones» (CREAR-5), or None when no quota is wired — or the
        business's plan sets no limit (`ilimitado`): the screens then say nothing about
        creations, exactly as with the quota switched off."""
        if self._creations is None:
            return None
        balance = self._creations.balance(tenant_id=tenant_id, brand_id=brand_id)
        return None if balance.unlimited else balance

    def given_back(
        self, *, tenant_id: UUID, draft_ids: Sequence[UUID]
    ) -> dict[UUID, GivenBack | None]:
        """m-25419930: what a piece stopped by the monthly limit may say it got back
        (`CreationsLedger.given_back`). Empty without a ledger: claim nothing."""
        if self._creations is None:
            return {}
        return self._creations.given_back(tenant_id=tenant_id, draft_ids=draft_ids)

    def recreate_price(self, *, tenant_id: UUID, draft_id: UUID) -> CreationPrice | None:
        """What «Crearla otra vez» of this piece would use — the same rule `recreate`
        charges with (a new piece from the same brief). None without a quota or a brief,
        or when the table does not price it."""
        if self._creations is None:
            return None
        record = self._repo.get_draft(tenant_id=tenant_id, draft_id=draft_id)
        if record is None:
            return None
        brief = self._repo.get_brief(tenant_id=tenant_id, brief_id=record.brief_id)
        if brief is None:
            return None
        from qualify_api.creative.brand_references import BrandReferenceError  # noqa: PLC0415

        try:
            prepare_new = getattr(self._media, "prepare_new_brief", None)
            if callable(prepare_new):
                kit = self._brand.kit(tenant_id=tenant_id, brand_id=brief.brand_id)
                if kit is not None:
                    brief = prepare_new(brief, kit)
            return weight_for(brief)
        except CreationNotOffered:
            return None
        except BrandReferenceError:
            # EF-13: a remake the producer would refuse before the copy (an effect
            # that no longer fits or was not measured on the model) has no price
            return None

    def regeneration_price(self, *, tenant_id: UUID, draft_id: UUID) -> CreationPrice | None:
        """What «Pedir otra versión» of this draft would use (CREAR-5) — the same rule
        `reject(regenerate=True)` charges with. None without a quota or a brief, or when
        the table does not price it."""
        if self._creations is None:
            return None
        record = self._repo.get_draft(tenant_id=tenant_id, draft_id=draft_id)
        if record is None:
            return None
        brief = self._repo.get_brief(tenant_id=tenant_id, brief_id=record.brief_id)
        if brief is None:
            return None
        from qualify_api.creative.brand_references import BrandReferenceError  # noqa: PLC0415

        try:
            prepare_new = getattr(self._media, "prepare_new_brief", None)
            if callable(prepare_new):
                kit = self._brand.kit(tenant_id=tenant_id, brand_id=brief.brand_id)
                if kit is not None:
                    brief = prepare_new(brief, kit)
            return weight_for(brief, redo=True)
        except CreationNotOffered:
            return None
        except BrandReferenceError:
            # EF-13: a remake the producer would refuse before the copy (an effect
            # that no longer fits or was not measured on the model) has no price
            return None

    def draft_for_request(self, *, tenant_id: UUID, request_key: UUID) -> UUID | None:
        """The draft created with `request_key`, if any — how a caller whose create was
        interrupted learns, without guessing, whether the draft (and its paid
        generation) exists."""
        return self._repo.draft_id_for_request(tenant_id=tenant_id, request_key=request_key)

    def preview_prompt(self, *, tenant_id: UUID, brand_id: UUID, brief: ContentBrief) -> bool:
        """Print the copy prompt this brief would send (`trace.copy_prompt`), before any
        row exists or any vendor is called (§ request 2026-10-06). Rendered exactly as
        `_generate` renders it, so the preview cannot drift from the real call. False
        when the brand lacks a kit or an active voice — what Generar would refuse on."""
        kit = self._brand.kit(tenant_id=tenant_id, brand_id=brand_id)
        voice = self._voice.active(tenant_id=tenant_id, brand_id=brand_id)
        if kit is None or voice is None:
            trace.prompt_unavailable(
                kind=brief.kind.value,
                missing=tuple(
                    name
                    for name, present in (
                        ("brand_kit", kit is not None),
                        ("voice_profile", voice is not None),
                    )
                    if not present
                ),
            )
            return False
        # m-24820842: sized like the real call (a talking video's script word budget)
        prepare_new = getattr(self._media, "prepare_new_brief", None)
        sizer = getattr(self._media, "preview_script_word_budget", None)
        if callable(prepare_new) and callable(sizer):
            from qualify_api.creative.brand_references import BrandReferenceError

            try:
                prepared = prepare_new(brief, kit)
            except BrandReferenceError:
                prepared = None
            words = sizer(tenant_id, prepared, kit) if prepared is not None else None
            if words is not None:
                brief = brief.model_copy(
                    update={"media": brief.media.model_copy(update={"script_word_budget": words})}
                )
        prompts = self._variant_prompts(
            tenant_id=tenant_id, brand_id=brand_id, kit=kit, voice=voice, brief=brief
        )
        trace.copy_prompt(
            draft_id=None,
            kind=brief.kind.value,
            chain=self._chain,
            variants=brief.variants_requested,
            system=prompts[0].stable_prefix,
            user=tuple(prompt.volatile_suffix for prompt in prompts),
        )
        return True

    def _variant_prompts(
        self,
        *,
        tenant_id: UUID,
        brand_id: UUID,
        kit: BrandKit,
        voice: BrandVoiceProfile,
        brief: ContentBrief,
        angle_offset: int = 0,
    ) -> tuple[RenderedPrompt, ...]:
        """One prompt per variant (§ request 2026-10-08): the same cached prefix, each
        suffix with its own angle and the brand's recent openings not to repeat."""
        context = self._brand_context(tenant_id, brand_id)
        recent = self._recent_openings(tenant_id, brand_id)
        return tuple(
            render_prompt(
                kit=kit,
                voice=voice,
                brief=brief,
                task=GenerationTask.COPY,
                context=context,
                variant=index,
                angle_offset=angle_offset,
                recent=recent,
            )
            for index in range(brief.variants_requested)
        )

    def _recent_openings(self, tenant_id: UUID, brand_id: UUID) -> tuple[str, ...]:
        """The brand's recent hooks and CTAs; never a reason to fail generation."""
        try:
            return self._repo.recent_openings(tenant_id=tenant_id, brand_id=brand_id)
        except Exception as exc:
            logger.warning("recent openings unreadable for %s: %s", brand_id, type(exc).__name__)
            return ()

    # -- generation ---------------------------------------------------------

    def _finish_generation(
        self, draft: DraftRecord, *, tries: int = _SETTLE_TRIES, **kwargs: Any
    ) -> None:
        """`finish_generation`, tried again when nothing of it was saved. `tries=1` inside a
        caller's unit of work: its connection is the one that broke, so only a new run can
        write it (in the queue, the next pass)."""
        if isinstance(self._repo, PostgresContentRepository):
            kwargs["expected_revision"] = draft.revision
        for left in range(tries - 1, -1, -1):
            try:
                return self._repo.finish_generation(**kwargs)
            except OutcomeNotSaved as exc:
                # nothing was written: the same write again, whole; in the queue the next
                # pass writes it from the saved steps, paying nothing again
                if not left:
                    raise CheckpointError("the outcome could not be saved") from exc

    def _settle_recorded(self, tenant_id: UUID, draft: DraftRecord, *, tries: int = 1) -> bool:
        """Settle this run's failure when it was recorded without its refund; whether there
        was one. Still unsaved, a queue run stays undone and the next pass settles it, and
        an inline one is left to the reaper."""
        if not isinstance(self._repo, PostgresContentRepository):
            return False
        for left in range(tries - 1, -1, -1):
            with tenant_unit_of_work(tenant_id) as session:
                settled = settle_recorded_failure(
                    session, draft_id=draft.id, revision=draft.revision
                )
            if settled is None:
                return False
            if settled:
                return True
            if not left and current_preparation() is not None:
                raise CheckpointError("the refund of a failed creation could not be saved")
        return True

    def run_generation(self, *, tenant_id: UUID, draft_id: UUID) -> None:
        """Generate the copy variants for a ``DRAFTING`` draft.

        IDEMPOTENT BY STATE: the first thing this method does is read the draft, and a
        draft past ``DRAFTING`` (or invisible to this tenant) is a no-op — which is what
        makes both Celery retries and the reaper safe. Every exit writes ``GENERATED``
        or a terminal ``FAILED`` with a typed reason; an unexpected exception becomes
        ``provider_error`` rather than a draft lying in ``DRAFTING`` forever (§7.4).

        Image: only the no-model routes are in MVP scope, and the template renderer is
        not wired in this slice — with no ``template_asset_key`` on the kit there is
        nothing to render, and a copy-only draft is legal.
        """
        draft = self._repo.get_draft(tenant_id=tenant_id, draft_id=draft_id)
        if draft is None or draft.status != DRAFTING:
            return
        execution = current_preparation()
        if execution is not None and execution.revision != draft.revision:
            return  # A superseded job never reads the current revision as its own request.
        if execution is not None:
            # m-25040499: a piece waiting for the render service stops here, before anything
            # is replayed, until its next try (at most one per 45 s, 10 minutes in all)
            from qualify_api.creative.image_pipeline.compose_run import (  # noqa: PLC0415
                raise_if_waiting,
            )

            raise_if_waiting(execution)

        if self._settle_recorded(tenant_id, draft):
            return  # it ended already: only its refund was missing, nothing runs again
        try:
            self._generate(tenant_id=tenant_id, draft=draft)
        except CheckpointError:
            raise
        except CopyRefused:
            self._fail(
                tenant_id=tenant_id,
                draft_id=draft_id,
                reason=FailureReason.REFUSAL.value,
                expected_revision=draft.revision,
            )
        except Exception:
            logger.exception("generation failed unexpectedly for draft %s", draft_id)
            self._fail(
                tenant_id=tenant_id,
                draft_id=draft_id,
                reason=FailureReason.PROVIDER_ERROR.value,
                expected_revision=draft.revision,
            )
        self._settle_recorded(tenant_id, draft, tries=_SETTLE_TRIES)
        self._refund_if_not_delivered(
            tenant_id=tenant_id, draft_id=draft_id, revision=draft.revision
        )

    def _tasks_of(self, tenant_id: UUID, draft: DraftRecord) -> tuple[VendorTaskRecord, ...]:
        """The vendor tasks of this draft's current revision (m-24852154); none without
        a store, or when they cannot be read (the run then starts afresh)."""
        from qualify_api.creative.pipeline import in_preparation

        if self._vendor_tasks is None or in_preparation():
            return ()
        try:
            return self._vendor_tasks.tasks(
                tenant_id=tenant_id, draft_id=draft.id, revision=draft.revision
            )
        except Exception:
            logger.exception("draft %s: vendor tasks unreadable", draft.id)
            return ()

    def _binding(
        self,
        tenant_id: UUID,
        draft: DraftRecord,
        tasks: Sequence[VendorTaskRecord],
        context: Mapping[str, Any],
    ) -> DraftVendorTasks | None:
        if self._vendor_tasks is None:
            return None
        return DraftVendorTasks(
            self._vendor_tasks,
            tenant_id=tenant_id,
            draft_id=draft.id,
            revision=draft.revision,
            pipeline_version=draft.pipeline_version,
            context=context,
            heartbeat=self._heartbeat(tenant_id, draft.id),
            existing=tasks,
        )

    def _settle_task(self, tenant_id: UUID, draft: DraftRecord, slot: str, verdict: str) -> None:
        if self._vendor_tasks is None:
            return
        try:
            self._vendor_tasks.settle(
                tenant_id=tenant_id,
                draft_id=draft.id,
                revision=draft.revision,
                slot=slot,
                status=verdict,
            )
        except Exception:
            logger.exception("draft %s: task %s not settled", draft.id, slot)

    @staticmethod
    def _resumed_copy(
        context: Mapping[str, Any],
    ) -> tuple[list[VariantWrite], list[UsageWrite], Decimal, bool]:
        """The copy an earlier run of this revision made, as it was recorded with its
        first vendor task — and the copy's spend, recorded now, once."""
        variants = [
            VariantWrite(
                ordinal=int(v["ordinal"]),
                copy=dict(v["copy"]),
                fidelity=dict(v["fidelity"]),
                model_id=str(v["model_id"]),
                model_revision=v.get("model_revision"),
            )
            for v in context.get("variants") or ()
        ]
        usage = [
            UsageWrite(
                provider=str(u["provider"]),
                model_id=str(u["model_id"]),
                unit=str(u["unit"]),
                input_tokens=int(u["input_tokens"]),
                output_tokens=int(u["output_tokens"]),
                cache_read_tokens=int(u["cache_read_tokens"]),
                cache_creation_tokens=int(u["cache_creation_tokens"]),
                cost_usd=Decimal(str(u["cost_usd"])),
                paid_by=str(u["paid_by"]),
                pricing_table_version=str(u["pricing_table_version"]),
                pieces=int(u.get("pieces") or 0),
            )
            for u in context.get("copy_usage") or ()
        ]
        spent = Decimal(str(context.get("copy_spent_usd") or "0"))
        any_passed = any(v.fidelity.get("passed") for v in variants)
        return variants, usage, spent, any_passed

    def _sweep(self, tenant_id: UUID) -> None:
        """What every read of the drafts runs first (§7.4): the reaper, then the drafts
        whose vendor task outlived its thread are handed to a run that resumes them
        (m-24852154, `claim_waiting_drafts`). Never a reason to fail the read."""
        reap_stale_drafts(tenant_id=tenant_id)
        if (
            self._vendor_tasks is None
            or self.dispatcher is None
            or isinstance(self.dispatcher, QueueDispatcher)
        ):
            return
        try:
            claimed = claim_waiting_drafts(tenant_id=tenant_id)
        except Exception:
            logger.exception("tenant %s: waiting drafts not claimed", tenant_id)
            return
        for draft_id in claimed:
            logger.info("draft %s: resuming its vendor task", draft_id)
            self.dispatcher.dispatch_generation(tenant_id=tenant_id, draft_id=draft_id)

    def _waiting(self, tenant_id: UUID, details: Sequence[DraftDetail]) -> frozenset[UUID]:
        drafting = [d.id for d in details if d.status == DRAFTING]
        if self._vendor_tasks is None or not drafting:
            return frozenset()
        try:
            return self._vendor_tasks.waiting(tenant_id=tenant_id, draft_ids=drafting)
        except Exception:
            logger.exception("tenant %s: waiting drafts unreadable", tenant_id)
            return frozenset()

    def preview_states(
        self, *, tenant_id: UUID, drafts: Iterable[DraftRecord | DraftDetail]
    ) -> PreviewStates:
        """m-25419940: which of `drafts` recovers a paid video, or lost it and was given
        back (`preview_recovery.preview_states`): one query, and only when one of them is
        `drafting` or `failed`. Never a reason to fail the read."""
        ids = [d.id for d in drafts if d.status in (DRAFTING, FAILED)]
        if not ids or not isinstance(self._repo, PostgresContentRepository):
            return PreviewStates()
        try:
            with tenant_session(tenant_id) as session:
                return preview_states(session, ids)
        except Exception:
            logger.exception("tenant %s: preview recovery unreadable", tenant_id)
            return PreviewStates()

    def _with_previews(
        self, tenant_id: UUID, details: dict[UUID, DraftDetail]
    ) -> dict[UUID, DraftDetail]:
        states = self.preview_states(tenant_id=tenant_id, drafts=details.values())
        return {
            draft_id: replace(
                detail,
                recovering=draft_id in states.recovering,
                preview_refunded=draft_id in states.lost_refunded,
            )
            for draft_id, detail in details.items()
        }

    def _heartbeat(self, tenant_id: UUID, draft_id: UUID) -> Callable[[], None] | None:
        """The draft's progress stamp as a no-argument callable, or None when this
        service was wired without one."""
        progress = self._progress
        if progress is None:
            return None
        return lambda: progress(tenant_id, draft_id)

    def _refund_if_not_delivered(self, *, tenant_id: UUID, draft_id: UUID, revision: int) -> None:
        """CREAR-5: a generation that failed — the vendor, moderation, a refusal — or a
        regeneration that kept the previous version gives its creations back.

        With the database the refund is already written with the failure
        (`give_back_undelivered`) and this call turns nothing: it is what the in-memory
        repository, or a ledger that is not the database's, relies on. So an error here is
        logged, never a reason to break the run."""
        if self._creations is None:
            return
        try:
            after = self._repo.get_draft(tenant_id=tenant_id, draft_id=draft_id)
            if after is None:
                return
            kept = after.status == GENERATED and (after.failure_detail or "").startswith(
                KEPT_PREVIOUS_PREFIX
            )
            if after.status == FAILED or kept:
                self._creations.refund(
                    tenant_id=tenant_id,
                    draft_id=draft_id,
                    revision=revision,
                    reason=after.failure_reason or "kept_previous_version",
                )
            if after.status == FAILED and after.parent_draft_id is None and after.try_key is None:
                # m-25205601 (D7): a failed try gave back its own vista previa above; the
                # «Clip fallido» gives-back never apply to it (it is no Clip)
                self._give_back_previews_of_failed_clip(tenant_id, after)
        except Exception:
            logger.exception("draft %s: creations refund failed", draft_id)

    def _give_back_previews_of_failed_clip(self, tenant_id: UUID, clip: DraftRecord) -> None:
        """m-25142725, m-25389799, m-25420979: a Clip that failed for any reason gives back
        the vistas previas of its character scenes, AI parts and avatar blocks, only for
        what the owner never got
        (`refund_clip_previews_in_session`, where the rule lives), in one transaction and
        never an approval charge. Without a database the injected stores are read and the
        same rule applied. Idempotent: only a row still charged turns."""
        if isinstance(self._repo, PostgresContentRepository):
            from qualify_api.creative.creations import (  # noqa: PLC0415
                refund_clip_previews_in_session,
            )

            with tenant_session(tenant_id) as session:
                refund_clip_previews_in_session(
                    session, clip.id, clip.failure_reason or "clip_failed", ai_parts=True
                )
            return
        self._give_back_scenes_of_failed_clip(tenant_id, clip)
        self._give_back_ai_parts_of_failed_clip(tenant_id, clip)
        self._give_back_avatars_of_failed_clip(tenant_id, clip)

    def _give_back_ai_parts_of_failed_clip(self, tenant_id: UUID, clip: DraftRecord) -> None:
        """`_give_back_previews_of_failed_clip` without a database: the AI parts."""
        store = self._clip_ai_parts_store
        if store is None:
            return
        rows = store.parts_of(tenant_id=tenant_id, clip_id=clip.id)
        children = [(row.id, row.revision) for row in rows]
        self._give_back_parts(
            tenant_id,
            self._never_got(tenant_id, clip, children),
            clip.failure_reason or "clip_failed",
        )

    def _give_back_scenes_of_failed_clip(self, tenant_id: UUID, clip: DraftRecord) -> None:
        """`_give_back_previews_of_failed_clip` without a database: the character scenes."""
        store = self._character_scene_store
        if store is None:
            return
        rows = store.scene_rows(tenant_id=tenant_id, clip_id=clip.id)
        children = [(row.id, row.revision) for row in rows]
        self._give_back_parts(
            tenant_id,
            self._never_got(tenant_id, clip, children),
            clip.failure_reason or "clip_failed",
        )

    def _give_back_avatars_of_failed_clip(self, tenant_id: UUID, clip: DraftRecord) -> None:
        """`_give_back_previews_of_failed_clip` without a database: the avatar blocks."""
        store = self._clip_avatar_store
        if store is None:
            return
        children = [
            (child.id, child.revision)
            for row in store.blocks_of(tenant_id=tenant_id, clip_id=clip.id)
            if (child := self._repo.get_draft(tenant_id=tenant_id, draft_id=row.id))
        ]
        self._give_back_parts(
            tenant_id,
            self._never_got(tenant_id, clip, children),
            clip.failure_reason or "clip_failed",
        )

    def _never_got(
        self, tenant_id: UUID, clip: DraftRecord, children: Sequence[tuple[UUID, int]]
    ) -> list[tuple[UUID, int]]:
        """The rule of `refund_clip_previews_in_session` without a database: of a failed
        Clip's `children` (each at its current revision), every one when it never delivered
        a version; else only those `failed` there, which can no longer deliver it."""
        if clip.active_version_id is None:
            return list(children)
        never: list[tuple[UUID, int]] = []
        for child_id, revision in children:
            child = self._repo.get_draft(tenant_id=tenant_id, draft_id=child_id)
            if child is not None and child.status == FAILED and child.revision == revision:
                never.append((child_id, revision))
        return never

    def _brand_context(self, tenant_id: UUID, brand_id: UUID) -> BrandContext | None:
        """The business context for the prompt; never a reason to fail generation."""
        if self._context is None:
            return None
        try:
            return self._context.context(tenant_id=tenant_id, brand_id=brand_id)
        except Exception as exc:
            logger.warning("brand context unreadable for %s: %s", brand_id, type(exc).__name__)
            return None

    def _clip_plan_ready(
        self, tenant_id: UUID, draft: DraftRecord, brief: ContentBrief
    ) -> tuple[DraftRecord, ContentBrief] | None:
        """m-25119867: a Clip with avatar blocks still in its plan. Every block made →
        the Clip gets ONE new brief with their videos as stretches (texts and effects
        moved to their real lengths) and is made from it. Otherwise it waits: its sign of
        life is stamped and `ClipBlocksWait` (a `LocalVideoWait`) leaves the worker's run
        not done, nothing read past the blocks, written or paid; a block that would pass
        the 60 s is marked refused (`clip_too_long`) on a new brief first, and a failure
        seen for the first time is stamped (`failed_at`). PR 2 (ADR 50 §11 P2): once the
        owner's 72 h after the latest failure ran out, the Clip fails
        (`avatar_block_failed`) and None is returned — the run settles it and gives its
        creations back. Every write is fenced by the run's lease and the Clip's revision."""
        from qualify_api.creative.clip_avatar import (  # noqa: PLC0415
            AVATAR_BLOCK_FAILED,
            AVATAR_BLOCK_FAILED_TEXT,
            ClipBlocksWait,
            PlanExpired,
            PlanReady,
            PlanRefused,
            PostgresClipAvatarStore,
            plan_gate,
        )

        store = self._clip_avatar_store
        if store is None:
            if not isinstance(self._repo, PostgresContentRepository):
                raise RuntimeError("a Clip waiting for avatar blocks needs the blocks' store")
            store = PostgresClipAvatarStore()
        verdict = plan_gate(
            tenant_id=tenant_id,
            clip_id=draft.id,
            brief=brief,
            store=store,
            now=self._clip_avatar_clock(),
        )
        if isinstance(verdict, PlanExpired):
            try:
                self._fail_waiting_clip(
                    tenant_id, draft, reason=AVATAR_BLOCK_FAILED, detail=AVATAR_BLOCK_FAILED_TEXT
                )
            except CheckpointError:
                raise
            except Exception as exc:
                # the failure and its give-backs are ONE write: rolled back together
                raise CheckpointError("the Clip's failure and its give-backs") from exc
            logger.info("clip %s: its owner chose nothing for a failed avatar; failed", draft.id)
            return None
        if isinstance(verdict, PlanReady):
            fresh, made_from = self._replace_clip_brief(tenant_id, draft, verdict.brief)
            # rule 6: the brief the owner sent stays (estimated times); this log says
            # how many texts and effects moved to the blocks' real lengths, or were cut
            logger.info(
                "clip %s: its avatar blocks are made; assembled now (%d moved, %d dropped)",
                draft.id,
                verdict.moved,
                verdict.dropped,
            )
            return fresh, made_from
        if isinstance(verdict, PlanRefused):
            # a made block the Clip cannot take (over 60 s), or a failure seen for the
            # first time: kept on the plan, so the screen shows it and the owner's 72 h
            # run from it; the Clip waits for the owner. m-25120319: failures seen for
            # the first time, or a block refused as too long, stage ONE email in that
            # same write (one per Clip and pass: per `failed_at`)
            failures: tuple[Any, ...] = ()
            if verdict.code in ("failure_seen", "clip_too_long"):
                from qualify_api.creative.clip_avatar_mail import (  # noqa: PLC0415
                    mailable_failures,
                )

                failures = mailable_failures(verdict.seen)
            self._replace_clip_brief(tenant_id, draft, verdict.brief, failures=failures)
        beat = self._heartbeat(tenant_id, draft.id)
        if beat is not None:
            beat()
        raise ClipBlocksWait(f"clip {draft.id} waits for its avatar blocks ({verdict.reason})")

    def _clip_ai_parts_ready(
        self, tenant_id: UUID, draft: DraftRecord, brief: ContentBrief
    ) -> tuple[DraftRecord, ContentBrief] | None:
        """m-25129406 (ADR 50 §13): a Clip with «parte con IA» blocks. Every part made →
        the Clip gets ONE new brief with their videos as stretches (×1, the interval the
        join keeps; texts and effects moved to the real lengths) and is made from it, once.
        Otherwise it waits: its sign of life is stamped and `ClipBlocksWait` leaves the
        worker's run not done — nothing written or paid. m-25129407: a part that failed
        keeps it waiting for the owner's choice (§11's 72 h); a broken part, or the owner's
        time run out, makes it fail (`verdict.reason`) and None is returned: the vistas
        previas of its parts come back in the same write (`_fail_clip_giving_back`), the
        Clip's creations with the run's own refund. A MADE Clip assembled again
        (`plays_ai_parts`) waits for a part made again and plays each part's active version
        (`clip_ai_parts.refresh_gate`). The wait and the assembly after it write no charge
        row: they never count in the day's local cap (§13.5)."""
        from qualify_api.creative.clip_ai_parts import (  # noqa: PLC0415
            AiPartsFailed,
            AiPartsReady,
            PostgresAiPartsStore,
            ai_parts_gate,
            has_ai_part_blocks,
        )
        from qualify_api.creative.clip_avatar import ClipBlocksWait  # noqa: PLC0415

        store = self._clip_ai_parts_store
        if store is None:
            if not isinstance(self._repo, PostgresContentRepository):
                if not has_ai_part_blocks(brief):
                    return draft, brief  # a made Clip without a parts' store: as it is
                raise RuntimeError("a Clip waiting for its AI parts needs the parts' store")
            store = PostgresAiPartsStore()
        verdict = ai_parts_gate(
            tenant_id=tenant_id,
            clip_id=draft.id,
            brief=brief,
            store=store,
            now=self._clip_avatar_clock(),
            # m-25112921: a mixed Clip whose owner removed its last avatar while it waits is
            # here with a derived brief and AI blocks, never made: not «a part added»
            made=draft.active_version_id is not None,
        )
        if isinstance(verdict, AiPartsFailed):
            self._fail_clip_giving_back(
                tenant_id,
                draft,
                reason=verdict.reason,
                detail=verdict.detail,
                parts=verdict.parts,
            )
            logger.info(
                "clip %s: an AI part failed; failed, %d vista(s) previa(s) given back",
                draft.id,
                len(verdict.parts),
            )
            return None
        if isinstance(verdict, AiPartsReady):
            if not verdict.changed:
                return draft, brief  # m-25129407: every part at its active version
            # m-25400156: before the brief — a pass cut short computes and writes it again
            for asset_id, wish in verdict.wishes:
                store.set_cut_wish(tenant_id=tenant_id, asset_id=asset_id, wish=wish)
            fresh, made_from = self._replace_clip_brief(tenant_id, draft, verdict.brief)
            logger.info(
                "clip %s: its %d AI part(s) are made; assembled now (%d moved, %d dropped)",
                draft.id,
                verdict.parts,
                verdict.moved,
                verdict.dropped,
            )
            return fresh, made_from
        if verdict.reason == "part_failed" and verdict.failed:
            self._stage_ai_part_mail(tenant_id, draft, verdict.failed)
        beat = self._heartbeat(tenant_id, draft.id)
        if beat is not None:
            beat()
        raise ClipBlocksWait(f"clip {draft.id} waits for its AI parts ({verdict.reason})")

    def _fail_clip_giving_back(
        self,
        tenant_id: UUID,
        draft: DraftRecord,
        *,
        reason: str,
        detail: str,
        parts: Sequence[Any],
    ) -> None:
        """A waiting Clip fails and the vistas previa of its AI parts (`parts`: all of them,
        or only what can no longer be delivered when the Clip had delivered a version,
        m-25389799) come back in the SAME write (ADR 50 §13, §14.4; the avatars were charged
        nothing).
        The failure and every give-back are ONE write: rolled back together, the run is
        tried again — never a Clip failed some other way with its parts' vistas previas
        kept (review of m-25129406)."""
        try:
            self._fail_waiting_clip(
                tenant_id,
                draft,
                reason=reason,
                detail=detail,
                give_back=[(part.id, part.revision) for part in parts],
                stop_children=True,
            )
        except CheckpointError:
            raise
        except Exception as exc:
            raise CheckpointError("the Clip's failure and its give-backs") from exc

    def _clip_children_ready(
        self, tenant_id: UUID, draft: DraftRecord, brief: ContentBrief
    ) -> tuple[DraftRecord, ContentBrief] | None:
        """m-25112921 (ADR 50 §14.3): a Clip with avatar blocks AND «parte con IA» blocks
        in the same first «Crear». Each pass evaluates `plan_gate` and `ai_parts_gate` on
        the SAME brief, with ONE sign of life and ONE `ClipBlocksWait`; nothing is written
        for the wait but what each gate stamps (a failure seen for the first time).
        Each kind keeps its own 72 h and the Clip fails when the first one runs out —
        `avatar_block_failed`, or `ai_part_failed` / `ai_part_expired` — with the vistas
        previas of its parts given back in that write (`_fail_clip_giving_back`; the avatars
        were charged nothing). Both kinds ready → ONE new brief and ONE assembly:
        `fit_plan` first (the avatars' real lengths), then `resolve` on ITS result (the
        parts' videos; it drops removed parts, which shifts every `at`). ONE email per pass
        for the failures the pass saw, of either kind (`_replace_clip_brief`)."""
        from qualify_api.creative.clip_ai_parts import (  # noqa: PLC0415
            AiPartsFailed,
            AiPartsReady,
            PostgresAiPartsStore,
            ai_parts_gate,
            is_added_part_brief,
            resolve,
        )
        from qualify_api.creative.clip_avatar import (  # noqa: PLC0415
            AVATAR_BLOCK_FAILED,
            AVATAR_BLOCK_FAILED_TEXT,
            ClipBlocksWait,
            PlanExpired,
            PlanReady,
            PlanRefused,
            PostgresClipAvatarStore,
            plan_gate,
        )

        postgres = isinstance(self._repo, PostgresContentRepository)
        avatar_store = self._clip_avatar_store
        parts_store = self._clip_ai_parts_store
        if avatar_store is None or parts_store is None:
            if not postgres:
                raise RuntimeError(
                    "a Clip waiting for avatar blocks and AI parts needs both stores"
                )
            avatar_store = avatar_store or PostgresClipAvatarStore()
            parts_store = parts_store or PostgresAiPartsStore()
        now = self._clip_avatar_clock()  # ONE moment: the stamps and the email share it
        plan = plan_gate(
            tenant_id=tenant_id, clip_id=draft.id, brief=brief, store=avatar_store, now=now
        )
        parts = ai_parts_gate(
            tenant_id=tenant_id,
            clip_id=draft.id,
            brief=brief,
            store=parts_store,
            now=now,
            made=draft.active_version_id is not None,
        )
        if isinstance(plan, PlanExpired):
            self._fail_clip_giving_back(
                tenant_id,
                draft,
                reason=AVATAR_BLOCK_FAILED,
                detail=AVATAR_BLOCK_FAILED_TEXT,
                parts=parts_store.parts_of(tenant_id=tenant_id, clip_id=draft.id),
            )
            logger.info("clip %s: its owner chose nothing for a failed avatar; failed", draft.id)
            return None
        if isinstance(parts, AiPartsFailed):
            self._fail_clip_giving_back(
                tenant_id, draft, reason=parts.reason, detail=parts.detail, parts=parts.parts
            )
            logger.info(
                "clip %s: an AI part failed; failed, %d vista(s) previa(s) given back",
                draft.id,
                len(parts.parts),
            )
            return None
        if isinstance(plan, PlanReady) and isinstance(parts, AiPartsReady):
            added = is_added_part_brief(brief, made=draft.active_version_id is not None)
            resolved = resolve(plan.brief, parts.videos, added=added)
            for asset_id, wish in resolved.wishes:  # m-25400156
                parts_store.set_cut_wish(tenant_id=tenant_id, asset_id=asset_id, wish=wish)
            fresh, made_from = self._replace_clip_brief(tenant_id, draft, resolved.brief)
            logger.info(
                "clip %s: its avatar blocks and %d AI part(s) are made; assembled now "
                "(%d moved, %d dropped)",
                draft.id,
                parts.parts,
                plan.moved + resolved.moved,
                plan.dropped + resolved.dropped,
            )
            return fresh, made_from
        failed = (
            getattr(parts, "failed", ()) if getattr(parts, "reason", "") == "part_failed" else ()
        )
        if isinstance(plan, PlanRefused):
            failures: tuple[Any, ...] = ()
            if plan.code in ("failure_seen", "clip_too_long"):
                from qualify_api.creative.clip_avatar_mail import (  # noqa: PLC0415
                    mailable_failures,
                )

                failures = mailable_failures(plan.seen)
            # the avatars' stamp and the parts' failures of this pass: ONE email
            self._replace_clip_brief(
                tenant_id, draft, plan.brief, failures=failures, ai_failed=failed, moment=now
            )
        elif failed:
            self._stage_ai_part_mail(tenant_id, draft, failed)
        beat = self._heartbeat(tenant_id, draft.id)
        if beat is not None:
            beat()
        raise ClipBlocksWait(
            f"clip {draft.id} waits for its avatar blocks ({getattr(plan, 'reason', 'ready')}) "
            f"and its AI parts ({getattr(parts, 'reason', 'ready')})"
        )

    def _stage_ai_part_mail(
        self, tenant_id: UUID, draft: DraftRecord, failed: Sequence[Any]
    ) -> None:
        """m-25142979: the Clip waits for its owner because AI parts failed — ONE email for
        the parts no email was staged for yet (by (part, revision)), in a write fenced as
        `_replace_clip_brief` is (the run's lease, the Clip still `drafting` at the same
        revision and brief); the sender in the worker's mail chore sends it after this
        commits. Never a reason to stop the Clip's wait: anything that goes wrong is
        logged (ids and the error's type) and the next pass tries again — nothing was
        staged, so nothing is lost and nothing is sent twice."""
        from qualify_api.creative.clip_avatar_mail import (  # noqa: PLC0415
            PostgresAvatarFailureOutbox,
            ai_parts_mail_on,
            mailable_ai_part_failures,
        )

        if not ai_parts_mail_on():
            return
        outbox = self._clip_failure_outbox
        repo = self._repo
        postgres = isinstance(repo, PostgresContentRepository)
        if outbox is None:
            if not postgres:
                return
            outbox = PostgresAvatarFailureOutbox()
        moment = self._clip_avatar_clock()
        try:
            if postgres:
                from qualify_shared.db.session import tenant_unit_of_work  # noqa: PLC0415

                from qualify_api.creative.pipeline import PipelineStore  # noqa: PLC0415

                run = current_preparation()
                with tenant_unit_of_work(tenant_id) as session:
                    if run is not None:
                        PipelineStore().fence(session, run)
                    row = session.execute(
                        text("""
                        SELECT d.status, d.revision, d.brief_id, b.created_by
                        FROM content_drafts d JOIN content_briefs b ON b.id = d.brief_id
                        WHERE d.id = :d FOR UPDATE OF d
                    """),
                        {"d": draft.id},
                    ).first()
                    if (
                        row is None
                        or str(row.status) != DRAFTING
                        or int(row.revision) != draft.revision
                        or row.brief_id != draft.brief_id
                    ):
                        return  # the Clip moved: the next pass reads it again
                    mailed = outbox.mailed_ai_parts(session, tenant_id=tenant_id, clip_id=draft.id)
                    failures = mailable_ai_part_failures(failed, mailed, moment)
                    if failures:
                        outbox.stage(
                            session,
                            tenant_id=tenant_id,
                            clip_id=draft.id,
                            user_id=row.created_by,
                            failures=failures,
                        )
            else:
                mailed = outbox.mailed_ai_parts(None, tenant_id=tenant_id, clip_id=draft.id)
                failures = mailable_ai_part_failures(failed, mailed, moment)
                if failures:
                    outbox.stage(
                        None,
                        tenant_id=tenant_id,
                        clip_id=draft.id,
                        user_id=UUID(int=0),
                        failures=failures,
                    )
        except CheckpointError:
            raise  # the run lost its lease: never write past it
        except Exception as exc:
            logger.warning(
                "clip %s: AI part failure email not staged error_type=%s",
                draft.id,
                type(exc).__name__,
            )

    def _fail_waiting_clip(
        self,
        tenant_id: UUID,
        draft: DraftRecord,
        *,
        reason: str,
        detail: str,
        give_back: Sequence[tuple[UUID, int]] = (),
        stop_children: bool = False,
    ) -> None:
        """A waiting Clip fails (`generate_fail`) with the owner's words, in a transaction
        fenced as `_replace_clip_brief` is (still `drafting`, same revision). Its own
        creations come back in that same transaction; a failed Clip's blocks owe no
        seconds (P6).
        m-25389799, m-25420979: the vistas previas of its character scenes and avatar blocks
        come back in the SAME transaction. m-25129406: `stop_children` — its children still
        being made fail with it and their jobs not sent yet are cancelled, and its AI parts'
        vistas previas come back, in that same transaction. All only for what the owner
        never got
        (`refund_clip_previews_in_session`). `give_back` — (draft, revision) of the children
        to give back where there is no database; with one, the helper reads them itself, so
        the list never refunds around its rule."""
        repo = self._repo
        new_status = apply_transition(DRAFTING, DraftTrigger.GENERATE_FAIL, failure_reason=reason)
        if isinstance(repo, PostgresContentRepository):
            from qualify_shared.db.session import tenant_unit_of_work  # noqa: PLC0415

            from qualify_api.creative.pipeline import PipelineStore  # noqa: PLC0415

            run = current_preparation()
            with tenant_unit_of_work(tenant_id) as session:
                if run is not None:
                    PipelineStore().fence(session, run)
                # NO KEY: a settling child must still be able to reference its Clip
                # (`refund_clip_previews_in_session`)
                row = session.execute(
                    text("""
                    SELECT status, revision, brief_id FROM content_drafts
                    WHERE id = :d FOR NO KEY UPDATE
                """),
                    {"d": draft.id},
                ).first()
                # «Intentar de nuevo» changes the Clip's brief, not its revision: a retry
                # between this pass's read and its write keeps the Clip waiting
                if (
                    row is None
                    or str(row.status) != DRAFTING
                    or int(row.revision) != draft.revision
                    or row.brief_id != draft.brief_id
                ):
                    raise CheckpointError("the Clip moved while it was failed")
                session.execute(
                    text("""
                    UPDATE content_drafts SET status = :s, failure_reason = :r,
                        failure_detail = :t, updated_at = now()
                    WHERE id = :d
                """),
                    {"s": new_status, "r": reason, "t": detail, "d": draft.id},
                )
                if stop_children:
                    # m-25129406: no Clip will use its parts any more — the ones still
                    # being made stop (a «Sigue a la anterior» waiting for a failed part
                    # would otherwise wait for good), and their jobs not sent to the vendor
                    # yet are cancelled; one already sent finishes on its own, unpaid by
                    # the owner (its vista previa is given back below)
                    session.execute(
                        text("""
                        UPDATE creative_jobs j SET status = 'cancelled', finished_at = now()
                        FROM content_drafts c
                        WHERE c.parent_draft_id = :d AND c.status = 'drafting'
                          AND j.draft_id = c.id AND j.status = 'queued'
                          AND j.vendor_task_id IS NULL
                    """),
                        {"d": draft.id},
                    )
                    session.execute(
                        text("""
                        UPDATE content_drafts SET status = :s, failure_reason = :r,
                            failure_detail = :t, updated_at = now()
                        WHERE parent_draft_id = :d AND status = 'drafting'
                    """),
                        {"s": new_status, "r": reason, "t": detail, "d": draft.id},
                    )
                    # m-25205601 (D15): a loose «Sigue a la anterior» try waiting for one of
                    # them is woken (it fails and gives its vista previa back)
                    from qualify_api.creative.part_extend import release_followers_of_clip_parts

                    release_followers_of_clip_parts(session, draft.id)
                if self._creations is not None:
                    # review of m-25354788: the revisions to give back are read HERE, under
                    # the children's lock — an «Intentar de nuevo» that charged r+1 before
                    # this write would otherwise keep its charge (the caller read r). The
                    # scenes' come back whatever `stop_children` says (m-25389799); the AI
                    # parts' only when their Clip stops them
                    from qualify_api.creative.creations import (  # noqa: PLC0415
                        refund_clip_previews_in_session,
                        refund_in_session,
                    )

                    refund_in_session(session, ((draft.id, draft.revision),), reason)
                    refund_clip_previews_in_session(
                        session, draft.id, reason, ai_parts=stop_children
                    )
            return
        now = repo.get_draft(tenant_id=tenant_id, draft_id=draft.id)
        if (
            now is None
            or now.status != DRAFTING
            or now.revision != draft.revision
            or now.brief_id != draft.brief_id
        ):
            raise CheckpointError("the Clip moved while it was failed")
        repo.update_status(
            tenant_id=tenant_id, draft_id=draft.id, new_status=new_status, failure_reason=reason
        )
        drafts = getattr(repo, "drafts", None)
        if isinstance(drafts, dict) and draft.id in drafts:
            from dataclasses import replace as _replace  # noqa: PLC0415

            drafts[draft.id] = _replace(drafts[draft.id], failure_detail=detail)
            if stop_children:
                for child_id, child in list(drafts.items()):
                    if child.parent_draft_id == draft.id and child.status == DRAFTING:
                        drafts[child_id] = _replace(
                            child, status=new_status, failure_reason=reason, failure_detail=detail
                        )
        self._give_back_parts(tenant_id, self._never_got(tenant_id, now, give_back), reason)

    def _give_back_parts(
        self, tenant_id: UUID, parts: Sequence[tuple[UUID, int]], reason: str
    ) -> None:
        """m-25129406: the vistas previas of a failed Clip's children, back to the month,
        where there is no database (the caller already applied `_never_got`). Idempotent —
        the ledger gives back only a row still charged."""
        if self._creations is None:
            return
        for part_id, revision in parts:
            self._creations.refund(
                tenant_id=tenant_id, draft_id=part_id, revision=revision, reason=reason
            )

    def _replace_clip_brief(
        self,
        tenant_id: UUID,
        draft: DraftRecord,
        brief: ContentBrief,
        *,
        failures: Sequence[Any] = (),
        ai_failed: Sequence[Any] = (),
        moment: datetime | None = None,
    ) -> tuple[DraftRecord, ContentBrief]:
        """The Clip's new brief, in a transaction fenced by the worker's lease and the
        Clip's row (still `drafting`, same revision) — never a second writer. The brief
        the owner sent stays as the record of what he asked for, and the new one points
        to it (`media.derived_from_brief_id`, provenance). The Clip as it reads now, and
        the brief as written. m-25120319: `failures` (avatars whose `failed_at` this
        brief stamps) stage their emails in the SAME transaction — the stamp and the
        email commit together, or neither does. m-25112921: `ai_failed` — the failed AI
        parts the same pass saw (`moment` is the pass's moment, the avatars' `failed_at`):
        the parts no email was staged for yet join `failures` in the SAME staging, so a
        Clip whose avatars and parts failed together gets ONE email."""
        outbox = self._clip_failure_outbox
        if (
            (failures or ai_failed)
            and outbox is None
            and isinstance(self._repo, PostgresContentRepository)
        ):
            from qualify_api.creative.clip_avatar_mail import (  # noqa: PLC0415
                PostgresAvatarFailureOutbox,
            )

            outbox = PostgresAvatarFailureOutbox()
        origin = brief.media.derived_from_brief_id or draft.brief_id
        brief = brief.model_copy(
            update={"media": brief.media.model_copy(update={"derived_from_brief_id": origin})}
        )
        repo = self._repo
        if isinstance(repo, PostgresContentRepository):
            from qualify_shared.db.session import tenant_unit_of_work  # noqa: PLC0415

            from qualify_api.creative.pipeline import PipelineStore  # noqa: PLC0415

            run = current_preparation()
            with tenant_unit_of_work(tenant_id) as session:
                if run is not None:
                    PipelineStore().fence(session, run)
                row = session.execute(
                    text("""
                    SELECT d.status, d.revision, d.brief_id, b.created_by
                    FROM content_drafts d JOIN content_briefs b ON b.id = d.brief_id
                    WHERE d.id = :d FOR UPDATE OF d
                """),
                    {"d": draft.id},
                ).first()
                # PR 2: «Intentar de nuevo» may have changed the plan meanwhile — never
                # written over with a brief read before it
                if (
                    row is None
                    or str(row.status) != DRAFTING
                    or int(row.revision) != draft.revision
                    or row.brief_id != draft.brief_id
                ):
                    raise CheckpointError("the Clip moved while its avatar blocks were placed")
                repo.replace_brief(
                    tenant_id=tenant_id, draft_id=draft.id, user_id=row.created_by, brief=brief
                )
                if (failures or ai_failed) and outbox is not None:
                    staged = self._with_ai_part_failures(
                        outbox, session, tenant_id, draft, failures, ai_failed, moment
                    )
                    if staged:
                        outbox.stage(
                            session,
                            tenant_id=tenant_id,
                            clip_id=draft.id,
                            user_id=row.created_by,
                            failures=staged,
                        )
        else:
            repo.replace_brief(  # type: ignore[attr-defined]
                tenant_id=tenant_id, draft_id=draft.id, user_id=UUID(int=0), brief=brief
            )
            if (failures or ai_failed) and outbox is not None:
                staged = self._with_ai_part_failures(
                    outbox, None, tenant_id, draft, failures, ai_failed, moment
                )
                if staged:
                    outbox.stage(
                        None,
                        tenant_id=tenant_id,
                        clip_id=draft.id,
                        user_id=UUID(int=0),
                        failures=staged,
                    )
        fresh = repo.get_draft(tenant_id=tenant_id, draft_id=draft.id)
        if fresh is None:
            raise UnknownDraft(str(draft.id))
        return fresh, brief

    def _with_ai_part_failures(
        self,
        outbox: Any,
        session: Any,
        tenant_id: UUID,
        draft: DraftRecord,
        failures: Sequence[Any],
        ai_failed: Sequence[Any],
        moment: datetime | None,
    ) -> tuple[Any, ...]:
        """m-25112921: `failures` (avatars) plus the failed AI parts of the same pass that
        no email was staged for yet (by (part, revision), read inside the Clip's fenced
        write), stamped with the pass's `moment` — what `outbox.stage` groups into ONE
        email (`clip_avatar_mail.mail_groups`)."""
        if not ai_failed:
            return tuple(failures)
        from qualify_api.creative.clip_avatar_mail import mailable_ai_part_failures  # noqa: PLC0415

        mailed = outbox.mailed_ai_parts(session, tenant_id=tenant_id, clip_id=draft.id)
        return (
            *failures,
            *mailable_ai_part_failures(ai_failed, mailed, moment or self._clip_avatar_clock()),
        )

    def _clip_scenes_ready(
        self, tenant_id: UUID, draft: DraftRecord, brief: ContentBrief
    ) -> tuple[DraftRecord, ContentBrief] | None:
        """m-25128784 PR 2 (ADR 50 §12): a Clip with a «Personajes» track
        (`character_scene.scenes_gate`). Every scene made → the Clip is made from the
        SAME brief, once: the local assembly lays each scene over its window. Otherwise
        it waits (`ClipBlocksWait`, its sign of life stamped, nothing read past the scenes,
        written or paid) — a scene seen failed for the first time is stamped on a new
        brief with its failure email in the same fenced write (m-25120319). The owner's
        72 h out, or a scene that is ours to blame (never created, made without its video),
        fail the Clip (None): its creations come back with the run's refund, and the
        vistas previas of its scenes in the same write as the failure — all of them, or
        only what can no longer be delivered when the Clip had delivered a version
        (m-25389799)."""
        from qualify_api.creative.character_scene import (  # noqa: PLC0415
            SCENE_BROKEN,
            SCENE_BROKEN_TEXT,
            SCENE_FAILED,
            SCENE_FAILED_TEXT,
            PostgresCharacterSceneStore,
            ScenesBroken,
            ScenesExpired,
            ScenesReady,
            ScenesSeen,
            scenes_gate,
        )
        from qualify_api.creative.clip_avatar import ClipBlocksWait  # noqa: PLC0415

        store = self._character_scene_store
        if store is None:
            if not isinstance(self._repo, PostgresContentRepository):
                raise RuntimeError("a Clip waiting for its character scenes needs their store")
            store = PostgresCharacterSceneStore()
        verdict = scenes_gate(
            tenant_id=tenant_id,
            clip_id=draft.id,
            brief=brief,
            store=store,
            now=self._clip_avatar_clock(),
        )
        if isinstance(verdict, ScenesReady):
            logger.info(
                "clip %s: its %d scene(s) are made; assembled now", draft.id, len(verdict.scenes)
            )
            return draft, brief
        if isinstance(verdict, ScenesExpired | ScenesBroken):
            reason, detail = (
                (SCENE_FAILED, SCENE_FAILED_TEXT)
                if isinstance(verdict, ScenesExpired)
                else (SCENE_BROKEN, SCENE_BROKEN_TEXT)
            )
            try:
                self._fail_waiting_clip(
                    tenant_id,
                    draft,
                    reason=reason,
                    detail=detail,
                    give_back=list(verdict.give_back),
                    stop_children=True,
                )
            except CheckpointError:
                raise
            except Exception as exc:
                # the failure and its give-backs are ONE write: rolled back together
                raise CheckpointError("the Clip's failure and its give-backs") from exc
            logger.info("clip %s: failed waiting for its character scenes (%s)", draft.id, reason)
            return None
        if isinstance(verdict, ScenesSeen):
            self._replace_clip_brief(tenant_id, draft, verdict.brief, failures=verdict.failures)
            logger.info("clip %s: a character scene failed; waits for its owner", draft.id)
        beat = self._heartbeat(tenant_id, draft.id)
        if beat is not None:
            beat()
        raise ClipBlocksWait(f"clip {draft.id} waits for its character scenes")

    def _generate(self, *, tenant_id: UUID, draft: DraftRecord) -> None:
        brief = self._repo.get_brief(tenant_id=tenant_id, brief_id=draft.brief_id)
        if brief is None:
            raise UnknownDraft(f"draft {draft.id} has no readable brief")
        from qualify_api.creative.clip_ai_parts import (  # noqa: PLC0415
            has_ai_part_blocks,
            plays_ai_parts,
        )

        joint = bool(brief.media.clip_avatar_plan) and has_ai_part_blocks(brief)
        if joint:
            # m-25112921 (ADR 50 §14): avatar blocks AND AI parts in one Clip wait TOGETHER
            # (one sign of life, one `ClipBlocksWait`) and are assembled ONCE — chaining
            # the two waits would leave a brief the first one wrote that the second takes
            # for a part added to a made Clip
            ready = self._clip_children_ready(tenant_id, draft, brief)
            if ready is None:
                return  # a block or a part failed for good: the Clip failed, all given back
            draft, brief = ready
        elif brief.media.clip_avatar_plan:
            # m-25119867: a Clip waits for the avatar blocks chosen at its first «Crear»
            # (`ClipBlocksWait`, before any read or paid call), then is made ONCE from a
            # brief with their videos as stretches
            ready = self._clip_plan_ready(tenant_id, draft, brief)
            if ready is None:
                return  # the owner's time ran out: failed, its creations given back
            draft, brief = ready
        if brief.kind is ContentKind.CLIP and brief.media.character_scenes:
            # m-25128784 (ADR 50 §12): a Clip with a «Personajes» track waits for its
            # scenes (`ClipBlocksWait`, before any read or paid call of its own), then is
            # made ONCE from the same brief with each scene laid over its window
            ready = self._clip_scenes_ready(tenant_id, draft, brief)
            if ready is None:
                return  # failed waiting: its creations and undelivered vistas given back
            draft, brief = ready
        # m-25129407: a made Clip assembled again plays its parts' active versions
        if not joint and (has_ai_part_blocks(brief) or plays_ai_parts(brief, tenant_id)):
            # m-25129406 (ADR 50 §13): a Clip waits for its AI parts (`ClipBlocksWait`,
            # before any read or paid call of its own), then is made ONCE from a brief with
            # their videos as stretches
            ready = self._clip_ai_parts_ready(tenant_id, draft, brief)
            if ready is None:
                return  # a part failed: the Clip failed, every vista previa given back
            draft, brief = ready
        # One Langfuse trace per generation (docs/plan-observabilidad-langfuse.md §4): the
        # draft is the session, so its regenerations sit together; every vendor call the
        # router makes inside is nested here (`observed.TracedProvider`). A no-op unless
        # LANGFUSE_* keys are set.
        with observability.trace(
            f"generar {brief.kind.value}",
            session_id=str(draft.id),
            tags=(brief.kind.value, brief.format.value),
            metadata={
                "tenant_id": tenant_id,
                "brand_id": draft.brand_id,
                "draft_id": draft.id,
                "revision": draft.revision,
                "kind": brief.kind.value,
                "format": brief.format.value,
                "pipeline_version": draft.pipeline_version,
                "voice_version": draft.voice_profile_version,
                # what a reviewer in the annotation queue opens to see the media
                "borrador": review.draft_url(draft.id),
            },
            input={"topic": brief.topic, "kind": brief.kind.value, "format": brief.format.value},
            # deterministic, so approving or rejecting it later scores this very trace
            trace_seed=review.trace_seed(draft.id, draft.revision),
        ):
            self._generate_brief(tenant_id=tenant_id, draft=draft, brief=brief)

    def _generate_brief(self, *, tenant_id: UUID, draft: DraftRecord, brief: ContentBrief) -> None:
        kit = self._brand.kit(tenant_id=tenant_id, brand_id=draft.brand_id)
        voice = self._voice.active(tenant_id=tenant_id, brand_id=draft.brand_id)
        if kit is None or voice is None:
            # The readiness gate ran at create time; the substrate vanishing between
            # create and run is an operational error, not a readiness message.
            raise BrandNotReady(
                missing=tuple(
                    name
                    for name, present in (
                        ("brand_kit", kit is not None),
                        ("voice_profile", voice is not None),
                    )
                    if not present
                )
            )
        prepare_new = getattr(self._media, "prepare_new_brief", None)
        # m-24820842: «Crear las que faltan» - ONLY the revision `finish_gallery` stamped
        # reuses the failed attempt's copy and finished slides (the slides print that
        # copy's words), and only the missing slides are paid for. «Pedir otra versión»
        # (no stamp) never reuses a failed attempt (review #2).
        resume = (
            self._gallery_resume(tenant_id, draft) if brief.kind is ContentKind.CAROUSEL else None
        )
        kept = (
            self._failed_gallery(tenant_id, draft.id, resume.kept_revision)
            if resume is not None
            else None
        )
        if kept is not None and resume is not None and kept.revision != resume.kept_revision:
            kept = None  # the stamped version is not the one found: never mix attempts
        if callable(prepare_new) and resume is not None and kept is not None:
            if resume.prompt_compiler_version is not None:
                # founder, 2026-11-03: the missing slides are compiled with the SAME
                # compiler version the gallery was made with, never today's
                prepare_new = _with_compiler(prepare_new, resume.prompt_compiler_version)
        brief, kit, voice = frozen_inputs(
            brief=brief,
            kit=kit,
            voice=voice,
            prepare_brief=prepare_new if callable(prepare_new) else None,
            new_execution=(
                current_preparation().pipeline_version
                if current_preparation() is not None
                else draft.pipeline_version
            )
            == BRAND_APPLIED_PIPELINE_VERSION,
        )
        budget = (
            self._repo.budget_state(tenant_id=tenant_id, brand_id=draft.brand_id)
            or _UNLIMITED_BUDGET
        )
        # Validate the LIVE selection and snapshot its bytes before even paying copy.
        # Preparation step -2 reuses the same snapshot on worker replay; a new revision
        # captures today's resources instead. Older media doubles need no new method.
        references = None
        prepare_references = getattr(self._media, "prepare_brand_references", None)
        if prepare_references is not None:
            from qualify_api.creative.brand_references import BrandReferenceError

            prepare_videos = getattr(self._media, "prepare_reference_videos", None)
            try:
                references = prepare_references(
                    tenant_id=tenant_id,
                    draft_id=draft.id,
                    brief=brief,
                    kit=kit,
                    revision=draft.revision,
                )
                # m-24820842: a clip's reference videos made light for ModelArk (720p,
                # 30 fps, cut to the clip) before the copy is paid
                if callable(prepare_videos):
                    prepare_videos(
                        tenant_id=tenant_id,
                        draft_id=draft.id,
                        brief=brief,
                        revision=draft.revision,
                    )
            except BrandReferenceError as exc:
                self._finish_brief(
                    tenant_id=tenant_id,
                    draft=draft,
                    brief=brief,
                    kit=kit,
                    budget=budget,
                    variant_writes=[],
                    usage_writes=[],
                    spent=Decimal(0),
                    any_passed=False,
                    media_failure=FailureReason.INVALID_PARAMETERS.value,
                    media_detail=exc.detail,
                    vendor_tasks=None,
                    kept=kept,
                )
                return
        media_failure: str | None = None
        media_detail = ""
        tasks = self._tasks_of(tenant_id, draft)
        waiting = self._binding(tenant_id, draft, tasks, {})
        stage: tuple[list[VariantWrite], list[UsageWrite], Decimal, bool] | None
        # m-25379642: every key the media needs, before the first paid step. Not for a
        # run that already paid one (a vendor task, a queue checkpoint): it goes on.
        check = getattr(self._media, "missing_key", None)
        missing = (
            check(tenant_id, brief, kept.slides if kept is not None else ())
            if callable(check) and not tasks and not has_paid_steps()
            else None
        )
        if missing is not None:
            logger.warning("draft %s: no platform key for %s; nothing made", draft.id, missing)
            media_failure, media_detail = FailureReason.PROVIDER_ERROR.value, UNAVAILABLE_TEXT
            stage = ([], [], Decimal(0), False)
        elif resumable(tasks) and self._media is not None and waiting is not None:
            # m-24852154: an earlier run of this revision left a vendor task pending —
            # its copy is reused (the video was made from it) and the task is waited for
            # before anything is paid again; never submitted a second time
            stage = self._resumed_copy(context_of(tasks))
            state, verdicts = self._media.await_vendor_tasks(
                tenant_id=tenant_id,
                brand_id=draft.brand_id,
                tasks=[
                    (t.slot, t.vendor_task_id, t.model_id)
                    for t in tasks
                    if t.status == TASK_PENDING
                ],
                budget=BudgetContext(
                    remaining_usd=budget.remaining_usd, hard_stop=budget.hard_stop
                ),
                on_task=waiting.observer_for_wait,
            )
            for slot, verdict in verdicts.items():
                self._settle_task(tenant_id, draft, slot, verdict)
            if state == TASK_PENDING:
                logger.info("draft %s: its video still waits for the vendor", draft.id)
                return
            if "failed" in verdicts.values():
                # BytePlus failed or expired it: not billed, nothing to rebuild — the
                # piece fails (and its creations come back) without paying anything new
                media_failure = FailureReason.PROVIDER_ERROR.value
                media_detail = RESUMED_VIDEO_FAILED_TEXT
            tasks = self._tasks_of(tenant_id, draft)
        elif kept is not None:
            # the copy the kept slides were made with — never written (nor paid) again
            stage = (list(kept.variants), [], Decimal(0), kept.copy_passed)
        elif (own_text := self._kept_text(tenant_id, draft, brief)) is not None:
            # m-25388633: its owner changed the video of a made Clip — the text shown stays
            stage = own_text
        elif draft.parent_draft_id is not None or draft.try_key is not None:
            # VE-08: a part of a video by parts asks Claude nothing — it carries one of
            # its parent's texts (cost 0), which its approval with the parent selects
            stage = self._inherited_copy(tenant_id, draft, brief)
        else:
            # m-24820842: a Seedance 2.x talking video sizes its generated script before it
            # is written (the words its prompt leaves under the 1,000-word ceiling)
            sizer = getattr(self._media, "talking_script_word_budget", None)
            words = sizer(brief, kit, references) if callable(sizer) else None
            if words is not None:
                brief = brief.model_copy(
                    update={"media": brief.media.model_copy(update={"script_word_budget": words})}
                )
            rewrites: list[int] = []
            stage = self._copy_stage(
                tenant_id=tenant_id,
                draft=draft,
                brief=brief,
                kit=kit,
                voice=voice,
                budget=budget,
                rewrites=rewrites,
                references=references,
            )
            if rewrites:
                brief = brief.model_copy(
                    update={
                        "media": brief.media.model_copy(update={"script_rewrites": len(rewrites)})
                    }
                )
        if stage is None:
            return
        variant_writes, usage_writes, spent, any_passed = stage
        copy_snapshot = snapshot(variant_writes, usage_writes, spent)
        self._finish_brief(
            tenant_id=tenant_id,
            draft=draft,
            brief=brief,
            kit=kit,
            budget=budget,
            variant_writes=variant_writes,
            usage_writes=usage_writes,
            spent=spent,
            any_passed=any_passed,
            media_failure=media_failure,
            media_detail=media_detail,
            vendor_tasks=self._binding(tenant_id, draft, tasks, copy_snapshot),
            brand_references=references,
            kept=kept,
        )

    def _resume_offered(self) -> bool:
        """«Crear las que faltan» needs the failed version reader and the revision stamp,
        and is not wired under the ADR 41 queue (its checkpoints replay a revision)."""
        return (
            callable(getattr(self._repo, "failed_attempt", None))
            and callable(getattr(self._repo, "stamp_gallery_resume", None))
            and callable(getattr(self._repo, "gallery_resume", None))
            and not isinstance(self.dispatcher, QueueDispatcher)
        )

    def _gallery_resume(self, tenant_id: UUID, draft: DraftRecord) -> GalleryResume | None:
        """The stamp of this very revision (`finish_gallery`), None for any other."""
        if not self._resume_offered():
            return None
        try:
            return self._repo.gallery_resume(  # type: ignore[attr-defined]
                tenant_id=tenant_id, draft_id=draft.id, revision=draft.revision
            )
        except Exception:
            logger.exception("draft %s: gallery resume stamp unreadable", draft.id)
            return None

    def _kept_slides(self, tenant_id: UUID, draft_id: UUID, record: DraftRecord) -> tuple[int, int]:
        """(slides «Crear las que faltan» would keep, generated slides in all) for the
        detail screen. A failed revision never changes, so it is read once per (draft,
        revision) instead of on every poll of the screen (review nit #10). A read that
        failed is answered (0, 0) but NOT cached: the next poll reads again (review N1)."""
        key = (tenant_id, draft_id, record.revision)
        if key not in self._kept_counts:
            try:
                kept = self._failed_gallery(tenant_id, draft_id, record.revision, strict=True)
            except Exception:
                logger.exception("draft %s: failed attempt unreadable", draft_id)
                return (0, 0)
            total = 0
            if kept is not None:
                brief = self._repo.get_brief(tenant_id=tenant_id, brief_id=record.brief_id)
                total = sum(
                    1
                    for slide in (brief.media.slides if brief is not None else ())
                    if slide.source in (SlideSource.GENERATED, SlideSource.ANIMATED)
                )
            if len(self._kept_counts) >= 512:
                self._kept_counts.clear()
            self._kept_counts[key] = (len(kept.slides) if kept is not None else 0, total)
        return self._kept_counts[key]

    def _failed_gallery(
        self, tenant_id: UUID, draft_id: UUID, revision: int, *, strict: bool = False
    ) -> FailedAttempt | None:
        """m-24820842: the failed attempt (at or below `revision`) whose finished slides
        a new attempt of this gallery reuses — None when there is none, when its copy
        did not pass, or under the ADR 41 queue (its own checkpoints replay a revision;
        reusing slides across revisions there is not wired yet). Never a reason to fail,
        except with `strict`: then a read error goes up, so a caller that caches the
        answer can tell «none» from «unreadable right now»."""
        reader = getattr(self._repo, "failed_attempt", None)
        if not self._resume_offered() or reader is None or revision < 1:
            return None
        try:
            attempt = reader(tenant_id=tenant_id, draft_id=draft_id, revision=revision)
        except Exception:
            if strict:
                raise
            logger.exception("draft %s: failed attempt unreadable", draft_id)
            return None
        if attempt is None or not attempt.slides or not attempt.copy_passed:
            return None
        return attempt

    def _is_clip(self, tenant_id: UUID, parent: DraftRecord) -> bool:
        """Whether a child's parent is a Clip (ADR 50 §13), not a video by parts."""
        parent_brief = self._repo.get_brief(tenant_id=tenant_id, brief_id=parent.brief_id)
        return parent_brief is not None and parent_brief.kind is ContentKind.CLIP

    @staticmethod
    def _part_without_text() -> tuple[list[VariantWrite], list[UsageWrite], Decimal, bool]:
        """The empty text of an AI part made before its Clip has one (`clip_ai_part_without_text`):
        no vendor call, no usage row, cost 0."""
        empty = VariantWrite(
            ordinal=0,
            copy={"hook": "", "caption": "", "script": ""},
            fidelity={
                "passed": True,
                "hard_failures": [],
                "inherited_from": None,
                "clip_ai_part_without_text": True,
            },
            model_id="none",
            model_revision=None,
        )
        return [empty], [], Decimal(0), True

    def _inherited_copy(
        self, tenant_id: UUID, draft: DraftRecord, brief: ContentBrief | None = None
    ) -> tuple[list[VariantWrite], list[UsageWrite], Decimal, bool]:
        """A part's text: ONE variant of its parent, copied as it reads now (the edit
        merged over it), with the provenance of the call that wrote it. No vendor call,
        no usage row, cost 0. The parent's selected text when it has one, else its first
        that passed the hard rules."""
        if draft.parent_draft_id is None:
            # m-25205601: a «Probar esta parte» try has no parent and no text to carry — it
            # takes the same empty one a Clip's AI part takes: no vendor call, cost 0
            assert draft.try_key is not None
            return self._part_without_text()
        parent = self._repo.get_draft(tenant_id=tenant_id, draft_id=draft.parent_draft_id)
        variants = self._repo.variants_for(tenant_id=tenant_id, draft_id=draft.parent_draft_id)
        chosen = next(
            (v for v in variants if parent is not None and v.id == parent.selected_variant_id),
            None,
        ) or next((v for v in variants if (v.fidelity or {}).get("passed")), None)
        if chosen is None and brief is not None and brief.kind is ContentKind.CHARACTER_SCENE:
            # m-25128784: a character's scene is made before its Clip has a text and is
            # never published alone — an empty text, no vendor call, cost 0; what the
            # character says is the owner's approved line
            line = brief.media.character_scenes[0].line if brief.media.character_scenes else ""
            empty = VariantWrite(
                ordinal=0,
                copy={"hook": "", "caption": "", "script": line},
                fidelity={
                    "passed": True,
                    "hard_failures": [],
                    "inherited_from": None,
                    "character_scene_without_text": True,
                },
                model_id="none",
                model_revision=None,
            )
            return [empty], [], Decimal(0), True
        if chosen is None and brief is not None and brief.media.clip_avatar_block:
            # m-25119867 (P3, Deivid 2026-11-25): an avatar block chosen at its Clip's
            # first «Crear» is made before the Clip has a text. A block is never published
            # alone — the Clip carries the text — so it takes an empty one: no vendor
            # call, cost 0; its script is the owner's own words.
            empty = VariantWrite(
                ordinal=0,
                copy={"hook": "", "caption": "", "script": brief.media.own_script or ""},
                fidelity={
                    "passed": True,
                    "hard_failures": [],
                    "inherited_from": None,
                    "clip_avatar_block_without_text": True,
                },
                model_id="none",
                model_revision=None,
            )
            return [empty], [], Decimal(0), True
        if (
            chosen is None
            and brief is not None
            and brief.media.part is not None
            and parent is not None
            and self._is_clip(tenant_id, parent)
        ):
            # m-25129406 (ADR 50 §13): a «parte con IA» of a Clip is made before its Clip
            # has a text, and is never published alone — the Clip carries the text. It
            # takes an empty one: no vendor call, cost 0.
            return self._part_without_text()
        if chosen is None:
            # `create_parts` refuses a parent without its text: a broken invariant
            raise ValueError(f"part {draft.id}: its video by parts has no text to carry")
        copy = {**dict(chosen.copy), **dict(chosen.edited_copy or {})}
        write = VariantWrite(
            ordinal=0,
            copy=copy,
            fidelity={"passed": True, "hard_failures": [], "inherited_from": str(chosen.id)},
            model_id=chosen.model_id,
            model_revision=chosen.model_revision,
        )
        return [write], [], Decimal(0), True

    def _kept_text(
        self, tenant_id: UUID, draft: DraftRecord, brief: ContentBrief
    ) -> tuple[list[VariantWrite], list[UsageWrite], Decimal, bool] | None:
        """m-25388633: the texts of the version shown, each as it reads now, for the ONE
        revision its owner's change marked (`media.owner_rebuild`). The selected one (else
        the first that passed) goes first: the video prints it. No vendor call, no usage
        row, cost 0. None: not such a revision, or no text to keep."""
        mark = brief.media.owner_rebuild
        if (
            mark is None
            or mark.revision != draft.revision
            or draft.parent_draft_id is not None
            or draft.try_key is not None
        ):
            return None

        def passed(variant: VariantRecord) -> bool:
            # an edit is only ever stored when it passes the hard rules
            return variant.edited_copy is not None or bool((variant.fidelity or {}).get("passed"))

        variants = self._repo.variants_for(tenant_id=tenant_id, draft_id=draft.id)
        chosen = next((v for v in variants if v.id == draft.selected_variant_id), None) or next(
            (v for v in variants if passed(v)), None
        )
        if chosen is None:
            return None
        writes = []
        for variant in (chosen, *(v for v in variants if v.id != chosen.id)):
            fidelity = {**(variant.fidelity or {}), "inherited_from": str(variant.id)}
            if passed(variant):
                fidelity.update(passed=True, hard_failures=[])
            writes.append(
                VariantWrite(
                    ordinal=variant.ordinal,
                    copy={**dict(variant.copy), **dict(variant.edited_copy or {})},
                    fidelity=fidelity,
                    model_id=variant.model_id,
                    model_revision=variant.model_revision,
                )
            )
        return writes, [], Decimal(0), True

    def _copy_stage(
        self,
        *,
        tenant_id: UUID,
        draft: DraftRecord,
        brief: ContentBrief,
        kit: BrandKit,
        voice: Any,
        budget: BudgetState,
        rewrites: list[int] | None = None,
        references: Any = None,
    ) -> tuple[list[VariantWrite], list[UsageWrite], Decimal, bool] | None:
        """The copy variants and their spend; None when the copy itself failed (the
        draft is already settled then)."""
        prompts = self._variant_prompts(
            tenant_id=tenant_id,
            brand_id=draft.brand_id,
            kit=kit,
            voice=voice,
            brief=brief,
            # each draft starts the angle rotation somewhere else
            angle_offset=draft.id.int % len(VARIANT_ANGLES),
        )
        schema = CopyPayload.model_json_schema()
        # A destination is an owner's declaration, never a generation task. Even
        # non-conforming adapter responses are overridden below before persistence.
        schema["properties"].pop("ads_destination_url", None)
        limits = printed_limits(brief.kind)
        requests = tuple(
            GenerationRequest(
                task=GenerationTask.COPY,
                rendered_prompt=prompt,
                output_schema=schema,
                # the printed hook/CTA limits the prompt asks for, which the adapter holds
                # the answer to (2026-10-13) — {} for a kind whose words are not printed
                params={"max_lengths": limits} if limits else {},
            )
            for prompt in prompts
        )
        # § 2026-10-05: the exact prompts the copy adapter sends, readable in the console
        trace.copy_prompt(
            draft_id=draft.id,
            kind=brief.kind.value,
            chain=self._chain,
            variants=brief.variants_requested,
            system=prompts[0].stable_prefix,
            user=tuple(prompt.volatile_suffix for prompt in prompts),
        )

        # The adapter returns ONE payload per call, so one router walk per variant,
        # each pre-flighted against what remains after the previous calls' real spend.
        spent = Decimal(0)
        usage_writes: list[UsageWrite] = []
        results: list[GenerationResult] = []
        failure: str | None = None
        # m-24820842 («make it impossible»): an answer that would push its video past the
        # 1,000-word ceiling is measured here, before the selector and the video are paid
        overage = getattr(getattr(self, "_media", None), "copy_overage", None)

        def over_of(result: GenerationResult) -> tuple[int, str]:
            return overage(brief, kit, references, result.payload) if callable(overage) else (0, "")

        def run(request: GenerationRequest) -> GenerationResult | None:
            nonlocal spent, failure
            outcome = self._router.run(
                tenant_id=tenant_id,
                brand_id=draft.brand_id,
                chain=self._chain,
                request=request,
                budget=BudgetContext(
                    remaining_usd=budget.remaining_usd - spent, hard_stop=budget.hard_stop
                ),
            )
            if outcome.result is None:
                failure = _failure_from_hops(outcome.hops)
                return None
            result = outcome.result
            cost = self._call_cost(result.usage, result.model_id)
            spent += cost
            usage_writes.append(
                UsageWrite(
                    provider=result.provider,
                    model_id=result.model_id,
                    unit="token",
                    input_tokens=result.usage.input_tokens,
                    output_tokens=result.usage.output_tokens,
                    cache_read_tokens=result.usage.cache_read_tokens,
                    cache_creation_tokens=result.usage.cache_creation_tokens,
                    cost_usd=cost,
                    paid_by=PaidBy.PLATFORM.value,
                    pricing_table_version=self._pricing.version,
                )
            )
            return result

        for request in requests:
            result = run(request)
            if result is None:
                break
            over, note = over_of(result)
            if over:
                # m-24820842: an answer that does not fit its video is REWRITTEN — never cut,
                # and the piece never refused for it after paying — one bounded retry, its
                # cost recorded like any copy call
                if rewrites is not None:
                    rewrites.append(over)
                prompt = request.rendered_prompt
                result = run(
                    replace(
                        request,
                        rendered_prompt=RenderedPrompt(
                            prompt.stable_prefix,
                            prompt.volatile_suffix + "\n\nIMPORTANT: " + note,
                            prompt.prefix_fingerprint,
                        ),
                    )
                )
                if result is None:
                    break
                if over_of(result)[0]:
                    # practically impossible after an explicit limit and a retry: the
                    # vendor answered against its instructions — a provider error, on the
                    # same failure path as any other failed copy call
                    failure = FailureReason.PROVIDER_ERROR.value
                    break
            results.append(result)

        if failure is not None:
            # Usage for the calls that DID succeed is persisted anyway: the money was
            # spent, and the budget cap is enforced over facts.
            self._log_costs(tenant_id, draft, brief, usage_writes, spent, failure_reason=failure)
            self._trace_spend(draft, brief, usage_writes, spent, budget, failure)
            if self._keeps_previous_version(tenant_id=tenant_id, draft=draft, kind=brief.kind):
                self._keep_previous_version(
                    tenant_id=tenant_id, draft=draft, usage=usage_writes, spent=spent
                )
                return None
            new_status = apply_transition(
                DRAFTING, DraftTrigger.GENERATE_FAIL, failure_reason=failure
            )
            self._finish_generation(
                draft,
                tenant_id=tenant_id,
                draft_id=draft.id,
                brand_id=draft.brand_id,
                new_status=new_status,
                failure_reason=failure,
                variants=(),
                usage=tuple(usage_writes),
                spent_usd=spent,
            )
            return None

        variant_writes: list[VariantWrite] = []
        any_passed = False
        # Organic copy has no advertising destination to inherit. Keep this
        # dependency explicit: ADS/BOTH must read the real prior saved copy.
        previous = (
            self._repo.variants_for(tenant_id=tenant_id, draft_id=draft.id)
            if brief.intent.includes_ads
            else ()
        )
        for ordinal, result in enumerate(results):
            # A caption a few characters over the brand maximum is fitted, not thrown
            # away with the whole run (2026-10-22: 601 against 600 cost a clip). The
            # fit is recorded next to the verdict, so the adjustment is traceable.
            trusted_payload = dict(result.payload)
            previous_variant = next((v for v in previous if v.ordinal == ordinal), None)
            previous_copy = (
                previous_variant.edited_copy or previous_variant.copy
                if previous_variant is not None
                else None
            )
            destination = (
                previous_copy.get("ads_destination_url")
                if previous_copy is not None
                else kit.ads_destination_url
            )
            trusted_payload["ads_destination_url"] = (
                destination if brief.intent.includes_ads else None
            )
            if brief.intent.includes_ads and not trusted_payload.get("ads_cta_type"):
                trusted_payload["ads_cta_type"] = AdCTA.LEARN_MORE.value
            payload, fitted = fit_caption(
                CopyPayload.model_validate(trusted_payload, context={"strict_ad_cta": True}), kit
            )
            hard = check_hard_rules(payload, kit)
            if not hard:
                any_passed = True
            fidelity: dict[str, Any] = {
                "passed": not hard,
                "hard_failures": [failure_item.model_dump() for failure_item in hard],
            }
            if brief.intent.includes_ads:
                fidelity["ad_fields_contract"] = "piece-ad-destination-v1"
                fidelity["ads_destination_source"] = (
                    "piece" if previous_copy is not None else "brand_default"
                )
            if fitted is not None:
                fidelity["adjustments"] = [fitted]
            variant_writes.append(
                VariantWrite(
                    ordinal=ordinal,
                    copy=payload.model_dump(mode="json"),
                    fidelity=fidelity,
                    model_id=result.model_id,
                    model_revision=result.model_revision,
                )
            )
        return variant_writes, usage_writes, spent, any_passed

    def _finish_brief(
        self,
        *,
        tenant_id: UUID,
        draft: DraftRecord,
        brief: ContentBrief,
        kit: BrandKit,
        budget: BudgetState,
        variant_writes: list[VariantWrite],
        usage_writes: list[UsageWrite],
        spent: Decimal,
        any_passed: bool,
        media_failure: str | None,
        media_detail: str,
        vendor_tasks: DraftVendorTasks | None,
        brand_references: Any = None,
        kept: FailedAttempt | None = None,
    ) -> None:
        """The media from the winning copy, then the draft settled in one write.

        m-24820842: `kept` is a failed attempt of this gallery whose finished slides are
        reused (by position). A gallery that fails again keeps every slide made so far
        on its own `failed` version — the next «Crear las que faltan» starts from there."""
        media_writes: tuple[MediaWrite, ...] = ()
        template_run: TemplateRunWrite | None = None
        cause = ""
        if (
            any_passed
            and media_failure is None
            and self._media is not None
            and brief.kind is not ContentKind.CREATOR_SCRIPT
        ):
            # The artifact is built from the FIRST variant that passed layer 1: the
            # flyer prints its hook/CTA, the avatar reads its script.
            winner = next(
                CopyPayload.model_validate(write.copy)
                for write in variant_writes
                if write.fidelity.get("passed")
            )
            outcome = self._media.produce(
                tenant_id=tenant_id,
                draft_id=draft.id,
                brief=brief,
                kit=kit,
                copy=winner,
                budget=BudgetContext(
                    remaining_usd=budget.remaining_usd - spent, hard_stop=budget.hard_stop
                ),
                # each generation keeps its own R2 copy (a regeneration bumps it first)
                revision=draft.revision,
                # every kept file is a sign of life for the reaper (m-24852156)
                heartbeat=self._heartbeat(tenant_id, draft.id),
                # every Seedance task kept by id, resumed when it already exists
                vendor_tasks=vendor_tasks,
                **({"brand_references": brand_references} if brand_references is not None else {}),
                **(
                    {"kept_slides": {slide.position: slide for slide in kept.slides}}
                    if kept is not None
                    else {}
                ),
            )
            if outcome.pending:
                # m-24852154: the video is still in BytePlus's hands. The draft stays
                # `drafting` (no refund), what this run paid is recorded, and a later
                # run resumes the task by id; the copy rides in the task's record.
                self._finish_generation(
                    draft,
                    tenant_id=tenant_id,
                    draft_id=draft.id,
                    brand_id=draft.brand_id,
                    new_status=DRAFTING,
                    failure_reason=None,
                    variants=(),
                    usage=tuple(self._media_usage(outcome.usage)),
                    spent_usd=outcome.spent_usd,
                )
                logger.warning("draft %s: its video outlived the wait; resumed later", draft.id)
                return
            spent += outcome.spent_usd
            usage_writes.extend(self._media_usage(outcome.usage))
            media_writes = with_composition_warnings(outcome.media, outcome.warnings)
            media_failure = outcome.failure
            cause = outcome.cause
            template_run = outcome.template_run
            # A failed run says why; a run with a sibling output missing says which
            # (the draft is `generated` with what rendered — plan §2.2).
            media_detail = outcome.detail[:500] if (outcome.failure or outcome.detail) else ""

        if media_failure is not None and kept is not None:
            # failed again before making anything new (a brand resource gone, the budget):
            # the copy and the slides already made stay for the next attempt
            variant_writes = variant_writes or list(kept.variants)
            media_writes = media_writes or kept.slides

        if any_passed and media_failure is None:
            new_status = apply_transition(DRAFTING, DraftTrigger.GENERATE_OK)
            failure_reason: str | None = None
        elif media_failure is not None:
            # The copy is fine but the video / image could not be made: the variants are
            # kept (the script is worth reading), the draft says why it failed.
            failure_reason = media_failure
            new_status = apply_transition(
                DRAFTING, DraftTrigger.GENERATE_FAIL, failure_reason=failure_reason
            )
        else:
            # Every variant tripped a layer-1 hard rule: nothing showable came out of
            # the spend. Variants are persisted anyway — the failures are the evidence.
            failure_reason = FailureReason.FIDELITY_REJECTED.value
            new_status = apply_transition(
                DRAFTING, DraftTrigger.GENERATE_FAIL, failure_reason=failure_reason
            )
        self._log_costs(tenant_id, draft, brief, usage_writes, spent, failure_reason=failure_reason)
        self._trace_spend(draft, brief, usage_writes, spent, budget, failure_reason)
        if failure_reason is not None and self._keeps_previous_version(
            tenant_id=tenant_id, draft=draft, kind=brief.kind
        ):
            self._keep_previous_version(
                tenant_id=tenant_id,
                draft=draft,
                usage=usage_writes,
                spent=spent,
                detail=media_detail,
                template_run=template_run,
                cause=cause,
            )
            return
        if failure_reason is not None and brief.kind is ContentKind.CAROUSEL:
            # the draft fails WITH the slides it made: say so, and what the retry does
            media_detail = self._gallery_failure_detail(brief, media_writes, media_detail)
        try:
            self._finish_generation(
                draft,
                tenant_id=tenant_id,
                draft_id=draft.id,
                brand_id=draft.brand_id,
                new_status=new_status,
                failure_reason=failure_reason,
                variants=tuple(variant_writes),
                usage=tuple(usage_writes),
                spent_usd=spent,
                media=media_writes,
                failure_detail=media_detail or None,
                template_run=template_run,
                # The label follows what was MADE, not only what the brief said (PR #100
                # review): a flyer without `ad_mode` is still Seedream's when it is wired,
                # and a regeneration may change the vendor.
                requires_ai_disclosure=brief.requires_ai_disclosure
                or ai_generated_media(media_writes),
            )
        except CheckpointError:
            raise
        except Exception:
            # m-25192166: a piece drawn with the brand's style is refused whole when its style
            # cannot be pinned (a photo or the cutout withdrawn meanwhile), and its spend with
            # it: recorded again with the failure. Anything else fails as it always did.
            # The same for a free design, which nobody can explain without its layer.
            if not any(
                item.layer and (item.layer.style_version_id or item.layer.layout_id == FREE_DESIGN)
                for item in media_writes
            ):
                raise
            logger.exception("draft %s: its brand style or design was not kept", draft.id)
            self._fail(
                tenant_id=tenant_id,
                draft_id=draft.id,
                reason=FailureReason.PROVIDER_ERROR.value,
                expected_revision=draft.revision,
                variants=variant_writes,
                usage=usage_writes,
                spent=spent,
            )
            return
        # an image or a video made by a model under test goes to the human review queue
        review.queue_media_for_review(
            draft_id=draft.id,
            revision=draft.revision,
            providers={write.provider for write in media_writes},
        )

    def _gallery_failure_detail(
        self, brief: ContentBrief, made: Sequence[MediaWrite], detail: str
    ) -> str:
        """A failed gallery that kept slides says so, and that the retry makes only the
        missing ones — said only where that retry is offered (`_failed_gallery`)."""
        done = sum(1 for item in made if gallery_slide_is_paid(item))
        if not done or not self._resume_offered():
            return detail
        total = sum(
            1
            for slide in brief.media.slides
            if slide.source in (SlideSource.GENERATED, SlideSource.ANIMATED)
        )
        if done >= total:  # m-25042541: the price failed after every slide — none is missing
            return detail
        kept_text = gallery_kept_text(done, total)
        return f"{detail} {kept_text}".strip()[:500]

    def _media_usage(self, items: Sequence[MediaUsage]) -> list[UsageWrite]:
        """The `creative_usage_events` rows of what the media producer paid for."""
        return [
            UsageWrite(
                provider=item.provider,
                model_id=item.model_id,
                unit=item.unit,
                input_tokens=item.input_tokens,
                # a token-billed media call (Seedance) keeps its billed count beside the
                # seconds; the cost is already priced from it — nothing re-prices tokens
                output_tokens=item.output_tokens,
                cache_read_tokens=item.cache_read_tokens,
                cache_creation_tokens=item.cache_creation_tokens,
                cost_usd=item.cost_usd,
                paid_by=PaidBy.PLATFORM.value,
                # EF-06: a local video names its own table (v10, `local_video` 0.00)
                pricing_table_version=item.pricing_table_version or self._pricing.version,
                pieces=0 if item.unit == "token" else item.quantity,
                vendor_task_id=item.vendor_task_id,
            )
            for item in items
        ]

    def _keeps_previous_version(
        self, *, tenant_id: UUID, draft: DraftRecord, kind: ContentKind
    ) -> bool:
        return keeps_previous_version(self._repo, tenant_id=tenant_id, draft=draft, kind=kind)

    def _keep_previous_version(
        self,
        *,
        tenant_id: UUID,
        draft: DraftRecord,
        usage: list[UsageWrite],
        spent: Decimal,
        detail: str = "",
        template_run: TemplateRunWrite | None = None,
        cause: str = "",
    ) -> None:
        """Settle a failed regeneration on the version the draft already shows: no new
        copy or media is written (so neither replaces the old rows — this revision's text
        over the previous revision's files would lie), the spend is recorded, and the
        draft is `generated` again with a note saying the new version did not come out.
        `cause`: a code kept with that version, for the team."""
        reason = detail.rstrip(". ") if detail else "algo falló al generarla"
        free = " y no gastaste creaciones" if self._costs_nothing_kept(tenant_id, draft) else ""
        note = f"{KEPT_PREVIOUS_PREFIX} {reason}{KEPT_NOTE_END}{free}."
        if step := kept_step(cause):
            note = f"{note} {step}"
        # m-25388633: a trim, rearrangement or placed block that did not come out is undone
        # in the same transaction, so asking it again builds it again
        mark = self._rebuild_to_undo(tenant_id, draft)
        unit: Any = nullcontext()
        if mark is not None and isinstance(self._repo, PostgresContentRepository):
            unit = tenant_unit_of_work(tenant_id)
        with unit:
            self._finish_generation(
                draft,
                tries=_SETTLE_TRIES if mark is None else 1,
                tenant_id=tenant_id,
                draft_id=draft.id,
                brand_id=draft.brand_id,
                new_status=apply_transition(DRAFTING, DraftTrigger.GENERATE_OK),
                failure_reason=None,
                variants=(),
                usage=tuple(usage),
                spent_usd=spent,
                failure_detail=note[:500],
                template_run=template_run,
                **({"version_cause": cause} if cause else {}),
            )
            if mark is not None:
                # only a change really undone is told as such
                self._undo_owner_rebuild(tenant_id, draft, mark, undone_note(note))
        logger.warning("draft %s: regeneration failed, previous version kept", draft.id)

    def _costs_nothing_kept(self, tenant_id: UUID, draft: DraftRecord) -> bool:
        """Whether asking for this revision costs nothing when the version before stays: its
        own charge is all there is, and `_refund_if_not_delivered` gives it back. A Clip and a
        video by parts are made of parts with charges of their own, which come back only when
        the whole fails: nothing is said of theirs. Nor to a plan without a limit, where no
        screen speaks of creations (`creations_balance`)."""
        try:
            if self.creations_balance(tenant_id=tenant_id, brand_id=draft.brand_id) is None:
                return False
            brief = self._repo.get_brief(tenant_id=tenant_id, brief_id=draft.brief_id)
        except Exception:
            logger.exception("draft %s: its creations could not be read and are not said", draft.id)
            return False
        return (
            brief is not None
            and brief.kind is not ContentKind.CLIP
            and not brief.kind.is_parts_parent
        )

    def _rebuild_to_undo(self, tenant_id: UUID, draft: DraftRecord) -> OwnerRebuild | None:
        """The owner's change to undo when this revision of a made Clip did not come out.
        Read before the closing transaction: a brief that cannot be read is logged and
        the failure closes without undoing anything, never leaving the Clip `drafting`."""
        if draft.parent_draft_id is not None or draft.try_key is not None:
            return None
        try:
            brief = self._repo.get_brief(tenant_id=tenant_id, brief_id=draft.brief_id)
        except Exception:
            logger.exception("draft %s: brief unreadable, nothing is undone", draft.id)
            return None
        if brief is None or brief.kind is not ContentKind.CLIP:
            return None
        mark = brief.media.owner_rebuild
        if mark is None or not mark.restore_on_failure or mark.revision != draft.revision:
            return None
        return mark

    def _undo_owner_rebuild(
        self, tenant_id: UUID, draft: DraftRecord, mark: OwnerRebuild, note: str
    ) -> None:
        """The brief and the parts' kept intervals back to those just before the change,
        `note` telling its owner so."""
        restore = getattr(self._repo, "restore_brief", None)
        if (
            restore is None
            or mark.previous_brief_id is None
            or not restore(
                tenant_id=tenant_id,
                draft_id=draft.id,
                revision=draft.revision,
                brief_id=mark.previous_brief_id,
                note=note,
            )
        ):
            return
        if not mark.trims:
            return
        from qualify_api.creative.clip_ai_parts import PostgresAiPartsStore  # noqa: PLC0415

        store = self._clip_ai_parts_store or PostgresAiPartsStore()
        for trim in mark.trims:
            store.restore_part_trim(
                tenant_id=tenant_id,
                asset_id=trim.asset_id,
                start_s=trim.start_s,
                end_s=trim.end_s,
            )

    @staticmethod
    def _trace_spend(
        draft: DraftRecord,
        brief: ContentBrief,
        usage: list[UsageWrite],
        spent: Decimal,
        budget: BudgetState,
        failure_reason: str | None,
    ) -> None:
        """The readable spend block (`trace.spend`). No budget row = unlimited, shown as
        such rather than as a billion dollars."""
        unlimited = budget is _UNLIMITED_BUDGET
        trace.spend(
            draft_id=draft.id,
            kind=brief.kind.value,
            calls=usage,
            total=spent,
            budget_remaining=None if unlimited else budget.remaining_usd - spent,
            outcome=failure_reason or "ok",
        )

    def _log_costs(
        self,
        tenant_id: UUID,
        draft: DraftRecord,
        brief: ContentBrief,
        usage: list[UsageWrite],
        spent: Decimal,
        *,
        failure_reason: str | None,
    ) -> None:
        """One `creative.cost` line per vendor call and one `creative.cost.total` per
        draft, key=value so a grep or a spreadsheet reads them back. Never raises."""
        try:
            for item in usage:
                cost_logger.info(
                    "creative.cost draft=%s tenant=%s brand=%s kind=%s provider=%s model=%s"
                    " unit=%s in=%d out=%d cache_read=%d cache_write=%d pieces=%d"
                    " cost_usd=%s paid_by=%s pricing=%s",
                    draft.id,
                    tenant_id,
                    draft.brand_id,
                    brief.kind.value,
                    item.provider,
                    item.model_id,
                    item.unit,
                    item.input_tokens,
                    item.output_tokens,
                    item.cache_read_tokens,
                    item.cache_creation_tokens,
                    item.pieces,
                    f"{item.cost_usd:.6f}",
                    item.paid_by,
                    item.pricing_table_version,
                )
            cost_logger.info(
                "creative.cost.total draft=%s tenant=%s brand=%s kind=%s calls=%d"
                " cost_usd=%s outcome=%s",
                draft.id,
                tenant_id,
                draft.brand_id,
                brief.kind.value,
                len(usage),
                f"{spent:.6f}",
                failure_reason or "ok",
            )
        except Exception:  # an audit line must never break a generation
            logger.exception("creative cost log failed for draft %s", draft.id)

    def _call_cost(self, usage: Usage, model_id: str) -> Decimal:
        """Cost of one call (m-24852539). A Claude model `claude_tools` prices is billed
        through `claude_tools.cost_breakdown` — cache reads at the model's cache-read
        rate, cache writes at 1.25x input — the same pricing as `CallStats.cost_usd`
        and the Langfuse trace. Any other model (a fallback model `claude_tools` does
        not price, a non-Claude provider) keeps the versioned table and its conservative
        rule: cache tokens at the FULL input rate, since the table only knows
        ``per_mtok_in``/``per_mtok_out``."""
        return call_cost(self._pricing, usage, model_id)

    def _fail(
        self,
        *,
        tenant_id: UUID,
        draft_id: UUID,
        reason: str,
        expected_revision: int | None = None,
        variants: Sequence[VariantWrite] = (),
        usage: Sequence[UsageWrite] = (),
        spent: Decimal = Decimal(0),
    ) -> None:
        """Terminal-failure write, guarded by state so it never overwrites a draft some
        other path (reaper, concurrent run) already settled. `usage` and `spent`: what the
        run paid and its own write could not record; the texts are kept with them."""
        draft = self._repo.get_draft(tenant_id=tenant_id, draft_id=draft_id)
        if (
            draft is None
            or draft.status != DRAFTING
            or (expected_revision is not None and draft.revision != expected_revision)
        ):
            return
        if isinstance(self._repo, PostgresContentRepository) and draft.active_version_id:
            self._keep_previous_version(
                tenant_id=tenant_id,
                draft=draft,
                usage=list(usage),
                spent=spent,
            )
            return
        new_status = apply_transition(
            draft.status, DraftTrigger.GENERATE_FAIL, failure_reason=reason
        )
        if usage:
            self._finish_generation(
                draft,
                tenant_id=tenant_id,
                draft_id=draft_id,
                brand_id=draft.brand_id,
                new_status=new_status,
                failure_reason=reason,
                variants=tuple(variants),
                usage=tuple(usage),
                spent_usd=spent,
            )
            return
        self._repo.update_status(
            tenant_id=tenant_id, draft_id=draft_id, new_status=new_status, failure_reason=reason
        )

    # -- reads --------------------------------------------------------------

    def get_draft(self, *, tenant_id: UUID, draft_id: UUID) -> DraftDetail | None:
        record = self._repo.get_draft(tenant_id=tenant_id, draft_id=draft_id)
        if record is None:
            return None
        detail = _detail(
            DraftBundle(
                record=record,
                variants=self._repo.variants_for(tenant_id=tenant_id, draft_id=draft_id),
                image=self._repo.image_for(tenant_id=tenant_id, draft_id=draft_id),
                media=self._repo.media_for(tenant_id=tenant_id, draft_id=draft_id),
                kind=self._repo.brief_kind(tenant_id=tenant_id, brief_id=record.brief_id),
                # m-24820837: the detail screen names the reel a replica was made from.
                source_reel=self._repo.brief_source_reel(
                    tenant_id=tenant_id, brief_id=record.brief_id
                ),
                versions=(
                    self._repo.versions_for(tenant_id=tenant_id, draft_id=draft_id)
                    if isinstance(self._repo, PostgresContentRepository)
                    else ()
                ),
            )
        )
        detail = self._with_published(tenant_id, {draft_id: detail})[draft_id]
        detail = self._with_previews(tenant_id, {draft_id: detail})[draft_id]
        if shown := self._shown_blocks(tenant_id, record, detail.media):
            detail = replace(
                detail,
                media=tuple(
                    replace(item, params=with_shown_block(item.params, shown.get(item.id)))
                    for item in detail.media
                ),
            )
        if detail.status == FAILED and detail.kind == ContentKind.CAROUSEL.value:
            kept, total = self._kept_slides(tenant_id, draft_id, record)
            return replace(detail, kept_slides=kept, gallery_slides=total if kept else 0)
        if detail.status == DRAFTING:
            detail = replace(detail, long_design=self._designs_freely(tenant_id, record, detail))
        if detail.status != DRAFTING or self._vendor_tasks is None:
            return detail
        # m-24852154: the screen waiting on this piece is what resumes its vendor task
        self._sweep(tenant_id)
        return replace(detail, waiting_vendor=detail.id in self._waiting(tenant_id, [detail]))

    def _designs_freely(self, tenant_id: UUID, record: DraftRecord, detail: DraftDetail) -> bool:
        if detail.kind != ContentKind.STATIC_FLYER.value or not free_design_on(tenant_id):
            return False
        brief = self._repo.get_brief(tenant_id=tenant_id, brief_id=record.brief_id)
        return brief is not None and takes_free_design(brief)

    def preview_version(self, *, tenant_id: UUID, draft_id: UUID, version_id: UUID) -> DraftDetail:
        from qualify_api.creative.versions import version_row

        detail = self._require_detail(tenant_id=tenant_id, draft_id=draft_id)
        if version_id == detail.active_version_id and detail.status != FAILED:
            return detail
        with tenant_session(tenant_id) as session:
            version = version_row(session, draft_id, version_id)
            variants = tuple(
                _variant_record(row)
                for row in session.scalars(
                    select(orm.CopyVariant)
                    .where(
                        orm.CopyVariant.draft_id == draft_id,
                        orm.CopyVariant.version_id == version_id,
                    )
                    .order_by(orm.CopyVariant.ordinal)
                )
            )
            media = tuple(
                _image_record(row)
                for row in session.scalars(
                    select(orm.ImageAsset)
                    .where(
                        orm.ImageAsset.draft_id == draft_id, orm.ImageAsset.version_id == version_id
                    )
                    .order_by(orm.ImageAsset.position)
                )
            )
            shown = replace(
                detail,
                status=GENERATED,
                failure_reason=None,
                failure_detail=None,
                variants=variants,
                media=media,
                image=media[0] if media else None,
                selected_variant_id=None,
                viewed_version_id=version_id,
                is_version_preview=True,
                can_restore_version=detail.status in {GENERATED, REJECTED, FAILED, APPROVED},
                requires_ai_disclosure=version.requires_ai_disclosure,
            )
        # this version may have something to say when the one in use has not
        return self._with_published(tenant_id, {draft_id: shown})[draft_id]

    def restore_version(self, *, tenant_id: UUID, draft_id: UUID, version_id: UUID) -> DraftDetail:
        from qualify_api.creative.versions import restore

        with tenant_session(tenant_id) as session:
            parent_id = session.scalar(
                select(orm.ContentDraft.parent_draft_id).where(orm.ContentDraft.id == draft_id)
            )
            if parent_id is not None:
                # VE-10b: a part of a video by parts gets what «Pedir otra versión» of a
                # part gets — the parent's fence, its unmade final retired and refunded,
                # and an approved parent back to the gate (never a dead end)
                from qualify_api.creative.parts import part_changing

                with part_changing(session, tenant_id, parent_id, draft_id, "part_restored"):
                    restore(session, draft_id, version_id)
            else:
                from qualify_api.creative.parts import (
                    PartChangeRefused,
                    lock_finals,
                    withdraw_queued_finals,
                )
                from qualify_api.creative.versions import VersionRefused
                from qualify_api.planner.models import CalendarEvent

                # m-25406928: as «Pedir otra versión» — the calendar, the finals, the piece
                session.scalars(
                    select(CalendarEvent.id)
                    .where(CalendarEvent.post_id == draft_id)
                    .order_by(CalendarEvent.id)
                    .with_for_update()
                ).all()
                lock_finals(session, draft_id)
                session.get(orm.ContentDraft, draft_id, with_for_update=True)
                try:
                    withdraw_queued_finals(
                        session, draft_id, "version_restored", refuse_in_flight=True
                    )
                except PartChangeRefused as exc:
                    raise VersionRefused(str(exc)) from exc
                restore(session, draft_id, version_id)
        return self._require_detail(tenant_id=tenant_id, draft_id=draft_id)

    def approve_version(
        self,
        *,
        tenant_id: UUID,
        draft_id: UUID,
        version_id: UUID,
        variant_id: UUID,
        user_id: UUID,
        seen: str | None = None,
    ) -> DraftDetail:
        """Approve the selected saved variant; a refused approval restores nothing."""
        require_acting_member(tenant_id)
        with tenant_unit_of_work(tenant_id):
            self.restore_version(tenant_id=tenant_id, draft_id=draft_id, version_id=version_id)
            return self.approve(
                tenant_id=tenant_id,
                draft_id=draft_id,
                variant_id=variant_id,
                user_id=user_id,
                seen=seen,
            )

    def video_drafts_state(
        self, *, tenant_id: UUID, draft_id: UUID
    ) -> tuple[str, tuple[Mapping[str, object] | None, ...]] | None:
        """What a screen polling a 1080p final reads every few seconds (m-24820142): the
        draft's status and its draft videos' `params` — two small reads (the draft row,
        `draft_videos_for`) instead of the whole piece. None when the draft is gone."""
        record = self._repo.get_draft(tenant_id=tenant_id, draft_id=draft_id)
        if record is None:
            return None
        videos = self._repo.draft_videos_for(tenant_id=tenant_id, draft_id=draft_id)
        shown = self._shown_blocks(tenant_id, record, videos)
        return record.status, tuple(
            with_shown_block(video.params, shown.get(video.id)) for video in videos
        )

    def _shown_blocks(
        self, tenant_id: UUID, record: DraftRecord, videos: Iterable[Any]
    ) -> dict[UUID, dict[str, Any]]:
        """`final_orders.shown_blocks`: the finals an earlier revision ordered. Read only
        when one of `videos`, already at hand, waits for its final."""
        waiting = (DRAFT_FINAL_SCHEDULED, DRAFT_RENDERING)
        if not any((draft_state(v.params) or {}).get("status") in waiting for v in videos):
            return {}
        if (
            record.status not in (APPROVED, GENERATED)
            or record.parent_draft_id
            or not has_queue(self)
        ):
            return {}
        with tenant_session(tenant_id) as session:
            return shown_blocks(session, record.id)

    def get_drafts(self, *, tenant_id: UUID, draft_ids: Sequence[UUID]) -> dict[UUID, DraftDetail]:
        """Several drafts at once, by id — what a gallery polling N pieces reads, in a
        constant number of statements instead of five per draft. Ids not visible in this
        tenant are absent. The reaper runs first, as on listing (§7.4), so a draft
        orphaned by a dead process shows as failed, never as an eternal spinner."""
        if not draft_ids:
            return {}
        self._sweep(tenant_id)
        bundles = self._repo.details_for(tenant_id=tenant_id, draft_ids=draft_ids)
        details = self._with_published(
            tenant_id, {draft_id: _detail(bundle) for draft_id, bundle in bundles.items()}
        )
        details = self._with_previews(tenant_id, details)
        waiting = self._waiting(tenant_id, list(details.values()))
        return {
            draft_id: replace(detail, waiting_vendor=True) if draft_id in waiting else detail
            for draft_id, detail in details.items()
        }

    def _with_published(
        self, tenant_id: UUID, details: dict[UUID, DraftDetail]
    ) -> dict[UUID, DraftDetail]:
        """Marks the published ones among those that have something left to say (`note`)."""
        asked = [draft_id for draft_id, detail in details.items() if detail.notes]
        if not asked or not isinstance(self._repo, PostgresContentRepository):
            return details
        from qualify_api.planner.models import CalendarEvent

        with tenant_session(tenant_id) as session:
            out = set(
                session.scalars(
                    select(CalendarEvent.post_id).where(
                        CalendarEvent.post_id.in_(asked), CalendarEvent.status == "published"
                    )
                )
            )
        return {
            draft_id: replace(detail, published=True) if draft_id in out else detail
            for draft_id, detail in details.items()
        }

    def list_drafts(
        self,
        *,
        tenant_id: UUID,
        brand_id: UUID,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[DraftRecord, ...]:
        """Listing runs the reaper first (design §7.4: the reaper runs on listing), so a
        draft orphaned by a dead process shows up as ``failed/timeout``, never as an
        eternal spinner."""
        if status is not None and status not in DRAFT_STATUSES:
            raise ValueError(f"unknown draft status {status!r}")
        self._sweep(tenant_id)
        return self._repo.list_drafts(
            tenant_id=tenant_id, brand_id=brand_id, status=status, limit=limit, offset=offset
        )

    # -- HITL #2 ------------------------------------------------------------

    @fenced_copy_edit
    def edit_variant(
        self,
        *,
        tenant_id: UUID,
        variant_id: UUID,
        copy: CopyPayload,
        user_id: UUID,
        expected_revision: int | None = None,
    ) -> tuple[HardFailure, ...]:
        """Re-run layer 1 over the human's edit; store ``edited_copy`` ONLY when it
        passes. A forbidden claim is not overridable by anyone (§4.4) — the failures
        come back to the UI verbatim and the row keeps the last good copy. ``user_id``
        is part of the audit contract; this slice logs it (no editor column yet)."""
        variant = self._repo.get_variant(tenant_id=tenant_id, variant_id=variant_id)
        if variant is None:
            raise UnknownVariant(str(variant_id))
        draft = self._repo.get_draft(tenant_id=tenant_id, draft_id=variant.draft_id)
        if draft is None:
            raise UnknownDraft(str(variant.draft_id))
        if expected_revision is not None and (
            type(expected_revision) is not int
            or expected_revision < 1
            or draft.revision != expected_revision
        ):
            raise DraftEditConflict()
        self._refuse_own_media(tenant_id=tenant_id, draft_id=draft.id, brief_id=draft.brief_id)
        # The FSM decides whether this draft may be edited at all, and what an edit does
        # to it — before the rules run, so a published draft is refused, not "validated".
        new_status = apply_transition(draft.status, DraftTrigger.EDIT)
        kit = self._brand.kit(tenant_id=tenant_id, brand_id=draft.brand_id)
        if kit is None:
            raise BrandNotReady(missing=("brand_kit",))
        # The kit's caption length is a TARGET for generation, not a rule for the human
        # (founder, 2026-10-06: «quiero agregar lo que yo quiera en el caption»). Every
        # other layer-1 rule — banned words, forbidden claims, emoji — still holds.
        # m-25026376: likewise the tag-count maximum guides generation; past it the editor
        # only warns (Meta's API takes up to 30). The minimum and the `always`/`never`
        # lists still hold for the human: only the ceiling is lifted, and only here —
        # up to HASHTAG_HARD_LIMIT (30, what Meta's API takes), which the same rule
        # still refuses past it.
        policy = kit.hashtag_policy
        if len(copy.hashtags) > policy.maximum:
            ceiling = max(policy.maximum, min(len(copy.hashtags), HASHTAG_HARD_LIMIT))
            lifted = policy.model_copy(update={"maximum": ceiling})
            kit = kit.model_copy(update={"hashtag_policy": lifted})
        failures = tuple(f for f in check_hard_rules(copy, kit) if f.rule != RULE_CAPTION_LENGTH)
        if failures:
            return failures
        self._repo.set_edited_copy(
            tenant_id=tenant_id, variant_id=variant_id, edited_copy=copy.model_dump(mode="json")
        )
        # m-25406928: a final still in the queue was ordered for the text approved before
        # (one already asked for is left as it is)
        self._withdraw_queued_finals(tenant_id, draft, "text_edited", refuse_in_flight=False)
        # An edit is a new revision of the POST: `approved_revision` keeps pointing at the
        # revision that was approved, and an approved draft goes back to review (the
        # `edit` edge), where approving it again pins the new revision.
        self._repo.bump_revision(tenant_id=tenant_id, draft_id=draft.id)
        if new_status != draft.status:
            self._repo.update_status(
                tenant_id=tenant_id, draft_id=draft.id, new_status=new_status, failure_reason=None
            )
        logger.info(
            "variant %s edited by user %s (draft %s: %s -> %s)",
            variant_id,
            user_id,
            draft.id,
            draft.status,
            new_status,
        )
        return ()

    def variant_copy(self, *, tenant_id: UUID, variant_id: UUID) -> CopyPayload:
        """The copy a variant shows now (the edit when there is one) — what an edit is
        merged over, so fields the editor does not show (the ads slots, the script's
        shots) survive it."""
        variant = self._repo.get_variant(tenant_id=tenant_id, variant_id=variant_id)
        if variant is None:
            raise UnknownVariant(str(variant_id))
        return CopyPayload.model_validate(variant.edited_copy or variant.copy)

    @keeps_expired_refund
    @transactional_dispatch
    def approve(
        self,
        *,
        tenant_id: UUID,
        draft_id: UUID,
        variant_id: UUID,
        user_id: UUID,
        seen: str | None = None,
    ) -> DraftDetail:
        """HITL #2 approval, through the FSM's guarded ``approve`` edge (a variant must
        be picked — the guard makes 'approved without a choice' unrepresentable). The
        copy approved (the operator's edit when there is one) must pass the approval
        guard first — `ApprovalBlocked`, nothing written. `seen`: the images the owner had
        on screen (`text_edit.images_seen`); `ApprovalUnseen` when they are not these."""
        require_acting_member(tenant_id)
        if has_queue(self):
            with tenant_session(tenant_id) as session:
                lock_piece(session, draft_id)  # `_require_draft` locks the piece: finals first
        record = self._require_draft(tenant_id=tenant_id, draft_id=draft_id)
        if record.try_key is not None and record.parent_draft_id is None:
            raise TryNotAPiece()
        kind_of = getattr(self._repo, "brief_kind", None)
        if record.parent_draft_id is not None or (
            callable(kind_of)
            and kind_of(tenant_id=tenant_id, brief_id=record.brief_id)
            == ContentKind.SHOT_VIDEO.value
        ):
            # VE-10b: a video by parts is approved whole (`approve_parts`), never here
            from qualify_api.creative.part_final import ApproveWholeVideo

            raise ApproveWholeVideo()
        # m-25129408 (ADR 50 §13.4 with §12.4): a Clip with AI children (parts and/or
        # character scenes) is approved on ONE path — their seconds, their finals and the
        # Clip assembled again with them
        if self._clip_ai_children(tenant_id, record):
            return self._approve_clip_children(
                tenant_id=tenant_id, clip_id=draft_id, variant_id=variant_id, user_id=user_id
            )
        if has_queue(self):
            # m-25418467: the finals a new text left with nobody making them, before what
            # this approval charges and orders is read
            release_stranded(tenant_id=tenant_id, draft_id=draft_id)
        variant = self._repo.get_variant(tenant_id=tenant_id, variant_id=variant_id)
        if variant is None or variant.draft_id != draft_id:
            raise UnknownVariant(str(variant_id))
        if self._approval_guard is not None:
            self._approval_guard.check(
                tenant_id=tenant_id, draft_id=draft_id, copy=variant.edited_copy or variant.copy
            )
        new_status = apply_transition(
            record.status, DraftTrigger.APPROVE, selected_variant_id=variant_id
        )
        # m-24820142: approving a version with 480p draft videos orders their finals —
        # refused first, with nothing written, if a draft can no longer make one. Only
        # the draft videos are read (`draft_videos_for`): the detail returned is the
        # one full read of the piece.
        drafts = self._waiting_drafts(tenant_id, draft_id)
        if any(draft_expired(draft_state(asset.params) or {}) for asset in drafts):
            raise DraftExpired()
        # CREAR-5 (founder, 2026-10-24): approving orders the finals, and that is when
        # the piece's videos are counted — all or nothing; without enough videos left
        # (`NotEnoughCreations`) nothing is written and the piece waits as it was
        # (`_to_charge`: at a new revision when the current one's row can no longer pay)
        _, taken = self._charge_videos(tenant_id, record)
        # m-25112920: the seconds of the Clip's avatar blocks, each once, on its own row
        blocks = self._charge_clip_blocks(tenant_id, record, taken)
        try:
            with self._approval_gate(tenant_id, draft_id, seen):
                self._repo.set_approved(
                    tenant_id=tenant_id,
                    draft_id=draft_id,
                    new_status=new_status,
                    variant_id=variant_id,
                    user_id=user_id,
                    approved_at=datetime.now(UTC),
                )
        except Exception:
            # only what THIS approval charged is undone
            self._undo_charges(tenant_id, (*((taken,) if taken else ()), *blocks))
            raise
        # the operator's verdict, on the generation's Langfuse trace (plan §8)
        review.score_approval(
            draft_id=draft_id,
            revision=record.revision,
            ordinal=variant.ordinal,
            copy=variant.copy,
            edited_copy=variant.edited_copy,
        )
        try:
            self._order_finals(tenant_id, draft_id, drafts, manual=False)
        except Exception:
            # the approval stands: a video left at its draft on an approved piece shows
            # «Final pendiente» with «Reintentar» (`final_retryable(approved=True)`)
            if isinstance(self.dispatcher, QueueDispatcher):
                raise
            logger.exception("draft %s approved, but its finals could not be ordered", draft_id)
        return self._require_detail(tenant_id=tenant_id, draft_id=draft_id)

    # -- the words on the image (m-25017288) ---------------------------------------------

    def _approval_gate(
        self, tenant_id: UUID, draft_id: UUID, seen: str | None
    ) -> AbstractContextManager[None]:
        """Around the approval: it is of what the owner saw, and the calendar dates an edit
        of the image took off come back (`text_edit.approval_gate`; nothing on an in-memory
        repository)."""
        if not isinstance(self._repo, PostgresContentRepository):
            return nullcontext()
        from qualify_api.creative.image_pipeline.text_edit import approval_gate

        return approval_gate(tenant_id, draft_id, seen)

    def image_text_slides(self, *, tenant_id: UUID, draft_id: UUID) -> tuple[Any, ...]:
        """The images of the piece whose words the owner can change now
        (`text_edit.TextSlide`), () when none."""
        if self._media is None or not isinstance(self._repo, PostgresContentRepository):
            return ()
        from qualify_api.creative.image_pipeline.text_edit import text_slides

        return text_slides(self._media, self._brand, tenant_id=tenant_id, draft_id=draft_id)

    def edit_image_text(
        self,
        *,
        tenant_id: UUID,
        draft_id: UUID,
        position: int,
        layer_id: UUID,
        texts: Mapping[str, str],
        user_id: UUID,
    ) -> Any:
        """Put the owner's words on one image and compose it again over the same photo —
        no image model, no creation (`text_edit.edit_text`; `TextEditRefused` = nothing
        changed)."""
        from qualify_api.creative.image_pipeline.text_edit import (
            NOT_NOW_TEXT,
            TextEditRefused,
            edit_text,
        )

        if self._media is None:
            raise TextEditRefused(NOT_NOW_TEXT)
        result = edit_text(
            self._media,
            self._brand,
            brief_of=lambda brief_id: self._repo.get_brief(tenant_id=tenant_id, brief_id=brief_id),
            tenant_id=tenant_id,
            draft_id=draft_id,
            position=position,
            layer_id=layer_id,
            texts=texts,
            user_id=user_id,
        )
        if result.changed:
            logger.info("image text of draft %s changed by user %s", draft_id, user_id)
        return result

    # -- a video by parts, approved whole (VE-10b m-24921068) ---------------------------

    def _parts_store(self) -> Any:
        """What the parts' joins are read from (`part_join.DbPartJoins` in production;
        the media producer's own when it has one, so tests share theirs)."""
        store = getattr(self, "_part_joins_store", None)
        if store is None:
            store = getattr(self._media, "_part_joins", None)
            if store is None:
                from qualify_api.creative.part_join import DbPartJoins

                store = DbPartJoins()
            self._part_joins_store = store
        return store

    def approve_parts(
        self, *, tenant_id: UUID, parent_id: UUID, variant_id: UUID, user_id: UUID
    ) -> DraftDetail:
        """HITL #2 for a video by parts (ADR 44, F8): the owner approves the WHOLE video
        once, from the joined preview they saw.

        Refused with nothing written: the joined preview is not the join of the parts'
        active versions (`StaleJoinedPreview`), a part is not ready (`PartsNotReady`)
        or expired (`DraftExpired`), the copy fails the approval guard, or the month
        cannot pay EVERY part's seconds (`NotEnoughCreations`, D6/D29: all or nothing).
        Otherwise, in ONE transaction (the parent's row lock serializes double clicks):
        the parts' seconds charged together (`charge_videos_many`; a part whose
        generation is already charged — approved before, «Pedir otra versión» of
        another part — is not charged again), parent and parts approved through the
        state machine (each part with its one inherited text), the parent's join row
        `join_final_pending`, and one final per part still at its vista previa ordered
        in the night lane (ADR 41, following the parent's calendar). Idempotent: a
        second approval of the same preview charges and orders nothing."""
        require_acting_member(tenant_id)
        if isinstance(self._repo, PostgresContentRepository):
            with tenant_unit_of_work(tenant_id) as session:
                session.execute(
                    text("SELECT id FROM content_drafts WHERE id = :p FOR UPDATE"),
                    {"p": parent_id},
                )
                self._approve_parts(tenant_id, parent_id, variant_id, user_id)
        else:
            self._approve_parts(tenant_id, parent_id, variant_id, user_id)
        return self._require_detail(tenant_id=tenant_id, draft_id=parent_id)

    def _approve_parts(
        self, tenant_id: UUID, parent_id: UUID, variant_id: UUID, user_id: UUID
    ) -> None:
        from qualify_api.creative import part_final as pf

        parent = self._require_draft(tenant_id=tenant_id, draft_id=parent_id)
        kind_of = getattr(self._repo, "brief_kind", None)
        if parent.parent_draft_id is not None or not callable(kind_of):
            raise UnknownDraft(str(parent_id))
        if kind_of(tenant_id=tenant_id, brief_id=parent.brief_id) != ContentKind.SHOT_VIDEO.value:
            raise UnknownDraft(str(parent_id))
        variant = self._repo.get_variant(tenant_id=tenant_id, variant_id=variant_id)
        if variant is None or variant.draft_id != parent_id:
            raise UnknownVariant(str(variant_id))
        snapshot = self._parts_store().read(tenant_id=tenant_id, parent_id=parent_id)
        block = (snapshot.joined_block if snapshot is not None else None) or {}
        if (
            parent.status == APPROVED
            and parent.selected_variant_id == variant_id
            and block.get("approved_fingerprint")
            and block.get("approved_fingerprint") == block.get("fingerprint")
        ):
            logger.info("video by parts %s is approved already: nothing charged", parent_id)
            return
        if self._approval_guard is not None:
            self._approval_guard.check(
                tenant_id=tenant_id, draft_id=parent_id, copy=variant.edited_copy or variant.copy
            )
        try:
            new_status = apply_transition(
                parent.status, DraftTrigger.APPROVE, selected_variant_id=variant_id
            )
        except InvalidTransition as exc:
            # m-25434896: «ya está programado» is said only of a video that really is
            if parent.status == STAGED or self._on_calendar(tenant_id, parent_id):
                from qualify_api.creative.parts import (  # noqa: PLC0415
                    PART_SCHEDULED_TEXT,
                    PartVideoScheduled,
                )

                raise PartVideoScheduled(PART_SCHEDULED_TEXT) from exc
            raise
        problem = pf.approval_problem(snapshot, tenant_id)
        if problem == pf.PART_FAILED:
            raise pf.PartFailed()
        if problem == pf.EXPIRED:
            raise DraftExpired(pf.PART_EXPIRED_TEXT)
        if problem == pf.STALE:
            raise pf.StaleJoinedPreview()
        if problem is not None or snapshot is None:
            raise pf.PartsNotReady()
        children = sorted(
            self._repo.parts_of(tenant_id=tenant_id, parent_id=parent_id),
            key=lambda c: c.part_index or 0,
        )
        # D6/D29: every part's REQUESTED seconds, together, all or nothing (a refusal rolls
        # back the revisions `_to_charge` opened); a part already paid is skipped
        # m-25434896: a final to be charged again that could never be sent refuses the
        # approval here, before anything is charged, with the queue or without it
        # the number the owner sees: a removed part leaves no gap
        numbers = {index: n for n, index in enumerate(snapshot.kept_indexes, start=1)}
        for child in children:
            if child.status != GENERATED and self._owed_again(tenant_id, child) is not None:
                try:
                    _refuse_unsendable(self._waiting_drafts(tenant_id, child.id))
                    if self._may_have_been_sent(tenant_id, child.id):
                        raise InvalidTransition(UNCERTAIN_VIDEO_TEXT)
                except InvalidTransition as exc:
                    raise pf.PartCannotBeAsked(numbers[child.part_index], str(exc)) from exc
        charges: list[VideoCharge] = []
        for child in children:
            item = self._to_charge(tenant_id, child)
            if item is not None:
                charges.append(item)
        charged: list[VideoCharge] = []
        if charges and self._creations is not None:
            charged = self._creations.charged_videos_many(
                tenant_id=tenant_id, brand_id=parent.brand_id, charges=charges
            )
        again = {item.draft_id for item in charged if item.recharges}
        try:
            moment = datetime.now(UTC)
            self._repo.set_approved(
                tenant_id=tenant_id,
                draft_id=parent_id,
                new_status=new_status,
                variant_id=variant_id,
                user_id=user_id,
                approved_at=moment,
            )
            approved_before = {c.id for c in children if c.status != GENERATED}
            for child in children:
                if child.id in approved_before:
                    continue  # approved before (its final kept or on its way)
                inherited = self._repo.variants_for(tenant_id=tenant_id, draft_id=child.id)
                if not inherited:
                    raise pf.PartsNotReady()
                chosen = min(inherited, key=lambda v: v.ordinal)
                self._repo.set_approved(
                    tenant_id=tenant_id,
                    draft_id=child.id,
                    new_status=apply_transition(
                        child.status, DraftTrigger.APPROVE, selected_variant_id=chosen.id
                    ),
                    variant_id=chosen.id,
                    user_id=user_id,
                    approved_at=moment,
                )
            assert snapshot.joined_asset_id is not None
            self._repo.set_video_draft(
                tenant_id=tenant_id,
                asset_id=snapshot.joined_asset_id,
                changes={
                    "status": pf.JOIN_FINAL_PENDING,
                    "approved_fingerprint": snapshot.joined_fingerprint,
                    "approved_at": moment.isoformat(),
                    "approved_by": str(user_id),
                    "error": None,
                    # m-25434911: a new approval starts its counts again
                    "join_reopens": 0,
                    "join_parts_changed": False,
                    "join_parts_gone": False,
                },
            )
            ordered = False
            now = time.time()
            try:
                for child in children:
                    waiting = self._waiting_drafts(tenant_id, child.id)
                    if not waiting:
                        continue
                    ordered = True
                    if child.id not in approved_before:
                        self._order_finals(
                            tenant_id, child.id, waiting, manual=False, schedule_for=parent_id
                        )
                    elif _withdrawn(waiting):
                        self._order_finals(
                            tenant_id,
                            child.id,
                            waiting,
                            manual=False,
                            schedule_for=parent_id,
                            again=True,
                        )
                    elif child.id in again:
                        try:
                            self._order_again(tenant_id, child.id, waiting, schedule_for=parent_id)
                        except InvalidTransition as exc:  # found in doubt after the charge
                            raise pf.PartCannotBeAsked(numbers[child.part_index], str(exc)) from exc
                    elif any(
                        final_retryable(draft_state(a.params), now, approved=True) for a in waiting
                    ):
                        # approved earlier and its final failed (its seconds given back,
                        # D9): ordered again the way «Reintentar» does, never re-charged
                        self.retry_final(tenant_id=tenant_id, draft_id=child.id)
            except Exception:
                if isinstance(self.dispatcher, QueueDispatcher):
                    raise
                logger.exception("video by parts %s approved; finals not ordered", parent_id)
            if not ordered and isinstance(self._repo, PostgresContentRepository):
                # every part's 1080p is kept already: the final join can start now
                from qualify_api.creative.parts import open_parent_join_final

                with tenant_session(tenant_id) as session:
                    open_parent_join_final(session, parent_id)
        except Exception:
            if not isinstance(self._repo, PostgresContentRepository):
                # Postgres rolls the charge back with the unit of work
                self._undo_charges(tenant_id, charged)
            raise
        review.score_approval(
            draft_id=parent_id,
            revision=parent.revision,
            ordinal=variant.ordinal,
            copy=variant.copy,
            edited_copy=variant.edited_copy,
        )
        logger.info(
            "video by parts %s approved by user %s: %d parts charged",
            parent_id,
            user_id,
            len(charged),
        )

    def _retry_parts_final(self, *, tenant_id: UUID, record: DraftRecord) -> DraftDetail:
        """«Reintentar» on an approved video by parts: every part whose final failed (or
        went stale) is ordered again the way `retry_final` orders a Clip's (its seconds
        were given back, D9, and are not charged again), and a final join that failed
        goes back to pending with its run opened — it starts from the kept raw finals,
        so nothing is paid to the vendor again. m-25434911: when it failed because its
        parts are not the approved ones, the video goes back to review instead."""
        from qualify_api.creative.part_final import JOIN_FINAL_PENDING
        from qualify_api.creative.parts import open_parent_join_final

        if record.status != APPROVED:
            raise InvalidTransition(f"draft {record.id} is {record.status}, not approved")
        now = time.time()
        done: list[str | None] = []
        # m-25419928: a video that can never be completed asks and orders nothing more; the
        # tap (or one from an older screen) only gives back what is still owed
        dead = self.closed_final(tenant_id=tenant_id, draft_id=record.id) is not None
        for child in self._repo.parts_of(tenant_id=tenant_id, parent_id=record.id):
            if child.status != APPROVED:
                continue
            if dead:
                self._settle_expired_finals(tenant_id, child.id, now)
                done.append(self._retry_answer(tenant_id, child.id))
                continue
            blocks = [
                draft_state(asset.params) for asset in self._screen_videos(tenant_id, child.id)
            ]
            if any(final_retryable(block, now, approved=True) for block in blocks):
                done.append(self.retry_final(tenant_id=tenant_id, draft_id=child.id).final_retry)
            else:
                done.append(self._retry_answer(tenant_id, child.id))
        if dead:
            return self._retried(tenant_id, record.id, done)
        snapshot = self._parts_store().read(tenant_id=tenant_id, parent_id=record.id)
        block = (snapshot.joined_block if snapshot is not None else None) or {}
        if snapshot is not None and block.get("status") == DRAFT_FAILED:
            assert snapshot.joined_asset_id is not None
            if block.get("join_parts_changed") and isinstance(
                self._repo, PostgresContentRepository
            ):
                self._review_changed_parts(tenant_id, record.id, snapshot.joined_asset_id)
                return self._retried(tenant_id, record.id, [])
            done.append("resumed")
            self._repo.set_video_draft(
                tenant_id=tenant_id,
                asset_id=snapshot.joined_asset_id,
                # «Reintentar» starts the counts of lost join children and reopens again
                changes={
                    "status": JOIN_FINAL_PENDING,
                    "error": None,
                    "child_losses": 0,
                    "raw_missing_key": None,
                    "raw_missing_since": None,
                    "join_reopens": 0,
                    "join_parts_changed": False,
                },
            )
        if isinstance(self._repo, PostgresContentRepository):
            with tenant_session(tenant_id) as session:
                open_parent_join_final(session, record.id)
        return self._retried(tenant_id, record.id, done)

    def _review_changed_parts(self, tenant_id: UUID, parent_id: UUID, asset_id: UUID) -> None:
        """m-25434911: an approved video by parts whose parts are not the approved ones goes
        back to the gate and its parts are joined again, to be approved again. Nothing is
        charged, given back nor asked of a vendor. Refused (`InvalidTransition`) while a
        part may not change; on the calendar, `VideoScheduled`."""
        from qualify_api.creative.part_final import VideoScheduled  # noqa: PLC0415
        from qualify_api.creative.parts import (  # noqa: PLC0415
            PartChangeRefused,
            PartVideoScheduled,
            lock_parent_for_part_change,
            open_parent_join,
        )

        try:
            with tenant_unit_of_work(tenant_id) as session:
                status = lock_parent_for_part_change(session, parent_id)
                if status != APPROVED:
                    return
                session.execute(
                    text("UPDATE content_drafts SET status = :s WHERE id = :p"),
                    {"s": apply_transition(status, DraftTrigger.PART_CHANGED), "p": parent_id},
                )
                # no fingerprint: joined again even if today's trims give the old one
                # no longer approved: the row that stays until the join is made again must
                # not read as an approved one, nor keep the date it was built with
                self._repo.set_video_draft(
                    tenant_id=tenant_id,
                    asset_id=asset_id,
                    changes={"fingerprint": None, "approved_fingerprint": None, "created_at": None},
                )
                open_parent_join(session, parent_id)
        except PartVideoScheduled as exc:
            raise VideoScheduled() from exc
        except PartChangeRefused as exc:
            raise InvalidTransition(str(exc)) from exc

    def _generation_revision(self, tenant_id: UUID, record: DraftRecord) -> int:
        """The revision that made the version the piece shows. `record.revision` runs ahead of
        it after a text edit, or after a new version that was cancelled or did not come out."""
        if isinstance(self._repo, PostgresContentRepository) and record.active_version_id:
            with tenant_session(tenant_id) as session:
                revision = session.scalar(
                    select(orm.PieceVersion.revision).where(
                        orm.PieceVersion.id == record.active_version_id,
                        orm.PieceVersion.draft_id == record.id,
                    )
                )
                if revision is not None:
                    return revision
        return record.revision

    def _plays_its_copy(self, tenant_id: UUID, record: DraftRecord) -> bool:
        """Whether this part shows the version it was copied with (m-25388360). Read from
        the brief of the ACTIVE version, never the draft's: a later change that failed
        leaves version 1 shown under a newer brief without the mark. A part made again that
        came out shows a later revision, charged as any other."""
        repo = self._repo
        if (
            record.parent_draft_id is None
            or record.active_version_id is None
            or not isinstance(repo, PostgresContentRepository)
        ):
            return False
        with tenant_session(tenant_id) as session:
            brief_id = session.scalar(
                select(orm.PieceVersion.brief_id).where(
                    orm.PieceVersion.id == record.active_version_id,
                    orm.PieceVersion.draft_id == record.id,
                    orm.PieceVersion.revision == 1,
                )
            )
        if brief_id is None:
            return False
        brief = repo.get_brief(tenant_id=tenant_id, brief_id=brief_id)
        return brief is not None and brief.media.copied_from is not None

    def _drafted(self, tenant_id: UUID, record: DraftRecord) -> tuple[ImageRecord, ...]:
        """The videos with a vendor draft of the version `record` shows."""
        with tenant_session(tenant_id) as session:
            return tuple(
                _image_record(row)
                for row in session.scalars(
                    select(orm.ImageAsset).where(
                        orm.ImageAsset.draft_id == record.id,
                        orm.ImageAsset.version_id == record.active_version_id,
                        orm.ImageAsset.params.has_key("draft"),
                    )
                )
            )

    def _video_charges(self, tenant_id: UUID, draft_id: UUID) -> dict[int, _VideoRow]:
        """The piece's charge rows, by revision, as an approval reads them."""
        with tenant_session(tenant_id) as session:
            return {
                row.revision: _VideoRow(
                    row.status,
                    row.videos,
                    frozenset(row.final_refunded_assets or ()),
                    row.video_seconds,
                    row.final_refund_reason,
                )
                for row in session.execute(
                    select(
                        orm.CreationCharge.revision,
                        orm.CreationCharge.status,
                        orm.CreationCharge.videos,
                        orm.CreationCharge.final_refunded_assets,
                        orm.CreationCharge.video_seconds,
                        orm.CreationCharge.final_refund_reason,
                    ).where(orm.CreationCharge.draft_id == draft_id)
                )
            }

    def _videos_of(self, tenant_id: UUID, record: DraftRecord) -> tuple[int, int]:
        """(videos, requested seconds) approving this generation charges: its Seedance
        videos (a clip 1, a carousel one per animated slide) and their seconds — (0, 0)
        for anything else, without a quota, or when already paid. A final whose seconds
        were given back is not paid: approving orders it again, so it is charged again, that
        video's share only (m-25406928). On a piece still APPROVED (a part whose siblings
        changed) a FAILED one is ordered again as «Reintentar» does: free (D9) — unless it was
        given back because the video could not be completed (`_owed_again`, m-25434896). One
        withdrawn before it was sent waits as any other and is charged again (m-25460119)."""
        if self._creations is None:
            return 0, 0
        if (again := self._owed_again(tenant_id, record)) is not None:
            return again[1].videos, again[1].video_seconds
        owed = drafted = 0
        if isinstance(self._repo, PostgresContentRepository) and record.active_version_id:
            rows = self._video_charges(tenant_id, record.id)
            generation = self._generation_revision(tenant_id, record)
            videos = self._drafted(tenant_id, record)
            if not videos and any(
                r in rows and rows[r].videos > 0 for r in (generation, record.revision)
            ):
                return 0, 0  # no final to order: paid once, whatever came after
            for asset in videos:
                block = draft_state(asset.params) or {}
                if block.get("status") not in (DRAFT_READY, DRAFT_FAILED):
                    continue  # its final is on its way or made: never another paid one
                marked = block.get("charge_revision")
                by = (marked,) if isinstance(marked, int) else (generation, record.revision)
                paid = [rows[r] for r in by if r in rows and rows[r].videos > 0]
                if record.status == APPROVED and block.get("status") == DRAFT_FAILED:
                    owed += not paid
                else:
                    owed += not any(row.pays(asset.id) for row in paid)
            drafted = len(videos)
            if drafted and not owed:
                return 0, 0
        if self._plays_its_copy(tenant_id, record):
            # m-25388360: a part copied from an approved Clip, still as copied — its video
            # was charged when the original was approved
            return 0, 0
        brief = self._repo.get_brief(tenant_id=tenant_id, brief_id=record.brief_id)
        if brief is None:
            return 0, 0
        if brief.media.clip_avatar_block:
            # m-25420979: its price's video is the vista previa of its creation; its
            # seconds are charged with its Clip (`_charge_clip_blocks`)
            return 0, 0
        try:
            price = weight_for(brief)
        except CreationNotOffered:
            return 0, 0
        if 0 < owed < min(drafted, price.videos):
            # the others are made or paid: the share a refund of these gives back
            return owed, refunded_seconds(price.video_seconds, price.videos, owed)
        return price.videos, price.video_seconds

    def _on_calendar(self, tenant_id: UUID, draft_id: UUID) -> bool:
        if not isinstance(self._repo, PostgresContentRepository):
            return False
        with tenant_session(tenant_id) as session:
            return bool(
                session.scalar(
                    text("""
                    SELECT 1 FROM calendar_events
                    WHERE post_id = :p AND status = 'scheduled' LIMIT 1
                """),
                    {"p": draft_id},
                )
            )

    def parts_owed_again(self, *, tenant_id: UUID, parent_id: UUID) -> frozenset[UUID]:
        """m-25434896: the approved parts of a video by parts that approving it charges
        again (`_owed_again`, the rule `approve_parts` follows). Reads only."""
        return frozenset(
            child.id
            for child in self._repo.parts_of(tenant_id=tenant_id, parent_id=parent_id)
            if child.status != GENERATED and self._owed_again(tenant_id, child) is not None
        )

    def _owed_again(self, tenant_id: UUID, record: DraftRecord) -> tuple[int, _VideoRow] | None:
        """m-25434896: (revision, row) of a video this generation shows whose seconds were
        given back because it could not be completed: approving charges that SAME row again.
        A final already made is kept and never asked again. One not made, on a piece that
        waits for approval, goes the ordinary way (a new revision); on a part still approved
        its row is charged and the final ordered again. None for anything else."""
        if not isinstance(self._repo, PostgresContentRepository) or not record.active_version_id:
            return None
        rows = self._video_charges(tenant_id, record.id)
        if not any(row.owed_again for row in rows.values()):
            return None
        shown = (self._generation_revision(tenant_id, record), record.revision)
        videos = self._drafted(tenant_id, record)
        if not videos:  # made without a vendor draft: it is final already
            live = [r for r in shown if r in rows and rows[r].videos > 0]
            if any(not rows[r].owed_again for r in live):
                return None
            return next(((r, rows[r]) for r in live), None)
        for asset in videos:
            block = draft_state(asset.params) or {}
            made = block.get("status") not in (DRAFT_READY, DRAFT_FAILED)
            if not made and record.status != APPROVED:
                continue
            marked = block.get("charge_revision")
            by = (marked,) if isinstance(marked, int) else shown
            paid = [r for r in by if r in rows]
            if any(rows[r].pays(asset.id) for r in paid):
                continue
            for r in paid:
                if rows[r].owed_again and asset.id in rows[r].given_back:
                    return r, rows[r]
        return None

    def _undo_charges(self, tenant_id: UUID, charges: Iterable[VideoCharge]) -> None:
        """Undo what an approval that could not be written charged. A row charged again is
        given back as it was (m-25434896): `uncharge_videos` would forget it was ever owed."""
        if self._creations is None:
            return
        for item in charges:
            if item.recharges:
                self._creations.refund_final(
                    tenant_id=tenant_id,
                    draft_id=item.draft_id,
                    revision=item.revision,
                    reason=VIDEO_INCOMPLETE,
                    asset_ids=item.recharges,
                )
            else:
                self._creations.uncharge_videos(
                    tenant_id=tenant_id, draft_id=item.draft_id, revision=item.revision
                )

    # -- a Clip with AI children, approved on ONE path (m-25129408, ADR 50 §13.4) -------

    def _clip_ai_children(
        self, tenant_id: UUID, record: DraftRecord, version_id: UUID | None = None
    ) -> tuple[Any, ...]:
        """The AI children the Clip plays — THE list that approving, what approving
        charges, the finals, their assembly and «Intentar de nuevo» all read: the «parte
        con IA» children and character scenes (`clip_final.ClipChild`) of a top-level
        Clip, by slot; () for anything else, for a Clip without them, and without the
        children its owner removed, by «Quitar parte» or by leaving its video out of the
        Clip (`_without_unplayed_parts`). `version_id`: as the Clip would be using that
        saved version (`record` carries its brief). An avatar block is not one (its
        seconds go with `_charge_clip_blocks`). Fails closed: a Clip that may have AI
        children on a repository that cannot list them raises."""
        if record.parent_draft_id is not None:
            return ()
        kind_of = getattr(self._repo, "brief_kind", None)
        brief: ContentBrief | None = None
        if callable(kind_of):
            kind = kind_of(tenant_id=tenant_id, brief_id=record.brief_id)
        else:
            brief = self._repo.get_brief(tenant_id=tenant_id, brief_id=record.brief_id)
            kind = None if brief is None else brief.kind.value
        if kind != ContentKind.CLIP.value:
            return ()
        from qualify_api.creative.clip_final import ClipChild, child_kind  # noqa: PLC0415

        parts_of = getattr(self._repo, "parts_of", None)
        if not callable(parts_of):
            from qualify_api.creative.clip_ai_parts import has_ai_part_blocks  # noqa: PLC0415

            brief = brief or self._repo.get_brief(tenant_id=tenant_id, brief_id=record.brief_id)
            store = self._clip_ai_parts_store
            if brief is not None and (
                brief.media.character_scenes
                or has_ai_part_blocks(brief)
                or (store is not None and store.parts_of(tenant_id=tenant_id, clip_id=record.id))
            ):
                # never approved (nor charged) without reading the children it plays
                raise RuntimeError("a Clip with AI children needs a repository that lists them")
            return ()
        found: list[Any] = []
        for child in parts_of(tenant_id=tenant_id, parent_id=record.id):
            child_brief = self._repo.get_brief(tenant_id=tenant_id, brief_id=child.brief_id)
            what = child_kind(child_brief)
            if what is not None and child_brief is not None:
                found.append(ClipChild(child, what, child_brief))
        return self._without_unplayed_parts(tenant_id, record, tuple(found), version_id)

    def _without_unplayed_parts(
        self,
        tenant_id: UUID,
        record: DraftRecord,
        children: tuple[Any, ...],
        version_id: UUID | None,
    ) -> tuple[Any, ...]:
        """m-25389196: `children` without the AI parts the Clip does not play
        (`pieces.unplayed_parts_sql`, the one rule). Character scenes always stay, and in
        doubt a part stays: `_clip_plays_children` then refuses as before."""
        unplayed = getattr(self._repo, "unplayed_parts", None)
        if not callable(unplayed) or not any(c.kind == "ai_part" for c in children):
            return children
        out = unplayed(
            tenant_id=tenant_id,
            clip_id=record.id,
            brief_id=record.brief_id,
            version_id=version_id,
        )
        return tuple(c for c in children if c.kind != "ai_part" or c.record.id not in out)

    def _clip_video(self, tenant_id: UUID, record: DraftRecord) -> ImageRecord | None:
        """The Clip's assembled video (its active version's)."""
        videos = [
            m
            for m in self._repo.media_for(tenant_id=tenant_id, draft_id=record.id)
            if m.media_type == "video"
        ]
        return min(videos, key=lambda m: m.position) if videos else None

    def _videos_only(self, tenant_id: UUID, draft_id: UUID) -> tuple[ImageRecord, ...]:
        media = self._repo.media_for(tenant_id=tenant_id, draft_id=draft_id)
        return tuple(
            sorted((m for m in media if m.media_type == "video"), key=lambda m: m.position)
        )

    def _final_store(self) -> Any:
        store = self._clip_final_store
        if store is None and isinstance(self._repo, PostgresContentRepository):
            from qualify_api.creative.clip_final import PostgresClipFinalStore  # noqa: PLC0415

            store = PostgresClipFinalStore()
        return store

    def _open_clip_final(self, tenant_id: UUID, clip_id: UUID) -> None:
        store = self._final_store()
        if store is not None:
            store.open(tenant_id=tenant_id, clip_id=clip_id)

    def _clip_plays_children(
        self, tenant_id: UUID, brief: ContentBrief, video: ImageRecord, children: Sequence[Any]
    ) -> bool:
        """Whether the Clip the owner saw plays each child as it is now: an AI part's file
        (its preview, or its kept 1080p) is a stretch of the Clip's recipe; a scene's video
        row is the one the assembly laid (`params.local.character_scenes`). A child that
        is not in the video is never charged with it."""
        from qualify_api.creative.clip_final import child_final_key  # noqa: PLC0415

        keys = {s.key for s in brief.media.segments if s.kind == "video"}
        local = (video.params or {}).get("local")
        laid = (
            {
                str(entry.get("draft_id")): str(entry.get("asset_id"))
                for entry in local.get("character_scenes") or ()
                if isinstance(entry, Mapping)
            }
            if isinstance(local, Mapping)
            else {}
        )
        for child in children:
            # a child made without a vendor draft (no `params.draft`) plays its own file
            assets = self._repo.draft_videos_for(
                tenant_id=tenant_id, draft_id=child.id
            ) or self._videos_only(tenant_id, child.id)
            if not assets:
                return False
            asset = assets[0]
            if child.kind == "ai_part":
                files = {asset.object_key, child_final_key(asset.params, asset.object_key)}
                if not keys & {f for f in files if f}:
                    return False
            elif laid.get(str(child.id)) != str(asset.id):
                return False
        return True

    def _approve_clip_children(
        self, *, tenant_id: UUID, clip_id: UUID, variant_id: UUID, user_id: UUID
    ) -> DraftDetail:
        """HITL #2 for a Clip with AI children (§13.4): approved once, its children's
        seconds charged, their 1080p finals ordered and the Clip assembled again with
        them (`clip_final`). Under the Clip's row lock on Postgres, so a double tap waits
        and then finds it approved — nothing charged or ordered twice."""
        if isinstance(self._repo, PostgresContentRepository):
            with tenant_unit_of_work(tenant_id) as session:
                session.execute(
                    text("SELECT id FROM content_drafts WHERE id = :c FOR UPDATE"), {"c": clip_id}
                )
                scored = self._approve_clip_children_locked(tenant_id, clip_id, variant_id, user_id)
        else:
            scored = self._approve_clip_children_locked(tenant_id, clip_id, variant_id, user_id)
        if scored is not None:
            # the operator's verdict, on the generation's trace — after the lock is let go
            variant, revision = scored
            review.score_approval(
                draft_id=clip_id,
                revision=revision,
                ordinal=variant.ordinal,
                copy=variant.copy,
                edited_copy=variant.edited_copy,
            )
        return self._require_detail(tenant_id=tenant_id, draft_id=clip_id)

    def _approve_clip_children_locked(
        self, tenant_id: UUID, clip_id: UUID, variant_id: UUID, user_id: UUID
    ) -> tuple[VariantRecord, int] | None:
        """Refused with NOTHING written nor charged: the variant is not the Clip's, the
        copy fails the approval guard, the Clip is not waiting for approval
        (`InvalidTransition`), a child is not made (`clip_children_not_ready`) or is not
        the one the Clip plays (`clip_children_changed`), a child's draft expired
        (`DraftExpired`), or the month cannot pay EVERY child's requested seconds
        (`NotEnoughCreations`, all or nothing). Otherwise, in one transaction: the
        seconds of every child not charged yet on its own row (`_to_charge`,
        `charged_videos_many`, with the Clip's own videos and avatar blocks), the Clip and
        its children approved through the state machine, the Clip's video marked
        `clip_final_pending`, each child's final ordered (the queue's outbox commits with
        it) and the Clip's `clip_final` run opened. Idempotent: the same approval again
        charges, writes and orders nothing (None). The variant and revision approved, for
        the verdict on its trace."""
        from qualify_api.creative.clip_avatar import ClipAvatarRefused  # noqa: PLC0415
        from qualify_api.creative.clip_final import (  # noqa: PLC0415
            CHILDREN_CHANGED,
            CHILDREN_CHANGED_TEXT,
            CHILDREN_NOT_READY,
            CHILDREN_NOT_READY_TEXT,
            CLIP_FINAL_PENDING,
            FINISH_CLIP_FINAL,
            expired_children,
        )

        # read again under the lock: a double tap finds what the first one wrote
        record = self._require_draft(tenant_id=tenant_id, draft_id=clip_id)
        variant = self._repo.get_variant(tenant_id=tenant_id, variant_id=variant_id)
        if variant is None or variant.draft_id != clip_id:
            raise UnknownVariant(str(variant_id))
        children = self._clip_ai_children(tenant_id, record)
        video = self._clip_video(tenant_id, record)
        if record.status == APPROVED and record.selected_variant_id == variant_id:
            # a double tap, another tab: what the first approval did stands
            logger.info("clip %s is approved already: nothing charged or ordered", clip_id)
            return None
        if self._approval_guard is not None:
            self._approval_guard.check(
                tenant_id=tenant_id, draft_id=clip_id, copy=variant.edited_copy or variant.copy
            )
        new_status = apply_transition(
            record.status, DraftTrigger.APPROVE, selected_variant_id=variant_id
        )
        brief = self._repo.get_brief(tenant_id=tenant_id, brief_id=record.brief_id)
        if video is None or brief is None:
            raise ClipAvatarRefused(
                CHILDREN_NOT_READY, CHILDREN_NOT_READY_TEXT, raw="the Clip has no video"
            )
        for child in children:
            if child.record.status not in (GENERATED, APPROVED):
                raise ClipAvatarRefused(
                    CHILDREN_NOT_READY,
                    CHILDREN_NOT_READY_TEXT,
                    raw=f"child {child.id} is {child.record.status}",
                )
        if not self._clip_plays_children(tenant_id, brief, video, children):
            raise ClipAvatarRefused(CHILDREN_CHANGED, CHILDREN_CHANGED_TEXT)
        waiting = {child.id: self._waiting_drafts(tenant_id, child.id) for child in children}
        if expired_children(waiting):
            raise DraftExpired()
        # m-25406905: decided before anything is written — the text is approved, and
        # nothing of a Clip that can have no final is charged or asked again
        dead = self._clip_is_dead(tenant_id, children)
        # §13.4.2 (D6/D29): every child's REQUESTED seconds not charged yet, on its own
        # row at the revision its final is ordered at (`_to_charge`), with the Clip's own
        # videos and avatar blocks — ONE call, all or nothing (a refusal rolls back the
        # revisions opened for it)
        charges: list[VideoCharge] = []
        own = None if dead else self._to_charge(tenant_id, record)
        if own is not None:
            charges.append(own)
        for child in () if dead else children:
            item = self._to_charge(tenant_id, child.record)
            if item is not None:
                charges.append(item)
        # its own charge may have moved the Clip to a new revision
        record = self._require_draft(tenant_id=tenant_id, draft_id=clip_id)
        if not dead:
            charges.extend(self._clip_avatar_charges(tenant_id, record))
        charged: list[VideoCharge] = []
        if charges and self._creations is not None:
            charged = list(
                self._creations.charged_videos_many(
                    tenant_id=tenant_id, brand_id=record.brand_id, charges=charges
                )
            )
        again = {item.draft_id for item in charged if item.recharges}
        try:
            moment = datetime.now(UTC)
            self._repo.set_approved(
                tenant_id=tenant_id,
                draft_id=clip_id,
                new_status=new_status,
                variant_id=variant_id,
                user_id=user_id,
                approved_at=moment,
            )
            for child in children:
                if child.record.status == APPROVED:
                    continue  # approved with another version of the Clip
                inherited = self._repo.variants_for(tenant_id=tenant_id, draft_id=child.id)
                if not inherited:
                    raise ClipAvatarRefused(
                        CHILDREN_NOT_READY, CHILDREN_NOT_READY_TEXT, raw=f"{child.id}: no text"
                    )
                chosen = min(inherited, key=lambda v: v.ordinal)
                self._repo.set_approved(
                    tenant_id=tenant_id,
                    draft_id=child.id,
                    new_status=apply_transition(
                        child.record.status, DraftTrigger.APPROVE, selected_variant_id=chosen.id
                    ),
                    variant_id=chosen.id,
                    user_id=user_id,
                    approved_at=moment,
                )
            # a child made without a vendor draft is final already: with none to finish,
            # the Clip the owner approved IS its final (as a plain local Clip)
            needs_final = any(
                self._repo.draft_videos_for(tenant_id=tenant_id, draft_id=child.id)
                for child in children
            )
            mark = getattr(self._repo, "set_video_draft", None)
            if needs_final and not callable(mark):
                raise RuntimeError("the Clip's final cannot be marked on this repository")
            # out of the calendar until its final is in place and confirmed
            # (`draft_mode.draft_pending`); never a draft a Seedance final is ordered for
            if needs_final and callable(mark):
                mark(
                    tenant_id=tenant_id,
                    asset_id=video.id,
                    changes={
                        "finish": FINISH_CLIP_FINAL,
                        "status": CLIP_FINAL_PENDING,
                        "approved_revision": record.revision,
                        "approved_at": moment.isoformat(),
                        "approved_by": str(user_id),
                        "preview_object_key": video.object_key,
                        "children": [str(child.id) for child in children],
                        "error": None,
                    },
                )
            now = time.time()
            try:
                for child in () if dead else children:
                    assets = waiting[child.id]
                    if not assets:
                        continue  # its final is kept already (or on its way)
                    if child.record.status != APPROVED:
                        self._order_finals(
                            tenant_id,
                            child.id,
                            assets,
                            manual=False,
                            schedule_for=clip_id,
                        )
                    elif _withdrawn(assets):
                        self._order_finals(
                            tenant_id,
                            child.id,
                            assets,
                            manual=False,
                            schedule_for=clip_id,
                            again=True,
                        )
                    elif child.id in again:
                        self._order_again(tenant_id, child.id, assets, schedule_for=clip_id)
                    elif any(
                        final_retryable(draft_state(a.params), now, approved=True) for a in assets
                    ):
                        # approved earlier and its final failed (its seconds given back,
                        # D9): ordered again the way «Intentar de nuevo» does, never charged
                        self.retry_final(tenant_id=tenant_id, draft_id=child.id)
            except Exception:
                if isinstance(self.dispatcher, QueueDispatcher):
                    raise
                logger.exception("clip %s approved; its children's finals not ordered", clip_id)
            # waits until every child's final is kept; a no-op pass until then
            if needs_final:
                self._open_clip_final(tenant_id, clip_id)
        except Exception:
            if not isinstance(self._repo, PostgresContentRepository):
                # Postgres rolls the charge back with the unit of work
                self._undo_charges(tenant_id, charged)
            raise
        logger.info(
            "clip %s approved by user %s: %d AI child(ren), %d charge(s) taken",
            clip_id,
            user_id,
            len(children),
            len(charged),
        )
        return variant, record.revision

    def _retry_clip_final(
        self, *, tenant_id: UUID, record: DraftRecord, children: Sequence[Any]
    ) -> DraftDetail:
        """«Intentar de nuevo» on an approved Clip with AI children: every child whose final
        failed (or never left) is ordered again — free: its seconds were given back (D9)
        and are never charged again — and an assembly with the finals that failed goes
        back to pending with its run opened (it starts from the kept finals: nothing is
        paid to the vendor again). A child whose vendor draft expired can no longer get a
        final: it is marked so and its seconds given back (once: the refund is per video),
        and then nothing else is ordered nor assembled: the Clip could not be completed
        (m-25406905; `clip_final_view` then says `expired`, with no retry)."""
        from qualify_api.creative.clip_final import (  # noqa: PLC0415
            CLIP_FINAL_PENDING,
            child_final_state,
            failed_block,
        )

        if record.status != APPROVED:
            raise InvalidTransition(f"draft {record.id} is {record.status}, not approved")
        # m-25406905: the screen's own rule, read under the Clip's lock: with no retry
        # offered, a tap from an older screen asks, orders and opens nothing
        view = self.clip_final_view(tenant_id=tenant_id, clip_id=record.id)
        done: list[str | None] = []
        if view is not None and not view.can_retry:
            done = [self._retry_answer(tenant_id, child.id) for child in children]
            return self._retried(tenant_id, record.id, done)
        # a part that can never have its final: the tap only gives its seconds back
        settle_only = view is not None and view.state == "expired"
        now = time.time()
        for child in children:
            if child.record.status != APPROVED:
                continue
            states = [
                child_final_state(a.params, now) for a in self._screen_videos(tenant_id, child.id)
            ]
            self._settle_expired_finals(tenant_id, child.id, now)
            if not settle_only and "failed" in states:
                done.append(self.retry_final(tenant_id=tenant_id, draft_id=child.id).final_retry)
            else:
                done.append(self._retry_answer(tenant_id, child.id))
        if settle_only:
            return self._retried(tenant_id, record.id, ["expired"])
        video = self._clip_video(tenant_id, record)
        if video is not None and failed_block(draft_state(video.params)):
            self._repo.set_video_draft(
                tenant_id=tenant_id,
                asset_id=video.id,
                changes={"status": CLIP_FINAL_PENDING, "error": None},
            )
            done.append("resumed")
        self._open_clip_final(tenant_id, record.id)
        return self._retried(tenant_id, record.id, done)

    def run_clip_final(self, *, tenant_id: UUID, clip_id: UUID) -> bool:
        """The `clip_final` phase (the creative worker, m-25129408): once EVERY AI child's
        1080p is kept, the approved Clip is assembled again from the same recipe with
        them (`clip_final.final_brief`; the scenes laid from their rows, which read their
        finals) and its video row takes the result in place, with each child's final in
        its provenance. Nothing to do (False) while a child's final is on its way or
        failed (the owner's «Intentar de nuevo»), or when the Clip moved on. An assembly
        that fails marks the Clip's block failed and the preview stays. US$0: no vendor."""
        from qualify_api.creative.clip_final import (  # noqa: PLC0415
            CLIP_FINAL_FAILED_TEXT,
            CLIP_FINAL_PENDING,
            FINISH_CLIP_FINAL,
            ChildFinal,
            child_final_key,
            child_final_state,
            final_brief,
            final_seconds,
            final_write,
            preview_key_of,
        )

        record = self._repo.get_draft(tenant_id=tenant_id, draft_id=clip_id)
        if record is None or record.status != APPROVED or record.parent_draft_id is not None:
            return False
        video = self._clip_video(tenant_id, record)
        block = dict(draft_state(video.params) or {}) if video is not None else {}
        if (
            video is None
            or block.get("finish") != FINISH_CLIP_FINAL
            or block.get("status") != CLIP_FINAL_PENDING
            or block.get("approved_revision") != record.revision
        ):
            return False
        children = self._clip_ai_children(tenant_id, record)
        finals: list[ChildFinal] = []
        now = time.time()
        for child in children:
            drafted = self._repo.draft_videos_for(tenant_id=tenant_id, draft_id=child.id)
            # a child made without a vendor draft: its file is final already
            assets = drafted or self._videos_only(tenant_id, child.id)
            if not assets:
                logger.error("clip %s: child %s has no video to finish", clip_id, child.id)
                return False
            for asset in assets:
                state = child_final_state(asset.params, now) if drafted else "kept"
                key = child_final_key(asset.params, asset.object_key)
                preview = preview_key_of(asset)
                if state != "kept" or key is None or preview is None:
                    logger.info("clip %s: child %s final is %s; waits", clip_id, child.id, state)
                    return False
                finals.append(
                    ChildFinal(
                        kind=child.kind,
                        draft_id=child.id,
                        slot=child.record.part_index,
                        revision=self._generation_revision(tenant_id, child.record),
                        asset_id=asset.id,
                        preview_key=preview,
                        final_key=key,
                        seconds=final_seconds(asset.params) if child.kind == "ai_part" else None,
                        params=asset.params or {},
                    )
                )
        assemble = getattr(self._media, "assemble_clip_final", None)
        store = self._final_store()
        if not callable(assemble) or store is None:
            logger.error("clip %s: no assembly or store for its final here", clip_id)
            return False
        _draft, brief, kit = self._final_context(tenant_id, clip_id)
        swaps = {final.preview_key: final for final in finals if final.kind == "ai_part"}
        outcome, digest = assemble(
            tenant_id=tenant_id,
            draft_id=clip_id,
            brief=final_brief(brief, swaps),
            kit=kit,
            revision=record.revision,
            heartbeat=self._heartbeat(tenant_id, clip_id),
            aliases={final.final_key: final.preview_key for final in swaps.values()},
        )
        if outcome.failure is not None or not outcome.media:
            logger.warning(
                "clip %s: final assembly failed (%s); its preview stays", clip_id, outcome.failure
            )
            store.fail(
                tenant_id=tenant_id,
                clip_id=clip_id,
                asset_id=video.id,
                error=CLIP_FINAL_FAILED_TEXT,
            )
            return False
        write = final_write(
            outcome.media[0],
            block=block,
            preview=video,
            revision=record.revision,
            digest=digest,
            finals=finals,
        )
        saved = bool(
            store.save(
                tenant_id=tenant_id,
                clip_id=clip_id,
                asset_id=video.id,
                revision=record.revision,
                write=write,
            )
        )
        if saved:
            logger.info("clip %s: final with %d child final(s) saved", clip_id, len(finals))
        return saved

    def clip_final_view(self, *, tenant_id: UUID, clip_id: UUID) -> Any:
        """`clip_final.ClipFinalView` of an approved Clip with AI children (what the screen
        shows: waiting, failed with «Intentar de nuevo», or ready to review) — None for any
        other piece. Reads only."""
        from qualify_api.creative.clip_final import (  # noqa: PLC0415
            child_final_state,
            final_view,
        )

        record = self._repo.get_draft(tenant_id=tenant_id, draft_id=clip_id)
        if record is None or record.status != APPROVED:
            return None
        video = self._clip_video(tenant_id, record)
        if video is None:
            return None
        children: dict[UUID, tuple[Any, ...]] = {}
        given_back: set[UUID] = set()
        closed: set[UUID] = set()
        for child in self._clip_ai_children(tenant_id, record):
            if child.record.status != APPROVED:
                continue
            assets = self._screen_videos(tenant_id, child.id)
            children[child.id] = tuple(a.params for a in assets)
            states = [child_final_state(a.params) for a in assets]
            # the finals whose refund the screen may speak of
            gone = [
                (a.id, draft_state(a.params) or {})
                for a, state in zip(assets, states, strict=True)
                if state in ("expired", "uncertain", "cancelled")
                or (state == "failed" and (draft_state(a.params) or {}).get("status") == "failed")
            ]
            if "failed" in states:
                stuck, settle = self._closed_videos(tenant_id, child.id)
                if stuck and not settle:
                    closed.add(child.id)
            if gone and self._finals_given_back(tenant_id, child.id, gone):
                given_back.add(child.id)
        view = final_view(draft_state(video.params), children, given_back=given_back, closed=closed)
        if view is None or view.cause is None:
            return view
        words = self._closed_words(tenant_id, record, view.cause)
        return view if words is None else replace(view, owner_text=words)

    def _closed_words(self, tenant_id: UUID, record: DraftRecord, cause: str) -> str | None:
        """`unfinishable.closed_words` (m-25434896): what a CLOSED video says."""
        if not isinstance(self._repo, PostgresContentRepository):
            return None
        from qualify_api.creative.unfinishable import closed_words  # noqa: PLC0415

        return closed_words(self, tenant_id, record, cause)

    def _closed_videos(
        self, tenant_id: UUID, draft_id: UUID, *, approving: bool = False
    ) -> tuple[list[tuple[UUID, Mapping[str, Any]]], bool]:
        """m-25406905: `final_retries.unfixable_videos` of an approved piece. Only with the
        queue: without it «Intentar de nuevo» always orders again. Reads only."""
        if not has_queue(self):
            return [], False
        from qualify_api.creative.final_retries import unfixable_videos  # noqa: PLC0415

        with tenant_session(tenant_id) as session:
            draft = session.get(orm.ContentDraft, draft_id)
            if draft is None or draft.status != APPROVED:
                return [], False
            return unfixable_videos(session, draft, moment=datetime.now(UTC), approving=approving)

    def _screen_videos(self, tenant_id: UUID, draft_id: UUID) -> tuple[ImageRecord, ...]:
        """`draft_videos_for`, with a final somebody still has on its way as such
        (m-25406905, `final_orders.coming_blocks`): left to age it would read as half-made,
        offering a retry and, past its draft's days, giving back what is paid. Reads only."""
        assets = self._repo.draft_videos_for(tenant_id=tenant_id, draft_id=draft_id)
        if not has_queue(self) or not any(final_stale(draft_state(a.params)) for a in assets):
            return assets
        from qualify_api.creative.final_orders import coming_blocks  # noqa: PLC0415

        with tenant_session(tenant_id) as session:
            shown = coming_blocks(session, draft_id)
        return tuple(replace(a, params=with_shown_block(a.params, shown.get(a.id))) for a in assets)

    def parts_final_params(
        self, *, tenant_id: UUID, parent_id: UUID
    ) -> list[Mapping[str, object] | None]:
        """The videos of the approved parts of a video by parts, as `_screen_videos` reads
        them: what its screen says while its final is made (m-25419928). Reads only, in one
        transaction: a card asks it on every look."""
        unit = (
            tenant_unit_of_work(tenant_id)
            if isinstance(self._repo, PostgresContentRepository)
            else nullcontext()
        )
        with unit:
            return [
                asset.params
                for child in self._repo.parts_of(tenant_id=tenant_id, parent_id=parent_id)
                if child.status == APPROVED
                for asset in self._screen_videos(tenant_id, child.id)
            ]

    def _clip_is_dead(self, tenant_id: UUID, children: Sequence[Any]) -> bool:
        """Whether a part of the Clip approved before will never have its final: in doubt,
        cancelled, expired, or with no retry that can work — the Clip then has none either,
        and nothing of it is charged or asked again (m-25406905). Asked before approving, so
        the Clip waiting at the gate does not count as thrown out. Reads only."""
        from qualify_api.creative.clip_final import child_final_state  # noqa: PLC0415

        for child in children:
            if child.record.status not in (APPROVED, GENERATED):
                continue
            states = {
                child_final_state(asset.params)
                for asset in self._screen_videos(tenant_id, child.id)
            }
            if child.record.status == GENERATED:
                # m-25460059: a part whose making again was cancelled or did not come out
                # shows its previous video, `generated`: a final in doubt is never asked
                # again (it could be paid twice). Only the doubt
                if "uncertain" in states:
                    return True
                continue
            if states & {"uncertain", "cancelled", "expired"}:
                return True
            # m-25434896: a final to be charged again that may already have been sent
            owed = self._owed_again(tenant_id, child.record) is not None
            if owed and self._may_have_been_sent(tenant_id, child.id):
                return True
            if "failed" in states and self._closed_videos(tenant_id, child.id, approving=True)[0]:
                return True
        return False

    def closed_final(self, *, tenant_id: UUID, draft_id: UUID) -> str | None:
        """What the owner of an approved video reads when no retry can give it its final
        (m-25406905); None while «Intentar de nuevo» can still do something. A Clip with AI
        children says it in `clip_final_view`. Reads only."""
        from qualify_api.creative.final_retries import closed_final_text  # noqa: PLC0415

        record = self._repo.get_draft(tenant_id=tenant_id, draft_id=draft_id)
        if record is None or record.status != APPROVED or not has_queue(self):
            return None
        kind = self._repo.brief_kind(tenant_id=tenant_id, brief_id=record.brief_id)
        if kind == ContentKind.SHOT_VIDEO.value:
            return self._closed_parts_final(tenant_id, draft_id)
        if self._clip_ai_children(tenant_id, record):
            return None
        closed, settle = self._closed_videos(tenant_id, draft_id)
        if not closed or settle:
            return None
        lost = [asset_id for asset_id, block in closed if block.get(FINAL_LOST)]
        if lost and len(lost) == len(closed):
            from qualify_api.creative.final_recovery import seconds_given_back  # noqa: PLC0415

            with tenant_session(tenant_id) as session:
                seconds = seconds_given_back(session, draft_id, lost)
            return lost_final_text(
                given_back=self._finals_given_back(tenant_id, draft_id, closed), seconds=seconds
            )
        return closed_final_text(given_back=self._finals_given_back(tenant_id, draft_id, closed))

    def _closed_parts_final(self, tenant_id: UUID, parent_id: UUID) -> str | None:
        """`closed_final` of a video by parts: `_dead_parts_final`'s words, or the closed
        video's (m-25434896)."""
        dead = self._dead_parts_final(tenant_id, parent_id)
        if dead is None:
            return None
        cause, words = dead
        if cause is None:
            return words
        record = self._repo.get_draft(tenant_id=tenant_id, draft_id=parent_id)
        assert record is not None  # its parts were just read
        return self._closed_words(tenant_id, record, cause) or words

    def _dead_parts_final(self, tenant_id: UUID, parent_id: UUID) -> tuple[str | None, str] | None:
        """Whether a video by parts can never be completed (m-25419928), as (why, words);
        why is None while an expired part is still to be settled. One part that will never
        have its final ends the whole video, whatever the others do. Every part is read:
        while an expired one still holds its seconds the tap stays, to give them back
        (`CHILD_EXPIRED_UNSETTLED_TEXT`, the Clip's own rule). A part's file lost under
        the final join ends it too (m-25434896). Reads only."""
        from qualify_api.creative.clip_final import (  # noqa: PLC0415
            CHILD_EXPIRED_TEXT,
            CHILD_EXPIRED_UNSETTLED_TEXT,
            child_final_state,
        )
        from qualify_api.creative.final_retries import closed_final_text  # noqa: PLC0415

        joined = self._repo.draft_videos_for(tenant_id=tenant_id, draft_id=parent_id)
        if any(
            (draft_state(a.params) or {}).get("status") in ("final_ready", "final") for a in joined
        ):
            return None  # its final is made: nothing about its parts ends it
        found: dict[str, dict[UUID, list[tuple[UUID, Mapping[str, Any]]]]] = {}
        #: m-25434896: cancelled unsent because of the close; a cause only when alone
        unsent: list[tuple[str, UUID, UUID, Mapping[str, Any]]] = []
        for part in self._repo.parts_of(tenant_id=tenant_id, parent_id=parent_id):
            if part.status != APPROVED:
                continue
            stuck: set[UUID] = set()
            videos = self._screen_videos(tenant_id, part.id)
            if any(child_final_state(a.params) == "failed" for a in videos):
                closed, settle = self._closed_videos(tenant_id, part.id)
                stuck = set() if settle else {asset_id for asset_id, _ in closed}
            for asset in videos:
                block = draft_state(asset.params) or {}
                state: str = child_final_state(asset.params)
                if block.get(FINAL_LOST):
                    state = "lost"
                elif state == "expired" and _unsettled_expiry(block):
                    state = "unsettled"
                elif asset.id in stuck:
                    state = "closed"
                elif state in ("failed", "kept", "waiting"):
                    continue
                if block.get(FINAL_UNSENT):
                    unsent.append((state, part.id, asset.id, block))
                    continue
                found.setdefault(state, {}).setdefault(part.id, []).append((asset.id, block))

        snapshot = self._parts_store().read(tenant_id=tenant_id, parent_id=parent_id)
        join = (snapshot.joined_block if snapshot is not None else None) or {}
        parts_gone = join.get("status") == DRAFT_FAILED and bool(join.get("join_parts_gone"))
        if not found and not parts_gone:
            for state, part_id, asset_id, block in unsent:
                found.setdefault(state, {}).setdefault(part_id, []).append((asset_id, block))

        def given_back(state: str) -> bool:
            return all(
                self._finals_given_back(tenant_id, part, videos)
                for part, videos in found[state].items()
            )

        if "unsettled" in found:
            return None, CHILD_EXPIRED_UNSETTLED_TEXT
        if "lost" in found:
            return "lost", lost_part_text(given_back=given_back("lost"))
        if "expired" in found:
            words = CHILD_EXPIRED_TEXT
            if not given_back("expired"):
                words = words.replace(_REFUND_SENTENCE, "")
            return "expired", words
        if "uncertain" in found:
            return "stopped", UNCERTAIN_VIDEO_TEXT
        for state, cause in (("cancelled", "cancelled"), ("closed", "stopped")):
            if state in found:
                return cause, closed_final_text(given_back=given_back(state))
        if parts_gone:
            return "lost", lost_part_text(given_back=False)
        return None

    def _settle_expired_finals(self, tenant_id: UUID, draft_id: UUID, now: float) -> None:
        """Mark each video whose final can no longer be made because its vista previa
        expired, and give its seconds back (once: the refund is per video)."""
        from qualify_api.creative.clip_final import child_final_state  # noqa: PLC0415

        expired = tuple(
            asset.id
            for asset in self._screen_videos(tenant_id, draft_id)
            if child_final_state(asset.params, now) == "expired"
            # newly expired: not marked (nor given back) yet
            and (draft_state(asset.params) or {}).get("error") != DRAFT_EXPIRED_TEXT
            and final_retryable(draft_state(asset.params), now, approved=True)
        )
        for asset_id in expired:
            self._repo.set_video_draft(
                tenant_id=tenant_id,
                asset_id=asset_id,
                changes={"status": DRAFT_FAILED, "error": DRAFT_EXPIRED_TEXT},
            )
        if expired:
            self._refund_final_part(tenant_id, draft_id, "draft_expired", expired)

    def _finals_given_back(
        self, tenant_id: UUID, draft_id: UUID, videos: Sequence[tuple[UUID, Mapping[str, Any]]]
    ) -> bool:
        """Whether the ledger records every one of these videos' finals as given back, on
        the charge that paid each (its `charge_revision`; a block without one was never
        charged again, so any charge of the piece that records it)."""
        if self._creations is None:
            return False
        for asset_id, block in videos:
            paid_at = block.get("charge_revision")
            if asset_id not in self._creations.final_given_back(
                tenant_id=tenant_id,
                draft_id=draft_id,
                revision=paid_at if isinstance(paid_at, int) else None,
            ):
                return False
        return True

    def _clip_avatar_charges(self, tenant_id: UUID, record: DraftRecord) -> tuple[Any, ...]:
        """m-25112920: the `VideoCharge` of each avatar block of this Clip its recipe
        plays and no approval charged yet — on the BLOCK's own charge row, so approving
        another version of the Clip never charges it twice. Empty without blocks, for
        anything but a top-level Clip, or without a quota; no lookup at all unless a
        stretch can be a block. (D3 still holds for the owner's own stretches.)"""
        if self._creations is None or record.parent_draft_id is not None:
            return ()
        brief = self._repo.get_brief(tenant_id=tenant_id, brief_id=record.brief_id)
        if brief is None or brief.kind is not ContentKind.CLIP:
            return ()
        from qualify_api.creative.clip_avatar import (  # noqa: PLC0415
            clip_block_charges,
            db_generated_sources,
        )

        resolver = self._clip_avatar_sources
        if resolver is None:
            if not isinstance(self._repo, PostgresContentRepository):
                return ()
            resolver = db_generated_sources
        return clip_block_charges(
            tenant_id=tenant_id,
            clip_id=record.id,
            brief=brief,
            sources=lambda keys: resolver(tenant_id, keys),
        )

    def _charge_clip_blocks(
        self, tenant_id: UUID, record: DraftRecord, taken: VideoCharge | None
    ) -> tuple[Any, ...]:
        """Charge the Clip's uncharged avatar blocks with its approval, all or nothing;
        when the month cannot pay them, what the Clip's own approval charged is undone
        too (`NotEnoughCreations`, nothing written). Only the blocks THIS call charged
        (`charged_videos_many`) — what a failed approval undoes; a block another approval
        charged meanwhile is never undone here."""
        charges = self._clip_avatar_charges(tenant_id, record)
        if not charges or self._creations is None:
            return ()
        try:
            charged = self._creations.charged_videos_many(
                tenant_id=tenant_id, brand_id=record.brand_id, charges=charges
            )
        except Exception:
            self._undo_charges(tenant_id, (taken,) if taken else ())
            raise
        return tuple(charged)

    def _charge_videos(
        self, tenant_id: UUID, record: DraftRecord
    ) -> tuple[int, VideoCharge | None]:
        """(the revision charged, what was taken) for this approval's own videos; nothing
        (None) without a video, without a quota, or when what it shows is paid already. On
        Postgres the new revision (`_to_charge`) and the charge are one transaction under the
        piece's lock: without enough seconds neither is written, and a second approval at the
        same time reads what the first one charged."""
        if self._creations is None:
            return record.revision, None
        if not isinstance(self._repo, PostgresContentRepository):
            return self._charge_videos_at(tenant_id, record)
        with tenant_unit_of_work(tenant_id):
            now = self._require_draft(tenant_id=tenant_id, draft_id=record.id)
            return self._charge_videos_at(tenant_id, now)

    def _charge_videos_at(
        self, tenant_id: UUID, record: DraftRecord
    ) -> tuple[int, VideoCharge | None]:
        item = self._to_charge(tenant_id, record)
        if item is None or self._creations is None:
            return record.revision, None
        taken = self._creations.charged_videos_many(
            tenant_id=tenant_id, brand_id=record.brand_id, charges=(item,)
        )
        return item.revision, next(iter(taken), None)

    def _to_charge(self, tenant_id: UUID, record: DraftRecord) -> VideoCharge | None:
        """What approving `record` charges, and where; None when nothing. The charge and the
        final it pays go on ONE revision, the piece's current one: the queue, the worker and
        every refund look for the charge there. When that revision's row can no longer take
        them (given back with a new version that was cancelled or did not come out, or its
        final's seconds given back: m-25406928) the piece moves to a new revision, as an
        edited text does. Writes that revision: only inside the approval's transaction. A row
        given back because the video could not be completed is charged again itself, at its
        own revision (`_owed_again`, m-25434896)."""
        videos, seconds = self._videos_of(tenant_id, record)
        if not videos:
            return None
        if (again := self._owed_again(tenant_id, record)) is not None:
            return VideoCharge(record.id, again[0], videos, seconds)
        revision = record.revision
        if isinstance(self._repo, PostgresContentRepository):
            if record.active_version_id and not self._drafted(tenant_id, record):
                # no final is ordered for it: the row of the generation it shows, once
                revision = self._generation_revision(tenant_id, record)
            else:
                row = self._video_charges(tenant_id, record.id).get(revision)
                if row is not None and (row.status != CHARGED or row.videos > 0):
                    revision = self._repo.bump_revision(tenant_id=tenant_id, draft_id=record.id)
        return VideoCharge(record.id, revision, videos, seconds)

    def approval_videos(
        self, *, tenant_id: UUID, draft_id: UUID, version_id: UUID | None = None
    ) -> tuple[int, CreationsBalance] | None:
        """What approving this piece uses of the month's videos, with the balance — for
        «Al aprobar usas 1 de tus 4 videos del mes» before the owner approves. None when
        no quota is wired, the piece makes no video, or it is not waiting for approval."""
        if self._creations is None:
            return None
        record = self._repo.get_draft(tenant_id=tenant_id, draft_id=draft_id)
        if record is None:
            return None
        if version_id is not None:
            from qualify_api.creative.versions import version_row

            with tenant_session(tenant_id) as session:
                saved_brief = version_row(session, draft_id, version_id).brief_id
            # using it is a new revision waiting for approval (`versions.restore`), with
            # the brief that version was made from
            record = replace(
                record,
                brief_id=saved_brief or record.brief_id,
                active_version_id=version_id,
                status=GENERATED,
                revision=record.revision + 1,
            )
        elif record.status != GENERATED:
            return None
        children = self._clip_ai_children(tenant_id, record, version_id)
        if self._clip_is_dead(tenant_id, children):
            return None  # m-25406905: approving charges nothing
        videos, seconds = self._videos_of(tenant_id, record)
        # m-25112920: the Clip's avatar blocks no approval charged yet, as `approve`
        blocks = self._clip_avatar_charges(tenant_id, record)
        videos += sum(block.videos for block in blocks)
        seconds += sum(block.seconds for block in blocks)
        # m-25129408: and its AI children's requested seconds not charged yet, as `approve`
        for child in children:
            child_videos, child_seconds = self._videos_of(tenant_id, child.record)
            videos += child_videos
            seconds += child_seconds
        if not videos:
            return None
        if version_id is not None:
            balance = self._balance_using_a_version(tenant_id, record)
        else:
            balance = self._creations.balance(tenant_id=tenant_id, brand_id=record.brand_id)
        if balance.unlimited:
            return None  # an unlimited plan: approving uses nothing worth announcing
        if balance.video_in_seconds:
            # ADR 44 F1 = (b): what approving uses, in seconds (as `charge_amount`)
            return (seconds or videos * legacy_seconds_per_video()), balance
        return videos, balance

    def _balance_using_a_version(self, tenant_id: UUID, record: DraftRecord) -> CreationsBalance:
        """The balance `approve_version` charges on: using a saved version first withdraws
        the finals still in the queue and gives their seconds back (m-25406928)."""
        assert self._creations is not None
        giving_back = getattr(self._creations, "balance_giving_back", None)
        if (
            record.parent_draft_id is None
            and isinstance(self._repo, PostgresContentRepository)
            and callable(giving_back)
        ):
            from qualify_api.creative.parts import finals_to_give_back

            with tenant_session(tenant_id) as session:
                finals = finals_to_give_back(session, record.id)
            if finals:
                return giving_back(
                    tenant_id=tenant_id,
                    brand_id=record.brand_id,
                    draft_id=record.id,
                    finals=finals,
                )
        return self._creations.balance(tenant_id=tenant_id, brand_id=record.brand_id)

    def parts_approval_videos(
        self, *, tenant_id: UUID, parent_id: UUID
    ) -> tuple[int, CreationsBalance] | None:
        """What approving a video by parts WHOLE uses of the month's video, with the
        balance (m-24921084, «Al aprobar usas 15 de tus 40 segundos de video del mes»):
        the sum `approve_parts` would charge — every part's requested seconds (ADR 44
        F1 = (b)), a part already charged skipped, exactly as `_videos_of` decides for
        `charge_videos_many`. In the balance's unit (videos under a table without
        seconds). None when no quota is wired or it is not a parent. Reads only."""
        if self._creations is None:
            return None
        parent = self._repo.get_draft(tenant_id=tenant_id, draft_id=parent_id)
        parts_of = getattr(self._repo, "parts_of", None)
        if parent is None or parent.parent_draft_id is not None or not callable(parts_of):
            return None
        balance = self._creations.balance(tenant_id=tenant_id, brand_id=parent.brand_id)
        total = 0
        for child in parts_of(tenant_id=tenant_id, parent_id=parent_id):
            videos, seconds = self._videos_of(tenant_id, child)
            if not videos:
                continue
            if balance.video_in_seconds:
                total += seconds or videos * legacy_seconds_per_video()
            else:
                total += videos
        return total, balance

    def video_seconds_of(self, *, tenant_id: UUID, draft_id: UUID) -> int:
        """The requested seconds of video one more version of this piece uses when it is
        approved (ADR 44 F1 = (b): «Pedir otra versión» of a part uses only its own) — 0
        when it makes no Seedance video or its brief cannot be read."""
        record = self._repo.get_draft(tenant_id=tenant_id, draft_id=draft_id)
        if record is None:
            return 0
        brief = self._repo.get_brief(tenant_id=tenant_id, brief_id=record.brief_id)
        if brief is None:
            return 0
        try:
            return weight_for(brief, redo=True).video_seconds
        except CreationNotOffered:
            return 0

    def recreate(self, *, tenant_id: UUID, draft_id: UUID, user_id: UUID) -> UUID:
        """«Crearla otra vez» (founder, 2026-10-24): a piece whose vista previa expired is
        made again as a NEW piece from the same brief — it uses one vista previa per video
        (`create_draft` charges and refuses as any creation). The expired one stays as it
        was: nothing is charged for it."""
        record = self._require_draft(tenant_id=tenant_id, draft_id=draft_id)
        if record.try_key is not None and record.parent_draft_id is None:
            raise TryNotAPiece()  # m-25205601: a try is not a piece to make again
        brief = self._repo.get_brief(tenant_id=tenant_id, brief_id=record.brief_id)
        if brief is None:
            raise UnknownDraft(f"draft {draft_id} has no readable brief")
        if (
            brief.media.clip_avatar_plan
            or brief.media.character_scenes
            or brief.media.derived_from_brief_id is not None
        ):
            # m-25119867 (R6): a Clip with avatar blocks — waiting for them, or made from
            # them (their videos belong to THIS Clip) — is made again from the editor,
            # never copied: refused before anything is written or charged
            from qualify_api.creative.clip_avatar import (  # noqa: PLC0415
                RECREATE_FROM_EDITOR_CODE,
                RECREATE_FROM_EDITOR_TEXT,
                ClipAvatarRefused,
            )

            raise ClipAvatarRefused(RECREATE_FROM_EDITOR_CODE, RECREATE_FROM_EDITOR_TEXT)
        return self.create_draft(
            tenant_id=tenant_id,
            brand_id=record.brand_id,
            brief=brief,
            user_id=user_id,
            keeps_design=True,  # m-25195547: the same piece again
        )

    # -- Seedance 2.5 finals (m-24820142) -----------------------------------------------

    def _waiting_drafts(self, tenant_id: UUID, draft_id: UUID) -> tuple[ImageRecord, ...]:
        """The draft's videos still at their 480p draft (never finalized, or failed)."""
        return tuple(
            asset
            for asset in self._repo.draft_videos_for(tenant_id=tenant_id, draft_id=draft_id)
            if (draft_state(asset.params) or {}).get("status") in (DRAFT_READY, DRAFT_FAILED)
        )

    def _order_finals(
        self,
        tenant_id: UUID,
        draft_id: UUID,
        assets: tuple[ImageRecord, ...],
        *,
        manual: bool = True,
        schedule_for: UUID | None = None,
        again: bool = False,
    ) -> None:
        """`schedule_for` (VE-10b): the piece whose publications set the night lane — a
        part's finals follow its video by parts' calendar, not their own (a part is
        never on the calendar). `again` (m-25434896): a final charged again on the same
        revision, whose earlier job is spent: it takes the next attempt."""
        if not assets:
            return
        from qualify_api.creative.final_review import configured_night_hours, schedule_final

        moment = datetime.now(UTC)
        # VE-10b: the revision whose charge row pays these finals — a refund later goes
        # there, even if the piece has moved to another revision since
        ordered_by = self._repo.get_draft(tenant_id=tenant_id, draft_id=draft_id)
        context = getattr(self._repo, "final_schedule_context", lambda **_: ("UTC", ()))
        timezone, publications = context(tenant_id=tenant_id, draft_id=schedule_for or draft_id)
        deferred = bool(getattr(self.dispatcher, "supports_deferred_final", False))
        night_start, night_end = configured_night_hours()
        for asset in assets:
            source = draft_state(asset.params) or {}
            created = source.get("created_at")
            policy = schedule_final(
                now=moment,
                timezone=timezone,
                publications=publications,
                preview_created_at=float(created) if isinstance(created, int | float) else None,
                manual=manual or not deferred,
                night_start=night_start,
                night_end=night_end,
            )
            # a new attempt per order: a run that read an older one (or a run of this
            # one that already took it) never makes it again — `claim_final`
            self._repo.set_video_draft(
                tenant_id=tenant_id,
                asset_id=asset.id,
                changes={
                    "status": (
                        "final_scheduled" if policy.not_before > moment else DRAFT_RENDERING
                    ),
                    "error": None,
                    "rendering_at": None if deferred else time.time(),
                    "final_not_before": policy.not_before.isoformat(),
                    "final_deadline": policy.deadline.isoformat() if policy.deadline else None,
                    "final_lane": policy.lane,
                    "final_priority": policy.priority,
                    "final_origin": "manual" if manual else "approval",
                    "final_nightly": policy.lane == "nightly",
                    "final_batch_not_before": policy.not_before.isoformat(),
                    "attempt": uuid4().hex,
                    "claim": None,
                    # an approval pays at the current revision; ordering it again
                    # («Reintentar») is still paid by the row that paid it before
                    "charge_revision": (
                        source["charge_revision"]
                        if manual and isinstance(source.get("charge_revision"), int)
                        else None
                        if ordered_by is None
                        else ordered_by.revision
                    ),
                    # a cancelled final ordered again is not cancelled any more: if this
                    # one fails, «Reintentar» works (m-25406928)
                    "failure_reason": None,
                    # charged again after it was lost: the new final is not lost (m-25419928)
                    **({FINAL_LOST: None} if source.get(FINAL_LOST) else {}),
                    **({FINAL_UNSENT: None} if source.get(FINAL_UNSENT) else {}),
                    **(self._next_attempt(tenant_id, draft_id, asset) if again else {}),
                },
            )
        if self.dispatcher is None:
            return
        try:
            self.dispatcher.dispatch_finalize(tenant_id=tenant_id, draft_id=draft_id)
        except Exception:
            # nothing will make them: back to failed, so «Reintentar» shows at once
            # instead of after `FINAL_STALE_SECONDS`
            for asset in assets:
                self._repo.set_video_draft(
                    tenant_id=tenant_id,
                    asset_id=asset.id,
                    changes={"status": DRAFT_FAILED, "error": FINAL_NOT_ORDERED_TEXT},
                )
            self._refund_final_part(
                tenant_id, draft_id, "final_not_ordered", tuple(a.id for a in assets)
            )
            raise

    def _may_have_been_sent(self, tenant_id: UUID, draft_id: UUID) -> bool:
        """Whether a waiting video of the draft has a final in doubt (`final_in_doubt`)."""
        if not isinstance(self._repo, PostgresContentRepository):
            return False
        from qualify_api.creative.final_retries import final_in_doubt  # noqa: PLC0415

        return any(
            final_in_doubt(tenant_id=tenant_id, draft_id=draft_id, asset_id=asset.id)
            for asset in self._waiting_drafts(tenant_id, draft_id)
        )

    def _order_again(
        self,
        tenant_id: UUID,
        draft_id: UUID,
        assets: tuple[ImageRecord, ...],
        *,
        schedule_for: UUID,
    ) -> None:
        """m-25434896: what approving does with the finals (`assets`: those not kept yet)
        of a child approved before whose charge row it has just paid AGAIN — the video was
        closed as impossible to complete. Unlike «Intentar de nuevo» they were paid, so
        the vendor is never asked twice for one job (`final_retries.resume_paid_final`):
        a paid task is finished with its own job, one already on its way is waited for
        again, and only one never sent is ordered anew, at the next attempt. One that may
        have been sent raises here, after the charge: the whole approval is rolled back
        (the queue's transaction). Without the queue there are no jobs to reuse: every
        asset is ordered."""
        if getattr(self.dispatcher, "supports_deferred_final", False):
            from qualify_api.creative.final_retries import resume_paid_final  # noqa: PLC0415

            unsent: list[ImageRecord] = []
            for asset in assets:
                outcome = resume_paid_final(
                    tenant_id=tenant_id, draft_id=draft_id, asset_id=asset.id
                )
                if outcome == "doubt":
                    raise InvalidTransition(UNCERTAIN_VIDEO_TEXT)
                if outcome == "order":
                    unsent.append(asset)
            assets = tuple(unsent)
        self._order_finals(
            tenant_id, draft_id, assets, manual=False, schedule_for=schedule_for, again=True
        )

    def _next_attempt(
        self, tenant_id: UUID, draft_id: UUID, asset: ImageRecord
    ) -> dict[str, object]:
        """The draft block's changes for a new job of a video that had one: a job of the
        same attempt would be taken for it (`uq_creative_jobs_step`) and nothing made."""
        if not isinstance(self._repo, PostgresContentRepository):
            return {}
        with tenant_session(tenant_id) as session:
            last = session.scalar(
                text("""
                SELECT max(final_attempt) FROM creative_jobs
                WHERE draft_id = :d AND kind = 'final' AND position = :p
            """),
                {"d": draft_id, "p": asset.position},
            )
        if last is None:
            return {}
        return {
            "final_attempt": int(last) + 1,
            "final_local_retries": 0,
            "final_retry_exhausted": False,
            "final_transient_failure": False,
        }

    def review_final(self, *, tenant_id: UUID, draft_id: UUID, user_id: UUID) -> tuple[Any, ...]:
        """Panel-only manifest of the objects to show, with safe legacy hash backfill."""
        from qualify_api.creative.final_review import review_manifest

        if self._media is None:
            raise ValueError("El video todavía no está listo para revisar.")
        return review_manifest(
            tenant_id=tenant_id,
            draft_id=draft_id,
            user_id=user_id,
            digest_object=lambda key: self._media.final_object_digest(tenant_id, key),
        )

    def confirm_final(
        self,
        *,
        tenant_id: UUID,
        draft_id: UUID,
        user_id: UUID,
        expected: Sequence[Any],
    ) -> DraftDetail:
        from qualify_api.creative.final_review import confirm_final

        confirm_final(tenant_id=tenant_id, draft_id=draft_id, user_id=user_id, expected=expected)
        return self._require_detail(tenant_id=tenant_id, draft_id=draft_id)

    @keeps_expired_refund
    @transactional_dispatch
    def retry_final(self, *, tenant_id: UUID, draft_id: UUID) -> DraftDetail:
        """Order again the finals that failed (or were left half-made by a dead process:
        `rendering` past `FINAL_STALE_SECONDS` since their own work started, or never
        ordered because ordering failed after the approval was saved) of an
        approved draft — while their drafts live. A draft that expired is marked so (its
        final can no longer be made: the operator regenerates) and the others are
        ordered; `DraftExpired` only when none of them can be. A final still
        legitimately rendering is never ordered twice."""
        from qualify_api.creative.parts import lock_finals  # noqa: PLC0415

        # no queue: no jobs to lock, and no unit of work that would hold the lock
        if getattr(self.dispatcher, "supports_deferred_final", False):
            with tenant_session(tenant_id) as session:
                if has_queue(self):
                    lock_piece(session, draft_id)  # as `release_stranded`, in one order
                else:
                    lock_finals(session, draft_id)  # before anything of the piece
        record = self._require_draft(tenant_id=tenant_id, draft_id=draft_id)
        kind_of = getattr(self._repo, "brief_kind", None)
        if (
            record.parent_draft_id is None
            and callable(kind_of)
            and kind_of(tenant_id=tenant_id, brief_id=record.brief_id)
            == ContentKind.SHOT_VIDEO.value
        ):
            # VE-10b: its parts' finals and its local final join, never a vendor final
            return self._retry_parts_final(tenant_id=tenant_id, record=record)
        children = self._clip_ai_children(tenant_id, record)
        if children:
            # m-25129408: a Clip's AI children's finals and its assembly with them
            return self._retry_clip_final(tenant_id=tenant_id, record=record, children=children)
        if record.status != APPROVED:
            raise InvalidTransition(f"draft {draft_id} is {record.status}, not approved")
        if has_queue(self):
            # m-25406905: with a video no retry can make, nothing more is asked of the
            # vendor for this piece; what it holds still goes back
            stuck, _ = self._closed_videos(tenant_id, draft_id)
            release_stranded(  # m-25418467
                tenant_id=tenant_id, draft_id=draft_id, give_back_only=bool(stuck)
            )
        now = time.time()
        all_assets = self._screen_videos(tenant_id, draft_id)
        if any(
            (draft_state(asset.params) or {}).get("failure_reason") == "cancelled"
            for asset in all_assets
        ):
            raise InvalidTransition(CANCELLED_TEXT)
        if any(
            uncertain_error((draft_state(asset.params) or {}).get("failure_reason"))
            or uncertain_error((draft_state(asset.params) or {}).get("error"))
            for asset in all_assets
        ):
            raise InvalidTransition(UNCERTAIN_VIDEO_TEXT)
        if any(
            (draft_state(asset.params) or {}).get("error") == FINAL_EXPIRED_TEXT
            for asset in all_assets
        ):
            raise DraftExpired(FINAL_EXPIRED_TEXT)
        assets = tuple(
            asset
            for asset in all_assets
            if final_retryable(draft_state(asset.params), now, approved=True)
        )
        expired = tuple(a for a in assets if preview_expired(draft_state(a.params) or {}))
        for asset in expired:
            self._repo.set_video_draft(
                tenant_id=tenant_id,
                asset_id=asset.id,
                changes={"status": DRAFT_FAILED, "error": DRAFT_EXPIRED_TEXT},
            )
        if expired:
            self._refund_final_part(
                tenant_id, draft_id, "draft_expired", tuple(a.id for a in expired)
            )
        gone = {asset.id for asset in expired}
        live = tuple(asset for asset in assets if asset.id not in gone)
        if expired and not live:
            raise DraftExpired()
        # m-25406905: the screen's own rule, under the piece's lock
        if self._closed_videos(tenant_id, draft_id)[0]:
            return self._retried(tenant_id, draft_id, [self._retry_answer(tenant_id, draft_id)])
        done: list[str | None] = []
        if getattr(self.dispatcher, "supports_deferred_final", False):
            from qualify_api.creative.final_retries import retry_final_asset

            initial = []
            for asset in live:
                outcome = retry_final_asset(
                    tenant_id=tenant_id, draft_id=draft_id, asset_id=asset.id
                )
                done.append(outcome)
                if outcome == "initial":
                    initial.append(asset)
            self._order_finals(tenant_id, draft_id, tuple(initial))
        else:
            self._order_finals(tenant_id, draft_id, live)
            done = ["created" for _ in live]
        if not done:
            done.append(self._retry_answer(tenant_id, draft_id))
        return self._retried(tenant_id, draft_id, done)

    def _retry_answer(self, tenant_id: UUID, draft_id: UUID) -> str | None:
        """`final_retries.retry_answer`; None without the queue. Reads only."""
        if not has_queue(self):
            return None
        from qualify_api.creative.final_retries import retry_answer  # noqa: PLC0415

        with tenant_session(tenant_id) as session:
            draft = session.get(orm.ContentDraft, draft_id)
            if draft is None or draft.status != APPROVED:
                return None
            return retry_answer(session, draft, moment=datetime.now(UTC))

    def _retried(
        self, tenant_id: UUID, draft_id: UUID, outcomes: Iterable[str | None]
    ) -> DraftDetail:
        """The piece after a retry, saying what the retry did (`DraftDetail.final_retry`)."""
        from qualify_api.creative.final_retries import one_outcome  # noqa: PLC0415

        return replace(
            self._require_detail(tenant_id=tenant_id, draft_id=draft_id),
            final_retry=one_outcome(o for o in outcomes if o is not None),
        )

    def run_finalize(self, *, tenant_id: UUID, draft_id: UUID) -> None:
        """Make the final of every video of the draft whose final was ordered.

        IDEMPOTENT PER VIDEO: each `rendering` video is first CLAIMED atomically for the
        order this run read (`claim_final`), so two runs of one draft (a retry while an
        older run still works) never pay for the same final twice, and a run never makes
        a final that was ordered again after it read it. Every claimed video ends
        `final` or `failed` with why — an unexpected exception included — and a final
        that was paid for has its spend recorded even when writing it in place fails."""
        try:
            assets = tuple(
                asset
                for asset in self._repo.draft_videos_for(tenant_id=tenant_id, draft_id=draft_id)
                if (draft_state(asset.params) or {}).get("status") == DRAFT_RENDERING
            )
        except Exception:
            # nothing claimed: the finals stay `rendering` until they go stale, when the
            # screen offers to order them again
            logger.exception("finals of draft %s: could not read its videos", draft_id)
            return
        context: tuple[DraftRecord, ContentBrief, BrandKit] | None = None
        for asset in assets:
            claim = uuid4().hex
            attempt = (draft_state(asset.params) or {}).get("attempt")
            try:
                claimed = self._repo.claim_final(
                    tenant_id=tenant_id,
                    asset_id=asset.id,
                    attempt=None if attempt is None else str(attempt),
                    claim=claim,
                )
            except Exception:
                logger.exception("final of asset %s: could not claim it", asset.id)
                continue
            if not claimed:
                continue  # another run took it, or it was ordered again since
            try:
                if context is None:
                    context = self._final_context(tenant_id, draft_id)
                draft, brief, kit = context
                if self._media is None:
                    raise RuntimeError("no media producer is wired")
                budget = (
                    self._repo.budget_state(tenant_id=tenant_id, brand_id=draft.brand_id)
                    or _UNLIMITED_BUDGET
                )
                outcome = self._media.finalize(
                    tenant_id=tenant_id,
                    draft_id=draft_id,
                    brief=brief,
                    kit=kit,
                    asset=asset,
                    budget=BudgetContext(
                        remaining_usd=budget.remaining_usd, hard_stop=budget.hard_stop
                    ),
                    revision=draft.revision,
                    on_raw_kept=self._raw_final_recorder(tenant_id, asset.id),
                    # m-24852154: the final's task kept by id — a retry resumes it
                    vendor_tasks=self._final_binding(tenant_id, draft, asset.id),
                )
            except Exception:
                logger.exception("final of draft %s failed unexpectedly", draft_id)
                if self._fail_final(tenant_id, asset.id, claim, _FINAL_FAILED_TEXT):
                    self._refund_final_part(tenant_id, draft_id, "final_failed", (asset.id,))
                continue
            if outcome.pending:
                # still in BytePlus's queue: the final stays `rendering` (never failed,
                # never refunded); once this thread stops stamping it goes stale and
                # «Reintentar» resumes the same task instead of paying another
                logger.warning("final of asset %s outlived the wait", asset.id)
                continue
            self._settle_final(tenant_id, draft_id, draft.brand_id, asset.id, claim, outcome)

    def run_queued_final(self, *, tenant_id: UUID, draft_id: UUID, asset_id: UUID) -> None:
        """Prepare/assemble one final under its durable pipeline lease, with no polling."""
        assets = self._repo.draft_videos_for(tenant_id=tenant_id, draft_id=draft_id)
        asset = next((a for a in assets if a.id == asset_id), None)
        if asset is None or (draft_state(asset.params) or {}).get("status") not in {
            DRAFT_RENDERING,
            "final_scheduled",
        }:
            return
        if final_failure_due(draft_state(asset.params)) is not None:
            # it ended already: only its refund was missing, nothing is asked again
            self._settle_due_final(tenant_id, asset.id)
            return
        draft, brief, kit = self._final_context(tenant_id, draft_id)
        if self._media is None:
            raise RuntimeError("no media producer")
        budget = (
            self._repo.budget_state(tenant_id=tenant_id, brand_id=draft.brand_id)
            or _UNLIMITED_BUDGET
        )
        # m-25103284: a part's final composed again takes minutes; its `rendering_at` is
        # stamped while it runs, so the screen never reads it as stuck
        # (`FINAL_STALE_SECONDS`). The beat stops before the final is settled.
        with _beating(self._rendering_stamp(tenant_id, asset.id), FINAL_HEARTBEAT_EVERY_S):
            outcome = self._media.finalize(
                tenant_id=tenant_id,
                draft_id=draft_id,
                brief=brief,
                kit=kit,
                asset=asset,
                budget=BudgetContext(
                    remaining_usd=budget.remaining_usd, hard_stop=budget.hard_stop
                ),
                revision=draft.revision,
                on_raw_kept=self._raw_final_recorder(tenant_id, asset.id),
            )
        if not outcome.pending:
            self._settle_final(tenant_id, draft_id, draft.brand_id, asset.id, None, outcome)

    def queued_final_composes(self, *, tenant_id: UUID, draft_id: UUID, asset_id: UUID) -> bool:
        """m-25103284: whether this queued final is a part's raw 1080p composed again with
        its preview's recipe (`recompose.part_final_composes`) — the creative worker runs
        it off its main loop, its lease kept. False when the asset is gone."""
        from qualify_api.creative.video_pipeline.recompose import (  # noqa: PLC0415
            part_final_composes,
        )

        assets = self._repo.draft_videos_for(tenant_id=tenant_id, draft_id=draft_id)
        asset = next((a for a in assets if a.id == asset_id), None)
        return asset is not None and part_final_composes(asset.params)

    def _rendering_stamp(self, tenant_id: UUID, asset_id: UUID) -> Callable[[], None]:
        """A beat that restarts the final's `rendering_at` (as `_final_binding.keep_fresh`);
        a write that fails is logged, never a reason to stop the final."""

        def stamp() -> None:
            try:
                self._repo.set_video_draft(
                    tenant_id=tenant_id, asset_id=asset_id, changes={"rendering_at": time.time()}
                )
            except Exception:  # noqa: BLE001 — a sign of life, never the final
                logger.warning("final of asset %s: rendering_at not renewed", asset_id)

        return stamp

    def _final_binding(
        self, tenant_id: UUID, draft: DraftRecord, asset_id: UUID
    ) -> FinalVendorTasks | None:
        if self._vendor_tasks is None:
            return None

        def keep_fresh() -> None:
            self._repo.set_video_draft(
                tenant_id=tenant_id, asset_id=asset_id, changes={"rendering_at": time.time()}
            )

        return FinalVendorTasks(
            self._vendor_tasks,
            tenant_id=tenant_id,
            draft_id=draft.id,
            revision=draft.revision,
            asset_id=asset_id,
            heartbeat=keep_fresh,
            existing=self._tasks_of(tenant_id, draft),
        )

    def _raw_final_recorder(
        self, tenant_id: UUID, asset_id: UUID
    ) -> Callable[[Mapping[str, Any]], None]:
        """What `MediaProducer.finalize` calls the moment the paid raw 1080p is kept:
        it goes into the draft block at once (a small write before the re-encode), so a
        final whose last write never lands — the process died, the database was down —
        is finished by the next try from the saved file instead of being paid again.
        Never raises: when this write fails, the outcome still carries the raw file
        (`FinalOutcome.draft_changes`) to the final write. m-25111780: it also marks the
        raw file's spend as not recorded yet (`FINAL_USAGE_DUE`, its task id) — the
        settle that records it clears the mark in the same transaction, and a later pass
        that finishes the final from this file records it while the mark stands."""

        def record(raw: Mapping[str, Any]) -> None:
            task = raw_final_task_id(raw)
            try:
                self._repo.set_video_draft(
                    tenant_id=tenant_id,
                    asset_id=asset_id,
                    changes={
                        "raw_final": dict(raw),
                        **({FINAL_USAGE_DUE: task} if task is not None else {}),
                    },
                )
            except Exception:
                logger.exception("final of asset %s: raw final not recorded yet", asset_id)

        return record

    def _final_context(
        self, tenant_id: UUID, draft_id: UUID
    ) -> tuple[DraftRecord, ContentBrief, BrandKit]:
        draft = self._repo.get_draft(tenant_id=tenant_id, draft_id=draft_id)
        brief = (
            self._repo.get_brief(tenant_id=tenant_id, brief_id=draft.brief_id) if draft else None
        )
        kit = self._brand.kit(tenant_id=tenant_id, brand_id=draft.brand_id) if draft else None
        if draft is None or brief is None or kit is None:
            raise RuntimeError("the draft, its brief or its brand kit is unreadable")
        brief, kit = frozen_inputs(brief=brief, kit=kit)
        return draft, brief, kit

    def _settle_due_final(self, tenant_id: UUID, asset_id: UUID) -> bool:
        """A failed final whose refund was not saved, tried again. In the queue its run then
        stays undone and the next pass settles it; inline it is left `rendering`, goes stale
        and the screen offers to order it again. False while it is still due: nothing is
        refunded apart from its failure."""
        settle = getattr(self._repo, "settle_due_final", None)
        if settle is None:
            return True
        if any(settle(tenant_id=tenant_id, asset_id=asset_id) for _ in range(_SETTLE_TRIES)):
            return True
        if current_preparation() is not None:
            raise CheckpointError("the refund of a failed final could not be saved")
        return False

    def _fail_final(self, tenant_id: UUID, asset_id: UUID, claim: str, error: str) -> bool:
        """Whether it was marked failed; one that was not is not refunded either."""
        try:
            self._repo.fail_final(tenant_id=tenant_id, asset_id=asset_id, claim=claim, error=error)
            return self._settle_due_final(tenant_id, asset_id)
        except Exception:
            # left `rendering`: it goes stale and the screen offers to order it again
            logger.exception("final of asset %s: could not mark it failed", asset_id)
            return False

    def _settle_final(
        self,
        tenant_id: UUID,
        draft_id: UUID,
        brand_id: UUID,
        asset_id: UUID,
        claim: str | None,
        outcome: FinalOutcome,
    ) -> None:
        """The final (or its failure) and its spend in one write — and when that write
        fails, the spend again with the video marked failed: money spent is never lost
        silently."""
        # m-25111780: what paid this pass's raw 1080p goes apart (`raw_usage`): the
        # repository drops it when another pass already recorded that task
        raw_paid = tuple(outcome.raw_usage)
        usage = tuple(
            self._media_usage([u for u in outcome.usage if not any(u is paid for paid in raw_paid)])
        )
        raw_usage = tuple(self._media_usage(raw_paid))
        for item in (*usage, *raw_usage):
            cost_logger.info(
                "draft %s final: %s %s %s USD",
                draft_id,
                item.provider,
                item.model_id,
                item.cost_usd,
            )
        # m-25111780: a raw 1080p an earlier pass paid for, its settle rolled back (lease
        # lost): its spend goes with this settle, once — the repository records it only
        # while the row still marks that task due
        held = tuple(self._media_usage(outcome.held_usage))
        raw = (outcome.draft_changes or {}).get("raw_final")
        final_task_id = raw_final_task_id(raw) if isinstance(raw, Mapping) else None
        for item in held:
            cost_logger.info(
                "draft %s final: %s %s %s USD paid by an earlier pass (task %s), recorded "
                "now if still due",
                draft_id,
                item.provider,
                item.model_id,
                item.cost_usd,
                final_task_id,
            )
        first_error = None if outcome.media is not None else outcome.detail
        writes: tuple[tuple[MediaWrite | None, str | None], ...] = (
            (outcome.media, first_error),
            (None, first_error or _FINAL_SAVE_FAILED_TEXT),
        )
        for media, error in writes:
            try:
                self._repo.settle_final(
                    tenant_id=tenant_id,
                    draft_id=draft_id,
                    brand_id=brand_id,
                    asset_id=asset_id,
                    media=media,
                    error=error,
                    usage=usage,
                    spent_usd=outcome.spent_usd,
                    claim=claim,
                    draft_changes=outcome.draft_changes,
                    held_usage=held,
                    final_task_id=final_task_id,
                    raw_usage=raw_usage,
                )
                break
            except CheckpointError:
                # m-25103284: the run's lease is gone (`fence`) — another pass owns the
                # final now. Nothing is failed or refunded here: the run stays undone and
                # the next pass finishes it from what is kept (the raw 1080p, a composed
                # final already under its key: `_held_final`), never paying it again.
                cost_logger.error(
                    "draft %s final: lease lost before it was saved; %s USD spent, the "
                    "next pass records the final from the kept file",
                    draft_id,
                    outcome.spent_usd,
                )
                raise
            except Exception:
                logger.exception("final of draft %s: could not save it", draft_id)
        else:
            self._final_not_saved(tenant_id, draft_id, asset_id, claim, outcome)
            return
        if (
            media is None
            and self._settle_due_final(tenant_id, asset_id)
            # in the database the write that marked it failed already gave it back; a
            # second refund later could take a charge made meanwhile (m-25434896)
            and not (
                isinstance(self._repo, PostgresContentRepository)
                and isinstance(self._creations, PostgresCreationsLedger)
            )
        ):
            # the vendor failed it, or it could not be saved: no final for the owner, so its
            # video goes back (CREAR-5 v2)
            self._refund_final_part(tenant_id, draft_id, error or "final_failed", (asset_id,))

    def _final_not_saved(
        self,
        tenant_id: UUID,
        draft_id: UUID,
        asset_id: UUID,
        claim: str | None,
        outcome: FinalOutcome,
    ) -> None:
        """Neither the final nor its failure could be written. In the queue the run stays
        undone and the next pass writes it from the saved steps, paying nothing again."""
        if current_preparation() is not None:
            cost_logger.error(
                "draft %s final: %s USD spent, not recorded yet", draft_id, outcome.spent_usd
            )
            raise CheckpointError("the final could not be saved")
        cost_logger.error(
            "draft %s final: %s USD spent and NOT recorded", draft_id, outcome.spent_usd
        )
        if self._fail_final(tenant_id, asset_id, claim, _FINAL_SAVE_FAILED_TEXT):
            self._refund_final_part(tenant_id, draft_id, "final_not_saved", (asset_id,))

    def _refund_final_part(
        self, tenant_id: UUID, draft_id: UUID, reason: str, asset_ids: tuple[UUID, ...]
    ) -> None:
        """CREAR-5 v2 (founder, 2026-10-24): a 1080p final that fails gives its video
        back — one per failed video (`asset_ids`); the creations stay charged.
        Idempotent per video in the ledger (the same final failing again gives nothing
        more), and a retried final that then comes out is not charged again. With the
        database the write that marks the final failed already gave it back
        (`_give_back_final`); this is for a repository or ledger that is not the
        database's, so an error here is logged, never a reason to break the run."""
        if self._creations is None:
            return
        try:
            record = self._repo.get_draft(tenant_id=tenant_id, draft_id=draft_id)
            if record is None:
                return
            # VE-10b: each final is refunded on the charge that paid it (its own
            # `charge_revision`), never on the piece's current revision
            groups: dict[int, list[UUID]] = {}
            paid_by = self._charge_revisions(tenant_id, asset_ids)
            for asset_id in asset_ids:
                groups.setdefault(paid_by.get(asset_id, record.revision), []).append(asset_id)
            for revision, ids in groups.items():
                self._creations.refund_final(
                    tenant_id=tenant_id,
                    draft_id=draft_id,
                    revision=revision,
                    reason=reason,
                    asset_ids=tuple(ids),
                )
        except Exception:
            logger.exception("draft %s: final video refund failed", draft_id)

    def _charge_revisions(self, tenant_id: UUID, asset_ids: Sequence[UUID]) -> dict[UUID, int]:
        """The revision each final was ordered (and charged) at (`charge_revision`)."""
        if not asset_ids or not isinstance(self._repo, PostgresContentRepository):
            return {}
        with tenant_session(tenant_id) as session:
            rows = session.execute(
                text("""
                SELECT id, (params->'draft'->>'charge_revision')::int AS revision
                FROM image_assets WHERE id = ANY(:ids)
                  AND jsonb_typeof(params->'draft'->'charge_revision') = 'number'
            """),
                {"ids": list(asset_ids)},
            ).all()
        return {row.id: int(row.revision) for row in rows}

    def finish_gallery(self, *, tenant_id: UUID, draft_id: UUID, user_id: UUID) -> DraftDetail:
        """«Crear las que faltan» (m-24820842, live test 2026-11-03): a gallery that failed
        after finishing some slides is generated again as a new revision that reuses its
        copy and those slides — only the missing slides reach Seedream/Seedance.

        Refused (`NothingToFinish`, nothing charged or written) unless the draft is a
        failed gallery with finished slides; an illegal edge raises `InvalidTransition`.
        Price (founder decision, 2026-11-03, confirmed 2026-11-04): the new attempt charges
        the SAME as the original gallery, which is what its failure gave back (CREAR-5),
        even though only the missing slides reach the vendor. That is the gallery's weight
        (`weight_for`): 1 creation up to 3 generated slides, 2 up to 7, 3 up to 10, plus
        one preview per animated slide (on the v1 table, those videos' creations); the
        animated slides' monthly videos are charged at approval, as for any gallery. It is
        not a flat 1 creation. Refunded too if this attempt fails. Recorded in
        docs/modelos-generativos/seedream-corte-conexion-20261103.md.

        Idempotent: the draft row is locked for the whole step (charge, revision, status,
        dispatch after commit) — a double click or a second tab waits, then finds the
        gallery `drafting` and is refused; it is never charged nor dispatched twice."""
        if not isinstance(self._repo, PostgresContentRepository):
            return self._finish_gallery(tenant_id=tenant_id, draft_id=draft_id, user_id=user_id)
        with tenant_unit_of_work(tenant_id), tenant_session(tenant_id) as session:
            session.get(orm.ContentDraft, draft_id, with_for_update=True)
            return self._finish_gallery(tenant_id=tenant_id, draft_id=draft_id, user_id=user_id)

    def _finish_gallery(self, *, tenant_id: UUID, draft_id: UUID, user_id: UUID) -> DraftDetail:
        record = self._require_draft(tenant_id=tenant_id, draft_id=draft_id)
        new_status = apply_transition(record.status, DraftTrigger.RESUME)
        brief = self._repo.get_brief(tenant_id=tenant_id, brief_id=record.brief_id)
        if brief is None or brief.kind is not ContentKind.CAROUSEL:
            raise NothingToFinish()
        attempt = self._failed_gallery(tenant_id, draft_id, record.revision)
        if attempt is None:
            raise NothingToFinish()
        if self._creations is not None:
            prepare_new = getattr(self._media, "prepare_new_brief", None)
            priced = brief
            if callable(prepare_new):
                kit = self._brand.kit(tenant_id=tenant_id, brand_id=brief.brand_id)
                if kit is not None:
                    try:
                        priced = prepare_new(brief, kit)
                    except ValueError:  # a plan refusal only changes the stamp, not the price
                        priced = brief
            # founder decision 2026-11-03/04: the same price the original gallery cost and
            # was refunded (its weight: creations by generated slides + a preview per
            # animated slide), not the missing slides' nor a flat 1 creation; refunded if
            # this attempt fails too (CREAR-5)
            self._creations.charge(
                tenant_id=tenant_id,
                brand_id=record.brand_id,
                draft_id=draft_id,
                revision=record.revision + 1,
                price=weight_for(priced),
            )
        revision = self._repo.bump_revision(tenant_id=tenant_id, draft_id=draft_id)
        # review #2: the stamp is what lets THIS revision (and no other) reuse the attempt
        self._repo.stamp_gallery_resume(  # type: ignore[attr-defined]
            tenant_id=tenant_id,
            draft_id=draft_id,
            revision=revision,
            resume=GalleryResume(
                kept_revision=attempt.revision,
                prompt_compiler_version=attempt.prompt_compiler_version,
            ),
        )
        self._repo.update_status(
            tenant_id=tenant_id, draft_id=draft_id, new_status=new_status, failure_reason=None
        )
        logger.info("draft %s: gallery finished by user %s", draft_id, user_id)
        if self.dispatcher is not None:
            self.dispatcher.dispatch_generation(tenant_id=tenant_id, draft_id=draft_id)
        return self._require_detail(tenant_id=tenant_id, draft_id=draft_id)

    def _check_local_cap(self, *, tenant_id: UUID, brief_id: UUID) -> None:
        """EF-15: `check_local_daily_cap` when the stored brief is a local build; only a
        Clip's brief is read."""
        if self._repo.brief_kind(tenant_id=tenant_id, brief_id=brief_id) != (
            ContentKind.CLIP.value
        ):
            return
        brief = self._repo.get_brief(tenant_id=tenant_id, brief_id=brief_id)
        if brief is not None and is_local_recipe(brief):
            check_local_daily_cap(self._repo, tenant_id=tenant_id)

    def _refuse_own_media(self, *, tenant_id: UUID, draft_id: UUID, brief_id: UUID) -> None:
        """m-25019217: `OwnMediaLocked` for an own-media piece (see the exception)."""
        if self._repo.brief_kind(tenant_id=tenant_id, brief_id=brief_id) == (
            ContentKind.OWN_MEDIA.value
        ):
            raise OwnMediaLocked(draft_id)

    def _withdraw_queued_finals(
        self, tenant_id: UUID, record: DraftRecord, reason: str, *, refuse_in_flight: bool
    ) -> None:
        """`parts.withdraw_queued_finals` for a piece of its own; its fence
        (`fenced_copy_edit`, `fenced_regeneration`) holds the locks already."""
        if record.parent_draft_id is not None:
            return  # a part: `part_changing` retired its final
        if not isinstance(self._repo, PostgresContentRepository):
            return
        from qualify_api.creative.parts import withdraw_queued_finals

        with tenant_session(tenant_id) as session:
            withdraw_queued_finals(session, record.id, reason, refuse_in_flight=refuse_in_flight)

    def _withdraw_discarded_children(self, tenant_id: UUID, record: DraftRecord) -> None:
        """m-25460119: the queued finals of the parts, scenes and avatars of a video thrown
        out, and what came back kept on its videos for its screens to say
        (`failed_final_discard.discarded_seconds`). In the discard's transaction, the
        video locked."""
        if record.parent_draft_id is not None:
            return
        if not isinstance(self._repo, PostgresContentRepository):
            return
        from qualify_api.creative.parts import withdraw_children_finals

        with tenant_session(tenant_id) as session:
            children = session.scalars(
                text("SELECT id FROM content_drafts WHERE parent_draft_id = :d ORDER BY id"),
                {"d": record.id},
            ).all()
            seconds = withdraw_children_finals(session, children, "discarded")
            if seconds:
                session.execute(
                    text("""
                    UPDATE image_assets SET params = jsonb_set(
                        coalesce(params, '{}'::jsonb), '{discarded_seconds}',
                        jsonb_build_array(CAST(:r AS int), CAST(:s AS int), 0))
                    WHERE draft_id = :d
                    """),
                    {"r": record.revision, "s": seconds, "d": record.id},
                )

    @fenced_regeneration
    @transactional_dispatch
    def reject(
        self,
        *,
        tenant_id: UUID,
        draft_id: UUID,
        reason: str,
        user_id: UUID,
        regenerate: bool = False,
    ) -> DraftDetail:
        """Reject through the FSM; with ``regenerate=True`` the draft re-enters
        ``DRAFTING`` (via the ``regenerate`` edge) and is re-dispatched. ``reason`` and
        ``user_id`` are logged — the schema carries no rejection-audit columns yet, and
        stuffing them into ``failure_reason`` (which belongs to ``FAILED``) would lie."""
        record = self._require_draft(tenant_id=tenant_id, draft_id=draft_id)
        if regenerate and record.try_key is not None and record.parent_draft_id is None:
            raise TryNotAPiece()
        if regenerate:
            # before the FSM, the charge and the dispatch: nothing is written
            self._refuse_own_media(tenant_id=tenant_id, draft_id=draft_id, brief_id=record.brief_id)
            if record.pipeline_version == TEMPLATE_PIPELINE_VERSION:
                raise TemplatePieceLocked(draft_id)
            if record.parent_draft_id is not None:
                stored = self._repo.get_brief(tenant_id=tenant_id, brief_id=record.brief_id)
                if stored is not None and stored.kind is ContentKind.CHARACTER_SCENE:
                    # m-25128784: a scene is made again with «Intentar de nuevo» of its
                    # Clip (the daily cap counts it), never regenerated on its own here
                    raise ValueError("a character scene of a Clip is not made again on its own")
                if stored is not None and stored.media.clip_avatar_block:
                    # m-25112920: a Clip's avatar block is paid OmniHuman, its seconds
                    # charged with its Clip — never made again here, past the quota check
                    # of `clip_avatar.create_block` (a new block is asked for instead)
                    raise ValueError("an avatar block of a Clip is not made again on its own")
        if regenerate and record.status == REJECTED:
            # Already rejected: "Rechazar y regenerar" only needs the regenerate edge.
            # Applying REJECT again is not a legal edge (rejected → rejected) and used to
            # surface as an unhandled InvalidTransition in the review screen.
            new_status = apply_transition(record.status, DraftTrigger.REGENERATE)
        else:
            new_status = apply_transition(record.status, DraftTrigger.REJECT)
            if regenerate:
                new_status = apply_transition(new_status, DraftTrigger.REGENERATE)
        if regenerate and (
            self._repo.brief_kind(tenant_id=tenant_id, brief_id=record.brief_id)
            == ContentKind.SHOT_VIDEO.value
        ):
            from qualify_api.creative.parts import check_parent_text_cap

            # VE-08 (criterion 7): a video by parts' new text is Claude paid by the
            # platform at 0 creations — capped per business per day, before any write
            check_parent_text_cap(self._repo, tenant_id=tenant_id)
        if regenerate:
            # EF-15: another version of a local piece (a part's «Crear otra versión» comes
            # through here too, with its new brief) is one more local build today —
            # refused before the revision, the charge or the job
            self._check_local_cap(tenant_id=tenant_id, brief_id=record.brief_id)
            # m-25406928: a final still in the queue belongs to the version left behind; one
            # being made now refuses the change, as for a part (`PartChangeRefused`)
            self._withdraw_queued_finals(
                tenant_id, record, "another_version", refuse_in_flight=True
            )
        elif has_queue(self):
            # m-25418467: one the vendor was already asked for is paid; the discard goes on
            self._withdraw_queued_finals(tenant_id, record, "discarded", refuse_in_flight=False)
            self._withdraw_discarded_children(tenant_id, record)
        version = getattr(self._media, "new_generation_pipeline_version", PIPELINE_VERSION)
        stamped_revision = bool(regenerate and version == BRAND_APPLIED_PIPELINE_VERSION)
        if stamped_revision:
            # fenced_regeneration keeps this snapshot, policy stamp and charge in one
            # tenant unit of work: a refusal rolls all of them back before dispatch.
            self._repo.bump_revision(
                tenant_id=tenant_id, draft_id=draft_id, pipeline_version=version
            )
        # CREAR-5: «Pedir otra versión» is a new generation — charged once the edge is
        # known to be legal and before anything is written, so without enough creations
        # (`NotEnoughCreations`) the draft stays exactly as it was
        if regenerate and self._creations is not None:
            brief = self._repo.get_brief(tenant_id=tenant_id, brief_id=record.brief_id)
            if brief is not None:
                prepare_new = getattr(self._media, "prepare_new_brief", None)
                if callable(prepare_new):
                    kit = self._brand.kit(tenant_id=tenant_id, brand_id=brief.brand_id)
                    if kit is not None:
                        brief = prepare_new(brief, kit)
                self._creations.charge(
                    tenant_id=tenant_id,
                    brand_id=record.brand_id,
                    draft_id=draft_id,
                    revision=record.revision + 1,
                    price=weight_for(brief, redo=True),
                )
        self._repo.update_status(
            tenant_id=tenant_id, draft_id=draft_id, new_status=new_status, failure_reason=None
        )
        logger.info("draft %s rejected by user %s: %s", draft_id, user_id, reason)
        # scored on the rejected generation's trace, before a regeneration bumps it
        review.score_rejection(draft_id=draft_id, revision=record.revision, reason=reason)
        if regenerate:
            # On the stamped path the bump above already ran: its snapshot attaches the
            # unversioned rows to the version it makes active (or to the active one), so
            # `draft_videos_for` (`visible_version`) still sees them here and no old
            # confirmation survives the new version (review Q2, test_final_review_db).
            for asset in self._repo.draft_videos_for(tenant_id=tenant_id, draft_id=draft_id):
                self._repo.set_video_draft(
                    tenant_id=tenant_id,
                    asset_id=asset.id,
                    changes={
                        "confirmed_by": None,
                        "confirmed_at": None,
                        "confirmed_sha256": None,
                        "confirmed_object_key": None,
                        "confirmed_revision": None,
                    },
                )
            if not stamped_revision:
                self._repo.bump_revision(tenant_id=tenant_id, draft_id=draft_id)
        if regenerate and self.dispatcher is not None:
            self.dispatcher.dispatch_generation(tenant_id=tenant_id, draft_id=draft_id)
        return self._require_detail(tenant_id=tenant_id, draft_id=draft_id)

    def update_post(
        self,
        *,
        tenant_id: UUID,
        draft_id: UUID,
        title: str | None = None,
        category: str | None = None,
        reuse_type: str | None = None,
    ) -> DraftDetail:
        """Set the POST's own fields (QUA-109). `None` leaves a field as it is; an empty
        `reuse_type` clears it. Values are validated against the vocabularies here, before
        the database's CHECKs would reject them."""
        self._require_draft(tenant_id=tenant_id, draft_id=draft_id)
        if title is not None:
            title = title.strip()[:TITLE_MAX]
            if not title:
                raise ValueError("a POST needs a title")
        if category is not None:
            category = PostCategory(category).value
        if reuse_type:
            reuse_type = ReuseType(reuse_type).value
        self._repo.update_post(
            tenant_id=tenant_id,
            draft_id=draft_id,
            title=title,
            category=category,
            reuse_type=reuse_type,
        )
        return self._require_detail(tenant_id=tenant_id, draft_id=draft_id)

    # -- internals ----------------------------------------------------------

    def _require_draft(self, *, tenant_id: UUID, draft_id: UUID) -> DraftRecord:
        record = self._repo.get_draft(tenant_id=tenant_id, draft_id=draft_id)
        if record is None:
            raise UnknownDraft(str(draft_id))
        return record

    def _require_detail(self, *, tenant_id: UUID, draft_id: UUID) -> DraftDetail:
        detail = self.get_draft(tenant_id=tenant_id, draft_id=draft_id)
        if detail is None:
            raise UnknownDraft(str(draft_id))
        return detail
