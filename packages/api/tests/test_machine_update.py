"""dev/machine-update.py against temp git repos and fake `uv` / `ps` on PATH (m-25398258).

Offline and hermetic: PATH holds only a temp bin dir (stubs and a link to git), so the real
`uv`, processes and checkout are never touched. POSIX only (shebang stubs, symlinks).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "dev" / "machine-update.py"

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="shebang stubs and symlinks")

# `--check` answers from the `outdated` file; a real sync removes it.
STUB_UV = """import os, sys
d = os.environ["STUB_DIR"]
with open(os.path.join(d, "uv.log"), "a") as fh:
    fh.write(" ".join(sys.argv[1:]) + "\\n")
outdated = os.path.join(d, "outdated")
if "--check" in sys.argv:
    if os.path.exists(outdated):
        sys.stderr.write(" - anthropic==1.15.0\\n + anthropic==2.3.0\\n"
                         "The environment is outdated; run `uv sync`\\n")
        sys.exit(1)
    sys.exit(0)
if os.path.exists(outdated):
    os.remove(outdated)
"""

# Each call prints ps.txt; `ps.after` (if present) replaces it for the next call.
STUB_PS = """import os
d = os.environ["STUB_DIR"]
path = os.path.join(d, "ps.txt")
if os.path.exists(path):
    print(open(path).read(), end="")
    after = os.path.join(d, "ps.after")
    if os.path.exists(after):
        os.replace(after, path)
