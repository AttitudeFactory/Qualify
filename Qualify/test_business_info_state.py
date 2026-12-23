"""«Datos de tu negocio» (m-25017300): the state, over a fake provider (no DB). Background
handlers run through `.fn(state)`."""

from __future__ import annotations

from datetime import time
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from qualify_api.business_info import BusinessInfo, Shift, clean_shifts, clean_website
from qualify_api.business_info.stale import StaleCounts, StalePieces

from . import business_info_state as module
from . import business_info_vm as vm
from . import whatsapp_payments_state as payments
from .business_info_provider import BusinessData
from .business_info_state import BusinessInfoState
from .whatsapp_page import whatsapp_profile_index
from .whatsapp_payments_state import BUSINESS_SCOPE, WhatsAppPaymentsState
from .whatsapp_payments_vm import saved_text

_T = UUID("a0000000-0000-4000-8000-000000000001")


class _Fake:
    def __init__(self) -> None:
        self.info = BusinessInfo()
        self.lines: tuple[vm.Line, ...] = ()
        self.uy = False
        self.website_on = True
        self.fail: BaseException | None = None
        self.saved: list[str] = []

    def load(self, _tenant: UUID) -> BusinessData:
        if self.fail is not None:
            raise self.fail
        return BusinessData(self.info, self.uy, self.lines, (), self.website_on)

    def save_website(self, _tenant: UUID, website: str) -> None:
        if self.fail is not None:
            raise self.fail
        self.info = BusinessInfo(website=clean_website(website))
        self.saved.append("website")

    def remove_website(self, _tenant: UUID) -> None:
        if self.fail is not None:
            raise self.fail
        self.info = BusinessInfo()
        self.saved.append("no website")

    def save_hours(self, _tenant: UUID, shifts: list[Shift]) -> None:
        if self.fail is not None:
            raise self.fail
        self.info = BusinessInfo(self.info.address, "", clean_shifts(shifts))
        self.saved.append("hours")

    def save_address(self, _tenant: UUID, address: str, reference: str) -> None:
        if self.fail is not None:
            raise self.fail
        self.info = BusinessInfo(address, reference, self.info.shifts)
        self.saved.append("address")


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> _Fake:
    fake = _Fake()
    monkeypatch.setattr(module, "load", fake.load)
    monkeypatch.setattr(module, "save_hours", fake.save_hours)
    monkeypatch.setattr(module, "save_address", fake.save_address)
    monkeypatch.setattr(module, "save_website", fake.save_website)
    monkeypatch.setattr(module, "remove_website", fake.remove_website)
    monkeypatch.setattr(module, "load_outdated", lambda _t: (StalePieces(), False))
    monkeypatch.setattr(module, "sells_food_of", lambda _t: True)

    async def tenant(_self: Any) -> UUID:
        return _T

    monkeypatch.setattr(BusinessInfoState, "_tenant", tenant)
    return fake


def _new() -> BusinessInfoState:
    return BusinessInfoState(_reflex_internal_init=True)


async def _run(events: Any) -> list[Any]:
    if hasattr(events, "__aiter__"):
        return [e async for e in events]
    await events
    return []


async def _enter(state: BusinessInfoState, query: str = "") -> None:
    href = f"http://x/brand/negocio{query}"
    await _run(BusinessInfoState.enter_history.fn(state, {"visit": "d:1", "href": href}))


