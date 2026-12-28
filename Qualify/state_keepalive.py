"""Keep a live session's saved state on disk, so a worker restart does not log it out
(m-24946266).

Production runs Reflex's disk state manager (`deploy/docker-compose.prod.yml`, service
`reflex`): each substate of a tab is pickled to its own file under `.states/`, written
only when that substate changes. From time to time the manager deletes any file
older than `token_expiration` (1 h) by its mtime — whether or not the tab is still in
use. The login (`AuthState`) is written once, when the owner signs in, and rarely again,
so one hour later it exists only in memory. When the worker then dies (the 2026-11-03
OOM kill while reading a big logo) or a deploy restarts it, the tab reconnects to a
state with no login and lands on `/brand/start`.

The fix protects the tabs the manager itself counts as live: before each purge, the
files of every token touched within `token_expiration` get their mtime refreshed once
they are half that old. Nothing is rewritten and a restart finds the files of every live
tab; how long an idle tab's files are kept is described below.

Installed once from `Qualify.py`, before the app builds its state manager. The patch is
on a private Reflex method: `install()` refuses (and logs) when the pinned Reflex does
not have the shape it expects, and `test_state_keepalive.py` fails on such an upgrade.

The purge itself is our own walk (`purge_expired_files`, m-25414576): Reflex's lists one
`Path` per file of the states dir before looking at any, and thousands of them alive at
once trigger full garbage collections that stop the whole app. Ours reads one `os.scandir`
entry at a time, with the same rule; a test compares what the two delete.

Since Reflex 0.12 the purge returns when the next one is due and Reflex does not call it
before: up to an hour later. Ours is never due later than `REFRESH_EVERY_SECONDS`, because
the same call marks the tabs that logged in meanwhile, refreshes the live ones and retries a
failed protection.

Reflex runs the purge in an executor thread (`run_in_thread` → `run_in_executor`, which
does not copy contextvars), where its `RegistrationContext` is unset and
`BaseState.get_substates()` raises `LookupError` (m-24973694). The state tree is therefore
read from the registration context captured at `install()`, the one the app registers
its states in, whenever the running thread has none.

Logged-in tabs keep their files for `QUALIFY_SESSION_IDLE_SECONDS` (default 7 days,
founder 2026-11-30) instead of one hour. Memory is untouched: Reflex still drops a tab's
state from memory after `token_expiration` (1 h) without events and reloads it from its
files when the tab reconnects. While a tab is in memory and logged in
(`AuthState.session_tenant_id`), each pass writes a small marker next to its root file,
`<root>.session` (the names of its state files, mtime = the tab's last event). Before
every purge, the files a marker names are kept fresh until the marker is older than the
idle limit; then marker and files are deleted. A tab seen logged out (never logged in)
has no marker, so its files keep Reflex's 1 h. Logout calls `forget_tab`, which deletes
the tab's marker and files at once, so a crash inside the 2 s write debounce cannot
bring the login back. Markers are not `.pkl`, so Reflex's own purge ignores them; the
launcher (`serve_backend.py`) keeps them across a restart like the pickles. If the
protection pass fails as a whole, Reflex's purge is paused for at most
`MAX_PAUSED_PASSES` consecutive passes (about 10 min, a WARNING each), then runs anyway
with an ERROR: idle logged-in tabs may be lost, but the disk stays bounded. Markers are
written to `<marker>.tmp` and renamed, so a crash cannot leave a truncated one.
"""

from __future__ import annotations

import functools
import json
import logging
import math
import os
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from reflex.istate.manager.disk import StateManagerDisk
from reflex.istate.manager.token import BaseStateToken
from reflex_base.registry import RegistrationContext

logger = logging.getLogger(__name__)

#: How often the refresh walks the live tokens, and the longest wait between two purges.
REFRESH_EVERY_SECONDS = 60.0

#: Longest exception message kept in the log line.
_MESSAGE_LIMIT = 200
#: Distinct failure causes remembered, so a cause is logged once (bounded on purpose).
_REPORTED_LIMIT = 32

_INSTALLED_FLAG = "_qualify_keepalive"
_LAST_REFRESH_ATTR = "_qualify_keepalive_at"
_LAST_SESSIONS_ATTR = "_qualify_sessions_at"
#: False while the last protection pass failed: Reflex's purge waits for a good one.
_SESSIONS_OK_ATTR = "_qualify_sessions_ok"
_SESSIONS_FAILED_ATTR = "_qualify_sessions_failed"
#: Consecutive failed protection passes (one a minute) during which Reflex's purge is
#: paused; after that it runs anyway, so the disk stays bounded, with an ERROR.
MAX_PAUSED_PASSES = 10

