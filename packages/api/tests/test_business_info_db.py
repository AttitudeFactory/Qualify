"""m-25017300 — `brand_business_info` and `brand_opening_hours` (0207) against the real
database: isolation between tenants and brands, the constraints and grants, two saves at
once, and the migration's `downgrade()` / `upgrade()` inside one rolled-back transaction.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import time
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError

from qualify_api.business_info import (
    BrandNotFound,
    BusinessInfo,
    BusinessInfoService,
    PostgresBusinessInfoRepository,
    Shift,
)
from qualify_api.tenancy.models import Brand, User

pytestmark = pytest.mark.db

_MIGRATION = (
    Path(__file__).resolve().parents[3] / "migrations/postgres/versions/0207_brand_business_info.py"
)
_TABLES = ("brand_business_info", "brand_opening_hours")


@pytest.fixture
def service() -> BusinessInfoService:
    return BusinessInfoService(PostgresBusinessInfoRepository())


def _brand(tenant_id: UUID) -> UUID:
    with admin_session() as session:
        brand = Brand(tenant_id=tenant_id, name=f"info-{uuid4().hex[:8]}")
        session.add(brand)
        session.flush()
        return brand.id


def _user(tenant_id: UUID) -> UUID:
    user_id = uuid4()
    with admin_session() as session:
        session.add(
            User(
                id=user_id,
                tenant_id=tenant_id,
                email=f"{user_id}@test.invalid",
                display_name="Owner",
            )
        )
    return user_id


def _week(opens: int, closes: int) -> list[Shift]:
    return [Shift(day, time(opens), time(closes)) for day in range(1, 8)]


def _count(tenant_id: UUID | None, table: str, brand_id: UUID) -> int:
    with tenant_session(tenant_id or uuid4()) as session:
        return session.execute(
            text(f"SELECT count(*) FROM {table} WHERE brand_id = :b"), {"b": brand_id}
        ).scalar_one()


def test_saves_are_read_back_and_replaced(
    seeded_ab: tuple[UUID, UUID], service: BusinessInfoService
) -> None:
    tenant, _ = seeded_ab
    brand, user = _brand(tenant), _user(tenant)
    keys = {"tenant_id": tenant, "brand_id": brand, "user_id": user}
    assert service.get(tenant_id=tenant, brand_id=brand) == BusinessInfo()

    service.save_address(**keys, address="Calle 1", reference="Local 2")
    service.save_address(**keys, address="Calle 3")
    service.save_hours(**keys, shifts=_week(9, 17))
    saved = service.save_hours(**keys, shifts=[Shift(6, time(0), time(0))])

    assert saved == BusinessInfo("Calle 3", "", (Shift(6, time(0), time(0)),))
    assert _count(tenant, "brand_business_info", brand) == 1
    assert _count(tenant, "brand_opening_hours", brand) == 1
    assert service.save_address(**keys, address="").address == ""


def test_brands_and_tenants_are_isolated(
    seeded_ab: tuple[UUID, UUID], service: BusinessInfoService
) -> None:
    tenant_a, tenant_b = seeded_ab
    first, second, other = _brand(tenant_a), _brand(tenant_a), _brand(tenant_b)
    service.save_address(tenant_id=tenant_a, brand_id=first, user_id=None, address="Uno")
    service.save_hours(tenant_id=tenant_a, brand_id=first, user_id=None, shifts=_week(9, 17))
    service.save_address(tenant_id=tenant_a, brand_id=second, user_id=None, address="Dos")
    service.save_hours(tenant_id=tenant_a, brand_id=second, user_id=None, shifts=[])

    assert len(service.get(tenant_id=tenant_a, brand_id=first).shifts) == 7
    assert service.get(tenant_id=tenant_a, brand_id=second) == BusinessInfo("Dos")

    # Tenant B reads nothing of A's and cannot write on A's brand.
    assert service.get(tenant_id=tenant_b, brand_id=first) == BusinessInfo()
    for table in _TABLES:
        assert _count(tenant_b, table, first) == 0
    with pytest.raises(BrandNotFound):
        service.save_address(tenant_id=tenant_b, brand_id=first, user_id=None, address="X")
    with pytest.raises(BrandNotFound):
        service.save_hours(tenant_id=tenant_b, brand_id=first, user_id=None, shifts=[])
    service.save_address(tenant_id=tenant_b, brand_id=other, user_id=None, address="Tres")
    assert service.get(tenant_id=tenant_a, brand_id=first).address == "Uno"


def test_without_a_tenant_nothing_is_visible(
    seeded_ab: tuple[UUID, UUID], service: BusinessInfoService, app_engine: Engine
) -> None:
    tenant, _ = seeded_ab
    brand = _brand(tenant)
    service.save_address(tenant_id=tenant, brand_id=brand, user_id=None, address="Uno")
    service.save_hours(tenant_id=tenant, brand_id=brand, user_id=None, shifts=_week(9, 17))
    with app_engine.connect() as conn:
        for table in _TABLES:
            assert conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 0


_INFO_SQL = (
    "INSERT INTO brand_business_info (tenant_id, brand_id, address, address_reference) "
    "VALUES (:tenant, :brand, :address, :reference)"
)
_HOURS_SQL = (
    "INSERT INTO brand_opening_hours (tenant_id, brand_id, weekday, opens_at, closes_at) "
    "VALUES (:tenant, :brand, :weekday, :opens, :closes)"
)


@pytest.mark.parametrize(
    ("sql", "values"),
    [
        (_INFO_SQL, {"address": "  ", "reference": None}),
        (_INFO_SQL, {"address": "a" * 257, "reference": None}),
        (_INFO_SQL, {"address": None, "reference": "Local"}),
        (_INFO_SQL, {"address": "a", "reference": "b" * 121}),
        (_HOURS_SQL, {"weekday": 0, "opens": "09:00", "closes": "10:00"}),
        (_HOURS_SQL, {"weekday": 8, "opens": "09:00", "closes": "10:00"}),
        (_HOURS_SQL, {"weekday": 1, "opens": "09:00", "closes": "09:00"}),
    ],
)
def test_constraints(seeded_ab: tuple[UUID, UUID], sql: str, values: dict[str, object]) -> None:
    tenant, _ = seeded_ab
    brand = _brand(tenant)
    with pytest.raises(DBAPIError, match="check constraint"):
        with tenant_session(tenant) as session:
            session.execute(text(sql), {"tenant": tenant, "brand": brand, **values})


@pytest.mark.parametrize(
    ("sql", "values"),
    [
        (_INFO_SQL, {"address": "Uno", "reference": None}),
        (_HOURS_SQL, {"weekday": 1, "opens": "09:00", "closes": "10:00"}),
    ],
)
def test_a_tenant_cannot_insert_a_row_of_another(
    seeded_ab: tuple[UUID, UUID], sql: str, values: dict[str, object]
) -> None:
    """The row is valid for B (its brand, its FK): only the policy's write check stops A."""
    tenant_a, tenant_b = seeded_ab
    brand = _brand(tenant_b)
    with pytest.raises(DBAPIError, match="row-level security"):
        with tenant_session(tenant_a) as session:
            session.execute(text(sql), {"tenant": tenant_b, "brand": brand, **values})


