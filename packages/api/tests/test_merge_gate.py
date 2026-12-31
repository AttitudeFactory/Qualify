"""The gate of `just merge`: what stops a merge. Its own scripts, run against a fake `gh`, a fake
`uv` and throwaway git repositories: no network."""

from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
PARTS = [f"brand-still-layout ({n} {n + 1})" for n in range(1, 21, 2)]
GREEN = {name: "SUCCESS" for name in ("test", "lint", "docker-render", *PARTS)}


def _recipe(head: str) -> str:
    """The body of a recipe of the justfile."""
    text = (ROOT / "justfile").read_text(encoding="utf-8")
    body = re.search(rf"^{re.escape(head)}\n((?:    .*\n|\n)+)", text, re.M)
    assert body
    return "\n".join(line[4:] for line in body[1].splitlines())


def _merge_script(flags: str = "--check-only", just: str = "") -> str:
    """`merge` for PR 7. Without a fake `just`, the two guards are cut: they have no part."""
    body = _recipe("merge pr *flags:")
    lines = body.splitlines()
    guards = ("migration-guard {{pr}}", "architecture-guard {{pr}}")
    assert [sum(g in line for line in lines) for g in guards] == [1, 1]
    if not just:
        body = "\n".join(line for line in lines if not any(g in line for g in guards))
    body = body.replace("{{just_executable()}}", just).replace("{{justfile()}}", "justfile")
    return body.replace("{{flags}}", flags).replace("{{pr}}", "7")


def _executable(path: Path, script: str) -> None:
    path.write_text(f"#!/bin/sh\n{script}")
    path.chmod(0o755)


def _gate(
    tmp_path: Path, checks: dict[str, str], script: str = "", screen: int = 0
) -> subprocess.CompletedProcess[str]:
    """`screen` is what `dev/screen_pr.py check` answers: a fake Python stands in for it."""
    rollup = "\n".join(f"{name}={state}" for name, state in checks.items())
    (tmp_path / "rollup").write_text(rollup + "\n", encoding="utf-8")
    _executable(
        tmp_path / "python3",
        f'[ "$1" = -c ] && exit 0\necho "$*" >> "{tmp_path}/screen"\nexit {screen}\n',
    )
    _executable(
        tmp_path / "gh",
        f'echo "$*" >> "{tmp_path}/calls"\n'
        'case "$*" in\n'
        "*/comments*|*/merge\\ *) ;;\n"
        '*/pulls/7*) echo "open false abc" ;;\n'
        f'*/check-runs*) cat "{tmp_path}/rollup" ;;\n'
        "*/status*) ;;\n"
        "*) exit 9 ;;\n"
        "esac\n",
    )
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"}
    return subprocess.run(
        ["bash", "-c", script or _merge_script()],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        # A run in the background inherits Ctrl-C ignored, and bash cannot trap that.
        preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL),
    )


def test_a_green_change_passes_and_the_parts_count_only_when_they_reported(tmp_path: Path) -> None:
    assert _gate(tmp_path, GREEN).returncode == 0
    assert _gate(tmp_path, {"test": "SUCCESS"}).returncode == 0
    skipped = {**GREEN, "docker-render": "SKIPPED", **dict.fromkeys(PARTS, "SKIPPED")}
    assert _gate(tmp_path, skipped).returncode == 0
    assert _gate(tmp_path, {"test": "SUCCESS", "docker-render": "SKIPPED"}).returncode == 0


@pytest.mark.parametrize("count", range(len(PARTS)))
def test_the_seconds_before_every_part_reports_stop_the_merge(tmp_path: Path, count: int) -> None:
    """`docker-render` has ended and GitHub has not created the jobs that need it."""
    checks = {k: v for k, v in GREEN.items() if k not in PARTS[count:]}
    done = _gate(tmp_path, checks)
    assert (
        done.returncode == 1
        and f"brand-still-layout ({count} de {len(PARTS)} partes)" in done.stderr
    )


def test_the_gate_waits_for_as_many_parts_as_the_workflow_has() -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/render.yml").read_text(encoding="utf-8"))
    parts = workflow["jobs"]["brand-still-layout"]["strategy"]["matrix"]["parts"]
    assert PARTS == [f"brand-still-layout ({p})" for p in parts]
    assert f"layout_parts={len(parts)}\n" in _merge_script()


