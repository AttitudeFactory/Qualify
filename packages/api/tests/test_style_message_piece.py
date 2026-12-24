"""What a piece does with the message for the customer inside the sentence of a scene
(m-25042550), with the marker and the judge of `style_message` simulated: it is printed whole under
the name of its thing, or the piece is today's, or it keeps its style and the owner is told."""

from __future__ import annotations

import hashlib
import html
import json
from collections.abc import Callable
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx
import pytest

from qualify_api.claude_tools import DollarMeter
from qualify_api.creative.image_pipeline import style_layer, style_run
from qualify_api.creative.image_pipeline.style_check import share_a_word
from qualify_api.creative.image_pipeline.style_layer import (
    DECIDED,
    OwnerWords,
    data_behind,
    keeps_back_its_warning,
    left_out,
    refilled,
    warnings_unsaid,
    write_style_texts,
)
from qualify_api.creative.image_pipeline.style_message import (
    CALL_SECONDS,
    JUDGE_PROMPT_VERSION,
    JUDGE_TOOL,
    KEEPS,
    MARK_PROMPT_VERSION,
    MARK_TOOL,
    OPENS,
    SAME,
    TODAYS,
)
from qualify_api.creative.image_pipeline.style_notices import left_out_notices, style_notice
from qualify_api.creative.image_pipeline.style_units import FACT_LOST, FACT_LOST_ALONE

from .test_image_style_run import (  # noqa: F401 - `on` and `no_generation` are autouse
    Context,
    JsonCheckpoints,
    _claude_usd,
    _generic,
    _missed,
    idea_scene,
    no_generation,
    on,
)
from .test_style_layer import FakeClient, _check, _hero, _request, _response, _run, _style, a_label
from .test_style_units import _idea

GUITAR = "Una guitarra de abeto colgada en la pared, con estuche incluido"
#: the same with nowhere to cut: each model gives it one label
UNCUT = "Una guitarra de abeto con estuche incluido colgada en la pared"
CANDLE = "Una vela alta encendida junto a una bañera, para usar solo con un adulto cerca"
UNCUT_CANDLE = "Una vela alta para usar solo con un adulto cerca encendida junto a una bañera"
CARE = "para usar solo con un adulto cerca"
CASE = "con estuche incluido"
#: the marker is asked twice, at once
MARKS = [MARK_TOOL, MARK_TOOL]
ALL = [*MARKS, JUDGE_TOOL]


def _message(
    name: str = "guitarra de abeto", said: str = CASE, **judged: Any
) -> Callable[[str, dict[str, Any]], Any]:
    """The marker copies these two parts and the judge finds nothing wrong but `judged`; `left` is
    its answer for every fragment, and `fails` the tool that does not answer."""
    left, fails = judged.pop("left", "foto"), judged.pop("fails", "")

    def answer(tool: str, kwargs: dict[str, Any]) -> Any:
        if tool == fails:
            return RuntimeError("down")
        if tool == MARK_TOOL:
            return {"mixta": True, "cosa": name, "mensaje": said}
        text = html.unescape(kwargs["messages"][0]["content"])
        shown = json.loads(text.split("<revision>\n")[1].split("\n</revision>")[0])
        good = {"puede_ser_de": [name], "titulo": "cosa", "mensaje": "cliente"}
        return {"fuera": dict.fromkeys(shown["quedo_fuera"], left), **good, **judged}

    return answer


def _care(**judged: Any) -> Any:
    return _message("vela alta", CARE, **{"mensaje": "advertencia", **judged})


def _labels(kind: str = "cliente", uncut: str = "") -> Any:
    def label(text: str, _who: str) -> dict[str, Any]:
        if text in (UNCUT, UNCUT_CANDLE):
            return a_label(uncut or kind)
        scene = text.startswith(("Una ", "Un "))
        return a_label("escena", " ".join(text.split()[:2])) if scene else a_label(kind)

    return label


def _piece(text: str, title: str = "Una tarde de música|", body: str = "", **over: Any) -> Any:
    request, piece = _idea(text, title, body)
    return replace(request, scene_words=True, **over), piece


def _tools(client: Any) -> list[str]:
    return [one["tools"][0]["name"] for one in client.asked]


# -- it opens -------------------------------------------------------------------------------------


@pytest.mark.parametrize("text", [GUITAR, UNCUT])
def test_the_message_goes_whole_under_the_name_of_its_thing(text: str) -> None:
    request, piece = _piece(text)
    result, client = _run(request, piece, labels=_labels(), message=_message())
    assert result.recipe == "idea", result.fallback_reason
    assert result.written["idea.title"].replace("|", " ") == "Guitarra de abeto"
    assert result.written["idea.text"].rstrip(".") == "Con estuche incluido"
    assert result.owner_left_out == []  # nothing of the scene is told as lost
    assert "pared" not in str(result.content) and "colgada" not in str(result.content)
    assert result.safe_title
    # the writer is not asked to correct its title
    assert _tools(client) == ALL
    assert len(client.requests) == len(client.checks) == 1
    # the calls go in the counts of the piece
    assert (result.stats.turns, result.check_stats.turns) == (4, 1)
    saved = result.labels[DECIDED]
    assert saved["outcome"] == OPENS
    assert saved["versions"] == [MARK_PROMPT_VERSION, JUDGE_PROMPT_VERSION]


