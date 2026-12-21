"""Tenant-bound source reads and independently committed write-ahead upload claims."""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID, uuid4

from qualify_shared.db.session import tenant_session
from qualify_shared.objects.keys import require_tenant_object
from sqlalchemy import text

from qualify_api.ads.carousel import CARD_COUNT, MAX_CARDS, CarouselCard, CarouselSource
from qualify_api.ads.client import MarketingSettings
from qualify_api.ads.unpublished import (
    STORY_PIPELINE,
    STORY_VIDEO_PIPELINE,
    UPLOAD_UNCERTAIN,
    ImageAdForm,
    ImageSelection,
    ImageSource,
    StoryAdExists,
    UnpublishedUnavailable,
    VideoSelection,
    recipe_hash,
)
from qualify_api.catalog.models import MEDIA_TYPE_IMAGE
from qualify_api.catalog.service import CatalogService, UnknownProduct
from qualify_api.connections.ad_accounts import _connection, _permission_reason
from qualify_api.creative.media import LocalMediaStore, owned_by
from qualify_api.creative.pieces import top_level_piece
from qualify_api.tenancy.acting import require_acting_member

CHANGED = "La pieza o la cuenta cambió. Vuelve a preparar el anuncio."
# A send claim idle this long lost its process (crash between claim and settle): it becomes
# `unknown`, never re-sent. Must match the 0161 trigger.
STALE_CLAIM_MINUTES = 30
# m-25130283: «publicada» = Qualify has a published Instagram attempt for this piece
# (`content_drafts.published_media_id` is never written). Its media id is not required: a
# confirmed publish whose id lookup failed is still live (QUA-111). Expects the piece
# as `d` and a boolean `:story` bind: a story ad is always a new 9:16 creative (epic D1), so
# the story path skips the check. A story uploaded by hand («Abrir en Instagram») leaves no
# attempt: unpublished.
NOT_PUBLISHED_BY_QUALIFY = """(CAST(:story AS boolean) OR NOT EXISTS (SELECT 1
  FROM calendar_events pe
  JOIN publish_attempts pa ON pa.id=pe.publish_attempt_id AND pa.tenant_id=pe.tenant_id
  JOIN social_connections pc ON pc.id=pa.connection_id AND pc.tenant_id=pa.tenant_id
    AND pc.platform='instagram'
  WHERE pe.post_id=d.id AND pe.tenant_id=d.tenant_id
    AND pa.status='published'))"""

# N3 (m-25142902): a story ad of a piece = its story recipes. The newest per piece, with
# the paused campaign it led to (None while still being prepared).
STORY_PIPELINES = [STORY_PIPELINE, STORY_VIDEO_PIPELINE]
# Founder/coordinator 2026-11-27: an attempt counts only if it left something at Meta (a
# campaign step sent or created). One still being prepared counts during its preview window,
# so two phones at once still meet; a failed one that created nothing stops counting then.
PREPARING_MINUTES = 10
STORY_AD_COUNTS = f"""(EXISTS(SELECT 1 FROM ad_promotion_steps s
    WHERE s.promotion_id=u.promotion_id AND s.tenant_id=u.tenant_id
      AND s.state IN ('in_flight','completed'))
  OR u.approved_at > now() - interval '{PREPARING_MINUTES} minutes')"""
_STORY_ADS = text(f"""SELECT DISTINCT ON (draft_id) draft_id,id,promotion_id
FROM ad_unpublished_sources u WHERE draft_id=ANY(:drafts) AND source->>'pipeline'=ANY(:pipelines)
  AND {STORY_AD_COUNTS}
ORDER BY draft_id,approved_at DESC,id DESC""")


def story_ads(tenant: UUID, draft_ids: list[UUID]) -> dict[UUID, tuple[UUID, UUID | None]]:
    """{piece: (newest story recipe, its promotion or None)} for the pieces that have one."""
    if not draft_ids:
        return {}
    with tenant_session(tenant) as session:
        rows = session.execute(_STORY_ADS, {"drafts": draft_ids, "pipelines": STORY_PIPELINES})
        return {row.draft_id: (row.id, row.promotion_id) for row in rows}


