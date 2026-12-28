"""The tap on a row of the single chat list, answered in the browser before the server.

Opening a chat takes at least one round trip. Until it lands, the tapped row is marked
and, on a desk, the pane beside the list shows a loading chat instead of the hint (or
the previous chat).

Nothing has to «clear» the mark: it is DERIVED, so it cannot outlive its reason.
`opening_id()` names the tapped row only while all of this holds:

1. there is a tap, less than `TAP_LIFE_MS` old and with no «atrás» after it;
2. the server has not answered it (`InboxListState.tap_ack`, which `open_row` sets for
   EVERY tap it receives, opened or not), or has and is still fetching that chat
   (`opening_thread_id` of the channel);
3. that chat is not already the one on screen (a hidden one, `has_open_thread`, is not).

A new tap replaces the previous one, so the last always wins. The time limit covers what
nobody answers (a lost connection): the tap keeps its row and turns `late`, so `late_id()`
names it instead, under the same three conditions. The notice under that row
(`late_notice`) thus goes by itself with a late answer, the chat reaching the screen or
another tap; «atrás» drops the tap, and so does coming back to the list (`tap_status`
mounts again: the value outlives the page). `tap_status` also tells screen readers.
"""

from __future__ import annotations

import reflex as rx
from reflex.vars.base import Var, VarData
from reflex.vars.function import FunctionVar

from .clip_wait_ui import _SR_ONLY
from .conversations_state import ConversationsState
from .inbox_list_state import SCROLL_JS, InboxListState
from .ui import tokens as T
from .whatsapp_chats_state import WhatsAppChatsState

#: How long a tap nobody answers stays marked.
TAP_LIFE_MS = 10_000
TAP_OPENING_TEXT = "Abriendo el chat…"
TAP_LATE_TEXT = "No pudimos abrir el chat. Revisa tu conexión y tócalo de nuevo."

_NAME = "inbox_tap"
#: Where the browser keeps the one «atrás» listener, the last tap's.
_BACK_KEY = "__qualifyInboxTapBack"
#: And the number of the last tap whose notice was already shown.
_SHOWN_KEY = "__qualifyInboxTapShown"
#: `{id, seq, late}` of the last tap, in the browser only (never stored).
_TAP = rx.client_state({"id": "", "seq": 0, "late": False}, name=_NAME)
#: Its value at the instant a script runs: `_TAP.value` is the one of the last render.
_NOW_JS = str(_TAP.global_value)


def _script(js: str, *more: VarData | None) -> Var:
    """A script that reads and writes the tap, with the imports that needs."""
    data = VarData.merge(
        _TAP.global_value._get_all_var_data(), _TAP.global_set._get_all_var_data(), *more
    )
    return Var(_js_expr=js, _var_data=data)


def _mark(thread_id: rx.Var[str]) -> FunctionVar:
    # `seq` grows even for two taps in the same millisecond.
    js = (
        "(() => {"
        f" const seq = Math.max(Date.now(), ({_NOW_JS}?.seq || 0) + 1);"
        f" const set = {_TAP.global_set!s};"
        # Outlives the time limit: «atrás» also takes a late tap's notice away.
        f" window.removeEventListener('popstate', window.{_BACK_KEY});"
        f" window.{_BACK_KEY} = () => {{"
        f" if ({_NOW_JS}?.seq === seq) set({{ id: '', seq, late: false }}); }};"
        f" window.addEventListener('popstate', window.{_BACK_KEY}, {{ once: true }});"
        " setTimeout(() => {"
        f" const now = {_NOW_JS};"
        f" if (now?.seq === seq) set({{ ...now, late: true }}); }}, {TAP_LIFE_MS});"
        f" set({{ id: {thread_id!s}, seq, late: false }}); }})"
    )
    return _script(js, thread_id._get_all_var_data()).to(FunctionVar)