#: The one setting for how long a logged-in tab may go without events and still come
#: back logged in (seconds). Read from the environment; 7 days when unset.
SESSION_IDLE_ENV = "QUALIFY_SESSION_IDLE_SECONDS"
DEFAULT_SESSION_IDLE_SECONDS = 7 * 24 * 60 * 60
#: Accepted range of the setting; anything else (nan, inf, ≤ 0, > a year) is refused.
MAX_SESSION_IDLE_SECONDS = 365 * 24 * 60 * 60
#: Suffix of the marker that lists a logged-in tab's state files (never `.pkl`).
SESSION_MARKER_SUFFIX = ".session"
_TEMP_SUFFIX = ".tmp"

#: The app's registration context, captured at `install()` for threads that have none.
_captured_registry: RegistrationContext | None = None
#: Failure causes already logged («Type: message»).
_reported: set[str] = set()
#: Insertion order of `_reported`, so the oldest cause is forgotten when it is full.
_reported_order: list[str] = []


def _registry() -> RegistrationContext:
    """The registration context of this thread, else the one captured at `install()`."""
    try:
        return RegistrationContext.get()
    except LookupError:
        if _captured_registry is None:
            raise LookupError(
                "no Reflex registration context in this thread and none captured at install"
            ) from None
        return _captured_registry


@functools.cache
def _state_tree(root: type) -> tuple[type, ...]:
    """Every state class under `root` (itself included), each once."""
    registry = _registry()
    seen: list[type] = []
    pending = [root]
    while pending:
        cls = pending.pop()
        if cls in seen:
            continue
        seen.append(cls)
        pending.extend(registry.get_substates(cls))
    return tuple(seen)


def _report_failure(exc: Exception) -> None:
    """Log a failed refresh once per distinct cause, with its message (paths and class
    names only: nothing here touches credentials)."""
    cause = f"{type(exc).__name__}: {str(exc)[:_MESSAGE_LIMIT]}"
    if cause in _reported:
        logger.debug("state keepalive: refresh failed again: %s", cause)
        return
    # Bounded and rotating: when full, the oldest cause is forgotten, so a new kind of
    # failure still warns once.
    while len(_reported) >= _REPORTED_LIMIT:
        oldest = _reported_order.pop(0) if _reported_order else next(iter(_reported))
        _reported.discard(oldest)
    _reported.add(cause)
    _reported_order.append(cause)
    logger.warning("state keepalive: refresh failed: %s", cause)


def live_state_paths(manager: StateManagerDisk, now: float) -> list[Path]:
    """The state files of every token the manager touched within `token_expiration`."""
    paths: list[Path] = []
    for last_touched, token in list(manager._token_last_touched.values()):
        if now - last_touched > manager.token_expiration:
            continue
        if isinstance(token, BaseStateToken):
            for cls in _state_tree(token.cls.get_root_state()):
                paths.append(manager.token_path(token.with_cls(cls)))
        else:
            paths.append(manager.token_path(token))
    return paths


def refresh(paths: Iterable[Path], now: float, older_than: float) -> int:
    """Set the mtime of each existing file older than `older_than` seconds to `now`."""
    refreshed = 0
    for path in paths:
        try:
            if now - path.stat().st_mtime > older_than:
                os.utime(path, (now, now))
                refreshed += 1
        except FileNotFoundError:
            continue  # a substate never written (never changed) has no file
    return refreshed


def keep_live_states(manager: StateManagerDisk, now: float | None = None) -> int:
    """One refresh pass, at most every `REFRESH_EVERY_SECONDS`. Never raises: the
    purge that follows must run whatever happens here."""
    now = time.time() if now is None else now
    if now - getattr(manager, _LAST_REFRESH_ATTR, 0.0) < REFRESH_EVERY_SECONDS:
        return 0
    try:
        paths = live_state_paths(manager, now)
        if paths:  # the boot-time purge (no tab yet) does not start the throttle
            setattr(manager, _LAST_REFRESH_ATTR, now)
        return refresh(paths, now, manager.token_expiration / 2)
    except Exception as exc:  # noqa: BLE001 — a failed refresh must not stop the purge
        # A failure waits the same interval before the next try, not every purge.
        setattr(manager, _LAST_REFRESH_ATTR, now)
        _report_failure(exc)
        return 0


