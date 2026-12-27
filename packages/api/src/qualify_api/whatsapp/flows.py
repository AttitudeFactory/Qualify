"""WhatsApp Flows (epic m-25362551): the mirror table's record and repository
(m-25362553) and the service that drives a Flow at Meta (m-25362554).

Schema: migration 0196 / `models.WhatsAppFlow`. Meta is called FIRST and the row saved
after, like `templates.py`. `FlowService` creates, uploads the JSON of, publishes,
deprecates and sends a Flow without an endpoint (the Flow answers inside WhatsApp; its
completion webhook is m-25362555). `FlowService.ensure_order_flow` (m-25379645) publishes a
business's order form idempotently and `FlowService.deprecate_replaced` (m-25379647)
retires the replaced ones; `flows_cli` drives both.

m-25362556: a menu's «Formulario de pedido» step (`menus.schema.FlowNode`) sends the
business's order Flow. `find_order_flow` is the ONE lookup of which Flow that is — the
editor (`has_order_flow`), the publish guard (`menus.repository`) and the webhook handler
(`load_order_flow_for_phone`) all go through it, so m-25362557 (skip a BLOCKED Flow)
changes the rule in one place: `SENDABLE_FLOW_STATUSES`.

**Live and fixed forms (m-25379653).** A number may have, besides its fixed form, a live one
(`endpoint_mode='live'`: products, prices and stock from `flow_endpoint`). Only the operator
turns one on (`flows_cli --live`); the owner's editor may make a DRAFT of it to try it.
Each mode replaces and deprecates its own forms.
`find_order_flow` prefers the live form while it is PUBLISHED AND has the very same `spec` as
the current fixed one; a THROTTLED one (10 messages an hour, the rest fail) only when the fixed
form is not PUBLISHED either. So when the owner publishes other questions they reach customers
at once and live mode pauses until the operator runs the command again, or by itself until the
owner publishes the same questions again: a live form with old questions is never sent.
Templates and what the owner's editor shows and publishes are fixed forms only.

shortcut: nothing reads a Flow back from Meta, so if Meta accepts a call and its answer or
our save is lost, the row lags (a DRAFT that Meta already published, a JSON older than the
uploaded one). The `flows` status webhook (m-25362557) is what corrects the status; read
`GET /{FLOW_ID}` here if that is not enough. The Meta id is logged before the save.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Iterator
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, Final, Protocol
from uuid import UUID, uuid4

from qualify_shared.db.session import tenant_session
from qualify_shared.db.webhook import webhook_worker_session
from sqlalchemy import Select, and_, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from qualify_api.tenancy.acting import require_acting_member
from qualify_api.whatsapp.chats import ChatService, PreparedSend, ThreadRef
from qualify_api.whatsapp.client import (
    WhatsAppApiError,
    WhatsAppClient,
    build_flow_body,
    template_flow_ids,
)
from qualify_api.whatsapp.flow_builder import (
    LIVE_PIPELINE_VERSION,
    PIPELINE_VERSION,
    FormSpec,
    compile_live_spec,
    compile_spec,
    spec_hash,
)
from qualify_api.whatsapp.flow_token import sign_flow_token
from qualify_api.whatsapp.models import (
    FLOW_STATUSES,
    WhatsAppFlow,
    WhatsAppOutboxItem,
    WhatsAppPhoneNumber,
)
from qualify_api.whatsapp.templates import (
    ClientFactory,
    NoWhatsAppNumber,
    TemplateRecord,
    WabaRef,
)

logger = logging.getLogger(__name__)

FLOW_PIPELINE_VERSION: Final = "wa-flow-1"
#: The statuses a menu sends (Meta still delivers a THROTTLED Flow, up to 10 an hour).
SENDABLE_FLOW_STATUSES: Final = ("PUBLISHED", "THROTTLED")
ORDER_FLOW_CATEGORY: Final = "OTHER"
#: A replaced form keeps opening this long for who has it in their chat (design §1 step 7).
DEPRECATE_AFTER: Final = timedelta(days=7)
#: Campaigns that can still send their template (a draft launches, `paused` resumes).
OPEN_CAMPAIGN_STATUSES: Final = ("draft", "scheduled", "running", "paused")
#: Every other template status may still be sent or approved, so it holds its Flow.
DEAD_TEMPLATE_STATUSES: Final = ("REJECTED", "DELETED")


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

    @contextmanager
    def order_flow_lock(self, *, tenant_id: UUID, phone_number_row_id: UUID) -> Iterator[None]:
        """One `ensure_order_flow` per number at a time, held across the Meta calls so two
        runs cannot both create the Flow there; a second one raises `FlowBusy`."""
        with tenant_session(tenant_id) as session:
            locked = session.scalar(
                text("SELECT pg_try_advisory_xact_lock(hashtextextended(:key, 0))"),
                {"key": f"wa_order_flow:{phone_number_row_id}"},
            )
            if not locked:
                raise FlowBusy(str(phone_number_row_id))
            yield

    def recent_sends(self, *, tenant_id: UUID, since: datetime) -> list[RecentSend]:
        """The distinct things the outbox sent after `since` or still has to send.
        `whatsapp_outbox` is never purged, so it holds every menu, chat, template and
        campaign send made through Qualify."""
        item = WhatsAppOutboxItem
        query = (
            select(
                item.payload[("interactive", "action", "parameters", "flow_id")].astext,
                item.attachment["flow_id"].astext,
                item.template_id,
                item.payload[("template", "name")].astext,
                item.payload[("template", "language", "code")].astext,
            )
            .where(
                or_(
                    item.status.in_(("pending", "sending")),
                    # Unsent: a timed-out attempt may still have arrived, so count from the
                    # last time it was due.
                    func.coalesce(
                        item.sent_at, func.greatest(item.created_at, item.next_attempt_at)
                    )
                    > since,
                )
            )
            .distinct()
        )
        with tenant_session(tenant_id) as session:
            return [RecentSend(*row) for row in session.execute(query)]

    def take_over(self, *, tenant_id: UUID, flow_id: UUID, phone_number_row_id: UUID) -> None:
        """`flow_id` is now the number's order form of its `endpoint_mode`: mark the other
        published ones of that mode replaced by it. Their `updated_at` stays, and the first
        `replaced_at` is kept (F-4 counts from it). A form that comes back stops being
        replaced. Flows without a spec (made before 0203) are included: the menu could send
        them too."""
        with tenant_session(tenant_id) as session:
            session.execute(
                update(WhatsAppFlow)
                .where(WhatsAppFlow.id == flow_id, WhatsAppFlow.replaced_at.is_not(None))
                .values(replaced_by_flow_id=None, replaced_at=None, updated_at=text("now()"))
            )
            session.execute(
                update(WhatsAppFlow)
                .where(
                    WhatsAppFlow.id != flow_id,
                    WhatsAppFlow.phone_number_row_id == phone_number_row_id,
                    WhatsAppFlow.waba_id
                    == select(WhatsAppFlow.waba_id)
                    .where(WhatsAppFlow.id == flow_id)
                    .scalar_subquery(),
                    WhatsAppFlow.endpoint_mode
                    == select(WhatsAppFlow.endpoint_mode)
                    .where(WhatsAppFlow.id == flow_id)
                    .scalar_subquery(),
                    WhatsAppFlow.status.not_in(("DRAFT", "DEPRECATED")),
                    WhatsAppFlow.replaced_at.is_(None),
                )
                .values(replaced_by_flow_id=flow_id, replaced_at=text("now()"))
            )

    def order_forms(self, *, tenant_id: UUID, phone_number_row_id: UUID) -> list[FlowRecord]:
        """`list_order_flows`, for the service."""
        return list_order_flows(tenant_id, phone_number_row_id)

    def mark_replaced(self, *, tenant_id: UUID, flow_id: UUID, by_flow_id: UUID) -> None:
        """Stop sending `flow_id` in favour of `by_flow_id`, keeping an earlier mark."""
        with tenant_session(tenant_id) as session:
            session.execute(
                update(WhatsAppFlow)
                .where(WhatsAppFlow.id == flow_id, WhatsAppFlow.replaced_at.is_(None))
                .values(replaced_by_flow_id=by_flow_id, replaced_at=text("now()"))
            )


# ======================================================================================
# Service (m-25362554)
# ======================================================================================


class FlowError(Exception):
    """Base for the service's domain errors (the UI maps them to messages)."""


