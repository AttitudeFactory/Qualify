"""The brand's style: its writes and reads (ADR 52 §2.1, §2.3, §2.4; migration 0201).

- `check_version` — the validator and the render gate, without writing.
- `save_version` — stores a style only after running the validator on it and checking that the
  render report passes and is about this very document. The same document against the same
  schema and library returns the version already stored.
- `activate` — the only writer of the pointer: one log row and the pointer in one
  transaction, under the brand's lock. A retry with the same `request_key` returns the first
  activation and moves nothing. Going back is `kind="rollback"` to an older version.
- `set_favorite` — the owner's mark, independent of rounds.
- `active_style` / `style_history` — which style the brand uses, and since when.
- `style_version` — any version of the brand, in use or not: the one a piece pinned.

Activating or marking a version takes its media references again and is refused
(`StyleAssetGone`) when one of them was removed. Only images are locked: a font the brand
brought (`typography.*.src`) has no table yet.

Every function takes ids and opens its own `tenant_session`: another business's rows match
nothing, and every query also filters by brand.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from qualify_creative.brand_system.compile import recipe_variants
from qualify_creative.brand_system.ported_v0 import ASSET_PREFIX
from qualify_creative.brand_system.render_gate import PieceReport, check_render
from qualify_creative.brand_system.validator import (
    VALIDATOR_VERSION,
    BrandContext,
    validate_ported_v0,
    validate_v1,
)
from qualify_shared.db.session import tenant_session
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
#: The one piece a brand may have no data for: only drawn when its hours are stored.
#: Exempt from the gate only until hours are stored: drawing it then must run the gate.
_OPTIONAL_PIECE = "hours"
#: The third image of a proposal in «Tu marca». The recipe library adds it (from `v3`), so the
#: document does not name it: a generated style must have it drawn as well.
_SHOWN_PIECE = "product_story"


class StyleVersionNotFound(LookupError):
    """No such version for this brand."""


class StyleAssetGone(ValueError):
    """The version draws a medium that is no longer there, so it cannot be used again."""

    def __init__(self, asset: str) -> None:
        super().__init__(f"the style draws a medium that is gone: {asset}")
        self.asset = asset


class RequestKeyReused(ValueError):
    """The `request_key` already activated something else."""


class StyleRefused(ValueError):
    """The document did not pass the validator or the render gate: nothing was stored."""

    def __init__(self, reasons: list[str]) -> None:
        super().__init__("; ".join(reasons))
        self.reasons = reasons


@dataclass(frozen=True)
class RenderGate:
    """What the render said about the document it drew (ADR 52 §2.3.3)."""

    #: `doc_sha256` of the document that was drawn
    doc_sha256: str
    #: the recipe library it was drawn with (None for `ported_v0`, which has its own geometry)
    library_version: int | None
    reports: Sequence[PieceReport]
    #: every piece sent to the render -> whether its data carried a price
    priced: Mapping[str, bool]


@dataclass(frozen=True)
class NewStyleVersion:
    """A style to store, with what is needed to check it and its provenance."""

    origin: str
    schema_version: str
    doc: dict
    #: what the validator needs to know about the brand
    brand: BrandContext
    render: RenderGate
    pipeline_version: str
    library_version: int | None = None
    parent_version_id: UUID | None = None
    round_id: UUID | None = None
    model_id: str | None = None
    prompt_version: str | None = None
    created_by: UUID | None = None
    #: where a hand-loaded style came from (source label, file hash, who loaded it)
    load: Mapping[str, str] | None = None


@dataclass(frozen=True)
class StyleVersion:
    """One version of the brand's style, as it was stored."""

    version_id: UUID
    name: str
    style_family: str
    schema_version: str
    library_version: int | None
    doc: dict


@dataclass(frozen=True)
class ActiveStyle(StyleVersion):
    since: datetime


@dataclass(frozen=True)
class StyleActivation:
    """One line of the brand's history."""

    activation_id: UUID
    version_id: UUID
    name: str
    kind: str
    activated_at: datetime
    #: the document's `colors`, enough to draw the style without compiling it
    colors: dict


