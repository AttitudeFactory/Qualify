"""What drawing a piece with the brand's style reads from the database (ADR 52 §2.7,
m-25192166): which style version it uses, the business's words the recipe needs, the files the
style draws and the product's approved cutout. Reads only; `style_run` decides with them.

`style_run` asks for nothing here while `QUALIFY_BRAND_STYLE` is off."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from qualify_shared.db.session import tenant_session
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from qualify_api.catalog.business_media_models import BusinessMedia
from qualify_api.catalog.models import MEDIA_TYPE_IMAGE, BrandProduct, ProductMedia
from qualify_api.creative import models as orm
from qualify_api.creative.brand_style import (
    StyleAssetGone,
    StyleVersion,
    active_style,
    style_version,
)
from qualify_api.creative.free_design_switch import FREE_DESIGN
from qualify_api.creative.image_pipeline.style_notices import STYLE_FALLBACK_PARAM
from qualify_api.creative.product_cutouts import Cutout, ProductCutoutService

#: The queue steps of the texts of a styled piece. Fixed and negative like `LAYER_STEPS`
#: (-100…-102), so they never move the router's numbering. Each call takes the next one. A pass
#: uses two at most; the others are for the texts of an earlier pass that rest on data the owner
#: changed since.
STYLE_TEXT_STEPS = (-111, -112, -113, -114)


@dataclass(frozen=True)
class StyleFacts:
    """What the owner saved that today's layer does not read."""

    sector: str = ""
    product_description: str = ""
    currency_code: str = ""


