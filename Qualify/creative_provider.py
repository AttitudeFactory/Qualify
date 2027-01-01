"""The seam between the creative screens and the Brand Content Engine backend.

Same split as `connections_provider.py`:

- **Reads this module owns** go straight through `tenant_session(tenant_id)` — the one
  sanctioned door — so RLS scopes every row to the tenant even where the query carries
  no `WHERE tenant_id`. That covers the brand lookup, the proposed-voice listing (the
  services expose no "latest proposed" read), the per-draft usage-cost sum and the
  brief-topic join for the drafts list.
- **Writes delegate to the real services in-process**: `BrandKitService`,
  `VoiceProfileService` and the composed `ContentService`
  (`production_content_service`) — plain Python calls, exception types intact. The UI
  never drives the FSM itself.

Identity is always explicit (`tenant_id`, `user_id` arguments, never ambient), and the
acting user is the same dev crutch the connections screen uses
(`connections_provider.acting_user_id`) until real per-user sessions exist.

Every function here is a blocking DB (and possibly network) call — callers on the event
loop must run them off-thread.
"""

from __future__ import annotations

import dataclasses
import logging
import os
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from functools import lru_cache
from time import monotonic
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import ValidationError
from qualify_api.claude_tools import Attribution
from qualify_api.creative import models as orm
from qualify_api.creative.brand_kit_store import BrandKitStore
from qualify_api.creative.brand_service import BrandKitService
from qualify_api.creative.clip_final import (
    CHILD_EXPIRED_UNSETTLED_TEXT,
    FINISH_CLIP_FINAL,
    child_final_state,
)
from qualify_api.creative.clip_text_ai import ClipTextSuggestion
from qualify_api.creative.composition import (
    PRESENTER_KEY_ENVS,
    VIDEO_ENGINE_ENV,
    VIDEO_ENGINES,
    configured_video_engine,
    media_root,
    presenter_keys_ready,
    production_content_service,
)
from qualify_api.creative.context_ai import FEATURE as CONTEXT_FEATURE
from qualify_api.creative.context_ai import (
    ContextInput,
    ContextProposal,
    enhance_context_capped,
    postgres_context_ledger,
)
from qualify_api.creative.creations import CreationsBalance
from qualify_api.creative.data_templates import PIPELINE_VERSION as DATA_TEMPLATE_VERSION
from qualify_api.creative.draft_mode import (
    DRAFT_FINAL,
    DRAFT_FINAL_READY,
    FINAL_RECOVERING,
    FINAL_STALE_SECONDS,
    draft_expires_at,
    draft_rendering,
    draft_state,
    draft_summary,
    says_closed,
    says_lost,
)
from qualify_api.creative.final_recovery import FILE_LIVES
from qualify_api.creative.final_video import PreviewUse
from qualify_api.creative.image_pipeline.compose_run import COMPOSERS
from qualify_api.creative.image_pipeline.text_edit import images_seen
from qualify_api.creative.media import (
    LocalMediaStore,
    R2ReadingMediaStore,
    owner_failure_detail,
)
from qualify_api.creative.part_extend import extend_available
from qualify_api.creative.part_final import JOIN_FINAL_PENDING
from qualify_api.creative.part_request import parts_preview_use
from qualify_api.creative.parts import (
    PartsExtendUnavailable,
    PartsUnavailable,
    check_split_parts_for_tenant,
    refuse_new_video_by_parts,
)
from qualify_api.creative.parts_plan import check_parts_media_owned
from qualify_api.creative.piece_export import (
    archive_name,
    build_archive,
    piece_copy,
    piece_files,
    piece_text,
    slug,
)
from qualify_api.creative.preview_recovery import preview_states
from qualify_api.creative.queue_dispatch import queue_enabled
from qualify_api.creative.queue_visibility import cancel_queued, queue_status
from qualify_api.creative.readiness import readiness
from qualify_api.creative.retention import Retention, retention_of
from qualify_api.creative.service import DraftDetail, DraftRecord
from qualify_api.creative.video_pipeline.ai_parts import AI_CHILDREN_MAX
from qualify_api.creative.voice_service import VoiceProfileService
from qualify_api.planner.draft_post_reader import data_template_of
from qualify_api.stock.keys import is_stock_key
from qualify_api.tenancy.models import Brand
from qualify_creative.ad_destination import AdCTA
from qualify_creative.creations import GivenBack
from qualify_creative.enums import (
    AwarenessLevel,
    BriefIntent,
    BriefObjective,
    ContentFormat,
    ContentKind,
    ContentType,
    FailureReason,
    ImageRoute,
    VoiceProfileStatus,
)
from qualify_creative.queue_errors import UNCERTAIN_VIDEO_TEXT
from qualify_creative.schemas import (
    BrandKit,
    BriefConstraints,
    ContentBrief,
    CopyPayload,
    ImagePolicy,
    MediaInputs,
    PartsProvenance,
    PartsRequest,
    PartsScope,
    ToneAxes,
    VideoPartPlan,
)
from qualify_shared.db.session import tenant_session
from sqlalchemy import cast, func, select
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import aliased

from .business_time import business_zone, in_zone
from .connections_provider import acting_user_id
from .creative_vm import (
    VIDEO_DRAFT,
    VIDEO_EXPIRED,
    VIDEO_FAILED,
    VIDEO_FINAL_SCHEDULED,
    VIDEO_RENDERING,
    CopyVariantVM,
    DraftSummaryVM,
    DraftVM,
    ImageTextFieldVM,
    ImageTextSlideVM,
    KitFormVM,
    MediaVM,
    PieceVersionVM,
    QueueVM,
    ReadinessVM,
    RecipeOptionVM,
    RouteOptionVM,
    VideoDraftVM,
    VoiceProposalVM,
    build_draft_summary_vm,
    build_draft_vm,
    build_media_vms,
    build_readiness_vm,
    build_recipe_options,
    build_route_options,
    build_variant_vm,
    build_voice_proposal_vm,
    clip_final_video_vm,
    draft_expiry_text,
    draft_kind_label,
    failed_parts_line,
    failure_label,
    gallery_missing_slides,
    image_format_label,
    purged_label,
    recreate_use_text,
    renewal_day_label,
    retention_notice,
    video_draft_vm,
)
from .generator_summary_vm import owner_topic
from .piece_download import issue_download_path
from .r2_media import is_r2_key, issue_view_path
from .reel_parts_vm import QUEUE_OFF_TEXT

logger = logging.getLogger(__name__)

__all__ = [
    "PRESENTER_KEY_ENVS",
    "VIDEO_ENGINE_ENV",
    "VIDEO_ENGINES",
    "configured_video_engine",
    "presenter_keys_ready",
    "acting_user_id",
    "approval_videos",
    "creations_balance",
    "recreate_draft",
    "recreate_note",
    "regeneration_creations",
    "approve_draft",
    "approve_voice",
    "brand_clone_voice",
    "brand_readiness",
    "catalog_products",
    "clip_placement_advice",
    "clip_avatar_kinds",
    "clip_avatar_reads",
    "submit_clip_blocks_brief",
    "default_brand_id",
    "draft_detail",
    "edit_image_text",
    "edit_variant",
    "piece_archive",
    "list_drafts",
    "load_kit_form",
    "clip_text_look",
    "load_voice_screen",
    "propose_voice",
    "recipe_options",
    "reject_draft",
    "route_options_for",
    "save_kit",
    "submit_brief",
]


_MONTHS = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")


def _format_dt(value: datetime | None, zone: ZoneInfo) -> str:
    """Pre-format server-side — the frontend never receives a raw datetime var. On the
    business's clock (`business_time`)."""
    if value is None:
        return ""
    value = in_zone(value, zone)
    month = _MONTHS[value.month - 1]  # `strftime` would say it in English
    return f"{value:%d} {month} {value:%Y, %H:%M}"


# ---------------------------------------------------------------------------
# Brand resolution (D14 / §6: 1 login = 1 tenant = 1 negocio → one brand, no picker)


def default_brand_id(tenant_id: UUID) -> UUID | None:
    """The tenant's brand — the eldest row, deterministic. One brand per tenant is the
    signed model; if a second row ever appears the eldest is still the business the
    tenant was provisioned with, not an arbitrary one."""
    with tenant_session(tenant_id) as session:
        return session.scalar(select(Brand.id).order_by(Brand.created_at))


def business_kind(tenant_id: UUID, brand_id: UUID) -> tuple[str, str]:
    """ED-04 (m-25026627): the business's niche and rubro as its Brand Kit keeps them
    (`connect.sector`, a `discovery_seed.NICHE_LABELS` key, and `connect.rubro_text`, the
    owner's own words) — ("", "") when there is no kit yet. Read through the store's
    `tenant_session`: the session's own business only."""
    connect = BrandKitStore().load_details(tenant_id=tenant_id, brand_id=brand_id).connect
    data = connect if isinstance(connect, dict) else {}
    return str(data.get("sector") or ""), str(data.get("rubro_text") or "")


@dataclasses.dataclass(frozen=True)
class ClipPlacementRead:
    """What `clip_placement_advice` read for a Clip's videos."""

    #: The kept advice per source key (`PlacementAdvice.to_params`); {} = none.
    advice: dict[str, dict[str, Any]] = dataclasses.field(default_factory=dict)
    #: A video the owner uploaded here has no advice yet (the `media-worker` makes it a
    #: little after the upload): worth reading again later. Never for a video that will
    #: never get one (Galería, stock, a publication) nor with the switch off.
    waiting: bool = False
    #: The read failed: keep what was shown, and try again later.
    failed: bool = False


def clip_placement_advice(
    tenant_id: UUID, source_keys: Sequence[str], env: Mapping[str, str] | None = None
) -> ClipPlacementRead:
    """EF-20 phase 2 (m-25026599): the advice already kept for the Clip's uploaded videos —
    where the product shows and which band the text should go to — as plain dicts,
    keyed by source key. ONE query through `placement_advice_for` (`tenant_session`;
    another business's key is left out, never looked up). Blocking (database): the state
    calls it in a thread. It only READS: the advice is made by the `media-worker`;
    nothing here asks the model.

    With the switch off (`QUALIFY_VIDEO_PLACEMENT_AI`) or no key: no advice and nothing
    to wait for — the editor shows nothing new. Never raises (a failure is `failed`)."""
    from qualify_api.creative.placement_advice import placement_advice_for  # noqa: PLC0415
    from qualify_api.creative.placement_ai import placement_enabled  # noqa: PLC0415
    from qualify_api.creative.upload_previews import is_previewable  # noqa: PLC0415

    keys = [str(key) for key in source_keys if key]
    if not keys or not placement_enabled(env):
        return ClipPlacementRead()
    try:
        found = placement_advice_for(tenant_id, keys)
        advisable = [key for key in keys if is_previewable(tenant_id, key)]
    except Exception as exc:  # noqa: BLE001 — a hint is never worth failing the editor
        logger.warning("placement advice not read: %s", type(exc).__name__)
        return ClipPlacementRead(failed=True, waiting=True)
    return ClipPlacementRead(
        advice={key: advice.to_params() for key, advice in found.items()},
        waiting=any(key not in found for key in advisable),
    )


# ---------------------------------------------------------------------------
# Readiness + brand kit


def brand_readiness(tenant_id: UUID, brand_id: UUID) -> ReadinessVM:
    verdict = readiness(tenant_id=tenant_id, brand_id=brand_id)
    return build_readiness_vm(
        has_kit=verdict.has_kit,
        kit_completeness=verdict.kit_completeness,
        has_active_voice=verdict.has_active_voice,
        can_distill=verdict.can_distill,
        can_generate=verdict.can_generate,
        missing=verdict.missing,
    )


def _split_lines(text: str) -> tuple[str, ...]:
    return tuple(line.strip() for line in text.splitlines() if line.strip())


def _split_commas(text: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in text.split(",") if part.strip())


def load_kit_form(tenant_id: UUID, brand_id: UUID) -> KitFormVM | None:
    """The stored kit flattened into form values; None when the brand has none yet."""
    kit = BrandKitService().get_kit(tenant_id=tenant_id, brand_id=brand_id)
    if kit is None:
        return None
    return KitFormVM(
        positioning=kit.positioning,
        audience=kit.audience,
        regional_variant=kit.regional_variant,
        tone_formal_casual=kit.tone_axes.formal_casual,
        tone_sober_enthusiastic=kit.tone_axes.sober_enthusiastic,
        tone_technical_plain=kit.tone_axes.technical_plain,
        tone_brief_elaborate=kit.tone_axes.brief_elaborate,
        do_examples="\n".join(kit.do_examples),
        dont_examples="\n".join(kit.dont_examples),
        banned_words="\n".join(kit.banned_words),
        forbidden_claims="\n".join(kit.forbidden_claims),
        cta_patterns="\n".join(kit.cta_patterns),
        palette_rgb=", ".join(kit.palette_rgb),
        font_heading=kit.font_heading,
        font_body=kit.font_body,
        has_logo=kit.logo_asset_key is not None,
        has_template=kit.template_asset_key is not None,
        ads_destination_url=kit.ads_destination_url or "",
        business_perks="\n".join(kit.business_perks),
    )


def brand_cta_patterns(tenant_id: UUID, brand_id: UUID) -> tuple[str, ...]:
    """The Brand Kit's «Cómo invitas a comprar» phrases (`BrandKit.cta_patterns`) — the
    only wording a reel replica may put on the reel's own text (m-24820842,
    `MediaInputs.replication_brand_text`); () when the brand has no kit or no phrase."""
    kit = BrandKitService().get_kit(tenant_id=tenant_id, brand_id=brand_id)
    if kit is None:
        return ()
    return tuple(text.strip() for text in kit.cta_patterns if text.strip())


def save_kit(
    tenant_id: UUID,
    brand_id: UUID,
    user_id: UUID,
    form: KitFormVM,
    *,
    adopt_voice: bool = True,
    business_perks: tuple[str, ...] | None = None,
) -> None:
    """Parse the form back into the pydantic kit and upsert it through the service.

    `business_perks` (0166) joins the kit only when given: the service keeps the stored
    list for a kit built without it, so every save but «Lo que ofrece tu negocio»'s own
    passes None and cannot wipe it; `()` clears it.

    The image policy, logo/template/reference keys are preserved from the stored kit —
    this form does not edit them, and an upsert must not erase what it does not model.
    Raises pydantic `ValidationError` when the form values do not make a legal kit.
    `adopt_voice=False` is the wizard's save-as-you-go (§ 2026-10-02): a half-written
    kit is kept, but no voice version is minted per step — finishing adopts it.
    """
    service = BrandKitService()
    current = service.get_kit(tenant_id=tenant_id, brand_id=brand_id)
    data: dict[str, object] = {
        "brand_id": brand_id,
        "positioning": form.positioning.strip(),
        "audience": form.audience.strip(),
        "regional_variant": form.regional_variant,
        "tone_axes": ToneAxes(
            formal_casual=form.tone_formal_casual,
            sober_enthusiastic=form.tone_sober_enthusiastic,
            technical_plain=form.tone_technical_plain,
            brief_elaborate=form.tone_brief_elaborate,
        ),
        "do_examples": _split_lines(form.do_examples),
        "dont_examples": _split_lines(form.dont_examples),
        "banned_words": _split_lines(form.banned_words),
        "forbidden_claims": _split_lines(form.forbidden_claims),
        "cta_patterns": _split_lines(form.cta_patterns),
        "palette_rgb": _split_commas(form.palette_rgb),
        "font_heading": form.font_heading.strip(),
        "font_body": form.font_body.strip(),
        "ads_destination_url": form.ads_destination_url.strip() or None,
    }
    if business_perks is not None:
        data["business_perks"] = business_perks
    if current is not None:
        # Fields this form does not edit keep their stored values.
        data.update(
            language=current.language,
            emoji_policy=current.emoji_policy,
            hashtag_policy=current.hashtag_policy,
            length_targets=current.length_targets,
            logo_asset_key=current.logo_asset_key,
            template_asset_key=current.template_asset_key,
            reference_image_keys=current.reference_image_keys,
            image_policy=current.image_policy,
        )
    kit = BrandKit.model_validate(data)
    service.upsert_kit(tenant_id=tenant_id, brand_id=brand_id, kit=kit, user_id=user_id)
    if not adopt_voice:
        return
    # § 2026-09-30 (founder: no approval step): saving the kit adopts the voice — the
    # next version goes ACTIVE when the kit's voice fields changed, so the generator is
    # never blocked on an approval and never reads a voice older than the kit.
    VoiceProfileService().adopt_from_kit(tenant_id=tenant_id, brand_id=brand_id, user_id=user_id)


# ---------------------------------------------------------------------------
# Voice (HITL #0)


def _proposal_vm(row: orm.BrandVoiceProfile, kit_axes: dict[str, int] | None) -> VoiceProposalVM:
    profile: dict = dict(row.profile or {})
    sources_raw = row.sources or []
    if isinstance(sources_raw, dict):
        sources_raw = sources_raw.get("sources", [])
    return build_voice_proposal_vm(
        version=row.version,
        status=row.status,
        tone_axes=profile.get("tone_axes", {}),
        kit_tone_axes=kit_axes,
        lexicon=profile.get("lexicon", ()),
        avoid_lexicon=profile.get("avoid_lexicon", ()),
        signature_moves=profile.get("signature_moves", ()),
        sources=[s for s in sources_raw if isinstance(s, dict)],
    )


def load_voice_screen(
    tenant_id: UUID, brand_id: UUID
) -> tuple[VoiceProposalVM | None, VoiceProposalVM | None]:
    """(latest PROPOSED profile, current ACTIVE profile) for the HITL #0 screen.

    Read directly (RLS-scoped): the services expose `active_profile` but no "latest
    proposed" — and the screen needs both side by side. The kit's tone axes ride along
    as the "del kit" comparison column.
    """
    kit = BrandKitService().get_kit(tenant_id=tenant_id, brand_id=brand_id)
    kit_axes = kit.tone_axes.model_dump() if kit is not None else None
    with tenant_session(tenant_id) as session:
        proposed = session.scalar(
            select(orm.BrandVoiceProfile)
            .where(
                orm.BrandVoiceProfile.brand_id == brand_id,
                orm.BrandVoiceProfile.status == VoiceProfileStatus.PROPOSED.value,
            )
            .order_by(orm.BrandVoiceProfile.version.desc())
        )
        active = session.scalar(
            select(orm.BrandVoiceProfile).where(
                orm.BrandVoiceProfile.brand_id == brand_id,
                orm.BrandVoiceProfile.status == VoiceProfileStatus.ACTIVE.value,
            )
        )
        return (
            _proposal_vm(proposed, kit_axes) if proposed is not None else None,
            _proposal_vm(active, kit_axes) if active is not None else None,
        )


def propose_voice(tenant_id: UUID, brand_id: UUID, user_id: UUID) -> int:
    """S1 distillation: propose the next voice profile from the kit; returns the new
    version. Raises `UnknownBrandKit` when there is no kit to propose from."""
    return VoiceProfileService().propose_from_kit(
        tenant_id=tenant_id, brand_id=brand_id, user_id=user_id
    )


def approve_voice(tenant_id: UUID, brand_id: UUID, version: int, user_id: UUID) -> None:
    """HITL #0 approval — promotes PROPOSED to ACTIVE inside the service's single
    transaction. Raises `UnknownVersion` / `NotProposed` on a stale screen."""
    VoiceProfileService().approve(
        tenant_id=tenant_id, brand_id=brand_id, version=version, user_id=user_id
    )


# ---------------------------------------------------------------------------
# The brief (/create)


def route_options_for(
    tenant_id: UUID, brand_id: UUID, content_type: str
) -> tuple[RouteOptionVM, ...]:
    """The image accordion for this brand and content type. Falls back to the default
    (conservative) `ImagePolicy` when the brand has no kit yet — the readiness gate
    keeps /create closed in that case anyway."""
    kit = BrandKitService().get_kit(tenant_id=tenant_id, brand_id=brand_id)
    policy = kit.image_policy if kit is not None else ImagePolicy()
    return build_route_options(policy=policy, content_type=ContentType(content_type))