def load_image_source(
    tenant: UUID,
    draft: UUID,
    account: UUID,
    feed_asset: UUID | None,
    vertical_asset: UUID,
    thumbnails: tuple[UUID | None, UUID | None] = (None, None),
) -> ImageSource:
    """Two images, or two MP4 videos each with the explicit cover image the owner chose.
    `feed_asset=None` loads a story ad (m-25026350): only the 9:16 asset and its cover."""
    require_acting_member(tenant)
    with tenant_session(tenant, independent=True) as session:
        row = (
            session.execute(
                text(f"""SELECT d.id,d.brand_id,d.active_version_id,d.revision,
              a.connection_id,a.ad_account_id,a.currency,a.timezone_name,a.credential_version,
              c.external_account_id,c.linked_page_id
            FROM content_drafts d JOIN piece_versions v ON v.id=d.active_version_id
              AND v.tenant_id=d.tenant_id AND v.draft_id=d.id AND v.status='active'
            JOIN ad_accounts a ON a.brand_id=d.brand_id AND a.tenant_id=d.tenant_id
            JOIN social_connections c ON c.id=a.connection_id AND c.tenant_id=d.tenant_id
              AND c.brand_id=d.brand_id
            WHERE d.id=:draft AND a.id=:account AND a.selected AND a.available
              AND a.credential_version=c.current_credential_version AND c.status='active'
              AND c.purged_at IS NULL AND c.purge_started_at IS NULL
              AND d.status='approved' AND d.approved_revision=d.revision
              AND {NOT_PUBLISHED_BY_QUALIFY} AND {top_level_piece("d")}
              AND d.media_purged_at IS NULL AND d.media_objects_pending_at IS NULL
              AND d.part_removed_at IS NULL FOR SHARE OF d,v,a,c"""),
                {"draft": draft, "account": account, "story": feed_asset is None},
            )
            .mappings()
            .first()
        )
        if row is None or _permission_reason(_connection(session, row["connection_id"])):
            raise UnpublishedUnavailable(CHANGED)

        def asset(asset_id: UUID, media_type: str, as_cover: bool = False) -> dict:
            values = {
                "id": asset_id,
                "draft": draft,
                "version": row["active_version_id"],
                "media": media_type,
            }
            found = (
                session.execute(
                    text("""SELECT id,object_key,content_type,width,height FROM image_assets
                  WHERE id=:id AND draft_id=:draft AND version_id=:version
                    AND media_type=:media AND object_key IS NOT NULL FOR SHARE"""),
                    values,
                )
                .mappings()
                .first()
            )
            if found is None and as_cover:
                # N1 (m-25142900): the automatic cover of one of the version's videos, only
                # as a video's cover and only while that video keeps the file it came from.
                # Never updated, deleted only with its video, whose row is already FOR SHARE
                # (qualify_app has no UPDATE here, which FOR SHARE would need).
                found = (
                    session.execute(
                        text("""SELECT c.id,c.object_key,c.content_type,c.width,c.height
                      FROM piece_story_covers c JOIN image_assets v ON v.id=c.source_asset_id
                        AND v.tenant_id=c.tenant_id AND v.object_key=c.source_object_key
                      WHERE c.id=:id AND c.draft_id=:draft AND c.version_id=:version
                        AND c.object_key IS NOT NULL"""),
                        values,
                    )
                    .mappings()
                    .first()
                )
            if found is None:
                raise UnpublishedUnavailable(
                    "Elige archivos finales de la versión actual de la pieza."
                )
            require_tenant_object(tenant, found["object_key"])
            return dict(found)

        def image(asset_id: UUID, as_cover: bool = False) -> ImageSelection:
            found = asset(asset_id, "image", as_cover)
            return ImageSelection(
                asset_id,
                found["object_key"],
                found["content_type"],
                found["width"],
                found["height"],
            )

        selections: list[ImageSelection | VideoSelection | None] = []
        for asset_id, cover in zip((feed_asset, vertical_asset), thumbnails, strict=True):
            if asset_id is None:
                if cover is not None:
                    raise UnpublishedUnavailable(
                        "Esta historia lleva un solo archivo; quita la portada del formato que "
                        "no usas."
                    )
                selections.append(None)
                continue
            kind = session.scalar(
                text("SELECT media_type FROM image_assets WHERE id=:id AND draft_id=:draft"),
                {"id": asset_id, "draft": draft},
            )
            if kind == "video":
                found = asset(asset_id, "video")
                selections.append(
                    VideoSelection(
                        asset_id,
                        found["object_key"],
                        found["content_type"],
                        found["width"],
                        found["height"],
                        None if cover is None else image(cover, as_cover=True),
                    )
                )
            elif cover is not None:
                raise UnpublishedUnavailable("Solo los videos llevan portada.")
            else:
                selections.append(image(asset_id))
        source = ImageSource(
            tenant,
            draft,
            row["brand_id"],
            row["active_version_id"],
            row["revision"],
            account,
            row["connection_id"],
            row["credential_version"],
            row["ad_account_id"],
            row["external_account_id"],
            row["linked_page_id"],
            row["currency"],
            row["timezone_name"],
            *selections,
        )
        source.snapshot()
        _require_cop(source)
        return source


