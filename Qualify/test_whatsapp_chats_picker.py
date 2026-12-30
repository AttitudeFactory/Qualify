"""m-24945888 — «Foto o menú» in `WhatsAppChatsState`, offline.

A real state instance over a fake gateway (`state_module.gateway` patched, the tenant and
the acting user stubbed): each source's happy path, the caption prefilled by trade, a
product «Sin foto» sent as text, an unapproved piece sent with its warning and nothing
else touched, the closed window's way out, one request key per intent (a double tap
queues once, a retry reuses the key), a late result dropped, and the phone photo's
type/size refusals. Nothing reaches Meta, R2 or Postgres: the service rules are pinned in
`packages/api/tests/test_whatsapp_chat_attachments.py`.
"""

from __future__ import annotations

import asyncio
import dataclasses
import io
import json
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from PIL import Image
from qualify_api.whatsapp.attachments import AttachmentRefused, MenuPreview
from qualify_api.whatsapp.chats import WindowClosed
from qualify_api.whatsapp.outbox import MemoryOutboxRepository

from . import whatsapp_chats_state as state_module
from .chat_drafts import chat_key
from .reply_box_vm import UNCONFIRMED_NOTICE
from .whatsapp_chats_provider import PickerScope
from .whatsapp_chats_state import PickSend, WhatsAppChatsState, pick_send_error
from .whatsapp_chats_vm import (
    ALREADY_QUEUED_NOTICE,
    CAPTION_TOO_LONG,
    EMPTY_THREAD,
    MAX_CAPTION_CHARS,
    MENU_EMPTY,
    MENU_NOT_ACTIVE,
    NO_BRAND,
    PHOTO_TOO_LARGE,
    PHOTO_UNREADABLE,
    PHOTO_WRONG_TYPE,
    PICK_DIRECTIONS,
    PICK_MEDIA,
    PICK_MENU,
    PICK_OFFER,
    PICK_PAYMENTS,
    PICK_PHOTO,
    PICK_PIECES,
    PICK_PRODUCTS,
    PICK_SEASONAL,
    PICK_WINDOW_CLOSED,
    PIECE_NOT_PHOTO,
    PIECES_UNAPPROVED,
    SAVED_PHOTO_UNREADABLE,
    SEND_AGAIN_LABEL,
    SEND_PHOTO_FAILED,
    DirectionsVM,
    PaymentCardVM,
    SeasonalPickVM,
    already_queued_toast,
    build_product_cards,
    caption_error,
    is_food_business,
    photo_refusal,
    pick_step_title,
    pick_total_steps,
    product_caption,
    refusal_message,
)

TENANT = UUID("a0000000-0000-4000-8000-000000945888")
BRAND = UUID("c0000000-0000-4000-8000-000000945888")
CONN = "d0000000-0000-4000-8000-000000945888"
THREAD = "f0000000-0000-4000-8000-000000945888"
OTHER_THREAD = "f1000000-0000-4000-8000-000000945888"
USER = UUID("e0000000-0000-4000-8000-000000945888")
SHAWARMA = "10000000-0000-4000-8000-000000000001"
LIMONADA = "10000000-0000-4000-8000-000000000002"
PIECE_OK = "20000000-0000-4000-8000-000000000001"
PIECE_NEW = "20000000-0000-4000-8000-000000000002"


async def _no_login(self: object) -> None:
    return None


@dataclass(frozen=True)
class _Product:
    id: str
    name: str
    price_label: str
    description: str = ""
    thumb_url: str = ""
    has_photo: bool = True
    thumb_key: str = ""


@dataclass(frozen=True)
class _Piece:
    id: str
    status: str
    caption_suggestion: str
    caption_shortened: bool = False
    thumb_url: str = "https://media.example/p.jpg"
    title: str = ""
    image_count: int = 1
    approved_at: datetime | None = None
    media_type: str = "image"
    bytes: int | None = None
    too_large: bool = False


@dataclass
class FakeGateway:
    sector: str = "food_drink"
    rubro: str = ""
    products: list[_Product] = field(default_factory=list)
    pieces: list[_Piece] = field(default_factory=list)
    menu: MenuPreview | None = None
    fail_with: list[BaseException] = field(default_factory=list)
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    #: m-24945889: the marked offer (`WeeklyPromotion`-like) and «Cómo llegar».
    promotion: Any = None
    directions: Any = None

    def weekly_promotion(self, tenant_id: UUID, brand_id: UUID) -> Any:
        assert brand_id == BRAND
        return self.promotion

    def directions_preview(self, tenant_id: UUID, connection_id: UUID) -> Any:
        assert self.directions is not None
        return self.directions

    def send_directions(self, tenant, connection, thread, user, request_key):
        return self._send("directions", key=request_key)

    def picker_scope(self, tenant_id: UUID, connection_id: UUID) -> PickerScope:
        return PickerScope(brand_id=BRAND, sector=self.sector, rubro=self.rubro)

    def list_products_for_chat(self, tenant_id: UUID, brand_id: UUID) -> list[_Product]:
        assert brand_id == BRAND
        return list(self.products)

    def list_pieces_for_chat(self, tenant_id: UUID, brand_id: UUID) -> list[_Piece]:
        assert brand_id == BRAND
        return list(self.pieces)

    def menu_preview(self, tenant_id: UUID, connection_id: UUID) -> MenuPreview:
        assert self.menu is not None
        return self.menu

    def request_key_state(self, tenant_id: UUID, request_key: str) -> str:
        return "none"  # a send this fake raises on queued nothing

    def _send(self, kind: str, **kwargs: Any) -> UUID:
        self.calls.append((kind, kwargs))
        if self.fail_with:
            raise self.fail_with.pop(0)
        return uuid4()

    def send_product(self, tenant, connection, thread, user, product_id, caption, request_key):
        return self._send("product", product_id=product_id, caption=caption, key=request_key)

    def send_piece(self, tenant, connection, thread, user, draft_id, caption, request_key):
        return self._send("piece", draft_id=draft_id, caption=caption, key=request_key)

    def send_menu_list(self, tenant, connection, thread, user, request_key):
        return self._send("menu", key=request_key)

    def send_photo(
        self,
        tenant,
        connection,
        thread,
        user,
        content,
        content_type,
        filename,
        caption,
        request_key,
    ):
        return self._send(
            "photo",
            content=content,
            content_type=content_type,
            filename=filename,
            caption=caption,
            key=request_key,
        )


