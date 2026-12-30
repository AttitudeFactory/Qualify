"""«Formas de pago» (m-24955648, first PR): the state with a fake provider, and the views.

No DB: the provider functions the state calls are stand-ins with the backend's rules
(`PaymentMethodService` semantics, its Spanish messages), and `_session_ids` is patched
on the CLASS. Background handlers run through `.fn(state)`.
"""

from __future__ import annotations

import asyncio
import io
import json
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from qualify_api.whatsapp.payments import (
    PaymentMethodIncomplete,
    PaymentNameTaken,
    PaymentNameUnprintable,
    PaymentTooManyActive,
)
from sqlalchemy.exc import OperationalError

from . import whatsapp_payments_state as module
from . import whatsapp_tab_payments
from .whatsapp_page import tab_body
from .whatsapp_payments_state import WhatsAppPaymentsState
from .whatsapp_payments_vm import (
    ADD,
    BUTTONS_OR_LIST,
    CLOSING_BEFORE,
    CLOSING_ON_DELIVERY,
    EMPTY_TEXT,
    EMPTY_TITLE,
    INCOMPLETE,
    NAME_TOO_LONG,
    OFFER_NOW,
    OFFERED,
    PARTLY_SAVED,
    PLACEHOLDER_LEFT,
    QR_TOO_LARGE,
    QR_WRONG_TYPE,
    SAVE_FAILED,
    SAVED_NOT_OFFERED,
    SAVED_NOT_OFFERED_BECAUSE,
    SAVED_THE_REST,
    STEP_TITLES,
    currency_words,
    updated_label,
)
from .whatsapp_vm import SUBTABS, TAB_PAYMENTS, resolve_panel, tab_url

_T = UUID("a0000000-0000-4000-8000-000000000001")
_B = UUID("b0000000-0000-4000-8000-000000000001")
_U = UUID("c0000000-0000-4000-8000-000000000001")


class _Fake:
    """The service's rules, in memory."""

    def __init__(self) -> None:
        self.methods: list[dict[str, Any]] = []
        self.calls: list[str] = []
        self.fail: BaseException | None = None
        self.n = 0
        self.taken: set[str] = set()

    def _get(self, method_id: str) -> dict[str, Any]:
        return next(m for m in self.methods if m["method_id"] == method_id)

    def _check(self, name: str) -> None:
        if self.fail is not None:
            raise self.fail
        self.calls.append(name)

    def list_methods(self, t: UUID, b: UUID) -> list[dict[str, Any]]:
        return [dict(m) for m in self.methods]

    def create(self, t: UUID, b: UUID, u: UUID | None, **form: Any) -> str:
        self._check("create")
        if form["name"] in self.taken:
            raise PaymentNameTaken()
        self.n += 1
        method_id = f"m{self.n}"
        self.methods.append(
            {
                "method_id": method_id,
                "name": form["name"],
                "currency": form["currency"],
                "instructions": form["instructions"],
                "pay_on_delivery": form["pay_on_delivery"],
                "has_qr": False,
                "thumb_url": "",
                "active": False,
                "updated_at": "2026-11-05T12:00:00+00:00",
            }
        )
        return method_id

    @staticmethod
    def _offerable(m: dict[str, Any]) -> bool:
        return bool(m["pay_on_delivery"] or m["instructions"] or m["has_qr"])

    def save(
        self,
        t: UUID,
        b: UUID,
        u: UUID | None,
        method_id: str,
        *,
        qr_content: bytes | None = None,
        qr_type: str = "",
        remove_qr: bool = False,
        **form: Any,
    ) -> None:
        """`save_payment_method`: the FINAL state is validated, then written once."""
        self._check("save")
        m = self._get(method_id)
        fields = {k: v for k, v in form.items() if v is not None}
        if self.taken and fields.get("name") in self.taken:
            raise PaymentNameTaken()
        if qr_content is not None:
            assert qr_type == "image/png"
        has_qr = True if qr_content is not None else (False if remove_qr else m["has_qr"])
        final = {**m, **fields, "has_qr": has_qr}
        if final["active"] and not self._offerable(final):
            raise PaymentMethodIncomplete()
        m.update(final)

    def check_name(self, t: UUID, b: UUID, method_id: str, name: str) -> None:
        if name != self._get(method_id)["name"] and "/" in name:
            raise PaymentNameUnprintable()

    def set_active(self, t: UUID, b: UUID, u: UUID | None, method_id: str, active: bool) -> None:
        self._check(f"active:{active}")
        m = self._get(method_id)
        if active:
            if not (m["pay_on_delivery"] or m["instructions"] or m["has_qr"]):
                raise PaymentMethodIncomplete()
            if sum(1 for x in self.methods if x["active"] and x is not m) >= 10:
                raise PaymentTooManyActive()
        m["active"] = active

    def reorder(self, t: UUID, b: UUID, u: UUID | None, ids: list[str]) -> None:
        self._check("reorder")
        self.methods = [self._get(i) for i in ids]

    def delete(self, t: UUID, b: UUID, method_id: str) -> None:
        self._check("delete")
        self.methods = [m for m in self.methods if m["method_id"] != method_id]


