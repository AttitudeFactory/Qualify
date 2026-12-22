"""The eval of the brand style rounds without spending (m-25042555): it only quotes unless told,
its cap is hard and counted across runs, a round is paid once, and its cases are usable."""

from __future__ import annotations

import csv
import importlib.util
import json
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from packages.api.tests import test_brand_style_rounds as offline

from qualify_api import claude_tools

RUN = Path(__file__).parents[1] / "evals/estilo_propuestas/run.py"


@pytest.fixture(scope="module")
def run() -> ModuleType:
    spec = importlib.util.spec_from_file_location("estilo_propuestas_run", RUN)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _images(run: ModuleType, root: Path) -> Path:
    for split in ("dev", "test"):
        for case in run.load_cases(split):
            for path in run.case_images(root, case):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(offline.PHOTO)
    return root


def _paid(run: ModuleType, tmp_path: Path, claude: Any, *more: str) -> dict[str, Any]:
    images, out = _images(run, tmp_path / "images"), tmp_path / "out"
    args = ["--images", str(images), "--out", str(out), "--i-have-spend-authorization", *more]
    assert run.main(args, draw=offline.Render(), client=lambda _key: claude) == 0
    split = "test" if "test" in more else "dev"
    return json.loads((out / f"report-{split}.json").read_text("utf-8"))


@pytest.fixture(autouse=True)
def _key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QUALIFY_ANTHROPIC_API_KEY", "test")


def test_without_authorization_it_only_quotes(
    run: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run.main(["--split", "test"]) == 0
    assert "4 rounds (test)" in capsys.readouterr().out


def test_the_split_is_fixed_and_every_case_can_be_judged(run: ModuleType) -> None:
    dev, test = run.load_cases("dev"), run.load_cases("test")
    assert (len(dev), len(test)) == (2, 4)
    assert not {c["business_name"] for c in dev} & {c["business_name"] for c in test}
    assert {c["logo_from_profile"] for c in test} == {True, False}
    assert any(not p["price"] for c in test for p in c["products"])


@pytest.mark.parametrize(
    "args", [["--max-usd", "2.01"], ["--i-have-spend-authorization"], ["--split", "all"]]
)
def test_bad_arguments_stop_before_paying(run: ModuleType, args: list[str]) -> None:
    with pytest.raises(SystemExit):
        run.main(args)


def test_it_never_writes_inside_the_repo_nor_pays_without_the_images(
    run: ModuleType, tmp_path: Path
) -> None:
    flags = ["--i-have-spend-authorization", "--images", str(tmp_path)]
    for out in (RUN.parent / "out", tmp_path):
        with pytest.raises(SystemExit):
            run.main([*flags, "--out", str(out)], draw=offline.Render())


def test_a_run_goes_through_production_and_leaves_what_a_person_reviews(
    run: ModuleType, tmp_path: Path
) -> None:
    claude = offline.Claude()
    summary = _paid(run, tmp_path, claude)
    assert summary["complete"] and summary["valid"] == "8/8" and summary["rounds"] == 2
    assert summary["least_distinct"] == 0  # the stub proposes the same style four times
    assert Decimal(summary["spent_with_this_out_usd"]) == Decimal("0.456")
    lines = list(csv.DictReader((tmp_path / "out/revision-dev.csv").open(encoding="utf-8")))
    assert len(lines) == 8 and lines[0]["invento"] == ""
    for image in lines[0]["imagenes"].split():
        assert (tmp_path / "out" / image).exists()
    _paid(run, tmp_path, claude)
    assert len(claude.calls) == 2  # already paid with this prompt version


def test_the_cap_counts_every_run_with_the_same_folder(run: ModuleType, tmp_path: Path) -> None:
    claude = offline.Claude()
    _paid(run, tmp_path, claude, "--max-usd", "1.10")
    summary = _paid(run, tmp_path, claude, "--split", "test", "--max-usd", "1.10")
    assert len(claude.calls) == 3 and not summary["complete"]
    assert Decimal(summary["spent_with_this_out_usd"]) <= Decimal("1.10")


def test_an_error_is_a_row_and_the_run_goes_on(run: ModuleType, tmp_path: Path) -> None:
    claude = offline.Claude()
    claude.answer = offline.ApiError(None)
    summary = _paid(run, tmp_path, claude)
    assert not summary["complete"] and summary["rounds"] == 2 and len(claude.calls) == 2
    assert Decimal(summary["spent_with_this_out_usd"]) > Decimal("0.4")  # counted as billed


def test_the_sink_of_the_ledger_is_put_back(run: ModuleType, tmp_path: Path) -> None:
    _paid(run, tmp_path, offline.Claude())
    assert claude_tools._consumption_sink is None
