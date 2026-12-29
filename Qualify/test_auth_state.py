"""Tests for the auth screens' state (QUA-66) and the logout-hygiene criteria of
`docs/modelo-negocio-operador-multi-emprendimiento.md` §6.1.

Same harness split the other state tests document: behavior that stops before any
`get_state`/DB touch runs against a real `AuthState` instance via the handler's `.fn`;
behavior bound to a live EventContext (the `get_state` calls in logout) is pinned by
source inspection — the pattern `test_publishing_state.py`/`test_inbox_state.py`
established. The full login round-trip against Postgres lives in the `db`-marked
backend suite (`packages/api/tests/test_auth_register_db.py`).
"""

from __future__ import annotations

import inspect
import json
import pathlib
import re

import pytest
import reflex as rx
from qualify_api.auth import FakeAuthProvider

from . import auth_state as auth_state_module
from .auth_state import AuthState

_QUALIFY_DIR = pathlib.Path(__file__).resolve().parent
_LOGIN = "11111111-1111-4111-8111-111111111111"


@pytest.fixture(autouse=True)
def _seat_kept(monkeypatch) -> None:
    """Offline: every seat is still there (refusals: `test_membership_recheck.py`)."""
    monkeypatch.setattr(auth_state_module, "_check_membership_blocking", lambda a, t: None)


def _state() -> AuthState:
    return AuthState()


def _use_fake_provider(monkeypatch, provider: FakeAuthProvider) -> None:
    monkeypatch.setattr(auth_state_module, "default_auth_provider", lambda: provider)


# --------------------------------------------------------------------------------------
# Guards
# --------------------------------------------------------------------------------------


async def test_require_login_redirects_when_unauthenticated() -> None:
    state = _state()
    spec = await AuthState.require_login.fn(state)
    assert spec is not None  # a redirect EventSpec, not a pass-through


async def test_require_login_passes_when_authenticated() -> None:
    state = _state()
    state.session_tenant_id = "a0000000-0000-4000-8000-000000000001"
    state._auth_user_id = _LOGIN
    assert await AuthState.require_login.fn(state) is None


async def test_piece_email_requires_login_with_its_piece_as_the_return_destination() -> None:
    from types import SimpleNamespace
    from urllib.parse import urlencode

    destination = "/drafts/a0000000-0000-4000-8000-000000000001"
    state = SimpleNamespace(
        session_tenant_id="",
        guest_tenant_id="",
        _login_notice="",
        router=SimpleNamespace(url=SimpleNamespace(path=destination, query_parameters={})),
    )
    spec = await AuthState.require_login.fn(state)
    assert "/login?" + urlencode({"volver": destination}) in str(spec)
    # an open pre-login draft does not swallow a piece email link (m-25362514)
    state.guest_tenant_id = "b0000000-0000-4000-8000-000000000002"
    spec = await AuthState.require_login.fn(state)
    assert "/login?" + urlencode({"volver": destination}) in str(spec)


async def test_login_from_piece_email_returns_to_that_piece(monkeypatch) -> None:
    from uuid import UUID

    from qualify_api.auth import LoginResult

    destination = "/drafts/a0000000-0000-4000-8000-000000000001"
    result = LoginResult(UUID(int=1), UUID(int=2), UUID(int=3), "a@b.co", "Negocio", "tok")
    monkeypatch.setattr(auth_state_module, "_login_blocking", lambda e, p: result)
    monkeypatch.setattr(auth_state_module, "_kit_complete_blocking", lambda t: True)
    events = [
        event
        async for event in AuthState.handle_login.fn(
            _state(), {"email": "a@b.co", "password": "x" * 8, "next": destination}
        )
    ]
    assert len(events) == 1 and destination in str(events[0])


async def test_a_session_without_a_finished_brand_kit_is_sent_to_make_it() -> None:
    """§ request 2026-10-02: logged in but no complete Brand Kit → the Brand Kit, from
    every protected page; the Brand Kit's own pages stay open. PASOS-4 (m-24852243,
    N2): `/` (Inicio) opens too — «Seguir después» and «‹ Inicio» lead there, and it
    lists «Termina tu marca» first."""
    state = _state()
    state.session_tenant_id = "a0000000-0000-4000-8000-000000000001"
    state._auth_user_id = _LOGIN
    state.brand_kit_complete = False
    assert await AuthState.require_login.fn(state) is not None
    assert await AuthState.require_login_or_brand_start.fn(state) is None
    assert await AuthState.require_brand_access.fn(state) is None
    state.brand_kit_complete = True
    assert await AuthState.require_login.fn(state) is None
    assert await AuthState.require_login_or_brand_start.fn(state) is None


async def test_login_records_whether_the_brand_kit_is_finished(monkeypatch) -> None:
    from uuid import UUID

    from qualify_api.auth import LoginResult

    tenant = UUID("a0000000-0000-4000-8000-000000000001")
    result = LoginResult(tenant, UUID(int=1), UUID(int=2), "a@b.co", "Negocio", "tok")
    monkeypatch.setattr(auth_state_module, "_login_blocking", lambda e, p: result)
    monkeypatch.setattr(auth_state_module, "_kit_complete_blocking", lambda t: False)
    state = _state()
    events = [
        e async for e in AuthState.handle_login.fn(state, {"email": "a@b.co", "password": "x" * 8})
    ]
    assert len(events) == 1 and state.session_tenant_id == str(tenant)
    assert state.brand_kit_complete is False  # every protected page now sends to /brand


def test_login_screens_bounce_an_authenticated_session() -> None:
    state = _state()
    state.session_tenant_id = "a0000000-0000-4000-8000-000000000001"
    assert AuthState.redirect_if_authenticated.fn(state) is not None
    state.session_tenant_id = ""
    assert AuthState.redirect_if_authenticated.fn(state) is None


# --------------------------------------------------------------------------------------
# The Brand Kit before login (§ request 2026-10-02)
# --------------------------------------------------------------------------------------

_DRAFT = "b0000000-0000-4000-8000-000000000002"


async def test_brand_pages_ask_for_the_email_without_login_or_draft() -> None:
    state = _state()
    assert await AuthState.require_brand_access.fn(state) is not None
    state.guest_tenant_id = _DRAFT
    assert await AuthState.require_brand_access.fn(state) is None


async def test_a_draft_opens_only_the_brand_kit() -> None:
    """A pre-login draft passes the Brand Kit's guard and NOTHING else."""
    state = _state()
    state.guest_tenant_id = _DRAFT
    assert await AuthState.require_login.fn(state) is not None
    assert state.is_authenticated is False
    assert state.is_guest is True


