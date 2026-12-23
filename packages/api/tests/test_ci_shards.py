"""The split of the offline and `db` suites among `ci.yml`'s shards
(`.github/scripts/ci_shards.py`), and the places that name those shards."""

from __future__ import annotations

import importlib
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / ".github" / "scripts"
WORKFLOW = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
OFFLINE = WORKFLOW["jobs"]["offline"]["strategy"]["matrix"]["shard"]
DB = WORKFLOW["jobs"]["db"]["strategy"]["matrix"]["shard"]
SHARDS = len(OFFLINE)
#: (matrix, the weight its deal uses, the weights themselves)
MODES = [(OFFLINE, "seconds", "SECONDS"), (DB, "db_seconds", "DB_SECONDS")]


@pytest.fixture
def ci_shards(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(SCRIPTS))
    return importlib.import_module("ci_shards")


@pytest.mark.parametrize(("matrix", "weight", "weights"), MODES, ids=["offline", "db"])
def test_every_test_file_lands_in_exactly_one_shard(
    ci_shards: Any, matrix: list[int], weight: str, weights: str
) -> None:
    files = ci_shards.test_files()
    assert Path(__file__).relative_to(ci_shards.REPO_ROOT).as_posix() in files
    shards = ci_shards.deal(files, len(matrix), getattr(ci_shards, weight))
    dealt = [path for shard in shards for path in shard]
    assert sorted(dealt) == sorted(files) and len(set(files)) == len(files)


@pytest.mark.parametrize(("matrix", "weight", "weights"), MODES, ids=["offline", "db"])
def test_the_deal_does_not_depend_on_the_order_of_the_files(
    ci_shards: Any, matrix: list[int], weight: str, weights: str
) -> None:
    files, by = ci_shards.test_files(), getattr(ci_shards, weight)
    shards = [set(shard) for shard in ci_shards.deal(files, len(matrix), by)]
    assert shards == [set(shard) for shard in ci_shards.deal(files[::-1], len(matrix), by)]


@pytest.mark.parametrize(("matrix", "weight", "weights"), MODES, ids=["offline", "db"])
def test_each_shard_keeps_the_order_of_the_unsharded_run(
    ci_shards: Any, matrix: list[int], weight: str, weights: str
) -> None:
    files = ci_shards.test_files()
    for shard in ci_shards.deal(files, len(matrix), getattr(ci_shards, weight)):
        assert shard == [path for path in files if path in set(shard)]


@pytest.mark.parametrize(("matrix", "weight", "weights"), MODES, ids=["offline", "db"])
def test_no_shard_is_longer_than_the_slowest_file_or_a_fair_share(
    ci_shards: Any, matrix: list[int], weight: str, weights: str
) -> None:
    files, by = ci_shards.test_files(), getattr(ci_shards, weight)
    totals = [sum(by(path) for path in shard) for shard in ci_shards.deal(files, len(matrix), by)]
    fair = 1.1 * sum(totals) / len(matrix)
    assert max(totals) <= max(*getattr(ci_shards, weights).values(), fair)


@pytest.mark.parametrize("weights", ["SECONDS", "DB_SECONDS"])
def test_every_weighted_file_exists(ci_shards: Any, weights: str) -> None:
    """A renamed slow file would silently fall back to the default weight."""
    assert set(getattr(ci_shards, weights)) <= set(ci_shards.test_files())


@pytest.mark.parametrize(("mode", "matrix"), [([], OFFLINE), (["--db"], DB)], ids=["offline", "db"])
def test_the_command_deals_with_the_weights_of_its_mode(
    ci_shards: Any, mode: list[str], matrix: list[int]
) -> None:
    done = subprocess.run(
        [sys.executable, str(SCRIPTS / "ci_shards.py"), *mode, f"1/{len(matrix)}"],
        capture_output=True,
        text=True,
        check=True,
    )
    by = ci_shards.db_seconds if mode else ci_shards.seconds
    assert done.stdout.split() == ci_shards.deal(ci_shards.test_files(), len(matrix), by)[0]


def test_the_db_tests_are_counted_before_the_marker_expression(tmp_path: Path) -> None:
    """`lint` collects the offline tests only; the same run counts the `db` ones."""
    (tmp_path / "pytest.ini").write_text("[pytest]\nmarkers =\n    db\n    integration\n    slow\n")
    (tmp_path / "test_marks.py").write_text(
        "import pytest\n"
        "def test_offline(): pass\n"
        "@pytest.mark.db\n"
        "@pytest.mark.parametrize('n', [1, 2])\n"
        "def test_db(n): pass\n"
        "@pytest.mark.db\n"
        "@pytest.mark.integration\n"
        "def test_live(): pass\n"
        "@pytest.mark.db\n"
        "@pytest.mark.slow\n"
        "def test_slow(): pass\n"
    )

    def count(*args: str, expression: str) -> tuple[str, str]:
        env = {
            **os.environ,
            "PYTHONPATH": str(SCRIPTS),
            "QUALIFY_CI_COUNT_FILE": str(tmp_path / "count"),
            "QUALIFY_CI_DB_COUNT_FILE": str(tmp_path / "db-count"),
        }
        command = [sys.executable, "-m", "pytest", "-p", "ci_shards", "-m", expression, *args]
        subprocess.run(command, cwd=tmp_path, env=env, capture_output=True, check=True)
        return (tmp_path / "count").read_text(), (tmp_path / "db-count").read_text()

    offline = "not integration and not db and not slow"
    assert count("--collect-only", expression=offline) == ("1\n", "2\n")
    assert count(expression="db and not integration and not slow")[0] == "2\n"


def test_just_merge_names_every_shard_of_the_workflow() -> None:
    recipe = (ROOT / "justfile").read_text(encoding="utf-8")
    named = re.search(r'required_if_present="([^"]*)"', recipe)
    assert named
    for job, matrix in (("offline", OFFLINE), ("db", DB)):
        assert matrix == list(range(1, len(matrix) + 1))
        found = [name for name in named[1].split() if name == job or name.startswith(f"{job}-")]
        assert found == [f"{job}-{shard}" for shard in matrix]
        assert WORKFLOW["jobs"][job]["name"] == f"{job}-${{{{ matrix.shard }}}}"


def test_the_partial_coverage_note_counts_the_offline_shards() -> None:
    steps = WORKFLOW["jobs"]["test"]["steps"]
    (summary,) = [s["run"] for s in steps if s.get("name") == "Coverage summary (per package)"]
    assert f"-lt {SHARDS} ]" in summary and f"of {SHARDS} shards" in summary


def test_files_are_picked_as_pytest_does(ci_shards: Any, tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text('[tool.pytest.ini_options]\ntestpaths = ["a"]\n')
    for name in (
        "a/test_one.py",
        "a/deep/two_test.py",
        "a/conftest.py",
        "a/helpers.py",
        "a/.venv/test_hidden.py",
        "a/node_modules/test_vendored.py",
        "b/test_outside.py",
    ):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    assert ci_shards.test_files(tmp_path) == ["a/deep/two_test.py", "a/test_one.py"]


def test_files_follow_the_order_of_testpaths_then_sort(ci_shards: Any, tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text('[tool.pytest.ini_options]\ntestpaths = ["z", "a"]\n')
    for name in ("a/test_1.py", "z/test_9.py", "z/test_2.py"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    assert ci_shards.test_files(tmp_path) == ["z/test_2.py", "z/test_9.py", "a/test_1.py"]
