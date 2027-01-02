"""The twice-daily browser run: its card (`.github/scripts/e2e_notify.py`), the split of
`tests/e2e` among its parts and its workflow. No GitHub or Lark traffic."""

from __future__ import annotations

import importlib
import io
import json
import re
import zipfile
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / ".github" / "scripts"
TEXT = (ROOT / ".github/workflows/e2e-daily.yml").read_text(encoding="utf-8")
WORKFLOW = yaml.safe_load(TEXT)
FULL = WORKFLOW["jobs"]["e2e-full"]
NOTIFY = WORKFLOW["jobs"]["e2e-notify"]
PARTS = FULL["strategy"]["matrix"]["shard"]
A, B, C = (f"tests.e2e.test_a::{n}" for n in "abc")


@pytest.fixture
def notify(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(SCRIPTS))
    return importlib.import_module("e2e_notify")


def xml(*cases: tuple[str, str]) -> str:
    body = "".join(
        f'<testcase classname="tests.e2e.test_a" name="{name}">{inside}</testcase>'
        for name, inside in cases
    )
    return f"<testsuites><testsuite>{body}</testsuite></testsuites>"


def write_part(folder: Path, part: str, text: str, code: str = "0") -> None:
    (folder / part).mkdir(parents=True)
    (folder / part / "junit.xml").write_text(text, encoding="utf-8")
    (folder / part / "exit-code").write_text(f"{code}\n", encoding="utf-8")


def texts(card: dict[str, Any]) -> str:
    return json.dumps(card, ensure_ascii=False)


# -- parse ---------------------------------------------------------------------------------
def test_a_retry_that_passed_is_a_pass_and_any_error_is_a_failure(notify: Any) -> None:
    # pytest-rerunfailures leaves one bare testcase per attempt that it repeats.
    found = notify.parse_junit(
        xml(
            ("flaky", ""),
            ("flaky", ""),
            ("bad", ""),
            ("bad", "<failure/>"),
            ("setup", "<error/>"),
            ("teardown", ""),
            ("teardown", "<error/>"),
            ("skip", "<skipped/>"),
        )
    )
    assert {key.split("::")[1]: value for key, value in found.items()} == {
        "flaky": "passed",
        "bad": "failed",
        "setup": "failed",
        "teardown": "failed",
        "skip": "skipped",
    }


@pytest.mark.parametrize(
    "text", ["", "<testsuites><testsuite>", "<testsuites/>", "<!DOCTYPE x><a/>"]
)
def test_an_xml_that_cannot_be_trusted_is_none(notify: Any, text: str) -> None:
    assert notify.parse_junit(text) is None


def test_the_parts_that_did_not_finish(notify: Any, tmp_path: Path) -> None:
    write_part(tmp_path, "1", xml(("a", "")))
    write_part(tmp_path, "2", xml(("b", "<failure/>"), ("d", "")), code="1")
    write_part(tmp_path, "3", "<testsuites><testsu", code="0")
    write_part(tmp_path, "4", xml(("c", "")), code="2")
    tests, unfinished, mass = notify.read_parts(tmp_path, ["1", "2", "3", "4", "editar-video"])
    assert mass == {}
    assert unfinished == ["3", "4", "editar-video"]
    d = "tests.e2e.test_a::d"
    assert tests == {A: "passed", B: "failed", C: "passed", d: "passed"}


# -- compare -------------------------------------------------------------------------------
def whole(tests: dict[str, str]) -> dict[str, Any]:
    return {"tests": tests, "complete": True}


def part_of(tests: dict[str, str]) -> dict[str, Any]:
    return {"tests": tests, "complete": False}


def test_new_still_and_fixed(notify: Any) -> None:
    current = {A: "failed", B: "failed", C: "passed", "x::s": "skipped", "x::n": "failed"}
    sets = notify.compare(current, whole({A: "passed", B: "failed", C: "failed"}), True)
    assert (sets["new"], sets["still"], sets["fixed"]) == ([A, "x::n"], [B], [C])
    assert (sets["passed"], sets["skipped"]) == (1, 1)