#: Bad values of the setting already warned about (once each, not every minute).
_warned_idle_values: set[str] = set()


def session_idle_seconds() -> float:
    """`QUALIFY_SESSION_IDLE_SECONDS`, else 7 days. A value that is not a finite number
    in (0, 1 year] falls back to 7 days, with one warning per value."""
    raw = os.environ.get(SESSION_IDLE_ENV, "").strip()
    if not raw:
        return float(DEFAULT_SESSION_IDLE_SECONDS)
    try:
        value = float(raw)
    except ValueError:
        value = math.nan
    if math.isfinite(value) and 0 < value <= MAX_SESSION_IDLE_SECONDS:
        return value
    if raw not in _warned_idle_values and len(_warned_idle_values) < _REPORTED_LIMIT:
        _warned_idle_values.add(raw)
        logger.warning(
            "state keepalive: %s=%r is not a number of seconds in (0, %d]; using 7 days",
            SESSION_IDLE_ENV,
            raw[:_MESSAGE_LIMIT],
            MAX_SESSION_IDLE_SECONDS,
        )
    return float(DEFAULT_SESSION_IDLE_SECONDS)


def _is_logged_in(root: Any) -> bool:
    """Whether the tab's in-memory tree holds a session (`AuthState.session_tenant_id`)."""
    from .auth_state import AuthState

    pending = [root]
    while pending:
        state = pending.pop()
        if isinstance(state, AuthState):
            return bool(state.session_tenant_id)
        pending.extend(getattr(state, "substates", {}).values())
    return False


def marker_path(manager: StateManagerDisk, token: BaseStateToken) -> Path:
    """`<root state file>.session` of the tab `token` belongs to."""
    root_token = token.with_cls(token.cls.get_root_state())
    return manager.token_path(root_token).with_suffix(SESSION_MARKER_SUFFIX)


def _tab_file_names(manager: StateManagerDisk, token: BaseStateToken) -> list[str]:
    """The file name of every state class of the tab, as the app registers them now."""
    return [
        manager.token_path(token.with_cls(cls)).name
        for cls in _state_tree(token.cls.get_root_state())
    ]


def _mark_tab(manager: StateManagerDisk, last_touched: float, token: BaseStateToken) -> None:
    root = manager.states.get(token.cache_key)
    if root is None:
        return
    marker = marker_path(manager, token)
    if not _is_logged_in(root):
        marker.unlink(missing_ok=True)
        return
    # Rewritten whenever the list changed (a release added or renamed a state class).
    content = json.dumps({"files": _tab_file_names(manager, token)})
    try:
        current = marker.read_text(encoding="utf-8")
    except FileNotFoundError:
        current = None
    if current != content:
        _write_atomically(marker, content)
    if marker.stat().st_mtime < last_touched:
        os.utime(marker, (last_touched, last_touched))
    # A logout that landed while this ran (`forget_tab` may have deleted the marker
    # just before it was written) must not leave the marker behind.
    if not _is_logged_in(root):
        marker.unlink(missing_ok=True)


def _temp_marker(marker: Path) -> Path:
    """`<stem>.session.tmp`: neither `.pkl` (Reflex's purge) nor `.session` (ours)."""
    return marker.with_name(marker.name + _TEMP_SUFFIX)


def _write_atomically(marker: Path, content: str) -> None:
    """Temp file in the same directory, then `os.replace`: never a truncated marker."""
    temp = _temp_marker(marker)
    try:
        temp.write_text(content, encoding="utf-8")
        os.replace(temp, marker)
    finally:
        temp.unlink(missing_ok=True)


def _remove_stale_temps(states_dir: Path, now: float) -> None:
    """Temp markers a crash left behind (older than a pass)."""
    for temp in states_dir.glob(f"*{SESSION_MARKER_SUFFIX}{_TEMP_SUFFIX}"):
        try:
            if now - temp.stat().st_mtime > REFRESH_EVERY_SECONDS:
                temp.unlink()
        except FileNotFoundError:
            continue


