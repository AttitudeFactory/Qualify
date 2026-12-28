"""In Instagram chats of «Por responder», something meant for chat A never lands in chat B:
a late ❤️ tap, and a reply or ❤️ that fails after the owner moved to another chat.

Offline: the gateway is the recorder of `test_reply_box_guards`."""

from __future__ import annotations

import asyncio
import dataclasses
import threading
import time
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest
from qualify_api.auth.business import NOT_A_MEMBER_MESSAGE, NotAMember
from qualify_api.conversations.interactive import ERR_BUTTONS_EMPTY, InteractiveMessageError
from qualify_api.conversations.service import CapabilityUnavailable, ThreadNotFound
from qualify_api.inbox.channels import UnknownChannel as NotAnInboxChannel
from qualify_api.inbox.dispatch import ActionNotSupported, WindowClosed

from . import conversations_state as ig_module
from .chat_drafts import chat_key
from .conversations_page import _heart_button
from .conversations_state import ConversationsState
from .conversations_vm import (
    EMPTY_ATTACHMENT,
    NO_INBOUND_NOTICE,
    UNKNOWN_PERSON,
    WINDOW_CLOSED_NOTICE,
)
from .reply_box_vm import HEART_OTHER_CHAT, UNCONFIRMED_NOTICE
from .test_reply_box_guards import CONN, THREAD, Recorder, _drain, _ig, recorder

__all__ = ["recorder"]

OTHER = "20000000-0000-4000-8000-000000000009"
CONN_B = "20000000-0000-4000-8000-000000000008"
A = chat_key(CONN, THREAD)
send = ConversationsState.send_reply.fn
heart = ConversationsState.send_heart.fn


def _open_a(*, text: str = "hola", file: bool = False) -> ConversationsState:
    state = _ig()
    row = dataclasses.replace(state.rows[0], title="Ana", handle="@ana")
    state.rows = [row, dataclasses.replace(row, thread_id=OTHER, title="Beto", handle="@beto")]
    state.draft_text = text
    if file:
        state.attachment = dataclasses.replace(EMPTY_ATTACHMENT, object_key="k", media_type="image")
    return state


def _fail(
    recorder: Recorder,
    state: ConversationsState,
    error: BaseException,
    to: tuple[str, str] | None,
    door: str = "reply",
) -> None:
    """The gateway's `door` fails; with `to`, the owner opens that chat while it does."""

    def refuse(*args: Any, **kwargs: Any) -> Any:
        if to is not None:
            state._change_chat(*to)
        raise error

    setattr(recorder, door, refuse)


def _fail_hidden(
    recorder: Recorder, state: ConversationsState, error: type[Exception] = ValueError
) -> None:
    """The reply or ❤️ fails after the owner left the page."""

    def refuse(*args: Any, **kwargs: Any) -> None:
        state.leave_screen()
        raise error("x")

    recorder.reply = refuse  # type: ignore[method-assign]


def _one_toast(events: list[Any]) -> str:
    said = [str(event) for event in events if "toast" in str(event)]
    assert len(said) == 1, said
    return said[0]


async def test_a_late_heart_tap_queues_nothing_and_says_so(recorder: Recorder) -> None:
    state = _open_a()
    state._change_chat(CONN, OTHER)
    events = await _drain(heart(state, A))
    assert recorder.calls == [] and state.sending is False and state.banner == ""
    assert HEART_OTHER_CHAT in _one_toast(events)


async def test_a_heart_in_the_open_chat_still_goes(recorder: Recorder) -> None:
    state = _open_a()
    await _drain(heart(state, A))
    assert [name for name, _login in recorder.calls] == ["reply"]


