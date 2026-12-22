"""brand business info: one place per brand for the address and the opening hours

Revision ID: 0207
Revises: 0205
Create Date: 2026-12-22

Ticket m-25017300. Until now the address lived only on a WhatsApp number (0140) and the
opening hours nowhere. Written by `qualify_api.business_info`; owner input only.

- `brand_business_info`: one row per brand, `address` (1-256 characters) and an optional
  `address_reference` (1-120, only with an address).
- `brand_opening_hours`: one row per shift, `weekday` 1-7 (Monday = 1). `closes_at <
  opens_at` closes the next day; 00:00 to 00:00 is 24 hours. No rows for a brand means not
  set; a day without rows means closed. The limit of 3 shifts a day and the refusal of
  overlaps are the service's rules, not constraints.

Tenancy: `tenant_id` NOT NULL, composite FKs to `brands (id, tenant_id)` (CASCADE) and
`users (id, tenant_id)` (`updated_by` set to NULL), RLS ENABLE + FORCE with the house
NULLIF policy (R7).

Grants: `qualify_app` SELECT, INSERT, UPDATE, plus DELETE on the hours; `qualify_admin`
SELECT. The webhook worker has none.

Downgrade drops both tables with what the owners typed.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID as PGUUID

revision = "0207"
down_revision = "0205"
branch_labels = None
depends_on = None

#: Never queue behind a long transaction while holding `tenants`, `brands` or `users`.
LOCK_TIMEOUT = "SET LOCAL lock_timeout = '5s'"

_INFO = "brand_business_info"
_HOURS = "brand_opening_hours"


def _tenant_column() -> sa.Column:
    return sa.Column("tenant_id", PGUUID(as_uuid=True), sa.ForeignKey("tenants.id"), nullable=False)


def _timestamp(name: str) -> sa.Column:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def _brand_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["brand_id", "tenant_id"],
        ["brands.id", "brands.tenant_id"],
        name=f"fk_{table}_brand_tenant",
        ondelete="CASCADE",
    )


def _secure(table: str, app_grants: str) -> None:
    # Column list in SET NULL (PostgreSQL 15+): `tenant_id` stays.
    op.execute(
        f"""
        ALTER TABLE {table} ADD CONSTRAINT fk_{table}_updated_by_tenant
            FOREIGN KEY (updated_by, tenant_id) REFERENCES users(id, tenant_id)
            ON DELETE SET NULL (updated_by);
        """
    )
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
    op.execute(
        f"""
        CREATE POLICY tenant_isolation ON {table}
            USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
            WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid);
        """
    )
    op.execute(f"GRANT {app_grants} ON {table} TO qualify_app;")
    op.execute(f"GRANT SELECT ON {table} TO qualify_admin;")


def upgrade() -> None:
    op.execute(LOCK_TIMEOUT)
    op.create_table(
        _INFO,
        sa.Column("brand_id", PGUUID(as_uuid=True), primary_key=True),
        _tenant_column(),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("address_reference", sa.Text(), nullable=True),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.Column("updated_by", PGUUID(as_uuid=True), nullable=True),
        _brand_fk(_INFO),
        sa.CheckConstraint(
            "address IS NULL OR char_length(btrim(address)) BETWEEN 1 AND 256",
            name="ck_brand_business_info_address",
        ),
        sa.CheckConstraint(
            "address_reference IS NULL OR (address IS NOT NULL "
            "AND char_length(btrim(address_reference)) BETWEEN 1 AND 120)",
            name="ck_brand_business_info_reference",
        ),
    )
    _secure(_INFO, "SELECT, INSERT, UPDATE")

    op.create_table(
        _HOURS,
        sa.Column(
            "id",
            PGUUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        _tenant_column(),
        sa.Column("brand_id", PGUUID(as_uuid=True), nullable=False),
        sa.Column("weekday", sa.SmallInteger(), nullable=False),
        sa.Column("opens_at", sa.Time(), nullable=False),
        sa.Column("closes_at", sa.Time(), nullable=False),
        _timestamp("created_at"),
        sa.Column("updated_by", PGUUID(as_uuid=True), nullable=True),
        _brand_fk(_HOURS),
        sa.UniqueConstraint("brand_id", "weekday", "opens_at", name="uq_brand_opening_hours_shift"),
        sa.CheckConstraint("weekday BETWEEN 1 AND 7", name="ck_brand_opening_hours_weekday"),
        sa.CheckConstraint(
            "opens_at <> closes_at OR opens_at = '00:00'", name="ck_brand_opening_hours_times"
        ),
    )
    op.create_index("ix_brand_opening_hours_tenant", _HOURS, ["tenant_id"])
    _secure(_HOURS, "SELECT, INSERT, UPDATE, DELETE")


def downgrade() -> None:
    op.execute(LOCK_TIMEOUT)
    op.drop_table(_HOURS)
    op.drop_table(_INFO)
