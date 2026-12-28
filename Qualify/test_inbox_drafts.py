"""m-25419953: what an owner typed and did not send stays with its chat — offline.

Instagram and WhatsApp states over fakes. Every way out of a chat then back to it, never
into another chat or account, gone once sent, gone on `reset()` (logout, business switch).
"""

from __future__ import annotations

import asyncio
import dataclasses
import re
from typing import Any
from uuid import UUID

import pytest
from qualify_api.conversations.service import ThreadNotFound
from qualify_api.whatsapp.chats import ThreadNotFound as WhatsAppThreadNotFound

from . import conversations_state as ig_module
from . import whatsapp_chats_state as wa_module
from .chat_drafts import (
    PREVIEW_MAX,
    SavedDraft,
    chat_key,
    preview_lines,
    with_draft,
    without_sent,
)
from .conversations_state import ConversationsState
from .conversations_vm import EMPTY_DRAFT, EMPTY_THREAD, AttachmentVM
from .reply_box_vm import (
    CHAT_GONE_ELSEWHERE,
    CHAT_GONE_UNSENT,
    ENVIAR_OTHER_CHAT,
    IG_REPLY_FIELD_ID,
    UNCONFIRMED_NOTICE,
    enviar_refused,
    show_restored_script,
)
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
from .whatsapp_chats_vm import EMPTY_ORDER, switched_chat_toast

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


def _assert_box_carries_its_chat(rendered: str, send: str) -> None:
    """The field's key, the chat its `on_change` sends and the one «Enviar» sends, each
    on its own: removing any of the three fails here."""
    assert re.search(r"'key:[^']*\.draft_chat_rx_state_", rendered)
    for event in ("set_draft_text", send):
        args = re.search(rf'\.{event}", \(\{{(.*?)\}}\), \(\{{', rendered)
        assert args and re.search(r'\["chat"\] : [\w.]+\.draft_chat_rx_state_', args[1]), event


def test_whatsapp_the_box_sends_its_chat_with_the_text() -> None:
    from .whatsapp_tab_chats import _live_composer

    _assert_box_carries_its_chat(str(_live_composer().render()), "press_send")


def test_a_newer_text_survives_the_send_of_an_older_one() -> None:
    key = chat_key(MINE, A)
    drafts = with_draft({}, key, SavedDraft(text="nuevo"))
    assert without_sent(drafts, key, "viejo") == drafts
    spent = SavedDraft(text="nuevo", send_key="k", send_content="c", suggestion=EMPTY_DRAFT)
    assert without_sent({key: spent}, key, "viejo") == drafts
    assert without_sent(drafts, key, " nuevo ") == {}


# --- sends -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("state_cls", "send"),
    [(ConversationsState, "send_reply"), (WhatsAppChatsState, "send_message")],
)
def test_press_send_hands_its_chat_to_the_send(state_cls: Any, send: str) -> None:
    """m-25420730 + m-25419953: «Enviar» waits its turn and keeps the chat it was drawn for."""
    event = state_cls.press_send.fn(None, "chat A")  # it reads nothing from the state
    assert event.handler.fn.__name__ == send
    assert [(str(name), value._var_value) for name, value in event.args] == [("chat", "chat A")]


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

    _assert_box_carries_its_chat(str(_composer().render()), "press_send")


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


# --- «Enviar» carries its chat ----------------------------------------------------------


async def test_instagram_enviar_of_another_chat_sends_nothing(sent: Any) -> None:
    state, thread, keys, _ = sent
    typed_in = state.draft_chat
    state._open(B)
    state.draft_text = "A medias"
    events = await _drain(ConversationsState.send_reply.fn(state, typed_in))
    assert keys == [] and state._send_key == "" and not state.sending
    assert state.draft_text == "A medias" and state._drafts[typed_in].text == "Ya va"
    assert enviar_refused(True) in str(events) and state.banner == ""
    state._drafts = {}  # nothing saved there: it must not claim the text is waiting
    events = await _drain(ConversationsState.send_reply.fn(state, typed_in))
    assert ENVIAR_OTHER_CHAT in str(events) and "Tu texto" not in str(events)
    state.draft_text = "A medias"
    state._drafts = {typed_in: SavedDraft(text="Ya va")}
    _back_to(state, thread)
    await _drain(ConversationsState.send_reply.fn(state, state.draft_chat))
    assert len(keys) == 1


