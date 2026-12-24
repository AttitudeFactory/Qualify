"""«Datos de tu negocio» (m-25017300): the pure rules and texts, against the spec's tables."""

from __future__ import annotations

import json
from datetime import time
from uuid import uuid4

import pytest
from qualify_api.business_info import (
    BusinessInfoService,
    HoursOverlap,
    MemoryBusinessInfoRepository,
    Shift,
    clean_shifts,
)
from qualify_creative.layer_spec.schema import catalog

from . import business_info_provider as provider
from . import business_info_vm as vm
from .business_info_page import business_info_index
from .catalog_vm import safe_return_path
from .connections_vm import safe_return_path as connections_return_path
from .ui.layout import NAV_ROUTES
from .ui.nav_vm import current_routes


def _week(days: range | list[int], *ranges: tuple[str, str]) -> vm.Week:
    return {day: list(ranges) for day in days}


def _shown(week: vm.Week, uy: bool) -> str:
    return vm.preview_text(clean_shifts(vm.shifts_from_week(week)), uy)


@pytest.mark.parametrize(
    ("week", "colombia", "uruguay"),
    [
        (
            _week(range(2, 8), ("17:00", "23:00")),
            "Mar a dom 5 p. m. a 11 p. m.",
            "Mar a dom 17:00 a 23:00",
        ),
        (
            _week(range(2, 8), ("17:00", "02:00")),
            "Mar a dom 5 p. m. a 2 a. m.",
            "Mar a dom 17:00 a 02:00",
        ),
        (
            _week(range(1, 8), ("17:00", "00:00")),
            "Lun a dom 5 p. m. a medianoche",
            "Lun a dom 17:00 a 00:00",
        ),
        (
            _week(range(1, 6), ("12:00", "15:00"), ("18:30", "23:00")),
            "Lun a vie 12:00 a 15:00 y 18:30 a 23:00",
            "Lun a vie 12:00 a 15:00 y 18:30 a 23:00",
        ),
        (_week(range(1, 8), vm.ALL_DAY), "Lun a dom 24 horas", "Lun a dom 24 horas"),
        (_week([5, 6], vm.ALL_DAY), "Vie y sáb todo el día", "Vie y sáb todo el día"),
        (
            _week([1, 3], ("08:30", "12:00")),
            "Lun y mié 8:30 a. m. a mediodía",
            "Lun y mié 08:30 a 12:00",
        ),
    ],
)
def test_the_preview_is_the_images_text(week: vm.Week, colombia: str, uruguay: str) -> None:
    assert _shown(week, False) == colombia
    assert _shown(week, True) == uruguay


def test_the_card_names_the_closed_days_after_the_open_ones() -> None:
    shifts = clean_shifts(vm.shifts_from_week(_week(range(2, 8), ("16:00", "23:00"))))
    assert vm.hours_summary(shifts, False) == (
        "Martes a domingo de 4 p. m. a 11 p. m. Lunes, cerrado."
    )
    assert vm.hours_summary(shifts, True) == "Martes a domingo de 16:00 a 23:00. Lunes, cerrado."
    every = clean_shifts(vm.shifts_from_week(_week(range(1, 8), ("16:00", "23:00"))))
    assert vm.hours_summary(every, False) == "Lunes a domingo de 4 p. m. a 11 p. m."
    assert vm.hours_summary((), False) == ""


def test_closing_times_start_after_the_opening_and_wrap_to_the_next_day() -> None:
    same, following = vm.closes_choices("17:00", "", False)
    assert same[0].value == "17:30" and same[-1].value == "23:30"
    assert following[0].value == "00:00" and following[0].label == "medianoche"
    assert following[-1].value == "16:30"
    assert "17:00" not in {c.value for c in same + following}


