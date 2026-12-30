"""The open WhatsApp chat (WA-11, QUA-210): where a person attends one WhatsApp
conversation — read, answer, take over from the menu, assign, close.

**One place (m-25029798, m-25029799).** The open chat is ONE piece —
`whatsapp_chat_pane()` plus `whatsapp_chat_layers()` — mounted only beside the single list
of «Por responder» (`conversations_page.messages_tab`), where an Instagram chat opens too:
two panes on desktop, one at a time under 768 px with «‹ Por responder»
(`.q-wa-chats--open` in `assets/qualify-inbox.css`). WhatsApp's own chat list on
`/whatsapp` is gone (m-25029799): that list lists every chat. States are TONES through
`signal_pill` / `tone_badge` / `callout`; content loading is a skeleton, work in progress
(sending) is the button's own `loading`.

Data: `WhatsAppChatsState` over `whatsapp_chats_provider.ChatsGateway` (in process,
`tenant_session`), VMs from `whatsapp_chats_vm.py`. Inbound media (0061) renders as a
control inside the bubble and is fetched only on click (`request_media`): an image shows
a thumbnail and opens in the lightbox, an audio gets a player, a video / document opens
in a new tab. Failures read by tone (`neutral` gone, `warn` retry); a message whose
bytes were never captured keeps the neutral chip.

**Expired chat (m-24848535).** Once 24 hours have passed, the composer gives way to the
notice and «Enviar un mensaje aprobado», which opens a `drawer` (full screen on a phone)
listing only what this person may receive: follow-ups after a chat, promotions only with
their explicit acceptance — otherwise «Para enviarle promociones, esta persona tiene que
aceptar recibirlas.» and, only when an approved message to ask exists, «Pedirle que
acepte». Picking one shows how it arrives and the values it needs; it leaves only with the
owner's «Enviar» (N13). Every target is at least 2.75 rem (44 px) tall (N12).
"""

from __future__ import annotations

from collections.abc import Callable

import reflex as rx

from .chat_plus_picks import (
    caption_editor,
    link_button,
    pick_directions,
    pick_grid_skeleton,
    pick_list,
    pick_load_error,
    pick_offer,
    pick_payments,
    pick_products,
    product_card,
    product_src,
    video_mark,
)
from .chat_row_vm import CHANNEL_WHATSAPP
from .chat_sent_preview_vm import (
    LESS_OPTIONS,
    OPTION_SECTION,
    OPTIONS_HINT,
    PREVIEW_OPTIONS,
    PREVIEW_STICKER,
    PREVIEW_VIDEO,
    SENT_IMAGE_ALT,
    OptionVM,
)
from .chat_thread import (
    PHONE_ONLY_CLASS,
    back_button,
    bubble_meta,
    close_button,
    message_row,
    order_strip,
    phone_menu_rows,
    state_pill,
    thread_body,
    thread_entry,
    thread_frame,
    thread_header,
    thread_scroll,
    thread_talk,
    window_text,
)
from .chat_thread_vm import (
    ASSIGN_LABEL,
    BUBBLE_LINK_HIGH_CONTRAST,
    CLOSE_LABEL,
    MORE_ACTIONS_LABEL,
    REOPEN_LABEL,
    SETTINGS_LABEL,
    UNASSIGNED_LABEL,
    WHATSAPP_SETTINGS_HREF,
)
from .connection_copy import WHATSAPP_SUPPORT_LINK
from .r2_media import BACKEND_BASE
from .reply_box import (
    plus_menu,
    reply_box,
    reply_box_shell,
    reply_field,
    reply_tool,
    send_button,
)
from .reply_box_vm import (
    BUTTONS_LABEL,
    FIELD_PLACEHOLDER,
    MENU_PAUSE_NOTE,
    TOOL_BUTTONS,
    UNCONFIRMED_NOTICE,
    WA_REPLY_FIELD_ID,
    WHATSAPP_BOX,
    draws,
)
from .ui import (
    button_link,
    callout,
    card,
    chat_bubble,
    choice_card,
    choice_card_check,
    drawer,
    dropzone,
    empty_state,
    media_thumb,
    menu_item,
    mono,
    more_menu,
    signal_pill,
    skeleton_rows,
    tone_badge,
)
from .ui import tokens as T
from .ui.flow_history import flow_sync
from .ui.steps import step_progress
from .whatsapp_chats_state import UNASSIGNED, WhatsAppChatsState
from .whatsapp_chats_vm import (
    ADD_PHOTO_LABEL,
    ADD_PRODUCT_LABEL,
    ALREADY_QUEUED_NOTICE,
    ASK_CONSENT_LABEL,
    COMPOSE_BUTTONS,
    CONFIRM_ORDER_LABEL,
    CREATE_AGAIN_LABEL,
    CREATE_APPROVED_LABEL,
    CREATE_APPROVED_ROUTE,
    CREATE_PIECE_LABEL,
    CREATE_PIECE_ROUTE,
    CUSTOMER_NOTE_LABEL,
    MAX_BUTTON_TITLE_CHARS,
    MAX_PHOTO_BYTES,
    MEDIA_AUDIO,
    MEDIA_IMAGE,
    MEDIA_SOURCE_CARDS,
    MEDIA_VIDEO,
    MENU_EMPTY,
    MENU_NOT_ACTIVE,
    MENU_RESUMES_NOTE,
    MENU_SETUP_LABEL,
    MENU_SETUP_ROUTE,
    NEW_PRODUCT_ROUTE,
    NO_APPROVED_EMPTY,
    NO_FOLLOWUPS,
    NO_PERMISSION_NOTICE,
    NO_PHOTO_NOTICE,
    NO_PIECES_EMPTY,
    NO_UNAPPROVED_EMPTY,
    NOTE_MORE_LABEL,
    OFFER_BADGE,
    PAYMENT_CONFIRM_HINT,
    PAYMENT_CONFIRM_NOT_YET,
    PAYMENT_CONFIRM_SEND,
    PAYMENT_MARK_SILENT,
    PAYMENT_MESSAGE_LABEL,
    PAYMENT_NOT_FOUND_BUTTON,
    PAYMENT_RECEIVED_BUTTON,
    PAYMENTS_CHANGE,
    PHOTO_CHANGE_LABEL,
    PHOTO_HELP,
    PHOTO_PICK_LABEL,
    PHOTO_TYPES,
    PICK_BACK,
    PICK_BACK_TO_CHAT,
    PICK_DIRECTIONS,
    PICK_FLOW,
    PICK_MEDIA,
    PICK_MENU,
    PICK_OFFER,
    PICK_PAYMENTS,
    PICK_PHOTO,
    PICK_PIECES,
    PICK_PRODUCTS,
    PICK_SEASONAL,
    PIECE_TABS,
    PIECES_APPROVED,
    PRICE_MISMATCH_HREF,
    PRICE_MISMATCH_LINK,
    PRODUCTS_ROUTE,
    PROMOTIONS_NEED_CONSENT,
    RETRY_LABEL,
    SEASONAL_CAPTION_LABEL,
    SEASONAL_CREATE_ACTION,
    SEASONAL_CREATE_HREF,
    SEASONAL_EARLIER,
    SEASONAL_EMPTY_TEXT,
    SEASONAL_EMPTY_TITLE,
    SEASONAL_FAILED,
    SEASONAL_PENDING_ACTION,
    SEASONAL_PENDING_HREF,
    SEASONAL_PENDING_TEXT,
    SEASONAL_PRODUCTS,
    SEASONAL_STICKER_ALONE,
    SEASONAL_STICKERS_TAB,
    SEASONAL_VIDEOS_TAB,
    SEE_UNAPPROVED_LABEL,
    SEND_APPROVED_DESCRIPTION,
    SEND_APPROVED_LABEL,
    TEMPLATE_BACK_LABEL,
    TEMPLATE_FIELDS_LABEL,
    TEMPLATE_PREVIEW_LABEL,
    UNAPPROVED_WARNING,
    UNLINKED_CODE_LABEL,
    VIDEO_BADGE,
    VIDEO_HEAVY_PILL,
    VIDEO_TOO_LARGE,
    VIEW_ON_MAP,
    WINDOW_CLOSED_NOTICE,
    AgentVM,
    MessageVM,
    OrderFieldVM,
    OrderLineVM,
    PieceCardVM,
    PreviousOrderVM,
    ProductCardVM,
    SeasonalPickVM,
    TemplateChoiceVM,
    TemplateFieldVM,
)

S = WhatsAppChatsState
_TONES = ("ok", "warn", "error", "info", "neutral")

#: Live chats refresh faster than /inbox's 45 s: 15 s, client-side, unmounted with the tab.
_REFRESH_MS = 15_000
T.TAP = T.TAP
#: WhatsApp gives no profile picture: the header shows the initials or the person icon.
_NO_PICTURE: rx.Var[str] = rx.Var.create("")


# ======================================================================================
# Tone helpers (the VM ships the tone as data; the system needs it at build time)
# ======================================================================================


def _banner(message: rx.Var[str], tone: rx.Var[str]) -> rx.Component:
    return rx.cond(
        message != "",
        rx.match(
            tone,
            *[(t, callout(message, t)) for t in _TONES[:-1]],
            callout(message, "neutral"),
        ),
        rx.fragment(),
    )


def _heartbeat() -> rx.Component:
    """The 15 s refresh — `react-moment`'s own interval, hidden, gone with the open chat
    that mounts it (`whatsapp_chat_layers`)."""
    return rx.moment(interval=_REFRESH_MS, on_change=lambda _tick: S.refresh, display="none")


# ======================================================================================
# Conversation: header + actions
# ======================================================================================


def _back_button() -> rx.Component:
    """N7: «‹ Por responder», on every size, as Instagram's (m-25029798: the chat opens
    only beside the single list of «Por responder»)."""
    return back_button(S.back_to_inbox)


