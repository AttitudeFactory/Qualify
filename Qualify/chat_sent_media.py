"""The viewing path of a sticker / photo / video the business sent on WhatsApp — the I/O
half of `chat_sent_preview_vm` (founder's report 2026-11-30).

No new door: a key is shown only through the two the app already has.

- `seasonal/{tenant}/{brand}/…` (a sticker or video of the brand's library) →
  `seasonal_media.issue_seasonal_view_path`, bound to the business named in the outbox
  row's `attachment.brand_id` AND in the key (the gate's exact-shape rule refuses any
  mismatch), served by `/r2seasonal/{token}`.
- `t/{tenant}/…` / `gallery/{tenant}/…` (the chat's temporary copy, a catalog or piece
  photo) → `r2_media.issue_view_path`, which refuses any key outside THIS tenant's roots,
  served by `/r2media/{token}`.

Both routes are already in the Caddy matcher (`deploy/Caddyfile`, enforced by
`test_caddy_backend_routes.py`); nothing here adds a route. A key of another shape (an
old local upload, a Meta media id) is never shown.

**Which key survives.** The chat's copy (`t/{tenant}/whatsapp/outbound/…`) is deleted by
the daily outbound purge two days after the send when the bucket lets it
(`whatsapp.outbound_purge`), so the copy is tried first and the stored file it came from
(`source_key`) second; a HEAD through `ObjectGate.has_object` (tenant roots re-checked)
says which exists. The answer is cached per process for `EXISTS_TTL_SECONDS`, so the
chat's 15 s refresh does not HEAD the bucket again. An R2/Redis failure answers
`SentMedia(unavailable=True)` and is NOT cached: the next refresh tries again.

Blocking (boto3 + Redis): callers run it in `asyncio.to_thread`.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Any, Final
from uuid import UUID

from .chat_sent_preview_vm import PREVIEW_VIDEO, MediaRef, SentMedia

logger = logging.getLogger(__name__)

#: How long "this key exists / is gone" is trusted. Under the view token's own hour.
EXISTS_TTL_SECONDS: Final = 30 * 60
_SEASONAL_ROOT: Final = "seasonal/"

_exists: dict[tuple[UUID, str], tuple[bool, float]] = {}
_exists_lock = threading.Lock()


def _cached_exists(tenant_id: UUID, key: str, gate: Any) -> bool:
    now = time.monotonic()
    with _exists_lock:
        hit = _exists.get((tenant_id, key))
        if hit is not None and now - hit[1] < EXISTS_TTL_SECONDS:
            return hit[0]
    found = bool(gate.has_object(tenant_id, key))
    with _exists_lock:
        for stale in [k for k, (_f, at) in _exists.items() if now - at >= EXISTS_TTL_SECONDS]:
            del _exists[stale]
        _exists[(tenant_id, key)] = (found, now)
    return found


def _brand(value: str) -> UUID | None:
    try:
        return UUID(value) if value else None
    except ValueError:
        return None


def _default_gate() -> Any:
    from .r2_media import _gate  # noqa: PLC0415 — the app's one cached ObjectGate

    return _gate()


def resolve(
    tenant_id: UUID,
    ref: MediaRef,
    *,
    gate: Any = None,
    issue_view: Callable[..., str] | None = None,
    issue_seasonal: Callable[..., str] | None = None,
) -> SentMedia:
    """The first candidate key that still exists, as a tenant-bound viewing path."""
    from qualify_shared.objects.keys import (  # noqa: PLC0415
        TenantPrefixViolation,
        require_tenant_object,
    )

    from .r2_media import is_r2_key, issue_view_path  # noqa: PLC0415
    from .seasonal_media import issue_seasonal_view_path, require_seasonal_key  # noqa: PLC0415

    view = issue_view or issue_view_path
    seasonal = issue_seasonal or issue_seasonal_view_path
    media_type = "video" if ref.kind == PREVIEW_VIDEO else "image"
    try:
        store_gate = gate or _default_gate()
        for key in ref.candidates:
            if key.startswith(_SEASONAL_ROOT):
                brand = _brand(ref.brand_id)
                if brand is None:
                    continue
                # The business-bound shape check first: a key of another business (or
                # tenant) never reaches the bucket.
                try:
                    require_seasonal_key(tenant_id, brand, key, gate=store_gate)
                except TenantPrefixViolation:
                    continue
                if not _cached_exists(tenant_id, key, store_gate):
                    continue
                path = seasonal(tenant_id, brand, key, gate=store_gate)
            elif is_r2_key(key):
                try:
                    require_tenant_object(tenant_id, key)
                except TenantPrefixViolation:
                    continue
                if not _cached_exists(tenant_id, key, store_gate):
                    continue
                path = view(tenant_id, key, media_type, ref.content_type)
            else:
                continue
            if path:
                return SentMedia(src=path)
    except Exception as exc:  # noqa: BLE001 — a preview never breaks the chat
        logger.warning("sent media preview not resolved: %s", type(exc).__name__)
        return SentMedia(unavailable=True)
    return SentMedia(gone=True)


def clear_cache() -> None:
    """Tests only: forget every existence answer."""
    with _exists_lock:
        _exists.clear()


__all__ = ["EXISTS_TTL_SECONDS", "SentMedia", "clear_cache", "resolve"]