async def test_whatsapp_enviar_of_another_chat_sends_nothing(
    monkeypatch: pytest.MonkeyPatch,
    chats: Any,  # noqa: F811
) -> None:
    world, state, first, second = chats
    keys = _wa_meanwhile(monkeypatch, world, list)
    state.draft_text = "Ya va"
    typed_in = state.draft_chat
    state._change_chat(state._connection_id, str(second))
    _wa_on_screen(state, second)
    state.draft_text = "A medias"
    events = await _drain(WhatsAppChatsState.send_message.fn(state, typed_in))
    assert keys == [] and state._send_key == "" and not state.sending
    assert state.draft_text == "A medias" and state._drafts[typed_in].text == "Ya va"
    assert enviar_refused(True) in str(events)
    saved, state._drafts = state._drafts, {}
    events = await _drain(WhatsAppChatsState.send_message.fn(state, typed_in))
    assert ENVIAR_OTHER_CHAT in str(events) and "Tu texto" not in str(events)
    state._drafts = saved
    await _drain(WhatsAppChatsState.send_message.fn(state, state.draft_chat))
    assert len(keys) == 1


# --- an unconfirmed send with more than text --------------------------------------------


def _fail(state: Any, leave: Any = None, error: type[Exception] = RuntimeError) -> Any:
    def run() -> None:
        if leave:
            leave()
        raise error("x")

    return run


def _no_read(monkeypatch: pytest.MonkeyPatch) -> None:
    """`load_conversation` without its read: the test says whether it is on screen."""
    for cls in (ConversationsState, WhatsAppChatsState):
        monkeypatch.setattr(cls, "_read_conversation", _nothing_kw)


async def _nothing_kw(*args: Any, **kwargs: Any) -> None:
    return None


async def _load(state: Any) -> list[Any]:
    return await _drain(type(state).load_conversation.fn(state))


async def test_instagram_unconfirmed_with_quick_replies_warns_on_reopening(
    monkeypatch: pytest.MonkeyPatch, sent: Any
) -> None:
    state, thread, keys, meanwhile = sent
    state.quick_replies_feature = dataclasses.replace(state.quick_replies_feature, enabled=True)
    state.quick_replies = ["Sí"]
    key = state.draft_chat
    meanwhile.append(_fail(state, lambda: state._open(B)))
    await _send(state)
    assert key in state._unconfirmed and state.banner != UNCONFIRMED_NOTICE
    _back_to(state, thread)
    state.conv_loaded_for = thread
    _no_read(monkeypatch)
    await _load(state)
    assert state.banner == UNCONFIRMED_NOTICE
    await _send(state)  # text only now, and it goes
    assert key not in state._unconfirmed and len(keys) == 2


@pytest.mark.parametrize(
    ("replies", "error", "banner"),
    [(["Sí"], RuntimeError, True), (["Sí"], ValueError, False), ([], RuntimeError, False)],
    ids=["unconfirmed", "refused", "text only"],
)
async def test_instagram_the_warning_only_for_an_unconfirmed_send_with_parts(
    sent: Any, replies: list[str], error: type[Exception], banner: bool
) -> None:
    state, _, _, meanwhile = sent
    state.quick_replies_feature = dataclasses.replace(state.quick_replies_feature, enabled=True)
    state.quick_replies = replies
    meanwhile.append(_fail(state, error=error))
    await _send(state)
    assert (state.banner == UNCONFIRMED_NOTICE) is banner
    assert bool(state._unconfirmed) is banner


