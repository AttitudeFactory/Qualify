"""The seam between the cutout approval drawer and `ProductCutoutService` — thin: the
service owns every rule. Every call here refuses first when the business's switch is off
(`CutoutsOff`), and every read and write runs under the tenant's RLS. Blocking: callers on
the event loop run them off-thread.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from functools import cache
from uuid import UUID

from qualify_api.creative.brand_style_switch import brand_style_enabled
from qualify_api.creative.product_cutouts import (
    CutoutNotFound,
    CutoutsOff,
    PhotoCutout,
    PhotoGone,
    ProductCutoutError,
    ProductCutoutService,
)

from .catalog_cutout_vm import CutoutVM, build_cutout_vm
from .catalog_provider import list_products
from .seasonal_media import issue_seasonal_view_path

logger = logging.getLogger(__name__)

__all__ = [
    "CutoutNotFound",
    "CutoutsOff",
    "PhotoGone",
    "ProductCutoutError",
    "approve",
    "enabled",
    "list_cutouts",
    "read_cutout",
    "reject",
    "request_cutout",
    "stop_using",
]


@cache
def _service() -> ProductCutoutService:
    return ProductCutoutService()


def enabled(tenant_id: UUID) -> bool:
    return brand_style_enabled(tenant_id)


def _require_on(tenant_id: UUID) -> None:
    if not enabled(tenant_id):
        raise CutoutsOff()


def _id(value: str, error: type[ProductCutoutError]) -> UUID:
    try:
        return UUID(value)
    except ValueError:
        raise error() from None


def _view_path(tenant_id: UUID, brand_id: UUID, key: str | None) -> str:
    try:
        return issue_seasonal_view_path(tenant_id, brand_id, key)
    except Exception as exc:  # noqa: BLE001 — no preview, so nothing can be approved
        logger.warning("cutout preview path failed: %s", type(exc).__name__)
        return ""


def _vm(tenant_id: UUID, brand_id: UUID, view: PhotoCutout) -> CutoutVM:
    key = view.cutout.object_key if view.cutout is not None else None
    return build_cutout_vm(
        view, now=datetime.now(UTC), cutout_src=_view_path(tenant_id, brand_id, key)
    )


def list_cutouts(tenant_id: UUID, brand_id: UUID) -> tuple[CutoutVM, ...]:
    """Every photo with an attempt, main photos first, without view paths. A deleted
    product's photos are left out: the owner no longer sees it anywhere."""
    _require_on(tenant_id)
    views = _service().queue(tenant_id, brand_id)
    if not views:
        return ()
    active = {p.product_id for p in list_products(tenant_id, brand_id)}
    now = datetime.now(UTC)
    return tuple(
        build_cutout_vm(view, now=now) for view in views if str(view.photo.product_id) in active
    )


def read_cutout(tenant_id: UUID, brand_id: UUID, media_id: str) -> CutoutVM:
    """One photo with its cutout's view path. `PhotoGone` for a removed or foreign one."""
    _require_on(tenant_id)
    view = _service().photo(tenant_id, brand_id, _id(media_id, PhotoGone))
    return _vm(tenant_id, brand_id, view)


def request_cutout(
    tenant_id: UUID, brand_id: UUID, user_id: UUID | None, media_id: str
) -> CutoutVM:
    _require_on(tenant_id)
    view = _service().request_cutout(tenant_id, brand_id, _id(media_id, PhotoGone), user_id)
    return _vm(tenant_id, brand_id, view)


def approve(tenant_id: UUID, brand_id: UUID, user_id: UUID | None, cutout_id: str) -> CutoutVM:
    _require_on(tenant_id)
    view = _service().approve(tenant_id, brand_id, _id(cutout_id, CutoutNotFound), user_id)
    return _vm(tenant_id, brand_id, view)


def reject(
    tenant_id: UUID,
    brand_id: UUID,
    user_id: UUID | None,
    cutout_id: str,
    *,
    try_other_way: bool = False,
) -> CutoutVM:
    _require_on(tenant_id)
    view = _service().reject(
        tenant_id,
        brand_id,
        _id(cutout_id, CutoutNotFound),
        user_id,
        try_other_way=try_other_way,
    )
    return _vm(tenant_id, brand_id, view)


def stop_using(tenant_id: UUID, brand_id: UUID, user_id: UUID | None, cutout_id: str) -> CutoutVM:
    _require_on(tenant_id)
    view = _service().stop_using(tenant_id, brand_id, _id(cutout_id, CutoutNotFound), user_id)
    return _vm(tenant_id, brand_id, view)