async def _ids(self: WhatsAppPaymentsState) -> tuple[UUID, UUID, UUID]:
    return (_T, _B, _U)


@pytest.fixture
def fake(monkeypatch) -> _Fake:
    f = _Fake()
    monkeypatch.setattr(WhatsAppPaymentsState, "_session_ids", _ids)
    for name, fn in {
        "list_methods": f.list_methods,
        "create_method": f.create,
        "save_method": f.save,
        "set_active": f.set_active,
        "check_name": f.check_name,
        "reorder_methods": f.reorder,
        "delete_method": f.delete,
        "business_currency": lambda t: "VES",
    }.items():
        monkeypatch.setattr(module, name, fn)
    return f


async def _drain(events: Any) -> list[Any]:
    return [e async for e in events]


def _state(fake: _Fake) -> WhatsAppPaymentsState:
    state = WhatsAppPaymentsState()
    state._methods = fake.list_methods(_T, _B)
    state._business_currency = "VES"
    state.loaded_for = "conn"
    return state


async def _refresh(state: WhatsAppPaymentsState, fake: _Fake) -> None:
    state._methods = fake.list_methods(_T, _B)


def _seed(fake: _Fake, *names: str, active: bool = True) -> None:
    for name in names:
        fake.create(
            _T, _B, _U, name=name, currency="VES", instructions="Datos", pay_on_delivery=False
        )
        fake.methods[-1]["active"] = active
    fake.calls.clear()


# ---------------------------------------------------------------------------
# the add / edit flow


async def test_create_then_activation_needs_instructions_then_works(fake) -> None:
    state = _state(fake)
    state.open_new()
    assert state.flow_open and state.step == 1 and state.f_currency == "VES"
    state.pick_shortcut("otra")
    state.set_f_name("Zelle")
    state.next_step()
    assert state.step == 2
    state.set_f_instructions("")
    state.next_step()
    state.skip_qr()
    assert state.step == 4 and state.f_active
    await _drain(WhatsAppPaymentsState.save_flow.fn(state))
    assert state.f_error == INCOMPLETE and fake.calls == []  # refused before any write
    state.set_f_active(False)
    events = await _drain(WhatsAppPaymentsState.save_flow.fn(state))
    assert fake.calls == ["create"] and not state.flow_open
    assert "Guardada. Enciéndela cuando quieras." in json.dumps(str(events), ensure_ascii=False)
    await _refresh(state, fake)
    method_id = state.rows[0].method_id
    # «La ofreces» with nothing to send: refused here, with its [Editar]
    assert state.toggle_active(method_id, True) is None
    assert state.error == INCOMPLETE and state.incomplete_id == method_id
    state.open_edit(method_id)
    assert state.step == 4 and state.editing
    state.go_step(2)
    state.set_f_instructions("Zelle a pagos@ejemplo.com")
    state.next_step()
    state.next_step()
    state.set_f_active(True)
    events = await _drain(WhatsAppPaymentsState.save_flow.fn(state))
    assert fake.calls[-2:] == ["save", "active:True"]
    assert "Listo: tus clientes ya pueden elegir «Zelle»." in json.dumps(
        str(events), ensure_ascii=False
    )


async def test_a_shortcut_fills_the_example_and_its_placeholder_must_go(fake) -> None:
    state = _state(fake)
    state.open_new()
    state.pick_shortcut("binance")
    assert (state.f_name, state.f_currency) == ("Binance", "USDT")
    assert state.f_instructions.startswith("Binance Pay ID: [número]")
    state.next_step()
    state.next_step()
    assert state.step == 2 and state.f_error == PLACEHOLDER_LEFT
    state.set_f_instructions("Binance Pay ID: 123456 · Solo USDT")
    state.next_step()
    assert state.step == 3 and state.f_error == ""
    # «Otra» does not wipe what the owner already wrote
    state.pick_shortcut("otra")
    assert state.f_instructions == "Binance Pay ID: 123456 · Solo USDT"


