"""TEMPORARY `PostReader` over the creative module's `content_drafts` (QUA-108).

**This is a seam, not a POST model.** QUA-109 (Deivid) defines the real POST. Until it
lands, the only content in the repo that looks like a POST is a creative draft, so this
adapter lets the Planificador be built and tested now. When QUA-109 ships its reader,
delete this file and swap the one line in `composition.py` that constructs it.

Rules this adapter keeps so it can never become a second POST definition:
- **Read-only.** It never writes to `content_drafts` (or any creative table), never runs
  the creative FSM, and adds no columns anywhere.
- **No invented fields.** What the draft model does not have (reuse type, R2 existence)
  is returned as unknown, not guessed. `category` is the POST's own (0027, QUA-109) —
  never the brief's render format, and never a default.
- **One publishability rule.** Whether a POST can be published — for the calendar card
  and for QUA-111's executor alike — is `publishable.evaluate` over one candidate built
  by `_candidate`; nothing here decides it on its own.
- **Drafts are read directly, not through `ContentService.list_drafts`**, because that
  call runs the draft reaper (a write) as a side effect.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID

from pydantic import ValidationError
from qualify_creative.schemas import CopyPayload
from qualify_shared.db.session import tenant_session
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from qualify_api.creative import fsm as draft_fsm
from qualify_api.creative import models as creative
from qualify_api.creative.data_templates import PRODUCTS_TITLE, menu_notices
from qualify_api.creative.draft_mode import draft_pending, draft_state
from qualify_api.creative.final_review import final_confirmed
from qualify_api.creative.pieces import orm_top_level_piece
from qualify_api.creative.retention import Retention, retention_of
from qualify_api.planner.fsm import EventStatus
from qualify_api.planner.models import CalendarEvent
from qualify_api.planner.post_reader import (
    ApprovalStatus,
    NotPublishable,
    PostCampaign,
    PostOutput,
    PostSummary,
    PublishablePost,
    UnpublishableReason,
)
from qualify_api.planner.publishable import (
    REASON_TEXT,
    MediaCandidate,
    PostCandidate,
    evaluate,
    video_seconds_of,
)
from qualify_api.planner.rules import EXECUTION_WINDOW

# Draft status → approval as the calendar sees it. STAGED/PUBLISHED drafts were approved
# first (creative FSM), so they read as approved.
_APPROVAL_BY_DRAFT_STATUS: dict[str, ApprovalStatus] = {
    draft_fsm.DRAFTING: ApprovalStatus.NOT_READY,
    draft_fsm.FAILED: ApprovalStatus.NOT_READY,
    draft_fsm.GENERATED: ApprovalStatus.PENDING,
    draft_fsm.APPROVED: ApprovalStatus.APPROVED,
    draft_fsm.STAGED: ApprovalStatus.APPROVED,
    draft_fsm.PUBLISHED: ApprovalStatus.APPROVED,
    draft_fsm.REJECTED: ApprovalStatus.REJECTED,
}

_SCHEDULABLE_DRAFT_STATUSES: tuple[str, ...] = tuple(
    status for status, approval in _APPROVAL_BY_DRAFT_STATUS.items() if approval.is_schedulable
)

_EXCERPT_CHARS = 140
_SCHEDULABLE_LIMIT = 100
_GALLERY_LIMIT = 200

# Every object-store key starts with the tenant prefix (`qualify_shared.objects.keys`):
# `t/{tenant_id}/…`. Local upload-store keys (`generated/…`, `uploads/…`) never do.
_OBJECT_STORE_PREFIX = "t/"


def _excerpt(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= _EXCERPT_CHARS else text[: _EXCERPT_CHARS - 1].rstrip() + "…"


def _caption(variant: creative.CopyVariant | None) -> str:
    if variant is None:
        return ""
    payload = variant.edited_copy or variant.copy or {}
    caption = payload.get("caption") if isinstance(payload, dict) else None
    return caption if isinstance(caption, str) else ""


def _approved_caption(
    draft: creative.ContentDraft, variant: creative.CopyVariant | None
) -> str | None:
    """The organic caption of the variant the human approved (`selected_variant_id`),
    through `CopyPayload.rendered_caption` — the one concatenation the creative module
    defines for the publisher. `variant` is the row `selected_variant_id` names, if it was
    read; None when there is no readable selected variant."""
    if variant is None or variant.draft_id != draft.id:
        return None
    try:
        return CopyPayload.model_validate(variant.edited_copy or variant.copy).rendered_caption()
    except ValidationError:
        return None


def data_template_of(images: Sequence[creative.ImageAsset]) -> str:
    """The data template the file says it was drawn from (ADR 52), "" for any other piece."""
    for image in images:
        recorded = (image.params or {}).get("data_template")
        if recorded:
            template = str(recorded.get("template", ""))
            # «Nuestros productos» is the menu of a business that does not sell food
            if template == "menu" and recorded.get("title") == PRODUCTS_TITLE:
                return "products"
            return template
    return ""


def _candidate(
    tenant_id: UUID,
    draft: creative.ContentDraft,
    images: Sequence[creative.ImageAsset],
    approved: creative.CopyVariant | None,
    output_port: str | None = None,
    destination: str | None = None,
) -> PostCandidate:
    """The whole POST, or — with `output_port` (MP-11) — the candidate for ONE of its
    template outputs. All assets are handed over either way; `evaluate` keeps the port's
    own and re-numbers them, so the filter lives in the one rule, not here."""
    return PostCandidate(
        tenant_id=tenant_id,
        post_id=draft.id,
        brand_id=draft.brand_id,
        approval=_APPROVAL_BY_DRAFT_STATUS.get(draft.status, ApprovalStatus.NOT_READY),
        revision=draft.revision,
        approved_revision=draft.approved_revision,
        category=draft.category,
        caption=_approved_caption(draft, approved),
        media=tuple(
            MediaCandidate(
                object_key=image.object_key,
                content_type=image.content_type,
                media_type=image.media_type,
                position=image.position,
                output_port=image.output_port,
                width=image.width,
                height=image.height,
                draft_pending=draft_pending(image.params),
                final_unconfirmed=(
                    (draft_state(image.params) or {}).get("status") in {"final_ready", "final"}
                    and not final_confirmed(
                        image.params, object_key=image.object_key, revision=draft.revision
                    )
                ),
            )
            for image in images
        ),
        requires_ai_disclosure=draft.requires_ai_disclosure,
        provenance=(
            ("pipeline_version", draft.pipeline_version),
            ("selected_variant_id", str(draft.selected_variant_id)),
        ),
        output_port=output_port,
        destination=destination,
        media_purged=draft.media_purged_at is not None,
    )


_PUBLISHER_TYPE = {"image": "IMAGE", "video": "VIDEO"}


def media_shape(
    images: Sequence[creative.ImageAsset],
) -> tuple[tuple[str, ...], tuple[int, int] | None]:
    """QUA-118 v2: the media as the publisher names it (IMAGE / VIDEO, position order)
    and the first image's (width, height) when recorded — what
    `publishable.destination_options` needs to say where the content may go."""
    ordered = sorted(images, key=lambda image: image.position)
    types = tuple(_PUBLISHER_TYPE.get(image.media_type, image.media_type) for image in ordered)
    first_image = next((image for image in ordered if image.media_type == "image"), None)
    size = (
        (first_image.width, first_image.height)
        if first_image is not None and first_image.width and first_image.height
        else None
    )
    return types, size


def first_video_seconds(images: Sequence[creative.ImageAsset]) -> float | None:
    """m-25026481: the first video's stored length (`params.duration_seconds`, position
    order) — what `publishable.destination_options(video_seconds=...)` reads to warn a
    Historia that is really too long. Written for own uploads (`creative.own_media`) and by
    the generators/renderers that record the length of what they made; None when the first
    video has none, or when it is not a positive finite number. A draft preview's length
    (`params.draft.duration_seconds`) is deliberately not read: a draft is not published."""
    ordered = sorted(images, key=lambda image: image.position)
    first_video = next((image for image in ordered if image.media_type == "video"), None)
    if first_video is None or not isinstance(first_video.params, dict):
        return None
    return video_seconds_of(first_video.params.get("duration_seconds"))


def output_ports_of(images: Sequence[creative.ImageAsset]) -> tuple[str, ...]:
    """The POST's template ports, distinct, in `position` order (`reel`, `feed`, `story`
    for a `promo_producto` run). Empty for a POST rendered before the template engine —
    such a POST is planned whole."""
    ordered = sorted(images, key=lambda image: image.position)
    return tuple(dict.fromkeys(image.output_port for image in ordered if image.output_port))


def _outputs(
    tenant_id: UUID,
    draft: creative.ContentDraft,
    images: Sequence[creative.ImageAsset],
    approved: creative.CopyVariant | None,
) -> tuple[PostOutput, ...]:
    outputs: list[PostOutput] = []
    for port in output_ports_of(images):
        first = min(
            (image for image in images if image.output_port == port),
            key=lambda image: image.position,
        )
        verdict = evaluate(_candidate(tenant_id, draft, images, approved, output_port=port))
        publishable = isinstance(verdict, PublishablePost)
        schedulable = verdict
        if not publishable and verdict.reason in {
            UnpublishableReason.MEDIA_DRAFT_PENDING,
            UnpublishableReason.MEDIA_FINAL_UNCONFIRMED,
        }:
            schedulable = evaluate(
                _candidate(tenant_id, draft, images, approved, output_port=port),
                for_scheduling=True,
            )
        port_images = [image for image in images if image.output_port == port]
        types, size = media_shape(port_images)
        outputs.append(
            PostOutput(
                port=port,
                media_type=first.media_type,
                media_product_type=(
                    schedulable.media_product_type
                    if isinstance(schedulable, PublishablePost)
                    else None
                ),
                is_publishable=publishable,
                unpublishable_reason="" if publishable else REASON_TEXT[verdict.reason],
                media_types=types,
                image_size=size,
                video_seconds=first_video_seconds(port_images),
                can_schedule_pending_final=isinstance(schedulable, PublishablePost),
            )
        )
    return tuple(outputs)


class _AssetView(Protocol):
    media_type: str
    media_url: str
    object_key: str | None
    media_expires_at: datetime | None
    params: dict | None
    position: int


def thumbnail_source(
    *, preview_key: str | None, assets: Sequence[_AssetView], now: datetime
) -> str | None:
    """What the calendar card can show in an `<img>`: an `http(s)` URL, a key of the
    local upload store, or an R2 key (`t/{tenant}/…` — where a generated piece lives
    since 2026-10-06; the app turns it into a short-lived `/r2media/<token>` path,
    `planner_provider._thumbnail_url`). The POST's own `preview_key` (0027) comes first —
    a video's poster or the first image — then the first asset.

    Never a video file (an `<img>` cannot show one; a video without a poster gets the
    placeholder), never a provider URL that already expired. `None` → the placeholder.
    """
    ordered = sorted(assets, key=lambda asset: asset.position)
    video_files = {
        key
        for asset in ordered
        if asset.media_type == "video"
        for key in (asset.object_key, asset.media_url)
        if key
    }
    expired = {
        asset.media_url
        for asset in ordered
        if asset.media_expires_at is not None and asset.media_expires_at < now
    }
    candidates: list[str | None] = [preview_key]
    if ordered:
        first = ordered[0]
        if first.media_type == "video":
            poster = (first.params or {}).get("thumbnail_key")
            candidates.append(str(poster) if poster else None)
        else:
            candidates.append(first.media_url)
    for candidate in candidates:
        if candidate and candidate not in video_files and candidate not in expired:
            return candidate
    return None


def _history(
    session: Session, post_ids: Sequence[UUID], *, now: datetime
) -> dict[UUID, tuple[int, bool, int]]:
    """Per POST, how many of its events were published and whether one is live — one
    aggregate over `calendar_events` for the whole batch (QUA-118 D2). Read-only, under
    the same RLS session as the drafts.

    "Live" = still going to be published: `publishing`, or `scheduled` and not yet past
    its execution window (`rules.EXECUTION_WINDOW`, QUA-115). A `scheduled` event the
    calendar already shows as «Vencido» is not live — the gallery's «En calendario» badge
    must agree with the calendar's word. A published event is history (`times_published`).
    The third value counts every event of the POST (QUA-143: the publications a campaign
    change reaches).
    """
    if not post_ids:
        return {}
    live = (CalendarEvent.status == EventStatus.PUBLISHING.value) | (
        (CalendarEvent.status == EventStatus.SCHEDULED.value)
        & (CalendarEvent.scheduled_at > now - EXECUTION_WINDOW)
    )
    rows = session.execute(
        select(
            CalendarEvent.post_id,
            func.count().filter(CalendarEvent.status == EventStatus.PUBLISHED.value),
            func.count().filter(live),
            func.count(),
        )
        .where(CalendarEvent.post_id.in_(list(post_ids)))
        .group_by(CalendarEvent.post_id)
    ).all()
    return {
        post_id: (int(published), int(live) > 0, int(total))
        for post_id, published, live, total in rows
    }


def _campaigns(
    session: Session, drafts: Sequence[creative.ContentDraft]
) -> dict[UUID, PostCampaign]:
    """The campaigns of a batch of POSTs (QUA-143), one query, under the same RLS
    session. Read-only: the campaign is shown, never written, from here."""
    ids = {draft.campaign_id for draft in drafts if draft.campaign_id is not None}
    if not ids:
        return {}
    rows = session.scalars(select(creative.Campaign).where(creative.Campaign.id.in_(ids))).all()
    return {row.id: PostCampaign(id=row.id, name=row.name, color=row.color) for row in rows}


def _images_by_draft(
    session: Session, draft_ids: Sequence[UUID]
) -> dict[UUID, list[creative.ImageAsset]]:
    """The visible images of each draft, in creation order (the card's thumbnail is the
    first); `evaluate` orders the publishable media by `position` itself. `position` breaks
    the tie of rows made in one transaction, so a batch and a single read agree."""
    from qualify_api.creative.versions import visible_version

    images: dict[UUID, list[creative.ImageAsset]] = {}
    for image in session.scalars(
        select(creative.ImageAsset)
        .where(creative.ImageAsset.draft_id.in_(draft_ids), visible_version(creative.ImageAsset))
        .order_by(creative.ImageAsset.created_at, creative.ImageAsset.position)
    ):
        images.setdefault(image.draft_id, []).append(image)
    return images


def _images(session: Session, draft_id: UUID) -> list[creative.ImageAsset]:
    return _images_by_draft(session, [draft_id]).get(draft_id, [])


@dataclass(frozen=True)
class _Loaded:
    """The rows a batch of summaries is built from, each dict keyed by draft id."""

    briefs: dict[UUID, creative.ContentBrief]
    #: The variant the card shows: the selected one, else the first visible one.
    shown: dict[UUID, creative.CopyVariant]
    #: The row `selected_variant_id` names, when there is one.
    approved: dict[UUID, creative.CopyVariant]
    images: dict[UUID, list[creative.ImageAsset]]


def _load(session: Session, drafts: Sequence[creative.ContentDraft]) -> _Loaded:
    """Everything `_summarize` reads per piece, in a fixed number of queries."""
    from qualify_api.creative.versions import visible_version

    if not drafts:
        return _Loaded({}, {}, {}, {})
    briefs = {
        brief.id: brief
        for brief in session.scalars(
            select(creative.ContentBrief).where(
                creative.ContentBrief.id.in_({draft.brief_id for draft in drafts})
            )
        )
    }
    selected_ids = {d.selected_variant_id for d in drafts if d.selected_variant_id is not None}
    selected: dict[UUID, creative.CopyVariant] = {}
    if selected_ids:
        selected = {
            variant.id: variant
            for variant in session.scalars(
                select(creative.CopyVariant).where(creative.CopyVariant.id.in_(selected_ids))
            )
        }
    approved = {
        draft.id: selected[draft.selected_variant_id]
        for draft in drafts
        if draft.selected_variant_id in selected
    }
    shown = dict(approved)
    # Not approved yet: show the first variant of the selected version, one row per draft.
    unselected = [draft.id for draft in drafts if draft.id not in shown]
    if unselected:
        for variant in session.scalars(
            select(creative.CopyVariant)
            .where(
                creative.CopyVariant.draft_id.in_(unselected),
                visible_version(creative.CopyVariant),
            )
            .ext(distinct_on(creative.CopyVariant.draft_id))
            .order_by(creative.CopyVariant.draft_id, creative.CopyVariant.ordinal)
        ):
            shown[variant.draft_id] = variant
    return _Loaded(
        briefs={d.id: briefs[d.brief_id] for d in drafts if d.brief_id in briefs},
        shown=shown,
        approved=approved,
        images=_images_by_draft(session, [draft.id for draft in drafts]),
    )


def _style_notes(
    draft: creative.ContentDraft,
    images: list[creative.ImageAsset],
    variant: creative.CopyVariant | None = None,
    published: bool = False,
) -> tuple[str, ...]:
    """What the owner must know of the picture before approving it (m-25192166): made without
    the brand's style, the previous one because the new version did not come out, or without
    the product's warning or something that they typed. Each in its own box, in this order."""
    from qualify_api.creative.image_pipeline.style_notices import (
        caption_texts,
        free_design_notes,
        free_design_notice,
        left_out_notices,
        style_notice,
    )
    from qualify_api.creative.media import owner_failure_detail
    from qualify_api.creative.service import KEPT_PREVIOUS_PREFIX

    caption = caption_texts(variant and (variant.edited_copy or variant.copy))
    notice = style_notice(images, caption) or free_design_notice(images)
    kept = owner_failure_detail(draft.failure_detail)
    said = (
        notice[1] if notice else "",
        kept if kept.startswith(KEPT_PREVIOUS_PREFIX) else "",
    )
    left = ()
    if not (published or draft.status == draft_fsm.PUBLISHED):
        left = (
            *(free_design_notes(images) if draft.status == draft_fsm.GENERATED else ()),
            *menu_notices(images),
            *left_out_notices(images, caption),
        )
    return (*filter(None, said), *left)


