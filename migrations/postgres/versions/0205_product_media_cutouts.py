"""product_media_cutouts: the owner-approved cutout of a product photo (m-25042551)

Revision ID: 0205
Revises: 0202
Create Date: 2026-12-22

Ticket m-25042551 (epic m-25042540, ADR 52 §2.7-§2.8): each new product photo is cut out by
AI once, the owner compares it with the original, and only an approved cutout may enter a
piece. The original photo is never touched.

**`product_media_cutouts`** — one row per paid attempt; `version` counts them per photo:

- the subject: `brand_id` (composite FK, CASCADE), `source_media_id` (composite FK to
  `product_media (id, tenant_id, brand_id)`, `ON DELETE SET NULL (source_media_id)`) and
  `source_object_key`. **Why SET NULL and not CASCADE:** the row is the provenance of a paid
  call and a published piece may still pin it, so it outlives the photo; what protects the
  photo while a piece needs it is the lock below, with the 30-day rule of 0200. A row without
  its photo is never listed, never approved again and never cut;
- how: `method` (`seedream_key` with its `key_color`, which the worker chooses from the
  photo when it starts the call; `claude_outline` with its `outline` polygons), `attempt` (1,
  or 2 = the other key after the automatic refusal), `key_left` (the share of the product
  that still had the key's tone: what the refusal reads) and `trigger` (who opened it:
  `upload` · `owner` count against the business's daily cap; `retry` · `second_way` are the
  same photo going on);
- its life: `pending` → `ready` · `failed`; `failed` → `ready` (the better refused cut, when
  the outline gave nothing either); `ready` → `approved` · `rejected`; `approved` →
  `retired` (another version of the photo was approved, or the owner stopped using it);
  `rejected` · `retired` → `approved` (the owner changed their mind: no new paid call).
  `vendor_request_started_at` is stamped BEFORE the paid call (ADR 41: never paid twice);
- the files (R2 through `ObjectGate`, outside `t/`): `object_key`, the image the owner looks
  at, for BOTH methods, and `raw_object_key`, the vendor's image as it came;
- provenance: model, prompt, pipeline and pricing versions, `quoted_usd`, `cost_usd`.
  `creation_charge_id` exists to say it is empty: a CHECK keeps it NULL (founder, F8).

At most one approved cutout per photo: a partial unique index.

**`piece_layers.cutout_id`** (ADR 52 §2.7; written by m-25192166) pins the cutout a slide was
drawn with. `refuse_unapproved_cutout` lets a layer take only an approved cutout of its own
brand — or one an earlier layer of the same piece already pinned, so an old piece can be
drawn again after its cutout was retired. The FK is NO ACTION: it refuses like RESTRICT, but
is checked at the end of the statement, so deleting a whole brand still cascades.

**The delete lock:** `media_ref_holders` (0200, 0201) gains the pieces that pin a cutout of
the photo, by the same `piece_holds_media`.

**`creative_jobs`** gains the kind `product_cutout` with its subject `product_cutout_id`
(CASCADE), one job per row, on the Seedream pool of 0155.

RLS: ENABLE + FORCE with the house NULLIF policy. Grants: `qualify_app` SELECT, INSERT, UPDATE
(no DELETE: provenance of a paid call); `qualify_admin` SELECT.

**Downgrade** refuses while a cutout or a cutout job exists, then restores the constraints and
the 0201 `media_ref_holders` and drops the column, the trigger and the table.
"""

from __future__ import annotations

from alembic import op

revision = "0205"
down_revision = "0202"
branch_labels = None
depends_on = None

#: Never queue behind a long transaction while holding `creative_jobs` or `piece_layers`.
LOCK_TIMEOUT = "SET LOCAL lock_timeout = '5s'"

_TABLE = "product_media_cutouts"
_JOBS = "creative_jobs"
_OLD_KINDS = (
    "('preview', 'final', 'presenter', 'carousel_scene', 'seasonal_video', 'sticker_character', "
    "'business_character')"
)
_NEW_KINDS = (
    "('preview', 'final', 'presenter', 'carousel_scene', 'seasonal_video', 'sticker_character', "
    "'business_character', 'product_cutout')"
)