def load_carousel_source(
    tenant: UUID, account: UUID, cards: tuple[tuple[UUID, str], ...]
) -> CarouselSource:
    """`cards` = (product id, HTTPS link) in the owner's order. Each product is read through
    the Catálogo's own door under the tenant's RLS and must be an active product of the
    ad account's brand with a photo; its primary photo, name and price come from there."""
    require_acting_member(tenant)
    if not isinstance(cards, tuple) or len(cards) > MAX_CARDS:
        raise UnpublishedUnavailable(CARD_COUNT)
    with tenant_session(tenant, independent=True) as session:
        row = (
            session.execute(
                text("""SELECT a.brand_id,a.connection_id,a.ad_account_id,a.currency,
              a.timezone_name,a.credential_version,c.external_account_id,c.linked_page_id
            FROM ad_accounts a JOIN social_connections c ON c.id=a.connection_id
              AND c.tenant_id=a.tenant_id AND c.brand_id=a.brand_id
            WHERE a.id=:account AND a.selected AND a.available
              AND a.credential_version=c.current_credential_version AND c.status='active'
              AND c.purged_at IS NULL AND c.purge_started_at IS NULL"""),
                {"account": account},
            )
            .mappings()
            .first()
        )
        if row is None or _permission_reason(_connection(session, row["connection_id"])):
            raise UnpublishedUnavailable(CHANGED)
    # The store is never touched by `get_product`; the Catálogo only needs one to exist.
    catalog = CatalogService(store=LocalMediaStore(_media_root()))
    loaded: list[CarouselCard] = []
    for product_id, link in cards:
        try:
            product = catalog.get_product(tenant_id=tenant, product_id=product_id)
        except UnknownProduct:
            product = None
        if product is None or product.brand_id != row["brand_id"] or not product.is_active:
            raise UnpublishedUnavailable(
                "Uno de los productos ya no está en tu Catálogo. Vuelve a elegirlos."
            )
        photos = [m for m in product.media if m.media_type == MEDIA_TYPE_IMAGE]
        photo = next((m for m in photos if m.is_primary), photos[0] if photos else None)
        if photo is None:
            raise UnpublishedUnavailable(
                f"«{product.name}» no tiene foto. Agrégale una en tu Catálogo."
            )
        if not owned_by(tenant, photo.object_key):
            raise UnpublishedUnavailable(CHANGED)
        loaded.append(
            CarouselCard(
                product.id,
                product.name,
                product.price_label,
                link,
                ImageSelection(
                    photo.id, photo.object_key, photo.content_type, photo.width, photo.height
                ),
            )
        )
    source = CarouselSource(
        tenant,
        row["brand_id"],
        account,
        row["connection_id"],
        row["credential_version"],
        row["ad_account_id"],
        row["external_account_id"],
        row["linked_page_id"],
        row["currency"],
        row["timezone_name"],
        tuple(loaded),
    )
    source.snapshot()
    _require_cop(source)
    return source


