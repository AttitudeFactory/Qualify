"""A notice says that something of the owner's is missing only when the program knows it
(m-25042550). `is_told` compares the owner's own words, and today's writer says them its own way:
what it may have said is `maybe`, and the owner is asked to look. Every example is invented."""

from __future__ import annotations

import copy
from types import SimpleNamespace
from typing import Any

import pytest

from qualify_api.creative.image_pipeline.style_known import as_known, still_known
from qualify_api.creative.image_pipeline.style_layer import still_missing
from qualify_api.creative.image_pipeline.style_notices import (
    FACT_IN_SCENE_TEXT,
    FACT_NOT_HERE_TEXT,
    LEFT_OUT_PARAM,
    NOTHING_TO_TELL_TEXT,
    STYLE_FALLBACK_PARAM,
    before_the_review,
    fallback_text,
    left_out_notices,
)

from .test_image_style_run import Scene, no_generation, on  # noqa: F401 - two are autouse
from .test_style_layer import a_label

IN_THE_CAPTION = "agrégalo al texto de la publicación con «Editar texto»."


def _maybe(entry: dict[str, Any], *printed: str, **over: Any) -> bool:
    told = as_known({"todays": True, "fits": False, **entry}, printed, **over)
    return "maybe" in told


def _notes(*entries: dict[str, Any]) -> tuple[str, ...]:
    entries = tuple({"todays": True, "fits": False, **entry} for entry in entries)
    return left_out_notices([SimpleNamespace(params={LEFT_OUT_PARAM: list(entries)})])


WARNING = "Un tarro de crema en la mesa y ojo que no se use sobre heridas abiertas"


def test_a_warning_in_other_words_is_never_told_as_missing() -> None:
    warns = {"text": WARNING, "warning": True}
    assert _maybe(warns, "Crema de caléndula", "No la uses si tienes heridas")
    assert not _maybe(warns, "Suavidad todo el día", "Ven por la tuya")
    # its thing alone does not warn of anything
    assert _maybe(warns, "Tu crema de siempre")
    assert not _maybe(warns, "Tu crema de siempre", about=["crema"])
    assert _notes({**warns, "maybe": True}) == (
        f"Revisa que la imagen diga esta advertencia: «{WARNING}». Si falta, agrégala al texto de "
        "la publicación con «Editar texto».",
    )
    [sure] = _notes(warns)
    assert "esta advertencia tuya" in sure


