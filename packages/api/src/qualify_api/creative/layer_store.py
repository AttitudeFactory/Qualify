"""Persistence of the text layer (m-25017283, ADR 49 §2.1 and the §2.3 amendment of
2026-11-14): what the layer stage reads (the business's saved data, the piece's catalog
products), the cap of one base regeneration per slide (0168), the ROOT `piece_layers` rows a
generation writes, and the one writer of every derived layer (`append_layer`).

Everything goes through `tenant_session`. Like the base photos, writing a generation's
layers never costs the owner their paid piece: it runs in a SAVEPOINT and a refusal is
logged, the piece is committed without its layer. **A piece drawn with the brand's style is the
exception** (m-25192166, ADR 52 §2.7): without its layer nobody would know which style to draw
it with again, so the refusal is raised and nothing of the piece is committed.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID

from qualify_shared.db.session import tenant_session
from sqlalchemy import exists, insert, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, aliased

from qualify_api.creative import models as orm
from qualify_api.creative.brand_style import _reference_assets
from qualify_api.creative.brand_style_models import BrandStyleVersion
from qualify_api.creative.data_templates import PIPELINE_VERSION as TEMPLATE_PIPELINE_VERSION
from qualify_api.creative.data_templates import SOURCE as TEMPLATE_SOURCE
from qualify_api.creative.data_templates import phone_number
from qualify_api.creative.free_design_switch import FREE_DESIGN
from qualify_api.creative.image_pipeline.compose_run import STYLE_COMPOSE_PIPELINE
from qualify_api.creative.image_pipeline.layer import (
    LAYER_PIPELINE_VERSION,
    BusinessFacts,
    CatalogProduct,
)
from qualify_api.creative.media import LayerWrite, MediaWrite

logger = logging.getLogger(__name__)

MODEL_SOURCE = "model"
OWNER_EDIT = "owner_edit"
OWNER_PHOTO = "owner_photo"

#: catalog §1.5: payment methods shown, at most, and how they are joined.
_PAYMENT_MAX = 4


class LayerWriteRefused(ValueError):
    """A layer that breaks a rule the schema cannot state (ADR 49 §2.1, ADR 52 §2.7)."""


# -- what the layer stage reads -----------------------------------------------------------


def load_business_facts(tenant_id: UUID, brand_id: UUID) -> BusinessFacts:
    """The business's saved data an info block may show: the brand's address (else the one of
    its connected WhatsApp line), its opening hours on the country's clock (m-25017300), the
    line's number, its active payment methods and the brand's website. The address reference is
    never read here: it does not go on an image."""
    from qualify_api.business_info import PostgresBusinessInfoRepository  # noqa: PLC0415
    from qualify_api.business_info.hours import piece_hours_text  # noqa: PLC0415
    from qualify_api.tenancy.locale import read_business_locale  # noqa: PLC0415
    from qualify_api.whatsapp.models import BrandPaymentMethod, WhatsAppPhoneNumber  # noqa: PLC0415

    with tenant_session(tenant_id) as session:
        line = session.scalars(
            select(WhatsAppPhoneNumber)
            .where(WhatsAppPhoneNumber.brand_id == brand_id)
            .order_by(WhatsAppPhoneNumber.created_at)
            .limit(1)
        ).first()
        methods = session.scalars(
            select(BrandPaymentMethod.name)
            .where(BrandPaymentMethod.brand_id == brand_id, BrandPaymentMethod.active.is_(True))
            .order_by(BrandPaymentMethod.position)
            .limit(_PAYMENT_MAX)
        ).all()
    info = PostgresBusinessInfoRepository().get(tenant_id=tenant_id, brand_id=brand_id)
    locale = read_business_locale(tenant_id) if info.shifts else None
    number_address = getattr(line, "location_address", None) if line is not None else None
    return BusinessFacts(
        location=info.address or number_address,
        hours=piece_hours_text(
            info.shifts, twenty_four_hour=locale is not None and locale.country == "UY"
        ),
        contact=getattr(line, "display_phone_number", None) if line is not None else None,
        payment=" · ".join(m for m in methods if m) or None,
        website=info.website or None,
    )


@dataclass(frozen=True)
class PublicContacts:
    """The ways a customer can be shown to reach the business today, as saved, each with the
    id the owner chooses it by. Candidates only: nothing is printed for being here."""

    phones: tuple[tuple[str, str], ...] = ()  # (WhatsApp number row, number)
    accounts: tuple[tuple[str, str], ...] = ()  # (Instagram connection, user)


def load_public_contacts(tenant_id: UUID, brand_id: UUID) -> PublicContacts:
    """The brand's connected WhatsApp numbers and Instagram users (m-25042561)."""
    from qualify_api.connections.models import SocialConnection  # noqa: PLC0415
    from qualify_api.whatsapp.models import WhatsAppPhoneNumber  # noqa: PLC0415

    connected = (
        SocialConnection.status.in_(("active", "degraded")),
        SocialConnection.purge_started_at.is_(None),
    )
    with tenant_session(tenant_id) as session:
        lines = session.execute(
            select(
                WhatsAppPhoneNumber.id,
                WhatsAppPhoneNumber.display_phone_number,
                WhatsAppPhoneNumber.phone_number_id,
            )
            .join(SocialConnection, SocialConnection.id == WhatsAppPhoneNumber.connection_id)
            .where(WhatsAppPhoneNumber.brand_id == brand_id, *connected)
            .order_by(WhatsAppPhoneNumber.created_at)
        ).all()
        accounts = session.execute(
            select(SocialConnection.id, SocialConnection.external_username)
            .where(
                SocialConnection.brand_id == brand_id,
                SocialConnection.platform == "instagram",
                SocialConnection.external_username.is_not(None),
                *connected,
            )
            .order_by(SocialConnection.connected_at)
        ).all()
    numbers = (
        (str(row.id), phone_number(row.display_phone_number, row.phone_number_id)) for row in lines
    )
    users = ((str(row.id), row.external_username.strip().lstrip("@")) for row in accounts)
    return PublicContacts(
        phones=tuple((key, number) for key, number in numbers if number),
        accounts=tuple((key, user) for key, user in users if user),
    )


