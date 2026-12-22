"""m-25379652: `whatsapp_flow_keys` (0204) and `FlowKeyService` against Postgres, through the
production doors, with a scripted Meta client: grants, RLS, idempotency, rotation, crash
recovery, the re-upload of a webhook alert, and no private key in the logs."""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Iterator
from dataclasses import dataclass, field
from uuid import UUID, uuid4

import pytest
from cryptography.hazmat.primitives import serialization
from psycopg.errors import ForeignKeyViolation, InsufficientPrivilege, UniqueViolation
from qualify_shared.db.admin import admin_session
from qualify_shared.db.config import admin_dsn, app_dsn, credential_dsn, webhook_worker_dsn
from qualify_shared.db.session import tenant_session
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError, IntegrityError

from qualify_api.connections.credential_reader import erase_expired_flow_keys
from qualify_api.connections.crypto import DevEncryptor
from qualify_api.connections.models import PlatformApp, SocialConnection
from qualify_api.tenancy.models import Tenant, User
from qualify_api.webhooks.repository import STATUS_PROCESSED, ClaimedEvent
from qualify_api.whatsapp.client import BusinessPublicKey, WhatsAppApiError
from qualify_api.whatsapp.flow_alerts import FlowAlerts
from qualify_api.whatsapp.flow_keys import (
    FlowKeyBusy,
    FlowKeyNotFound,
    FlowKeyService,
    FlowKeyStatus,
    private_keys_for_number,
)
from qualify_api.whatsapp.flow_status import PostgresFlowStatusRepository, flow_status_handler
from qualify_api.whatsapp.models import WhatsAppPhoneNumber
from qualify_api.whatsapp.resolve import connections_of_waba, resolve_waba, tenants_of_waba

pytestmark = pytest.mark.db

_INSERT = (
    "INSERT INTO whatsapp_flow_keys (tenant_id, phone_number_row_id, public_key_pem, "
    "ciphertext, key_id) SELECT gen_random_uuid(), gen_random_uuid(), 'p', ''::bytea, 'k' "
    "WHERE false"
)


@pytest.fixture(scope="module")
def engines() -> Iterator[dict[str, Engine]]:
    dsns = {
        "app": app_dsn(),
        "admin": admin_dsn(),
        "worker": webhook_worker_dsn(),
        "credential": credential_dsn(),
        "owner": os.environ["QUALIFY_MIGRATION_DSN"],
    }
    built = {name: create_engine(dsn) for name, dsn in dsns.items()}
    yield built
    for engine in built.values():
        engine.dispose()


@dataclass(frozen=True)
class Number:
    tenant: UUID
    connection: UUID
    phone: UUID
    waba: str


def _seed(*, tenant_id: UUID | None = None, waba: str | None = None) -> Number:
    waba = waba or f"waba-{uuid4()}"
    with admin_session() as session:
        if tenant_id is None:
            tenant_id = uuid4()
            session.add(
                Tenant(
                    id=tenant_id,
                    name="t-flow-keys",
                    country="CO",
                    timezone="America/Bogota",
                    currency="COP",
                )
            )
            session.flush()
        app = PlatformApp(app_id=f"app-{uuid4()}", secret_ref="ref", api_version="v21.0")
        user = User(tenant_id=tenant_id, email=f"{uuid4()}@keys.co", display_name="A")
        session.add_all([app, user])
        session.flush()
        app_id, user_id = app.id, user.id
    with tenant_session(tenant_id) as session:
        connection = SocialConnection(
            tenant_id=tenant_id,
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
            tenant_id=tenant_id,
            connection_id=connection.id,
            waba_id=waba,
            phone_number_id=f"pn-{uuid4()}",
            display_phone_number="+57 300 000 0000",
        )
        session.add(phone)
        session.flush()
        return Number(tenant_id, connection.id, phone.id, waba)


@pytest.fixture
def number() -> Number:
    return _seed()


