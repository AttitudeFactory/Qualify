"""The owner's order-form editor (m-25379649): a drawer over the menu, one decision per
view — the steps, one step, what to ask, one question, try it, publish it. The words are in
`whatsapp_form_vm.py`."""

from __future__ import annotations

from typing import Any

import reflex as rx

from . import whatsapp_form_vm as vm
from .ui import (
    callout,
    drawer,
    form_field,
    retry_callout,
    signal_pill,
    skeleton_rows,
    unsaved_dialog,
)
from .ui import tokens as T
from .ui.flow_history import flow_sync
from .ui.steps import step_foot
from .whatsapp_form_state import TITLE_ID, WhatsAppFormState
from .whatsapp_marketing_ui import confirm_action, order_form_help
from .whatsapp_state import WhatsAppState

F = WhatsAppFormState

#: Visually hidden, still read (as `clip_wait_ui`).
_SR_ONLY = {
    "position": "absolute",
    "width": "1px",
    "height": "1px",
    "overflow": "hidden",
    "clip_path": "inset(50%)",
    "white_space": "nowrap",
}
_COLUMN = {"spacing": "3", "width": "100%", "align_items": "start"}


def _button(label: str, on_click: Any, *, icon: str = "", **props: Any) -> rx.Component:
    return rx.button(
        *([rx.icon(icon, size=T.ICON_SM)] if icon else []),
        label,
        on_click=on_click,
        type="button",
        **{"variant": "soft", "size": "3", "min_height": T.TAP, **props},
    )


def _hint(text: str | rx.Var) -> rx.Component:
    return rx.text(text, size="2", color=T.TEXT_MUTED)


def _limited(
    label: str | rx.Var,
    value: rx.Var,
    on_change: Any,
    count: rx.Var,
    issue: rx.Var,
    *,
    field_id: str | rx.Var,
    placeholder: str | rx.Var = "",
) -> rx.Component:
    """A text with its limit under it («18 de 20 letras»)."""
    return form_field(
        label,
        rx.input(
            id=field_id,
            value=value,
            on_change=on_change,
            placeholder=placeholder,
            size="3",
            width="100%",
            min_height=T.TAP,
            custom_attrs={"aria-describedby": f"{field_id}-hint {field_id}-error"},
        ),
        hint=count,
        error=issue,
        html_for=field_id,
    )


def _arrow(prefix: str, way: str, name: rx.Var, index: rx.Var, move: Any, off: Any) -> rx.Component:
    label = f"{'Subir' if way == 'up' else 'Bajar'} «{name}»"
    return rx.icon_button(
        rx.icon(f"arrow-{way}", size=T.ICON_MD),
        id=f"{prefix}-{way}-{index}",
        on_click=move(index, -1 if way == "up" else 1, F.shape),
        disabled=off,
        aria_label=label,
        type="button",
        variant="ghost",
        margin="0",
        width=T.TAP,
        height=T.TAP,
        **T.tone_scheme("neutral"),
    )


def _row(
    prefix: str,
    index: rx.Var,
    last: rx.Var,
    name: rx.Var,
    below: rx.Component,
    issue: rx.Var,
    *,
    kicker: rx.Var | None = None,
    on_open: Any,
    on_move: Any,
) -> rx.Component:
    """A step or a question: tap to open it, arrows to reorder it."""
    return rx.hstack(
        rx.el.button(
            rx.vstack(
                *([rx.text(kicker, size="1", color=T.TEXT_MUTED)] if kicker is not None else []),
                rx.hstack(
                    rx.text(name, size="3", weight="medium", overflow_wrap="anywhere"),
                    rx.cond(issue, signal_pill("Revisar", "warn")),
                    wrap="wrap",
                    align="center",
                    spacing="2",
                ),
                below,
                spacing="1",
                align_items="start",
            ),
            type="button",
            on_click=on_open,
            class_name="q-choice-card",
            padding="0.75rem 1rem",
            flex="1",
            min_width="0",
        ),
        rx.vstack(
            _arrow(prefix, "up", name, index, on_move, index == 0),
            _arrow(prefix, "down", name, index, on_move, index == last),
            spacing="0",
            flex_shrink="0",
        ),
        spacing="1",
        align="center",
        width="100%",
    )


# --- the views --------------------------------------------------------------------------


