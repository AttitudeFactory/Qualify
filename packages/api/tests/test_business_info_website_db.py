"""`db`-marked (m-25396352): `brand_business_info.website` (0214) against the real database —
saving, isolation, the old-datum count and the migration down and up with a row inside."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
from uuid import UUID

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from qualify_shared.db.session import tenant_session
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from qualify_api.business_info import (
    BrandNotFound,
    BusinessInfoService,
    PostgresBusinessInfoRepository,
)
from qualify_api.business_info.stale import StaleCounts, StalePieces, stale_pieces
from qualify_api.creative.layer_store import load_business_facts

from .test_business_info_stale_db import _business, _generated

pytestmark = pytest.mark.db

_MIGRATION = (
    Path(__file__).resolve().parents[3] / "migrations/postgres/versions/0214_brand_website.py"
)
_SERVICE = BusinessInfoService(PostgresBusinessInfoRepository())


def _keys(tenant: UUID, brand: UUID, user: UUID) -> dict[str, UUID]:
    return {"tenant_id": tenant, "brand_id": brand, "user_id": user}


def test_save_change_and_remove() -> None:
    tenant, brand, user = _business()
    keys = _keys(tenant, brand, user)
    assert load_business_facts(tenant, brand).website is None

    _SERVICE.save_website(**keys, website="https://MiNegocio.com/")
    _SERVICE.save_address(**keys, address="Calle 1")
    saved = _SERVICE.save_website(**keys, website="otro.com/Menu")
    assert (saved.website, saved.address) == ("otro.com/Menu", "Calle 1")
    assert load_business_facts(tenant, brand).website == "otro.com/Menu"
    with tenant_session(tenant) as session:
        row = session.execute(
            text(
                "SELECT updated_by, updated_at > created_at AS touched"
                " FROM brand_business_info WHERE brand_id = :b"
            ),
            {"b": brand},
        ).one()
    assert (row.updated_by, row.touched) == (user, True)

    removed = _SERVICE.remove_website(**keys)
    assert (removed.website, removed.address) == ("", "Calle 1")


def test_two_tenants_never_see_each_other() -> None:
    tenant_a, brand_a, user_a = _business()
    tenant_b, brand_b, user_b = _business()
    _SERVICE.save_website(**_keys(tenant_a, brand_a, user_a), website="uno.com")
    _SERVICE.save_website(**_keys(tenant_b, brand_b, user_b), website="dos.com")

    assert _SERVICE.get(tenant_id=tenant_b, brand_id=brand_a).website == ""
    assert _SERVICE.get(tenant_id=tenant_a, brand_id=brand_b).website == ""
    with pytest.raises(BrandNotFound):
        _SERVICE.remove_website(**_keys(tenant_b, brand_a, user_b))
    assert _SERVICE.get(tenant_id=tenant_a, brand_id=brand_a).website == "uno.com"


@pytest.mark.parametrize("website", ["  ", "a" * 61])
def test_the_database_holds_the_length(website: str) -> None:
    tenant, brand, _ = _business()
    with pytest.raises(DBAPIError, match="ck_brand_business_info_website"):
        with tenant_session(tenant) as session:
            session.execute(
                text(
                    "INSERT INTO brand_business_info (tenant_id, brand_id, website)"
                    " VALUES (:t, :b, :w)"
                ),
                {"t": tenant, "b": brand, "w": website},
            )


def test_a_piece_with_the_old_website_counts() -> None:
    tenant, brand, user = _business()
    keys = _keys(tenant, brand, user)
    _SERVICE.save_website(**keys, website="uno.com")
    _generated(tenant, "website", "uno.com")
    _generated(tenant, "location", "Calle 1")
    _SERVICE.save_address(**keys, address="Calle 1")
    assert stale_pieces(tenant, brand) == StalePieces()

    _SERVICE.save_website(**keys, website="dos.com")
    assert stale_pieces(tenant, brand) == StalePieces(website=StaleCounts(pending=1))


def test_down_and_up_with_a_row_inside() -> None:
    spec = importlib.util.spec_from_file_location("migration_0214", _MIGRATION)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    tenant, brand, user = _business()
    keys = _keys(tenant, brand, user)
    _SERVICE.save_address(**keys, address="Calle 1")
    _SERVICE.save_website(**keys, website="uno.com")
    engine = create_engine(os.environ["QUALIFY_MIGRATION_DSN"])
    try:
        with engine.connect() as conn:
            outer = conn.begin()
            try:
                conn.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant)}
                )
                row = text("SELECT * FROM brand_business_info WHERE brand_id = :b")
                for step, has_column in ((migration.downgrade, False), (migration.upgrade, True)):
                    with Operations.context(MigrationContext.configure(conn)):
                        step()
                    found = conn.execute(row, {"b": brand}).mappings().one()
                    assert found["address"] == "Calle 1"
                    assert ("website" in found) is has_column
                assert found["website"] is None
            finally:
                outer.rollback()
    finally:
        engine.dispose()