async def test_index_sends_an_anonymous_visitor_to_the_brand_kit_first() -> None:
    state = _state()
    assert await AuthState.require_login_or_brand_start.fn(state) is not None
    state.session_tenant_id = "a0000000-0000-4000-8000-000000000001"
    state._auth_user_id = _LOGIN
    assert await AuthState.require_login_or_brand_start.fn(state) is None


def test_brand_tenant_prefers_the_login_over_the_draft() -> None:
    state = _state()
    assert auth_state_module.brand_tenant_id(state) == ""
    state.guest_tenant_id = _DRAFT
    assert auth_state_module.brand_tenant_id(state) == _DRAFT
    state.session_tenant_id = "a0000000-0000-4000-8000-000000000001"
    assert auth_state_module.brand_tenant_id(state) == state.session_tenant_id


def test_only_the_brand_kit_reads_the_draft_tenant() -> None:
    """`guest_tenant_id` must never become a general tenant source: outside AuthState
    only the Brand Kit's modules may resolve it (through `brand_tenant_id`)."""
    allowed = {
        "auth_state.py",
        "auth_pages.py",
        "brand_documents.py",
        "brand_finish.py",
        "brand_logo_card.py",  # m-25195038: «Tu logo» on «Tu marca»
        "brand_minimal.py",  # m-24848529: «Tu marca» in five steps
        "creative_state.py",
        "creative_wizard_pages.py",
        "voice_lab.py",
        "layout.py",
        "test_auth_state.py",
        "test_membership_recheck.py",  # a draft has no seat to check
    }
    for path in _QUALIFY_DIR.rglob("*.py"):
        if path.name in allowed or ".web" in path.parts:
            continue
        source = path.read_text(encoding="utf-8")
        assert "guest_tenant_id" not in source, path
        assert "brand_tenant_id" not in source, path


async def test_bad_email_on_the_first_view_stays_there() -> None:
    state = _state()
    async for _ in AuthState.start_brand_kit.fn(state, {"email": "sin-arroba"}):
        raise AssertionError("a refused email must not navigate")
    assert state.guest_tenant_id == ""
    assert state.guest_error != ""
    assert state.is_authenticating is False


async def test_an_email_with_an_account_is_sent_to_login(monkeypatch) -> None:
    def _has_account(email: str, invite_token: str = ""):
        raise auth_state_module.EmailHasAccount()

    monkeypatch.setattr(auth_state_module, "_start_draft_blocking", _has_account)
    state = _state()
    events = [e async for e in AuthState.start_brand_kit.fn(state, {"email": "a@b.co"})]
    assert len(events) == 1  # § 2026-10-02: straight to /login, not an error on screen
    assert state.login_email_hint == "a@b.co"  # /login opens with it filled in
    assert state.guest_has_account is True
    assert state.guest_tenant_id == ""


def _draft(tenant: str = _DRAFT):
    from uuid import UUID

    from qualify_api.auth import BrandKitDraftResult

    return BrandKitDraftResult(tenant_id=UUID(tenant), email="a@b.co", resumed=True)


@pytest.mark.parametrize(
    ("destination"),
    ["/registro", "/brand/connect", "/brand/manual", "/brand"],
)
async def test_the_email_lands_where_the_draft_stands(monkeypatch, destination: str) -> None:
    """Finished kit → signup; halfway → back into its wizard; nothing → the start."""
    monkeypatch.setattr(
        auth_state_module, "_start_draft_blocking", lambda email, invite_token="": _draft()
    )
    monkeypatch.setattr(auth_state_module, "_draft_destination_blocking", lambda t: destination)
    state = _state()
    events = [e async for e in AuthState.start_brand_kit.fn(state, {"email": "a@b.co"})]
    assert len(events) == 1
    assert state.guest_tenant_id == _DRAFT


@pytest.mark.parametrize("token", ["", "tok-del-alta"])
async def test_the_sessions_invite_opens_the_draft_its_alta_prepared(monkeypatch, token) -> None:
    """PB-5 (m-24852199): the invite this session redeemed goes with the email, so the
    reserved draft of its Alta — with the proposed Brand Kit — is the one resumed."""
    seen: list[tuple[str, str]] = []

    def _start(email: str, invite_token: str = ""):
        seen.append((email, invite_token))
        return _draft()

    monkeypatch.setattr(auth_state_module, "_start_draft_blocking", _start)
    monkeypatch.setattr(auth_state_module, "_draft_destination_blocking", lambda t: "/brand")
    state = _state()
    state._invite_token = token
    _ = [e async for e in AuthState.start_brand_kit.fn(state, {"email": "a@b.co"})]
    assert seen == [("a@b.co", token)]


def test_the_draft_start_hands_the_invite_to_the_backend(monkeypatch) -> None:
    calls: list[dict] = []
    monkeypatch.setattr(
        auth_state_module,
        "start_brand_kit_draft",
        lambda email, **kw: calls.append({"email": email, **kw}),
    )
    auth_state_module._start_draft_blocking("a@b.co", "tok")
    auth_state_module._start_draft_blocking("a@b.co")
    assert [c["invite_token"] for c in calls] == ["tok", None]


def test_draft_destination_follows_the_kit_status(monkeypatch) -> None:
    from . import brand_finish

    cases = [
        (brand_finish.KitStatus(True, {"completed": True, "flow": "connect"}), "/registro"),
        # m-24848529: a draft of either old flow resumes on the five steps, at /brand
        (brand_finish.KitStatus(False, {"completed": False, "flow": "connect"}), "/brand"),
        (brand_finish.KitStatus(False, {"completed": False, "flow": "manual"}), "/brand"),
        (brand_finish.KitStatus(False, {"completed": False, "flow": "minimo"}), "/brand"),
        (brand_finish.KitStatus(False, None), "/brand"),
    ]
    for status, expected in cases:
        monkeypatch.setattr(brand_finish, "tenant_kit_status", lambda t, s=status: s)
        assert auth_state_module._draft_destination_blocking(_DRAFT) == expected


def test_the_brand_kit_is_only_its_views() -> None:
    """§ request 2026-10-02: no sidebar on the wizard pages, no Atrás on a first step."""
    from . import creative_wizard_pages as wiz

    for page in (
        wiz.brand_choice_index,
        wiz.brand_connect_index,
        wiz.brand_connect_setup_index,
        wiz.brand_manual_index,
    ):
        assert "_wizard_shell(" in inspect.getsource(page), page.__name__
    assert "rail=False" in inspect.getsource(wiz._wizard_shell)
    # PASOS-4 (m-24852243): the step frame — no Atrás on step 1 (`step_foot`), the way
    # out in the head on every step; a guest keeps «Usar otro correo» on step 1
    for page in (wiz.brand_manual_index, wiz.brand_connect_index):
        source = inspect.getsource(page)
        assert "step_head(" in source and "back_label=exit_label()" in source, page.__name__
        assert "first_step=" in source, page.__name__
    assert "_change_email_button()" in inspect.getsource(wiz._frame_step)


