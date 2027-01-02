"""Are these merged PRs usable as tasks for the agents' experiment? Runs no agent.

    python tareas_experimento.py <repo> <disposable worktree> <merge> [<merge> ...]

For each merge commit, at its first parent: the PR's own tests must fail with the old code and
pass with the PR's code. Then the mixin prototype (H01) is applied to the old code, and the same
tests must still pass or fail as they did before it. `db`, `integration` and browser tests are
left out. It does NOT check that the PR touches the file being split: look at its diff first.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

repo, tree, merges = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), sys.argv[3:]


def git(*args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(tree), *args], capture_output=True, text=True, check=True
    ).stdout


def tests(files: list[str]) -> str:
    # browser tests need the whole app running
    files = [f for f in files if (tree / f).exists() and "e2e" not in f]
    if not files:
        return "no files"
    src = [str(tree), *(str(p / "src") for p in sorted((tree / "packages").iterdir()))]
    env = os.environ | {"PYTHONPATH": ":".join(src), "PYTHONHASHSEED": "0"}
    run = subprocess.run(
        [str(repo / ".venv/bin/python"), "-m", "pytest", "-q", "--no-header", "--tb=no"]
        + ["-p", "no:cacheprovider", "-m", "not db and not integration", *files],
        cwd=tree,
        env=env,
        capture_output=True,
        text=True,
    )
    last = (run.stdout.splitlines() or [run.stderr[-300:]])[-1]
    found = re.findall(r"(\d+) (passed|failed|error)", last)
    return ", ".join(f"{n} {what}" for n, what in found) or last


def require_disposable() -> None:
    """clean() discards work: run only on a linked worktree that has nothing to lose."""
    try:
        top, own, common = git(
            "rev-parse",
            "--path-format=absolute",
            "--show-toplevel",
            "--git-dir",
            "--git-common-dir",
        ).splitlines()
        dirty = git("status", "--porcelain", "--untracked-files=all")
    except (subprocess.CalledProcessError, OSError):
        raise SystemExit(f"{tree} is not a git worktree: refusing to run") from None
    if Path(top).resolve() != tree or tree == repo or Path(own).resolve() == Path(common).resolve():
        raise SystemExit(f"{tree} is not the top of a linked worktree: refusing to run")
    if dirty:
        raise SystemExit(f"{tree} has uncommitted changes: refusing to run")


def clean(commit: str) -> None:
    git("reset", "-q", "--hard")
    git("clean", "-qfd")
    git("checkout", "-q", "--detach", commit)


require_disposable()  # once: later the tree is dirtied by this script itself
for merge in merges:
    parent = git("rev-parse", f"{merge}^1").strip()
    changed = git("diff", "--name-only", "--diff-filter=AM", parent, merge).split()
    own = [f for f in changed if re.search(r"(^|/)test_[^/]*\.py$", f)]
    clean(parent)
    before = tests(own)
    git("checkout", "-q", merge, "--", *own)
    old_code = tests(own)
    clean(merge)
    new_code = tests(own)
    clean(parent)
    made = subprocess.run(
        [sys.executable, str(Path(__file__).with_name("prototipo_mixin.py")), str(tree), "clip"],
        capture_output=True,
        text=True,
    )
    split = tests(own) if made.returncode == 0 else made.stderr[-200:]
    print(
        f"{merge[:9]} tests={len(own)} | old code, new tests: {old_code} | new code: {new_code}"
        f" | old tests: {before} | old tests with the prototype: {split}",
        flush=True,
    )
clean(git("rev-parse", "HEAD").strip())
