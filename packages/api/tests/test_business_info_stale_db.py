"""`db`-marked (m-25017300 §7): which unpublished pieces still show the old hours, counted
once each by where the owner finds it, and never another business's."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session
from sqlalchemy import select, text

from qualify_api.auth import start_brand_kit_draft
from qualify_api.business_info import (
    BusinessInfoService,
    PostgresBusinessInfoRepository,
    Shift,
    stale,
)
from qualify_api.business_info.stale import (
    StaleCounts,
    StalePieces,
    has_published_menu,
    stale_pieces,
)
from qualify_api.connections.models import PlatformApp, SocialConnection
from qualify_api.creative import brand_style
from qualify_api.creative.fsm import GENERATED
from qualify_api.creative.image_pipeline.style_layer import drawable_document
from qualify_api.creative.layer_store import append_layer, leaf_of, load_business_facts
from qualify_api.creative.media import LayerWrite
from qualify_api.creative.models import PieceLayer
from qualify_api.creative.service import PostgresContentRepository
from qualify_api.planner.models import CalendarEvent
from qualify_api.whatsapp.models import WhatsAppMenu, WhatsAppMenuVersion, WhatsAppPhoneNumber

from .test_base_photos_db import _still
from .test_brand_style_db import _new
from .test_piece_layers_db import _piece
from .test_style_layer import _style

pytestmark = pytest.mark.db


def _business() -> tuple[UUID, UUID, UUID]:
    email = f"viejas-{uuid4().hex[:8]}@example.com"
    tenant = start_brand_kit_draft(
        email, country="CO", timezone="America/Bogota", currency="COP"
    ).tenant_id
    with tenant_session(tenant) as session:
        brand, user = session.execute(
            text(
                "SELECT b.id, u.id FROM brands b, users u WHERE b.tenant_id = :t"
                " AND u.tenant_id = :t LIMIT 1"
            ),
            {"t": tenant},
        ).one()
    return tenant, brand, user


def _hours(tenant: UUID, brand: UUID, user: UUID, closes: int) -> str:
    BusinessInfoService(PostgresBusinessInfoRepository()).save_hours(
        tenant_id=tenant,
        brand_id=brand,
        user_id=user,
        shifts=[Shift(day, time(16), time(closes)) for day in range(1, 8)],
    )
    value = load_business_facts(tenant, brand).hours
    assert value
    return value


def _layer(kind: str, value: str) -> LayerWrite:
    spec = {"layout_id": "plate", "info_blocks": [{"kind": kind, "value": value}]}
    return LayerWrite(
        spec=spec,
        spec_sha256=uuid4().hex * 2,
        layout_id="plate",
        layout_version=1,
        model_id="claude-sonnet-5-5",
        prompt_version="capa-v1",
    )


def _written(tenant: UUID, draft: UUID, layer: LayerWrite):
    still = _still(tenant, draft, 0)
    if layer.style_version_id is None:
        return replace(still, layer=layer)
    return replace(still, layer=layer, params={**still.params, "composer": "brand_still"})


def _generated(
    tenant: UUID,
    kind: str,
    value: str,
    status: str = "generated",
    layer: LayerWrite | None = None,
) -> UUID:
    brand, draft, _ = _piece(tenant, version=False)
    PostgresContentRepository().finish_generation(
        tenant_id=tenant,
        draft_id=draft,
        brand_id=brand,
        new_status=GENERATED,
        failure_reason=None,
        variants=(),
        usage=(),
        spent_usd=Decimal(0),
        media=(_written(tenant, draft, layer or _layer(kind, value)),),
    )
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE content_drafts SET status = :s WHERE id = :d"),
            {"s": status, "d": draft},
        )
    return draft


def _connection(tenant: UUID, brand: UUID, user: UUID) -> UUID:
    platform, connection = uuid4(), uuid4()
    with admin_session() as session:
        session.add(
            PlatformApp(
                id=platform, app_id=f"t-{platform}", secret_ref="env:T", api_version="v23.0"
            )
        )
    with tenant_session(tenant) as session:
        session.add(
            SocialConnection(
                id=connection,
                tenant_id=tenant,
                brand_id=brand,
                platform_app_id=platform,
                platform="whatsapp",
                account_type="business",
                external_account_id=f"ig-{connection}",
                external_username="negocio",
                granted_scopes=[],
                status="active",
                access_posture="development",
                current_credential_version=1,
                connected_by_user_id=user,
            )
        )
    return connection


def _event(tenant: UUID, brand: UUID, user: UUID, connection: UUID, draft: UUID, status: str):
    with tenant_session(tenant) as session:
        session.add(
            CalendarEvent(
                tenant_id=tenant,
                brand_id=brand,
                post_id=draft,
                connection_id=connection,
                scheduled_at=datetime.now(UTC) + timedelta(days=2),
                scheduled_tz="America/Bogota",
                status=status,
                created_by_user_id=user,
            )
        )


def test_each_unpublished_piece_counts_once_and_published_ones_never() -> None:
    tenant, brand, user = _business()
    old = _hours(tenant, brand, user, closes=23)
    connection = _connection(tenant, brand, user)
    scheduled = _generated(tenant, "hours", old, "approved")
    _event(tenant, brand, user, connection, scheduled, "scheduled")
    _generated(tenant, "hours", old, "approved")
    _generated(tenant, "hours", old)
    published = _generated(tenant, "hours", old, "approved")
    _event(tenant, brand, user, connection, published, "published")
    _generated(tenant, "hours", old, "published")
    _generated(tenant, "hours", old, "rejected")
    assert stale_pieces(tenant, brand) == StalePieces()  # nothing changed yet

    _hours(tenant, brand, user, closes=22)

    assert stale_pieces(tenant, brand) == StalePieces(
        hours=StaleCounts(week=1, pending=1, approved=1)
    )
    # nothing was touched
    with tenant_session(tenant) as session:
        assert session.scalar(
            select(CalendarEvent.status).where(CalendarEvent.post_id == scheduled)
        ) == ("scheduled")
    other, other_brand, _ = _business()
    assert stale_pieces(other, brand) == StalePieces()  # RLS: not another business's
    assert stale_pieces(other, other_brand) == StalePieces()


def test_a_piece_drawn_with_the_brand_style_counts_too() -> None:
    tenant, brand, user = _business()
    old = _hours(tenant, brand, user, closes=23)
    version = brand_style.save_version(
        tenant_id=tenant, brand_id=brand, version=_new(drawable_document(_style()))
    )
    spec = {"layout_id": "hours", "content": {"hours": {"range": old}}}
    layer = replace(
        _layer("hours", old),
        spec=spec,
        layout_id="hours",
        style_version_id=version,
        recipe_variant_id="hours.icon_corner",
    )
    _generated(tenant, "hours", old, layer=layer)
    assert stale_pieces(tenant, brand) == StalePieces()
    _hours(tenant, brand, user, closes=22)
    assert stale_pieces(tenant, brand).hours == StaleCounts(pending=1)


def test_the_scheduled_and_the_newest_are_read_and_no_more(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert stale.RECENT_PIECES == 200
    monkeypatch.setattr(stale, "RECENT_PIECES", 2)
    tenant, brand, user = _business()
    old = _hours(tenant, brand, user, closes=23)
    oldest_scheduled = _generated(tenant, "hours", old, "approved")
    connection = _connection(tenant, brand, user)
    _event(tenant, brand, user, connection, oldest_scheduled, "scheduled")
    for _ in range(4):
        _generated(tenant, "hours", old)
    _hours(tenant, brand, user, closes=22)
    assert stale_pieces(tenant, brand).hours == StaleCounts(week=1, pending=2)
    [scheduled] = stale.stale_scheduled(tenant, brand)
    assert scheduled.draft_id == oldest_scheduled and scheduled.scheduled_at is not None
    assert stale.stale_piece(tenant, brand, oldest_scheduled) == scheduled
    assert stale.stale_piece(tenant, brand, uuid4()) is None


def test_only_the_current_layer_counts() -> None:
    tenant, brand, user = _business()
    old = _hours(tenant, brand, user, closes=23)
    draft = _generated(tenant, "hours", old)
    new = _hours(tenant, brand, user, closes=22)
    assert stale_pieces(tenant, brand).hours.pending == 1
    with tenant_session(tenant) as session:
        version = session.scalar(select(PieceLayer.version_id).where(PieceLayer.draft_id == draft))
        root = leaf_of(session, version_id=version, position=0)
        append_layer(session, parent=root, layer=_layer("hours", new), source="model")
    assert stale_pieces(tenant, brand) == StalePieces()


def _publish_menu(tenant: UUID, brand: UUID, connection: UUID) -> None:
    menu = uuid4()
    with tenant_session(tenant) as session:
        phone = WhatsAppPhoneNumber(
            connection_id=connection,
            tenant_id=tenant,
            brand_id=brand,
            phone_number_id=str(connection.int)[:20],
            waba_id=f"waba-{connection}",
            display_phone_number="+57 300 000 0000",
        )
        session.add(phone)
        session.flush()
        row = WhatsAppMenu(id=menu, tenant_id=tenant, phone_number_row_id=phone.id, name="Menú")
        session.add(row)
        session.flush()
        version = WhatsAppMenuVersion(
            tenant_id=tenant, menu_id=menu, version=1, definition={}, engine_version="1"
        )
        session.add(version)
        session.flush()
        row.published_version_id = version.id


def test_a_published_menu_is_seen() -> None:
    tenant, brand, user = _business()
    assert has_published_menu(tenant, brand) is False
    _publish_menu(tenant, brand, _connection(tenant, brand, user))
    assert has_published_menu(tenant, brand) is True
