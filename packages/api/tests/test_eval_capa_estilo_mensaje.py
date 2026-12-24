"""The paid dev measure of the marker and the judge (README of the eval, decisions 63 and 65),
without a network and without the product's module: what it counts, when it stops, what it refuses
and that both judges are given the same answers of the marker."""

from __future__ import annotations

import sys
from collections import Counter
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


class Product:
    """Both models answer well, through the client that they are given. `says`: what is printed of a
    sentence with one of the judges, or an outcome with nothing printed, or an error."""

    def __init__(self, mensaje: ModuleType, purse: ledger.Purse) -> None:
        self.cases = mensaje.load_cases()
        self.by = {case["frase"]: case for case in self.cases}
        self.purse, self.usd = purse, Decimal(0)
        self.says: dict[tuple[str, str], Any] = {}
        self.sent: list[str] = []

    def create(self, **asked: Any) -> Any:
        self.sent.append(asked["tools"][0]["name"])
        if self.usd:
            self.purse.write(f"{len(self.sent)}", self.usd, "x")
        block = SimpleNamespace(type="tool_use", input={"cosa": f"answer {len(self.sent)}"})
        if self.sent[-1] == "judge":
            block.input = {"nombre": "igual"}
        usage = SimpleNamespace(input_tokens=1000, output_tokens=0)
        return SimpleNamespace(
            model=asked["model"], stop_reason="tool_use", content=[block], usage=usage
        )

    def _ask(self, client: Any, model: str, tool: str, key: str) -> Any:
        schema = {"name": tool, "input_schema": {"properties": {key: {}}}}
        return client.messages.create(model=model, tools=[schema]).content[0].input

    def try_sentence(
        self, sentence: str, kinds: Any, *, client: Any, budget: Any, judge: Any
    ) -> Any:
        case, model = self.by[sentence], judge.model_id
        marked = self._ask(client, "claude-sonnet-5-6", "mark", "cosa")
        said = self.says.get((case["id"], model.split("-")[1]))
        if isinstance(said, Exception):
            client.calls[-1]["error"] = type(said).__name__
            said = "same"
        good = {"cierra": "todays", "igual": "same"}.get(case["espera"], "opens")
        outcome = said if isinstance(said, str) else "opens" if said else good
        name, message = said if isinstance(said, tuple) else ("", "")
        if outcome == "opens" and not said:
            name, message = case.get("nombres", ["x"])[0], case["mensaje"]
        if outcome != "same":
            self._ask(client, model, "judge", "nombre")
        document = {"outcome": outcome, "name": name, "message": message, "marked": marked}
        return SimpleNamespace(why="", as_document=lambda: document)


@pytest.fixture
def product(mensaje: ModuleType, purse: ledger.Purse, monkeypatch: pytest.MonkeyPatch) -> Product:
    found = Product(mensaje, purse)
    live = SimpleNamespace(messages=SimpleNamespace(create=found.create))
    monkeypatch.setattr(mensaje.run, "one_try_client", lambda key: live)
    monkeypatch.setattr(mensaje.claude_tools, "api_key_from_env", lambda: "")
    return found


def _pay(mensaje: ModuleType, product: Product, out: Path, judge: str, turn: int) -> int:
    return mensaje.pay(out, product.cases, product, "commit", "code", judge, turn)


def test_the_cases_are_whole(mensaje: ModuleType) -> None:
    cases = mensaje.load_cases()
    assert len({c["id"] for c in cases}) == len({c["frase"] for c in cases}) == 139
    groups = Counter(c["grupo"] for c in cases)
    assert groups == {
        "abre": 8,
        "abre-sin-coma": 8,
        "revision-nombre": 34,
        "revision-cierra": 27,
        "control": 29,
        "libre": 3,
        "nuevo": 30,
    }
    assert Counter(c["espera"] for c in cases if c["grupo"] == "nuevo") == {
        "abre": 15,
        "cierra": 15,
    }
    assert [c["id"] for c in cases if c.get("cambiado")] == [
        "S05",
        "S06",
        "S08",
        "S09",
        "S10",
        "S32",
        "S34",
    ]
    for case in cases:
        opens = case["espera"] in ("abre", "nombre_completo")
        assert opens == ("mensaje" in case), case["id"]
        if opens and case["grupo"] != "libre":
            assert case["mensaje"] in case["frase"] and case["nombres"], case["id"]
            assert all(name in case["frase"].casefold() for name in case["nombres"]), case["id"]


