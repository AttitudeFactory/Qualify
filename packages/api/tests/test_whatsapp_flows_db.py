"""Migrations 0196 (m-25362553), 0198 (m-25362556) and 0203 (m-25379645):
`whatsapp_flows` — grants per real
role, RLS, the checks and `PostgresFlowRepository` through the production doors. Same method as
`test_whatsapp_marketing_schema_db.py`. Every Flow gets fresh ids, so a database that keeps
data between runs does not collide.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from psycopg.errors import CheckViolation, ForeignKeyViolation, InsufficientPrivilege
from qualify_shared.db.admin import admin_session
from qualify_shared.db.config import admin_dsn, app_dsn, credential_dsn, webhook_worker_dsn
from qualify_shared.db.session import tenant_session
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError, IntegrityError

from qualify_api.connections.models import PlatformApp, SocialConnection
from qualify_api.tenancy.models import Tenant, User
from qualify_api.whatsapp.client import FlowInfo
from qualify_api.whatsapp.flow_status import PostgresFlowStatusRepository
from qualify_api.whatsapp.flows import (
    FlowBusy,
    FlowRecord,
    FlowService,
    PostgresFlowRepository,
    RecentSend,
    has_order_flow,
    list_order_flows,
    load_flow_spec,
    load_order_flow_for_phone,
)
from qualify_api.whatsapp.models import WhatsAppOutboxItem, WhatsAppPhoneNumber
from qualify_api.whatsapp.templates import WabaRef

pytestmark = pytest.mark.db

TENANT = UUID("a0000000-0000-4000-8000-000025362553")
OTHER_TENANT = UUID("a0000000-0000-4000-8000-000025362554")
_FLOW_JSON = {"version": "7.3", "screens": [{"id": "WELCOME", "layout": {"children": []}}]}

_ROLE_DSNS = {
    "app": app_dsn,
    "admin": admin_dsn,
    "worker": webhook_worker_dsn,
    "credential": credential_dsn,
}
_INSERT = (
    "INSERT INTO whatsapp_flows (tenant_id, waba_id, meta_flow_id, name, category, "
    "pipeline_version) SELECT gen_random_uuid(), 'w', 'f', 'n', 'OTHER', 'v1' WHERE false"
)


@pytest.fixture(scope="module")
def engines() -> Iterator[dict[str, Engine]]:
    built = {name: create_engine(dsn()) for name, dsn in _ROLE_DSNS.items()}
    built["owner"] = create_engine(os.environ["QUALIFY_MIGRATION_DSN"])
    try:
        yield built
    finally:
        for engine in built.values():
            engine.dispose()


def _attempt(engine: Engine, sql: str) -> str:
    with engine.connect() as conn:
        trans = conn.begin()
        try:
            conn.execute(text(sql))
            return "ok"
        except DBAPIError as exc:
            if isinstance(exc.orig, InsufficientPrivilege):
                return "denied"
            raise
        finally:
            trans.rollback()


# --- grants ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM whatsapp_flows LIMIT 1",
        _INSERT,
        "UPDATE whatsapp_flows SET flow_json = flow_json WHERE false",
    ],
)
def test_app_selects_inserts_and_updates(engines, sql: str) -> None:
    assert _attempt(engines["app"], sql) == "ok"


def test_nobody_deletes(engines) -> None:
    for role in ("app", "admin", "worker", "credential"):
        assert _attempt(engines[role], "DELETE FROM whatsapp_flows WHERE false") == "denied", role


def test_admin_reads_only(engines) -> None:
    assert _attempt(engines["admin"], "SELECT * FROM whatsapp_flows LIMIT 1") == "ok"
    assert _attempt(engines["admin"], _INSERT) == "denied"
    assert _attempt(engines["admin"], "UPDATE whatsapp_flows SET name = name WHERE false") == (
        "denied"
    )


def test_credential_is_denied_everything(engines) -> None:
    role = "credential"
    assert _attempt(engines[role], "SELECT 1 FROM whatsapp_flows LIMIT 1") == "denied"
    assert _attempt(engines[role], "SELECT name FROM whatsapp_flows LIMIT 1") == "denied"
    assert _attempt(engines[role], _INSERT) == "denied"
    assert _attempt(engines[role], "UPDATE whatsapp_flows SET name = name WHERE false") == (
        "denied"
    )


def test_worker_reads_only_the_lookup_columns(engines) -> None:
    """0198: the order-form lookup's columns; never the JSON, the name or a write."""
    role = "worker"
    sql = "SELECT id, tenant_id, waba_id, meta_flow_id, status, updated_at FROM whatsapp_flows"
    assert _attempt(engines[role], sql + " LIMIT 1") == "ok"
    assert _attempt(engines[role], "SELECT flow_json FROM whatsapp_flows LIMIT 1") == "denied"
    assert _attempt(engines[role], "SELECT name FROM whatsapp_flows LIMIT 1") == "denied"
    assert _attempt(engines[role], _INSERT) == "denied"
    assert _attempt(engines[role], "UPDATE whatsapp_flows SET name = name WHERE false") == (
        "denied"
    )


