"""An approved, unpublished piece as a promotion source (m-24828982).

The read only proposes; `UnpublishedImageService` re-reads and validates everything
(version, account, sizes, durations) before any call to Meta.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime
from types import SimpleNamespace
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from qualify_api.ads.story_readiness import StoryBlock, files_block
from qualify_api.ads.unpublished import ImageAdForm
from qualify_api.ads.unpublished_repository import NOT_PUBLISHED_BY_QUALIFY
from qualify_api.ads.wizard import _saved_ad_destination
from qualify_api.creative.pieces import top_level_piece
from qualify_api.creative.story_covers import (
    COVER_STATES,
    PIECE_FILES,
    cover_wait,
    recently_approved,
)
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from .ad_enhancements_provider import load_policy
from .ad_enhancements_vm import BrandEnhancementsVM
from .ad_health_provider import account_health_for, refresh_health
from .catalog_provider import list_products
from .promotion_vm import (
    CAROUSEL_MIN,
    STORY_COP_ONLY,
    AdMediaVM,
    CarouselProductVM,
    PromotionDraftVM,
    PromotionResultVM,
    PromotionReviewVM,
    PromotionSourceVM,
    budget_minor,
    budget_money,
    local_datetime,
    promotion_result,
)
from .r2_media import issue_view_path

logger = logging.getLogger(__name__)

ENHANCEMENTS_ON = (
    "Desactiva las mejoras automáticas de esta marca en Tu marca antes de anunciar esta pieza."
)
FEED, VERTICAL = (4, 5), (9, 16)

_PIECE = text(f"""SELECT d.brand_id,d.active_version_id,COALESCE(v.edited_copy,v.copy) AS ad_copy
FROM content_drafts d JOIN piece_versions pv ON pv.id=d.active_version_id
  AND pv.tenant_id=d.tenant_id AND pv.draft_id=d.id AND pv.status='active'
LEFT JOIN copy_variants v ON v.id=d.selected_variant_id AND v.tenant_id=d.tenant_id
  AND v.draft_id=d.id
WHERE d.id=:draft AND d.status='approved' AND d.approved_revision=d.revision
  AND {NOT_PUBLISHED_BY_QUALIFY} AND {top_level_piece("d")}
  AND d.media_purged_at IS NULL AND d.media_objects_pending_at IS NULL
  AND d.part_removed_at IS NULL""")
# The unpublished-piece flow stays in pesos in the backend (unpublished_service checks COP).
UNPUBLISHED_COP_ONLY = (
    "Por ahora, «Anunciar sin publicar» solo funciona con cuentas publicitarias en pesos "
    "colombianos. Publica primero la publicación y luego promociónala desde Anuncios, o elige "
    "una cuenta en pesos colombianos en Tus redes."
)
_ACCOUNTS = text("""SELECT a.id,COALESCE(a.name,'') AS name,COALESCE(a.currency,'') AS currency,
  COALESCE(a.timezone_name,'') AS timezone_name,
  COALESCE(c.external_username,c.external_account_id) AS account_label
FROM ad_accounts a JOIN social_connections c ON c.id=a.connection_id
  AND c.tenant_id=a.tenant_id AND c.brand_id=a.brand_id
WHERE a.brand_id=:brand AND a.selected AND a.available
  AND a.credential_version=c.current_credential_version AND c.status='active'
  AND c.purged_at IS NULL AND c.purge_started_at IS NULL
