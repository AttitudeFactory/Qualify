"""Encryption of the WhatsApp Flows data endpoint (m-25379650).

`[DOC]`, not yet checked against a live request (`docs/diseno-whatsapp-flows-produccion.md`
§3.1; Meta's "Implementing your Flow endpoint"): the body is `{encrypted_flow_data,
encrypted_aes_key, initial_vector}` in base64; the AES key is RSA-OAEP (SHA-256, MGF1
SHA-256) and the data AES-GCM with the 16-byte tag appended. The answer goes back as base64
text, same AES key, every IV byte XOR 0xFF.

Pure functions. The request signature is checked BEFORE them, with
`qualify_api.mentions.signature.verify_signature`.
"""

from __future__ import annotations

import base64
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class FlowDecryptError(Exception):
    """The request cannot be decrypted: the endpoint answers 421. Carries no request data,
    only the failing stage (`envelope`, `rsa`, `aes_gcm`, `payload`) and byte lengths."""

    def __init__(self, stage: str, **lengths: int) -> None:
        super().__init__(f"cannot decrypt at {stage}")
        self.stage = stage
        self.lengths = lengths


@dataclass(frozen=True)
class FlowRequest:
    payload: dict[str, Any] = field(repr=False)
    aes_key: bytes = field(repr=False)
    iv: bytes = field(repr=False)
    #: Which of the candidate private keys opened it (0 = the first).
    key_index: int = 0


def _oaep() -> padding.OAEP:
    return padding.OAEP(
        mgf=padding.MGF1(algorithm=hashes.SHA256()), algorithm=hashes.SHA256(), label=None
    )


def decrypt_request(body: Any, private_keys: Sequence[rsa.RSAPrivateKey]) -> FlowRequest:
    """Open the parsed JSON body with the first key that works (current, then previous
    during a rotation). `FlowDecryptError` for anything else."""
    try:
        data, wrapped_key, iv = (
            base64.b64decode(body[name], validate=True)
            for name in ("encrypted_flow_data", "encrypted_aes_key", "initial_vector")
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise FlowDecryptError("envelope") from exc
    stage = "rsa"
    lengths = {"encrypted_aes_key": len(wrapped_key), "iv": len(iv)}
    for index, key in enumerate(private_keys):
        try:
            aes_key = key.decrypt(wrapped_key, _oaep())
        except ValueError:
            continue
        stage, lengths["aes_key"] = "aes_gcm", len(aes_key)
        try:
            plain = AESGCM(aes_key).decrypt(iv, data, None)
        except (ValueError, InvalidTag):
            continue
        try:
            payload = json.loads(plain)
        except ValueError as exc:
            raise FlowDecryptError("payload", **lengths) from exc
        if not isinstance(payload, dict):
            raise FlowDecryptError("payload", **lengths)
        return FlowRequest(payload=payload, aes_key=aes_key, iv=iv, key_index=index)
    raise FlowDecryptError(stage, **lengths)


def encrypt_response(payload: Mapping[str, Any], aes_key: bytes, iv: bytes) -> str:
    """The base64 text body of the answer to the request that carried `aes_key` and `iv`."""
    flipped = bytes(byte ^ 0xFF for byte in iv)
    plain = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    return base64.b64encode(AESGCM(aes_key).encrypt(flipped, plain, None)).decode("ascii")
