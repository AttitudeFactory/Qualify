"""`/brand/negocio` — «Datos de tu negocio» (m-25017300): the summary of hours, address and
payment methods, the three steps of the hours, the address screen, and the card on «Tu
marca»."""

from __future__ import annotations

from typing import Any

import reflex as rx

from . import business_info_vm as vm
from .business_info_state import (
    ADDRESS_ERROR_ID,
    ADDRESS_ID,
    HOURS_ERROR_ID,
    REFERENCE_ID,
    WEBSITE_ERROR_ID,
    WEBSITE_ID,
    BusinessInfoState,
)
from .catalog_vm import RETURN_LABEL
from .ui import (
    app_shell,
    button_link,
    callout,
    card,
    choice_card,
    drawer,
    page_body,
    page_header,
    retry_callout,
    skeleton_rows,
    step_foot,
    step_frame,
    step_head,
    unsaved_dialog,
)
from .ui import tokens as T
from .ui.route_history import route_history
from .whatsapp_payments_state import WhatsAppPaymentsState
from .whatsapp_payments_vm import EMPTY_TEXT, EMPTY_TITLE
from .whatsapp_tab_payments import payments_tab

S = BusinessInfoState

_BIG = {"size": "3", "min_height": T.TAP}


def _muted(text: Any, **props: Any) -> rx.Component:
    return rx.text(text, size="2", color=T.TEXT_MUTED, **props)


def _live(text: rx.Var[str]) -> rx.Component:
    """A notice that appears while the owner writes: always in the DOM, so it is read."""
    return rx.box(
        rx.cond(text != "", callout(text, "warn", live=False)),
        aria_live="polite",
        width="100%",
    )


# -- the summary ---------------------------------------------------------------------------


def _head(icon: str, title: str) -> rx.Component:
    return rx.hstack(
        rx.center(
            rx.icon(icon, size=18, aria_hidden="true"),
            class_name="q-brand-glyph",
            width="2.25rem",
            height="2.25rem",
        ),
        rx.heading(title, size="3", as_="h2"),
        spacing="3",
        align="center",
    )


def _action(label: Any, view: str) -> rx.Component:
    return rx.button(
        label, variant="soft", on_click=S.open(view), type="button", width="100%", **_BIG
    )


def _summary_card(
    icon: str, title: str, view: str, body: rx.Component, button: Any
) -> rx.Component:
    return card(
        rx.vstack(
            _head(icon, title),
            rx.cond(
                S.loading,
                skeleton_rows(rows=2, height="1.25rem"),
                rx.vstack(body, _action(button, view), spacing="3", width="100%"),
            ),
            spacing="3",
            width="100%",
            align_items="stretch",
        ),
    )


def _changed(view: str) -> rx.Component:
    return rx.cond(S.changed == view, _muted(vm.AFTER_CHANGE, role="status"))


def _stale(notice: rx.Var[vm.StaleNotice]) -> rx.Component:
    """§7: unpublished posts that still show the old datum. Nothing changes by itself."""
    return rx.cond(
        notice.text != "",
        rx.vstack(
            callout(notice.text, "warn"),
            rx.flex(
                rx.foreach(
                    notice.links,
                    lambda link: button_link(link.label, href=link.href, variant="soft", **_BIG),
                ),
                spacing="2",
                wrap="wrap",
            ),
            spacing="2",
            width="100%",
            align_items="stretch",
        ),
    )


def _menu_notice() -> rx.Component:
    return rx.cond(
        (S.changed == vm.VIEW_HOURS) & S.menu_published,
        rx.vstack(
            _muted(vm.MENU_NOTICE),
            button_link(vm.SEE_MENU, href=vm.MENU_HREF, variant="ghost", **_BIG),
            spacing="1",
            align_items="start",
        ),
    )


def _hours_card() -> rx.Component:
    return _summary_card(
        "clock",
        "Horario",
        vm.VIEW_HOURS,
        rx.cond(
            S.has_hours,
            rx.text(S.hours_text, size="2"),
            _muted("Todavía no has puesto tu horario. Tus imágenes no lo muestran."),
        ),
        rx.cond(S.has_hours, "Cambiar mi horario", "Agregar mi horario"),
    )


