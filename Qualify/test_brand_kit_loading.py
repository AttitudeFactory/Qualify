"""m-25389305: «Tu marca» (`/brand/kit`) must never stay loading. Its reads are background
events, which skip the queue the page's ordinary handlers wait in: one listed in `on_load`
after `BrandEditState.restart` can still finish before it, and `restart` would then clear the
flag that nothing sets again. Offline: no database, no browser."""

from __future__ import annotations

import asyncio
import logging
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy.exc import OperationalError

from . import brand_finish
from . import creative_state as creative
from . import creative_wizard_pages as wiz
from .auth_state import AuthState
from .brand_kit_editor import BrandEditState, brand_edit_index
from .creative_state import CreativeState
from .Qualify import app

#: What each background read does when it ends, as far as the page's wait is concerned.
_READS = {
    "load_saved_assets": (wiz.BrandWizardState, "assets_loaded"),
    "load_saved_details": (wiz.BrandConnectState, "details_loaded"),
}


def _states(monkeypatch: pytest.MonkeyPatch) -> dict[type, Any]:
    states = {
        cls: cls()
        for cls in (BrandEditState, CreativeState, wiz.BrandConnectState, wiz.BrandWizardState)
    }

    async def get_state(_self: Any, cls: type) -> Any:
        return states[cls]

    monkeypatch.setattr(BrandEditState, "get_state", get_state)
    return states


@pytest.mark.parametrize("reads_first", [True, False], ids=["reads-first", "restart-first"])
@pytest.mark.parametrize("reverse", [False, True], ids=["assets-details", "details-assets"])
def test_the_page_ends_loaded_in_whatever_order_the_reads_finish(
    monkeypatch: pytest.MonkeyPatch, reads_first: bool, reverse: bool
) -> None:
    states = _states(monkeypatch)
    queued = [e.fn.__name__ for e in app.get_load_events("/brand/kit")]
    assert "restart" in queued

    def finish(names: list[str]) -> None:
        for name in reversed(names) if reverse else names:
            if name in _READS:
                cls, flag = _READS[name]
                setattr(states[cls], flag, True)

    def restart() -> list[str]:
        chained = asyncio.run(BrandEditState.restart.fn(states[BrandEditState]))
        return [handler.fn.__name__ for handler in chained or []]

    if reads_first:  # the reads `on_load` started are done before `restart` gets its turn
        finish(queued)
        finish(restart())
    else:
        chained = restart()
        finish(queued + chained)

    for cls, flag in _READS.values():
        assert getattr(states[cls], flag) is True, flag


class _Page:
    """A background handler's state, as far as a failing read touches it."""

    details_loaded = assets_loaded = False
    details_failed = assets_failed = False

    class router:
        class url:
            path = "/brand/kit"

    async def __aenter__(self) -> _Page:
        return self

    async def __aexit__(self, *args: Any) -> None:
        pass

    async def get_state(self, _cls: type) -> Any:
        return type("Wizard", (), {})()


@pytest.mark.parametrize("broken", ["session_ids", "load_saved"])
@pytest.mark.parametrize("read", list(_READS))
def test_a_read_that_fails_ends_the_wait_and_says_so(
    monkeypatch: pytest.MonkeyPatch, read: str, broken: str
) -> None:
    async def ids(_state: Any) -> tuple[int, int, int]:
        return 1, 2, 3

    async def down(_state: Any) -> None:
        raise RuntimeError("down")

    def boom(*_args: Any) -> None:
        raise RuntimeError("down")

    monkeypatch.setattr(brand_finish, "session_ids", down if broken == "session_ids" else ids)
    monkeypatch.setattr(brand_finish, "load_saved", boom)
    monkeypatch.setattr(wiz, "_asks_for_ready_card", lambda _state: False)
    cls, flag = _READS[read]
    page = _Page()
    try:
        asyncio.run(getattr(cls, read).fn(page))
    except RuntimeError:
        pass
    assert getattr(page, flag) is True
    assert getattr(page, flag.replace("loaded", "failed")) is True


