"""m-25419953: what an owner typed and did not send stays with its chat — offline.

Instagram and WhatsApp states over fakes. Every way out of a chat then back to it, never
into another chat or account, gone once sent, gone on `reset()` (logout, business switch).
"""

from __future__ import annotations

import dataclasses
from typing import Any
from uuid import UUID

import pytest
from qualify_api.conversations.service import ThreadNotFound
from qualify_api.whatsapp.chats import ThreadNotFound as WhatsAppThreadNotFound

from . import whatsapp_chats_state as wa_module
from .chat_drafts import SavedDraft, chat_key, with_draft, without_sent
from .conversations_state import ConversationsState
from .conversations_vm import EMPTY_DRAFT, EMPTY_THREAD, AttachmentVM
from .test_conversations_provider import (
    CONNECTION,
    OTHER_CONNECTION,
    World,
    _account,
)
from .test_conversations_templates_state import _drain, _install, _open_state
from .test_whatsapp_chats_disconnected import _open as _wa_on_screen
from .test_whatsapp_chats_disconnected import chats  # noqa: F401 — fixture
from .whatsapp_chats_state import WhatsAppChatsState

A, B = "f0000000-0000-4000-8000-000025419953", "f1000000-0000-4000-8000-000025419953"
MINE, SECOND = "d0000000-0000-4000-8000-000025419953", "d1000000-0000-4000-8000-000025419953"


def _rows(*threads: str) -> list[Any]:
    return [dataclasses.replace(EMPTY_THREAD, thread_id=t, window_open=True) for t in threads]


def _ig() -> ConversationsState:
    """Chat A open on the first account; B is on the same list."""
    state = ConversationsState()
    state.accounts = [_account(CONNECTION), _account(OTHER_CONNECTION, label="@otra")]
    state.accounts_loaded = True
    state.selected_connection_id = str(CONNECTION)
    state.rows = _rows(A, B)
    state._open(A)
    return state


def _wa() -> WhatsAppChatsState:
    state = WhatsAppChatsState()
    state._open_here(MINE, A)
    return state


def _reopen(state: ConversationsState, thread: str = A) -> None:
    state.rows = _rows(A, B)
    state._open(thread)


IG_WAYS_OUT = {
    "back link and close": lambda s: s.close_conversation(),
    "back to list": lambda s: s.back_to_list(),
    "another channel": lambda s: s.leave_for_other_chat(),
    "another chat": lambda s: s._open(B),
    "another account": lambda s: s.select_account(str(OTHER_CONNECTION)),
    "account row of the list": lambda s: s.open_from_inbox(str(OTHER_CONNECTION), B),
}


@pytest.mark.parametrize("way", IG_WAYS_OUT)
def test_instagram_gets_its_text_back(way: str) -> None:
    state = _ig()
    state.draft_text = "Sí, tenemos"
    IG_WAYS_OUT[way](state)
    assert state.draft_text == ""
    if state.selected_connection_id != str(CONNECTION):
        state.select_account(str(CONNECTION))
    _reopen(state)
    assert state.draft_text == "Sí, tenemos" and state._drafts == {}


def test_instagram_browser_back_keeps_it() -> None:
    state = _ig()
    state.draft_text = "Sí, tenemos"
    state._entry_params = {}  # the address no longer asks for a chat
    state._acted = False  # a new entry of the page
    state.restore_address()
    assert state.open_thread_id == "" and state.draft_text == ""
    _reopen(state)
    assert state.draft_text == "Sí, tenemos"


def test_instagram_each_chat_keeps_its_own_text() -> None:
    state = _ig()
    state.draft_text = "Para A"
    state._open(B)
    assert state.draft_text == ""
    state.draft_text = "Para B"
    state._open(A)
    assert state.draft_text == "Para A"
    state._open(B)
    assert state.draft_text == "Para B"


@pytest.mark.parametrize("blank", ["", "  \n "])
def test_instagram_a_blank_box_removes_the_saved_text(blank: str) -> None:
    state = _ig()
    state.draft_text = "Algo"
    state.close_conversation()
    _reopen(state)
    state.draft_text = blank
    state.close_conversation()
    assert state._drafts == {}