def doc_sha256(doc: dict) -> str:
    """Hash of the document whatever its key order (`jsonb` does not keep it)."""
    canonical = json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def check_version(version: NewStyleVersion) -> str:
    """The document's hash, once it passed the validator and the render gate. A style of
    `origin="ported"` is exempt from the contrast rule (the owner's design as it is)."""
    doc, schema, library = version.doc, version.schema_version, version.library_version
    pieces = set(doc.get("recipes") or {})
    if schema == "v1" and library is not None:
        proposal, problems = validate_v1(doc, version.brand, library_version=library)
        if proposal is not None:
            pieces = set(recipe_variants(proposal, library))
    elif schema == "ported_v0" and library is None:
        _, problems = validate_ported_v0(doc, version.brand, hand_ported=version.origin == "ported")
    else:
        problems = [f"schema: {schema!r} with library {library!r} is not a known style"]
    if problems:
        raise StyleRefused(problems)
    sha = doc_sha256(doc)
    gate, needed = version.render, set(doc["recipes"]) - {_OPTIONAL_PIECE}
    if version.origin == "ai_proposal":
        needed |= pieces & {_SHOWN_PIECE}
    if gate.doc_sha256 != sha:
        raise StyleRefused(["render: the report is about another document"])
    if gate.library_version != library:
        raise StyleRefused(["render: the report was drawn with another library"])
    reasons = [f"render: {piece}: not drawn" for piece in sorted(needed - set(gate.priced))]
    reasons += [
        f"render: {piece}: not a piece of this document"
        for piece in sorted(set(gate.priced) - pieces)
    ]
    reasons += check_render(gate.reports, gate.priced, library_version=library)
    if reasons:
        raise StyleRefused(reasons)
    return sha


def save_version(*, tenant_id: UUID, brand_id: UUID, version: NewStyleVersion) -> UUID:
    """The id of the stored version (a new row, or the one that already holds this document).
    Raises `StyleRefused` before touching the database."""
    sha = check_version(version)
    with tenant_session(tenant_id) as session:
        return _insert_version(
            session, tenant_id=tenant_id, brand_id=brand_id, version=version, sha=sha
        )


def _insert_version(
    session: Session, *, tenant_id: UUID, brand_id: UUID, version: NewStyleVersion, sha: str
) -> UUID:
    doc, gate = version.doc, version.render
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
            validator_version=VALIDATOR_VERSION,
            gate_report={
                "doc_sha256": gate.doc_sha256,
                "library_version": gate.library_version,
                "priced": dict(gate.priced),
                "pieces": [report.model_dump() for report in gate.reports],
                **({"load": dict(version.load)} if version.load else {}),
            },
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
    *,
    tenant_id: UUID,
    brand_id: UUID,
    version_id: UUID,
    kind: str,
    request_key: str,
    actor_user_id: UUID | None,
    skip_if_active: bool = False,
) -> UUID | None:
    """Makes the version the brand's active one and returns the id of the log row. With
    `skip_if_active`, a version already in use records nothing and returns None."""
    with tenant_session(tenant_id) as session:
        return _activate(
            session,
            tenant_id=tenant_id,
            brand_id=brand_id,
            version_id=version_id,
            kind=kind,
            request_key=request_key,
            actor_user_id=actor_user_id,
            skip_if_active=skip_if_active,
        )


def _activate(
    session: Session,
    *,
    tenant_id: UUID,
    brand_id: UUID,
    version_id: UUID,
    kind: str,
    request_key: str,
    actor_user_id: UUID | None,
    skip_if_active: bool = False,
) -> UUID | None:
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
    if skip_if_active:
        # under the lock: two confirmations of the same style record it once
        in_use = session.scalar(
            select(BrandStyleActive.version_id).where(
                BrandStyleActive.tenant_id == tenant_id, BrandStyleActive.brand_id == brand_id
            )
        )
        if in_use == version_id:
            return None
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
    *,
    tenant_id: UUID,
    brand_id: UUID,
    version_id: UUID,
    favorite: bool,
    user_id: UUID | None,
) -> None:
    """Marks or unmarks the version (idempotent both ways)."""
    with tenant_session(tenant_id) as session:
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
            .values(
                tenant_id=tenant_id, brand_id=brand_id, version_id=version_id, created_by=user_id
            )
            .on_conflict_do_nothing()
        )