class _Upload:
    def __init__(
        self, data: bytes, content_type: str, name: str = "foto.png", size: int | None = None
    ) -> None:
        self._data, self.content_type, self.name, self.size = data, content_type, name, size
        self.read_sizes: list[int] = []

    async def read(self, size: int = -1) -> bytes:
        self.read_sizes.append(size)
        return self._data if size < 0 else self._data[:size]


def _bomb() -> bytes:
    """A small PNG whose header declares 10 000 × 5 000 pixels (50 MP)."""
    out = io.BytesIO()
    Image.new("1", (10_000, 5_000)).save(out, format="PNG")
    return out.getvalue()


def _png() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (32, 24), (10, 120, 110)).save(out, format="PNG")
    return out.getvalue()


@pytest.fixture
def gw(monkeypatch: pytest.MonkeyPatch) -> FakeGateway:
    fake = FakeGateway(
        products=[
            _Product(LIMONADA, "Limonada", "$1", has_photo=False),
            _Product(SHAWARMA, "Shawarma mixto", "$5", thumb_key="t/shawarma.jpg"),
        ],
        pieces=[
            _Piece(
                PIECE_OK,
                "approved",
                "Martes 2x1 en shawarmas.",
                title="Martes 2x1",
                approved_at=datetime(2026, 11, 2, 15, 0, tzinfo=UTC),
            ),
            _Piece(PIECE_NEW, "unapproved", "Nuevo combo.", title="Nuevo combo", image_count=4),
        ],
        menu=MenuPreview(
            body="Este es nuestro menú.",
            button_label="Ver productos",
            header=None,
            footer=None,
            product_count=12,
            rows_shown=9,
            overflows=True,
            menu_version_id=None,
        ),
    )
    monkeypatch.setattr(state_module, "gateway", lambda: fake)

    async def tenant(self: WhatsAppChatsState) -> UUID:
        return TENANT

    async def acting(self: WhatsAppChatsState, tenant_id: UUID) -> UUID:
        return USER

    monkeypatch.setattr(WhatsAppChatsState, "_tenant", tenant)
    # m-25027374: no login acts in offline tests (the membership check would read
    # Postgres); `test_reply_box_guards.py` holds that the login does act.
    monkeypatch.setattr(WhatsAppChatsState, "_login", _no_login)
    monkeypatch.setattr(WhatsAppChatsState, "_acting_user", acting)
    return fake


def _row(thread_id: str = THREAD, *, window_open: bool = True, tone: str = "ok") -> Any:
    return dataclasses.replace(
        EMPTY_THREAD,
        thread_id=thread_id,
        title="María G.",
        window_open=window_open,
        window_label="Puedes escribirle hasta las 5:00 p. m.",
        window_tone=tone,
    )


def _state() -> WhatsAppChatsState:
    state = WhatsAppChatsState()
    state._connection_id = CONN
    state.thread_row = _row()
    state.open_thread_id = THREAD
    return state


def _open_media(state: WhatsAppChatsState, source: str) -> None:
    """«Fotos y videos» › «¿De dónde?» › Tus piezas / De tu celular (m-24945889)."""
    state.open_pick(PICK_MEDIA)
    assert state.pick_title == "¿De dónde?" and state.pick_total == 3
    state.choose_media_source(source)
    assert state.pick_source == source and state.pick_step == 2


async def _drain(state: WhatsAppChatsState) -> list[Any]:
    return [event async for event in state._send_pick()]


# --- pure helpers ---------------------------------------------------------------------


def test_caption_asks_by_trade_and_skips_a_missing_price() -> None:
    assert product_caption("Shawarma mixto", "$5", food=True) == (
        "Shawarma mixto — $5. ¿Te lo preparo?"
    )
    assert product_caption("Plan Cartagena", "$300", food=False) == (
        "Plan Cartagena — $300. ¿Te interesa?"
    )
    assert product_caption("Combo", "", food=True) == "Combo. ¿Te lo preparo?"
    with_desc = product_caption("Combo", "$7", food=True, description="Shawarma y papas")
    assert with_desc == "Combo — $7. ¿Te lo preparo?\nShawarma y papas"
    long_desc = product_caption("Combo", "$7", food=True, description="x " * 700)
    assert long_desc == "Combo — $7. ¿Te lo preparo?"  # the description did not fit


def test_trade_reads_the_niche_or_the_owners_words() -> None:
    assert is_food_business("food_drink")
    assert is_food_business("", "Heladería de yogur")
    assert is_food_business("", "Comidas rápidas: shawarma y ensaladas")
    assert not is_food_business("travel_lifestyle", "Agencia de viajes")
    assert not is_food_business("", "")  # unknown: the neutral question


def test_heading_uses_the_first_name_or_the_whole_number() -> None:
    # m-24955785: no «¿Qué le quieres mandar?» step any more — the «+» chooses
    assert pick_step_title(1, PICK_PRODUCTS) == "¿Cuál producto?"
    assert pick_step_title(1, PICK_MENU) == "Así le llega tu menú"
    assert pick_step_title(1, PICK_PIECES) == "¿De dónde?"
    assert pick_step_title(2, PICK_PIECES) == "¿Cuál pieza?"
    assert pick_step_title(3, PICK_PIECES) == "Revisa y envía"


def test_products_without_photo_go_last_and_keep_their_order() -> None:
    cards = build_product_cards(
        [
            _Product("a", "A", "$1", has_photo=False),
            _Product("b", "B", "$2"),
            _Product("c", "C", "$3", has_photo=False),
            _Product("d", "D", "$4", thumb_url="https://x/d.jpg", thumb_key="k"),
        ]
    )
    assert [c.id for c in cards] == ["b", "d", "a", "c"]
    assert cards[1].thumb_key == ""  # a ready URL wins over the upload-store key


