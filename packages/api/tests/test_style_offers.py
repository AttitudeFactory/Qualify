"""An offer of the owner's never goes on the image without the sentence that they typed beside it,
which may be its condition, and a sentence that the program puts goes only with all the others
(m-25042550)."""

from __future__ import annotations

import random
from types import SimpleNamespace
from typing import Any

import pytest

from qualify_api.creative.image_pipeline import style_run
from qualify_api.creative.image_pipeline.style_check import offers_in
from qualify_api.creative.image_pipeline.style_layer import (
    drawable_document,
    left_out,
    still_stands,
)
from qualify_api.creative.image_pipeline.style_notices import (
    LEFT_OUT_PARAM,
    before_the_review,
    left_out_notices,
)
from qualify_api.creative.image_pipeline.style_units import is_told, not_told

from .test_image_style_run import no_generation, on  # noqa: F401 - autouse
from .test_style_layer import _run
from .test_style_lost_sentences import _all, _by, _lost, _notes, _written
from .test_style_units import _idea

OFFER = "Descuento del 20 % en tortas."
REWORDED = "Tortas con descuento del 20 % en Marte."
CONDITIONS = (
    "Pagando en efectivo.",
    "Con reserva previa.",
    "Para socios.",
    "Trae tu carné.",
    "Solo en la sede del centro.",
    "Llevando dos.",
    "Presenta este mensaje.",
    "Mayores de 60.",
)
SOUP = "Hacemos pan de maíz en horno de leña."


def _piece(topic: str, text: str, label: Any = None, **more: Any) -> tuple[Any, list[str], Any]:
    request, result, _client = _written(topic, text, label or _all("cliente"), **more)
    left = left_out(request, result.recipe, result.content, result.labels) if result.recipe else []
    return result, [str(one["text"]) for one in left], left


@pytest.mark.parametrize("condition", CONDITIONS)
@pytest.mark.parametrize("before", [True, False])
@pytest.mark.parametrize("text", [REWORDED, OFFER, "Descuento del 20 %.", "Ven a vernos."])
def test_an_offer_never_goes_without_what_is_beside_it(
    condition: str, before: bool, text: str
) -> None:
    topic = f"{condition} {OFFER}" if before else f"{OFFER} {condition}"
    result, told, left = _piece(topic, text)
    assert "20" not in str(result.written), result.written
    assert told == [topic]  # both, in the order in which they were typed
    [note] = left_out_notices([SimpleNamespace(params={LEFT_OUT_PARAM: left})])
    assert note == (
        f"No pusimos en la imagen esto que escribiste: «{topic.removesuffix('.')}». Va junto: una "
        "sola parte podría confundir. Si es para tus clientes, agrégalo completo con «Cambiar el "
        "texto de la imagen»."
    )


@pytest.mark.parametrize("condition", CONDITIONS)
def test_with_its_condition_the_offer_goes(condition: str) -> None:
    result, told, _left = _piece(f"{OFFER} {condition}", f"{OFFER} {condition}")
    if result.written.get("idea.text"):  # each has its own proof
        assert result.written["idea.text"] == f"{OFFER} {condition}" and told == []
    else:
        assert told == [f"{OFFER} {condition}"]


def test_alone_the_offer_goes_in_their_words() -> None:
    for text in (OFFER, "Tortas en Marte."):
        result, told, _left = _piece(OFFER, text)
        assert result.written["idea.text"] == OFFER and told == []


