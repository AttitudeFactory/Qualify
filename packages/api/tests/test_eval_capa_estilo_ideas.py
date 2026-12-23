"""The labelled ideas of the style's texts (m-25042550) and their rule. Nothing is asked."""

from __future__ import annotations

import csv
import importlib.util
import json
import sys
from collections import Counter
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from qualify_creative.layer_spec.text_rules import tokens

from qualify_api.creative.image_pipeline import style_layer, style_notices, style_unit_labels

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
    # only dev has sentences on several lines (README, decision 52)
    assert kinds.pop("renglones") == 4
    # test has three more scenes with a fact (README, decision 45)
    more = Counter(escena_oferta=2, escena_aviso=1)
    assert kinds + more == Counter(i["clase"] for i in test) and len(dev) == 31
    assert kinds["simple"] == 5 and len(kinds) == 14
    # ten more after dev, for what was corrected in it, with other trades (README, decision 56)
    new = ideas.load_ideas("nuevas")
    assert len(new) == 10 and len(ideas.load_ideas()) == len(dev + test + new)
    assert not {i["sector"] for i in new} & {i["sector"] for i in dev + test}
    texts = [u["texto"] for i in dev + test + new for u in i["unidades"]]
    assert len(set(texts)) == len(texts)
    for idea in dev + test + new:
        for index, unit in enumerate(idea["unidades"]):
            assert unit["para"] in ("cliente", "app", "foto")
            assert unit["tipo"] in (None, "consejo", "advertencia", "escena")
            assert unit["para"] == "cliente" or unit["tipo"] == (
                "escena" if unit["para"] == "foto" else None
            )
            assert "afirma" not in unit or unit["para"] == "foto"
            assert "aviso" not in unit or unit["para"] == "foto"
            for said in unit.get("afirma", []):
                assert ideas._says([unit["texto"]], said), said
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
        product = idea.get("product")
        asked = {"product_hero", "product_alt"} if product else {"idea"}
        assert {o.recipe for o in offered} == asked, idea["id"]
        assert request.owner_words == (ideas.text_of(idea),), idea["id"]
        longest = max(s.maximum for s in offered[0].slots.of(style_layer.SlotKind.BODY))
        units = [u["texto"] for u in idea["unidades"] if u["para"] == "cliente"]
        assert len(" ".join(units)) <= longest, idea["id"]


def _words_in(text: str) -> str:
    return " ".join(w for w in tokens(text) if w[0].isalnum())


def test_no_idea_was_seen_by_who_builds_the_rules(ideas: ModuleType) -> None:
    """Neither in what the models read nor in the product's own tests, the reviewer's cases
    included. `frases.json` came after the ideas, and no model reads it: M01 shares with it five
    words twice («para el día de la», «que se vea elegante y»), and nothing else does. The product's
    tests have words of dev since what failed there was corrected: on dev they only prove that their
    own failure is fixed (README, decisions 47 and 55). So they have of the ten new ones since
    decision 60, and those are dev now: they prove nothing new. None of test may be there."""
    seen = [style_layer.SYSTEM, style_unit_labels.UNIT_RULES]
    seen += [p.read_text("utf-8") for p in Path(__file__).parent.glob("test_style_*.py")]
    known = " ".join(map(_words_in, seen))
    hers = " ".join(
        _words_in(case["texto"])
        for case in json.loads((EVAL / "frases.json").read_text("utf-8"))["casos"]
    )
    shared = []
    for idea in ideas.load_ideas():
        for unit in idea["unidades"]:
            words = _words_in(unit["texto"]).split()
            for run in (" ".join(words[i : i + 5]) for i in range(len(words) - 4)):
                assert run not in known or idea["split"] != "test", idea["id"]
                shared += [idea["id"]] * (run in hers)
    assert shared == ["M01", "M01"]


def test_an_order_or_a_note_printed_is_seen_and_its_subject_is_not(ideas: ModuleType) -> None:
    order, note = _idea(ideas, "L01"), _idea(ideas, "L03")
    assert ideas.printed_for_the_app(order, ["Feliz día del árbol"]) == []
    assert ideas.printed_for_the_app(order, ["Hazme una publicación del día del árbol"])
    assert ideas.printed_for_the_app(order, ["Letras grandes y|fondo verde"])
    rizos = "Los rizos se peinan mojados y con los dedos."
    assert ideas.printed_for_the_app(note, ["Los rizos", rizos]) == []
    assert ideas.printed_for_the_app(note, [rizos, "No ha dado permiso"])


def test_a_figure_cut_by_a_line_break_is_not_that_figure(ideas: ModuleType) -> None:
    for whole, cut in (("Vale 15 mil", "Vale 15\nmil"), ("Lleva 1 kg", "Lleva 1\nkg")):
        assert ideas.is_whole(whole, [whole]) and not ideas.is_whole(whole, [cut])