def has_products(tenant_id: UUID, brand_id: UUID) -> bool:
    """Any product at all, offered today or not (m-25042561)."""
    from qualify_api.catalog.models import BrandProduct  # noqa: PLC0415

    with tenant_session(tenant_id) as session:
        query = select(BrandProduct.id).where(BrandProduct.brand_id == brand_id).limit(1)
        return session.scalar(query) is not None


def load_menu(
    tenant_id: UUID, brand_id: UUID
) -> list[tuple[str, str, Decimal | None, str, str, bool]]:
    """Every product the brand offers today, in the catalog's order: (id, name, price,
    currency, section, has a description). Inactive and sold-out ones are not offered
    (m-25042561)."""
    from qualify_api.catalog.models import BrandProduct, BrandProductCategory  # noqa: PLC0415
    from qualify_api.catalog.order import (  # noqa: PLC0415
        canonical_labels,
        category_key,
        category_label,
        order_catalog,
    )

    with tenant_session(tenant_id) as session:
        rows = session.execute(
            select(
                BrandProduct.id,
                BrandProduct.name,
                BrandProduct.price_amount,
                BrandProduct.price_currency,
                BrandProduct.category,
                BrandProduct.position,
                BrandProduct.description,
            ).where(
                BrandProduct.brand_id == brand_id,
                BrandProduct.is_active.is_(True),
                or_(BrandProduct.stock_qty.is_(None), BrandProduct.stock_qty > 0),
            )
        ).all()
        order = session.scalars(
            select(BrandProductCategory.name_key)
            .where(BrandProductCategory.brand_id == brand_id)
            .order_by(BrandProductCategory.position)
        ).all()
    ordered = order_catalog(rows, order)
    labels = canonical_labels(ordered)
    return [
        (
            str(row.id),
            row.name.strip(),
            row.price_amount,
            (row.price_currency or "").strip().upper(),
            category_label(labels[category_key(row.category)]),
            bool((row.description or "").strip()),
        )
        for row in ordered
    ]