@pytest.mark.parametrize(
    ("said", "printed", "maybe"),
    [
        ("Descuento del 25 % en lámparas", "Lámparas con descuento", False),
        ("Descuento del 25 % en lámparas", "25% menos en lámparas", True),
        ("Descuento del 50 % en lámparas", "Lámparas a mitad de precio", True),
        ("Descuento del 50 % en lámparas", "Luz para tu sala", False),
        ("La lámpara cuesta $1.500", "Tu lámpara por $1500", True),
        ("La lámpara cuesta $1.500", "Tu lámpara por $1.800", False),
        ("Llámanos al 300 555 0101", "Escríbenos: 3005550101", True),
        ("Cerramos a las 18:00", "Abiertos hasta las 6 p. m.", True),
        ("Cerramos a las 7 p. m.", "Abiertos hasta las 19:00", True),
        ("Cerramos a las 7 p. m.", "Abiertos hasta tarde", False),
        ("La feria es el 24/12", "Te esperamos el 24 de diciembre", True),
        ("Trae 1 cuaderno", "Trae un cuaderno", True),
        ("Trae 3 cuadernos", "Trae tres cuadernos", True),
        ("Trae 3 cuadernos", "Trae un cuaderno", False),
        ("La segunda va gratis si llevas 3", "La segunda va gratis", False),
        # a figure is that figure, not a part of another nor an hour that is not one
        ("Quedan 5 cupos", "La clase es el 15", False),
        ("Quedan 3 cupos", "La clase es el 15", False),
        ("La clase es el 15", "Quedan 3 cupos", False),
        ("Quedan 5 cupos", "Quedan cinco", True),
        # amounts in words
        ("Las sillas cuestan cinco mil pesos", "Sillas de mimbre", False),
        ("Las sillas cuestan cinco mil pesos", "Sillas a $5.000", True),
        ("Las sillas cuestan cinco mil pesos", "Sillas a 5 mil", True),
        ("Las sillas cuestan cinco mil pesos", "Sillas a seis mil pesos", False),
        ("Vale treinta y dos mil quinientos", "Llévala por $32.500", True),
        ("Vale treinta y dos mil quinientos", "Llévala por $32.000", False),
        ("Descuento del 20 % en sillas", "Veinte por ciento menos en sillas", True),
        ("Te rinde cada 7 días", "Te rinde cada semana", True),
        ("La feria es el 24/12/2031", "Te esperamos el 24 de diciembre", True),
        # to name the thing says nothing of the offer
        ("Envío gratis en todos los faroles", "Faroles de vidrio", False),
        ("Envío gratis en todos los faroles", "Faroles de vidrio a $90.000", False),
        ("Envío gratis en todos los faroles", "Faroles con domicilio sin costo", True),
        ("Envío gratis en todos los faroles", "No pagas el envío de tus faroles", True),
        ("Los martes la segunda silla sale gratis", "Silla de madera", False),
        ("Los martes la segunda silla sale gratis", "Martes: te regalamos otra silla", True),
        # it neither warns nor offers and has no figure: other words may say it
        ("Arreglamos sillas de mimbre", "Vuelve a estrenar la tuya", True),
    ],
)
def test_a_figure_or_an_offer_left_out_is_sure(said: str, printed: str, maybe: bool) -> None:
    assert _maybe({"text": said}, printed) is maybe


def test_with_the_style_the_name_of_the_thing_says_nothing_either() -> None:
    offer = {"text": "Envío gratis en todos los faroles", "fits": True}
    assert "maybe" not in as_known(offer, ["Faroles de vidrio"])
    plain = {"text": "Los faroles se hacen a mano", "fits": True}
    assert "maybe" not in as_known(plain, ["Faroles de vidrio"], ["los faroles"])
    assert "maybe" in as_known(plain, ["Faroles hechos a mano"], ["los faroles"])


def test_once_the_owner_changes_a_text_what_was_sure_goes_on_so() -> None:
    warns = {"text": "La laca es inflamable", "warning": True, "todays": True}
    had = ["Laca para muebles"]
    assert still_known(warns, ["Laca brillante para muebles"], had) == warns
    assert "maybe" in still_known(warns, ["Laca: es muy inflamable"], had)
    # nobody knew it before either
    assert "maybe" in still_known({**warns, "maybe": True}, ["Laca brillante"], had)


def test_with_the_style_our_own_texts_are_known() -> None:
    warns = {"text": WARNING, "warning": True}
    assert "maybe" not in as_known(warns, ["Crema de caléndula"])  # whole or not there
    plain = {"text": "Arreglamos sillas de mimbre", "fits": True}
    assert "maybe" not in as_known(plain, ["Una sala"])
    assert "maybe" in as_known(plain, ["Una silla"])
    # once the owner writes a text, nobody knows
    assert "maybe" in as_known(warns, ["No la uses en heridas"], ours=False)


def test_of_a_piece_that_never_was_to_have_the_style_nothing_changes() -> None:
    days = {"text": "Solo los martes hay arepas", "todays": True, "days": True}
    assert as_known(days, ["Arepas los martes"]) == days


def test_an_entry_from_before_keeps_its_words() -> None:
    [note] = _notes({"text": "Arreglamos sillas de mimbre"})
    assert note.startswith("No pusimos en la imagen esto que escribiste: «Arreglamos sillas")