def _assign_item(agent: AgentVM) -> rx.Component:
    current = S.open_thread.agent_id == agent.user_id
    return menu_item(
        agent.name,
        rx.cond(current, rx.icon("check", size=T.ICON_SM), rx.icon("user-round", size=T.ICON_SM)),
        on_click=S.assign_to(agent.user_id),
        disabled=S.acting != "",
        custom_attrs={"aria-current": rx.cond(current, "true", "false")},
    )


def _assign_menu() -> rx.Component:
    """«Asignar» (m-25027371): only when the business has more than one person with
    access (`chat_thread_vm.show_assign`); the person attending it is checked."""
    unassigned = S.open_thread.agent_id == ""
    return rx.cond(
        S.show_assign,
        rx.fragment(
            rx.menu.sub(
                rx.menu.sub_trigger(
                    rx.hstack(
                        rx.icon("user-round-plus", size=T.ICON_SM),
                        rx.text(ASSIGN_LABEL),
                        spacing="2",
                        align="center",
                    ),
                    min_height=T.TAP,
                ),
                rx.menu.sub_content(
                    menu_item(
                        UNASSIGNED_LABEL,
                        rx.cond(
                            unassigned,
                            rx.icon("check", size=T.ICON_SM),
                            rx.icon("user-round-x", size=T.ICON_SM),
                        ),
                        on_click=S.assign_to(UNASSIGNED),
                        disabled=S.acting != "",
                    ),
                    rx.foreach(S.agents, _assign_item),
                ),
            ),
            rx.menu.separator(),
        ),
        rx.fragment(),
    )


def _more_menu() -> rx.Component:
    """«⋯» (m-25027371): Asignar · Cerrar / Reabrir · Ajustes de este canal. The same
    events as the header buttons it replaces (`_act` → the channel's services)."""
    thread = S.open_thread
    return more_menu(
        phone_menu_rows(thread.subtitle, _mode_switch(_mode_menu_item)),
        _assign_menu(),
        rx.cond(
            thread.is_closed,
            menu_item(
                REOPEN_LABEL,
                "rotate-ccw",
                on_click=S.reopen_conversation,
                disabled=S.acting != "",
            ),
            menu_item(
                CLOSE_LABEL,
                "archive",
                on_click=S.close_conversation,
                disabled=S.acting != "",
            ),
        ),
        rx.menu.separator(),
        menu_item(
            SETTINGS_LABEL,
            "settings",
            on_click=rx.redirect(WHATSAPP_SETTINGS_HREF),
        ),
        label=MORE_ACTIONS_LABEL,
    )


def _action_button(
    label: str, icon: str, on_click: rx.event.EventHandler, action: str
) -> rx.Component:
    return rx.button(
        rx.icon(icon, size=T.ICON_SM),
        label,
        on_click=on_click,
        loading=S.acting == action,
        disabled=(S.acting != "") & (S.acting != action),
        variant="soft",
        size="2",
        min_height=T.TAP,
        **T.tone_scheme("neutral"),
    )


def _mode_switch(
    draw: Callable[[str, str, rx.event.EventHandler, str], rx.Component],
) -> rx.Component:
    """«Tomar el control» / «Devolver al menú»: one source (words, icon, event) for the
    header's button and the phone's «⋯» entry (m-25418630)."""
    return rx.cond(
        S.open_thread.automation_paused,
        draw("Devolver al menú", "bot", S.resume_menu, "resume"),
        draw("Tomar el control", "hand", S.take_over, "takeover"),
    )


def _mode_menu_item(
    label: str, icon: str, on_click: rx.event.EventHandler, action: str
) -> rx.Component:
    return menu_item(
        label, icon, on_click=on_click, disabled=S.acting != "", class_name=PHONE_ONLY_CLASS
    )


def _conversation_header() -> rx.Component:
    """The shared header (`chat_thread.thread_header`): back, avatar + name + number,
    «⋯»; WhatsApp · until when the owner can write · payment · who answers · «Cerrado».
    «Tomar el control» / «Devolver al menú» stay in sight under it until the «quién
    responde» strip (BU-B8) takes them; on a phone they are the first entry of «⋯»."""
    thread = S.open_thread
    return thread_header(
        channel=CHANNEL_WHATSAPP,
        chat_id=S.open_thread_id,
        title=thread.title,
        initials=thread.initials,
        avatar_url=_NO_PICTURE,
        subtitle=rx.cond(thread.subtitle != "", mono(thread.subtitle, size="1"), rx.fragment()),
        window=window_text(thread.window_line, thread.window_line_tone),
        pills=(
            state_pill(S.payment.label, S.payment.tone),
            # «Pago por revisar» already says it (an order's receipt).
            rx.cond(
                S.payment.status == "review", rx.fragment(), state_pill(thread.proof_label, "warn")
            ),
            state_pill(thread.mode_label, thread.mode_tone),
        ),
        is_closed=thread.is_closed,
        back=_back_button(),
        close=close_button(S.back_to_inbox),
        actions=rx.hstack(
            _mode_switch(_action_button),
            width="100%",
            align="center",
            spacing="2",
            flex_wrap="wrap",
        ),
        menu=_more_menu(),
    )


# ======================================================================================
# Conversation: order card
# ======================================================================================


def _order_line(line: OrderLineVM) -> rx.Component:
    """One product. A cart line may add a muted second line: its catalog code (a product
    not in Galería) or «En tu Galería tiene otro precio» (m-25018684, spec §1)."""
    return rx.vstack(
        rx.hstack(
            rx.text(line.label, size="2", flex="1", min_width="0"),
            rx.text(line.amount, size="2", class_name="q-nums", white_space="nowrap"),
            width="100%",
            spacing="3",
        ),
        rx.cond(
            line.code != "",
            rx.flex(
                rx.text(UNLINKED_CODE_LABEL, size="1", color=T.TEXT_MUTED),
                mono(line.code, size="1", overflow_wrap="anywhere", color=T.TEXT_MUTED),
                gap="0.25rem",
                wrap="wrap",
                align="baseline",
            ),
        ),
        rx.cond(
            line.price_note != "",
            rx.text(line.price_note, size="1", color=T.TEXT_MUTED),
        ),
        spacing="0",
        width="100%",
    )


def _previous_order(entry: PreviousOrderVM) -> rx.Component:
    """An archived order: read only — no title, no badge, no buttons (decision 3)."""
    return rx.vstack(
        rx.text(entry.origin_label, size="1", color=T.TEXT_MUTED),
        rx.text(
            entry.items_line,
            size="2",
            width="100%",
            overflow="hidden",
            text_overflow="ellipsis",
            white_space="nowrap",
        ),
        rx.hstack(
            rx.text(entry.summary_label, size="1", class_name="q-nums"),
            rx.cond(
                entry.payment_label != "",
                signal_pill(entry.payment_label, entry.payment_tone),
            ),
            spacing="2",
            align="center",
            flex_wrap="wrap",
        ),
        rx.cond(entry.confirm_line != "", rx.text(entry.confirm_line, size="1")),
        spacing="1",
        width="100%",
        min_width="0",
    )


def _previous_orders() -> rx.Component:
    """«N pedidos anteriores»: always closed at first; the current order leads."""
    order = S.order
    return rx.cond(
        order.previous.length() > 0,
        rx.el.details(
            rx.el.summary(
                rx.text(order.previous_label, size="2", as_="span"),
                # list-item keeps the native ▸/▾ marker (flex would hide it); the padding
                # brings the tap target to 44 px.
                min_height="44px",
                padding_y="0.75rem",
                cursor="pointer",
            ),
            rx.vstack(
                rx.foreach(order.previous, _previous_order),
                spacing="3",
                width="100%",
                padding_top="0.25rem",
            ),
            width="100%",
            padding_top="0.25rem",
            border_top=T.BORDER,
        ),
    )


def _order_field(f: OrderFieldVM) -> rx.Component:
    return rx.hstack(
        rx.text(f.label, size="2", color=T.TEXT_MUTED, min_width="6rem"),
        rx.text(f.value, size="2", flex="1", min_width="0", overflow_wrap="anywhere"),
        width="100%",
        spacing="3",
        align="baseline",
    )


def _customer_note() -> rx.Component:
    """The cart's «Nota del cliente»: label above, full width, the customer's line breaks
    kept; a long note shows its start and folds the rest (44 px summary)."""
    order = S.order
    return rx.cond(
        order.note != "",
        rx.vstack(
            rx.text(CUSTOMER_NOTE_LABEL, size="2", color=T.TEXT_MUTED),
            rx.text(order.note, size="2", white_space="pre-line", overflow_wrap="anywhere"),
            rx.cond(
                order.note_rest != "",
                rx.el.details(
                    rx.el.summary(
                        rx.text(NOTE_MORE_LABEL, size="2", as_="span"),
                        min_height="44px",
                        padding_y="0.75rem",
                        cursor="pointer",
                    ),
                    rx.text(
                        order.note_rest,
                        size="2",
                        white_space="pre-line",
                        overflow_wrap="anywhere",
                    ),
                    width="100%",
                ),
            ),
            spacing="1",
            width="100%",
            align_items="start",
        ),
    )


def _payment_received_button(**style: str) -> rx.Component:
    return rx.button(
        rx.icon("badge-check", size=T.ICON_SM),
        PAYMENT_RECEIVED_BUTTON,
        on_click=S.open_payment_confirm,
        size="3",
        min_height=T.TAP,
        **style,
    )