@dataclass
class Meta:
    """The Graph side: what each connection's number holds, and scripted failures."""

    uploads: list[tuple[UUID, str]] = field(default_factory=list)
    held: dict[UUID, str] = field(default_factory=dict)
    fail_before: set[UUID] = field(default_factory=set)
    fail_after: set[UUID] = field(default_factory=set)  # Meta has it, the answer was lost
    status: str = "VALID"
    gate: asyncio.Event | None = None

    async def __call__(self, *, tenant_id: UUID, connection_id: UUID) -> _Client:
        return _Client(self, connection_id)


@dataclass
class _Client:
    meta: Meta
    connection: UUID

    async def set_business_public_key(self, public_key_pem: str) -> None:
        if self.meta.gate is not None:
            await self.meta.gate.wait()
        self.meta.uploads.append((self.connection, public_key_pem))
        if self.connection in self.meta.fail_before:
            raise WhatsAppApiError("refused", status=500)
        self.meta.held[self.connection] = public_key_pem
        if self.connection in self.meta.fail_after:
            raise WhatsAppApiError("lost answer", is_transport=True)

    async def get_business_public_key(self) -> BusinessPublicKey:
        return BusinessPublicKey(self.meta.held.get(self.connection), self.meta.status)


@pytest.fixture
def meta() -> Meta:
    return Meta()


@pytest.fixture
def service(meta: Meta) -> FlowKeyService:
    return FlowKeyService(meta, DevEncryptor())


def _ids(number: Number) -> dict[str, UUID]:
    return {"tenant_id": number.tenant, "phone_row_id": number.phone}


def _public_pems(number: Number) -> list[str]:
    return [
        key.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode()
        for key in private_keys_for_number(**_ids(number))
    ]


def _rows(engines: dict[str, Engine], number: Number) -> list:
    with engines["owner"].connect() as conn:
        return list(
            conn.execute(
                text(
                    "SELECT * FROM whatsapp_flow_keys WHERE phone_number_row_id = :p "
                    "ORDER BY created_at"
                ),
                {"p": number.phone},
            )
        )


# --- grants and RLS -------------------------------------------------------------------------


def _attempt(engine: Engine, sql: str) -> str:
    with engine.connect() as conn:
        try:
            conn.execute(text(sql))
            return "ok"
        except DBAPIError as exc:
            if isinstance(exc.orig, InsufficientPrivilege):
                return "denied"
            raise


@pytest.mark.parametrize("column", ["ciphertext", "key_id", "*"])
def test_only_the_credential_role_reads_the_secret_columns(engines, column: str) -> None:
    sql = f"SELECT {column} FROM whatsapp_flow_keys LIMIT 1"
    for role in ("app", "admin", "worker"):
        assert _attempt(engines[role], sql) == "denied", role
    if column != "*":
        assert _attempt(engines["credential"], sql) == "ok"


def test_the_application_writes_state_and_never_the_key(engines) -> None:
    app = engines["app"]
    assert _attempt(app, _INSERT) == "ok"
    assert _attempt(app, "SELECT public_key_pem FROM whatsapp_flow_keys LIMIT 1") == "ok"
    update = "UPDATE whatsapp_flow_keys SET {} WHERE false"
    assert _attempt(app, update.format("uploaded_at = now()")) == "ok"
    for column in ("ciphertext = ''::bytea", "key_id = 'x'", "public_key_pem = 'x'"):
        assert _attempt(app, update.format(column)) == "denied", column


def test_only_the_credential_role_deletes_and_the_others_do_not_write(engines) -> None:
    delete = "DELETE FROM whatsapp_flow_keys WHERE false"
    assert _attempt(engines["credential"], delete) == "ok"
    for role in ("app", "admin", "worker"):
        assert _attempt(engines[role], delete) == "denied", role
    for role in ("admin", "worker", "credential"):
        assert _attempt(engines[role], _INSERT) == "denied", role