def test_instagram_restores_the_suggestion_and_the_warnings_not_the_attachment() -> None:
    state = _ig()
    suggestion = dataclasses.replace(EMPTY_DRAFT, draft_id=B, text="Hola")
    state.draft_text, state.suggestion = "Hola", suggestion
    state.applied_unresolved, state.applied_blanks = ["precio"], ["nombre"]
    state.attachment = AttachmentVM(
        object_key="t/x/a.jpg", media_type="image", content_type="image/jpeg", name="a.jpg"
    )
    state.close_conversation()
    assert state.suggestion == EMPTY_DRAFT and state.applied_blanks == []
    _reopen(state)
    assert state.suggestion == suggestion
    assert (state.applied_unresolved, state.applied_blanks) == (["precio"], ["nombre"])
    assert not state.attachment.object_key


def test_reset_forgets_every_saved_text() -> None:
    ig, wa = _ig(), _wa()
    ig.draft_text = wa.draft_text = "Algo"
    ig.close_conversation()
    wa.back_to_inbox()
    assert ig._drafts and wa._drafts and wa._opened_chats
    ig.reset()  # what `AuthState._reset_business_states` calls
    wa.reset()
    assert ig._drafts == {} and wa._drafts == {} and wa._opened_chats == set()
    assert ig._opened_chats == set() and ig._sent_texts == wa._sent_texts == {}


class _Gone:
    def __init__(self, error: type[Exception]) -> None:
        self.error = error

    def conversation(self, *args: Any) -> Any:
        raise self.error("gone")

    def timezone(self, *args: Any) -> str:
        return "America/Bogota"

    def agents(self, *args: Any) -> list[Any]:
        return []


async def test_instagram_a_chat_that_no_longer_exists_loses_its_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install(monkeypatch, World())
    from . import conversations_state as ig_module

    monkeypatch.setattr(ig_module, "gateway", lambda: _Gone(ThreadNotFound))
    state = _ig()
    state.draft_text = "Algo"
    await state._read_conversation(silent=False)
    assert state.open_thread_id == "" and state._drafts == {}


async def test_whatsapp_a_chat_that_no_longer_exists_loses_its_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def tenant(self: WhatsAppChatsState) -> UUID:
        return UUID(MINE)

    monkeypatch.setattr(WhatsAppChatsState, "_tenant", tenant)
    monkeypatch.setattr(wa_module, "gateway", lambda: _Gone(WhatsAppThreadNotFound))
    state = _wa()
    state.draft_text = "Algo"
    await state._read_conversation(silent=False)
    assert state.open_thread_id == "" and state._drafts == {}
    assert chat_key(MINE, A) not in state._opened_chats


async def test_instagram_a_chat_that_drops_off_the_list_keeps_its_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _install(monkeypatch, World())
    world.inbound()
    state = _ig()  # A is not in the backend's list
    state.draft_text = "Algo"
    await state._read_list(silent=True)
    assert state.open_thread_id == "" and state.banner
    _reopen(state)
    assert state.draft_text == "Algo"


WA_WAYS_OUT = {
    "back link and close": lambda s: s.back_to_inbox(),
    "another channel": lambda s: s.leave_for_other_chat(),
    "another chat": lambda s: s._open_here(MINE, B),
    "another number": lambda s: s._open_here(SECOND, B),
}


@pytest.mark.parametrize("way", WA_WAYS_OUT)
def test_whatsapp_gets_its_text_back(way: str) -> None:
    state = _wa()
    state.draft_text = "Sí, tenemos"
    WA_WAYS_OUT[way](state)
    assert state.draft_text == ""
    state._open_here(MINE, A)
    assert state.draft_text == "Sí, tenemos" and state._drafts == {}


async def test_whatsapp_browser_back_keeps_it() -> None:
    from reflex.istate.data import ReflexURL, RouterData

    state = _wa()
    state.draft_text = "Sí, tenemos"
    state.router = RouterData(url=ReflexURL("http://localhost/responder?tab=mensajes"))
    await state.restore_inbox_address()
    assert state.open_thread_id == "" and state.draft_text == ""
    state._open_here(MINE, A)
    assert state.draft_text == "Sí, tenemos"


def test_whatsapp_each_chat_keeps_its_own_text_and_blank_removes_it() -> None:
    state = _wa()
    state.draft_text = "Para A"
    state._open_here(MINE, B)
    assert state.draft_text == ""
    state.draft_text = "Para B"
    state._open_here(MINE, A)
    assert state.draft_text == "Para A"
    state.draft_text = "   "
    state._open_here(MINE, B)
    assert state.draft_text == "Para B" and state._drafts == {}


def test_whatsapp_a_late_keystroke_is_filed_under_the_chat_it_was_typed_in() -> None:
    state = _wa()
    typed_in = state.draft_chat
    state._open_here(MINE, B)
    state.set_draft_text("Para B", state.draft_chat)
    state.set_draft_text("Para A, completo", typed_in)  # the debounce fires late
    assert state.draft_text == "Para B"
    state._open_here(MINE, A)
    assert state.draft_text == "Para A, completo"


