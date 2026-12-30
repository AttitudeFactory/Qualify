"""What the AI wrote and nobody said becomes a `[…]` gap (m-25434965). Fictional businesses."""

from __future__ import annotations

import pytest

from qualify_api.whatsapp.menus.grounding import Known, ground

OWNER = (
    "Abrimos de lunes a sábado de 9 a 6. El envío vale 10 mil pesos y llega en 40 minutos. "
    "Estamos en la Calle 10 # 20-30, barrio Laureles. Pagan con Nequi o efectivo. "
    "Escríbenos al 300 123 4567 o mira www.trapos.co. Cambios hasta el 5 pm.",
    "Los almuerzos cuestan $18.500 y el café dos mil.",
)


@pytest.mark.parametrize(
    "text",
    [
        "El envío cuesta $10.000 y tarda 40 minutos.",
        "Abrimos de lunes a sábado, de 9 am a 6 pm. ¡Te esperamos!",
        "Estamos en la calle 10 # 20-30, en Laureles.",
        "Puedes pagar con Nequi o en efectivo.",
        "Llámanos al 3001234567 o entra a www.trapos.co.",
        "El almuerzo vale 18.500 pesos y el café $2.000.",
        "Elige una de las tres opciones y te respondemos por WhatsApp.",
        "1. Ver la carta\n2. Hablar con una persona",
        "1️⃣ Ver la carta",
        "¡Mil gracias por escribirnos! ¿Tienes otra duda? Responde Sí o No.",
        "Los sábados también abrimos.",
        "Total: {total}",
        "El envío cuesta [precio del envío].",
        "",
    ],
)
def test_what_the_owner_said_stays_as_it_is(text: str) -> None:
    grounded = ground(text, Known.of(OWNER))
    assert (grounded.text, grounded.gaps) == (text, ())


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("El envío cuesta $5.000.", "El envío cuesta [precio]."),
        ("El envío cuesta 9 mil pesos.", "El envío cuesta [precio]."),
        ("Cuesta cinco mil pesos.", "Cuesta [precio]."),
        ("Abrimos a las 8 am.", "Abrimos a las [hora]."),
        ("Cambios hasta las 5 am.", "Cambios hasta las [hora]."),
        ("Llegamos en 35 minutos.", "Llegamos en [número] minutos."),
        ("Abrimos los domingos.", "Abrimos los [qué días]."),
        ("Abrimos domingos, festivos.", "Abrimos [qué días]."),
        ("Recibimos tarjeta y Nequi.", "Recibimos [forma de pago] y Nequi."),
        ("El envío es gratis.", "El envío es [condición]."),
        ("Llevamos a Envigado y Laureles.", "Llevamos a [nombre] y Laureles."),
        ("Escribe al 310 999 8877.", "Escribe al [teléfono]."),
        ("Mira https://otra.com/a, está todo.", "Mira [enlace], está todo."),
        ("Síguenos en @trapos.", "Síguenos en [enlace]."),
        ("Estamos frente al parque.", "Estamos [dirección]."),
        ("Estamos al lado del parque.", "Estamos [dirección]."),
        ("Estamos cerca del metro.", "Estamos [dirección]."),
        ("Queda diagonal al banco.", "Queda [dirección]."),
        ("Queda detrás de la iglesia.", "Queda [dirección]."),
        ("El envío cuesta mil pesos.", "El envío cuesta [precio]."),
        ("El envío cuesta un dólar.", "El envío cuesta [precio]."),
        ("Cuesta un millón de pesos.", "Cuesta [precio] de pesos."),
        ("Cuesta medio millón.", "Cuesta [precio]."),
        ("Abrimos a la una.", "Abrimos a la [hora]."),
        ("Llega en media hora.", "Llega en [número] hora."),
        ("Llega en un día.", "Llega en [número] día."),
        ("Abrimos a las 8 y media.", "Abrimos a las [hora]."),
        ("Recibimos pagos con datáfono.", "Recibimos pagos con [forma de pago]."),
        ("Recibimos divisas.", "Recibimos [forma de pago]."),
        ("Pagas por wompi.", "Pagas por [forma de pago]."),
        ("Mira trapos.shop.", "Mira [enlace]."),
        ("Todo en linktr.ee/trapos.", "Todo en [enlace]."),
        ("Mándanos la clave de tu tarjeta.", "Mándanos [dato] de tu [forma de pago]."),
        ("Cuesta [$5.000].", "Cuesta [dato]."),
    ],
)
def test_what_nobody_said_becomes_a_gap(text: str, expected: str) -> None:
    grounded = ground(text, Known.of(OWNER))
    assert grounded.text == expected and grounded.gaps