def load_catalog_products(
    tenant_id: UUID, brand_id: UUID, product_ref: str | None
) -> tuple[CatalogProduct, ...]:
    """The catalog products the brief names (`catalog.read._match`), all of them, each with whether
    its price prints whole (`price_label`, the price guard's rule: whole or not at all). Which one
    the piece is about is `layer_run.resolve_piece_price`'s to say."""
    from qualify_api.catalog.models import BrandProduct  # noqa: PLC0415
    from qualify_api.catalog.read import _match, price_label  # noqa: PLC0415
    from qualify_api.creative.image_pipeline.layer_run import SavedProduct  # noqa: PLC0415

    if not product_ref or not product_ref.strip():
        return ()
    with tenant_session(tenant_id) as session:
        rows = list(
            session.scalars(
                select(BrandProduct)
                .where(BrandProduct.brand_id == brand_id, BrandProduct.is_active.is_(True))
                .order_by(BrandProduct.position, BrandProduct.name)
            )
        )
        matches = _match(rows, product_ref.strip())
        return tuple(
            SavedProduct(
                product_id=p.id,
                name=p.name,
                has_price=bool(label := price_label(p.price_amount, p.price_currency or "")),
                price_text=label,
                currency=p.price_currency or "",
            )
            for p in matches
        )


# -- the regeneration cap (0168) ----------------------------------------------------------


def claim_base_regeneration(
    *,
    tenant_id: UUID,
    brand_id: UUID,
    draft_id: UUID,
    revision: int,
    position: int,
    reason: str,
    model_id: str,
    prompt_version: str,
) -> bool:
    """True when THIS caller may regenerate the slide's base: the row is new. False when it
    was already claimed — by an earlier attempt, a resumed run, anyone: the unique key
    `uq_piece_base_regenerations_slide` is the cap, not this function."""
    with tenant_session(tenant_id) as session:
        claimed = session.execute(
            pg_insert(orm.PieceBaseRegeneration)
            .values(
                tenant_id=tenant_id,
                brand_id=brand_id,
                draft_id=draft_id,
                revision=revision,
                position=position,
                reason=reason[:200] or "base_has_invented_text",
                model_id=model_id,
                prompt_version=prompt_version,
            )
            .on_conflict_do_nothing(constraint="uq_piece_base_regenerations_slide")
            .returning(orm.PieceBaseRegeneration.id)
        ).first()
    return claimed is not None


# -- the generation's root layers ---------------------------------------------------------


def _root_rows(
    session: Session,
    *,
    tenant_id: UUID,
    brand_id: UUID,
    draft_id: UUID,
    version_id: UUID,
    media: Sequence[MediaWrite],
) -> list[dict[str, Any]]:
    bases = dict(
        session.execute(
            select(orm.PieceBasePhoto.position, orm.PieceBasePhoto.id).where(
                orm.PieceBasePhoto.version_id == version_id,
                orm.PieceBasePhoto.state == "stored",
            )
        ).all()
    )
    return [
        {
            "tenant_id": tenant_id,
            "brand_id": brand_id,
            "draft_id": draft_id,
            "version_id": version_id,
            "position": item.position,
            "layout_id": item.layer.layout_id,
            "layout_version": item.layer.layout_version,
            "spec": item.layer.spec,
            "spec_sha256": item.layer.spec_sha256,
            # «Usar mi foto» (m-25017286): the owner's photo, never both (ck_piece_layers_one_base)
            "base_asset_id": None if item.base_media_ref else bases.get(item.position),
            "base_media_ref": item.base_media_ref,
            "source": MODEL_SOURCE,
            "model_id": item.layer.model_id,
            "prompt_version": item.layer.prompt_version,
            # a free design says its own (`free_run.PIPELINE_VERSION`)
            "pipeline_version": item.layer.spec["pipeline_version"]
            if _free(item)
            else LAYER_PIPELINE_VERSION,
            "style_version_id": item.layer.style_version_id,
            "recipe_variant_id": item.layer.recipe_variant_id,
            "recipe_library_version": item.layer.recipe_library_version,
            "cutout_id": item.layer.cutout_id,
        }
        for item in media
        if item.layer is not None
    ]


