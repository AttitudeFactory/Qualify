"""ADR 43 F5 in the UI (m-25435497): the page gates and the menu's heartbeat check the
seat again. Offline: the real `check_membership` and its cache run over a fake
`open_business` and an injected clock."""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections.abc import Iterator
from types import SimpleNamespace
from uuid import UUID

import pytest
import reflex as rx
from qualify_api.attention import PendingCounts
from qualify_api.auth import (
    ActiveBusiness,
    BrandKitDraftResult,
    InvalidCredentials,
    NotAMember,
)
from qualify_api.auth import membership as membership_module
from reflex.istate.data import RouterData
from reflex_base import constants
from sqlalchemy.exc import OperationalError

from . import auth_state as auth_state_module
from . import inbox_list_provider, pending_state, pinterest_provider
from .auth_state import BRAND_START_ROUTE, AuthState
from .pending_state import PendingState
from .pending_vm import FORGET_TITLE_BUSINESS_JS
from .Qualify import app as qualify_app
from .responder_state import ResponderState
from .ui import layout

LOGIN = UUID("11111111-1111-4111-8111-111111111111")
BIANKI = UUID("a0000000-0000-4000-8000-00000000000b")
POLETTE = UUID("a0000000-0000-4000-8000-00000000000c")
GATES = (
    "require_login",
    "require_session",
    "require_brand_access",
    "require_login_or_brand_start",
)


class _Backend:
    """`open_business` with seats a test can take away, a clock and a failure switch."""

    def __init__(self, *seats: UUID) -> None:
        self.seats = set(seats)
        self.opened: list[tuple[UUID, UUID]] = []
        self.now = 0.0
        self.error: Exception | None = None

    def open(self, auth_user_id: UUID, tenant_id: UUID) -> ActiveBusiness:
        self.opened.append((auth_user_id, tenant_id))
        if self.error is not None:
            raise self.error
        if auth_user_id != LOGIN or tenant_id not in self.seats:
            raise NotAMember()
        return ActiveBusiness(
            tenant_id=tenant_id,
            business_name="Negocio",
            user_id=UUID(int=9),
            email="dueno@b.co",
            display_name="Dueño",
            role="owner",
        )


@pytest.fixture
def backend(monkeypatch) -> _Backend:
    fake = _Backend(BIANKI, POLETTE)
    cache = membership_module.MembershipCache(clock=lambda: fake.now)
    monkeypatch.setattr(membership_module, "open_business", fake.open)
    monkeypatch.setattr(membership_module, "_cache", cache)
    return fake


@pytest.fixture(autouse=True)
def tabs(monkeypatch) -> dict[int, dict[type, rx.State]]:
    """Each tab's business substates, so the real reset runs without an event context."""
    substates: dict[int, dict[type, rx.State]] = {}

    async def get_state(self: AuthState, cls: type[rx.State]) -> rx.State:
        tab = substates.setdefault(id(self), {})
        if cls not in tab:
            tab[cls] = cls(_reflex_internal_init=True)
        return tab[cls]

    monkeypatch.setattr(AuthState, "get_state", get_state)
    monkeypatch.setattr(pinterest_provider, "cancel_pending", lambda *a: None)
    return substates


@pytest.fixture
def forbidden_sign_out(monkeypatch) -> None:
    def refuse(token: str) -> None:
        raise AssertionError("the provider sign-out closes every business of the login")

    monkeypatch.setattr(auth_state_module, "_sign_out_blocking", refuse)


@pytest.fixture(autouse=True)
def forgotten(monkeypatch) -> list[tuple[str, str]]:
    """What `forget_tab` got, and the tenant of the state it was forgetting at that moment."""
    calls: list[tuple[str, str]] = []

    def spy(client_token: str) -> int:
        calls.append((client_token, _OPEN[client_token].session_tenant_id))
        return 0

    monkeypatch.setattr(auth_state_module, "forget_tab", spy)
    return calls


_OPEN: dict[str, AuthState] = {}


