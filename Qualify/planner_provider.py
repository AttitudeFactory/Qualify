"""The seam between the Planificador screen and `qualify_api.planner` (QUA-108).

Same split as `publishing_provider.py`: plain synchronous functions over ids that the
state runs off the event loop (`asyncio.to_thread`). It reuses, unchanged:
- `connections_provider.connections_for` for the tenant's accounts;
- `creative_provider.default_brand_id` for the tenant's brand (1 tenant = 1 brand);
- `connections_provider.acting_user_id` for `created_by` (AuthState holds no user id).

It never publishes: the planner service it calls has no publish path.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, time
from uuid import UUID
from zoneinfo import ZoneInfo

from qualify_api.ads.unpublished_repository import story_ads
from qualify_api.auth import NotAMember
from qualify_api.creative.failed_final_discard import failed_final_discardable, made_of_parts
from qualify_api.creative.fsm import InvalidTransition as CreativeInvalidTransition
from qualify_api.creative.image_pipeline.style_notices import (
    FREE_NOTE_ON_THE_PLAN,
    before_the_review,
)
from qualify_api.creative.image_pipeline.text_edit import ApprovalUnseen
from qualify_api.creative.own_upload import OwnUpload, UploadedPiece, record_planner_upload
from qualify_api.creative.service import ApprovalBlocked
from qualify_api.planner.composition import (
    production_planner_service,
    production_post_reader,
    tenant_timezone,
)
from qualify_api.planner.embedded import calendar_worker
from qualify_api.planner.gallery import gallery_state
from qualify_api.planner.heartbeat import production_heartbeat_store, worker_covers
from qualify_api.planner.monthly_post import occasions_of
from qualify_api.planner.post_reader import PostSummary, UnpublishableReason
from qualify_api.planner.publishable import (
    REASON_TEXT,
    SCHEDULABLE_PLATFORMS,
    destination_for_product_type,
)
from qualify_api.planner.repository import EventRecord
from qualify_api.planner.service import (
    DuplicateEvent,
    EventConflict,
    EventNotModifiable,
    InactiveConnection,
    IncompatibleConnection,
    InvalidSchedule,
    InvalidSeries,
    InvalidTag,
    OutputRequired,
    PlannedEvent,
    PlannerError,
    PostNotRejected,
    PostNotSchedulable,
    UnknownEvent,
    UnknownGoal,
    UnknownOutput,
    UnknownPost,
    UnknownTag,
    UnsupportedDestination,
    compose_instant,
    resolve_zone,
    week_start,
)
from qualify_api.publishing.models import PublishAttempt
from qualify_shared.db.session import tenant_session
from sqlalchemy import select

from .campaign_provider import CampaignOptionVM, brand_campaign_options
from .connections_provider import acting_user_id, connections_for
from .creative_provider import default_brand_id, final_video_state, recreate_note
from .creative_vm import (
    OWN_MEDIA_KIND,
    REGENERATE_LABEL,
    VideoDraftVM,
)
from .planner_vm import (
    AUTO_PUBLISH_UNAVAILABLE,
    DESTINATION_LABELS,
    SEE_PIECE,
    SERIES_MESSAGES,
    SERIES_UNKNOWN_MESSAGE,
    CardInput,
    CategoryOptionVM,
    ConnectionChoiceVM,
    DayColumnVM,
    EventDetailVM,
    HourRowVM,
    PostOptionVM,
    SeasonNoticeVM,
    TagVM,
    auto_publish_state,
    build_card,
    build_output_chip,
    build_post_option,
    build_week,
    category_label,
    category_options,
    content_type_label,
    date_label,
    event_actions,
    event_readiness,
    failed_long_ago,
    goal_labels,
    instagram_link,
    is_pending,
    month_label,
    occasion_label_text,
    output_label,
    post_kind,
    repeat_note,
    status_label,
    time_label_12h,
    tz_option,
    week_label,
)
from .promotion_unpublished_provider import story_ad_offers
from .publish_wizard_vm import account_handle
from .r2_media import is_r2_key, issue_thumb_path, issue_view_path
from .story_mark_vm import next_live_event, scheduled_event_href

logger = logging.getLogger(__name__)

ALL_CONNECTIONS = "all"


class NoBrand(PlannerError):
    """The tenant has no brand row yet — nothing to plan for."""


class NoPassingVariant(PlannerError):
    """m-24842984: no version of the POST's text passes the brand rules, so there is
    nothing Tu semana can approve — the owner edits it on its own page first."""


class PriceBlocked(PlannerError):
    """m-24842984: the approval guard refused the text (ticket 24803289: a price that is
    not the catalog's); `detail` is the guard's own Spanish — what to correct."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


#: m-24842984: the gallery's own words for the same refusal (one wording, both places).
NO_PASSING_VARIANT_MESSAGE = (
    "Ninguna versión cumple las reglas de tu marca: abre la publicación para editarla o crear otra."
)


@dataclass(frozen=True)
class WeekData:
    monday_iso: str
    week_label: str
    month_label: str
    tz_name: str
    today_iso: str
    days: list[DayColumnVM] = field(default_factory=list)
    rows: list[HourRowVM] = field(default_factory=list)
    unscheduled: list[PostOptionVM] = field(default_factory=list)
    schedulable: list[PostOptionVM] = field(default_factory=list)
    connections: list[ConnectionChoiceVM] = field(default_factory=list)
    total_events: int = 0
    tenant_tz: str = ""  # the business's own zone — the picker's suggestion
    now_hhmm: str = ""  # the current wall-clock time in the view zone ("HH:MM")
    tags: list[TagVM] = field(default_factory=list)
    # QUA-143: the brand's campaigns — the drawer's «Campaña» selector.
    campaigns: list[CampaignOptionVM] = field(default_factory=list)
    # One of planner_vm.AUTO_PUBLISH_* — worker running here + an active account (QUA-111).
    auto_publish: str = AUTO_PUBLISH_UNAVAILABLE
    # m-24976896: «{Temporada} está cerca…» (one read per load; empty = none).
    season_notice: SeasonNoticeVM = field(default_factory=SeasonNoticeVM)


def _about(post: PostSummary) -> str | None:
    """What the publication is about: its data template, or its brief's content type."""
    return f"data_template.{post.data_template}" if post.data_template else post.content_type


def planner_error_message(exc: Exception) -> str:
    """Operator-facing Spanish for every refusal — what happened and what to do."""
    if isinstance(exc, NotAMember):
        return exc.message
    if isinstance(exc, PostNotSchedulable) and exc.reason:
        # QUA-118 D1: the evaluator's exact reason, the same text the card shows.
        return f"Esa publicación no se puede programar: {exc.reason}"
    if isinstance(exc, InvalidSeries):
        return SERIES_MESSAGES.get(exc.code, SERIES_UNKNOWN_MESSAGE)
    if isinstance(exc, UnsupportedDestination):
        # QUA-118 v2: the selector's own sentence for why that destination is off.
        return exc.reason or "Instagram no publica este contenido en el destino elegido."
    messages: list[tuple[type[Exception], str]] = [
        (NoBrand, "Este negocio todavía no tiene una marca configurada."),
        (UnknownPost, "Esa publicación ya no está disponible. Actualiza la página."),
        (
            PostNotSchedulable,
            "Esa publicación no se puede programar: no está aprobada o no está lista.",
        ),
        (
            InactiveConnection,
            "La cuenta elegida no está activa. Revísala en Tus redes o elige otra.",
        ),
        (InvalidSchedule, "La fecha y hora deben ser futuras y válidas en tu zona horaria."),
        (UnknownEvent, "Esa publicación ya no está en el calendario. Actualiza la página."),
        (InvalidTag, "La etiqueta debe tener entre 1 y 40 caracteres."),
        (UnknownTag, "Esa etiqueta ya no existe. Actualiza la página."),
        (EventNotModifiable, "Esa publicación ya no se puede cambiar porque no está programada."),
        (
            PostNotRejected,
            "Esa publicación ya no está rechazada (quizá se aprobó de nuevo): no se quitó nada.",
        ),
        (
            CreativeInvalidTransition,
            "Esa publicación ya no está en revisión, así que no se puede rechazar. "
            "Actualiza la página.",
        ),
        (
            EventConflict,
            "Alguien más cambió esta publicación al mismo tiempo. Actualiza y vuelve a intentarlo.",
        ),
        (
            OutputRequired,
            "Esta publicación sale en varios formatos (reel, publicación o historia): "
            "elige cuál programar.",
        ),
        (UnknownOutput, "Esa publicación no tiene ese formato. Actualiza la página."),
        (UnknownGoal, "Una de las metas elegidas no es válida. Actualiza la página."),
        (
            DuplicateEvent,
            "Esa publicación ya está programada en esa cuenta a esa misma hora.",
        ),
        (
            IncompatibleConnection,
            "Esa cuenta no admite publicaciones programadas desde Qualify. Elige otra.",
        ),
    ]
    for kind, message in messages:
        if isinstance(exc, kind):
            return message
    return "No se pudo completar la acción. Inténtalo de nuevo."


def _require_brand(tenant_id: UUID) -> UUID:
    brand_id = default_brand_id(tenant_id)
    if brand_id is None:
        raise NoBrand(str(tenant_id))
    return brand_id


def _connection_index(
    tenant_id: UUID,
) -> tuple[dict[str, tuple[str, str]], list[ConnectionChoiceVM]]:
    """All the tenant's accounts (for labelling cards, whatever their status) and the
    active ones (the only ones an event may be planned onto)."""
    index: dict[str, tuple[str, str]] = {}
    active: list[ConnectionChoiceVM] = []
    for connection in connections_for(tenant_id):
        label = account_handle(connection.external_username or "") or "Cuenta"
        index[connection.id] = (connection.platform, label)
        if connection.status == "active":
            compatible = connection.platform in SCHEDULABLE_PLATFORMS
            active.append(
                ConnectionChoiceVM(
                    id=connection.id,
                    label=label,
                    platform=connection.platform,
                    compatible=compatible,
                    note=""
                    if compatible
                    else REASON_TEXT[UnpublishableReason.CHANNEL_NOT_SUPPORTED],
                )
            )
    return index, active


def _thumbnail_url(tenant_id: UUID, url: str | None) -> str | None:
    """A POST's thumbnail as the page can load it: a generated piece lives in R2 only
    since 2026-10-06, so its key becomes a short-lived `/r2media/<token>` path; an
    `http(s)` URL or a local upload key is kept as it is. A token that cannot be minted
    costs only the thumbnail (the card shows its placeholder)."""
    if not url or not is_r2_key(url):
        return url
    try:
        return issue_view_path(tenant_id, url, "image") or None
    except Exception as exc:  # noqa: BLE001 — a thumbnail is not worth failing the week
        logger.warning("planner thumbnail token not issued: %s", type(exc).__name__)
        return None


def _grid_url(tenant_id: UUID, key: str | None, original: str | None) -> str:
    """The picture of a grid card: the small copy of `key`, else `original` (what
    `_thumbnail_url` gave, which stays the one enlarged, shared and published)."""
    if key and is_r2_key(key):
        try:
            if small := issue_thumb_path(tenant_id, key):
                return small
        except Exception as exc:  # noqa: BLE001 — the original still shows
            logger.warning("planner small picture not issued: %s", type(exc).__name__)
    return original or ""


def _grid_urls(
    tenant_id: UUID, posts: Iterable[PostSummary], originals: dict[str, str | None]
) -> dict[str, str]:
    """`_grid_url` of each POST, by its id."""
    return {
        str(p.post_id): _grid_url(tenant_id, p.thumbnail_url, originals.get(str(p.post_id)))
        for p in posts
    }


def _post_option(
    post: PostSummary,
    occupied: dict[str | None, EventRecord] | None = None,
    *,
    zone: ZoneInfo | None = None,
    connections: dict[str, tuple[str, str]] | None = None,
    thumbnails: dict[str, str | None] | None = None,
    grid_url: str = "",
    video_url: str = "",
    final_rendering: bool = False,
    video: VideoDraftVM | None = None,
    recreate_note: str = "",
    occasion_label: str = "",
    can_discard_failed: bool = False,
    discard_gives_back: bool = False,
    now: datetime | None = None,
) -> PostOptionVM:
    """`now` is when the screen reads (m-25437694: which failures are old).

    `occupied` is the POST's live event per output (`PlannerService.occupied_outputs`),
    so each chip can say when and where that output goes out. `video_url` is the
    short-lived path of an R2-only video, for the drawer's preview frame."""
    chips = []
    for output in post.outputs:
        event = (occupied or {}).get(output.port)
        when, account = "", ""
        if event is not None and zone is not None:
            local = event.scheduled_at.astimezone(zone)
            when = f"{_WEEKDAY_SHORT[local.weekday()]} {local.day} · {time_label_12h(local)}"
            account = (connections or {}).get(str(event.connection_id), ("", ""))[1]
        chips.append(
            build_output_chip(
                port=output.port,
                is_publishable=output.is_publishable,
                can_schedule_pending_final=output.can_schedule_pending_final,
                unpublishable_reason=output.unpublishable_reason,
                event_status=event.status if event is not None else None,
                when_label=when,
                account_label=account,
                media_types=output.media_types,
                image_size=output.image_size,
                video_seconds=output.video_seconds,
                preferred_destination=destination_for_product_type(output.media_product_type),
            )
        )
    vm = build_post_option(
        post_id=str(post.post_id),
        content_kind=post.content_kind,
        title=post.title,
        caption_excerpt=post.caption_excerpt,
        thumbnail_url=(thumbnails or {}).get(str(post.post_id), post.thumbnail_url),
        category=post.category,
        approval=post.approval.value,
        detail_href=post.detail_href,
        is_publishable=post.is_publishable,
        can_schedule_pending_final=post.can_schedule_pending_final,
        unpublishable_reason=post.unpublishable_reason,
        outputs=chips,
        video_url=video_url,
        gallery_state=gallery_state(post).value,
        times_published=post.times_published,
        has_live_event=post.has_live_event,
        media_types=post.media_types,
        image_size=post.image_size,
        video_seconds=post.video_seconds,
        preferred_destination=destination_for_product_type(post.media_product_type),
        lifecycle_status=post.lifecycle_status,
        **_campaign_fields(post),
        campaign_id=str(post.campaign.id) if post.campaign is not None else "",
        event_count=post.event_count,
        retention_state=post.retention_state,
        purge_days_left=post.purge_days_left,
        final_rendering=final_rendering,
        expiry_note=video.expiry_note if video is not None else "",
        preview_expired=video is not None and video.expired,
        recreate_note=recreate_note,
        expires_at=video.expires_at if video is not None else 0.0,
        images_seen=post.images_seen,
        approved_at=post.approved_at or "",  # m-24986801: «Aprobados» newest first
        reuse_type=post.reuse_type,  # m-25019220: a view-only upload
        occasion_label=occasion_label,
        can_discard_failed=can_discard_failed,
        discard_gives_back=discard_gives_back,
    )
    vm = replace(vm, grid_url=grid_url or vm.thumbnail_url)
    if vm.card_state == "failed":
        vm = replace(
            vm, failed_earlier=failed_long_ago(post.failed_at, now=now or datetime.now(UTC))
        )
    if (
        video is not None
        and video.state in {"final_ready", "failed", "final_scheduled", "rendering"}
        and post.lifecycle_status == "approved"
    ):
        from .review_links import review_href

        ready = video.state == "final_ready"
        vm = replace(
            vm,
            card_state="missing",
            card_label=video.badge,
            card_tone=video.tone,
            card_action="review",
            card_action_label="Revisar video" if ready else "Ver video",
            detail_href=review_href(str(post.post_id)),
            readiness_note=video.note,
            final_lost=video.no_final,
        )
    return vm


#: What the publishability gate says of a post whose video is still a preview (its final
#: being made, failed or never ordered) — `publishable.R.MEDIA_DRAFT_PENDING`.
_DRAFT_PENDING_TEXT = REASON_TEXT[UnpublishableReason.MEDIA_DRAFT_PENDING]


def _with_story_ads(tenant_id: UUID, options: list[PostOptionVM]) -> list[PostOptionVM]:
    """HIS-1 (m-25130281): mark the approved historias the story-only ad can be made from
    (the same rule as Tu semana's «Agregar un botón con enlace»), so a card never links
    to an empty wizard. One batched read; a failed read hides every such link."""
    wanted = [UUID(o.post_id) for o in options if o.is_story and o.is_approved]
    try:
        offers = story_ad_offers(tenant_id, wanted) if wanted else (set(), set())
        ready, waiting = ({str(i) for i in ids} for ids in offers)
    except Exception as exc:  # noqa: BLE001 — no link is better than a dead end
        logger.warning("story ad readiness read failed: %s", type(exc).__name__)
        ready, waiting = set(), set()
    # N3 (m-25142902): and the ones that already have a story ad, said on the card.
    try:
        having = {str(i) for i in story_ads(tenant_id, wanted)} if wanted else set()
    except Exception as exc:  # noqa: BLE001 — only a note; the wizard warns again
        logger.warning("story ad lookup failed: %s", type(exc).__name__)
        having = set()
    return [
        replace(
            o,
            story_ad_ready=o.post_id in ready,
            story_cover_pending=o.post_id in waiting,
            story_ad_exists=o.post_id in having,
        )
        if o.post_id in ready | waiting | having
        else o
        for o in options
    ]


def _draft_pending(post: PostSummary) -> bool:
    pending = {_DRAFT_PENDING_TEXT, REASON_TEXT[UnpublishableReason.MEDIA_FINAL_UNCONFIRMED]}
    if post.unpublishable_reason in pending:
        return True
    return any(o.unpublishable_reason in pending for o in post.outputs)


def _video_state(tenant_id: UUID, post: PostSummary) -> VideoDraftVM | None:
    """A post's vista previa / video final state, for its card: «Preparando el video
    final» (m-24842981, finding 8), and — while it waits for approval — «Apruébala antes
    del …» or, expired, «Crearla otra vez» (founder, 2026-10-24). Only posts the gate
    already holds for a vista previa are asked (the same light read as the final poll);
    a failed read leaves the card as it was. Blocking (DB)."""
    if not _draft_pending(post):
        return None
    try:
        return final_video_state(tenant_id, post.post_id)
    except Exception as exc:  # noqa: BLE001 — one card's extra state never breaks the grid
        logger.warning("gallery final state read failed: %s", type(exc).__name__)
        return None


def _recreate_note(tenant_id: UUID, brand_id: UUID, post_id: UUID) -> str:
    """What «Crearla otra vez» uses, for an expired card; "" when it cannot be read."""
    try:
        return recreate_note(tenant_id, brand_id, post_id)
    except Exception as exc:  # noqa: BLE001 — one card's extra line never breaks the grid
        logger.warning("gallery recreate note failed: %s", type(exc).__name__)
        return ""


def _final_rendering(tenant_id: UUID, post: PostSummary) -> bool:
    """An approved post held back by a video final being made right now — not one that
    failed, which stays «Le falta algo» and opens the page with «Intentar de nuevo»."""
    video = _video_state(tenant_id, post)
    return video is not None and video.rendering


def event_destination(event: EventRecord, post: PostSummary | None) -> str:
    """Where the event goes out: its own (0041), or — for an event the backfill could not
    derive — what its POST publishes as, the rule the executor falls back to."""
    if event.destination:
        return event.destination
    if post is None:
        return ""
    if event.output_port:
        output = next((o for o in post.outputs if o.port == event.output_port), None)
        return destination_for_product_type(output.media_product_type if output else None) or ""
    return destination_for_product_type(post.media_product_type) or ""


@dataclass(frozen=True)
class GalleryData:
    posts: list[PostOptionVM] = field(default_factory=list)
    categories: list[CategoryOptionVM] = field(default_factory=list)


def times_published(tenant_id: UUID, post_id: UUID) -> int | None:
    """How many times this publication already went out (m-24842981: the help under
    «Ya probada» / «Por probar» on its own page), from the same reader the gallery uses
    (RLS-scoped). None when it is not a publication of this tenant. Blocking (DB) —
    run off the event loop."""
    post = production_post_reader().get(tenant_id=tenant_id, post_id=post_id)
    return post.times_published if post is not None else None


def load_gallery(tenant_id: UUID) -> GalleryData:
    """Every POST of the brand as a card (QUA-118 gallery), with the same view-model and
    the same per-output chips as the «Sin programar» panel. Blocking (DB) — run off
    the event loop."""
    brand_id = _require_brand(tenant_id)
    tz_name = view_zone(tenant_id, "")
    zone = ZoneInfo(tz_name)
    index, _active = _connection_index(tenant_id)
    service = production_planner_service()
    posts = service.list_posts(tenant_id=tenant_id, brand_id=brand_id)
    occupied = service.occupied_outputs(tenant_id=tenant_id, brand_id=brand_id)
    videos = {
        str(p.post_id): url
        for p in posts
        if p.video_object_key and (url := _video_url(tenant_id, p.video_object_key))
    }
    states = {p.post_id: _video_state(tenant_id, p) for p in posts}
    occasions = _occasion_labels(tenant_id, [p.post_id for p in posts])
    thumbnails = {str(p.post_id): _thumbnail_url(tenant_id, p.thumbnail_url) for p in posts}
    grid_urls = _grid_urls(tenant_id, posts, thumbnails)
    discardable = _failed_discardable(tenant_id, posts)
    with_parts = _with_parts(tenant_id, discardable)
    options = [
        _post_option(
            p,
            occupied.get(p.post_id),
            zone=zone,
            connections=index,
            thumbnails=thumbnails,
            grid_url=grid_urls[str(p.post_id)],
            video_url=videos.get(str(p.post_id), ""),
            final_rendering=(video := states[p.post_id]) is not None and video.rendering,
            video=video,
            recreate_note=(
                _recreate_note(tenant_id, brand_id, p.post_id)
                if video is not None and video.expired
                else ""
            ),
            occasion_label=occasions.get(p.post_id, ""),
            can_discard_failed=p.post_id in discardable,
            discard_gives_back=p.post_id in with_parts,
        )
        for p in posts
    ]
    options = _with_story_ads(tenant_id, options)
    return GalleryData(posts=options, categories=category_options(options))


def _failed_discardable(tenant_id: UUID, posts: list[PostSummary]) -> frozenset[UUID]:
    """m-25406906: the approved posts whose card offers «Descartar» for a failed final.
    One batched read; a failed read offers none."""
    approved = [p.post_id for p in posts if p.lifecycle_status == "approved"]
    try:
        return failed_final_discardable(tenant_id=tenant_id, draft_ids=approved)
    except Exception as exc:  # noqa: BLE001 — a button less, never a broken grid
        logger.warning("gallery failed final read failed: %s", type(exc).__name__)
        return frozenset()


def _with_parts(tenant_id: UUID, discardable: frozenset[UUID]) -> frozenset[UUID]:
    """Of those, the videos made of parts: their dialog says the seconds come back."""
    try:
        return made_of_parts(tenant_id=tenant_id, draft_ids=list(discardable))
    except Exception as exc:  # noqa: BLE001 — the dialog only says less
        logger.warning("gallery parts read failed: %s", type(exc).__name__)
        return frozenset()


def story_share_url_of(tenant_id: UUID, post: PostSummary) -> str:
    """The file «Abrir en Instagram» hands over for this POST, by the gallery card's own
    view-model (`_post_option` → `planner_vm.story_share_source`), so the piece's page
    and its card can never disagree; "" when it is not offered. Mints the same
    short-lived `/r2media/` paths as the gallery (reads only). Blocking."""
    option = _post_option(
        post,
        thumbnails={str(post.post_id): _thumbnail_url(tenant_id, post.thumbnail_url)},
        video_url=_video_url(tenant_id, post.video_object_key),
    )
    return option.story_share_url


def _occasion_labels(tenant_id: UUID, post_ids: list[UUID]) -> dict[UUID, str]:
    """m-25120706: «Te la preparamos para el Día de la Madre (9 de mayo)» for each
    «Publicación del mes» among the posts — one RLS-scoped read. A failed read costs
    only the labels."""
    try:
        found = occasions_of(tenant_id, post_ids)
    except Exception:  # noqa: BLE001 — a label is not worth failing the gallery
        logger.warning("planner occasions not read", exc_info=True)
        return {}
    return {pid: occasion_label_text(o.name, o.day) for pid, o in found.items()}


_WEEKDAY_SHORT = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")


def _tag_vm(tag) -> TagVM:
    return TagVM(id=str(tag.id), name=tag.name, color=tag.color)


def _is_zone(name: str) -> bool:
    try:
        resolve_zone(name)
    except (InvalidSchedule, OSError):  # OSError: «America» is a folder of the tz database
        return False
    return True


def own_zone(tenant_id: UUID) -> str:
    """The business's own zone, the one Tu semana opens in (founder, 2026-12-29). An old
    signup could type any text as its zone: one that names none reads as UTC, like
    `business_time`, instead of breaking the page."""
    name = tenant_timezone(tenant_id)
    if _is_zone(name):
        return name
    logger.warning("planner: the stored zone of tenant %s is not a zone; using UTC", tenant_id)
    return "UTC"


def view_zone(tenant_id: UUID, tz_override: str) -> str:
    """The zone the calendar SHOWS: the person's pick for this session if valid, else the
    business's own. Never written back to the tenant."""
    return tz_override if tz_override and _is_zone(tz_override) else own_zone(tenant_id)


def _write_zone(tenant_id: UUID, tz_name: str) -> str:
    """The zone a day and hour are SAVED in: the one the form showed. A name that is no
    zone is refused — reading the hour in another zone would move the publication."""
    if not tz_name:
        return own_zone(tenant_id)
    if not _is_zone(tz_name):
        raise InvalidSchedule(f"unknown timezone {tz_name!r}")
    return tz_name


def _campaign_fields(post: PostSummary | None) -> dict[str, str]:
    """QUA-143: the POST's campaign as the view-models carry it — every event of the POST
    reads it here, from the POST; nothing about it lives on the event."""
    campaign = post.campaign if post is not None else None
    if campaign is None:
        return {}
    return {"campaign_name": campaign.name, "campaign_color": campaign.color}


def _card_input(
    planned: PlannedEvent,
    video_urls: dict[str, str] | None = None,
    thumbnails: dict[str, str | None] | None = None,
    video_states: dict[str, VideoDraftVM | None] | None = None,
    permalinks: dict[UUID, str] | None = None,
    grid_urls: dict[str, str] | None = None,
) -> CardInput:
    event, post = planned.event, planned.post
    video = (video_states or {}).get(str(event.post_id))
    final_status = video.state if video is not None and video.state != "draft" else ""
    if post is not None and post.lifecycle_status == "drafting":
        final_status = "other_version"
    # a Clip's or a recovering final speaks in the server's words
    own_words = video is not None and (video.clip_final or video.recovering)
    return CardInput(
        event_id=str(event.id),
        post_id=str(event.post_id),
        scheduled_at=event.scheduled_at,
        status=event.status,
        final_state=final_status,
        final_badge=video.badge if own_words else "",
        final_tone=video.tone if own_words else "",
        final_note=video.note if own_words else "",
        final_lost=video is not None and video.no_final,
        overdue=planned.overdue_unapproved
        or (
            bool(final_status)
            and final_status != "final"
            and event.scheduled_at <= datetime.now(UTC)
        ),
        expired=planned.expired,
        connection_id=str(event.connection_id),
        post_title=post.title if post is not None else None,
        caption_excerpt=post.caption_excerpt if post is not None else "",
        thumbnail_url=(
            (thumbnails or {}).get(str(post.post_id), post.thumbnail_url)
            if post is not None
            else None
        ),
        grid_url=(grid_urls or {}).get(str(post.post_id), "") if post is not None else "",
        category=post.category if post is not None else None,
        item_count=post.asset_count if post is not None else 0,
        content_type=_about(post) if post is not None else None,
        approval=post.approval.value if post is not None else None,
        detail_href=post.detail_href if post is not None else "",
        tags=tuple(_tag_vm(t) for t in planned.tags),
        is_publishable=post.is_publishable if post is not None else False,
        unpublishable_reason=post.unpublishable_reason if post is not None else "",
        video_url=(video_urls or {}).get(str(event.post_id), ""),
        output_port=event.output_port,
        destination=event_destination(event, post),
        times_published=post.times_published if post is not None else None,
        permalink=(permalinks or {}).get(event.publish_attempt_id, "")
        if event.publish_attempt_id is not None
        else "",
        **_campaign_fields(post),
    )


def _permalinks(tenant_id: UUID, attempt_ids: Iterable[UUID | None]) -> dict[UUID, str]:
    """m-25019217: each attempt's address on Instagram (`publish_attempts.permalink`),
    for «Ver en Instagram». One RLS-scoped read; an attempt without one is left out. A
    failed read costs only the links, never the week."""
    ids = {attempt_id for attempt_id in attempt_ids if attempt_id is not None}
    if not ids:
        return {}
    try:
        with tenant_session(tenant_id) as session:
            rows = session.execute(
                select(PublishAttempt.id, PublishAttempt.permalink).where(
                    PublishAttempt.id.in_(ids), PublishAttempt.permalink.is_not(None)
                )
            ).all()
    except Exception as exc:  # noqa: BLE001 — a link is not worth failing the week
        logger.warning("planner permalinks not read: %s", type(exc).__name__)
        return {}
    return {row.id: row.permalink for row in rows if row.permalink}


def _week_video_urls(tenant_id: UUID, planned: list[PlannedEvent]) -> dict[str, str]:
    """One short-lived URL per POST with an R2-only video (not one per event): the cards
    show its first frame, fetched with HTTP Range (`r2_media`), never the whole reel."""
    keys = {
        str(p.post.post_id): p.post.video_object_key
        for p in planned
        if p.post is not None and p.post.video_object_key
    }
    return {post_id: url for post_id, key in keys.items() if (url := _video_url(tenant_id, key))}


def load_week(
    tenant_id: UUID,
    monday_iso: str,
    connection_filter: str,
    tz_override: str = "",
    tag_filter: tuple[str, ...] = (),
) -> WeekData:
    """Everything the page renders for one week. `monday_iso == ""` means this week.

    Blocking (DB) — run off the event loop.
    """
    brand_id = _require_brand(tenant_id)
    tenant_tz = own_zone(tenant_id)
    tz_name = tz_override if tz_override and _is_zone(tz_override) else tenant_tz
    zone = ZoneInfo(tz_name)
    now_local = datetime.now(UTC).astimezone(zone)
    today = now_local.date()
    monday = week_start(date.fromisoformat(monday_iso) if monday_iso else today)

    index, active = _connection_index(tenant_id)
    connection_id = (
        UUID(connection_filter)
        if connection_filter and connection_filter != ALL_CONNECTIONS
        else None
    )
    service = production_planner_service()
    planned = [
        p
        for p in service.list_week(
            tenant_id=tenant_id,
            brand_id=brand_id,
            monday=monday,
            tz_name=tz_name,
            connection_id=connection_id,
            tag_ids=frozenset(UUID(t) for t in tag_filter if _is_uuid(t)),
        )
        # QUA-118 A1: a cancelled event is none of the five visible states. The cancel
        # flow removes the row (`cancel_event`); a row cancelled by another path (the
        # repository, a test) stays invisible all the same.
        if p.event.status != "cancelled"
    ]
    schedulable = service.list_schedulable(tenant_id=tenant_id, brand_id=brand_id)
    unscheduled = service.list_unscheduled(
        tenant_id=tenant_id, brand_id=brand_id, schedulable=schedulable
    )
    waiting = {str(p.post_id) for p in unscheduled}
    occupied = service.occupied_outputs(tenant_id=tenant_id, brand_id=brand_id)
    video_urls = _week_video_urls(tenant_id, planned)
    # one viewable thumbnail per POST on the page (R2 keys → `/r2media`, § 2026-10-06)
    posts = {
        str(p.post_id): p
        for p in (
            *(item.post for item in planned if item.post is not None),
            *schedulable,
            *unscheduled,
        )
    }
    thumbnails = {pid: _thumbnail_url(tenant_id, p.thumbnail_url) for pid, p in posts.items()}
    grid_urls = _grid_urls(tenant_id, posts.values(), thumbnails)
    # The drawer previews the chosen POST: one short-lived URL per schedulable R2 video.
    option_videos = {
        str(p.post_id): url
        for p in schedulable
        if p.video_object_key and (url := _video_url(tenant_id, p.video_object_key))
    }
    video_states = {pid: _video_state(tenant_id, post) for pid, post in posts.items()}
    permalinks = _permalinks(
        tenant_id, (p.event.publish_attempt_id for p in planned if p.event.status == "published")
    )
    grid = build_week(
        monday=monday,
        today=today,
        zone=zone,
        items=[
            _card_input(p, video_urls, thumbnails, video_states, permalinks, grid_urls)
            for p in planned
        ],
        connections=index,
    )
    return WeekData(
        monday_iso=monday.isoformat(),
        week_label=week_label(monday),
        month_label=month_label(monday),
        tz_name=tz_name,
        today_iso=today.isoformat(),
        days=grid.days,
        rows=grid.rows,
        # The panel's cards show the same first frame the gallery and the drawer do.
        unscheduled=_with_story_ads(
            tenant_id,
            [
                _post_option(
                    p,
                    occupied.get(p.post_id),
                    zone=zone,
                    connections=index,
                    thumbnails=thumbnails,
                    grid_url=grid_urls.get(str(p.post_id), ""),
                    video_url=option_videos.get(str(p.post_id), ""),
                    video=video_states.get(str(p.post_id)),
                )
                for p in unscheduled
            ],
        ),
        schedulable=[
            replace(option, repeat_note=repeat_note(option, waiting=option.post_id in waiting))
            for option in (
                _post_option(
                    p,
                    occupied.get(p.post_id),
                    zone=zone,
                    connections=index,
                    thumbnails=thumbnails,
                    grid_url=grid_urls.get(str(p.post_id), ""),
                    video_url=option_videos.get(str(p.post_id), ""),
                    video=video_states.get(str(p.post_id)),
                )
                for p in schedulable
            )
        ],
        connections=active,
        total_events=len(planned),
        tenant_tz=tenant_tz,
        now_hhmm=now_local.strftime("%H:%M"),
        tags=[_tag_vm(t) for t in service.list_tags(tenant_id=tenant_id)],
        campaigns=brand_campaign_options(tenant_id, brand_id),
        auto_publish=auto_publish_state(
            worker_covers_tenant=calendar_worker().status().covers(tenant_id)
            or worker_covers(production_heartbeat_store(), tenant_id),
            has_active_connection=bool(active),
        ),
        season_notice=season_notice(tenant_id, brand_id),
    )


def season_notice(tenant_id: UUID, brand_id: UUID) -> SeasonNoticeVM:
    """The «Tu semana» seasonal item (`SeasonCalendarService.notice`); a failed read only
    hides it, never the week."""
    from qualify_api.whatsapp.seasons import production_season_calendar  # noqa: PLC0415

    try:
        found = production_season_calendar().notice(tenant_id, brand_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("planner season notice failed: %s", type(exc).__name__)
        return SeasonNoticeVM()
    if found is None:
        return SeasonNoticeVM()
    return SeasonNoticeVM(
        season_key=found.season_key,
        text=found.text,
        action_label=found.action_label,
        action_href=found.action_href,
        dismiss_label=found.dismiss_label,
    )


def dismiss_season_notice(tenant_id: UUID, season_key: str) -> None:
    """«Ahora no»: that season's notice does not come back for this business."""
    from qualify_api.whatsapp.seasons import production_season_calendar  # noqa: PLC0415

    production_season_calendar().dismiss(tenant_id, _require_brand(tenant_id), season_key)


def _is_uuid(value: str) -> bool:
    try:
        UUID(value)
    except ValueError:
        return False
    return True


def _parse_instant(day: str, at: str, tz_name: str) -> datetime:
    try:
        parsed_day = date.fromisoformat(day)
        parsed_time = time.fromisoformat(at)
    except ValueError as exc:
        raise InvalidSchedule(f"bad date/time {day!r} {at!r}") from exc
    return compose_instant(parsed_day, parsed_time, tz_name)


def _uuid(value: str, error: type[PlannerError]) -> UUID:
    try:
        return UUID(value)
    except ValueError as exc:
        raise error(value) from exc


def _parse_day_time(day: str, at: str) -> tuple[date, time]:
    try:
        return date.fromisoformat(day), time.fromisoformat(at)
    except ValueError as exc:
        raise InvalidSchedule(f"bad date/time {day!r} {at!r}") from exc


def schedule_post(
    tenant_id: UUID,
    post_id: str,
    day: str,
    at: str,
    connection_id: str,
    tz_override: str = "",
    tag_ids: tuple[str, ...] = (),
    output_port: str = "",
    connection_ids: tuple[str, ...] = (),
    repeat_until: str = "",
    repeat_count: int = 0,
    destination: str = "",
    repeat_weekdays: tuple[int, ...] = (),
    goals: tuple[str, ...] = (),
) -> int:
    """Plan one POST (or one template output of it, `output_port` — MP-11) on one or
    more accounts, once or weekly. Returns how many events were created.

    - `connection_ids` (QUA-118 AC 5) are the accounts; when empty, `connection_id` alone.
    - `repeat_until` (ISO date) OR `repeat_count` (> 0) make it a weekly series (QUA-118
      A2/A4): the same weekday and time, at most `SERIES_CAP` occurrences, one
      `calendar_event` per occurrence and account, created all-or-nothing.
    - `tag_ids` are attached to every event created.
    """
    brand_id = _require_brand(tenant_id)
    tz_name = _write_zone(tenant_id, tz_override)
    user_id = acting_user_id(tenant_id)
    if user_id is None:
        raise NoBrand(str(tenant_id))
    service = production_planner_service()
    accounts = [_uuid(c, InactiveConnection) for c in (connection_ids or (connection_id,)) if c]
    common = {
        "tenant_id": tenant_id,
        "brand_id": brand_id,
        "post_id": _uuid(post_id, UnknownPost),
        "connection_ids": accounts,
        "scheduled_tz": tz_name,
        "user_id": user_id,
        "output_port": output_port or None,
        # QUA-118 v2: where the events go out; "" → what the POST publishes as today.
        "destination": destination or None,
        # QUA-118 v2 (0042): the plan's goals, kept on every event for later analysis.
        "goals": list(goals),
    }
    if repeat_weekdays and repeat_count:
        # QUA-118 v2: several weekdays, `repeat_count` weeks each, at the same time.
        start, at_time = _parse_day_time(day, at)
        events = service.schedule_weekly(
            start=start,
            weekdays=list(repeat_weekdays),
            weeks=repeat_count,
            at=at_time,
            **common,  # type: ignore[arg-type]
        )
    elif repeat_until or repeat_count:
        first_day, at_time = _parse_day_time(day, at)
        until = _parse_day_time(repeat_until, "00:00")[0] if repeat_until else None
        events = service.schedule_series(
            first_day=first_day,
            at=at_time,
            until=until,
            count=repeat_count or None,
            **common,  # type: ignore[arg-type]
        )
    else:
        events = service.schedule_many(
            scheduled_at=_parse_instant(day, at, tz_name),
            **common,  # type: ignore[arg-type]
        )
    if tag_ids:
        tags = [_uuid(t, UnknownTag) for t in tag_ids]
        for event in events:
            service.set_event_tags(tenant_id=tenant_id, event_id=event.id, tag_ids=tags)
    return len(events)


def reschedule_event(
    tenant_id: UUID,
    event_id: str,
    day: str,
    at: str,
    connection_id: str,
    tz_override: str = "",
    tag_ids: tuple[str, ...] = (),
) -> None:
    """Move one event to `day` and `at` in `tz_override` (the zone the form showed). A day
    and hour left as they were keep the stored instant exactly: read back from the form it
    would lose its seconds, and the second pass of an hour a clock change repeats."""
    tz_name = _write_zone(tenant_id, tz_override)
    service = production_planner_service()
    target = _uuid(event_id, UnknownEvent)
    stored = service.get(tenant_id=tenant_id, event_id=target).event.scheduled_at
    shown = stored.astimezone(ZoneInfo(tz_name))
    unedited = (day, at) == (shown.date().isoformat(), shown.strftime("%H:%M"))
    event = service.reschedule(
        tenant_id=tenant_id,
        event_id=target,
        scheduled_at=stored if unedited else _parse_instant(day, at, tz_name),
        scheduled_tz=tz_name,
        connection_id=_uuid(connection_id, InactiveConnection) if connection_id else None,
    )
    service.set_event_tags(
        tenant_id=tenant_id,
        event_id=event.id,
        tag_ids=[_uuid(t, UnknownTag) for t in tag_ids],
    )


def create_tag(tenant_id: UUID, name: str, color: str = "") -> TagVM:
    return _tag_vm(
        production_planner_service().create_tag(tenant_id=tenant_id, name=name, color=color)
    )


def delete_tag(tenant_id: UUID, tag_id: str) -> None:
    production_planner_service().delete_tag(tenant_id=tenant_id, tag_id=_uuid(tag_id, UnknownTag))


def set_event_tags(tenant_id: UUID, event_id: str, tag_ids: tuple[str, ...]) -> None:
    """Change only an event's labels (the detail dialog) — works for any event status,
    since labels do not change what or when anything is published."""
    production_planner_service().set_event_tags(
        tenant_id=tenant_id,
        event_id=_uuid(event_id, UnknownEvent),
        tag_ids=[_uuid(t, UnknownTag) for t in tag_ids],
    )


def set_event_goals(tenant_id: UUID, event_id: str, goals: tuple[str, ...]) -> None:
    """QUA-118 v2: the goals of one planned publication, edited from its panel."""
    production_planner_service().set_event_goals(
        tenant_id=tenant_id, event_id=_uuid(event_id, UnknownEvent), goals=list(goals)
    )


def reject_post(tenant_id: UUID, event_id: str) -> int:
    """Reject the event's POST from the Planificador — the creative FSM's `reject` edge
    (legal only for a POST in review; anything else raises `InvalidTransition`). The event
    stays scheduled and the worker will not publish it (the POST is not approved).
    The seconds of video that came back (m-25460119)."""
    from .creative_provider import (  # noqa: PLC0415 — avoids an import cycle
        reject_draft,
        seconds_back_on_discard,
    )

    planned = production_planner_service().get(
        tenant_id=tenant_id, event_id=_uuid(event_id, UnknownEvent)
    )
    user_id = acting_user_id(tenant_id)
    if user_id is None:
        raise NoBrand(str(tenant_id))
    reject_draft(
        tenant_id,
        planned.event.post_id,
        user_id,
        reason="Rechazado desde Tu semana",
        regenerate=False,
    )
    return seconds_back_on_discard(tenant_id, planned.event.post_id)


def record_upload_piece(tenant_id: UUID, upload: OwnUpload) -> UploadedPiece:
    """m-25026384: the owner's photo or video, already in R2 under
    `t/{tenant}/uploads/`, as an approved own piece the planner can schedule — the
    backend's `record_planner_upload`, for this tenant's brand and acting user.
    Idempotent on `upload.upload_id`; `OwnUploadRefused` (nothing written) propagates
    with the owner's sentence. Blocking (one `tenant_session`)."""
    brand_id = _require_brand(tenant_id)
    user_id = acting_user_id(tenant_id)
    if user_id is None:
        raise NoBrand(str(tenant_id))
    return record_planner_upload(
        tenant_id=tenant_id, brand_id=brand_id, user_id=user_id, upload=upload
    )


def approve_post(tenant_id: UUID, event_id: str, seen: str) -> None:
    """m-24842984: «Aprobar» on the event panel — the gallery's approval, unchanged: the
    first version of the text that passes the brand rules becomes the POST's approved
    text (the creative FSM's guarded `approve` edge, legal only for a POST in review).
    `seen`: the `EventDetailVM.images_seen` of the panel (`ApprovalUnseen` if it changed).

    Approving publishes nothing (N13): the event keeps the day and hour the owner chose
    and the calendar worker takes it only then. `ApprovalBlocked` (a price that is not
    the catalog's) comes back as `PriceBlocked` with the guard's words;
    `InvalidTransition` (no longer in review) propagates."""
    from .creative_provider import approve_draft, draft_detail  # noqa: PLC0415 — import cycle

    planned = production_planner_service().get(
        tenant_id=tenant_id, event_id=_uuid(event_id, UnknownEvent)
    )
    user_id = acting_user_id(tenant_id)
    if user_id is None:
        raise NoBrand(str(tenant_id))
    post_id = planned.event.post_id
    draft = draft_detail(tenant_id, post_id)
    if draft is None:
        raise UnknownPost(str(post_id))
    variant = next((v for v in draft.variants if v.passed), None)
    if variant is None:
        raise NoPassingVariant(str(post_id))
    try:
        approve_draft(tenant_id, post_id, UUID(variant.variant_id), user_id, seen)
    except ApprovalBlocked as exc:
        raise PriceBlocked(exc.detail) from exc


def approve_error_message(exc: Exception) -> str:
    """The owner's words when «Aprobar» on the event panel is refused."""
    if isinstance(exc, (PriceBlocked, ApprovalBlocked, ApprovalUnseen)):
        return exc.detail  # the guard's own Spanish: what to correct
    if isinstance(exc, NoPassingVariant):
        return NO_PASSING_VARIANT_MESSAGE
    if isinstance(exc, CreativeInvalidTransition):
        return (
            "Esa publicación ya no está en revisión, así que no se puede aprobar. "
            "Actualiza la página."
        )
    return planner_error_message(exc)


def remove_rejected_post(tenant_id: UUID, event_id: str) -> int:
    """ "Quitar del calendario" for a rejected POST (`PlannerService.remove_rejected_post`)."""
    return production_planner_service().remove_rejected_post(
        tenant_id=tenant_id, event_id=_uuid(event_id, UnknownEvent)
    )


def delete_event(tenant_id: UUID, event_id: str) -> None:
    production_planner_service().delete(tenant_id=tenant_id, event_id=_uuid(event_id, UnknownEvent))


def cancel_event(tenant_id: UUID, event_id: str) -> None:
    """«Cancelar publicación»: the event leaves the calendar (QUA-118 A1 — `cancelled` is
    not a visible state), through the FSM, never by a bare delete."""
    production_planner_service().cancel_and_delete(
        tenant_id=tenant_id, event_id=_uuid(event_id, UnknownEvent)
    )


def _video_url(tenant_id: UUID, key: str | None) -> str:
    """The dialog's video preview: a short-lived `/r2media/<token>` for the tenant's own
    R2 video (`r2_media.issue_view_path` re-checks the prefix). A token that cannot be
    minted only costs the preview, never the dialog."""
    if not key:
        return ""
    try:
        return issue_view_path(tenant_id, key, "video")
    except Exception as exc:  # noqa: BLE001 — a preview is not worth failing the dialog
        logger.warning("planner video token not issued: %s", type(exc).__name__)
        return ""


def _on_the_panel(notice: str) -> str:
    """A notice of the piece as the panel says it: the buttons it names are on the publication's
    own page (m-25042550)."""
    button, end = REGENERATE_LABEL, FREE_NOTE_ON_THE_PLAN
    return before_the_review(notice, SEE_PIECE, button, SEE_PIECE, end)


def cancellable_date_href(tenant_id: UUID, draft_id: UUID) -> str:
    """«Tu semana» on the piece's first date still ahead that «Cancelar publicación» takes
    (`event_actions`, the dialog's own rule; a «Venció» one is not ahead), "" when none.
    A final still to be confirmed opens «Revisa el video final» instead of the event's panel,
    which has no cancel: then the link is to that week alone."""
    found = []
    review = False
    for planned in production_planner_service().events_of_post(
        tenant_id=tenant_id, post_id=draft_id
    ):
        post = planned.post
        actions = event_actions(
            status=planned.event.status,
            approval=post.approval.value if post is not None else None,
            lifecycle=post.lifecycle_status if post is not None else None,
        )
        if actions.can_modify and not planned.expired:
            found.append((str(planned.event.id), planned.event.scheduled_at))
            review = post is not None and _draft_pending(post)  # as `event_detail`
    first = next_live_event(found)
    if first is None:
        return ""
    zone = ZoneInfo(view_zone(tenant_id, ""))
    href = scheduled_event_href(first[0], first[1].astimezone(zone).date())
    return href.partition("&")[0] if review else href


def event_detail(tenant_id: UUID, event_id: str, tz_override: str = "") -> EventDetailVM:
    planned = production_planner_service().get(
        tenant_id=tenant_id, event_id=_uuid(event_id, UnknownEvent)
    )
    event, post = planned.event, planned.post
    tz_name = view_zone(tenant_id, tz_override)
    local = event.scheduled_at.astimezone(ZoneInfo(tz_name))
    index, _ = _connection_index(tenant_id)
    platform, account = index.get(str(event.connection_id), ("", "Cuenta desconocida"))
    # Same function the calendar card uses (`planner_vm.event_readiness`), over the same
    # `PostSummary` verdict — card and dialog cannot disagree.
    ready = event_readiness(
        status=event.status,
        approval=post.approval.value if post is not None else None,
        is_publishable=post.is_publishable if post is not None else False,
        reason=post.unpublishable_reason if post is not None else "",
    )
    s_label, s_tone = status_label(
        event.status,
        pending=is_pending(event.status, post.approval.value if post is not None else None),
        expired=planned.expired,
    )
    actions = event_actions(
        status=event.status,
        approval=post.approval.value if post is not None else None,
        lifecycle=post.lifecycle_status if post is not None else None,
    )
    return EventDetailVM(
        video_note=_video_note(tenant_id, planned, post, ZoneInfo(tz_name)),
        images_seen=post.images_seen if post is not None else "",
        style_notes=tuple(map(_on_the_panel, post.style_notes)) if post is not None else (),
        final_review=post is not None and _draft_pending(post),
        event_id=str(event.id),
        post_id=str(event.post_id),
        title=post.title if post is not None else "Publicación no disponible",
        caption_excerpt=post.caption_excerpt if post is not None else "",
        thumbnail_url=(
            (_thumbnail_url(tenant_id, post.thumbnail_url) or "") if post is not None else ""
        ),
        category_label=category_label(
            post.category if post is not None else None,
            post.asset_count if post is not None else 0,
        ),
        # m-25019224: an own upload has no content type that means anything to the owner
        content_type_label=(
            content_type_label(_about(post))
            if post is not None and post.content_kind != OWN_MEDIA_KIND
            else ""
        ),
        approval_label=ready.label,
        approval_tone=ready.tone,
        approved=post is not None and post.approval.value == "approved",
        status_label=s_label,
        status_tone=s_tone,
        when_label=(
            f"{date_label(local.date())} · {time_label_12h(local)}"
            f" · Hora de {tz_option(tz_name, event.scheduled_at).city}"
        ),
        platform=platform,
        account_label=account,
        revision=event.revision,
        can_modify=actions.can_modify,
        can_reject_post=actions.can_reject_post,
        can_remove_rejected=actions.can_remove_rejected,
        detail_href=post.detail_href if post is not None else "",
        publish_note=ready.note,
        expired=planned.expired,
        video_url=_video_url(tenant_id, post.video_object_key if post is not None else None),
        local_date=local.date().isoformat(),
        local_time=local.strftime("%H:%M"),
        tz_name=tz_name,
        connection_id=str(event.connection_id),
        tags=[_tag_vm(t) for t in planned.tags],
        tag_ids=[str(t.id) for t in planned.tags],
        output_port=event.output_port or "",
        output_label=output_label(event.output_port),
        destination=(dest := event_destination(event, post)),
        destination_label=DESTINATION_LABELS.get(dest, ""),
        goals=goal_labels(event.goals),
        goal_keys=list(event.goals),
        went_out=event.status == "published",
        permalink=instagram_link(
            event.status,
            _permalinks(tenant_id, (event.publish_attempt_id,)).get(event.publish_attempt_id)
            if event.status == "published" and event.publish_attempt_id is not None
            else None,
        ),
        **_detail_kind(post, event.output_port),
        **_campaign_fields(post),
    )


def _video_note(
    tenant_id: UUID, planned: PlannedEvent, post: PostSummary | None, zone: ZoneInfo
) -> str:
    """m-25419928: what the event's panel says while its video final is on its way or was
    lost — the card's own words, never «reschedule» nor «goes out once ready»; "" else."""
    if post is None or planned.event.status != "scheduled":
        return ""
    video = _video_state(tenant_id, post)
    if video is None or not (video.no_final or video.state in ("rendering", "final_scheduled")):
        return ""
    card = _card_input(planned, video_states={str(planned.event.post_id): video})
    return build_card(card, zone=zone, connections={}).readiness_note


def _detail_kind(post: PostSummary | None, output_port: str | None) -> dict[str, str]:
    """What the event's content IS (Imagen / Video / Carrusel) for the panel's chip."""
    if post is None:
        return {}
    types = post.media_types
    if output_port:
        output = next((o for o in post.outputs if o.port == output_port), None)
        types = output.media_types if output is not None else ()
    key, label, _icon = post_kind(types, category=post.category or "")
    return {"kind": key, "kind_label": label}