def _signed_out(path: str, guest: str = ""):
    from types import SimpleNamespace

    return SimpleNamespace(
        session_tenant_id="",
        guest_tenant_id=guest,
        _login_notice="",
        router=SimpleNamespace(url=SimpleNamespace(path=path, query_parameters={})),
    )


async def test_signed_out_protected_page_goes_to_login_and_returns() -> None:
    """m-25362514 (founder, 2026-12-18): only `/` goes to the Brand Kit first."""
    spec = await AuthState.require_login.fn(_signed_out("/promotions/perfil"))
    assert "/login?volver=%2Fpromotions%2Fperfil" in str(spec)
    assert "/login" in str(await AuthState.require_login.fn(_signed_out("/Promotions")))
    assert "brand/start" not in str(spec)


async def test_signed_out_with_a_draft_still_goes_to_the_brand_kit() -> None:
    spec = await AuthState.require_login.fn(_signed_out("/promotions/perfil", guest="t1"))
    assert "/brand" in str(spec) and "/login" not in str(spec)


async def test_only_the_landing_sends_an_anonymous_visitor_to_brand_start() -> None:
    """§ 2026-10-02 narrowed by 2026-12-18: `/` keeps "/brand/start y después /login"."""
    spec = await AuthState.require_login_or_brand_start.fn(_signed_out("/"))
    assert "brand/start" in str(spec)
    source = inspect.getsource(AuthState.require_login.fn)
    assert "BRAND_START_ROUTE" not in source
    pages = (_QUALIFY_DIR / "auth_pages.py").read_text(encoding="utf-8")
    assert "Saltar" not in pages
    # and the login does not link back to it: the Brand Kit was already made first
    assert "sin registrarte" not in pages


# --------------------------------------------------------------------------------------
# Login refusals (they fire before any DB touch, so they run offline)
# --------------------------------------------------------------------------------------


async def test_wrong_credentials_show_one_generic_message(monkeypatch) -> None:
    _use_fake_provider(monkeypatch, FakeAuthProvider())  # empty: every login fails
    state = _state()
    async for _ in AuthState.handle_login.fn(state, {"email": "a@b.co", "password": "x" * 8}):
        raise AssertionError("a failed login must not emit navigation events")
    assert state.session_tenant_id == ""
    assert state.auth_error != ""
    assert state.is_authenticating is False


async def test_unstamped_identity_is_refused_never_guessed(monkeypatch) -> None:
    provider = FakeAuthProvider()
    provider.seed_user("stray@b.co", "password-123", tenant_id=None)
    _use_fake_provider(monkeypatch, provider)
    state = _state()
    async for _ in AuthState.handle_login.fn(
        state, {"email": "stray@b.co", "password": "password-123"}
    ):
        raise AssertionError("an incomplete registration must not emit navigation events")
    assert state.session_tenant_id == ""
    assert state.auth_error != ""


# --------------------------------------------------------------------------------------
# Logout hygiene (criteria 1-4) — source-inspection pins for the EventContext-bound part
# --------------------------------------------------------------------------------------


def test_logout_revokes_server_side_before_destroying_state() -> None:
    source = inspect.getsource(AuthState.logout.fn)
    revoke_at = source.index("_sign_out_blocking")
    reset_at = source.index("self._reset_business_states()")
    redirect_at = source.index("rx.redirect(BRAND_START_ROUTE)")
    assert revoke_at < reset_at < redirect_at, (
        "criterion 1 ordering: revoke the session token server-side first, then destroy "
        "Reflex state, then leave via redirect — never 'clean the UI in place'"
    )
    assert "self.reset()" in source
    helper = inspect.getsource(AuthState._reset_business_states)
    assert "business_state_classes()" in helper and "substate.reset()" in helper


#: ADR 43 A13: the `rx.State` subclasses that hold NOTHING of a business — reviewed one
#: by one. Every other state of the app must be in `business_state_classes()`.
_STATES_WITHOUT_BUSINESS_DATA = {
    # itself: `self.reset()` on logout; a switch lands in a NEW state anyway
    "AuthState",
    # the pre-login «quiero acceso» form (mode, consent, error)
    "AccessInterestState",
    # the menu's zen / drawer flags
    "NavState",
    # the living style guide's demos (/design), no session
    "DrawerDemoState",
    "StepsDemoState",
    "TimelineDemoState",  # ED-00b m-25029104: fixed sample timeline, no tenant
}


def _all_app_states() -> list[type]:
    import reflex as rx

    from . import Qualify as _app  # noqa: F401 — registers every page and its states

    found: list[type] = []
    pending = list(rx.State.__subclasses__())
    while pending:
        cls = pending.pop()
        pending.extend(cls.__subclasses__())
        parts = cls.__module__.split(".")
        if cls._mixin:
            continue  # it holds nothing: the states that use it do, and they are here
        # Test modules define throwaway states of their own; they are not the app.
        if parts[0] == "Qualify" and not parts[-1].startswith(("test_", "conftest")):
            found.append(cls)
    return found


def test_every_app_state_is_reset_or_reviewed_as_holding_no_business_data() -> None:
    """ADR 43 A13: enumerate, at runtime, EVERY `rx.State` subclass of the app (not a
    regex over source files — that is what let `BrandAnswersState` and three others go
    unreset until 2026-11-02). Each one is either reset on logout and on a redeemed
    business switch (`business_state_classes`) or explicitly reviewed above. A new
    state that is neither fails here instead of leaking one business into another."""
    covered = set(auth_state_module.business_state_classes())
    states = _all_app_states()
    assert len(states) > 40  # the enumeration really saw the app
    missing = sorted(
        f"{cls.__module__}.{cls.__name__}"
        for cls in states
        if cls not in covered and cls.__name__ not in _STATES_WITHOUT_BUSINESS_DATA
    )
    assert not missing, (
        "these states are neither reset by logout / a business switch "
        f"(auth_state.business_state_classes) nor reviewed as business-free: {missing}"
    )


def test_the_reviewed_list_has_no_stale_names() -> None:
    names = {cls.__name__ for cls in _all_app_states()}
    assert _STATES_WITHOUT_BUSINESS_DATA <= names
    covered = {cls.__name__ for cls in auth_state_module.business_state_classes()}
    assert not (covered & _STATES_WITHOUT_BUSINESS_DATA)


