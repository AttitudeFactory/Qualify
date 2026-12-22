"""ORM models of the brand's style (ADR 52 §2.1, §2.4). DDL, keys, RLS and grants are
migration 0201's; these mirror the columns for typed access through `tenant_session`."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Integer, Numeric, Text, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from qualify_api.tenancy.models import Base


def _id() -> Mapped[UUID]:
    return mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )


def _uuid(*, nullable: bool = False, primary_key: bool = False) -> Mapped[UUID]:
    return mapped_column(PGUUID(as_uuid=True), nullable=nullable, primary_key=primary_key)


def _tenant(*, primary_key: bool = False) -> Mapped[UUID]:
    return mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False, primary_key=primary_key
    )


def _now(default: str = "now()") -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=text(default))


class BrandStyleRound(Base):
    """One round of AI proposals; `request_key` is unique per business, so a retry finds the
    round instead of paying again."""

    __tablename__ = "brand_style_rounds"

    id: Mapped[UUID] = _id()
    tenant_id: Mapped[UUID] = _tenant()
    brand_id: Mapped[UUID] = _uuid()
    request_key: Mapped[str] = mapped_column(Text, nullable=False)
    trigger: Mapped[str] = mapped_column(Text, nullable=False)
    requested_n: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'pending'"))
    input_fingerprint: Mapped[str] = mapped_column(Text, nullable=False)
    model_id: Mapped[str] = mapped_column(Text, nullable=False)
    prompt_version: Mapped[str] = mapped_column(Text, nullable=False)
    pricing_table_version: Mapped[str] = mapped_column(Text, nullable=False)
    quoted_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, server_default=text("0")
    )
    vendor_request_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    raw_response_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    valid_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    discarded: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'"))
    creation_charge_id: Mapped[UUID | None] = _uuid(nullable=True)
    created_at: Mapped[datetime] = _now()
    #: 0206: what the round is made from, read once when it was asked for
    inputs: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'"))
    #: 0206: the candidates stored, `[{n, version_id}]`
    accepted: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'"))
    fail_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[UUID | None] = _uuid(nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BrandStyleVersion(Base):
    """A style as data. Immutable: a change is a new row with `parent_version_id`."""

    __tablename__ = "brand_style_versions"

    id: Mapped[UUID] = _id()
    tenant_id: Mapped[UUID] = _tenant()
    brand_id: Mapped[UUID] = _uuid()
    origin: Mapped[str] = mapped_column(Text, nullable=False)
    parent_version_id: Mapped[UUID | None] = _uuid(nullable=True)
    round_id: Mapped[UUID | None] = _uuid(nullable=True)
    schema_version: Mapped[str] = mapped_column(Text, nullable=False)
    library_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    style_family: Mapped[str] = mapped_column(Text, nullable=False)
    doc: Mapped[dict] = mapped_column(JSONB, nullable=False)
    doc_sha256: Mapped[str] = mapped_column(Text, nullable=False)
    font_families: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    model_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(Text, nullable=True)
    pipeline_version: Mapped[str] = mapped_column(Text, nullable=False)
    validator_version: Mapped[str] = mapped_column(Text, nullable=False)
    gate_report: Mapped[dict] = mapped_column(JSONB, nullable=False)
    created_by: Mapped[UUID | None] = _uuid(nullable=True)
    created_at: Mapped[datetime] = _now()


class BrandStyleFavorite(Base):
    __tablename__ = "brand_style_favorites"

    tenant_id: Mapped[UUID] = _tenant(primary_key=True)
    brand_id: Mapped[UUID] = _uuid(primary_key=True)
    version_id: Mapped[UUID] = _uuid(primary_key=True)
    created_by: Mapped[UUID | None] = _uuid(nullable=True)
    created_at: Mapped[datetime] = _now()


class BrandStyleActivation(Base):
    """One line of the append-only log: which version the brand started using, and since when."""

    __tablename__ = "brand_style_activations"

    id: Mapped[UUID] = _id()
    tenant_id: Mapped[UUID] = _tenant()
    brand_id: Mapped[UUID] = _uuid()
    version_id: Mapped[UUID] = _uuid()
    previous_version_id: Mapped[UUID | None] = _uuid(nullable=True)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    request_key: Mapped[str] = mapped_column(Text, nullable=False)
    actor_user_id: Mapped[UUID | None] = _uuid(nullable=True)
    created_at: Mapped[datetime] = _now("clock_timestamp()")


class BrandStyleActive(Base):
    """The brand's one pointer; written only by `brand_style.activate`."""

    __tablename__ = "brand_style_active"

    tenant_id: Mapped[UUID] = _tenant(primary_key=True)
    brand_id: Mapped[UUID] = _uuid(primary_key=True)
    version_id: Mapped[UUID] = _uuid()
    activation_id: Mapped[UUID] = _uuid()
    updated_at: Mapped[datetime] = _now()


class BrandStyleAssetRef(Base):
    """A Galería or catalog medium a style version draws; exactly one of the two per row."""

    __tablename__ = "brand_style_asset_refs"

    id: Mapped[UUID] = _id()
    tenant_id: Mapped[UUID] = _tenant()
    brand_id: Mapped[UUID] = _uuid()
    style_version_id: Mapped[UUID] = _uuid()
    business_media_id: Mapped[UUID | None] = _uuid(nullable=True)
    product_media_id: Mapped[UUID | None] = _uuid(nullable=True)
    created_at: Mapped[datetime] = _now()
