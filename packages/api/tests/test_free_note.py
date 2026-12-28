"""What Claude left to confirm in a free design, as the owner reads it. The four answers with a
warning are of DISENOLIBRE-003 (`docs/modelos-generativos/pruebas.md`), word for word."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from qualify_api.creative.image_pipeline.free_note import NOTE_MAX, note_of_the_piece, owner_note
from qualify_api.creative.image_pipeline.style_notices import (
    FREE_NOTE_PARAM,
    FREE_NOTE_START,
    before_the_review,
    free_design_notes,
)

HTML = "```html\n<div>{{producto}}</div>\n```"
FACTS = {"producto": "Combo Mixto", "precio": "$29.000"}

FIRST = (
    f"{HTML}\n\n**Revisa antes de publicar:** el pedido menciona Coca-Cola, pero la foto muestra "
    "7UP, Golden y Pepsi, y la descripción dice «refresco de botella». Por eso no escribí "
    "«Coca-Cola» en la pieza. Si el combo la incluye, envíame una foto con esa botella y la "
    "descripción corregida."
)
SECOND = (
    "Qué falla en la versión actual:\n- **Titular:** «LAS DOS» no tiene respaldo en los datos. "
    "Ahora «{{producto}}» es el titular.\n\n**Para confirmar con el cliente:** pide Coca-Cola, "
    "pero la foto muestra 7UP, Golden y Pepsi, y los datos dicen «refresco de botella». No nombro "
    f"Coca-Cola en la pieza. Si es la bebida del combo, hace falta otra foto.\n\n{HTML}"
)
THIRD = (
    "- **Contorno:** deja una franja negra.\n\n**Por confirmar con el cliente:** pide Coca-Cola, "
    "pero la foto muestra 7UP, Golden y Pepsi, y los datos solo dicen «refresco de botella». No "
    "nombro Coca-Cola en la pieza para no contradecir la imagen. Si el combo la lleva, hace falta "
    f"otra foto.\n\n{HTML}"
)
LAST = (
    "Qué falla:\n- **Recorte:** quedan astillas negras. Metí el recorte unos píxeles.\n\n"
    "Por confirmar con el cliente: el pedido dice Coca-Cola, pero la foto muestra 7UP, Golden y "
    "Pepsi. No nombro ninguna marca en el texto y dejo «refresco de botella», que es el dato "
    "recibido. Si el combo va con Coca-Cola, hace falta otra foto. También conviene confirmar que "
    f"las tres botellas son opciones a elegir, porque el combo incluye una sola.\n\n{HTML}"
)
#: of the two pieces with nothing to confirm
NOTES_OF_DESIGN = [
    HTML,
    "Qué fallaba:\n- **Goteo de «JUGOSO»:** las gotas nacían con escalones.\n- **Precio:** quedaba "
    f"muy cerca de la descripción.\n\n{HTML}",
    "La pieza funciona y no la cambiaría:\n\n- **Producto:** domina el lienzo.\n- **Marca:** el "
    "rojo sigue la referencia.\n\nEl único punto ajustado es el aire del logo.\n\napproved",
]


def test_the_warning_of_the_last_answer_is_what_the_owner_reads() -> None:
    assert owner_note(LAST, FACTS) == (
        "Tu pedido dice Coca-Cola, pero la foto muestra 7UP, Golden y Pepsi. No nombro ninguna "
        "marca en el texto y dejo «refresco de botella», que es el dato recibido. Si el combo va "
        "con Coca-Cola, hace falta otra foto. También conviene confirmar que las tres botellas son "
        "opciones a elegir, porque el combo incluye una sola."
    )


@pytest.mark.parametrize(
    ("answer", "begins"),
    [
        (FIRST, "Tu pedido menciona Coca-Cola, pero la foto muestra 7UP, Golden y Pepsi"),
        (SECOND, "Pediste Coca-Cola, pero la foto muestra 7UP, Golden y Pepsi"),
        (THIRD, "Pediste Coca-Cola, pero la foto muestra 7UP, Golden y Pepsi"),
    ],
)
def test_the_other_ways_it_was_written_are_warnings_too(answer: str, begins: str) -> None:
    note = owner_note(answer, FACTS)
    assert note.startswith(begins) and len(note) <= NOTE_MAX
    assert not any(sign in note for sign in ("*", "<", "{", "```", "envíame", "el cliente"))


@pytest.mark.parametrize("answer", NOTES_OF_DESIGN)
def test_what_it_says_of_its_own_design_is_not_for_the_owner(answer: str) -> None:
    assert owner_note(answer, FACTS) == ""


@pytest.mark.parametrize(
    "label",
    [
        "Recorte",
        "Precio",
        "Nota",
        "Revisé el contorno",
        "Qué falla",
        "Notas de diseño",
        "Para el cliente ideal",
    ],
)
def test_a_paragraph_of_anything_else_is_not_a_warning(label: str) -> None:
    assert owner_note(f"**{label}:** la foto muestra Pepsi.", FACTS) == ""


@pytest.mark.parametrize(
    "answer",
    [
        "**Por confirmar:**\n- La foto muestra Pepsi\n- Falta la talla\n\n**Precio:** bien.",
        "Aviso para el cliente:\n\nLa foto muestra Pepsi. Falta la talla.",
        "- **Antes de publicar:** la foto muestra Pepsi. Falta la talla.\n- **Precio:** bien.",
        "### Nota al dueño: la foto muestra Pepsi.\nFalta la talla.\napproved",
    ],
)
def test_lists_and_titles_are_read_as_one_text(answer: str) -> None:
    assert owner_note(answer, FACTS) == "La foto muestra Pepsi. Falta la talla."


def test_nothing_of_the_trade_reaches_the_owner() -> None:
    def said(text: str) -> str:
        return owner_note(f"Por confirmar con el cliente: {text}", FACTS)

    assert said("el «{{producto}}» no sale en la foto.") == "El «Combo Mixto» no sale en la foto."
    fine = "Falta la talla."
    for bad in (
        "Revisa <b>esto</b>.",
        "Falta {{otra_clave}}.",
        "Mira https://example.com ya.",
        "Moví el recorte 20 px.",
        "El HTML usa clip-path.",
        "Escribe a hola@example.com.",
    ):
        assert said(f"{bad} {fine}") == fine and said(bad) == ""
    assert said("mira [la foto](https://example.com).") == "Mira la foto."
    assert owner_note("```html\n<p>Por confirmar con el cliente: esto</p>\n```", FACTS) == ""


def test_it_is_short_and_ends_in_a_whole_sentence() -> None:
    sentence = "La foto muestra otra botella y no la que dice el pedido."
    note = owner_note("Por confirmar con el cliente: " + " ".join([sentence] * 20), FACTS)
    assert len(note) <= NOTE_MAX and note.endswith(sentence)
    long = owner_note(
        "Por confirmar con el cliente: " + "la foto muestra otra botella " * 40, FACTS
    )
    assert len(long) <= NOTE_MAX and long.rstrip("…").split()[-1] in "la foto muestra otra botella"


def test_there_is_one_note_and_it_is_of_the_answer_nearest_to_the_piece() -> None:
    answers = {0: FIRST, 1: SECOND, 2: THIRD, 3: LAST}
    assert note_of_the_piece(answers, 3, FACTS) == owner_note(LAST, FACTS)
    assert note_of_the_piece(answers, 1, FACTS) == owner_note(SECOND, FACTS)
    # it said it once, and the yes does not repeat it
    assert note_of_the_piece({0: FIRST, 1: "approved"}, 1, FACTS) == owner_note(FIRST, FACTS)
    assert note_of_the_piece(dict(enumerate(NOTES_OF_DESIGN)), 2, FACTS) == ""


def test_the_screens_say_it_as_it_is() -> None:
    files = [SimpleNamespace(params={FREE_NOTE_PARAM: "Falta la talla."}) for _ in range(2)]
    [note] = free_design_notes([*files, SimpleNamespace(params=None)])
    assert note == f"{FREE_NOTE_START} Falta la talla."
    assert before_the_review(note, "Revisar", "Otra versión", "Pedir", "Por aprobar") == note
    assert free_design_notes([SimpleNamespace(params={})]) == ()