def build_brief(
    brand_id: UUID,
    *,
    objective: str,
    content_type: str,
    topic: str,
    product_ref: str,
    intent: str,
    image_route: str,
    source_media_key: str,
    must_mention: str,
    must_avoid: str,
    highlights: Sequence[Sequence[str]] = (),
    variants_requested: int = 3,
    kind: str = "static_flyer",
    media: Mapping[str, object] | None = None,
    content_format: str = "",
    awareness_level: str | None = None,
) -> ContentBrief:
    """The frozen `ContentBrief` of a form — shared by `submit_brief` and
    `preview_brief_prompt`, so the preview is the brief Generar sends.

    `kind` / `media` are the generator's content kind and its inputs (`ContentKind`,
    `MediaInputs`, § request 2026-09-25). The image route is derived from them rather
    than asked: the operator's own images are placed untouched (`FROM_UPLOAD`, keyed on
    the first of them) and a piece with none is `TEMPLATE_ONLY`. Raises
    `ValidationError` for an inexecutable brief.
    """
    content_kind = ContentKind(kind)
    inputs = MediaInputs.model_validate(dict(media or {}))
    # an «Inspiración» (stock) file is never the route's source: the licence guard keeps
    # stock out of `source_media_key` (a from-upload source is published as it is), and
    # stock is not the operator's own image — a piece with only stock has none
    own_images = [
        key
        for key in (*inputs.product_keys, inputs.background_key)
        if key and not is_stock_key(key)
    ]
    if content_kind is not ContentKind.STATIC_FLYER or image_route == "":
        image_route = ImageRoute.FROM_UPLOAD.value if own_images else ImageRoute.TEMPLATE_ONLY.value
        source_media_key = own_images[0] if own_images else ""
    return ContentBrief(
        brand_id=brand_id,
        objective=BriefObjective(objective),
        content_type=ContentType(content_type),
        topic=topic.strip(),
        product_ref=product_ref.strip() or None,
        intent=BriefIntent(intent),
        image_route=ImageRoute(image_route),
        source_media_key=source_media_key or None,
        constraints=BriefConstraints(
            must_mention=_split_commas(must_mention),
            must_avoid=_split_commas(must_avoid),
            highlights=tuple((str(name), str(fact)) for name, fact in highlights),
        ),
        variants_requested=variants_requested,
        kind=content_kind,
        media=inputs,
        # the format the operator picked, else the kind's default
        format=ContentFormat(content_format) if content_format else content_kind.default_format,
        # m-25026509: «¿A quién le habla este video?»; None = «Sin preferencia»
        awareness_level=AwarenessLevel(awareness_level) if awareness_level else None,
    )


def submit_brief(tenant_id: UUID, brand_id: UUID, user_id: UUID, **form: Any) -> UUID:
    """Build the brief (`build_brief`) and create the draft through the composed
    service. Returns the new draft id; generation runs out of band (§7.4).

    Raises `ValidationError` (an inexecutable brief, e.g. an upload route without a
    photo, or a kind missing its inputs), `BrandNotReady` and `RouteBlockedByPolicy` —
    the state translates each.
    """
    brief = build_brief(brand_id, **form)
    return production_content_service().create_draft(
        tenant_id=tenant_id, brand_id=brand_id, brief=brief, user_id=user_id
    )


class PartsPreviewsShort(Exception):
    """«Revisa y crea» por partes (UI-6, m-24921081): the month's vistas previas do not
    reach the parts asked for — nothing was created (all or nothing). `use` holds the
    numbers read just before, for the screen's words."""

    def __init__(self, use: PreviewUse, parts: int) -> None:
        super().__init__("not enough vistas previas for the parts")
        self.use = use
        self.parts = parts


def parts_queue_on(read: Callable[[], bool] | None = None) -> bool:
    """Whether the parts of a video by parts can be created now (m-24993023): only the
    creative worker creates them, so the generation queue must be on. An invalid
    `QUALIFY_CREATIVE_DISPATCHER` counts as off — logged, never raised to the screen.
    `read` defaults to `queue_enabled`, looked up now (offline tests replace it)."""
    read = read or queue_enabled
    try:
        return bool(read())
    except ValueError as exc:
        logger.debug("parts held: %s", exc)  # boot already logs it (warn_if_inline)
        return False


def submit_parts_brief(
    tenant_id: UUID,
    brand_id: UUID,
    user_id: UUID,
    *,
    parts: Sequence[VideoPartPlan],
    removed_parts: Sequence[VideoPartPlan] = (),
    scope: PartsScope,
    provenance: Mapping[str, Any] | PartsProvenance | None = None,
    content: Any = None,
    queue_on: Callable[[], bool] | None = None,
    **form: Any,
) -> UUID:
    """Create the PARENT of a video by parts (ADR 44 UI-6, m-24921081): a `shot_video`
    brief with the active plan (`media.parts`), removal history (`media.parts_removed`)
    and what the owner asked of its parts
    (`media.parts_request`: `all` or `first`), and — for a plan Claude proposed without a
    reel (m-24921079) — who proposed it (`media.parts_provenance`). The parts themselves
    are created by the creative worker once the parent's text passes
    (`part_request.PartsRequests`), never here. `form` is the generator's form
    (`build_brief`'s arguments); its `kind` is replaced and its `media` keeps only what a
    parent takes.

    All or nothing: the month's vistas previas are read first
    (`part_request.parts_preview_use`, 1 per part asked for — only the first for
    `first`); short → `PartsPreviewsShort` and no draft. Otherwise raises what
    `submit_brief` raises; a part's own file of another business →
    `PartsPlanRefused(PLAN_MEDIA_KEY)`, before the balance is read.

    m-24993023: with the generation queue off (`queue_on`, `parts_queue_on`) the parts
    would never be created, so nothing is — `PartsUnavailable(QUEUE_OFF_TEXT)` before
    anything is read or written, even when a disabled button's event arrives anyway.
    m-25129410: `PartsVideoRetired`, first of all, once new videos by parts are retired."""
    refuse_new_video_by_parts()
    if not parts_queue_on(queue_on):  # an invalid switch, injected or not, counts as off
        raise PartsUnavailable(QUEUE_OFF_TEXT)
    plans = tuple(parts)
    removed = tuple(removed_parts)
    if not extend_available() and any(part.mode == "extend" for part in plans):
        raise PartsExtendUnavailable()
    check_split_parts_for_tenant(tenant_id=tenant_id, parts=(*plans, *removed))
    check_parts_media_owned(tenant_id, (*plans, *removed))
    content = content or production_content_service()
    asked = 1 if scope == "first" else len(plans)
    use = parts_preview_use(content, tenant_id=tenant_id, brand_id=brand_id, parts=asked)
    if use is not None and use.short:
        raise PartsPreviewsShort(use, asked)
    media = {
        **parent_media(form.pop("media", None) or {}),
        "parts": tuple(plans),
        "parts_removed": removed,
        "parts_request": PartsRequest(scope=scope),
    }
    if provenance is not None:
        media["parts_provenance"] = PartsProvenance.model_validate(provenance)
    brief = build_brief(brand_id, **{**form, "kind": ContentKind.SHOT_VIDEO.value, "media": media})
    return content.create_draft(
        tenant_id=tenant_id, brand_id=brand_id, brief=brief, user_id=user_id
    )


def clip_blocks_service() -> Any:
    """The server's `ClipAiPartsService` over the composed content service: ONE «Crear» for
    a Clip's AI parts and avatars (ADR 50 §14; it also holds `create_clip_with_blocks`).
    Tests replace this function with a double: nothing here may reach a paid vendor."""
    from qualify_api.creative.clip_ai_parts import ClipAiPartsService  # noqa: PLC0415

    return ClipAiPartsService(production_content_service())


def submit_clip_blocks_brief(
    tenant_id: UUID,
    brand_id: UUID,
    user_id: UUID,
    *,
    avatar_blocks: Sequence[Mapping[str, Any]] = (),
    service: Any = None,
    **form: Any,
) -> UUID:
    """«Crear» of «Arma tu video» with AI parts and/or avatars (m-25112921, ADR 50 §14): the
    brief of the form (`build_brief`) and the avatars (`ClipAvatarPlacement`'s fields, from
    `clip_avatar_vm.placements`) go to the server in ONE call — `create_clip_with_ai_parts`
    when the brief carries AI parts (the avatars among them), `create_clip_with_blocks` with
    avatars only. Both check every rule and charge before writing anything; this returns the
    Clip's id. Raises what they raise (`ClipAvatarRefused`, `AvatarDailyCapReached`,
    `RecipeRefused`, `PartsOverBudget`, `NotEnoughCreations`…); the state translates each.

    With the generation queue off the server refuses before it writes or charges, so the
    guard is not repeated here: with AI parts, `ClipAiPartsRefused` (`queue_off`, with
    `QUEUE_OFF_TEXT`; a `ClipAvatarRefused`); with avatars only, `ClipAvatarRefused`
    (`queue_off`, the same words, first thing in `create_clip_with_blocks`). The screen
    only mirrors it (`CreativeState._clip_blocks_queue_off`) to keep «Crear» off."""
    from qualify_api.creative.clip_avatar import ClipAvatarPlacement  # noqa: PLC0415

    brief = build_brief(brand_id, **form)
    placements = tuple(ClipAvatarPlacement.model_validate(dict(p)) for p in avatar_blocks)
    service = service or clip_blocks_service()
    if brief.media.ai_parts:
        made = service.create_clip_with_ai_parts(
            tenant_id=tenant_id,
            brand_id=brand_id,
            user_id=user_id,
            brief=brief,
            avatar_blocks=placements,
        )
    else:
        made = service.create_clip_with_blocks(
            tenant_id=tenant_id,
            brand_id=brand_id,
            user_id=user_id,
            brief=brief,
            blocks=placements,
        )
    return UUID(str(made.clip_id))


# -- «Probar esta parte» (m-25026640) ---------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class ClipTryRead:
    """What the server says of one AI part: `try_quote`'s answer and, when nothing is to be
    charged, the live try it returns (`status`, from `tries_of`). `error`: what the server
    raised for this part (the state says it in the owner's words)."""

    previews: int | None = None
    reused: str = ""
    status: str = ""
    expires: str = ""
    refusal_code: str = ""
    refusal_text: str = ""
    error: Exception | None = None


def clip_try_reads(
    tenant_id: UUID,
    brand_id: UUID,
    *,
    entries: Sequence[int],
    avatar_blocks: Sequence[Mapping[str, Any]] = (),
    service: Any = None,
    **form: Any,
) -> dict[int, ClipTryRead]:
    """`try_quote` for each AI entry in `entries`, over the SAME brief «Crear» would send
    (`build_brief` and the avatars, as `submit_clip_blocks_brief`), and the brand's live
    tries. Free: nothing is written or charged."""
    from qualify_api.creative.clip_avatar import ClipAvatarPlacement  # noqa: PLC0415

    if not entries:
        return {}
    brief = build_brief(brand_id, **form)
    placements = tuple(ClipAvatarPlacement.model_validate(dict(p)) for p in avatar_blocks)
    service = service or clip_blocks_service()
    live = {made.draft_id: made for made in service.tries_of(tenant_id, brand_id)}
    out: dict[int, ClipTryRead] = {}
    for entry_at in entries:
        try:
            quote = service.try_quote(
                tenant_id=tenant_id,
                brand_id=brand_id,
                brief=brief,
                entry_at=entry_at,
                avatar_blocks=placements,
            )
        except Exception as exc:  # noqa: BLE001 — said per part, never breaks the editor
            out[entry_at] = ClipTryRead(error=exc)
            continue
        found = live.get(quote.reused) if quote.previews == 0 and quote.reused else None
        refusal = quote.refusal
        out[entry_at] = ClipTryRead(
            previews=quote.previews,
            reused=str(quote.reused or ""),
            status=found.status if found is not None else "",
            expires=found.expires_at.isoformat() if found is not None else "",
            refusal_code=refusal.code if refusal is not None else "",
            refusal_text=refusal.text if refusal is not None else "",
        )
    return out


def submit_clip_try(
    tenant_id: UUID,
    brand_id: UUID,
    user_id: UUID,
    *,
    entry_at: int,
    try_key: UUID,
    expected_previews: int,
    avatar_blocks: Sequence[Mapping[str, Any]] = (),
    service: Any = None,
    **form: Any,
) -> Any:
    """A touch of «Probar esta parte»: `try_ai_part` over the SAME brief «Crear» would send,
    with the cost the screen showed (`expected_previews`). Returns the server's `AiPartTry`;
    raises what it raises."""
    from qualify_api.creative.clip_avatar import ClipAvatarPlacement  # noqa: PLC0415

    service = service or clip_blocks_service()
    return service.try_ai_part(
        tenant_id=tenant_id,
        brand_id=brand_id,
        user_id=user_id,
        brief=build_brief(brand_id, **form),
        entry_at=entry_at,
        try_key=try_key,
        avatar_blocks=tuple(ClipAvatarPlacement.model_validate(dict(p)) for p in avatar_blocks),
        expected_previews=expected_previews,
    )


def clip_try_status(tenant_id: UUID, draft_id: UUID, *, content: Any = None) -> tuple[str, str]:
    """(status, failure detail) of a try's draft — ("", "") when the business has no such
    draft. Read through the content service, which reaps a stale one and gives it back."""
    content = content or production_content_service()
    draft = content.get_draft(tenant_id=tenant_id, draft_id=draft_id)
    if draft is None:
        return "", ""
    return str(draft.status), str(draft.failure_detail or "")


def clip_try_video(tenant_id: UUID, draft_id: UUID, *, parts_store: Any = None) -> str:
    """The signed `/r2media` path of a made try's video, as the other previews use it (only a
    file of this business: the read goes through its own tenant session); "" when there is
    none. A «Sigue a la anterior» file holds the previous part first: it starts after it."""
    from qualify_api.creative.clip_ai_parts import PostgresAiPartsStore  # noqa: PLC0415
    from qualify_api.creative.part_extend import extend_offset  # noqa: PLC0415

    from .part_review_provider import _view  # noqa: PLC0415

    store = parts_store or PostgresAiPartsStore()
    video = store.part_video(tenant_id=tenant_id, part_id=draft_id)
    if video is None:
        return ""
    path = _view(tenant_id, video.object_key, "video")
    meta = video.params.get("part")
    start = extend_offset(meta if isinstance(meta, Mapping) else None)
    return f"{path}#t={start:g}" if path and start > 0 else path


#: What the parent of a video by parts keeps of a clip's form (m-24984421): its images
#: with their roles and its sound, for its parts to take, and the brand's resources.
#: Never the clip's frames, reference videos, sound files, reference mode or source
#: reel — those are a single clip's, and the parent's brief refuses them.
_PARENT_MEDIA_KEYS = (
    "clip_image_keys",
    "clip_image_roles",
    "clip_audio",
    "clip_subtitles",
    "product_source",
    "brand_logo_key",
    "brand_logo_in_scene",
    "brand_logo_placement",
    "brand_logo_reference_keys",
    "brand_element_keys",
)


def parent_media(media: Mapping[str, object]) -> dict[str, object]:
    """The clip form's `media` reduced to what a video-by-parts parent takes. Pure."""
    return {key: media[key] for key in _PARENT_MEDIA_KEYS if key in media}


def preview_brief_prompt(tenant_id: UUID, brand_id: UUID, **form: Any) -> bool:
    """Print to the console the copy prompt this form would send (§ request 2026-10-06),
    without creating a draft or calling a vendor. False when it could not render."""
    brief = build_brief(brand_id, **form)
    return production_content_service().preview_prompt(
        tenant_id=tenant_id, brand_id=brand_id, brief=brief
    )


def brand_character(tenant_id: UUID, brand_id: UUID) -> dict[str, str]:
    """The «Avatar animado»'s character (`qualify_api.creative.brand_avatar`)."""
    from qualify_api.creative.brand_avatar import brand_character as character

    return character(tenant_id, brand_id)


def enhance_generator_context(
    tenant_id: UUID,
    brand_id: UUID,
    user_id: UUID,
    request_key: str,
    *,
    text: str,
    piece: str,
    scene: bool,
    product: str,
    highlights: Sequence[Sequence[str]],
    must_mention: str,
    must_avoid: str,
    content_type: str = "",
    format: str = "",
    previous_versions: Sequence[str] = (),
) -> ContextProposal:
    """«Mejorar mi texto» (§ request 2026-10-20): three versions of the context the
    operator wrote, with the brand's kit, the piece's «Datos clave», the publication's
    kind and format — no new facts (`qualify_api.creative.context_ai`). «Otra versión»
    passes the versions already shown (m-25017274). Nothing is created or stored and no
    creación is consumed: the call is booked, in dollars, to the consumption ledger.

    m-25367365: each press (`request_key`, one per tap) reserves its worst case in
    `creative_usage_events` first — at most 30 a day a business and the brand's monthly
    dollar cap — and a repeated key never reaches the model. Raises `ContextRefused` (its
    `owner_message`) when the cap refuses; the client never retries."""
    kit = BrandKitService().get_kit(tenant_id=tenant_id, brand_id=brand_id)
    data = ContextInput(
        text=text,
        piece=piece,
        scene=scene,
        product=product,
        highlights=tuple((str(name), str(fact)) for name, fact in highlights),
        must_mention=must_mention,
        must_avoid=must_avoid,
        content_type=content_type,
        format=format,
        previous_versions=tuple(str(text) for text in previous_versions),
    )
    attribution = Attribution(tenant_id=tenant_id, brand_id=brand_id, feature=CONTEXT_FEATURE)
    return enhance_context_capped(
        data,
        kit,
        attribution=attribution,
        tenant_id=tenant_id,
        brand_id=brand_id,
        user_id=user_id,
        request_key=request_key,
        ledger=postgres_context_ledger(),
    )


def clip_text_on() -> bool:
    """Whether «Mejorar con IA» the Clip's texts is on (`QUALIFY_CLIP_TEXT_AI`, m-25367364)."""
    from qualify_api.creative.clip_text_ai import switch_enabled

    return switch_enabled()


def suggest_clip_text(
    tenant_id: UUID,
    brand_id: UUID,
    user_id: UUID,
    *,
    subject_key: UUID,
    request_key: str,
    target: str,
    text: str = "",
    about: str = "",
    product_id: UUID | None = None,
    draft_id: UUID | None = None,
    seconds: float | None = None,
) -> ClipTextSuggestion:
    """«Mejorar con IA» / «Escribir con IA» (m-25367364): up to three versions of the
    avatar's script, an on-screen text or the Clip's caption (`target`: `avatar_script`,
    `on_screen`, `caption`). A refusal is `ClipTextRefused` (`code`, `owner_message`).
    Nothing is created or stored: the owner picks one, edits it or discards them all."""
    from qualify_api.creative.clip_text_ai import (
        ClipTextAsk,
        ClipTextTarget,
        production_clip_text_service,
    )

    return production_clip_text_service().suggest(
        tenant_id=tenant_id,
        brand_id=brand_id,
        user_id=user_id,
        subject_key=subject_key,
        request_key=request_key,
        ask=ClipTextAsk(
            target=ClipTextTarget(target),
            text=text,
            about=about,
            product_id=product_id,
            draft_id=draft_id,
            seconds=seconds,
        ),
    )


# ---------------------------------------------------------------------------
# The template kind (plan-mvp-plantillas-remotion.md): the catalog picker and the recipes


def catalog_products(tenant_id: UUID, brand_id: UUID) -> tuple[dict[str, str], ...]:
    """The brand's products for the generator's picker, as flat string rows (a Reflex var
    cannot carry the catalog's dataclasses): `{id, name, photo_key,
    photo_count, video_count, price_label, …}`. Read through the catalog's own door."""
    from .catalog_provider import list_products

    return tuple(
        {
            "id": product.product_id,
            "name": product.name,
            "photo_key": product.primary_photo_key,
            "photo_count": str(product.photo_count),
            "video_count": str(product.video_count),
            "counts_label": product.counts_label,
            # the catalog's own formatting ("$25000"); "" without a price — «Datos
            # clave» pre-fills it as «Precio» (founder request 2026-11-04)
            "price_label": product.price_label,
            # the product's own currency: an edited «Precio» goes back to the catalog
            # in it, once the piece is made (founder 2026-11-04)
            "price_currency": product.price_currency,
            "photo_keys": "\n".join(m.key for m in product.media if m.media_type == "image"),
            "video_keys": "\n".join(m.key for m in product.media if m.media_type == "video"),
        }
        for product in list_products(tenant_id, brand_id)
    )


def recipe_options(
    tenant_id: UUID,
    brand_id: UUID,
    *,
    content_type: str,
    product_ref: str,
    product_keys: Sequence[str],
    source_media_key: str,
) -> tuple[RecipeOptionVM, ...]:
    """The three options of «¿Cómo la hacemos?» (MP-09/MP-10): the router's rules over
    what THIS Post has — the photos the operator uploaded for the piece plus the catalog
    product's own (deduplicated), the catalog's clips (or a video the operator staged),
    and the angle — against the templates published in the repo. `has_avatar` is False
    until the tenant's presenter is a stored fact, so the talking presenter (OmniHuman)
    is offered as the alternative it is, never as the suggestion."""
    from qualify_api.catalog.read import DbProductCatalog
    from qualify_creative.render import PostFacts, TemplateRegistry, suggest_recipes
    from qualify_creative.video import is_video_filename

    registry = TemplateRegistry.from_dir()
    products = DbProductCatalog().products_for(
        tenant_id=tenant_id, brand_id=brand_id, product_ref=product_ref or None
    )
    photo_keys = set(product_keys) | {key for p in products for key in p.photo_keys}
    video_keys = {key for p in products for key in p.video_keys}
    if source_media_key and is_video_filename(source_media_key):
        video_keys.add(source_media_key)
    try:
        angle = ContentType(content_type)
    except ValueError:
        angle = ContentType.PRODUCT
    facts = PostFacts(
        angle=angle,
        photo_count=len(photo_keys),
        video_count=len(video_keys),
        product_count=max(len(products), 1),
        has_avatar=False,
        niche=None,
    )
    return build_recipe_options(suggest_recipes(facts, registry))


#: The Brand Kit's files the generator can place in a piece: raster images only (a
#: Pillow composition and the image models take nothing else) — never the fonts.
_BRAND_MEDIA_TYPES = {
    "image/png": (".png",),
    "image/jpeg": (".jpg", ".jpeg"),
    "image/webp": (".webp",),
}


