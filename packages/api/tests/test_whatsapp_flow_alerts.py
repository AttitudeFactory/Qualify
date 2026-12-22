"""m-25379655: how bad an endpoint alert is, and what the team reads."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import httpx
import pytest
from qualify_shared.social.wa_shapes import WAFlowEvent

from qualify_api.support.webhook import TextWebhook
from qualify_api.webhooks.envelope import parse_delivery
from qualify_api.whatsapp.flow_alerts import FlowAlert, FlowAlerts, operator_message, severity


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
        # A recovery counts by the threshold it went back under.
        (_update("ENDPOINT_ERROR_RATE", threshold=10, alert_state="DEACTIVATED"), 1),
        (_update("ENDPOINT_ERROR_RATE", alert_state="DEACTIVATED"), 0),
    ],
)
def test_severity(update: WAFlowEvent, expected: int) -> None:
    assert severity(update) == expected


def test_the_team_message_names_ids_and_numbers() -> None:
    update = _update("ENDPOINT_ERROR_RATE", threshold=10, error_rate=14.28, message="raw text")
    alert = FlowAlert(uuid4(), uuid4(), "111", update)
    text = operator_message(alert, key_uploaded=None)
    assert str(alert.tenant_id) in text and "Flow: 111" in text
    assert "ENDPOINT_ERROR_RATE · 14,28 % (umbral 10 %)" in text
    assert "raw text" not in text and "clave" not in text
    assert "no pudo volver a subirla" in operator_message(alert, key_uploaded=False)


def test_no_channel_is_not_retried_and_a_lark_failure_is() -> None:
    def no_database() -> Any:
        raise AssertionError("nothing to mark")

    alert = FlowAlert(uuid4(), uuid4(), "111", _update("ENDPOINT_AVAILABILITY", availability=0))
    assert FlowAlerts(no_database, channel=lambda: None).tell_team(alert, key_uploaded=None)
    lark = TextWebhook(
        "https://open.larksuite.com/hook",
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json={"code": 19024})),
    )
    assert not FlowAlerts(no_database, channel=lambda: lark).tell_team(alert, key_uploaded=None)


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