def carousel_cards(source: CarouselSource | dict) -> tuple[tuple[UUID, str], ...]:
    """The (product, link) inputs of a source or of its stored snapshot."""
    if isinstance(source, CarouselSource):
        return tuple((card.product_id, card.link_url) for card in source.cards)
    return tuple((UUID(card["product_id"]), card["link_url"]) for card in source["cards"])


def _media_root() -> Any:
    from qualify_api.creative.composition import media_root  # noqa: PLC0415 - heavy module

    return media_root()


def _require_cop(source: ImageSource | CarouselSource) -> None:
    if source.currency != "COP" or any(
        not isinstance(value, str) or not value.isascii() or not value.isdigit()
        for value in (source.meta_account_id, source.instagram_id, source.page_id)
    ):
        raise UnpublishedUnavailable(
            "Revisa la cuenta y la página conectadas. "
            "Por ahora, estos anuncios solo admiten pesos colombianos."
        )


def thumbnails(source: ImageSource | dict) -> tuple[UUID | None, UUID | None]:
    """The explicit covers of a source or of its stored snapshot (None for images)."""
    if isinstance(source, ImageSource):
        feed, vertical = (
            item.thumbnail.asset_id if isinstance(item, VideoSelection) and item.thumbnail else None
            for item in (source.feed, source.vertical)
        )
        return feed, vertical
    feed, vertical = (
        UUID(source[key]["thumbnail"]["asset_id"]) if (source[key] or {}).get("thumbnail") else None
        for key in ("feed", "vertical")
    )
    return feed, vertical


def guard_source(source: ImageSource | CarouselSource) -> None:
    if isinstance(source, CarouselSource):
        if load_carousel_source(source.tenant_id, source.account_id, carousel_cards(source)) != (
            source
        ):
            raise UnpublishedUnavailable(CHANGED)
        return
    current = load_image_source(
        source.tenant_id,
        source.draft_id,
        source.account_id,
        source.feed and source.feed.asset_id,
        source.vertical.asset_id,
        thumbnails(source),
    )
    if current != source:
        raise UnpublishedUnavailable(CHANGED)


def _refuse_duplicate_story(session: Any, draft: UUID, key: UUID, seen: tuple[UUID, ...]) -> None:
    """Race-safe (two phones at once): the piece's lock is held until this transaction
    commits its recipe, so the second caller sees the first one's. A retry of the same
    request key (a video Meta is still processing) is never a duplicate. `seen`: recipe ids
    the owner was warned about and request keys of their own session; only a story recipe
    newer than all of them is a duplicate."""
    session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:lock, 0))"),
        {"lock": f"ad-story:{draft}"},
    )
    newer = (
        session.execute(
            text(f"""SELECT id,promotion_id FROM ad_unpublished_sources u
          WHERE draft_id=:draft AND source->>'pipeline'=ANY(:pipelines) AND {STORY_AD_COUNTS}
            AND NOT EXISTS(SELECT 1 FROM ad_unpublished_sources WHERE request_key=:key)
            AND approved_at > COALESCE((SELECT max(approved_at) FROM ad_unpublished_sources
              WHERE draft_id=:draft AND (id=ANY(CAST(:seen AS uuid[]))
                OR request_key=ANY(CAST(:seen AS uuid[])))), '-infinity')
          ORDER BY approved_at DESC,id DESC LIMIT 1"""),
            {"draft": draft, "pipelines": STORY_PIPELINES, "key": key, "seen": list(seen)},
        )
        .mappings()
        .first()
    )
    if newer is not None:
        raise StoryAdExists(newer["id"], newer["promotion_id"])


