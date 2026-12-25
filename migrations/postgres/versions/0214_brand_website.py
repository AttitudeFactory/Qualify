"""brand website: the business's own web page, next to its address

Revision ID: 0214
Revises: 0213
Create Date: 2026-12-23

Ticket m-25396352. `brand_business_info.website` (1-60 characters, optional): the page the
owner wrote, as `qualify_api.business_info.website.clean_website` leaves it (no scheme), to be
printed on an image. Owner input only; `updated_by` / `updated_at` are the row's. The table's
RLS and grants (0207) cover the column.

Downgrade drops the column with what the owners typed.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0214"
down_revision = "0213"
branch_labels = None
depends_on = None

#: Never queue behind a long transaction.
LOCK_TIMEOUT = "SET LOCAL lock_timeout = '5s'"

_TABLE = "brand_business_info"
_CHECK = "ck_brand_business_info_website"


def upgrade() -> None:
    op.execute(LOCK_TIMEOUT)
    op.add_column(_TABLE, sa.Column("website", sa.Text(), nullable=True))
    op.create_check_constraint(
        _CHECK, _TABLE, "website IS NULL OR char_length(btrim(website)) BETWEEN 1 AND 60"
    )


def downgrade() -> None:
    op.execute(LOCK_TIMEOUT)
    op.drop_constraint(_CHECK, _TABLE, type_="check")
    op.drop_column(_TABLE, "website")