@pytest.mark.parametrize(
    ("topic", "text", "printed", "told"),
    [
        # what is beside it is all there: the third one is only quoted
        (f"{OFFER} Pagando en efectivo. {SOUP}", None, None, None),
        # one that is not beside the offer may go alone
        (f"{OFFER} Pagando en efectivo. {SOUP}", SOUP, SOUP, [f"{OFFER} Pagando en efectivo."]),
        (f"{SOUP} {OFFER} Pagando en efectivo.", SOUP, SOUP, [f"{OFFER} Pagando en efectivo."]),
        # and so may the offer of none of them
        (
            f"Pagando en efectivo. {OFFER} Para socios.",
            OFFER,
            None,
            [f"Pagando en efectivo. {OFFER} Para socios."],
        ),
    ],
)
def test_of_three_sentences(topic: str, text: Any, printed: Any, told: Any) -> None:
    result, left, _entries = _piece(topic, text or f"{OFFER} Pagando en efectivo.")
    if text is None:
        assert "20" not in str(result.written) or left == [SOUP]
        return
    assert result.written.get("idea.text") == printed and left == told


def test_two_offers_go_out_together_when_one_loses_what_it_had() -> None:
    topic = f"{OFFER} Café gratis con cada torta. Trae tu carné."
    result, told, _left = _piece(topic, f"{OFFER} Café gratis con cada torta.")
    assert "idea.text" not in result.written and told == [topic]


def test_an_order_between_them_does_not_part_them() -> None:
    label = _by({"Ponle": "app", "Que no": "app"})
    for order in ("Ponle fondo azul.", "Que no salga gente en la foto."):
        result, told, _left = _piece(f"{OFFER} {order} Pagando en efectivo.", OFFER, label)
        assert "idea.text" not in result.written
        assert f"{OFFER} Pagando en efectivo." in told


def test_a_sentence_of_theirs_is_put_only_with_all_the_others() -> None:
    """With no offer too: nobody knows which one is a condition of which."""
    bound = "Encuadernamos tesis universitarias en tapa dura."
    result, told, _left = _piece(f"{bound} Pregunta por los colores.", "Encuadernamos en Marte.")
    assert "idea.text" not in result.written and not result.program_words
    assert told == [bound, "Pregunta por los colores."]
    result, told, _left = _piece(bound, "Encuadernamos en Marte.")
    assert result.written["idea.text"] == bound and result.program_words == ["idea.text"]


@pytest.mark.parametrize("kind", ["consejo", "cliente"])
@pytest.mark.parametrize("text", ["Sin gente en la foto de Marte.", ""])
def test_an_instruction_about_the_photo_is_never_put_by_the_program(kind: str, text: str) -> None:
    order = "Que no salga gente en la foto"
    result, told, _left = _piece(order, text, _all(kind))
    assert "salga" not in str(result.written)
    if result.recipe:
        assert told == [order]


def test_a_piece_saved_with_the_offer_alone_does_not_stand() -> None:
    topic = f"{OFFER} Pagando en efectivo."
    request, result, _client = _written(topic, "", _all("cliente"))
    phrases = {**result.phrases, OFFER: [{"frase": OFFER, "tipo": ""}]}
    written = {**result.written, "idea.text": OFFER}
    assert not still_stands(request, result.recipe, written, phrases, result.labels)


@pytest.mark.parametrize("narrow", [True, False])
def test_what_has_no_room_in_the_drawing_takes_out_what_the_program_put(
    monkeypatch: pytest.MonkeyPatch, narrow: bool
) -> None:
    bound, colours = "Encuadernamos tesis universitarias en tapa dura.", "Pregunta por el color."
    request, answer = _idea(
        f"{bound} {colours}", "Un rato|para ti", "Encuadernamos en Marte.", idea__note=colours
    )
    result, _client = _run(request, answer, answer, labels=_all("cliente"))
    assert result.program_words == ["idea.text"] and result.written["idea.note"] == colours

    def problems(_document: Any, _recipe: str, content: Any) -> list[str]:
        return ["no room"] if narrow and content["idea"].get("note") else []

    monkeypatch.setattr(style_run, "content_problems", problems)
    plan = SimpleNamespace(document=drawable_document(request.style), request=request)
    names = ("recipe", "written", "phrases", "labels", "program_words")
    texts = {name: getattr(result, name) for name in names}
    content, _broken, no_room = style_run._fitted(plan, texts, dict(result.content))
    assert ("text" not in content["idea"]) is narrow
    assert no_room.keys() == ({"idea.note", "idea.text"} if narrow else set())