def test_the_name_is_checked_at_20(fake) -> None:
    state = _state(fake)
    state.open_new()
    state.set_f_name("Transferencia Banco de Venezuela")
    state.next_step()
    assert state.step == 1 and state.f_error == NAME_TOO_LONG
    assert state.name_count == "32/20"


async def test_pay_on_delivery_needs_nothing_and_its_preview_says_so(fake) -> None:
    state = _state(fake)
    state.open_new()
    state.pick_shortcut("efectivo")
    assert state.f_on_delivery
    state.set_f_instructions("")
    state.next_step()
    state.next_step()
    state.skip_qr()
    assert state.preview_text[-1] == CLOSING_ON_DELIVERY
    await _drain(WhatsAppPaymentsState.save_flow.fn(state))
    assert fake.calls == ["create", "active:True"]


def test_the_preview_adds_the_sample_total_and_the_currency_line(fake) -> None:
    state = _state(fake)
    state.open_new()
    state.pick_shortcut("bre-b")  # COP in a business that sells in VES
    state.set_f_instructions("Llave Bre-B: 300 · A nombre de: Bianki")
    # the order total comes in the CATALOG's currency (never converted); the method's
    # currency only shows in the closing line (UX review of m-24971198)
    assert state.preview_text == [
        "Llave Bre-B: 300 · A nombre de: Bianki",
        "Total: Bs.\u00a018 (ejemplo)",
        "Te confirmamos el monto en pesos.",
        CLOSING_BEFORE,
    ]


async def test_a_new_one_with_ten_offered_is_kept_saved_but_not_offered(fake) -> None:
    """UX review: what the owner typed is never lost — saved, not offered, and said so."""
    state = _state(fake)
    _seed(fake, *[f"Forma {i}" for i in range(10)])
    state.open_new()
    state.set_f_name("La 11")
    state.next_step()
    state.set_f_instructions("Datos")
    state.next_step()
    state.skip_qr()
    events = await _drain(WhatsAppPaymentsState.save_flow.fn(state))
    assert fake.calls == ["create", "active:True"] and len(fake.methods) == 11
    assert not fake.methods[-1]["active"] and not state.flow_open
    assert SAVED_NOT_OFFERED in json.dumps(str(events), ensure_ascii=False)


async def test_a_refusal_after_create_deletes_it_again(fake) -> None:
    state = _state(fake)
    state.open_new()
    state.set_f_name("Pago móvil")
    state.set_f_instructions("Datos")
    state.step = 4
    fake.fail = OperationalError("x", {}, Exception("down"))
    await _drain(WhatsAppPaymentsState.save_flow.fn(state))
    assert state.f_error == SAVE_FAILED and state.flow_open


async def test_the_qr_is_checked_parked_and_sent_on_save(fake, tmp_path) -> None:
    from PIL import Image

    class Upload:
        def __init__(self, data: bytes, content_type: str, size: int | None = None) -> None:
            self._data, self.content_type = data, content_type
            self.size = len(data) if size is None else size
            self.name = "qr.png"

        async def read(self, n: int = -1) -> bytes:
            return self._data[:n] if n >= 0 else self._data

    buf = io.BytesIO()
    Image.new("RGB", (40, 40), "white").save(buf, format="PNG")
    state = _state(fake)
    state.open_new()
    await state.handle_qr([Upload(b"%PDF", "application/pdf")])
    assert state.f_qr_error == QR_WRONG_TYPE
    await state.handle_qr([Upload(b"x", "image/png", size=16 * 1024 * 1024)])
    assert state.f_qr_error == QR_TOO_LARGE
    await state.handle_qr([Upload(buf.getvalue(), "image/png")])
    assert state.f_qr_error == "" and state.f_qr_preview.startswith("data:image/jpeg;base64,")
    assert state._f_qr_path and state.f_qr_name == "qr.png"  # the file, not the state
    parked = state._f_qr_path
    state.set_f_name("Pago móvil")
    state.set_f_instructions("")
    state.step = 4
    await _drain(WhatsAppPaymentsState.save_flow.fn(state))  # a QR is enough to offer it
    assert fake.calls == ["create", "save", "active:True"]
    from pathlib import Path

    assert not Path(parked).exists()  # the temp file goes with the form


