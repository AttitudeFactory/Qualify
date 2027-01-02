"""«Por responder» › «Mensajes» (QUA-226, E2; m-24842990; m-25017859): where a person
reads and answers the private messages of the business's connected accounts (Instagram
Direct here; WhatsApp chats open on their own screen).

Layout: the tab of `/responder` (`responder_page`, `app_shell(page_header, page_body)`);
two panes on desktop — the single list of every chat channel left (`inbox_list_page`,
m-25017859: it replaced this screen's own Instagram list and its chips), the Instagram
conversation right; under 768 px one pane at a time with a back button (the
`.q-wa-chats` recipe of `assets/qualify-inbox.css`, shared with WhatsApp → Chats, plus
the `.q-conv-*` recipes of this screen: the profile avatar with the channel's mark, day
chips, the bubble entrance, the «Enviando» dots, the voice recorder, the suggestion
chip). States are TONES through
`signal_pill` / `tone_badge` / `callout`; content loading is a skeleton, work in progress
(sending, attaching, suggesting) is the button's own `loading`.

What the page says that the service decides elsewhere:

- the **access banner** (`AccessVM`): a missing permission or an expired connection get
  the action that fixes them (§6.3, «Reconectar» → /connections); an `unknown` verdict is
  «por verificar» (§6.4) — an empty list under it is never worded as «no hay mensajes»; a
  failed sync is a toast (the state's), not a banner;
- the **receipts**, WhatsApp's grammar: a clock is the outbox row the worker has not
  drained yet, a single ✓ is «Enviado», the accent ✓✓ with the «Visto» footer is
  Instagram's own read receipt (`messaging_seen`). Instagram exposes neither «entregado»
  nor the other person's typing, so neither is shown (no dots: dots would mean «they are
  writing», which the channel never tells);
- the **composer** is off, with the reason in plain words, when the 24 h window is closed
  or the account may not message; the person always sees **from which account and
  channel** the reply goes out (`reply_as`); four icon tools — a photo or video, a PDF,
  a voice note, a ❤️ — can go with (or instead of) the text; a long text says in how many
  messages it goes out; «Sugerir respuesta» (E4) lives in «Qualify te sugiere»
  (`messages_assistant`, m-25249767): the model's draft is a card there and «Usar esta
  respuesta» fills the box, which the person edits or discards — nothing is sent without
  pressing «Enviar»;
- **«Plantillas»** (m-24789472) opens the account's saved messages: picking one fills the
  box with its text for this person (`{nombre}`, `{marca}`), a line says what is still to
  complete («[precio]»), and it leaves only through «Enviar». «Editar mensajes guardados»
  opens a drawer to create, edit, delete (confirmed in place) and reorder them;
- **«Respuestas rápidas»** (m-24789472) adds up to 13 short options under the message
  being written, sent with it once approved; a template **with buttons** shows them
  read-only under the box and goes out as one message with buttons. Either one says
  plainly when this deployment cannot send it yet (a notice, never the state badge);
- **«Preguntas iniciales»** (m-24789472) live in «Ajustes de chats» since m-25017861
  (`chat_settings_page.py`, D1); the chat's «⋯» › «Ajustes de este canal» opens them there;
- every real bubble has **«Eliminar para mí»** on hover: Instagram's API offers a
  business neither unsend nor edit, so «para todos» and «editar» do not exist here;
- the conversation shows its **newest 50 messages** (`MESSAGES_PAGE`); older history is a
  documented follow-up, not a hidden truncation.

Data: `ConversationsState` over `conversations_provider.ConversationsGateway` (in process,
`tenant_session`), VMs from `conversations_vm.py`. The page imports neither.
"""

from __future__ import annotations

import reflex as rx

from .chat_row_vm import CHANNEL_INSTAGRAM
from .chat_thread import (
    back_button,
    bubble_meta,
    chat_opening,
    close_button,
    message_row,
    no_chat_open,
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
    BUBBLE_LINK_HIGH_CONTRAST,
    CLOSE_LABEL,
    INSTAGRAM_SETTINGS_PREFIX,
    MORE_ACTIONS_LABEL,
    REOPEN_LABEL,
    SETTINGS_LABEL,
)
from .conversations_pick_state import InstagramPickState as IGP
from .conversations_pick_ui import instagram_pick_drawer
from .conversations_state import ConversationsState
from .conversations_vm import (
    ACCESS_NEVER_SYNCED,
    ATTACHMENT_READY,
    ATTACHMENT_READY_OTHER,
    BUTTON_KINDS,
    BUTTON_LINK,
    BUTTON_REPLY,
    BUTTONS_HINT,
    BUTTONS_OFF_FORM_NOTICE,
    BUTTONS_OFF_NOTICE,
    DOCUMENT_ACCEPT,
    MAX_BUTTON_TITLE_CHARS,
    MAX_DOCUMENT_BYTES,
    MAX_MEDIA_BYTES,
    MAX_QUICK_REPLY_TITLE_CHARS,
    MAX_TEMPLATE_BODY_CHARS,
    MAX_TEMPLATE_TITLE_CHARS,
    MAX_TEMPLATES_PER_ACCOUNT,
    MEDIA_ACCEPT,
    MEDIA_AUDIO,
    MEDIA_IMAGE,
    MEDIA_STICKER,
    MEDIA_VIDEO,
    MESSAGES_PAGE,
    QUICK_REPLIES_HINT,
    QUICK_REPLIES_WITH_BUTTONS,
    STORY_MENTION_ICON,
    STORY_REPLY_ICON,
    TAP_ICON,
    TEMPLATE_HELP,
    AccountVM,
    ButtonVM,
    MessageVM,
    TemplateVM,
)
from .inbox_list_page import inbox_list_pane
from .inbox_list_state import InboxListState
from .inbox_tap import opening_id
from .reconnect_panel import reconnect_button, reconnect_result_panel
from .reply_box import (
    plus_menu,
    reply_box,
    reply_box_shell,
    reply_field,
    reply_icon_tool,
    reply_tool,
    send_button,
)
from .reply_box_vm import (
    BUTTONS_LABEL,
    FILE_LABEL,
    HEART_LABEL,
    INSTAGRAM_BOX,
    PHOTO_LABEL,
    PLUS_DIRECTIONS,
    REPLY_LATER_LINE,
    SAVED_LABEL,
    SUGGEST_LABEL,
    TOOL_BUTTONS,
    TOOL_FILE,
    TOOL_HEART,
    TOOL_PHOTO,
    TOOL_SAVED,
    TOOL_VOICE,
    VOICE_LABEL,
    draws,
)
from .ui import (
    assistant_panel,
    callout,
    card,
    chat_bubble,
    drawer,
    dropzone,
    empty_state,
    form_field,
    loading_spinner,
    menu_item,
    more_menu,
    platform_badge,
    removable_pill,
    retry_callout,
    skeleton_rows,
    suggestion_card,
    tone_badge,
)
from .ui import tokens as T
from .whatsapp_chats_state import WhatsAppChatsState as WA
from .whatsapp_tab_chats import (
    whatsapp_chat_banner,
    whatsapp_chat_layers,
    whatsapp_chat_pane,
)

S = ConversationsState
_TONES = ("ok", "warn", "error", "info", "neutral")

#: Same cadence as WhatsApp → Chats: 15 s, client-side, unmounted with the page.
_REFRESH_MS = 15_000
_MEDIA_UPLOAD_ID = "conversations_media"
_FILE_UPLOAD_ID = "conversations_file"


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
    return rx.moment(interval=_REFRESH_MS, on_change=lambda _tick: S.refresh, display="none")


# ======================================================================================
# Header: the account selector
# ======================================================================================


def _account_item(account: AccountVM) -> rx.Component:
    return rx.select.item(account.label, value=account.connection_id)


