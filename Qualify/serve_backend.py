"""Start the Reflex backend without wiping the saved per-tab states (m-25142806).

Production runs one Reflex worker with the disk state manager: every tab's state — the
login included, which lives only in backend state (`Qualify/auth_state.py`) — is pickled
under `.states/`, on the named volume `reflex_states`. But `reflex run` deletes every file
in that directory before it starts the server (`reflex.reflex._run` calls
`reflex.istate.manager.reset_disk_state_manager()`, Reflex 0.12.1), so each deploy, OOM
kill or restart logged out everyone with the app open, volume and keepalive
(`Qualify/state_keepalive.py`) notwithstanding.

This launcher is `reflex run` with that one step neutralised: it swaps the reset for a
function that only logs how many state files it keeps, then calls the very same click
CLI with the same arguments (`python -m Qualify.serve_backend --env prod --backend-only
--backend-port 8000` ≡ `reflex run --env prod --backend-only --backend-port 8000`). Env,
port, worker count (`GRANIAN_WORKERS`), `_skip_compile` for backend-only and the purge of
expired files (by mtime, `token_expiration`) are Reflex's own, unchanged.

It fails loudly, before anything starts, when the installed Reflex no longer has the
shape the swap relies on (the function renamed or moved, or `_run` no longer importing
it from its module at call time): a silent fallback would wipe the states again.
`Qualify/test_serve_backend.py` pins the same assumption against the installed Reflex
and runs the real start-up phase over a pre-seeded states directory.

`python -m Qualify.serve_backend --check` starts nothing: it exits non-zero for whatever
would make the real start exit at once, the key of the browser sessions included. `migrate`
runs it first (`deploy/docker-compose.prod.yml`), so such a release stops the deploy while
the previous one is still serving (m-25419925).
"""

from __future__ import annotations

import inspect
import logging
import os
import sys
from collections.abc import Callable, Sequence

logger = logging.getLogger("qualify.serve_backend")

#: Where Reflex defines the reset, and the name `reflex.reflex._run` imports it by.
RESET_MODULE = "reflex.istate.manager"
RESET_NAME = "reset_disk_state_manager"
#: The argument that only checks (see the module docstring).
CHECK_FLAG = "--check"
#: The import `_run` must still do at call time for the swap to take effect.
RESET_IMPORT = f"from {RESET_MODULE} import {RESET_NAME}"

_KEEP_FLAG = "_qualify_keeps_states"


class ReflexShapeError(RuntimeError):
    """The installed Reflex no longer starts the way this launcher relies on."""


def check_reflex_shape() -> None:
    """Raise `ReflexShapeError` unless `_run` still resets the states dir through
    `reflex.istate.manager.reset_disk_state_manager`, imported inside `_run`."""
    import importlib

    import reflex.reflex as cli_module

    manager_module = importlib.import_module(RESET_MODULE)
    if not callable(getattr(manager_module, RESET_NAME, None)):
        raise ReflexShapeError(f"{RESET_MODULE}.{RESET_NAME} is gone")
    run_impl = getattr(cli_module, "_run", None)
    if run_impl is None:
        raise ReflexShapeError("reflex.reflex._run is gone")
    run_source = inspect.getsource(run_impl)
    if RESET_IMPORT not in run_source or f"{RESET_NAME}()" not in run_source:
        raise ReflexShapeError(f"reflex.reflex._run no longer does `{RESET_IMPORT}` and calls it")
    # Anywhere else in the CLI module the name would be bound at import time, out of
    # reach of the swap.
    module_source = inspect.getsource(cli_module)
    if module_source.count(RESET_NAME) != run_source.count(RESET_NAME):
        raise ReflexShapeError(f"reflex.reflex uses {RESET_NAME} outside _run")


def _keep_states() -> None:
    """Stands in for `reset_disk_state_manager`: keeps the files, says how many."""
    from reflex.utils import prerequisites

    states_dir = prerequisites.get_states_dir()
    kept = sum(1 for p in states_dir.iterdir() if p.suffix == ".pkl") if states_dir.exists() else 0
    logger.info(
        "serve_backend: keeping %d saved tab state file(s) in %s (m-25142806)", kept, states_dir
    )


setattr(_keep_states, _KEEP_FLAG, True)


def install() -> Callable[[], None]:
    """Check the shape, then swap the reset for `_keep_states`. Returns the original.
    Idempotent."""
    import importlib

    check_reflex_shape()
    manager_module = importlib.import_module(RESET_MODULE)
    original = getattr(manager_module, RESET_NAME)
    if getattr(original, _KEEP_FLAG, False):
        return original
    setattr(manager_module, RESET_NAME, _keep_states)
    return original


def _json_mode_requested(args: Sequence[str]) -> bool:
    """`reflex run` in JSON-log mode re-executes itself as `python -m reflex …`, a fresh
    process the swap does not reach. Parsed by Reflex's own `REFLEX_LOG_JSON` setting;
    a value Reflex cannot parse counts as requested (refuse rather than guess)."""
    if "--json" in args:
        return True
    if not os.environ.get("REFLEX_LOG_JSON", "").strip():
        return False
    from reflex_base.environment import environment

    try:
        return bool(environment.REFLEX_LOG_JSON.get())
    except Exception:  # noqa: BLE001 — unparseable: refuse to start
        return True


def check_session_key() -> None:
    """Exit unless Reflex accepts REFLEX_SECRET_KEY, every part of `new,old` included. Reflex's
    own rule, so it cannot drift from it; its message names the variable, never the value."""
    from reflex_base.environment import environment
    from reflex_base.session import ensure_secret_key

    if environment.REFLEX_SECRET_KEY.get() is None:
        raise SystemExit("serve_backend: REFLEX_SECRET_KEY is not set (openssl rand -hex 32)")
    try:
        ensure_secret_key()
    except ValueError as exc:
        raise SystemExit(f"serve_backend: {exc} (openssl rand -hex 32)") from None


def _launcher_logger() -> logging.Logger:
    """The launcher's own stderr handler. The root logger is left untouched: Granian's
    workers inherit it, and `Qualify/Qualify.py`'s `basicConfig` (with timestamps) only
    applies while the root logger has no handler."""
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return logger


def main(argv: Sequence[str] | None = None) -> None:
    """`reflex run <argv>` without the states wipe; with `--check`, only the checks."""
    args = list(sys.argv[1:] if argv is None else argv)
    if _json_mode_requested(args):
        raise SystemExit(
            "serve_backend: JSON log mode makes `reflex run` re-execute itself as "
            "`python -m reflex`, a process this launcher does not patch, so it would start "
            "by deleting the saved states; unset REFLEX_LOG_JSON / drop --json (m-25142806)"
        )
    try:
        install()
    except ReflexShapeError as exc:
        raise SystemExit(
            f"serve_backend: refusing to start, it cannot keep the saved states: {exc}. "
            "Check reflex.reflex._run in the installed Reflex (m-25142806)"
        ) from exc
    if args == [CHECK_FLAG]:
        check_session_key()
        print("serve_backend: ready to start")
        return
    _launcher_logger()

    from reflex.reflex import cli

    cli.main(args=["run", *args], prog_name="reflex")


if __name__ == "__main__":
    main()