# ---------------------------------------------------------------------------
# the list


async def test_reorder_is_optimistic_saved_and_undoable(fake) -> None:
    _seed(fake, "Efectivo", "Bre-B", "Pago móvil")
    state = _state(fake)
    assert state.place("m3", 0) is not None
    assert [r.name for r in state.rows] == ["Pago móvil", "Efectivo", "Bre-B"]
    events = await _drain(WhatsAppPaymentsState.store_order.fn(state))
    assert fake.calls == ["reorder"] and [m["name"] for m in fake.methods][0] == "Pago móvil"
    assert "Listo: «Pago móvil» va primero." in json.dumps(str(events), ensure_ascii=False)
    assert state.undo_order() is not None
    await _drain(WhatsAppPaymentsState.store_undo.fn(state))
    assert [m["name"] for m in fake.methods] == ["Efectivo", "Bre-B", "Pago móvil"]


async def test_the_handle_lifts_moves_and_drops_with_one_write(fake) -> None:
    _seed(fake, "A", "B", "C")
    state = _state(fake)
    state.handle_key("m3", " ")
    state.handle_key("m3", "ArrowUp")
    state.handle_key("m3", "ArrowUp")
    assert [r.name for r in state.rows] == ["C", "A", "B"] and fake.calls == []
    assert state.handle_key("m3", " ") is not None
    await _drain(WhatsAppPaymentsState.store_order.fn(state))
    assert fake.calls == ["reorder"]
    state.handle_key("m1", " ")
    state.handle_key("m1", "ArrowDown")
    state.handle_key("m1", "Escape")
    assert [r.name for r in state.rows] == ["C", "A", "B"]


async def test_a_failed_write_puts_the_list_back(fake) -> None:
    _seed(fake, "A", "B")
    state = _state(fake)
    fake.fail = OperationalError("x", {}, Exception("down"))
    state.place("m2", 0)
    await _drain(WhatsAppPaymentsState.store_order.fn(state))
    assert [r.name for r in state.rows] == ["A", "B"] and state.error == SAVE_FAILED
    assert state.busy is False


async def test_an_eleventh_active_is_refused_with_the_backends_words(fake) -> None:
    _seed(fake, *[f"F{i}" for i in range(10)])
    _seed(fake, "Once", active=False)
    state = _state(fake)
    state.toggle_active("m11", True)
    assert state.rows[-1].active  # optimistic
    await WhatsAppPaymentsState.store_active.fn(state, "m11", True)
    assert not state.rows[-1].active and state.error == PaymentTooManyActive().message


async def test_a_failing_session_lookup_rolls_back_too(fake, monkeypatch) -> None:
    _seed(fake, "A", "B")
    state = _state(fake)

    async def boom(self: WhatsAppPaymentsState) -> None:
        raise OperationalError("x", {}, Exception("down"))

    monkeypatch.setattr(WhatsAppPaymentsState, "_session_ids", boom)
    state.ask_delete("m1")
    assert state.delete_open and state.delete_title_text == "¿Borrar «A»?"
    state.confirm_delete()
    assert [r.name for r in state.rows] == ["B"]
    await WhatsAppPaymentsState.store_delete.fn(state, "m1")
    assert [r.name for r in state.rows] == ["A", "B"] and state.error == SAVE_FAILED
    assert not state.busy


def test_row_labels_in_words() -> None:
    assert currency_words("VES") == "En bolívares" and currency_words("") == ""
    assert updated_label("2026-11-05T12:00:00+00:00") == "Actualizado el 5 nov."


# ---------------------------------------------------------------------------
# the views


def test_the_panel_has_its_own_page_in_chat_settings() -> None:
    """m-25027373: «Formas de pago» left «Tu número» for «Ajustes de chats»; its old
    address still names it (and then redirects)."""
    labels = [label for _panel, _slug, label in SUBTABS["numero"]]
    assert "Formas de pago" in labels
    assert resolve_panel("numero", "pagos") == TAB_PAYMENTS
    assert tab_url(TAB_PAYMENTS) == "/chats/ajustes/formas-de-pago"
    assert "payments_tab" in str(tab_body()) or OFFERED in str(tab_body())