def _address_card() -> rx.Component:
    return _summary_card(
        "map-pin",
        "Dirección",
        vm.VIEW_ADDRESS,
        rx.cond(
            S.has_address,
            rx.vstack(
                rx.text(S.address, size="2", overflow_wrap="anywhere"),
                rx.cond(
                    S.reference != "",
                    _muted(S.reference, overflow_wrap="anywhere"),
                ),
                rx.cond(
                    S.difference_note != "",
                    rx.vstack(
                        callout(S.difference_note, "info", overflow_wrap="anywhere"),
                        button_link(
                            vm.SEE_PROFILE,
                            href=vm.PROFILE_HREF,
                            variant="ghost",
                            **_BIG,
                        ),
                        spacing="2",
                        width="100%",
                    ),
                ),
                spacing="2",
                width="100%",
            ),
            rx.cond(
                S.whatsapp_address != "",
                rx.vstack(
                    rx.text(S.whatsapp_address, size="2", overflow_wrap="anywhere"),
                    _muted(vm.FROM_WHATSAPP),
                    spacing="1",
                    width="100%",
                ),
                _muted("Todavía no has puesto tu dirección. Tus imágenes no la muestran."),
            ),
        ),
        rx.cond(
            S.has_address,
            "Cambiar mi dirección",
            rx.cond(S.whatsapp_address != "", "Revisar mi dirección", "Agregar mi dirección"),
        ),
    )


def _payments_card() -> rx.Component:
    return _summary_card(
        "wallet",
        vm.PAYMENTS_TITLE,
        vm.VIEW_PAYMENTS,
        rx.cond(
            S.payments_offered,
            rx.text(S.payments_text, size="2", overflow_wrap="anywhere"),
            _muted(S.payments_text),
        ),
        rx.cond(S.has_payments, "Cambiar formas de pago", "Agregar forma de pago"),
    )


def _website_card() -> rx.Component:
    return _summary_card(
        "globe",
        vm.WEBSITE_CARD_TITLE,
        vm.VIEW_WEBSITE,
        rx.cond(
            S.website != "",
            rx.text(S.website, size="2", overflow_wrap="anywhere"),
            _muted(vm.NO_WEBSITE),
        ),
        rx.cond(S.website != "", vm.CHANGE_WEBSITE, vm.ADD_WEBSITE),
    )


def _back_link(label: Any, **props: Any) -> rx.Component:
    """«‹ …» as one 44 px control."""
    return rx.button(
        rx.icon("chevron-left", size=T.ICON_SM),
        label,
        variant="ghost",
        type="button",
        min_height=T.TAP,
        **T.tone_scheme("neutral"),
        **props,
    )


def _to_origin() -> rx.Component:
    return rx.link(
        rx.hstack(
            rx.icon("chevron-left", size=T.ICON_SM),
            rx.text(S.back_label, size="2"),
            spacing="1",
            align="center",
        ),
        href=S.back_href,
        underline="none",
        color=T.TEXT_MUTED,
        display="inline-flex",
        align_items="center",
        min_height=T.TAP,
    )


def _summary() -> rx.Component:
    return rx.fragment(
        page_header(vm.TITLE, vm.SUBTITLE, kicker=_to_origin()),
        page_body(
            rx.cond(
                S.load_error != "",
                retry_callout(S.load_error, S.retry, session_lost=S.session_lost),
                rx.vstack(
                    _hours_card(),
                    _stale(S.hours_stale),
                    _changed(vm.VIEW_HOURS),
                    _menu_notice(),
                    _address_card(),
                    _stale(S.address_stale),
                    _changed(vm.VIEW_ADDRESS),
                    _payments_card(),
                    _stale(S.payments_stale),
                    _stale(S.contact_stale),
                    _stale(S.menu_stale),
                    _changed(vm.VIEW_PAYMENTS),
                    rx.cond(S.website_on, _website_card()),
                    _stale(S.website_stale),
                    _changed(vm.VIEW_WEBSITE),
                    spacing="3",
                    width="100%",
                    max_width="34rem",
                ),
            ),
        ),
    )


