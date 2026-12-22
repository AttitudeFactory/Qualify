"""Lark Open Platform, the two halves the bot needs: reading an event it can trust
(decrypt + signature) and answering in the chat (tenant token, reply, card update).

Event security (Lark docs «Encrypt event» / «Verify signature»), with an Encrypt Key set
every body is `{"encrypt": base64}`: AES-256-CBC, key = sha256(encrypt_key), the first 16
bytes are the IV, PKCS7 padding. Every event but the URL challenge carries
`X-Lark-Signature = sha256(timestamp + nonce + encrypt_key + raw body)` in hex.

Logging discipline as in `meegle.client`: codes and types only, never a token or secret.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import time
from collections.abc import Callable, Mapping
from typing import Any

import httpx
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from qualify_api.larkbot.settings import LarkBotSettings

logger = logging.getLogger("qualify_api.larkbot.lark")

TOKEN_PATH = "/open-apis/auth/v3/tenant_access_token/internal"
_TOKEN_MARGIN_SECONDS = 300.0
_TIMEOUT_SECONDS = 10.0


class LarkApiError(RuntimeError):
    """Lark refused or could not be reached; `code` is Lark's own `code` when it sent one."""

    def __init__(self, message: str, *, code: int | None = None) -> None:
        super().__init__(message)
        self.code = code


def decrypt(encrypt_key: str, encrypted: str) -> str:
    """The clear JSON text of an encrypted event. Raises `ValueError` on any garbage."""
    raw = base64.b64decode(encrypted, validate=True)
    if len(raw) < 32 or len(raw) % 16:
        raise ValueError("encrypted event has a bad length")
    key = hashlib.sha256(encrypt_key.encode()).digest()
    decryptor = Cipher(algorithms.AES(key), modes.CBC(raw[:16])).decryptor()
    padded = decryptor.update(raw[16:]) + decryptor.finalize()
    unpadder = padding.PKCS7(128).unpadder()
    return (unpadder.update(padded) + unpadder.finalize()).decode()


def signature(encrypt_key: str, timestamp: str, nonce: str, body: bytes) -> str:
    return hashlib.sha256((timestamp + nonce + encrypt_key).encode() + body).hexdigest()


def signature_ok(encrypt_key: str, headers: Mapping[str, str], body: bytes) -> bool:
    sent = headers.get("x-lark-signature", "")
    timestamp = headers.get("x-lark-request-timestamp", "")
    nonce = headers.get("x-lark-request-nonce", "")
    if not (sent and timestamp and nonce):
        return False
    # As bytes: `compare_digest` raises on a non-ASCII `str`, and the header is the caller's.
    expected = signature(encrypt_key, timestamp, nonce, body)
    return hmac.compare_digest(sent.encode(), expected.encode())


class LarkClient:
    """Synchronous httpx client (the bot runs it off the request, in a background task).
    `transport` lets tests plug an `httpx.MockTransport`."""

    def __init__(
        self,
        settings: LarkBotSettings,
        *,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._settings = settings
        self._clock = clock
        self._http = httpx.Client(
            base_url=settings.base_url, transport=transport, timeout=_TIMEOUT_SECONDS
        )
        self._token: str | None = None
        self._deadline = 0.0

    def _checked(self, response: httpx.Response, what: str) -> dict[str, Any]:
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if not isinstance(payload, dict):
            logger.error("lark %s: non-JSON answer status=%s", what, response.status_code)
            raise LarkApiError(f"Lark answered {response.status_code} without JSON")
        code = payload.get("code")
        if code != 0 or response.status_code >= 400:
            logger.error("lark %s: code=%s status=%s", what, code, response.status_code)
            raise LarkApiError(
                f"Lark refused {what} ({code}): {payload.get('msg') or 'no message'}",
                code=code if isinstance(code, int) else None,
            )
        return payload

    def _request(self, method: str, path: str, *, json_body: Any, what: str) -> dict[str, Any]:
        try:
            if path == TOKEN_PATH:
                response = self._http.request(method, path, json=json_body)
            else:
                headers = {"Authorization": f"Bearer {self._token_value()}"}
                response = self._http.request(method, path, json=json_body, headers=headers)
        except httpx.HTTPError as exc:
            logger.error("lark %s: transport failure (%s)", what, type(exc).__name__)
            raise LarkApiError(f"could not reach Lark ({what})") from exc
        return self._checked(response, what)

    def _token_value(self) -> str:
        if self._token is not None and self._clock() < self._deadline:
            return self._token
        s = self._settings
        payload = self._request(
            "POST",
            TOKEN_PATH,
            json_body={"app_id": s.app_id, "app_secret": s.app_secret},
            what="token",
        )
        token = payload.get("tenant_access_token")
        if not isinstance(token, str) or not token:
            raise LarkApiError("token answer carried no tenant_access_token")
        ttl = payload.get("expire")
        ttl = float(ttl) if isinstance(ttl, int) and not isinstance(ttl, bool) else 7200.0
        self._token = token
        self._deadline = self._clock() + max(ttl - _TOKEN_MARGIN_SECONDS, 1.0)
        return token

    def reply(self, message_id: str, msg_type: str, content: Mapping[str, Any]) -> str:
        """Answer `message_id` in its thread; returns the new message's id."""
        payload = self._request(
            "POST",
            f"/open-apis/im/v1/messages/{message_id}/reply",
            json_body={"msg_type": msg_type, "content": json.dumps(content, ensure_ascii=False)},
            what="reply",
        )
        data = payload.get("data")
        return str(data.get("message_id", "")) if isinstance(data, dict) else ""

    def update_card(self, message_id: str, card: Mapping[str, Any]) -> None:
        """Replace a card the bot sent (needs `config.update_multi`)."""
        self._request(
            "PATCH",
            f"/open-apis/im/v1/messages/{message_id}",
            json_body={"content": json.dumps(card, ensure_ascii=False)},
            what="update_card",
        )