def _payment_block() -> rx.Component:
    """m-24955648 (spec §4): «Paga con: …», then «Pago recibido» (the sheet shows the
    exact message before anything goes out) and «No lo encuentro» (nothing is sent: the
    text goes into the composer)."""
    pay = S.payment
    return rx.cond(
        pay.present,
        rx.vstack(
            rx.hstack(
                rx.icon("wallet", size=T.ICON_SM, color=T.TEXT_MUTED),
                rx.text(pay.method_line, size="2", weight="medium"),
                rx.cond(pay.label != "", signal_pill(pay.label, pay.tone), rx.fragment()),
                spacing="2",
                align="center",
                flex_wrap="wrap",
            ),
            rx.cond(
                pay.help_line != "",
                rx.text(pay.help_line, size="2", color=T.TEXT_MUTED),
                rx.fragment(),
            ),
            rx.cond(
                pay.can_confirm,
                rx.cond(
                    # No payment data went out yet: nothing to look for in the bank.
                    pay.help_line != "",
                    _payment_received_button(variant="soft", **T.tone_scheme("neutral")),
                    rx.hstack(
                        # Soft: «Enviar», in the reply box below, is the screen's one filled
                        # button (§10.20-3, m-25418620).
                        _payment_received_button(variant="soft"),
                        rx.button(
                            PAYMENT_NOT_FOUND_BUTTON,
                            on_click=S.payment_not_found,
                            disabled=~S.can_compose,
                            variant="soft",
                            size="3",
                            min_height=T.TAP,
                            **T.tone_scheme("neutral"),
                        ),
                        spacing="2",
                        flex_wrap="wrap",
                    ),
                ),
                rx.text(pay.confirmed_line, size="2", color=T.tone_color("ok", 11)),
            ),
            spacing="2",
            width="100%",
            align_items="start",
            padding_top="0.5rem",
            border_top=T.BORDER,
        ),
        rx.fragment(),
    )


def _payment_confirm_dialog() -> rx.Component:
    """«¿Ya te llegó el pago de María?»: the message, editable, and the owner's tap. With
    the 24 h window closed it cannot go out: «Marcar pagado sin avisar» instead."""
    return rx.dialog.root(
        rx.dialog.content(
            rx.vstack(
                rx.dialog.title(S.pay_confirm_title, margin="0"),
                rx.text(PAYMENT_CONFIRM_HINT, size="2", color=T.TEXT_MUTED),
                rx.cond(
                    S.pay_window_closed,
                    rx.fragment(),
                    rx.vstack(
                        rx.el.label(
                            rx.text(PAYMENT_MESSAGE_LABEL, size="2", weight="medium"),
                            html_for="q-pay-confirm-message",
                        ),
                        rx.text_area(
                            id="q-pay-confirm-message",
                            value=S.pay_message,
                            on_change=S.set_pay_message,
                            rows="3",
                            size="3",
                            width="100%",
                        ),
                        spacing="1",
                        width="100%",
                    ),
                ),
                rx.cond(
                    S.pay_error != "",
                    rx.cond(
                        S.pay_window_closed,
                        callout(S.pay_error, "warn"),
                        callout(S.pay_error, "error"),
                    ),
                ),
                rx.flex(
                    rx.button(
                        PAYMENT_CONFIRM_NOT_YET,
                        on_click=S.set_payment_confirm_open(False),
                        variant="soft",
                        size="3",
                        min_height=T.TAP,
                        disabled=S.pay_busy,
                        **T.tone_scheme("neutral"),
                    ),
                    rx.cond(
                        S.pay_window_closed,
                        rx.button(
                            PAYMENT_MARK_SILENT,
                            on_click=S.mark_paid_silent,
                            loading=S.pay_busy,
                            size="3",
                            min_height=T.TAP,
                        ),
                        rx.button(
                            rx.icon("send", size=T.ICON_SM),
                            PAYMENT_CONFIRM_SEND,
                            on_click=S.confirm_payment,
                            loading=S.pay_busy,
                            size="3",
                            min_height=T.TAP,
                        ),
                    ),
                    spacing="2",
                    justify="end",
                    wrap="wrap",
                    width="100%",
                ),
                spacing="3",
                width="100%",
            ),
            max_width="28rem",
        ),
        open=S.pay_confirm_open,
        on_open_change=S.set_payment_confirm_open,
    )


def _confirm_order_block() -> rx.Component:
    """m-25379654: what will happen to the stock, then the owner's tap. Sends nothing."""
    order = S.order
    return rx.cond(
        order.confirm_key != "",
        rx.vstack(
            rx.foreach(order.confirm_notices, lambda notice: callout(notice, "warn")),
            rx.text(order.confirm_hint, size="2"),
            rx.button(
                rx.icon("check", size=T.ICON_SM),
                CONFIRM_ORDER_LABEL,
                on_click=S.confirm_order(order.confirm_key),
                loading=S.acting == "confirm_order",
                variant="soft",
                size="3",
                min_height=T.TAP,
            ),
            # The chat's banner already announces it (`live=False`).
            rx.cond(S.confirm_error != "", callout(S.confirm_error, "warn", live=False)),
            spacing="2",
            width="100%",
            align_items="start",
        ),
        rx.cond(
            order.owner_confirmed_label != "",
            rx.text(order.owner_confirmed_label, size="2", color=T.tone_color("ok", 11)),
        ),
    )


def _order_card() -> rx.Component:
    """m-25027371 (UX §4 point 9): the order folds into a strip «Pedido · 3 productos ·
    $45.000 COP · Pago por revisar»; one tap opens today's card inside, unchanged."""
    return rx.cond(
        S.order.present,
        order_strip(S.order_strip_label, _order_card_body()),
        rx.cond(S.payment.present, card(_payment_block(), padding="1rem"), rx.fragment()),
    )


def _order_card_body() -> rx.Component:
    order = S.order
    return rx.fragment(
        card(
            rx.vstack(
                rx.hstack(
                    rx.icon("shopping-bag", size=T.ICON_MD, color=T.tone_color("ok", 11)),
                    rx.text(order.title, size="2", weight="bold"),
                    tone_badge(order.items_label, "ok"),
                    rx.spacer(),
                    rx.text(order.confirmed_label, size="1", color=T.TEXT_MUTED),
                    width="100%",
                    align="center",
                    spacing="2",
                    flex_wrap="wrap",
                ),
                rx.cond(
                    order.pickup_label != "",
                    tone_badge(order.pickup_label, "info", icon="store"),
                ),
                rx.vstack(rx.foreach(order.lines, _order_line), spacing="1", width="100%"),
                rx.cond(
                    order.truncated_line != "",
                    rx.text(order.truncated_line, size="1", color=T.TEXT_MUTED),
                ),
                rx.cond(
                    order.total_label != "",
                    rx.hstack(
                        rx.text(order.total_caption, size="2", weight="bold", flex="1"),
                        rx.text(
                            order.total_label,
                            size="3",
                            weight="bold",
                            class_name="q-nums",
                            text_align="right",
                        ),
                        width="100%",
                        align="baseline",
                    ),
                ),
                rx.cond(
                    order.price_notice != "",
                    rx.vstack(
                        callout(order.price_notice, "warn"),
                        rx.link(
                            PRICE_MISMATCH_LINK,
                            href=PRICE_MISMATCH_HREF,
                            size="2",
                            min_height=T.TAP,
                            display="inline-flex",
                            align_items="center",
                        ),
                        spacing="1",
                        width="100%",
                    ),
                ),
                rx.cond(
                    order.collected.length() > 0,
                    rx.vstack(rx.foreach(order.collected, _order_field), spacing="1", width="100%"),
                    rx.fragment(),
                ),
                _customer_note(),
                rx.cond(
                    order.charge_hint != "",
                    rx.text(order.charge_hint, size="2", color=T.TEXT_MUTED),
                ),
                _confirm_order_block(),
                _payment_block(),
                rx.hstack(
                    rx.button(
                        rx.icon("package-check", size=T.ICON_SM),
                        rx.cond(S.order_ready_sent, "Avisar de nuevo", "Pedido listo"),
                        on_click=S.send_order_ready,
                        loading=S.sending,
                        disabled=~S.can_compose,
                        variant="soft",
                        size="2",
                        min_height=T.TAP,
                    ),
                    rx.text(
                        rx.cond(
                            S.order_ready_sent,
                            "Ya le avisaste a este cliente.",
                            order.ready_hint,
                        ),
                        size="1",
                        color=T.TEXT_MUTED,
                    ),
                    align="center",
                    spacing="3",
                    flex_wrap="wrap",
                ),
                rx.cond(
                    order.unlinked_notice != "",
                    rx.text(order.unlinked_notice, size="1", color=T.TEXT_MUTED),
                ),
                _previous_orders(),
                spacing="3",
                width="100%",
            ),
            padding="1rem",
        ),
    )


# ======================================================================================
# Conversation: messages
# ======================================================================================


def _bubble_meta(m: MessageVM) -> rx.Component:
    """Time + status mark (the shared `chat_thread.bubble_meta`: colours from the sheet,
    the word as the mark's accessible name)."""
    return bubble_meta(
        time_label=m.time_label,
        tick=m.tick,
        tick_label=m.tick_label,
        error_label=m.error_label,
    )


def _media_icon(m: MessageVM) -> rx.Component:
    return rx.cond(
        m.media_notice_tone == "warn",
        rx.icon("refresh-cw", size=T.ICON_SM),
        rx.match(
            m.media_control,
            (MEDIA_IMAGE, rx.icon("image", size=T.ICON_SM)),
            (MEDIA_AUDIO, rx.icon("play", size=T.ICON_SM)),
            (MEDIA_VIDEO, rx.icon("video", size=T.ICON_SM)),
            rx.icon("download", size=T.ICON_SM),
        ),
    )


def _media_link(m: MessageVM, label: rx.Var[str] | str, icon: str) -> rx.Component:
    """A video / document already resolved: a plain link, so a second open needs no
    round trip (and no popup blocker sits between the click and the tab)."""
    return rx.link(
        rx.hstack(
            rx.icon(icon, size=T.ICON_SM),
            rx.text(label, size="2"),
            spacing="2",
            align="center",
        ),
        href=m.media_src,
        is_external=True,
        rel="noopener noreferrer",
        high_contrast=BUBBLE_LINK_HIGH_CONTRAST,
        underline="always",
    )


