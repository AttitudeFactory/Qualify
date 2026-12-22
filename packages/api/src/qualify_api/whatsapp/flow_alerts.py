"""Meta's warnings about a live Flow's endpoint: stored, and told to the team and the owner
(m-25379655, `docs/diseno-whatsapp-flows-produccion.md` §3.6).

- **Stored** (`whatsapp_flow_alerts`, 0212): every `ENDPOINT_*` alert and every alert about the
  number's public key, one row per webhook event. The business is the owner of the Flow row
  that matches the event's WABA and Flow id; an alert about an unknown Flow is only logged.
- **The team** (`support.webhook.production_channel`) hears of an error rate of 10 % or more,
  availability under 90 %, a p90 latency of 5 s or more, and any public-key alert. An alert with
  no readable number also counts: the payload has not been seen live.
- **The owner** sees `live_form_notice` in the menu editor while customers get the live form
  and its error rate or availability is that bad. Derived from the rows, like
  `flow_status_notice`, so nothing can be sent twice. Slowness alone is not shown.
- **One message per incident**: a Flow's alert is not sent again within `QUIET` unless it is
  worse. Sending happens after the row is committed; a failed one is left to the webhook queue's
  retries. A crash between sending and marking may repeat a message once.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final
from uuid import UUID

from qualify_shared.db.session import tenant_session
from qualify_shared.db.webhook import webhook_worker_session
from qualify_shared.social.wa_shapes import WAFlowEvent
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from qualify_api.support.webhook import TeamChannel, production_channel
from qualify_api.webhooks.processor import _sent_at
from qualify_api.webhooks.repository import ClaimedEvent
from qualify_api.whatsapp.flow_status import flow_status_notice
from qualify_api.whatsapp.flows import find_order_flow
from qualify_api.whatsapp.models import WhatsAppFlow

logger = logging.getLogger(__name__)

ERROR_RATE: Final = "ENDPOINT_ERROR_RATE"
LATENCY: Final = "ENDPOINT_LATENCY"
AVAILABILITY: Final = "ENDPOINT_AVAILABILITY"
#: Notify from, and worse from: percent, and milliseconds of p90 latency (Meta's thresholds).
_LEVELS: Final = {LATENCY: (5000, 7000)}
_ERROR_LEVELS: Final = (10, 50)

QUIET: Final = timedelta(hours=6)
#: The owner's notice ends by itself if Meta's recovery event never arrives.
OWNER_NOTICE_FOR: Final = timedelta(hours=24)
OWNER_NOTICE: Final = (
    "Tu formulario de pedido está fallando: a algunos clientes no les abre o no pueden terminar "
    "el pedido. Nosotros lo revisamos. Mientras tanto, si un cliente te avisa, toma su pedido "
    "en el chat."
)


def severity(update: WAFlowEvent) -> int:
    """0 = store only, 1 = notify, 2 = worse. For a recovery, the level it leaves behind."""
    if update.event == AVAILABILITY:
        return 1  # its only threshold: under 90 %
    numbers = [n for n in (update.threshold, update.metric()) if n is not None]
    if update.recovered():
        # The metric is already lower; no threshold = recovered from everything.
        numbers = [update.threshold or 0]
    elif not numbers:
        return 1
    notify, worse = _LEVELS.get(update.event, _ERROR_LEVELS)
    return (max(numbers) >= notify) + (max(numbers) >= worse)


@dataclass(frozen=True)
class FlowAlert:
    """A stored alert the team has not been told about."""

    id: UUID
    tenant_id: UUID
    meta_flow_id: str
    update: WAFlowEvent


_STORE = text(
    """
    INSERT INTO whatsapp_flow_alerts
        (tenant_id, flow_id, source_event_id, alert_type, active, public_key, severity,
         threshold, value, occurred_at)
    SELECT tenant_id, id, :event_id, :alert_type, :active, :public_key, :severity,
           :threshold, :value, :occurred_at
      FROM whatsapp_flows WHERE waba_id = :waba_id AND meta_flow_id = :meta_flow_id
    ON CONFLICT (source_event_id) DO NOTHING
    """
)
# The alert to send: not sent yet, and no recent message already covered it.
_TO_SEND = text(
    """
    SELECT a.id, a.tenant_id FROM whatsapp_flow_alerts a
     WHERE a.source_event_id = :event_id AND a.active AND a.operator_notified_at IS NULL
       AND (a.severity >= 1 OR a.public_key)
       AND NOT EXISTS (
            SELECT 1 FROM whatsapp_flow_alerts told
             WHERE told.flow_id = a.flow_id AND told.alert_type = a.alert_type
               AND told.severity >= a.severity AND (told.public_key OR NOT a.public_key)
               AND told.operator_notified_at > :quiet_since)
    """
)
_TOLD = text("UPDATE whatsapp_flow_alerts SET operator_notified_at = :now WHERE id = :id")
_FAILING = text(
    """
    SELECT EXISTS (
        SELECT 1 FROM whatsapp_flow_alerts a
         WHERE a.flow_id = :flow_id AND a.active AND a.severity >= 1
           AND a.alert_type IN ('ENDPOINT_ERROR_RATE', 'ENDPOINT_AVAILABILITY')
           AND a.occurred_at > :since
           AND NOT EXISTS (
                SELECT 1 FROM whatsapp_flow_alerts r
                 WHERE r.flow_id = a.flow_id AND r.alert_type = a.alert_type AND NOT r.active
                   AND r.severity <= a.severity AND r.occurred_at >= a.occurred_at))
    """
)


def _number(value: float | None, alert_type: str) -> str:
    if value is None:
        return "sin dato"
    unit = "ms" if alert_type == LATENCY else "%"
    return f"{value:g} {unit}".replace(".", ",")


def operator_message(alert: FlowAlert, *, key_uploaded: bool | None) -> str:
    """For the team's channel: ids and numbers only. `key_uploaded` is None when the alert is
    not about the public key."""
    update = alert.update
    lines = [
        # «Deploy»: the keyword the Qualify-devs bot may filter by (as `infra_watch`).
        "[Deploy] Formulario de WhatsApp con fallas",
        f"Negocio (tenant): {alert.tenant_id}",
        f"Flow: {alert.meta_flow_id}",
        f"Alerta: {update.event} · {_number(update.metric(), update.event)} "
        f"(umbral {_number(update.threshold, update.event)})",
    ]
    if key_uploaded is not None:
        lines.append(
            "Los teléfonos no pueden leer o verificar la clave pública del número. "
            + (
                "Qualify ya volvió a subir las que tiene."
                if key_uploaded
                else "Qualify no pudo volver a subirla; lo reintenta solo unas horas."
            )
        )
    lines.append("Si sigue así, WhatsApp puede limitar o bloquear el formulario.")
    return "\n".join(lines)


class FlowAlerts:
    """The webhook worker's side."""

    def __init__(
        self,
        session_factory: Callable[[], AbstractContextManager[Session]] = webhook_worker_session,
        channel: Callable[[], TeamChannel | None] = production_channel,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._session = session_factory
        self._channel = channel
        self._clock = clock

    def record(self, event: ClaimedEvent, update: WAFlowEvent) -> FlowAlert | None:
        """Store the alert once per event; returns it when the team must be told."""
        public_key = update.public_key_alert()
        if not update.flow_id or not (update.event.startswith("ENDPOINT_") or public_key):
            return None
        now = self._clock()
        with self._session() as session:
            session.execute(
                _STORE,
                {
                    "event_id": event.id,
                    "waba_id": event.entry_id,
                    "meta_flow_id": update.flow_id,
                    "alert_type": update.event,
                    "active": not update.recovered(),
                    "public_key": public_key,
                    "severity": severity(update),
                    "threshold": update.threshold,
                    "value": update.metric(),
                    "occurred_at": _sent_at(event.entry_time) or now,
                },
            )
            row = session.execute(
                _TO_SEND, {"event_id": event.id, "quiet_since": now - QUIET}
            ).first()
        return None if row is None else FlowAlert(row.id, row.tenant_id, update.flow_id, update)

    def tell_team(self, alert: FlowAlert, *, key_uploaded: bool | None) -> bool:
        """Outside any transaction. False = try again later."""
        channel = self._channel()
        if channel is None:
            logger.warning("whatsapp.flows.alert_not_sent: no team channel configured")
            return True  # nothing to retry; the alert is stored
        if not channel.send(operator_message(alert, key_uploaded=key_uploaded)):
            return False
        with self._session() as session:
            session.execute(_TOLD, {"now": self._clock(), "id": alert.id})
        return True


def live_form_notice(tenant_id: UUID, phone_number_row_id: UUID) -> str | None:
    """The owner's warning about the live form this number's menu sends, "" when it is fine.
    None when the menu does not send a live form: the fixed one's own notice applies."""
    with tenant_session(tenant_id) as session:
        ref = find_order_flow(session, phone_number_row_id=phone_number_row_id)
        if ref is None or not ref.live:
            return None
        status = session.scalar(select(WhatsAppFlow.status).where(WhatsAppFlow.id == ref.id))
        failing = session.scalar(
            _FAILING, {"flow_id": ref.id, "since": datetime.now(UTC) - OWNER_NOTICE_FOR}
        )
    notice = flow_status_notice(status or "", "Formulario de pedido")
    return notice or (OWNER_NOTICE if failing else "")


__all__ = ["FlowAlert", "FlowAlerts", "live_form_notice", "operator_message", "severity"]