def account_selector() -> rx.Component:
    """Which connected account the inbox shows. A single account is named, not chosen."""
    return rx.cond(
        S.has_many_accounts,
        rx.select.root(
            rx.select.trigger(
                placeholder="Elige una cuenta",
                aria_label="Cuenta de Instagram",
                width="260px",
            ),
            rx.select.content(rx.foreach(S.accounts, _account_item)),
            value=S.selected_connection_id,
            on_change=S.select_account,
            size="2",
        ),
        rx.cond(
            S.has_accounts,
            rx.hstack(
                platform_badge("instagram"),
                rx.text(S.selected_account.label, size="2", weight="medium"),
                spacing="2",
                align="center",
            ),
            rx.fragment(),
        ),
    )


# ======================================================================================
# Access banner (one per account, over the list)
# ======================================================================================


def _reconnect_link() -> rx.Component:
    return reconnect_button(
        S.selected_connection_id,
        rx.cond(S.selected_account.can_manage_dms, "auth_expired", "permission_missing"),
        "/conversations",
    )


def _access_content() -> rx.Component:
    access = S.access
    return rx.vstack(
        rx.hstack(
            rx.text(access.title, size="2", weight="bold"),
            rx.cond(
                access.provisional,
                tone_badge("por verificar", "warn", icon="circle-help"),
                rx.fragment(),
            ),
            spacing="2",
            align="center",
            flex_wrap="wrap",
        ),
        rx.text(access.message, size="2"),
        rx.cond(
            (access.last_sync_label != "") | access.show_reconnect,
            rx.hstack(
                rx.text(access.last_sync_label, size="1", color=T.TEXT_MUTED),
                rx.spacer(),
                rx.cond(access.show_reconnect, _reconnect_link(), rx.fragment()),
                width="100%",
                align="center",
                spacing="3",
                flex_wrap="wrap",
            ),
            rx.fragment(),
        ),
        spacing="2",
        width="100%",
    )


def access_banner() -> rx.Component:
    content = _access_content()
    return rx.cond(
        S.show_access_banner,
        rx.match(
            S.access.tone,
            ("warn", callout(content, "warn")),
            ("error", callout(content, "error")),
            ("ok", callout(content, "ok")),
            ("info", callout(content, "info")),
            callout(content, "neutral"),
        ),
        rx.fragment(),
    )


# ======================================================================================
# Conversation
# ======================================================================================


def _back_button() -> rx.Component:
    """N7: «‹ Por responder» (m-25017859: the single list), on every size — the same
    button WhatsApp's chat shows when it was opened from that list (m-25027371). It only
    hides the pane; «Cerrar» (the chat) lives in «⋯»."""
    return back_button(S.close_conversation)


def _chat_status_item() -> rx.Component:
    """m-25026457: «Cerrar» / «Reabrir», WhatsApp's words — now in «⋯» on both channels
    (m-25027371). What the SCREEN shows goes with the tap: the backend refuses a close if
    the person wrote after it (compare-and-set, m-25026457)."""
    thread = S.open_thread
    action = rx.cond(thread.is_closed, "reopen", "close")
    return menu_item(
        rx.cond(thread.is_closed, REOPEN_LABEL, CLOSE_LABEL),
        rx.cond(
            thread.is_closed,
            rx.icon("rotate-ccw", size=T.ICON_SM),
            rx.icon("archive", size=T.ICON_SM),
        ),
        on_click=S.change_chat_status(action, thread.thread_id, thread.last_inbound_iso),
        disabled=S.chat_status_busy != "",
        class_name="q-conv-status",
    )


def _more_menu() -> rx.Component:
    """«⋯» (m-25027371): Cerrar / Reabrir · Ajustes de este canal. No «Asignar»:
    Instagram chats cannot be assigned yet."""
    return more_menu(
        phone_menu_rows(S.open_thread.handle),
        _chat_status_item(),
        rx.menu.separator(),
        # m-25017861 (D1): the account's settings live in «Ajustes de chats»; this
        # opens its «Preguntas iniciales» there (`chat_settings_vm`).
        menu_item(
            SETTINGS_LABEL,
            "settings",
            on_click=rx.redirect(f"{INSTAGRAM_SETTINGS_PREFIX}{S.selected_connection_id}"),
        ),
        label=MORE_ACTIONS_LABEL,
    )


def _conversation_header() -> rx.Component:
    """The shared header (`chat_thread.thread_header`): back, picture + name + @handle,
    «⋯»; Instagram · until when the owner can write · the «Por responder» pill ·
    «Cerrado»."""
    thread = S.open_thread
    return thread_header(
        channel=CHANNEL_INSTAGRAM,
        chat_id=S.open_thread_id,
        title=thread.title,
        initials=thread.initials,
        avatar_url=thread.avatar_url,
        subtitle=rx.cond(
            thread.handle != "",
            rx.text(thread.handle, size="2", color=T.TEXT_MUTED, class_name="q-wa-ellipsis"),
            rx.fragment(),
        ),
        window=window_text(thread.window_line, thread.window_line_tone),
        pills=(state_pill(thread.attention_label, thread.attention_tone),),
        is_closed=thread.is_closed,
        back=_back_button(),
        close=close_button(S.close_conversation),
        menu=_more_menu(),
    )


def _hide_button(m: MessageVM) -> rx.Component:
    """«Eliminar para mí», shown on hover (`.q-conv-hide`). Instagram's API cannot unsend
    or edit, so this is the only deletion a business has; an outbox row has none."""
    return rx.cond(
        ~m.message_id.startswith("outbox-"),
        rx.tooltip(
            rx.icon_button(
                rx.icon("trash-2", size=12),
                on_click=S.hide_message(m.message_id),
                variant="ghost",
                size="1",
                type="button",
                aria_label="Eliminar para mí",
                class_name="q-conv-hide",
                **T.tone_scheme("neutral"),
            ),
            content="Eliminar para mí (la otra persona lo sigue viendo)",
        ),
        rx.fragment(),
    )


def _bubble_meta(m: MessageVM) -> rx.Component:
    """The shared time + status mark (`chat_thread.bubble_meta`), with «Eliminar para
    mí» before the time."""
    return bubble_meta(
        time_label=m.time_label,
        tick=m.tick,
        tick_label=m.tick_label,
        error_label=m.error_label,
        leading=_hide_button(m),
    )


def _media_view(m: MessageVM) -> rx.Component:
    """What an attachment renders as, by control; a missing source says so. A sticker
    has no source: the heart is the message."""
    unavailable = rx.hstack(
        rx.icon("circle-slash", size=T.ICON_SM, color=T.TEXT_MUTED),
        rx.text(m.media_label + " · ya no está disponible", size="1", color=T.TEXT_MUTED),
        spacing="2",
        align="center",
    )
    return rx.cond(
        m.media_control == MEDIA_STICKER,
        rx.box(
            rx.icon("heart", size=40, class_name="q-conv-heart"),
            aria_label="Me gusta",
            title="Me gusta",
        ),
        rx.cond(
            m.media_src != "",
            rx.match(
                m.media_control,
                (
                    MEDIA_IMAGE,
                    rx.link(
                        rx.image(
                            src=m.media_src,
                            alt=m.media_label,
                            class_name="q-conv-media q-conv-media--image",
                            custom_attrs={"referrerpolicy": "no-referrer", "loading": "lazy"},
                        ),
                        href=m.media_src,
                        is_external=True,
                        rel="noopener noreferrer",
                        aria_label="Abrir la foto",
                    ),
                ),
                (
                    MEDIA_AUDIO,
                    rx.el.audio(
                        src=m.media_src,
                        controls=True,
                        preload="metadata",
                        aria_label="Audio",
                        class_name="q-conv-media q-conv-media--audio",
                    ),
                ),
                (
                    MEDIA_VIDEO,
                    rx.el.video(
                        src=m.media_src,
                        controls=True,
                        preload="metadata",
                        aria_label="Video",
                        class_name="q-conv-media q-conv-media--video",
                    ),
                ),
                rx.link(
                    rx.hstack(
                        rx.icon("file-text", size=T.ICON_MD),
                        rx.vstack(
                            rx.text(m.media_label, size="2", weight="medium"),
                            rx.text("Abrir", size="1"),
                            spacing="0",
                        ),
                        spacing="2",
                        align="center",
                        class_name="q-conv-file",
                    ),
                    href=m.media_src,
                    is_external=True,
                    rel="noopener noreferrer",
                    high_contrast=BUBBLE_LINK_HIGH_CONTRAST,
                ),
            ),
            unavailable,
        ),
    )