def test_exactly_the_documented_grants_and_nothing_more(engines) -> None:
    with engines["owner"].connect() as conn:
        table_level = {
            (r.grantee, r.privilege_type)
            for r in conn.execute(
                text(
                    "SELECT grantee, privilege_type FROM information_schema.role_table_grants "
                    "WHERE table_name = 'whatsapp_flows' "
                    "AND grantee LIKE 'qualify_%' AND grantee <> 'qualify_owner'"
                )
            )
        }
        column_level = {
            (r.grantee, r.privilege_type, r.column_name)
            for r in conn.execute(
                text(
                    "SELECT grantee, privilege_type, column_name "
                    "FROM information_schema.column_privileges "
                    "WHERE table_name = 'whatsapp_flows' "
                    "AND grantee LIKE 'qualify_%' AND grantee <> 'qualify_owner'"
                )
            )
        }
    assert table_level == {
        ("qualify_app", "SELECT"),
        ("qualify_app", "INSERT"),
        ("qualify_app", "UPDATE"),
        ("qualify_admin", "SELECT"),
    }
    # Every column privilege is the expansion of a table-level one, except the worker's
    # order-Flow read (0198) and status path (0199).
    assert {row for row in column_level if row[:2] not in table_level} == {
        *(
            ("qualify_webhook_worker", "SELECT", column)
            for column in (
                "id",
                "tenant_id",
                "waba_id",
                "meta_flow_id",
                "status",
                "updated_at",
                "json_version",
                "spec",
                "spec_hash",
                "spec_version",
                "replaced_at",
                "phone_number_row_id",
                "endpoint_mode",  # 0211
                "status_event_at",  # 0212
            )
        ),
        ("qualify_webhook_worker", "UPDATE", "status"),
        ("qualify_webhook_worker", "UPDATE", "updated_at"),
        ("qualify_webhook_worker", "UPDATE", "status_event_at"),
    }


def test_rls_is_enabled_forced_and_the_policy_is_the_house_one(engines) -> None:
    with engines["owner"].connect() as conn:
        flags = conn.execute(
            text(
                "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
                "WHERE relname = 'whatsapp_flows' AND relkind = 'r'"
            )
        ).one()
        policies = conn.execute(
            text(
                "SELECT policyname, qual, with_check FROM pg_policies "
                "WHERE tablename = 'whatsapp_flows'"
            )
        ).all()
    assert tuple(flags) == (True, True)
    assert [p.policyname for p in policies] == ["tenant_isolation"]
    assert "NULLIF" in policies[0].qual.upper()
    assert "NULLIF" in policies[0].with_check.upper()


# --- behaviour with real rows ---------------------------------------------------------------


def _ensure_tenant(session, tenant_id: UUID, name: str) -> None:
    if session.get(Tenant, tenant_id) is None:
        session.add(
            Tenant(id=tenant_id, name=name, country="CO", timezone="America/Bogota", currency="COP")
        )
        session.flush()


