"""m-25362558 — a template with a FLOW button: the create body, the per-recipient send
body through the campaign launch (signed `flow_token` bound to tenant + Flow + chat), the
opt-in filter, the owner's confirmation gate and the cost estimate. Fully offline."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from qualify_api.whatsapp import pricing
from qualify_api.whatsapp.campaigns import (
    CampaignService,
    MemoryCampaignRepository,
    TemplateNotSendable,
)
from qualify_api.whatsapp.client import (
    FLOW_TOKEN_PENDING,
    TemplateCreateResult,
    build_template_create_body,
    build_template_flow_button,
    build_text_body,
)
from qualify_api.whatsapp.flow_token import SECRET_ENV, FlowTokenUnavailable, verify_flow_token
from qualify_api.whatsapp.optins import MemoryOptInRepository, OptInService
from qualify_api.whatsapp.outbox import MemoryOutboxRepository, OutboxSender
from qualify_api.whatsapp.templates import (
    FlowButtonNotPublished,
    FlowButtonReplaced,
    MemoryTemplateRepository,
    TemplateRecord,
    TemplateService,
)

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
TENANT = UUID("a0000000-0000-4000-8000-00000025a558")
USER = uuid4()
CONNECTION = uuid4()
WABA = "waba-558"
META_FLOW = "1234567890"
PHONES = ["+573000000001", "+573000000002", "+573000000003"]


def _flow_button(**overrides: Any) -> dict[str, Any]:
    button = {
        "type": "FLOW",
        "text": "Hacer mi pedido",
        "flow_id": META_FLOW,
        "navigate_screen": "PEDIDO",
        "flow_action": "navigate",
    }
    return {**button, **overrides}


def _components(**overrides: Any) -> list[dict[str, Any]]:
    return [
        {"type": "BODY", "text": "Hola {{1}}, ya puedes pedir por aquí."},
        {"type": "BUTTONS", "buttons": [_flow_button(**overrides)]},
    ]


@dataclass(frozen=True)
class _Flow:
    id: UUID
    meta_flow_id: str
    status: str
    replaced_at: datetime | None = None
    endpoint_mode: str = "none"


class FakeFlows:
    def __init__(self, *flows: _Flow) -> None:
        self.flows = list(flows)

    def list(self, *, tenant_id: UUID, waba_id: str | None = None) -> list[_Flow]:
        return self.flows if tenant_id == TENANT and waba_id == WABA else []


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv(SECRET_ENV, "test-only-template-flow-button-key-32ch")
    pricing.clear_rate_overrides()
    yield
    pricing.clear_rate_overrides()


# --- create body ----------------------------------------------------------------------


def test_create_body_accepts_a_flow_button() -> None:
    body = build_template_create_body("pedido_flow", "es", "marketing", _components())
    assert body["components"][1]["buttons"][0] == _flow_button()
    assert body["category"] == "MARKETING"


@pytest.mark.parametrize(
    "overrides",
    [
        {"text": "x" * 26},
        {"text": ""},
        {"flow_id": ""},
        {"flow_id": None},
        {"navigate_screen": ""},
        {"flow_action": "data_exchange"},
        {"flow_action": None},
        {"flow_json": "{}"},
    ],
)
def test_create_body_refuses_a_malformed_flow_button(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        build_template_create_body("pedido_flow", "es", "marketing", _components(**overrides))


def test_flow_button_text_of_25_chars_is_allowed() -> None:
    build_template_create_body("pedido_flow", "es", "utility", _components(text="y" * 25))


class FakeClient:
    def __init__(self) -> None:
        self.created: list[list[dict[str, Any]]] = []

    async def create_template(
        self, waba_id: str, name: str, language: str, category: str, components: list[Any]
    ) -> TemplateCreateResult:
        self.created.append(components)
        return TemplateCreateResult(id="9558", status="PENDING", category=category.lower())


def _template_service(flows: FakeFlows) -> tuple[TemplateService, FakeClient]:
    repo = MemoryTemplateRepository()
    repo.add_number(tenant_id=TENANT, connection_id=CONNECTION, waba_id=WABA, phone_row_id=uuid4())
    client = FakeClient()

    async def factory(*, tenant_id: UUID, connection_id: UUID) -> FakeClient:
        return client

    return TemplateService(repo, factory, flows), client  # type: ignore[arg-type]


async def test_create_needs_a_published_flow_of_the_tenant_before_calling_meta() -> None:
    for flows in (FakeFlows(), FakeFlows(_Flow(uuid4(), META_FLOW, "DRAFT"))):
        service, client = _template_service(flows)
        with pytest.raises(FlowButtonNotPublished):
            await service.create(
                tenant_id=TENANT,
                connection_id=CONNECTION,
                name="pedido_flow",
                language="es",
                category="MARKETING",
                components=_components(),
            )
        assert client.created == []

    service, client = _template_service(FakeFlows(_Flow(uuid4(), META_FLOW, "PUBLISHED")))
    record = await service.create(
        tenant_id=TENANT,
        connection_id=CONNECTION,
        name="pedido_flow",
        language="es",
        category="MARKETING",
        components=_components(),
    )
    assert client.created == [_components()]
    assert record.components == _components()


# --- send body through the campaign ---------------------------------------------------


@pytest.fixture
def world():
    templates = MemoryTemplateRepository()
    templates.add_number(
        tenant_id=TENANT, connection_id=CONNECTION, waba_id=WABA, phone_row_id=uuid4()
    )
    template = templates.insert(
        TemplateRecord(
            id=uuid4(),
            tenant_id=TENANT,
            waba_id=WABA,
            name="pedido_flow",
            language="es",
            category="marketing",
            status="APPROVED",
            components=_components(),
        )
    )
    opt_ins = MemoryOptInRepository()
    optin_service = OptInService(opt_ins, clock=lambda: NOW - timedelta(days=1))
    for phone in PHONES:
        optin_service.record(tenant_id=TENANT, phone=phone, source="menu", consent_text="Sí")
    flow = _Flow(uuid4(), META_FLOW, "PUBLISHED")
    flows = FakeFlows(flow)
    repo = MemoryCampaignRepository()
    service = CampaignService(repo, templates, opt_ins, clock=lambda: NOW, flows=flows)
    campaign = service.create(
        tenant_id=TENANT,
        connection_id=CONNECTION,
        template_id=template.id,
        name="Pedidos navidad",
        created_by_user_id=USER,
        send_components=[{"type": "body", "parameters": [{"type": "text", "text": "Ana"}]}],
    )
    return {
        "service": service,
        "repo": repo,
        "campaign": campaign,
        "flow": flow,
        "flows": flows,
        "templates": templates,
        "opt_ins": optin_service,
    }


def _launch(world):
    return world["service"].launch(tenant_id=TENANT, campaign_id=world["campaign"].id, user_id=USER)


def test_nothing_is_sent_without_the_owners_launch(world) -> None:
    repo, service = world["repo"], world["service"]
    service.estimate(tenant_id=TENANT, campaign_id=world["campaign"].id)
    service.summary(tenant_id=TENANT, campaign_id=world["campaign"].id)
    assert repo.outbox == {}
    assert repo.sends == {}
    assert service.get(tenant_id=TENANT, campaign_id=world["campaign"].id).status == "draft"
    _launch(world)
    assert len(repo.outbox) == len(PHONES)


def test_launch_queues_without_a_chat_and_with_a_placeholder_token(world) -> None:
    repo = world["repo"]
    assert _launch(world).enqueued == len(PHONES)
    for item in repo.outbox.values():
        assert "thread_id" not in item  # the chat is bound by the sender, not here
        assert item["attachment"] == {"kind": "flow_token", "flow_id": str(world["flow"].id)}
        body, button = item["payload"]["template"]["components"]
        assert body["type"] == "body"
        assert button == build_template_flow_button(0, FLOW_TOKEN_PENDING)
    again = _launch(world)  # idempotent relaunch
    assert again.enqueued == 0 and len(repo.outbox) == len(PHONES)


def test_only_live_opt_ins_get_the_flow_template(world) -> None:
    world["opt_ins"].revoke(tenant_id=TENANT, phone=PHONES[0])
    _launch(world)
    recipients = {item["payload"]["to"].lstrip("+") for item in world["repo"].outbox.values()}
    assert recipients == {p.lstrip("+") for p in PHONES[1:]}


@pytest.mark.parametrize(
    "button",
    [
        {"flow_action": "data_exchange"},
        {"flow_action": "NAVIGATE"},
        {"flow_name": "pedido"},
    ],
)
def test_a_synced_template_with_an_unsupported_flow_button_is_not_sendable(
    world, button: dict[str, Any]
) -> None:
    template = world["templates"].get(tenant_id=TENANT, template_id=world["campaign"].template_id)
    world["templates"].rows[template.id] = replace(template, components=_components(**button))
    with pytest.raises(TemplateNotSendable):
        _launch(world)
    assert world["repo"].sends == {}


# --- the sender binds the chat and signs the token ------------------------------------


class FakeSendClient:
    def __init__(self) -> None:
        self.payloads: list[dict[str, Any]] = []

    async def send_payload(self, payload: dict[str, Any]) -> str:
        self.payloads.append(payload)
        return f"wamid.{uuid4().hex}"


def _sender(outbox: MemoryOutboxRepository, client: FakeSendClient, opt_ins) -> OutboxSender:
    async def factory(*, tenant_id: UUID, connection_id: UUID) -> FakeSendClient:
        return client

    return OutboxSender(
        outbox,
        factory,  # type: ignore[arg-type]
        lambda **_: None,
        worker_id="test:558",
        opt_ins=opt_ins,
        clock=lambda: NOW + timedelta(hours=1),
    )


def _queue(outbox: MemoryOutboxRepository, item: dict[str, Any]) -> UUID:
    return outbox.enqueue(
        tenant_id=TENANT,
        connection_id=CONNECTION,
        thread_id=None,
        kind="campaign_send",
        payload=item["payload"],
        created_by_user_id=USER,
        attachment=item["attachment"],
    )


async def test_sender_binds_the_chat_and_signs_a_fresh_token_per_recipient(world) -> None:
    _launch(world)
    outbox = MemoryOutboxRepository(clock=lambda: NOW)
    ids = [_queue(outbox, item) for item in world["repo"].outbox.values()]
    client = FakeSendClient()
    report = await _sender(outbox, client, world["opt_ins"]).run_once(TENANT)
    assert report.sent == len(PHONES)
    tokens = set()
    for payload in client.payloads:
        thread_id = outbox.chats[(TENANT, CONNECTION, payload["to"].lstrip("+"))]
        token = payload["template"]["components"][1]["parameters"][0]["action"]["flow_token"]
        claims = verify_flow_token(token)
        # Exactly what the Flow reply handler (m-25362555) compares.
        assert claims is not None
        assert (claims.tenant_id, claims.flow_id, claims.thread_id) == (
            TENANT,
            world["flow"].id,
            thread_id,
        )
        tokens.add(token)
    assert len(tokens) == len(PHONES)
    # The row now names its chat, so the sent template shows in it.
    assert {outbox.rows[i].thread_id for i in ids} == set(outbox.chats.values())
    assert {m.thread_id for m in outbox.messages} == set(outbox.chats.values())


async def test_a_future_due_campaign_row_never_blocks_its_chat(world) -> None:
    _launch(world)
    outbox = MemoryOutboxRepository(clock=lambda: NOW)
    item = next(iter(world["repo"].outbox.values()))
    campaign_row = _queue(outbox, item)
    outbox.rows[campaign_row].next_attempt_at = NOW + timedelta(days=1)
    chat = outbox.chats.setdefault((TENANT, CONNECTION, item["payload"]["to"].lstrip("+")), uuid4())
    outbox.threads[chat] = NOW  # the customer wrote: window open
    reply = outbox.enqueue(
        tenant_id=TENANT,
        connection_id=CONNECTION,
        thread_id=chat,
        kind="reply",
        payload=build_text_body(item["payload"]["to"], "hola", False),
        created_by_user_id=USER,
    )
    client = FakeSendClient()
    report = await _sender(outbox, client, world["opt_ins"]).run_once(TENANT)
    assert report.sent == 1 and outbox.rows[reply].status == "sent"
    assert outbox.rows[campaign_row].status == "pending"
    assert outbox.rows[campaign_row].thread_id is None


async def test_sender_without_signing_secret_retries_and_sends_nothing(
    world, monkeypatch: pytest.MonkeyPatch
) -> None:
    _launch(world)
    monkeypatch.delenv(SECRET_ENV)
    outbox = MemoryOutboxRepository(clock=lambda: NOW)
    row = _queue(outbox, next(iter(world["repo"].outbox.values())))
    client = FakeSendClient()
    await _sender(outbox, client, world["opt_ins"]).run_once(TENANT)
    assert client.payloads == []
    assert (outbox.rows[row].status, outbox.rows[row].error_code) == (
        "pending",
        "flow_token_unavailable",
    )
    assert outbox.rows[row].thread_id is None and outbox.chats == {}  # no chat held


def test_launch_refuses_an_unpublished_flow_before_any_send(world) -> None:
    world["flows"].flows = [_Flow(world["flow"].id, META_FLOW, "DEPRECATED")]
    with pytest.raises(TemplateNotSendable):
        _launch(world)
    assert world["repo"].sends == {} and world["repo"].outbox == {}


def test_launch_without_signing_secret_refuses_before_any_send(
    world, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(SECRET_ENV)
    with pytest.raises(FlowTokenUnavailable):
        _launch(world)
    assert world["repo"].sends == {} and world["repo"].outbox == {}


def test_flow_template_goes_through_the_category_cost_estimate(world) -> None:
    estimate = world["service"].estimate(tenant_id=TENANT, campaign_id=world["campaign"].id)
    assert estimate.recipients == len(PHONES)
    expected = pricing.estimate_cost(PHONES[0], "marketing")
    assert expected is not None
    (line,) = estimate.costs
    assert (line.currency, line.amount) == (expected.currency, expected.amount * len(PHONES))


# --- the chat list hides a chat with no message ---------------------------------------


def test_chat_list_hides_empty_chats_but_the_thread_lookup_still_finds_them() -> None:
    from qualify_api.whatsapp.chats import MemoryChatRepository  # noqa: PLC0415

    chats = MemoryChatRepository()
    empty = chats.add_thread(tenant_id=TENANT, connection_id=CONNECTION, wa_id="573000000009")
    talked = chats.add_thread(
        tenant_id=TENANT, connection_id=CONNECTION, wa_id="573000000008", last_inbound_at=NOW
    )
    chats.add_message(thread_id=talked, direction="inbound", text_value="hola", posted_at=NOW)

    def listed(**kw: Any) -> list[UUID]:
        args = dict(tenant_id=TENANT, connection_id=None, status=None, limit=50, before=None)
        return [t.id for t in chats.list_threads(**{**args, **kw})]

    assert listed() == [talked]
    assert listed(before=NOW + timedelta(minutes=1)) == [talked]
    assert listed(thread_id=empty) == [empty]


async def test_create_refuses_a_live_form() -> None:
    """The button opens with `navigate`: a live form would have no products."""
    live = _Flow(uuid4(), META_FLOW, "PUBLISHED", endpoint_mode="live")
    service, client = _template_service(FakeFlows(live))
    with pytest.raises(FlowButtonNotPublished):
        await service.create(
            tenant_id=TENANT,
            connection_id=CONNECTION,
            name="pedido_flow",
            language="es",
            category="MARKETING",
            components=_components(),
        )
    assert client.created == []


async def test_create_refuses_a_replaced_flow_before_calling_meta() -> None:
    old = _Flow(uuid4(), META_FLOW, "PUBLISHED", replaced_at=datetime(2026, 12, 1))
    service, client = _template_service(FakeFlows(old))
    with pytest.raises(FlowButtonReplaced):
        await service.create(
            tenant_id=TENANT,
            connection_id=CONNECTION,
            name="pedido_flow",
            language="es",
            category="MARKETING",
            components=_components(),
        )
    assert client.created == []