def _session(tenant: UUID = BIANKI) -> AuthState:
    state = AuthState()
    token = f"tab-{id(state)}"
    state.router = RouterData.from_router_data({constants.RouteVar.CLIENT_TOKEN: token})
    _OPEN[token] = state
    state.session_tenant_id = str(tenant)
    state._auth_user_id = str(LOGIN)
    state._access_token = "tok"
    state.brand_kit_complete = True
    return state


async def _gate(name: str, state: AuthState) -> object:
    return await getattr(AuthState, name).fn(state)


async def _beat(state: AuthState) -> list:
    return [e async for e in AuthState.watch_membership.fn(state)]


def _shape(events: list) -> list[tuple[str, str]]:
    return [(e.handler.fn.__qualname__, str(e.args)) for e in events]


def _assert_closed(state: AuthState, events: list, forgotten: list[tuple[str, str]]) -> None:
    assert state.session_tenant_id == "" and state._auth_user_id == ""
    assert state._access_token == ""
    assert state._login_notice == NotAMember.message
    assert _shape(events) == _shape(
        [
            rx.toast.dismiss(),
            rx.call_script(FORGET_TITLE_BUSINESS_JS),
            rx.redirect("/login", replace=True),
        ]
    )
    # the tab's own files, and only after the state was reset
    assert (f"tab-{id(state)}", "") in forgotten


@pytest.mark.parametrize("gate", GATES)
async def test_a_removed_member_is_closed_once_the_cache_expires(
    gate: str, backend: _Backend, tabs, forbidden_sign_out, forgotten
) -> None:
    state = _session()
    assert await _gate(gate, state) is None
    pending = await state.get_state(PendingState)
    pending.respond = 3
    backend.seats.discard(BIANKI)

    backend.now = 59.0
    assert await _gate(gate, state) is None
    assert state.session_tenant_id == str(BIANKI)

    backend.now = 61.0
    events = await _gate(gate, state)
    _assert_closed(state, events, forgotten)
    assert pending.respond == 0
    AuthState.redirect_if_authenticated.fn(state)  # /login's on_load shows it
    assert state.login_notice == NotAMember.message


async def test_a_member_is_unaffected_and_read_once_a_minute(backend: _Backend) -> None:
    state = _session()
    for backend.now in (0.0, 30.0, 59.0):
        assert await _gate("require_login", state) is None
    assert len(backend.opened) == 1
    backend.now = 61.0
    assert await _gate("require_login", state) is None
    assert len(backend.opened) == 2
    assert state.session_tenant_id == str(BIANKI)


async def test_only_the_removed_business_closes(
    backend: _Backend, forbidden_sign_out, forgotten
) -> None:
    bianki, polette = _session(BIANKI), _session(POLETTE)
    backend.seats.discard(POLETTE)
    assert await _gate("require_login", bianki) is None
    _assert_closed(polette, await _gate("require_login", polette), forgotten)
    assert bianki.session_tenant_id == str(BIANKI) and bianki._access_token == "tok"


@pytest.mark.parametrize("gate", GATES)
@pytest.mark.parametrize("guest", ["", str(BIANKI)])
async def test_without_a_session_nothing_is_checked(
    gate: str, guest: str, backend: _Backend
) -> None:
    state = AuthState()
    state.guest_tenant_id = guest
    events = str(await _gate(gate, state))
    expected = {
        "require_login": "/brand" if guest else "/login",
        "require_session": "/login",
        "require_brand_access": None if guest else "/brand/start",
        "require_login_or_brand_start": "/brand" if guest else "/brand/start",
    }[gate]
    assert (events == "None") if expected is None else (f'"{expected}"' in events)
    assert await _beat(state) == []
    assert backend.opened == []


def _db_down() -> Exception:
    return OperationalError("SELECT 1", {}, Exception("down"))


