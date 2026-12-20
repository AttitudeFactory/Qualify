"""Deal the offline test files among the shards of `ci.yml`'s `offline` matrix.

    uv run python .github/scripts/ci_shards.py 1/4 > shard.txt
    uv run pytest @shard.txt ...

Every file pytest would collect under pyproject's `testpaths` lands in exactly one shard,
heaviest first, each to the lightest shard so far; inside a shard the files keep the order of
the unsharded run (`testpaths` order, sorted within each). `ci.yml` also proves it at run time: the
tests run by the shards must add up to one unsharded `--collect-only`. Both numbers are
written by this same file, loaded as a pytest plugin (`-p ci_shards`, see the bottom).
"""

from __future__ import annotations

import os
import sys
import tomllib
from fnmatch import fnmatch
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

# pytest's defaults for `python_files` and `norecursedirs`; pyproject overrides neither.
PYTHON_FILES = ("test_*.py", "*_test.py")
NO_RECURSE = ("*.egg", ".*", "_darcs", "build", "CVS", "dist", "node_modules", "venv", "{arch}")

# Seconds on a GitHub runner, coverage (sysmon) on: run 50653329853, 2026-12-20. Only balance
# depends on them: a stale number makes one shard longer, never loses a test.
DEFAULT_SECONDS = 0.4
SECONDS = {
    "packages/api/tests/test_video_pipeline_local.py": 40,
    "packages/creative/tests/test_video_speed.py": 28,
    "packages/api/tests/test_clip_avatar.py": 22,
    "packages/creative/tests/test_video_join_transitions.py": 19,
    "packages/api/tests/test_video_pipeline_local_heartbeat.py": 17,
    "packages/creative/tests/test_seasonal_sticker_c.py": 15,
    "packages/api/tests/test_video_pipeline_local_sources.py": 14,
    "Qualify/test_business_states_registered.py": 12,
    "Qualify/test_generator_voice_and_copy.py": 12,
    "Qualify/test_timeline_secs_js.py": 11,
    "Qualify/test_assistant_panel.py": 10,
    "packages/api/tests/test_scrapecreators_gate_sanctity.py": 10,
    "packages/creative/tests/test_video_sound.py": 10,
    "Qualify/test_whatsapp_page.py": 8,
    "packages/api/tests/test_creative_media_byteplus.py": 8,
}


def seconds(path: str) -> float:
    # `*_db.py` is the house name for files that are all `db` tests: nothing to run here.
    return SECONDS.get(path, 0.02 if path.endswith("_db.py") else DEFAULT_SECONDS)


def test_files(root: Path = REPO_ROOT) -> list[str]:
    """Repo-relative POSIX paths of every test file under `testpaths`: in `testpaths` order
    (as the unsharded run), sorted within each."""
    config = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    ordered: list[str] = []
    for testpath in config["tool"]["pytest"]["ini_options"]["testpaths"]:
        found: set[str] = set()
        for folder, folders, names in os.walk(root / testpath):
            folders[:] = [f for f in folders if not any(fnmatch(f, p) for p in NO_RECURSE)]
            found.update(
                (Path(folder) / name).relative_to(root).as_posix()
                for name in names
                if any(fnmatch(name, pattern) for pattern in PYTHON_FILES)
            )
        ordered += sorted(found - set(ordered))
    return ordered


def deal(files: list[str], shards: int) -> list[list[str]]:
    """`files` split in `shards` lists of similar total seconds, each in the order of `files`."""
    dealt: list[list[str]] = [[] for _ in range(shards)]
    totals = [0.0] * shards
    for path in sorted(files, key=lambda p: (-seconds(p), p)):
        lightest = totals.index(min(totals))
        dealt[lightest].append(path)
        totals[lightest] += seconds(path)
    position = {path: i for i, path in enumerate(files)}
    return [sorted(shard, key=position.__getitem__) for shard in dealt]


# --- pytest plugin: the number of tests run (or, with --collect-only, selected) goes to
# the file named by QUALIFY_CI_COUNT_FILE. A run that stopped early writes a lower number.
_ran = 0


def pytest_runtest_logfinish() -> None:
    global _ran
    _ran += 1


def pytest_sessionfinish(session) -> None:  # noqa: ANN001 — pytest.Session; stdlib only here
    count = session.testscollected if session.config.option.collectonly else _ran
    Path(os.environ["QUALIFY_CI_COUNT_FILE"]).write_text(f"{count}\n", encoding="utf-8")


if __name__ == "__main__":
    index, total = (int(part) for part in sys.argv[1].split("/"))
    if not 1 <= index <= total:
        sys.exit(f"ci_shards: shard {index}/{total} does not exist")
    print("\n".join(deal(test_files(), total)[index - 1]))
