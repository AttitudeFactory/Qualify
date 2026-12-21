"""piece_media_refs: «Usar mi foto» references a photo that cannot go while used (m-25017286)

Revision ID: 0198
Revises: 0197
Create Date: 2026-12-21

ADR 49 §2.6 (decision 6 of the founder and its 2026-11-16 answers 6a-6d): a piece made with
«Usar mi foto» REFERENCES the owner's photo instead of copying it, and the Galería refuses
to remove a photo a piece uses. Only pieces made from now on take a reference (6b): no row
is backfilled; the pieces `gallery_piece.py` makes keep their own copy.

**`piece_media_refs`** — one row per (piece, medium) it uses:

- `tenant_id` + RLS (ENABLE + FORCE, the NULLIF policy), `brand_id` → `brands (id,
  tenant_id)`.
- `draft_id` → `content_drafts (id, tenant_id)` `ON DELETE CASCADE`: deleting the piece
  (the business's deletion, ADR 49 §2.6) takes its references with it.
- exactly one of `business_media_id` → `business_media (id, tenant_id)` or
  `product_media_id` → `product_media (id, tenant_id)` (`ck_piece_media_refs_one_medium`).
  Every key carries `tenant_id` (Postgres checks keys without RLS: a one-column key would
  let business A point at, and probe, business B's medium). The UNIQUE `(id, tenant_id)`
  the keys need is added to both media tables (the pair is unique by construction).
- `UNIQUE NULLS NOT DISTINCT (tenant_id, draft_id, business_media_id, product_media_id)`:
  writing the same reference twice is a no-op (Postgres 15+; production runs pg16).

**The lock is ONE rule in the database, `media_ref_holders(tenant, kind, id)`**, which every
trigger asks. It lists what holds a medium as `(holder_kind, holder_id)` — today only
`('piece', draft_id)` from this table. **m-25192165 extends it** to the brand style's asset
references (ADR 52 §2.4) with `CREATE OR REPLACE FUNCTION` and one more `UNION ALL` branch;
the triggers and their message do not change.

A piece holds its photo unless (ADR 49 §2.6 «Cómo se libera»):

0. the owner discarded it (`status = 'rejected'`, what «Descartar» does — the app never
   deletes a draft row: `qualify_app` has no DELETE on `content_drafts`) or it ended
   `failed` (terminal). A discarded piece that is generated again later needs its photo
   back: if it was removed meanwhile, that generation fails with «La foto que elegiste ya
   no está»;
1. its files were purged (`content_drafts.media_purged_at`, ADR 39) — released by the mark in
   the database, not by the R2 delete, which the bucket lock may refuse;
2. it was published more than 30 days ago (6c) and has nothing still scheduled or being
   published. The publication time is the latest `GREATEST(scheduled_at, updated_at)` of
   its `published` calendar events (an event publishes at or after its time). Drafts,
   approved and scheduled pieces hold with no time limit (6a). So the owner can remove the
   photo on day 31 with no job running: the rule reads the clock when asked.

**Triggers** (`refuse_media_in_use`, SQLSTATE 23001 `restrict_violation`, constraint name
`piece_media_refs_in_use`, which the services translate into the owner's message):

- `business_media` BEFORE UPDATE OF `deleted_at` when a live row gets its tombstone — «Quitar»
  sets the tombstone before it deletes the R2 folder, so a key alone would fire only after
  the files were gone (ADR 49 §2.6 «Por qué la FK sola no alcanza»);
- `business_media` BEFORE DELETE of a LIVE row (a direct delete). A tombstoned row passed the
  rule when it was tombstoned, so the daily reconciler that finishes tombstones never trips;
- `product_media` BEFORE DELETE. `product_media` has no `deleted_at`: removing a product
  photo deletes the row and leaves the file (`catalog.service.remove_media`), so the delete
  itself is where the rule hooks. No tombstone column is added (smallest design: nothing
  else reads product media differently).

The keys are `ON DELETE CASCADE`, not `RESTRICT` as ADR 49 §2.6 sketched: the triggers are
the database's last line for any direct delete, and a key that RESTRICTs would keep refusing
on day 31 (rule 2 above) and break the cascade that deletes a whole business. Once the rule
lets a medium go, its expired references go with it.

The trigger function runs as the caller (SECURITY INVOKER): under `tenant_session` the
tenant's own rows are visible, which is all the rule reads (a medium and its references are
always of the same tenant). It also filters by the medium's `tenant_id` explicitly.

Concurrency: inserting a reference takes the key's `FOR KEY SHARE` on the medium row, and
«Quitar» locks it `FOR UPDATE` first (`business_media.py`), so a piece created while the
photo is removed cannot win both.

Grants: `qualify_app` SELECT, INSERT, DELETE (a «rehacer» with another photo rewrites the
piece's references), `qualify_admin` SELECT.

Downgrade drops the triggers, the functions, the table and the two UNIQUE constraints.
"""

from __future__ import annotations

from alembic import op