def _bubble_body(m: MessageVM) -> rx.Component:
    text = rx.cond(
        m.text != "",
        rx.text(m.text, size="2", white_space="pre-wrap", overflow_wrap="anywhere"),
        # m-25017817: a mention with no text is the story line itself, never «Mensaje».
        rx.cond(m.story_inline, _story_line(m, "2"), rx.fragment()),
    )
    body = rx.cond(
        m.media_control != "",
        rx.vstack(
            _media_view(m),
            rx.cond(m.media_src != "", text, rx.fragment()),
            spacing="2",
            align_items="start",
        ),
        text,
    )
    # m-24789472: a message with buttons keeps its text; this line says what it was.
    note = rx.cond(
        m.kind_note != "",
        rx.hstack(
            rx.icon("mouse-pointer-click", size=T.ICON_SM),
            rx.text(m.kind_note, size="1"),
            spacing="1",
            align="center",
            class_name="q-conv-meta",
            padding_top="0.25rem",
        ),
        rx.fragment(),
    )
    return rx.fragment(body, note)


def _seen_footer(m: MessageVM) -> rx.Component:
    return rx.cond(
        m.seen_footer != "",
        rx.hstack(
            rx.icon("check-check", size=T.ICON_SM, color=T.tone_color("accent", 11)),
            rx.text(m.seen_footer, size="1", color=T.TEXT_MUTED),
            spacing="1",
            align="center",
            justify="end",
            width="100%",
            class_name="q-conv-seen",
        ),
        rx.fragment(),
    )


def _story_line(m: MessageVM, size: str) -> rx.Component:
    """The story line: «Respondió a tu historia» (m-24789646, B5) or «Te mencionó en su
    historia» (m-25017817), linked to the story while Meta's expiring URL lasts. The
    link is a 44 px target (N12, as «Ver anuncio») and says it opens another tab."""
    return rx.hstack(
        rx.cond(
            m.story_mention,
            rx.icon(STORY_MENTION_ICON, size=T.ICON_SM, color=T.TEXT_FAINT, aria_hidden="true"),
            rx.icon(STORY_REPLY_ICON, size=T.ICON_SM, color=T.TEXT_FAINT, aria_hidden="true"),
        ),
        rx.cond(
            m.story_href != "",
            rx.link(
                m.story_label,
                href=m.story_href,
                is_external=True,
                size=size,
                aria_label=m.story_link_label,
                high_contrast=BUBBLE_LINK_HIGH_CONTRAST,
                underline="always",
                min_height="44px",
                display="inline-flex",
                align_items="center",
            ),
            rx.text(m.story_label, size=size, color=T.TEXT_MUTED),
        ),
        spacing="1",
        align="center",
    )


def _story_reply(m: MessageVM) -> rx.Component:
    """The story line above an inbound bubble — unless it is the bubble's whole content
    (`story_inline`: a mention with nothing else, drawn by `_bubble_body`)."""
    return rx.cond((m.story_label != "") & ~m.story_inline, _story_line(m, "1"), rx.fragment())


def _choice_origin(m: MessageVM) -> rx.Component:
    """«Pregunta inicial: Precio» above an inbound bubble the person tapped instead of
    typing (m-24789472) — the same quiet line as `_story_reply`."""
    label = rx.hstack(
        rx.icon(TAP_ICON, size=T.ICON_SM, color=T.TEXT_FAINT),
        rx.text(m.choice_label, size="1", color=T.TEXT_MUTED),
        spacing="1",
        align="center",
        class_name="q-conv-choice",
    )
    return rx.cond(m.choice_label != "", label, rx.fragment())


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
    """The shared message row (`chat_thread.message_row`): the business's on the right
    in Instagram's soft tint (no more gradient, m-25027371), the customer's on the left
    with its context line (an ad, a story, a tap) above; the day separator over the
    first message of a day; «Visto» under the newest read reply. A sticker heart has no
    bubble fill (`bare`). Keyed by message id: only a new bubble plays the entrance."""
    return thread_entry(
        message_row(
            outbound=m.is_outbound,
            body=_bubble_body(m),
            meta=_bubble_meta(m),
            before=(_ad_origin(m), _story_reply(m), _choice_origin(m)),
            has_before=((m.story_label != "") & ~m.story_inline)
            | (m.choice_label != "")
            | (m.ad_origin_label != ""),
            bare=m.media_control == MEDIA_STICKER,
        ),
        _seen_footer(m),
        day_label=m.day_label,
        key=m.message_id,
    )


def _messages() -> rx.Component:
    top = rx.cond(
        S.messages.length() >= MESSAGES_PAGE,
        rx.text(
            f"Se muestran los últimos {MESSAGES_PAGE} mensajes.",
            size="1",
            color=T.TEXT_MUTED,
            text_align="center",
            width="100%",
        ),
        rx.fragment(),
    )
    return thread_scroll(top, S.messages, _message)


# --- composer -----------------------------------------------------------------------


#: m-25434955: «Nuevo botón» hands its text to the state 300 ms after the last key, or on blur.
#: Blurring in the click's capture queues that text ahead of the submit; the focus goes straight
#: back, to write the next one. Not on the click Enter makes on its own (`detail` 0): the field
#: has handed its text over and keeps the focus. Either way the name stays selected until the
#: server clears it, so the next one typed meanwhile replaces it instead of being appended.
_FLUSH_NEW_BUTTON = """(event) => {
  const field = document.activeElement;
  if (!field?.matches("input") || !event.currentTarget.form?.contains(field)) return;
  if (event.detail) {
    field.blur();
    field.focus();
  }
  field.select();
}"""


def _attach_tool(
    upload_id: str, icon: str, label: str, accept: dict, max_size: int
) -> rx.Component:
    """«Foto o video» / «Archivo»: the tool IS the file input's dropzone, so the picker
    opens on the owner's own tap — no scripted `input.click()`, which iOS Safari may drop
    (2026-11-15). The tool keeps its icon and name (m-25027374)."""
    off = ~S.can_compose | S.busy | S.has_attachment | S.recording
    return dropzone(
        # m-25434955: a press that blurred a field would unfold the page under an open
        # «Qualify te sugiere» and move the tool away before the release (here and below)
        reply_tool(icon, label, disabled=off, on_mouse_down=rx.prevent_default),
        upload_id=upload_id,
        on_drop=S.handle_attachment(rx.upload_files(upload_id=upload_id)),
        accept=accept,
        max_files=1,
        max_size=max_size,
        variant="bare",
        disabled=off,
    )


def _voice_tool() -> rx.Component:
    """«Nota de voz»: starts the recorder; while it records, the dot, the timer,
    «Cancelar» and «Listo» ride above the text (`_recording`)."""
    return rx.cond(
        S.recording | S.receiving_voice,
        rx.fragment(),
        reply_tool(
            "mic",
            VOICE_LABEL,
            on_click=S.start_recording,
            disabled=~S.can_compose | S.busy | S.has_attachment,
            on_mouse_down=rx.prevent_default,  # m-25434955
        ),
    )


def _heart_button() -> rx.Component:
    return reply_icon_tool(
        "heart",
        HEART_LABEL,
        on_click=S.send_heart(S.draft_chat),
        disabled=~S.can_compose | S.busy | S.recording,
        on_mouse_down=rx.prevent_default,  # m-25434955
    )