def test_photo_refusals_and_refusal_reasons_in_words() -> None:
    assert photo_refusal("image/png", 10) == ""
    assert photo_refusal("image/gif", 10) == PHOTO_WRONG_TYPE
    assert photo_refusal("image/jpeg", 15 * 1024 * 1024 + 1) == PHOTO_TOO_LARGE
    assert photo_refusal("image/webp", 0) == PHOTO_UNREADABLE
    assert refusal_message("empty_menu", PICK_MENU) == MENU_EMPTY
    assert refusal_message("not_photo", PICK_PIECES) == PIECE_NOT_PHOTO
    assert refusal_message("too_large", PICK_PHOTO) == PHOTO_TOO_LARGE
    assert refusal_message("unreadable", PICK_PRODUCTS) == SAVED_PHOTO_UNREADABLE
    assert caption_error("x" * (MAX_CAPTION_CHARS + 1)) == CAPTION_TOO_LONG
    assert pick_total_steps(PICK_MENU) == 1 and pick_total_steps(PICK_PIECES) == 3


def test_errors_never_carry_the_exception_text() -> None:
    plan = PickSend(
        session=1, source=PICK_PHOTO, thread_id=THREAD, connection_id=CONN, request_key="k"
    )
    assert pick_send_error(RuntimeError("bucket secret-name down"), plan) == SEND_PHOTO_FAILED
    assert pick_send_error(WindowClosed(None), plan) == PICK_WINDOW_CLOSED
    assert pick_send_error(AttachmentRefused("too_large"), plan) == PHOTO_TOO_LARGE


# --- the drawer -------------------------------------------------------------------------


def test_the_button_only_opens_while_the_chat_may_get_a_free_message() -> None:
    state = WhatsAppChatsState()
    state.thread_row = _row(window_open=False, tone="neutral")
    state.open_thread_id = THREAD
    assert state.open_pick(PICK_PRODUCTS) is None
    assert state.pick_open is False  # outside the 24 h `_expired_composer` stays


async def test_products_happy_path_prefills_and_sends_once(gw: FakeGateway) -> None:
    state = _state()
    events = state.open_pick(PICK_PRODUCTS)
    assert state.pick_title == "¿Cuál producto?"
    assert state.pick_step == 1 and state.pick_total == 2
    assert WhatsAppChatsState.load_pick_products in events
    await state._load_pick(PICK_PRODUCTS)
    assert [c.name for c in state.pick_products] == ["Shawarma mixto", "Limonada"]

    state.choose_product(SHAWARMA)
    assert state.pick_step == 2 and state.pick_reviewing
    assert state.pick_caption == "Shawarma mixto — $5. ¿Te lo preparo?"
    assert state.pick_caption_count == "36/1024"
    assert state.pick_can_send

    events = await _drain(state)
    assert [kind for kind, _ in gw.calls] == ["product"]
    sent = gw.calls[0][1]
    assert sent["product_id"] == UUID(SHAWARMA)
    assert sent["caption"] == "Shawarma mixto — $5. ¿Te lo preparo?"
    assert sent["key"]
    assert state.pick_open is False  # closed; the bubble shows on the refresh
    assert WhatsAppChatsState.refresh in events
    assert state.open_thread.automation_paused is True


async def test_other_trades_ask_if_it_interests(gw: FakeGateway) -> None:
    gw.sector, gw.rubro = "travel_lifestyle", "Agencia de viajes"
    state = _state()
    state.open_pick(PICK_PRODUCTS)
    await state._load_pick(PICK_PRODUCTS)
    state.choose_product(SHAWARMA)
    assert state.pick_caption.endswith("¿Te interesa?")


async def test_a_product_without_photo_goes_as_text(gw: FakeGateway) -> None:
    state = _state()
    state.open_pick(PICK_PRODUCTS)
    await state._load_pick(PICK_PRODUCTS)
    state.choose_product(LIMONADA)
    assert state.pick_as_text is True
    assert state.pick_preview_text == "Limonada — $1. ¿Te lo preparo?"
    await _drain(state)
    assert gw.calls[0][0] == "product"  # the backend sends it as text


async def test_unapproved_piece_warns_sends_and_touches_nothing_else(gw: FakeGateway) -> None:
    state = _state()
    _open_media(state, PICK_PIECES)
    await state._load_pick(PICK_PIECES)
    assert [c.id for c in state.pick_visible_pieces] == [PIECE_OK]  # «Aprobadas» first
    state.set_piece_tab(PIECES_UNAPPROVED)
    card = state.pick_visible_pieces[0]
    assert (card.status_label, card.status_tone, card.photos_label) == (
        "Sin aprobar",
        "warn",
        "1 de 4 fotos",
    )
    state.choose_piece(PIECE_NEW)
    assert state.pick_selected_piece.unapproved is True  # the warning above «Enviar»
    assert state.pick_caption == "Nuevo combo."
    await _drain(state)
    assert gw.calls == [
        (
            "piece",
            {"draft_id": UUID(PIECE_NEW), "caption": "Nuevo combo.", "key": gw.calls[0][1]["key"]},
        )
    ]
    assert not hasattr(gw, "approve")  # nothing approves it for the networks


async def test_the_menu_is_one_step_and_says_how_many(gw: FakeGateway) -> None:
    state = _state()
    state.open_pick(PICK_MENU)
    assert state.pick_total == 1 and state.pick_reviewing  # no «Paso 1 de 1»
    assert state.pick_can_send is False  # not read yet
    await state._load_pick(PICK_MENU)
    assert state.pick_menu.count_label == "12 productos de la Galería"
    assert "los primeros 9" in state.pick_menu.overflow_note
    assert state.pick_send_label == "Enviar el menú"
    await _drain(state)
    assert [kind for kind, _ in gw.calls] == ["menu"]
    assert state.open_thread.automation_paused is False  # the menu attends the chat again


