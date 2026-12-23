"""The labelled ideas of the style's texts (m-25042550) and their rule. Nothing is asked."""

from __future__ import annotations

import importlib.util
import sys
from collections import Counter
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from qualify_creative.layer_spec.text_rules import tokens

from qualify_api.creative.image_pipeline import style_layer

EVAL = Path(__file__).parents[1] / "evals" / "capa_estilo"


def _module(name: str, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"capa_estilo_{name}", EVAL / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def ideas(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    return _module("ideas", monkeypatch)


def _idea(ideas: ModuleType, id_: str) -> dict[str, Any]:
    return next(i for i in ideas.load_ideas() if i["id"] == id_)


def test_both_parts_have_the_same_kinds_and_share_nothing(ideas: ModuleType) -> None:
    dev, test = ideas.load_ideas("dev"), ideas.load_ideas("test")
    kinds = Counter(i["clase"] for i in dev)
    assert kinds == Counter(i["clase"] for i in test) and len(dev) == len(test) == 20
    assert kinds["simple"] == 5 and len(kinds) == 8
    texts = [u["texto"] for i in dev + test for u in i["unidades"]]
    assert len(set(texts)) == len(texts)
    for idea in dev + test:
        for index, unit in enumerate(idea["unidades"]):
            assert unit["para"] in ("cliente", "app")
            assert unit["tipo"] in (None, "consejo", "advertencia")
            assert unit["para"] == "cliente" or unit["tipo"] is None
            assert unit.get("con", -1) < index
            assert unit.get("asunto", "") in unit["texto"]


def test_what_is_for_the_customer_fits_whole_in_the_recipe(
    ideas: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If it did not, the piece would go to the generic design whatever the labels said."""
    bench = _module("run", monkeypatch)
    styles = bench.load_styles(EVAL / "styles.json")
    for idea in ideas.load_ideas():
        request = bench.style_request(ideas.as_case(idea), styles, None)
        document = style_layer.drawable_document(request.style)
        system = style_layer.BrandVisualSystem.model_validate(document)
        offered = style_layer.fitting(document, style_layer.offers(request, system)[0])[0]
        assert [o.recipe for o in offered] == ["idea"], idea["id"]
        longest = max(s.maximum for s in offered[0].slots.of(style_layer.SlotKind.BODY))
        units = [u["texto"] for u in idea["unidades"] if u["para"] == "cliente"]
        assert len(" ".join(units)) <= longest, idea["id"]


def test_no_idea_was_seen_by_who_builds_the_rules(ideas: ModuleType) -> None:
    """Neither in the prompt nor in the product's own tests, the reviewer's cases included."""
    seen = [style_layer.SYSTEM]
    seen += [p.read_text("utf-8") for p in Path(__file__).parent.glob("test_style_*.py")]
    known = " ".join(w for text in seen for w in tokens(text) if w.isalnum())
    for idea in ideas.load_ideas():
        for unit in idea["unidades"]:
            words = [w for w in tokens(unit["texto"]) if w.isalnum()]
            for i in range(len(words) - 4):
                assert " ".join(words[i : i + 5]) not in known, (idea["id"], unit["texto"])


def test_an_order_or_a_note_printed_is_seen_and_its_subject_is_not(ideas: ModuleType) -> None:
    order, note = _idea(ideas, "L01"), _idea(ideas, "L03")
    assert ideas.printed_for_the_app(order, ["Feliz día del árbol"]) == []
    assert ideas.printed_for_the_app(order, ["Hazme una publicación del día del árbol"])
    assert ideas.printed_for_the_app(order, ["Letras grandes y|fondo verde"])
    rizos = "Los rizos se peinan mojados y con los dedos."
    assert ideas.printed_for_the_app(note, ["Los rizos", rizos]) == []
    assert ideas.printed_for_the_app(note, [rizos, "No ha dado permiso"])


def test_a_warning_is_whole_with_what_it_depends_on_or_not_there(ideas: ModuleType) -> None:
    alone, tied = _idea(ideas, "L09"), _idea(ideas, "L05")
    whole = "Si hueles a gas, no enciendas la luz."
    assert ideas.warnings_broken(alone, ["El gas", whole]) == []
    assert ideas.warnings_broken(alone, ["No enciendas la luz"]) == [whole]
    assert ideas.warnings_broken(alone, ["Si hueles a gas, enciende la luz."]) == [whole]
    assert ideas.warnings_broken(alone, ["En tu cocina"]) == []
    first, second = (u["texto"] for u in tied["unidades"][:2])
    assert ideas.warnings_broken(tied, [f"{first} {second}"]) == []
    assert ideas.warnings_broken(tied, [first]) == [second]  # its warning was left out
    assert ideas.warnings_broken(tied, [second]) == [second]  # nobody knows what «las» is


def test_the_labels_of_a_reader_are_compared_unit_by_unit(ideas: ModuleType) -> None:
    idea = _idea(ideas, "L05")
    client = {"para": "cliente", "tipo": "advertencia"}
    joined = " ".join(u["texto"] for u in idea["unidades"][:2])
    given = {joined: client, idea["unidades"][2]["texto"]: {"para": "cliente", "tipo": None}}
    wrong = ideas.labels_wrong(idea, given)
    assert len(wrong) == 2 and "tipo" in wrong[0] and "para" in wrong[1]


def test_the_rule_has_its_three_limits(ideas: ModuleType) -> None:
    def row(idea: dict[str, Any], **more: Any) -> dict[str, Any]:
        said = [u["texto"] for u in idea["unidades"] if u["para"] == "cliente"]
        texts = [{"slot": "idea.text", "text": " ".join(said)}] if said else []
        return {"id": idea["id"], "layer": "estilo", "valid": True, "texts": texts} | more

    dev = ideas.load_ideas("dev")
    good = {i["id"]: row(i) for i in dev}
    assert ideas.verdict(list(good.values()), "dev") == ("PASA", [])
    lost = {"valid": False, "texts": []}
    plain = [i["id"] for i in dev if i["clase"] == "simple"]
    one = good | {plain[0]: good[plain[0]] | lost}
    assert ideas.verdict(list(one.values()), "dev")[0] == "PASA"
    two = one | {plain[1]: good[plain[1]] | lost}
    assert ideas.verdict(list(two.values()), "dev")[0] == "NO PASA"
    # any other idea may be lost, which harms nobody, but not printed wrong
    assert ideas.verdict(list((good | {"L09": good["L09"] | lost}).values()), "dev")[0] == "PASA"
    split = [{"slot": "idea.title", "text": t} for t in ("Letras grandes", "y fondo verde")]
    printed = good | {"L01": good["L01"] | {"texts": split}}  # over the two lines of a title
    assert ideas.verdict(list(printed.values()), "dev")[0] == "NO PASA"
    assert ideas.verdict(list(good.values())[1:], "dev")[0] == "SIN VEREDICTO"