def _media_view(m: MessageVM) -> rx.Component:
    """What a fresh URL renders as, by control."""
    return rx.match(
        m.media_control,
        (
            MEDIA_IMAGE,
            rx.box(
                media_thumb(
                    m.media_src,
                    width="min(15rem, 60vw)",
                    height="11rem",
                    alt="Imagen recibida por WhatsApp",
                    custom_attrs={"referrerpolicy": "no-referrer"},
                ),
                on_click=S.open_lightbox(m.message_id),
                role="button",
                tab_index=0,
                aria_label="Ampliar imagen",
                cursor="zoom-in",
            ),
        ),
        (
            MEDIA_AUDIO,
            rx.el.audio(
                src=m.media_src,
                controls=True,
                preload="metadata",
                aria_label="Audio recibido por WhatsApp",
                # The bubble caps its own width; the player must shrink inside it.
                style={"width": "17rem", "max_width": "100%", "display": "block"},
            ),
        ),
        (MEDIA_VIDEO, _media_link(m, "Abrir video", "external-link")),
        _media_link(m, m.media_action, "download"),
    )


def _media_notice(m: MessageVM) -> rx.Component:
    color = rx.cond(m.media_notice_tone == "warn", T.tone_color("warn", 11), T.TEXT_MUTED)
    return rx.hstack(
        rx.cond(
            m.media_notice_tone == "warn",
            rx.icon("triangle-alert", size=T.ICON_SM, color=T.tone_color("warn", 11)),
            rx.icon("circle-slash", size=T.ICON_SM, color=T.TEXT_MUTED),
        ),
        rx.text(m.media_notice, size="1", color=color),
        spacing="2",
        align="center",
    )


def _media_block(m: MessageVM) -> rx.Component:
    """Inbound media: the button until clicked, then the view (or the failure)."""
    return rx.vstack(
        rx.cond(m.media_src != "", _media_view(m), rx.fragment()),
        rx.cond(m.media_notice != "", _media_notice(m), rx.fragment()),
        rx.cond(
            m.media_can_request,
            rx.button(
                _media_icon(m),
                m.media_action,
                on_click=S.request_media(m.message_id),
                loading=m.media_loading,
                variant="soft",
                size="1",
                min_height=T.TAP,
                **T.tone_scheme("neutral"),
            ),
            rx.fragment(),
        ),
        spacing="2",
        align_items="start",
    )


# --------------------------------------------------------------------------------------
# What the customer received (founder's report 2026-11-30, `chat_sent_preview_vm`)
# --------------------------------------------------------------------------------------


def _option_line(option: OptionVM) -> rx.Component:
    """One line of a menu message as the customer saw it — UX review of 72e5c85c: a plain
    line «· Mixto» in the hint grey (no box, no accent), the row's description under it,
    a section's title as a quiet heading. Nothing here is a control."""
    return rx.match(
        option.kind,
        (
            OPTION_SECTION,
            rx.text(
                option.title,
                size="1",
                weight="medium",
                class_name="q-chat-option-section",
                role="listitem",
            ),
        ),
        rx.box(
            rx.text("· " + option.title, size="2"),
            rx.cond(
                option.description != "",
                rx.text(option.description, size="1", class_name="q-chat-option-detail"),
                rx.fragment(),
            ),
            class_name="q-chat-option",
            role="listitem",
        ),
    )


def _sent_options(m: MessageVM) -> rx.Component:
    """The list's button and its sections and rows, or the reply buttons — named
    «Opciones que vio tu cliente» so the owner reads them as a copy, not as controls. The
    first three show; «Ver las N opciones más» unfolds the rest (display only)."""
    expanded = S.expanded_options.contains(m.message_id)
    return rx.vstack(
        rx.hstack(
            rx.icon("eye", size=T.ICON_SM, aria_hidden="true"),
            rx.text(OPTIONS_HINT, size="1"),
            spacing="1",
            align="center",
            class_name="q-chat-options-hint",
        ),
        rx.cond(
            m.preview_list_label != "",
            rx.text("· " + m.preview_list_label, size="2", class_name="q-chat-option"),
            rx.fragment(),
        ),
        rx.vstack(
            rx.cond(
                expanded,
                rx.foreach(m.preview_options, _option_line),
                rx.foreach(m.preview_options_head, _option_line),
            ),
            spacing="1",
            width="100%",
            role="list",
            aria_label=OPTIONS_HINT,
        ),
        rx.cond(
            m.preview_more_label != "",
            rx.button(
                rx.cond(expanded, LESS_OPTIONS, m.preview_more_label),
                on_click=S.toggle_options(m.message_id),
                variant="ghost",
                size="1",
                type="button",
                min_height=T.TAP,
                aria_expanded=rx.cond(expanded, "true", "false"),
                **T.tone_scheme("neutral"),
            ),
            rx.fragment(),
        ),
        spacing="1",
        width="100%",
        class_name="q-chat-options",
    )


def _sent_file(m: MessageVM) -> rx.Component:
    """The sticker (bare, animated when its file is), the photo (a real button → the
    lightbox, so Enter and Space work) or the video (a player, muted until the owner plays
    it); the placeholder line when the copy is gone or could not be checked."""
    src = BACKEND_BASE + m.preview_src
    view = rx.match(
        m.preview_kind,
        (
            PREVIEW_STICKER,
            rx.image(
                src=src,
                alt=m.preview_alt,
                class_name="q-chat-sent-sticker",
                loading="lazy",
            ),
        ),
        (
            PREVIEW_VIDEO,
            rx.el.video(
                src=src,
                controls=True,
                muted=True,
                preload="metadata",
                plays_inline=True,
                aria_label=m.preview_alt,
                class_name="q-chat-sent-media",
            ),
        ),
        rx.el.button(
            rx.image(
                src=src,
                alt=m.preview_alt,
                class_name="q-chat-sent-media",
                loading="lazy",
            ),
            type="button",
            on_click=S.open_lightbox(m.message_id),
            title="Ampliar foto",
            class_name="q-chat-sent-open",
        ),
    )
    return rx.cond(
        m.preview_src != "",
        view,
        rx.hstack(
            rx.icon("image-off", size=T.ICON_SM, flex_shrink="0", aria_hidden="true"),
            rx.text(m.preview_notice, size="1"),
            spacing="2",
            align="center",
            class_name="q-chat-options-hint",
        ),
    )


def _sent_preview(m: MessageVM) -> rx.Component:
    """Header · the file · the text · the options · footer, in the order WhatsApp
    draws them."""
    return rx.vstack(
        rx.cond(
            m.preview_header != "",
            rx.text(m.preview_header, size="2", weight="bold", overflow_wrap="anywhere"),
            rx.fragment(),
        ),
        rx.cond(m.preview_kind != PREVIEW_OPTIONS, _sent_file(m), rx.fragment()),
        rx.cond(
            m.text != "",
            rx.text(m.text, size="2", white_space="pre-wrap", overflow_wrap="anywhere"),
            rx.fragment(),
        ),
        rx.cond(
            m.preview_footer != "",
            rx.text(m.preview_footer, size="1", class_name="q-chat-options-hint"),
            rx.fragment(),
        ),
        rx.cond(m.preview_kind == PREVIEW_OPTIONS, _sent_options(m), rx.fragment()),
        spacing="2",
        align_items="start",
        width="100%",
    )


def _bubble_body(m: MessageVM) -> rx.Component:
    text = rx.cond(
        m.is_location,
        # m-24945889: a pin (sent with «Cómo llegar» or shared by the customer)
        rx.vstack(
            rx.hstack(
                rx.icon("map-pin", size=T.ICON_SM, aria_hidden="true"),
                rx.text(m.text, size="2", overflow_wrap="anywhere"),
                spacing="2",
                align="center",
            ),
            # Only with stored coordinates; PENDING backend: `MessageRecord.latitude/
            # longitude` do not exist yet, so today this link never shows.
            rx.cond(
                m.location_href != "",
                rx.link(
                    VIEW_ON_MAP,
                    href=m.location_href,
                    is_external=True,
                    size="2",
                    high_contrast=BUBBLE_LINK_HIGH_CONTRAST,
                    underline="always",
                ),
            ),
            spacing="1",
            align_items="start",
        ),
        rx.cond(
            m.is_media_placeholder,
            rx.cond(
                m.is_order,
                # m-25018684: a catalog cart is a real message, not a missing file.
                rx.hstack(
                    rx.icon("shopping-bag", size=T.ICON_SM, flex_shrink="0", aria_hidden="true"),
                    rx.text(m.text, size="2", overflow_wrap="anywhere"),
                    spacing="2",
                    align="center",
                ),
                rx.hstack(
                    rx.icon("paperclip", size=T.ICON_SM, color=T.TEXT_MUTED),
                    rx.text(m.text, size="1", color=T.TEXT_MUTED),
                    spacing="2",
                    align="center",
                ),
            ),
            rx.cond(
                m.text != "",
                rx.text(m.text, size="2", white_space="pre-wrap", overflow_wrap="anywhere"),
                rx.fragment(),
            ),
        ),
    )
    return rx.cond(
        m.preview_kind != "",
        _sent_preview(m),
        rx.cond(
            m.media_control != "",
            rx.vstack(_media_block(m), text, spacing="2", align_items="start"),
            text,
        ),
    )


def _lightbox_src() -> rx.Var[str]:
    """A sent photo's path is the app's own backend route; an inbound one is already a
    full public-media URL."""
    return rx.cond(S.lightbox_sent, BACKEND_BASE + S.lightbox_url, S.lightbox_url)


