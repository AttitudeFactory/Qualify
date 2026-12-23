"""m-25389777, on the database: the style message of Inicio waits for a finished brand, its
button leaves it due, and «Entendido» closes it for good."""

from __future__ import annotations

from typing import Any

import pytest

from packages.api.tests.test_brand_style_invite_db import TENANT_C, _business, _material
from packages.api.tests.test_campaigns_db import _approved_post

from . import brand_style_choice_provider as choice
from . import home_provider as provider
from .auth_state import AuthState
from .home_state import HomeState

pytestmark = pytest.mark.db


async def test_the_message_waits_for_the_brand_and_only_entendido_closes_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("QUALIFY_BRAND_STYLE", "on")
    brand, _, conn = _business()
    _material(monkeypatch)
    _approved_post(TENANT_C, brand, conn)
    for module in (provider, choice):
        monkeypatch.setattr(module, "default_brand_id", lambda _t: brand)
    auth = AuthState()
    auth.session_tenant_id = str(TENANT_C)

    async def get_state(_self: Any, _cls: type) -> AuthState:
        return auth

    monkeypatch.setattr(HomeState, "get_state", get_state)
    state = HomeState()

    def shown(*, done: bool = True) -> bool:
        return provider.load_home(TENANT_C, brand_done=done).invite is not None

    assert not shown(done=False)
    assert shown()
    state.invite_href = "/brand/kit?seccion=brandboard"
    HomeState.answer_invite.fn(state)
    assert shown()
    _ = [e async for e in HomeState.dismiss_invite.fn(state)]
    assert not shown()
