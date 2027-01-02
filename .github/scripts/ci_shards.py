"""Deal the test files among the shards of `ci.yml`'s `offline` and `db` matrices.

    uv run python .github/scripts/ci_shards.py 1/8 > shard.txt        # offline
    uv run python .github/scripts/ci_shards.py --db 1/3 > shard.txt   # `db` weights
    uv run pytest @shard.txt ...

A `db` shard has its own Postgres and Redis and runs 4 pytest-xdist workers, each with its own
database in them (`testing/testdb.py`): some tests search across every business, so never two
processes on one database.

Offline, every file pytest would collect under pyproject's `testpaths` lands in exactly one
shard; with `--db`, only the files that can hold `db` tests (`db_test_files`), so a `db` job
does not import the rest of the suite. Either way they are dealt heaviest first, each to the
lightest shard so far; inside a shard the files keep the order of the unsharded run
(`testpaths` order, sorted within each). `ci.yml` also proves it at run time: the tests run by
each matrix's shards must add up to what one unsharded `--collect-only` counted.
`e2e-daily.yml` deals the browser tests the same way:

    uv run python .github/scripts/ci_shards.py --e2e 1/8

Whole files of `tests/e2e`, without the ones that need their own switches (`E2E_SWITCHED`).

Those numbers are written by this same file, loaded as a pytest plugin (`-p ci_shards`, see
the bottom).
"""

from __future__ import annotations

import os
import re
import sys
import tomllib
from collections.abc import Callable
from fnmatch import fnmatch
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]

# pytest's defaults for `python_files` and `norecursedirs`; pyproject overrides neither.
PYTHON_FILES = ("test_*.py", "*_test.py")
NO_RECURSE = ("*.egg", ".*", "_darcs", "build", "CVS", "dist", "node_modules", "venv", "{arch}")

#: How a file gets the `db` marker here: it writes `mark.db` (`pytest.mark.db`, inside a list
#: or a `pytest.param`, ...). No conftest under `testpaths` adds it (the tests check).
DB_MARK = re.compile(r"\bmark\.db\b")