def _lightbox() -> rx.Component:
    """An inbound image at full size. The URL is the state's (looked up by message id),
    and it is a short-lived public-media link — the same one the HTTP route redirects to."""
    return rx.dialog.root(
        rx.dialog.content(
            rx.vstack(
                rx.hstack(
                    rx.dialog.title(
                        rx.cond(S.lightbox_sent, "Foto que enviaste", "Imagen recibida"),
                        size="3",
                        margin="0",
                    ),
                    rx.spacer(),
                    rx.link(
                        rx.hstack(
                            rx.icon("external-link", size=T.ICON_SM),
                            rx.text("Abrir original", size="2"),
                            spacing="1",
                            align="center",
                        ),
                        href=_lightbox_src(),
                        is_external=True,
                        rel="noopener noreferrer",
                    ),
                    rx.dialog.close(
                        rx.icon_button(
                            rx.icon("x", size=T.ICON_MD),
                            variant="ghost",
                            size="2",
                            aria_label="Cerrar",
                            **T.tone_scheme("neutral"),
                        ),
                    ),
                    width="100%",
                    align="center",
                    spacing="3",
                ),
                rx.image(
                    src=_lightbox_src(),
                    alt=rx.cond(S.lightbox_sent, SENT_IMAGE_ALT, "Imagen recibida por WhatsApp"),
                    width="100%",
                    max_height="75vh",
                    object_fit="contain",
                    border_radius=T.RADIUS_CONTROL,
                    custom_attrs={"referrerpolicy": "no-referrer"},
                ),
                spacing="3",
                width="100%",
            ),
            max_width="min(56rem, 94vw)",
        ),
        open=S.lightbox_url != "",
        on_open_change=S.set_lightbox_open,
    )


def _ad_origin(m: MessageVM) -> rx.Component:
    return rx.cond(
        m.ad_origin_label != "",
        rx.hstack(
            rx.icon("megaphone", size=T.ICON_SM, color=T.TEXT_FAINT, flex_shrink="0"),
            rx.text(m.ad_origin_label, size="1", color=T.TEXT_MUTED, overflow_wrap="anywhere"),
            rx.link(
                "Ver anuncio",
                href=m.ad_origin_href,
                min_height="44px",
                display="inline-flex",
                align_items="center",
                size="1",
            ),
            spacing="1",
            align="start",
            max_width="100%",
            flex_wrap="wrap",
        ),
        rx.fragment(),
    )


def _message(m: MessageVM) -> rx.Component:
    """The shared message row (`chat_thread.message_row`): the business's on the right in
    WhatsApp's soft tint, the customer's on the left with the ad it came from above; the
    day separator over the first message of a day. Keyed by message id, so only a new
    bubble plays the entrance."""
    return thread_entry(
        message_row(
            outbound=m.is_outbound,
            body=_bubble_body(m),
            meta=_bubble_meta(m),
            before=(_ad_origin(m),),
            has_before=m.ad_origin_label != "",
            # A sent sticker sits without the bubble's fill, as on the customer's phone.
            bare=(m.preview_kind == PREVIEW_STICKER) & (m.preview_src != ""),
        ),
        day_label=m.day_label,
        key=m.message_id,
    )


def _messages() -> rx.Component:
    top = rx.cond(
        S.has_more,
        rx.center(
            rx.button(
                rx.icon("chevrons-up", size=T.ICON_SM),
                "Cargar anteriores",
                on_click=S.load_older,
                loading=S.loading_older,
                variant="ghost",
                size="1",
                min_height=T.TAP,
                **T.tone_scheme("neutral"),
            ),
            width="100%",
        ),
        rx.fragment(),
    )
    return thread_scroll(top, S.messages, _message)


# ======================================================================================
# Conversation: composer
# ======================================================================================


def _button_input(index: int) -> rx.Component:
    value = {1: S.button_1, 2: S.button_2, 3: S.button_3}[index]
    return rx.hstack(
        rx.input(
            value=value,
            on_change=lambda v: S.set_button(index, v),
            placeholder=f"Botón {index}",
            aria_label=f"Botón {index}",
            max_length=MAX_BUTTON_TITLE_CHARS,
            disabled=~S.can_compose,
            size="3",
            flex="1",
        ),
        rx.text(S.button_counts[index - 1], size="1", color=T.TEXT_MUTED, class_name="q-nums"),
        width="100%",
        align="center",
        spacing="2",
    )


def _button_fields() -> rx.Component:
    """«Botones» on: the three titles ride above the text (m-25027374: the same «Botones»
    tool as Instagram's, D5)."""
    return rx.cond(
        S.compose_mode == COMPOSE_BUTTONS,
        rx.grid(
            _button_input(1),
            _button_input(2),
            _button_input(3),
            columns=rx.breakpoints(initial="1", sm="3"),
            spacing="2",
            width="100%",
        ),
        rx.fragment(),
    )


def _account_blocked() -> rx.Component:
    """m-25407368: the number is disconnected — above the box, with where to go."""
    return rx.cond(
        S.account_blocked_notice != "",
        rx.vstack(
            callout(S.account_blocked_notice, "warn"),
            rx.link(WHATSAPP_SUPPORT_LINK, href="/connections", size="2", min_height=T.TAP),
            spacing="1",
            width="100%",
        ),
        rx.fragment(),
    )


def _expired_composer() -> rx.Component:
    """m-24848535: the expired chat's way out, in place of the reply box. The header
    already says why (`window_line`, m-25027374: said once per screen)."""
    return reply_box_shell(
        WHATSAPP_BOX,
        _account_blocked(),
        rx.button(
            rx.icon("message-square-text", size=T.ICON_SM),
            SEND_APPROVED_LABEL,
            on_click=S.open_templates,
            disabled=S.account_blocked_notice != "",
            size="3",
            min_height=T.TAP,
            width=rx.breakpoints(initial="100%", sm="auto"),
        ),
    )


def _template_choice(choice: TemplateChoiceVM) -> rx.Component:
    selected = S.tpl_selected == choice.template_id
    return choice_card(
        rx.vstack(
            rx.hstack(
                rx.text(choice.title, weight="medium", size="2"),
                rx.spacer(),
                signal_pill(choice.kind_label, choice.kind_tone),
                rx.cond(selected, choice_card_check()),
                width="100%",
                align="center",
                spacing="2",
            ),
            rx.text(
                choice.preview,
                size="2",
                color=T.TEXT_MUTED,
                white_space="pre-wrap",
                text_align="left",
            ),
            spacing="1",
            width="100%",
            align="start",
        ),
        selected=selected,
        on_select=S.choose_template(choice.template_id),
        padding="0.75rem 1rem",
        width="100%",
        min_height=T.TAP,
    )


def _template_field(field: TemplateFieldVM) -> rx.Component:
    return rx.vstack(
        rx.el.label(
            rx.text(field.label, size="2", weight="medium"),
            html_for="tpl-field-" + field.id,
        ),
        rx.input(
            id="tpl-field-" + field.id,
            aria_label=field.label,
            value=field.value,
            on_change=lambda value: S.set_template_value(field.id, value),
            width="100%",
            size="3",
        ),
        rx.cond(
            field.example != "",
            rx.text(field.example, size="1", color=T.TEXT_MUTED),
        ),
        spacing="1",
        width="100%",
    )


def _promotions_notice() -> rx.Component:
    return rx.cond(
        S.tpl_promotions_blocked,
        rx.vstack(
            callout(PROMOTIONS_NEED_CONSENT, "info"),
            rx.cond(
                S.tpl_consent_id != "",
                rx.button(
                    rx.icon("hand-heart", size=T.ICON_SM),
                    ASK_CONSENT_LABEL,
                    on_click=S.ask_consent,
                    variant="soft",
                    size="3",
                    min_height=T.TAP,
                    width=rx.breakpoints(initial="100%", sm="auto"),
                ),
            ),
            spacing="2",
            width="100%",
        ),
    )


def _no_followups() -> rx.Component:
    return rx.cond(
        ~S.tpl_has_followups & ~S.tpl_no_permission,
        rx.vstack(
            callout(NO_FOLLOWUPS, "neutral"),
            button_link(
                rx.icon("plus", size=T.ICON_SM),
                CREATE_APPROVED_LABEL,
                variant="soft",
                size="3",
                min_height=T.TAP,
                href=CREATE_APPROVED_ROUTE,
                width=rx.breakpoints(initial="100%", sm="auto"),
            ),
            spacing="2",
            width="100%",
        ),
    )


def _step_label(text: str) -> rx.Component:
    return rx.text(text, size="2", weight="bold", color=T.TEXT_MUTED)


def _template_picked() -> rx.Component:
    """Step 2 of 2: the values and «Así le llega»; «Atrás» and «Enviar» are in the foot."""
    return rx.vstack(
        rx.vstack(
            rx.cond(
                S.tpl_fields.length() > 0,
                rx.vstack(
                    rx.text(TEMPLATE_FIELDS_LABEL, size="2", weight="bold"),
                    rx.foreach(S.tpl_fields, _template_field),
                    spacing="2",
                    width="100%",
                ),
            ),
            rx.text(TEMPLATE_PREVIEW_LABEL, size="2", weight="bold"),
            chat_bubble(
                rx.text(S.tpl_preview, size="2", white_space="pre-wrap"),
                direction="out",
            ),
            spacing="2",
            width="100%",
        ),
        spacing="3",
        width="100%",
    )


def _template_list() -> rx.Component:
    """Step 1 of 2: the notices and the approved messages; picking one moves on."""
    return rx.vstack(
        rx.cond(S.tpl_no_permission, callout(NO_PERMISSION_NOTICE, "warn")),
        _promotions_notice(),
        _no_followups(),
        rx.foreach(S.tpl_choices, _template_choice),
        spacing="3",
        width="100%",
    )


def _templates_body() -> rx.Component:
    return rx.cond(
        S.tpl_loading & (S.tpl_choices.length() == 0),
        skeleton_rows(3, height="4rem"),
        rx.cond(
            (S.tpl_selected != "") & S.tpl_reviewing,
            _template_picked(),
            _template_list(),
        ),
    )


def _send_notice(message: rx.Var) -> rx.Component:
    """A send panel's notice: a doubt warns, a failure is an error (m-25453522)."""
    return rx.cond(
        (message == UNCONFIRMED_NOTICE) | (message == ALREADY_QUEUED_NOTICE),
        callout(message, "warn"),
        callout(message, "error"),
    )