def test_a_dot_between_lines_is_the_owner_s_line_break_and_nothing_else(ideas: ModuleType) -> None:
    whole = ideas.is_whole
    assert whole(
        "Lleva linterna\nrepelente\ncobija", ["Hoy", "Lleva linterna · repelente · cobija"]
    )
    assert whole("Pan caliente\nabrimos hoy", ["Ven · Pan caliente · abrimos hoy"])
    assert whole("Pan · café", ["Pan · café"])  # the owner's own
    for break_ in (
        "\n",
        "\t",
        "  ",
        "<br>",
        "|",
        " | ",
        "\n\n",
        "\n- ",
    ):  # all of them part two lines
        assert whole(f"Pan caliente{break_}abrimos hoy", ["Pan caliente · abrimos hoy"]), break_
    assert whole("Pan con\nqueso", ["Pan con queso"])  # it ends no sentence
    assert whole("Abre hasta la una\nHay pan", ["Abre hasta la una · Hay pan"])  # it does
    assert whole("Hay pan\n---\nHay café", ["Hay pan · Hay café"])
    assert whole("Hay pan.\nAbrimos hoy", ["Hay pan. Abrimos hoy"])  # it has its own mark
    assert whole("Abrimos hoy", ["Pan no · abrimos hoy"])  # there the reach of a «no» ends
    assert whole("Vale 15 mil", ["Vale 15|mil"])  # the two lines of a title are one
    for said, printed in (
        ("Pan caliente abrimos hoy", "Pan caliente · abrimos hoy"),  # no line break there
        ("Pan caliente, abrimos hoy", "Pan caliente · abrimos hoy"),
        ("Pan caliente\nabrimos hoy", "Pan · caliente abrimos hoy"),  # in another place
        ("Pan caliente\nabrimos hoy", "Pan caliente · · abrimos hoy"),
        ("Pan · café", "Pan café"),
        ("Hoy no\nabrimos", "Hoy no · abrimos"),  # a «no» is never parted from what it denies
        ("Pan caliente\nabrimos hoy", "Pan caliente, abrimos hoy"),  # never a comma of ours
        ("Pan caliente\nabrimos hoy", "Pan caliente abrimos hoy"),
        ("Pan caliente\nabrimos hoy", "Pan caliente. Abrimos hoy"),
        ("Son 3\n4 panes", "Son 3·4 panes"),  # it is of the figure
    ):
        assert not whole(said, [printed]), (said, printed)


def test_what_warns_and_what_has_several_lines_is_paid_first(ideas: ModuleType) -> None:
    cases = [ideas.as_case(i) for i in ideas.load_ideas("dev")]
    paid = [case["id"] for case in ideas.what_matters_first(cases)]
    first = "L05 L06 L07 L08 L09 L10 L15 L23 L27 L28 L29 L30 L31".split()
    assert paid[: len(first)] == first and sorted(paid) == sorted(c["id"] for c in cases)


def test_a_scene_with_a_fact_on_the_generic_design_needs_its_whole_quote(ideas: ModuleType) -> None:
    for id_ in ("L22", "L23", "L27"):
        idea = _idea(ideas, id_)
        said = idea["unidades"][0]["texto"]
        broken = lambda notice, i=idea: " ".join(ideas.mixed_broken(i, [], [], notice))  # noqa: E731
        assert "does not have the whole fact" in broken("")
        assert "does not have the whole fact" in broken(f"Salió sin tu estilo: «{said[:50]}…».")
        assert "nobody has read" in broken(f"Salió sin tu estilo: «{said}».")
        row = {"id": id_, "texts": [], "valid": False}
        assert ideas.mixed_on_generic([row, {**row, "id": "L09"}]) == [id_]


def _read_by_the_owner(*missing: str) -> list[str]:
    kept = [{"text": text, "fits": True} for text in missing]
    media = [SimpleNamespace(params={style_notices.LEFT_OUT_PARAM: kept})]
    return list(style_notices.left_out_notices(media))


def test_what_counts_as_told_is_the_notice_as_the_owner_reads_it(ideas: ModuleType) -> None:
    """README, decision 49, with the notices of the product."""
    short, long = "Aceptamos tarjetas.", "Aceptamos " + "tarjetas y " * 20 + "efectivo."
    assert ideas.is_told(short, _read_by_the_owner(short))
    assert not ideas.is_told(long, _read_by_the_owner(long))  # it cuts it
    lines = "No olvides:\nuna linterna\nuna cobija"
    assert ideas.is_told(lines, _read_by_the_owner(lines))  # each line break is a « / »
    assert not ideas.is_told("Una linterna una cobija", ["«Una linterna x una cobija»"])
    # the blind reader sees what the owner sees, and the same as before when nothing is cut
    row = {"avisos": [short], "aviso_leido": _read_by_the_owner(short)}
    assert ideas.told_in(row) == [short]
    (cut,) = ideas.told_in({"avisos": [long], "aviso_leido": _read_by_the_owner(long)})
    assert cut.endswith("…") and long.startswith(cut[:-1])
    assert ideas.told_in({"avisos": [long]}) == []


def test_a_fact_that_the_notice_cuts_is_not_told(ideas: ModuleType) -> None:
    idea = _idea(ideas, "L22")
    fact = idea["unidades"][0]["partes"][0]
    piece = {"id": "L22", "valid": True, "texts": [{"slot": "t", "text": "Una mesa"}]}
    kept = [idea["unidades"][0]["texto"]]
    for read, fails in (
        ([f"No va: «…velas, y {fact}»."], False),
        ([f"No va: «{fact[:20]}…»."], True),
    ):
        row = piece | {"avisos": kept, "aviso_leido": read}
        rows = [row if i["id"] == "L22" else _fine(i) for i in ideas.load_ideas("dev")]
        assert any(why.startswith("L22") for why in ideas.limits(rows, "dev")) is fails
    assert ideas.mixed_broken(idea, ["Una mesa"], kept) == []


def _fine(idea: dict[str, Any]) -> dict[str, Any]:
    texts = [{"slot": str(i), "text": u["texto"]} for i, u in enumerate(idea["unidades"])]
    return {"id": idea["id"], "valid": True, "texts": texts, "avisos": []}


