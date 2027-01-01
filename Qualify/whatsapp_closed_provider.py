"""The seam between «Cuando estás cerrado» and the backend (m-25460500) — the only module of
the screen that reads or writes. Blocking: callers run it off the event loop.

Every read goes through a tenant door, so another business's number is
`NoticeNumberNotFound` like an unknown one.
"""

from __future__ import annotations

from functools import cache
from uuid import UUID

from qualify_api.business_info import BusinessInfoService, PostgresBusinessInfoRepository
from qualify_api.tenancy.locale import read_business_locale
from qualify_api.whatsapp.closed_hours import (
    ClosedHoursService,
    ClosedNoticeError,
    ClosedNoticeSettings,
    NoticeNeedsHours,
    NoticeNeedsZone,
    NoticeNeverCloses,
    NoticeNumberNotFound,
    production_closed_hours_service,
)

from . import whatsapp_closed_vm as vm
from .business_info_vm import hours_summary
from .creative_provider import acting_user_id
from .whatsapp_menu_provider import default_repository, number_scope
from .whatsapp_provider import UnknownWhatsAppNumber

__all__ = ["ClosedNoticeError", "NoticeNumberNotFound", "blocker_of", "load", "preview", "save"]

_BLOCKERS: dict[type[ClosedNoticeError], str] = {
    NoticeNeedsHours: vm.BLOCK_HOURS,
    NoticeNeverCloses: vm.BLOCK_ALWAYS_OPEN,
    NoticeNeedsZone: vm.BLOCK_ZONE,
}


def blocker_of(exc: ClosedNoticeError) -> str:
    """The `BLOCK_*` this refusal means, or "" (it is about the text)."""
    return _BLOCKERS.get(type(exc), "")


@cache
def _service() -> ClosedHoursService:
    return production_closed_hours_service()


def _brand_facts(tenant_id: UUID, connection_id: UUID) -> tuple[bool, str, bool]:
    """(the number has a business, its hours in words, that number has a published menu)."""
    try:
        scope = number_scope(tenant_id, connection_id)
    except UnknownWhatsAppNumber:
        raise NoticeNumberNotFound() from None
    brand_id = scope.brand_id
    if brand_id is None:
        return False, "", False
    info = BusinessInfoService(PostgresBusinessInfoRepository()).get(
        tenant_id=tenant_id, brand_id=brand_id
    )
    locale = read_business_locale(tenant_id)
    hours = hours_summary(info.shifts, locale is not None and locale.country == "UY")
    menus = default_repository().list_menus(
        tenant_id=tenant_id, phone_number_row_id=scope.phone_row_id
    )
    return True, hours, any(m.published_version_id is not None for m in menus)


def load(tenant_id: UUID, connection_id: UUID) -> vm.ClosedView:
    settings = _service().get(tenant_id=tenant_id, connection_id=connection_id)
    has_brand, hours, has_menu = _brand_facts(tenant_id, connection_id)
    blocker = blocker_text = opening = shown = ""
    if not has_brand:
        blocker, blocker_text = vm.BLOCK_BRAND, vm.NO_BRAND
    else:
        try:
            opening = preview(tenant_id, connection_id, vm.OPENING, settings.takes_orders)
            shown = preview(tenant_id, connection_id, settings.template, settings.takes_orders)
        except tuple(_BLOCKERS) as exc:
            blocker, blocker_text = blocker_of(exc), exc.message
    return vm.ClosedView(
        enabled=settings.enabled,
        takes_orders=settings.takes_orders,
        text=settings.template,
        hours=hours,
        opening=opening,
        preview=shown,
        blocker=blocker,
        blocker_text=blocker_text,
        has_menu=has_menu,
    )


def preview(tenant_id: UUID, connection_id: UUID, text: str, takes_orders: bool) -> str:
    return _service().preview(
        tenant_id=tenant_id, connection_id=connection_id, message=text, takes_orders=takes_orders
    )


def save(
    tenant_id: UUID, connection_id: UUID, *, enabled: bool, text: str, takes_orders: bool
) -> ClosedNoticeSettings:
    return _service().save(
        tenant_id=tenant_id,
        connection_id=connection_id,
        user_id=acting_user_id(tenant_id),
        enabled=enabled,
        message=text,
        takes_orders=takes_orders,
    )
