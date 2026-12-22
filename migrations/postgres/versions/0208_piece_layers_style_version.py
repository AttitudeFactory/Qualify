"""piece_layers remembers the brand style a slide was drawn with (m-25192166)

Revision ID: 0208
Revises: 0207
Create Date: 2026-12-22

Ticket m-25192166 (epic m-25042540, ADR 52 §2.4 and §2.7). A piece drawn with the brand's
style pins the version it used, so changing its text later draws it with that same version,
whatever the brand uses by then. Nothing writes these columns yet (`QUALIFY_BRAND_STYLE` off).

**`piece_layers`** gains three columns, all NULL for a slide drawn with `layer_still`:

- `style_version_id` — composite FK to `brand_style_versions (tenant_id, brand_id, id)`: a
  slide never pins another brand's version, not even of the same business. NO ACTION, like
  `cutout_id` (0205): versions are never deleted by the app;
- `recipe_variant_id` — the library's variant (`product_hero.side`), or the recipe's own name
  in a hand-ported style. `layout_id` keeps the recipe's name (`product_hero`): its 0163 CHECK
  takes no dots;
- `recipe_library_version` — NULL for a hand-ported style, which has no library. A CHECK
  cannot see the version's own library, so `layer_store` compares them.

CHECKs: a recipe if and only if a style; a library version and a cutout only with a style.

**The media lock:** `brand_style_version_holds_media` (0201) gains its third case, a version
pinned by a piece, for as long as that piece holds media (`piece_holds_media`, 0200: a
published one for 30 days, a discarded one never), the rule of a piece's own photo and of its
cutout.

**Locks.** Adding a nullable column rewrites nothing. The FK and the CHECKs are `NOT VALID`:
they hold for every new row, and there is nothing to validate because the columns are new and
nothing has written `cutout_id`. The validation scan would run under the ACCESS EXCLUSIVE lock
this transaction already has. The partial index starts empty, but building it still reads the
table once (plain, not CONCURRENTLY, as in 0163). `lock_timeout` as in 0205.

Row security and grants are the table's own (0163).

**Downgrade** refuses while a slide drawn with a style exists: the piece would lose which
style it was drawn with. Then it restores the 0201 function and drops the columns.
"""

from __future__ import annotations

from alembic import op

revision = "0208"
down_revision = "0207"
branch_labels = None
depends_on = None

#: Never queue behind a long transaction while holding `piece_layers`.
LOCK_TIMEOUT = "SET LOCAL lock_timeout = '5s'"

#: The two cases of 0201, kept as they are.
_ACTIVE_OR_FAVORITE = """EXISTS (SELECT 1 FROM brand_style_active a
                       WHERE a.tenant_id = p_tenant AND a.version_id = p_version)
               OR EXISTS (SELECT 1 FROM brand_style_favorites f
                          WHERE f.tenant_id = p_tenant AND f.version_id = p_version)"""

_PINNED_BY_A_PIECE = """
               OR EXISTS (SELECT 1 FROM piece_layers l
                          WHERE l.tenant_id = p_tenant AND l.style_version_id = p_version
                            AND piece_holds_media(p_tenant, l.draft_id))"""


def _version_holds_media(cases: str) -> str:
    return f"""
    CREATE OR REPLACE FUNCTION brand_style_version_holds_media(p_tenant uuid, p_version uuid)
    RETURNS boolean
    LANGUAGE sql STABLE AS $fn$
      SELECT EXISTS (
        SELECT 1 FROM brand_style_versions v
        JOIN brands b ON b.id = v.brand_id AND b.tenant_id = v.tenant_id
        WHERE v.tenant_id = p_tenant AND v.id = p_version
          AND ({cases})
      )
    $fn$;
    """


def upgrade() -> None:
    op.execute(LOCK_TIMEOUT)
    op.execute("""
    ALTER TABLE piece_layers
        ADD COLUMN style_version_id uuid,
        ADD COLUMN recipe_variant_id text,
        ADD COLUMN recipe_library_version integer,
        ADD CONSTRAINT fk_piece_layers_style_version
            FOREIGN KEY (tenant_id, brand_id, style_version_id)
            REFERENCES brand_style_versions (tenant_id, brand_id, id) NOT VALID,
        ADD CONSTRAINT ck_piece_layers_style_recipe
            CHECK ((style_version_id IS NULL) = (recipe_variant_id IS NULL)) NOT VALID,
        ADD CONSTRAINT ck_piece_layers_style_only CHECK (
            style_version_id IS NOT NULL
            OR (recipe_library_version IS NULL AND cutout_id IS NULL)) NOT VALID,
        ADD CONSTRAINT ck_piece_layers_recipe_values CHECK (
            recipe_variant_id <> '' AND recipe_library_version > 0) NOT VALID;
    CREATE INDEX ix_piece_layers_style_version ON piece_layers (tenant_id, style_version_id)
        WHERE style_version_id IS NOT NULL;
    """)
    op.execute(_version_holds_media(_ACTIVE_OR_FAVORITE + _PINNED_BY_A_PIECE))


def downgrade() -> None:
    op.execute(LOCK_TIMEOUT)
    op.execute("""
    DO $$
    BEGIN
        -- scoped to this check: every tenant's rows, then RLS back on for the rest
        PERFORM set_config('row_security', 'off', true);
        IF EXISTS (SELECT 1 FROM piece_layers WHERE style_version_id IS NOT NULL) THEN
            RAISE EXCEPTION 'downgrade 0208 refused: pieces drawn with a brand style exist '
                            '(they would lose which style they were drawn with)'
                USING ERRCODE = '23514';
        END IF;
        PERFORM set_config('row_security', 'on', true);
    END
    $$;
    """)
    op.execute(_version_holds_media(_ACTIVE_OR_FAVORITE))
    op.execute("""
    DROP INDEX ix_piece_layers_style_version;
    ALTER TABLE piece_layers
        DROP CONSTRAINT ck_piece_layers_recipe_values,
        DROP CONSTRAINT ck_piece_layers_style_only,
        DROP CONSTRAINT ck_piece_layers_style_recipe,
        DROP CONSTRAINT fk_piece_layers_style_version,
        DROP COLUMN recipe_library_version,
        DROP COLUMN recipe_variant_id,
        DROP COLUMN style_version_id;
    """)