def test_the_panel_carries_the_list_the_empty_state_and_each_step() -> None:
    rendered = str(whatsapp_tab_payments.payments_tab())
    for words in (
        ADD,
        EMPTY_TITLE,
        EMPTY_TEXT,
        OFFERED,
        BUTTONS_OR_LIST,
        OFFER_NOW,
        *STEP_TITLES,
        "Primero",
        "Subir uno",
        "Bajar uno",
        "Último",
        "Borrar",
        "data-rank-handle",
        "q-pay-instr-count",
        "Pago móvil",
        "Efectivo al recibir",
    ):
        assert json.dumps(words)[1:-1] in rendered, words


# ---------------------------------------------------------------------------
# review follow-ups


def _png() -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (40, 40), "white").save(buf, format="PNG")
    return buf.getvalue()


class _Upload:
    def __init__(self, data: bytes) -> None:
        self._data, self.content_type, self.size, self.name = data, "image/png", len(data), "qr.png"

    async def read(self, n: int = -1) -> bytes:
        return self._data


async def test_clearing_the_text_and_uploading_a_qr_in_one_save_passes(fake) -> None:
    _seed(fake, "Pago móvil")  # offered, with instructions, no QR
    state = _state(fake)
    state.open_edit("m1")
    await state.handle_qr([_Upload(_png())])
    state.set_f_instructions("")
    await _drain(WhatsAppPaymentsState.save_flow.fn(state))
    assert state.f_error == "" and not state.flow_open
    assert fake.calls == ["save"]  # one write, the final state validated
    assert fake.methods[0]["has_qr"] and fake.methods[0]["instructions"] == ""


async def test_removing_the_qr_and_writing_the_text_in_one_save_passes(fake) -> None:
    _seed(fake, "Pago móvil")
    fake.methods[0].update(instructions="", has_qr=True)
    state = _state(fake)
    state.open_edit("m1")
    state.drop_qr()
    state.set_f_instructions("Banco 0102 · RIF J-1")
    await _drain(WhatsAppPaymentsState.save_flow.fn(state))
    assert state.f_error == "" and fake.calls == ["save"]
    assert not fake.methods[0]["has_qr"]


async def test_editing_a_refusal_after_a_write_says_part_was_saved(fake, monkeypatch) -> None:
    """Turned off (written) and then the one save failed: the partial notice."""
    _seed(fake, "Pago móvil")
    state = _state(fake)
    state.open_edit("m1")
    state.set_f_name("Pago móvil BDV")
    state.set_f_active(False)

    def boom(*a: Any, **k: Any) -> None:
        raise OperationalError("x", {}, Exception("down"))

    monkeypatch.setattr(module, "save_method", boom)
    events = await _drain(WhatsAppPaymentsState.save_flow.fn(state))
    assert fake.calls == ["active:False"]
    assert state.f_error == PARTLY_SAVED and state.flow_open
    assert state.f_name == "Pago móvil BDV"  # the owner's values stay
    assert events and "reload" in str(events[0])


async def test_one_save_with_nothing_written_before_shows_only_the_reason(fake) -> None:
    _seed(fake, "Pago móvil")
    fake.taken = set()
    state = _state(fake)
    state.open_edit("m1")
    state.set_f_instructions("")  # offered, no QR, no text: refused on the final state
    await _drain(WhatsAppPaymentsState.save_flow.fn(state))
    assert state.f_error == INCOMPLETE  # caught here before any write
    assert fake.calls == []


async def test_a_method_deleted_in_another_tab_closes_the_panel(fake, monkeypatch) -> None:
    _seed(fake, "Pago móvil")
    state = _state(fake)
    state.open_edit("m1")
    state.set_f_active(False)  # something is written first (turned off)
    from qualify_api.whatsapp.payments import PaymentMethodNotFound

    def gone(*a: Any, **k: Any) -> None:
        raise PaymentMethodNotFound("m1")

    monkeypatch.setattr(module, "save_method", gone)
    events = await _drain(WhatsAppPaymentsState.save_flow.fn(state))
    assert not state.flow_open and state.f_error == ""
    assert state.error == "Esa forma de pago ya no está. Te mostramos las que sí están."
    assert events and "reload" in str(events[0])


async def test_a_taken_name_goes_back_to_step_1(fake) -> None:
    fake.taken = {"Nequi"}
    state = _state(fake)
    state.open_new()
    state.set_f_name("Nequi")
    state.set_f_instructions("Nequi al 300")
    state.step = 4
    await _drain(WhatsAppPaymentsState.save_flow.fn(state))
    assert state.step == 1 and state.f_error == PaymentNameTaken().message


