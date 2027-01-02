"""«Usar mi formulario de pedido» (m-25362551): the offer in «Tu menú de bienvenida» and its
dialog, one decision per step. The words are in `whatsapp_menu_upgrade_vm.py`."""

from __future__ import annotations

from typing import Any

import reflex as rx

from . import whatsapp_menu_upgrade_vm as vm
from .ui import callout, choice_card, choice_card_check, choice_group, tone_badge
from .ui import tokens as T
from .ui.steps import (
    step_foot,
    step_progress,
)
from .whatsapp_form_state import WhatsAppFormState
from .whatsapp_form_vm import OPEN_EDITOR
from .whatsapp_menu_draft_vm import NOTE_MANUAL
from .whatsapp_menu_route import (
    CONNECT_NEEDS_OTHER,
    CONNECT_NEEDS_STEP,
    CONNECT_NEEDS_STEP_ALONE,
)
from .whatsapp_menu_state import WhatsAppMenuState as S
from .whatsapp_menu_upgrade_state import HEADING_ID
from .whatsapp_menu_vm import CANCEL_BUTTON, SAVE_ONLY_BUTTON

_COLUMN = {"spacing": "3", "width": "100%", "align_items": "start"}
_COUNT_ID = "whatsapp-menu-upgrade-count"
_FOLLOW_ID = "whatsapp-menu-upgrade-follow"


def _button(label: str, on_click: Any, **props: Any) -> rx.Component:
    # `height="auto"`: a long label wraps on a narrow column and the button grows with it.
    look = {"size": "3", "min_height": T.TAP, "height": "auto", "padding_y": "0.5rem"}
    return rx.button(label, on_click=on_click, type="button", **{**look, **props})


def _save_first() -> rx.Var[bool]:
    return S.dirty & ~S.saves_alone


def _connect_action() -> rx.Component:
    """«Usar mi formulario de pedido», or saving first when the editor does not save by itself:
    never saved for the owner."""
    return rx.cond(
        _save_first(),
        rx.cond(
            S.save_note == NOTE_MANUAL,  # `save_line` shows «Guardar ahora»
            rx.fragment(),
            _button(
                vm.OFFER_SAVE,
                S.save_current_version,
                variant="soft",
                disabled=~S.can_save | S.publishing,
                loading=S.saving,
            ),
        ),
        _button(
            vm.OFFER_BUTTON,
            S.open_upgrade,
            variant="soft",
            disabled=S.saving
            | S.publishing
            | S.opening
            | S.pausing
            | (S.card_busy != "")
            | (S.suggest_busy != ""),
        ),
    )


def loose_form_action(step_has_issue: rx.Var[bool]) -> rx.Component:
    """On a form step nobody reaches, when the form is published (m-25434825)."""
    return rx.cond(
        S.error_count > 0,
        rx.vstack(
            _button(vm.OFFER_BUTTON, S.open_upgrade, variant="soft", disabled=True),
            rx.text(
                rx.cond(
                    step_has_issue,
                    rx.cond(S.saves_alone, CONNECT_NEEDS_STEP_ALONE, CONNECT_NEEDS_STEP),
                    CONNECT_NEEDS_OTHER,
                ),
                size="1",
                color=T.TEXT_MUTED,
            ),
            spacing="1",
            align_items="start",
        ),
        rx.vstack(
            rx.cond(_save_first(), rx.text(vm.OFFER_UNSAVED, size="1", color=T.TEXT_MUTED)),
            _connect_action(),
            spacing="1",
            align_items="start",
        ),
    )


