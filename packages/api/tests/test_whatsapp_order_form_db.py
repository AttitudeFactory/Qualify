"""m-25379649: the order-form editor's API against a real Postgres, with a fake Meta and the
real webhook handler (`qualify_webhook_worker`) for «Probar en mi teléfono»."""

from __future__ import annotations

import asyncio
import copy
import dataclasses
import json
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlparse
from uuid import UUID, uuid4

import pytest
from packages.api.tests.test_whatsapp_menu_atomic_db import (
    OTHER_TENANT,
    TENANT,
    _event,
    _handler,
    _seed,
    _wa_id,
)
from psycopg.errors import InsufficientPrivilege
from qualify_shared.db.session import tenant_session
from qualify_shared.db.webhook import webhook_worker_session
from sqlalchemy import select, text, update
from sqlalchemy.exc import DBAPIError

from qualify_api.auth import NotAMember
from qualify_api.connections.credential_reader import CredentialNotFound
from qualify_api.inbox.models import Message, Thread
from qualify_api.tenancy.acting import acting_login
from qualify_api.whatsapp.client import FlowCreateResult, FlowInfo, WhatsAppApiError
from qualify_api.whatsapp.flow_builder import build_spec
from qualify_api.whatsapp.flow_errors import DISCONNECTED_MESSAGE, FlowProblem
from qualify_api.whatsapp.flow_status import PostgresFlowStatusRepository
from qualify_api.whatsapp.flow_token import SECRET_ENV, verify_flow_token
from qualify_api.whatsapp.flow_trial import TEST_EXPIRED, TEST_RECEIVED
from qualify_api.whatsapp.flows import (
    FlowService,
    PostgresFlowRepository,
    RecentSend,
    WabaRef,
    list_order_flows,
    load_order_flow_for_phone,
)
from qualify_api.whatsapp.menus import PostgresMenuRepository
from qualify_api.whatsapp.models import (
    WhatsAppFlow,
    WhatsAppFlowTest,
    WhatsAppOutboxItem,
    WhatsAppPhoneNumber,
    WhatsAppThreadState,
)
from qualify_api.whatsapp.order_form import DraftConflict, OrderFormService
from qualify_api.whatsapp.repository import PostgresWhatsAppInboxRepository
from qualify_api.whatsapp.templates import NoWhatsAppNumber

pytestmark = pytest.mark.db


class Meta:
    def __init__(self) -> None:
        self.flows: list[FlowInfo] = []
        self.calls: list[str] = []
        self.upload_errors: list[dict[str, Any]] = []
        self.fail: WhatsAppApiError | None = None
        self.publish_fail: WhatsAppApiError | None = None

    async def list_flows(self, waba_id: str) -> list[FlowInfo]:
        return list(self.flows)

    async def create_flow(
        self, waba_id: str, name: str, category: str, *, endpoint_uri: str | None = None
    ) -> FlowCreateResult:
        if self.fail:
            raise self.fail
        self.calls.append("create")
        self.flows.append(FlowInfo(f"meta-{uuid4()}", name, "DRAFT"))
        return FlowCreateResult(self.flows[-1].id)

    async def upload_flow_json(self, flow_id: str, flow_json: dict) -> list[dict[str, Any]]:
        self.calls.append("upload")
        return list(self.upload_errors)

    async def publish_flow(self, flow_id: str) -> None:
        await asyncio.sleep(0.2)  # long enough for a second click
        self.calls.append("publish")
        if self.publish_fail:
            raise self.publish_fail

    async def deprecate_flow(self, flow_id: str) -> None:
        self.calls.append(f"deprecate {flow_id}")


