"""Reads and the one write of «Horario, menú y más» (m-25042561). Blocking: call off the event
loop. Every read goes through the business's own `tenant_session`.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Sequence
from uuid import UUID

from qualify_api.business_info.stale import StalePieces
from qualify_api.catalog.models import BrandProduct
from qualify_api.creative.brand_kit_store import BrandKitStore
from qualify_api.creative.brand_style import active_style
from qualify_api.creative.brand_style_gate import options_to_choose
from qualify_api.creative.composition import DEFAULT_RENDER_URL, RENDER_URL_ENV
from qualify_api.creative.data_template_piece import TemplatePiece, make_template
from qualify_api.creative.data_templates import ContactChoice, Template, Unavailable, hours_rows
from qualify_api.creative.food import is_food_business
from qualify_api.creative.layer_store import load_menu, load_public_contacts
from qualify_api.tenancy.locale import read_business_locale
from qualify_api.whatsapp.payments import active_payment_methods
from qualify_creative.render.client import RemotionRenderClient
from qualify_shared.db.session import tenant_session
from qualify_shared.objects.config import R2Settings
from qualify_shared.objects.gate import ObjectGate
from qualify_shared.objects.s3 import R2ObjectStore
from sqlalchemy import select

from . import business_info_provider, business_info_vm
from . import data_post_vm as vm
from .business_info_provider import NoBusiness
from .creative_provider import acting_user_id, default_brand_id

logger = logging.getLogger(__name__)


def _brand(tenant_id: UUID) -> UUID:
    brand_id = default_brand_id(tenant_id)
    if brand_id is None:
        raise NoBusiness()
    return brand_id


def _sells_food(tenant_id: UUID, brand_id: UUID) -> bool:
    """As `data_template_piece` titles the menu, by «Tu marca»; in doubt, no."""
    try:
        connect = BrandKitStore().load_details(tenant_id=tenant_id, brand_id=brand_id).connect
    except Exception as exc:  # noqa: BLE001 — only the row's title depends on it
        logger.warning("brand's sector not read: %s", type(exc).__name__)
        return False
    connect = connect if isinstance(connect, dict) else {}
    return is_food_business(
        str(connect.get("sector") or "").strip(), str(connect.get("rubro_text") or "").strip()
    )


def brand_of(tenant_id: UUID) -> UUID | None:
    return default_brand_id(tenant_id)


def load(tenant_id: UUID) -> vm.Snapshot:
    brand_id = _brand(tenant_id)
    if active_style(tenant_id=tenant_id, brand_id=brand_id) is None:
        # nothing else is shown until the style is chosen
        return vm.Snapshot(styled=False, options=options_to_choose(tenant_id, brand_id))
    data = business_info_provider.load(tenant_id)
    locale = read_business_locale(tenant_id)
    contacts = load_public_contacts(tenant_id, brand_id)
    with tenant_session(tenant_id) as session:
        any_product = session.scalar(
            select(BrandProduct.id).where(BrandProduct.brand_id == brand_id).limit(1)
        )
    shifts = data.info.shifts
    return vm.Snapshot(
        styled=True,
        food=_sells_food(tenant_id, brand_id),
        hours=business_info_vm.preview_text(shifts, data.twenty_four_hour) if shifts else "",
        hours_lines=tuple(
            f"{row.label}: {', '.join(row.lines)}"
            for row in hours_rows(shifts, twenty_four_hour=data.twenty_four_hour)
        ),
        address=data.info.address,
        whatsapp_address=business_info_vm.whatsapp_address(data.lines),
        has_payments=bool(data.payments),
        offered=tuple(
            vm.Method(m.name, m.currency, m.pay_on_delivery)
            for m in active_payment_methods(tenant_id, brand_id)
        ),
        home_currency=locale.currency if locale else "",
        phones=contacts.phones,
        accounts=contacts.accounts,
        website=data.info.website,
        products=tuple(
            vm.Product(section, name, price, currency)
            for _, name, price, currency, section, _ in load_menu(tenant_id, brand_id)
        ),
        has_products=any_product is not None,
    )


def load_stale(tenant_id: UUID) -> StalePieces:
    return business_info_provider.load_outdated(tenant_id)[0]


def create(
    tenant_id: UUID,
    template: Template,
    fmt: str,
    request_key: UUID,
    categories: Sequence[str],
    contact: ContactChoice | None,
) -> TemplatePiece | Unavailable:
    brand_id = _brand(tenant_id)
    user_id = acting_user_id(tenant_id)
    if user_id is None:
        raise NoBusiness()
    return make_template(
        tenant_id=tenant_id,
        brand_id=brand_id,
        user_id=user_id,
        template=template,
        fmt=fmt,
        request_key=request_key,
        categories=categories,
        contact=contact,
        gate=ObjectGate(R2ObjectStore(R2Settings.from_env())),
        render=RemotionRenderClient(os.environ.get(RENDER_URL_ENV) or DEFAULT_RENDER_URL),
    )