def test_whatsapp_a_late_keystroke_for_a_chat_never_opened_is_dropped() -> None:
    state = _wa()
    state.set_draft_text("Intruso", chat_key(SECOND, B))
    assert state.draft_text == "" and state._drafts == {}


def test_whatsapp_the_box_sends_its_chat_with_the_text() -> None:
    from .whatsapp_tab_chats import _live_composer

    rendered = str(_live_composer().render())
    assert "draft_chat" in rendered


def test_a_newer_text_survives_the_send_of_an_older_one() -> None:
    key = chat_key(MINE, A)
    drafts = with_draft({}, key, SavedDraft(text="nuevo"))
    assert without_sent(drafts, key, "viejo") == drafts
    assert without_sent(drafts, key, " nuevo ") == {}


# --- sends -----------------------------------------------------------------------------


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> tuple[ConversationsState, str, list[str], list[Any]]:
    """An Instagram chat over a `reply` that records its keys; `meanwhile` runs while
    the send is on its way (an exception it raises is the send's)."""
    world = _install(monkeypatch, World())
    state, thread = _open_state(world)
    keys: list[str] = []
    meanwhile: list[Any] = []

    def reply(*args: Any, **kwargs: Any) -> None:
        keys.append(kwargs["request_key"])
        if meanwhile:
            meanwhile.pop()()

    monkeypatch.setattr(world.gateway, "reply", reply)
    monkeypatch.setattr(world.gateway, "signal", _nothing)
    state.draft_text = "Ya va"
    state.rows = [*state.rows, *_rows(B)]
    return state, str(thread), keys, meanwhile


async def _nothing(*args: Any) -> None:
    return None


def _back_to(state: ConversationsState, thread: str) -> None:
    state.rows = _rows(thread, B)
    state._open(thread)


async def _send(state: ConversationsState) -> None:
    await _drain(ConversationsState.send_reply.fn(state))


async def test_instagram_a_sent_text_is_gone(sent: Any) -> None:
    state, thread, keys, _ = sent
    await _send(state)
    assert len(keys) == 1 and state.draft_text == ""
    state.close_conversation()
    _back_to(state, thread)
    assert state.draft_text == ""


async def test_instagram_sent_after_leaving_is_gone(sent: Any) -> None:
    state, thread, _, meanwhile = sent
    meanwhile.append(lambda: state._open(B))
    typed_in = state.draft_chat
    await _send(state)
    state.set_draft_text("Ya va", typed_in)  # the box's debounce, late
    assert state._drafts == {}
    _back_to(state, thread)
    assert state.draft_text == ""


async def test_instagram_a_newer_text_stays_in_the_open_box(sent: Any) -> None:
    state, _, _, meanwhile = sent
    meanwhile.append(lambda: setattr(state, "draft_text", "Ya va. Y otra cosa"))
    await _send(state)
    assert state.draft_text == "Ya va. Y otra cosa"


async def test_instagram_a_newer_text_stays_saved_after_leaving(sent: Any) -> None:
    state, thread, _, meanwhile = sent

    def rewrite_and_leave() -> None:
        state.draft_text = "Otra cosa"
        state._open(B)

    meanwhile.append(rewrite_and_leave)
    await _send(state)
    _back_to(state, thread)
    assert state.draft_text == "Otra cosa"


async def test_instagram_a_failure_after_leaving_resends_with_the_same_key(sent: Any) -> None:
    state, thread, keys, meanwhile = sent

    def leave_and_fail() -> None:
        state._open(B)
        raise RuntimeError("unconfirmed")

    meanwhile.append(leave_and_fail)
    await _send(state)
    assert state.draft_text == ""  # nothing of A on B
    _back_to(state, thread)
    assert state.draft_text == "Ya va"
    await _send(state)
    assert len(keys) == 2 and keys[0] == keys[1]


async def _wa_send(state: WhatsAppChatsState) -> list[Any]:
    return await _drain(WhatsAppChatsState.send_message.fn(state))


def _wa_meanwhile(monkeypatch: pytest.MonkeyPatch, world: Any, action: Any) -> list[str]:
    """`send_text` records its keys and runs `action` (once) while on its way."""
    keys: list[str] = []
    pending = [action]

    def send_text(*args: Any, **kwargs: Any) -> None:
        keys.append(kwargs["request_key"])
        if pending:
            pending.pop()()

    monkeypatch.setattr(world.gateway, "send_text", send_text)
    return keys