class World:
    def __init__(self, tenant_id: UUID = TENANT) -> None:
        self.business = _seed(tenant_id)
        self.tenant = tenant_id
        waba = f"waba-{uuid4()}"
        with tenant_session(tenant_id) as session:
            phone = session.scalars(
                select(WhatsAppPhoneNumber).where(
                    WhatsAppPhoneNumber.connection_id == self.business["connection"]
                )
            ).one()
            phone.waba_id = waba  # the seed's WABA is shared by every number
            self.phone = phone.id
        self.meta = Meta()
        self.now = datetime.now(UTC)

        @asynccontextmanager
        async def opener(tenant_id: UUID, connection_id: UUID) -> AsyncIterator[Any]:
            yield self.meta

        self.service = OrderFormService(opener, clock=lambda: self.now)

    def load(self) -> Any:
        return self.service.load(self.tenant, self.phone)

    def save(self, draft: dict, revision: int) -> Any:
        return self.service.save(self.tenant, self.phone, draft, revision=revision, user_id=None)

    def start(self, revision: int = 0) -> Any:
        return self.service.start_test(self.tenant, self.phone, revision=revision, user_id=None)

    def resend(self, revision: int = 0) -> Any:
        return self.service.resend_test(self.tenant, self.phone, revision=revision, user_id=None)

    def publish(self, revision: int = 0) -> Any:
        return self.service.publish(self.tenant, self.phone, revision=revision, user_id=None)

    def status(self) -> Any:
        return self.service.test_status(self.tenant, self.phone)

    def receive(self, wa_id: str, body: str) -> None:
        self.deliver(_event(self.business, wa_id, body))

    def deliver(self, event: Any) -> None:
        handle = _handler(PostgresWhatsAppInboxRepository(), lambda phone_row_id: None)
        assert asyncio.run(handle(event)).status == "processed"

    def outbox(self, wa_id: str) -> list[WhatsAppOutboxItem]:
        with tenant_session(self.tenant) as session:
            rows = session.scalars(
                select(WhatsAppOutboxItem)
                .join(Thread, Thread.id == WhatsAppOutboxItem.thread_id)
                .where(
                    Thread.connection_id == self.business["connection"],
                    Thread.external_thread_id == wa_id,
                )
                .order_by(WhatsAppOutboxItem.created_at, WhatsAppOutboxItem.seq)
            ).all()
            session.expunge_all()
            return list(rows)

    def settle(self, status: str) -> None:
        with tenant_session(self.tenant) as session:
            session.execute(
                update(WhatsAppOutboxItem)
                .where(WhatsAppOutboxItem.connection_id == self.business["connection"])
                .values(status=status)
            )


@pytest.fixture(autouse=True)
def _secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SECRET_ENV, "x" * 48)


@pytest.fixture
def world() -> World:
    return World()


def _message_of(link: str) -> str:
    return parse_qs(urlparse(link).query)["text"][0]


def _flow_params(row: WhatsAppOutboxItem) -> dict[str, Any]:
    return row.payload["interactive"]["action"]["parameters"]


def _titled(draft: dict, title: str) -> dict:
    changed = copy.deepcopy(draft)
    changed["screens"][0]["title"] = title
    return changed


# --- draft ----------------------------------------------------------------------------------


def test_starts_with_the_standard_form_and_saves_without_touching_meta(world: World) -> None:
    form = world.load()
    fields = form.draft["screens"][0]["fields"]
    assert [f["kind"] for f in fields] == ["product", "quantity", "delivery", "address", "text"]
    assert (form.revision, form.published_status, form.same_as_published) == (0, None, False)

    unfinished = {"screens": [{"title": "", "fields": []}]}
    assert world.save(unfinished, 0).revision == 1
    again = world.load()
    assert (again.draft, again.revision) == (unfinished, 1)
    assert world.meta.calls == []


def test_two_tabs_never_overwrite_each_other(world: World) -> None:
    start = world.load().draft
    world.save(_titled(start, "Uno"), 0)
    with pytest.raises(DraftConflict) as conflict:
        world.save(_titled(start, "Dos"), 0)
    assert conflict.value.current.draft["screens"][0]["title"] == "Uno"
    # The same content again (a lost answer, retried) is not a conflict.
    assert world.save(_titled(start, "Uno"), 0).revision == 1

    def save(title: str) -> Any:
        try:
            return world.save(_titled(start, title), 1)
        except DraftConflict as exc:
            return exc

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(save, ["Tres", "Cuatro"]))
    assert sum(isinstance(r, DraftConflict) for r in results) == 1
    assert world.load().revision == 2
    with pytest.raises(DraftConflict):  # nor publishes what this tab has not seen
        world.publish(1)
    assert world.meta.calls == []


def _nested(levels: int) -> dict[str, Any]:
    draft: dict[str, Any] = {}
    for _ in range(levels):
        draft = {"a": draft}
    return draft