def _brand_media_type(content_type: str, key: str) -> str:
    """The image's MIME type, from the row or, for a row saved without one, the key."""
    if content_type in _BRAND_MEDIA_TYPES:
        return content_type
    lower = key.lower()
    return next((mime for mime, exts in _BRAND_MEDIA_TYPES.items() if lower.endswith(exts)), "")


def brand_media(tenant_id: UUID, brand_id: UUID) -> tuple[dict[str, str], ...]:
    """The images already saved in the Brand Kit — the logo, its versions and the
    brandboard's elements (§ request 2026-10-06: "usar los assets ya cargados en el
    brandkit como media") — as `{key, label, view}` rows for the generator's picker.
    `key` is the R2 key the media pipeline reads (`R2ReadingMediaStore`); `view` a
    short-lived `/r2media` path for the thumbnail ("" when none could be issued)."""
    from qualify_api.creative.brand_kit_store import EXTRA, FONT, LOGO, BrandKitStore

    rows: list[dict[str, str]] = []
    seen: set[str] = set()
    for asset in BrandKitStore().list_assets(tenant_id=tenant_id, brand_id=brand_id):
        content_type = _brand_media_type(asset.content_type, asset.object_key)
        if asset.kind == FONT or not content_type or asset.object_key in seen:
            continue
        seen.add(asset.object_key)
        if asset.kind == LOGO:
            label = "Logo"
        elif asset.kind == EXTRA:
            label = asset.label.strip() or "Elemento"
        else:  # a logo version: its slot is the version's name
            label = (asset.label.strip() or asset.slot.replace("_", " ")).capitalize()
        try:
            view = issue_view_path(tenant_id, asset.object_key, "image", content_type)
        except Exception as exc:  # noqa: BLE001 — a thumbnail is not worth failing the step
            logger.warning("brand media view not issued: %s", type(exc).__name__)
            view = ""
        rows.append(
            {
                "key": asset.object_key,
                "label": label,
                "view": view,
                # a logo takes the brand mark's place; an element is used as its note says
                "kind": "element" if asset.kind == EXTRA else "logo",
                "usage": " ".join(asset.context.split()),
            }
        )
    return tuple(rows)


def only_svg_logos(tenant_id: UUID, brand_id: UUID) -> bool:
    """The brand has a logo, but none `brand_media` can offer: the video cannot use it."""
    from qualify_api.creative.brand_kit_store import EXTRA, FONT, BrandKitStore

    logos = [
        _brand_media_type(asset.content_type, asset.object_key)
        for asset in BrandKitStore().list_assets(tenant_id=tenant_id, brand_id=brand_id)
        if asset.kind not in (EXTRA, FONT)
    ]
    return bool(logos) and not any(logos)


def _piece_label(title: str, media_type: str, created_at: object) -> str:
    """A piece by its title (§ request 2026-10-14: «el título del video, no lo del
    prompt») — its copy's hook — else by what it is and when it was made."""
    title = " ".join(title.split())
    if title:
        return title[:40] + "…" if len(title) > 40 else title
    what = "Video" if media_type == "video" else "Imagen"
    day = getattr(created_at, "day", None)
    month = getattr(created_at, "month", None)
    return f"{what} del {day} {_MONTHS[month - 1]}" if day and month else what


#: What a publication is, for its thumbnail's mark in «Publicaciones» (Deivid
#: 2026-11-17: «quiero que haya una manera de distinguir cuales son videos, galerias e
#: imagenes»): a file of a piece with several files is a gallery's (carousel) slide.
PIECE_KIND_VIDEO = "video"
PIECE_KIND_GALLERY = "gallery"
PIECE_KIND_IMAGE = "image"


def piece_kind(media_type: str, files_in_piece: int) -> str:
    """`gallery` for a file of a piece with two or more files (a carousel), else
    `video` or `image` by the file itself."""
    if files_in_piece > 1:
        return PIECE_KIND_GALLERY
    return PIECE_KIND_VIDEO if media_type == "video" else PIECE_KIND_IMAGE


def brand_pieces(tenant_id: UUID, brand_id: UUID) -> tuple[dict[str, str], ...]:
    """The images and videos of the brand's own pieces, the most recent first — what a
    carousel's «De una pieza» slide picks from (§ request 2026-10-09). `view` is a
    short-lived `/r2media` path of the thumbnail (a video's poster frame), "" when the
    file is not in R2 or has no poster; `label` says which piece it came from; `kind`
    whether the piece is a video, a gallery or an image (`piece_kind`); `piece` the
    piece's id and `position` the file's place in it ("0", "1"…) — a gallery picked
    whole goes in in its carousel order (ED-10, Deivid 2026-11-17: «cuando selecciona
    una galería solo trae una imagen, no todo su contenido»)."""
    from qualify_api.creative.pieces import DbPieceFiles

    files = DbPieceFiles().files(tenant_id=tenant_id, brand_id=brand_id)
    per_piece: dict[object, int] = {}
    for piece in files:
        per_piece[piece.draft_id] = per_piece.get(piece.draft_id, 0) + 1
    rows: list[dict[str, str]] = []
    seen: set[str] = set()
    placed: dict[object, int] = {}
    for piece in files:
        if piece.object_key in seen:
            continue
        seen.add(piece.object_key)
        position = placed.get(piece.draft_id, 0)
        placed[piece.draft_id] = position + 1
        thumb = piece.object_key if piece.media_type == "image" else piece.poster_key
        try:
            view = issue_view_path(tenant_id, thumb, "image") if thumb else ""
        except Exception as exc:  # noqa: BLE001 — a thumbnail is not worth failing the list
            logger.warning("piece view not issued: %s", type(exc).__name__)
            view = ""
        rows.append(
            {
                "key": piece.object_key,
                "media_type": piece.media_type,
                "kind": piece_kind(piece.media_type, per_piece.get(piece.draft_id, 1)),
                "label": _piece_label(piece.title, piece.media_type, piece.created_at),
                "view": view,
                "piece": str(piece.draft_id),
                "position": str(position),
            }
        )
    return tuple(rows)


def piece_sound_limits(model: str | None = None) -> dict[str, str]:
    """m-25143472: the reference-audio limits of `model` (the active video model by
    default), as the screen shows them before the owner picks: `{"min_s": "2",
    "max_s": "15", "total_s": "15"}` on Seedance 2.0 («30» on 2.5)."""
    from qualify_api.creative.piece_sound_keys import sound_seconds_label
    from qualify_api.creative.piece_sounds import sound_limits

    return {name: sound_seconds_label(value) for name, value in sound_limits(model).items()}


def piece_sounds(
    tenant_id: UUID, brand_id: UUID, model: str | None = None
) -> tuple[dict[str, str], ...]:
    """m-25143472: «De tus publicaciones» in «Audio» — the videos of the brand's pieces,
    the most recent first, each with its sound. BLOCKING: it may measure up to
    `MEASURE_PER_CALL` videos not measured yet (it reads them from R2) — call it through
    `load_piece_sounds`, never on the event loop. Every value is text:

    - `piece` (the piece's id), `key` (the video's key: what `piece_sound_reference`
      takes), `label` and `view` (its poster), as `brand_pieces`;
    - `measured` «1» once its sound was measured, «» while not yet (ask again later);
    - `has_audio` «1» / «0» («» while not measured); `duration_s` its sound's seconds
      («12.4», «» while not measured);
    - `used_s` the seconds the AI would use on `model` («15»), `max_s` the model's
      limit per audio, `trimmed` «1» when the sound is longer than it, and `notice`
      «La IA usa solo los primeros 15 segundos de este sonido.» then (else «»);
    - `problem` the words when it cannot be used («Este video no tiene sonido. Elige
      otro.», the 2-second minimum), else «» — a row shows its short state («Sin
      sonido»), the sentence is for when the owner picks it anyway;
    - `selectable` «1» when the row can be picked, «» for a video whose sound could
      never be checked (gone from storage, or a file that cannot be read): `measured`
      «1», `has_audio` «0» and `problem` «Este sonido no se puede usar.» («Este video
      ya no está disponible.» when it is gone) — it is never
      read again, and `make_piece_sound_reference` refuses it without downloading it;
    - `duration_label` «0:12» and `used_label` «10,6» already in Spanish (the numbers
      above keep a dot for the screen's arithmetic).

    A row not measured yet can still be picked (`piece_sound_reference` measures it);
    the screen asks again while any row says `measured` «»."""
    from qualify_api.creative.piece_sound_keys import sound_seconds_label, used_seconds
    from qualify_api.creative.piece_sounds import (
        UNCHECKED_TEXTS,
        piece_sound_files,
        refusal_text,
        sound_limits,
        trimmed_notice,
    )

    limits = sound_limits(model)
    rows: list[dict[str, str]] = []
    for item in piece_sound_files(tenant_id, brand_id):
        piece = item.file
        try:
            view = issue_view_path(tenant_id, piece.poster_key, "image") if piece.poster_key else ""
        except Exception as exc:  # noqa: BLE001 — a thumbnail is not worth failing the list
            logger.warning("piece sound view not issued: %s", type(exc).__name__)
            view = ""
        unchecked = item.problem is not None
        measured = unchecked or item.has_audio is not None
        seconds = 0.0 if unchecked else (item.duration_s or 0.0)
        usable = not unchecked and bool(item.has_audio) and seconds >= limits["min_s"]
        used = used_seconds(seconds, limits["max_s"]) if usable else 0.0
        trimmed = usable and seconds > limits["max_s"] + 0.05
        if unchecked:
            problem = UNCHECKED_TEXTS[item.problem]
        elif not measured or usable:
            problem = ""
        elif not item.has_audio:
            problem = refusal_text("no_sound", model)
        else:
            problem = refusal_text("too_short", model)
        rows.append(
            {
                "piece": str(piece.draft_id),
                "key": piece.object_key,
                "label": _piece_label(piece.title, piece.media_type, piece.created_at),
                "view": view,
                "measured": "1" if measured else "",
                "has_audio": "" if not measured else ("1" if item.has_audio else "0"),
                "duration_s": f"{seconds:.1f}" if measured and not unchecked else "",
                "used_s": sound_seconds_label(used) if usable else "",
                "max_s": sound_seconds_label(limits["max_s"]),
                "trimmed": "1" if trimmed else "",
                "notice": trimmed_notice(used) if trimmed else "",
                "problem": problem,
                "selectable": "" if unchecked else "1",
                "duration_label": _clock(seconds) if measured and not unchecked else "",
                "used_label": sound_seconds_label(used).replace(".", ",") if usable else "",
            }
        )
    return tuple(rows)


def _clock(seconds: float) -> str:
    """`72.4` → «1:12» (whole seconds, as a player shows a length)."""
    whole = int(seconds)
    return f"{whole // 60}:{whole % 60:02d}"


def piece_sound_seconds_left(
    audio_keys: Sequence[str],
    model: str | None = None,
    measured: Mapping[str, float] | None = None,
) -> float:
    """m-25143472: the seconds of reference audio still free under one AI part whose
    audios are `audio_keys` (a piece's sound counts by its key; an owner's audio by
    `measured`, else 0) — pass it as `max_seconds` to `make_piece_sound_reference`, and
    show «Caben {s} segundos de audio más…» before the owner picks. Pure, no I/O."""
    from qualify_api.creative.piece_sounds import audio_seconds_left

    return audio_seconds_left(audio_keys, model, measured=measured)


def piece_sound_reference(
    tenant_id: UUID,
    brand_id: UUID,
    video_key: str,
    *,
    start_s: float = 0.0,
    end_s: float | None = None,
    row: int = 0,
    model: str | None = None,
    max_seconds: float | None = None,
) -> dict[str, Any]:
    """m-25143472: the sound of the piece video `video_key` as a reference audio. BLOCKING
    (it may download, cut and store): call it through `make_piece_sound_reference`.
    `max_seconds`: what is still free under the part (`piece_sound_seconds_left`); the
    cut is at most that («Ya no caben más audios en esta parte con IA.» under 2 s).

    `{"reference": {...ClipReference as JSON: kind "audio", key, start_s, end_s, row,
    origin "piece", source_id <piece id>}, "used_seconds": 15.0, "source_seconds": 42.3,
    "trimmed": True, "notice": "La IA usa solo los primeros 15 segundos de este sonido.",
    "error": ""}` — or, when it cannot be used, `{"error": "<the owner's words>"}` and
    nothing else."""
    from qualify_api.creative.piece_sounds import PieceSoundRefused
    from qualify_api.creative.piece_sounds import piece_sound_reference as make

    try:
        result = make(
            tenant_id,
            brand_id,
            video_key,
            model=model,
            start_s=start_s,
            end_s=end_s,
            row=row,
            max_seconds=max_seconds,
        )
    except PieceSoundRefused as refused:
        return {"error": refused.text}
    return {**result.as_dict(), "error": ""}


async def load_piece_sounds(
    tenant_id: UUID, brand_id: UUID, model: str | None = None
) -> tuple[dict[str, str], ...]:
    """`piece_sounds` off the event loop (a worker thread, as the Galería reads)."""
    import asyncio

    return await asyncio.to_thread(piece_sounds, tenant_id, brand_id, model)


async def make_piece_sound_reference(
    tenant_id: UUID,
    brand_id: UUID,
    video_key: str,
    *,
    start_s: float = 0.0,
    end_s: float | None = None,
    row: int = 0,
    model: str | None = None,
    max_seconds: float | None = None,
) -> dict[str, Any]:
    """`piece_sound_reference` off the event loop, holding the process's one heavy-media
    slot (`heavy_media`): cutting a sound decodes and encodes, like a catalog clip."""
    from functools import partial

    from .heavy_media import heavy_media_slot, run_heavy_in_thread

    job = partial(
        piece_sound_reference,
        tenant_id,
        brand_id,
        video_key,
        start_s=start_s,
        end_s=end_s,
        row=row,
        model=model,
        max_seconds=max_seconds,
    )
    async with heavy_media_slot():
        return await run_heavy_in_thread(job)


def template_blocker(
    tenant_id: UUID,
    brand_id: UUID,
    *,
    content_type: str,
    product_ref: str,
    product_keys: Sequence[str],
    source_media_key: str,
    content_format: str,
) -> str:
    """Why the template this Post would get cannot be made ("" when it can) — checked
    on «¿Todo listo?» since «¿Cómo la hacemos?», which used to say it, left the wizard
    (§ 2026-10-06): too few photos for the router's template, or no output of the
    chosen format. The same router `MediaProducer` runs, so Generar cannot disagree."""
    from qualify_api.creative.media import template_port
    from qualify_creative.render import TemplateRegistry

    options = recipe_options(
        tenant_id,
        brand_id,
        content_type=content_type,
        product_ref=product_ref,
        product_keys=product_keys,
        source_media_key=source_media_key,
    )
    remotion = next((o for o in options if o.key == "remotion"), None)
    if remotion is None or not remotion.template_id:
        return "ninguna plantilla publicada sirve a esta pieza"
    if not remotion.available:
        return remotion.reason
    manifest = TemplateRegistry.from_dir().get(remotion.template_id, remotion.template_version)
    if template_port(manifest, ContentFormat(content_format)) is None:
        return f"la plantilla «{manifest.name}» no tiene ese formato"
    return ""


# ---------------------------------------------------------------------------
# Drafts (list + detail)


def list_drafts(tenant_id: UUID, brand_id: UUID) -> tuple[DraftSummaryVM, ...]:
    """The brand's drafts, newest first, THROUGH the service (its listing runs the
    reaper first — §7.4 — so an orphaned draft shows as failed/timeout, never as an
    eternal spinner). Topics come from one RLS-scoped read over the briefs."""
    records = production_content_service().list_drafts(tenant_id=tenant_id, brand_id=brand_id)
    topics: dict[UUID, str] = {}
    brief_ids = [record.brief_id for record in records]
    if brief_ids:
        with tenant_session(tenant_id) as session:
            rows = session.execute(
                select(orm.ContentBrief.id, orm.ContentBrief.topic).where(
                    orm.ContentBrief.id.in_(brief_ids)
                )
            ).all()
            topics = {row[0]: row[1] for row in rows}
    zone = business_zone(tenant_id) if records else ZoneInfo("UTC")
    given_back = _given_back(tenant_id, records)
    failed = [record for record in records if record.status == "failed"]
    lost: frozenset[UUID] = frozenset()
    if failed:
        lost = (
            production_content_service()
            .preview_states(tenant_id=tenant_id, drafts=failed)
            .lost_refunded
        )
    return tuple(
        build_draft_summary_vm(
            draft_id=str(record.id),
            topic=owner_topic(topics.get(record.brief_id) or ""),
            status=record.status,
            created_label=_format_dt(record.created_at, zone),
            failure_reason=record.failure_reason,
            failure_detail=getattr(record, "failure_detail", None) or "",
            given_back=given_back.get(record.id),
            preview_refunded=record.id in lost,
        )
        for record in records
    )


def _given_back(
    tenant_id: UUID, drafts: Sequence[DraftRecord | DraftDetail]
) -> dict[UUID, GivenBack | None]:
    """m-25419930: what the ledger says of the drafts the monthly limit stopped, in one
    read; nothing is read when there is none."""
    stopped = [d.id for d in drafts if d.failure_reason == FailureReason.BUDGET_EXCEEDED.value]
    if not stopped:
        return {}
    return production_content_service().given_back(tenant_id=tenant_id, draft_ids=stopped)


def _draft_costs(tenant_id: UUID, draft_id: UUID) -> tuple[Decimal | None, tuple[str, ...]]:
    """(total cost, distinct model ids) from the draft's usage events — cost provenance
    over facts (§6.5: the cost is shown always)."""
    with tenant_session(tenant_id) as session:
        total = session.scalar(
            select(func.sum(orm.CreativeUsageEvent.cost_usd)).where(
                orm.CreativeUsageEvent.draft_id == draft_id
            )
        )
        models = session.scalars(
            select(orm.CreativeUsageEvent.model_id)
            .where(orm.CreativeUsageEvent.draft_id == draft_id)
            .distinct()
            .order_by(orm.CreativeUsageEvent.model_id)
        ).all()
        return (Decimal(total) if total is not None else None, tuple(models))


def _brief_context(
    tenant_id: UUID, brief_id: UUID, brand_id: UUID, *, avatars: bool
) -> tuple[bool, str, bool, bool]:
    """What the detail needs of the brief, in one query: whether an ad editor is relevant
    and its default link; and, with `avatars` (a Clip while an avatar switch is on),
    whether it has avatar blocks and whether AI parts come with them (m-25112921). The
    brief the worker writes once every block is made has no plan: the one it came from
    (`derived_from_brief_id`) says so."""
    columns: list[Any] = [orm.ContentBrief.intent, orm.BrandKit.ads_destination_url]
    source = aliased(orm.ContentBrief)
    if avatars:
        columns += [orm.ContentBrief.media.label("media"), source.media.label("source_media")]
    query = select(*columns).outerjoin(
        orm.BrandKit,
        (orm.BrandKit.brand_id == orm.ContentBrief.brand_id)
        & (orm.BrandKit.tenant_id == orm.ContentBrief.tenant_id),
    )
    if avatars:
        query = query.outerjoin(
            source,
            (source.id == cast(orm.ContentBrief.media["derived_from_brief_id"].astext, PG_UUID))
            & (source.tenant_id == orm.ContentBrief.tenant_id),
        )
    with tenant_session(tenant_id) as session:
        row = session.execute(
            query.where(
                orm.ContentBrief.id == brief_id,
                orm.ContentBrief.tenant_id == tenant_id,
                orm.ContentBrief.brand_id == brand_id,
            )
        ).first()
    if row is None:
        return False, "", False, False
    media = (row.media or {}) if avatars else {}
    has_avatars = avatars and bool(
        media.get("clip_avatar_plan") or (row.source_media or {}).get("clip_avatar_plan")
    )
    mixed = bool(has_avatars and media.get("ai_parts"))
    if row.intent not in {"ads", "both"}:
        return False, "", has_avatars, mixed
    return True, row.ads_destination_url or "", has_avatars, mixed


