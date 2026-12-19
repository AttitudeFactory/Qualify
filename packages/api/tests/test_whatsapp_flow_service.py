"""m-25362554 — `FlowService` offline: the state rules, Meta-first order, the WABA fence and
the send through a real `ChatService` + the memory outbox (and the sender, for the window
at send time). No DB, no network: an in-test repository and a scripted client."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from qualify_api.whatsapp.chats import ChatService, MemoryChatRepository, WindowClosed
from qualify_api.whatsapp.client import FlowCreateResult, WhatsAppApiError
from qualify_api.whatsapp.flow_token import SECRET_ENV, FlowTokenUnavailable, verify_flow_token
from qualify_api.whatsapp.flows import (
    FLOW_PIPELINE_VERSION,
    FlowNotFound,
    FlowNotReady,
    FlowRecord,
    FlowService,
)
from qualify_api.whatsapp.optins import MemoryOptInRepository, OptInService
from qualify_api.whatsapp.outbox import MemoryOutboxRepository, OutboxSender
from qualify_api.whatsapp.templates import NoWhatsAppNumber, WabaRef

NOW = datetime(2026, 12, 19, 15, 0, tzinfo=UTC)
TENANT = UUID("a0000000-0000-4000-8000-000000362554")
CONN = UUID("d0000000-0000-4000-8000-000000362554")
OTHER_CONN = UUID("d1000000-0000-4000-8000-000000362554")
USER = UUID("e0000000-0000-4000-8000-000000362554")
WA_ID = "573001112233"
WABA = "2338576026889338"
OTHER_WABA = "9999999999999999"
PHONE_ROW = UUID("f0000000-0000-4000-8000-000000362554")
META_FLOW = "1288360282569581"
JSON_OK = {"version": "7.0", "screens": []}
ERROR = {"error": "INVALID_PROPERTY_VALUE", "message": "Invalid value found for property 'type'."}


@pytest.fixture(autouse=True)
def secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SECRET_ENV, "test-only-flow-service-signing-key-32-chars")


class FakeFlowRepo:
    """Upserts by `meta_flow_id`, keeps the first id and status (as Postgres)."""

    def __init__(self) -> None:
        self.rows: dict[str, FlowRecord] = {}

    def get(self, *, tenant_id: UUID, flow_id: UUID) -> FlowRecord | None:
        return next(
            (r for r in self.rows.values() if r.id == flow_id and r.tenant_id == tenant_id), None
        )

    def save(self, record: FlowRecord) -> FlowRecord:
        stored = self.rows.get(record.meta_flow_id)
        if stored is not None:
            record = replace(record, id=stored.id, status=stored.status)
        self.rows[record.meta_flow_id] = record
        return record

    def set_status(self, *, tenant_id: UUID, flow_id: UUID, status: str) -> bool:
        record = self.get(tenant_id=tenant_id, flow_id=flow_id)
        if record is None:
            return False
        self.rows[record.meta_flow_id] = replace(record, status=status)
        return True


class FakeClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self.upload_errors: list[dict[str, Any]] = []
        self.create_errors: list[dict[str, Any]] = []
        self.fail: WhatsAppApiError | None = None
        self.payloads: list[dict[str, Any]] = []

    def _go(self, name: str, *args: Any) -> None:
        self.calls.append((name, args))
        if self.fail is not None:
            raise self.fail

    async def create_flow(self, waba_id: str, name: str, category: str) -> FlowCreateResult:
        self._go("create_flow", waba_id, name, category)
        return FlowCreateResult(id=META_FLOW, validation_errors=self.create_errors)

    async def upload_flow_json(self, flow_id: str, flow_json: dict[str, Any]) -> list[Any]:
        self._go("upload_flow_json", flow_id)
        return self.upload_errors

    async def publish_flow(self, flow_id: str) -> None:
        self._go("publish_flow", flow_id)

    async def deprecate_flow(self, flow_id: str) -> None:
        self._go("deprecate_flow", flow_id)

    async def send_payload(self, payload: dict[str, Any]) -> str:
        self.payloads.append(payload)
        return "wamid.flow"


class World:
    def __init__(self) -> None:
        self.repo = FakeFlowRepo()
        self.client = FakeClient()
        self.chat_repo = MemoryChatRepository()
        self.outbox = MemoryOutboxRepository(clock=lambda: NOW)
        self.chats = ChatService(self.chat_repo, self.outbox, clock=lambda: NOW)
        self.wabas = {(TENANT, CONN): WabaRef(WABA, PHONE_ROW)}
        self.service = FlowService(self.repo, self._clients, self._waba, self.chats)

    async def _clients(self, *, tenant_id: UUID, connection_id: UUID) -> FakeClient:
        return self.client

    def _waba(self, *, tenant_id: UUID, connection_id: UUID) -> WabaRef | None:
        return self.wabas.get((tenant_id, connection_id))

    def flow(self, **overrides: Any) -> FlowRecord:
        record = FlowRecord(
            id=uuid4(),
            tenant_id=TENANT,
            waba_id=WABA,
            meta_flow_id=META_FLOW,
            name="Cotizador",
            category="LEAD_GENERATION",
            pipeline_version=FLOW_PIPELINE_VERSION,
            phone_number_row_id=PHONE_ROW,
        )
        return self.repo.save(replace(record, **overrides))

    def published(self, **overrides: Any) -> FlowRecord:
        return self.flow(status="PUBLISHED", flow_json=JSON_OK, json_version="7.0", **overrides)

    def thread(self, *, connection_id: UUID = CONN, inbound_ago: timedelta | None = None) -> UUID:
        ago = inbound_ago if inbound_ago is not None else timedelta(hours=1)
        thread_id = self.chat_repo.add_thread(
            tenant_id=TENANT, connection_id=connection_id, wa_id=WA_ID
        )
        self.chat_repo.add_message(
            thread_id=thread_id, direction="inbound", text_value="hola", posted_at=NOW - ago
        )
        self.outbox.threads[thread_id] = NOW - ago
        return thread_id

    def send(self, thread_id: UUID, flow: FlowRecord, **kwargs: Any) -> UUID:
        args: dict[str, Any] = {"body": "Pide tu cotización", "flow_cta": "Cotizar"}
        args.update(kwargs)
        return self.service.send(
            tenant_id=TENANT, thread_id=thread_id, user_id=USER, flow_id=flow.id, **args
        )


@pytest.fixture
def world() -> World:
    return World()


def _scope(flow: FlowRecord) -> dict[str, UUID]:
    return {"tenant_id": TENANT, "connection_id": CONN, "flow_id": flow.id}


# --- create ---------------------------------------------------------------------------------


async def test_create_calls_meta_then_saves_a_draft_with_everything_meta_answered(
    world: World,
) -> None:
    world.client.create_errors = [ERROR]
    record = await world.service.create(
        tenant_id=TENANT,
        connection_id=CONN,
        name="Cotizador",
        category="LEAD_GENERATION",
        user_id=USER,
    )
    assert world.client.calls == [("create_flow", (WABA, "Cotizador", "LEAD_GENERATION"))]
    assert (record.status, record.meta_flow_id, record.waba_id) == ("DRAFT", META_FLOW, WABA)
    assert record.phone_number_row_id == PHONE_ROW and record.created_by_user_id == USER
    assert record.pipeline_version == FLOW_PIPELINE_VERSION == "wa-flow-1"
    assert record.validation_errors == [ERROR]
    assert record.flow_json is None and world.repo.rows[META_FLOW] == record


async def test_a_meta_failure_on_create_saves_nothing(world: World) -> None:
    world.client.fail = WhatsAppApiError("boom", status=400, code=100)
    with pytest.raises(WhatsAppApiError):
        await world.service.create(
            tenant_id=TENANT, connection_id=CONN, name="Cotizador", category="OTHER", user_id=USER
        )
    assert world.repo.rows == {}


async def test_create_without_a_number_asks_nothing_of_meta(world: World) -> None:
    with pytest.raises(NoWhatsAppNumber):
        await world.service.create(
            tenant_id=TENANT, connection_id=OTHER_CONN, name="x", category="OTHER", user_id=USER
        )
    assert world.client.calls == [] and world.repo.rows == {}


# --- upload_json ----------------------------------------------------------------------------


async def test_upload_saves_the_json_its_version_and_no_errors(world: World) -> None:
    flow = world.flow()
    saved = await world.service.upload_json(**_scope(flow), flow_json=JSON_OK)
    assert world.client.calls == [("upload_flow_json", (META_FLOW,))]
    assert (saved.flow_json, saved.json_version, saved.validation_errors) == (JSON_OK, "7.0", [])
    assert saved.id == flow.id and saved.status == "DRAFT"


async def test_upload_saves_meta_validation_errors_so_the_person_sees_them(world: World) -> None:
    flow = world.flow()
    world.client.upload_errors = [ERROR]
    saved = await world.service.upload_json(**_scope(flow), flow_json=JSON_OK)
    assert saved.validation_errors == [ERROR] and saved.flow_json == JSON_OK


async def test_a_later_clean_upload_clears_the_errors(world: World) -> None:
    flow = world.flow(flow_json=JSON_OK, json_version="7.0", validation_errors=[ERROR])
    saved = await world.service.upload_json(**_scope(flow), flow_json={**JSON_OK, "version": "7.1"})
    assert saved.validation_errors == [] and saved.json_version == "7.1"


@pytest.mark.parametrize("status", ["PUBLISHED", "DEPRECATED", "THROTTLED", "BLOCKED"])
async def test_only_a_draft_takes_a_json(world: World, status: str) -> None:
    flow = world.flow(status=status, flow_json=JSON_OK, json_version="7.0")
    with pytest.raises(FlowNotReady) as refused:
        await world.service.upload_json(**_scope(flow), flow_json=JSON_OK)
    assert refused.value.reason == "not_draft" and world.client.calls == []


@pytest.mark.parametrize("bad", [{}, {"version": ""}, {"version": 7}, {"screens": []}])
async def test_a_json_without_a_string_version_is_refused_before_meta(
    world: World, bad: dict[str, Any]
) -> None:
    flow = world.flow()
    with pytest.raises(ValueError, match="version"):
        await world.service.upload_json(**_scope(flow), flow_json=bad)
    assert world.client.calls == []


async def test_a_meta_failure_on_upload_keeps_the_stored_flow(world: World) -> None:
    flow = world.flow()
    world.client.fail = WhatsAppApiError("boom", status=500)
    with pytest.raises(WhatsAppApiError):
        await world.service.upload_json(**_scope(flow), flow_json=JSON_OK)
    assert world.repo.rows[META_FLOW] == flow


# --- publish --------------------------------------------------------------------------------


async def test_publish_goes_to_meta_and_marks_the_flow_published(world: World) -> None:
    flow = world.flow(flow_json=JSON_OK, json_version="7.0")
    published = await world.service.publish(**_scope(flow))
    assert world.client.calls == [("publish_flow", (META_FLOW,))]
    assert published.status == "PUBLISHED" and world.repo.rows[META_FLOW].status == "PUBLISHED"


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({}, "no_json"),
        (
            {"flow_json": JSON_OK, "json_version": "7.0", "validation_errors": [ERROR]},
            "validation_errors",
        ),
        ({"status": "PUBLISHED", "flow_json": JSON_OK, "json_version": "7.0"}, "not_draft"),
        ({"status": "DEPRECATED", "flow_json": JSON_OK, "json_version": "7.0"}, "not_draft"),
    ],
)
async def test_publish_refuses_before_calling_meta(
    world: World, overrides: dict[str, Any], reason: str
) -> None:
    flow = world.flow(**overrides)
    with pytest.raises(FlowNotReady) as refused:
        await world.service.publish(**_scope(flow))
    assert refused.value.reason == reason and world.client.calls == []


async def test_a_meta_refusal_on_publish_leaves_the_draft(world: World) -> None:
    flow = world.flow(flow_json=JSON_OK, json_version="7.0")
    world.client.fail = WhatsAppApiError("refused", status=400, code=139002)
    with pytest.raises(WhatsAppApiError) as raised:
        await world.service.publish(**_scope(flow))
    assert raised.value.code == 139002 and world.repo.rows[META_FLOW].status == "DRAFT"


# --- deprecate ------------------------------------------------------------------------------


async def test_deprecate_a_published_flow(world: World) -> None:
    flow = world.published()
    done = await world.service.deprecate(**_scope(flow))
    assert world.client.calls == [("deprecate_flow", (META_FLOW,))]
    assert done.status == "DEPRECATED"


@pytest.mark.parametrize("status", ["DRAFT", "DEPRECATED", "THROTTLED", "BLOCKED"])
async def test_only_a_published_flow_is_deprecated(world: World, status: str) -> None:
    flow = world.flow(status=status, flow_json=JSON_OK, json_version="7.0")
    with pytest.raises(FlowNotReady) as refused:
        await world.service.deprecate(**_scope(flow))
    assert refused.value.reason == "not_published" and world.client.calls == []


# --- the WABA fence -------------------------------------------------------------------------


async def test_a_flow_of_another_waba_is_not_found_by_every_action(world: World) -> None:
    flow = world.flow(waba_id=OTHER_WABA, flow_json=JSON_OK, json_version="7.0")
    scope = _scope(flow)
    for call in (
        world.service.upload_json(**scope, flow_json=JSON_OK),
        world.service.publish(**scope),
        world.service.deprecate(**scope),
    ):
        with pytest.raises(FlowNotFound):
            await call
    assert world.client.calls == []


async def test_an_unknown_flow_is_not_found(world: World) -> None:
    with pytest.raises(FlowNotFound):
        await world.service.publish(tenant_id=TENANT, connection_id=CONN, flow_id=uuid4())


# --- send -----------------------------------------------------------------------------------


def test_send_queues_the_flow_message_with_a_token_that_verifies(world: World) -> None:
    flow = world.published()
    thread_id = world.thread()
    outbox_id = world.send(thread_id, flow, header="Hola", footer="Gracias")
    row = world.outbox.rows[outbox_id]
    assert row.kind == "reply" and row.thread_id == thread_id and row.created_by_user_id == USER
    payload = row.payload
    assert payload["to"] == WA_ID and payload["type"] == "interactive"
    interactive = payload["interactive"]
    assert interactive["type"] == "flow" and interactive["body"] == {"text": "Pide tu cotización"}
    assert interactive["header"]["text"] == "Hola" and interactive["footer"]["text"] == "Gracias"
    params = interactive["action"]["parameters"]
    assert (params["flow_id"], params["mode"], params["flow_cta"]) == (
        META_FLOW,
        "published",
        "Cotizar",
    )
    claims = verify_flow_token(params["flow_token"])
    assert claims is not None
    assert (claims.tenant_id, claims.flow_id, claims.thread_id) == (TENANT, flow.id, thread_id)
    assert row.preview_text is None and row.attachment is None


def test_send_without_the_signing_secret_queues_nothing(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(SECRET_ENV)
    with pytest.raises(FlowTokenUnavailable):
        world.send(world.thread(), world.published())
    assert world.outbox.rows == {}


def test_a_flow_of_another_tenant_is_not_found(world: World) -> None:
    foreign = world.published(tenant_id=UUID("a0000000-0000-4000-8000-000000362555"))
    with pytest.raises(FlowNotFound):
        world.send(world.thread(), foreign)
    assert world.outbox.rows == {}


def test_send_with_the_window_closed_queues_nothing(world: World) -> None:
    flow = world.published()
    thread_id = world.thread(inbound_ago=timedelta(hours=25))
    with pytest.raises(WindowClosed):
        world.send(thread_id, flow)
    assert world.outbox.rows == {}


def test_a_published_flow_is_never_sent_as_a_draft_and_the_reverse(world: World) -> None:
    published = world.published()
    thread_id = world.thread()
    with pytest.raises(FlowNotReady) as refused:
        world.send(thread_id, published, draft=True)
    assert refused.value.reason == "not_sendable"
    draft = world.flow(meta_flow_id="111", flow_json=JSON_OK, json_version="7.0")
    with pytest.raises(FlowNotReady) as refused:
        world.send(thread_id, draft)
    assert refused.value.reason == "not_sendable" and world.outbox.rows == {}


def test_a_draft_with_its_json_is_sent_only_when_asked_in_draft_mode(world: World) -> None:
    draft = world.flow(flow_json=JSON_OK, json_version="7.0")
    outbox_id = world.send(world.thread(), draft, draft=True)
    params = world.outbox.rows[outbox_id].payload["interactive"]["action"]["parameters"]
    assert params["mode"] == "draft"


@pytest.mark.parametrize(
    "overrides",
    [{}, {"flow_json": JSON_OK, "json_version": "7.0", "validation_errors": [ERROR]}],
)
def test_a_draft_without_json_or_with_errors_is_not_sendable(
    world: World, overrides: dict[str, Any]
) -> None:
    draft = world.flow(**overrides)
    with pytest.raises(FlowNotReady):
        world.send(world.thread(), draft, draft=True)
    assert world.outbox.rows == {}


@pytest.mark.parametrize(
    ("status", "ok"), [("THROTTLED", True), ("DEPRECATED", False), ("BLOCKED", False)]
)
def test_throttled_still_sends_but_deprecated_and_blocked_do_not(
    world: World, status: str, ok: bool
) -> None:
    flow = world.flow(status=status, flow_json=JSON_OK, json_version="7.0")
    thread_id = world.thread()
    if ok:
        world.send(thread_id, flow)
        assert len(world.outbox.rows) == 1
    else:
        with pytest.raises(FlowNotReady):
            world.send(thread_id, flow)
        assert world.outbox.rows == {}


def test_a_flow_of_another_waba_than_the_threads_is_not_found(world: World) -> None:
    flow = world.published(waba_id=OTHER_WABA)
    with pytest.raises(FlowNotFound):
        world.send(world.thread(), flow)
    assert world.outbox.rows == {}


def test_the_same_request_key_queues_one_row(world: World) -> None:
    flow = world.published()
    thread_id = world.thread()
    first = world.send(thread_id, flow, request_key="tap-1")
    second = world.send(thread_id, flow, request_key="tap-1")
    assert first == second and len(world.outbox.rows) == 1


def test_an_invalid_cta_is_refused_and_nothing_is_queued(world: World) -> None:
    flow = world.published()
    with pytest.raises(ValueError, match="emoji"):
        world.send(world.thread(), flow, flow_cta="Cotizar 😀")
    assert world.outbox.rows == {}


# --- the sender -----------------------------------------------------------------------------


def _sender(world: World, now: datetime) -> OutboxSender:
    async def factory(**_: Any) -> FakeClient:
        return world.client

    return OutboxSender(
        world.outbox,
        factory,
        lambda **_: None,
        worker_id="t",
        opt_ins=OptInService(MemoryOptInRepository(), clock=lambda: NOW),
        clock=lambda: now,
    )


async def test_the_sender_posts_the_queued_flow_body_verbatim(world: World) -> None:
    flow = world.published()
    outbox_id = world.send(world.thread(), flow)
    queued = world.outbox.rows[outbox_id].payload
    assert (await _sender(world, NOW).run_once(TENANT)).sent == 1
    assert world.client.payloads == [queued]


async def test_a_window_that_closed_while_queued_is_refused_at_send_time(world: World) -> None:
    flow = world.published()
    outbox_id = world.send(world.thread(inbound_ago=timedelta(hours=23)), flow)
    report = await _sender(world, NOW + timedelta(hours=2)).run_once(TENANT)
    assert report.failed == 1 and report.sent == 0
    assert world.client.payloads == []
    assert world.outbox.rows[outbox_id].error_code == "window_closed"
