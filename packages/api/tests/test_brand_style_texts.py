"""The words a proposed style may draw (m-25042555): SISVIS-003 saw «Cien por ciento fruta»
pass the validator. Nothing here states a fact the owner did not write."""

from __future__ import annotations

import pytest
from qualify_creative.layer_spec.text_rules import ContextSupport

from qualify_api.creative.brand_style_texts import OwnerData, phrase_problems, tone_problems


def _problems(text: str, *said: str) -> list[str]:
    owner = OwnerData.of(
        said, names=["Copa grande"], business=["Heladería Nube", "heladería"], location="Pereira"
    )
    return phrase_problems(text, owner, ContextSupport.of(said))


@pytest.mark.parametrize(
    "text",
    [
        "Cien por ciento fruta",
        "100% fruta",
        "Solo fruta",
        "Pura fruta",
        "Puro cacao",
        "Fruta natural",
        "Siempre fresco",
        "Fruta real",
        "Hecho con fruta",
        "Hecho a mano",
        "Hecho hoy",
        "Recién hecho",
        "Nuevo sabor",
        "Receta de la abuela",
        "Edición limitada",
        "Sin azúcar",
        "Sin conservantes",
        "Dos cucharas",
        "Con domicilio",
        "Oferta del día",
        "Abierto hoy",
        "Con Oreo",
        "Calidad garantizada",
        "Casero",
    ],
)
def test_a_fact_the_owner_did_not_state_is_refused(text: str) -> None:
    assert _problems(text)


@pytest.mark.parametrize(
    "text",
    [
        "Un antojo rico",
        "Ven por el tuyo",
        "Solo para ti",
        "Hecho para ti",
        "Hecho con amor",
        "Sin prisa",
        "Sin salir de casa",
        "Date un gusto",
        "Hoy toca antojo",
        "SABOR QUE ENAMORA",
        "Sabor Que Enamora",
        "Para compartir",
        "Tu momento dulce",
        "Pide tu favorito",
    ],
)
def test_an_invitation_or_a_feeling_passes(text: str) -> None:
    assert _problems(text) == []


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("Hecho con fruta", "Helado hecho con fruta de la región"),
        ("Sin azúcar", "Todos nuestros helados van sin azúcar"),
        ("Hecho a mano", "Lo hacemos todo hecho a mano"),
        ("Fruta natural", "Helado de fruta natural"),
    ],
)
def test_the_owners_own_words_may_be_repeated(text: str, said: str) -> None:
    assert _problems(text) and _problems(text, said) == []


def test_every_word_drawn_is_read_and_named() -> None:
    owner, support = OwnerData.of([], names=[], business=[]), ContextSupport.of([])
    tone = {"tags": {"story": "Pura fruta"}, "ticker": ["Ven hoy", "Sin gluten"]}
    found = tone_problems(tone, owner, support)
    assert {p.split(": ")[1] for p in found} == {"tone.tags.story", "tone.ticker.1"}
    assert tone_problems({"tags": {}, "ticker": None}, owner, support) == []