def test_a_reused_connection_with_an_empty_setting_sees_and_writes_nothing(
    seeded_ab: tuple[UUID, UUID], service: BusinessInfoService, app_engine: Engine
) -> None:
    """After a tenant's transaction the pooled connection keeps the setting as '', which a
    policy without NULLIF casts to uuid and fails on."""
    tenant, _ = seeded_ab
    brand = _brand(tenant)
    service.save_address(tenant_id=tenant, brand_id=brand, user_id=None, address="Uno")
    service.save_hours(tenant_id=tenant, brand_id=brand, user_id=None, shifts=_week(9, 17))
    with app_engine.connect() as conn:
        with conn.begin():
            conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
        with conn.begin():
            assert conn.scalar(text("SELECT current_setting('app.tenant_id', true)")) == ""
            for table in _TABLES:
                assert conn.scalar(text(f"SELECT count(*) FROM {table}")) == 0
        values = {"tenant": tenant, "brand": _brand(tenant)}
        for sql, extra in (
            (_INFO_SQL, {"address": "Dos", "reference": None}),
            (_HOURS_SQL, {"weekday": 1, "opens": "09:00", "closes": "10:00"}),
        ):
            with pytest.raises(DBAPIError, match="row-level security"):
                with conn.begin():
                    conn.execute(text(sql), {**values, **extra})


def test_a_week_that_fails_halfway_leaves_the_old_one(
    seeded_ab: tuple[UUID, UUID], service: BusinessInfoService
) -> None:
    tenant, _ = seeded_ab
    brand = _brand(tenant)
    old = service.save_hours(tenant_id=tenant, brand_id=brand, user_id=None, shifts=_week(9, 17))
    repeated = Shift(1, time(8), time(9))
    # Straight to the repository: the service would refuse the overlap before any write.
    with pytest.raises(DBAPIError, match="uq_brand_opening_hours_shift"):
        PostgresBusinessInfoRepository().replace_hours(
            tenant_id=tenant, brand_id=brand, user_id=None, shifts=[repeated, repeated]
        )
    assert service.get(tenant_id=tenant, brand_id=brand) == old