# --------------------------------------------------------------------------------------
# Criterion 2: no client-persisted business data outside tenant-namespaced keys
# --------------------------------------------------------------------------------------


def test_no_client_persistence_without_tenant_namespace() -> None:
    """Hygiene criterion 2, enforced structurally: today the app persists NOTHING in
    the client, which satisfies the criterion trivially. The moment someone introduces
    `rx.LocalStorage` / `rx.Cookie` / `rx.SessionStorage`, this test fails and forces
    the conversation: the key MUST be namespaced by tenant_id and purged on logout."""
    offenders: list[str] = []
    for path in _QUALIFY_DIR.glob("*.py"):
        if path.name.startswith("test_"):
            continue
        source = path.read_text(encoding="utf-8")
        for pattern in ("rx.LocalStorage", "rx.Cookie", "rx.SessionStorage"):
            if pattern in source:
                offenders.append(f"{path.name}: {pattern}")
    assert offenders == [], (
        "client-side persistence found; every key must be tenant-namespaced and purged "
        f"on logout (criterion 2/3 of the signed logout-hygiene doc): {offenders}"
    )


# --------------------------------------------------------------------------------------
# Single writer: only auth_state.py assigns session_tenant_id
# --------------------------------------------------------------------------------------


def test_session_tenant_id_is_written_only_by_auth_state() -> None:
    assignment = re.compile(r"\.session_tenant_id\s*=|self\.session_tenant_id\s*=")
    offenders = [
        path.name
        for path in _QUALIFY_DIR.glob("*.py")
        if path.name not in ("auth_state.py",)
        and not path.name.startswith("test_")
        and assignment.search(path.read_text(encoding="utf-8"))
    ]
    assert offenders == [], f"session_tenant_id must be set only by a real login: {offenders}"


def test_no_module_imports_the_dev_roster_anymore() -> None:
    """The dev tenant selector is dead (QUA-66): no UI module may import the roster or
    ship a switch. Changing business = logout + login, by signed ruling."""
    for path in _QUALIFY_DIR.glob("*.py"):
        if path.name.startswith("test_"):
            continue
        source = path.read_text(encoding="utf-8")
        assert "available_tenants" not in source, f"{path.name} resurrects the dev roster"
        assert "switch_tenant" not in source, f"{path.name} resurrects the tenant switch"


def test_access_token_is_backend_only() -> None:
    """The provider session token must never be a client-serialized var: leading
    underscore is Reflex's backend-only convention."""
    annotations = AuthState.__annotations__
    assert "_access_token" in annotations
    assert "access_token" not in annotations


def test_login_form_uses_literal_email() -> None:
    """Criterion 6: no email normalization anywhere in the auth path — the `+alias`
    IS the business disambiguation."""
    source = pathlib.Path(auth_state_module.__file__).read_text(encoding="utf-8")
    assert ".lower()" not in source
    assert 'replace("+"' not in source


# --------------------------------------------------------------------------------------
# Login robustness (2026-10-06)
# --------------------------------------------------------------------------------------


@pytest.fixture
def fresh_throttles(monkeypatch):
    from qualify_api.auth import AttemptThrottle

    login = AttemptThrottle(max_attempts=2, window_seconds=600)
    reset = AttemptThrottle(max_attempts=1, window_seconds=60)
    monkeypatch.setattr(auth_state_module, "login_throttle", login)
    monkeypatch.setattr(auth_state_module, "reset_request_throttle", reset)
    return login, reset


async def test_repeated_wrong_passwords_lock_the_email_with_the_real_wait(
    monkeypatch, fresh_throttles
) -> None:
    calls: list[str] = []
    provider = FakeAuthProvider()
    _use_fake_provider(monkeypatch, provider)
    original = provider.sign_in
    monkeypatch.setattr(provider, "sign_in", lambda e, p: calls.append(e) or original(e, p))
    state = _state()
    for _ in range(3):
        async for _ in AuthState.handle_login.fn(state, {"email": "a@b.co", "password": "x"}):
            raise AssertionError("a failed login must not navigate")
    assert len(calls) == 2  # the third attempt never reaches the provider
    assert "min" in state.auth_error


async def test_the_lock_ignores_the_email_capitalisation(monkeypatch, fresh_throttles) -> None:
    seen: list[str] = []

    def fake_login(email: str, password: str):
        seen.append(email)
        from qualify_api.auth import InvalidCredentials

        raise InvalidCredentials()

    monkeypatch.setattr(auth_state_module, "_login_blocking", fake_login)
    state = _state()
    for email in ("a@b.co", "A@b.co", "a@B.CO"):
        async for _ in AuthState.handle_login.fn(state, {"email": email, "password": "x" * 8}):
            pass
    assert seen == ["a@b.co", "A@b.co"]  # one window for every spelling, literal to the provider
    assert "min" in state.auth_error


async def test_an_outage_does_not_spend_the_operator_attempts(monkeypatch, fresh_throttles) -> None:
    from qualify_api.auth import AuthProviderError

    def provider_down(email: str, password: str):
        raise AuthProviderError("down")

    monkeypatch.setattr(auth_state_module, "_login_blocking", provider_down)
    state = _state()
    for _ in range(5):
        async for _ in AuthState.handle_login.fn(state, {"email": "a@b.co", "password": "x" * 8}):
            pass
    assert state.auth_error == auth_state_module._AUTH_DOWN  # never "wait N min"
    login, _ = fresh_throttles
    assert login.retry_after("a@b.co") == 0


async def test_login_trims_only_surrounding_whitespace(monkeypatch, fresh_throttles) -> None:
    seen: list[str] = []

    def fake_login(email: str, password: str):
        seen.append(email)
        from qualify_api.auth import InvalidCredentials

        raise InvalidCredentials()

    monkeypatch.setattr(auth_state_module, "_login_blocking", fake_login)
    state = _state()
    async for _ in AuthState.handle_login.fn(
        state, {"email": "  Hlrd1993+Polet@gmail.com ", "password": "x" * 8}
    ):
        pass
    assert seen == ["Hlrd1993+Polet@gmail.com"]  # case and +alias untouched


async def test_a_rate_limited_provider_is_not_reported_as_bad_credentials(
    monkeypatch, fresh_throttles
) -> None:
    from qualify_api.auth import RateLimited

    def fake_login(email: str, password: str):
        raise RateLimited()

    monkeypatch.setattr(auth_state_module, "_login_blocking", fake_login)
    state = _state()
    async for _ in AuthState.handle_login.fn(state, {"email": "a@b.co", "password": "x" * 8}):
        pass
    assert state.auth_error == auth_state_module._RATE_LIMITED


