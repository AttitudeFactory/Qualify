"""Migration 0221 and what only Postgres gives a menu's draft: RLS, grants as the real roles,
writes at the same time, one transaction, and the migration's own round trip inside an owner
transaction that is rolled back. The behaviour shared with the in-memory repository is in
`test_whatsapp_menu_drafts.py`.
"""

from __future__ import annotations

import importlib.util
import os
import traceback
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from typing import Any
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from psycopg.errors import CheckViolation, ForeignKeyViolation, InsufficientPrivilege
from qualify_shared.db.admin import admin_session
from qualify_shared.db.config import admin_dsn, credential_dsn, webhook_dsn, webhook_worker_dsn
from qualify_shared.db.session import tenant_session
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError, IntegrityError

from qualify_api.whatsapp.menus import (
    MenuDraftConflict,
    MenuDraftNotSaved,
    MenuDraftRecord,
    MenuNotFound,
    MenuRecord,
    MenuVersionRecord,
    load_published_menu_for_phone,
)

from .menu_draft_editor import HALF, SECRET, Editor, postgres_editor

pytestmark = pytest.mark.db

TABLE = "whatsapp_menu_drafts"
_MIGRATION = (
    Path(__file__).resolve().parents[3]
    / "migrations/postgres/versions/0221_whatsapp_menu_drafts.py"
)


@pytest.fixture
def owner() -> Iterator[Engine]:
    engine = create_engine(os.environ["QUALIFY_MIGRATION_DSN"])
    try:
        yield engine
    finally:
        engine.dispose()


def _row(owner: Engine, ed: Editor) -> Any:
    with owner.connect() as conn:
        return conn.execute(
            text(f"SELECT xmin::text AS xmin, form, revision FROM {TABLE} WHERE menu_id = :m"),
            {"m": ed.menu.id},
        ).one_or_none()


def _together(*calls: Callable[[], object]) -> list[object]:
    """Run them at the same time; a refusal is a result."""
    barrier = Barrier(len(calls))

    def run(call: Callable[[], object]) -> object:
        barrier.wait(timeout=10)
        try:
            return call()
        except (MenuDraftConflict, MenuNotFound) as exc:
            return exc

    with ThreadPoolExecutor(len(calls)) as pool:
        return list(pool.map(run, calls))


@pytest.mark.parametrize("first", [True, False], ids=["no-draft-yet", "over-one"])
def test_two_saves_over_the_same_revision_one_wins(owner: Engine, first: bool) -> None:
    for _ in range(5):
        ed = postgres_editor()
        start = 0 if first else ed.save({"a": 0}, 0).revision
        results = _together(
            lambda: ed.save({"a": "una"}, start), lambda: ed.save({"a": "otra"}, start)
        )
        (won,) = [r for r in results if isinstance(r, MenuDraftRecord)]
        (lost,) = [r for r in results if isinstance(r, MenuDraftConflict)]
        assert lost.current == won == ed.draft()
        assert won.revision == start + 1


def test_the_same_first_save_twice_at_once_is_one(owner: Engine) -> None:
    ed = postgres_editor()
    results = _together(lambda: ed.save(HALF, 0), lambda: ed.save(HALF, 0))
    assert results == [ed.draft(), ed.draft()]
    assert ed.draft().revision == 1


def test_a_save_and_a_version_at_once_lose_nothing() -> None:
    for _ in range(8):
        ed = postgres_editor()
        ed.save({"a": 1}, 0)
        draft, version = _together(
            lambda: ed.save({"a": 2}, 1), lambda: ed.version("Hola", 0, draft_revision=1)
        )
        if isinstance(version, MenuVersionRecord):
            assert isinstance(draft, MenuDraftConflict)
            assert (ed.draft().form, ed.draft().revision, ed.versions()) == (None, 2, 1)
        else:
            assert isinstance(version, MenuDraftConflict) and isinstance(draft, MenuDraftRecord)
            assert (ed.draft().form, ed.draft().revision, ed.versions()) == ({"a": 2}, 2, 0)