def test_the_notice_goes_on_with_what_is_missing() -> None:
    _result, _told, [entry] = _piece(f"{OFFER} Pagando en efectivo.", "Ven a vernos.")

    def note(*caption: str) -> tuple[str, ...]:
        return left_out_notices([SimpleNamespace(params={LEFT_OUT_PARAM: [entry]})], caption)

    [only] = note(OFFER)
    assert "«Pagando en efectivo»" in only and "20 %" not in only
    assert note(f"{OFFER} Pagando en efectivo.") == note("Pagando en efectivo.", OFFER) == ()
    assert is_told(entry, [OFFER, "Pagando en efectivo."]) and not is_told(entry, [OFFER])
    left = not_told(entry, [OFFER])
    assert left is not None and left["text"] == "Pagando en efectivo." and "each" not in left


def test_a_long_offer_is_quoted_with_its_condition() -> None:
    offer = f"Descuento del 20 % en tortas de {'zanahoria, ' * 12}nuez."
    _result, _told, left = _piece(f"{offer} Pagando en efectivo. {SOUP}", "Ven a vernos.")
    [note] = left_out_notices([SimpleNamespace(params={LEFT_OUT_PARAM: left})])
    assert f"{offer} Pagando en efectivo»" in note
    assert note == (
        "No pusimos en la imagen 3 frases que escribiste. Estas van juntas: "
        f"«{offer} Pagando en efectivo». Una sola podría confundir. Cuando las agregues, verás la "
        "siguiente. Si son para tus clientes, agrégalas juntas al texto de la publicación con "
        "«Editar texto»."
    )
    crear = before_the_review(
        note, "Revisar y aprobar", "Pedir otra versión", "Regenerar", "Por aprobar"
    )
    assert "toca «Revisar y aprobar» y agrégalas juntas al texto de la publicación" in crear


TWO = ("Con reserva previa.", "La segunda copa va por la casa.")


def _both_refused(topic: str, text: str, note: str) -> tuple[Any, list[str]]:
    request, answer = _idea(topic, "Un rato|para ti", text, idea__note=note)
    result, _client = _run(request, answer, answer, labels=_all("cliente"))
    left = left_out(request, result.recipe, result.content, result.labels) if result.recipe else []
    return result, [str(one["text"]) for one in left]


@pytest.mark.parametrize("in_order", [True, False])
@pytest.mark.parametrize("note_first", [True, False])
def test_two_that_wait_for_each_other_are_put_together(in_order: bool, note_first: bool) -> None:
    offer = TWO[1] if note_first else "La copa va por la casa."  # the note takes 30 characters
    said = (TWO[0], offer)
    reworded = ("Haz tu reserva previa en Marte.", "La copa va por la casa en Marte.")
    text, note = reworded[::-1] if note_first else reworded
    result, told = _both_refused(" ".join(said if in_order else said[::-1]), text, note)
    slots = ("idea.note", "idea.text") if note_first else ("idea.text", "idea.note")
    assert tuple(result.written.get(slot) for slot in slots) == said, result.why_dropped
    assert told == [] and sorted(result.program_words) == ["idea.note", "idea.text"]


def test_when_one_of_the_two_cannot_none_is_put() -> None:
    long = f"Con reserva previa {'muy ' * 60}temprana."
    result, told = _both_refused(
        f"{long} {TWO[1]}", "Haz tu reserva previa en Marte.", "La segunda copa en Marte."
    )
    assert not result.program_words and "copa" not in str(result.written)
    assert told == [f"{long} {TWO[1]}"]
    # nor when only one of them was said in other words
    result, told = _both_refused(" ".join(TWO), "La segunda copa en Marte.", "")
    assert not result.program_words and told == [" ".join(TWO)]