@pytest.mark.parametrize("leave", [True, False])
async def test_whatsapp_a_sent_text_is_gone(
    monkeypatch: pytest.MonkeyPatch,
    chats: Any,  # noqa: F811
    leave: bool,
) -> None:
    world, state, first, second = chats
    action = (lambda: state._change_chat(state._connection_id, str(second))) if leave else list
    _wa_meanwhile(monkeypatch, world, action)
    typed_in = state.draft_chat
    state.draft_text = "Ya va"
    await _wa_send(state)
    if not leave:
        state._change_chat(state._connection_id, str(second))
    state.set_draft_text("Ya va", typed_in)  # the box's debounce, late
    state._change_chat(state._connection_id, str(first))
    assert state.draft_text == "" and state._drafts == {}


@pytest.mark.parametrize("leave", [True, False])
async def test_whatsapp_a_newer_text_survives_the_send(
    monkeypatch: pytest.MonkeyPatch,
    chats: Any,  # noqa: F811
    leave: bool,
) -> None:
    world, state, first, second = chats

    def rewrite() -> None:
        state.draft_text = "Otra cosa"
        if leave:
            state._change_chat(state._connection_id, str(second))

    _wa_meanwhile(monkeypatch, world, rewrite)
    state.draft_text = "Ya va"
    await _wa_send(state)
    if leave:
        state._change_chat(state._connection_id, str(first))
    assert state.draft_text == "Otra cosa"


async def test_whatsapp_a_failure_after_leaving_resends_with_the_same_key(
    monkeypatch: pytest.MonkeyPatch,
    chats: Any,  # noqa: F811
) -> None:
    world, state, first, second = chats

    def leave() -> None:
        state._change_chat(state._connection_id, str(second))
        raise RuntimeError("unconfirmed")

    keys = _wa_meanwhile(monkeypatch, world, leave)
    state.draft_text = "Ya va"
    events = await _wa_send(state)
    assert "Revisa" in str(events) and state.draft_text == ""
    state._change_chat(state._connection_id, str(first))
    _wa_on_screen(state, first)
    assert state.draft_text == "Ya va"
    await _wa_send(state)
    assert len(keys) == 2 and keys[0] == keys[1]


# --- late keystrokes -------------------------------------------------------------------


@pytest.mark.parametrize("make", [_ig, _wa], ids=["instagram", "whatsapp"])
def test_a_late_text_never_brings_back_what_was_sent(make: Any) -> None:
    state = make()
    typed_in = state.draft_chat
    other = chat_key(typed_in.split(":")[0], B)
    state._sent_texts = {typed_in: "Ya va"}  # as a successful send leaves it
    state._change_chat(typed_in.split(":")[0], B)
    state.set_draft_text("Ya va ", typed_in)
    assert state._drafts == {} and state.draft_chat == other
    state.set_draft_text("Ya va, y algo más", typed_in)  # a newer text still counts
    state._change_chat(typed_in.split(":")[0], A)
    assert state.draft_text == "Ya va, y algo más"
    state.set_draft_text("", state.draft_chat)
    state.set_draft_text("Ya va", state.draft_chat)  # typed again after reopening
    state._change_chat(typed_in.split(":")[0], B)
    state._change_chat(typed_in.split(":")[0], A)
    assert state.draft_text == "Ya va"


def test_instagram_a_late_text_signals_no_typing_and_names_only_opened_chats() -> None:
    state = _ig()
    state.rows = [dataclasses.replace(r, window_open=True) for r in state.rows]
    typed_in = state.draft_chat
    state._open(B)
    assert state.set_draft_text("Para A", typed_in) is None
    assert state.set_draft_text("Intruso", chat_key(str(OTHER_CONNECTION), A)) is None
    assert state.draft_text == "" and list(state._drafts) == [typed_in]
    assert state._typing_sent_at == 0.0


def test_instagram_the_box_sends_its_chat_with_the_text() -> None:
    from .conversations_page import _composer

    assert "draft_chat" in str(_composer().render())


async def test_instagram_a_chat_not_found_by_id_loses_its_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install(monkeypatch, World())  # the account has no chat of this id
    state = _ig()
    gone = "f2000000-0000-4000-8000-000025419953"
    key = chat_key(str(CONNECTION), gone)
    state._drafts = {key: SavedDraft(text="Algo")}
    state._pending_open = gone
    await _drain(ConversationsState.open_by_id.fn(state))
    assert state._drafts == {}