def test_rls_is_forced(engines) -> None:
    with engines["owner"].connect() as conn:
        flags = conn.execute(
            text(
                "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
                "WHERE relname = 'whatsapp_flow_keys'"
            )
        ).one()
    assert tuple(flags) == (True, True)


async def test_another_tenant_sees_and_changes_nothing(engines, number, service, meta) -> None:
    await service.ensure_key(**_ids(number))
    other = _seed()
    foreign = {"tenant_id": other.tenant, "phone_row_id": number.phone}

    assert private_keys_for_number(**foreign) == []
    for call in (service.ensure_key, service.rotate_key, service.read_signature_status):
        with pytest.raises(FlowKeyNotFound):
            await call(**foreign)
    assert (
        await service.reupload_for_alert(
            tenant_id=other.tenant, waba_id=number.waba, event_id=uuid4()
        )
        == 0
    )
    assert len(meta.uploads) == 1
    with tenant_session(other.tenant) as session:
        assert session.scalar(text("SELECT count(*) FROM whatsapp_flow_keys")) == 0
    with engines["app"].connect() as conn:  # no tenant in context
        assert conn.scalar(text("SELECT count(*) FROM whatsapp_flow_keys")) == 0


def test_a_key_for_another_tenants_number_is_refused(number) -> None:
    other = _seed()
    with pytest.raises(IntegrityError) as raised, tenant_session(other.tenant) as session:
        session.execute(
            text(
                "INSERT INTO whatsapp_flow_keys (tenant_id, phone_number_row_id, "
                "public_key_pem, ciphertext, key_id) VALUES (:t, :p, 'p', ''::bytea, 'k')"
            ),
            {"t": other.tenant, "p": number.phone},
        )
    assert isinstance(raised.value.orig, ForeignKeyViolation)


@pytest.mark.parametrize("uploaded_at", ["NULL", "now()"])
def test_one_pending_and_one_current_key_per_number(number, uploaded_at: str) -> None:
    insert = text(
        "INSERT INTO whatsapp_flow_keys (tenant_id, phone_number_row_id, public_key_pem, "
        f"ciphertext, key_id, uploaded_at) VALUES (:t, :p, 'p', ''::bytea, 'k', {uploaded_at})"
    )
    params = {"t": number.tenant, "p": number.phone}
    with pytest.raises(IntegrityError) as raised, tenant_session(number.tenant) as session:
        session.execute(insert, params)
        session.execute(insert, params)
    assert isinstance(raised.value.orig, UniqueViolation)


# --- ensure ---------------------------------------------------------------------------------


async def test_ensure_twice_makes_one_row_and_one_upload(engines, number, service, meta) -> None:
    first = await service.ensure_key(**_ids(number))
    second = await service.ensure_key(**_ids(number))
    assert first == second and first.uploaded
    assert meta.uploads == [(number.connection, first.public_key_pem)]
    (row,) = _rows(engines, number)
    assert b"PRIVATE KEY" not in bytes(row.ciphertext)
    (private,) = private_keys_for_number(**_ids(number))
    assert private.key_size == 2048
    assert _public_pems(number) == [first.public_key_pem]


async def test_concurrent_calls_upload_once(engines, number, service, meta) -> None:
    meta.gate = asyncio.Event()
    running = asyncio.create_task(service.ensure_key(**_ids(number)))
    while not _rows(engines, number):  # it holds the lock and is about to upload
        await asyncio.sleep(0.02)
    with pytest.raises(FlowKeyBusy):
        await service.ensure_key(**_ids(number))
    meta.gate.set()
    await running
    await service.ensure_key(**_ids(number))
    assert len(meta.uploads) == len(_rows(engines, number)) == 1


