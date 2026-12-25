"""conversation_outbox: a request key, so a retried «Enviar» queues once (m-25407367)

Revision ID: 0216
Revises: 0215
Create Date: 2026-12-24

A hand-written Instagram reply could be queued twice: the row was committed, the call then
raised, the screen kept the text and the person pressed «Enviar» again.

- `request_key` (NULLable) — the sender's idempotency key. `uq_conv_outbox_request_key
  (tenant_id, request_key)`: a second enqueue with the same key returns the row already
  queued (`INSERT … ON CONFLICT DO NOTHING`) instead of a second message. NULLs are
  distinct, so the rows that carry none are not constrained.

RLS: no new table; `conversation_outbox` keeps its 0065 policy and its grants
(table-level, so they cover the new column).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0216"
down_revision = "0215"
branch_labels = None
depends_on = None

_TABLE = "conversation_outbox"


def upgrade() -> None:
    op.add_column(_TABLE, sa.Column("request_key", sa.Text(), nullable=True))
    op.create_check_constraint(
        "ck_conversation_outbox_request_key_not_blank",
        _TABLE,
        "request_key IS NULL OR length(btrim(request_key)) > 0",
    )
    op.create_unique_constraint("uq_conv_outbox_request_key", _TABLE, ["tenant_id", "request_key"])


def downgrade() -> None:
    op.drop_constraint("uq_conv_outbox_request_key", _TABLE, type_="unique")
    op.drop_constraint("ck_conversation_outbox_request_key_not_blank", _TABLE, type_="check")
    op.drop_column(_TABLE, "request_key")