def test_a_saved_quarter_hour_stays_in_its_place() -> None:
    values = [c.value for c in vm.opens_choices("11:15", False)]
    assert values[values.index("11:00") + 1] == "11:15"
    same, _ = vm.closes_choices("09:00", "11:15", False)
    assert "11:15" in [c.value for c in same]
    week = vm.week_from_shifts([Shift(2, time(11, 15), time(20, 0))])
    week[3] = [("10:00", "12:00")]
    assert week[2] == [("11:15", "20:00")]
    assert vm.shifts_from_week(week)[0].opens_at == time(11, 15)


def test_changing_the_opening_empties_a_closing_that_no_longer_holds() -> None:
    assert vm.keeps_closing("17:00", "18:00", "23:00") == "23:00"
    assert vm.keeps_closing("17:00", "23:00", "23:00") == ""
    assert vm.keeps_closing("17:00", "19:00", "18:00") == ""  # would become the next day
    assert vm.keeps_closing("17:00", "18:00", "02:00") == "02:00"


@pytest.mark.parametrize(
    ("opens", "closes", "uy", "said"),
    [
        ("17:00", "02:00", False, "Cierras a las 2 a. m. del día siguiente."),
        ("17:00", "01:00", False, "Cierras a la 1 a. m. del día siguiente."),
        ("17:00", "01:00", True, "Cierras a la 01:00 del día siguiente."),
        ("17:00", "12:00", False, "Cierras al mediodía del día siguiente."),
        ("17:00", "00:00", False, ""),
        ("17:00", "23:00", False, ""),
    ],
)
def test_the_next_day_notice(opens: str, closes: str, uy: bool, said: str) -> None:
    assert vm.next_day_notice(opens, closes, uy) == said


def test_an_overlap_across_midnight_names_and_marks_the_two_days() -> None:
    week = {5: [("18:00", "03:00")], 6: [("02:00", "10:00")]}
    with pytest.raises(HoursOverlap) as refused:
        clean_shifts(vm.shifts_from_week(week))
    assert vm.hours_refusal(refused.value) == (
        "El horario del viernes cierra después de medianoche y se cruza con el del sábado. "
        "Cambia uno de los dos."
    )
    assert sorted(vm.refused_days(refused.value)) == [5, 6]
    with pytest.raises(HoursOverlap) as same_day:
        clean_shifts(vm.shifts_from_week({1: [("08:00", "12:00"), ("11:00", "13:00")]}))
    assert vm.hours_refusal(same_day.value).startswith("Ese horario se cruza")
    assert vm.refused_days(same_day.value) == []


def test_the_limits_are_the_image_layouts_own() -> None:
    limits = {
        layout["info_value"][fmt][0]
        for layout in catalog()["layouts"].values()
        if layout.get("info_kinds")
        for fmt in layout["info_value"]
    }
    assert limits == {vm.SQUARE_LIMIT, vm.IMAGE_LIMIT}


@pytest.mark.parametrize(
    ("letters", "address", "hours"),
    [
        (44, "", ""),
        (45, vm.ADDRESS_LONG_SQUARE, vm.LONG_SQUARE),
        (60, vm.ADDRESS_LONG_SQUARE, vm.LONG_SQUARE),
        (61, vm.ADDRESS_LONG_EVERY, vm.LONG_EVERY),
    ],
)
def test_length_notices(letters: int, address: str, hours: str) -> None:
    assert vm.address_length_notice("a" * letters) == address
    assert vm.hours_length_notice("a" * letters) == hours


