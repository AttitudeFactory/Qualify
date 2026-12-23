"""State of «Datos de tu negocio» (m-25017300): the summary, the three steps of the hours,
the address and the card on «Tu marca».

The view lives in the address (`?dato=`, `?paso=`): every change pushes one history entry and
`enter_history` restores it on «atrás». Nothing is saved until the owner's «Guardar».
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from dataclasses import asdict
from uuid import UUID

import reflex as rx
from qualify_api.business_info import (
    BusinessInfoError,
    ReferenceTooLong,
    clean_shifts,
    day_name,
    days_text,
)

from . import business_info_vm as vm
from .auth_state import AuthState
from .business_info_provider import (
    BusinessData,
    load,
    load_outdated,
    remove_website,
    save_address,
    save_hours,
    save_website,
    sells_food_of,
)
from .catalog_vm import return_label_for, safe_return_path
from .nav_url import back_url_script
from .tenant import tenant_uuid
from .ui.primitives import focus_field_script
from .ui.route_history import history_ack_value, route_history_ready, visit_document
from .ui.steps import settle_step

logger = logging.getLogger(__name__)

ADDRESS_ID = "negocio-direccion"
REFERENCE_ID = "negocio-referencia"
HOURS_ERROR_ID = "negocio-horario-error"
ADDRESS_ERROR_ID = "negocio-direccion-error"
WEBSITE_ID = "negocio-web"
WEBSITE_ERROR_ID = "negocio-web-error"


def _save_week(tenant_id: UUID, entry: vm.Week, form: vm.Week) -> None:
    """Save the form's week over the one saved NOW (`vm.merged_week`)."""
    current = vm.week_from_shifts(load(tenant_id).info.shifts) if entry else {}
    week = vm.merged_week(entry, form, current)
    if not week:
        raise BusinessInfoError(vm.ALL_CLOSED)
    save_hours(tenant_id, vm.shifts_from_week(week))


