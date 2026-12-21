"""The writes of the brand's style (ADR 52 §2.1, §2.4; migration 0199).

- `save_version` — stores a style that ALREADY passed the validator and the render gate. The
  same document against the same schema and library returns the version already stored.
- `activate` — the only writer of the pointer: one log row and the pointer, in the caller's
  transaction, under the brand's lock. A retry with the same `request_key` returns the first
  activation and moves nothing. Going back is `kind="rollback"` to an older version.
- `set_favorite` — the owner's mark, independent of rounds.

Activating or marking a version takes its media references again and is refused
(`StyleAssetGone`) when one of them was removed. Only images are locked: a font the brand
brought (`typography.*.src`) has no table yet.

Every function takes a session opened by `tenant_session`: another business's rows match
nothing, and every read also filters by brand.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from dataclasses import dataclass
from uuid import UUID

from qualify_creative.brand_system.ported_v0 import ASSET_PREFIX
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from qualify_api.catalog.business_media_models import BusinessMedia
from qualify_api.catalog.models import MEDIA_TYPE_IMAGE, ProductMedia
from qualify_api.creative.brand_style_models import (
    BrandStyleActivation,
    BrandStyleActive,
    BrandStyleAssetRef,
    BrandStyleFavorite,
    BrandStyleVersion,
)

_FONT_ROLES = ("display", "body", "label")


class StyleVersionNotFound(LookupError):
    """No such version for this brand."""


class StyleAssetGone(ValueError):
    """The version draws a medium that is no longer there, so it cannot be used again."""

    def __init__(self, asset: str) -> None:
        super().__init__(f"the style draws a medium that is gone: {asset}")
        self.asset = asset


class RequestKeyReused(ValueError):
    """The `request_key` already activated something else."""


@dataclass(frozen=True)
class NewStyleVersion:
    """A validated and rendered style, with its provenance."""

    origin: str
    schema_version: str
    doc: dict
    pipeline_version: str
    validator_version: str
    gate_report: dict
    library_version: int | None = None
    parent_version_id: UUID | None = None
    round_id: UUID | None = None
    model_id: str | None = None
    prompt_version: str | None = None
    created_by: UUID | None = None


def doc_sha256(doc: dict) -> str:
    """Hash of the document whatever its key order (`jsonb` does not keep it)."""
    canonical = json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def save_version(
    session: Session, *, tenant_id: UUID, brand_id: UUID, version: NewStyleVersion
) -> UUID:
    """The id of the stored version (a new row, or the one that already holds this document)."""
    doc = version.doc
    sha = doc_sha256(doc)
    families = sorted({doc["typography"][role]["family"] for role in _FONT_ROLES})
    created = session.scalar(
        pg_insert(BrandStyleVersion)
        .values(
            tenant_id=tenant_id,
            brand_id=brand_id,
            origin=version.origin,
            parent_version_id=version.parent_version_id,
            round_id=version.round_id,
            schema_version=version.schema_version,
            library_version=version.library_version,
            name=doc["name"],
            style_family=doc["style_family"],
            doc=doc,
            doc_sha256=sha,
            font_families=families,
            model_id=version.model_id,
            prompt_version=version.prompt_version,
            pipeline_version=version.pipeline_version,
            validator_version=version.validator_version,
            gate_report=version.gate_report,
            created_by=version.created_by,
        )
        .on_conflict_do_nothing(constraint="uq_brand_style_versions_doc")
        .returning(BrandStyleVersion.id)
    )
    if created is not None:
        return created
    return session.scalars(
        select(BrandStyleVersion.id).where(
            BrandStyleVersion.brand_id == brand_id,
            BrandStyleVersion.schema_version == version.schema_version,
            BrandStyleVersion.library_version.is_not_distinct_from(version.library_version),
            BrandStyleVersion.doc_sha256 == sha,
        )
    ).one()


def activate(
    session: Session,
    *,
    tenant_id: UUID,
    brand_id: UUID,
    version_id: UUID,
    kind: str,
    request_key: str,
    actor_user_id: UUID | None,
) -> UUID:
    """Makes the version the brand's active one and returns the id of the log row."""
    # one activation of a brand at a time, also the first one (no pointer row to lock yet)
    session.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(f"brand-style:{brand_id}", 0)))
    )
    prior = session.scalar(
        select(BrandStyleActivation).where(
            BrandStyleActivation.tenant_id == tenant_id,
            BrandStyleActivation.request_key == request_key,
        )
    )
    if prior is not None:
        if (prior.brand_id, prior.version_id, prior.kind) != (brand_id, version_id, kind):
            raise RequestKeyReused(request_key)
        return prior.id
    version = _version(session, brand_id=brand_id, version_id=version_id)
    _reference_assets(session, version)
    pointer = session.scalar(
        select(BrandStyleActive)
        .where(BrandStyleActive.tenant_id == tenant_id, BrandStyleActive.brand_id == brand_id)
        .with_for_update()
    )
    activation = BrandStyleActivation(
        tenant_id=tenant_id,
        brand_id=brand_id,
        version_id=version_id,
        previous_version_id=None if pointer is None else pointer.version_id,
        kind=kind,
        request_key=request_key,
        actor_user_id=actor_user_id,
    )
    session.add(activation)
    session.flush()
    if pointer is None:
        session.add(
            BrandStyleActive(
                tenant_id=tenant_id,
                brand_id=brand_id,
                version_id=version_id,
                activation_id=activation.id,
            )
        )
    else:
        pointer.version_id = version_id
        pointer.activation_id = activation.id
        pointer.updated_at = func.now()
    session.flush()
    return activation.id