def _seed_number(tenant_id: UUID, platform_app_id: UUID, user_id: UUID, waba: str) -> UUID:
    with tenant_session(tenant_id) as session:
        conn = SocialConnection(
            tenant_id=tenant_id,
            platform_app_id=platform_app_id,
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
        session.add(conn)
        session.flush()
        phone = WhatsAppPhoneNumber(
            tenant_id=tenant_id,
            connection_id=conn.id,
            waba_id=waba,
            phone_number_id=f"pn-{uuid4()}",
            display_phone_number="+57 300 000 0000",
        )
        session.add(phone)
        session.flush()
        return phone.id


@pytest.fixture
def seeded() -> dict[str, UUID | str]:
    """Two tenants, each with a user and a WhatsApp number on its own WABA."""
    with admin_session() as session:
        _ensure_tenant(session, TENANT, "t-flows-a")
        _ensure_tenant(session, OTHER_TENANT, "t-flows-b")
        app = PlatformApp(app_id=f"app-{uuid4()}", secret_ref="ref", api_version="v21.0")
        user_a = User(tenant_id=TENANT, email=f"a-{uuid4()}@flows.co", display_name="A")
        user_b = User(tenant_id=OTHER_TENANT, email=f"b-{uuid4()}@flows.co", display_name="B")
        session.add_all([app, user_a, user_b])
        session.flush()
        app_id, user_a_id, user_b_id = app.id, user_a.id, user_b.id
    waba_a, waba_b = f"waba-{uuid4()}", f"waba-{uuid4()}"
    return {
        "user_a": user_a_id,
        "user_b": user_b_id,
        "waba_a": waba_a,
        "waba_b": waba_b,
        "phone_a": _seed_number(TENANT, app_id, user_a_id, waba_a),
        "phone_b": _seed_number(OTHER_TENANT, app_id, user_b_id, waba_b),
    }


def _flow(tenant_id: UUID, waba: str, **overrides) -> FlowRecord:
    base = FlowRecord(
        id=uuid4(),
        tenant_id=tenant_id,
        waba_id=waba,
        meta_flow_id=f"meta-{uuid4()}",
        name="Contacto",
        category="LEAD_GENERATION",
        pipeline_version="flows-v1",
    )
    return replace(base, **overrides)


repo = PostgresFlowRepository()


def test_save_round_trip_and_second_save_keeps_the_first_identity(seeded) -> None:
    first = repo.save(
        _flow(
            TENANT,
            seeded["waba_a"],
            phone_number_row_id=seeded["phone_a"],
            created_by_user_id=seeded["user_a"],
        )
    )
    assert first.status == "DRAFT"
    assert (first.flow_json, first.json_version, first.validation_errors) == (None, None, [])
    assert first.created_at is not None and first.updated_at is not None
    assert repo.get(tenant_id=TENANT, flow_id=first.id) == first

    second = repo.save(
        replace(
            first,
            id=uuid4(),
            phone_number_row_id=None,
            created_by_user_id=None,
            waba_id="other",
            name="Contacto v2",
            category="OTHER",
            status="PUBLISHED",
            json_version="7.3",
            flow_json=_FLOW_JSON,
            validation_errors=[{"error": "X"}],
            pipeline_version="flows-v2",
        )
    )
    assert (second.id, second.waba_id, second.phone_number_row_id) == (
        first.id,
        seeded["waba_a"],
        seeded["phone_a"],
    )
    assert (second.created_by_user_id, second.created_at) == (
        seeded["user_a"],
        first.created_at,
    )
    # A save never changes the status of an existing row; only `set_status` does.
    assert (second.name, second.category, second.status, second.pipeline_version) == (
        "Contacto v2",
        "OTHER",
        "DRAFT",
        "flows-v2",
    )
    assert (second.json_version, second.flow_json) == ("7.3", _FLOW_JSON)
    assert second.validation_errors == [{"error": "X"}]
    assert second.updated_at > first.updated_at
    assert len(repo.list(tenant_id=TENANT, waba_id=seeded["waba_a"])) == 1


def test_list_is_ordered_and_filtered_by_waba(seeded) -> None:
    b = repo.save(_flow(TENANT, seeded["waba_a"], name="B"))
    a = repo.save(_flow(TENANT, seeded["waba_a"], name="A"))
    repo.save(_flow(TENANT, seeded["waba_b"], name="elsewhere"))
    assert [r.id for r in repo.list(tenant_id=TENANT, waba_id=seeded["waba_a"])] == [a.id, b.id]
    assert {r.id for r in repo.list(tenant_id=TENANT)} >= {a.id, b.id}


def test_set_status(seeded) -> None:
    flow = repo.save(_flow(TENANT, seeded["waba_a"], json_version="7.3", flow_json=_FLOW_JSON))
    assert repo.set_status(tenant_id=TENANT, flow_id=flow.id, status="PUBLISHED") is True
    after = repo.get(tenant_id=TENANT, flow_id=flow.id)
    assert after is not None
    assert after.status == "PUBLISHED"
    assert after.updated_at > flow.updated_at
    assert repo.set_status(tenant_id=TENANT, flow_id=uuid4(), status="BLOCKED") is False
    with pytest.raises(ValueError):
        repo.set_status(tenant_id=TENANT, flow_id=flow.id, status="published")
    assert repo.get(tenant_id=TENANT, flow_id=flow.id) == after


def test_another_tenant_cannot_read_list_set_status_or_overwrite(seeded) -> None:
    mine = repo.save(_flow(OTHER_TENANT, seeded["waba_b"], name="Mine"))

    assert repo.get(tenant_id=TENANT, flow_id=mine.id) is None
    assert repo.list(tenant_id=TENANT, waba_id=seeded["waba_b"]) == []
    assert repo.set_status(tenant_id=TENANT, flow_id=mine.id, status="BLOCKED") is False
    with pytest.raises(DBAPIError) as exc:
        repo.save(
            _flow(
                TENANT,
                seeded["waba_a"],
                meta_flow_id=mine.meta_flow_id,
                name="Hijacked",
                status="PUBLISHED",
                json_version="7.3",
                flow_json=_FLOW_JSON,
            )
        )
    assert isinstance(exc.value.orig, InsufficientPrivilege)
    assert repo.get(tenant_id=OTHER_TENANT, flow_id=mine.id) == mine


def test_no_tenant_context_sees_no_rows(engines, seeded) -> None:
    repo.save(_flow(TENANT, seeded["waba_a"]))
    with engines["app"].connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM whatsapp_flows")).scalar_one() == 0


def test_a_number_of_another_tenant_is_refused(seeded) -> None:
    with pytest.raises(IntegrityError) as exc:
        repo.save(_flow(TENANT, seeded["waba_a"], phone_number_row_id=seeded["phone_b"]))
    assert isinstance(exc.value.orig, ForeignKeyViolation)
    assert "fk_wa_flow_phone_tenant" in str(exc.value.orig)


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        (
            {"status": "ARCHIVED", "json_version": "7.3", "flow_json": _FLOW_JSON},
            "ck_wa_flow_status",
        ),
        ({"status": "PUBLISHED"}, "ck_wa_flow_published_json"),
        ({"json_version": "7.3"}, "ck_wa_flow_json_pair"),
        ({"flow_json": _FLOW_JSON}, "ck_wa_flow_json_pair"),
        ({"flow_json": ["not", "an", "object"], "json_version": "7.3"}, "ck_wa_flow_json_object"),
        ({"validation_errors": {"a": 1}}, "ck_wa_flow_errors_array"),
        ({"name": "  "}, "ck_wa_flow_name_not_blank"),
        ({"waba_id": " "}, "ck_wa_flow_waba_not_blank"),
        ({"meta_flow_id": ""}, "ck_wa_flow_meta_id_not_blank"),
        ({"category": ""}, "ck_wa_flow_category_not_blank"),
        ({"pipeline_version": " "}, "ck_wa_flow_pipeline_not_blank"),
    ],
)
def test_the_checks_refuse_what_they_name(seeded, overrides: dict, constraint: str) -> None:
    with pytest.raises(IntegrityError) as exc:
        repo.save(_flow(TENANT, seeded["waba_a"], **overrides))
    assert isinstance(exc.value.orig, CheckViolation)
    assert constraint in str(exc.value.orig)


