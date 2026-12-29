"""Migration 0218 and the Postgres half of the menu map's positions (m-25434838): real rows
through `tenant_session`, grants and RLS as the real roles, and the migration's own round
trip inside one owner transaction that is rolled back (as `test_replies_migration_0080_db`).
"""

from __future__ import annotations

import importlib.util
import os
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from psycopg.errors import ForeignKeyViolation, InsufficientPrivilege
from qualify_shared.db.admin import admin_session
from qualify_shared.db.config import admin_dsn, credential_dsn, webhook_dsn, webhook_worker_dsn
from qualify_shared.db.session import tenant_session
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError, IntegrityError

from qualify_api.connections.models import PlatformApp, SocialConnection
from qualify_api.tenancy.models import Tenant, User
from qualify_api.whatsapp.menus import (
    MAX_STEP_POSITIONS,
    InvalidStepPositions,
    MenuNotFound,
    MenuRecord,
    PostgresMenuRepository,
    load_published_menu_for_phone,
)
from qualify_api.whatsapp.menus.examples import BIANKI_DEMO_MENU
from qualify_api.whatsapp.models import WhatsAppPhoneNumber

pytestmark = pytest.mark.db

TABLE = "whatsapp_menu_step_positions"
STEPS = {"a", "b", "c"}
_MIGRATION = (
    Path(__file__).resolve().parents[3]
    / "migrations/postgres/versions/0218_whatsapp_menu_step_positions.py"
)
repo = PostgresMenuRepository()


@pytest.fixture
def owner() -> Iterator[Engine]:
    engine = create_engine(os.environ["QUALIFY_MIGRATION_DSN"])
    try:
        yield engine
    finally:
        engine.dispose()


def _menu() -> MenuRecord:
    """A new business with one WhatsApp number and one menu."""
    tenant = uuid4()
    with admin_session() as session:
        session.add(
            Tenant(id=tenant, name="t-pos", country="CO", timezone="America/Bogota", currency="COP")
        )
        session.flush()
        app = PlatformApp(app_id=f"app-{uuid4()}", secret_ref="ref", api_version="v21.0")
        user = User(tenant_id=tenant, email=f"u-{uuid4()}@pos.co", display_name="U")
        session.add_all([app, user])
        session.flush()
        app_id, user_id = app.id, user.id
    with tenant_session(tenant) as session:
        connection = SocialConnection(
            tenant_id=tenant,
            platform_app_id=app_id,
            platform="whatsapp",
            account_type="waba_phone_number",
            external_account_id=f"wa-{uuid4()}",
            linked_page_id=None,
            granted_scopes=["whatsapp_business_messaging"],
            status="pending",
            access_posture="development",
            current_credential_version=0,
            connected_by_user_id=user_id,
        )
        session.add(connection)
        session.flush()
        phone = WhatsAppPhoneNumber(
            tenant_id=tenant,
            connection_id=connection.id,
            waba_id="waba-1",
            phone_number_id=f"pn-{uuid4()}",
            display_phone_number="+57 300 000 0000",
        )
        session.add(phone)
        session.flush()
        phone_id = phone.id
    return repo.create_menu(tenant_id=tenant, phone_number_row_id=phone_id, name="Principal")


def _save(menu: MenuRecord, positions: dict[str, tuple[int, int]]) -> dict[str, tuple[int, int]]:
    return repo.save_step_positions(
        tenant_id=menu.tenant_id, menu_id=menu.id, positions=positions, step_ids=STEPS
    )


def _read(menu: MenuRecord) -> dict[str, tuple[int, int]]:
    return repo.step_positions(tenant_id=menu.tenant_id, menu_id=menu.id)


def _rows(owner: Engine, menu_id: UUID) -> int:
    with owner.connect() as conn:
        return conn.execute(
            text(f"SELECT count(*) FROM {TABLE} WHERE menu_id = :m"), {"m": menu_id}
        ).scalar_one()


def test_a_batch_upserts_its_steps_and_leaves_the_others(owner: Engine) -> None:
    menu = _menu()
    assert _read(menu) == {}
    _save(menu, {"a": (1, 2), "b": (3, 4)})

    def stamps() -> dict[str, object]:
        with owner.connect() as conn:
            rows = conn.execute(
                text(f"SELECT step_id, updated_at FROM {TABLE} WHERE menu_id = :m"),
                {"m": menu.id},
            )
            return {r.step_id: r.updated_at for r in rows}

    before = stamps()
    assert _save(menu, {"c": (0, 0), "b": (-7, 8), "gone": (1, 1)}) == {"c": (0, 0), "b": (-7, 8)}
    assert _read(menu) == {"a": (1, 2), "b": (-7, 8), "c": (0, 0)}
    after = stamps()
    assert after["a"] == before["a"] and after["b"] > before["b"]

    with pytest.raises(InvalidStepPositions):
        _save(menu, {"a": (5, 5), "b": (True, 0)})
    assert _save(menu, {"gone": (1, 1)}) == {}
    assert _read(menu) == {"a": (1, 2), "b": (-7, 8), "c": (0, 0)}


