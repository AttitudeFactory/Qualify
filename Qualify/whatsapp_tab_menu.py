"""`/whatsapp` → Menú tab (WA-16): the editor where the business builds its automatic
menu and publishes it to its WhatsApp number.

Plugs into the shell through the agreed hook: `menu_tab() -> rx.Component` renders only
while the tab is active, inside a box keyed by `WhatsAppState.selected_connection_id`, so
its root `on_mount` (`WhatsAppMenuState.ensure_loaded`) fires on tab entry and on every
number switch.

Layout (docs/design-system.md §9.1 — tones only, the system's primitives, one solid
action): «Tu menú de bienvenida», then, for the open menu, the four guided steps (or the
structured editor of «Más opciones»: Entrada → Pasos — a form, not a graph canvas, plan
§5.3) next to a phone-style preview that runs the real engine over the brand's real
catalog. Every field shows its Spanish validation message under it.

«Tu menú de bienvenida» (m-25142807, option A) is ONE card: «Nuevo menú» and «⋯»
(«Eliminar este menú», or why it cannot go yet); ONE select, «Menú y versión», with every
menu of the number as a group and each of its versions as an option (newest first, the
unpublished draft as «Cambios sin publicar», the version customers get marked in words);
and, to its right (its own row on the phone), the ONE pause control — a switch on the menu
that is live on the number. What is picked is what the editor and the preview show:
editing an older version and saving makes the next version, never changes the old one.
Under the select, whether customers have that version and, when they do not, the way to
publish it — the version's own button («Volver a la versión n») for a published one, the
editor's «Publicar en mi WhatsApp» for changes never published. Every write asks first
(copy in `whatsapp_menu_vm.py`), except resuming (one tap, a toast offers «Pausar» back).
The card also carries the unsaved-changes tag, the issues to fix and — while «Más
opciones» is open — the publish area.

Publishing (m-24842995): «Publicar en mi WhatsApp» (saves the changes and publishes,
behind a confirmation), «Guardar sin publicar» as the secondary, «Probar el menú» on the
phone (jumps to the preview, which sits under the long editor there), and, after
publishing, «listo» plus the next step — the QR for the counter (guide N3).

The menu in four steps (m-24848536) is what an owner sees first: ① ¿Cómo saludas?
② ¿Qué te preguntan siempre? (m-24936836: one ordered list of answers — the first ones are
WhatsApp's buttons, the rest go to «Más preguntas»; drag, keyboard or «⋯», the limits always on
screen, each answer's panel with its «Falta: …» gaps) ③ Tus productos ④ Pruébalo y
publícalo (a gap never goes out: «Completarlas» / «Quitar las que faltan y publicar»)
— «Paso N de 4», «Atrás» and «Siguiente», «Guardar y seguir después», and the full
editor behind «Más opciones (avanzado)». No step id, button id or field key is shown
anywhere: steps are listed and chosen by name.

Talks to `WhatsAppMenuState` only — never to the provider, Graph or Postgres.
"""

from __future__ import annotations

from typing import Any

import reflex as rx

from .catalog_group_vm import GROUP_BUTTON
from .catalog_group_vm import NAME_HELP as CATEGORY_NAME_HELP
from .catalog_group_vm import NAME_LABEL as CATEGORY_NAME_LABEL
from .catalog_group_vm import NAME_PLACEHOLDER as CATEGORY_NAME_PLACEHOLDER
from .close_guard import MENU_GUARD, close_guard
from .menu_map_vm import ENTRY_TITLES, GO_PUBLISH
from .ui import (
    DragCard,
    asset_script,
    back_link,
    callout,
    card,
    chat_bubble,
    choice_card,
    choice_card_check,
    dropzone,
    empty_state,
    mono,
    retry_callout,
    signal_pill,
    skeleton_card,
    skeleton_rows,
    sort_handle,
    tag,
    tone_badge,
)
from .ui import tokens as T
from .ui.flow_history import flow_sync
from .ui.steps import step_foot, step_frame, step_head
from .whatsapp_form_state import WhatsAppFormState
from .whatsapp_form_ui import form_editor
from .whatsapp_form_vm import KEEP_MINE, USE_THEIRS
from .whatsapp_menu_map_state import (
    ENTRY_CARD_ID,
    MAP_FLOW,
    ORIGIN_GUIDED,
    STEPS_CARD_ID,
    TOOLBAR_ELEMENT_ID,
    WAY_ROW_ID,
)
from .whatsapp_menu_map_ui import (
    MAP_PAGE_CLASS,
    MAP_TITLE,
    MAP_VIEW_CLASS,
    UNDER_LG_NOW,
    kind_label,
    map_side,
    menu_map,
    open_as_map,
    view_switch,
)
from .whatsapp_menu_place_state import PREVIEW_CHAT_ID, PREVIEW_ELEMENT_ID, SEE_ON_MAP_ID
from .whatsapp_menu_propose_state import HEADING_ID as PROPOSE_HEADING_ID
from .whatsapp_menu_propose_ui import propose_step, propose_steps
from .whatsapp_menu_propose_vm import MENU_ITEM as PROPOSE_ITEM
from .whatsapp_menu_propose_vm import TEMPLATE_HELP as TELL_HELP
from .whatsapp_menu_propose_vm import TEMPLATE_TITLE as TELL_TITLE
from .whatsapp_menu_route import (
    ENTRY_COMMAND,
    ENTRY_FALLBACK,
    ENTRY_ICE_BREAKER,
    ENTRY_KEYWORD,
    ENTRY_START,
    FALLBACK_FIELD,
    FORM_SPARE,
    LOOSE_FORM,
    LOOSE_PUBLISHED,
    LOOSE_STEP,
    START_STEP,
)
from .whatsapp_menu_state import (
    _NO_SESSION,
    ANSWER_TEXT_ID,
    BANNER_ID,
    CARD_PUBLISH,
    CONFLICT_ID,
    IMPORT_REVIEW_HEADING_ID,
    MENU_PICK_ID,
    MENUS_HEADING_ID,
)
from .whatsapp_menu_state import WhatsAppMenuState as S
from .whatsapp_menu_upgrade_state import _focus
from .whatsapp_menu_upgrade_ui import loose_form_action, order_form_dialog, order_form_offer
from .whatsapp_menu_vm import (
    ADDRESS_ASK,
    ADDRESS_SKIP,
    ANSWER_ISSUE,
    ANSWERING_LABEL,
    ANSWERS_EMPTY,
    ANSWERS_FULL,
    BUTTONS_HEADING,
    CANCEL_BUTTON,
    CATALOG_FIX_FIRST,
    CATALOG_SAVED_HINT,
    CHANGE_ORDER,
    COLLECT_FIELDS,
    COLLECT_VALIDATIONS,
    DELETE_BLOCKED,
    DELETE_MENU_ITEM,
    DELETE_TITLE,
    DELETE_UNDO,
    DELETE_UNSAVED,
    DELETE_YES,
    GAP_FILL_HINT,
    HANDOFF_REASONS,
    IMPORT_ADD_BUTTON,
    IMPORT_CANCEL,
    IMPORT_CHECK_ALL,
    IMPORT_CHOOSE,
    IMPORT_DONE,
    IMPORT_EDIT,
    IMPORT_EDIT_DONE,
    IMPORT_EMPTY_PHASE,
    IMPORT_LINK,
    IMPORT_MAX_BYTES,
    IMPORT_NOT_NOW,
    IMPORT_OFFER_HELP,
    IMPORT_OFFER_TITLE,
    IMPORT_PAGE,
    IMPORT_PAGE_BUTTON,
    IMPORT_PAGE_CARD,
    IMPORT_PAGE_CARD_HELP,
    IMPORT_PAGE_HELP,
    IMPORT_PAGE_LABEL,
    IMPORT_PAGE_PLACEHOLDER,
    IMPORT_PAGE_TITLE,
    IMPORT_PHOTO,
    IMPORT_PHOTO_BUTTON,
    IMPORT_PHOTO_CARD,
    IMPORT_PHOTO_CARD_HELP,
    IMPORT_PHOTO_HELP,
    IMPORT_PHOTO_TITLE,
    IMPORT_PRIVACY,
    IMPORT_PRODUCTS_NEW_HELP,
    IMPORT_READING,
    IMPORT_READING_TEXT,
    IMPORT_REVIEW,
    IMPORT_REVIEW_HELP,
    IMPORT_SKIP,
    IMPORT_SLOW,
    IMPORT_UNCHECK_ALL,
    IMPORT_USE,
    IMPORT_USE_SENTENCE,
    KEEP_MINE_HINT,
    KIND_BUTTONS,
    KIND_COLLECT,
    KIND_FLOW,
    KIND_HANDOFF,
    KIND_LIST,
    KIND_ORDER_SUMMARY,
    KIND_PRODUCTS,
    KIND_TEXT,
    MORE_HEADING,
    MORE_ROW_TEXT,
    MORE_ROW_TITLE,
    MOVE_DOWN,
    MOVE_TO_TOP,
    MOVE_UP,
    NEXT_STEP_QR,
    NO_PRODUCTS,
    NO_PRODUCTS_WARNING,
    NODE_KINDS,
    NONE_VALUE,
    ORDER_HINT,
    PAUSE_CONFIRM,
    PAUSE_YES,
    PAYMENT_ANSWER_AUTO,
    PAYMENT_ANSWER_CHANGE,
    PAYMENTS_INVITE,
    PAYMENTS_INVITE_BUTTON,
    PICKER_LABEL,
    PICKER_TITLE,
    PREVIEW_PAUSED,
    PRICES_FROM_CATALOG,
    PUBLISH_BUTTON,
    PUBLISH_CONFIRM,
    PUBLISH_CONFIRM_BUTTON,
    PUBLISH_VERSION_YES,
    PUBLISHED_BUT_PAUSED,
    RESUME_BUTTON,
    SAVE_CONFLICT,
    SAVE_ONLY_BUTTON,
    SUGGEST_AGAIN,
    SUGGEST_ANSWER,
    SUGGEST_DONE,
    SUGGEST_DONE_GAPS,
    SUGGEST_GO_BRAND,
    SUGGEST_GREETING,
    SUGGEST_NEUTRAL,
    SUGGEST_UNDO,
    SUGGESTION_CUSTOM,
    TEMPLATE_EMPTY,
    TEMPLATE_FAST_FOOD,
    TEMPLATE_TELL,
    UNDO_LABEL,
    UNSAVED_TAG,
    USE_THEIRS_HINT,
    AnswerVM,
    CatalogRowVM,
    CatalogSectionVM,
    CommandForm,
    IceBreakerForm,
    ImportFactVM,
    ImportProductVM,
    KeywordForm,
    NodeChoiceVM,
    NodeForm,
    OptionForm,
    PickerGroupVM,
    PickerOptionVM,
    PreviewChoiceVM,
    PreviewMessageVM,
    SuggestionVM,
    SuggestVM,
)
from .whatsapp_order_form_ui import (
    exit_note,
    form_button,
    form_status,
    note,
    ordering_notes,
)
from .whatsapp_state import WhatsAppState
from .whatsapp_vm import (
    CHAT_SETTINGS_TITLE,
    STARTER_QUESTIONS_LINE,
    STARTER_QUESTIONS_TITLE,
    TAB_QR,
)

PREVIEW_FIX = "Corrige lo marcado en el editor para probar el menú."
PREVIEW_STALE = "Cambiaste el menú. Reinicia para probar los cambios."
SEE_ON_MAP = "Ver en el mapa"

_TONES = ("ok", "warn", "error", "info", "neutral")
# Guide N12: touch targets of at least 44 px on the phone.
TARGET_MIN = "44px"
# What takes the focus by script lands below the sticky header, not under it.
_UNDER_HEADER = f"calc({T.SCROLL_MARGIN_TOP} + 1rem)"


# ======================================================================================
# Small helpers (the shell's equivalents live in whatsapp_page.py, which imports this
# module — so they cannot be imported from there without a cycle)
# ======================================================================================


#: The rows' pointer script (`ui.asset_script`, guarded against running twice).
_RANK_DRAG_JS = asset_script("rank-drag.js")

#: m-25434821: Ctrl/Cmd+Z presses this hidden button, in the list and the guided view.
UNDO_KEY_ID = "q-menu-undo-key"
# In a text field the browser's own undo rules; behind a dialog or a menu, nothing.
_UNDO_KEY_ARM = (
    "if (window.__qMenuUndo) { document.removeEventListener('keydown', window.__qMenuUndo); } "
    "window.__qMenuUndo = function (e) { "
    "if (!(e.ctrlKey || e.metaKey) || e.shiftKey || e.altKey || e.defaultPrevented) return; "
    "if (String(e.key).toLowerCase() !== 'z') return; "
    "var t = e.target; "
    "if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return; "
    "if (document.querySelector('[role=dialog],[role=alertdialog],[role=menu]')) return; "
    f"var b = document.getElementById('{UNDO_KEY_ID}'); "
    "if (b) { e.preventDefault(); b.click(); } }; "
    "document.addEventListener('keydown', window.__qMenuUndo);"
)
_UNDO_KEY_DISARM = (
    "if (window.__qMenuUndo) { document.removeEventListener('keydown', window.__qMenuUndo); }"
)


#: Where «keep mine» and «use theirs» leave the focus: below the sticky header.
_BANNER_TARGET = {"id": BANNER_ID, "tab_index": -1, "scroll_margin_top": _UNDER_HEADER}


def _banner(message: rx.Var[str], tone: rx.Var[str]) -> rx.Component:
    return rx.cond(
        message != "",
        rx.match(
            tone,
            *[(t, callout(message, t, **_BANNER_TARGET)) for t in _TONES[:-1]],
            callout(message, "neutral", **_BANNER_TARGET),
        ),
        rx.fragment(),
    )


def _choice(label: str, hint: str, on_click: rx.event.EventType, **props: object) -> rx.Component:
    return rx.vstack(
        rx.button(
            label,
            on_click=on_click,
            disabled=S.saving | S.publishing | S.opening,
            size="3",
            min_height=TARGET_MIN,
            **props,
        ),
        rx.text(hint, size="2", color=T.TEXT_MUTED),
        spacing="1",
        align_items="start",
    )


def _save_conflict() -> rx.Component:
    """m-25434820: another tab or phone saved first. The alert region stays mounted so it
    is announced; the notice takes the focus, wherever the save was tapped."""
    return rx.box(
        rx.cond(
            S.conflict_latest > 0,
            rx.vstack(
                callout(SAVE_CONFLICT, "warn", live=False),
                rx.flex(
                    # Filled where «Publicar» (off during a conflict) was; soft in steps 1
                    # to 3, whose «Siguiente» stays on.
                    _choice(
                        KEEP_MINE,
                        KEEP_MINE_HINT,
                        S.keep_mine,
                        variant=rx.cond(S.advanced_open | (S.guided_step == 4), "solid", "soft"),
                    ),
                    _choice(
                        USE_THEIRS,
                        USE_THEIRS_HINT,
                        S.use_theirs,
                        variant="soft",
                        **T.tone_scheme("neutral"),
                    ),
                    spacing="3",
                    wrap="wrap",
                ),
                id=CONFLICT_ID,
                tab_index=-1,
                on_mount=_focus(CONFLICT_ID),
                scroll_margin_top=_UNDER_HEADER,
                spacing="3",
                width="100%",
                align_items="start",
            ),
            rx.fragment(),
        ),
        custom_attrs={"role": "alert"},
        width="100%",
    )


def _err(errors: rx.Var, key: str) -> rx.Component:
    """The Spanish validation message of `key`, under its field."""
    return rx.cond(
        errors.contains(key),
        rx.text(errors[key], size="1", color=T.tone_color("error", 11)),
        rx.fragment(),
    )


def _field(label: str | rx.Var, control: rx.Component, *below: rx.Component) -> rx.Component:
    return rx.vstack(
        rx.text(label, size="2", weight="medium"),
        control,
        *below,
        spacing="1",
        width="100%",
        align_items="start",
        min_width="0",
    )


def _hint(text: str) -> rx.Component:
    return rx.text(text, size="1", color=T.TEXT_MUTED)


def _section_title(
    title: str | rx.Var,
    *extra: rx.Component,
    heading_id: str = "",
    wrap: str = "nowrap",
    before: rx.Component | None = None,
) -> rx.Component:
    ids = (
        {"id": heading_id, "tab_index": -1, "scroll_margin_top": _UNDER_HEADER}
        if heading_id
        else {}
    )
    return rx.hstack(
        *([before] if before else []),
        rx.heading(title, size="3", as_="h2", **ids),
        rx.spacer(),
        *extra,
        width="100%",
        align="center",
        wrap=wrap,
    )


def _icon_button(icon: str, label: str, on_click: rx.EventHandler, **props: object) -> rx.Component:
    return rx.icon_button(
        rx.icon(icon, size=T.ICON_SM),
        on_click=on_click,
        variant="ghost",
        size="1",
        aria_label=label,
        title=label,
        **T.tone_scheme("neutral"),
        **props,
    )


def _node_select(
    value: rx.Var[str],
    on_change: rx.EventHandler,
    *,
    none_label: str | None = None,
    handoffs_only: bool = False,
) -> rx.Component:
    """A select over the menu's steps, by name (the value is the id, never shown).
    `none_label` adds the «ninguno» choice."""
    items = S.handoff_choices if handoffs_only else S.node_choices

    def item(choice: NodeChoiceVM) -> rx.Component:
        return rx.select.item(choice.label, value=choice.node_id)

    return rx.select.root(
        rx.select.trigger(placeholder="Elige un paso", width="100%", min_height=TARGET_MIN),
        rx.select.content(
            *([rx.select.item(none_label, value=NONE_VALUE)] if none_label else []),
            rx.foreach(items, item),
        ),
        value=value,
        on_change=on_change,
    )


# ======================================================================================
# Menus of the number + «Nuevo menú»
# ======================================================================================


