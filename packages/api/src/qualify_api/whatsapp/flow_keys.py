"""The RSA-2048 key pair of each WhatsApp number's live Flows (m-25379652).

Meta encrypts what a customer types in a Flow with an endpoint using the business public key
uploaded per phone number; Qualify keeps the private half in `whatsapp_flow_keys` (0204),
encrypted with the same `Encryptor` as `oauth_credentials`.

- **Save, then upload, then activate.** The pair is committed before Meta sees it, so a crash
  or a timeout at any point never leaves Meta encrypting with a key Qualify does not have.
  The number's NEWEST row is always the one to have at Meta: `ensure_key`, `rotate_key` and an
  alert all finish an interrupted upload instead of generating another pair.
- **`private_keys_for_number` returns every key a request may still use**: the newest first
  (one whose upload is unconfirmed included), then keys replaced less than 24 h ago. Older
  ones are deleted by the number's next `ensure_key` or `rotate_key`.
- **One operation per number at a time**, by a transaction advisory lock held during the call
  to Meta (as `ads.reads_cli`): a concurrent caller gets `FlowKeyBusy` and may retry. A crash
  releases it.
- **The private key is never logged** and leaves this module only as `RSAPrivateKey` objects,
  whose repr shows nothing.

Not verified live (E-0, m-25379650): the client's request and response shapes, and the
alert payload `flow_status` reads.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Final
from uuid import UUID

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api.connections.credential_reader import (
    erase_expired_flow_keys,
    read_flow_key_ciphertexts,
)
from qualify_api.connections.crypto import DevEncryptor, Encryptor
from qualify_api.whatsapp.outbox import ClientFactory

logger = logging.getLogger(__name__)

RSA_BITS: Final = 2048


class FlowKeyBusy(RuntimeError):
    """Another process is uploading or rotating this number's key; try again shortly."""


class FlowKeyNotFound(LookupError):
    """The number is not this tenant's, or it has no key yet."""


@dataclass(frozen=True)
class FlowKey:
    """A key pair's public side; there is no private material here."""

    id: UUID
    public_key_pem: str
    uploaded: bool
    last_alert_event_id: UUID | None


@dataclass(frozen=True)
class FlowKeyStatus:
    """`signature_status` is Meta's (`VALID`/`MISMATCH`); `is_ours` says whether the key Meta
    holds is the number's newest one. A live Flow needs `VALID` AND `is_ours`."""

    signature_status: str | None
    is_ours: bool


# The writes use `independent=True`: a saved key must survive the caller's rollback.
def _connection_of(tenant_id: UUID, phone_row_id: UUID) -> UUID:
    with tenant_session(tenant_id, independent=True) as session:
        connection_id = session.scalar(
            text("SELECT connection_id FROM whatsapp_phone_numbers WHERE id = :phone"),
            {"phone": phone_row_id},
        )
    if connection_id is None:
        raise FlowKeyNotFound(f"no WhatsApp number {phone_row_id}")
    return connection_id


def _newest(tenant_id: UUID, phone_row_id: UUID) -> FlowKey | None:
    with tenant_session(tenant_id, independent=True) as session:
        row = session.execute(
            text(
                """
                SELECT id, public_key_pem, uploaded_at IS NOT NULL AS uploaded,
                       last_alert_event_id
                  FROM whatsapp_flow_keys WHERE phone_number_row_id = :phone
                 ORDER BY created_at DESC LIMIT 1
                """
            ),
            {"phone": phone_row_id},
        ).first()
    return None if row is None else FlowKey(**row._mapping)


def _generate(tenant_id: UUID, phone_row_id: UUID, encryptor: Encryptor) -> FlowKey:
    """A new pair, saved as not uploaded."""
    private = rsa.generate_private_key(public_exponent=65537, key_size=RSA_BITS)
    private_pem = private.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("ascii")
    public_pem = (
        private.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode("ascii")
    )
    with tenant_session(tenant_id, independent=True) as session:
        key_row_id = session.scalar(
            text(
                """
                INSERT INTO whatsapp_flow_keys
                    (tenant_id, phone_number_row_id, public_key_pem, ciphertext, key_id)
                VALUES (:tenant, :phone, :public, :ciphertext, :key_id) RETURNING id
                """
            ),
            {
                "tenant": tenant_id,
                "phone": phone_row_id,
                "public": public_pem,
                "ciphertext": encryptor.encrypt(private_pem),
                "key_id": encryptor.key_id,
            },
        )
    return FlowKey(key_row_id, public_pem, uploaded=False, last_alert_event_id=None)