def _detail_to_vm(tenant_id: UUID, detail: DraftDetail) -> DraftVM:
    variants: list[CopyVariantVM] = [
        build_variant_vm(
            variant_id=str(v.id),
            ordinal=v.ordinal,
            copy=v.copy,
            edited_copy=v.edited_copy,
            fidelity=v.fidelity,
        )
        for v in detail.variants
    ]
    total, model_ids = _draft_costs(tenant_id, detail.id)
    retention = _retention(tenant_id, detail.id)
    purged = retention is not None and retention.is_purged
    # m-24828907: a purged piece's keys point at nothing in R2 — no view tokens for them.
    media = (
        ()
        if purged
        else _with_r2_urls(
            tenant_id,
            build_media_vms(
                [
                    # R2-only media has no provider URL: its object key is what the screen
                    # resolves (`_with_r2_urls` mints the backend URL for it).
                    (
                        item.media_url or item.object_key or "",
                        item.media_type,
                        item.position,
                        item.params,
                    )
                    for item in detail.media
                ],
                formats={
                    item.position: image_format_label(item.width, item.height)
                    for item in detail.media
                },
            ),
        )
    )
    zone = business_zone(tenant_id) if detail.created_at else ZoneInfo("UTC")
    vm = build_draft_vm(
        draft_id=str(detail.id),
        status=detail.status,
        failure_reason=detail.failure_reason,
        variants=variants,
        image_url=detail.image.media_url if detail.image is not None else None,
        total_cost_usd=total,
        voice_profile_version=detail.voice_profile_version,
        model_ids=model_ids,
        data_template=getattr(detail, "pipeline_version", None) == DATA_TEMPLATE_VERSION,
        data_template_name=data_template_of(detail.media),
        requires_ai_disclosure=detail.requires_ai_disclosure,
        created_label=_format_dt(detail.created_at, zone),
        kind=detail.kind,
        reuse_type=getattr(detail, "reuse_type", None),
        media=media,
        failure_detail=owner_failure_detail(detail.failure_detail),
        given_back=_given_back(tenant_id, (detail,)).get(detail.id),
        warnings=tuple(warning.detail for warning in detail.warnings),
        notes=tuple(getattr(detail, "notes", ())),
        waiting_vendor=bool(getattr(detail, "waiting_vendor", False)),
        long_design=bool(getattr(detail, "long_design", False)),
        recovering=bool(getattr(detail, "recovering", False)),
        preview_refunded=bool(getattr(detail, "preview_refunded", False)),
        # m-24820837: a replica names the reel it was made from (the brief's own data).
        source_reel=getattr(detail, "source_reel", None),
    )
    active_id = str(getattr(detail, "active_version_id", None) or "")
    viewed_id = str(getattr(detail, "viewed_version_id", None) or active_id)
    preview = bool(getattr(detail, "is_version_preview", False))
    brief_id, brand_id = getattr(detail, "brief_id", None), getattr(detail, "brand_id", None)
    has_ad_destination, brand_ad_url, clip_avatars, clip_mixed = (
        _brief_context(
            tenant_id,
            brief_id,
            brand_id,
            avatars=detail.kind == "clip" and any(clip_avatar_kinds().values()),
        )
        if isinstance(brief_id, UUID) and isinstance(brand_id, UUID)
        else (False, "", False, False)
    )
    vm = dataclasses.replace(
        vm,
        has_ad_destination=has_ad_destination,
        brand_ads_destination_url=brand_ad_url,
        clip_avatars=clip_avatars,
        clip_mixed=clip_mixed,
        revision=detail.revision,
        versions=tuple(
            PieceVersionVM(
                version_id=str(version.id),
                label=f"Versi\u00f3n {version.revision}",
                created_label=_format_dt(version.created_at, zone),
                available=version.status == "active",
                current=str(version.id) == active_id,
            )
            for version in getattr(detail, "versions", ())
        ),
        active_version_id=active_id,
        viewed_version_id=viewed_id,
        viewing_previous_version=preview,
        can_restore_version=bool(getattr(detail, "can_restore_version", False)) and not purged,
        image_texts=() if purged or preview else _image_texts(tenant_id, detail),
        images_seen=images_seen(detail.media),
    )
    if preview:
        vm = dataclasses.replace(
            vm,
            can_approve=vm.can_approve and vm.can_restore_version,
            can_reject=False,
            can_regenerate=False,
            can_edit=False,
            download_path="",
            download_name="",
        )
    # m-24820142: the Seedance 2.5 draft videos' state (badge, final, retry)
    video_params = [item.params for item in detail.media]
    approved = detail.status == "approved"
    vm = dataclasses.replace(
        vm,
        video_draft=clip_final_video(tenant_id, detail.id, video_params, approved=approved)
        or closed_final_video(tenant_id, detail.id, video_params, approved=approved)
        or _with_expiry(
            tenant_id,
            # approved with a video still at its draft: its final was never ordered
            _summary_video(video_params, approved=approved),
            video_params,
            approved=approved,
        ),
    )
    # m-24820842: «Crear las que faltan» — a failed gallery with slides kept
    can_finish = (
        vm.is_failed
        and int(getattr(detail, "kept_slides", 0) or 0) > 0
        and not purged
        and not preview
    )
    vm = dataclasses.replace(
        vm,
        can_finish_gallery=can_finish,
        missing_slides=(
            gallery_missing_slides(
                int(getattr(detail, "gallery_slides", 0) or 0),
                int(getattr(detail, "kept_slides", 0) or 0),
            )
            if can_finish
            else 0
        ),
    )
    if purged:
        assert retention is not None
        when = retention.purged_at.isoformat() if retention.purged_at else None
        return dataclasses.replace(vm, media_purged=True, purged_label=purged_label(when))
    if retention is not None:
        vm = dataclasses.replace(
            vm,
            retention_notice=retention_notice(
                retention.state.value,
                retention.deadline.isoformat() if retention.deadline else None,
                retention.days_left(datetime.now(UTC)),
            ),
        )
    if (
        detail.revision > 1
        and detail.status in {"drafting", "generated", "rejected"}
        and any(draft_state(item.params) for item in detail.media)
    ):
        from .final_review_provider import pending_version_note

        vm = dataclasses.replace(
            vm, other_version_pending=pending_version_note(tenant_id, detail.id)
        )
    return vm if preview else _with_download(tenant_id, detail, vm)


