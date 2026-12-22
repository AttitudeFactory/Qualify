"""brand_style_round_jobs: the AI rounds of brand styles run in the queue (m-25042555)

Revision ID: 0209
Revises: 0208
Create Date: 2026-12-22

Ticket m-25042555 (epic m-25042540, ADR 52 §2.1, §2.3, §2.10): one round asks Claude once for
four styles, draws each one and stores the ones that pass as `ai_proposal` versions. The table
`brand_style_rounds` exists since 0201; nothing wrote to it. This revision adds what the worker
needs to run a round, resume it and never pay for it twice.

**`brand_style_rounds`**:

- `inputs` — what the round is made from, read once when it is asked for (the business's name
  and sector, the logo, its colours, the products and photos): the call, every drawing and a
  resume after a crash use the same data, whatever the owner changes meanwhile;
- `accepted` — the candidates stored, `[{n, version_id}]`; with `discarded` (0201) it says which
  candidates are settled, so a resumed round goes on with the next one;
- `fail_reason`, `finished_at`, `created_by`;
- `uq_brand_style_rounds_open` — one open round per brand: two taps at once give one round, and
  the database is who says so.

**`creative_jobs`** — kind `brand_style_round` with its subject `brand_style_round_id`, one job
per round. The CHECKs of kind and subject are rewritten with the full list on top of 0205.

`downgrade` refuses while a round exists: its paid-call provenance would be lost.
"""

from alembic import op

revision = "0209"
down_revision = "0208"
branch_labels = None
depends_on = None

#: Never queue behind a long transaction while holding `creative_jobs` (as 0205).
LOCK_TIMEOUT = "SET LOCAL lock_timeout = '5s'"

_TABLE = "brand_style_rounds"
_JOBS = "creative_jobs"
_OLD_KINDS = (
    "('preview', 'final', 'presenter', 'carousel_scene', 'seasonal_video', 'sticker_character', "
    "'business_character', 'product_cutout')"
)
_NEW_KINDS = (
    "('preview', 'final', 'presenter', 'carousel_scene', 'seasonal_video', 'sticker_character', "
    "'business_character', 'product_cutout', 'brand_style_round')"
)


def _subject(columns: str) -> str:
    return (
        f"num_nonnulls({columns}) = 1 "
        "AND (attempt IS NULL) = (seasonal_media_id IS NULL) "
        "AND (attempt IS NULL OR attempt BETWEEN 1 AND 99)"
    )


_OLD_SUBJECT = _subject(
    "draft_id, seasonal_media_id, sticker_character_id, business_character_id, product_cutout_id"
)
_NEW_SUBJECT = _subject(
    "draft_id, seasonal_media_id, sticker_character_id, business_character_id, "
    "product_cutout_id, brand_style_round_id"
)


def upgrade() -> None:
    op.execute(LOCK_TIMEOUT)
    op.execute(f"""
    ALTER TABLE {_TABLE}
        ADD COLUMN inputs jsonb NOT NULL DEFAULT '{{}}'::jsonb,
        ADD COLUMN accepted jsonb NOT NULL DEFAULT '[]'::jsonb,
        ADD COLUMN fail_reason text,
        ADD COLUMN created_by uuid REFERENCES users (id),
        ADD COLUMN finished_at timestamptz,
        ADD CONSTRAINT uq_brand_style_rounds_tenant_id UNIQUE (tenant_id, id),
        ADD CONSTRAINT ck_brand_style_rounds_documents CHECK (
            jsonb_typeof(inputs) = 'object' AND jsonb_typeof(accepted) = 'array'
            AND jsonb_typeof(discarded) = 'array');
    CREATE UNIQUE INDEX uq_brand_style_rounds_open
        ON {_TABLE} (tenant_id, brand_id) WHERE status IN ('pending', 'running');

    ALTER TABLE {_JOBS} DROP CONSTRAINT ck_creative_jobs_kind;
    ALTER TABLE {_JOBS} ADD CONSTRAINT ck_creative_jobs_kind CHECK (kind IN {_NEW_KINDS});
    ALTER TABLE {_JOBS} ADD COLUMN brand_style_round_id uuid;
    ALTER TABLE {_JOBS} ADD CONSTRAINT fk_creative_jobs_brand_style_round
        FOREIGN KEY (tenant_id, brand_style_round_id)
        REFERENCES {_TABLE} (tenant_id, id) ON DELETE CASCADE;
    ALTER TABLE {_JOBS} DROP CONSTRAINT ck_creative_jobs_subject;
    ALTER TABLE {_JOBS} ADD CONSTRAINT ck_creative_jobs_subject CHECK ({_NEW_SUBJECT});
    ALTER TABLE {_JOBS} ADD CONSTRAINT ck_creative_jobs_brand_style_round_kind
        CHECK ((brand_style_round_id IS NOT NULL) = (kind = 'brand_style_round'));
    CREATE UNIQUE INDEX uq_creative_jobs_brand_style_round
        ON {_JOBS} (tenant_id, brand_style_round_id) WHERE brand_style_round_id IS NOT NULL;
    """)


def downgrade() -> None:
    op.execute(LOCK_TIMEOUT)
    op.execute(f"""
    DO $$
    BEGIN
        -- scoped to this check: every tenant's rows, then RLS back on for the rest
        PERFORM set_config('row_security', 'off', true);
        IF EXISTS (SELECT 1 FROM {_TABLE}) THEN
            RAISE EXCEPTION 'downgrade 0209 refused: brand style rounds exist '
                            '(paid-call provenance would be lost)'
                USING ERRCODE = '23514';
        END IF;
        PERFORM set_config('row_security', 'on', true);
    END
    $$;
    DROP INDEX uq_creative_jobs_brand_style_round;
    ALTER TABLE {_JOBS} DROP CONSTRAINT ck_creative_jobs_brand_style_round_kind;
    ALTER TABLE {_JOBS} DROP CONSTRAINT ck_creative_jobs_subject;
    ALTER TABLE {_JOBS} ADD CONSTRAINT ck_creative_jobs_subject CHECK ({_OLD_SUBJECT});
    ALTER TABLE {_JOBS} DROP CONSTRAINT fk_creative_jobs_brand_style_round;
    ALTER TABLE {_JOBS} DROP COLUMN brand_style_round_id;
    ALTER TABLE {_JOBS} DROP CONSTRAINT ck_creative_jobs_kind;
    ALTER TABLE {_JOBS} ADD CONSTRAINT ck_creative_jobs_kind CHECK (kind IN {_OLD_KINDS});

    DROP INDEX uq_brand_style_rounds_open;
    ALTER TABLE {_TABLE}
        DROP CONSTRAINT ck_brand_style_rounds_documents,
        DROP CONSTRAINT uq_brand_style_rounds_tenant_id,
        DROP COLUMN finished_at,
        DROP COLUMN created_by,
        DROP COLUMN fail_reason,
        DROP COLUMN accepted,
        DROP COLUMN inputs;
    """)
