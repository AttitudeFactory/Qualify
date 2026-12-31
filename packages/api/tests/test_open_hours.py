"""Open now, the next opening and its text (m-25460500). 2026-12-28 is a Monday."""

from __future__ import annotations

from datetime import datetime, time
from zoneinfo import ZoneInfo

import pytest

from qualify_api.open_hours import (
    Shift,
    is_open,
    last_closed_period,
    last_closing,
    next_closing,
    next_opening,
    opening_text,
)


def _t(text: str) -> time:
    return time.fromisoformat(text)


def _week(opens: str, closes: str, days: range | tuple[int, ...] = range(1, 8)) -> list[Shift]:
    return [Shift(d, _t(opens), _t(closes)) for d in days]


def _dt(day: int, clock: str) -> datetime:
    return datetime.combine(datetime(2026, 12, day), _t(clock))


BIANKI = _week("16:00", "23:00")


@pytest.mark.parametrize(
    ("clock", "expected"),
    [("15:59", False), ("16:00", True), ("22:59", True), ("23:00", False), ("00:30", False)],
)
def test_the_opening_minute_is_open_and_the_closing_one_is_not(clock: str, expected: bool) -> None:
    assert is_open(BIANKI, _dt(28, clock)) is expected


def test_no_hours_is_unknown_never_closed() -> None:
    now = _dt(28, "03:00")
    assert is_open([], now) is None
    assert next_opening([], now) is None
    assert last_closing([], now) is None


def test_open_has_no_next_opening_nor_last_closing() -> None:
    assert next_opening(BIANKI, _dt(28, "18:00")) is None
    assert last_closing(BIANKI, _dt(28, "18:00")) is None


def test_the_last_closed_period_ends_now_or_when_it_opened() -> None:
    assert last_closed_period(BIANKI, _dt(29, "10:00")) == (_dt(28, "23:00"), _dt(29, "10:00"))
    for now in ("16:00", "18:00"):
        assert last_closed_period(BIANKI, _dt(29, now)) == (_dt(28, "23:00"), _dt(29, "16:00"))
    # One shift a week, over the week's edge: Sunday 22:00 to Monday 02:00.
    sunday = _week("22:00", "02:00", (7,))
    assert last_closed_period(sunday, _dt(28, "01:00")) == (_dt(21, "02:00"), _dt(27, "22:00"))
    assert last_closed_period([], _dt(28, "18:00")) is None
    assert last_closed_period(_week("00:00", "00:00"), _dt(28, "18:00")) is None


def test_the_closed_period_is_the_same_before_and_after_midnight() -> None:
    for now in (_dt(28, "23:30"), _dt(29, "00:30"), _dt(29, "15:59")):
        assert last_closing(BIANKI, now) == _dt(28, "23:00")
        assert next_opening(BIANKI, now) == _dt(29, "16:00")


def test_split_shifts_close_between_them() -> None:
    split = _week("08:00", "12:00") + _week("14:00", "18:00")
    assert is_open(split, _dt(28, "13:00")) is False
    assert next_opening(split, _dt(28, "13:00")) == _dt(28, "14:00")
    assert last_closing(split, _dt(28, "13:00")) == _dt(28, "12:00")


def test_an_overnight_shift_is_open_the_next_morning_across_the_week() -> None:
    sunday = [Shift(7, _t("20:00"), _t("02:00"))]
    assert is_open(sunday, _dt(28, "01:59")) is True  # Monday, from Sunday's shift
    assert is_open(sunday, _dt(28, "02:00")) is False
    assert last_closing(sunday, _dt(28, "09:00")) == _dt(28, "02:00")
    assert next_opening(sunday, _dt(28, "09:00")) == datetime(2027, 1, 3, 20)


def test_twenty_four_hours_never_closes() -> None:
    always = _week("00:00", "00:00")
    for day in range(25, 32):
        assert is_open(always, _dt(day, "00:00")) is True
        assert is_open(always, _dt(day, "23:59")) is True


def test_the_next_closing_is_none_when_it_never_closes() -> None:
    assert next_closing(BIANKI, _dt(28, "18:00")) == _dt(28, "23:00")
    assert next_closing(BIANKI, _dt(28, "23:00")) == _dt(29, "23:00")
    assert next_closing(_week("00:00", "00:00"), _dt(28, "18:00")) is None
    assert next_closing([], _dt(28, "18:00")) is None


def test_adjacent_shifts_are_one_opening() -> None:
    late = [Shift(1, _t("20:00"), _t("00:00")), Shift(2, _t("00:00"), _t("03:00"))]
    assert is_open(late, _dt(29, "00:00")) is True
    assert last_closing(late, _dt(29, "10:00")) == _dt(29, "03:00")


def test_closed_days_and_the_week_wrap() -> None:
    weekdays = _week("09:00", "17:00", range(1, 6))
    saturday = _dt(26, "10:00")
    assert next_opening(weekdays, saturday) == _dt(28, "09:00")
    assert last_closing(weekdays, saturday) == _dt(25, "17:00")
    monday = [Shift(1, _t("09:00"), _t("17:00"))]
    assert next_opening(monday, _dt(28, "18:00")) == datetime(2027, 1, 4, 9)
    assert last_closing(monday, _dt(28, "08:00")) == _dt(21, "17:00")


def test_an_aware_time_keeps_its_zone_and_wall_clock_over_a_clock_change() -> None:
    zone = ZoneInfo("America/New_York")  # clocks go back on 2026-11-01
    found = next_opening(_week("09:00", "17:00"), datetime(2026, 10, 31, 20, tzinfo=zone))
    assert found == datetime(2026, 11, 1, 9, tzinfo=zone)


@pytest.mark.parametrize(
    ("now", "opening", "uy", "expected"),
    [
        (_dt(28, "10:00"), _dt(28, "16:00"), False, "hoy a las 4 p. m."),
        (_dt(28, "23:30"), _dt(29, "16:00"), False, "mañana a las 4 p. m."),
        (_dt(26, "10:00"), _dt(28, "08:30"), False, "el lunes a las 8:30 a. m."),
        (_dt(28, "10:00"), _dt(28, "13:00"), False, "hoy a la 1 p. m."),
        (_dt(28, "10:00"), _dt(28, "12:00"), False, "hoy a mediodía"),
        (_dt(28, "22:00"), _dt(29, "00:00"), False, "hoy a medianoche"),
        (_dt(28, "22:00"), _dt(31, "00:00"), False, "el jueves a las 12 a. m."),
        (_dt(28, "18:00"), datetime(2027, 1, 4, 9), False, "el próximo lunes a las 9 a. m."),
        (_dt(28, "10:00"), _dt(28, "16:00"), True, "hoy a las 16:00"),
        (_dt(28, "22:00"), _dt(29, "00:00"), True, "mañana a las 00:00"),
        (_dt(28, "00:10"), _dt(28, "01:00"), True, "hoy a la 01:00"),
    ],
)
def test_the_text_of_the_next_opening(
    now: datetime, opening: datetime, uy: bool, expected: str
) -> None:
    assert opening_text(opening, now, twenty_four_hour=uy) == expected