def _subject(columns: str) -> str:
    return (
        f"num_nonnulls({columns}) = 1 "
        "AND (attempt IS NULL) = (seasonal_media_id IS NULL) "
        "AND (attempt IS NULL OR attempt BETWEEN 1 AND 99)"
    )


_OLD_SUBJECT = _subject("draft_id, seasonal_media_id, sticker_character_id, business_character_id")
_NEW_SUBJECT = _subject(
    "draft_id, seasonal_media_id, sticker_character_id, business_character_id, product_cutout_id"
)


def _key(number: int) -> str:
    return (
        "('seasonal/' || tenant_id::text || '/' || brand_id::text || '/recortes/' "
        f"|| id::text || '-{number}.webp')"
    )


#: The branches of 0200 and 0201, kept as they are.
_PIECE_HOLDERS = """
      SELECT DISTINCT 'piece'::text, r.draft_id
      FROM piece_media_refs r
      WHERE r.tenant_id = p_tenant
        AND ((p_kind = 'business' AND r.business_media_id = p_media)
             OR (p_kind = 'product' AND r.product_media_id = p_media))
        AND piece_holds_media(p_tenant, r.draft_id)
"""

_STYLE_HOLDERS = """
      SELECT DISTINCT 'brand_style'::text, s.style_version_id
      FROM brand_style_asset_refs s
      WHERE s.tenant_id = p_tenant
        AND ((p_kind = 'business' AND s.business_media_id = p_media)
             OR (p_kind = 'product' AND s.product_media_id = p_media))
        AND brand_style_version_holds_media(p_tenant, s.style_version_id)
"""

#: UNION with the first branch: a piece that uses the photo both ways is one holder.
_CUTOUT_HOLDERS = """
      SELECT 'piece'::text, l.draft_id
      FROM product_media_cutouts c
      JOIN piece_layers l ON l.tenant_id = c.tenant_id AND l.cutout_id = c.id
      WHERE c.tenant_id = p_tenant AND p_kind = 'product' AND c.source_media_id = p_media
        AND piece_holds_media(p_tenant, l.draft_id)
"""


def _media_ref_holders(body: str) -> str:
    return f"""
    CREATE OR REPLACE FUNCTION media_ref_holders(p_tenant uuid, p_kind text, p_media uuid)
    RETURNS TABLE (holder_kind text, holder_id uuid)
    LANGUAGE sql STABLE AS $fn$
    {body}
    $fn$;
    """