@pytest.mark.parametrize("leave", [True, False])
async def test_whatsapp_unconfirmed_buttons_warn_on_reopening(
    monkeypatch: pytest.MonkeyPatch,
    chats: Any,  # noqa: F811
    leave: bool,
) -> None:
    world, state, first, second = chats
    away = (lambda: state._change_chat(state._connection_id, str(second))) if leave else None

    def send_buttons(*args: Any, **kwargs: Any) -> None:
        _fail(state, away)()

    monkeypatch.setattr(world.gateway, "send_buttons", send_buttons)
    key = state.draft_chat
    state.draft_text, state.compose_mode, state.button_1 = "Elige", "buttons", "Sí"
    await _wa_send(state)
    assert key in state._unconfirmed
    if leave:
        assert state.banner == ""
        state._change_chat(state._connection_id, str(first))
        _wa_on_screen(state, first)
        state.conv_loaded_for = str(first)
        _no_read(monkeypatch)
        await _load(state)
    assert state.banner == UNCONFIRMED_NOTICE


# --- nothing survives a logout ----------------------------------------------------------


async def test_instagram_a_send_that_ends_after_reset_writes_nothing(sent: Any) -> None:
    state, _, _, meanwhile = sent
    meanwhile.append(state.reset)
    await _send(state)
    assert state._sent_texts == {} and state._unconfirmed == {}


async def test_whatsapp_a_send_that_ends_after_reset_writes_nothing(
    monkeypatch: pytest.MonkeyPatch,
    chats: Any,  # noqa: F811
) -> None:
    world, state, _, _ = chats
    _wa_meanwhile(monkeypatch, world, state.reset)
    state.draft_text = "Ya va"
    await _wa_send(state)
    assert state._sent_texts == {} and state._unconfirmed == set()


# --- the chat that is gone --------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "file", "message"),
    [
        ("Algo", False, ig_module._THREAD_GONE_TEXT_KEPT),
        ("Algo", True, ig_module._THREAD_GONE_TEXT_KEPT),
        ("", True, ig_module._THREAD_GONE_FILE_LOST),
        ("", False, ""),
    ],
)
async def test_instagram_a_dropped_chat_says_what_happened_to_the_reply(
    monkeypatch: pytest.MonkeyPatch, text: str, file: bool, message: str
) -> None:
    world = _install(monkeypatch, World())
    world.inbound()
    state = _ig()
    state.draft_text = text
    if file:
        state.attachment = AttachmentVM(
            object_key="t/x/a.jpg", media_type="image", content_type="image/jpeg", name="a.jpg"
        )
    await state._read_list(silent=True)
    toast = state._take_toast()
    assert state.banner == message and state.open_thread_id == ""
    assert (toast is None) is (message == "")
    assert toast is None or message in str(toast)


@pytest.mark.parametrize("channel", ["instagram", "whatsapp"])
@pytest.mark.parametrize("text", ["Algo", ""])
async def test_a_chat_not_found_says_the_text_was_not_sent(
    monkeypatch: pytest.MonkeyPatch, channel: str, text: str
) -> None:
    async def tenant(self: Any) -> UUID:
        return UUID(MINE)

    if channel == "instagram":
        _install(monkeypatch, World())
        module, state, error = ig_module, _ig(), ThreadNotFound
    else:
        monkeypatch.setattr(WhatsAppChatsState, "_tenant", tenant)
        module, state, error = wa_module, _wa(), WhatsAppThreadNotFound
    monkeypatch.setattr(module, "gateway", lambda: _Gone(error))
    state.draft_text = text
    events = await _load_gone(state)
    assert (state.banner == CHAT_GONE_UNSENT) is bool(text)
    assert (CHAT_GONE_UNSENT in str(events)) is bool(text)
    assert state._drafts == {}


