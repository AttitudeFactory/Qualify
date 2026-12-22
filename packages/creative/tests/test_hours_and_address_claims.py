"""m-25017300: the times and address fragments a text states, one rule per test. The wider
measured cases live in `packages/api/evals/capa_texto/reglas_set.json` (split «verified»)."""

from __future__ import annotations

import pytest

from qualify_creative.layer_spec.text_rules import ContextSupport, claims_in

WEEK = "Lun a vie 9 a. m. a 5 p. m.; Sáb 9 a. m. a mediodía"


def _false(text: str, *brief: str, hours: str | None = WEEK) -> list[str]:
    support = ContextSupport.of(brief, saved_hours=hours)
    return [kind for kind, _ in support.unsupported(claims_in(text))]


@pytest.mark.parametrize(
    "written",
    ["5 p. m.", "5pm", "5 p.m.", "17:00", "17 h", "5 de la tarde"],
)
def test_the_usual_ways_of_writing_a_time_are_one_time(written: str) -> None:
    assert _false(f"De lunes a viernes hasta las {written}") == []


@pytest.mark.parametrize(
    "written",
    ["9 a 5", "9 hasta las 5", "9-17", "9:00 a 17:00", "9 – 5"],
)
def test_the_usual_ways_of_writing_a_range(written: str) -> None:
    assert _false(f"De lunes a viernes abrimos de {written}") == []


@pytest.mark.parametrize(
    ("text", "ok"),
    [
        ("Sábado hasta las 12", True),
        ("Sábado hasta las 5 p. m.", False),
        ("Sáb hasta las 5 p. m.", False),
        ("Hasta las 5 p. m.", False),  # not true on every open day
        ("Lunes hasta las 5 p. m., sábado hasta mediodía", True),
    ],
)
def test_a_day_named_with_a_time_must_match_that_day(text: str, ok: bool) -> None:
    assert ("times" not in _false(text)) == ok


@pytest.mark.parametrize(
    ("closes", "ok"),
    [("9 p. m.", False), ("10 p. m.", True), ("medianoche", True), ("2 a. m.", True)],
)
def test_late_needs_a_late_closing(closes: str, ok: bool) -> None:
    hours = f"Lun a dom 1 p. m. a {closes}"
    assert (_false("Abierto hasta tarde", hours=hours) == []) == ok


def test_the_owner_s_brief_supports_a_time_and_a_denial_does_not() -> None:
    assert _false("Abierto hasta las 11 p. m.", "Hoy abrimos hasta las 11 pm") == []
    assert "times" in _false("Abierto hasta las 11 p. m.", "No abrimos hasta las 11 pm")


@pytest.mark.parametrize(
    "text",
    ["Listo en 30 minutos", "24 horas de fermentación", "Para 2 a 3 personas", "Desde 15"],
)
def test_a_duration_or_a_count_is_no_time(text: str) -> None:
    assert claims_in(text).times == ()


@pytest.mark.parametrize(
    "text",
    ["Cra. 7 # 12-45", "CARRERA 7 No. 12-45", "cra 7 #12-45", "Carrera 7, # 12 45"],
)
def test_one_address_however_it_is_written(text: str) -> None:
    assert _false(text, "Estamos en la Kra 7 # 12 - 45") == []
    assert _false(text) == ["address"]


@pytest.mark.parametrize(
    "text",
    ["#1 en sabor", "#Hamburguesas2026", "Sabor de calle 100 % casero", "Combo 3 a 15.000"],
)
def test_no_address_in_a_hashtag_a_rank_or_a_price(text: str) -> None:
    assert claims_in(text).addresses == ()