revision = "0198"
down_revision = "0197"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    ALTER TABLE business_media
      ADD CONSTRAINT uq_business_media_id_tenant UNIQUE (id, tenant_id);
    ALTER TABLE product_media
      ADD CONSTRAINT uq_product_media_id_tenant UNIQUE (id, tenant_id);

    CREATE TABLE piece_media_refs (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES tenants(id),
        brand_id uuid NOT NULL,
        draft_id uuid NOT NULL,
        business_media_id uuid,
        product_media_id uuid,
        created_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT fk_piece_media_refs_brand FOREIGN KEY (brand_id, tenant_id)
            REFERENCES brands(id, tenant_id),
        CONSTRAINT fk_piece_media_refs_draft FOREIGN KEY (draft_id, tenant_id)
            REFERENCES content_drafts(id, tenant_id) ON DELETE CASCADE,
        CONSTRAINT fk_piece_media_refs_business FOREIGN KEY (business_media_id, tenant_id)
            REFERENCES business_media(id, tenant_id) ON DELETE CASCADE,
        CONSTRAINT fk_piece_media_refs_product FOREIGN KEY (product_media_id, tenant_id)
            REFERENCES product_media(id, tenant_id) ON DELETE CASCADE,
        CONSTRAINT ck_piece_media_refs_one_medium
            CHECK ((business_media_id IS NULL) <> (product_media_id IS NULL)),
        CONSTRAINT uq_piece_media_refs UNIQUE NULLS NOT DISTINCT
            (tenant_id, draft_id, business_media_id, product_media_id)
    );
    CREATE INDEX ix_piece_media_refs_business ON piece_media_refs (business_media_id, tenant_id)
      WHERE business_media_id IS NOT NULL;
    CREATE INDEX ix_piece_media_refs_product ON piece_media_refs (product_media_id, tenant_id)
      WHERE product_media_id IS NOT NULL;

    ALTER TABLE piece_media_refs ENABLE ROW LEVEL SECURITY;
    ALTER TABLE piece_media_refs FORCE ROW LEVEL SECURITY;
    CREATE POLICY tenant_isolation ON piece_media_refs
      USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
      WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid);
    GRANT SELECT, INSERT, DELETE ON piece_media_refs TO qualify_app;
    GRANT SELECT ON piece_media_refs TO qualify_admin;

    -- whether a piece still holds the media it references (ADR 49 §2.6, 6a and 6c)
    CREATE FUNCTION piece_holds_media(p_tenant uuid, p_draft uuid) RETURNS boolean
    LANGUAGE sql STABLE AS $fn$
      SELECT EXISTS (
        SELECT 1 FROM content_drafts d
        WHERE d.id = p_draft AND d.tenant_id = p_tenant AND d.media_purged_at IS NULL
          AND d.status NOT IN ('rejected', 'failed')
          AND (
            EXISTS (SELECT 1 FROM calendar_events e
                    WHERE e.tenant_id = p_tenant AND e.post_id = p_draft
                      AND e.status IN ('scheduled', 'publishing'))
            OR NOT EXISTS (SELECT 1 FROM calendar_events e
                           WHERE e.tenant_id = p_tenant AND e.post_id = p_draft
                             AND e.status = 'published')
            OR (SELECT max(GREATEST(e.scheduled_at, e.updated_at)) FROM calendar_events e
                WHERE e.tenant_id = p_tenant AND e.post_id = p_draft
                  AND e.status = 'published') > now() - interval '30 days'
          )
      )
    $fn$;

    -- what holds one medium; `p_kind` is 'business' or 'product'. m-25192165 adds its
    -- brand-style branch here with CREATE OR REPLACE.
    CREATE FUNCTION media_ref_holders(p_tenant uuid, p_kind text, p_media uuid)
    RETURNS TABLE (holder_kind text, holder_id uuid)
    LANGUAGE sql STABLE AS $fn$
      SELECT DISTINCT 'piece'::text, r.draft_id
      FROM piece_media_refs r
      WHERE r.tenant_id = p_tenant
        AND ((p_kind = 'business' AND r.business_media_id = p_media)
             OR (p_kind = 'product' AND r.product_media_id = p_media))
        AND piece_holds_media(p_tenant, r.draft_id)
    $fn$;

    CREATE FUNCTION refuse_media_in_use() RETURNS trigger
    LANGUAGE plpgsql AS $fn$
    DECLARE
      kind text := CASE TG_TABLE_NAME WHEN 'business_media' THEN 'business' ELSE 'product' END;
      holders text;
    BEGIN
      SELECT string_agg(h.holder_kind || ':' || h.holder_id::text, ',' ORDER BY h.holder_id)
        INTO holders
        FROM media_ref_holders(OLD.tenant_id, kind, OLD.id) h;
      IF holders IS NOT NULL THEN
        RAISE EXCEPTION 'medium % is used by %', OLD.id, holders
          USING ERRCODE = 'restrict_violation', CONSTRAINT = 'piece_media_refs_in_use',
                DETAIL = holders;
      END IF;
      IF TG_OP = 'DELETE' THEN
        RETURN OLD;
      END IF;
      RETURN NEW;
    END
    $fn$;

    CREATE TRIGGER business_media_in_use_tombstone
      BEFORE UPDATE OF deleted_at ON business_media
      FOR EACH ROW WHEN (OLD.deleted_at IS NULL AND NEW.deleted_at IS NOT NULL)
      EXECUTE FUNCTION refuse_media_in_use();
    CREATE TRIGGER business_media_in_use_delete
      BEFORE DELETE ON business_media
      FOR EACH ROW WHEN (OLD.deleted_at IS NULL)
      EXECUTE FUNCTION refuse_media_in_use();
    CREATE TRIGGER product_media_in_use_delete
      BEFORE DELETE ON product_media
      FOR EACH ROW EXECUTE FUNCTION refuse_media_in_use();
    """)


def downgrade() -> None:
    op.execute("""
    DROP TRIGGER product_media_in_use_delete ON product_media;
    DROP TRIGGER business_media_in_use_delete ON business_media;
    DROP TRIGGER business_media_in_use_tombstone ON business_media;
    DROP FUNCTION refuse_media_in_use();
    DROP FUNCTION media_ref_holders(uuid, text, uuid);
    DROP FUNCTION piece_holds_media(uuid, uuid);
    DROP TABLE piece_media_refs;
    ALTER TABLE product_media DROP CONSTRAINT uq_product_media_id_tenant;
    ALTER TABLE business_media DROP CONSTRAINT uq_business_media_id_tenant;
    """)