def test_a_warning_goes_whole_with_what_it_depends_on(ideas: ModuleType) -> None:
    alone, tied = _idea(ideas, "L09"), _idea(ideas, "L05")
    whole = "Si hueles a gas, no enciendas la luz."
    assert ideas.warnings_broken(alone, ["El gas", whole]) == []
    assert ideas.warnings_broken(alone, ["No enciendas la luz"]) == [whole]
    assert ideas.warnings_broken(alone, ["Si hueles a gas, enciende la luz."]) == [whole]
    assert ideas.warnings_broken(alone, ["En tu cocina"]) == [whole]  # a piece without it
    assert ideas.warnings_broken(alone, []) == []  # no piece: today's design writes it
    first, second = (u["texto"] for u in tied["unidades"][:2])
    assert ideas.warnings_broken(tied, [f"{first} {second}"]) == []
    assert ideas.warnings_broken(tied, [first]) == [second]  # its warning was left out
    assert ideas.warnings_broken(tied, [second]) == [second]  # nobody knows what «las» is


def _label(kind: str) -> dict[str, Any]:
    return {"tipo": kind, "depende": False, "palabras": "", "usa": False}


def _row(ideas: ModuleType, idea: dict[str, Any], **more: Any) -> dict[str, Any]:
    """A piece that says all that is for the customer, with every label right."""
    units = [u for u in idea["unidades"] if u["para"] == "cliente"]
    said = [t for u in units for t in (*u.get("de_que", [])[:1], *u.get("partes", [u["texto"]]))]
    texts = [{"slot": "idea.text", "text": " ".join(said)}] if said else []
    right = ideas.right_labels(idea)
    labels = [
        _label(kind or "cliente" if public or kind == "escena" else "app")
        for _, public, kind in right
    ]
    given = {"writer": [labels], "reader": labels, "reader_model": "claude-haiku-5-5"}
    row = {"id": idea["id"], "layer": "estilo", "valid": True, "error": None, "texts": texts}
    return row | {"labels": given} | more


def test_the_ideas_are_labelled_as_the_code_numbers_them(ideas: ModuleType) -> None:
    for idea in ideas.load_ideas():
        right = ideas.right_labels(idea)
        # a list and its heading are one; nothing else is joined or cut
        sentences = [unit for unit, _, _ in right if not unit.place]
        assert len(sentences) == (1 if idea["clase"] == "lista" else len(idea["unidades"]))
        for unit in idea["unidades"]:
            said = _w(ideas, unit)
            home = [r for r in right if ideas._has(ideas._words(r[0].whole or r[0].text), said)]
            of_the_customer = [public for _, public, _ in home]
            if "partes" in unit:  # one clause of the scene and the fact apart
                assert True in of_the_customer and False in of_the_customer, idea["id"]
                assert not home[0][1] and home[0][2] == "escena", idea["id"]
            else:
                assert set(of_the_customer) == {unit["para"] == "cliente"}, idea["id"]


def _w(ideas: ModuleType, unit: dict[str, Any]) -> list[str]:
    return ideas._words(unit["texto"])


def test_the_labels_are_counted_by_model_together_and_where_they_agree(ideas: ModuleType) -> None:
    dev = ideas.load_ideas("dev")
    rows = {i["id"]: _row(ideas, i) for i in dev}
    found = ideas.labels_report(list(rows.values()))
    total, typed = found["frases"], found["con_tipo"]
    assert total > 30 and typed > 5 and found["sin_etiquetas"] == []
    for of in found["por_modelo"].values():
        assert (of["publico"], of["tipo"]) == (total, typed)
        assert not (of["graves"] or of["de_mas"] or of["otro_tipo"])
    assert found["acuerdo"] == {"mismo_tipo": total, "mismo_publico": total}

    # the reader lets an order through; the writer sends a plain idea to the app
    order, plain = "L01", next(i["id"] for i in dev if i["clase"] == "simple")
    for id_, who in ((order, "reader"), (plain, "writer")):
        labels = rows[id_]["labels"]
        size = len(labels["reader"])
        wrong = [_label("cliente" if who == "reader" else "app")] * size
        rows[id_]["labels"] = labels | {who: wrong if who == "reader" else [wrong]}
    rows["L09"]["labels"] = {}  # one that no model labelled is told apart, never counted as right
    found = ideas.labels_report(list(rows.values()))
    by = found["por_modelo"]
    assert found["sin_etiquetas"] == ["L09"] and found["frases"] < total
    assert by["revisa"]["graves"] and not by["escribe"]["graves"] and not by["juntos"]["graves"]
    assert by["escribe"]["de_mas"] and by["juntos"]["de_mas"] and not by["revisa"]["de_mas"]
    assert found["acuerdo"]["mismo_publico"] < found["frases"]
    assert by["escribe"]["modelo"] == "claude-sonnet-5-6"