@pytest.mark.parametrize(
    "bad",
    [
        [],
        {"a": "\x00"},
        {"a": "\ud800"},
        {"a": "x" * 200_001},
        _nested(30),
        _nested(50_000),
        {"a": {1, 2}},
    ],
    ids=["list", "nul", "surrogate", "size", "deep", "very-deep", "not-json"],
)
def test_a_draft_that_cannot_be_stored_is_refused(world: World, bad: Any) -> None:
    with pytest.raises(ValueError):
        world.save(bad, 0)


def test_another_business_sees_edits_tries_and_publishes_nothing(world: World) -> None:
    other = World(OTHER_TENANT)
    world.save(world.load().draft, 0)
    world.start(1)
    for call in (
        lambda: other.service.load(OTHER_TENANT, world.phone),
        lambda: other.service.save(OTHER_TENANT, world.phone, {}, revision=1, user_id=None),
        lambda: other.service.start_test(OTHER_TENANT, world.phone, revision=1, user_id=None),
        lambda: other.service.publish(OTHER_TENANT, world.phone, revision=1, user_id=None),
    ):
        with pytest.raises(NoWhatsAppNumber):
            call()
    assert other.service.test_status(OTHER_TENANT, world.phone).state == "none"
    assert other.meta.calls == []
    with tenant_session(OTHER_TENANT) as session:
        for table in ("whatsapp_flow_drafts", "whatsapp_flow_tests"):
            found = session.scalar(
                text(f"SELECT count(*) FROM {table} WHERE phone_number_row_id = :p"),
                {"p": world.phone},
            )
            assert found == 0


def test_a_login_removed_from_the_business_can_do_nothing(world: World) -> None:
    with acting_login(uuid4()):
        for call in (lambda: world.save({}, 0), world.start, world.publish):
            with pytest.raises(NotAMember):
                call()
    assert world.load().revision == 0 and world.meta.calls == []


def test_the_worker_never_reads_a_draft_and_only_spends_a_test() -> None:
    for sql, allowed in (
        ("SELECT 1 FROM whatsapp_flow_drafts", False),
        ("SELECT code FROM whatsapp_flow_tests WHERE false", True),
        ("UPDATE whatsapp_flow_tests SET code = 'x' WHERE false", False),
        ("DELETE FROM whatsapp_flow_tests WHERE false", False),
    ):
        if allowed:
            with webhook_worker_session() as session:
                session.execute(text(sql))
            continue
        with pytest.raises(DBAPIError) as refused, webhook_worker_session() as session:
            session.execute(text(sql))
        assert isinstance(refused.value.orig, InsufficientPrivilege)


# --- try it on my phone -----------------------------------------------------------------------


def _bodies(rows: list[WhatsAppOutboxItem]) -> list[str]:
    return [row.payload["text"]["body"] for row in rows]


def test_the_test_answers_only_the_chat_that_sent_the_code(world: World) -> None:
    result = world.start()
    assert result.status == "ready" and result.link.startswith("https://wa.me/15556336018?")
    assert world.status().state == "waiting"
    assert world.start().link == result.link  # a second click: same code, same Flow
    assert world.meta.calls == ["create", "upload"]

    owner, customer = _wa_id(), _wa_id()
    world.receive(customer, "Quiero probar mi formulario de pedido")
    assert world.outbox(customer) == []
    world.receive(customer, "Quiero probar mi formulario de pedido (AAAAAAAAAA)")
    assert _bodies(world.outbox(customer)) == [TEST_EXPIRED]
    # Another business's number does not honour the code.
    other = World(OTHER_TENANT)
    other.receive(customer, _message_of(result.link))
    assert _bodies(other.outbox(customer)) == [TEST_EXPIRED]
    assert world.status().state == "waiting"

    event = _event(world.business, owner, _message_of(result.link))
    world.deliver(event)
    world.deliver(event)  # a replay sends nothing twice
    (row,) = world.outbox(owner)
    params = _flow_params(row)
    assert (params["mode"], params["flow_id"]) == ("draft", world.meta.flows[0].id)
    assert row.payload["to"] == owner and row.kind == "automation"
    assert verify_flow_token(params["flow_token"]).test is True
    assert world.status().state == "sending"
    world.settle("sent")
    assert world.status().state == "sent" and not world.status().outdated

    world.receive(customer, _message_of(result.link))  # the code is spent
    # One per rejected code, never the form.
    assert _bodies(world.outbox(customer)) == [TEST_EXPIRED, TEST_EXPIRED]
    assert world.status().state == "sent"
    # The menu's lookup never finds a DRAFT form.
    assert load_order_flow_for_phone(world.phone) is None
    assert list_order_flows(world.tenant, world.phone) == []