"""


def _git(cwd: Path, *args: str) -> str:
    out = subprocess.run(
        ["git", "-C", str(cwd), "-c", "user.email=t@t", "-c", "user.name=t", *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return out.stdout.strip()


def _commit(repo: Path, files: dict[str, str], message: str = "change") -> None:
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "--allow-empty", "-m", message)


def _stub(path: Path, body: str) -> None:
    path.write_text(f"#!{sys.executable}\n{body}")
    path.chmod(0o755)


@pytest.fixture
def env(tmp_path: Path) -> dict:
    git = shutil.which("git")
    if not git:
        pytest.skip("git not available")
    origin = tmp_path / "origin"
    origin.mkdir()
    _git(origin, "init", "-q", "-b", "main")
    _commit(origin, {"uv.lock": "v1\n", ".gitignore": ".venv\n", "app.py": "1\n"}, "init")
    main = tmp_path / "clone"
    _git(tmp_path, "clone", "-q", str(origin), str(main))
    worktree = tmp_path / "wt"
    _git(main, "worktree", "add", "-q", "-b", "feature", str(worktree))

    stub, bin_dir = tmp_path / "stub", tmp_path / "bin"
    stub.mkdir()
    bin_dir.mkdir()
    _stub(bin_dir / "uv", STUB_UV)
    _stub(bin_dir / "ps", STUB_PS)
    (bin_dir / "git").symlink_to(git)

    site = main / ".venv" / "lib" / "python3.12" / "site-packages"
    site.mkdir(parents=True)
    (site / "anthropic-1.15.0.dist-info").mkdir()
    (main / ".venv" / "bin").mkdir()
    _stub(main / ".venv" / "bin" / "python", "")  # the import check

    run_env = {
        "PATH": str(bin_dir),
        "HOME": str(tmp_path),
        "STUB_DIR": str(stub),
        "QUALIFY_UPDATE_EXACT_PATH": "1",
        "QUALIFY_UPDATE_WAIT_SECONDS": "3",
    }
    main = main.resolve()
    return {
        "origin": origin,
        "main": main,
        "wt": worktree,
        "stub": stub,
        "bin": bin_dir,
        "site": site,
        "venv": main / ".venv",
        "state": main / ".git" / "qualify-machine-update",
        "env": run_env,
    }


def _run(env: dict, *args: str, stdin: str = "") -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=env["wt"],
        env=env["env"],
        input=stdin,
        capture_output=True,
        text=True,
        timeout=60,
    )


def _hook(env: dict) -> str:
    """Hook mode with the background refresh throttled away: a deterministic reading."""
    env["state"].mkdir(exist_ok=True)
    (env["state"] / "checked").touch()
    result = _run(env, stdin=json.dumps({"cwd": str(env["wt"])}))
    assert result.returncode == 0, result.stderr
    return result.stdout


def _refresh(env: dict) -> None:
    result = _run(env, "--background", str(env["main"]))
    assert result.returncode == 0, result.stderr


def _publish(env: dict, files: dict[str, str]) -> None:
    _commit(env["origin"], files)
    _git(env["main"], "fetch", "-q", "origin", "main")


def _head(env: dict) -> str:
    return _git(env["main"], "rev-parse", "HEAD")


def _uv_calls(env: dict) -> list[str]:
    log = env["stub"] / "uv.log"
    return log.read_text().splitlines() if log.exists() else []


def _syncs(env: dict) -> list[str]:
    return [c for c in _uv_calls(env) if "--check" not in c]


def test_silent_when_current(env) -> None:
    _refresh(env)
    assert _hook(env) == ""


def test_small_irrelevant_drift_is_silent_and_relevant_one_warns(env) -> None:
    _publish(env, {"app.py": "2\n"})
    assert _hook(env) == ""
    _publish(env, {"uv.lock": "v2\n", ".claude/agents/x.md": "x\n"})
    out = _hook(env)
    assert out.count("\n") == 1
    assert "2 commits" in out and "uv.lock, .claude" in out and "just actualizar" in out


def test_many_commits_warn_even_without_relevant_files(env) -> None:
    for _ in range(50):
        _git(env["origin"], "commit", "-q", "--allow-empty", "-m", "x")
    _git(env["main"], "fetch", "-q", "origin", "main")
    assert "50 commits" in _hook(env)


def test_environment_drift_is_reported_until_it_stops_applying(env) -> None:
    (env["stub"] / "outdated").touch()
    _refresh(env)
    assert "anthropic 1.15.0 → 2.3.0" in _hook(env)
    # Someone updated the environment since: the stored result is not repeated.
    (env["site"] / "anthropic-1.15.0.dist-info").rename(env["site"] / "anthropic-2.3.0.dist-info")
    assert _hook(env) == ""


@pytest.mark.parametrize("change", ["lock", "head"])
def test_stored_result_is_dropped_when_lock_or_head_change(env, change) -> None:
    (env["stub"] / "outdated").touch()
    _refresh(env)
    if change == "lock":
        (env["main"] / "uv.lock").write_text("edited\n")
    else:
        _git(env["main"], "commit", "-q", "--allow-empty", "-m", "own")
    assert _hook(env) == ""


def test_hook_refreshes_detached_then_throttles(env) -> None:
    payload = json.dumps({"cwd": str(env["wt"])})
    (env["stub"] / "outdated").touch()
    assert _run(env, stdin=payload).stdout == ""
    state = env["state"] / "state.json"
    deadline = time.monotonic() + 30
    while not state.exists() and time.monotonic() < deadline:
        time.sleep(0.1)
    assert "anthropic" in _run(env, stdin=payload).stdout
    time.sleep(0.5)
    assert len(_uv_calls(env)) == 1


@pytest.mark.parametrize("breakage", ["fetch", "uv", "state", "venv"])
def test_hook_never_breaks(env, breakage) -> None:
    if breakage == "fetch":
        _git(env["main"], "remote", "set-url", "origin", str(env["main"] / "nowhere"))
    elif breakage == "uv":
        (env["bin"] / "uv").unlink()
    elif breakage == "state":
        env["state"].mkdir()
        (env["state"] / "state.json").write_text("{not json")
    else:
        shutil.rmtree(env["venv"])
    if breakage != "venv":
        _refresh(env)
    if breakage == "state":
        (env["state"] / "state.json").write_text('{"drift": ["x"]}')
    assert _hook(env) == ""


@pytest.mark.parametrize("name", ["CLAUDE_CODE_REMOTE", "CI"])
def test_hook_is_silent_in_cloud_and_ci(env, name) -> None:
    _publish(env, {"uv.lock": "v2\n"})
    env["env"][name] = "true"
    assert _hook(env) == ""


def test_check_exits_1_when_behind(env) -> None:
    assert _run(env, "--check").returncode == 0
    _publish(env, {"app.py": "2\n"})
    result = _run(env, "--check")
    assert result.returncode == 1 and "descargado: 1" in result.stdout


def test_now_from_a_worktree_updates_the_main_checkout_and_env(env) -> None:
    _commit(env["origin"], {"uv.lock": "v2\n", "migrations/postgres/versions/0002_x.py": ""})
    (env["main"] / "notes.txt").write_text("untracked")
    (env["stub"] / "outdated").touch()
    wt_head = _git(env["wt"], "rev-parse", "HEAD")

    result = _run(env, "--now")

    assert result.returncode == 0, result.stdout + result.stderr
    assert _head(env) == _git(env["origin"], "rev-parse", "HEAD")
    assert _git(env["wt"], "rev-parse", "HEAD") == wt_head
    assert (env["main"] / "notes.txt").read_text() == "untracked"
    assert "just migrate" in result.stdout
    [sync] = _syncs(env)
    assert f"--project {env['main']} --locked --inexact" in sync and "--group" not in sync
    [saved] = env["state"].glob("versions-*.txt")
    assert saved.read_text() == "anthropic==1.15.0\n" and str(saved) in result.stdout


def test_ml_group_is_kept_when_torch_is_installed(env) -> None:
    (env["site"] / "torch-2.14.1.dist-info").mkdir()
    (env["stub"] / "outdated").touch()
    assert _run(env, "--now").returncode == 0
    assert all(c.endswith("--group ml") for c in _uv_calls(env))
    assert len(_syncs(env)) == 1


@pytest.mark.parametrize("problem", ["dirty", "branch", "commits"])
def test_now_refuses_to_touch_the_checkout(env, problem) -> None:
    _commit(env["origin"], {"uv.lock": "v2\n"})
    if problem == "dirty":
        (env["main"] / "app.py").write_text("mine\n")
    elif problem == "branch":
        _git(env["main"], "checkout", "-q", "-b", "other")
    else:
        _commit(env["main"], {"mine.py": "1\n"})
    (env["stub"] / "outdated").touch()
    head = _head(env)

    result = _run(env, "--now")

    assert result.returncode == 1 and "no lo toqué" in result.stdout
    assert _head(env) == head
    # The env is synced only when the checkout's lock is plainly main's own.
    assert len(_syncs(env)) == (1 if problem == "dirty" else 0)


def test_colliding_untracked_file_is_preserved_and_reported(env) -> None:
    _commit(env["origin"], {"new.txt": "theirs"})
    (env["main"] / "new.txt").write_text("mine")
    result = _run(env, "--now")
    assert result.returncode == 1 and "new.txt" in result.stdout
    assert (env["main"] / "new.txt").read_text() == "mine"


def test_failed_fetch_does_not_end_as_current(env) -> None:
    _git(env["main"], "remote", "set-url", "origin", str(env["main"] / "nowhere"))
    result = _run(env, "--now")
    assert result.returncode == 1 and "no pude descargar" in result.stdout


def _ps_line(pid: int, command: str, elapsed: str = "00:05", ppid: int = 1) -> str:
    return f"{pid:>6} {ppid:>6} {elapsed:>11} {command}\n"


def _in_use(env: dict, *extra: str) -> None:
    (env["stub"] / "outdated").touch()
    python = f"{env['venv']}/bin/python"
    (env["stub"] / "ps.txt").write_text(
        _ps_line(999001, f"{python} {env['venv']}/bin/reflex run --token SECRET-1")
        + _ps_line(999002, f"{python} -c run(password='SECRET-2')")
        + _ps_line(999003, f"{python} -m qualify_api.x SECRET-3")
        # Ignored: this test process (a parent of the script) and a shell that names the path.
        + _ps_line(os.getpid(), f"{python} -m pytest")
        + _ps_line(999004, f"/bin/zsh -c {python} x.py")
        + "".join(extra)
    )


def test_venv_in_use_refuses_without_printing_arguments(env) -> None:
    _in_use(env)
    result = _run(env, "--now")
    assert result.returncode == 1 and not _syncs(env)
    assert "999001" in result.stdout and "python reflex" in result.stdout
    assert "python -m qualify_api.x" in result.stdout
    assert "SECRET" not in result.stdout
    assert "999004" not in result.stdout and f"{os.getpid()}  " not in result.stdout


def test_esperar_waits_for_processes_to_finish(env) -> None:
    _in_use(env)
    (env["stub"] / "ps.after").write_text("")
    result = _run(env, "--now", "--esperar")
    assert result.returncode == 0, result.stdout
    assert len(_syncs(env)) == 1


def test_forzar_updates_anyway(env) -> None:
    _in_use(env)
    result = _run(env, "--now", "--forzar")
    assert result.returncode == 0, result.stdout
    assert len(_syncs(env)) == 1 and "999001" in result.stdout


def test_unlistable_processes_require_forzar(env) -> None:
    (env["bin"] / "ps").unlink()
    (env["stub"] / "outdated").touch()
    result = _run(env, "--now")
    assert result.returncode == 1 and "--forzar" in result.stdout and not _syncs(env)
    assert _run(env, "--now", "--forzar").returncode == 0


def test_second_run_is_locked_out(env) -> None:
    import fcntl

    env["state"].mkdir()
    with open(env["state"] / "now.lock", "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = _run(env, "--now")
    assert result.returncode == 1 and "en curso" in result.stdout


def test_session_start_hook_is_registered() -> None:
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text())
    commands = [h["command"] for h in settings["hooks"]["SessionStart"][0]["hooks"]]
    assert any("dev/machine-update.py" in c for c in commands)