def _recording() -> rx.Component:
    """While a voice note records: the red dot, the timer, «Cancelar» and «Listo»."""
    return rx.cond(
        S.recording | S.receiving_voice,
        rx.hstack(
            rx.box(class_name="q-conv-rec"),
            rx.el.span("00:00", id="q-voice-timer", class_name="q-nums q-conv-timer"),
            rx.spacer(),
            rx.button(
                rx.icon("x", size=T.ICON_SM),
                "Cancelar",
                on_click=S.cancel_recording,
                on_mouse_down=rx.prevent_default,  # m-25434955
                variant="soft",
                size="2",
                type="button",
                min_height="2.75rem",
                **T.tone_scheme("neutral"),
            ),
            rx.button(
                rx.icon("check", size=T.ICON_SM),
                "Listo",
                on_click=S.stop_recording,
                on_mouse_down=rx.prevent_default,  # m-25434955
                loading=S.receiving_voice,
                variant="soft",
                size="2",
                type="button",
                min_height="2.75rem",
            ),
            spacing="2",
            align="center",
            width="100%",
            class_name="q-conv-recording",
        ),
        rx.fragment(),
    )


def _attachment_chip() -> rx.Component:
    a = S.attachment
    icon = rx.match(
        a.media_type,
        (MEDIA_AUDIO, rx.icon("mic", size=T.ICON_MD)),
        (MEDIA_VIDEO, rx.icon("video", size=T.ICON_MD)),
        ("document", rx.icon("file-text", size=T.ICON_MD)),
        rx.icon("image", size=T.ICON_MD),
    )
    return rx.cond(
        S.has_attachment,
        rx.hstack(
            rx.cond(
                (a.media_type == MEDIA_IMAGE) & (a.preview_src != ""),
                rx.image(
                    src=a.preview_src,
                    alt=a.name,
                    class_name="q-conv-attach-thumb",
                    custom_attrs={"referrerpolicy": "no-referrer"},
                ),
                icon,
            ),
            rx.vstack(
                rx.text(a.name, size="2", weight="medium", class_name="q-wa-ellipsis"),
                rx.text(
                    rx.match(a.media_type, *ATTACHMENT_READY.items(), ATTACHMENT_READY_OTHER),
                    size="1",
                    color=T.TEXT_MUTED,
                ),
                spacing="0",
                min_width="0",
                flex="1",
            ),
            rx.icon_button(
                rx.icon("x", size=T.ICON_SM),
                on_click=S.clear_attachment,
                on_mouse_down=rx.prevent_default,  # m-25434955
                variant="ghost",
                size="1",
                aria_label="Quitar el adjunto",
                min_width=T.TAP,
                min_height=T.TAP,
                **T.tone_scheme("neutral"),
            ),
            class_name="q-conv-attach",
            width="100%",
            align="center",
            spacing="3",
        ),
        rx.fragment(),
    )


def _suggestion_chip() -> rx.Component:
    d = S.suggestion
    return rx.cond(
        S.has_suggestion,
        rx.hstack(
            rx.icon(
                "sparkles",
                size=T.ICON_MD,
                color=rx.cond(d.needs_review, T.tone_color("warn", 11), T.tone_color("accent", 11)),
            ),
            rx.vstack(
                rx.text(d.note, size="2", weight="medium"),
                rx.cond(
                    d.claims != "",
                    rx.text("Por confirmar: " + d.claims, size="1", color=T.TEXT_MUTED),
                    rx.text("Nada sale hasta que la envíes tú.", size="1", color=T.TEXT_MUTED),
                ),
                spacing="0",
                min_width="0",
                flex="1",
            ),
            rx.button(
                rx.icon("trash-2", size=T.ICON_SM),
                "Descartar",
                on_click=S.discard_suggestion,
                variant="ghost",
                size="1",
                type="button",
                min_height=T.TAP,
                **T.tone_scheme("neutral"),
            ),
            class_name=rx.cond(
                d.needs_review, "q-conv-suggest q-conv-suggest--review", "q-conv-suggest"
            ),
            width="100%",
            align="center",
            spacing="3",
        ),
        rx.fragment(),
    )


# --- message templates (m-24789472) --------------------------------------------------


def _template_item(t: TemplateVM) -> rx.Component:
    """One row of the picker: the title and the start of the text. A click renders it for
    this person and fills the box — it never sends.

    Radix's ghost button is `content-box` with negative margins, so `width: 100%` plus its
    padding overflowed the popover (a horizontal scrollbar, 2026-10-22): the row is
    `border-box` with no margin, and each line is a block that truncates (`q-wa-ellipsis`
    needs `display: block` and a `min-width: 0` chain to cut)."""
    line = {"class_name": "q-wa-ellipsis", "display": "block", "width": "100%", "min_width": "0"}
    return rx.button(
        rx.box(
            rx.text(t.title, size="2", weight="medium", **line),
            rx.text(t.preview, size="1", color=T.TEXT_MUTED, **line),
            width="100%",
            min_width="0",
            overflow="hidden",
        ),
        on_click=S.apply_template(t.template_id),
        loading=S.applying_template_id == t.template_id,
        disabled=~S.can_use_template | (S.applying_template_id != ""),
        variant="ghost",
        size="2",
        type="button",
        width="100%",
        min_width="0",
        max_width="100%",
        box_sizing="border-box",
        margin="0",
        height="auto",
        justify_content="start",
        text_align="left",
        padding="0.45rem 0.6rem",
        class_name="q-conv-template-item",
        **T.tone_scheme("neutral"),
    )


def _templates_menu_list() -> rx.Component:
    return rx.cond(
        S.templates_error != "",
        retry_callout(S.templates_error, S.load_templates),
        rx.cond(
            S.templates_ready,
            rx.cond(
                S.templates_empty,
                rx.vstack(
                    rx.text("Aún no tienes plantillas en esta cuenta.", size="2"),
                    rx.text(
                        "Guarda las respuestas que más escribes y úsalas con un clic.",
                        size="1",
                        color=T.TEXT_MUTED,
                    ),
                    spacing="1",
                    width="100%",
                    padding="0.25rem 0.1rem",
                ),
                rx.vstack(
                    rx.cond(
                        S.can_use_template,
                        rx.fragment(),
                        rx.text(
                            "Para usar una plantilla, la conversación tiene que admitir "
                            "respuestas.",
                            size="1",
                            color=T.TEXT_MUTED,
                        ),
                    ),
                    rx.foreach(S.templates, _template_item),
                    spacing="1",
                    align_items="stretch",
                    width="100%",
                    min_width="0",
                    max_height="18rem",
                    overflow_y="auto",
                    overflow_x="hidden",
                ),
            ),
            skeleton_rows(3, height="2.75rem"),
        ),
    )


def _templates_picker() -> rx.Component:
    """«Mensajes guardados» (D5; the library is still Instagram's «plantillas» until
    BU-A8 joins the channels): a popover with the account's library and the door to
    manage it."""
    return rx.popover.root(
        rx.popover.trigger(
            reply_tool(
                "message-square-quote",
                SAVED_LABEL,
                disabled=~S.can_open_templates,
                on_mouse_down=rx.prevent_default,  # m-25434955
            ),
        ),
        rx.popover.content(
            rx.vstack(
                rx.hstack(
                    rx.text(SAVED_LABEL, size="2", weight="bold"),
                    rx.spacer(),
                    rx.cond(
                        S.templates_ready,
                        rx.text(
                            S.templates_counter, size="1", color=T.TEXT_MUTED, class_name="q-nums"
                        ),
                        rx.fragment(),
                    ),
                    width="100%",
                    align="center",
                ),
                _templates_menu_list(),
                rx.button(
                    rx.icon("library", size=T.ICON_SM),
                    "Editar mensajes guardados",
                    on_click=S.open_templates_manager,
                    variant="soft",
                    size="1",
                    type="button",
                    min_height=T.TAP,
                    width="100%",
                    **T.tone_scheme("neutral"),
                ),
                spacing="2",
                width="100%",
            ),
            side="top",
            align="end",
            width="min(22rem, calc(100vw - 2rem))",
            class_name="q-conv-templates",
        ),
        open=S.templates_menu_open,
        on_open_change=S.set_templates_menu_open,
    )