def mark_live_sessions(manager: StateManagerDisk) -> None:
    """Write/refresh the marker of each in-memory logged-in tab; drop it when the tab
    is in memory and logged out. A failure on one tab is logged and skips only that tab."""
    for last_touched, token in list(manager._token_last_touched.values()):
        if not isinstance(token, BaseStateToken):
            continue
        try:
            _mark_tab(manager, last_touched, token)
        except FileNotFoundError:
            continue  # a logout (`forget_tab`) removed the marker meanwhile: normal
        except Exception as exc:  # noqa: BLE001 — one tab must not stop the others
            _report_failure(exc)


def _safe_state_name(name: object) -> str | None:
    """A marker entry that is a plain `.pkl` file name in the states dir, else None."""
    if not isinstance(name, str) or not name.endswith(".pkl"):
        return None
    if name != Path(name).name or name.startswith("."):
        return None
    return name


def _state_file(client_token: str, cls: type) -> Path:
    """Reflex's own path rule, on its states dir, without needing the live manager."""
    from reflex.utils import prerequisites

    disk = SimpleNamespace(states_directory=prerequisites.get_states_dir().absolute())
    return StateManagerDisk.token_path(disk, BaseStateToken(ident=client_token, cls=cls))  # type: ignore[arg-type]


def root_state_file(client_token: str) -> Path:
    """Where the root state of a tab is saved, if it is."""
    from reflex.state import State

    return _state_file(client_token, State)


def forget_tab(client_token: str) -> int:
    """Logout: delete the tab's marker and every state file it has on disk, now, so a
    crash before the debounced write of the reset state cannot restore the login. The
    reset state in memory is written again afterwards as an ordinary (1 h) tab. Never
    raises; returns how many files were deleted."""
    from reflex.state import State

    if not client_token:
        return 0
    try:
        deleted = 0
        paths = [root_state_file(client_token).with_suffix(SESSION_MARKER_SUFFIX)]
        paths += [_state_file(client_token, cls) for cls in _state_tree(State)]
        for path in paths:
            try:
                path.unlink()
                deleted += 1
            except FileNotFoundError:
                continue
        return deleted
    except Exception as exc:  # noqa: BLE001 — logout must go on
        _report_failure(exc)
        return 0


def _protect_one(
    states_dir: Path, marker: Path, now: float, idle: float, refresh_after: float
) -> int:
    """Refresh (or, past `idle`, delete) the files of one marker. A marker that vanished
    is normal; a corrupt one is deleted (its files fall back to Reflex's 1 h)."""
    try:
        age = now - marker.stat().st_mtime
        names = json.loads(marker.read_text(encoding="utf-8"))["files"]
        if not isinstance(names, list):
            raise TypeError("files is not a list")
    except FileNotFoundError:
        return 0
    except (ValueError, KeyError, TypeError):
        logger.warning("state keepalive: corrupt session marker %s deleted", marker.name)
        marker.unlink(missing_ok=True)
        return 0
    paths = [states_dir / safe for name in names if (safe := _safe_state_name(name))]
    if age > idle:
        for path in paths:
            path.unlink(missing_ok=True)
        marker.unlink(missing_ok=True)
        return 0
    return refresh(paths, now, refresh_after)


def protect_marked_files(manager: StateManagerDisk, now: float, idle: float) -> int:
    """Keep the files of marked tabs fresh until their marker is `idle` old; then delete
    marker and files. A failure on one marker skips only that marker (logged); only a
    failure to list the states dir fails the pass. Returns how many files were refreshed."""
    idle = max(idle, float(manager.token_expiration))
    states_dir = manager.states_directory
    refreshed = 0
    markers = list(states_dir.glob(f"*{SESSION_MARKER_SUFFIX}"))  # may raise: pass fails
    try:
        _remove_stale_temps(states_dir, now)
    except Exception as exc:  # noqa: BLE001 — leftovers are not worth failing the pass
        _report_failure(exc)
    for marker in markers:
        try:
            refreshed += _protect_one(states_dir, marker, now, idle, manager.token_expiration / 2)
        except Exception as exc:  # noqa: BLE001 — one marker must not stop the others
            _report_failure(exc)
    return refreshed


