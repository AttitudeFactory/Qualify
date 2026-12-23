"""A brand's week of opening hours: validation and its texts. Pure, no I/O.

A shift with `closes_at < opens_at` closes the next day; 00:00 to 00:00 is 24 hours. A day
without shifts is closed; a week without shifts is «not set».

The texts name OPEN days only: the claim checker (`layer_spec.text_rules`) counts any day
it reads in the saved hours as open, so «lunes cerrado» would open Mondays. For the same
reason «24 horas», which it reads as «every day», is written only when all seven days are
open around the clock; otherwise a whole day is «todo el día».
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import time

from qualify_api.business_info.errors import (
    HoursDayInvalid,
    HoursOverlap,
    HoursSameOpenClose,
    HoursTimeInvalid,
    HoursTooManyShifts,
)

MAX_SHIFTS_PER_DAY = 3
#: Above this many characters the piece text switches to the 24-hour clock.
PIECE_TEXT_CHARS = 44

_DAY_MINUTES = 24 * 60
_WEEK_MINUTES = 7 * _DAY_MINUTES
_MIDNIGHT = time(0, 0)
_DAY_NAMES = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
_DAY_SHORT = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")


@dataclass(frozen=True)
class Shift:
    weekday: int  # 1 = Monday … 7 = Sunday
    opens_at: time
    closes_at: time


@dataclass(frozen=True)
class HoursGroup:
    """The days (1-7, in order) that share the same ranges of (opens_at, closes_at)."""

    days: tuple[int, ...]
    ranges: tuple[tuple[time, time], ...]


def _minutes(value: time) -> int:
    return value.hour * 60 + value.minute


def _interval(shift: Shift) -> tuple[int, int]:
    """(start, end) in minutes from Monday 00:00; `end` may pass the end of the week."""
    start = (shift.weekday - 1) * _DAY_MINUTES + _minutes(shift.opens_at)
    length = (_minutes(shift.closes_at) - _minutes(shift.opens_at)) % _DAY_MINUTES
    return start, start + (length or _DAY_MINUTES)


def clean_shifts(shifts: Sequence[Shift]) -> tuple[Shift, ...]:
    """The week sorted by day and opening time, or the first refusal."""
    for shift in shifts:
        if shift.weekday not in range(1, 8):
            raise HoursDayInvalid()
        for value in (shift.opens_at, shift.closes_at):
            if value.second or value.microsecond or value.tzinfo is not None:
                raise HoursTimeInvalid()
        if shift.opens_at == shift.closes_at and shift.opens_at != _MIDNIGHT:
            raise HoursSameOpenClose()
    ordered = tuple(sorted(shifts, key=lambda s: (s.weekday, s.opens_at)))
    for day in range(1, 8):
        if sum(s.weekday == day for s in ordered) > MAX_SHIFTS_PER_DAY:
            raise HoursTooManyShifts()
    for i, first in enumerate(ordered):
        for second in ordered[i + 1 :]:
            _refuse_overlap(first, second)
    return ordered


def _refuse_overlap(first: Shift, second: Shift) -> None:
    a_start, a_end = _interval(first)
    b_start, b_end = _interval(second)
    # The week is a circle: Sunday night runs into Monday morning.
    for offset in (-_WEEK_MINUTES, 0, _WEEK_MINUTES):
        if a_start < b_end + offset and b_start + offset < a_end:
            if first.weekday == second.weekday:
                raise HoursOverlap()
            # The one that started first ran past midnight into the other's day.
            if a_start >= b_start + offset:
                overnight, following = second, first
            else:
                overnight, following = first, second
            raise HoursOverlap(
                f"El horario del {_DAY_NAMES[overnight.weekday - 1]} cierra después de "
                f"medianoche y se cruza con el del {_DAY_NAMES[following.weekday - 1]}. "
                "Cambia uno de los dos.",
                days=(overnight.weekday, following.weekday),
            )


def hours_groups(shifts: Sequence[Shift]) -> tuple[HoursGroup, ...]:
    """Open days grouped by identical ranges, ordered by each group's first day."""
    groups: dict[tuple[tuple[time, time], ...], list[int]] = {}
    for day in range(1, 8):
        ranges = tuple(
            sorted((s.opens_at, s.closes_at) for s in shifts if s.weekday == day),
        )
        if ranges:
            groups.setdefault(ranges, []).append(day)
    return tuple(HoursGroup(tuple(days), ranges) for ranges, days in groups.items())