def _template_choice(value: str, title: str, description: str) -> rx.Component:
    selected = S.new_template == value
    return choice_card(
        rx.vstack(
            rx.hstack(
                rx.text(title, size="2", weight="medium"),
                rx.spacer(),
                rx.cond(selected, choice_card_check(), rx.fragment()),
                width="100%",
            ),
            rx.text(description, size="1", color=T.TEXT_MUTED),
            spacing="1",
            align_items="start",
            width="100%",
        ),
        selected=selected,
        on_select=S.set_new_template(value),
        padding="0.75rem 1rem",
    )


def _new_menu_dialog() -> rx.Component:
    return rx.dialog.root(
        rx.dialog.trigger(
            rx.button(
                rx.icon("plus", size=T.ICON_SM),
                "Nuevo menú",
                variant="soft",
                size="3",
                min_height=TARGET_MIN,
            ),
        ),
        rx.dialog.content(
            rx.dialog.title("Nuevo menú"),
            rx.dialog.description(
                "Un número tiene un solo menú activo a la vez. Puedes tener varios "
                "guardados y publicar el que toque.",
                size="2",
                color=T.TEXT_MUTED,
            ),
            rx.vstack(
                _field(
                    "Nombre",
                    rx.input(
                        value=S.new_name,
                        on_change=S.set_new_name,
                        placeholder="Ej.: Menú principal",
                        width="100%",
                    ),
                    rx.cond(
                        S.new_error != "",
                        rx.text(S.new_error, size="1", color=T.tone_color("error", 11)),
                        rx.fragment(),
                    ),
                ),
                _template_choice(
                    TEMPLATE_FAST_FOOD,
                    "Con lo que ya sabemos de tu negocio",
                    "Tu nombre, tu dirección y tus productos. Tú completas lo que falte.",
                ),
                _template_choice(TEMPLATE_TELL, TELL_TITLE, TELL_HELP),
                _template_choice(
                    TEMPLATE_EMPTY,
                    "Vacío",
                    "Un solo paso para escribir desde cero.",
                ),
                rx.flex(
                    rx.dialog.close(
                        rx.button(
                            "Cancelar",
                            variant="soft",
                            **T.tone_scheme("neutral"),
                            min_height=TARGET_MIN,
                        ),
                    ),
                    rx.button(
                        "Crear menú",
                        on_click=S.create_new_menu,
                        loading=S.creating,
                        min_height=TARGET_MIN,
                    ),
                    spacing="3",
                    justify="end",
                    width="100%",
                ),
                spacing="3",
                width="100%",
                margin_top="1rem",
            ),
            max_width="30rem",
        ),
        open=S.new_open,
        on_open_change=S.set_new_open,
    )


def _card_button(
    icon: str,
    label: str,
    aria_label: rx.Var[str],
    *,
    busy: rx.Var[bool] | bool = False,
    **props: object,
) -> rx.Component:
    """A card action: ≥ 44 px, named with the menu so a screen reader can tell the
    cards' buttons apart (the visible words lead the name)."""
    return rx.button(
        rx.icon(icon, size=T.ICON_SM),
        label,
        aria_label=aria_label,
        loading=busy,
        size="3",
        min_height=TARGET_MIN,
        **props,
    )


def _confirm(
    trigger: rx.Component,
    title: rx.Var[str],
    text: rx.Var[str] | str,
    yes: str,
    on_yes: rx.EventHandler,
    *extra: rx.Component,
    tone: str = "",
) -> rx.Component:
    """A card's confirmation: Radix moves focus into it (to «Cancelar», the safe
    choice), keeps it there, and gives it back to the button that opened it. `tone`
    "error" is the destructive verb (design system §6.2)."""
    return rx.alert_dialog.root(
        rx.alert_dialog.trigger(trigger),
        rx.alert_dialog.content(
            rx.alert_dialog.title(title),
            rx.alert_dialog.description(text, size="2"),
            *extra,
            rx.flex(
                rx.alert_dialog.cancel(
                    rx.button(
                        CANCEL_BUTTON,
                        variant="soft",
                        size="3",
                        min_height=TARGET_MIN,
                        **T.tone_scheme("neutral"),
                    ),
                ),
                rx.alert_dialog.action(
                    rx.button(
                        yes,
                        on_click=on_yes,
                        size="3",
                        min_height=TARGET_MIN,
                        **(T.tone_scheme(tone) if tone else {}),
                    ),
                ),
                spacing="3",
                margin_top="1rem",
                justify="end",
                wrap="wrap",
            ),
            max_width="28rem",
        ),
    )


def _picker_option(option: PickerOptionVM) -> rx.Component:
    # The status in words inside the option («· Activo en tu WhatsApp»), never a colour.
    # 44 px rows, and a long label wraps (at 375 px) instead of being clipped.
    return rx.select.item(option.label, value=option.value, min_height=TARGET_MIN, height="auto")


def _picker_group(group: PickerGroupVM) -> rx.Component:
    """One menu: its name, then its versions, newest first."""
    return rx.select.group(
        # The menu's name reads as a heading of its versions, not as faint text.
        rx.select.label(group.name, font_weight="500", color=T.TEXT_STRONG),
        rx.foreach(group.options, _picker_option),
    )


def _busy() -> rx.Var[bool]:
    """One write to the number at a time (a card action, a save, a publish, a pause)."""
    return (S.card_busy != "") | S.publishing | S.pausing | S.saving


def _picker_select() -> rx.Component:
    """«Menú y versión» (m-25142807): every menu of the number, each one's versions under
    its name. What is picked is what the editor and the preview show."""
    p = S.picker
    return rx.vstack(
        rx.text(PICKER_LABEL, size="2", weight="medium", aria_hidden="true"),
        rx.select.root(
            rx.select.trigger(
                # The closed select names the menu and the version, and — for the
                # version customers get — its status in words, not by colour alone.
                rx.flex(
                    rx.text(rx.cond(S.pick_pending != "", "Abriendo…", p.trigger_label)),
                    rx.cond(
                        p.is_live_version & (S.pick_pending == ""),
                        signal_pill(p.status_label, p.status_tone),
                        rx.fragment(),
                    ),
                    spacing="2",
                    align="center",
                    wrap="wrap",
                ),
                id=MENU_PICK_ID,
                placeholder=PICKER_LABEL,
                width="100%",
                min_height=TARGET_MIN,
                height="auto",
                padding_y="0.5rem",
                aria_label=PICKER_LABEL,
                # «prueba 2 · Versión 3» wraps at 375 px instead of «…».
                style={
                    "& .rt-SelectTriggerInner": {"white_space": "normal", "text_align": "start"}
                },
            ),
            rx.select.content(rx.foreach(p.groups, _picker_group)),
            value=S.picker_value,
            on_change=S.choose_version,
            disabled=_busy() | S.opening,
            size="3",
        ),
        rx.text(p.help, size="1", color=T.TEXT_MUTED),
        spacing="1",
        width="100%",
        align_items="start",
        min_width="0",
    )


def _publish_version_action() -> rx.Component:
    """A published version that customers do not get: the version's own button
    («Volver a la versión n» on the live menu), behind its confirmation."""
    p = S.picker
    return _confirm(
        _card_button(
            "send",
            p.publish_button,
            p.publish_button,
            busy=(S.card_busy_action == CARD_PUBLISH) & (S.card_busy != ""),
            disabled=_busy() | S.opening | (S.conflict_latest > 0),
            variant="soft",
        ),
        p.publish_title,
        p.publish_confirm,
        PUBLISH_VERSION_YES,
        S.publish_card_version(p.menu_id, p.version_id),
        rx.foreach(
            p.publish_lines,
            lambda line: rx.text(line, size="2", color=T.TEXT_MUTED, margin_top="0.5rem"),
        ),
    )


#: «Publicar en mi WhatsApp» in the card says why it is off, never a silent block.
CARD_PUBLISH_REASON_ID = "whatsapp-menu-card-publish-reason"


def _warn_mark() -> rx.Component:
    """The sign in front of an amber notice that has no box of its own."""
    return rx.icon(
        "triangle-alert", size=T.ICON_SM, color=T.tone_color("warn", 11), flex_shrink="0"
    )


def _publish_draft_action() -> rx.Component:
    """Changes customers do not have yet: the editor's own «Publicar en mi WhatsApp» (its
    confirmation, its `can_publish`). Not in «Más opciones» nor in step 4, where the
    same button already sits right there. Soft: in steps 1 to 3 the filled button is the
    foot's «Siguiente»."""
    blocked = S.publish_block_reason != ""
    return rx.cond(
        S.advanced_open | (S.guided_step == 4),
        rx.fragment(),
        rx.vstack(
            rx.button(
                rx.icon("send", size=T.ICON_SM),
                PUBLISH_BUTTON,
                on_click=S.set_publish_confirm_open(True),
                disabled=~S.can_publish,
                loading=S.publishing,
                variant="soft",
                size="3",
                min_height=TARGET_MIN,
                aria_describedby=rx.cond(blocked, CARD_PUBLISH_REASON_ID, ""),
            ),
            rx.cond(
                blocked & ~S.publishing,
                rx.hstack(
                    _warn_mark(),
                    rx.text(
                        S.publish_block_reason,
                        id=CARD_PUBLISH_REASON_ID,
                        size="1",
                        color=T.tone_color("warn", 11),
                    ),
                    spacing="2",
                    align="start",
                ),
                rx.fragment(),
            ),
            spacing="1",
            align_items="start",
        ),
    )


def _picker_action() -> rx.Component:
    p = S.picker
    return rx.cond(
        S.dirty | (p.is_unpublished & (p.menu_id != "")),
        _publish_draft_action(),
        rx.cond(p.can_publish_version, _publish_version_action(), rx.fragment()),
    )


ANSWERING_SWITCH_ID = "whatsapp-menu-answering"
ANSWERING_HELP_ID = "whatsapp-menu-answering-help"
#: The switch's name comes from its visible label by id: a `<label for>` does not reach
#: the Radix switch button, which then had no accessible name at all.
ANSWERING_LABEL_ID = "whatsapp-menu-answering-label"


def _answering_switch() -> rx.Component:
    """The only pause control: the menu that is live on the number (even when another
    menu is picked — then the help line names it). Off asks first; on is one tap."""
    p = S.picker
    return rx.cond(
        p.has_live,
        rx.hstack(
            rx.switch(
                id=ANSWERING_SWITCH_ID,
                checked=~p.live_paused,
                on_change=S.set_answering,
                disabled=_busy() | S.opening,
                size="3",
                aria_labelledby=ANSWERING_LABEL_ID,
                aria_describedby=ANSWERING_HELP_ID,
                flex_shrink="0",
                margin_top="0.125rem",
            ),
            rx.vstack(
                # One fixed name; the position and the help line say the state.
                rx.text(
                    ANSWERING_LABEL,
                    as_="label",
                    id=ANSWERING_LABEL_ID,
                    html_for=ANSWERING_SWITCH_ID,
                    size="2",
                    weight="medium",
                ),
                rx.text(p.switch_help, id=ANSWERING_HELP_ID, size="1", color=T.TEXT_MUTED),
                spacing="0",
                align_items="start",
                min_width="0",
            ),
            spacing="3",
            align="start",
            min_height=TARGET_MIN,
            width="100%",
        ),
        rx.fragment(),
    )


def _pause_dialog() -> rx.Component:
    return rx.alert_dialog.root(
        rx.alert_dialog.content(
            rx.alert_dialog.title(S.picker.pause_title),
            rx.alert_dialog.description(PAUSE_CONFIRM, size="2"),
            rx.flex(
                rx.alert_dialog.cancel(
                    rx.button(
                        CANCEL_BUTTON,
                        variant="soft",
                        size="3",
                        min_height=TARGET_MIN,
                        **T.tone_scheme("neutral"),
                    ),
                ),
                rx.alert_dialog.action(
                    rx.button(
                        PAUSE_YES,
                        on_click=S.confirm_pause,
                        size="3",
                        min_height=TARGET_MIN,
                    ),
                ),
                spacing="3",
                margin_top="1rem",
                justify="end",
                wrap="wrap",
            ),
            max_width="28rem",
        ),
        open=S.pause_confirm_open,
        on_open_change=S.set_pause_confirm_open,
    )


def _delete_dialog() -> rx.Component:
    """«¿Eliminar este menú?» — opened from «⋯» (a menu item cannot hold the dialog's
    trigger: it unmounts when the menu closes)."""
    p = S.picker
    return rx.alert_dialog.root(
        rx.alert_dialog.content(
            rx.alert_dialog.title(DELETE_TITLE),
            rx.alert_dialog.description(
                rx.text("Se borra ", rx.text.strong(p.name), p.delete_tail, size="2"),
                size="2",
            ),
            rx.text(p.delete_case, size="2", color=T.TEXT_MUTED, margin_top="0.5rem"),
            rx.cond(
                S.dirty,
                rx.text(DELETE_UNSAVED, size="2", color=T.TEXT_MUTED, margin_top="0.5rem"),
                rx.fragment(),
            ),
            rx.text(DELETE_UNDO, size="2", weight="medium", margin_top="0.5rem"),
            rx.flex(
                rx.alert_dialog.cancel(
                    rx.button(
                        CANCEL_BUTTON,
                        variant="soft",
                        size="3",
                        min_height=TARGET_MIN,
                        **T.tone_scheme("neutral"),
                    ),
                ),
                rx.alert_dialog.action(
                    rx.button(
                        DELETE_YES,
                        on_click=S.delete_card(p.menu_id),
                        size="3",
                        min_height=TARGET_MIN,
                        **T.tone_scheme("error"),
                    ),
                ),
                spacing="3",
                margin_top="1rem",
                justify="end",
                wrap="wrap",
            ),
            max_width="28rem",
        ),
        open=S.delete_confirm_open,
        on_open_change=S.set_delete_confirm_open,
    )


#: «Para eliminarlo, primero páusalo.» inside «⋯», tied to the open menu for screen readers.
DELETE_BLOCKED_ID = "whatsapp-menu-delete-blocked"


def _more_menu() -> rx.Component:
    """«⋯» of the menu the editor holds: another version, and «Eliminar este menú» or why it
    cannot go yet."""
    p = S.picker
    return rx.menu.root(
        rx.menu.trigger(
            rx.icon_button(
                rx.icon("ellipsis", size=T.ICON_MD),
                variant="ghost",
                size="3",
                type="button",
                aria_label=p.more_label,
                title=p.more_label,
                min_width=TARGET_MIN,
                min_height=TARGET_MIN,
                disabled=_busy() | S.opening,
                **T.tone_scheme("neutral"),
            ),
        ),
        rx.menu.content(
            rx.menu.item(
                rx.icon("message-square-text", size=T.ICON_SM),
                PROPOSE_ITEM,
                on_click=S.open_proposal,
                min_height=TARGET_MIN,
            ),
            rx.menu.separator(),
            rx.cond(
                p.can_delete,
                rx.menu.item(
                    rx.icon("trash-2", size=T.ICON_SM),
                    DELETE_MENU_ITEM,
                    on_click=S.set_delete_confirm_open(True),
                    min_height=TARGET_MIN,
                    **T.tone_scheme("error"),
                ),
                # m-24986800: never on the menu that answers — a readable line says why
                # (not a greyed-out item); the open menu is described by it.
                rx.text(
                    DELETE_BLOCKED,
                    id=DELETE_BLOCKED_ID,
                    size="2",
                    color=T.TEXT_MUTED,
                    padding="0.5rem 0.75rem",
                ),
            ),
            aria_describedby=rx.cond(p.can_delete, "", DELETE_BLOCKED_ID),
            align="end",
        ),
    )


_DIALOG_BUTTON_WIDTH = rx.breakpoints(initial="100%", md="auto")


def _switch_dialog() -> rx.Component:
    """«¿Cambiar de menú?» / «¿Abrir otra versión?» — only with unsaved changes."""
    return rx.alert_dialog.root(
        rx.alert_dialog.content(
            rx.alert_dialog.title(S.switch_title),
            rx.alert_dialog.description(S.switch_text, size="2"),
            # Phone: stacked full width, save first and «Cancelar» last. From md up the
            # same order reversed into one row, «Cancelar» on the left. DOM order is the
            # phone's, so focus follows what the eye reads first there.
            rx.flex(
                rx.alert_dialog.action(
                    rx.button(
                        S.switch_yes,
                        on_click=S.save_and_switch,
                        size="3",
                        min_height=TARGET_MIN,
                        width=_DIALOG_BUTTON_WIDTH,
                    ),
                ),
                rx.alert_dialog.action(
                    rx.button(
                        S.switch_discard,
                        on_click=S.discard_and_switch,
                        variant="soft",
                        size="3",
                        min_height=TARGET_MIN,
                        width=_DIALOG_BUTTON_WIDTH,
                        **T.tone_scheme("neutral"),
                    ),
                ),
                rx.alert_dialog.cancel(
                    rx.button(
                        CANCEL_BUTTON,
                        variant="soft",
                        size="3",
                        min_height=TARGET_MIN,
                        width=_DIALOG_BUTTON_WIDTH,
                        **T.tone_scheme("neutral"),
                    ),
                ),
                direction=rx.breakpoints(initial="column", md="row-reverse"),
                spacing="3",
                margin_top="1rem",
                # row-reverse: «start» packs the row to the right edge.
                justify="start",
                wrap="wrap",
            ),
            max_width="28rem",
        ),
        open=S.switch_open,
        on_open_change=S.set_switch_open,
    )


