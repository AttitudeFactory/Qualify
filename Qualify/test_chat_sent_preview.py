"""Founder's report 2026-11-30 (pilot Bianki): the owner's chat shows what the customer
received — the sticker, the photo with its caption, the video, and the menu's buttons or
list — from the outbox row behind each business message.

Offline: the bucket is a fake gate (`has_object` answers from a set), the token stores
are fakes; nothing reaches R2 or Redis.
"""

from __future__ import annotations

import threading
import time
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from qualify_api.whatsapp.chats import ChatService, MemoryChatRepository
from qualify_api.whatsapp.outbox import MemoryOutboxRepository

from . import chat_sent_media
from .chat_sent_preview_vm import (
    MISSING_LINES,
    NO_COPY_LINES,
    OPTION_BUTTON,
    OPTION_LINK,
    OPTION_ROW,
    OPTION_SECTION,
    PREVIEW_IMAGE,
    PREVIEW_OPTIONS,
    PREVIEW_STICKER,
    PREVIEW_UNAVAILABLE,
    PREVIEW_VIDEO,
    MediaRef,
    OptionVM,
    SentMedia,
    more_options_label,
    sent_preview,
    split_options,
)
from .whatsapp_chats_provider import ChatsGateway
from .whatsapp_chats_vm import (
    UnsentItem,
    build_conversation,
    build_message_vm,
    build_unsent_vm,
    unsent_vm_id,
)

NOW = datetime(2026, 11, 30, 17, 0, tzinfo=UTC)
ZONE = ZoneInfo("America/Bogota")
TENANT = UUID("00000000-0000-0000-0000-0000000000aa")
OTHER_TENANT = UUID("00000000-0000-0000-0000-0000000000ab")
BRAND = UUID("00000000-0000-0000-0000-0000000000b1")
OTHER_BRAND = UUID("00000000-0000-0000-0000-0000000000b2")
NUMBER = UUID("00000000-0000-0000-0000-0000000000bb")

STICKER_KEY = f"seasonal/{TENANT}/{BRAND}/navidad/{UUID(int=7)}.webp"
COPY_KEY = f"t/{TENANT}/whatsapp/outbound/{NUMBER}/{UUID(int=8)}.jpg"
SOURCE_KEY = f"t/{TENANT}/catalog/{UUID(int=9)}.jpg"