@pytest.mark.parametrize(
    ("error", "banner", "said"),
    [
        (
            NotAMember(),
            lambda: NOT_A_MEMBER_MESSAGE,
            "Tu mensaje a Ana no se envió: "
            + NOT_A_MEMBER_MESSAGE[0].lower()
            + NOT_A_MEMBER_MESSAGE[1:],
        ),
        (
            ValueError("x"),
            lambda: ig_module._REJECTED,
            "Tu mensaje a Ana no se envió: Instagram no acepta ese mensaje tal como estaba. "
            "Tu texto sigue en ese chat.",
        ),
        (
            WindowClosed("dm", None),
            lambda: ig_module.WINDOW_CLOSED_NEUTRAL,
            "Tu mensaje a Ana no se envió: ya no se puede responder en ese chat.",
        ),
        (
            RuntimeError("x"),
            lambda: ig_module._ACTION_FAILED,
            "No pudimos confirmar tu mensaje a Ana. Revisa ese chat antes de enviarlo de nuevo.",
        ),
    ],
)
async def test_a_failed_reply_is_said_where_it_belongs(
    recorder: Recorder, error: BaseException, banner: Callable[[], str], said: str
) -> None:
    state = _open_a()
    _fail(recorder, state, error, (CONN, OTHER))
    events = await _drain(send(state, A))
    assert state.banner == "" and state.sending is False
    assert said in _one_toast(events)
    assert state._drafts[A].text == "hola"

    state = _open_a()
    _fail(recorder, state, error, None)
    events = await _drain(send(state, A))
    assert state.banner == banner()
    assert not [event for event in events if "toast" in str(event)]


@pytest.mark.parametrize(
    ("error", "banner", "said"),
    [
        (
            NotAMember(),
            lambda: NOT_A_MEMBER_MESSAGE,
            "Tu corazón a Ana no se envió: ",
        ),
        (
            ig_module.SQLAlchemyError("x"),
            lambda: ig_module._ACTION_FAILED,
            "No sabemos si tu corazón le llegó a Ana. Revisa ese chat antes de enviarlo de nuevo.",
        ),
        (
            ValueError("x"),
            lambda: ig_module._ACTION_FAILED,
            "Tu corazón a Ana no se envió. Vuelve a ese chat y envíalo de nuevo.",
        ),
    ],
)
async def test_a_failed_heart_is_said_where_it_belongs(
    recorder: Recorder, error: BaseException, banner: Callable[[], str], said: str
) -> None:
    state = _open_a()
    _fail(recorder, state, error, (CONN, OTHER))
    events = await _drain(heart(state, A))
    assert state.banner == "" and state.sending is False
    assert said in _one_toast(events)

    state = _open_a()
    _fail(recorder, state, error, None)
    events = await _drain(heart(state, A))
    assert state.banner == banner()
    assert not [event for event in events if "toast" in str(event)]


@pytest.mark.parametrize(
    ("cause", "reason"),
    [
        (WINDOW_CLOSED_NOTICE, "pasaron más de 24 horas desde su último mensaje."),
        (NO_INBOUND_NOTICE, "esa persona eliminó sus mensajes."),
    ],
)
async def test_a_closed_window_has_its_own_short_reason(
    recorder: Recorder, monkeypatch: pytest.MonkeyPatch, cause: str, reason: str
) -> None:
    async def closed(self: object, *args: Any) -> str:
        return cause

    monkeypatch.setattr(ConversationsState, "_window_closed_cause", closed)
    for handler, door, subject in ((send, "reply", "mensaje"), (heart, "reply", "corazón")):
        state = _open_a()
        _fail(recorder, state, WindowClosed("dm", None), (CONN, OTHER), door=door)
        said = _one_toast(await _drain(handler(state, A)))
        assert f"Tu {subject} a Ana no se envió: {reason}" in said
        assert state.banner == ""

        state = _open_a()
        _fail(recorder, state, WindowClosed("dm", None), None, door=door)
        await _drain(handler(state, A))
        assert state.banner == cause


async def test_a_file_alone_is_called_your_file(recorder: Recorder) -> None:
    state = _open_a(text="", file=True)
    _fail(recorder, state, ValueError("x"), (CONN, OTHER), door="reply_media")
    events = await _drain(send(state, A))
    assert "Tu archivo a Ana no se envió: Instagram no acepta" in _one_toast(events)
    assert "texto sigue" not in _one_toast(events)


async def test_a_refusal_after_the_file_went_is_never_called_not_sent(recorder: Recorder) -> None:
    state = _open_a(file=True)
    recorder.reply_media = lambda *args, **kwargs: None  # type: ignore[attr-defined]
    _fail(recorder, state, ValueError("x"), (CONN, OTHER))
    events = await _drain(send(state, A))
    assert "No pudimos confirmar tu mensaje a Ana." in _one_toast(events)
    assert state.banner != UNCONFIRMED_NOTICE and state._unconfirmed[A] is True


