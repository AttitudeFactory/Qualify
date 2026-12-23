"""What the paid round showed of the pieces that lose the brand's style (m-25042550): a notice that
says that nothing was found beside another one that quotes it, a part of a sentence told as
missing with the image saying it, a claim that today's design takes from the scene, and a piece
that falls only for its title."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from qualify_api.creative.image_pipeline.style_layer import (
    OwnerWords,
    warnings_unsaid,
)
from qualify_api.creative.image_pipeline.style_notices import (
    LEFT_OUT_PARAM,
    NOTHING_TO_TELL_TEXT,
    STYLE_FALLBACK_PARAM,
    WHICH_PART_TEXT,
    before_the_review,
    left_out_notices,
    style_notice,
)
from qualify_api.creative.image_pipeline.style_units import not_told

from .test_style_layer import a_label
from .test_style_lost_sentences import OFFER, TABLE, _all, _by, _written

MIXED = f"{TABLE}, y {OFFER}"
PRINTED = "Los lunes, la segunda copa va por la casa"
IN_THE_CAPTION = "agrégalo al texto de la publicación con «Editar texto»."


def _left(topic: str, label: Any, printed: list[str]) -> list[dict[str, Any]]:
    """What today's design leaves out of what the two models read when the style was tried."""
    _request, result, _client = _written(topic, "Ven a vernos.", label)
    words = OwnerWords(owner_words=(topic,), scene_words=True)
    return warnings_unsaid(words, [result.labels], printed)


def _notices(left: list[dict[str, Any]], *caption: str, code: str = "nothing_to_tell") -> list[str]:
    missed = {STYLE_FALLBACK_PARAM: {"code": code, "detail": ""}, LEFT_OUT_PARAM: left}
    media = [SimpleNamespace(params=missed)]
    first = style_notice(media)
    assert first
    return [first[1], *left_out_notices(media, caption)]


#: the scene for the writer, for the customer for the reader; the offer, for both
APART = _by({"Una mesa": ("escena", "cliente")})


# -- a sentence that the image says in part ----------------------------------------------------


def test_the_part_that_the_image_says_is_not_told_as_missing() -> None:
    left = _left(MIXED, APART, ["Una mesa para ti", PRINTED])
    assert _notices(left) == [
        WHICH_PART_TEXT,
        f"Escribiste: «{MIXED}». La imagen solo dice: «{PRINTED}». Si el resto es para tus "
        f"clientes, {IN_THE_CAPTION}",
    ]


@pytest.mark.parametrize(
    "printed",
    [
        "Ven a vernos",
        "Los martes, la segunda copa va por la casa",
        "Los lunes, la segunda copa no va por la casa",
        "¿Los lunes la segunda copa va por la casa?",
        "Los lunes la segunda copa",
        TABLE,
    ],
)
def test_without_that_part_whole_the_sentence_is_told_as_always(printed: str) -> None:
    [_first, note] = _notices(_left(MIXED, APART, [printed]))
    assert note.startswith(f"No pusimos en la imagen esto que escribiste: «{MIXED}».")


def test_the_notice_goes_only_with_the_rest_or_all_of_it() -> None:
    left = _left(MIXED, APART, [PRINTED])
    for caption in (TABLE, MIXED, f"Ven hoy. {TABLE}."):
        assert left_out_notices([SimpleNamespace(params={LEFT_OUT_PARAM: left})], [caption]) == ()
    for caption in (PRINTED, "Ven a la mesa", f"No es {TABLE[0].lower()}{TABLE[1:]}"):
        assert len(_notices(left, caption)) == 2
    # the rest alone does not say the offer
    assert _left(MIXED, APART, [TABLE]) and not _left(MIXED, APART, [TABLE, PRINTED])


def test_another_text_in_the_image_changes_what_it_says() -> None:
    [one] = _left(MIXED, APART, [PRINTED])
    left = not_told(one, ["Ven a vernos"])
    assert left and "image" not in left
    assert (not_told(left, [PRINTED]) or {})["image"] == PRINTED
    assert not_told(left, [MIXED]) is None


@pytest.mark.parametrize(
    ("topic", "label"),
    [
        # it denies or limits: it may reach from a clause to the other
        (f"{TABLE} sin reserva, y {OFFER}", APART),
        (f"{TABLE}, y {OFFER}", _by({"Una mesa": ("privado", "privado")})),
        (f"{TABLE}, y {OFFER}", _by({"Una mesa": ("escena", "advertencia")})),
    ],
)
def test_in_doubt_the_whole_sentence_is_told_as_missing(topic: str, label: Any) -> None:
    assert all("image" not in one for one in _left(topic, label, [PRINTED]))


def test_when_both_agree_on_the_scene_nothing_is_told() -> None:
    """The image says all that was for the customer (rule 48 of the exam asks for a notice here)."""
    label = _by({"Una mesa": "escena"})
    assert _left(MIXED, label, [PRINTED]) == []


def test_in_crear_it_says_where_to_add_the_rest() -> None:
    [_first, note] = _notices(_left(MIXED, APART, [PRINTED]))
    said = before_the_review(note, "Revisar", "Otra versión", "Pedir", "Por aprobar")
    assert said.endswith(
        "Si el resto es para tus clientes, toca «Revisar» y agrégalo al texto de la publicación "
        "con «Editar texto»."
    )


# -- the first notice ---------------------------------------------------------------------------


def test_it_never_says_that_nothing_was_found_beside_what_it_quotes() -> None:
    tip = "Engrasa la puerta cada año."
    doubt = "Esto me lo dijo un amigo y no estoy seguro."

    def label(text: str, who: str) -> dict[str, Any]:  # one of them ties it to the tip
        return a_label("consejo") if text == tip else a_label("privado", depende=who == "writer")

    first, note = _notices(_left(f"{tip} {doubt}", label, ["Cuida tu puerta"]))
    assert first == WHICH_PART_TEXT and "La próxima vez" not in first
    assert note.startswith(f"No pusimos en la imagen esto que escribiste: «{tip[:-1]}».")


def test_with_nothing_for_a_customer_the_first_notice_is_the_same() -> None:
    left = _left("Que se vea elegante.", _all("app"), ["Ven a vernos"])
    assert left == [] and _notices(left) == [NOTHING_TO_TELL_TEXT]
    # nor with what is quoted only for its «no»
    left = _left("No pongas flores rojas.", _all("app"), ["Ven a vernos"])
    first, note = _notices(left)
    assert first == NOTHING_TO_TELL_TEXT and note.startswith("Tomamos esta frase")


def test_another_reason_is_never_changed() -> None:
    left = _left(MIXED, APART, ["Ven a vernos"])
    first, *_ = _notices(left, code="texts_refused")
    assert "esta vez no pudimos usarlo" in first