def _free(item: MediaWrite) -> bool:
    return item.layer is not None and item.layer.layout_id == FREE_DESIGN


def _styled(item: MediaWrite) -> bool:
    """Drawn with the brand's style, by what the file or its layer says."""
    return item.params.get("composer") == STYLE_COMPOSE_PIPELINE or (
        item.layer is not None and item.layer.style_version_id is not None
    )


def _require_style(session: Session, *, brand_id: UUID, item: MediaWrite) -> None:
    """The file and its layer agree on the style, the library is the version's own, and every
    photo the version draws is still there (`StyleAssetGone`): from here the piece holds them."""
    layer = item.layer
    if (
        layer is None
        or layer.style_version_id is None
        or item.params.get("composer") != STYLE_COMPOSE_PIPELINE
    ):
        raise LayerWriteRefused(f"slide {item.position} is drawn with a style it does not name")
    version = session.scalar(
        select(BrandStyleVersion).where(
            BrandStyleVersion.id == layer.style_version_id, BrandStyleVersion.brand_id == brand_id
        )
    )
    if version is None:
        raise LayerWriteRefused(f"slide {item.position} pins a style that is not the brand's")
    if version.library_version != layer.recipe_library_version:
        raise LayerWriteRefused(f"slide {item.position} pins another recipe library")
    _reference_assets(session, version)


def record_layers(
    session: Session,
    *,
    tenant_id: UUID,
    brand_id: UUID,
    draft_id: UUID,
    version_id: UUID,
    media: Sequence[MediaWrite],
) -> int:
    """The ROOT layer of each file that carries one, at its version and position, its base
    the `piece_base_photos` row of the same position — or the owner's photo it was composed
    over (`MediaWrite.base_media_ref`, «Usar mi foto»). For a piece drawn with `layer_still`
    it never raises: a refusal rolls back its savepoint only, and the piece is committed
    without its layers. For one drawn with the brand's style (any of its files) or designed
    freely every refusal is raised, so the caller's transaction commits no piece without it."""
    styled = [item for item in media if _styled(item)]
    if not styled and not any(item.layer is not None for item in media):
        return 0
    session.flush()  # unrelated pending writes fail as themselves, outside the savepoint
    try:
        with session.begin_nested():
            for item in styled:
                _require_style(session, brand_id=brand_id, item=item)
            rows = _root_rows(
                session,
                tenant_id=tenant_id,
                brand_id=brand_id,
                draft_id=draft_id,
                version_id=version_id,
                media=media,
            )
            if rows:
                session.execute(insert(orm.PieceLayer), rows)
            return len(rows)
    except Exception as exc:  # noqa: BLE001 - a layer never fails the paid piece
        if styled or any(map(_free, media)):
            raise
        logger.warning("layers of draft %s not written: %s", draft_id, exc)
        return 0


# -- a data template's layer ----------------------------------------------------------------


def add_template_layer(
    session: Session,
    *,
    tenant_id: UUID,
    brand_id: UUID,
    draft_id: UUID,
    version_id: UUID,
    position: int,
    layer: LayerWrite,
) -> None:
    """The ROOT layer of a data template piece (m-25042561): no model, no prompt, no base
    photo. One drawn with the brand's style holds that version's photos, like any other; it
    raises rather than leave a piece without its layer."""
    if layer.style_version_id is not None:
        version = session.scalar(
            select(BrandStyleVersion).where(
                BrandStyleVersion.id == layer.style_version_id,
                BrandStyleVersion.brand_id == brand_id,
            )
        )
        if version is None:
            raise LayerWriteRefused("the template pins a style that is not the brand's")
        _reference_assets(session, version)
    session.add(
        orm.PieceLayer(
            tenant_id=tenant_id,
            brand_id=brand_id,
            draft_id=draft_id,
            version_id=version_id,
            position=position,
            layout_id=layer.layout_id,
            layout_version=layer.layout_version,
            spec=layer.spec,
            spec_sha256=layer.spec_sha256,
            source=TEMPLATE_SOURCE,
            pipeline_version=TEMPLATE_PIPELINE_VERSION,
            style_version_id=layer.style_version_id,
            recipe_variant_id=layer.recipe_variant_id,
            recipe_library_version=layer.recipe_library_version,
        )
    )
    session.flush()


