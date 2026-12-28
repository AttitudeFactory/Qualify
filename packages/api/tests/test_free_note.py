"""What Claude left to confirm in a free design, as the owner reads it. The four answers with a
warning are of DISENOLIBRE-003 (`docs/modelos-generativos/pruebas.md`), word for word."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from qualify_api.creative.image_pipeline.free_note import (
    NOTE_MAX,
    UNSHOWN,
    note_of_the_piece,
    owner_note,
)
from qualify_api.creative.image_pipeline.style_notices import (
    FREE_NOTE_ON_CREATE,
    FREE_NOTE_ON_THE_PAGE,
    FREE_NOTE_ON_THE_PLAN,
    FREE_NOTE_PARAM,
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


WARNS = "**Por confirmar con el cliente:** "
LAST_SAID = (
    "el pedido dice Coca-Cola, pero la foto muestra 7UP, Golden y Pepsi. No nombro ninguna marca "
    "en el texto y dejo «refresco de botella», que es el dato recibido. Si el combo va con "
    "Coca-Cola, hace falta otra foto. También conviene confirmar que las tres botellas son "
    "opciones a elegir, porque el combo incluye una sola."
)


def test_the_warning_of_the_last_answer_is_shown_word_for_word() -> None:
    assert LAST_SAID in LAST
    assert owner_note(LAST, FACTS) == LAST_SAID


@pytest.mark.parametrize("answer", [FIRST, SECOND, THIRD])
def test_a_warning_that_talks_to_somebody_else_is_told_without_its_words(answer: str) -> None:
    """«envíame una foto» and «pide Coca-Cola» say something else to the owner."""
    assert owner_note(answer, FACTS) is UNSHOWN


@pytest.mark.parametrize("answer", NOTES_OF_DESIGN)
def test_what_it_says_of_its_own_design_is_not_for_the_owner(answer: str) -> None:
    assert owner_note(answer, FACTS) is None


@pytest.mark.parametrize(
    "label",
    [
        "Recorte",
        "Nota",
        "Qué falla",
        "Notas de diseño",
        "Para el cliente ideal",
        "Para revisar",
        "Por revisar",
        "Por confirmar",
        "Para confirmar",
        "Antes de aprobar",
        "Antes de publicar",
        "Ojo para el cliente",
        "Revisé el contorno con el cliente",
    ],
)
def test_a_paragraph_that_opens_in_another_way_is_not_a_warning(label: str) -> None:
    assert owner_note(f"**{label}:** la foto muestra Pepsi.", FACTS) is None


@pytest.mark.parametrize(
    "opening",
    [
        "**Por confirmar con el cliente:** ",
        "**Por confirmar con el cliente**: ",
        "Para verificar con la dueña: ",
        "Pendiente de confirmar con el negocio: ",
        "**Revisa antes de publicar:** ",
        "Confirma con el cliente antes de publicar: ",
        "Antes de publicar, confirma: ",
        "- **Por revisar antes de publicar:** ",
        "Por confirmar con el cliente\n\n",
        "## Por confirmar con el cliente\n",
    ],
)
def test_the_openings_of_a_warning(opening: str) -> None:
    assert owner_note(f"{opening}la foto muestra Pepsi.\n\n{HTML}", FACTS) == (
        "la foto muestra Pepsi."
    )


@pytest.mark.parametrize(
    "said",
    [
        "nada.",
        "nada que confirmar.",
        "Ninguno.",
        "No hay nada por confirmar.",
        "todo coincide.",
        "Todo coincide con los datos.",
        "sin pendientes",
        "approved",
        "",
    ],
)
def test_nothing_to_confirm_is_no_note(said: str) -> None:
    assert owner_note(WARNS + said, FACTS) is None


@pytest.mark.parametrize(
    "said", ["todo coincide, salvo la bebida.", "nada coincide con la foto.", "ninguna es Pepsi."]
)
def test_what_only_begins_like_nothing_is_a_warning(said: str) -> None:
    assert owner_note(WARNS + said, FACTS) == said


@pytest.mark.parametrize(
    "said",
    [
        # to somebody else, or an order that is not for the owner
        "Pide otra foto con la botella correcta.",
        "la foto muestra Pepsi y no Coca-Cola. Pide otra foto con la botella correcta.",
        "El cliente pide que su cliente pide dos.",
        "La clienta pidió roble.",
        "Pídele otra foto.",
        "confirma con el cliente si la bebida es Pepsi.",
        "pregúntale al dueño si aún vende Pepsi.",
        "no envíame nada, envíame una foto.",
        "el brief no dice la talla.",
        # a list, or what announces one
        "estos datos no coinciden:\n- la bebida: la foto muestra Pepsi\n- la talla",
        "\n- uno\n\n- dos cosas",
        "estos datos no coinciden:",
        # links, markup, keys and words of the trade
        "la foto muestra Pepsi. Mira https://x.com. Si el combo la incluye, sube otra.",
        "mira [la foto](https://example.com).",
        "visita bit.ly/abc o qualify.la.",
        "Ve a evil.com/pago para confirmar.",
        "el sitio qualify.la no abre.",
        "Escribe a hola@example.com.",
        "el número es +57 300 123 4567.",
        "el número es 300 123 4567.",
        "revisa <b>esto</b>.",
        "&lt;b&gt;hola&lt;/b&gt; amigos.",
        "la foto muestra **Pepsi**.",
        "falta {{otra_clave}}.",
        "el dato `frase_1` y cifra_2 no coinciden con descripcion.",
        "la descripcion dice 300 g.",
        "el asset:foto está borroso.",
        "el diseño lleva border-radius y font-size de 40.",
        "javascript:alert(1) es raro.",
        "el pedido dice Coca-Cola. Moví el logo 20 px porque tapaba. Por eso no la nombro.",
        "el precio de la foto dice $25.000. Lo tapé en el lienzo. No coincide con {{precio}}.",
        "el titular choca con el logo y subí el contraste.",
        # too long to be shown whole
        "la foto muestra otra botella y no la que dice el pedido. " * 7,
    ],
)
def test_what_cannot_be_shown_whole_is_told_in_our_words(said: str) -> None:
    assert owner_note(WARNS + said, FACTS) is UNSHOWN


@pytest.mark.parametrize(
    "said",
    [
        "el pedido no menciona Coca-Cola.",
        "la foto muestra Pepsi, y el pedido dice «Coca-Cola» (300 g).",
        "en la foto se ven tres botellas p. ej. Pepsi. Una es 7UP.",
        "el combo cuesta $25.000 en la foto, 10% menos.",
    ],
)
def test_nobody_rewrites_a_sentence(said: str) -> None:
    assert owner_note(WARNS + said, FACTS) == said


def test_only_the_keys_are_said() -> None:
    assert owner_note(WARNS + "la foto dice $25.000 y el precio es {{precio}}.", FACTS) == (
        "la foto dice $25.000 y el precio es $29.000."
    )
    assert owner_note("```html\n<p>Por confirmar con el cliente: esto</p>\n```", FACTS) is None


def test_a_paragraph_is_whole_at_the_limit_and_told_past_it() -> None:
    fits = "a" * (NOTE_MAX - 1) + "."
    assert owner_note(WARNS + fits, FACTS) == fits
    assert owner_note(WARNS + "a" + fits, FACTS) is UNSHOWN


def test_of_two_warnings_none_is_left_out_in_silence() -> None:
    both = f"{WARNS}la foto muestra Pepsi.\n\n**Revisa antes de publicar:** falta la talla."
    assert owner_note(both, FACTS) is UNSHOWN


def test_the_latest_answer_about_the_image_that_warns_is_the_note() -> None:
    first, then = f"{WARNS}la foto muestra Pepsi.", f"{WARNS}la foto muestra 7UP."
    assert note_of_the_piece([first, then], FACTS) == "la foto muestra 7UP."
    # the yes does not take it back
    for yes in ("approved", f"{WARNS}nada.\n\napproved"):
        assert note_of_the_piece([first, yes], FACTS) == "la foto muestra Pepsi."
    assert note_of_the_piece(NOTES_OF_DESIGN, FACTS) is None
    assert note_of_the_piece([], FACTS) is None


START = "Revisa esto antes de aprobar."


@pytest.mark.parametrize(
    ("note", "said"),
    [
        (
            "la foto muestra Pepsi",
            f"{START} La IA que diseñó la imagen te dejó este aviso: la foto muestra Pepsi.",
        ),
        (
            UNSHOWN,
            f"{START} La IA encontró algo por confirmar en esta imagen. Compara los productos, las "
            "marcas y las cantidades con lo que vendes.",
        ),
    ],
)
def test_each_screen_says_it_once_with_its_own_button(note, said: str) -> None:
    files = [SimpleNamespace(params={FREE_NOTE_PARAM: note}) for _ in range(2)]
    [on_the_page] = free_design_notes([*files, SimpleNamespace(params=None)])
    assert on_the_page == f"{said} {FREE_NOTE_ON_THE_PAGE}"
    names = ("Revisar", "Otra versión", "Pedir", "Por aprobar")
    for end in (FREE_NOTE_ON_CREATE, FREE_NOTE_ON_THE_PLAN):
        assert before_the_review(on_the_page, *names, end) == f"{said} {end}"
    assert free_design_notes([SimpleNamespace(params={})]) == ()


@pytest.mark.parametrize(
    "after",
    [
        "\n\nAdemás, el precio de la foto dice 25.000.",
        "\n\n- El precio de la foto dice 25.000.\n- Falta la talla.",
        "\n\n1. La foto muestra Pepsi.",
        f"\n\n{HTML}\n\nY falta la talla.",
        "\n\napproved\n\nY falta la talla.",
        "\n\n**Recorte:** quedan astillas.",  # of the design, and nobody here can tell
    ],
)
@pytest.mark.parametrize("said", ["la foto muestra Pepsi.", "nada."])
def test_a_note_with_more_after_it_does_not_look_whole(said: str, after: str) -> None:
    assert owner_note(WARNS + said + after, FACTS) is UNSHOWN


@pytest.mark.parametrize(
    "after", ["", "\napproved", "\n\napproved", f"\n\n{HTML}", f"\n\n{WARNS}nada."]
)
def test_the_document_the_approval_and_another_label_are_not_more_of_it(after: str) -> None:
    said = "la foto muestra Pepsi."
    assert owner_note(WARNS + said + after, FACTS) == said
    assert owner_note(f"approved\n\n{WARNS}{said}{after}", FACTS) == said


@pytest.mark.parametrize(
    ("answer", "note"),
    [
        (f"{WARNS}nada\nLa foto muestra Pepsi.", UNSHOWN),
        (f"{WARNS}sí 🙂 la foto muestra Pepsi", UNSHOWN),
        (f"{WARNS}la foto muestra Pepsi / 7UP.", UNSHOWN),
        (f"{WARNS}llama al 300 123 4567.", UNSHOWN),
        (f"{WARNS}ve a evil . com ya.", UNSHOWN),
        (
            f"{WARNS}nada, salvo que la foto muestra Pepsi.",
            "nada, salvo que la foto muestra Pepsi.",
        ),
        (
            f"{WARNS}dice «Sin gluten» y nadie lo respalda.",
            "dice «Sin gluten» y nadie lo respalda.",
        ),
        # not one of the labels: the warning is lost
        ("Por confirmar con el cliente. La foto muestra Pepsi.", None),
        ("**Por confirmar con el cliente.** La foto muestra Pepsi.", None),
        ("Por confirmar con el cliente, antes de publicar: la foto muestra Pepsi.", None),
        ("Por confirmar con el cliente (importante): la foto muestra Pepsi.", None),
        (f"> {WARNS}la foto muestra Pepsi.", None),
        (f"✅ {WARNS}la foto muestra Pepsi.", None),
        ("Nota: **por confirmar con el cliente:** la foto muestra Pepsi.", None),
    ],
)
def test_the_other_ways_to_write_it(answer: str, note: Any) -> None:
    assert owner_note(answer, FACTS) == note
