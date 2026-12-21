"""whatsapp_flows: the webhook worker reads the order Flow (m-25362556)

Revision ID: 0198
Revises: 0197
Create Date: 2026-12-21

A menu's «Formulario de pedido» step sends the business's published WhatsApp Flow. The
webhook handler steps the menu as `qualify_webhook_worker` (tenant-blind, BYPASSRLS, column
grants only — 0057's model), so it needs to read which Flow that is
(`flows.find_order_flow`, joined to `whatsapp_phone_numbers` on the number's own
`tenant_id` and `waba_id`, which the worker already reads per 0057/0060).

Grant: SELECT on exactly the columns the lookup reads — `id`, `tenant_id`, `waba_id`,
`meta_flow_id`, `status`, `updated_at`. Never the JSON, the errors or the creator. No
table, no policy change: RLS on `whatsapp_flows` (0196) is untouched.

Downgrade revokes the grant.
"""

from __future__ import annotations

from alembic import op

revision = "0198"
down_revision = "0197"
branch_labels = None
depends_on = None

_WORKER_COLUMNS = ("id", "tenant_id", "waba_id", "meta_flow_id", "status", "updated_at")


def upgrade() -> None:
    op.execute(
        f"GRANT SELECT ({', '.join(_WORKER_COLUMNS)}) ON whatsapp_flows TO qualify_webhook_worker;"
    )


def downgrade() -> None:
    op.execute(
        f"REVOKE SELECT ({', '.join(_WORKER_COLUMNS)}) ON whatsapp_flows "
        "FROM qualify_webhook_worker;"
    )