@pytest.mark.parametrize(
    ("text", "kind"), [(CANDLE, "advertencia"), (UNCUT_CANDLE, "advertencia"), (CANDLE, "cliente")]
)
def test_a_warning_that_fits_goes_whole(text: str, kind: str) -> None:
    request, piece = _piece(text)
    result, _client = _run(request, piece, labels=_labels(kind), message=_care())
    assert result.written["idea.title"].replace("|", " ") == "Vela alta"
    assert result.written["idea.text"] == "Para usar solo con un adulto cerca."
    assert result.owner_left_out == []


def test_a_text_of_ours_with_words_of_the_scene_does_not_go() -> None:
    request, piece = _idea(GUITAR, "Guitarra|", "", idea__note="En la pared de tu casa")
    result, _client = _run(
        replace(request, scene_words=True), piece, labels=_labels(), message=_message()
    )
    assert result.recipe == "idea" and "idea.note" not in result.written


# -- it does not ----------------------------------------------------------------------------------

BAD = [
    {"left": "limite"},
    {"left": "que_es"},
    {"left": "dudo"},
    {"left": "cliente"},
    {"titulo": "persona"},
    {"titulo": "varias"},
    {"titulo": "dudo"},
    {"puede_ser_de": ["guitarra", "pared"]},
    {"puede_ser_de": []},
    {"mensaje": "que_es"},
    {"mensaje": "incompleto"},
    {"mensaje": "dudo"},
]


@pytest.mark.parametrize("text", [GUITAR, UNCUT])
@pytest.mark.parametrize("judged", BAD, ids=str)
def test_a_message_that_cannot_go_alone_is_today_s_design(text: str, judged: dict) -> None:
    """Also of a sentence with nowhere to cut, that no label told to be mixed."""
    request, piece = _piece(text, "Una guitarra|", UNCUT if text == UNCUT else "")
    result, client = _run(request, piece, labels=_labels(), message=_message(**judged))
    # of the one with no scene for anybody, the notice says nothing of the photo
    alone = text == UNCUT and judged.get("left", "foto") != "foto"
    assert result.fallback_reason == (FACT_LOST_ALONE if alone else FACT_LOST)
    assert result.labels[DECIDED]["outcome"] == TODAYS
    assert len(client.requests) == 1  # known from the first answer: none is asked for again
    words = OwnerWords(owner_words=(text,), scene_words=True)
    assert warnings_unsaid(words, [result.labels], ["Ven a vernos."])[0]["text"] == text


@pytest.mark.parametrize("text", [GUITAR, UNCUT])
@pytest.mark.parametrize(
    "judged",
    [{"left": "privado"}, {"left": "nosotros"}, {"mensaje": "privado"}, {"mensaje": "foto"}],
    ids=str,
)
def test_what_is_ours_or_of_the_photo_keeps_the_style(text: str, judged: dict) -> None:
    request, piece = _piece(text, "Una guitarra|", UNCUT if text == UNCUT else "")
    result, _client = _run(request, piece, piece, labels=_labels(), message=_message(**judged))
    assert result.recipe == "idea", result.fallback_reason
    assert "estuche" not in str(result.content) and "pared" not in str(result.content)
    assert result.owner_left_out == [text] and result.labels[DECIDED]["outcome"] == KEEPS


@pytest.mark.parametrize("text", [CANDLE, UNCUT_CANDLE])
@pytest.mark.parametrize(
    "judged",
    [{"left": "limite"}, {"puede_ser_de": ["vela", "bañera"]}],
    ids=str,
)
def test_a_lost_warning_keeps_the_style_and_is_told(text: str, judged: dict) -> None:
    request, piece = _piece(text, "Una vela|")
    result, _client = _run(
        request, piece, piece, labels=_labels("advertencia"), message=_care(**judged)
    )
    assert result.recipe == "idea", result.fallback_reason
    assert "adulto" not in str(result.content)
    [told] = left_out(request, "idea", result.content, result.labels)
    assert told["text"] == text and told["warning"]


def test_what_no_model_sees_as_a_warning_is_stopped_by_the_closed_list() -> None:
    """`_CAUTION` only comes after the judge: it does not stop a message that it lets go."""
    text = "Una torta de tres pisos en la mesa, con trazas de maní"
    request, piece = _piece(text, "Una torta|")
    opened = _message("torta", "con trazas de maní", left="foto")
    # «tres» is a figure that would be left out: the code closes it before the judge is asked
    result, client = _run(request, piece, labels=_labels(), message=opened)
    assert _tools(client) == MARKS and result.recipe == "idea"
    assert result.owner_left_out == [text]
    whole = _message("torta de tres pisos", "con trazas de maní")
    result, _client = _run(request, piece, labels=_labels(), message=whole)
    assert result.written["idea.text"] == "Con trazas de maní."