async def _load_gone(state: Any) -> list[Any]:
    events = []
    async for event in type(state).load_conversation.fn(state):
        events.append(event)
    return events


async def test_instagram_not_found_by_id_says_the_saved_text_was_not_sent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install(monkeypatch, World())
    state = _ig()
    state.close_conversation()
    gone = "f2000000-0000-4000-8000-000025419953"
    state._drafts = {chat_key(str(CONNECTION), gone): SavedDraft(text="Algo")}
    state._pending_open = gone
    events = await _drain(ConversationsState.open_by_id.fn(state))
    assert state.banner == CHAT_GONE_UNSENT and CHAT_GONE_UNSENT in str(events)


@pytest.mark.parametrize("name", ["Ana", ""])
def test_whatsapp_a_failed_send_off_screen_says_when_the_text_is_kept(name: str) -> None:
    said = switched_chat_toast(name, typed=True, reason="está desconectado.", kept=True)
    assert said.endswith("está desconectado. Tu texto sigue en ese chat.")
    for other in (
        switched_chat_toast(name, typed=True, reason="se cerró."),
        switched_chat_toast(name, typed=False, reason="está desconectado.", kept=True),
    ):
        assert "Tu texto" not in other


# --- restored text comes into view ------------------------------------------------------


@pytest.mark.parametrize("make", [_ig, _wa], ids=["instagram", "whatsapp"])
async def test_the_restored_box_is_brought_into_view_once(
    monkeypatch: pytest.MonkeyPatch, make: Any
) -> None:
    state = make()
    mine = state.draft_chat.split(":")
    _no_read(monkeypatch)
    state.conv_loaded_for = mine[1]
    assert "scrollIntoView" not in str(await _load(state))  # nothing restored
    state.draft_text = "Algo"
    state._change_chat(mine[0], B)
    state._change_chat(mine[0], mine[1])
    state.conv_loaded_for = mine[1]
    assert "scrollIntoView" in str(await _load(state))
    assert "scrollIntoView" not in str(await _load(state))


def test_the_states_scroll_to_the_boxes_the_pages_draw() -> None:
    from .conversations_page import _REPLY_FIELD_ID

    assert _REPLY_FIELD_ID == IG_REPLY_FIELD_ID


# --- the warning and a send on its way --------------------------------------------------


@pytest.mark.parametrize("make", [_ig, _wa], ids=["instagram", "whatsapp"])
async def test_reopening_does_not_warn_while_that_chat_is_sending(
    monkeypatch: pytest.MonkeyPatch, make: Any
) -> None:
    state = make()
    key = state.draft_chat
    _no_read(monkeypatch)
    state.conv_loaded_for = state.open_thread_id
    state._unconfirmed = {key: True} if make is _ig else {key}
    state.sending, state._sending_chat = True, key
    await _load(state)
    assert state.banner == ""
    state._sending_chat = "other:chat"
    await _load(state)
    assert state.banner == UNCONFIRMED_NOTICE


@pytest.mark.parametrize(("shown", "left"), [(UNCONFIRMED_NOTICE, ""), ("Otra cosa", "Otra cosa")])
async def test_instagram_a_retry_that_goes_clears_only_the_warning(
    sent: Any, shown: str, left: str
) -> None:
    state, _, _, meanwhile = sent
    key = state.draft_chat
    state._unconfirmed = {key: True}
    taken: list[str] = []

    def during() -> None:
        taken.append(state._sending_chat)
        state.banner = shown

    meanwhile.append(during)
    await _send(state)
    assert taken == [key] and state._sending_chat == ""
    assert state.banner == left and state._unconfirmed == {}


