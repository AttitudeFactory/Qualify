"""What a WhatsApp number answers while the business is closed (m-25460500).

The owner turns it on per number: a fixed notice with the next opening, sent once per closed
period and chat before the menu's own answer, and whether orders are taken meanwhile. No AI
writes anything here. The hours are the business's (`open_hours`) and the clock is the
tenant's `timezone`; without either, the business is never treated as closed.

- **Settings** (`ClosedHoursService`, `tenant_session`): get, save, preview.
- **Rules** (`load_closed_rules`, `qualify_webhook_worker`): the same settings with the week
  and the clock, for the inbound handler. `ClosedRules.closure` is the one definition of
  «closed» the notice, the paused orders and Qualify's own texts share.

Turning it off turns all of it off: with `enabled` false, `takes_orders` changes nothing.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Final, Protocol
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from qualify_api.open_hours import (
    Shift,
    last_closed_period,
    last_closing,
    next_closing,
    next_opening,
    opening_text,
    read_shifts,
)
from qualify_api.whatsapp.closed_texts import (
    DEFAULT_NOTICE,
    DEFAULT_NOTICE_NO_ORDERS,
    ClosedNow,
    fill_opening,
)

#: The CHECK of 0220 says the same.
MAX_NOTICE_CHARS: Final = 500
_BRACES = re.compile(r"\{[^{}]*\}|[{}]")


def _utcnow() -> datetime:
    return datetime.now(UTC)


# --- Errors ------------------------------------------------------------------------------


class ClosedNoticeError(ValueError):
    """The notice cannot be saved or shown; `message` is the owner's Spanish text."""

    message = "No pudimos guardar el aviso. Revísalo e intenta de nuevo."

    def __init__(self, message: str | None = None) -> None:
        if message is not None:
            self.message = message
        super().__init__(self.message)


class NoticeNumberNotFound(ClosedNoticeError):
    message = "No encontramos este número de WhatsApp. Revisa tus cuentas conectadas."


class NoticeNeedsBusiness(ClosedNoticeError):
    message = (
        "Este número no está unido a tu negocio, así que no sabemos tu horario. Escríbenos y "
        "lo arreglamos."
    )


class NoticeNeedsHours(ClosedNoticeError):
    message = "Primero guarda el horario de tu negocio: así sabemos cuándo está cerrado."


class NoticeNeverCloses(ClosedNoticeError):
    message = (
        "Según tu horario, tu negocio abre las 24 horas y nunca cierra. "
        "Cambia el horario si quieres usar este aviso."
    )


class NoticeNeedsZone(ClosedNoticeError):
    message = "No sabemos la hora de tu ciudad. Escríbenos para corregirla y activar el aviso."


class NoticeTooLong(ClosedNoticeError):
    message = f"El aviso admite hasta {MAX_NOTICE_CHARS} caracteres. Hazlo más corto."


class NoticeUnknownPlaceholder(ClosedNoticeError):
    message = (
        "En el aviso solo puedes usar {apertura}, que se cambia por la hora en que abres. "
        "Quita las otras llaves { }."
    )


# --- Settings ----------------------------------------------------------------------------


@dataclass(frozen=True)
class ClosedNoticeSettings:
    """`message` is the owner's text; None means the default one."""

    enabled: bool = False
    message: str | None = None
    takes_orders: bool = True
    updated_at: datetime | None = None
    updated_by: UUID | None = None

    @property
    def template(self) -> str:
        return self.message or default_notice(takes_orders=self.takes_orders)


@dataclass(frozen=True)
class BusinessClock:
    """The business's week, IANA zone and country, as stored."""

    shifts: tuple[Shift, ...] = ()
    timezone: str = ""
    country: str = ""

    @property
    def zone(self) -> ZoneInfo | None:
        if not self.timezone:
            return None
        try:
            return ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError, OSError):
            return None

    def opening_text(self, opening: datetime, local_now: datetime) -> str:
        return opening_text(opening, local_now, twenty_four_hour=self.country == "UY")