@pytest.mark.parametrize(
    "cls, flag",
    [
        (CreativeState, "kit_load_failed"),
        (wiz.BrandConnectState, "details_failed"),
        (wiz.BrandWizardState, "assets_failed"),
    ],
)
def test_after_a_failed_read_nothing_opens_and_the_page_offers_to_try_again(
    monkeypatch: pytest.MonkeyPatch, cls: type, flag: str
) -> None:
    states = _states(monkeypatch)
    states[wiz.BrandConnectState].details_loaded = True
    states[wiz.BrandWizardState].assets_loaded = True
    setattr(states[cls], flag, True)
    asyncio.run(BrandEditState.open.fn(states[BrandEditState], "paleta"))
    assert states[BrandEditState].open_section == ""
    page = str(brand_edit_index())
    assert flag in page and "Reintentar" in page and "window.location.reload" in page


def test_a_new_visit_forgets_the_last_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    states = _states(monkeypatch)
    states[wiz.BrandConnectState].details_failed = True
    states[wiz.BrandWizardState].assets_failed = True
    asyncio.run(BrandEditState.restart.fn(states[BrandEditState]))
    assert not states[wiz.BrandConnectState].details_failed
    assert not states[wiz.BrandWizardState].assets_failed


_TENANT = "a0000000-0000-4000-8000-000025389305"
_BRAND = "b0000000-0000-4000-8000-000025389305"


def _creative(monkeypatch: pytest.MonkeyPatch, *, tenant: str = _TENANT) -> CreativeState:
    auth = AuthState()
    auth.session_tenant_id = tenant

    async def get_state(_self: Any, _cls: type) -> Any:
        return auth

    monkeypatch.setattr(CreativeState, "get_state", get_state)
    state = CreativeState()
    state._process = creative.PROCESS
    return state


def _down(*_args: Any) -> Any:
    raise OperationalError("SELECT 'lo que escribió la marca'", {}, Exception("down"))


@pytest.mark.parametrize("cached", [False, True], ids=["first-visit", "brand-known"])
def test_with_the_database_down_the_page_offers_to_try_again(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, cached: bool
) -> None:
    """Finding out which brand it is reads the database too."""
    monkeypatch.setattr(creative, "default_brand_id", _down)
    monkeypatch.setattr(creative, "acting_user_id", _down)
    state = _creative(monkeypatch)
    state._brand_id = _BRAND if cached else ""
    with caplog.at_level(logging.ERROR):
        asyncio.run(CreativeState.load_brand.fn(state))
    assert not state.kit_loading and state.kit_load_failed and not state.kit_missing
    said = caplog.text
    assert "OperationalError" in said and _TENANT in said and (_BRAND in said) == cached
    assert "Traceback" not in said and "lo que escribió" not in said


@pytest.mark.parametrize(
    ("tenant", "brand", "message"),
    [
        ("", None, creative._NO_SESSION),
        (_TENANT, None, creative._NO_BRAND),
        (_TENANT, UUID(_BRAND), creative._NO_USER),
    ],
    ids=["no-session", "no-brand", "no-user"],
)
def test_without_a_brand_the_page_says_so_and_does_not_offer_to_try_again(
    monkeypatch: pytest.MonkeyPatch, tenant: str, brand: UUID | None, message: str
) -> None:
    monkeypatch.setattr(creative, "default_brand_id", lambda _tenant: brand)
    monkeypatch.setattr(creative, "acting_user_id", lambda _tenant: None)
    state = _creative(monkeypatch, tenant=tenant)
    asyncio.run(CreativeState.load_brand.fn(state))
    assert not state.kit_loading and state.kit_missing and state.kit_error == message
    assert state.kit_load_failed  # the other brand pages keep their card


def test_the_page_draws_that_message_in_place_of_the_card() -> None:
    page = str(brand_edit_index())
    card = page.index("Reintentar", page.index("Cargando tu marca"))
    assert "kit_missing" in page[page.index("Cargando tu marca") : card]
