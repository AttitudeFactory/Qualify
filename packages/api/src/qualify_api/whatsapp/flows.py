"""WhatsApp Flows (epic m-25362551): the mirror table's record and repository
(m-25362553) and the service that drives a Flow at Meta (m-25362554).

Schema: migration 0196 / `models.WhatsAppFlow`. Meta is called FIRST and the row saved
after, like `templates.py`. `FlowService` creates, uploads the JSON of, publishes,
deprecates and sends a Flow without an endpoint (the Flow answers inside WhatsApp; its
completion webhook is m-25362555).

m-25362556: a menu's «Formulario de pedido» step (`menus.schema.FlowNode`) sends the
business's order Flow. `find_order_flow` is the ONE lookup of which Flow that is — the
editor (`has_order_flow`), the publish guard (`menus.repository`) and the webhook handler
(`load_order_flow_for_phone`) all go through it, so m-25362557 (skip a BLOCKED Flow)
changes the rule in one place: `SENDABLE_FLOW_STATUSES`.

shortcut: nothing reads a Flow back from Meta, so if Meta accepts a call and its answer or
our save is lost, the row lags (a DRAFT that Meta already published, a JSON older than the
uploaded one). The `flows` status webhook (m-25362557) is what corrects the status; read
`GET /{FLOW_ID}` here if that is not enough. The Meta id is logged before the save.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, Final, Protocol
from uuid import UUID, uuid4

from qualify_shared.db.session import tenant_session
from qualify_shared.db.webhook import webhook_worker_session
from sqlalchemy import Select, and_, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from qualify_api.tenancy.acting import require_acting_member
from qualify_api.whatsapp.chats import ChatService, PreparedSend, ThreadRef
from qualify_api.whatsapp.client import build_flow_body
from qualify_api.whatsapp.flow_token import sign_flow_token
from qualify_api.whatsapp.models import FLOW_STATUSES, WhatsAppFlow, WhatsAppPhoneNumber
from qualify_api.whatsapp.templates import ClientFactory, NoWhatsAppNumber, WabaRef

logger = logging.getLogger(__name__)

FLOW_PIPELINE_VERSION: Final = "wa-flow-1"
#: The statuses a menu sends (Meta still delivers a THROTTLED Flow, up to 10 an hour).
SENDABLE_FLOW_STATUSES: Final = ("PUBLISHED", "THROTTLED")


@dataclass(frozen=True)
class FlowRecord:
    id: UUID
    tenant_id: UUID
    waba_id: str
    meta_flow_id: str
    name: str
    category: str
    pipeline_version: str
    status: str = "DRAFT"
    phone_number_row_id: UUID | None = None
    json_version: str | None = None
    flow_json: dict[str, Any] | None = None
    validation_errors: list[Any] = field(default_factory=list)
    created_by_user_id: UUID | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    #: 0203: the order form (`flow_builder.FormSpec.to_dict()`); NULL for other Flows.
    spec: dict[str, Any] | None = None
    spec_hash: str | None = None
    spec_version: int | None = None
    replaced_by_flow_id: UUID | None = None
    replaced_at: datetime | None = None
    endpoint_mode: str = "none"


def _record(row: WhatsAppFlow) -> FlowRecord:
    return FlowRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        waba_id=row.waba_id,
        meta_flow_id=row.meta_flow_id,
        name=row.name,
        category=row.category,
        pipeline_version=row.pipeline_version,
        status=row.status,
        phone_number_row_id=row.phone_number_row_id,
        json_version=row.json_version,
        flow_json=row.flow_json,
        validation_errors=list(row.validation_errors or []),
        created_by_user_id=row.created_by_user_id,
        created_at=row.created_at,
        updated_at=row.updated_at,
        spec=row.spec,
        spec_hash=row.spec_hash,
        spec_version=row.spec_version,
        replaced_by_flow_id=row.replaced_by_flow_id,
        replaced_at=row.replaced_at,
        endpoint_mode=row.endpoint_mode,
    )


class PostgresFlowRepository:
    """`qualify_app` through `tenant_session(tenant_id)` — RLS bounds every statement."""

    def get(self, *, tenant_id: UUID, flow_id: UUID) -> FlowRecord | None:
        with tenant_session(tenant_id) as session:
            row = session.get(WhatsAppFlow, flow_id)
            return _record(row) if row else None

    def list(self, *, tenant_id: UUID, waba_id: str | None = None) -> list[FlowRecord]:
        with tenant_session(tenant_id) as session:
            query = select(WhatsAppFlow).order_by(WhatsAppFlow.name, WhatsAppFlow.id)
            if waba_id is not None:
                query = query.where(WhatsAppFlow.waba_id == waba_id)
            return [_record(r) for r in session.scalars(query)]

    def save(self, record: FlowRecord) -> FlowRecord:
        """Insert, or update the Flow with the same `meta_flow_id` and return the stored row.

        The first save keeps its id, waba, number, creator, form spec, `endpoint_mode`,
        `created_at` and status: only
        `set_status` changes the status of an existing row, so a stale copy cannot undo a
        status Meta already changed. A
        `meta_flow_id` owned by another tenant raises (RLS refuses the DO UPDATE) and
        changes nothing.
        """
        values = {
            "name": record.name,
            "category": record.category,
            "json_version": record.json_version,
            "flow_json": record.flow_json,
            "validation_errors": record.validation_errors,
            "pipeline_version": record.pipeline_version,
        }
        stmt = pg_insert(WhatsAppFlow).values(
            id=record.id,
            tenant_id=record.tenant_id,
            waba_id=record.waba_id,
            phone_number_row_id=record.phone_number_row_id,
            meta_flow_id=record.meta_flow_id,
            status=record.status,
            created_by_user_id=record.created_by_user_id,
            spec=record.spec,
            spec_hash=record.spec_hash,
            spec_version=record.spec_version,
            endpoint_mode=record.endpoint_mode,
            **values,
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_wa_flow_meta_id",
            set_={**{k: stmt.excluded[k] for k in values}, "updated_at": text("now()")},
        ).returning(WhatsAppFlow)
        with tenant_session(record.tenant_id) as session:
            return _record(session.execute(stmt).scalar_one())

    def set_status(self, *, tenant_id: UUID, flow_id: UUID, status: str) -> bool:
        """Set the status; False when the tenant has no such Flow."""
        if status not in FLOW_STATUSES:
            raise ValueError(f"unknown flow status: {status!r}")
        with tenant_session(tenant_id) as session:
            result = session.execute(
                update(WhatsAppFlow)
                .where(WhatsAppFlow.id == flow_id)
                .values(status=status, updated_at=text("now()"))
            )
            return result.rowcount > 0


# ======================================================================================
# Service (m-25362554)
# ======================================================================================


class FlowError(Exception):
    """Base for the service's domain errors (the UI maps them to messages)."""