def order_form_offer() -> rx.Component:
    """Nothing unless this menu can start using the form, or the way to make
    one. With unsaved changes, the way to save them: they are never saved for the owner nor
    lost."""
    return rx.cond(
        S.offers_order_form & ~S.step_connects_form,
        rx.vstack(
            rx.text(vm.OFFER_TITLE, size="2", weight="medium"),
            rx.text(
                rx.cond(
                    _save_first(),
                    vm.OFFER_UNSAVED,
                    rx.cond(S.saves_alone, vm.OFFER_TEXT_ALONE, vm.OFFER_TEXT),
                ),
                size="2",
                color=T.TEXT_MUTED,
            ),
            _connect_action(),
            spacing="2",
            width="100%",
            align_items="start",
        ),
        rx.cond(
            S.has_menu & S.takes_order_form & ~S.order_form_ready & ~S.step_connects_form,
            _button(OPEN_EDITOR, WhatsAppFormState.open_editor, variant="soft"),
            rx.fragment(),
        ),
    )


def _choice(
    title: rx.Var | str, detail: rx.Var | str, *extra: rx.Component, selected: rx.Var, **props: Any
) -> rx.Component:
    return choice_card(
        rx.hstack(
            rx.vstack(
                rx.flex(
                    rx.text(title, size="3", weight="medium", overflow_wrap="anywhere"),
                    *extra,
                    gap="0.5rem",
                    wrap="wrap",
                    align="center",
                ),
                rx.text(detail, size="2", color=T.TEXT_MUTED, overflow_wrap="anywhere"),
                spacing="1",
                align_items="start",
                min_width="0",
                flex="1",
            ),
            rx.cond(selected, choice_card_check(), rx.fragment()),
            width="100%",
            align="center",
        ),
        selected=selected,
        width="100%",
        min_height=T.TAP,
        padding="0.75rem 1rem",
        **props,
    )


def _door(door: rx.Var[vm.DoorVM]) -> rx.Component:
    return _choice(
        door.title,
        door.detail,
        selected=S.upgrade_picked.contains(door.index) | door.follows,
        role="checkbox",
        soft_off=door.follows,
        aria_describedby=rx.cond(door.follows, _FOLLOW_ID, ""),
        on_select=S.toggle_upgrade_door(door.index),
    )


def _doors() -> rx.Component:
    return rx.vstack(
        rx.box(
            rx.vstack(rx.foreach(S.upgrade_doors, _door), spacing="2", width="100%"),
            role="group",
            aria_label=vm.TITLES[vm.STEP_DOORS],
            width="100%",
        ),
        rx.cond(
            S.upgrade_has_follower,
            rx.text(vm.DOORS_FOLLOW, size="2", id=_FOLLOW_ID),
            rx.fragment(),
        ),
        **_COLUMN,
    )


def _mode(mode: str, title: str, text: str, recommended: rx.Var[bool]) -> rx.Component:
    return _choice(
        title,
        text,
        rx.cond(recommended, tone_badge(vm.RECOMMENDED, "ok"), rx.fragment()),
        selected=S.upgrade_mode == mode,
        on_select=S.set_upgrade_mode(mode),
        tab_index=rx.cond(S.upgrade_mode == mode, 0, -1),
    )


def _modes() -> rx.Component:
    return rx.vstack(
        choice_group(
            _mode(vm.MODE_BOTH, vm.MODE_BOTH_TITLE, vm.MODE_BOTH_TEXT, ~S.order_form_live),
            _mode(vm.MODE_REPLACE, vm.MODE_REPLACE_TITLE, vm.MODE_REPLACE_TEXT, S.order_form_live),
            aria_label=vm.TITLES[vm.STEP_MODE],
        ),
        rx.text(
            rx.cond(S.order_form_live, vm.WHY_REPLACE, vm.WHY_BOTH), size="2", color=T.TEXT_MUTED
        ),
        **_COLUMN,
    )


def _line(when: str, what: rx.Var[str], **props: Any) -> rx.Component:
    return rx.text(rx.text.strong(f"{when}: "), what, size="2", overflow_wrap="anywhere", **props)


def _change(row: rx.Var[vm.ChangeVM]) -> rx.Component:
    return rx.el.li(
        rx.text(row.title, size="2", weight="medium", overflow_wrap="anywhere"),
        _line(vm.BEFORE, row.before, color=T.TEXT_MUTED),
        _line(vm.AFTER, row.after),
        padding_y="0.625rem",
        border_bottom=T.BORDER,
    )


