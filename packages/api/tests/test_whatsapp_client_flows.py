"""m-25362554 — the WhatsApp Flows endpoints of `HttpWhatsAppClient` and `build_flow_body`,
fully offline: the REAL client behind an `httpx.MockTransport`, doc-derived fixtures.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import httpx
import pytest

from qualify_api.connections.resolver import _InjectedAuthClient
from qualify_api.whatsapp.client import (
    FLOW_CATEGORIES,
    MAX_BUTTONS_BODY_CHARS,
    MAX_FLOW_CTA_CHARS,
    MAX_FLOW_JSON_BYTES,
    BusinessPublicKey,
    FlowCreateResult,
    HttpWhatsAppClient,
    WhatsAppApiError,
    build_flow_body,
)

FIXTURES = Path(__file__).parent / "fixtures" / "whatsapp"
TOKEN = "SUPER_SECRET_WA_SYSTEM_USER_TOKEN"
GRAPH = "https://graph.facebook.com/v21.0"
PHONE_NUMBER_ID = "1393787420477981"
WABA_ID = "2338576026889338"
FLOW_ID = "1288360282569581"
FLOW_JSON = {"version": "7.0", "screens": [{"id": "BIENVENIDA", "title": "Cotización ñandú"}]}


def _fixture(name: str) -> dict[str, Any]:
    payload = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    assert "DOC-DERIVED" in payload.pop("_fixture_note")
    return payload


class _Script:
    def __init__(self, *responses: tuple[int, dict[str, Any]]) -> None:
        self._responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        status, payload = self._responses.pop(0)
        return httpx.Response(status, json=payload)


def _client(script: _Script, *, waba_id: str | None = WABA_ID) -> HttpWhatsAppClient:
    return HttpWhatsAppClient(
        graph_client=_InjectedAuthClient(
            TOKEN, scheme="Bearer", transport=httpx.MockTransport(script)
        ),
        graph_url=GRAPH,
        phone_number_id=PHONE_NUMBER_ID,
        waba_id=waba_id,
    )


# --- create ---------------------------------------------------------------------------------


async def test_create_flow_posts_name_and_categories_and_parses_the_id() -> None:
    script = _Script((200, _fixture("create_flow.json")))
    result = await _client(script).create_flow(WABA_ID, "Cotizador", "LEAD_GENERATION")
    assert result == FlowCreateResult(id=FLOW_ID, validation_errors=[])
    (request,) = script.requests
    assert request.method == "POST"
    assert request.url.path == f"/v21.0/{WABA_ID}/flows"
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"
    assert json.loads(request.content) == {"name": "Cotizador", "categories": ["LEAD_GENERATION"]}


async def test_create_flow_with_an_endpoint_sends_its_address() -> None:
    script = _Script((200, _fixture("create_flow.json")))
    await _client(script).create_flow(WABA_ID, "Pedido", "OTHER", endpoint_uri="https://q.test/x")
    assert json.loads(script.requests[0].content)["endpoint_uri"] == "https://q.test/x"


@pytest.mark.parametrize("category", ["lead_generation", "NOPE", ""])
async def test_create_flow_refuses_a_category_outside_the_documented_ones(category: str) -> None:
    script = _Script()
    with pytest.raises(ValueError, match="category"):
        await _client(script).create_flow(WABA_ID, "Cotizador", category)
    assert script.requests == []
    assert "OTHER" in FLOW_CATEGORIES and len(FLOW_CATEGORIES) == 8


async def test_create_flow_refuses_a_blank_name_and_a_foreign_waba_before_any_request() -> None:
    script = _Script()
    client = _client(script)
    with pytest.raises(ValueError, match="name"):
        await client.create_flow(WABA_ID, "  ", "OTHER")
    with pytest.raises(ValueError, match="does not match"):
        await client.create_flow("999", "Cotizador", "OTHER")
    with pytest.raises(ValueError, match="empty"):
        await client.create_flow("", "Cotizador", "OTHER")
    assert script.requests == []


@pytest.mark.parametrize(
    "payload",
    [
        {"success": True},
        {"id": "", "success": True},
        {"id": FLOW_ID},
        {"id": FLOW_ID, "success": 1},
    ],
)
async def test_create_flow_without_an_id_or_success_is_an_api_error(
    payload: dict[str, Any],
) -> None:
    with pytest.raises(WhatsAppApiError):
        await _client(_Script((200, payload))).create_flow(WABA_ID, "Cotizador", "OTHER")


async def test_validation_errors_are_parsed_tolerantly() -> None:
    payload = {"id": FLOW_ID, "success": True, "validation_errors": [{"error": "X"}, "junk", 3]}
    result = await _client(_Script((200, payload))).create_flow(WABA_ID, "Cotizador", "OTHER")
    assert result.validation_errors == [{"error": "X"}]
    payload = {"id": FLOW_ID, "success": True, "validation_errors": "not a list"}
    result = await _client(_Script((200, payload))).create_flow(WABA_ID, "Cotizador", "OTHER")
    assert result.validation_errors == []


# --- upload ---------------------------------------------------------------------------------


async def test_upload_flow_json_is_multipart_and_returns_no_errors_for_a_valid_json() -> None:
    script = _Script((200, _fixture("upload_flow_json.json")))
    errors = await _client(script).upload_flow_json(FLOW_ID, FLOW_JSON)
    assert errors == []
    (request,) = script.requests
    assert request.method == "POST"
    assert request.url.path == f"/v21.0/{FLOW_ID}/assets"
    assert request.headers["Content-Type"].startswith("multipart/form-data")
    body = request.content
    assert b'name="name"\r\n\r\nflow.json' in body
    assert b'name="asset_type"\r\n\r\nFLOW_JSON' in body
    assert b'name="file"; filename="flow.json"' in body
    assert b"Content-Type: application/json" in body
    # utf-8, not ascii-escaped
    assert "Cotización ñandú".encode() in body
    assert b"\\u00f3" not in body


async def test_upload_flow_json_returns_meta_validation_errors_instead_of_raising() -> None:
    script = _Script((200, _fixture("upload_flow_json_errors.json")))
    errors = await _client(script).upload_flow_json(FLOW_ID, FLOW_JSON)
    assert len(errors) == 1
    assert errors[0]["error"] == "INVALID_PROPERTY_VALUE"
    assert errors[0]["error_type"] == "FLOW_JSON_ERROR"
    assert errors[0]["message"] == "Invalid value found for property 'type'."
    assert errors[0]["pointers"][0]["path"].endswith(".type")


async def test_upload_flow_json_without_success_is_an_api_error() -> None:
    with pytest.raises(WhatsAppApiError):
        await _client(_Script((200, {"validation_errors": []}))).upload_flow_json(
            FLOW_ID, FLOW_JSON
        )


async def test_upload_flow_json_over_the_limit_is_refused_before_the_request() -> None:
    script = _Script()
    too_big = {"version": "7.0", "pad": "x" * MAX_FLOW_JSON_BYTES}
    with pytest.raises(ValueError, match="exceeds"):
        await _client(script).upload_flow_json(FLOW_ID, too_big)
    assert script.requests == []


@pytest.mark.parametrize("flow_json", [{}, None, [], "x"])
async def test_upload_flow_json_refuses_an_empty_or_non_object_json(flow_json: Any) -> None:
    script = _Script()
    with pytest.raises(ValueError, match="flow_json"):
        await _client(script).upload_flow_json(FLOW_ID, flow_json)
    assert script.requests == []


# --- publish / deprecate --------------------------------------------------------------------


async def test_publish_and_deprecate_post_to_the_flow() -> None:
    script = _Script((200, _fixture("publish_flow.json")), (200, {"success": True}))
    client = _client(script)
    await client.publish_flow(FLOW_ID)
    await client.deprecate_flow(FLOW_ID)
    publish, deprecate = script.requests
    assert (publish.method, publish.url.path) == ("POST", f"/v21.0/{FLOW_ID}/publish")
    assert (deprecate.method, deprecate.url.path) == ("POST", f"/v21.0/{FLOW_ID}/deprecate")


async def test_publish_refused_by_meta_carries_the_code_and_no_body() -> None:
    script = _Script((400, _fixture("publish_flow_error.json")))
    with pytest.raises(WhatsAppApiError) as raised:
        await _client(script).publish_flow(FLOW_ID)
    assert (raised.value.status, raised.value.code) == (400, 139002)
    assert "Flow publishing failed" not in str(raised.value) and TOKEN not in str(raised.value)


async def test_publish_and_deprecate_need_success_true() -> None:
    with pytest.raises(WhatsAppApiError):
        await _client(_Script((200, {"success": False}))).publish_flow(FLOW_ID)
    with pytest.raises(WhatsAppApiError):
        await _client(_Script((200, {}))).deprecate_flow(FLOW_ID)


@pytest.mark.parametrize("flow_id", ["", "abc", "12/../3", "123 4", "١٢٣", "12?x=1", "-1"])
async def test_a_flow_id_that_is_not_digits_never_reaches_a_url(flow_id: str) -> None:
    script = _Script()
    client = _client(script)
    for call in (
        client.publish_flow(flow_id),
        client.deprecate_flow(flow_id),
        client.upload_flow_json(flow_id, FLOW_JSON),
    ):
        with pytest.raises(ValueError, match="flow_id"):
            await call
    assert script.requests == []


async def test_transport_failure_is_marked_ambiguous() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    client = HttpWhatsAppClient(
        graph_client=_InjectedAuthClient(
            TOKEN, scheme="Bearer", transport=httpx.MockTransport(boom)
        ),
        graph_url=GRAPH,
        phone_number_id=PHONE_NUMBER_ID,
        waba_id=WABA_ID,
    )
    with pytest.raises(WhatsAppApiError) as raised:
        await client.upload_flow_json(FLOW_ID, FLOW_JSON)
    assert raised.value.is_transport


# --- the business public key (m-25379652), [DOC] guides/whatsapp-business-encryption ----------

PEM = "-----BEGIN PUBLIC KEY-----\nAAA+/=\n-----END PUBLIC KEY-----\n"


async def test_set_business_public_key_is_form_encoded() -> None:
    script = _Script((200, {"success": True}))
    await _client(script).set_business_public_key(PEM)
    (request,) = script.requests
    assert request.method == "POST"
    assert request.url.path == f"/v21.0/{PHONE_NUMBER_ID}/whatsapp_business_encryption"
    assert request.headers["Content-Type"] == "application/x-www-form-urlencoded"
    assert parse_qs(request.content.decode()) == {"business_public_key": [PEM]}


async def test_set_business_public_key_refused_or_unconfirmed_raises() -> None:
    for answer in ((400, {"error": {"code": 100}}), (200, {"success": False})):
        with pytest.raises(WhatsAppApiError):
            await _client(_Script(answer)).set_business_public_key(PEM)


async def test_get_business_public_key_flat_or_in_data() -> None:
    body = {"business_public_key": PEM, "business_public_key_signature_status": "VALID"}
    client = _client(_Script((200, body), (200, {"data": [body]}), (200, {})))
    assert await client.get_business_public_key() == BusinessPublicKey(PEM, "VALID")
    assert await client.get_business_public_key() == BusinessPublicKey(PEM, "VALID")
    assert await client.get_business_public_key() == BusinessPublicKey(None, None)


# --- build_flow_body ------------------------------------------------------------------------

TO = "573001112233"


def _build(**overrides: Any) -> dict[str, Any]:
    args: dict[str, Any] = {
        "flow_id": FLOW_ID,
        "flow_cta": "Cotizar",
        "flow_token": "tok",
        "mode": "published",
    }
    args.update(overrides)
    return build_flow_body(TO, "Pide tu cotización", **args)


def test_build_flow_body_is_exactly_the_documented_message() -> None:
    assert _build(header="Hola", footer="Gracias") == {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": TO,
        "type": "interactive",
        "interactive": {
            "type": "flow",
            "header": {"type": "text", "text": "Hola"},
            "body": {"text": "Pide tu cotización"},
            "footer": {"text": "Gracias"},
            "action": {
                "name": "flow",
                "parameters": {
                    "flow_message_version": "3",
                    "flow_token": "tok",
                    "flow_id": FLOW_ID,
                    "flow_cta": "Cotizar",
                    "flow_action": "navigate",
                    "mode": "published",
                },
            },
        },
    }


def test_build_flow_body_without_header_footer_and_without_action_payload() -> None:
    interactive = _build(mode="draft")["interactive"]
    assert "header" not in interactive and "footer" not in interactive
    assert interactive["action"]["parameters"]["mode"] == "draft"
    assert "flow_action_payload" not in interactive["action"]["parameters"]


@pytest.mark.parametrize(
    "overrides",
    [
        {"flow_cta": ""},
        {"flow_cta": "x" * (MAX_FLOW_CTA_CHARS + 1)},
        {"flow_cta": "Cotizar 😀"},
        {"flow_cta": "Cotizar ❤️"},
        {"flow_id": ""},
        {"flow_token": ""},
        {"mode": "live"},
        {"header": "h" * 61},
        {"footer": "f" * 61},
    ],
)
def test_build_flow_body_refuses_what_meta_would(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        _build(**overrides)


def test_build_flow_body_limits_are_inclusive_and_accents_pass() -> None:
    _build(flow_cta="ñ" * MAX_FLOW_CTA_CHARS, header="h" * 60, footer="f" * 60)
    build_flow_body(
        TO,
        "b" * MAX_BUTTONS_BODY_CHARS,
        flow_id=FLOW_ID,
        flow_cta="Cotización",
        flow_token="t",
        mode="published",
    )
    with pytest.raises(ValueError, match="body"):
        build_flow_body(
            TO,
            "b" * (MAX_BUTTONS_BODY_CHARS + 1),
            flow_id=FLOW_ID,
            flow_cta="Cotizar",
            flow_token="t",
            mode="published",
        )
    with pytest.raises(ValueError, match="body"):
        build_flow_body(
            TO, "", flow_id=FLOW_ID, flow_cta="Cotizar", flow_token="t", mode="published"
        )