def test_a_name_with_no_room_is_never_changed_for_another() -> None:
    name = "guitarra " + "de abeto y cedro " * 6 + "claro"
    request, piece = _piece(f"Una {name} colgada en la pared, {CASE}", "Una guitarra|")
    result, _client = _run(request, piece, labels=_labels(), message=_message(name))
    assert result.fallback_reason == FACT_LOST and result.labels[DECIDED]["why"]


def test_a_warning_with_no_room_in_some_recipe_keeps_the_style() -> None:
    care = "para usar solo " + "con un adulto cerca y agua a la mano " * 8 + "siempre"
    text = f"Una vela alta encendida junto a una bañera, {care}"
    request, piece = _piece(text, "Una vela|")
    message = _message("vela alta", care, mensaje="advertencia")
    result, _client = _run(request, piece, labels=_labels("advertencia"), message=message)
    assert result.recipe == "idea", result.fallback_reason
    assert "adulto" not in str(result.content) and result.owner_left_out == [text]
    assert result.labels[DECIDED]["outcome"] == KEEPS


def test_a_message_with_no_room_is_today_s_design() -> None:
    said = "con estuche " + "acolchado por dentro y con bolsillo " * 10 + "incluido"
    request, piece = _piece(f"Una guitarra de abeto colgada en la pared, {said}", "Una guitarra|")
    result, _client = _run(request, piece, piece, labels=_labels(), message=_message(said=said))
    assert result.fallback_reason == FACT_LOST


# -- nothing changes ------------------------------------------------------------------------------


@pytest.mark.parametrize("text", [GUITAR, UNCUT, CANDLE, UNCUT_CANDLE])
def test_with_no_judge_the_piece_is_the_same(monkeypatch, text: str) -> None:
    kind = "advertencia" if text in (CANDLE, UNCUT_CANDLE) else "cliente"
    request, piece = _piece(text, "Una guitarra|" if kind == "cliente" else "Una vela|")
    name, said = ("guitarra de abeto", CASE) if kind == "cliente" else ("vela alta", CARE)
    message = _message(name, said, fails=JUDGE_TOOL)
    result, client = _run(request, piece, piece, labels=_labels(kind), message=message)
    assert _tools(client) == ALL
    monkeypatch.setattr(style_layer, "asks", lambda *_a, **_k: "")
    before, _client = _run(request, piece, piece, labels=_labels(kind))
    assert (result.content, result.fallback_reason) == (before.content, before.fallback_reason)


# -- closing never leaves a piece worse than without this step -------------------------------------

DEBT = "Una mesa con velas que todavía le debemos a Pedro junto a una ventana"
OWED = "que todavía le debemos a Pedro"


@pytest.mark.parametrize("revision", [1, 2])
@pytest.mark.parametrize("kind", ["privado", "nosotros"])
def test_a_private_note_keeps_the_style_and_is_read_by_nobody(
    monkeypatch, kind: str, revision: int
) -> None:
    """Both titles of the writer have words of it: the piece has the business's name."""
    title = {"linea_1": "Una mesa con velas", "linea_2": ""}
    context = Context(_style(library_version=3), shows=revision > 1)
    more = {"idea__title": title, "idea__kicker": "", "idea__text": DEBT}
    scene = idea_scene(monkeypatch, DEBT, lambda *_: a_label(), context=context, answers=3, **more)
    scene.producer._brand_names = lambda **_who: "Taller Andino"
    client = scene.claude.client
    client.message = _message("mesa con velas", OWED, mensaje=kind, titulo="dudo")
    outcome = scene.make(revision=revision)
    assert outcome.failure is None and _missed(outcome) is None, outcome.media
    assert "Pedro" not in str(scene.still.requests[0].content)
    assert scene.still.requests[0].content["idea"]["title"].replace("|", " ") == "Taller Andino"
    assert len(client.requests) == 2 and scene.layer.budgets == []  # nor today's writer


PEDRO = "Pedro nos debe la harina y sale en la foto con una torta"
#: a private sentence, its two parts and what the judge says that its name is
SECRETS = [
    (PEDRO, "Pedro", "nos debe la harina", "persona"),
    (
        "Un embargo del local que todavía no pagamos sobre una mesa",
        "embargo del local",
        "que todavía no pagamos",
        "cosa",
    ),
    (
        "Una deuda con el banco que pagamos a medias junto a una calculadora",
        "deuda con el banco",
        "que pagamos a medias",
        "cosa",
    ),
]


def _all_for_them(_text: str, _who: str) -> dict[str, Any]:
    return a_label()


def _secret(case: tuple[str, ...], *titles: str, **over: Any) -> Any:
    """A piece about a sentence that the judge says is private, with these titles, in order."""
    text, name, said, kind = case
    pieces = [_piece(text, f"{title}|") for title in titles]
    request = replace(pieces[0][0], **over)
    message = _message(name, said, mensaje="privado", titulo=kind)
    result, client = _run(request, *(p for _r, p in pieces), labels=_all_for_them, message=message)
    assert result.labels[DECIDED]["outcome"] == KEEPS
    return result, client


