"""WhatsApp: the notice a customer gets while the business is closed (m-25460500)

Revision ID: 0220
Revises: 0219
Create Date: 2026-12-31

**`whatsapp_phone_numbers`** gains the owner's settings, one per number: whether the notice is
sent (off by default), its text (NULL = the default one), whether orders are taken while closed
(yes by default, as today), and when and who saved them. Columns and not a table: one fact per
number, like the map point of 0140. Owner input, so `updated_at` / `updated_by` is the
provenance. The hours are not copied: they stay in `brand_opening_hours` (0207).

**`whatsapp_outbox.closed_since`**: only the notice's row has it, and it holds the moment the
closed period it was sent for began. It does two jobs. It is the durable «once per closed
period» mark (`uq_wa_outbox_closed_notice`), written in the same INSERT as the message itself,
so there is never a mark without a notice; and it tells the inbox that this automatic message
answered nothing (`inbox.awaiting`).

Grants. `qualify_app` and `qualify_admin` hold table-level privileges on both tables, which
reach the new columns. `qualify_webhook_worker`, the role that answers customers, reads by
column and gets SELECT on:

- the three settings it applies, not who saved them;
- the week in `brand_opening_hours`, and the business's clock in `tenants` (`timezone`, and
  `country` for how the time is written). It had nothing on either table; the client's name
  and the rest stay out of its reach;
- the `whatsapp_outbox` columns that say whether the notice or a person's message already went
  out. It could only INSERT there. Never `payload`, the body of the message.

Downgrade drops the columns and takes the grants back. The settings are lost (the owner enters
them again); notices already sent stay as ordinary automatic messages.
"""

from __future__ import annotations

from alembic import op

revision = "0220"
down_revision = "0219"
branch_labels = None
depends_on = None

LOCK_TIMEOUT = "SET LOCAL lock_timeout = '5s'"
WORKER = "qualify_webhook_worker"
WORKER_SELECT = {
    "whatsapp_phone_numbers": "closed_notice_enabled, closed_notice_text, closed_takes_orders",
    "brand_opening_hours": "tenant_id, brand_id, weekday, opens_at, closes_at",
    "tenants": "id, timezone, country",
    "whatsapp_outbox": "thread_id, wamid, kind, status, created_at, closed_since",
}


def upgrade() -> None:
    op.execute(LOCK_TIMEOUT)
    op.execute(
        """
        ALTER TABLE whatsapp_phone_numbers
            ADD COLUMN closed_notice_enabled boolean NOT NULL DEFAULT false,
            ADD COLUMN closed_notice_text text,
            ADD COLUMN closed_takes_orders boolean NOT NULL DEFAULT true,
            ADD COLUMN closed_notice_updated_at timestamptz,
            ADD COLUMN closed_notice_updated_by uuid REFERENCES users (id),
            ADD CONSTRAINT ck_wa_phone_closed_notice_text CHECK (
                closed_notice_text IS NULL OR (btrim(closed_notice_text) <> ''
                AND char_length(closed_notice_text) <= 500)
            )
        """
    )
    op.execute(
        """
        ALTER TABLE whatsapp_outbox
            ADD COLUMN closed_since timestamptz,
            ADD CONSTRAINT ck_wa_outbox_closed_since CHECK (
                closed_since IS NULL OR (kind = 'automation' AND thread_id IS NOT NULL)
            )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_wa_outbox_closed_notice ON whatsapp_outbox "
        "(thread_id, closed_since) WHERE closed_since IS NOT NULL"
    )
    for table, columns in WORKER_SELECT.items():
        op.execute(f"GRANT SELECT ({columns}) ON {table} TO {WORKER}")


def downgrade() -> None:
    op.execute(LOCK_TIMEOUT)
    for table, columns in WORKER_SELECT.items():
        op.execute(f"REVOKE SELECT ({columns}) ON {table} FROM {WORKER}")
    op.execute("DROP INDEX uq_wa_outbox_closed_notice")
    op.execute(
        """
        ALTER TABLE whatsapp_outbox
            DROP CONSTRAINT ck_wa_outbox_closed_since,
            DROP COLUMN closed_since
        """
    )
    op.execute(
        """
        ALTER TABLE whatsapp_phone_numbers
            DROP CONSTRAINT ck_wa_phone_closed_notice_text,
            DROP COLUMN closed_notice_updated_by,
            DROP COLUMN closed_notice_updated_at,
            DROP COLUMN closed_takes_orders,
            DROP COLUMN closed_notice_text,
            DROP COLUMN closed_notice_enabled
        """
    )
