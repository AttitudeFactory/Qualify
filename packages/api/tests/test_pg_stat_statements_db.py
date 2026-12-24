"""Migration 0215 (m-25398457): the query statistics belong to the owner alone.

The statements of every business end up in `pg_stat_statements`, so no application role may
read it. The permission check comes before the function runs, so these hold with or without
the library preloaded (CI and the local compose do not preload it).
"""

from __future__ import annotations

from uuid import UUID

import pytest
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

pytestmark = pytest.mark.db

_READS = (
    "SELECT * FROM pg_stat_statements",
    "SELECT * FROM pg_stat_statements_info",
    "SELECT * FROM pg_stat_statements(true)",
    "SELECT * FROM pg_stat_statements_info()",
)


@pytest.mark.parametrize("statement", _READS)
def test_app_role_cannot_read_the_statistics(seeded_ab: tuple[UUID, UUID], statement: str) -> None:
    with pytest.raises(ProgrammingError, match="permission denied"):
        with tenant_session(seeded_ab[0]) as session:
            session.execute(text(statement))


@pytest.mark.parametrize("statement", _READS)
def test_admin_role_cannot_read_the_statistics(statement: str) -> None:
    with pytest.raises(ProgrammingError, match="permission denied"):
        with admin_session() as session:
            session.execute(text(statement))


def test_no_application_role_has_any_privilege_on_them() -> None:
    with admin_session() as session:
        allowed = session.execute(
            text(
                """
                SELECT r.rolname, o.name FROM pg_roles r
                CROSS JOIN (VALUES ('pg_stat_statements'), ('pg_stat_statements_info')) o(name)
                WHERE r.rolname LIKE 'qualify\\_%' AND NOT r.rolsuper
                  AND has_table_privilege(r.rolname, o.name, 'SELECT')
                UNION ALL
                SELECT r.rolname, f.name FROM pg_roles r
                CROSS JOIN (VALUES ('pg_stat_statements(boolean)'),
                                   ('pg_stat_statements_info()')) f(name)
                WHERE r.rolname LIKE 'qualify\\_%' AND NOT r.rolsuper
                  AND has_function_privilege(r.rolname, f.name, 'EXECUTE')
                """
            )
        ).all()
    assert allowed == []