def test_the_matrix_draws_each_of_the_twenty_parts_once() -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/render.yml").read_text(encoding="utf-8"))
    job = workflow["jobs"]["brand-still-layout"]
    drawn = [int(n) for group in job["strategy"]["matrix"]["parts"] for n in group.split()]
    assert sorted(drawn) == list(range(1, 21))
    assert any('"$part/20"' in step.get("run", "") for step in job["steps"])


def test_the_layouts_are_drawn_on_a_pr_and_not_again_on_main() -> None:
    """A draft skips `docker-render`, and the parts that need it with it."""
    workflow = yaml.safe_load((ROOT / ".github/workflows/render.yml").read_text(encoding="utf-8"))
    jobs = workflow["jobs"]
    assert jobs["brand-still-layout"]["if"] == "github.event_name != 'push'"
    assert jobs["brand-still-layout"]["needs"] == "docker-render"
    for job in ("node-render", "docker-render"):
        assert "push" not in jobs[job]["if"]


@pytest.mark.parametrize("part", PARTS)
@pytest.mark.parametrize("state", ["FAILURE", "CANCELLED", "TIMED_OUT", "IN_PROGRESS", "QUEUED"])
def test_one_part_of_the_layouts_that_is_not_green_stops_the_merge(
    tmp_path: Path, part: str, state: str
) -> None:
    done = _gate(tmp_path, {**GREEN, part: state})
    assert done.returncode == 1 and f"«{part}»={state}" in done.stderr


@pytest.mark.parametrize(
    "checks",
    [{}, {**GREEN, "test": "SKIPPED"}, {**GREEN, "docker-render": "FAILURE"}],
    ids=["no test", "a draft", "red image"],
)
def test_the_other_checks_still_count(tmp_path: Path, checks: dict[str, str]) -> None:
    assert _gate(tmp_path, checks).returncode == 1


def _merge_with_guards(
    tmp_path: Path,
    flags: str,
    *,
    migration: int = 0,
    architecture: int = 0,
    interrupt: bool = False,
    checks: dict[str, str] = GREEN,
    screen: int = 0,
) -> tuple[subprocess.CompletedProcess[str], list[str], str]:
    """`merge` with a fake `just`: the result, the guards it called and what it asked `gh`."""
    _executable(
        tmp_path / "just",
        f'echo "$3" >> "{tmp_path}/guards"\n'
        f'case "$3" in migration-guard) exit {migration} ;; esac\n'
        + ('kill -INT "$PPID"\n' if interrupt else "")
        + f"exit {architecture}\n",
    )
    done = _gate(tmp_path, checks, _merge_script(flags, str(tmp_path / "just")), screen)
    guards, calls = tmp_path / "guards", tmp_path / "calls"
    return done, guards.read_text().split() if guards.exists() else [], calls.read_text()


@pytest.mark.parametrize("flags", ["", "--check-only", "--admin"])
def test_the_architecture_guard_runs_after_the_migration_guard(tmp_path: Path, flags: str) -> None:
    done, guards, calls = _merge_with_guards(tmp_path, flags)
    assert done.returncode == 0, done.stderr
    assert guards == ["migration-guard", "architecture-guard"]
    assert ("pulls/7/merge" in calls) == (flags != "--check-only")
    assert "comments" not in calls


@pytest.mark.parametrize(("flags", "checks"), [("", {}), ("--admin", GREEN)])
def test_no_architecture_run_when_something_earlier_refuses(
    tmp_path: Path, flags: str, checks: dict[str, str]
) -> None:
    done, guards, calls = _merge_with_guards(tmp_path, flags, migration=1, checks=checks)
    assert done.returncode == 1 and "architecture-guard" not in guards
    assert "pulls/7/merge" not in calls


@pytest.mark.parametrize("code", [1, 3])
def test_either_result_of_the_architecture_guard_stops_the_merge(tmp_path: Path, code: int) -> None:
    done, _, calls = _merge_with_guards(tmp_path, "", architecture=code)
    assert done.returncode == code and "NO se mergea #7" in done.stderr
    assert "pulls/7/merge" not in calls and "comments" not in calls