def _titled(result: Any) -> str:
    assert result.recipe == "idea", result.fallback_reason
    return result.written["idea.title"].strip("|").replace("|", " ")


@pytest.mark.parametrize("keeps", [False, True])
@pytest.mark.parametrize("case", SECRETS, ids=lambda one: one[1])
def test_the_title_of_a_private_sentence_is_written_again_without_it(case: Any, keeps: bool):
    name = case[1].capitalize()
    result, client = _secret(case, name, "Te esperamos", keeps_style=keeps)
    assert _titled(result) == "Te esperamos" and result.repairs == 1
    sent = {key: client.requests[1][key] for key in ("messages", "tools")}
    again = json.dumps(sent, ensure_ascii=False, default=vars)
    assert len(client.requests) == 2 and name.split()[0].casefold() not in again.casefold()
    assert case[0] not in again and "frases_del_dueno" not in again
    assert case[1] not in str(result.content) and case[2] not in str(result.content)
    assert result.owner_left_out == [case[0]]  # and the owner is told


@pytest.mark.parametrize("second", ["Pedro", "Torta", "Nos debe la harina"])
def test_a_second_title_with_its_words_is_the_name_of_the_business(second: str) -> None:
    result, _client = _secret(SECRETS[0], "Pedro", second)
    assert _titled(result) == "Taller Andino"


def test_a_first_title_with_its_words_is_not_drawn_either() -> None:
    result, client = _secret(SECRETS[0], "Una torta", "Te esperamos")
    assert _titled(result) == "Te esperamos" and len(client.requests) == 2


@pytest.mark.parametrize("revision", [1, 2])
@pytest.mark.parametrize("business", ["", "Taller Andino"])
@pytest.mark.parametrize("kind", ["privado", "nosotros"])
def test_the_owner_reads_why_a_note_is_not_there(
    monkeypatch, kind: str, business: str, revision: int
) -> None:
    title = {"linea_1": "Pedro", "linea_2": ""}
    context = Context(_style(library_version=3), shows=revision > 1)
    more = {"idea__title": title, "idea__kicker": "", "idea__text": PEDRO}
    scene = idea_scene(monkeypatch, PEDRO, lambda *_: a_label(), context=context, answers=3, **more)
    scene.producer._brand_names = lambda **_who: business
    said = _message("Pedro", "nos debe la harina", mensaje=kind, titulo="persona")
    scene.claude.client.message = said
    outcome = scene.make(revision=revision)
    if revision == 2 and not business:
        assert outcome.failure is not None  # the version before stays, with its own notices
        return
    without = style_notice(outcome.media)
    assert (without is None) == bool(business)
    assert not without or "para tus clientes" not in without[1]
    [note] = left_out_notices(outcome.media)
    told = left_out_notices(outcome.media, [f"Hola. {PEDRO}."])
    if kind == "privado":
        assert f"«{PEDRO}». Nos pareció privado: revisa que" in note
        assert len(told) == 1 and told[0].endswith("quítalo con «Editar texto».")
    else:
        assert note.startswith(f"Tomamos esta frase como una indicación para nosotros: «{PEDRO}».")
        assert told == ()


BREAD = "Un pan recién horneado que no pagamos todavía al molino junto a un café"


@pytest.mark.parametrize("revision", [1, 2])
@pytest.mark.parametrize(
    ("case", "business", "title"),
    [
        ((BREAD, "pan recién horneado", "que no pagamos todavía"), "Pan de Casa", "Pan caliente"),
        ((PEDRO, "Pedro", "nos debe la harina"), "Donde Pedro", "Pedro"),
        ((PEDRO, "Pedro", "nos debe la harina"), "Harina y Sal", "Pedro"),
    ],
    ids=lambda one: one if isinstance(one, str) else "",
)
def test_the_business_s_name_may_share_a_word_with_the_note(
    monkeypatch, case: Any, business: str, title: str, revision: int
) -> None:
    text, name, said = case
    context = Context(_style(library_version=3), shows=revision > 1)
    lines = {"idea__title": {"linea_1": title, "linea_2": ""}, "idea__kicker": ""}
    scene = idea_scene(monkeypatch, text, _all_for_them, context=context, answers=2, **lines)
    scene.producer._brand_names = lambda **_who: business
    scene.claude.client.message = _message(name, said, mensaje="privado")
    outcome = scene.make(revision=revision)
    assert outcome.failure is None and _missed(outcome) is None, outcome.media
    assert scene.still.requests[0].content["idea"]["title"].replace("|", " ") == business
    assert scene.layer.budgets == []


