"""What Meta says about a WhatsApp Flow's health: the `flows` webhook (m-25362557).

Meta may move a published Flow to `THROTTLED` (it still delivers, at most 10 an hour) or
`BLOCKED` (it no longer delivers) and reports it as a `FLOW_STATUS_CHANGE` event on the
WABA's `flows` field; the same field carries health alerts (`CLIENT_ERROR_RATE`,
`ENDPOINT_*`) and `FLOW_VERSION_EXPIRY_WARNING`. Shapes: `wa_shapes.WAFlowEvent`.

- **The tenant comes from the envelope's WABA id** (`resolve.resolve_waba`), never from the
  payload, exactly like `templates.template_status_handler`; the row is matched by
  `(tenant_id, waba_id, meta_flow_id)`.
- **The explicit status path.** `PostgresFlowStatusRepository.transition` is the worker's
  only write (migration 0199 grants `qualify_webhook_worker` UPDATE on `status, updated_at`
  only). A Flow save never changes a stored status (m-25362553); this does, guarded:
  only to `PUBLISHED`/`THROTTLED`/`BLOCKED`/`DEPRECATED` (a late «created as DRAFT» event
  never rolls a Flow back), never out of `DEPRECATED` (Meta's terminal state), never a
  DRAFT without uploaded JSON (the 0196 CHECK), and only when the status differs — so the
  same event twice transitions once.
- **Stored at once, then checked against Meta** (m-25379655). Meta redelivers for up to 36 h and
  dates a notification by when it was sent, so an old BLOCKED can arrive last and look newest.
  Attempt 1 stores the event's status and reads the Flow; if Meta reports another one or cannot
  be read, the queue retries (about 1 min later) and every later attempt stores only what Meta
  reports then. So a real block shows at once, and an old one redelivered shows until that retry.
  While Meta stays unreadable nothing else is written, and the last attempt settles as is;
  without a usable credential attempt 1's status stays.
- A status is stored only if the row has not changed since before the read (`updated_at`), so
  Qualify's own publish or deprecate wins. Meta is read outside any transaction.
- **The owner's notice is the stored status.** No notice table exists in the app; like a
  template's `rejected_reason` or a promotion's issue, the owner sees what the mirror holds:
  `flow_status_notice(status, name)` is the Spanish line a screen shows while the Flow is
  THROTTLED or BLOCKED, and it disappears when Meta publishes it again. Derived, so it
  cannot be duplicated by a retried event.
- **Alerts** are logged; `flow_alerts` stores the ones about the endpoint and tells the team
  and the owner (m-25379655). One is acted on: when phones cannot get or verify a
  number's public key, the key is uploaded again, once per event
  (`flow_keys.FlowKeyService.reupload_for_alert`, m-25379652). This runs in the intake
  worker, never in Meta's webhook request; a failure retries with the queue's backoff.
  Unlike a status change, it covers EVERY tenant with a number on the WABA, each on its own.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextlib import AbstractContextManager
from datetime import datetime
from typing import TYPE_CHECKING, Final, Literal, Protocol
from uuid import UUID

from pydantic import ValidationError
from qualify_shared.db.webhook import webhook_worker_session
from qualify_shared.social.wa_shapes import (
    FIELD_FLOWS,
    OBJECT_WHATSAPP_BUSINESS_ACCOUNT,
    WAFlowEvent,
)
from sqlalchemy import text
from sqlalchemy.orm import Session

from qualify_api.connections.credential_reader import CredentialNotFound
from qualify_api.webhooks.processor import Handler, Outcome, handler_key
from qualify_api.webhooks.repository import (
    MAX_ATTEMPTS,
    STATUS_AMBIGUOUS,
    STATUS_DEAD,
    STATUS_ORPHAN,
    STATUS_PROCESSED,
    STATUS_UNSUPPORTED,
    ClaimedEvent,
)
from qualify_api.whatsapp.client import WhatsAppApiError
from qualify_api.whatsapp.resolve import PhoneResolution, PhoneResolutionOutcome

if TYPE_CHECKING:
    from qualify_api.whatsapp.flow_alerts import FlowAlerts
    from qualify_api.whatsapp.outbox import ClientFactory

logger = logging.getLogger(__name__)

FLOW_STATUS_HANDLER_KEY: Final = handler_key(OBJECT_WHATSAPP_BUSINESS_ACCOUNT, FIELD_FLOWS)
EVENT_STATUS_CHANGE: Final = "FLOW_STATUS_CHANGE"

#: In total: httpx limits each phase of the request, not their sum, and other customers' messages
#: wait for this worker.
TELL_TEAM_SECONDS: Final = 10.0
#: Per connection of the WABA.
READ_STATUS_SECONDS: Final = 5.0
#: What happened with the alert's own business's public key.
KeyResult = Literal["uploaded", "failed", "missing"]

# What a webhook may move a Flow to; DRAFT only ever comes from creation.
WEBHOOK_TARGET_STATUSES: Final = frozenset({"PUBLISHED", "THROTTLED", "BLOCKED", "DEPRECATED"})

_NOTICES: Final = {
    "THROTTLED": (
        "WhatsApp limitó tu formulario «{name}»: por ahora solo les llega a 10 clientes por "
        "hora; a los demás no les llega. Revisa tus chats y toma ahí los pedidos que falten."
    ),
    "BLOCKED": (
        "WhatsApp bloqueó tu formulario «{name}»: tus clientes ya no pueden abrirlo. "
        "Mientras tanto, los pedidos te llegan al chat para que los tomes tú. "
        "Escríbenos y lo revisamos contigo."
    ),
}


def flow_status_notice(status: str, name: str) -> str | None:
    """The owner-facing line for a Flow Meta slowed down or blocked; None when all is well."""
    template = _NOTICES.get(status)
    if template and name.startswith("Formulario de pedido"):  # don't say it twice
        template = template.replace("tu formulario «{name}»", "tu formulario de pedido")
    return template.format(name=name) if template else None


class FlowStatusRepository(Protocol):
    """The worker side (`qualify_webhook_worker`, BYPASSRLS): the tenant predicate comes from
    the WABA resolution."""

    def last_change(self, *, tenant_id: UUID, waba_id: str, meta_flow_id: str) -> datetime | None:
        """The row's `updated_at`; None when there is no Flow a webhook may move."""
        ...

    def transition(
        self,
        *,
        tenant_id: UUID,
        waba_id: str,
        meta_flow_id: str,
        new_status: str,
        seen: datetime,
    ) -> bool:
        """Whether the status changed. Nothing is written if the row moved after `seen`."""
        ...


