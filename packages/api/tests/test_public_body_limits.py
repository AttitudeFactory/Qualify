"""The Meta, Lark, Meegle and Resend webhooks stop reading a body at its cap or when it is too
slow, and hand a valid one over byte for byte. Runs through the real ASGI entry point."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import time
from collections.abc import Callable
from typing import Any

import pytest
from fastapi import FastAPI

from qualify_api.http import body as body_module
from qualify_api.http import lark_routes, meegle_routes, mentions_routes, whatsapp_routes
from qualify_api.http.app import create_app
from qualify_api.larkbot.lark import signature_ok
from qualify_api.mail import routes as mail_routes
from qualify_api.mail.webhook import SvixHeaders
from qualify_api.mail.webhook import verify_signature as verify_svix
from qualify_api.meegle.envelope import verify_event_signature
from qualify_api.mentions.signature import verify_signature
from qualify_api.webhooks.envelope import MAX_BODY_BYTES
from qualify_api.whatsapp.config import WhatsAppWebhookSettings

SECRET = "test-app-secret"
CHUNK = b"x" * 65536
RESEND = mail_routes.router.prefix + "/resend"
PATHS = [
    "/api/whatsapp/webhook",
    "/api/mentions/webhook",
    "/api/lark/events",
    "/api/meegle/events",
    RESEND,
]


@pytest.fixture
def app() -> FastAPI:
    app = create_app(configure_production=False)
    settings = WhatsAppWebhookSettings(app_secret=SECRET, verify_token="v")
    for module in (whatsapp_routes, mentions_routes):
        app.dependency_overrides[module.get_webhook_settings] = lambda: settings
        app.dependency_overrides[module.get_delivery_recorder] = lambda: None
    app.dependency_overrides[meegle_routes.get_event_settings] = lambda: settings
    app.dependency_overrides[meegle_routes.get_delivery_recorder] = lambda: None
    app.dependency_overrides[lark_routes.get_bot] = lambda: None
    app.dependency_overrides[mail_routes.get_webhook_settings] = lambda: settings
    app.dependency_overrides[mail_routes.get_delivery_recorder] = lambda: None
    return app


async def _post(
    app: FastAPI,
    path: str,
    receive: Callable[[], Any],
    headers: dict[str, bytes] | None = None,
) -> int:
    sent: list[dict[str, Any]] = []

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [(k.encode(), v) for k, v in (headers or {}).items()],
        "client": ("127.0.0.1", 1),
        "server": ("test", 80),
    }
    await app(scope, receive, send)  # type: ignore[arg-type]
    return sent[0]["status"]


@pytest.mark.parametrize("path", PATHS)
async def test_a_huge_body_is_refused_without_reading_it(app: FastAPI, path: str) -> None:
    pulled = 0

    async def endless() -> dict[str, Any]:
        nonlocal pulled
        pulled += len(CHUNK)
        return {"type": "http.request", "body": CHUNK, "more_body": pulled < 64 * 1024 * 1024}

    assert await _post(app, path, endless) == 413
    assert pulled <= MAX_BODY_BYTES + len(CHUNK)


@pytest.mark.parametrize("path", PATHS)
async def test_a_body_that_never_ends_is_408(
    app: FastAPI, path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(body_module, "BODY_TIMEOUT_SECONDS", 0.05)

    async def stalled() -> dict[str, Any]:
        await asyncio.sleep(60)
        raise AssertionError("unreachable")

    assert await _post(app, path, stalled) == 408


@pytest.mark.parametrize("module", [whatsapp_routes, mentions_routes])
@pytest.mark.parametrize("size", [0, 1000, MAX_BODY_BYTES])
async def test_a_signed_body_arrives_byte_for_byte_in_any_chunks(
    app: FastAPI, module: Any, size: int
) -> None:
    raw = (b'{"a": "\xc3\xb1" ,\r\n' + bytes(range(256)) * 4100)[:size]
    got: list[bytes] = []

    def record(*, body: bytes, signature_header: str) -> Any:
        got.append(body)
        raise ConnectionError  # the route answers 500; what matters is what it received

    app.dependency_overrides[module.get_delivery_recorder] = lambda: record
    parts = [raw[i : i + 50_000] for i in range(0, len(raw), 50_000)] or [b""]

    async def receive() -> dict[str, Any]:
        part = parts.pop(0)
        return {"type": "http.request", "body": part, "more_body": bool(parts)}

    digest = hmac.new(SECRET.encode(), raw, hashlib.sha256).hexdigest()
    headers = {"x-hub-signature-256": f"sha256={digest}".encode()}
    path = module.router.prefix + "/webhook"
    assert await _post(app, path, receive, headers) == 500
    assert got == [raw]


@pytest.mark.parametrize("path", PATHS[:2])
async def test_a_non_ascii_signature_is_invalid_not_a_500(app: FastAPI, path: str) -> None:
    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"{}", "more_body": False}

    headers = {"x-hub-signature-256": b"sha256=\xf1\xff"}
    assert await _post(app, path, receive, headers) == 403
    assert not verify_signature(body=b"{}", signature_header="sha256=ñ", app_secret=SECRET)


def test_a_non_ascii_signature_from_lark_meegle_or_resend_is_invalid() -> None:
    lark = {
        "x-lark-signature": "ñ",
        "x-lark-request-timestamp": "1",
        "x-lark-request-nonce": "1",
    }
    assert not signature_ok("key", lark, b"{}")
    # JSON can carry a lone surrogate, which UTF-8 cannot encode.
    meegle = b'{"signature": "\\ud800", "request_time": 1}'
    assert not verify_event_signature(body=meegle, plugin_id="p", callback_token="t")
    svix = SvixHeaders("msg_1", str(int(time.time())), "v1,ñ")
    assert not verify_svix(key=b"k", headers=svix, body=b"{}")


def test_an_empty_secret_verifies_nothing() -> None:
    forged = "sha256=" + hmac.new(b"", b"{}", hashlib.sha256).hexdigest()
    assert not verify_signature(body=b"{}", signature_header=forged, app_secret="")