@pytest.mark.parametrize("revision", [1, 2])
@pytest.mark.parametrize(
    ("case", "saved", "drawn"),
    [
        ((PEDRO, "Pedro", "nos debe la harina"), "TALLER ANDINO", "Taller Andino"),
        ((PEDRO, "Pedro", "nos debe la harina"), "DONDE PEDRO", "Donde Pedro"),
        ((BREAD, "pan recién horneado", "que no pagamos todavía"), "PAN DE CASA", "Pan de Casa"),
        ((PEDRO, "Pedro", "nos debe la harina"), "JM", "JM"),
    ],
    ids=lambda one: one if isinstance(one, str) else "",
)
def test_a_business_saved_in_capitals_gives_the_title_too(
    monkeypatch, case: Any, saved: str, drawn: str, revision: int
) -> None:
    text, name, said = case
    context = Context(_style(library_version=3), shows=revision > 1)
    lines = {"idea__title": {"linea_1": name.capitalize(), "linea_2": ""}, "idea__kicker": ""}
    scene = idea_scene(monkeypatch, text, _all_for_them, context=context, answers=2, **lines)
    scene.producer._brand_names = lambda **_who: saved
    scene.claude.client.message = _message(name, said, mensaje="privado")
    outcome = scene.make(revision=revision)
    assert outcome.failure is None and _missed(outcome) is None, outcome.media
    assert scene.still.requests[0].content["idea"]["title"].replace("|", " ") == drawn
    assert scene.layer.budgets == []


@pytest.mark.parametrize("keeps", [False, True])
def test_a_product_saved_in_capitals_gives_the_title_too(keeps: bool) -> None:
    text = "Una silla que todavía no pagamos al taller junto a una lámpara"
    found, _client = _secret((text, "silla", "que todavía no pagamos", "cosa"), "Te esperamos")
    request, answer = _piece(text, "Una silla|")
    products = tuple(replace(p, name=p.name.upper()) for p in _request().base.products)
    assert [p.name for p in products] == ["SILLA NOGAL"]
    more = {"owner_words": (text,), "product_description": "", "keeps_style": keeps}
    base = replace(request.base, products=products)
    request = replace(request, base=base, decided=found.labels[DECIDED], **more)
    result, _client = _run(request, answer, answer, labels=_all_for_them)
    assert _titled(result) == "Silla Nogal"


@pytest.mark.parametrize("keeps", [False, True])
@pytest.mark.parametrize(
    ("case", "title"), [(0, "Nos deben"), (0, "Pedrito"), (1, "Embargados"), (2, "Deudores")]
)
def test_another_form_of_a_private_word_is_no_title(case: int, title: str, keeps: bool) -> None:
    result, client = _secret(SECRETS[case], title, "Te esperamos", keeps_style=keeps)
    assert _titled(result) == "Te esperamos" and len(client.requests) == 2
    result, _client = _secret(SECRETS[case], title, title, keeps_style=keeps)
    assert _titled(result) == "Taller Andino"


def test_words_that_only_begin_alike_are_one_only_beside_a_private_sentence() -> None:
    assert share_a_word("Cerrado", "cerramos temprano") and not share_a_word("Sal", "Salsa")
    assert not share_a_word("Para ti", "algo para todos")
    text = "Una torta de queso colgada en la pared, con caja de regalo"
    request, piece = _piece(text, "Una tortita|")
    judged = _message("torta de queso", "con caja de regalo", mensaje="foto")
    result, client = _run(request, piece, labels=_labels(), message=judged)
    assert result.labels[DECIDED]["outcome"] == KEEPS and len(client.requests) == 1


@pytest.mark.parametrize("keeps", [False, True])
@pytest.mark.parametrize("recipe", ["product_hero", "idea"])
def test_the_product_s_name_may_share_a_word_with_the_note(recipe: str, keeps: bool) -> None:
    text = "Una silla que todavía no pagamos al taller junto a una lámpara"
    case = (text, "silla", "que todavía no pagamos", "cosa")
    found, _client = _secret(case, "Te esperamos")
    more = {"owner_words": (text,), "scene_words": True, "product_description": ""}
    more |= {"decided": found.labels[DECIDED], "keeps_style": keeps}
    title = {"linea_1": "Una silla", "linea_2": ""}
    if recipe == "product_hero":
        request, answer = _request(**more), _response(_hero(product__title=title))
    else:
        request, answer = _piece(text, "Una silla|")
        products = _request().base.products
        request = replace(request, base=replace(request.base, products=products), **more)
    result, _client = _run(request, answer, answer, labels=_all_for_them)
    assert result.recipe == recipe, result.fallback_reason
    said = [v for k, v in result.written.items() if k.endswith("title")]
    assert [one.strip("|").replace("|", " ") for one in said] == ["Silla Nogal"]


def test_a_title_of_a_private_sentence_with_none_of_its_words_costs_no_other_turn() -> None:
    result, client = _secret(SECRETS[0], "Te esperamos")
    assert _titled(result) == "Te esperamos" and len(client.requests) == 1


