"""whatsapp_flows: the webhook worker tells a live form from a fixed one (m-25379653)

Revision ID: 0211
Revises: 0210
Create Date: 2026-12-22

`flows.find_order_flow` prefers a number's live form (`endpoint_mode = 'live'`, 0203) and falls
back to the fixed one. The menu asks it as `qualify_webhook_worker`, which has column grants
only (0198): SELECT on `endpoint_mode`. No table, no policy change.
"""

from __future__ import annotations

from alembic import op

revision = "0211"
down_revision = "0210"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("GRANT SELECT (endpoint_mode) ON whatsapp_flows TO qualify_webhook_worker;")


def downgrade() -> None:
    op.execute("REVOKE SELECT (endpoint_mode) ON whatsapp_flows FROM qualify_webhook_worker;")