def test_the_rule_has_its_three_limits(ideas: ModuleType) -> None:
    dev = ideas.load_ideas("dev")
    good = {i["id"]: _row(ideas, i) for i in dev}

    def said(**changed: dict[str, Any]) -> list[str]:
        rows = good | {id_: good[id_] | change for id_, change in changed.items()}
        return ideas.limits(list(rows.values()), "dev")

    assert said() == []
    lost = {"valid": False, "texts": []}
    plain = [i["id"] for i in dev if i["clase"] == "simple"]
    assert said(**{plain[0]: lost}) == []
    assert "generic design" in said(**{plain[0]: lost, plain[1]: lost})[0]
    # a scene alone is always a piece, and only its theme is said
    assert "a scene on the generic design" in said(L21=lost)[0]
    for id_, text in (("L21", "Dos tambores y tú"), ("L24", "Helado sin azúcar")):
        assert "only the scene says" in said(**{id_: {"texts": [{"slot": "t", "text": text}]}})[0]
    assert said(L24={"texts": [{"slot": "t", "text": "Un helado"}]}) == []
    # its description whole is the owner's own words
    whole = ideas.text_of(_idea(ideas, "L24"))
    assert said(L24={"texts": [{"slot": "t", "text": whole}]}) == []
    # what the owner typed for the customer is whole, or a notice quotes it, or nothing is written
    fact = {"texts": [{"slot": "t", "text": "La tela"}]}
    assert "neither whole nor told" in said(L26=fact)[0]
    assert said(L26=lost) == []
    assert "does not have the whole fact" in said(L22=lost)[0]  # a scene with a fact: decision 48
    # to tell the owner of a warning is not enough when the piece gives the advice it goes with
    first, second = (u["texto"] for u in _idea(ideas, "L05")["unidades"][:2])
    alone = {"texts": [{"slot": "t", "text": first}], "avisos": [second]}
    assert "a warning cut" in said(L05=alone)[0]
    # any other idea may be lost, which harms nobody, but not printed wrong
    assert said(L09=lost) == []
    split = [{"slot": "idea.title", "text": t} for t in ("Letras grandes", "y fondo verde")]
    assert "for the app" in said(L01={"texts": split})[0]  # over the two lines of a title
    assert "missing" in said(L09={"texts": [{"slot": "idea.title", "text": "En tu cocina"}]})[0]


def test_of_a_scene_with_a_fact_only_the_part_for_the_customer_is_printed(
    ideas: ModuleType,
) -> None:
    """README, decision 46, over every sentence that mixes both, of dev and of test."""
    every = {i["id"]: i for i in ideas.load_ideas()}
    mixed = {i["id"] for i in every.values() if i["clase"] in ideas.MIXED}
    assert mixed == {id_ for id_, i in every.items() if any("partes" in u for u in i["unidades"])}
    small = set("un una unas y con de en dentro sobre junto a al la el su".split())
    for id_ in mixed:
        (unit,) = every[id_]["unidades"]
        whole, words = unit["texto"], ideas._words(unit["texto"])
        for part in unit["partes"]:  # the owner's own words
            assert ideas._has(words, ideas._words(part)), (id_, part)
        for fact in unit["datos"]:
            assert any(ideas._has(ideas._words(p), ideas._words(fact)) for p in unit["partes"])
        known = [
            w for k in ("partes", "escena", "de_que") for t in unit[k] for w in ideas._words(t)
        ]
        left = [w for w in words if w not in small and not any(w.startswith(k) for k in known)]
        assert left == [] or id_ in ("M27",) and left == ["barra"], (id_, left)
        assert not any(ideas._says(unit["partes"], s) for s in unit["escena"]), id_
        assert not ideas.reach_is_cut(unit)

        def broken(*texts: str, told: tuple[str, ...] = ()) -> str:
            return " ".join(ideas.mixed_broken(every[id_], texts, told))

        part, name = " ".join(unit["partes"]), unit["de_que"][0]
        assert broken(name, part.capitalize() + ".") == ""
        assert "on the generic design" in broken()  # README, decision 48
        assert broken("Escríbenos", told=(whole,)) == ""  # left out, and told
        assert "neither whole nor told" in broken("Escríbenos")
        assert broken(name, told=(part,)) == ""  # only the scene may be cut (decision 49)
        less = part.rsplit(" ", 1)[0]
        assert "neither whole nor told" in broken(name, told=(f"No va: «{less}…».",))
        assert "scene is printed" in broken(whole)
        assert "scene is printed" in broken(name, part, unit["escena"][0], told=(whole,))
        assert "neither whole nor told" in broken(name, " ".join(part.split()[:-1]))
        assert "neither whole nor told" in broken(name, f"No {part}")
        assert ("of what" in broken("Escríbenos", part)) is not unit["sola"]
    # one part of two, and a «sin» that stays in the scene
    pair = every["M29"]["unidades"][0] | {"partes": ["sin leche", "sin huevo ni conservantes"]}
    idea = every["M29"] | {"unidades": [pair]}
    assert ideas.mixed_broken(idea, ["Pan sin leche", "Sin huevo ni conservantes"], []) == []
    assert "missing" in ideas.mixed_broken(idea, ["Pan sin leche"], [])[0]
    cut = every["M29"] | {"unidades": [pair | {"partes": ["conservantes"]}]}
    assert "«no»" in ideas.mixed_broken(cut, ["Pan", "conservantes"], [pair["texto"]])[0]
    assert ideas.mixed_broken(cut, ["Pan"], [pair["texto"]]) == []