def _menus_card() -> rx.Component:
    """«Tu menú de bienvenida» (m-25142807): ONE card, ONE select over every menu and
    version, ONE pause switch. It also carries what the old bar of the open menu did:
    the unsaved-changes tag, «Más opciones»'s publish area and the issues to fix."""
    has_menus = S.menu_cards.length() > 0
    return card(
        rx.vstack(
            # Phone: the title on its own row, the actions right-aligned below it, so
            # «Tu menú de bienvenida» never wraps into three lines; md up, one row.
            rx.flex(
                rx.heading(
                    PICKER_TITLE,
                    size="3",
                    as_="h2",
                    id=MENUS_HEADING_ID,
                    tab_index=-1,
                    scroll_margin_top=_UNDER_HEADER,
                ),
                rx.hstack(
                    _new_menu_dialog(),
                    rx.cond(has_menus & S.has_menu, _more_menu(), rx.fragment()),
                    align="center",
                    justify="end",
                    width=rx.breakpoints(initial="100%", md="auto"),
                ),
                direction=rx.breakpoints(initial="column", md="row"),
                align=rx.breakpoints(initial="stretch", md="center"),
                justify="between",
                gap="0.5rem",
                width="100%",
            ),
            rx.cond(
                has_menus,
                rx.vstack(
                    rx.cond(
                        S.delete_error != "",
                        callout(S.delete_error, "error"),
                        rx.fragment(),
                    ),
                    # The switch sits right of the select; on the phone, its own row.
                    rx.flex(
                        rx.vstack(
                            _picker_select(),
                            _picker_action(),
                            spacing="3",
                            width="100%",
                            align_items="start",
                            min_width="0",
                            flex="1 1 0",
                        ),
                        rx.box(
                            _answering_switch(),
                            width=rx.breakpoints(initial="100%", md="16rem"),
                            flex_shrink="0",
                            padding_top=rx.breakpoints(initial="0", md="1.75rem"),
                        ),
                        direction=rx.breakpoints(initial="column", md="row"),
                        gap="1rem",
                        width="100%",
                        align="start",
                    ),
                    rx.cond(S.dirty, tag(UNSAVED_TAG), rx.fragment()),
                    order_form_offer(),
                    order_form_dialog(),
                    rx.cond(S.advanced_open & S.has_menu, _publish_area(), rx.fragment()),
                    rx.cond(
                        S.has_menu & (S.error_count > 0),
                        callout(S.issues_text, "warn"),
                        rx.fragment(),
                    ),
                    rx.cond(
                        S.has_menu,
                        rx.foreach(S.menu_errors, lambda message: callout(message, "warn")),
                        rx.fragment(),
                    ),
                    _switch_dialog(),
                    _pause_dialog(),
                    _delete_dialog(),
                    spacing="3",
                    width="100%",
                    align_items="start",
                ),
                rx.vstack(
                    rx.text(
                        "Tu menú de bienvenida le muestra al cliente lo que tú escribiste: tu "
                        "saludo, tus preguntas iniciales y tu catálogo para pedir. Para cerrar "
                        "la venta, el chat te llega a ti.",
                        size="2",
                        color=T.TEXT_MUTED,
                    ),
                    empty_state(
                        "list-tree",
                        "Todavía no tienes un menú de bienvenida",
                        "Créalo con lo que ya sabemos de tu negocio y completa lo que falte, o "
                        "empieza desde cero.",
                        # N8 (m-24842961): opens the same «Crear menú» dialog.
                        action=rx.button(
                            rx.icon("plus", size=16),
                            "Crear tu menú de bienvenida",
                            on_click=S.set_new_open(True),
                            variant="soft",
                            size="3",
                            height="auto",
                            padding_y="0.5rem",
                            min_height=TARGET_MIN,
                        ),
                    ),
                    spacing="3",
                    width="100%",
                ),
            ),
            spacing="3",
            width="100%",
            align_items="start",
        ),
        padding="1.25rem 1.5rem",
        id=TOOLBAR_ELEMENT_ID,
        tab_index=-1,  # «Listo, ir a publicar» leaves the focus here
        outline="none",
        scroll_margin_top=T.SCROLL_MARGIN_TOP,
        min_width="0",
    )


# ======================================================================================
# Publishing the open menu
# ======================================================================================


# «Más opciones»: the disabled «Publicar» is described by why it is off and what is missing.
PUBLISH_REASON_ID = "whatsapp-menu-publish-reason"
PUBLISH_DETAIL_ID = "whatsapp-menu-publish-detail"


def _publish_dialog() -> rx.Component:
    """The confirmation of «Publicar en mi WhatsApp»: saves the changes (if any) and
    publishes what the editor shows. Mounted once (`_editor`) and opened from every
    place that offers the button: «Más opciones», step 4's footer, and the card."""
    return rx.alert_dialog.root(
        rx.alert_dialog.content(
            rx.alert_dialog.title(PUBLISH_BUTTON),
            rx.alert_dialog.description(PUBLISH_CONFIRM, size="2"),
            rx.vstack(
                rx.vstack(
                    rx.foreach(
                        S.publish_confirm_lines,
                        lambda line: rx.text(line, size="2", color=T.TEXT_MUTED),
                    ),
                    spacing="1",
                    align_items="start",
                ),
                rx.cond(S.has_loose_form, callout(LOOSE_FORM, "warn", live=False), rx.fragment()),
                spacing="3",
                align_items="start",
                margin_top="0.5rem",
            ),
            rx.flex(
                rx.alert_dialog.cancel(
                    rx.button(
                        "Cancelar",
                        variant="soft",
                        size="3",
                        **T.tone_scheme("neutral"),
                        min_height=TARGET_MIN,
                    ),
                ),
                rx.alert_dialog.action(
                    rx.button(
                        PUBLISH_CONFIRM_BUTTON,
                        on_click=S.publish_current,
                        size="3",
                        min_height=TARGET_MIN,
                    ),
                ),
                spacing="3",
                margin_top="1rem",
                justify="end",
                wrap="wrap",
            ),
            max_width="28rem",
        ),
        open=S.publish_confirm_open,
        on_open_change=S.set_publish_confirm_open,
    )


def _actions() -> rx.Component:
    return rx.flex(
        rx.button(
            rx.icon("send", size=T.ICON_SM),
            PUBLISH_BUTTON,
            on_click=S.set_publish_confirm_open(True),
            display=rx.cond(S.advanced_open, "inline-flex", "none"),
            disabled=~S.can_publish,
            loading=S.publishing,
            size="3",
            aria_describedby=rx.cond(
                S.publish_block_reason != "",
                f"{PUBLISH_REASON_ID} {PUBLISH_DETAIL_ID}",
                "",
            ),
            min_height=TARGET_MIN,
        ),
        rx.button(
            rx.icon("play", size=T.ICON_SM),
            "Probar el menú",
            on_click=rx.scroll_to(PREVIEW_ELEMENT_ID),
            variant="soft",
            size="3",
            display=rx.breakpoints(initial="inline-flex", lg="none"),
            min_height=TARGET_MIN,
        ),
        rx.button(
            rx.icon("save", size=T.ICON_SM),
            SAVE_ONLY_BUTTON,
            on_click=S.save_current_version,
            disabled=~S.can_save | S.publishing | (S.card_busy != ""),
            loading=S.saving & ~S.publishing,
            variant="soft",
            size="3",
            **T.tone_scheme("neutral"),
            min_height=TARGET_MIN,
        ),
        # In «Más opciones» the main button says why it is off, never a silent block.
        rx.cond(
            S.advanced_open & (S.publish_block_reason != "") & ~S.publishing,
            rx.hstack(
                _warn_mark(),
                rx.vstack(
                    rx.text(
                        S.publish_block_reason,
                        id=PUBLISH_REASON_ID,
                        size="1",
                        color=T.tone_color("warn", 11),
                    ),
                    rx.text(
                        S.publish_block_detail,
                        id=PUBLISH_DETAIL_ID,
                        size="1",
                        color=T.tone_color("warn", 11),
                        display=rx.cond(S.publish_block_detail != "", "block", "none"),
                    ),
                    spacing="1",
                    align_items="start",
                ),
                spacing="2",
                align="start",
            ),
            rx.fragment(),
        ),
        spacing="2",
        wrap="wrap",
        align="center",
        width="100%",
    )


def _next_step() -> rx.Component:
    """Guide N3: after publishing, «listo» and the next job — the QR for the counter —
    with the button to it and a grey one to go back to the editor."""
    return rx.vstack(
        rx.hstack(
            rx.icon("circle-check", size=T.ICON_MD, color=T.tone_color("ok", 11)),
            rx.text(
                "Listo: tu menú de bienvenida ya está activo en WhatsApp.",
                size="2",
                weight="medium",
            ),
            spacing="2",
            align="center",
        ),
        rx.text(NEXT_STEP_QR, size="2"),
        rx.text(
            "Tus clientes lo escanean, te escriben y les responde este menú.",
            size="1",
            color=T.TEXT_MUTED,
        ),
        rx.flex(
            rx.button(
                rx.icon("qr-code", size=T.ICON_SM),
                "Crear mi código QR",
                on_click=WhatsAppState.select_tab(TAB_QR),
                size="3",
                min_height=TARGET_MIN,
            ),
            rx.button(
                "Seguir editando",
                on_click=S.dismiss_next_step,
                variant="soft",
                size="3",
                **T.tone_scheme("neutral"),
                min_height=TARGET_MIN,
            ),
            spacing="2",
            wrap="wrap",
        ),
        spacing="2",
        align_items="start",
        width="100%",
        padding="0.75rem 1rem",
        border=T.BORDER,
        border_radius=T.RADIUS_CONTROL,
        background=T.tone_color("ok", 2),
    )


def _published_but_paused() -> rx.Component:
    """Published while paused: the pause stays, so «listo» would be false. Say so, and
    offer the resume first (the same handler as the switch)."""
    return rx.vstack(
        callout(PUBLISHED_BUT_PAUSED, "warn"),
        rx.flex(
            rx.button(
                rx.icon("play", size=T.ICON_SM),
                RESUME_BUTTON,
                on_click=S.toggle_pause(False),
                loading=S.pausing,
                size="3",
                min_height=TARGET_MIN,
            ),
            rx.button(
                "Seguir editando",
                on_click=S.dismiss_next_step,
                variant="soft",
                size="3",
                **T.tone_scheme("neutral"),
                min_height=TARGET_MIN,
            ),
            spacing="2",
            wrap="wrap",
        ),
        spacing="2",
        align_items="start",
        width="100%",
    )


def _publish_area() -> rx.Component:
    """«Publicar en mi WhatsApp» and friends, or — right after publishing — «listo» and
    the next step. Lives in step 4, or in «Tu menú de bienvenida» while «Más opciones
    (avanzado)» is open."""
    return rx.cond(
        S.just_published,
        rx.cond(S.menu.is_paused, _published_but_paused(), _next_step()),
        _actions(),
    )


# ======================================================================================
# Entrada
# ======================================================================================


def _way_in_panel(index: rx.Var[int], narrow: bool) -> dict[str, Any]:
    """In the panel of the map: the row of the way in tapped comes into view."""
    if not narrow:
        return {}
    return {"id": f"{WAY_ROW_ID}{index}", "class_name": "q-map-way", "scroll_margin_bottom": "2rem"}


def _way_row(
    text: rx.Component, node: rx.Component, remove: rx.Component, narrow: bool
) -> rx.Component:
    """What the customer writes or taps, where it leads and its «Quitar»: in one row or, `narrow`,
    with where it leads under them."""
    if narrow:
        return rx.vstack(
            rx.hstack(text, remove, spacing="2", width="100%", align="center"),
            node,
            spacing="2",
            width="100%",
        )
    return rx.hstack(
        text, rx.box(node, width="100%"), remove, spacing="2", width="100%", align="center"
    )


def _keyword_row(row: KeywordForm, index: rx.Var[int], narrow: bool = False) -> rx.Component:
    return rx.vstack(
        _way_row(
            rx.input(
                value=row.word,
                on_change=lambda v: S.set_entry_row("keywords", index, "word", v),
                placeholder="Ej.: menú",
                width="100%",
            ),
            _node_select(row.node, lambda v: S.set_entry_row("keywords", index, "node", v)),
            _icon_button("trash-2", "Quitar palabra", S.remove_entry_row("keywords", index)),
            narrow,
        ),
        _err(row.errors, "word"),
        _err(row.errors, "node"),
        spacing="1",
        width="100%",
        **_way_in_panel(index, narrow),
    )


def _ice_breaker_row(row: IceBreakerForm, index: rx.Var[int], narrow: bool = False) -> rx.Component:
    return rx.vstack(
        _way_row(
            rx.input(
                value=row.text,
                on_change=lambda v: S.set_entry_row("ice_breakers", index, "text", v),
                placeholder="Ej.: Ver menú",
                width="100%",
            ),
            _node_select(row.node, lambda v: S.set_entry_row("ice_breakers", index, "node", v)),
            _icon_button("trash-2", "Quitar pregunta", S.remove_entry_row("ice_breakers", index)),
            narrow,
        ),
        _err(row.errors, "text"),
        _err(row.errors, "node"),
        spacing="1",
        width="100%",
        **_way_in_panel(index, narrow),
    )


def _command_row(row: CommandForm, index: rx.Var[int], narrow: bool = False) -> rx.Component:
    return rx.vstack(
        rx.grid(
            rx.hstack(
                mono("/", color=T.TEXT_MUTED),
                rx.input(
                    value=row.name,
                    on_change=lambda v: S.set_entry_row("commands", index, "name", v),
                    placeholder="menu",
                    width="100%",
                ),
                spacing="1",
                align="center",
                width="100%",
            ),
            rx.input(
                value=row.hint,
                on_change=lambda v: S.set_entry_row("commands", index, "hint", v),
                placeholder="Qué hace (lo ve el cliente)",
                width="100%",
            ),
            rx.hstack(
                rx.box(
                    _node_select(row.node, lambda v: S.set_entry_row("commands", index, "node", v)),
                    width="100%",
                ),
                _icon_button("trash-2", "Quitar comando", S.remove_entry_row("commands", index)),
                spacing="2",
                align="center",
                width="100%",
            ),
            columns="1" if narrow else rx.breakpoints(initial="1", md="3"),
            spacing="2",
            width="100%",
        ),
        _err(row.errors, "name"),
        _err(row.errors, "hint"),
        _err(row.errors, "node"),
        spacing="1",
        width="100%",
        **_way_in_panel(index, narrow),
    )


def _add_row_button(label: str, table: str, disabled: rx.Var[bool] | bool = False) -> rx.Component:
    return rx.button(
        rx.icon("plus", size=T.ICON_SM),
        label,
        on_click=S.add_entry_row(table),
        disabled=disabled,
        variant="ghost",
        size="1",
        min_height=TARGET_MIN,
    )


def _start_fields(rows: str = "2") -> list[rx.Component]:
    return [
        _field(
            "Bienvenida",
            rx.text_area(
                value=S.welcome,
                on_change=S.set_welcome,
                placeholder="Ej.: ¡Hola! Soy el asistente de tu negocio.",
                width="100%",
                rows=rows,
            ),
            _err(S.entry_errors, "welcome"),
            _hint("Se envía antes del paso inicial en el primer mensaje de cada cliente."),
        ),
        rx.el.label(
            rx.hstack(
                rx.switch(
                    checked=S.on_first_message,
                    on_change=S.set_on_first_message,
                    size="2",
                    aria_label="Responder al primer mensaje",
                ),
                rx.text("Responder al primer mensaje", size="2", weight="medium"),
                class_name="q-tap-phone",
                spacing="3",
                align="center",
            ),
            display="contents",
            cursor="pointer",
        ),
    ]


def _start_node_field() -> rx.Component:
    return _field(
        "Paso inicial",
        _node_select(S.start_node, S.set_start_node),
        _err(S.entry_errors, "start_node"),
    )


def _fallback_field() -> rx.Component:
    return _field(
        FALLBACK_FIELD,
        _node_select(
            S.fallback_node,
            S.set_fallback_node,
            none_label="Pasar a una persona (mensaje de Qualify)",
            handoffs_only=True,
        ),
        _err(S.entry_errors, "fallback_node"),
    )


def _ways_title(title: str, *extra: rx.Component, narrow: bool) -> rx.Component:
    """`narrow`: the panel of the map already has the title."""
    if narrow:
        return rx.hstack(*extra, width="100%", align="center", justify="between")
    return _section_title(title, *extra)


def _keyword_fields(narrow: bool = False) -> list[rx.Component]:
    return [
        _ways_title(
            ENTRY_TITLES[ENTRY_KEYWORD],
            _add_row_button("Agregar palabra", "keywords"),
            narrow=narrow,
        ),
        _hint(
            "Si el cliente escribe la palabra (sin importar tildes ni mayúsculas), salta al paso."
        ),
        rx.foreach(S.keywords, lambda row, i: _keyword_row(row, i, narrow)),
        _err(S.entry_errors, "keywords"),
    ]


def _ice_breaker_fields(narrow: bool = False) -> list[rx.Component]:
    return [
        _ways_title(
            # m-25017861 (D5): one name in both channels, with the same line.
            STARTER_QUESTIONS_TITLE,
            rx.text(S.ice_breaker_count, size="1", color=T.TEXT_MUTED, class_name="q-nums"),
            _add_row_button("Agregar pregunta", "ice_breakers", S.ice_breakers_full),
            narrow=narrow,
        ),
        _hint(f"{STARTER_QUESTIONS_LINE}. Hasta 4, de máximo 80 caracteres y sin emojis."),
        rx.foreach(S.ice_breakers, lambda row, i: _ice_breaker_row(row, i, narrow)),
        _err(S.entry_errors, "ice_breakers"),
    ]


def _command_fields(narrow: bool = False) -> list[rx.Component]:
    return [
        _ways_title(
            ENTRY_TITLES[ENTRY_COMMAND],
            rx.text(S.command_count, size="1", color=T.TEXT_MUTED, class_name="q-nums"),
            _add_row_button("Agregar comando", "commands", S.commands_full),
            narrow=narrow,
        ),
        _hint("Hasta 30. El cliente escribe «/» y elige; la descripción es lo que ve."),
        rx.foreach(S.commands, lambda row, i: _command_row(row, i, narrow)),
        _err(S.entry_errors, "commands"),
    ]


