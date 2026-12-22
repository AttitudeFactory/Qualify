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
  never rolls a Flow back), never older than the last one applied (`status_event_at`, 0212,
  Meta's `entry[].time`), never out of `DEPRECATED` (Meta's terminal state), never a
  DRAFT without uploaded JSON (the 0196 CHECK), and only when the status differs — so the
  same event twice transitions once.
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

from qualify_api.webhooks.processor import Handler, Outcome, _sent_at, handler_key
from qualify_api.webhooks.repository import (
    STATUS_AMBIGUOUS,
    STATUS_DEAD,
    STATUS_ORPHAN,
    STATUS_PROCESSED,
    STATUS_UNSUPPORTED,
    ClaimedEvent,
)
from qualify_api.whatsapp.resolve import PhoneResolution, PhoneResolutionOutcome

if TYPE_CHECKING:
    from qualify_api.whatsapp.flow_alerts import FlowAlerts

logger = logging.getLogger(__name__)

FLOW_STATUS_HANDLER_KEY: Final = handler_key(OBJECT_WHATSAPP_BUSINESS_ACCOUNT, FIELD_FLOWS)
EVENT_STATUS_CHANGE: Final = "FLOW_STATUS_CHANGE"

#: In total: httpx limits each phase of the request, not their sum, and other customers' messages
#: wait for this worker.
TELL_TEAM_SECONDS: Final = 10.0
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
    the WABA resolution. Returns whether the status actually changed."""

    def transition(
        self,
        *,
        tenant_id: UUID,
        waba_id: str,
        meta_flow_id: str,
        new_status: str,
        sent_at: datetime | None,
    ) -> bool: ...


SessionFactory = Callable[[], AbstractContextManager[Session]]

# Reads only the columns 0198 + 0199 grant the worker SELECT on.
# The event's time is kept even when the status is already the same.
_TRANSITION = text(
    """
    WITH flow AS (
        SELECT id, status FROM whatsapp_flows
         WHERE tenant_id = :tenant_id AND waba_id = :waba_id AND meta_flow_id = :meta_flow_id
           AND status <> 'DEPRECATED' AND json_version IS NOT NULL
           AND (status_event_at IS NULL OR CAST(:sent_at AS timestamptz) IS NULL
                OR status_event_at <= :sent_at)
           FOR UPDATE)
    UPDATE whatsapp_flows f
       SET status = :new_status,
           status_event_at = COALESCE(:sent_at, f.status_event_at),
           updated_at = CASE WHEN flow.status <> :new_status THEN now() ELSE f.updated_at END
      FROM flow WHERE f.id = flow.id
    RETURNING flow.status <> :new_status AS changed
    """
)


class PostgresFlowStatusRepository:
    """The worker door. `session_factory` defaults to `webhook_worker_session`."""

    def __init__(self, session_factory: SessionFactory = webhook_worker_session) -> None:
        self._session = session_factory

    def transition(
        self,
        *,
        tenant_id: UUID,
        waba_id: str,
        meta_flow_id: str,
        new_status: str,
        sent_at: datetime | None,
    ) -> bool:
        if new_status not in WEBHOOK_TARGET_STATUSES:
            return False
        params = {
            "tenant_id": tenant_id,
            "waba_id": waba_id,
            "meta_flow_id": meta_flow_id,
            "new_status": new_status,
            "sent_at": sent_at,
        }
        with self._session() as session:
            return bool(session.scalar(_TRANSITION, params))


WabaResolver = Callable[[str], PhoneResolution]


class KeyReuploader(Protocol):
    def __call__(self, *, tenant_id: UUID, waba_id: str, event_id: UUID) -> Awaitable[int]: ...


def flow_status_handler(
    *,
    resolve: WabaResolver,
    repo: FlowStatusRepository,
    waba_tenants: Callable[[str], list[UUID]],
    reupload_keys: KeyReuploader,
    alerts: FlowAlerts,
) -> Handler:
    """The `whatsapp_business_account:flows` handler."""

    def _process(event: ClaimedEvent) -> Outcome | WAFlowEvent:
        """The outcome, or the alert `_handle_alert` takes from here."""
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
            return update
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
        assert resolution.tenant_id is not None

        changed = repo.transition(
            tenant_id=resolution.tenant_id,
            waba_id=event.entry_id,
            meta_flow_id=update.flow_id,
            new_status=update.new_status,
            sent_at=_sent_at(event.entry_time),
        )
        logger.info(
            "whatsapp flows webhook: tenant=%s flow_id=%s %s->%s changed=%s",
            resolution.tenant_id,
            update.flow_id,
            update.old_status,
            update.new_status,
            changed,
        )
        return Outcome(STATUS_PROCESSED)

    async def handle(event: ClaimedEvent) -> Outcome:
        result = await asyncio.to_thread(_process, event)
        return result if isinstance(result, Outcome) else await _handle_alert(event, result)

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
    from qualify_api.whatsapp.resolve import resolve_waba, tenants_of_waba  # noqa: PLC0415

    async def reupload_keys(*, tenant_id: UUID, waba_id: str, event_id: UUID) -> int:
        # Built per alert, so the intake worker starts without Meta settings.
        return await production_flow_key_service().reupload_for_alert(
            tenant_id=tenant_id, waba_id=waba_id, event_id=event_id
        )

    return flow_status_handler(
        resolve=resolve_waba,
        repo=PostgresFlowStatusRepository(),
        waba_tenants=tenants_of_waba,
        reupload_keys=reupload_keys,
        alerts=FlowAlerts(),
    )


__all__ = [
    "FLOW_STATUS_HANDLER_KEY",
    "WEBHOOK_TARGET_STATUSES",
    "FlowStatusRepository",
    "PostgresFlowStatusRepository",
    "flow_status_handler",
    "flow_status_notice",
    "production_flow_status_handler",
]
