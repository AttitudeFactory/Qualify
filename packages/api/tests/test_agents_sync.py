"""`infra/agents/sync.py`: `.claude/skills` is the single source of the shared skills, the
copy in `.agents/skills` is generated, and `ci.yml` fails when they differ (m-25397975)."""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
ROLE = (
    '---\nname: "tester"\ndescription: "d"\n'
    'metadata: {"claude-model": "sonnet", "required-skills": "one"}\n---\nbody\n'
)


def load_sync() -> Any:
    spec = importlib.util.spec_from_file_location("agents_sync", ROOT / "infra/agents/sync.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SYNC = load_sync()


def write(root: Path, name: str, content: str = "x\n") -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode("utf-8"))
    return path


def git_add(root: Path) -> None:
    subprocess.run(["git", "-C", str(root), "add", "--all"], check=True, capture_output=True)


def snapshot(root: Path) -> dict[str, tuple[bytes, int]]:
    return {
        path.relative_to(root).as_posix(): (path.read_bytes(), path.stat().st_mode)
        for path in root.rglob("*")
        if path.is_file() and ".git" not in path.parts
    }


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A synced repository: one shared skill, one role, one listed and `.agents`-only extras."""
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    write(tmp_path, ".gitignore", "__pycache__/\n")
    write(tmp_path, ".claude/skills/one/SKILL.md", "---\nname: one\n---\r\nbody\r\n")
    write(tmp_path, ".claude/skills/one/scripts/run.sh").chmod(0o755)
    write(tmp_path, ".agents/skills/one/agents/openai.yaml")
    write(tmp_path, ".agents/skills/tester/SKILL.md", ROLE)
    write(tmp_path, ".agents/skills/chdb-sql/SKILL.md", "---\nname: chdb-sql\n---\n")
    git_add(tmp_path)
    assert SYNC.main([], tmp_path) == 0
    git_add(tmp_path)
    return tmp_path


def check(repo: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    """`--check`, asserting it writes nothing."""
    before = snapshot(repo)
    capsys.readouterr()
    code = SYNC.main(["--check"], repo)
    assert snapshot(repo) == before
    return code, capsys.readouterr().out


def test_the_copy_is_byte_for_byte_and_a_second_run_changes_nothing(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in ("one/SKILL.md", "one/scripts/run.sh"):
        source, copy = repo / ".claude/skills" / name, repo / ".agents/skills" / name
        assert copy.read_bytes() == source.read_bytes()
        assert SYNC.is_executable(copy) == SYNC.is_executable(source)
    assert (repo / ".codex/agents/tester.toml").is_file()
    assert (repo / ".agents/skills/one/agents/openai.yaml").is_file()
    assert (repo / ".agents/skills/chdb-sql/SKILL.md").is_file()

    before = snapshot(repo)
    assert SYNC.main([], repo) == 0
    assert snapshot(repo) == before
    assert check(repo, capsys)[0] == 0


@pytest.mark.parametrize("folder", [".claude/skills", ".agents/skills"])
def test_an_edit_in_either_folder_is_drift(
    repo: Path, capsys: pytest.CaptureFixture[str], folder: str
) -> None:
    write(repo, f"{folder}/one/SKILL.md", "edited\n")
    code, out = check(repo, capsys)
    assert code == 1
    assert "different: .agents/skills/one/SKILL.md" in out
    assert "just agents-sync" in out


def test_the_advice_follows_what_drifted(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    skills, roles = "Edit shared skills in `.claude/skills`", "Roles are edited in `.agents/skills/"
    write(repo, ".claude/skills/one/SKILL.md", "edited\n")
    out = check(repo, capsys)[1]
    assert "Run `just agents-sync` and commit the result." in out
    assert skills in out and roles not in out

    assert SYNC.main([], repo) == 0
    write(repo, ".agents/skills/tester/SKILL.md", ROLE.replace('"d"', '"new"'))
    code, out = check(repo, capsys)
    assert code == 1
    assert roles in out and skills not in out


@pytest.mark.parametrize("name", ["link.md", "agents/openai.yaml"], ids=["symlink", "agents"])
def test_what_cannot_be_copied_from_the_source_is_an_error(
    repo: Path, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    path = repo / ".claude/skills/one" / name
    if name == "link.md":
        path.symlink_to("SKILL.md")
    else:
        write(repo, f".claude/skills/one/{name}")
    git_add(repo)
    before = snapshot(repo)
    capsys.readouterr()
    assert SYNC.main([], repo) == 1
    assert f"in the source: .claude/skills/one/{name}" in capsys.readouterr().out
    assert snapshot(repo) == before


@pytest.mark.parametrize("linked", ["one/SKILL.md", "one/scripts"], ids=["file", "folder"])
def test_nothing_is_written_through_a_symlink_in_the_target(
    repo: Path, tmp_path_factory: pytest.TempPathFactory, linked: str
) -> None:
    outside = tmp_path_factory.mktemp("outside")
    target = repo / ".agents/skills" / linked
    if target.is_dir():
        shutil.rmtree(target)
        victim, destination = write(outside, "run.sh", "mine\n"), outside
    else:
        target.unlink()
        victim = destination = write(outside, "SKILL.md", "mine\n")
    target.symlink_to(destination)
    assert SYNC.main(["--check"], repo) == 1
    assert SYNC.main([], repo) == 0
    assert victim.read_text(encoding="utf-8") == "mine\n"
    assert not target.is_symlink()
    assert SYNC.main(["--check"], repo) == 0


def test_missing_and_lost_executable_bit_are_drift(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / ".agents/skills/one/SKILL.md").unlink()
    (repo / ".agents/skills/one/scripts/run.sh").chmod(0o644)
    code, out = check(repo, capsys)
    assert code == 1
    assert "missing: .agents/skills/one/SKILL.md" in out
    assert "different: .agents/skills/one/scripts/run.sh" in out
    assert SYNC.main([], repo) == 0
    assert SYNC.is_executable(repo / ".agents/skills/one/scripts/run.sh")


def test_a_file_that_left_the_source_is_extra_and_removed(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / ".claude/skills/one/scripts/run.sh").unlink()
    code, out = check(repo, capsys)
    assert code == 1
    assert "extra: .agents/skills/one/scripts/run.sh" in out
    assert SYNC.main([], repo) == 0
    assert not (repo / ".agents/skills/one/scripts").exists()
    assert (repo / ".agents/skills/one/agents/openai.yaml").is_file()


@pytest.mark.parametrize("args", [[], ["--check"]], ids=["sync", "check"])
def test_a_skill_deleted_from_the_source_cannot_linger(
    repo: Path, capsys: pytest.CaptureFixture[str], args: list[str]
) -> None:
    write(repo, ".claude/skills/two/SKILL.md")
    write(repo, ".agents/skills/two/SKILL.md")
    git_add(repo)
    (repo / ".claude/skills/two/SKILL.md").unlink()
    capsys.readouterr()
    assert SYNC.main(args, repo) == 1
    assert "extra skill: .agents/skills/two " in capsys.readouterr().out
    assert (repo / ".agents/skills/two/SKILL.md").is_file()


def test_untracked_and_ignored_files_are_not_copied(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(repo, ".claude/skills/one/new.md")
    write(repo, ".claude/skills/one/__pycache__/run.pyc")
    write(repo, ".claude/skills/one/.DS_Store")
    write(repo, ".agents/skills/one/__pycache__/run.pyc")
    code, out = check(repo, capsys)
    assert code == 0
    assert "Not copied" in out and "one/new.md" in out
    assert ".DS_Store" not in out and "__pycache__" not in out


def test_ci_checks_the_skills_on_every_pr_and_test_blocks_on_it() -> None:
    jobs = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))["jobs"]
    runs = [step.get("run", "") for step in jobs["scope"]["steps"]]
    assert "python3 infra/agents/sync.py --check" in runs
    assert "scope" in jobs["test"]["needs"]
