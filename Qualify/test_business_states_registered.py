"""Every business substate is known to Reflex once the app is imported.

`business_state_classes()` imports its classes lazily, at login. A state no module loaded at
start-up imports is unknown to Reflex's state tree, and `get_state(ThatState)` at login fails
with «is not cached and cannot be accessed without redis» (live test of m-25112921: the
`ClipWaitState` of the avatars). Run in a fresh interpreter: what the app imports at start-up
is the question, not what this test session has already loaded.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

_CODE = """
import reflex as rx
import Qualify.Qualify  # the app, as `reflex run` loads it


def walk(cls, found):
    for sub in cls.get_substates():
        if sub not in found:
            found.add(sub)
            walk(sub, found)


known = set()
walk(rx.State, known)  # what the app knows BEFORE the lazy imports of login
from Qualify.auth_state import business_state_classes

#: Loaded by a page while it compiles (`reflex_compile_check.py`), not by the bare import:
#: working on main. A state that nothing imports at all (ClipWaitState was one) must fail here.
COMPILED_LATER = {"GenGalleryPickState"}
missing = [
    c.__name__
    for c in business_state_classes()
    if c not in known and c.__name__ not in COMPILED_LATER
]
print("MISSING:" + ",".join(missing))
"""


def test_every_business_state_is_imported_when_the_app_starts() -> None:
    root = Path(__file__).resolve().parent.parent
    # pytest's `pythonpath` (pyproject.toml) is in `sys.path`, not in the environment: hand it
    # on, so the fresh interpreter loads this checkout's packages (CI exports no PYTHONPATH)
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONPATH": os.pathsep.join(sys.path)}
    done = subprocess.run(  # noqa: S603 — our own interpreter, a fixed script
        [sys.executable, "-c", _CODE],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    line = next(x for x in done.stdout.splitlines() if x.startswith("MISSING:"))
    assert line == "MISSING:", f"states the app does not import at start-up: {line}"
