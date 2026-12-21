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
- **The owner's notice is the stored status.** No notice table exists in the app; like a
  template's `rejected_reason` or a promotion's issue, the owner sees what the mirror holds:
  `flow_status_notice(status, name)` is the Spanish line a screen shows while the Flow is
  THROTTLED or BLOCKED, and it disappears when Meta publishes it again. Derived, so it
  cannot be duplicated by a retried event.
- **Alerts are logged, not stored:** nothing consumes them yet (our Flows have no endpoint).

shortcut: no ordering guard — the event carries no per-Flow sequence, so the last event
processed wins (Meta retries for days); a `GET /{FLOW_ID}` re-read is the repair if a
reordered retry ever leaves the mirror stale.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Final, Protocol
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

from qualify_api.webhooks.processor import Handler, Outcome, handler_key
from qualify_api.webhooks.repository import (
    STATUS_AMBIGUOUS,
    STATUS_DEAD,
    STATUS_ORPHAN,
    STATUS_PROCESSED,
    STATUS_UNSUPPORTED,
    ClaimedEvent,
)
from qualify_api.whatsapp.flows import SENDABLE_FLOW_STATUSES
from qualify_api.whatsapp.resolve import PhoneResolution, PhoneResolutionOutcome

logger = logging.getLogger(__name__)

FLOW_STATUS_HANDLER_KEY: Final = handler_key(OBJECT_WHATSAPP_BUSINESS_ACCOUNT, FIELD_FLOWS)
EVENT_STATUS_CHANGE: Final = "FLOW_STATUS_CHANGE"

# What a webhook may move a Flow to; DRAFT only ever comes from creation.
WEBHOOK_TARGET_STATUSES: Final = frozenset({"PUBLISHED", "THROTTLED", "BLOCKED", "DEPRECATED"})

_NOTICES: Final = {
    "THROTTLED": (
        "WhatsApp limitó tu formulario «{name}»: por ahora solo se puede enviar "
        "a 10 clientes por hora. Sigue funcionando, pero más lento. No tienes que hacer nada."
    ),
    "BLOCKED": (
        "WhatsApp bloqueó tu formulario «{name}»: tus clientes ya no pueden abrirlo. "
        "Mientras tanto, los pedidos te llegan al chat para que los tomes tú. "
        "Escríbenos por WhatsApp y lo revisamos contigo."
    ),
}


def is_flow_usable(status: str) -> bool:
    """Whether a Flow in this status can still be offered to a customer (a menu skips it
    otherwise). THROTTLED still delivers, up to 10 an hour."""
    return status in SENDABLE_FLOW_STATUSES


def flow_status_notice(status: str, name: str) -> str | None:
    """The owner-facing line for a Flow Meta slowed down or blocked; None when all is well."""
    template = _NOTICES.get(status)
    return template.format(name=name) if template else None


class FlowStatusRepository(Protocol):
    """The worker side (`qualify_webhook_worker`, BYPASSRLS): the tenant predicate comes from
    the WABA resolution. Returns whether the status actually changed."""

    def transition(
        self, *, tenant_id: UUID, waba_id: str, meta_flow_id: str, new_status: str
    ) -> bool: ...


SessionFactory = Callable[[], AbstractContextManager[Session]]

# Reads only the columns 0198 + 0199 grant the worker SELECT on.
_TRANSITION = text(
    """
    UPDATE whatsapp_flows SET status = :new_status, updated_at = now()
     WHERE tenant_id = :tenant_id AND waba_id = :waba_id AND meta_flow_id = :meta_flow_id
       AND status <> :new_status AND status <> 'DEPRECATED'
       AND json_version IS NOT NULL
    RETURNING id
    """
)


class PostgresFlowStatusRepository:
    """The worker door. `session_factory` defaults to `webhook_worker_session`."""

    def __init__(self, session_factory: SessionFactory = webhook_worker_session) -> None:
        self._session = session_factory

    def transition(
        self, *, tenant_id: UUID, waba_id: str, meta_flow_id: str, new_status: str
    ) -> bool:
        if new_status not in WEBHOOK_TARGET_STATUSES:
            return False
        params = {
            "tenant_id": tenant_id,
            "waba_id": waba_id,
            "meta_flow_id": meta_flow_id,
            "new_status": new_status,
        }
        with self._session() as session:
            return bool(session.execute(_TRANSITION, params).all())


WabaResolver = Callable[[str], PhoneResolution]


def flow_status_handler(*, resolve: WabaResolver, repo: FlowStatusRepository) -> Handler:
    """The `whatsapp_business_account:flows` handler."""

    def _process(event: ClaimedEvent) -> Outcome:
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
            return Outcome(STATUS_PROCESSED)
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
        return await asyncio.to_thread(_process, event)

    return handle


def production_flow_status_handler() -> Handler:
    from qualify_api.whatsapp.resolve import resolve_waba  # noqa: PLC0415

    return flow_status_handler(resolve=resolve_waba, repo=PostgresFlowStatusRepository())


__all__ = [
    "FLOW_STATUS_HANDLER_KEY",
    "WEBHOOK_TARGET_STATUSES",
    "FlowStatusRepository",
    "PostgresFlowStatusRepository",
    "flow_status_handler",
    "flow_status_notice",
    "is_flow_usable",
    "production_flow_status_handler",
]
