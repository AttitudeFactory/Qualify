"""whatsapp_menu_step_positions: where the owner put each step of the menu map (m-25434838)

Revision ID: 0218
Revises: 0217
Create Date: 2026-12-29

One row per (menu, step id) that a person moved by hand; a step without a row is arranged
by the map itself. It is a separate table on purpose (epic m-25434819 §4): never inside the
definition (it rejects extra fields and is compared to know whether there are changes) nor
in `whatsapp_menus` (the row the answering menu uses). Positions belong to the menu, not to
a version, so `step_id` has no foreign key: a row may name a step that is only in a draft,
or one that no longer exists, and the reader ignores the latter.

- Composite FK `(menu_id, tenant_id)` -> `whatsapp_menus (id, tenant_id)`: a row's business
  is always its menu's (R2). `ON DELETE CASCADE`: the rows go with the menu.
- No index besides the primary key: every statement starts from `menu_id`.
- No provenance columns: a person places each step, nothing is derived.

Grants: `qualify_app` alone (SELECT, INSERT, DELETE, UPDATE of `x, y, updated_at`).
`qualify_webhook_worker`, the process that answers customers, has none. Neither has
`qualify_admin`, so `test_rls_policy_shape.py` (which reads the catalogue as that role) does
not see the table: `test_whatsapp_menu_positions_db.py` pins its RLS instead.

Downgrade drops the table: menus open arranged automatically again, nothing else changes.
"""

from __future__ import annotations

from alembic import op

revision = "0218"
down_revision = "0217"
branch_labels = None
depends_on = None

TABLE = "whatsapp_menu_step_positions"
LOCK_TIMEOUT = "SET LOCAL lock_timeout = '5s'"


def upgrade() -> None:
    # The foreign key locks `whatsapp_menus` for a moment: never queue behind a long one.
    op.execute(LOCK_TIMEOUT)
    op.execute(
        f"""
        CREATE TABLE {TABLE} (
            menu_id uuid NOT NULL,
            step_id text NOT NULL,
            tenant_id uuid NOT NULL,
            x integer NOT NULL,
            y integer NOT NULL,
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_wa_menu_step_position PRIMARY KEY (menu_id, step_id),
            CONSTRAINT fk_wa_menu_step_position_menu_tenant
                FOREIGN KEY (menu_id, tenant_id) REFERENCES whatsapp_menus (id, tenant_id)
                ON DELETE CASCADE,
            CONSTRAINT ck_wa_menu_step_position_step_id
                CHECK (length(step_id) BETWEEN 1 AND 64)
        )
        """
    )
    op.execute(f"GRANT SELECT, INSERT, DELETE ON {TABLE} TO qualify_app")
    op.execute(f"GRANT UPDATE (x, y, updated_at) ON {TABLE} TO qualify_app")
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    # NULLIF is load-bearing (R7), see 0001's `_enable_rls`.
    op.execute(
        f"""
        CREATE POLICY tenant_isolation ON {TABLE}
            USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
            WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
        """
    )


def downgrade() -> None:
    op.execute(LOCK_TIMEOUT)
    op.execute(f"DROP TABLE {TABLE}")
