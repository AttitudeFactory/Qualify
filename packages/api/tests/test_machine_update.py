"""dev/machine-update.py against temp git repos and fake `uv` / `ps` on PATH (m-25398258).

Offline and hermetic: PATH holds only a temp bin dir (stubs and a link to git), so the real
`uv`, processes and checkout are never touched. POSIX only (shebang stubs, symlinks).
"""

from __future__ import annotations

import json
import os
import shutil
import signal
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
if "--check" not in sys.argv and os.path.exists(os.path.join(d, "fail")):
    sys.exit("boom")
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


# Always lists some process, as the real one does; `lsof.fail` makes it fail.
STUB_LSOF = """import os, sys
if os.path.exists(os.path.join(os.environ["STUB_DIR"], "lsof.fail")):
    sys.exit(2)
print("p1\\nfcwd\\nn/")
path = os.path.join(os.environ["STUB_DIR"], "lsof.txt")
if os.path.exists(path):
    print(open(path).read(), end="")
"""

# A terminal's Ctrl-C (or a group kill) arriving while git is in the middle of the merge.
STUB_GIT = """import os, signal, sys, time
if "merge" in sys.argv:
    number = int(os.environ["STUB_SIGNAL"])
    os.killpg(os.getpgid(os.getppid()), number)
    time.sleep(0.3)
os.execv(os.environ["REAL_GIT"], ["git", *sys.argv[1:]])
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
    path.write_text(f"#!{sys.executable} -IS\n{body}")  # -S: no site, much faster to start
    path.chmod(0o755)


@pytest.fixture(scope="module")
def template(tmp_path_factory) -> Path:
    """origin, its clone, a worktree of the clone and the stubs: built once, copied per test."""
    git = shutil.which("git")
    if not git:
        pytest.skip("git not available")
    base = tmp_path_factory.mktemp("template").resolve()
    origin = base / "origin"
    origin.mkdir()
    _git(origin, "init", "-q", "-b", "main")
    _commit(
        origin, {"uv.lock": "v1\n", ".gitignore": ".venv\nlocal.cfg\n", "app.py": "1\n"}, "init"
    )
    main = base / "clone"
    _git(base, "clone", "-q", str(origin), str(main))
    _git(main, "worktree", "add", "-q", "-b", "feature", str(base / "wt"))

    bin_dir = base / "bin"
    bin_dir.mkdir()
    (base / "stub").mkdir()
    _stub(bin_dir / "uv", STUB_UV)
    _stub(bin_dir / "ps", STUB_PS)
    _stub(bin_dir / "lsof", STUB_LSOF)
    (bin_dir / "git").symlink_to(git)

    site = main / ".venv" / "lib" / "python3.12" / "site-packages"
    site.mkdir(parents=True)
    (site / "anthropic-1.15.0.dist-info").mkdir()
    (main / ".venv" / "bin").mkdir()
    _stub(main / ".venv" / "bin" / "python", "")  # the import check
    (main / ".venv" / "bin" / "reflex").touch()
    return base


@pytest.fixture
def env(template: Path, tmp_path: Path) -> dict:
    base = tmp_path.resolve()
    shutil.copytree(template, base, symlinks=True, dirs_exist_ok=True)
    # git stores absolute paths in these three: point the copies at each other.
    for name in ("clone/.git/config", "clone/.git/worktrees/wt/gitdir", "wt/.git"):
        path = base / name
        path.write_text(path.read_text().replace(str(template), str(base)))
    main, bin_dir, stub = base / "clone", base / "bin", base / "stub"
    run_env = {
        "PATH": str(bin_dir),
        "HOME": str(base),
        "STUB_DIR": str(stub),
        "QUALIFY_UPDATE_EXACT_PATH": "1",
        "QUALIFY_UPDATE_WAIT_SECONDS": "1",
        "QUALIFY_UPDATE_PROC": "",  # read open files from the fake lsof, on Linux too
    }
    return {
        "origin": base / "origin",
        "main": main,
        "wt": base / "wt",
        "stub": stub,
        "bin": bin_dir,
        "site": main / ".venv" / "lib" / "python3.12" / "site-packages",
        "venv": main / ".venv",
        "state": main / ".git" / "qualify-machine-update",
        "env": run_env,
    }


def _run(env: dict, *args: str, stdin: str = "") -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-S", str(SCRIPT), *args],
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
    commit = "commit refs/heads/main\ncommitter t <t@t> 0 +0000\ndata 1\nx\n"
    stream = commit + "from refs/heads/main^0\n" + commit * 49
    subprocess.run(
        ["git", "-C", str(env["origin"]), "fast-import", "--quiet"],
        input=stream,
        text=True,
        check=True,
        capture_output=True,
    )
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


def test_ml_group_is_kept_when_the_models_package_is_installed(env) -> None:
    (env["site"] / "qualify_models-0.1.0.dist-info").mkdir()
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

    said = "No cambié nada" if problem == "commits" else "no lo toqué"
    assert result.returncode == 1 and said in result.stdout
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
    assert "999003  00:05  python\n" in result.stdout
    assert "qualify_api" not in result.stdout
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


def test_ignored_local_file_that_main_now_tracks_is_not_overwritten(env) -> None:
    (env["origin"] / "local.cfg").write_text("theirs")
    _git(env["origin"], "add", "-f", "local.cfg")
    _git(env["origin"], "commit", "-q", "-m", "track it")
    (env["main"] / "local.cfg").write_text("mine")
    head = _head(env)

    result = _run(env, "--now")

    assert result.returncode == 1, result.stdout
    assert "local.cfg" in result.stdout and "No se cambió nada" in result.stdout
    assert (env["main"] / "local.cfg").read_text() == "mine" and _head(env) == head


@pytest.mark.parametrize("number", [signal.SIGINT, signal.SIGTERM])
def test_interrupting_the_merge_does_not_leave_it_half_done(env, number) -> None:
    _commit(env["origin"], {"app.py": "2\n"})
    real = shutil.which("git")
    (env["bin"] / "git").unlink()
    _stub(env["bin"] / "git", STUB_GIT)
    env["env"] |= {"REAL_GIT": real, "STUB_SIGNAL": str(int(number))}

    result = subprocess.run(
        [sys.executable, "-S", str(SCRIPT), "--now"],
        cwd=env["wt"],
        env=env["env"],
        capture_output=True,
        text=True,
        timeout=60,
        start_new_session=True,  # the stub signals the script's group, never pytest's
    )

    assert result.returncode == 130, result.stdout + result.stderr
    assert "Interrumpido" in result.stdout and "Traceback" not in result.stderr
    assert _head(env) == _git(env["origin"], "rev-parse", "HEAD")
    assert _git(env["main"], "status", "--porcelain", "--untracked-files=no") == ""


@pytest.mark.parametrize("incoming", ["uv.lock", "packages/x/pyproject.toml"])
def test_venv_in_use_and_new_dependencies_touch_nothing(env, incoming) -> None:
    _commit(env["origin"], {incoming: "v2\n", "migrations/postgres/versions/0002_x.py": ""})
    _in_use(env)
    (env["stub"] / "outdated").unlink()  # today's environment matches today's lock
    head = _head(env)

    result = _run(env, "--now")

    assert result.returncode == 1 and "No cambié nada" in result.stdout
    assert _head(env) == head and "just migrate" not in result.stdout


def test_venv_in_use_without_new_dependencies_still_moves_the_code(env) -> None:
    _commit(env["origin"], {"app.py": "2\n"})
    _in_use(env)
    (env["stub"] / "outdated").unlink()
    result = _run(env, "--now")
    assert result.returncode == 0, result.stdout
    assert _head(env) == _git(env["origin"], "rev-parse", "HEAD")


def test_migration_advice_waits_for_a_current_environment(env) -> None:
    _commit(env["origin"], {"uv.lock": "v2\n", "migrations/postgres/versions/0002_x.py": ""})
    (env["stub"] / "outdated").touch()
    (env["stub"] / "fail").touch()
    failed = _run(env, "--now")
    assert failed.returncode == 1 and "pudo quedar a medias" in failed.stdout
    assert "just migrate" not in failed.stdout

    (env["stub"] / "fail").unlink()
    assert "just migrate" in _run(env, "--now").stdout


def test_edited_lock_does_not_end_as_current(env) -> None:
    (env["main"] / "uv.lock").write_text("edited\n")
    result = _run(env, "--now")
    assert result.returncode == 1 and "Listo" not in result.stdout
    assert "uv.lock" in result.stdout and not _syncs(env)


def test_missing_uv_touches_nothing(env) -> None:
    _commit(env["origin"], {"uv.lock": "v2\n"})
    (env["bin"] / "uv").unlink()
    head = _head(env)
    result = _run(env, "--now")
    assert result.returncode == 1 and "uv --version" in result.stdout and _head(env) == head


def _lsof(pid: int, cwd: Path, *opened: str) -> str:
    return f"p{pid}\nfcwd\nn{cwd}\n" + "".join(f"ftxt\nn{path}\n" for path in opened)


def test_relative_executables_are_resolved_against_the_process_cwd(env, tmp_path) -> None:
    (env["stub"] / "outdated").touch()
    (env["stub"] / "ps.txt").write_text(
        _ps_line(999001, ".venv/bin/python app.py")  # another project's
        + _ps_line(999002, "../.venv/bin/python app.py")
    )
    (env["stub"] / "lsof.txt").write_text(
        _lsof(999001, tmp_path / "other") + _lsof(999002, env["main"] / "packages")
    )
    result = _run(env, "--now")
    assert result.returncode == 1
    assert "999002" in result.stdout and "999001" not in result.stdout


@pytest.mark.parametrize("source", ["lsof", "proc"])
def test_process_with_a_library_of_the_venv_open_blocks(env, tmp_path, source) -> None:
    (env["stub"] / "outdated").touch()
    (env["stub"] / "ps.txt").write_text(_ps_line(999001, "python worker SECRET"))
    library = f"{env['site']}/psycopg/pq.so"
    if source == "lsof":
        (env["stub"] / "lsof.txt").write_text(_lsof(999001, tmp_path, library))
    else:
        entry = tmp_path / "proc" / "999001"
        entry.mkdir(parents=True)
        (entry / "maps").write_text(f"7f00-7f01 r-xp 00000000 08:01 1 {library}\n")
        (entry / "cwd").symlink_to(tmp_path)
        env["env"]["QUALIFY_UPDATE_PROC"] = str(tmp_path / "proc")
    result = _run(env, "--now")
    assert result.returncode == 1 and "999001" in result.stdout
    assert "SECRET" not in result.stdout


def test_only_day_old_orphaned_helpers_do_not_block(env, tmp_path) -> None:
    (env["stub"] / "outdated").touch()
    python = f"{env['venv']}/bin/python -B -c"
    tracker = "from multiprocessing.resource_tracker import main;main(7)"
    spawn = "from multiprocessing.spawn import spawn_main; spawn_main(tracker_fd=8)"
    orphans = _ps_line(999001, f"{python} {tracker}", "40-20:17:23") + _ps_line(
        999002, f"{python} {spawn}", "1-01:13:35"
    )
    (env["stub"] / "ps.txt").write_text(orphans)
    (env["stub"] / "lsof.txt").write_text(_lsof(999001, tmp_path) + _lsof(999002, tmp_path))
    result = _run(env, "--now")
    assert result.returncode == 0, result.stdout
    assert "999001  40-20:17:23" in result.stdout and "999002" in result.stdout

    (env["stub"] / "outdated").touch()
    (env["stub"] / "ps.txt").write_text(
        orphans
        + _ps_line(999003, f"{python} {tracker}", "23:59:59")  # young
        + _ps_line(999004, f"{python} {spawn}", "3-00:00:00", ppid=500)  # has a parent
        + _ps_line(999005, f"{env['venv']}/bin/python -c serve()", "3-00:00:00")  # no helper
    )
    result = _run(env, "--now")
    assert result.returncode == 1
    listed = result.stdout.split("estos procesos")[1]
    assert all(str(pid) in listed for pid in (999003, 999004, 999005))
    assert "999001" not in listed and "999002" not in listed


@pytest.mark.parametrize("why", ["listens", "unknown"])
def test_orphaned_helper_blocks_if_it_listens_or_cannot_be_told(env, tmp_path, why) -> None:
    (env["stub"] / "outdated").touch()
    command = f"{env['venv']}/bin/python -c from multiprocessing.spawn import spawn_main"
    (env["stub"] / "ps.txt").write_text(_ps_line(999001, command, "3-00:00:00"))
    if why == "listens":
        socket = "f3\nn127.0.0.1:8000\nTST=LISTEN\n"
        (env["stub"] / "lsof.txt").write_text(_lsof(999001, tmp_path) + socket)
    result = _run(env, "--now")
    assert result.returncode == 1 and not _syncs(env)
    assert "999001" in result.stdout.split("estos procesos")[1]


@pytest.mark.parametrize("state", ["0A", "01", None])
def test_orphaned_helper_in_proc_blocks_unless_known_not_to_listen(env, tmp_path, state) -> None:
    (env["stub"] / "outdated").touch()
    command = f"{env['venv']}/bin/python -c from multiprocessing.spawn import spawn_main"
    (env["stub"] / "ps.txt").write_text(_ps_line(999001, command, "3-00:00:00"))
    proc = tmp_path / "proc"
    (proc / "999001" / "fd").mkdir(parents=True)
    (proc / "999001" / "cwd").symlink_to(tmp_path)
    (proc / "999001" / "fd" / "3").symlink_to("socket:[42]")
    if state:  # None: net/tcp cannot be read
        (proc / "net").mkdir()
        row = f"0: 0100007F:1F40 00000000:0000 {state} 00:00 00:00 00 1000 0 42 1\n"
        (proc / "net" / "tcp").write_text("header\n" + row)
    env["env"]["QUALIFY_UPDATE_PROC"] = str(proc)
    result = _run(env, "--now")
    assert result.returncode == (0 if state == "01" else 1), result.stdout


@pytest.mark.parametrize("problem", ["missing", "fails", "no-proc"])
def test_unreadable_open_files_count_as_unlisted_processes(env, tmp_path, problem) -> None:
    (env["stub"] / "outdated").touch()
    if problem == "missing":
        (env["bin"] / "lsof").unlink()
    elif problem == "fails":
        (env["stub"] / "lsof.fail").touch()
    else:
        env["env"]["QUALIFY_UPDATE_PROC"] = str(tmp_path / "nowhere")
    result = _run(env, "--now")
    assert result.returncode == 1 and "no puedo ver" in result.stdout and not _syncs(env)
    assert _run(env, "--now", "--forzar").returncode == 0


@pytest.mark.parametrize("problem", ["commits", "branch"])
def test_advised_commands_keep_an_ignored_local_file(env, problem) -> None:
    (env["origin"] / "local.cfg").write_text("theirs")
    _git(env["origin"], "add", "-f", "local.cfg")
    _git(env["origin"], "commit", "-q", "-m", "track it")
    if problem == "commits":
        _commit(env["main"], {"mine.py": "1\n"})
    else:
        _git(env["main"], "checkout", "-q", "-b", "other")
        _git(env["main"], "fetch", "-q", "origin", "main")
        _git(env["main"], "branch", "-q", "-f", "main", "origin/main")
    (env["main"] / "local.cfg").write_text("mine")

    said = _run(env, "--now").stdout
    command = next(part for part in said.split("`") if part.startswith("git -C "))
    done = subprocess.run(
        [shutil.which("bash"), "-c", command],
        cwd=env["wt"],
        env=env["env"] | {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t"},
        capture_output=True,
        text=True,
    )

    assert done.returncode != 0 and "local.cfg" in done.stderr, said + done.stderr
    assert (env["main"] / "local.cfg").read_text() == "mine"


def test_paths_with_spaces_print_only_program_and_script(env, tmp_path) -> None:
    app = tmp_path / "my app"
    app.mkdir()
    (app / "python3").touch()
    (app / "run me.py").touch()
    (env["stub"] / "outdated").touch()
    (env["stub"] / "ps.txt").write_text(
        _ps_line(999001, f"{app}/python3 {app}/run me.py --key SECRET")
    )
    (env["stub"] / "lsof.txt").write_text(_lsof(999001, app, f"{env['site']}/x.so"))
    result = _run(env, "--now")
    assert "999001  00:05  python3 run me.py\n" in result.stdout
    assert "SECRET" not in result.stdout and "my app" not in result.stdout


def test_session_start_hook_is_registered() -> None:
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text())
    commands = [h["command"] for h in settings["hooks"]["SessionStart"][0]["hooks"]]
    assert any("dev/machine-update.py" in c for c in commands)