@pytest.mark.parametrize(("shown", "left"), [(UNCONFIRMED_NOTICE, ""), ("Otra cosa", "Otra cosa")])
async def test_whatsapp_a_retry_that_goes_clears_only_the_warning(
    monkeypatch: pytest.MonkeyPatch,
    chats: Any,  # noqa: F811
    shown: str,
    left: str,
) -> None:
    world, state, _, _ = chats
    key = state.draft_chat
    taken: list[str] = []

    def during() -> None:
        taken.append(state._sending_chat)
        state.banner = shown

    _wa_meanwhile(monkeypatch, world, during)
    state._unconfirmed = {key}
    state.draft_text = "Ya va"
    await _wa_send(state)
    assert taken == [key] and state._sending_chat == ""
    assert state.banner == left and state._unconfirmed == set()


async def test_instagram_a_failed_retry_of_a_warned_chat_warns_again(sent: Any) -> None:
    state, _, _, meanwhile = sent
    state._unconfirmed = {state.draft_chat: True}
    meanwhile.append(_fail(state))
    await _send(state)
    assert state.banner == UNCONFIRMED_NOTICE


async def test_whatsapp_a_failed_retry_of_a_warned_chat_warns_again(
    monkeypatch: pytest.MonkeyPatch,
    chats: Any,  # noqa: F811
) -> None:
    world, state, _, _ = chats
    _wa_meanwhile(monkeypatch, world, _fail(state))
    state._unconfirmed = {state.draft_chat}
    state.draft_text = "Ya va"
    await _wa_send(state)
    assert state.banner == UNCONFIRMED_NOTICE


# --- emptying the box -------------------------------------------------------------------


@pytest.mark.parametrize("make", [_ig, _wa], ids=["instagram", "whatsapp"])
def test_emptying_the_box_drops_the_warning_of_its_chat_only(make: Any) -> None:
    state = make()
    key = state.draft_chat
    state._unconfirmed = {key: True, "other:chat": True} if make is _ig else {key, "other:chat"}
    state.set_draft_text("", "other:chat")  # a late keystroke of another chat
    state.set_draft_text("Algo", key)
    assert key in state._unconfirmed
    state.set_draft_text("  ", key)
    assert set(state._unconfirmed) == {"other:chat"}


def _with_photo(state: ConversationsState, monkeypatch: pytest.MonkeyPatch, media: Any) -> None:
    monkeypatch.setattr(ig_module.gateway(), "reply_media", media)
    state.attachment = AttachmentVM(
        object_key="t/x/a.jpg", media_type="image", content_type="image/jpeg", name="a.jpg"
    )