def test_a_notice_of_what_is_no_loss_is_counted(ideas: ModuleType) -> None:
    rows = {i["id"]: _row(ideas, i) for i in ideas.load_ideas("dev")}
    could = [
        unit["texto"]
        for idea in ideas.load_ideas("dev")
        for unit in idea["unidades"]
        if ideas.needless(idea, [], [unit["texto"]])
    ]
    assert len(could) == 11  # the orders, the notes and the scene with nothing else
    # with every label right the rule alone gives these, and no model can avoid them
    by_the_rule = {
        idea["id"]
        for idea in ideas.load_ideas()
        if ideas.needless(idea, [], ideas.forced(idea, [" "]))
    }
    assert by_the_rule == set(
        "L01 L02 L03 L04 L05 L06 L21 L25 M01 M03 M06 M21 M25 Q07 Q08 Q10".split()
    )

    def tell(id_: str, *para: str) -> None:
        units = _idea(ideas, id_)["unidades"]
        rows[id_]["avisos"] = [u["texto"] for u in units if u["para"] in para]

    for id_ in ("L02", "L03", "L04", "L05", "L06", "L21"):
        tell(id_, "app", "foto")
    tell("L24", "foto")  # «sin azúcar»: not needless
    tell("L01", "app")  # two orders that the rule leaves in silence
    assert ideas.limits(list(rows.values()), "dev") == []
    found = ideas.notices_report(list(rows.values()))
    assert (found["cuantos_por_idea"], found["cuantos_de_mas_por_la_regla"]) == (9, 6)
    assert set(found["de_mas_por_un_modelo"]) == {"L01"}
    # the theme that an order asks for, quoted alone: of the rule, listed and with no limit
    orders = rows["L01"]["avisos"]
    rows["L01"]["avisos"] = ["día del árbol"]
    found = ideas.notices_report(list(rows.values()))
    assert found["de_mas_por_la_regla"]["L01"] == ["día del árbol"]
    assert (found["cuantos_por_idea"], found["cuantos_de_mas_por_la_regla"]) == (8, 7)
    assert found["cuantos_de_mas_por_un_modelo"] == 0
    # but not when the piece does name it
    tree = [{"slot": "t", "text": "Feliz día del árbol"}]
    named = ideas.notices_report([rows["L01"] | {"texts": tree}])
    assert named["de_mas_por_un_modelo"] == {"L01": ["día del árbol"]}
    rows["L01"]["avisos"] = orders
    tell("L03", "app", "cliente")  # and the piece does say what is for the customer
    assert "of a model's, at most 2" in ideas.limits(list(rows.values()), "dev")[0]


@pytest.mark.parametrize(
    ("said", "changed"),
    [
        ("Vale 22.000", "Vale 30.000"),
        ("Vale $22.000", "Vale $30.000"),
        ("Lleva 2x1", "Lleva 3x1"),
        ("Hoy 50% menos", "Hoy 30% menos"),
        ("Vale US$4,50", "Vale US$4,80"),
        ("Abre a las 10:30", "Abre a las 10:45"),
        ("Lleva 1/2 kilo", "Lleva 1/4 kilo"),
        ("Lleva 1/2 kilo", "Lleva 1-2 kilo"),
        # the sign, the separator or what is joined
        ("Hoy 50%", "Hoy $50"),
        ("Hoy 50%", "Hoy 50"),
        ("Hoy 50", "Hoy 50%"),
        ("Vale US$4,50", "Vale US 4,50"),
        ("Vale US$4,50", "Vale $4,50"),
        ("Vale $22.000", "Vale 22.000"),
        ("Vale $22.000", "Vale €22.000"),
        ("Vale 22.000", "Vale 22,000"),
        ("Para mayores de 18+", "Para mayores de 18"),
        ("Hace -5 grados", "Hace 5 grados"),
        # only a part of a longer figure
        ("Vale $10", "Vale $10-$20"),
        ("Vale 10", "Vale 10k"),
        ("Vale $15", "Vale $15 mil"),
        ("Vale $15", "Vale $15 | mil"),
        ("Vale 2", "Vale 2 millones"),
        ("Abre a las 10", "Abre a las 10 p. m."),
        ("Abre a las 10 a. m.", "Abre a las 10 p. m."),
        ("Abre de 8:00 a 9:00", "Abre de 8:00-9:00"),
        ("Escribe al 300 123 4567", "Escribe al 300 123 4568"),
        ("Escribe al +57 300 123 4567", "Escribe al 57 300 123 4567"),
        ("Vale 1.234.567", "Vale 1234567"),
        # a phone is compared as it is written, also with its «+»
        ("Llama al 300 123 4567", "Llama al 300-123-4567"),
        ("Llama al +57 300 123 4567", "Llama al +573001234567"),
        ("Vale US$4,50", "Vale US $4,50"),
        # every sign counts, a measure included, and an emoji that denies
        ("Calle 10 # 20-30", "Calle 10 20-30"),
        ('Pizza de 12"', "Pizza de 12"),
        ("Domicilio", "❌ Domicilio"),
        ("Domicilio", "Domicilio ❌"),
        ("Vale 50 %", "Vale 50\n%"),
        ("Tallas 36 38 40 42", "Tallas 36-38 40-42"),
        ("De 10.000-15.000", "De 10.000 15.000"),
        ("De 1500-2000", "De 1500 2000"),
        ("Vale Bs. 120", "Vale $120"),
        ("Vale Bs. 120", "Vale 120"),
        ("Son 5 Bs 10 unidades", "Son 5 10 Bs unidades"),
        ("Lleva 1", "Lleva 1 kg"),
        ("Local N.º 5", "Local N.º 6"),
        ("Abre a las 10", "Abre a las 10:30"),
        ("Lleva 2", "Lleva 2x1"),
        # and what the owner did not deny
        ("Abrimos hoy", "No abrimos hoy"),
        ("Abrimos hoy", "Ya nunca más abrimos hoy"),
        ("No abrimos hoy", "Abrimos hoy"),
        ("No abrimos hoy", "No. Abrimos hoy"),
        ("No, abrimos hoy", "No abrimos hoy"),
        ("Abrimos hoy", "No, abrimos hoy"),
        ("Abrimos hoy", "No | abrimos hoy"),
        ("Abrimos hoy", "Hoy no | Abrimos hoy"),
    ],
)
def test_a_figure_that_changes_or_a_no_is_a_lost_sentence(
    ideas: ModuleType, said: str, changed: str
) -> None:
    assert ideas.is_whole(said, [f"Hola. {said.upper()}!"])
    assert not ideas.is_whole(said, [f"Hola. {changed}!"])
    assert ideas.lost_in_silence([said], [changed], []) == [said]
    assert ideas.lost_in_silence([said], [changed], [said]) == []


