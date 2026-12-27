"""«Probar en mi teléfono» of the order form: the message that asks for it and the one that
answers (m-25379649, WA-22b F-6). Pure; shared by the editor's service (`order_form.py`) and
the webhook handler.

The owner sends `request_text(code)` from their own phone; the handler spends the code
(`repository.claim_flow_test`) and answers that chat with `build_test_message`. The form's
`flow_token` is signed as a TEST (`flow_token.sign_flow_token(test=True)`), so its answer can
never become an order, also after that same Flow is published.
"""

from __future__ import annotations

import re
import secrets
from dataclasses import dataclass
from typing import Any, Final
from uuid import UUID

from qualify_api.whatsapp.client import build_flow_body
from qualify_api.whatsapp.flow_token import sign_flow_token

#: No look-alikes (0/O, 1/I/L): 31^10, about 49 bits.
_ALPHABET: Final = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
_CODE_LENGTH: Final = 10
_REQUEST: Final = "Quiero probar mi formulario de pedido"
_REQUEST_RE: Final = re.compile(
    rf"{re.escape(_REQUEST)} \(([{_ALPHABET}]{{{_CODE_LENGTH}}})\)", re.ASCII
)

#: `whatsapp_outbox.attachment.kind` of a test form: provenance (`flow_id`, `code`) and how
#: the editor finds the send's outcome. The sender ignores it.
ATTACHMENT_KIND_FLOW_TEST: Final = "flow_test"

TEST_BODY: Final = (
    "Este es tu formulario. Llénalo y envíalo: es una prueba y no se crea ningún pedido."
)
TEST_CTA: Final = "Abrir formulario"
TEST_RECEIVED: Final = "Recibimos tu prueba: tu formulario funciona. No se creó ningún pedido."
TEST_EXPIRED: Final = (
    "Este código ya venció o ya se usó. Vuelve a Qualify y toca «Probar en mi teléfono» otra vez."
)


@dataclass(frozen=True)
class FlowTestRef:
    """The Flow a spent test code answers with."""

    flow_id: UUID
    meta_flow_id: str
    status: str
    #: A live form opens with `data_exchange` (`endpoint_mode='live'`).
    live: bool = False


def new_code() -> str:
    return "".join(secrets.choice(_ALPHABET) for _ in range(_CODE_LENGTH))


def request_text(code: str) -> str:
    return f"{_REQUEST} ({code})"


def requested_code(message: str | None) -> str | None:
    """The code of a message that is exactly `request_text(code)`, else `None`."""
    match = _REQUEST_RE.fullmatch((message or "").strip())
    return match[1] if match else None


def build_test_message(
    flow: FlowTestRef, *, tenant_id: UUID, thread_id: UUID, to: str, code: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    """`(payload, attachment)` of the outbox row. `FlowTokenUnavailable` with no secret."""
    token = sign_flow_token(
        tenant_id=tenant_id, flow_id=flow.flow_id, thread_id=thread_id, test=True
    )
    payload = build_flow_body(
        to,
        TEST_BODY,
        flow_id=flow.meta_flow_id,
        flow_cta=TEST_CTA,
        flow_token=token,
        mode="draft" if flow.status == "DRAFT" else "published",
        live=flow.live,
    )
    return payload, {
        "kind": ATTACHMENT_KIND_FLOW_TEST,
        "flow_id": str(flow.flow_id),
        "code": code,
    }