# Seconds on a GitHub runner: run 51433447660, 2026-12-23 (offline with coverage, sysmon;
# `db` without), from the timestamps of pytest's progress lines. Only balance depends on
# these: a stale number makes one shard longer, never loses a test.
#: What importing one more file adds to a shard's collection (a rough average).
COLLECT_SECONDS = 0.2
DEFAULT_SECONDS = 0.3
SECONDS = {
    "packages/api/tests/test_brand_style_rounds.py": 105,
    "packages/api/tests/test_style_lost_sentences.py": 64,
    "packages/api/tests/test_eval_estilo_propuestas.py": 57,
    "packages/api/tests/test_server_deploy_disk.py": 42,
    "packages/api/tests/test_style_only_allowed_texts.py": 37,
    "packages/api/tests/test_video_pipeline_local.py": 33,
    "packages/api/tests/test_style_offers.py": 31,
    "packages/api/tests/test_brand_style_phrases.py": 22,
    "packages/api/tests/test_eval_capa_estilo.py": 21,
    "packages/api/tests/test_style_units.py": 20,
    "packages/api/tests/test_style_beside_a_warning.py": 18,
    "Qualify/test_generator_voice_and_copy.py": 17,
    "packages/api/tests/test_scrapecreators_gate_sanctity.py": 14,
    "packages/creative/tests/test_seasonal_sticker_c.py": 12,
    "packages/api/tests/test_style_layer.py": 11,
    "Qualify/test_timeline_secs_js.py": 11,
    "packages/api/tests/test_style_denials.py": 10,
    "packages/creative/tests/test_video_speed.py": 10,
    "Qualify/test_business_states_registered.py": 10,
    "packages/api/tests/test_brand_style_mail.py": 10,
    "Qualify/test_whatsapp_page.py": 9,
    "packages/api/tests/test_creative_media_byteplus.py": 9,
    "packages/api/tests/test_reel_keep.py": 8,
    "packages/api/tests/test_style_beside_a_typed_warning.py": 8,
    "packages/api/tests/test_business_info.py": 7,
    "packages/api/tests/test_plans.py": 7,
    "packages/creative/tests/test_video_join_transitions.py": 7,
    "packages/api/tests/test_creative_queue_pipeline.py": 7,
    "Qualify/test_nav_one_name.py": 7,
    "packages/api/tests/test_image_pipeline_module.py": 6,
    "Qualify/test_assistant_panel.py": 6,
    "packages/api/tests/test_style_line_breaks.py": 6,
    "packages/creative/tests/test_seasonal_recipes.py": 6,
    "packages/creative/tests/test_video_shots.py": 6,
    "packages/api/tests/test_reel_analysis_door_sanctity.py": 5,
    "Qualify/test_auth_state.py": 5,
    "packages/api/tests/test_creative_part_final.py": 5,
    "packages/api/tests/test_reel_reference.py": 5,
    "packages/creative/tests/test_video_text_overlay.py": 5,
    "Qualify/test_draft_detail_parts.py": 5,
    "packages/api/tests/test_image_style_run.py": 5,
    "packages/api/tests/test_clip_avatar.py": 4,
    "packages/creative/tests/test_video_layer_overlay.py": 4,
    "packages/api/tests/test_claude_attribution.py": 4,
    "packages/api/tests/test_code_graph_sync.py": 4,
    "packages/shared/tests/test_object_store_sanctity.py": 4,
}
#: The same for the `db` shards. A file not listed here: `DB_DEFAULT_SECONDS` if it is all
#: `db` tests by its name, `DB_MIXED_SECONDS` if it only holds some.
DB_DEFAULT_SECONDS = 0.4
DB_MIXED_SECONDS = 0.1
DB_SECONDS = {
    "packages/api/tests/test_clip_approved_edit_db.py": 46,
    "packages/api/tests/test_worktree_db_db.py": 45,
    "packages/api/tests/test_brand_style_rounds_db.py": 20,
    "packages/api/tests/test_local_media_move_db.py": 19,
    "packages/api/tests/test_creative_part_final_db.py": 16,
    "packages/api/tests/test_creative_part_join_db.py": 15,
    "packages/api/tests/test_brand_style_gate_db.py": 14,
    "Qualify/test_brand_style_choice_db.py": 13,
    "Qualify/test_reels_filters_tenant_db.py": 13,
    "packages/api/tests/test_style_text_edit_db.py": 11,
    "packages/api/tests/test_planner_db.py": 9,
    "packages/api/tests/test_slow_query_log_db.py": 7,
    "packages/api/tests/test_whatsapp_flow_endpoint_db.py": 6,
    "packages/api/tests/test_whatsapp_flow_live_db.py": 6,
    "packages/api/tests/test_creative_final_video_db.py": 5,
    "packages/api/tests/test_whatsapp_menu_atomic_db.py": 5,
    "packages/api/tests/test_whatsapp_flow_alerts_db.py": 4,
    "packages/api/tests/test_data_templates_db.py": 4,
    "packages/api/tests/test_whatsapp_order_form_db.py": 4,
    "packages/api/tests/test_ad_results_db.py": 4,
}


def seconds(path: str) -> float:
    # `*_db.py` is the house name for files that are all `db` tests: nothing to run offline.
    run = SECONDS.get(path, 0 if path.endswith("_db.py") else DEFAULT_SECONDS)
    return COLLECT_SECONDS + run


def db_seconds(path: str) -> float:
    default = DB_DEFAULT_SECONDS if path.endswith("_db.py") else DB_MIXED_SECONDS
    return COLLECT_SECONDS + DB_SECONDS.get(path, default)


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


def db_test_files(root: Path = REPO_ROOT) -> list[str]:
    """The `test_files` that can hold `db` tests: by name (`*_db.py`) or because their text
    writes the marker. Errs on the side of including (a comment is enough). A `db` test this
    misses is a red run: the `db` shards then run fewer tests than `lint` counted."""
    return [
        path
        for path in test_files(root)
        if path.endswith("_db.py") or DB_MARK.search((root / path).read_text(encoding="utf-8"))
    ]


