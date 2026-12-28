"""In Instagram chats of «Por responder», something meant for chat A never lands in chat B:
a late ❤️ tap, and a reply or ❤️ that fails after the owner moved to another chat.

Offline: the gateway is the recorder of `test_reply_box_guards`."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from typing import Any

import pytest
from qualify_api.auth.business import NOT_A_MEMBER_MESSAGE, NotAMember
from qualify_api.inbox.dispatch import WindowClosed

from . import conversations_state as ig_module
from .chat_drafts import chat_key
from .conversations_state import ConversationsState
from .conversations_vm import EMPTY_ATTACHMENT, NO_INBOUND_NOTICE, WINDOW_CLOSED_NOTICE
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
            "Tu mensaje a @ana no se envió: "
            + NOT_A_MEMBER_MESSAGE[0].lower()
            + NOT_A_MEMBER_MESSAGE[1:],
        ),
        (
            ValueError("x"),
            lambda: ig_module._REJECTED,
            "Tu mensaje a @ana no se envió: Instagram no acepta ese mensaje tal como estaba. "
            "Tu texto sigue en ese chat.",
        ),
        (
            WindowClosed("dm", None),
            lambda: ig_module.WINDOW_CLOSED_NEUTRAL,
            "Tu mensaje a @ana no se envió: ya no se puede responder a esta conversación.",
        ),
        (
            RuntimeError("x"),
            lambda: ig_module._ACTION_FAILED,
            "No pudimos confirmar tu mensaje a @ana. Revisa ese chat antes de enviarlo de nuevo.",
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
            "Tu corazón a @ana no se envió: ",
        ),
        (
            ig_module.SQLAlchemyError("x"),
            lambda: ig_module._ACTION_FAILED,
            "No pudimos confirmar tu corazón a @ana. Revisa ese chat",
        ),
        (
            ValueError("x"),
            lambda: ig_module._ACTION_FAILED,
            "Tu corazón a @ana no se envió. Vuelve a ese chat y envíalo de nuevo.",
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
        assert f"Tu {subject} a @ana no se envió: {reason}" in said
        assert state.banner == ""

        state = _open_a()
        _fail(recorder, state, WindowClosed("dm", None), None, door=door)
        await _drain(handler(state, A))
        assert state.banner == cause


async def test_a_file_alone_is_called_your_file(recorder: Recorder) -> None:
    state = _open_a(text="", file=True)
    _fail(recorder, state, ValueError("x"), (CONN, OTHER), door="reply_media")
    events = await _drain(send(state, A))
    assert "Tu archivo a @ana no se envió: Instagram no acepta" in _one_toast(events)
    assert "texto sigue" not in _one_toast(events)


async def test_a_refusal_after_the_file_went_is_never_called_not_sent(recorder: Recorder) -> None:
    state = _open_a(file=True)
    recorder.reply_media = lambda *args, **kwargs: None  # type: ignore[attr-defined]
    _fail(recorder, state, ValueError("x"), (CONN, OTHER))
    events = await _drain(send(state, A))
    assert "No pudimos confirmar tu mensaje a @ana." in _one_toast(events)
    assert state.banner != UNCONFIRMED_NOTICE and state._unconfirmed[A] is True


async def test_the_same_thread_id_under_another_account_is_another_chat(
    recorder: Recorder,
) -> None:
    state = _open_a()
    _fail(recorder, state, ValueError("x"), (CONN_B, THREAD))
    events = await _drain(send(state, A))
    assert state.banner == ""
    assert "@ana" in _one_toast(events)

    state = _open_a()
    state._change_chat(CONN_B, THREAD)
    await _drain(heart(state, A))
    assert not recorder.calls