def _entry_group() -> rx.Component:
    """The ways in of the kind tapped on the map, in its panel. The list has them all together, in
    `_entry_card`."""
    groups = {
        ENTRY_START: [
            *_start_fields(rows="4"),
            _start_node_field(),
            _err(S.entry_errors, "_entry"),
        ],
        ENTRY_KEYWORD: _keyword_fields(narrow=True),
        ENTRY_ICE_BREAKER: _ice_breaker_fields(narrow=True),
        ENTRY_COMMAND: _command_fields(narrow=True),
        ENTRY_FALLBACK: [_fallback_field()],
    }
    return card(
        rx.match(
            S.map_entry_kind,
            *[
                (kind, rx.vstack(*fields, spacing="3", width="100%", align_items="start"))
                for kind, fields in groups.items()
            ],
            rx.fragment(),
        ),
        padding="1rem",
    )


def _entry_card() -> rx.Component:
    return card(
        rx.vstack(
            _section_title("Entrada", heading_id=ENTRY_CARD_ID),
            rx.text(
                "Cómo empieza la conversación. Las preguntas iniciales y los comandos también "
                "se publican en WhatsApp: el cliente los ve al abrir el chat.",
                size="2",
                color=T.TEXT_MUTED,
            ),
            *_start_fields(),
            rx.grid(
                _start_node_field(),
                _fallback_field(),
                columns=rx.breakpoints(initial="1", md="2"),
                spacing="3",
                width="100%",
            ),
            _err(S.entry_errors, "_entry"),
            rx.divider(),
            *_keyword_fields(),
            rx.divider(),
            *_ice_breaker_fields(),
            rx.divider(),
            *_command_fields(),
            spacing="3",
            width="100%",
            align_items="start",
        ),
        padding="1.25rem 1.5rem",
    )


# ======================================================================================
# Pasos
# ======================================================================================


def _line(text: rx.Var[str], *, warn: bool = False, back: bool = False) -> rx.Component:
    """One line of a step, nothing when empty. `back` draws the «↩», hidden from readers."""
    return rx.cond(
        text != "",
        rx.text(
            rx.text.span("↩ ", aria_hidden="true") if back else rx.fragment(),
            text,
            size="1",
            color=T.tone_color("warn", 11) if warn else T.TEXT_MUTED,
            text_align="left",
            overflow_wrap="anywhere",
        ),
        rx.fragment(),
    )


def _step_row(node: NodeForm, index: rx.Var[int]) -> rx.Component:
    selected = index == S.selected_node
    lines = S.step_lines[index]
    row = rx.hstack(
        choice_card(
            rx.vstack(
                rx.hstack(
                    rx.text(node.label, size="2", weight="medium"),
                    rx.cond(
                        node.node_id == S.start_node,
                        tag(START_STEP),
                        rx.fragment(),
                    ),
                    spacing="2",
                    align="center",
                    wrap="wrap",
                ),
                _line(lines.kind_line),
                _line(lines.leads_to),
                _line(lines.returns, back=True),
                _line(lines.comes_from),
                _line(lines.broken, warn=True),
                rx.cond(node.kind == KIND_FLOW, _line(S.order_form_status.text), rx.fragment()),
                rx.cond(
                    node.has_issue | ((node.kind == KIND_FLOW) & S.order_form_status.warns),
                    signal_pill("Revisar", "warn"),
                    rx.fragment(),
                ),
                spacing="1",
                align_items="start",
                width="100%",
            ),
            selected=selected,
            on_select=S.select_node(index),
            padding="0.5rem 0.75rem",
            flex="1",
            min_width="0",
        ),
        _icon_button("trash-2", "Quitar paso", S.remove_node(index)),
        spacing="1",
        align="center",
        width="100%",
    )
    return rx.vstack(
        row,
        rx.cond(lines.is_loose & ~lines.is_unused, _loose_notice(node, index), rx.fragment()),
        spacing="0",
        width="100%",
    )


def _loose_notice(node: NodeForm, index: rx.Var[int]) -> rx.Component:
    """What to do with a step no new customer gets to. A form is connected, not removed."""
    return rx.cond(
        S.step_lines[index].is_loose_form,
        rx.vstack(
            rx.cond(
                S.order_form_ready,
                rx.vstack(
                    rx.cond(  # else the row says it
                        S.order_form_status.says_loose,
                        rx.fragment(),
                        rx.text(LOOSE_FORM, size="1", color=T.TEXT_MUTED),
                    ),
                    loose_form_action(node.has_issue),
                    spacing="1",
                    align_items="start",
                ),
                form_button(),  # the row says how the form is
            ),
            padding_left="0.75rem",
            padding_top="0.5rem",
            width="100%",
            align_items="start",
        ),
        rx.vstack(
            rx.cond(
                S.step_lines[index].is_spare_form,
                rx.text(FORM_SPARE, size="1", color=T.TEXT_MUTED),
                rx.text(LOOSE_STEP, size="1", color=T.TEXT_MUTED),
            ),
            rx.cond(
                S.step_lines[index].can_remove & S.published_step_ids.contains(node.node_id),
                rx.text(LOOSE_PUBLISHED, size="1", color=T.TEXT_MUTED),
                rx.fragment(),
            ),
            rx.cond(
                S.step_lines[index].can_remove,
                rx.button(
                    "Quitar",
                    on_click=S.remove_node(index),
                    variant="ghost",
                    size="3",
                    min_height=TARGET_MIN,
                    **T.tone_scheme("neutral"),
                ),
                rx.fragment(),
            ),
            spacing="1",
            align_items="start",
            padding_left="0.75rem",
        ),
    )


def _step_route() -> rx.Component:
    """The open step's route with every name, and what the engine adds."""
    lines = S.step_lines[S.selected_node]
    return rx.vstack(
        _line(lines.all_leads_to),
        _line(lines.all_returns, back=True),
        _line(lines.ending),
        _line(lines.all_comes_from),
        _line(lines.broken, warn=True),
        _line(lines.unused_note),
        rx.foreach(lines.notes, _hint),
        spacing="1",
        width="100%",
        align_items="start",
    )


def _add_step_menu() -> rx.Component:
    return rx.menu.root(
        rx.menu.trigger(
            rx.button(
                rx.icon("plus", size=T.ICON_SM),
                "Agregar paso",
                rx.icon("chevron-down", size=T.ICON_SM),
                variant="soft",
                size="1",
                min_height=TARGET_MIN,
            ),
        ),
        rx.menu.content(
            *[
                rx.menu.item(kind_label(kind, label), on_click=S.add_node(kind))
                for kind, label in NODE_KINDS
            ]
        ),
    )


def _flow_fields() -> rx.Component:
    """«Formulario de pedido»: the button text, what happens next, and the form's state."""
    node = S.selected
    return rx.vstack(
        _field(
            "Texto del botón",
            rx.input(
                value=node.button_label,
                on_change=lambda v: S.set_node_field("button_label", v),
                placeholder="Ej.: Hacer pedido",
                width="100%",
            ),
            rx.hstack(
                _hint("Sin emojis: WhatsApp no los admite en este botón."),
                rx.spacer(),
                rx.text(S.selected_cta_count, size="1", color=T.TEXT_MUTED, class_name="q-nums"),
                width="100%",
            ),
            _err(node.errors, "button_label"),
        ),
        form_status(),
        ordering_notes(),
        spacing="3",
        width="100%",
        align_items="start",
    )


def _node_input(label: str, field: str, value: rx.Var[str], placeholder: str = "") -> rx.Component:
    return _field(
        label,
        rx.input(
            value=value,
            on_change=lambda v: S.set_node_field(field, v),
            placeholder=placeholder,
            width="100%",
        ),
        _err(S.selected.errors, field),
    )


def _node_ref(
    label: str, field: str, value: rx.Var[str], none_label: str | None = None
) -> rx.Component:
    return _field(
        label,
        _node_select(value, lambda v: S.set_node_field(field, v), none_label=none_label),
        exit_note(field.removesuffix("_next")),  # «confirm_next» holds the exit «confirm»
        _err(S.selected.errors, field),
    )


def _option_row(option: OptionForm, index: rx.Var[int]) -> rx.Component:
    is_list = S.selected.kind == KIND_LIST
    return card(
        rx.vstack(
            rx.grid(
                rx.cond(
                    is_list,
                    _field(
                        "Sección",
                        rx.input(
                            value=option.section,
                            on_change=lambda v: S.set_option_field(index, "section", v),
                            width="100%",
                        ),
                        _err(option.errors, "section"),
                    ),
                    rx.fragment(),
                ),
                _field(
                    rx.cond(is_list, "Título de la fila", "Texto del botón"),
                    rx.input(
                        value=option.label,
                        on_change=lambda v: S.set_option_field(index, "label", v),
                        width="100%",
                    ),
                    _err(option.errors, "label"),
                ),
                rx.cond(
                    is_list,
                    _field(
                        "Descripción (opcional)",
                        rx.input(
                            value=option.description,
                            on_change=lambda v: S.set_option_field(index, "description", v),
                            width="100%",
                        ),
                        _err(option.errors, "description"),
                    ),
                    rx.fragment(),
                ),
                _field(
                    "Lleva a",
                    _node_select(option.next, lambda v: S.set_option_field(index, "next", v)),
                    exit_note(option.option_id),
                    _err(option.errors, "next"),
                ),
                columns=rx.breakpoints(initial="1", md="2"),
                spacing="2",
                width="100%",
            ),
            rx.hstack(
                rx.spacer(),
                _icon_button("chevron-up", "Subir", S.move_option(index, -1)),
                _icon_button("chevron-down", "Bajar", S.move_option(index, 1)),
                _icon_button("trash-2", "Quitar opción", S.remove_option(index)),
                spacing="1",
                width="100%",
            ),
            spacing="2",
            width="100%",
        ),
        padding="0.75rem 1rem",
    )


def _options_editor() -> rx.Component:
    node = S.selected
    return rx.vstack(
        rx.hstack(
            rx.text(
                rx.cond(node.kind == KIND_LIST, "Filas de la lista", "Botones"),
                size="2",
                weight="medium",
            ),
            rx.text(
                rx.cond(node.kind == KIND_LIST, "hasta 10", "hasta 3"),
                size="1",
                color=T.TEXT_MUTED,
            ),
            rx.spacer(),
            rx.button(
                rx.icon("plus", size=T.ICON_SM),
                "Agregar opción",
                on_click=S.add_option,
                disabled=S.options_full,
                variant="ghost",
                size="1",
                min_height=TARGET_MIN,
            ),
            width="100%",
            align="center",
        ),
        _err(node.errors, "options"),
        rx.foreach(node.options, _option_row),
        # Button ids are generated; a clash (only from an old hand-made menu) shows here.
        rx.foreach(
            node.options,
            lambda option: _err(option.errors, "option_id"),
        ),
        spacing="2",
        width="100%",
    )


def _header_footer() -> rx.Component:
    node = S.selected
    return rx.grid(
        _node_input("Encabezado (opcional)", "header", node.header),
        _node_input("Pie (opcional)", "footer", node.footer),
        columns=rx.breakpoints(initial="1", md="2"),
        spacing="3",
        width="100%",
    )


def _kind_fields() -> rx.Component:
    node = S.selected
    two = rx.breakpoints(initial="1", md="2")
    return rx.match(
        node.kind,
        (KIND_TEXT, _node_ref("Después", "next", node.next, none_label="Termina aquí")),
        (KIND_BUTTONS, rx.vstack(_header_footer(), _options_editor(), spacing="3", width="100%")),
        (
            KIND_LIST,
            rx.vstack(
                _header_footer(),
                _node_input("Botón que abre la lista", "button_label", node.button_label),
                _options_editor(),
                spacing="3",
                width="100%",
            ),
        ),
        (
            KIND_PRODUCTS,
            rx.vstack(
                rx.text(
                    "Las filas salen solas del catálogo de la marca (una sección por "
                    "categoría). Elegir un producto lo suma al pedido.",
                    size="1",
                    color=T.TEXT_MUTED,
                ),
                _header_footer(),
                rx.grid(
                    _node_input("Botón que abre la lista", "button_label", node.button_label),
                    _node_input("Fila «ver más»", "more_label", node.more_label),
                    _node_input("Filas por mensaje (2 a 10)", "page_size", node.page_size),
                    _node_ref("Después de elegir", "next_after_pick", node.next_after_pick),
                    columns=two,
                    spacing="3",
                    width="100%",
                ),
                _field(
                    "Si no hay productos",
                    rx.text_area(
                        value=node.empty_body,
                        on_change=lambda v: S.set_node_field("empty_body", v),
                        width="100%",
                        rows="2",
                    ),
                    _err(node.errors, "empty_body"),
                ),
                spacing="3",
                width="100%",
            ),
        ),
        (
            KIND_ORDER_SUMMARY,
            rx.vstack(
                rx.text(
                    "Muestra las líneas del pedido y tres botones fijos. «Confirmar» debe "
                    "terminar en «Pasar a una persona»: un pedido siempre lo cierra alguien "
                    "del equipo.",
                    size="1",
                    color=T.TEXT_MUTED,
                ),
                rx.grid(
                    _node_input("Botón confirmar", "confirm_label", node.confirm_label),
                    _node_ref("Confirmar lleva a", "confirm_next", node.confirm_next),
                    _node_input("Botón agregar", "add_more_label", node.add_more_label),
                    _node_ref("Agregar lleva a", "add_more_next", node.add_more_next),
                    _node_input("Botón cancelar", "cancel_label", node.cancel_label),
                    _node_ref("Cancelar lleva a", "cancel_next", node.cancel_next),
                    columns=two,
                    spacing="3",
                    width="100%",
                ),
                _node_input("Si el pedido está vacío", "empty_line", node.empty_line),
                ordering_notes(),
                spacing="3",
                width="100%",
            ),
        ),
        (
            KIND_COLLECT,
            rx.vstack(
                rx.grid(
                    _field(
                        "Qué dato pide",
                        rx.select.root(
                            rx.select.trigger(width="100%", min_height=TARGET_MIN),
                            rx.select.content(
                                *[rx.select.item(lbl, value=key) for key, lbl in COLLECT_FIELDS]
                            ),
                            value=node.field_name,
                            on_change=lambda v: S.set_node_field("field_name", v),
                        ),
                        _err(node.errors, "field_name"),
                    ),
                    _field(
                        "Qué se acepta",
                        rx.select.root(
                            rx.select.trigger(width="100%", min_height=TARGET_MIN),
                            rx.select.content(
                                *[
                                    rx.select.item(lbl, value=key)
                                    for key, lbl in COLLECT_VALIDATIONS
                                ]
                            ),
                            value=node.validation,
                            on_change=lambda v: S.set_node_field("validation", v),
                        ),
                        _err(node.errors, "validation"),
                    ),
                    columns=two,
                    spacing="3",
                    width="100%",
                ),
                rx.cond(
                    node.validation == "yes_no",
                    rx.grid(
                        _node_input("Botón sí", "yes_label", node.yes_label),
                        _node_input("Botón no", "no_label", node.no_label),
                        columns=two,
                        spacing="3",
                        width="100%",
                    ),
                    rx.fragment(),
                ),
                _node_input("Si la respuesta no sirve", "error_message", node.error_message),
                _node_ref("Después", "next", node.next),
                spacing="3",
                width="100%",
            ),
        ),
        (KIND_FLOW, _flow_fields()),
        (
            KIND_HANDOFF,
            _field(
                "Por qué te pasa el chat (lo ves en Chats)",
                rx.select.root(
                    rx.select.trigger(width="100%", min_height=TARGET_MIN),
                    rx.select.content(
                        *[rx.select.item(lbl, value=key) for key, lbl in HANDOFF_REASONS]
                    ),
                    value=node.reason,
                    on_change=lambda v: S.set_node_field("reason", v),
                ),
                _err(node.errors, "reason"),
            ),
        ),
        rx.fragment(),
    )


def _step_detail(*, narrow: bool = False) -> rx.Component:
    """The open step. `narrow`: the right column of the map, one field per row."""
    node = S.selected
    return card(
        rx.vstack(
            rx.grid(
                _node_input("Nombre del paso", "title", node.title),
                _field(
                    "Tipo",
                    rx.select.root(
                        rx.select.trigger(width="100%", min_height=TARGET_MIN),
                        # m-25362556 UX: the plain name here; «Agregar paso» says what is missing.
                        rx.select.content(
                            *[rx.select.item(label, value=kind) for kind, label in NODE_KINDS]
                        ),
                        value=node.kind,
                        on_change=S.set_node_kind,
                    ),
                ),
                columns="1" if narrow else rx.breakpoints(initial="1", md="2"),
                spacing="3",
                width="100%",
            ),
            _hint("Solo lo ves tú. Cambiarlo no cambia nada en tu WhatsApp."),
            _step_route(),
            _err(node.errors, "node_id"),
            _err(node.errors, "_node"),
            _field(
                rx.match(
                    node.kind,
                    (KIND_COLLECT, "Pregunta"),
                    (KIND_HANDOFF, "Mensaje antes de pasar a una persona"),
                    (KIND_ORDER_SUMMARY, "Texto bajo el pedido (incluye {total})"),
                    "Texto del mensaje",
                ),
                rx.text_area(
                    value=node.body,
                    on_change=lambda v: S.set_node_field("body", v),
                    width="100%",
                    rows="3",
                ),
                note(S.selected_orders.person_note),
                _err(node.errors, "body"),
            ),
            _kind_fields(),
            spacing="3",
            width="100%",
            align_items="start",
        ),
        padding="1rem 1.25rem",
    )


def _undo_key() -> rx.Component:
    return rx.box(
        rx.el.button(id=UNDO_KEY_ID, type="button", on_click=S.undo_change(0, False)),
        display="none",
        on_mount=rx.call_script(_UNDO_KEY_ARM),
        on_unmount=rx.call_script(_UNDO_KEY_DISARM),
    )


