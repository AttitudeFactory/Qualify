"""m-25017300 — opening hours and address: validation and texts, offline (memory repo)."""

from __future__ import annotations

import random
from collections.abc import Iterable
from datetime import time
from uuid import uuid4

import pytest
from qualify_creative.layer_spec.text_rules import DAYS, ContextSupport, claims_in

from qualify_api.business_info import (
    AddressTooLong,
    BrandNotFound,
    BusinessInfo,
    BusinessInfoService,
    HoursDayInvalid,
    HoursGroup,
    HoursOverlap,
    HoursSameOpenClose,
    HoursTimeInvalid,
    HoursTooManyShifts,
    MemoryBusinessInfoRepository,
    ReferenceTooLong,
    ReferenceWithoutAddress,
    Shift,
    hours_groups,
    hours_sentence,
    piece_hours_text,
)

TENANT, BRAND, USER = uuid4(), uuid4(), uuid4()


def _t(value: str) -> time:
    return time.fromisoformat(value)


def _week(days: Iterable[int], *ranges: tuple[str, str]) -> list[Shift]:
    return [Shift(d, _t(a), _t(b)) for d in days for a, b in ranges]


def _service() -> BusinessInfoService:
    return BusinessInfoService(MemoryBusinessInfoRepository([(TENANT, BRAND)]))


def _save(shifts: list[Shift]) -> BusinessInfo:
    return _service().save_hours(tenant_id=TENANT, brand_id=BRAND, user_id=USER, shifts=shifts)


# --- texts ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("shifts", "piece", "sentence"),
    [
        (
            _week(range(2, 8), ("17:00", "02:00")),
            "Mar a dom 5 p. m. a 2 a. m.",
            "Martes a domingo de 5 p. m. a 2 a. m.",
        ),
        (
            _week([6], ("09:30", "12:00"), ("14:00", "00:00")),
            "Sáb 09:30 a 12:00 y 14:00 a 00:00",
            "Sábado de 9:30 a. m. a mediodía y de 2 p. m. a medianoche",
        ),
        (
            _week([5, 6], ("18:00", "00:00")),
            "Vie y sáb 6 p. m. a medianoche",
            "Viernes y sábado de 6 p. m. a medianoche",
        ),
        (
            _week([1], ("12:00", "17:00")),
            "Lun mediodía a 5 p. m.",
            "Lunes de mediodía a 5 p. m.",
        ),
        (
            _week([1], ("00:30", "12:30")),
            "Lun 12:30 a. m. a 12:30 p. m.",
            "Lunes de 12:30 a. m. a 12:30 p. m.",
        ),
        (
            _week(range(1, 8), ("00:00", "00:00")),
            "Lun a dom 24 horas",
            "Lunes a domingo las 24 horas",
        ),
        (
            _week([5, 6], ("00:00", "00:00")),
            "Vie y sáb todo el día",
            "Viernes y sábado todo el día",
        ),
        (
            _week([1, 2, 3, 5, 6], ("09:00", "17:00")),
            "Lun a mié, vie y sáb 9 a. m. a 5 p. m.",
            "Lunes a miércoles, viernes y sábado de 9 a. m. a 5 p. m.",
        ),
    ],
)
def test_texts(shifts: list[Shift], piece: str, sentence: str) -> None:
    assert hours_sentence(shifts) == sentence
    assert piece_hours_text(shifts) == piece


def test_no_hours_is_not_set() -> None:
    assert piece_hours_text([]) is None
    assert hours_sentence([]) == ""
    assert hours_groups([]) == ()


def test_groups_join_days_with_the_same_ranges() -> None:
    shifts = _week([1, 3], ("14:00", "18:00"), ("09:00", "12:00")) + _week([2], ("09:00", "12:00"))
    assert hours_groups(shifts) == (
        HoursGroup((1, 3), ((_t("09:00"), _t("12:00")), (_t("14:00"), _t("18:00")))),
        HoursGroup((2,), ((_t("09:00"), _t("12:00")),)),
    )