def set_favorite(
    session: Session,
    *,
    tenant_id: UUID,
    brand_id: UUID,
    version_id: UUID,
    favorite: bool,
    user_id: UUID | None,
) -> None:
    """Marks or unmarks the version (idempotent both ways)."""
    if not favorite:
        session.execute(
            delete(BrandStyleFavorite).where(
                BrandStyleFavorite.brand_id == brand_id,
                BrandStyleFavorite.version_id == version_id,
            )
        )
        return
    version = _version(session, brand_id=brand_id, version_id=version_id)
    _reference_assets(session, version)
    session.execute(
        pg_insert(BrandStyleFavorite)
        .values(tenant_id=tenant_id, brand_id=brand_id, version_id=version_id, created_by=user_id)
        .on_conflict_do_nothing()
    )


def _version(session: Session, *, brand_id: UUID, version_id: UUID) -> BrandStyleVersion:
    version = session.scalar(
        select(BrandStyleVersion).where(
            BrandStyleVersion.id == version_id, BrandStyleVersion.brand_id == brand_id
        )
    )
    if version is None:
        raise StyleVersionNotFound(str(version_id))
    return version


def _images(node: object) -> Iterator[str]:
    """Every `asset://` an `image` field of the document names."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "image" and isinstance(value, str) and value.startswith(ASSET_PREFIX):
                yield value
            else:
                yield from _images(value)
    elif isinstance(node, list):
        for item in node:
            yield from _images(item)


def _reference_assets(session: Session, version: BrandStyleVersion) -> None:
    """The version's media references (idempotent). Each medium is locked `FOR KEY SHARE`
    first, so «Quitar» and this cannot both win."""
    for asset in sorted(set(_images(version.doc))):
        try:
            media_id = UUID(asset.removeprefix(ASSET_PREFIX))
        except ValueError:
            raise StyleAssetGone(asset) from None
        business = session.scalar(
            select(BusinessMedia.id)
            .where(
                BusinessMedia.id == media_id,
                BusinessMedia.brand_id == version.brand_id,
                BusinessMedia.media_type == MEDIA_TYPE_IMAGE,
                BusinessMedia.deleted_at.is_(None),
            )
            .with_for_update(read=True, key_share=True)
        )
        product = None
        if business is None:
            product = session.scalar(
                select(ProductMedia.id)
                .where(
                    ProductMedia.id == media_id,
                    ProductMedia.brand_id == version.brand_id,
                    ProductMedia.media_type == MEDIA_TYPE_IMAGE,
                )
                .with_for_update(read=True, key_share=True)
            )
        if business is None and product is None:
            raise StyleAssetGone(asset)
        session.execute(
            pg_insert(BrandStyleAssetRef)
            .values(
                tenant_id=version.tenant_id,
                brand_id=version.brand_id,
                style_version_id=version.id,
                business_media_id=business,
                product_media_id=product,
            )
            .on_conflict_do_nothing(constraint="uq_brand_style_asset_refs")
        )
