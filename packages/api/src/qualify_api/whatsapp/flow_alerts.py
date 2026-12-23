"""Meta's warnings about a live Flow's endpoint: stored, and told to the team and the owner
(m-25379655, `docs/diseno-whatsapp-flows-produccion.md` §3.6).

- **Stored** (`whatsapp_flow_alerts`, 0212): every `ENDPOINT_*` alert, every alert about the
  number's public key and every `CLIENT_ERROR_RATE` recovery (it ends a key alert), one row per
  webhook event. The business is the owner of the Flow row
  that matches the event's WABA and Flow id; an alert about an unknown Flow is only logged.
- **The team** (`support.webhook.production_channel`) hears of an error rate of 10 % or more,
  availability under 90 %, a p90 latency of 5 s or more, and any public-key alert. An alert with
  no readable number also counts: the payload has not been seen live.
- **The owner** sees `live_form_notice` in the menu editor while customers get the live form
  and its error rate or availability is that bad. Derived from the rows, like
  `flow_status_notice`, so nothing can be sent twice. Slowness alone is not shown.
- **One message per incident**: a Flow's alert is not sent again within `QUIET` unless it is
  worse, or the metric went back under the notifying level in between (a new incident).
- **Recovery** is matched by threshold: back under 50 % does not end an alert for 10 %. An alert
  that recovered before it could be sent is not sent.
  shortcut: ordered by `entry[].time`, when Meta SENT the notification, and Meta has no alert state
  to read. An activation it redelivers after the recovery looks like a new incident: one extra
  message, and the owner's notice for up to `OWNER_NOTICE_FOR`. Revisit if it is seen live.
- Sending happens after the row is committed; a failed one is left to the webhook queue's
  retries, and no other is tried for `CHANNEL_PAUSE_SECONDS`, so a slow channel holds up the
  customers' messages once. A crash between sending and marking may repeat a message once.
"""

from __future__ import annotations

import logging
import time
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
from qualify_api.whatsapp.flow_status import KeyResult, flow_status_notice
from qualify_api.whatsapp.flows import find_order_flow
from qualify_api.whatsapp.models import WhatsAppFlow

logger = logging.getLogger(__name__)

ERROR_RATE: Final = "ENDPOINT_ERROR_RATE"
LATENCY: Final = "ENDPOINT_LATENCY"
AVAILABILITY: Final = "ENDPOINT_AVAILABILITY"
CLIENT_ERROR_RATE: Final = "CLIENT_ERROR_RATE"
#: Notify from, and worse from: percent, and milliseconds of p90 latency (Meta's thresholds).
_LEVELS: Final = {LATENCY: (5000, 7000)}
_ERROR_LEVELS: Final = (10, 50)

QUIET: Final = timedelta(hours=6)
#: Shorter than the queue's first retry (1 min).
CHANNEL_PAUSE_SECONDS: Final = 30.0
#: The owner's notice ends by itself if Meta's recovery event never arrives.
OWNER_NOTICE_FOR: Final = timedelta(hours=24)
OWNER_NOTICE: Final = (
    "Tu formulario de pedido está fallando: a algunos clientes no les abre o no pueden terminar "
    "el pedido. Mientras tanto, revisa tus chats y toma ahí esos pedidos. Nosotros nos encargamos "
    "del formulario; no tienes que cambiar nada en tu menú."
)


def severity(update: WAFlowEvent) -> int:
    """0 = store only (a recovery too), 1 = notify, 2 = worse."""
    if update.recovered():
        return 0
    numbers = [n for n in (update.threshold, update.metric()) if n is not None]
    if update.event == AVAILABILITY or not numbers:  # availability alerts only under 90 %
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
    owner_sees_it: bool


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


def _level(row: str) -> str:
    """SQL: the threshold under which this row's incident is over."""
    return (
        f"CASE WHEN {row}.public_key THEN {row}.threshold "
        f"WHEN {row}.alert_type = '{LATENCY}' THEN {_LEVELS[LATENCY][0]} "
        f"WHEN {row}.alert_type = '{AVAILABILITY}' THEN 90 ELSE {_ERROR_LEVELS[0]} END"
    )


def _recovery(row: str, under: str) -> str:
    """SQL: Meta later said this row's metric is back past `under` (no threshold = past all)."""
    return (
        f"SELECT 1 FROM whatsapp_flow_alerts r WHERE r.flow_id = {row}.flow_id "
        f"AND r.alert_type = {row}.alert_type AND NOT r.active "
        f"AND r.occurred_at >= {row}.occurred_at "
        f"AND (r.threshold IS NULL OR r.threshold <= {under})"
    )


