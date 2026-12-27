"""Tabs opened before Reflex 0.12 keep their login (m-25419925)."""

from __future__ import annotations

import logging
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from reflex.app import EventNamespace
from reflex.utils import prerequisites
from reflex_base import session as reflex_session
from reflex_base.session import SessionToken, SessionTokenManager, is_client_token
from reflex_base.utils.exceptions import SessionAuthorizationError

from . import legacy_tokens
from .state_keepalive import forget_tab, root_state_file


@pytest.fixture(autouse=True)
def states(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    monkeypatch.setattr(prerequisites, "get_states_dir", lambda: tmp_path)
    monkeypatch.delenv("REFLEX_SESSION_TOKEN_MODE", raising=False)
    assert legacy_tokens.install()
    return tmp_path


@pytest.fixture
def manager() -> SessionTokenManager:
    return SessionTokenManager("Qualify", secrets=(b"k" * 32,))


def _saved_tab() -> str:
    token = str(uuid.uuid4())
    root_state_file(token).write_bytes(b"x")
    return token


def test_a_saved_tab_keeps_its_token_in_any_later_request(manager: SessionTokenManager) -> None:
    token = _saved_tab()
    session = manager.create()
    assert manager.client_token_for(session, token) == token
    reflex_session.authorize(session, token)  # does not raise
    # the session endpoint and an upload read the session again from the cookie
    again = manager.decode(manager.encode(session))
    assert again is not None and manager.client_token_for(again, token) == token


def test_a_uuid_nobody_saved_opens_nothing(manager: SessionTokenManager) -> None:
    token = str(uuid.uuid4())
    session = manager.create()
    assert is_client_token(manager.client_token_for(session, token))
    with pytest.raises(SessionAuthorizationError):
        reflex_session.authorize(session, token)


def test_a_token_of_another_session_is_still_refused(manager: SessionTokenManager) -> None:
    """Only UUIDs: the tokens of 0.12 are never opened from another browser."""
    token = manager.create_client_token(manager.create())
    root_state_file(token).write_bytes(b"x")
    assert manager.client_token_for(manager.create(), token) != token


def test_after_a_logout_the_old_token_opens_nothing_in_a_new_connection(
    manager: SessionTokenManager,
) -> None:
    token = _saved_tab()
    open_tab = manager.create()
    assert open_tab.authorizes(token)
    assert forget_tab(token) == 1
    assert open_tab.authorizes(token), "the open tab must reach its own login screen"
    assert not manager.create().authorizes(token)


@pytest.mark.parametrize(
    "token", ["", "../../etc/passwd", "reflex-shared/x", str(uuid.uuid4()).upper()]
)
def test_what_is_not_a_uuid_never_reaches_the_disk(
    token: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(legacy_tokens, "root_state_file", lambda _token: pytest.fail("read"))
    assert legacy_tokens.is_saved_legacy_token(token) is False


def _environ(token: str) -> dict[str, Any]:
    return {"QUERY_STRING": f"token={token}&EIO=4&transport=websocket"}


def test_a_page_compiled_with_0_10_is_read_from_the_address() -> None:
    token = _saved_tab()
    assert legacy_tokens.token_of_old_page(_environ(token), {"event": {}}) == token
    # a page of 0.12 always says its token, even when it has none
    assert legacy_tokens.token_of_old_page(_environ(token), {"token": ""}) == ""
    assert legacy_tokens.token_of_old_page(_environ(str(uuid.uuid4())), {}) == ""
    assert legacy_tokens.token_of_old_page({}, None) == ""


@pytest.mark.asyncio
async def test_the_socket_of_an_old_page_is_linked_to_its_own_token(
    manager: SessionTokenManager,
) -> None:
    """Through Reflex's own `on_connect`: no `new_token`, which would sign the tab out."""
    token = _saved_tab()
    app = SimpleNamespace(_state=None, _session_token_manager=manager, _event_processor=None)
    namespace = EventNamespace("/_event", app)  # type: ignore[arg-type]
    app.sio = SimpleNamespace(manager=SimpleNamespace(is_connected=lambda *_args: True))
    sent: list[str] = []

    async def emit(event: str, *_args: object, **_kwargs: object) -> None:
        sent.append(event)

    namespace.emit = emit  # type: ignore[method-assign]
    await namespace.on_connect("sid-1", _environ(token), {})
    assert namespace.sid_to_token == {"sid-1": token}
    assert "new_token" not in sent


def test_an_unexpected_reflex_is_left_alone(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def changed(self: object, token: str, session: object) -> bool: ...

    monkeypatch.setattr(SessionToken, "authorizes", changed)
    with caplog.at_level(logging.WARNING):
        assert legacy_tokens.install() is False
    assert SessionToken.authorizes is changed
    assert "legacy tokens: not installed" in caplog.text
