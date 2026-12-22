"""whatsapp_flow_keys: the RSA key pairs of a number's live Flows (m-25379652)

Revision ID: 0204
Revises: 0201
Create Date: 2026-12-21

A Flow with an endpoint is encrypted with an RSA-2048 public key uploaded to Meta per phone
number (`docs/diseno-whatsapp-flows-produccion.md` §3.4); Qualify keeps the private half
here, encrypted with the `Encryptor` of `oauth_credentials`. Written by
`qualify_api.whatsapp.flow_keys`.

One row per key pair, in three states:

- `uploaded_at` NULL: generated and saved, Meta has not confirmed the upload. Saved BEFORE
  the upload so a crash never leaves Meta with a key Qualify lost. At most one per number
  (`uq_wa_flow_key_pending`).
- `uploaded_at` set, `rotated_at` NULL: the key in use, at most one (`uq_wa_flow_key_current`).
- `rotated_at` set: replaced then; still valid for 24 h for requests in flight, and deleted
  by the number's next ensure or rotation after that.

`meta_signature_status` is Meta's `business_public_key_signature_status` verbatim, not a
closed CHECK. `last_alert_event_id` is the last `flows` webhook event that re-uploaded this
key, so a retried event does not upload twice (no FK: events are purged at 29 days).

Tenancy: `tenant_id` NOT NULL, composite FK to `whatsapp_phone_numbers(id, tenant_id)` (R2),
RLS ENABLE + FORCE and the house NULLIF policy (R7).

Grants, as 0002: `qualify_app` INSERTs, reads every column EXCEPT `ciphertext`/`key_id` and
updates only the state columns; `qualify_credential` alone reads `ciphertext`/`key_id` and
DELETEs (expired keys). Nobody else has any grant.

Downgrade drops the table: the private keys are lost, and live Flows need a new key.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID as PGUUID

revision = "0204"
down_revision = "0201"
branch_labels = None
depends_on = None

_STATE_COLUMNS = ("uploaded_at", "rotated_at", "meta_signature_status", "last_alert_event_id")
_APP_COLUMNS = (
    "id",
    "tenant_id",
    "phone_number_row_id",
    "public_key_pem",
    "created_at",
    *_STATE_COLUMNS,
)
_CREDENTIAL_COLUMNS = (
    "ciphertext",
    "key_id",
    "tenant_id",
    "phone_number_row_id",
    "created_at",
    "rotated_at",
)


def upgrade() -> None:
    op.create_table(
        "whatsapp_flow_keys",
        sa.Column(
            "id",
            PGUUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            primary_key=True,
        ),
        sa.Column("tenant_id", PGUUID(as_uuid=True), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("phone_number_row_id", PGUUID(as_uuid=True), nullable=False),
        sa.Column("public_key_pem", sa.Text(), nullable=False),
        sa.Column("ciphertext", sa.LargeBinary(), nullable=False),
        sa.Column("key_id", sa.Text(), nullable=False),
        sa.Column("meta_signature_status", sa.Text(), nullable=True),
        sa.Column("last_alert_event_id", PGUUID(as_uuid=True), nullable=True),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rotated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["phone_number_row_id", "tenant_id"],
            ["whatsapp_phone_numbers.id", "whatsapp_phone_numbers.tenant_id"],
            name="fk_wa_flow_key_phone_tenant",
        ),
        sa.CheckConstraint(
            "rotated_at IS NULL OR uploaded_at IS NOT NULL", name="ck_wa_flow_key_rotated_uploaded"
        ),
    )
    op.create_index("ix_wa_flow_key_tenant", "whatsapp_flow_keys", ["tenant_id"])
    op.create_index(
        "ix_wa_flow_key_phone", "whatsapp_flow_keys", ["phone_number_row_id", "created_at"]
    )
    op.create_index(
        "uq_wa_flow_key_pending",
        "whatsapp_flow_keys",
        ["phone_number_row_id"],
        unique=True,
        postgresql_where=sa.text("uploaded_at IS NULL"),
    )
    op.create_index(
        "uq_wa_flow_key_current",
        "whatsapp_flow_keys",
        ["phone_number_row_id"],
        unique=True,
        postgresql_where=sa.text("uploaded_at IS NOT NULL AND rotated_at IS NULL"),
    )
    # No table-level SELECT to qualify_app: it would supersede the column grant (0002).
    op.execute(f"GRANT SELECT ({', '.join(_APP_COLUMNS)}) ON whatsapp_flow_keys TO qualify_app;")
    op.execute("GRANT INSERT ON whatsapp_flow_keys TO qualify_app;")
    op.execute(f"GRANT UPDATE ({', '.join(_STATE_COLUMNS)}) ON whatsapp_flow_keys TO qualify_app;")
    op.execute(
        f"GRANT SELECT ({', '.join(_CREDENTIAL_COLUMNS)}) ON whatsapp_flow_keys "
        "TO qualify_credential;"
    )
    op.execute("GRANT DELETE ON whatsapp_flow_keys TO qualify_credential;")
    # NULLIF is load-bearing (R7) — see 0001's `_enable_rls`.
    op.execute("ALTER TABLE whatsapp_flow_keys ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE whatsapp_flow_keys FORCE ROW LEVEL SECURITY;")
    op.execute(
        """
        CREATE POLICY tenant_isolation ON whatsapp_flow_keys
            USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
            WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid);
        """
    )


def downgrade() -> None:
    op.drop_table("whatsapp_flow_keys")