@pytest.mark.parametrize(
    ("code", "why"),
    [(1, "arquitectura en rojo"), (3, "arquitectura sin comprobar (la guarda no pudo correr)")],
)
@pytest.mark.parametrize("checks", [GREEN, {}], ids=["only the guard", "and the checks"])
def test_admin_goes_on_and_the_comment_says_why(
    tmp_path: Path, code: int, why: str, checks: dict[str, str]
) -> None:
    done, _, calls = _merge_with_guards(tmp_path, "--admin", architecture=code, checks=checks)
    assert done.returncode == 0 and "AVISO" in done.stderr
    [comment] = [line for line in calls.splitlines() if "comments" in line]
    assert why in comment
    assert ("checks pendientes" in comment) == (not checks)
    assert "pulls/7/merge" in calls


@pytest.mark.parametrize("flags", ["", "--admin", "--admin --check-only"])
@pytest.mark.parametrize("code", [130, 7])
def test_a_code_that_is_no_result_of_the_guard_stops_the_merge(
    tmp_path: Path, flags: str, code: int
) -> None:
    done, _, calls = _merge_with_guards(tmp_path, flags, architecture=code)
    assert done.returncode == code, done.stderr
    assert "pulls/7/merge" not in calls and "comments" not in calls


@pytest.mark.parametrize("code", [0, 1, 3])
def test_ctrl_c_stops_the_merge_whatever_the_guard_answers(tmp_path: Path, code: int) -> None:
    done, _, calls = _merge_with_guards(tmp_path, "--admin", architecture=code, interrupt=True)
    assert done.returncode == 130
    assert "pulls/7/merge" not in calls and "comments" not in calls


def test_admin_check_only_says_the_gate_does_not_pass(tmp_path: Path) -> None:
    done, _, calls = _merge_with_guards(tmp_path, "--admin --check-only", architecture=1)
    assert done.returncode == 1 and "comments" not in calls and "pulls/7/merge" not in calls
    assert "#7 NO pasa la puerta (la guarda de arquitectura en rojo)" in done.stderr
    assert (
        "con --admin se mergearía igual" in done.stderr and "pasa la puerta en" not in done.stdout
    )


@pytest.mark.parametrize("flags", ["", "--check-only", "--admin"])
def test_the_screen_check_runs_on_the_pr(tmp_path: Path, flags: str) -> None:
    done, _, calls = _merge_with_guards(tmp_path, flags)
    assert done.returncode == 0 and "comments" not in calls
    asked = (tmp_path / "screen").read_text()
    assert asked == "dev/screen_pr.py check 7 --repo AttitudeFactory/Qualify\n"
    assert (ROOT / asked.split()[0]).is_file()


@pytest.mark.parametrize("code", [1, 2])
def test_a_screen_pr_that_does_not_pass_the_check_stops_the_merge(
    tmp_path: Path, code: int
) -> None:
    done, guards, calls = _merge_with_guards(tmp_path, "", screen=code)
    assert done.returncode == code and "NO se mergea #7" in done.stderr
    assert "«## Pantalla»" in done.stderr and not guards
    assert "pulls/7/merge" not in calls and "comments" not in calls


@pytest.mark.parametrize(
    ("code", "why"),
    [(1, "la sección «## Pantalla» incompleta"), (2, "la sección «## Pantalla» sin comprobar")],
)
def test_admin_passes_over_the_screen_check_with_a_warning(
    tmp_path: Path, code: int, why: str
) -> None:
    done, guards, calls = _merge_with_guards(tmp_path, "--admin", screen=code, architecture=1)
    assert done.returncode == 0 and f"AVISO — --admin sigue adelante con {why}" in done.stderr
    assert guards == ["migration-guard", "architecture-guard"] and "pulls/7/merge" in calls
    [comment] = [line for line in calls.splitlines() if "comments" in line]
    assert f"{why}; y con la guarda de arquitectura en rojo" in comment


def test_admin_check_only_says_the_screen_check_does_not_pass(tmp_path: Path) -> None:
    done, _, calls = _merge_with_guards(tmp_path, "--admin --check-only", screen=1)
    assert done.returncode == 1 and "comments" not in calls and "pulls/7/merge" not in calls
    assert "#7 NO pasa la puerta (la sección «## Pantalla» incompleta)" in done.stderr


@pytest.mark.parametrize("code", [130, 7])
def test_a_code_that_is_no_result_of_the_screen_check_stops_the_merge(
    tmp_path: Path, code: int
) -> None:
    done, guards, calls = _merge_with_guards(tmp_path, "--admin", screen=code)
    assert done.returncode == code and not guards
    assert "pulls/7/merge" not in calls and "comments" not in calls


