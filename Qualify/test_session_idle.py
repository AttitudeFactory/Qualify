"""A logged-in tab comes back logged in after up to `QUALIFY_SESSION_IDLE_SECONDS` (7 days)
without events, across restarts; memory is still released after Reflex's 1 h and an
anonymous tab keeps the 1 h on disk too."""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import os
import time
from pathlib import Path

import pytest
import reflex as rx
from reflex.istate.manager.disk import StateManagerDisk
from reflex.istate.manager.token import BaseStateToken
from reflex.utils import prerequisites

from . import serve_backend
from . import state_keepalive as keepalive
from .auth_state import AuthState
from .test_serve_backend import _prod_args, _ServerWouldStart, states_dir  # noqa: F401

HOUR = 60 * 60
DAY = 24 * HOUR


def _manager() -> StateManagerDisk:
    return StateManagerDisk(token_expiration=HOUR, _write_debounce_seconds=0.0)


@pytest.fixture
def states(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    monkeypatch.setattr(prerequisites, "get_states_dir", lambda: tmp_path)
    monkeypatch.delenv(keepalive.SESSION_IDLE_ENV, raising=False)
    keepalive.install()
    return tmp_path


def _token(ident: str) -> BaseStateToken:
    return BaseStateToken(ident=ident, cls=AuthState)


def _open_tab(manager: StateManagerDisk, ident: str, tenant: str, secret: str = "") -> None:
    """A tab's AuthState in memory, set and written to disk as an event would."""

    async def go() -> None:
        token = _token(ident)
        root = await manager.get_state(token)
        auth = await root.get_state(AuthState)
        auth.session_tenant_id = tenant
        auth._access_token = secret
        await manager.set_state_for_substate(token.with_cls(rx.State), root)

    asyncio.run(go())


def _age_everything(states: Path, seconds: float) -> None:
    then = time.time() - seconds
    for path in states.iterdir():
        os.utime(path, (then, then))


def _forget_in_memory(manager: StateManagerDisk, ident: str) -> None:
    """What Reflex does to a tab after `token_expiration` without events."""
    manager._purge_token(_token(ident))
    assert _token(ident).cache_key not in manager.states


def _purge_now(manager: StateManagerDisk) -> None:
    for attr in (keepalive._LAST_REFRESH_ATTR, keepalive._LAST_SESSIONS_ATTR):
        setattr(manager, attr, 0.0)
    manager._purge_expired_states()


def _auth_on_disk(manager: StateManagerDisk, ident: str) -> AuthState:
    async def go() -> AuthState:
        root = await manager.get_state(_token(ident))
        return await root.get_state(AuthState)

    return asyncio.run(go())


def _auth_file(manager: StateManagerDisk, ident: str) -> Path:
    return manager.token_path(_token(ident))


def test_the_setting_is_one_env_var_with_a_7_day_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(keepalive.SESSION_IDLE_ENV, raising=False)
    assert keepalive.session_idle_seconds() == 7 * DAY
    monkeypatch.setenv(keepalive.SESSION_IDLE_ENV, "3600")
    assert keepalive.session_idle_seconds() == HOUR


def test_a_logged_in_tab_idle_for_days_reloads_logged_in_from_disk(states: Path) -> None:
    manager = _manager()
    _open_tab(manager, "tab", "tenant-1")
    _purge_now(manager)  # the pass while the tab is live writes its marker
    assert keepalive.marker_path(manager, _token("tab")).exists()

    _forget_in_memory(manager, "tab")  # memory is released after 1 h, as before
    _age_everything(states, 3 * DAY)
    _purge_now(manager)

    assert _auth_file(manager, "tab").exists()
    assert _auth_on_disk(manager, "tab").session_tenant_id == "tenant-1"


def test_an_anonymous_tab_still_expires_after_an_hour(states: Path) -> None:
    manager = _manager()
    _open_tab(manager, "visitor", "", secret="not-a-login")
    assert _auth_file(manager, "visitor").exists()
    _purge_now(manager)
    assert not keepalive.marker_path(manager, _token("visitor")).exists()

    _forget_in_memory(manager, "visitor")
    _age_everything(states, 2 * HOUR)
    _purge_now(manager)

    assert not _auth_file(manager, "visitor").exists()


def test_a_logged_in_tab_is_deleted_after_the_idle_limit(states: Path) -> None:
    manager = _manager()
    _open_tab(manager, "tab", "tenant-1")
    _purge_now(manager)
    _forget_in_memory(manager, "tab")
    _age_everything(states, 7 * DAY + HOUR)

    _purge_now(manager)

    assert list(states.iterdir()) == []
    assert _auth_on_disk(manager, "tab").session_tenant_id == ""


def test_logout_drops_the_marker_and_the_token_from_disk_at_once(states: Path) -> None:
    manager = _manager()
    _open_tab(manager, "tab", "tenant-1", secret="supabase-access-token")
    _purge_now(manager)
    assert b"supabase-access-token" in _auth_file(manager, "tab").read_bytes()

    # logout: `AuthState.logout` resets the state, which the manager writes at once
    # (after the 2 s debounce in production)
    _open_tab(manager, "tab", "", secret="")
    assert b"supabase-access-token" not in _auth_file(manager, "tab").read_bytes()
    _purge_now(manager)
    assert not keepalive.marker_path(manager, _token("tab")).exists()

    _forget_in_memory(manager, "tab")
    _age_everything(states, 2 * HOUR)
    _purge_now(manager)
    assert not _auth_file(manager, "tab").exists()


def test_a_logged_in_tab_survives_the_production_restart_path(
    states_dir: Path,  # noqa: F811 — the launcher's start-up over a seeded states dir
) -> None:
    keepalive.install()
    manager = _manager()
    _open_tab(manager, "tab", "tenant-1")
    _purge_now(manager)
    _age_everything(states_dir, 2 * DAY)
    # the container stops; the new one starts through the launcher, then the app's
    # manager boots and purges
    with pytest.raises(_ServerWouldStart):
        serve_backend.main(_prod_args())
    restarted = _manager()

    assert _auth_on_disk(restarted, "tab").session_tenant_id == "tenant-1"


# --- review fixes -----------------------------------------------------------------


def test_logout_handlers_forget_the_tab_on_disk_right_after_the_reset() -> None:
    for handler in (AuthState.logout, AuthState.leave_business_choice):
        source = inspect.getsource(handler.fn)
        assert source.index("self.reset()") < source.index("forget_tab, client_token"), (
            handler.fn.__name__
        )


def test_a_logout_whose_debounced_write_is_lost_stays_logged_out(states: Path) -> None:
    """SIGKILL/OOM inside the 2 s debounce: the reset never reached disk, but the files
    were already deleted by `forget_tab`, so the reload is logged out."""
    manager = _manager()
    _open_tab(manager, "tab", "tenant-1", secret="supabase-access-token")
    _purge_now(manager)
    assert keepalive.marker_path(manager, _token("tab")).exists()

    assert keepalive.forget_tab("tab") >= 2  # marker + AuthState file
    # (the reset is only in memory: the process dies before writing it)
    restarted = _manager()

    assert list(states.iterdir()) == []
    assert _auth_on_disk(restarted, "tab").session_tenant_id == ""


def test_a_flushed_logout_then_a_quick_restart_keeps_only_the_1_h(states: Path) -> None:
    manager = _manager()
    _open_tab(manager, "tab", "tenant-1")
    _purge_now(manager)
    keepalive.forget_tab("tab")
    _open_tab(manager, "tab", "", secret="written-after-logout")  # the flushed reset
    restarted = _manager()  # within the 60 s pass interval
    _age_everything(states, 2 * HOUR)
    _purge_now(restarted)

    assert list(states.iterdir()) == []


def test_forget_tab_without_a_token_does_nothing(states: Path) -> None:
    (states / "other.pkl").write_bytes(b"x")
    assert keepalive.forget_tab("") == 0
    assert (states / "other.pkl").exists()


def test_a_failure_marking_one_tab_does_not_unprotect_the_others(
    states: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manager = _manager()
    _open_tab(manager, "good", "tenant-1")
    _purge_now(manager)  # marker written
    _open_tab(manager, "bad", "tenant-2")
    original = keepalive._mark_tab

    def flaky(mgr: StateManagerDisk, last: float, token: BaseStateToken) -> None:
        if token.ident == "bad":
            raise OSError("disk full")
        original(mgr, last, token)

    monkeypatch.setattr(keepalive, "_mark_tab", flaky)
    _forget_in_memory(manager, "good")
    _age_everything(states, 2 * HOUR)
    _purge_now(manager)

    assert _auth_file(manager, "good").exists()


def test_a_failed_protection_pass_skips_the_purge_until_one_succeeds(
    states: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manager = _manager()
    _open_tab(manager, "tab", "tenant-1")
    _purge_now(manager)
    _forget_in_memory(manager, "tab")
    _age_everything(states, 2 * HOUR)
    real = keepalive.protect_marked_files

    def broken(*_args: object) -> int:
        raise OSError("states dir unreadable")

    monkeypatch.setattr(keepalive, "protect_marked_files", broken)
    _purge_now(manager)
    manager._purge_expired_states()  # a purge ~2 s later, inside the pass interval
    assert _auth_file(manager, "tab").exists(), "purged while unprotected"

    monkeypatch.setattr(keepalive, "protect_marked_files", real)
    _purge_now(manager)
    assert _auth_file(manager, "tab").exists()


def test_the_marker_follows_the_tab_s_state_classes(states: Path) -> None:
    """A release that adds or renames a state class: the marker written before it must
    be brought up to date once the tab is in memory again."""
    manager = _manager()
    _open_tab(manager, "tab", "tenant-1")
    marker = keepalive.marker_path(manager, _token("tab"))
    marker.write_text(json.dumps({"files": ["stale.pkl"]}), encoding="utf-8")

    _purge_now(manager)

    names = json.loads(marker.read_text(encoding="utf-8"))["files"]
    assert _auth_file(manager, "tab").name in names
    assert "stale.pkl" not in names


def test_unsafe_marker_entries_are_skipped_not_fatal(states: Path) -> None:
    manager = _manager()
    keep = states / "keep.pkl"
    keep.write_bytes(b"x")
    marker = states / f"abc{keepalive.SESSION_MARKER_SUFFIX}"
    marker.write_text(
        json.dumps({"files": ["..", "", "../x.pkl", ".hidden.pkl", 3, "keep.pkl"]}),
        encoding="utf-8",
    )
    _age_everything(states, 2 * HOUR)
    os.utime(marker, None)  # the tab was seen just now

    _purge_now(manager)

    assert keep.exists()
    assert states.exists()


@pytest.mark.parametrize("raw", ["nan", "inf", "-inf", "-5", "0", str(10 * 365 * DAY), "soon"])
def test_a_bad_idle_setting_falls_back_and_warns_once(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, raw: str
) -> None:
    monkeypatch.setattr(keepalive, "_warned_idle_values", set())
    monkeypatch.setenv(keepalive.SESSION_IDLE_ENV, raw)
    with caplog.at_level(logging.WARNING, logger=keepalive.__name__):
        assert keepalive.session_idle_seconds() == 7 * DAY
        assert keepalive.session_idle_seconds() == 7 * DAY
    assert len([r for r in caplog.records if keepalive.SESSION_IDLE_ENV in r.getMessage()]) == 1


# --- second review ----------------------------------------------------------------


@pytest.mark.parametrize("handler", ["logout", "leave_business_choice"])
async def test_the_real_logout_handlers_forget_the_tab_on_disk(
    states: Path, monkeypatch: pytest.MonkeyPatch, handler: str
) -> None:
    """Runs the handler itself (provider faked as in test_auth_state.py; the business
    substates' reset, bound to a live EventContext there, is stubbed)."""
    from qualify_api.auth import FakeAuthProvider
    from reflex.istate.data import RouterData
    from reflex_base import constants

    from . import auth_state as auth_state_module

    monkeypatch.setattr(auth_state_module, "default_auth_provider", FakeAuthProvider)

    async def no_business_states(self: AuthState) -> None:
        return None

    monkeypatch.setattr(AuthState, "_reset_business_states", no_business_states)
    seen: list[str] = []
    real_forget = keepalive.forget_tab

    def spy(client_token: str) -> int:
        seen.append(client_token)
        return real_forget(client_token)

    monkeypatch.setattr(auth_state_module, "forget_tab", spy)

    manager = _manager()
    await asyncio.to_thread(_open_tab, manager, "tab-7", "tenant-1", "supabase-access-token")
    await asyncio.to_thread(_purge_now, manager)
    assert keepalive.marker_path(manager, _token("tab-7")).exists()

    state = AuthState()
    state.session_tenant_id = "tenant-1"
    state.router = RouterData.from_router_data({constants.RouteVar.CLIENT_TOKEN: "tab-7"})
    async for _event in getattr(AuthState, handler).fn(state):
        pass

    assert seen == ["tab-7"]
    assert state.session_tenant_id == ""
    assert not keepalive.marker_path(manager, _token("tab-7")).exists()
    assert not _auth_file(manager, "tab-7").exists()


def test_a_corrupt_marker_is_dropped_and_the_purge_still_runs(states: Path) -> None:
    manager = _manager()
    _open_tab(manager, "good", "tenant-1")
    _open_tab(manager, "visitor", "", secret="anon")
    _purge_now(manager)
    bad = states / f"corrupt{keepalive.SESSION_MARKER_SUFFIX}"
    bad.write_bytes(b"\\xff{not json")
    _forget_in_memory(manager, "good")
    _forget_in_memory(manager, "visitor")
    _age_everything(states, 2 * HOUR)
    os.utime(keepalive.marker_path(manager, _token("good")), None)

    _purge_now(manager)

    assert _auth_file(manager, "good").exists()
    assert not _auth_file(manager, "visitor").exists(), "the purge did not run"
    assert not bad.exists()


def test_a_failing_marker_skips_only_itself(states: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    manager = _manager()
    _open_tab(manager, "good", "tenant-1")
    _open_tab(manager, "visitor", "", secret="anon")
    _purge_now(manager)
    (states / f"locked{keepalive.SESSION_MARKER_SUFFIX}").write_text('{"files": []}')
    real = keepalive._protect_one

    def flaky(folder: Path, marker: Path, *rest: float) -> int:
        if marker.name.startswith("locked"):
            raise PermissionError("locked")
        return real(folder, marker, *rest)

    monkeypatch.setattr(keepalive, "_protect_one", flaky)
    _forget_in_memory(manager, "good")
    _forget_in_memory(manager, "visitor")
    _age_everything(states, 2 * HOUR)
    os.utime(keepalive.marker_path(manager, _token("good")), None)

    _purge_now(manager)

    assert _auth_file(manager, "good").exists()
    assert not _auth_file(manager, "visitor").exists(), "the purge did not run"


def test_the_purge_pause_is_logged_every_pass_and_bounded(
    states: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    manager = _manager()
    anon = states / "anon.pkl"

    def broken(*_args: object) -> int:
        raise OSError("states dir unreadable")

    monkeypatch.setattr(keepalive, "protect_marked_files", broken)
    with caplog.at_level(logging.WARNING, logger=keepalive.__name__):
        for _ in range(keepalive.MAX_PAUSED_PASSES):
            anon.write_bytes(b"x")
            _age_everything(states, 2 * HOUR)
            _purge_now(manager)
            assert anon.exists()
        _purge_now(manager)  # one more failed pass: the purge runs anyway
    assert not anon.exists()
    paused = [r for r in caplog.records if "purge of expired states is paused" in r.message]
    assert len(paused) == keepalive.MAX_PAUSED_PASSES
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1 and "may be lost" in errors[0].getMessage()


def test_a_marker_removed_by_logout_mid_pass_is_not_a_warning(
    states: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    manager = _manager()
    _open_tab(manager, "tab", "tenant-1")

    def vanished(*_args: object) -> None:
        raise FileNotFoundError("marker gone")

    monkeypatch.setattr(keepalive, "_mark_tab", vanished)
    with caplog.at_level(logging.WARNING, logger=keepalive.__name__):
        _purge_now(manager)
    assert not caplog.records


def test_the_warn_once_memory_is_bounded_and_rotates(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    full = [f"OSError: {i}" for i in range(keepalive._REPORTED_LIMIT)]
    monkeypatch.setattr(keepalive, "_reported", set(full))
    monkeypatch.setattr(keepalive, "_reported_order", list(full))
    with caplog.at_level(logging.WARNING, logger=keepalive.__name__):
        keepalive._report_failure(OSError("new kind"))
        keepalive._report_failure(OSError("new kind"))
    assert [r.getMessage() for r in caplog.records] == [
        "state keepalive: refresh failed: OSError: new kind"
    ]
    assert len(keepalive._reported) == keepalive._REPORTED_LIMIT
    assert "OSError: 0" not in keepalive._reported  # the oldest was forgotten


def test_markers_are_written_atomically_and_stale_temps_cleaned(
    states: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manager = _manager()
    _open_tab(manager, "tab", "tenant-1")
    marker = keepalive.marker_path(manager, _token("tab"))
    real_replace = os.replace

    def crash(*_args: object) -> None:
        raise OSError("killed mid-write")

    marker.write_text(json.dumps({"files": ["old.pkl"]}), encoding="utf-8")
    monkeypatch.setattr(keepalive.os, "replace", crash)
    _purge_now(manager)  # the rewrite fails before the rename
    assert json.loads(marker.read_text(encoding="utf-8")) == {"files": ["old.pkl"]}
    assert not keepalive._temp_marker(marker).exists()

    monkeypatch.setattr(keepalive.os, "replace", real_replace)
    leftover = keepalive._temp_marker(marker)
    leftover.write_text("{trunc", encoding="utf-8")
    _age_everything(states, 2 * keepalive.REFRESH_EVERY_SECONDS)
    os.utime(marker, None)
    _purge_now(manager)
    assert not leftover.exists()
    assert _auth_file(manager, "tab").name in json.loads(marker.read_text())["files"]