def _retention(tenant_id: UUID, draft_id: UUID) -> Retention | None:
    """The piece's retention verdict (m-24828907); None when it has no R2 files, or when
    it cannot be read — a warning is not worth failing the page."""
    try:
        with tenant_session(tenant_id) as session:
            return retention_of(session, tenant_id, [draft_id], datetime.now(UTC)).get(draft_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("piece retention unreadable: %s", type(exc).__name__)
        return None


def _with_download(tenant_id: UUID, detail: DraftDetail, vm: DraftVM) -> DraftVM:
    """«Descargar todo» (m-24828908): the piece's `.zip` path, minted only once there is
    something to download — never on every poll of a draft still generating. A token that
    cannot be minted (Redis down) only costs the button."""
    if vm.is_drafting or not (detail.variants or detail.media):
        return vm
    try:
        path = issue_download_path(tenant_id, detail.id)
    except Exception as exc:  # noqa: BLE001 — a download link is not worth failing the page
        logger.warning("piece download token not issued: %s", type(exc).__name__)
        return vm
    return dataclasses.replace(
        vm, download_path=path, download_name=archive_name(_brand_name(tenant_id), detail.title)
    )


def _brand_name(tenant_id: UUID) -> str:
    """The tenant's brand name, "" when it cannot be read (the archive is still named)."""
    try:
        with tenant_session(tenant_id) as session:
            return session.scalar(select(Brand.name).order_by(Brand.created_at)) or ""
    except Exception as exc:  # noqa: BLE001 — a file name is not worth failing the page
        logger.warning("brand name unreadable: %s", type(exc).__name__)
        return ""


def piece_archive(tenant_id: UUID, draft_id: UUID) -> tuple[str, bytes] | None:
    """The piece as a `.zip` — its files and `texto.txt`, never the prompt (`piece_export`).
    Read through RLS: a draft of another tenant is None. Blocking (R2 reads)."""
    detail = production_content_service().get_draft(tenant_id=tenant_id, draft_id=draft_id)
    if detail is None:
        return None
    retention = _retention(tenant_id, draft_id)
    if retention is not None and retention.is_purged:
        return None  # m-24828907: nothing left to download (a link minted before the purge)
    store = R2ReadingMediaStore(LocalMediaStore(media_root()))
    kind_label = draft_kind_label(
        detail.kind,
        has_video=any(item.media_type == "video" for item in detail.media),
        data_template=data_template_of(detail.media),
    )
    # inside the archive the files are named by what they are («clip-1.mp4»): a POST's
    # title is often its whole context, too long for a file name — that goes on the .zip
    files, missing = piece_files(detail, store.read, stem=slug(kind_label) or "pieza")
    text = piece_text(title=detail.title, kind_label=kind_label, copy=piece_copy(detail))
    return archive_name(_brand_name(tenant_id), detail.title), build_archive(files, text, missing)


def _with_r2_urls(tenant_id: UUID, media: tuple[MediaVM, ...]) -> tuple[MediaVM, ...]:
    """Media that lives only in R2 gets a short-lived backend URL (`r2_media`); the rest
    keeps resolving through the local upload store. A token that cannot be minted (e.g.
    Redis down) only costs the preview — the draft itself still loads."""

    def view(key: str, media_type: str) -> str:
        if not is_r2_key(key):
            return ""
        try:
            return issue_view_path(tenant_id, key, media_type)
        except Exception as exc:  # noqa: BLE001 — a preview is not worth failing the page
            logger.warning("r2 media token not issued: %s", type(exc).__name__)
            return ""

    return tuple(
        dataclasses.replace(
            item,
            url=view(item.key, item.media_type),
            poster_url=view(item.poster_key, "image") if item.poster_key else "",
        )
        for item in media
    )


def preview_draft_version(tenant_id: UUID, draft_id: UUID, version_id: UUID) -> DraftVM:
    detail = production_content_service().preview_version(
        tenant_id=tenant_id, draft_id=draft_id, version_id=version_id
    )
    return _detail_to_vm(tenant_id, detail)


def restore_draft_version(tenant_id: UUID, draft_id: UUID, version_id: UUID) -> DraftVM:
    detail = production_content_service().restore_version(
        tenant_id=tenant_id, draft_id=draft_id, version_id=version_id
    )
    return _detail_to_vm(tenant_id, detail)


def draft_detail(tenant_id: UUID, draft_id: UUID) -> DraftVM | None:
    """One draft with variants, image and cost line; None when missing or not visible
    to this tenant (RLS makes the two indistinguishable, on purpose)."""
    detail = production_content_service().get_draft(tenant_id=tenant_id, draft_id=draft_id)
    if detail is None:
        return None
    vm = _detail_to_vm(tenant_id, detail)
    queue = draft_queue(tenant_id, draft_id, vm.kind)
    if queue.cancelled:
        vm = dataclasses.replace(
            vm, video_draft=dataclasses.replace(vm.video_draft, can_retry=False)
        )
    if vm.kind == "clip" and vm.can_edit and clip_text_on():
        about, product_id = _clip_text_context(tenant_id, detail.brand_id, detail.brief_id)
        vm = dataclasses.replace(
            vm, clip_text_ai=True, clip_about=about, clip_product_id=product_id
        )
    return dataclasses.replace(vm, queue=queue)


def _clip_text_context(tenant_id: UUID, brand_id: UUID, brief_id: UUID) -> tuple[str, str]:
    """`(about, product_id)` of a Clip for «Mejorar con IA»: the owner's idea as they wrote
    it, and the one product of its reference photos or, with none, the only Catálogo product
    with the brief's product name. Best effort: without them the suggestion says less."""
    try:
        about, shown, named = _clip_brief_context(tenant_id, brief_id)
        if not shown and named:
            window = int(monotonic() // CATALOG_NAMES_SECONDS)
            shown = tuple(
                product_id
                for product_id, name in _catalog_names(tenant_id, brand_id, window)
                if name == named
            )
        return about, shown[0] if len(shown) == 1 else ""
    except Exception as exc:  # noqa: BLE001 — an extra of the read, never fatal
        logger.warning("clip text context not read (%s)", type(exc).__name__)
        return "", ""


@lru_cache(maxsize=256)
def _clip_brief_context(tenant_id: UUID, brief_id: UUID) -> tuple[str, tuple[str, ...], str]:
    """`(about, products of the references, product name)` of a brief. Cached: a brief never
    changes and the piece is read on every poll; a failed read raises, so it is tried
    again."""
    from qualify_api.creative.service import PostgresContentRepository  # noqa: PLC0415

    from .generator_summary_vm import owner_topic  # noqa: PLC0415

    brief = PostgresContentRepository().get_brief(tenant_id=tenant_id, brief_id=brief_id)
    if brief is None:
        return "", (), ""
    shown = {str(r.product_id) for r in brief.media.clip_references if r.product_id}
    return owner_topic(brief.topic), tuple(sorted(shown)), (brief.product_ref or "").strip()


#: How long a product's new name may take to be seen here.
CATALOG_NAMES_SECONDS = 60


@lru_cache(maxsize=64)
def _catalog_names(tenant_id: UUID, brand_id: UUID, window: int) -> tuple[tuple[str, str], ...]:
    """`(id, name)` of the brand's products, kept for one `window` of time."""
    from .catalog_provider import list_products  # noqa: PLC0415

    return tuple((p.product_id, p.name.strip()) for p in list_products(tenant_id, brand_id))


def _queue_dispatch() -> bool:
    return os.environ.get("QUALIFY_CREATIVE_DISPATCHER", "inline").strip().lower() == "queue"


def draft_queued(tenant_id: UUID, draft_id: UUID) -> bool:
    """Only whether the piece waits in line: what a read of each part of a Clip needs."""
    return _queue_dispatch() and queue_status(tenant_id=tenant_id, draft_id=draft_id).queued


def draft_queue(tenant_id: UUID, draft_id: UUID, kind: str = "") -> QueueVM:
    """`kind`: the piece's, when the caller has it — the server only says whether it is a
    video for a change (m-25419929)."""
    from .creative_vm import QUEUE_VIDEO_KINDS, queue_vm  # noqa: PLC0415

    if not _queue_dispatch():
        return queue_vm()
    status = queue_status(tenant_id=tenant_id, draft_id=draft_id)
    return queue_vm(
        queued=status.queued,
        can_cancel=status.can_cancel,
        cancelled=status.cancelled,
        estimated_minutes=status.estimated_minutes,
        kept_previous=status.kept_previous,
        refunded_previews=status.refunded_previews,
        refunded_creations=status.refunded_creations,
        video=status.video and (not kind or kind in QUEUE_VIDEO_KINDS),
        cancels_change=status.cancels_change,
        first_video=status.first_video,
        was_approved=status.was_approved,
    )


def cancel_draft_queue(tenant_id: UUID, draft_id: UUID, user_id: UUID) -> None:
    cancel_queued(tenant_id=tenant_id, draft_id=draft_id, user_id=user_id)


# ---------------------------------------------------------------------------
# HITL #2


#: The fixed line above the fields, by where the printed price came from.
_PRICE_NOTES = {
    "product": (
        "El precio no se cambia aquí: es el de tu producto cuando creaste esta publicación. "
        "Si cambió, actualízalo en Galería y crea una publicación nueva."
    ),
    "typed": (
        "El precio no se cambia aquí: es el que escribiste para esta publicación. "
        "Si cambió, crea una publicación nueva."
    ),
}


#: m-25192166: an image of the brand's style may print the business's own data.
_FACTS_NOTE = (
    "El horario, la dirección, el teléfono y las formas de pago no se cambian aquí. Si cambió tu "
    "horario, tu dirección o una forma de pago, corrígelo en «Tu marca», «Datos de tu negocio», y "
    "crea una publicación nueva."
)
_PLACEHOLDERS = {"call_phrase": "Ej.: Pídelo hoy por WhatsApp"}


def _image_texts(tenant_id: UUID, detail: DraftDetail) -> tuple[ImageTextSlideVM, ...]:
    """The images whose words can be changed (m-25017288). The service is asked only for a
    piece the compositor drew; a failed read offers nothing, never breaks the screen."""
    if not any((item.params or {}).get("composer") in COMPOSERS for item in detail.media):
        return ()
    try:
        slides = production_content_service().image_text_slides(
            tenant_id=tenant_id, draft_id=detail.id
        )
    except Exception as exc:  # noqa: BLE001 - an extra button, never the piece's screen
        logger.warning("image texts of %s unreadable: %s", detail.id, type(exc).__name__)
        return ()
    out: list[ImageTextSlideVM] = []
    for slide in slides:
        label = (
            "Cambiar el texto de la imagen"
            if len(detail.media) == 1
            else f"Cambiar el texto de la imagen {slide.position + 1}"
        )
        out.append(
            ImageTextSlideVM(
                position=slide.position,
                button_label=label,
                layer_id=str(slide.layer_id),
                fields=tuple(
                    ImageTextFieldVM(
                        name=slot.name,
                        label=slot.label,
                        value=slot.value,
                        max_chars=slot.max_chars,
                        placeholder=_PLACEHOLDERS.get(slot.name, ""),
                    )
                    for slot in slide.slots
                ),
                price_note=_PRICE_NOTES.get(slide.price, ""),
                facts_note=_FACTS_NOTE if slide.facts else "",
                one_of=slide.one_of,
                warnings=slide.warnings,
            )
        )
    return tuple(out)


def edit_image_text(
    tenant_id: UUID,
    draft_id: UUID,
    user_id: UUID,
    *,
    position: int,
    layer_id: UUID,
    texts: Mapping[str, str],
) -> str:
    """Save the owner's words on one image and compose it again (m-25017288): the sentence
    to tell the owner, "" when nothing changed. A `ValueError` is what they read instead."""
    result = production_content_service().edit_image_text(
        tenant_id=tenant_id,
        draft_id=draft_id,
        position=position,
        layer_id=layer_id,
        texts=texts,
        user_id=user_id,
    )
    if not result.changed:
        return ""
    if result.unscheduled:
        return (
            "Listo. La publicación salió del calendario: al aprobarla vuelve a su fecha, "
            "si todavía no ha pasado."
        )
    if result.approval_voided:
        return "Listo. Mira la imagen y apruébala de nuevo."
    return "Listo, cambiamos el texto de tu imagen."


def edit_variant(
    tenant_id: UUID,
    variant_id: UUID,
    user_id: UUID,
    *,
    hook: str,
    caption: str,
    hashtags: str,
    cta: str,
    script: str | None = None,
    ads_cta_type: str | None = None,
    ads_destination_url: str | None = None,
    expected_revision: int | None = None,
) -> tuple[str, ...]:
    """Re-run layer 1 over the operator's edit through the service; returns the hard
    failures as display strings ("regla: detalle"), empty when the edit was stored.

    A malformed edit (hook over 60 chars, etc.) comes back as a blocking message too —
    pydantic rejecting the payload and layer 1 rejecting a claim both mean "the approve
    button stays blocked WITH the reason", per §6.5.
    """
    service = production_content_service()
    # Merged over the stored copy: what the editor does not show (the ads slots, the
    # script's shot list) survives the edit.
    base = service.variant_copy(tenant_id=tenant_id, variant_id=variant_id)
    changes: dict[str, object] = {
        "hook": hook.strip(),
        "caption": caption,
        "hashtags": tuple(tag.lstrip("#") for tag in hashtags.split() if tag.strip("#")),
        "cta": cta.strip(),
    }
    if script is not None:
        changes["script"] = script.strip()
    if ads_cta_type is not None:
        try:
            changes["ads_cta_type"] = AdCTA(ads_cta_type)
        except ValueError:
            return ("Elige un botón de la lista para tu anuncio.",)
    if ads_destination_url is not None:
        changes["ads_destination_url"] = ads_destination_url.strip() or None
    try:
        payload = CopyPayload.model_validate(
            {**base.model_dump(), **changes}, context={"strict_ad_cta": True}
        )
    except ValidationError as exc:
        return tuple(_field_error(err) for err in exc.errors())
    failures = service.edit_variant(
        tenant_id=tenant_id,
        variant_id=variant_id,
        copy=payload,
        user_id=user_id,
        **({"expected_revision": expected_revision} if expected_revision is not None else {}),
    )
    return tuple(failure_label(f.rule, f.detail) for f in failures)


_FIELD_LABELS = {
    "hook": "La primera frase",
    "caption": "El caption",
    "cta": "El CTA",
    "script": "El guion",
    "ads_cta_type": "El botón del anuncio",
    "ads_destination_url": "El enlace del anuncio",
}


def _field_error(err: Mapping[str, object]) -> str:
    """A malformed edit in the operator's words: "La primera frase admite como máximo 60
    caracteres." rather than pydantic's "hook: String should have at most 60 characters"."""
    loc = err.get("loc") or ()
    field = str(loc[0]) if loc else ""
    if field == "ads_destination_url":
        return "Escribe un enlace completo que empiece por https://, sin espacios."
    if field == "ads_cta_type":
        return "Elige un botón de la lista para tu anuncio."
    label = _FIELD_LABELS.get(field, f"El campo «{field}»")
    ctx = err.get("ctx") or {}
    kind = str(err.get("type", ""))
    if kind == "string_too_long" and isinstance(ctx, Mapping):
        return f"{label} admite como máximo {ctx.get('max_length')} caracteres."
    if kind == "string_too_short" and isinstance(ctx, Mapping):
        return f"{label} necesita al menos {ctx.get('min_length')} caracteres."
    valid = "válida" if field == "hook" else "válido"
    return f"{label} no es {valid}: {err.get('msg', '')}"


def approve_draft(
    tenant_id: UUID, draft_id: UUID, variant_id: UUID, user_id: UUID, seen: str | None = None
) -> DraftVM:
    """HITL #2 approval through the FSM's guarded edge (a variant must be picked). `seen`:
    the `DraftVM.images_seen` on screen; without it a piece with composed stills is refused."""
    detail = production_content_service().approve(
        tenant_id=tenant_id, draft_id=draft_id, variant_id=variant_id, user_id=user_id, seen=seen
    )
    return _detail_to_vm(tenant_id, detail)


def approve_draft_version(
    tenant_id: UUID,
    draft_id: UUID,
    variant_id: UUID,
    user_id: UUID,
    version_id: UUID,
    seen: str | None = None,
) -> DraftVM:
    """Activate and approve exactly the selected historical variant, atomically."""
    detail = production_content_service().approve_version(
        tenant_id=tenant_id,
        draft_id=draft_id,
        version_id=version_id,
        variant_id=variant_id,
        user_id=user_id,
        seen=seen,
    )
    return _detail_to_vm(tenant_id, detail)


def creations_balance(
    tenant_id: UUID, brand_id: UUID
) -> tuple[int, int, str, int, int, int, int, tuple[int, str, int, str, int, str]] | None:
    """«Creaciones del mes» (CREAR-5): (left, quota, renews, videos_left, video_quota,
    previews_left, preview_quota, extras) — `renews` the day the quota renews as the owner
    reads it («1 de noviembre», "" when unknown); the videos and vistas previas are the
    month's (founder, 2026-10-24); `extras` what the live 90-day packs still bring and
    when the first of them expires, per counter (m-24852129: (creations, «22 de enero»,
    videos, …, vistas previas, …)) — or None when no quota is wired: the screens then say
    nothing about creations."""
    balance = production_content_service().creations_balance(tenant_id=tenant_id, brand_id=brand_id)
    if balance is None:
        return None
    return (
        balance.left,
        balance.quota,
        renewal_day_label(balance.renews_on),
        balance.videos_left,
        balance.video_quota,
        balance.previews_left,
        balance.preview_quota,
        balance_extras(balance),
    )


def balance_extras(balance: CreationsBalance) -> tuple[int, str, int, str, int, str]:
    """The extras of a balance as the owner reads them (expiry «22 de enero»)."""
    return (
        balance.extra_left,
        renewal_day_label(balance.extra_expires_on),
        balance.extra_videos_left,
        renewal_day_label(balance.extra_videos_expires_on),
        balance.extra_previews_left,
        renewal_day_label(balance.extra_previews_expires_on),
    )


def approval_videos(
    tenant_id: UUID, draft_id: UUID, version_id: UUID | None = None
) -> tuple[int, int, int, str] | None:
    """What approving a piece uses of the month's videos (founder, 2026-10-24):
    (videos, videos_left, video_quota, renews), or None when it makes no video, is not
    waiting for approval, or no quota is wired."""
    quote = production_content_service().approval_videos(
        tenant_id=tenant_id,
        draft_id=draft_id,
        **({"version_id": version_id} if version_id is not None else {}),
    )
    if quote is None:
        return None
    videos, balance = quote
    return videos, balance.videos_left, balance.video_quota, renewal_day_label(balance.renews_on)


def recreate_note(tenant_id: UUID, brand_id: UUID, draft_id: UUID) -> str:
    """The line under «Crearla otra vez» (founder, 2026-10-24): «Usa 1 de tus vistas
    previas. Te quedan {p}.» — "" without a quota or a price."""
    service = production_content_service()
    price = service.recreate_price(tenant_id=tenant_id, draft_id=draft_id)
    balance = service.creations_balance(tenant_id=tenant_id, brand_id=brand_id)
    if price is None or balance is None:
        return ""
    return recreate_use_text(
        price.weight, price.videos, balance.previews_left, balance.preview_quota
    )


def recreate_draft(tenant_id: UUID, draft_id: UUID, user_id: UUID) -> str:
    """«Crearla otra vez»: a new piece from an expired one's request (one vista previa
    per video). Raises `NotEnoughCreations` when the month cannot pay it."""
    new_id = production_content_service().recreate(
        tenant_id=tenant_id, draft_id=draft_id, user_id=user_id
    )
    return str(new_id)


def regeneration_creations(
    tenant_id: UUID, brand_id: UUID, draft_id: UUID
) -> tuple[int, int, int, str, int, int, int] | None:
    """What «Pedir otra versión» of a draft uses: (weight, left, quota, renews, previews,
    previews_left, preview_quota) — a video's new version is a new vista previa per
    video, never a video (those are counted at approval) — or None."""
    service = production_content_service()
    price = service.regeneration_price(tenant_id=tenant_id, draft_id=draft_id)
    balance = service.creations_balance(tenant_id=tenant_id, brand_id=brand_id)
    if price is None or balance is None:
        return None
    return (
        price.weight,
        balance.left,
        balance.quota,
        renewal_day_label(balance.renews_on),
        price.videos if balance.preview_quota > 0 else 0,
        balance.previews_left,
        balance.preview_quota,
    )


def finish_gallery(tenant_id: UUID, draft_id: UUID, user_id: UUID) -> DraftVM:
    """«Crear las que faltan» (m-24820842): a failed gallery makes only its missing
    slides. Raises `NothingToFinish`, `InvalidTransition` or `NotEnoughCreations`."""
    detail = production_content_service().finish_gallery(
        tenant_id=tenant_id, draft_id=draft_id, user_id=user_id
    )
    return _detail_to_vm(tenant_id, detail)


def retry_final(tenant_id: UUID, draft_id: UUID) -> DraftVM:
    """Order again the 1080p finals that failed (m-24820142)."""
    detail = production_content_service().retry_final(tenant_id=tenant_id, draft_id=draft_id)
    return dataclasses.replace(
        _detail_to_vm(tenant_id, detail), final_retry=detail.final_retry or ""
    )


#: How long the piece's page watches a 1080p final (m-24820142): until the final is in
#: place, fails, or — a dead process left it — turns retryable (`FINAL_STALE_SECONDS`
#: after its work last started, the one source of truth), plus a margin for the order
#: to be claimed; the last look then shows «Reintentar» without a reload.
FINAL_POLL_WINDOW_SECONDS = FINAL_STALE_SECONDS + 2 * 60
#: An approved Clip with AI children waits for up to `AI_CHILDREN_MAX` finals, made one
#: after another in the worst case, and then its assembly: one window for each.
CLIP_FINAL_POLL_WINDOW_SECONDS = FINAL_POLL_WINDOW_SECONDS * (AI_CHILDREN_MAX + 1)
#: m-25419928: a final being recovered is brought, or given up, within the vendor file's life.
FINAL_RECOVERY_POLL_WINDOW_SECONDS = FILE_LIVES.total_seconds() + FINAL_POLL_WINDOW_SECONDS
#: m-25419940: how often a screen reads while a paid preview is recovered, and the longest
#: it keeps at it; past that it stops and no longer says the video is on its way.
PREVIEW_POLL_SECONDS = 60.0
PREVIEW_POLL_MAX_SECONDS = FINAL_RECOVERY_POLL_WINDOW_SECONDS


def _video_draft_facts(
    params: list[Mapping[str, object] | None], *, approved: bool
) -> tuple[str, str | None, str]:
    """`draft_mode.draft_summary` as the screen may show it: a stored error can carry a text
    of an earlier release (the ones the screen matches on pass unchanged)."""
    state, cost, error = draft_summary(params, approved=approved)
    return state, cost, owner_failure_detail(error, keep_budget=True)


def _recovering(params: Sequence[Mapping[str, object] | None]) -> bool:
    """Whether one of these videos' finals is on its way with no tap to move it."""
    return any((draft_state(p) or {}).get(FINAL_RECOVERING) for p in params)


def _summary_video(params: list[Mapping[str, object] | None], *, approved: bool) -> VideoDraftVM:
    """A piece's own draft videos as one state (`draft_summary`), without any other read."""
    return video_draft_vm(
        *_video_draft_facts(params, approved=approved),
        still_rendering=draft_rendering(params),
        approved=approved,
        recovering=_recovering(params),
    )


def recovering_final_video(
    params: Sequence[Mapping[str, object] | None], *, approved: bool
) -> VideoDraftVM | None:
    """m-25419928: an approved video whose final is on its way with no tap to move it, for
    the panel that reads another state. None for every other state."""
    if not approved or not _recovering(params):
        return None
    video = _summary_video(list(params), approved=True)
    return video if video.recovering else None


def final_video_state(tenant_id: UUID, draft_id: UUID) -> VideoDraftVM | None:
    """The piece's draft videos as the screen shows them — what the final poll reads
    every few seconds: the draft row and its draft videos only, never the whole piece
    (`ContentService.video_drafts_state`). None when the draft is gone."""
    state = production_content_service().video_drafts_state(tenant_id=tenant_id, draft_id=draft_id)
    if state is None:
        return None
    status, params = state
    approved = status == "approved"
    return (
        clip_final_video(tenant_id, draft_id, list(params), approved=approved)
        or closed_final_video(tenant_id, draft_id, list(params), approved=approved)
        or _with_expiry(
            tenant_id,
            _summary_video(list(params), approved=approved),
            list(params),
            approved=approved,
        )
    )


def closed_final_video(
    tenant_id: UUID,
    draft_id: UUID,
    params: Sequence[Mapping[str, object] | None],
    *,
    approved: bool,
) -> VideoDraftVM | None:
    """m-25406905: an approved video whose failed final no retry can make: no «Intentar de
    nuevo», the server's words and «Crear otra publicación». None for every other state,
    without asking the server unless the screen would offer the retry."""
    if not approved:
        return None
    video = _summary_video(list(params), approved=True)
    if not (video.state == VIDEO_FAILED and video.can_retry):
        return None
    words = production_content_service().closed_final(tenant_id=tenant_id, draft_id=draft_id)
    if words is None:
        return None
    if words == CHILD_EXPIRED_UNSETTLED_TEXT:  # the tap still gives seconds back
        return dataclasses.replace(video, note=words, tone="warn", clip_final=True)
    if words == UNCERTAIN_VIDEO_TEXT:  # the team looks at it: no other publication yet
        return dataclasses.replace(
            video, badge="En revisión", note=words, tone="warn", can_retry=False, clip_final=True
        )
    return dataclasses.replace(
        video,
        note=words,
        tone="warn",
        can_retry=False,
        clip_final=True,
        final_expired=True,
        no_final=says_lost(words) or says_closed(words),
    )


def dead_final_video(
    params: Sequence[Mapping[str, object] | None], *, approved: bool
) -> VideoDraftVM | None:
    """m-25406905: an approved video in doubt, cancelled or expired, in the words its own
    page shows, for the panel that reads another state. «Crear otra publicación» for the
    cancelled and the expired (`final_expired`). None for every other state."""
    if not approved:
        return None
    video = _summary_video(list(params), approved=True)
    if video.state == VIDEO_EXPIRED:
        return dataclasses.replace(video, clip_final=True, final_expired=True)
    if video.state != VIDEO_FAILED or video.can_retry:
        return None
    # a cancelled one already comes with `final_expired`, one in doubt without
    return dataclasses.replace(video, clip_final=True)


def clip_final_video(
    tenant_id: UUID,
    draft_id: UUID,
    params: Sequence[Mapping[str, object] | None],
    *,
    approved: bool,
) -> VideoDraftVM | None:
    """The video state of an approved Clip with AI children while its final is not in
    place (`ContentService.clip_final_view`; `draft_summary` does not know that block) —
    or of an approved video by parts while its parts' finals are made. None for every other
    piece and once the final is ready, without a read."""
    if not approved:
        return None
    blocks = [draft_state(p) or {} for p in params]
    if any(b.get("status") == JOIN_FINAL_PENDING for b in blocks):
        return _parts_final_video(tenant_id, draft_id)
    if not any(
        b.get("finish") == FINISH_CLIP_FINAL
        and b.get("status") not in (DRAFT_FINAL_READY, DRAFT_FINAL)
        for b in blocks
    ):
        return None
    view = production_content_service().clip_final_view(tenant_id=tenant_id, clip_id=draft_id)
    video = None if view is None else clip_final_video_vm(view)
    if video is None:
        return None
    if says_closed(view.owner_text):  # m-25434896: closed, it will never come
        video = dataclasses.replace(video, no_final=True)
    try:
        children = _clip_child_params(tenant_id, draft_id)
    except Exception as exc:  # noqa: BLE001 — the server's own state still shows
        logger.warning("clip children not read (%s)", type(exc).__name__)
        return video
    if view.state == "waiting":
        return _waiting_clip_final(tenant_id, video, children)
    # a part that failed does not stop the others: keep watching, as other videos do
    video = dataclasses.replace(video, rendering=draft_rendering(children))
    if view.state != "failed" or not view.failed_children:
        return video
    try:
        numbers = _ai_part_numbers(tenant_id, draft_id, view.failed_children)
    except Exception as exc:  # noqa: BLE001 — an extra line never hides the failure
        logger.warning("failed clip parts not numbered (%s)", type(exc).__name__)
        return video
    # a character scene has no number: naming only the parts would tell half of it
    if len(numbers) != len(view.failed_children):
        return video
    return dataclasses.replace(video, failed_parts=failed_parts_line(numbers))


def _parts_final_video(tenant_id: UUID, parent_id: UUID) -> VideoDraftVM | None:
    """m-25419928: an approved video by parts waiting for its final join, whose own block
    says nothing: its parts' finals do. None when one failed or was never ordered."""
    params = production_content_service().parts_final_params(
        tenant_id=tenant_id, parent_id=parent_id
    )
    if any(child_final_state(p) not in ("kept", "waiting") for p in params):
        return None
    recovering = _recovering([p for p in params if child_final_state(p) == "waiting"])
    video = video_draft_vm(
        VIDEO_RENDERING, None, still_rendering=True, approved=True, recovering=recovering
    )
    return video if recovering else _waiting_clip_final(tenant_id, video, params)


def _waiting_clip_final(
    tenant_id: UUID, video: VideoDraftVM, children: Sequence[Mapping[str, object] | None]
) -> VideoDraftVM:
    """A Clip waiting only for finals left to the night says what any other video says."""
    missing = [p for p in children if child_final_state(p) == "waiting"]
    blocks = [draft_state(p) or {} for p in missing]
    if not blocks:
        return video
    if all(block.get("status") == VIDEO_FINAL_SCHEDULED for block in blocks):
        return video_draft_vm(VIDEO_FINAL_SCHEDULED, None)
    if all(block.get("final_nightly") for block in blocks):
        return _with_expiry(tenant_id, video, missing, approved=True)
    return video


def _unplayed_parts(tenant_id: UUID, clip_id: UUID, brief_id: UUID | None = None) -> Any:
    """m-25389196: the AI parts the Clip keeps but no longer plays (taken out in «Editar
    video»), by the server's one rule; none where the repository cannot tell."""
    repo = _plain_repository()
    unplayed = getattr(repo, "unplayed_parts", None)
    if not callable(unplayed):
        return frozenset()
    try:
        if brief_id is None:
            clip = repo.get_draft(tenant_id=tenant_id, draft_id=clip_id)
            if clip is None:
                return frozenset()
            brief_id = clip.brief_id
        return unplayed(tenant_id=tenant_id, clip_id=clip_id, brief_id=brief_id, version_id=None)
    except Exception as exc:  # noqa: BLE001 — not knowing, every part counts, as the rule says
        logger.warning("the clip's unplayed parts were not read (%s)", type(exc).__name__)
        return frozenset()


def _taken_out(tenant_id: UUID, clip_id: UUID, clip: Any, brief: Any, waiting: bool) -> Any:
    """The AI parts a Clip being made no longer plays. While it waits for a part its owner
    added the server's rule cannot tell (`unplayed_parts_sql`: nothing of a recipe with AI
    blocks still to assemble), so here, for this list only: a made part no stretch plays and
    nobody waits for. Not knowing, it stays; waiting for its first ones, they all do."""
    from qualify_api.creative.clip_ai_parts import (  # noqa: PLC0415
        entry_slots,
        is_added_part_brief,
    )

    if not waiting:
        return _unplayed_parts(tenant_id, clip_id, clip.brief_id)
    made = clip.active_version_id is not None
    if brief is None or not is_added_part_brief(brief, made=made):
        return frozenset()
    store = _plain_parts()
    try:
        rows = store.parts_of(tenant_id=tenant_id, clip_id=clip_id)
        awaited = set(entry_slots(brief, rows, made=made).values())
        keys = [s.key for s in brief.media.segments if s.kind == "video"]
        played = set(store.played(tenant_id=tenant_id, clip_id=clip_id, keys=keys).values())
        return frozenset(
            row.id
            for row in rows
            if row.slot not in awaited
            and row.id not in played
            and not any(f"/generated/{row.id}/" in key for key in keys)
            and store.part_video(tenant_id=tenant_id, part_id=row.id) is not None
        )
    except Exception as exc:  # noqa: BLE001 — not knowing, every part is listed
        logger.warning("the clip's parts taken out were not read (%s)", type(exc).__name__)
        return frozenset()


def _clip_children(tenant_id: UUID, clip_id: UUID, media: Sequence[Any]) -> list[UUID]:
    """The AI parts a Clip plays, and the character scenes its video (`media`) plays."""
    rows = _plain_parts().parts_of(tenant_id=tenant_id, clip_id=clip_id)
    out = _unplayed_parts(tenant_id, clip_id) if rows else frozenset()
    children = [row.id for row in rows if not row.removed and row.id not in out]
    for item in media:
        local = (item.params or {}).get("local")
        if isinstance(local, Mapping):
            children += [
                UUID(str(scene["draft_id"])) for scene in local.get("character_scenes") or ()
            ]
    return children


def _clip_child_params(tenant_id: UUID, clip_id: UUID) -> list[Mapping[str, object] | None]:
    """The draft videos of a Clip's AI children (`video_drafts_state`)."""
    media = _plain_repository().media_for(tenant_id=tenant_id, draft_id=clip_id)
    content = production_content_service()
    found: list[Mapping[str, object] | None] = []
    for child in _clip_children(tenant_id, clip_id, media):
        state = content.video_drafts_state(tenant_id=tenant_id, draft_id=child)
        if state is not None:
            found.extend(state[1])
    return found


def _ai_part_blocks(
    tenant_id: UUID, store: Any, parts: Sequence[UUID], segments: Sequence[Any]
) -> tuple[dict[UUID, Any], dict[UUID, list[int]]]:
    """Each AI part's video and the places of the Clip's blocks that play it."""
    videos: dict[UUID, Any] = {}
    places: dict[UUID, list[int]] = {}
    for part_id in parts:
        video = store.part_video(tenant_id=tenant_id, part_id=part_id)
        videos[part_id] = video
        places[part_id] = [
            at
            for at, s in enumerate(segments)
            if video is not None and s.kind == "video" and s.key == video.object_key
        ]
    return videos, places


def _clip_ai_part_blocks(
    tenant_id: UUID, clip_id: UUID, brief_id: UUID | None = None
) -> tuple[Sequence[Any], dict[UUID, Any], dict[UUID, list[int]]]:
    """A Clip's blocks (its own brief's, or `brief_id`'s), and `_ai_part_blocks` of the
    parts it keeps; empty without them."""
    repo, store = _plain_repository(), _plain_parts()
    rows = store.parts_of(tenant_id=tenant_id, clip_id=clip_id)
    parts = [row.id for row in rows if not row.removed]
    clip = repo.get_draft(tenant_id=tenant_id, draft_id=clip_id) if parts else None
    brief = (
        None
        if clip is None
        else repo.get_brief(tenant_id=tenant_id, brief_id=brief_id or clip.brief_id)
    )
    if brief is None:
        return (), {}, {}
    segments = brief.media.segments
    return segments, *_ai_part_blocks(tenant_id, store, parts, segments)


def _ai_part_numbers(tenant_id: UUID, clip_id: UUID, children: Sequence[UUID]) -> list[int]:
    """The «Parte con IA n» of each of `children` that is an AI part on the Clip's track,
    numbered as `clip_made_parts_read` numbers them. A character scene has none."""
    _segments, _videos, places = _clip_ai_part_blocks(tenant_id, clip_id)
    track = sorted(at for found in places.values() for at in found)
    return [track.index(places[c][0]) + 1 for c in children if places.get(c)]


@dataclasses.dataclass(frozen=True)
class ClipApprovalFacts:
    #: approving it starts the finals of AI parts it plays (character scenes alone do not)
    ai_parts: bool = False
    #: a saved trim leaves some AI part playing less than was made, and it is charged whole
    trimmed: bool = False


def _plays_less(segments: Sequence[Any], video: Any) -> bool:
    """Whether these blocks together cover less of a part's file than was made of it: a
    trim. A block repeated, or the part split in two, covers no less."""
    from qualify_api.creative.clip_ai_parts import part_stretch  # noqa: PLC0415

    meta = video.params.get("part")
    meta = meta if isinstance(meta, Mapping) else {}
    plain = {k: v for k, v in meta.items() if k not in ("trim_start_s", "trim_end_s")}
    seconds = plain.get("seconds")
    whole = part_stretch(
        segments[0],
        dataclasses.replace(video, params={**video.params, "part": plain}),
        float(seconds) if isinstance(seconds, int | float) else None,
    )
    covered, reached = 0.0, 0.0
    for start, end in sorted((s.start_s, s.end_s) for s in segments):
        covered += max(0.0, end - max(start, reached))
        reached = max(reached, end)
    return covered < whole.end_s - whole.start_s - 0.05


def _version_brief_id(tenant_id: UUID, draft_id: UUID, version_id: UUID) -> UUID | None:
    from qualify_api.creative.versions import version_row  # noqa: PLC0415

    with tenant_session(tenant_id) as session:
        return version_row(session, draft_id, version_id).brief_id


def clip_approval_facts(
    tenant_id: UUID, clip_id: UUID, version_id: UUID | None = None
) -> ClipApprovalFacts:
    """What the approval card of a Clip says of its AI children, as it is «Por aprobar»
    or as the previous version `version_id` would be approved. Reads only; the service
    decides again when it is approved."""
    from qualify_api.creative.fsm import APPROVED, GENERATED  # noqa: PLC0415

    repo = _plain_repository()
    clip = repo.get_draft(tenant_id=tenant_id, draft_id=clip_id)
    if clip is None or (version_id is None and clip.status != GENERATED):
        return ClipApprovalFacts()
    brief_id = None if version_id is None else _version_brief_id(tenant_id, clip_id, version_id)
    segments, videos, places = _clip_ai_part_blocks(tenant_id, clip_id, brief_id)
    played = [part_id for part_id, found in places.items() if found]
    # a part approved already is paid: nothing of it is counted now
    unpaid = [
        part_id
        for part_id in played
        if repo.get_draft(tenant_id=tenant_id, draft_id=part_id).status != APPROVED
    ]
    return ClipApprovalFacts(
        ai_parts=any(
            repo.draft_videos_for(tenant_id=tenant_id, draft_id=part_id) for part_id in played
        ),
        trimmed=any(
            _plays_less([segments[at] for at in places[part_id]], videos[part_id])
            for part_id in unpaid
        ),
    )


def _with_expiry(
    tenant_id: UUID,
    video: VideoDraftVM,
    params: list[Mapping[str, object] | None],
    *,
    approved: bool,
) -> VideoDraftVM:
    """A vista previa still waiting for approval says until when (founder, 2026-10-24):
    «Apruébala antes del jueves 30 de octubre para tener el video final.», in the
    business's zone. Nothing once approved, expired, or without a date."""
    if video.state == "rendering" and any(
        (draft_state(param) or {}).get("final_nightly") for param in params
    ):
        from .final_review_vm import FINAL_NIGHT_RUNNING_NOTE, FINAL_SCHEDULED_NOTE
        from .inbox_provider import tenant_zone

        local = datetime.now(UTC).astimezone(tenant_zone(tenant_id))
        return dataclasses.replace(
            video,
            badge="Video final mañana",
            tone="neutral",
            note=(FINAL_NIGHT_RUNNING_NOTE if local.hour < 6 else FINAL_SCHEDULED_NOTE),
        )
    if approved or video.state not in (VIDEO_DRAFT, VIDEO_FAILED):
        return video
    ends = draft_expires_at(params)
    if ends is None:
        return video
    from .inbox_provider import tenant_zone  # noqa: PLC0415 — keeps the import graph flat

    when = datetime.fromtimestamp(ends, tz=UTC).astimezone(tenant_zone(tenant_id))
    return dataclasses.replace(video, expiry_note=draft_expiry_text(when), expires_at=ends)


def reject_draft(
    tenant_id: UUID, draft_id: UUID, user_id: UUID, *, reason: str, regenerate: bool
) -> DraftVM:
    """Reject (optionally re-entering DRAFTING for another generation round)."""
    detail = production_content_service().reject(
        tenant_id=tenant_id,
        draft_id=draft_id,
        reason=reason,
        user_id=user_id,
        regenerate=regenerate,
    )
    return _detail_to_vm(tenant_id, detail)


def seconds_back_on_discard(tenant_id: UUID, draft_id: UUID) -> int:
    """The seconds of video discarding this piece gave back (m-25460119), for the notice;
    0 when none or unreadable: the discard is done either way."""
    from qualify_api.creative.failed_final_discard import discarded_seconds  # noqa: PLC0415

    try:
        return discarded_seconds(tenant_id=tenant_id, draft_id=draft_id).now
    except Exception as exc:  # noqa: BLE001
        logger.warning("discarded seconds not read (%s)", type(exc).__name__)
        return 0


# ---------------------------------------------------------------------------
# The avatar kinds' video engine (/create, § request 2026-10-07; ByteDance 2026-10-16)

# the avatar kinds' engine lives in the backend (`composition.configured_video_engine`,
# m-25121346): the monthly post reads the same one
GENDERS = ("female", "male")


# ---------------------------------------------------------------------------
# The voices of the talking presenter (/create)


def brand_clone_voice(tenant_id: UUID, brand_id: UUID) -> dict[str, str] | None:
    """The brand's own cloned voice (Seed Speech, `voice_lab`) as a voice of the /create
    picker, once ready — None otherwise. Its id is `"brand"`, never the clone's id: the
    producer resolves it server-side (`voice_access`). `own` keeps it listed whatever
    gender the picker shows."""
    from qualify_api.creative.voice_access import BRAND_VOICE
    from qualify_api.creative.voice_clone import VoiceCloneService

    clone = VoiceCloneService().current(tenant_id=tenant_id, brand_id=brand_id)
    if clone is None or not clone.is_ready:
        return None
    return {"id": BRAND_VOICE, "name": f"Tu voz · {clone.name}", "gender": clone.gender, "own": "1"}


def public_voices() -> list[dict[str, str]]:
    """The public Spanish voices the presenter may read with — a closed list, the same
    one the producer accepts (`byteplus_speech.PUBLIC_SPANISH_VOICES`)."""
    from qualify_creative.adapters.byteplus_speech import PUBLIC_SPANISH_VOICES

    return [
        {"id": v["id"], "name": f"{v['name']} · {v['style']}", "gender": v["gender"]}
        for v in PUBLIC_SPANISH_VOICES
    ]


def voice_options(tenant_id: UUID | None, brand_id: UUID | None) -> list[dict[str, str]]:
    """The brand's own voice first (when ready), then the public ones. A clone that
    cannot be read only leaves the list without it."""
    own = None
    if tenant_id is not None and brand_id is not None:
        try:
            own = brand_clone_voice(tenant_id, brand_id)
        except Exception as exc:  # noqa: BLE001 — the public voices still serve
            logger.warning("brand voice clone unreadable: %s", type(exc).__name__)
    return [own, *public_voices()] if own else public_voices()


@dataclasses.dataclass(frozen=True)
class ClipTextLook:
    """ED-13 (m-25029108) B: what the texts of «Arma tu video» are drawn in — the Brand
    Kit's typography (`font_name`, and the `/r2media` path of its uploaded font file, ""
    without one) and its palette (accent, text, surface, in order)."""

    font_name: str = ""
    font_path: str = ""
    palette: tuple[str, ...] = ()


def clip_text_look(tenant_id: UUID, brand_id: UUID) -> ClipTextLook:
    """The brand's typography and colours for the editor's preview. A font file whose
    view cannot be issued (Redis down) leaves the family name alone."""
    from qualify_api.creative.brand_kit_store import FONT  # noqa: PLC0415

    from .r2_media import issue_view_path  # noqa: PLC0415 — the screens' view paths

    kit = BrandKitService().get_kit(tenant_id=tenant_id, brand_id=brand_id)
    # the render's order (`brand_fonts._SLOT_ORDER`, `BrandKit.typeface`): heading, then body
    name = kit.typeface if kit is not None else ""
    palette = tuple(kit.palette_rgb) if kit is not None else ()
    path = ""
    assets = BrandKitStore().list_assets(tenant_id=tenant_id, brand_id=brand_id)
    fonts = {a.slot: a for a in assets if a.kind == FONT}
    font = fonts.get("heading") or fonts.get("body")
    if font is not None:
        try:
            path = issue_view_path(tenant_id, font.object_key, "font", font.content_type or None)
        except Exception as exc:  # noqa: BLE001 — the family name still serves
            logger.warning("brand font view not issued: %s", type(exc).__name__)
    return ClipTextLook(font_name=name, font_path=path, palette=palette)


# -- m-25112921: «+ Avatar» in «Arma tu video» (option B) ---------------------------------
# The contract is `docs/contrato-avatar-primer-crear.md` §1: every read before «Crear» is
# free and has no network; «Crear» with avatars is `create_clip_with_blocks`; the Clip's
# wait in «Por aprobar» is `clip_wait`, with «Intentar de nuevo» / «Quitar avatar».


def clip_avatar_service() -> Any:
    """The server's `ClipAvatarService` over the composed content service (tests replace
    this function with a double: nothing here may reach a paid vendor)."""
    from qualify_api.creative.clip_avatar import ClipAvatarService  # noqa: PLC0415

    return ClipAvatarService(production_content_service())


@dataclasses.dataclass(frozen=True)
class ClipAvatarReads:
    """What the editor knows before «Crear» (`clip_avatar` §1.5): each kind's switch
    (`avatar_kind_enabled`), today's avatars and the cap (`avatar_daily_left`), whether the
    brand's own avatar is ready (`brand_avatar_ready`) and the month's room for avatars
    (`avatar_quota`, None = no monthly limit). `read` False: the counts could not be read
    (the server still checks them at «Crear»)."""

    enabled: dict[str, bool]
    used: int = 0
    cap: int = 0
    brand_ready: bool = False
    quota: Any = None
    read: bool = True
    #: `clip_avatar_vm.Previews`: the month's vistas previas (None = no quota or unread).
    previews: Any = None


def clip_avatar_previews(tenant_id: UUID, brand_id: UUID, *, service: Any = None) -> Any:
    """The month's vistas previas as the avatar screens say them (`create_preview_use`,
    free) — `clip_avatar_vm.Previews`, or None without a quota or when they cannot be read
    (no number is said; the server still checks at the tap)."""
    from .clip_avatar_vm import Previews  # noqa: PLC0415

    try:
        service = service or clip_avatar_service()
        use = service.create_preview_use(tenant_id=tenant_id, brand_id=brand_id, avatars=1)
    except Exception as exc:  # noqa: BLE001
        logger.warning("clip avatar previews unreadable: %s", type(exc).__name__)
        return None
    if use is None:
        return None
    return Previews(
        left=int(use.left),
        quota=int(use.quota),
        unlimited=bool(use.unlimited),
        renews=renewal_day_label(use.renews_on),
    )


def clip_avatar_month(tenant_id: UUID, brand_id: UUID, *, service: Any = None) -> tuple[Any, Any]:
    """(`clip_avatar_previews`, `avatar_quota`) read again with the month's balance; None
    for what cannot be read."""
    try:
        service = service or clip_avatar_service()
        quota = service.avatar_quota(tenant_id=tenant_id, brand_id=brand_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("clip avatar quota unreadable: %s", type(exc).__name__)
        quota = None
    return clip_avatar_previews(tenant_id, brand_id, service=service), quota


def clip_retry_previews(tenant_id: UUID) -> Any:
    """`clip_avatar_previews` for «Por aprobar», which knows only the business."""
    try:
        brand_id = default_brand_id(tenant_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("clip avatar previews without a brand: %s", type(exc).__name__)
        return None
    return None if brand_id is None else clip_avatar_previews(tenant_id, brand_id)


def clip_avatar_kinds() -> dict[str, bool]:
    """Each avatar kind's switch, as the server refuses with it. Free."""
    from qualify_api.creative.clip_avatar import avatar_kind_enabled  # noqa: PLC0415

    from .clip_avatar_vm import KINDS  # noqa: PLC0415

    return {kind: bool(avatar_kind_enabled(kind)) for kind in KINDS}


def clip_avatar_reads(tenant_id: UUID, brand_id: UUID, *, service: Any = None) -> ClipAvatarReads:
    """The free reads before «Crear», all at once. A read that fails only leaves its number
    unknown (`read` False): «+ Avatar» is never stopped by our own failure."""
    enabled = clip_avatar_kinds()
    if not any(enabled.values()):
        return ClipAvatarReads(enabled=enabled)
    service = service or clip_avatar_service()
    try:
        used, cap = service.avatar_daily_left(tenant_id=tenant_id)
        ready = bool(service.brand_avatar_ready(tenant_id=tenant_id, brand_id=brand_id))
        quota = service.avatar_quota(tenant_id=tenant_id, brand_id=brand_id)
    except Exception as exc:  # noqa: BLE001 — the server checks again at «Crear»
        logger.warning("clip avatar reads failed: %s", type(exc).__name__)
        return ClipAvatarReads(enabled=enabled, read=False)
    return ClipAvatarReads(
        enabled=enabled,
        used=int(used),
        cap=int(cap),
        brand_ready=ready,
        quota=quota,
        previews=clip_avatar_previews(tenant_id, brand_id, service=service),
    )


def _business_time(tenant_id: UUID, when: datetime | None) -> datetime | None:
    """`when` in the business's own zone (the planner's), UTC when it cannot be read."""
    if when is None:
        return None
    return in_zone(when, business_zone(tenant_id))


def clip_waits(
    tenant_id: UUID, clip_ids: Sequence[str], *, service: Any = None
) -> dict[str, dict[str, Any]]:
    """«Por aprobar»: each Clip with avatars among `clip_ids` as its card shows it
    (`clip_wait`, free, RLS) — `{clip_id: {"card": …, "blocks": [...]}}`; a Clip with no
    avatar (None) is left out; one that cannot be read now is `{}` (the screen keeps its
    card as it was, and keeps reading)."""
    from .clip_avatar_vm import block_row, wait_card  # noqa: PLC0415

    service = service or clip_avatar_service()
    out: dict[str, dict[str, Any]] = {}
    waits: dict[UUID, Any] = {}
    for raw in clip_ids:
        try:
            clip_id = UUID(str(raw))
        except ValueError:
            continue
        try:
            wait = service.clip_wait(tenant_id=tenant_id, clip_id=clip_id)
        except Exception as exc:  # noqa: BLE001 — one card never breaks the list
            logger.warning("clip wait unreadable: %s", type(exc).__name__)
            out[str(clip_id)] = {}
            continue
        if wait is not None:
            waits[clip_id] = wait
    # one read for the list, and only when a card could say it
    recovering = recovering_previews(
        tenant_id,
        [key for key, wait in waits.items() if getattr(wait, "state", "") == "waiting_blocks"],
    )
    for clip_id, wait in waits.items():
        until = _business_time(tenant_id, getattr(wait, "wait_until", None))
        live = [b for b in wait.blocks if getattr(b, "state", "") != "removed"]
        out[str(clip_id)] = {
            "card": wait_card(wait, wait_until=until, recovering=clip_id in recovering),
            "blocks": [block_row(b, str(clip_id), n) for n, b in enumerate(live, start=1)],
        }
    return out


def recovering_previews(tenant_id: UUID, draft_ids: Sequence[UUID]) -> frozenset[UUID]:
    """m-25419940: which of `draft_ids` recovers a paid video by itself (one read, RLS).
    Never a reason to fail the screen."""
    if not draft_ids:
        return frozenset()
    try:
        with tenant_session(tenant_id) as session:
            return preview_states(session, draft_ids).recovering
    except Exception as exc:  # noqa: BLE001
        logger.warning("preview recovery unreadable: %s", type(exc).__name__)
        return frozenset()


def clip_avatar_day(tenant_id: UUID, *, service: Any = None) -> tuple[int, int] | None:
    """(used, cap) of today's avatars (`avatar_daily_left`, free): «Intentar de nuevo»
    counts as one. None when it cannot be read (the button stays; the server checks)."""
    service = service or clip_avatar_service()
    try:
        used, cap = service.avatar_daily_left(tenant_id=tenant_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("clip avatar day unreadable: %s", type(exc).__name__)
        return None
    return int(used), int(cap)


def clip_queue_on() -> bool:
    """Whether the generation queue is on (`queue_on_or_off`, a free read of the server's
    switch): with it off `retry_block` refuses (`queue_off`), so the button is off."""
    from qualify_api.creative.queue_dispatch import queue_on_or_off  # noqa: PLC0415

    return bool(queue_on_or_off())


def retry_clip_avatar(
    tenant_id: UUID, user_id: UUID, clip_id: UUID, block_id: UUID, *, service: Any = None
) -> UUID:
    """«Intentar de nuevo» (`retry_block`): the same avatar made again as it was. Raises
    `ClipAvatarRefused` (`block_not_failed`, `clip_not_waiting`, `switched_off`,
    `too_long`, `avatar_daily_cap_reached`…) or `NotEnoughCreations` before paying."""
    service = service or clip_avatar_service()
    return service.retry_block(
        tenant_id=tenant_id, user_id=user_id, clip_id=clip_id, block_id=block_id
    )


def remove_clip_avatar(
    tenant_id: UUID, user_id: UUID, clip_id: UUID, block_id: UUID, *, service: Any = None
) -> bool:
    """«Quitar avatar» (`remove_block`): the failed avatar leaves the video, nothing is
    charged; the video is made with the rest. False when it was already out."""
    service = service or clip_avatar_service()
    return bool(
        service.remove_block(
            tenant_id=tenant_id, user_id=user_id, clip_id=clip_id, block_id=block_id
        )
    )


# ---------------------------------------------------------------------------
# m-25205615 (D9, PR 2): the AI parts of a made Clip — what the editor reads of them and
# «Recortar parte» (`ClipAiPartActions.trim_part`, free, 1 of the day's 10 changes)

#: The cap of the day's changes, in the owner's words (the server counts a trim as one of
#: the day's local builds: `local_cap`).
TRIM_CAP_TEXT = (
    "Ya usaste los {cap} cambios de hoy: la parte volvió a como estaba. "
    "Mañana podrás recortar de nuevo."
)
#: A trim that could not be saved for a reason the screen does not know.
TRIM_UNSAVED_TEXT = (
    "No pudimos guardar el recorte: la parte volvió a como estaba. "
    "Vuelve a intentarlo en un momento."
)
#: The same two for several parts saved at once (`trim_clip_ai_parts`): nothing went back on
#: the screen, so they do not say it did.
TRIMS_CAP_TEXT = "Ya usaste los {cap} cambios de hoy. Mañana podrás recortar de nuevo."
TRIMS_UNSAVED_TEXT = "No pudimos guardar el recorte. Vuelve a intentarlo en un momento."
#: Why a trim was not kept, for the screen to act on (`TrimOutcome.code`).
TRIM_CAP = "cap"
TRIM_MOVED = "clip_moved"
#: The Clip is being made, or was approved meanwhile (told apart by `trim_clip_ai_parts`).
TRIM_BUSY = "clip_busy"
TRIM_OTHER = "other"


@dataclasses.dataclass(frozen=True)
class TrimOutcome:
    """What `trim_clip_ai_part` tells the screen: `text` is "" when the trim is saved (or
    was), else the owner's Spanish for why not; `code` is `TRIM_CAP` (today's changes are
    spent), `TRIM_MOVED` (the Clip changed meanwhile: read its parts again) or
    `TRIM_OTHER`."""

    text: str = ""
    code: str = ""


@dataclasses.dataclass(frozen=True)
class ClipAiPartRead:
    """One AI part of a made Clip as the editor reads it: its id, place (`slot`), state
    (a `PartState` value: `creating`, `to_review`, `ready`, `failed`), the seconds the
    file really has (`made_s`, 0 = unknown or not trimmable now) and the stretch it plays
    (`trim_start` / `trim_end`, seconds of its own file). `places`: the blocks of the video
    that play it (indexes of the brief's segments; () = it is not in the video)."""

    part_id: str
    slot: int
    state: str
    made_s: float = 0.0
    trim_start: float = 0.0
    trim_end: float = 0.0
    places: tuple[int, ...] = ()


def clip_ai_part_actions() -> Any:
    """The owner's actions on a Clip's AI parts, over the production content service."""
    from qualify_api.creative.clip_ai_part_actions import ClipAiPartActions  # noqa: PLC0415

    return ClipAiPartActions(production_content_service())


def clip_ai_parts_read(
    tenant_id: UUID, clip_id: UUID, *, approved: bool = False
) -> tuple[ClipAiPartRead, ...]:
    """The AI parts of a made Clip, in their places, for the editor (their state and, once
    made, how long the file is and what is played of it). `()` with `QUALIFY_CLIP_AI_PARTS`
    off, for a Clip of another business (RLS) or one without AI parts. `approved`: the trim
    is also read for an approved Clip (it is saved as a new video). Free."""
    from qualify_api.creative.clip_ai_parts import PostgresAiPartsStore, part_state  # noqa: PLC0415
    from qualify_api.creative.fsm import (  # noqa: PLC0415
        APPROVED,
        GENERATED,
        PUBLISHED,
        REJECTED,
        STAGED,
    )
    from qualify_api.creative.part_extend import extend_offset  # noqa: PLC0415
    from qualify_api.creative.part_join import made_seconds, part_span  # noqa: PLC0415
    from qualify_api.creative.video_pipeline.ai_parts import clip_ai_parts_on  # noqa: PLC0415

    if not clip_ai_parts_on():
        return ()
    # a plain read through the tenant's session: `get_draft` locks the row and may write
    with tenant_session(tenant_id) as session:
        clip = session.get(orm.ContentDraft, clip_id)
        status = None if clip is None else clip.status
        child = clip is None or clip.parent_draft_id is not None
        brief_id = None if clip is None else clip.brief_id
    if child:
        return ()
    segments = _video_segments(tenant_id, brief_id)
    store = PostgresAiPartsStore()
    # the trim is only offered while the Clip waits for its owner's approval, or to be saved
    # as a new video from an approved one
    trimmable = status in (GENERATED, REJECTED) or (
        approved and status in (APPROVED, STAGED, PUBLISHED)
    )
    out: list[ClipAiPartRead] = []
    for row in store.parts_of(tenant_id=tenant_id, clip_id=clip_id):
        state = part_state(row)
        if state == "removed":
            continue
        video = store.part_video(tenant_id=tenant_id, part_id=row.id)
        # matched as `trim_parts` matches them
        places = tuple(
            at
            for at, segment in enumerate(segments)
            if video is not None and segment.kind == "video" and segment.key == video.object_key
        )
        if state != "ready":
            out.append(ClipAiPartRead(str(row.id), row.slot, state, places=places))
            continue
        shown = "to_review" if trimmable else "ready"
        made = None if video is None else made_seconds(video.params)
        if video is None or made is None or not trimmable:
            out.append(ClipAiPartRead(str(row.id), row.slot, shown, places=places))
            continue
        part_meta = video.params.get("part")
        shift = extend_offset(part_meta if isinstance(part_meta, Mapping) else None)
        measured = part_meta.get("made_seconds") if isinstance(part_meta, Mapping) else None
        if shift > 0 and not (isinstance(measured, int | float) and measured > 0):
            made = None  # the file holds the previous part first: only a measure tells the rest
        usable = None if made is None else made - shift
        if usable is None or usable < 1.0:
            out.append(ClipAiPartRead(str(row.id), row.slot, shown, places=places))
            continue
        start, end = part_span(video.params)
        if len(places) == 1:
            # what the video really plays: a new version of a trimmed part keeps the cut
            # in the recipe, not on its new file
            block = segments[places[0]]
            start, end = block.start_s, block.end_s
        low = min(max(start - shift, 0.0), usable)
        high = usable if end is None else min(max(end - shift, low), usable)
        # 6 decimals: the screen offers what is made rounded DOWN, so 3.9996 must stay short
        out.append(
            ClipAiPartRead(
                str(row.id),
                row.slot,
                shown,
                round(usable, 6),
                round(low, 6),
                round(high, 6),
                places,
            )
        )
    return tuple(out)


def _video_segments(tenant_id: UUID, brief_id: UUID | None) -> Sequence[Any]:
    """The blocks of a Clip's video, in order (() when its brief cannot be read: the editor
    reads its parts all the same, the detail then offers none)."""
    from qualify_api.creative.service import PostgresContentRepository  # noqa: PLC0415

    if brief_id is None:
        return ()
    try:
        # the repository's plain read, not the content service's
        brief = PostgresContentRepository().get_brief(tenant_id=tenant_id, brief_id=brief_id)
    except Exception as exc:  # noqa: BLE001 — an extra of the read, never fatal
        logger.warning("brief of a made clip not read (%s)", type(exc).__name__)
        return ()
    return () if brief is None else brief.media.segments


def trim_clip_ai_part(
    tenant_id: UUID, user_id: UUID, clip_id: UUID, part_id: UUID, start_s: float, end_s: float
) -> TrimOutcome:
    """Save the owner's trim of one AI part (`trim_part`): an empty outcome when it is saved
    (or was already), else the owner's Spanish words for why not — the Clip is being made,
    the part is being made or failed, today's changes are spent, the Clip moved meanwhile,
    the rest in the server's own words. Nothing is written on a refusal."""
    return _trim_outcome(
        lambda: clip_ai_part_actions().trim_part(
            tenant_id=tenant_id,
            user_id=user_id,
            clip_id=clip_id,
            part_id=part_id,
            start_s=start_s,
            end_s=end_s,
        ),
        cap_text=TRIM_CAP_TEXT,
        unsaved_text=TRIM_UNSAVED_TEXT,
    )


def trim_clip_ai_parts(
    tenant_id: UUID,
    user_id: UUID,
    clip_id: UUID,
    trims: Sequence[tuple[UUID, float, float]],
) -> TrimOutcome:
    """Save several parts' trims at once (`trim_parts`, m-25367033): all or nothing, ONE new
    version of the video, the same refusals as `trim_clip_ai_part`. `trims`:
    `(part_id, start_s, end_s)`, never empty."""
    return _trim_outcome(
        lambda: clip_ai_part_actions().trim_parts(
            tenant_id=tenant_id, user_id=user_id, clip_id=clip_id, trims=trims
        ),
        cap_text=TRIMS_CAP_TEXT,
        unsaved_text=TRIMS_UNSAVED_TEXT,
        codes=(TRIM_MOVED, TRIM_BUSY),
    )


# m-25367033: the trim of an APPROVED Clip, saved as a new video (`ClipApprovedEdit`)

APPROVED_CAP_TEXT = "Ya usaste los {cap} cambios de hoy. Mañana podrás editar este video."


@dataclasses.dataclass(frozen=True)
class ApprovedSave:
    """What saving a trim of an approved Clip did: `outcome` is the server's (`created`,
    `open_copy`, `unchanged`) with the copy's `draft_id`, or `refused` with the owner's
    words in `text`."""

    outcome: str
    draft_id: str = ""
    text: str = ""


def clip_approved_edit() -> Any:
    from qualify_api.creative.clip_approved_edit import ClipApprovedEdit  # noqa: PLC0415

    return ClipApprovedEdit(production_content_service())


def clip_approved_edit_read(tenant_id: UUID, clip_id: UUID) -> Any:
    """`ApprovedEditView` of a Clip (None for no Clip of this business). Reads only."""
    return clip_approved_edit().approved_edit_view(tenant_id=tenant_id, clip_id=clip_id)


def trim_approved_clip(
    tenant_id: UUID,
    user_id: UUID,
    clip_id: UUID,
    trims: Sequence[tuple[UUID, float, float]],
    attempt_key: UUID,
) -> ApprovedSave:
    """`trim_approved` in the owner's words. An unexpected failure is raised: nobody knows
    whether the copy was made, so the caller repeats it with the same `attempt_key`."""
    from qualify_api.creative.clip_ai_parts import ClipAiPartsRefused  # noqa: PLC0415
    from qualify_api.creative.clip_approved_edit import COPY_FAILED_TEXT  # noqa: PLC0415
    from qualify_api.creative.local_cap import LocalDailyCapReached  # noqa: PLC0415
    from qualify_api.creative.service import UnknownDraft  # noqa: PLC0415

    try:
        done = clip_approved_edit().trim_approved(
            tenant_id=tenant_id,
            user_id=user_id,
            clip_id=clip_id,
            trims=trims,
            attempt_key=attempt_key,
        )
    except LocalDailyCapReached as capped:
        return ApprovedSave("refused", text=APPROVED_CAP_TEXT.format(cap=capped.cap))
    except ClipAiPartsRefused as refused:
        return ApprovedSave("refused", text=refused.owner_message)
    except UnknownDraft:
        return ApprovedSave("refused", text=COPY_FAILED_TEXT)
    return ApprovedSave(done.outcome, str(done.draft_id or ""))


def _trim_outcome(
    call: Callable[[], object],
    *,
    cap_text: str,
    unsaved_text: str,
    codes: tuple[str, ...] = (TRIM_MOVED,),
) -> TrimOutcome:
    """Run a trim of the server and put its refusals in the owner's words."""
    from qualify_api.creative.clip_ai_parts import ClipAiPartsRefused  # noqa: PLC0415
    from qualify_api.creative.local_cap import LocalDailyCapReached  # noqa: PLC0415
    from qualify_api.creative.parts import PartChangeRefused  # noqa: PLC0415
    from qualify_api.creative.service import UnknownDraft  # noqa: PLC0415

    try:
        call()
    except LocalDailyCapReached as exc:
        return TrimOutcome(cap_text.format(cap=exc.cap), TRIM_CAP)
    except ClipAiPartsRefused as exc:
        code = exc.code if exc.code in codes else TRIM_OTHER
        return TrimOutcome(exc.owner_message, code)
    except PartChangeRefused as exc:
        return TrimOutcome(str(exc), TRIM_OTHER)
    except UnknownDraft:
        return TrimOutcome(unsaved_text, TRIM_OTHER)
    return TrimOutcome()


# ---------------------------------------------------------------------------
# m-25026640 (ED-08b, delivery 1): a Clip waiting for its AI parts, on its detail —
# `ClipAiPartActions.parts_view` and the owner's actions on a part that failed


@dataclasses.dataclass(frozen=True)
class ClipWaitPart:
    """One AI part as `parts_view` shows it, plus whether its job is still in line."""

    part_id: str
    slot: int
    mode: str
    state: str  # `creating`, `ready`, `failed`, `removed`
    queued: bool = False
    owner_text: str = ""
    actions: tuple[str, ...] = ()
    notice_text: str = ""
    #: `PartRef.extend_own`: a «Sigue a la anterior» part that continues the owner's own
    #: video, not the AI part before it.
    own_video: bool = False
    #: The ways a failed part could be made instead of its own (`mode_change_problem`);
    #: () with none, or not known.
    open_modes: tuple[str, ...] = ()
    #: m-25419940: its paid video is being recovered by itself
    recovering: bool = False


@dataclasses.dataclass(frozen=True)
class ClipPartsWait:
    """What the detail of a Clip with AI parts reads. `until` is in the business's zone;
    `added`: the Clip waits for a part added to a made video. `previews`: the month's
    vistas previas (left, quota, renews), read only with a part to decide about.
    `avatar_pending`: its parts are made and an avatar of the Clip is not."""

    clip_status: str
    waiting: bool
    parts: tuple[ClipWaitPart, ...]
    until: datetime | None = None
    added: bool = False
    previews: tuple[int, int, str] | None = None
    avatar_pending: bool = False
    #: A made Clip with one of its parts being made again («Rehacer esta parte»).
    redoing: bool = False
    #: m-25419940: an avatar of the Clip failed and waits for the owner (read only while
    #: a part is recovered).
    avatar_failed: bool = False


@dataclasses.dataclass(frozen=True)
class ClipPartFields:
    """What «Cambiar» and «¿Cómo la hacemos?» open with. `photos`: the product photos to
    choose from (key, `/r2media` path or "" for a local upload); `chosen`: the part's own;
    `all_keys`: every photo of its brief; `modes`: `ai_block_vm.mode_options` rows with
    the server's own reason why one is off."""

    description: str
    photos: tuple[tuple[str, str], ...]
    chosen: tuple[str, ...]
    all_keys: tuple[str, ...]
    modes: tuple[dict[str, str], ...]


def clip_parts_wait_read(tenant_id: UUID, clip_id: UUID) -> ClipPartsWait | None:
    """The Clip's AI parts as the screen shows them. None with `QUALIFY_CLIP_AI_PARTS` off,
    for a Clip of another business (RLS) or one without AI parts. Free."""
    from qualify_api.creative.clip_ai_parts import is_added_part_brief  # noqa: PLC0415
    from qualify_api.creative.fsm import DRAFTING  # noqa: PLC0415
    from qualify_api.creative.video_pipeline.ai_parts import clip_ai_parts_on  # noqa: PLC0415

    if not clip_ai_parts_on():
        return None
    repo, store = _plain_repository(), _plain_parts()
    view = clip_ai_part_reader(tenant_id, clip_id, repo, store)
    if view is None:
        return None
    clip = repo.get_draft(tenant_id=tenant_id, draft_id=clip_id)
    brief = None if clip is None else repo.get_brief(tenant_id=tenant_id, brief_id=clip.brief_id)
    if clip is not None:
        # m-25389196: not the parts taken out of it in «Editar video»
        out = _taken_out(tenant_id, clip_id, clip, brief, view.waiting)
        view = dataclasses.replace(view, parts=tuple(p for p in view.parts if p.part_id not in out))
        if not view.parts:
            return None
    rows, briefs = (), {}
    # only a failed part or a «Sigue a la anterior» needs what each part is made from
    asks = any(p.state == "failed" or p.mode == "extend" for p in view.parts)
    if asks and view.waiting and brief is not None:
        rows = store.parts_of(tenant_id=tenant_id, clip_id=clip_id)
        briefs = _part_briefs(tenant_id, clip_id, rows)
    made = clip is not None and clip.active_version_id is not None
    recovering = recovering_previews(
        tenant_id, [p.part_id for p in view.parts if p.state == "creating"]
    )
    parts = []
    for p in view.parts:
        part_brief = briefs.get(p.part_id)
        open_modes: tuple[str, ...] = ()
        if part_brief is not None and p.state == "failed" and "change_mode" in p.actions:
            open_modes = tuple(
                o["mode"]
                for o in _mode_options(brief, made, rows, briefs, p.part_id)
                if not o["chosen"] and not o["reason"]
            )
        parts.append(
            ClipWaitPart(
                str(p.part_id),
                p.slot,
                p.mode,
                p.state,
                queued=p.state == "creating" and draft_queued(tenant_id, p.part_id),
                owner_text=p.owner_text or "",
                actions=p.actions,
                notice_text=p.notice_text or "",
                own_video=part_brief is not None and part_brief.media.part.extend_own is not None,
                open_modes=open_modes,
                recovering=p.part_id in recovering,
            )
        )
    until, added, previews = None, False, None
    if view.needs_attention:
        if clip is not None:
            added = brief is not None and is_added_part_brief(brief, made=made)
            previews = _previews_left(tenant_id, clip.brand_id)
        until = _business_time(tenant_id, view.wait_until)
    # asked only with avatars in the Clip and no part left to make or decide about
    pending = (
        view.waiting
        and brief is not None
        and bool(brief.media.clip_avatar_plan)
        and not any(p.state == "creating" or (p.state == "failed" and p.actions) for p in parts)
        and _avatar_pending(tenant_id, clip_id)
    )
    redoing = (
        not view.waiting
        and view.clip_status == DRAFTING
        and made
        and any(p.state == "creating" for p in parts)
    )
    failed_avatar = (
        bool(recovering)
        and brief is not None
        and bool(brief.media.clip_avatar_plan)
        and _avatar_failed(tenant_id, clip_id)
    )
    return ClipPartsWait(
        view.clip_status,
        view.waiting,
        tuple(parts),
        until,
        added,
        previews,
        pending,
        redoing,
        failed_avatar,
    )


class _ReadOnlyContent:
    """The content service with another repository, for a read."""

    def __init__(self, content: Any, repository: Any) -> None:
        self._content = content
        self.repository = repository

    def __getattr__(self, name: str) -> Any:
        return getattr(self._content, name)


def _plain_repository() -> Any:
    """The content repository whose `get_draft` neither locks the row (`FOR UPDATE`) nor
    writes — what a screen that reads every few seconds needs, as `clip_ai_parts_read`.
    One per read: it asks for each draft and brief once."""
    from qualify_api.creative.service import (  # noqa: PLC0415
        PostgresContentRepository,
        _draft_record,
    )

    class _PlainReads(PostgresContentRepository):
        def __init__(self) -> None:
            super().__init__()
            self._drafts: dict[UUID, Any] = {}
            self._briefs: dict[UUID, Any] = {}

        def get_draft(self, *, tenant_id: UUID, draft_id: UUID) -> Any:
            if draft_id not in self._drafts:
                with tenant_session(tenant_id) as session:
                    row = session.get(orm.ContentDraft, draft_id)
                    self._drafts[draft_id] = None if row is None else _draft_record(row)
            return self._drafts[draft_id]

        def get_brief(self, *, tenant_id: UUID, brief_id: UUID) -> Any:
            if brief_id not in self._briefs:
                self._briefs[brief_id] = super().get_brief(tenant_id=tenant_id, brief_id=brief_id)
            return self._briefs[brief_id]

    return _PlainReads()


def _plain_parts() -> Any:
    """The AI parts' store for one read: it asks for a Clip's parts once."""
    from qualify_api.creative.clip_ai_parts import PostgresAiPartsStore  # noqa: PLC0415

    class _Once(PostgresAiPartsStore):
        def __init__(self) -> None:
            self._rows: dict[UUID, Any] = {}

        def parts_of(self, *, tenant_id: UUID, clip_id: UUID) -> Any:
            if clip_id not in self._rows:
                self._rows[clip_id] = super().parts_of(tenant_id=tenant_id, clip_id=clip_id)
            return self._rows[clip_id]

    return _Once()


def clip_ai_part_reader(tenant_id: UUID, clip_id: UUID, repo: Any, parts: Any) -> Any:
    """`ClipAiPartActions.parts_view` — the server's rules — over reads that do not lock."""
    from qualify_api.creative.clip_ai_part_actions import ClipAiPartActions  # noqa: PLC0415

    content = _ReadOnlyContent(production_content_service(), repo)
    return ClipAiPartActions(content, parts_store=parts).parts_view(
        tenant_id=tenant_id, clip_id=clip_id
    )


def _part_briefs(tenant_id: UUID, clip_id: UUID, rows: Sequence[Any]) -> dict[UUID, Any]:
    """The brief of each part still in the Clip, by its id (one query)."""
    from qualify_api.creative.service import brief_from_row  # noqa: PLC0415

    kept = {row.id for row in rows if not row.removed}
    with tenant_session(tenant_id) as session:
        found = session.execute(
            select(orm.ContentDraft.id, orm.ContentBrief)
            .join(orm.ContentBrief, orm.ContentBrief.id == orm.ContentDraft.brief_id)
            .where(orm.ContentDraft.parent_draft_id == clip_id)
        ).all()
        briefs = {draft_id: brief_from_row(row) for draft_id, row in found if draft_id in kept}
    return {key: brief for key, brief in briefs.items() if brief.media.part is not None}


def _product_keys(media: Any) -> list[str]:
    roles = media.clip_image_roles
    return [
        key
        for at, key in enumerate(media.clip_image_keys)
        if at >= len(roles) or roles[at] == "product"
    ]


def _part_plan(part_brief: Any) -> Any:
    from qualify_creative.schemas import VideoPartPlan  # noqa: PLC0415

    return VideoPartPlan.model_validate(
        part_brief.media.part.model_dump(exclude={"index", "extend_own"})
    )


def _mode_options(
    brief: Any, made: bool, rows: Sequence[Any], briefs: Mapping[UUID, Any], part_id: UUID
) -> list[dict[str, str]]:
    """«¿Cómo la hacemos?» of a part of a waiting Clip: `ai_block_vm.mode_options`' words
    with the server's own reason why a way is off (`mode_change_problem`). [] when the
    part is not in the video."""
    from qualify_api.creative.clip_ai_parts import entry_slots  # noqa: PLC0415

    slots = entry_slots(brief, rows, made=made)
    removed = {r.slot for r in rows if r.removed}
    # every block still in the video, in order: (its place, its part's slot or None)
    blocks = [
        (at, slots.get(s.ai_part_at))
        for at, s in enumerate(brief.media.segments)
        if slots.get(s.ai_part_at) not in removed
    ]
    own = next((r.slot for r in rows if r.id == part_id), None)
    mine = next((n for n, (_, slot) in enumerate(blocks) if slot and slot == own), -1)
    if mine < 0 or part_id not in briefs:
        return []
    before = blocks[mine - 1][1] if mine else None
    record = None if before is None else next((r for r in rows if r.slot == before), None)
    previous = None if record is None or record.id not in briefs else _part_plan(briefs[record.id])
    return _options_with_reasons(brief, blocks[mine][0], briefs[part_id], previous)


def _made_mode_options(
    brief: Any,
    rows: Sequence[Any],
    briefs: Mapping[UUID, Any],
    part_id: UUID,
    played: Mapping[str, UUID],
) -> list[dict[str, str]]:
    """The same for a made Clip, whose blocks are stretches of its parts' files (`played`:
    file → part). «Sigue a la anterior» follows the part with the closest earlier place,
    and only when its block is right before (`ClipAiPartActions._previous_plan`)."""
    owners = [played.get(s.key) for s in brief.media.segments]
    at = next((n for n, owner in enumerate(owners) if owner == part_id), None)
    own = next((r for r in rows if r.id == part_id), None)
    if at is None or own is None or part_id not in briefs:
        return []
    earlier = [r for r in rows if r.slot < own.slot and not r.removed]
    closest = max(earlier, key=lambda r: r.slot) if earlier else None
    previous = None
    if at and closest is not None and owners[at - 1] == closest.id and closest.id in briefs:
        previous = _part_plan(briefs[closest.id])
    return _options_with_reasons(brief, at, briefs[part_id], previous)


def _options_with_reasons(
    brief: Any, at: int, child_brief: Any, previous: Any
) -> list[dict[str, str]]:
    from qualify_api.creative.clip_ai_part_actions import mode_change_problem  # noqa: PLC0415

    from . import ai_block_vm, part_editor_vm  # noqa: PLC0415

    plan = _part_plan(child_brief)
    extend_on = extend_available()
    options = ai_block_vm.mode_options(
        {"plan": plan.model_dump(mode="json")},
        [s.model_dump(mode="json") for s in brief.media.segments],
        [{"plan": p.model_dump(mode="json")} for p in brief.media.ai_parts],
        at,
        extend_on=extend_on,
        has_product=bool(_product_keys(child_brief.media)),
    )
    out: list[dict[str, str]] = []
    for option in options:
        reason = ""
        if not option["chosen"]:
            if option["mode"] == "extend" and not extend_on:
                reason = part_editor_vm.EXTEND_REASON
            else:
                problem = mode_change_problem(plan, option["mode"], previous=previous)
                reason = problem[1] if problem else ""
        out.append({**option, "reason": reason})
    return out


def _avatar_pending(tenant_id: UUID, clip_id: UUID) -> bool:
    """An avatar of the Clip is still being made, or failed (`clip_wait`, free). True when
    it cannot be read: the screen never says everything is made without knowing."""
    try:
        wait = clip_avatar_service().clip_wait(tenant_id=tenant_id, clip_id=clip_id)
    except Exception as exc:  # noqa: BLE001 — the next read asks again
        logger.warning("avatars of a waiting clip not read (%s)", type(exc).__name__)
        return True
    return wait is not None and any(b.state in ("creating", "failed") for b in wait.blocks)


def _avatar_failed(tenant_id: UUID, clip_id: UUID) -> bool:
    """An avatar of the Clip failed (`clip_wait`, free). True when it cannot be read: the
    screen never says nothing is asked of the owner without knowing."""
    try:
        wait = clip_avatar_service().clip_wait(tenant_id=tenant_id, clip_id=clip_id)
    except Exception as exc:  # noqa: BLE001 — the next read asks again
        logger.warning("avatars of a waiting clip not read (%s)", type(exc).__name__)
        return True
    return wait is not None and any(b.state == "failed" for b in wait.blocks)


def _previews_left(tenant_id: UUID, brand_id: UUID) -> tuple[int, int, str] | None:
    """(vistas previas left, the month's quota, the renewal day); None when unknown."""
    try:
        balance = creations_balance(tenant_id, brand_id)
    except Exception as exc:  # noqa: BLE001 — a courtesy line, never the charge
        logger.warning("previews of a waiting clip not read (%s)", type(exc).__name__)
        return None
    return None if balance is None else (balance[5], balance[6], balance[2])


@dataclasses.dataclass(frozen=True)
class ClipMadePart:
    """One AI part of a made Clip that can be made again. `n`: its number on the track;
    `note`: the server's words when its last new version did not come out, or why it
    failed; `trimmed`: it plays less than the whole of its file."""

    part_id: str
    n: int
    actions: tuple[str, ...]
    notice_text: str = ""
    note: str = ""
    trimmed: bool = False


@dataclasses.dataclass(frozen=True)
class ClipMadeParts:
    parts: tuple[ClipMadePart, ...]
    previews: tuple[int, int, str] | None = None


def _trimmed(segments: Sequence[Any], video: Any) -> bool:
    """Whether the Clip plays another stretch of this part's file than it would untrimmed:
    shorter, or longer than the planned seconds. Not a cut of the owner's: a stretch past
    the end of a shorter file, or one a short file forced (m-25400156, `cut_wish`)."""
    from qualify_api.creative.clip_ai_parts import (  # noqa: PLC0415
        _file_seconds,
        part_stretch,
        remembered_cuts,
    )

    if remembered_cuts(video.params, segments) is not None:
        return False
    if len(segments) > 1:
        return True
    meta = video.params.get("part")
    meta = meta if isinstance(meta, Mapping) else {}
    plain = {k: v for k, v in meta.items() if k not in ("trim_start_s", "trim_end_s")}
    seconds = plain.get("seconds")
    played = segments[0]
    whole = part_stretch(
        played,
        dataclasses.replace(video, params={**video.params, "part": plain}),
        float(seconds) if isinstance(seconds, int | float) else None,
    )
    end_s = min(played.end_s, _file_seconds(video))
    length = (whole.end_s - whole.start_s) - (end_s - played.start_s)
    return abs(played.start_s - whole.start_s) > 0.05 or abs(length) > 0.05


def clip_made_parts_read(tenant_id: UUID, clip_id: UUID) -> ClipMadeParts | None:
    """The parts of a made Clip «Por aprobar» that can be made again (`parts_view`'s
    `redo` / `change_mode`). None with `QUALIFY_CLIP_AI_PARTS` off, for another business
    (RLS), a Clip without AI parts or in another state. Free."""
    from qualify_api.creative.fsm import GENERATED  # noqa: PLC0415
    from qualify_api.creative.service import KEPT_PREVIOUS_PREFIX  # noqa: PLC0415
    from qualify_api.creative.video_pipeline.ai_parts import clip_ai_parts_on  # noqa: PLC0415

    if not clip_ai_parts_on():
        return None
    repo, store = _plain_repository(), _plain_parts()
    view = clip_ai_part_reader(tenant_id, clip_id, repo, store)
    if view is None or view.clip_status != GENERATED:
        return None
    offered = [p for p in view.parts if {"redo", "change_mode"} & set(p.actions)]
    clip = repo.get_draft(tenant_id=tenant_id, draft_id=clip_id)
    if not offered or clip is None:
        return None
    segments = _video_segments(tenant_id, clip.brief_id)
    videos, places = _ai_part_blocks(
        tenant_id, store, [p.part_id for p in view.parts if p.state != "removed"], segments
    )
    # numbered as «Recortar partes» numbers them: every block of a part counts
    track = sorted(at for found in places.values() for at in found)
    rows = {row.id: row for row in store.parts_of(tenant_id=tenant_id, clip_id=clip_id)}
    parts = []
    for part in offered:
        found = places.get(part.part_id) or []
        row = rows.get(part.part_id)
        detail = owner_failure_detail(row.failure_detail) if row is not None else ""
        note = detail if detail.startswith(KEPT_PREVIOUS_PREFIX) else (part.owner_text or "")
        parts.append(
            ClipMadePart(
                str(part.part_id),
                track.index(found[0]) + 1 if found else part.slot,
                part.actions,
                notice_text=part.notice_text or "",
                note=note,
                trimmed=bool(found)
                and _trimmed([segments[at] for at in found], videos[part.part_id]),
            )
        )
    parts.sort(key=lambda p: p.n)
    return ClipMadeParts(tuple(parts), _previews_left(tenant_id, clip.brand_id))


@dataclasses.dataclass(frozen=True)
class ClipAddPart:
    """«Agregar parte con IA» on a made Clip «Por aprobar» (m-25142982). `reason`: the
    server's words for why it is off ("" = it says none); `clip_revision`: the version
    `places` were read from; `places`: each block of the video in order, `(kind, n)` with
    the number its name takes; `room`: whole seconds a new part may last (0 = the video is
    full); `photos`: the product photos it may take, `(key, url)`, none on a Clip with
    reference tracks (`on_tracks`); `all_keys` / `roles`: every photo it takes by itself;
    `new_role`: what a photo he adds is."""

    reason: str
    on_tracks: bool
    clip_revision: int
    places: tuple[tuple[str, int], ...]
    room: int
    only_left: str = ""
    photos: tuple[tuple[str, str], ...] = ()
    chosen: tuple[str, ...] = ()
    all_keys: tuple[str, ...] = ()
    roles: tuple[tuple[str, str], ...] = ()
    new_role: str = "product"
    previews: tuple[int, int, str] | None = None


def _block_names(
    tenant_id: UUID, store: Any, clip_id: UUID, segments: Sequence[Any]
) -> tuple[tuple[str, int], ...]:
    """What each block is called: a photo or video by its place among all of them; a part
    with AI by its place among the parts, as `clip_made_parts_read` numbers them; one of
    the Clip's own avatars by its place among the avatars, as the editor's track numbers
    them. The avatars are looked up in one read, and only when a block plays a generated
    file that is no part's."""
    from qualify_api.creative.clip_avatar import (  # noqa: PLC0415
        db_generated_sources,
        is_generated_file,
    )

    rows = store.parts_of(tenant_id=tenant_id, clip_id=clip_id)
    kept = [row.id for row in rows if not row.removed]
    _videos, places = _ai_part_blocks(tenant_id, store, kept, segments)
    parts = sorted(at for found in places.values() for at in found)
    rest = [
        segment.key
        for at, segment in enumerate(segments)
        if at not in parts and segment.kind == "video" and is_generated_file(tenant_id, segment.key)
    ]
    sources = db_generated_sources(tenant_id, rest) if rest else {}
    own = {key for key, made in sources.items() if made.block and made.clip_id == clip_id}
    avatars = [at for at, segment in enumerate(segments) if segment.key in own]
    names = []
    for at, segment in enumerate(segments):
        if at in parts:
            names.append(("ai_part", parts.index(at) + 1))
        elif at in avatars:
            names.append(("avatar", avatars.index(at) + 1))
        else:
            names.append(("photo" if segment.kind == "photo" else "video", at + 1))
    return tuple(names)


def clip_add_part_read(tenant_id: UUID, clip_id: UUID) -> ClipAddPart | None:
    """What «Agregar parte con IA» offers on this Clip: the server's own rule
    (`add_part_offer`) over reads that neither lock nor write. None when it is not offered
    (`QUALIFY_CLIP_AI_PARTS` off reads nothing) or the Clip is not «Por aprobar». Free."""
    from qualify_api.creative.clip_ai_part_actions import ClipAiPartActions  # noqa: PLC0415
    from qualify_api.creative.fsm import GENERATED  # noqa: PLC0415
    from qualify_api.creative.parts import part_images, unroled_image_role  # noqa: PLC0415
    from qualify_api.creative.video_pipeline.ai_parts import clip_ai_parts_on  # noqa: PLC0415

    from . import ai_block_vm  # noqa: PLC0415

    if not clip_ai_parts_on():
        return None
    repo, store = _plain_repository(), _plain_parts()
    content = _ReadOnlyContent(production_content_service(), repo)
    actions = ClipAiPartActions(content, parts_store=store)
    offer = actions.add_part_offer(tenant_id=tenant_id, clip_id=clip_id)
    clip = None if offer is None else repo.get_draft(tenant_id=tenant_id, draft_id=clip_id)
    if offer is None or clip is None or clip.status != GENERATED:
        return None
    brief = repo.get_brief(tenant_id=tenant_id, brief_id=clip.brief_id)
    if brief is None:
        return None
    segments = [s.model_dump(mode="json") for s in brief.media.segments]
    room = ai_block_vm.room_seconds(segments)
    keys: tuple[str, ...] = ()
    roles: tuple[str, ...] = ()
    unroled = unroled_image_role(brief)
    if not offer.on_tracks:
        # what a «Nueva» part takes when none is chosen (`parts._child_brief`)
        keys, roles = part_images(brief.media, "reference", unroled)
    products = _product_keys(brief.media)
    choices = [] if offer.on_tracks else products
    return ClipAddPart(
        reason=offer.reason,
        on_tracks=offer.on_tracks,
        clip_revision=offer.clip_revision,
        places=_block_names(tenant_id, store, clip_id, brief.media.segments),
        room=room,
        only_left=ai_block_vm.only_left_line(segments),
        photos=tuple((key, clip_part_photo_url(tenant_id, key)) for key in choices),
        chosen=tuple(k for k in keys if k in products),
        all_keys=keys,
        roles=tuple(zip(keys, roles, strict=True)),
        new_role=unroled,
        previews=_previews_left(tenant_id, clip.brand_id),
    )


def clip_add_part(
    tenant_id: UUID,
    user_id: UUID,
    clip_id: UUID,
    *,
    description: str,
    seconds: int,
    position: int,
    photo_keys: tuple[str, ...] | None,
    photo_roles: tuple[str, ...],
    request_key: UUID,
    expected_revision: int,
    can_trim: bool,
) -> str:
    """«Agregar parte»: one new «Nueva» part at `position` (from 0, every block counts),
    with a plain cut and the Clip's texts and effects moved by the server. "" when done
    (or already done by this `request_key`), else the Spanish words of why not.
    `expected_revision`: the version `position` was chosen on. `can_trim`: the owner sees
    «Recortar partes», for the words of a video that would pass 60 s."""
    from qualify_api.creative.clip_ai_parts import ClipAiPartsRefused  # noqa: PLC0415
    from qualify_api.creative.creations import NotEnoughCreations  # noqa: PLC0415
    from qualify_api.creative.local_cap import LocalDailyCapReached  # noqa: PLC0415
    from qualify_api.creative.parts import (  # noqa: PLC0415
        PartChangeRefused,
        PartsOverBudget,
        PartsUnavailable,
    )
    from qualify_api.creative.service import UnknownDraft  # noqa: PLC0415
    from qualify_api.creative.video_pipeline.recipe import RecipeRefused  # noqa: PLC0415
    from qualify_creative.schemas import VideoPartPlan  # noqa: PLC0415

    from . import ai_block_vm  # noqa: PLC0415
    from . import clip_parts_wait_vm as vm  # noqa: PLC0415
    from .final_video_card_state import NOT_FOUND_TEXT  # noqa: PLC0415
    from .part_progress_state import NOT_ENOUGH_TEXT  # noqa: PLC0415

    try:
        _, fields = ai_block_vm.new_ai_block(
            0, seconds=seconds, image_keys=photo_keys, description=description
        )
        entry = VideoPartPlan.model_validate({**fields, "clip_image_roles": photo_roles})
        clip_ai_part_actions().add_part(
            tenant_id=tenant_id,
            user_id=user_id,
            clip_id=clip_id,
            entry=entry,
            position=position,
            request_key=request_key,
            expected_revision=expected_revision,
        )
    except ClipAiPartsRefused as exc:
        return exc.owner_message
    except PartChangeRefused as exc:
        return str(exc) or vm.ADD_FAILED_TEXT
    except LocalDailyCapReached as exc:
        return vm.ADD_CAP_TEXT.format(cap=exc.cap)
    except (PartsUnavailable, PartsOverBudget) as exc:
        return exc.text
    except NotEnoughCreations:
        return NOT_ENOUGH_TEXT
    except RecipeRefused as exc:
        if any(p.code == "local_length_out_of_range" for p in exc.problems):
            return vm.ADD_FULL_TRIM_TEXT if can_trim else vm.ADD_FULL_TEXT
        return vm.ADD_FAILED_TEXT
    except UnknownDraft:
        return NOT_FOUND_TEXT
    except Exception as exc:  # noqa: BLE001 — the boundary of the tap
        logger.warning("ai part not added (%s)", type(exc).__name__)
        return vm.ADD_FAILED_TEXT
    return ""


def clip_part_new_failure(tenant_id: UUID, clip_id: UUID) -> str:
    """The server's words for a part that did not come out again in the Clip's LAST new
    version ("" = none, or `QUALIFY_CLIP_AI_PARTS` off): its note is from this time when
    the part's own last version (a failed one is kept too) is newer than the Clip's previous
    one. Not the part's `changed_at`: a 1080p final moves it. Free."""
    from qualify_api.creative.service import KEPT_PREVIOUS_PREFIX  # noqa: PLC0415
    from qualify_api.creative.video_pipeline.ai_parts import clip_ai_parts_on  # noqa: PLC0415

    if not clip_ai_parts_on():
        return ""
    repo = _plain_repository()
    clip = repo.get_draft(tenant_id=tenant_id, draft_id=clip_id)
    if clip is None:
        return ""
    before = [
        v
        for v in repo.versions_for(tenant_id=tenant_id, draft_id=clip_id)
        if v.revision < clip.revision
    ]
    if not before:
        return ""  # a first video: nothing was made again
    since = before[-1].created_at
    for row in _plain_parts().parts_of(tenant_id=tenant_id, clip_id=clip_id):
        detail = owner_failure_detail(row.failure_detail)
        if row.removed or not detail.startswith(KEPT_PREVIOUS_PREFIX):
            continue
        versions = repo.versions_for(tenant_id=tenant_id, draft_id=row.id)
        if versions and versions[-1].created_at > since:
            return detail
    return ""


def clip_part_photo_url(tenant_id: UUID, key: str) -> str:
    """The `/r2media` path of a photo of the business ("" for a local upload)."""
    from .part_review_provider import _view  # noqa: PLC0415

    return _view(tenant_id, key, "image")


def clip_part_fields(tenant_id: UUID, clip_id: UUID, part_id: UUID) -> ClipPartFields | None:
    """What a part's panel opens with, on a waiting or a made Clip; None when it is not a
    part of this Clip."""
    from qualify_api.creative.clip_ai_parts import has_ai_part_blocks  # noqa: PLC0415
    from qualify_api.creative.clip_avatar import is_generated_file  # noqa: PLC0415

    repo = _plain_repository()
    clip = repo.get_draft(tenant_id=tenant_id, draft_id=clip_id)
    if clip is None:
        return None
    brief = repo.get_brief(tenant_id=tenant_id, brief_id=clip.brief_id)
    store = _plain_parts()
    rows = store.parts_of(tenant_id=tenant_id, clip_id=clip_id)
    briefs = _part_briefs(tenant_id, clip_id, rows)
    child_brief = briefs.get(part_id)  # only a part of this Clip still in it
    if brief is None or child_brief is None:
        return None
    media, part = child_brief.media, child_brief.media.part
    chosen = _product_keys(media)
    choices = list(dict.fromkeys([*chosen, *_product_keys(brief.media)]))
    if has_ai_part_blocks(brief):
        modes = _mode_options(brief, clip.active_version_id is not None, rows, briefs, part_id)
    else:
        keys = [
            s.key
            for s in brief.media.segments
            if s.kind == "video" and is_generated_file(tenant_id, s.key)
        ]
        played = store.played(tenant_id=tenant_id, clip_id=clip_id, keys=keys)
        modes = _made_mode_options(brief, rows, briefs, part_id, played)
    return ClipPartFields(
        description=part.description,
        photos=tuple((key, clip_part_photo_url(tenant_id, key)) for key in choices),
        chosen=tuple(chosen),
        all_keys=tuple(media.clip_image_keys),
        modes=tuple(modes),
    )


def clip_part_action(
    tenant_id: UUID,
    user_id: UUID,
    clip_id: UUID,
    part_id: UUID,
    action: str,
    *,
    description: str | None = "",
    photo_keys: tuple[str, ...] | None = None,
    mode: str = "",
) -> str:
    """The owner's tap on a part — failed (`retry`, `change`, `make_new`, `change_mode`,
    `remove`) or of a made Clip (`redo`, `change_mode`; `redo` with neither description
    nor photos is another attempt as it is): "" when done (or already done), else the
    Spanish words of why not. ONE server action per call. Nothing is written on a
    refusal."""
    from qualify_api.creative.clip_ai_parts import ClipAiPartsRefused  # noqa: PLC0415
    from qualify_api.creative.creations import NotEnoughCreations  # noqa: PLC0415
    from qualify_api.creative.fsm import DRAFTING  # noqa: PLC0415
    from qualify_api.creative.local_cap import LocalDailyCapReached  # noqa: PLC0415
    from qualify_api.creative.parts import (  # noqa: PLC0415
        PartChangeRefused,
        PartChanges,
        PartsOverBudget,
        PartsUnavailable,
    )
    from qualify_api.creative.service import UnknownDraft  # noqa: PLC0415
    from qualify_api.creative.video_pipeline.recipe import RecipeRefused  # noqa: PLC0415

    from .clip_parts_wait_vm import (  # noqa: PLC0415
        CHANGE_NOT_APPLIED_TEXT,
        REDO_CAP_TEXT,
        REMOVE_FAILED_TEXT,
        REMOVE_RECIPE_TEXT,
    )
    from .part_progress_state import (  # noqa: PLC0415
        GENERIC_ERROR_TEXT,
        NOT_ENOUGH_TEXT,
        UNKNOWN_PART_TEXT,
    )

    actions = clip_ai_part_actions()
    who = {"tenant_id": tenant_id, "user_id": user_id, "clip_id": clip_id, "part_id": part_id}
    removing = action == "remove"
    generic = REMOVE_FAILED_TEXT if removing else GENERIC_ERROR_TEXT
    changed = action == "redo" and not (description is None and photo_keys is None)
    try:
        if action in ("change", "change_mode") or changed:
            # the server answers a part already being made with no error and no change
            # (a double tap): read just before, so the owner is not told it applied
            now = _plain_repository().get_draft(tenant_id=tenant_id, draft_id=part_id)
            if now is not None and now.status == DRAFTING:
                return CHANGE_NOT_APPLIED_TEXT
        if action == "retry":
            actions.retry_part(**who)
        elif action == "change":
            changes = PartChanges(description=description, photo_keys=photo_keys)
            actions.retry_part(**who, changes=changes)
        elif action == "redo":
            changes = (
                PartChanges(description=description, photo_keys=photo_keys) if changed else None
            )
            actions.redo_part(**who, changes=changes)
        elif action == "make_new":
            actions.make_part_new(**who)
        elif action == "change_mode":
            actions.change_part_mode(**who, mode=mode)
        elif action == "remove":
            actions.remove_part(**who)
        else:
            return generic
    except ClipAiPartsRefused as exc:
        return exc.owner_message
    except PartChangeRefused as exc:
        return str(exc) or generic
    except LocalDailyCapReached as exc:
        # only a made Clip's part counts in today's changes
        return REDO_CAP_TEXT.format(cap=exc.cap)
    except (PartsUnavailable, PartsOverBudget) as exc:
        return exc.text
    except NotEnoughCreations:
        return NOT_ENOUGH_TEXT
    except RecipeRefused:
        return REMOVE_RECIPE_TEXT if removing else generic
    except UnknownDraft:
        return UNKNOWN_PART_TEXT
    except Exception as exc:  # noqa: BLE001 — the boundary of the tap
        logger.warning("ai part action failed (%s)", type(exc).__name__)
        return generic
    return ""
