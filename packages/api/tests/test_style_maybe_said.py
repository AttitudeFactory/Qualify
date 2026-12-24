"""A notice says that something of the owner's is missing only when the program knows it
(m-25042550). `is_told` compares the owner's own words, and today's writer says them its own way:
what it may have said is `maybe`, and the owner is asked to look. Every example is invented."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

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
from qualify_api.creative.image_pipeline.style_units import as_known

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
    assert not _maybe(warns, "Tu crema de siempre", subject={"crema"})
    assert _notes({**warns, "maybe": True}) == (
        f"Revisa que la imagen diga lo importante de: «{WARNING}». Si falta algo para tus "
        f"clientes, {IN_THE_CAPTION}",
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
        # it neither warns nor offers and has no figure: other words may say it
        ("Arreglamos sillas de mimbre", "Vuelve a estrenar la tuya", True),
    ],
)
def test_a_figure_or_an_offer_left_out_is_sure(said: str, printed: str, maybe: bool) -> None:
    assert _maybe({"text": said}, printed) is maybe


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


def test_one_box_quotes_all_that_may_be_there_with_the_warnings_first() -> None:
    plain = {"text": "Arreglamos sillas de mimbre", "maybe": True}
    warns = {"text": "La laca es inflamable", "warning": True, "maybe": True}
    [note] = _notes(plain, warns)
    assert note.startswith(
        "Revisa que la imagen diga lo importante de estas frases: «La laca es inflamable», "
        "«Arreglamos sillas de mimbre»."
    )
    # what is sure goes before it, in its own box
    sure, check = _notes(plain, {"text": "Descuento del 25 % en lámparas"})
    assert sure.startswith("No pusimos") and "mimbre" not in sure and "mimbre" in check


def test_of_a_product_it_says_where_it_was_written() -> None:
    [note] = _notes({"text": "La laca es inflamable", "product": True, "maybe": True})
    assert note.startswith(
        "Revisa que la imagen diga lo importante de la descripción de tu producto: «La laca es"
    )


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
    assert fallback_text({**params, LEFT_OUT_PARAM: [{**entry, "maybe": True}]}) == (
        FACT_IN_SCENE_TEXT
    )