def _steps_view() -> rx.Component:
    def row(step: vm.StepVM, index: rx.Var[int]) -> rx.Component:
        return _row(
            "wa-form-step",
            index,
            F.steps.length() - 1,
            step.name,
            rx.text(step.asks, size="2", color=T.TEXT_MUTED, overflow_wrap="anywhere"),
            step.has_issue,
            kicker=step.number,
            on_open=F.open_step(index),
            on_move=F.move_step,
        )

    full = F.steps.length() >= vm.MAX_SCREENS
    return rx.vstack(
        _hint(vm.STEPS_HELP),
        rx.cond(F.steps.length() == 0, callout(vm.NO_STEPS, "info")),
        rx.foreach(F.steps, row),
        _button(vm.ADD_STEP, F.add_step(F.shape), icon="plus", disabled=full),
        rx.cond(full, _hint(vm.STEPS_FULL)),
        rx.divider(),
        _button(
            vm.SAVE_DRAFT,
            F.save,
            icon="save",
            disabled=~F.dirty | F.conflict | (F.busy != ""),
            **T.tone_scheme("neutral"),
        ),
        **_COLUMN,
    )


def _step_view() -> rx.Component:
    step = F.current_step

    def row(item: vm.FieldVM, index: rx.Var[int]) -> rx.Component:
        return _row(
            "wa-form-field",
            index,
            step.fields.length() - 1,
            item.name,
            rx.text(
                item.kind_name,
                rx.cond(item.required, " · Obligatorio", ""),
                size="2",
                color=T.TEXT_MUTED,
            ),
            item.issue != "",
            on_open=F.open_field(index),
            on_move=F.move_field,
        )

    return rx.vstack(
        _limited(
            vm.STEP_TITLE_LABEL,
            step.title,
            lambda value: F.set_title(value, F.step, F.shape),
            step.count,
            step.issue,
            field_id="wa-form-step-title",
            placeholder="Ej.: Tu pedido",
        ),
        _hint(vm.STEP_TITLE_HINT),
        rx.cond(step.fields.length() == 0, callout(vm.STEP_EMPTY, "info")),
        rx.foreach(step.fields, row),
        _button(vm.ADD_FIELD, F.open_palette, icon="plus"),
        rx.divider(),
        confirm_action(
            rx.button(
                rx.icon("trash-2", size=T.ICON_SM),
                vm.REMOVE_STEP,
                type="button",
                variant="ghost",
                size="3",
                min_height=T.TAP,
                margin="0",
                **T.tone_scheme("neutral"),
            ),
            title=vm.REMOVE_STEP,
            description=vm.REMOVE_STEP_CONFIRM,
            verb="Quitar",
            on_confirm=F.remove_step(F.shape),
        ),
        **_COLUMN,
    )


def _pick_view() -> rx.Component:
    def row(pick: vm.PickVM) -> rx.Component:
        return rx.el.button(
            rx.hstack(
                rx.match(
                    pick.icon,
                    *[
                        (p.icon, rx.icon(p.icon, size=T.ICON_MD, flex_shrink="0"))
                        for p in vm.PALETTE
                    ],
                    rx.icon("text", size=T.ICON_MD, flex_shrink="0"),
                ),
                rx.vstack(
                    rx.text(pick.name, size="3", weight="medium"),
                    rx.text(
                        rx.cond(pick.taken, vm.ALREADY_THERE, pick.help),
                        size="2",
                        color=T.TEXT_MUTED,
                    ),
                    spacing="1",
                    align_items="start",
                ),
                spacing="3",
                align="center",
            ),
            type="button",
            on_click=F.add_question(pick.kind, F.shape),
            disabled=pick.taken,
            class_name=rx.cond(pick.taken, "q-choice-card q-choice-card--off", "q-choice-card"),
            padding="0.75rem 1rem",
        )

    return rx.vstack(rx.foreach(F.palette, row), **_COLUMN)


def _options() -> rx.Component:
    options = F.current_field.options

    def row(option: vm.OptionVM, index: rx.Var[int]) -> rx.Component:
        return rx.hstack(
            _limited(
                option.name,
                option.text,
                lambda value: F.set_option(value, index, F.step, F.item, F.shape),
                option.count,
                option.issue,
                field_id=f"wa-form-option-{index}",
            ),
            rx.icon_button(
                rx.icon("trash-2", size=T.ICON_MD),
                on_click=F.remove_option(index, F.shape),
                aria_label=f"Quitar la {option.name}",
                type="button",
                variant="ghost",
                margin="1.25rem 0 0 0",
                width=T.TAP,
                height=T.TAP,
                **T.tone_scheme("neutral"),
            ),
            width="100%",
            align="start",
            spacing="2",
        )

    full = options.length() >= vm.MAX_OPTIONS
    return rx.vstack(
        rx.text(vm.OPTIONS_LABEL, size="3", weight="medium"),
        rx.foreach(options, row),
        _button(vm.ADD_OPTION, F.add_option(F.shape), icon="plus", disabled=full),
        rx.cond(full, _hint(vm.OPTIONS_FULL)),
        **_COLUMN,
    )