def test_the_piece_text_switches_clock_above_44_characters() -> None:
    at_limit = piece_hours_text(_week([6], ("10:00", "12:00"), ("14:00", "23:00")))
    assert at_limit == "Sáb 10 a. m. a mediodía y 2 p. m. a 11 p. m."
    assert len(at_limit) == 44
    # «Sáb medianoche a 1 a. m. y 3 a. m. a 11 p. m.» would be 45
    over = _week([6], ("00:00", "01:00"), ("03:00", "23:00"))
    assert piece_hours_text(over) == "Sáb 00:00 a 01:00 y 03:00 a 23:00"


@pytest.mark.parametrize(
    "shifts",
    [
        _week(range(2, 8), ("17:00", "02:00")),
        _week([1], ("09:00", "17:00")),
        _week([5, 6], ("00:00", "00:00")),
        _week(range(1, 7), ("00:00", "00:00")),
        _week([1, 2, 4], ("09:00", "13:00"), ("15:00", "19:00")) + _week([6], ("10:00", "14:00")),
    ],
)
def test_the_claim_checker_reads_only_the_open_days(shifts: list[Shift]) -> None:
    open_days = {DAYS[s.weekday - 1] for s in shifts}
    for text in (piece_hours_text(shifts), hours_sentence(shifts)):
        assert text is not None
        claims = claims_in(text, abbreviations=True)
        assert claims.days == open_days, text
        assert "every_day" not in claims.types, text


def test_the_claim_checker_reads_the_open_days_of_random_weeks() -> None:
    rng = random.Random(25017300)
    clock = [time(hour, minute) for hour in range(24) for minute in (0, 30)]
    for _ in range(3000):
        shifts: list[Shift] = []
        for day in rng.sample(range(1, 8), rng.randint(1, 7)):
            if rng.random() < 0.15:
                shifts.append(Shift(day, time(0), time(0)))
                continue
            # Noon and midnight often, the words that replace their figures.
            points = sorted(
                {rng.choice((*clock, time(0), time(12))) for _ in range(rng.choice((2, 4, 6)))}
            )
            shifts += [Shift(day, a, b) for a, b in zip(points[::2], points[1::2])]
        if not shifts:
            continue
        open_days = {DAYS[s.weekday - 1] for s in shifts}
        for text in (piece_hours_text(shifts), hours_sentence(shifts)):
            assert text is not None
            claims = claims_in(text, abbreviations=True)
            assert claims.days == open_days, text
            assert ("every_day" in claims.types) == (len(open_days) == 7), text
            assert "Todos los días" not in text


# --- validation -----------------------------------------------------------------------


def test_split_overnight_and_touching_shifts_are_accepted() -> None:
    shifts = [
        Shift(1, _t("18:00"), _t("02:00")),
        Shift(1, _t("12:00"), _t("18:00")),
        Shift(2, _t("02:00"), _t("10:00")),
        Shift(7, _t("20:00"), _t("00:00")),
    ]
    saved = _save(shifts).shifts
    assert [(s.weekday, s.opens_at) for s in saved] == [
        (1, _t("12:00")),
        (1, _t("18:00")),
        (2, _t("02:00")),
        (7, _t("20:00")),
    ]


@pytest.mark.parametrize(
    ("shifts", "error"),
    [
        ([Shift(0, _t("09:00"), _t("10:00"))], HoursDayInvalid),
        ([Shift(8, _t("09:00"), _t("10:00"))], HoursDayInvalid),
        ([Shift(1, time(9, 0, 30), _t("10:00"))], HoursTimeInvalid),
        ([Shift(1, _t("09:00"), _t("09:00"))], HoursSameOpenClose),
        (_week([1], ("08:00", "09:00"), ("10:00", "11:00")) * 2, HoursTooManyShifts),
        (_week([1], ("09:00", "13:00"), ("12:00", "15:00")), HoursOverlap),
        (_week([1], ("09:00", "13:00"), ("09:00", "13:00")), HoursOverlap),
        (_week([1], ("00:00", "00:00"), ("09:00", "10:00")), HoursOverlap),
    ],
)
def test_refusals(shifts: list[Shift], error: type[Exception]) -> None:
    with pytest.raises(error):
        _save(shifts)