@pytest.mark.parametrize("condition", CONDITIONS)
@pytest.mark.parametrize("before", [True, False])
def test_todays_design_tells_them_together_too(
    monkeypatch: pytest.MonkeyPatch, condition: str, before: bool
) -> None:
    topic = f"{condition} {OFFER}" if before else f"{OFFER} {condition}"
    outcome = _lost(monkeypatch, topic, _all("cliente"))
    step = "completo al texto de la publicación con «Editar texto»."
    assert _notes(outcome) == (
        f"No pusimos en la imagen esto que escribiste: «{topic.removesuffix('.')}». Va junto: una "
        f"sola parte podría confundir. Si es para tus clientes, agrégalo {step}",
    )
    [left] = _notes(outcome, OFFER)  # they added only the offer
    assert f"«{condition.removesuffix('.')}»" in left and "20 %" not in left
    assert _notes(outcome, topic) == ()


def test_todays_design_with_a_third_sentence(monkeypatch: pytest.MonkeyPatch) -> None:
    outcome = _lost(monkeypatch, f"{OFFER} Pagando en efectivo. {SOUP}", _all("cliente"))
    assert _notes(outcome) == (
        "No pusimos en la imagen 3 frases que escribiste. Estas van juntas: «Descuento del 20 % en "
        "tortas. Pagando en efectivo». Una sola podría confundir. Cuando las agregues, verás la "
        "siguiente. Si son para tus clientes, agrégalas juntas al texto de la publicación con "
        "«Editar texto».",
    )


def test_the_same_sentence_twice_has_an_end() -> None:
    _result, told, _left = _piece(f"{OFFER} Para socios. {OFFER}", "Ven a vernos.")
    assert OFFER in " ".join(told) and "Para socios." in " ".join(told)


def test_what_an_offer_is() -> None:
    for offer in (OFFER, "Café gratis.", "Dos por uno en jugos.", "Torta a $20.000.", "2x1 hoy."):
        assert offers_in(offer), offer
    for other in (SOUP, "Pagando en efectivo.", "Para socios.", "Tres adornos para la mesa."):
        assert not offers_in(other), other


OFFERS = (OFFER, "Café gratis con cada torta.", "Dos por uno en jugos.", "La torta a $20.000.")
OTHERS = (SOUP, "Pregunta por los colores.", "Ven con tu familia.", "Ponle fondo azul.")


def test_no_offer_is_printed_while_a_sentence_beside_it_is_left_out() -> None:
    printed = quoted = put = 0
    label = _by({"Ponle": "app"})
    for seed in range(600):
        rnd = random.Random(f"offer {seed}")
        said = rnd.sample((*OFFERS, *OTHERS, *CONDITIONS), rnd.randint(1, 4))
        said[0] = rnd.choice([x for x in OFFERS if x not in said[1:]])
        rnd.shuffle(said)
        start = rnd.randrange(len(said))
        text = rnd.choice((" ".join(said[start : start + 2]), " ".join(said), REWORDED, said[0]))
        title = rnd.choice(("Un rato|para ti", "Descuento|en tortas", "Café|gratis"))
        result, told, _left = _piece(" ".join(said), text, label, title=title)
        if not result.recipe:
            continue
        there = " ".join(str(x).replace("|", " ") for x in result.written.values())
        theirs = [one for one in said if not one.startswith("Ponle")]
        out = [one for one in theirs if any(one in x for x in told)]
        assert all(one in there or one in out for one in theirs), (said, there, told)
        for i, one in enumerate(theirs):
            if one not in OFFERS:
                continue
            near = [x for x in (*theirs[max(i - 1, 0) : i], *theirs[i + 1 : i + 2]) if x in out]
            if near:
                quoted += 1
                assert not (offers_in(one) & offers_in(there)) or any(
                    offers_in(one) & offers_in(x) for x in theirs if x in there
                ), (said, there, told)
                # and with it, in their order
                assert any(one in x and all(y in x for y in near) for x in told) or one in there
                assert one not in there, (said, there, told)
            printed += one in there
        if result.program_words:
            put += 1
            assert not out, (said, there, told)
    assert printed and quoted and put