LACQUER = {"text": "La laca es inflamable", "warning": True, "maybe": True}


def test_a_warning_goes_in_its_own_box_before_the_others() -> None:
    plain = {"text": "Arreglamos sillas de mimbre", "maybe": True}
    more = {"text": "Vamos hasta tu casa", "maybe": True}
    warned, others = _notes(plain, LACQUER, more)
    assert warned.startswith("Revisa que la imagen diga esta advertencia: «La laca es inflamable».")
    assert others == (
        "Revisa que la imagen diga lo importante de estas frases: «Arreglamos sillas de mimbre», "
        f"«Vamos hasta tu casa». Si falta algo para tus clientes, {IN_THE_CAPTION}"
    )
    [two] = _notes(LACQUER, {**LACQUER, "text": "No mezclar con agua"})
    assert two == (
        "Revisa que la imagen diga estas advertencias: «La laca es inflamable», «No mezclar con "
        "agua». Si falta alguna, agrégala al texto de la publicación con «Editar texto»."
    )
    # what is sure goes before it, in its own box
    sure, check = _notes(plain, {"text": "Descuento del 25 % en lámparas"})
    assert sure.startswith("No pusimos") and "mimbre" not in sure and "mimbre" in check


def test_of_a_product_it_says_where_it_was_written() -> None:
    unread = {"text": "La laca es inflamable", "product": True, "unread": True, "maybe": True}
    [note] = _notes(unread)
    assert note.startswith(
        "No pudimos revisar si falta una advertencia. Revisa que la imagen diga lo importante de "
        "la descripción de tu producto: «La laca es"
    )
    [note] = _notes({**unread, "unread": False})  # both models say that it warns
    assert note.startswith("Revisa que la imagen diga esta advertencia: «La laca es inflamable».")


def test_what_no_model_read_says_that_it_was_not_checked() -> None:
    [note] = _notes({"text": "La laca es inflamable", "unread": True, "maybe": True})
    assert note.startswith(
        "No pudimos revisar si falta una advertencia. Revisa que la imagen diga lo importante de: "
        "«La laca es inflamable»."
    )


def test_an_instruction_that_the_image_may_follow_is_not_told_as_missing() -> None:
    [note] = _notes({"text": "Que no salga gente", "for_us": True, "maybe": True})
    assert note == (
        "Tomamos esta frase como una indicación para nosotros: «Que no salga gente». Si es para "
        "tus clientes y la imagen no la dice, agrégala al texto de la publicación con «Editar "
        "texto»."
    )
    said = before_the_review(note, "Revisar", "Otra versión", "Pedir", "Por aprobar")
    assert "no la dice, toca «Revisar» y agrégala al texto" in said


def test_the_first_notice_never_says_that_nothing_was_found() -> None:
    assert "no encontramos" not in NOTHING_TO_TELL_TEXT
    entry = {"text": "Una silla, a 25 pesos", "mixed": "a 25 pesos", "todays": True}
    params: dict[str, Any] = {STYLE_FALLBACK_PARAM: {"code": "fact_in_scene", "detail": ""}}
    assert fallback_text({**params, LEFT_OUT_PARAM: [entry]}) == FACT_NOT_HERE_TEXT
    assert fallback_text(params) == FACT_IN_SCENE_TEXT
    # beside a box that already asks to look at the image, it does not ask it again
    maybe = {**params, LEFT_OUT_PARAM: [{**entry, "maybe": True}]}
    assert fallback_text(maybe).endswith(
        "para tus clientes. Puedes crear otra con ese mensaje en una frase aparte."
    )
    assert fallback_text(maybe, [str(entry["mixed"])]) == FACT_IN_SCENE_TEXT