def upgrade() -> None:
    op.execute(LOCK_TIMEOUT)
    op.execute(f"""
    CREATE TABLE {_TABLE} (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES tenants (id),
        brand_id uuid NOT NULL,
        product_id uuid REFERENCES brand_products (id) ON DELETE SET NULL,
        source_media_id uuid,
        source_object_key text NOT NULL,
        version integer NOT NULL,
        method text NOT NULL,
        key_color text,
        attempt smallint NOT NULL DEFAULT 1,
        trigger text NOT NULL,
        status text NOT NULL DEFAULT 'pending',
        fail_reason text,
        object_key text,
        raw_object_key text,
        width integer,
        height integer,
        outline jsonb,
        photo_width integer,
        photo_height integer,
        bbox jsonb,
        key_left numeric(6, 4),
        model_id text NOT NULL,
        prompt_version text NOT NULL,
        pipeline_version text NOT NULL,
        pricing_table_version text NOT NULL,
        quoted_usd numeric(12, 6) NOT NULL,
        cost_usd numeric(12, 6) NOT NULL DEFAULT 0,
        vendor_request_id text,
        vendor_request_started_at timestamptz,
        creation_charge_id uuid,
        request_key text NOT NULL,
        created_by uuid REFERENCES users (id),
        created_at timestamptz NOT NULL DEFAULT now(),
        finished_at timestamptz,
        approved_by uuid REFERENCES users (id),
        approved_at timestamptz,
        CONSTRAINT fk_product_media_cutouts_brand FOREIGN KEY (brand_id, tenant_id)
            REFERENCES brands (id, tenant_id) ON DELETE CASCADE,
        CONSTRAINT fk_product_media_cutouts_photo
            FOREIGN KEY (source_media_id, tenant_id, brand_id)
            REFERENCES product_media (id, tenant_id, brand_id)
            ON DELETE SET NULL (source_media_id),
        CONSTRAINT uq_product_media_cutouts_tenant_id UNIQUE (tenant_id, id),
        CONSTRAINT uq_product_media_cutouts_version
            UNIQUE (tenant_id, source_media_id, version),
        CONSTRAINT uq_product_media_cutouts_request UNIQUE (tenant_id, request_key),
        CONSTRAINT ck_product_media_cutouts_version CHECK (version >= 1),
        CONSTRAINT ck_product_media_cutouts_method CHECK (
            (method = 'seedream_key' AND outline IS NULL
                AND (key_color IS NOT NULL OR status IN ('pending', 'failed')))
            OR (method = 'claude_outline' AND key_color IS NULL AND attempt = 1)
        ),
        CONSTRAINT ck_product_media_cutouts_key_color CHECK (key_color IN ('green', 'magenta')),
        CONSTRAINT ck_product_media_cutouts_attempt CHECK (attempt IN (1, 2)),
        CONSTRAINT ck_product_media_cutouts_trigger
            CHECK (trigger IN ('upload', 'owner', 'retry', 'second_way')),
        CONSTRAINT ck_product_media_cutouts_status CHECK (
            status IN ('pending', 'ready', 'failed', 'approved', 'rejected', 'retired')
        ),
        CONSTRAINT ck_product_media_cutouts_viewable CHECK (
            status IN ('pending', 'failed') OR (object_key IS NOT NULL
                AND (method <> 'claude_outline' OR outline IS NOT NULL))
        ),
        CONSTRAINT ck_product_media_cutouts_approved
            CHECK (status <> 'approved' OR approved_at IS NOT NULL),
        CONSTRAINT ck_product_media_cutouts_key
            CHECK (object_key IS NULL OR object_key = {_key(1)}),
        CONSTRAINT ck_product_media_cutouts_raw_key
            CHECK (raw_object_key IS NULL OR raw_object_key = {_key(2)}),
        CONSTRAINT ck_product_media_cutouts_cost CHECK (quoted_usd >= 0 AND cost_usd >= 0),
        CONSTRAINT ck_product_media_cutouts_no_creation CHECK (creation_charge_id IS NULL),
        CONSTRAINT ck_product_media_cutouts_provenance CHECK (
            source_object_key <> '' AND request_key <> '' AND model_id <> ''
            AND prompt_version <> '' AND pipeline_version <> '' AND pricing_table_version <> ''
        )
    );
    CREATE UNIQUE INDEX uq_product_media_cutouts_approved
        ON {_TABLE} (tenant_id, source_media_id) WHERE status = 'approved';
    CREATE INDEX ix_product_media_cutouts_brand ON {_TABLE} (tenant_id, brand_id, created_at);

    ALTER TABLE {_TABLE} ENABLE ROW LEVEL SECURITY;
    ALTER TABLE {_TABLE} FORCE ROW LEVEL SECURITY;
    CREATE POLICY tenant_isolation ON {_TABLE}
        USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
        WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid);
    GRANT SELECT, INSERT, UPDATE ON {_TABLE} TO qualify_app;
    GRANT SELECT ON {_TABLE} TO qualify_admin;

    ALTER TABLE piece_layers ADD COLUMN cutout_id uuid;
    ALTER TABLE piece_layers ADD CONSTRAINT fk_piece_layers_cutout
        FOREIGN KEY (tenant_id, cutout_id) REFERENCES {_TABLE} (tenant_id, id);
    CREATE INDEX ix_piece_layers_cutout ON piece_layers (tenant_id, cutout_id)
        WHERE cutout_id IS NOT NULL;

    CREATE FUNCTION refuse_unapproved_cutout() RETURNS trigger
    LANGUAGE plpgsql AS $fn$
    BEGIN
      IF NOT EXISTS (
        SELECT 1 FROM product_media_cutouts c
        WHERE c.tenant_id = NEW.tenant_id AND c.id = NEW.cutout_id AND c.brand_id = NEW.brand_id
          AND (c.status = 'approved'
               OR EXISTS (SELECT 1 FROM piece_layers l
                          WHERE l.tenant_id = NEW.tenant_id AND l.draft_id = NEW.draft_id
                            AND l.cutout_id = NEW.cutout_id))
      ) THEN
        RAISE EXCEPTION 'cutout % is not approved for this piece', NEW.cutout_id
          USING ERRCODE = 'check_violation', CONSTRAINT = 'piece_layers_cutout_approved';
      END IF;
      RETURN NEW;
    END
    $fn$;
    CREATE TRIGGER piece_layers_cutout_approved
        BEFORE INSERT OR UPDATE OF cutout_id ON piece_layers
        FOR EACH ROW WHEN (NEW.cutout_id IS NOT NULL)
        EXECUTE FUNCTION refuse_unapproved_cutout();

    ALTER TABLE {_JOBS} DROP CONSTRAINT ck_creative_jobs_kind;
    ALTER TABLE {_JOBS} ADD CONSTRAINT ck_creative_jobs_kind CHECK (kind IN {_NEW_KINDS});
    ALTER TABLE {_JOBS} ADD COLUMN product_cutout_id uuid;
    ALTER TABLE {_JOBS} ADD CONSTRAINT fk_creative_jobs_product_cutout
        FOREIGN KEY (tenant_id, product_cutout_id)
        REFERENCES {_TABLE} (tenant_id, id) ON DELETE CASCADE;
    ALTER TABLE {_JOBS} DROP CONSTRAINT ck_creative_jobs_subject;
    ALTER TABLE {_JOBS} ADD CONSTRAINT ck_creative_jobs_subject CHECK ({_NEW_SUBJECT});
    ALTER TABLE {_JOBS} ADD CONSTRAINT ck_creative_jobs_product_cutout_kind
        CHECK ((product_cutout_id IS NOT NULL) = (kind = 'product_cutout'));
    CREATE UNIQUE INDEX uq_creative_jobs_product_cutout
        ON {_JOBS} (tenant_id, product_cutout_id) WHERE product_cutout_id IS NOT NULL;
    """)
    op.execute(
        _media_ref_holders(f"{_PIECE_HOLDERS} UNION {_CUTOUT_HOLDERS} UNION ALL {_STYLE_HOLDERS}")
    )