@dataclass(frozen=True)
class StoredClosedNotice:
    settings: ClosedNoticeSettings
    clock: BusinessClock
    #: The number belongs to a business (`brand_id`); without one there are no hours to read.
    has_business: bool = True


def default_notice(*, takes_orders: bool) -> str:
    return DEFAULT_NOTICE if takes_orders else DEFAULT_NOTICE_NO_ORDERS


def clean_notice(message: str | None) -> str | None:
    """The owner's text ready to save, or the first refusal. None for a blank one and for
    either default, so the default keeps following the «take orders» choice."""
    cleaned = "\n".join(line.rstrip() for line in (message or "").strip().splitlines())
    if cleaned in ("", DEFAULT_NOTICE, DEFAULT_NOTICE_NO_ORDERS):
        return None
    if len(cleaned) > MAX_NOTICE_CHARS:
        raise NoticeTooLong()
    if any(found != "{apertura}" for found in _BRACES.findall(cleaned)):
        raise NoticeUnknownPlaceholder()
    return cleaned


class ClosedNoticeStore(Protocol):
    """One number's settings and its business's clock, by connection. None / False when the
    tenant has no such number."""

    def get(self, *, tenant_id: UUID, connection_id: UUID) -> StoredClosedNotice | None: ...

    def save(
        self, *, tenant_id: UUID, connection_id: UUID, settings: ClosedNoticeSettings
    ) -> bool: ...


class ClosedHoursService:
    def __init__(self, store: ClosedNoticeStore, clock: Callable[[], datetime] = _utcnow) -> None:
        self._store = store
        self._clock = clock

    def _stored(self, tenant_id: UUID, connection_id: UUID) -> StoredClosedNotice:
        found = self._store.get(tenant_id=tenant_id, connection_id=connection_id)
        if found is None:
            raise NoticeNumberNotFound()
        return found

    def get(self, *, tenant_id: UUID, connection_id: UUID) -> ClosedNoticeSettings:
        return self._stored(tenant_id, connection_id).settings

    def save(
        self,
        *,
        tenant_id: UUID,
        connection_id: UUID,
        user_id: UUID | None,
        enabled: bool,
        message: str | None,
        takes_orders: bool,
    ) -> ClosedNoticeSettings:
        """Turning it on needs saved hours that close at some point; saving it off does not,
        so the owner can write the text first."""
        stored = self._stored(tenant_id, connection_id)
        settings = ClosedNoticeSettings(
            enabled=enabled,
            message=clean_notice(message),
            takes_orders=takes_orders,
            updated_at=self._clock(),
            updated_by=user_id,
        )
        if enabled:
            _closed_moment(stored, self._clock())
        if not self._store.save(
            tenant_id=tenant_id, connection_id=connection_id, settings=settings
        ):
            raise NoticeNumberNotFound()
        return settings

    def preview(
        self,
        *,
        tenant_id: UUID,
        connection_id: UUID,
        message: str | None,
        takes_orders: bool,
    ) -> str:
        """The exact text a customer would get for these (maybe unsaved) choices: right now
        when the business is closed, or just after it next closes."""
        stored = self._stored(tenant_id, connection_id)
        clock = stored.clock
        settings = ClosedNoticeSettings(message=clean_notice(message), takes_orders=takes_orders)
        local_now, opening = _closed_moment(stored, self._clock())
        return fill_opening(settings.template, clock.opening_text(opening, local_now))


def _closed_moment(stored: StoredClosedNotice, now: datetime) -> tuple[datetime, datetime]:
    """(a moment it is closed: now or its next closing, the opening after it), local."""
    if not stored.has_business:
        raise NoticeNeedsBusiness()
    clock = stored.clock
    if not clock.shifts:
        raise NoticeNeedsHours()
    zone = clock.zone
    if zone is None:
        raise NoticeNeedsZone()
    moment = now.astimezone(zone)
    opening = next_opening(clock.shifts, moment)
    if opening is None:
        closing = next_closing(clock.shifts, moment)
        if closing is None:
            raise NoticeNeverCloses()
        moment = closing
        opening = next_opening(clock.shifts, moment)
    assert opening is not None  # a week that closes opens again
    return moment, opening


