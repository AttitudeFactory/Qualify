"""The database side of «El estilo de tu marca» (m-25042545). Blocking calls: the state runs
them off-thread. Reads and writes go through `qualify_api.creative.brand_style`."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from qualify_api.auth.business import open_business
from qualify_api.catalog.business_media_models import BusinessMedia
from qualify_api.creative import brand_style
from qualify_api.creative.brand_style_models import BrandStyleAssetRef
from qualify_shared.db.session import tenant_session
from sqlalchemy import select

from . import inbox_provider
from .brand_style_vm import style_rows
from .catalog_gallery_vm import StyleImageVM, build_style_images
from .creative_provider import default_brand_id
from .r2_media import issue_view_path

#: `brand_style_versions.schema_version` of a style that was loaded, not proposed.
OWN_SCHEMA = "ported_v0"


def load_styles(tenant_id: UUID) -> tuple[dict[str, str], list[dict[str, str]]]:
    """(the style in use, the previous ones) of the business's brand; ({}, []) with none."""
    brand_id = default_brand_id(tenant_id)
    if brand_id is None:
        return {}, []
    history = brand_style.style_history(tenant_id=tenant_id, brand_id=brand_id)
    if not history:
        return {}, []
    zone = inbox_provider.tenant_zone(tenant_id)
    return style_rows(history, zone, datetime.now(UTC).astimezone(zone).date())


def load_style_images(tenant_id: UUID, version_id: UUID) -> list[StyleImageVM]:
    """The Galería images this version of the business's brand draws (m-25389266)."""
    brand_id = default_brand_id(tenant_id)
    if brand_id is None:
        return []
    with tenant_session(tenant_id) as session:
        media = session.execute(
            select(BusinessMedia.object_key)
            .join(BrandStyleAssetRef, BrandStyleAssetRef.business_media_id == BusinessMedia.id)
            .where(
                BrandStyleAssetRef.brand_id == brand_id,
                BrandStyleAssetRef.style_version_id == version_id,
                BusinessMedia.brand_id == brand_id,
                BusinessMedia.deleted_at.is_(None),
            )
            .order_by(BusinessMedia.position, BusinessMedia.created_at, BusinessMedia.id)
        ).all()
    return build_style_images(media, lambda key, kind: issue_view_path(tenant_id, key, kind))


def is_own_style(active: brand_style.ActiveStyle) -> bool:
    """The brand's own style, loaded by hand: others are prepared only when the owner asks for
    them (m-25389267)."""
    return active.schema_version == OWN_SCHEMA


def go_back(tenant_id: UUID, version_id: UUID, *, request_key: str, auth_user_id: str) -> None:
    """Makes a previously used style the brand's again; one already in use (another tab)
    records nothing. Only a style in the brand's own history can be chosen. Returning does
    not say the style is in use (a repeated `request_key` moves nothing): read again."""
    brand_id = default_brand_id(tenant_id)
    if brand_id is None:
        raise brand_style.StyleVersionNotFound(str(version_id))
    history = brand_style.style_history(tenant_id=tenant_id, brand_id=brand_id)
    if version_id not in {line.version_id for line in history}:
        raise brand_style.StyleVersionNotFound(str(version_id))
    # the log names the local user (`users.id`), not the provider's id of the login
    actor = open_business(UUID(auth_user_id), tenant_id).user_id if auth_user_id else None
    brand_style.activate(
        tenant_id=tenant_id,
        brand_id=brand_id,
        version_id=version_id,
        kind="rollback",
        request_key=request_key,
        actor_user_id=actor,
        skip_if_active=True,
    )