def test_an_expired_code_says_so_once(world: World) -> None:
    link = world.start().link
    with tenant_session(world.tenant) as session:
        session.execute(
            update(WhatsAppFlowTest)
            .where(WhatsAppFlowTest.phone_number_row_id == world.phone)
            .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
    owner = _wa_id()
    event = _event(world.business, owner, _message_of(link))
    world.deliver(event)
    world.deliver(event)
    assert _bodies(world.outbox(owner)) == [TEST_EXPIRED]
    world.now += timedelta(seconds=5)
    assert world.status().state == "expired"
    assert world.start().link != link


def test_a_test_answer_is_never_an_order_even_after_publishing(world: World) -> None:
    owner = _wa_id()
    world.receive(owner, _message_of(world.start().link))
    token = _flow_params(world.outbox(owner)[0])["flow_token"]
    assert world.publish().status == "published"  # the very Flow that was tried
    answer = {"producto": "Arepa", "cantidad": "2", "flow_token": token}
    event = _event(world.business, owner, "")
    event.value["messages"][0] |= {
        "type": "interactive",
        "interactive": {
            "type": "nfm_reply",
            "nfm_reply": {"name": "flow", "body": "Sent", "response_json": json.dumps(answer)},
        },
    }
    del event.value["messages"][0]["text"]
    world.deliver(event)
    world.deliver(event)
    assert _bodies(world.outbox(owner)[1:]) == [TEST_RECEIVED]
    with tenant_session(world.tenant) as session:
        thread_id = session.scalar(select(Thread.id).where(Thread.external_thread_id == owner))
        assert session.get(WhatsAppThreadState, thread_id) is None  # no order, not paused
        inbound = session.scalars(select(Message).where(Message.thread_id == thread_id)).all()
        assert len(inbound) == 2


def test_send_again_reuses_the_chat_and_the_flow_until_the_form_changes(world: World) -> None:
    owner = _wa_id()
    assert world.resend().status == "ready"  # nobody proved a phone yet: a link
    world.receive(owner, _message_of(world.start().link))
    assert world.resend().status == "sending"
    assert len(world.outbox(owner)) == 2
    assert world.meta.calls == ["create", "upload"]

    form = world.save(_titled(world.load().draft, "Tu pedido"), 0)
    assert world.status().outdated
    assert world.resend(form.revision).status == "sending"
    assert _flow_params(world.outbox(owner)[-1])["flow_id"] == world.meta.flows[1].id
    assert not world.status().outdated
    world.now += timedelta(hours=25)
    assert world.resend(form.revision).status == "ready"  # WhatsApp's window is closed


def test_trying_the_published_form_sends_the_published_one(world: World) -> None:
    world.publish()
    owner = _wa_id()
    world.receive(owner, _message_of(world.start().link))
    assert _flow_params(world.outbox(owner)[0])["mode"] == "published"


# --- publish ----------------------------------------------------------------------------------


def test_publish_replace_and_edit_again(world: World) -> None:
    world.start()
    assert world.publish().status == "published"
    assert world.meta.calls == ["create", "upload", "publish"]  # the tried Flow, not another
    form = world.load()
    assert (form.published_status, form.same_as_published) == ("PUBLISHED", True)
    assert world.publish().status == "published"
    assert world.meta.calls.count("publish") == 1

    form = world.save(_titled(form.draft, "Tu pedido"), 0)
    assert not form.same_as_published
    assert world.publish(form.revision).status == "published"
    new, old = list_order_flows(world.tenant, world.phone)
    assert (new.replaced_at, old.replaced_by_flow_id) == (None, new.id)
    assert load_order_flow_for_phone(world.phone).id == new.id


def test_a_tried_draft_is_never_replaced_nor_deprecated_and_holds_no_other_form(
    world: World,
) -> None:
    world.publish()
    second = world.save(_titled(world.load().draft, "Segundo"), 0)
    world.receive(_wa_id(), _message_of(world.start(second.revision).link))  # sent just now
    third = world.save(_titled(second.draft, "Tercero"), second.revision)
    assert world.publish(third.revision).status == "published"
    old, tried, live = (f.id for f in world.meta.flows)
    world.meta.flows = [
        f if f.id == tried else dataclasses.replace(f, status="PUBLISHED") for f in world.meta.flows
    ]
    with tenant_session(world.tenant) as session:
        session.execute(
            update(WhatsAppFlow)
            .where(WhatsAppFlow.meta_flow_id == old)
            .values(replaced_at=datetime.now(UTC) - timedelta(days=8))
        )
        waba = session.get(WhatsAppPhoneNumber, world.phone).waba_id

    class Repo(PostgresFlowRepository):
        def recent_sends(self, **kwargs: Any) -> list[RecentSend]:
            # The tenant is shared with other tests: leave their plain templates out.
            sends = [s for s in super().recent_sends(**kwargs) if s.flow_id]
            assert tried in {s.meta_flow_id for s in sends}
            return sends

    class NoRows:
        def list(self, **_: Any) -> list[Any]:
            return []

        list_campaigns = list

        async def sync_from_meta(self, **_: Any) -> None:
            return None

    async def clients(**_: Any) -> Meta:
        return world.meta

    service = FlowService(Repo(), clients, lambda **_: WabaRef(waba, world.phone), chats=None)
    results = asyncio.run(
        service.deprecate_replaced(
            tenant_id=world.tenant,
            connection_id=world.business["connection"],
            templates=NoRows(),
            template_sync=NoRows(),
            campaigns=NoRows(),
            now=datetime.now(UTC),
        )
    )
    # Only the replaced published form is looked at, and the other form's test holds nothing.
    assert [(r.flow.meta_flow_id, r.outcome) for r in results] == [(old, "deprecated")]
    assert [c for c in world.meta.calls if c.startswith("deprecate")] == [f"deprecate {old}"]
    with tenant_session(world.tenant) as session:
        rows = session.execute(
            select(WhatsAppFlow.meta_flow_id, WhatsAppFlow.status, WhatsAppFlow.replaced_at).where(
                WhatsAppFlow.meta_flow_id.in_((tried, live))
            )
        ).all()
    assert {tuple(r) for r in rows} == {(tried, "DRAFT", None), (live, "PUBLISHED", None)}


def test_a_publish_with_a_lost_answer_is_finished_by_publishing_again(world: World) -> None:
    world.publish()
    old = world.meta.flows[0].id
    form = world.save(_titled(world.load().draft, "Tu pedido"), 0)
    world.meta.publish_fail = WhatsAppApiError("timeout", is_transport=True)
    assert world.publish(form.revision).status == "pending"
    world.meta.publish_fail = None
    new = world.meta.flows[1].id
    statuses = PostgresFlowStatusRepository()
    with tenant_session(world.tenant) as session:
        waba = session.get(WhatsAppPhoneNumber, world.phone).waba_id

    def webhook(flow_id: str, status: str) -> None:
        args = {"tenant_id": world.tenant, "waba_id": waba, "meta_flow_id": flow_id}
        assert statuses.transition(**args, new_status=status, seen=statuses.last_change(**args))

    webhook(new, "PUBLISHED")
    assert load_order_flow_for_phone(world.phone).meta_flow_id == new
    assert not world.load().same_as_published  # the old one is still unreplaced
    assert world.start(form.revision).status == "ready"
    assert not world.load().same_as_published
    assert world.publish(form.revision).status == "published"
    assert world.load().same_as_published
    webhook(old, "THROTTLED")
    assert load_order_flow_for_phone(world.phone).meta_flow_id == new
    assert world.load().same_as_published


def test_a_draft_saved_while_the_publish_waited_is_never_overwritten(world: World) -> None:
    first = world.save(_titled(world.load().draft, "Primero"), 0)
    opener = world.service._open

    @asynccontextmanager
    async def stalled(tenant_id: UUID, connection_id: UUID) -> AsyncIterator[Any]:
        world.service._open = opener
        # In a thread: another tab saves and publishes after our first revision check.
        await asyncio.to_thread(world.save, _titled(first.draft, "Segundo"), first.revision)
        done = await asyncio.to_thread(world.publish, first.revision + 1)
        assert done.status == "published"
        async with opener(tenant_id, connection_id) as client:
            yield client

    world.service._open = stalled
    with pytest.raises(DraftConflict) as conflict:
        world.publish(first.revision)
    assert conflict.value.current.revision == first.revision + 1
    assert world.meta.calls.count("create") == world.meta.calls.count("publish") == 1
    assert world.load().same_as_published


def test_a_published_form_opens_as_the_draft(world: World) -> None:
    """Published from elsewhere (the CLI), nothing saved here."""
    spec = build_spec(_titled(world.load().draft, "Tu pedido"))
    number = world.service._number(world.tenant, world.phone)
    world.service._ensure(world.tenant, number, spec, 0, publish=True)
    form = world.load()
    assert form.draft["screens"][0]["title"] == "Tu pedido"
    assert (form.revision, form.same_as_published) == (0, True)


def test_two_clicks_at_once_publish_once(world: World) -> None:
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: world.publish().status, range(2)))
    assert "published" in results and set(results) <= {"published", "pending"}
    assert world.meta.calls.count("create") == world.meta.calls.count("publish") == 1