# --- Rules for the inbound handler ---------------------------------------------------------


@dataclass(frozen=True)
class Closure:
    """The closed period the business is in: when it began (UTC; the once-per-period key),
    the notice, and what the menu needs."""

    since: datetime
    notice: str
    now: ClosedNow
    #: The notice is our own text for «no orders», so the menu need not repeat it.
    says_no_orders: bool = False


@dataclass(frozen=True)
class ClosedRules:
    settings: ClosedNoticeSettings
    clock: BusinessClock

    def closure(self, *, sent_at: datetime | None, now: datetime) -> Closure | None:
        """Closed both when the customer wrote (`sent_at`: a webhook can be hours late) and
        now; None when open at either, off, or without hours or zone."""
        zone = self.clock.zone
        shifts = self.clock.shifts
        if not self.settings.enabled or not shifts or zone is None:
            return None
        local_now = now.astimezone(zone)
        since = last_closing(shifts, local_now)
        opening = next_opening(shifts, local_now)
        if since is None or opening is None:
            return None
        if sent_at is not None and next_opening(shifts, sent_at.astimezone(zone)) is None:
            return None
        opens = self.clock.opening_text(opening, local_now)
        return Closure(
            since=since.astimezone(UTC),
            notice=fill_opening(self.settings.template, opens),
            now=ClosedNow(opening=opens, takes_orders=self.settings.takes_orders),
            says_no_orders=not self.settings.takes_orders and self.settings.message is None,
        )

    def orders_paused(self, now: datetime) -> tuple[datetime, datetime] | None:
        """The latest closed period (UTC; the current one ends `now`) when the owner takes no
        orders while closed: a cart could not move then, so it does not count as idle time.
        None with orders on, off, or without hours or zone."""
        zone = self.clock.zone
        if not self.settings.enabled or self.settings.takes_orders or zone is None:
            return None
        period = last_closed_period(self.clock.shifts, now.astimezone(zone))
        return None if period is None else (period[0].astimezone(UTC), period[1].astimezone(UTC))


#: `whatsapp_phone_numbers.id` → its rules, or None when the notice is off.
ClosedRulesLoader = Callable[[UUID], ClosedRules | None]


def no_closed_rules(phone_number_row_id: UUID) -> ClosedRules | None:
    """The handler's default: closed hours change nothing."""
    return None


def load_closed_rules(phone_number_row_id: UUID) -> ClosedRules | None:
    """The production loader, as `qualify_webhook_worker` through the 0220 column grants.
    None unless the number has the notice on and a business."""
    from qualify_shared.db.webhook import webhook_worker_session  # noqa: PLC0415
    from sqlalchemy import select  # noqa: PLC0415

    from qualify_api.tenancy.models import Tenant  # noqa: PLC0415
    from qualify_api.whatsapp.models import WhatsAppPhoneNumber as T  # noqa: PLC0415

    with webhook_worker_session() as session:
        row = session.execute(
            select(
                T.tenant_id,
                T.brand_id,
                T.closed_notice_text,
                T.closed_takes_orders,
                Tenant.timezone,
                Tenant.country,
            )
            .join(Tenant, Tenant.id == T.tenant_id)
            .where(T.id == phone_number_row_id, T.closed_notice_enabled.is_(True))
        ).first()
        if row is None or row.brand_id is None:
            return None
        shifts = read_shifts(session, tenant_id=row.tenant_id, brand_id=row.brand_id)
    return ClosedRules(
        settings=ClosedNoticeSettings(
            enabled=True, message=row.closed_notice_text, takes_orders=row.closed_takes_orders
        ),
        clock=BusinessClock(shifts, row.timezone or "", row.country or ""),
    )


# --- Stores --------------------------------------------------------------------------------


