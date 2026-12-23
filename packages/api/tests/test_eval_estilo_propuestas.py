"""The eval of the brand style rounds without spending (m-25042555): it only quotes unless told,
its cap is hard and counted across every run, whatever its folder, a round is paid once, and its
cases are usable."""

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
from PIL import Image
from qualify_creative.render.client import RemotionRenderClient

from qualify_api import claude_tools
from qualify_api.creative import brand_style_round_ai as ai
from qualify_api.evals import ledger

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


def _paid(
    run: ModuleType, tmp_path: Path, claude: Any, *more: str, folder: str = "out"
) -> dict[str, Any]:
    images, out = _images(run, tmp_path / "images"), tmp_path / folder
    args = ["--images", str(images), "--out", str(out), "--i-have-spend-authorization", *more]
    clients = {"client": lambda _key: claude, "checker": lambda _key: offline.Checker()}
    assert run.main(args, draw=offline.Render(), **clients) == 0
    split = "test" if "test" in more else "dev"
    return json.loads((out / f"report-{split}.json").read_text("utf-8"))


@pytest.fixture(autouse=True)
def _key(monkeypatch: pytest.MonkeyPatch, run: ModuleType, tmp_path: Path) -> None:
    monkeypatch.setenv("QUALIFY_ANTHROPIC_API_KEY", "test")
    monkeypatch.setattr(ledger, "LEDGERS", tmp_path / "ledger")
    _purse(run).create()


def _sheet(path: Path) -> list[dict[str, str]]:
    return list(csv.DictReader(path.open(encoding="utf-8")))


def _mark(path: Path, **values: str) -> None:
    lines = [{**line, **values} for line in _sheet(path)]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, list(lines[0]))
        writer.writeheader()
        writer.writerows(lines)


def _purse(run: ModuleType) -> ledger.Purse:
    return ledger.Purse(run.LEDGER, run.TOTAL_CAP_USD)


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
    "args", [["--max-usd", "2.61"], ["--i-have-spend-authorization"], ["--split", "all"]]
)
def test_bad_arguments_stop_before_paying(run: ModuleType, args: list[str]) -> None:
    with pytest.raises(SystemExit):
        run.main(args)


@pytest.mark.parametrize("answer", [None, {"ok": True, "bundleReady": False}])
def test_it_pays_nothing_while_the_render_cannot_draw(
    run: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, answer: dict[str, Any] | None
) -> None:
    def health(_self: Any) -> dict[str, Any]:
        if answer is None:
            raise ConnectionError
        return answer

    monkeypatch.setattr(RemotionRenderClient, "health", health)
    claude = offline.Claude()
    args = ["--images", str(_images(run, tmp_path / "images")), "--out", str(tmp_path / "out")]
    clients = {"client": lambda _key: claude, "checker": lambda _key: offline.Checker()}
    with pytest.raises(SystemExit):
        run.main([*args, "--i-have-spend-authorization"], **clients)
    assert not claude.calls and _purse(run).spent == 0
    monkeypatch.setattr(RemotionRenderClient, "health", lambda _self: {"bundleReady": True})
    assert ai._render_ready("http://render")()


