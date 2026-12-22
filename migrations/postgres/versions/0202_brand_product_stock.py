"""brand_products.stock_qty: optional stock per product (m-25379651)

Revision ID: 0202
Revises: 0204
Create Date: 2026-12-21

Epic m-25362551, `docs/diseno-whatsapp-flows-produccion.md` §3.5. NULL means «the business
does not track stock»: the product is always offered. Existing rows stay NULL.

No new grants: `qualify_app` and `qualify_admin` hold table-level privileges (0038), and
`qualify_webhook_worker` reads only the columns 0059 names, which do not need this one yet.
RLS is unchanged.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0202"
down_revision = "0204"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("brand_products", sa.Column("stock_qty", sa.Integer(), nullable=True))
    op.create_check_constraint("ck_brand_products_stock_qty", "brand_products", "stock_qty >= 0")


def downgrade() -> None:
    op.drop_constraint("ck_brand_products_stock_qty", "brand_products", type_="check")
    op.drop_column("brand_products", "stock_qty")