ORDER BY a.id""")
# N1 (m-25142900): with the automatic covers of the piece's videos, offered as covers.
_ASSETS = text(f"""SELECT id,object_key,content_type,media_type,width,height,auto_cover
FROM {PIECE_FILES} WHERE draft_id=:draft AND version_id=:version AND object_key IS NOT NULL
ORDER BY position NULLS LAST,id""")


def _ratio(width: object, height: object, ratio: tuple[int, int]) -> bool:
    return (
        type(width) is int
        and type(height) is int
        and min(width, height) > 0
        and width * ratio[1] == height * ratio[0]
    )


def _media(tenant_id: UUID, row: dict, label: str) -> AdMediaVM:
    try:
        url = issue_view_path(tenant_id, row["object_key"], row["media_type"])
    except Exception as exc:  # noqa: BLE001 — a thumbnail is not worth failing the step
        logger.warning("unpublished media token not issued: %s", type(exc).__name__)
        url = ""
    return AdMediaVM(id=str(row["id"]), url=url, media_type=row["media_type"], label=label)


def _pick(rows: list[dict], kind: str, ratio: tuple[int, int]) -> list[dict]:
    types = {"video/mp4"} if kind == "video" else {"image/jpeg", "image/png"}
    return [
        row
        for row in rows
        if row["media_type"] == kind
        and row["content_type"] in types
        and _ratio(row["width"], row["height"], ratio)
    ]


def _read(
    tenant_id: UUID, draft_id: UUID, story: bool = False
) -> tuple[dict | None, list[dict], list[dict]]:
    """The approved piece (unpublished, unless `story`), its brand's selected ad accounts and
    its files."""
    with tenant_session(tenant_id) as session:
        piece = session.execute(_PIECE, {"draft": draft_id, "story": story}).mappings().first()
        if piece is None:
            return None, [], []
        accounts = [
            dict(row) for row in session.execute(_ACCOUNTS, {"brand": piece["brand_id"]}).mappings()
        ]
        assets = [
            dict(row)
            for row in session.execute(
                _ASSETS, {"draft": draft_id, "version": piece["active_version_id"]}
            ).mappings()
        ]
    return dict(piece), accounts, assets


def carousel_products(tenant_id: UUID, brand_id: UUID) -> list[CarouselProductVM]:
    """The brand's active products that can be a card: a photo, a name and a price.
    The backend re-reads and re-checks each one (format, brand, owner) before Meta."""
    try:
        products = list_products(tenant_id, brand_id)
    except Exception as exc:  # noqa: BLE001 — no carousel offer beats a failed step
        logger.warning("carousel products read failed: %s", type(exc).__name__)
        return []
    return [
        CarouselProductVM(
            id=row.product_id,
            name=row.name,
            price_label=row.price_label,
            photo_key=row.primary_photo_key,
        )
        for row in products
        if row.primary_photo_key and row.name.strip() and row.price_label.strip()
    ]


def story_kinds(assets: list[dict]) -> list[str]:
    """A story ad's kinds: its 9:16 images; a 9:16 video only with a 9:16 image as cover."""
    vertical_images = _pick(assets, "image", VERTICAL)
    if not vertical_images:
        return []
    photos = ["images"] if _own(vertical_images) else []  # N1: an automatic frame is no photo
    return ["videos", *photos] if _pick(assets, "video", VERTICAL) else photos


def _own(rows: list[dict]) -> list[dict]:
    """The piece's own files: without the automatic covers of its videos (m-25142900)."""
    return [row for row in rows if not row.get("auto_cover")]


def story_ad_ready(tenant_id: UUID, draft_id: UUID) -> bool:
    """«Agregar un botón con enlace» is offered only when the wizard will have a source:
    approved, a 9:16 file (with its cover for a video), an ad account. Already published by
    Qualify is fine: a story ad is always a new 9:16 creative (m-25130283, epic D1)."""
    piece, accounts, assets = _read(tenant_id, draft_id, True)
    return piece is not None and bool(accounts) and bool(story_kinds(assets))


# HIS-1 (m-25130281): `_PIECE`/`_ASSETS` for many pieces at once, built FROM them so the
# card's check and the wizard can never disagree on what qualifies.
_PIECES = text(
    _PIECE.text.replace("SELECT d.brand_id", "SELECT d.id,d.approved_at,d.brand_id", 1).replace(
        "WHERE d.id=:draft", "WHERE d.id=ANY(:drafts)", 1
    )
)
assert "ANY(:drafts)" in _PIECES.text and "SELECT d.id," in _PIECES.text
_ASSETS_MANY = text(
    _ASSETS.text.replace("SELECT id,", "SELECT draft_id,version_id,id,", 1).replace(
        "WHERE draft_id=:draft AND version_id=:version", "WHERE draft_id=ANY(:drafts)", 1
    )
)
assert "ANY(:drafts)" in _ASSETS_MANY.text and "version_id," in _ASSETS_MANY.text


def story_ads_ready(tenant_id: UUID, draft_ids: list[UUID]) -> set[UUID]:
    """`story_ad_ready` for a whole gallery in one session: the pieces the story-only ad
    can be made from."""
    return story_ad_offers(tenant_id, draft_ids)[0]


