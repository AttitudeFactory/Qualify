"""`just shot` (dev/shot.py, m-25456134): what it refuses, and which database it writes.

No app, browser, database or network: only the decisions taken before any of them.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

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


@pytest.mark.parametrize(
    ("given", "base"),
    [
        ("http://localhost:3000", "http://localhost:3000"),
        ("http://127.0.0.1:3010/", "http://127.0.0.1:3010"),
        # only the scheme, host and port are kept, so the browser cannot read it otherwise
        ("http://evil.example\\@localhost:3000", None),
        ("http://localhost:3000/inbox?x=1", "http://localhost:3000"),
    ],
)
def test_the_base_url_is_cut_to_this_machine(
    shot: ModuleType, given: str, base: str | None
) -> None:
    if base is None:
        with pytest.raises(shot.Refusal):
            shot.local_base(given)
    else:
        assert shot.local_base(given) == base


@pytest.mark.parametrize(
    "url",
    [
        "https://app.qualify.la",
        "http://localhost.evil.example",
        "http://localhost:3000@evil.example",
        "http://127.0.0.1.evil.example",
        "http://0.0.0.0:3000",
        "localhost:3000",
        "file://localhost/etc/hosts",
        "http://localhost:puerto",
        "http://[::",
    ],
)
def test_anything_else_is_refused_before_anything_runs(
    shot: ModuleType, url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    ran: list[list[str]] = []
    monkeypatch.setattr(shot, "run_in_venv", lambda argv: ran.append(argv) or 0)

    assert shot.main(["/inbox", "--base-url", url]) == 1
    assert ran == []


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


def test_only_the_app_of_this_folder_is_used(
    shot: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("QUALIFY_LOCAL_APP_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(shot, "answers", lambda url, timeout: True)
    record = tmp_path / "instance-1.json"
    other = {"pid": 1, "ports": [3000, 8000], "folder": str(tmp_path / "another")}
    record.write_text(json.dumps(other), encoding="utf-8")

    with pytest.raises(shot.Refusal):
        shot.running_app()

    ours = {"pid": 2, "ports": [3010, 8010], "folder": os.path.normcase(str(shot.ROOT))}
    (tmp_path / "instance-2.json").write_text(json.dumps(ours), encoding="utf-8")

    assert shot.running_app() == "http://localhost:3010"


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
