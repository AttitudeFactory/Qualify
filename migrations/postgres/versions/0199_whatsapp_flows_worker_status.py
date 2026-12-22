"""whatsapp_flows: the webhook worker may move a Flow's status (m-25362557)

Revision ID: 0199
Revises: 0198
Create Date: 2026-12-21

Epic m-25362551. Meta reports on the WABA's `flows` webhook field when it throttles, blocks,
publishes or deprecates a Flow (`FLOW_STATUS_CHANGE`). The intake processor runs as
`qualify_webhook_worker`; 0198 (m-25362556) already lets it SELECT `id, tenant_id, waba_id,
meta_flow_id, status, updated_at` for the order-Flow lookup.
`whatsapp.flow_status.PostgresFlowStatusRepository` needs only what 0198 lacks:

- column SELECT on `json_version` (the transition's guard; it stands in for `flow_json`,
  which the 0196 pair CHECK ties to it, so the worker never reads a Flow's JSON);
- column UPDATE on `status, updated_at` only. No INSERT, no DELETE: a webhook for a Flow
  the mirror lacks changes nothing.

No new table and no new column: the owner's notice is derived from the stored status
(`flow_status_notice`). RLS is unchanged (the worker is BYPASSRLS; the code applies the
tenant predicate from the WABA resolution).

Downgrade revokes exactly these grants, never 0198's.
"""

from __future__ import annotations

from alembic import op

revision = "0199"
down_revision = "0198"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("GRANT SELECT (json_version) ON whatsapp_flows TO qualify_webhook_worker;")
    op.execute("GRANT UPDATE (status, updated_at) ON whatsapp_flows TO qualify_webhook_worker;")


def downgrade() -> None:
    op.execute("REVOKE UPDATE (status, updated_at) ON whatsapp_flows FROM qualify_webhook_worker;")
    op.execute("REVOKE SELECT (json_version) ON whatsapp_flows FROM qualify_webhook_worker;")
