"""«Cuéntanos cómo vendes» (m-25414545): its steps inside the import's dialog
(`whatsapp_tab_menu._import_dialog`). The words are in `whatsapp_menu_propose_vm.py`."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import reflex as rx
from qualify_api.whatsapp.menus.propose_ai import MAX_DESCRIPTION_CHARS

from . import whatsapp_menu_propose_vm as vm
from .ui import callout, card, skeleton_card, tone_badge
from .ui import tokens as T
from .ui.steps import step_back_button, step_progress
from .whatsapp_menu_map_ui import open_as_map
from .whatsapp_menu_propose_state import HEADING_ID
from .whatsapp_menu_state import WhatsAppMenuState as S
from .whatsapp_menu_upgrade_ui import _COLUMN, _button
from .whatsapp_menu_upgrade_vm import NEXT_BUTTON, OFFER_SAVE
from .whatsapp_menu_vm import CANCEL_BUTTON, IMPORT_PHOTO, IMPORT_PRIVACY, SAVE_ONLY_BUTTON

_COUNT_ID = "whatsapp-menu-propose-count"
_HELP_ID = "whatsapp-menu-propose-help"
_LETTERS_ID = "whatsapp-menu-propose-letters"
_QUIET = {"variant": "ghost", **T.tone_scheme("neutral")}
_SOFT = {"variant": "soft", **T.tone_scheme("neutral")}


def propose_step() -> rx.Component:
    """«Paso N de 3», over the steps this file shares with the import too."""
    return rx.cond(
        S.propose_number > 0,
        rx.box(step_progress(S.propose_number, 3, count_id=_COUNT_ID), margin_bottom="0.75rem"),
        rx.fragment(),
    )


def _title(text: str | rx.Var, help_text: str | rx.Var = "", **props: Any) -> rx.Component:
    return rx.vstack(
        rx.dialog.title(
            text, margin="0", id=HEADING_ID, custom_attrs={"size": "4", "tabIndex": -1}
        ),
        rx.text(help_text, size="2", color=T.TEXT_MUTED, **props)
        if not isinstance(help_text, str) or help_text
        else rx.fragment(),
        spacing="1",
        width="100%",
        align_items="start",
    )


def _said() -> rx.Component:
    return rx.box(
        rx.cond(
            S.propose_error != "",
            callout(S.propose_error, "warn", live=False),
            rx.fragment(),
        ),
        custom_attrs={"role": "alert"},
        width="100%",
    )


def _foot(*buttons: rx.Component) -> rx.Component:
    return rx.flex(*buttons, gap="0.5rem", wrap="wrap", justify="end", width="100%")


def _replace() -> rx.Component:
    return rx.vstack(
        _title(vm.REPLACE_TITLE, vm.REPLACE_TEXT),
        _foot(
            step_back_button(S.propose_back),
            _button(vm.REPLACE, S.save_proposal(True), **T.tone_scheme("error")),
        ),
        **_COLUMN,
    )


def _unsaved() -> rx.Component:
    return rx.vstack(
        _title(vm.UNSAVED_TITLE, vm.UNSAVED_TEXT),
        rx.cond(S.can_save | S.saving, rx.fragment(), rx.text(vm.UNSAVED_FIX, size="2")),
        _said(),
        _foot(
            _button(CANCEL_BUTTON, S.close_import, disabled=S.saving, **_QUIET),
            _button(OFFER_SAVE, S.save_then_propose, disabled=~S.can_save, loading=S.saving),
        ),
        **_COLUMN,
    )


def _tell() -> rx.Component:
    return rx.vstack(
        _title(vm.TELL_TITLE, vm.TELL_HELP, id=_HELP_ID),
        rx.cond(S.propose_new, rx.fragment(), rx.text(vm.TELL_FROM_ZERO, size="2")),
        rx.text_area(
            value=S.propose_text,
            on_change=S.set_propose_text,
            max_length=MAX_DESCRIPTION_CHARS,
            rows="8",
            size="3",
            width="100%",
            aria_label=vm.TELL_TITLE,
            aria_describedby=f"{_HELP_ID} {_LETTERS_ID}",
        ),
        rx.flex(
            rx.text(vm.TELL_EXAMPLE, size="2", color=T.TEXT_MUTED),
            rx.text(
                S.propose_letters, size="1", color=T.TEXT_MUTED, class_name="q-nums", id=_LETTERS_ID
            ),
            justify="between",
            gap="0.5rem",
            wrap="wrap",
            width="100%",
        ),
        _said(),
        _foot(
            _button(CANCEL_BUTTON, S.close_import, **_QUIET),
            _button(NEXT_BUTTON, S.propose_next),
        ),
        **_COLUMN,
    )


def _list(sources: Sequence[rx.Component]) -> rx.Component:
    return rx.vstack(
        _title(vm.LIST_TITLE, vm.LIST_HELP),
        *sources,
        rx.text(IMPORT_PRIVACY, size="1", color=T.TEXT_MUTED),
        rx.box(
            rx.cond(S.suggest_busy != "", rx.text(vm.STILL_BUSY, size="2"), rx.fragment()),
            role="status",
        ),
        _foot(
            step_back_button(S.propose_back),
            _button(
                vm.WITHOUT_LIST,
                S.propose_without_list,
                variant="soft",
                disabled=S.suggest_busy != "",
            ),
        ),
        **_COLUMN,
    )


def _building() -> rx.Component:
    return rx.vstack(
        _title(vm.BUILDING_TITLE),
        rx.box(
            rx.text(
                rx.cond(S.import_slow, vm.BUILDING_SLOW, vm.BUILDING_TEXT),
                size="2",
                color=T.TEXT_MUTED,
            ),
            role="status",
            width="100%",
        ),
        skeleton_card(3),
        _foot(
            _button(
                CANCEL_BUTTON, S.cancel_proposal_build, variant="soft", **T.tone_scheme("neutral")
            )
        ),
        **_COLUMN,
    )


def _failed() -> rx.Component:
    """Why there is no proposal, and the way on. The source's own is «Probar otra foto»."""
    without = _button(
        vm.WITHOUT_LIST, S.propose_without_list, disabled=S.suggest_busy != "", **_QUIET
    )
    other = rx.match(
        S.import_kind,
        ("url", "Probar otro enlace"),
        ("pdf", "Probar otro archivo"),
        "Probar otra foto",
    )
    return rx.vstack(
        _title(
            rx.match(
                S.propose_failure,
                (vm.FAILED_AI, vm.FAILED_TITLE),
                (vm.FAILED_LIMIT, vm.LIMIT_TITLE),
                vm.SOURCE_TITLE,
            )
        ),
        rx.box(
            callout(S.import_error, "warn", live=False),
            custom_attrs={"role": "alert"},
            width="100%",
        ),
        rx.match(
            S.propose_failure,
            (
                vm.FAILED_AI,
                _foot(
                    step_back_button(S.propose_back),
                    _button(vm.TRY_AGAIN, S.build_proposal, disabled=S.suggest_busy != ""),
                ),
            ),
            (vm.FAILED_LIMIT, _foot(_button(vm.CLOSE, S.close_import))),
            _foot(
                without,
                rx.cond(
                    S.import_kind == "url",
                    _button(vm.OTHER_PHOTO, S.choose_import_source(IMPORT_PHOTO), **_SOFT),
                    rx.fragment(),
                ),
                _button(other, S.import_back),
            ),
        ),
        **_COLUMN,
    )


