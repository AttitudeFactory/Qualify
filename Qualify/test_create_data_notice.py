"""The notice under «Qué decir» and the «old datum» notice (m-25017300 §2, §7): pure rules."""

from __future__ import annotations

import pytest
from qualify_api.business_info.stale import bucket, outdated_kinds

from . import business_info_vm as info_vm
from . import create_data_notice_vm as vm
from .catalog_vm import safe_return_path


@pytest.mark.parametrize(
    "text",
    [
        "Nuestro horario de fin de semana",
        "ABRIMOS los domingos",
        "Estamos abiertos",
        "Cerramos tarde",
        "Pide hasta las 11",
        "Promo hasta las 9:30 p. m.",
        "Hasta la medianoche",
        "hasta las nueve",
        "Atendemos de 9 a 6",
        "Atendemos los sábados",
        "Abre el domingo",
        "Abre sus puertas a las 9",
        "Abre este domingo",
        "Abierto hoy",
        "Abiertos de lunes a sábado",
        "Abierto 24 horas",
        "Se abre a las 5",
        "Abre 8 p. m.",
        "Cerrado los lunes",
        "Los domingos cerrado",
    ],
)
def test_words_about_hours(text: str) -> None:
    assert vm.speaks_of(text) == (True, False, False)


@pytest.mark.parametrize(
    "text",
    [
        "La dirección está en la foto",
        "Nueva ubicacion",
        "¿Dónde estamos?",
        "Visítanos hoy",
        "Ven al local",
        "Nuestro local en la calle 10",
        "En nuestro local, Cra 5 # 3-20",
    ],
)
def test_words_about_the_place(text: str) -> None:
    assert vm.speaks_of(text) == (False, True, False)


@pytest.mark.parametrize(
    "text",
    [
        "24 horas de sabor",
        "2 x 1 en hamburguesas",
        "Hasta las 2 x 1 se acaban",
        "Hasta las últimas consecuencias",
        "Lleva hasta las 6 unidades",
        "Descuentos hasta la 50%",
        "Envío a domicilio",
        "Abre tu apetito",
        "Direccionamos tu antojo",
        "Sándwich abierto",
        "Ya abierto",
        "Abre tu regalo el domingo",
        "Atendemos con cariño",
        "Atendemos de 2 a 3 personas por mesa",
        "Abierto a sugerencias",
        "Abrimos el apetito",
        "Frasco cerrado al vacío",
        "Ven a nuestro local",
        "",
    ],
)
def test_it_does_not_nag(text: str) -> None:
    assert vm.speaks_of(text) == (False, False, False)


@pytest.mark.parametrize(
    "text",
    [
        "Formas de pago",
        "Todos los medios de pago",
        "Paga con Nequi",
        "Daviplata",
        "Pagomóvil",
        "Pago móvil y Zelle",
        "Mercado Pago",
        "Aceptamos tarjeta",
        "Recibimos pagos en efectivo",
        "Paga con transferencia",
    ],
)
def test_words_about_paying(text: str) -> None:
    assert vm.speaks_of(text) == (False, False, True)


def _notices(text: str, hours: str = "", payments: str = "") -> list[vm.Notice]:
    return vm.notices(text, hours=hours, address="", payments=payments)


def test_the_four_cases() -> None:
    hours = _notices("Abrimos hasta las 11")
    assert [(n.text, n.button, n.view) for n in hours] == [
        (vm.MISSING_HOURS, "Agregar mi horario", "horario")
    ]
    address = _notices("Ven al local")
    assert [(n.button, n.view) for n in address] == [("Agregar mi dirección", "direccion")]
    both = _notices("Visítanos, abrimos hoy")
    assert [(n.text, n.button, n.view) for n in both] == [
        (vm.MISSING_BOTH, "Agregar mis datos", "")
    ]
    saved = _notices("Visítanos, abrimos hoy", hours="Mar a dom 4 a 11")
    assert [n.text for n in saved] == [
        "Tu horario guardado: Mar a dom 4 a 11",
        vm.MISSING_ADDRESS,
    ]
    assert _notices("2 x 1") == []


def test_the_ways_to_pay() -> None:
    missing = _notices("Paga con Nequi")
    assert [(n.text, n.button, n.view) for n in missing] == [
        (vm.MISSING_PAYMENTS, "Agregar mis formas de pago", "pagos")
    ]
    saved = _notices("Paga con Nequi", payments="Efectivo · Nequi")
    assert [(n.text, n.button) for n in saved] == [
        ("Tus formas de pago guardadas: Efectivo · Nequi", "Cambiar")
    ]


def test_the_old_datum_notice() -> None:
    assert info_vm.stale_notice("horario", week=0, pending=0, approved=0).text == ""
    one = info_vm.stale_notice("dirección", week=0, pending=1, approved=0)
    assert one.text == (
        "1 publicación sin publicar muestra tu dirección anterior. Revísala antes de que salga."
    )
    assert [(link.label, link.href) for link in one.links] == [("1 en Por aprobar", "/drafts")]
    many = info_vm.stale_notice("horario", week=2, pending=0, approved=1)
    assert many.text == (
        "3 publicaciones sin publicar muestran tu horario anterior. Revísalas antes de que salgan."
    )
    assert [link.label for link in many.links] == ["2 en Tu semana", "1 en Aprobados"]


def test_what_a_layer_prints_and_where_the_piece_is() -> None:
    spec = {"info_blocks": [{"kind": "hours", "value": "a"}, {"kind": "payment", "value": "x"}]}
    assert outdated_kinds([spec], hours="a", location=None, payment="x") == set()
    assert outdated_kinds([spec], hours=None, location=None, payment="x") == {"hours"}
    assert outdated_kinds([spec], hours="a", location=None) == {"payment"}  # all removed
    assert bucket("approved", {"published", "scheduled"}) == "week"
    assert bucket("approved", {"published"}) == ""
    assert bucket("approved", {"cancelled", "failed"}) == "approved"
    assert bucket("generated", set()) == "pending"


@pytest.mark.parametrize(
    "raw", ["https://otro.sitio/create", "//otro.sitio", "/\\otro.sitio", "javascript:alert(1)"]
)
def test_another_site_is_no_way_back(raw: str) -> None:
    assert safe_return_path(raw) == ""
    assert safe_return_path("/create?paso=2") == "/create?paso=2"
