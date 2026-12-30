"""whatsapp_menu_versions: which model changed the menu, and with which instructions (m-25434965)

Revision ID: 0219
Revises: 0218
Create Date: 2026-12-30

A version may be saved with changes the owner asked the AI for. Provenance (docs/arquitectura.md
§1.6): `ai_model_id` and `ai_prompt_version` are those of the last AI change the saved draft
holds. Both NULL: no AI change in it, or one the owner undid before saving; also every version
from before, whose origin was never recorded, so nothing is backfilled. A CHECK keeps the pair
whole. The owner's request is not stored.

Two nullable columns on the version and not a table of its own: it is one fact per version,
written in the same INSERT and as immutable as the rest of the row.

Grants: none to change. `qualify_app` and `qualify_admin` hold table-level SELECT (and INSERT),
which reach the new columns; UPDATE is granted by column and does not. `qualify_webhook_worker`
reads by column and gets neither.

Downgrade drops the columns: the origin of those versions is lost, the menus are not.
"""

from __future__ import annotations

from alembic import op

revision = "0219"
down_revision = "0218"
branch_labels = None
depends_on = None

TABLE = "whatsapp_menu_versions"
CHECK = "ck_wa_menu_version_ai"
LOCK_TIMEOUT = "SET LOCAL lock_timeout = '5s'"


def upgrade() -> None:
    op.execute(LOCK_TIMEOUT)
    op.execute(
        f"""
        ALTER TABLE {TABLE}
            ADD COLUMN ai_model_id text,
            ADD COLUMN ai_prompt_version text,
            ADD CONSTRAINT {CHECK} CHECK (
                (ai_model_id IS NULL AND ai_prompt_version IS NULL)
                OR (length(ai_model_id) > 0 AND length(ai_prompt_version) > 0
                    AND ai_model_id IS NOT NULL AND ai_prompt_version IS NOT NULL)
            )
        """
    )


def downgrade() -> None:
    op.execute(LOCK_TIMEOUT)
    op.execute(
        f"""
        ALTER TABLE {TABLE}
            DROP CONSTRAINT {CHECK},
            DROP COLUMN ai_prompt_version,
            DROP COLUMN ai_model_id
        """
    )
