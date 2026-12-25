"""The cleanup of old CodeQL databases (`.github/scripts/prune_codeql_cache.py`)."""

from __future__ import annotations

import importlib
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
MAIN = "refs/heads/main"


@pytest.fixture
def prune(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(ROOT / ".github" / "scripts"))
    return importlib.import_module("prune_codeql_cache")


def entry(number: int, language: str = "python", ref: str = MAIN, key: str = "") -> dict[str, Any]:
    name = f"codeql-overlay-base-database-2-d953d79b74456ce0-{language}-2.27.7-{number:040x}-9-1"
    return {
        "id": number,
        "ref": ref,
        "key": key or name,
        "size_in_bytes": 100,
        "created_at": f"2026-12-23T{number:02d}:00:00Z",
    }


class FakeGh:
    """Answers the listing with `pages` and each DELETE with what `errors` says for its id."""

    def __init__(self, *pages: list[dict[str, Any]], errors: dict[int, str] | None = None) -> None:
        self.pages, self.errors = pages, errors or {}
        self.listed: tuple[str, ...] = ()
        self.deleted: list[str] = []

    def __call__(self, *args: str) -> subprocess.CompletedProcess[str]:
        if "DELETE" not in args:
            self.listed = args
            body = json.dumps([{"actions_caches": page} for page in self.pages])
            return subprocess.CompletedProcess(args, 0, body, "")
        self.deleted.append(args[-1])
        error = self.errors.get(int(args[-1].rsplit("/", 1)[1]), "")
        return subprocess.CompletedProcess(args, 1 if error else 0, "", error)


def ids(entries: list[dict[str, Any]]) -> list[int]:
    return sorted(item["id"] for item in entries)


def test_the_two_newest_of_each_language_stay(prune: Any) -> None:
    python = [entry(n) for n in (3, 1, 5)]
    javascript = [entry(n, "javascript") for n in (6, 7, 8, 9)]
    assert ids(prune.stale(python + javascript)) == [1, 6, 7]
    assert prune.stale(python[:2]) == []


def test_other_keys_and_other_refs_are_never_touched(prune: Any) -> None:
    others = [
        entry(1, key="buildkit-blob-1-sha256:abc"),
        entry(2, key="x-codeql-overlay-base-database-2-d9-python-2.27.7-a"),
        entry(3, key="codeql-overlay-base-database-new-format"),
        entry(4, ref="refs/pull/7/merge"),
    ]
    assert ids(prune.stale([entry(n) for n in (10, 11, 12)] + others, keep=0)) == [10, 11, 12]


def test_a_dry_run_is_the_default_and_deletes_nothing(prune: Any, capsys: Any) -> None:
    fake = FakeGh([entry(n) for n in (1, 2, 3)])
    assert prune.main([], fake) == 0
    assert fake.deleted == []
    out = capsys.readouterr().out
    assert "would delete 1 " in out and "would free 100 bytes" in out


def test_it_reads_every_page_and_deletes_by_id(prune: Any, capsys: Any) -> None:
    fake = FakeGh([entry(4), entry(3)], [entry(2), entry(1)])
    assert prune.main(["--repo", "o/r", "--delete"], fake) == 0
    assert "--paginate" in fake.listed
    assert sorted(fake.deleted) == ["repos/o/r/actions/caches/1", "repos/o/r/actions/caches/2"]
    assert "freed 200 bytes" in capsys.readouterr().out


def test_an_entry_already_gone_is_fine_and_a_real_error_is_not(prune: Any, capsys: Any) -> None:
    pages = [entry(n) for n in (1, 2, 3, 4)]
    assert prune.main(["--delete"], FakeGh(pages, errors={1: "gh: Not Found (HTTP 404)"})) == 0
    assert "already gone 1 " in capsys.readouterr().out
    fake = FakeGh(pages, errors={2: "gh: Forbidden (HTTP 403)"})
    assert prune.main(["--delete"], fake) == 1
    assert len(fake.deleted) == 2  # the error does not stop the other one
    assert "freed 100 bytes" in capsys.readouterr().out


def test_the_job_can_only_write_to_the_cache() -> None:
    text = (ROOT / ".github/workflows/cache-prune.yml").read_text(encoding="utf-8")
    workflow = yaml.safe_load(text)
    (job,) = workflow["jobs"].values()
    assert workflow["permissions"] == {}
    assert job["permissions"] == {"actions": "write", "contents": "read"}
    assert "secrets." not in text and "environment" not in job


def test_only_a_push_to_main_or_an_explicit_choice_deletes() -> None:
    text = (ROOT / ".github/workflows/cache-prune.yml").read_text(encoding="utf-8")
    workflow = yaml.safe_load(text)
    triggers = workflow[True]  # YAML 1.1 reads the key `on` as a boolean
    assert triggers["push"] == {"branches": ["main"]} and len(triggers) == 2
    assert triggers["workflow_dispatch"]["inputs"]["dry_run"]["default"] is True
    (job,) = workflow["jobs"].values()
    mode = job["steps"][-1]["env"]["MODE"]
    expected = "github.event_name == 'push' || !inputs.dry_run"
    assert mode == "${{ (" + expected + ") && '--delete' || '' }}"
