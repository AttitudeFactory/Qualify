"""A warning of a product beside what denies something, the plural of -z, and tags of a web page
(m-25042550). The labels are simulated, and right unless a test says otherwise."""

from __future__ import annotations

from typing import Any

import pytest

from qualify_api.creative.image_pipeline import style_check
from qualify_api.creative.image_pipeline.style_check import stated_words
from qualify_api.creative.image_pipeline.style_unit_labels import without_markup

from .test_style_layer import _check, _hero, _response, _run, a_label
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
def test_a_claim_that_denies_nothing_needs_the_warning_too(fmt: str) -> None:
    for name, wrote in (("Crema de avena", "Crema suave de avena."), ("Crema 100%", "Suave.")):
        request, piece = _sold(name, f"{wrote} {LONG}", fmt, description=wrote)
        check = lambda k, said=wrote: _check(k, (said,))  # noqa: E731, B023
        result, _ = _run(request, piece, piece, labels=_says(Puede=WARNS), check=check)
        assert result.recipe and "suave" not in _drawn(result).lower(), result.fallback_reason


@pytest.mark.parametrize("fmt", FORMATS)
def test_an_idea_has_no_product_to_warn_of(fmt: str) -> None:
    topic = "Riega sin prisa."
    request, piece = _typed(topic, fmt, "Consejo|de casa", topic)
    result, _ = _run(request, piece, piece, labels=lambda *_: a_label("consejo", usa=True))
    assert topic in _drawn(result), result.fallback_reason


# -- every claim of ours beside a warning ------------------------------------------------------

#: What shares no word with the warning, and what denies nothing («Aptas para celíacos»).
UNSEEN = (
    ("Aptas para celíacos.", "Puede contener trazas de gluten."),
    ("Gluten free.", "Puede contener trigo."),
    ("Galletas veganas.", "Puede contener leche."),
    ("Ni leche ni huevo.", "Contiene lactosa."),
    ("Endulzadas con dátil.", "No apta para diabéticos."),
)


def _one_wrong(warning: str, wrong: str | None) -> Any:
    """The warning is one for both models, or one of them takes it for something else."""
    return lambda text, who: WARNS if text == warning and who != wrong else a_label()


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize(("wrote", "warning"), UNSEEN)
@pytest.mark.parametrize("wrong", [None, "writer", "reader"])
def test_what_a_text_claims_goes_with_every_warning(
    wrote: str, warning: str, wrong: str | None, fmt: str
) -> None:
    for more in ("", f" Hecha {'en un horno muy viejo de leña ' * 4}cada día."):
        described = f"{wrote} {warning}{more}"
        for texts in (
            {"description": wrote},
            {"kicker": wrote[:-1]},
            {"title": f"Galleta|{wrote}"},
        ):
            request, piece = _sold("Galleta", described, fmt, **texts)
            result, client = _run(
                request,
                piece,
                labels=_one_wrong(warning, wrong),
                check=lambda k: _check(k, (wrote[:-1],)),
            )
            drawn = _drawn(result)
            assert result.recipe and len(client.requests) == 1, result.fallback_reason
            assert warning in drawn or wrote[:-1] not in drawn, drawn
            if fmt != "1:1" and not wrong and "title" not in texts:  # there they fit
                assert wrote[:-1] in drawn, (texts, drawn)


@pytest.mark.parametrize("fmt", FORMATS)
def test_with_no_room_only_the_closed_list_is_said(fmt: str) -> None:
    request, piece = _sold("Galleta de avena", f"Muy crujiente. {LONG}", fmt)
    for wrote, stays in (
        ("Muy crujiente.", False),
        ("Que no falte en tu mesa.", False),  # no model is believed there
        ("Muebles", False),  # nor for the trade
        ("Escríbenos", True),
    ):
        request, piece = _sold("Galleta de avena", f"Muy crujiente. {LONG}", fmt, description=wrote)
        claims = () if wrote.startswith(("Que", "Esc")) else (wrote.rstrip("."),)
        result, _ = _run(
            request, piece, labels=_says(Puede=WARNS), check=lambda k, c=claims: _check(k, c)
        )
        assert result.recipe and "Galleta de avena" in _drawn(result)
        assert (wrote in _drawn(result)) is stays, _drawn(result)


def test_an_invitation_still_does_not_use_the_words_of_the_warning() -> None:
    """What the rule of the claims does not see: the model calls it an invitation, and it is one."""
    for wrote, warning in (
        ("Compártela con los niños.", f"No apta para niños, {'porque lleva licor, ' * 6}nunca."),
        ("Una merienda libre de lácteos.", LONG),
    ):
        request, piece = _sold("Galleta", warning, description=wrote)
        result, _ = _run(request, piece, labels=lambda *_: WARNS)
        assert result.recipe and wrote not in _drawn(result), _drawn(result)
        assert not style_check.states_something(wrote, wrote, ["Galleta"])