def test_the_four_whatsapp_cases() -> None:
    one = [vm.Line("+57 300", "Calle 10 #5-20, Centro")]
    # none here, one there: it is the one the images use
    assert vm.whatsapp_address(one) == "Calle 10 #5-20, Centro"
    assert vm.difference_note("", one) == ""
    # the same, but for case, accents, double spaces and punctuation
    assert vm.difference_note("calle  10 # 5 20 centro", one) == ""
    assert vm.other_whatsapp_address("CALLE 10 #5-20 Céntro", one) == ""
    assert vm.difference_note("Carrera 7", one) == (
        "En tu WhatsApp sale otra dirección: «Calle 10 #5-20, Centro». Tus imágenes usan la "
        "de aquí."
    )
    # here but not there, or no number
    assert vm.difference_note("Carrera 7", [vm.Line("+57 300", "")]) == ""
    assert vm.difference_note("Carrera 7", []) == ""
    two = [vm.Line("+57 300", "Carrera 7"), vm.Line("+57 311", "Avenida 1")]
    assert vm.difference_note("Carrera 7", two).startswith("En tu WhatsApp +57 311 sale otra")


def test_payments_line() -> None:
    assert vm.payments_summary([("Efectivo", True), ("Zelle", False), ("Pago móvil", True)]) == (
        "Efectivo · Pago móvil"
    )
    assert vm.payments_summary([]) == vm.NO_PAYMENTS
    assert vm.payments_summary([("Zelle", False)]) == vm.NONE_OFFERED


def test_the_way_back_is_only_ever_inside_the_app() -> None:
    assert safe_return_path("/create?modo=variaciones") == "/create?modo=variaciones"
    for outside in ("https://otro.sitio", "//otro.sitio", "javascript:alert(1)", "/\\otro"):
        assert safe_return_path(outside) == ""


def test_only_tu_marca_is_lit() -> None:
    assert current_routes(NAV_ROUTES, vm.ROUTE) == ["/brand/kit"]


def test_addresses_of_the_screen() -> None:
    assert vm.address_for("") == "/brand/negocio"
    assert vm.address_for("horario", 2) == "/brand/negocio?dato=horario&paso=2"
    assert vm.params_of("http://x/brand/negocio?dato=direccion&volver=%2Fcreate") == {
        "dato": "direccion",
        "volver": "/create",
    }


def test_the_website_screen_in_its_literal_words() -> None:
    page = str(business_info_index())
    for words in (
        "Página web (opcional)",
        "Todavía no la has puesto. Tu publicación de contacto sale sin ella.",
        "Agregar mi página web",
        "Cambiar mi página web",
        "¿Cuál es tu página web?",
        "Sale en tu publicación de contacto. Para ver cuántas personas la visitan, ve a "
        "Resultados.",
        "Guardar página web",
        "Guardar y volver",
        "Quitar mi página web",
        "¿Quitar tu página web?",
        "Tus publicaciones de contacto nuevas dejan de mostrarla. Las que ya creaste no cambian.",
        "Conservar",
        "Quitar página web",
        "Tienes cambios sin guardar en tu página web.",
    ):
        assert json.dumps(words)[1:-1] in page, words  # the page escapes non-ASCII
    for attribute in ('inputMode:"url"', 'autoCapitalize:"none"', 'autoCorrect:"off"'):
        assert attribute in page, attribute
    assert 'spellCheck:"false"' in page


@pytest.mark.parametrize("path", vm.DATA_RETURN_PATHS)
def test_tus_redes_goes_back_to_the_data_publications(path: str) -> None:
    assert connections_return_path(path) == path


def test_a_second_business_never_sees_the_website(monkeypatch: pytest.MonkeyPatch) -> None:
    first, second = uuid4(), uuid4()
    repo = MemoryBusinessInfoRepository([(first, first), (second, second)])
    service = BusinessInfoService(repo)
    monkeypatch.setattr(provider, "_service", lambda: service)
    monkeypatch.setattr(provider, "_brand", lambda tenant: tenant)
    monkeypatch.setattr(provider, "acting_user_id", lambda _t: None)
    provider.save_website(first, "minegocio.com")
    assert service.get(tenant_id=first, brand_id=first).website == "minegocio.com"
    assert service.get(tenant_id=second, brand_id=second).website == ""
    provider.remove_website(second)
    assert service.get(tenant_id=first, brand_id=first).website == "minegocio.com"