async def test_a_database_failure_keeps_the_session_and_checks_again(
    backend: _Backend, caplog, forgotten
) -> None:
    state = _session()
    backend.seats.discard(BIANKI)
    backend.error = _db_down()
    with caplog.at_level(logging.WARNING, logger=auth_state_module.__name__):
        assert await _gate("require_login", state) is None
        assert await _beat(state) == []
    assert state.session_tenant_id == str(BIANKI)
    assert "OperationalError" in caplog.text
    assert str(BIANKI) not in caplog.text and str(LOGIN) not in caplog.text
    # the page's own logic still runs
    state.brand_kit_complete = False
    assert '"/brand' in str(await _gate("require_login", state))

    backend.error = None
    _assert_closed(state, await _gate("require_login", state), forgotten)


async def test_a_slow_check_keeps_the_session(
    backend: _Backend, monkeypatch, caplog, forgotten
) -> None:
    release = threading.Event()

    def hang(auth_user_id: str, tenant_id: str) -> None:
        release.wait(5)

    real = auth_state_module._check_membership_blocking
    monkeypatch.setattr(auth_state_module, "_check_membership_blocking", hang)
    monkeypatch.setattr(auth_state_module, "_MEMBERSHIP_CHECK_SECONDS", 0.01)
    state = _session()
    backend.seats.discard(BIANKI)
    try:
        with caplog.at_level(logging.WARNING, logger=auth_state_module.__name__):
            assert await _gate("require_login", state) is None
    finally:
        release.set()
    assert state.session_tenant_id == str(BIANKI)
    assert "TimeoutError" in caplog.text and str(BIANKI) not in caplog.text

    monkeypatch.setattr(auth_state_module, "_check_membership_blocking", real)
    monkeypatch.setattr(auth_state_module, "_MEMBERSHIP_CHECK_SECONDS", 3.0)
    _assert_closed(state, await _gate("require_login", state), forgotten)


@pytest.mark.parametrize("login_id", ["", "not-a-uuid"])
async def test_a_session_without_a_readable_login_id_closes(
    login_id: str, backend: _Backend, forgotten
) -> None:
    state = _session()
    state._auth_user_id = login_id
    _assert_closed(state, await _gate("require_login", state), forgotten)
    assert backend.opened == []


async def test_the_heartbeat_closes_a_removed_member_only(
    backend: _Backend, forbidden_sign_out, forgotten
) -> None:
    state = _session()
    assert await _beat(state) == []
    assert state.session_tenant_id == str(BIANKI)
    backend.seats.discard(BIANKI)
    backend.now = 61.0
    _assert_closed(state, await _beat(state), forgotten)


@pytest.mark.parametrize("now_open", [str(POLETTE), ""])
async def test_the_heartbeat_leaves_a_tab_that_moved_on(
    now_open: str, backend: _Backend, monkeypatch
) -> None:
    state = _session()
    loop = asyncio.get_running_loop()

    async def move() -> None:
        state.session_tenant_id = now_open

    def refused_while_the_tab_moves(auth_user_id: str, tenant_id: str) -> None:
        asyncio.run_coroutine_threadsafe(move(), loop).result(5)
        raise NotAMember()

    monkeypatch.setattr(
        auth_state_module, "_check_membership_blocking", refused_while_the_tab_moves
    )
    assert await _beat(state) == []
    assert state.session_tenant_id == now_open
    assert state._access_token == "tok" and state._login_notice == ""


def test_every_gated_page_runs_its_gate_first() -> None:
    gated = 0
    for route, page in qualify_app._unevaluated_pages.items():
        events = page.on_load if isinstance(page.on_load, list) else [page.on_load]
        names = [getattr(getattr(e, "fn", None), "__qualname__", "") for e in events]
        positions = [i for i, n in enumerate(names) if n in {f"AuthState.{g}" for g in GATES}]
        if positions:
            gated += 1
            assert positions == [0], route
    assert gated > 20


def test_the_gates_are_not_background_events() -> None:
    """on_load events run in order only as normal events: a later load must find no tenant."""
    for name in GATES:
        assert not getattr(AuthState, name).is_background, name
    assert AuthState.watch_membership.is_background


def _walk(component: rx.Component) -> Iterator[rx.Component]:
    yield component
    for child in getattr(component, "children", []):
        yield from _walk(child)


