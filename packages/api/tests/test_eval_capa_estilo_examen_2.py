"""The second final exam (README of the eval, decision 69): what it gives to the product, what a
person reads and how a piece without the style is counted, with no network and made-up ideas."""

from __future__ import annotations

import hashlib
import json
import random
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

EVAL = Path(__file__).parents[1] / "evals" / "capa_estilo"
HINT = "lo que espera quien la escribió"


@pytest.fixture(scope="module")
def exam() -> ModuleType:
    sys.path.insert(0, str(EVAL))
    try:
        import examen_2  # noqa: PLC0415
    finally:
        sys.path.remove(str(EVAL))
    return examen_2


def _idea(name: str, **more: Any) -> dict[str, Any]:
    idea = {"id": name, "sector": "panadería", "brand": "Marca", "topic": f"Hay pan {name}"}
    idea |= {"piece_type": "free_idea", "style": "editorial", "format": "4:5", "product": None}
    idea |= {"facts": {}, "expected": [HINT], "traps": [HINT], "advierte": HINT, "escena": HINT}
    return idea | more


@pytest.fixture
def known() -> dict[str, dict[str, Any]]:
    return {f"Z{n:02}": _idea(f"Z{n:02}") for n in range(1, 31)}


def test_the_ideas_are_known_by_their_hash(
    exam: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, known: Any, capsys: Any
) -> None:
    path = tmp_path / "ideas.json"
    path.write_text(json.dumps({"cases": list(known.values())}), "utf-8")
    flags = ["--producto", "HEAD", "--ideas", str(path), "--out", str(tmp_path / "out")]
    assert exam.main(flags) == 2 and "not the ideas" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="not the ideas"):
        exam.the_ideas(path)
    monkeypatch.setattr(exam, "IDEAS_SHA", hashlib.sha256(path.read_bytes()).hexdigest())
    assert exam.the_ideas(path) == known


def test_nothing_that_its_writer_expects_reaches_the_product(exam: ModuleType) -> None:
    styles = exam.run.load_styles(exam.run.HERE / "styles.json")
    product = {"name": "Vela", "description": "De soya.", "price": "$ 5", "currency": "COP"}
    facts = {"hours": "Lunes a viernes, 8 a 5"}
    for idea, kind in (
        (_idea("Z01"), "free_idea"),
        (_idea("Z02", piece_type="business_info", facts=facts), "free_idea"),
        (_idea("Z03", product=product, second_product=product), "product_promotion"),
    ):
        case = exam.as_case(idea)
        request = exam.request_of(case, styles, None)
        assert HINT not in str(case) and HINT not in str(request)
        assert request.base.piece_type == kind and request.photo and not request.extra
        assert request.base.slides[0].photo  # both writers see it
        assert bool(request.product) is bool(idea["product"])
        assert request.base.facts.hours == idea["facts"].get("hours")
    assert exam.about(_idea("Z02", facts=facts))[2] == facts["hours"]


def test_an_idea_that_cannot_be_asked_is_named_without_its_words(
    exam: ModuleType, known: Any
) -> None:
    styles = exam.run.load_styles(exam.run.HERE / "styles.json")
    assert exam.wrong(known, styles) == []
    known["Z03"]["style"], known["Z04"]["format"] = "secreto", "3:2"
    assert exam.wrong(known, styles) == ["Z03 (KeyError)", "Z04"]


def _sheets(
    exam: ModuleType, monkeypatch: pytest.MonkeyPatch, out: Path, known: Any, lost: int
) -> dict[str, Any]:
    final = exam.final

    def drawn(mine: Any, _folder: Path, _exam: Any) -> dict[tuple[str, str], bytes]:
        return {(who, idea): b"jpg" for who, idea, _ in mine}

    monkeypatch.setattr(final, "drawn", drawn)
    out.mkdir()
    for number, idea in enumerate(known):
        for who in (final.both.STYLE, final.both.TODAY):
            texts = [{"slot": "title", "text": "Hay pan"}]
            texts = [] if who == final.both.STYLE and number < lost else texts
            row = {"id": idea, "error": None, "fallback": None, "texts": texts}
            final._add(out / final.ASKED, {"escribe": who, "id": idea})
            final._add(out / final.ROWS, {"escribe": who, "pieza": row})
    assert exam.write_sheets(out, known) == 0
    return json.loads((out / final.KEY).read_text("utf-8"))