class FlowNotFound(FlowError):
    """No such Flow for this tenant, or it belongs to another WABA than the connection's."""


class FlowNotReady(FlowError):
    """The Flow is not in the state the action needs; `reason` is a code the UI maps:
    `not_draft`, `no_json`, `validation_errors`, `not_published`, `not_sendable`,
    `no_fixed_form`."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class FlowBusy(FlowError):
    """Another run is publishing this number's order form."""


class TemplatesNotSynced(FlowError):
    """The templates could not be read from Meta, so no Flow is deprecated."""


@dataclass(frozen=True)
class OrderFlowResult:
    """What `ensure_order_flow` found or did. `flow` is None only on a dry run that would
    create one; `action` is `created`, `adopted` (it was at Meta without its row),
    `existing` or `would_create`."""

    flow: FlowRecord | None
    action: str
    #: The number's forms that are replaced and not yet deprecated, and the templates whose
    #: button still opens one of them.
    replaced: list[FlowRecord] = field(default_factory=list)
    templates: list[TemplateRecord] = field(default_factory=list)


@dataclass(frozen=True)
class LiveEndpoint:
    """What a live form needs besides its spec: the public https address of our API and
    `FlowKeyService.ensure_key` (Meta refuses to publish without the number's key)."""

    base_url: str
    ensure_key: Callable[..., Awaitable[object]]

    def uri(self, tenant_id: UUID, phone_row_id: UUID) -> str:
        return f"{self.base_url.rstrip('/')}/api/whatsapp/flows/data/{tenant_id}/{phone_row_id}"