def open_row_events(thread_id: rx.Var[str]) -> list[FunctionVar | rx.event.EventSpec]:
    """`on_click` of a row: mark it now, and ask the server for the chat with where the
    list was (read at the click, while the list is still on screen) — one round trip."""
    return [
        _mark(thread_id),
        InboxListState.open_row(
            thread_id,
            _script(f"{_NOW_JS}.seq").to(int),
            Var(_js_expr=SCROLL_JS, _var_type=list[int]),
        ),
    ]


def _pending_tap() -> tuple[rx.Var[str], rx.Var[bool]]:
    """The tapped id, and whether its chat is still to reach the screen."""
    tapped = _TAP.value["id"].to(str)
    unanswered = _TAP.value["seq"].to(int) != InboxListState.tap_ack
    fetching = (tapped == ConversationsState.opening_thread_id) | (
        tapped == WhatsAppChatsState.opening_thread_id
    )
    on_screen = (
        ConversationsState.has_open_thread & (tapped == ConversationsState.open_thread_id)
    ) | (WhatsAppChatsState.has_open_thread & (tapped == WhatsAppChatsState.open_thread_id))
    return tapped, (tapped != "") & (unanswered | fetching) & ~on_screen


def opening_id() -> rx.Var[str]:
    """The tapped chat that is not on screen yet, "" when there is none."""
    tapped, pending = _pending_tap()
    return rx.cond(pending & ~_TAP.value["late"].to(bool), tapped, "")


def late_id() -> rx.Var[str]:
    """The tapped chat nobody answered in time, "" when there is none."""
    tapped, pending = _pending_tap()
    return rx.cond(pending & _TAP.value["late"].to(bool), tapped, "")


def _reveal_late() -> Var:
    """The notice's `ref`: bring it into view, only as far as needed (its `scroll-margin`
    clears a phone's bottom bar) and only while its row is in view, so an owner who
    scrolled away is not moved. Once per tap: React calls it again on any render. A `ref`
    and not `on_mount`: a row is drawn inside a `foreach`, whose one component would get
    the effect, run when the list mounts and never when a notice appears."""
    js = (
        "((notice) => {"
        f" const seq = {_NOW_JS}?.seq;"
        f" if (!notice || window.{_SHOWN_KEY} === seq) return;"
        f" window.{_SHOWN_KEY} = seq;"
        " const row = notice.previousElementSibling;"
        " const at = row.getBoundingClientRect();"
        " const list = row.parentElement.getBoundingClientRect();"
        " if (at.bottom > Math.max(list.top, 0)"
        " && at.top < Math.min(list.bottom, window.innerHeight))"
        " notice.scrollIntoView({ block: 'nearest', behavior: 'instant' }); })"
    )
    return _script(js)


def late_notice(thread_id: rx.Var[str]) -> rx.Component:
    """Below its row, outside it (never part of the row's name); `tap_status` says it."""
    return rx.cond(
        late_id() == thread_id,
        rx.text(
            TAP_LATE_TEXT,
            size="2",
            color=T.tone_color("warn", 11),
            width="100%",
            class_name="q-conv-late",
            custom_attrs={"ref": _reveal_late()},
        ),
        rx.fragment(),
    )


def _forget_late() -> FunctionVar:
    """An old notice is not shown again. On mount, not on unmount: React's strict mode
    runs an unmount right after the first mount in dev."""
    js = (
        f"(() => {{ const now = {_NOW_JS};"
        f" if (now?.late) {_TAP.global_set!s}({{ ...now, id: '', late: false }}); }})"
    )
    return _script(js).to(FunctionVar)


def tap_status() -> rx.Component:
    """The list's one live region, out of sight and always mounted: a region added
    together with its text is not announced."""
    return rx.box(
        rx.cond(
            opening_id() != "",
            TAP_OPENING_TEXT,
            rx.cond(late_id() != "", TAP_LATE_TEXT, ""),
        ),
        role="status",
        style=_SR_ONLY,
        class_name="q-inbox-tap-status",
        on_mount=_forget_late(),
    )
