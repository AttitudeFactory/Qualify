"""ORM models of the business data (migrations 0207 and 0214). DDL/RLS/grants are Alembic's job."""

from __future__ import annotations

from datetime import datetime, time
from uuid import UUID

from sqlalchemy import DateTime, SmallInteger, Text, Time, text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from qualify_api.tenancy.models import Base


class BrandBusinessInfo(Base):
    __tablename__ = "brand_business_info"

    brand_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True))
    address: Mapped[str | None] = mapped_column(Text)
    address_reference: Mapped[str | None] = mapped_column(Text)
    website: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    updated_by: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))


class BrandOpeningHours(Base):
    __tablename__ = "brand_opening_hours"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True))
    brand_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True))
    weekday: Mapped[int] = mapped_column(SmallInteger)
    opens_at: Mapped[time] = mapped_column(Time)
    closes_at: Mapped[time] = mapped_column(Time)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    updated_by: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