def test_a_save_waits_for_a_version_in_progress(owner: Engine) -> None:
    ed = postgres_editor()
    ed.save({"a": 1}, 0)
    with ThreadPoolExecutor(1) as pool:
        # What `save_version` holds and writes, not committed yet.
        with tenant_session(ed.menu.tenant_id) as session:
            session.execute(
                text("SELECT 1 FROM whatsapp_menus WHERE id = :m FOR UPDATE"), {"m": ed.menu.id}
            )
            saving = pool.submit(ed.save, {"a": 2}, 1)
            with pytest.raises(TimeoutError):
                saving.result(timeout=1)
            session.execute(
                text(f"UPDATE {TABLE} SET form = NULL, revision = 2 WHERE menu_id = :m"),
                {"m": ed.menu.id},
            )
        with pytest.raises(MenuDraftConflict) as exc_info:
            saving.result(timeout=10)
    assert exc_info.value.current.revision == 2 and ed.draft().form is None


def test_a_save_and_a_discard_at_once_lose_nothing() -> None:
    for _ in range(8):
        ed = postgres_editor()
        ed.save({"a": 1}, 0)
        saved, cleared = _together(lambda: ed.save({"a": 2}, 1), lambda: ed.clear(1))
        if isinstance(saved, MenuDraftRecord):
            assert isinstance(cleared, MenuDraftConflict) and cleared.current == saved
            assert ed.draft() == saved and saved.form == {"a": 2}
        else:
            assert isinstance(saved, MenuDraftConflict) and isinstance(cleared, MenuDraftRecord)
            assert ed.draft() == cleared and (cleared.form, cleared.revision) == (None, 2)


def test_a_discard_waits_for_a_save_in_progress() -> None:
    ed = postgres_editor()
    ed.save({"a": 1}, 0)
    with ThreadPoolExecutor(1) as pool:
        # What `save_draft` writes, not committed yet.
        with tenant_session(ed.menu.tenant_id) as session:
            session.execute(
                text(f"UPDATE {TABLE} SET form = '{{\"a\": 2}}', revision = 2 WHERE menu_id = :m"),
                {"m": ed.menu.id},
            )
            clearing = pool.submit(ed.clear, 1)
            with pytest.raises(TimeoutError):
                clearing.result(timeout=1)
        with pytest.raises(MenuDraftConflict) as exc_info:
            clearing.result(timeout=10)
    assert exc_info.value.current.revision == 2 and ed.draft().form == {"a": 2}


@pytest.mark.parametrize("first", [True, False], ids=["no-draft-yet", "over-one"])
def test_a_save_and_a_removal_at_once_leave_no_draft(owner: Engine, first: bool) -> None:
    for _ in range(8):
        ed = postgres_editor()
        start = 0 if first else ed.save({"a": 1}, 0).revision
        saved, removed = _together(
            lambda: ed.save({"a": 2}, start), lambda: ed.repo.archive_menu(**ed.here)
        )
        assert isinstance(removed, MenuRecord) and removed.archived_at is not None
        assert isinstance(saved, MenuDraftRecord | MenuNotFound)
        row = _row(owner, ed)
        assert row is None or row.form is None


def test_a_save_waits_for_a_removal_in_progress(owner: Engine) -> None:
    ed = postgres_editor()
    with ThreadPoolExecutor(1) as pool:
        # What `archive_menu` holds and writes, not committed yet.
        with tenant_session(ed.menu.tenant_id) as session:
            session.execute(
                text("SELECT 1 FROM whatsapp_menus WHERE id = :m FOR UPDATE"), {"m": ed.menu.id}
            )
            session.execute(
                text("UPDATE whatsapp_menus SET archived_at = now() WHERE id = :m"),
                {"m": ed.menu.id},
            )
            saving = pool.submit(ed.save, HALF, 0)
            with pytest.raises(TimeoutError):
                saving.result(timeout=1)
        with pytest.raises(MenuNotFound):
            saving.result(timeout=10)
    assert _row(owner, ed) is None