CYCLES = "packages/api/tests/test_module_cycles.py"
SANCTITY = "packages/shared/tests/test_ui_database_sanctity.py"
DEBT = "Qualify/test_design_debt_guard.py"
# Stand-ins: the guard runs whatever the combined tree has under these three names.
STAND_INS = {
    CYCLES: (
        "from pathlib import Path\n\n\ndef test_no_cycle() -> None:\n"
        "    root = Path(__file__).parents[3]\n"
        '    both = (root / "a.py").exists() and (root / "b.py").exists()\n'
        '    assert not both, "New import cycle: a -> b -> a"\n'
    ),
    SANCTITY: "def test_screens() -> None:\n    pass\n",
    DEBT: "def test_caps() -> None:\n    pass\n",
    # Longer than a pipe's buffer, as the real one: a reader that stops early breaks the pipe.
    "uv.lock": '[[package]]\nname = "pytest"\nversion = "9.1.1"\n' + "# x\n" * 50_000,
    "conftest.py": 'raise RuntimeError("the guard must not load the project\'s conftest")\n',
    "pyproject.toml": '[tool.pytest.ini_options]\naddopts = "--not-an-option"\n',
    "shared.py": "one\n",
}


class _Repo:
    def __init__(self, tmp_path: Path) -> None:
        self.path = tmp_path / "repo"
        self.path.mkdir()
        self.temp = tmp_path / "temp"
        self.temp.mkdir()
        self.uv_calls = tmp_path / "uv-calls"
        bin_ = tmp_path / "bin"
        bin_.mkdir()
        _executable(
            bin_ / "uv",
            f'echo "$*" >> "{self.uv_calls}"\n'
            f'case "$*" in *"cache dir") echo "{tmp_path}/cache"; exit ;; '
            f'*"python dir") echo "{tmp_path}/pythons"; exit ;; '
            f'*"python -c pass") env > "{self.uv_calls}.warm"; '
            f'[ ! -f "{tmp_path}/no-network" ] || {{ echo "no route to host"; exit 1; }}; '
            "exit ;; esac\n"
            f'ls -A >> "{self.uv_calls}.ls"\n'
            f'env >> "{self.uv_calls}.env"\n'
            'while [ "$1" != pytest ]; do shift; done; shift\n'
            f'exec "{sys.executable}" -c '
            "'import sys, pytest; sys.exit(pytest.main(sys.argv[1:]))' \"$@\"\n",
        )
        inherited = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env = {
            **inherited,
            "PATH": f"{bin_}:{os.environ['PATH']}",
            "TMPDIR": str(self.temp),
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
            **{f"GIT_{who}_NAME": "t" for who in ("AUTHOR", "COMMITTER")},
            **{f"GIT_{who}_EMAIL": "t@t" for who in ("AUTHOR", "COMMITTER")},
        }
        # The head repository of the PR, as the REST pull object would name it.
        self.head_repo = tmp_path / "head-repo"
        self.head_repo.write_text("AttitudeFactory/Qualify\n")
        _executable(bin_ / "gh", f'cat "{self.head_repo}"\n')
        self.git("init", "-q", "-b", "main")
        self.commit(STAND_INS)

    def git(self, *args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=self.path, env=self.env, check=True, capture_output=True, text=True
        ).stdout

    def commit(self, files: dict[str, str | None]) -> None:
        for name, content in files.items():
            path = self.path / name
            if content is None:
                path.unlink()
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "x")

    def branch(self, name: str, files: dict[str, str | None], start: str = "main") -> None:
        self.git("switch", "-q", "-c", name, start)
        self.commit(files)

    def guard(
        self, pr: str = "main..pr", base: str = "main", sha: str = "", new_session: bool = False
    ) -> subprocess.CompletedProcess[str]:
        script = _recipe('architecture-guard pr base="main" sha="":')
        for name, value in (("pr", pr), ("base", base), ("sha", sha)):
            script = script.replace("{{" + name + "}}", value)
        done = subprocess.run(
            ["bash", "-c", script],
            cwd=self.path,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=60,
            start_new_session=new_session,
        )
        assert not list(self.temp.iterdir()), "the temporary directory stayed behind"
        return done