class FlowNotFound(FlowError):
    """No such Flow for this tenant, or it belongs to another WABA than the connection's."""


class FlowNotReady(FlowError):
    """The Flow is not in the state the action needs; `reason` is a code the UI maps:
    `not_draft`, `no_json`, `validation_errors`, `not_published`, `not_sendable`."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class FlowRepository(Protocol):
    def get(self, *, tenant_id: UUID, flow_id: UUID) -> FlowRecord | None: ...

    def save(self, record: FlowRecord) -> FlowRecord: ...

    def set_status(self, *, tenant_id: UUID, flow_id: UUID, status: str) -> bool: ...


class WabaLookup(Protocol):
    """`PostgresTemplateRepository().waba_for_connection`."""

    def __call__(self, *, tenant_id: UUID, connection_id: UUID) -> WabaRef | None: ...


class FlowService:
    def __init__(
        self,
        repository: FlowRepository,
        clients: ClientFactory,
        waba_for_connection: WabaLookup,
        chats: ChatService,
    ) -> None:
        self._repo = repository
        self._clients = clients
        self._waba_for = waba_for_connection
        self._chats = chats

    def _waba(self, tenant_id: UUID, connection_id: UUID) -> WabaRef:
        ref = self._waba_for(tenant_id=tenant_id, connection_id=connection_id)
        if ref is None:
            raise NoWhatsAppNumber(str(connection_id))
        return ref

    def _flow(self, tenant_id: UUID, connection_id: UUID, flow_id: UUID) -> FlowRecord:
        """The Flow of this tenant that hangs off the connection's WABA, else `FlowNotFound`."""
        ref = self._waba(tenant_id, connection_id)
        record = self._repo.get(tenant_id=tenant_id, flow_id=flow_id)
        if record is None or record.waba_id != ref.waba_id:
            raise FlowNotFound(str(flow_id))
        return record

    def _fresh(self, tenant_id: UUID, flow_id: UUID) -> FlowRecord:
        record = self._repo.get(tenant_id=tenant_id, flow_id=flow_id)
        if record is None:
            raise FlowNotFound(str(flow_id))
        return record

    async def create(
        self,
        *,
        tenant_id: UUID,
        connection_id: UUID,
        name: str,
        category: str,
        user_id: UUID,
    ) -> FlowRecord:
        """Create the Flow at Meta (a DRAFT; `ValueError` for a bad name or category,
        `WhatsAppApiError` propagates and nothing is saved), then mirror it."""
        require_acting_member(tenant_id)
        ref = self._waba(tenant_id, connection_id)
        client = await self._clients(tenant_id=tenant_id, connection_id=connection_id)
        result = await client.create_flow(ref.waba_id, name, category)
        # Before the save: if it fails, this line is the only trace of the Flow at Meta.
        logger.info(
            "whatsapp.flows.created_at_meta tenant_id=%s meta_flow_id=%s", tenant_id, result.id
        )
        record = self._repo.save(
            FlowRecord(
                id=uuid4(),
                tenant_id=tenant_id,
                waba_id=ref.waba_id,
                meta_flow_id=result.id,
                name=name,
                category=category,
                pipeline_version=FLOW_PIPELINE_VERSION,
                status="DRAFT",
                phone_number_row_id=ref.phone_number_row_id,
                validation_errors=result.validation_errors,
                created_by_user_id=user_id,
            )
        )
        logger.info(
            "whatsapp.flows.created tenant_id=%s flow_id=%s errors=%d",
            tenant_id,
            record.id,
            len(record.validation_errors),
        )
        return record

    async def upload_json(
        self, *, tenant_id: UUID, connection_id: UUID, flow_id: UUID, flow_json: dict[str, Any]
    ) -> FlowRecord:
        """Upload the JSON of a DRAFT. Meta's validation errors are saved with the JSON (also
        when it returned some) so the person sees them; publishing is refused until none."""
        require_acting_member(tenant_id)
        record = self._flow(tenant_id, connection_id, flow_id)
        if record.status != "DRAFT":
            raise FlowNotReady("not_draft")
        version = flow_json.get("version")
        if not isinstance(version, str) or not version:
            raise ValueError("flow_json must carry a non-empty string 'version'")
        client = await self._clients(tenant_id=tenant_id, connection_id=connection_id)
        errors = await client.upload_flow_json(record.meta_flow_id, flow_json)
        saved = self._repo.save(
            replace(record, flow_json=flow_json, json_version=version, validation_errors=errors)
        )
        logger.info(
            "whatsapp.flows.json_uploaded tenant_id=%s flow_id=%s errors=%d",
            tenant_id,
            flow_id,
            len(errors),
        )
        return saved

    async def publish(self, *, tenant_id: UUID, connection_id: UUID, flow_id: UUID) -> FlowRecord:
        """DRAFT with its JSON and no validation errors → PUBLISHED. Refused before calling
        Meta otherwise; a published Flow can no longer be edited."""
        require_acting_member(tenant_id)
        record = self._flow(tenant_id, connection_id, flow_id)
        if record.status != "DRAFT":
            raise FlowNotReady("not_draft")
        if record.flow_json is None:
            raise FlowNotReady("no_json")
        if record.validation_errors:
            raise FlowNotReady("validation_errors")
        client = await self._clients(tenant_id=tenant_id, connection_id=connection_id)
        await client.publish_flow(record.meta_flow_id)
        self._repo.set_status(tenant_id=tenant_id, flow_id=flow_id, status="PUBLISHED")
        logger.info("whatsapp.flows.published tenant_id=%s flow_id=%s", tenant_id, flow_id)
        return self._fresh(tenant_id, flow_id)

    async def deprecate(self, *, tenant_id: UUID, connection_id: UUID, flow_id: UUID) -> FlowRecord:
        """PUBLISHED → DEPRECATED (Meta documents no other source status)."""
        require_acting_member(tenant_id)
        record = self._flow(tenant_id, connection_id, flow_id)
        if record.status != "PUBLISHED":
            raise FlowNotReady("not_published")
        client = await self._clients(tenant_id=tenant_id, connection_id=connection_id)
        await client.deprecate_flow(record.meta_flow_id)
        self._repo.set_status(tenant_id=tenant_id, flow_id=flow_id, status="DEPRECATED")
        logger.info("whatsapp.flows.deprecated tenant_id=%s flow_id=%s", tenant_id, flow_id)
        return self._fresh(tenant_id, flow_id)

    def send(
        self,
        *,
        tenant_id: UUID,
        thread_id: UUID,
        user_id: UUID,
        flow_id: UUID,
        body: str,
        flow_cta: str,
        draft: bool = False,
        header: str | None = None,
        footer: str | None = None,
        request_key: str | None = None,
    ) -> UUID:
        """Queue a Flow message in the chat; returns the outbox id. It goes through
        `ChatService.send_prepared`, so the 24 h window, the human takeover, the acting
        member and the idempotency key apply unchanged. A PUBLISHED (or THROTTLED: Meta
        still delivers up to 10 an hour) Flow is sent by default; a DRAFT one only with
        `draft=True` and only once its JSON is uploaded without errors — never implicitly.
        `draft=True` accepts any open chat: the caller (m-25362556) must keep it to a test
        number. `FlowTokenUnavailable` (no signing secret) is raised before anything is queued.
        The `flow_token` carries the tenant, this Flow and the thread (`flow_token.py`)."""

        def prepare(thread: ThreadRef) -> PreparedSend:
            record = self._flow(tenant_id, thread.connection_id, flow_id)
            if draft:
                sendable = (
                    record.status == "DRAFT"
                    and record.flow_json is not None
                    and not record.validation_errors
                )
            else:
                sendable = record.status in ("PUBLISHED", "THROTTLED")
            if not sendable:
                raise FlowNotReady("not_sendable")
            token = sign_flow_token(tenant_id=tenant_id, flow_id=record.id, thread_id=thread.id)
            payload = build_flow_body(
                thread.wa_id,
                body,
                flow_id=record.meta_flow_id,
                flow_cta=flow_cta,
                flow_token=token,
                mode="draft" if draft else "published",
                header=header,
                footer=footer,
            )
            return PreparedSend(payload=payload, request_key=request_key)

        return self._chats.send_prepared(
            tenant_id, thread_id, user_id, prepare, request_key=request_key
        )


