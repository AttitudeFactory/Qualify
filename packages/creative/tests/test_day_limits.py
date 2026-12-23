"""A day never goes on an image without the hour or the last day that its owner put to it
(m-25397970)."""

from __future__ import annotations

from typing import Any

import pytest

from qualify_creative.layer_spec.day_limits import limits_are_told, lost_limits

SPLIT = "De lunes a viernes de 8 a. m. a 12 m. y de 2 p. m. a 6 p. m."
TWO = "Lunes a viernes de 9 a 6, sábados de 9 a 2"
#: a line break as the callers join it (`sentences_in`)
LINES = "Atendemos de martes a viernes · los sábados hasta las 2 p. m."


def _lost(owner: str, text: str, **more: Any) -> list[str]:
    return [one.said for one in lost_limits(text, [owner], **more)]


@pytest.mark.parametrize(
    ("owner", "text", "said"),
    [
        (LINES, "Atendemos de martes a viernes y los sábados", "sabados"),
        (LINES, "Te esperamos el sábado", "sabado"),
        ("Atendemos los sábados · hasta las 2 p. m.", "Atendemos los sábados", "sabados"),
        ("Atendemos los sábados. Hasta las 2 p. m.", "Atendemos los sábados", "sabados"),
        ("Horario: Sábados · 9 a 2", "Los sábados", "sabados"),
        ("Los viernes hasta las dos de la tarde", "Los viernes", "viernes"),
        ("Los viernes hasta el mediodía", "Los viernes", "viernes"),
        ("Sábados 9:00-14:00", "Sábados", "sabados"),
        ("Cerramos los sábados a las 2 p. m.", "Ven el sábado", "sabado"),
        ("Entregas los sábados hasta las 12 m.", "Entregas los sábados", "sabados"),
        ("Atendemos de martes a viernes · los sábados de 9 a 2", "Ven el sábado", "sabado"),
        ("Horario: martes a viernes. Sábados de 9 a 2.", "Pan los sábados", "sabados"),
        ("Cerramos los lunes a las 6 p. m.", "Te esperamos el lunes", "lunes"),
        # until when, whatever it is about
        ("Taller de pan los sábados hasta las 12 m.", "Taller los sábados", "sabados"),
        ("Música en vivo los viernes desde las 8 hasta las 11", "Música los viernes", "viernes"),
        ("Hoy abrimos hasta las 3 p. m.", "Te esperamos hoy", "hoy"),
        ("Abrimos todos los días hasta las 8 p. m.", "Abierto todos los días", "todos los dias"),
        (
            "Abrimos el 24 y 31 de diciembre hasta las 2 p. m.",
            "Abrimos el 24 de diciembre",
            "24 de diciembre",
        ),
        (SPLIT, "Abierto de lunes a viernes", "lunes a viernes"),
        (TWO, "De lunes a sábado", "lunes a sabado"),
        (TWO, "Los sábados te esperamos", "sabados"),
        # a last day
        ("20 % de descuento hasta el viernes", "20 % de descuento este viernes", "viernes"),
        ("2x1 los martes hasta el 30 de junio", "2x1 los martes", "martes"),
        ("2x1 los martes hasta fin de mes", "2x1 los martes", "martes"),
        ("Promo desde el lunes hasta el viernes", "Promo desde el lunes", "lunes"),
    ],
)
def test_a_day_without_what_limits_it(owner: str, text: str, said: str) -> None:
    assert _lost(owner, text) == [said]