def _review() -> rx.Component:
    return rx.vstack(
        rx.el.ul(
            rx.foreach(S.upgrade_rows, _change),
            list_style="none",
            padding="0",
            margin="0",
            width="100%",
        ),
        rx.cond(
            S.upgrade_label_text != "",
            rx.el.label(
                rx.checkbox(
                    checked=S.upgrade_rename,
                    on_change=S.set_upgrade_rename,
                    disabled=S.saving,
                    size="3",
                ),
                rx.text(S.upgrade_label_text, as_="span", size="2", overflow_wrap="anywhere"),
                display="flex",
                align_items="center",
                gap="0.75rem",
                min_height=T.TAP,
                cursor="pointer",
            ),
            rx.fragment(),
        ),
        **_COLUMN,
    )


def _foot() -> rx.Component:
    unpicked = (S.upgrade_step == vm.STEP_DOORS) & (S.upgrade_picked.length() == 0)

    def foot(label: str | rx.Var, on_primary: Any, **props: Any) -> rx.Component:
        return step_foot(
            label,
            step=S.upgrade_number,
            on_primary=on_primary,
            on_back=S.upgrade_back,
            back_label=vm.BACK_BUTTON,
            back_disabled=S.saving,
            secondary=(CANCEL_BUTTON, S.set_upgrade_open(False)),
            in_drawer=True,
            **props,
        )

    save = rx.cond(S.saves_alone, vm.DO_IT, SAVE_ONLY_BUTTON)
    return rx.match(
        S.upgrade_step,
        (vm.STEP_NO_DOORS, foot(vm.ADD_ANSWER, S.upgrade_add_answer)),
        (vm.STEP_REVIEW, foot(save, S.save_upgrade, primary_loading=S.saving)),
        foot(
            vm.NEXT_BUTTON,
            S.upgrade_next,
            primary_disabled=unpicked,
            reason=rx.cond(unpicked, vm.DOORS_PICK_ONE, ""),
        ),
    )


def order_form_dialog() -> rx.Component:
    def words(by_step: dict[str, Any]) -> rx.Var:
        return rx.match(S.upgrade_step, *by_step.items(), "")

    doors_help = rx.cond(
        S.upgrade_steps.contains(vm.STEP_MODE), vm.HELP[vm.STEP_DOORS], vm.HELP_DOORS_NO_LIST
    )
    no_doors = rx.cond(S.saves_alone, vm.NO_DOORS_ALONE, vm.HELP[vm.STEP_NO_DOORS])
    return rx.dialog.root(
        rx.dialog.content(
            rx.vstack(
                rx.cond(
                    S.upgrade_steps.length() > 1,
                    step_progress(S.upgrade_number, S.upgrade_steps.length(), count_id=_COUNT_ID),
                    rx.fragment(),
                ),
                rx.dialog.title(
                    words(vm.TITLES),
                    margin="0",
                    id=HEADING_ID,
                    # the title takes the focus on each step; as kwargs these become CSS
                    custom_attrs={"size": "4", "tabIndex": -1, "aria-describedby": _COUNT_ID},
                ),
                rx.dialog.description(
                    words({**vm.HELP, vm.STEP_DOORS: doors_help, vm.STEP_NO_DOORS: no_doors}),
                    size="2",
                    color=T.TEXT_MUTED,
                ),
                rx.match(
                    S.upgrade_step,
                    (vm.STEP_DOORS, _doors()),
                    (vm.STEP_MODE, _modes()),
                    (vm.STEP_REVIEW, _review()),
                    rx.fragment(),
                ),
                rx.cond(S.upgrade_error != "", callout(S.upgrade_error, "error"), rx.fragment()),
                _foot(),
                **_COLUMN,
            ),
            max_width="34rem",
            # our id replaces the one Radix gives the title, so the name is wired here
            custom_attrs={"aria-labelledby": HEADING_ID},
        ),
        open=S.upgrade_step != "",
        on_open_change=S.set_upgrade_open,
    )