def story_ad_offers(tenant_id: UUID, draft_ids: list[UUID]) -> tuple[set[UUID], set[UUID]]:
    """(ready, cover pending): the pieces the story-only ad can be made from, and those
    that will be once N1's cover of their video is made (m-25188222) — recently approved,
    an ad account, a 9:16 video and no cover row yet. Two reads plus one per brand, and
    one more only when a recent approval waits for its cover."""
    if not draft_ids:
        return set(), set()
    with tenant_session(tenant_id) as session:
        pieces = list(session.execute(_PIECES, {"drafts": draft_ids, "story": True}).mappings())
        if not pieces:
            return set(), set()
        brands = {piece["brand_id"] for piece in pieces}
        with_accounts = {
            brand for brand in brands if session.execute(_ACCOUNTS, {"brand": brand}).first()
        }
        assets: dict[tuple[UUID, UUID], list[dict]] = {}
        ids = [piece["id"] for piece in pieces]
        for row in session.execute(_ASSETS_MANY, {"drafts": ids}).mappings():
            assets.setdefault((row["draft_id"], row["version_id"]), []).append(dict(row))
        ready, waiting = set(), {}
        for piece in pieces:
            if piece["brand_id"] not in with_accounts:
                continue
            files = assets.get((piece["id"], piece["active_version_id"]), [])
            if story_kinds(files):
                ready.add(piece["id"])
            elif recently_approved(piece["approved_at"]) and (
                files_block(files) is StoryBlock.VIDEO_WITHOUT_COVER
            ):
                waiting[piece["id"]] = piece
        states: dict[UUID, list[str]] = {piece_id: [] for piece_id in waiting}
        if waiting:
            for row in session.execute(COVER_STATES, {"drafts": list(waiting)}).mappings():
                if row["version_id"] == waiting[row["draft_id"]]["active_version_id"]:
                    states[row["draft_id"]].append(row["state"])
    pending = {
        piece_id
        for piece_id, piece in waiting.items()
        if cover_wait(states[piece_id], piece["approved_at"]) == "pending"
    }
    return ready, pending


def existing_story_ad(tenant_id: UUID, draft_id: UUID) -> tuple[str, str]:
    """N3 (m-25142902): (newest story ad of the piece, where to see it) or ("", ""). Only a
    warning: a failed read shows none, and the backend still refuses a duplicate."""
    from qualify_api.ads.unpublished_repository import story_ads  # noqa: PLC0415

    try:
        found = story_ads(tenant_id, [draft_id]).get(draft_id)
    except Exception as exc:  # noqa: BLE001 — the preparation re-checks under a lock
        logger.warning("story ad lookup failed: %s", type(exc).__name__)
        return "", ""
    return ("", "") if found is None else (str(found[0]), promotion_href(found[1]))


def promotion_href(promotion_id: UUID | None) -> str:
    """A story ad still being prepared has no campaign yet: the whole «Anuncios» list."""
    return f"/promotions/{promotion_id}" if promotion_id else "/promotions"


