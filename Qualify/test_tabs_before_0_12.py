"""Tabs opened before Reflex 0.12 log in again (m-25419925): the random UUID that was their
token opens nothing now, even while the state it named is still on disk, and the page they
still show is loaded again on the way to the login."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import reflex as rx
from reflex.app import EventNamespace
from reflex.istate.manager.memory import StateManagerMemory
from reflex.session_middleware import SessionMiddleware
from reflex.utils import prerequisites
from reflex_base.registry import RegistrationContext
from reflex_base.session import SessionTokenManager, is_client_token
from reflex_components_core.core import _upload
from starlette.applications import Starlette

from .business_switch import reload_old_page_script
from .Qualify import app as qualify_app
from .state_keepalive import root_state_file


@pytest.fixture
def old_token(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> str:
    """The token of a tab of 0.10 whose state is still saved."""
    monkeypatch.setattr(prerequisites, "get_states_dir", lambda: tmp_path)
    monkeypatch.delenv("REFLEX_SESSION_TOKEN_MODE", raising=False)
    token = str(uuid.uuid4())
    root_state_file(token).write_bytes(b"x")
    return token


def _request(send: Callable[[httpx.AsyncClient], Awaitable[httpx.Response]]) -> httpx.Response:
    """One request without a cookie, through Reflex's own routes and middleware."""

    async def run() -> httpx.Response:
        RegistrationContext.set(RegistrationContext.get().fork())  # one app per context
        app = rx.App()
        app._state_manager = StateManagerMemory()
        api = Starlette()
        api.add_route("/_upload", _upload.upload(app), methods=["POST"])
        api.add_route("/_reflex/session", app._issue_session, methods=["POST"])
        served = SessionMiddleware(api, manager=app._session_token_manager)
        async with app._setup_event_processor():
            transport = httpx.ASGITransport(app=served)
            async with httpx.AsyncClient(transport=transport, base_url="http://app.test") as client:
                return await send(client)

    return asyncio.run(run())


@pytest.mark.asyncio
@pytest.mark.parametrize("in_auth", [False, True])
async def test_the_websocket_gives_an_old_token_a_new_empty_state(
    old_token: str, in_auth: bool
) -> None:
    manager = SessionTokenManager("Qualify", secrets=(b"k" * 32,))
    app = SimpleNamespace(_state=None, _session_token_manager=manager, _event_processor=None)
    namespace = EventNamespace("/_event", app)  # type: ignore[arg-type]
    app.sio = SimpleNamespace(manager=SimpleNamespace(is_connected=lambda *_args: True))
    sent: dict[str, object] = {}

    async def emit(event: str, data: object = None, **_kwargs: object) -> None:
        sent[event] = data

    namespace.emit = emit  # type: ignore[method-assign]
    environ = {"QUERY_STRING": f"token={old_token}&EIO=4&transport=websocket"}
    await namespace.on_connect("sid-1", environ, {"token": old_token} if in_auth else {})
    linked = namespace.sid_to_token["sid-1"]
    assert linked != old_token and is_client_token(linked)
    assert sent["new_token"] == linked


def test_an_upload_with_an_old_token_is_refused(old_token: str) -> None:
    response = _request(
        lambda client: client.post(
            "/_upload",
            headers={"Reflex-Client-Token": old_token, "Reflex-Event-Handler": "any.handler"},
            files={"files": ("menu.png", b"12345")},
        )
    )
    assert response.status_code == 403


def test_the_session_endpoint_does_not_bind_an_old_token(old_token: str) -> None:
    response = _request(
        lambda client: client.post(
            "/_reflex/session",
            headers={"Reflex-Client-Token": old_token, "Origin": "http://app.test"},
            json={},
        )
    )
    assert response.status_code == 200
    assert is_client_token(response.json()["client_token"])


@pytest.mark.parametrize("route", ["login", "registro", "signup", "forgot", "brand/start"])
def test_the_screens_before_a_login_load_an_old_page_again(route: str) -> None:
    """Without it the login is made on a page that has no cookie: uploads fail and the next
    reconnect signs the client out."""
    events = qualify_app._unevaluated_pages[route].on_load
    assert "reload_old_page" in str(events)


_NODE = shutil.which("node")
_KEY_0_12 = "reflex:wss://app.example.com/_event:token"


def _run_script(kept: dict[str, str] | None, times: int = 1) -> dict[str, object]:
    """Run it `times` in a tab whose token is `now`; `kept` None = the storage is blocked."""
    assert _NODE is not None
    script = f"""
const kept = {json.dumps(kept)}; let reloads = 0;
const store = {{getItem: k => kept[k] ?? null, removeItem: k => {{ delete kept[k]; }}}};
const window = {{location: {{reload: () => {{ reloads++; }}}},
  get sessionStorage() {{ if (!kept) throw new Error("SecurityError"); return store; }}}};
for (let i = 0; i < {times}; i++) eval({json.dumps(reload_old_page_script("now"))});
console.log(JSON.stringify({{reloads, kept}}));
"""
    done = subprocess.run([_NODE, "-e", script], capture_output=True, text=True, check=True)
    assert done.stderr == ""
    return json.loads(done.stdout)


@pytest.mark.skipif(_NODE is None, reason="node is not installed")
@pytest.mark.parametrize(
    ("kept", "times", "reloads", "left"),
    [
        pytest.param({"token": "now"}, 1, 1, {}, id="page of 0.10"),
        pytest.param({"token": "now"}, 2, 1, {}, id="second run, no loop"),
        pytest.param(
            {"token": "now", _KEY_0_12: "older"}, 1, 1, {_KEY_0_12: "older"}, id="0.10, both keys"
        ),
        pytest.param(
            {"token": "old", _KEY_0_12: "now"}, 1, 0, {_KEY_0_12: "now"}, id="refreshed into 0.12"
        ),
        pytest.param({_KEY_0_12: "now"}, 1, 0, {_KEY_0_12: "now"}, id="new visitor"),
        pytest.param(None, 1, 0, None, id="blocked storage"),
    ],
)
def test_only_a_page_of_0_10_loads_again_and_once(
    kept: dict[str, str] | None, times: int, reloads: int, left: dict[str, str] | None
) -> None:
    assert _run_script(kept, times) == {"reloads": reloads, "kept": left}
