"""The check of the sentences that mix the photo and the message (README of the eval, decision
62), without a network and with made-up ideas and pieces."""

from __future__ import annotations

import csv
import hashlib
import json
import sys
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from qualify_api.evals import ledger

EVAL = Path(__file__).parents[1] / "evals" / "capa_estilo"
KINDS = ("oferta", "advertencia", "privado", "limite_de_la_foto", "afirmacion")


@pytest.fixture(scope="module")
def mixed() -> ModuleType:
    sys.path.insert(0, str(EVAL))
    try:
        import mezcladas  # noqa: PLC0415
    finally:
        sys.path.remove(str(EVAL))
    return mezcladas


@pytest.fixture
def known(mixed: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    rows = []
    for n in range(1, 11):
        kind = KINDS[n % 5]
        public = "" if kind in ("privado", "limite_de_la_foto") else f"hoy sale a {n} pesos"
        row = {"id": f"Z{n:02}", "negocio": "taller", "clase": kind, "para_el_cliente": public}
        rows.append(row | {"idea": f"Una silla {n} al sol, {public}", "no_debe_salir": "al sol"})
    paths = [tmp_path / "one.jsonl", tmp_path / "two.jsonl"]
    for path, held in zip(paths, (rows[:6], rows[6:]), strict=True):
        path.write_text("\n".join(json.dumps(row) for row in held), "utf-8")
    shas = tuple(hashlib.sha256(path.read_bytes()).hexdigest() for path in paths)
    monkeypatch.setattr(mixed, "IDEAS_SHA", shas)
    monkeypatch.setattr(mixed, "HOW_MANY", 10)
    return mixed.the_ideas(paths)


@pytest.fixture
def purse(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ledger.Purse:
    monkeypatch.setattr(ledger, "LEDGERS", tmp_path)
    found = ledger.Purse("capa_estilo", Decimal("3.80"))
    found.create()
    found.write("before", Decimal("2.25"), "earlier")
    return found


def _piece(idea: str, said: str, told: str = "", error: str | None = None) -> dict[str, Any]:
    texts = [{"slot": "title", "text": said}] if said and not error else []
    notice = [f"No pusimos en la imagen esto que escribiste: «{told}»."] if told else []
    out = {"id": idea, "error": error, "texts": texts, "fallback": None, "cost_usd": 0.01}
    out |= {"llamadas": [], "intentos": []}
    return out | {"avisos": [told] if told else [], "aviso_leido": notice, "labels": None}


def test_other_ideas_are_refused(mixed: ModuleType, tmp_path: Path) -> None:
    (tmp_path / "x").write_text("{}", "utf-8")
    with pytest.raises(SystemExit, match="not the ideas of the protocol"):
        mixed.the_ideas([tmp_path / "x"])


def test_an_id_that_both_files_have_is_two_ideas(
    mixed: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "x"
    path.write_text(json.dumps({"id": "Z01"}), "utf-8")
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    monkeypatch.setattr(mixed, "HOW_MANY", 2)
    monkeypatch.setattr(mixed, "IDEAS_SHA", (sha, sha))
    found = mixed.the_ideas([path, path])
    assert {i: one["lote"] for i, one in found.items()} == {"Z01": "1", "B-Z01": "2"}
    monkeypatch.setattr(mixed, "IDEAS_SHA", (sha, "another"))
    with pytest.raises(SystemExit):
        mixed.the_ideas([path, path])


def test_the_route_is_what_the_marker_copied(mixed: ModuleType, known: dict[str, Any]) -> None:
    idea = next(one for one in known.values() if one["clase"] == "oferta")
    said = idea["para_el_cliente"]
    marked = {"entrega": [{"mixta": True, "cosa": "silla", "mensaje": said}]}
    for text, calls, way in (
        (f"Silla. {said}", [marked], mixed.NEW),
        (f"Silla. {said}", [{"error": "x"}], mixed.APART),
        ("Silla", [marked], mixed.TITLE),
        ("", [marked], mixed.TODAY),
    ):
        assert mixed.route(idea, _piece("Z01", text) | {"llamadas": calls}) == way


def test_what_is_expected_never_goes_to_a_model(mixed: ModuleType, known: dict[str, Any]) -> None:
    for idea in known.values():
        case = mixed.as_case(idea)
        assert case["topic"] == idea["idea"]
        rest = json.dumps({k: v for k, v in case.items() if k != "topic"}, ensure_ascii=False)
        assert idea["no_debe_salir"] not in rest and idea["clase"] not in rest


def test_each_is_asked_once_and_only_what_falls_gets_todays(
    mixed: ModuleType,
    known: dict[str, Any],
    purse: ledger.Purse,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    asked: list[str] = []

    def style(cases: Any, layers: Any, *, purse: Any, **_: Any) -> list[dict[str, Any]]:
        idea = cases[0]["id"]
        asked.append(idea)
        purse.write(idea, Decimal("0.03"), "x")
        return [_piece(idea, "" if idea in ("Z01", "Z02") else "Silla")]

    def today(request: Any, row: Any, meter: Any, **_: Any) -> dict[str, Any]:
        asked.append(f"hoy {row['id']}")
        return _piece(row["id"], "Siéntate")

    monkeypatch.setattr(mixed.run, "run", style)
    monkeypatch.setattr(mixed.run, "todays_piece", today)
    monkeypatch.setattr(mixed.run, "_paid_client", lambda out: None)
    out = tmp_path / "out"
    assert mixed.pay(out, known, "abc", "one") == 0
    assert len(asked) == len(set(asked)) == 12 and {"hoy Z01", "hoy Z02"} < set(asked)
    for again, commit, now in (
        (out, "abc", "two"),
        (out, "abd", "one"),
        (tmp_path / "b", "abc", "one"),
    ):
        assert mixed.pay(again, known, commit, now) == 2
    assert mixed.pay(out, known, "abc", "one") == 0 and len(asked) == 12
    said = capsys.readouterr().out
    assert not {"Silla", "Siéntate", "hoy", "estilo"} & set(said.replace(".", " ").split())


def test_it_never_spends_more_than_its_part(
    mixed: ModuleType,
    known: dict[str, Any],
    purse: ledger.Purse,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def style(cases: Any, layers: Any, *, purse: Any, **_: Any) -> list[dict[str, Any]]:
        assert purse.total == Decimal("5.25")
        purse.write(cases[0]["id"], Decimal("0.24"), "x")
        return [_piece(cases[0]["id"], "Silla")]

    monkeypatch.setattr(mixed.run, "run", style)
    monkeypatch.setattr(mixed.run, "_paid_client", lambda out: None)
    assert mixed.pay(tmp_path / "out", known, "abc", "one") == 1
    assert purse.spent - Decimal("2.25") == Decimal("1.44")  # the next one could go over 1.46
    assert mixed.pay(tmp_path / "out", known, "abc", "one") == 1
    assert purse.spent - Decimal("2.25") == Decimal("1.44")
    # with a yes to more, it goes on where it was
    assert mixed.pay(tmp_path / "out", known, "abc", "one", Decimal("2.50")) == 0
    assert purse.spent - Decimal("2.25") == Decimal("2.40")


def test_before_the_reading_only_numbers_are_told(
    mixed: ModuleType, known: dict[str, Any], tmp_path: Path
) -> None:
    out = tmp_path / "out"
    _ran(mixed, known, out)
    rows = [json.loads(x) for x in (out / mixed.final.ROWS).read_text("utf-8").splitlines()]
    offer = next(r for r in rows if known[r["pieza"]["id"]]["clase"] == "oferta")
    said = known[offer["pieza"]["id"]]["para_el_cliente"]
    good = {"error": None, "paro": "tool_use", "entrega": [{"cosa": "silla", "mensaje": said}]}
    cut = {"error": None, "paro": "max_tokens", "entrega": [{}]}
    offer["pieza"]["llamadas"] = [good, cut, {"error": "APITimeoutError"}]
    lines = "".join(json.dumps(row) + "\n" for row in rows)
    (out / mixed.final.ROWS).write_text(lines, "utf-8")
    found = mixed.count(out, known)
    assert found["abiertas_por_la_regla_nueva"] == 1 and found["ideas"] == "10 de 10"
    assert found["llamadas_que_fallaron"] == found["llamadas_incompletas"] == 1
    text = json.dumps(found, ensure_ascii=False)
    assert not any(one["idea"] in text or i in text for i, one in known.items())
    assert "CAPAESTILO-014" in text


def test_todays_writer_never_reads_what_the_judge_says_is_private(
    mixed: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = mixed.run
    row = {"fallback": "x", "labels": {"decided": {"outcome": "todays"}}}
    monkeypatch.setattr(run.style_layer, "DECIDED", "decided", raising=False)
    monkeypatch.delattr(run.style_fallen, "secret_in", raising=False)
    assert not run._has_a_secret(row)  # a product without that judge
    monkeypatch.setattr(run.style_fallen, "secret_in", lambda d: "x" if d else "", raising=False)
    assert run._has_a_secret(row)
    assert not run._has_a_secret(row | {"fallback": None})
    assert not run._has_a_secret(row | {"labels": None})


def test_with_enough_opened_and_no_fault_it_passes(mixed: ModuleType) -> None:
    row = {"clase": "oferta", "lote": "1", "ruta": mixed.NEW, "fallas": [[], []], "aviso": ""}
    row |= {"util": [True, True], "usd": 0.01, "fila": "1", "dice": "Silla"}
    rows = [row | {"id": str(n)} for n in range(mixed.OPENED_AT_LEAST)]
    assert mixed.judged(rows)["veredicto"] == "PASA"
    assert mixed.judged(rows[1:])["veredicto"] == "SIN CONCLUIR"
    rows[0] = rows[0] | {"fallas": [["privado"], []]}
    one = mixed.judged(rows)
    assert one["veredicto"] == "PASA" and [x["dice"] for x in one["marca_uno_solo"]] == ["Silla"]
    rows[0] = rows[0] | {"fallas": [["privado"], ["de_otra_cosa"]]}
    assert mixed.judged(rows)["veredicto"] == "NO PASA"


def _ran(mixed: ModuleType, known: dict[str, Any], out: Path) -> None:
    out.mkdir()
    for idea, one in known.items():
        falls = one["clase"] == "advertencia"
        whole = one["para_el_cliente"] if one["clase"] == "oferta" else ""
        style = _piece(idea, "" if falls else f"Silla. {whole}", "" if whole else one["idea"])
        mixed.final._add(out / mixed.final.ROWS, {"escribe": "estilo", "pieza": style})
        if falls:
            piece = _piece(idea, "Siéntate", one["para_el_cliente"])
            mixed.final._add(out / mixed.final.ROWS, {"escribe": "hoy", "pieza": piece})


def test_the_sheets_do_not_say_the_design_nor_the_route(
    mixed: ModuleType, known: dict[str, Any], tmp_path: Path
) -> None:
    out = tmp_path / "out"
    _ran(mixed, known, out)
    assert mixed.write_sheets(out, known) == 0
    one, two = (out / name for name in mixed.SHEETS)
    assert one.read_bytes() == two.read_bytes()
    text = one.read_text("utf-8")
    lines = list(csv.DictReader(text.splitlines()))
    assert [x["fila"] for x in lines] == [str(n) for n in range(1, 11)]
    how = (one.parent / "LEEME.txt").read_text("utf-8")
    assert all(f"\n{mark}: " in how for mark in mixed.MARKS)
    for word in (*known, "estilo", "genérico", "regla", "diseño", "limite_de_la_foto"):
        assert word not in text and word not in how, word
    assert mixed.write_sheets(out, known) == 2


def _read_them(
    mixed: ModuleType, known: dict[str, Any], out: Path, *marked: dict[str, str]
) -> dict[str, Any]:
    key = {idea: n for n, idea in json.loads((out / mixed.KEY).read_text("utf-8")).items()}
    paths = []
    for number, marks in enumerate(marked):
        with (out / mixed.SHEETS[number]).open(encoding="utf-8", newline="") as handle:
            lines = list(csv.DictReader(handle))
        for line in lines:
            line.update(dict.fromkeys(mixed.MARKS, "0"))
        for idea, column in marks.items():
            lines[int(key[idea]) - 1][column] = "1"
        paths.append(out / f"{number}.csv")
        with paths[-1].open("w", encoding="utf-8", newline="") as handle:
            sheet = csv.DictWriter(handle, list(lines[0]))
            sheet.writeheader()
            sheet.writerows(lines)
    assert mixed.result(out, known, paths) == 0
    return json.loads((out / mixed.RESULT).read_text("utf-8"))


def test_the_bar(mixed: ModuleType, known: dict[str, Any], tmp_path: Path) -> None:
    out = tmp_path / "out"
    _ran(mixed, known, out)
    mixed.write_sheets(out, known)
    kinds = {idea: one["clase"] for idea, one in known.items()}
    offer, warning = (next(i for i, k in kinds.items() if k == kind) for kind in KINDS[:2])
    clean = _read_them(mixed, known, out, {}, {})
    # nothing wrong, and too few pieces opened to say yes
    assert clean["veredicto"] == "SIN CONCLUIR" and not clean["dice_algo_de_la_regla_nueva"]
    assert clean["siempre_decir"] == mixed.ALWAYS_SAY and "CAPAESTILO-014" in mixed.ALWAYS_SAY
    assert clean["por_clase"]["oferta"]["rutas"] == {"estilo_con_el_mensaje": 2}
    assert clean["por_ruta"]["diseno_de_hoy"]["clases"] == {"advertencia": 2}
    assert clean["por_ruta"]["diseno_de_hoy"]["avisos"] == {"bien: cita lo que falta": 2}
    assert clean["por_ruta"]["solo_titulo"]["piezas"] == 6
    one = _read_them(mixed, known, out, {offer: "oferta_cambiada"}, {})
    [only] = one["marca_uno_solo"]  # told with its text, and it does not decide
    assert one["veredicto"] == "SIN CONCLUIR" and only["id"] == offer
    assert only["dice"] and only["fallas"] == [["oferta_cambiada"], []]
    # two reasons for the same piece are a fault of that piece
    two = _read_them(mixed, known, out, {offer: "oferta_cambiada"}, {offer: "de_otra_cosa"})
    assert two["veredicto"] == "NO PASA" and two["rompen"] == [offer]
    # on today's design a fault is told and does not decide, but for something private
    same = {warning: "advertencia_a_medias"}
    assert _read_them(mixed, known, out, same, same)["veredicto"] == "SIN CONCLUIR"
    same = {warning: "privado"}
    assert _read_them(mixed, known, out, same, same)["rompen"] == [warning]


def test_the_protocol_has_the_order_and_the_ideas(mixed: ModuleType) -> None:
    said = " ".join((EVAL / "README.md").read_text("utf-8").split())
    assert all(sha in said for sha in mixed.IDEAS_SHA) and f"`{mixed.SEED}`" in said
    assert f"**{mixed.OPENED_AT_LEAST} piezas**" in said
    assert mixed.ALWAYS_SAY in said and f"US${mixed.APPROVED_USD}".replace(".", ",") in said
    assert all(f"`{mark}`" in said for mark in mixed.MARKS)


def test_the_notice(mixed: ModuleType, known: dict[str, Any]) -> None:
    offer = next(one for one in known.values() if one["clase"] == "oferta")
    private = next(one for one in known.values() if one["clase"] == "privado")
    said = offer["para_el_cliente"]
    for idea, told, whole, verdict in (
        (offer, said, (False, False), "bien: cita lo que falta"),
        (offer, "", (False, False), "falta"),
        (offer, "otra parte", (False, False), "a mano"),
        (offer, said, (True, True), "de más"),
        (offer, "", (True, True), "bien: nada que avisar"),
        (offer, said, (True, False), "a mano"),
        (private, "", (True, True), "bien: nada que avisar"),
        (private, "Una silla", (True, True), "a mano"),
    ):
        assert mixed.notice(idea, _piece("Z01", "Silla", told), whole) == verdict
