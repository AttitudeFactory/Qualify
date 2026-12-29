"""A removed Galería medium is absent for the app, even while its bytes are still in R2
(«Quitar» tombstones the row first, then deletes the folder): its links answer 404 immediately
in the process that removed it, within `CACHE_SECONDS` in the others.

Only keys of the shape `gallery/{tenant}/{media_id}/…` are looked up, through
`tenant_session(tenant_id)` (RLS). Modelled on `creative.purged_media`, with one difference:
only «the medium is there» is cached (`CACHE_SECONDS` per process). A refusal is asked again
every time, so a file stored just before its row commits is never remembered as missing.
A lookup that fails refuses.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from uuid import UUID

logger = logging.getLogger("qualify_api.catalog.removed_media")

CACHE_SECONDS = 60.0
#: At most this many media cached per process (least recently used go first).
CACHE_MAX_ENTRIES = 5_000

_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_MEDIUM_KEY = re.compile(rf"^gallery/(?P<tenant>{_UUID})/(?P<media>{_UUID})/")

#: (tenant, medium) → when the «it is there» answer expires.
_cache: OrderedDict[tuple[UUID, UUID], float] = OrderedDict()
_cache_lock = threading.Lock()


def _lookup(tenant_id: UUID, media_id: UUID) -> bool:
    """True when the medium has a row without a tombstone."""
    from qualify_shared.db.session import tenant_session  # noqa: PLC0415
    from sqlalchemy import select  # noqa: PLC0415

    from qualify_api.catalog.business_media_models import BusinessMedia  # noqa: PLC0415

    with tenant_session(tenant_id) as session:
        row = session.execute(
            select(BusinessMedia.deleted_at).where(BusinessMedia.id == media_id)
        ).first()
    return row is not None and row[0] is None


#: Replaced in tests (offline) — `(tenant_id, media_id) -> still there?`.
lookup: Callable[[UUID, UUID], bool] = _lookup


def is_removed_object(tenant_id: UUID, object_key: str, *, fresh: bool = False) -> bool:
    """True when `object_key` sits in the folder of a medium of THIS tenant that has no
    live row. `fresh` asks the database whatever is cached."""
    match = _MEDIUM_KEY.match(object_key or "")
    if match is None or match["tenant"] != str(tenant_id):
        return False
    key = (tenant_id, UUID(match["media"]))
    now = time.monotonic()
    with _cache_lock:
        expires = _cache.get(key)
        if not fresh and expires is not None and expires > now:
            _cache.move_to_end(key)
            return False
    try:
        live = bool(lookup(*key))
    except Exception as exc:  # noqa: BLE001 — fail closed
        logger.warning("removed media lookup failed, refusing: %s", type(exc).__name__)
        return True
    with _cache_lock:
        if live:
            _cache[key] = now + CACHE_SECONDS
            _cache.move_to_end(key)
            while len(_cache) > CACHE_MAX_ENTRIES:
                _cache.popitem(last=False)
        else:
            _cache.pop(key, None)
    return not live


def refuse_if_removed(tenant_id: UUID, object_key: str) -> None:
    """Raise `ObjectNotFound` for a file of a removed medium."""
    if is_removed_object(tenant_id, object_key):
        from qualify_shared.objects.gate import ObjectNotFound  # noqa: PLC0415

        raise ObjectNotFound(object_key)


def forget(tenant_id: UUID, media_id: UUID) -> None:
    """Drop the cached answer of one medium, right after its removal commits."""
    with _cache_lock:
        _cache.pop((tenant_id, media_id), None)


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


__all__ = [
    "CACHE_MAX_ENTRIES",
    "CACHE_SECONDS",
    "clear_cache",
    "forget",
    "is_removed_object",
    "refuse_if_removed",
]