def test_login_copy_is_not_the_old_rule_text() -> None:
    source = (_QUALIFY_DIR / "auth_pages.py").read_text(encoding="utf-8")
    assert "Un login = un negocio" not in source
    assert 'href="/forgot"' in source
    assert '"current-password"' in source and '"new-password"' in source


# --------------------------------------------------------------------------------------
# Forgotten password (2026-10-06)
# --------------------------------------------------------------------------------------


async def test_reset_request_answers_the_same_for_any_email(monkeypatch, fresh_throttles) -> None:
    provider = FakeAuthProvider()  # nobody registered
    _use_fake_provider(monkeypatch, provider)
    state = _state()
    await AuthState.request_reset.fn(state, {"email": " nobody@b.co "})
    assert state.reset_sent_to == "nobody@b.co"
    assert state.auth_error == ""


async def test_reset_request_refuses_a_malformed_email(fresh_throttles) -> None:
    state = _state()
    await AuthState.request_reset.fn(state, {"email": "not-an-email"})
    assert state.reset_sent_to == "" and state.auth_error != ""


async def test_a_second_reset_request_within_a_minute_sends_nothing(
    monkeypatch, fresh_throttles
) -> None:
    provider = FakeAuthProvider()
    provider.seed_user("a@b.co", "password-123", tenant_id=None)
    _use_fake_provider(monkeypatch, provider)
    state = _state()
    for _ in range(2):
        await AuthState.request_reset.fn(state, {"email": "a@b.co"})
    assert len(provider.sent_resets) == 1
    assert state.reset_sent_to == "a@b.co"  # same screen, no hint it was throttled


def test_recovery_link_fragment_is_read_and_kept_backend_only() -> None:
    state = _state()
    AuthState.receive_recovery_link.fn(state, "#access_token=rec-tok&type=recovery&x=1")
    assert state.reset_link_state == "ready"
    assert state._recovery_token == "rec-tok"
    assert "_recovery_token" in AuthState.__annotations__
    assert "recovery_token" not in AuthState.__annotations__


def test_a_dead_recovery_link_is_an_error() -> None:
    state = _state()
    AuthState.receive_recovery_link.fn(state, "#error=access_denied&error_code=otp_expired")
    assert state.reset_link_state == "invalid"
    assert state.auth_error != ""


@pytest.mark.parametrize("fragment", ["", "#access_token=t&type=signup"])
def test_reset_opened_without_a_recovery_link_is_not_an_error(fragment: str) -> None:
    state = _state()
    AuthState.receive_recovery_link.fn(state, fragment)
    assert state.reset_link_state == "missing"
    assert state.auth_error == ""


def _rendered(component: rx.Component) -> str:
    return json.dumps(component.render(), default=str, ensure_ascii=False)


def test_the_reset_page_informs_a_missing_link_and_alerts_a_dead_one() -> None:
    from .auth_pages import reset_index

    page = _rendered(reset_index())
    missing = page[page.index(r"\"missing\"") : page.index(r"\"invalid\"")]
    assert "Abre el enlace que te enviamos por correo" in missing
    assert "blue" in missing and "tomato" not in missing
    assert "/forgot" in missing and "/login" in missing


def test_the_texts_from_one_business_per_login_are_gone() -> None:
    settings = (_QUALIFY_DIR / "settings_page.py").read_text(encoding="utf-8")
    pages = (_QUALIFY_DIR / "auth_pages.py").read_text(encoding="utf-8")
    assert "sal y entra con el correo" not in settings
    assert "Uno por negocio" not in pages


def test_settings_offers_switching_only_to_a_login_with_several_businesses() -> None:
    from .settings_page import settings_index

    page = _rendered(settings_index())
    text = page.index("desde el nombre de tu negocio")
    # the shell's header has its own gate far above: take the one that wraps this line
    gate = page.rindex('"cond_state"', 0, text)
    assert "can_switch_business" in page[gate : gate + 150]
    assert page.index('"true_value"', gate) < text < page.index('"false_value"', gate)


async def test_reset_without_a_link_token_does_not_call_the_provider(monkeypatch) -> None:
    monkeypatch.setattr(
        auth_state_module,
        "_complete_reset_blocking",
        lambda *a: (_ for _ in ()).throw(AssertionError("must not be called")),
    )
    state = _state()
    async for _ in AuthState.submit_new_password.fn(
        state, {"password": "new-password", "confirm": "new-password"}
    ):
        raise AssertionError("no navigation without a token")
    assert state.reset_link_state == "invalid"
    assert state.auth_error == auth_state_module.RESET_LINK_MISSING


async def test_an_expired_link_on_submit_flips_to_invalid(monkeypatch) -> None:
    from qualify_api.auth import SessionExpired

    def expired(*args):
        raise SessionExpired()

    monkeypatch.setattr(auth_state_module, "_complete_reset_blocking", expired)
    state = _state()
    state._recovery_token = "rec-tok"
    async for _ in AuthState.submit_new_password.fn(
        state, {"password": "new-password", "confirm": "new-password"}
    ):
        raise AssertionError("no navigation on an expired link")
    assert state.reset_link_state == "invalid" and state._recovery_token == ""


# --------------------------------------------------------------------------------------
# Change password (/settings)
# --------------------------------------------------------------------------------------


async def test_wrong_current_password_counts_against_the_login_throttle(
    monkeypatch, fresh_throttles
) -> None:
    login_throttle, _ = fresh_throttles
    provider = FakeAuthProvider()
    provider.seed_user("a@b.co", "password-123", tenant_id=None)
    _use_fake_provider(monkeypatch, provider)
    state = _state()
    state.user_email = "a@b.co"
    form = {"current_password": "wrong-one", "password": "new-password", "confirm": "new-password"}
    async for _ in AuthState.submit_password_change.fn(state, form):
        pass
    assert state.auth_error == "La contraseña actual no es correcta."
    assert state.password_saved is False
    login_throttle.note("a@b.co")  # one more failure reaches the limit of 2
    assert login_throttle.retry_after("a@b.co") > 0


async def test_password_change_success_swaps_the_session_token(
    monkeypatch, fresh_throttles
) -> None:
    provider = FakeAuthProvider()
    provider.seed_user("a@b.co", "password-123", tenant_id=None)
    _use_fake_provider(monkeypatch, provider)
    state = _state()
    state.user_email = "a@b.co"
    state._access_token = "old-token"
    form = {
        "current_password": "password-123",
        "password": "new-password",
        "confirm": "new-password",
    }
    events = [e async for e in AuthState.submit_password_change.fn(state, form)]
    assert events  # clears the form + toast
    assert state.password_saved is True and state.auth_error == ""
    assert state._access_token != "old-token" and provider.token_is_live(state._access_token)