# -- the hours -----------------------------------------------------------------------------


def _day_card(day: rx.Var[vm.DayPick], on_select: Any) -> rx.Component:
    return choice_card(
        rx.hstack(
            rx.text(day.short, size="2", weight="medium"),
            rx.cond(day.on, rx.icon("check", size=14, aria_hidden="true")),
            justify="center",
            align="center",
            spacing="1",
        ),
        selected=day.on,
        on_select=on_select,
        role="checkbox",
        padding="0.5rem 0.25rem",
        min_height="48px",
        aria_label=day.name,
    )


def _day_grid(days: rx.Var, event: Any, label: str | rx.Var) -> rx.Component:
    return rx.grid(
        rx.foreach(days, lambda day: _day_card(day, event(day.weekday))),
        columns="4",
        spacing="2",
        width="100%",
        role="group",
        aria_label=label,
    )


def _step_days() -> rx.Component:
    return rx.vstack(
        _day_grid(S.day_cards, S.toggle_day, vm.DAYS_GROUP),
        rx.button(vm.ALL_DAYS, variant="soft", on_click=S.mark_all, type="button", **_BIG),
        _muted(vm.DAYS_HELP),
        spacing="3",
        width="100%",
        align_items="start",
    )


def _item(choice: rx.Var[vm.Choice]) -> rx.Component:
    return rx.select.item(choice.label, value=choice.value)


def _select(
    label: str,
    value: rx.Var[str],
    name: rx.Var[str],
    element_id: rx.Var[str],
    on_change: Any,
    *groups: rx.Component,
) -> rx.Component:
    return rx.vstack(
        rx.text(label, size="2", weight="medium", aria_hidden="true"),
        rx.select.root(
            rx.select.trigger(
                aria_label=name,
                id=element_id,
                placeholder="Elige",
                min_height=T.TAP,
                width="100%",
            ),
            rx.select.content(*groups),
            value=value,
            on_change=on_change,
            size="3",
        ),
        spacing="1",
        flex="1",
        min_width="0",
        align_items="stretch",
    )


def _range(row: rx.Var[vm.RangeVM], target: str) -> rx.Component:
    return rx.vstack(
        rx.cond(
            row.title != "",
            rx.hstack(
                rx.text(row.title, size="2", weight="bold"),
                rx.cond(
                    row.removable,
                    rx.button(
                        "Quitar",
                        variant="ghost",
                        color_scheme="gray",
                        type="button",
                        min_height=T.TAP,
                        on_click=S.remove_range(target, row.index),
                    ),
                ),
                justify="between",
                align="center",
                width="100%",
            ),
        ),
        rx.hstack(
            _select(
                "Abre",
                row.opens,
                row.opens_name,
                row.opens_id,
                S.set_opens(target, row.index),
                rx.select.group(rx.foreach(row.opens_choices, _item)),
            ),
            _select(
                "Cierra",
                row.closes,
                row.closes_name,
                row.closes_id,
                S.set_closes(target, row.index),
                rx.select.group(rx.foreach(row.closes_same_day, _item)),
                rx.select.group(
                    rx.select.label("Al día siguiente"),
                    rx.foreach(row.closes_next_day, _item),
                ),
            ),
            spacing="3",
            width="100%",
        ),
        rx.box(
            rx.cond(row.notice != "", _muted(row.notice)),
            aria_live="polite",
        ),
        spacing="2",
        width="100%",
    )