@pytest.mark.parametrize(
    ("said", "text"),
    [
        ("Tenemos una promoción", "Mira nuestras promociones."),
        ("No hacemos devolución", "No hacemos devoluciones."),
        ("Abrimos a las 9 y media", "Abrimos a las 9:30."),
        ("Abrimos a las 9:30", "Abrimos a las nueve y media."),
        ("Atendemos de 14 a 20 hs", "Atendemos de 2 pm a 8 pm."),
        ("Atendemos de 2 pm a 8:30 pm", "Atendemos de 14 a 20:30 hs."),
        ("Abrimos lun a vie", "Abrimos de lunes a viernes."),
        ("Abrimos lun, mar y jue", "Abrimos los lunes, martes y jueves."),
        ("Estamos en la Cl 10 con Cra 5", "Estamos en la Calle 10 con Carrera 5."),
        ("Reciben crédito y débito", "Recibimos tarjeta de débito y tarjeta de crédito."),
        ("Llevamos a Laureles", "Llevamos a estas dos zonas: Laureles y otra."),
        ("Hola", "Toca Ver Catálogo o vuelve al Menú."),
        ("Vale dos mil quinientos", "Vale $2.500."),
        ("Vale mil pesos", "Vale $1.000."),
        ("Llega en 1 día", "Llega en un día."),
        ("Estamos al lado del parque", "Queda al lado del parque."),
        ("Mira https://www.trapos.shop/", "Entra a trapos.shop."),
        ("Hola", "Mil gracias. En un momento te atiende un asesor cerca de ti."),
        ("Hola", "Te esperamos.Gracias por escribir."),
        ("De 9 de la mañana a 6 de la tarde", "De 9 am a 6 pm."),
        ("Llega en 5 minutos", "Tarda cerca de cinco minutos."),
        ("Hola", "Frente a cualquier duda, escríbenos."),
        ("Hola", "Detrás de cada prenda hay una persona."),
        ("Hola", "Estamos cerca de vos."),
        ("Hola", "Elige un día para tu cita."),
        ("Hola", "Dinos una hora que te sirva."),
        ("Hola", "Buscamos un día que te quede bien."),
    ],
)
def test_the_same_fact_in_other_words_is_no_gap(said: str, text: str) -> None:
    assert ground(text, Known.of([said])).text == text


@pytest.mark.parametrize(
    ("said", "text", "expected"),
    [
        ("Regalos para ocasiones especiales", "Pagas por Oca.", "Pagas por [forma de pago]."),
        ("Llegamos a Laureles", "Llegamos a Laura.", "Llegamos a [nombre]."),
        ("Abrimos 9 y media", "Abrimos a las 9:15.", "Abrimos a las [hora]."),
        ("Atendemos de 14 a 20 hs", "Atendemos a las 2 am.", "Atendemos a las [hora]."),
        ("Llega en 15 minutos", "Abrimos a las 3 pm.", "Abrimos a las [hora]."),
        ("El mar está lindo", "Abrimos el martes.", "Abrimos el [qué días]."),
        ("Mira trapos.shop.co", "Mira trapos.shop", "Mira [enlace]"),
        ("Estamos cerca del parque", "Estamos cerca del metro.", "Estamos [dirección]."),
        ("Hola", "Tarda cerca de cinco minutos.", "Tarda cerca de [número] minutos."),
        ("Hola", "Estamos cerca de un parque.", "Estamos [dirección] parque."),
        ("Hola", "Estamos al lado del parque cada mes.", "Estamos [dirección] cada mes."),
        ("Hola", "Estamos frente a dos parques.", "Estamos [dirección] parques."),
        (
            "Hola",
            "Queda listo en una hora para recoger.",
            "Queda listo en [número] hora para recoger.",
        ),
        ("Hola", "Llega un día después.", "Llega [número] día después."),
        ("Damos crédito", "Paga con tarjeta de crédito.", "Paga con [dato]."),
    ],
)
def test_what_only_looks_like_it_is_a_gap(said: str, text: str, expected: str) -> None:
    assert ground(text, Known.of([said])).text == expected


def test_an_hour_is_not_a_price() -> None:
    known = Known.of(["Cerramos a las 8 pm"])
    assert ground("Vale $8.", known).text == "Vale [precio]."
    assert ground("Abrimos a las 8 am.", known).text == "Abrimos a las [hora]."
    assert ground("Cerramos a las 8:00 pm.", known).gaps == ()
    assert ground("Cerramos a las 8:30 pm.", known).text == "Cerramos a las [hora]."


def test_with_nothing_known_every_fact_is_a_gap() -> None:
    text = "Hola. Abrimos de lunes a viernes de 8 a 5. El envío vale $4.000."
    assert ground(text, Known.of([])).text == (
        "Hola. Abrimos de [qué días] a [qué días] de [número] a [número]. El envío vale [precio]."
    )


def test_a_known_figure_said_of_something_else_is_for_the_owner_to_see() -> None:
    """The limit of the check: «de 9 a 6» does not say what the 9 is."""
    assert ground("El envío cuesta $9.", Known.of(["Abrimos de 9 a 6"])).gaps == ()
