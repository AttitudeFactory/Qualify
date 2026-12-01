"""creators: the country by AI, evidence checked, as a region source above sightings (m-25119986)

Revision ID: 0194
Revises: 0193
Create Date: 2026-11-30

RF-12 of the reel-filter epic (m-24872324, `docs/epica-filtrado-reels.md`). 0182 refused
`ai` as a `region_source`: REFERENTES-RUBRO-001 measured the review's country at 0.82
precision against a 0.95 bar. Prompt `referentes-review-4` asks for the exact words that
prove the country (`pais_evidencia`) and the code drops the country when those words are
not in the account's own texts (`qualify_api.referentes.ai.verify_country`).
REFERENTES-PAIS-001 (`docs/modelos-generativos/pruebas.md`) measured it at 1.0 / 1.0 on
real accounts (dev / test) and 0.97 on the old golden set's test split, so the ticket lets
the AI back in. Its rank lives in code (`region_rubro.REGION_SOURCES`): above `sightings`
(the search's country, 0.43 / 0.49 in the same eval) and below what the network states
about the account (Deivid, 2026-11-30). The CHECK only lists the sources:

- `region_source` accepts `ai` again;
- `region_model` (new, '' by default) — the model id of an AI country; the CHECK requires
  it for `ai` (the prompt version goes to `region_version`, the digest of what the model
  read to `region_source_ref`, as for the rubro).

`creators` stays GLOBAL with no `tenant_id` and no RLS (0036, 0182): a country read from
what the PUBLIC account writes about itself describes the account, not a business. The
operator's private note never reaches it (`Qualify/referentes_review.inferences` drops any
account the model read with a note). Grants unchanged.

Downgrade empties the AI countries (the old CHECK would refuse them), then restores 0182's
checks and drops the column; the free sources are untouched.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0194"
down_revision = "0193"
branch_labels = None
depends_on = None

_OLD = {
    "ck_creator_region_source": (
        "region_source IN ('', 'profile', 'tiktok_region', 'reel_location', 'sightings')"
    ),
}
_NEW = {
    "ck_creator_region_source": (
        "region_source IN ('', 'profile', 'tiktok_region', 'reel_location', 'sightings', 'ai')"
    ),
    # a country by AI names its model (and only an AI country has one)
    "ck_creator_region_model": "(region_source = 'ai') = (region_model <> '')",
}


def upgrade() -> None:
    op.add_column(
        "creators", sa.Column("region_model", sa.Text(), server_default="", nullable=False)
    )
    for name in _OLD:
        op.drop_constraint(name, "creators", type_="check")
    for name, condition in _NEW.items():
        op.create_check_constraint(name, "creators", condition)


def downgrade() -> None:
    op.execute(
        "UPDATE creators SET region_code = '', region_source = '', region_source_ref = '', "
        "region_version = '', region_model = '', region_inferred_at = NULL "
        "WHERE region_source = 'ai'"
    )
    for name in reversed(list(_NEW)):
        op.drop_constraint(name, "creators", type_="check")
    for name, condition in _OLD.items():
        op.create_check_constraint(name, "creators", condition)
    op.drop_column("creators", "region_model")
