"""Reflex state for `/conversations` (QUA-226, E2): the multichannel private inbox.

Custody, inherited from `whatsapp_chats_state.py`: the tenant comes from `AuthState`
(server-side, through `get_state`, never as an event argument); the state holds only the
frozen VMs of `conversations_vm.py` in client vars; the raw records a refresh merges live
in backend-only (`_`) vars and never reach the browser. Every Postgres call runs in a
background event through `asyncio.to_thread`.

**Loading.** `enter_page` (the route's `on_load`) loads the tenant's Instagram accounts,
selects the first one that can read messages and loads its access state and thread list.
Switching the account resets everything tied to the previous one. A thread id or an
account id arriving from the browser is accepted only if the lists already hold it.

**Reading.** Opening a thread loads its messages, marks it read (`mark_read` is the
service's, `GREATEST` on `last_read_at`) and shows the counterpart «Visto» on Instagram
(`mark_seen`, best-effort). The row's attention flips to «Leída» locally before the
refresh confirms it. `close_conversation` leaves the pane (the ✕ on desktop, ← on a
phone).

**Writing.** While the person types, `typing_on` goes to the counterpart at most once
every `_TYPING_EVERY` seconds (Instagram clears it by itself). `send_reply` resolves the
logged-in person's `users.id` once per session, then `gateway().reply(...)` (one outbox
row per ≤ 1000-char part), `reply_media(...)` and/or `reply_sticker(...)` — the human
approval is that id and the instant. The service refuses before writing when the window
is closed (`WindowClosed`) or the channel has no sender (`UnknownChannel`); both are
worded, never a 500. Nothing is sent inline: the row waits in the outbox for the worker,
and the bubble says «Enviando» until then.

**Attachments.** A dropped file (photo, audio, video, PDF) is staged in R2 right away
(`stage_attachment`) and shown as a chip; it is queued only when «Enviar» is pressed.
One attachment per reply; text and attachment together become two replies (Instagram
takes one body per message). A **voice note** is recorded by `assets/qualify-voice.js`
(WAV, in the browser) and handed over in base64 parts under the websocket's 1 MB limit:
`stop_recording` → `voice_stopped` (how many parts) → `voice_part` × n → staged like any
other audio.

**Assisted replies (E4).** «Sugerir respuesta» asks the gateway for ONE draft of the
last inbound. Since m-25249767 it lands in «Qualify te sugiere» (`offer`), not in the
box: «Usar esta respuesta» (`use_suggestion`) puts its text in the box, with a chip that
says it is a suggestion (and «requiere revisión» when the generator could not ground
something). The person edits or not; on «Enviar» the draft in the box is decided
(`accepted` / `edited`) and its id travels in the approval; an offer never used is
`discarded` once the person answers with their own words. «Descartar» decides
`discarded`. A gate refusal is a toast, never an error.

**Message templates (m-24789472, PR 1).** «Plantillas», beside the tools, opens the
account's library (loaded once per account, the four defaults seeded on first use).
Picking one asks the gateway to render it for THIS thread (`{nombre}`, `{marca}`) and
puts the text in the box, REPLACING what was there — the same as «Sugerir respuesta»; a
suggestion in the box is set aside (`discarded`). A line over the box then names what is
still to be completed (a `{variable}` with no value, a `[fill-in]`) until the person
replaces it. Picking never sends and never queues: the text leaves only through
`send_reply`. «Editar mensajes guardados» opens a drawer to create, edit, delete (with
confirmation) and reorder; the service's refusals (`ReplyTemplateError.message`) are
shown inline as they come.

**Refresh.** A hidden `rx.moment` heartbeat in the page (15 s) calls `refresh`, which
re-reads the access state, the list and the open conversation without skeletons. A thread
whose newest inbound arrived since the last read pulses and is announced with a toast. A
failed sync is a short toast too — once per failure, never a banner.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import dataclasses
import json
import logging
import math
import time
from collections.abc import AsyncIterator, Mapping
from datetime import UTC, datetime
from functools import partial
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import reflex as rx
from qualify_api.auth.business import NotAMember
from qualify_api.claude_tools import ClaudeToolError, MissingAPIKey
from qualify_api.conversations.contracts import (
    ACTION_MARK_SEEN,
    ACTION_TYPING_OFF,
    ACTION_TYPING_ON,
    UnknownChannel,
)
from qualify_api.conversations.drafts import DraftStatus, InvalidDraftTransition, UnknownDraft
from qualify_api.conversations.interactive import InteractiveMessageError
from qualify_api.conversations.outbox import ApprovalRequired
from qualify_api.conversations.repository import MessageRecord
from qualify_api.conversations.service import (
    CapabilityUnavailable,
    ThreadChangedSinceSeen,
    ThreadNotFound,
    ThreadView,
    WindowClosed,
)
from qualify_api.conversations.suggest import SuggestionRefused
from qualify_api.conversations.templates import (
    ERR_TEMPLATE_NOT_FOUND,
    ReplyTemplateError,
    ReplyTemplateNotFound,
)
from qualify_api.inbox.channels import UnknownChannel as NotAnInboxChannel
from qualify_api.inbox.dispatch import ActionNotSupported, DraftNotSupported
from qualify_api.inbox.dispatch import ThreadNotFound as DispatchThreadNotFound
from qualify_api.inbox.dispatch import WindowClosed as DispatchWindowClosed
from qualify_api.tenancy.acting import acting_login, require_acting_member
from sqlalchemy.exc import SQLAlchemyError

from .auth_state import AuthState
from .chat_drafts import (
    SavedDraft,
    chat_key,
    preview_lines,
    with_draft,
    with_late_text,
    without_draft,
    without_sent,
)
from .conversations_provider import gateway
from .conversations_vm import (
    BUTTON_LINK,
    BUTTON_REPLY,
    EMPTY_ACCESS,
    EMPTY_ACCOUNT,
    EMPTY_ATTACHMENT,
    EMPTY_DRAFT,
    EMPTY_THREAD,
    FEATURE_OFF,
    HEART_TEXT,
    MAX_BUTTON_TEXT_CHARS,
    MAX_QUICK_REPLIES,
    MAX_QUICK_REPLY_TITLE_CHARS,
    MAX_TEMPLATE_BODY_CHARS,
    MAX_TEMPLATE_BUTTONS,
    MAX_TEMPLATE_TITLE_CHARS,
    MAX_TEMPLATES_PER_ACCOUNT,
    MEDIA_AUDIO,
    NO_INBOUND_NOTICE,
    QUIET_ACCESS_KINDS,
    UNKNOWN_PERSON,
    VOICE_CONTENT_TYPE,
    WINDOW_CLOSED_NOTICE,
    AccessVM,
    AccountVM,
    AttachmentVM,
    ButtonVM,
    DraftVM,
    FeatureVM,
    MessageVM,
    TemplateVM,
    ThreadExtra,
    ThreadRowVM,
    UnsentItem,
    add_quick_reply,
    attention_pill,
    build_access_vm,
    build_button_vms,
    build_conversation,
    build_draft_vm,
    build_template_rows,
    build_thread_row,
    buttons_body_error,
    changed_since_seen_notice,
    char_counter,
    classify_attachment,
    composer_enabled,
    composer_interactive_error,
    moved_order,
    newly_pending,
    quick_replies_counter,
    remove_at,
    reply_as_label,
    reply_parts_hint,
    reply_sent_message,
    seen_inbound_at,
    suggestion_refusal_label,
    template_counter,
    template_notice,
    validate_reply,
    voice_note_name,
)
from .nav_url import (
    conversation_href,
    inbox_back_script,
    list_view,
    push_url_script,
    replace_url_script,
    thread_param,
    uuid_param,
)
from .pending_state import PendingState
from .reply_box_vm import (
    CHAT_GONE_ELSEWHERE,
    CHAT_GONE_UNSENT,
    HEART_OTHER_CHAT,
    IG_REPLY_FIELD_ID,
    SEND_FAILED_RETRY,
    UNCONFIRMED_NOTICE,
    enviar_refused,
    show_restored_script,
)
from .tenant import tenant_uuid
from .whatsapp_chats_vm import switched_chat_toast

logger = logging.getLogger(__name__)

_NO_SESSION = "No hay ninguna sesión de negocio activa. Vuelve a iniciar sesión."
_ACCOUNTS_FAILED = (
    "No se pudieron cargar las cuentas conectadas. Vuelve a intentarlo en un momento."
)
_LIST_FAILED = "No se pudieron cargar las conversaciones. Vuelve a intentarlo en un momento."
_CONV_FAILED = "No se pudo cargar esta conversación. Vuelve a intentarlo en un momento."
_THREAD_GONE = "Esa conversación ya no está disponible en esta cuenta."
#: For the toast: the account on screen may be another one.
_THREAD_GONE_REASON = "esa conversación ya no está disponible."
#: m-25018661: a send refused for a closed window when the cause cannot be re-read.
WINDOW_CLOSED_NEUTRAL = "Ya no se puede responder a esta conversación."
#: m-25018661: the open chat left the list (a refresh or a re-load of the same account)
#: while the owner had something in the composer. Neutral on purpose: the list is the
#: newest 50 threads of the account, so a thread can also drop out without anyone
#: unsending — the cause cannot be told apart.
_THREAD_GONE_TEXT_KEPT = (
    "Este chat ya no aparece en tu lista y tu mensaje no se envió. "
    "Si el chat vuelve, tu texto estará ahí."
)
_THREAD_GONE_FILE_LOST = "Este chat ya no aparece en tu lista. Lo que ibas a enviar no salió."
_NO_USER = (
    "No encontramos tu usuario en este negocio, así que no podemos firmar la respuesta. "
    "Pide al equipo de Qualify que lo revise."
)
#: The same, in a toast said with another chat on screen.
_NO_USER_REASON = (
    "no encontramos tu usuario en este negocio. Pide al equipo de Qualify que lo revise."
)
_NO_SENDER = (
    "Todavía no podemos enviar mensajes por este canal desde Qualify. "
    "Responde desde Instagram por ahora."
)
_REJECTED = "Instagram no acepta esa respuesta tal como está."
_ACTION_FAILED = "No se pudo completar la acción. Vuelve a intentarlo en un momento."
_NEEDS_APPROVAL = SEND_FAILED_RETRY  # U3: one wording on both channels
_ATTACH_FAILED = "No se pudo guardar el adjunto. Vuelve a intentarlo en un momento."
_ATTACH_UNREADABLE = "No se pudo leer el archivo."
_HIDDEN = "Mensaje eliminado para ti. La otra persona sigue viéndolo en Instagram."
_HEART_QUEUED = "Tu corazón sale en unos segundos."
_SYNC_FAILED_TOAST = (
    "No pudimos traer los mensajes nuevos de Instagram. Lo intentamos de nuevo enseguida."
)
_SUGGEST_UNAVAILABLE = "Ahora no podemos sugerirte una respuesta. Escríbela tú."
_SUGGEST_FAILED = "No se pudo generar la sugerencia. Vuelve a intentarlo en un momento."
_SUGGEST_READY = "Sugerencia lista. Revísala, edítala si hace falta y envíala."
_MIC_DENIED = "No se pudo usar el micrófono. Revisa el permiso del navegador."
_VOICE_EMPTY = "La grabación quedó vacía."
_VOICE_BROKEN = "No se pudo recibir la grabación. Vuelve a intentarlo."
_TEMPLATES_FAILED = "No se pudieron cargar las plantillas. Vuelve a intentarlo en un momento."
_TEMPLATE_FAILED = "No se pudo usar la plantilla. Vuelve a intentarlo en un momento."
_TEMPLATE_SAVE_FAILED = "No se pudo guardar la plantilla. Vuelve a intentarlo en un momento."
_TEMPLATE_ACTION_FAILED = "No se pudo cambiar la plantilla. Vuelve a intentarlo en un momento."
_TEMPLATE_CREATED = "Plantilla creada."
_TEMPLATE_SAVED = "Cambios guardados."
_TEMPLATE_DELETED = "Plantilla borrada."
_TOAST_MS = 4000
#: m-25418728: on a phone «Usar esta respuesta» leaves «Enviar» in view once the sheet has
#: folded and the text is painted; the field is not focused (no keyboard).
_SHOW_SEND_ON_PHONE = (
    "setTimeout(() => { if (!window.matchMedia('(max-width: 767px)').matches) return;"
    " const send = document.querySelector('.q-chat-thread .q-reply-send');"
    " if (!send) return; send.style.scrollMarginBottom = '2rem';"
    " send.scrollIntoView({behavior: 'instant', block: 'nearest'}); }, 250)"
)
#: m-25026457: what the header's one status button may ask for.
CHAT_STATUS_ACTIONS = frozenset({"close", "reopen"})
#: A late ❤️ tap this soon after that chat's heart was (or may have been) queued says nothing.
_HEART_QUIET_S = 10.0


@dataclasses.dataclass(frozen=True)
class _ReplyPlan:
    """What one «Enviar» froze under the lock (m-25027374)."""

    text: str
    attachment: AttachmentVM
    suggestion: DraftVM
    buttons: list[ButtonVM]
    quick_replies: list[str]
    thread_id: str
    connection_id: str
    #: m-25407367: the intent's key; a retry after a failure reuses it.
    request_key: str
    #: The contact's name, for a failure said after the chat changed ("" = unnamed).
    who: str
    #: An earlier attempt from this chat was still unconfirmed when this one was sent.
    unsure: bool


class _NoSession(Exception):
    """No tenant or ids to act on (never a subclass of a backend refusal)."""


def _as_reason(sentence: str) -> str:
    """A banner sentence continued after «no se envió: »."""
    return sentence[:1].lower() + sentence[1:]


def _closed_window_reason(notice: str) -> str:
    """The toast's short form of a closed-window banner, which points at «aquí»."""
    return {
        WINDOW_CLOSED_NOTICE: "pasaron más de 24 horas desde su último mensaje.",
        NO_INBOUND_NOTICE: "esa persona eliminó sus mensajes.",
        WINDOW_CLOSED_NEUTRAL: "ya no se puede responder en ese chat.",
    }.get(notice, _as_reason(notice))