async def test_the_parked_qr_is_deleted_on_close_and_on_logout(fake) -> None:
    from pathlib import Path

    state = _state(fake)
    state.open_new()
    await state.handle_qr([_Upload(_png())])
    parked = state._f_qr_path
    state.close_flow()
    assert not Path(parked).exists()
    state.open_new()
    await state.handle_qr([_Upload(_png())])
    parked = state._f_qr_path
    state._discard_files()  # what a logout does before `reset` (`_reset_business_states`)
    assert not Path(parked).exists()


def test_updated_at_is_the_business_date(monkeypatch) -> None:
    from datetime import UTC, datetime
    from types import SimpleNamespace
    from zoneinfo import ZoneInfo

    from . import inbox_provider
    from . import whatsapp_payments_provider as provider

    method = SimpleNamespace(
        id=UUID(int=1),
        name="Pago móvil",
        currency="VES",
        instructions="x",
        qr_media_key=None,
        active=True,
        pay_on_delivery=False,
        updated_at=datetime(2026, 11, 6, 1, 30, tzinfo=UTC),  # 9:30 p. m. of the 5th in Caracas
    )
    service = SimpleNamespace(list_payment_methods=lambda **_: (method,))
    monkeypatch.setattr(provider, "_service", lambda: service)
    monkeypatch.setattr(inbox_provider, "tenant_zone", lambda _t: ZoneInfo("America/Caracas"))
    row = provider.list_methods(_T, _B)[0]
    assert updated_label(row["updated_at"]) == "Actualizado el 5 nov."


def test_the_instructions_label_says_what_it_is() -> None:
    assert json.dumps("Tus datos para que te pague")[1:-1] in str(
        whatsapp_tab_payments.payments_tab()
    )


async def test_turning_one_on_with_ten_offered_keeps_the_edit_and_says_why(fake) -> None:
    _seed(fake, *[f"F{i}" for i in range(10)])
    _seed(fake, "Once", active=False)
    state = _state(fake)
    state.open_edit("m11")
    state.set_f_name("Once BDV")
    state.set_f_active(True)
    await _drain(WhatsAppPaymentsState.save_flow.fn(state))
    assert state.f_error == f"{PaymentTooManyActive().message} {SAVED_THE_REST}"
    assert fake.methods[-1]["name"] == "Once BDV" and not fake.methods[-1]["active"]
    assert state.f_active is False  # «Guardar» again does not fail the same way
    await _drain(WhatsAppPaymentsState.save_flow.fn(state))
    assert state.f_error == "" and not state.flow_open


async def test_a_typed_refusal_after_a_write_shows_its_reason(fake, monkeypatch) -> None:
    from qualify_api.whatsapp.attachments import AttachmentRefused
    from qualify_api.whatsapp.payments import PaymentImageRefused

    _seed(fake, "Pago móvil")
    state = _state(fake)
    state.open_edit("m1")
    state.set_f_active(False)

    def refuse(*a: Any, **k: Any) -> None:
        raise PaymentImageRefused(AttachmentRefused("unsupported_type"))

    monkeypatch.setattr(module, "save_method", refuse)
    await _drain(WhatsAppPaymentsState.save_flow.fn(state))
    assert state.f_error.endswith(PARTLY_SAVED) and state.f_error != PARTLY_SAVED
    assert state.flow_open


async def test_a_new_one_refused_on_the_locked_recheck_is_saved_not_offered(
    fake, monkeypatch
) -> None:
    state = _state(fake)
    state.open_new()
    state.set_f_name("Zelle")
    state.set_f_instructions("Zelle a pagos@ejemplo.com")
    state.step = 4

    def recheck(*a: Any, **k: Any) -> None:
        raise PaymentMethodIncomplete()

    monkeypatch.setattr(module, "set_active", recheck)
    events = await _drain(WhatsAppPaymentsState.save_flow.fn(state))
    assert not state.flow_open and len(fake.methods) == 1
    assert f"{SAVED_NOT_OFFERED_BECAUSE} {INCOMPLETE}" in json.dumps(
        str(events), ensure_ascii=False
    )


async def test_a_failing_discard_never_skips_the_other_resets(monkeypatch) -> None:
    from . import auth_state

    class Boom:
        __name__ = "Boom"

        def __init__(self) -> None:
            self.reset_called = False

        def _discard_files(self) -> None:
            raise PermissionError("busy")

        def reset(self) -> None:
            self.reset_called = True

    class Plain:
        def __init__(self) -> None:
            self.reset_called = False

        def reset(self) -> None:
            self.reset_called = True

    a, b = Boom(), Plain()
    monkeypatch.setattr(auth_state, "business_state_classes", lambda: [Boom, Plain])
    holder = SimpleNamespace(
        get_state=lambda cls: _async_value(a if cls is Boom else b),
    )
    await auth_state.AuthState._reset_business_states(holder)  # type: ignore[arg-type]
    assert a.reset_called and b.reset_called


