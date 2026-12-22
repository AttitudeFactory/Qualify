"""The brand's style: immutable versions, rounds, favorites, active pointer and log (m-25192165)

Revision ID: 0201
Revises: 0200
Create Date: 2026-12-21

ADR 52 §2.1 and §2.4 (`docs/adr-52-estilo-de-marca-versionado.md`). Six tables, each with
`tenant_id` + `brand_id` + RLS (ENABLE + FORCE, the NULLIF policy). The style belongs to the
brand, so the keys between these tables carry `(tenant_id, brand_id, id)`: a row can never
point at another brand's version, and `brand_id` → `brands (id, tenant_id)` is
`ON DELETE CASCADE` (a version only goes with its brand).

- `brand_style_rounds` — one round of AI proposals; `request_key` unique per business.
- `brand_style_versions` — a style as data. **Immutable:** `qualify_app` has no UPDATE nor
  DELETE and a trigger refuses any UPDATE, whoever sends it. The same document against the
  same schema and library is one row (`NULLS NOT DISTINCT`: `ported_v0` has no library).
- `brand_style_favorites` — the owner's marks; independent of rounds.
- `brand_style_activations` — the log, **append only** for `qualify_app`; `request_key`
  unique per business. Going back is a new row (`rollback`).
- `brand_style_active` — the one pointer per brand. Its key to the log covers
  `(brand, version, activation)`, so it cannot name a version its log row does not.
- `brand_style_asset_refs` — the Galería or catalog media a version's document draws. Its
  media keys are `(id, tenant_id, brand_id)` (the UNIQUE they need is added to both media
  tables), so a style can never lock another brand's photo, not even of the same business.

**The delete lock** (ADR 52 §2.4) is the one of 0200: `media_ref_holders` gains a
`brand_style` branch and the triggers stay as they are. A version holds its media while it is
the brand's active one or a favorite (`brand_style_version_holds_media`), read when asked, so
a released version frees the medium at once and no job has to delete references. The third
case of the ADR, a version pinned by a piece, does not exist yet: m-25192166 adds
`piece_layers.style_version_id` and must add it to that function. As in 0200, the media keys
are `ON DELETE CASCADE` (the triggers are the last line), not the ADR's `RESTRICT`.

**Deleting a brand** cascades to its `business_media` before it reaches the style tables, so
the trigger asks while the style rows still exist: a version whose brand row is gone holds
nothing, and the delete succeeds by itself. While the brand exists, deleting a drawn photo is
refused whoever asks, as for a piece's photo.

Grants: `qualify_admin` SELECT on the six; `qualify_app` as each table says above. Nothing for
the workers: a queue job's subject is read tenant-side.

Downgrade restores the 0200 `media_ref_holders` and drops the six tables and the two UNIQUE
constraints.
"""

from __future__ import annotations

from alembic import op

revision = "0201"
down_revision = "0200"
branch_labels = None
depends_on = None

_TABLES = (
    "brand_style_rounds",
    "brand_style_versions",
    "brand_style_favorites",
    "brand_style_activations",
    "brand_style_active",
    "brand_style_asset_refs",
)

#: The 0200 branch of `media_ref_holders`, kept as it is.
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


def _media_ref_holders(body: str) -> str:
    return f"""
    CREATE OR REPLACE FUNCTION media_ref_holders(p_tenant uuid, p_kind text, p_media uuid)
    RETURNS TABLE (holder_kind text, holder_id uuid)
    LANGUAGE sql STABLE AS $fn$
    {body}
    $fn$;
    """