def _times(
    target: str, rows: rx.Var, all_day: rx.Var[bool], on_all_day: Any, can_add: rx.Var[bool]
) -> rx.Component:
    """The «Abre / Cierra» controls of step 2 and of one day's sheet."""
    return rx.vstack(
        rx.cond(
            ~all_day,
            rx.vstack(
                rx.foreach(rows, lambda row: _range(row, target)),
                spacing="3",
                width="100%",
            ),
        ),
        rx.el.label(
            rx.hstack(
                rx.checkbox(checked=all_day, on_change=on_all_day, size="3"),
                rx.text(vm.ALL_DAY_LABEL, size="3"),
                align="center",
                spacing="2",
                min_height=T.TAP,
            ),
            display="block",
            width="100%",
            cursor="pointer",
        ),
        rx.cond(
            ~all_day,
            rx.cond(
                can_add,
                rx.vstack(
                    _muted(vm.SPLIT_QUESTION),
                    rx.button(
                        rx.icon("plus", size=T.ICON_SM),
                        vm.ADD_RANGE,
                        variant="soft",
                        type="button",
                        on_click=S.add_range(target),
                        **_BIG,
                    ),
                    spacing="2",
                    align_items="start",
                ),
                _muted(vm.RANGES_FULL),
            ),
        ),
        spacing="3",
        width="100%",
        align_items="stretch",
    )


def _step_times() -> rx.Component:
    return rx.vstack(
        rx.text(S.chosen_days_text, size="3", weight="medium"),
        _times("common", S.common_rows, S.all_day, S.set_all_day, S.can_add_range),
        _muted(vm.DIFFERENT_DAY),
        spacing="3",
        width="100%",
        align_items="stretch",
    )


def _week_row(row: rx.Var[vm.DayVM]) -> rx.Component:
    return rx.hstack(
        rx.vstack(
            rx.text(row.name, size="2", weight="bold"),
            rx.text(row.text, size="2", color=T.TEXT_MUTED),
            rx.cond(
                row.marked,
                rx.text("Revisa este día", size="1", weight="medium", color_scheme="red"),
            ),
            spacing="0",
            min_width="0",
            flex="1",
        ),
        rx.button(
            "Cambiar",
            variant="soft",
            type="button",
            id=row.button_id,
            aria_label=row.button_name,
            on_click=S.open_day(row.weekday),
            flex_shrink="0",
            **_BIG,
        ),
        align="center",
        width="100%",
        spacing="3",
    )


def _step_review() -> rx.Component:
    return rx.vstack(
        card(
            rx.vstack(rx.foreach(S.week_rows, _week_row), spacing="3", width="100%"),
            padding="1rem",
        ),
        rx.cond(
            S.preview != "",
            rx.vstack(
                rx.text(vm.PREVIEW_LABEL, size="2", weight="medium"),
                card(
                    rx.text(S.preview, size="3", weight="medium", overflow_wrap="anywhere"),
                    padding="1rem",
                ),
                _live(S.preview_notice),
                spacing="2",
                width="100%",
            ),
        ),
        rx.cond(
            S.has_hours,
            rx.button(
                vm.REMOVE_HOURS,
                variant="ghost",
                color_scheme="red",
                type="button",
                on_click=S.ask_remove(vm.VIEW_HOURS),
                **_BIG,
            ),
        ),
        spacing="3",
        width="100%",
        max_width="34rem",
        align_items="start",
    )


def _also_label() -> rx.Var:
    """A closed day copies «closed», and says so."""
    return rx.cond(S.day_on, vm.ALSO_USE, vm.ALSO_CLOSE)


def _day_sheet() -> rx.Component:
    return drawer(
        rx.vstack(
            rx.el.label(
                rx.hstack(
                    rx.switch(checked=S.day_on, on_change=S.set_day_on, size="3"),
                    rx.text(vm.OPEN_THIS_DAY, size="3"),
                    align="center",
                    spacing="3",
                    min_height=T.TAP,
                ),
                display="block",
                cursor="pointer",
            ),
            rx.cond(
                S.day_on,
                _times(
                    "day",
                    S.day_rows_form,
                    S.day_all_day,
                    S.set_day_all_day,
                    S.day_can_add_range,
                ),
            ),
            rx.text(_also_label(), size="2", weight="medium"),
            _day_grid(S.also_cards, S.toggle_also, _also_label()),
            rx.cond(S.day_error != "", callout(S.day_error, "error")),
            spacing="3",
            width="100%",
            align_items="stretch",
        ),
        open=S.day_open,
        on_open_change=S.set_day_open,
        title=S.day_title,
        footer=rx.button(vm.DONE, on_click=S.day_done, type="button", width="100%", **_BIG),
        side="bottom",
        on_close_auto_focus=S.focus_day_button,
    )


