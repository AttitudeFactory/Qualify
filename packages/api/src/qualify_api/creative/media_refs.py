"""«Usar mi foto» references the owner's photo, and the photo cannot go while a piece uses it
(m-25017286, ADR 49 §2.6, migration 0200).

- `resolve_own_photo` — the reference (`p:<product_media id>` / `n:<business_media id>`, the
  `gallery_piece.py` format) of the photo a piece was asked to use, from its file key: a
  catalog product photo, a live Galería medium of the brand, or the copy «Elegir de tu
  Galería» made of one (`t/{tenant}/uploads/gallery/{medium id}/…`, the medium checked live
  and this brand's here — a key never vouches for itself). None for any other file (an
  upload of the piece's own): it needs no lock.
- `reference` — the `piece_media_refs` row, written when the draft is created (a draft not
  yet approved already holds its photo, 6a). It locks the medium row `FOR KEY SHARE` (the
  key does) and refuses a medium that is gone or tombstoned (`OwnPhotoGone`).
- `holders` / `held_by_style` / `in_use_text` — who holds a medium (publications, or the
  brand's style since 0201), as `media_ref_holders` (the one rule, in the database) says,
  and the sentence the owner reads when «Quitar» is refused.
- `is_in_use_refusal` — whether a database error is the 0200 trigger's refusal.

Everything runs through `tenant_session`: another business's medium matches nothing.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from qualify_shared.db.session import tenant_session
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from qualify_api.creative import models as orm
from qualify_api.creative.brand_references import BrandReferenceError

#: The constraint name the 0200 trigger raises with (SQLSTATE 23001).
IN_USE_CONSTRAINT = "piece_media_refs_in_use"
#: `media_ref_holders` kinds.
BUSINESS = "business"
PRODUCT = "product"
_PREFIX = {"n": BUSINESS, "p": PRODUCT}
_KIND_PREFIX = {kind: prefix for prefix, kind in _PREFIX.items()}

#: The copy «Elegir de tu Galería» makes of a business medium (`gen_gallery_pick_provider`):
#: `t/{tenant}/uploads/gallery/{medium id}/{uuid}_{name}`.
_GALLERY_COPY = re.compile(
    r"^t/(?P<tenant>[0-9a-f-]{36})/uploads/gallery/(?P<medium>[0-9a-f-]{36})/[^/]+$"
)

#: What the owner reads (qualify-copy-es).
OWN_PHOTO_GONE_TEXT = "La foto que elegiste ya no está. Elige otra para crear tu publicación."
OWN_PHOTO_OFF_TEXT = "«Usar mi foto» todavía no está disponible para tu negocio."
UNTITLED = "una publicación sin título"
#: At most this many titles are named; the rest is «y N más».
_NAMED = 2


class OwnPhotoGone(BrandReferenceError):
    """The photo a «Usar mi foto» piece asked for was removed (or is another business's):
    nothing referenced. `detail` is the Spanish text the screen shows (the wizard shows a
    `BrandReferenceError`'s detail as it is)."""

    def __init__(self) -> None:
        super().__init__(OWN_PHOTO_GONE_TEXT)


@dataclass(frozen=True)
class MediaHolder:
    """A piece that keeps a medium from being removed."""

    draft_id: UUID
    title: str
    status: str


def format_ref(kind: str, media_id: UUID) -> str:
    return f"{_KIND_PREFIX[kind]}:{media_id}"


def parse_ref(ref: str) -> tuple[str, UUID] | None:
    """`(kind, id)` of a `n:<uuid>` / `p:<uuid>` reference; None when malformed."""
    prefix, sep, value = (ref or "").partition(":")
    kind = _PREFIX.get(prefix.strip().lower())
    if not sep or kind is None:
        return None
    try:
        return kind, UUID(value.strip())
    except ValueError:
        return None


def resolve_own_photo(session: Session, *, brand_id: UUID, object_key: str) -> str | None:
    """The reference of the brand's photo stored at `object_key`, or None (see module)."""
    from qualify_api.catalog.business_media_models import BusinessMedia  # noqa: PLC0415
    from qualify_api.catalog.models import (  # noqa: PLC0415
        MEDIA_TYPE_IMAGE,
        BrandProduct,
        ProductMedia,
    )

    product = session.scalar(
        select(ProductMedia.id)
        .join(BrandProduct, BrandProduct.id == ProductMedia.product_id)
        .where(
            ProductMedia.object_key == object_key,
            ProductMedia.brand_id == brand_id,
            ProductMedia.media_type == MEDIA_TYPE_IMAGE,
            BrandProduct.brand_id == brand_id,
        )
        .limit(1)
    )
    if product is not None:
        return format_ref(PRODUCT, product)
    live = (
        BusinessMedia.brand_id == brand_id,
        BusinessMedia.media_type == MEDIA_TYPE_IMAGE,
        BusinessMedia.deleted_at.is_(None),
    )
    business = session.scalar(
        select(BusinessMedia.id).where(BusinessMedia.object_key == object_key, *live).limit(1)
    )
    if business is None and (copy := _GALLERY_COPY.match(object_key)) is not None:
        try:
            tenant, medium = UUID(copy["tenant"]), UUID(copy["medium"])
        except ValueError:
            return None
        business = session.scalar(
            select(BusinessMedia.id).where(
                BusinessMedia.id == medium, BusinessMedia.tenant_id == tenant, *live
            )
        )
    return format_ref(BUSINESS, business) if business is not None else None


def reference(
    session: Session, *, tenant_id: UUID, brand_id: UUID, draft_id: UUID, ref: str
) -> None:
    """The piece's reference to the medium `ref` names (idempotent). Raises `OwnPhotoGone`
    when the medium is not a live one of this brand."""
    from qualify_api.catalog.business_media_models import BusinessMedia  # noqa: PLC0415
    from qualify_api.catalog.models import ProductMedia  # noqa: PLC0415

    parsed = parse_ref(ref)
    if parsed is None:
        raise OwnPhotoGone()
    kind, media_id = parsed
    if kind == BUSINESS:
        live = session.scalar(
            select(BusinessMedia.id)
            .where(
                BusinessMedia.id == media_id,
                BusinessMedia.brand_id == brand_id,
                BusinessMedia.deleted_at.is_(None),
            )
            .with_for_update(read=True, key_share=True)
        )
    else:
        live = session.scalar(
            select(ProductMedia.id)
            .where(ProductMedia.id == media_id, ProductMedia.brand_id == brand_id)
            .with_for_update(read=True, key_share=True)
        )
    if live is None:
        raise OwnPhotoGone()
    session.execute(
        pg_insert(orm.PieceMediaRef)
        .values(
            tenant_id=tenant_id,
            brand_id=brand_id,
            draft_id=draft_id,
            business_media_id=media_id if kind == BUSINESS else None,
            product_media_id=media_id if kind == PRODUCT else None,
        )
        .on_conflict_do_nothing(constraint="uq_piece_media_refs")
    )


def holders(
    session: Session, *, tenant_id: UUID, kind: str, media_id: UUID
) -> tuple[MediaHolder, ...]:
    """The pieces holding the medium now (`media_ref_holders`), newest first."""
    rows = session.execute(
        text(
            "SELECT d.id, d.title, d.status FROM media_ref_holders(:tenant, :kind, :media) h"
            " JOIN content_drafts d ON d.id = h.holder_id AND d.tenant_id = :tenant"
            " WHERE h.holder_kind = 'piece' ORDER BY d.created_at DESC, d.id"
        ),
        {"tenant": tenant_id, "kind": kind, "media": media_id},
    ).all()
    return tuple(MediaHolder(row[0], row[1] or "", row[2]) for row in rows)


def held_by_style(session: Session, *, tenant_id: UUID, kind: str, media_id: UUID) -> bool:
    """Whether a style that holds its media draws this one: the brand's active style, a
    favorite, or one a publication was drawn with (ADR 52 §2.4, 0208)."""
    return bool(
        session.execute(
            text(
                "SELECT EXISTS (SELECT 1 FROM media_ref_holders(:tenant, :kind, :media)"
                " WHERE holder_kind = 'brand_style')"
            ),
            {"tenant": tenant_id, "kind": kind, "media": media_id},
        ).scalar_one()
    )


def in_use_text(found: Sequence[MediaHolder], *, video: bool = False, style: bool = False) -> str:
    """«No puedes quitar esta foto todavía: la usa tu publicación «…».» (ADR 49 §2.6),
    naming at most two publications. Never says «referencia», «pieza» nor «borrador». A
    «Usar mi foto» piece cannot change its photo, so the way out is to delete it (or to
    discard a draft, which the screen offers under the sentence). `style`: a style
    of the brand draws it too, so deleting the publications alone would not free it. It may be
    one the brand no longer uses (a favorite, or the one a publication was drawn with)."""
    what = "este video" if video else "esta foto"
    it = "lo" if video else "la"
    a_style = "un estilo de tu marca, actual o anterior"
    way_out = f"Escríbenos y te ayudamos a cambiar{it}."  # no screen changes a style yet
    if style and not found:
        return f"No puedes quitar {what} todavía: {it} usa {a_style}. {way_out}"
    names = [f"«{h.title.strip()}»" if h.title.strip() else UNTITLED for h in found]
    if len(names) <= 1:
        name = names[0] if names else ""
        who = f"{it} usa tu publicación {name}" if name.startswith("«") else f"{it} usa {name}"
        who = who.rstrip()
        undo = f"Cuando borres esa publicación, podrás quitar{it}."
    else:
        named = names[:_NAMED]
        rest = len(names) - len(named)
        listed = (
            f"{named[0]} y {named[1]}"
            if rest == 0
            else f"{', '.join(named)} y {'otra más' if rest == 1 else f'{rest} más'}"
        )
        who = f"{it} usan {len(names)} de tus publicaciones: {listed}"
        undo = f"Cuando borres esas publicaciones, podrás quitar{it}."
    if style:
        undo = f"También {it} usa {a_style}. {way_out}"
    return f"No puedes quitar {what} todavía: {who}. {undo}"


def is_in_use_refusal(exc: BaseException) -> bool:
    """Whether `exc` (a SQLAlchemy `DBAPIError` or the driver's error) is the 0200
    trigger's refusal."""
    orig = getattr(exc, "orig", exc)
    diag = getattr(orig, "diag", None)
    return getattr(diag, "constraint_name", None) == IN_USE_CONSTRAINT


class DbOwnPhotoRefs:
    """`ContentService`'s door to the references, over Postgres (RLS)."""

    def resolve(self, *, tenant_id: UUID, brand_id: UUID, object_key: str) -> str | None:
        with tenant_session(tenant_id) as session:
            return resolve_own_photo(session, brand_id=brand_id, object_key=object_key)

    def reference(self, *, tenant_id: UUID, brand_id: UUID, draft_id: UUID, ref: str) -> None:
        with tenant_session(tenant_id) as session:
            reference(session, tenant_id=tenant_id, brand_id=brand_id, draft_id=draft_id, ref=ref)


__all__ = [
    "BUSINESS",
    "IN_USE_CONSTRAINT",
    "OWN_PHOTO_GONE_TEXT",
    "PRODUCT",
    "DbOwnPhotoRefs",
    "MediaHolder",
    "OwnPhotoGone",
    "format_ref",
    "held_by_style",
    "holders",
    "in_use_text",
    "is_in_use_refusal",
    "parse_ref",
    "reference",
    "resolve_own_photo",
]