def test_the_menu_heartbeat_checks_the_membership_first() -> None:
    beats = [
        [event.handler.fn.__qualname__ for event in c.event_triggers["on_change"].events]
        for c in _walk(layout.sidebar())
        if type(c).__name__ == "Moment"
    ]
    assert ["AuthState.watch_membership", "PendingState.tick"] in beats


# -- two loads of /login can overlap -----------------------------------------------------


async def _lands_on_login(state: AuthState) -> None:
    for _load in range(2):
        AuthState.redirect_if_authenticated.fn(state)
        assert state.login_notice == NotAMember.message


@pytest.mark.parametrize("gate", GATES)
@pytest.mark.parametrize("first", ["gate", "heartbeat"])
async def test_gate_and_heartbeat_in_either_order_keep_the_notice(
    gate: str, first: str, backend: _Backend
) -> None:
    state = _session()
    backend.seats.discard(BIANKI)
    plain = _shape([rx.redirect("/login", replace=True)])
    if first == "gate":
        assert len(await _gate(gate, state)) == 3
        assert await _beat(state) == []
    else:
        assert len(await _beat(state)) == 3
        assert _shape([await _gate(gate, state)]) == plain
    # and every later gate: plain /login, no `volver`, never the Brand Kit
    assert _shape([await _gate(gate, state)]) == plain
    await _lands_on_login(state)


async def test_a_heartbeat_in_flight_while_the_gate_closes(backend: _Backend, monkeypatch) -> None:
    state = _session()
    loop = asyncio.get_running_loop()
    backend.seats.discard(BIANKI)
    real = auth_state_module._check_membership_blocking
    gate_events: list = []

    def beat_check(auth_user_id: str, tenant_id: str) -> None:
        monkeypatch.setattr(auth_state_module, "_check_membership_blocking", real)
        closing = asyncio.run_coroutine_threadsafe(_gate("require_login", state), loop)
        gate_events.extend(closing.result(5))
        raise NotAMember()

    monkeypatch.setattr(auth_state_module, "_check_membership_blocking", beat_check)
    assert await _beat(state) == []
    assert len(gate_events) == 3
    await _lands_on_login(state)


async def test_a_new_sign_in_attempt_clears_the_notice(backend: _Backend, monkeypatch) -> None:
    state = _session()
    backend.seats.discard(BIANKI)
    await _gate("require_login", state)
    await _lands_on_login(state)

    def refuse(email: str, password: str) -> None:
        raise InvalidCredentials()

    monkeypatch.setattr(auth_state_module, "_login_blocking", refuse)
    async for _event in AuthState.handle_login.fn(state, {"email": "a@b.co", "password": "x" * 8}):
        pass
    assert state.login_notice == "" and state._login_notice == ""


async def test_a_draft_keeps_its_way_while_the_notice_is_pending() -> None:
    state = AuthState()
    state._login_notice = NotAMember.message
    state.guest_tenant_id = str(BIANKI)
    assert await _gate("require_brand_access", state) is None
    assert '"/brand"' in str(await _gate("require_login", state))


async def test_a_new_draft_drops_the_pending_notice(monkeypatch) -> None:
    draft = BrandKitDraftResult(tenant_id=BIANKI, email="a@b.co", resumed=True)
    monkeypatch.setattr(auth_state_module, "_start_draft_blocking", lambda email, token="": draft)
    monkeypatch.setattr(auth_state_module, "_draft_destination_blocking", lambda t: "/brand")
    state = AuthState()
    state.login_notice = state._login_notice = NotAMember.message
    async for _event in AuthState.start_brand_kit.fn(state, {"email": "a@b.co"}):
        pass
    assert state.login_notice == "" and state._login_notice == ""
    await AuthState.leave_brand_draft.fn(state)
    events = await _gate("require_brand_access", state)
    assert _shape([events]) == _shape([rx.redirect(BRAND_START_ROUTE)])


# -- the check itself --------------------------------------------------------------------