@pytest.fixture
def repo(tmp_path: Path) -> _Repo:
    return _Repo(tmp_path)


def _crossed(repo: _Repo) -> None:
    """`pr` adds b.py from the old main; meanwhile main got a.py."""
    repo.branch("pr", {"b.py": "\n"})
    repo.branch("other", {"a.py": "\n"})
    repo.git("branch", "-f", "main", "other")


def test_two_branches_that_pass_alone_fail_combined(repo: _Repo) -> None:
    repo.branch("pr", {"b.py": "\n"})
    repo.branch("other", {"a.py": "\n"})
    for alone in ("main..pr", "main..other"):
        done = repo.guard(alone)
        assert done.returncode == 0 and "(3 pruebas)" in done.stdout, done.stderr
    repo.git("branch", "-f", "main", "other")
    done = repo.guard()
    assert done.returncode == 1
    assert "FALLAN" in done.stderr and "New import cycle: a -> b -> a" in done.stderr
    assert "Mergea main en la rama" in done.stderr
    assert "--with pytest==9.1.1 pytest" in repo.uv_calls.read_text()


def test_a_change_without_python_is_skipped_in_silence(repo: _Repo) -> None:
    repo.branch("pr", {"README.md": "hi\n"})
    done = repo.guard()
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
    assert not repo.uv_calls.exists()


@pytest.mark.parametrize("gone", [CYCLES, SANCTITY, DEBT])
def test_deleting_a_test_file_does_not_disable_the_guard(repo: _Repo, gone: str) -> None:
    repo.branch("pr", {gone: None})
    done = repo.guard()
    assert done.returncode == 1 and f"ya no existe {gone}" in done.stderr


@pytest.mark.parametrize("content", ["", "import pytest\n\npytest.skip(allow_module_level=True)\n"])
def test_a_file_that_runs_no_test_is_not_a_pass(repo: _Repo, content: str) -> None:
    repo.branch("pr", {CYCLES: content})
    done = repo.guard()
    assert done.returncode == 3 and "NO PUDO CORRER" in done.stderr


def test_a_conflict_refuses_with_its_reason(repo: _Repo) -> None:
    repo.branch("pr", {"shared.py": "two\n"})
    repo.branch("other", {"shared.py": "three\n"})
    repo.git("branch", "-f", "main", "other")
    done = repo.guard()
    assert done.returncode == 3
    assert "conflictos con main" in done.stderr and "CONFLICT" in done.stderr
    assert "shared.py" in done.stderr and "Mergea main en la rama" in done.stderr


def test_a_pr_number_is_read_from_origin_and_changes_nothing_local(
    repo: _Repo, tmp_path: Path
) -> None:
    _crossed(repo)
    head = repo.git("rev-parse", "pr").strip()
    repo.git("init", "-q", "--bare", str(tmp_path / "origin.git"))
    repo.git("remote", "add", "origin", str(tmp_path / "origin.git"))
    repo.git("push", "-q", "origin", "main", "pr:refs/pull/7/head")
    # The clone that runs the guard has neither the newest main nor the PR head.
    repo.git("switch", "-q", "-c", "work", "main~1")
    repo.git("branch", "-q", "-D", "main", "pr", "other")
    (repo.path / "shared.py").write_text("staged\n")
    repo.git("add", "shared.py")
    (repo.path / "shared.py").write_text("unstaged\n")

    # A tracking ref behind: a guard that wrote it would race with the other sessions.
    repo.git("update-ref", "refs/remotes/origin/main", "work")

    def state() -> tuple[str, ...]:
        return (
            repo.git("status", "--porcelain"),
            repo.git("symbolic-ref", "HEAD"),
            repo.git("for-each-ref", "refs/heads", "refs/remotes"),
            repo.git("diff", "--cached"),
            (repo.path / "shared.py").read_text(),
        )

    before = state()
    done = repo.guard("7", sha=head)
    assert done.returncode == 1 and "New import cycle" in done.stderr, done.stderr
    assert state() == before

    moved = repo.guard("7", sha="0" * 40)
    assert moved.returncode == 3 and "el PR cambió" in moved.stderr
    assert repo.guard("8").returncode == 3
    repo.git("remote", "set-url", "origin", str(tmp_path / "nowhere"))
    offline = repo.guard("7", sha=head)
    assert offline.returncode == 3 and "no se pudo leer origin" in offline.stderr