async def test_settings_need_a_login_but_not_a_finished_brand_kit() -> None:
    state = _state()
    state.guest_tenant_id = _DRAFT
    assert await AuthState.require_session.fn(state) is not None  # a draft is not a login
    state.session_tenant_id = "a0000000-0000-4000-8000-000000000001"
    state._auth_user_id = _LOGIN
    state.brand_kit_complete = False
    assert await AuthState.require_session.fn(state) is None


# --------------------------------------------------------------------------------------
# Signup gate: invite-only (founder decision 2026-10-14)
# --------------------------------------------------------------------------------------


async def test_signup_page_is_closed_without_an_invite(monkeypatch) -> None:
    state = _state()
    monkeypatch.delenv("QUALIFY_SIGNUP_OPEN", raising=False)
    await AuthState.enter_signup.fn(state)
    assert state.signup_open is False and state.invite_state == ""
    monkeypatch.setenv("QUALIFY_SIGNUP_OPEN", "1")
    await AuthState.enter_signup.fn(state)
    assert state.signup_open is True


async def test_an_uninvited_signup_is_refused_before_the_provider(monkeypatch) -> None:
    monkeypatch.delenv("QUALIFY_SIGNUP_OPEN", raising=False)
    monkeypatch.setattr(
        auth_state_module,
        "register_business",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("gate must stop it first")),
    )
    state = _state()
    form = {"business_name": "Polet", "email": "a@b.co", "password": "x" * 8, "country": "VE"}
    async for _ in AuthState.handle_signup.fn(state, form):
        raise AssertionError("a refused signup must not navigate")
    assert "invitación" in state.auth_error


def test_the_signup_page_has_no_shared_code_field() -> None:
    source = (_QUALIFY_DIR / "auth_pages.py").read_text(encoding="utf-8")
    assert "signup_code" not in source and "Código de invitación" not in source


async def test_an_invite_for_another_email_is_refused(monkeypatch) -> None:
    from uuid import uuid4

    from qualify_api.auth import InviteView
    from qualify_api.auth import invites as invites_module

    view = InviteView(id=uuid4(), email="cliente@negocio.com", expires_at=None)  # type: ignore[arg-type]
    monkeypatch.setattr(invites_module, "lookup_invite", lambda token: view)
    state = _state()
    state._invite_token = "tok"
    form = {"business_name": "X", "email": "otro@negocio.com", "password": "x" * 8, "country": "CO"}
    async for _ in AuthState.handle_signup.fn(state, form):
        raise AssertionError("a refused signup must not navigate")
    assert "cliente@negocio.com" in state.auth_error


@pytest.mark.parametrize(
    ("query", "token"),
    [
        ({"invitacion": "tok-es"}, "tok-es"),  # what emails carry since 2026-10-21
        ({"invite": "tok-en"}, "tok-en"),  # a link sent before, still within its days
        ({"invitacion": "tok-es", "invite": "tok-en"}, "tok-es"),
        ({"invitacion": "", "invite": "tok-en"}, "tok-en"),
        ({}, ""),
    ],
)
def test_the_signup_reads_the_invite_under_either_name(query: dict, token: str) -> None:
    assert auth_state_module.invite_token_from_query(query) == token


def test_the_signup_is_served_at_registro_and_at_the_old_signup() -> None:
    from qualify_api.auth import LEGACY_SIGNUP_ROUTE, SIGNUP_ROUTE

    assert (SIGNUP_ROUTE, LEGACY_SIGNUP_ROUTE) == ("/registro", "/signup")
    source = (_QUALIFY_DIR / "Qualify.py").read_text(encoding="utf-8")
    start = source.index("for _signup_route in (SIGNUP_ROUTE, LEGACY_SIGNUP_ROUTE):")
    block = source[start : source.index(")", source.index("on_load", start)) + 1]
    assert "signup_index" in block and "route=_signup_route" in block
    assert "AuthState.enter_signup" in block


def test_invite_token_is_backend_only() -> None:
    assert "_invite_token" in AuthState.__annotations__
    assert "invite_token" not in AuthState.__annotations__


def test_an_adopting_signup_ends_on_tu_marca_esta_lista() -> None:
    """m-24842965: the signup that adopted the pre-login Brand Kit lands on the wizard's
    «Tu marca está lista» card, the same end a logged-in finish has — and the login's
    allow-list lets that route through."""
    assert auth_state_module.BRAND_READY_ROUTE in auth_state_module._POST_LOGIN_ROUTES
    assert auth_state_module.BRAND_READY_ROUTE.startswith("/brand/manual?")
    source = inspect.getsource(AuthState.handle_signup.fn)
    assert '"next": BRAND_READY_ROUTE if adopted else "/"' in source


# --------------------------------------------------------------------------------------
# m-24842967 (MARCA-3): the signup asks the country, never the zone or the currency
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("country", "timezone", "currency"),
    [
        ("CO", "America/Bogota", "COP"),
        ("UY", "America/Montevideo", "UYU"),
        ("VE", "America/Caracas", "USD"),  # founder decision 10
    ],
)
async def test_the_signup_deduces_zone_and_currency_from_the_country(
    monkeypatch, country: str, timezone: str, currency: str
) -> None:
    seen: dict[str, str] = {}

    def fake_signup(business_name, email, password, country_, timezone_, currency_, token=""):
        seen.update(country=country_, timezone=timezone_, currency=currency_)
        raise auth_state_module.SignupNotAllowed("stop here")

    monkeypatch.setattr(auth_state_module, "_signup_blocking", fake_signup)
    state = _state()
    form = {
        "business_name": "Polet",
        "email": "a@b.co",
        "password": "x" * 8,
        "country": country,
        # a stale page still posting the old fields is ignored
        "timezone": "Europe/Madrid",
        "currency": "EUR",
    }
    async for _ in AuthState.handle_signup.fn(state, form):
        raise AssertionError("a refused signup must not navigate")
    assert seen == {"country": country, "timezone": timezone, "currency": currency}


async def test_a_signup_without_country_asks_for_it(monkeypatch) -> None:
    def must_not_run(*args, **kwargs):
        raise AssertionError("must stop before the provider")

    monkeypatch.setattr(auth_state_module, "_signup_blocking", must_not_run)
    state = _state()
    form = {"business_name": "Polet", "email": "a@b.co", "password": "x" * 8}
    async for _ in AuthState.handle_signup.fn(state, form):
        raise AssertionError("a refused signup must not navigate")
    assert state.auth_error == "Elige el país de tu negocio: Colombia, Venezuela o Uruguay."
    assert state.is_authenticating is False