@pytest.mark.parametrize(
    ("owner", "text"),
    [
        (LINES, "Atendemos de martes a viernes"),  # that line has no hour
        (LINES, "Los sábados hasta las 2"),
        (LINES, "Tu sábado, sin llaves perdidas"),
        (LINES, "Te esperamos"),
        # nobody finds a closed door
        ("Abierto 24 horas de lunes a viernes", "Abierto de lunes a viernes"),
        ("Los sábados abrimos hasta tarde", "Los sábados"),
        # what a thing takes, how many there are, and when an event starts
        ("Pide el lunes y llega en 2 horas", "Pide el lunes"),
        ("Los lunes, domicilios en 24 horas", "Domicilios los lunes"),
        ("Entregamos los martes en menos de 3 horas", "Entregamos los martes"),
        ("Los lunes hay hasta 3 cuotas", "Los lunes"),
        ("Los lunes, hasta el 5 % menos", "El lunes, menos"),
        ("Sábados, mesa de 2 a 4 personas", "Sábados en familia"),
        ("Taller de pan el sábado a las 10 a. m.", "Taller de pan este sábado"),
        ("Taller de pan el sábado de 9 a. m. a 12 m.", "Taller de pan este sábado"),
        # the last day is there, or no day is
        ("20 % de descuento hasta el viernes", "20 % de descuento hasta el viernes"),
        ("20 % de descuento hasta el viernes", "20 % de descuento"),
        ("Promo desde el lunes hasta el viernes", "Promo de lunes a viernes"),
        ("La promo vence el viernes", "Promo hasta el viernes"),
        ("2x1 los martes hasta fin de mes", "2x1 los martes hasta fin de mes"),
        # from then on it is open, and another day than the last one
        ("Cerrado hasta el lunes", "Volvemos el lunes"),
        ("No abrimos hasta el lunes", "Te esperamos el lunes"),
        ("Pide hasta el jueves y recíbelo el sábado", "Recíbelo el sábado"),
        ("Abrimos el 24 de diciembre hasta las 2 p. m.", "Regalos para el 25 de diciembre"),
        ("Este domingo es su día, pide antes del viernes", "Sorpréndela este domingo"),
        # the days of the owner's with no limit
        ("Los jueves el aspirado va incluido. Abrimos desde las 7 a. m.", "Jueves con aspirado"),
        ("Este viernes, cupo para doce", "Taller este viernes"),
        # when something starts that is not the business's hours: the image only says less
        ("Domingo de tango desde las 8 p. m.", "Domingo de tango"),
        ("Música en vivo los viernes desde las 8", "Música en vivo los viernes"),
        ("Noche de tango. Viernes de 8 a 11.", "Viernes de tango"),
        ("Horario de clases: sábados de 9 a 12", "Clases los sábados"),
        ("El show abre a las 8 p. m. el viernes", "Show este viernes"),
        ("Brunch los domingos desde las 10 a. m.", "Brunch los domingos"),
        ("Abrimos los martes, tango en vivo el viernes a las 8 p. m.", "Tango el viernes"),
        ("Atendemos de 9 a 6. Concierto el sábado a las 8 p. m.", "Concierto este sábado"),
        ("Entregas los sábados de 9 a. m. a 12 m.", "Entregas los sábados"),
    ],
)
def test_what_leaves_nothing_out(owner: str, text: str) -> None:
    assert _lost(owner, text) == []


def test_the_saved_hours_on_the_image_say_it_when_they_are_the_same() -> None:
    text = "Te esperamos el sábado"
    assert _lost(LINES, text, hours_shown="Mar-Vie 9-18, sáb 9-14") == []
    assert _lost(LINES, text, hours_shown="Mar-Vie 9-18, sáb 9-18") == ["sabado"]
    # the two parts of a split day
    text = "Abierto de lunes a viernes"
    assert _lost(SPLIT, text, hours_shown="Lunes a viernes 8 a. m. a 12 m.")
    assert not _lost(SPLIT, text, hours_shown=SPLIT)


def test_another_text_of_the_image_may_say_it() -> None:
    owner = "20 % de descuento hasta el viernes"
    assert _lost(owner, "Tu viernes con descuento", beside=["Hasta el viernes"]) == []
    assert _lost(owner, "Descuento este viernes", beside=["Hasta el viernes"]) == []
    assert _lost(owner, "Descuento este viernes", beside=["Te esperamos"]) == ["viernes"]


def test_a_day_that_they_gave_twice_is_of_the_sentence_that_the_text_is_about() -> None:
    owner = ["Este sábado hay concierto.", "Los sábados atendemos hasta las 2 p. m."]
    assert lost_limits("Concierto este sábado", owner) == []
    [lost] = lost_limits("Atendemos los sábados", owner)
    assert lost.sentence == owner[1] and not lost.dated


def test_a_product_s_name_is_no_day() -> None:
    owner = "Combo Domingo hasta las 3 p. m."
    assert _lost(owner, "Prueba el Combo Domingo", product_names=["Combo Domingo"]) == []


def test_a_very_long_number_is_no_date() -> None:
    assert _lost(f"Hasta el {'9' * 9000} de enero los sábados", "Los sábados") == []


@pytest.mark.parametrize(
    ("said", "told"),
    [
        (["Los sábados cerramos a las 2 p. m."], True),
        (["Martes a viernes de 9 a 6, sábados de 9 a 2"], True),
        (["Horario:", "los sábados", "hasta las 14:00"], True),
        (["Te esperamos el sábado"], False),
        (["Los viernes hasta las 2 p. m."], False),
        (["Los sábados hasta las 3 p. m."], False),
        (["Los sábados no abrimos hasta las 2 p. m."], False),
        ([], False),
    ],
)
def test_the_hours_may_be_read_elsewhere_in_other_words(said: list[str], told: bool) -> None:
    assert limits_are_told(LINES, said) is told


def test_what_else_tells_a_limit() -> None:
    assert limits_are_told(LINES, [], ["", "Mar-Vie 9-18, sáb 9-14"])
    assert not limits_are_told(LINES, [], ["Mar-Sáb 9-18"])
    promo = "20 % de descuento en tortas hasta el viernes"
    assert limits_are_told(promo, ["Tortas con descuento: vence el viernes"])
    assert not limits_are_told(promo, ["Pide tu caja hasta el viernes"])  # another thing
    assert not limits_are_told("Te esperamos", ["Te esperamos"])  # it has none
