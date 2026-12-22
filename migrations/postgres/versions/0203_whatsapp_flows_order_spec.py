"""whatsapp_flows: the order form's spec, replacement and endpoint mode (m-25379645)

Revision ID: 0203
Revises: 0199
Create Date: 2026-12-21

WA-22b F-2, `docs/diseno-whatsapp-flows-produccion.md` §1.

- `spec`, `spec_hash`, `spec_version`: the form the Flow JSON was compiled from (all three
  set or all NULL; NULL for a Flow not built from a form). Immutable after the insert.
- `replaced_by_flow_id` + `replaced_at`: the newer Flow of the same tenant (composite FK) and
  when it took over (F-4 deprecates 7 days later; `updated_at` moves on status webhooks).
- `endpoint_mode`: `none` (static form) or `live` (data_exchange, E-4).
- Unique `(phone_number_row_id, waba_id, spec_hash) WHERE status <> 'DEPRECATED'`: the
  database, not the command, guarantees one live Flow per number, WABA and form (a number
  reconnected to another WABA needs its Flow there).

The webhook worker reads the answered Flow's `spec`, `spec_hash` and `spec_version` (F-3) and
matches the order-form lookup by `phone_number_row_id` and orders it by `replaced_at`: column
SELECT on those five, nothing else.
RLS (0196) is untouched.

Downgrade drops the columns, which drops their grants, checks and indexes, and revokes the
grant on `phone_number_row_id` (a 0196 column).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID

revision = "0203"
down_revision = "0199"
branch_labels = None
depends_on = None

_WORKER_COLUMNS = "spec, spec_hash, spec_version, replaced_at, phone_number_row_id"


def upgrade() -> None:
    op.add_column("whatsapp_flows", sa.Column("spec", JSONB(), nullable=True))
    op.add_column("whatsapp_flows", sa.Column("spec_hash", sa.Text(), nullable=True))
    op.add_column("whatsapp_flows", sa.Column("spec_version", sa.Integer(), nullable=True))
    op.add_column(
        "whatsapp_flows", sa.Column("replaced_by_flow_id", PGUUID(as_uuid=True), nullable=True)
    )
    op.add_column(
        "whatsapp_flows", sa.Column("replaced_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "whatsapp_flows",
        sa.Column("endpoint_mode", sa.Text(), nullable=False, server_default="none"),
    )
    op.create_unique_constraint("uq_wa_flow_id_tenant", "whatsapp_flows", ["id", "tenant_id"])
    op.create_foreign_key(
        "fk_wa_flow_replaced_by_tenant",
        "whatsapp_flows",
        "whatsapp_flows",
        ["replaced_by_flow_id", "tenant_id"],
        ["id", "tenant_id"],
    )
    op.create_check_constraint(
        "ck_wa_flow_spec_triple",
        "whatsapp_flows",
        "(spec IS NULL) = (spec_hash IS NULL) AND (spec IS NULL) = (spec_version IS NULL)",
    )
    op.create_check_constraint(
        "ck_wa_flow_spec_object",
        "whatsapp_flows",
        "spec IS NULL OR jsonb_typeof(spec) = 'object'",
    )
    op.create_check_constraint(
        "ck_wa_flow_replaced_pair",
        "whatsapp_flows",
        "(replaced_by_flow_id IS NULL) = (replaced_at IS NULL)",
    )
    op.create_check_constraint(
        "ck_wa_flow_endpoint_mode", "whatsapp_flows", "endpoint_mode IN ('none', 'live')"
    )
    op.create_index(
        "uq_wa_flow_phone_spec",
        "whatsapp_flows",
        ["phone_number_row_id", "waba_id", "spec_hash"],
        unique=True,
        postgresql_where=sa.text("status <> 'DEPRECATED'"),
    )
    op.execute(f"GRANT SELECT ({_WORKER_COLUMNS}) ON whatsapp_flows TO qualify_webhook_worker;")


def downgrade() -> None:
    op.execute(
        "REVOKE SELECT (phone_number_row_id) ON whatsapp_flows FROM qualify_webhook_worker;"
    )
    op.drop_index("uq_wa_flow_phone_spec", table_name="whatsapp_flows")
    op.drop_constraint("fk_wa_flow_replaced_by_tenant", "whatsapp_flows", type_="foreignkey")
    op.drop_constraint("uq_wa_flow_id_tenant", "whatsapp_flows", type_="unique")
    # Dropping a column drops its checks and column grants.
    for column in (
        "endpoint_mode",
        "replaced_at",
        "replaced_by_flow_id",
        "spec_version",
        "spec_hash",
        "spec",
    ):
        op.drop_column("whatsapp_flows", column)