# ======================================================================================
# The menu's order form (m-25362556)
# ======================================================================================


@dataclass(frozen=True)
class OrderFlowRef:
    """The Flow a menu's «Formulario de pedido» step sends: our row id (what the signed
    `flow_token` names) and Meta's id (what the message names)."""

    id: UUID
    tenant_id: UUID
    meta_flow_id: str


def _order_flows(
    *columns: Any, phone_number_row_id: UUID, statuses: tuple[str, ...]
) -> Select[Any]:
    """The number's business-and-WABA Flows in `statuses`, newest first: THE join every
    order-form lookup uses (`find_order_flow`, `list_order_flows`)."""
    return (
        select(*columns)
        .join(
            WhatsAppPhoneNumber,
            and_(
                WhatsAppPhoneNumber.tenant_id == WhatsAppFlow.tenant_id,
                WhatsAppPhoneNumber.waba_id == WhatsAppFlow.waba_id,
            ),
        )
        .where(
            WhatsAppPhoneNumber.id == phone_number_row_id,
            WhatsAppFlow.status.in_(statuses),
        )
        .order_by(WhatsAppFlow.updated_at.desc(), WhatsAppFlow.id)
    )


def find_order_flow(session: Session, *, phone_number_row_id: UUID) -> OrderFlowRef | None:
    """The sendable Flow of the number's business and WABA, else None. Runs on the caller's
    session: under `tenant_session` RLS bounds both tables; under `webhook_worker_session`
    (BYPASSRLS) the join on the number's own `tenant_id` is what scopes it.

    shortcut: the step does not name a Flow — the most recently updated sendable one wins;
    add a `flow_id` to `FlowNode` when a business keeps more than one order form."""
    row = session.execute(
        _order_flows(
            WhatsAppFlow.id,
            WhatsAppFlow.tenant_id,
            WhatsAppFlow.meta_flow_id,
            phone_number_row_id=phone_number_row_id,
            statuses=SENDABLE_FLOW_STATUSES,
        ).limit(1)
    ).first()
    if row is None:
        return None
    return OrderFlowRef(id=row.id, tenant_id=row.tenant_id, meta_flow_id=row.meta_flow_id)