def _template_fill_notice() -> rx.Component:
    """What a picked template still asks the person to complete. Gentle: it never
    blocks «Enviar», and it goes away as the person fills each spot."""
    return rx.cond(
        S.template_fill_notice != "",
        callout(S.template_fill_notice, "info", icon="pencil-line"),
        rx.fragment(),
    )


def _form_button_row(b: ButtonVM, i: rx.Var[int]) -> rx.Component:
    """One button of the template being written: what it does, its text (≤ 20) and,
    for «Abrir una página», the https page it opens."""
    return card(
        rx.vstack(
            rx.hstack(
                rx.vstack(
                    rx.text("Qué hace el botón", size="2", weight="medium"),
                    rx.select.root(
                        rx.select.trigger(aria_label="Qué hace el botón", min_width="12rem"),
                        rx.select.content(
                            rx.select.item(BUTTON_KINDS[BUTTON_REPLY][0], value=BUTTON_REPLY),
                            rx.select.item(BUTTON_KINDS[BUTTON_LINK][0], value=BUTTON_LINK),
                        ),
                        value=b.kind,
                        on_change=lambda value: S.set_template_button_kind(i, value),
                        size="2",
                    ),
                    spacing="1",
                    min_width="0",
                ),
                rx.spacer(),
                _template_tool("trash-2", "Quitar el botón", on_click=S.remove_template_button(i)),
                width="100%",
                align="end",
            ),
            form_field(
                "Texto del botón",
                rx.input(
                    value=b.title,
                    on_change=lambda value: S.set_template_button_title(i, value),
                    placeholder="Ej.: Ver catálogo",
                    max_length=MAX_BUTTON_TITLE_CHARS,
                    width="100%",
                    aria_label="Texto del botón",
                ),
                counter=b.title.length().to(str) + f"/{MAX_BUTTON_TITLE_CHARS}",
            ),
            rx.cond(
                b.kind == BUTTON_LINK,
                rx.vstack(
                    rx.text("Enlace", size="2", weight="medium"),
                    rx.input(
                        value=b.url,
                        on_change=lambda value: S.set_template_button_url(i, value),
                        placeholder="https://tu-tienda.com/catalogo",
                        type="url",
                        width="100%",
                        aria_label="Enlace que abre el botón",
                    ),
                    spacing="1",
                    width="100%",
                ),
                rx.fragment(),
            ),
            rx.text(
                rx.cond(
                    b.kind == BUTTON_LINK,
                    "Abre esa página dentro de Instagram.",
                    "Cuando la persona lo toca, su respuesta te llega en la conversación.",
                ),
                size="1",
                color=T.TEXT_MUTED,
            ),
            spacing="2",
            width="100%",
        ),
        padding="0.75rem",
    )


def _template_buttons_editor() -> rx.Component:
    """«Botones (opcional)»: 0–3 per template. With any, the message is one Instagram
    message of at most 640 characters (the counter and the inline error say so)."""
    return rx.vstack(
        rx.hstack(
            rx.text("Botones (opcional)", size="2", weight="medium"),
            rx.spacer(),
            rx.text(
                S.template_form_buttons_counter, size="1", color=T.TEXT_MUTED, class_name="q-nums"
            ),
            width="100%",
            align="center",
        ),
        rx.text(BUTTONS_HINT, size="1", color=T.TEXT_MUTED),
        rx.cond(
            S.buttons_feature.enabled,
            rx.fragment(),
            callout(BUTTONS_OFF_FORM_NOTICE, "info"),
        ),
        rx.foreach(S.template_form_buttons, _form_button_row),
        rx.button(
            rx.icon("plus", size=T.ICON_SM),
            "Agregar botón",
            on_click=S.add_template_button,
            disabled=S.template_form_buttons_full,
            variant="soft",
            size="2",
            type="button",
            **T.tone_scheme("neutral"),
        ),
        spacing="2",
        width="100%",
    )


def _template_form() -> rx.Component:
    return rx.cond(
        S.template_form_open,
        card(
            rx.vstack(
                rx.text(S.template_form_heading, size="3", weight="bold"),
                form_field(
                    "Nombre",
                    rx.input(
                        value=S.template_form_title,
                        on_change=S.set_template_form_title,
                        placeholder="Ej.: Envíos",
                        max_length=MAX_TEMPLATE_TITLE_CHARS,
                        width="100%",
                        aria_label="Nombre de la plantilla",
                    ),
                    counter=S.template_title_counter,
                ),
                form_field(
                    "Mensaje",
                    rx.text_area(
                        value=S.template_form_body,
                        on_change=S.set_template_form_body,
                        placeholder="Ej.: ¡Hola, {nombre}! Hacemos envíos a todo el país.",
                        max_length=MAX_TEMPLATE_BODY_CHARS,
                        rows="5",
                        resize="vertical",
                        width="100%",
                        aria_label="Mensaje de la plantilla",
                    ),
                    counter=S.template_body_counter,
                ),
                rx.cond(
                    S.template_form_body_error != "",
                    rx.text(
                        S.template_form_body_error,
                        size="1",
                        color=T.tone_color("error", 11),
                        role="alert",
                    ),
                    rx.fragment(),
                ),
                rx.text(TEMPLATE_HELP, size="1", color=T.TEXT_MUTED),
                _template_buttons_editor(),
                rx.cond(
                    S.template_form_error != "",
                    callout(S.template_form_error, "error"),
                    rx.fragment(),
                ),
                rx.hstack(
                    rx.button(
                        "Cancelar",
                        on_click=S.cancel_template_form,
                        variant="soft",
                        size="2",
                        type="button",
                        **T.tone_scheme("neutral"),
                    ),
                    rx.button(
                        rx.icon("check", size=T.ICON_SM),
                        "Guardar",
                        on_click=S.save_template,
                        loading=S.template_saving,
                        size="2",
                        type="button",
                    ),
                    spacing="2",
                    justify="end",
                    width="100%",
                ),
                spacing="3",
                width="100%",
            ),
            padding="1rem",
        ),
        rx.fragment(),
    )


def _template_tool(icon: str, label: str, **props) -> rx.Component:
    return rx.tooltip(
        rx.icon_button(
            rx.icon(icon, size=T.ICON_SM),
            variant="ghost",
            size="1",
            type="button",
            aria_label=label,
            **T.tone_scheme("neutral"),
            **props,
        ),
        content=label,
    )


def _template_row(t: TemplateVM) -> rx.Component:
    """A template in the manager: up / down / edit / delete; «Borrar» asks first, in
    place (a second dialog over the drawer would trap focus twice)."""
    busy = S.templates_working | S.template_saving
    confirm = rx.vstack(
        rx.text("¿Borrar la plantilla «" + t.title + "»? No se puede deshacer.", size="2"),
        rx.hstack(
            rx.button(
                "Cancelar",
                on_click=S.cancel_delete_template,
                variant="soft",
                size="1",
                type="button",
                **T.tone_scheme("neutral"),
            ),
            rx.button(
                rx.icon("trash-2", size=T.ICON_SM),
                "Borrar",
                on_click=S.confirm_delete_template,
                loading=S.templates_working,
                size="1",
                type="button",
                **T.tone_scheme("error"),
            ),
            spacing="2",
            justify="end",
            width="100%",
        ),
        spacing="2",
        width="100%",
    )
    normal = rx.hstack(
        rx.vstack(
            rx.text(t.title, size="2", weight="medium", class_name="q-wa-ellipsis", width="100%"),
            rx.text(t.body, size="1", color=T.TEXT_MUTED, white_space="pre-wrap", width="100%"),
            rx.cond(
                t.buttons_label != "",
                rx.hstack(
                    rx.icon("mouse-pointer-click", size=T.ICON_SM, color=T.TEXT_MUTED),
                    rx.text(t.buttons_label, size="1", color=T.TEXT_MUTED),
                    spacing="1",
                    align="center",
                ),
                rx.fragment(),
            ),
            spacing="1",
            min_width="0",
            flex="1",
        ),
        rx.hstack(
            _template_tool(
                "arrow-up",
                "Subir",
                on_click=S.move_template(t.template_id, -1),
                disabled=t.is_first | busy,
            ),
            _template_tool(
                "arrow-down",
                "Bajar",
                on_click=S.move_template(t.template_id, 1),
                disabled=t.is_last | busy,
            ),
            _template_tool(
                "pencil", "Editar", on_click=S.start_edit_template(t.template_id), disabled=busy
            ),
            _template_tool(
                "trash-2", "Borrar", on_click=S.ask_delete_template(t.template_id), disabled=busy
            ),
            spacing="1",
            flex_shrink="0",
        ),
        spacing="3",
        align="start",
        width="100%",
    )
    return card(
        rx.cond(S.template_confirm_delete_id == t.template_id, confirm, normal),
        padding="0.75rem",
        key=t.template_id,
    )