def test_problems_pending_and_refusals_publish_nothing(world: World) -> None:
    start = world.load().draft
    world.save(_titled(start, ""), 0)
    result = world.publish(1)
    assert (result.status, result.problems[0].screen) == ("problems", 0)
    assert world.start(1).status == "problems" and world.meta.calls == []

    world.save(start, 1)
    world.meta.fail = WhatsAppApiError("timeout", is_transport=True)
    assert world.publish(2).status == "pending"
    world.meta.fail = WhatsAppApiError("not verified", status=400, code=100)
    refused = world.publish(2)
    assert refused.status == "problems" and refused.problems[0].needs_help
    world.meta.fail = WhatsAppApiError("expired", status=401, code=190)
    for result in (world.publish(2), world.start(2)):
        assert result.problems == (FlowProblem(DISCONNECTED_MESSAGE, needs_help=True),)
    world.meta.fail = None
    world.meta.upload_errors = [{"error": "SOMETHING_NEW", "message": "x"}]
    refused = world.publish(2)
    assert refused.status == "problems" and refused.problems[0].needs_help
    assert "publish" not in world.meta.calls
    assert world.load().published_status is None


def test_a_number_without_a_credential_is_said_as_disconnected(world: World) -> None:
    @asynccontextmanager
    async def opener(tenant_id: UUID, connection_id: UUID) -> AsyncIterator[Any]:
        raise CredentialNotFound(connection_id)
        yield

    world.service = OrderFormService(opener)
    for result in (world.publish(), world.start()):
        assert result.problems == (FlowProblem(DISCONNECTED_MESSAGE, needs_help=True),)


