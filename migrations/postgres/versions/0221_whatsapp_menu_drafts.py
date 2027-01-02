"""whatsapp_menu_drafts: what the owner is still writing in a WhatsApp menu

Revision ID: 0221
Revises: 0220
Create Date: 2027-01-02

`docs/whatsapp-menu-autoguardado.md`. One row per menu, rewritten on every automatic save: the
editor's form as typed, possibly incomplete or with errors. A version
(`whatsapp_menu_versions`) still only holds a valid menu and is never rewritten.

- `form` NULL: nothing pending. A draft is emptied, never deleted, so `revision` keeps going
  up and an old tab can never match a restarted count.
- `form_version`: the shape `form` was written in. `base_version`: the newest version number
  the editor had seen (0: none). `from_version_id`: the version the edit started from.
- `ai_model_id`, `ai_prompt_version`: the last AI change the draft holds, both or neither, as
  in 0219. They move to the version when it is saved.
- Composite FK `(menu_id, tenant_id)` -> `whatsapp_menus`: a row's business is always its
  menu's (R2); `ON DELETE CASCADE`. Composite FK `(from_version_id, menu_id)`: only a version
  of this same menu.
- The size CHECK (1 MB) only backs the service's own limit (512 KB).
- No index besides the primary key: every statement starts from `menu_id`.

Grants: `qualify_app` SELECT, INSERT and UPDATE of what a save changes, no DELETE;
`qualify_admin` SELECT. `qualify_webhook_worker`, the process that answers customers, has
none: that is what guarantees a draft never reaches a customer.

Downgrade drops the table: unpublished drafts are lost, the versions are not.
"""

from __future__ import annotations

from alembic import op

revision = "0221"
down_revision = "0220"
branch_labels = None
depends_on = None

TABLE = "whatsapp_menu_drafts"
LOCK_TIMEOUT = "SET LOCAL lock_timeout = '5s'"
UPDATABLE = (
    "form, form_version, base_version, from_version_id, revision, ai_model_id, "
    "ai_prompt_version, updated_by_user_id, updated_at"
)


def upgrade() -> None:
    # The foreign keys lock the menu tables for a moment: never queue behind a long one.
    op.execute(LOCK_TIMEOUT)
    op.execute(
        f"""
        CREATE TABLE {TABLE} (
            menu_id uuid NOT NULL,
            tenant_id uuid NOT NULL,
            form jsonb,
            form_version integer NOT NULL,
            base_version integer NOT NULL,
            from_version_id uuid,
            revision integer NOT NULL DEFAULT 1,
            ai_model_id text,
            ai_prompt_version text,
            updated_by_user_id uuid REFERENCES users (id),
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_wa_menu_draft PRIMARY KEY (menu_id),
            CONSTRAINT fk_wa_menu_draft_menu_tenant
                FOREIGN KEY (menu_id, tenant_id) REFERENCES whatsapp_menus (id, tenant_id)
                ON DELETE CASCADE,
            CONSTRAINT fk_wa_menu_draft_from_version
                FOREIGN KEY (from_version_id, menu_id)
                REFERENCES whatsapp_menu_versions (id, menu_id),
            CONSTRAINT ck_wa_menu_draft_form_object CHECK (jsonb_typeof(form) = 'object'),
            CONSTRAINT ck_wa_menu_draft_form_size CHECK (octet_length(form::text) <= 1048576),
            CONSTRAINT ck_wa_menu_draft_form_version CHECK (form_version > 0),
            CONSTRAINT ck_wa_menu_draft_base_version CHECK (base_version >= 0),
            CONSTRAINT ck_wa_menu_draft_revision CHECK (revision > 0),
            CONSTRAINT ck_wa_menu_draft_ai CHECK (
                (ai_model_id IS NULL AND ai_prompt_version IS NULL)
                OR (length(ai_model_id) > 0 AND length(ai_prompt_version) > 0
                    AND ai_model_id IS NOT NULL AND ai_prompt_version IS NOT NULL)
            )
        )
        """
    )
    op.execute(f"GRANT SELECT, INSERT ON {TABLE} TO qualify_app")
    op.execute(f"GRANT UPDATE ({UPDATABLE}) ON {TABLE} TO qualify_app")
    op.execute(f"GRANT SELECT ON {TABLE} TO qualify_admin")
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
