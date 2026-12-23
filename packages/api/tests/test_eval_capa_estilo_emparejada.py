"""The comparison of both writers (README of the eval, decision 59), without a network."""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

EVAL = Path(__file__).parents[1] / "evals" / "capa_estilo"


@pytest.fixture(scope="module")
def both() -> ModuleType:
    sys.path.insert(0, str(EVAL))
    try:
        import emparejada  # noqa: PLC0415
    finally:
        sys.path.remove(str(EVAL))
    return emparejada


def _row(idea: str, said: str, told: str = "") -> dict[str, Any]:
    texts = [{"slot": "title", "text": said}] if said else []
    notice = [f"No pusimos en la imagen esto que escribiste: «{told}»."] if told else []
    out = {"id": idea, "error": None, "texts": texts, "fallback": None}
    return out | {"avisos": [told] if told else [], "aviso_leido": notice}


def _fill(both: ModuleType, out: Path, marked: dict[tuple[str, str], dict[str, str]]) -> None:
    key = json.loads((out / both.KEY).read_text("utf-8"))
    with (out / both.SHEET).open(encoding="utf-8", newline="") as handle:
        lines = list(csv.DictReader(handle))
    for line in lines:
        one = key[line["fila"]]
        line.update(dict.fromkeys(both.MARKS, "0") | marked.get((one["escribe"], one["idea"]), {}))
    with (out / both.SHEET).open("w", encoding="utf-8", newline="") as handle:
        sheet = csv.DictWriter(handle, list(lines[0]))
        sheet.writeheader()
        sheet.writerows(lines)


def test_the_order_is_by_chance_and_the_one_written_before_paying(both: ModuleType) -> None:
    known = {i["id"] for i in both.ideas.load_ideas() if i["split"] != "test"}
    paid = "L01 L04 L07 L12 L13 L17 L22 L23 L24 L25 L29 Q01 Q04 Q05 Q07".split()
    order = both.in_order(known - set(paid))
    assert len(order) == 26 and ", ".join(order) in (EVAL / "README.md").read_text("utf-8")


def test_the_sheet_says_nothing_of_who_wrote(both: ModuleType, tmp_path: Path) -> None:
    rows = {i: _row(i, f"Uno {i}") for i in ("L26", "Q08")} | {"L01": _row("L01", "")}
    todays = {i: _row(i, "Otro") for i in rows}
    both.write_sheet(rows, todays, tmp_path)
    folder = (tmp_path / both.SHEET).parent
    assert {p.name for p in folder.iterdir()} == {"lectura.csv", "LEEME.txt"}
    text = (folder / "lectura.csv").read_text("utf-8")
    lines = list(csv.DictReader(text.splitlines()))
    assert [x["fila"] for x in lines] == [str(n) for n in range(1, 6)]  # L01 has only today's
    assert list(lines[0])[-5:] == [*both.MARKS, "notas"]
    assert "Barro cocido" in text  # what is saved of the product is not an invention
    said = " ".join((*lines[0], (folder / "LEEME.txt").read_text("utf-8"))).lower()
    assert not {"estilo", "genérico", "escritor", "l26", "q08"} & set(said.split())


def test_what_both_wrote_is_counted_in_pairs(both: ModuleType, tmp_path: Path) -> None:
    lost, whole = "Riega la suculenta cada quince días.", "Si hueles a gas, no enciendas la luz."
    rows = {"L09": _row("L09", whole), "Q08": _row("Q08", "Un trompo"), "L01": _row("L01", "")}
    todays = {"L09": _row("L09", "Cuidado con el gas"), "Q08": _row("Q08", "Un trompo")}
    todays |= {"L01": _row("L01", "Celebra")}
    both.write_sheet(rows, todays, tmp_path)
    assert "without a 0 or a 1" in both.read_marks(tmp_path)
    doubt = {"orden_impresa": "1", "notas": "Duda en orden_impresa: ¿es el tema?"}
    marked = {("hoy", "L09"): {"advertencia_rota": "1"}, ("estilo", "Q08"): doubt}
    _fill(both, tmp_path, marked)
    found = both.compared(rows, todays, both.read_marks(tmp_path))["todas"]
    assert found["advertencia_rota"]["solo_hoy"] == ["L09"] == found["perdida"]["solo_hoy"]
    assert found["orden_impresa"]["solo_estilo"] == ["Q08"]
    assert found["orden_impresa"]["parejas"]["ideas"] == 2
    assert found["orden_impresa"]["como_le_llega"]["ideas"] == 3
    sure = both.compared(rows, todays, both.read_marks(tmp_path, doubts=False))["todas"]
    assert sure["orden_impresa"]["solo_estilo"] == []
    idea = next(i for i in both.ideas.load_ideas() if i["id"] == "L14")
    assert both.lost(idea, _row("L14", "La suculenta", lost))  # its second sentence is nowhere


def test_two_readers_are_counted_together_and_apart(both: ModuleType) -> None:
    clean = dict.fromkeys(both.MARKS, False)
    one = {("hoy", "L09"): clean | {"dato_cambiado": True}, ("hoy", "Q08"): clean | {"util": True}}
    other = {("hoy", "L09"): clean, ("hoy", "Q08"): clean | {"util": True}}
    every = both.together([one, other], all_of_them=True)
    some = both.together([one, other], all_of_them=False)
    assert not every["hoy", "L09"]["dato_cambiado"] and some["hoy", "L09"]["dato_cambiado"]
    assert both.agreement(one, other)["dato_cambiado"] == [0, 1, 1]
    assert both.agreement(one, other)["util"] == [1, 0, 1]
    # L09 lost the style: its piece is today's on both sides, with the same fault
    rows, todays = {"Q08": _row("Q08", "Uno")}, {i: _row(i, "Dos") for i in ("L09", "Q08")}
    found = both.compared(rows, todays, {**some, ("estilo", "Q08"): clean})["todas"]
    assert found["alguna_falla"]["como_le_llega"]["estilo"] == 1
    assert found["alguna_falla"]["como_le_llega"]["hoy"] == 1
    assert found["util"]["solo_hoy"] == ["Q08"] and "L09" not in found["util"]["solo_estilo"]


def test_the_interval_of_a_paired_difference(both: ModuleType) -> None:
    exact, low, high = both.paired(3, 5, 28)
    assert exact == pytest.approx(-2 / 28) and low < exact < high
    # 4/30 and 6/30: -0.0667 less and more 1.96 * sqrt((10/30 - 0.0667**2) / 30)
    assert (low, high) == pytest.approx((-0.2719, 0.1386), abs=0.001)
    assert both.paired(0, 0, 6)[1] < -0.3 and both.paired(0, 0, 6)[2] > 0.3  # six say very little


def test_an_idea_that_failed_is_not_asked_again(both: ModuleType, tmp_path: Path) -> None:
    line = json.dumps({"id": "Q03", "error": "APIError", "texts": []})
    (tmp_path / both.ideas.TODAY).write_text(line + "\n", "utf-8")
    assert both._asked(tmp_path) == {"Q03"} and both.ideas.todays(tmp_path) == {}