def test_a_removal_waits_for_a_first_save_in_progress(owner: Engine) -> None:
    ed = postgres_editor()
    with ThreadPoolExecutor(1) as pool:
        # A first draft not committed yet: the removal cannot see it, so it has to wait.
        with tenant_session(ed.menu.tenant_id) as session:
            session.execute(
                text(
                    f"INSERT INTO {TABLE} (menu_id, tenant_id, form, form_version, base_version) "
                    "VALUES (:m, :t, '{}', 1, 0)"
                ),
                {"m": ed.menu.id, "t": ed.menu.tenant_id},
            )
            removing = pool.submit(ed.repo.archive_menu, **ed.here)
            with pytest.raises(TimeoutError):
                removing.result(timeout=1)
        assert removing.result(timeout=10).archived_at is not None
    assert (_row(owner, ed).form, _row(owner, ed).revision) == (None, 2)


def test_the_version_and_the_emptied_draft_are_one_transaction(
    owner: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    ed = postgres_editor()
    ed.save(HALF, 0)
    before = _row(owner, ed)

    def explode(_row: object) -> None:
        raise RuntimeError("after both writes, before the commit")

    with monkeypatch.context() as patch:
        patch.setattr("qualify_api.whatsapp.menus.repository._version_record", explode)
        with pytest.raises(RuntimeError):
            ed.version("Hola", 0, draft_revision=1)
    assert _row(owner, ed) == before and ed.versions() == 0
    ed.version("Hola", 0, draft_revision=1)
    assert (_row(owner, ed).form, _row(owner, ed).revision) == (None, 2)


def test_saving_again_or_without_a_draft_revision_does_not_touch_the_row(owner: Engine) -> None:
    ed = postgres_editor()
    ed.save(HALF, 0)
    before = _row(owner, ed)  # `xmin` changes with any UPDATE
    ed.save(HALF, 0)
    ed.version("Hola", 0)
    assert _row(owner, ed) == before


def test_archiving_empties_the_row_and_deleting_the_menu_removes_it(owner: Engine) -> None:
    archived, deleted = postgres_editor(), postgres_editor()
    for ed in (archived, deleted):
        ed.save(HALF, 0)
    archived.repo.archive_menu(**archived.here)
    assert (_row(owner, archived).form, _row(owner, archived).revision) == (None, 2)
    with pytest.raises(MenuNotFound):
        archived.save(HALF, 2)
    with owner.begin() as conn:
        conn.execute(text("DELETE FROM whatsapp_menus WHERE id = :m"), {"m": deleted.menu.id})
    assert _row(owner, deleted) is None


def test_a_draft_never_changes_what_customers_get(owner: Engine) -> None:
    ed = postgres_editor()
    v1 = ed.version("Hola", 0)
    ed.repo.publish_version(**ed.here, version_id=v1.id, user_id=None)
    answering = load_published_menu_for_phone(ed.menu.phone_number_row_id)
    assert answering is not None and answering[1] == v1.id
    ed.save({"start": "otro"}, 0, base_version=1, from_version_id=v1.id)
    assert load_published_menu_for_phone(ed.menu.phone_number_row_id) == answering


def test_rls_hides_another_business_draft(owner: Engine) -> None:
    ed, other = postgres_editor(), postgres_editor()
    ed.save(HALF, 0)
    before = _row(owner, ed)
    with tenant_session(other.menu.tenant_id) as session:
        assert session.execute(text(f"SELECT count(*) FROM {TABLE}")).scalar_one() == 0
        assert session.execute(text(f"UPDATE {TABLE} SET form = NULL")).rowcount == 0
    insert = text(
        f"INSERT INTO {TABLE} (menu_id, tenant_id, form, form_version, base_version) "
        "VALUES (:m, :t, '{}', 1, 0)"
    )
    # Signed as the other business: refused by the policy.
    with pytest.raises(DBAPIError) as refused, tenant_session(other.menu.tenant_id) as session:
        session.execute(insert, {"m": other.menu.id, "t": ed.menu.tenant_id})
    assert isinstance(refused.value.orig, InsufficientPrivilege)
    # A row whose business is not its menu's cannot exist.
    free = postgres_editor()
    with pytest.raises(IntegrityError) as crossed, tenant_session(other.menu.tenant_id) as session:
        session.execute(insert, {"m": free.menu.id, "t": other.menu.tenant_id})
    assert isinstance(crossed.value.orig, ForeignKeyViolation)
    assert _row(owner, ed) == before


def test_a_refused_write_does_not_quote_the_draft() -> None:
    ed = postgres_editor()
    with pytest.raises(MenuDraftNotSaved) as exc_info:
        ed.save({"body": SECRET}, 0, user_id=uuid4())  # no such person: a foreign key
    assert exc_info.value.sqlstate == "23503"
    assert SECRET not in "".join(traceback.format_exception(exc_info.value))
    assert ed.draft().revision == 0


def test_the_database_backs_the_size_and_the_shape() -> None:
    ed = postgres_editor()
    ed.save({}, 0)
    for form in ("'[]'", "'null'", "jsonb_build_object('a', repeat('x', 1048576))"):
        with pytest.raises(IntegrityError) as exc_info, tenant_session(ed.menu.tenant_id) as s:
            s.execute(text(f"UPDATE {TABLE} SET form = {form}"))
        assert isinstance(exc_info.value.orig, CheckViolation), form


# --- grants and the migration ---------------------------------------------------------------


@pytest.mark.parametrize("dsn", [webhook_worker_dsn, webhook_dsn, credential_dsn])
@pytest.mark.parametrize("sql", ["SELECT 1", "SELECT form", "SELECT menu_id"])
def test_the_roles_that_answer_or_receive_cannot_read_it(dsn, sql: str) -> None:
    engine = create_engine(dsn())
    try:
        with engine.connect() as conn, pytest.raises(DBAPIError) as exc_info:
            conn.execute(text(f"{sql} FROM {TABLE} LIMIT 1"))
        assert isinstance(exc_info.value.orig, InsufficientPrivilege)
    finally:
        engine.dispose()


def test_admin_reads_and_only_reads() -> None:
    with admin_session() as session:
        session.execute(text(f"SELECT 1 FROM {TABLE} LIMIT 1"))
    engine = create_engine(admin_dsn())
    try:
        with engine.connect() as conn, pytest.raises(DBAPIError) as exc_info:
            conn.execute(text(f"UPDATE {TABLE} SET form = NULL WHERE false"))
        assert isinstance(exc_info.value.orig, InsufficientPrivilege)
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    "sql",
    [
        f"DELETE FROM {TABLE} WHERE false",
        f"UPDATE {TABLE} SET menu_id = menu_id WHERE false",
        f"UPDATE {TABLE} SET tenant_id = tenant_id WHERE false",
        f"UPDATE {TABLE} SET created_at = now() WHERE false",
    ],
)
def test_the_app_neither_deletes_nor_moves_a_draft(sql: str) -> None:
    with pytest.raises(DBAPIError) as exc_info, tenant_session(uuid4()) as session:
        session.execute(text(sql))
    assert isinstance(exc_info.value.orig, InsufficientPrivilege)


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
            "SELECT grantee, column_name FROM information_schema.column_privileges "
            "WHERE table_name = :t AND privilege_type = 'UPDATE' AND grantee <> 'qualify_owner'"
        ),
        {"t": TABLE},
    )
    grantees = conn.execute(
        text(
            "SELECT DISTINCT grantee FROM information_schema.column_privileges "
            "WHERE table_name = :t"
        ),
        {"t": TABLE},
    )
    return {
        "grants": {tuple(r) for r in grants},
        "updatable": {tuple(r) for r in updatable},
        "grantees": set(grantees.scalars()),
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
    spec = importlib.util.spec_from_file_location("migration_0221", _MIGRATION)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    expected = {
        "grants": {("qualify_app", "SELECT"), ("qualify_app", "INSERT")}
        | {("qualify_admin", "SELECT")},
        "updatable": {("qualify_app", c) for c in migration.UPDATABLE.split(", ")},
        "grantees": {"qualify_owner", "qualify_app", "qualify_admin"},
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