async def test_the_same_thread_id_under_another_account_is_another_chat(
    recorder: Recorder,
) -> None:
    state = _open_a()
    _fail(recorder, state, ValueError("x"), (CONN_B, THREAD))
    events = await _drain(send(state, A))
    assert state.banner == ""
    assert "Ana" in _one_toast(events)

    state = _open_a()
    state._change_chat(CONN_B, THREAD)
    await _drain(heart(state, A))
    assert not recorder.calls


async def test_a_late_heart_tap_is_quiet_while_that_heart_goes_out(recorder: Recorder) -> None:
    state = _open_a()
    started, release = threading.Event(), threading.Event()

    def slow(*args: Any, **kwargs: Any) -> None:
        started.set()
        release.wait(5)

    recorder.reply = slow  # type: ignore[method-assign]
    first = asyncio.create_task(_drain(heart(state, A)))
    await asyncio.to_thread(started.wait, 5)
    state._change_chat(CONN, OTHER)
    late = await _drain(heart(state, A))
    release.set()
    await first
    assert late == []


async def test_a_late_heart_tap_is_quiet_for_ten_seconds_after_it_went(
    recorder: Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = [100.0]
    monkeypatch.setattr(ig_module, "time", SimpleNamespace(monotonic=lambda: now[0]))
    state = _open_a()
    await _drain(heart(state, A))
    state._change_chat(CONN, OTHER)
    now[0] += 9
    assert await _drain(heart(state, A)) == []
    now[0] += 2
    assert HEART_OTHER_CHAT in _one_toast(await _drain(heart(state, A)))


async def test_a_failed_heart_or_a_text_in_flight_does_not_silence_the_late_tap(
    recorder: Recorder,
) -> None:
    state = _open_a()
    recorder.error = ValueError("x")
    await _drain(heart(state, A))
    state._change_chat(CONN, OTHER)
    state._sending_chat = A
    assert HEART_OTHER_CHAT in _one_toast(await _drain(heart(state, A)))


def test_the_late_heart_words_fit_the_list_alone() -> None:
    assert HEART_OTHER_CHAT == (
        "El corazón no se envió porque el chat cambió. Vuelve a ese chat y tócalo otra vez."
    )


@pytest.mark.parametrize("back", ["address", "row"])
@pytest.mark.parametrize(
    ("handler", "banner", "words"),
    [
        (send, lambda: ig_module._REJECTED, "Tu mensaje a Ana no se envió"),
        (heart, lambda: ig_module._ACTION_FAILED, "Tu corazón a Ana no se envió"),
    ],
)
async def test_a_failure_with_the_chat_hidden_is_a_toast_and_waits_there(
    recorder: Recorder,
    monkeypatch: pytest.MonkeyPatch,
    handler: Callable[..., Any],
    banner: Callable[[], str],
    words: str,
    back: str,
) -> None:
    async def read(self: object, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr(ConversationsState, "_read_conversation", read)
    state = _open_a()
    _fail_hidden(recorder, state)
    events = await _drain(handler(state, A))
    assert words in _one_toast(events)

    if back == "address":
        state.follow_address({"chat": THREAD})
    else:
        state._open(THREAD)
        state.conv_loaded_for = THREAD
        await _drain(ConversationsState.load_conversation.fn(state))
    assert state.has_open_thread and state.banner == banner()


@pytest.mark.parametrize("back", ["address", "row"])
@pytest.mark.parametrize(
    ("handler", "banner", "words"),
    [
        (send, lambda: UNCONFIRMED_NOTICE, "No pudimos confirmar tu mensaje a Ana"),
        (heart, lambda: ig_module._heart_in_doubt(""), "No sabemos si tu corazón le llegó a Ana"),
    ],
)
async def test_an_unknown_failure_with_the_chat_hidden_warns_not_to_repeat(
    recorder: Recorder,
    monkeypatch: pytest.MonkeyPatch,
    handler: Callable[..., Any],
    banner: Callable[[], str],
    words: str,
    back: str,
) -> None:
    async def read(self: object, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr(ConversationsState, "_read_conversation", read)
    state = _open_a()
    _fail_hidden(recorder, state, RuntimeError)
    assert words in _one_toast(await _drain(handler(state, A)))

    if back == "address":
        state.follow_address({"chat": THREAD})
    else:
        state._open(THREAD)
        state.conv_loaded_for = THREAD
        await _drain(ConversationsState.load_conversation.fn(state))
    assert state.has_open_thread
    assert (state.banner, state.banner_tone) == (banner(), "warn")

    # On screen, the banner is the usual one.
    state = _open_a()
    recorder.reply = Recorder.reply.__get__(recorder)  # type: ignore[method-assign]
    recorder.error = RuntimeError("x")
    await _drain(handler(state, A))
    assert (state.banner, state.banner_tone) == (ig_module._ACTION_FAILED, "error")


async def test_the_banner_of_a_hidden_chat_stays_out_of_the_next_one(recorder: Recorder) -> None:
    state = _open_a()
    _fail_hidden(recorder, state)
    await _drain(send(state, A))
    state._open(OTHER)
    assert state.open_thread_id == OTHER and state.banner == ""


async def test_an_earlier_unconfirmed_attempt_is_never_called_not_sent(
    recorder: Recorder,
) -> None:
    state = _open_a()
    state._unconfirmed = {A: True}
    _fail(recorder, state, ValueError("x"), (CONN, OTHER))
    events = await _drain(send(state, A))
    assert "No pudimos confirmar tu mensaje a Ana." in _one_toast(events)


@pytest.mark.parametrize(
    ("handler", "words"),
    [
        (send, "No pudimos confirmar tu mensaje. Revisa el chat antes de enviarlo de nuevo."),
        (heart, "No sabemos si tu corazón llegó. Revisa el chat antes de enviarlo de nuevo."),
    ],
)
async def test_a_chat_the_tab_forgot_gets_no_name_and_no_promise(
    recorder: Recorder, handler: Callable[..., Any], words: str
) -> None:
    state = _open_a()

    def refuse(*args: Any, **kwargs: Any) -> None:
        state._change_chat(CONN, OTHER)
        state._forget_chat(A)
        raise ValueError("x")

    recorder.reply = refuse  # type: ignore[method-assign]
    said = _one_toast(await _drain(handler(state, A)))
    assert words in said
    assert "Ana" not in said and "texto sigue" not in said and state.banner == ""


def _unavailable() -> CapabilityUnavailable:
    return CapabilityUnavailable(
        SimpleNamespace(capability="quick_replies", reason="", state_label="")
    )


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (ThreadNotFound("x"), "esa conversación ya no está disponible."),
        (NotAnInboxChannel("x"), ig_module._as_reason(ig_module._NO_SENDER)),
        (_unavailable(), "las respuestas rápidas no están disponibles todavía."),
        (
            InteractiveMessageError(ERR_BUTTONS_EMPTY),
            "agrega al menos un botón. Tu texto sigue en ese chat.",
        ),
    ],
)
async def test_the_other_reply_refusals(
    recorder: Recorder, error: BaseException, reason: str
) -> None:
    state = _open_a()
    _fail(recorder, state, error, (CONN, OTHER))
    said = _one_toast(await _drain(send(state, A)))
    assert f"Tu mensaje a Ana no se envió: {reason}" in said and state.banner == ""


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (ThreadNotFound("x"), "esa conversación ya no está disponible."),
        (NotAnInboxChannel("x"), ig_module._as_reason(ig_module._NO_SENDER)),
    ],
)
async def test_a_heart_gives_the_reply_reasons(
    recorder: Recorder, error: BaseException, reason: str
) -> None:
    state = _open_a()
    _fail(recorder, state, error, (CONN, OTHER))
    said = _one_toast(await _drain(heart(state, A)))
    assert f"Tu corazón a Ana no se envió: {reason}" in said

    state = _open_a()
    _fail(recorder, state, error, None)
    await _drain(heart(state, A))
    assert state.banner == ig_module._ACTION_FAILED