def test_the_first_run_has_no_new_failures(notify: Any) -> None:
    sets = notify.compare({A: "failed"}, None, True)
    assert (sets["new"], sets["still"]) == ([], [A])


def test_an_unseen_failure_is_base_until_the_baseline_is_complete(notify: Any) -> None:
    first = notify.results_to_save({A: "passed"}, None, ["2"])
    assert first == part_of({A: "passed"})
    current = {A: "failed", B: "failed"}
    sets = notify.compare(current, first, True)
    assert (sets["new"], sets["still"]) == ([A], [B])
    assert notify.results_to_save(current, first, ["2"]) == part_of(current)
    saved = notify.results_to_save(current, first, [])
    assert saved == whole(current)
    assert notify.compare({C: "failed"}, saved, True)["new"] == [C]
    assert notify.results_to_save({B: "failed"}, saved, ["2"]) == whole(current)


def test_nothing_finished_saves_nothing(notify: Any) -> None:
    assert notify.results_to_save({}, None, ["1"]) is None
    assert notify.results_to_save({}, whole({A: "passed"}), ["1"]) is None
    built = card(notify, {}, None, unfinished=["1"])
    assert "base" not in texts(built)


def test_a_part_that_failed_almost_whole_does_not_become_the_baseline(
    notify: Any, tmp_path: Path
) -> None:
    previous = whole({A: "passed", B: "passed", C: "failed"})
    dead = xml(("a", "<error/>"), ("b", "<error/>"), ("c", "<error/>"))
    write_part(tmp_path / "dead", "1", dead, code="1")
    current, unfinished, mass = notify.read_parts(tmp_path / "dead", ["1"])
    assert (current, unfinished, mass) == ({}, [], {"1": (3, 3)})
    assert notify.results_to_save(current, previous, list(mass)) is None
    assert notify.compare(current, previous, False)["stopped"] == []
    # The next run still compares with `previous`: the regression is not hidden.
    assert notify.compare({A: "failed", B: "passed"}, previous, True)["new"] == [A]


def test_half_failed_still_counts(notify: Any, tmp_path: Path) -> None:
    half = xml(("a", "<failure/>"), ("b", ""), ("c", "<skipped/>"))
    write_part(tmp_path, "1", half, code="1")
    tests, unfinished, mass = notify.read_parts(tmp_path, ["1"])
    assert len(tests) == 3 and unfinished == [] and mass == {}


def test_a_part_that_was_cut_and_failed_is_unfinished(notify: Any, tmp_path: Path) -> None:
    write_part(tmp_path, "1", xml(("a", "<error/>")), code="2")
    assert notify.read_parts(tmp_path, ["1"]) == ({}, ["1"], {})


@pytest.mark.parametrize(
    ("current", "unfinished", "mass", "title", "notes"),
    [
        ({}, [], {"5": (40, 52)}, "falló más de la mitad de una parte", ["parte 5 (40 de 52)"]),
        (
            {},
            ["3"],
            {"5": (40, 52), "editar-video": (30, 33)},
            "falló más de la mitad de 2 partes",
            ["No terminaron: parte 3.", "parte 5 (40 de 52), editar video (30 de 33)."],
        ),
        (
            {A: "failed"},
            [],
            {"5": (40, 52)},
            "1 fallo nuevo y corrida incompleta",
            ["Falló más de la mitad: parte 5 (40 de 52)."],
        ),
    ],
)
def test_a_part_that_failed_by_half_is_told_apart(
    notify: Any,
    current: dict[str, str],
    unfinished: list[str],
    mass: dict[str, tuple[int, int]],
    title: str,
    notes: list[str],
) -> None:
    built = card(notify, current, {A: "passed"}, unfinished=unfinished, mass=mass)
    assert built["header"]["title"]["content"] == f"Pruebas de navegador: {title}"
    assert built["header"]["template"] == "red"
    body = texts(built)
    assert all(note in body for note in notes)
    assert ("No terminaron" in body) == bool(unfinished)