def _heart_in_doubt(who: str) -> str:
    """The toast for a ❤️ that may have gone ("" = no name to say)."""
    if who:
        return (
            f"No sabemos si tu corazón le llegó a {who}. "
            "Revisa ese chat antes de enviarlo de nuevo."
        )
    return "No sabemos si tu corazón llegó. Revisa el chat antes de enviarlo de nuevo."


def _inbox_list_restore_scroll() -> rx.event.EventHandler:
    """m-25029798: the open chat closed — the single list goes back to its scroll."""
    from .inbox_list_state import InboxListState

    return InboxListState.restore_scroll


def _inbox_list_refresh() -> rx.event.EventHandler:
    """m-25017859: the single list of «Por responder» re-reads after an action on a chat
    (imported here: `inbox_list_state` imports this module)."""
    from .inbox_list_state import InboxListState

    return InboxListState.refresh


def _suggest_failure_words(exc: Exception) -> str:
    """The vendor's error, in the person's words when it is one they can act on."""
    text = str(exc).lower()
    if "credit balance" in text or "billing" in text:
        return (
            "Ahora no podemos sugerirte una respuesta por un problema de nuestro lado. "
            "Escríbela tú y avisa al equipo de Qualify."
        )
    if "rate" in text and "limit" in text:
        return "Hay mucha demanda ahora mismo. Vuelve a intentarlo en un momento."
    return _SUGGEST_FAILED


#: `typing_on` is re-sent at most this often while the person keeps typing.
_TYPING_EVERY_S = 6.0

_DB_ERRORS = (SQLAlchemyError,)

_JS_VOICE_START = "window.qualifyVoice ? window.qualifyVoice.start() : false"
_JS_VOICE_STOP = (
    'window.qualifyVoice ? window.qualifyVoice.stop() : \'{"seconds":0,"bytes":0,"parts":0}\''
)
_JS_VOICE_CANCEL = "window.qualifyVoice && window.qualifyVoice.cancel()"
_JS_VOICE_CLEAR = "window.qualifyVoice && window.qualifyVoice.clear()"


def _js_voice_part(index: int) -> str:
    return f"window.qualifyVoice ? window.qualifyVoice.part({int(index)}) : ''"


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def _uuid(value: str) -> UUID | None:
    try:
        return UUID(value)
    except (ValueError, TypeError):
        return None


def default_account(accounts: list[AccountVM]) -> str:
    """Which account the inbox opens on: the first one that can actually read messages
    (scope granted, connection alive); failing that, the first one — its banner then says
    what to fix. "" without accounts."""
    for account in accounts:
        if account.can_manage_dms and not account.is_degraded:
            return account.connection_id
    return accounts[0].connection_id if accounts else ""