def test_clear_returns_what_undo_saves_back() -> None:
    menu, other = _menu(), _menu()
    placed = {"a": (1, 2), "b": (3, 4)}
    _save(menu, placed)
    _save(other, placed)
    removed = repo.clear_step_positions(tenant_id=menu.tenant_id, menu_id=menu.id)
    assert removed == placed
    assert _read(menu) == {} and _read(other) == placed
    assert repo.clear_step_positions(tenant_id=menu.tenant_id, menu_id=menu.id) == {}
    _save(menu, removed)
    assert _read(menu) == placed


def test_undo_never_replaces_a_place_chosen_since_and_returns_what_is_stored(
    owner: Engine,
) -> None:
    menu = _menu()
    here = {"tenant_id": menu.tenant_id, "menu_id": menu.id}
    _save(menu, {"a": (1, 2), "b": (3, 4)})
    removed = repo.clear_step_positions(**here)
    _save(menu, {"b": (70, 80), "c": (5, 6)})  # another tab, before «Deshacer»
    now = {"a": (1, 2), "b": (70, 80), "c": (5, 6)}
    assert repo.restore_step_positions(**here, positions=removed) == now
    assert _read(menu) == now
    assert repo.restore_step_positions(**here, positions={}) == now
    # The limit is of one save: old steps pile up in the table, and undo gives them all back.
    many = {f"s{n}": (n, n) for n in range(MAX_STEP_POSITIONS + 1)}
    assert repo.restore_step_positions(**here, positions=many) == {**many, **now}
    assert _rows(owner, menu.id) == len(many) + 3


def test_positions_never_change_the_menu_its_versions_or_what_customers_get(owner: Engine) -> None:
    menu = _menu()
    here = {"tenant_id": menu.tenant_id, "menu_id": menu.id}
    v1 = repo.save_version(**here, definition=BIANKI_DEMO_MENU, expected_latest=0)
    repo.publish_version(**here, version_id=v1.id, user_id=None)

    def everything() -> tuple[object, ...]:
        with owner.connect() as conn:
            # `xmin` changes with any UPDATE, even one that writes the same values.
            menus = conn.execute(
                text("SELECT xmin::text, to_jsonb(m) FROM whatsapp_menus m WHERE id = :m"),
                {"m": menu.id},
            ).all()
            versions = conn.execute(
                text(
                    "SELECT xmin::text, to_jsonb(v) FROM whatsapp_menu_versions v "
                    "WHERE menu_id = :m ORDER BY version"
                ),
                {"m": menu.id},
            ).all()
        return menus, versions, load_published_menu_for_phone(menu.phone_number_row_id)

    before = everything()
    _save(menu, {"a": (1, 2)})
    _save(menu, {"a": (3, 4), "b": (5, 6)})
    repo.clear_step_positions(**here)
    assert everything() == before
    # «Saved in another tab» does not fire: the newest version is still the first.
    assert repo.save_version(**here, definition=BIANKI_DEMO_MENU, expected_latest=1).version == 2


def test_another_business_neither_sees_nor_touches_them(owner: Engine) -> None:
    menu, other = _menu(), _menu()
    _save(menu, {"a": (1, 2)})
    foreign = {"tenant_id": other.tenant_id, "menu_id": menu.id}
    with pytest.raises(MenuNotFound):
        repo.step_positions(**foreign)
    with pytest.raises(MenuNotFound):
        repo.save_step_positions(**foreign, positions={"a": (9, 9)}, step_ids=STEPS)
    with pytest.raises(MenuNotFound):
        repo.clear_step_positions(**foreign)
    with pytest.raises(MenuNotFound):
        repo.restore_step_positions(**foreign, positions={"a": (9, 9)})
    # RLS itself, below the repository.
    with tenant_session(other.tenant_id) as session:
        assert session.execute(text(f"SELECT count(*) FROM {TABLE}")).scalar_one() == 0
        assert session.execute(text(f"UPDATE {TABLE} SET x = 9")).rowcount == 0
        assert session.execute(text(f"DELETE FROM {TABLE}")).rowcount == 0
    # A row whose business is not its menu's cannot exist.
    with pytest.raises(IntegrityError) as exc_info, tenant_session(other.tenant_id) as session:
        session.execute(
            text(
                f"INSERT INTO {TABLE} (menu_id, step_id, tenant_id, x, y) "
                "VALUES (:m, 'b', :t, 0, 0)"
            ),
            {"m": menu.id, "t": other.tenant_id},
        )
    assert isinstance(exc_info.value.orig, ForeignKeyViolation)
    assert _read(menu) == {"a": (1, 2)}