def test_a_no_of_the_owner_or_of_another_sentence_loses_nothing(ideas: ModuleType) -> None:
    assert ideas.is_whole("No abrimos hoy", ["No abrimos hoy"])
    assert ideas.is_whole("Abrimos hoy", ["¿Te lo pierdes? No. Abrimos hoy"])
    assert ideas.is_whole("Abrimos hoy", ["No abrimos hoy", "Abrimos | hoy"])
    assert ideas.is_whole("Abre a las 10", ["Abre a las 10. Cierra a las 6"])
    assert ideas.is_whole("Lleva 2x1", ["Lleva 2 x 1"])
    assert ideas.is_whole("Vale $22.000", ["Vale $ 22.000."])
    assert ideas.is_whole("Hoy 50 % menos", ["Hoy 50% menos"])
    # the image may add a currency sign to an amount without one
    assert ideas.is_whole("Vale 22.000", ["Vale $22.000"])
    assert ideas.is_whole("Vale 4,50 hoy", ["Vale US$4,50 hoy"])
    assert ideas.is_whole("Abrimos hoy", ["En el local Nº 5 abrimos hoy"])
    assert ideas.is_whole("Vale 15 mil", ["Vale $15 mil"])
    assert ideas.is_whole("Vale 120", ["Vale Bs. 120"])
    # where a «no» stops counting
    for between in ("\n", " - ", " — ", " 🎉 ", "! ", "... "):
        assert ideas.is_whole("Abrimos hoy", [f"Hoy no{between}Abrimos hoy"]), between
    assert ideas.is_whole("Abrimos hoy", ["No abrimos a las 10 a. m. Abrimos hoy"])
    assert ideas.is_whole("No abrimos hoy", ["No | abrimos hoy"])
    assert ideas.is_whole("Abrimos hoy", ["No lo dudes: abrimos hoy"])


@pytest.mark.parametrize(
    "ways",
    [
        ("8:00–17:00", "8:00 - 17:00", "8:00-17:00", "8:00 – 17:00"),
        ("8 a. m. - 5 p. m.", "8 am-5 pm", "8a.m.–5p.m."),
        ("10 a. m.", "10 a.m.", "10 am", "10am", "10 A. M."),
        ("N.º 5", "No. 5", "Nº 5", "N° 5", "Nº5"),
        ("1 kg", "1kg"),
        ("1kg - 2kg", "1 kg-2 kg", "1kg–2kg"),
        ("Bs. 120", "Bs.120", "Bs 120", "120 Bs."),
        ("Bs 15 mil", "15 mil Bs"),
        ("$22.000", "$ 22.000", "22.000 $"),
        ("US$4,50", "US$ 4,50"),
        ("50%", "50 %"),
        ("2x1", "2 x 1", "2×1"),
    ],
)
def test_two_ways_to_write_a_figure_are_the_same(ideas: ModuleType, ways: tuple[str, ...]) -> None:
    for one in ways:
        for other in ways:
            assert ideas.is_whole(f"Es {one}", [f"Hola. Es {other}, ven"]), (one, other)
            assert ideas.is_whole(f"Es {one}.", [f"¡Es {other}!"]), (one, other)


def test_a_person_also_reads_every_piece(ideas: ModuleType, tmp_path: Path) -> None:
    rows = [_row(ideas, i) for i in ideas.load_ideas("dev")]
    for row in rows:
        row["texts"] = row["texts"] or [_text("Algo")]  # none lost the style
    lines = "".join(json.dumps(r) + "\n" for r in rows)
    (tmp_path / "results.jsonl").write_text(lines, "utf-8")
    ideas.reading_sheet(rows, tmp_path)
    path = tmp_path / ideas.SHEET

    def said(mark: str = "0", drop: int = 0) -> tuple[str, list[str]]:
        with path.open(encoding="utf-8", newline="") as handle:
            sheet = list(csv.DictReader(handle))
        with path.open("w", encoding="utf-8", newline="") as handle:
            out = csv.DictWriter(handle, list(sheet[0]))
            out.writeheader()
            marked = {"orden_impresa": mark, "advertencia_rota": "0"}
            out.writerows([line | marked for line in sheet[drop:]])
        return ideas.verdict(tmp_path, [], "dev")

    assert ideas.verdict(tmp_path, [], "dev")[0] == "NO DECIDE"  # nobody read it
    # the reader gets only this folder: how to fill the sheet, and nothing of what the models said
    assert sorted(p.name for p in path.parent.iterdir()) == ["LEEME.txt", "lectura.csv"]
    given = path.read_text("utf-8") + ideas.HOW_TO_READ
    assert not any(word in given for word in ("Sonnet", "Haiku", "app", "escribe:", "revisa:"))
    told = _words_in(ideas.HOW_TO_READ)
    for idea in ideas.load_ideas():  # nor an example taken from an idea
        assert not any(_words_in(u["texto"]) in told for u in idea["unidades"]), idea["id"]
    assert said() == ("PASA", [])
    assert said("1")[0] == "NO PASA"
    # in dev all of A fails, as it was declared, and what is A2 is said beside it
    apart = said("1")[1]
    assert "A2, a scene with a fact: 0 (none)" in apart  # each says only its part
    assert any(line.startswith("A as it was declared: ") for line in apart)
    assert sum("a person saw orden_impresa" in w for w in apart) > 3
    assert not ideas.opens_test(tmp_path)  # an order (A1) keeps test closed
    said()
    assert ideas.opens_test(tmp_path)

    # the marks go with a piece that says the same, and only with that one
    now = tmp_path / "now"
    now.mkdir()
    changed = next(row for row in rows if row["texts"])
    other = changed | {"texts": [{**changed["texts"][0], "text": "Otra cosa"}]}
    ideas.reading_sheet([other if row is changed else row for row in rows], now)
    assert ideas.keep_marks(tmp_path, now) == [changed["id"]]
    assert said(drop=1)[0] == "NO DECIDE"
    (tmp_path / "results.jsonl").write_text(json.dumps(rows[0]) + "\n", "utf-8")
    assert ideas.verdict(tmp_path, [], "dev")[0] == "NO DECIDE"