def keep_logged_in_sessions(manager: StateManagerDisk, now: float | None = None) -> bool:
    """One marker pass, at most every `REFRESH_EVERY_SECONDS` (the first one, at boot,
    always runs before Reflex's purge). Marking failures are per tab and per marker;
    protection runs regardless. Returns whether Reflex's purge may run: False after a
    pass that failed as a whole, for at most `MAX_PAUSED_PASSES` consecutive passes —
    then the purge runs again (an ERROR says idle sessions may be lost). Never raises."""
    now = time.time() if now is None else now
    if now - getattr(manager, _LAST_SESSIONS_ATTR, 0.0) < REFRESH_EVERY_SECONDS:
        return getattr(manager, _SESSIONS_OK_ATTR, True)
    setattr(manager, _LAST_SESSIONS_ATTR, now)
    try:
        mark_live_sessions(manager)
    except Exception as exc:  # noqa: BLE001 — protection below still runs
        _report_failure(exc)
    try:
        protect_marked_files(manager, now, session_idle_seconds())
    except Exception as exc:  # noqa: BLE001 — pause the purge rather than purge unprotected
        failed = getattr(manager, _SESSIONS_FAILED_ATTR, 0) + 1
        setattr(manager, _SESSIONS_FAILED_ATTR, failed)
        cause = f"{type(exc).__name__}: {str(exc)[:_MESSAGE_LIMIT]}"
        if failed > MAX_PAUSED_PASSES:
            # Once a minute while it lasts: the disk must stay bounded.
            logger.error(
                "state keepalive: session protection failed %d passes in a row (%s); "
                "purging expired states anyway, idle logged-in sessions may be lost",
                failed,
                cause,
            )
            setattr(manager, _SESSIONS_OK_ATTR, True)
            return True
        # Once per failed pass (a minute), never per purge.
        logger.warning(
            "state keepalive: session protection failed (%s); the purge of expired "
            "states is paused (%d/%d)",
            cause,
            failed,
            MAX_PAUSED_PASSES,
        )
        setattr(manager, _SESSIONS_OK_ATTR, False)
        return False
    setattr(manager, _SESSIONS_FAILED_ATTR, 0)
    setattr(manager, _SESSIONS_OK_ATTR, True)
    return True


def purge_expired_files(manager: StateManagerDisk) -> float:
    """Reflex's purge without listing the states dir first (m-25414576): delete the state
    files, and the temp files an interrupted write left, older than `token_expiration`. A
    file that vanishes meanwhile is skipped. Returns the seconds until the next one can
    expire, at most `token_expiration`."""
    expiration = manager.token_expiration
    next_in = float(expiration)
    with os.scandir(manager.states_directory) as entries:
        for entry in entries:
            if not entry.name.endswith((".pkl", _TEMP_SUFFIX)):
                continue
            try:
                age = time.time() - entry.stat().st_mtime
                if age > expiration:
                    os.unlink(entry.path)
                else:
                    next_in = min(next_in, expiration - age)
            except FileNotFoundError:
                continue  # a logout (`forget_tab`) or a write got there first
    return next_in


def install() -> bool:
    """Wrap `StateManagerDisk._purge_expired_states` so live tabs are refreshed first,
    then purge with `purge_expired_files`.
    Idempotent; False (and a warning) when this Reflex lacks what the patch relies on.
    Also captures the app's registration context for the purge's executor thread."""
    global _captured_registry
    _captured_registry = RegistrationContext.ensure_context()
    _state_tree.cache_clear()  # a hot reload re-registers the state classes
    original: Callable[[Any], None] | None = getattr(
        StateManagerDisk, "_purge_expired_states", None
    )
    if original is None or not hasattr(StateManagerDisk, "_maybe_purge_expired_states"):
        logger.warning("state keepalive: Reflex purges in another way; not installed")
        return False
    if getattr(original, _INSTALLED_FLAG, False):
        return True

    @functools.wraps(original)
    def _purge_expired_states(self: StateManagerDisk) -> tuple[int, float]:
        expiration = self.token_expiration  # before the walk: a change during it scans again
        next_in = REFRESH_EVERY_SECONDS
        keep_live_states(self)
        # Not while the protection fails: the purge is paused (bounded, MAX_PAUSED_PASSES).
        if keep_logged_in_sessions(self):
            next_in = min(next_in, purge_expired_files(self))
        # Counted from now, not from the start of the walk, so the next call is never a
        # moment too early for the once-a-minute passes above.
        return expiration, time.monotonic() + next_in

    setattr(_purge_expired_states, _INSTALLED_FLAG, True)
    StateManagerDisk._purge_expired_states = _purge_expired_states  # type: ignore[method-assign]
    return True
