"""The gate of `just merge`: which checks stop a merge. Its own script, run against a fake `gh`."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
PARTS = [f"brand-still-layout ({n} {n + 1})" for n in range(1, 21, 2)]
GREEN = {name: "SUCCESS" for name in ("test", "lint", "docker-render", *PARTS)}


def _script() -> str:
    """The body of the recipe, without the migration guard, which has no part in this."""
    text = (ROOT / "justfile").read_text(encoding="utf-8")
    body = re.search(r"^merge pr \*flags:\n((?:    .*\n|\n)+)", text, re.M)
    assert body
    lines = [line[4:] for line in body[1].splitlines()]
    kept = [line for line in lines if "migration-guard {{pr}}" not in line]
    assert len(kept) == len(lines) - 1
    return "\n".join(kept).replace("{{flags}}", "--check-only").replace("{{pr}}", "7")


def _gate(tmp_path: Path, checks: dict[str, str]) -> subprocess.CompletedProcess[str]:
    rollup = "\n".join(f"{name}={state}" for name, state in checks.items())
    (tmp_path / "rollup").write_text(rollup + "\n", encoding="utf-8")
    gh = tmp_path / "gh"
    gh.write_text(
        "#!/bin/sh\n"
        'case "$2" in\n'
        '*/pulls/7) echo "open false abc" ;;\n'
        f'*/check-runs*) cat "{tmp_path}/rollup" ;;\n'
        "*/status) ;;\n"
        "*) exit 9 ;;\n"
        "esac\n"
    )
    gh.chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"}
    return subprocess.run(
        ["bash", "-c", _script()], env=env, capture_output=True, text=True, timeout=30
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
    assert f"layout_parts={len(parts)}\n" in _script()


def test_the_matrix_draws_each_of_the_twenty_parts_once() -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/render.yml").read_text(encoding="utf-8"))
    job = workflow["jobs"]["brand-still-layout"]
    drawn = [int(n) for group in job["strategy"]["matrix"]["parts"] for n in group.split()]
    assert sorted(drawn) == list(range(1, 21))
    assert any('"$part/20"' in step.get("run", "") for step in job["steps"])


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
