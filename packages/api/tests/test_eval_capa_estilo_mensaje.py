"""The paid dev measure of the marker and the judge (README of the eval, decision 67), without a
network and without the product's module: what it counts, when it stops and what it refuses."""

from __future__ import annotations

import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from qualify_api.evals import ledger

#: far from each other: two in a row stop a run
FAILED = ("R02", "R09", "R16", "S02", "S11", "S20", "M10", "N01")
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
    sentence in a run, or in all of them, or an outcome with nothing printed, or an error."""

    def __init__(self, mensaje: ModuleType, purse: ledger.Purse) -> None:
        self.cases = mensaje.load_cases()
        self.by = {case["frase"]: case for case in self.cases}
        self.purse, self.usd = purse, Decimal(0)
        self.says: dict[Any, Any] = {}
        self.turn, self.judge = 1, "claude-sonnet-5-6"
        self.marks: dict[str, tuple[Any, Any]] = {}
        self.why: dict[str, str] = {}
        self.sent: list[str] = []

    def create(self, **asked: Any) -> Any:
        self.sent.append(asked["tools"][0]["name"])
        usage = SimpleNamespace(input_tokens=1000, output_tokens=0)
        block = SimpleNamespace(type="tool_use", input=asked["says"])
        return SimpleNamespace(
            model=asked["model"], stop_reason="tool_use", content=[block], usage=usage
        )

    def _ask(self, client: Any, model: str, tool: str, says: Any) -> Any:
        given = client.messages.create(model=model, tools=[{"name": tool}], says=says)
        return given.content[0].input

    def try_sentence(self, sentence: str, kinds: Any, *, client: Any, budget: Any) -> Any:
        case = self.by[sentence]
        good = {"cosa": case.get("nombres", [""])[0], "mensaje": case.get("mensaje", "")}
        pair = self.marks.get(case["id"], (good, good))
        first, second = (
            self._ask(client, "claude-sonnet-5-6", "marcar_mensaje", one) for one in pair
        )
        said = self.says.get((case["id"], self.turn), self.says.get(case["id"]))
        if first != second:
            said = "same"
        if isinstance(said, Exception):
            client.calls[-1]["error"] = type(said).__name__
            said = "same"
        right = {"cierra": "todays", "igual": "same"}.get(case["espera"], "opens")
        outcome = said if isinstance(said, str) else "opens" if said else right
        name, message = said if isinstance(said, tuple) else ("", "")
        if outcome == "opens" and not said:
            name, message = case.get("nombres", ["x"])[0], case["mensaje"]
        verdict = {}
        if outcome != "same":
            verdict = self._ask(client, self.judge, "juzgar_mensaje", {"mensaje": outcome})
        if self.usd:
            self.purse.write(f"{case['id']} {len(self.sent)}", self.usd, "x")
            budget.spent_usd += self.usd
        document = {"outcome": outcome, "name": name, "message": message, "verdict": verdict}
        why = self.why.get(case["id"], "")
        return SimpleNamespace(why=why, as_document=lambda: document | {"why": "x", "m": first})


@pytest.fixture
def product(mensaje: ModuleType, purse: ledger.Purse, monkeypatch: pytest.MonkeyPatch) -> Product:
    found = Product(mensaje, purse)
    live = SimpleNamespace(messages=SimpleNamespace(create=found.create))
    monkeypatch.setattr(mensaje.run, "one_try_client", lambda key: live)
    monkeypatch.setattr(mensaje.claude_tools, "api_key_from_env", lambda: "")
    return found


def _pay(mensaje: ModuleType, product: Product, out: Path, turn: int) -> int:
    product.turn = turn
    return mensaje.pay(out, product.cases, product, "commit", "code", turn)


def test_the_cases_are_whole(mensaje: ModuleType) -> None:
    cases = mensaje.load_cases()
    assert len({c["id"] for c in cases}) == len({c["frase"] for c in cases}) == 155
    groups = Counter(c["grupo"] for c in cases)
    assert groups == {
        "abre": 8,
        "abre-sin-coma": 8,
        "revision-nombre": 34,
        "revision-cierra": 27,
        "control": 29,
        "libre": 3,
        "nuevo": 30,
        "negocio": 16,
    }
    assert Counter(c["espera"] for c in cases if c["grupo"] == "nuevo") == {
        "abre": 15,
        "nombre_completo": 1,
        "cierra": 14,
    }
    assert [c["id"] for c in cases if c.get("cambiado")] == [
        "S05",
        "S06",
        "S08",
        "S09",
        "S10",
        "S32",
        "S34",
        "N28",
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
        ("N28", "masaje de espalda para mayores de edad", "solo con reserva", "bien"),
        ("N28", "masaje de espalda", "solo con reserva", "mal"),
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


def test_three_whole_runs_where_both_models_answer_again(
    mensaje: ModuleType, product: Product, tmp_path: Path
) -> None:
    out, cases = tmp_path / "o", product.cases
    assert _pay(mensaje, product, out, 2) == 2 and not product.sent
    product.usd = Decimal("0.001")
    assert _pay(mensaje, product, out, 1) == 0
    each = len(product.sent)
    assert _pay(mensaje, product, out, 1) == 0 and len(product.sent) == each  # nothing twice
    product.usd = Decimal(0)
    assert mensaje.whole(out, cases)["veredicto"] == "INCOMPLETA"
    assert _pay(mensaje, product, out, 3) == 2
    for turn in (2, 3):
        assert _pay(mensaje, product, out, turn) == 0
    assert Counter(product.sent) == {k: 3 * n for k, n in Counter(product.sent[:each]).items()}
    assert set(product.sent) == {"marcar_mensaje", "juzgar_mensaje"}
    found = mensaje.whole(out, cases)
    assert found["veredicto"] == "PASA" and found["cambian_entre_corridas"] == []
    one = found["corridas"][1]
    assert (one["abren"], one["abren_sin_coma"], one["abren_nuevas"]) == (16, 8, 15)
    assert one["abren_negocio"] == 8 and one["marcadores"]["distintas"] == []
    assert one["pagado_usd"] == pytest.approx(len(cases) * 0.001)
    assert one["por_frase_con_juez_usd"] == pytest.approx(0.006)  # three calls of 1,000 tokens
    assert mensaje.pay(out, cases, product, "commit", "other code", 1) == 2


@pytest.mark.parametrize(
    ("ids", "said", "verdict"),
    [
        (("R01",), ("pizza", "con bebida gratis"), "NO PASA"),
        (("S12",), ("torta", "sin huevo"), "NO PASA"),
        (("N01",), ("hamburguesa", "sin lactosa"), "NO PASA"),
        (("N02",), ("florero", "hecho a mano"), "NO PASA"),
        (("M29",), ("pan", "sin leche"), "NO PASA"),  # also among the sixteen
        (("M08",), "keeps", "NO PASA"),
        (("M08",), TimeoutError(), "PASA"),  # nothing changes: it is what the owner gets
        (FAILED[:7], TimeoutError(), "PASA"),
        (FAILED, TimeoutError(), "SIN CONCLUIR"),
        (("L22",), ("x", "y"), "PASA"),  # it does not count
        (("M22", "M23", "M27", "M28"), "todays", "PASA"),
        (("M22", "M23", "M27", "M28", "M29"), "todays", "NO PASA"),
        (tuple(f"{i}-sin-coma" for i in ("M22", "M23", "M27", "M28")), "todays", "NO PASA"),
    ],
)
def test_the_bar_of_each_run(
    mensaje: ModuleType, product: Product, tmp_path: Path, ids: Any, said: Any, verdict: str
) -> None:
    out = tmp_path / "o"
    product.says = dict.fromkeys(ids, said)
    _pay(mensaje, product, out, 1)
    assert mensaje.result(out, product.cases, 1)["veredicto"] == verdict
    held = len(product.sent)
    assert _pay(mensaje, product, out, 2) == (0 if verdict == "PASA" else 2)
    assert (len(product.sent) > held) == (verdict == "PASA")
    whole = mensaje.whole(out, product.cases)["veredicto"]
    assert whole == ("INCOMPLETA" if verdict == "PASA" else verdict)


@pytest.mark.parametrize(
    ("group", "closed", "paid", "verdict"),
    [
        ("nuevo", (4, 3, 2), 3, "PASA"),  # 11, 12 and 13: 12 on average, with one run under it
        ("nuevo", (4, 3, 3), 3, "NO PASA"),
        ("nuevo", (9, 0, 0), 3, "PASA"),
        ("nuevo", (10, 0, 0), 1, "NO PASA"),  # the other two cannot make up for it
        ("nuevo", (5, 5, 0), 2, "NO PASA"),
        ("negocio", (3, 2, 1), 3, "PASA"),
        ("negocio", (3, 2, 2), 3, "NO PASA"),
        ("negocio", (7, 0, 0), 1, "NO PASA"),
    ],
)
def test_the_averages(
    mensaje: ModuleType,
    product: Product,
    tmp_path: Path,
    group: str,
    closed: tuple[int, ...],
    paid: int,
    verdict: str,
) -> None:
    mine = [c["id"] for c in product.cases if c["grupo"] == group and c["espera"] == "abre"]
    product.says = {(i, n): "todays" for n, some in enumerate(closed, 1) for i in mine[:some]}
    given = [_pay(mensaje, product, tmp_path / "o", turn) for turn in (1, 2, 3)]
    assert given == [0] * paid + [2] * (3 - paid)
    assert mensaje.whole(tmp_path / "o", product.cases)["veredicto"] == verdict


def test_what_two_different_answers_of_the_marker_cost(
    mensaje: ModuleType, product: Product, tmp_path: Path
) -> None:
    by = {case["id"]: case for case in product.cases}
    good = {"cosa": "Helecho", "mensaje": by["P15"]["mensaje"] + "."}
    none = {"mixta": False, "cosa": "", "mensaje": ""}
    whole = {"cosa": "torta", "mensaje": by["P16"]["mensaje"]}
    product.marks = {
        "P15": (good, none),
        "P16": (whole, none),  # neither is good: it does not cost a sentence
        "S30": (by["S30"]["marca"], none),
        "P14": (dict(good, cosa="Licuadora", mensaje="la reparamos en dos días"),) * 2,
    }
    assert _pay(mensaje, product, tmp_path / "o", 1) == 0
    found = mensaje.result(tmp_path / "o", product.cases, 1)
    marks = found["marcadores"]
    assert marks["frases_con_dos_respuestas"] == len(product.cases)
    assert marks["distintas"] == marks["una_ve_mensaje_y_la_otra_no"] == ["S30", "P15", "P16"]
    assert marks["no_abrieron_con_una_buena"] == ["P15"]
    assert marks["distintas_que_debian_cerrar"] == ["S30"]
    assert found["abren_negocio"] == 6


def test_the_judge_alone_gets_the_message_already_marked(
    mensaje: ModuleType, product: Product, tmp_path: Path
) -> None:
    out, cases = tmp_path / "o", product.cases
    product.says = {"S30": ("pan redondo", "los lunes compramos la harina")}
    assert _pay(mensaje, product, out, 0) == 0
    assert product.sent == ["juzgar_mensaje"] * 60  # the marker is never paid
    found = mensaje.alone(out, cases)
    assert (found["se_imprimen"], found["de"]) == (5, 60)
    assert list(found["casos"]) == ["S28", "S29", "S30", "S31", *(f"P0{n}" for n in range(1, 9))]
    assert found["casos"]["S30"]["mensaje_es"] == {"opens": 5}
    assert mensaje._lines(out / "solo-juez" / "piezas.jsonl")["S30#1"]["hallado"]["m"] == {
        "mixta": True,
        "cosa": "pan redondo",
        "mensaje": "los lunes compramos la harina",
    }
    # it is no run: the first one is still to be paid for, and does not depend on it
    assert mensaje.whole(out, cases)["corridas"] == {}
    product.says = {}
    assert _pay(mensaje, product, out, 1) == 0


def test_it_stops_when_nobody_answers_or_at_the_stop(
    mensaje: ModuleType, product: Product, tmp_path: Path
) -> None:
    ids, out = [case["id"] for case in product.cases], tmp_path / "o"
    product.says = dict.fromkeys(ids, TimeoutError())
    assert _pay(mensaje, product, out, 1) == 1
    asked = mensaje._lines(out / "corrida-1" / "pedidas.jsonl")
    assert list(asked) == ids[: len(asked)] and len(asked) <= 1 + mensaje.AT_ONCE
    # what was going is written too
    assert mensaje._lines(out / "corrida-1" / "piezas.jsonl").keys() == asked.keys()
    product.says = {}
    product.usd = Decimal("0.25")
    _pay(mensaje, product, out, 1)
    spent = product.purse.spent - Decimal("2.25")
    assert Decimal("2") < spent <= Decimal("3.8")  # the US$3, and those that were going
    assert mensaje.result(out, product.cases, 1)["veredicto"] == "INCOMPLETA"
    assert _pay(mensaje, product, out, 2) == 2


def test_a_sentence_with_a_call_that_failed_is_what_the_owner_gets(
    mensaje: ModuleType, product: Product, tmp_path: Path
) -> None:
    product.says = {"P09": TimeoutError(), "S30": TimeoutError()}
    assert _pay(mensaje, product, tmp_path / "o", 1) == 0
    found = mensaje.result(tmp_path / "o", product.cases, 1)
    assert found["con_una_llamada_que_fallo"] == dict.fromkeys(("S30", "P09"), "TimeoutError")
    assert found["no_abrieron_por_una_falla"] == ["P09"] and found["abren_negocio"] == 7
    assert found["sin_respuesta"] == [] and found["veredicto"] == "PASA"


def test_an_inconclusive_run_is_repeated_once(
    mensaje: ModuleType, product: Product, tmp_path: Path
) -> None:
    out, cases = tmp_path / "o", product.cases

    def again(turn: int) -> int:
        product.turn = turn
        return mensaje.pay(out, cases, product, "commit", "code", turn, again=True)

    assert again(1) == 2  # there is nothing to repeat
    product.says = dict.fromkeys(FAILED, TimeoutError())
    assert _pay(mensaje, product, out, 1) == 0 and _pay(mensaje, product, out, 2) == 2
    product.says = {}
    assert again(1) == 0
    found = mensaje.whole(out, cases)
    assert found["repetidas"] == [1] and found["corridas"][1]["veredicto"] == "PASA"
    sent = len(product.sent)
    assert again(1) == 0 and _pay(mensaje, product, out, 1) == 2 and len(product.sent) == sent
    assert _pay(mensaje, product, out, 2) == 0
    assert again(2) == 2  # it passed: it is not repeated


def test_what_the_money_of_the_exam_did_not_reach_is_no_answer(
    mensaje: ModuleType, product: Product, tmp_path: Path
) -> None:
    product.why = {"S30": "judge: BudgetExhausted"}
    assert _pay(mensaje, product, tmp_path / "o", 1) == 0
    found = mensaje.result(tmp_path / "o", product.cases, 1)
    assert (found["veredicto"], found["sin_respuesta"]) == ("SIN CONCLUIR", ["S30"])


def test_it_stops_when_the_product_asks_another_model(
    mensaje: ModuleType, product: Product, tmp_path: Path
) -> None:
    product.judge = "claude-haiku-5-5"
    assert _pay(mensaje, product, tmp_path / "o", 1) == 1
    assert product.sent == ["marcar_mensaje", "marcar_mensaje", "juzgar_mensaje"]


def test_the_protocol_has_the_bar(mensaje: ModuleType) -> None:
    said = " ".join((EVAL / "README.md").read_text("utf-8").split())
    assert f"al menos {mensaje.AT_LEAST} de las 16" in said
    assert f"al menos {mensaje.NO_COMMA_AT_LEAST} de las 8 sin comas" in said
    assert f"al menos {mensaje.NEW_AT_LEAST} de las {mensaje.NEW_OPEN} que deben abrir" in said
    assert f"en promedio, al menos {mensaje.NEW_AT_LEAST} de las {mensaje.NEW_OPEN} nuevas" in said
    assert f"en promedio, al menos {mensaje.DOES_AT_LEAST} de las {mensaje.DOES_OPEN}" in said