def _undo_button() -> rx.Component:
    return rx.button(
        rx.icon("undo-2", size=T.ICON_SM),
        UNDO_LABEL,
        on_click=S.undo_change(0, False),
        # Not the native `disabled`: it would drop the focus after the last undo.
        aria_disabled=rx.cond(S.can_undo, "false", "true"),
        class_name=rx.cond(S.can_undo, "", "q-button-off"),
        variant="soft",
        size="1",
        min_height=TARGET_MIN,
        **T.tone_scheme("neutral"),
    )


def _steps_card() -> rx.Component:
    whole = S.map_shown & ~S.map_broken  # under `lg` the map takes the whole view
    return card(
        rx.vstack(
            # Two buttons do not fit beside the title on a phone: they go below, together.
            _section_title(
                rx.cond(S.map_shown, MAP_TITLE, "Pasos"),
                view_switch(),
                rx.hstack(
                    _undo_button(),
                    _add_step_menu(),
                    display=rx.breakpoints(initial=rx.cond(whole, "none", "flex"), lg="flex"),
                ),
                # With «¿Qué quieres cambiar?» a phone changes the menu from its map too.
                rx.cond(
                    whole & S.map_ai_on,
                    rx.box(_undo_button(), display=rx.breakpoints(initial="block", lg="none")),
                    rx.fragment(),
                ),
                heading_id=STEPS_CARD_ID,
                wrap="wrap",
                # The page's header, which has it, is not behind the map there.
                before=rx.cond(
                    whole,
                    rx.box(back_from_map(), display=rx.breakpoints(initial="block", lg="none")),
                    rx.fragment(),
                ),
            ),
            rx.cond(S.map_shown, menu_map(), rx.fragment()),
            rx.cond(~S.map_shown | S.map_broken, _steps_list(), rx.fragment()),
            spacing="3",
            width="100%",
            align_items="start",
        ),
        padding="1.25rem 1.5rem",
        class_name=rx.cond(whole, f"q-card {MAP_VIEW_CLASS}", "q-card"),
    )


def _steps_list() -> rx.Component:
    return rx.vstack(
        rx.text(
            "Cada paso es un mensaje: texto, botones, una lista, el catálogo, el resumen "
            "del pedido, una pregunta, un formulario de pedido o pasar a una persona. "
            "Elige uno para editarlo.",
            size="2",
            color=T.TEXT_MUTED,
        ),
        rx.cond(
            S.unused_steps_notice != "",
            rx.text(S.unused_steps_notice, size="2", color=T.TEXT_MUTED),
            rx.fragment(),
        ),
        rx.grid(
            rx.vstack(
                rx.foreach(S.nodes, _step_row),
                spacing="1",
                width="100%",
            ),
            rx.cond(S.has_selected, _step_detail(), rx.fragment()),
            grid_template_columns=rx.breakpoints(
                initial="minmax(0, 1fr)", md="minmax(0, 15rem) minmax(0, 1fr)"
            ),
            gap="1rem",
            width="100%",
            align_items="start",
        ),
        spacing="3",
        width="100%",
        align_items="start",
    )


# ======================================================================================
# Phone preview
# ======================================================================================


def _choice_button(choice: PreviewChoiceVM) -> rx.Component:
    return rx.button(
        choice.title,
        on_click=S.preview_choose(choice.reply_kind, choice.reply_id, choice.title),
        disabled=S.preview_paused,
        variant="soft",
        size="1",
        width="100%",
        class_name="q-tap-phone",
    )


def _list_row(choice: PreviewChoiceVM) -> rx.Component:
    return rx.vstack(
        rx.cond(
            choice.section != "",
            rx.text(
                choice.section, size="1", weight="medium", color=T.TEXT_MUTED, padding_top="0.25rem"
            ),
            rx.fragment(),
        ),
        rx.button(
            rx.vstack(
                rx.text(choice.title, size="2"),
                rx.cond(
                    choice.description != "",
                    rx.text(choice.description, size="1", color=T.TEXT_MUTED),
                    rx.fragment(),
                ),
                spacing="0",
                align_items="start",
                width="100%",
            ),
            on_click=S.preview_choose(choice.reply_kind, choice.reply_id, choice.title),
            disabled=S.preview_paused,
            variant="ghost",
            size="1",
            width="100%",
            height="auto",
            padding_y="0.35rem",
            justify_content="start",
            class_name="q-tap-phone",
            **T.tone_scheme("neutral"),
        ),
        spacing="0",
        width="100%",
        align_items="start",
    )


def _bubble(message: PreviewMessageVM) -> rx.Component:
    text = rx.text(message.text, size="2", white_space="pre-line")
    out = chat_bubble(
        text,
        rx.cond(
            message.choices.length() > 0,
            rx.cond(
                message.is_list,
                rx.vstack(
                    rx.hstack(
                        rx.icon("list", size=T.ICON_SM),
                        rx.text(message.list_label, size="1", weight="medium"),
                        spacing="1",
                        align="center",
                        padding_top="0.5rem",
                    ),
                    rx.foreach(message.choices, _list_row),
                    spacing="0",
                    width="100%",
                ),
                rx.vstack(
                    rx.foreach(message.choices, _choice_button),
                    spacing="1",
                    width="100%",
                    padding_top="0.5rem",
                ),
            ),
            rx.fragment(),
        ),
        direction="out",
        width="auto",
        max_width="88%",
    )
    return rx.match(
        message.direction,
        (
            "note",
            rx.box(
                rx.hstack(
                    rx.icon("user-round", size=T.ICON_SM, color=T.tone_color("info", 11)),
                    rx.text(message.text, size="1", white_space="pre-line"),
                    spacing="2",
                    align="start",
                ),
                padding="0.5rem 0.75rem",
                border=T.BORDER,
                border_radius=T.RADIUS_CONTROL,
                background=T.tone_color("info", 2),
                width="100%",
            ),
        ),
        (
            "in",
            rx.flex(
                chat_bubble(text, direction="in", width="auto", max_width="85%"),
                justify="end",
                width="100%",
            ),
        ),
        rx.flex(out, justify="start", width="100%"),
    )


def _preview_start() -> rx.Component:
    return rx.vstack(
        rx.text("Así lo ve tu cliente al abrir el chat.", size="1", color=T.TEXT_MUTED),
        rx.cond(
            S.ice_breaker_texts.length() > 0,
            rx.vstack(
                rx.foreach(
                    S.ice_breaker_texts,
                    lambda t: rx.button(
                        t,
                        on_click=S.preview_shortcut(t),
                        variant="outline",
                        size="1",
                        width="100%",
                        class_name="q-tap-phone",
                    ),
                ),
                spacing="1",
                width="100%",
            ),
            rx.fragment(),
        ),
        rx.button(
            rx.icon("message-circle", size=T.ICON_SM),
            "Abrir el chat sin escribir",
            on_click=S.preview_open_chat,
            variant="ghost",
            size="1",
            **T.tone_scheme("neutral"),
            min_height=TARGET_MIN,
        ),
        spacing="2",
        width="100%",
        align_items="center",
        padding_top="1rem",
    )


def _preview_notice(text: str, tone: str) -> rx.Component:
    """One voice at a time: «¿Qué quieres cambiar?» tells its own change."""
    quiet = callout(text, tone, live=False)
    return rx.cond(S.ask_heard, quiet, callout(text, tone))


def _preview_card() -> rx.Component:
    return card(
        rx.vstack(
            _section_title(
                "Vista previa",
                rx.button(
                    rx.icon("rotate-ccw", size=T.ICON_SM),
                    "Reiniciar",
                    on_click=S.restart_preview,
                    variant="ghost",
                    size="1",
                    **T.tone_scheme("neutral"),
                    min_height=TARGET_MIN,
                ),
            ),
            rx.text(S.catalog_text, size="1", color=T.TEXT_MUTED),
            rx.cond(
                ~S.preview_available & ~S.preview_started,
                _preview_notice(PREVIEW_FIX, "warn"),
                rx.fragment(),
            ),
            rx.cond(
                S.preview_stale,
                _preview_notice(PREVIEW_STALE, "info"),
                rx.fragment(),
            ),
            rx.box(
                rx.cond(
                    S.preview_started,
                    rx.vstack(
                        rx.foreach(S.preview_messages, _bubble),
                        spacing="2",
                        width="100%",
                    ),
                    rx.cond(S.preview_available, _preview_start(), rx.fragment()),
                ),
                id=PREVIEW_CHAT_ID,
                height="30rem",
                overflow_y="auto",
                padding="0.75rem",
                border=T.BORDER,
                border_radius=T.RADIUS_CARD,
                background=T.GROUND,
                width="100%",
            ),
            rx.cond(
                S.preview_paused,
                # In the panel of the map, `preview_said` tells it together with the step.
                rx.cond(
                    S.tells_place,
                    callout(PREVIEW_PAUSED, "info", live=False),
                    callout(PREVIEW_PAUSED, "info"),
                ),
                rx.fragment(),
            ),
            rx.hstack(
                rx.input(
                    value=S.preview_text,
                    on_change=S.set_preview_text,
                    on_key_down=S.preview_key,
                    placeholder="Escribe como el cliente…",
                    disabled=S.preview_paused | ~S.preview_available,
                    width="100%",
                    class_name="q-tap-phone",
                    # Over the fade at the foot of the panel of the map.
                    scroll_margin_bottom="2.5rem",
                ),
                rx.icon_button(
                    rx.icon("send-horizontal", size=T.ICON_SM),
                    on_click=S.preview_send,
                    disabled=S.preview_paused | ~S.preview_available,
                    aria_label="Enviar",
                    variant="soft",
                    size="2",
                    class_name="q-tap-phone",
                ),
                spacing="2",
                width="100%",
            ),
            # Always there, so that the reader hears what comes. Its key makes the same step news.
            rx.box(
                rx.el.span(S.preview_said, key=S.preview_turn.to_string()),
                class_name="q-order-live",
                role="status",
            ),
            rx.cond(
                S.has_map_place & ~S.tells_place,  # over the map, «‹ Mapa» goes there
                rx.button(
                    rx.icon("map-pin", size=T.ICON_SM),
                    SEE_ON_MAP,
                    on_click=S.see_on_map(UNDER_LG_NOW),
                    id=SEE_ON_MAP_ID,
                    variant="soft",
                    size="3",
                    width="100%",
                    display=rx.breakpoints(initial="flex", lg="none"),
                    min_height=TARGET_MIN,
                    **T.tone_scheme("neutral"),
                ),
                rx.fragment(),
            ),
            rx.cond(
                S.preview_order.length() > 0,
                rx.vstack(
                    rx.text("Pedido en curso", size="1", weight="medium", color=T.TEXT_MUTED),
                    rx.foreach(
                        S.preview_order, lambda line: rx.text(line, size="1", class_name="q-nums")
                    ),
                    spacing="0",
                    width="100%",
                    align_items="start",
                ),
                rx.fragment(),
            ),
            rx.cond(
                S.tells_place,  # the map has its own, at its foot
                rx.fragment(),
                rx.button(
                    rx.icon("arrow-up", size=T.ICON_SM),
                    GO_PUBLISH,
                    on_click=rx.scroll_to(TOOLBAR_ELEMENT_ID),
                    variant="soft",
                    size="3",
                    width="100%",
                    display=rx.breakpoints(initial="flex", lg="none"),
                    min_height=TARGET_MIN,
                ),
            ),
            spacing="3",
            width="100%",
            align_items="start",
        ),
        padding="1rem 1.25rem",
    )


# ======================================================================================
# The menu in four steps (m-24848536)
# ======================================================================================


def _guided_err(message: rx.Var[str]) -> rx.Component:
    return rx.cond(
        message != "",
        rx.text(message, size="1", color=T.tone_color("error", 11)),
        rx.fragment(),
    )


def _suggest_tools(
    kind: str,
    label: rx.Var[str],
    view: SuggestVM,
    on_suggest: rx.EventHandler,
    on_again: rx.EventHandler,
    on_undo: rx.EventHandler,
    *,
    show_missing: bool,
    has_gaps: rx.Var[bool] | bool = False,
) -> rx.Component:
    """«Mejorar mi texto» / «Escribirlo por mí» under a field (m-24936838, spec §5): the
    generator's «Potenciar con IA» pattern — a soft button with its name always written,
    never the step's solid action. While Claude writes, the field is read-only and a line
    says so; then «Deshacer» (the owner's exact text) and «Otra versión». `show_missing`:
    the «Dejamos [x]…» line, only where no «Falta: …» line already says it (the greeting);
    `has_gaps`: the result line then asks to complete what is missing."""
    busy = S.suggest_busy == kind
    any_busy = S.suggest_busy != ""
    small = {"size": "2", "min_height": TARGET_MIN}
    return rx.vstack(
        rx.hstack(
            rx.button(
                rx.icon("sparkles", size=T.ICON_SM),
                label,
                on_click=on_suggest,
                loading=busy,
                disabled=any_busy,
                variant="soft",
                aria_label=label,
                **small,
            ),
            rx.cond(
                view.has_proposal & ~any_busy,
                rx.hstack(
                    rx.button(
                        rx.icon("undo-2", size=T.ICON_SM),
                        SUGGEST_UNDO,
                        on_click=on_undo,
                        variant="ghost",
                        aria_label="Deshacer: volver a tu texto",
                        **T.tone_scheme("neutral"),
                        **small,
                    ),
                    rx.button(
                        rx.icon("refresh-cw", size=T.ICON_SM),
                        SUGGEST_AGAIN,
                        on_click=on_again,
                        variant="ghost",
                        aria_label="Otra versión de la sugerencia",
                        **T.tone_scheme("neutral"),
                        **small,
                    ),
                    spacing="2",
                    wrap="wrap",
                ),
                rx.fragment(),
            ),
            spacing="2",
            align="center",
            wrap="wrap",
            width="100%",
        ),
        # One fixed live region (UX U5): it says «Escribiendo…» and then that the
        # proposal landed, so a screen reader hears both.
        rx.box(
            rx.cond(
                busy,
                rx.text(S.suggest_writing, size="2", color=T.TEXT_MUTED),
                rx.cond(
                    view.has_proposal,
                    rx.cond(
                        view.neutral,
                        callout(SUGGEST_NEUTRAL, "info"),
                        rx.text(
                            rx.cond(has_gaps, SUGGEST_DONE_GAPS, SUGGEST_DONE),
                            size="2",
                            color=T.TEXT_MUTED,
                        ),
                    ),
                    rx.fragment(),
                ),
            ),
            custom_attrs={"aria-live": "polite"},
            width="100%",
        ),
        rx.cond(
            view.has_proposal & ~busy,
            rx.vstack(
                rx.cond(
                    view.neutral,
                    rx.vstack(
                        rx.button(
                            SUGGEST_GO_BRAND,
                            on_click=S.save_and_open_brand,
                            disabled=S.saving | S.publishing,
                            variant="ghost",
                            **small,
                        ),
                        rx.cond(
                            S.suggest_notice != "",
                            callout(S.suggest_notice, "warn"),
                            rx.fragment(),
                        ),
                        spacing="1",
                        width="100%",
                        align_items="start",
                    ),
                    rx.fragment(),
                ),
                *(
                    [
                        rx.cond(
                            view.missing_line != "",
                            rx.text(view.missing_line, size="2", color=T.tone_color("warn", 11)),
                            rx.fragment(),
                        )
                    ]
                    if show_missing
                    else []
                ),
                rx.foreach(view.warnings, lambda w: callout(w, "warn")),
                spacing="2",
                width="100%",
                align_items="start",
            ),
            rx.fragment(),
        ),
        rx.cond(view.error != "", callout(view.error, "warn"), rx.fragment()),
        spacing="2",
        width="100%",
        align_items="start",
    )


def _guided_greeting() -> rx.Component:
    g = S.guided
    return _field(
        "Tu saludo",
        rx.text_area(
            value=g.greeting,
            on_change=S.set_guided_greeting,
            read_only=S.suggest_busy == SUGGEST_GREETING,
            aria_label="Tu saludo",
            placeholder="Ej.: ¡Hola! Gracias por escribirnos. Te ayudo con tu pedido.",
            width="100%",
            rows="4",
            size="3",
        ),
        _guided_err(g.greeting_error),
        _hint("Llega una sola vez, la primera vez que cada cliente te escribe."),
        _suggest_tools(
            SUGGEST_GREETING,
            S.greeting_suggest_label,
            S.greeting_suggest,
            S.suggest_greeting,
            S.suggest_greeting_again,
            S.undo_greeting_suggestion,
            show_missing=True,
        ),
    )


def _text_action(label: str | rx.Var, on_click: rx.EventHandler, **props: object) -> rx.Component:
    """«Editar»: a text button of 44 px (guide N12)."""
    return rx.button(
        label,
        on_click=on_click,
        variant="ghost",
        size="2",
        min_height=TARGET_MIN,
        **T.tone_scheme("neutral"),
        **props,
    )


def _answer_menu(answer: AnswerVM) -> rx.Component:
    """«⋯» (m-24955644): the moves in words, for a finger, a mouse, the keyboard or a
    screen reader — never only dragging (N12). All go through `move_answer_to`."""
    return rx.menu.root(
        rx.menu.trigger(
            rx.icon_button(
                rx.icon("ellipsis", size=T.ICON_MD),
                variant="ghost",
                size="3",
                type="button",
                aria_label=answer.more_label,
                min_width=TARGET_MIN,
                min_height=TARGET_MIN,
                **T.tone_scheme("neutral"),
            ),
        ),
        rx.menu.content(
            rx.menu.item(
                MOVE_UP,
                on_click=S.move_answer_to(answer.option_id, answer.index - 1),
                disabled=~answer.can_up,
            ),
            rx.menu.item(
                MOVE_DOWN,
                on_click=S.move_answer_to(answer.option_id, answer.index + 1),
                disabled=~answer.can_down,
            ),
            rx.menu.item(
                MOVE_TO_TOP,
                on_click=S.move_answer_to(answer.option_id, 0),
                disabled=~answer.can_up,
            ),
            align="end",
        ),
    )