@pytest.mark.parametrize("missing", ["session", "user"])
async def test_no_session_or_user_is_said_with_the_other_chat_open(
    recorder: Recorder, monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    state = _open_a()

    async def nothing(self: object, *args: Any) -> None:
        return None

    async def nobody(self: object, tenant_id: object) -> None:
        state._change_chat(CONN, OTHER)

    if missing == "user":
        monkeypatch.setattr(ConversationsState, "_acting_user", nobody)
        reason = "no encontramos tu usuario en este negocio."
    else:
        original = ConversationsState._refuse

        async def switch_then(self: ConversationsState, *args: Any) -> Any:
            self._change_chat(CONN, OTHER)
            return await original(self, *args)

        monkeypatch.setattr(ConversationsState, "_tenant", nothing)
        monkeypatch.setattr(ConversationsState, "_refuse", switch_then)
        reason = "tu sesión se cerró. Vuelve a iniciar sesión."
    said = _one_toast(await _drain(send(state, A)))
    assert f"Tu mensaje a Ana no se envió: {reason}" in said and state.banner == ""
    assert not recorder.calls


def test_the_heart_button_sends_the_chat_it_was_drawn_for() -> None:
    nodes = [_heart_button()]
    clicks = []
    while nodes:
        node = nodes.pop()
        nodes.extend(getattr(node, "children", []))
        if click := getattr(node, "event_triggers", {}).get("on_click"):
            clicks.append(str(click))
    assert any("send_heart" in click and "draft_chat" in click for click in clicks), clicks


async def test_a_retry_after_a_text_in_doubt_is_never_called_not_sent(recorder: Recorder) -> None:
    state = _open_a()
    _fail(recorder, state, RuntimeError("x"), None)
    await _drain(send(state, A))
    assert state.banner == ig_module._ACTION_FAILED
    _fail(recorder, state, ValueError("x"), (CONN, OTHER))
    assert "No pudimos confirmar tu mensaje a Ana." in _one_toast(await _drain(send(state, A)))

    # Emptied and retyped: the same words are the same intent, still in doubt.
    state._change_chat(CONN, THREAD)
    state.set_draft_text("", A)
    state.set_draft_text("hola", A)
    _fail(recorder, state, ValueError("x"), (CONN, OTHER))
    assert "No pudimos confirmar tu mensaje a Ana." in _one_toast(await _drain(send(state, A)))

    # Other words are another message.
    state._change_chat(CONN, THREAD)
    state.set_draft_text("adiós", A)
    _fail(recorder, state, ValueError("x"), (CONN, OTHER))
    assert "Tu mensaje a Ana no se envió" in _one_toast(await _drain(send(state, A)))


async def test_a_heart_that_may_have_gone_keeps_the_late_tap_quiet(recorder: Recorder) -> None:
    state = _open_a()
    recorder.error = RuntimeError("x")
    await _drain(heart(state, A))
    state._change_chat(CONN, OTHER)
    assert await _drain(heart(state, A)) == []


@pytest.mark.parametrize("back", ["follow", "restore"])
async def test_the_hidden_chat_warns_again_when_its_address_returns(back: str) -> None:
    state = _open_a()
    state._unconfirmed = {A: True}
    state.leave_screen()
    params = {"chat": THREAD}
    if back == "follow":
        state.follow_address(params)
    else:
        state._entry_params, state._acted = params, False
        state.restore_address()
    assert state.has_open_thread and state.banner == UNCONFIRMED_NOTICE


async def test_a_heart_that_never_started_leaves_no_mark(
    recorder: Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(self: object) -> None:
        raise RuntimeError("x")

    state = _open_a()
    monkeypatch.setattr(ConversationsState, "_tenant", broken)
    with pytest.raises(RuntimeError):
        await _drain(heart(state, A))
    state._change_chat(CONN, OTHER)
    assert HEART_OTHER_CHAT in _one_toast(await _drain(heart(state, A)))


async def test_a_heart_time_from_the_future_is_ignored(recorder: Recorder) -> None:
    state = _open_a()
    state._change_chat(CONN, OTHER)
    state._hearts = {A: time.monotonic() + 1000}
    assert HEART_OTHER_CHAT in _one_toast(await _drain(heart(state, A)))


ATTACH_AGAIN = " Revisa si hay que adjuntar el archivo otra vez."


@pytest.mark.parametrize(
    ("text", "door", "error", "words"),
    [
        (
            "hola",
            "reply_media",
            ValueError("x"),
            "Tu mensaje a Ana no se envió: Instagram no acepta ese mensaje tal como estaba. "
            "Tu texto sigue en ese chat." + ATTACH_AGAIN,
        ),
        (
            "",
            "reply_media",
            ValueError("x"),
            "Tu archivo a Ana no se envió: Instagram no acepta ese mensaje tal como estaba."
            + ATTACH_AGAIN,
        ),
        (
            "",
            "reply_media",
            ActionNotSupported("dm", "reply"),
            "Tu archivo a Ana no se envió. Vuelve a ese chat y envíalo de nuevo." + ATTACH_AGAIN,
        ),
        ("hola", "reply_media", WindowClosed("dm", None), None),
        ("hola", "reply_media", ThreadNotFound("x"), None),
        ("hola", "reply_media", NotAMember(), None),
        ("", "reply_media", RuntimeError("x"), None),
    ],
)
async def test_a_refused_file_asks_to_attach_it_again_only_when_resending_helps(
    recorder: Recorder, text: str, door: str, error: BaseException, words: str | None
) -> None:
    state = _open_a(text=text, file=True)
    _fail(recorder, state, error, (CONN, OTHER), door=door)
    said = _one_toast(await _drain(send(state, A)))
    if words is None:
        assert "adjuntar" not in said
    else:
        assert words in said


def test_the_contact_is_named_as_the_list_does() -> None:
    state = _open_a()
    assert state._contact_name() == "Ana"
    state.rows = [dataclasses.replace(state.rows[0], title="", handle="@ana")]
    assert state._contact_name() == "@ana"
    state.rows = [dataclasses.replace(state.rows[0], title=UNKNOWN_PERSON, handle="")]
    assert state._contact_name() == ""


@pytest.mark.parametrize("handler", [send, heart])
async def test_no_user_says_what_to_do_and_stays_longer(
    recorder: Recorder, monkeypatch: pytest.MonkeyPatch, handler: Callable[..., Any]
) -> None:
    state = _open_a()

    async def nobody(self: object, tenant_id: object) -> None:
        state._change_chat(CONN, OTHER)

    monkeypatch.setattr(ConversationsState, "_acting_user", nobody)
    said = _one_toast(await _drain(handler(state, A)))
    assert "en este negocio. Pide al equipo de Qualify que lo revise." in said
    assert str(2 * ig_module._TOAST_MS) in said


async def test_the_late_heart_notice_stays_longer(recorder: Recorder) -> None:
    state = _open_a()
    state._change_chat(CONN, OTHER)
    assert str(2 * ig_module._TOAST_MS) in _one_toast(await _drain(heart(state, A)))


def _close(state: ConversationsState) -> None:
    """«Atrás» or a menu section, then an address that asks for no chat."""
    state.leave_screen()
    state.follow_address({})
    state.restore_address()
    assert state.open_thread_id == ""


async def _reopen(state: ConversationsState, thread_id: str = THREAD) -> None:
    state._open(thread_id)
    state.conv_loaded_for = thread_id
    await _drain(ConversationsState.load_conversation.fn(state))


@pytest.fixture
def no_read(monkeypatch: pytest.MonkeyPatch) -> None:
    async def read(self: object, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr(ConversationsState, "_read_conversation", read)


async def _fail_off_screen(recorder: Recorder, state: ConversationsState, closed: str) -> None:
    """A text reply fails for an unknown reason; the chat closes before or after it."""

    def refuse(*args: Any, **kwargs: Any) -> None:
        state.leave_screen()
        if closed == "before":
            _close(state)
        raise RuntimeError("x")

    recorder.reply = refuse  # type: ignore[method-assign]
    await _drain(send(state, A))
    if closed == "after":
        _close(state)


@pytest.mark.parametrize("closed", ["before", "after"])
@pytest.mark.parametrize("between", [False, True])
async def test_a_text_in_doubt_warns_when_its_closed_chat_is_opened_again(
    recorder: Recorder, no_read: None, closed: str, between: bool
) -> None:
    state = _open_a()
    await _fail_off_screen(recorder, state, closed)
    if between:
        await _reopen(state, OTHER)
        assert state.banner == ""
    await _reopen(state)
    assert (state.banner, state.banner_tone) == (UNCONFIRMED_NOTICE, "warn")
    assert state.draft_text == "hola"


@pytest.mark.parametrize("cleared_by", ["send", "empty box", "forgotten"])
async def test_the_doubt_warning_is_cleared(
    recorder: Recorder, no_read: None, cleared_by: str
) -> None:
    state = _open_a()
    await _fail_off_screen(recorder, state, "after")
    await _reopen(state)
    assert state.banner == UNCONFIRMED_NOTICE

    if cleared_by == "send":
        recorder.reply = Recorder.reply.__get__(recorder)  # type: ignore[method-assign]
        await _drain(send(state, A))
    elif cleared_by == "empty box":
        state.set_draft_text("", A)
    else:
        state._forget_chat(A)
    _close(state)
    await _reopen(state)
    assert state.banner == ""