async def test_no_live_menu_is_a_state_with_its_way_out(
    gw: FakeGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_args: Any) -> MenuPreview:
        raise AttachmentRefused("no_menu")

    monkeypatch.setattr(gw, "menu_preview", refuse)
    state = _state()
    state.open_pick(PICK_MENU)
    await state._load_pick(PICK_MENU)
    assert state.pick_error == ""  # not a failure to retry
    assert state.pick_menu.not_active and state.pick_can_send is False
    assert refusal_message("no_menu", PICK_MENU) == MENU_NOT_ACTIVE


async def test_an_empty_menu_cannot_be_sent(gw: FakeGateway) -> None:
    gw.menu = dataclasses.replace(gw.menu, product_count=0, rows_shown=0, overflows=False)
    state = _state()
    state.open_pick(PICK_MENU)
    await state._load_pick(PICK_MENU)
    assert state.pick_menu.empty and state.pick_can_send is False


async def test_window_closed_while_choosing_offers_the_approved_message(
    gw: FakeGateway,
) -> None:
    gw.fail_with = [WindowClosed(None)]
    state = _state()
    state.open_pick(PICK_MENU)
    await state._load_pick(PICK_MENU)
    await _drain(state)
    assert state.pick_send_error == PICK_WINDOW_CLOSED
    assert state.pick_window_closed and state.pick_can_send is False
    assert state.open_thread.window_open is False
    events = state.pick_to_templates()
    assert state.pick_open is False
    assert WhatsAppChatsState.open_templates in events


async def test_double_tap_queues_once_and_a_retry_reuses_the_key(gw: FakeGateway) -> None:
    state = _state()
    state.open_pick(PICK_PRODUCTS)
    await state._load_pick(PICK_PRODUCTS)
    state.choose_product(SHAWARMA)
    first = state._begin_pick_send()
    assert first is not None
    assert state._begin_pick_send() is None  # the second tap while the first is in flight
    state.pick_sending = False

    gw.fail_with = [RuntimeError("db down")]
    await _drain(state)
    assert state.pick_send_error == SEND_PHOTO_FAILED
    assert state.pick_caption == "Shawarma mixto — $5. ¿Te lo preparo?"  # kept
    await _drain(state)  # «Reintentar»
    keys = [kwargs["key"] for _kind, kwargs in gw.calls]
    assert len(keys) == 2 and keys[0] == keys[1] == first.request_key
    state.open_pick(PICK_PRODUCTS)
    await state._load_pick(PICK_PRODUCTS)
    state.choose_product(SHAWARMA)
    assert state._pick_request_key != first.request_key  # a new intent, a new key


async def test_a_late_result_after_switching_chat_is_dropped(gw: FakeGateway) -> None:
    state = _state()
    state.open_pick(PICK_MENU)
    await state._load_pick(PICK_MENU)
    plan = state._begin_pick_send()
    assert plan is not None
    state.open_thread_id = OTHER_THREAD
    state._reset_conversation()
    assert state._finish_pick_send(plan, "") is False
    assert state.pick_open is False and state.pick_send_error == ""
    state.open_pick(PICK_PRODUCTS)
    session = state._pick_session
    state.close_picker()
    await state._load_pick(PICK_PRODUCTS)  # closed: nothing is read or painted
    assert state.pick_products == [] and state._pick_session != session


async def test_phone_photo_refusals_then_preview_and_send(gw: FakeGateway) -> None:
    state = _state()
    _open_media(state, PICK_PHOTO)
    await state.handle_pick_photo([_Upload(b"GIF89a", "image/gif", "a.gif")])
    assert state.pick_photo_error == PHOTO_WRONG_TYPE and state.pick_step == 2
    big = _Upload(b"x" * (15 * 1024 * 1024 + 10), "image/jpeg")
    await state.handle_pick_photo([big])
    assert state.pick_photo_error == PHOTO_TOO_LARGE
    assert big.read_sizes == [15 * 1024 * 1024 + 1]  # never more than the cap + 1
    declared = _Upload(b"", "image/jpeg", size=16 * 1024 * 1024)
    await state.handle_pick_photo([declared])
    assert state.pick_photo_error == PHOTO_TOO_LARGE and declared.read_sizes == []
    await state.handle_pick_photo([_Upload(_bomb(), "image/png")])
    assert state.pick_photo_error == PHOTO_TOO_LARGE  # 50 MP declared in a tiny file
    await state.handle_pick_photo([_Upload(b"not an image", "image/png")])
    assert state.pick_photo_error == PHOTO_UNREADABLE

    data = _png()
    await state.handle_pick_photo([_Upload(data, "image/png", "dir/menu del dia.png")])
    assert state.pick_step == 3 and state.pick_photo_error == ""
    assert state.pick_photo_preview.startswith("data:image/jpeg;base64,")
    assert "pick_photo_preview" in WhatsAppChatsState.vars
    assert "_pick_photo_path" not in WhatsAppChatsState.vars  # the photo never leaves
    staged = Path(state._pick_photo_path)
    assert staged.read_bytes() == data and oct(staged.stat().st_mode & 0o777) == "0o600"
    state.set_pick_caption("Así quedó")
    await _drain(state)
    assert not staged.exists()  # sent: the temp file is gone
    kind, sent = gw.calls[0]
    assert kind == "photo" and sent["content"] == data and sent["content_type"] == "image/png"
    assert sent["filename"] == "menu del dia.png" and sent["caption"] == "Así quedó"


async def test_photo_refused_by_the_backend_is_worded(gw: FakeGateway) -> None:
    gw.fail_with = [AttachmentRefused("too_large")]
    state = _state()
    _open_media(state, PICK_PHOTO)
    await state.handle_pick_photo([_Upload(_png(), "image/png")])
    await _drain(state)
    assert state.pick_send_error == PHOTO_TOO_LARGE and state.pick_open


async def test_a_caption_over_the_limit_switches_send_off(gw: FakeGateway) -> None:
    state = _state()
    _open_media(state, PICK_PIECES)
    await state._load_pick(PICK_PIECES)
    state.choose_piece(PIECE_OK)
    state.set_pick_caption("x" * (MAX_CAPTION_CHARS + 5))
    assert state.pick_caption_error == CAPTION_TOO_LONG
    assert state.pick_can_send is False
    assert await _drain(state) == [] and gw.calls == []