SessionFactory = Callable[[], AbstractContextManager[Session]]

# Reads only the columns 0198 + 0199 grant the worker SELECT on.
_MOVABLE = """
     WHERE tenant_id = :tenant_id AND waba_id = :waba_id AND meta_flow_id = :meta_flow_id
       AND status <> 'DEPRECATED' AND json_version IS NOT NULL
"""
_LAST_CHANGE = text(f"SELECT updated_at FROM whatsapp_flows {_MOVABLE}")
_TRANSITION = text(
    f"""
    UPDATE whatsapp_flows SET status = :new_status, updated_at = now()
    {_MOVABLE} AND status <> :new_status AND updated_at = :seen
    RETURNING id
    """
)


class PostgresFlowStatusRepository:
    """The worker door. `session_factory` defaults to `webhook_worker_session`."""

    def __init__(self, session_factory: SessionFactory = webhook_worker_session) -> None:
        self._session = session_factory

    def last_change(self, *, tenant_id: UUID, waba_id: str, meta_flow_id: str) -> datetime | None:
        params = {"tenant_id": tenant_id, "waba_id": waba_id, "meta_flow_id": meta_flow_id}
        with self._session() as session:
            return session.scalar(_LAST_CHANGE, params)

    def transition(
        self,
        *,
        tenant_id: UUID,
        waba_id: str,
        meta_flow_id: str,
        new_status: str,
        seen: datetime,
    ) -> bool:
        if new_status not in WEBHOOK_TARGET_STATUSES:
            return False
        params = {
            "tenant_id": tenant_id,
            "waba_id": waba_id,
            "meta_flow_id": meta_flow_id,
            "new_status": new_status,
            "seen": seen,
        }
        with self._session() as session:
            return bool(session.execute(_TRANSITION, params).all())


WabaResolver = Callable[[str], PhoneResolution]


class StatusReader(Protocol):
    """The Flow's status at Meta now; None when no connection of the WABA may see it. Raises
    when it could not be read this time."""

    def __call__(
        self, *, tenant_id: UUID, waba_id: str, meta_flow_id: str
    ) -> Awaitable[str | None]: ...