def test_a_range_over_a_base_behind_origin_is_refused(repo: _Repo, tmp_path: Path) -> None:
    repo.git("init", "-q", "--bare", str(tmp_path / "origin.git"))
    repo.git("remote", "add", "origin", str(tmp_path / "origin.git"))
    _crossed(repo)
    repo.git("push", "-q", "origin", "main")
    repo.git("branch", "-f", "main", "main~1")
    done = repo.guard()
    assert done.returncode == 3 and "detrás de origin" in done.stderr


def _origin_with_pr(repo: _Repo, tmp_path: Path) -> None:
    repo.git("init", "-q", "--bare", str(tmp_path / "origin.git"))
    repo.git("remote", "add", "origin", str(tmp_path / "origin.git"))
    repo.git("push", "-q", "origin", "main", "pr:refs/pull/7/head")


def test_the_code_of_a_fork_is_never_run(repo: _Repo, tmp_path: Path) -> None:
    _crossed(repo)
    _origin_with_pr(repo, tmp_path)
    repo.head_repo.write_text("someone/Qualify\n")
    done = repo.guard("7")
    assert done.returncode == 3 and "otro repositorio (someone/Qualify)" in done.stderr
    assert "lo suba a una rama" in done.stderr and "Mergea main" not in done.stderr
    assert not repo.uv_calls.exists()


def test_nothing_of_the_pr_configures_the_run(repo: _Repo) -> None:
    repo.env["SOME_API_TOKEN"] = "secret"
    repo.env["PATH"] = f"node_modules/.bin:{repo.env['PATH']}"
    repo.branch(
        "pr",
        {
            "uv.toml": 'index-url = "http://example.invalid"\n',
            ".venv/bin/python": "#!/bin/sh\nexit 0\n",
            "uv.lock": '[[package]]\nname = "pytest"\nversion = "0.0.1"\n',
        },
    )
    repo.git("switch", "-q", "main")
    repo.commit({"a.py": "\n"})
    repo.branch("pr-code", {"c.py": "\n"}, start="pr")
    done = repo.guard("main..pr-code")
    assert done.returncode == 0, done.stderr
    calls = repo.uv_calls.read_text()
    assert "--with pytest==9.1.1 pytest" in calls and "0.0.1" not in calls
    assert "--no-config --no-project" in calls
    # What uv finds where it runs: the tree and the outputs, no `.venv` nor `uv.toml`.
    seen = set(Path(f"{repo.uv_calls}.ls").read_text().split())
    assert "tree" in seen and not seen & {".venv", "uv.toml", "pyproject.toml"}
    env = Path(f"{repo.uv_calls}.env").read_text()
    assert "SOME_API_TOKEN" not in env and "node_modules" not in env


def test_a_version_that_is_not_a_plain_number_is_refused(repo: _Repo) -> None:
    repo.commit({"uv.lock": '[[package]]\nname = "pytest"\nversion = "9 --index-url=x"\n'})
    repo.branch("pr", {"b.py": "\n"})
    done = repo.guard()
    assert done.returncode == 3 and "versión de pytest" in done.stderr
    assert not repo.uv_calls.exists()


def test_export_ignore_does_not_hide_a_file_from_the_tests(repo: _Repo) -> None:
    repo.branch("pr", {"b.py": "\n", ".gitattributes": "b.py export-ignore\n"})
    repo.git("switch", "-q", "main")
    repo.commit({"a.py": "\n"})
    done = repo.guard()
    assert done.returncode == 1 and "New import cycle" in done.stderr, done.stderr


def test_the_pr_cannot_run_a_filter_nor_leave_a_symlink(repo: _Repo, tmp_path: Path) -> None:
    ran = tmp_path / "filter-ran"
    repo.git("config", "filter.local.smudge", f"touch {ran}; cat")
    (repo.path / "link").symlink_to(tmp_path)
    repo.branch(
        "pr",
        {
            ".gitattributes": "*.py filter=local\n",
            CYCLES: (
                "from pathlib import Path\n\n\ndef test_no_link() -> None:\n"
                '    assert not (Path(__file__).parents[3] / "link").is_symlink()\n'
            ),
        },
    )
    ran.unlink(missing_ok=True)
    done = repo.guard()
    assert done.returncode == 0, done.stderr
    assert not ran.exists()


