"""Deal the test files among the shards of `ci.yml`'s `offline` and `db` matrices.

    uv run python .github/scripts/ci_shards.py 1/8 > shard.txt        # offline
    uv run python .github/scripts/ci_shards.py --db 1/3 > shard.txt   # `db` weights
    uv run pytest @shard.txt ...

A `db` shard has its own Postgres and Redis: the tests of one database still run one at a
time (some search across every business), so never pytest-xdist on a shared one.

Every file pytest would collect under pyproject's `testpaths` lands in exactly one shard,
heaviest first, each to the lightest shard so far; inside a shard the files keep the order of
the unsharded run (`testpaths` order, sorted within each). `ci.yml` also proves it at run time: the
tests run by each matrix's shards must add up to what one unsharded `--collect-only` counted.
Those numbers are written by this same file, loaded as a pytest plugin (`-p ci_shards`, see
the bottom).
"""

from __future__ import annotations

import os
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

# Seconds on a GitHub runner: run 51386931410, 2026-12-23 (offline with coverage, sysmon;
# `db` without). Two are estimates with the garbage collector frozen (root conftest.py), which
# that run did not have: `test_video_pipeline_local.py` (it took 143 s) and
# `test_clip_approved_edit_db.py` (314 s). Only balance depends on these: a stale number
# makes one shard longer, never loses a test.
DEFAULT_SECONDS = 0.25
SECONDS = {
    "packages/api/tests/test_style_lost_sentences.py": 95,
    "packages/api/tests/test_brand_style_rounds.py": 91,
    "packages/api/tests/test_merge_gate.py": 78,  # local, 2026-12-23, less the time in `rm`
    "packages/api/tests/test_eval_estilo_propuestas.py": 64,
    "packages/api/tests/test_server_deploy_disk.py": 41,
    "packages/api/tests/test_style_only_allowed_texts.py": 36,
    "packages/api/tests/test_style_offers.py": 35,
    "packages/api/tests/test_eval_capa_estilo.py": 29,
    "packages/creative/tests/test_video_speed.py": 28,
    "packages/api/tests/test_style_units.py": 26,
    "packages/api/tests/test_style_beside_a_warning.py": 20,
    "packages/api/tests/test_video_pipeline_local.py": 20,
    "packages/creative/tests/test_video_join_transitions.py": 15,
    "packages/api/tests/test_brand_style_phrases.py": 15,
    "Qualify/test_business_states_registered.py": 14,
    "packages/api/tests/test_brand_style_mail.py": 13,
    "Qualify/test_generator_voice_and_copy.py": 13,
    "packages/api/tests/test_scrapecreators_gate_sanctity.py": 13,
    "packages/api/tests/test_clip_avatar.py": 13,
    "packages/creative/tests/test_seasonal_sticker_c.py": 13,
    "Qualify/test_assistant_panel.py": 11,
    "Qualify/test_timeline_secs_js.py": 11,
    "packages/api/tests/test_creative_media_byteplus.py": 10,
    "packages/api/tests/test_business_info.py": 10,
    "packages/api/tests/test_style_denials.py": 10,
    "packages/api/tests/test_image_pipeline_module.py": 9,
    "packages/api/tests/test_style_line_breaks.py": 8,
    "packages/api/tests/test_reel_keep.py": 8,
    "packages/creative/tests/test_video_sound.py": 7,
    "packages/api/tests/test_style_layer.py": 7,
    "packages/api/tests/test_plans.py": 7,
    "Qualify/test_whatsapp_page.py": 7,
    "Qualify/test_nav_one_name.py": 7,
    "packages/api/tests/test_creative_queue_pipeline.py": 6,
    "packages/creative/tests/test_video_shots.py": 6,
    "packages/api/tests/test_style_beside_a_typed_warning.py": 6,
    "Qualify/test_no_dead_ends.py": 6,
    "packages/api/tests/test_claude_attribution.py": 5,
    "packages/api/tests/test_image_style_run.py": 5,
    "packages/api/tests/test_live_promotion_wizard.py": 5,
    "packages/api/tests/test_creative_part_final.py": 5,
    "Qualify/test_draft_detail_parts.py": 5,
    "packages/creative/tests/test_seasonal_recipes.py": 5,
    "packages/creative/tests/test_video_text_overlay.py": 5,
    "packages/api/tests/test_reel_analysis_door_sanctity.py": 5,
    "packages/creative/tests/test_video_fit.py": 5,
    "packages/creative/tests/test_video_layer_overlay.py": 4,
    "packages/api/tests/test_brand_reference_matrix.py": 4,
    "Qualify/test_gallery.py": 4,
    "packages/api/tests/test_code_graph_sync.py": 4,
    "Qualify/test_page_metadata.py": 4,
    "Qualify/test_oportunidades_name.py": 4,
    "packages/api/tests/test_reel_reference.py": 4,
}
#: The same for the `db` shards. A file not listed here: `DB_DEFAULT_SECONDS` if it is all
#: `db` tests by its name, next to nothing otherwise.
DB_DEFAULT_SECONDS = 0.5
DB_SECONDS = {
    "packages/api/tests/test_clip_approved_edit_db.py": 40,
    "packages/api/tests/test_brand_style_gate_db.py": 24,
    "packages/api/tests/test_brand_style_rounds_db.py": 24,
    "Qualify/test_brand_style_choice_db.py": 23,
    "packages/api/tests/test_local_media_move_db.py": 22,
    "packages/api/tests/test_style_text_edit_db.py": 17,
    "packages/api/tests/test_creative_part_final_db.py": 17,
    "Qualify/test_reels_filters_tenant_db.py": 17,
    "packages/api/tests/test_creative_part_join_db.py": 15,
    "packages/api/tests/test_planner_db.py": 9,
    "packages/api/tests/test_whatsapp_flow_endpoint_db.py": 7,
    "packages/api/tests/test_whatsapp_flow_live_db.py": 7,
    "packages/api/tests/test_creative_final_video_db.py": 6,
    "packages/api/tests/test_ad_results_db.py": 5,
    "packages/api/tests/test_whatsapp_menu_atomic_db.py": 5,
    "packages/api/tests/test_whatsapp_flow_alerts_db.py": 5,
    "packages/api/tests/test_whatsapp_order_form_db.py": 4,
    "packages/api/tests/test_business_media_db.py": 4,
    "packages/api/tests/test_creative_retention_db.py": 4,
    "packages/api/tests/test_creative_part_progress_db.py": 3,
    "packages/api/tests/test_clip_ai_part_actions_db.py": 3,
    "packages/api/tests/test_text_edit_db.py": 3,
    "packages/api/tests/test_clip_ai_part_remove_follower_db.py": 3,
}