def _card(answer: rx.Var[vm.ProposalCardVM]) -> rx.Component:
    return card(
        rx.vstack(
            rx.flex(
                rx.heading(answer.label, size="3", as_="h3", overflow_wrap="anywhere"),
                rx.cond(answer.source != "", tone_badge(answer.source, "info"), rx.fragment()),
                gap="0.5rem",
                wrap="wrap",
                align="center",
            ),
            rx.text(answer.text, size="2", white_space="pre-wrap", overflow_wrap="anywhere"),
            rx.cond(
                answer.missing != "",
                rx.flex(
                    tone_badge(vm.MISSING, "warn"),
                    rx.text(answer.missing, size="2"),
                    gap="0.5rem",
                    wrap="wrap",
                    align="center",
                ),
                rx.fragment(),
            ),
            rx.foreach(answer.warnings, lambda line: callout(line, "warn", live=False)),
            spacing="2",
            width="100%",
            align_items="start",
        ),
        padding="0.75rem 1rem",
        width="100%",
    )


def _review() -> rx.Component:
    return rx.vstack(
        _title(vm.REVIEW_TITLE, rx.cond(S.saves_alone, vm.REVIEW_HELP_ALONE, vm.REVIEW_HELP)),
        rx.foreach(S.propose_notes, lambda line: callout(line, "warn", live=False)),
        rx.foreach(S.propose_cards, _card),
        _said(),
        _foot(
            step_back_button(S.propose_back, disabled=S.saving),
            _button(
                rx.cond(S.saves_alone, vm.USE_IT, SAVE_ONLY_BUTTON),
                S.save_proposal(False),
                loading=S.saving,
            ),
        ),
        **_COLUMN,
    )


def _products(products: rx.Component) -> rx.Component:
    added = S.import_review.added_lines.length() > 0
    return rx.vstack(
        _title(vm.PRODUCTS_TITLE, S.propose_saved),
        products,
        _foot(
            _button(
                rx.cond(added, NEXT_BUTTON, vm.WITHOUT_PRODUCTS),
                S.leave_proposal_products,
                disabled=S.import_adding,
                variant="soft",
            )
        ),
        **_COLUMN,
    )


def _form() -> rx.Component:
    return rx.vstack(
        _title(vm.FORM_TITLE, S.propose_saved),
        rx.foreach(S.propose_form_lines, lambda line: rx.text(line, size="2")),
        rx.foreach(S.propose_form_notes, lambda line: callout(line, "warn", live=False)),
        rx.cond(S.order_form_ready, callout(vm.FORM_EXISTS, "info", live=False), rx.fragment()),
        _foot(
            _button(vm.NOT_NOW, S.skip_proposal_form, **_QUIET),
            _button(vm.FORM_REVIEW, S.review_proposal_form),
        ),
        **_COLUMN,
    )


def _done() -> rx.Component:
    return rx.vstack(
        _title(vm.SAVED_TITLE, S.propose_saved),
        _foot(_button(rx.cond(S.gap_count > 0, vm.COMPLETE, vm.TRY_MENU), S.finish_proposal)),
        open_as_map(soft=True),
        **_COLUMN,
    )


def propose_steps(
    sources: Sequence[rx.Component], products: rx.Component, failed: rx.Component
) -> list[Any]:
    """The cases of the dialog's `rx.match`, its default last (`failed` is the import's)."""
    return [
        (vm.UNSAVED, rx.cond(S.saves_alone, _replace(), _unsaved())),
        (vm.TELL, _tell()),
        (vm.LIST, _list(sources)),
        (vm.BUILDING, _building()),
        (vm.REVIEW, _review()),
        (vm.PRODUCTS, _products(products)),
        (vm.FORM, _form()),
        (vm.DONE, _done()),
        rx.cond(S.proposing, _failed(), failed),
    ]
