"""m-25249767: «Tus redes» in the new style — failed loads offer a way out, Pinterest never
shows a failed load as «Sin conectar», and its disconnect asks first."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy.exc import SQLAlchemyError

from . import pinterest_provider as provider
from . import tiktok_state
from .connections_page import _connections_body
from .pinterest_state import PinterestState
from .pinterest_ui import pinterest_connection_card
from .tiktok_state import TikTokConnectionsState
from .tiktok_ui import tiktok_section


def test_each_failed_load_offers_its_own_retry() -> None:
    for component, event in (
        (_connections_body(), "connections_state.load_connections"),
        (tiktok_section(), "tik_tok_connections_state.load"),
        (pinterest_connection_card(), "pinterest_state.load"),
    ):
        rendered = str(component.render())
        assert "Reintentar" in rendered
        assert f'{event}"' in rendered, rendered[:3000]


def test_pinterest_disconnect_is_behind_a_dialog() -> None:
    rendered = str(pinterest_connection_card().render())
    assert "AlertDialog" in rendered and "Desconectar Pinterest?" in rendered


class _Proxy:
    """Just enough of the state proxy: `async with` and `get_state`."""

    def __init__(self, state: PinterestState, auth: SimpleNamespace) -> None:
        object.__setattr__(self, "state", state)
        object.__setattr__(self, "auth", auth)

    async def __aenter__(self) -> _Proxy:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def get_state(self, _cls: type) -> SimpleNamespace:
        return self.auth

    def __getattr__(self, name: str) -> object:
        value = getattr(self.state, name)
        if callable(value) and getattr(value, "__self__", None) is self.state:
            return lambda *a, **k: value.__func__(self, *a, **k)
        return value

    def __setattr__(self, name: str, value: object) -> None:
        setattr(self.state, name, value)


TENANT = "00000000-0000-0000-0000-0000000000a1"


def _proxy(monkeypatch: pytest.MonkeyPatch, account: object) -> tuple[PinterestState, _Proxy]:
    state = PinterestState()
    state._owner = TENANT
    state.__dict__["router"] = SimpleNamespace(url=SimpleNamespace(query_parameters={}))
    monkeypatch.setattr(provider, "configured", lambda: True)
    monkeypatch.setattr(provider, "account", account)
    return state, _Proxy(state, SimpleNamespace(session_tenant_id=TENANT))


@pytest.mark.asyncio
async def test_failed_load_sets_load_failed_and_a_good_one_clears_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(*_: object) -> object:
        raise RuntimeError("down")

    state, proxy = _proxy(monkeypatch, boom)
    await PinterestState.load.fn(proxy)
    assert state.load_failed and state.error and not state.loading

    monkeypatch.setattr(provider, "account", lambda *_: ("ana", "active"))
    await PinterestState.load.fn(proxy)
    assert not state.load_failed and not state.error and state.connected


@pytest.mark.asyncio
async def test_a_stale_reconnect_does_not_hide_a_failed_load(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(*_: object) -> object:
        raise RuntimeError("down")

    state, proxy = _proxy(monkeypatch, boom)
    state.status = "reconnect"  # left by the last good read
    await PinterestState.load.fn(proxy)
    assert state.load_failed and state.error


@pytest.mark.asyncio
async def test_a_first_visit_shows_the_tiktok_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_: object) -> object:
        raise SQLAlchemyError("down")

    monkeypatch.setattr(tiktok_state, "tiktok_available", lambda: True)
    monkeypatch.setattr(tiktok_state, "tiktok_accounts", boom)
    state = TikTokConnectionsState()
    await TikTokConnectionsState.load.fn(_Proxy(state, SimpleNamespace(session_tenant_id=TENANT)))
    assert state.load_error and state.show_section
