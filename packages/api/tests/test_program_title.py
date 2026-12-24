"""How the program writes a saved name in a title (m-25042550)."""

from __future__ import annotations

import pytest
from qualify_creative.layer_spec.schema import free_text_problems

from qualify_api.creative.image_pipeline.program_title import as_a_title, program_titles


@pytest.mark.parametrize(
    ("saved", "written"),
    [
        ("TALLER ANDINO", "Taller Andino"),
        ("PANADERÍA LA ESPIGA DE ORO", "Panadería la Espiga de Oro"),
        ("LA ESQUINA", "La Esquina"),
        ("SOL Y MAR", "Sol y Mar"),
        ("ÑAPA & CAFÉ", "Ñapa & Café"),
        ("COCA-COLA", "Coca-Cola"),
        ("D'CARLO", "D'Carlo"),
        ("MARY'S", "Mary's"),
        ("JM JOYERÍA", "JM Joyería"),
        ("CAFÉ 1820", "Café 1820"),
    ],
)
def test_a_name_in_capitals_has_only_its_initials(saved: str, written: str) -> None:
    assert as_a_title(saved) == written
    assert "sustained capitals" not in free_text_problems(written)


@pytest.mark.parametrize(
    "name", ["JM", "BBQ", "SOL", "H&M", "Taller Andino", "iPan", "Pan BBQ", ""]
)
def test_initials_and_names_with_their_own_capitals_stay(name: str) -> None:
    assert as_a_title(name) == name


def test_the_titles_of_the_program_have_them_too() -> None:
    assert list(program_titles("TORTA FRÍA", "PAN DE CASA", ["Ven"])) == [
        "Torta Fría",
        "Les contamos",
        "Pan de Casa",
    ]


@pytest.mark.parametrize(
    ("saved", "written"),
    [
        ("JUAN PABLO II", "Juan Pablo II"),
        ("CAFÉ XXI", "Café XXI"),
        ("TALLER III", "Taller III"),
        ("TORRE VI", "Torre VI"),  # «VI» is kept as a numeral
        # likelier a word or a name: a capital initial
        ("PAN DE MI CASA", "Pan de Mi Casa"),
        ("PASTAS DI ROMA", "Pastas Di Roma"),
        ("COCINA LI", "Cocina Li"),
        ("JOYAS LIV", "Joyas Liv"),
        ("DULCE MIX", "Dulce Mix"),
        ("PAN DE MIL HOJAS", "Pan de Mil Hojas"),  # no numeral
        ("CAFÉ IIII", "Café Iiii"),  # nor this one, badly written
        ("XI JARDINES", "Xi Jardines"),  # the first word is as before
    ],
)
def test_a_roman_numeral_after_the_first_word_stays(saved: str, written: str) -> None:
    assert as_a_title(saved) == written


def test_a_name_not_all_in_capitals_is_left_as_it_is() -> None:
    assert as_a_title("Juan Pablo Ii y el mix") == "Juan Pablo Ii y el mix"