def _templates_footer() -> rx.Component:
    return rx.vstack(
        _account_blocked(),
        rx.cond(S.tpl_error != "", _send_notice(S.tpl_error)),
        rx.cond(S.tpl_hint != "", rx.text(S.tpl_hint, size="1", color=T.TEXT_MUTED)),
        rx.cond(
            (S.tpl_selected != "") & S.tpl_reviewing,
            rx.hstack(
                rx.button(
                    rx.icon("arrow-left", size=T.ICON_SM),
                    TEMPLATE_BACK_LABEL,
                    on_click=S.back_to_templates,
                    variant="soft",
                    size="3",
                    min_height=T.TAP,
                    **T.tone_scheme("neutral"),
                ),
                rx.spacer(),
                rx.button(
                    rx.icon("send", size=T.ICON_SM),
                    S.tpl_send_label,
                    on_click=S.send_template,
                    loading=S.tpl_sending,
                    disabled=~S.can_send_template,
                    size="3",
                    min_height=T.TAP,
                ),
                width="100%",
                align="center",
            ),
            rx.dialog.close(
                rx.button(
                    rx.cond(S.tpl_no_permission, "Cerrar", "Cancelar"),
                    variant="soft",
                    size="3",
                    min_height=T.TAP,
                    width="100%",
                    **T.tone_scheme("neutral"),
                ),
            ),
        ),
        spacing="2",
        width="100%",
    )


def _templates_drawer() -> rx.Component:
    return drawer(
        flow_sync(
            "mensaje-chat",
            rx.cond(S.tpl_reviewing, 2, 1),
            ready=S.flow_ready & ~S.tpl_loading,
            # Step 2 only: after «Atrás», another choice must not look like another draft.
            objeto=rx.cond(S.tpl_reviewing, S.tpl_selected, ""),
        ),
        _templates_body(),
        open=S.tpl_open,
        on_open_change=S.set_templates_open,
        title=SEND_APPROVED_LABEL,
        step=rx.vstack(
            step_progress(rx.cond(S.tpl_reviewing, 2, 1), 2),
            rx.text(
                rx.cond(S.tpl_reviewing, "Revisa el mensaje", "Elige el mensaje"),
                size="2",
                weight="medium",
            ),
            spacing="1",
            width="100%",
        ),
        description=SEND_APPROVED_DESCRIPTION,
        footer=_templates_footer(),
        icon="message-square-text",
    )


# ======================================================================================
# The send panel (m-24945888; the «+» since m-24955785, docs/ux-whatsapp-menu-orbit.md)
# ======================================================================================

_PHOTO_UPLOAD_ID = "wa_chat_photo"
_PHOTO_ACCEPT = {kind: list(exts) for kind, exts in PHOTO_TYPES.items()}
_CAPTION_ID = "wa-pick-caption"
_SEARCH_ID = "wa-pick-search"
_CAPTION_COUNT_ID = "wa-pick-caption-count"


def _link_button(label: str, icon: str, href: str | rx.Var[str]) -> rx.Component:
    return link_button(label, icon, href)


def _pick_grid_skeleton() -> rx.Component:
    return pick_grid_skeleton()


def _pick_load_error() -> rx.Component:
    return pick_load_error(S)


def _pick_list(body: rx.Component) -> rx.Component:
    """Loading (skeleton) → error («Reintentar») → the step's body."""
    return pick_list(S, body)


def _product_src(card: ProductCardVM) -> rx.Var:
    return product_src(card)


def _product_card(card: ProductCardVM) -> rx.Component:
    return product_card(S, card)


def _pick_products() -> rx.Component:
    return pick_products(S, search_id=_SEARCH_ID)


def _video_mark() -> rx.Component:
    return video_mark()


def _piece_thumb(card: PieceCardVM, height: str) -> rx.Component:
    return rx.box(
        media_thumb(
            card.thumb_url,
            size=None,
            width="100%",
            height=height,
            alt=card.alt,
            icon="image",
        ),
        rx.cond(card.is_video, _video_mark()),
        position="relative",
        width="100%",
    )


def _piece_card(card: PieceCardVM) -> rx.Component:
    return choice_card(
        rx.vstack(
            _piece_thumb(card, "7.5rem"),
            rx.flex(
                signal_pill(card.status_label, card.status_tone),
                rx.cond(card.is_offer, tone_badge(OFFER_BADGE, "info", icon="tag")),
                rx.cond(card.is_video, tone_badge(VIDEO_BADGE, "neutral", icon="film")),
                rx.cond(card.too_large, signal_pill(VIDEO_HEAVY_PILL, "warn")),
                wrap="wrap",
                gap="1",
            ),
            rx.text(card.title, weight="medium", size="2", text_align="left"),
            rx.cond(
                card.photos_label != "",
                rx.text(card.photos_label, size="1", color=T.TEXT_MUTED),
            ),
            rx.cond(
                card.size_label != "",
                rx.text(card.size_label, size="1", color=T.TEXT_MUTED, class_name="q-nums"),
            ),
            spacing="1",
            align="start",
            width="100%",
        ),
        selected=S.pick_selected == card.id,
        on_select=S.choose_piece(card.id),
        padding="0.5rem",
        width="100%",
        min_height=T.TAP,
    )


def _pieces_empty() -> rx.Component:
    none_title, none_line = NO_PIECES_EMPTY
    approved_title, approved_line = NO_APPROVED_EMPTY
    unapproved_title, unapproved_line = NO_UNAPPROVED_EMPTY

    def create() -> rx.Component:
        return _link_button(CREATE_PIECE_LABEL, "sparkles", CREATE_PIECE_ROUTE)

    return rx.cond(
        S.pick_pieces.length() == 0,
        empty_state("images", none_title, none_line, create()),
        rx.cond(
            S.pick_piece_tab == PIECES_APPROVED,
            empty_state(
                "images",
                approved_title,
                approved_line,
                rx.flex(
                    rx.button(
                        SEE_UNAPPROVED_LABEL,
                        on_click=S.show_unapproved,
                        variant="soft",
                        size="3",
                        min_height=T.TAP,
                        **T.tone_scheme("neutral"),
                    ),
                    create(),
                    gap="2",
                    wrap="wrap",
                    justify="center",
                ),
            ),
            empty_state("images", unapproved_title, unapproved_line, create()),
        ),
    )


def _pick_pieces() -> rx.Component:
    return _pick_list(
        rx.vstack(
            rx.cond(
                S.pick_pieces.length() > 0,
                rx.segmented_control.root(
                    *[rx.segmented_control.item(label, value=key) for key, label in PIECE_TABS],
                    value=S.pick_piece_tab,
                    on_change=S.set_piece_tab,
                    size="3",
                    width="100%",
                ),
            ),
            rx.cond(
                S.pick_visible_pieces.length() > 0,
                rx.grid(
                    rx.foreach(S.pick_visible_pieces, _piece_card),
                    columns="2",
                    spacing="2",
                    width="100%",
                ),
                _pieces_empty(),
            ),
            spacing="3",
            width="100%",
        )
    )


def _pick_payments() -> rx.Component:
    return pick_payments(S)


def _menu_bubble() -> rx.Component:
    menu = S.pick_menu
    return chat_bubble(
        rx.vstack(
            rx.cond(menu.header != "", rx.text(menu.header, size="2", weight="bold")),
            rx.text(menu.body, size="2", white_space="pre-wrap"),
            rx.cond(menu.footer != "", rx.text(menu.footer, size="1", color=T.TEXT_MUTED)),
            rx.separator(size="4"),
            rx.hstack(
                rx.icon("list", size=T.ICON_SM, aria_hidden="true"),
                rx.text(menu.button_label, size="2", weight="medium"),
                spacing="2",
                align="center",
                justify="center",
                width="100%",
                color=T.tone_color("info", 11),
            ),
            spacing="2",
            width="100%",
        ),
        direction="out",
        max_width="20rem",
        align_self="flex-end",
    )


def _pick_menu() -> rx.Component:
    return _pick_list(
        rx.cond(
            S.pick_menu.not_active,
            rx.vstack(
                callout(MENU_NOT_ACTIVE, "info"),
                _link_button(MENU_SETUP_LABEL, "list", MENU_SETUP_ROUTE),
                spacing="2",
                width="100%",
            ),
            rx.cond(
                S.pick_menu.empty,
                rx.vstack(
                    callout(MENU_EMPTY, "info"),
                    _link_button(ADD_PRODUCT_LABEL, "plus", NEW_PRODUCT_ROUTE),
                    spacing="2",
                    width="100%",
                ),
                rx.vstack(
                    _menu_bubble(),
                    rx.text(S.pick_menu.count_label, size="2", color=T.TEXT_MUTED),
                    rx.cond(
                        S.pick_menu.overflow_note != "", callout(S.pick_menu.overflow_note, "info")
                    ),
                    rx.text(MENU_RESUMES_NOTE, size="2", color=T.TEXT_MUTED),
                    spacing="3",
                    width="100%",
                ),
            ),
        )
    )


def _pick_photo_drop() -> rx.Component:
    return rx.vstack(
        dropzone(
            rx.vstack(
                rx.icon("image-plus", size=T.ICON_LG, color=T.TEXT_FAINT, aria_hidden="true"),
                rx.button(
                    rx.icon("smartphone", size=T.ICON_SM),
                    PHOTO_PICK_LABEL,
                    type="button",
                    size="3",
                    min_height=T.TAP,
                ),
                rx.text(PHOTO_HELP, size="2", color=T.TEXT_MUTED, text_align="center"),
                spacing="3",
                align="center",
                width="100%",
            ),
            upload_id=_PHOTO_UPLOAD_ID,
            on_drop=S.handle_pick_photo(rx.upload_files(upload_id=_PHOTO_UPLOAD_ID)),
            on_drop_rejected=S.pick_photo_rejected,
            accept=_PHOTO_ACCEPT,
            max_files=1,
            max_size=MAX_PHOTO_BYTES,
            disabled=S.pick_sending,
        ),
        rx.cond(S.pick_photo_error != "", callout(S.pick_photo_error, "warn")),
        spacing="3",
        width="100%",
    )