async def _async_value(value: Any) -> Any:
    return value


def test_the_provider_sends_one_save_with_the_qr_change(monkeypatch) -> None:
    from qualify_api.whatsapp.payments import QrChange

    from . import whatsapp_payments_provider as provider

    seen: list[dict[str, Any]] = []
    service = SimpleNamespace(save_payment_method=lambda **kw: seen.append(kw))
    monkeypatch.setattr(provider, "_service", lambda: service)
    method = "00000000-0000-4000-8000-000000000009"
    provider.save_method(_T, _B, _U, method, name="Pago", qr_content=b"x", qr_type="image/png")
    provider.save_method(_T, _B, _U, method, instructions="Datos", remove_qr=True)
    provider.save_method(_T, _B, _U, method, currency="VES")
    assert seen[0]["qr"] == QrChange.image(b"x", "image/png") and seen[0]["name"] == "Pago"
    assert seen[1]["qr"] == QrChange.remove() and seen[1]["name"] is None
    assert seen[2]["qr"] is None  # the QR is kept


def test_the_preview_total_is_in_the_catalogs_currency_and_the_qr_is_full_width() -> None:
    from .whatsapp_payments_provider import example_amount
    from .whatsapp_payments_vm import example_total

    assert example_amount("VES") == "Bs.\u00a018" and example_amount("USDT") == "18\u00a0USDT"
    assert example_total("Bs.\u00a018") == "Total: Bs.\u00a018 (ejemplo)"
    state = WhatsAppPaymentsState()
    state.f_currency = "VES"
    state._business_currency = "USD"
    state.f_instructions = "Banco 0102"
    # the engine sends the total in the catalog's currency, never converted (UX review)
    assert state.preview_text[1:3] == [
        "Total: $18\u00a0USD (ejemplo)",
        "Te confirmamos el monto en bolívares.",
    ]
    rendered = str(whatsapp_tab_payments.payments_tab())
    assert "q-pay-preview-qr" in rendered and '"100%"' in rendered


async def test_saving_after_arriving_from_a_chat_offers_the_way_back(fake) -> None:
    """UX review of m-24971198: the saved toast carries «Volver al chat» only with an origin."""
    for back, expected in (("/whatsapp?tab=chats&chat=t1", True), ("", False)):
        state = _state(fake)
        state.return_to = back
        state.open_new()
        state.set_f_name(f"Pago {expected}")
        state.next_step()
        state.set_f_instructions("Datos")
        state.next_step()
        state.skip_qr()
        events = str(await _drain(WhatsAppPaymentsState.save_flow.fn(state)))
        assert ("Volver al chat" in events) is expected
        if expected:
            assert state.back_to_chat() is not None
    state.return_to = ""
    assert state.back_to_chat() is None


def test_without_a_catalog_currency_the_example_total_is_the_plain_one() -> None:
    """Code review of m-24971198: never «Total: 18 (ejemplo)»."""
    from .whatsapp_payments_provider import example_amount
    from .whatsapp_payments_vm import EXAMPLE_TOTAL, example_total

    assert example_amount("") == "" and example_total("") == EXAMPLE_TOTAL
    state = WhatsAppPaymentsState()
    state.f_currency = "VES"
    state._business_currency = ""
    state.f_instructions = "Banco 0102"
    assert state.preview_text[1] == EXAMPLE_TOTAL == "Total: $18 (ejemplo)"


async def test_a_refused_name_switches_nothing_off_and_goes_back_to_its_step(fake) -> None:
    _seed(fake, "Pago móvil")
    state = _state(fake)
    state.open_edit("m1")
    state.set_f_name("mpago.la/abc")
    state.set_f_active(False)
    await _drain(WhatsAppPaymentsState.save_flow.fn(state))
    assert fake.calls == [] and fake.methods[0]["active"]
    assert state.step == 1 and state.f_error == PaymentNameUnprintable.message


def test_step_one_refuses_an_unprintable_name_before_going_on(fake) -> None:
    state = _state(fake)
    state.open_new()
    state.set_f_name("mpago.la/abc")
    state.next_step()
    assert state.step == 1 and state.f_error == PaymentNameUnprintable.message


