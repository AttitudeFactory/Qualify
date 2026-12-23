"""piece_layers accepts the layers of a data template (m-25042561)

Revision ID: 0213
Revises: 0212
Create Date: 2026-12-23

A data template («Ubicación») draws a picture from what the business saved: no model wrote
anything and the owner typed nothing for that piece, so its root layer has its own `source`,
`'template'` (`model_id` and `prompt_version` NULL). Only the CHECK changes: no new table, so
RLS and grants are 0163's.

**Downgrade.** Template rows may exist by then. They are pieces the owner may have approved or
scheduled, so the downgrade neither deletes nor relabels them (another source would falsify
where they came from) and does not refuse: it puts the old list back as `NOT VALID`. The old
rows stay as they are, and no NEW `'template'` row (nor an update of an old one) is accepted.
`piece_layers` rows are never updated; a template row has no `created_by`, so deleting a user
does not update it either.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision = "0213"
down_revision = "0212"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Never queue behind a long transaction while holding `piece_layers`.
LOCK_TIMEOUT = "SET LOCAL lock_timeout = '5s'"


def _source_check(sources: str) -> str:
    return f"""
    ALTER TABLE piece_layers
        DROP CONSTRAINT piece_layers_source_check,
        ADD CONSTRAINT piece_layers_source_check CHECK (source IN ({sources})) NOT VALID
    """


def upgrade() -> None:
    op.execute(LOCK_TIMEOUT)
    op.execute(_source_check("'model', 'owner_edit', 'owner_photo', 'template'"))
    op.execute("ALTER TABLE piece_layers VALIDATE CONSTRAINT piece_layers_source_check")


def downgrade() -> None:
    op.execute(LOCK_TIMEOUT)
    op.execute(_source_check("'model', 'owner_edit', 'owner_photo'"))