def _hours() -> rx.Component:
    return rx.fragment(
        step_frame(
            rx.cond(
                S.hours_error != "",
                rx.box(
                    callout(S.hours_error, "error"),
                    id=HOURS_ERROR_ID,
                    tab_index=-1,
                    width="100%",
                    max_width="34rem",
                ),
            ),
            rx.box(
                rx.match(
                    S.step,
                    (1, _step_days()),
                    (2, _step_times()),
                    _step_review(),
                ),
                width="100%",
                max_width="34rem",
            ),
            head=step_head(
                S.step_title,
                step=S.step,
                total=vm.HOURS_STEPS,
                back_label=vm.TITLE,
                on_exit=S.back,
                show_progress=~S.direct,
            ),
            foot=step_foot(
                rx.cond(
                    S.step == vm.HOURS_STEPS,
                    rx.cond(S.returns_to_post, vm.SAVE_AND_RETURN, vm.SAVE_HOURS),
                    "Siguiente",
                ),
                step=S.step,
                on_primary=S.next_step,
                on_back=S.back_step,
                # Radix: an explicit `disabled` wins over `loading`, so saving disables too
                primary_disabled=S.saving | ((S.step == 1) & (S.open_days.length() == 0)),
                primary_loading=S.saving,
                reason=rx.cond((S.step == 1) & (S.open_days.length() == 0), vm.NO_DAYS, ""),
            ),
            step=S.step,
        ),
        _day_sheet(),
    )


# -- the address ---------------------------------------------------------------------------


def _field(
    label: str,
    element_id: str,
    value: rx.Var[str],
    on_change: Any,
    placeholder: str,
    limit: int,
    help_text: str,
) -> rx.Component:
    return rx.vstack(
        rx.el.label(label, html_for=element_id, font_weight="500"),
        rx.input(
            id=element_id,
            value=value,
            on_change=on_change,
            placeholder=placeholder,
            max_length=limit,
            size="3",
            min_height=T.TAP,
            width="100%",
        ),
        _muted(help_text),
        spacing="1",
        width="100%",
        align_items="stretch",
    )


def _address() -> rx.Component:
    return rx.fragment(
        page_header(vm.ADDRESS_TITLE, kicker=_back_link(vm.TITLE, on_click=S.back)),
        page_body(
            rx.vstack(
                rx.cond(S.brought_from_whatsapp, callout(vm.BROUGHT_FROM_WHATSAPP, "info")),
                _field(
                    vm.ADDRESS_LABEL,
                    ADDRESS_ID,
                    S.form_address,
                    S.set_form_address,
                    vm.ADDRESS_PLACEHOLDER,
                    vm.MAX_ADDRESS,
                    vm.ADDRESS_HELP,
                ),
                _live(S.address_notice),
                rx.cond(
                    S.usable_whatsapp_address != "",
                    rx.button(
                        vm.USE_WHATSAPP,
                        variant="soft",
                        type="button",
                        on_click=S.use_whatsapp_address,
                        **_BIG,
                    ),
                ),
                _field(
                    vm.REFERENCE_LABEL,
                    REFERENCE_ID,
                    S.form_reference,
                    S.set_form_reference,
                    vm.REFERENCE_PLACEHOLDER,
                    vm.MAX_REFERENCE,
                    vm.REFERENCE_HELP,
                ),
                rx.cond(
                    S.address_error != "",
                    rx.box(
                        callout(S.address_error, "error"),
                        id=ADDRESS_ERROR_ID,
                        tab_index=-1,
                        width="100%",
                    ),
                ),
                rx.button(
                    rx.cond(S.returns_to_post, vm.SAVE_AND_RETURN, vm.SAVE_ADDRESS),
                    on_click=S.submit_address,
                    loading=S.saving,
                    type="button",
                    width="100%",
                    **_BIG,
                ),
                rx.cond(
                    S.has_address,
                    rx.button(
                        vm.REMOVE_ADDRESS,
                        variant="ghost",
                        color_scheme="red",
                        type="button",
                        on_click=S.ask_remove(vm.VIEW_ADDRESS),
                        **_BIG,
                    ),
                ),
                spacing="3",
                width="100%",
                max_width="34rem",
                align_items="stretch",
            ),
        ),
    )