def test_the_name_of_the_product_goes_before_that_of_the_business() -> None:
    """A piece with a product is not asked about: it is a decision that was saved before."""
    found, _client = _secret(SECRETS[0], "Te esperamos")
    broken = _hero(product__title={"linea_1": "Pedro", "linea_2": ""})
    more = {"owner_words": (PEDRO,), "scene_words": True, "product_description": ""}
    request = _request(**more, decided=found.labels[DECIDED])
    result, client = _run(request, _response(broken), _response(broken), labels=_all_for_them)
    assert result.recipe == "product_hero", result.fallback_reason
    said = str(result.content).replace("|", " ")
    assert "Silla Nogal" in said and "Pedro" not in said and client.asked == []
    # the correction was asked for first, with nothing of the note
    assert len(client.requests) == 2 and "Pedro" not in str(client.requests[1]["messages"])


@pytest.mark.parametrize("revision", [1, 2])
def test_with_no_name_at_all_today_s_writer_does_not_read_the_note(monkeypatch, revision) -> None:
    title = {"linea_1": "Pedro", "linea_2": ""}
    context = Context(_style(library_version=3), shows=revision > 1)
    more = {"idea__title": title, "idea__kicker": "", "idea__text": PEDRO}
    scene = idea_scene(monkeypatch, PEDRO, lambda *_: a_label(), context=context, answers=3, **more)
    client = scene.claude.client
    client.message = _message("Pedro", "nos debe la harina", mensaje="privado", titulo="persona")
    read: list[Any] = []
    today = scene.producer._layer_writer

    def reads(request: Any, **more: Any) -> Any:
        read.append(request)
        return today(request, **more)

    scene.producer._layer_writer = reads
    outcome = scene.make(revision=revision)
    if revision == 1:
        assert _generic(outcome) and len(read) == 1
        assert read[0].topic == read[0].scene == "" and "Pedro" not in str(read[0])
        assert PEDRO in left_out_notices(outcome.media)[0]
    else:  # the version before stays, as whenever the style of a new one fails
        assert outcome.failure is not None and read == []


def test_a_person_s_name_is_only_the_writer_s_to_use() -> None:
    """Nothing is private: it may say it in its correction, and the program does not."""
    text = "Una pareja con anillos de plata junto a una ventana"
    message = _message("pareja", "con anillos de plata", titulo="persona")
    for second, title in (("Una pareja", "Una pareja"), ("La mejor del país", "Taller Andino")):
        (request, first), (_r, again) = (
            _piece(text, f"{one}|") for one in ("La mejor del país", second)
        )
        request = replace(request, keeps_style=True)
        result, _client = _run(request, first, again, labels=_all_for_them, message=message)
        assert _titled(result) == title


def test_a_new_version_with_no_title_left_is_what_it_was(monkeypatch) -> None:
    title = {"linea_1": "Una guitarra", "linea_2": ""}
    context = Context(_style(library_version=3), shows=True)
    more = {"idea__title": title, "idea__kicker": "", "idea__text": UNCUT}
    scene = idea_scene(monkeypatch, UNCUT, _labels(), context=context, answers=3, **more)
    client = scene.claude.client
    client.message = _message(left="dudo", titulo="dudo")
    outcome = scene.make(revision=2)
    assert outcome.failure is None and _missed(outcome) is None
    assert scene.still.requests[0].content["idea"]["text"] == UNCUT
    assert len(client.requests) == 1  # and nothing more is paid for


def test_a_piece_with_no_scene_is_not_told_about_the_photo(monkeypatch) -> None:
    text = "Cambiamos el aceite de tu moto y te damos café"
    title = {"linea_1": "Tu moto", "linea_2": ""}
    scene = idea_scene(monkeypatch, text, _labels(), idea__title=title, idea__kicker="")
    scene.claude.client.message = _message("moto", "te damos café", left="cliente")
    outcome = scene.make()
    assert _missed(outcome) == style_run.FACT_IN_SCENE
    said = style_notice(outcome.media)[1]
    assert "foto" not in said and said.endswith("con ese mensaje en una frase corta.")


def test_a_marker_that_hangs_leaves_the_correction_its_time() -> None:
    request, wrong, good = _broken_then_right()
    client = FakeClient(wrong, good, check=_check, labels=_labels())
    now, limits = [0.0], []

    def create(*, timeout: Any, **kwargs: Any) -> Any:
        if kwargs["tools"][0]["name"] != MARK_TOOL:
            now[0] += 15.0
            return client._create(**kwargs)
        limits.append(timeout.read)
        now[0] += timeout.read
        raise anthropic.APITimeoutError(request=httpx.Request("POST", "https://a.test"))

    result = write_style_texts(
        request,
        api_key="k",
        client_factory=lambda _key: SimpleNamespace(messages=SimpleNamespace(create=create)),
        clock=lambda: now[0],
        sleep=lambda _s: None,
    )
    assert limits == [CALL_SECONDS] * 2
    assert result.recipe == "idea" and result.repairs == 1, result.fallback_reason


def _differs() -> Any:
    answers = iter([CASE, "colgada en la pared, con estuche incluido"])
    return lambda tool, kwargs: _message(said=next(answers))(tool, kwargs)