class TemplateListing(Protocol):
    """`templates.PostgresTemplateRepository` (read side)."""

    def list(self, *, tenant_id: UUID, waba_id: str | None = None) -> list[TemplateRecord]: ...


@dataclass(frozen=True)
class RecentSend:
    """What an outbox row says it sends: a Flow (Meta's id in an interactive body, ours in
    a `flow_token` attachment) or a template (its id, else its name and language)."""

    meta_flow_id: str | None = None
    flow_id: str | None = None
    template_id: UUID | None = None
    template_name: str | None = None
    template_language: str | None = None


class CampaignListing(Protocol):
    """`campaigns.PostgresCampaignRepository` (read side)."""

    def list_campaigns(self, *, tenant_id: UUID) -> list[Any]: ...


class TemplateSync(Protocol):
    """`templates.TemplateService`."""

    async def sync_from_meta(
        self, *, tenant_id: UUID, connection_id: UUID, strict: bool = False
    ) -> object: ...


@dataclass(frozen=True)
class Deprecation:
    """What `deprecate_replaced` did with one replaced Flow. `outcome` is `deprecated`,
    `already_deprecated`, `would_deprecate`, or why it stays: `too_recent`,
    `replacement_unusable`, `not_published`, `template_in_use`, `campaign_in_use`,
    `recent_send`, `failed`. `detail` names what holds it."""

    flow: FlowRecord
    outcome: str
    detail: list[str] = field(default_factory=list)