# -- the website ---------------------------------------------------------------------------


def _website() -> rx.Component:
    return rx.fragment(
        page_header(vm.WEBSITE_TITLE, kicker=_back_link(vm.TITLE, on_click=S.back)),
        page_body(
            rx.vstack(
                rx.vstack(
                    rx.el.label(vm.WEBSITE_LABEL, html_for=WEBSITE_ID, font_weight="500"),
                    rx.input(
                        id=WEBSITE_ID,
                        value=S.form_website,
                        on_change=S.set_form_website,
                        placeholder=vm.WEBSITE_PLACEHOLDER,
                        max_length=vm.MAX_WEBSITE_INPUT,
                        type="text",
                        input_mode="url",
                        custom_attrs={
                            "autoCapitalize": "none",
                            "autoCorrect": "off",
                            "spellCheck": "false",
                        },
                        size="3",
                        min_height=T.TAP,
                        width="100%",
                    ),
                    _muted(vm.WEBSITE_HELP),
                    spacing="1",
                    width="100%",
                    align_items="stretch",
                ),
                rx.cond(
                    S.website_error != "",
                    rx.box(
                        callout(S.website_error, "error"),
                        id=WEBSITE_ERROR_ID,
                        tab_index=-1,
                        width="100%",
                    ),
                ),
                rx.button(
                    rx.cond(S.returns_to_post, vm.SAVE_AND_RETURN, vm.SAVE_WEBSITE),
                    on_click=S.submit_website,
                    loading=S.saving,
                    type="button",
                    width="100%",
                    **_BIG,
                ),
                rx.cond(
                    S.website != "",
                    rx.button(
                        vm.REMOVE_WEBSITE,
                        variant="ghost",
                        color_scheme="red",
                        type="button",
                        on_click=S.ask_remove(vm.VIEW_WEBSITE),
                        **_BIG,
                    ),
                ),
                spacing="3",
                width="100%",
                max_width="34rem",
                align_items="stretch",
            ),
        ),
    )


# -- payments and dialogs ------------------------------------------------------------------


def _payments() -> rx.Component:
    return rx.fragment(
        page_header(vm.PAYMENTS_TITLE, kicker=_back_link(vm.TITLE, on_click=S.back)),
        page_body(
            rx.box(
                payments_tab(
                    heading=False,
                    scope="negocio",
                    empty_title=rx.cond(S.has_whatsapp, EMPTY_TITLE, vm.NO_NUMBER_EMPTY_TITLE),
                    empty_text=rx.cond(S.has_whatsapp, EMPTY_TEXT, vm.NO_NUMBER_EMPTY_TEXT),
                    buttons_hint=S.has_whatsapp,
                ),
                rx.cond(
                    # the list on screen: the editor saves on its own, without re-reading this page
                    S.returns_to_post & (WhatsAppPaymentsState.rows.length() > 0),
                    rx.button(
                        RETURN_LABEL,
                        on_click=S.back_to_post,
                        type="button",
                        width="100%",
                        margin_top="0.75rem",
                        **_BIG,
                    ),
                ),
                width="100%",
                max_width="34rem",
            ),
        ),
    )


def _remove_dialog(kind: str, title: str, body: Any, confirm: str) -> rx.Component:
    return rx.alert_dialog.root(
        rx.alert_dialog.content(
            rx.alert_dialog.title(title),
            rx.alert_dialog.description(body, size="2"),
            rx.flex(
                rx.alert_dialog.cancel(
                    rx.button(vm.KEEP, variant="soft", color_scheme="gray", type="button", **_BIG),
                ),
                rx.button(
                    confirm,
                    color_scheme="red",
                    type="button",
                    on_click=S.confirm_remove,
                    **_BIG,
                ),
                spacing="3",
                wrap="wrap",
                justify="end",
                margin_top="1rem",
            ),
        ),
        open=S.remove_open == kind,
        on_open_change=S.set_remove_open,
    )