def test_back_keeps_the_choice_and_step_one_closes() -> None:
    state = WhatsAppChatsState()
    state.thread_row = _row()
    state.open_thread_id = THREAD
    _open_media(state, PICK_PIECES)
    state.pick_pieces = []  # nothing loaded: a forged id is refused
    assert state.choose_piece(PIECE_OK) is None and state.pick_step == 2
    state.pick_back()  # back to «¿De dónde?»
    assert state.pick_source == PICK_MEDIA and state.pick_step == 1 and state.pick_open
    events = state.pick_back()  # the first step's back is «Volver al chat»: it closes
    assert state.pick_open is False
    assert "data-orbit-trigger" in str(events)  # and the focus goes back to the «+»


def test_the_tab_renders_the_picker_and_no_link_field() -> None:

    rendered = str(_chat_views().render())

    def present(text: str) -> bool:
        escaped = json.dumps(text)[1:-1].replace("\\", "\\\\")
        return text in rendered or escaped in rendered

    for text in (
        "Enviar algo al cliente",
        "Tus productos",
        "Tu oferta",
        "Tu menú",
        "Formas de pago",
        "Cómo llegar",
        "Fotos y videos",
        "Tus piezas",
        "De tu celular",
        "Lo que preparaste para tus redes.",
        "Una foto que ya tengas guardada.",
        "Texto que acompaña la foto",
        "Este producto no tiene foto: le llegará solo el texto.",
        "Todavía no aprobaste esta pieza: al enviarla, la apruebas solo para este chat.",
        "Buscar en tus productos",
        "Ver todos",
        # m-25027374, decision (vi): the menu's name, awaiting the founder's nod
        "Si respondes tú, tu menú de bienvenida se pausa en este chat.",
        "Elegir una foto",
        "Volver al chat",
    ):
        assert present(text), text
    # The dropzone's `on_drop` (`handle_pick_photo`) is wired by its upload id.
    for handler in ("open_pick", "send_pick", "choose_product", "wa_chat_photo"):
        assert handler in rendered, handler
    assert not present("Foto o menú") and not present("Una foto de tu celular")
    assert not present("Imagen por enlace")
    assert not present("enlace público de la imagen")


async def test_closing_the_drawer_deletes_the_staged_photo(gw: FakeGateway) -> None:
    state = _state()
    _open_media(state, PICK_PHOTO)
    await state.handle_pick_photo([_Upload(_png(), "image/png")])
    first = Path(state._pick_photo_path)
    state.pick_back()  # «Elegir otra foto»
    await state.handle_pick_photo([_Upload(_png(), "image/png")])
    assert not first.exists()  # the replaced photo went away
    second = Path(state._pick_photo_path)
    state.close_picker()
    assert not second.exists() and state._pick_photo_path == ""


async def test_pieces_show_the_approval_date(gw: FakeGateway) -> None:
    state = _state()
    state._zone_name = "America/Bogota"
    _open_media(state, PICK_PIECES)
    await state._load_pick(PICK_PIECES)
    assert state.pick_visible_pieces[0].status_label == "Aprobada el 2 nov."


def test_no_brand_and_see_all() -> None:
    assert refusal_message("no_brand", PICK_PRODUCTS) == NO_BRAND
    state = WhatsAppChatsState()
    state.set_pick_query("pizza")
    state.clear_pick_query()
    assert state.pick_query == ""


async def test_closing_while_a_photo_sends_keeps_the_file_until_it_lands(
    gw: FakeGateway,
) -> None:
    from .whatsapp_chats_state import _PHOTO_DIR

    state = _state()
    _open_media(state, PICK_PHOTO)
    await state.handle_pick_photo([_Upload(_png(), "image/png")])
    assert oct(_PHOTO_DIR.stat().st_mode & 0o777) == "0o700"
    plan = state._begin_pick_send()
    assert plan is not None
    staged = Path(plan.photo_path)
    state.close_picker()  # the owner closes the drawer while it is sending
    assert staged.exists()  # the worker can still read it
    assert state._finish_pick_send(plan, "") is False
    assert not staged.exists()  # gone once the send landed


def _chat_views() -> object:
    """m-25029798: `/whatsapp`'s number list plus the open chat, which is mounted beside
    the single list of «Por responder» (`whatsapp_chat_pane` + `whatsapp_chat_layers`)."""
    import reflex as rx

    from .whatsapp_tab_chats import whatsapp_chat_layers, whatsapp_chat_pane

    return rx.fragment(whatsapp_chat_pane(), whatsapp_chat_layers())


# --- m-25453522: a lost answer never makes the customer get it twice ------------------

PIECE_VIDEO = "20000000-0000-4000-8000-000000000003"
STICKER = "30000000-0000-4000-8000-000000000001"
VIDEO = "30000000-0000-4000-8000-000000000002"
WITH_QR = "40000000-0000-4000-8000-000000000001"
NO_QR = "40000000-0000-4000-8000-000000000002"


@dataclass
class QueueingGateway(FakeGateway):
    """A `FakeGateway` whose sends reach a real outbox (one row per request key, as in
    Postgres) and whose answer can be lost after queuing."""

    outbox: MemoryOutboxRepository = field(
        default_factory=lambda: MemoryOutboxRepository(clock=lambda: datetime.now(UTC))
    )
    lose: bool = False
    meanwhile: Any = None
    card: str = "Puedes pagar aquí."

    def _send(self, kind: str, **kwargs: Any) -> UUID:
        super()._send(kind, **kwargs)  # recorded; raises `fail_with` before queuing
        item = self.outbox.enqueue(
            tenant_id=TENANT,
            connection_id=UUID(CONN),
            thread_id=UUID(THREAD),
            kind="reply",
            payload={"to": "573001112233", "type": kind},
            created_by_user_id=USER,
            request_key=kwargs["key"],
        )
        if self.lose:
            self.lose = False
            if self.meanwhile is not None:
                self.meanwhile()
            raise RuntimeError("the answer was lost")
        return item

    def send_seasonal_media(self, tenant, connection, thread, user, media_id, caption, request_key):
        return self._send("seasonal", media_id=media_id, caption=caption, key=request_key)

    def send_payment_method(self, tenant, connection, thread, user, method_id, request_key):
        return self._send("payment", method_id=method_id, key=request_key)

    def payment_card_preview(self, tenant, connection, thread, method_id) -> str:
        return self.card

    def request_key_state(self, tenant_id: UUID, request_key: str) -> str:
        return self.outbox.request_key_state(tenant_id=tenant_id, request_key=request_key)