class FlowRepository(Protocol):
    def get(self, *, tenant_id: UUID, flow_id: UUID) -> FlowRecord | None: ...

    def save(self, record: FlowRecord) -> FlowRecord: ...

    def set_status(self, *, tenant_id: UUID, flow_id: UUID, status: str) -> bool: ...

    def list(self, *, tenant_id: UUID, waba_id: str | None = None) -> list[FlowRecord]: ...

    def order_flow_lock(
        self, *, tenant_id: UUID, phone_number_row_id: UUID
    ) -> AbstractContextManager[None]: ...

    def take_over(self, *, tenant_id: UUID, flow_id: UUID, phone_number_row_id: UUID) -> None: ...

    def mark_replaced(self, *, tenant_id: UUID, flow_id: UUID, by_flow_id: UUID) -> None: ...

    def order_forms(self, *, tenant_id: UUID, phone_number_row_id: UUID) -> list[FlowRecord]: ...

    def recent_sends(self, *, tenant_id: UUID, since: datetime) -> list[RecentSend]: ...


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

    def _fixed_form(self, tenant_id: UUID, waba_id: str, phone: UUID) -> FlowRecord | None:
        """The fixed form `find_order_flow` sends; else (none can be sent) one that was
        published once; else None."""
        listed = self._repo.order_forms(tenant_id=tenant_id, phone_number_row_id=phone)
        sendable = [f for f in listed if f.status in SENDABLE_FLOW_STATUSES]
        published = [
            f
            for f in self._repo.list(tenant_id=tenant_id, waba_id=waba_id)
            if f.phone_number_row_id == phone and f.endpoint_mode == "none" and f.status != "DRAFT"
        ]
        return next(iter(sendable or listed or published), None)

    def turn_off_live(
        self, *, tenant_id: UUID, connection_id: UUID, dry_run: bool = False
    ) -> tuple[list[FlowRecord], FlowRecord | None]:
        """The number's off switch (m-25379656): mark its live forms, drafts included (one
        may be published later at Meta), replaced by the fixed one,
        with no call to Meta, so `find_order_flow` sends the fixed form and forms already open
        keep working. `ensure_order_flow(live=…, publish=True)` turns it on again.
        Returns the live forms turned off and the fixed form that stays; `([], None)` when
        live is already off. `FlowNotReady("no_fixed_form")` when no fixed form was ever
        published; one that cannot be sent now (BLOCKED) still turns live off."""
        require_acting_member(tenant_id)
        ref = self._waba(tenant_id, connection_id)
        phone = ref.phone_number_row_id
        lock = (
            nullcontext()
            if dry_run
            else self._repo.order_flow_lock(tenant_id=tenant_id, phone_number_row_id=phone)
        )
        with lock:
            live = [
                f
                for f in self._repo.list(tenant_id=tenant_id, waba_id=ref.waba_id)
                if f.phone_number_row_id == phone
                and f.endpoint_mode == "live"
                and f.replaced_at is None
                and f.status != "DEPRECATED"
            ]
            if not live:
                return [], None
            fixed = self._fixed_form(tenant_id, ref.waba_id, phone)
            if fixed is None:
                raise FlowNotReady("no_fixed_form")
            if not dry_run:
                for flow in live:
                    self._repo.mark_replaced(
                        tenant_id=tenant_id, flow_id=flow.id, by_flow_id=fixed.id
                    )
                    logger.info(
                        "whatsapp.flows.live_off tenant_id=%s flow_id=%s", tenant_id, flow.id
                    )
            return live, fixed

    async def deprecate_replaced(
        self,
        *,
        tenant_id: UUID,
        connection_id: UUID,
        templates: TemplateListing,
        template_sync: TemplateSync,
        campaigns: CampaignListing,
        now: datetime,
        dry_run: bool = False,
    ) -> list[Deprecation]:
        """Deprecate at Meta the number's forms replaced `DEPRECATE_AFTER` ago or more that
        nothing can still send and nobody received in that same time (design §1 step 7).
        Safe to re-run: a DEPRECATED row is no longer looked at. The templates are synced
        from Meta first (`TemplatesNotSynced` if that fails). `dry_run` reads the database
        only, so it may see stale rows."""
        require_acting_member(tenant_id)
        ref = self._waba(tenant_id, connection_id)
        phone = ref.phone_number_row_id
        # The lock keeps `ensure_order_flow` from bringing a form back while we deprecate it.
        lock = (
            nullcontext()
            if dry_run
            else self._repo.order_flow_lock(tenant_id=tenant_id, phone_number_row_id=phone)
        )
        with lock:
            flows = {f.id: f for f in self._repo.list(tenant_id=tenant_id, waba_id=ref.waba_id)}
            candidates = [
                f
                for f in flows.values()
                if f.phone_number_row_id == phone
                and f.replaced_at
                and f.status not in ("DRAFT", "DEPRECATED")
            ]
            if not dry_run and any(now - f.replaced_at >= DEPRECATE_AFTER for f in candidates):
                try:
                    await template_sync.sync_from_meta(
                        tenant_id=tenant_id, connection_id=connection_id, strict=True
                    )
                except Exception as exc:
                    raise TemplatesNotSynced(str(exc)) from exc

            def held(flow: FlowRecord) -> Deprecation | None:
                """What can still send or open this Flow, read now."""
                since = now - DEPRECATE_AFTER
                mirrored = templates.list(tenant_id=tenant_id)
                opens = {t.id: template_flow_ids(t.components) for t in mirrored}
                using = [
                    f"{t.name} ({t.language})"
                    for t in mirrored
                    if t.status not in DEAD_TEMPLATE_STATUSES and flow.meta_flow_id in opens[t.id]
                ]
                if using:
                    return Deprecation(flow, "template_in_use", using)
                names = [
                    c.name
                    for c in campaigns.list_campaigns(tenant_id=tenant_id)
                    if c.status in OPEN_CAMPAIGN_STATUSES
                    and flow.meta_flow_id in opens.get(c.template_id, set())
                ]
                if names:
                    return Deprecation(flow, "campaign_in_use", names)
                for sent in self._repo.recent_sends(tenant_id=tenant_id, since=since):
                    if sent.meta_flow_id == flow.meta_flow_id or sent.flow_id == str(flow.id):
                        return Deprecation(flow, "recent_send")
                    if not (sent.template_id or sent.template_name):
                        continue
                    sent_as = [
                        t
                        for t in mirrored
                        if t.id == sent.template_id
                        or (t.name, t.language) == (sent.template_name, sent.template_language)
                    ]
                    if not sent_as and not sent.flow_id:
                        # What it opened cannot be known: keep the Flow.
                        unknown = f"unknown template {sent.template_name}"
                        return Deprecation(flow, "recent_send", [unknown])
                    if any(flow.meta_flow_id in opens[t.id] for t in sent_as):
                        return Deprecation(flow, "recent_send")
                return None

            async def decide(flow: FlowRecord) -> Deprecation:
                if now - flow.replaced_at < DEPRECATE_AFTER:
                    return Deprecation(flow, "too_recent")
                # The form in use at the end of the replacement chain. While it can be sent,
                # `find_order_flow` (replaced ones last) never serves this one to a menu.
                end, seen = flow, set()
                while end and end.replaced_at and end.id not in seen:
                    seen.add(end.id)
                    end = flows.get(end.replaced_by_flow_id)
                if not end or end.replaced_at or end.status not in SENDABLE_FLOW_STATUSES:
                    return Deprecation(flow, "replacement_unusable")
                if flow.status != "PUBLISHED":
                    return Deprecation(flow, "not_published", [flow.status])
                if not dry_run:
                    # Our row may lag: ask Meta before destroying the fallback.
                    client = await self._clients(tenant_id=tenant_id, connection_id=connection_id)
                    at_meta = {f.id: f.status for f in await client.list_flows(flow.waba_id)}
                    status = at_meta.get(end.meta_flow_id, "missing")
                    if status not in SENDABLE_FLOW_STATUSES:
                        return Deprecation(flow, "replacement_unusable", [f"{status} at Meta"])
                if result := held(flow):
                    return result
                if dry_run:
                    return Deprecation(flow, "would_deprecate")
                return await self._deprecate_old(tenant_id, connection_id, flow)

            results: list[Deprecation] = []
            for flow in candidates:
                try:
                    results.append(await decide(flow))
                except Exception as exc:  # one Flow must not hide what was already done
                    logger.exception(
                        "whatsapp.flows.deprecate_failed tenant_id=%s flow_id=%s",
                        tenant_id,
                        flow.id,
                    )
                    detail = getattr(exc, "error_data_details", None) or ""
                    results.append(Deprecation(flow, "failed", [f"{exc} {detail}".strip()]))
            return results

    async def _deprecate_old(
        self, tenant_id: UUID, connection_id: UUID, flow: FlowRecord
    ) -> Deprecation:
        try:
            record = await self.deprecate(
                tenant_id=tenant_id, connection_id=connection_id, flow_id=flow.id
            )
        except WhatsAppApiError:
            # An earlier run whose answer or save was lost: Meta is ahead of the row.
            client = await self._clients(tenant_id=tenant_id, connection_id=connection_id)
            at_meta = await client.list_flows(flow.waba_id)
            if not any(f.id == flow.meta_flow_id and f.status == "DEPRECATED" for f in at_meta):
                raise
            self._repo.set_status(tenant_id=tenant_id, flow_id=flow.id, status="DEPRECATED")
            return Deprecation(self._fresh(tenant_id, flow.id), "already_deprecated")
        return Deprecation(record, "deprecated")

    async def ensure_order_flow(
        self,
        *,
        tenant_id: UUID,
        connection_id: UUID,
        spec: FormSpec,
        templates: TemplateListing,
        publish: bool = False,
        dry_run: bool = False,
        recheck: Callable[[], None] | None = None,
        live: LiveEndpoint | None = None,
    ) -> OrderFlowResult:
        """The number's order form for `spec`, at Meta and mirrored (design §1). Safe to
        re-run: one Flow per number and spec hash. Without `publish` it stays a DRAFT; with
        it, the form takes over and the previous ones are marked replaced (never deprecated
        here); so does a form our table held as DRAFT and Meta already publishes, finishing a
        publish whose answer was lost. `recheck` runs under the lock, before anything
        changes; it raises to stop a run that waited too long. A Flow with `validation_errors` or a
        status that cannot be sent is returned unpublished for the caller to report.
        `live` makes the live form instead, after the number's key; `spec` must be the
        current fixed form's or `find_order_flow` will not send it. A live DRAFT left without
        `publish` is marked replaced by the fixed form (now, or when the number's first one
        takes over, even if published by hand meanwhile). Accepted gap: the fixed and the
        live DRAFT both published by hand at Meta, outside Qualify. `FlowSpecError`, before
        anything else, when it has no room for the summary.
        `dry_run` reads the database only."""
        require_acting_member(tenant_id)
        ref = self._waba(tenant_id, connection_id)
        phone = ref.phone_number_row_id
        endpoint_uri = live.uri(tenant_id, phone) if live else None
        digest = spec_hash(spec, endpoint_uri)

        def current() -> FlowRecord | None:
            return next(
                (
                    f
                    for f in self._repo.list(tenant_id=tenant_id, waba_id=ref.waba_id)
                    if f.phone_number_row_id == phone
                    and f.spec_hash == digest
                    and f.status != "DEPRECATED"
                ),
                None,
            )

        def outcome(flow: FlowRecord | None, action: str) -> OrderFlowResult:
            replaced = [
                f
                for f in self._repo.list(tenant_id=tenant_id, waba_id=ref.waba_id)
                if f.phone_number_row_id == phone
                and f.replaced_at
                and f.status not in ("DRAFT", "DEPRECATED")
            ]
            old_ids = {f.meta_flow_id for f in replaced}
            using = [
                t
                for t in templates.list(tenant_id=tenant_id, waba_id=ref.waba_id)
                if old_ids & template_flow_ids(t.components)
            ]
            return OrderFlowResult(flow=flow, action=action, replaced=replaced, templates=using)

        flow_json = compile_live_spec(spec) if live else compile_spec(spec)
        if dry_run:
            record = current()
            return outcome(record, "existing" if record else "would_create")

        with self._repo.order_flow_lock(tenant_id=tenant_id, phone_number_row_id=phone):
            if recheck is not None:
                recheck()
            if live:
                await live.ensure_key(tenant_id=tenant_id, phone_row_id=phone)
            client = await self._clients(tenant_id=tenant_id, connection_id=connection_id)
            # Read before this run changes any status: no fixed form was ever past DRAFT.
            first_fixed = not live and self._fixed_form(tenant_id, ref.waba_id, phone) is None
            record, action = current(), "existing"
            known_live = record is not None and record.status != "DRAFT"
            if record is None:
                record, action = await self._create_order_flow(
                    client,
                    tenant_id=tenant_id,
                    ref=ref,
                    spec=spec,
                    flow_json=flow_json,
                    endpoint_uri=endpoint_uri,
                )
            elif record.status == "DRAFT":
                listed = await client.list_flows(ref.waba_id)
                at_meta = next((f.status for f in listed if f.id == record.meta_flow_id), None)
                if at_meta is None:  # not listed: ask for it by id before retiring it
                    at_meta = await client.get_flow_status(record.meta_flow_id)
                if at_meta is None:
                    # Deleted at Meta: retire the row (it frees the unique index) and make
                    # the form again, adopting one of its name if an earlier run made it.
                    self._repo.save(
                        replace(record, flow_json=flow_json, json_version=flow_json["version"])
                    )
                    self._repo.set_status(
                        tenant_id=tenant_id, flow_id=record.id, status="DEPRECATED"
                    )
                    record, action = await self._create_order_flow(
                        client,
                        tenant_id=tenant_id,
                        ref=ref,
                        spec=spec,
                        flow_json=flow_json,
                        endpoint_uri=endpoint_uri,
                    )
                # A publish whose answer or save was lost: Meta is ahead of the row.
                elif at_meta != "DRAFT" and at_meta in FLOW_STATUSES:
                    record = self._repo.save(
                        replace(record, flow_json=flow_json, json_version=flow_json["version"])
                    )
                    self._repo.set_status(tenant_id=tenant_id, flow_id=record.id, status=at_meta)
                    record = self._fresh(tenant_id, record.id)

            if record.status == "DRAFT":
                if record.flow_json is None or record.validation_errors:
                    record = await self.upload_json(
                        tenant_id=tenant_id,
                        connection_id=connection_id,
                        flow_id=record.id,
                        flow_json=flow_json,
                    )
                if publish and not record.validation_errors:
                    record = await self.publish(
                        tenant_id=tenant_id, connection_id=connection_id, flow_id=record.id
                    )
            sendable = record.status in SENDABLE_FLOW_STATUSES
            # A live form takes over only when the operator says `publish` (m-25379656).
            if sendable and (publish or (not known_live and live is None)):
                self._repo.take_over(
                    tenant_id=tenant_id, flow_id=record.id, phone_number_row_id=phone
                )
                record = self._fresh(tenant_id, record.id)
                if not live:
                    self._close_live_forms(record, first=first_fixed)
                    self._warn_live_paused(record)
            elif (
                live is not None
                and not publish
                and not known_live
                and record.status != "DEPRECATED"
            ):
                # A DRAFT (it may be published by hand at Meta), or published there without us
                # knowing (even if blocked now): off until `publish`.
                if fixed := self._fixed_form(tenant_id, ref.waba_id, phone):
                    self._repo.mark_replaced(
                        tenant_id=tenant_id, flow_id=record.id, by_flow_id=fixed.id
                    )
                    record = self._fresh(tenant_id, record.id)
            return outcome(record, action)

    def _close_live_forms(self, fixed: FlowRecord, *, first: bool) -> None:
        """Mark the live DRAFTs replaced by `fixed`. When it is the number's `first` fixed form,
        every live one: none was turned on by the operator, who needs a fixed form to do it."""
        for f in self._repo.list(tenant_id=fixed.tenant_id, waba_id=fixed.waba_id):
            if (
                f.endpoint_mode == "live"
                and (f.status == "DRAFT" or (first and f.status != "DEPRECATED"))
                and f.phone_number_row_id == fixed.phone_number_row_id
            ):
                self._repo.mark_replaced(tenant_id=f.tenant_id, flow_id=f.id, by_flow_id=fixed.id)

    def _warn_live_paused(self, fixed: FlowRecord) -> None:
        for f in self._repo.list(tenant_id=fixed.tenant_id, waba_id=fixed.waba_id):
            if (
                f.endpoint_mode == "live"
                and f.phone_number_row_id == fixed.phone_number_row_id
                and f.status in SENDABLE_FLOW_STATUSES
                and f.replaced_at is None
                and f.spec != fixed.spec
            ):
                logger.warning(
                    "whatsapp.flows.live_paused tenant_id=%s flow_id=%s: the "
                    "owner published other questions; to resume, run wa-flow-create --live "
                    "--publish",
                    f.tenant_id,
                    f.id,
                )

    async def _create_order_flow(
        self,
        client: WhatsAppClient,
        *,
        tenant_id: UUID,
        ref: WabaRef,
        spec: FormSpec,
        flow_json: dict[str, Any],
        endpoint_uri: str | None,
    ) -> tuple[FlowRecord, str]:
        """Create the Flow at Meta, or adopt the one an earlier run created and could not
        save: the name is derived from the number and the spec hash, so it is found again."""
        digest = spec_hash(spec, endpoint_uri)
        base = f"Pedido {ref.phone_number_row_id.hex[:8]} {digest[:8]}"
        at_meta = await client.list_flows(ref.waba_id)
        name, number = base, 1
        while True:
            same = [f for f in at_meta if f.name == name]
            live = next((f for f in same if f.status != "DEPRECATED"), None)
            if live is not None or not same:
                break
            number += 1
            name = f"{base} {number}"
        errors: list[dict[str, Any]] = []
        if live is None:
            result = await client.create_flow(
                ref.waba_id, name, ORDER_FLOW_CATEGORY, endpoint_uri=endpoint_uri
            )
            meta_flow_id, status, errors = result.id, "DRAFT", result.validation_errors
            action = "created"
        else:
            meta_flow_id, action = live.id, "adopted"
            status = live.status if live.status in FLOW_STATUSES else "DRAFT"
        logger.info(
            "whatsapp.flows.order_%s tenant_id=%s meta_flow_id=%s", action, tenant_id, meta_flow_id
        )
        published = status != "DRAFT"  # the table requires the JSON of a non-draft
        record = self._repo.save(
            FlowRecord(
                id=uuid4(),
                tenant_id=tenant_id,
                waba_id=ref.waba_id,
                meta_flow_id=meta_flow_id,
                name=name,
                category=ORDER_FLOW_CATEGORY,
                pipeline_version=LIVE_PIPELINE_VERSION if endpoint_uri else PIPELINE_VERSION,
                status=status,
                phone_number_row_id=ref.phone_number_row_id,
                flow_json=flow_json if published else None,
                json_version=flow_json["version"] if published else None,
                validation_errors=errors,
                spec=spec.to_dict(),
                spec_hash=digest,
                spec_version=spec.spec_version,
                endpoint_mode="live" if endpoint_uri else "none",
            )
        )
        return record, action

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
                live=record.endpoint_mode == "live",
            )
            return PreparedSend(payload=payload, request_key=request_key)

        return self._chats.send_prepared(
            tenant_id, thread_id, user_id, prepare, request_key=request_key
        )