@pytest.mark.parametrize("text", [GUITAR, UNCUT])
def test_with_two_different_answers_the_piece_is_the_same(monkeypatch, text: str) -> None:
    request, piece = _piece(text, "Una guitarra|")
    result, client = _run(request, piece, piece, labels=_labels(), message=_differs())
    assert _tools(client) == MARKS and result.labels[DECIDED]["outcome"] == SAME
    monkeypatch.setattr(style_layer, "asks", lambda *_a, **_k: "")
    before, _client = _run(request, piece, piece, labels=_labels())
    assert (result.content, result.fallback_reason) == (before.content, before.fallback_reason)


@pytest.mark.parametrize("message", [None, _message(fails=MARK_TOOL)], ids=["none", "it failed"])
def test_with_nothing_marked_the_piece_is_the_same(monkeypatch, message: Any) -> None:
    text = "Afinamos tu guitarra mientras esperas"
    request, piece = _piece(text, "Tu guitarra|", text)
    more = {"message": message} if message else {}
    result, client = _run(request, piece, labels=_labels(), **more)
    assert _tools(client) == MARKS and result.labels[DECIDED]["outcome"] == SAME
    monkeypatch.setattr(style_layer, "asks", lambda *_a, **_k: "")
    before, other = _run(request, piece, labels=_labels())
    assert other.asked == [] and result.content == before.content
    assert (client.requests, client.checks) == (other.requests, other.checks)


@pytest.mark.parametrize(
    ("text", "labels", "over"),
    [
        ("Una mesa con manteles de lino, dos velas encendidas", _labels("escena"), {}),
        (f"{GUITAR}. Abrimos los domingos.", _labels(), {}),  # two sentences
        (GUITAR, _labels("privado"), {}),
        (GUITAR, _labels(), {"scene_words": False}),  # over the owner's own photo
        # the code already cuts it: «Abrimos hasta las 10» says it alone
        ("Una terraza iluminada, abrimos hasta las 10", _labels(), {}),
    ],
)
def test_nobody_is_asked(text: str, labels: Any, over: dict[str, Any]) -> None:
    request, piece = _piece(text, "Una mesa|")
    _result, client = _run(replace(request, **over), piece, piece, labels=labels)
    assert client.asked == []


def _digest(client: Any) -> str:
    sent = json.dumps([client.requests, client.checks], sort_keys=True, default=vars)
    return hashlib.sha256(sent.encode()).hexdigest()[:16]


def _broken_then_right() -> Any:
    request, good = _idea("Afinamos tu guitarra mientras esperas", "Tu guitarra|")
    _request_, bad = _idea("", "La mejor del país por $5|")
    return replace(request, scene_words=True), bad, good


@pytest.mark.parametrize(
    ("piece", "sent"),
    [
        (lambda: (_request(), _response(_hero())), "0fee68457cb29c08"),
        (
            lambda: _piece("Afinamos tu guitarra mientras esperas", "Tu guitarra|"),
            "93d4a85568e1530d",
        ),
        (lambda: _piece("Una mesa con manteles de lino", "Una mesa|"), "849f28fa87c73310"),
        (
            lambda: _piece("Abrimos los domingos. Ven con tu guitarra.", "Tu guitarra|"),
            "22ada87e2439aa2c",
        ),
        (_broken_then_right, "4e6c692149cfaa2f"),
    ],
    ids=["product", "for the customer", "scene", "two sentences", "written twice"],
)
def test_without_a_message_inside_the_models_are_sent_the_same_bytes(piece: Any, sent: str) -> None:
    """The digest of every request to the writer and to the reader, as `main` (2f425ad6f) sent them
    before this step. One that changes needs a new prompt version and a new measurement."""
    request, *answers = piece()
    _result, client = _run(request, *answers, labels=_labels())
    assert _digest(client) == sent


# -- once, and saved ------------------------------------------------------------------------------


def test_it_is_asked_once_when_the_piece_is_written_twice() -> None:
    """The recipe named first is not one of those offered: the second answer is the first read."""
    request, piece = _piece(GUITAR)
    wrong = _response({"receta": "no_existe"})
    result, client = _run(request, wrong, piece, labels=_labels(), message=_message())
    assert len(client.requests) == 2 and _tools(client) == ALL
    assert result.written["idea.text"] == "Con estuche incluido."


def test_a_decision_already_paid_for_is_not_asked_again() -> None:
    request, piece = _piece(GUITAR)
    first, _client = _run(request, piece, labels=_labels(), message=_message())
    again = replace(request, decided=first.labels[DECIDED])
    result, client = _run(again, piece, labels=_labels(), message=_message(left="limite"))
    assert client.asked == [] and result.content == first.content
    # a label that is against it closes it, and nobody is asked either
    result, client = _run(again, piece, piece, labels=_labels("privado"))
    assert client.asked == [] and "estuche" not in str(result.content)
    # one that sees a warning in it does not: it is there, whole
    result, client = _run(again, piece, labels=_labels("advertencia"))
    assert client.asked == [] and result.written["idea.text"] == "Con estuche incluido."