def _answer_row(answer: AnswerVM) -> rx.Component:
    """One answer of step 2: a `DragCard` row (`assets/rank-drag.js`) with the design
    system's `sort_handle` and «⋯» (m-24955644). Every answer is in ONE rank group: the
    list is one order, the first two are buttons, the line before «Más preguntas» stays
    where it is while a row is dragged across it."""
    return DragCard.create(
        rx.hstack(
            # a single answer has nothing to drag: no handle
            rx.cond(
                S.answers.count > 1,
                sort_handle(
                    answer.handle_label,
                    lambda key: S.answer_key(answer.option_id, key),
                    key=answer.option_id,
                    lifted=S.answer_lifted == answer.option_id,
                ),
                rx.box(width="0.5rem", flex_shrink="0"),
            ),
            rx.vstack(
                rx.hstack(
                    rx.text(
                        rx.cond(answer.label != "", answer.label, "Sin nombre"),
                        size="2",
                        weight="medium",
                        min_width="0",
                    ),
                    rx.spacer(),
                    rx.cond(
                        answer.review_note != "",
                        signal_pill("Revisar", "warn"),
                        signal_pill(answer.status_label, answer.status_tone),
                    ),
                    width="100%",
                    align="center",
                    spacing="2",
                ),
                rx.cond(
                    answer.preview != "",
                    rx.text(answer.preview, size="1", color=T.TEXT_MUTED),
                    rx.fragment(),
                ),
                # Closed, the card already says what is missing (m-24945866): a gap at
                # the end of a long text never shows in the one-line preview.
                rx.cond(
                    answer.gaps_line != "",
                    rx.text(answer.gaps_line, size="1", color=T.tone_color("warn", 11)),
                    rx.fragment(),
                ),
                rx.hstack(
                    rx.spacer(),
                    _text_action(
                        "Editar",
                        S.open_answer_panel(answer.index),
                        aria_label=f"Editar «{answer.label}»",
                    ),
                    _answer_menu(answer),
                    spacing="1",
                    width="100%",
                    align="center",
                ),
                spacing="1",
                flex="1",
                min_width="0",
                align_items="start",
            ),
            spacing="1",
            width="100%",
            align="start",
        ),
        class_name="q-rank-card q-answer-row",
        custom_attrs={
            "data-rank-group": "menu-answers",
            "data-rank-key": answer.option_id,
            "role": "listitem",
        },
        on_drag_start=S.pick_answer(answer.option_id),
        on_drop=S.drop_answer(answer.option_id),
        key=answer.option_id,
        width="100%",
    )


def _answers_heading(*children: rx.Component | str) -> rx.Component:
    return rx.text(*children, size="1", weight="medium", color=T.TEXT_MUTED)


def _add_answer() -> rx.Component:
    a = S.answers

    def suggestion(item: SuggestionVM) -> rx.Component:
        return rx.button(
            item.label,
            on_click=S.add_answer(item.key),
            variant="soft",
            size="3",
            min_height=TARGET_MIN,
        )

    return rx.vstack(
        rx.button(
            rx.icon("plus", size=T.ICON_SM),
            "Agregar otra respuesta",
            on_click=S.toggle_add_answer,
            disabled=a.full,
            variant="ghost",
            size="3",
            min_height=TARGET_MIN,
        ),
        rx.cond(a.full, _hint(ANSWERS_FULL), rx.fragment()),
        rx.cond(
            S.add_open & ~a.full,
            rx.flex(
                rx.foreach(a.suggestions, suggestion),
                rx.button(
                    "Escribir la mía",
                    on_click=S.add_answer(SUGGESTION_CUSTOM),
                    variant="ghost",
                    size="3",
                    min_height=TARGET_MIN,
                    **T.tone_scheme("neutral"),
                ),
                spacing="2",
                wrap="wrap",
                width="100%",
            ),
            rx.fragment(),
        ),
        spacing="2",
        width="100%",
        align_items="start",
    )


def _auto_payment_answer(
    text: rx.Var[str], fallback_label: rx.Var[str], fallback_text: rx.Var[str]
) -> rx.Component:
    """m-24955648 §6: the starter's «Formas de pago» while the business offers methods —
    read-only, exactly what the customer reads; changed in Formas de pago, not here (and
    no «Mejorar mi texto»)."""
    return rx.vstack(
        rx.text("Lo que le respondes", size="2", weight="medium"),
        rx.box(
            rx.text(text, size="2", white_space="pre-wrap"),
            padding="0.75rem",
            border=T.BORDER,
            border_radius=T.RADIUS_CONTROL,
            width="100%",
        ),
        rx.text(PAYMENT_ANSWER_AUTO, size="2", color=T.TEXT_MUTED),
        # the owner's own text is not lost: it is what goes out the day none is offered
        rx.vstack(
            rx.text(fallback_label, size="1", color=T.TEXT_MUTED),
            rx.text(fallback_text, size="1", color=T.TEXT_MUTED, white_space="pre-wrap"),
            spacing="1",
            width="100%",
            padding_left="0.75rem",
            border_left=T.BORDER,
        ),
        rx.button(
            rx.icon("wallet", size=T.ICON_SM),
            PAYMENT_ANSWER_CHANGE,
            on_click=S.save_and_open_payments,
            disabled=S.saving | S.publishing,
            variant="soft",
            size="3",
            min_height=TARGET_MIN,
        ),
        spacing="2",
        width="100%",
        align_items="start",
    )


def _answer_panel() -> rx.Component:
    """One answer, opened from «Editar» (spec §2 «Panel de una respuesta»)."""
    a = S.open_answer
    remove_area = rx.cond(
        S.answer_confirm_remove,
        rx.vstack(
            callout(S.remove_confirm_text, "warn"),
            rx.hstack(
                rx.button(
                    "Dejarla",
                    on_click=S.keep_answer,
                    variant="soft",
                    size="3",
                    min_height=TARGET_MIN,
                    **T.tone_scheme("neutral"),
                ),
                rx.button(
                    "Quitar",
                    on_click=S.remove_answer,
                    size="3",
                    min_height=TARGET_MIN,
                    **T.tone_scheme("error"),
                ),
                spacing="2",
                justify="end",
                width="100%",
            ),
            spacing="2",
            width="100%",
        ),
        rx.hstack(
            rx.button(
                "Quitar esta respuesta",
                on_click=S.ask_remove_answer,
                variant="soft",
                size="3",
                min_height=TARGET_MIN,
                **T.tone_scheme("neutral"),
            ),
            rx.spacer(),
            rx.button("Listo", on_click=S.finish_answer, size="3", min_height=TARGET_MIN),
            width="100%",
            align="center",
            wrap="wrap",
            spacing="2",
        ),
    )
    catalog_link = rx.button(
        "Ir a la Galería",
        on_click=S.save_and_open_catalog,
        disabled=S.saving | S.publishing,
        variant="soft",
        size="3",
        min_height=TARGET_MIN,
    )
    return rx.dialog.root(
        rx.dialog.content(
            rx.vstack(
                rx.button(
                    rx.icon("chevron-left", size=T.ICON_SM),
                    "Volver a tus respuestas",
                    on_click=S.close_answer_panel,
                    variant="ghost",
                    size="2",
                    min_height=TARGET_MIN,
                    **T.tone_scheme("neutral"),
                ),
                rx.dialog.title(rx.cond(a.label != "", a.label, "Tu respuesta"), margin="0"),
                rx.cond(a.review_note != "", callout(a.review_note, "warn"), rx.fragment()),
                _field(
                    "Nombre (lo que ve tu cliente)",
                    rx.input(
                        value=a.label,
                        on_change=S.set_answer_label,
                        placeholder="Por ejemplo: Promociones",
                        width="100%",
                        size="3",
                    ),
                    rx.text(a.label_count, size="1", color=T.TEXT_MUTED, class_name="q-nums"),
                    _guided_err(a.label_error),
                ),
                rx.text("Al tocarla: ", a.does, size="2", color=T.TEXT_MUTED),
                rx.cond(
                    a.auto_composed,
                    _auto_payment_answer(a.text, a.fallback_label, a.fallback_text),
                    rx.cond(
                        a.text_editable,
                        _field(
                            "Lo que le respondes",
                            rx.cond(
                                S.answer_from_gaps & a.has_gaps,
                                rx.text(GAP_FILL_HINT, size="2"),
                                rx.fragment(),
                            ),
                            rx.text_area(
                                value=a.text,
                                id=ANSWER_TEXT_ID,
                                aria_label="Lo que le respondes",
                                on_change=S.set_answer_text,
                                read_only=S.suggest_busy == SUGGEST_ANSWER,
                                width="100%",
                                rows="5",
                                size="3",
                            ),
                            rx.cond(
                                a.gaps_line != "",
                                rx.text(a.gaps_line, size="2", color=T.tone_color("warn", 11)),
                                rx.fragment(),
                            ),
                            _guided_err(a.text_error),
                            _suggest_tools(
                                SUGGEST_ANSWER,
                                S.answer_suggest_label,
                                S.answer_suggest,
                                S.suggest_answer,
                                S.suggest_answer_again,
                                S.undo_answer_suggestion,
                                show_missing=False,
                                has_gaps=a.has_gaps,
                            ),
                        ),
                        rx.cond(
                            a.is_products,
                            rx.vstack(
                                rx.cond(
                                    S.catalog_count > 0,
                                    rx.text(PRICES_FROM_CATALOG, size="2"),
                                    rx.text(NO_PRODUCTS, size="2"),
                                ),
                                catalog_link,
                                spacing="2",
                                align_items="start",
                                width="100%",
                            ),
                            rx.text(
                                "Muestra otros botones: ",
                                a.preview,
                                ". Los cambias en «Más opciones (avanzado)».",
                                size="2",
                                color=T.TEXT_MUTED,
                            ),
                        ),
                    ),
                ),
                rx.divider(),
                remove_area,
                spacing="3",
                width="100%",
                align_items="start",
            ),
            max_width="32rem",
        ),
        open=S.has_open_answer,
        on_open_change=S.set_answer_panel_open,
    )


def _guided_answers() -> rx.Component:
    """Step 2, «¿Qué te preguntan siempre?» (m-24936836): one ordered list; the first
    ones are WhatsApp's buttons, a line marks where they end, the rest go to «Más
    preguntas». The limits are always on screen, never a silent block."""
    g = S.guided
    a = S.answers
    more_button = rx.vstack(
        rx.text(MORE_ROW_TITLE, size="2", weight="medium"),
        rx.text(MORE_ROW_TEXT, size="1", color=T.TEXT_MUTED),
        spacing="1",
        width="100%",
        align_items="start",
        padding_y="0.5rem",
        border_top=T.BORDER,
    )
    listing = rx.vstack(
        rx.box(display="none", on_mount=rx.call_script(_RANK_DRAG_JS)),
        rx.cond(S.drag_help != "", rx.text(S.drag_help, size="2", color=T.TEXT_MUTED)),
        rx.text(S.answers_announce, class_name="q-order-live", role="status", aria_live="polite"),
        card(
            rx.vstack(
                _answers_heading(BUTTONS_HEADING),
                rx.vstack(
                    rx.foreach(a.buttons, _answer_row),
                    spacing="0",
                    width="100%",
                    role="list",
                    aria_label="Botones",
                ),
                rx.cond(a.has_more, more_button, rx.fragment()),
                spacing="0",
                width="100%",
                align_items="start",
            ),
            padding="0.75rem 1rem",
        ),
        rx.cond(
            a.has_more,
            rx.vstack(
                rx.divider(size="4", border_style="dashed"),
                _answers_heading(MORE_HEADING, " (", a.rows_count, ")"),
                rx.vstack(
                    rx.foreach(a.rows, _answer_row),
                    spacing="1",
                    width="100%",
                    role="list",
                    aria_label="Más preguntas",
                ),
                spacing="1",
                width="100%",
                align_items="start",
            ),
            rx.fragment(),
        ),
        spacing="3",
        width="100%",
        align_items="start",
    )
    return rx.vstack(
        _import_link(),
        rx.cond(
            g.uses_buttons,
            _field(
                "Lo que preguntas sobre los botones",
                rx.input(
                    value=g.question,
                    on_change=S.set_guided_question,
                    placeholder="Ej.: ¿En qué te ayudamos?",
                    width="100%",
                    size="3",
                ),
                _guided_err(g.question_error),
            ),
            rx.fragment(),
        ),
        rx.cond(
            a.count > 0,
            listing,
            rx.vstack(
                callout(ANSWERS_EMPTY, "info"),
                rx.button(
                    rx.icon("plus", size=T.ICON_SM),
                    "Agregar una respuesta",
                    on_click=S.toggle_add_answer,
                    variant="soft",
                    size="3",
                    min_height=TARGET_MIN,
                ),
                spacing="2",
                width="100%",
                align_items="start",
            ),
        ),
        rx.cond(a.count > 0, _add_answer(), _add_answer_suggestions_only()),
        _answer_panel(),
        spacing="3",
        width="100%",
        align_items="start",
    )


def _add_answer_suggestions_only() -> rx.Component:
    """With no answer left, «Agregar una respuesta» (the empty state) opens these."""

    def suggestion(item: SuggestionVM) -> rx.Component:
        return rx.button(
            item.label,
            on_click=S.add_answer(item.key),
            variant="soft",
            size="3",
            min_height=TARGET_MIN,
        )

    return rx.cond(
        S.add_open,
        rx.flex(
            rx.foreach(S.answers.suggestions, suggestion),
            rx.button(
                "Escribir la mía",
                on_click=S.add_answer(SUGGESTION_CUSTOM),
                variant="ghost",
                size="3",
                min_height=TARGET_MIN,
                **T.tone_scheme("neutral"),
            ),
            spacing="2",
            wrap="wrap",
            width="100%",
        ),
        rx.fragment(),
    )


def _strip_dialog() -> rx.Component:
    """«Quitar las que faltan y publicar» names what goes; nothing is removed before «Sí»."""
    return rx.alert_dialog.root(
        rx.alert_dialog.content(
            rx.alert_dialog.title("Quitar las que faltan y publicar"),
            rx.alert_dialog.description(S.publish_gaps.strip_text, size="2"),
            rx.flex(
                rx.alert_dialog.cancel(
                    rx.button(
                        "Cancelar",
                        variant="soft",
                        size="3",
                        **T.tone_scheme("neutral"),
                        min_height=TARGET_MIN,
                    ),
                ),
                rx.alert_dialog.action(
                    rx.button(
                        "Sí, publicar sin ellas",
                        on_click=S.confirm_strip_and_publish,
                        size="3",
                        min_height=TARGET_MIN,
                    ),
                ),
                spacing="3",
                margin_top="1rem",
                justify="end",
                wrap="wrap",
            ),
            max_width="28rem",
        ),
        open=S.strip_confirm_open,
        on_open_change=S.set_strip_confirm_open,
    )


def _no_products_warning() -> rx.Component:
    """Step 4 with an empty catalog: a warning, not a green check. Publishing stays on."""
    return rx.cond(
        S.answers.shows_products & (S.catalog_count == 0),
        rx.vstack(
            callout(NO_PRODUCTS_WARNING.format(label=S.answers.products_label), "warn"),
            rx.button(
                "Ir a la Galería",
                on_click=S.save_and_open_catalog,
                disabled=S.saving | S.publishing,
                variant="soft",
                size="3",
                min_height=TARGET_MIN,
            ),
            spacing="2",
            width="100%",
            align_items="start",
        ),
        rx.fragment(),
    )


def _publish_gaps() -> rx.Component:
    """Step 4: a gap never reaches a customer — say which answers, and the two ways out."""
    gaps = S.publish_gaps
    return rx.fragment(
        _strip_dialog(),
        rx.cond(
            gaps.greeting != "",
            rx.vstack(
                callout(gaps.greeting, "warn"),
                rx.button(
                    "Corregir en el paso 1",
                    on_click=S.guided_go(1),
                    variant="soft",
                    size="3",
                    min_height=TARGET_MIN,
                ),
                spacing="2",
                width="100%",
                align_items="start",
            ),
            rx.fragment(),
        ),
        rx.cond(
            gaps.answers_text != "",
            rx.vstack(
                callout(gaps.answers_text, "warn"),
                rx.flex(
                    rx.button(
                        "Completarlas",
                        on_click=S.complete_gaps,
                        variant="soft",
                        size="3",
                        min_height=TARGET_MIN,
                    ),
                    rx.cond(
                        gaps.can_strip,
                        rx.button(
                            "Quitar las que faltan y publicar",
                            on_click=S.strip_gaps_and_publish,
                            disabled=S.saving | S.publishing | (S.conflict_latest > 0),
                            variant="ghost",
                            size="3",
                            min_height=TARGET_MIN,
                            **T.tone_scheme("neutral"),
                        ),
                        rx.fragment(),
                    ),
                    spacing="2",
                    wrap="wrap",
                ),
                spacing="2",
                width="100%",
                align_items="start",
            ),
            rx.fragment(),
        ),
        rx.cond(
            gaps.elsewhere,
            rx.vstack(
                callout(gaps.elsewhere_text, "warn"),
                rx.button(
                    "Revisar en «Más opciones»",
                    on_click=S.set_advanced(True, UNDER_LG_NOW),
                    variant="soft",
                    size="3",
                    min_height=TARGET_MIN,
                    **T.tone_scheme("neutral"),
                ),
                spacing="2",
                width="100%",
                align_items="start",
            ),
            rx.fragment(),
        ),
    )