# m-24849194: an existing login accepts another business with its current password.


async def test_add_business_invite_opens_for_an_authenticated_session(monkeypatch) -> None:
    state = _state()
    state.session_tenant_id = "a0000000-0000-4000-8000-000000000001"
    from reflex.istate.data import ReflexURL, RouterData

    state.router = RouterData(url=ReflexURL("http://localhost/registro?invitacion=add-token"))
    monkeypatch.setattr(
        auth_state_module, "_invite_blocking", lambda token: ("a@b.co", "Polette", True)
    )
    event = await AuthState.enter_signup.fn(state)
    assert "history.replaceState" in str(event)
    assert state.invite_is_add_business and state.invite_state == "ok"
    assert state.invite_business == "Polette" and state._invite_token == "add-token"
    # Cleaning the URL must not bounce the owner out of the confirmation form.
    state.router = RouterData(url=ReflexURL("http://localhost/registro"))
    assert await AuthState.enter_signup.fn(state) is None


async def test_regular_invite_still_bounces_an_authenticated_session(monkeypatch) -> None:
    state = _state()
    state.session_tenant_id = "a0000000-0000-4000-8000-000000000001"
    from reflex.istate.data import ReflexURL, RouterData

    state.router = RouterData(url=ReflexURL("http://localhost/registro?invitacion=new-token"))
    monkeypatch.setattr(
        auth_state_module, "_invite_blocking", lambda token: ("a@b.co", "Polette", False)
    )
    assert "redirect" in str(await AuthState.enter_signup.fn(state))
    assert not state.invite_is_add_business


async def test_expired_add_business_invite_clears_the_previous_mode(monkeypatch) -> None:
    state = _state()
    state.invite_is_add_business = True
    state._invite_add_business = True
    from reflex.istate.data import ReflexURL, RouterData

    state.router = RouterData(url=ReflexURL("http://localhost/registro?invitacion=dead"))
    monkeypatch.setattr(auth_state_module, "_invite_blocking", lambda token: ("", "", False))
    await AuthState.enter_signup.fn(state)
    assert state.invite_state == "invalid" and not state.invite_is_add_business
    assert state._invite_token == ""


async def test_add_business_uses_only_current_password_and_preserves_session(
    monkeypatch, fresh_throttles
) -> None:
    from uuid import UUID

    from qualify_api.auth import RegisteredBusiness

    state = _state()
    tenant = "a0000000-0000-4000-8000-000000000001"
    state.session_tenant_id = tenant
    state._access_token = "verified-existing-token"
    state.invite_state = "ok"
    state.invite_is_add_business = True
    state._invite_add_business = True
    state.invite_email = "a@b.co"
    state._invite_email = "a@b.co"
    state.invite_business = "Polette"
    state._invite_token = "add-token"
    calls = []

    def confirm(password, token, access_token, has_session):
        calls.append((password, token, access_token, has_session))
        return RegisteredBusiness(UUID(int=2), UUID(int=3), "a@b.co", "Polette"), None

    monkeypatch.setattr(auth_state_module, "_add_business_blocking", confirm)
    events = [
        e
        async for e in AuthState.handle_signup.fn(
            state, {"password": "current", "email": "forged@b.co", "business_name": "Forged"}
        )
    ]
    assert calls == [("current", "add-token", "verified-existing-token", True)]
    assert state.session_tenant_id == tenant and state._access_token == "verified-existing-token"
    assert state.added_business_name == "Polette"
    assert not state.is_authenticating and state._invite_token == ""
    assert "reset()" in str(events[0])
    # A repeated event after success does not register anything else.
    await AuthState.enter_signup.fn(state)
    assert state.added_business_name == "Polette"


async def test_add_business_signs_an_anonymous_owner_into_the_verified_default_tenant(
    monkeypatch, fresh_throttles
) -> None:
    from uuid import UUID

    from qualify_api.auth import LoginResult, RegisteredBusiness

    tenant = UUID(int=1)
    login = LoginResult(tenant, UUID(int=2), UUID(int=3), "a@b.co", "Bianki", "tok")
    registered = RegisteredBusiness(UUID(int=4), UUID(int=2), "a@b.co", "Polette")
    state = _state()
    state.invite_is_add_business = True
    state._invite_add_business = True
    state.invite_email = "a@b.co"
    state._invite_email = "a@b.co"
    state._invite_token = "add-token"
    monkeypatch.setattr(auth_state_module, "_add_business_blocking", lambda *a: (registered, login))
    monkeypatch.setattr(auth_state_module, "_kit_complete_blocking", lambda t: True)
    # ADR 43: after the Alta the login's businesses are read again (now two)
    monkeypatch.setattr(
        auth_state_module,
        "_memberships_blocking",
        lambda auth_user_id: [(str(tenant), "Bianki"), (str(UUID(int=4)), "Polette")],
    )
    events = [e async for e in AuthState.handle_signup.fn(state, {"password": "current"})]
    assert state.session_tenant_id == str(tenant)
    assert state.added_business_name == "Polette" and state.auth_error == ""
    assert len(events) == 1 and "redirect" not in str(events[0])
    # the business just added is offered by «Cambiar de negocio» right away
    assert state.switch_options == [{"index": "1", "name": "Polette"}]
    assert state.added_business_next == "/"


async def test_add_business_wrong_password_keeps_invite_and_session(
    monkeypatch, fresh_throttles
) -> None:
    state = _state()
    state.invite_is_add_business = True
    state._invite_add_business = True
    state.invite_email = "a@b.co"
    state._invite_email = "a@b.co"
    state._invite_token = "add-token"
    state.session_tenant_id = "old-tenant"

    def reject(*args):
        raise auth_state_module.RegistrationInvalid(
            "Esa contraseña no coincide. Inténtalo otra vez."
        )

    monkeypatch.setattr(auth_state_module, "_add_business_blocking", reject)
    events = [e async for e in AuthState.handle_signup.fn(state, {"password": "bad"})]
    assert events == [] and state.added_business_name == ""
    assert state.auth_error == "Esa contraseña no coincide. Inténtalo otra vez."
    assert state._invite_token == "add-token" and state.session_tenant_id == "old-tenant"
    assert not state.is_authenticating


