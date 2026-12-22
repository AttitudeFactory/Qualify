"""whatsapp_flow_alerts: what Meta reported about a Flow's endpoint (m-25379655)

Revision ID: 0212
Revises: 0211
Create Date: 2026-12-22

Meta's `flows` webhook warns before it limits or blocks a Flow with an endpoint
(`docs/diseno-whatsapp-flows-produccion.md` §3.6). One row per webhook event: an `ENDPOINT_*`
alert, or an alert about the number's public key. Written by
`qualify_api.whatsapp.flow_alerts`.

`source_event_id` is the `meta_webhook_events` row it came from, UNIQUE so a retried event is
stored once (no FK: events are purged at 29 days). `severity` 0 = stored only, 1 = notify,
2 = worse. `active` false = Meta says the metric went back past `threshold`.
`operator_notified_at` is set when the team's channel accepted the message.

`whatsapp_flows.status_event_at` is Meta's time of the last `FLOW_STATUS_CHANGE` applied, so a
late redelivery of an older one never moves the status back. NULL = accept the next one.

RLS ENABLE + FORCE with the house NULLIF policy (R7). `qualify_webhook_worker` inserts, reads
and marks a row notified; `qualify_app` and `qualify_admin` only read. No customer data.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID as PGUUID

revision = "0212"
down_revision = "0211"
branch_labels = None
depends_on = None

_TABLE = "whatsapp_flow_alerts"
_WORKER_INSERTS = (
    "tenant_id, flow_id, source_event_id, alert_type, active, public_key, severity, "
    "threshold, value, occurred_at"
)
_WORKER_READS = (
    "id, tenant_id, flow_id, source_event_id, alert_type, active, public_key, severity, "
    "threshold, occurred_at, operator_notified_at"
)


def upgrade() -> None:
    op.add_column(
        "whatsapp_flows", sa.Column("status_event_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.execute(
        "GRANT SELECT (status_event_at), UPDATE (status_event_at) ON whatsapp_flows "
        "TO qualify_webhook_worker;"
    )
    op.create_table(
        _TABLE,
        sa.Column(
            "id",
            PGUUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            primary_key=True,
        ),
        sa.Column("tenant_id", PGUUID(as_uuid=True), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("flow_id", PGUUID(as_uuid=True), nullable=False),
        sa.Column("source_event_id", PGUUID(as_uuid=True), nullable=False),
        sa.Column("alert_type", sa.Text(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("public_key", sa.Boolean(), nullable=False),
        sa.Column("severity", sa.SmallInteger(), nullable=False),
        sa.Column("threshold", sa.Double(), nullable=True),
        sa.Column("value", sa.Double(), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("operator_notified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["flow_id", "tenant_id"],
            ["whatsapp_flows.id", "whatsapp_flows.tenant_id"],
            name="fk_wa_flow_alert_flow_tenant",
        ),
        sa.UniqueConstraint("source_event_id", name="uq_wa_flow_alert_event"),
        sa.CheckConstraint("severity BETWEEN 0 AND 2", name="ck_wa_flow_alert_severity"),
    )
    op.create_index("ix_wa_flow_alert_tenant", _TABLE, ["tenant_id"])
    op.create_index("ix_wa_flow_alert_flow", _TABLE, ["flow_id", "alert_type", "occurred_at"])
    op.execute(f"GRANT SELECT ON {_TABLE} TO qualify_app, qualify_admin;")
    op.execute(f"GRANT SELECT ({_WORKER_READS}) ON {_TABLE} TO qualify_webhook_worker;")
    op.execute(f"GRANT INSERT ({_WORKER_INSERTS}) ON {_TABLE} TO qualify_webhook_worker;")
    op.execute(f"GRANT UPDATE (operator_notified_at) ON {_TABLE} TO qualify_webhook_worker;")
    # NULLIF is load-bearing (R7) — see 0001's `_enable_rls`.
    op.execute(f"ALTER TABLE {_TABLE} ENABLE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE {_TABLE} FORCE ROW LEVEL SECURITY;")
    op.execute(
        f"""
        CREATE POLICY tenant_isolation ON {_TABLE}
            USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
            WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid);
        """
    )


def downgrade() -> None:
    op.drop_table(_TABLE)
    op.drop_column("whatsapp_flows", "status_event_at")  # takes its grants with it