def _templates_list() -> rx.Component:
    return rx.cond(
        S.templates_ready,
        rx.cond(
            S.templates_empty,
            empty_state(
                "library",
                "Aún no tienes plantillas en esta cuenta",
                "Crea la primera: un saludo, tus precios o tu horario, listos para "
                "responder más rápido.",
                action=rx.button(
                    rx.icon("plus", size=16),
                    "Crear la primera",
                    on_click=S.start_new_template,
                    variant="soft",
                    size="3",
                    type="button",
                ),
            ),
            rx.vstack(rx.foreach(S.templates, _template_row), spacing="2", width="100%"),
        ),
        rx.cond(
            S.templates_error != "",
            rx.fragment(),
            skeleton_rows(4, height="4rem", radius=T.RADIUS_CARD),
        ),
    )


def templates_manager() -> rx.Component:
    """«Editar mensajes guardados»: the account's library in a drawer. The form's «Guardar»
    is the drawer's one solid button."""
    return drawer(
        rx.vstack(
            rx.hstack(
                rx.cond(
                    S.templates_at_limit,
                    tone_badge(S.templates_counter, "warn"),
                    tone_badge(S.templates_counter, "neutral"),
                ),
                rx.text("plantillas", size="1", color=T.TEXT_MUTED),
                rx.spacer(),
                rx.button(
                    rx.icon("plus", size=T.ICON_SM),
                    "Nueva plantilla",
                    on_click=S.start_new_template,
                    disabled=S.templates_at_limit | S.template_form_open | ~S.templates_ready,
                    variant="soft",
                    size="2",
                    type="button",
                ),
                width="100%",
                align="center",
                spacing="2",
            ),
            rx.cond(
                S.templates_at_limit,
                callout(
                    f"Llegaste al máximo de {MAX_TEMPLATES_PER_ACCOUNT} plantillas en esta "
                    "cuenta. Borra alguna que no uses para crear otra.",
                    "info",
                ),
                rx.fragment(),
            ),
            rx.cond(
                S.templates_error != "",
                retry_callout(S.templates_error, S.load_templates),
                rx.fragment(),
            ),
            _template_form(),
            _templates_list(),
            spacing="3",
            width="100%",
        ),
        open=S.templates_manager_open,
        on_open_change=S.set_templates_manager_open,
        title=S.templates_account_label,
        icon="library",
        description=(
            "Mensajes guardados para empezar una respuesta. Los eliges en «Mensajes guardados» y "
            "siempre puedes cambiarlos antes de enviar."
        ),
    )


def _button_chip(b: ButtonVM) -> rx.Component:
    return rx.cond(
        b.kind == BUTTON_LINK,
        tone_badge(b.title, "neutral", icon="external-link", size="2"),
        tone_badge(b.title, "neutral", icon="reply", size="2"),
    )


def _applied_buttons() -> rx.Component:
    """The picked template's buttons, read-only under the box. While messages with
    buttons cannot be sent yet, a warning says the text goes out alone — before the
    person presses «Enviar», never after."""
    drop = rx.button(
        "Enviar sin botones",
        on_click=S.drop_applied_buttons,
        variant="ghost",
        size="1",
        type="button",
        min_height=T.TAP,
        **T.tone_scheme("neutral"),
    )
    return rx.cond(
        S.has_applied_buttons,
        rx.cond(
            S.buttons_will_send,
            rx.vstack(
                rx.hstack(
                    rx.text("Botones que van con este mensaje", size="1", weight="medium"),
                    rx.spacer(),
                    drop,
                    width="100%",
                    align="center",
                ),
                rx.flex(
                    rx.foreach(S.applied_buttons, _button_chip),
                    wrap="wrap",
                    gap="0.4rem",
                ),
                rx.text(
                    "Solo se ven en la aplicación de Instagram del celular.",
                    size="1",
                    color=T.TEXT_MUTED,
                ),
                spacing="2",
                width="100%",
                class_name="q-conv-suggest",
            ),
            callout(BUTTONS_OFF_NOTICE, "warn"),
        ),
        rx.fragment(),
    )


def _quick_replies_toggle() -> rx.Component:
    """«Botones» (D5, Instagram's quick replies) among the tools, with how many are set."""
    return reply_tool(
        "list-plus",
        rx.cond(
            S.quick_replies.length() > 0,
            BUTTONS_LABEL + " · " + S.quick_replies.length().to_string(),
            BUTTONS_LABEL,
        ),
        on_click=S.toggle_quick_replies,
        disabled=~S.can_compose | S.busy | S.recording,
        aria_expanded=S.quick_replies_open,
        # m-25434572: a press that blurred the reply field would unfold the page under an
        # open «Qualify te sugiere» and move this button away before the release
        on_mouse_down=rx.prevent_default,
    )


def _quick_reply_chip(title: rx.Var[str], i: rx.Var[int]) -> rx.Component:
    return removable_pill(
        title, S.remove_quick_reply(i), remove_label="Quitar este botón", remove_target=T.TAP
    )


def _quick_replies_editor() -> rx.Component:
    return rx.vstack(
        rx.cond(
            S.quick_replies.length() > 0,
            rx.flex(
                rx.foreach(S.quick_replies, _quick_reply_chip),
                wrap="wrap",
                gap="0.4rem",
                width="100%",
                # m-25434572: the reply field may still have the focus (see «Botones»)
                on_mouse_down=rx.prevent_default,
            ),
            rx.fragment(),
        ),
        rx.form(
            rx.hstack(
                rx.input(
                    value=S.quick_reply_input,
                    on_change=S.set_quick_reply_input,
                    placeholder="Ej.: Quiero pedir",
                    max_length=MAX_QUICK_REPLY_TITLE_CHARS,
                    aria_label="Nuevo botón",
                    flex="1",
                    min_width="0",
                ),
                rx.text(
                    S.quick_reply_input_counter,
                    size="1",
                    color=T.TEXT_MUTED,
                    class_name="q-nums",
                ),
                rx.button(
                    rx.icon("plus", size=T.ICON_SM),
                    "Agregar",
                    type="submit",
                    disabled=S.quick_replies_at_limit,
                    variant="soft",
                    size="2",
                    on_mouse_down=rx.prevent_default,  # m-25434955
                    custom_attrs={"onClickCapture": rx.Var(_FLUSH_NEW_BUTTON)},
                ),
                spacing="2",
                align="center",
                width="100%",
            ),
            on_submit=S.add_quick_reply,
            reset_on_submit=False,
            width="100%",
        ),
        rx.cond(
            S.quick_reply_error != "",
            rx.text(S.quick_reply_error, size="1", color=T.tone_color("error", 11), role="alert"),
            rx.fragment(),
        ),
        spacing="2",
        width="100%",
    )