async def test_add_business_throttle_ignores_changes_to_the_display_email(
    monkeypatch, fresh_throttles
) -> None:
    throttle, _ = fresh_throttles
    state = _state()
    state.invite_is_add_business = True
    state._invite_add_business = True
    state._invite_email = "invited@b.co"
    state.invite_email = "changed@b.co"
    state._invite_token = "add-token"
    for _ in range(2):
        throttle.try_acquire("invited@b.co")

    def must_not_run(*args):
        raise AssertionError("the authoritative invited account is throttled")

    monkeypatch.setattr(auth_state_module, "_add_business_blocking", must_not_run)
    events = [e async for e in AuthState.handle_signup.fn(state, {"password": "bad"})]
    assert events == [] and "Demasiados intentos" in state.auth_error


def test_add_business_checks_token_identity_before_consuming_invite(monkeypatch) -> None:
    from uuid import uuid4

    from qualify_api.auth import InviteView

    provider = FakeAuthProvider()
    provider.seed_user("other@b.co", "password-123", tenant_id=uuid4())
    other = provider.sign_in("other@b.co", "password-123")
    view = InviteView(
        id=uuid4(), email="a@b.co", expires_at=None, business_name="Polette", is_add_business=True
    )  # type: ignore[arg-type]
    monkeypatch.setattr(auth_state_module, "lookup_invite", lambda token: view)
    _use_fake_provider(monkeypatch, provider)

    def must_not_register(*args, **kwargs):
        raise AssertionError("a different active identity must stop before registration")

    monkeypatch.setattr(auth_state_module, "register_business", must_not_register)
    with pytest.raises(auth_state_module.SignupNotAllowed, match="Cierra sesión"):
        auth_state_module._add_business_blocking("password-123", "token", other.access_token, True)


async def test_public_invite_mode_cannot_bypass_existing_session_identity_check(
    monkeypatch, fresh_throttles
) -> None:
    from uuid import uuid4

    from qualify_api.auth import InviteView

    provider = FakeAuthProvider()
    provider.seed_user("other@b.co", "password-123", tenant_id=uuid4())
    other = provider.sign_in("other@b.co", "password-123")
    view = InviteView(
        id=uuid4(), email="a@b.co", expires_at=None, business_name="Polette", is_add_business=True
    )  # type: ignore[arg-type]
    monkeypatch.setattr(auth_state_module, "lookup_invite", lambda token: view)
    _use_fake_provider(monkeypatch, provider)
    state = _state()
    state._invite_token = "token"
    state._invite_email = view.email
    state._invite_add_business = True
    state.invite_is_add_business = False  # the display var is not an authority
    state.session_tenant_id = str(other.tenant_id)
    state._access_token = other.access_token
    state.user_email = view.email  # nor is the session's display email

    def must_not_register(*args, **kwargs):
        raise AssertionError("the active account mismatch must be checked before mutation")

    monkeypatch.setattr(auth_state_module, "register_business", must_not_register)
    events = [
        e
        async for e in AuthState.handle_signup.fn(
            state,
            {"password": "password-123", "email": view.email, "country": "VE"},
        )
    ]
    assert events == [] and "Cierra sesión" in state.auth_error
    assert state.session_tenant_id == str(other.tenant_id)


def test_normal_signup_cannot_redeem_an_add_business_invitation(monkeypatch) -> None:
    from uuid import uuid4

    from qualify_api.auth import InviteView

    view = InviteView(
        id=uuid4(), email="a@b.co", expires_at=None, business_name="Polette", is_add_business=True
    )  # type: ignore[arg-type]
    monkeypatch.setattr(auth_state_module, "lookup_invite", lambda token: view)
    monkeypatch.setattr(auth_state_module, "authorize_signup", lambda email, token: view.id)
    with pytest.raises(auth_state_module.SignupNotAllowed, match="contraseña actual"):
        auth_state_module._signup_blocking(
            "Forged", view.email, "password-123", "VE", "America/Caracas", "USD", "token"
        )


def test_add_business_resolves_invite_fields_on_server(monkeypatch) -> None:
    from uuid import uuid4

    from qualify_api.auth import InviteView, RegisteredBusiness

    provider = FakeAuthProvider()
    provider.seed_user("a@b.co", "password-123", tenant_id=uuid4())
    current = provider.sign_in("a@b.co", "password-123")
    view = InviteView(
        id=uuid4(), email="a@b.co", expires_at=None, business_name="Polette", is_add_business=True
    )  # type: ignore[arg-type]
    monkeypatch.setattr(auth_state_module, "lookup_invite", lambda token: view)
    monkeypatch.setattr(auth_state_module, "authorize_signup", lambda email, token: view.id)
    _use_fake_provider(monkeypatch, provider)
    seen = {}

    def register(provider, **kwargs):
        seen.update(kwargs)
        return RegisteredBusiness(uuid4(), current.auth_user_id, view.email, view.business_name)

    monkeypatch.setattr(auth_state_module, "register_business", register)
    registered, login = auth_state_module._add_business_blocking(
        "password-123", "token", current.access_token, True
    )
    assert registered.business_name == "Polette" and login is None
    assert seen == {
        "email": "a@b.co",
        "business_name": "Polette",
        "password": "password-123",
        "invite_id": view.id,
        **auth_state_module._SIGNUP_DEFAULTS,
    }


@pytest.mark.parametrize("view", [None, "regular"])
def test_add_business_rejects_missing_or_regular_invitation(monkeypatch, view) -> None:
    from uuid import uuid4

    from qualify_api.auth import InviteView

    actual = (
        InviteView(id=uuid4(), email="a@b.co", expires_at=None)  # type: ignore[arg-type]
        if view
        else None
    )
    monkeypatch.setattr(auth_state_module, "lookup_invite", lambda token: actual)
    with pytest.raises(auth_state_module.SignupNotAllowed, match="invitación"):
        auth_state_module._add_business_blocking("password", "token", "", False)


def test_add_business_form_has_only_current_password() -> None:
    from .auth_pages import _add_business_form, _added_business

    form = str(_add_business_form())
    assert "current-password" in form and "new-password" not in form
    assert "Agregar negocio" in form and json.dumps("Contraseña actual")[1:-1] in form
    assert "business_name" not in form and "signup-country" not in form
    assert (
        "Te invitaron a manejar" in form
        and json.dumps("Escribe tu contraseña para confirmarlo.")[1:-1] in form
    )
    success = str(_added_business())
    assert "Listo. Ya puedes elegir" in success and "desde la parte de arriba." in success
    assert "Continuar" in success


def test_login_says_why_a_saved_link_sent_the_owner_there() -> None:
    """m-25362514: with `?volver=` the login explains the way back, not a lost account."""
    from Qualify.auth_pages import login_index

    page = str(login_index())
    assert "Al entrar, te llevamos de vuelta." in page
    assert "login_return" in page