class UnpublishedRepository:
    def approve(
        self,
        source: ImageSource | CarouselSource,
        form: ImageAdForm,
        actor: UUID,
        key: UUID,
        seen: tuple[UUID, ...] = (),
    ) -> dict:
        """`seen` (story ads only): what the owner already knows of — see
        `_refuse_duplicate_story`."""
        guard_source(source)
        digest = recipe_hash(source, form, actor)
        with tenant_session(source.tenant_id, independent=True) as session:
            if isinstance(source, ImageSource) and source.is_story:
                _refuse_duplicate_story(session, source.draft_id, key, seen)
            session.execute(
                text("""INSERT INTO ad_unpublished_sources
              (tenant_id,brand_id,connection_id,ad_account_id,draft_id,request_key,request_hash,
               source,form,approved_by,pipeline_version) VALUES
              (:tenant,:brand,:connection,:account,:draft,:key,:hash,CAST(:source AS jsonb),
               CAST(:form AS jsonb),:actor,:pipeline)
              ON CONFLICT(tenant_id,request_key) DO NOTHING"""),
                {
                    "tenant": source.tenant_id,
                    "brand": source.brand_id,
                    "connection": source.connection_id,
                    "account": source.account_id,
                    "draft": source.draft_id,
                    "key": key,
                    "hash": digest,
                    "source": json.dumps(source.snapshot()),
                    "pipeline": source.snapshot()["pipeline"],
                    "form": json.dumps(form.snapshot()),
                    "actor": actor,
                },
            )
            saved = dict(
                session.execute(
                    text("SELECT * FROM ad_unpublished_sources WHERE request_key=:key"),
                    {"key": key},
                )
                .mappings()
                .one()
            )
            if saved["request_hash"] != digest:
                raise UnpublishedUnavailable("Esta solicitud ya corresponde a otra aprobación.")
            return saved

    def recipe(self, tenant: UUID, recipe_id: UUID) -> dict[str, Any]:
        require_acting_member(tenant)
        with tenant_session(tenant, independent=True) as session:
            row = (
                session.execute(
                    text("SELECT * FROM ad_unpublished_sources WHERE id=:id"), {"id": recipe_id}
                )
                .mappings()
                .first()
            )
            if row is None:
                raise UnpublishedUnavailable(CHANGED)
            return dict(row)

    def link(self, tenant: UUID, recipe_id: UUID, promotion_id: UUID) -> None:
        with tenant_session(tenant, independent=True) as session:
            result = session.execute(
                text("""UPDATE ad_unpublished_sources SET promotion_id=:promotion
              WHERE id=:id AND (promotion_id IS NULL OR promotion_id=:promotion)"""),
                {"promotion": promotion_id, "id": recipe_id},
            )
            if result.rowcount != 1:
                raise UnpublishedUnavailable(CHANGED)

    def claim_upload(
        self, source: ImageSource | CarouselSource, asset: ImageSelection, digest: str
    ) -> tuple[dict, bool]:
        claim = uuid4()
        params = {
            "id": claim,
            "tenant": source.tenant_id,
            "account": source.account_id,
            "connection": source.connection_id,
            "version": source.credential_version,
            "asset": asset.asset_id,
            "digest": digest,
            "api": MarketingSettings.from_env().api_version,
        }
        with tenant_session(source.tenant_id, independent=True) as session:
            inserted = session.scalar(
                text("""INSERT INTO ad_unpublished_uploads
              (id,tenant_id,ad_account_id,connection_id,credential_version,asset_id,digest,api_version)
              VALUES(:id,:tenant,:account,:connection,:version,:asset,:digest,:api)
              ON CONFLICT DO NOTHING RETURNING id"""),
                params,
            )
            row = (
                session.execute(
                    text("""SELECT * FROM ad_unpublished_uploads
              WHERE ad_account_id=:account AND credential_version=:version
                AND asset_id=:asset AND digest=:digest"""),
                    params,
                )
                .mappings()
                .one()
            )
            return dict(row), inserted == claim

    def finish_upload(self, tenant: UUID, upload_id: UUID, image_hash: str | None) -> None:
        with tenant_session(tenant, independent=True) as session:
            changed = session.execute(
                text("""UPDATE ad_unpublished_uploads
              SET state=:state,image_hash=:hash WHERE id=:id AND state='creating'"""),
                {
                    "state": "created" if image_hash else "unknown",
                    "hash": image_hash,
                    "id": upload_id,
                },
            )
            if changed.rowcount != 1:
                raise UnpublishedUnavailable(
                    "No pudimos confirmar la carga en Meta. "
                    "Pide ayuda para revisarla antes de continuar.",
                    reason=UPLOAD_UNCERTAIN,
                )

    def claim_video(
        self, source: ImageSource, asset: VideoSelection, digest: str, size: int
    ) -> tuple[dict, UUID | None]:
        """Record the measured video, then take the single send claim (committed before any
        POST). Returns the row and the claim token, or None when this caller did not get it."""
        params = {
            "tenant": source.tenant_id,
            "account": source.account_id,
            "connection": source.connection_id,
            "version": source.credential_version,
            "asset": asset.asset_id,
            "digest": digest,
            "size": size,
            "api": MarketingSettings.from_env().api_version,
            "token": uuid4(),
        }
        identity = """ad_account_id=:account AND credential_version=:version
                AND asset_id=:asset AND digest=:digest"""
        with tenant_session(source.tenant_id, independent=True) as session:
            session.execute(
                text("""INSERT INTO ad_unpublished_videos
              (tenant_id,ad_account_id,connection_id,credential_version,asset_id,digest,
               size_bytes,api_version)
              VALUES(:tenant,:account,:connection,:version,:asset,:digest,:size,:api)
              ON CONFLICT DO NOTHING"""),
                params,
            )
            session.execute(
                text(f"""UPDATE ad_unpublished_videos
              SET state='unknown',claim_token=NULL,detail='stale claim',updated_at=now()
              WHERE {identity} AND state='submitting'
                AND updated_at < now() - make_interval(mins => :stale)"""),
                params | {"stale": STALE_CLAIM_MINUTES},
            )
            claimed = (
                session.execute(
                    text(f"""UPDATE ad_unpublished_videos
              SET state='submitting',claim_token=:token,updated_at=now()
              WHERE {identity} AND state='ready' RETURNING *"""),
                    params,
                )
                .mappings()
                .first()
            )
            if claimed is not None:
                return dict(claimed), params["token"]
            row = session.execute(
                text(f"SELECT * FROM ad_unpublished_videos WHERE {identity}"), params
            )
            return dict(row.mappings().one()), None

    def video_named(self, tenant: UUID, row_id: UUID, token: UUID, video_id: str) -> None:
        self._video(
            tenant,
            "video_id=:video",
            "state='submitting' AND claim_token=:token AND video_id IS NULL",
            {"id": row_id, "token": token, "video": video_id},
        )

    def finish_video(
        self, tenant: UUID, row_id: UUID, token: UUID, state: str, detail: str | None = None
    ) -> None:
        """Settle this caller's claim: processing, unknown, failed, or back to ready when
        the fence refused before anything was sent."""
        self._video(
            tenant,
            "state=:state,detail=:detail,claim_token=NULL",
            "state='submitting' AND claim_token=:token",
            {"id": row_id, "token": token, "state": state, "detail": detail},
        )

    def video_checked(self, tenant: UUID, row_id: UUID, state: str) -> None:
        """Record one status read of a processing video (processing/ready_remote/failed)."""
        self._video(
            tenant,
            "state=:state,checked_at=now()",
            "state='processing'",
            {"id": row_id, "state": state},
        )

    def _video(self, tenant: UUID, assign: str, where: str, params: dict) -> None:
        with tenant_session(tenant, independent=True) as session:
            changed = session.execute(
                text(
                    f"UPDATE ad_unpublished_videos SET {assign},updated_at=now() "
                    f"WHERE id=:id AND {where}"
                ),
                params,
            )
            if changed.rowcount != 1:
                raise UnpublishedUnavailable(
                    "No pudimos confirmar la carga del video en Meta. "
                    "Pide ayuda para revisarla antes de continuar.",
                    reason=UPLOAD_UNCERTAIN,
                )
