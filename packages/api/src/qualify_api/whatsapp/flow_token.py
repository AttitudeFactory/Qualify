"""The signed `flow_token` of a WhatsApp Flow message (m-25362554, epic m-25362551).

Meta echoes the token back on every Flow response, so the webhook that receives a
completed Flow (m-25362555) can tie it to the tenant, our Flow and the chat it was sent
in without trusting anything else in the payload.

    token = base64url(tenant 16 B ‖ flow 16 B ‖ thread 16 B ‖ nonce 16 B ‖ mac 32 B)

128 characters, no padding. `mac = HMAC-SHA256(K, DOMAIN ‖ the first 64 bytes)` with `K` =
`QUALIFY_OAUTH_STATE_SECRET`, the same secret and the same rules as
`catalog_sync/media_url.py`: missing, the development default or shorter than 32
characters → `FlowTokenUnavailable` when signing, and `verify_flow_token` answers `None`.
`flow` is OUR `whatsapp_flows.id`: the customer's reply (`nfm_reply`) carries no Flow id.

**Signed, not secret:** the customer's phone sees the ids inside the token. It proves
Qualify issued it for that tenant/Flow/chat; it hides nothing.

**A test token** (m-25379649) is the same with `TEST_DOMAIN` in the mac: `claims.test` is
true, and its answer is never an order. It is how the form was SENT, so it still holds when
the tested Flow is published afterwards.

**No expiry, and the nonce is not stored:** the token is not single-use by itself.
Idempotency of a response is by `wamid` in m-25362555, which must also compare the
tenant and the thread of the claims with the ones resolved from the webhook.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
from dataclasses import dataclass
from uuid import UUID

DOMAIN = b"qualify:wa-flow-token:v1\x00"
TEST_DOMAIN = b"qualify:wa-flow-token-test:v1\x00"
SECRET_ENV = "QUALIFY_OAUTH_STATE_SECRET"
TOKEN_LENGTH = 128
_MIN_SECRET = 32
_BODY_BYTES = 64
_MAC_BYTES = 32


class FlowTokenUnavailable(Exception):
    """The signing secret is not configured here. Carries no value."""


@dataclass(frozen=True)
class FlowTokenClaims:
    tenant_id: UUID
    flow_id: UUID
    thread_id: UUID
    nonce: bytes
    #: Sent by «Probar en mi teléfono»: the answer must not become an order.
    test: bool = False


def _secret() -> bytes:
    from qualify_api.config import _DEV_STATE_SECRET  # noqa: PLC0415

    secret = os.environ.get(SECRET_ENV, "")
    if not secret or secret == _DEV_STATE_SECRET or len(secret) < _MIN_SECRET:
        raise FlowTokenUnavailable("the flow token signing secret is not configured")
    return secret.encode()


def _mac(secret: bytes, body: bytes, *, test: bool = False) -> bytes:
    return hmac.new(secret, (TEST_DOMAIN if test else DOMAIN) + body, hashlib.sha256).digest()


def sign_flow_token(*, tenant_id: UUID, flow_id: UUID, thread_id: UUID, test: bool = False) -> str:
    body = tenant_id.bytes + flow_id.bytes + thread_id.bytes + secrets.token_bytes(16)
    raw = body + _mac(_secret(), body, test=test)
    return base64.urlsafe_b64encode(raw).decode()


def verify_flow_token(token: object) -> FlowTokenClaims | None:
    """The claims of a token this installation signed, else `None` (never raises)."""
    if not isinstance(token, str) or len(token) != TOKEN_LENGTH or not token.isascii():
        return None
    try:
        secret = _secret()
        raw = base64.b64decode(token.encode(), altchars=b"-_", validate=True)
    except (FlowTokenUnavailable, ValueError):
        return None
    # `+` and `/` pass the strict decode once `-_` are the alternates: the round trip
    # keeps exactly one spelling per token.
    if base64.urlsafe_b64encode(raw).decode() != token or len(raw) != _BODY_BYTES + _MAC_BYTES:
        return None
    body, mac = raw[:_BODY_BYTES], raw[_BODY_BYTES:]
    test = hmac.compare_digest(_mac(secret, body, test=True), mac)
    if not test and not hmac.compare_digest(_mac(secret, body), mac):
        return None
    return FlowTokenClaims(
        tenant_id=UUID(bytes=body[:16]),
        flow_id=UUID(bytes=body[16:32]),
        thread_id=UUID(bytes=body[32:48]),
        nonce=body[48:],
        test=test,
    )