def _activate(tenant_id: UUID, phone_row_id: UUID, key: FlowKey, event_id: UUID | None) -> None:
    """Meta has `key`: it becomes the current one and any other starts its 24 h."""
    params = {"phone": phone_row_id, "id": key.id, "event": event_id}
    with tenant_session(tenant_id, independent=True) as session:
        session.execute(
            text(
                """
                UPDATE whatsapp_flow_keys SET rotated_at = now()
                 WHERE phone_number_row_id = :phone AND id <> :id AND rotated_at IS NULL
                """
            ),
            params,
        )
        session.execute(
            text(
                """
                UPDATE whatsapp_flow_keys
                   SET uploaded_at = now(), meta_signature_status = NULL,
                       last_alert_event_id = COALESCE(:event, last_alert_event_id)
                 WHERE id = :id
                """
            ),
            params,
        )


@contextmanager
def _number_lock(tenant_id: UUID, phone_row_id: UUID) -> Iterator[None]:
    with tenant_session(tenant_id, independent=True) as lease:
        if not lease.scalar(
            text("SELECT pg_try_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"wa-flow-key:{phone_row_id}"},
        ):
            raise FlowKeyBusy(str(phone_row_id))
        yield


def private_keys_for_number(
    *, tenant_id: UUID, phone_row_id: UUID, encryptor: Encryptor | None = None
) -> list[rsa.RSAPrivateKey]:
    """The keys to try on a Flow request, in order; `[]` when the number has none (or is
    another tenant's). Synchronous: an async route calls it in a thread."""
    encryptor = encryptor or DevEncryptor()
    keys: list[rsa.RSAPrivateKey] = []
    for row in read_flow_key_ciphertexts(tenant_id, phone_row_id):
        pem = encryptor.decrypt(row.ciphertext, key_id=row.key_id).encode("ascii")
        # Safe to skip the check (100+ ms per request): we made the key, Fernet authenticates it.
        key = serialization.load_pem_private_key(
            pem, password=None, unsafe_skip_rsa_key_validation=True
        )
        assert isinstance(key, rsa.RSAPrivateKey)
        keys.append(key)
    return keys


class FlowKeyService:
    """Raises `FlowKeyNotFound`, `FlowKeyBusy`, or the client's `WhatsAppApiError` (the saved
    key stays and the next call finishes its upload)."""

    def __init__(self, clients: ClientFactory, encryptor: Encryptor) -> None:
        self._clients = clients
        self._encryptor = encryptor

    async def ensure_key(self, *, tenant_id: UUID, phone_row_id: UUID) -> FlowKey:
        """The number's key, uploaded. Uploads nothing when it already is — also after the
        number is registered again, when Meta needs the key anew: use `rotate_key` then."""
        return await self._put(tenant_id, phone_row_id, rotate=False)

    async def rotate_key(self, *, tenant_id: UUID, phone_row_id: UUID) -> FlowKey:
        """Replace the key; the previous one keeps working for 24 h. After an interrupted
        rotation, finishes that one."""
        return await self._put(tenant_id, phone_row_id, rotate=True)

    async def _put(self, tenant_id: UUID, phone_row_id: UUID, *, rotate: bool) -> FlowKey:
        connection_id = await asyncio.to_thread(_connection_of, tenant_id, phone_row_id)
        with _number_lock(tenant_id, phone_row_id):
            await asyncio.to_thread(erase_expired_flow_keys, tenant_id, phone_row_id)
            key = await asyncio.to_thread(_newest, tenant_id, phone_row_id)
            if key is not None and key.uploaded and not rotate:
                return key
            if key is None or key.uploaded:
                key = await asyncio.to_thread(_generate, tenant_id, phone_row_id, self._encryptor)
            return await self._upload(tenant_id, phone_row_id, connection_id, key)

    async def _upload(
        self,
        tenant_id: UUID,
        phone_row_id: UUID,
        connection_id: UUID,
        key: FlowKey,
        event_id: UUID | None = None,
    ) -> FlowKey:
        client = await self._clients(tenant_id=tenant_id, connection_id=connection_id)
        await client.set_business_public_key(key.public_key_pem)
        await asyncio.to_thread(_activate, tenant_id, phone_row_id, key, event_id)
        logger.info(
            "whatsapp flow key uploaded: tenant=%s phone_row_id=%s key=%s event=%s",
            tenant_id,
            phone_row_id,
            key.id,
            event_id,
        )
        return FlowKey(key.id, key.public_key_pem, True, event_id or key.last_alert_event_id)

    async def read_signature_status(self, *, tenant_id: UUID, phone_row_id: UUID) -> FlowKeyStatus:
        """Ask Meta which key it holds and whether its signature is valid; the status is
        stored only when that key is ours."""
        connection_id = await asyncio.to_thread(_connection_of, tenant_id, phone_row_id)
        key = await asyncio.to_thread(_newest, tenant_id, phone_row_id)
        if key is None:
            raise FlowKeyNotFound(f"number {phone_row_id} has no Flow key")
        client = await self._clients(tenant_id=tenant_id, connection_id=connection_id)
        remote = await client.get_business_public_key()
        # Whitespace is not significant in a PEM and Meta may reflow it.
        is_ours = "".join((remote.public_key_pem or "").split()) == "".join(
            key.public_key_pem.split()
        )

        def store() -> None:
            with tenant_session(tenant_id, independent=True) as session:
                session.execute(
                    text(
                        "UPDATE whatsapp_flow_keys SET meta_signature_status = :status "
                        "WHERE id = :id"
                    ),
                    {"status": remote.signature_status if is_ours else None, "id": key.id},
                )

        await asyncio.to_thread(store)
        return FlowKeyStatus(remote.signature_status, is_ours)

    async def reupload_for_alert(self, *, tenant_id: UUID, waba_id: str, event_id: UUID) -> int:
        """Upload again the key of every number of the WABA that has one, once per webhook
        event; returns how many numbers have theirs uploaded for it, now or in an earlier try
        (0 = there is no key to upload). The alert names a Flow, not a number, and a
        Flow can be sent from any number of its WABA. Every number is tried; then the first
        error is raised, and the retried event covers only what is missing."""

        def numbers() -> list[UUID]:
            with tenant_session(tenant_id) as session:
                return list(
                    session.scalars(
                        text(
                            """
                            SELECT p.id FROM whatsapp_phone_numbers p
                             WHERE p.waba_id = :waba AND EXISTS (
                                SELECT 1 FROM whatsapp_flow_keys k
                                 WHERE k.phone_number_row_id = p.id)
                             ORDER BY p.id
                            """
                        ),
                        {"waba": waba_id},
                    )
                )

        uploaded = 0
        failure: Exception | None = None
        for phone_row_id in await asyncio.to_thread(numbers):
            try:
                connection_id = await asyncio.to_thread(_connection_of, tenant_id, phone_row_id)
                with _number_lock(tenant_id, phone_row_id):
                    key = await asyncio.to_thread(_newest, tenant_id, phone_row_id)
                    if key is None:
                        continue
                    if key.last_alert_event_id != event_id:
                        await self._upload(tenant_id, phone_row_id, connection_id, key, event_id)
                    uploaded += 1
            except Exception as exc:  # noqa: BLE001 - re-raised below, after the other numbers
                logger.error(
                    "whatsapp flow key re-upload failed: tenant=%s phone_row_id=%s error=%s",
                    tenant_id,
                    phone_row_id,
                    type(exc).__name__,
                )
                failure = failure or exc
        if failure is not None:
            raise failure
        return uploaded


def production_flow_key_service() -> FlowKeyService:
    """Resolver-built clients. Imports resolved here so importing this module needs no Meta
    settings."""
    from qualify_api.config import MetaOAuthSettings  # noqa: PLC0415
    from qualify_api.whatsapp.outbox import ResolverClientFactory  # noqa: PLC0415

    encryptor = DevEncryptor()
    return FlowKeyService(ResolverClientFactory(MetaOAuthSettings.from_env(), encryptor), encryptor)


__all__ = [
    "FlowKey",
    "FlowKeyBusy",
    "FlowKeyNotFound",
    "FlowKeyService",
    "FlowKeyStatus",
    "private_keys_for_number",
    "production_flow_key_service",
]