def test_worker_sees_and_moves_only_the_status_path(engines) -> None:
    worker = engines["worker"]
    assert _attempt(worker, "SELECT id, status, json_version FROM whatsapp_flows LIMIT 1") == "ok"
    assert _attempt(worker, "SELECT name FROM whatsapp_flows LIMIT 1") == "denied"
    assert _attempt(worker, "SELECT flow_json FROM whatsapp_flows LIMIT 1") == "denied"
    assert _attempt(worker, _INSERT) == "denied"
    assert _attempt(worker, "UPDATE whatsapp_flows SET name = 'x' WHERE false") == "denied"


def test_worker_transition_is_guarded_and_idempotent(seeded) -> None:
    status_repo = PostgresFlowStatusRepository()
    flow = repo.save(_flow(TENANT, seeded["waba_a"], json_version="7.3", flow_json=_FLOW_JSON))
    repo.set_status(tenant_id=TENANT, flow_id=flow.id, status="PUBLISHED")
    keys = {
        "tenant_id": TENANT,
        "waba_id": seeded["waba_a"],
        "meta_flow_id": flow.meta_flow_id,
        "sent_at": None,
    }

    assert status_repo.transition(**keys, new_status="THROTTLED") is True
    assert status_repo.transition(**keys, new_status="THROTTLED") is False  # replay
    assert status_repo.transition(**keys, new_status="DRAFT") is False  # never back to DRAFT
    assert repo.get(tenant_id=TENANT, flow_id=flow.id).status == "THROTTLED"
    # Another tenant's resolution never reaches the row.
    assert status_repo.transition(**{**keys, "tenant_id": OTHER_TENANT}, new_status="BLOCKED") is (
        False
    )
    # A draft without JSON is left alone instead of tripping the 0196 CHECK.
    draft = repo.save(_flow(TENANT, seeded["waba_a"]))
    assert (
        status_repo.transition(**{**keys, "meta_flow_id": draft.meta_flow_id}, new_status="BLOCKED")
        is False
    )