@pytest.mark.parametrize(
    ("overnight", "following", "names"),
    [
        (1, 2, ("lunes", "martes")),
        (7, 1, ("domingo", "lunes")),
    ],
)
def test_overnight_overlap_names_both_days(
    overnight: int, following: int, names: tuple[str, str]
) -> None:
    late = Shift(overnight, _t("20:00"), _t("03:00"))
    early = Shift(following, _t("02:00"), _t("10:00"))
    for shifts in ([late, early], [early, late]):
        with pytest.raises(HoursOverlap) as refused:
            _save(shifts)
        assert refused.value.message == (
            f"El horario del {names[0]} cierra después de medianoche y se cruza con el "
            f"del {names[1]}. Cambia uno de los dos."
        )


def test_address_is_trimmed_limited_and_cleared() -> None:
    service = _service()
    keys = {"tenant_id": TENANT, "brand_id": BRAND, "user_id": USER}
    saved = service.save_address(**keys, address="  Calle 5 \n # 4-32 ", reference=" Local 2 ")
    assert (saved.address, saved.address_reference) == ("Calle 5 # 4-32", "Local 2")
    service.save_address(**keys, address="a" * 256, reference="b" * 120)
    with pytest.raises(AddressTooLong):
        service.save_address(**keys, address="a" * 257)
    with pytest.raises(ReferenceTooLong):
        service.save_address(**keys, address="a", reference="b" * 121)
    with pytest.raises(ReferenceWithoutAddress):
        service.save_address(**keys, address="  ", reference="Local 2")
    cleared = service.save_address(**keys, address="")
    assert (cleared.address, cleared.address_reference) == ("", "")


def test_an_empty_week_clears_and_an_unknown_brand_is_refused() -> None:
    service = _service()
    keys = {"tenant_id": TENANT, "brand_id": BRAND, "user_id": USER}
    service.save_hours(**keys, shifts=_week([1], ("09:00", "10:00")))
    assert service.save_hours(**keys, shifts=[]).shifts == ()
    with pytest.raises(BrandNotFound):
        service.save_hours(tenant_id=TENANT, brand_id=uuid4(), user_id=USER, shifts=[])
    assert service.get(tenant_id=TENANT, brand_id=uuid4()) == BusinessInfo()


@pytest.mark.parametrize(
    ("shifts", "sentence", "piece"),
    [
        (
            _week([2, 3, 4, 5, 6, 7], ("17:00", "23:00")),
            "Martes a domingo de 17:00 a 23:00",
            "Mar a dom 17:00 a 23:00",
        ),
        (
            _week([1, 2, 3, 4, 5], ("12:00", "15:00"), ("18:30", "23:00")),
            "Lunes a viernes de 12:00 a 15:00 y de 18:30 a 23:00",
            "Lun a vie 12:00 a 15:00 y 18:30 a 23:00",
        ),
        (
            _week([5, 6], ("17:00", "02:00")),
            "Viernes y sábado de 17:00 a 02:00",
            "Vie y sáb 17:00 a 02:00",
        ),
        (
            _week(range(1, 8), ("00:00", "00:00")),
            "Lunes a domingo las 24 horas",
            "Lun a dom 24 horas",
        ),
    ],
)
def test_the_24_hour_clock_of_uruguay(shifts: list[Shift], sentence: str, piece: str) -> None:
    assert hours_sentence(shifts, twenty_four_hour=True) == sentence
    assert piece_hours_text(shifts, twenty_four_hour=True) == piece


@pytest.mark.parametrize(
    ("opens", "closes", "true", "false"),
    [
        ("17:00", "23:00", "Abrimos de 5 p. m. a 11 p. m.", "Abrimos de 9 p. m. a 11 p. m."),
        ("09:00", "11:00", "Abrimos de 9 a. m. a 11 a. m.", "Abrimos hasta las 11 p. m."),
        ("10:00", "12:00", "Abrimos hasta las 12:00", "Abrimos a las 10 p. m."),
        ("18:00", "02:00", "Abrimos hasta las 02:00", "Abrimos hasta las 3 a. m."),
    ],
)
def test_the_claim_check_reads_24_hour_saved_hours(
    opens: str, closes: str, true: str, false: str
) -> None:
    saved = piece_hours_text(_week(range(1, 8), (opens, closes)), twenty_four_hour=True)
    support = ContextSupport.of([], saved_hours=saved)
    assert support.unsupported(claims_in(true)) == []
    assert support.unsupported(claims_in(false))