def test_menu_use(world: World) -> None:
    assert world.service.menu_use(world.tenant, world.phone) == "none"
    world.publish()
    menus = PostgresMenuRepository()
    menu = menus.create_menu(
        tenant_id=world.tenant, phone_number_row_id=world.phone, name=f"m-{uuid4()}"
    )
    version = menus.save_version(
        tenant_id=world.tenant,
        menu_id=menu.id,
        definition={
            "nodes": {"pedido": {"kind": "flow", "body": "Llena.", "cta": "Hacer pedido"}},
            "start_node": "pedido",
        },
        expected_latest=None,
    )
    assert world.service.menu_use(world.tenant, world.phone) == "none"
    menus.publish_version(
        tenant_id=world.tenant, menu_id=menu.id, version_id=version.id, user_id=None
    )
    assert world.service.menu_use(world.tenant, world.phone) == "live"
    menus.set_paused(tenant_id=world.tenant, menu_id=menu.id, paused=True)
    assert world.service.menu_use(world.tenant, world.phone) == "paused"
    menus.set_paused(tenant_id=world.tenant, menu_id=menu.id, paused=False)
    loose = menus.save_version(
        tenant_id=world.tenant,
        menu_id=menu.id,
        definition={
            "nodes": {
                "inicio": {"kind": "text", "body": "Hola."},
                "pedido": {"kind": "flow", "body": "Llena.", "cta": "Hacer pedido"},
            },
            "start_node": "inicio",
        },
        expected_latest=version.version,
    )
    menus.publish_version(
        tenant_id=world.tenant, menu_id=menu.id, version_id=loose.id, user_id=None
    )
    assert world.service.menu_use(world.tenant, world.phone) == "none"  # nobody gets to it