def _review_image() -> rx.Component:
    """The picture in the preview bubble, per source ("" draws nothing)."""
    src = rx.match(
        S.pick_source,
        (PICK_PRODUCTS, _product_src(S.pick_selected_product)),
        (PICK_PIECES, S.pick_selected_piece.thumb_url),
        (PICK_OFFER, S.pick_selected_piece.thumb_url),
        (PICK_PHOTO, S.pick_photo_preview),
        (PICK_PAYMENTS, S.pick_selected_payment.thumb_url),
        "",
    )
    alt = rx.match(
        S.pick_source,
        (PICK_PRODUCTS, S.pick_selected_product.alt),
        (PICK_PIECES, S.pick_selected_piece.alt),
        (PICK_OFFER, S.pick_selected_piece.alt),
        "Foto que vas a enviar",
    )
    payment_without_qr = (S.pick_source == PICK_PAYMENTS) & ~S.pick_selected_payment.has_qr
    # a video piece shows its poster with ▶: it is not played here (m-24945889 §4)
    video = ((S.pick_source == PICK_PIECES) | (S.pick_source == PICK_OFFER)) & (
        S.pick_selected_piece.is_video
    )
    return rx.cond(
        ~S.pick_as_text & ~payment_without_qr,
        rx.box(
            media_thumb(src, size=None, width="100%", height="12rem", alt=alt, icon="image"),
            rx.cond(video, _video_mark()),
            position="relative",
            width="100%",
        ),
    )


def _pick_review() -> rx.Component:
    return rx.vstack(
        rx.cond(
            S.pick_selected_piece.too_large,
            rx.vstack(
                callout(VIDEO_TOO_LARGE, "warn"),
                _link_button(CREATE_AGAIN_LABEL, "sparkles", CREATE_PIECE_ROUTE),
                spacing="2",
                width="100%",
            ),
        ),
        rx.cond(
            S.pick_as_text,
            rx.vstack(
                callout(NO_PHOTO_NOTICE, "info"),
                _link_button(
                    ADD_PHOTO_LABEL,
                    "image-plus",
                    PRODUCTS_ROUTE + "?producto=" + S.pick_selected_product.id,
                ),
                spacing="2",
                width="100%",
            ),
        ),
        chat_bubble(
            rx.vstack(
                _review_image(),
                rx.cond(
                    S.pick_preview_text != "",
                    rx.text(S.pick_preview_text, size="2", white_space="pre-wrap"),
                ),
                spacing="2",
                width="100%",
            ),
            direction="out",
            max_width="20rem",
            align_self="flex-end",
        ),
        rx.cond(
            S.pick_source == PICK_PHOTO,
            rx.button(
                rx.icon("refresh-cw", size=T.ICON_SM),
                PHOTO_CHANGE_LABEL,
                on_click=S.pick_back,
                variant="soft",
                size="3",
                min_height=T.TAP,
                **T.tone_scheme("neutral"),
            ),
        ),
        rx.cond(
            S.pick_source == PICK_PAYMENTS,
            # The card's text is not edited here (a bank account changed by mistake):
            # it is changed in Formas de pago (spec §5).
            rx.vstack(
                rx.cond(S.pick_payment_loading, skeleton_rows(rows=2, height="1.25rem")),
                rx.cond(S.pick_error != "", _pick_load_error()),
                _link_button(PAYMENTS_CHANGE, "pencil", S.payments_change_href),
                spacing="2",
                width="100%",
            ),
            _caption_editor(),
        ),
        spacing="3",
        width="100%",
    )


def _caption_editor(label: str | None = None) -> rx.Component:
    return caption_editor(S, label, caption_id=_CAPTION_ID, count_id=_CAPTION_COUNT_ID)


def _media_source_card(
    key: str,
    icon: str,
    title: str | rx.Var[str],
    line: str | rx.Var[str],
    **props: object,
) -> rx.Component:
    return choice_card(
        rx.hstack(
            rx.center(
                rx.icon(icon, size=T.ICON_MD, aria_hidden="true"),
                width="2.75rem",
                height="2.75rem",
                min_width="2.75rem",
                border_radius=T.RADIUS_CONTROL,
                **T.tone_scheme("neutral"),
                class_name="q-pick-source-icon",
            ),
            rx.vstack(
                rx.text(title, weight="medium", size="3"),
                rx.text(line, size="2", color=T.TEXT_MUTED),
                spacing="0",
                align_items="start",
            ),
            spacing="3",
            align="center",
            width="100%",
        ),
        selected=False,
        on_select=S.choose_media_source(key),
        padding="0.75rem 1rem",
        width="100%",
        min_height=T.TAP,
        **props,
    )


def _pick_media() -> rx.Component:
    """«Fotos y videos» › «¿De dónde?» (m-24945889 §1): one line per card. The stickers
    card is always the third (m-24986801 §4): with nothing approved it says so, and its
    step leads to approving or creating them."""
    return rx.vstack(
        *[_media_source_card(*card) for card in MEDIA_SOURCE_CARDS],
        _media_source_card(
            PICK_SEASONAL,
            "sticker",
            S.pick_seasonal_card,
            S.pick_seasonal_line,
            # The line is part of its name: «Stickers y videos de tu marca. Aún no tienes…»
            aria_label=S.pick_seasonal_card_name,
        ),
        spacing="2",
        width="100%",
        role="radiogroup",
    )


def _pick_seasonal_failed() -> rx.Component:
    """The list could not be read: say so and retry (never «Aún no tienes»)."""
    return rx.vstack(
        callout(SEASONAL_FAILED, "error"),
        rx.button(
            rx.icon("refresh-cw", size=T.ICON_SM),
            RETRY_LABEL,
            on_click=S.retry_pick_list,
            variant="soft",
            size="3",
            min_height=T.TAP,
            **T.tone_scheme("neutral"),
        ),
        spacing="2",
        width="100%",
    )


def _pick_seasonal_empty() -> rx.Component:
    """Nothing approved (m-24986801 §4 a): some wait for approval → «Revisarlos»;
    nothing at all → «Crear para esta temporada». Nothing is sent from here."""
    return rx.cond(
        S.pick_seasonal_pending > 0,
        empty_state(
            "sticker",
            S.pick_seasonal_pending_title,
            SEASONAL_PENDING_TEXT,
            _link_button(SEASONAL_PENDING_ACTION, "check-check", SEASONAL_PENDING_HREF),
        ),
        empty_state(
            "sticker",
            SEASONAL_EMPTY_TITLE,
            SEASONAL_EMPTY_TEXT,
            _link_button(SEASONAL_CREATE_ACTION, "sparkles", SEASONAL_CREATE_HREF),
        ),
    )


def _seasonal_tile(pick: SeasonalPickVM) -> rx.Component:
    """A sticker moves (light animated WebP); a video stays still here — no `autoplay`,
    only its first frame (`preload="metadata"`)."""
    src = BACKEND_BASE + pick.src
    return choice_card(
        rx.box(
            rx.cond(
                pick.is_video,
                rx.box(
                    rx.el.video(
                        src=src,
                        muted=True,
                        preload="metadata",
                        plays_inline=True,
                        width="100%",
                        height="100%",
                        aria_label=pick.alt,
                        class_name="q-seasonal-video",
                    ),
                    _video_mark(),
                    position="relative",
                    width="100%",
                    height="100%",
                ),
                rx.image(src=src, alt=pick.alt, loading="lazy", width="100%", height="100%"),
            ),
            class_name="q-seasonal-preview",
            aspect_ratio="1 / 1",
            width="100%",
            overflow="hidden",
            border_radius=T.RADIUS_CONTROL,
        ),
        selected=S.pick_selected == pick.id,
        on_select=S.choose_seasonal(pick.id),
        padding="0.35rem",
        width="100%",
        min_height=T.TAP,
        aria_label=pick.alt,
    )


def _seasonal_grid(picks: rx.Var) -> rx.Component:
    return rx.grid(rx.foreach(picks, _seasonal_tile), columns="3", spacing="2", width="100%")


def _pick_seasonal() -> rx.Component:
    """«¿Qué le mandas?»: «Stickers · Videos» when there are both, the current season
    first and «De otras temporadas» below."""
    return rx.vstack(
        rx.cond(
            S.pick_seasonal_both,
            rx.segmented_control.root(
                rx.segmented_control.item(SEASONAL_STICKERS_TAB, value="sticker"),
                rx.segmented_control.item(SEASONAL_VIDEOS_TAB, value="video"),
                value=S.pick_seasonal_tab,
                on_change=S.set_seasonal_tab,
                size="3",
                width="100%",
            ),
        ),
        rx.cond(
            S.pick_seasonal_current.length() > 0,
            rx.vstack(
                rx.text(S.pick_seasonal_current[0].season_label, size="2", weight="medium"),
                _seasonal_grid(S.pick_seasonal_current),
                spacing="2",
                width="100%",
            ),
        ),
        rx.cond(
            S.pick_seasonal_earlier.length() > 0,
            rx.vstack(
                rx.text(SEASONAL_EARLIER, size="2", weight="medium"),
                _seasonal_grid(S.pick_seasonal_earlier),
                spacing="2",
                width="100%",
            ),
        ),
        rx.cond(
            S.pick_seasonal_products.length() > 0,
            rx.vstack(
                rx.text(SEASONAL_PRODUCTS, size="2", weight="medium"),
                _seasonal_grid(S.pick_seasonal_products),
                spacing="2",
                width="100%",
            ),
        ),
        spacing="3",
        width="100%",
    )