async def read_flow_status(
    clients: ClientFactory, *, tenant_id: UUID, connection_ids: list[UUID], meta_flow_id: str
) -> str | None:
    """`StatusReader` over the WABA's connections: the first one that can see the Flow."""
    failure: Exception | None = None
    for connection_id in connection_ids:
        try:
            async with asyncio.timeout(READ_STATUS_SECONDS):
                client = await clients(tenant_id=tenant_id, connection_id=connection_id)
                status = await client.get_flow_status(meta_flow_id)
        except CredentialNotFound:
            continue
        except Exception as exc:  # noqa: BLE001 - raised below if no other connection can read
            if not (isinstance(exc, WhatsAppApiError) and exc.is_auth_error):
                failure = failure or exc
            continue
        if status is not None:
            return status
    if failure is not None:
        raise failure
    return None


class KeyReuploader(Protocol):
    def __call__(self, *, tenant_id: UUID, waba_id: str, event_id: UUID) -> Awaitable[int]: ...


def flow_status_handler(
    *,
    resolve: WabaResolver,
    repo: FlowStatusRepository,
    waba_tenants: Callable[[str], list[UUID]],
    reupload_keys: KeyReuploader,
    alerts: FlowAlerts,
    read_status: StatusReader,
) -> Handler:
    """The `whatsapp_business_account:flows` handler."""

    def _process(
        event: ClaimedEvent,
    ) -> Outcome | tuple[WAFlowEvent, PhoneResolution | None]:
        """The outcome, or the alert (no resolution) or status change to handle."""
        if event.field != FIELD_FLOWS:
            return Outcome(STATUS_UNSUPPORTED)
        try:
            update = WAFlowEvent.model_validate(event.value or {})
        except ValidationError:
            logger.error("whatsapp flows webhook: event=%s value off-contract", event.id)
            return Outcome(STATUS_DEAD, "contract_violation")

        if update.event != EVENT_STATUS_CHANGE:
            logger.warning(
                "whatsapp flows webhook: event=%s waba_id=%s flow_id=%s alert=%s state=%s "
                "threshold=%s",
                event.id,
                event.entry_id,
                update.flow_id,
                update.event,
                update.alert_state,
                update.threshold,
            )
            return update, None
        if not update.flow_id or not update.new_status:
            logger.error("whatsapp flows webhook: event=%s status change without ids", event.id)
            return Outcome(STATUS_DEAD, "contract_violation")

        resolution = resolve(event.entry_id)
        if resolution.outcome is PhoneResolutionOutcome.AMBIGUOUS:
            logger.warning(
                "whatsapp flows webhook: event=%s waba_id=%s spans tenants — not applied",
                event.id,
                event.entry_id,
            )
            return Outcome(STATUS_AMBIGUOUS)
        if resolution.outcome is not PhoneResolutionOutcome.RESOLVED:
            logger.warning(
                "whatsapp flows webhook: event=%s no connected number for waba_id=%s",
                event.id,
                event.entry_id,
            )
            return Outcome(STATUS_ORPHAN)
        return update, resolution

    async def handle(event: ClaimedEvent) -> Outcome:
        result = await asyncio.to_thread(_process, event)
        if isinstance(result, Outcome):
            return result
        update, resolution = result
        if resolution is None:
            return await _handle_alert(event, update)
        return await _handle_status(event, update, resolution)

    async def _handle_status(
        event: ClaimedEvent, update: WAFlowEvent, resolution: PhoneResolution
    ) -> Outcome:
        assert resolution.tenant_id and update.flow_id and update.new_status
        flow = {
            "tenant_id": resolution.tenant_id,
            "waba_id": event.entry_id,
            "meta_flow_id": update.flow_id,
        }
        seen = await asyncio.to_thread(repo.last_change, **flow)
        if seen is None:
            return Outcome(STATUS_PROCESSED)

        async def store(status: str) -> None:
            changed = await asyncio.to_thread(repo.transition, **flow, new_status=status, seen=seen)
            if not changed and await asyncio.to_thread(repo.last_change, **flow) not in (
                seen,
                None,
            ):
                raise RuntimeError("the Flow changed meanwhile")  # the retry reads Meta
            logger.info(
                "whatsapp flows webhook: event=%s attempt=%d tenant=%s flow_id=%s stored=%s "
                "changed=%s",
                event.id,
                event.attempts,
                resolution.tenant_id,
                update.flow_id,
                status,
                changed,
            )

        first = event.attempts <= 1
        if first:
            await store(update.new_status)
        try:
            at_meta = await read_status(**flow)
        except Exception as exc:
            if event.attempts < MAX_ATTEMPTS:
                raise
            logger.error(
                "whatsapp flows webhook: event=%s tenant=%s flow_id=%s Meta never readable (%s): "
                "status left as stored",
                event.id,
                resolution.tenant_id,
                update.flow_id,
                type(exc).__name__,
            )
            return Outcome(STATUS_PROCESSED, "flow_status_unreadable")
        if at_meta is None:
            logger.warning(
                "whatsapp flows webhook: event=%s tenant=%s flow_id=%s no connection can read "
                "the status: left as stored",
                event.id,
                resolution.tenant_id,
                update.flow_id,
            )
        elif not first:
            await store(at_meta)
        elif at_meta != update.new_status:
            # Either the event is old or Meta's read lags: the retry settles it.
            raise RuntimeError("Meta reports another status")
        return Outcome(STATUS_PROCESSED)

    async def _handle_alert(event: ClaimedEvent, update: WAFlowEvent) -> Outcome:
        alert = await asyncio.to_thread(alerts.record, event, update)
        about_key = update.public_key_alert()
        tenants = await asyncio.to_thread(waba_tenants, event.entry_id) if about_key else []
        failure: Exception | None = None
        key_result: KeyResult | None = "missing" if about_key else None
        for tenant_id in tenants:
            try:
                count = await reupload_keys(
                    tenant_id=tenant_id, waba_id=event.entry_id, event_id=event.id
                )
            except Exception as exc:  # noqa: BLE001 - re-raised below, after the other tenants
                failure = failure or exc
                if alert is not None and alert.tenant_id == tenant_id:
                    key_result = "failed"
                continue
            if alert is not None and alert.tenant_id == tenant_id and count:
                key_result = "uploaded"
            logger.warning(
                "whatsapp flows webhook: event=%s tenant=%s public keys uploaded for it=%d",
                event.id,
                tenant_id,
                count,
            )
        if alert is not None:
            try:
                told = await asyncio.wait_for(
                    asyncio.to_thread(alerts.tell_team, alert, key=key_result), TELL_TEAM_SECONDS
                )
            except TimeoutError:  # the thread may still finish, and marks the alert if it does
                told = False
            if not told:
                failure = failure or RuntimeError("the team's channel did not take the alert")
        if failure is not None:
            # The queue retries; what this event already uploaded or sent is skipped.
            raise failure
        return Outcome(STATUS_ORPHAN if about_key and not tenants else STATUS_PROCESSED)

    return handle


