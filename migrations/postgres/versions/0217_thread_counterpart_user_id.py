"""threads.counterpart_user_id: the WhatsApp customer's business-scoped user id (m-25418365)

Revision ID: 0217
Revises: 0216
Create Date: 2026-12-26

Meta may omit a WhatsApp customer's number and send only a business-scoped user id (BSUID).
The same customer arrives sometimes with the number and sometimes without, so the chat
remembers the id and both find it (`whatsapp.repository.resolve_identity`).

- `counterpart_user_id` (text, NULL): set only on WhatsApp threads whose messages carried
  one; NULL for every other row, nothing to backfill.
- `ix_thread_counterpart_user`: `(connection_id, counterpart_user_id)` partial, NOT unique:
  one customer can end up with two chats (one per identity) and they are never merged.

Plain `CREATE INDEX`, not `CONCURRENTLY` (every revision here runs in a transaction, as
0192): the column is new, so the partial index holds no row. `ADD COLUMN` without a default
is a catalogue change; `lock_timeout` so it never queues behind a long transaction.

RLS and grants are unchanged: `threads` keeps its 0004 policy, and its grants are
table-level (0004, 0057), so they cover the new column.
"""

from __future__ import annotations

from alembic import op

revision = "0217"
down_revision = "0216"
branch_labels = None
depends_on = None

LOCK_TIMEOUT = "SET LOCAL lock_timeout = '5s'"


def upgrade() -> None:
    op.execute(LOCK_TIMEOUT)
    op.execute("ALTER TABLE threads ADD COLUMN counterpart_user_id text")
    op.execute(
        "CREATE INDEX ix_thread_counterpart_user ON threads (connection_id, counterpart_user_id) "
        "WHERE counterpart_user_id IS NOT NULL"
    )


def downgrade() -> None:
    op.execute(LOCK_TIMEOUT)
    op.execute("DROP INDEX IF EXISTS ix_thread_counterpart_user")
    op.execute("ALTER TABLE threads DROP COLUMN IF EXISTS counterpart_user_id")
