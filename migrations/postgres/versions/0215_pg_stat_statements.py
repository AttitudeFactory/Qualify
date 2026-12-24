"""pg_stat_statements: what each kind of query costs, readable by the owner only

Revision ID: 0215
Revises: 0214
Create Date: 2026-12-24

Ticket m-25398457. The extension adds two views and their functions, no table: there is no
tenant data of ours to put under RLS. It holds the normalised text of every business's
statements, so the access `CREATE EXTENSION` gives PUBLIC is taken away: only the owner (a
superuser) reads it.

It counts only where the server preloads the library (`deploy/docker-compose.prod.yml`).
Elsewhere (local, CI) creating it works and only reading it fails.

Downgrade drops the extension with what it counted.
"""

from __future__ import annotations

from alembic import op

revision = "0215"
down_revision = "0214"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_stat_statements")
    op.execute("REVOKE ALL ON pg_stat_statements, pg_stat_statements_info FROM PUBLIC")
    op.execute(
        "REVOKE ALL ON FUNCTION pg_stat_statements(boolean), pg_stat_statements_info() FROM PUBLIC"
    )


def downgrade() -> None:
    op.execute("DROP EXTENSION IF EXISTS pg_stat_statements")