@pytest.fixture
def queue(gw: FakeGateway, monkeypatch: pytest.MonkeyPatch) -> QueueingGateway:
    video = _Piece(PIECE_VIDEO, "approved", "Así lo hacemos.", media_type="video", bytes=10)
    fake = QueueingGateway(products=gw.products, pieces=[*gw.pieces, video], menu=gw.menu)
    fake.promotion = SimpleNamespace(draft_id=UUID(PIECE_OK), marked_at=datetime.now(UTC))
    monkeypatch.setattr(state_module, "gateway", lambda: fake)
    return fake


async def _menu(state: WhatsAppChatsState, queue: QueueingGateway) -> None:
    state.open_pick(PICK_MENU)
    await WhatsAppChatsState.load_pick_menu.fn(state)


async def _product(state: WhatsAppChatsState, product_id: str) -> None:
    state.open_pick(PICK_PRODUCTS)
    await WhatsAppChatsState.load_pick_products.fn(state)
    state.choose_product(product_id)


async def _directions(state: WhatsAppChatsState, queue: QueueingGateway, *, point: bool) -> None:
    queue.directions = DirectionsVM(
        present=True, empty=False, has_point=point, name="La Esquina", address="Av. 5"
    )
    state.open_pick(PICK_DIRECTIONS)
    await WhatsAppChatsState.load_pick_directions.fn(state)


async def _piece(state: WhatsAppChatsState, piece_id: str) -> None:
    _open_media(state, PICK_PIECES)
    await WhatsAppChatsState.load_pick_pieces.fn(state)
    state.choose_piece(piece_id)


async def _offer(state: WhatsAppChatsState, queue: QueueingGateway) -> None:
    state.open_pick(PICK_OFFER)
    await WhatsAppChatsState.load_pick_offer.fn(state)


async def _seasonal(state: WhatsAppChatsState, media_id: str) -> None:
    state.open_pick(PICK_MEDIA)
    state.pick_seasonal = [SeasonalPickVM(id=STICKER), SeasonalPickVM(id=VIDEO, is_video=True)]
    state.pick_seasonal_loaded = True
    state.choose_media_source(PICK_SEASONAL)
    state.choose_seasonal(media_id)


async def _photo(state: WhatsAppChatsState, queue: QueueingGateway) -> None:
    _open_media(state, PICK_PHOTO)
    await state.handle_pick_photo([_Upload(_png(), "image/png")])


async def _payment(state: WhatsAppChatsState, method_id: str) -> None:
    state.open_pick(PICK_PAYMENTS)
    state.pick_payments = [
        PaymentCardVM(id=WITH_QR, name="Nequi", has_qr=True),
        PaymentCardVM(id=NO_QR, name="Efectivo"),
    ]
    state.pick_payments_loaded = True
    state.choose_payment(method_id)
    await WhatsAppChatsState.load_payment_preview.fn(state)


#: Every «+» send: (state, gateway) → its panel, one tap from «Enviar».
_PICKS: dict[str, Any] = {
    "menu": _menu,
    "product with photo": lambda state, queue: _product(state, SHAWARMA),
    "product as text": lambda state, queue: _product(state, LIMONADA),
    "location as map": lambda state, queue: _directions(state, queue, point=True),
    "location as text": lambda state, queue: _directions(state, queue, point=False),
    "image piece": lambda state, queue: _piece(state, PIECE_OK),
    "video piece": lambda state, queue: _piece(state, PIECE_VIDEO),
    "offer": _offer,
    "sticker": lambda state, queue: _seasonal(state, STICKER),
    "seasonal video": lambda state, queue: _seasonal(state, VIDEO),
    "phone photo": _photo,
    "payment with QR": lambda state, queue: _payment(state, WITH_QR),
    "payment without QR": lambda state, queue: _payment(state, NO_QR),
}


@pytest.mark.parametrize("pick", list(_PICKS))
async def test_a_lost_answer_never_queues_the_same_thing_twice(
    queue: QueueingGateway, pick: str
) -> None:
    state = _state()
    await _PICKS[pick](state, queue)
    assert state.pick_can_send and state.pick_send_error == ""
    queue.lose = True
    await _drain(state)
    assert len(queue.outbox.rows) == 1 and state.pick_send_error

    state.close_picker()
    await _PICKS[pick](state, queue)
    assert state.pick_send_error == UNCONFIRMED_NOTICE  # the reopened panel says so
    assert not state.pick_send_failed  # «Enviar», not «Reintentar»
    events = await _drain(state)  # it had been queued: nothing goes, and no success is said
    assert len(queue.outbox.rows) == 1 and len(queue.calls) == 1
    assert state.pick_send_error == ALREADY_QUEUED_NOTICE and not state.pick_send_failed
    assert state.pick_open and state.pick_step == state.pick_total
    assert state.pick_send_label == SEND_AGAIN_LABEL
    assert WhatsAppChatsState.refresh in events and state._send_doubts == {}

    await _drain(state)  # «Enviar» again: on purpose, a new message
    assert len(queue.outbox.rows) == 2
    assert not state.pick_open and state.pick_send_error == ""


async def _lose(state: WhatsAppChatsState, queue: QueueingGateway, pick: str = "menu") -> None:
    await _PICKS[pick](state, queue)
    queue.lose = True
    await _drain(state)