def test_a_missing_part_keeps_the_previous_outcomes(notify: Any) -> None:
    previous = whole({A: "failed", B: "passed"})
    saved = notify.results_to_save({B: "failed"}, previous, ["1"])
    assert saved == whole({A: "failed", B: "failed"})
    assert notify.results_to_save({B: "failed"}, previous, []) == whole({B: "failed"})
    assert notify.compare({B: "passed"}, previous, False)["fixed"] == []


def test_tests_that_stopped_running_are_counted_once(notify: Any) -> None:
    previous = whole({A: "passed", B: "passed", C: "failed"})
    skipped_file = {A: "skipped", B: "skipped", C: "skipped"}
    assert notify.compare(skipped_file, previous, True)["stopped"] == [A, B]
    assert notify.compare(skipped_file, whole(skipped_file), True)["stopped"] == []
    assert notify.compare({A: "passed"}, previous, True)["stopped"] == [B]
    assert notify.compare({A: "passed"}, previous, False)["stopped"] == []
    built = card(notify, skipped_file, previous["tests"])
    assert "**Dejaron de correr**\\n2" in texts(built)
    assert built["header"]["template"] == "green"
    assert "Dejaron de correr" not in texts(card(notify, {A: "passed"}, {A: "passed"}))


def zipped(content: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("results.json", content)
    return buffer.getvalue()


def test_the_previous_run_is_the_latest_one_that_saved_results(
    notify: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def github(path: str) -> Any:
        if "/workflows/" in path:
            assert "branch=main" in path
            return {"workflow_runs": [{"id": 9}, {"id": 8}, {"id": 7}]}
        assert "/runs/9/" not in path, "the current run is not its own previous one"
        saved = "/runs/7/" in path
        return {"artifacts": [{"archive_download_url": "u"}] if saved else []}

    monkeypatch.setattr(notify, "_github", github)
    old = json.dumps({"tests": {A: "passed"}})
    monkeypatch.setattr(notify, "_download", lambda url: zipped(old))
    assert notify.previous_results("o/r", "9") == part_of({A: "passed"})
    new = json.dumps(whole({A: "passed"}))
    monkeypatch.setattr(notify, "_download", lambda url: zipped(new))
    assert notify.previous_results("o/r", "9") == whole({A: "passed"})
    monkeypatch.setattr(notify, "_download", lambda url: zipped("not json"))
    assert notify.previous_results("o/r", "9") is None
    monkeypatch.setattr(notify, "_github", lambda path: None)
    with pytest.raises(notify.PreviousUnavailable):
        notify.previous_results("o/r", "9")


# -- the card ------------------------------------------------------------------------------
def card(
    notify: Any, current: dict[str, str], previous: dict[str, str] | None, **extra: Any
) -> Any:
    ctx = {
        "sets": notify.compare(
            current,
            None if previous is None else whole(previous),
            not (extra.get("unfinished") or extra.get("mass")),
        ),
        "comparable": True,
        "first": previous is None,
        "unfinished": [],
        "mass": {},
        "duration": 3000.0,
        "sha": "a" * 40,
        "run_id": "5",
        "repo_url": "https://github.com/o/r",
        "run_url": "https://github.com/o/r/actions/runs/5",
    }
    return notify.build_card({**ctx, **extra})


@pytest.mark.parametrize(
    ("current", "unfinished", "title", "colour"),
    [
        ({A: "failed"}, [], "1 fallo nuevo", "red"),
        ({A: "passed"}, [], "sin fallos nuevos", "green"),
        ({A: "passed"}, ["3"], "corrida incompleta", "orange"),
        ({A: "failed"}, ["3"], "1 fallo nuevo y corrida incompleta", "red"),
    ],
)
def test_the_title_and_colour(
    notify: Any, current: dict[str, str], unfinished: list[str], title: str, colour: str
) -> None:
    header = card(notify, current, {A: "passed"}, unfinished=unfinished)["header"]
    assert header["title"]["content"] == f"Pruebas de navegador: {title}"
    assert header["template"] == colour


def test_the_first_run_says_so(notify: Any) -> None:
    body = texts(card(notify, {A: "failed"}, None))
    assert "Primera corrida" in body and "Fallos nuevos" not in body
    assert "Deploy" in body


def test_long_lists_and_names_are_cut(notify: Any) -> None:
    now = {f"tests.e2e.test_a::test_{i:02d}[{'x' * 300}]": "failed" for i in range(13)}
    now |= {f"tests.e2e.test_b.TestC::test_{i}": "passed" for i in range(7)}
    before = {key: "failed" if "test_b" in key else "passed" for key in now}
    built = card(notify, now, before)
    new, fixed = [
        e["text"] for e in built["elements"] if e.get("text", {}).get("content", "").count("•")
    ]
    assert new["tag"] == fixed["tag"] == "plain_text"
    assert new["content"].count("•") == 10 and new["content"].endswith("y 3 más")
    assert fixed["content"].count("•") == 5 and "test_b.py · test_0" in fixed["content"]
    assert max(map(len, new["content"].splitlines())) <= notify.MAX_NAME + 2


def test_main_in_dry_run_saves_the_results_and_goes_red_on_a_new_failure(
    notify: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    write_part(tmp_path / "junit", "1", xml(("a", "<failure/>"), ("b", "")), code="1")
    for name, value in {
        "DRY_RUN": "1",
        "E2E_PARTS": "1",
        "E2E_JUNIT_DIR": str(tmp_path / "junit"),
        "E2E_RESULTS_DIR": str(tmp_path / "results"),
        "GITHUB_SHA": "b" * 40,
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(notify, "previous_results", lambda repo, run: whole({A: "passed"}))
    monkeypatch.setattr(notify, "_github", lambda path: None)
    monkeypatch.setattr(notify, "post", lambda *a, **k: pytest.fail("posted in DRY_RUN"))
    assert notify.main() == 1
    assert "1 fallo nuevo" in capsys.readouterr().out
    saved = json.loads((tmp_path / "results" / "results.json").read_text(encoding="utf-8"))
    assert saved == whole({A: "failed", B: "passed"})


def test_a_webhook_that_cannot_be_used_is_a_warning(
    notify: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("DRY_RUN", raising=False)
    monkeypatch.setenv("DEVOPS_WEBHOOK_URL", "not-a-url/secret-token")
    notify._send({})
    out = capsys.readouterr().out
    assert "::warning::" in out and "secret-token" not in out


# -- the split and the workflow ------------------------------------------------------------
def test_every_browser_test_file_lands_in_exactly_one_part(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.syspath_prepend(str(SCRIPTS))
    ci_shards = importlib.import_module("ci_shards")
    shards = int(WORKFLOW["env"]["E2E_SHARDS"])
    assert PARTS == [str(n) for n in range(1, shards + 1)] + ["editar-video"]
    dealt = ci_shards.deal(ci_shards.e2e_test_files(), shards, ci_shards.e2e_weight)
    recipe = (ROOT / "justfile").read_text(encoding="utf-8")
    switched = re.search(r"^e2e-editar-video \*ARGS:\n(.*)$", recipe, re.M)
    assert switched
    extra = re.findall(r"tests/e2e/\S+\.py", switched[1])
    every = sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "tests/e2e").rglob("test_*.py"))
    assert sorted(sum(dealt, []) + extra) == every and all(dealt)


def test_the_notice_expects_every_part() -> None:
    (step,) = [s for s in NOTIFY["steps"] if "E2E_PARTS" in s.get("env", {})]
    assert step["env"]["E2E_PARTS"].split() == PARTS


def test_the_tests_have_no_secret_and_no_pull_request_starts_them() -> None:
    assert "secrets." not in json.dumps(FULL) and "github.token" not in json.dumps(FULL)
    assert "secrets" not in json.dumps(WORKFLOW["env"])
    # YAML reads the key `on` as true.
    assert set(WORKFLOW[True]) == {"schedule", "workflow_dispatch"}
    assert WORKFLOW["permissions"] == {"contents": "read"}
    secret_steps = [s for s in NOTIFY["steps"] if "secrets." in json.dumps(s)]
    assert [s["run"] for s in secret_steps] == ["python3 .github/scripts/e2e_notify.py"]