async def test_a_cached_yes_needs_no_thread(backend: _Backend, monkeypatch) -> None:
    state = _session()
    assert await _gate("require_login", state) is None

    async def no_thread(*args: object) -> None:
        raise AssertionError("a cached answer went to a thread")

    monkeypatch.setattr(auth_state_module.asyncio, "to_thread", no_thread)
    assert await _gate("require_login", state) is None
    assert await _beat(state) == []
    assert state.session_tenant_id == str(BIANKI) and len(backend.opened) == 1


async def test_an_unexpected_error_keeps_the_session_and_the_rest_of_the_gate(
    backend: _Backend, caplog
) -> None:
    state = _session()
    state.brand_kit_complete = False
    backend.error = RuntimeError(f"secret {BIANKI}")
    with caplog.at_level(logging.ERROR, logger=auth_state_module.__name__):
        assert '"/brand' in str(await _gate("require_login", state))
    assert state.session_tenant_id == str(BIANKI)
    assert "RuntimeError" in caplog.text and str(BIANKI) not in caplog.text


async def test_a_closed_session_is_not_refilled_with_its_businesses(monkeypatch) -> None:
    state = _session()

    def memberships(auth_user_id: str) -> list[tuple[str, str]]:
        return [(str(BIANKI), "Bianki"), (str(POLETTE), "Polette")]

    monkeypatch.setattr(auth_state_module, "_memberships_blocking", memberships)
    await state._refresh_businesses(str(LOGIN))
    assert state.business_names == ["Bianki", "Polette"]

    state.reset()  # closed while the list was being read
    await state._refresh_businesses(str(LOGIN))
    assert state.business_names == [] and state._choice_ids == []


# -- the menu's counts race the close ----------------------------------------------------


@pytest.mark.parametrize("ending", ["close", "logout", "switch", "newer read"])
async def test_a_slow_count_read_writes_nothing_once_the_session_moved(
    ending: str, monkeypatch, tabs
) -> None:
    state = _session()
    pending = PendingState()
    responder = ResponderState()
    reading, release = threading.Event(), threading.Event()

    async def get_state(self: object, cls: type) -> object:
        return {AuthState: state, ResponderState: responder}[cls]

    def slow(tenant_id: UUID) -> PendingCounts:
        reading.set()
        release.wait(5)
        return PendingCounts(messages=4)

    async def chime(*args: object) -> object:
        return rx.call_script("ring()")

    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("figures merged after the session moved")

    monkeypatch.setattr(PendingState, "get_state", get_state)
    monkeypatch.setattr(pending_state, "read_attention", slow)
    monkeypatch.setattr(pending_state, "read_publications", lambda t: None)
    monkeypatch.setattr(pending_state, "message_sound_check", chime)
    monkeypatch.setattr(inbox_list_provider, "check_state", lambda t: "checked")
    monkeypatch.setattr(ResponderState, "merge_counts", refuse)

    async def run() -> list:
        return [e async for e in pending._refresh(force=True)]

    task = asyncio.create_task(run())
    assert await asyncio.to_thread(reading.wait, 5)
    if ending == "switch":
        state.session_tenant_id = str(POLETTE)
    else:
        state.reset()
    newer = pending._busy_since + 1
    if ending == "newer read":
        pending._busy_since, pending._again = newer, True
    release.set()
    assert await task == []  # no chime, no title
    assert pending.respond == 0
    if ending == "newer read":
        assert pending._busy_since == newer and pending._again is True
    else:
        assert pending._busy_since == 0.0 and pending._again is False


async def test_a_throttled_beat_sends_no_title_for_a_business_left_meanwhile(
    monkeypatch,
) -> None:
    pending = PendingState()
    pending._attention_at = pending._publications_at = time.time()
    seats = iter([str(BIANKI), ""])

    async def get_state(self: object, cls: type) -> object:
        return SimpleNamespace(session_tenant_id=next(seats), business_name="Bianki")

    monkeypatch.setattr(PendingState, "get_state", get_state)
    assert [e async for e in pending._refresh(force=False)] == []
