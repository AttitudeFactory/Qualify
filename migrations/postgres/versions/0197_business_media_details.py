"""business_media_details: a title, a description and tags on each Galería medium (m-25264111)

Revision ID: 0197
Revises: 0196
Create Date: 2026-12-20

Epic m-25264110. The owner names and describes the photos and videos of the Galería and
tags them, so a medium is found by what it is and the generator can use the words later.
Three columns on `business_media` (0133), written as a whole form by `update_business_media`:

- `title text NOT NULL DEFAULT ''`: an empty title means «not named yet». The service then
  shows the file name (without its extension), so no row is backfilled.
- `description text NOT NULL DEFAULT ''`.
- `tags text[] NOT NULL DEFAULT '{}'`, normalized by the service (lowercase, no repeats,
  at most 20 of 40 characters), with a GIN index (`ix_business_media_tags`) for «filter by
  tag».

RLS, the policy and the grants of 0133 already cover the table: nothing to add. A cut
(CM-3) copies description and tags to each part and names it «<title> (parte N)».

Downgrade drops the index and the columns: what the owners typed is lost.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY

revision = "0197"
down_revision = "0196"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "business_media", sa.Column("title", sa.Text(), nullable=False, server_default="")
    )
    op.add_column(
        "business_media", sa.Column("description", sa.Text(), nullable=False, server_default="")
    )
    op.add_column(
        "business_media",
        sa.Column("tags", ARRAY(sa.Text()), nullable=False, server_default=sa.text("'{}'::text[]")),
    )
    op.create_index("ix_business_media_tags", "business_media", ["tags"], postgresql_using="gin")


def downgrade() -> None:
    op.drop_index("ix_business_media_tags", table_name="business_media")
    op.drop_column("business_media", "tags")
    op.drop_column("business_media", "description")
    op.drop_column("business_media", "title")
