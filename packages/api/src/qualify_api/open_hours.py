"""Is a business open now, and when does it open next (m-25460500).

A leaf: `whatsapp` needs the hours and `business_info` imports `whatsapp`, so the shift, its
clock texts and the arithmetic live here, outside both, and import no other module of
`qualify_api`. `business_info` still owns the hours: it validates, writes and describes them.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from uuid import UUID

from sqlalchemy import column, select, table
from sqlalchemy.orm import Session

_DAY_MINUTES = 24 * 60
WEEK_MINUTES = 7 * _DAY_MINUTES
DAY_NAMES = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")

#: `business_info.models.BrandOpeningHours`, only the columns read here.
_HOURS = table(
    "brand_opening_hours",
    column("tenant_id"),
    column("brand_id"),
    column("weekday"),
    column("opens_at"),
    column("closes_at"),
)


@dataclass(frozen=True)
class Shift:
    weekday: int  # 1 = Monday … 7 = Sunday
    opens_at: time
    closes_at: time


def _minutes(value: time) -> int:
    return value.hour * 60 + value.minute


def shift_interval(shift: Shift) -> tuple[int, int]:
    """(start, end) in minutes from Monday 00:00; `end` may pass the end of the week."""
    start = (shift.weekday - 1) * _DAY_MINUTES + _minutes(shift.opens_at)
    length = (_minutes(shift.closes_at) - _minutes(shift.opens_at)) % _DAY_MINUTES
    return start, start + (length or _DAY_MINUTES)


def twelve_hour(value: time) -> str:
    if not value.minute and value.hour % 12 == 0:
        return "mediodía" if value.hour else "medianoche"
    hour = value.hour % 12 or 12
    minutes = f":{value.minute:02d}" if value.minute else ""
    return f"{hour}{minutes} {'a. m.' if value.hour < 12 else 'p. m.'}"


def twenty_four_hour_clock(value: time) -> str:
    return f"{value:%H:%M}"


def clock_text(value: time, *, twenty_four_hour: bool = False) -> str:
    """One time as the texts above write it: «8:30 a. m.», «mediodía», or «08:30»."""
    return twenty_four_hour_clock(value) if twenty_four_hour else twelve_hour(value)


def day_name(weekday: int) -> str:
    """1 → «lunes»."""
    return DAY_NAMES[weekday - 1]


# --- Open now, and when it opens next -----------------------------------------------------
#
# Wall-clock arithmetic: `local_dt` is the business's own time (naive, or aware in its zone)
# and so is every result. No shifts means «not set», never «closed»: `is_open` is None.


def _open_spans(shifts: Sequence[Shift]) -> list[tuple[int, int]]:
    """The open spans of last week, this one and the next, in minutes from this week's
    Monday 00:00. Shifts that touch or overlap are one span: 23:00 to 00:00 followed by
    00:00 to 02:00 never closes at midnight."""
    spans: list[tuple[int, int]] = []
    for start, end in sorted(
        (a + offset, b + offset)
        for a, b in map(shift_interval, shifts)
        for offset in (-WEEK_MINUTES, 0, WEEK_MINUTES)
    ):
        if spans and start <= spans[-1][1]:
            spans[-1] = (spans[-1][0], max(spans[-1][1], end))
        else:
            spans.append((start, end))
    return spans


def _week_minute(local_dt: datetime) -> int:
    return local_dt.weekday() * _DAY_MINUTES + _minutes(local_dt.time())


def _at_week_minute(local_dt: datetime, minute: int) -> datetime:
    monday = local_dt.replace(hour=0, minute=0, second=0, microsecond=0, fold=0) - timedelta(
        days=local_dt.weekday()
    )
    return monday + timedelta(minutes=minute)


def is_open(shifts: Sequence[Shift], local_dt: datetime) -> bool | None:
    """Open at `local_dt` (the opening minute counts, the closing one does not); None when
    no hours are set."""
    if not shifts:
        return None
    now = _week_minute(local_dt)
    return any(start <= now < end for start, end in _open_spans(shifts))


def next_opening(shifts: Sequence[Shift], local_dt: datetime) -> datetime | None:
    """When it opens next; None while it is open or when no hours are set."""
    if is_open(shifts, local_dt) is not False:
        return None
    now = _week_minute(local_dt)
    return _at_week_minute(local_dt, min(a for a, _ in _open_spans(shifts) if a > now))


def last_closing(shifts: Sequence[Shift], local_dt: datetime) -> datetime | None:
    """When the current closed period began; None while it is open or when no hours are
    set."""
    if is_open(shifts, local_dt) is not False:
        return None
    now = _week_minute(local_dt)
    return _at_week_minute(local_dt, max(b for _, b in _open_spans(shifts) if b <= now))


def last_closed_period(
    shifts: Sequence[Shift], local_dt: datetime
) -> tuple[datetime, datetime] | None:
    """(closing, opening) of the latest closed period; the current one ends at `local_dt`.
    None when no hours are set or it never closes."""
    if not shifts:
        return None
    closing = last_closing(shifts, local_dt)
    if closing is not None:
        return closing, local_dt
    now = _week_minute(local_dt)
    opening = _at_week_minute(local_dt, max(a for a, _ in _open_spans(shifts) if a <= now))
    closing = last_closing(shifts, opening - timedelta(minutes=1))
    return None if closing is None else (closing, opening)


def next_closing(shifts: Sequence[Shift], local_dt: datetime) -> datetime | None:
    """When it closes next (after `local_dt`); None when no hours are set or it never
    closes."""
    now = _week_minute(local_dt)
    ends = [b for _, b in _open_spans(shifts) if now < b <= now + WEEK_MINUTES]
    return _at_week_minute(local_dt, min(ends)) if ends else None


def opening_text(opening: datetime, local_dt: datetime, *, twenty_four_hour: bool = False) -> str:
    """The next opening as a customer reads it at `local_dt`: «hoy a las 4 p. m.», «mañana a
    mediodía», «el lunes a la 1 p. m.»; `twenty_four_hour` (Uruguay): «hoy a las 16:00»."""
    days = (opening.date() - local_dt.date()).days
    at = opening.time()
    midnight = (at.hour, at.minute) == (0, 0)
    if midnight and days == 1 and not twenty_four_hour:
        return "hoy a medianoche"  # tonight's midnight, as people say it
    if days <= 0:
        day = "hoy"
    elif days == 1:
        day = "mañana"
    else:
        day = f"el {'próximo ' if days >= 7 else ''}{day_name(opening.isoweekday())}"
    if twenty_four_hour:
        clock = twenty_four_hour_clock(at)
        article = "a la" if at.hour == 1 else "a las"
    elif midnight:
        clock, article = "12 a. m.", "a las"  # «el martes a medianoche» could be either night
    else:
        clock = twelve_hour(at)
        article = "a la" if at.hour % 12 == 1 else "a las"
        if clock == "mediodía":
            article = "a"
    return f"{day} {article} {clock}"


def read_shifts(session: Session, *, tenant_id: UUID, brand_id: UUID) -> tuple[Shift, ...]:
    """A brand's saved week, on the caller's session (`qualify_app`, or the webhook worker
    through the column grants of 0220)."""
    rows = session.execute(
        select(_HOURS.c.weekday, _HOURS.c.opens_at, _HOURS.c.closes_at)
        .where(_HOURS.c.tenant_id == tenant_id, _HOURS.c.brand_id == brand_id)
        .order_by(_HOURS.c.weekday, _HOURS.c.opens_at)
    )
    return tuple(Shift(*row) for row in rows)