class ConversationsState(rx.State):
    """State for `/conversations`."""

    # -- accounts -----------------------------------------------------------------------
    accounts: list[AccountVM] = []
    selected_connection_id: str = ""
    accounts_loaded: bool = False
    accounts_loading: bool = False
    load_error: str = ""

    # -- access (the banner over the list) ----------------------------------------------
    access: AccessVM = EMPTY_ACCESS

    # -- list ---------------------------------------------------------------------------
    rows: list[ThreadRowVM] = []
    list_loaded_for: str = ""
    list_loading_for: str = ""
    list_error: str = ""

    # -- conversation -------------------------------------------------------------------
    open_thread_id: str = ""
    messages: list[MessageVM] = []
    conv_loaded_for: str = ""
    conv_loading_for: str = ""
    conv_error: str = ""
    # m-25026457: «Cerrar» / «Reabrir» in flight ("close" | "reopen" | "").
    chat_status_busy: str = ""

    # -- composer -----------------------------------------------------------------------
    draft_text: str = ""
    attachment: AttachmentVM = EMPTY_ATTACHMENT
    attaching: bool = False
    sending: bool = False
    banner: str = ""
    banner_tone: str = "info"
    # E4: the suggestion the box holds, if any.
    suggestion: DraftVM = EMPTY_DRAFT
    # m-25249767: the suggestion «Qualify te sugiere» offers; «Usar» moves it to the box.
    offer: DraftVM = EMPTY_DRAFT
    suggesting: bool = False
    # Voice note: recording / receiving its parts.
    recording: bool = False
    receiving_voice: bool = False

    # -- message templates (m-24789472) -------------------------------------------------
    templates: list[TemplateVM] = []
    templates_loaded_for: str = ""  # the account whose library `templates` holds
    templates_loading: bool = False
    templates_error: str = ""
    templates_menu_open: bool = False
    applying_template_id: str = ""
    # What the last picked template left to complete (the notice re-checks the box).
    applied_unresolved: list[str] = []
    applied_blanks: list[str] = []
    # The manager drawer and its form.
    templates_manager_open: bool = False
    template_form_open: bool = False
    template_editing_id: str = ""  # "" while creating
    template_form_title: str = ""
    template_form_body: str = ""
    template_form_error: str = ""
    template_saving: bool = False
    template_confirm_delete_id: str = ""
    templates_working: bool = False
    # m-24789472 (phase 3): the form's buttons (0–3).
    template_form_buttons: list[ButtonVM] = []

    # -- quick replies and buttons in the composer (m-24789472, phase 3) ------------------
    quick_replies_feature: FeatureVM = FEATURE_OFF
    buttons_feature: FeatureVM = FEATURE_OFF
    quick_replies_open: bool = False
    quick_replies: list[str] = []
    quick_reply_input: str = ""
    quick_reply_error: str = ""
    # The picked template's buttons: a read-only preview under the box.
    applied_buttons: list[ButtonVM] = []

    # -- backend only -------------------------------------------------------------------
    _zone_name: str = ""
    _user_id: str = ""
    _records: list[MessageRecord] = []
    _unsent: list[UnsentItem] = []
    _media_sources: dict[str, str] = {}
    #: m-25407367: the request key of the «Enviar» in the box, and what it was minted for.
    _send_key: str = ""
    _send_content: str = ""
    #: m-25419953: the unsent text of every chat that is not on screen (`chat_drafts`).
    #: With them, the chats this tab has had open (a late keystroke may only name one of
    #: them) and what was last sent from each, until it is opened again.
    _drafts: dict[str, SavedDraft] = {}
    _opened_chats: set[str] = set()
    _sent_texts: dict[str, str] = {}
    #: m-25419953: chats to warn about when opened again, because their unconfirmed send
    #: carried more than text or failed with the chat off screen; the chat whose restored
    #: text is still to be brought into view; a toast a list read leaves for its caller.
    #: chat → whether that send had text (emptying the box then drops the warning).
    _unconfirmed: dict[str, bool] = {}
    _restored: str = ""
    _toast_due: str = ""
    #: The chat of the send that has `sending` taken.
    _sending_chat: str = ""
    #: chat → when its ❤️ was, or may have been, queued (`time.monotonic`); `inf` while it goes.
    _hearts: dict[str, float] = {}
    #: chat → `request_key` of a reply that may have gone. Only for the toast of a retry.
    _doubted: dict[str, str] = {}
    #: chat → the staged file it was left with, never sent; "" once a file of it went.
    _left_files: dict[str, str] = {}
    _refreshing: bool = False
    _refresh_again: bool = False
    _typing_sent_at: float = 0.0
    _sync_failure_key: str = ""
    _voice_parts: list[str] = []
    _voice_total: int = 0
    _voice_seconds: int = 0
    #: m-25408095: the page was left with this chat open. It is not on screen (and keeps
    #: what was being written) until the address asks for it again or it is tapped.
    _away: bool = False
    #: m-25408095: the newest entry's address (`follow_address`; None before one), and
    #: whether the owner has asked for, opened, closed or left a chat since that entry.
    #: `restore_address` comes after the reads, with the address of the event that started
    #: them: it applies this one instead, and nothing once the owner has acted.
    _entry_params: dict[str, str] | None = None
    _acted: bool = False
    #: m-25017859: the thread a row of the single list asked for, opened once this
    #: account's list holds it.
    #: m-25029798: the next chat's address replaces the current one (a chat of the
    #: other channel was open beside the list), as one Instagram chat replaces another.
    _replace_url: bool = False
    _pending_open: str = ""
    #: m-25408095: the account of a row tapped before the accounts were read.
    _pending_connection: str = ""
    #: The chat opened by id (not in this account's newest), kept while it is open.
    _pinned_thread: str = ""

    # ==================================================================================
    # Computed vars
    # ==================================================================================

    @rx.var
    def has_accounts(self) -> bool:
        return len(self.accounts) > 0

    @rx.var
    def has_many_accounts(self) -> bool:
        return len(self.accounts) > 1

    @rx.var
    def show_no_accounts(self) -> bool:
        return self.accounts_loaded and not self.accounts

    @rx.var
    def selected_account(self) -> AccountVM:
        for account in self.accounts:
            if account.connection_id == self.selected_connection_id:
                return account
        return EMPTY_ACCOUNT

    @rx.var
    def show_access_banner(self) -> bool:
        return self.selected_connection_id != "" and self.access.kind not in QUIET_ACCESS_KINDS

    # m-25017859: the list and its chips are the single list of «Por responder»
    # (`InboxListState`); `rows` stays as this account's own read — what the open
    # chat's header, «Cerrar» / «Reabrir» and the refresh's notices need.

    @rx.var
    def list_ready(self) -> bool:
        return self.list_loaded_for != ""

    @rx.var
    def list_empty(self) -> bool:
        return self.list_loaded_for != "" and len(self.rows) == 0

    @rx.var
    def opening_thread_id(self) -> str:
        """The chat of the single list still being fetched (`inbox_tap`)."""
        return self._pending_open

    @rx.var
    def has_open_thread(self) -> bool:
        return self.open_thread_id != "" and not self._away

    @rx.var
    def open_thread(self) -> ThreadRowVM:
        for row in self.rows:
            if row.thread_id == self.open_thread_id:
                if self.selected_account.status == "active":
                    return row
                # m-25407368: never «Puedes escribirle» on a disconnected account.
                return dataclasses.replace(row, window_line="", window_line_tone="neutral")
        return EMPTY_THREAD

    @rx.var
    def conv_ready(self) -> bool:
        return self.open_thread_id != "" and self.conv_loaded_for == self.open_thread_id

    @rx.var
    def account_can_reply(self) -> bool:
        account = self.selected_account
        return account.can_manage_dms and not account.is_degraded

    @rx.var
    def can_compose(self) -> bool:
        return composer_enabled(
            self.open_thread.window_open, self.open_thread_id != "", self.account_can_reply
        )

    @rx.var
    def has_attachment(self) -> bool:
        return self.attachment.object_key != ""

    @rx.var
    def has_suggestion(self) -> bool:
        return self.suggestion.draft_id != ""

    @rx.var
    def has_offer(self) -> bool:
        return self.offer.draft_id != ""

    @rx.var
    def offer_in_box(self) -> bool:
        """The panel's suggestion is the one already in the box («Ya está en tu respuesta»)."""
        return self.offer.draft_id != "" and self.offer.draft_id == self.suggestion.draft_id

    @rx.var
    def busy(self) -> bool:
        """Anything in flight that should hold the composer's other actions."""
        return self.sending or self.attaching or self.suggesting or self.receiving_voice

    @rx.var
    def compose_error(self) -> str:
        interactive = composer_interactive_error(
            self.draft_text,
            quick_replies=len(self.quick_replies_to_send),
            buttons_will_send=self.buttons_will_send,
        )
        if interactive:
            return interactive
        if self.attachment.object_key and not self.draft_text.strip():
            return ""
        return validate_reply(self.draft_text)

    @rx.var
    def compose_hint(self) -> str:
        """What stops the reply, over the box: shown once the person typed something or
        set quick replies (an empty box needs no scolding: «Enviar» is off)."""
        if self.draft_text.strip() or self.quick_replies:
            return self.compose_error
        return ""

    @rx.var
    def parts_hint(self) -> str:
        """Under the box: in how many messages a long text goes out. A message with
        buttons is never split."""
        return "" if self.buttons_will_send else reply_parts_hint(self.draft_text)

    # -- quick replies and buttons (m-24789472, phase 3) ---------------------------------

    @rx.var
    def has_applied_buttons(self) -> bool:
        return len(self.applied_buttons) > 0

    @rx.var
    def buttons_will_send(self) -> bool:
        """The picked template's buttons go out with the reply (`reply_buttons`) only
        while messages with buttons are on; otherwise the text goes out alone, and the
        composer says so before the person sends."""
        return len(self.applied_buttons) > 0 and self.buttons_feature.enabled

    @rx.var
    def buttons_dropped_notice(self) -> bool:
        return len(self.applied_buttons) > 0 and not self.buttons_feature.enabled

    @rx.var
    def can_add_quick_replies(self) -> bool:
        """The «Respuestas rápidas» editor accepts options: the feature is on and the
        message is not one with buttons (Instagram takes one or the other)."""
        return self.quick_replies_feature.enabled and not self.buttons_will_send

    @rx.var
    def quick_replies_to_send(self) -> list[str]:
        return list(self.quick_replies) if self.can_add_quick_replies else []

    @rx.var
    def quick_replies_count_label(self) -> str:
        return quick_replies_counter(len(self.quick_replies))

    @rx.var
    def quick_reply_input_counter(self) -> str:
        return char_counter(self.quick_reply_input, MAX_QUICK_REPLY_TITLE_CHARS)

    @rx.var
    def quick_replies_at_limit(self) -> bool:
        return len(self.quick_replies) >= MAX_QUICK_REPLIES

    @rx.var
    def can_send(self) -> bool:
        return (
            self.can_compose and self.compose_error == "" and not self.busy and not self.recording
        )

    @rx.var
    def can_suggest(self) -> bool:
        return self.can_compose and not self.busy and not self.recording

    @rx.var
    def reply_as(self) -> str:
        return reply_as_label(self.selected_account)

    @rx.var
    def window_notice(self) -> str:
        """The sentence over the composer: when the person can still answer, or why not."""
        if not self.open_thread_id:
            return ""
        return self.open_thread.window_label

    @rx.var
    def window_closed_notice(self) -> str:
        if self.open_thread_id and not self.open_thread.window_open:
            # The row's own words: the 24 h, or «no queda ningún mensaje» (m-25018661).
            return self.open_thread.window_label
        return ""

    # -- message templates --------------------------------------------------------------

    @rx.var
    def templates_ready(self) -> bool:
        return (
            self.selected_connection_id != ""
            and self.templates_loaded_for == self.selected_connection_id
        )

    @rx.var
    def templates_empty(self) -> bool:
        return self.templates_ready and len(self.templates) == 0

    @rx.var
    def templates_counter(self) -> str:
        return template_counter(len(self.templates))

    @rx.var
    def templates_at_limit(self) -> bool:
        return len(self.templates) >= MAX_TEMPLATES_PER_ACCOUNT

    @rx.var
    def can_open_templates(self) -> bool:
        """The picker opens with a conversation on screen; using a template also needs
        the composer (`can_use_template`), managing the library does not."""
        return self.open_thread_id != "" and not self.busy and not self.recording

    @rx.var
    def can_use_template(self) -> bool:
        return self.can_compose and not self.busy and not self.recording

    @rx.var
    def template_fill_notice(self) -> str:
        return template_notice(self.draft_text, self.applied_unresolved, self.applied_blanks)

    @rx.var
    def template_form_heading(self) -> str:
        return "Editar plantilla" if self.template_editing_id else "Nueva plantilla"

    @rx.var
    def template_title_counter(self) -> str:
        return char_counter(self.template_form_title, MAX_TEMPLATE_TITLE_CHARS)

    @rx.var
    def template_body_counter(self) -> str:
        """«120/1000», or «120/640» once the template has buttons (one message)."""
        limit = MAX_BUTTON_TEXT_CHARS if self.template_form_buttons else MAX_TEMPLATE_BODY_CHARS
        return char_counter(self.template_form_body, limit)

    @rx.var
    def template_form_body_error(self) -> str:
        """The 640 rule, inline under the message while the person types."""
        return buttons_body_error(self.template_form_body, bool(self.template_form_buttons))

    @rx.var
    def template_form_buttons_counter(self) -> str:
        return f"{len(self.template_form_buttons)}/{MAX_TEMPLATE_BUTTONS}"

    @rx.var
    def template_form_buttons_full(self) -> bool:
        return len(self.template_form_buttons) >= MAX_TEMPLATE_BUTTONS

    @rx.var
    def templates_account_label(self) -> str:
        label = self.selected_account.label
        return f"Plantillas de {label}" if label else "Plantillas de esta cuenta"

    @rx.var
    def account_blocked_notice(self) -> str:
        """Why the composer is off for reasons of the account, not of the window."""
        if not self.open_thread_id or self.account_can_reply:
            return ""
        if self.selected_account.is_degraded:
            return "Esta cuenta está desconectada. Pulsa «Volver a conectar» para responder."
        return "Falta el permiso de mensajes. Pulsa «Volver a conectar» y acepta el permiso."

    # ==================================================================================
    # Plumbing
    # ==================================================================================

    async def _tenant(self) -> UUID | None:
        auth = await self.get_state(AuthState)
        return tenant_uuid(auth.session_tenant_id) if auth.session_tenant_id else None

    async def _login(self) -> UUID | None:
        """The session's login (server-side, `AuthState._auth_user_id`), for
        `acting_login`: the send services then check, fresh, that this login is still a
        member of the business (ADR 43 S5) — as ads and connections do (m-25027374).
        Call it under `async with self`."""
        auth = await self.get_state(AuthState)
        return _uuid(auth._auth_user_id) if auth._auth_user_id else None

    def _now(self) -> datetime:
        return datetime.now(UTC)

    def _reset_templates(self) -> None:
        """Everything tied to one account's library (the account changed)."""
        self.templates = []
        self.templates_loaded_for = ""
        self.templates_loading = False
        self.templates_error = ""
        self.templates_menu_open = False
        self.templates_manager_open = False
        self._close_template_form()
        self.template_confirm_delete_id = ""
        self.templates_working = False

    def _close_template_form(self) -> None:
        self.template_form_open = False
        self.template_editing_id = ""
        self.template_form_title = ""
        self.template_form_body = ""
        self.template_form_error = ""
        self.template_saving = False
        self.template_form_buttons = []

    def _reset_list(self, connection_id: str) -> None:
        """The list of `connection_id` from scratch, with no chat open."""
        self._change_chat(connection_id, "")
        self._reset_templates()
        self.rows = []
        self.list_loaded_for = ""
        self.list_loading_for = ""
        self.list_error = ""
        self.access = EMPTY_ACCESS

    @rx.var
    def unsent_previews(self) -> dict[str, str]:
        """m-25419953: «Sin enviar: …» of each chat's row in «Por responder». Not for a
        send in flight or unconfirmed: that text may already have gone."""
        sending = self._sending_chat if self.sending else ""
        return preview_lines(self._drafts, hidden={*self._unconfirmed, sending})

    @rx.var
    def draft_chat(self) -> str:
        """The chat the reply box is typing in (m-25419953)."""
        return chat_key(self.selected_connection_id, self.open_thread_id)

    def _change_chat(self, connection_id: str, thread_id: str) -> None:
        """The one place the open chat (or account) changes (m-25419953): what is in the
        box is saved under the chat it was typed in BEFORE the ids move, and the new
        chat gets its own back."""
        old = chat_key(self.selected_connection_id, self.open_thread_id)
        self._drafts = with_draft(
            self._drafts,
            old,
            SavedDraft(
                text=self.draft_text,
                send_key=self._send_key,
                send_content=self._send_content,
                suggestion=self.suggestion if self.suggestion.draft_id else None,
                unresolved=tuple(self.applied_unresolved),
                blanks=tuple(self.applied_blanks),
            ),
        )
        if old and self.attachment.object_key:  # dropped below: not saved
            self._left_files = {**self._left_files, old: self.attachment.object_key}
        self.selected_connection_id = connection_id
        self.open_thread_id = thread_id
        self._reset_conversation()
        key = chat_key(connection_id, thread_id)
        self._opened_chats = self._opened_chats | ({old, key} - {""})
        self._sent_texts = {k: v for k, v in self._sent_texts.items() if k != key}
        self._left_files = {k: v for k, v in self._left_files.items() if k != key}
        saved = self._drafts.get(key)
        self._restored = key if saved else ""
        if saved is None:
            return
        self._drafts = without_draft(self._drafts, key)
        self.draft_text = saved.text
        self._send_key, self._send_content = saved.send_key, saved.send_content
        self.suggestion = saved.suggestion or EMPTY_DRAFT
        self.applied_unresolved = list(saved.unresolved)
        self.applied_blanks = list(saved.blanks)

    def _forget_chat(self, key: str) -> None:
        """A chat that no longer exists (m-25419953): its text goes with it."""
        self._drafts = without_draft(self._drafts, key)
        self._opened_chats = self._opened_chats - {key}
        self._left_files = {k: v for k, v in self._left_files.items() if k != key}
        self._unmark(key)
        self._undoubt(key)

    def _undoubt(self, key: str) -> None:
        self._doubted = {k: v for k, v in self._doubted.items() if k != key}

    def _knows(self, key: str) -> bool:
        """m-25419953: a chat this tab still has (not one from before a logout)."""
        return key in self._opened_chats or key == self.draft_chat

    def _mark_unconfirmed(self, key: str, text: str) -> None:
        if self._knows(key):
            had_text = self._unconfirmed.get(key, True) and bool(text)
            self._unconfirmed = {**self._unconfirmed, key: had_text}

    def _unmark(self, key: str) -> None:
        self._unconfirmed = {k: v for k, v in self._unconfirmed.items() if k != key}

    def _drop_warning(self) -> None:
        """The box was emptied: nothing left to send twice. Attachment-only stays."""
        if self._unconfirmed.get(self.draft_chat):
            self._unmark(self.draft_chat)
            if self.banner == UNCONFIRMED_NOTICE:
                self.banner = ""

    def _contact_name(self) -> str:
        """The open chat's person, "" when Instagram gave no name."""
        row = self.open_thread
        who = row.title or row.handle  # as the list names them
        return "" if who == UNKNOWN_PERSON else who

    def _send_refused(
        self,
        sent_key: str,
        forgotten: str,
        message: str,
        tone: str,
        lost: str,
        hidden: str = "",
    ) -> rx.event.EventSpec | None:
        """A banner on the chat it was written in; with that chat off screen, `lost` as
        the toast to yield, so the failure is not silent nor shown on the wrong chat. A
        chat that is only hidden gets both: the banner waits there for the return.
        `forgotten` replaces it when this tab no longer has the chat (logout, another
        business): no name, no claim about what is kept. `hidden`: the warning that waits
        in a hidden chat instead of `message`, when it may have gone."""
        self.sending = False
        if not self._knows(sent_key):
            return rx.toast.error(forgotten, duration=_TOAST_MS * 2)
        if self.draft_chat != sent_key:
            return rx.toast.error(lost, duration=_TOAST_MS * 2)
        if self._away and hidden:
            message, tone = hidden, "warn"
        self._set_banner(message, tone)
        return rx.toast.error(lost, duration=_TOAST_MS * 2) if self._away else None

    async def _refuse(
        self,
        sent_key: str,
        forgotten: str,
        message: str,
        tone: str,
        lost: str,
        hidden: str = "",
    ) -> rx.event.EventSpec | None:
        async with self:
            return self._send_refused(sent_key, forgotten, message, tone, lost, hidden)

    def _take_toast(self) -> rx.event.EventSpec | None:
        message, self._toast_due = self._toast_due, ""
        return rx.toast.warning(message, duration=_TOAST_MS) if message else None

    def _unhide(self) -> None:
        """The hidden chat is back on screen: its unconfirmed warning too, as
        `load_conversation` shows it."""
        if not self._away:
            return
        self._away = False
        busy = self.sending and self._sending_chat == self.draft_chat
        if self.draft_chat in self._unconfirmed and not busy and not self.banner:
            self._set_banner(UNCONFIRMED_NOTICE, "warn")

    def _reset_conversation(self) -> None:
        self._away = False
        self.messages = []
        self.conv_loaded_for = ""
        self.conv_loading_for = ""
        self.conv_error = ""
        self._records = []
        self._unsent = []
        self._media_sources = {}
        self.draft_text = ""
        self._send_key = self._send_content = ""
        self.attachment = EMPTY_ATTACHMENT
        self.attaching = False
        self.suggestion = EMPTY_DRAFT
        self.offer = EMPTY_DRAFT
        self.suggesting = False
        self.recording = False
        self.receiving_voice = False
        self._voice_parts = []
        self._voice_total = 0
        self.banner = ""
        self._typing_sent_at = 0.0
        self.applying_template_id = ""
        self.applied_unresolved = []
        self.applied_blanks = []
        self.templates_menu_open = False
        self.chat_status_busy = ""
        self._clear_interactive()

    def _clear_interactive(self) -> None:
        """What rides with the reply being written: its quick replies and the picked
        template's buttons (a new conversation, a sent reply)."""
        self.quick_replies = []
        self.quick_reply_input = ""
        self.quick_reply_error = ""
        self.quick_replies_open = False
        self.applied_buttons = []

    def _render_conversation(self) -> None:
        self.messages = build_conversation(
            self._records,
            self._unsent,
            now=self._now(),
            zone=_zone(self._zone_name),
            media_sources=self._media_sources,
            account_ok=self.selected_account.status == "active",
        )

    def _set_banner(self, message: str, tone: str) -> None:
        self.banner, self.banner_tone = message, tone

    def _view(self) -> dict[str, str]:
        """m-25017859: the single list's `?filtro=` / `?canal=` on screen, kept on the
        chat addresses this pane writes (so «atrás» and a reload keep the list)."""
        try:
            return list_view(self.router.url.query_parameters)
        except AttributeError:
            return {}

    def _mark_row_read(self, thread_id: str) -> None:
        """The optimistic flip of the row: pending → read, before the refresh confirms.
        m-25017859: reading a chat does not answer it, so a pill the «Por responder» rule
        chose (`header_pill`) stays; only the old read-based «Pendiente» (a read that did
        not compute the rule) becomes «Leída»."""
        pending_label, _tone = attention_pill("pending")
        read_label, read_tone = attention_pill("read")

        def flipped(r: ThreadRowVM) -> ThreadRowVM:
            if r.attention_label != pending_label:
                return dataclasses.replace(r, attention="read", fresh=False)
            return dataclasses.replace(
                r,
                attention="read",
                attention_label=read_label,
                attention_tone=read_tone,
                fresh=False,
            )

        self.rows = [
            flipped(r) if r.thread_id == thread_id and r.attention == "pending" else r
            for r in self.rows
        ]

    # ==================================================================================
    # Entry and accounts
    # ==================================================================================

    @rx.event
    def enter_page(self) -> rx.event.EventSpec | None:
        """The «Mensajes» tab's entry, after `AuthState.require_login`: the accounts, this
        account's read and the chat in the address (`?filtro=` is the single list's,
        m-25017859)."""
        if self.accounts_loading:
            return None
        return ConversationsState.load_accounts

    def follow_address(self, params: Mapping[str, object]) -> None:
        """An entry of `/responder` (a tab change and the menu included, which unmount
        nothing): a chat its address does not ask for leaves the screen in that same
        response, and the one it asks for is back on it."""
        self._entry_params = {key: str(value) for key, value in params.items()}
        self._acted = False
        self._pending_connection = self._pending_open = ""  # a tap still being read
        self._replace_url = False
        asked = thread_param(params, self.selected_connection_id)
        if self.open_thread_id != "" and asked != self.open_thread_id:
            self._away = True
        else:
            self._unhide()

    def leave_screen(self) -> None:
        """The page was left: the open chat is hidden and a tap still being read is
        dropped, so it never opens (or writes its address) over another page."""
        self._away = self.open_thread_id != ""
        self._acted = True
        self._pending_connection = self._pending_open = ""
        self._replace_url = False

    def _asked_account(self, params: Mapping[str, object]) -> str:
        """The account of this business an address names ("" when none)."""
        ids = {a.connection_id for a in self.accounts}
        returned = uuid_param(params, "reconnect")
        asked = returned if returned in ids else uuid_param(params, "cuenta")
        return asked if asked in ids else ""

    @rx.event(background=True)
    async def load_accounts(self) -> AsyncIterator[rx.event.EventSpec]:
        async with self:
            self.accounts_loading = True
            self.load_error = ""
            tenant_id = await self._tenant()
        if tenant_id is None:
            async with self:
                self.accounts_loading = False
                self.accounts_loaded = True
                self.load_error = _NO_SESSION
                self._pending_connection = self._pending_open = ""
                self._replace_url = False
            return
        gw = gateway()
        try:
            zone_name = await asyncio.to_thread(gw.timezone, tenant_id)
            accounts = await asyncio.to_thread(gw.accounts, tenant_id)
            # m-24789472: which interactive messages this deployment sends (no DB read).
            quick_feature, buttons_feature = gw.features()
        except _DB_ERRORS as exc:
            logger.error("conversations accounts failed: %s", type(exc).__name__)
            async with self:
                self.accounts_loading = False
                self.accounts_loaded = True
                self.load_error = _ACCOUNTS_FAILED
                self._pending_connection = self._pending_open = ""
                self._replace_url = False
            return
        async with self:
            self._zone_name = zone_name
            self.quick_replies_feature = quick_feature
            self.buttons_feature = buttons_feature
            self.accounts = accounts
            self.accounts_loading = False
            self.accounts_loaded = True
            ids = {a.connection_id for a in accounts}
            params = self._entry_params
            if params is None:
                params = self.router.url.query_parameters
            # Once the owner has tapped, the account is theirs, not the address's.
            requested = "" if self._acted else self._asked_account(params)
            tapped, self._pending_connection = self._pending_connection, ""
            if tapped in ids:
                requested = tapped
            elif tapped:  # not an account of this business: nothing opens
                self._pending_open, self._replace_url = "", False
            if requested and requested != self.selected_connection_id:
                self._reset_list(requested)
            if self.selected_connection_id not in ids:
                self._reset_list(default_account(accounts))
            selected = self.selected_connection_id
        if selected:
            failed = await self._read_access(silent=False)
            await self._read_list(silent=False)
            async with self:
                gone = self._take_toast()
            if gone:
                yield gone
            if tapped in ids:
                yield ConversationsState.open_pending
            else:
                yield ConversationsState.restore_address
            if failed:
                yield rx.toast.warning(_SYNC_FAILED_TOAST, duration=_TOAST_MS)

    @rx.event
    def select_account(
        self, connection_id: str
    ) -> list[rx.event.EventSpec | rx.event.EventHandler] | None:
        """The header's account selector."""
        if not isinstance(connection_id, str) or connection_id == self.selected_connection_id:
            return None
        if connection_id not in {a.connection_id for a in self.accounts}:
            return None  # arrived over the wire; refuse an id the list does not hold
        self._acted = True
        self._pending_connection = self._pending_open = ""
        self._reset_list(connection_id)
        self._sync_failure_key = ""
        return [
            rx.call_script(
                push_url_script(conversation_href("instagram", connection_id, view=self._view()))
            ),
            ConversationsState.load_list,
        ]

    # ==================================================================================
    # Access + list
    # ==================================================================================

    @rx.event(background=True)
    async def load_list(self) -> AsyncIterator[rx.event.EventSpec]:
        failed = await self._read_access(silent=False)
        await self._read_list(silent=False)
        async with self:
            pending = self._pending_open != ""
            gone = self._take_toast()
        if gone:
            yield gone
        if pending:
            yield ConversationsState.open_pending  # m-25017859: a row of the single list
        if failed:
            yield rx.toast.warning(_SYNC_FAILED_TOAST, duration=_TOAST_MS)

    async def _read_access(self, *, silent: bool) -> bool:
        """Re-read the account's access/sync state. Returns True when a sync failure not
        yet announced is on the row (the caller toasts it, once)."""
        async with self:
            connection_id = self.selected_connection_id
            account = self.selected_account
            tenant_id = await self._tenant()
        connection = _uuid(connection_id)
        if tenant_id is None or connection is None:
            return False
        try:
            state = await asyncio.to_thread(gateway().access, tenant_id, connection)
        except _DB_ERRORS as exc:
            logger.error("conversations access failed: %s", type(exc).__name__)
            return False
        async with self:
            if self.selected_connection_id != connection_id:
                return False
            self.access = build_access_vm(
                state, account=account, now=self._now(), zone=_zone(self._zone_name)
            )
            key = self.access.failure_key
            if key and key != self._sync_failure_key:
                self._sync_failure_key = key
                return True
            return False

    async def _read_list(self, *, silent: bool) -> list[ThreadRowVM]:
        """Re-read this account's threads. Returns the rows that became pending since
        the previous read (what a refresh announces); [] when nothing new or on error."""
        async with self:
            connection_id = self.selected_connection_id
            account_label = self.selected_account.label
            if not connection_id:
                return []
            if not silent:
                self.list_loading_for = connection_id
                self.list_error = ""
            tenant_id = await self._tenant()
        if tenant_id is None:
            async with self:
                self.list_loading_for = ""
                self.list_error = _NO_SESSION
            return []
        connection = _uuid(connection_id)
        if connection is None:
            return []
        try:
            listing = await asyncio.to_thread(gateway().threads, tenant_id, connection)
        except _DB_ERRORS as exc:
            logger.error("conversations list failed: %s", type(exc).__name__)
            async with self:
                if self.selected_connection_id == connection_id:
                    self.list_loading_for = ""
                    if not silent or not self.list_loaded_for:
                        self.list_error = _LIST_FAILED
            return []
        async with self:
            if self.selected_connection_id != connection_id:
                return []  # the person switched accounts meanwhile
            zone, now = _zone(self._zone_name), self._now()
            kept = self.rows
            previous = self.rows if silent else []
            rows = [
                build_thread_row(
                    item.view, item.extra, now=now, zone=zone, account_label=account_label
                )
                for item in listing
            ]
            pinned = self._pinned_thread
            if (
                pinned
                and pinned == self.open_thread_id
                and pinned not in {r.thread_id for r in rows}
            ):
                # m-25017859: a chat opened by id (older than this account's newest
                # `THREADS_LIMIT`) stays on screen while it is open.
                rows += [r for r in kept if r.thread_id == pinned]
            fresh_ids = set(newly_pending(previous, rows))
            if fresh_ids:
                rows = [
                    dataclasses.replace(r, fresh=True) if r.thread_id in fresh_ids else r
                    for r in rows
                ]
            self.rows = rows
            self.list_loaded_for = connection_id
            self.list_loading_for = ""
            self.list_error = ""
            if self.open_thread_id and self.open_thread_id not in {r.thread_id for r in self.rows}:
                # m-25018661: only a read of the SAME account can lose the open chat — a
                # refresh, or a page re-load (the Reflex state, draft included, survives
                # it); an account switch resets it first and filters never drop rows. Say
                # so when something unsent would vanish with it; an empty box stays quiet.
                message = ""
                if self.draft_text.strip():
                    message = _THREAD_GONE_TEXT_KEPT
                elif self.attachment.object_key:
                    message = _THREAD_GONE_FILE_LOST
                # The text stays saved: the chat may come back (m-25419953).
                self._change_chat(connection_id, "")
                if message:
                    self._set_banner(message, "warn")
                    self._toast_due = message  # a phone hides the pane with no chat
            return [r for r in rows if r.thread_id in fresh_ids]

    # ==================================================================================
    # Conversation
    # ==================================================================================

    @rx.event
    def restore_address(
        self,
    ) -> rx.event.EventSpec | rx.event.EventHandler | None:
        """Deep-link reads are scoped by the selected tenant-owned account/provider. An
        address of another account (a WhatsApp chat's, m-25029798) opens nothing here.
        A chat closed by the address («atrás») gives the list back its scroll. It runs
        after the entry's reads: see `_entry_params` (m-25408095)."""
        if self._acted:
            return None
        params = self._entry_params
        if params is None:
            params = self.router.url.query_parameters
        account = self._asked_account(params)
        if account and account != self.selected_connection_id:
            return ConversationsState.load_accounts  # «atrás» during the reads
        thread = thread_param(params, self.selected_connection_id)
        if thread == self.open_thread_id:
            self._unhide()
            return None
        was_open = self.open_thread_id != ""
        self._change_chat(self.selected_connection_id, thread)
        if thread:
            return ConversationsState.load_conversation
        return _inbox_list_restore_scroll() if was_open else None

    @rx.event
    def open_conversation(
        self, thread_id: str
    ) -> list[rx.event.EventSpec | rx.event.EventHandler] | None:
        return self._open(thread_id)

    @rx.event
    def open_from_inbox(
        self, connection_id: str, thread_id: str, replace: bool = False
    ) -> list[rx.event.EventSpec | rx.event.EventHandler] | None:
        """m-25017859: a row of the single list of «Por responder». The chat may belong
        to another of the business's Instagram accounts, or be newer than this account's
        last read: switch / re-read first, then open it (`_pending_open`). Only an
        account of this tenant (`accounts`) and a thread its own list holds are opened.
        `replace` (m-25029798): a WhatsApp chat was open — its address is replaced."""
        if not isinstance(connection_id, str) or not isinstance(thread_id, str):
            return None
        if connection_id not in {a.connection_id for a in self.accounts}:
            if not self.accounts_loaded:  # first visit: `load_accounts` finishes the tap
                self._acted, self._replace_url = True, replace is True
                self._pending_connection, self._pending_open = connection_id, thread_id
            else:  # an earlier tap must not open after this one
                self._pending_connection = self._pending_open = ""
                self._replace_url = False
            return None
        self._pending_connection = ""
        self._acted = True
        self._replace_url = replace is True
        if connection_id != self.selected_connection_id:
            self._reset_list(connection_id)
            self._sync_failure_key = ""
            self._pending_open = thread_id
            return [ConversationsState.load_list]
        if thread_id in {r.thread_id for r in self.rows}:
            return self._open(thread_id)
        # Not among this account's newest chats: read that one chat by id.
        self._pending_open = thread_id
        return [ConversationsState.open_by_id]

    @rx.event
    def open_pending(
        self,
    ) -> list[rx.event.EventSpec | rx.event.EventHandler] | rx.event.EventHandler | None:
        """After this account's list loaded: open the asked chat, or read it by id."""
        thread_id = self._pending_open
        if not thread_id:
            return None
        if thread_id in {r.thread_id for r in self.rows}:
            self._pending_open = ""
            return self._open(thread_id)
        return ConversationsState.open_by_id

    @rx.event(background=True)
    async def open_by_id(self) -> AsyncIterator[rx.event.EventSpec | rx.event.EventHandler]:
        """m-25017859: one chat of the selected account by id (`get_dm_thread`), put on
        the account's rows and opened. Gone (another account, all unsent, deleted):
        «ya no está disponible» and the single list re-reads."""
        async with self:
            thread_id = self._pending_open
            connection_id = self.selected_connection_id
            account_label = self.selected_account.label
            tenant_id = await self._tenant()
        thread, connection = _uuid(thread_id), _uuid(connection_id)
        if not thread_id or tenant_id is None or thread is None or connection is None:
            async with self:
                self._pending_open = ""
            return
        try:
            item = await asyncio.to_thread(gateway().thread_listing, tenant_id, connection, thread)
        except ThreadNotFound:
            async with self:
                key = chat_key(connection_id, thread_id)
                message = CHAT_GONE_UNSENT if key in self._drafts else _THREAD_GONE
                self._forget_chat(key)
                ours = self._pending_open == thread_id
                if ours:
                    self._pending_open = ""
                    # Over another open chat the banner would read as about that one:
                    # then the toast alone says it.
                    if not self.open_thread_id:
                        self._set_banner(message, "warn")
            if not ours:  # another chat (of either channel) was asked for meanwhile
                if message == CHAT_GONE_UNSENT:  # never dropped in silence
                    yield rx.toast.warning(CHAT_GONE_ELSEWHERE, duration=_TOAST_MS)
                return
            yield rx.toast.warning(message, duration=_TOAST_MS)
            yield _inbox_list_refresh()
            return
        except _DB_ERRORS as exc:
            logger.error("conversations open by id failed: %s", type(exc).__name__)
            async with self:
                ours = self._pending_open == thread_id
                if ours:
                    self._pending_open = ""
            if not ours:
                return  # another chat (of either channel) was asked for meanwhile
            yield rx.toast.error(_CONV_FAILED, duration=_TOAST_MS)
            return
        async with self:
            if self._pending_open != thread_id or self.selected_connection_id != connection_id:
                return  # another row or account was asked for meanwhile
            self._pending_open = ""
            row = build_thread_row(
                item.view,
                item.extra,
                now=self._now(),
                zone=_zone(self._zone_name),
                account_label=account_label,
            )
            self.rows = [*[r for r in self.rows if r.thread_id != thread_id], row]
            self._pinned_thread = thread_id
            events = self._open(thread_id) or []
        for event in events:
            yield event

    def _open(self, thread_id: str) -> list[rx.event.EventSpec | rx.event.EventHandler] | None:
        if not isinstance(thread_id, str):
            return None
        # The last tap wins: an older one still being read by id opens nothing.
        self._pending_connection = self._pending_open = ""
        same = thread_id == self.open_thread_id
        if same and not self._away:
            self._replace_url = False
            return None
        if thread_id not in {r.thread_id for r in self.rows}:
            return None  # arrived over the wire; refuse an id the list does not hold
        replace = self.has_open_thread or self._replace_url
        writer = replace_url_script if replace else push_url_script
        self._replace_url = False
        self._acted = True
        if same:
            self._away = False  # the hidden chat, tapped: its reply stays
        else:
            self._change_chat(self.selected_connection_id, thread_id)
        return [
            rx.call_script(
                writer(
                    conversation_href(
                        "instagram", self.selected_connection_id, thread_id, view=self._view()
                    )
                )
            ),
            ConversationsState.load_conversation,
        ]

    @rx.event
    def close_conversation(self) -> list[rx.event.EventSpec | rx.event.EventHandler]:
        """«‹ Por responder»: leave the conversation pane, back to the single list as it
        was — its address (the history step when it is the one before) and its scroll
        (m-25029798). A recording in progress is dropped."""
        was_recording = self.recording
        self._acted = True
        self._pending_connection = self._pending_open = ""
        self._change_chat(self.selected_connection_id, "")
        events: list[rx.event.EventSpec | rx.event.EventHandler] = [
            rx.call_script(
                inbox_back_script(
                    conversation_href("instagram", self.selected_connection_id, view=self._view())
                )
            ),
            _inbox_list_restore_scroll(),
        ]
        if was_recording:
            events.append(rx.call_script(_JS_VOICE_CANCEL))
        return events

    @rx.event
    def leave_for_other_chat(self) -> list[rx.event.EventSpec] | None:
        """m-25029798: a WhatsApp row was tapped while this pane held a chat — it gives
        way without writing an address (the WhatsApp chat's replaces it). An Instagram
        chat still being fetched (`_pending_open`: its account's list or the chat by id)
        is dropped too, so it never opens behind the WhatsApp one."""
        self._acted = True
        self._replace_url = False
        self._pending_connection = self._pending_open = ""
        if not self.open_thread_id:
            return None
        was_recording = self.recording
        self._change_chat(self.selected_connection_id, "")
        return [rx.call_script(_JS_VOICE_CANCEL)] if was_recording else None

    @rx.event
    def back_to_list(self) -> list[rx.event.EventSpec]:
        return self.close_conversation()

    @rx.event(background=True)
    async def load_conversation(self) -> AsyncIterator[rx.event.EventSpec]:
        await self._read_conversation(silent=False, mark_read=True)
        async with self:
            gone = self._take_toast()
            restored = False
            if self.conv_ready:  # m-25419953: once the chat is on screen
                busy = self.sending and self._sending_chat == self.draft_chat
                if self.draft_chat in self._unconfirmed and not busy:
                    self._set_banner(UNCONFIRMED_NOTICE, "warn")
                restored = self._restored == self.draft_chat
                self._restored = ""
        if gone:
            yield gone
        if restored:
            yield rx.call_script(show_restored_script(IG_REPLY_FIELD_ID))
        yield PendingState.refresh_now  # m-24842963: opening marks it read, the count drops

    async def _read_conversation(self, *, silent: bool, mark_read: bool = False) -> None:
        async with self:
            thread_id = self.open_thread_id
            connection_id = self.selected_connection_id
            if not thread_id or (not silent and self.conv_loading_for == thread_id):
                return
            if not silent:
                self.conv_loading_for = thread_id
                self.conv_error = ""
            tenant_id = await self._tenant()
        thread, connection = _uuid(thread_id), _uuid(connection_id)
        if tenant_id is None or thread is None or connection is None:
            async with self:
                self.conv_loading_for = ""
                self.conv_error = _NO_SESSION if tenant_id is None else _CONV_FAILED
            return
        gw = gateway()
        try:
            conv = await asyncio.to_thread(gw.conversation, tenant_id, connection, thread)
            if mark_read and conv.view.thread.last_inbound_at is not None:
                await asyncio.to_thread(gw.mark_read, tenant_id, connection, thread)
        except ThreadNotFound:
            async with self:
                if (
                    self.open_thread_id == thread_id
                    and self.selected_connection_id == connection_id
                    and await self._tenant() == tenant_id
                ):
                    key = chat_key(connection_id, thread_id)
                    unsent = bool(self.draft_text.strip()) or key in self._drafts
                    self._change_chat(connection_id, "")
                    self._forget_chat(key)
                    self._set_banner(CHAT_GONE_UNSENT if unsent else _THREAD_GONE, "warn")
                    if unsent:
                        self._toast_due = CHAT_GONE_UNSENT
            return
        except _DB_ERRORS as exc:
            logger.error("conversations conversation failed: %s", type(exc).__name__)
            async with self:
                if (
                    self.open_thread_id == thread_id
                    and self.selected_connection_id == connection_id
                    and await self._tenant() == tenant_id
                ):
                    self.conv_loading_for = ""
                    if not silent or not self.conv_loaded_for:
                        self.conv_error = _CONV_FAILED
            return
        async with self:
            if (
                self.open_thread_id != thread_id
                or self.selected_connection_id != connection_id
                or await self._tenant() != tenant_id
            ):
                return  # a different session, account or conversation is now open
            self._records = list(conv.messages)
            self._unsent = conv.unsent
            self._media_sources = dict(conv.media_sources)
            self._render_conversation()
            self.conv_loaded_for = thread_id
            self.conv_loading_for = ""
            self.conv_error = ""
            if mark_read:
                self._mark_row_read(thread_id)
                # A suggestion left pending on a previous visit comes back to the panel.
                if conv.pending_draft is not None:
                    self.offer = build_draft_vm(conv.pending_draft)
        if mark_read and conv.view.thread.last_inbound_at is not None:
            # The counterpart sees «Visto» on Instagram. Best-effort, after the screen.
            await gw.signal(tenant_id, connection, thread, ACTION_MARK_SEEN)

    # ==================================================================================
    # Header: «Cerrar» / «Reabrir» (m-25026457, WhatsApp's pattern)
    # ==================================================================================

    @rx.event(background=True)
    async def change_chat_status(
        self, action: str, thread_id: str, seen_inbound: str = ""
    ) -> AsyncIterator[rx.event.EventSpec]:
        """«Cerrar» (`"close"`) or «Reabrir» (`"reopen"`) the chat the header showed.
        As in WhatsApp: no confirmation and no toast — the chat stays on screen with the
        other button, its row moves between «Cerradas» and the other chips, and the list
        re-reads. `thread_id` and `seen_inbound` (the row's `last_inbound_iso`) are what
        the SCREEN showed at the tap: if the person wrote since, the close is refused,
        the fresh state goes on screen and the owner is told to read it first."""
        if action not in CHAT_STATUS_ACTIONS or not isinstance(thread_id, str):
            return
        try:
            seen = seen_inbound_at(seen_inbound if isinstance(seen_inbound, str) else "")
        except ValueError:
            # Not a value the row ever held: close nothing, but never a dead button.
            async with self:
                self._set_banner(_ACTION_FAILED, "error")
            return
        async with self:
            if self.chat_status_busy or not thread_id or thread_id != self.open_thread_id:
                return  # a second tap while busy, or a header of a chat no longer open
            self.chat_status_busy = action
            self.banner = ""
            connection_id = self.selected_connection_id
            account_label = self.selected_account.label
            tenant_id = await self._tenant()
            login = await self._login()
        try:
            async for event in self._change_chat_status(
                action, thread_id, connection_id, tenant_id, seen, account_label, login
            ):
                yield event
        finally:
            async with self:
                self.chat_status_busy = ""

    async def _change_chat_status(
        self,
        action: str,
        thread_id: str,
        connection_id: str,
        tenant_id: UUID | None,
        seen: datetime | None,
        account_label: str,
        login: UUID | None = None,
    ) -> AsyncIterator[rx.event.EventSpec]:
        thread, connection = _uuid(thread_id), _uuid(connection_id)
        if tenant_id is None or thread is None or connection is None:
            async with self:
                self._set_banner(_NO_SESSION, "error")
            return
        gw = gateway()
        try:
            with acting_login(login):
                if action == "close":
                    await asyncio.to_thread(gw.close, tenant_id, connection, thread, seen)
                else:
                    await asyncio.to_thread(gw.reopen, tenant_id, connection, thread)
        except NotAMember as gone:
            async with self:
                self._set_banner(gone.message, "error")
            return
        except ThreadChangedSinceSeen as changed:
            extra = None
            try:
                # The new message's preview too, so the refresh that follows finds
                # nothing new and the owner gets ONE notice for it, not two.
                extra = (await asyncio.to_thread(gw.listing, tenant_id, changed.view)).extra
            except _DB_ERRORS as exc:
                logger.error("conversations close preview failed: %s", type(exc).__name__)
            async with self:
                self._show_changed_thread(thread_id, changed.view, extra, account_label)
            yield PendingState.refresh_now
            yield ConversationsState.refresh
            return
        except (ThreadNotFound, DispatchThreadNotFound):
            async with self:
                self._set_banner(_THREAD_GONE, "warn")
            yield ConversationsState.refresh
            return
        except (NotAnInboxChannel, ActionNotSupported) as exc:
            logger.error("conversations %s refused: %s", action, type(exc).__name__)
            async with self:
                self._set_banner(_ACTION_FAILED, "error")
            return
        except Exception as exc:  # noqa: BLE001 — C1: the `finally` above clears the button
            logger.error("conversations %s failed: %s", action, type(exc).__name__)
            async with self:
                self._set_banner(_ACTION_FAILED, "error")
            return
        async with self:
            closed = action == "close"
            self.rows = [
                dataclasses.replace(r, is_closed=closed, fresh=False)
                if r.thread_id == thread_id
                else r
                for r in self.rows
            ]
        yield PendingState.refresh_now  # the menu's «por responder» count follows
        yield ConversationsState.refresh
        yield _inbox_list_refresh()  # m-25017859: the single list and its chips too

    def _show_changed_thread(
        self, thread_id: str, view: ThreadView, extra: ThreadExtra | None, account_label: str
    ) -> None:
        """«Cerrar» refused: the person wrote after the screen was drawn. The row takes
        the backend's fresh view and preview (open, pending, new `last_inbound_iso` — so
        a second «Cerrar» now passes); the messages follow with the refresh. Without
        `extra` (its read failed) the old preview stays until the refresh."""
        current = build_thread_row(
            view, extra, now=self._now(), zone=_zone(self._zone_name), account_label=account_label
        )
        keep_preview = extra is None
        title = ""
        rows = []
        for r in self.rows:
            if r.thread_id == thread_id:
                title = r.title
                r = dataclasses.replace(
                    current,
                    title=r.title,
                    handle=r.handle,
                    preview=r.preview if keep_preview else current.preview,
                    preview_icon=r.preview_icon if keep_preview else current.preview_icon,
                    avatar_url=r.avatar_url or current.avatar_url,
                )
            rows.append(r)
        self.rows = rows
        self._set_banner(changed_since_seen_notice(title), "warn")

    # ==================================================================================
    # Refresh (15 s heartbeat + after every action)
    # ==================================================================================

    @rx.event(background=True)
    async def refresh(self) -> AsyncIterator[rx.event.EventSpec]:
        async with self:
            if not self.list_loaded_for or self.list_loading_for:
                return
            if self._refreshing:
                # One already in flight may have read before an action committed: run
                # again right after it, so the read made after the action wins.
                self._refresh_again = True
                return
            self._refreshing = True
            self._refresh_again = False
        failed, fresh, gone = False, [], None
        try:
            while True:
                failed = await self._read_access(silent=True) or failed
                announced = {r.thread_id for r in fresh}
                fresh += [
                    r for r in await self._read_list(silent=True) if r.thread_id not in announced
                ]
                await self._read_conversation(silent=True)
                async with self:
                    gone = self._take_toast() or gone
                    # Check and release under ONE lock: a request arriving after this
                    # sees `_refreshing` False and starts its own run — none is lost.
                    if not self._refresh_again:
                        self._refreshing = False
                        break
                    self._refresh_again = False
        finally:
            async with self:
                self._refreshing = False
        if gone:
            yield gone
        if failed:
            yield rx.toast.warning(_SYNC_FAILED_TOAST, duration=_TOAST_MS)
        for row in fresh[:3]:
            yield rx.toast.info(f"Nuevo mensaje de {row.title}", duration=_TOAST_MS)

    # ==================================================================================
    # Composer: text
    # ==================================================================================

    @rx.event
    def set_draft_text(self, value: str, chat: str = "") -> rx.event.EventSpec | None:
        """`chat`: the one the text was typed in (`draft_chat`). The box debounces, so
        this can arrive after another chat is on screen (m-25419953): the text is then
        filed under its own chat, and nothing is signalled to the one on screen."""
        text = value if isinstance(value, str) else ""
        if chat and chat != self.draft_chat:
            self._drafts = with_late_text(
                self._drafts, self._opened_chats, self._sent_texts, chat, text
            )
            return None
        self.draft_text = text
        if not text.strip():
            self._drop_warning()
        if not self.draft_text.strip() or not self.can_compose:
            return None
        if time.monotonic() - self._typing_sent_at < _TYPING_EVERY_S:
            return None
        self._typing_sent_at = time.monotonic()
        return ConversationsState.signal_typing

    @rx.event(background=True)
    async def signal_typing(self) -> None:
        async with self:
            thread_id, connection_id = self.open_thread_id, self.selected_connection_id
            tenant_id = await self._tenant()
        thread, connection = _uuid(thread_id), _uuid(connection_id)
        if tenant_id is None or thread is None or connection is None:
            return
        await gateway().signal(tenant_id, connection, thread, ACTION_TYPING_ON)

    @rx.event
    def dismiss_banner(self) -> None:
        self.banner = ""

    @rx.event(background=True)
    async def hide_message(self, message_id: str) -> AsyncIterator[rx.event.EventSpec]:
        """«Eliminar para mí»: the bubble leaves this inbox, nothing reaches Instagram
        (its API cannot unsend or edit). Only a real message; a queued row is not one."""
        if not isinstance(message_id, str) or message_id.startswith("outbox-"):
            return
        async with self:
            thread_id, connection_id = self.open_thread_id, self.selected_connection_id
            known = {m.message_id for m in self.messages}
            tenant_id = await self._tenant()
        thread, connection, message = _uuid(thread_id), _uuid(connection_id), _uuid(message_id)
        if tenant_id is None or thread is None or connection is None or message is None:
            return
        if message_id not in known:
            return  # arrived over the wire; refuse an id the screen does not hold
        try:
            hidden = await asyncio.to_thread(
                gateway().hide_message, tenant_id, connection, thread, message
            )
        except (ThreadNotFound, *_DB_ERRORS) as exc:
            logger.error("conversations hide failed: %s", type(exc).__name__)
            yield rx.toast.error(_ACTION_FAILED, duration=_TOAST_MS)
            return
        if hidden:
            async with self:
                self._records = [r for r in self._records if str(r.id) != message_id]
                self._render_conversation()
            yield rx.toast.info(_HIDDEN, duration=_TOAST_MS)

    @rx.event
    def clear_attachment(self) -> None:
        self.attachment = EMPTY_ATTACHMENT

    # ==================================================================================
    # Composer: attachments (files)
    # ==================================================================================

    @rx.event
    async def handle_attachment(self, files: list[rx.UploadFile]) -> rx.event.EventSpec | None:
        """A dropped photo, audio, video or PDF: read, classify, stage in R2, show as a
        chip. One at a time — the first file wins."""
        if not files or not self.open_thread_id or not self.can_compose or self.attaching:
            return None
        upload = files[0]
        try:
            data = await upload.read()
        except Exception:  # noqa: BLE001 — the browser's stream, not ours
            self._set_banner(_ATTACH_UNREADABLE, "warn")
            return None
        content_type = (upload.content_type or "").strip()
        name = (upload.name or "archivo").split("/")[-1].split("\\")[-1]
        return await self._stage(data, content_type, name)

    async def _stage(self, data: bytes, content_type: str, name: str) -> rx.event.EventSpec | None:
        media_type, error = classify_attachment(content_type, len(data))
        if error:
            self._set_banner(error, "warn")
            return None
        auth = await self.get_state(AuthState)
        tenant_id = tenant_uuid(auth.session_tenant_id)
        connection = _uuid(self.selected_connection_id)
        if tenant_id is None or connection is None:
            self._set_banner(_NO_SESSION, "error")
            return None
        self.attaching = True
        self.banner = ""
        try:
            staged = await asyncio.to_thread(
                gateway().stage_attachment,
                tenant_id,
                connection,
                name=name,
                content_type=content_type,
                media_type=media_type,
                data=data,
            )
        except Exception as exc:  # noqa: BLE001 — R2 / gate errors are worded, never shown raw
            logger.error("conversations attachment failed: %s", type(exc).__name__)
            self.attaching = False
            self._set_banner(_ATTACH_FAILED, "error")
            return None
        self.attaching = False
        self.attachment = staged
        return None

    # ==================================================================================
    # Composer: voice note (assets/qualify-voice.js)
    # ==================================================================================

    @rx.event
    def start_recording(self) -> rx.event.EventSpec | None:
        if not self.can_compose or self.busy or self.recording or self.has_attachment:
            return None
        self.banner = ""
        return rx.call_script(_JS_VOICE_START, callback=ConversationsState.recording_started)

    @rx.event
    def recording_started(self, ok: bool) -> None:
        if ok is True:
            self.recording = True
            return
        self.recording = False
        self._set_banner(_MIC_DENIED, "warn")

    @rx.event
    def cancel_recording(self) -> rx.event.EventSpec:
        self.recording = False
        self.receiving_voice = False
        self._voice_parts = []
        self._voice_total = 0
        return rx.call_script(_JS_VOICE_CANCEL)

    @rx.event
    def stop_recording(self) -> rx.event.EventSpec | None:
        if not self.recording:
            return None
        self.recording = False
        self.receiving_voice = True
        return rx.call_script(_JS_VOICE_STOP, callback=ConversationsState.voice_stopped)

    @rx.event
    def voice_stopped(self, meta: str) -> rx.event.EventSpec | None:
        """The recorder says how many base64 parts there are; fetch them one by one."""
        try:
            info = json.loads(meta) if isinstance(meta, str) else {}
            total = int(info.get("parts", 0))
            seconds = int(info.get("seconds", 0))
        except (ValueError, TypeError, AttributeError):
            total, seconds = 0, 0
        if total <= 0:
            self.receiving_voice = False
            self._set_banner(_VOICE_EMPTY, "warn")
            return rx.call_script(_JS_VOICE_CLEAR)
        self._voice_parts = []
        self._voice_total = total
        self._voice_seconds = seconds
        return rx.call_script(_js_voice_part(0), callback=ConversationsState.voice_part)

    @rx.event
    async def voice_part(self, payload: str) -> rx.event.EventSpec | None:
        """One base64 part. The last one assembles the WAV and stages it like a file."""
        try:
            part = json.loads(payload) if isinstance(payload, str) else {}
            index = int(part.get("index", -1))
            data = str(part.get("data", ""))
        except (ValueError, TypeError, AttributeError):
            index, data = -1, ""
        if index != len(self._voice_parts) or not data:
            self.receiving_voice = False
            self._voice_parts = []
            self._set_banner(_VOICE_BROKEN, "warn")
            return rx.call_script(_JS_VOICE_CLEAR)
        self._voice_parts = [*self._voice_parts, data]
        if len(self._voice_parts) < self._voice_total:
            return rx.call_script(
                _js_voice_part(len(self._voice_parts)), callback=ConversationsState.voice_part
            )
        try:
            raw = b"".join(base64.b64decode(p) for p in self._voice_parts)
        except (binascii.Error, ValueError):
            self.receiving_voice = False
            self._voice_parts = []
            self._set_banner(_VOICE_BROKEN, "warn")
            return rx.call_script(_JS_VOICE_CLEAR)
        self._voice_parts = []
        self.receiving_voice = False
        name = voice_note_name(self._voice_seconds, self._now(), _zone(self._zone_name))
        await self._stage(raw, VOICE_CONTENT_TYPE, name)
        if self.attachment.object_key and self.attachment.media_type != MEDIA_AUDIO:
            self.attachment = EMPTY_ATTACHMENT
        return rx.call_script(_JS_VOICE_CLEAR)

    # ==================================================================================
    # Composer: assisted reply (E4)
    # ==================================================================================

    @rx.event(background=True)
    async def suggest_reply(self) -> AsyncIterator[rx.event.EventSpec]:
        async with self:
            if not self.can_suggest or not self.open_thread_id:
                return
            self.suggesting = True
            self.banner = ""
            thread_id, connection_id = self.open_thread_id, self.selected_connection_id
            tenant_id = await self._tenant()
        thread, connection = _uuid(thread_id), _uuid(connection_id)
        if tenant_id is None or thread is None or connection is None:
            async with self:
                self.suggesting = False
                self._set_banner(_NO_SESSION, "error")
            return
        gw = gateway()
        try:
            draft = await asyncio.to_thread(gw.suggest, tenant_id, connection, thread)
        except SuggestionRefused as refusal:
            async with self:
                self.suggesting = False
            yield rx.toast.info(suggestion_refusal_label(refusal.reason), duration=_TOAST_MS)
            return
        except ThreadNotFound:
            async with self:
                self.suggesting = False
                self._set_banner(_THREAD_GONE, "warn")
            return
        except MissingAPIKey:
            async with self:
                self.suggesting = False
            yield rx.toast.warning(_SUGGEST_UNAVAILABLE, duration=_TOAST_MS)
            return
        except (ClaudeToolError, OSError, *_DB_ERRORS) as exc:
            logger.error("conversations suggest failed: %s", type(exc).__name__)
            async with self:
                self.suggesting = False
            yield rx.toast.error(_SUGGEST_FAILED, duration=_TOAST_MS)
            return
        except Exception as exc:  # noqa: BLE001 — the vendor SDK's own errors (billing, 5xx…)
            # Worded, never a stuck spinner: an `anthropic.APIStatusError` is not a
            # `ClaudeToolError`, and the person must be able to try again.
            logger.error("conversations suggest failed: %s: %s", type(exc).__name__, exc)
            async with self:
                self.suggesting = False
            yield rx.toast.error(_suggest_failure_words(exc), duration=_TOAST_MS * 2)
            return
        async with self:
            self.suggesting = False
            if self.open_thread_id != thread_id:
                return
            self.offer = build_draft_vm(draft)
        yield rx.toast.success(_SUGGEST_READY, duration=_TOAST_MS)

    @rx.event
    def use_suggestion(self) -> rx.event.EventSpec | None:
        """«Usar esta respuesta» (m-25249767): the offer goes into the box, replacing what
        was there — what «Sugerir respuesta» did before the panel. Never sends."""
        if not self.offer.draft_id or not self.can_compose or self.busy:
            return None
        self.suggestion = self.offer
        self.draft_text = self.offer.text
        self.applied_unresolved = []
        self.applied_blanks = []
        self.applied_buttons = []  # the template's buttons left with its text
        return rx.call_script(_SHOW_SEND_ON_PHONE)

    @rx.event(background=True)
    async def discard_suggestion(self) -> None:
        async with self:
            draft_id = _uuid(self.suggestion.draft_id)
            if self.offer.draft_id == self.suggestion.draft_id:
                self.offer = EMPTY_DRAFT
            self.suggestion = EMPTY_DRAFT
            self.draft_text = ""
            self._drop_warning()
            tenant_id = await self._tenant()
        if draft_id is None or tenant_id is None:
            return
        await self._discard_draft(tenant_id, draft_id)

    async def _discard_draft(self, tenant_id: UUID, draft_id: UUID) -> None:
        """Record `discarded` on a suggestion the person set aside. Best-effort."""
        user = await self._acting_user(tenant_id)
        if user is None:
            return
        try:
            await asyncio.to_thread(
                gateway().decide_draft,
                tenant_id,
                draft_id,
                status=DraftStatus.DISCARDED,
                final_text=None,
                user_id=user,
            )
        except (InvalidDraftTransition, UnknownDraft, *_DB_ERRORS) as exc:
            logger.info("conversations discard draft skipped: %s", type(exc).__name__)

    async def _decide_sent_draft(
        self, tenant_id: UUID, user: UUID, suggestion: DraftVM, text: str
    ) -> UUID | None:
        """Record the person's verdict on the suggestion they are sending: `accepted`
        when the text is the model's, `edited` otherwise. Returns the draft id to carry
        into the approval, or None when the draft is gone (the send still goes)."""
        draft_id = _uuid(suggestion.draft_id)
        if draft_id is None:
            return None
        edited = text.strip() != suggestion.text.strip()
        try:
            await asyncio.to_thread(
                gateway().decide_draft,
                tenant_id,
                draft_id,
                status=DraftStatus.EDITED if edited else DraftStatus.ACCEPTED,
                final_text=text if edited else None,
                user_id=user,
            )
        except (InvalidDraftTransition, UnknownDraft) as exc:
            logger.info("conversations draft decision skipped: %s", type(exc).__name__)
            return None
        return draft_id

    # ==================================================================================
    # Composer: send
    # ==================================================================================

    async def _window_closed_cause(
        self, tenant_id: UUID | None, connection: UUID | None, thread: UUID | None
    ) -> str:
        """Why a send was refused for a closed window, from a FRESH read of the thread —
        the open row may be stale (m-25018661: the person just unsent their only message,
        so no inbound is left and «pasaron 24 h» would be false). Cause-neutral when the
        re-read fails."""
        if tenant_id is None or connection is None or thread is None:
            return WINDOW_CLOSED_NEUTRAL
        try:
            conv = await asyncio.to_thread(gateway().conversation, tenant_id, connection, thread)
        except (ThreadNotFound, DispatchThreadNotFound, *_DB_ERRORS) as exc:
            logger.info("conversations window re-read failed: %s", type(exc).__name__)
            return WINDOW_CLOSED_NEUTRAL
        if conv.view.thread.last_inbound_at is None:
            return NO_INBOUND_NOTICE
        return WINDOW_CLOSED_NOTICE

    async def _acting_user(self, tenant_id: UUID) -> UUID | None:
        """The logged-in person's `users.id`, resolved once per session."""
        async with self:
            cached = self._user_id
            auth = await self.get_state(AuthState)
            email = auth.user_email
        if cached:
            return _uuid(cached)
        user_id = await asyncio.to_thread(gateway().acting_user, tenant_id, email)
        if user_id is not None:
            async with self:
                self._user_id = str(user_id)
        return user_id

    @rx.event(background=True)
    async def send_heart(self, chat: str = "") -> AsyncIterator[rx.event.EventSpec]:
        """The ❤️ — one tap, queued like any reply, with this person's approval. It goes
        out as the emoji text (`HEART_TEXT`): the API's `like_heart` sticker shows as a
        white heart in the person's Instagram, the emoji as the big red one. `chat`: the
        one the button was drawn for (`draft_chat`); a late tap sends nothing."""
        async with self:
            stale = bool(chat) and chat != self.draft_chat
            # Its heart is going out or just did: «tócalo otra vez» would send two.
            sent = self._hearts.get(chat, -math.inf)
            quiet = stale and (sent == math.inf or 0 <= time.monotonic() - sent < _HEART_QUIET_S)
            if not stale:
                if self.busy or self.recording or not self.open_thread_id or not self.can_compose:
                    return
                self.sending = True
                self.banner = ""
                thread_id, connection_id = self.open_thread_id, self.selected_connection_id
                who = self._contact_name()
                tenant_id = await self._tenant()
                login = await self._login()
                key = self.draft_chat
                self._hearts = {**self._hearts, key: math.inf}
        if stale:
            if not quiet:
                yield rx.toast.warning(HEART_OTHER_CHAT, duration=_TOAST_MS * 2)
            return
        try:
            async for event in self._heart_once(tenant_id, thread_id, connection_id, login, who):
                yield event
        finally:
            # m-25027374 (C1): whatever happened, «Enviar» and ❤ never stay busy.
            async with self:
                self.sending = False
                if self._hearts.get(key) == math.inf:  # not queued
                    self._hearts = {k: v for k, v in self._hearts.items() if k != key}

    async def _heart_once(
        self,
        tenant_id: UUID | None,
        thread_id: str,
        connection_id: str,
        login: UUID | None,
        who: str,
    ) -> AsyncIterator[rx.event.EventSpec]:
        thread, connection = _uuid(thread_id), _uuid(connection_id)
        sent_key = chat_key(connection_id, thread_id)
        lost = partial(switched_chat_toast, who, typed=False, subject="tu corazón")
        forgotten = _heart_in_doubt("")
        refuse = partial(self._refuse, sent_key, forgotten)
        try:
            if tenant_id is None or thread is None or connection is None:
                raise _NoSession
            user = await self._acting_user(tenant_id)
            if user is None:
                toast = await refuse(
                    _NO_USER,
                    "error",
                    lost(reason=_NO_USER_REASON),
                )
                if toast:
                    yield toast
                return
            with acting_login(login):
                await asyncio.to_thread(
                    gateway().reply, tenant_id, connection, thread, user, HEART_TEXT
                )
        except _NoSession:
            toast = await refuse(
                _NO_SESSION,
                "error",
                lost(reason="tu sesión se cerró. Vuelve a iniciar sesión."),
            )
            if toast:
                yield toast
            return
        except NotAMember as gone:
            toast = await refuse(gone.message, "error", lost(reason=_as_reason(gone.message)))
            if toast:
                yield toast
            return
        except (WindowClosed, DispatchWindowClosed):
            notice = await self._window_closed_cause(tenant_id, connection, thread)
            toast = await refuse(notice, "warn", lost(reason=_closed_window_reason(notice)))
            if toast:
                yield toast
            yield ConversationsState.refresh
            return
        except (ThreadNotFound, DispatchThreadNotFound) as exc:
            logger.error("conversations heart failed: %s", type(exc).__name__)
            toast = await refuse(_ACTION_FAILED, "error", lost(reason=_THREAD_GONE_REASON))
            if toast:
                yield toast
            return
        except (UnknownChannel, NotAnInboxChannel) as exc:
            logger.error("conversations heart failed: %s", type(exc).__name__)
            toast = await refuse(_ACTION_FAILED, "error", lost(reason=_as_reason(_NO_SENDER)))
            if toast:
                yield toast
            return
        except (
            ActionNotSupported,
            DraftNotSupported,
            ApprovalRequired,
            ValueError,
        ) as exc:
            logger.error("conversations heart failed: %s", type(exc).__name__)
            toast = await refuse(_ACTION_FAILED, "error", lost())
            if toast:
                yield toast
            return
        except Exception as exc:  # noqa: BLE001 — C1: worded, never a stuck button
            logger.error("conversations heart failed: %s", type(exc).__name__)
            # It may have failed after queuing: never claim it did not go.
            async with self:
                self._hearts = {**self._hearts, sent_key: time.monotonic()}
            toast = await refuse(
                _ACTION_FAILED, "error", _heart_in_doubt(who), hidden=_heart_in_doubt("")
            )
            if toast:
                yield toast
            return
        async with self:
            self.sending = False
            self._hearts = {**self._hearts, sent_key: time.monotonic()}
        yield rx.toast.info(_HEART_QUEUED, duration=_TOAST_MS)
        yield ConversationsState.refresh

    @rx.event
    def press_send(self, chat: str = "") -> rx.event.EventSpec:
        """«Enviar» (m-25420730). Reflex runs a background event outside the tab's queue,
        so sent straight from the button it could read the text before the field's last
        `set_draft_text` landed. This one waits its turn and then starts the send."""
        return ConversationsState.send_reply(chat)

    @rx.event(background=True)
    async def send_reply(self, chat: str = "") -> AsyncIterator[rx.event.EventSpec]:
        """`chat`: the one «Enviar» was drawn for (`draft_chat`). A tap made while
        another chat was on its way sends nothing (m-25419953)."""
        refused: str | None = None  # not None: nothing is sent
        async with self:
            if chat and chat != self.draft_chat:
                # Silent if that message is going out or already went.
                left = self._left_files.get(chat)  # None: left with no file
                gone = left == "" or (left is None and chat in self._sent_texts)
                went = gone and chat not in self._drafts
                quiet = went or self._sending_chat == chat
                refused = "" if quiet else enviar_refused(chat in self._drafts)
            elif self.sending or not self.open_thread_id or not self.can_send:
                return
            else:
                self.sending = True
                self._sending_chat = self.draft_chat
                self.banner = ""
                text = self.draft_text.strip()
                attachment = self.attachment
                suggestion = self.suggestion
                # m-24789472: a picked template's buttons (when that feature is on) or the
                # quick replies written for this message — never both (`quick_replies_to_send`).
                buttons = list(self.applied_buttons) if self.buttons_will_send else []
                quick_replies = list(self.quick_replies_to_send)
                thread_id, connection_id = self.open_thread_id, self.selected_connection_id
                who = self._contact_name()
                tenant_id = await self._tenant()
                login = await self._login()
                # m-25407367: the same content in the same chat is the same intent.
                content = repr((thread_id, text, buttons, quick_replies, attachment.object_key))
                if not self._send_key or content != self._send_content:
                    self._send_key, self._send_content = str(uuid4()), content
                request_key = self._send_key
                unsure = (
                    self.draft_chat in self._unconfirmed
                    or self._doubted.get(self.draft_chat) == request_key
                )
        if refused is not None:
            if refused:
                yield rx.toast.warning(refused, duration=_TOAST_MS)
            return
        plan = _ReplyPlan(
            text=text,
            attachment=attachment,
            suggestion=suggestion,
            buttons=buttons,
            quick_replies=quick_replies,
            thread_id=thread_id,
            connection_id=connection_id,
            request_key=request_key,
            who=who,
            unsure=unsure,
        )
        try:
            async for event in self._reply_once(plan, tenant_id, login):
                yield event
        finally:
            # m-25027374 (C1): whatever happened, «Enviar» never stays busy.
            async with self:
                self.sending = False
                self._sending_chat = ""

    async def _reply_once(
        self, plan: _ReplyPlan, tenant_id: UUID | None, login: UUID | None
    ) -> AsyncIterator[rx.event.EventSpec | rx.event.EventHandler]:
        text, attachment, suggestion = plan.text, plan.attachment, plan.suggestion
        buttons, quick_replies = plan.buttons, plan.quick_replies
        thread_id = plan.thread_id
        thread, connection = _uuid(thread_id), _uuid(plan.connection_id)
        sent_key = chat_key(plan.connection_id, thread_id)
        # m-25419953: what is not restored with the chat (a retry gets a new key).
        parts = bool(attachment.object_key or buttons or quick_replies)
        queued = False

        def lost(reason: str = "", kept: bool = False, unconfirmed: bool = False) -> str:
            """The toast when another chat is on screen. Once the file is queued, or with
            no way to know, it never says it did not go."""
            unconfirmed = unconfirmed or queued or plan.unsure
            said = switched_chat_toast(
                plan.who,
                typed=bool(text),
                subject="" if text else "tu archivo",
                reason=reason,
                kept=kept,
                unconfirmed=unconfirmed,
            )
            # The staged file may be gone (dropped on leaving its chat).
            if attachment.object_key and not unconfirmed and (kept or not reason):
                said += " Revisa si hay que adjuntar el archivo otra vez."
            return said

        forgotten = switched_chat_toast(
            "", typed=bool(text), subject="" if text else "tu archivo", unconfirmed=True
        )
        refuse = partial(self._refuse, sent_key, forgotten)
        gw = gateway()
        try:
            if tenant_id is None or thread is None or connection is None:
                raise _NoSession
            user = await self._acting_user(tenant_id)
            if user is None:
                toast = await refuse(
                    _NO_USER,
                    "error",
                    lost(reason=_NO_USER_REASON),
                )
                if toast:
                    yield toast
                return
            with acting_login(login):
                draft_id: UUID | None = None
                if text and suggestion.draft_id:
                    # C3: a login that lost the business records no verdict on the draft:
                    # the membership is checked BEFORE the suggestion is decided.
                    await asyncio.to_thread(require_acting_member, tenant_id)
                    draft_id = await self._decide_sent_draft(tenant_id, user, suggestion, text)
                if attachment.object_key:
                    # Keyed by the staged file (one object per upload), not by the send:
                    # editing the text after a refusal does not queue the file again.
                    await asyncio.to_thread(
                        gw.reply_media,
                        tenant_id,
                        connection,
                        thread,
                        user,
                        attachment,
                        request_key=f"attachment:{thread_id}:{attachment.object_key}",
                    )
                    queued = True
                try:
                    if text and buttons:
                        await asyncio.to_thread(
                            gw.reply_buttons,
                            tenant_id,
                            connection,
                            thread,
                            user,
                            text,
                            buttons,
                            request_key=f"{plan.request_key}:buttons",
                        )
                    elif text:
                        await asyncio.to_thread(
                            gw.reply,
                            tenant_id,
                            connection,
                            thread,
                            user,
                            text,
                            draft_id,
                            quick_replies=quick_replies,
                            request_key=f"{plan.request_key}:text",
                        )
                except Exception:
                    if queued:  # part of it left: never «refused before queuing»
                        async with self:
                            self._mark_unconfirmed(sent_key, text)
                    raise
        except _NoSession:
            toast = await refuse(
                _NO_SESSION,
                "error",
                lost(reason="tu sesión se cerró. Vuelve a iniciar sesión."),
            )
            if toast:
                yield toast
            return
        except NotAMember as gone:
            toast = await refuse(gone.message, "error", lost(reason=_as_reason(gone.message)))
            if toast:
                yield toast
            return
        except (WindowClosed, DispatchWindowClosed):
            notice = await self._window_closed_cause(tenant_id, connection, thread)
            toast = await refuse(notice, "warn", lost(reason=_closed_window_reason(notice)))
            if toast:
                yield toast
            yield ConversationsState.refresh
            return
        except (ThreadNotFound, DispatchThreadNotFound):
            toast = await refuse(
                _THREAD_GONE,
                "warn",
                lost(reason=_THREAD_GONE_REASON),
            )
            if toast:
                yield toast
            yield ConversationsState.refresh
            return
        except (UnknownChannel, NotAnInboxChannel):
            # The dispatcher's is a ValueError: caught here, before «texto rechazado».
            toast = await refuse(_NO_SENDER, "warn", lost(reason=_as_reason(_NO_SENDER)))
            if toast:
                yield toast
            return
        except (ActionNotSupported, DraftNotSupported) as exc:
            logger.error("conversations reply refused: %s", type(exc).__name__)
            toast = await refuse(_ACTION_FAILED, "error", lost())
            if toast:
                yield toast
            return
        except CapabilityUnavailable as off:
            # The deployment switched the feature off after the screen loaded.
            toast = await refuse(
                off.message, "warn", lost(reason=_as_reason(off.message), kept=True)
            )
            if toast:
                yield toast
            return
        except InteractiveMessageError as refusal:
            # A ValueError too: caught first so its own sentence is shown.
            toast = await refuse(
                refusal.message,
                "warn",
                lost(reason=_as_reason(refusal.message), kept=True),
            )
            if toast:
                yield toast
            return
        except ApprovalRequired:
            # Unreachable from here (the provider always builds the approval); worded
            # rather than swallowed so a regression is visible, never silent.
            toast = await refuse(_NEEDS_APPROVAL, "error", lost())
            if toast:
                yield toast
            return
        except ValueError:
            toast = await refuse(
                _REJECTED,
                "error",
                lost(reason="Instagram no acepta ese mensaje tal como estaba.", kept=True),
            )
            if toast:
                yield toast
            return
        except Exception as exc:  # noqa: BLE001 — C1: worded, never a spinning «Enviar»
            logger.error("conversations reply failed: %s", type(exc).__name__)
            # It may have failed after queuing: unconfirmed.
            async with self:
                # Off screen no banner survives: the mark warns on the next opening.
                if parts or self.draft_chat != sent_key or self._away:
                    self._mark_unconfirmed(sent_key, text)
                unsure = sent_key in self._unconfirmed
                if self._knows(sent_key):
                    self._doubted = {**self._doubted, sent_key: plan.request_key}
                toast = self._send_refused(
                    sent_key,
                    forgotten,
                    UNCONFIRMED_NOTICE if unsure else _ACTION_FAILED,
                    "warn" if unsure else "error",
                    lost(unconfirmed=True),
                )
            if toast:
                yield toast
            return
        unused_offer: UUID | None = None
        async with self:
            self.sending = False
            current = (
                self.open_thread_id == thread_id
                and self.selected_connection_id == plan.connection_id
            )
            self._unmark(sent_key)
            self._undoubt(sent_key)
            if current and self.banner == UNCONFIRMED_NOTICE:
                self.banner = ""
            if text and self._knows(sent_key):
                self._sent_texts = {**self._sent_texts, sent_key: text}
            file = attachment.object_key
            if file and self._knows(sent_key) and self._left_files.get(sent_key, file) == file:
                self._left_files = {**self._left_files, sent_key: ""}
            if not current:
                self._drafts = without_sent(self._drafts, sent_key, text)
            else:
                # m-25249767: an offer the person answered without is set aside.
                if self.offer.draft_id != suggestion.draft_id:
                    unused_offer = _uuid(self.offer.draft_id)
                self.offer = EMPTY_DRAFT
                # m-25419953: a text written after «Enviar» stays in the box.
                if self.draft_text.strip() == text:
                    self.draft_text = ""
                    self.applied_unresolved = []
                    self.applied_blanks = []
                self._send_key = self._send_content = ""
                self.attachment = EMPTY_ATTACHMENT
                self.suggestion = EMPTY_DRAFT
                self._clear_interactive()
                self._typing_sent_at = 0.0
            row = self.open_thread if self.open_thread_id == thread_id else EMPTY_THREAD
            who = row.handle or row.title
        yield rx.toast.info(reply_sent_message(who), duration=_TOAST_MS)
        yield PendingState.refresh_now  # m-24842963: the menu's count drops now
        yield ConversationsState.refresh
        yield _inbox_list_refresh()  # m-25017859: the single list and its chips too
        if unused_offer is not None:
            await self._discard_draft(tenant_id, unused_offer)
        await gw.signal(tenant_id, connection, thread, ACTION_TYPING_OFF)

    # ==================================================================================
    # Message templates (m-24789472): the picker
    # ==================================================================================

    @rx.event
    def set_templates_menu_open(self, value: bool) -> rx.event.EventSpec | None:
        """The «Plantillas» popover. Opening it loads the account's library once."""
        self.templates_menu_open = bool(value) and self.can_open_templates
        if self.templates_menu_open and not self.templates_ready and not self.templates_loading:
            return ConversationsState.load_templates
        return None

    @rx.event(background=True)
    async def load_templates(self) -> None:
        async with self:
            connection_id = self.selected_connection_id
            if not connection_id:
                return
            self.templates_loading = True
            self.templates_error = ""
            tenant_id = await self._tenant()
        connection = _uuid(connection_id)
        if tenant_id is None or connection is None:
            async with self:
                self.templates_loading = False
                self.templates_error = _NO_SESSION
            return
        try:
            library = await asyncio.to_thread(gateway().templates, tenant_id, connection)
        except ReplyTemplateError as refusal:
            async with self:
                if self.selected_connection_id == connection_id:
                    self.templates_loading = False
                    self.templates_error = refusal.message
            return
        except _DB_ERRORS as exc:
            logger.error("conversations templates failed: %s", type(exc).__name__)
            async with self:
                if self.selected_connection_id == connection_id:
                    self.templates_loading = False
                    self.templates_error = _TEMPLATES_FAILED
            return
        async with self:
            if self.selected_connection_id != connection_id:
                return  # the person switched accounts meanwhile
            self.templates = build_template_rows(library)
            self.templates_loaded_for = connection_id
            self.templates_loading = False
            self.templates_error = ""

    @rx.event(background=True)
    async def apply_template(self, template_id: str) -> AsyncIterator[rx.event.EventSpec]:
        """Render the template for the open thread and put its text in the box, replacing
        what was there. Never sends, never queues: the person reviews and presses
        «Enviar» — the same `send_reply` as any text."""
        async with self:
            if not isinstance(template_id, str) or not self.can_use_template:
                return
            if template_id not in {t.template_id for t in self.templates}:
                return  # arrived over the wire; refuse an id the library does not hold
            if self.applying_template_id:
                return
            self.applying_template_id = template_id
            self.banner = ""
            thread_id, connection_id = self.open_thread_id, self.selected_connection_id
            suggestion_id = _uuid(self.suggestion.draft_id)
            tenant_id = await self._tenant()
        thread, connection, template = _uuid(thread_id), _uuid(connection_id), _uuid(template_id)
        if tenant_id is None or thread is None or connection is None or template is None:
            async with self:
                self.applying_template_id = ""
                self._set_banner(_NO_SESSION, "error")
            return
        try:
            rendered = await asyncio.to_thread(
                gateway().render_template, tenant_id, connection, thread, template
            )
        except ThreadNotFound:
            async with self:
                self.applying_template_id = ""
                self.templates_menu_open = False
                self._set_banner(_THREAD_GONE, "warn")
            return
        except ReplyTemplateNotFound as missing:
            async with self:
                self.applying_template_id = ""
                self.templates_menu_open = False
                self._set_banner(missing.message, "warn")
                self.templates_loaded_for = ""
            yield ConversationsState.load_templates
            return
        except ReplyTemplateError as refusal:
            async with self:
                self.applying_template_id = ""
                self.templates_menu_open = False
                self._set_banner(refusal.message, "warn")
            return
        except _DB_ERRORS as exc:
            logger.error("conversations template render failed: %s", type(exc).__name__)
            async with self:
                self.applying_template_id = ""
                self._set_banner(_TEMPLATE_FAILED, "error")
            return
        async with self:
            self.applying_template_id = ""
            if self.open_thread_id != thread_id:
                return  # another conversation was opened meanwhile
            # A suggestion in the box is set aside: the text is no longer the model's.
            if self.offer.draft_id == self.suggestion.draft_id:
                self.offer = EMPTY_DRAFT  # it is `discarded` below: never «Usar» it again
            self.suggestion = EMPTY_DRAFT
            self.draft_text = rendered.text
            self.applied_unresolved = list(rendered.unresolved)
            self.applied_blanks = list(rendered.blanks)
            # m-24789472: its buttons, a read-only preview; they go with the reply only
            # while messages with buttons are on (`buttons_will_send`).
            self.applied_buttons = build_button_vms(getattr(rendered, "buttons", ()) or ())
            self.templates_menu_open = False
        if suggestion_id is not None:
            await self._discard_draft(tenant_id, suggestion_id)

    # ==================================================================================
    # Message templates: the manager (drawer)
    # ==================================================================================

    @rx.event
    def open_templates_manager(self) -> rx.event.EventSpec | None:
        if not self.selected_connection_id:
            return None
        self.templates_menu_open = False
        self.templates_manager_open = True
        self.template_confirm_delete_id = ""
        self._close_template_form()
        if not self.templates_ready and not self.templates_loading:
            return ConversationsState.load_templates
        return None

    @rx.event
    def set_templates_manager_open(self, value: bool) -> None:
        self.templates_manager_open = bool(value)
        if not self.templates_manager_open:
            self._close_template_form()
            self.template_confirm_delete_id = ""

    @rx.event
    def start_new_template(self) -> None:
        if self.templates_at_limit:
            return
        self._close_template_form()
        self.template_confirm_delete_id = ""
        self.template_form_open = True

    @rx.event
    def start_edit_template(self, template_id: str) -> None:
        for t in self.templates:
            if t.template_id == template_id:
                self._close_template_form()
                self.template_confirm_delete_id = ""
                self.template_form_open = True
                self.template_editing_id = t.template_id
                self.template_form_title = t.title
                self.template_form_body = t.body
                self.template_form_buttons = list(t.buttons)
                return

    @rx.event
    def cancel_template_form(self) -> None:
        self._close_template_form()

    @rx.event
    def set_template_form_title(self, value: str) -> None:
        self.template_form_title = value if isinstance(value, str) else ""
        self.template_form_error = ""

    @rx.event
    def set_template_form_body(self, value: str) -> None:
        self.template_form_body = value if isinstance(value, str) else ""
        self.template_form_error = ""

    # -- the form's buttons (m-24789472, phase 3) ---------------------------------------

    @rx.event
    def add_template_button(self) -> None:
        if len(self.template_form_buttons) >= MAX_TEMPLATE_BUTTONS:
            return
        self.template_form_buttons = [
            *self.template_form_buttons,
            ButtonVM(kind=BUTTON_REPLY, title=""),
        ]
        self.template_form_error = ""

    @rx.event
    def remove_template_button(self, index: int) -> None:
        self.template_form_buttons = remove_at(self.template_form_buttons, index)
        self.template_form_error = ""

    def _edit_button(self, index: int, **changes: str) -> None:
        if not isinstance(index, int) or not 0 <= index < len(self.template_form_buttons):
            return
        buttons = list(self.template_form_buttons)
        buttons[index] = dataclasses.replace(buttons[index], **changes)
        self.template_form_buttons = buttons
        self.template_form_error = ""

    @rx.event
    def set_template_button_kind(self, index: int, kind: str) -> None:
        if kind in (BUTTON_REPLY, BUTTON_LINK):
            # A reply button has no link; a link button keeps no stale reply payload.
            self._edit_button(index, kind=kind, url="", payload="")

    @rx.event
    def set_template_button_title(self, index: int, value: str) -> None:
        text = value if isinstance(value, str) else ""
        self._edit_button(index, title=text)

    @rx.event
    def set_template_button_url(self, index: int, value: str) -> None:
        self._edit_button(index, url=value.strip() if isinstance(value, str) else "")

    # ==================================================================================
    # Quick replies and the picked template's buttons, in the composer (phase 3)
    # ==================================================================================

    @rx.event
    def toggle_quick_replies(self) -> None:
        self.quick_replies_open = not self.quick_replies_open
        self.quick_reply_error = ""

    @rx.event
    def set_quick_reply_input(self, value: str) -> None:
        self.quick_reply_input = value if isinstance(value, str) else ""
        self.quick_reply_error = ""

    @rx.event
    def add_quick_reply(self, _form: dict | None = None) -> None:
        """«Agregar» (or Enter in the field): one more option under the message, or the
        reason it cannot be added — the same sentence the service would refuse with."""
        if not self.can_add_quick_replies:
            return
        replies, error = add_quick_reply(self.quick_replies, self.quick_reply_input)
        self.quick_replies = replies
        self.quick_reply_error = error
        if not error:
            self.quick_reply_input = ""

    @rx.event
    def remove_quick_reply(self, index: int) -> None:
        self.quick_replies = remove_at(self.quick_replies, index)
        self.quick_reply_error = ""

    @rx.event
    def drop_applied_buttons(self) -> None:
        """«Enviar sin botones»: the text stays, the buttons leave the reply."""
        self.applied_buttons = []

    async def _template_context(self) -> tuple[UUID, UUID] | None:
        """(tenant, account) — call under `async with self`. None without a session."""
        tenant_id = await self._tenant()
        connection = _uuid(self.selected_connection_id)
        if tenant_id is None or connection is None:
            return None
        return tenant_id, connection

    @rx.event(background=True)
    async def save_template(self) -> AsyncIterator[rx.event.EventSpec]:
        """«Guardar»: create or edit. The service validates; its sentence shows inline."""
        async with self:
            if self.template_saving or not self.template_form_open:
                return
            self.template_saving = True
            self.template_form_error = ""
            editing = self.template_editing_id
            title, body = self.template_form_title, self.template_form_body
            buttons = list(self.template_form_buttons)
            context = await self._template_context()
            connection_id = self.selected_connection_id
        if context is None:
            async with self:
                self.template_saving = False
                self.template_form_error = _NO_SESSION
            return
        tenant_id, connection = context
        gw = gateway()
        try:
            user = await self._acting_user(tenant_id)
            if editing:
                template = _uuid(editing)
                if template is None:
                    raise ReplyTemplateNotFound(ERR_TEMPLATE_NOT_FOUND)
                # The form always holds the buttons as they should end up: `[]` removes.
                await asyncio.to_thread(
                    gw.update_template, tenant_id, connection, template, user, title, body, buttons
                )
            else:
                await asyncio.to_thread(
                    gw.create_template, tenant_id, connection, user, title, body, buttons
                )
            library = await asyncio.to_thread(gw.templates, tenant_id, connection)
        except ReplyTemplateError as refusal:
            async with self:
                self.template_saving = False
                self.template_form_error = refusal.message
            return
        except _DB_ERRORS as exc:
            logger.error("conversations template save failed: %s", type(exc).__name__)
            async with self:
                self.template_saving = False
                self.template_form_error = _TEMPLATE_SAVE_FAILED
            return
        async with self:
            if self.selected_connection_id != connection_id:
                return
            self.templates = build_template_rows(library)
            self.templates_loaded_for = connection_id
            self.templates_error = ""
            self._close_template_form()
        yield rx.toast.success(
            _TEMPLATE_SAVED if editing else _TEMPLATE_CREATED, duration=_TOAST_MS
        )

    @rx.event
    def ask_delete_template(self, template_id: str) -> None:
        if template_id in {t.template_id for t in self.templates}:
            self._close_template_form()
            self.template_confirm_delete_id = template_id

    @rx.event
    def cancel_delete_template(self) -> None:
        self.template_confirm_delete_id = ""

    @rx.event(background=True)
    async def confirm_delete_template(self) -> AsyncIterator[rx.event.EventSpec]:
        async with self:
            template = _uuid(self.template_confirm_delete_id)
            if template is None or self.templates_working:
                return
            self.templates_working = True
            context = await self._template_context()
            connection_id = self.selected_connection_id
        if context is None:
            async with self:
                self.templates_working = False
                self.templates_error = _NO_SESSION
            return
        tenant_id, connection = context
        gw = gateway()
        try:
            try:
                await asyncio.to_thread(gw.delete_template, tenant_id, connection, template)
            except ReplyTemplateNotFound:
                pass  # already gone (a double tap, another device): the list catches up
            library = await asyncio.to_thread(gw.templates, tenant_id, connection)
        except ReplyTemplateError as refusal:
            async with self:
                self.templates_working = False
                self.template_confirm_delete_id = ""
                self.templates_error = refusal.message
            return
        except _DB_ERRORS as exc:
            logger.error("conversations template delete failed: %s", type(exc).__name__)
            async with self:
                self.templates_working = False
                self.template_confirm_delete_id = ""
                self.templates_error = _TEMPLATE_ACTION_FAILED
            return
        async with self:
            self.templates_working = False
            self.template_confirm_delete_id = ""
            if self.selected_connection_id != connection_id:
                return
            self.templates = build_template_rows(library)
            self.templates_loaded_for = connection_id
            self.templates_error = ""
        yield rx.toast.success(_TEMPLATE_DELETED, duration=_TOAST_MS)

    @rx.event(background=True)
    async def move_template(self, template_id: str, step: int) -> None:
        """«Subir» (-1) / «Bajar» (+1): the whole library in its new order goes to the
        service; a list that changed meanwhile comes back reloaded, with its words."""
        async with self:
            if self.templates_working or not isinstance(template_id, str):
                return
            ids = [t.template_id for t in self.templates]
            order = moved_order(ids, template_id, step if isinstance(step, int) else 0)
            if order is None:
                return
            self.templates_working = True
            self.templates_error = ""
            context = await self._template_context()
            connection_id = self.selected_connection_id
        wanted = [u for u in (_uuid(i) for i in order) if u is not None]
        if context is None or len(wanted) != len(order):
            async with self:
                self.templates_working = False
                self.templates_error = _NO_SESSION if context is None else _TEMPLATE_ACTION_FAILED
            return
        tenant_id, connection = context
        gw = gateway()
        try:
            library = await asyncio.to_thread(gw.reorder_templates, tenant_id, connection, wanted)
        except ReplyTemplateError as refusal:
            try:
                fresh = await asyncio.to_thread(gw.templates, tenant_id, connection)
            except (ReplyTemplateError, *_DB_ERRORS):
                fresh = None
            async with self:
                self.templates_working = False
                self.templates_error = refusal.message
                if fresh is not None and self.selected_connection_id == connection_id:
                    self.templates = build_template_rows(fresh)
            return
        except _DB_ERRORS as exc:
            logger.error("conversations template reorder failed: %s", type(exc).__name__)
            async with self:
                self.templates_working = False
                self.templates_error = _TEMPLATE_ACTION_FAILED
            return
        async with self:
            self.templates_working = False
            if self.selected_connection_id != connection_id:
                return
            self.templates = build_template_rows(library)
            self.templates_loaded_for = connection_id