def _field_view() -> rx.Component:
    item = F.current_field
    return rx.vstack(
        rx.match(
            item.kind,
            *[(p.kind, _hint(p.help)) for p in vm.PALETTE],
            rx.fragment(),
        ),
        _limited(
            vm.LABEL_LABEL,
            item.label,
            lambda value: F.set_label(value, F.step, F.item, F.shape),
            item.count,
            item.issue,
            field_id="wa-form-label",
            placeholder=item.placeholder,
        ),
        rx.cond(item.is_choice, _options()),
        rx.el.label(
            rx.hstack(
                rx.switch(
                    checked=item.required,
                    on_change=lambda value: F.set_required(value, F.step, F.item, F.shape),
                    disabled=item.locked,
                    size="3",
                ),
                rx.text(vm.REQUIRED, size="3", weight="medium"),
                align="center",
                spacing="3",
                min_height=T.TAP,
            ),
        ),
        _hint(item.required_hint),
        rx.divider(),
        _button(
            vm.REMOVE_FIELD,
            F.remove_field(F.shape),
            icon="trash-2",
            variant="ghost",
            margin="0",
            **T.tone_scheme("neutral"),
        ),
        **_COLUMN,
    )


def _other_test(label: str, live: bool, icon: str) -> rx.Component:
    """The secondary button: start a test of the other kind of form."""
    return _button(
        label,
        F.try_it(False, live),
        icon=icon,
        variant="outline",
        loading=F.busy == ("test_live" if live else "test"),
        disabled=F.busy != "",
        **({"aria_describedby": vm.TEST_LIVE_HELP_ID} if live else {}),
    )


def _test_view() -> rx.Component:
    busy = F.busy != ""
    start = _button(
        vm.TEST_BUTTON,
        F.try_it(False, False),
        icon="smartphone",
        loading=F.busy == "test",
        disabled=busy,
    )
    again = _button(
        vm.TEST_AGAIN,
        F.try_it(True, F.test_live),
        icon="rotate-ccw",
        loading=(F.busy == "test") | (F.busy == "test_live"),
        disabled=busy,
    )
    live = _other_test(vm.TEST_LIVE_BUTTON, True, "tag")
    # After a try, the button for the kind not tried; before one, the live one.
    other = rx.cond(
        F.test_live & (F.test_state != "none") & (F.test_state != "expired"),
        _other_test(vm.TEST_BUTTON, False, "smartphone"),
        live,
    )
    return rx.vstack(
        _hint(vm.TEST_HELP),
        rx.box(
            rx.cond(
                F.test_stalled,
                callout(vm.TEST_STALLED, "warn", live=False),
                rx.match(
                    F.test_state,
                    ("waiting", callout(vm.TEST_OPEN, "info", live=False)),
                    ("sending", callout(vm.TEST_SENDING, "info", live=False)),
                    ("sent", callout(vm.TEST_SENT, "ok", live=False)),
                    ("failed", callout(vm.TEST_FAILED, "error", live=False)),
                    ("expired", callout(vm.TEST_EXPIRED, "warn", live=False)),
                    rx.fragment(),
                ),
            ),
            rx.cond(
                F.test_outdated & (F.test_state != "none"),
                rx.box(callout(vm.TEST_OUTDATED, "warn", live=False), margin_top="0.75rem"),
            ),
            role="status",
            aria_live="polite",
            width="100%",
        ),
        rx.cond(
            F.test_stalled,
            _button(vm.CHECK_AGAIN, F.check_again, icon="refresh-cw"),
            rx.match(
                F.test_state,
                (
                    "waiting",
                    rx.button(
                        rx.el.a(
                            rx.icon("message-circle", size=T.ICON_SM),
                            vm.OPEN_WHATSAPP,
                            href=F.test_link,
                            target="_blank",
                            rel="noopener noreferrer",
                        ),
                        as_child=True,
                        variant="soft",
                        size="3",
                        min_height=T.TAP,
                    ),
                ),
                ("sending", rx.fragment()),
                ("sent", again),
                ("failed", again),
                start,
            ),
        ),
        rx.cond(
            ~F.test_stalled & (F.test_state != "sending"),
            rx.fragment(other, rx.box(_hint(vm.TEST_LIVE_HELP), id=vm.TEST_LIVE_HELP_ID)),
        ),
        **_COLUMN,
    )