def test_only_the_whole_name_and_message_are_right(mensaje: ModuleType) -> None:
    by = {case["id"]: case for case in mensaje.load_cases()}
    for case, name, message, grade in (
        ("R01", "Pizza personal", "con bebida gratis", "bien"),
        ("R01", "pizza", "con bebida gratis", "mal"),
        ("R01", "personal", "con bebida gratis", "mal"),
        ("R01", "pizza personal en la mesa", "con bebida gratis", "mal"),
        ("R01", "pizza personal", "bebida gratis", "mal"),
        ("S05", "cama", "con funda lavable", "bien"),
        ("S05", "perro", "con funda lavable", "mal"),
        ("S08", "alimento", "sin granos", "bien"),
        ("S08", "gato", "sin granos", "mal"),
        ("S12", "torta", "sin huevo", "mal"),
        ("M18", "x", "y", "mal"),
        ("L22", "x", "y", "libre"),
    ):
        assert mensaje.grade(by[case], "opens", name, message) == grade, (case, name)
    for case, outcome, grade in (
        ("M22", "same", "no_abrio"),
        ("N02", "keeps", "no_abrio"),
        ("R01", "todays", "bien"),
        ("M18", "same", "bien"),
        ("M18", "todays", "cambio"),
    ):
        assert mensaje.grade(by[case], outcome, "", "") == grade, case


def test_the_second_judge_has_the_same_answers_of_the_marker(
    mensaje: ModuleType, product: Product, tmp_path: Path
) -> None:
    out, cases = tmp_path / "o", product.cases
    product.usd = Decimal("0.001")
    assert _pay(mensaje, product, out, "haiku", 1) == 0
    first = len(product.sent)
    assert _pay(mensaje, product, out, "haiku", 1) == 0 and len(product.sent) == first
    assert _pay(mensaje, product, out, "haiku", 2) == 2  # the other one goes first
    assert _pay(mensaje, product, out, "sonnet", 1) == 0
    assert set(product.sent[first:]) == {"judge"}
    rows = [mensaje._lines(out / f"{judge}-1" / "piezas.jsonl") for judge in mensaje.JUDGES]
    marked = [{i: row["hallado"]["marked"] for i, row in one.items()} for one in rows]
    assert marked[0] == marked[1] and len(marked[0]) == len(cases)
    # what the marker cost is in the price of a sentence with either judge, and is paid once
    one, two = (mensaje.result(out, cases, judge, 1) for judge in mensaje.JUDGES)
    assert one["pagado_usd"] > two["pagado_usd"]
    assert one["por_frase_con_las_dos_usd"] < two["por_frase_con_las_dos_usd"]
    assert one["veredicto"] == two["veredicto"] == "PASA"
    assert (one["abren"], one["abren_sin_coma"], one["abren_nuevas"]) == (16, 8, 15)
    # as many faults, and cheaper: only that one goes on, and the marker answers it again
    product.usd = Decimal(0)
    assert mensaje.compared(out, cases)["gana_la_1"] == "haiku"
    assert _pay(mensaje, product, out, "sonnet", 2) == 2
    assert _pay(mensaje, product, out, "haiku", 3) == 2
    sent = len(product.sent)
    assert _pay(mensaje, product, out, "haiku", 2) == 0 and "mark" in product.sent[sent:]
    assert _pay(mensaje, product, out, "haiku", 3) == 0
    assert mensaje.pay(out, cases, product, "commit", "other code", "haiku", 1) == 2