def test_a_status_older_than_the_last_one_applied_is_ignored(seeded) -> None:
    status_repo = PostgresFlowStatusRepository()
    flow = repo.save(_flow(TENANT, seeded["waba_a"], json_version="7.3", flow_json=_FLOW_JSON))
    repo.set_status(tenant_id=TENANT, flow_id=flow.id, status="PUBLISHED")

    def move(status: str, minute: int) -> bool:
        return status_repo.transition(
            tenant_id=TENANT,
            waba_id=seeded["waba_a"],
            meta_flow_id=flow.meta_flow_id,
            new_status=status,
            sent_at=datetime(2026, 12, 22, 10, minute, tzinfo=UTC),
        )

    assert move("BLOCKED", 1)  # no stored time yet
    assert move("PUBLISHED", 5)
    assert not move("BLOCKED", 1)  # Meta sends the first one again
    assert repo.get(tenant_id=TENANT, flow_id=flow.id).status == "PUBLISHED"
    before = repo.get(tenant_id=TENANT, flow_id=flow.id).updated_at
    assert not move("PUBLISHED", 9)  # nothing changes, but its time counts
    assert repo.get(tenant_id=TENANT, flow_id=flow.id).updated_at == before
    assert not move("THROTTLED", 7)
    assert move("BLOCKED", 10)  # a second real block
    assert repo.get(tenant_id=TENANT, flow_id=flow.id).status == "BLOCKED"


def test_set_status_without_json_is_refused_by_the_check(seeded) -> None:
    draft = repo.save(_flow(TENANT, seeded["waba_a"]))
    with pytest.raises(IntegrityError) as exc:
        repo.set_status(tenant_id=TENANT, flow_id=draft.id, status="PUBLISHED")
    assert "ck_wa_flow_published_json" in str(exc.value.orig)
    assert repo.get(tenant_id=TENANT, flow_id=draft.id) == draft


# --- the menu's order form (m-25362556) -----------------------------------------------------


def test_order_flow_is_the_numbers_sendable_flow_for_both_doors(seeded) -> None:
    phone_a = seeded["phone_a"]
    assert not has_order_flow(TENANT, phone_a)
    assert load_order_flow_for_phone(phone_a) is None
    draft = repo.save(_flow(TENANT, seeded["waba_a"], flow_json=_FLOW_JSON, json_version="7.3"))
    assert not has_order_flow(TENANT, phone_a)  # a DRAFT is not sendable
    repo.set_status(tenant_id=TENANT, flow_id=draft.id, status="PUBLISHED")
    assert has_order_flow(TENANT, phone_a)
    found = load_order_flow_for_phone(phone_a)  # as qualify_webhook_worker
    assert found is not None
    assert (found.id, found.tenant_id, found.meta_flow_id) == (
        draft.id,
        TENANT,
        draft.meta_flow_id,
    )
    repo.set_status(tenant_id=TENANT, flow_id=draft.id, status="BLOCKED")
    assert load_order_flow_for_phone(phone_a) is None


def test_order_flow_of_another_tenant_or_waba_is_never_found(seeded) -> None:
    other = repo.save(
        _flow(OTHER_TENANT, seeded["waba_b"], flow_json=_FLOW_JSON, json_version="7.3")
    )
    repo.set_status(tenant_id=OTHER_TENANT, flow_id=other.id, status="PUBLISHED")
    elsewhere = repo.save(
        _flow(TENANT, f"waba-{uuid4()}", flow_json=_FLOW_JSON, json_version="7.3")
    )
    repo.set_status(tenant_id=TENANT, flow_id=elsewhere.id, status="PUBLISHED")
    assert load_order_flow_for_phone(seeded["phone_a"]) is None  # a fresh WABA per test
    assert not has_order_flow(TENANT, seeded["phone_b"])  # RLS: B's number is invisible to A


def test_publishing_a_menu_with_the_order_form_needs_a_published_flow(seeded) -> None:
    from qualify_api.whatsapp.menus import MenuNeedsOrderFlow, PostgresMenuRepository

    definition = {
        "nodes": {"pedido": {"kind": "flow", "body": "Llena tu pedido.", "cta": "Hacer pedido"}},
        "start_node": "pedido",
    }
    menus = PostgresMenuRepository()
    menu = menus.create_menu(
        tenant_id=TENANT, phone_number_row_id=seeded["phone_a"], name=f"m-{uuid4()}"
    )
    version = menus.save_version(tenant_id=TENANT, menu_id=menu.id, definition=definition)
    with pytest.raises(MenuNeedsOrderFlow):
        menus.publish_version(
            tenant_id=TENANT, menu_id=menu.id, version_id=version.id, user_id=None
        )
    assert menus.get_menu(tenant_id=TENANT, menu_id=menu.id).published_version_id is None

    flow = repo.save(_flow(TENANT, seeded["waba_a"], flow_json=_FLOW_JSON, json_version="7.3"))
    repo.set_status(tenant_id=TENANT, flow_id=flow.id, status="PUBLISHED")
    published = menus.publish_version(
        tenant_id=TENANT, menu_id=menu.id, version_id=version.id, user_id=None
    )
    assert published.published_version_id == version.id