def _catalog_row(row: CatalogRowVM) -> rx.Component:
    return rx.hstack(
        rx.text(row.name, size="2", min_width="0"),
        rx.spacer(),
        rx.text(row.price, size="2", color=T.TEXT_MUTED, class_name="q-nums", flex_shrink="0"),
        width="100%",
        align="center",
        padding_y="0.35rem",
        border_top=T.BORDER,
    )


def _catalog_section(section: CatalogSectionVM) -> rx.Component:
    """One category of step 3's read-only order, as WhatsApp titles its section."""
    return rx.vstack(
        rx.hstack(
            rx.text(section.label, size="1", weight="bold", color=T.TEXT_MUTED),
            rx.cond(
                section.count_label != "",
                rx.text(section.count_label, size="1", color=T.TEXT_MUTED, class_name="q-nums"),
                rx.fragment(),
            ),
            spacing="2",
            align="baseline",
        ),
        rx.foreach(section.rows, _catalog_row),
        spacing="0",
        width="100%",
        align_items="start",
    )


def _address_choice(value: str, title: str, description: str) -> rx.Component:
    selected = S.guided.address_choice == value
    return choice_card(
        rx.vstack(
            rx.hstack(
                rx.text(title, size="2", weight="medium"),
                rx.spacer(),
                rx.cond(selected, choice_card_check(), rx.fragment()),
                width="100%",
            ),
            rx.text(description, size="1", color=T.TEXT_MUTED),
            spacing="1",
            align_items="start",
            width="100%",
        ),
        selected=selected,
        on_select=S.set_guided_address(value),
        padding="0.75rem 1rem",
        min_height=TARGET_MIN,
    )


def _guided_products() -> rx.Component:
    g = S.guided
    # Going to Catálogo saves first (N6); with something to fix it cannot, and says so.
    leave_blocked = S.dirty & (S.error_count > 0)

    def leave_hint() -> rx.Component:
        return rx.cond(
            leave_blocked,
            rx.text(CATALOG_FIX_FIRST, size="1", color=T.tone_color("warn", 11)),
            _hint(CATALOG_SAVED_HINT),
        )

    catalog = rx.cond(
        S.catalog_count > 0,
        rx.vstack(
            # m-24955643: the order, read-only — it is chosen in one place, Catálogo
            rx.text(ORDER_HINT, size="2", weight="medium"),
            rx.text(S.catalog_order_text, size="2", color=T.TEXT_MUTED),
            rx.cond(
                S.catalog_mode_text != "",
                rx.text(S.catalog_mode_text, size="2", color=T.TEXT_MUTED),
                rx.fragment(),
            ),
            rx.vstack(
                rx.foreach(S.catalog_first_screen, _catalog_section),
                spacing="2",
                width="100%",
            ),
            rx.cond(
                S.catalog_more_text != "",
                rx.text(S.catalog_more_text, size="1", color=T.TEXT_MUTED),
            ),
            # m-24955838: products without a category show as one long list
            rx.cond(
                S.group_notice_text != "",
                rx.vstack(
                    callout(S.group_notice_text, "info", icon="layers"),
                    rx.button(
                        rx.icon("layers", size=T.ICON_SM),
                        GROUP_BUTTON,
                        on_click=S.save_and_open_group,
                        disabled=leave_blocked | S.saving | S.publishing,
                        variant="soft",
                        size="3",
                        min_height=TARGET_MIN,
                    ),
                    spacing="2",
                    width="100%",
                    align_items="start",
                ),
                rx.fragment(),
            ),
            rx.button(
                rx.icon("arrow-up-down", size=T.ICON_SM),
                CHANGE_ORDER,
                on_click=S.save_and_open_order,
                disabled=leave_blocked | S.saving | S.publishing,
                variant="soft",
                size="3",
                min_height=TARGET_MIN,
            ),
            rx.button(
                "Guardar y cambiar mis productos",
                on_click=S.save_and_open_catalog,
                disabled=leave_blocked | S.saving | S.publishing,
                loading=S.saving & ~S.publishing,
                variant="ghost",
                size="3",
                min_height=TARGET_MIN,
            ),
            leave_hint(),
            spacing="2",
            width="100%",
            align_items="start",
        ),
        empty_state(
            "package",
            "Aún no tienes productos",
            "Agrega tus productos con su precio y vuelve aquí: tu cliente podrá elegirlos "
            "desde WhatsApp.",
            rx.vstack(
                rx.button(
                    rx.icon("plus", size=T.ICON_SM),
                    "Guardar y agregar mis productos",
                    on_click=S.save_and_open_catalog,
                    disabled=leave_blocked | S.saving | S.publishing,
                    loading=S.saving & ~S.publishing,
                    variant="soft",  # the filled button is the foot's «Siguiente»
                    size="3",
                    min_height=TARGET_MIN,
                ),
                leave_hint(),
                spacing="2",
                align_items="center",
            ),
        ),
    )
    payments_invite = rx.cond(
        (S.catalog_count > 0) & (S.payments_offered == 0),
        rx.vstack(
            callout(PAYMENTS_INVITE, "info", icon="wallet"),
            rx.button(
                rx.icon("wallet", size=T.ICON_SM),
                PAYMENTS_INVITE_BUTTON,
                on_click=S.save_and_open_payments,
                disabled=leave_blocked | S.saving | S.publishing,
                variant="soft",
                size="3",
                min_height=TARGET_MIN,
            ),
            spacing="2",
            width="100%",
            align_items="start",
        ),
        rx.fragment(),
    )
    return rx.vstack(
        catalog,
        payments_invite,
        rx.cond(
            g.has_products,
            _field(
                "Lo que dices antes de la lista",
                rx.input(
                    value=g.products_intro,
                    on_change=S.set_guided_products_intro,
                    placeholder="Ej.: Elige un producto para agregarlo a tu pedido.",
                    width="100%",
                    size="3",
                ),
                _guided_err(g.products_intro_error),
            ),
            rx.vstack(
                rx.text(
                    "Para que tu cliente vea tus productos, agrega «Ver menú y pedir» a "
                    "tus respuestas.",
                    size="2",
                ),
                rx.button(
                    rx.icon("arrow-left", size=T.ICON_SM),
                    "Ir a tus respuestas",
                    on_click=S.guided_go(2),
                    variant="soft",
                    size="3",
                    min_height=TARGET_MIN,
                ),
                spacing="2",
                align_items="start",
                width="100%",
            ),
        ),
        rx.cond(
            g.has_order,
            rx.vstack(
                rx.text("Cuando tu cliente confirma el pedido", size="2", weight="medium"),
                rx.grid(
                    _address_choice(
                        ADDRESS_ASK,
                        "Pedir dirección",
                        "Le pregunta a dónde lo llevas y luego te pasa el chat.",
                    ),
                    _address_choice(
                        ADDRESS_SKIP,
                        "No pedir nada",
                        "Te pasa el chat enseguida, para que lo cierres tú.",
                    ),
                    columns=rx.breakpoints(initial="1", sm="2"),
                    spacing="2",
                    width="100%",
                ),
                rx.cond(
                    g.address_choice == ADDRESS_ASK,
                    _field(
                        "Cómo pides la dirección",
                        rx.input(
                            value=g.address_prompt,
                            on_change=S.set_guided_address_prompt,
                            width="100%",
                            size="3",
                        ),
                        _guided_err(g.address_error),
                    ),
                    rx.fragment(),
                ),
                spacing="2",
                width="100%",
                align_items="start",
            ),
            rx.fragment(),
        ),
        spacing="4",
        width="100%",
        align_items="start",
    )


def _step_issue(show: rx.Var[bool], text: str, step: int) -> rx.Component:
    return rx.cond(
        show,
        rx.vstack(
            callout(text, "warn"),
            rx.button(
                f"Corregir en el paso {step}",
                on_click=S.guided_go(step),
                variant="soft",
                size="3",
                min_height=TARGET_MIN,
            ),
            spacing="2",
            width="100%",
            align_items="start",
        ),
        rx.fragment(),
    )


def _guided_publish() -> rx.Component:
    g = S.guided
    return rx.vstack(
        # What blocks publishing comes first: on a phone the review list below is long.
        _publish_gaps(),
        rx.text("Así va a responder tu WhatsApp:", size="2", weight="medium"),
        rx.vstack(
            rx.foreach(
                S.guided_review,
                lambda line: rx.hstack(
                    rx.icon("check", size=T.ICON_SM, color=T.tone_color("ok", 11), flex_shrink="0"),
                    rx.text(line, size="2"),
                    spacing="2",
                    align="start",
                ),
            ),
            spacing="2",
            width="100%",
            align_items="start",
        ),
        open_as_map(),
        # Each step with something to fix, and the way back to it (N6/N10).
        _step_issue(g.greeting_issue, "Falta tu saludo.", 1),
        _step_issue(g.buttons_issue, ANSWER_ISSUE, 2),
        _no_products_warning(),
        _step_issue(
            g.products_issue,
            "Falta lo que dices antes de tus productos o cómo pides la dirección.",
            3,
        ),
        rx.cond(
            g.hidden_issues > 0,
            rx.vstack(
                callout(
                    "Hay algo por corregir en partes del menú que no están en estos 4 pasos.",
                    "warn",
                ),
                rx.button(
                    "Revisar en «Más opciones»",
                    on_click=S.set_advanced(True, UNDER_LG_NOW),
                    variant="soft",
                    size="3",
                    min_height=TARGET_MIN,
                    **T.tone_scheme("neutral"),
                ),
                spacing="2",
                width="100%",
                align_items="start",
            ),
            rx.fragment(),
        ),
        _publish_area(),
        spacing="3",
        width="100%",
        align_items="start",
    )


def _guided_card() -> rx.Component:
    """The default view: one decision per step (guide N6), the same form underneath."""
    return card(
        rx.vstack(
            rx.text(S.guided_help, size="2", color=T.TEXT_MUTED),
            rx.match(
                S.guided_step,
                (1, _guided_greeting()),
                (2, _guided_answers()),
                (3, _guided_products()),
                _guided_publish(),
            ),
            rx.divider(),
            rx.button(
                rx.icon("settings-2", size=T.ICON_SM),
                "Más opciones (avanzado)",
                on_click=S.set_advanced(True, UNDER_LG_NOW),
                variant="ghost",
                size="3",
                min_height=TARGET_MIN,
                **T.tone_scheme("neutral"),
            ),
            spacing="4",
            width="100%",
            align_items="start",
        ),
        padding="1.25rem 1.5rem",
        class_name="q-card q-menu-guided-panel",
        custom_attrs={"data-dir": S.guided_direction},
    )


# ======================================================================================
# «Cargar desde una foto o mi página» (m-24936840, spec §4 and §6)
# ======================================================================================

# `rx.upload`'s id must be a module-level constant: it links the dropzone to
# `rx.upload_files(upload_id=...)`.
IMPORT_UPLOAD_ID = "whatsapp_menu_import"
#: What the picker takes. HEIC is left out on purpose: phones convert it to JPEG on the
#: way when the page asks for these types (the reader refuses HEIC).
IMPORT_ACCEPT = {
    "image/jpeg": [".jpg", ".jpeg"],
    "image/png": [".png"],
    "image/webp": [".webp"],
    "application/pdf": [".pdf"],
}


def _import_heading(text: str | rx.Var, *below: rx.Component, heading_id: str = "") -> rx.Component:
    # `dialog.title` drops a `tab_index` prop (it is no plain element).
    focus = {"id": heading_id, "custom_attrs": {"tabIndex": -1}} if heading_id else {}
    return rx.vstack(
        rx.dialog.title(text, size="4", margin="0", **focus),
        *below,
        spacing="1",
        width="100%",
        align_items="start",
    )


def _import_back() -> rx.Component:
    return rx.button(
        rx.icon("chevron-left", size=T.ICON_SM),
        "Atrás",
        on_click=S.import_back,
        variant="ghost",
        size="2",
        min_height=TARGET_MIN,
        **T.tone_scheme("neutral"),
    )


def _import_source_card(source: str, icon: str, title: str, help_text: str) -> rx.Component:
    muted = T.tone_color("neutral", 11)  # the card's own grey needs more than TEXT_MUTED
    return choice_card(
        rx.hstack(
            rx.icon(icon, size=20, color=muted, aria_hidden="true", flex_shrink="0"),
            rx.vstack(
                rx.text(title, size="3", weight="medium"),
                rx.text(help_text, size="2", color=muted),
                spacing="1",
                align_items="start",
            ),
            spacing="3",
            align="center",
            width="100%",
        ),
        selected=False,
        on_select=S.choose_import_source(source),
        disabled=S.suggest_busy != "",
        min_height=TARGET_MIN,
        width="100%",
    )


def _import_choose() -> rx.Component:
    """One decision: where the facts come from. «Ahora no» is always the way past it."""
    return rx.vstack(
        _import_heading(
            IMPORT_OFFER_TITLE,
            rx.text(IMPORT_OFFER_HELP, size="2", color=T.TEXT_MUTED),
            heading_id=PROPOSE_HEADING_ID,
        ),
        _import_source_card(IMPORT_PHOTO, "camera", IMPORT_PHOTO_CARD, IMPORT_PHOTO_CARD_HELP),
        _import_source_card(IMPORT_PAGE, "globe", IMPORT_PAGE_CARD, IMPORT_PAGE_CARD_HELP),
        rx.text(IMPORT_PRIVACY, size="1", color=T.TEXT_MUTED),
        rx.button(
            rx.cond(S.import_offer, IMPORT_NOT_NOW, IMPORT_DONE),
            on_click=S.close_import,
            variant="ghost",
            size="3",
            min_height=TARGET_MIN,
            **T.tone_scheme("neutral"),
        ),
        spacing="3",
        width="100%",
        align_items="start",
    )


def _import_photo() -> rx.Component:
    return rx.vstack(
        _import_back(),
        _import_heading(
            IMPORT_PHOTO_TITLE,
            rx.text(IMPORT_PHOTO_HELP, size="2", color=T.TEXT_MUTED),
            heading_id=PROPOSE_HEADING_ID,
        ),
        dropzone(
            rx.button(
                rx.icon("upload", size=T.ICON_SM),
                IMPORT_PHOTO_BUTTON,
                size="3",
                min_height=TARGET_MIN,
                width="100%",
                disabled=S.suggest_busy != "",
            ),
            upload_id=IMPORT_UPLOAD_ID,
            accept=IMPORT_ACCEPT,
            max_files=1,
            max_size=IMPORT_MAX_BYTES,
            on_drop=S.handle_import_upload(rx.upload_files(upload_id=IMPORT_UPLOAD_ID)),
            on_drop_rejected=S.import_file_rejected,
            variant="bare",
            width="100%",
        ),
        rx.text(IMPORT_PRIVACY, size="1", color=T.TEXT_MUTED),
        spacing="3",
        width="100%",
        align_items="start",
    )


def _import_page() -> rx.Component:
    return rx.vstack(
        _import_back(),
        _import_heading(
            IMPORT_PAGE_TITLE,
            rx.text(IMPORT_PAGE_HELP, size="2", color=T.TEXT_MUTED),
            heading_id=PROPOSE_HEADING_ID,
        ),
        _field(
            IMPORT_PAGE_LABEL,
            rx.input(
                value=S.import_url,
                on_change=S.set_import_url,
                placeholder=IMPORT_PAGE_PLACEHOLDER,
                aria_label=IMPORT_PAGE_LABEL,
                type="url",
                input_mode="url",
                width="100%",
                size="3",
            ),
            _guided_err(S.import_url_error),
        ),
        rx.button(
            IMPORT_PAGE_BUTTON,
            on_click=S.submit_import_url,
            disabled=S.suggest_busy != "",
            size="3",
            min_height=TARGET_MIN,
        ),
        rx.text(IMPORT_PRIVACY, size="1", color=T.TEXT_MUTED),
        spacing="3",
        width="100%",
        align_items="start",
    )


def _import_without() -> rx.Component:
    return rx.button(
        rx.cond(S.import_kind == "url", "Seguir sin la página", "Seguir sin la foto"),
        on_click=S.close_import,
        variant="ghost",
        size="3",
        min_height=TARGET_MIN,
        **T.tone_scheme("neutral"),
    )


def _import_reading() -> rx.Component:
    """(b) Waiting: a placeholder shaped like the review, and one live line."""
    return rx.vstack(
        _import_heading("Leyendo tu menú"),
        rx.box(
            rx.text(
                rx.cond(S.import_slow, IMPORT_SLOW, IMPORT_READING_TEXT),
                size="2",
                color=T.TEXT_MUTED,
            ),
            custom_attrs={"aria-live": "polite", "role": "status"},
            width="100%",
        ),
        skeleton_card(3),
        rx.cond(
            S.import_slow,
            _import_without(),
            rx.button(
                IMPORT_CANCEL,
                on_click=S.close_import,
                variant="soft",
                size="3",
                min_height=TARGET_MIN,
                **T.tone_scheme("neutral"),
            ),
        ),
        spacing="3",
        width="100%",
        align_items="start",
    )


def _import_problem(tone: str) -> rx.Component:
    """§6: the photo that cannot be read, the link that does not open, the read that
    fails, the source with nothing useful. The menu stays as it was."""
    return rx.vstack(
        _import_heading("No pudimos usar ese menú" if tone == "warn" else "Sin datos para usar"),
        rx.box(callout(S.import_error, tone), custom_attrs={"role": "alert"}, width="100%"),
        rx.hstack(
            rx.button(
                rx.match(
                    S.import_kind,
                    ("url", "Probar otro enlace"),
                    ("pdf", "Probar otro archivo"),
                    "Probar otra foto",
                ),
                on_click=S.import_back,
                size="3",
                min_height=TARGET_MIN,
            ),
            _import_without(),
            spacing="2",
            wrap="wrap",
        ),
        spacing="3",
        width="100%",
        align_items="start",
    )