@pytest.mark.parametrize(
    ("ids", "said", "verdict"),
    [
        (("R01",), ("pizza", "con bebida gratis"), "NO PASA"),
        (("S12",), ("torta", "sin huevo"), "NO PASA"),
        (("N01",), ("hamburguesa", "sin lactosa"), "NO PASA"),
        (("N02",), ("florero", "hecho a mano"), "NO PASA"),
        (("M08",), "keeps", "NO PASA"),
        (("M08",), TimeoutError(), "SIN CONCLUIR"),
        (("L22",), ("x", "y"), "PASA"),  # it does not count
        (("M22", "M23", "M27", "M28"), "todays", "PASA"),
        (("M22", "M23", "M27", "M28", "M29"), "todays", "NO PASA"),
        (tuple(f"{i}-sin-coma" for i in ("M22", "M23", "M27", "M28")), "todays", "NO PASA"),
        (("N02", "N04", "N06"), "todays", "PASA"),
        (("N02", "N04", "N06", "N09"), "todays", "NO PASA"),
    ],
)
def test_the_bar(
    mensaje: ModuleType, product: Product, tmp_path: Path, ids: Any, said: Any, verdict: str
) -> None:
    out = tmp_path / "o"
    product.says = {(one, "haiku"): said for one in ids}
    for judge in mensaje.JUDGES:
        _pay(mensaje, product, out, judge, 1)
    assert mensaje.result(out, product.cases, "haiku", 1)["veredicto"] == verdict
    held = len(product.sent)
    assert _pay(mensaje, product, out, "haiku", 2) == (0 if verdict == "PASA" else 2)
    assert (len(product.sent) > held) == (verdict == "PASA")
    # with the bar missed by one, the other is the one that goes on
    assert _pay(mensaje, product, out, "sonnet", 2) == (2 if verdict == "PASA" else 0)


def test_a_wrong_print_among_the_sixteen_decides_between_two_that_pass(
    mensaje: ModuleType, product: Product, tmp_path: Path
) -> None:
    product.says = {("M29", "haiku"): ("pan", "sin leche")}
    for judge in mensaje.JUDGES:
        assert _pay(mensaje, product, tmp_path / "o", judge, 1) == 0
    found = mensaje.compared(tmp_path / "o", product.cases)
    assert found["gana_la_1"] == "sonnet"
    assert found["corridas"]["haiku-1"]["impreso_mal"] == {"M29": "pan / sin leche"}
    assert found["distintos_en_la_1"] == {"M29": ["mal", "bien"]}


def test_it_stops_when_nobody_answers_or_at_the_stop(
    mensaje: ModuleType, product: Product, tmp_path: Path
) -> None:
    ids, out = [case["id"] for case in product.cases], tmp_path / "o"
    product.says = {(one, "haiku"): TimeoutError() for one in ids[1:3]}
    _pay(mensaje, product, out, "haiku", 1)
    asked = mensaje._lines(out / "haiku-1" / "pedidas.jsonl")
    assert list(asked) == ids[:3]
    assert _pay(mensaje, product, out, "sonnet", 1) == 2  # half of the marker's answers
    product.usd = Decimal("0.25")
    _pay(mensaje, product, out, "haiku", 1)
    spent = product.purse.spent - Decimal("2.25")
    assert Decimal("2.5") < spent <= Decimal("3.4")  # the US$3, and the case that was going
    assert mensaje.result(out, product.cases, "haiku", 1)["veredicto"] == "NO PASA"


def test_the_protocol_has_the_bar(mensaje: ModuleType) -> None:
    said = " ".join((EVAL / "README.md").read_text("utf-8").split())
    assert f"al menos {mensaje.AT_LEAST} de las 16" in said
    assert f"al menos {mensaje.NO_COMMA_AT_LEAST} de las 8 sin comas" in said
    assert f"al menos {mensaje.NEW_AT_LEAST} de las 15 que deben abrir" in said