class DbStyleContext:
    """The door `style_run` reads through; its tests pass their own."""

    def style_of(self, tenant_id: UUID, brand_id: UUID, draft_id: UUID) -> StyleVersion | None:
        """The style this generation draws with, None for today's look.

        «Pedir otra versión» keeps the look the owner is seeing: the version that piece pinned,
        in use or not; no style when it was made without one. A piece that missed its style
        (`STYLE_FALLBACK_PARAM`), one that was a free design and a new piece take the brand's
        active style."""
        with tenant_session(tenant_id) as session:
            shown = session.scalar(
                select(orm.ContentDraft.active_version_id).where(orm.ContentDraft.id == draft_id)
            )
            params = None
            if shown is not None:
                params = session.scalars(
                    select(orm.ImageAsset.params)
                    .where(orm.ImageAsset.version_id == shown)
                    .order_by(orm.ImageAsset.position)
                    .limit(1)
                ).first()
            pinned = self._pinned(session, draft_id) if shown is not None else None
        if pinned is not None:
            return self.version(tenant_id, brand_id, pinned)
        free = (params or {}).get("composer") == FREE_DESIGN
        if params is not None and not free and not params.get(STYLE_FALLBACK_PARAM):
            return None
        return self.style_in_use(tenant_id, brand_id)

    def style_in_use(self, tenant_id: UUID, brand_id: UUID) -> StyleVersion | None:
        return active_style(tenant_id=tenant_id, brand_id=brand_id)

    def shows_free_design(self, tenant_id: UUID, draft_id: UUID) -> bool:
        """Whether the version of the piece the owner sees was designed freely (`free_run`)."""
        with tenant_session(tenant_id) as session:
            shown = select(orm.PieceLayer.id).join(
                orm.ContentDraft, orm.ContentDraft.active_version_id == orm.PieceLayer.version_id
            )
            return (
                session.scalar(
                    shown.where(
                        orm.ContentDraft.id == draft_id, orm.PieceLayer.layout_id == FREE_DESIGN
                    ).limit(1)
                )
                is not None
            )

    def shows_style(self, tenant_id: UUID, draft_id: UUID) -> bool:
        """Whether the version of the piece the owner sees is drawn with the brand's style."""
        with tenant_session(tenant_id) as session:
            return self._pinned(session, draft_id) is not None

    def labels(self, tenant_id: UUID, draft_id: UUID, revision: int) -> dict[str, Any] | None:
        """What the two models said of the owner's sentences in the last version before `revision`
        whose texts were written; None when the queue has none."""
        with tenant_session(tenant_id) as session:
            return session.execute(
                text("""
                    SELECT result->'labels' FROM creative_pipeline_steps
                    WHERE tenant_id=:t AND draft_id=:d AND revision < :r AND step = ANY(:steps)
                      AND jsonb_typeof(result->'labels') = 'object'
                    ORDER BY revision DESC, step LIMIT 1
                """),
                {"t": tenant_id, "d": draft_id, "r": revision, "steps": list(STYLE_TEXT_STEPS)},
            ).scalar()

    @staticmethod
    def _pinned(session: Session, draft_id: UUID) -> UUID | None:
        """The style version of the piece the owner sees, None when it has none."""
        return session.scalars(
            select(orm.PieceLayer.style_version_id)
            .join(orm.ContentDraft, orm.ContentDraft.active_version_id == orm.PieceLayer.version_id)
            .where(orm.ContentDraft.id == draft_id, orm.PieceLayer.style_version_id.is_not(None))
            .limit(1)
        ).first()

    def version(self, tenant_id: UUID, brand_id: UUID, version_id: UUID) -> StyleVersion:
        return style_version(tenant_id=tenant_id, brand_id=brand_id, version_id=version_id)

    def facts(self, tenant_id: UUID, brand_id: UUID, product_id: UUID | None) -> StyleFacts:
        from qualify_api.creative.brand_kit_store import BrandKitStore  # noqa: PLC0415
        from qualify_api.privacy.phones import strip_phones  # noqa: PLC0415

        saved = BrandKitStore().load_details(tenant_id=tenant_id, brand_id=brand_id).connect
        sector = strip_phones(str(saved.get("rubro_text") or saved.get("sector") or ""))
        product = None
        if product_id is not None:
            with tenant_session(tenant_id) as session:
                product = session.execute(
                    select(BrandProduct.description, BrandProduct.price_currency).where(
                        BrandProduct.id == product_id, BrandProduct.brand_id == brand_id
                    )
                ).one_or_none()
        return StyleFacts(sector, *(product or ("", "")))

    def descriptions(
        self, tenant_id: UUID, brand_id: UUID, product_ids: Iterable[UUID]
    ) -> Mapping[UUID, str]:
        """The description of each product that is still in the catalog."""
        with tenant_session(tenant_id) as session:
            rows = session.execute(
                select(BrandProduct.id, BrandProduct.description).where(
                    BrandProduct.brand_id == brand_id, BrandProduct.id.in_(list(product_ids))
                )
            )
            return {row.id: row.description for row in rows}

    def files(self, tenant_id: UUID, brand_id: UUID, ids: list[str]) -> Mapping[str, str]:
        """The stored file of each medium the style draws. `StyleAssetGone` when one is not
        there any more, or is not a photo of this brand (a font has no table yet)."""
        found: dict[str, str] = {}
        with tenant_session(tenant_id) as session:
            for asset in ids:
                try:
                    media_id = UUID(asset)
                except ValueError:
                    raise StyleAssetGone(asset) from None
                key = session.scalar(
                    select(BusinessMedia.object_key).where(
                        BusinessMedia.id == media_id,
                        BusinessMedia.brand_id == brand_id,
                        BusinessMedia.media_type == MEDIA_TYPE_IMAGE,
                        BusinessMedia.deleted_at.is_(None),
                    )
                ) or session.scalar(
                    select(ProductMedia.object_key).where(
                        ProductMedia.id == media_id,
                        ProductMedia.brand_id == brand_id,
                        ProductMedia.media_type == MEDIA_TYPE_IMAGE,
                    )
                )
                if not key:
                    raise StyleAssetGone(asset)
                found[asset] = key
        return found

    def cutout(self, tenant_id: UUID, brand_id: UUID, photo_key: str) -> Cutout | None:
        """The approved cutout of the catalog photo stored at `photo_key`, if any."""
        with tenant_session(tenant_id) as session:
            media_id = session.scalar(
                select(ProductMedia.id)
                .where(
                    ProductMedia.object_key == photo_key,
                    ProductMedia.brand_id == brand_id,
                    ProductMedia.media_type == MEDIA_TYPE_IMAGE,
                )
                .limit(1)
            )
        if media_id is None:
            return None
        return ProductCutoutService().approved_cutout(tenant_id, brand_id, media_id)


__all__ = ["STYLE_FALLBACK_PARAM", "DbStyleContext", "StyleFacts"]
