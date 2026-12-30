"""Backend access for the order-form editor (m-25379649): thin calls to
`qualify_api.whatsapp.order_form.OrderFormService`.

Every function takes the SESSION's tenant and the number on screen (its connection), and
reads the number's row through `number_scope`, under the tenant's RLS: another business's
number raises `UnknownWhatsAppNumber` before the service is called. Blocking (database, and
Meta to try or publish): run them off the event loop, inside `acting_login`.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from qualify_api.whatsapp.order_form import (
    FormTestResult,
    FormTestStatus,
    OrderForm,
    OrderFormService,
    PublishResult,
    production_order_form_service,
)
from sqlalchemy.exc import SQLAlchemyError

from .whatsapp_menu_provider import number_scope, user_id_for

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PublishOutcome:
    result: PublishResult
    #: `menu_use`, or "" when it could not be read (the form IS published).
    menu_use: str = ""


def _service() -> OrderFormService:
    return production_order_form_service()


def _phone(tenant_id: UUID, connection_id: UUID) -> UUID:
    return number_scope(tenant_id, connection_id).phone_row_id


def load_form(tenant_id: UUID, connection_id: UUID) -> OrderForm:
    phone = _phone(tenant_id, connection_id)
    return _service().load(tenant_id, phone)


def order_form_facts(tenant_id: UUID, phone_row_id: UUID) -> dict[str, Any]:
    """What the menu editor says about the number's form (`order_form_status`), from the
    service. {} when it could not be read: a notice, never worth breaking the menu."""
    try:
        service = _service()
        form = service.load(tenant_id, phone_row_id)
        return {
            "revision": form.revision,
            "published_status": form.published_status,
            "same_as_published": form.same_as_published,
            "menu_use": service.menu_use(tenant_id, phone_row_id),
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning("order form status read failed: %s", type(exc).__name__)
        return {}


def save_form(
    tenant_id: UUID, connection_id: UUID, draft: dict[str, Any], *, revision: int, email: str
) -> OrderForm:
    """Raises `DraftConflict` when a newer draft is stored."""
    phone = _phone(tenant_id, connection_id)
    user = user_id_for(tenant_id, email)
    return _service().save(tenant_id, phone, draft, revision=revision, user_id=user)


def try_form(
    tenant_id: UUID, connection_id: UUID, *, revision: int, email: str, again: bool, live: bool
) -> FormTestResult:
    """«Probar en mi teléfono» or «Probar con mis precios de hoy» (`live`), or «Mandarlo otra
    vez» (`again`)."""
    phone = _phone(tenant_id, connection_id)
    user = user_id_for(tenant_id, email)
    service = _service()
    run = service.resend_test if again else service.start_test
    return run(tenant_id, phone, revision=revision, user_id=user, live=live)


def tried_state(tenant_id: UUID, connection_id: UUID) -> FormTestStatus:
    phone = _phone(tenant_id, connection_id)
    return _service().test_status(tenant_id, phone)


def publish_form(
    tenant_id: UUID, connection_id: UUID, *, revision: int, email: str
) -> PublishOutcome:
    phone = _phone(tenant_id, connection_id)
    user = user_id_for(tenant_id, email)
    service = _service()
    result = service.publish(tenant_id, phone, revision=revision, user_id=user)
    if result.status != "published":
        return PublishOutcome(result)
    try:
        return PublishOutcome(result, service.menu_use(tenant_id, phone))
    except SQLAlchemyError as exc:
        logger.error("whatsapp form menu use failed: %s", type(exc).__name__)
        return PublishOutcome(result)