@pytest.mark.parametrize("close", [True, False])
@pytest.mark.parametrize("status", ["failed", "dead"])
async def test_a_row_that_will_never_go_is_not_reused(
    queue: QueueingGateway, status: str, close: bool
) -> None:
    state = _state()
    await _PICKS["menu"](state, queue)
    queue.lose = True
    events = await _drain(state)
    assert WhatsAppChatsState.refresh in events  # unknown: it may be in the chat already
    assert state.pick_send_failed  # «Reintentar», right after the failure
    [first] = queue.outbox.rows.values()
    first.status = status
    if close:
        state.close_picker()
        await _menu(state, queue)
    await _drain(state)
    assert [row.status for row in queue.outbox.rows.values()] == [status, "pending"]
    assert not state.pick_open and state._send_doubts == {}


async def test_when_the_row_cannot_be_read_nothing_goes_and_the_key_is_kept(
    queue: QueueingGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    def down(tenant_id: UUID, request_key: str) -> str:
        raise RuntimeError("db down")

    state = _state()
    await _lose(state, queue)
    state.close_picker()
    read = queue.request_key_state
    monkeypatch.setattr(queue, "request_key_state", down)
    await _menu(state, queue)
    await _drain(state)
    assert len(queue.outbox.rows) == 1 and len(queue.calls) == 1
    assert state.pick_open and state.pick_send_failed
    assert state.pick_send_error not in ("", ALREADY_QUEUED_NOTICE)

    monkeypatch.setattr(queue, "request_key_state", read)
    await _drain(state)  # readable again: it had been queued
    assert len(queue.outbox.rows) == 1
    assert state.pick_send_error == ALREADY_QUEUED_NOTICE


async def test_a_send_that_was_never_queued_goes_with_the_same_key(
    queue: QueueingGateway,
) -> None:
    state = _state()
    queue.fail_with = [RuntimeError("down before queuing")]
    await _menu(state, queue)
    await _drain(state)
    state.close_picker()
    await _menu(state, queue)
    await _drain(state)
    [row] = queue.outbox.rows.values()
    keys = [kwargs["key"] for _kind, kwargs in queue.calls]
    assert keys == [row.request_key, row.request_key]
    assert not state.pick_open and state._send_doubts == {}


async def test_a_changed_total_is_never_reported_as_sent(queue: QueueingGateway) -> None:
    queue.card = "Total: $50.000"
    state = _state()
    await _lose(state, queue, "payment with QR")
    state.close_picker()
    queue.card = "Total: $80.000"
    await _PICKS["payment with QR"](state, queue)
    events = await _drain(state)
    assert len(queue.outbox.rows) == 1 and state.pick_open
    assert state.pick_send_error == ALREADY_QUEUED_NOTICE
    assert not any("success" in str(event) for event in events)
    await _drain(state)
    assert len(queue.outbox.rows) == 2


async def test_directions_that_turned_into_a_map_are_never_reported_as_sent(
    queue: QueueingGateway,
) -> None:
    state = _state()
    await _lose(state, queue, "location as text")
    state.close_picker()
    await _PICKS["location as map"](state, queue)
    await _drain(state)
    assert len(queue.outbox.rows) == 1
    assert state.pick_send_error == ALREADY_QUEUED_NOTICE
    await _drain(state)
    assert len(queue.outbox.rows) == 2


@pytest.mark.parametrize("pick", ["menu", "sticker"])
async def test_a_row_sent_hours_ago_takes_a_second_tap_to_go_again(
    queue: QueueingGateway, monkeypatch: pytest.MonkeyPatch, pick: str
) -> None:
    at = [datetime(2026, 12, 30, 9, 0, tzinfo=UTC)]
    monkeypatch.setattr(WhatsAppChatsState, "_now", lambda self: at[0])
    state = _state()
    await _lose(state, queue, pick)
    state.close_picker()
    [first] = queue.outbox.rows.values()
    first.status = "sent"
    at[0] += timedelta(hours=8)
    await _PICKS[pick](state, queue)
    await _drain(state)
    assert len(queue.outbox.rows) == 1 and state.pick_send_error == ALREADY_QUEUED_NOTICE
    await _drain(state)
    assert [row.status for row in queue.outbox.rows.values()] == ["sent", "pending"]


@pytest.mark.parametrize("lost", [True, False])
@pytest.mark.parametrize("queued_first", [True, False])
async def test_reopening_while_the_first_send_is_in_flight_queues_once(
    queue: QueueingGateway,
    monkeypatch: pytest.MonkeyPatch,
    queued_first: bool,
    lost: bool,
) -> None:
    entered, gate = threading.Event(), threading.Event()
    send, calls = queue.send_menu_list, []

    def held(*args: Any, **kwargs: Any) -> UUID:
        calls.append(args)
        if len(calls) > 1:
            return send(*args, **kwargs)
        item = send(*args, **kwargs) if queued_first else None
        entered.set()
        assert gate.wait(5)
        item = item or send(*args, **kwargs)
        if lost:
            raise RuntimeError("the answer was lost")
        return item

    monkeypatch.setattr(queue, "send_menu_list", held)
    state = _state()
    await _menu(state, queue)
    first = asyncio.create_task(_drain(state))
    assert await asyncio.to_thread(entered.wait, 5)
    state.close_picker()
    await _menu(state, queue)
    assert state.pick_send_error == ""  # still in flight: nothing unconfirmed to say
    await _drain(state)
    assert len(queue.outbox.rows) == 1
    assert state.pick_send_error == (ALREADY_QUEUED_NOTICE if queued_first else "")
    gate.set()
    events = await first
    assert len(queue.outbox.rows) == 1
    assert not any("No pudimos confirmar" in str(event) for event in events)
    assert state._send_doubts == {} and state.banner == ""
    assert state._queued_keys == frozenset()  # read once, by the earlier try

    # The next one, on purpose, is a new message.
    if not state.pick_open:
        await _menu(state, queue)
    await _drain(state)
    assert len(queue.outbox.rows) == 2


@pytest.mark.parametrize("queued", [True, False])
async def test_an_unknown_outcome_keeps_the_key_noted_at_the_start(
    queue: QueueingGateway, queued: bool
) -> None:
    state = _state()
    await _menu(state, queue)
    if queued:
        queue.lose, queue.meanwhile = True, state.close_picker
    else:
        queue.fail_with = [RuntimeError("x")]
    await _drain(state)
    state.close_picker()
    await _menu(state, queue)
    assert state.pick_send_error == UNCONFIRMED_NOTICE
    await _drain(state)
    assert len(queue.outbox.rows) == 1


async def test_a_doubt_older_than_a_day_is_ignored(
    queue: QueueingGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = [datetime(2026, 12, 30, 9, 0, tzinfo=UTC)]
    monkeypatch.setattr(WhatsAppChatsState, "_now", lambda self: at[0])
    state = _state()
    await _lose(state, queue)
    state.close_picker()
    at[0] += timedelta(hours=25)
    await _menu(state, queue)
    assert state.pick_send_error == ""
    await _drain(state)
    assert len(queue.outbox.rows) == 2


async def test_the_answer_lost_after_the_panel_closed_still_counts(
    queue: QueueingGateway,
) -> None:
    state = _state()
    await _menu(state, queue)
    queue.lose, queue.meanwhile = True, state.close_picker
    await _drain(state)
    await _menu(state, queue)
    assert state.pick_send_error == UNCONFIRMED_NOTICE
    await _drain(state)
    assert len(queue.outbox.rows) == 1
    assert state.pick_send_error == ALREADY_QUEUED_NOTICE


async def test_only_the_doubted_thing_is_held_back(queue: QueueingGateway) -> None:
    state = _state()
    await _lose(state, queue, "product with photo")
    state.close_picker()
    state.open_pick(PICK_PRODUCTS)
    assert state.pick_send_error == UNCONFIRMED_NOTICE  # this option, before choosing
    await WhatsAppChatsState.load_pick_products.fn(state)
    state.choose_product(LIMONADA)
    assert state.pick_send_error == ""
    state.pick_back()
    assert state.pick_send_error == UNCONFIRMED_NOTICE  # back on the list, said again
    state.choose_product(SHAWARMA)
    assert state.pick_send_error == UNCONFIRMED_NOTICE
    state.pick_back()
    state.choose_product(SHAWARMA)  # the same one again, after «Atrás»
    assert state.pick_send_error == UNCONFIRMED_NOTICE
    state.pick_back()
    state.choose_product(LIMONADA)
    await _drain(state)
    assert len(queue.outbox.rows) == 2
    await _PICKS["product with photo"](state, queue)
    await _drain(state)
    assert len(queue.outbox.rows) == 2  # the other send did not clear it


async def test_a_key_left_in_doubt_never_goes_out_with_other_content(
    queue: QueueingGateway,
) -> None:
    state = _state()
    await _lose(state, queue, "product with photo")
    state.set_pick_caption("Hoy con papas")
    await _drain(state)  # «Reintentar» with another text: a message of its own
    assert len(queue.outbox.rows) == 2
    await _PICKS["product with photo"](state, queue)
    await _drain(state)  # and the first text is still the one that was queued
    assert len(queue.outbox.rows) == 2


async def test_a_doubt_belongs_to_its_chat(queue: QueueingGateway) -> None:
    state = _state()
    await _lose(state, queue)
    state._change_chat(CONN, OTHER_THREAD)
    state.thread_row = _row(OTHER_THREAD)
    await _menu(state, queue)
    assert state.pick_send_error == ""
    await _drain(state)
    assert len(queue.outbox.rows) == 2

    state._change_chat(CONN, THREAD)
    state.thread_row = _row()
    await _menu(state, queue)
    assert state.pick_send_error == UNCONFIRMED_NOTICE
    await _drain(state)
    assert len(queue.outbox.rows) == 2


async def test_a_refusal_that_proves_nothing_was_queued_forgets_it(
    queue: QueueingGateway,
) -> None:
    state = _state()
    queue.fail_with = [RuntimeError("x"), WindowClosed(None)]
    await _menu(state, queue)
    await _drain(state)
    assert state._send_doubts
    state.close_picker()
    await _menu(state, queue)
    await _drain(state)
    assert state._send_doubts == {}


async def test_a_chat_that_is_gone_takes_its_doubts(queue: QueueingGateway) -> None:
    state = _state()
    await _lose(state, queue)
    state._forget_chat(chat_key(CONN, THREAD))
    assert state._send_doubts == {}


@pytest.mark.parametrize("moved", ["closed", "another_chat", "another_thing"])
async def test_already_queued_away_from_its_panel_names_the_chat(
    queue: QueueingGateway, monkeypatch: pytest.MonkeyPatch, moved: str
) -> None:
    state = _state()
    await _lose(state, queue, "product with photo")
    state.close_picker()
    await _PICKS["product with photo"](state, queue)
    entered, gate = threading.Event(), threading.Event()
    read = queue.request_key_state

    def held(*args: Any) -> str:
        found = read(*args)
        entered.set()
        assert gate.wait(5)
        return found

    monkeypatch.setattr(queue, "request_key_state", held)
    check = asyncio.create_task(_drain(state))
    assert await asyncio.to_thread(entered.wait, 5)
    if moved == "closed":
        state.close_picker()
    elif moved == "another_chat":
        state._change_chat(CONN, OTHER_THREAD)
    else:
        state.pick_back()
        state.choose_product(LIMONADA)
    gate.set()
    events = await check
    named = "G. ya estaba en camino"  # the toast's repr escapes the accent of «María»
    assert any("Tu mensaje a Mar" in str(e) and named in str(e) for e in events)
    assert len(queue.outbox.rows) == 1
    if moved == "another_thing":  # the panel says nothing about what was not sent
        assert state.pick_send_error == "" and state.pick_send_label != SEND_AGAIN_LABEL
        await _drain(state)
        assert len(queue.outbox.rows) == 2


def test_the_already_queued_toast_names_the_chat_when_it_can() -> None:
    assert already_queued_toast("María G.", "el mensaje aprobado") == (
        "El mensaje aprobado a María G. ya estaba en camino: "
        "no lo enviamos dos veces. Míralo en ese chat."
    )
    assert already_queued_toast("", "tu mensaje") == ALREADY_QUEUED_NOTICE