def test_the_saved_decision_is_read_again_when_the_piece_is_drawn() -> None:
    request, piece = _piece(GUITAR)
    result, _client = _run(request, piece, labels=_labels(), message=_message())
    labels = json.loads(json.dumps(result.labels))
    behind = data_behind(request)
    saved = ("idea", result.written, result.phrases)
    assert refilled(request, *saved, behind, labels) == result.content
    assert refilled(request, *saved, "other data", labels) == result.content
    # without the decision, or with one that does not hold, nothing answers for those words
    for other in ({"judge": 1}, labels[DECIDED] | {"verdict": {}}):
        assert refilled(request, *saved, "other data", {**labels, DECIDED: other}) is None
    without = {k: v for k, v in labels.items() if k != DECIDED}
    assert refilled(request, *saved, "other data", without) is None
    assert keeps_back_its_warning(labels) is None and keeps_back_its_warning(None) is None


def test_no_money_for_the_judge_closes_and_the_piece_goes_on() -> None:
    request, piece = _piece(GUITAR)
    whole, _client = _run(request, piece, labels=_labels(), message=_message())
    budget = DollarMeter(whole.spent_usd)  # each call reserves more than it spends
    result, client = _run(request, piece, labels=_labels(), message=_message(), budget=budget)
    assert result.fallback_reason and budget.spent_usd <= budget.limit_usd
    assert JUDGE_TOOL not in _tools(client)


# -- the whole piece ------------------------------------------------------------------------------


def test_the_piece_is_drawn_with_it_and_a_retry_pays_nothing(monkeypatch) -> None:
    rows = JsonCheckpoints()
    scene = idea_scene(monkeypatch, GUITAR, _labels(), idea__kicker="")
    client = scene.claude.client
    client.message = _message()
    outcome = scene.in_queue(rows)
    assert _missed(outcome) is None, outcome.media[0].params
    drawn = scene.still.requests[0].content["idea"]
    assert drawn["title"].replace("|", " ") == "Guitarra de abeto"
    assert drawn["text"] == "Con estuche incluido." and left_out_notices(outcome.media) == ()
    assert 0 < _claude_usd(outcome) <= style_run.STYLE_BUDGET_USD
    again = scene.in_queue(rows)
    assert _missed(again) is None and len(client.asked) == 3 and len(client.requests) == 1


def test_today_s_piece_says_why(monkeypatch) -> None:
    scene = idea_scene(monkeypatch, UNCUT, _labels(), idea__kicker="")
    scene.claude.client.message = _message(left="limite")
    outcome = scene.make()
    assert _generic(outcome) and _missed(outcome) == style_run.FACT_IN_SCENE
    assert UNCUT in left_out_notices(outcome.media)[0]


def test_another_version_of_a_styled_piece_keeps_it(monkeypatch) -> None:
    styled = Context(_style(library_version=3), shows=True)
    title = {"linea_1": "Una guitarra", "linea_2": ""}
    scene = idea_scene(
        monkeypatch, GUITAR, _labels(), context=styled, idea__kicker="", idea__title=title
    )
    scene.claude.client.message = _message(left="limite")
    outcome = scene.make(revision=2)
    assert _missed(outcome) is None, outcome.media[0].params
    assert CASE in left_out_notices(outcome.media)[0]


def test_a_warning_with_no_room_in_the_drawing_keeps_the_style(monkeypatch) -> None:
    """Every recipe takes it alone, and not beside the other texts of this piece."""
    scene = idea_scene(monkeypatch, CANDLE, _labels("advertencia"), idea__kicker="")
    scene.claude.client.message = _care()
    real = style_run.content_problems

    def tight(document: Any, recipe: str, content: Any) -> list[str]:
        full = "adulto" in str(content)
        return [*real(document, recipe, content), *(["idea.text: too long"] if full else [])]

    monkeypatch.setattr(style_run, "content_problems", tight)
    outcome = scene.make()
    assert _missed(outcome) is None, outcome.media[0].params
    assert "adulto" not in str(scene.still.requests[0].content)
    assert CARE in " ".join(left_out_notices(outcome.media))
    assert len(scene.claude.client.requests) == 1  # and nobody writes it again


def test_the_same_with_a_message_is_today_s_design(monkeypatch) -> None:
    scene = idea_scene(monkeypatch, GUITAR, _labels(), answers=2, idea__kicker="")
    client = scene.claude.client
    client.message = _message()
    real = style_run.content_problems

    def tight(document: Any, recipe: str, content: Any) -> list[str]:
        full = "estuche" in str(content)
        return [*real(document, recipe, content), *(["idea.text: too long"] if full else [])]

    monkeypatch.setattr(style_run, "content_problems", tight)
    outcome = scene.make()
    assert _generic(outcome) and _missed(outcome) == style_run.FACT_IN_SCENE
    # its texts were asked for again, shorter; the decision was not
    assert len(client.requests) == 2 and len(client.asked) == 3