def _quick_replies_panel() -> rx.Component:
    """Up to 13 short options under the message being written. When this deployment
    cannot send them yet, the panel says so (the button stays reachable on a phone,
    where a disabled button explains nothing)."""
    return rx.cond(
        S.quick_replies_open,
        card(
            rx.vstack(
                rx.hstack(
                    rx.text(BUTTONS_LABEL, size="2", weight="bold"),
                    rx.text(
                        S.quick_replies_count_label,
                        size="1",
                        color=T.TEXT_MUTED,
                        class_name="q-nums",
                    ),
                    rx.spacer(),
                    rx.icon_button(
                        rx.icon("x", size=T.ICON_SM),
                        on_click=S.toggle_quick_replies,
                        variant="ghost",
                        size="1",
                        type="button",
                        aria_label="Cerrar los botones",
                        # m-25434572: the reply field may still have the focus
                        on_mouse_down=rx.prevent_default,
                        min_width=T.TAP,
                        min_height=T.TAP,
                        **T.tone_scheme("neutral"),
                    ),
                    width="100%",
                    align="center",
                    spacing="2",
                ),
                rx.text(QUICK_REPLIES_HINT, size="1", color=T.TEXT_MUTED),
                rx.cond(
                    S.quick_replies_feature.enabled,
                    rx.cond(
                        S.buttons_will_send,
                        callout(QUICK_REPLIES_WITH_BUTTONS, "info"),
                        _quick_replies_editor(),
                    ),
                    callout(S.quick_replies_feature.notice, "info"),
                ),
                spacing="2",
                width="100%",
            ),
            padding="0.75rem",
        ),
        rx.fragment(),
    )


def _composer() -> rx.Component:
    """The one reply box (`reply_box.py`, m-25027374) with what Instagram can send.

    The 24 h line lives in the chat's header, open or closed (said once per screen).
    With the window closed there is NO box — nothing to type into, nothing that looks
    tappable — only the line «Cuando vuelva a escribir, podrás responderle aquí.»
    (WhatsApp's pattern, UX review 2026-11-15). What the owner must fix to answer (a
    disconnected account, a missing permission) stays above the box."""
    return rx.cond(S.window_closed_notice != "", _closed_composer(), _live_composer())


def _closed_composer() -> rx.Component:
    return reply_box_shell(
        INSTAGRAM_BOX,
        rx.cond(S.account_blocked_notice != "", callout(S.account_blocked_notice, "warn")),
        rx.text(REPLY_LATER_LINE, size="2", color=T.TEXT_MUTED),
    )


def _live_composer() -> rx.Component:
    box = INSTAGRAM_BOX
    plus_off = ~S.can_compose | S.busy | IGP.pick_locked
    # «Sugerir respuesta» moved to «Qualify te sugiere» (`messages_assistant`, m-25249767).
    tools: list[rx.Component] = []
    # the signed order (docs/ux-chats-unificados.md §2)
    if draws(box, TOOL_PHOTO):
        tools.append(
            _attach_tool(_MEDIA_UPLOAD_ID, "image", PHOTO_LABEL, MEDIA_ACCEPT, MAX_MEDIA_BYTES)
        )
    if draws(box, TOOL_BUTTONS):
        tools.append(_quick_replies_toggle())
    if draws(box, TOOL_SAVED):
        tools.append(_templates_picker())
    if draws(box, TOOL_FILE):
        tools.append(
            _attach_tool(
                _FILE_UPLOAD_ID, "paperclip", FILE_LABEL, DOCUMENT_ACCEPT, MAX_DOCUMENT_BYTES
            )
        )
    if draws(box, TOOL_VOICE):
        tools.append(_voice_tool())
    if draws(box, TOOL_HEART):
        tools.append(_heart_button())
    return reply_box(
        box,
        above=(
            rx.cond(S.account_blocked_notice != "", callout(S.account_blocked_notice, "warn")),
            _suggestion_chip(),
            _template_fill_notice(),
            _attachment_chip(),
            rx.cond(
                S.attaching,
                rx.text("Guardando el adjunto…", size="1", color=T.TEXT_MUTED, role="status"),
                rx.fragment(),
            ),
            _recording(),
            _applied_buttons(),
            _quick_replies_panel(),
        ),
        tools=tuple(tools),
        to=S.open_thread.title,
        # m-25143229: «Formas de pago» and «Cómo llegar» (the rows `SEND_DOORS` opens);
        # each opens the panel at its first step and never sends.
        # m-25143229: WhatsApp's rows Instagram can send; «Cómo llegar» only when the
        # business has a WhatsApp number to keep its address on (UX U1).
        plus=rx.fragment(
            rx.box(on_mount=IGP.load_scope, key=S.selected_connection_id, display="none"),
            rx.cond(
                IGP.pick_has_number,
                plus_menu(box, IGP.open_pick, disabled=plus_off),
                plus_menu(
                    box, IGP.open_pick, disabled=plus_off, without=frozenset({PLUS_DIRECTIONS})
                ),
            ),
        ),
        field=reply_field(
            S.draft_text,
            lambda value: S.set_draft_text(value, S.draft_chat),
            key=S.draft_chat,
            disabled=~S.can_compose | S.recording,
            field_id=_REPLY_FIELD_ID,
        ),
        send=send_button(S.press_send(S.draft_chat), loading=S.sending, disabled=~S.can_send),
        # both sit right above the field: under it, a long text pushes them off screen
        error=rx.fragment(
            rx.cond(
                S.compose_hint != "",
                rx.text(
                    S.compose_hint,
                    size="1",
                    color=T.tone_color("warn", 11),
                    role="status",
                    class_name="q-reply-error",
                ),
            ),
            rx.cond(
                S.parts_hint != "",
                rx.text(
                    S.parts_hint,
                    size="1",
                    color=T.tone_color("warn", 11),
                    role="status",
                    class_name="q-reply-error q-reply-parts",
                ),
            ),
        ),
        note=rx.text(S.reply_as, size="1", color=T.TEXT_MUTED),
    )