async def test_instagram_an_attachment_only_warning_survives_an_emptied_box(
    monkeypatch: pytest.MonkeyPatch, sent: Any
) -> None:
    state, _, _, _ = sent
    key = state.draft_chat

    def media(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("x")

    _with_photo(state, monkeypatch, media)
    state.draft_text = ""
    await _send(state)
    assert key in state._unconfirmed
    state.set_draft_text("Algo", key)
    state.set_draft_text("", key)
    assert key in state._unconfirmed


async def test_instagram_a_photo_queued_and_a_text_refused_is_remembered(
    monkeypatch: pytest.MonkeyPatch, sent: Any
) -> None:
    state, _, _, meanwhile = sent
    queued: list[int] = []
    _with_photo(state, monkeypatch, lambda *a, **k: queued.append(1))
    meanwhile.append(_fail(state, error=ValueError))
    await _send(state)
    assert queued == [1] and state.draft_chat in state._unconfirmed
    assert state.banner == ig_module._REJECTED


# --- the toast owed to a phone ----------------------------------------------------------


def _said(events: list[Any]) -> int:
    """How many of `events` carry the owed toast (its text repeats inside one)."""
    return sum("Aviso pendiente" in str(e) for e in events)


async def test_instagram_load_accounts_and_refresh_toast_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install(monkeypatch, World())
    state = _ig()
    state.list_loaded_for = str(CONNECTION)
    for handler in (ConversationsState.load_accounts, ConversationsState.refresh):
        state._toast_due = "Aviso pendiente"
        assert _said(await _drain(handler.fn(state))) == 1
        assert _said(await _drain(handler.fn(state))) == 0


async def test_whatsapp_refresh_toasts_once(monkeypatch: pytest.MonkeyPatch) -> None:
    _no_read(monkeypatch)
    state = _wa()
    state._toast_due = "Aviso pendiente"
    handler = WhatsAppChatsState.refresh
    assert _said(await _drain(handler.fn(state))) == 1
    assert _said(await _drain(handler.fn(state))) == 0


@pytest.mark.parametrize("text", ["Algo", ""])
async def test_instagram_a_chat_gone_after_another_tap_toasts_only_with_text(
    monkeypatch: pytest.MonkeyPatch, text: str
) -> None:
    world = _install(monkeypatch, World())
    state = _ig()
    state.close_conversation()
    gone = "f2000000-0000-4000-8000-000025419953"
    if text:
        state._drafts = {chat_key(str(CONNECTION), gone): SavedDraft(text=text)}
    state._pending_open = gone

    def listing(*args: Any) -> None:
        state._pending_open = B  # tapped while the read was on its way
        raise ThreadNotFound("x")

    monkeypatch.setattr(world.gateway, "thread_listing", listing)
    events = await _drain(ConversationsState.open_by_id.fn(state))
    assert (CHAT_GONE_ELSEWHERE in str(events)) is bool(text)
    assert CHAT_GONE_UNSENT not in str(events)
    assert len(events) == bool(text) and state.banner == "" and state._drafts == {}


def test_the_caret_moves_only_with_a_mouse() -> None:
    script = show_restored_script(IG_REPLY_FIELD_ID)
    assert script.index("(pointer: fine)") < script.index("setSelectionRange")
    assert "had.focus({preventScroll: true})" in script


# --- a late «Enviar» for a message that is going or went --------------------------------


@pytest.mark.parametrize("make", [_ig, _wa], ids=["instagram", "whatsapp"])
async def test_a_late_enviar_says_nothing_of_a_message_going_or_gone(make: Any) -> None:
    state = make()
    send = (ConversationsState.send_reply if make is _ig else WhatsAppChatsState.send_message).fn
    other = "other:chat"
    state._sending_chat = other  # on its way
    assert await _drain(send(state, other)) == []
    state._sending_chat, state._sent_texts = "", {other: "Ya va"}  # went
    assert await _drain(send(state, other)) == []
    state._drafts = {other: SavedDraft(text="Lo siguiente")}  # written after it went
    assert enviar_refused(True) in str(await _drain(send(state, other)))


@pytest.mark.parametrize("fails", [False, True], ids=["goes", "fails"])
async def test_whatsapp_order_ready_keeps_the_warning_of_an_unconfirmed_message(
    monkeypatch: pytest.MonkeyPatch,
    chats: Any,  # noqa: F811
    fails: bool,
) -> None:
    world, state, _, _ = chats
    key = state.draft_chat
    state._unconfirmed = {key}
    state.banner = UNCONFIRMED_NOTICE
    state.order = dataclasses.replace(EMPTY_ORDER, present=True)
    taken: list[str] = []

    def order_ready(*args: Any, **kwargs: Any) -> None:
        taken.append(state._sending_chat)
        if fails:
            raise RuntimeError("x")

    monkeypatch.setattr(world.gateway, "send_order_ready", order_ready)
    await _drain(WhatsAppChatsState.send_order_ready.fn(state))
    assert taken == [""] and state._unconfirmed == {key}
    assert state.banner == (wa_module._ACTION_FAILED if fails else UNCONFIRMED_NOTICE)


@pytest.mark.parametrize("make", [_ig, _wa], ids=["instagram", "whatsapp"])
@pytest.mark.parametrize(("shown", "left"), [(UNCONFIRMED_NOTICE, ""), ("Otra", "Otra")])
def test_emptying_the_box_takes_the_warning_off_the_screen(
    make: Any, shown: str, left: str
) -> None:
    state = make()
    key = state.draft_chat
    state._unconfirmed = {key: True} if make is _ig else {key}
    state.banner = shown
    state.set_draft_text("", key)
    assert state.banner == left and key not in state._unconfirmed


@pytest.mark.parametrize("had_text", [True, False])
async def test_instagram_discarding_the_suggestion_takes_the_warning_with_it(
    monkeypatch: pytest.MonkeyPatch,
    had_text: bool,
) -> None:
    async def tenant(self: Any) -> None:
        return None

    monkeypatch.setattr(ConversationsState, "_tenant", tenant)
    state = _ig()
    key = state.draft_chat
    state._unconfirmed = {key: had_text}
    state.banner, state.draft_text = UNCONFIRMED_NOTICE, "Hola"
    await ConversationsState.discard_suggestion.fn(state)
    assert (state.banner == "") is had_text and (key in state._unconfirmed) is not had_text


# --- a staged file that never left ------------------------------------------------------


def _photo() -> AttachmentVM:
    return AttachmentVM(
        object_key="t/x/a.jpg", media_type="image", content_type="image/jpeg", name="a.jpg"
    )


async def test_instagram_a_late_enviar_says_the_photo_did_not_go(sent: Any) -> None:
    state, thread, keys, _ = sent
    typed_in = state.draft_chat
    await _send(state)  # "Ya va" goes
    state.attachment = _photo()
    state._open(B)  # the photo is dropped
    events = await _drain(ConversationsState.send_reply.fn(state, typed_in))
    assert len(events) == 1 and ENVIAR_OTHER_CHAT in str(events) and len(keys) == 1
    assert "Tu texto" not in str(events)
    _back_to(state, thread)
    assert typed_in not in state._left_files
    state.reset()
    assert state._left_files == {}


@pytest.mark.parametrize("before", ["", "Ya va"], ids=["first", "after a text"])
async def test_instagram_a_photo_in_flight_stays_silent(
    monkeypatch: pytest.MonkeyPatch, sent: Any, before: str
) -> None:
    state, _, _, _ = sent
    typed_in = state.draft_chat
    state._sent_texts = {typed_in: before} if before else {}
    during: list[Any] = []

    def media(*args: Any, **kwargs: Any) -> None:
        state._open(B)
        quiet = ConversationsState.send_reply.fn(state, typed_in)
        during.append(asyncio.run(_drain(quiet)))  # this runs in a thread

    _with_photo(state, monkeypatch, media)
    state.draft_text = ""
    await _send(state)
    assert during == [[]] and state._left_files == {typed_in: ""}
    assert await _drain(ConversationsState.send_reply.fn(state, typed_in)) == []


def test_instagram_reset_forgets_the_files_left_behind() -> None:
    state = _ig()
    state.attachment = _photo()
    state._open(B)
    assert state._left_files
    state.reset()
    assert state._left_files == {}


# -- «Sin enviar: …» on the rows of «Por responder» -------------------------------------


def test_the_preview_is_one_short_line_per_thread() -> None:
    long = SavedDraft(text="palabra " * 40)
    lines = preview_lines(
        {
            chat_key(MINE, A): SavedDraft(text="  Sí,\n\n tenemos \t hoy "),
            chat_key(SECOND, B): long,
        }
    )
    assert lines[A] == "Sí, tenemos hoy"
    assert lines[B].endswith("…") and len(lines[B]) <= PREVIEW_MAX
    assert preview_lines({}) == {}


@pytest.mark.parametrize("make", [_ig, _wa], ids=["instagram", "whatsapp"])
def test_the_rows_preview_follows_the_saved_texts(make: Any) -> None:
    """A cached var over a backend-only dict: it must be recomputed, never stale."""
    state = make()
    computed = type(state).computed_vars["unsent_previews"]
    assert computed._cache
    assert "_drafts" in computed._deps(objclass=type(state))[state.get_full_name()]
    assert state.unsent_previews == {}
    state.draft_text = "Sí, tenemos"
    assert state.unsent_previews == {}  # the open chat's text is in the box

    state._change_chat(state.draft_chat.partition(":")[0], B)
    assert state.unsent_previews == {A: "Sí, tenemos"}
    state._change_chat(state.draft_chat.partition(":")[0], A)  # reopened: in the box
    assert state.unsent_previews == {}

    state._change_chat(state.draft_chat.partition(":")[0], B)
    key = chat_key(state.draft_chat.partition(":")[0], A)
    state.set_draft_text("Otra cosa", key)
    assert state.unsent_previews == {A: "Otra cosa"}
    state.set_draft_text("", key)  # erased
    assert state.unsent_previews == {}

    state.set_draft_text("Por enviar", key)
    assert state.unsent_previews == {A: "Por enviar"}
    state._drafts = without_sent(state._drafts, key, "Por enviar")  # sent
    assert state.unsent_previews == {}

    state.set_draft_text("De un chat que ya no existe", key)
    assert state.unsent_previews
    state._forget_chat(key)
    assert state.unsent_previews == {}

    state.draft_text = "Antes de salir"
    state._change_chat(state.draft_chat.partition(":")[0], A)
    assert state.unsent_previews
    state.reset()  # logout, business switch
    assert state.unsent_previews == {}


def _left_unsent(make: Any, text: str = "Sí, tenemos") -> tuple[Any, str]:
    """A chat A holding `text` with B on screen; returns the state and A's key."""
    state = make()
    account = state.draft_chat.partition(":")[0]
    state.draft_text = text
    state._change_chat(account, B)
    return state, chat_key(account, A)


@pytest.mark.parametrize("make", [_ig, _wa], ids=["instagram", "whatsapp"])
def test_an_unconfirmed_or_in_flight_reply_is_not_called_unsent(make: Any) -> None:
    """Both are backend vars: the cached value must follow each of them."""
    state, key = _left_unsent(make)
    computed = type(state).computed_vars["unsent_previews"]
    deps = computed._deps(objclass=type(state))[state.get_full_name()]
    assert {"_drafts", "_unconfirmed", "sending", "_sending_chat"} <= deps
    assert state.unsent_previews == {A: "Sí, tenemos"}

    state.sending = True
    assert state.unsent_previews == {A: "Sí, tenemos"}  # another send, not this chat's
    state._sending_chat = key
    assert state.unsent_previews == {}
    state.sending = False
    assert state.unsent_previews == {A: "Sí, tenemos"}
    state.sending = True
    assert state.unsent_previews == {}
    state._sending_chat = ""
    assert state.unsent_previews == {A: "Sí, tenemos"}

    if make is _ig:
        state._mark_unconfirmed(key, "Sí, tenemos")
    else:
        state._mark_unconfirmed(key)
    assert state.unsent_previews == {}
    state._forget_chat(key)  # the mark goes with the chat
    assert not state._unconfirmed


@pytest.mark.parametrize("make", [_ig, _wa], ids=["instagram", "whatsapp"])
def test_the_text_of_a_closed_window_is_kept_for_when_it_reopens(make: Any) -> None:
    """The closed composer neither shows nor erases it: only the row hides it."""
    state, _ = _left_unsent(make)
    account = state.draft_chat.partition(":")[0]
    for window_open in (False, True):
        state._change_chat(account, A)
        if make is _ig:
            state.rows = [dataclasses.replace(r, window_open=window_open) for r in state.rows]
        else:
            state.thread_row = dataclasses.replace(EMPTY_THREAD, thread_id=A)
            state.thread_row = dataclasses.replace(state.thread_row, window_open=window_open)
        assert state.open_thread.window_open is window_open
        assert state.draft_text == "Sí, tenemos"
        state._change_chat(account, B)
        assert state.unsent_previews == {A: "Sí, tenemos"}