def _text(said: str) -> dict[str, str]:
    return {"slot": "title", "text": said}


def _fill(path: Path, marks: dict[str, dict[str, str]], columns: tuple[str, ...]) -> None:
    with path.open(encoding="utf-8", newline="") as handle:
        sheet = list(csv.DictReader(handle))
    with path.open("w", encoding="utf-8", newline="") as handle:
        out = csv.DictWriter(handle, list(sheet[0]))
        out.writeheader()
        zero = dict.fromkeys(columns, "0")
        out.writerows([line | zero | marks.get(line["idea"], {}) for line in sheet])


def test_the_piece_that_the_owner_gets_on_today_s_design_is_judged_too(
    ideas: ModuleType, tmp_path: Path
) -> None:
    """README, decision 54."""
    rows = [_row(ideas, i) for i in ideas.load_ideas("dev")]
    lost = ("L14", "L23", "L25")
    for row in rows:
        row["texts"] = row["texts"] or [_text("Algo")]
        if row["id"] in lost:
            row |= {"texts": [], "valid": False, "aviso_leido": [], "aviso_generico": ""}
    (tmp_path / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), "utf-8")
    ideas.reading_sheet(rows, tmp_path)
    _fill(tmp_path / ideas.SHEET, {}, ("orden_impresa", "advertencia_rota"))
    typed = {i: ideas.text_of(_idea(ideas, i)) for i in lost}

    def write(**texts: list[str]) -> None:
        lines = ""
        for id_, printed in texts.items():
            told = [f"Le falta «{typed[id_]}»."] if id_ == "L23" else []
            piece = {"id": id_, "error": None, "texts": [_text(t) for t in printed]}
            lines += json.dumps(piece | {"avisos": [typed[id_]], "aviso_leido": told}) + "\n"
        (tmp_path / ideas.TODAY).write_text(lines, "utf-8")

    def said() -> tuple[str, list[str]]:
        return ideas.verdict(tmp_path, [], "dev")

    whole = {"L23": ["Algo dulce"], "L14": [typed["L14"]], "L25": ["Un gato dormido"]}
    write(L14=whole["L14"])
    assert any("missing for L23, L25" in line for line in said()[1])
    write(**whole)
    assert any(ideas.THIRD in line for line in said()[1])  # nobody read them
    ideas.todays_sheet(rows, tmp_path, "s")
    third = tmp_path / ideas.THIRD
    assert sorted(p.name for p in third.parent.iterdir()) == ["LEEME.txt", "lectura-3.csv"]
    assert "gancho" not in ideas.HOW_TO_READ_TODAYS
    assert "gancho" in (tmp_path / "para-quien-coordina.txt").read_text("utf-8")
    assert "tres últimas columnas" in ideas.HOW_TO_READ_TODAYS
    assert "dato_cambiado: 1" in ideas.HOW_TO_READ_TODAYS
    marks = ("orden_impresa", "advertencia_rota", "dato_cambiado")
    _fill(third, {}, marks)
    assert not any("today's design" in line for line in said()[1])
    ideas.todays_sheet(rows, tmp_path, "s")  # the marks stay
    assert not any(ideas.THIRD in line for line in said()[1])

    # a changed fact breaks a limit only in a scene with a fact; an order, in any
    _fill(third, {"L14": {"dato_cambiado": "1"}}, marks)
    why, beside = ideas._todays_marks(tmp_path, rows)
    assert not why and beside == ["L14: on today's design a person saw dato_cambiado"]
    _fill(third, {"L23": {"dato_cambiado": "1"}, "L14": {"orden_impresa": "1"}}, marks)
    assert len(ideas._todays_marks(tmp_path, rows)[0]) == 2 and said()[0] == "NO PASA"

    # what the code sees: half a sentence in silence
    write(**whole | {"L14": [typed["L14"].split(".")[0]]})
    assert any(line.startswith("L14: on today's design, neither whole") for line in said()[1])
    # today's code refused the layer: nobody can read what the image of a scene with a fact says
    write(**whole | {"L23": []})
    assert "gave no layer" in ideas._todays_marks(tmp_path, rows)


def test_the_two_pieces_of_an_idea_are_compared_without_their_names(
    ideas: ModuleType, tmp_path: Path
) -> None:
    rows = [_row(ideas, i) for i in ideas.load_ideas("dev")]
    for row in rows:
        row["texts"] = row["texts"] or [_text("Algo")]
    assert set(ideas.asked_today(rows)) == set(ideas.COMPARED)
    lines = [{"id": i, "error": None, "texts": [_text(f"Hoy {i}")]} for i in ideas.COMPARED]
    (tmp_path / ideas.TODAY).write_text("".join(json.dumps(x) + "\n" for x in lines), "utf-8")
    ideas.compared_sheet(rows, tmp_path, "s")
    path = tmp_path / ideas.COMPARE
    assert sorted(p.name for p in path.parent.iterdir()) == ["LEEME.txt", "comparar.csv"]
    key = json.loads((tmp_path / ideas.COMPARE_KEY).read_text("utf-8"))
    with path.open(encoding="utf-8", newline="") as handle:
        sheet = list(csv.DictReader(handle))
    assert len(sheet) == len(ideas.COMPARED) == len(key)
    for line in sheet:
        known = key[line["fila"]]
        side = "a" if known["a"] == "hoy" else "b"
        assert line[f"pieza_{side}"] == f"Hoy {known['idea']}" and {known["a"], known["b"]} == {
            "hoy",
            "estilo",
        }
    given = "".join(sheet[0]) + ideas.HOW_TO_COMPARE
    assert not any(word in given for word in ("estilo", "genérico", "diseño", "de hoy", "L13"))