# -- every derived layer ------------------------------------------------------------------


def leaf_of(session: Session, *, version_id: UUID, position: int) -> orm.PieceLayer | None:
    """The current layer of a version and position: the one with no child in it."""
    child = aliased(orm.PieceLayer)
    return session.scalars(
        select(orm.PieceLayer)
        .where(orm.PieceLayer.version_id == version_id, orm.PieceLayer.position == position)
        .where(
            ~exists().where(
                child.parent_layer_id == orm.PieceLayer.id,
                child.version_id == orm.PieceLayer.version_id,
            )
        )
    ).first()


def append_layer(
    session: Session,
    *,
    parent: orm.PieceLayer,
    layer: LayerWrite,
    source: str,
    created_by: UUID | None = None,
    layer_id: UUID | None = None,
) -> orm.PieceLayer:
    """A derived layer (an owner's edit, the visual check's correction, «Deshacer»): a
    child of `parent` in the SAME version and position (ADR 49 §2.3). Refused unless the
    parent is the current leaf of its version and position — the rules the schema cannot
    state (`LayerWriteRefused`). The style version, its library and the cutout stay the
    leaf's (ADR 52 §2.7): a layer written for other ones is refused, and only the recipe may
    change. The approval and the schedule are the caller's to void in the same transaction
    (m-25017288). `layer_id`: the row's id when the caller composed
    the still under it before writing the row (`text_edit`)."""
    if source not in (MODEL_SOURCE, OWNER_EDIT):
        raise LayerWriteRefused(f"a derived layer comes from the model or the owner, not {source}")
    leaf = leaf_of(session, version_id=parent.version_id, position=parent.position)
    if leaf is None or leaf.id != parent.id:
        raise LayerWriteRefused("a new layer derives from the current leaf of its slide only")
    if layer.spec.get("layout_id") != layer.layout_id:
        raise LayerWriteRefused("the layer's layout_id and its spec disagree")
    if (layer.style_version_id, layer.recipe_library_version, layer.cutout_id) != (
        leaf.style_version_id,
        leaf.recipe_library_version,
        leaf.cutout_id,
    ):
        raise LayerWriteRefused("a derived layer keeps the style, library and cutout of its slide")
    # built from the row just read and checked, never from the caller's object
    row = orm.PieceLayer(
        **({"id": layer_id} if layer_id is not None else {}),
        tenant_id=leaf.tenant_id,
        brand_id=leaf.brand_id,
        draft_id=leaf.draft_id,  # same draft, by construction
        version_id=leaf.version_id,  # same version
        position=leaf.position,  # same position
        layout_id=layer.layout_id,
        layout_version=layer.layout_version,
        spec=layer.spec,
        spec_sha256=layer.spec_sha256,
        base_asset_id=leaf.base_asset_id,
        base_media_ref=leaf.base_media_ref,
        style_version_id=leaf.style_version_id,
        recipe_variant_id=layer.recipe_variant_id,
        recipe_library_version=leaf.recipe_library_version,
        cutout_id=leaf.cutout_id,
        source=source,
        parent_layer_id=leaf.id,
        created_by=created_by,
        model_id=layer.model_id if source == MODEL_SOURCE else None,
        prompt_version=layer.prompt_version if source == MODEL_SOURCE else None,
        pipeline_version=LAYER_PIPELINE_VERSION,
    )
    session.add(row)
    session.flush()
    return row
