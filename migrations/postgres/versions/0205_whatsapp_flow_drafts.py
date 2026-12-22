"""whatsapp_flow_drafts + whatsapp_flow_tests: the owner's order-form editor (m-25379649)

Revision ID: 0205
Revises: 0203
Create Date: 2026-12-21

WA-22b F-6, `docs/diseno-whatsapp-flows-produccion.md` §2.4. `whatsapp_flows` mirrors what
exists at Meta (`meta_flow_id` NOT NULL), so what the owner is still editing lives here.

- `whatsapp_flow_drafts`: one per WhatsApp number, written on every edit and never sent to
  Meta. `draft` is the owner's form as typed: any JSON object, possibly incomplete.
  `revision` goes up by one per save; a save names the revision it started from.
- `whatsapp_flow_tests`: the number's current «Probar en mi teléfono». `code` travels in the
  message the owner sends from their phone; the webhook spends it once (`used_at`,
  `thread_id`) before `expires_at` and answers THAT chat with the form of `flow_id`.
  A separate table so the webhook worker never sees a draft.

Tenancy: composite FKs to the number, the Flow and the chat (R2); RLS ENABLE + FORCE and the
house NULLIF policy (R7) on both.

Grants: `qualify_app` SELECT, INSERT, UPDATE and `qualify_admin` SELECT on both; the webhook
worker reads a test's lookup columns and writes only `used_at` and `thread_id`. Nobody may
DELETE.

Downgrade drops both tables (drafts not yet published are lost).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID

revision = "0205"
down_revision = "0203"
branch_labels = None
depends_on = None

_TABLES = ("whatsapp_flow_drafts", "whatsapp_flow_tests")
_WORKER_READS = "phone_number_row_id, tenant_id, flow_id, code, expires_at, used_at"


def _timestamp(name: str) -> sa.Column:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    op.create_table(
        "whatsapp_flow_drafts",
        sa.Column("phone_number_row_id", PGUUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", PGUUID(as_uuid=True), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("draft", JSONB(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "updated_by_user_id", PGUUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True
        ),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.ForeignKeyConstraint(
            ["phone_number_row_id", "tenant_id"],
            ["whatsapp_phone_numbers.id", "whatsapp_phone_numbers.tenant_id"],
            name="fk_wa_flow_draft_phone_tenant",
        ),
        sa.CheckConstraint("jsonb_typeof(draft) = 'object'", name="ck_wa_flow_draft_object"),
        sa.CheckConstraint("revision > 0", name="ck_wa_flow_draft_revision"),
    )
    op.create_table(
        "whatsapp_flow_tests",
        sa.Column("phone_number_row_id", PGUUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", PGUUID(as_uuid=True), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("flow_id", PGUUID(as_uuid=True), nullable=False),
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("thread_id", PGUUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_by_user_id", PGUUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True
        ),
        _timestamp("created_at"),
        sa.ForeignKeyConstraint(
            ["phone_number_row_id", "tenant_id"],
            ["whatsapp_phone_numbers.id", "whatsapp_phone_numbers.tenant_id"],
            name="fk_wa_flow_test_phone_tenant",
        ),
        sa.ForeignKeyConstraint(
            ["flow_id", "tenant_id"],
            ["whatsapp_flows.id", "whatsapp_flows.tenant_id"],
            name="fk_wa_flow_test_flow_tenant",
        ),
        sa.ForeignKeyConstraint(
            ["thread_id", "tenant_id"],
            ["threads.id", "threads.tenant_id"],
            name="fk_wa_flow_test_thread_tenant",
        ),
        sa.CheckConstraint("length(code) >= 10", name="ck_wa_flow_test_code_length"),
        sa.CheckConstraint(
            "(used_at IS NULL) = (thread_id IS NULL)", name="ck_wa_flow_test_used_pair"
        ),
    )
    for table in _TABLES:
        op.create_index(f"ix_{table}_tenant", table, ["tenant_id"])
        op.execute(f"GRANT SELECT, INSERT, UPDATE ON {table} TO qualify_app;")
        op.execute(f"GRANT SELECT ON {table} TO qualify_admin;")
        # NULLIF is load-bearing (R7) — see 0001's `_enable_rls`.
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
        op.execute(
            f"""
            CREATE POLICY tenant_isolation ON {table}
                USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
                WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid);
            """
        )
    op.execute(f"GRANT SELECT ({_WORKER_READS}) ON whatsapp_flow_tests TO qualify_webhook_worker;")
    op.execute(
        "GRANT UPDATE (used_at, thread_id) ON whatsapp_flow_tests TO qualify_webhook_worker;"
    )


def downgrade() -> None:
    for table in reversed(_TABLES):
        op.drop_table(table)