class MemoryClosedNoticeStore:
    """In-memory twin for offline tests."""

    def __init__(self) -> None:
        self.rows: dict[tuple[UUID, UUID], StoredClosedNotice] = {}

    def add_number(
        self,
        *,
        tenant_id: UUID,
        connection_id: UUID,
        clock: BusinessClock | None = None,
        has_business: bool = True,
    ) -> None:
        self.rows[(tenant_id, connection_id)] = StoredClosedNotice(
            ClosedNoticeSettings(), clock or BusinessClock(), has_business
        )

    def get(self, *, tenant_id: UUID, connection_id: UUID) -> StoredClosedNotice | None:
        return self.rows.get((tenant_id, connection_id))

    def save(self, *, tenant_id: UUID, connection_id: UUID, settings: ClosedNoticeSettings) -> bool:
        found = self.rows.get((tenant_id, connection_id))
        if found is None:
            return False
        self.rows[(tenant_id, connection_id)] = replace(found, settings=settings)
        return True


class PostgresClosedNoticeStore:
    """`tenant_session(tenant_id)` (`qualify_app`, RLS)."""

    def get(self, *, tenant_id: UUID, connection_id: UUID) -> StoredClosedNotice | None:
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415
        from sqlalchemy import select  # noqa: PLC0415

        from qualify_api.tenancy.models import Tenant  # noqa: PLC0415
        from qualify_api.whatsapp.models import WhatsAppPhoneNumber as T  # noqa: PLC0415

        with tenant_session(tenant_id) as session:
            row = session.execute(
                select(
                    T.brand_id,
                    T.closed_notice_enabled,
                    T.closed_notice_text,
                    T.closed_takes_orders,
                    T.closed_notice_updated_at,
                    T.closed_notice_updated_by,
                    Tenant.timezone,
                    Tenant.country,
                )
                .join(Tenant, Tenant.id == T.tenant_id)
                .where(T.connection_id == connection_id, T.tenant_id == tenant_id)
            ).first()
            if row is None:
                return None
            shifts = (
                read_shifts(session, tenant_id=tenant_id, brand_id=row.brand_id)
                if row.brand_id is not None
                else ()
            )
        return StoredClosedNotice(
            has_business=row.brand_id is not None,
            settings=ClosedNoticeSettings(
                enabled=row.closed_notice_enabled,
                message=row.closed_notice_text,
                takes_orders=row.closed_takes_orders,
                updated_at=row.closed_notice_updated_at,
                updated_by=row.closed_notice_updated_by,
            ),
            clock=BusinessClock(shifts, row.timezone or "", row.country or ""),
        )

    def save(self, *, tenant_id: UUID, connection_id: UUID, settings: ClosedNoticeSettings) -> bool:
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415
        from sqlalchemy import update  # noqa: PLC0415

        from qualify_api.whatsapp.models import WhatsAppPhoneNumber as T  # noqa: PLC0415

        with tenant_session(tenant_id) as session:
            result = session.execute(
                update(T)
                .where(T.connection_id == connection_id, T.tenant_id == tenant_id)
                .values(
                    closed_notice_enabled=settings.enabled,
                    closed_notice_text=settings.message,
                    closed_takes_orders=settings.takes_orders,
                    closed_notice_updated_at=settings.updated_at,
                    closed_notice_updated_by=settings.updated_by,
                )
            )
            return bool(result.rowcount)


def production_closed_hours_service() -> ClosedHoursService:
    return ClosedHoursService(PostgresClosedNoticeStore())


__all__ = [
    "MAX_NOTICE_CHARS",
    "BusinessClock",
    "ClosedHoursService",
    "ClosedNoticeError",
    "ClosedNoticeSettings",
    "ClosedNoticeStore",
    "ClosedRules",
    "ClosedRulesLoader",
    "Closure",
    "MemoryClosedNoticeStore",
    "NoticeNeedsBusiness",
    "NoticeNeedsHours",
    "NoticeNeedsZone",
    "NoticeNeverCloses",
    "NoticeNumberNotFound",
    "NoticeTooLong",
    "NoticeUnknownPlaceholder",
    "PostgresClosedNoticeStore",
    "StoredClosedNotice",
    "clean_notice",
    "default_notice",
    "load_closed_rules",
    "no_closed_rules",
    "production_closed_hours_service",
]