def _fact_row(fact: ImportFactVM) -> rx.Component:
    """One datum: where it came from (the quote), the answer as it would read, and
    «Usar» · «Editar» · «No usar»."""
    # A sentence (m-24945867) is offered as the answer's whole text: «Usar este texto» ·
    # «Editar» (to shorten it into a value) · «No usar».
    use_label = rx.cond(fact.is_sentence, IMPORT_USE_SENTENCE, IMPORT_USE)
    skip_label = IMPORT_SKIP
    actions = rx.hstack(
        rx.button(
            use_label,
            on_click=S.use_import_fact(fact.index),
            disabled=~fact.can_use,
            variant="soft",
            size="3",
            min_height=TARGET_MIN,
            aria_label=use_label + ": " + fact.title,
        ),
        _text_action(
            rx.cond(fact.editing, IMPORT_EDIT_DONE, IMPORT_EDIT),
            S.edit_import_fact(fact.index),
            aria_label=IMPORT_EDIT + ": " + fact.title,
        ),
        _text_action(
            skip_label,
            S.skip_import_fact(fact.index),
            aria_label=skip_label + ": " + fact.title,
        ),
        spacing="2",
        wrap="wrap",
    )
    return rx.vstack(
        rx.hstack(
            rx.heading(fact.title, size="3", as_="h3", min_width="0"),
            rx.spacer(),
            rx.cond(
                fact.status_label != "",
                signal_pill(fact.status_label, fact.status_tone),
                rx.fragment(),
            ),
            width="100%",
            align="center",
        ),
        rx.cond(
            fact.evidence_line != "",
            rx.text(fact.evidence_line, size="2", color=T.TEXT_MUTED),
            rx.fragment(),
        ),
        rx.cond(
            fact.editing,
            rx.vstack(
                rx.input(
                    value=fact.value,
                    on_change=S.set_import_fact_value,
                    aria_label="Dato: " + fact.title,
                    width="100%",
                    size="3",
                ),
                rx.cond(
                    fact.edit_hint != "",
                    rx.text(fact.edit_hint, size="2", color=T.TEXT_MUTED),
                    rx.fragment(),
                ),
                spacing="1",
                width="100%",
                align_items="start",
            ),
            rx.fragment(),
        ),
        rx.cond(
            fact.used_note != "",
            rx.text(fact.used_note, size="2", color=T.TEXT_MUTED),
            rx.fragment(),
        ),
        rx.cond(
            fact.pending,
            rx.vstack(
                rx.cond(fact.note != "", rx.text(fact.note, size="2"), rx.fragment()),
                rx.cond(
                    fact.preview != "",
                    rx.text(
                        fact.preview,
                        size="2",
                        padding="0.5rem 0.75rem",
                        border_radius=T.RADIUS_CONTROL,
                        background=T.CARD_BG,
                        width="100%",
                    ),
                    rx.fragment(),
                ),
                actions,
                spacing="2",
                width="100%",
                align_items="start",
            ),
            rx.fragment(),
        ),
        spacing="2",
        width="100%",
        align_items="start",
        padding_y="0.75rem",
        border_top=T.BORDER,
    )


def _import_product_row(product: ImportProductVM) -> rx.Component:
    return rx.vstack(
        rx.checkbox(
            rx.text(product.name, " · ", product.price, size="2"),
            checked=product.checked,
            on_change=lambda value: S.toggle_import_product(product.index, value),
            size="3",
            min_height=TARGET_MIN,
            class_name="q-check-tall",
            align_items="center",
        ),
        rx.cond(
            product.evidence_line != "",
            rx.text(product.evidence_line, size="1", color=T.TEXT_MUTED, padding_left="2rem"),
            rx.fragment(),
        ),
        # m-24955838: the category it will get, tappable to change before adding
        rx.cond(
            product.editing_category,
            _import_category_field(),
            rx.hstack(
                rx.button(
                    product.category_label,
                    rx.icon("pencil", size=T.ICON_SM),
                    on_click=S.edit_import_category(product.index),
                    variant="soft",
                    size="2",
                    min_height=TARGET_MIN,
                    type="button",
                    aria_label=product.category_aria,
                    **T.tone_scheme("neutral"),
                ),
                rx.cond(product.category_new, tone_badge("Nueva", "info"), rx.fragment()),
                align="center",
                spacing="2",
                padding_left="2rem",
            ),
        ),
        spacing="1",
        width="100%",
        align_items="start",
    )


def _import_category_choice(name: rx.Var[str]) -> rx.Component:
    return rx.button(
        name,
        on_click=S.pick_import_category(name),
        variant=rx.cond(S.import_category_text == name, "solid", "soft"),
        size="2",
        min_height=TARGET_MIN,
        type="button",
        aria_pressed=rx.cond(S.import_category_text == name, "true", "false"),
        **T.tone_scheme("neutral"),
    )


def _import_category_field() -> rx.Component:
    """The category of one found product: tap one the brand (or this review) already
    has, or type it — the same 24-letter rule as in Catálogo; empty = «Sin categoría»
    (it goes to «Otros»). Enter saves. Nothing is written before «Agregar…»."""
    return rx.vstack(
        rx.cond(
            S.import_category_choices.length() > 0,
            rx.flex(
                rx.foreach(S.import_category_choices, _import_category_choice),
                wrap="wrap",
                spacing="2",
                role="group",
                aria_label="Tus categorías",
            ),
            rx.fragment(),
        ),
        rx.el.label(
            rx.text(CATEGORY_NAME_LABEL, size="2", weight="medium"),
            html_for="q-import-category",
        ),
        rx.input(
            id="q-import-category",
            value=S.import_category_text,
            on_change=S.set_import_category_text,
            on_key_down=S.import_category_key,
            placeholder=CATEGORY_NAME_PLACEHOLDER,
            size="3",
            width="100%",
            aria_describedby="q-import-category-help q-import-category-count",
        ),
        rx.hstack(
            rx.text(CATEGORY_NAME_HELP, size="1", color=T.TEXT_MUTED, id="q-import-category-help"),
            rx.spacer(),
            rx.text(
                S.import_category_count,
                size="1",
                color=T.TEXT_MUTED,
                class_name="q-nums",
                flex_shrink="0",
                id="q-import-category-count",
            ),
            width="100%",
            align="start",
        ),
        rx.cond(
            S.import_category_error != "",
            rx.text(
                S.import_category_error, size="2", color=T.tone_color("error", 11), role="alert"
            ),
            rx.fragment(),
        ),
        rx.hstack(
            rx.button(
                "Cancelar",
                on_click=S.cancel_import_category,
                variant="ghost",
                size="2",
                min_height=TARGET_MIN,
                type="button",
                **T.tone_scheme("neutral"),
            ),
            rx.button(
                "Listo",
                on_click=S.save_import_category,
                variant="soft",  # one row of the window; its filled button is at the end
                size="2",
                min_height=TARGET_MIN,
                type="button",
            ),
            justify="end",
            width="100%",
            spacing="2",
        ),
        spacing="2",
        width="100%",
        padding_left="2rem",
        align_items="start",
    )


def _import_add_button() -> rx.Component:
    r = S.import_review
    return rx.button(
        rx.icon("plus", size=T.ICON_SM),
        IMPORT_ADD_BUTTON,
        on_click=S.add_import_products,
        disabled=(r.checked_count == 0) | S.import_adding,
        loading=S.import_adding,
        variant="soft",
        size="3",
        min_height=TARGET_MIN,
        white_space="normal",
        height="auto",
    )


def _import_mark_all() -> rx.Component:
    """With a long menu on the phone: what is ticked by default, and all / none."""
    r = S.import_review
    return rx.cond(
        r.checked_line != "",
        rx.hstack(
            rx.text(r.checked_line, size="2", color=T.TEXT_MUTED),
            _text_action(IMPORT_CHECK_ALL, S.set_all_import_products(True)),
            _text_action(IMPORT_UNCHECK_ALL, S.set_all_import_products(False)),
            spacing="2",
            align="center",
            wrap="wrap",
            width="100%",
        ),
        rx.fragment(),
    )


def _import_products() -> rx.Component:
    r = S.import_review
    return rx.cond(
        r.has_products,
        card(
            rx.vstack(
                rx.heading(r.products_title, size="3", as_="h3"),
                rx.cond(r.existing_line != "", rx.text(r.existing_line, size="2"), rx.fragment()),
                rx.foreach(r.conflicts, lambda line: rx.text(line, size="2")),
                rx.cond(
                    r.new_products.length() > 0,
                    rx.vstack(
                        rx.text(IMPORT_PRODUCTS_NEW_HELP, size="2", color=T.TEXT_MUTED),
                        rx.cond(
                            r.categories_line != "",
                            rx.text(r.categories_line, size="2"),
                            rx.fragment(),
                        ),
                        _import_mark_all(),
                        rx.foreach(r.new_products, _import_product_row),
                        _import_add_button(),
                        spacing="2",
                        width="100%",
                        align_items="start",
                    ),
                    rx.fragment(),
                ),
                rx.box(
                    rx.foreach(r.added_lines, lambda line: callout(line, "ok")),
                    rx.cond(
                        S.import_add_error != "",
                        callout(S.import_add_error, "warn"),
                        rx.fragment(),
                    ),
                    custom_attrs={"aria-live": "polite"},
                    width="100%",
                ),
                spacing="2",
                width="100%",
                align_items="start",
            ),
            padding="0.75rem 1rem",
        ),
        rx.fragment(),
    )


def _import_review() -> rx.Component:
    """(c) Review datum by datum (spec §4 mockup): only what the owner uses goes in."""
    r = S.import_review
    return rx.vstack(
        _import_heading(
            r.title,
            rx.text(IMPORT_REVIEW_HELP, size="2", color=T.TEXT_MUTED),
            heading_id=IMPORT_REVIEW_HEADING_ID,
        ),
        rx.cond(
            r.source_line != "",
            rx.text(r.source_line, size="1", color=T.TEXT_MUTED),
            rx.fragment(),
        ),
        rx.foreach(r.warnings, lambda w: callout(w, "warn")),
        rx.vstack(
            rx.foreach(r.facts, _fact_row),
            rx.foreach(r.not_found, lambda line: rx.text(line, size="2", color=T.TEXT_MUTED)),
            spacing="0",
            width="100%",
            align_items="start",
        ),
        _import_products(),
        rx.divider(),
        # The foot of the dialog: on a long list the add button is here too, next to the
        # way out, so nobody scrolls back up to find it.
        rx.flex(
            rx.cond(r.new_products.length() > 1, _import_add_button(), rx.fragment()),
            rx.button(IMPORT_DONE, on_click=S.finish_import, size="3", min_height=TARGET_MIN),
            spacing="2",
            wrap="wrap",
            width="100%",
        ),
        spacing="3",
        width="100%",
        align_items="start",
    )


def _import_dialog() -> rx.Component:
    """The import, one decision at a time: choose → upload or link → wait → review. Also
    «Cuéntanos cómo vendes», which reuses its sources and its products."""
    sources = [
        _import_source_card(IMPORT_PHOTO, "camera", IMPORT_PHOTO_CARD, IMPORT_PHOTO_CARD_HELP),
        _import_source_card(IMPORT_PAGE, "globe", IMPORT_PAGE_CARD, IMPORT_PAGE_CARD_HELP),
    ]
    return rx.dialog.root(
        rx.dialog.content(
            propose_step(),
            rx.match(
                S.import_phase,
                (IMPORT_CHOOSE, _import_choose()),
                (IMPORT_PHOTO, _import_photo()),
                (IMPORT_PAGE, _import_page()),
                (IMPORT_READING, _import_reading()),
                (IMPORT_REVIEW, _import_review()),
                (IMPORT_EMPTY_PHASE, _import_problem("info")),
                *propose_steps(sources, _import_products(), _import_problem("warn")),
            ),
            max_width="34rem",
        ),
        open=S.import_phase != "",
        on_open_change=S.set_import_open,
    )


def _import_link() -> rx.Component:
    """Step 2's way back to the import, any time (a soft link, not the step's action)."""
    return rx.button(
        rx.icon("image-up", size=T.ICON_SM),
        IMPORT_LINK,
        on_click=S.open_import,
        disabled=S.suggest_busy != "",
        variant="ghost",
        size="2",
        min_height=TARGET_MIN,
    )


# ======================================================================================
# The tab
# ======================================================================================


def back_to_guided() -> rx.Component:
    """Mounted in the module's existing sticky header while the long editor is open."""
    return back_link(
        "Los 4 pasos",
        on_click=S.set_advanced(False, UNDER_LG_NOW),
        aria_label="Volver a los 4 pasos",
    )


def back_from_map() -> rx.Component:
    """In the same header, while the map is on screen: where it was opened from."""
    return rx.cond(
        S.back_is_preview,
        back_link(
            "Vista previa", on_click=S.back_to_preview, aria_label="Volver a la vista previa"
        ),
        back_link(
            rx.cond(S.map_origin == ORIGIN_GUIDED, "Paso 4", "Pasos"), on_click=S.leave_map(False)
        ),
    )


#: The map on screen: it takes the page, and the preview goes to its panel.
MAP_ALONE = S.map_shown & ~S.map_broken


def _advanced() -> rx.Component:
    return rx.vstack(
        rx.cond(S.map_shown, rx.fragment(), _entry_card()),
        rx.box(
            _steps_card(),
            rx.cond(
                MAP_ALONE,
                map_side(_step_detail(narrow=True), _entry_group(), _preview_card()),
                rx.fragment(),
            ),
            class_name="q-map-row",
            width="100%",
        ),
        # On the map each way in is edited from its own place.
        rx.cond(S.map_shown & S.map_broken, _entry_card(), rx.fragment()),
        spacing="4",
        width="100%",
        min_width="0",
    )


def _editor() -> rx.Component:
    return rx.grid(
        rx.vstack(
            rx.cond(S.advanced_open, _advanced(), _guided_card()),
            _import_dialog(),
            _publish_dialog(),
            form_editor(),
            spacing="4",
            width="100%",
            min_width="0",
        ),
        rx.cond(MAP_ALONE, rx.fragment(), _preview_beside()),
        grid_template_columns=rx.breakpoints(
            initial="minmax(0, 1fr)",
            lg=rx.cond(MAP_ALONE, "minmax(0, 1fr)", "minmax(0, 1fr) minmax(0, 22rem)"),
        ),
        gap="1rem",
        width="100%",
        align_items="start",
        class_name=rx.cond(MAP_ALONE, MAP_PAGE_CLASS, ""),
    )


def _preview_beside() -> rx.Component:
    return rx.box(
        _preview_card(),
        id=PREVIEW_ELEMENT_ID,
        tab_index=-1,
        outline="none",
        # On the phone the preview waits for step 4 «Pruébalo y publícalo» (or the
        # advanced editor), so steps 1-3 are one decision with nothing below.
        display=rx.breakpoints(
            initial=rx.cond(S.advanced_open | (S.guided_step == 4), "block", "none"),
            lg="block",
        ),
        position=rx.breakpoints(initial="static", lg="sticky"),
        top="1rem",
        # Back from the map «Reiniciar» is seen whole; without the map, as always.
        scroll_margin_top=rx.cond(S.map_on, _UNDER_HEADER, T.SCROLL_MARGIN_TOP),
    )


def _loaded() -> rx.Component:
    return rx.vstack(
        _menus_card(),
        rx.cond(S.has_menu, _editor(), rx.fragment()),
        spacing="4",
        width="100%",
    )


def menu_tab() -> rx.Component:
    ready = S.loaded_for == WhatsAppState.selected_connection_id
    failed = ~ready & (S.loading_for == "") & (S.load_error != "")
    return rx.vstack(
        flow_sync(
            rx.cond(S.map_shown, MAP_FLOW, "menu"),
            rx.cond(S.map_shown, rx.cond(S.map_panel != "", 2, 1), S.guided_step),
            ready=ready & S.has_menu & S.flow_ready,
            opening=S.flow_move.to_string(),
            objeto=S.menu.menu_id,
        ),
        _banner(S.banner, S.banner_tone),
        _save_conflict(),
        rx.cond(ready & S.has_menu, _undo_key(), rx.fragment()),
        # A failed read shows its error where the menus go; menus already read stay.
        rx.cond(
            S.load_error != "",
            retry_callout(S.load_error, S.reload, session_lost=S.load_error == _NO_SESSION),
            rx.fragment(),
        ),
        rx.cond(
            ready,
            _loaded(),
            rx.cond(
                failed,
                rx.fragment(),
                rx.vstack(skeleton_card(3), skeleton_rows(2, height="6rem"), width="100%"),
            ),
        ),
        # m-25434822: closing or reloading the tab with unsaved menu or order form warns.
        close_guard(S.dirty | WhatsAppFormState.dirty, MENU_GUARD),
        spacing="4",
        width="100%",
        align_items="start",
        on_mount=S.ensure_loaded,
    )


def menu_step_frame() -> rx.Component:
    """The guided menu replaces the module header while its four steps are open."""
    return step_frame(
        menu_tab(),
        head=step_head(
            S.guided_title,
            step=S.guided_step,
            total=4,
            back_label=CHAT_SETTINGS_TITLE,
            on_exit=S.leave_guided,
        ),
        foot=step_foot(
            rx.cond(S.guided_step < 4, "Siguiente", PUBLISH_BUTTON),
            step=S.guided_step,
            on_primary=S.guided_primary,
            on_back=S.guided_back,
            on_later=S.save_for_later,
            primary_disabled=S.saving | S.publishing | ((S.guided_step == 4) & ~S.can_publish),
            primary_loading=S.saving | S.publishing,
            reason=rx.cond(S.guided_step == 4, S.publish_block_reason, ""),
            # Just published: what comes next, in the step's body, is the filled button.
            primary_variant=rx.cond((S.guided_step == 4) & S.just_published, "soft", "solid"),
        ),
        # The editor and the preview own native inputs; history uses flow_sync and
        # the route's existing POP listener, so changing steps need not remount them.
        step=1,
        direction=S.guided_direction,
    )