def upgrade() -> None:
    op.execute("""
    ALTER TABLE business_media
      ADD CONSTRAINT uq_business_media_id_tenant_brand UNIQUE (id, tenant_id, brand_id);
    ALTER TABLE product_media
      ADD CONSTRAINT uq_product_media_id_tenant_brand UNIQUE (id, tenant_id, brand_id);

    CREATE TABLE brand_style_rounds (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES tenants(id),
        brand_id uuid NOT NULL,
        request_key text NOT NULL,
        trigger text NOT NULL,
        requested_n integer NOT NULL,
        status text NOT NULL DEFAULT 'pending',
        input_fingerprint text NOT NULL,
        model_id text NOT NULL,
        prompt_version text NOT NULL,
        pricing_table_version text NOT NULL,
        quoted_usd numeric(12,6) NOT NULL,
        cost_usd numeric(12,6) NOT NULL DEFAULT 0,
        vendor_request_started_at timestamptz,
        raw_response_key text,
        valid_count integer NOT NULL DEFAULT 0,
        discarded jsonb NOT NULL DEFAULT '[]'::jsonb,
        creation_charge_id uuid,
        created_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT fk_brand_style_rounds_brand FOREIGN KEY (brand_id, tenant_id)
            REFERENCES brands(id, tenant_id) ON DELETE CASCADE,
        CONSTRAINT uq_brand_style_rounds_request UNIQUE (tenant_id, request_key),
        CONSTRAINT uq_brand_style_rounds_brand_id UNIQUE (tenant_id, brand_id, id),
        CONSTRAINT ck_brand_style_rounds_trigger
            CHECK (trigger IN ('auto_minimum_data', 'owner_more_options', 'admin')),
        CONSTRAINT ck_brand_style_rounds_status
            CHECK (status IN ('pending', 'running', 'ready', 'failed')),
        CONSTRAINT ck_brand_style_rounds_counts CHECK (requested_n > 0 AND valid_count >= 0),
        CONSTRAINT ck_brand_style_rounds_cost CHECK (quoted_usd >= 0 AND cost_usd >= 0),
        CONSTRAINT ck_brand_style_rounds_provenance CHECK (
            request_key <> '' AND input_fingerprint <> '' AND model_id <> ''
            AND prompt_version <> '' AND pricing_table_version <> '')
    );
    CREATE INDEX ix_brand_style_rounds_brand
      ON brand_style_rounds (tenant_id, brand_id, created_at);

    CREATE TABLE brand_style_versions (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES tenants(id),
        brand_id uuid NOT NULL,
        origin text NOT NULL,
        parent_version_id uuid,
        round_id uuid,
        schema_version text NOT NULL,
        library_version integer,
        name text NOT NULL,
        style_family text NOT NULL,
        doc jsonb NOT NULL,
        doc_sha256 text NOT NULL,
        font_families text[] NOT NULL,
        model_id text,
        prompt_version text,
        pipeline_version text NOT NULL,
        validator_version text NOT NULL,
        gate_report jsonb NOT NULL,
        created_by uuid REFERENCES users(id),
        created_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT fk_brand_style_versions_brand FOREIGN KEY (brand_id, tenant_id)
            REFERENCES brands(id, tenant_id) ON DELETE CASCADE,
        CONSTRAINT uq_brand_style_versions_brand_id UNIQUE (tenant_id, brand_id, id),
        CONSTRAINT fk_brand_style_versions_parent
            FOREIGN KEY (tenant_id, brand_id, parent_version_id)
            REFERENCES brand_style_versions(tenant_id, brand_id, id),
        CONSTRAINT fk_brand_style_versions_round FOREIGN KEY (tenant_id, brand_id, round_id)
            REFERENCES brand_style_rounds(tenant_id, brand_id, id),
        CONSTRAINT uq_brand_style_versions_doc UNIQUE NULLS NOT DISTINCT
            (tenant_id, brand_id, schema_version, library_version, doc_sha256),
        CONSTRAINT ck_brand_style_versions_origin
            CHECK (origin IN ('ported', 'ai_proposal', 'adjustment')),
        CONSTRAINT ck_brand_style_versions_schema
            CHECK (schema_version IN ('v1', 'ported_v0')),
        CONSTRAINT ck_brand_style_versions_library
            CHECK ((schema_version = 'ported_v0') = (library_version IS NULL)),
        CONSTRAINT ck_brand_style_versions_round
            CHECK ((origin = 'ai_proposal') = (round_id IS NOT NULL)),
        CONSTRAINT ck_brand_style_versions_model CHECK (
            origin <> 'ai_proposal' OR (model_id IS NOT NULL AND prompt_version IS NOT NULL)),
        CONSTRAINT ck_brand_style_versions_sha CHECK (doc_sha256 ~ '^[0-9a-f]{64}$'),
        CONSTRAINT ck_brand_style_versions_provenance
            CHECK (pipeline_version <> '' AND validator_version <> '')
    );

    CREATE FUNCTION refuse_brand_style_version_update() RETURNS trigger
    LANGUAGE plpgsql AS $fn$
    BEGIN
      RAISE EXCEPTION 'brand style version % is immutable', OLD.id
        USING ERRCODE = 'restrict_violation', CONSTRAINT = 'brand_style_versions_immutable';
    END
    $fn$;
    CREATE TRIGGER brand_style_versions_immutable
      BEFORE UPDATE ON brand_style_versions
      FOR EACH ROW EXECUTE FUNCTION refuse_brand_style_version_update();

    CREATE TABLE brand_style_favorites (
        tenant_id uuid NOT NULL REFERENCES tenants(id),
        brand_id uuid NOT NULL,
        version_id uuid NOT NULL,
        created_by uuid REFERENCES users(id),
        created_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT pk_brand_style_favorites PRIMARY KEY (tenant_id, brand_id, version_id),
        CONSTRAINT fk_brand_style_favorites_brand FOREIGN KEY (brand_id, tenant_id)
            REFERENCES brands(id, tenant_id) ON DELETE CASCADE,
        CONSTRAINT fk_brand_style_favorites_version
            FOREIGN KEY (tenant_id, brand_id, version_id)
            REFERENCES brand_style_versions(tenant_id, brand_id, id)
    );

    CREATE TABLE brand_style_activations (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES tenants(id),
        brand_id uuid NOT NULL,
        version_id uuid NOT NULL,
        previous_version_id uuid,
        kind text NOT NULL,
        request_key text NOT NULL,
        actor_user_id uuid REFERENCES users(id),
        -- the moment of the insert, after the brand's lock: the log reads in the order applied
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        CONSTRAINT fk_brand_style_activations_brand FOREIGN KEY (brand_id, tenant_id)
            REFERENCES brands(id, tenant_id) ON DELETE CASCADE,
        CONSTRAINT fk_brand_style_activations_version
            FOREIGN KEY (tenant_id, brand_id, version_id)
            REFERENCES brand_style_versions(tenant_id, brand_id, id),
        CONSTRAINT fk_brand_style_activations_previous
            FOREIGN KEY (tenant_id, brand_id, previous_version_id)
            REFERENCES brand_style_versions(tenant_id, brand_id, id),
        CONSTRAINT uq_brand_style_activations_request UNIQUE (tenant_id, request_key),
        CONSTRAINT uq_brand_style_activations_pointer
            UNIQUE (tenant_id, brand_id, version_id, id),
        CONSTRAINT ck_brand_style_activations_kind
            CHECK (kind IN ('choose', 'rollback', 'adjustment', 'admin_load')),
        CONSTRAINT ck_brand_style_activations_request CHECK (request_key <> '')
    );
    CREATE INDEX ix_brand_style_activations_brand
      ON brand_style_activations (tenant_id, brand_id, created_at);

    CREATE TABLE brand_style_active (
        tenant_id uuid NOT NULL REFERENCES tenants(id),
        brand_id uuid NOT NULL,
        version_id uuid NOT NULL,
        activation_id uuid NOT NULL,
        updated_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT pk_brand_style_active PRIMARY KEY (tenant_id, brand_id),
        CONSTRAINT fk_brand_style_active_brand FOREIGN KEY (brand_id, tenant_id)
            REFERENCES brands(id, tenant_id) ON DELETE CASCADE,
        CONSTRAINT fk_brand_style_active_activation
            FOREIGN KEY (tenant_id, brand_id, version_id, activation_id)
            REFERENCES brand_style_activations(tenant_id, brand_id, version_id, id)
    );

    CREATE TABLE brand_style_asset_refs (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES tenants(id),
        brand_id uuid NOT NULL,
        style_version_id uuid NOT NULL,
        business_media_id uuid,
        product_media_id uuid,
        created_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT fk_brand_style_asset_refs_brand FOREIGN KEY (brand_id, tenant_id)
            REFERENCES brands(id, tenant_id) ON DELETE CASCADE,
        CONSTRAINT fk_brand_style_asset_refs_version
            FOREIGN KEY (tenant_id, brand_id, style_version_id)
            REFERENCES brand_style_versions(tenant_id, brand_id, id) ON DELETE CASCADE,
        CONSTRAINT fk_brand_style_asset_refs_business
            FOREIGN KEY (business_media_id, tenant_id, brand_id)
            REFERENCES business_media(id, tenant_id, brand_id) ON DELETE CASCADE,
        CONSTRAINT fk_brand_style_asset_refs_product
            FOREIGN KEY (product_media_id, tenant_id, brand_id)
            REFERENCES product_media(id, tenant_id, brand_id) ON DELETE CASCADE,
        CONSTRAINT ck_brand_style_asset_refs_one_medium
            CHECK ((business_media_id IS NULL) <> (product_media_id IS NULL)),
        CONSTRAINT uq_brand_style_asset_refs UNIQUE NULLS NOT DISTINCT
            (tenant_id, style_version_id, business_media_id, product_media_id)
    );
    CREATE INDEX ix_brand_style_asset_refs_business
      ON brand_style_asset_refs (business_media_id, tenant_id)
      WHERE business_media_id IS NOT NULL;
    CREATE INDEX ix_brand_style_asset_refs_product
      ON brand_style_asset_refs (product_media_id, tenant_id)
      WHERE product_media_id IS NOT NULL;
    """)

    for table in _TABLES:
        op.execute(f"""
        ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
        ALTER TABLE {table} FORCE ROW LEVEL SECURITY;
        CREATE POLICY tenant_isolation ON {table}
          USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
          WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid);
        GRANT SELECT ON {table} TO qualify_admin;
        """)

    op.execute("""
    GRANT SELECT, INSERT, UPDATE ON brand_style_rounds TO qualify_app;
    GRANT SELECT, INSERT ON brand_style_versions TO qualify_app;
    GRANT SELECT, INSERT, DELETE ON brand_style_favorites TO qualify_app;
    GRANT SELECT, INSERT ON brand_style_activations TO qualify_app;
    GRANT SELECT, INSERT, UPDATE ON brand_style_active TO qualify_app;
    GRANT SELECT, INSERT, DELETE ON brand_style_asset_refs TO qualify_app;

    -- whether a style version still holds the media it references (ADR 52 §2.4);
    -- m-25192166 adds «pinned by a piece» here. A brand being deleted holds nothing: its
    -- cascade reaches the media while the style rows are still there.
    CREATE FUNCTION brand_style_version_holds_media(p_tenant uuid, p_version uuid)
    RETURNS boolean
    LANGUAGE sql STABLE AS $fn$
      SELECT EXISTS (
        SELECT 1 FROM brand_style_versions v
        JOIN brands b ON b.id = v.brand_id AND b.tenant_id = v.tenant_id
        WHERE v.tenant_id = p_tenant AND v.id = p_version
          AND (EXISTS (SELECT 1 FROM brand_style_active a
                       WHERE a.tenant_id = p_tenant AND a.version_id = p_version)
               OR EXISTS (SELECT 1 FROM brand_style_favorites f
                          WHERE f.tenant_id = p_tenant AND f.version_id = p_version))
      )
    $fn$;
    """)
    op.execute(_media_ref_holders(f"{_PIECE_HOLDERS} UNION ALL {_STYLE_HOLDERS}"))


def downgrade() -> None:
    op.execute(_media_ref_holders(_PIECE_HOLDERS))
    op.execute("""
    DROP FUNCTION brand_style_version_holds_media(uuid, uuid);
    DROP TABLE brand_style_asset_refs;
    DROP TABLE brand_style_active;
    DROP TABLE brand_style_activations;
    DROP TABLE brand_style_favorites;
    DROP TABLE brand_style_versions;
    DROP FUNCTION refuse_brand_style_version_update();
    DROP TABLE brand_style_rounds;
    ALTER TABLE product_media DROP CONSTRAINT uq_product_media_id_tenant_brand;
    ALTER TABLE business_media DROP CONSTRAINT uq_business_media_id_tenant_brand;
    """)