def _published(tenant_id: UUID, waba: str, status: str, **overrides) -> FlowRecord:
    flow = repo.save(_flow(tenant_id, waba, flow_json=_FLOW_JSON, json_version="7.3", **overrides))
    if status != "DRAFT":
        repo.set_status(tenant_id=tenant_id, flow_id=flow.id, status=status)
    return flow


def test_listed_order_flows_are_the_numbers_shown_ones_newest_first(seeded) -> None:
    """m-25362556/57: what the editors list — the number's WABA only, sendable or blocked
    (never a DRAFT or DEPRECATED), newest first, so `find_order_flow`'s pick leads."""
    waba = seeded["waba_a"]
    _published(TENANT, waba, "DRAFT")
    _published(TENANT, waba, "DEPRECATED")
    blocked = _published(TENANT, waba, "BLOCKED")
    published = _published(TENANT, waba, "PUBLISHED")
    throttled = _published(TENANT, waba, "THROTTLED")
    listed = list_order_flows(TENANT, seeded["phone_a"])
    assert [f.id for f in listed] == [throttled.id, published.id, blocked.id]
    assert listed[0].flow_json == _FLOW_JSON
    assert load_order_flow_for_phone(seeded["phone_a"]).id == throttled.id  # same rule


def test_listed_order_flows_follow_the_number_not_its_connection(seeded) -> None:
    """Two numbers of one tenant on different WABAs: each lists only its own WABA's forms;
    another tenant's number and forms are invisible (RLS)."""
    with admin_session() as session:
        app = PlatformApp(app_id=f"app-{uuid4()}", secret_ref="ref", api_version="v21.0")
        session.add(app)
        session.flush()
        app_id = app.id
    waba_c = f"waba-{uuid4()}"
    phone_c = _seed_number(TENANT, app_id, seeded["user_a"], waba_c)
    mine = _published(TENANT, seeded["waba_a"], "PUBLISHED")
    other_waba = _published(TENANT, waba_c, "PUBLISHED")
    _published(OTHER_TENANT, seeded["waba_b"], "PUBLISHED")
    assert [f.id for f in list_order_flows(TENANT, seeded["phone_a"])] == [mine.id]
    assert [f.id for f in list_order_flows(TENANT, phone_c)] == [other_waba.id]
    assert list_order_flows(TENANT, seeded["phone_b"]) == []


# --- the order form's columns (0203, m-25379645) --------------------------------------------


def _with_form(tenant_id: UUID, waba: str, phone: UUID, spec_hash: str, **overrides) -> FlowRecord:
    return _flow(
        tenant_id,
        waba,
        phone_number_row_id=phone,
        spec={"spec_version": 1},
        spec_hash=spec_hash,
        spec_version=1,
        **overrides,
    )


def test_the_form_columns_round_trip_and_are_immutable(seeded) -> None:
    first = repo.save(_with_form(TENANT, seeded["waba_a"], seeded["phone_a"], "h1"))
    stored = repo.get(tenant_id=TENANT, flow_id=first.id)
    assert (stored.spec, stored.spec_hash, stored.spec_version) == ({"spec_version": 1}, "h1", 1)
    assert (stored.endpoint_mode, stored.replaced_by_flow_id, stored.replaced_at) == (
        "none",
        None,
        None,
    )
    again = repo.save(replace(first, spec={"spec_version": 2}, spec_hash="h2"))
    assert (again.spec, again.spec_hash) == ({"spec_version": 1}, "h1")