async def test_hours_in_three_steps_then_one_day_changes(fake: _Fake) -> None:
    state = _new()
    await _enter(state)
    BusinessInfoState.open.fn(state, "horario")
    assert state.step == 1 and not state.direct
    for day in range(2, 8):
        BusinessInfoState.toggle_day.fn(state, day)
    BusinessInfoState.next_step.fn(state)
    BusinessInfoState.next_step.fn(state)  # no times yet
    assert state.step == 2 and state.hours_error == vm.MISSING_TIME
    BusinessInfoState.set_opens.fn(state, "common", 0, "17:00")
    BusinessInfoState.set_closes.fn(state, "common", 0, "23:00")
    BusinessInfoState.next_step.fn(state)
    assert state.step == 3 and state.preview == "Mar a dom 5 p. m. a 11 p. m."
    assert [r.text for r in state.week_rows][0] == "Cerrado"

    BusinessInfoState.open_day.fn(state, 6)
    BusinessInfoState.set_closes.fn(state, "day", 0, "02:00")
    BusinessInfoState.day_done.fn(state)
    # «Atrás» and «Siguiente» with nothing changed keep Saturday's own hours
    BusinessInfoState.back_step.fn(state)
    BusinessInfoState.next_step.fn(state)
    assert state.week_rows[5].text == "5 p. m. a 2 a. m."
    assert fake.saved == []

    await _run(BusinessInfoState.submit_hours.fn(state))
    assert fake.saved == ["hours"] and state.view == "" and state.changed == "horario"

    await _enter(state)
    BusinessInfoState.open.fn(state, "horario")
    assert state.step == 3 and state.direct and len(state.week_rows) == 7


async def test_two_day_overlap_marks_both_and_saves_nothing(fake: _Fake) -> None:
    state = _new()
    await _enter(state)
    BusinessInfoState.open.fn(state, "horario")
    BusinessInfoState.toggle_day.fn(state, 5)
    BusinessInfoState.toggle_day.fn(state, 6)
    BusinessInfoState.next_step.fn(state)
    BusinessInfoState.set_opens.fn(state, "common", 0, "18:00")
    BusinessInfoState.set_closes.fn(state, "common", 0, "03:00")
    BusinessInfoState.next_step.fn(state)
    BusinessInfoState.open_day.fn(state, 6)
    BusinessInfoState.set_opens.fn(state, "day", 0, "02:00")
    BusinessInfoState.set_closes.fn(state, "day", 0, "10:00")
    BusinessInfoState.day_done.fn(state)
    await _run(BusinessInfoState.submit_hours.fn(state))
    assert fake.saved == [] and "viernes" in state.hours_error
    assert [r.weekday for r in state.week_rows if r.marked] == [5, 6]


async def test_seven_closed_days_are_refused_and_removing_empties_the_week(fake: _Fake) -> None:
    fake.info = BusinessInfo(shifts=(Shift(1, time(9), time(18)),))
    state = _new()
    await _enter(state, "?dato=horario")
    assert state.step == 3
    BusinessInfoState.open_day.fn(state, 1)
    BusinessInfoState.set_day_on.fn(state, False)
    BusinessInfoState.day_done.fn(state)
    await _run(BusinessInfoState.submit_hours.fn(state))
    assert state.hours_error == vm.ALL_CLOSED and fake.saved == []
    BusinessInfoState.ask_remove.fn(state, "horario")
    await _run(BusinessInfoState.confirm_remove.fn(state))
    assert fake.info.shifts == () and not state.has_hours


async def test_a_failed_read_is_not_an_empty_business(fake: _Fake) -> None:
    fake.fail = RuntimeError("down")
    state = _new()
    await _enter(state)
    assert state.load_error == vm.LOAD_FAILED and not state.loaded


async def test_a_failed_save_keeps_what_was_typed(fake: _Fake) -> None:
    state = _new()
    await _enter(state, "?dato=direccion")
    BusinessInfoState.set_form_address.fn(state, "Calle 1")
    fake.fail = RuntimeError("down")
    await _run(BusinessInfoState.submit_address.fn(state))
    assert state.address_error == vm.ADDRESS_SAVE_FAILED
    assert state.form_address == "Calle 1" and state.view == "direccion"


async def test_the_whatsapp_address_arrives_written_and_is_not_saved_by_itself(
    fake: _Fake,
) -> None:
    fake.lines = (vm.Line("+57 300", "Calle 9"),)
    state = _new()
    await _enter(state, "?dato=direccion")
    assert state.form_address == "Calle 9" and state.brought_from_whatsapp
    assert not state._dirty() and fake.saved == []


async def test_leaving_with_changes_asks_first(fake: _Fake) -> None:
    state = _new()
    await _enter(state)
    BusinessInfoState.open.fn(state, "direccion")
    BusinessInfoState.set_form_address.fn(state, "Calle 2")
    BusinessInfoState.back.fn(state)
    assert state.leave_open and state.view == "direccion"
    state.leave_open = False
    await _enter(state)  # the phone's «atrás»
    assert state.leave_open and state.view == "direccion"
    BusinessInfoState.discard.fn(state)
    assert state.view == "" and fake.saved == []


