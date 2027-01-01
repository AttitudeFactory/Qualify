"""DISENOLIBRE-001: the free-design eval spends nothing by accident, keeps the HTML shut in,
lets no invented number through and never pays twice. No call leaves this test."""

from __future__ import annotations

import base64
import importlib.util
import io
import json
import sys
import threading
from decimal import Decimal
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from PIL import Image

from qualify_api.creative.image_pipeline import free_page, free_prompt
from qualify_api.evals import ledger

EVAL = Path(__file__).parents[1] / "evals" / "diseno_libre"
FONT = next((Path(__file__).parents[2] / "creative/src/qualify_creative/fonts").rglob("*.ttf"))


@pytest.fixture(scope="module")
def bench() -> ModuleType:
    spec = importlib.util.spec_from_file_location("eval_diseno_libre", EVAL / "run.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["eval_diseno_libre"] = module  # its dataclasses look themselves up
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def cases_file(tmp_path: Path) -> Path:
    Image.new("RGBA", (400, 200), (200, 0, 0, 128)).save(tmp_path / "logo.png")
    Image.new("RGB", (3000, 2000), (0, 120, 0)).save(tmp_path / "foto.jpg")
    path = tmp_path / "cases.json"
    path.write_text(
        json.dumps(
            {
                "brand": {
                    "name": "Bianki",
                    "palette": ["#112233"],
                    "fonts": [{"family": "Marca", "path": str(FONT)}],
                    "logo": "logo.png",
                    "reference_images": ["foto.jpg"],
                },
                "cases": [
                    {
                        "id": key,
                        "request": "Anuncia el shawarma",
                        "format": "4x5",
                        "facts": {"precio": "$ <5>"},
                        "assets": [{"name": "plato", "path": "foto.jpg", "description": "plato"}],
                    }
                    for key in ("c1", "c10")
                ],
            }
        ),
        "utf-8",
    )
    return path


@pytest.fixture
def purse(bench: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr(ledger, "LEDGERS", tmp_path / "libros")
    made = ledger.Purse(bench.LEDGER, bench.BUDGET_USD)
    made.create()
    return made


def _client(answers: list[str], sent: list[dict[str, Any]], output: int = 2_000) -> Any:
    def create(**kwargs: Any) -> Any:
        sent.append(kwargs)
        usage = SimpleNamespace(input_tokens=10_000, output_tokens=output)
        block = SimpleNamespace(type="text", text=answers[min(len(sent), len(answers)) - 1])
        return SimpleNamespace(
            id="m", usage=usage, model="claude-opus-5-6", stop_reason="end_turn", content=[block]
        )

    return SimpleNamespace(
        messages=SimpleNamespace(
            create=create, count_tokens=lambda **_: SimpleNamespace(input_tokens=10_000)
        )
    )


def _draw(page: str, size: tuple[int, int], png: Path) -> None:
    png.with_suffix(".html").write_text(page, "utf-8")
    Image.new("RGB", size).save(png)


def _html(body: str) -> str:
    return f"```html\n<!doctype html><html><head></head><body>{body}</body></html>\n```"


def test_the_checked_page_gets_its_files_as_data(bench: ModuleType) -> None:
    files = {"logo": "data:image/png;base64,AA", "plato": "data:image/png;base64,BB"}
    page = bench.build_page(
        "<style>.a{background:url('asset:plato')}</style><img src=\"asset:logo\">"
        "<i style=\"background:url('asset:plato')\">{{precio}}</i>",
        {"precio": "<b>5</b>"},
        files,
    )
    assert not page.problems
    shown = bench.with_files(page, files, "@font-face{}")
    assert "&lt;b&gt;5&lt;/b&gt;" in shown and "<b>5" not in shown
    assert 'src="data:image/png;base64,AA"' in shown and "asset:" not in shown
    assert shown.count("url(data:image/png;base64,BB)") == 2
    assert "default-src 'none'" in shown and "<style>@font-face{}</style>" in shown


def test_cases_are_checked_and_downscaled(bench: ModuleType, cases_file: Path) -> None:
    brand, cases = bench.load_cases(cases_file)
    sizes = []
    for block in free_prompt.brief(bench.order(brand, cases[0])):
        if block["type"] == "image":
            raw = base64.b64decode(block["source"]["data"])
            sizes.append(Image.open(io.BytesIO(raw)).size)
    assert max(max(size) for size in sizes) == free_prompt.CALL_EDGE_PX
    cases_file.write_text(cases_file.read_text("utf-8").replace('"c10"', '"c1"'), "utf-8")
    with pytest.raises(ValueError, match="once each"):
        bench.load_cases(cases_file)


def test_the_loop_keeps_the_last_clean_render_and_never_pays_twice(
    bench: ModuleType, cases_file: Path, purse: Any, tmp_path: Path
) -> None:
    brand, cases = bench.load_cases(cases_file)
    out, sent = tmp_path / "out", []
    answers = [_html("<p>Solo 5</p>"), _html("<p>{{precio}}</p>"), _html("<p>7</p>"), "approved"]
    assert bench.run(_client(answers, sent), brand, cases[:1], out, purse, _draw) == 0

    row = json.loads((out / "results.jsonl").read_text("utf-8"))
    assert (row["status"], row["final_round"], row["rounds"]) == ("ok", 1, 4)
    assert not row["approved"] and len(row["violations"]) == 3 and row["violations"][1] == []
    assert Decimal(row["usd"]) == 4 * Decimal("0.08") == purse.spent
    assert (out / "c1" / "final.png").read_bytes() == (out / "c1" / "round1.png").read_bytes()
    assert "cifra escrita a mano" in sent[1]["messages"][0]["content"][-1]["text"]
    assert sent[0]["output_config"] == {"effort": "medium"} and "tools" not in sent[0]

    bench.run(_client(answers, sent), brand, cases[:1], out, purse, _draw)
    (out / "results.jsonl").unlink()  # cut before the row: the paid answers are replayed
    bench.run(_client(answers, sent), brand, cases[:1], out, purse, _draw)
    assert len(sent) == 4


def test_the_eval_runs_the_product_code(bench: ModuleType) -> None:
    assert bench.build_page is free_page.build_page and bench.read_answer is free_page.read_answer
    assert bench.SYSTEM is free_prompt.SYSTEM and bench.MODEL is free_prompt.MODEL


def _one(
    bench: ModuleType, cases_file: Path, purse: Any, out: Path, answers: list[str], **more: Any
):  # noqa: E501, ANN202
    brand, cases = bench.load_cases(cases_file)
    sent: list[dict[str, Any]] = []
    draw = more.pop("draw", _draw)
    bench.run(_client(answers, sent), brand, cases[:1], out, purse, draw)
    return json.loads((out / "results.jsonl").read_text("utf-8")), sent


def test_a_yes_to_a_page_with_problems_is_no_approval(
    bench: ModuleType, cases_file: Path, purse: Any, tmp_path: Path
) -> None:
    bad, good = _html("<p>Solo 5</p>"), _html("<p>{{precio}}</p>")
    row, _ = _one(bench, cases_file, purse, tmp_path / "a", [good, bad, "approved"])
    assert (row["status"], row["final_round"]) == ("ok", 0)
    assert row["approved"] is False and row["approved_round"] is None
    row, _ = _one(bench, cases_file, purse, tmp_path / "b", [bad, "approved", good, "approved"])
    assert row["final_round"] == row["approved_round"] == 2 and row["approved"] is True


def test_a_page_that_does_not_draw_is_a_problem_of_its_round(
    bench: ModuleType, cases_file: Path, purse: Any, tmp_path: Path
) -> None:
    drawn: list[Path] = []

    def draw(page: str, size: tuple[int, int], png: Path) -> None:
        drawn.append(png)
        if len(drawn) == 1:
            raise bench.NotDrawn("Chrome did not finish in 90 s")
        _draw(page, size, png)

    answers = [_html("<p>{{precio}}</p>")] * 2 + ["approved"]
    row, sent = _one(bench, cases_file, purse, tmp_path / "out", answers, draw=draw)
    assert row["status"] == "ok" and row["approved_round"] == 1
    assert "no se pudo dibujar" in sent[1]["messages"][0]["content"][-1]["text"]


def test_the_digest_names_everything_an_answer_depends_on(
    bench: ModuleType, cases_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    brand, cases = bench.load_cases(cases_file)
    seen = {bench._digest(brand, cases[0])}
    changes = {
        "MODEL": bench.claude_tools.ModelConfig("claude-opus-5-6", effort="high"),
        "PROMPT_VERSION": "otra",
        "MAX_TOKENS": 9_000,
    }
    for name, value in changes.items():
        with monkeypatch.context() as patch:
            patch.setattr(bench, name, value)
            seen.add(bench._digest(brand, cases[0]))
    assert len(seen) == 4


def test_the_answer_is_saved_before_the_ledger_settles(
    bench: ModuleType, cases_file: Path, purse: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "out"
    write, seen = purse.write, []

    def watched(key: str, usd: Decimal, what: str) -> None:
        seen.append((out / "c1" / "round0.json").is_file())
        write(key, usd, what)

    monkeypatch.setattr(purse, "write", watched)
    _one(bench, cases_file, purse, out, ["approved"])
    assert seen == [False, True]  # the hold, then the cost
    assert not list(out.rglob("*.part"))


def test_nothing_is_bought_after_a_stop(
    bench: ModuleType, cases_file: Path, purse: Any, tmp_path: Path
) -> None:
    brand, cases = bench.load_cases(cases_file)
    stop, sent = threading.Event(), []

    def draw(page: str, size: tuple[int, int], png: Path) -> None:
        _draw(page, size, png)
        stop.set()  # Ctrl+C while the first drawing is made

    with pytest.raises(bench.Stopped):
        client = _client([_html("<p>5</p>")], sent)
        bench.run_case(client, brand, cases[0], tmp_path / "out", purse, draw, stop)
    assert len(sent) == 1

    stop.clear()
    purse.flying = 1  # another case holds the money: this one waits, and is woken by the stop
    purse.write("otra", purse.left - Decimal("0.05"), "otra|")
    woke = threading.Timer(0.1, lambda: (stop.set(), _notify(purse)))
    woke.start()
    with pytest.raises(bench.Stopped):
        bench.hold(purse, "k", "c1|x", 10_000, stop)
    woke.join()
    assert purse.booked("c1|x") == []


def _notify(purse: Any) -> None:
    with purse.changed:
        purse.changed.notify_all()


def test_no_clean_render_is_a_recorded_failure(
    bench: ModuleType, cases_file: Path, purse: Any, tmp_path: Path
) -> None:
    brand, cases = bench.load_cases(cases_file)
    out: Path = tmp_path / "out"
    client = _client([_html("<p>5</p>")], [])
    bench.run(client, brand, cases[:1], out, purse, _draw)
    row = json.loads((out / "results.jsonl").read_text("utf-8"))
    assert row["status"] == "failed" and row["final_round"] is None
    assert not (out / "c1" / "final.png").exists()


def test_the_piece_cap_stops_the_reviews(
    bench: ModuleType, cases_file: Path, purse: Any, tmp_path: Path
) -> None:
    brand, cases = bench.load_cases(cases_file)
    out, sent = tmp_path / "out", []
    client = _client([_html("<p>{{precio}}</p>")], sent, output=13_000)  # US$0.30 a call
    assert bench.run(client, brand, cases, out, purse, _draw) == 0
    rows = [json.loads(line) for line in (out / "results.jsonl").read_text("utf-8").splitlines()]
    assert [r["stopped"] for r in rows] == ["piece_cap", "piece_cap"]
    assert all(r["status"] == "ok" and Decimal(r["usd"]) <= bench.PIECE_USD for r in rows)


def test_another_out_is_another_piece(
    bench: ModuleType, cases_file: Path, purse: Any, tmp_path: Path
) -> None:
    # an entry from before pieces were told apart: it counts in the total and in no piece
    purse.write("viejo", Decimal("0.70"), "c1|diseno-libre-v3")
    brand, cases = bench.load_cases(cases_file)
    for out in (tmp_path / "uno", tmp_path / "dos"):
        sent: list[dict[str, Any]] = []
        client = _client([_html("<p>{{precio}}</p>")], sent, output=13_000)  # US$0.30 a call
        assert bench.run(client, brand, cases[:1], out, purse, _draw) == 0
        (row,) = _rows(out)
        assert (len(sent), row["stopped"]) == (2, "piece_cap")
        assert Decimal(row["usd"]) == Decimal("0.60")
    assert purse.spent == Decimal("0.70") + 2 * Decimal("0.60")


def test_a_resumed_piece_counts_its_earlier_calls_and_the_hold_of_a_failed_one(
    bench: ModuleType,
    cases_file: Path,
    purse: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    brand, cases = bench.load_cases(cases_file)
    sent: list[dict[str, Any]] = []
    client = _client([_html("<p>{{precio}}</p>")], sent, output=13_000)  # US$0.30 a call
    create = client.messages.create

    def second_fails(**kwargs: Any) -> Any:
        if sent:
            raise TimeoutError("no answer")
        return create(**kwargs)

    client.messages.create = second_fails
    assert bench.run(client, brand, cases[:1], tmp_path / "out", purse, _draw) == 1
    client.messages.create = create
    monkeypatch.chdir(tmp_path)  # the same folder, said another way
    assert bench.run(client, brand, cases[:1], Path("out"), purse, _draw) == 0
    (row,) = _rows(tmp_path / "out")
    assert (len(sent), row["rounds"], row["stopped"]) == (1, 1, "piece_cap")
    assert Decimal(row["usd"]) == Decimal("0.30") + Decimal("0.3616") == purse.spent


def test_the_total_budget_stops_the_run_and_leaves_the_case_open(
    bench: ModuleType, cases_file: Path, purse: Any, tmp_path: Path
) -> None:
    brand, cases = bench.load_cases(cases_file)
    out, sent = tmp_path / "out", []
    purse.write("antes", bench.BUDGET_USD - Decimal("0.05"), "otro|")
    assert bench.run(_client(["approved"], sent), brand, cases, out, purse, _draw) == 1
    assert not sent and not (out / "results.jsonl").exists()


def test_without_authorization_nothing_is_sent(
    bench: ModuleType, cases_file: Path, purse: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bench, "one_try_client", lambda _: pytest.fail("a client was built"))
    assert bench.main(["--cases", str(cases_file)]) == 0


def _cases(case: dict[str, Any], count: int) -> list[dict[str, Any]]:
    return [{**case, "id": f"k{n}", "request": f"pedido k{n}."} for n in range(count)]


def _rows(out: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in (out / "results.jsonl").read_text("utf-8").splitlines()]


def test_concurrent_holds_never_pass_the_budget(
    bench: ModuleType, cases_file: Path, purse: Any, tmp_path: Path
) -> None:
    brand, cases = bench.load_cases(cases_file)
    tight = ledger.Purse(bench.LEDGER, Decimal("1.00"))  # two worst-case holds, never three
    client, out, seen = _client(["approved"], []), tmp_path / "out", []
    create = client.messages.create

    def watched(**kwargs: Any) -> Any:
        seen.append(tight.spent)
        return create(**kwargs)

    client.messages.create = watched
    many = _cases(cases[0], 20)  # US$0.08 each: the money ends before the cases
    assert bench.run(client, brand, many, out, tight, _draw, workers=4) == 1
    assert max(seen) <= tight.total and tight.spent <= tight.total and tight.flying == 0
    ids = [row["id"] for row in _rows(out)]
    assert len(ids) == len(set(ids)) == len(seen) < len(many)


@pytest.mark.parametrize("total", ["0.50", "0.60"])  # the hold leaves too little / less than full
def test_a_waiting_case_proceeds_when_a_hold_settles(
    bench: ModuleType,
    cases_file: Path,
    purse: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    total: str,
) -> None:
    brand, cases = bench.load_cases(cases_file)
    tight = ledger.Purse(bench.LEDGER, Decimal(total))
    waiting, sent, waited = threading.Event(), [], []
    client = _client(["approved"], sent)
    create, wait = client.messages.create, tight.changed.wait

    def waits() -> bool:
        waiting.set()
        return wait(timeout=5)

    def slow(**kwargs: Any) -> Any:
        if not waited:  # the first call stays in flight until the other one waits for it
            waited.append(waiting.wait(timeout=5))
        return create(**kwargs)

    monkeypatch.setattr(tight.changed, "wait", waits)
    client.messages.create = slow
    out = tmp_path / "out"
    assert bench.run(client, brand, cases, out, tight, _draw, workers=2) == 0
    assert waited == [True] and len(_rows(out)) == 2
    assert [call["max_tokens"] for call in sent] == [bench.MAX_TOKENS] * 2


def test_a_fault_starts_no_new_case_and_keeps_the_running_ones(
    bench: ModuleType,
    cases_file: Path,
    purse: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    brand, cases = bench.load_cases(cases_file)
    both, stopped = threading.Barrier(2, timeout=5), threading.Event()
    sent: list[dict[str, Any]] = []
    client = _client(["approved"], sent)
    create = client.messages.create

    def faulty(**kwargs: Any) -> Any:
        both.wait()
        if "pedido k0." in kwargs["messages"][0]["content"][0]["text"]:
            raise OSError("boom")
        assert stopped.wait(timeout=5)  # still running when the other one fails
        return create(**kwargs)

    def heard(message: str) -> None:
        if "Run again to resume" in message:
            stopped.set()

    client.messages.create = faulty
    monkeypatch.setattr(bench, "print", heard, raising=False)
    out = tmp_path / "out"
    assert bench.run(client, brand, _cases(cases[0], 4), out, purse, _draw, workers=2) == 1
    assert [row["id"] for row in _rows(out)] == ["k1"] and len(sent) == 1


@pytest.mark.parametrize("workers", ["0", "5"])
def test_workers_are_one_to_four(bench: ModuleType, workers: str) -> None:
    with pytest.raises(SystemExit):
        bench.main(["--workers", workers])
