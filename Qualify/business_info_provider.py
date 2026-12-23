"""Reads and writes of «Datos de tu negocio» (m-25017300). Blocking: call off the event loop.

Saving here writes only the brand's own tables: never `whatsapp_phone_numbers`, never Meta.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from qualify_api.business_info import (
    BusinessInfo,
    BusinessInfoService,
    PostgresBusinessInfoRepository,
    Shift,
)
from qualify_api.business_info.stale import StalePieces, has_published_menu, stale_pieces
from qualify_api.creative.brand_style_switch import brand_style_enabled
from qualify_api.creative.data_template_piece import sells_food
from qualify_api.tenancy.locale import read_business_locale
from qualify_api.whatsapp.models import BrandPaymentMethod, WhatsAppPhoneNumber
from qualify_shared.db.session import tenant_session
from sqlalchemy import select

from .business_info_vm import Line
from .creative_provider import acting_user_id, default_brand_id


class NoBusiness(LookupError):
    """The tenant has no brand to keep this data on."""


@dataclass(frozen=True)
class BusinessData:
    info: BusinessInfo
    #: The country's clock: 24 hours in Uruguay.
    twenty_four_hour: bool
    lines: tuple[Line, ...]
    #: (name, offered) of each payment method, in the owner's order.
    payments: tuple[tuple[str, bool], ...]
    #: The brand's visual system is on: «Página web» is offered (m-25396352).
    website_on: bool = False


def _service() -> BusinessInfoService:
    return BusinessInfoService(PostgresBusinessInfoRepository())


def _brand(tenant_id: UUID) -> UUID:
    brand_id = default_brand_id(tenant_id)
    if brand_id is None:
        raise NoBusiness()
    return brand_id


def load(tenant_id: UUID) -> BusinessData:
    brand_id = _brand(tenant_id)
    info = _service().get(tenant_id=tenant_id, brand_id=brand_id)
    locale = read_business_locale(tenant_id)
    with tenant_session(tenant_id) as session:
        lines = session.execute(
            select(WhatsAppPhoneNumber.display_phone_number, WhatsAppPhoneNumber.location_address)
            .where(WhatsAppPhoneNumber.brand_id == brand_id)
            .order_by(WhatsAppPhoneNumber.created_at)
        ).all()
        methods = session.execute(
            select(BrandPaymentMethod.name, BrandPaymentMethod.active)
            .where(BrandPaymentMethod.brand_id == brand_id)
            .order_by(BrandPaymentMethod.position)
        ).all()
    return BusinessData(
        info=info,
        twenty_four_hour=locale is not None and locale.country == "UY",
        lines=tuple(Line(phone or "", address or "") for phone, address in lines),
        payments=tuple((name, bool(active)) for name, active in methods),
        website_on=brand_style_enabled(tenant_id),
    )


def load_outdated(tenant_id: UUID) -> tuple[StalePieces, bool]:
    """The unpublished pieces with the old hours or address, and whether a WhatsApp menu is
    published."""
    brand_id = _brand(tenant_id)
    return stale_pieces(tenant_id, brand_id), has_published_menu(tenant_id, brand_id)


def sells_food_of(tenant_id: UUID) -> bool:
    """The rule that titles the menu: «Menú» or «Nuestros productos»."""
    return sells_food(tenant_id, _brand(tenant_id))


def save_hours(tenant_id: UUID, shifts: Sequence[Shift]) -> None:
    _service().save_hours(
        tenant_id=tenant_id,
        brand_id=_brand(tenant_id),
        user_id=acting_user_id(tenant_id),
        shifts=shifts,
    )


def save_address(tenant_id: UUID, address: str, reference: str) -> None:
    _service().save_address(
        tenant_id=tenant_id,
        brand_id=_brand(tenant_id),
        user_id=acting_user_id(tenant_id),
        address=address,
        reference=reference,
    )


def save_website(tenant_id: UUID, website: str) -> None:
    _service().save_website(
        tenant_id=tenant_id,
        brand_id=_brand(tenant_id),
        user_id=acting_user_id(tenant_id),
        website=website,
    )


def remove_website(tenant_id: UUID) -> None:
    _service().remove_website(
        tenant_id=tenant_id,
        brand_id=_brand(tenant_id),
        user_id=acting_user_id(tenant_id),
    )