# GREATEST ignores NULL. An alert for 5 % that already measured more ends under 10 %.
_RECOVERED = _recovery("a", f"GREATEST(a.threshold, {_level('a')})")
# The alert to send: not sent yet, still going, and not covered by a recent message about the
# same incident.
_TO_SEND = text(
    f"""
    SELECT a.id, a.tenant_id, a.flow_id, f.phone_number_row_id
      FROM whatsapp_flow_alerts a JOIN whatsapp_flows f ON f.id = a.flow_id
     WHERE a.source_event_id = :event_id AND a.active AND a.operator_notified_at IS NULL
       AND (a.severity >= 1 OR a.public_key)
       AND NOT EXISTS ({_RECOVERED})
       AND NOT EXISTS (
            SELECT 1 FROM whatsapp_flow_alerts told
             WHERE told.flow_id = a.flow_id AND told.alert_type = a.alert_type
               AND told.severity >= a.severity AND (told.public_key OR NOT a.public_key)
               AND told.operator_notified_at > :quiet_since
               AND NOT EXISTS (
                    {_recovery("told", _level("told"))} AND r.occurred_at <= a.occurred_at))
    """
)
_TOLD = text("UPDATE whatsapp_flow_alerts SET operator_notified_at = :now WHERE id = :id")
_FAILING = text(
    f"""
    SELECT EXISTS (
        SELECT 1 FROM whatsapp_flow_alerts a
         WHERE a.flow_id = :flow_id AND a.active AND a.severity >= 1
           AND a.alert_type IN ('ENDPOINT_ERROR_RATE', 'ENDPOINT_AVAILABILITY')
           AND a.occurred_at > :since
           AND NOT EXISTS ({_RECOVERED}))
    """
)


def _number(value: float) -> str:
    """5200 -> «5.200», 14.28 -> «14,28»."""
    return f"{round(value, 2):,}".removesuffix(".0").translate(str.maketrans(",.", ".,"))


def _what_happens(update: WAFlowEvent) -> str:
    value = update.metric()
    if value is None:
        return "WhatsApp reportó fallas sin decir cuántas"
    if update.event == LATENCY:
        said, limit, unit = f"tarda {_number(value)} ms en responder", "desde", "ms"
    elif update.event == AVAILABILITY:
        said, limit, unit = (
            f"responde solo el {_number(value)} % de las veces",
            "por debajo de",
            "%",
        )
    else:
        said, limit, unit = f"falla el {_number(value)} % de las veces", "desde", "%"
    if update.threshold is None:
        return said
    return f"{said} (avisa {limit} {_number(update.threshold)} {unit})"


_KEY_LINES: Final = {
    "uploaded": "Qualify ya volvió a subir la clave.",
    "failed": "Qualify no pudo volver a subir la clave; lo reintenta solo unas horas.",
    "missing": "No encontramos ninguna clave para volver a subir: hay que revisarlo a mano.",
}


def operator_message(alert: FlowAlert, *, key: KeyResult | None) -> str:
    """For the team's channel: ids and numbers only. The business goes by its id: the worker's
    role cannot read its name. `key` is None when the alert is not about the public key."""
    update = alert.update
    lines = [
        # «Deploy»: the keyword the Qualify-devs bot may filter by (as `infra_watch`).
        "[Deploy] Formulario de WhatsApp con fallas",
        f"Negocio: {alert.tenant_id}",
        f"Qué pasa: {_what_happens(update)}",
    ]
    if key is not None:
        lines.append(
            "Los teléfonos no pueden leer o verificar la clave pública del número. "
            + _KEY_LINES[key]
        )
    lines += [
        f"Flow: {alert.meta_flow_id} · {update.event}",
        "Qué hacer: revisar los errores del formulario en vivo en los registros.",
    ]
    if alert.owner_sees_it:
        lines.append("El dueño ve un aviso en su menú.")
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
        self._paused_until = 0.0

    def record(self, event: ClaimedEvent, update: WAFlowEvent) -> FlowAlert | None:
        """Store the alert once per event; returns it when the team must be told."""
        public_key = update.public_key_alert()
        recovery = update.event == CLIENT_ERROR_RATE and update.recovered()
        if not update.flow_id or not (
            update.event.startswith("ENDPOINT_") or public_key or recovery
        ):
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
            if row is None:
                return None
            sent = row.phone_number_row_id and find_order_flow(
                session, phone_number_row_id=row.phone_number_row_id
            )
            owner_sees_it = bool(sent and sent.id == row.flow_id and _failing(session, sent.id))
        return FlowAlert(row.id, row.tenant_id, update.flow_id, update, owner_sees_it)

    def tell_team(self, alert: FlowAlert, *, key: KeyResult | None) -> bool:
        """Outside any transaction. False = try again later."""
        channel = self._channel()
        if channel is None:
            logger.warning("whatsapp.flows.alert_not_sent: no team channel configured")
            return True  # nothing to retry; the alert is stored
        now = time.monotonic()
        if now < self._paused_until:
            return False
        self._paused_until = now + CHANNEL_PAUSE_SECONDS  # until it answers
        if not channel.send(operator_message(alert, key=key)):
            return False
        self._paused_until = 0.0
        with self._session() as session:
            session.execute(_TOLD, {"now": self._clock(), "id": alert.id})
        return True


def _failing(session: Session, flow_id: UUID) -> bool:
    since = datetime.now(UTC) - OWNER_NOTICE_FOR
    return bool(session.scalar(_FAILING, {"flow_id": flow_id, "since": since}))


def live_form_notice(tenant_id: UUID, phone_number_row_id: UUID) -> str | None:
    """The owner's warning about the live form this number's menu sends, "" when it is fine.
    None when the menu does not send a live form: the fixed one's own notice applies."""
    with tenant_session(tenant_id) as session:
        ref = find_order_flow(session, phone_number_row_id=phone_number_row_id)
        if ref is None or not ref.live:
            return None
        status = session.scalar(select(WhatsAppFlow.status).where(WhatsAppFlow.id == ref.id))
        if status != "BLOCKED" and _failing(session, ref.id):
            return OWNER_NOTICE
    return flow_status_notice(status or "", "Formulario de pedido") or ""


__all__ = ["FlowAlert", "FlowAlerts", "live_form_notice", "operator_message", "severity"]