def active_style(*, tenant_id: UUID, brand_id: UUID) -> ActiveStyle | None:
    """The style the brand uses now, or None."""
    with tenant_session(tenant_id) as session:
        row = session.execute(
            select(BrandStyleVersion, BrandStyleActivation.created_at)
            .select_from(BrandStyleActive)
            .join(BrandStyleActivation, BrandStyleActivation.id == BrandStyleActive.activation_id)
            .join(BrandStyleVersion, BrandStyleVersion.id == BrandStyleActive.version_id)
            .where(BrandStyleActive.tenant_id == tenant_id, BrandStyleActive.brand_id == brand_id)
        ).one_or_none()
        if row is None:
            return None
        version, since = row
        return ActiveStyle(**_fields(version), since=since)


def style_version(*, tenant_id: UUID, brand_id: UUID, version_id: UUID) -> StyleVersion:
    """The version whether the brand uses it now or not: what a piece pinned (ADR 52 §2.7).
    `StyleVersionNotFound` when it is not this brand's, never another style instead."""
    with tenant_session(tenant_id) as session:
        return StyleVersion(**_fields(_version(session, brand_id=brand_id, version_id=version_id)))


def style_history(*, tenant_id: UUID, brand_id: UUID) -> tuple[StyleActivation, ...]:
    """Every activation of the brand with its date, newest first."""
    with tenant_session(tenant_id) as session:
        rows = session.execute(
            select(BrandStyleActivation, BrandStyleVersion.name, BrandStyleVersion.doc["colors"])
            .join(BrandStyleVersion, BrandStyleVersion.id == BrandStyleActivation.version_id)
            .where(
                BrandStyleActivation.tenant_id == tenant_id,
                BrandStyleActivation.brand_id == brand_id,
            )
            .order_by(BrandStyleActivation.created_at.desc())
        ).all()
        return tuple(
            StyleActivation(log.id, log.version_id, name, log.kind, log.created_at, colors)
            for log, name, colors in rows
        )


def _fields(version: BrandStyleVersion) -> dict:
    return {
        "version_id": version.id,
        "name": version.name,
        "style_family": version.style_family,
        "schema_version": version.schema_version,
        "library_version": version.library_version,
        "doc": version.doc,
    }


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


def choosable(*, tenant_id: UUID, brand_id: UUID, version_ids: Sequence[UUID]) -> set[UUID]:
    """The versions `activate` would take: the ones whose images are all still there. Read
    only (m-25195547)."""
    kept: set[UUID] = set()
    with tenant_session(tenant_id) as session:
        for version_id in version_ids:
            try:
                version = _version(session, brand_id=brand_id, version_id=version_id)
                for asset in set(_images(version.doc)):
                    _asset_row(session, brand_id, asset, lock=False)
            except (StyleAssetGone, StyleVersionNotFound):
                continue
            kept.add(version_id)
    return kept


def _asset_row(
    session: Session, brand_id: UUID, asset: str, *, lock: bool
) -> tuple[UUID | None, UUID | None]:
    """The medium an `asset://` names, as (business media, product media); `lock` takes it
    `FOR KEY SHARE`."""
    try:
        media_id = UUID(asset.removeprefix(ASSET_PREFIX))
    except ValueError:
        raise StyleAssetGone(asset) from None
    statement = select(BusinessMedia.id).where(
        BusinessMedia.id == media_id,
        BusinessMedia.brand_id == brand_id,
        BusinessMedia.media_type == MEDIA_TYPE_IMAGE,
        BusinessMedia.deleted_at.is_(None),
    )
    if lock:
        statement = statement.with_for_update(read=True, key_share=True)
    business = session.scalar(statement)
    if business is not None:
        return business, None
    statement = select(ProductMedia.id).where(
        ProductMedia.id == media_id,
        ProductMedia.brand_id == brand_id,
        ProductMedia.media_type == MEDIA_TYPE_IMAGE,
    )
    if lock:
        statement = statement.with_for_update(read=True, key_share=True)
    product = session.scalar(statement)
    if product is None:
        raise StyleAssetGone(asset)
    return None, product


def _reference_assets(session: Session, version: BrandStyleVersion) -> None:
    """The version's media references (idempotent). Each medium is locked `FOR KEY SHARE`
    first, so «Quitar» and this cannot both win."""
    for asset in sorted(set(_images(version.doc))):
        business, product = _asset_row(session, version.brand_id, asset, lock=True)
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
