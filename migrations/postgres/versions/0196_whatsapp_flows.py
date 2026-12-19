"""whatsapp_flows: the mirror of the WhatsApp Flows a business builds (m-25362553)

Revision ID: 0196
Revises: 0195
Create Date: 2026-12-19

Epic m-25362551. A WhatsApp Flow is a form Meta renders inside the chat; Qualify builds its
JSON, uploads it to the WABA and keeps this row as the mirror, the way `whatsapp_templates`
(0060) mirrors message templates. The client and service come in the next tickets; this one
is the table, its model and its repository.

Decisions:

- **Meta first, then the row.** `meta_flow_id` is NOT NULL: the Flow exists in Meta before it
  is saved here, so a failed call leaves no row Meta never heard of. It is UNIQUE *globally*
  (`uq_wa_flow_meta_id`, not per tenant): one Flow belongs to one business even when several
  tenants share Qualify's own WABA, and a future `flows` webhook resolves the tenant by it.
- **Meta takes a list of `categories`; Qualify always sends exactly one**, stored in `category`.
- **A Flow belongs to the WABA**, not to a number. `phone_number_row_id` only records the
  number it was made from; composite FK to `whatsapp_phone_numbers(id, tenant_id)` (R2), so a
  number of another tenant is unbuildable.
- **`status` is a closed CHECK** (`DRAFT`, `PUBLISHED`, `DEPRECATED`, `THROTTLED`, `BLOCKED`,
  the list the ticket fixes). `category` is NOT closed: it is Meta's enum verbatim
  (`LEAD_GENERATION`, `OTHER` …), Meta adds values, and the client validates on create.
- **`flow_json` is the JSON last uploaded to Meta** (the published one once `status` leaves
  `DRAFT`), stored with its `json_version` (e.g. `7.3`): both set or both NULL
  (`ck_wa_flow_json_pair`), an object (never JSON `null`: the model maps `none_as_null`), and
  never NULL once the Flow is not a draft (`ck_wa_flow_published_json`).
- **`validation_errors`** holds Meta's `validation_errors` of the last upload (m-25362554);
  it is here now to avoid a second migration.
- **Provenance:** `pipeline_version` is the code version that produced the saved JSON;
  `created_by_user_id` the person who made the Flow (NULL for a sync).

Tenancy: `tenant_id` NOT NULL, RLS ENABLE + FORCE and the house NULLIF policy (R7).

Grants: `qualify_app` SELECT, INSERT, UPDATE; `qualify_admin` SELECT. Nothing for the
webhook worker (the ticket that reads `flows` webhooks adds its own), nothing for
`qualify_credential`, and nobody may DELETE.

Downgrade drops the table (a Flow can be re-created from Meta, which keeps its own copy).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID

revision = "0196"
down_revision = "0195"
branch_labels = None
depends_on = None

_FLOW_STATUSES = ("DRAFT", "PUBLISHED", "DEPRECATED", "THROTTLED", "BLOCKED")


def _sql_list(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def upgrade() -> None:
    op.create_table(
        "whatsapp_flows",
        sa.Column(
            "id",
            PGUUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            primary_key=True,
        ),
        sa.Column("tenant_id", PGUUID(as_uuid=True), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("waba_id", sa.Text(), nullable=False),
        sa.Column("phone_number_row_id", PGUUID(as_uuid=True), nullable=True),
        sa.Column("meta_flow_id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="DRAFT"),
        sa.Column("json_version", sa.Text(), nullable=True),
        sa.Column("flow_json", JSONB(), nullable=True),
        sa.Column(
            "validation_errors", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        sa.Column(
            "created_by_user_id", PGUUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True
        ),
        sa.Column("pipeline_version", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.UniqueConstraint("meta_flow_id", name="uq_wa_flow_meta_id"),
        # MATCH SIMPLE: a NULL number is not checked; a set one must be the tenant's own.
        sa.ForeignKeyConstraint(
            ["phone_number_row_id", "tenant_id"],
            ["whatsapp_phone_numbers.id", "whatsapp_phone_numbers.tenant_id"],
            name="fk_wa_flow_phone_tenant",
        ),
        sa.CheckConstraint("length(btrim(name)) > 0", name="ck_wa_flow_name_not_blank"),
        sa.CheckConstraint("length(btrim(waba_id)) > 0", name="ck_wa_flow_waba_not_blank"),
        sa.CheckConstraint("length(btrim(meta_flow_id)) > 0", name="ck_wa_flow_meta_id_not_blank"),
        sa.CheckConstraint("length(btrim(category)) > 0", name="ck_wa_flow_category_not_blank"),
        sa.CheckConstraint(
            "length(btrim(pipeline_version)) > 0", name="ck_wa_flow_pipeline_not_blank"
        ),
        sa.CheckConstraint(f"status IN ({_sql_list(_FLOW_STATUSES)})", name="ck_wa_flow_status"),
        sa.CheckConstraint(
            "(flow_json IS NULL) = (json_version IS NULL)", name="ck_wa_flow_json_pair"
        ),
        sa.CheckConstraint(
            "status = 'DRAFT' OR flow_json IS NOT NULL", name="ck_wa_flow_published_json"
        ),
        sa.CheckConstraint(
            "flow_json IS NULL OR jsonb_typeof(flow_json) = 'object'", name="ck_wa_flow_json_object"
        ),
        sa.CheckConstraint(
            "jsonb_typeof(validation_errors) = 'array'", name="ck_wa_flow_errors_array"
        ),
    )
    op.create_index("ix_wa_flow_tenant", "whatsapp_flows", ["tenant_id"])
    op.execute("GRANT SELECT, INSERT, UPDATE ON whatsapp_flows TO qualify_app;")
    op.execute("GRANT SELECT ON whatsapp_flows TO qualify_admin;")
    # NULLIF is load-bearing (R7) — see 0001's `_enable_rls`.
    op.execute("ALTER TABLE whatsapp_flows ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE whatsapp_flows FORCE ROW LEVEL SECURITY;")
    op.execute(
        """
        CREATE POLICY tenant_isolation ON whatsapp_flows
            USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
            WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid);
        """
    )


def downgrade() -> None:
    op.drop_index("ix_wa_flow_tenant", table_name="whatsapp_flows")
    op.drop_table("whatsapp_flows")