#: What the editors show the owner (m-25362557): the sendable Flows and a blocked one.
LISTED_ORDER_FLOW_STATUSES: Final = (*SENDABLE_FLOW_STATUSES, "BLOCKED")


def list_order_flows(tenant_id: UUID, phone_number_row_id: UUID) -> list[FlowRecord]:
    """For the screens: the number's order forms in `LISTED_ORDER_FLOW_STATUSES`, newest
    first — the same join and order as `find_order_flow`, so its pick is the first
    sendable one here."""
    with tenant_session(tenant_id) as session:
        rows = session.scalars(
            _order_flows(
                WhatsAppFlow,
                phone_number_row_id=phone_number_row_id,
                statuses=LISTED_ORDER_FLOW_STATUSES,
            )
        ).all()
        return [_record(row) for row in rows]


def has_order_flow(tenant_id: UUID, phone_number_row_id: UUID) -> bool:
    """For the menu editor: can this number's menu use «Formulario de pedido»? When False,
    publishing a menu with that step raises `menus.MenuNeedsOrderFlow`."""
    with tenant_session(tenant_id) as session:
        return find_order_flow(session, phone_number_row_id=phone_number_row_id) is not None


def load_flow_spec(tenant_id: UUID, flow_id: UUID) -> tuple[Any, str | None] | None:
    """The production `flow_spec_loader` of the WA-07 handler (m-25379646): the stored
    `(spec, spec_hash)` of the Flow a signed `flow_token` names, whatever its status, read
    as the token's tenant (RLS)."""
    with tenant_session(tenant_id) as session:
        row = session.execute(
            select(WhatsAppFlow.spec, WhatsAppFlow.spec_hash).where(WhatsAppFlow.id == flow_id)
        ).first()
    return None if row is None else (row.spec, row.spec_hash)


def load_order_flow_for_phone(phone_number_row_id: UUID) -> OrderFlowRef | None:
    """The production `flow_loader` of the WA-07 handler, as `qualify_webhook_worker`
    (the column grants of migration 0198)."""
    with webhook_worker_session() as session:
        return find_order_flow(session, phone_number_row_id=phone_number_row_id)