class DraftPostReader:
    """`PostReader` backed by `content_drafts` + `content_briefs` + `copy_variants` +
    `image_assets`, all through `tenant_session` (RLS-scoped)."""

    def __init__(
        self,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        verify_digest: Callable[[UUID, str], str] | None = None,
    ) -> None:
        self._clock = clock
        self._verify_digest = verify_digest

    def get(self, *, tenant_id: UUID, post_id: UUID) -> PostSummary | None:
        return self.get_many(tenant_id=tenant_id, post_ids=[post_id]).get(post_id)

    def get_many(self, *, tenant_id: UUID, post_ids: Iterable[UUID]) -> dict[UUID, PostSummary]:
        ids = list(dict.fromkeys(post_ids))
        if not ids:
            return {}
        with tenant_session(tenant_id) as session:
            drafts = session.scalars(
                select(creative.ContentDraft).where(
                    creative.ContentDraft.id.in_(ids),
                    # VE-08: a part of a video by parts is never a POST of its own
                    orm_top_level_piece(creative.ContentDraft),
                )
            ).all()
            summaries = self._summarize_all(session, tenant_id, drafts)
            return {summary.post_id: summary for summary in summaries}

    def list_schedulable(self, *, tenant_id: UUID, brand_id: UUID) -> list[PostSummary]:
        with tenant_session(tenant_id) as session:
            drafts = session.scalars(
                select(creative.ContentDraft)
                .where(
                    creative.ContentDraft.brand_id == brand_id,
                    creative.ContentDraft.status.in_(_SCHEDULABLE_DRAFT_STATUSES),
                    orm_top_level_piece(creative.ContentDraft),  # VE-08
                )
                .order_by(creative.ContentDraft.created_at.desc())
                .limit(_SCHEDULABLE_LIMIT)
            ).all()
            return self._summarize_all(session, tenant_id, drafts)

    def list_for_brand(self, *, tenant_id: UUID, brand_id: UUID) -> list[PostSummary]:
        with tenant_session(tenant_id) as session:
            drafts = session.scalars(
                select(creative.ContentDraft)
                .where(
                    creative.ContentDraft.brand_id == brand_id,
                    orm_top_level_piece(creative.ContentDraft),  # VE-08
                )
                .order_by(creative.ContentDraft.created_at.desc())
                .limit(_GALLERY_LIMIT)
            ).all()
            return self._summarize_all(session, tenant_id, drafts)

    def get_publishable(
        self,
        *,
        tenant_id: UUID,
        post_id: UUID,
        output_port: str | None = None,
        destination: str | None = None,
    ) -> PublishablePost | NotPublishable:
        with tenant_session(tenant_id) as session:
            draft = session.get(creative.ContentDraft, post_id)
            if draft is None or draft.parent_draft_id is not None:
                # VE-08: a part goes out only inside its joined video, never alone
                return NotPublishable(
                    post_id=post_id,
                    reason=UnpublishableReason.POST_NOT_FOUND,
                    output_port=output_port,
                )
            images = _images(session, draft.id)
            approved = (
                session.get(creative.CopyVariant, draft.selected_variant_id)
                if draft.selected_variant_id is not None
                else None
            )
            verdict = evaluate(
                _candidate(tenant_id, draft, images, approved, output_port, destination)
            )
            digests = {
                image.object_key: (draft_state(image.params) or {}).get("confirmed_sha256")
                for image in images
                if draft_state(image.params) is not None
            }
        if isinstance(verdict, PublishablePost) and self._verify_digest is not None:
            for item in verdict.media:
                expected = digests.get(item.object_key)
                if expected is not None:
                    try:
                        current = self._verify_digest(tenant_id, item.object_key)
                    except Exception:
                        current = None  # Missing object or storage outage: never publish.
                    if current != expected:
                        return NotPublishable(
                            post_id=post_id,
                            reason=UnpublishableReason.MEDIA_FINAL_UNCONFIRMED,
                            output_port=output_port,
                        )
        return verdict

    def _summarize_all(
        self, session: Session, tenant_id: UUID, drafts: Sequence[creative.ContentDraft]
    ) -> list[PostSummary]:
        ids = [draft.id for draft in drafts]
        history = _history(session, ids, now=self._clock())
        campaigns = _campaigns(session, drafts)
        retention = retention_of(session, tenant_id, ids, self._clock())
        loaded = _load(session, drafts)
        return [
            self._summarize(tenant_id, draft, loaded, history.get(draft.id), campaigns, retention)
            for draft in drafts
        ]

    def _summarize(
        self,
        tenant_id: UUID,
        draft: creative.ContentDraft,
        loaded: _Loaded,
        history: tuple[int, bool, int] | None = None,
        campaigns: dict[UUID, PostCampaign] | None = None,
        retention: dict[UUID, Retention] | None = None,
    ) -> PostSummary:
        times_published, has_live_event, event_count = history or (0, False, 0)
        kept = (retention or {}).get(draft.id)
        brief = loaded.briefs.get(draft.id)
        variant = loaded.shown.get(draft.id)
        approved = loaded.approved.get(draft.id)
        from qualify_api.creative.image_pipeline.text_edit import cover_seen

        images = loaded.images.get(draft.id, [])
        # m-25384385: the card paints the very row its value is computed from — the draft's
        # own `preview_key` was read earlier and may be of a picture already replaced
        seen, still = cover_seen(images)
        purged = draft.media_purged_at is not None
        # m-24828907: a purged piece's keys point at nothing — no thumbnail, no video URL.
        thumbnail = (
            None
            if purged
            else thumbnail_source(
                preview_key=draft.preview_key if still is None else None,
                assets=images if still is None else [still],
                now=self._clock(),
            )
        )

        outputs = _outputs(tenant_id, draft, images, approved)
        if outputs:
            # MP-11: a POST with template outputs is published one output at a time, so
            # "publishable" means at least one output is; the whole-POST verdict would
            # refuse the package (`reel` + video + two images is no single shape).
            publishable = any(output.is_publishable for output in outputs)
            media_product_type = None
            reason = "" if publishable else outputs[0].unpublishable_reason
        else:
            verdict = evaluate(_candidate(tenant_id, draft, images, approved))
            publishable = isinstance(verdict, PublishablePost)
            schedule_verdict = verdict
            if not publishable and verdict.reason in {
                UnpublishableReason.MEDIA_DRAFT_PENDING,
                UnpublishableReason.MEDIA_FINAL_UNCONFIRMED,
            }:
                schedule_verdict = evaluate(
                    _candidate(tenant_id, draft, images, approved), for_scheduling=True
                )
            media_product_type = (
                schedule_verdict.media_product_type
                if isinstance(schedule_verdict, PublishablePost)
                else None
            )
            reason = "" if publishable else REASON_TEXT[verdict.reason]
        first = min(images, key=lambda image: image.position) if images else None
        video_object_key = (
            first.object_key
            if not purged
            and first is not None
            and first.media_type == "video"
            and first.object_key
            and first.object_key.startswith(_OBJECT_STORE_PREFIX + f"{tenant_id}/")
            else None
        )
        title = (brief.topic if brief is not None else "") or _excerpt(_caption(variant))[:60]
        types, size = media_shape(images)
        return PostSummary(
            post_id=draft.id,
            brand_id=draft.brand_id,
            title=title or "(sin tema)",
            approval=_APPROVAL_BY_DRAFT_STATUS.get(draft.status, ApprovalStatus.NOT_READY),
            approved_at=draft.approved_at.isoformat() if draft.approved_at else None,
            category=draft.category,
            media_product_type=media_product_type,
            content_type=brief.content_type if brief is not None else None,
            data_template=data_template_of(images),
            content_kind=brief.kind if brief is not None else "",
            reuse_type=draft.reuse_type,  # `ReuseType` (0027, QUA-109); None until set
            lifecycle_status=draft.status,
            failure_reason=(draft.failure_reason or "") if draft.status == draft_fsm.FAILED else "",
            failed_at=(draft.updated_at.isoformat() if draft.status == draft_fsm.FAILED else None),
            thumbnail_url=thumbnail,
            video_object_key=video_object_key,
            caption_excerpt=_excerpt(_caption(variant)),
            asset_count=len(images),
            asset_types=tuple("IMAGE" for _ in images),
            is_publishable=publishable,
            can_schedule_pending_final=(
                any(output.can_schedule_pending_final for output in outputs)
                if outputs
                else isinstance(schedule_verdict, PublishablePost)
            ),
            unpublishable_reason=reason,
            detail_href=f"/drafts/{draft.id}",
            outputs=outputs,
            times_published=times_published,
            has_live_event=has_live_event,
            campaign=(campaigns or {}).get(draft.campaign_id) if draft.campaign_id else None,
            event_count=event_count,
            media_types=types,
            image_size=size,
            video_seconds=first_video_seconds(images),
            retention_state=kept.state.value if kept is not None else "",
            purge_deadline=kept.deadline.isoformat() if kept and kept.deadline else None,
            purge_days_left=kept.days_left(self._clock()) if kept is not None else None,
            images_seen=seen,
            style_notes=_style_notes(draft, images, variant, published=times_published > 0),
        )