def _pick_seasonal_review() -> rx.Component:
    """A sticker alone, no bubble and no text; a video in its bubble with an optional
    caption that starts empty."""
    chosen = S.pick_selected_seasonal
    src = BACKEND_BASE + chosen.src
    return rx.cond(
        chosen.is_video,
        rx.vstack(
            chat_bubble(
                rx.vstack(
                    rx.el.video(
                        src=src,
                        controls=True,
                        muted=True,
                        preload="metadata",
                        plays_inline=True,
                        width="100%",
                        aria_label=chosen.alt,
                        class_name="q-seasonal-video",
                    ),
                    rx.cond(
                        S.pick_caption.strip() != "",
                        rx.text(S.pick_caption, size="2", white_space="pre-wrap"),
                    ),
                    spacing="2",
                    width="100%",
                ),
                direction="out",
                max_width="20rem",
                align_self="flex-end",
            ),
            _caption_editor(SEASONAL_CAPTION_LABEL),
            spacing="3",
            width="100%",
        ),
        rx.vstack(
            rx.image(
                src=src,
                alt=chosen.alt,
                width="9rem",
                height="9rem",
                align_self="flex-end",
                class_name="q-seasonal-sticker",
            ),
            rx.text(SEASONAL_STICKER_ALONE, size="2", color=T.TEXT_MUTED),
            spacing="3",
            width="100%",
        ),
    )


def _pick_offer() -> rx.Component:
    """«Tu oferta»: one step — the marked piece and the usual review (shared step)."""
    return pick_offer(S, _pick_review())


def _pick_directions() -> rx.Component:
    """«Cómo llegar»: one step — what goes out (the WhatsApp map pin, or the address with
    a maps link) or the empty state that leads to Tu número › Perfil."""
    return pick_directions(S, point_hint=True)


def _pick_body() -> rx.Component:
    """The panel opens at the chosen option's first step (m-24955785: no «¿Qué le
    quieres mandar?»); the review is its last step."""
    return rx.match(
        S.pick_source,
        (PICK_MENU, _pick_menu()),
        (PICK_MEDIA, _pick_media()),
        (PICK_OFFER, _pick_offer()),
        (PICK_DIRECTIONS, _pick_directions()),
        (PICK_PRODUCTS, rx.cond(S.pick_reviewing, _pick_review(), _pick_products())),
        (
            PICK_PIECES,
            rx.cond(
                S.pick_step <= 1,
                _pick_media(),
                rx.cond(S.pick_reviewing, _pick_review(), _pick_pieces()),
            ),
        ),
        (
            PICK_PHOTO,
            rx.cond(
                S.pick_step <= 1,
                _pick_media(),
                rx.cond(S.pick_reviewing, _pick_review(), _pick_photo_drop()),
            ),
        ),
        (
            PICK_SEASONAL,
            rx.cond(
                S.pick_step <= 1,
                _pick_media(),
                rx.cond(
                    ~S.pick_seasonal_loaded,
                    _pick_grid_skeleton(),
                    rx.cond(
                        S.pick_seasonal_failed,
                        _pick_seasonal_failed(),
                        rx.cond(
                            S.pick_seasonal_empty,
                            _pick_seasonal_empty(),
                            rx.cond(S.pick_reviewing, _pick_seasonal_review(), _pick_seasonal()),
                        ),
                    ),
                ),
            ),
        ),
        (PICK_PAYMENTS, rx.cond(S.pick_reviewing, _pick_review(), _pick_payments())),
        rx.fragment(),
    )


def _pick_footer() -> rx.Component:
    return rx.vstack(
        rx.cond(
            S.pick_window_closed,
            rx.vstack(
                rx.cond(
                    (S.pick_send_error != "") & (S.pick_send_error != S.account_blocked_notice),
                    callout(S.pick_send_error, "warn"),
                ),
                # m-25418735: disconnected, the approved message is no way out either.
                _account_blocked(),
                rx.cond(
                    S.account_blocked_notice == "",
                    rx.text(WINDOW_CLOSED_NOTICE, size="2", color=T.TEXT_MUTED),
                ),
                rx.button(
                    rx.icon("message-square-text", size=T.ICON_SM),
                    SEND_APPROVED_LABEL,
                    on_click=S.pick_to_templates,
                    disabled=S.account_blocked_notice != "",
                    size="3",
                    min_height=T.TAP,
                    width="100%",
                ),
                spacing="2",
                width="100%",
            ),
            rx.cond(S.pick_send_error != "", _send_notice(S.pick_send_error)),
        ),
        rx.cond(
            S.pick_reviewing & S.pick_selected_piece.unapproved,
            callout(UNAPPROVED_WARNING, "warn"),
        ),
        rx.hstack(
            rx.button(
                rx.icon(rx.cond(S.pick_step <= 1, "chevron-left", "arrow-left"), size=T.ICON_SM),
                rx.cond(S.pick_step <= 1, PICK_BACK_TO_CHAT, PICK_BACK),
                on_click=S.pick_back,
                variant="soft",
                size="3",
                min_height=T.TAP,
                **T.tone_scheme("neutral"),
            ),
            rx.spacer(),
            rx.cond(
                S.pick_reviewing & ~S.pick_window_closed,
                rx.button(
                    rx.icon("send", size=T.ICON_SM),
                    rx.cond(S.pick_send_failed & ~S.pick_sending, RETRY_LABEL, S.pick_send_label),
                    on_click=S.send_pick,
                    disabled=~S.pick_can_send,
                    aria_busy=rx.cond(S.pick_sending, "true", "false"),
                    size="3",
                    min_height=T.TAP,
                ),
            ),
            width="100%",
            align="center",
        ),
        spacing="2",
        width="100%",
    )


def _picker_drawer() -> rx.Component:
    return drawer(
        flow_sync(PICK_FLOW, S.pick_step, ready=S.pick_open, objeto=S.pick_flow_object),
        _pick_body(),
        open=S.pick_open,
        on_open_change=S.set_picker_open,
        title=S.pick_title,
        step=rx.vstack(
            # «Paso N de M» only with more than one step (no «Paso 1 de 1», N6)
            rx.cond(S.pick_show_progress, step_progress(S.pick_step, S.pick_total)),
            rx.cond(S.pick_closing_soon, signal_pill(S.open_thread.window_label, "warn")),
            spacing="2",
            width="100%",
        ),
        description=S.pick_help,
        footer=_pick_footer(),
        icon="send",  # neutral: the panel sends products, the menu, payments or a photo
    )


def _composer() -> rx.Component:
    return rx.cond(S.show_send_approved, _expired_composer(), _live_composer())


def _live_composer() -> rx.Component:
    """The one reply box (`reply_box.py`, m-25027374) with what WhatsApp can send: the
    «+» (m-24955785: each row opens the send panel at its first step; choosing never
    sends), «Botones», the text and «Enviar». Drawn only inside the 24 hours: outside
    them the whole box is replaced by «Enviar un mensaje aprobado»."""
    box = WHATSAPP_BOX
    return reply_box(
        box,
        above=(_account_blocked(), _button_fields()),
        tools=tuple(
            [
                reply_tool(
                    "list-plus",
                    BUTTONS_LABEL,
                    pressed=S.compose_mode == COMPOSE_BUTTONS,
                    on_click=S.toggle_buttons,
                    disabled=~S.can_compose | S.sending,
                )
            ]
            if draws(box, TOOL_BUTTONS)
            else []
        ),
        plus=plus_menu(box, S.open_pick, disabled=~S.can_compose | S.sending),
        to=S.open_thread.title,
        field=reply_field(
            S.draft_text,
            lambda value: S.set_draft_text(value, S.draft_chat),
            key=S.draft_chat,
            disabled=~S.can_compose,
            placeholder=rx.cond(
                S.compose_mode == COMPOSE_BUTTONS,
                "Texto que acompaña a los botones",
                FIELD_PLACEHOLDER,
            ),
            field_id=WA_REPLY_FIELD_ID,
        ),
        send=send_button(
            S.press_send(S.draft_chat),
            loading=S.sending,
            disabled=~S.can_compose | (S.compose_error != ""),
        ),
        error=rx.cond(
            S.compose_hint != "",
            rx.text(
                S.compose_hint,
                size="1",
                color=T.tone_color("warn", 11),
                role="status",
                class_name="q-reply-error",
            ),
        ),
        note=rx.text(MENU_PAUSE_NOTE, size="1", color=T.TEXT_MUTED)
        if box.has_menu_handoff
        else None,
    )


# ======================================================================================
# Panes
# ======================================================================================


def _conversation() -> rx.Component:
    return thread_frame(
        CHANNEL_WHATSAPP,
        _conversation_header(),
        _banner(S.banner, S.banner_tone),
        # the order only once the chat is drawn: the error and loading states show none
        rx.cond((S.conv_error == "") & S.conv_ready, _order_card(), rx.fragment()),
        thread_talk(
            thread_body(
                error=S.conv_error,
                on_retry=S.load_conversation,
                ready=S.conv_ready,
                content=_messages(),
            ),
            _composer(),
        ),
    )


def whatsapp_chat_pane() -> rx.Component:
    """m-25029798: the open WhatsApp chat — header, order, thread and reply box — as one
    piece, mounted in the pane beside the single list of «Por responder»
    (`conversations_page.messages_tab`), where an Instagram chat opens too."""
    return rx.box(_conversation(), class_name="q-wa-chats__conv", width="100%")


def whatsapp_chat_banner() -> rx.Component:
    """What the last action on a WhatsApp chat said, once no chat is open (the chat
    «ya no está disponible»)."""
    return _banner(S.banner, S.banner_tone)


def whatsapp_chat_layers() -> rx.Component:
    """The open chat's own layers — its 15 s refresh, the image viewer, «Enviar un
    mensaje aprobado», the «+» panel and «¿Ya te llegó el pago?» — mounted with it and
    only while it is open, so a page without a WhatsApp chat loads nothing for them."""
    return rx.fragment(
        _heartbeat(),
        _lightbox(),
        _templates_drawer(),
        _picker_drawer(),
        _payment_confirm_dialog(),
    )