async def test_the_way_back_and_the_clock_of_uruguay(fake: _Fake) -> None:
    fake.uy = True
    fake.info = BusinessInfo(shifts=(Shift(1, time(17), time(23)),))
    state = _new()
    await _enter(state, "?volver=https%3A%2F%2Fotro.sitio")
    assert state.return_to == "" and state.back_href == "/brand/kit"
    assert state.hours_text.startswith("Lunes de 17:00 a 23:00.")
    await _enter(state, "?volver=%2Fcreate")
    assert state.back_href == "/create" and state.back_label == "Volver a tu publicación"


async def test_payments_read_without_a_whatsapp_number(
    fake: _Fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = WhatsAppPaymentsState(_reflex_internal_init=True)

    async def ids(_self: Any) -> tuple[UUID, UUID, None]:
        assert _self.business
        return _T, _T, None

    monkeypatch.setattr(WhatsAppPaymentsState, "_session_ids", ids)
    monkeypatch.setattr(payments, "list_methods", lambda _t, _b: [])
    monkeypatch.setattr(payments, "business_currency", lambda _t: "COP")
    await WhatsAppPaymentsState.ensure_business_loaded.fn(state)
    assert state.loaded_for == BUSINESS_SCOPE and not state.load_error


def _saved_week(*days: int) -> BusinessInfo:
    return BusinessInfo(shifts=tuple(Shift(d, time(9), time(18)) for d in days))


async def test_uruguay_previews_on_the_24_hour_clock(fake: _Fake) -> None:
    fake.uy = True
    fake.info = BusinessInfo(shifts=(Shift(1, time(17), time(23)),))
    state = _new()
    await _enter(state, "?dato=horario")
    assert state.preview == "Lun 17:00 a 23:00"
    assert state.week_rows[0].text == "17:00 a 23:00"


async def test_a_failed_save_or_removal_says_so_and_keeps_the_week(fake: _Fake) -> None:
    fake.info = _saved_week(1, 2)
    state = _new()
    await _enter(state, "?dato=horario")
    BusinessInfoState.open_day.fn(state, 1)
    BusinessInfoState.set_closes.fn(state, "day", 0, "20:00")
    BusinessInfoState.day_done.fn(state)
    fake.fail = RuntimeError("down")
    await _run(BusinessInfoState.submit_hours.fn(state))
    assert state.hours_error == vm.HOURS_SAVE_FAILED and state.view == "horario"
    assert state.week_rows[0].text == "9 a. m. a 8 p. m." and not state.saving
    BusinessInfoState.ask_remove.fn(state, "horario")
    await _run(BusinessInfoState.confirm_remove.fn(state))
    assert state.hours_error == vm.HOURS_REMOVE_FAILED and not state.saving
    fake.fail = None
    await _enter(state, "?dato=direccion")
    state._data = BusinessData(BusinessInfo(address="Calle 1"), False, (), ())
    fake.fail = RuntimeError("down")
    BusinessInfoState.ask_remove.fn(state, "direccion")
    await _run(BusinessInfoState.confirm_remove.fn(state))
    assert state.address_error == vm.ADDRESS_REMOVE_FAILED


async def test_changing_one_day_keeps_what_another_tab_saved(fake: _Fake) -> None:
    fake.info = _saved_week(1, 2)
    state = _new()
    await _enter(state, "?dato=horario")
    fake.info = BusinessInfo(shifts=(*_saved_week(1, 3).shifts,))  # another tab
    BusinessInfoState.open_day.fn(state, 1)
    BusinessInfoState.set_closes.fn(state, "day", 0, "20:00")
    BusinessInfoState.day_done.fn(state)
    await _run(BusinessInfoState.submit_hours.fn(state))
    assert [(s.weekday, s.closes_at.hour) for s in fake.info.shifts] == [(1, 20), (3, 18)]


async def test_saving_and_leaving_from_the_days_goes_to_the_missing_hours(fake: _Fake) -> None:
    state = _new()
    await _enter(state)
    BusinessInfoState.open.fn(state, "horario")
    BusinessInfoState.toggle_day.fn(state, 1)
    BusinessInfoState.save_and_leave.fn(state)
    assert state.step == 2 and state.hours_error == vm.MISSING_TIME and fake.saved == []


async def test_an_empty_address_with_none_saved_is_not_saved(fake: _Fake) -> None:
    state = _new()
    await _enter(state, "?dato=direccion")
    await _run(BusinessInfoState.submit_address.fn(state))
    assert state.address_error == vm.WRITE_ADDRESS and fake.saved == [] and not state.saving


async def test_unticking_24_hours_gives_the_hours_back(fake: _Fake) -> None:
    state = _new()
    await _enter(state)
    BusinessInfoState.open.fn(state, "horario")
    BusinessInfoState.set_opens.fn(state, "common", 0, "09:00")
    BusinessInfoState.set_closes.fn(state, "common", 0, "12:00")
    BusinessInfoState.add_range.fn(state, "common")
    BusinessInfoState.set_all_day.fn(state, True)
    BusinessInfoState.set_all_day.fn(state, False)
    assert [(r.opens, r.closes) for r in state.common_rows] == [("09:00", "12:00"), ("", "")]


async def test_the_payments_panel_of_chat_settings_is_the_numbers_again(
    fake: _Fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The panel is shared: after «Datos de tu negocio», chat settings reads by number."""
    state = WhatsAppPaymentsState(_reflex_internal_init=True)
    state.business = True
    assert await state._on_number(BUSINESS_SCOPE)
    assert not await state._on_number("conn-1")

    async def no_number(_self: Any, _cls: Any) -> SimpleNamespace:
        return SimpleNamespace(selected_connection_id="")

    monkeypatch.setattr(WhatsAppPaymentsState, "get_state", no_number)
    await WhatsAppPaymentsState.ensure_loaded.fn(state)
    assert state.business is False
    assert not await state._on_number(BUSINESS_SCOPE)


def test_the_payment_saved_without_a_number_promises_only_images() -> None:
    assert saved_text("Efectivo", True, with_number=False) == (
        "Listo: tus imágenes nuevas muestran «Efectivo»."
    )
    assert "tus clientes" in saved_text("Efectivo", True)


def test_the_whatsapp_profile_leads_back_here_only_when_opened_from_here() -> None:
    def opened(volver: str) -> bool:
        state = SimpleNamespace(router=SimpleNamespace(url=SimpleNamespace(
            query_parameters={"volver": volver}
        )))  # fmt: skip
        return BusinessInfoState.computed_vars["from_business"].fget(state)

    assert opened(vm.ROUTE) and not opened("/create") and not opened("")
    page = str(whatsapp_profile_index())
    assert vm.BACK_TO_WHATSAPP_RETURN in page and f'to:"{vm.ROUTE}"' in page


async def test_the_business_panel_reads_and_saves_on_the_tenants_brand_not_the_numbers(
    fake: _Fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two brands: the tenant's own and the one behind the selected WhatsApp number."""
    own, numbers = UUID(int=1), UUID(int=2)
    used: list[tuple[str, UUID]] = []

    async def states(_self: Any, cls: type) -> SimpleNamespace:
        return SimpleNamespace(
            session_tenant_id=str(_T),
            selected_connection_id=str(UUID(int=3)),
            has_whatsapp=True,
        )

    def read(_tenant: UUID, brand: UUID) -> list[dict[str, Any]]:
        used.append(("read", brand))
        return []

    def create(_tenant: UUID, brand: UUID, _user: None, **_form: Any) -> str:
        used.append(("save", brand))
        return "m1"

    monkeypatch.setattr(WhatsAppPaymentsState, "get_state", states)
    monkeypatch.setattr(payments, "default_brand_id", lambda _t: own)
    monkeypatch.setattr(payments, "brand_for_number", lambda _t, _c: numbers)
    monkeypatch.setattr(payments, "acting_user_id", lambda _t: None)
    monkeypatch.setattr(payments, "business_currency", lambda _t: "COP")
    monkeypatch.setattr(payments, "list_methods", read)
    monkeypatch.setattr(payments, "create_method", create)
    state = WhatsAppPaymentsState(_reflex_internal_init=True)

    await WhatsAppPaymentsState.ensure_business_loaded.fn(state)
    state._brand_id = ""  # the save looks the brand up by itself too
    state.flow_open, state.f_name, state.f_on_delivery = True, "Efectivo", True
    state.f_active = False
    await _run(WhatsAppPaymentsState.save_flow.fn(state))

    assert used == [("read", own), ("save", own)]


async def test_from_crear_saving_goes_back_in_one_tap(fake: _Fake) -> None:
    state = _new()
    await _enter(state, "?dato=direccion&volver=%2Fcreate%3Fpaso%3D2")
    assert state.returns_to_post
    BusinessInfoState.set_form_address.fn(state, "Calle 1 # 2-3")
    events = await _run(BusinessInfoState.submit_address.fn(state))
    assert fake.saved == ["address"]
    assert "/create?paso=2" in str(events[0]) and "history.go" in str(events[0])
    assert state.view == vm.VIEW_SUMMARY and "guardamos tu dirección." in str(events[-1])


async def test_another_site_is_ignored_and_saving_stays(fake: _Fake) -> None:
    state = _new()
    await _enter(state, "?dato=direccion&volver=https%3A%2F%2Fotro.sitio%2Fcreate")
    assert state.return_to == "" and not state.returns_to_post
    BusinessInfoState.set_form_address.fn(state, "Calle 1 # 2-3")
    events = await _run(BusinessInfoState.submit_address.fn(state))
    assert "otro.sitio" not in str(events) and state.changed == vm.VIEW_ADDRESS


async def test_old_pieces_are_said_under_their_card(
    fake: _Fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    stale = StalePieces(hours=StaleCounts(week=2))
    monkeypatch.setattr(module, "load_outdated", lambda _t: (stale, True))
    state = _new()
    await _enter(state)
    assert state.hours_stale.text.startswith("2 publicaciones sin publicar")
    assert state.address_stale.text == "" and state.menu_published is True

    def broken(_tenant: UUID) -> None:
        raise RuntimeError("db")

    monkeypatch.setattr(module, "load_outdated", broken)
    await _enter(state)
    assert state.hours_stale.text == "" and not state.menu_published


@pytest.mark.parametrize("published", [False, True])
@pytest.mark.parametrize(
    "stale",
    [StalePieces(), StalePieces(products=StaleCounts(pending=1))],
    ids=["style off: no menu pieces", "style on: an old menu piece"],
)
async def test_a_published_menu_is_said_only_when_there_is_one(
    fake: _Fake, monkeypatch: pytest.MonkeyPatch, stale: StalePieces, published: bool
) -> None:
    monkeypatch.setattr(module, "load_outdated", lambda _t: (stale, published))
    state = _new()
    await _enter(state)
    assert state.menu_published is published
    assert bool(state.menu_stale.text) is bool(stale.products.total)


async def test_from_crear_the_toast_says_old_posts_remain(
    fake: _Fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    stale = StalePieces(location=StaleCounts(week=1))
    monkeypatch.setattr(module, "load_outdated", lambda _t: (stale, False))
    state = _new()
    await _enter(state, "?dato=direccion&volver=%2Fcreate%3Fpaso%3D2")
    BusinessInfoState.set_form_address.fn(state, "Calle 1 # 2-3")
    events = await _run(BusinessInfoState.submit_address.fn(state))
    assert "con la anterior" in str(events[-1])


async def test_both_missing_saves_one_then_the_other_then_goes_back(fake: _Fake) -> None:
    state = _new()
    await _enter(state, "?volver=%2Fcreate%3Fpaso%3D2&ambos=1")
    BusinessInfoState.open.fn(state, "direccion")
    BusinessInfoState.set_form_address.fn(state, "Calle 1 # 2-3")
    events = await _run(BusinessInfoState.submit_address.fn(state))
    assert state.view == vm.VIEW_HOURS and "history.go" not in str(events)
    BusinessInfoState.toggle_day.fn(state, 1)
    BusinessInfoState.next_step.fn(state)
    BusinessInfoState.set_opens.fn(state, "common", 0, "16:00")
    BusinessInfoState.set_closes.fn(state, "common", 0, "23:00")
    BusinessInfoState.next_step.fn(state)
    events = await _run(BusinessInfoState.submit_hours.fn(state))
    assert fake.saved == ["address", "hours"] and "history.go" in str(events[0])


async def test_a_second_tap_while_going_on_is_ignored(
    fake: _Fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _new()
    await _enter(state, "?dato=direccion&volver=%2Fcreate%3Fpaso%3D2")
    BusinessInfoState.set_form_address.fn(state, "Calle 1 # 2-3")
    second: list[Any] = []

    async def tap_again(_self: Any) -> None:
        second.extend(await _run(BusinessInfoState.submit_address.fn(state)))

    monkeypatch.setattr(BusinessInfoState, "_read_outdated", tap_again)
    events = await _run(BusinessInfoState.submit_address.fn(state))
    assert second == [] and fake.saved == ["address"]
    assert sum("history.go" in str(e) for e in events) == 1 and state.saving
    BusinessInfoState.leave_page.fn(state)
    assert not state.saving


async def test_a_failed_read_after_saving_frees_the_button(
    fake: _Fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _new()
    await _enter(state, "?dato=direccion&volver=%2Fcreate%3Fpaso%3D2")
    BusinessInfoState.set_form_address.fn(state, "Calle 1 # 2-3")
    saved = fake.save_address

    def save_then_break(*args: Any) -> None:
        saved(*args)
        fake.fail = RuntimeError("db")

    monkeypatch.setattr(module, "save_address", save_then_break)
    await _run(BusinessInfoState.submit_address.fn(state))
    assert not state.saving


async def test_a_new_page_load_starts_free_to_save(fake: _Fake) -> None:
    state = _new()
    href = "http://x/brand/negocio?dato=direccion&volver=%2Fcreate"
    await _run(BusinessInfoState.enter_history.fn(state, {"visit": "a:1", "href": href}))
    state.saving = True  # left so by the full load back to Crear
    await _run(BusinessInfoState.enter_history.fn(state, {"visit": "b:1", "href": href}))
    assert not state.saving
    BusinessInfoState.set_form_address.fn(state, "Calle 1 # 2-3")
    await _run(BusinessInfoState.submit_address.fn(state))
    assert fake.saved == ["address"]


async def test_back_inside_one_load_keeps_a_running_save_busy(fake: _Fake) -> None:
    state = _new()
    await _enter(state, "?dato=direccion")
    state.saving = True  # in flight
    await _enter(state, "?dato=direccion")
    assert state.saving
    await _run(BusinessInfoState.submit_address.fn(state))
    assert fake.saved == []


async def test_the_website_is_added_and_removed_after_asking(fake: _Fake) -> None:
    state = _new()
    await _enter(state)
    assert state.website_on and state.website == ""
    BusinessInfoState.open.fn(state, "web")
    BusinessInfoState.set_form_website.fn(state, "HTTPS://MiNegocio.com/")
    events = await _run(BusinessInfoState.submit_website.fn(state))
    assert state.website == "minegocio.com" and state.view == vm.VIEW_SUMMARY
    assert state.changed == "web" and "Listo: guardamos tu página web." in str(events)
    BusinessInfoState.ask_remove.fn(state, "web")
    assert fake.saved == ["website"]
    events = await _run(BusinessInfoState.confirm_remove.fn(state))
    assert state.website == "" and "Listo: quitamos tu página web." in str(events)


@pytest.mark.parametrize(
    ("typed", "said"),
    [
        ("  ", "Escribe tu página web."),
        ("minegocio", "No parece una página web. Escríbela así: minegocio.com"),
        ("a" * 60 + ".com", "Es muy larga para una imagen. Usa 60 letras o menos."),
        ("instagram.com/x", "Ese enlace es de Instagram. Conéctalo en «Tus redes»."),
        ("wa.me/1", "Ese enlace es de WhatsApp. Conéctalo en «Tus redes»."),
        ("facebook.com/x", "Ese enlace es de Facebook. Aquí va tu página web;"),
    ],
)
async def test_a_refused_website_stays_written(fake: _Fake, typed: str, said: str) -> None:
    state = _new()
    await _enter(state, "?dato=web")
    BusinessInfoState.set_form_website.fn(state, typed)
    await _run(BusinessInfoState.submit_website.fn(state))
    assert state.website_error.startswith(said) and fake.saved == []
    assert state.form_website == typed and state.view == "web" and not state.saving


async def test_a_failed_website_write_says_so(fake: _Fake) -> None:
    fake.info = BusinessInfo(website="minegocio.com")
    state = _new()
    await _enter(state, "?dato=web")
    assert state.form_website == "minegocio.com" and not state._dirty()
    BusinessInfoState.set_form_website.fn(state, "otro.com")
    fake.fail = RuntimeError("down")
    await _run(BusinessInfoState.submit_website.fn(state))
    assert state.website_error == vm.WEBSITE_SAVE_FAILED and state.form_website == "otro.com"
    BusinessInfoState.ask_remove.fn(state, "web")
    await _run(BusinessInfoState.confirm_remove.fn(state))
    assert state.website_error == vm.WEBSITE_REMOVE_FAILED and not state.saving


async def test_leaving_a_changed_website_asks_first(fake: _Fake) -> None:
    state = _new()
    await _enter(state, "?dato=web")
    BusinessInfoState.set_form_website.fn(state, "otro.com")
    BusinessInfoState.back.fn(state)
    assert state.leave_open and state.view == "web"
    assert BusinessInfoState.save_and_leave.fn(state) is BusinessInfoState.submit_website
    BusinessInfoState.discard.fn(state)
    assert state.view == "" and fake.saved == []


async def test_with_the_style_off_there_is_no_website(fake: _Fake) -> None:
    fake.website_on = False
    state = _new()
    await _enter(state, "?dato=web")
    assert state.view == vm.VIEW_SUMMARY and not state.website_on
    assert BusinessInfoState.open.fn(state, "web") is None
    await _run(BusinessInfoState.submit_website.fn(state))
    assert fake.saved == []


@pytest.mark.parametrize(
    ("volver", "goes_back"),
    [
        *((path, True) for path in vm.DATA_RETURN_PATHS),
        ("%2Fcreate%2Fdatos%2Fmenu", True),
        ("/create", True),
        ("/create/datos/otro", False),
        ("/create/datos/menu/mas", False),
        ("/create/datos/menu%3Fx%3D1", False),
        ("/create/datos/../../planner", False),
        ("/planner", False),
        ("https%3A%2F%2Fotro.sitio%2Fcreate%2Fdatos", False),
        ("//otro.sitio/create/datos", False),
        ("%252Fcreate%252Fdatos", False),
    ],
)
async def test_only_known_screens_get_save_and_return(
    fake: _Fake, volver: str, goes_back: bool
) -> None:
    state = _new()
    await _enter(state, f"?dato=web&volver={volver}")
    assert state.returns_to_post is goes_back
    BusinessInfoState.set_form_website.fn(state, "minegocio.com")
    events = await _run(BusinessInfoState.submit_website.fn(state))
    assert ("history.go" in str(events[0]) and "replace(" in str(events[0])) is goes_back


async def test_the_toast_says_old_posts_show_the_old_website(
    fake: _Fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    stale = StalePieces(website=StaleCounts(week=1))
    monkeypatch.setattr(module, "load_outdated", lambda _t: (stale, False))
    state = _new()
    await _enter(state, "?dato=web&volver=/create/datos/contacto")
    BusinessInfoState.set_form_website.fn(state, "minegocio.com")
    events = await _run(BusinessInfoState.submit_website.fn(state))
    assert "/create/datos/contacto" in str(events[0])
    assert "con la anterior" in str(events[-1])


@pytest.mark.parametrize(
    ("food", "words"),
    [(True, "tu menú anterior"), (False, "tu lista de productos anterior")],
)
async def test_the_old_data_notice_names_the_menu_as_the_image_does(
    fake: _Fake, monkeypatch: pytest.MonkeyPatch, food: bool, words: str
) -> None:
    stale = StalePieces(products=StaleCounts(pending=1))
    monkeypatch.setattr(module, "load_outdated", lambda _t: (stale, False))
    monkeypatch.setattr(module, "sells_food_of", lambda _t: food)
    state = _new()
    await _enter(state)
    assert words in state.menu_stale.text
