"""Invented businesses for the performance baseline. LOCAL database only.

    python docs/auditoria-codigo/medicion/sembrar.py <businesses> <chats> <messages> <pieces> <out.json>

Each business gets a finished Brand Kit, a WhatsApp and an Instagram account without credentials,
chats, products and approved/pending pieces (rows only: no file, no vendor call). Run it before
the app starts: the fake sign-in reads its users once.
"""

from __future__ import annotations

import json
import os
import sys
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT)]
for name, value in os.environ.items():
    if name.endswith("_DSN") and value and "localhost" not in value and "127.0.0.1" not in value:
        raise SystemExit(f"{name} is not local: refusing to write")
if os.environ.get("QUALIFY_AUTH_FAKE") != "1":
    raise SystemExit("QUALIFY_AUTH_FAKE=1 is required")

from qualify_api.auth.registry import default_auth_provider  # noqa: E402
from qualify_api.auth.service import register_business  # noqa: E402
from qualify_api.catalog.models import BrandProduct  # noqa: E402
from qualify_api.creative import models as orm  # noqa: E402
from qualify_api.creative.brand_kit_store import BrandKitStore  # noqa: E402
from qualify_api.creative.brand_service import BrandKitService  # noqa: E402
from qualify_api.inbox.models import Thread  # noqa: E402
from qualify_api.tenancy.models import Brand, User  # noqa: E402
from qualify_creative.schemas import BrandKit, CopyPayload, ToneAxes  # noqa: E402
from qualify_shared.db.session import tenant_session  # noqa: E402
from sqlalchemy import select  # noqa: E402

from tests.e2e.chat_fixtures import _message, seed_chats  # noqa: E402

PASSWORD = "medicion-clave-segura"


def chats(tenant: uuid.UUID, connection: uuid.UUID, count: int, messages: int) -> None:
    now = datetime.now(UTC)
    with tenant_session(tenant) as session:
        for i in range(count):
            last = now - timedelta(minutes=7 * i + 1)
            row = Thread(
                id=uuid.uuid4(),
                tenant_id=tenant,
                connection_id=connection,
                channel="whatsapp",
                external_thread_id=f"5730066{i:05d}",
                status="open",
                last_message_at=last,
                last_inbound_at=last,
                counterpart_name=f"Cliente {i:03d}",
            )
            session.add(row)
            session.flush()
            for n in range(messages):
                back = messages - 1 - n
                session.add(
                    _message(
                        row,
                        direction="inbound" if back % 2 == 0 else "outbound",
                        at=last - timedelta(minutes=3 * back),
                        text=f"Mensaje {n + 1} del cliente {i:03d}: ¿tienen domicilio hoy?",
                        status="read",
                    )
                )


def pieces(tenant: uuid.UUID, user: uuid.UUID, count: int) -> None:
    now = datetime.now(UTC)
    with tenant_session(tenant) as session:
        brand = session.scalar(select(Brand.id).order_by(Brand.created_at))
        for i in range(12):
            session.add(
                BrandProduct(
                    id=uuid.uuid4(),
                    tenant_id=tenant,
                    brand_id=brand,
                    name=f"Producto {i:02d}",
                    slug=f"medicion-{i}",
                    description="Con papas y salsa de ajo",
                    price_amount=Decimal("25000"),
                    price_currency="COP",
                    position=i + 10,
                    is_active=True,
                )
            )
        for i in range(count):
            brief, draft, version = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
            session.add(
                orm.ContentBrief(
                    id=brief,
                    tenant_id=tenant,
                    brand_id=brand,
                    objective="consideration",
                    topic=f"Pieza {i:03d}",
                    platform="instagram",
                    format="feed_4_5",
                    intent="organic",
                    content_type="promotion",
                    image_route="template_only",
                    variants_requested=1,
                    constraints={},
                    kind="static_flyer",
                    media={},
                    created_by=user,
                )
            )
            session.flush()
            row = orm.ContentDraft(
                id=draft,
                tenant_id=tenant,
                brand_id=brand,
                brief_id=brief,
                status="pending_review" if i % 2 else "approved",
                pipeline_version="medicion-v1",
                title=f"Pieza {i:03d}",
                revision=1,
                created_at=now - timedelta(hours=i),
            )
            session.add(row)
            session.flush()
            session.add(
                orm.PieceVersion(
                    id=version,
                    tenant_id=tenant,
                    brand_id=brand,
                    draft_id=draft,
                    revision=1,
                    status="active",
                    model_id="medicion",
                    pipeline_version="medicion-v1",
                    brief_id=brief,
                )
            )
            session.flush()
            row.active_version_id = version
            copy = CopyPayload(hook="", caption=f"Texto de la pieza {i}", cta="", hashtags=())
            session.add(
                orm.CopyVariant(
                    id=uuid.uuid4(),
                    tenant_id=tenant,
                    draft_id=draft,
                    version_id=version,
                    ordinal=0,
                    copy=copy.model_dump(mode="json"),
                    fidelity={"passed": True},
                    model_id="medicion",
                )
            )
            session.add(
                orm.ImageAsset(
                    id=uuid.uuid4(),
                    tenant_id=tenant,
                    draft_id=draft,
                    version_id=version,
                    media_url="",
                    object_key=f"t/{tenant}/generated/{draft}/1.png",
                    content_type="image/png",
                    media_type="image",
                    position=0,
                )
            )


def business(number: int, n_chats: int, n_messages: int, n_pieces: int) -> dict[str, str]:
    email = f"medicion-{uuid.uuid4().hex[:8]}@example.com"
    register_business(
        default_auth_provider(),
        business_name=f"Medición {number}",
        email=email,
        password=PASSWORD,
        country="CO",
        timezone="America/Bogota",
        currency="COP",
    )
    from qualify_shared.db.admin import admin_session

    with admin_session() as session:
        tenant, user = session.execute(
            select(User.tenant_id, User.id).where(User.email == email)
        ).one()
    with tenant_session(tenant) as session:
        brand = session.scalar(select(Brand.id).order_by(Brand.created_at))
    tone = ToneAxes(formal_casual=50, sober_enthusiastic=50, technical_plain=50, brief_elaborate=50)
    kit = BrandKit(
        brand_id=brand,
        positioning="Arepas hechas al momento",
        audience="Vecinos del barrio",
        tone_axes=tone,
    )
    BrandKitService().upsert_kit(tenant_id=tenant, brand_id=brand, kit=kit, user_id=user)
    BrandKitStore().set_document_key(
        tenant_id=tenant,
        brand_id=brand,
        document="connect",
        key="progress",
        value={"completed": True},
    )
    seed_chats(tenant, user)
    with tenant_session(tenant) as session:
        connection = session.scalar(
            select(Thread.connection_id).where(Thread.channel == "whatsapp").limit(1)
        )
    chats(tenant, connection, n_chats, n_messages)
    pieces(tenant, user, n_pieces)
    return {"email": email, "password": PASSWORD, "tenant": str(tenant), "user": str(user)}


if __name__ == "__main__":
    how_many, n_chats, n_messages, n_pieces = map(int, sys.argv[1:5])
    made = [business(i, n_chats, n_messages, n_pieces) for i in range(how_many)]
    Path(sys.argv[5]).write_text(json.dumps(made, indent=1), encoding="utf-8")
    print(f"{len(made)} businesses -> {sys.argv[5]}")