@pytest.mark.parametrize("code", ["name_and_warning", "sentence_in_lines", "nothing_to_tell"])
def test_it_is_asked_only_once_to_look_at_the_piece(code: str) -> None:
    params: dict[str, Any] = {STYLE_FALLBACK_PARAM: {"code": code, "detail": ""}}
    check = {"text": "Arreglamos sillas de mimbre", "todays": True, "maybe": True}
    assert "Revisa" in fallback_text(params)
    assert "Revisa" not in fallback_text({**params, LEFT_OUT_PARAM: [check]})


def test_with_the_scene_beside_it_only_the_part_for_the_customer_is_asked_for() -> None:
    scene = {"text": "Una silla en el patio, a 25 pesos", "mixed": "a 25 pesos"}
    [note] = _notes(scene)
    assert note == (
        "No pusimos en la imagen esto que escribiste: «Una silla en el patio, a 25 pesos». Agrega "
        "la parte para tus clientes al texto de la publicación con «Editar texto»."
    )
    said = before_the_review(note, "Ver publicación", "Otra versión", "Pedir", "Por aprobar")
    assert "». Toca «Ver publicación» y agrega la parte para tus clientes al texto" in said


def test_each_check_says_in_other_screens_where_the_button_is() -> None:
    asked = {"text": "Una silla, y di que hay 2x1", "mixed": "hay 2x1", "asked": True}
    for entry, step in (
        (LACQUER, "Si falta, toca «Ver publicación» y agrégala al texto"),
        ({**asked, "maybe": True}, "Si falta, toca «Ver publicación» y agrégalo al texto"),
    ):
        [note] = _notes(entry)
        assert step in before_the_review(note, "Ver publicación", "Otra", "Pedir", "Por aprobar")


def test_an_offer_left_out_goes_on_missing_until_the_owner_adds_it(monkeypatch) -> None:
    """The offline half of `test_what_was_left_out_can_be_added_and_then_nothing_is_said`: the
    name of the chair is in the new text, and nothing of the offer."""
    offer = "Los martes la segunda silla sale gratis."
    scene = Scene(monkeypatch)
    media = scene.brief.media.model_copy(update={"topic_typed": (offer,)})
    scene.brief = scene.brief.model_copy(update={"topic": offer, "media": media})
    scene.claude.client.labels = lambda text, _who: a_label("app" if text == offer else "cliente")
    [made] = scene.make().media
    left = made.params[LEFT_OUT_PARAM]
    assert left == [{"text": offer, "fits": True}]
    before = made.layer.spec["content"]
    after = copy.deepcopy(before)
    after["product"]["description"] = ["Silla de madera."]
    assert still_missing(left, after, before) == left
    after["product"]["description"] = [offer]
    assert still_missing(left, after, before) == []


@pytest.mark.parametrize(
    ("said", "there"),
    [
        ("Entregamos tu cuadro en 24 horas", "Tu cuadro se entrega en un día"),
        ("Entregamos tu cuadro en un día", "Tu cuadro se entrega en 24 horas"),
        ("Tu cuadro enmarcado en 60 minutos", "Tu cuadro en una hora"),
        ("Tu cuadro enmarcado en una hora", "Tu cuadro en 60 minutos"),
        ("Recibimos cuadros hasta las 12", "Recibimos cuadros hasta el mediodía"),
        ("Recibimos cuadros de 8 a 12", "Recibimos cuadros de 8 a mediodía"),
        ("Recibimos cuadros hasta el mediodía", "Recibimos cuadros hasta las 12"),
    ],
)
def test_the_same_said_two_ways_is_only_to_check(said: str, there: str) -> None:
    entry = {"text": said, "fits": False, "todays": True}
    assert as_known(entry, [there]).get("maybe") is True


def test_an_offer_or_a_warning_with_a_span_is_still_missing() -> None:
    offer = {"text": "Envío gratis en 24 horas", "fits": False, "todays": True}
    warns = {"text": "No dejar al sol más de 24 horas", "warning": True, "todays": True}
    for entry in (offer, warns):
        assert "maybe" not in as_known(entry, ["Faroles listos en un día"])
