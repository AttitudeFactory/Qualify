"""DISENOLIBRE-001: the free-design eval spends nothing by accident, keeps the HTML shut in,
lets no invented number through and never pays twice. No call leaves this test."""

from __future__ import annotations

import importlib.util
import json
import sys
import threading
from decimal import Decimal
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from PIL import Image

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


def test_facts_go_in_escaped_and_assets_as_data(bench: ModuleType) -> None:
    page = bench.build_page(
        '<style>.a{background:url(asset:plato)}</style><img src="asset:logo"><p>{{precio}}</p>',
        {"precio": "<b>5</b>"},
        {"logo": "data:image/png;base64,AA", "plato": "data:image/png;base64,BB"},
    )
    assert not page.problems
    assert "&lt;b&gt;5&lt;/b&gt;" in page.html and "<b>5" not in page.html
    assert 'src="data:image/png;base64,AA"' in page.html
    assert 'url("data:image/png;base64,BB")' in page.html
    assert "default-src 'none'" in page.html


@pytest.mark.parametrize(
    "document",
    [
        "<script>alert(1)</script>",
        "<iframe src='#a'></iframe>",
        "<object data='x'></object>",
        "<div onclick='x()'>a</div>",
        "<link rel='stylesheet' href='https://x.y/a.css'>",
        "<img src='https://x.y/a.png'>",
        "<img src='file:///etc/passwd'>",
        "<img src='/etc/passwd'>",
        "<img src='data:image/png;base64,AA'>",
        "<img src='asset:nada'>",
        "<div style='background:url(https://x.y/a.png)'></div>",
        r"<style>a{background:u\72l(file:///a)}</style>",
        "<style>@import 'https://x.y/a.css';</style>",
        "<svg><rect fill='url(https://x.y/#a)'/></svg>",
        '<style>a{content:"/*"}b{background:url(//x.y/a)}c{content:"*/"}</style>',
    ],
)
def test_what_reaches_outside_is_not_rendered(bench: ModuleType, document: str) -> None:
    assert bench.build_page(document, {}, {}).unsafe


@pytest.mark.parametrize(
    "document",
    [
        "<p>Solo $12</p>",
        "<p>&#57;</p>",
        "<p>½ kilo</p>",
        "<svg><text>24 horas</text></svg>",
        "<style>a:after{content:'3x2'}</style>",
        "<style>a{--p:'$9'}a:after{content:var(--p)}</style>",
        "<style>a:after{counter-reset:a 5;content:counter(a)}</style>",
        "<p>{{otro}}</p>",
        "<div title='{{precio}}'></div>",
    ],
)
def test_a_number_that_is_not_a_fact_is_a_violation(bench: ModuleType, document: str) -> None:
    page = bench.build_page(document, {"precio": "1"}, {})
    assert page.invented and not page.unsafe


def test_css_numbers_and_font_names_are_not_visible_text(bench: ModuleType) -> None:
    page = bench.build_page(
        "<style>p{font:700 40px 'Source Sans 3';width:100%}</style><p>Hola {{n}}</p>",
        {"n": "3"},
        {},
    )
    assert not page.problems


def test_cases_are_checked_and_downscaled(bench: ModuleType, cases_file: Path) -> None:
    brand, cases = bench.load_cases(cases_file)
    sizes = []
    for block in bench.brief(brand, cases[0]):
        if block["type"] == "image":
            raw = bench.base64.b64decode(block["source"]["data"])
            sizes.append(Image.open(bench.io.BytesIO(raw)).size)
    assert max(max(size) for size in sizes) == bench.CALL_EDGE_PX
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
    assert row["approved"] and len(row["violations"]) == 3 and row["violations"][1] == []
    assert Decimal(row["usd"]) == 4 * Decimal("0.08") == purse.spent
    assert (out / "c1" / "final.png").read_bytes() == (out / "c1" / "round1.png").read_bytes()
    assert "cifra escrita a mano" in sent[1]["messages"][0]["content"][-1]["text"]
    assert sent[0]["output_config"] == {"effort": "medium"} and "tools" not in sent[0]

    bench.run(_client(answers, sent), brand, cases[:1], out, purse, _draw)
    (out / "results.jsonl").unlink()  # cut before the row: the paid answers are replayed
    bench.run(_client(answers, sent), brand, cases[:1], out, purse, _draw)
    assert len(sent) == 4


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
