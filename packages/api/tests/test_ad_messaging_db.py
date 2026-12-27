"""Real custody, attribution, isolation, raw retention and consent purge regressions."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx
import pytest
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session
from qualify_shared.db.webhook import webhook_worker_session
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from qualify_api.ads.enhancements import BrandEnhancementSettings, compose_brand_policy
from qualify_api.ads.errors import MarketingError
from qualify_api.ads.messaging import MessagingTarget
from qualify_api.ads.messaging_attribution import (
    attribute_inbound_message,
    promotion_conversation_count,
    promotion_interest_counts,
)
from qualify_api.ads.messaging_destinations import (
    LINK_GUIDE,
    PENDING,
    READY,
    UNKNOWN,
    check_messaging_destinations,
)
from qualify_api.ads.promotion_repository import PostgresPromotionRepository
from qualify_api.ads.promotions import PromotionRequest
from qualify_api.connections.models import PlatformApp, SocialConnection
from qualify_api.conversations.repository import PostgresConversationRepository
from qualify_api.intent.composition import CURRENT_INTENT_VERSION
from qualify_api.intent.contract import IntentSignal
from qualify_api.intent.repository import PostgresIntentRepository
from qualify_api.tenancy.acting import acting_login
from qualify_api.tenancy.models import Brand, Tenant, TenantMember, User
from qualify_api.webhooks.receiver import record_delivery
from qualify_api.webhooks.repository import ClaimedEvent
from qualify_api.whatsapp.chats import PostgresChatRepository
from qualify_api.whatsapp.models import WhatsAppPhoneNumber

pytestmark = pytest.mark.db


@pytest.fixture
def messaging_world():
    return _world()


def _world():
    tenant, brand, user, login, source, target, phone_row, published = (uuid4() for _ in range(8))
    ig_id, phone_id, waba_id, ad_id = (str(uuid4().int) for _ in range(4))
    now = datetime.now(UTC)
    with admin_session() as s:
        s.add(
            Tenant(
                id=tenant, name="Messaging", country="CO", timezone="America/Bogota", currency="COP"
            )
        )
        s.flush()
        app = PlatformApp(app_id=str(uuid4()), secret_ref="test", api_version="v26.0")
        s.add_all(
            [
                app,
                Brand(id=brand, tenant_id=tenant, name="Messaging brand"),
                User(
                    id=user,
                    tenant_id=tenant,
                    auth_user_id=login,
                    email=f"{user}@test.invalid",
                    display_name="Owner",
                ),
            ]
        )
        s.flush()
        app_id = app.id
        s.add(TenantMember(tenant_id=tenant, user_id=user, role="owner"))
    with tenant_session(tenant) as s:
        for connection, platform, external in (
            (source, "instagram", ig_id),
            (target, "whatsapp", phone_id),
        ):
            s.add(
                SocialConnection(
                    id=connection,
                    tenant_id=tenant,
                    brand_id=brand,
                    platform_app_id=app_id,
                    platform=platform,
                    account_type="business",
                    external_account_id=external,
                    linked_page_id="7" if platform == "instagram" else None,
                    granted_scopes=["instagram_manage_messages", "whatsapp_business_messaging"],
                    status="active",
                    access_posture="development",
                    current_credential_version=1,
                    connected_by_user_id=user,
                )
            )
        s.flush()
        s.add(
            WhatsAppPhoneNumber(
                id=phone_row,
                tenant_id=tenant,
                brand_id=brand,
                connection_id=target,
                waba_id=waba_id,
                phone_number_id=phone_id,
                display_phone_number="584240000000",
            )
        )
        s.execute(
            text("""
            INSERT INTO publish_attempts
                (id,tenant_id,connection_id,idempotency_key,media_product_type,
                 adapter_version,status,published_media_id,settled_at,caption)
            VALUES (:id,:tenant,:connection,:key,'REELS','test','published','777',:now,
                    'Una publicación de este negocio')
        """),
            {
                "id": published,
                "tenant": tenant,
                "connection": source,
                "key": str(uuid4()),
                "now": now,
            },
        )
    return dict(
        tenant=tenant,
        brand=brand,
        user=user,
        login=login,
        source=source,
        target=target,
        phone_row=phone_row,
        published=published,
        ig_id=ig_id,
        phone_id=phone_id,
        waba_id=waba_id,
        ad_id=ad_id,
        now=now,
    )


def _promotion(world, channel, *, legacy=False, greeting=None):
    w = world
    target = MessagingTarget(
        "WHATSAPP" if channel == "whatsapp" else "INSTAGRAM_DIRECT",
        w["source"],
        w["target"] if channel == "whatsapp" else w["source"],
        "7",
        1,
        1,
        w["phone_id"] if channel == "whatsapp" else "",
        "584240000000" if channel == "whatsapp" else "",
    )
    request = PromotionRequest(
        w["tenant"],
        w["brand"],
        str(uuid4()),
        str(uuid4().int),
        "OUTCOME_TRAFFIC" if legacy else "OUTCOME_ENGAGEMENT",
        "LEARN_MORE" if legacy else target.cta_type,
        "https://example.org" if legacy else "",
        "lifetime",
        10000,
        "COP",
        w["now"],
        w["now"] + timedelta(days=2),
        w["user"],
        w["now"],
        publish_attempt_id=w["published"],
        source_media_id="777",
        creative={}
        if legacy
        else target.creative(
            source_media_id="777",
            instagram_user_id=w["ig_id"],
            page_welcome_message=greeting.page_welcome_message() if greeting else "",
        ),
        greeting_snapshot=greeting.snapshot() if greeting else {},
        messaging_snapshot={} if legacy else target.snapshot(),
        adset_options={} if legacy else target.adset_options(),
    )
    request = compose_brand_policy(
        request, BrandEnhancementSettings(request.tenant_id, request.brand_id)
    )
    promotion = PostgresPromotionRepository().create_or_get(request)
    with tenant_session(w["tenant"]) as s:
        s.execute(
            text("UPDATE ad_promotions SET meta_ad_id=:ad WHERE id=:id"),
            {"ad": w["ad_id"], "id": promotion.id},
        )
    return promotion


def _record(world, channel, *, mid="mid.1", raw_before_phone=False, entry=None, sender="customer"):
    w = world
    if channel == "whatsapp":
        value = {
            "messaging_product": "whatsapp",
            "metadata": {
                "phone_number_id": w["phone_id"],
                "display_phone_number": "584240000000",
            },
            "messages": [
                {
                    "id": mid,
                    "from": sender,
                    "timestamp": "1760616000",
                    "type": "text",
                    "text": {"body": "hola"},
                    "referral": {"source_type": "ad", "source_id": w["ad_id"]},
                }
            ],
        }
        payload = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "id": entry or w["waba_id"],
                    "changes": [{"field": "messages", "value": value}],
                }
            ],
        }
    else:
        value = {
            "sender": {"id": sender},
            "recipient": {"id": w["ig_id"]},
            "timestamp": 1760616000000,
            "message": {
                "mid": mid,
                "text": "hola",
                "referral": {
                    "source": "ADS",
                    "type": "OPEN_THREAD",
                    "ad_id": w["ad_id"],
                },
            },
        }
        payload = {"object": "instagram", "entry": [{"id": w["ig_id"], "messaging": [value]}]}
    recorded = record_delivery(body=json.dumps(payload).encode(), signature_header="sha256=fixture")
    with webhook_worker_session() as s:
        event_id = s.execute(
            text("SELECT id FROM meta_webhook_events WHERE delivery_id=:id"),
            {"id": recorded.delivery_id},
        ).scalar_one()
    return ClaimedEvent(
        event_id,
        recorded.delivery_id,
        payload["object"],
        payload["entry"][0]["id"],
        "messages",
        value,
        1,
    )


def _message(world, channel, *, mid="mid.1", thread=None, sender="customer"):
    w = world
    thread = thread or uuid4()
    message = uuid4()
    connection = w["target"] if channel == "whatsapp" else w["source"]
    with tenant_session(w["tenant"]) as s:
        s.execute(
            text("""INSERT INTO threads
            (id,tenant_id,connection_id,channel,external_thread_id,status)
            VALUES (:thread,:tenant,:connection,:channel,:sender,'open')
            ON CONFLICT DO NOTHING"""),
            {
                "thread": thread,
                "tenant": w["tenant"],
                "connection": connection,
                "channel": channel,
                "sender": sender,
            },
        )
        s.execute(
            text("""INSERT INTO messages
            (id,tenant_id,thread_id,connection_id,external_message_id,direction,
             author_external_id,text,shape_version)
            VALUES (:id,:tenant,:thread,:connection,:mid,'inbound',:sender,'hola','test')"""),
            {
                "id": message,
                "tenant": w["tenant"],
                "thread": thread,
                "connection": connection,
                "mid": mid,
                "sender": sender,
            },
        )
    return dict(
        tenant_id=w["tenant"],
        connection_id=connection,
        thread_id=thread,
        external_message_id=mid,
        channel=channel,
        referral=None,
    )


@pytest.mark.parametrize("channel", ["whatsapp", "dm"])
def test_attribution_is_message_scoped_idempotent_tenant_scoped_and_counts_threads(
    messaging_world, channel
):
    w = messaging_world
    promotion = _promotion(w, channel)
    event = _record(w, channel)
    kwargs = _message(w, channel)
    assert attribute_inbound_message(event=event, **kwargs)
    assert not attribute_inbound_message(event=event, **kwargs)
    second = _message(w, channel, mid="mid.2", thread=kwargs["thread_id"])
    assert not attribute_inbound_message(event=event, **second)
    second_event = _record(w, channel, mid="mid.2")
    assert attribute_inbound_message(event=second_event, **second)
    with acting_login(w["login"]):
        assert promotion_conversation_count(tenant_id=w["tenant"], promotion_id=promotion.id) == 1
    with tenant_session(uuid4()) as s:
        assert s.execute(text("SELECT count(*) FROM ad_message_attributions")).scalar_one() == 0
    if channel == "dm":
        records = PostgresConversationRepository().list_messages(
            tenant_id=w["tenant"],
            thread_id=kwargs["thread_id"],
        )
    else:
        records = PostgresChatRepository().list_messages(
            tenant_id=w["tenant"],
            thread_id=kwargs["thread_id"],
            before=None,
            limit=50,
        )
    assert {r.ad_promotion_id for r in records} == {promotion.id}
    assert all(
        r.ad_origin_label == "Vino de un anuncio: Una publicación de este negocio" for r in records
    )


def test_a_renamed_chat_still_attributes_the_message_sent_without_a_number(messaging_world):
    """m-25418365."""
    w = messaging_world
    _promotion(w, "whatsapp")
    user_id, phone = "CO.13491208655302741918", "573001234567"
    event = _record(w, "whatsapp", sender=user_id)
    kwargs = _message(w, "whatsapp", sender=user_id)
    with tenant_session(w["tenant"]) as s:
        s.execute(
            text(
                "UPDATE threads SET external_thread_id=:phone, counterpart_user_id=:user "
                "WHERE id=:id"
            ),
            {"phone": phone, "user": user_id, "id": kwargs["thread_id"]},
        )
    assert attribute_inbound_message(event=event, **kwargs)
    assert not attribute_inbound_message(event=event, **kwargs)
    with tenant_session(w["tenant"]) as s:
        assert s.execute(text("SELECT count(*) FROM ad_message_attributions")).scalar_one() == 1


@pytest.mark.parametrize("channel", ["whatsapp", "dm"])
def test_legacy_promotion_never_gains_a_destination_from_current_brand(messaging_world, channel):
    w = messaging_world
    _promotion(w, channel, legacy=True)
    assert not attribute_inbound_message(event=_record(w, channel), **_message(w, channel))


@pytest.mark.parametrize("channel", ["whatsapp", "dm"])
def test_token_renewal_keeps_attributing_new_events_to_the_approved_ad(messaging_world, channel):
    """m-25072004: snapshot credential versions are provenance, not a condition."""
    w = messaging_world
    _promotion(w, channel)
    with tenant_session(w["tenant"]) as s:
        s.execute(
            text("""UPDATE social_connections SET current_credential_version=2
            WHERE id IN (:source,:target)"""),
            {"source": w["source"], "target": w["target"]},
        )
    assert attribute_inbound_message(event=_record(w, channel), **_message(w, channel))


@pytest.mark.parametrize("channel", ["whatsapp", "dm"])
def test_token_renewal_with_a_relinked_page_is_not_attributed(messaging_world, channel):
    w = messaging_world
    _promotion(w, channel)
    with tenant_session(w["tenant"]) as s:
        s.execute(
            text("""UPDATE social_connections SET current_credential_version=2
            WHERE id IN (:source,:target)"""),
            {"source": w["source"], "target": w["target"]},
        )
        s.execute(
            text("UPDATE social_connections SET linked_page_id='8' WHERE id=:source"),
            {"source": w["source"]},
        )
    assert not attribute_inbound_message(event=_record(w, channel), **_message(w, channel))


@pytest.mark.parametrize("channel", ["whatsapp", "dm"])
def test_reconnect_invalidates_frozen_event_custody(messaging_world, channel):
    w = messaging_world
    _promotion(w, channel)
    event, kwargs = _record(w, channel), _message(w, channel)
    with tenant_session(w["tenant"]) as s:
        s.execute(
            text("UPDATE social_connections SET current_credential_version=2 WHERE id=:id"),
            {"id": kwargs["connection_id"]},
        )
    assert not attribute_inbound_message(event=event, **kwargs)


def test_cross_waba_and_unproven_whatsapp_events_never_attributed(messaging_world):
    w = messaging_world
    _promotion(w, "whatsapp")
    event = _record(w, "whatsapp", entry="99999999999")
    assert not attribute_inbound_message(event=event, **_message(w, "whatsapp"))
    with webhook_worker_session() as s:
        assert (
            s.execute(text("SELECT ad_message_event_owner(:id)"), {"id": event.id}).scalar_one()
            is None
        )


def test_unowned_old_whatsapp_delivery_cannot_acquire_an_owner_on_replay(messaging_world):
    w = messaging_world
    _promotion(w, "whatsapp")
    with tenant_session(w["tenant"]) as s:
        s.execute(
            text("UPDATE social_connections SET status='revoked' WHERE id=:id"), {"id": w["target"]}
        )
    event = _record(w, "whatsapp")
    with tenant_session(w["tenant"]) as s:
        s.execute(
            text("UPDATE social_connections SET status='active' WHERE id=:id"), {"id": w["target"]}
        )
    duplicate = record_delivery(
        body=json.dumps(
            {
                "object": event.object,
                "entry": [
                    {"id": event.entry_id, "changes": [{"field": "messages", "value": event.value}]}
                ],
            }
        ).encode(),
        signature_header="sha256=fixture",
    )
    assert duplicate.duplicate_delivery and duplicate.changes_new == 0
    assert not attribute_inbound_message(event=event, **_message(w, "whatsapp"))


def test_frozen_custody_cannot_be_inserted_or_resolved_by_the_app_role(messaging_world):
    w = messaging_world
    event = _record(w, "whatsapp")
    with pytest.raises(DBAPIError, match="permission denied"), tenant_session(w["tenant"]) as s:
        s.execute(text("SELECT ad_message_event_owner(:id)"), {"id": event.id})
    with pytest.raises(DBAPIError, match="permission denied"), tenant_session(w["tenant"]) as s:
        s.execute(
            text("""INSERT INTO ad_messaging_event_owners
            (event_id,tenant_id,connection_id,phone_row_id,credential_version,connected_at,pipeline_version)
            VALUES (:event,:tenant,:connection,:phone,1,now(),'test') ON CONFLICT DO NOTHING"""),
            {
                "event": event.id,
                "tenant": w["tenant"],
                "connection": w["target"],
                "phone": w["phone_row"],
            },
        )
    with tenant_session(uuid4()) as s:
        assert s.execute(text("SELECT count(*) FROM ad_messaging_event_owners")).scalar_one() == 0


@pytest.mark.parametrize(
    "field,value",
    [
        ("source_connection_id", "other_connection"),
        ("target_connection_id", "other_connection"),
        ("source_credential_version", 2),
        ("target_credential_version", 2),
    ],
)
def test_repository_binds_destination_to_the_exact_source_and_phone(messaging_world, field, value):
    w = messaging_world
    promotion = _promotion(w, "whatsapp")
    values = dict(promotion.request)
    for key in ("tenant_id", "brand_id", "approved_by", "publish_attempt_id"):
        values[key] = UUID(values[key])
    for key in ("start_time", "end_time", "approved_at"):
        values[key] = datetime.fromisoformat(values[key])
    request = PromotionRequest(**values)
    snapshot = {
        **request.messaging_snapshot,
        field: str(uuid4()) if value == "other_connection" else value,
    }
    with pytest.raises(ValueError, match="destination does not match"):
        PostgresPromotionRepository().create_or_get(
            replace(
                request,
                request_key=str(uuid4()),
                messaging_snapshot=snapshot,
            )
        )
    with pytest.raises(ValueError, match="destination does not match"):
        PostgresPromotionRepository().create_or_get(
            replace(
                request,
                request_key=str(uuid4()),
                creative={**request.creative, "instagram_user_id": "999999999999"},
            )
        )


@pytest.mark.parametrize("channel", ["whatsapp", "dm"])
@pytest.mark.parametrize("purge_source", [False, True])
def test_raw_retention_preserves_derived_origin_but_purge_erases_it(
    messaging_world,
    channel,
    purge_source,
):
    w = messaging_world
    promotion = _promotion(w, channel)
    event, kwargs = _record(w, channel), _message(w, channel)
    assert attribute_inbound_message(event=event, **kwargs)
    with webhook_worker_session() as s:
        s.execute(text("DELETE FROM meta_webhook_events WHERE id=:id"), {"id": event.id})
    with acting_login(w["login"]):
        assert promotion_conversation_count(tenant_id=w["tenant"], promotion_id=promotion.id) == 1
    with tenant_session(w["tenant"]) as s:
        s.execute(
            text("UPDATE social_connections SET purge_started_at=now() WHERE id=:id"),
            {"id": w["source"] if purge_source else kwargs["connection_id"]},
        )
        assert s.execute(text("SELECT count(*) FROM ad_message_attributions")).scalar_one() == 0
    with acting_login(w["login"]):
        assert promotion_conversation_count(tenant_id=w["tenant"], promotion_id=promotion.id) == 0


@pytest.mark.asyncio
async def test_destination_read_is_unknown_on_missing_fields_and_rejects_late_context(
    messaging_world,
):
    w = messaging_world

    class Reader:
        async def read_page(self, page_id):
            return {"id": page_id}

    with acting_login(w["login"]):
        results = await check_messaging_destinations(
            tenant_id=w["tenant"],
            connection_id=w["source"],
            reader=Reader(),
        )
        assert results[1].linked is None and not results[1].available
        assert "No pudimos comprobar" in results[1].reason

    class FailingReader:
        def __init__(self, error):
            self.error = error

        async def read_page(self, page_id):
            raise self.error

    for error in (MarketingError("x", code=1), httpx.ConnectError("down")):
        with acting_login(w["login"]):
            failed = await check_messaging_destinations(
                tenant_id=w["tenant"], connection_id=w["source"], reader=FailingReader(error)
            )
        assert failed[1].linked is None and failed[1].reason == UNKNOWN

    class LateReader:
        async def read_page(self, page_id):
            with tenant_session(w["tenant"]) as s:
                s.execute(
                    text("UPDATE social_connections SET current_credential_version=2 WHERE id=:id"),
                    {"id": w["source"]},
                )
            return {"id": page_id, "has_whatsapp_number": True, "whatsapp_number": "584240000000"}

    with acting_login(w["login"]), pytest.raises(ValueError, match="cuentas cambiaron"):
        await check_messaging_destinations(
            tenant_id=w["tenant"],
            connection_id=w["source"],
            reader=LateReader(),
        )


# --- Creating ads that open a chat (m-24828980) ---


@pytest.mark.asyncio
async def test_only_an_exact_page_number_link_offers_whatsapp_with_its_target(
    messaging_world, monkeypatch
):
    w = messaging_world
    monkeypatch.setenv("QUALIFY_ADS_CHAT_GOAL", "1")

    class Reader:
        def __init__(self, payload):
            self.payload = payload

        async def read_page(self, page_id):
            return {"id": page_id, **self.payload}

    linked = {"has_whatsapp_number": True, "whatsapp_number": "+58 424 0000000"}
    with acting_login(w["login"]):
        instagram, whatsapp = await check_messaging_destinations(
            tenant_id=w["tenant"], connection_id=w["source"], reader=Reader(linked)
        )
        unlinked = await check_messaging_destinations(
            tenant_id=w["tenant"],
            connection_id=w["source"],
            reader=Reader({"has_whatsapp_number": False}),
        )
    assert whatsapp.target == MessagingTarget(
        "WHATSAPP", w["source"], w["target"], "7", 1, 1, w["phone_id"], "584240000000"
    )
    assert whatsapp.reason_code == "ready"
    assert instagram.target.destination_type == "INSTAGRAM_DIRECT"
    assert instagram.label == "Mensajes de Instagram"
    # The wizard offers the chat goal: an exact link is available with its target.
    assert whatsapp.available and instagram.available
    assert whatsapp.reason == READY == instagram.reason
    assert not unlinked[1].available and unlinked[1].target is None
    assert unlinked[1].reason == LINK_GUIDE and unlinked[1].reason_code == "unlinked"
    assert "Meta Business Suite" not in LINK_GUIDE + UNKNOWN
    # QUALIFY_ADS_CHAT_GOAL off (the default): the same exact target, not offered.
    monkeypatch.delenv("QUALIFY_ADS_CHAT_GOAL")
    with acting_login(w["login"]):
        instagram, whatsapp = await check_messaging_destinations(
            tenant_id=w["tenant"], connection_id=w["source"], reader=Reader(linked)
        )
    assert whatsapp.target is not None and instagram.target is not None
    assert not whatsapp.available and not instagram.available
    assert whatsapp.reason == PENDING == instagram.reason


def test_greeting_versions_are_append_only_tenant_scoped_and_idempotent(messaging_world):
    from qualify_api.ads.messaging_greeting import (
        GreetingUnavailable,
        current_greeting,
        save_greeting,
    )

    w = messaging_world
    with acting_login(w["login"]):
        assert current_greeting(tenant_id=w["tenant"], brand_id=w["brand"]) is None
        first = save_greeting(
            tenant_id=w["tenant"],
            brand_id=w["brand"],
            welcome_text="¡Hola!",
            questions=["¿Hacen domicilios?"],
            expected_version=0,
        )
        again = save_greeting(
            tenant_id=w["tenant"],
            brand_id=w["brand"],
            welcome_text=" ¡Hola! ",
            questions=["¿Hacen domicilios?", ""],
            expected_version=0,
        )
        assert again == first and first.version == 1
        with pytest.raises(GreetingUnavailable, match="cambió"):
            save_greeting(
                tenant_id=w["tenant"],
                brand_id=w["brand"],
                welcome_text="Buenas",
                questions=["¿Precios?"],
                expected_version=0,
            )
        second = save_greeting(
            tenant_id=w["tenant"],
            brand_id=w["brand"],
            welcome_text="Buenas",
            questions=["¿Precios?"],
            expected_version=1,
        )
        assert second.version == 2
        assert current_greeting(tenant_id=w["tenant"], brand_id=w["brand"]) == second
    with tenant_session(w["tenant"]) as s:
        row = s.execute(
            text("SELECT created_by,pipeline_version FROM ad_message_greetings WHERE version=1")
        ).one()
        assert row.created_by == w["login"] and row.pipeline_version == "ad-message-greeting-v1"
    with pytest.raises(DBAPIError), tenant_session(w["tenant"]) as s:
        s.execute(text("UPDATE ad_message_greetings SET welcome_text='x'"))
    with tenant_session(uuid4()) as s:
        assert s.execute(text("SELECT count(*) FROM ad_message_greetings")).scalar() == 0


def test_a_concurrent_save_of_the_same_text_is_a_harmless_double_submit(
    messaging_world, monkeypatch
):
    from qualify_api.ads import messaging_greeting as module

    w = messaging_world
    save = dict(tenant_id=w["tenant"], brand_id=w["brand"], expected_version=0)
    with acting_login(w["login"]):
        first = module.save_greeting(welcome_text="¡Hola!", questions=["¿Precios?"], **save)
        real = module._latest
        reads = []

        def stale_then_real(session, brand_id):
            reads.append(brand_id)
            # The first read misses the version another request committed meanwhile.
            return None if len(reads) == 1 else real(session, brand_id)

        monkeypatch.setattr(module, "_latest", stale_then_real)
        assert module.save_greeting(welcome_text="¡Hola!", questions=["¿Precios?"], **save) == (
            first
        )
        reads.clear()
        with pytest.raises(module.GreetingUnavailable, match="Te mostramos su versión"):
            module.save_greeting(welcome_text="Otro", questions=["¿Precios?"], **save)
    with tenant_session(w["tenant"]) as s:
        assert s.execute(text("SELECT count(*) FROM ad_message_greetings")).scalar() == 1


def test_promotion_freezes_only_a_saved_greeting_version(messaging_world):
    from qualify_api.ads.messaging_greeting import save_greeting

    w = messaging_world
    with acting_login(w["login"]):
        greeting = save_greeting(
            tenant_id=w["tenant"],
            brand_id=w["brand"],
            welcome_text="¡Hola!",
            questions=["¿Hacen domicilios?"],
            expected_version=0,
        )
    promotion = _promotion(w, "whatsapp", greeting=greeting)
    assert promotion.request["greeting_snapshot"] == greeting.snapshot()
    assert promotion.request["creative"]["page_welcome_message"] == (
        greeting.page_welcome_message()
    )
    with pytest.raises(ValueError, match="greeting"):
        _promotion(w, "whatsapp", greeting=replace(greeting, welcome_text="No guardado"))


def _intent(world, kwargs, *, commercial: bool) -> None:
    w = world
    with tenant_session(w["tenant"]) as s:
        message = s.execute(
            text("SELECT id FROM messages WHERE connection_id=:c AND external_message_id=:m"),
            {"c": kwargs["connection_id"], "m": kwargs["external_message_id"]},
        ).scalar_one()
    v = CURRENT_INTENT_VERSION
    assert PostgresIntentRepository().record_intent_result(
        tenant_id=w["tenant"],
        connection_id=kwargs["connection_id"],
        signal=IntentSignal(
            comment_id=message,
            source_id=kwargs["external_message_id"],
            classes={"price": 0.9} if commercial else {"general": 0.9},
            detector_version=v.detector_version,
            pipeline_version=v.pipeline_version,
            model_id=v.model_id,
            model_revision=v.model_revision,
        ),
    )


def _attributed(world, channel, mid, *, commercial: bool | None) -> None:
    kwargs = _message(world, channel, mid=mid, sender=mid)
    event = _record(world, channel, mid=mid, sender=mid)
    assert attribute_inbound_message(event=event, **kwargs)
    if commercial is not None:
        _intent(world, kwargs, commercial=commercial)


def test_interest_counts_only_this_promotions_attributed_messages_and_business(messaging_world):
    """m-25091391: two businesses, each with its own promotion and conversations. Only the
    messages attributed to this promotion's ad and seen under this tenant count; an
    unattributed commercial message never does; an unclassified one is pending."""
    a, b = messaging_world, _world()
    promotion_a, promotion_b = _promotion(a, "dm"), _promotion(b, "dm")
    _attributed(a, "dm", "a.1", commercial=True)
    _attributed(a, "dm", "a.2", commercial=False)
    _attributed(a, "dm", "a.3", commercial=None)
    for n in range(3):
        _attributed(b, "dm", f"b.{n}", commercial=True)
    loose = _message(a, "dm", mid="a.loose", sender="a.loose")  # same business, never attributed
    _intent(a, loose, commercial=True)
    window = dict(
        since=a["now"] - timedelta(days=1),
        until=a["now"] + timedelta(days=1),
        fresh_since=a["now"] - timedelta(hours=2),
    )
    counts = promotion_interest_counts(tenant_id=a["tenant"], promotion_id=promotion_a.id, **window)
    assert (counts["conversations"], counts["interested"], counts["pending"]) == (2, 1, 1)
    assert counts["attributed_conversations"] == 3 and counts["unlabeled"] == 1
    assert counts["messages"] == 3 and counts["interested_messages"] == 1
    assert counts["attribution_versions"] == ["ad-messaging-v1"]
    assert counts["intent_version"]["detector_version"] == CURRENT_INTENT_VERSION.detector_version
    # RLS: tenant B sees nothing of A's promotion, and A's numbers ignore B's rows.
    other = promotion_interest_counts(tenant_id=b["tenant"], promotion_id=promotion_a.id, **window)
    assert (other["conversations"], other["interested"]) == (0, 0)
    mine = promotion_interest_counts(tenant_id=b["tenant"], promotion_id=promotion_b.id, **window)
    assert (mine["conversations"], mine["interested"]) == (3, 3)
    # Outside the period of the stored results: not counted.
    late = promotion_interest_counts(
        tenant_id=a["tenant"],
        promotion_id=promotion_a.id,
        since=a["now"] + timedelta(days=1),
        until=a["now"] + timedelta(days=2),
        fresh_since=a["now"],
    )
    assert late["attributed_conversations"] == 0
    # A message that missed its intent window is no longer pending, and still not counted
    # as a conversation without interest: it stays out, as unlabeled provenance.
    stale = promotion_interest_counts(
        tenant_id=a["tenant"],
        promotion_id=promotion_a.id,
        **(window | {"fresh_since": datetime.now(UTC) + timedelta(minutes=1)}),
    )
    assert (stale["conversations"], stale["pending"], stale["unlabeled"]) == (2, 0, 1)
    # The intent pass now reaches the attributed, still unclassified DM (and not a.loose).
    repo, since = PostgresIntentRepository(), a["now"] - timedelta(hours=2)
    pending = repo.list_pending_for_intent(
        tenant_id=a["tenant"],
        connection_id=a["source"],
        version=CURRENT_INTENT_VERSION,
        ad_messages_since=since,
    )
    assert [p.source_id for p in pending] == ["a.3"]
    # Flag off (no window): main's behavior, the DM is not sent to Claude.
    assert not repo.list_pending_for_intent(
        tenant_id=a["tenant"], connection_id=a["source"], version=CURRENT_INTENT_VERSION
    )
