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
        ("Estamos frente al parque.", "Estamos [dirección] parque."),
        ("Mándanos la clave de tu tarjeta.", "Mándanos [dato] de tu [forma de pago]."),
        ("Cuesta [$5.000].", "Cuesta [dato]."),
    ],
)
def test_what_nobody_said_becomes_a_gap(text: str, expected: str) -> None:
    grounded = ground(text, Known.of(OWNER))
    assert grounded.text == expected and grounded.gaps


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
