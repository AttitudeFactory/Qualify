"""`just shot` (dev/shot.py, m-25456134): what it refuses, and which database it writes.

No app, browser, database or network: only the decisions taken before any of them.
"""

from __future__ import annotations

import importlib.util
import inspect
import json
import os
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def shot() -> Iterator[ModuleType]:
    sys.path.insert(0, str(ROOT / "dev"))
    spec = importlib.util.spec_from_file_location("shot", ROOT / "dev" / "shot.py")
    assert spec and spec.loader
    loaded = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(loaded)
        yield loaded
    finally:
        sys.path.remove(str(ROOT / "dev"))


def test_no_other_app_can_be_asked_for(shot: ModuleType) -> None:
    with pytest.raises(SystemExit):
        shot.main(["/inbox", "--base-url", "http://localhost:3000"])


def test_without_the_app_of_this_folder_nothing_runs(
    shot: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("QUALIFY_LOCAL_APP_STATE_DIR", str(tmp_path))
    ran: list[list[str]] = []
    monkeypatch.setattr(shot, "run_in_venv", lambda argv: ran.append(argv) or 0)

    assert shot.main(["/inbox"]) == 1
    assert ran == []


class _Elsewhere:
    """A page that ends somewhere else, whatever is asked; anything else on it fails."""

    url = "about:blank"

    def __init__(self, ends: str) -> None:
        self.ends = ends

    def set_default_timeout(self, milliseconds: int) -> None:
        pass

    def goto(self, url: str) -> None:
        self.url = self.ends


class _Context:
    def __init__(self, page: _Elsewhere) -> None:
        self.page = page

    def new_page(self) -> _Elsewhere:
        return self.page


@pytest.mark.parametrize(
    "ends",
    [
        "https://app.qualify.la/login",
        "http://localhost:3001/login",
        "https://localhost:3000/login",
        "http://localhost:3000.evil.example/login",
    ],
)
@pytest.mark.parametrize("form", ["sign_in", "sign_up", "picture"])
def test_a_page_outside_the_app_gets_no_form_and_no_picture(
    shot: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, ends: str, form: str
) -> None:
    base = "http://localhost:3000"
    page = _Elsewhere(ends)
    monkeypatch.setattr(shot, "settle", lambda page: None)

    with pytest.raises(shot.Refusal):
        if form == "sign_in":
            shot.sign_in(_Context(page), base, "a@example.com")
        elif form == "sign_up":
            shot.sign_up(_Context(page), base)
        else:  # the screen asked for, once already signed in
            monkeypatch.setattr(shot, "saved_account", lambda: {"email": "a", "tenant": "b"})
            monkeypatch.setattr(shot, "sign_in", lambda context, base, email: page)
            shot.take(None, base, "/inbox", tmp_path / "a.png", False)


def test_a_route_must_start_at_the_root(shot: ModuleType) -> None:
    # Glued to the base URL, this one would change the host.
    with pytest.raises(shot.Refusal):
        shot.screen_route("@evil.example")
    assert shot.screen_route("/inbox") == "/inbox"


def test_the_login_and_the_brand_kit_are_not_the_screen_asked_for(shot: ModuleType) -> None:
    base = "http://localhost:3000"

    assert shot.turned_away(f"{base}/login?volver=%2Finbox", "/inbox")
    assert shot.turned_away(f"{base}/brand?desde=inbox", "/inbox")
    assert shot.turned_away(f"{base}/brand/start", "/")
    assert not shot.turned_away(f"{base}/brand/kit", "/brand/kit")
    assert not shot.turned_away(f"{base}/planner?x=1", "/publish")


def test_a_database_of_another_machine_is_refused(
    shot: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(shot, "venv_tool", lambda name: str(ROOT / ".venv" / "bin" / name))
    monkeypatch.setattr(shot, "is_worktree", lambda: False)
    monkeypatch.setenv("QUALIFY_APP_DSN", "postgresql+psycopg://a:b@db.example:5432/qualify")

    # The script writes the Brand Kit straight to the database: only one of this machine.
    with pytest.raises(shot.Refusal):
        shot.venv_env()


@pytest.mark.parametrize(
    "query",
    [
        "host=db.example",
        "hostaddr=10.0.0.1",
        "service=production",
        "sslmode=disable&host=db.example",
        "%68ost=db.example",
    ],
)
def test_a_database_redirected_by_its_query_is_refused_before_anything_is_written(
    shot: ModuleType, monkeypatch: pytest.MonkeyPatch, query: str
) -> None:
    wrote: list[str] = []
    monkeypatch.setattr(shot, "brand_kit_writer", lambda: wrote.append)
    dsn = f"postgresql+psycopg://a:b@localhost:5432/qualify?{query}"
    monkeypatch.setenv("QUALIFY_ADMIN_DSN", dsn)

    with pytest.raises(shot.Refusal):
        shot.finish_brand_kit("http://localhost:3000", "a@example.com")
    with pytest.raises(shot.Refusal):
        shot.sign_up(None, "http://localhost:3000")
    assert wrote == []


def test_a_redirected_default_database_is_refused_too(
    shot: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    # No DSN in the shell: the default says localhost, and libpq would go elsewhere.
    monkeypatch.setenv("PGHOSTADDR", "10.0.0.1")

    with pytest.raises(shot.Refusal):
        shot.require_local_databases({})


def test_the_e2e_harness_is_imported_without_temp_folders(
    shot: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The real conftest, with Playwright faked: CI's offline job does not install it.
    playwright = ModuleType("playwright.sync_api")
    playwright.expect = None
    monkeypatch.setitem(sys.modules, "playwright", ModuleType("playwright"))
    monkeypatch.setitem(sys.modules, "playwright.sync_api", playwright)
    monkeypatch.setitem(sys.modules, "tests.e2e.conftest", None)  # so that it is removed after
    monkeypatch.delitem(sys.modules, "tests.e2e.conftest")
    for name in ("QUALIFY_E2E_OBJECTS_DIR", "QUALIFY_E2E_SWITCHES"):
        monkeypatch.setenv(name, "")
        monkeypatch.delenv(name)
    made: list[str] = []
    monkeypatch.setattr(tempfile, "mkdtemp", lambda *args, **kwargs: made.append("folder") or "x")
    store = os.environ.get("QUALIFY_OBJECT_STORE_DIR")

    write = shot.brand_kit_writer()

    assert made == []
    # m-25460583: importing it must not move the rest of this process to the fake bucket
    assert os.environ.get("QUALIFY_OBJECT_STORE_DIR") == store
    assert write.__name__ == "_finish_brand_kit"
    assert list(inspect.signature(write).parameters) == ["email"]


@contextmanager
def _held(shot: ModuleType, path: Path, record: dict[str, Any]) -> Iterator[None]:
    """A record as a live `just app` leaves it: locked."""
    path.write_text(json.dumps(record), encoding="utf-8")
    with path.open("r+", encoding="utf-8") as file:
        assert shot._local_app().lock(file, wait=False)
        yield


def test_only_the_app_of_this_folder_is_used(
    shot: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("QUALIFY_LOCAL_APP_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(shot, "answers", lambda url, timeout: True)
    here = os.path.normcase(str(shot.ROOT))
    other = {"pid": 1, "ports": [3000, 8000], "folder": str(tmp_path / "another")}
    # What a killed app of this folder left behind: nobody holds it.
    left = tmp_path / "instance-0.json"
    left.write_text(json.dumps({"pid": 0, "ports": [3020, 8020], "folder": here}))

    with _held(shot, tmp_path / "instance-1.json", other):
        with pytest.raises(shot.Refusal):
            shot.running_app()

        ours = {"pid": 2, "ports": [3010, 8010], "folder": here}
        with _held(shot, tmp_path / "instance-2.json", ours):
            assert shot.running_app() == "http://localhost:3010"

    assert left.exists()


def test_a_half_written_account_is_no_account(
    shot: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Ctrl+C while it is being written: the next run signs up again.
    monkeypatch.setattr(shot, "ACCOUNT_FILE", tmp_path / "shot.json")
    shot.ACCOUNT_FILE.write_text('{"email": "capt', encoding="utf-8")

    assert shot.saved_account() is None


def test_the_picture_goes_to_the_ignored_folder(shot: ModuleType) -> None:
    assert shot.default_image("/") == ROOT / ".local" / "shots" / "inicio.png"
    assert shot.default_image("/brand/kit?a=1").name == "brand-kit-a-1.png"