def unpublished_sources(
    tenant_id: UUID, draft_id: UUID, *, check_health: bool = False, story: bool = False
) -> list[PromotionSourceVM]:
    """One source per selected ad account and kind (two images, or two videos with
    their covers) of the active approved version; [] when the piece does not qualify.
    `story` (m-25026350): only the 9:16 file (and its cover) — a story-only ad."""
    piece, accounts, assets = _read(tenant_id, draft_id, story)
    if piece is None:
        return []
    feed_images, vertical_images = _pick(assets, "image", FEED), _pick(assets, "image", VERTICAL)
    feed_videos, vertical_videos = _pick(assets, "video", FEED), _pick(assets, "video", VERTICAL)
    if story:  # one 9:16 file, never a 4:5 one
        feed_images, feed_videos = [], []
        kinds = story_kinds(assets)
    else:
        kinds = []
        if feed_videos and vertical_videos and feed_images and vertical_images:
            kinds.append("videos")
        if feed_images and _own(vertical_images):
            kinds.append("images")
    if not kinds or not accounts:
        return []
    # m-25113484: a carousel of Catálogo products, offered next to the piece's own files.
    products = [] if story else carousel_products(tenant_id, piece["brand_id"])
    if len(products) >= CAROUSEL_MIN:
        kinds.append("carousel")
    copy = piece["ad_copy"] if isinstance(piece["ad_copy"], dict) else {}
    message = str(copy.get("ads_primary_text") or copy.get("caption") or "")
    headline = str(copy.get("ads_headline") or copy.get("hook") or "")[:100]
    # The same projection as a published post: link, allowlisted button, or why not.
    link, button, button_problem = _saved_ad_destination(piece["ad_copy"])
    brand = piece["brand_id"]
    try:
        policy = load_policy(tenant_id, brand)
    except Exception as exc:  # noqa: BLE001 — unknown permissions block, never assume off
        logger.warning("unpublished permissions read failed: %s", type(exc).__name__)
        policy = BrandEnhancementsVM()
    blocked = ENHANCEMENTS_ON if any(policy.values.values()) else button_problem

    def media(rows: list[dict], name: str) -> list[AdMediaVM]:
        return [_media(tenant_id, row, f"{name} {n}") for n, row in enumerate(rows, 1)]

    sources = []
    for account in accounts:
        health = (refresh_health if check_health else account_health_for)(
            tenant_id, account["id"], account["timezone_name"]
        )
        for kind in kinds:
            video, carousel = kind == "videos", kind == "carousel"
            sources.append(
                PromotionSourceVM(
                    # Stable and distinct per account and kind; never a publish attempt.
                    id=str(uuid.uuid5(account["id"], "story-" + kind if story else kind)),
                    account_label=account["account_label"],
                    caption=message,
                    account_name=account["name"],
                    currency=account["currency"],
                    default_link_url=link,
                    default_cta_type=button,
                    fix_in_piece=not any(policy.values.values()) and bool(button_problem),
                    timezone_name=account["timezone_name"],
                    unavailable_reason=blocked
                    if account["currency"] == "COP"
                    else STORY_COP_ONLY
                    if story  # HIS-2: a story ad cannot be «published first»
                    else UNPUBLISHED_COP_ONLY,
                    health=health,
                    ad_account_id=str(account["id"]),
                    enhancements=policy,
                    brand_id=str(brand),
                    media_kind=kind,
                    feed_media=[]
                    if carousel
                    else media(feed_videos if video else feed_images, "Opción"),
                    vertical_media=[]
                    if carousel
                    else media(vertical_videos if video else _own(vertical_images), "Opción"),
                    feed_covers=media(feed_images, "Portada") if video else [],
                    vertical_covers=media(vertical_images, "Portada") if video else [],
                    products=products if carousel else [],
                    default_message=message[:2200],
                    default_headline=headline,
                    story=story,
                )
            )
    return sources


def _service(carousel: bool = False):  # noqa: ANN202 — production composition, per call
    from qualify_api.ads.unpublished_service import (  # noqa: PLC0415
        CarouselAdService,
        UnpublishedImageService,
    )
    from qualify_shared.objects.config import R2Settings  # noqa: PLC0415
    from qualify_shared.objects.gate import ObjectGate  # noqa: PLC0415
    from qualify_shared.objects.s3 import R2ObjectStore  # noqa: PLC0415

    # The carousel's `confirm` re-reads its products, so both calls use its own class.
    service = CarouselAdService if carousel else UnpublishedImageService
    return service(ObjectGate(R2ObjectStore(R2Settings.from_env())))


def _id(value: str) -> UUID | None:
    return UUID(value) if value else None