class BusinessInfoState(rx.State):
    view: str = vm.VIEW_SUMMARY
    step: int = 1
    history_ack: str = ""
    #: The page load on screen: a new one has no save of its own running.
    _document: str = ""
    return_to: str = ""
    #: Crear asked for the hours AND the address: after one, on to the other.
    both: bool = False
    loading: bool = False
    loaded: bool = False
    load_error: str = ""
    #: The card that just changed: «Vale para lo que crees desde ahora…» goes under it.
    changed: str = ""
    saving: bool = False
    #: §7: what is unpublished and still shows the old hours / address.
    hours_stale: vm.StaleNotice = vm.StaleNotice()
    address_stale: vm.StaleNotice = vm.StaleNotice()
    payments_stale: vm.StaleNotice = vm.StaleNotice()
    contact_stale: vm.StaleNotice = vm.StaleNotice()
    menu_stale: vm.StaleNotice = vm.StaleNotice()
    website_stale: vm.StaleNotice = vm.StaleNotice()
    menu_published: bool = False
    #: «¿Salir sin guardar?»
    leave_open: bool = False
    #: «¿Quitar…?» — "horario", "direccion", "web" or "" (closed).
    remove_open: str = ""

    # the hours being written
    open_days: list[int] = []
    all_day: bool = False
    _week: dict[int, list[tuple[str, str]]] = {}
    _common: list[tuple[str, str]] = [("", "")]
    #: The common ranges already copied to the week: unchanged ones keep a day's own.
    _applied: list[tuple[str, str]] = []
    #: Entered on «Revisa tu horario» with saved hours: no step counter.
    direct: bool = False
    _touched: bool = False
    hours_error: str = ""
    _marked: list[int] = []
    #: The week the form opened with, and the ranges «24 horas» replaced.
    _entry_week: dict[int, list[tuple[str, str]]] = {}
    _before_all_day: list[tuple[str, str]] = []
    _day_before_all_day: list[tuple[str, str]] = []

    # one day's sheet
    day_open: bool = False
    day: int = 1
    day_on: bool = True
    day_all_day: bool = False
    day_also: list[int] = []
    day_error: str = ""
    _day_ranges: list[tuple[str, str]] = [("", "")]

    # the address being written
    form_address: str = ""
    form_reference: str = ""
    _address_base: tuple[str, str] = ("", "")
    brought_from_whatsapp: bool = False
    address_error: str = ""

    # the website being written
    form_website: str = ""
    _website_base: str = ""
    website_error: str = ""

    # what was read
    _data: BusinessData | None = None

    # -- read ------------------------------------------------------------------------------

    @rx.var
    def session_lost(self) -> bool:
        return self.load_error == vm.NO_SESSION

    @rx.var
    def uy(self) -> bool:
        return bool(self._data and self._data.twenty_four_hour)

    @rx.var
    def hours_text(self) -> str:
        if self._data is None:
            return ""
        return vm.hours_summary(self._data.info.shifts, self._data.twenty_four_hour)

    @rx.var
    def has_hours(self) -> bool:
        return bool(self._data and self._data.info.shifts)

    @rx.var
    def address(self) -> str:
        return self._data.info.address if self._data else ""

    @rx.var
    def reference(self) -> str:
        return self._data.info.address_reference if self._data else ""

    @rx.var
    def whatsapp_address(self) -> str:
        return vm.whatsapp_address(self._data.lines) if self._data else ""

    @rx.var
    def difference_note(self) -> str:
        if self._data is None:
            return ""
        return vm.difference_note(self._data.info.address, self._data.lines)

    @rx.var
    def payments_offered(self) -> bool:
        return bool(self._data and any(active for _, active in self._data.payments))

    @rx.var
    def payments_text(self) -> str:
        return vm.payments_summary(self._data.payments) if self._data else ""

    @rx.var
    def has_payments(self) -> bool:
        return bool(self._data and self._data.payments)

    @rx.var
    def has_whatsapp(self) -> bool:
        return bool(self._data and self._data.lines)

    @rx.var
    def from_business(self) -> bool:
        """The WhatsApp profile was opened from here: its way back leads here."""
        try:
            value = self.router.url.query_parameters.get("volver", "")
        except Exception:  # noqa: BLE001 — no router outside a request (tests)
            return False
        return safe_return_path(value) == vm.ROUTE

    @rx.var
    def back_label(self) -> str:
        return return_label_for(self.return_to) if self.return_to else vm.BACK_TO_BRAND

    @rx.var
    def returns_to_post(self) -> bool:
        """Came from Crear: the last button saves and goes back in one tap."""
        return vm.returns_to_post(self.return_to)

    @rx.var
    def back_href(self) -> str:
        return self.return_to or "/brand/kit"

    # -- the form's views ------------------------------------------------------------------

    @rx.var
    def step_title(self) -> str:
        return vm.TITLES[max(1, min(self.step, vm.HOURS_STEPS)) - 1]

    @rx.var
    def day_cards(self) -> list[vm.DayPick]:
        return vm.day_picks(self.open_days)

    @rx.var
    def chosen_days_text(self) -> str:
        return days_text(sorted(self.open_days)).capitalize() if self.open_days else ""

    @rx.var
    def common_rows(self) -> list[vm.RangeVM]:
        subject = days_text(sorted(self.open_days)) if self.open_days else "tus días"
        return vm.range_vms(self._common, uy=self.uy, subject=subject, prefix="negocio-comun")

    @rx.var
    def can_add_range(self) -> bool:
        return len(self._common) < vm.MAX_RANGES

    @rx.var
    def week_rows(self) -> list[vm.DayVM]:
        return vm.day_rows(self._week, uy=self.uy, marked=self._marked)

    @rx.var
    def preview(self) -> str:
        try:
            return vm.preview_text(vm.shifts_from_week(self._week), self.uy)
        except ValueError:  # a range still without a time
            return ""

    @rx.var
    def preview_notice(self) -> str:
        return vm.hours_length_notice(self.preview)

    @rx.var
    def day_title(self) -> str:
        return f"Horario del {day_name(self.day)}"

    @rx.var
    def day_rows_form(self) -> list[vm.RangeVM]:
        return vm.range_vms(
            self._day_ranges, uy=self.uy, subject=day_name(self.day), prefix="negocio-dia"
        )

    @rx.var
    def day_can_add_range(self) -> bool:
        return len(self._day_ranges) < vm.MAX_RANGES

    @rx.var
    def also_cards(self) -> list[vm.DayPick]:
        return vm.day_picks(self.day_also, skip=self.day)

    @rx.var
    def address_notice(self) -> str:
        return vm.address_length_notice(self.form_address)

    @rx.var
    def usable_whatsapp_address(self) -> str:
        if self._data is None or not self._data.info.address:
            return ""
        return vm.other_whatsapp_address(self.form_address, self._data.lines)

    @rx.var
    def has_address(self) -> bool:
        return bool(self._data and self._data.info.address)

    @rx.var
    def remove_address_body(self) -> str:
        if self._data and vm.whatsapp_address(self._data.lines):
            return vm.REMOVE_ADDRESS_FALLBACK
        return vm.REMOVE_ADDRESS_BODY

    @rx.var
    def website_on(self) -> bool:
        return bool(self._data and self._data.website_on)

    @rx.var
    def website(self) -> str:
        return self._data.info.website if self._data else ""

    # -- loading ---------------------------------------------------------------------------

    async def _tenant(self) -> UUID | None:
        async with self:
            auth = await self.get_state(AuthState)
            session_tenant_id = auth.session_tenant_id
        return tenant_uuid(session_tenant_id) if session_tenant_id else None

    async def _read(self) -> bool:
        """Read everything; a failure is an error on screen, never an empty business."""
        async with self:
            self.load_error = ""
            self.loading = not self.loaded
        tenant_id = await self._tenant()
        data: BusinessData | None = None
        problem = vm.NO_SESSION if tenant_id is None else ""
        if tenant_id is not None:
            try:
                data = await asyncio.to_thread(load, tenant_id)
            except Exception as exc:  # noqa: BLE001
                logger.error("business info load failed: %s", type(exc).__name__)
                problem = vm.LOAD_FAILED
        async with self:
            self.loading = False
            if data is None:
                self.loaded = False
                self._data = None
                self.load_error = problem
                return False
            before = self._data
            if before is not None and before.payments != data.payments:
                self.changed = vm.VIEW_PAYMENTS
            self._data = data
            self.loaded = True
        return True

    async def _read_outdated(self) -> None:
        """§7, on opening and after a save. A failed read shows nothing."""
        tenant_id = await self._tenant()
        hours = address = payments = contact = web = menu = vm.StaleNotice()
        published = False
        if tenant_id is not None:
            try:
                stale, published = await asyncio.to_thread(load_outdated, tenant_id)
                hours = vm.stale_notice("horario", **asdict(stale.hours))
                address = vm.stale_notice("dirección", **asdict(stale.location))
                payments = vm.stale_notice("lista de formas de pago", **asdict(stale.payment))
                contact = vm.stale_notice("contacto", **asdict(stale.contact))
                web = vm.stale_notice("página web", **asdict(stale.website))
                if stale.products.total:  # named as the image titles it
                    food = await asyncio.to_thread(sells_food_of, tenant_id)
                    shown = "menú" if food else "lista de productos"
                    menu = vm.stale_notice(shown, **asdict(stale.products))
            except Exception as exc:  # noqa: BLE001
                logger.warning("outdated pieces not read: %s", type(exc).__name__)
        async with self:
            self.hours_stale, self.address_stale, self.menu_published = hours, address, published
            self.payments_stale = payments
            self.contact_stale, self.website_stale = contact, web
            self.menu_stale = menu

    @rx.event(background=True)
    async def load_card(self) -> None:
        """«Tu marca» mounts: the card's words."""
        async with self:
            self.loaded = False
            self._data = None
        await self._read()

    @rx.event(background=True)
    async def enter_history(self, lease: dict) -> AsyncIterator[rx.event.EventSpec]:
        """The page mounted, or «atrás»/«adelante»: show what the address says."""
        href = lease.get("href", "") if isinstance(lease, dict) else ""
        params = vm.params_of(href)
        view = params.get("dato", "")
        view = view if view in vm.VIEWS else vm.VIEW_SUMMARY
        asked = params.get("paso", "")
        step = int(asked) if asked in ("1", "2", "3") else 0
        async with self:
            self.history_ack = history_ack_value(lease)
            if (document := visit_document(lease)) != self._document:
                # left by a full load (`return_script`'s replace), `leave_page` never ran;
                # «atrás» inside one load keeps a running save protected
                self._document, self.saving = document, False
            self.return_to = safe_return_path(params.get("volver", ""))
            # later entries of the visit do not repeat `ambos`: only a plain one clears it
            self.both = bool(params.get("ambos")) or (self.both and bool(self.return_to))
            current = self.view
            leaving = current != view and self._dirty()
            if leaving:
                self.leave_open = True
                keep = vm.address_for(
                    current, self.step if current == vm.VIEW_HOURS else 0, self.return_to
                )
            same_editor = current == view and view != vm.VIEW_SUMMARY and self.loaded
            if same_editor and view == vm.VIEW_HOURS:
                self.step = self._reachable(step or self.step)
                self.day_open = False
                self.hours_error = ""
        if leaving:
            yield rx.call_script(vm.push_script(keep))
            return
        if same_editor:
            if view == vm.VIEW_HOURS:
                yield settle_step("page")
        elif read := await self._read():
            async with self:
                self._show(view, step)
        else:
            async with self:
                self.view = view
        # armed first: the old posts are read after, and never delay «atrás»
        yield route_history_ready(vm.ROUTE, lease)
        if not same_editor and read:
            await self._read_outdated()

    @rx.event(background=True)
    async def retry(self) -> None:
        async with self:
            view = self.view
        if await self._read():
            async with self:
                self._show(view, 0)
            await self._read_outdated()

    @rx.event
    def leave_page(self) -> None:
        """The page unmounted: what was not saved is dropped."""
        self.view = vm.VIEW_SUMMARY
        self.changed = ""
        self.saving = self.both = False
        self.hours_stale = self.address_stale = self.payments_stale = vm.StaleNotice()
        self.contact_stale = self.website_stale = vm.StaleNotice()
        self.menu_stale = vm.StaleNotice()
        self.menu_published = False
        self.leave_open = self.day_open = False
        self.remove_open = ""
        self._touched = False
        self._address_base = (self.form_address, self.form_reference)
        self._website_base = self.form_website

    def _dirty(self) -> bool:
        if self.view == vm.VIEW_HOURS:
            return self._touched
        if self.view == vm.VIEW_ADDRESS:
            return (self.form_address, self.form_reference) != self._address_base
        if self.view == vm.VIEW_WEBSITE:
            return self.form_website != self._website_base
        return False

    def _reachable(self, step: int) -> int:
        """The step on screen for the one asked: not past what has been written."""
        if not self.open_days:
            return 1
        if step >= 3 and not self._week:
            return 2
        return max(1, min(step, vm.HOURS_STEPS))

    def _show(self, view: str, step: int) -> None:
        """Set up `view` from what was read (a fresh form)."""
        self.view = view
        self.leave_open = self.day_open = False
        self.remove_open = ""
        data = self._data
        if data is None:
            return
        if view == vm.VIEW_WEBSITE:
            if not data.website_on:
                self.view = vm.VIEW_SUMMARY
                return
            self.form_website = self._website_base = data.info.website
            self.website_error = ""
        elif view == vm.VIEW_HOURS:
            self._week = vm.week_from_shifts(data.info.shifts)
            self._entry_week = dict(self._week)
            self._before_all_day = []
            self.open_days = sorted(self._week)
            self._common = vm.common_ranges(self._week)
            self._applied = list(self._common)
            self.all_day = self._common == [vm.ALL_DAY]
            self.direct = bool(self._week)
            self.hours_error = ""
            self._marked = []
            self._touched = False
            self.step = self._reachable(step or (3 if self._week else 1))
        elif view == vm.VIEW_ADDRESS:
            saved = data.info.address
            brought = "" if saved else vm.whatsapp_address(data.lines)
            self.form_address = saved or brought
            self.form_reference = data.info.address_reference
            self._address_base = (self.form_address, self.form_reference)
            self.brought_from_whatsapp = bool(brought)
            self.address_error = ""

    # -- moving around ---------------------------------------------------------------------

    @rx.event
    def open(self, view: str) -> list[rx.event.EventSpec] | None:
        """A card's button."""
        if view not in vm.VIEWS or not self.loaded:
            return None
        if view == vm.VIEW_WEBSITE and not self.website_on:
            return None
        self.changed = ""
        self._show(view, 0)
        step = self.step if view == vm.VIEW_HOURS else 0
        specs = [rx.call_script(vm.push_script(vm.address_for(view, step, self.return_to)))]
        if view == vm.VIEW_HOURS:
            specs.append(settle_step("page"))
        return specs

    def _to_summary(self) -> rx.event.EventSpec:
        self.view = vm.VIEW_SUMMARY
        self.leave_open = self.day_open = False
        self.remove_open = ""
        self._touched = False
        self._address_base = (self.form_address, self.form_reference)
        self._website_base = self.form_website
        return rx.call_script(vm.to_summary_script(self.return_to))

    @rx.event
    def back(self) -> rx.event.EventSpec | None:
        """«‹ Datos de tu negocio»: asks before dropping what was written."""
        if self._dirty():
            self.leave_open = True
            return None
        return self._to_summary()

    @rx.event
    def back_to_post(self) -> rx.event.EventSpec:
        """«Volver a tu publicación» in the ways-to-pay editor, which saves on its own."""
        return rx.call_script(vm.return_script(self.return_to))

    @rx.event
    def set_leave_open(self, value: bool) -> None:
        self.leave_open = value

    @rx.event
    def discard(self) -> rx.event.EventSpec:
        return self._to_summary()

    @rx.event
    def save_and_leave(self) -> list[rx.event.EventSpec] | rx.event.EventSpec | None:
        self.leave_open = False
        if self.view == vm.VIEW_ADDRESS:
            return BusinessInfoState.submit_address
        if self.view == vm.VIEW_WEBSITE:
            return BusinessInfoState.submit_website
        if self.step < 3 and not self._apply_common():
            if not self.open_days:
                self.hours_error = vm.NO_DAYS
                return rx.call_script(vm.show_script(HOURS_ERROR_ID))
            problem = self.hours_error
            # the hours to fix are on step 2, never on the days'
            specs = self._goto(2) if self.step != 2 else []
            self.hours_error = problem
            missing = self._missing_id(self._common, "negocio-comun")
            return [*specs, rx.call_script(vm.show_script(HOURS_ERROR_ID, missing))]
        return BusinessInfoState.submit_hours

    def _goto(self, step: int, *, back: bool = False) -> list[rx.event.EventSpec]:
        previous = self.step
        self.step = step
        self.hours_error = ""
        url = vm.address_for(vm.VIEW_HOURS, step, self.return_to)
        script = back_url_script(url) if back and step < previous else vm.push_script(url)
        return [rx.call_script(script), settle_step("page")]

    @rx.event
    def back_step(self) -> list[rx.event.EventSpec]:
        return self._goto(max(1, self.step - 1), back=True)

    @rx.event
    def next_step(self) -> list[rx.event.EventSpec] | rx.event.EventSpec | None:
        if self.step == 1:
            return self._goto(2) if self.open_days else None
        if self.step == 2:
            if not self._apply_common():
                return self._focus_missing(self._common, "negocio-comun") or rx.call_script(
                    vm.show_script(HOURS_ERROR_ID)
                )
            return self._goto(3)
        return BusinessInfoState.submit_hours

    def _missing_id(self, ranges: list[tuple[str, str]], prefix: str) -> str:
        """The first «Abre»/«Cierra» still empty ("" = none)."""
        for index, (opens, closes) in enumerate(ranges):
            if not opens or not closes:
                return f"{prefix}-{'abre' if not opens else 'cierra'}-{index}"
        return ""

    def _focus_missing(
        self, ranges: list[tuple[str, str]], prefix: str
    ) -> rx.event.EventSpec | None:
        missing = self._missing_id(ranges, prefix)
        return rx.call_script(focus_field_script(missing)) if missing else None

    def _apply_common(self) -> bool:
        """Step 2 → the week. False (and the reason) when it cannot be one."""
        if not vm.complete(self._common):
            self.hours_error = vm.MISSING_TIME
            return False
        changed = self._common != self._applied
        week = {
            day: list(self._common) if changed or day not in self._week else self._week[day]
            for day in self.open_days
        }
        try:
            clean_shifts(vm.shifts_from_week(week))
        except BusinessInfoError as exc:
            self.hours_error = vm.hours_refusal(exc)
            self._marked = vm.refused_days(exc)
            return False
        self._week = week
        self._applied = list(self._common)
        self.hours_error = ""
        self._marked = []
        return True

    # -- step 1 and 2 ----------------------------------------------------------------------

    @rx.event
    def toggle_day(self, day: int) -> None:
        chosen = set(self.open_days) ^ {day}
        self.open_days = sorted(chosen)
        self._touched = True

    @rx.event
    def mark_all(self) -> None:
        self.open_days = list(range(1, 8))
        self._touched = True

    def _ranges(self, target: str) -> list[tuple[str, str]]:
        return list(self._day_ranges if target == "day" else self._common)

    def _set_ranges(self, target: str, ranges: list[tuple[str, str]]) -> None:
        if target == "day":
            self._day_ranges = ranges
            self.day_error = ""
        else:
            self._common = ranges
            self.hours_error = ""
            self._touched = True

    @rx.event
    def set_opens(self, target: str, index: int, value: str) -> None:
        ranges = self._ranges(target)
        if value and 0 <= index < len(ranges):
            opens, closes = ranges[index]
            ranges[index] = (value, vm.keeps_closing(opens, value, closes))
            self._set_ranges(target, ranges)

    @rx.event
    def set_closes(self, target: str, index: int, value: str) -> None:
        ranges = self._ranges(target)
        if value and 0 <= index < len(ranges) and value != ranges[index][0]:
            ranges[index] = (ranges[index][0], value)
            self._set_ranges(target, ranges)

    @rx.event
    def add_range(self, target: str) -> None:
        ranges = self._ranges(target)
        if len(ranges) < vm.MAX_RANGES:
            self._set_ranges(target, [*ranges, ("", "")])

    @rx.event
    def remove_range(self, target: str, index: int) -> None:
        ranges = self._ranges(target)
        if 0 < index < len(ranges):
            del ranges[index]
            self._set_ranges(target, ranges)

    @rx.event
    def set_all_day(self, value: bool) -> None:
        self.all_day = bool(value)
        if value:
            self._before_all_day = list(self._common)
        restored = list(self._before_all_day) or [("", "")]
        self._set_ranges("common", [vm.ALL_DAY] if value else restored)

    @rx.event
    def set_day_all_day(self, value: bool) -> None:
        self.day_all_day = bool(value)
        if value:
            self._day_before_all_day = list(self._day_ranges)
        restored = list(self._day_before_all_day) or [("", "")]
        self._set_ranges("day", [vm.ALL_DAY] if value else restored)

    # -- one day ---------------------------------------------------------------------------

    @rx.event
    def open_day(self, day: int) -> None:
        ranges = list(self._week.get(day, []))
        self.day = day
        self.day_on = bool(ranges)
        self._day_ranges = ranges or list(self._common)
        self.day_all_day = self._day_ranges == [vm.ALL_DAY]
        self.day_also = []
        self._day_before_all_day = []
        self.day_error = ""
        self.day_open = True

    @rx.event
    def set_day_open(self, value: bool) -> None:
        self.day_open = value

    @rx.event
    def set_day_on(self, value: bool) -> None:
        self.day_on = bool(value)
        self.day_error = ""

    @rx.event
    def toggle_also(self, day: int) -> None:
        self.day_also = sorted(set(self.day_also) ^ {day})

    @rx.event
    def day_done(self) -> rx.event.EventSpec | None:
        """«Listo»: the sheet's day (and the ones also marked) into the week; no save."""
        if self.day_on and not vm.complete(self._day_ranges):
            self.day_error = vm.MISSING_TIME
            return self._focus_missing(self._day_ranges, "negocio-dia")
        week = dict(self._week)
        for day in {self.day, *self.day_also}:
            if self.day_on:
                week[day] = list(self._day_ranges)
            else:
                week.pop(day, None)
        self._week = week
        self.open_days = sorted(week)
        self._touched = True
        self.hours_error = ""
        self._marked = []
        self.day_open = False
        return None

    @rx.event
    def focus_day_button(self) -> rx.event.EventSpec:
        """The sheet closed: back to the day's «Cambiar», on a phone too."""
        return rx.call_script(
            "window.requestAnimationFrame(() => document.getElementById("
            f"'negocio-dia-{int(self.day)}')?.focus({{ preventScroll: true }}));"
        )

    # -- saving ----------------------------------------------------------------------------

    async def _write(self, call, args: tuple, failed: str) -> tuple[bool, BaseException | None]:  # noqa: ANN001
        tenant_id = await self._tenant()
        if tenant_id is None:
            return False, BusinessInfoError(vm.NO_SESSION)
        try:
            await asyncio.to_thread(call, tenant_id, *args)
        except BusinessInfoError as exc:
            return False, exc
        except Exception as exc:  # noqa: BLE001 — keep everything written
            logger.error("business info save failed: %s", type(exc).__name__)
            return False, BusinessInfoError(failed)
        return True, None

    async def _go_on(
        self, kind: str, message: str, back_to: str
    ) -> AsyncIterator[rx.event.EventSpec]:
        """Saved on the way from Crear: on to the other datum it asked for, else back to
        the post, saying so when unpublished posts still show the old one."""
        async with self:
            ask_other, self.both = self.both, False
        # `saving` stays on until the screen changes: a second tap must find it busy
        if not await self._read():
            async with self:
                self.saving = False
        await self._read_outdated()
        old = {
            vm.HOURS_SAVED: vm.HOURS_SAVED_OLD,
            vm.ADDRESS_SAVED: vm.ADDRESS_SAVED_OLD,
            vm.WEBSITE_SAVED: vm.WEBSITE_SAVED_OLD,
        }
        script = None
        async with self:
            stale = {
                vm.VIEW_HOURS: self.hours_stale,
                vm.VIEW_ADDRESS: self.address_stale,
                vm.VIEW_WEBSITE: self.website_stale,
            }[kind]
            warn = bool(stale.text) and message in old
            data = self._data
            other = ""
            if ask_other and data is not None:
                if kind == vm.VIEW_HOURS and not data.info.address:
                    other = vm.VIEW_ADDRESS
                elif kind == vm.VIEW_ADDRESS and not data.info.shifts:
                    other = vm.VIEW_HOURS
            if other:
                self.saving = False
                self.changed = ""
                self._show(other, 0)
                step = self.step if other == vm.VIEW_HOURS else 0
                script = vm.push_script(vm.address_for(other, step, self.return_to))
            else:
                self.view = vm.VIEW_SUMMARY
                script = vm.return_script(back_to)
        yield rx.call_script(script)
        if other:
            yield settle_step("page")
        yield (
            # at the top: at the bottom it covers «Siguiente» on a phone
            rx.toast.warning(old[message], duration=10000, position="top-center")
            if warn
            else rx.toast.success(message)
        )

    async def _saved(
        self, kind: str, message: str, *, leave: bool = False
    ) -> AsyncIterator[rx.event.EventSpec]:
        async with self:
            back_to = self.return_to if leave and self.returns_to_post else ""
            if back_to:  # nothing left unsaved
                self._touched = False
                self._address_base = (self.form_address, self.form_reference)
                self._website_base = self.form_website
        if back_to:
            async for event in self._go_on(kind, message, back_to):
                yield event
            return
        await self._read()
        async with self:
            self.saving = False
            self.changed = kind
            script = self._to_summary()
        yield script
        yield rx.toast.success(message)
        await self._read_outdated()

    @rx.event(background=True)
    async def submit_hours(self) -> AsyncIterator[rx.event.EventSpec]:
        async with self:
            if self.saving or self.view != vm.VIEW_HOURS:
                return
            week = dict(self._week)
            if not week:
                self.step = 3
                self.hours_error = vm.ALL_CLOSED
                return
            if not all(vm.complete(r) for r in week.values()):
                self.hours_error = vm.MISSING_TIME
                return
            self.saving = True
            self.hours_error = ""
            self._marked = []
            entry = dict(self._entry_week)
        ok, refusal = await self._write(_save_week, (entry, week), vm.HOURS_SAVE_FAILED)
        if not ok:
            async with self:
                self.saving = False
                self.step = 3
                self.hours_error = vm.hours_refusal(refusal)
                self._marked = vm.refused_days(refusal)
            yield rx.call_script(vm.show_script(HOURS_ERROR_ID))
            return
        async for event in self._saved(vm.VIEW_HOURS, vm.HOURS_SAVED, leave=True):
            yield event

    @rx.event
    def set_form_address(self, value: str) -> None:
        self.form_address = value
        self.address_error = ""

    @rx.event
    def set_form_reference(self, value: str) -> None:
        self.form_reference = value
        self.address_error = ""

    @rx.event
    def use_whatsapp_address(self) -> None:
        """Fills the field; nothing is saved."""
        if self._data is not None:
            other = vm.other_whatsapp_address(self.form_address, self._data.lines)
            if other:
                self.form_address = other[: vm.MAX_ADDRESS]
                self.address_error = ""

    @rx.event(background=True)
    async def submit_address(self) -> AsyncIterator[rx.event.EventSpec]:
        async with self:
            if self.saving or self.view != vm.VIEW_ADDRESS:
                return
            address, reference = self.form_address, self.form_reference
            empty = not vm.one_line(address) and not vm.one_line(reference)
            if empty and not (self._data and self._data.info.address):
                self.address_error = vm.WRITE_ADDRESS
                yield rx.call_script(vm.show_script(ADDRESS_ERROR_ID, ADDRESS_ID))
                return
            self.saving = True
            self.address_error = ""
        ok, refusal = await self._write(save_address, (address, reference), vm.ADDRESS_SAVE_FAILED)
        if not ok:
            async with self:
                self.saving = False
                self.address_error = getattr(refusal, "message", vm.ADDRESS_SAVE_FAILED)
            field = ""
            if isinstance(refusal, ReferenceTooLong):
                field = REFERENCE_ID
            elif vm.one_line(reference) and not vm.one_line(address):
                field = ADDRESS_ID
            yield rx.call_script(vm.show_script(ADDRESS_ERROR_ID, field))
            return
        cleared = not vm.one_line(address)
        message = vm.ADDRESS_REMOVED if cleared else vm.ADDRESS_SAVED
        async for event in self._saved(vm.VIEW_ADDRESS, message, leave=True):
            yield event

    @rx.event
    def set_form_website(self, value: str) -> None:
        self.form_website = value
        self.website_error = ""

    @rx.event(background=True)
    async def submit_website(self) -> AsyncIterator[rx.event.EventSpec]:
        async with self:
            if self.saving or self.view != vm.VIEW_WEBSITE:
                return
            website = self.form_website
            self.saving = True
            self.website_error = ""
        ok, refusal = await self._write(save_website, (website,), vm.WEBSITE_SAVE_FAILED)
        if not ok:
            async with self:
                self.saving = False
                self.website_error = getattr(refusal, "message", vm.WEBSITE_SAVE_FAILED)
            yield rx.call_script(vm.show_script(WEBSITE_ERROR_ID, WEBSITE_ID))
            return
        async for event in self._saved(vm.VIEW_WEBSITE, vm.WEBSITE_SAVED, leave=True):
            yield event

    @rx.event
    def ask_remove(self, kind: str) -> None:
        self.remove_open = kind

    @rx.event
    def set_remove_open(self, value: bool) -> None:
        if not value:
            self.remove_open = ""

    @rx.event(background=True)
    async def confirm_remove(self) -> AsyncIterator[rx.event.EventSpec]:
        async with self:
            kind, self.remove_open = self.remove_open, ""
            if self.saving or kind not in (vm.VIEW_HOURS, vm.VIEW_ADDRESS, vm.VIEW_WEBSITE):
                return
            self.saving = True
        call, args, failed, unremoved, error_id, message = {
            vm.VIEW_HOURS: (
                save_hours,
                ([],),
                vm.HOURS_SAVE_FAILED,
                vm.HOURS_REMOVE_FAILED,
                HOURS_ERROR_ID,
                vm.HOURS_REMOVED,
            ),
            vm.VIEW_ADDRESS: (
                save_address,
                ("", ""),
                vm.ADDRESS_SAVE_FAILED,
                vm.ADDRESS_REMOVE_FAILED,
                ADDRESS_ERROR_ID,
                vm.ADDRESS_REMOVED,
            ),
            vm.VIEW_WEBSITE: (
                remove_website,
                (),
                vm.WEBSITE_REMOVE_FAILED,
                vm.WEBSITE_REMOVE_FAILED,
                WEBSITE_ERROR_ID,
                vm.WEBSITE_REMOVED,
            ),
        }[kind]
        ok, _ = await self._write(call, args, failed)
        if not ok:
            async with self:
                self.saving = False
                if kind == vm.VIEW_HOURS:
                    self.hours_error = unremoved
                elif kind == vm.VIEW_ADDRESS:
                    self.address_error = unremoved
                else:
                    self.website_error = unremoved
            yield rx.call_script(vm.show_script(error_id))
            return
        async for event in self._saved(kind, message):
            yield event