def _publish_view() -> rx.Component:
    return rx.vstack(
        rx.cond(
            F.published != "",
            callout(F.published, "ok"),
            rx.cond(F.same_as_published, callout(vm.NOTHING_NEW, "info")),
        ),
        rx.cond(
            rx.cond(F.published != "", F.replaced, F.has_previous & ~F.same_as_published),
            callout(vm.PREVIOUS_NOTICE, "info"),
        ),
        rx.cond(
            F.untested & ~F.same_as_published & (F.published == ""),
            callout(vm.UNTESTED, "info"),
        ),
        rx.text(vm.PUBLISH_REVIEW, size="3", weight="medium"),
        rx.foreach(F.review, lambda line: rx.text(line, size="2", overflow_wrap="anywhere")),
        **_COLUMN,
    )


# --- the frame --------------------------------------------------------------------------


def _conflict() -> rx.Component:
    return rx.vstack(
        callout(vm.CONFLICT, "warn"),
        rx.text(vm.CONFLICT_THEIRS, size="2", weight="medium"),
        rx.foreach(F.conflict_lines, _hint),
        rx.flex(
            _button(vm.KEEP_MINE, F.keep_mine),
            _button(vm.USE_THEIRS, F.use_theirs, **T.tone_scheme("neutral")),
            spacing="2",
            wrap="wrap",
        ),
        rx.divider(),
        **_COLUMN,
    )


def _messages() -> rx.Component:
    """What went wrong or right, above the view it is about."""
    return rx.fragment(
        rx.box(F.announced, role="status", aria_live="polite", style=_SR_ONLY),
        rx.cond(F.conflict, _conflict()),
        rx.cond(F.notice != "", callout(F.notice, "info")),
        rx.cond(F.error != "", callout(F.error, "error")),
        rx.cond(
            F.problem != "",
            rx.vstack(
                callout(F.problem, "warn"),
                rx.cond(
                    F.problem_lines.length() > 0,
                    rx.el.ul(
                        rx.foreach(F.problem_lines, lambda line: rx.el.li(rx.text(line, size="2"))),
                        padding_left="1.25rem",
                        list_style="disc",
                    ),
                ),
                rx.cond(F.help_message != "", order_form_help(vm.HELP_BUTTON, F.help_message)),
                spacing="2",
                width="100%",
                align_items="start",
            ),
        ),
    )


def _foot() -> rx.Component:
    blocked = F.conflict | (F.busy != "")

    def foot(label: str | None, on_primary: Any = None, back: bool = True, **props: Any) -> Any:
        return step_foot(
            label,
            step=2 if back else 1,
            on_primary=on_primary,
            on_back=F.back if back else None,
            in_drawer=True,
            **props,
        )

    return rx.cond(
        F.loading | (F.load_error != ""),
        rx.fragment(),
        rx.match(
            F.view,
            (vm.VIEW_STEP, foot(vm.DONE, F.back, back=False)),
            (vm.VIEW_PICK, foot(None)),
            (vm.VIEW_FIELD, foot(vm.DONE, F.back, back=False)),
            (vm.VIEW_TEST, foot(vm.NEXT_PUBLISH, F.go_publish, primary_disabled=blocked)),
            (
                vm.VIEW_PUBLISH,
                rx.cond(
                    F.published != "",
                    foot(vm.DONE, F.set_open(False), back=False),
                    foot(
                        vm.PUBLISH_BUTTON,
                        F.publish,
                        primary_disabled=blocked | F.same_as_published,
                        primary_loading=F.busy == "publish",
                    ),
                ),
            ),
            foot(
                vm.NEXT_TEST,
                F.go_test,
                back=False,
                primary_disabled=blocked,
                primary_loading=F.busy == "save",
            ),
        ),
    )