@pytest.mark.parametrize("failure", ["fail_before", "fail_after"])
async def test_a_failed_upload_keeps_the_key_and_the_next_call_finishes_it(
    engines, number, service, meta, failure: str
) -> None:
    getattr(meta, failure).add(number.connection)
    with pytest.raises(WhatsAppApiError):
        await service.ensure_key(**_ids(number))
    (pending,) = _rows(engines, number)
    assert pending.uploaded_at is None
    # Meta may already hold it: requests encrypted with it must open.
    assert _public_pems(number) == [pending.public_key_pem]

    getattr(meta, failure).clear()
    key = await service.ensure_key(**_ids(number))
    assert (key.id, key.public_key_pem) == (pending.id, pending.public_key_pem)
    assert len(_rows(engines, number)) == 1


# --- rotate ---------------------------------------------------------------------------------


async def test_rotation_keeps_the_previous_key_for_24_hours(engines, number, service, meta) -> None:
    old = await service.ensure_key(**_ids(number))
    new = await service.rotate_key(**_ids(number))
    assert old.public_key_pem != new.public_key_pem
    assert meta.held[number.connection] == new.public_key_pem
    assert _public_pems(number) == [new.public_key_pem, old.public_key_pem]

    def age(interval: str) -> None:
        with engines["owner"].begin() as conn:
            conn.execute(
                text(
                    "UPDATE whatsapp_flow_keys SET rotated_at = now() - "
                    "CAST(:age AS interval) WHERE id = :id"
                ),
                {"age": interval, "id": old.id},
            )

    age("23 hours 59 minutes")
    await service.ensure_key(**_ids(number))
    assert len(_public_pems(number)) == 2
    age("24 hours 1 minute")
    assert _public_pems(number) == [new.public_key_pem]

    erase_expired_flow_keys(_seed().tenant, number.phone)  # another tenant erases nothing
    assert len(_rows(engines, number)) == 2
    await service.ensure_key(**_ids(number))
    assert [row.id for row in _rows(engines, number)] == [new.id]
    assert len(meta.uploads) == 2


async def test_an_interrupted_rotation_is_finished_not_repeated(
    engines, number, service, meta
) -> None:
    old = await service.ensure_key(**_ids(number))
    meta.fail_after.add(number.connection)
    with pytest.raises(WhatsAppApiError):
        await service.rotate_key(**_ids(number))
    assert _public_pems(number) == [meta.held[number.connection], old.public_key_pem]

    meta.fail_after.clear()
    new = await service.rotate_key(**_ids(number))
    assert new.public_key_pem == meta.held[number.connection]
    rows = _rows(engines, number)
    assert [row.rotated_at is None for row in rows] == [False, True]


# --- signature status -----------------------------------------------------------------------


async def test_signature_status_is_stored_only_for_our_key(engines, number, service, meta) -> None:
    with pytest.raises(FlowKeyNotFound):
        await service.read_signature_status(**_ids(number))
    key = await service.ensure_key(**_ids(number))
    meta.held[number.connection] = key.public_key_pem.strip()
    assert await service.read_signature_status(**_ids(number)) == FlowKeyStatus("VALID", True)
    assert _rows(engines, number)[0].meta_signature_status == "VALID"

    meta.held[number.connection] = "someone else's key"
    assert await service.read_signature_status(**_ids(number)) == FlowKeyStatus("VALID", False)
    assert _rows(engines, number)[0].meta_signature_status is None


# --- the webhook alert ----------------------------------------------------------------------


async def test_an_alert_uploads_the_same_key_again_once_per_event(
    engines, number, service, meta
) -> None:
    key = await service.ensure_key(**_ids(number))
    alert = {"tenant_id": number.tenant, "waba_id": number.waba, "event_id": uuid4()}
    assert await service.reupload_for_alert(**alert) == 1
    assert await service.reupload_for_alert(**alert) == 1  # retried: nothing new goes up
    assert meta.uploads == [(number.connection, key.public_key_pem)] * 2
    assert len(_rows(engines, number)) == 1
    assert await service.reupload_for_alert(**{**alert, "event_id": uuid4()}) == 1