def prepare_unpublished(
    tenant_id: UUID,
    draft_id: UUID,
    actor: UUID,
    form: PromotionDraftVM,
    source: PromotionSourceVM,
    timezone_name: str,
    request_key: str,
    seen: tuple[str, ...] = (),
) -> PromotionReviewVM:
    """Creates the ad paused and returns its two previews (one, 9:16, for a story ad).
    While Meta processes a video this raises; the caller repeats it with the SAME
    `request_key` (never a re-upload). `seen` (N3): the story ads of this piece the owner
    chose to repeat and this session's own request keys; a newer one raises `StoryAdExists`."""
    from .promotion_provider import safe_preview_url  # noqa: PLC0415

    if form.media_kind == "carousel":
        return _prepare_carousel(tenant_id, actor, form, source, timezone_name, request_key)
    video = form.media_kind == "videos"
    preview = asyncio.run(
        _service().prepare(
            tenant_id=tenant_id,
            draft_id=draft_id,
            ad_account_id=UUID(source.ad_account_id),
            feed_asset_id=None if form.story else UUID(form.feed_asset_id),
            vertical_asset_id=UUID(form.vertical_asset_id),
            feed_thumbnail_asset_id=_id(form.feed_cover_id) if video and not form.story else None,
            vertical_thumbnail_asset_id=_id(form.vertical_cover_id) if video else None,
            form=_form(form, timezone_name, form.headline.strip()),
            actor=actor,
            request_key=UUID(request_key),
            confirm_preparation=True,
            seen_story_ads=tuple(UUID(value) for value in seen) if form.story else (),
        )
    )
    vertical = safe_preview_url(preview.vertical_html)
    # A story ad has a single 9:16 preview; it also stands in as the main one.
    feed = vertical if form.story else safe_preview_url(preview.feed_html)
    if not feed or not vertical:
        raise ValueError("unsafe or unavailable unpublished preview")
    return _review(preview, feed, vertical, form, timezone_name)


def _form(form: PromotionDraftVM, timezone_name: str, headline: str) -> ImageAdForm:
    return ImageAdForm(
        message=form.message,
        headline=headline,
        link_url=form.link_url.strip(),
        budget_minor=budget_minor(form.budget, "COP"),
        start_time=local_datetime(form.start_local, timezone_name),
        end_time=local_datetime(form.end_local, timezone_name),
        country=form.country,
        cta_type=form.cta_type,
    )


def carousel_headline(form: PromotionDraftVM, source: PromotionSourceVM) -> str:
    """Meta never shows it (each card has its own title) but the form requires one:
    the piece's title, else the first card's product name."""
    names = {row.id: row.name for row in source.products}
    first = names.get(form.product_ids[0], "") if form.product_ids else ""
    return (form.headline.strip() or first.strip())[:100]


def _prepare_carousel(
    tenant_id: UUID,
    actor: UUID,
    form: PromotionDraftVM,
    source: PromotionSourceVM,
    timezone_name: str,
    request_key: str,
) -> PromotionReviewVM:
    """The chosen products as cards, in the tapped order; every card opens the ad's own
    page (an empty link = `form.link_url`). Only the Instagram feed preview exists."""
    from .promotion_provider import safe_preview_url  # noqa: PLC0415

    preview = asyncio.run(
        _service(carousel=True).prepare(
            tenant_id=tenant_id,
            ad_account_id=UUID(source.ad_account_id),
            products=tuple((UUID(product_id), "") for product_id in form.product_ids),
            form=_form(form, timezone_name, carousel_headline(form, source)),
            actor=actor,
            request_key=UUID(request_key),
            confirm_preparation=True,
        )
    )
    feed = safe_preview_url(preview.feed_html)
    if not feed:
        raise ValueError("unsafe or unavailable carousel preview")
    return _review(preview, feed, "", form, timezone_name)


def _review(
    preview: Any, feed: str, vertical: str, form: PromotionDraftVM, timezone_name: str
) -> PromotionReviewVM:
    expires: datetime = preview.expires_at
    return PromotionReviewVM(
        promotion_id=str(preview.promotion_id),
        review_id=str(preview.review_id),
        recipe_id=str(preview.recipe_id),
        preview_url=feed,
        vertical_preview_url=vertical,
        charge_notice="Si lo autorizas, Meta podrá cobrar hasta "
        f"{budget_money(form.budget, 'COP')} a tu método de pago.",
        expires_label=expires.astimezone(ZoneInfo(timezone_name)).strftime("%d/%m/%Y %H:%M"),
    )


def confirm_unpublished(
    tenant_id: UUID, actor: UUID, review: PromotionReviewVM, carousel: bool = False
) -> PromotionResultVM:
    status = asyncio.run(
        _service(carousel).confirm(
            tenant_id=tenant_id,
            recipe_id=UUID(review.recipe_id),
            review_id=UUID(review.review_id),
            actor=actor,
            confirm_charge=True,
        )
    )
    return promotion_result(
        SimpleNamespace(status=status, promotion_id=review.promotion_id), review.promotion_id
    )