@pytest.mark.parametrize(
    ("text", "kind", "claims"),
    [
        ("Tortas", "producto", False),
        ("Repostería", "servicio", False),
        ("Torta de zanahoria", "producto", False),
        ("Repostería vegana", "producto", True),
        ("Vegana", "producto", True),
        ("Torta de zanahoria|para celíacos", "producto", True),
        ("Que no falte en tu mesa", "invitacion", False),
        ("Disfruta sin culpa", "invitacion", False),
        ("Pide la tuya, rinde 12 porciones", "invitacion", True),
        ("Disfruta sin gluten", "invitacion", True),
        ("Para tus amigas veganas", "invitacion", True),
        ("Para la merienda", "", True),  # a kind that the model did not say
    ],
)
def test_what_a_claim_is(text: str, kind: str, claims: bool) -> None:
    listed = [{"frase": text, "tipo": kind}]
    names, sector = ["Torta de zanahoria"], "repostería vegana"
    assert style_check.claims_something(text, listed, names, sector) is claims
    assert claims or not style_check.claims_something("", None, names, sector)


def test_the_writer_is_told_why_and_no_call_is_added() -> None:
    """A title cut in a bad place is worth another turn; that one also hears of the text."""

    def reads(kwargs: dict[str, Any]) -> Any:
        return _check(kwargs, ("Dorada", "muy crujiente"))

    name = "Galleta de avena y miel silvestre"
    request, piece = _sold(
        name, LONG, title="Galleta de avena|y miel silvestre", description="Dorada."
    )
    texts = {"title": f"{name}|", "description": "Dorada."}
    bad = _sold(name, LONG, **texts)[1]
    result, client = _run(request, bad, piece, labels=_says(Puede=WARNS), check=reads)
    assert len(client.requests) == 1 and "Dorada" not in _drawn(result)
    bad = _sold(name, LONG, **texts, kicker="Envío gratis")[1]  # something else to write again
    result, client = _run(request, bad, piece, labels=_says(Puede=WARNS), check=reads)
    told = client.requests[1]["messages"][-1]["content"][0]["content"]
    assert "write an invitation" in told and "`usa`" in told
    assert result.recipe and "Dorada" not in _drawn(result)
    # alone, neither that text nor a title that says more than the name is written again
    request, piece = _sold("Galleta", LONG, title="Galleta|muy crujiente", description="Dorada.")
    result, client = _run(request, piece, labels=_says(Puede=WARNS), check=reads)
    assert len(client.requests) == 1 and result.content["product"]["title"].strip("|") == "Galleta"


def test_a_text_that_nobody_read_counts_as_a_claim() -> None:
    invited = [{"frase": "Ven hoy", "tipo": "invitacion"}]
    for listed, claims in ((None, True), ([], True), (invited, False)):
        assert style_check.claims_something("Ven hoy", listed, ["Galleta"]) is claims


def test_with_no_room_for_both_the_warning_does_not_go_alone() -> None:
    warning = "Puede contener trazas de gluten."
    wrote = "Aptas para celíacos."
    request, piece = _sold("Galleta", f"{wrote} {warning}", "1:1", description=wrote)
    result, _ = _run(
        request, piece, labels=_says(Puede=WARNS), check=lambda k: _check(k, (wrote[:-1],))
    )
    assert result.recipe and "description" not in result.content["product"]


def test_a_name_that_denies_a_mood_still_denies() -> None:
    """In a text of ours «sin culpa» only invites; in a name nobody can tell."""
    request, piece = _sold("Torta sin culpa", MILK)
    result, _ = _run(request, piece, labels=lambda *_: WARNS)
    assert result.content["product"]["description"] == MILK
    request, piece = _sold("Torta sin culpa", LONG)
    result, client = _run(request, piece, piece, labels=lambda *_: WARNS)
    assert result.recipe is None and len(client.requests) == 1
    assert "name" in (result.fallback_reason or "")


def test_the_seal_and_the_ribbons_claim_too() -> None:
    """The ribbon of the style as well, when the model does not call it an invitation."""
    for warning, stays in ((MILK, True), (LONG, False)):
        request, _ = _sold("Galleta", f"Rinde 12 porciones. {warning}")
        seal = {"grande": "12", "chico": "porciones"}
        piece = _hero(product__title={"linea_1": "Galleta", "linea_2": ""}, product__stamp=seal)
        piece |= {"product__description": "", "ticker": []}
        result, _ = _run(
            request,
            _response(piece),
            labels=_says(Puede=WARNS),
            check=lambda k: _check(k, ("Hecho con cariño",)),
        )
        drawn = _drawn(result)
        assert result.recipe and ("12" in drawn) is stays and (MILK in drawn) is stays, drawn
        assert stays or "cariño" not in drawn


def test_the_advice_of_a_product_goes_with_its_warnings_or_stays_out() -> None:
    advice = "Guárdala en un frasco."
    for warning, drawn in ((MILK, f"{advice} {MILK}"), (LONG, None)):
        request, piece = _sold("Galleta", f"{advice} {warning}")
        labels = _says(Guárdala=a_label("consejo", usa=True), Puede=WARNS)
        result, _ = _run(request, piece, labels=labels)
        assert result.content["product"].get("description") == drawn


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