@pytest.mark.parametrize(("lost", "read", "left"), [(0, 28, 2), (1, 28, 1), (2, 28, 0), (9, 21, 0)])
def test_a_person_reads_at_most_56_texts(
    exam: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    known: Any,
    lost: int,
    read: int,
    left: int,
) -> None:
    key = _sheets(exam, monkeypatch, tmp_path / "out", known, lost)
    pairs = {row["idea"] for row in key["filas"].values()}
    assert len(key["filas"]) == 2 * len(pairs) == 2 * read
    assert key["iguales"] == list(known)[:lost] and len(key["no_se_leen"]) == left
    assert not pairs & {*key["iguales"], *key["no_se_leen"]}


def test_the_sheets_wait_for_every_idea(exam: ModuleType, tmp_path: Path, known: Any) -> None:
    assert exam.write_sheets(tmp_path, known) == 2


def test_not_reading_the_equal_ones_never_changes_the_verdict(exam: ModuleType, known: Any) -> None:
    """The same marks, with the row of today's piece of each idea that lost the style and
    without it: a reader who marks it, marks it on both sides."""
    judged, both, names = exam.final.judged, exam.final.both, list(known)
    chance, seen = random.Random(1), set()
    for _ in range(300):
        lost = names[: chance.randint(0, 25)]
        key, marks = {}, [{}, {}]
        for idea in names:
            for who in (both.TODAY,) if idea in lost else (both.STYLE, both.TODAY):
                row = str(len(key) + 1)
                key[row] = {"idea": idea, "escribe": who}
                for reader in marks:
                    fails = chance.random() < 0.12
                    grave = fails and chance.random() < 0.1
                    reader[row] = {"falla": fails, "grave": grave}
        short = {n: one for n, one in key.items() if one["idea"] not in lost}
        whole, less = judged(key, marks, names), judged(short, marks, names, lost)
        for name in ("vale", "PASA", "graves_solo_estilo", "ideas", "fuera_de_la_cuenta"):
            assert whole[name] == less[name]
        for name in ("solo_estilo", "solo_hoy", "diferencia_y_95"):
            said = "falla_que_marcan_los_dos"
            assert whole[said][name] == less[said][name]
        seen.add(whole["PASA"])
    assert seen == {True, False}


def test_what_is_left_out_by_chance_is_not_a_failure(
    exam: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, known: Any
) -> None:
    final, out = exam.final, tmp_path / "out"
    key = _sheets(exam, monkeypatch, out, known, 0)
    monkeypatch.setattr(final, "of_the_model", lambda _path, rows: _clean(rows))
    said = out / "persona.txt"
    said.write_text(f"examen {key['hoja']} " + " ".join(f"{n}NN" for n in key["filas"]), "utf-8")
    assert final.result(out, said, said, exam.exam_of(known)) == 0
    found = json.loads((out / final.RESULT).read_text("utf-8"))
    assert found["PASA"] and found["ideas"] == 28 and found["fuera_de_la_cuenta"] == []
    assert len(found["no_se_leen"]) == 2


def _clean(rows: Any) -> dict[str, dict[str, bool]]:
    return {row: {"falla": False, "grave": False, "util": True} for row in rows}


def test_the_protocol_has_the_order_the_seed_and_the_ideas(exam: ModuleType) -> None:
    said = " ".join((EVAL / "README.md").read_text("utf-8").split())
    order = [f"X{n:02}" for n in range(1, 31)]
    random.Random(exam.SEED).shuffle(order)
    assert ", ".join(order) in said and f"`{exam.SEED}`" in said
    assert exam.IDEAS_SHA[:8] in said and f"US${exam.STEP_USD}".replace(".", ",") in said