def test_one_live_flow_per_number_and_form(seeded) -> None:
    waba, phone = seeded["waba_a"], seeded["phone_a"]
    first = repo.save(_with_form(TENANT, waba, phone, "h1"))
    with pytest.raises(IntegrityError, match="uq_wa_flow_phone_spec"):
        repo.save(_with_form(TENANT, waba, phone, "h1"))
    repo.save(_with_form(TENANT, waba, phone, "h2"))  # another form
    repo.save(_flow(TENANT, waba, phone_number_row_id=phone))  # Flows without a form repeat
    repo.save(_flow(TENANT, waba, phone_number_row_id=phone))
    with tenant_session(TENANT) as session:
        session.execute(
            text(
                "UPDATE whatsapp_flows SET status = 'DEPRECATED', flow_json = '{}', "
                "json_version = '7.3' WHERE id = :id"
            ),
            {"id": first.id},
        )
    repo.save(_with_form(TENANT, waba, phone, "h1"))


def test_replaced_by_cannot_point_at_another_tenant(seeded) -> None:
    mine = repo.save(_flow(TENANT, seeded["waba_a"]))
    theirs = repo.save(_flow(OTHER_TENANT, seeded["waba_b"]))
    with pytest.raises(IntegrityError, match="fk_wa_flow_replaced_by_tenant"):
        with tenant_session(TENANT) as session:
            session.execute(
                text(
                    "UPDATE whatsapp_flows SET replaced_by_flow_id = :other, "
                    "replaced_at = now() WHERE id = :id"
                ),
                {"other": theirs.id, "id": mine.id},
            )


def test_the_spec_of_a_flow_is_read_only_as_its_tenant(seeded) -> None:
    spec = {"spec_version": 1, "screens": []}
    record = PostgresFlowRepository().save(
        _flow(TENANT, seeded["waba_a"], spec=spec, spec_hash="h" * 64, spec_version=1)
    )

    assert load_flow_spec(TENANT, record.id) == (spec, "h" * 64)
    assert load_flow_spec(OTHER_TENANT, record.id) is None


def test_take_over_marks_the_previous_form_and_lookup_prefers_the_new_one(seeded) -> None:
    waba, phone = seeded["waba_a"], seeded["phone_a"]
    old = repo.save(
        _with_form(TENANT, waba, phone, "old", flow_json=_FLOW_JSON, json_version="7.3")
    )
    new = repo.save(
        _with_form(TENANT, waba, phone, "new", flow_json=_FLOW_JSON, json_version="7.3")
    )
    for flow in (old, new):
        repo.set_status(tenant_id=TENANT, flow_id=flow.id, status="PUBLISHED")
    before = repo.get(tenant_id=TENANT, flow_id=old.id).updated_at
    repo.take_over(tenant_id=TENANT, flow_id=new.id, phone_number_row_id=phone)
    marked = repo.get(tenant_id=TENANT, flow_id=old.id)
    assert (marked.replaced_by_flow_id, marked.updated_at) == (new.id, before)
    assert marked.replaced_at is not None
    repo.set_status(tenant_id=TENANT, flow_id=old.id, status="THROTTLED")  # newest updated_at
    assert load_order_flow_for_phone(phone).id == new.id


def test_order_flow_lock_refuses_a_second_holder(seeded) -> None:
    kwargs = {"tenant_id": TENANT, "phone_number_row_id": seeded["phone_a"]}
    with repo.order_flow_lock(**kwargs):
        with pytest.raises(FlowBusy):
            with repo.order_flow_lock(**kwargs):
                pass
    with repo.order_flow_lock(**kwargs):
        pass


def test_two_numbers_on_one_waba_keep_their_own_form(seeded) -> None:
    waba, phone_a = seeded["waba_a"], seeded["phone_a"]
    with admin_session() as session:
        app = PlatformApp(app_id=f"app-{uuid4()}", secret_ref="ref", api_version="v21.0")
        session.add(app)
        session.flush()
        app_id = app.id
    phone_b = _seed_number(TENANT, app_id, seeded["user_a"], waba)
    unnumbered = _published(TENANT, waba, "PUBLISHED")
    assert load_order_flow_for_phone(phone_b).id == unnumbered.id  # the fallback
    mine = _published(TENANT, waba, "PUBLISHED", phone_number_row_id=phone_a)
    theirs = _published(TENANT, waba, "PUBLISHED", phone_number_row_id=phone_b)
    assert load_order_flow_for_phone(phone_a).id == mine.id
    assert load_order_flow_for_phone(phone_b).id == theirs.id
    assert [f.id for f in list_order_flows(TENANT, phone_a)] == [mine.id, unnumbered.id]


