"""Founder's report 2026-11-30 (m-25192037): a WhatsApp chat whose business messages are
a sticker, a photo whose chat copy was purged (its catalog source survives), a photo with
nothing left, a list menu and reply buttons — each a `messages` row joined to a `sent`
outbox row by wamid, as the sender leaves them.

Writes into the harness's database through `tenant_session`, and the files into the
harness's FAKE bucket directory (`conftest.OBJECTS_DIR`), never R2. Nothing is queued:
every outbox row is born `sent`.
"""

from __future__ import annotations

import io
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .chat_fixtures import _message, _on_local_day, _tenant_zone


def _picture(color: tuple[int, int, int], fmt: str, frames: int = 1) -> io.BytesIO:
    from PIL import Image

    pictures = [
        Image.new("RGB", (512, 512), tuple((c + 70 * i) % 256 for c in color))
        for i in range(frames)
    ]
    buf = io.BytesIO()
    if frames > 1:
        pictures[0].save(buf, fmt, save_all=True, append_images=pictures[1:], duration=400)
    else:
        pictures[0].save(buf, fmt)
    buf.seek(0)
    return buf


def _list_payload() -> dict[str, Any]:
    return {
        "type": "interactive",
        "interactive": {
            "type": "list",
            "header": {"type": "text", "text": "Menú de la casa"},
            "body": {"text": "¿Qué te provoca hoy?"},
            "footer": {"text": "Precios con IVA"},
            "action": {
                "button": "Ver el menú",
                "sections": [
                    {
                        "title": "Shawarmas",
                        "rows": [
                            {"id": "a", "title": "Mixto", "description": "Pollo y carne"},
                            {"id": "b", "title": "Pollo", "description": "Con salsa de ajo"},
                        ],
                    },
                    {
                        "title": "Ensaladas",
                        "rows": [{"id": "c", "title": "César"}, {"id": "d", "title": "Griega"}],
                    },
                ],
            },
        },
    }


def _buttons_payload() -> dict[str, Any]:
    return {
        "type": "interactive",
        "interactive": {
            "type": "button",
            "body": {"text": "¿Cómo quieres pagar?"},
            "action": {
                "buttons": [
                    {"type": "reply", "reply": {"id": "1", "title": "Transferencia"}},
                    {"type": "reply", "reply": {"id": "2", "title": "Efectivo"}},
                ]
            },
        },
    }


def seed_sent_previews(
    tenant_id: uuid.UUID,
    connection_id: uuid.UUID,
    objects_dir: Path,
    *,
    now: datetime | None = None,
) -> str:
    """Seed «Sofía Rueda» on the number `connection_id`; returns her thread id."""
    from qualify_api.inbox.models import Thread
    from qualify_api.tenancy.models import Brand
    from qualify_api.whatsapp.models import WhatsAppOutboxItem
    from qualify_shared.db.session import tenant_session
    from qualify_shared.objects.local_dir import LocalDirObjectStore
    from sqlalchemy import select

    now = now or datetime.now(UTC)
    ago = _on_local_day(now, _tenant_zone(tenant_id))
    store = LocalDirObjectStore(objects_dir)
    with tenant_session(tenant_id) as session:
        brand_id = session.scalar(select(Brand.id).order_by(Brand.created_at))
        sticker_key = f"seasonal/{tenant_id}/{brand_id}/navidad/{uuid.uuid4()}-1.webp"
        copy_key = f"t/{tenant_id}/whatsapp/outbound/{connection_id}/{uuid.uuid4()}.jpg"
        source_key = f"t/{tenant_id}/catalog/{uuid.uuid4()}.jpg"
        gone_key = f"t/{tenant_id}/whatsapp/outbound/{connection_id}/{uuid.uuid4()}.jpg"
        store.put(sticker_key, _picture((20, 160, 140), "WEBP", frames=3), "image/webp")
        # the chat copy is NOT written (purged); its catalog source survives
        store.put(source_key, _picture((200, 120, 40), "JPEG"), "image/jpeg")
        sofia = Thread(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            connection_id=connection_id,
            channel="whatsapp",
            external_thread_id="573009998877",
            status="open",
            last_message_at=ago(timedelta(minutes=1)),
            last_inbound_at=ago(timedelta(minutes=20)),
            counterpart_name="Sofía Rueda",
        )
        session.add(sofia)
        session.flush()
        session.add(
            _message(sofia, direction="inbound", at=ago(timedelta(minutes=20)), text="Hola")
        )
        sends: list[tuple[str, dict[str, Any], dict[str, Any] | None]] = [
            (
                "Sticker",
                {"type": "sticker", "sticker": {"id": "e2e-st"}},
                {
                    "kind": "seasonal_media",
                    "object_key": sticker_key,
                    "content_type": "image/webp",
                    "media_kind": "sticker",
                    "brand_id": str(brand_id),
                },
            ),
            (
                "Así quedó tu shawarma",
                {"type": "image", "image": {"id": "e2e-im", "caption": "Así quedó tu shawarma"}},
                {
                    "kind": "product",
                    "object_key": copy_key,
                    "source_key": source_key,
                    "content_type": "image/jpeg",
                    "product_id": "e2e-p1",
                    "filename": "Shawarma mixto",
                },
            ),
            (
                "Foto de ayer",
                {"type": "image", "image": {"id": "e2e-gone", "caption": "Foto de ayer"}},
                {"kind": "photo", "object_key": gone_key, "content_type": "image/jpeg"},
            ),
            ("¿Qué te provoca hoy?", _list_payload(), {"kind": "menu"}),
            ("¿Cómo quieres pagar?", _buttons_payload(), None),
        ]
        for i, (text, payload, attachment) in enumerate(sends):
            at = ago(timedelta(minutes=15 - 3 * i))
            message = _message(sofia, direction="outbound", at=at, text=text, status="delivered")
            session.add(message)
            session.add(
                WhatsAppOutboxItem(
                    id=uuid.uuid4(),
                    tenant_id=tenant_id,
                    connection_id=connection_id,
                    thread_id=sofia.id,
                    kind="reply",
                    payload={"messaging_product": "whatsapp", "to": "573009998877", **payload},
                    attachment=attachment,
                    status="sent",
                    wamid=message.external_message_id,
                    next_attempt_at=at,
                    created_at=at,
                    preview_text=text,
                )
            )
    return str(sofia.id)
