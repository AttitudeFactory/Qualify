"""m-25379655: how bad an endpoint alert is, and what the team reads."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import httpx
import pytest
from qualify_shared.social.wa_shapes import WAFlowEvent

from qualify_api.support.webhook import TextWebhook
from qualify_api.webhooks.envelope import parse_delivery
from qualify_api.whatsapp.flow_alerts import FlowAlert, FlowAlerts, operator_message, severity

TENANT = UUID("a0000000-0000-4000-8000-000025379655")


def _update(event: str, **value: Any) -> WAFlowEvent:
    return WAFlowEvent.model_validate(
        {"event": event, "flow_id": "111", "alert_state": "ACTIVATED", **value}
    )


@pytest.mark.parametrize(
    ("update", "expected"),
    [
        (_update("ENDPOINT_ERROR_RATE", threshold=5, error_rate=5.0), 0),
        (_update("ENDPOINT_ERROR_RATE", threshold=10, error_rate=10), 1),
        (_update("ENDPOINT_ERROR_RATE", threshold=5, error_rate=14.28), 1),
        (_update("ENDPOINT_ERROR_RATE", threshold=50, error_rate=66.6), 2),
        (_update("ENDPOINT_LATENCY", threshold=1000, p90_latency=1200), 0),
        (_update("ENDPOINT_LATENCY", threshold=5000, p90_latency=5100), 1),
        (_update("ENDPOINT_LATENCY", threshold=7000, p90_latency=8000), 2),
        (_update("ENDPOINT_AVAILABILITY", threshold=90, availability=75), 1),
        # Not seen live: an alert without a readable number is never silent.
        (_update("ENDPOINT_ERROR_RATE", error_rate="mucho"), 1),
        (_update("ENDPOINT_ERROR_RATE", threshold=50, alert_state="DEACTIVATED"), 0),
    ],
)
def test_severity(update: WAFlowEvent, expected: int) -> None:
    assert severity(update) == expected


def _of(update: WAFlowEvent, *, owner_sees_it: bool = False) -> FlowAlert:
    return FlowAlert(TENANT, TENANT, "111", update, owner_sees_it)


def test_the_team_message() -> None:
    update = _update("ENDPOINT_ERROR_RATE", threshold=10, error_rate=14.28, message="raw text")
    assert operator_message(_of(update, owner_sees_it=True), key=None) == (
        "[Deploy] Formulario de WhatsApp con fallas\n"
        f"Negocio: {TENANT}\n"
        "Qué pasa: falla el 14,28 % de las veces (avisa desde 10 %)\n"
        "Flow: 111 · ENDPOINT_ERROR_RATE\n"
        "Qué hacer: revisar los errores del formulario en vivo en los registros.\n"
        "El dueño ve un aviso en su menú.\n"
        "Si sigue así, WhatsApp puede limitar o bloquear el formulario."
    )


@pytest.mark.parametrize(
    ("update", "line"),
    [
        (
            _update("ENDPOINT_AVAILABILITY", threshold=90, availability=82),
            "responde solo el 82 % de las veces (avisa por debajo de 90 %)",
        ),
        (
            _update("ENDPOINT_LATENCY", threshold=5000, p90_latency=5200),
            "tarda 5.200 ms en responder (avisa desde 5.000 ms)",
        ),
        (_update("ENDPOINT_ERROR_RATE"), "WhatsApp reportó fallas sin decir cuántas"),
    ],
)
def test_the_team_message_says_what_happens(update: WAFlowEvent, line: str) -> None:
    text = operator_message(_of(update), key=None)
    assert f"Qué pasa: {line}\n" in text
    assert "El dueño ve" not in text and "clave" not in text


def test_the_key_line_says_what_was_done() -> None:
    alert = _of(_update("CLIENT_ERROR_RATE", threshold=5, error_rate=5))
    assert "ya volvió a subir" in operator_message(alert, key="uploaded")
    assert "no pudo volver a subir" in operator_message(alert, key="failed")
    assert (
        "No encontramos ninguna clave para volver a subir: hay que revisarlo a mano."
        in operator_message(alert, key="missing")
    )


def test_no_channel_is_not_retried_and_a_failing_lark_is_tried_once_per_pause() -> None:
    def no_database() -> Any:
        raise AssertionError("nothing to mark")

    calls: list[httpx.Request] = []

    def refuse(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"code": 19024})

    alert = _of(_update("ENDPOINT_AVAILABILITY", availability=0))
    assert FlowAlerts(no_database, channel=lambda: None).tell_team(alert, key=None)
    lark = TextWebhook("https://open.larksuite.com/hook", transport=httpx.MockTransport(refuse))
    alerts = FlowAlerts(no_database, channel=lambda: lark)
    assert not alerts.tell_team(alert, key=None)
    assert not alerts.tell_team(alert, key=None)
    assert len(calls) == 1


def test_a_second_outage_with_the_same_numbers_is_another_event() -> None:
    def key(field: str, time: int) -> str:
        body = (
            '{"object":"whatsapp_business_account","entry":[{"id":"w","time":%d,"changes":'
            '[{"field":"%s","value":{"event":"ENDPOINT_AVAILABILITY","availability":0}}]}]}'
        )
        return parse_delivery((body % (time, field)).encode()).changes[0].dedup_key

    assert key("flows", 1) == key("flows", 1)
    assert key("flows", 1) != key("flows", 2)
    assert key("messages", 1) == key("messages", 2)