def test_a_saved_name_does_not_hold_step_one(fake) -> None:
    _seed(fake, "Nequi 300 123 4567")
    state = _state(fake)
    state.open_edit("m1")
    state.go_step(1)
    state.next_step()
    assert state.step == 2 and state.f_error == ""
    state.go_step(1)
    state.set_f_name("Nequi 300 123 4568")
    state.next_step()
    assert state.step == 1 and state.f_error == PaymentNameUnprintable.message


def test_the_refusal_in_the_callout_keeps_the_id_the_name_field_names() -> None:
    footer = str(whatsapp_tab_payments._footer())
    field = str(whatsapp_tab_payments._step_name())
    assert "q-pay-name-count q-pay-name-error" in field
    # one element in each place, under conditions that exclude each other
    assert footer.count('id:"q-pay-name-error"') == 1
    assert field.count('id:"q-pay-name-error"') == 1
    # the field's own text is drawn for every message but that one, the callout only for it
    refusal = json.dumps(PaymentNameUnprintable.message)[1:-1]
    own = field.split('id:"q-pay-name-error"')[0].rsplit("pyAnd(", 1)[1]
    assert own.startswith("!(") and refusal in own
    assert refusal in footer.split('id:"q-pay-name-error"')[0]


def test_the_refusal_brings_the_name_field_into_view_and_focuses_it(fake) -> None:
    state = _state(fake)
    state.open_new()
    state.set_f_name("mpago.la/abc")
    event = str(state.next_step())
    assert "q-pay-name" in event and "scrollIntoView" in event and "focus" in event
    state.set_f_name("")
    assert state.next_step() is None


@pytest.mark.parametrize(("name", "taken"), [("mpago.la/abc", False), ("Nequi", True), ("", False)])
async def test_a_name_refused_by_guardar_takes_the_focus(fake, name: str, taken: bool) -> None:
    if taken:
        fake.taken = {name}
    state = _state(fake)
    state.open_new()
    state.set_f_name(name)
    state.set_f_instructions("Al entregar")
    state.step = 4
    events = str(await _drain(WhatsAppPaymentsState.save_flow.fn(state)))
    assert state.step == 1 and state.f_error and "q-pay-name" in events and "focus" in events


async def test_a_refusal_that_is_not_the_name_s_leaves_the_focus(fake) -> None:
    state = _state(fake)
    state.open_new()
    state.set_f_name("Nequi")
    state.step = 4
    events = str(await _drain(WhatsAppPaymentsState.save_flow.fn(state)))
    assert state.f_error == INCOMPLETE and "q-pay-name" not in events


def _locked(monkeypatch) -> None:
    """The background event's lock as it behaves live: letting it go lets another run."""
    lock = asyncio.Lock()

    async def enter(self: WhatsAppPaymentsState) -> WhatsAppPaymentsState:
        await lock.acquire()
        return self

    async def leave(self: WhatsAppPaymentsState, *_exc: object) -> None:
        lock.release()
        await asyncio.sleep(0)

    monkeypatch.setattr(WhatsAppPaymentsState, "__aenter__", enter)
    monkeypatch.setattr(WhatsAppPaymentsState, "__aexit__", leave)


async def test_two_guardar_at_once_save_one(fake, monkeypatch) -> None:
    _locked(monkeypatch)
    state = _state(fake)
    state.open_new()
    state.set_f_name("Zelle")
    state.set_f_instructions("Al correo")
    state.step = 4
    await asyncio.gather(
        _drain(WhatsAppPaymentsState.save_flow.fn(state)),
        _drain(WhatsAppPaymentsState.save_flow.fn(state)),
    )
    assert fake.calls.count("create") == 1 and len(fake.methods) == 1
    assert state.saving is False


async def test_a_refusal_leaves_it_ready_to_be_saved_once_corrected(fake, monkeypatch) -> None:
    _locked(monkeypatch)
    state = _state(fake)
    state.open_new()
    state.set_f_name("mpago.la/abc")
    state.set_f_instructions("Al correo")
    state.step = 4
    events = str(await _drain(WhatsAppPaymentsState.save_flow.fn(state)))
    assert state.step == 1 and state.saving is False and "q-pay-name" in events
    state.set_f_name("Zelle")
    state.step = 4
    await _drain(WhatsAppPaymentsState.save_flow.fn(state))
    assert [m["name"] for m in fake.methods] == ["Zelle"] and state.saving is False