def seconds(path: str) -> float:
    # `*_db.py` is the house name for files that are all `db` tests: nothing to run offline.
    return SECONDS.get(path, 0.02 if path.endswith("_db.py") else DEFAULT_SECONDS)


def db_seconds(path: str) -> float:
    return DB_SECONDS.get(path, DB_DEFAULT_SECONDS if path.endswith("_db.py") else 0.02)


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
_ran = 0


# The `db` tests of the whole suite, for the run that names QUALIFY_CI_DB_COUNT_FILE (`lint`'s
# unsharded `--collect-only`): `tryfirst`, before `-m` takes them out of the items.
@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items: list) -> None:
    path = os.environ.get("QUALIFY_CI_DB_COUNT_FILE")
    if not path:
        return
    count = sum(
        1
        for item in items
        if item.get_closest_marker("db")
        and not item.get_closest_marker("integration")
        and not item.get_closest_marker("slow")
    )
    Path(path).write_text(f"{count}\n", encoding="utf-8")


def pytest_runtest_logfinish() -> None:
    global _ran
    _ran += 1


def pytest_sessionfinish(session) -> None:  # noqa: ANN001 — pytest.Session; stdlib only here
    count = session.testscollected if session.config.option.collectonly else _ran
    Path(os.environ["QUALIFY_CI_COUNT_FILE"]).write_text(f"{count}\n", encoding="utf-8")


if __name__ == "__main__":
    args = sys.argv[1:]
    weight = db_seconds if args[0] == "--db" else seconds
    index, total = (int(part) for part in args[-1].split("/"))
    if not 1 <= index <= total:
        sys.exit(f"ci_shards: shard {index}/{total} does not exist")
    print("\n".join(deal(test_files(), total, weight)[index - 1]))