def _days_text(days: Sequence[int], names: Sequence[str]) -> str:
    """«mar a dom», «lun a mié, vie y sáb»: three or more in a row become a range."""
    runs: list[list[int]] = []
    for day in days:
        if runs and day == runs[-1][-1] + 1:
            runs[-1].append(day)
        else:
            runs.append([day])
    items: list[str] = []
    for run in runs:
        if len(run) >= 3:
            items.append(f"{names[run[0] - 1]} a {names[run[-1] - 1]}")
        else:
            items.extend(names[day - 1] for day in run)
    if len(items) == 1:
        return items[0]
    return f"{', '.join(items[:-1])} y {items[-1]}"


def _twelve_hour(value: time) -> str:
    if not value.minute and value.hour % 12 == 0:
        return "mediodía" if value.hour else "medianoche"
    hour = value.hour % 12 or 12
    minutes = f":{value.minute:02d}" if value.minute else ""
    return f"{hour}{minutes} {'a. m.' if value.hour < 12 else 'p. m.'}"


def _twenty_four_hour(value: time) -> str:
    return f"{value:%H:%M}"


def clock_text(value: time, *, twenty_four_hour: bool = False) -> str:
    """One time as the texts above write it: «8:30 a. m.», «mediodía», or «08:30»."""
    return _twenty_four_hour(value) if twenty_four_hour else _twelve_hour(value)


def day_name(weekday: int) -> str:
    """1 → «lunes»."""
    return _DAY_NAMES[weekday - 1]


def day_short_name(weekday: int) -> str:
    """1 → «lun»."""
    return _DAY_SHORT[weekday - 1]


def days_text(days: Sequence[int]) -> str:
    """The full names of `days` (1-7, in order): «martes a domingo», «lunes y jueves»."""
    return _days_text(days, _DAY_NAMES)


def _is_all_day(group: HoursGroup) -> bool:
    return group.ranges == ((_MIDNIGHT, _MIDNIGHT),)


def _capitalized(text: str) -> str:
    return text[:1].upper() + text[1:]


def _piece_text(groups: Sequence[HoursGroup], clock: Callable[[time], str]) -> str:
    parts: list[str] = []
    for group in groups:
        if _is_all_day(group):
            ranges = "24 horas" if len(group.days) == 7 else "todo el día"
        else:
            ranges = " y ".join(f"{clock(a)} a {clock(b)}" for a, b in group.ranges)
        parts.append(f"{_days_text(group.days, _DAY_SHORT)} {ranges}")
    return _capitalized("; ".join(parts))


def piece_hours_text(shifts: Sequence[Shift], *, twenty_four_hour: bool = False) -> str | None:
    """The compact text for a piece («Mar a dom 5 p. m. a 2 a. m.»), on the 24-hour clock
    when `twenty_four_hour` (Uruguay) or when it would pass `PIECE_TEXT_CHARS`. None when no
    hours are set. The result may still be longer than a layout admits: whoever places it
    checks."""
    groups = hours_groups(shifts)
    if not groups:
        return None
    text = _piece_text(groups, _twenty_four_hour if twenty_four_hour else _twelve_hour)
    return text if len(text) <= PIECE_TEXT_CHARS else _piece_text(groups, _twenty_four_hour)


def hours_sentence(shifts: Sequence[Shift], *, twenty_four_hour: bool = False) -> str:
    """The week in full words, for reading («Martes a domingo de 5 p. m. a 2 a. m.»), on the
    24-hour clock when `twenty_four_hour` (Uruguay). Empty when no hours are set."""
    clock = _twenty_four_hour if twenty_four_hour else _twelve_hour
    parts: list[str] = []
    for group in hours_groups(shifts):
        if _is_all_day(group):
            ranges = "las 24 horas" if len(group.days) == 7 else "todo el día"
        else:
            ranges = " y ".join(f"de {clock(a)} a {clock(b)}" for a, b in group.ranges)
        parts.append(f"{_days_text(group.days, _DAY_NAMES)} {ranges}")
    return _capitalized("; ".join(parts))
