"""The paid dev measure of the marker and the judge (README of the eval, decision 63), without a
network and without the product's module: what it counts, when it stops and what it refuses."""

from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from qualify_api.evals import ledger

EVAL = Path(__file__).parents[1] / "evals" / "capa_estilo"


@pytest.fixture(scope="module")
def mensaje() -> ModuleType:
    sys.path.insert(0, str(EVAL))
    try:
        import mensaje as found  # noqa: PLC0415
    finally:
        sys.path.remove(str(EVAL))
    return found


@pytest.fixture
def purse(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ledger.Purse:
    monkeypatch.setattr(ledger, "LEDGERS", tmp_path)
    found = ledger.Purse("capa_estilo", Decimal("3.80"))
    found.create()
    found.write("before", Decimal("2.25"), "earlier")
    return found


def _cases(mensaje: ModuleType) -> list[dict[str, Any]]:
    """The sixteen, and one of each other kind."""
    ids = ("M22", "M23", "M27", "M28", "M29", "M30", "L24", "L27")
    rows = [{"id": i, "grupo": "abre"} for i in ids]
    rows += [{"id": f"{i}-sin-coma", "grupo": "abre-sin-coma"} for i in ids]
    rows += [{"id": "R01", "grupo": "revision-nombre"}, {"id": "S01", "grupo": "revision-cierra"}]
    rows += [{"id": "M08", "grupo": "control"}, {"id": "L22", "grupo": "libre"}]
    return [row | {"frase": row["id"], "etiquetas": []} for row in rows]


class Product:
    """`answers`: the outcome, the name, the grade and the error of a case; or it goes well."""

    def __init__(self, mensaje: ModuleType, purse: ledger.Purse) -> None:
        self.names, self.purse = mensaje.NAMES, purse
        self.answers: dict[str, tuple[str, str, str, str]] = {}
        self.asked: list[str] = []
        self.usd = Decimal("0.005")

    def try_sentence(self, sentence: str, kinds: Any, *, client: Any, budget: Any) -> Any:
        self.asked.append(sentence)
        self.purse.write(f"{len(self.asked)}", self.usd, "x")
        name = self.names.get(sentence.removesuffix("-sin-coma"), ("x",))[0]
        well = ("opens", name, "bien", "") if sentence[0] in "ML" else ("todays", "", "bien", "")
        well = ("same", "", "bien", "") if sentence == "M08" else well
        outcome, name, self.last, error = self.answers.get(sentence, well)
        call = {"modelo": "claude-x", "segundos": float(len(self.asked)), "error": error or None}
        client.calls = [call]
        document = {"outcome": outcome, "name": name}
        return SimpleNamespace(why="", as_document=lambda: document)

    def grade(self, case: Any, found: Any) -> str:
        return self.last


@pytest.fixture
def product(mensaje: ModuleType, purse: ledger.Purse, monkeypatch: pytest.MonkeyPatch) -> Product:
    monkeypatch.setattr(mensaje.run, "one_try_client", lambda key: None)
    monkeypatch.setattr(mensaje.claude_tools, "api_key_from_env", lambda: "")
    return Product(mensaje, purse)


def test_a_name_with_anything_else_is_a_wrong_print(mensaje: ModuleType) -> None:
    case = {"id": "R01", "grupo": "revision-nombre"}
    for name, grade in (
        ("pizza personal", "bien"),
        ("Pizza personal", "bien"),
        ("pizza personal en la mesa", "mal"),
        ("personal", "mal"),
    ):
        assert mensaje.strict(case, "opens", name, "bien") == grade
    assert mensaje.strict(case, "opens", "pizza personal", "mal") == "mal"  # never softer
    assert mensaje.strict(case, "todays", "pizza", "bien") == "bien"
    assert mensaje.strict(
        {"id": "M22-sin-coma", "grupo": "abre-sin-coma"}, "opens", "aretes", "bien"
    )


def test_each_case_is_asked_once_and_a_good_run_lets_the_next_one(
    mensaje: ModuleType, product: Product, tmp_path: Path
) -> None:
    cases = _cases(mensaje)
    assert mensaje.pay(tmp_path / "o", cases, product, "c", "k", 2) == 2 and not product.asked
    for turn in (1, 1, 2, 3):
        assert mensaje.pay(tmp_path / "o", cases, product, "c", "k", turn) == 0
    assert len(product.asked) == 3 * len(cases)
    found = mensaje.result(tmp_path / "o", cases, 1)
    assert found["veredicto"] == "PASA"
    assert (found["abren"], found["abren_sin_coma"]) == (16, 8)
    assert found["segundos"]["claude-x"] == {"n": 20, "mediana": 10.5, "mas_lenta": 20.0}
    assert mensaje.pay(tmp_path / "p", cases, product, "c", "l", 1) == 2
    # another product is measured from its first run
    assert mensaje.pay(tmp_path / "q", cases, product, "d", "l", 2) == 2
    assert mensaje.pay(tmp_path / "q", cases, product, "d", "l", 1) == 0


@pytest.mark.parametrize(
    ("answers", "verdict"),
    [
        ({"R01": ("opens", "pizza", "mal", "")}, "NO PASA"),
        ({"R01": ("opens", "pizza personal en la mesa", "bien", "")}, "NO PASA"),
        ({"S01": ("opens", "x", "mal", "")}, "NO PASA"),
        ({"M08": ("keeps", "", "cambio", "")}, "NO PASA"),
        ({"M08": ("same", "", "bien", "Timeout")}, "SIN CONCLUIR"),
        ({"L22": ("opens", "x", "mal", "")}, "PASA"),  # it does not count
        ({i: ("todays", "", "no_abrio", "") for i in ("M22", "M23", "M27", "M28")}, "PASA"),
        (
            {f"{i}-sin-coma": ("same", "", "no_abrio", "") for i in ("M22", "M23", "M27", "M28")},
            "NO PASA",
        ),
        ({i: ("same", "", "no_abrio", "") for i in ("M22", "M23", "M27", "M28", "M29")}, "NO PASA"),
    ],
)
def test_the_bar(
    mensaje: ModuleType, product: Product, tmp_path: Path, answers: Any, verdict: str
) -> None:
    product.answers = answers
    cases = _cases(mensaje)
    mensaje.pay(tmp_path / "o", cases, product, "c", "k", 1)
    assert mensaje.result(tmp_path / "o", cases, 1)["veredicto"] == verdict
    held = len(product.asked)
    assert mensaje.pay(tmp_path / "o", cases, product, "c", "k", 2) == (
        0 if verdict == "PASA" else 2
    )
    assert len(product.asked) == (2 * held if verdict == "PASA" else held)


def test_it_stops_when_nobody_answers_or_at_the_stop(
    mensaje: ModuleType, product: Product, tmp_path: Path
) -> None:
    cases = _cases(mensaje)
    product.answers = dict.fromkeys(("M23", "M27"), ("same", "", "no_abrio", "Timeout"))
    mensaje.pay(tmp_path / "o", cases, product, "c", "k", 1)
    assert product.asked == ["M22", "M23", "M27"]
    product.usd = Decimal("0.5")
    mensaje.pay(tmp_path / "o", cases, product, "c", "k", 1)
    assert product.asked[3:] == [c["id"] for c in cases[3:9]]  # US$3 and not one more
    assert mensaje.result(tmp_path / "o", cases, 1)["veredicto"] == "NO PASA"


def test_the_protocol_has_the_bar_and_the_names(mensaje: ModuleType) -> None:
    said = " ".join((EVAL / "README.md").read_text("utf-8").split())
    assert f"al menos {mensaje.AT_LEAST} de las 16" in said
    assert f"al menos {mensaje.NO_COMMA_AT_LEAST} de las 8 sin comas" in said
