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
nobody answers: a lost connection.
"""

from __future__ import annotations

import reflex as rx
from reflex.experimental.client_state import ClientStateVar
from reflex.vars.base import Var, VarData
from reflex.vars.function import FunctionVar

from .conversations_state import ConversationsState
from .inbox_list_state import SCROLL_JS, InboxListState
from .whatsapp_chats_state import WhatsAppChatsState

#: How long a tap nobody answers stays marked.
TAP_LIFE_MS = 10_000

_NAME = "inbox_tap"
#: `{id, seq}` of the last tap, in the browser only (never stored).
_TAP = ClientStateVar.create(_NAME, {"id": "", "seq": 0})
#: Its value at the instant of the click: `_TAP.value` is the one of the last render.
_NOW_JS = f"refs['_client_state_{_NAME}']"


def _mark(thread_id: rx.Var[str]) -> FunctionVar:
    # `seq` grows even for two taps in the same millisecond.
    js = (
        "(() => {"
        f" const seq = Math.max(Date.now(), ({_NOW_JS}?.seq || 0) + 1);"
        f" const set = {_TAP.set!s};"
        " const forget = () => {"
        " window.removeEventListener('popstate', forget);"
        f" if ({_NOW_JS}?.seq === seq) set({{ id: '', seq }}); }};"
        " window.addEventListener('popstate', forget);"
        f" setTimeout(forget, {TAP_LIFE_MS});"
        f" set({{ id: {thread_id!s}, seq }}); }})"
    )
    data = VarData.merge(_TAP._get_all_var_data(), thread_id._get_all_var_data())
    return Var(_js_expr=js, _var_data=data).to(FunctionVar)


def open_row_events(thread_id: rx.Var[str]) -> list[FunctionVar | rx.event.EventSpec]:
    """`on_click` of a row: mark it now, and ask the server for the chat with where the
    list was (read at the click, while the list is still on screen) — one round trip."""
    return [
        _mark(thread_id),
        InboxListState.open_row(
            thread_id,
            Var(_js_expr=f"{_NOW_JS}.seq", _var_type=int, _var_data=_TAP._get_all_var_data()),
            Var(_js_expr=SCROLL_JS, _var_type=list[int]),
        ),
    ]


def opening_id() -> rx.Var[str]:
    """The tapped chat that is not on screen yet, "" when there is none."""
    tapped = _TAP.value["id"].to(str)
    unanswered = _TAP.value["seq"].to(int) != InboxListState.tap_ack
    fetching = (tapped == ConversationsState.opening_thread_id) | (
        tapped == WhatsAppChatsState.opening_thread_id
    )
    on_screen = (
        ConversationsState.has_open_thread & (tapped == ConversationsState.open_thread_id)
    ) | (WhatsAppChatsState.has_open_thread & (tapped == WhatsAppChatsState.open_thread_id))
    return rx.cond((tapped != "") & (unanswered | fetching) & ~on_screen, tapped, "")
