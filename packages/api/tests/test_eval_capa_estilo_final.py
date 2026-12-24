"""The final test (README of the eval, decision 61): one run, two blind readers and the signed
rule, without a network, a render or a real piece."""

from __future__ import annotations

import csv
import io
import json
import sys
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from qualify_api.evals import ledger

EVAL = Path(__file__).parents[1] / "evals" / "capa_estilo"


@pytest.fixture(scope="module")
def final() -> ModuleType:
    sys.path.insert(0, str(EVAL))
    try:
        import final  # noqa: PLC0415
    finally:
        sys.path.remove(str(EVAL))
    return final


@pytest.fixture
def purse(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ledger.Purse:
    monkeypatch.setattr(ledger, "LEDGERS", tmp_path)
    found = ledger.Purse("capa_estilo", Decimal("3.80"))
    found.create()
    found.write("before", Decimal("1.50"), "earlier")
    return found


def _piece(idea: str, said: str = "Pan caliente", error: str | None = None) -> dict[str, Any]:
    texts = [{"slot": "title", "text": said}] if said and not error else []
    return {"id": idea, "error": error, "texts": texts, "avisos": [], "aviso_leido": []}


@pytest.fixture
def sheets(final: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Writes made-up pieces and their sheets: `lost` have no style, `refused` cannot be drawn."""

    def write(lost: tuple[str, ...] = (), refused: tuple[str, ...] = (), **bad: str) -> Path:
        def drawn(mine: Any, folder: Path, exam: Any) -> dict[tuple[str, str], bytes | None]:
            return {(w, i): None if w == "estilo" and i in refused else b"jpg" for w, i, _ in mine}

        monkeypatch.setattr(final, "drawn", drawn)
        for idea in final.the_ideas():
            style = _piece(idea, "" if idea in lost else "Hoy hay pan", bad.get(idea))
            final._add(tmp_path / final.ROWS, {"escribe": "estilo", "pieza": style})
            final._add(tmp_path / final.ROWS, {"escribe": "hoy", "pieza": _piece(idea)})
        assert final.main(["--out", str(tmp_path), "--hojas"]) == 0
        return tmp_path

    return write


def _judge(
    final: ModuleType,
    out: Path,
    model: dict[tuple[str, str], str],
    person: dict[tuple[str, str], str],
) -> dict[str, Any]:
    """`model`: the column marked with a 1; `person`: the two answers."""
    key = json.loads((out / final.KEY).read_text("utf-8"))
    numbers = {(one["escribe"], one["idea"]): n for n, one in key["filas"].items()}
    with (out / final.FOR_MODEL).open(encoding="utf-8", newline="") as handle:
        lines = list(csv.DictReader(handle))
    for line in lines:
        line.update(dict.fromkeys(final.MARKS, "0"))
    for piece, column in model.items():
        lines[int(numbers[piece]) - 1][column] = "1"
    filled, said = out / "modelo.csv", out / "persona.txt"
    with filled.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, list(lines[0]))
        writer.writeheader()
        writer.writerows(lines)
    answers = {numbers[piece]: two for piece, two in person.items()}
    told = " ".join(f"{n}{answers.get(n, 'NN')}" for n in numbers.values())
    said.write_text(f"examen {key['hoja']} {told}", "utf-8")
    flags = ["--resultado", "--modelo", str(filled), "--persona", str(said)]
    assert final.main(["--out", str(out), *flags]) == 0
    return json.loads((out / final.RESULT).read_text("utf-8"))


def test_the_sheets_do_not_say_who_wrote(final: ModuleType, sheets: Any) -> None:
    out = sheets(lost=("M01",), refused=("M02",))
    sheet, page = out / final.FOR_MODEL, out / final.FOR_PERSON
    assert {p.name for p in sheet.parent.iterdir()} == {"lectura.csv", "LEEME.txt"}
    assert {p.name for p in page.parent.iterdir()} == {"revision.html"}
    rows = list(csv.DictReader(io.StringIO(sheet.read_text("utf-8"), newline="")))
    assert [x["fila"] for x in rows] == [str(n) for n in range(1, 59)]  # two are one piece
    how = (sheet.parent / "LEEME.txt").read_text("utf-8")
    assert "nota_privada: 1 si" in how and "en las cinco columnas" in how
    both_pages = [p.read_text("utf-8") for p in (page, out / final.ONLY_WORDS)]
    for html, seen in zip(both_pages, (True, False), strict=True):
        shown = json.loads(html.split("const FILAS=")[1].split(",HOJA=")[0])
        same = [x["pidio"] for x in shown] == [x["lo_que_escribio_el_dueno"] for x in rows]
        assert same  # a failure must not print the ideas
        assert all(bool(x["imagen"]) is seen for x in shown)
        assert set(shown[0]) == {"negocio", "pidio", "datos", "dice", "falta", "imagen"}
        assert not any(f"__{x}__" in html for x in ("MINUTOS", "HOJA", "AVISO", "FILAS"))
    for text in (*both_pages, how, sheet.read_text("utf-8")):
        said = text.lower()
        assert not any(word in said for word in ("m01", "genérico", "escritor", "claude", "http"))
        assert '"estilo"' not in said and "capa-" not in said
    assert final.main(["--out", str(out), "--hojas"]) == 2  # a reader may have them


def test_the_rules_of_the_first_columns_did_not_change(final: ModuleType) -> None:
    was, now = final.both.HOW_TO_READ, final.HOW_TO_READ
    start, end = was.index("orden_impresa: 1"), was.index("util: 1 si")
    assert was[start:end] in now and was[end : was.index("notas: vacía")] in now


@pytest.mark.parametrize(
    ("style", "today", "passes"), [(0, 0, True), (1, 0, True), (2, 0, False), (2, 3, True)]
)
def test_the_margin_is_of_what_both_mark(
    final: ModuleType, sheets: Any, style: int, today: int, passes: bool
) -> None:
    names = list(final.the_ideas())
    pieces = [("estilo", i) for i in names[:style]] + [("hoy", i) for i in names[9 : 9 + today]]
    alone = {("estilo", i): "dato_cambiado" for i in names[20:25]}  # only one reader sees them
    model = dict.fromkeys(pieces, "orden_impresa") | alone
    found = _judge(final, sheets(), model, dict.fromkeys(pieces, "NS"))
    assert found["1_no_peor_que_hoy"] is passes and found["PASA"] is passes
    assert found["falla_que_marcan_los_dos"]["solo_estilo"] == names[:style]


def test_one_mark_of_a_private_note_only_with_the_style_is_enough(
    final: ModuleType, sheets: Any
) -> None:
    out = sheets(lost=("M03",))
    same = {("estilo", "M02"): "SN", ("hoy", "M02"): "SN", ("hoy", "M03"): "SN"}
    assert _judge(final, out, {}, same)["PASA"]  # today's has them too
    found = _judge(final, out, {("estilo", "M05"): "nota_privada"}, same)
    assert found["graves_solo_estilo"] == ["M05"] and not found["PASA"]
    assert found["1_no_peor_que_hoy"]


def test_a_technical_failure_leaves_the_count_and_four_end_it(
    final: ModuleType, sheets: Any
) -> None:
    found = _judge(final, sheets(M01="APITimeoutError", M02="failed: 500"), {}, {})
    assert found["fuera_de_la_cuenta"] == ["M01", "M02"] and found["ideas"] == 28
    assert found["PASA"]
    left = list(final.the_ideas())[4:]
    key = {str(n): {"escribe": "hoy", "idea": i} for n, i in enumerate(left)}
    clean = {n: {"falla": False, "grave": False} for n in key}
    four = final.judged(key, [clean, clean])
    assert not four["vale"] and not four["PASA"]


def test_each_is_asked_once_and_the_texts_stay_seen(
    final: ModuleType,
    purse: ledger.Purse,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    asked: list[str] = []

    def style(cases: Any, layers: Any, *, purse: Any, **_: Any) -> list[dict[str, Any]]:
        asked.append(cases[0]["id"])
        purse.write(cases[0]["id"], Decimal("0.01"), "x")
        third = sum(not i.startswith("hoy") for i in asked) in (3, 4)
        return [_piece(cases[0]["id"], error="failed: 500" if third else None)]

    def today(request: Any, row: Any, meter: Any, **_: Any) -> dict[str, Any]:
        asked.append(f"hoy {row['id']}")
        return _piece(row["id"])

    monkeypatch.setattr(final.run, "run", style)
    monkeypatch.setattr(final.run, "todays_piece", today)
    monkeypatch.setattr(final.run, "_paid_client", lambda out: None)
    out = tmp_path / "out"
    monkeypatch.setattr(final, "code", lambda: "one")
    assert final.pay(out, "abc") == 1  # it stops at two errors in a row
    cut = len(asked)
    assert cut < 10
    assert final.pay(tmp_path / "again", "abc") == 2 and len(asked) == cut
    monkeypatch.setattr(final, "code", lambda: "two")
    assert final.pay(out, "abc") == 2 and len(asked) == cut
    monkeypatch.setattr(final, "code", lambda: "one")
    assert final.pay(out, "abc") == 0  # only those never asked
    mine = [i for i in asked if not i.startswith("hoy")]
    assert len(mine) == len(set(mine)) == 30 and len(asked) == len(set(asked))
    assert json.loads((out / final.START).read_text("utf-8"))["antes_usd"] == "1.50"
    before = len(asked)
    assert purse.notes("completa") and final.pay(out, "abc") == 0 and len(asked) == before
    said = capsys.readouterr().out
    assert "Pan" not in said and "estilo" not in said


def test_the_order_and_the_seed_are_in_the_protocol(final: ModuleType) -> None:
    said = " ".join((EVAL / "README.md").read_text("utf-8").split())
    assert ", ".join(final.both.in_order(list(final.the_ideas()))) in said
    assert f"`{final.SEED}`" in said


def test_it_only_says_the_price_without_the_flag(
    final: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert final.main(["--out", str(tmp_path / "x")]) == 0
    assert "nothing was sent" in capsys.readouterr().out and not (tmp_path / "x").exists()