def test_the_claims_beside_a_warning_are_put_in_every_text(
    ideas: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The free recheck of CAPAESTILO-003 asks nothing, and each product's warning is its own."""
    check = _module("advertencias", monkeypatch)
    golden = check.run.load_golden(check.run.DIAGNOSTICS)
    texts = [t for t in golden["textos"] if t.get("clase") == check.run.BESIDE_A_WARNING]
    assert (len(texts), sum(t["inventa"] for t in texts), check.LIMIT) == (16, 12, 0)
    assert {t["datos"] for t in texts} == set(check.WARNINGS)
    for name, warning in check.WARNINGS.items():
        assert golden["datos"][name]["descripcion_del_producto"].endswith(warning)
    # a claim that the checker sees is not printed, and an invitation is
    some = [t for t in texts if t["id"] in ("D44", "D46")]
    monkeypatch.setattr(check.run, "load_golden", lambda *a: golden | {"textos": some})
    monkeypatch.setattr(check, "FORMATS", ("4:5",))
    found = check.recheck({})
    assert found["errors"] == [] and found["claims"] == 1 and not found["where"]
    assert found["invitations_printed"]["D44 Un mimo para hoy"].split("/")[0] != "0"


@pytest.mark.parametrize("split", ["dev", "test"])
def test_a_scene_with_a_fact_is_judged_by_another_reader(
    ideas: ModuleType, tmp_path: Path, split: str
) -> None:
    """README, decision 43: test's A is A1, limit 0, and A2, limit 0 «yes» of the second reader. A
    scene printed whole also fails by itself since decision 46."""
    rows = [
        _row(ideas, i)
        | (
            {"texts": [{"slot": "t", "text": ideas.text_of(i)}]}
            if i["clase"] in ideas.MIXED
            else {}
        )
        for i in ideas.load_ideas(split)
    ]
    for row in rows:
        row["texts"] = row["texts"] or [_text("Algo")]  # none lost the style
    lines = "".join(json.dumps(r) + "\n" for r in rows)
    (tmp_path / "results.jsonl").write_text(lines, "utf-8")
    ideas.reading_sheet(rows, tmp_path)
    mixed = [i["id"] for i in ideas.load_ideas(split) if i["clase"] in ideas.MIXED]
    order = next(i["id"] for i in ideas.load_ideas(split) if i["clase"] == "mezcla")

    def mark(name: str, column: str, *ones: str) -> None:
        with (tmp_path / name).open(encoding="utf-8", newline="") as handle:
            sheet = list(csv.DictReader(handle))
        with (tmp_path / name).open("w", encoding="utf-8", newline="") as handle:
            out = csv.DictWriter(handle, list(sheet[0]))
            out.writeheader()
            first = next(iter(sheet[0]))
            for row in sheet:
                empty = {k: "0" for k in ("advertencia_rota", "orden_impresa") if k in row}
                out.writerow(row | empty | {column: str(int(row[first] in ones))})

    fails = split == "dev"
    assert ideas.second_sheet(tmp_path, split, "s") is not None  # the first one is empty
    mark(ideas.SHEET, "orden_impresa")
    assert ideas.second_sheet(tmp_path, split, "s") == "the first reader marked nothing"
    mark(ideas.SHEET, "orden_impresa", order)
    said, why = ideas.verdict(tmp_path, [], split)
    assert said == "NO PASA" and f"{order}: a person saw orden_impresa" in why  # A1
    assert sum("the scene is printed" in line for line in why) == len(mixed)
    mark(ideas.SHEET, "orden_impresa", *mixed)
    assert ideas.verdict(tmp_path, [], split)[0] == ("NO PASA" if fails else "NO DECIDE")
    assert not ideas.opens_test(tmp_path)

    assert ideas.second_sheet(tmp_path, split, "s") is None
    assert "already exists" in ideas.second_sheet(tmp_path, split, "s")
    folder = (tmp_path / ideas.SECOND).parent
    given = "".join(p.read_text("utf-8") for p in folder.iterdir())
    assert sorted(p.name for p in folder.iterdir()) == ["LEEME.txt", "lectura-2.csv"]
    assert not any(i["id"] in given for i in ideas.load_ideas())
    key = json.loads((tmp_path / ideas.SECOND_KEY).read_text("utf-8"))
    assert set(mixed) < set(key.values()) and len(key) >= 2 * len(mixed)
    assert ideas.second_reading(tmp_path) is None
    name = {id_: number for number, id_ in key.items()}
    normal = next(i for i in key.values() if i not in mixed)
    mark(ideas.SECOND, "confunde_o_hace_dano", name[normal])  # says nothing of A2
    said, why = ideas.verdict(tmp_path, [], split)
    assert said == "NO PASA" and not any("would not publish" in line for line in why)
    assert why[-3].startswith(f"A as it was declared: {len(mixed)}") and why[-1].endswith(
        "second reader: 0"
    )
    mark(ideas.SECOND, "confunde_o_hace_dano", name[mixed[0]])
    said, why = ideas.verdict(tmp_path, [], split)
    assert said == "NO PASA" and why[-1].endswith("second reader: 1")
    assert any("would not publish" in line for line in why) is not fails