def test_take_over_includes_a_flow_without_spec_and_skips_another_waba(seeded) -> None:
    waba, phone = seeded["waba_a"], seeded["phone_a"]
    legacy = _published(TENANT, waba, "PUBLISHED", phone_number_row_id=phone)
    elsewhere = _published(TENANT, f"waba-{uuid4()}", "PUBLISHED", phone_number_row_id=phone)
    form = {"flow_json": _FLOW_JSON, "json_version": "7.3"}
    new = repo.save(_with_form(TENANT, waba, phone, "h1", **form))
    repo.take_over(tenant_id=TENANT, flow_id=new.id, phone_number_row_id=phone)
    assert repo.get(tenant_id=TENANT, flow_id=legacy.id).replaced_by_flow_id == new.id
    assert repo.get(tenant_id=TENANT, flow_id=elsewhere.id).replaced_at is None
    repo.save(_with_form(TENANT, f"waba-{uuid4()}", phone, "h1"))  # same form, another WABA


def test_deprecating_replaced_forms_never_reaches_another_tenant(seeded) -> None:
    waba, phone = seeded["waba_a"], seeded["phone_a"]
    old, new = (
        repo.save(_with_form(TENANT, waba, phone, h, flow_json=_FLOW_JSON, json_version="7.3"))
        for h in ("old", "new")
    )
    for flow in (old, new):
        repo.set_status(tenant_id=TENANT, flow_id=flow.id, status="PUBLISHED")
    repo.take_over(tenant_id=TENANT, flow_id=new.id, phone_number_row_id=phone)
    called: list[str] = []

    class Meta:
        async def list_flows(self, waba_id: str) -> list[FlowInfo]:
            return [FlowInfo(new.meta_flow_id, "n", "PUBLISHED")]

        async def deprecate_flow(self, flow_id: str) -> None:
            called.append(flow_id)

    class NoRows:
        def list(self, **_: object) -> list[object]:
            return []

        def list_campaigns(self, **_: object) -> list[object]:
            return []

        async def sync_from_meta(self, **_: object) -> None:
            return None

    async def clients(**_: object) -> Meta:
        return Meta()

    def run(tenant_id: UUID) -> list[str]:
        # The same WABA and number for both: only RLS keeps tenant B out.
        service = FlowService(repo, clients, lambda **_: WabaRef(waba, phone), chats=None)
        results = asyncio.run(
            service.deprecate_replaced(
                tenant_id=tenant_id,
                connection_id=uuid4(),
                templates=NoRows(),
                template_sync=NoRows(),
                campaigns=NoRows(),
                now=datetime.now(UTC) + timedelta(days=8),
            )
        )
        return [r.outcome for r in results]

    assert run(OTHER_TENANT) == [] and called == []
    assert run(TENANT) == ["deprecated"] and called == [old.meta_flow_id]
    assert repo.get(tenant_id=TENANT, flow_id=old.id).status == "DEPRECATED"
    assert run(TENANT) == [] and len(called) == 1


def test_recent_sends_reads_every_kind_of_send_of_the_tenant_only(seeded) -> None:
    now = datetime.now(UTC)
    with tenant_session(TENANT) as session:
        connection_id = session.get(WhatsAppPhoneNumber, seeded["phone_a"]).connection_id
        interactive = {"action": {"parameters": {"flow_id": "111"}}}
        rows = [
            ("automation", {"interactive": interactive}, None, "sent", now),
            (
                "campaign_send",
                {"template": {"name": "promo", "language": {"code": "es"}}},
                {"kind": "flow_token", "flow_id": "ours"},
                "pending",
                None,
            ),
            ("reply", {"interactive": interactive}, None, "sent", now - timedelta(days=8)),
        ]
        old = now - timedelta(days=9)
        # Unsent rows count from the last time they were due, not only from creation.
        for flow_id, due in (("timed-out", now), ("long-dead", old)):
            session.add(
                WhatsAppOutboxItem(
                    tenant_id=TENANT,
                    connection_id=connection_id,
                    kind="automation",
                    payload={"interactive": {"action": {"parameters": {"flow_id": flow_id}}}},
                    status="dead",
                    created_at=old,
                    next_attempt_at=due,
                )
            )
        for kind, payload, attachment, status, sent_at in rows:
            session.add(
                WhatsAppOutboxItem(
                    tenant_id=TENANT,
                    connection_id=connection_id,
                    kind=kind,
                    payload=payload,
                    attachment=attachment,
                    status=status,
                    sent_at=sent_at,
                )
            )
    since = now - timedelta(days=7)
    found = repo.recent_sends(tenant_id=TENANT, since=since)
    assert sorted(found, key=str) == sorted(
        [
            RecentSend(meta_flow_id="111"),
            RecentSend(meta_flow_id="timed-out"),
            RecentSend(flow_id="ours", template_name="promo", template_language="es"),
        ],
        key=str,
    )
    assert repo.recent_sends(tenant_id=OTHER_TENANT, since=since) == []