def test_a_clone_without_the_common_ancestor_is_told_to_unshallow(repo: _Repo) -> None:
    repo.git("switch", "-q", "--orphan", "pr")
    repo.commit({"b.py": "\n"})
    done = repo.guard()
    assert done.returncode == 3 and "git fetch --unshallow" in done.stderr
    assert "No es un fallo de tu código." in done.stderr


def test_one_test_file_passing_does_not_hide_the_other(repo: _Repo) -> None:
    repo.branch("pr", {SANCTITY: 'def test_screens() -> None:\n    assert False, "a screen"\n'})
    done = repo.guard()
    assert done.returncode == 1 and "a screen" in done.stderr
    repo.branch("both", {CYCLES: "", "b.py": "\n"}, start="pr")
    done = repo.guard("main..both")
    assert done.returncode == 1 and "a screen" in done.stderr
    assert f"ninguna prueba de {CYCLES}" in done.stderr


def test_pytest_is_downloaded_with_the_callers_network_and_run_offline(repo: _Repo) -> None:
    repo.env["HTTPS_PROXY"] = "http://proxy.invalid:3128"
    repo.branch("pr", {"b.py": "\n"})
    done = repo.guard()
    assert done.returncode == 0, done.stderr
    runs = [line for line in repo.uv_calls.read_text().splitlines() if line.startswith("run ")]
    warm, *tests = runs
    assert warm.endswith("--with pytest==9.1.1 python -c pass") and "--offline" not in warm
    assert len(tests) == 3 and all(line.startswith("run --offline ") for line in tests)
    assert all("--python 3.12 --with pytest==9.1.1" in line for line in runs)
    warm_env = Path(f"{repo.uv_calls}.warm").read_text()
    clean_env = Path(f"{repo.uv_calls}.env").read_text()
    assert "HTTPS_PROXY" in warm_env and "HTTPS_PROXY" not in clean_env
    for name in ("UV_CACHE_DIR", "UV_PYTHON_INSTALL_DIR"):
        [value] = {line for line in clean_env.splitlines() if line.startswith(f"{name}=")}
        assert value in warm_env.splitlines()


def test_a_download_that_fails_is_a_guard_that_could_not_run(repo: _Repo, tmp_path: Path) -> None:
    (tmp_path / "no-network").touch()
    repo.branch("pr", {"b.py": "\n"})
    done = repo.guard()
    assert done.returncode == 3 and "no pudo preparar pytest 9.1.1" in done.stderr
    assert "no route to host" in done.stderr
    assert " pytest -c " not in repo.uv_calls.read_text()


def test_the_guard_never_waits_without_arguments() -> None:
    # bash 5.3 can spin forever in a bare `wait` after a signal; behavioural runs rarely hit it.
    script = _recipe('architecture-guard pr base="main" sha="":')
    code = "\n".join(x for x in script.splitlines() if not x.lstrip().startswith("#"))
    bare = re.findall(r"(?<![\w-])wait(?![\w-])[ \t]*(?=$|[;&|)}#]|\d*[<>])", code, re.MULTILINE)
    assert not bare, f"{len(bare)} `wait` without arguments in architecture-guard"


def test_the_guard_traps_ignore_further_signals_before_exiting() -> None:
    # A second signal before `cleanup` runs would leave the temporary directory behind.
    def unprotected(script: str) -> list[str]:
        return [
            name
            for name, code in (("INT", 130), ("TERM", 143))
            if not re.search(rf"""^trap 'trap "" INT TERM; exit {code}' {name}$""", script, re.M)
        ]

    script = _recipe('architecture-guard pr base="main" sha="":')
    assert not unprotected(script)
    for name, code in (("INT", 130), ("TERM", 143)):
        reverted = script.replace(f"""trap "" INT TERM; exit {code}""", f"exit {code}")
        assert unprotected(reverted) == [name]


def test_sigterm_to_the_whole_group_leaves_no_temporary_directory(repo: _Repo) -> None:
    repo.branch("pr", {"b.py": "\n"})
    uv = repo.uv_calls.parent / "bin" / "uv"
    # The first test run ends every process of the group, the guard included.
    uv.write_text(uv.read_text().replace("while [", "trap '' TERM; kill -TERM 0; while [", 1))
    done = repo.guard(new_session=True)  # `guard` checks the directory is gone
    assert done.returncode in (143, -15), done.stderr
