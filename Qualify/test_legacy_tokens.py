"""Tabs opened before Reflex 0.12 keep their login (m-25419925)."""

from __future__ import annotations

import asyncio
import logging
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
import reflex as rx
from reflex.app import EventNamespace
from reflex.istate.manager.memory import StateManagerMemory
from reflex.session_middleware import SessionMiddleware
from reflex.utils import prerequisites
from reflex_base import session as reflex_session
from reflex_base.registry import RegistrationContext
from reflex_base.session import SessionToken, SessionTokenManager, is_client_token
from reflex_base.utils.exceptions import SessionAuthorizationError
from reflex_base.utils.format import format_event_handler
from reflex_components_core.core import _upload
from starlette.applications import Starlette

from . import legacy_tokens
from .state_keepalive import forget_tab, root_state_file


class LegacyUploadState(rx.State):
    names: list[str] = []

    @rx.event
    async def receive(self, files: list[rx.UploadFile]) -> None:
        self.names = [f"{file.name}:{len(await file.read())}" for file in files]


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


def _upload_without_a_cookie(token: str) -> httpx.Response:
    """A file sent as a page of 0.10 sends it, through Reflex's own route and middleware."""

    async def send() -> httpx.Response:
        RegistrationContext.set(RegistrationContext.get().fork())  # one app per context
        app = rx.App()
        app._state_manager = StateManagerMemory()
        api = Starlette()
        api.add_route("/_upload", _upload.upload(app), methods=["POST"])
        served = SessionMiddleware(api, manager=app._session_token_manager)
        handler = format_event_handler(LegacyUploadState.event_handlers["receive"])
        async with app._setup_event_processor():
            transport = httpx.ASGITransport(app=served)
            async with httpx.AsyncClient(transport=transport, base_url="http://app.test") as client:
                return await client.post(
                    "/_upload",
                    headers={"Reflex-Client-Token": token, "Reflex-Event-Handler": handler},
                    files={"files": ("menu.png", b"12345")},
                )

    return asyncio.run(send())


def test_an_old_page_still_uploads_without_a_cookie() -> None:
    response = _upload_without_a_cookie(_saved_tab())
    assert response.status_code == 200
    assert "menu.png:5" in response.text, "the handler ran on the state of the tab"
    assert "set-cookie" not in response.headers


def test_an_upload_without_a_cookie_opens_nothing_else(
    manager: SessionTokenManager,
) -> None:
    of_0_12 = manager.create_client_token(manager.create())
    root_state_file(of_0_12).write_bytes(b"x")
    for token in (str(uuid.uuid4()), of_0_12, "../../etc/passwd"):
        assert _upload_without_a_cookie(token).status_code == 403


def test_the_session_of_an_old_upload_owns_only_its_token() -> None:
    session = legacy_tokens.session_of_old_page(_saved_tab())
    assert session is not None and not session.authorizes(str(uuid.uuid4()))


def test_an_unexpected_reflex_is_left_alone(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def changed(self: object, token: str, session: object) -> bool: ...

    monkeypatch.setattr(SessionToken, "authorizes", changed)
    with caplog.at_level(logging.WARNING):
        assert legacy_tokens.install() is False
    assert SessionToken.authorizes is changed
    assert "legacy tokens: not installed" in caplog.text