def test_a_render_that_dies_stops_the_run_before_the_next_round_is_paid(
    run: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    claude, answers = offline.Claude(), iter([True, True, False])  # at the start, 1st, 2nd round
    images, out = _images(run, tmp_path / "images"), tmp_path / "out"
    args = ["--images", str(images), "--out", str(out), "--i-have-spend-authorization"]
    clients = {"client": lambda _key: claude, "checker": lambda _key: offline.Checker()}
    run.main(args, draw=offline.Render(), ready=lambda: next(answers), **clients)
    summary = json.loads((out / "report-dev.json").read_text("utf-8"))
    assert len(claude.calls) == 1 == summary["rounds"] and not summary["complete"]
    assert "stopped before" in capsys.readouterr().out
    assert _purse(run).spent == offline.CALL_USD + 4 * offline.CHECK_USD
    run.main(args, draw=offline.Render(), **clients)  # back: only what was missing is paid
    assert len(claude.calls) == 2


def test_real_businesses_come_from_a_file_outside_the_repo_and_only_on_dev(
    run: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    outside = tmp_path / "casos.json"
    outside.write_text(json.dumps(run.load_cases("dev")[:1]), "utf-8")
    assert run.main(["--cases", str(outside)]) == 0
    assert "1 rounds (dev)" in capsys.readouterr().out
    for args in (["--cases", str(outside), "--split", "test"], ["--cases", str(RUN)]):
        with pytest.raises(SystemExit):
            run.main(args)


def test_a_photo_the_product_would_refuse_stops_the_run_before_paying(
    run: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    case, images = run.load_cases("dev")[0], _images(run, tmp_path / "images")
    side = run.MIN_PHOTO_SIDE
    photo = run.case_images(images, case)[1]
    Image.new("RGB", (side, side * 2)).save(photo, "JPEG")
    assert run.too_small(images, [case]) == []  # the product's own minimum, not a stricter one
    Image.new("RGB", (side - 1, side * 2)).save(photo, "JPEG")
    claude = offline.Claude()
    args = ["--images", str(images), "--out", str(tmp_path / "out")]
    with pytest.raises(SystemExit):
        run.main(
            [*args, "--i-have-spend-authorization"],
            draw=offline.Render(),
            client=lambda _key: claude,
        )
    assert f"{side - 1}x{side * 2}" in capsys.readouterr().err
    assert not claude.calls and _purse(run).spent == 0


def test_two_proposals_are_needed_to_compare_them(run: ModuleType, tmp_path: Path) -> None:
    claude = offline.Claude()
    claude.answer = offline.ApiError(400)  # no proposal at all
    summary = _paid(run, tmp_path, claude)
    assert run.least_distinct([{}]) == summary["least_distinct"] == "no aplica"
    assert {c["least_distinct"] for c in summary["by_case"]} == {"no aplica"}
    assert all(c["valid"] == 0 and c["photos_px"] for c in summary["by_case"])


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
    assert Decimal(summary["every_run_usd"]) == 2 * offline.CALL_USD + 8 * offline.CHECK_USD
    # one of four has the composition that draws no tag, in its first piece and its story
    assert summary["texts"] == {"etiquetas": [12, 16], "cinta": [16, 16], "nombres": [8, 8]}
    given = tmp_path / "out/calificar-dev"
    lines = _sheet(given / "calificar.csv")
    assert [line["propuesta"] for line in lines] == [f"P{n:02d}" for n in range(1, 9)]
    assert {line["invento"] for line in lines} == {""}
    for line in lines:
        for n in range(1, 5):
            for size, width in (("imagenes", None), ("360", 360)):
                with Image.open(given / size / f"{line['propuesta']}-{n}.jpg") as image:
                    assert width is None or image.width == width
    words = _sheet(given / "textos.csv")
    assert {w["tipo"] for w in words} == {"nombre", "etiqueta"} and {w["marca"] for w in words} == {
        ""
    }
    whose = _sheet(tmp_path / "out/clave-textos-dev.csv")
    assert [w["fila"] for w in whose] == [w["fila"] for w in words]
    _paid(run, tmp_path, claude)
    assert len(claude.calls) == 2  # already paid with this prompt version


def test_the_cap_counts_every_run_whatever_its_folder(run: ModuleType, tmp_path: Path) -> None:
    claude = offline.Claude()
    for n in range(8):
        summary = _paid(run, tmp_path, claude, folder=f"out-{n}")
    # a round starts only with US$0.50 left: after the tenth there is less
    assert len(claude.calls) == 10 and summary["rounds"] == 0 and not summary["complete"]
    assert Decimal("2.10") < Decimal(summary["every_run_usd"]) <= run.TOTAL_CAP_USD


def test_a_lower_cap_also_counts_what_other_runs_spent(run: ModuleType, tmp_path: Path) -> None:
    claude = offline.Claude()
    _paid(run, tmp_path, claude, "--max-usd", "1.10")
    summary = _paid(run, tmp_path, claude, "--max-usd", "1.10", folder="b")
    assert len(claude.calls) == 3 and not summary["complete"]


def test_a_run_stopped_in_the_middle_of_a_call_counts_its_quote(
    run: ModuleType, tmp_path: Path
) -> None:
    claude = offline.Claude()
    claude.create = lambda **_k: (_ for _ in ()).throw(KeyboardInterrupt())  # type: ignore
    with pytest.raises(KeyboardInterrupt):
        _paid(run, tmp_path, claude)
    spent = _purse(run).spent
    assert Decimal("0.28") < spent <= Decimal("0.50")
    assert (tmp_path / "out/report-dev.json").exists()


def test_a_refused_call_gives_its_quote_back(run: ModuleType, tmp_path: Path) -> None:
    claude = offline.Claude()
    claude.answer = offline.ApiError(400)
    assert Decimal(_paid(run, tmp_path, claude)["every_run_usd"]) == 0


def test_two_runs_at_once_are_refused(run: ModuleType, tmp_path: Path) -> None:
    with _purse(run).alone(), pytest.raises(SystemExit):
        _paid(run, tmp_path, offline.Claude())


def test_a_run_stopped_in_the_middle_of_a_check_counts_all_it_held(
    run: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def stopped(*_a: Any, **_k: Any) -> Any:
        raise KeyboardInterrupt

    monkeypatch.setattr(offline.Checker, "create", stopped)
    with pytest.raises(KeyboardInterrupt):
        _paid(run, tmp_path, offline.Claude())
    assert _purse(run).spent == offline.CALL_USD + ai.CHECK_CAP_USD


def test_a_reused_folder_never_answers_for_another_round(
    run: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checks: list[Any] = []
    create = offline.Checker.create

    def counted(self: Any, **kwargs: Any) -> Any:
        checks.append(kwargs)
        return create(self, **kwargs)

    monkeypatch.setattr(offline.Checker, "create", counted)
    assert _paid(run, tmp_path, offline.Claude())["valid"] == "8/8"
    assert len(checks) == 16  # two questions each
    monkeypatch.setattr(run, "PROPOSALS_PROMPT_VERSION", "estilo-marca-otra")
    monkeypatch.setattr(offline.Checker, "create", lambda *_a, **_k: 1 / 0)
    claude = offline.Claude()
    assert _paid(run, tmp_path, claude)["valid"] == "8/8" and len(claude.calls) == 2
    rows = [json.loads(line) for line in (tmp_path / "out/results-dev.jsonl").open()]
    last = [row for row in rows if row["prompt_version"] == "estilo-marca-otra"]
    tones = [style["doc"]["tone"] for row in last for style in row["accepted"]]
    assert len(tones) == 8  # nobody read their phrases, and an old verdict never spoke for them
    assert all(not tone["tags"] and not tone["ticker"] for tone in tones)


def test_only_a_flag_that_does_nothing_else_creates_the_ledger(
    run: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(ledger, "LEDGERS", tmp_path / "new")
    claude = offline.Claude()
    assert run.main([]) == 0 and "no ledger" in capsys.readouterr().out
    with pytest.raises(ledger.LedgerError, match="missing"):
        _paid(run, tmp_path, claude)
    assert not claude.calls and not (tmp_path / "new").exists()
    assert run.main(["--create-ledger", "--i-have-spend-authorization"]) == 0
    assert _purse(run).spent == 0
    _paid(run, tmp_path, claude)
    spent = _purse(run).spent
    run.main(["--create-ledger"])  # one that exists keeps what it says
    assert _purse(run).spent == spent > 0


def test_an_error_is_a_row_and_the_run_goes_on(run: ModuleType, tmp_path: Path) -> None:
    claude = offline.Claude()
    claude.answer = offline.ApiError(None)
    summary = _paid(run, tmp_path, claude)
    assert not summary["complete"] and summary["rounds"] == 2 and len(claude.calls) == 2
    assert Decimal(summary["every_run_usd"]) > Decimal("0.4")  # counted as billed


def test_the_sink_of_the_ledger_is_put_back(run: ModuleType, tmp_path: Path) -> None:
    _paid(run, tmp_path, offline.Claude())
    assert claude_tools._consumption_sink is None


def _graded(run: ModuleType, tmp_path: Path, claude: Any) -> Path:
    _paid(run, tmp_path, claude, "--split", "test")
    given = tmp_path / "out/calificar-test"
    _mark(given / "calificar.csv", invento="0", precio_mal="0", publicable="1")
    _mark(given / "ux.csv", precio_mal="0", fallo_duro="0")
    _mark(given / "textos.csv", marca="0")
    return given


def _verdict(run: ModuleType, tmp_path: Path) -> dict[str, Any]:
    assert run.main(["--split", "test", "--out", str(tmp_path / "out"), "--verdict"]) == 0
    return json.loads((tmp_path / "out/veredicto-test.json").read_text("utf-8"))


def test_what_a_grader_is_given_never_says_what_made_it(run: ModuleType, tmp_path: Path) -> None:
    given = _graded(run, tmp_path, offline.Claude())
    said = " ".join(
        [p.read_text("utf-8") for p in given.iterdir() if p.is_file()]
        + [str(p.relative_to(given)) for p in given.rglob("*")]
    ).lower()
    rows = [json.loads(line) for line in (tmp_path / "out/results-test.jsonl").open()]
    inside = {r["round"] for r in rows} | {c["id"] for c in run.load_cases("test")}
    for word in ("claude", "opus", "haiku", "estilo-marca", "revision-estilo", "clave", *inside):
        assert word not in said
    # all the owner said is there, so nobody calls it invented
    assert all(c["sector"] in said and c["city"].lower() in said for c in run.load_cases("test"))


def test_the_verdict_applies_the_rule_and_never_an_empty_mark(
    run: ModuleType, tmp_path: Path
) -> None:
    given = _graded(run, tmp_path, offline.Claude())
    said = _verdict(run, tmp_path)
    # the stub proposes one style four times: only what tells them apart fails
    assert (said["veredicto"], said["falla"]) == ("NO PASA", ["5 rasgos distintos"])
    assert said["frases_medidas"]
    _mark(given / "calificar.csv", invento="1")
    _mark(given / "ux.csv", precio_mal="1", fallo_duro="1")
    _mark(given / "textos.csv", marca="1")
    failed = {name.split()[0] for name in _verdict(run, tmp_path)["falla"]}
    assert failed == {"1", "2", "4", "5", "8", "9"}
    _mark(given / "calificar.csv", publicable="")
    with pytest.raises(SystemExit, match="falta publicable"):
        _verdict(run, tmp_path)


def test_a_part_of_the_test_decides_nothing(run: ModuleType, tmp_path: Path) -> None:
    _graded(run, tmp_path, offline.Claude())
    results = tmp_path / "out/results-test.jsonl"
    whole = results.read_text("utf-8").splitlines(keepends=True)
    results.write_text("".join(whole[:3]), "utf-8")
    keys = tmp_path / "out/clave-calificar-test.csv"
    missing = json.loads(whole[3])["case"]
    gone = {k["propuesta"] for k in _sheet(keys) if k["caso"] == missing}
    given = tmp_path / "out/calificar-test"
    for path in (keys, given / "calificar.csv", given / "ux.csv"):
        lines = path.read_text("utf-8").splitlines(keepends=True)
        path.write_text("".join(one for one in lines if one.split(",")[0] not in gone), "utf-8")
    assert _verdict(run, tmp_path)["veredicto"] == "NO DECIDE"


def test_marks_already_given_are_never_written_over(
    run: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    given = _graded(run, tmp_path, offline.Claude())
    _paid(run, tmp_path, offline.Claude(), "--split", "test")
    assert "already have marks" in capsys.readouterr().out
    assert {line["publicable"] for line in _sheet(given / "calificar.csv")} == {"1"}


def test_the_test_does_not_start_without_its_reserve(
    run: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    claude = offline.Claude()
    with pytest.raises(SystemExit):
        _paid(run, tmp_path, claude, "--split", "test", "--max-usd", "1.43")
    assert "needs US$1.44" in capsys.readouterr().err.replace("1.440", "1.44")
    assert not claude.calls and _purse(run).spent == 0