# ======================================================================================
# The menu's order form (m-25362556)
# ======================================================================================


#: What the editors show the owner (m-25362557): the sendable Flows and a blocked one.
LISTED_ORDER_FLOW_STATUSES: Final = (*SENDABLE_FLOW_STATUSES, "BLOCKED")


@dataclass(frozen=True)
class OrderFlowRef:
    """The Flow a menu's «Formulario de pedido» step sends: our row id (what the signed
    `flow_token` names) and Meta's id (what the message names)."""

    id: UUID
    tenant_id: UUID
    meta_flow_id: str
    #: Sent with `data_exchange` (`build_flow_body`).
    live: bool = False


def _order_flows(
    *columns: Any, phone_number_row_id: UUID, statuses: tuple[str, ...]
) -> Select[Any]:
    """The number's Flows in `statuses` (business and WABA too): its own before those with
    no number, replaced ones last (a status webhook bumps their `updated_at`), then newest
    first: THE join every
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
            or_(
                WhatsAppFlow.phone_number_row_id == phone_number_row_id,
                WhatsAppFlow.phone_number_row_id.is_(None),
            ),
            WhatsAppFlow.status.in_(statuses),
        )
        .order_by(
            WhatsAppFlow.phone_number_row_id.is_(None),
            WhatsAppFlow.replaced_at.is_not(None),
            WhatsAppFlow.updated_at.desc(),
            WhatsAppFlow.id,
        )
    )


def find_order_flow(session: Session, *, phone_number_row_id: UUID) -> OrderFlowRef | None:
    """The sendable Flow of the number's business and WABA, else None: the live form when it
    asks the same as the current fixed one (even a blocked one), else the fixed. A THROTTLED
    live form gives way to a PUBLISHED fixed one. Runs on the
    caller's session: under `tenant_session` RLS bounds both tables; under `webhook_worker_session`
    (BYPASSRLS) the join on the number's own `tenant_id` is what scopes it.

    shortcut: the step does not name a Flow — the most recently updated sendable one wins;
    add a `flow_id` to `FlowNode` when a business keeps more than one order form."""
    rows = session.execute(
        _order_flows(
            WhatsAppFlow.id,
            WhatsAppFlow.tenant_id,
            WhatsAppFlow.meta_flow_id,
            WhatsAppFlow.status,
            WhatsAppFlow.spec,
            WhatsAppFlow.replaced_at,
            WhatsAppFlow.endpoint_mode,
            phone_number_row_id=phone_number_row_id,
            statuses=LISTED_ORDER_FLOW_STATUSES,
        )
    ).all()
    fixed = [r for r in rows if r.endpoint_mode == "none"]
    sendable = [r for r in rows if r.status in SENDABLE_FLOW_STATUSES]
    row = next((r for r in sendable if r.endpoint_mode == "none"), None)
    live = next(
        (
            r
            for r in sendable
            if r.endpoint_mode == "live"
            and r.replaced_at is None
            and fixed
            and r.spec == fixed[0].spec
        ),
        None,
    )
    if live and (live.status == "PUBLISHED" or row is None or row.status != "PUBLISHED"):
        row = live
    if row is None:
        return None
    return OrderFlowRef(row.id, row.tenant_id, row.meta_flow_id, live=row.endpoint_mode == "live")


def list_order_flows(tenant_id: UUID, phone_number_row_id: UUID) -> list[FlowRecord]:
    """For the screens: the number's FIXED order forms in `LISTED_ORDER_FLOW_STATUSES`, newest
    first — the same join and order as `find_order_flow`, so its fixed pick is the first
    sendable one here. The first is the current one."""
    with tenant_session(tenant_id) as session:
        rows = session.scalars(
            _order_flows(
                WhatsAppFlow,
                phone_number_row_id=phone_number_row_id,
                statuses=LISTED_ORDER_FLOW_STATUSES,
            ).where(WhatsAppFlow.endpoint_mode == "none")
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