STICKER_PAYLOAD = {"type": "sticker", "sticker": {"id": "123"}}
STICKER_ATTACHMENT = {
    "kind": "seasonal_media",
    "object_key": STICKER_KEY,
    "content_type": "image/webp",
    "media_kind": "sticker",
    "brand_id": str(BRAND),
    "media_id": "123",
}
PHOTO_PAYLOAD = {"type": "image", "image": {"id": "456", "caption": "Así quedó tu pedido"}}
PRODUCT_ATTACHMENT = {
    "kind": "product",
    "object_key": COPY_KEY,
    "source_key": SOURCE_KEY,
    "content_type": "image/jpeg",
    "product_id": "p1",
}
LIST_PAYLOAD = {
    "type": "interactive",
    "interactive": {
        "type": "list",
        "header": {"type": "text", "text": "Bianki"},
        "body": {"text": "¿Qué te provoca hoy?"},
        "footer": {"text": "Precios en pesos"},
        "action": {
            "button": "Ver el menú",
            "sections": [
                {
                    "title": "Shawarmas",
                    "rows": [
                        {"id": "a", "title": "Mixto", "description": "Pollo y carne"},
                        {"id": "b", "title": "Pollo"},
                    ],
                },
                {"title": "Ensaladas", "rows": [{"id": "c", "title": "César"}]},
            ],
        },
    },
}
BUTTONS_PAYLOAD = {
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


# ======================================================================================
# The pure preview
# ======================================================================================


def test_sticker_previews_its_library_file_bound_to_its_business() -> None:
    preview = sent_preview(STICKER_PAYLOAD, STICKER_ATTACHMENT, fallback_text="Sticker")
    assert preview.kind == PREVIEW_STICKER
    assert preview.text == ""  # the stored «Sticker» is not repeated under the picture
    assert preview.media == MediaRef(
        kind=PREVIEW_STICKER,
        candidates=(STICKER_KEY,),
        content_type="image/webp",
        brand_id=str(BRAND),
    )


def test_photo_tries_the_sent_copy_then_its_source_and_keeps_the_caption() -> None:
    preview = sent_preview(PHOTO_PAYLOAD, PRODUCT_ATTACHMENT)
    assert preview.kind == PREVIEW_IMAGE
    assert preview.text == "Así quedó tu pedido"
    assert preview.media is not None
    assert preview.media.candidates == (COPY_KEY, SOURCE_KEY)
    assert preview.media.content_type == "image/jpeg"


def test_old_linked_photo_has_no_file_to_show_and_never_claims_one() -> None:
    payload = {"type": "image", "image": {"link": "https://x.test/a.jpg", "caption": "Hola"}}
    preview = sent_preview(payload, None)
    assert preview.kind == PREVIEW_IMAGE
    assert preview.text == "Hola"
    assert preview.media is None
    vm = build_message_vm(Record(text="Hola", outbound_payload=payload), now=NOW, zone=ZONE)
    assert vm.preview_notice == NO_COPY_LINES[PREVIEW_IMAGE]
    assert "Ya no" not in vm.preview_notice


def test_alt_names_the_product_and_types_are_allowlisted() -> None:
    product = {**PRODUCT_ATTACHMENT, "filename": "Shawarma mixto"}
    assert sent_preview(PHOTO_PAYLOAD, product).alt == "Foto de Shawarma mixto que enviaste"
    phone = {"kind": "photo", "object_key": COPY_KEY, "filename": "IMG_2231.jpg"}
    assert sent_preview(PHOTO_PAYLOAD, phone).alt == "Foto que enviaste"
    svg = {**PRODUCT_ATTACHMENT, "content_type": "image/svg+xml"}
    media = sent_preview(PHOTO_PAYLOAD, svg).media
    assert media is not None and media.content_type == "image/jpeg"


def test_three_options_show_then_the_rest_fold() -> None:
    long_list = {
        "type": "interactive",
        "interactive": {
            "type": "list",
            "body": {"text": "Menú"},
            "action": {
                "button": "Ver",
                "sections": [
                    {"title": "Shawarmas", "rows": [{"title": "Mixto"}, {"title": "Pollo"}]},
                    {
                        "title": "Ensaladas",
                        "rows": [{"title": "César"}, {"title": "Griega"}],
                    },
                    {"title": "Bebidas", "rows": [{"title": "Limonada"}]},
                ],
            },
        },
    }
    head, hidden = split_options(sent_preview(long_list, None).options)
    assert [o.title for o in head] == ["Shawarmas", "Mixto", "Pollo", "Ensaladas", "César"]
    assert hidden == 2
    assert more_options_label(hidden) == "Ver las 2 opciones más"
    assert more_options_label(1) == "Ver 1 opción más"
    assert more_options_label(0) == ""
    vm = build_message_vm(Record(outbound_payload=long_list), now=NOW, zone=ZONE)
    assert vm.preview_more_label == "Ver las 2 opciones más"
    assert len(vm.preview_options_head) == 5 and len(vm.preview_options) == 8
    buttons = build_message_vm(Record(outbound_payload=BUTTONS_PAYLOAD), now=NOW, zone=ZONE)
    assert buttons.preview_more_label == ""


def test_video_keeps_a_video_content_type_whatever_the_row_claims() -> None:
    payload = {"type": "video", "video": {"id": "9"}}
    preview = sent_preview(payload, {**PRODUCT_ATTACHMENT, "content_type": "text/html"})
    assert preview.kind == PREVIEW_VIDEO
    assert preview.media is not None and preview.media.content_type == "video/mp4"


def test_list_menu_lists_its_button_sections_and_rows_with_header_and_footer() -> None:
    preview = sent_preview(LIST_PAYLOAD, {"kind": "menu"})
    assert preview.kind == PREVIEW_OPTIONS
    assert preview.text == "¿Qué te provoca hoy?"
    assert preview.header == "Bianki"
    assert preview.footer == "Precios en pesos"
    assert preview.list_label == "Ver el menú"
    assert preview.options == [
        OptionVM(kind=OPTION_SECTION, title="Shawarmas"),
        OptionVM(kind=OPTION_ROW, title="Mixto", description="Pollo y carne"),
        OptionVM(kind=OPTION_ROW, title="Pollo"),
        OptionVM(kind=OPTION_SECTION, title="Ensaladas"),
        OptionVM(kind=OPTION_ROW, title="César"),
    ]
    assert preview.media is None


def test_reply_buttons_and_link_button() -> None:
    preview = sent_preview(BUTTONS_PAYLOAD, None)
    assert preview.kind == PREVIEW_OPTIONS
    assert [o.title for o in preview.options] == ["Transferencia", "Efectivo"]
    assert {o.kind for o in preview.options} == {OPTION_BUTTON}
    cta = {
        "type": "interactive",
        "interactive": {
            "type": "cta_url",
            "body": {"text": "Mira el menú"},
            "action": {"name": "cta_url", "parameters": {"display_text": "Abrir menú"}},
        },
    }
    assert sent_preview(cta, None).options == [OptionVM(kind=OPTION_LINK, title="Abrir menú")]


def test_text_and_broken_bodies_preview_nothing() -> None:
    assert sent_preview({"type": "text", "text": {"body": "hola"}}, None).kind == ""
    assert sent_preview(None, None).kind == ""
    assert sent_preview({"type": "interactive", "interactive": "x"}, None).kind == ""
    assert sent_preview({"type": "sticker"}, {"object_key": 5}).media is None


# ======================================================================================
# The bubble view-model
# ======================================================================================


class Record:
    def __init__(self, **fields: Any) -> None:
        self.id = fields.pop("id", "m1")
        self.direction = fields.pop("direction", "outbound")
        self.text = fields.pop("text", None)
        self.posted_at = fields.pop("posted_at", NOW)
        self.delivery_status = fields.pop("delivery_status", "delivered")
        self.delivery_error_code = None
        self.media_kind = fields.pop("media_kind", None)
        self.has_media = False
        self.media_mime = None
        self.external_message_id = "wamid.1"
        self.outbound_payload = fields.pop("outbound_payload", None)
        self.outbound_attachment = fields.pop("outbound_attachment", None)
        assert not fields


def test_sent_sticker_bubble_shows_the_picture_not_the_word() -> None:
    vm = build_message_vm(
        Record(
            text="Sticker",
            media_kind="sticker",
            outbound_payload=STICKER_PAYLOAD,
            outbound_attachment=STICKER_ATTACHMENT,
        ),
        now=NOW,
        zone=ZONE,
        sent_media={"m1": SentMedia(src="/r2seasonal/tok")},
    )
    assert (vm.preview_kind, vm.preview_src, vm.text, vm.preview_notice) == (
        PREVIEW_STICKER,
        "/r2seasonal/tok",
        "",
        "",
    )
    assert vm.tick == "delivered"


def test_gone_and_unchecked_files_say_so_in_words() -> None:
    record = Record(
        text="Así quedó", outbound_payload=PHOTO_PAYLOAD, outbound_attachment=PRODUCT_ATTACHMENT
    )
    gone = build_message_vm(record, now=NOW, zone=ZONE, sent_media={"m1": SentMedia(gone=True)})
    assert gone.preview_src == ""
    assert gone.preview_notice == MISSING_LINES[PREVIEW_IMAGE]
    assert gone.text == "Así quedó tu pedido"
    failed = build_message_vm(
        record, now=NOW, zone=ZONE, sent_media={"m1": SentMedia(unavailable=True)}
    )
    assert failed.preview_notice == PREVIEW_UNAVAILABLE


def test_menu_bubble_carries_its_options_and_inbound_is_untouched() -> None:
    vm = build_message_vm(
        Record(text="¿Qué te provoca hoy?", outbound_payload=LIST_PAYLOAD), now=NOW, zone=ZONE
    )
    assert vm.preview_kind == PREVIEW_OPTIONS
    assert vm.preview_list_label == "Ver el menú"
    assert len(vm.preview_options) == 5
    inbound = build_message_vm(
        Record(direction="inbound", text="Hola", outbound_payload=LIST_PAYLOAD),
        now=NOW,
        zone=ZONE,
    )
    assert inbound.preview_kind == ""
    text_out = build_message_vm(Record(text="Listo"), now=NOW, zone=ZONE)
    assert (text_out.preview_kind, text_out.text) == ("", "Listo")


def test_unsent_row_previews_its_body_too() -> None:
    item = UnsentItem(
        id="o1",
        status="pending",
        text="[mensaje]",
        created_at=NOW,
        payload=BUTTONS_PAYLOAD,
    )
    vm = build_unsent_vm(item, now=NOW, zone=ZONE)
    assert vm.message_id == unsent_vm_id("o1")
    assert vm.tick == "queued"
    assert vm.text == "¿Cómo quieres pagar?"
    assert [o.title for o in vm.preview_options] == ["Transferencia", "Efectivo"]
    convo = build_conversation([], [item], now=NOW, zone=ZONE)
    assert convo[0].preview_kind == PREVIEW_OPTIONS


# ======================================================================================
# Which file is shown, and only through the tenant-bound doors
# ======================================================================================


class FakeGate:
    def __init__(self, present: set[str], *, broken: bool = False) -> None:
        self.present = present
        self.broken = broken
        self.heads: list[str] = []

    def has_object(self, tenant_id: UUID, key: str) -> bool:
        if self.broken:
            raise ConnectionError("r2 down")
        self.heads.append(key)
        return key in self.present

    def seasonal_key_for(self, tenant_id: UUID, brand_id: UUID, key: str) -> str:
        from qualify_shared.objects.keys import TenantPrefixViolation

        if not key.startswith(f"seasonal/{tenant_id}/{brand_id}/"):
            raise TenantPrefixViolation("not this business")
        return key


def _issue_view(tenant_id: UUID, key: str, media_type: str, content_type: str) -> str:
    return f"/r2media/{media_type}:{key.rsplit('/', 1)[-1]}"


def _issue_seasonal(tenant_id: UUID, brand_id: UUID, key: str, *, gate: Any = None) -> str:
    return f"/r2seasonal/{key.rsplit('/', 1)[-1]}"


@pytest.fixture(autouse=True)
def _fresh_cache() -> None:
    chat_sent_media.clear_cache()


def _resolve(ref: MediaRef, gate: FakeGate, tenant: UUID = TENANT) -> SentMedia:
    return _resolve_many({"m": ref}, gate, tenant)["m"]


def _resolve_many(
    refs: dict[str, MediaRef], gate: Any, tenant: UUID = TENANT, budget: float = 2.5
) -> dict[str, SentMedia]:
    return chat_sent_media.resolve_many(
        tenant,
        refs,
        gate=gate,
        budget_seconds=budget,
        issue_view=_issue_view,
        issue_seasonal=_issue_seasonal,
    )


def _ref(*keys: str, kind: str = PREVIEW_IMAGE, brand: UUID | None = None) -> MediaRef:
    return MediaRef(
        kind=kind, candidates=keys, content_type="image/jpeg", brand_id=str(brand or "")
    )


def test_the_sent_copy_wins_and_the_source_covers_a_purged_copy() -> None:
    both = FakeGate({COPY_KEY, SOURCE_KEY})
    assert _resolve(_ref(COPY_KEY, SOURCE_KEY), both).src.endswith(COPY_KEY.rsplit("/", 1)[-1])
    chat_sent_media.clear_cache()  # a later day: the purge has removed the copy
    purged = FakeGate({SOURCE_KEY})
    assert _resolve(_ref(COPY_KEY, SOURCE_KEY), purged).src.endswith(SOURCE_KEY.rsplit("/", 1)[-1])
    chat_sent_media.clear_cache()
    assert _resolve(_ref(COPY_KEY, SOURCE_KEY), FakeGate(set())) == SentMedia(gone=True)


def test_existence_is_cached_between_refreshes() -> None:
    gate = FakeGate({COPY_KEY})
    _resolve(_ref(COPY_KEY), gate)
    _resolve(_ref(COPY_KEY), gate)
    assert gate.heads == [COPY_KEY]


def test_a_sticker_is_shown_only_for_its_own_business_and_tenant() -> None:
    gate = FakeGate({STICKER_KEY})
    ok = _resolve(_ref(STICKER_KEY, kind=PREVIEW_STICKER, brand=BRAND), gate)
    assert ok.src.startswith("/r2seasonal/")
    wrong_brand = _resolve(_ref(STICKER_KEY, kind=PREVIEW_STICKER, brand=OTHER_BRAND), gate)
    assert wrong_brand == SentMedia(gone=True)
    no_brand = _resolve(_ref(STICKER_KEY, kind=PREVIEW_STICKER), gate)
    assert no_brand == SentMedia(gone=True)
    assert STICKER_KEY in gate.heads and len(gate.heads) == 1  # refused keys never HEAD


def test_another_tenants_key_or_a_foreign_shape_is_never_shown() -> None:
    foreign = f"t/{OTHER_TENANT}/whatsapp/outbound/{NUMBER}/x.jpg"
    gate = FakeGate({foreign, "uploads/local.jpg"})
    assert _resolve(_ref(foreign, "uploads/local.jpg", "../t/x"), gate) == SentMedia(gone=True)
    assert gate.heads == []


def test_a_bucket_failure_is_unavailable_opens_the_breaker_and_is_not_cached() -> None:
    assert _resolve(_ref(COPY_KEY), FakeGate(set(), broken=True)) == SentMedia(unavailable=True)
    # breaker open: the next refresh asks R2 nothing at all
    healthy = FakeGate({COPY_KEY})
    assert _resolve(_ref(COPY_KEY), healthy) == SentMedia(unavailable=True)
    assert healthy.heads == []
    chat_sent_media.clear_cache()  # the backoff is over (and nothing was cached as gone)
    assert _resolve(_ref(COPY_KEY), healthy).src != ""


class SlowGate(FakeGate):
    def __init__(self, delay: float) -> None:
        super().__init__({COPY_KEY})
        self.delay = delay

    def has_object(self, tenant_id: UUID, key: str) -> bool:
        time.sleep(self.delay)
        return super().has_object(tenant_id, key)


def test_a_slow_bucket_never_holds_the_text_past_the_budget() -> None:
    refs = {
        f"m{i}": _ref(f"t/{TENANT}/whatsapp/outbound/{NUMBER}/{UUID(int=100 + i)}.jpg")
        for i in range(12)
    }
    started = time.monotonic()
    out = _resolve_many(refs, SlowGate(1.0), budget=0.3)
    assert time.monotonic() - started < 0.9
    assert set(out) == set(refs)
    assert all(v == SentMedia(unavailable=True) for v in out.values())


def test_the_first_failure_stops_the_page() -> None:
    gate = FakeGate(set(), broken=True)
    refs = {f"m{i}": _ref(f"t/{TENANT}/x/{UUID(int=200 + i)}.jpg") for i in range(20)}
    out = _resolve_many(refs, gate)
    assert all(v.unavailable for v in out.values())
    calls: list[str] = []
    gate.has_object = lambda tenant_id, key: calls.append(key) or True  # type: ignore[method-assign]
    _resolve_many(refs, gate)
    assert calls == []  # the breaker holds: no I/O while it is open


class HungGate(FakeGate):
    """Every HEAD hangs until the test releases it (R2 dropping packets)."""

    def __init__(self) -> None:
        super().__init__({COPY_KEY})
        self.release = threading.Event()
        self.calls = 0
        self._count = threading.Lock()

    def has_object(self, tenant_id: UUID, key: str) -> bool:
        with self._count:
            self.calls += 1
        self.release.wait(10)
        return True


def test_checks_that_never_return_trip_the_block_and_cannot_pile_up() -> None:
    gate = HungGate()
    refs = {
        f"m{i}": _ref(f"t/{TENANT}/x/{UUID(int=400 + i)}.jpg")
        for i in range(chat_sent_media.MAX_INFLIGHT + 4)
    }
    try:
        started = time.monotonic()
        out = _resolve_many(refs, gate, budget=0.2)
        assert time.monotonic() - started < 0.8
        assert all(v == SentMedia(unavailable=True) for v in out.values())
        # the budget ran out with checks pending: the next refresh asks nothing
        calls = gate.calls
        _resolve_many(refs, gate, budget=0.2)
        assert gate.calls == calls
        # even once the block closes, the hung checks still hold their permits:
        # refresh after refresh, no more than MAX_INFLIGHT checks are ever stuck
        for _ in range(3):
            chat_sent_media.clear_cache()
            _resolve_many(refs, gate, budget=0.1)
        time.sleep(0.2)
        assert gate.calls <= chat_sent_media.MAX_INFLIGHT
    finally:
        gate.release.set()
        time.sleep(0.3)  # let the released threads return their permits


def test_a_known_file_keeps_showing_while_the_block_is_open() -> None:
    shown = _resolve(_ref(COPY_KEY), FakeGate({COPY_KEY}))
    assert shown.src != ""
    other = _ref(f"t/{TENANT}/x/{UUID(int=500)}.jpg")
    assert _resolve(other, FakeGate(set(), broken=True)).unavailable  # block opens
    again = FakeGate({COPY_KEY})
    assert _resolve(_ref(COPY_KEY), again) == shown
    assert again.heads == []
    assert _resolve(other, again).unavailable


def test_the_existence_cache_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(chat_sent_media, "EXISTS_MAX", 3)
    gate = FakeGate(set())
    for i in range(6):
        _resolve(_ref(f"t/{TENANT}/x/{UUID(int=300 + i)}.jpg"), gate)
    assert len(chat_sent_media._exists) == 3


# ======================================================================================
# The provider: one read, every file of the page resolved (no per-message query)
# ======================================================================================


class _Store:
    def __init__(self, unsent: list[UnsentItem]) -> None:
        self._unsent = unsent

    def thread_context(self, tenant_id: UUID, thread_id: UUID) -> dict[str, Any]:
        return {}

    def unsent(self, tenant_id: UUID, thread_id: UUID, now: datetime) -> list[UnsentItem]:
        return self._unsent


def test_conversation_resolves_the_sent_files_of_the_page() -> None:
    repo = MemoryChatRepository()
    service = ChatService(repo, MemoryOutboxRepository(clock=lambda: NOW), clock=lambda: NOW)
    thread = repo.add_thread(tenant_id=TENANT, connection_id=NUMBER, wa_id="5730012")
    repo.add_message(
        thread_id=thread, direction="inbound", text_value="Hola", posted_at=NOW - timedelta(1)
    )
    sticker = repo.add_message(
        thread_id=thread,
        direction="outbound",
        text_value="Sticker",
        posted_at=NOW - timedelta(minutes=5),
        media_kind="sticker",
        outbound_payload=STICKER_PAYLOAD,
        outbound_attachment=STICKER_ATTACHMENT,
    )
    menu = repo.add_message(
        thread_id=thread,
        direction="outbound",
        text_value="¿Qué te provoca hoy?",
        posted_at=NOW - timedelta(minutes=4),
        outbound_payload=LIST_PAYLOAD,
    )
    queued = UnsentItem(
        id="o9",
        status="pending",
        text="",
        created_at=NOW,
        payload=PHOTO_PAYLOAD,
        attachment=PRODUCT_ATTACHMENT,
    )
    asked: list[tuple[UUID, MediaRef]] = []

    def fake_resolve(tenant_id: UUID, refs: dict[str, MediaRef]) -> dict[str, SentMedia]:
        asked.extend((tenant_id, ref) for ref in refs.values())
        return {vm_id: SentMedia(src=f"/r2media/{vm_id}") for vm_id in refs}

    gateway = ChatsGateway(
        service=service,
        store=_Store([queued]),  # type: ignore[arg-type]
        clock=lambda: NOW,
        sent_media=fake_resolve,
    )
    conv = gateway.conversation(TENANT, NUMBER, thread)
    assert set(conv.sent_media) == {str(sticker), unsent_vm_id("o9")}
    assert {t for t, _ in asked} == {TENANT}
    vms = build_conversation(
        conv.messages, conv.unsent, now=NOW, zone=ZONE, sent_media=conv.sent_media
    )
    kinds = {vm.message_id: vm.preview_kind for vm in vms}
    assert kinds[str(sticker)] == PREVIEW_STICKER
    assert kinds[str(menu)] == PREVIEW_OPTIONS
    assert kinds[unsent_vm_id("o9")] == PREVIEW_IMAGE
