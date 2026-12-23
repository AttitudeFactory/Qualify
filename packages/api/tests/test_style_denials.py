"""A warning of a product beside what denies something, the plural of -z, and tags of a web page
(m-25042550). The labels are simulated, and right unless a test says otherwise."""

from __future__ import annotations

from typing import Any

import pytest

from qualify_api.creative.image_pipeline.style_check import stated_words
from qualify_api.creative.image_pipeline.style_unit_labels import without_markup

from .test_style_layer import _check, _run, a_label
from .test_style_tips_and_titles import _says
from .test_style_units import _drawn
from .test_style_warnings import FORMATS, _sold, _typed

WARNS = a_label("advertencia")
MILK = "Puede contener leche."
LONG = f"Puede contener leche, {'porque la hacemos junto a los quesos, ' * 4}siempre."


@pytest.mark.parametrize(
    ("one", "many"),
    [
        ("nuez", "nueces"),
        ("pez", "peces"),
        ("luz", "luces"),
        ("maíz", "maíces"),
        ("arroz", "arroces"),
        ("lápiz", "lápices"),
        ("dulce", "dulces"),
    ],
)
def test_the_plural_of_z_is_one_word_with_its_singular(one: str, many: str) -> None:
    assert stated_words(one) == stated_words(many)


@pytest.mark.parametrize(("one", "other"), [("once", "onza"), ("doce", "dos"), ("dulce", "luz")])
def test_and_joins_no_others(one: str, other: str) -> None:
    assert not stated_words(one) & stated_words(other)


@pytest.mark.parametrize("fmt", FORMATS)
def test_nueces_are_the_nuez_of_the_warning(fmt: str) -> None:
    warning = "Puede contener trazas de nuez."
    request, piece = _sold(
        "Galleta", f"Galleta de avena. {warning}", fmt, description="Con nueces."
    )
    result, _ = _run(request, piece, piece, labels=_says(Puede=WARNS))
    assert "Con nueces" not in _drawn(result)


# -- a denial and a warning that shares no word with it ---------------------------------------

DENIALS = (
    "Sin lácteos.",
    "Libre de lácteos.",
    "No contiene lácteos.",
    "No lleva lácteos.",
    "No tiene lácteos.",
    "Cero lácteos.",
    "0% lácteos.",
    "0 % lácteos.",
)


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize("wrote", DENIALS)
@pytest.mark.parametrize("wrong", [None, "writer", "reader"])
def test_a_denial_takes_the_whole_warning_with_it(wrote: str, wrong: str | None, fmt: str) -> None:
    request, piece = _sold("Crema", f"{wrote} {MILK}", fmt, description=wrote)

    def labels(text: str, who: str) -> dict[str, Any]:
        return WARNS if text == MILK and who != wrong else a_label()

    result, _ = _run(request, piece, piece, labels=labels, check=lambda k: _check(k, (wrote,)))
    drawn = _drawn(result)
    assert wrote.rstrip(".") not in drawn or MILK in drawn, drawn


def test_the_warning_goes_beside_a_label_that_denies() -> None:
    request, piece = _sold("Crema", f"Sin lácteos. {MILK}", kicker="Sin lácteos")
    result, _ = _run(request, piece, labels=_says(Puede=WARNS))
    drawn = _drawn(result)
    assert "Sin lácteos" in drawn and MILK in drawn, drawn


@pytest.mark.parametrize("fmt", FORMATS)
def test_with_no_room_for_the_warning_the_text_goes_without_the_denial(fmt: str) -> None:
    request, piece = _sold("Crema", f"Sin lácteos. {LONG}", fmt, description="Sin lácteos.")
    result, _ = _run(request, piece, piece, labels=_says(Puede=WARNS))
    assert result.recipe and "lácteos" not in _drawn(result)


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize("name", ["Crema sin lácteos", "Crema 0% lácteos"])
def test_a_denial_in_the_name_takes_the_warning_or_the_generic_design(name: str, fmt: str) -> None:
    for warning in (MILK, LONG):
        request, piece = _sold(name, f"Crema suave. {warning}", fmt)
        result, _ = _run(request, piece, piece, labels=_says(Puede=WARNS))
        if warning == LONG:
            assert result.recipe is None, _drawn(result)
        else:
            assert result.recipe and warning in _drawn(result), result.fallback_reason


@pytest.mark.parametrize("fmt", FORMATS)
def test_a_warning_changes_nothing_where_nothing_is_denied(fmt: str) -> None:
    for name, wrote in (("Crema de avena", "Crema suave de avena."), ("Crema 100%", "Suave.")):
        request, piece = _sold(name, f"{wrote} {LONG}", fmt, description=wrote)
        check = lambda k, said=wrote: _check(k, (said,))  # noqa: E731, B023
        result, _ = _run(request, piece, piece, labels=_says(Puede=WARNS), check=check)
        assert result.recipe and wrote.rstrip(".") in _drawn(result), result.fallback_reason


@pytest.mark.parametrize("fmt", FORMATS)
def test_an_idea_has_no_product_to_warn_of(fmt: str) -> None:
    topic = "Riega sin prisa."
    request, piece = _typed(topic, fmt, "Consejo|de casa", topic)
    result, _ = _run(request, piece, piece, labels=lambda *_: a_label("consejo", usa=True))
    assert topic in _drawn(result), result.fallback_reason


# -- tags ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("typed", "left"),
    [
        ("<b>Nunca</b> la mojes", "Nunca la mojes"),
        ('<span class="x">Hoy</span><br/>abrimos', "Hoy abrimos"),
        ("<No dejes la vela sola>", "No dejes la vela sola"),
        ("Te esperamos <3", "Te esperamos"),
        ("Guardar a <5 °C", "Guardar a <5 °C"),
    ],
)
def test_a_tag_goes_whole(typed: str, left: str) -> None:
    assert without_markup(typed) == left


@pytest.mark.parametrize("fmt", FORMATS)
def test_no_stray_letter_is_drawn(fmt: str) -> None:
    topic = "<b>Riega de noche</b>."
    request, piece = _typed(topic, fmt, "Consejo|de casa", "")
    result, _ = _run(request, piece, piece, labels=lambda *_: a_label("consejo", usa=True))
    drawn = _drawn(result)
    assert "Riega de noche." in drawn and "b Riega" not in drawn, drawn