def downgrade() -> None:
    op.execute(LOCK_TIMEOUT)
    op.execute(f"""
    DO $$
    BEGIN
        -- scoped to this check: every tenant's rows, then RLS back on for the rest
        PERFORM set_config('row_security', 'off', true);
        IF EXISTS (SELECT 1 FROM {_TABLE})
           OR EXISTS (SELECT 1 FROM {_JOBS} WHERE product_cutout_id IS NOT NULL) THEN
            RAISE EXCEPTION 'downgrade 0205 refused: product cutouts exist '
                            '(paid-call provenance would be lost)'
                USING ERRCODE = '23514';
        END IF;
        PERFORM set_config('row_security', 'on', true);
    END
    $$;
    """)
    op.execute(_media_ref_holders(f"{_PIECE_HOLDERS} UNION ALL {_STYLE_HOLDERS}"))
    op.execute(f"""
    DROP INDEX uq_creative_jobs_product_cutout;
    ALTER TABLE {_JOBS} DROP CONSTRAINT ck_creative_jobs_product_cutout_kind;
    ALTER TABLE {_JOBS} DROP CONSTRAINT ck_creative_jobs_subject;
    ALTER TABLE {_JOBS} ADD CONSTRAINT ck_creative_jobs_subject CHECK ({_OLD_SUBJECT});
    ALTER TABLE {_JOBS} DROP CONSTRAINT fk_creative_jobs_product_cutout;
    ALTER TABLE {_JOBS} DROP COLUMN product_cutout_id;
    ALTER TABLE {_JOBS} DROP CONSTRAINT ck_creative_jobs_kind;
    ALTER TABLE {_JOBS} ADD CONSTRAINT ck_creative_jobs_kind CHECK (kind IN {_OLD_KINDS});

    DROP TRIGGER piece_layers_cutout_approved ON piece_layers;
    DROP FUNCTION refuse_unapproved_cutout();
    DROP INDEX ix_piece_layers_cutout;
    ALTER TABLE piece_layers DROP CONSTRAINT fk_piece_layers_cutout;
    ALTER TABLE piece_layers DROP COLUMN cutout_id;
    DROP TABLE {_TABLE};
    """)