def production_flow_status_handler() -> Handler:
    from qualify_api.whatsapp.flow_alerts import FlowAlerts  # noqa: PLC0415
    from qualify_api.whatsapp.flow_keys import production_flow_key_service  # noqa: PLC0415
    from qualify_api.whatsapp.resolve import (  # noqa: PLC0415
        connections_of_waba,
        resolve_waba,
        tenants_of_waba,
    )

    async def reupload_keys(*, tenant_id: UUID, waba_id: str, event_id: UUID) -> int:
        # Built per alert, so the intake worker starts without Meta settings.
        return await production_flow_key_service().reupload_for_alert(
            tenant_id=tenant_id, waba_id=waba_id, event_id=event_id
        )

    async def read_status(*, tenant_id: UUID, waba_id: str, meta_flow_id: str) -> str | None:
        from qualify_api.config import MetaOAuthSettings  # noqa: PLC0415
        from qualify_api.connections.crypto import DevEncryptor  # noqa: PLC0415
        from qualify_api.whatsapp.outbox import ResolverClientFactory  # noqa: PLC0415

        return await read_flow_status(
            ResolverClientFactory(MetaOAuthSettings.from_env(), DevEncryptor()),
            tenant_id=tenant_id,
            connection_ids=await asyncio.to_thread(connections_of_waba, tenant_id, waba_id),
            meta_flow_id=meta_flow_id,
        )

    return flow_status_handler(
        resolve=resolve_waba,
        repo=PostgresFlowStatusRepository(),
        waba_tenants=tenants_of_waba,
        reupload_keys=reupload_keys,
        alerts=FlowAlerts(),
        read_status=read_status,
    )


__all__ = [
    "FLOW_STATUS_HANDLER_KEY",
    "WEBHOOK_TARGET_STATUSES",
    "FlowStatusRepository",
    "PostgresFlowStatusRepository",
    "flow_status_handler",
    "flow_status_notice",
    "read_flow_status",
    "production_flow_status_handler",
]
