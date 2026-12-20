"""Offline tests of «Usada en» (m-25264116): the query is scoped to the CALLER's tenant
folder (so another business's medium can never match) and runs through `tenant_session`;
the summaries come back in the query's order. The SQL itself runs in
`test_business_media_uses_db.py`."""

from __future__ import annotations

from contextlib import contextmanager
from uuid import UUID, uuid4

from sqlalchemy.dialects import postgresql

from qualify_api.catalog import business_media_uses as uses

TENANT = UUID("a0000000-0000-4000-8000-000025264116")


class _Session:
    def __init__(self, rows: list[tuple[UUID, object]]) -> None:
        self.rows, self.statements = rows, []

    def execute(self, statement):  # noqa: ANN001, ANN201
        self.statements.append(statement)
        rows = self.rows

        class _Result:
            def all(self) -> list[tuple[UUID, object]]:
                return rows

        return _Result()


def _patch(monkeypatch, session: _Session, opened: list[UUID]) -> None:  # noqa: ANN001
    @contextmanager
    def fake_tenant_session(tenant_id: UUID):  # noqa: ANN202
        opened.append(tenant_id)
        yield session

    monkeypatch.setattr(uses, "tenant_session", fake_tenant_session)


def test_query_matches_only_this_tenants_folder_and_layer_ref(monkeypatch) -> None:  # noqa: ANN001
    media_id, opened = uuid4(), []
    session = _Session([])
    _patch(monkeypatch, session, opened)

    assert uses.media_uses(tenant_id=TENANT, media_id=media_id) == ()

    assert opened == [TENANT]
    sql = str(
        session.statements[0].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert f"gallery/{TENANT}/{media_id}/" in sql
    assert f"n:{media_id}" in sql
    assert "coalesce(content_drafts.parent_draft_id, content_drafts.id)" in sql


def test_summaries_keep_the_query_order_and_drop_what_the_reader_hides(monkeypatch) -> None:  # noqa: ANN001
    newest, oldest, hidden = uuid4(), uuid4(), uuid4()
    _patch(monkeypatch, _Session([(newest, None), (hidden, None), (oldest, None)]), [])

    class Reader:
        def get_many(self, *, tenant_id: UUID, post_ids):  # noqa: ANN001, ANN201
            assert tenant_id == TENANT and list(post_ids) == [newest, hidden, oldest]
            return {oldest: "old", newest: "new"}  # a loose try / deeper part is not a post

    found = uses.media_uses(tenant_id=TENANT, media_id=uuid4(), reader=Reader())
    assert found == ("new", "old")