#: Browser test files that only run with the switches of `just e2e-editar-video`.
E2E_SWITCHED = ("tests/e2e/test_edit_made_clip.py", "tests/e2e/test_move_in_create.py")


def e2e_test_files(root: Path = REPO_ROOT) -> list[str]:
    """The browser test files the shards of `e2e-daily.yml` share, sorted."""
    found = {
        path.relative_to(root).as_posix()
        for pattern in PYTHON_FILES
        for path in (root / "tests" / "e2e").rglob(pattern)
    }
    return sorted(found - set(E2E_SWITCHED))


def e2e_weight(path: str, root: Path = REPO_ROOT) -> float:
    """No timings for the browser tests: the number of test functions stands for them."""
    return 1 + len(re.findall(r"^\s*def test_", (root / path).read_text(encoding="utf-8"), re.M))


def deal(
    files: list[str], shards: int, weight: Callable[[str], float] = seconds
) -> list[list[str]]:
    """`files` split in `shards` lists of similar total seconds, each in the order of `files`."""
    dealt: list[list[str]] = [[] for _ in range(shards)]
    totals = [0.0] * shards
    for path in sorted(files, key=lambda p: (-weight(p), p)):
        lightest = totals.index(min(totals))
        dealt[lightest].append(path)
        totals[lightest] += weight(path)
    position = {path: i for i, path in enumerate(files)}
    return [sorted(shard, key=position.__getitem__) for shard in dealt]


# --- pytest plugin: the number of tests run (or, with --collect-only, selected) goes to
# the file named by QUALIFY_CI_COUNT_FILE. A run that stopped early writes a lower number.
# Under pytest-xdist this is loaded in the controller and in every worker: only the
# controller writes. It hears `logfinish` for each test a worker finished, so the test a
# worker crashed in is not counted.
_ran = 0


# The `db` tests of the whole suite, for the run that names QUALIFY_CI_DB_COUNT_FILE (`lint`'s
# unsharded `--collect-only`): `tryfirst`, before `-m` takes them out of the items.
@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if not os.environ.get("QUALIFY_CI_DB_COUNT_FILE"):
        return
    count = sum(
        1
        for item in items
        if item.get_closest_marker("db")
        and not item.get_closest_marker("integration")
        and not item.get_closest_marker("slow")
    )
    # A distributed run collects in the workers only: they hand the number to the controller.
    output = getattr(config, "workeroutput", None)
    if output is None:
        _write("QUALIFY_CI_DB_COUNT_FILE", count)
    else:
        output["ci_db_tests"] = count


@pytest.hookimpl(optionalhook=True)  # pytest-xdist's, in the controller
def pytest_testnodedown(node: object) -> None:
    # Every worker collects the whole suite, so each reports the same number.
    count = getattr(node, "workeroutput", {}).get("ci_db_tests")
    if count is not None:
        _write("QUALIFY_CI_DB_COUNT_FILE", count)


def _write(variable: str, count: int) -> None:
    Path(os.environ[variable]).write_text(f"{count}\n", encoding="utf-8")


def pytest_runtest_logfinish() -> None:
    global _ran
    _ran += 1


def pytest_sessionfinish(session: pytest.Session) -> None:
    if hasattr(session.config, "workerinput"):
        return  # an xdist worker
    count = session.testscollected if session.config.option.collectonly else _ran
    _write("QUALIFY_CI_COUNT_FILE", count)


if __name__ == "__main__":
    args = sys.argv[1:]
    db, e2e = args[0] == "--db", args[0] == "--e2e"
    index, total = (int(part) for part in args[-1].split("/"))
    if not 1 <= index <= total:
        sys.exit(f"ci_shards: shard {index}/{total} does not exist")
    if e2e:
        files, weight = e2e_test_files(), e2e_weight
    else:
        files, weight = (db_test_files(), db_seconds) if db else (test_files(), seconds)
    shard = deal(files, total, weight)[index - 1]
    # An empty list would leave `pytest @shard.txt` with no paths: it collects everything.
    if not shard:
        sys.exit(f"ci_shards: shard {index}/{total} has no test files")
    print("\n".join(shard))