def test_the_database_refuses_a_repeated_shift_and_a_foreign_brand(
    seeded_ab: tuple[UUID, UUID],
) -> None:
    tenant_a, tenant_b = seeded_ab
    brand = _brand(tenant_a)
    shift = {"tenant": tenant_a, "brand": brand, "weekday": 1, "opens": "09:00", "closes": "10:00"}
    with pytest.raises(DBAPIError, match="uq_brand_opening_hours_shift"):
        with tenant_session(tenant_a) as session:
            session.execute(text(_HOURS_SQL), shift)
            session.execute(text(_HOURS_SQL), shift)
    with pytest.raises(DBAPIError, match="fk_brand_opening_hours_brand_tenant"):
        with tenant_session(tenant_b) as session:
            session.execute(text(_HOURS_SQL), {**shift, "tenant": tenant_b})


def test_updated_by_must_be_of_the_tenant_and_is_cleared_with_the_user(
    seeded_ab: tuple[UUID, UUID], service: BusinessInfoService
) -> None:
    tenant_a, tenant_b = seeded_ab
    brand, user = _brand(tenant_a), _user(tenant_a)
    with pytest.raises(DBAPIError, match="updated_by_tenant"):
        service.save_address(
            tenant_id=tenant_a, brand_id=brand, user_id=_user(tenant_b), address="Uno"
        )
    service.save_address(tenant_id=tenant_a, brand_id=brand, user_id=user, address="Uno")
    with admin_session() as session:
        session.delete(session.get(User, user))
    with tenant_session(tenant_a) as session:
        row = session.execute(
            text("SELECT tenant_id, updated_by FROM brand_business_info WHERE brand_id = :b"),
            {"b": brand},
        ).one()
    assert (row.tenant_id, row.updated_by) == (tenant_a, None)


def test_grants() -> None:
    wanted = {
        "brand_business_info": {
            "qualify_app": {"SELECT", "INSERT", "UPDATE"},
            "qualify_admin": {"SELECT"},
        },
        "brand_opening_hours": {
            "qualify_app": {"SELECT", "INSERT", "UPDATE", "DELETE"},
            "qualify_admin": {"SELECT"},
        },
    }
    engine = create_engine(os.environ["QUALIFY_MIGRATION_DSN"])
    try:
        with engine.connect() as conn:
            for table, grants in wanted.items():
                rows = conn.execute(
                    text(
                        "SELECT grantee, privilege_type FROM "
                        "information_schema.role_table_grants WHERE table_name = :t "
                        "AND grantee <> current_user"
                    ),
                    {"t": table},
                ).all()
                found: dict[str, set[str]] = {}
                for grantee, privilege in rows:
                    found.setdefault(grantee, set()).add(privilege)
                assert found == grants
    finally:
        engine.dispose()


def test_concurrent_saves_leave_one_whole_week(
    seeded_ab: tuple[UUID, UUID], service: BusinessInfoService
) -> None:
    tenant, _ = seeded_ab
    brand = _brand(tenant)
    weeks = [_week(hour, hour + 1) for hour in range(8, 16)]

    def save(week: list[Shift]) -> None:
        service.save_hours(tenant_id=tenant, brand_id=brand, user_id=None, shifts=week)

    with ThreadPoolExecutor(max_workers=len(weeks)) as pool:
        for _ in range(5):
            list(pool.map(save, weeks))
            assert list(service.get(tenant_id=tenant, brand_id=brand).shifts) in weeks


def test_downgrade_drops_the_tables_and_upgrade_restores_them() -> None:
    spec = importlib.util.spec_from_file_location("migration_0207", _MIGRATION)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    sys.modules["migration_0207"] = migration
    spec.loader.exec_module(migration)

    present = text(
        "SELECT count(*) FROM pg_class WHERE relname = ANY(:t) AND relkind = 'r' "
        "AND relrowsecurity AND relforcerowsecurity"
    )
    engine = create_engine(os.environ["QUALIFY_MIGRATION_DSN"])
    try:
        with engine.connect() as conn:
            outer = conn.begin()
            try:
                for step, expected in ((migration.downgrade, 0), (migration.upgrade, 2)):
                    with Operations.context(MigrationContext.configure(conn)):
                        step()
                    assert conn.execute(present, {"t": list(_TABLES)}).scalar_one() == expected
            finally:
                outer.rollback()
    finally:
        engine.dispose()
