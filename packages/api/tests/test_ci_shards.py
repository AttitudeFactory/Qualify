"""The split of the offline suite among `ci.yml`'s shards (`.github/scripts/ci_shards.py`)."""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

import pytest

SCRIPTS = Path(__file__).resolve().parents[3] / ".github" / "scripts"
SHARDS = 4


@pytest.fixture
def ci_shards(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(SCRIPTS))
    return importlib.import_module("ci_shards")


def test_every_test_file_lands_in_exactly_one_shard(ci_shards: Any) -> None:
    files = ci_shards.test_files()
    assert Path(__file__).relative_to(ci_shards.REPO_ROOT).as_posix() in files
    dealt = [path for shard in ci_shards.deal(files, SHARDS) for path in shard]
    assert sorted(dealt) == sorted(files) and len(set(files)) == len(files)


def test_the_deal_does_not_depend_on_the_order_of_the_files(ci_shards: Any) -> None:
    files = ci_shards.test_files()
    shards = [set(shard) for shard in ci_shards.deal(files, SHARDS)]
    assert shards == [set(shard) for shard in ci_shards.deal(files[::-1], SHARDS)]


def test_each_shard_keeps_the_order_of_the_unsharded_run(ci_shards: Any) -> None:
    files = ci_shards.test_files()
    for shard in ci_shards.deal(files, SHARDS):
        assert shard == [path for path in files if path in set(shard)]


def test_no_shard_is_longer_than_the_slowest_file_or_a_fair_share(ci_shards: Any) -> None:
    files = ci_shards.test_files()
    weight = ci_shards.SECONDS
    totals = [
        sum(ci_shards.seconds(path) for path in shard) for shard in ci_shards.deal(files, SHARDS)
    ]
    assert max(totals) <= max(*weight.values(), 1.1 * sum(totals) / SHARDS)


def test_every_weighted_file_exists(ci_shards: Any) -> None:
    """A renamed slow file would silently fall back to the default weight."""
    assert set(ci_shards.SECONDS) <= set(ci_shards.test_files())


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