def test_they_go_with_the_menu_archived_or_deleted(owner: Engine) -> None:
    archived, deleted = _menu(), _menu()
    for menu in (archived, deleted):
        _save(menu, {"a": (1, 2)})
    repo.archive_menu(tenant_id=archived.tenant_id, menu_id=archived.id)
    assert _rows(owner, archived.id) == 0
    with pytest.raises(MenuNotFound):
        _save(archived, {"a": (1, 2)})

    with owner.begin() as conn:
        conn.execute(text("DELETE FROM whatsapp_menus WHERE id = :m"), {"m": deleted.id})
    assert _rows(owner, deleted.id) == 0


def test_a_save_that_races_an_archive_leaves_nothing_behind(owner: Engine) -> None:
    menu = _menu()
    with ThreadPoolExecutor(1) as pool:
        with owner.begin() as conn:  # an «Eliminar» that has not committed yet
            conn.execute(
                text("SELECT 1 FROM whatsapp_menus WHERE id = :m FOR UPDATE"), {"m": menu.id}
            )
            saving = pool.submit(_save, menu, {"a": (1, 2)})
            with pytest.raises(TimeoutError):
                saving.result(timeout=1)
            conn.execute(
                text("UPDATE whatsapp_menus SET archived_at = now() WHERE id = :m"), {"m": menu.id}
            )
        with pytest.raises(MenuNotFound):
            saving.result(timeout=10)
    assert _rows(owner, menu.id) == 0


# --- the migration ------------------------------------------------------------------------


def test_admin_reads_and_only_reads() -> None:
    engine = create_engine(admin_dsn())
    try:
        with engine.connect() as conn:
            conn.execute(text(f"SELECT 1 FROM {TABLE} LIMIT 1"))
            with pytest.raises(DBAPIError) as exc_info:
                conn.execute(text(f"DELETE FROM {TABLE} WHERE false"))
        assert isinstance(exc_info.value.orig, InsufficientPrivilege)
    finally:
        engine.dispose()


@pytest.mark.parametrize("dsn", [webhook_worker_dsn, webhook_dsn, credential_dsn])
def test_no_other_role_reads_the_table(dsn) -> None:
    engine = create_engine(dsn())
    try:
        with engine.connect() as conn, pytest.raises(DBAPIError) as exc_info:
            conn.execute(text(f"SELECT 1 FROM {TABLE} LIMIT 1"))
        assert isinstance(exc_info.value.orig, InsufficientPrivilege)
    finally:
        engine.dispose()


def _shape(conn: Connection) -> dict[str, object]:
    grants = conn.execute(
        text(
            "SELECT grantee, privilege_type FROM information_schema.role_table_grants "
            "WHERE table_name = :t AND grantee <> 'qualify_owner'"
        ),
        {"t": TABLE},
    )
    updatable = conn.execute(
        text(
            "SELECT column_name FROM information_schema.column_privileges "
            "WHERE table_name = :t AND grantee = 'qualify_app' AND privilege_type = 'UPDATE'"
        ),
        {"t": TABLE},
    )
    return {
        "grants": {tuple(r) for r in grants},
        "updatable": set(updatable.scalars()),
        "rls": tuple(
            conn.execute(
                text(
                    "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
                    "WHERE oid = to_regclass(:t)"
                ),
                {"t": TABLE},
            ).one()
        ),
        "policies": [
            (r.policyname, "NULLIF" in r.qual, "NULLIF" in r.with_check)
            for r in conn.execute(
                text("SELECT policyname, qual, with_check FROM pg_policies WHERE tablename = :t"),
                {"t": TABLE},
            )
        ],
    }


def test_shape_and_round_trip(owner: Engine) -> None:
    spec = importlib.util.spec_from_file_location("migration_0218", _MIGRATION)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    expected = {
        "grants": {("qualify_app", p) for p in ("SELECT", "INSERT", "DELETE")}
        | {("qualify_admin", "SELECT")},
        "updatable": {"x", "y", "updated_at"},
        "rls": (True, True),
        "policies": [("tenant_isolation", True, True)],
    }
    with owner.connect() as conn:
        outer = conn.begin()
        try:
            assert _shape(conn) == expected
            with Operations.context(MigrationContext.configure(conn)):
                migration.downgrade()
                assert conn.execute(text("SELECT to_regclass(:t)"), {"t": TABLE}).scalar() is None
                migration.upgrade()
            assert _shape(conn) == expected
        finally:
            outer.rollback()