async def test_an_alert_covers_the_wabas_keyed_numbers_and_a_retry_only_the_missing(
    number, service, meta
) -> None:
    second = _seed(tenant_id=number.tenant, waba=number.waba)
    _seed(tenant_id=number.tenant, waba=number.waba)  # no key: not a live Flow number
    await service.ensure_key(**_ids(number))
    await service.ensure_key(**_ids(second))
    meta.uploads.clear()
    meta.fail_before.add(number.connection)
    alert = {"tenant_id": number.tenant, "waba_id": number.waba, "event_id": uuid4()}
    with pytest.raises(WhatsAppApiError):
        await service.reupload_for_alert(**alert)
    assert {connection for connection, _ in meta.uploads} == {number.connection, second.connection}

    meta.fail_before.clear()
    meta.uploads.clear()
    assert await service.reupload_for_alert(**alert) == 2  # one now, one in the first try
    assert [connection for connection, _ in meta.uploads] == [number.connection]


async def test_an_alert_on_a_shared_waba_covers_each_tenant_and_a_retry_only_the_failed(
    engines, number, service, meta
) -> None:
    other = _seed(waba=number.waba)
    ours, theirs = [await service.ensure_key(**_ids(n)) for n in (number, other)]
    meta.uploads.clear()
    # The first tenant in order fails: the other must still get its upload.
    failing, healthy = sorted((number, other), key=lambda n: n.tenant)
    meta.fail_before.add(failing.connection)
    handler = flow_status_handler(
        resolve=resolve_waba,
        repo=PostgresFlowStatusRepository(),
        waba_tenants=tenants_of_waba,
        reupload_keys=service.reupload_for_alert,
        alerts=FlowAlerts(channel=lambda: None),
        read_status=None,  # type: ignore[arg-type]
    )
    assert connections_of_waba(number.tenant, number.waba) == [number.connection]
    event = ClaimedEvent(
        id=uuid4(),
        delivery_id=uuid4(),
        object="whatsapp_business_account",
        entry_id=number.waba,
        field="flows",
        value={"event": "CLIENT_ERROR_RATE", "errors": [{"error_type": "PUBLIC_KEY_MISSING"}]},
        attempts=1,
    )
    with pytest.raises(WhatsAppApiError):
        await handler(event)
    assert [c for c, _ in meta.uploads] == [failing.connection, healthy.connection]

    meta.fail_before.clear()
    meta.uploads.clear()
    assert (await handler(event)).status == STATUS_PROCESSED
    assert [c for c, _ in meta.uploads] == [failing.connection]
    assert meta.held == {  # each number still holds its own tenant's key
        number.connection: ours.public_key_pem,
        other.connection: theirs.public_key_pem,
    }


# --- logs -----------------------------------------------------------------------------------


async def test_the_private_key_never_reaches_the_logs(number, service, meta, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    logging.getLogger("sqlalchemy.engine").setLevel(logging.DEBUG)
    try:
        await service.ensure_key(**_ids(number))
        await service.rotate_key(**_ids(number))
        meta.fail_before.add(number.connection)
        with pytest.raises(WhatsAppApiError):
            await service.reupload_for_alert(
                tenant_id=number.tenant, waba_id=number.waba, event_id=uuid4()
            )
        keys = private_keys_for_number(**_ids(number))
    finally:
        logging.getLogger("sqlalchemy.engine").setLevel(logging.NOTSET)
    logged = caplog.text + repr(keys)
    assert "whatsapp flow key uploaded" in logged
    assert "PRIVATE KEY" not in logged
    for key in keys:
        pem = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ).decode()
        for line in pem.splitlines()[2:-1]:  # past the header shared by every PKCS8 key
            assert line not in logged
        assert str(key.private_numbers().d) not in logged