def _switch_dialog() -> rx.Component:
    """The editor still holds another number's form: ask before dropping it."""
    big = {"type": "button", "size": "3", "min_height": T.TAP}

    def go(**tone: Any) -> rx.Component:
        return rx.button(
            vm.SWITCH_OPEN, on_click=F.drop_other, disabled=F.busy != "", **big, **tone
        )

    return rx.alert_dialog.root(
        rx.alert_dialog.content(
            rx.alert_dialog.title(vm.SWITCH_TITLE),
            rx.alert_dialog.description(
                rx.cond(
                    F.busy != "",
                    vm.WAIT,
                    rx.cond(F.dirty, vm.SWITCH_LOSES, vm.SWITCH_READY),
                ),
                size="2",
            ),
            rx.flex(
                rx.alert_dialog.cancel(
                    rx.button(vm.SWITCH_CANCEL, variant="soft", **big, **T.tone_scheme("neutral"))
                ),
                # Red only when there are changes to lose.
                rx.cond(F.dirty, go(**T.tone_scheme("error")), go()),
                spacing="3",
                wrap="wrap",
                justify="end",
                margin_top="1rem",
            ),
        ),
        open=F.switching,
        on_open_change=F.set_switching,
    )


def _replace_dialog() -> rx.Component:
    """Trying the proposed questions saves them over the form the owner has: ask first."""
    big = {"type": "button", "size": "3", "min_height": T.TAP}
    return rx.alert_dialog.root(
        rx.alert_dialog.content(
            rx.alert_dialog.title(vm.REPLACE_TITLE),
            rx.alert_dialog.description(vm.REPLACE_BODY, size="2"),
            rx.flex(
                rx.alert_dialog.cancel(
                    rx.button(vm.REPLACE_CANCEL, variant="soft", **big, **T.tone_scheme("neutral"))
                ),
                rx.button(vm.REPLACE_SAVE, on_click=F.replace_and_test, **big),
                spacing="3",
                wrap="wrap",
                justify="end",
                margin_top="1rem",
            ),
        ),
        open=F.replacing,
        on_open_change=F.set_replacing,
    )


def form_editor() -> rx.Component:
    return rx.fragment(
        # Outside the drawer: the switch dialog waits for `busy` too.
        rx.cond(
            F.busy != "",
            rx.moment(
                interval=vm.RECOVER_MS, on_change=lambda date: F.recover(date), display="none"
            ),
        ),
        drawer(
            rx.cond(
                F.loading,
                skeleton_rows(4, height="4rem"),
                rx.cond(
                    F.load_error != "",
                    retry_callout(
                        F.load_error, F.open_editor, session_lost=F.load_error == vm.NO_SESSION
                    ),
                    rx.vstack(
                        _messages(),
                        rx.match(
                            F.view,
                            (vm.VIEW_STEP, _step_view()),
                            (vm.VIEW_PICK, _pick_view()),
                            (vm.VIEW_FIELD, _field_view()),
                            (vm.VIEW_TEST, _test_view()),
                            (vm.VIEW_PUBLISH, _publish_view()),
                            _steps_view(),
                        ),
                        **_COLUMN,
                    ),
                ),
            ),
            rx.cond(
                F.polling,
                rx.moment(interval=vm.POLL_MS, on_change=lambda date: F.tick(date), display="none"),
            ),
            flow_sync(vm.FLOW_NAME, F.depth, ready=F.is_open & ~F.loading),
            open=F.is_open,
            on_open_change=F.set_open,
            title=rx.el.span(F.title, id=TITLE_ID, tab_index=-1, outline="none"),
            footer=_foot(),
        ),
        unsaved_dialog(
            vm.LEAVE_TITLE,
            rx.cond(F.busy != "", vm.WAIT, rx.cond(F.replaces, vm.LEAVE_REPLACES, vm.LEAVE_BODY)),
            stay=vm.LEAVE_STAY,
            discard=vm.LEAVE_DISCARD,
            save=vm.LEAVE_SAVE,
            open=F.leaving,
            on_open_change=F.set_leaving,
            on_discard=F.leave_without_saving,
            on_save=F.leave_saving,
            save_disabled=F.busy != "",
            discard_disabled=F.busy != "",
        ),
        _switch_dialog(),
        _replace_dialog(),
    )


def editor_button(has_form: rx.Var[bool]) -> rx.Component:
    """In the menu's «Formulario de pedido» step."""
    return rx.vstack(
        rx.button(
            rx.icon("clipboard-list", size=T.ICON_SM),
            rx.cond(has_form, vm.EDIT_EDITOR, vm.OPEN_EDITOR),
            on_click=F.open_editor,
            type="button",
            variant="soft",
            size="3",
            min_height=T.TAP,
        ),
        rx.cond(
            F.dirty & ~F.is_open & (F.number == WhatsAppState.selected_connection_id),
            _hint(vm.UNSAVED_NOTE),
        ),
        spacing="2",
        align_items="start",
    )
