"""content_drafts.try_key: a «Probar esta parte» draft is a loose AI part (m-25205601)

Revision ID: 0195
Revises: 0194
Create Date: 2026-12-19

«Probar esta parte» (ADR 50 §13, m-25205601; plan in `.claude/plan-m-25205601-probar-parte.md`)
lets the owner make ONE AI part of a Clip (one vista previa, a 480p draft) before the Clip
exists. That part is a `CLIP` draft with no parent and no `part_index`, which migration 0119's
CHECK (`(parent_draft_id IS NULL) = (part_index IS NULL)`) already allows; what tells it
apart from a piece the owner made is this column.

- `try_key` (uuid, NULL-able): the caller's idempotency key of the try — the same key never
  creates a second one. NULL on every other draft and on every row written before this
  revision (nothing to backfill). A try is never listed as a piece: every owner-facing list
  and counter reads `parent_draft_id IS NULL AND try_key IS NULL` (`creative.pieces.
  top_level_piece`); the retention purge deliberately does not, so an expired try is purged
  like any other draft.
- `uq_content_drafts_try_key`: UNIQUE `(tenant_id, try_key) WHERE try_key IS NOT NULL`, the
  pattern of `uq_content_drafts_request_key` (0070) — partial: every other row is out of it.

RLS and grants are unchanged: `content_drafts` keeps ENABLE + FORCE and its NULLIF policy
(0009), and the grants are table-level (0009, 0147), so they cover the new column.
"""

from alembic import op

revision = "0195"
down_revision = "0194"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE content_drafts ADD COLUMN try_key uuid")
    op.execute(
        "CREATE UNIQUE INDEX uq_content_drafts_try_key "
        "ON content_drafts (tenant_id, try_key) WHERE try_key IS NOT NULL"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_content_drafts_try_key")
    op.execute("ALTER TABLE content_drafts DROP COLUMN IF EXISTS try_key")