def _conversation() -> rx.Component:
    return thread_frame(
        CHANNEL_INSTAGRAM,
        _conversation_header(),
        _banner(S.banner, S.banner_tone),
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


def _conversation_pane() -> rx.Component:
    """The right pane: the chat just tapped, loading (`inbox_tap`); the open chat of
    either channel (m-25029798); else the hint. On a phone the pane shows only once the
    server has opened the chat (`chat_is_open`): until then the list stays, its row
    marked, so a tap that opens nothing never costs the owner their place."""
    return rx.cond(
        opening_id() != "",
        rx.box(chat_opening(), class_name="q-wa-chats__conv", width="100%"),
        rx.cond(
            WA.has_open_thread,
            whatsapp_chat_pane(),
            rx.box(
                rx.cond(
                    S.has_open_thread,
                    _conversation(),
                    rx.vstack(
                        # m-25408095: a hidden chat keeps its banner to itself.
                        rx.cond(S.open_thread_id == "", _banner(S.banner, S.banner_tone)),
                        rx.cond(WA.open_thread_id == "", whatsapp_chat_banner()),
                        no_chat_open(EMPTY_PANE_TEXT),
                        width="100%",
                    ),
                ),
                class_name="q-wa-chats__conv",
                width="100%",
            ),
        ),
    )


#: U5 (UX review of m-25029798; founder-approved 2026-11-27, m-25131413): the pane beside
#: the single list holds a chat of either channel.
EMPTY_PANE_TEXT = (
    "Elige un chat para leerlo y responder. Aquí están juntos los de Instagram y WhatsApp."
)


# ======================================================================================
# «Qualify te sugiere» (m-25249767, docs/design-system.md §11.4, §11.12-d)
# ======================================================================================
#
# Instagram's «Sugerir respuesta» (E4), gathered in the panel: the same handlers
# (`suggest_reply`, no new model call), and «Usar esta respuesta» fills the box — it
# never sends. The chip over the box («Descartar») stays in the work: it edits the box.

SUGGEST_CARD_LABEL = "Respuesta sugerida"
SUGGEST_USE_LABEL = "Usar esta respuesta"
SUGGEST_USED_LABEL = "Ya está en tu respuesta"
SUGGEST_THINKING = "Pensando una respuesta…"
SUGGEST_OPENING = "Abriendo la conversación…"
SUGGEST_REVIEW = "Revísala: tiene datos que no pudimos confirmar."
#: UX review (m-25249767, 5): needs review, and the generator named no claim.
SUGGEST_REVIEW_UNNAMED = (
    "Revísala antes de enviarla: puede tener datos de tu negocio que no están confirmados."
)
SUGGEST_SAFE = "Nada sale hasta que la envíes tú."
SUGGEST_ASK_TITLE = "¿No sabes qué responder?"
SUGGEST_ASK_TEXT = (
    "Te proponemos una respuesta con lo que sabemos de tu negocio. "
    "Nada sale hasta que tú la envíes."
)
SUGGEST_PICK_TITLE = "Elige una conversación"
SUGGEST_PICK_TEXT = "Aquí verás una respuesta sugerida para esa persona."
SUGGEST_LOCKED_TITLE = "Por ahora no puedes responder"
SUGGEST_LOCKED_TEXT = "Cuando puedas responder este chat, aquí te propondremos una respuesta."
_REPLY_FIELD_ID = "ig-reply-field"


def _locked_reason() -> rx.Var[str]:
    """Why the chat cannot be answered now, in the words the chat already uses (UX
    review, 2): the account's problem first, then the closed 24 h window."""
    return rx.cond(
        S.account_blocked_notice != "",
        S.account_blocked_notice,
        rx.cond(S.window_closed_notice != "", S.window_closed_notice, SUGGEST_LOCKED_TEXT),
    )


def _offer_card() -> rx.Component:
    d = S.offer
    return suggestion_card(
        SUGGEST_CARD_LABEL,
        chat_bubble(rx.text(d.text, white_space="pre-wrap"), direction="out"),
        rx.cond(
            d.needs_review,
            callout(rx.cond(d.claims != "", SUGGEST_REVIEW, SUGGEST_REVIEW_UNNAMED), "warn"),
        ),
        rx.cond(
            ~S.can_compose,
            rx.text(_locked_reason(), size="1", color=T.tone_color("warn", 11)),
            rx.cond(
                d.claims != "",
                rx.text("Por confirmar: " + d.claims, size="1", color=T.TEXT_MUTED),
                rx.text(SUGGEST_SAFE, size="1", color=T.TEXT_MUTED),
            ),
        ),
        use_label=rx.cond(S.offer_in_box, SUGGEST_USED_LABEL, SUGGEST_USE_LABEL),
        on_use=S.use_suggestion,
        # no «Otra sugerencia»: the service hands back the draft already pending for
        # this message, so a second press would show the same text (review of 60ff3f87)
        fills=_REPLY_FIELD_ID,
        disabled=~S.can_compose | S.busy | S.recording,
        loading=S.suggesting,
    )


def _suggest_ask() -> rx.Component:
    return empty_state(
        "message-circle-reply",
        SUGGEST_ASK_TITLE,
        SUGGEST_ASK_TEXT,
        rx.button(
            rx.icon("sparkles", size=T.ICON_SM),
            SUGGEST_LABEL,
            variant="soft",
            size="2",
            min_height=T.TAP,
            on_click=S.suggest_reply,
            disabled=~S.can_suggest,
        ),
        compact=True,
    )


def _working(text: str) -> rx.Component:
    return rx.hstack(
        loading_spinner("sm"),
        rx.text(text, size="2", color=T.TEXT_MUTED),
        spacing="2",
        align="center",
        role="status",
    )


def messages_assist_idle() -> rx.Var[bool]:
    """Nothing to suggest yet (no chat open): the desktop column starts closed then,
    unless the owner opened it (§11.12-c, founder 2026-12-11)."""
    return ~S.has_open_thread


def messages_assist_count() -> rx.Var[str]:
    """One count for the strip and «Sugerencias»: a suggestion not yet in the box."""
    return rx.cond(S.has_open_thread & S.has_offer & ~S.offer_in_box, "1", "")


def messages_assistant() -> rx.Component:
    """The panel of «Mensajes» with an Instagram chat (or none) open: pick a chat →
    (opening) → ask → thinking → the card. Refusals and failures stay the handler's
    toasts."""
    return assistant_panel(
        rx.el.div(
            rx.cond(
                ~S.has_open_thread,
                empty_state("messages-square", SUGGEST_PICK_TITLE, SUGGEST_PICK_TEXT, compact=True),
                rx.cond(
                    S.conv_loading_for != "",
                    _working(SUGGEST_OPENING),
                    rx.cond(
                        S.has_offer,
                        _offer_card(),
                        rx.cond(
                            S.suggesting,
                            _working(SUGGEST_THINKING),
                            rx.cond(
                                S.can_compose,
                                _suggest_ask(),
                                empty_state(
                                    "message-circle-off",
                                    SUGGEST_LOCKED_TITLE,
                                    _locked_reason(),
                                    compact=True,
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            # polite: a screen reader hears the suggestion arrive
            aria_live="polite",
            width="100%",
        ),
        count=messages_assist_count(),
        idle=messages_assist_idle(),
    )


def messages_assist_shown() -> rx.Var[bool]:
    """Only Instagram suggests replies (`reply_box_vm.draws(…, TOOL_SUGGEST)`): with a
    WhatsApp chat open the screen has no AI help, so neither panel nor button (§11.4)."""
    return ~WA.has_open_thread


def chat_is_open() -> rx.Var[bool]:
    """A chat of either channel is open beside the single list (m-25029798)."""
    return S.has_open_thread | WA.has_open_thread


# ======================================================================================
# The tab
# ======================================================================================


def _accounts_error() -> rx.Component:
    """The Instagram accounts could not be read: the single list still works, but an
    Instagram row cannot open until this is retried."""
    return rx.cond(
        S.load_error != "",
        retry_callout(S.load_error, S.load_accounts),
        rx.fragment(),
    )


def _instagram_tools() -> rx.Component:
    """The Instagram account's own doors, over the list: which account (only with more
    than one) and the access banner (§6.3). Its «Preguntas iniciales» left for «Ajustes
    de chats» (m-25017861, D1: settings apart from the messages). The «never checked»
    banner stays out when the empty list already says it (m-25418623); with nothing to
    show, the block is not in the tree."""
    said_by_list = (S.access.kind == ACCESS_NEVER_SYNCED) & InboxListState.unchecked_empty
    return rx.cond(
        S.has_accounts & (S.has_many_accounts | (S.show_access_banner & ~said_by_list)),
        rx.vstack(
            rx.cond(
                S.has_many_accounts,
                rx.hstack(
                    account_selector(),
                    spacing="3",
                    align="center",
                    wrap="wrap",
                    width="100%",
                ),
                rx.fragment(),
            ),
            rx.cond(said_by_list, rx.fragment(), access_banner()),
            spacing="3",
            width="100%",
        ),
        rx.fragment(),
    )


def messages_tab() -> rx.Component:
    """«Por responder» › «Mensajes» (m-24842990; m-25017859; m-25029798): the single list
    of every connected chat channel (`inbox_list_page`) at the left, and the open chat of
    either channel at the right — Instagram's from this module, WhatsApp's the mountable
    piece of `whatsapp_tab_chats` (its layers only while it is open). Under 768 px one
    pane at a time (`.q-wa-chats--open`)."""
    return rx.vstack(
        reconnect_result_panel(),
        _heartbeat(),
        rx.script(src="/qualify-voice.js"),
        _accounts_error(),
        # U1 (UX review of m-25029798): the Instagram account's doors are about the
        # list, never over an open chat of either channel, at every width.
        rx.cond(chat_is_open(), rx.fragment(), _instagram_tools()),
        rx.box(
            inbox_list_pane(),
            _conversation_pane(),
            class_name=rx.cond(
                chat_is_open(),
                "q-wa-chats q-conv-chats q-wa-chats--open",
                "q-wa-chats q-conv-chats",
            ),
        ),
        rx.cond(WA.has_open_thread, whatsapp_chat_layers()),
        rx.cond(S.has_open_thread, instagram_pick_drawer()),
        templates_manager(),
        spacing="4",
        width="100%",
    )
