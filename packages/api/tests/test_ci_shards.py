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
#: (matrix, the files it deals, the weight its deal uses, the weights themselves)
MODES = [
    (OFFLINE, "test_files", "seconds", "SECONDS"),
    (DB, "db_test_files", "db_seconds", "DB_SECONDS"),
]


@pytest.fixture
def ci_shards(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(SCRIPTS))
    return importlib.import_module("ci_shards")


@pytest.mark.parametrize(("matrix", "source", "weight", "weights"), MODES, ids=["offline", "db"])
def test_every_test_file_lands_in_exactly_one_shard(
    ci_shards: Any, matrix: list[int], source: str, weight: str, weights: str
) -> None:
    files = getattr(ci_shards, source)()
    # This file writes the marker too (below), so both deals hold it.
    assert Path(__file__).relative_to(ci_shards.REPO_ROOT).as_posix() in files
    shards = ci_shards.deal(files, len(matrix), getattr(ci_shards, weight))
    dealt = [path for shard in shards for path in shard]
    assert sorted(dealt) == sorted(files) and len(set(files)) == len(files)


@pytest.mark.parametrize(("matrix", "source", "weight", "weights"), MODES, ids=["offline", "db"])
def test_the_deal_does_not_depend_on_the_order_of_the_files(
    ci_shards: Any, matrix: list[int], source: str, weight: str, weights: str
) -> None:
    files, by = getattr(ci_shards, source)(), getattr(ci_shards, weight)
    shards = [set(shard) for shard in ci_shards.deal(files, len(matrix), by)]
    assert shards == [set(shard) for shard in ci_shards.deal(files[::-1], len(matrix), by)]


@pytest.mark.parametrize(("matrix", "source", "weight", "weights"), MODES, ids=["offline", "db"])
def test_each_shard_keeps_the_order_of_the_unsharded_run(
    ci_shards: Any, matrix: list[int], source: str, weight: str, weights: str
) -> None:
    files = getattr(ci_shards, source)()
    for shard in ci_shards.deal(files, len(matrix), getattr(ci_shards, weight)):
        assert shard == [path for path in files if path in set(shard)]


@pytest.mark.parametrize(("matrix", "source", "weight", "weights"), MODES, ids=["offline", "db"])
def test_no_shard_is_longer_than_the_slowest_file_or_a_fair_share(
    ci_shards: Any, matrix: list[int], source: str, weight: str, weights: str
) -> None:
    files, by = getattr(ci_shards, source)(), getattr(ci_shards, weight)
    totals = [sum(by(path) for path in shard) for shard in ci_shards.deal(files, len(matrix), by)]
    fair = 1.1 * sum(totals) / len(matrix)
    slowest = ci_shards.COLLECT_SECONDS + max(getattr(ci_shards, weights).values())
    assert max(totals) <= max(slowest, fair)


@pytest.mark.parametrize(
    ("source", "weights"), [("test_files", "SECONDS"), ("db_test_files", "DB_SECONDS")]
)
def test_every_weighted_file_exists(ci_shards: Any, source: str, weights: str) -> None:
    """A renamed slow file would silently fall back to the default weight."""
    assert set(getattr(ci_shards, weights)) <= set(getattr(ci_shards, source)())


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
    files = ci_shards.db_test_files() if mode else ci_shards.test_files()
    assert done.stdout.split() == ci_shards.deal(files, len(matrix), by)[0]


@pytest.mark.parametrize("mode", [[], ["--db"]], ids=["offline", "db"])
def test_an_empty_shard_is_an_error_not_an_empty_list(mode: list[str]) -> None:
    """`pytest @shard.txt` with no paths would collect the whole suite."""
    done = subprocess.run(
        [sys.executable, str(SCRIPTS / "ci_shards.py"), *mode, "9999/9999"],
        capture_output=True,
        text=True,
    )
    assert done.returncode == 1 and not done.stdout
    assert "no test files" in done.stderr


#: One file per way of writing the marker; `test_no.py` has none of them.
DB_SPELLINGS = {
    "test_decorator.py": "@pytest.mark.db\ndef test_a(): pass\n",
    "test_module.py": "pytestmark = pytest.mark.db\ndef test_a(): pass\n",
    "test_list.py": "pytestmark = [pytest.mark.asyncio, pytest.mark.db]\ndef test_a(): pass\n",
    "test_param.py": (
        "@pytest.mark.parametrize('n', [pytest.param(1, marks=pytest.mark.db), 2])\n"
        "def test_a(n): pass\n"
    ),
    "test_from.py": "from pytest import mark\n@mark.db\ndef test_a(): pass\n",
    "test_class.py": "@pytest.mark.db\nclass TestA:\n    def test_a(self): pass\n",
    "test_no.py": "@pytest.mark.dbx\ndef test_a(): pass\n",
}