def business_info_index() -> rx.Component:
    failed = (S.load_error != "") & (S.view != vm.VIEW_SUMMARY)
    return app_shell(
        route_history(S.enter_history, ack=S.history_ack, on_leave=S.leave_page),
        rx.cond(
            failed,
            rx.fragment(
                page_header(vm.TITLE, kicker=_to_origin()),
                page_body(retry_callout(S.load_error, S.retry, session_lost=S.session_lost)),
            ),
            rx.match(
                S.view,
                (vm.VIEW_HOURS, _hours()),
                (vm.VIEW_ADDRESS, _address()),
                (vm.VIEW_PAYMENTS, _payments()),
                (vm.VIEW_WEBSITE, _website()),
                _summary(),
            ),
        ),
        unsaved_dialog(
            "¿Salir sin guardar?",
            rx.match(
                S.view,
                (vm.VIEW_HOURS, vm.DISCARD_HOURS),
                (vm.VIEW_WEBSITE, vm.DISCARD_WEBSITE),
                vm.DISCARD_ADDRESS,
            ),
            stay="Seguir editando",
            discard="Descartar cambios",
            save="Guardar y salir",
            open=S.leave_open,
            on_open_change=S.set_leave_open,
            on_discard=S.discard,
            on_save=S.save_and_leave,
        ),
        _remove_dialog(
            vm.VIEW_HOURS,
            vm.REMOVE_HOURS_TITLE,
            vm.REMOVE_HOURS_BODY,
            vm.REMOVE_HOURS_CONFIRM,
        ),
        _remove_dialog(
            vm.VIEW_ADDRESS,
            vm.REMOVE_ADDRESS_TITLE,
            S.remove_address_body,
            vm.REMOVE_ADDRESS_CONFIRM,
        ),
        _remove_dialog(
            vm.VIEW_WEBSITE,
            vm.REMOVE_WEBSITE_TITLE,
            vm.REMOVE_WEBSITE_BODY,
            vm.REMOVE_WEBSITE_CONFIRM,
        ),
    )


# -- the card on «Tu marca» ----------------------------------------------------------------


def business_info_card() -> rx.Component:
    """After «Tu rubro y tus etiquetas», with the look of a kit section; it is not one of
    them (saving the kit must not touch this data)."""
    filled = S.has_hours | S.has_address
    return card(
        rx.vstack(
            rx.hstack(
                rx.center(
                    rx.icon("store", size=18, aria_hidden="true"),
                    class_name="q-brand-glyph",
                    width="2.25rem",
                    height="2.25rem",
                ),
                rx.text(vm.TITLE, size="3", weight="bold"),
                spacing="3",
                align="center",
            ),
            rx.cond(
                S.load_error != "",
                retry_callout(S.load_error, S.load_card, session_lost=S.session_lost),
                rx.cond(
                    S.loaded,
                    rx.vstack(
                        rx.cond(
                            filled,
                            rx.vstack(
                                rx.cond(S.has_hours, _muted(S.hours_text)),
                                rx.cond(
                                    S.has_address,
                                    _muted(S.address, overflow_wrap="anywhere"),
                                ),
                                spacing="1",
                                width="100%",
                            ),
                            _muted(
                                "Escribe tu horario y tu dirección una vez, y tus imágenes "
                                "los muestran bien."
                            ),
                        ),
                        button_link(
                            rx.cond(filled, "Cambiar", "Agregar"),
                            href=vm.ROUTE,
                            variant="soft",
                            **_BIG,
                        ),
                        spacing="3",
                        width="100%",
                        align_items="start",
                    ),
                    skeleton_rows(rows=2, height="1.25rem"),
                ),
            ),
            spacing="3",
            width="100%",
            align_items="stretch",
        ),
        id="seccion-negocio",
    )