def test_every_way_of_writing_the_db_marker_is_found(ci_shards: Any, tmp_path: Path) -> None:
    """Held against pytest itself: the files with a selected `db` test are the ones dealt."""
    (tmp_path / "pyproject.toml").write_text(
        "[tool.pytest.ini_options]\ntestpaths = ['.']\nmarkers = ['db', 'dbx', 'asyncio']\n"
    )
    for name, body in DB_SPELLINGS.items():
        (tmp_path / name).write_text(f"import pytest\n{body}")
    command = [sys.executable, "-m", "pytest", "--collect-only", "-q", "-m", "db"]
    done = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True, check=True)
    selected = {line.split("::")[0] for line in done.stdout.splitlines() if "::" in line}
    assert selected == set(DB_SPELLINGS) - {"test_no.py"}
    assert set(ci_shards.db_test_files(tmp_path)) == selected


def test_no_conftest_hands_out_the_db_marker(ci_shards: Any) -> None:
    """`db_test_files` reads test files only: a marker added from a conftest would be missed."""
    root = ci_shards.REPO_ROOT
    folders = {Path(path).parent for path in ci_shards.test_files()}
    above = {parent for folder in folders for parent in (folder, *folder.parents)}
    conftests = [root / folder / "conftest.py" for folder in above]
    found = [path for path in conftests if path.is_file()]
    assert root / "conftest.py" in found
    for path in found:
        text = path.read_text(encoding="utf-8")
        assert not ci_shards.DB_MARK.search(text), path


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


#: Writes down every write of a count file, by whichever process makes it.
SPY = """
from pathlib import Path

real = Path.write_text

def spy(self, data, *args, **kwargs):
    if self.name.endswith("count"):
        with open(f"{self}.writes", "a", encoding="utf-8") as log:
            log.write(data)
    return real(self, data, *args, **kwargs)

Path.write_text = spy
"""


def run_counted(folder: Path, body: str, *args: str) -> tuple[int, dict[str, str]]:
    """A tiny suite in a real pytest subprocess with the plugin: its exit code, and what was
    written to each count file (every write, in order)."""
    (folder / "pytest.ini").write_text("[pytest]\nmarkers =\n    db\n    integration\n    slow\n")
    (folder / "conftest.py").write_text(SPY)
    (folder / "test_tiny.py").write_text(f"import os\nimport pytest\n{body}")
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join(filter(None, [str(SCRIPTS), os.environ.get("PYTHONPATH")])),
        "QUALIFY_CI_COUNT_FILE": str(folder / "count"),
        "QUALIFY_CI_DB_COUNT_FILE": str(folder / "db-count"),
    }
    command = [sys.executable, "-m", "pytest", "-p", "ci_shards", *args]
    done = subprocess.run(command, cwd=folder, env=env, capture_output=True, text=True)
    written = {path.stem: path.read_text() for path in folder.glob("*.writes")}
    return done.returncode, written


#: Four offline tests and two `db` ones.
TINY = (
    "@pytest.mark.parametrize('n', range(4))\n"
    "def test_offline(n): pass\n"
    "@pytest.mark.db\n"
    "@pytest.mark.parametrize('n', range(2))\n"
    "def test_db(n): pass\n"
)


@pytest.mark.parametrize("args", [[], ["-n", "2"]], ids=["one process", "xdist"])
@pytest.mark.parametrize("collect_only", [False, True], ids=["run", "collect-only"])
def test_each_count_is_written_once(tmp_path: Path, args: list[str], collect_only: bool) -> None:
    extra = ["--collect-only"] if collect_only else []
    code, written = run_counted(tmp_path, TINY, "-m", "not db", *args, *extra)
    assert code == 0
    assert written["count"] == "4\n"
    # In a distributed run every worker reports the same number as it goes down.
    assert set(written["db-count"].split()) == {"2"}
    if not args or collect_only:
        assert written["db-count"] == "2\n"


def test_a_crashed_worker_leaves_the_count_short(tmp_path: Path) -> None:
    body = (
        "@pytest.mark.parametrize('n', range(6))\n"
        "def test_a(n):\n"
        "    if n == 2:\n"
        "        os._exit(1)\n"
    )
    code, written = run_counted(tmp_path, body, "-n", "2")
    assert code != 0
    assert written["count"] == "5\n"


def test_an_early_stop_leaves_the_count_short(tmp_path: Path) -> None:
    body = "@pytest.mark.parametrize('n', range(200))\ndef test_a(n): assert n\n"
    code, written = run_counted(tmp_path, body, "-n", "2", "-x")
    assert code != 0
    assert int(written["count"]) < 200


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
